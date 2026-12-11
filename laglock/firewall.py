"""Windows Firewall control: per-app block rules and gaming modes.

Rules are created through the HNetCfg.FwPolicy2 COM object (fast, even for
hundreds of programs) from a PowerShell child process. Every rule LagLock makes
lives in one of two rule groups, so it can always be found and removed again.
"""

import hashlib
import json
import os
import subprocess
import tempfile

GROUP_BLOCK = "LagLock Block"
GROUP_GAMING = "LagLock Gaming"
CREATE_NO_WINDOW = 0x08000000


class FirewallError(RuntimeError):
    pass


_COMMON = r"""
$ErrorActionPreference = 'Stop'
$fw = New-Object -ComObject HNetCfg.FwPolicy2
function Add-Rule($name, $group, $dir, $action, $program, $proto, $remotePorts, $localPorts) {
    try { $fw.Rules.Remove($name) } catch {}
    $r = New-Object -ComObject HNetCfg.FWRule
    $r.Name = $name
    $r.Grouping = $group
    $r.Description = 'Created by LagLock'
    if ($program) { $r.ApplicationName = $program }
    if ($proto) { $r.Protocol = $proto }
    if ($remotePorts) { $r.RemotePorts = $remotePorts }
    if ($localPorts) { $r.LocalPorts = $localPorts }
    $r.Direction = $dir      # 1 = in, 2 = out
    $r.Action = $action      # 0 = block, 1 = allow
    $r.Profiles = 2147483647 # all profiles
    $r.Enabled = $true
    $fw.Rules.Add($r)
}
function Remove-Group($group) {
    $names = @($fw.Rules | Where-Object { $_.Grouping -eq $group } | ForEach-Object { $_.Name })
    foreach ($n in $names) { $fw.Rules.Remove($n) }
}
"""


def _run(script, data=None, timeout=600):
    tmp = None
    prefix = _COMMON
    if data is not None:
        fd, tmp = tempfile.mkstemp(prefix="laglock-", suffix=".json")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f)
        prefix += "$data = Get-Content -Raw -Encoding UTF8 -LiteralPath '{}' | ConvertFrom-Json\n".format(
            tmp.replace("'", "''"))
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
             "-Command", prefix + script],
            capture_output=True, text=True, timeout=timeout, creationflags=CREATE_NO_WINDOW)
    finally:
        if tmp:
            try:
                os.remove(tmp)
            except OSError:
                pass
    if proc.returncode != 0:
        raise FirewallError((proc.stderr or proc.stdout).strip() or "PowerShell failed")
    return proc.stdout.strip()


def _rule_id(path):
    return "LagLock-B-" + hashlib.sha1(path.lower().encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------- blocking

def block_apps(paths):
    """Block every program in `paths` from the network (in and out)."""
    items = [{"id": _rule_id(p), "path": p} for p in paths]
    if not items:
        return
    _run(r"""
foreach ($p in @($data)) {
    Add-Rule "$($p.id)-out" 'LagLock Block' 2 0 $p.path $null $null $null
    Add-Rule "$($p.id)-in"  'LagLock Block' 1 0 $p.path $null $null $null
}
""", items)


def unblock_apps(paths):
    ids = [_rule_id(p) for p in paths]
    if not ids:
        return
    _run(r"""
foreach ($id in @($data)) {
    try { $fw.Rules.Remove("$id-out") } catch {}
    try { $fw.Rules.Remove("$id-in") } catch {}
}
""", ids)


# ------------------------------------------------------------ gaming modes

def gaming_on(allowed_paths, previous=None):
    """Block all outbound traffic except `allowed_paths`, DNS and DHCP.

    Returns the firewall's previous default outbound action per profile, which
    gaming_off() needs to put things back. Pass `previous` when switching from
    one gaming mode to another so the original values are kept.
    """
    out = _run(r"""
$prev = @{}
foreach ($pr in Get-NetFirewallProfile) { $prev[$pr.Name] = [string]$pr.DefaultOutboundAction }
Remove-Group 'LagLock Gaming'
$i = 0
foreach ($p in @($data)) {
    $i++
    Add-Rule "LagLock-G-$i" 'LagLock Gaming' 2 1 $p $null $null $null
}
# name lookups and getting an IP address must keep working
Add-Rule 'LagLock-G-dns-udp'  'LagLock Gaming' 2 1 $null 17 '53' $null
Add-Rule 'LagLock-G-dns-tcp'  'LagLock Gaming' 2 1 $null 6  '53' $null
Add-Rule 'LagLock-G-dhcp4'    'LagLock Gaming' 2 1 $null 17 '67' '68'
Add-Rule 'LagLock-G-dhcp6'    'LagLock Gaming' 2 1 $null 17 '547' '546'
Set-NetFirewallProfile -All -Enabled True -DefaultOutboundAction Block
$prev | ConvertTo-Json -Compress
""", list(allowed_paths))
    if previous:
        return previous
    try:
        return json.loads(out.splitlines()[-1])
    except (ValueError, IndexError):
        return {}


def _allow_id(path):
    return "LagLock-G-x-" + hashlib.sha1(os.path.normcase(path).encode("utf-8")).hexdigest()[:16]


def gaming_allow(paths):
    """Add allow rules to a running gaming mode (an allowed app updated or started
    from a new folder). Does not touch the default outbound action."""
    items = [{"id": _allow_id(p), "path": p} for p in paths]
    if not items:
        return
    _run(r"""
foreach ($p in @($data)) {
    Add-Rule $p.id 'LagLock Gaming' 2 1 $p.path $null $null $null
}
""", items)


def gaming_off(previous):
    """Undo gaming_on(): restore default outbound actions and drop the allow rules."""
    restore = {}
    for name in ("Domain", "Private", "Public"):
        value = (previous or {}).get(name, "NotConfigured")
        if value not in ("Allow", "Block", "NotConfigured"):
            value = "NotConfigured"
        restore[name] = value
    _run(r"""
foreach ($prop in $data.PSObject.Properties) {
    Set-NetFirewallProfile -Name $prop.Name -DefaultOutboundAction $prop.Value
}
Remove-Group 'LagLock Gaming'
""", restore)


def remove_everything():
    """Remove every LagLock rule and set outbound traffic back to Windows' default."""
    _run(r"""
Remove-Group 'LagLock Gaming'
Remove-Group 'LagLock Block'
Set-NetFirewallProfile -All -DefaultOutboundAction NotConfigured
""")
