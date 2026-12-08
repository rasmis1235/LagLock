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


def relaunch_as_admin(args):
    exe = sys.executable
    pythonw = os.path.join(os.path.dirname(exe), "pythonw.exe")
    if os.path.isfile(pythonw):
        exe = pythonw
    workdir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    params = " ".join(["-m", "laglock"] + [f'"{a}"' for a in args])
    rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, workdir, 1)
    return rc > 32  # ShellExecute returns > 32 on success


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    admin = is_admin()

    if "--restore" in args or "--uninstall" in args:
        if not admin:
            print("Run this from an administrator terminal.")
            return 1
        from . import firewall
        from .config import Config
        cfg = Config()
        if "--uninstall" in args:
            firewall.remove_everything()
            cfg["blocked"] = {}
            print("Removed every LagLock rule.")
        else:
            firewall.gaming_off(cfg["gaming"].get("previous"))
            print("Gaming mode off. All apps can use the internet again.")
        cfg["gaming"] = {"active": False, "mode": None, "game": None, "previous": {}}
        cfg.save()
        return 0

    if not admin and "--no-elevate" not in args:
        if relaunch_as_admin(args):
            return 0
        # user said no to the UAC prompt: open anyway in read-only mode

    from .app import run
    run(admin)
    return 0


if __name__ == "__main__":
    sys.exit(main())
