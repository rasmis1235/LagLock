"""Finds installed games and works out which programs each gaming mode allows."""

import functools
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


# ------------------------------------------------- always-allowed app families
#
# Apps such as Claude, Discord or Overwolf install every update into a new
# version folder (app-1.2.3, 0.270.0.12, Name_1.2.3.0_x64__publisher), so the
# exact exe path saved in the Always allowed list stops matching after an
# update. An entry is therefore turned into its whole "app family": the folder
# above the version folder, and every program in it, now or after an update.

# a path segment that is only a version: 1.2.3, v2.0.1, app-0.9.1, 0.270.0.12-beta
_VERSION_SEG = re.compile(r"^(app-|v)?\d+(\.\d+)+([-_+][0-9a-z.]+)?$", re.I)
# a Microsoft Store / MSIX package folder: Name_1.2.3.0_x64__publisherid
_PACKAGE_SEG = re.compile(r"^(?P<name>.+?)_\d+(\.\d+)+_[a-z0-9]*_[a-z0-9]*_(?P<pub>[a-z0-9]+)$", re.I)


@functools.lru_cache(maxsize=1)
def _broad_folders():
    """Folders far too wide to allow as a whole (allowing them would allow everything)."""
    env = os.environ
    home = os.path.expanduser("~")
    roots = [PF, PF86, LOCAL, PDATA, home, env.get("APPDATA", ""), env.get("SystemRoot", r"C:\Windows"),
             os.path.join(LOCAL, "Programs"), os.path.join(LOCAL, "Temp"), env.get("TEMP", ""),
             os.path.join(home, "Desktop"), os.path.join(home, "Downloads"), os.path.join(home, "Documents"),
             os.path.join(PF, "WindowsApps"), os.path.join(PF, "Common Files"),
             os.path.join(PF86, "Common Files"), os.path.dirname(home)]
    broad = {os.path.normcase(os.path.normpath(r)) for r in roots if r}
    broad |= {os.path.normcase(d) for d in _drives()}
    return frozenset(broad)


def _is_broad(folder):
    f = os.path.normcase(os.path.normpath(folder))
    if f in _broad_folders():
        return True
    windir = os.path.normcase(os.environ.get("SystemRoot", r"C:\Windows"))
    return f == windir or f.startswith(windir + os.sep)


def app_family(path):
    """Describe the app family of an Always-allowed exe.

    Returns {"exact": normcase path, "root": folder to allow or None,
             "pattern": compiled regex matching any exe of the family}.
    """
    path = os.path.normpath(path)
    parts = path.split(os.sep)
    exact = os.path.normcase(path)
    # deepest version-like segment (not the exe name itself)
    for i in range(len(parts) - 2, 0, -1):
        seg = parts[i]
        pkg = _PACKAGE_SEG.match(seg)
        if pkg:
            parent = os.sep.join(parts[:i])
            rx = (re.escape(os.path.normcase(parent) + os.sep) + re.escape(pkg.group("name").lower()) +
                  r"_[^\\/]+_" + re.escape(pkg.group("pub").lower()) + r"[\\/]")
            # the package folder itself changes name on update: allow the package
            # folder that exists right now (listing WindowsApps may be denied)
            return {"exact": exact, "root": os.sep.join(parts[:i + 1]), "pattern": re.compile(rx)}
        if _VERSION_SEG.match(seg):
            parent = os.sep.join(parts[:i])
            if _is_broad(parent):
                break
            return {"exact": exact, "root": parent,
                    "pattern": re.compile(re.escape(os.path.normcase(parent) + os.sep))}
    folder = os.path.dirname(path)
    if not folder or _is_broad(folder):
        return {"exact": exact, "root": None, "pattern": re.compile(re.escape(exact) + "$")}
    return {"exact": exact, "root": folder, "pattern": re.compile(re.escape(os.path.normcase(folder) + os.sep))}


def family_matcher(always_allow=(), folders=()):
    """A function telling whether an exe path belongs to an Always-allowed app
    family or lies inside one of `folders` (the game, its launchers)."""
    patterns = [app_family(p)["pattern"] for p in always_allow if p]
    prefixes = [os.path.normcase(os.path.normpath(f)) + os.sep for f in folders if f]

    def match(exe):
        e = os.path.normcase(os.path.normpath(exe))
        return any(e.startswith(p) for p in prefixes) or any(rx.match(e) for rx in patterns)
    return match


def running_exes():
    """Paths of every running program whose path can be read."""
    paths = set()
    if not psutil:
        return paths
    for p in psutil.process_iter(["exe"]):
        try:
            if p.info["exe"]:
                paths.add(p.info["exe"])
        except (psutil.Error, OSError):
            pass
    return paths


def always_allow_paths(always_allow, running=None):
    """Every exe of every Always-allowed app family that exists or runs now."""
    paths = []
    for entry in always_allow:
        if not entry:
            continue
        fam = app_family(entry)
        if os.path.isfile(entry):
            paths.append(entry)
        root = fam["root"]
        # a versioned root is used even if the saved exe is gone (the app updated);
        # a plain folder only when the saved exe is still there
        if root and os.path.isdir(root) and (os.path.isfile(entry) or root != os.path.dirname(os.path.normpath(entry))):
            paths += collect_exes([root], limit=2000)
    match = family_matcher(always_allow)
    for exe in (running_exes() if running is None else running):
        if match(exe):
            paths.append(exe)
    return paths


# ------------------------------------------------------- running game detection

# programs in a game folder that do not mean the game itself is running
_NOT_THE_GAME = re.compile(
    r"(crash|report|unins|setup|install|redist|vc_?redist|dxsetup|dotnet|updater|prereq|"
    r"easyanticheat_|eac_launcher|be(service|launcher)|ue4prereq|helper|cefprocess|webhelper)", re.I)


# Steam / folder entries that run all day and are not games: never auto-start for them
NOT_GAMES = ("wallpaper engine", "lossless scaling", "steamvr", "soundpad", "obs studio", "rainmeter",
             "vtube studio", "spacewar", "steamworks", "desktop mate", "fpsvr", "voicemod", "streamlabs")


def is_not_a_game(name):
    n = (name or "").lower()
    return any(w in n for w in NOT_GAMES)


def is_game_exe(exe):
    return not _NOT_THE_GAME.search(os.path.basename(exe))


def running_game(game_list, running=None):
    """The first game in `game_list` with a program running from its install folder."""
    running = running_exes() if running is None else running
    exes = [os.path.normcase(os.path.normpath(e)) for e in running if is_game_exe(e)]
    for g in game_list:
        for folder in g.get("folders", []):
            if not folder or _is_broad(folder):
                continue
            prefix = os.path.normcase(os.path.normpath(folder)) + os.sep
            if any(e.startswith(prefix) for e in exes):
                return g
    return None


def game_is_running(game, running=None):
    return running_game([game], running) is not None


def allowed_for(game, mode, always_allow=()):
    """Every exe that may use the network while `game` runs in `mode`.

    mode "squad": game + launcher + anti-cheat + Discord + browsers
    mode "focus": game + launcher + anti-cheat only
    Always-allowed apps are added as whole app families (see app_family).
    """
    folders = list(game["folders"]) + list(game.get("launchers", [])) + ANTICHEAT_DIRS
    paths = collect_exes(folders)
    if mode == "squad":
        paths += discord_paths() + browser_paths()
    paths += always_allow_paths(always_allow)
    unique, seen = [], set()
    for p in paths:
        k = os.path.normcase(os.path.normpath(p))
        if k not in seen:
            seen.add(k)
            unique.append(os.path.normpath(p))
    return unique
