"""Boost mode: free CPU, disk and RAM while gaming, and put everything back afterwards.

Boost never disables or deletes anything. It
  * stops Windows services from a short list that are safe to pause (only ones
    that are running and that no running service depends on),
  * closes background apps from a list (sync clients, widgets, updaters),
  * switches to the High / Ultimate performance power plan.
It records exactly what it changed, and boost_off() undoes only that: it starts
the same services again, reopens the apps that should run in the background and
puts the old power plan back. A restart of Windows also starts the services again.
"""

import json
import os
import re
import subprocess

CREATE_NO_WINDOW = 0x08000000

# (service name, label, why it is safe to pause, on by default)
SERVICES = [
    ("SysMain", "SysMain (Superfetch)", "Preloads apps into RAM; busy disk and CPU in the background", True),
    ("WSearch", "Windows Search indexer", "Indexes files; search finds new files again after Boost off", True),
    ("DiagTrack", "Telemetry (Connected User Experiences)", "Collects and uploads usage data", True),
    ("dmwappushservice", "Telemetry push routing", "Helper for the telemetry service", True),
    ("wuauserv", "Windows Update", "No update downloads or installs while you play", True),
    ("BITS", "Background Intelligent Transfer", "Background downloads for Windows Update and other apps", True),
    ("DoSvc", "Delivery Optimization", "Shares updates with other PCs (Windows may refuse)", True),
    ("UsoSvc", "Update Orchestrator", "Schedules update scans (Windows may refuse)", True),
    ("WerSvc", "Windows Error Reporting", "Collects crash reports", True),
    ("PcaSvc", "Program Compatibility Assistant", "Watches programs for compatibility issues", True),
    ("MapsBroker", "Downloaded Maps Manager", "Updates offline maps", True),
    ("lfsvc", "Geolocation", "Location for apps; not needed by games", True),
    ("TrkWks", "Distributed Link Tracking", "Keeps shortcuts working across network drives", True),
    ("edgeupdate", "Microsoft Edge Update", "Updater; Edge itself keeps working", True),
    ("edgeupdatem", "Microsoft Edge Update (2)", "Updater; Edge itself keeps working", True),
    ("gupdate", "Google Update", "Updater; Chrome itself keeps working", True),
    ("gupdatem", "Google Update (2)", "Updater; Chrome itself keeps working", True),
    ("AdobeARMservice", "Adobe Acrobat Update", "Updater", True),
    ("Spooler", "Print Spooler", "Printing does not work until Boost off", False),
    ("Fax", "Fax", "Rarely used", True),
]

# (process name, label, why, on by default, reopen after Boost off)
APPS = [
    ("onedrive.exe", "OneDrive", "Pauses file sync; reopened after", True, True),
    ("googledrivefs.exe", "Google Drive", "Pauses file sync; reopened after", True, True),
    ("dropbox.exe", "Dropbox", "Pauses file sync; reopened after", True, True),
    ("widgets.exe", "Widgets board", "Windows starts it again when needed", True, False),
    ("widgetservice.exe", "Widgets service", "Windows starts it again when needed", True, False),
    ("phoneexperiencehost.exe", "Phone Link", "Phone notifications stop until reopened", True, False),
    ("ccxprocess.exe", "Adobe CC helper", "Adobe background helper", True, False),
    ("coresync.exe", "Adobe file sync", "Adobe background helper", True, False),
    ("adobecollabsync.exe", "Acrobat collaboration sync", "Adobe background helper", True, False),
    ("adobe desktop service.exe", "Adobe Desktop Service", "Adobe background helper", True, False),
    ("ms-teams.exe", "Microsoft Teams", "Closes Teams; leave off if you use it for voice", False, False),
    ("spotify.exe", "Spotify", "Closes music", False, False),
]

HIGH_PERFORMANCE = "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"
ULTIMATE_PERFORMANCE = "e9a42b02-d5df-448d-aa00-03f14749eb61"

DEFAULT_STATE = {"active": False, "services": [], "apps": [], "reopen": [], "power_prev": ""}


class BoostError(RuntimeError):
    pass


def default_choice():
    return {"services": [s[0] for s in SERVICES if s[3]],
            "apps": [a[0] for a in APPS if a[3]],
            "custom_apps": [],
            "power": True}


def resolve_choice(saved):
    """Fill in anything missing from a saved choice with the defaults."""
    choice = default_choice()
    for key, value in (saved or {}).items():
        if key in choice and isinstance(value, type(choice[key])):
            choice[key] = value
    return choice


def _ps(script, data):
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command",
         "$data = $env:LL_DATA | ConvertFrom-Json\n" + script],
        env=dict(os.environ, LL_DATA=json.dumps(data)),
        capture_output=True, text=True, timeout=300, creationflags=CREATE_NO_WINDOW)
    if proc.returncode != 0:
        raise BoostError((proc.stderr or proc.stdout).strip() or "PowerShell failed")
    lines = proc.stdout.strip().splitlines()
    return json.loads(lines[-1]) if lines else {}


# ------------------------------------------------------------- services

def stop_services(names):
    """Stop the running services in `names`. Returns (stopped, skipped) where skipped is [(name, reason)]."""
    if not names:
        return [], []
    out = _ps(r"""
$stopped = @(); $skipped = @()
foreach ($n in @($data)) {
    $s = Get-Service -Name $n -ErrorAction SilentlyContinue
    if (-not $s -or $s.Status -ne 'Running') { continue }
    if (@($s.DependentServices | Where-Object { $_.Status -ne 'Stopped' }).Count -gt 0) {
        $skipped += ,@($n, 'other running services need it'); continue
    }
    if (-not $s.CanStop) { $skipped += ,@($n, 'Windows does not allow stopping it'); continue }
    try {
        $s.Stop()
        $s.WaitForStatus('Stopped', [TimeSpan]::FromSeconds(10))
        $stopped += $n
    } catch {
        $e = $_.Exception; while ($e.InnerException) { $e = $e.InnerException }
        $skipped += ,@($n, [string]$e.Message)
    }
}
@{ stopped = $stopped; skipped = $skipped } | ConvertTo-Json -Compress -Depth 3
""", list(names))
    return list(out.get("stopped") or []), _pairs(out.get("skipped"))


def start_services(names):
    """Start the services in `names` again. Returns [(name, reason)] for ones that failed."""
    if not names:
        return []
    out = _ps(r"""
$failed = @()
foreach ($n in @($data)) {
    $s = Get-Service -Name $n -ErrorAction SilentlyContinue
    if (-not $s -or $s.Status -eq 'Running') { continue }
    try {
        if ($s.Status -ne 'StartPending') { $s.Start() }
        $s.WaitForStatus('Running', [TimeSpan]::FromSeconds(15))
    } catch {
        # services that only run on demand may stop again by themselves: that is fine
        $e = $_.Exception; while ($e.InnerException) { $e = $e.InnerException }
        $failed += ,@($n, [string]$e.Message)
    }
}
@{ failed = $failed } | ConvertTo-Json -Compress -Depth 3
""", list(names))
    return _pairs(out.get("failed"))


def _pairs(items):
    """[[name, reason], ...] from PowerShell JSON as [(name, reason)], whatever shape it arrives in."""
    if not items:
        return []
    if isinstance(items[0], str):  # a single pair gets flattened by ConvertTo-Json
        items = [items]
    return [(str(x[0]), str(x[-1]) if len(x) > 1 else "") for x in items if x]


# ----------------------------------------------------------------- apps

def close_apps(names, protect_pids=()):
    """Close running programs whose exe name is in `names`. Returns (closed names, exe paths)."""
    import psutil
    wanted = {n.lower() for n in names}
    procs = []
    for p in psutil.process_iter(["name", "exe"]):
        if p.pid in protect_pids or (p.info.get("name") or "").lower() not in wanted:
            continue
        procs.append(p)
    closed, paths = set(), set()
    for p in procs:
        name = p.info["name"].lower()
        exe = p.info.get("exe")
        if name == "onedrive.exe" and exe:  # let OneDrive finish what it is doing
            subprocess.run([exe, "/shutdown"], capture_output=True, timeout=20, creationflags=CREATE_NO_WINDOW)
        else:
            try:
                p.terminate()
            except psutil.Error:
                continue
        closed.add(name)
        if exe:
            paths.add(exe)
    _, alive = psutil.wait_procs(procs, timeout=5)
    for p in alive:
        try:
            p.kill()
        except psutil.Error:
            pass
    return sorted(closed), sorted(paths)


def reopen_apps(paths):
    """Start programs again as the normal (not administrator) user, through Explorer."""
    for exe in paths:
        if os.path.isfile(exe):
            subprocess.Popen(["explorer.exe", exe], creationflags=CREATE_NO_WINDOW)


# ---------------------------------------------------------------- power

def _powercfg(*args):
    return subprocess.run(["powercfg", *args], capture_output=True, text=True,
                          creationflags=CREATE_NO_WINDOW)


GUID_RE = r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})"


def active_power_scheme():
    m = re.search(GUID_RE, _powercfg("/getactivescheme").stdout, re.I)
    return m.group(1).lower() if m else ""


def pick_fast_scheme(listing):
    """From `powercfg /list` output pick Ultimate Performance, else High performance, else None.

    Ultimate Performance is usually a copy with its own GUID, so it is also found by name.
    """
    schemes = {}
    for line in listing.splitlines():
        m = re.search(GUID_RE + r"\s*\((.*?)\)", line, re.I)
        if m:
            schemes[m.group(1).lower()] = m.group(2).lower()
    for guid, name in schemes.items():
        if guid == ULTIMATE_PERFORMANCE or "ultimate" in name:
            return guid
    return HIGH_PERFORMANCE if HIGH_PERFORMANCE in schemes else None


def set_fast_power():
    """Switch to Ultimate or High performance if this PC has one. Returns the previous scheme, or ""."""
    target = pick_fast_scheme(_powercfg("/list").stdout)
    previous = active_power_scheme()
    if not target or not previous or previous == target:
        return ""
    if _powercfg("/setactive", target).returncode != 0:
        return ""
    return previous


def restore_power(previous):
    if previous:
        _powercfg("/setactive", previous)


# -------------------------------------------------------------- on / off

def boost_on(choice, protect_pids=()):
    """Apply `choice` (see default_choice). Returns (state to save, notes for the user)."""
    choice = resolve_choice(choice)
    notes = []
    stopped, skipped = stop_services(choice["services"])
    notes += [f"Kept {n}: {why.strip()}" for n, why in skipped]

    reopen_names = {a[0] for a in APPS if a[4]}
    apps = list(dict.fromkeys(n.lower() for n in choice["apps"] + choice["custom_apps"] if n.strip()))
    closed, paths = close_apps(apps, protect_pids)
    reopen = [p for p in paths if os.path.basename(p).lower() in reopen_names]

    power_prev = set_fast_power() if choice["power"] else ""
    state = {"active": True, "services": stopped, "apps": closed, "reopen": reopen, "power_prev": power_prev}
    return state, notes


def boost_off(state):
    """Undo boost_on(). Returns notes for the user (services that would not start)."""
    state = state or DEFAULT_STATE
    failed = start_services(state.get("services") or [])
    reopen_apps(state.get("reopen") or [])
    restore_power(state.get("power_prev") or "")
    return [f"{n} did not start: {why.strip()}" for n, why in failed]
