"""Start LagLock: python -m laglock [--no-elevate | --restore | --uninstall]"""

import ctypes
import os
import sys

from . import APP_NAME


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


FROZEN = getattr(sys, "frozen", False)  # running as LagLock.exe


def say(text):
    """Print, or show a message box when there is no console (LagLock.exe)."""
    if FROZEN or sys.stdout is None:
        ctypes.windll.user32.MessageBoxW(None, text, APP_NAME, 0x40)
    else:
        print(text)


def relaunch_as_admin(args):
    quoted = [f'"{a}"' for a in args]
    if FROZEN:
        exe, workdir, params = sys.executable, os.path.dirname(sys.executable), " ".join(quoted)
    else:
        exe = sys.executable
        pythonw = os.path.join(os.path.dirname(exe), "pythonw.exe")
        if os.path.isfile(pythonw):
            exe = pythonw
        workdir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        params = " ".join(["-m", "laglock"] + quoted)
    os.environ["PYINSTALLER_RESET_ENVIRONMENT"] = "1"  # see updater.fresh_child_env
    rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, workdir, 1)
    return rc > 32  # ShellExecute returns > 32 on success


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    admin = is_admin()

    if "--uninstall-app" in args:  # from Windows "Installed apps"
        if not admin:
            say("Run this as administrator.")
            return 1
        if ctypes.windll.user32.MessageBoxW(
                None, "Uninstall LagLock?\n\nThis removes every LagLock firewall rule, turns off its game "
                      "tunnel and removes the shortcuts and the program. Your settings stay in %APPDATA%\\LagLock.", APP_NAME, 0x24) != 6:  # 6 = Yes
            return 0
        from . import boost, firewall, tunnel, updater
        from .config import Config
        cfg = Config()
        try:
            if cfg["boost"].get("active"):
                boost.boost_off(cfg["boost"])
                cfg["boost"] = dict(boost.DEFAULT_STATE)
            for name in set(tunnel.running_tunnels()) & set(tunnel.list_profiles()):
                tunnel.disconnect(name)
            firewall.remove_everything()
        except Exception as exc:  # still remove the program
            say(f"Could not undo everything: {exc}")
        cfg["blocked"] = {}
        cfg["gaming"] = {"active": False, "mode": None, "game": None, "previous": {}}
        cfg.save()
        updater.uninstall()
        updater.set_startup(False)
        say("LagLock was uninstalled.")
        return 0

    if "--restore" in args or "--uninstall" in args:
        if not admin:
            say("Run this as administrator.")
            return 1
        from . import firewall
        from .config import Config
        cfg = Config()
        from . import boost
        boosted = cfg["boost"].get("active")
        if boosted:
            boost.boost_off(cfg["boost"])
            cfg["boost"] = dict(boost.DEFAULT_STATE)
        if "--uninstall" in args:
            firewall.remove_everything()
            cfg["blocked"] = {}
            say("Removed every LagLock rule." + (" Boost mode turned off." if boosted else ""))
        else:
            firewall.gaming_off(cfg["gaming"].get("previous"))
            say("Gaming mode off. All apps can use the internet again." +
                (" Boost mode turned off: services and power plan restored." if boosted else ""))
        cfg["gaming"] = {"active": False, "mode": None, "game": None, "previous": {}}
        cfg.save()
        return 0

    if not admin and "--no-elevate" not in args:
        if relaunch_as_admin(args):
            return 0
        # user said no to the UAC prompt: open anyway in read-only mode

    from .app import run
    run(admin, start_hidden=("--tray" in args))
    return 0


if __name__ == "__main__":
    sys.exit(main())
