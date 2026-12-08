"""Finds installed games and works out which programs each gaming mode allows."""

import glob
import json
import os
import re
import string

try:
    import winreg
except ImportError:  # not on Windows
    winreg = None

try:
    import psutil
except ImportError:
    psutil = None

PF = os.environ.get("ProgramFiles", r"C:\Program Files")
PF86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
LOCAL = os.environ.get("LOCALAPPDATA", "")
PDATA = os.environ.get("ProgramData", r"C:\ProgramData")

MAX_EXES = 5000
SKIP_DIRS = {"steamapps", "$recycle.bin", "__pycache__"}

# Steam entries that are not games
STEAM_SKIP_APPIDS = {"228980"}  # Steamworks Common Redistributables
STEAM_SKIP_FOLDERS = {"steamworks shared", "squirreltemp", "steamvr", "steam controller configs"}

# Anti-cheat services. Allowed in both gaming modes when installed.
ANTICHEAT_DIRS = [
    os.path.join(PF86, "EasyAntiCheat"),
    os.path.join(PF86, "EasyAntiCheat_EOS"),
    os.path.join(PF86, "Common Files", "BattlEye"),
    os.path.join(PF, "Riot Vanguard"),
    os.path.join(PF, "AntiCheatExpert"),
    os.path.join(PF86, "AntiCheatExpert"),
    os.path.join(PF, "EA", "AC"),
    os.path.join(PF, "FACEIT AC"),
]

# Launchers by source.
LAUNCHER_DIRS = {
    "Epic": [os.path.join(PF86, "Epic Games", "Launcher"), os.path.join(PF, "Epic Games", "Launcher")],
    "EA": [os.path.join(PF, "Electronic Arts", "EA Desktop")],
    "Ubisoft": [os.path.join(PF86, "Ubisoft", "Ubisoft Game Launcher")],
    "Battle.net": [os.path.join(PF86, "Battle.net")],
}

# Games that need a second launcher even when bought on Steam.
TITLE_EXTRA_LAUNCHERS = {
    "battlefield": "EA",
    "apex legends": "EA",
    "rainbow six": "Ubisoft",
    "call of duty": "Battle.net",
}

DISCORD_DIRS = [os.path.join(LOCAL, d) for d in ("Discord", "DiscordPTB", "DiscordCanary")]
DISCORD_PROCS = {"discord.exe", "discordptb.exe", "discordcanary.exe", "update.exe"}

BROWSER_DIRS = [
    os.path.join(PF, "Google", "Chrome", "Application"),
    os.path.join(PF86, "Google", "Chrome", "Application"),
    os.path.join(LOCAL, "Google", "Chrome", "Application"),
    os.path.join(PF86, "Microsoft", "Edge", "Application"),
    os.path.join(PF, "Microsoft", "Edge", "Application"),
    os.path.join(PF, "Mozilla Firefox"),
    os.path.join(PF86, "Mozilla Firefox"),
    os.path.join(PF, "BraveSoftware", "Brave-Browser", "Application"),
    os.path.join(LOCAL, "BraveSoftware", "Brave-Browser", "Application"),
    os.path.join(LOCAL, "Programs", "Opera"),
    os.path.join(LOCAL, "Programs", "Opera GX"),
    os.path.join(LOCAL, "Vivaldi", "Application"),
]
BROWSER_PROCS = {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe"}


def _drives():
    return [f"{d}:\\" for d in string.ascii_uppercase if os.path.isdir(f"{d}:\\")]


# ------------------------------------------------------------------- Steam

def steam_root():
    if winreg:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
                path = winreg.QueryValueEx(k, "SteamPath")[0]
                if os.path.isdir(path):
                    return os.path.normpath(path)
        except OSError:
            pass
    default = os.path.join(PF86, "Steam")
    return default if os.path.isdir(default) else None


def _vdf_values(text, key):
    return [v.replace("\\\\", "\\") for v in re.findall(r'"%s"\s+"([^"]*)"' % re.escape(key), text)]


def steam_libraries(root):
    libs = {os.path.normcase(root): root}
    try:
        with open(os.path.join(root, "steamapps", "libraryfolders.vdf"), encoding="utf-8", errors="ignore") as f:
            for p in _vdf_values(f.read(), "path"):
                if os.path.isdir(p):
                    libs.setdefault(os.path.normcase(os.path.normpath(p)), os.path.normpath(p))
    except OSError:
        pass
    return list(libs.values())


def scan_steam():
    root = steam_root()
    if not root:
        return []
    games = []
    for lib in steam_libraries(root):
        for acf in glob.glob(os.path.join(lib, "steamapps", "appmanifest_*.acf")):
            try:
                with open(acf, encoding="utf-8", errors="ignore") as f:
                    text = f.read()
            except OSError:
                continue
            appid = (_vdf_values(text, "appid") or [""])[0]
            name = (_vdf_values(text, "name") or [""])[0]
            installdir = (_vdf_values(text, "installdir") or [""])[0]
            folder = os.path.join(lib, "steamapps", "common", installdir)
            if appid in STEAM_SKIP_APPIDS or not name or not installdir or not os.path.isdir(folder):
                continue
            games.append({"name": name, "source": "Steam", "folders": [folder], "launchers": [root]})
        # game folders copied in by hand have no manifest: use the folder name
        common = os.path.join(lib, "steamapps", "common")
        known = {os.path.normcase(f) for g in games for f in g["folders"]}
        try:
            entries = sorted(os.listdir(common))
        except OSError:
            entries = []
        for entry in entries:
            folder = os.path.join(common, entry)
            if (entry.lower() in STEAM_SKIP_FOLDERS or not os.path.isdir(folder)
                    or os.path.normcase(folder) in known):
                continue
            games.append({"name": entry, "source": "Steam", "folders": [folder], "launchers": [root]})
    return games


# -------------------------------------------------------------- other stores

def scan_epic():
    games = []
    for item in glob.glob(os.path.join(PDATA, "Epic", "EpicGamesLauncher", "Data", "Manifests", "*.item")):
        try:
            with open(item, encoding="utf-8") as f:
                m = json.load(f)
        except (OSError, ValueError):
            continue
        name, folder = m.get("DisplayName", ""), m.get("InstallLocation", "")
        if not name or not os.path.isdir(folder):
            continue
        if str(m.get("AppName", "")).startswith("UE_") or name.lower().startswith("unreal engine"):
            continue
        games.append({"name": name, "source": "Epic", "folders": [folder],
                      "launchers": LAUNCHER_DIRS["Epic"]})
    return games


def scan_riot():
    games = []
    for drive in _drives():
        base = os.path.join(drive, "Riot Games")
        if not os.path.isdir(base):
            continue
        client = os.path.join(base, "Riot Client")
        for entry in sorted(os.listdir(base)):
            folder = os.path.join(base, entry)
            if entry.lower() == "riot client" or not os.path.isdir(folder):
                continue
            games.append({"name": entry, "source": "Riot", "folders": [folder], "launchers": [client]})
    return games


def scan_game_folders():
    """Plain X:\\Games\\<name> folders (non-store games)."""
    games = []
    for drive in _drives():
        base = os.path.join(drive, "Games")
        if not os.path.isdir(base):
            continue
        for entry in sorted(os.listdir(base)):
            folder = os.path.join(base, entry)
            if os.path.isdir(folder):
                games.append({"name": entry, "source": "Folder", "folders": [folder], "launchers": []})
    return games


def scan_all(custom=(), hidden=()):
    games = []
    for scan in (scan_steam, scan_epic, scan_riot, scan_game_folders):
        try:
            games.extend(scan())
        except Exception:  # one broken store must not hide the others
            pass
    for g in custom:
        games.append({"name": g["name"], "source": "Custom", "folders": list(g["folders"]), "launchers": []})
    hidden = {h.lower() for h in hidden}
    seen, result = set(), []
    for g in sorted(games, key=lambda g: g["name"].lower()):
        key = g["name"].lower()
        if key in seen or key in hidden:
            continue
        seen.add(key)
        for word, launcher in TITLE_EXTRA_LAUNCHERS.items():
            if word in key:
                g["launchers"] = list(g["launchers"]) + LAUNCHER_DIRS[launcher]
        result.append(g)
    return result


# -------------------------------------------------------- allow-list builder

def collect_exes(folders, limit=MAX_EXES):
    found = []
    for folder in folders:
        if not folder or not os.path.isdir(folder):
            continue
        for dirpath, dirnames, filenames in os.walk(folder):
            dirnames[:] = [d for d in dirnames if d.lower() not in SKIP_DIRS]
            for fn in filenames:
                if fn.lower().endswith(".exe"):
                    found.append(os.path.join(dirpath, fn))
                    if len(found) >= limit:
                        return found
    return found


def _running_paths(names):
    paths = []
    if not psutil:
        return paths
    for p in psutil.process_iter(["name", "exe"]):
        try:
            if (p.info["name"] or "").lower() in names and p.info["exe"]:
                paths.append(p.info["exe"])
        except (psutil.Error, OSError):
            pass
    return paths


def discord_paths():
    paths = collect_exes(DISCORD_DIRS)
    running = _running_paths(DISCORD_PROCS - {"update.exe"})
    for exe in running:  # Discord installed somewhere unusual: allow its whole folder
        paths += collect_exes([os.path.dirname(os.path.dirname(exe))])
    return paths


def browser_paths():
    return collect_exes(BROWSER_DIRS) + _running_paths(BROWSER_PROCS)


def allowed_for(game, mode, always_allow=()):
    """Every exe that may use the network while `game` runs in `mode`.

    mode "squad": game + launcher + anti-cheat + Discord + browsers
    mode "focus": game + launcher + anti-cheat only
    """
    folders = list(game["folders"]) + list(game.get("launchers", [])) + ANTICHEAT_DIRS
    paths = collect_exes(folders)
    if mode == "squad":
        paths += discord_paths() + browser_paths()
    paths += [p for p in always_allow if os.path.isfile(p)]
    unique, seen = [], set()
    for p in paths:
        k = os.path.normcase(os.path.normpath(p))
        if k not in seen:
            seen.add(k)
            unique.append(os.path.normpath(p))
    return unique
