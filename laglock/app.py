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

BG = "#0d1117"
SIDEBAR_BG = "#111622"
SURFACE = "#161b26"
SURFACE_ALT = "#1e2638"
SURFACE_HOVER = "#263047"
SURFACE_PRESS = "#2f3b56"
INPUT_BG = "#0f141e"
BORDER = "#263044"
TEXT = "#f3f4f6"
MUTED = "#94a3b8"
MUTED_DIM = "#64748b"

ACCENT = "#7c3aed"
ACCENT_HOVER = "#8b5cf6"
ACCENT_DARK = "#6d28d9"
ACCENT_SOFT = "#2b1e4a"
ACCENT_TEXT = "#a78bfa"
OK = "#22c55e"
WARN = "#f59e0b"
BAD = "#ef4444"


def apply_dark_titlebar(win):
    """Ask Windows DWM to use a dark title bar matching the app theme."""
    try:
        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id()) or win.winfo_id()
        val = ctypes.c_int(1)
        for attr in (20, 19):
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(val), ctypes.sizeof(val))
    except Exception:
        pass


def _prepare_dialog(win, title, parent=None, geometry=None, minsize=None, resizable=(True, True)):
    win.title(title)
    win.configure(bg=BG)
    if parent is not None:
        win.transient(parent)
    if geometry:
        win.geometry(geometry)
    if minsize:
        win.minsize(*minsize)
    win.resizable(*resizable)
    try:
        win.iconbitmap(default=asset("laglock.ico"))
    except tk.TclError:
        pass
    apply_dark_titlebar(win)


def _make_card(parent, title=None, subtitle=None, padding=14, wraplength=540):
    """Create a bordered dark card; returns (outer_frame, inner_frame)."""
    outer = tk.Frame(parent, bg=SURFACE, highlightbackground=BORDER, highlightthickness=1, bd=0)
    inner = ttk.Frame(outer, style="Card.TFrame", padding=padding)
    inner.pack(fill="both", expand=True)
    if title or subtitle:
        head = ttk.Frame(inner, style="Card.TFrame")
        head.pack(fill="x", pady=(0, 8))
        if title:
            ttk.Label(head, text=title, style="CardTitle.TLabel").pack(anchor="w")
        if subtitle:
            ttk.Label(head, text=subtitle, style="CardMuted.TLabel", wraplength=wraplength, justify="left").pack(
                anchor="w", pady=(2, 0))
    return outer, inner


def _style_text_widget(widget):
    widget.configure(
        bg=INPUT_BG, fg=TEXT, insertbackground=TEXT,
        selectbackground=ACCENT, selectforeground="#ffffff",
        relief="flat", bd=0, highlightthickness=1,
        highlightbackground=BORDER, highlightcolor=ACCENT,
        padx=8, pady=6,
    )


def _style_listbox(widget):
    widget.configure(
        bg=INPUT_BG, fg=TEXT,
        selectbackground=ACCENT, selectforeground="#ffffff",
        relief="flat", bd=0, highlightthickness=1,
        highlightbackground=BORDER, highlightcolor=ACCENT,
    )


class ScrollableFrame(ttk.Frame):
    """Vertical scroll container whose inner frame matches the viewport width."""

    def __init__(self, parent, bg=BG):
        super().__init__(parent)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self.vsb = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.vsb.set)
        self.inner = ttk.Frame(self.canvas)
        self._win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.vsb.pack(side="right", fill="y")

        self.inner.bind("<Configure>", self._on_inner_configure)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        for w in (self, self.canvas, self.inner):
            w.bind("<Enter>", self._bind_wheel, add="+")
            w.bind("<Leave>", self._unbind_wheel, add="+")

    def _on_inner_configure(self, _event=None):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas_configure(self, event):
        self.canvas.itemconfigure(self._win, width=event.width)

    def _bind_wheel(self, _event=None):
        self.canvas.bind_all("<MouseWheel>", self._on_wheel)

    def _unbind_wheel(self, _event=None):
        self.canvas.unbind_all("<MouseWheel>")

    def _on_wheel(self, event):
        bbox = self.canvas.bbox("all")
        if bbox and (bbox[3] - bbox[1]) > self.canvas.winfo_height():
            self.canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")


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
        _prepare_dialog(self, title, parent=parent, geometry="780x440", minsize=(480, 280))
        self.result = None
        self.plain = plain  # plain text lines, not program paths

        body = ttk.Frame(self, padding=16)
        body.pack(fill="both", expand=True)
        ttk.Label(body, style="Muted.TLabel", wraplength=730, justify="left",
                  text=intro or "One program path per line. Paste or type freely. Quotes are removed, "
                                "lines starting with # are ignored, %VARIABLES% are expanded.").pack(anchor="w")

        box = ttk.Frame(body)
        box.pack(fill="both", expand=True, pady=10)
        self.text = tk.Text(box, wrap="none", undo=True, font=("Consolas", 10))
        _style_text_widget(self.text)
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
        ttk.Button(buttons, text="Save", style="Accent.TButton", command=self._ok).pack(side="right", padx=(0, 8))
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
        _prepare_dialog(self, title, parent=parent, geometry="840x500", minsize=(540, 320))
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
        search = ttk.Entry(top, textvariable=self.filter_var, width=26)
        search.pack(side="right")
        ttk.Label(top, text="Search  ", style="Muted.TLabel").pack(side="right")

        card, box = _make_card(body, padding=1)
        card.pack(fill="both", expand=True, pady=10)
        box.rowconfigure(0, weight=1)
        box.columnconfigure(0, weight=1)
        self.tv = ttk.Treeview(box, columns=("name", "path"), show="headings", selectmode="extended")
        self.tv.heading("name", text="Program")
        self.tv.heading("path", text="Path")
        self.tv.column("name", width=210, stretch=False)
        self.tv.column("path", width=560)
        self.tv.tag_configure("online", foreground=OK)
        ys = ttk.Scrollbar(box, orient="vertical", command=self.tv.yview)
        self.tv.configure(yscrollcommand=ys.set)
        self.tv.grid(row=0, column=0, sticky="nsew")
        ys.grid(row=0, column=1, sticky="ns")
        self.tv.bind("<Double-1>", lambda e: self._ok())

        buttons = ttk.Frame(body)
        buttons.pack(fill="x")
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="right")
        ttk.Button(buttons, text="Add selected", style="Accent.TButton", command=self._ok).pack(
            side="right", padx=(0, 8))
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
            self.tv.insert("", "end", iid=exe, tags=("online",) if online else (),
                           values=(("● " if online else "   ") + os.path.basename(exe), exe))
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
        _prepare_dialog(self, "Boost mode - what to stop", parent=parent, geometry="880x620", minsize=(620, 440))
        self.result = None
        choice = boost.resolve_choice(choice)

        body = ttk.Frame(self, padding=16)
        body.pack(fill="both", expand=True)
        ttk.Label(body, style="Muted.TLabel", wraplength=820, justify="left",
                  text="Click a row to switch it on or off. Nothing is disabled or uninstalled: services are only "
                       "stopped until Boost off (or a restart), and closed sync apps are reopened.").pack(anchor="w")

        card, box = _make_card(body, padding=1)
        card.pack(fill="both", expand=True, pady=10)
        box.rowconfigure(0, weight=1)
        box.columnconfigure(0, weight=1)
        self.tv = ttk.Treeview(box, columns=("on", "why"), selectmode="none")
        self.tv.heading("#0", text="What")
        self.tv.heading("on", text="Stop")
        self.tv.heading("why", text="Why it is safe")
        self.tv.column("#0", width=310)
        self.tv.column("on", width=60, stretch=False, anchor="center")
        self.tv.column("why", width=440)
        self.tv.tag_configure("group", foreground=ACCENT_TEXT, font=("Segoe UI Semibold", 10))
        ys = ttk.Scrollbar(box, orient="vertical", command=self.tv.yview)
        self.tv.configure(yscrollcommand=ys.set)
        self.tv.grid(row=0, column=0, sticky="nsew")
        ys.grid(row=0, column=1, sticky="ns")

        def add(group, iid, label, why, on):
            self.tv.insert(group, "end", iid=iid, text=label, values=(self.ON if on else self.OFF, why))

        self.tv.insert("", "end", iid="g:svc", text="Windows services", open=True, tags=("group",))
        for name, label, why, _ in boost.SERVICES:
            add("g:svc", "svc:" + name, f"{label}  ({name})", why, name in choice["services"])
        self.tv.insert("", "end", iid="g:app", text="Background apps", open=True, tags=("group",))
        for name, label, why, _, _ in boost.APPS:
            add("g:app", "app:" + name, f"{label}  ({name})", why, name in choice["apps"])
        self.tv.insert("", "end", iid="g:pwr", text="Power", open=True, tags=("group",))
        add("g:pwr", "pwr", "High / Ultimate performance power plan",
            "Previous plan comes back with Boost off", choice["power"])
        self.tv.bind("<Button-1>", self._toggle)

        ttk.Label(body, text="More programs to close (exe names, one per line, e.g. steamwebhelper.exe):",
                  style="Muted.TLabel").pack(anchor="w")
        self.extra = tk.Text(body, height=3, font=("Consolas", 10))
        _style_text_widget(self.extra)
        self.extra.pack(fill="x", pady=(4, 10))
        self.extra.insert("1.0", "\n".join(choice["custom_apps"]))

        buttons = ttk.Frame(body)
        buttons.pack(fill="x")
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="right")
        ttk.Button(buttons, text="Save", style="Accent.TButton", command=self._ok).pack(side="right", padx=(0, 8))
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
        _prepare_dialog(self, f"Speed limit - {app_name}", parent=parent, resizable=(False, False))
        self.result = None
        self.down = tk.IntVar(value=down)
        self.up = tk.IntVar(value=up)

        outer = ttk.Frame(self, padding=16)
        outer.pack(fill="both", expand=True)
        card, body = _make_card(outer, title=app_name, subtitle="0 means no limit.", padding=16)
        card.pack(fill="both", expand=True)

        grid = ttk.Frame(body, style="Card.TFrame")
        grid.pack(fill="x")
        for row, (label, var) in enumerate((("Download (KB/s)", self.down), ("Upload (KB/s)", self.up))):
            ttk.Label(grid, text=label, style="Card.TLabel").grid(row=row, column=0, sticky="w", pady=6)
            ttk.Spinbox(grid, from_=0, to=1_000_000, increment=50, textvariable=var, width=12).grid(
                row=row, column=1, sticky="w", padx=10)
            box = ttk.Combobox(grid, values=[p[0] for p in self.PRESETS], state="readonly", width=11)
            box.set("Quick pick")
            box.grid(row=row, column=2)
            box.bind("<<ComboboxSelected>>",
                     lambda e, b=box, v=var: v.set(dict(self.PRESETS)[b.get()]))

        buttons = ttk.Frame(outer)
        buttons.pack(fill="x", pady=(14, 0))
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="right")
        ttk.Button(buttons, text="Apply", style="Accent.TButton", command=self._ok).pack(side="right", padx=(0, 8))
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
        _prepare_dialog(self, title, parent=parent, geometry="780x580", minsize=(520, 360))
        self.text_value = text
        self.save_name = save_name
        body = ttk.Frame(self, padding=16)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text=intro, wraplength=730, justify="left", style="Muted.TLabel").pack(
            anchor="w", pady=(0, 10))
        frame = ttk.Frame(body)
        frame.pack(fill="both", expand=True)
        self.txt = tk.Text(frame, wrap="none", font=("Consolas", 9), undo=False)
        _style_text_widget(self.txt)
        sb = ttk.Scrollbar(frame, orient="vertical", command=self.txt.yview)
        self.txt.configure(yscrollcommand=sb.set)
        self.txt.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")
        self.txt.insert("1.0", text)
        self.txt.configure(state="disabled")
        buttons = ttk.Frame(body)
        buttons.pack(fill="x", pady=(12, 0))
        ttk.Button(buttons, text="Close", command=self.destroy).pack(side="right")
        ttk.Button(buttons, text="Save as…", command=self._save).pack(side="right", padx=8)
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

    def __init__(self, parent, name="", fields=None, ping="", editing=False, game_folders=()):
        super().__init__(parent)
        _prepare_dialog(self, "Edit tunnel" if editing else "Add your server", parent=parent,
                        geometry="940x660", minsize=(740, 480))
        self.result = None
        self.editing = editing
        self.game_folders = list(game_folders)
        fields = dict(fields or {})
        if not editing:
            for k, v in tunnel.DEFAULTS.items():
                fields.setdefault(k, v)
            fields.setdefault("private_key", tunnel.generate_private_key())
        fields["ping"] = ping

        outer = ttk.Frame(self, padding=16)
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text="Your WireGuard server", style="Title.TLabel").pack(anchor="w")
        ttk.Label(outer, style="Muted.TLabel", wraplength=880, justify="left", text=(
            "Fill in your own server (a VPS or cloud VM close to the game's servers). No server yet? Fill in "
            "the name, then use \"Server setup script…\" to set one up, and paste back the key it prints.")).pack(
            anchor="w", pady=(2, 10))

        card, card_inner = _make_card(outer, padding=0)
        card.pack(fill="both", expand=True)
        sf = ScrollableFrame(card_inner, bg=SURFACE)
        sf.configure(style="Card.TFrame")
        sf.inner.configure(style="Card.TFrame", padding=14)
        sf.pack(fill="both", expand=True)
        body = sf.inner

        self.name_var = tk.StringVar(value=name)
        ttk.Label(body, text="Name", style="Card.TLabel").grid(row=0, column=0, sticky="w", pady=4)
        e = ttk.Entry(body, textvariable=self.name_var, width=48)
        e.grid(row=0, column=1, sticky="w", padx=10)
        if editing:
            e.configure(state="disabled")
        ttk.Label(body, text="Letters, digits, - _ . (no spaces)", style="CardMuted.TLabel").grid(
            row=0, column=2, sticky="w")

        self.vars = {}
        row = 1
        for key, label, hint in self.FIELDS:
            var = tk.StringVar(value=fields.get(key, ""))
            self.vars[key] = var
            ttk.Label(body, text=label, style="Card.TLabel").grid(row=row, column=0, sticky="w", pady=4)
            ent = ttk.Entry(body, textvariable=var, width=48, show="•" if key in ("private_key", "psk") else "")
            ent.grid(row=row, column=1, sticky="w", padx=10)
            if key in ("private_key", "psk"):
                setattr(self, "ent_" + key, ent)
            ttk.Label(body, text=hint, style="CardMuted.TLabel", wraplength=310, justify="left").grid(
                row=row, column=2, sticky="w")
            row += 1
            if key == "private_key":
                keys = ttk.Frame(body, style="Card.TFrame")
                keys.grid(row=row, column=1, columnspan=2, sticky="w", padx=10, pady=(0, 4))
                ttk.Button(keys, text="New key", command=self._new_key).pack(side="left")
                self.show_var = tk.BooleanVar(value=False)
                ttk.Checkbutton(keys, text="Show", variable=self.show_var, style="Card.TCheckbutton",
                                command=self._toggle_show).pack(side="left", padx=10)
                row += 1
                ttk.Label(body, text="Your public key", style="Card.TLabel").grid(row=row, column=0, sticky="w", pady=4)
                self.pub_var = tk.StringVar()
                ttk.Entry(body, textvariable=self.pub_var, width=48, state="readonly").grid(
                    row=row, column=1, sticky="w", padx=10)
                pk = ttk.Frame(body, style="Card.TFrame")
                pk.grid(row=row, column=2, sticky="w")
                ttk.Button(pk, text="Copy", command=self._copy_pub).pack(side="left")
                ttk.Label(pk, text=" goes on the server", style="CardMuted.TLabel").pack(side="left", padx=(4, 0))
                row += 1
            elif key == "allowed":
                split_bar = ttk.Frame(body, style="Card.TFrame")
                split_bar.grid(row=row, column=1, columnspan=2, sticky="w", padx=10, pady=(0, 6))
                ttk.Button(split_bar, text="All traffic", command=lambda: self.vars["allowed"].set("0.0.0.0/0")).pack(
                    side="left")
                self.region_var = tk.StringVar(value=tunnel.AWS_GAME_REGIONS[0][0])
                rcb = ttk.Combobox(split_bar, values=[r[0] for r in tunnel.AWS_GAME_REGIONS],
                                   textvariable=self.region_var, state="readonly", width=34)
                rcb.pack(side="left", padx=(6, 4))
                self.btn_aws_split = ttk.Button(split_bar, text="Use AWS ranges", command=self._fill_aws_split)
                self.btn_aws_split.pack(side="left")
                ttk.Button(split_bar, text="Learn from running game", command=self._learn_split).pack(
                    side="left", padx=(6, 0))
                row += 1
        self.vars["private_key"].trace_add("write", lambda *a: self._update_pub())
        self._update_pub()

        buttons = ttk.Frame(outer)
        buttons.pack(fill="x", pady=(12, 0))
        ttk.Button(buttons, text="Server setup script…", command=self._script).pack(side="left")
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="right")
        ttk.Button(buttons, text="Save", style="Accent.TButton", command=self._ok).pack(side="right", padx=(0, 8))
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

    def _fill_aws_split(self):
        region = dict(tunnel.AWS_GAME_REGIONS).get(self.region_var.get(), "ap-south-1")
        host = self.vars["host"].get().strip()
        self.btn_aws_split.configure(state="disabled", text="Fetching…")

        def worker():
            try:
                cidrs = tunnel.fetch_aws_region_cidrs(region, endpoint_host=host)
                self.after(0, lambda: self._apply_split_result(cidrs, None))
            except Exception as exc:
                self.after(0, lambda e=str(exc): self._apply_split_result(None, e))

        threading.Thread(target=worker, daemon=True).start()

    def _apply_split_result(self, cidrs, err):
        if not self.winfo_exists():
            return
        self.btn_aws_split.configure(state="normal", text="Use AWS ranges")
        if err:
            messagebox.showerror(APP_NAME, err, parent=self)
        elif cidrs:
            self.vars["allowed"].set(cidrs)

    def _learn_split(self):
        if not self.game_folders:
            messagebox.showinfo(APP_NAME, "Pick a game in the Gaming mode tab (or start it) first.", parent=self)
            return
        host = self.vars["host"].get().strip()
        try:
            learned = tunnel.learn_game_cidrs(self.game_folders, endpoint_host=host)
        except tunnel.TunnelError as exc:
            messagebox.showerror(APP_NAME, str(exc), parent=self)
            return
        if not learned:
            messagebox.showinfo(APP_NAME, "No active public game IPv4 connections found right now. "
                                           "Join a match lobby first, then click Learn again.", parent=self)
            return
        cur = [c for c in tunnel.split_list(self.vars["allowed"].get()) if c != "0.0.0.0/0"]
        merged = tunnel.exclude_endpoint(cur + tunnel.split_list(learned), host)
        self.vars["allowed"].set(", ".join(merged))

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


class StarDialog(tk.Toplevel):
    """Polite one-time prompt inviting users to star LagLock on GitHub."""

    def __init__(self, parent):
        super().__init__(parent)
        _prepare_dialog(self, f"Support {APP_NAME}", parent=parent, resizable=(False, False))
        outer = ttk.Frame(self, padding=18)
        outer.pack(fill="both", expand=True)
        card, body = _make_card(outer, padding=18)
        card.pack(fill="both", expand=True)

        top = ttk.Frame(body, style="Card.TFrame")
        top.pack(fill="x")
        try:
            self._icon = tk.PhotoImage(file=asset("laglock-256.png")).subsample(5, 5)
            tk.Label(top, image=self._icon, bg=SURFACE, bd=0).pack(side="left", padx=(0, 14))
        except tk.TclError:
            pass
        txt = ttk.Frame(top, style="Card.TFrame")
        txt.pack(side="left", fill="x", expand=True)
        ttk.Label(txt, text=f"Enjoying {APP_NAME}?", style="CardTitle.TLabel").pack(anchor="w")
        ttk.Label(
            txt, style="CardMuted.TLabel", wraplength=320, justify="left",
            text="LagLock is 100% free and open-source.\nIf it keeps your ping steady, a ⭐ on GitHub helps other "
                 "gamers find it!",
        ).pack(anchor="w", pady=(4, 0))

        buttons = ttk.Frame(outer)
        buttons.pack(fill="x", pady=(14, 0))
        ttk.Button(buttons, text="Maybe later", command=self.destroy).pack(side="right")
        ttk.Button(buttons, text="⭐ Star on GitHub", style="Accent.TButton", command=self._star).pack(
            side="right", padx=(0, 8))
        self.bind("<Escape>", lambda e: self.destroy())
        self.grab_set()

    def _star(self):
        webbrowser.open(REPO_URL)
        self.destroy()


class LagLockApp:
    def __init__(self, root, admin, start_hidden=False):
        self.root = root
        self.admin = admin
        self.cfg = Config()
        self.shaper = Shaper()
        self.shaper.set_limits(self.cfg["limits"])
        self.games = []
        self.net_apps = {}          # exe path -> exe name, programs seen using the network
        self.net_conns = {}         # exe name (lower) -> active remote connection count
        self.manual = set()         # programs added with "Add program…"
        self._pinging = False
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
        root.geometry("1120x760")
        root.minsize(900, 640)
        root.configure(bg=BG)
        try:
            root.iconbitmap(default=asset("laglock.ico"))
        except tk.TclError:
            pass
        apply_dark_titlebar(root)
        self._style()
        self._build()

        if admin:
            self.shaper.start()
        self.refresh_games()
        self._poll_results()
        self._tick()
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self._start_tray()
        if start_hidden and self.tray:
            self._hidden = True
            root.withdraw()
        root.after(300, self._check_leftover_gaming)
        root.after(800, lambda: self._startup_install_and_update(prompt_install=not start_hidden))
        root.after(1200, self._start_stream_kit)
        self._star_job = None if (start_hidden or self.cfg["star_asked"]) else root.after(25000, self._maybe_ask_star)

    # -------------------------------------------------------------- look

    def _style(self):
        s = ttk.Style(self.root)
        if "clam" in s.theme_names():
            s.theme_use("clam")
        base = ("Segoe UI", 10)
        self.root.option_add("*Listbox.Font", base)
        self.root.option_add("*TCombobox*Listbox.Font", base)
        self.root.option_add("*TCombobox*Listbox.background", SURFACE_ALT)
        self.root.option_add("*TCombobox*Listbox.foreground", TEXT)
        self.root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
        self.root.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")

        s.configure(".", background=BG, foreground=TEXT, fieldbackground=INPUT_BG,
                    bordercolor=BORDER, darkcolor=BORDER, lightcolor=BORDER,
                    troughcolor=SURFACE, selectbackground=ACCENT, selectforeground="#ffffff",
                    font=base, focuscolor=ACCENT)
        s.configure("TFrame", background=BG)
        s.configure("Card.TFrame", background=SURFACE)
        s.configure("Sidebar.TFrame", background=SIDEBAR_BG)
        s.configure("TLabel", background=BG, foreground=TEXT)
        s.configure("Card.TLabel", background=SURFACE, foreground=TEXT)
        s.configure("Title.TLabel", background=BG, foreground=TEXT, font=("Segoe UI Semibold", 13))
        s.configure("CardTitle.TLabel", background=SURFACE, foreground=TEXT, font=("Segoe UI Semibold", 12))
        s.configure("Brand.TLabel", background=SIDEBAR_BG, foreground=TEXT, font=("Segoe UI", 16, "bold"))
        s.configure("AboutBrand.TLabel", background=SURFACE, foreground=TEXT, font=("Segoe UI", 22, "bold"))
        s.configure("Muted.TLabel", background=BG, foreground=MUTED, font=("Segoe UI", 9))
        s.configure("CardMuted.TLabel", background=SURFACE, foreground=MUTED, font=("Segoe UI", 9))
        s.configure("FooterMuted.TLabel", background=SIDEBAR_BG, foreground=MUTED, font=("Segoe UI", 9))
        s.configure("Link.TLabel", background=BG, foreground=ACCENT_TEXT, font=("Segoe UI Semibold", 9))
        s.configure("CardLink.TLabel", background=SURFACE, foreground=ACCENT_TEXT, font=("Segoe UI Semibold", 9))
        s.configure("FooterLink.TLabel", background=SIDEBAR_BG, foreground=ACCENT_TEXT, font=("Segoe UI Semibold", 9))
        s.configure("Status.TLabel", background=SURFACE, foreground=TEXT, font=("Segoe UI Semibold", 9))
        s.configure("Pill.TLabel", background=SURFACE, foreground=TEXT, font=("Segoe UI Semibold", 9))
        s.configure("Section.TLabel", background=BG, foreground=TEXT, font=("Segoe UI Semibold", 15))

        s.configure("TButton", background=SURFACE_ALT, foreground=TEXT, bordercolor=BORDER,
                    darkcolor=SURFACE_ALT, lightcolor=SURFACE_ALT, padding=(12, 6),
                    relief="flat", focusthickness=0, font=("Segoe UI Semibold", 9))
        s.map("TButton",
              background=[("pressed", SURFACE_PRESS), ("active", SURFACE_HOVER), ("disabled", SURFACE)],
              bordercolor=[("active", "#3b4966"), ("disabled", BORDER)],
              foreground=[("disabled", MUTED_DIM)])

        s.configure("Accent.TButton", background=ACCENT, foreground="#ffffff", bordercolor=ACCENT,
                    darkcolor=ACCENT, lightcolor=ACCENT, padding=(12, 6),
                    relief="flat", focusthickness=0, font=("Segoe UI Semibold", 9))
        s.map("Accent.TButton",
              background=[("pressed", ACCENT_DARK), ("active", ACCENT_HOVER), ("disabled", ACCENT_SOFT)],
              bordercolor=[("active", ACCENT_HOVER)],
              foreground=[("disabled", MUTED)])

        s.configure("Big.TButton", background=SURFACE_ALT, foreground=TEXT, bordercolor=BORDER,
                    darkcolor=SURFACE_ALT, lightcolor=SURFACE_ALT, padding=(14, 10),
                    relief="flat", focusthickness=0, font=("Segoe UI Semibold", 10))
        s.map("Big.TButton",
              background=[("pressed", SURFACE_PRESS), ("active", SURFACE_HOVER)],
              bordercolor=[("active", "#475569")])

        s.configure("PrimaryBig.TButton", background=ACCENT, foreground="#ffffff", bordercolor=ACCENT,
                    darkcolor=ACCENT, lightcolor=ACCENT, padding=(14, 10),
                    relief="flat", focusthickness=0, font=("Segoe UI Semibold", 10))
        s.map("PrimaryBig.TButton",
              background=[("pressed", ACCENT_DARK), ("active", ACCENT_HOVER)],
              bordercolor=[("active", ACCENT_HOVER)])

        s.configure("StopBig.TButton", background="#28161d", foreground="#fca5a5", bordercolor="#5b2331",
                    darkcolor="#28161d", lightcolor="#28161d", padding=(14, 10),
                    relief="flat", focusthickness=0, font=("Segoe UI Semibold", 10))
        s.map("StopBig.TButton",
              background=[("pressed", "#451a26"), ("active", "#3a1b25")],
              bordercolor=[("active", BAD)],
              foreground=[("active", "#ffffff")])

        s.configure("TEntry", fieldbackground=INPUT_BG, foreground=TEXT, bordercolor=BORDER,
                    lightcolor=INPUT_BG, darkcolor=INPUT_BG, insertcolor=TEXT, padding=(8, 5))
        s.map("TEntry", bordercolor=[("focus", ACCENT)], lightcolor=[("focus", ACCENT)],
              darkcolor=[("focus", ACCENT)], fieldbackground=[("disabled", SURFACE)])

        s.configure("TSpinbox", fieldbackground=INPUT_BG, background=SURFACE_ALT, foreground=TEXT,
                    bordercolor=BORDER, lightcolor=BORDER, darkcolor=BORDER, arrowcolor=MUTED, padding=(6, 4))
        s.map("TSpinbox", bordercolor=[("focus", ACCENT)], arrowcolor=[("active", TEXT)])

        s.configure("TCombobox", fieldbackground=INPUT_BG, background=SURFACE_ALT, foreground=TEXT,
                    bordercolor=BORDER, lightcolor=BORDER, darkcolor=BORDER, arrowcolor=MUTED, padding=(6, 4))
        s.map("TCombobox",
              fieldbackground=[("readonly", INPUT_BG)],
              foreground=[("readonly", TEXT)],
              selectbackground=[("readonly", INPUT_BG)],
              selectforeground=[("readonly", TEXT)],
              bordercolor=[("focus", ACCENT)],
              arrowcolor=[("active", TEXT)])

        s.configure("TCheckbutton", background=BG, foreground=TEXT, indicatorbackground=INPUT_BG,
                    indicatorforeground=ACCENT, indicatorcolor=INPUT_BG, focusthickness=0, padding=(2, 3))
        s.map("TCheckbutton",
              background=[("active", BG)],
              indicatorbackground=[("selected", ACCENT), ("active", SURFACE_HOVER)],
              indicatorcolor=[("selected", ACCENT), ("active", SURFACE_HOVER)],
              foreground=[("disabled", MUTED_DIM)])

        s.configure("Card.TCheckbutton", background=SURFACE, foreground=TEXT, indicatorbackground=INPUT_BG,
                    indicatorforeground=ACCENT, indicatorcolor=INPUT_BG, focusthickness=0, padding=(2, 3))
        s.map("Card.TCheckbutton",
              background=[("active", SURFACE)],
              indicatorbackground=[("selected", ACCENT), ("active", SURFACE_HOVER)],
              indicatorcolor=[("selected", ACCENT), ("active", SURFACE_HOVER)],
              foreground=[("disabled", MUTED_DIM)])

        s.configure("Treeview", background=SURFACE, fieldbackground=SURFACE, foreground=TEXT,
                    bordercolor=SURFACE, lightcolor=SURFACE, darkcolor=SURFACE,
                    rowheight=28, font=base, relief="flat", borderwidth=0)
        s.configure("Treeview.Heading", background=SURFACE_ALT, foreground=MUTED,
                    bordercolor=BORDER, lightcolor=SURFACE_ALT, darkcolor=SURFACE_ALT,
                    relief="flat", padding=(8, 6), font=("Segoe UI Semibold", 9))
        s.map("Treeview",
              background=[("selected", ACCENT_SOFT)],
              foreground=[("selected", "#ffffff")])
        s.map("Treeview.Heading",
              background=[("active", SURFACE_HOVER)],
              foreground=[("active", TEXT)])

        s.configure("Vertical.TScrollbar", background=SURFACE_ALT, troughcolor=SURFACE,
                    bordercolor=SURFACE, lightcolor=SURFACE_ALT, darkcolor=SURFACE_ALT,
                    arrowcolor=MUTED, relief="flat", gripcount=0)
        s.map("Vertical.TScrollbar", background=[("active", SURFACE_HOVER), ("pressed", ACCENT)])
        s.configure("Horizontal.TScrollbar", background=SURFACE_ALT, troughcolor=SURFACE,
                    bordercolor=SURFACE, lightcolor=SURFACE_ALT, darkcolor=SURFACE_ALT,
                    arrowcolor=MUTED, relief="flat", gripcount=0)
        s.map("Horizontal.TScrollbar", background=[("active", SURFACE_HOVER), ("pressed", ACCENT)])
        s.configure("TSeparator", background=BORDER)

    def _build(self):
        # Top header bar
        header_wrap = tk.Frame(self.root, bg=SIDEBAR_BG)
        header_wrap.pack(fill="x")
        header = tk.Frame(header_wrap, bg=SIDEBAR_BG, padx=16, pady=10)
        header.pack(fill="x")

        brand = tk.Frame(header, bg=SIDEBAR_BG)
        brand.pack(side="left")
        try:
            self._header_logo = tk.PhotoImage(file=asset("laglock-256.png")).subsample(9, 9)
            tk.Label(brand, image=self._header_logo, bg=SIDEBAR_BG, bd=0).pack(side="left", padx=(0, 10))
        except tk.TclError:
            pass
        ttk.Label(brand, text=APP_NAME, style="Brand.TLabel").pack(side="left")
        tk.Label(brand, text=f"v{__version__}", bg=ACCENT_SOFT, fg=ACCENT_TEXT,
                 font=("Segoe UI Semibold", 8), padx=7, pady=2).pack(side="left", padx=(8, 0), pady=(2, 0))

        pills = tk.Frame(header, bg=SIDEBAR_BG)
        pills.pack(side="right")
        gaming_pill = tk.Frame(pills, bg=SURFACE, highlightbackground=BORDER, highlightthickness=1, padx=10, pady=4)
        gaming_pill.pack(side="right")
        self.lbl_gaming = ttk.Label(gaming_pill, style="Pill.TLabel")
        self.lbl_gaming.pack()
        shaper_pill = tk.Frame(pills, bg=SURFACE, highlightbackground=BORDER, highlightthickness=1, padx=10, pady=4)
        shaper_pill.pack(side="right", padx=(0, 8))
        self.lbl_shaper = ttk.Label(shaper_pill, style="Pill.TLabel")
        self.lbl_shaper.pack()

        tk.Frame(header_wrap, height=1, bg=BORDER).pack(fill="x")

        if not self.admin:
            warn_box = tk.Frame(self.root, bg="#28141a", highlightbackground="#7f1d1d", highlightthickness=1,
                                padx=14, pady=6)
            warn_box.pack(fill="x", padx=14, pady=(10, 0))
            tk.Label(warn_box, bg="#28141a", fg="#fca5a5", font=("Segoe UI Semibold", 9), anchor="w",
                     text="⚠  Not running as administrator — blocking, speed limits, gaming modes and Boost are disabled. "
                          "Start LagLock with run.bat or 'Run as administrator'.").pack(fill="x")

        # Main workspace: left navigation rail + content pages
        body = tk.Frame(self.root, bg=BG)
        body.pack(fill="both", expand=True)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)

        sidebar = tk.Frame(body, bg=SIDEBAR_BG, width=196)
        sidebar.grid(row=0, column=0, sticky="ns")
        sidebar.grid_propagate(False)
        tk.Frame(body, width=1, bg=BORDER).grid(row=0, column=0, sticky="nse")

        nav_top = tk.Frame(sidebar, bg=SIDEBAR_BG, pady=12, padx=10)
        nav_top.pack(fill="x")
        nav_bottom = tk.Frame(sidebar, bg=SIDEBAR_BG, pady=12, padx=10)
        nav_bottom.pack(side="bottom", fill="x")
        tk.Frame(sidebar, height=1, bg=BORDER).pack(side="bottom", fill="x", padx=12)

        self._pages = {}
        self._nav_items = {}
        self._active_tab = None

        content = ttk.Frame(body)
        content.grid(row=0, column=1, sticky="nsew")
        content.rowconfigure(0, weight=1)
        content.columnconfigure(0, weight=1)

        tabs = [
            ("gaming", "🎮", "Gaming mode", self._build_gaming, nav_top),
            ("tunnel", "🛡", "Game tunnel", self._build_tunnel, nav_top),
            ("stream", "📡", "Stream", self._build_stream, nav_top),
            ("apps", "🌐", "Apps", self._build_apps, nav_top),
            ("settings", "⚙", "Settings", self._build_settings, nav_bottom),
            ("about", "ℹ", "About", self._build_about, nav_bottom),
        ]
        for idx, (key, icon, label, builder, nav_parent) in enumerate(tabs, start=1):
            page = builder(content)
            page.grid(row=0, column=0, sticky="nsew")
            self._pages[key] = page
            self._nav_items[key] = self._make_nav_item(nav_parent, key, icon, label)
            self.root.bind(f"<Control-Key-{idx}>", lambda _e, k=key: self._select_tab(k))

        self._select_tab("gaming")

        # Footer status bar
        footer_wrap = tk.Frame(self.root, bg=SIDEBAR_BG)
        footer_wrap.pack(fill="x", side="bottom")
        tk.Frame(footer_wrap, height=1, bg=BORDER).pack(fill="x")
        footer = tk.Frame(footer_wrap, bg=SIDEBAR_BG, padx=16, pady=6)
        footer.pack(fill="x")
        tk.Label(footer, text="●", bg=SIDEBAR_BG, fg=ACCENT_TEXT, font=("Segoe UI", 8)).pack(side="left", padx=(0, 6))
        self.status = ttk.Label(footer, style="FooterMuted.TLabel", text="Ready.")
        self.status.pack(side="left", fill="x", expand=True)
        credit = ttk.Label(footer, text=f"{APP_NAME} by {AUTHOR}", style="FooterLink.TLabel", cursor="hand2")
        credit.pack(side="right")
        credit.bind("<Button-1>", lambda e: webbrowser.open(REPO_URL))

    def _make_nav_item(self, parent, key, icon, label):
        row = tk.Frame(parent, bg=SIDEBAR_BG, cursor="hand2")
        row.pack(fill="x", pady=2)
        bar = tk.Frame(row, bg=SIDEBAR_BG, width=3)
        bar.pack(side="left", fill="y")
        inner = tk.Frame(row, bg=SIDEBAR_BG, padx=10, pady=8)
        inner.pack(side="left", fill="x", expand=True)
        ico = tk.Label(inner, text=icon, bg=SIDEBAR_BG, fg=MUTED, font=("Segoe UI Emoji", 10), width=2)
        ico.pack(side="left")
        lbl = tk.Label(inner, text=label, bg=SIDEBAR_BG, fg=MUTED, font=("Segoe UI Semibold", 10), anchor="w")
        lbl.pack(side="left", padx=(6, 0), fill="x", expand=True)

        def on_click(_e=None):
            self._select_tab(key)

        def on_enter(_e=None):
            if self._active_tab != key:
                for w in (row, inner, ico, lbl):
                    w.configure(bg=SURFACE)

        def on_leave(_e=None):
            if self._active_tab != key:
                for w in (row, inner, ico, lbl):
                    w.configure(bg=SIDEBAR_BG)

        for w in (row, bar, inner, ico, lbl):
            w.bind("<Button-1>", on_click)
            w.bind("<Enter>", on_enter)
            w.bind("<Leave>", on_leave)
        return (row, bar, inner, ico, lbl)

    def _select_tab(self, key):
        if key not in self._pages:
            return
        self._active_tab = key
        self._pages[key].tkraise()
        for k, (row, bar, inner, ico, lbl) in self._nav_items.items():
            active = k == key
            bg = SURFACE_ALT if active else SIDEBAR_BG
            fg = TEXT if active else MUTED
            bar.configure(bg=ACCENT if active else SIDEBAR_BG)
            for w in (row, inner, ico, lbl):
                w.configure(bg=bg)
            ico.configure(fg=ACCENT_TEXT if active else MUTED)
            lbl.configure(fg=fg)

    # ------------------------------------------------------- gaming tab

    def _build_gaming(self, parent):
        tab = ttk.Frame(parent, padding=16)
        tab.columnconfigure(0, weight=3)
        tab.columnconfigure(1, weight=2, minsize=330)
        tab.rowconfigure(0, weight=1)

        left_card, left = _make_card(tab, padding=14)
        left_card.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        left.rowconfigure(1, weight=1)
        left.columnconfigure(0, weight=1)

        top = ttk.Frame(left, style="Card.TFrame")
        top.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        ttk.Label(top, text="Your games", style="CardTitle.TLabel").pack(side="left")
        self.lbl_games_count = ttk.Label(top, text="", style="CardMuted.TLabel")
        self.lbl_games_count.pack(side="left", padx=(8, 0), pady=(2, 0))
        self.game_filter_var = tk.StringVar()
        self.game_filter_var.trace_add("write", lambda *a: self._render_games())
        ttk.Entry(top, textvariable=self.game_filter_var, width=22).pack(side="right")
        ttk.Label(top, text="Search  ", style="CardMuted.TLabel").pack(side="right")

        frame = ttk.Frame(left, style="Card.TFrame")
        frame.grid(row=1, column=0, sticky="nsew")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        self.tv_games = ttk.Treeview(frame, columns=("source", "folder"), selectmode="browse")
        self.tv_games.heading("#0", text="Game")
        self.tv_games.heading("source", text="From")
        self.tv_games.heading("folder", text="Folder")
        self.tv_games.column("#0", width=190)
        self.tv_games.column("source", width=70, stretch=False)
        self.tv_games.column("folder", width=200)
        self.tv_games.tag_configure("odd", background="#191f2c")
        self.tv_games.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(frame, orient="vertical", command=self.tv_games.yview)
        sb.grid(row=0, column=1, sticky="ns")
        self.tv_games.configure(yscrollcommand=sb.set)
        self.tv_games.bind("<Double-1>", lambda e: self.start_gaming("focus"))

        row = ttk.Frame(left, style="Card.TFrame")
        row.grid(row=2, column=0, sticky="ew", pady=(10, 0))
        ttk.Button(row, text="Rescan", command=self.refresh_games).pack(side="left")
        ttk.Button(row, text="Add game folder…", command=self.add_game).pack(side="left", padx=6)
        ttk.Button(row, text="Hide from list", command=self.hide_game).pack(side="left")

        side = ttk.Frame(tab)
        side.grid(row=0, column=1, sticky="nsew")

        mode_card, mode_box = _make_card(
            side, title="Start a mode",
            subtitle="Pick a game, then a mode. Every other program loses internet until you go back to normal. "
                     "The game's launcher and anti-cheat stay allowed.",
            padding=14, wraplength=290,
        )
        mode_card.pack(fill="x")

        ttk.Button(mode_box, text="🎧  Squad mode", style="PrimaryBig.TButton",
                   command=lambda: self.start_gaming("squad")).pack(fill="x")
        ttk.Label(mode_box, text="Game + Discord + browsers", style="CardMuted.TLabel").pack(
            anchor="w", pady=(3, 10))
        ttk.Button(mode_box, text="🎯  Focus mode", style="PrimaryBig.TButton",
                   command=lambda: self.start_gaming("focus")).pack(fill="x")
        ttk.Label(mode_box, text="Game only. Nothing else gets online.", style="CardMuted.TLabel").pack(
            anchor="w", pady=(3, 12))
        tk.Frame(mode_box, height=1, bg=BORDER).pack(fill="x", pady=(0, 12))
        ttk.Button(mode_box, text="⏹  Back to normal", style="StopBig.TButton", command=self.stop_gaming).pack(
            fill="x")
        self.lbl_mode_detail = ttk.Label(mode_box, style="CardMuted.TLabel", wraplength=290, justify="left")
        self.lbl_mode_detail.pack(anchor="w", pady=(10, 0))

        boost_card, boost_box = _make_card(
            side, title="Boost mode",
            subtitle="Frees CPU, disk and RAM: pauses safe background services, closes sync apps and updaters, "
                     "uses the fastest power plan. Works with or without a gaming mode.",
            padding=14, wraplength=290,
        )
        boost_card.pack(fill="x", pady=(12, 0))
        brow = ttk.Frame(boost_box, style="Card.TFrame")
        brow.pack(fill="x")
        ttk.Button(brow, text="⚡  Boost on", style="PrimaryBig.TButton", command=self.start_boost).pack(
            side="left", fill="x", expand=True)
        ttk.Button(brow, text="↩  Boost off", style="StopBig.TButton", command=self.stop_boost).pack(
            side="left", fill="x", expand=True, padx=(8, 0))
        link = ttk.Label(boost_box, text="Choose what Boost stops…", style="CardLink.TLabel", cursor="hand2")
        link.pack(anchor="w", pady=(10, 0))
        link.bind("<Button-1>", lambda e: self.choose_boost())
        return tab

    # ------------------------------------------------------- tunnel tab

    def _build_tunnel(self, parent):
        tab = ttk.Frame(parent, padding=16)
        tab.columnconfigure(0, weight=3)
        tab.columnconfigure(1, weight=2, minsize=330)
        tab.rowconfigure(0, weight=1)

        left_card, left = _make_card(
            tab, title="Your tunnels",
            subtitle="Send your game's traffic through your own WireGuard server close to the game's servers, "
                     "for a shorter and steadier route than your internet provider gives you.",
            padding=14, wraplength=440,
        )
        left_card.grid(row=0, column=0, sticky="nsew", padx=(0, 12))

        frame = ttk.Frame(left, style="Card.TFrame")
        frame.pack(fill="both", expand=True)
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        self.tv_tunnels = ttk.Treeview(frame, columns=("server", "state"), selectmode="browse")
        self.tv_tunnels.heading("#0", text="Name")
        self.tv_tunnels.heading("server", text="Server")
        self.tv_tunnels.heading("state", text="Status")
        self.tv_tunnels.column("#0", width=130)
        self.tv_tunnels.column("server", width=210)
        self.tv_tunnels.column("state", width=95, stretch=False)
        self.tv_tunnels.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(frame, orient="vertical", command=self.tv_tunnels.yview)
        sb.grid(row=0, column=1, sticky="ns")
        self.tv_tunnels.configure(yscrollcommand=sb.set)
        self.tv_tunnels.bind("<Double-1>", lambda e: self.edit_tunnel())
        self.tv_tunnels.bind("<<TreeviewSelect>>", lambda e: self._show_tunnel_detail())

        row = ttk.Frame(left, style="Card.TFrame")
        row.pack(fill="x", pady=(10, 0))
        ttk.Button(row, text="Add your server…", style="Accent.TButton", command=self.add_tunnel).pack(side="left")
        ttk.Button(row, text="Import .conf…", command=self.import_tunnel).pack(side="left", padx=6)
        ttk.Button(row, text="Edit…", command=self.edit_tunnel).pack(side="left")
        ttk.Button(row, text="Remove", command=self.remove_tunnel).pack(side="left", padx=6)
        ttk.Button(row, text="Open folder", command=lambda: (tunnel._secure_dir(), os.startfile(tunnel.TUNNEL_DIR))
                   ).pack(side="left")

        side = ttk.Frame(tab)
        side.grid(row=0, column=1, sticky="nsew")

        conn_card, conn = _make_card(side, title="Connection", padding=14)
        conn_card.pack(fill="x")
        self.lbl_tunnel_state = ttk.Label(conn, style="Status.TLabel", wraplength=290, justify="left")
        self.lbl_tunnel_state.pack(anchor="w", pady=(0, 10))
        ttk.Button(conn, text="🔗  Connect", style="PrimaryBig.TButton", command=self.connect_tunnel).pack(fill="x")
        ttk.Label(conn, text="Uses the tunnel picked on the left", style="CardMuted.TLabel").pack(
            anchor="w", pady=(3, 10))
        ttk.Button(conn, text="⛓  Disconnect", style="StopBig.TButton", command=self.disconnect_tunnel).pack(fill="x")
        ttk.Label(conn, text="Back to your normal internet", style="CardMuted.TLabel").pack(anchor="w", pady=(3, 10))
        self.lbl_tunnel_detail = ttk.Label(conn, style="CardMuted.TLabel", wraplength=290, justify="left")
        self.lbl_tunnel_detail.pack(anchor="w")

        tk.Frame(conn, height=1, bg=BORDER).pack(fill="x", pady=12)
        prow = ttk.Frame(conn, style="Card.TFrame")
        prow.pack(fill="x")
        ttk.Button(prow, text="Test ping", command=self.ping_tunnel).pack(side="left")
        self.live_ping_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(prow, text="Live monitor", variable=self.live_ping_var, style="Card.TCheckbutton",
                        command=self._toggle_live_ping).pack(side="left", padx=(8, 0))
        self.lbl_ping = ttk.Label(conn, style="CardMuted.TLabel", wraplength=290, justify="left")
        self.lbl_ping.pack(anchor="w", pady=(6, 0))

        wg_card, wg_box = _make_card(side, title="WireGuard for Windows", padding=14)
        wg_card.pack(fill="both", expand=True, pady=(12, 0))
        self.lbl_wg = ttk.Label(wg_box, style="Card.TLabel", wraplength=290, justify="left")
        self.lbl_wg.pack(anchor="w")
        wg_btn_slot = ttk.Frame(wg_box, style="Card.TFrame")
        wg_btn_slot.pack(anchor="w", fill="x")
        self.btn_wg = ttk.Button(wg_btn_slot, text="Install WireGuard", style="Accent.TButton",
                                 command=self.install_wireguard)
        ttk.Label(wg_box, style="CardMuted.TLabel", wraplength=290, justify="left", text=(
            "The tunnel stays on after LagLock closes, like any VPN. While it is on, all your PC's traffic "
            "goes through your server: disconnect for big downloads. Gaming modes allow WireGuard "
            "automatically.")).pack(anchor="w", side="bottom", pady=(12, 0))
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
            text, color = "● Not connected (normal internet)", MUTED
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

    def _tunnel_game_folders(self):
        sel = self.selected_game()
        if sel and sel.get("folders"):
            return sel["folders"]
        return [f for g in self._game_candidates() for f in g.get("folders", [])]

    def add_tunnel(self):
        dlg = TunnelDialog(self.root, game_folders=self._tunnel_game_folders())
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
        dlg = TunnelDialog(self.root, name, tunnel.fields_from_conf(conf), ping, editing=True,
                           game_folders=self._tunnel_game_folders())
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

    def _tunnel_ping_target(self, name):
        target = self.cfg["tunnels"].get(name, {}).get("ping", "")
        if not target:
            try:
                target = tunnel.default_ping_target(tunnel.parse_conf(tunnel.read_profile(name)))
            except (OSError, tunnel.TunnelError):
                target = ""
        return target

    def _toggle_live_ping(self):
        if self.live_ping_var.get():
            self._run_ping_sample(count=3)
        else:
            self.lbl_ping.configure(text="")

    def _run_ping_sample(self, count=10):
        if self._pinging:
            return
        name = self.selected_tunnel()
        if not name:
            return
        target = self._tunnel_ping_target(name)
        if name not in self._tunnel_running:
            target = "1.1.1.1" if count < 10 else ""
            if not target:
                self.lbl_ping.configure(text="Connect first: the test pings your server through the tunnel.",
                                        foreground=WARN)
                return
        self._pinging = True
        if count >= 10:
            self.lbl_ping.configure(text=f"Pinging {target} {count}×…", foreground=MUTED)

        def work():
            return tunnel.ping(target, count=count)

        def done(r):
            self._pinging = False
            if not r["times"]:
                self.lbl_ping.configure(
                    text=f"No answer from {target}. Check the ping address (Edit…) or the server.",
                    foreground=BAD)
            else:
                jit = r.get("jitter")
                jit_txt = f" · ±{jit} ms jitter" if jit is not None else ""
                via = "tunnel" if name in self._tunnel_running else "direct"
                self.lbl_ping.configure(
                    text=f"{r['avg']} ms avg (min {r['min']}, max {r['max']}){jit_txt} · "
                         f"{r['lost']}/{r['sent']} lost ({via})",
                    foreground=OK if r["lost"] == 0 else WARN)

        def work_safe():
            try:
                return work()
            finally:
                self._pinging = False

        self.run_bg(work_safe, done, self.status.cget("text") if count < 10 else "Testing ping…", exclusive=False)

    def ping_tunnel(self):
        self._run_ping_sample(count=10)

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
            self._render_games(select_active=True)
            self.set_status(f"Found {len(result)} games.")
        self.run_bg(work, done, "Scanning for games…", exclusive=False)

    def _render_games(self, select_active=False):
        keep = self.tv_games.selection()
        query = self.game_filter_var.get().strip().lower() if hasattr(self, "game_filter_var") else ""
        self.tv_games.delete(*self.tv_games.get_children())
        shown = 0
        for i, g in enumerate(self.games):
            folder = g["folders"][0] if g["folders"] else ""
            if query and query not in g["name"].lower() and query not in g["source"].lower() \
                    and query not in folder.lower():
                continue
            tag = ("odd",) if shown % 2 == 1 else ()
            self.tv_games.insert("", "end", iid=str(i), text=g["name"], values=(g["source"], folder), tags=tag)
            shown += 1
        if hasattr(self, "lbl_games_count"):
            total = len(self.games)
            self.lbl_games_count.configure(
                text=f"{shown}/{total} games" if query else f"{total} game{'s' if total != 1 else ''}")
        if select_active:
            active = self.cfg["gaming"].get("game")
            for i, g in enumerate(self.games):
                if g["name"] == active and self.tv_games.exists(str(i)):
                    self.tv_games.selection_set(str(i))
                    self.tv_games.see(str(i))
                    return
        if keep and self.tv_games.exists(keep[0]):
            self.tv_games.selection_set(keep[0])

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
        sf = ScrollableFrame(parent, bg=BG)
        tab = sf.inner
        tab.configure(padding=16)
        tab.columnconfigure(0, weight=1, uniform="s")
        tab.columnconfigure(1, weight=1, uniform="s")
        s = self.stream_settings()

        guide_card, guide_box = _make_card(tab, padding=(14, 10))
        guide_card.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 12))
        ttk.Label(guide_box, text="Setup checklist:", style="CardTitle.TLabel").pack(side="left", padx=(0, 14))
        self.lbl_step_obs = ttk.Label(guide_box, text="○ 1. Connect OBS", style="CardMuted.TLabel")
        self.lbl_step_obs.pack(side="left")
        ttk.Label(guide_box, text="   →   ", style="CardMuted.TLabel").pack(side="left")
        self.lbl_step_scenes = ttk.Label(guide_box, text="○ 2. Build stream scenes", style="CardMuted.TLabel")
        self.lbl_step_scenes.pack(side="left")
        ttk.Label(guide_box, text="   →   ", style="CardMuted.TLabel").pack(side="left")
        self.lbl_step_yt = ttk.Label(guide_box, text="○ 3. Sign in to YouTube", style="CardMuted.TLabel")
        self.lbl_step_yt.pack(side="left")

        left = ttk.Frame(tab)
        left.grid(row=1, column=0, sticky="nsew", padx=(0, 8))
        right = ttk.Frame(tab)
        right.grid(row=1, column=1, sticky="nsew", padx=(8, 0))

        # 1. streaming apps keep internet
        apps_card, apps_box = _make_card(left, title="Streaming apps in gaming modes", padding=14)
        apps_card.pack(fill="x")
        self.stream_allow_var = tk.BooleanVar(value=s["allow_apps"])
        found = stream.installed_streaming_apps()
        ttk.Checkbutton(apps_box, variable=self.stream_allow_var, style="Card.TCheckbutton",
                        text="Keep OBS, Streamlabs, XSplit, Twitch Studio and the alert bot online",
                        command=lambda: self._set_stream("allow_apps", bool(self.stream_allow_var.get()))).pack(
            anchor="w")
        ttk.Label(apps_box, style="CardMuted.TLabel", wraplength=360, justify="left",
                  text="Found: " + (", ".join(found) if found else "no streaming app yet") +
                       ". Squad and Focus mode block everything else, so your stream never drops.").pack(
            anchor="w", pady=(6, 0))

        # 2. OBS
        obs_card, obs_box = _make_card(left, title="OBS Studio", padding=14)
        obs_card.pack(fill="x", pady=(12, 0))
        self.lbl_obs = ttk.Label(obs_box, style="Status.TLabel", text="Checking OBS…", wraplength=360, justify="left")
        self.lbl_obs.pack(anchor="w", pady=(0, 8))
        row = ttk.Frame(obs_box, style="Card.TFrame")
        row.pack(fill="x")
        ttk.Button(row, text="Set up OBS connection", command=self.obs_connect).pack(side="left")
        ttk.Button(row, text="Open OBS", command=self.obs_open).pack(side="left", padx=6)
        ttk.Button(row, text="Build stream scenes", command=self.obs_build).pack(side="left")
        row = ttk.Frame(obs_box, style="Card.TFrame")
        row.pack(fill="x", pady=(10, 0))
        self.scene_buttons = {}
        for idx, name in enumerate(stream.SCENES):
            b = ttk.Button(row, text=name, command=lambda n=name: self.obs_scene(n))
            b.pack(side="left", fill="x", expand=True, padx=(0 if idx == 0 else 4, 0))
            self.scene_buttons[name] = b
        row = ttk.Frame(obs_box, style="Card.TFrame")
        row.pack(fill="x", pady=(10, 0))
        ttk.Button(row, text="▶  Start streaming", style="PrimaryBig.TButton",
                   command=lambda: self.obs_stream(True)).pack(side="left", fill="x", expand=True)
        ttk.Button(row, text="■  Stop streaming", style="StopBig.TButton",
                   command=lambda: self.obs_stream(False)).pack(side="left", fill="x", expand=True, padx=(8, 0))
        self.auto_scene_var = tk.BooleanVar(value=s["auto_scenes"])
        ttk.Checkbutton(obs_box, variable=self.auto_scene_var, style="Card.TCheckbutton",
                        text="While streaming: game starts → Live Game, game closes → BRB",
                        command=lambda: self._set_stream("auto_scenes", bool(self.auto_scene_var.get()))).pack(
            anchor="w", pady=(10, 0))
        row = ttk.Frame(obs_box, style="Card.TFrame")
        row.pack(fill="x", pady=(6, 0))
        self.vertical_var = tk.BooleanVar(value=s["vertical"])
        ttk.Checkbutton(row, variable=self.vertical_var, style="Card.TCheckbutton",
                        text="Also stream vertical (YouTube Shorts)",
                        command=lambda: self._set_stream("vertical", bool(self.vertical_var.get()))).pack(side="left")
        ttk.Button(row, text="Set up vertical…", command=self.obs_vertical_setup).pack(side="right")
        self.lbl_vertical = ttk.Label(obs_box, style="CardMuted.TLabel", wraplength=360, justify="left", text="")
        self.lbl_vertical.pack(anchor="w", pady=(4, 0))
        ttk.Label(obs_box, style="CardMuted.TLabel", wraplength=360, justify="left",
                  text="Build stream scenes makes the scene collection 'LagLock Stream' (and the vertical scenes). "
                       "Set your stream key in OBS under Settings → Stream (or Connect account).").pack(
            anchor="w", pady=(8, 0))

        # 3. alerts + chat bot
        bot_card, bot_box = _make_card(right, title="YouTube alerts and chat bot", padding=14)
        bot_card.pack(fill="x")
        self.lbl_bot = ttk.Label(bot_box, style="Status.TLabel", text="", wraplength=360, justify="left")
        self.lbl_bot.pack(anchor="w", pady=(0, 8))
        row = ttk.Frame(bot_box, style="Card.TFrame")
        row.pack(fill="x")
        ttk.Button(row, text="Google client file…", command=self.yt_pick_secret).pack(side="left")
        ttk.Button(row, text="Sign in to YouTube", style="Accent.TButton", command=self.yt_sign_in).pack(
            side="left", padx=6)
        ttk.Button(row, text="Sign out", command=self.yt_sign_out).pack(side="left")
        row = ttk.Frame(bot_box, style="Card.TFrame")
        row.pack(fill="x", pady=(10, 0))
        ttk.Button(row, text="▶  Start alerts", style="PrimaryBig.TButton", command=self.bot_start).pack(
            side="left", fill="x", expand=True)
        ttk.Button(row, text="■  Stop alerts", style="StopBig.TButton", command=self.bot_stop).pack(
            side="left", fill="x", expand=True, padx=(8, 0))
        self.thank_var = tk.BooleanVar(value=s["thank"])
        ttk.Checkbutton(bot_box, variable=self.thank_var, style="Card.TCheckbutton",
                        text="Thank new subscribers, Super Chats and members in live chat",
                        command=lambda: self._set_stream("thank", bool(self.thank_var.get()))).pack(
            anchor="w", pady=(10, 0))

        grid = ttk.Frame(bot_box, style="Card.TFrame")
        grid.pack(fill="x", pady=(8, 0))
        grid.columnconfigure(1, weight=1)
        ttk.Label(grid, text="Like/subscribe reminder every", style="Card.TLabel").grid(row=0, column=0, sticky="w")
        self.promo_var = tk.StringVar(value=str(s["promo_min"]))
        sp = ttk.Spinbox(grid, from_=0, to=120, width=6, textvariable=self.promo_var,
                         command=lambda: self._set_stream("promo_min", self._int(self.promo_var, 15)))
        sp.grid(row=0, column=1, sticky="w", padx=8)
        sp.bind("<FocusOut>", lambda e: self._set_stream("promo_min", self._int(self.promo_var, 15)))
        ttk.Label(grid, text="min (0 = off)", style="CardMuted.TLabel").grid(row=0, column=2, sticky="w")
        ttk.Label(grid, text="Overlay colours", style="Card.TLabel").grid(row=1, column=0, sticky="w", pady=6)
        self.theme_var = tk.StringVar(value=s["theme"])
        cb = ttk.Combobox(grid, values=["fire", "purple", "ice", "green"], width=11, state="readonly",
                          textvariable=self.theme_var)
        cb.grid(row=1, column=1, sticky="w", padx=8)
        cb.bind("<<ComboboxSelected>>", lambda e: self._set_stream("theme", self.theme_var.get()))
        ttk.Label(grid, text="Tagline", style="Card.TLabel").grid(row=2, column=0, sticky="w")
        self.tagline_var = tk.StringVar(value=s["texts"]["tagline"])
        ent = ttk.Entry(grid, textvariable=self.tagline_var, width=22)
        ent.grid(row=2, column=1, columnspan=2, sticky="we", padx=8)
        ent.bind("<FocusOut>", lambda e: self._set_text("tagline", self.tagline_var.get()))
        ent.bind("<Return>", lambda e: self._set_text("tagline", self.tagline_var.get()))

        row = ttk.Frame(bot_box, style="Card.TFrame")
        row.pack(fill="x", pady=(10, 0))
        ttk.Button(row, text="Highlight clips folder…", command=self.stream_clips).pack(side="left")
        ttk.Button(row, text="Edit texts and messages…", command=self.stream_texts).pack(side="left", padx=6)
        self.lbl_clips = ttk.Label(bot_box, style="CardMuted.TLabel", wraplength=360,
                                   text=self._clips_text(s["clips"]))
        self.lbl_clips.pack(anchor="w", pady=(6, 0))

        test_card, test_box = _make_card(right, title="Test & overlays",
                                         subtitle="Trigger a sample alert on your local overlay only.",
                                         padding=14, wraplength=360)
        test_card.pack(fill="x", pady=(12, 0))
        alerts_grid = ttk.Frame(test_box, style="Card.TFrame")
        alerts_grid.pack(fill="x")
        for idx, (label, kind) in enumerate((("🔔 Sub", "sub"), ("💸 Super Chat", "superchat"),
                                             ("👑 Member", "member"), ("👍 Likes", "like"), ("💬 Chat", "chat"))):
            r, c = divmod(idx, 3)
            alerts_grid.columnconfigure(c, weight=1)
            ttk.Button(alerts_grid, text=label, command=lambda k=kind: self.kit.fake(k)).grid(
                row=r, column=c, sticky="ew", padx=(0 if c == 0 else 4, 0), pady=(0 if r == 0 else 6, 0))
        row = ttk.Frame(test_box, style="Card.TFrame")
        row.pack(fill="x", pady=(10, 0))
        ttk.Button(row, text="Open control panel", command=lambda: webbrowser.open(self.kit.url("control.html"))).pack(
            side="left")
        ttk.Button(row, text="Preview overlays",
                   command=lambda: webbrowser.open(self.kit.url("screen.html?mode=starting"))).pack(side="left", padx=6)
        ttk.Button(row, text="Copy overlay links", command=self.stream_copy_links).pack(side="left")
        self._render_bot_label()
        return sf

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
            connected = bool(st.get("connected"))
            if hasattr(self, "lbl_step_obs"):
                self.lbl_step_obs.configure(
                    text="✓ 1. OBS connected" if connected else "○ 1. Connect OBS",
                    foreground=OK if connected else MUTED)
                scenes_ok = connected and any(
                    stream.match_scene(n, [st.get("scene", "")]) for n in stream.SCENES)
                self.lbl_step_scenes.configure(
                    text="✓ 2. Scenes ready" if scenes_ok else "○ 2. Build stream scenes",
                    foreground=OK if scenes_ok else MUTED)
            if connected:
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
            text, color = "Signed in. Alerts are off.", MUTED
        elif st["live"]:
            text, color = (f"● Watching {st['channel']} live · {st['viewers']} watching · {st['likes']} likes · "
                           f"API {st['quota_used']}/10000"), OK
        else:
            text, color = f"Waiting for {st['channel'] or 'your channel'} to go live…", ACCENT_TEXT
        if st.get("error"):
            text += "\n" + st["error"]
            color = BAD if not st["live"] else color
        self.lbl_bot.configure(text=text, foreground=color)
        if hasattr(self, "lbl_step_yt"):
            signed = yt.signed_in()
            self.lbl_step_yt.configure(
                text="✓ 3. YouTube ready" if signed else "○ 3. Sign in to YouTube",
                foreground=OK if signed else MUTED)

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
        tab = ttk.Frame(parent, padding=16)
        tab.rowconfigure(0, weight=1)
        tab.columnconfigure(0, weight=1)

        card, inner = _make_card(tab, padding=14)
        card.grid(row=0, column=0, sticky="nsew")
        inner.rowconfigure(1, weight=1)
        inner.columnconfigure(0, weight=1)

        top = ttk.Frame(inner, style="Card.TFrame")
        top.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        ttk.Label(top, text="Apps using the internet", style="CardTitle.TLabel").pack(side="left")
        self.lbl_apps_count = ttk.Label(top, text="", style="CardMuted.TLabel")
        self.lbl_apps_count.pack(side="left", padx=(10, 0), pady=(2, 0))
        self.filter_var = tk.StringVar()
        self.filter_var.trace_add("write", lambda *a: self.render_apps())
        ttk.Entry(top, textvariable=self.filter_var, width=26).pack(side="right")
        ttk.Label(top, text="Search  ", style="CardMuted.TLabel").pack(side="right")

        frame = ttk.Frame(inner, style="Card.TFrame")
        frame.grid(row=1, column=0, sticky="nsew")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        cols = ("status", "conns", "dlim", "ulim", "dnow", "unow", "path")
        self.tv_apps = ttk.Treeview(frame, columns=cols, selectmode="extended")
        for col, text, width, stretch in (("#0", "App", 150, False), ("status", "Status", 75, False),
                                          ("conns", "Conns", 56, False),
                                          ("dlim", "↓ limit", 75, False), ("ulim", "↑ limit", 75, False),
                                          ("dnow", "↓ now", 75, False), ("unow", "↑ now", 75, False),
                                          ("path", "Path", 200, True)):
            self.tv_apps.heading(col, text=text)
            self.tv_apps.column(col, width=width, stretch=stretch)
        self.tv_apps.tag_configure("blocked", foreground=BAD)
        self.tv_apps.tag_configure("limited", foreground=WARN)
        self.tv_apps.tag_configure("odd", background="#191f2c")
        self.tv_apps.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(frame, orient="vertical", command=self.tv_apps.yview)
        sb.grid(row=0, column=1, sticky="ns")
        self.tv_apps.configure(yscrollcommand=sb.set)
        self.tv_apps.bind("<Double-1>", lambda e: self.set_limit())

        row = ttk.Frame(inner, style="Card.TFrame")
        row.grid(row=2, column=0, sticky="ew", pady=(10, 0))
        ttk.Button(row, text="⛔ Block", command=self.block_selected).pack(side="left")
        ttk.Button(row, text="✅ Unblock", command=self.unblock_selected).pack(side="left", padx=6)
        ttk.Button(row, text="⏱ Set speed limit…", style="Accent.TButton", command=self.set_limit).pack(side="left")
        ttk.Button(row, text="Clear limit", command=self.clear_limit).pack(side="left", padx=6)
        ttk.Button(row, text="⚡ Limit updaters & browsers", command=self.throttle_background_apps).pack(side="left")
        ttk.Button(row, text="Add program…", command=self.add_program).pack(side="right")
        ttk.Label(inner, style="CardMuted.TLabel",
                  text="Blocks are Windows Firewall rules and stay on after LagLock closes. "
                       "Speed limits work while LagLock is open. Double-click an app to set its limit.").grid(
            row=3, column=0, sticky="w", pady=(8, 0))
        return tab

    BACKGROUND_THROTTLE = (
        "steam.exe", "steamwebhelper.exe", "epicgameslauncher.exe", "battle.net.exe",
        "eadesktop.exe", "upc.exe", "onedrive.exe", "googledrivefs.exe", "dropbox.exe",
        "chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe",
    )

    def throttle_background_apps(self):
        """Toggle a 512/256 KB/s cap on active launchers, sync apps, and browsers."""
        present = {os.path.basename(p).lower() for p in self.net_apps} & set(self.BACKGROUND_THROTTLE)
        if not present:
            self.set_status("No running launchers, sync apps, or browsers to limit right now.")
            return
        preset = {"down": 512, "up": 256}
        already = all(self.cfg["limits"].get(n) == preset for n in present)
        for n in present:
            if already:
                self.cfg["limits"].pop(n, None)
            else:
                self.cfg["limits"][n] = dict(preset)
        self._apply_limits()
        if already:
            self.set_status(f"Cleared background limits on {len(present)} app(s).")
        else:
            self.set_status(f"Capped {len(present)} background app(s) to 512 KB/s down / 256 KB/s up.")

    def _scan_net_apps(self):
        found, conns = {}, {}
        if not psutil:
            return found, conns
        pid_counts = {}
        for c in psutil.net_connections(kind="inet"):
            if c.pid and c.raddr:
                pid_counts[c.pid] = pid_counts.get(c.pid, 0) + 1
        for pid, count in pid_counts.items():
            try:
                exe = psutil.Process(pid).exe()
            except (psutil.Error, OSError):
                continue
            if exe:
                base = os.path.basename(exe)
                found[exe] = base
                key = base.lower()
                conns[key] = conns.get(key, 0) + count
        return found, conns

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
        n_blocked = n_limited = 0
        for index, (path, name) in enumerate(wanted):
            lim = limits.get(name.lower(), {})
            is_blocked = os.path.normcase(path) in blocked
            down_now, up_now = rates.get(name.lower(), (0, 0))
            conns = self.net_conns.get(name.lower(), 0)
            if is_blocked:
                status, tag = "Blocked", ("blocked",)
                n_blocked += 1
            elif lim.get("down") or lim.get("up"):
                status, tag = "Limited", ("limited",)
                n_limited += 1
            else:
                status, tag = "Allowed", ("odd",) if index % 2 == 1 else ()
            values = (status, str(conns) if conns else "-",
                      fmt_limit(lim.get("down")), fmt_limit(lim.get("up")),
                      fmt_rate(down_now), fmt_rate(up_now), path if os.path.isabs(path) else "(not running)")
            if self.tv_apps.exists(path):
                self.tv_apps.item(path, text=name, tags=tag, values=values)
                if self.tv_apps.index(path) != index:
                    self.tv_apps.move(path, "", index)
            else:
                self.tv_apps.insert("", index, iid=path, text=name, tags=tag, values=values)
        if hasattr(self, "lbl_apps_count"):
            self.lbl_apps_count.configure(
                text=f"{len(wanted)} shown · {n_blocked} blocked · {n_limited} limited")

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
        sf = ScrollableFrame(parent, bg=BG)
        tab = sf.inner
        tab.configure(padding=16)

        allow_card, allow_box = _make_card(
            tab, title="Always allowed in gaming modes",
            subtitle="Programs that keep internet in both Squad and Focus mode (for example a voice app or a "
                     "stream tool). The whole app is allowed, also after it updates to a new version folder.",
            padding=14,
        )
        allow_card.pack(fill="x")
        frame = ttk.Frame(allow_box, style="Card.TFrame")
        frame.pack(fill="x")
        lb_wrap = ttk.Frame(frame, style="Card.TFrame")
        lb_wrap.pack(side="left", fill="both", expand=True)
        self.lb_allow = tk.Listbox(lb_wrap, height=8, activestyle="none", selectmode="extended")
        _style_listbox(self.lb_allow)
        lb_sb = ttk.Scrollbar(lb_wrap, orient="vertical", command=self.lb_allow.yview)
        self.lb_allow.configure(yscrollcommand=lb_sb.set)
        self.lb_allow.pack(side="left", fill="both", expand=True)
        lb_sb.pack(side="left", fill="y")
        btns = ttk.Frame(frame, style="Card.TFrame")
        btns.pack(side="left", padx=(10, 0), anchor="n")
        ttk.Button(btns, text="Add…", style="Accent.TButton", command=self.add_always).pack(fill="x")
        ttk.Button(btns, text="From running…", command=self.add_always_running).pack(fill="x", pady=(6, 0))
        ttk.Button(btns, text="Remove", command=self.remove_always).pack(fill="x", pady=6)
        ttk.Button(btns, text="Bulk edit…", command=self.bulk_edit_always).pack(fill="x")
        self._render_always()

        auto_card, auto_box = _make_card(tab, title="Automatic", padding=14)
        auto_card.pack(fill="x", pady=(12, 0))
        self.auto_game_var = tk.BooleanVar(value=self.cfg["auto_game"])
        ttk.Checkbutton(auto_box, style="Card.TCheckbutton",
                        text="When a game starts, turn on its last gaming mode, Boost and tunnel; "
                             "turn them all off when the game closes",
                        variable=self.auto_game_var,
                        command=lambda: self._set_flag("auto_game", self.auto_game_var)).pack(anchor="w")
        self.close_tray_var = tk.BooleanVar(value=self.cfg["close_to_tray"])
        ttk.Checkbutton(auto_box, style="Card.TCheckbutton",
                        text="Closing the window keeps LagLock running in the tray (next to the clock)",
                        variable=self.close_tray_var,
                        command=lambda: self._set_flag("close_to_tray", self.close_tray_var)).pack(
            anchor="w", pady=(6, 0))
        self.start_win_var = tk.BooleanVar(value=updater.startup_enabled())
        ttk.Checkbutton(auto_box, style="Card.TCheckbutton",
                        text="Start LagLock minimized in the tray when Windows signs in (no UAC prompt)",
                        variable=self.start_win_var, command=self._toggle_startup).pack(anchor="w", pady=(6, 0))
        self.hotkeys_var = tk.BooleanVar(value=self.cfg["hotkeys"])
        ttk.Checkbutton(auto_box, style="Card.TCheckbutton",
                        text="Global hotkeys: Ctrl+Alt+Shift+G (toggle gaming mode) · Ctrl+Alt+Shift+B (toggle Boost)",
                        variable=self.hotkeys_var, command=self._toggle_hotkeys).pack(anchor="w", pady=(6, 0))

        upd_card, upd_box = _make_card(tab, title="Updates", padding=14)
        upd_card.pack(fill="x", pady=(12, 0))
        self.auto_update_var = tk.BooleanVar(value=self.cfg["auto_update"])
        ttk.Checkbutton(upd_box, style="Card.TCheckbutton",
                        text="Update LagLock automatically (checks GitHub when it starts and every 6 hours)",
                        variable=self.auto_update_var, command=self._toggle_auto_update).pack(anchor="w")

        clean_card, clean_box = _make_card(
            tab, title="Clean up",
            subtitle="Removes every rule LagLock made and lets all apps use the internet again.",
            padding=14,
        )
        clean_card.pack(fill="x", pady=(12, 0))
        row = ttk.Frame(clean_box, style="Card.TFrame")
        row.pack(anchor="w")
        ttk.Button(row, text="Remove all LagLock rules", command=self.remove_everything).pack(side="left")
        ttk.Button(row, text="Open settings folder",
                   command=lambda: (os.makedirs(CONFIG_DIR, exist_ok=True), os.startfile(CONFIG_DIR))).pack(
            side="left", padx=6)
        ttk.Button(row, text="Open Windows Firewall rules",
                   command=lambda: subprocess.Popen(["mmc", "wf.msc"], shell=True)).pack(side="left")
        return sf

    def _toggle_startup(self):
        want = bool(self.start_win_var.get())
        if not self._need_admin():
            self.start_win_var.set(not want)
            return
        try:
            updater.set_startup(want)
            self.set_status("LagLock will start in the tray with Windows." if want else "Windows startup disabled.")
        except updater.UpdateError as exc:
            self.start_win_var.set(not want)
            messagebox.showerror(APP_NAME, str(exc), parent=self.root)

    def _toggle_hotkeys(self):
        on = bool(self.hotkeys_var.get())
        self.cfg["hotkeys"] = on
        self.cfg.save()
        if self.tray:
            self.tray.set_hotkeys(on)
        self.set_status("Global hotkeys enabled." if on else "Global hotkeys disabled.")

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
        tab = ttk.Frame(parent, padding=20)
        hero_card, hero = _make_card(tab, padding=24)
        hero_card.pack(fill="x")

        top = ttk.Frame(hero, style="Card.TFrame")
        top.pack(anchor="w")
        try:
            self._logo = tk.PhotoImage(file=asset("laglock-256.png")).subsample(3, 3)
            tk.Label(top, image=self._logo, bg=SURFACE, bd=0).pack(side="left", padx=(0, 20))
        except tk.TclError:
            pass
        text = ttk.Frame(top, style="Card.TFrame")
        text.pack(side="left")
        title_row = ttk.Frame(text, style="Card.TFrame")
        title_row.pack(anchor="w")
        ttk.Label(title_row, text=APP_NAME, style="AboutBrand.TLabel").pack(side="left")
        tk.Label(title_row, text=f"v{__version__}", bg=ACCENT_SOFT, fg=ACCENT_TEXT,
                 font=("Segoe UI Semibold", 9), padx=8, pady=2).pack(side="left", padx=(10, 0))
        ttk.Label(text, text=f"Created by {AUTHOR}", style="CardTitle.TLabel").pack(anchor="w", pady=(6, 0))
        ttk.Label(text, wraplength=540, justify="left", style="CardMuted.TLabel", text=(
            "Free, open-source internet control for Windows gamers: block apps, limit their speed and "
            "keep everything except your game offline while you play.")).pack(anchor="w", pady=(6, 0))

        row = ttk.Frame(hero, style="Card.TFrame")
        row.pack(anchor="w", pady=(18, 0))
        ttk.Button(row, text="⭐ Star on GitHub", style="Accent.TButton",
                   command=lambda: webbrowser.open(REPO_URL)).pack(side="left")
        ttk.Button(row, text="Community",
                   command=lambda: webbrowser.open(REPO_URL + "/discussions")).pack(side="left", padx=(8, 0))
        ttk.Button(row, text="Report a problem",
                   command=lambda: webbrowser.open(REPO_URL + "/issues/new/choose")).pack(side="left", padx=8)
        ttk.Button(row, text="Check for updates", command=self.check_updates).pack(side="left")
        if updater.is_winget_managed():
            ttk.Label(row, text="Managed by WinGet", style="CardMuted.TLabel").pack(side="left", padx=12)
        elif updater.FROZEN and not updater.is_installed():
            ttk.Button(row, text="Install on this PC", command=self.install_app).pack(side="left", padx=8)
        elif updater.is_installed():
            ttk.Label(row, text=f"Installed in {updater.INSTALL_DIR}", style="CardMuted.TLabel").pack(
                side="left", padx=12)

        lic_card, lic = _make_card(tab, title="License & attribution", padding=16)
        lic_card.pack(fill="x", pady=(12, 0))
        ttk.Label(lic, wraplength=680, justify="left", style="CardMuted.TLabel", text=(
            "Licensed under the Apache License 2.0. If you use, fork or redistribute LagLock, keep the "
            f"NOTICE file and credit the author: \"Based on LagLock by {AUTHOR}\".")).pack(anchor="w")
        return tab

    # ------------------------------------------------- install / update

    def _maybe_ask_star(self):
        self._star_job = None
        if self.cfg["star_asked"] or self._hidden or self.cfg["gaming"]["active"]:
            return
        self.cfg["star_asked"] = True
        self.cfg.save()
        StarDialog(self.root)

    def _startup_install_and_update(self, prompt_install=True):
        updater.clean_leftovers()
        updater.refresh_registration()
        if prompt_install and updater.FROZEN and not updater.is_installed() and not updater.is_winget_managed() \
                and not self.cfg["install_asked"]:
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
        if not (updater.FROZEN and self.cfg["auto_update"]) or updater.is_winget_managed() or self._updated_to:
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
            if updater.is_winget_managed():
                self.set_status(f"Update available: {update['version']} (run: winget upgrade RasmiRanjanSahoo.LagLock)")
                if messagebox.askyesno(
                        APP_NAME,
                        f"Version {update['version']} is available (you have {__version__}).\n\n"
                        "Since LagLock is managed by WinGet, update with:\n"
                        "winget upgrade RasmiRanjanSahoo.LagLock\n\nOpen the release page?",
                        parent=self.root):
                    webbrowser.open(update["page"] or REPO_URL + "/releases")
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

        def done(res):
            found, conns = res
            self.net_conns = conns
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
            if hasattr(self, "live_ping_var") and self.live_ping_var.get():
                self._run_ping_sample(count=3)
        else:                     # every 4 s: did a game start or close?
            self._watch_games()
        self.root.after(2000, self._tick)

    def update_labels(self):
        g = self.cfg["gaming"]
        if g["active"]:
            self.lbl_gaming.configure(text=f"● {MODE_LABELS[g['mode']].split(' (')[0]}: {g['game']}",
                                      foreground=ACCENT_TEXT)
            self.lbl_mode_detail.configure(
                text=f"Active: {MODE_LABELS[g['mode']]} for {g['game']}.\nPress Back to normal when you are done.",
                foreground=ACCENT_TEXT)
        else:
            self.lbl_gaming.configure(text="● Normal", foreground=OK)
            self.lbl_mode_detail.configure(text="No gaming mode active.", foreground=MUTED)
        if self.cfg["boost"]["active"]:
            self.lbl_gaming.configure(text=self.lbl_gaming.cget("text") + "  ⚡ Boost", foreground=ACCENT_TEXT)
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
        icon = tray.TrayIcon(asset("laglock.ico"), APP_NAME, self._tray_menu, self._tray_action,
                             hotkeys_enabled=self.cfg["hotkeys"])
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
        elif key == "hotkey_gaming":
            if not self.admin:
                self._notify(APP_NAME, "Administrator rights are needed to toggle gaming mode.")
                return
            if self.cfg["gaming"]["active"]:
                self.stop_gaming(then=lambda: self._notify(APP_NAME, "Back to normal."))
            else:
                game = self.selected_game() or games.running_game(self._game_candidates())
                if not game:
                    self._notify(APP_NAME, "No game selected or running.")
                    return
                mode = self.cfg["game_profiles"].get(game["name"], {}).get("mode") or self.cfg["last_mode"] or "focus"
                if mode not in MODE_LABELS:
                    mode = "focus"
                self._suppressed = None
                self._start_gaming_for(game, mode, then=lambda: self._notify(
                    f"{game['name']}", f"{MODE_LABELS[mode].split(' (')[0]} on."))
        elif key == "hotkey_boost":
            if not self.admin:
                self._notify(APP_NAME, "Administrator rights are needed to toggle Boost.")
                return
            if self.cfg["boost"]["active"]:
                self.stop_boost(quiet=True, then=lambda: self._notify(APP_NAME, "Boost off."))
            else:
                self.start_boost(quiet=True, then=lambda: self._notify(APP_NAME, "Boost on."))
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
        if self._star_job:
            self.root.after_cancel(self._star_job)
        if self._update_job:
            self.root.after_cancel(self._update_job)
        if self.tray:
            self.tray.stop()
        self.kit.stop_bot()
        self.kit.stop_server()
        self.shaper.stop()
        self.root.destroy()


def run(admin, start_hidden=False):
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
    LagLockApp(root, admin, start_hidden=start_hidden)
    root.mainloop()
