"""Install LagLock.exe like a normal app and keep it up to date from GitHub releases.

Installing copies the exe to %LOCALAPPDATA%\\Programs\\LagLock, adds Start menu
(and desktop) shortcuts and an entry in Windows "Installed apps" so it can be
uninstalled like any other program.

Updating downloads LagLock.exe from the latest GitHub release, checks its
SHA-256 against the digest GitHub publishes for the file, and swaps it in. A
running exe can be renamed on Windows, so the old one is moved aside to
LagLock.exe.old (removed on the next start) and the new one takes its place.

Only the built LagLock.exe installs or updates itself; running from source does not.
"""

import hashlib
import json
import os
import subprocess
import sys
import urllib.request

from . import APP_NAME, AUTHOR, REPO, __version__

FROZEN = getattr(sys, "frozen", False)
EXE_NAME = "LagLock.exe"
INSTALL_DIR = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "Programs", APP_NAME)
INSTALL_EXE = os.path.join(INSTALL_DIR, EXE_NAME)
UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\LagLock"
LATEST_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
CREATE_NO_WINDOW = 0x08000000
_WINGET_MARKER = os.path.normcase(os.sep + os.path.join("winget", "packages") + os.sep)


class UpdateError(RuntimeError):
    pass


def version_tuple(text):
    parts = []
    for piece in str(text).lstrip("vV").split("."):
        digits = "".join(ch for ch in piece if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def current_exe():
    return os.path.abspath(sys.executable) if FROZEN else None


def is_installed():
    exe = current_exe()
    return bool(exe) and os.path.normcase(exe) == os.path.normcase(INSTALL_EXE)


def is_winget_managed(exe=None):
    """True when running from a WinGet package folder (WinGet owns install & updates)."""
    exe = exe if exe is not None else current_exe()
    return bool(exe) and _WINGET_MARKER in os.path.normcase(os.path.abspath(exe))


# ------------------------------------------------------------------ updates

def fetch_latest(timeout=10):
    req = urllib.request.Request(LATEST_URL, headers={"User-Agent": f"{APP_NAME}/{__version__}",
                                                      "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def pick_update(release, current=__version__):
    """Return {"version", "url", "sha256", "size", "page"} if `release` is newer and usable, else None."""
    version = str(release.get("tag_name", "")).lstrip("vV")
    if not version or version_tuple(version) <= version_tuple(current):
        return None
    if release.get("draft") or release.get("prerelease"):
        return None
    for a in release.get("assets", []):
        if a.get("name", "").lower() != EXE_NAME.lower():
            continue
        digest = str(a.get("digest") or "")
        sha = digest.split(":", 1)[1].lower() if digest.lower().startswith("sha256:") else ""
        return {"version": version, "url": a.get("browser_download_url"), "sha256": sha,
                "size": a.get("size") or 0, "page": release.get("html_url")}
    return None


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download(update, dest, timeout=60):
    """Download the update to `dest` and verify it. Raises UpdateError if anything is off."""
    if not update.get("url") or not update.get("sha256"):
        raise UpdateError("The release has no checksum, so it can't be installed automatically.")
    tmp = dest + ".part"
    req = urllib.request.Request(update["url"], headers={"User-Agent": f"{APP_NAME}/{__version__}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r, open(tmp, "wb") as f:
            while True:
                chunk = r.read(1 << 16)
                if not chunk:
                    break
                f.write(chunk)
        verify(tmp, update)
        os.replace(tmp, dest)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return dest


def verify(path, update):
    size = os.path.getsize(path)
    if update.get("size") and size != update["size"]:
        raise UpdateError(f"Download is {size} bytes, expected {update['size']}.")
    with open(path, "rb") as f:
        if f.read(2) != b"MZ":
            raise UpdateError("Download is not a Windows program.")
    if sha256_file(path) != update["sha256"]:
        raise UpdateError("Download failed the SHA-256 check.")


def swap_in(new_file, target):
    """Replace `target` (may be the running exe) with `new_file`."""
    old = target + ".old"
    if os.path.exists(old):
        os.remove(old)
    moved = False
    if os.path.exists(target):
        os.replace(target, old)
        moved = True
    try:
        os.replace(new_file, target)
    except OSError:
        if moved:
            os.replace(old, target)  # put the working version back
        raise


def update_self(update):
    """Download `update` and put it in place of the running exe. Returns the exe path."""
    exe = current_exe()
    if not exe:
        raise UpdateError("Only LagLock.exe can update itself.")
    new = exe + ".new"
    download(update, new)
    swap_in(new, exe)
    return exe


def clean_leftovers():
    exe = current_exe()
    if not exe:
        return
    for suffix in (".old", ".new", ".new.part"):
        try:
            os.remove(exe + suffix)
        except OSError:
            pass


def launch(exe, args=""):
    """Start `exe` through the shell, so its admin manifest is honoured."""
    import ctypes
    fresh_child_env()
    rc = ctypes.windll.shell32.ShellExecuteW(None, "open", exe, args, os.path.dirname(exe), 1)
    return rc > 32


def fresh_child_env():
    """A one-file LagLock.exe that starts itself must not reuse this process's unpack folder
    (_MEIxxxx): it is deleted when this process exits, and the new one then fails with
    'couldn't read file ..._tcl_data'. PyInstaller 6.9+ unpacks fresh when this is set."""
    os.environ["PYINSTALLER_RESET_ENVIRONMENT"] = "1"


# ------------------------------------------------------------------ install

def _shortcut_paths():
    appdata = os.environ.get("APPDATA", "")
    start = os.path.join(appdata, "Microsoft", "Windows", "Start Menu", "Programs", f"{APP_NAME}.lnk")
    desktop = os.path.join(os.path.expanduser("~"), "Desktop", f"{APP_NAME}.lnk")
    return start, desktop


def _make_shortcut(link, target):
    script = ("$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:LL_LINK); "
              "$s.TargetPath = $env:LL_TARGET; $s.WorkingDirectory = $env:LL_DIR; "
              "$s.IconLocation = $env:LL_TARGET + ',0'; $s.Description = 'LagLock'; $s.Save()")
    env = dict(os.environ, LL_LINK=link, LL_TARGET=target, LL_DIR=os.path.dirname(target))
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                   env=env, check=True, capture_output=True, creationflags=CREATE_NO_WINDOW)


def _register(exe):
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY) as k:
        values = {
            "DisplayName": APP_NAME,
            "DisplayVersion": __version__,
            "Publisher": AUTHOR,
            "DisplayIcon": f"{exe},0",
            "InstallLocation": os.path.dirname(exe),
            "UninstallString": f'"{exe}" --uninstall-app',
            "URLInfoAbout": f"https://github.com/{REPO}",
        }
        for name, value in values.items():
            winreg.SetValueEx(k, name, 0, winreg.REG_SZ, value)
        for name in ("NoModify", "NoRepair"):
            winreg.SetValueEx(k, name, 0, winreg.REG_DWORD, 1)
        winreg.SetValueEx(k, "EstimatedSize", 0, winreg.REG_DWORD, os.path.getsize(exe) // 1024)


def refresh_registration():
    """Keep the "Installed apps" entry's version current after an update."""
    if is_installed():
        try:
            _register(INSTALL_EXE)
        except OSError:
            pass


def install(desktop_shortcut=True):
    """Copy the running exe to INSTALL_DIR, add shortcuts and an uninstall entry. Returns the new exe path."""
    exe = current_exe()
    if not exe:
        raise UpdateError("Only LagLock.exe can be installed.")
    os.makedirs(INSTALL_DIR, exist_ok=True)
    if os.path.normcase(exe) != os.path.normcase(INSTALL_EXE):
        tmp = INSTALL_EXE + ".new"
        with open(exe, "rb") as src, open(tmp, "wb") as dst:
            while True:
                chunk = src.read(1 << 20)
                if not chunk:
                    break
                dst.write(chunk)
        swap_in(tmp, INSTALL_EXE)
    start, desk = _shortcut_paths()
    _make_shortcut(start, INSTALL_EXE)
    if desktop_shortcut:
        _make_shortcut(desk, INSTALL_EXE)
    _register(INSTALL_EXE)
    return INSTALL_EXE


def uninstall():
    """Remove shortcuts and the uninstall entry, and delete the install folder once LagLock exits."""
    import winreg
    for link in _shortcut_paths():
        try:
            os.remove(link)
        except OSError:
            pass
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY)
    except OSError:
        pass
    if os.path.isdir(INSTALL_DIR):
        # the exe is still running: a hidden cmd waits a few seconds, then removes the folder
        subprocess.Popen(f'cmd /c ping -n 4 127.0.0.1 >nul & rmdir /s /q "{INSTALL_DIR}"',
                         creationflags=CREATE_NO_WINDOW, cwd=os.environ.get("TEMP", "C:\\"))


# ------------------------------------------------------- start with Windows

STARTUP_TASK = "LagLock"


def startup_command(exe=None, frozen=None):
    """Command registered with Task Scheduler to start LagLock silently in the tray."""
    is_frozen = FROZEN if frozen is None else frozen
    if is_frozen:
        target = exe or current_exe() or INSTALL_EXE
        return f'"{target}" --tray'
    py = exe or sys.executable
    pyw = os.path.join(os.path.dirname(py), "pythonw.exe")
    if os.path.isfile(pyw):
        py = pyw
    return f'"{py}" -m laglock --tray'


def startup_enabled():
    try:
        rc = subprocess.run(["schtasks", "/Query", "/TN", STARTUP_TASK],
                            capture_output=True, creationflags=CREATE_NO_WINDOW).returncode
        return rc == 0
    except OSError:
        return False


def set_startup(enabled, exe=None):
    """Enable or disable starting LagLock minimized in the tray at Windows logon."""
    if enabled:
        cmd = startup_command(exe=exe)
        r = subprocess.run(
            ["schtasks", "/Create", "/TN", STARTUP_TASK, "/TR", cmd,
             "/SC", "ONLOGON", "/RL", "HIGHEST", "/F"],
            capture_output=True, text=True, creationflags=CREATE_NO_WINDOW,
        )
        if r.returncode != 0:
            raise UpdateError((r.stderr or r.stdout or "Could not create startup task.").strip())
    else:
        subprocess.run(["schtasks", "/Delete", "/TN", STARTUP_TASK, "/F"],
                       capture_output=True, creationflags=CREATE_NO_WINDOW)
