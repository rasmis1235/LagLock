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

from . import APP_NAME, AUTHOR, REPO_URL, __version__, boost, firewall, games, stream, tray, tunnel, updater
from .config import CONFIG_DIR, Config
from .shaper import HAVE_WINDIVERT, Shaper

UPDATE_EVERY_MS = 6 * 60 * 60 * 1000  # while open, look for a new version every 6 hours
GAME_GONE_CHECKS = 3                   # game not seen this many checks in a row (about 12 s) = closed
NO_GAMING = {"active": False, "mode": None, "game": None, "previous": {}}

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


def fmt_bytes(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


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

    def __init__(self, parent, title, paths, plain=False, intro=None):
        super().__init__(parent)
        self.title(title)
        self.transient(parent)
        self.geometry("760x420")
        self.minsize(480, 260)
        self.result = None
        self.plain = plain  # plain text lines, not program paths

        body = ttk.Frame(self, padding=16)
        body.pack(fill="both", expand=True)
        ttk.Label(body, style="Muted.TLabel",
                  text=intro or "One program path per line. Paste or type freely. Quotes are removed, "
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
        if self.plain:
            self.result = self.text.get("1.0", "end").splitlines()
            self.destroy()
            return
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


class TextDialog(tk.Toplevel):
    """Shows text the user can copy or save (used for the server setup script)."""

    def __init__(self, parent, title, intro, text, save_name):
        super().__init__(parent)
        self.title(title)
        self.transient(parent)
        self.geometry("760x560")
        self.text_value = text
        self.save_name = save_name
        body = ttk.Frame(self, padding=14)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text=intro, wraplength=720, justify="left").pack(anchor="w", pady=(0, 8))
        frame = ttk.Frame(body)
        frame.pack(fill="both", expand=True)
        self.txt = tk.Text(frame, wrap="none", font=("Consolas", 9), undo=False)
        sb = ttk.Scrollbar(frame, orient="vertical", command=self.txt.yview)
        self.txt.configure(yscrollcommand=sb.set)
        self.txt.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")
        self.txt.insert("1.0", text)
        self.txt.configure(state="disabled")
        buttons = ttk.Frame(body)
        buttons.pack(fill="x", pady=(10, 0))
        ttk.Button(buttons, text="Close", command=self.destroy).pack(side="right")
        ttk.Button(buttons, text="Save as…", command=self._save).pack(side="right", padx=6)
        ttk.Button(buttons, text="Copy", style="Accent.TButton", command=self._copy).pack(side="right")
        self.bind("<Escape>", lambda e: self.destroy())

    def _copy(self):
        self.clipboard_clear()
        self.clipboard_append(self.text_value)
        messagebox.showinfo(APP_NAME, "Copied.", parent=self)

    def _save(self):
        path = filedialog.asksaveasfilename(parent=self, initialfile=self.save_name,
                                            defaultextension=os.path.splitext(self.save_name)[1])
        if path:
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(self.text_value)


class TunnelDialog(tk.Toplevel):
    """Add or edit a game tunnel: your server's IP, keys and the other WireGuard settings."""

    FIELDS = [
        # key, label, hint
        ("host", "Server IP or host name", "IPv4 like 203.0.113.10, IPv6 like 2406:da1a::1, or a host name"),
        ("port", "Server port", "UDP port WireGuard listens on, usually 51820"),
        ("server_key", "Server public key", "Printed by the server setup script (wg pubkey)"),
        ("private_key", "Your private key", "Secret. Stays on this PC. Generate one or paste yours"),
        ("address", "Your tunnel address", "Your PC's address inside the tunnel, e.g. 10.66.0.2/32"),
        ("dns", "DNS (optional)", "DNS servers used while connected, e.g. 1.1.1.1"),
        ("allowed", "Send through tunnel", "0.0.0.0/0 = all IPv4 traffic (games included)"),
        ("mtu", "MTU (optional)", "1280 works on almost every network, mobile included"),
        ("keepalive", "Keepalive seconds (optional)", "25 keeps mobile and CGNAT connections open"),
        ("psk", "Preshared key (optional)", "Extra secret shared with the server; leave empty if none"),
        ("ping", "Ping test address (optional)", "Server's address inside the tunnel, e.g. 10.66.0.1"),
    ]

    def __init__(self, parent, name="", fields=None, ping="", editing=False):
        super().__init__(parent)
        self.title("Edit tunnel" if editing else "Add your server")
        self.resizable(False, False)
        self.transient(parent)
        self.result = None
        self.editing = editing
        fields = dict(fields or {})
        if not editing:
            for k, v in tunnel.DEFAULTS.items():
                fields.setdefault(k, v)
            fields.setdefault("private_key", tunnel.generate_private_key())
        fields["ping"] = ping

        body = ttk.Frame(self, padding=16)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="Your WireGuard server", style="Title.TLabel").grid(
            row=0, column=0, columnspan=3, sticky="w")
        ttk.Label(body, style="Muted.TLabel", wraplength=600, justify="left", text=(
            "Fill in your own server (a VPS or cloud VM close to the game's servers). No server yet? Fill in "
            "the name, then use \"Server setup script…\" to set one up, and paste back the key it prints.")).grid(
            row=1, column=0, columnspan=3, sticky="w", pady=(0, 10))

        self.name_var = tk.StringVar(value=name)
        ttk.Label(body, text="Name").grid(row=2, column=0, sticky="w", pady=3)
        e = ttk.Entry(body, textvariable=self.name_var, width=52)
        e.grid(row=2, column=1, sticky="w", padx=8)
        if editing:
            e.configure(state="disabled")
        ttk.Label(body, text="Letters, digits, - _ . (no spaces)", style="Muted.TLabel").grid(
            row=2, column=2, sticky="w")

        self.vars = {}
        row = 3
        for key, label, hint in self.FIELDS:
            var = tk.StringVar(value=fields.get(key, ""))
            self.vars[key] = var
            ttk.Label(body, text=label).grid(row=row, column=0, sticky="w", pady=3)
            ent = ttk.Entry(body, textvariable=var, width=52, show="•" if key in ("private_key", "psk") else "")
            ent.grid(row=row, column=1, sticky="w", padx=8)
            if key in ("private_key", "psk"):
                setattr(self, "ent_" + key, ent)
            ttk.Label(body, text=hint, style="Muted.TLabel", wraplength=300, justify="left").grid(
                row=row, column=2, sticky="w")
            row += 1
            if key == "private_key":
                keys = ttk.Frame(body)
                keys.grid(row=row, column=1, columnspan=2, sticky="w", padx=8)
                ttk.Button(keys, text="New key", command=self._new_key).pack(side="left")
                self.show_var = tk.BooleanVar(value=False)
                ttk.Checkbutton(keys, text="Show", variable=self.show_var, command=self._toggle_show).pack(
                    side="left", padx=8)
                row += 1
                ttk.Label(body, text="Your public key").grid(row=row, column=0, sticky="w", pady=3)
                self.pub_var = tk.StringVar()
                ttk.Entry(body, textvariable=self.pub_var, width=52, state="readonly").grid(
                    row=row, column=1, sticky="w", padx=8)
                pk = ttk.Frame(body)
                pk.grid(row=row, column=2, sticky="w")
                ttk.Button(pk, text="Copy", command=self._copy_pub).pack(side="left")
                ttk.Label(pk, text=" goes on the server", style="Muted.TLabel").pack(side="left")
                row += 1
        self.vars["private_key"].trace_add("write", lambda *a: self._update_pub())
        self._update_pub()

        buttons = ttk.Frame(body)
        buttons.grid(row=row, column=0, columnspan=3, sticky="ew", pady=(14, 0))
        ttk.Button(buttons, text="Server setup script…", command=self._script).pack(side="left")
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="right")
        ttk.Button(buttons, text="Save", style="Accent.TButton", command=self._ok).pack(side="right", padx=6)
        self.bind("<Escape>", lambda e: self.destroy())
        self.grab_set()

    def _new_key(self):
        if self.editing and not messagebox.askyesno(
                APP_NAME, "Make a new key pair?\n\nThe server only knows your old public key, so you must put "
                          "the new public key on the server (or run the setup script again).", parent=self):
            return
        self.vars["private_key"].set(tunnel.generate_private_key())

    def _toggle_show(self):
        show = "" if self.show_var.get() else "•"
        self.ent_private_key.configure(show=show)
        self.ent_psk.configure(show=show)

    def _update_pub(self):
        try:
            self.pub_var.set(tunnel.public_key(self.vars["private_key"].get()))
        except tunnel.TunnelError:
            self.pub_var.set("(enter a valid private key)")

    def _copy_pub(self):
        if tunnel.is_key(self.pub_var.get()):
            self.clipboard_clear()
            self.clipboard_append(self.pub_var.get())

    def _fields(self):
        return {k: v.get().strip() for k, v in self.vars.items()}

    def _script(self):
        f = self._fields()
        try:
            text = tunnel.server_script(self.pub_var.get(), f["address"] or tunnel.DEFAULTS["address"],
                                        port=int(f["port"] or 51820))
        except (tunnel.TunnelError, ValueError) as exc:
            messagebox.showerror(APP_NAME, f"Fix this first: {exc}", parent=self)
            return
        TextDialog(self, "Server setup script", (
            "1. Make a small Linux VM (Ubuntu) close to your game's servers, e.g. a free-tier cloud VM.\n"
            "2. Open UDP port " + (f["port"] or "51820") + " for IPv4 and IPv6 in its cloud firewall.\n"
            "3. Run this script on it:  sudo bash laglock-server.sh\n"
            "4. Paste the server public key and IP it prints into this window, then Save and Connect.\n"
            "The script contains only your PUBLIC key, so it is safe to copy around."),
            text, "laglock-server.sh")

    def _ok(self):
        f = self._fields()
        name = self.name_var.get().strip()
        if not tunnel.NAME_RE.match(name):
            messagebox.showerror(APP_NAME, "Name: 1-32 letters, digits or _ = + . - (no spaces).", parent=self)
            return
        try:
            text = tunnel.build_conf(f)
        except tunnel.TunnelError as exc:
            messagebox.showerror(APP_NAME, str(exc), parent=self)
            return
        ping = f["ping"] or tunnel.default_ping_target(tunnel.parse_conf(text))
        self.result = (name, text, ping)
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
        self._allowed = set()       # normcase paths allowed by the running gaming mode
        self._watching = False      # a game check is running on a thread
        self._gone = 0              # checks in a row the active game was not running
        self._auto_busy_until = 0   # no new auto start before this time (one is in progress)
        self._suppressed = None     # game the user switched off by hand while it runs
        self._hidden = False        # window hidden in the tray
        self.tray = None
        self._stream_log = []       # messages from stream threads, shown by _tick
        self.obs = stream.OBS()
        self.kit = stream.StreamKit(self.stream_settings, self.obs, log=self._stream_log.append)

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
        self._start_tray()
        root.after(300, self._check_leftover_gaming)
        root.after(800, self._startup_install_and_update)
        root.after(1200, self._start_stream_kit)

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
        ttk.Label(header, text="  block apps · limit speed · gaming modes · boost · game tunnel · stream", style="Muted.TLabel").pack(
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
        nb.add(self._build_tunnel(nb), text="  Game tunnel  ")
        nb.add(self._build_stream(nb), text="  Stream  ")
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

    # ------------------------------------------------------- tunnel tab

    def _build_tunnel(self, parent):
        tab = ttk.Frame(parent, padding=12)
        tab.columnconfigure(0, weight=3)
        tab.columnconfigure(1, weight=2)
        tab.rowconfigure(2, weight=1)

        ttk.Label(tab, text="Your tunnels", style="Title.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(tab, style="Muted.TLabel", wraplength=560, justify="left", text=(
            "Send your game's traffic through your own WireGuard server close to the game's servers, "
            "for a shorter and steadier route than your internet provider gives you.")).grid(
            row=1, column=0, sticky="w", pady=(2, 6))
        frame = ttk.Frame(tab)
        frame.grid(row=2, column=0, sticky="nsew")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        self.tv_tunnels = ttk.Treeview(frame, columns=("server", "state"), selectmode="browse")
        self.tv_tunnels.heading("#0", text="Name")
        self.tv_tunnels.heading("server", text="Server")
        self.tv_tunnels.heading("state", text="Status")
        self.tv_tunnels.column("#0", width=150)
        self.tv_tunnels.column("server", width=300)
        self.tv_tunnels.column("state", width=110, stretch=False)
        self.tv_tunnels.grid(row=0, column=0, sticky="nsew")
        self.tv_tunnels.bind("<Double-1>", lambda e: self.edit_tunnel())
        self.tv_tunnels.bind("<<TreeviewSelect>>", lambda e: self._show_tunnel_detail())

        row = ttk.Frame(tab)
        row.grid(row=3, column=0, sticky="w", pady=(6, 0))
        ttk.Button(row, text="Add your server…", style="Accent.TButton", command=self.add_tunnel).pack(side="left")
        ttk.Button(row, text="Import .conf…", command=self.import_tunnel).pack(side="left", padx=6)
        ttk.Button(row, text="Edit…", command=self.edit_tunnel).pack(side="left")
        ttk.Button(row, text="Remove", command=self.remove_tunnel).pack(side="left", padx=6)
        ttk.Button(row, text="Open folder", command=lambda: (tunnel._secure_dir(), os.startfile(tunnel.TUNNEL_DIR))
                   ).pack(side="left")

        side = ttk.Frame(tab, padding=(18, 0, 0, 0))
        side.grid(row=0, column=1, rowspan=4, sticky="nsew")
        ttk.Label(side, text="Connection", style="Title.TLabel").pack(anchor="w")
        self.lbl_tunnel_state = ttk.Label(side, style="Status.TLabel", wraplength=340, justify="left")
        self.lbl_tunnel_state.pack(anchor="w", pady=(2, 10))
        ttk.Button(side, text="🔗  Connect", style="Big.TButton", command=self.connect_tunnel).pack(fill="x")
        ttk.Label(side, text="Uses the tunnel picked on the left", style="Muted.TLabel").pack(
            anchor="w", pady=(2, 10))
        ttk.Button(side, text="⛓  Disconnect", style="Big.TButton", command=self.disconnect_tunnel).pack(fill="x")
        ttk.Label(side, text="Back to your normal internet", style="Muted.TLabel").pack(anchor="w", pady=(2, 10))
        self.lbl_tunnel_detail = ttk.Label(side, style="Muted.TLabel", wraplength=340, justify="left")
        self.lbl_tunnel_detail.pack(anchor="w")

        ttk.Separator(side).pack(fill="x", pady=10)
        prow = ttk.Frame(side)
        prow.pack(fill="x")
        ttk.Button(prow, text="Test ping", command=self.ping_tunnel).pack(side="left")
        self.lbl_ping = ttk.Label(prow, style="Muted.TLabel", wraplength=250, justify="left")
        self.lbl_ping.pack(side="left", padx=8)

        ttk.Separator(side).pack(fill="x", pady=10)
        self.lbl_wg = ttk.Label(side, wraplength=340, justify="left")
        self.lbl_wg.pack(anchor="w")
        self.btn_wg = ttk.Button(side, text="Install WireGuard", command=self.install_wireguard)
        ttk.Label(side, style="Muted.TLabel", wraplength=340, justify="left", text=(
            "The tunnel stays on after LagLock closes, like any VPN. While it is on, all your PC's traffic "
            "goes through your server: disconnect for big downloads. Gaming modes allow WireGuard "
            "automatically.")).pack(anchor="w", side="bottom", pady=(10, 0))
        self._tunnel_running = tunnel.running_tunnels()
        self._tunnel_stats = None
        self.render_tunnels()
        return tab

    def render_tunnels(self):
        keep = self.tv_tunnels.selection()
        running = set(self._tunnel_running)
        if not keep and running & set(tunnel.list_profiles()):
            keep = (sorted(running & set(tunnel.list_profiles()))[0],)
        self.tv_tunnels.delete(*self.tv_tunnels.get_children())
        for name in tunnel.list_profiles():
            try:
                conf = tunnel.parse_conf(tunnel.read_profile(name))
                server = conf["peers"][0].get("endpoint", "") if conf["peers"] else ""
            except (OSError, tunnel.TunnelError):
                server = "(can't read file)"
            self.tv_tunnels.insert("", "end", iid=name, text=name,
                                   values=(server, "● Connected" if name in running else "Off"))
        if keep and self.tv_tunnels.exists(keep[0]):
            self.tv_tunnels.selection_set(keep[0])
        elif running & set(tunnel.list_profiles()):
            self.tv_tunnels.selection_set(sorted(running & set(tunnel.list_profiles()))[0])
        elif self.tv_tunnels.get_children():
            self.tv_tunnels.selection_set(self.tv_tunnels.get_children()[0])
        self._show_tunnel_detail()

    def selected_tunnel(self):
        sel = self.tv_tunnels.selection()
        return sel[0] if sel else None

    def _show_tunnel_detail(self):
        mine = [n for n in self._tunnel_running if n in tunnel.list_profiles()]
        other = [n for n in self._tunnel_running if n not in mine]
        if mine:
            text, color = f"● Connected: {', '.join(mine)}", OK
        elif other:
            text, color = f"● Another WireGuard tunnel is on: {', '.join(other)}", WARN
        else:
            text, color = "● Not connected (normal internet)", "#374151"
        self.lbl_tunnel_state.configure(text=text, foreground=color)
        s = self._tunnel_stats
        if mine and s:
            age = s["handshake_age"]
            hs = "no handshake yet (check server IP, key and firewall)" if age is None else \
                f"last handshake {age} s ago" + ("  ⚠ server not answering" if age > 180 else "")
            self.lbl_tunnel_detail.configure(text=(
                f"Server: {s['endpoint'] or '-'}\n{hs}\n"
                f"Received {fmt_bytes(s['rx'])} · sent {fmt_bytes(s['tx'])}"))
        else:
            self.lbl_tunnel_detail.configure(text="")
        if tunnel.wireguard_exe():
            self.lbl_wg.configure(text="WireGuard for Windows: installed", foreground=OK)
            self.btn_wg.pack_forget()
        else:
            self.lbl_wg.configure(text="WireGuard for Windows is needed for the tunnel (free, official).",
                                  foreground=WARN)
            if not self.btn_wg.winfo_ismapped():
                self.btn_wg.pack(anchor="w", pady=(6, 0))

    def _refresh_tunnel_state(self):
        """Background: which tunnels run, plus live numbers for ours."""
        def work():
            running = tunnel.running_tunnels()
            mine = [n for n in running if n in tunnel.list_profiles()]
            return running, (tunnel.stats(mine[0]) if mine and self.admin else None)

        def done(result):
            running, stats = result
            changed = running != self._tunnel_running
            self._tunnel_running, self._tunnel_stats = running, stats
            if changed:
                self.render_tunnels()
            else:
                self._show_tunnel_detail()
        self.run_bg(work, done, self.status.cget("text"), exclusive=False)

    def _save_tunnel(self, name, text, ping, overwrite=False):
        tunnel.save_profile(name, text, overwrite=overwrite)
        self.cfg["tunnels"][name] = {"ping": ping}
        self.cfg.save()
        self.render_tunnels()
        self.tv_tunnels.selection_set(name)

    def add_tunnel(self):
        dlg = TunnelDialog(self.root)
        self.root.wait_window(dlg)
        if not dlg.result:
            return
        name, text, ping = dlg.result
        if name in tunnel.list_profiles() and not messagebox.askyesno(
                APP_NAME, f"A tunnel called '{name}' exists. Replace it?", parent=self.root):
            return
        try:
            self._save_tunnel(name, text, ping, overwrite=True)
        except (OSError, tunnel.TunnelError) as exc:
            messagebox.showerror(APP_NAME, str(exc), parent=self.root)
            return
        self.set_status(f"Tunnel '{name}' saved. Pick it and press Connect.")

    def import_tunnel(self):
        path = filedialog.askopenfilename(title="WireGuard config to import", parent=self.root,
                                          filetypes=[("WireGuard config", "*.conf"), ("All files", "*.*")])
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8-sig") as f:
                text = f.read()
            conf = tunnel.check_conf(tunnel.parse_conf(text))
        except (OSError, UnicodeDecodeError, tunnel.TunnelError) as exc:
            messagebox.showerror(APP_NAME, f"Can't use this file:\n{exc}", parent=self.root)
            return
        name = tunnel.clean_name(os.path.splitext(os.path.basename(path))[0])
        if name in tunnel.list_profiles() and not messagebox.askyesno(
                APP_NAME, f"A tunnel called '{name}' exists. Replace it?", parent=self.root):
            return
        try:
            self._save_tunnel(name, text, tunnel.default_ping_target(conf), overwrite=True)
        except (OSError, tunnel.TunnelError) as exc:
            messagebox.showerror(APP_NAME, str(exc), parent=self.root)
            return
        self.set_status(f"Imported '{name}'. Its keys are kept in {tunnel.TUNNEL_DIR}.")

    def edit_tunnel(self):
        name = self.selected_tunnel()
        if not name:
            return
        try:
            conf = tunnel.parse_conf(tunnel.read_profile(name))
        except (OSError, tunnel.TunnelError) as exc:
            messagebox.showerror(APP_NAME, str(exc), parent=self.root)
            return
        if len(conf["peers"]) != 1 or any(k not in ("privatekey", "address", "dns", "mtu")
                                          for k in conf["interface"]):
            if messagebox.askyesno(APP_NAME, "This file has settings the form can't show (several peers or "
                                             "extra options). Open it in Notepad instead?", parent=self.root):
                subprocess.Popen(["notepad.exe", tunnel.conf_path(name)])
            return
        ping = self.cfg["tunnels"].get(name, {}).get("ping", "")
        dlg = TunnelDialog(self.root, name, tunnel.fields_from_conf(conf), ping, editing=True)
        self.root.wait_window(dlg)
        if not dlg.result:
            return
        _, text, ping = dlg.result
        try:
            self._save_tunnel(name, text, ping, overwrite=True)
        except (OSError, tunnel.TunnelError) as exc:
            messagebox.showerror(APP_NAME, str(exc), parent=self.root)
            return
        msg = f"Tunnel '{name}' saved."
        if name in self._tunnel_running:
            msg += " Disconnect and connect again to use the changes."
        self.set_status(msg)

    def remove_tunnel(self):
        name = self.selected_tunnel()
        if not name:
            return
        if not messagebox.askyesno(APP_NAME, f"Remove tunnel '{name}'?\n\nIts keys are deleted from this PC. "
                                             "Your server is not changed.", parent=self.root):
            return

        def work():
            if name in tunnel.running_tunnels():
                tunnel.disconnect(name)
            tunnel.delete_profile(name)

        def done(_):
            self.cfg["tunnels"].pop(name, None)
            self.cfg.save()
            self._tunnel_running = [n for n in self._tunnel_running if n != name]
            self.render_tunnels()
            self.set_status(f"Tunnel '{name}' removed.")
        self.run_bg(work, done, "Removing tunnel…")

    def connect_tunnel(self):
        if not self._need_admin():
            return
        name = self.selected_tunnel()
        if not name:
            messagebox.showinfo(APP_NAME, "Add your server first, or pick a tunnel from the list.", parent=self.root)
            return
        if not tunnel.wireguard_exe():
            if messagebox.askyesno(APP_NAME, "The tunnel needs WireGuard for Windows (free, official).\n\n"
                                             "Install it now?", parent=self.root):
                self.install_wireguard(then=self.connect_tunnel)
            return
        if self.cfg["gaming"]["active"]:
            self.set_status("Tip: switching tunnels drops your connection for a few seconds. Do it between matches.")
        running = tunnel.running_tunnels()
        mine = [n for n in running if n in tunnel.list_profiles() and n != name]
        other = [n for n in running if n not in tunnel.list_profiles()]
        if other and not messagebox.askyesno(
                APP_NAME, f"Another WireGuard tunnel is on ({', '.join(other)}). Two tunnels that both carry "
                          "all traffic don't work together.\n\nTurn it off and connect?", parent=self.root):
            return

        def done(_):
            self._tunnel_running = tunnel.running_tunnels()
            self.render_tunnels()
            self._remember_tunnel(name)
            self.set_status(f"Connected to '{name}'. Press Test ping to check the route.")
            self.root.after(3000, self._refresh_tunnel_state)
        self.run_bg(lambda: tunnel.connect(name, stop_others=mine + other), done, f"Connecting '{name}'…")

    def disconnect_tunnel(self):
        if not self._need_admin():
            return
        running = [n for n in tunnel.running_tunnels() if n in tunnel.list_profiles()]
        if not running:
            self.set_status("No LagLock tunnel is connected.")
            return

        def work():
            for n in running:
                tunnel.disconnect(n)

        def done(_):
            self._tunnel_running = tunnel.running_tunnels()
            self._tunnel_stats = None
            self.render_tunnels()
            self._remember_tunnel("")
            self.set_status("Tunnel off: back to your normal internet.")
        self.run_bg(work, done, "Disconnecting…")

    def _remember_tunnel(self, name):
        """While a gaming mode is on, the tunnel in use becomes part of that game's setup."""
        game = self.cfg["gaming"].get("game") if self.cfg["gaming"]["active"] else None
        if game:
            self.cfg["game_profiles"].setdefault(game, {})["tunnel"] = name
            self.cfg.save()

    def _connect_tunnel_quiet(self, name):
        running = [n for n in tunnel.running_tunnels() if n != name]

        def done(_):
            self._tunnel_running = tunnel.running_tunnels()
            self.render_tunnels()
            self.set_status(f"Tunnel '{name}' connected for this game.")
        self.run_bg(lambda: tunnel.connect(name, stop_others=running), done, f"Connecting '{name}'…")

    def _disconnect_quiet(self, names):
        def work():
            for n in names:
                tunnel.disconnect(n)

        def done(_):
            self._tunnel_running = tunnel.running_tunnels()
            self._tunnel_stats = None
            self.render_tunnels()
            self.set_status("Game closed: gaming mode, Boost and tunnel are off.")
        self.run_bg(work, done, "Disconnecting tunnel…")

    def ping_tunnel(self):
        name = self.selected_tunnel()
        if not name:
            return
        target = self.cfg["tunnels"].get(name, {}).get("ping", "")
        if not target:
            try:
                target = tunnel.default_ping_target(tunnel.parse_conf(tunnel.read_profile(name)))
            except (OSError, tunnel.TunnelError):
                target = ""
        if name not in self._tunnel_running:
            self.lbl_ping.configure(text="Connect first: the test pings your server through the tunnel.",
                                    foreground=WARN)
            return
        self.lbl_ping.configure(text=f"Pinging {target} 10×…", foreground="#6b7280")

        def done(r):
            if not r["times"]:
                self.lbl_ping.configure(text=f"No answer from {target}. Check the ping address (Edit…) or "
                                             "the server.", foreground=BAD)
            else:
                self.lbl_ping.configure(
                    text=f"{r['avg']} ms avg (min {r['min']}, max {r['max']}), "
                         f"{r['lost']}/{r['sent']} lost", foreground=OK if r["lost"] == 0 else WARN)
        self.run_bg(lambda: tunnel.ping(target), done, "Testing ping…", exclusive=False)

    def install_wireguard(self, then=None):
        def done(_):
            self._show_tunnel_detail()
            self.set_status("WireGuard installed.")
            if then:
                then()
        if subprocess.run(["where", "winget"], capture_output=True, shell=True).returncode != 0:
            webbrowser.open(tunnel.WIREGUARD_DOWNLOAD)
            return
        self.run_bg(tunnel.install_wireguard, done, "Installing WireGuard (1-2 minutes)…")

    # ---------------------------------------------------------- boost

    def choose_boost(self):
        dlg = BoostChoiceDialog(self.root, self.cfg["boost_choice"])
        self.root.wait_window(dlg)
        if dlg.result is not None:
            self.cfg["boost_choice"] = dlg.result
            self.cfg.save()
            self.set_status("Boost choices saved" + (" (used next time you turn Boost on)."
                                                     if self.cfg["boost"]["active"] else "."))

    def start_boost(self, then=None, quiet=False):
        if not self._need_admin():
            return
        if self.cfg["boost"]["active"]:
            if not quiet:
                self.set_status("Boost is already on. Boost off first to change what it stopped.")
            if then:
                then()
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
            if notes and not quiet:
                messagebox.showinfo(APP_NAME, msg + "\n\nLeft running:\n" + "\n".join(notes[:12]), parent=self.root)
            if then:
                then()
        self.run_bg(work, done, "Turning Boost on…")

    def stop_boost(self, then=None, quiet=False):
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
            if notes and not quiet:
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
        self._suppressed = None
        self._start_gaming_for(game, mode)

    def _start_gaming_for(self, game, mode, auto=False, then=None):
        state = self.cfg["gaming"]
        always = list(self.cfg["always_allow"])
        stream_apps = self.stream_settings()["allow_apps"]

        def work():
            allowed = games.allowed_for(game, mode, always)
            if stream_apps:  # OBS & co. and LagLock's own alert bot keep internet
                allowed += stream.streaming_app_paths()
            wg = tunnel.wireguard_exe()
            if wg:  # a game tunnel's encrypted packets are sent by wireguard.exe
                allowed.append(wg)
            previous = firewall.gaming_on(allowed, state["previous"] if state["active"] else None)
            return allowed, previous

        def done(result):
            allowed, previous = result
            self._allowed = {os.path.normcase(os.path.normpath(p)) for p in allowed}
            self._gone = 0
            self.cfg["gaming"] = {"active": True, "mode": mode, "game": game["name"], "previous": previous,
                                  "auto": auto, "seen": auto,
                                  "folders": list(game.get("folders", [])),
                                  "launchers": list(game.get("launchers", []))}
            profile = self.cfg["game_profiles"].setdefault(game["name"], {})
            profile["mode"] = mode
            self.cfg["last_mode"] = mode
            self.cfg.save()
            what = "started by itself" if auto else "on"
            self.set_status(f"{MODE_LABELS[mode]} {what} for {game['name']}: {len(allowed)} programs allowed.")
            self.update_labels()
            if then:
                then()
        self.run_bg(work, done, f"Turning on {MODE_LABELS[mode]}…")

    def stop_gaming(self, then=None, by_hand=True):
        if not self._need_admin():
            return
        state = self.cfg["gaming"]
        if not state["active"]:
            self.set_status("Gaming mode is already off.")
            if then:
                then()
            return
        if by_hand and state.get("game"):
            self._suppressed = state["game"]  # don't switch it back on while that game still runs

        def done(_):
            self.cfg["gaming"] = dict(NO_GAMING)
            self.cfg.save()
            self._allowed = set()
            self.set_status("Back to normal: every app can use the internet again.")
            self.update_labels()
            if then:
                then()
        self.run_bg(lambda: firewall.gaming_off(state["previous"]), done, "Turning gaming mode off…")

    # ------------------------------------------- game start / stop watcher

    def _game_candidates(self):
        return [g for g in self.games if not games.is_not_a_game(g["name"])]

    def _watch_games(self):
        """Every 4 s (on a thread): is the active game still running, did a known game
        start, and did an always-allowed app start from a new (updated) folder?"""
        if self._watching or not self.admin:
            return
        self._watching = True
        state = dict(self.cfg["gaming"])
        auto_on = self.cfg["auto_game"]
        candidates = self._game_candidates() if (auto_on and not state["active"]) else []
        always = list(self.cfg["always_allow"])
        allowed = set(self._allowed)
        stream_dirs = [d for d in stream.STREAM_DIRS if os.path.isdir(d)] if self.stream_settings()["allow_apps"] else []

        def work():
            running = games.running_exes()
            result = {"running": None, "start": None, "new": [], "names": running}
            if state["active"]:
                game = {"folders": state.get("folders") or []}
                if game["folders"]:
                    result["running"] = games.game_is_running(game, running)
                match = games.family_matcher(always, (state.get("folders") or []) + (state.get("launchers") or []) +
                                             stream_dirs)
                new = [e for e in running if os.path.normcase(os.path.normpath(e)) not in allowed and match(e)]
                if new:
                    firewall.gaming_allow(new)
                result["new"] = new
            elif candidates:
                result["start"] = games.running_game(candidates, running)
            return result

        def done(result):
            self._watching = False
            if result is None:
                return
            self._after_watch(result)

        def work_safe():
            try:
                return work()
            except Exception:
                return None
        self.run_bg(work_safe, done, self.status.cget("text"), exclusive=False)

    def _after_watch(self, r):
        import time
        state = self.cfg["gaming"]
        if r["new"]:
            self._allowed |= {os.path.normcase(os.path.normpath(p)) for p in r["new"]}
            names = sorted({os.path.basename(p) for p in r["new"]})
            self.set_status("Allowed (app updated or new): " + ", ".join(names[:5]))
        # a game the user stopped by hand may be auto-started again once it closed
        if self._suppressed and not state["active"]:
            g = next((g for g in self.games if g["name"] == self._suppressed), None)
            if not g or not games.game_is_running(g, r["names"]):
                self._suppressed = None

        if state["active"]:
            if r["running"]:
                self._gone = 0
                if not state.get("seen"):
                    state["seen"] = True
                    self.cfg.save()
            elif r["running"] is False and state.get("seen") and self.cfg["auto_game"]:
                self._gone += 1
                if self._gone >= GAME_GONE_CHECKS and not self.busy:
                    self._gone = 0
                    self._auto_stop()
            return

        game = r["start"]
        if not game or game["name"] == self._suppressed or self.busy or time.time() < self._auto_busy_until:
            return
        self._auto_start(game)

    def _auto_start(self, game):
        import time
        profile = self.cfg["game_profiles"].get(game["name"], {})
        mode = profile.get("mode") or self.cfg["last_mode"] or "squad"
        if mode not in MODE_LABELS:
            mode = "squad"
        want_tunnel = profile.get("tunnel") or ""
        self._auto_busy_until = time.time() + 120
        self._notify(f"{game['name']} started", f"{MODE_LABELS[mode].split(' (')[0]} + Boost on." +
                     (f" Tunnel '{want_tunnel}'." if want_tunnel else ""))

        def tunnel_step():
            self._auto_busy_until = 0
            if want_tunnel and want_tunnel in tunnel.list_profiles() and tunnel.wireguard_exe() \
                    and want_tunnel not in tunnel.running_tunnels():
                self._connect_tunnel_quiet(want_tunnel)

        def boost_step():
            self.start_boost(then=tunnel_step, quiet=True)
        self._auto_scene("Live Game")
        self._start_gaming_for(game, mode, auto=True, then=boost_step)

    def _auto_stop(self):
        state = self.cfg["gaming"]
        name = state.get("game") or "The game"
        mine = [n for n in getattr(self, "_tunnel_running", []) or tunnel.running_tunnels()
                if n in tunnel.list_profiles()]
        if state.get("game"):  # remember this setup for next time
            profile = self.cfg["game_profiles"].setdefault(state["game"], {})
            profile["mode"] = state.get("mode") or profile.get("mode")
            profile["tunnel"] = mine[0] if mine else ""
            self.cfg.save()
        self._notify(f"{name} closed", "Gaming mode, Boost" + (" and tunnel" if mine else "") + " off.")

        def tunnel_step():
            if mine:
                self._disconnect_quiet(mine)
        self._auto_scene("BRB")
        self.stop_gaming(by_hand=False, then=lambda: self.stop_boost(then=tunnel_step, quiet=True))

    def _check_leftover_gaming(self):
        auto = self.cfg["gaming"].get("active") and self.cfg["gaming"].get("auto") and self.cfg["auto_game"]
        if auto:
            return  # the game watcher turns it off by itself once the game is closed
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

    # -------------------------------------------------------- stream tab

    def stream_settings(self):
        return stream.settings(self.cfg["stream"])

    def _set_stream(self, key, value):
        self.cfg["stream"] = dict(self.cfg["stream"], **{key: value})
        self.cfg.save()
        self.kit.push_state()

    def _youtube(self):
        return stream.YouTube(self.stream_settings()["client_secret"])

    def _build_stream(self, parent):
        tab = ttk.Frame(parent, padding=12)
        tab.columnconfigure(0, weight=1, uniform="s")
        tab.columnconfigure(1, weight=1, uniform="s")
        s = self.stream_settings()
        left = ttk.Frame(tab)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        right = ttk.Frame(tab)
        right.grid(row=0, column=1, sticky="nsew")

        # 1. streaming apps keep internet
        ttk.Label(left, text="Streaming apps in gaming modes", style="Title.TLabel").pack(anchor="w")
        self.stream_allow_var = tk.BooleanVar(value=s["allow_apps"])
        found = stream.installed_streaming_apps()
        ttk.Checkbutton(left, variable=self.stream_allow_var,
                        text="Keep OBS, Streamlabs, XSplit, Twitch Studio and the alert bot online",
                        command=lambda: self._set_stream("allow_apps", bool(self.stream_allow_var.get()))).pack(
            anchor="w", pady=(4, 0))
        ttk.Label(left, style="Muted.TLabel", wraplength=440, justify="left",
                  text="Found: " + (", ".join(found) if found else "no streaming app yet") +
                       ". Squad and Focus mode block everything else, so your stream never drops.").pack(
            anchor="w", pady=(2, 0))

        # 2. OBS
        ttk.Separator(left).pack(fill="x", pady=12)
        ttk.Label(left, text="OBS Studio", style="Title.TLabel").pack(anchor="w")
        self.lbl_obs = ttk.Label(left, style="Status.TLabel", text="Checking OBS…", wraplength=440, justify="left")
        self.lbl_obs.pack(anchor="w", pady=(2, 6))
        row = ttk.Frame(left)
        row.pack(fill="x")
        ttk.Button(row, text="Set up OBS connection", command=self.obs_connect).pack(side="left")
        ttk.Button(row, text="Open OBS", command=self.obs_open).pack(side="left", padx=6)
        ttk.Button(row, text="Build stream scenes", command=self.obs_build).pack(side="left")
        row = ttk.Frame(left)
        row.pack(fill="x", pady=(8, 0))
        self.scene_buttons = {}
        for name in stream.SCENES:
            b = ttk.Button(row, text=name, command=lambda n=name: self.obs_scene(n))
            b.pack(side="left", fill="x", expand=True, padx=(0, 4))
            self.scene_buttons[name] = b
        row = ttk.Frame(left)
        row.pack(fill="x", pady=(6, 0))
        ttk.Button(row, text="▶  Start streaming", style="Big.TButton",
                   command=lambda: self.obs_stream(True)).pack(side="left", fill="x", expand=True)
        ttk.Button(row, text="■  Stop streaming", style="Big.TButton",
                   command=lambda: self.obs_stream(False)).pack(side="left", fill="x", expand=True, padx=(6, 0))
        self.auto_scene_var = tk.BooleanVar(value=s["auto_scenes"])
        ttk.Checkbutton(left, variable=self.auto_scene_var,
                        text="While streaming: game starts → Live Game, game closes → BRB",
                        command=lambda: self._set_stream("auto_scenes", bool(self.auto_scene_var.get()))).pack(
            anchor="w", pady=(8, 0))
        row = ttk.Frame(left)
        row.pack(fill="x", pady=(6, 0))
        self.vertical_var = tk.BooleanVar(value=s["vertical"])
        ttk.Checkbutton(row, variable=self.vertical_var, text="Also stream vertical (YouTube Shorts feed)",
                        command=lambda: self._set_stream("vertical", bool(self.vertical_var.get()))).pack(side="left")
        ttk.Button(row, text="Set up vertical…", command=self.obs_vertical_setup).pack(side="right")
        self.lbl_vertical = ttk.Label(left, style="Muted.TLabel", wraplength=440, justify="left", text="")
        self.lbl_vertical.pack(anchor="w", pady=(2, 0))
        ttk.Label(left, style="Muted.TLabel", wraplength=440, justify="left",
                  text="Build stream scenes makes the scene collection 'LagLock Stream' (and the vertical scenes). "
                       "Set your stream key in OBS under Settings → Stream (or Connect account).").pack(
            anchor="w", pady=(6, 0))

        # 3. alerts + chat bot
        ttk.Label(right, text="YouTube alerts and chat bot", style="Title.TLabel").pack(anchor="w")
        self.lbl_bot = ttk.Label(right, style="Status.TLabel", text="", wraplength=440, justify="left")
        self.lbl_bot.pack(anchor="w", pady=(2, 6))
        row = ttk.Frame(right)
        row.pack(fill="x")
        ttk.Button(row, text="Google client file…", command=self.yt_pick_secret).pack(side="left")
        ttk.Button(row, text="Sign in to YouTube", command=self.yt_sign_in).pack(side="left", padx=6)
        ttk.Button(row, text="Sign out", command=self.yt_sign_out).pack(side="left")
        row = ttk.Frame(right)
        row.pack(fill="x", pady=(6, 0))
        ttk.Button(row, text="▶  Start alerts", style="Big.TButton", command=self.bot_start).pack(
            side="left", fill="x", expand=True)
        ttk.Button(row, text="■  Stop alerts", style="Big.TButton", command=self.bot_stop).pack(
            side="left", fill="x", expand=True, padx=(6, 0))
        self.thank_var = tk.BooleanVar(value=s["thank"])
        ttk.Checkbutton(right, variable=self.thank_var,
                        text="Thank new subscribers, Super Chats and members in live chat",
                        command=lambda: self._set_stream("thank", bool(self.thank_var.get()))).pack(anchor="w", pady=(8, 0))

        grid = ttk.Frame(right)
        grid.pack(fill="x", pady=(6, 0))
        grid.columnconfigure(1, weight=1)
        ttk.Label(grid, text="Like/subscribe reminder every").grid(row=0, column=0, sticky="w")
        self.promo_var = tk.StringVar(value=str(s["promo_min"]))
        sp = ttk.Spinbox(grid, from_=0, to=120, width=5, textvariable=self.promo_var,
                         command=lambda: self._set_stream("promo_min", self._int(self.promo_var, 15)))
        sp.grid(row=0, column=1, sticky="w", padx=6)
        sp.bind("<FocusOut>", lambda e: self._set_stream("promo_min", self._int(self.promo_var, 15)))
        ttk.Label(grid, text="min (0 = off)", style="Muted.TLabel").grid(row=0, column=2, sticky="w")
        ttk.Label(grid, text="Overlay colours").grid(row=1, column=0, sticky="w", pady=4)
        self.theme_var = tk.StringVar(value=s["theme"])
        cb = ttk.Combobox(grid, values=["fire", "purple", "ice", "green"], width=10, state="readonly",
                          textvariable=self.theme_var)
        cb.grid(row=1, column=1, sticky="w", padx=6)
        cb.bind("<<ComboboxSelected>>", lambda e: self._set_stream("theme", self.theme_var.get()))
        ttk.Label(grid, text="Tagline").grid(row=2, column=0, sticky="w")
        self.tagline_var = tk.StringVar(value=s["texts"]["tagline"])
        ent = ttk.Entry(grid, textvariable=self.tagline_var, width=26)
        ent.grid(row=2, column=1, columnspan=2, sticky="we", padx=6)
        ent.bind("<FocusOut>", lambda e: self._set_text("tagline", self.tagline_var.get()))
        ent.bind("<Return>", lambda e: self._set_text("tagline", self.tagline_var.get()))

        row = ttk.Frame(right)
        row.pack(fill="x", pady=(6, 0))
        ttk.Button(row, text="Highlight clips folder…", command=self.stream_clips).pack(side="left")
        ttk.Button(row, text="Edit texts and messages…", command=self.stream_texts).pack(side="left", padx=6)
        self.lbl_clips = ttk.Label(right, style="Muted.TLabel", wraplength=440,
                                   text=self._clips_text(s["clips"]))
        self.lbl_clips.pack(anchor="w", pady=(2, 0))

        ttk.Separator(right).pack(fill="x", pady=10)
        ttk.Label(right, text="Test an alert (only on your overlay)", style="Muted.TLabel").pack(anchor="w")
        row = ttk.Frame(right)
        row.pack(fill="x", pady=(4, 0))
        for label, kind in (("🔔 Sub", "sub"), ("💸 Super Chat", "superchat"), ("👑 Member", "member"),
                            ("👍 Likes", "like"), ("💬 Chat", "chat")):
            ttk.Button(row, text=label, command=lambda k=kind: self.kit.fake(k)).pack(
                side="left", fill="x", expand=True, padx=(0, 4))
        row = ttk.Frame(right)
        row.pack(fill="x", pady=(8, 0))
        ttk.Button(row, text="Open control panel", command=lambda: webbrowser.open(self.kit.url("control.html"))).pack(
            side="left")
        ttk.Button(row, text="Preview overlays", command=lambda: webbrowser.open(self.kit.url("screen.html?mode=starting"))).pack(
            side="left", padx=6)
        ttk.Button(row, text="Copy overlay links", command=self.stream_copy_links).pack(side="left")
        self._render_bot_label()
        return tab

    @staticmethod
    def _int(var, default):
        try:
            return max(0, int(var.get()))
        except (ValueError, tk.TclError):
            return default

    def _set_text(self, key, value):
        texts = dict(self.cfg["stream"].get("texts") or {})
        texts[key] = value
        self._set_stream("texts", texts)

    def _clips_text(self, folder):
        if not folder:
            return "No clips folder: the phone frame on Starting/BRB screens is hidden."
        n = len(stream.clip_files(folder))
        return f"Clips: {folder} ({n} videos)"

    def _start_stream_kit(self):
        try:
            self.kit.start_server()
        except OSError as e:
            self.set_status(f"Stream overlays could not start on port {self.stream_settings()['port']}: {e}")
            return
        yt = self._youtube()
        if self.cfg["stream"].get("bot_on") and yt.signed_in():
            self.kit.start_bot(yt)

    def _refresh_stream_state(self):
        if not hasattr(self, "lbl_obs"):
            return

        def done(st):
            if st.get("connected"):
                live = "● LIVE " + st["time"] if st["streaming"] else "Connected, not streaming"
                warn = "  (reconnecting…)" if st.get("reconnecting") else ""
                self.lbl_obs.configure(text=f"{live}{warn} · scene: {st['scene']} · dropped frames {st['dropped_pct']}%",
                                       foreground=BAD if st["streaming"] else OK)
                for name, b in self.scene_buttons.items():
                    b.configure(style="Accent.TButton" if stream.match_scene(name, [st["scene"]]) else "TButton")
                v = st.get("vertical")
                if v is None:
                    vtext = "Vertical: needs the free Aitum Vertical plugin (click Set up vertical…)."
                else:
                    vtext = ("Vertical: ● LIVE" if v["streaming"] else "Vertical: ready, not streaming") + \
                        (f" · scene: {v['scene']}" if v.get("scene") else "")
                self.lbl_vertical.configure(text=vtext)
            else:
                ws = stream.obs_ws_settings()
                if not stream.find_obs_exe():
                    text = "OBS Studio is not installed (free at obsproject.com)."
                elif not ws or not ws["enabled"]:
                    text = "OBS remote control is off: click Set up OBS connection."
                elif not stream.obs_running():
                    text = "OBS is closed: click Open OBS."
                else:
                    text = "Cannot reach OBS: " + st.get("error", "")
                self.lbl_obs.configure(text=text, foreground=WARN)
            self._render_bot_label()
        self.run_bg(self.obs.status, done, self.status.cget("text"), exclusive=False)

    def _render_bot_label(self):
        st = self.kit.state
        yt = self._youtube()
        if not self.stream_settings()["client_secret"]:
            text, color = "Step 1: pick your Google OAuth client file (see README → Stream).", WARN
        elif not yt.signed_in():
            text, color = "Step 2: sign in to YouTube.", WARN
        elif not self.kit.bot_running():
            text, color = "Signed in. Alerts are off.", "#6b7280"
        elif st["live"]:
            text, color = (f"● Watching {st['channel']} live · {st['viewers']} watching · {st['likes']} likes · "
                           f"API {st['quota_used']}/10000"), OK
        else:
            text, color = f"Waiting for {st['channel'] or 'your channel'} to go live…", ACCENT
        if st.get("error"):
            text += "\n" + st["error"]
            color = BAD if not st["live"] else color
        self.lbl_bot.configure(text=text, foreground=color)

    def obs_connect(self):
        if not stream.find_obs_exe():
            if messagebox.askyesno(APP_NAME, "OBS Studio is not installed. Open obsproject.com to download it "
                                             "(free)?", parent=self.root):
                webbrowser.open("https://obsproject.com/download")
            return
        ws = stream.obs_ws_settings()
        if ws and ws["enabled"]:
            self.set_status("OBS remote control is already on.")
            return
        try:
            stream.enable_obs_ws()
        except RuntimeError as e:
            messagebox.showinfo(APP_NAME, str(e), parent=self.root)
            return
        self.set_status("OBS remote control switched on. Open OBS, then click Build stream scenes.")

    def obs_open(self):
        try:
            stream.start_obs()
            self.set_status("Opening OBS…")
        except RuntimeError as e:
            messagebox.showinfo(APP_NAME, str(e), parent=self.root)

    def obs_build(self):
        st = self.obs.status()
        if not st.get("connected"):
            messagebox.showinfo(APP_NAME, "Open OBS first (and click Set up OBS connection if you have not).",
                                parent=self.root)
            return
        if st.get("streaming") and not messagebox.askyesno(
                APP_NAME, "OBS is streaming right now. Building scenes switches the scene collection and viewers "
                          "will see it. Continue?", parent=self.root):
            return
        game = self.selected_game() or {}
        exe = None
        for folder in game.get("folders", []):
            cands = [e for e in games.collect_exes([folder], limit=200) if games.is_game_exe(e)]
            if cands:
                exe = max(cands, key=lambda e: os.path.getsize(e) if os.path.exists(e) else 0)
                break
        s = self.stream_settings()

        def done(msg):
            self.set_status(msg + (f" Game capture: {os.path.basename(exe)}." if exe else
                                   " Game capture: any full-screen game."))
        self.run_bg(lambda: self.obs.setup(s["port"], exe, s["fps"], s["bitrate"]), done, "Building OBS scenes…")

    def obs_scene(self, name):
        self.run_bg(lambda: self.obs.scene(name), lambda _: self._refresh_stream_state(), f"Switching to {name}…",
                    exclusive=False)

    def obs_stream(self, on):
        if on and not messagebox.askyesno(APP_NAME, "Start streaming in OBS now? Viewers see whatever OBS shows.",
                                          parent=self.root):
            return
        s = self.stream_settings()
        vertical = bool(s["vertical"])

        def start():
            msg = ""
            yt = self._youtube()
            if yt.signed_in():  # each YouTube key needs a broadcast bound before OBS starts sending
                try:
                    yt.main_broadcast(self.obs.stream_key(), s["texts"]["live_title"], s["live_privacy"])
                except Exception:  # noqa: BLE001 - still stream; the user can start the live in Studio
                    msg = " (make the main live in YouTube Studio)"
            if vertical:
                if yt.signed_in():
                    yt.vertical_broadcast(s["texts"]["vertical_title"], s["vertical_privacy"])
                self.obs.start_stream(vertical=True)
                msg = " (+ vertical)" + msg
            else:
                self.obs.start_stream()
            return msg

        def done(msg):
            self._refresh_stream_state()
            if on:
                self.set_status("Streaming" + (msg or "") + ".")
        self.run_bg(start if on else self.obs.stop_stream, done,
                    "Starting stream…" if on else "Stopping stream…", exclusive=False)

    def obs_vertical_setup(self):
        """Install Aitum Vertical (if needed) and give it the YouTube vertical stream key."""
        if not stream.vertical_plugin_installed():
            if not messagebox.askyesno(
                    APP_NAME, "Vertical streaming needs the free Aitum Vertical plugin for OBS.\n\nDownload it now "
                              "from its official GitHub page (github.com/Aitum/obs-vertical-canvas)? LagLock checks "
                              "the download's checksum before installing.", parent=self.root):
                return
        yt = self._youtube()
        if not yt.signed_in():
            if not messagebox.askyesno(
                    APP_NAME, "You are not signed in to YouTube, so LagLock cannot make the vertical stream key. "
                              "Continue and enter the key yourself in OBS's Vertical dock (gear icon → Stream)?",
                    parent=self.root):
                return
        if stream.obs_running():
            messagebox.showinfo(APP_NAME, "Close OBS first (stop streaming, then File → Exit), then click "
                                          "Set up vertical… again.", parent=self.root)
            return

        def work():
            notes = []
            if not stream.vertical_plugin_installed():
                notes.append("Aitum Vertical " + stream.install_vertical_plugin(self._stream_log.append) + " installed.")
            if yt.signed_in():
                _, server, key = yt.vertical_stream()
                stream.set_vertical_key(server, key)
                notes.append("YouTube vertical stream key set.")
            return " ".join(notes)

        def done(msg):
            self._set_stream("vertical", True)
            self.vertical_var.set(True)
            messagebox.showinfo(APP_NAME, (msg + "\n\n" if msg else "") +
                                "Now click Open OBS, then Build stream scenes. Start streaming then also starts "
                                "the vertical stream.", parent=self.root)
        self.run_bg(work, done, "Setting up vertical streaming…")

    def _auto_scene(self, name):
        if not self.stream_settings()["auto_scenes"]:
            return

        def work():
            st = self.obs.status()
            if st.get("connected") and st.get("streaming") and not stream.match_scene(name, [st.get("scene", "")]) \
                    and any(stream.match_scene(n, [st.get("scene", "")]) for n in stream.SCENES):
                self.obs.scene(name)
                return name
            return None
        self.run_bg(work, lambda n: n and self.set_status(f"Stream switched to {n}."), self.status.cget("text"),
                    exclusive=False)

    def yt_pick_secret(self):
        path = filedialog.askopenfilename(title="Google OAuth client (client_secret.json)", parent=self.root,
                                          filetypes=[("JSON", "*.json")])
        if not path:
            return
        dest = os.path.join(CONFIG_DIR, "stream", "client_secret.json")
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        try:
            with open(path, encoding="utf-8") as f:
                data = f.read()
            stream.YouTube(path)._client()  # checks it is an OAuth client
            with open(dest, "w", encoding="utf-8") as f:
                f.write(data)
        except (OSError, RuntimeError) as e:
            messagebox.showerror(APP_NAME, str(e), parent=self.root)
            return
        self._set_stream("client_secret", dest)
        self._render_bot_label()
        self.set_status("Google client saved. Now click Sign in to YouTube.")

    def yt_sign_in(self):
        yt = self._youtube()

        def done(ch):
            self.set_status(f"Signed in to YouTube as {ch['title']} ({ch['subs']} subscribers).")
            self._render_bot_label()
        self.run_bg(yt.sign_in, done, "Sign in in your browser (pick your channel's Google account)…")

    def yt_sign_out(self):
        self.kit.stop_bot()
        self._youtube().sign_out()
        self._set_stream("bot_on", False)
        self._render_bot_label()
        self.set_status("Signed out of YouTube.")

    def bot_start(self):
        yt = self._youtube()
        if not yt.signed_in():
            messagebox.showinfo(APP_NAME, "Sign in to YouTube first.", parent=self.root)
            return
        self._start_stream_kit_server_only()
        self.kit.start_bot(yt)
        self._set_stream("bot_on", True)
        self._render_bot_label()
        self.set_status("Alerts on: LagLock waits for your live broadcast and shows its events on stream.")

    def _start_stream_kit_server_only(self):
        try:
            self.kit.start_server()
        except OSError:
            pass

    def bot_stop(self):
        self.kit.stop_bot()
        self._set_stream("bot_on", False)
        self._render_bot_label()
        self.set_status("Alerts off.")

    def stream_clips(self):
        folder = filedialog.askdirectory(title="Folder with highlight clips (.mp4)", parent=self.root)
        if folder is None:
            return
        self._set_stream("clips", os.path.normpath(folder) if folder else "")
        self.lbl_clips.configure(text=self._clips_text(self.stream_settings()["clips"]))

    def stream_texts(self):
        s = self.stream_settings()
        lines = ["# One line per text: key = text. {name}, {amount}, {likes} are filled in.", ""]
        lines += [f"{k} = {v}" for k, v in s["texts"].items()]
        dlg = BulkEditDialog(self.root, "Stream texts and chat messages", lines, plain=True,
                             intro="Overlay texts and chat messages. Keep the key before =, change the text after it.")
        self.root.wait_window(dlg)
        if dlg.result is None:
            return
        texts = {}
        for line in dlg.result:
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                if k.strip() in stream.DEFAULTS["texts"]:
                    texts[k.strip()] = v.strip()
        self._set_stream("texts", dict(self.cfg["stream"].get("texts") or {}, **texts))
        self.tagline_var.set(self.stream_settings()["texts"]["tagline"])
        self.set_status(f"Saved {len(texts)} stream texts.")

    def stream_copy_links(self):
        links = "\n".join([
            "Starting Soon: " + self.kit.url("screen.html?mode=starting&min=5"),
            "Game overlay:  " + self.kit.url("game.html"),
            "Loading:       " + self.kit.url("screen.html?mode=loading"),
            "BRB:           " + self.kit.url("screen.html?mode=brb"),
            "Ending:        " + self.kit.url("screen.html?mode=ending"),
            "Control panel: " + self.kit.url("control.html"),
        ])
        self.root.clipboard_clear()
        self.root.clipboard_append(links)
        self.set_status("Overlay links copied (Browser Source, 1920 × 1080).")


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
                       "voice app or a stream tool). The whole app is allowed, also after it updates "
                       "to a new version folder.").pack(anchor="w")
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
        ttk.Label(tab, text="Automatic", style="Title.TLabel").pack(anchor="w")
        self.auto_game_var = tk.BooleanVar(value=self.cfg["auto_game"])
        ttk.Checkbutton(tab, text="When a game starts, turn on its last gaming mode, Boost and tunnel; "
                                  "turn them all off when the game closes",
                        variable=self.auto_game_var,
                        command=lambda: self._set_flag("auto_game", self.auto_game_var)).pack(anchor="w", pady=(4, 0))
        self.close_tray_var = tk.BooleanVar(value=self.cfg["close_to_tray"])
        ttk.Checkbutton(tab, text="Closing the window keeps LagLock running in the tray (next to the clock)",
                        variable=self.close_tray_var,
                        command=lambda: self._set_flag("close_to_tray", self.close_tray_var)).pack(anchor="w", pady=4)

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

    def _set_flag(self, key, var):
        self.cfg[key] = bool(var.get())
        self.cfg.save()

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
            self.cfg["gaming"] = dict(NO_GAMING)
            self.cfg.save()
            self._allowed = set()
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
                    if self._hidden and self.tray:
                        self.tray.notify(f"{APP_NAME}: something failed", str(error))
                    else:
                        messagebox.showerror(APP_NAME, str(error), parent=self.root)
                else:
                    done(result)
        except queue.Empty:
            pass
        self.root.after(100, self._poll_results)

    _rates = {}
    _ticks = 0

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
        self._ticks += 1
        while self._stream_log:
            self.set_status(self._stream_log.pop(0))
        if self._ticks % 2 == 1:  # every 4 s: tunnel and stream status
            self._refresh_tunnel_state()
            self._refresh_stream_state()
        else:                     # every 4 s: did a game start or close?
            self._watch_games()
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
        if self.tray:
            self.tray.set_tooltip(f"{APP_NAME}: " + self.lbl_gaming.cget("text").lstrip("● "))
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

    # ---------------------------------------------------------- tray

    def _start_tray(self):
        if not tray.available():
            return
        icon = tray.TrayIcon(asset("laglock.ico"), APP_NAME, self._tray_menu, self._tray_action)
        if icon.start():
            self.tray = icon

    def _tray_menu(self):
        g, b = self.cfg["gaming"], self.cfg["boost"]
        state = (f"{MODE_LABELS[g['mode']].split(' (')[0]}: {g['game']}" if g["active"] else "Normal") + \
                ("  + Boost" if b["active"] else "")
        return [
            (f"Open {APP_NAME}", "open", True),
            (state, "open", False),
            None,
            ("Back to normal (gaming mode, Boost, tunnel off)", "normal",
             bool(g["active"] or b["active"] or self._tunnel_running)),
            ("Automatic game mode" + ("  ✓" if self.cfg["auto_game"] else ""), "toggle_auto", True),
            None,
            ("Quit", "quit", True),
        ]

    def _tray_action(self, key):
        """Called on the tray thread: hand over to the tkinter thread."""
        self._results.put((lambda _: self._do_tray_action(key), None, None, False))

    def _do_tray_action(self, key):
        if key == "open":
            self.show_window()
        elif key == "normal":
            if not self.admin:
                self.show_window()
                self._need_admin()
                return
            mine = [n for n in self._tunnel_running if n in tunnel.list_profiles()]
            self.stop_gaming(then=lambda: self.stop_boost(
                then=(lambda: self._disconnect_quiet(mine)) if mine else None, quiet=True))
        elif key == "toggle_auto":
            self.cfg["auto_game"] = not self.cfg["auto_game"]
            self.cfg.save()
            if hasattr(self, "auto_game_var"):
                self.auto_game_var.set(self.cfg["auto_game"])
        elif key == "quit":
            self.show_window()
            self.on_close(quit_app=True)

    def _notify(self, title, text):
        if self.tray:
            self.tray.notify(title, text)

    def show_window(self):
        self._hidden = False
        self.root.deiconify()
        self.root.lift()
        try:
            self.root.focus_force()
        except tk.TclError:
            pass

    def hide_window(self):
        self._hidden = True
        self.root.withdraw()
        if not self.cfg["tray_tip_shown"]:
            self.cfg["tray_tip_shown"] = True
            self.cfg.save()
            self._notify(f"{APP_NAME} is still running",
                         "It watches for your games here. Right-click the icon to quit.")

    def on_close(self, quit_app=False):
        if not quit_app and self.tray and self.cfg["close_to_tray"]:
            self.hide_window()
            return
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
        if self.tray:
            self.tray.stop()
        self.kit.stop_bot()
        self.kit.stop_server()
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
