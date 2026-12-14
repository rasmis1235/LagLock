"""Settings stored in %APPDATA%\\LagLock\\config.json."""

import copy
import json
import os
import threading

CONFIG_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "LagLock")
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")

DEFAULTS = {
    # full exe path -> display name
    "blocked": {},
    # exe name (lower case) -> {"down": KB/s, "up": KB/s}; 0 = no limit
    "limits": {},
    # games added by hand: [{"name": str, "folders": [str]}]
    "custom_games": [],
    # games hidden from the list (by name)
    "hidden_games": [],
    # extra exe paths always allowed in gaming modes
    "always_allow": [],
    # download and install new versions of LagLock.exe by itself
    "auto_update": True,
    # already asked whether to install LagLock.exe on this PC
    "install_asked": False,
    # already shown the one-time "Star on GitHub" prompt
    "star_asked": False,
    # what Boost mode stops: {"services": [...], "apps": [...], "custom_apps": [...], "power": bool}
    "boost_choice": {},
    # what Boost mode changed, so it can be undone (also after a crash)
    "boost": {"active": False, "services": [], "apps": [], "reopen": [], "power_prev": ""},
    # game tunnel profiles: name -> {"ping": address used for the ping test}
    # (the .conf files with keys live in %APPDATA%\LagLock\tunnels, not here)
    "tunnels": {},
    # gaming mode state, kept so a crash can be undone on next start
    # ("auto": started because the game was seen running)
    "gaming": {"active": False, "mode": None, "game": None, "previous": {}},
    # last known setup per game: name -> {"mode": "squad"|"focus", "tunnel": name or ""}
    "game_profiles": {},
    # mode used last time, for games that have no profile yet
    "last_mode": "squad",
    # turn gaming mode + Boost on when a game starts, off when it closes
    "auto_game": True,
    # the window's close button hides LagLock in the tray instead of quitting
    "close_to_tray": True,
    # the "still running in the tray" tip was shown
    "tray_tip_shown": False,
    # global hotkeys (Ctrl+Alt+Shift+G for gaming mode, Ctrl+Alt+Shift+B for Boost)
    "hotkeys": True,
    # Stream tab: streaming apps allowed in gaming modes, OBS, YouTube alerts (see stream.DEFAULTS)
    "stream": {},
}


class Config:
    def __init__(self, path=CONFIG_PATH):
        self.path = path
        self._lock = threading.Lock()
        self.data = copy.deepcopy(DEFAULTS)
        self.load()

    def load(self):
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                saved = json.load(f)
        except (OSError, ValueError):
            return
        for key, value in saved.items():
            if key in self.data and isinstance(value, type(self.data[key])):
                self.data[key] = value

    def save(self):
        with self._lock:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.data, f, indent=2)
            os.replace(tmp, self.path)

    def __getitem__(self, key):
        return self.data[key]

    def __setitem__(self, key, value):
        self.data[key] = value
