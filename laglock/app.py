"""LagLock main window (tkinter).

Copyright 2026 Rasmi Ranjan Sahoo. Licensed under the Apache License 2.0.
"""

import ctypes
import os
import queue
import subprocess
import threading
import tkinter as tk
import webbrowser
from tkinter import filedialog, messagebox, ttk

try:
    import psutil
except ImportError:
    psutil = None

from . import APP_NAME, AUTHOR, REPO_URL, __version__, boost, firewall, games, updater
from .config import CONFIG_DIR, Config
from .shaper import HAVE_WINDIVERT, Shaper

UPDATE_EVERY_MS = 6 * 60 * 60 * 1000  # while open, look for a new version every 6 hours

MODE_LABELS = {
    "squad": "Squad mode (game + Discord + browser)",
    "focus": "Focus mode (game only)",
}

ACCENT = "#7c3aed"
OK = "#15803d"
WARN = "#b45309"
BAD = "#b91c1c"


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def asset(name):
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", name)


def fmt_rate(bps):
    if bps <= 0:
        return ""
    if bps >= 1024 * 1024:
        return f"{bps / 1024 / 1024:.1f} MB/s"
    return f"{bps / 1024:.0f} KB/s"


def fmt_limit(kbps):
    if not kbps:
        return "-"
    return f"{kbps / 1024:g} MB/s" if kbps >= 1024 and kbps % 128 == 0 else f"{kbps} KB/s"


def parse_path_list(text):
    """Turn pasted text (one program per line) into a clean list of paths.

    Blank lines and lines starting with # are skipped, surrounding quotes and
    spaces are removed, and duplicates (ignoring case) are dropped, keeping order.
    """
    paths, seen = [], set()
    for line in text.splitlines():
        line = line.strip().strip('"').strip("'").strip()
        if not line or line.startswith("#"):
            continue
        path = os.path.normpath(os.path.expandvars(line))
        key = path.lower()
        if key not in seen:
            seen.add(key)
            paths.append(path)
    return paths


class BulkEditDialog(tk.Toplevel):
    """Edit a list of program paths as plain text, one per line."""

    def __init__(self, parent, title, paths):
        super().__init__(parent)
        self.title(title)
        self.transient(parent)
        self.geometry("760x420")
        self.minsize(480, 260)
        self.result = None

        body = ttk.Frame(self, padding=16)
        body.pack(fill="both", expand=True)
        ttk.Label(body, style="Muted.TLabel",
                  text="One program path per line. Paste or type freely. Quotes are removed, "
                       "lines starting with # are ignored, %VARIABLES% are expanded.").pack(anchor="w")

        box = ttk.Frame(body)
        box.pack(fill="both", expand=True, pady=8)
        self.text = tk.Text(box, wrap="none", undo=True, font=("Consolas", 10))
        ys = ttk.Scrollbar(box, orient="vertical", command=self.text.yview)
        xs = ttk.Scrollbar(box, orient="horizontal", command=self.text.xview)
        self.text.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        self.text.grid(row=0, column=0, sticky="nsew")
        ys.grid(row=0, column=1, sticky="ns")
        xs.grid(row=1, column=0, sticky="ew")
        box.rowconfigure(0, weight=1)
        box.columnconfigure(0, weight=1)
        self.text.insert("1.0", "\n".join(paths) + ("\n" if paths else ""))

        buttons = ttk.Frame(body)
        buttons.pack(fill="x")
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="right")
        ttk.Button(buttons, text="Save", style="Accent.TButton", command=self._ok).pack(side="right", padx=6)
        ttk.Label(buttons, text="Ctrl+S to save", style="Muted.TLabel").pack(side="left")
        self.bind("<Control-s>", lambda e: self._ok())
        self.bind("<Escape>", lambda e: self.destroy())
        self.text.focus_set()
        self.grab_set()

    def _ok(self):
        paths = parse_path_list(self.text.get("1.0", "end"))
        missing = [p for p in paths if not os.path.isfile(p)]
        if missing:
            shown = "\n".join(missing[:8]) + ("\n…" if len(missing) > 8 else "")
            if not messagebox.askyesno(
                    APP_NAME, f"{len(missing)} path(s) were not found on this PC:\n\n{shown}\n\n"
                              "Save them anyway?", parent=self):
                return
        self.result = paths
        self.destroy()


def running_programs():
    """Return {exe path: online} for every running program whose path can be read."""
    if not psutil:
        return {}
    online = set()
    try:
        online = {c.pid for c in psutil.net_connections(kind="inet") if c.pid and c.raddr}
    except (psutil.Error, OSError):
        pass
    found = {}
    for p in psutil.process_iter(["exe"]):
        exe = p.info.get("exe")
        if exe:
            found[exe] = found.get(exe, False) or p.pid in online
    return found


class RunningAppsDialog(tk.Toplevel):
    """Pick one or more running programs. Apps using the internet right now are listed first."""

    def __init__(self, parent, title, skip=()):
        super().__init__(parent)
        self.title(title)
        self.transient(parent)
        self.geometry("820x480")
        self.minsize(520, 300)
        self.result = None
        skip = {os.path.normcase(p) for p in skip}
        self.items = sorted(((exe, on) for exe, on in running_programs().items()
                             if os.path.normcase(exe) not in skip),
                            key=lambda it: (not it[1], os.path.basename(it[0]).lower()))

        body = ttk.Frame(self, padding=16)
        body.pack(fill="both", expand=True)
        top = ttk.Frame(body)
        top.pack(fill="x")
        ttk.Label(top, style="Muted.TLabel",
                  text="Select one or more (Ctrl/Shift+click). ● = using the internet now.").pack(side="left")
        self.filter_var = tk.StringVar()
        self.filter_var.trace_add("write", lambda *a: self._render())
        search = ttk.Entry(top, textvariable=self.filter_var, width=24)
        search.pack(side="right")
        ttk.Label(top, text="Search ", style="Muted.TLabel").pack(side="right")

        box = ttk.Frame(body)
        box.pack(fill="both", expand=True, pady=8)
        self.tv = ttk.Treeview(box, columns=("name", "path"), show="headings", selectmode="extended")
        self.tv.heading("name", text="Program")
        self.tv.heading("path", text="Path")
        self.tv.column("name", width=200, stretch=False)
        self.tv.column("path", width=560)
        ys = ttk.Scrollbar(box, orient="vertical", command=self.tv.yview)
        self.tv.configure(yscrollcommand=ys.set)
        self.tv.pack(side="left", fill="both", expand=True)
        ys.pack(side="left", fill="y")
        self.tv.bind("<Double-1>", lambda e: self._ok())

        buttons = ttk.Frame(body)
        buttons.pack(fill="x")
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="right")
        ttk.Button(buttons, text="Add selected", style="Accent.TButton", command=self._ok).pack(
            side="right", padx=6)
        self.bind("<Escape>", lambda e: self.destroy())
        self._render()
        search.focus_set()
        self.grab_set()

    def _render(self):
        needle = self.filter_var.get().strip().lower()
        self.tv.delete(*self.tv.get_children())
        for exe, online in self.items:
            if needle and needle not in exe.lower():
                continue
            self.tv.insert("", "end", iid=exe, values=(("● " if online else "   ") + os.path.basename(exe), exe))
        if not self.items:
            self.tv.insert("", "end", iid="-", values=("", "No running programs found (psutil missing?)"))

    def _ok(self):
        self.result = [i for i in self.tv.selection() if i != "-"]
        self.destroy()


class BoostChoiceDialog(tk.Toplevel):
    """Choose which services and apps Boost mode stops. Click a row to switch it on or off."""

    ON, OFF = "☑", "☐"

    def __init__(self, parent, choice):
        super().__init__(parent)
        self.title("Boost mode - what to stop")
        self.transient(parent)
        self.geometry("860x600")
        self.minsize(600, 420)
        self.result = None
        choice = boost.resolve_choice(choice)

        body = ttk.Frame(self, padding=16)
        body.pack(fill="both", expand=True)
        ttk.Label(body, style="Muted.TLabel", wraplength=800, justify="left",
                  text="Click a row to switch it on or off. Nothing is disabled or uninstalled: services are only "
                       "stopped until Boost off (or a restart), and closed sync apps are reopened.").pack(anchor="w")

        box = ttk.Frame(body)
        box.pack(fill="both", expand=True, pady=8)
        self.tv = ttk.Treeview(box, columns=("on", "why"), selectmode="none")
        self.tv.heading("#0", text="What")
        self.tv.heading("on", text="Stop")
        self.tv.heading("why", text="Why it is safe")
        self.tv.column("#0", width=300)
        self.tv.column("on", width=50, stretch=False, anchor="center")
        self.tv.column("why", width=440)
        ys = ttk.Scrollbar(box, orient="vertical", command=self.tv.yview)
        self.tv.configure(yscrollcommand=ys.set)
        self.tv.pack(side="left", fill="both", expand=True)
        ys.pack(side="left", fill="y")

        def add(group, iid, label, why, on):
            self.tv.insert(group, "end", iid=iid, text=label, values=(self.ON if on else self.OFF, why))

        self.tv.insert("", "end", iid="g:svc", text="Windows services", open=True)
        for name, label, why, _ in boost.SERVICES:
            add("g:svc", "svc:" + name, f"{label}  ({name})", why, name in choice["services"])
        self.tv.insert("", "end", iid="g:app", text="Background apps", open=True)
        for name, label, why, _, _ in boost.APPS:
            add("g:app", "app:" + name, f"{label}  ({name})", why, name in choice["apps"])
        self.tv.insert("", "end", iid="g:pwr", text="Power", open=True)
        add("g:pwr", "pwr", "High / Ultimate performance power plan",
            "Previous plan comes back with Boost off", choice["power"])
        self.tv.bind("<Button-1>", self._toggle)

        ttk.Label(body, text="More programs to close (exe names, one per line, e.g. steamwebhelper.exe):",
                  style="Muted.TLabel").pack(anchor="w")
        self.extra = tk.Text(body, height=3, font=("Consolas", 10))
        self.extra.pack(fill="x", pady=(2, 8))
        self.extra.insert("1.0", "\n".join(choice["custom_apps"]))

        buttons = ttk.Frame(body)
        buttons.pack(fill="x")
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="right")
        ttk.Button(buttons, text="Save", style="Accent.TButton", command=self._ok).pack(side="right", padx=6)
        ttk.Button(buttons, text="Defaults", command=self._defaults).pack(side="left")
        self.bind("<Escape>", lambda e: self.destroy())
        self.grab_set()

    def _toggle(self, event):
        iid = self.tv.identify_row(event.y)
        if not iid or iid.startswith("g:"):
            return
        on = self.tv.set(iid, "on") == self.ON
        self.tv.set(iid, "on", self.OFF if on else self.ON)

    def _defaults(self):
        d = boost.default_choice()
        for iid in self.tv.get_children("g:svc"):
            self.tv.set(iid, "on", self.ON if iid[4:] in d["services"] else self.OFF)
        for iid in self.tv.get_children("g:app"):
            self.tv.set(iid, "on", self.ON if iid[4:] in d["apps"] else self.OFF)
        self.tv.set("pwr", "on", self.ON)

    def _ok(self):
        def chosen(group):
            return [i[4:] for i in self.tv.get_children(group) if self.tv.set(i, "on") == self.ON]
        custom = []
        for line in self.extra.get("1.0", "end").splitlines():
            name = os.path.basename(line.strip().strip('"')).lower()
            if name:
                custom.append(name if name.endswith(".exe") else name + ".exe")
        self.result = {"services": chosen("g:svc"), "apps": chosen("g:app"),
                       "custom_apps": list(dict.fromkeys(custom)), "power": self.tv.set("pwr", "on") == self.ON}
        self.destroy()


class LimitDialog(tk.Toplevel):
    """Asks for download/upload limits in KB/s."""

    PRESETS = [("Off", 0), ("100 KB/s", 100), ("500 KB/s", 500), ("1 MB/s", 1024),
               ("2 MB/s", 2048), ("5 MB/s", 5120), ("10 MB/s", 10240)]

    def __init__(self, parent, app_name, down, up):
        super().__init__(parent)
        self.title(f"Speed limit - {app_name}")
        self.resizable(False, False)
        self.transient(parent)
        self.result = None
        self.down = tk.IntVar(value=down)
        self.up = tk.IntVar(value=up)

        body = ttk.Frame(self, padding=16)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text=app_name, style="Title.TLabel").grid(row=0, column=0, columnspan=3, sticky="w")
        ttk.Label(body, text="0 means no limit.", style="Muted.TLabel").grid(
            row=1, column=0, columnspan=3, sticky="w", pady=(0, 10))

        for row, (label, var) in enumerate((("Download (KB/s)", self.down), ("Upload (KB/s)", self.up)), start=2):
            ttk.Label(body, text=label).grid(row=row, column=0, sticky="w", pady=4)
            ttk.Spinbox(body, from_=0, to=1_000_000, increment=50, textvariable=var, width=12).grid(
                row=row, column=1, sticky="w", padx=8)
            box = ttk.Combobox(body, values=[p[0] for p in self.PRESETS], state="readonly", width=10)
            box.set("Quick pick")
            box.grid(row=row, column=2)
            box.bind("<<ComboboxSelected>>",
                     lambda e, b=box, v=var: v.set(dict(self.PRESETS)[b.get()]))

        buttons = ttk.Frame(body)
        buttons.grid(row=5, column=0, columnspan=3, sticky="e", pady=(14, 0))
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="right")
        ttk.Button(buttons, text="Apply", style="Accent.TButton", command=self._ok).pack(side="right", padx=6)
        self.bind("<Return>", lambda e: self._ok())
        self.bind("<Escape>", lambda e: self.destroy())
        self.grab_set()

    def _ok(self):
        try:
            self.result = (max(0, int(self.down.get())), max(0, int(self.up.get())))
        except (tk.TclError, ValueError):
            messagebox.showerror(APP_NAME, "Enter whole numbers.", parent=self)
            return
        self.destroy()


class LagLockApp:
    def __init__(self, root, admin):
        self.root = root
        self.admin = admin
        self.cfg = Config()
        self.shaper = Shaper()
        self.shaper.set_limits(self.cfg["limits"])
        self.games = []
        self.net_apps = {}          # exe path -> exe name, programs seen using the network
        self.manual = set()         # programs added with "Add program…"
        self.busy = False
        self._results = queue.Queue()

        root.title(f"{APP_NAME} {__version__}")
        root.geometry("1040x740")
        root.minsize(860, 640)
        self._style()
        self._build()

        if admin:
            self.shaper.start()
        self.refresh_games()
        self._poll_results()
        self._tick()
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.after(300, self._check_leftover_gaming)
        root.after(800, self._startup_install_and_update)

    # -------------------------------------------------------------- look

    def _style(self):
        s = ttk.Style(self.root)
        if "vista" in s.theme_names():
            s.theme_use("vista")
        base = ("Segoe UI", 10)
        self.root.option_add("*Listbox.Font", base)
        self.root.option_add("*TCombobox*Listbox.Font", base)
        s.configure(".", font=base)
        s.configure("Title.TLabel", font=("Segoe UI Semibold", 13))
        s.configure("Brand.TLabel", font=("Segoe UI", 20, "bold"), foreground=ACCENT)
        s.configure("Muted.TLabel", foreground="#6b7280")
        s.configure("Link.TLabel", foreground=ACCENT)
        s.configure("Status.TLabel", font=("Segoe UI Semibold", 10))
        s.configure("Treeview", rowheight=26, font=base)
        s.configure("Treeview.Heading", font=("Segoe UI Semibold", 10))
        s.configure("Accent.TButton", font=("Segoe UI Semibold", 10))
        s.configure("Big.TButton", font=("Segoe UI Semibold", 11), padding=(12, 10))

    def _build(self):
        header = ttk.Frame(self.root, padding=(16, 12, 16, 4))
        header.pack(fill="x")
        ttk.Label(header, text=APP_NAME, style="Brand.TLabel").pack(side="left")
        ttk.Label(header, text="  block apps · limit speed · gaming modes · boost", style="Muted.TLabel").pack(
            side="left", pady=(8, 0))
        self.lbl_gaming = ttk.Label(header, style="Status.TLabel")
        self.lbl_gaming.pack(side="right")
        self.lbl_shaper = ttk.Label(header, style="Status.TLabel")
        self.lbl_shaper.pack(side="right", padx=16)

        if not self.admin:
            warn = ttk.Label(self.root, padding=(16, 2), foreground=BAD,
                             text="Not running as administrator: blocking, limits, gaming modes and Boost are off. "
                                  "Start LagLock with run.bat or 'Run as administrator'.")
            warn.pack(fill="x")

        nb = ttk.Notebook(self.root)
        nb.pack(fill="both", expand=True, padx=12, pady=8)
        nb.add(self._build_gaming(nb), text="  Gaming mode  ")
        nb.add(self._build_apps(nb), text="  Apps  ")
        nb.add(self._build_settings(nb), text="  Settings  ")
        nb.add(self._build_about(nb), text="  About  ")

        footer = ttk.Frame(self.root, padding=(16, 2, 16, 6))
        footer.pack(fill="x", side="bottom")
        credit = ttk.Label(footer, text=f"{APP_NAME} by {AUTHOR}", style="Link.TLabel", cursor="hand2")
        credit.pack(side="right")
        credit.bind("<Button-1>", lambda e: webbrowser.open(REPO_URL))
        self.status = ttk.Label(footer, style="Muted.TLabel", text="Ready.")
        self.status.pack(side="left", fill="x", expand=True)

    # ------------------------------------------------------- gaming tab

    def _build_gaming(self, parent):
        tab = ttk.Frame(parent, padding=12)
        tab.columnconfigure(0, weight=3)
        tab.columnconfigure(1, weight=2)
        tab.rowconfigure(1, weight=1)

        ttk.Label(tab, text="Your games", style="Title.TLabel").grid(row=0, column=0, sticky="w")
        frame = ttk.Frame(tab)
        frame.grid(row=1, column=0, sticky="nsew", pady=6)
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        self.tv_games = ttk.Treeview(frame, columns=("source", "folder"), selectmode="browse")
        self.tv_games.heading("#0", text="Game")
        self.tv_games.heading("source", text="From")
        self.tv_games.heading("folder", text="Folder")
        self.tv_games.column("#0", width=230)
        self.tv_games.column("source", width=70, stretch=False)
        self.tv_games.column("folder", width=260)
        self.tv_games.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(frame, orient="vertical", command=self.tv_games.yview)
        sb.grid(row=0, column=1, sticky="ns")
        self.tv_games.configure(yscrollcommand=sb.set)
        self.tv_games.bind("<Double-1>", lambda e: self.start_gaming("focus"))

        row = ttk.Frame(tab)
        row.grid(row=2, column=0, sticky="w")
        ttk.Button(row, text="Rescan", command=self.refresh_games).pack(side="left")
        ttk.Button(row, text="Add game folder…", command=self.add_game).pack(side="left", padx=6)
        ttk.Button(row, text="Hide from list", command=self.hide_game).pack(side="left")

        side = ttk.Frame(tab, padding=(18, 0, 0, 0))
        side.grid(row=0, column=1, rowspan=3, sticky="nsew")
        ttk.Label(side, text="Start a mode", style="Title.TLabel").pack(anchor="w")
        ttk.Label(side, style="Muted.TLabel", wraplength=340, justify="left",
                  text="Pick a game, then a mode. Every other program loses internet until you go "
                       "back to normal. The game's launcher and anti-cheat stay allowed.").pack(
            anchor="w", pady=(2, 12))

        ttk.Button(side, text="🎧  Squad mode", style="Big.TButton",
                   command=lambda: self.start_gaming("squad")).pack(fill="x")
        ttk.Label(side, text="Game + Discord + browsers", style="Muted.TLabel").pack(anchor="w", pady=(2, 12))
        ttk.Button(side, text="🎯  Focus mode", style="Big.TButton",
                   command=lambda: self.start_gaming("focus")).pack(fill="x")
        ttk.Label(side, text="Game only. Nothing else gets online.", style="Muted.TLabel").pack(
            anchor="w", pady=(2, 12))
        ttk.Separator(side).pack(fill="x", pady=6)
        ttk.Button(side, text="⏹  Back to normal", style="Big.TButton", command=self.stop_gaming).pack(fill="x")
        self.lbl_mode_detail = ttk.Label(side, style="Muted.TLabel", wraplength=340, justify="left")
        self.lbl_mode_detail.pack(anchor="w", pady=(10, 0))

        ttk.Separator(side).pack(fill="x", pady=12)
        ttk.Label(side, text="Boost mode", style="Title.TLabel").pack(anchor="w")
        ttk.Label(side, style="Muted.TLabel", wraplength=340, justify="left",
                  text="Frees CPU, disk and RAM: pauses safe background services, closes sync apps and "
                       "updaters, uses the fastest power plan. Works with or without a gaming mode.").pack(
            anchor="w", pady=(2, 8))
        row = ttk.Frame(side)
        row.pack(fill="x")
        ttk.Button(row, text="⚡  Boost on", style="Big.TButton", command=self.start_boost).pack(
            side="left", fill="x", expand=True)
        ttk.Button(row, text="↩  Boost off", style="Big.TButton", command=self.stop_boost).pack(
            side="left", fill="x", expand=True, padx=(6, 0))
        link = ttk.Label(side, text="Choose what Boost stops…", style="Link.TLabel", cursor="hand2")
        link.pack(anchor="w", pady=(6, 0))
        link.bind("<Button-1>", lambda e: self.choose_boost())
        return tab

    # ---------------------------------------------------------- boost

    def choose_boost(self):
        dlg = BoostChoiceDialog(self.root, self.cfg["boost_choice"])
        self.root.wait_window(dlg)
        if dlg.result is not None:
            self.cfg["boost_choice"] = dlg.result
            self.cfg.save()
            self.set_status("Boost choices saved" + (" (used next time you turn Boost on)."
                                                     if self.cfg["boost"]["active"] else "."))

    def start_boost(self):
        if not self._need_admin():
            return
        if self.cfg["boost"]["active"]:
            self.set_status("Boost is already on. Boost off first to change what it stopped.")
            return

        def work():
            return boost.boost_on(self.cfg["boost_choice"], protect_pids={os.getpid()})

        def done(result):
            state, notes = result
            self.cfg["boost"] = state
            self.cfg.save()
            self.update_labels()
            n_svc, n_app = len(state["services"]), len(state["apps"])
            msg = (f"Boost on: paused {n_svc} service{'s' if n_svc != 1 else ''}, closed {n_app} "
                   f"app{'s' if n_app != 1 else ''}" + (", fast power plan." if state["power_prev"] else "."))
            self.set_status(msg)
            if notes:
                messagebox.showinfo(APP_NAME, msg + "\n\nLeft running:\n" + "\n".join(notes[:12]), parent=self.root)
        self.run_bg(work, done, "Turning Boost on…")

    def stop_boost(self, then=None):
        if not self._need_admin():
            return
        state = self.cfg["boost"]
        if not state["active"]:
            self.set_status("Boost is already off.")
            if then:
                then()
            return

        def done(notes):
            self.cfg["boost"] = dict(boost.DEFAULT_STATE)
            self.cfg.save()
            self.update_labels()
            self.set_status("Boost off: services, apps and power plan are back to normal.")
            if notes:
                messagebox.showinfo(APP_NAME, "Boost off.\n\n" + "\n".join(notes[:12]) +
                                    "\n\nServices that only run when needed can stop by themselves; "
                                    "Windows starts them again when it needs them.", parent=self.root)
            if then:
                then()
        self.run_bg(lambda: boost.boost_off(state), done, "Turning Boost off…")

    def refresh_games(self):
        def work():
            return games.scan_all(self.cfg["custom_games"], self.cfg["hidden_games"])

        def done(result):
            self.games = result
            self.tv_games.delete(*self.tv_games.get_children())
            for i, g in enumerate(result):
                self.tv_games.insert("", "end", iid=str(i), text=g["name"],
                                     values=(g["source"], g["folders"][0] if g["folders"] else ""))
            active = self.cfg["gaming"].get("game")
            for i, g in enumerate(result):
                if g["name"] == active:
                    self.tv_games.selection_set(str(i))
                    self.tv_games.see(str(i))
            self.set_status(f"Found {len(result)} games.")
        self.run_bg(work, done, "Scanning for games…", exclusive=False)

    def selected_game(self):
        sel = self.tv_games.selection()
        return self.games[int(sel[0])] if sel else None

    def add_game(self):
        folder = filedialog.askdirectory(title="Pick the game's install folder", parent=self.root)
        if not folder:
            return
        name = os.path.basename(folder.rstrip("/\\")) or folder
        self.cfg["custom_games"].append({"name": name, "folders": [os.path.normpath(folder)]})
        self.cfg["hidden_games"] = [h for h in self.cfg["hidden_games"] if h.lower() != name.lower()]
        self.cfg.save()
        self.refresh_games()

    def hide_game(self):
        g = self.selected_game()
        if not g:
            return
        if g["source"] == "Custom":
            self.cfg["custom_games"] = [c for c in self.cfg["custom_games"] if c["name"] != g["name"]]
        else:
            self.cfg["hidden_games"].append(g["name"])
        self.cfg.save()
        self.refresh_games()

    def start_gaming(self, mode):
        if not self._need_admin():
            return
        game = self.selected_game()
        if not game:
            messagebox.showinfo(APP_NAME, "Pick a game from the list first.", parent=self.root)
            return
        state = self.cfg["gaming"]

        def work():
            allowed = games.allowed_for(game, mode, self.cfg["always_allow"])
            previous = firewall.gaming_on(allowed, state["previous"] if state["active"] else None)
            return len(allowed), previous

        def done(result):
            count, previous = result
            self.cfg["gaming"] = {"active": True, "mode": mode, "game": game["name"], "previous": previous}
            self.cfg.save()
            self.set_status(f"{MODE_LABELS[mode]} on for {game['name']}: {count} programs allowed.")
            self.update_labels()
        self.run_bg(work, done, f"Turning on {MODE_LABELS[mode]}…")

    def stop_gaming(self, then=None):
        if not self._need_admin():
            return
        state = self.cfg["gaming"]
        if not state["active"]:
            self.set_status("Gaming mode is already off.")
            if then:
                then()
            return

        def done(_):
            self.cfg["gaming"] = {"active": False, "mode": None, "game": None, "previous": {}}
            self.cfg.save()
            self.set_status("Back to normal: every app can use the internet again.")
            self.update_labels()
            if then:
                then()
        self.run_bg(lambda: firewall.gaming_off(state["previous"]), done, "Turning gaming mode off…")

    def _check_leftover_gaming(self):
        if self.cfg["boost"]["active"] and self.admin:
            if messagebox.askyesno(APP_NAME, "Boost mode is still on from last time (some background "
                                             "services are paused).\n\nTurn Boost off now?", parent=self.root):
                self.stop_boost(then=self._check_leftover_firewall)
                return
        self._check_leftover_firewall()

    def _check_leftover_firewall(self):
        state = self.cfg["gaming"]
        if state["active"] and self.admin:
            if messagebox.askyesno(
                    APP_NAME,
                    f"{MODE_LABELS.get(state['mode'], 'Gaming mode')} for {state['game']} is still on "
                    "from last time, so most apps have no internet.\n\nTurn it off now?",
                    parent=self.root):
                self.stop_gaming()

    # --------------------------------------------------------- apps tab

    def _build_apps(self, parent):
        tab = ttk.Frame(parent, padding=12)
        tab.rowconfigure(1, weight=1)
        tab.columnconfigure(0, weight=1)

        top = ttk.Frame(tab)
        top.grid(row=0, column=0, sticky="ew")
        ttk.Label(top, text="Apps using the internet", style="Title.TLabel").pack(side="left")
        self.filter_var = tk.StringVar()
        self.filter_var.trace_add("write", lambda *a: self.render_apps())
        ttk.Entry(top, textvariable=self.filter_var, width=26).pack(side="right")
        ttk.Label(top, text="Search ", style="Muted.TLabel").pack(side="right")

        frame = ttk.Frame(tab)
        frame.grid(row=1, column=0, sticky="nsew", pady=6)
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        cols = ("status", "dlim", "ulim", "dnow", "unow", "path")
        self.tv_apps = ttk.Treeview(frame, columns=cols, selectmode="extended")
        for col, text, width, stretch in (("#0", "App", 170, False), ("status", "Status", 90, False),
                                          ("dlim", "↓ limit", 85, False), ("ulim", "↑ limit", 85, False),
                                          ("dnow", "↓ now", 85, False), ("unow", "↑ now", 85, False),
                                          ("path", "Path", 300, True)):
            self.tv_apps.heading(col, text=text)
            self.tv_apps.column(col, width=width, stretch=stretch)
        self.tv_apps.tag_configure("blocked", foreground=BAD)
        self.tv_apps.tag_configure("limited", foreground=WARN)
        self.tv_apps.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(frame, orient="vertical", command=self.tv_apps.yview)
        sb.grid(row=0, column=1, sticky="ns")
        self.tv_apps.configure(yscrollcommand=sb.set)
        self.tv_apps.bind("<Double-1>", lambda e: self.set_limit())

        row = ttk.Frame(tab)
        row.grid(row=2, column=0, sticky="ew")
        ttk.Button(row, text="⛔ Block", command=self.block_selected).pack(side="left")
        ttk.Button(row, text="✅ Unblock", command=self.unblock_selected).pack(side="left", padx=6)
        ttk.Button(row, text="⏱ Set speed limit…", command=self.set_limit).pack(side="left")
        ttk.Button(row, text="Clear limit", command=self.clear_limit).pack(side="left", padx=6)
        ttk.Button(row, text="Add program…", command=self.add_program).pack(side="right")
        ttk.Label(tab, style="Muted.TLabel",
                  text="Blocks are Windows Firewall rules and stay on after LagLock closes. "
                       "Speed limits work while LagLock is open. Double-click an app to set its limit.").grid(
            row=3, column=0, sticky="w", pady=(6, 0))
        return tab

    def _scan_net_apps(self):
        found = {}
        if not psutil:
            return found
        pids = {c.pid for c in psutil.net_connections(kind="inet") if c.pid and c.raddr}
        for pid in pids:
            try:
                exe = psutil.Process(pid).exe()
            except (psutil.Error, OSError):
                continue
            if exe:
                found[exe] = os.path.basename(exe)
        return found

    def render_apps(self):
        rows = dict(self.net_apps)
        rows.update(self.cfg["blocked"])
        limits = self.cfg["limits"]
        known = {os.path.basename(p).lower() for p in rows}
        for name in limits:
            if name not in known:
                rows[name] = name   # limited app that is not running now
        rates = self._rates
        query = self.filter_var.get().strip().lower()
        blocked = {os.path.normcase(p) for p in self.cfg["blocked"]}
        wanted = [(p, n) for p, n in sorted(rows.items(), key=lambda kv: (kv[1].lower(), kv[0].lower()))
                  if not query or query in n.lower() or query in p.lower()]
        wanted_ids = {p for p, _ in wanted}
        for iid in self.tv_apps.get_children():
            if iid not in wanted_ids:
                self.tv_apps.delete(iid)
        for index, (path, name) in enumerate(wanted):
            lim = limits.get(name.lower(), {})
            is_blocked = os.path.normcase(path) in blocked
            down_now, up_now = rates.get(name.lower(), (0, 0))
            if is_blocked:
                status, tag = "Blocked", ("blocked",)
            elif lim.get("down") or lim.get("up"):
                status, tag = "Limited", ("limited",)
            else:
                status, tag = "Allowed", ()
            values = (status, fmt_limit(lim.get("down")), fmt_limit(lim.get("up")),
                      fmt_rate(down_now), fmt_rate(up_now), path if os.path.isabs(path) else "(not running)")
            if self.tv_apps.exists(path):
                self.tv_apps.item(path, text=name, tags=tag, values=values)
                if self.tv_apps.index(path) != index:
                    self.tv_apps.move(path, "", index)
            else:
                self.tv_apps.insert("", index, iid=path, text=name, tags=tag, values=values)

    def _selected_apps(self):
        return [(iid, self.tv_apps.item(iid, "text")) for iid in self.tv_apps.selection()]

    def block_selected(self):
        if not self._need_admin():
            return
        apps = [(p, n) for p, n in self._selected_apps() if os.path.isabs(p)]
        if not apps:
            return

        def done(_):
            for p, n in apps:
                self.cfg["blocked"][p] = n
            self.cfg.save()
            self.render_apps()
            self.set_status("Blocked: " + ", ".join(n for _, n in apps))
        self.run_bg(lambda: firewall.block_apps([p for p, _ in apps]), done, "Blocking…")

    def unblock_selected(self):
        if not self._need_admin():
            return
        apps = [(p, n) for p, n in self._selected_apps() if p in self.cfg["blocked"]]
        if not apps:
            return

        def done(_):
            for p, _ in apps:
                self.cfg["blocked"].pop(p, None)
            self.cfg.save()
            self.render_apps()
            self.set_status("Unblocked: " + ", ".join(n for _, n in apps))
        self.run_bg(lambda: firewall.unblock_apps([p for p, _ in apps]), done, "Unblocking…")

    def set_limit(self):
        apps = self._selected_apps()
        if not apps:
            return
        name = apps[0][1].lower()
        cur = self.cfg["limits"].get(name, {})
        dlg = LimitDialog(self.root, apps[0][1] if len(apps) == 1 else f"{len(apps)} apps",
                          cur.get("down", 0), cur.get("up", 0))
        self.root.wait_window(dlg)
        if not dlg.result:
            return
        down, up = dlg.result
        for _, n in apps:
            if down or up:
                self.cfg["limits"][n.lower()] = {"down": down, "up": up}
            else:
                self.cfg["limits"].pop(n.lower(), None)
        self._apply_limits()

    def clear_limit(self):
        for _, n in self._selected_apps():
            self.cfg["limits"].pop(n.lower(), None)
        self._apply_limits()

    def _apply_limits(self):
        self.cfg.save()
        self.shaper.set_limits(self.cfg["limits"])
        self.render_apps()
        if not self.admin:
            self.set_status("Limit saved. It starts working when LagLock runs as administrator.")
        else:
            self.set_status("Speed limits updated.")

    def add_program(self):
        path = filedialog.askopenfilename(title="Pick a program", parent=self.root,
                                          filetypes=[("Programs", "*.exe"), ("All files", "*.*")])
        if path:
            path = os.path.normpath(path)
            self.manual.add(path)
            self.net_apps[path] = os.path.basename(path)
            self.render_apps()
            self.tv_apps.selection_set(path)
            self.tv_apps.see(path)

    # ----------------------------------------------------- settings tab

    def _build_settings(self, parent):
        tab = ttk.Frame(parent, padding=16)
        ttk.Label(tab, text="Always allowed in gaming modes", style="Title.TLabel").pack(anchor="w")
        ttk.Label(tab, style="Muted.TLabel",
                  text="Programs that keep internet in both Squad and Focus mode (for example a "
                       "voice app or a stream tool).").pack(anchor="w")
        frame = ttk.Frame(tab)
        frame.pack(fill="x", pady=6)
        self.lb_allow = tk.Listbox(frame, height=8, activestyle="none", selectmode="extended")
        self.lb_allow.pack(side="left", fill="x", expand=True)
        btns = ttk.Frame(frame)
        btns.pack(side="left", padx=8, anchor="n")
        ttk.Button(btns, text="Add…", command=self.add_always).pack(fill="x")
        ttk.Button(btns, text="From running…", command=self.add_always_running).pack(fill="x", pady=(4, 0))
        ttk.Button(btns, text="Remove", command=self.remove_always).pack(fill="x", pady=4)
        ttk.Button(btns, text="Bulk edit…", command=self.bulk_edit_always).pack(fill="x")
        self._render_always()

        ttk.Separator(tab).pack(fill="x", pady=14)
        ttk.Label(tab, text="Updates", style="Title.TLabel").pack(anchor="w")
        self.auto_update_var = tk.BooleanVar(value=self.cfg["auto_update"])
        ttk.Checkbutton(tab, text="Update LagLock automatically (checks GitHub when it starts and every 6 hours)",
                        variable=self.auto_update_var, command=self._toggle_auto_update).pack(anchor="w", pady=4)

        ttk.Separator(tab).pack(fill="x", pady=14)
        ttk.Label(tab, text="Clean up", style="Title.TLabel").pack(anchor="w")
        ttk.Label(tab, style="Muted.TLabel",
                  text="Removes every rule LagLock made and lets all apps use the internet again.").pack(anchor="w")
        row = ttk.Frame(tab)
        row.pack(anchor="w", pady=6)
        ttk.Button(row, text="Remove all LagLock rules", command=self.remove_everything).pack(side="left")
        ttk.Button(row, text="Open settings folder",
                   command=lambda: (os.makedirs(CONFIG_DIR, exist_ok=True), os.startfile(CONFIG_DIR))).pack(
            side="left", padx=6)
        ttk.Button(row, text="Open Windows Firewall rules",
                   command=lambda: subprocess.Popen(["mmc", "wf.msc"], shell=True)).pack(side="left")
        return tab

    def _render_always(self):
        self.lb_allow.delete(0, "end")
        for p in self.cfg["always_allow"]:
            self.lb_allow.insert("end", p)

    def add_always(self):
        path = filedialog.askopenfilename(title="Program to always allow", parent=self.root,
                                          filetypes=[("Programs", "*.exe")])
        if path and os.path.normpath(path) not in self.cfg["always_allow"]:
            self.cfg["always_allow"].append(os.path.normpath(path))
            self.cfg.save()
            self._render_always()

    def add_always_running(self):
        dlg = RunningAppsDialog(self.root, "Always allowed - pick running programs", self.cfg["always_allow"])
        self.root.wait_window(dlg)
        if not dlg.result:
            return
        self.cfg["always_allow"].extend(os.path.normpath(p) for p in dlg.result)
        self.cfg.save()
        self._render_always()
        self.set_status(f"Added {len(dlg.result)} program(s) to Always allowed.")

    def bulk_edit_always(self):
        dlg = BulkEditDialog(self.root, "Always allowed - bulk edit", self.cfg["always_allow"])
        self.root.wait_window(dlg)
        if dlg.result is None:
            return
        self.cfg["always_allow"] = dlg.result
        self.cfg.save()
        self._render_always()
        self.set_status(f"Always allowed list saved: {len(dlg.result)} programs.")

    def remove_always(self):
        for i in reversed(self.lb_allow.curselection()):
            self.cfg["always_allow"].pop(i)
        self.cfg.save()
        self._render_always()

    def remove_everything(self):
        if not self._need_admin():
            return
        if not messagebox.askyesno(APP_NAME, "Remove every block and gaming rule LagLock made?",
                                   parent=self.root):
            return

        def done(_):
            self.cfg["blocked"] = {}
            self.cfg["gaming"] = {"active": False, "mode": None, "game": None, "previous": {}}
            self.cfg.save()
            self.update_labels()
            self.render_apps()
            self.set_status("All LagLock firewall rules removed.")
        self.run_bg(firewall.remove_everything, done, "Removing rules…")

    # -------------------------------------------------------- about tab

    def _build_about(self, parent):
        tab = ttk.Frame(parent, padding=24)
        top = ttk.Frame(tab)
        top.pack(anchor="w")
        try:
            self._logo = tk.PhotoImage(file=asset("laglock-256.png")).subsample(3, 3)
            ttk.Label(top, image=self._logo).pack(side="left", padx=(0, 18))
        except tk.TclError:
            pass
        text = ttk.Frame(top)
        text.pack(side="left")
        ttk.Label(text, text=APP_NAME, style="Brand.TLabel").pack(anchor="w")
        ttk.Label(text, text=f"Version {__version__}", style="Muted.TLabel").pack(anchor="w")
        ttk.Label(text, text=f"Created by {AUTHOR}", style="Title.TLabel").pack(anchor="w", pady=(6, 0))

        ttk.Label(tab, wraplength=640, justify="left", text=(
            "Free, open-source internet control for Windows gamers: block apps, limit their speed and "
            "keep everything except your game offline while you play.")).pack(anchor="w", pady=(18, 8))
        ttk.Label(tab, wraplength=640, justify="left", style="Muted.TLabel", text=(
            "Licensed under the Apache License 2.0. If you use, fork or redistribute LagLock, keep the "
            f"NOTICE file and credit the author: \"Based on LagLock by {AUTHOR}\".")).pack(anchor="w")

        row = ttk.Frame(tab)
        row.pack(anchor="w", pady=16)
        ttk.Button(row, text="⭐ Star on GitHub", style="Accent.TButton",
                   command=lambda: webbrowser.open(REPO_URL)).pack(side="left")
        ttk.Button(row, text="Report a problem",
                   command=lambda: webbrowser.open(REPO_URL + "/issues/new/choose")).pack(side="left", padx=6)
        ttk.Button(row, text="Check for updates", command=self.check_updates).pack(side="left")
        if updater.FROZEN and not updater.is_installed():
            ttk.Button(row, text="Install on this PC", command=self.install_app).pack(side="left", padx=6)
        elif updater.is_installed():
            ttk.Label(row, text=f"Installed in {updater.INSTALL_DIR}", style="Muted.TLabel").pack(
                side="left", padx=10)
        return tab

    # ------------------------------------------------- install / update

    def _startup_install_and_update(self):
        updater.clean_leftovers()
        updater.refresh_registration()
        if updater.FROZEN and not updater.is_installed() and not self.cfg["install_asked"]:
            self.cfg["install_asked"] = True
            self.cfg.save()
            if messagebox.askyesno(
                    APP_NAME, "Install LagLock on this PC?\n\nIt gets a Start menu and desktop shortcut, shows "
                              "up in Windows \"Installed apps\" and updates itself.\n\n"
                              "(You can also do this later from the About tab.)", parent=self.root):
                self.install_app()
                return
        self._auto_update()

    def install_app(self):
        def done(exe):
            messagebox.showinfo(APP_NAME, f"LagLock is installed in\n{updater.INSTALL_DIR}\n\n"
                                          "It will now open from there. You can delete the file you "
                                          "downloaded.", parent=self.root)
            if updater.launch(exe):
                self._quit()
        self.run_bg(updater.install, done, "Installing LagLock…")

    def _toggle_auto_update(self):
        self.cfg["auto_update"] = bool(self.auto_update_var.get())
        self.cfg.save()
        if self.cfg["auto_update"]:
            self._auto_update(schedule=False)

    _update_job = None
    _updated_to = None

    def _auto_update(self, schedule=True):
        """Look for a new version in the background and install it without asking."""
        if schedule:
            self._update_job = self.root.after(UPDATE_EVERY_MS, self._auto_update)
        if not (updater.FROZEN and self.cfg["auto_update"]) or self._updated_to:
            return

        def work():
            try:
                update = updater.pick_update(updater.fetch_latest())
                if update:
                    updater.update_self(update)
                return update
            except Exception:
                return None  # offline, blocked by a gaming mode, GitHub down: try again later

        def done(update):
            if update:
                self._installed_update(update)
        self.run_bg(work, done, self.status.cget("text"), exclusive=False)

    def _installed_update(self, update):
        self._updated_to = update["version"]
        updater.refresh_registration()
        self.set_status(f"Updated to {update['version']}. Restart LagLock to use it.")
        if self.cfg["gaming"]["active"]:
            return  # don't interrupt a game; the new version starts next time
        if messagebox.askyesno(APP_NAME, f"LagLock {update['version']} was installed "
                                         f"(you are running {__version__}).\n\nRestart now?", parent=self.root):
            self.restart()

    def restart(self):
        if updater.launch(updater.current_exe()):
            self._quit()

    def check_updates(self):
        if self._updated_to:
            self._installed_update({"version": self._updated_to})
            return

        def work():
            return updater.fetch_latest()

        def done(release):
            update = updater.pick_update(release)
            if not update:
                self.set_status(f"You have the latest version ({__version__}).")
                messagebox.showinfo(APP_NAME, f"You have the latest version ({__version__}).", parent=self.root)
                return
            if not updater.FROZEN:
                self.set_status(f"Update available: {update['version']}")
                if messagebox.askyesno(APP_NAME, f"Version {update['version']} is available (you have "
                                                 f"{__version__}).\n\nOpen the download page?", parent=self.root):
                    webbrowser.open(update["page"] or REPO_URL + "/releases")
                return
            self.run_bg(lambda: updater.update_self(update), lambda _: self._installed_update(update),
                        f"Downloading LagLock {update['version']}…")
        self.run_bg(work, done, "Checking for updates…", exclusive=False)

    # ------------------------------------------------------- plumbing

    def _need_admin(self):
        if not self.admin:
            messagebox.showwarning(APP_NAME, "This needs administrator rights. Close LagLock and start it "
                                             "with run.bat (it asks for admin).", parent=self.root)
        return self.admin

    def set_status(self, text):
        self.status.configure(text=text)

    def run_bg(self, work, done, message, exclusive=True):
        """Run `work` on a thread, then `done(result)` on the UI thread."""
        if exclusive and self.busy:
            self.set_status("Still busy with the last action, one moment…")
            return
        if exclusive:
            self.busy = True
            self.root.configure(cursor="watch")
        self.set_status(message)

        def runner():
            try:
                self._results.put((done, work(), None, exclusive))
            except Exception as exc:
                self._results.put((done, None, exc, exclusive))
        threading.Thread(target=runner, daemon=True).start()

    def _poll_results(self):
        try:
            while True:
                done, result, error, exclusive = self._results.get_nowait()
                if exclusive:
                    self.busy = False
                    self.root.configure(cursor="")
                if error:
                    self.set_status(f"Failed: {error}")
                    messagebox.showerror(APP_NAME, str(error), parent=self.root)
                else:
                    done(result)
        except queue.Empty:
            pass
        self.root.after(100, self._poll_results)

    _rates = {}

    def _tick(self):
        """Every 2 s: refresh the app list and live speeds."""
        self._rates = self.shaper.rates()

        def done(found):
            self.net_apps.update(found)
            # drop apps that stopped using the network, unless picked by hand or configured
            for path in list(self.net_apps):
                if path not in found and path not in self.cfg["blocked"] and path not in self.manual and \
                        os.path.basename(path).lower() not in self.cfg["limits"]:
                    del self.net_apps[path]
            self.render_apps()
        self.run_bg(self._scan_net_apps, done, self.status.cget("text"), exclusive=False)
        self.update_labels()
        self.root.after(2000, self._tick)

    def update_labels(self):
        g = self.cfg["gaming"]
        if g["active"]:
            self.lbl_gaming.configure(text=f"● {MODE_LABELS[g['mode']].split(' (')[0]}: {g['game']}",
                                      foreground=ACCENT)
            self.lbl_mode_detail.configure(
                text=f"Active: {MODE_LABELS[g['mode']]} for {g['game']}.\nPress Back to normal when you are done.")
        else:
            self.lbl_gaming.configure(text="● Normal", foreground=OK)
            self.lbl_mode_detail.configure(text="No gaming mode active.")
        if self.cfg["boost"]["active"]:
            self.lbl_gaming.configure(text=self.lbl_gaming.cget("text") + "  ⚡ Boost", foreground=ACCENT)
        if not HAVE_WINDIVERT:
            self.lbl_shaper.configure(text="Speed limiter: pydivert missing", foreground=BAD)
        elif not self.admin:
            self.lbl_shaper.configure(text="Speed limiter: needs admin", foreground=WARN)
        elif self.shaper.error:
            self.lbl_shaper.configure(text="Speed limiter: error", foreground=BAD)
            self.set_status(f"Speed limiter: {self.shaper.error}")
        else:
            n = len(self.shaper.limits)
            self.lbl_shaper.configure(text=f"Speed limiter: on ({n} app{'s' if n != 1 else ''})",
                                      foreground=OK)

    def on_close(self):
        gaming, boosted = self.cfg["gaming"]["active"], self.cfg["boost"]["active"]
        if (gaming or boosted) and self.admin:
            what = []
            if gaming:
                what.append("A gaming mode is on, so other apps have no internet.")
            if boosted:
                what.append("Boost is on, so some background services are paused.")
            answer = messagebox.askyesnocancel(
                APP_NAME, "\n".join(what) + "\n\nGo back to normal before closing?\n"
                                            "(No keeps it as it is after LagLock closes.)", parent=self.root)
            if answer is None:
                return
            if answer:
                self.stop_gaming(then=lambda: self.stop_boost(then=self._quit))
                return
        self._quit()

    def _quit(self):
        if self._update_job:
            self.root.after_cancel(self._update_job)
        self.shaper.stop()
        self.root.destroy()


def run(admin):
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    try:  # own taskbar icon instead of Python's
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("RasmiRanjanSahoo.LagLock")
    except Exception:
        pass
    root = tk.Tk()
    try:
        root.iconbitmap(default=asset("laglock.ico"))
    except tk.TclError:
        pass
    LagLockApp(root, admin)
    root.mainloop()
