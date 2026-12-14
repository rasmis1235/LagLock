"""Game tunnel: send your game's traffic through your own WireGuard server.

A server close to the game's servers (for example a free cloud VM in the same
city) can give a shorter, steadier route than your internet provider does.
LagLock does not run a VPN itself: it drives the official WireGuard for Windows
(wireguard.exe /installtunnelservice), which keeps the tunnel up as a Windows
service, also after LagLock closes.

Tunnel profiles are WireGuard .conf files kept in %APPDATA%\\LagLock\\tunnels,
a folder only you, administrators and SYSTEM can read, because they hold your
private key. Extra settings (the address used for the ping test) live in
config.json under "tunnels".
"""

import base64
import ipaddress
import json
import os
import re
import secrets
import socket
import subprocess
import time
import urllib.request

from .config import CONFIG_DIR

CREATE_NO_WINDOW = 0x08000000
TUNNEL_DIR = os.path.join(CONFIG_DIR, "tunnels")
SERVICE_PREFIX = "WireGuardTunnel$"
WIREGUARD_DOWNLOAD = "https://www.wireguard.com/install/"
NAME_RE = re.compile(r"^[A-Za-z0-9_=+.-]{1,32}$")

DEFAULTS = {
    "port": "51820",
    "address": "10.66.0.2/32",
    "dns": "1.1.1.1",
    "allowed": "0.0.0.0/0",
    "mtu": "1280",
    "keepalive": "25",
}


class TunnelError(RuntimeError):
    pass


# ------------------------------------------------------------ X25519 keys
# WireGuard keys are Curve25519 keys (RFC 7748). Done in Python so making a
# key pair does not need WireGuard installed.

_P = 2 ** 255 - 19
_A24 = 121665


def _x25519(k, u):
    k = bytearray(k)
    k[0] &= 248
    k[31] &= 127
    k[31] |= 64
    scalar = int.from_bytes(k, "little")
    x1 = int.from_bytes(u, "little") & ((1 << 255) - 1)
    x2, z2, x3, z3, swap = 1, 0, x1, 1, 0
    for t in reversed(range(255)):
        bit = (scalar >> t) & 1
        swap ^= bit
        if swap:
            x2, x3, z2, z3 = x3, x2, z3, z2
        swap = bit
        a, b = (x2 + z2) % _P, (x2 - z2) % _P
        aa, bb = a * a % _P, b * b % _P
        e = (aa - bb) % _P
        c, d = (x3 + z3) % _P, (x3 - z3) % _P
        da, cb = d * a % _P, c * b % _P
        x3 = (da + cb) ** 2 % _P
        z3 = x1 * (da - cb) ** 2 % _P
        x2 = aa * bb % _P
        z2 = e * (aa + _A24 * e) % _P
    if swap:
        x2, x3, z2, z3 = x3, x2, z3, z2
    return (x2 * pow(z2, _P - 2, _P) % _P).to_bytes(32, "little")


def _decode_key(text):
    try:
        raw = base64.b64decode(text.strip(), validate=True)
    except (ValueError, TypeError):
        raw = b""
    if len(raw) != 32:
        raise TunnelError("A WireGuard key is 44 characters of base64 ending in '='.")
    return raw


def is_key(text):
    try:
        _decode_key(text or "")
        return True
    except TunnelError:
        return False


def generate_private_key():
    k = bytearray(secrets.token_bytes(32))
    k[0] &= 248
    k[31] &= 127
    k[31] |= 64
    return base64.b64encode(bytes(k)).decode()


def public_key(private_key):
    return base64.b64encode(_x25519(_decode_key(private_key), (9).to_bytes(32, "little"))).decode()


# --------------------------------------------------------- .conf files

def parse_conf(text):
    """Read a WireGuard .conf into {"interface": {...}, "peers": [{...}]} (keys lower case)."""
    conf = {"interface": {}, "peers": []}
    section = None
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            name = line[1:-1].strip().lower()
            if name == "interface":
                section = conf["interface"]
            elif name == "peer":
                section = {}
                conf["peers"].append(section)
            else:
                raise TunnelError(f"Unknown section [{line[1:-1]}].")
            continue
        if "=" not in line or section is None:
            raise TunnelError(f"Can't read this line: {raw.strip()}")
        key, value = line.split("=", 1)
        key, value = key.strip().lower(), value.strip()
        if key in section and key in ("address", "dns", "allowedips"):
            section[key] += ", " + value
        else:
            section[key] = value
    return conf


def check_conf(conf):
    """Raise TunnelError if the parsed conf can't work. Returns the conf."""
    iface = conf["interface"]
    if not iface.get("privatekey"):
        raise TunnelError("[Interface] needs a PrivateKey.")
    _decode_key(iface["privatekey"])
    if not iface.get("address"):
        raise TunnelError("[Interface] needs an Address, for example 10.66.0.2/32.")
    for a in split_list(iface["address"]):
        try:
            ipaddress.ip_interface(a)
        except ValueError:
            raise TunnelError(f"'{a}' is not an address like 10.66.0.2/32.")
    if not conf["peers"]:
        raise TunnelError("The file has no [Peer] (your server).")
    for peer in conf["peers"]:
        if not peer.get("publickey"):
            raise TunnelError("[Peer] needs the server's PublicKey.")
        _decode_key(peer["publickey"])
        if peer.get("presharedkey"):
            _decode_key(peer["presharedkey"])
        if not peer.get("allowedips"):
            raise TunnelError("[Peer] needs AllowedIPs, for example 0.0.0.0/0.")
        for a in split_list(peer["allowedips"]):
            try:
                ipaddress.ip_network(a, strict=False)
            except ValueError:
                raise TunnelError(f"'{a}' in AllowedIPs is not a network like 0.0.0.0/0.")
        if peer.get("endpoint"):
            split_endpoint(peer["endpoint"])
    if conf["peers"] and not any(p.get("endpoint") for p in conf["peers"]):
        raise TunnelError("[Peer] needs an Endpoint: your server's IP and port.")
    return conf


def split_list(value):
    return [v.strip() for v in (value or "").split(",") if v.strip()]


def split_endpoint(endpoint):
    """'1.2.3.4:51820' / '[2406::1]:51820' / 'host.example:51820' -> (host, port)."""
    endpoint = endpoint.strip()
    m = re.match(r"^\[([0-9A-Fa-f:.%]+)\]:(\d+)$", endpoint) or re.match(r"^([^:\[\]\s]+):(\d+)$", endpoint)
    if not m or not 0 < int(m.group(2)) < 65536:
        raise TunnelError(f"'{endpoint}' is not a server address like 1.2.3.4:51820 or [2406::1]:51820.")
    return m.group(1), int(m.group(2))


def join_endpoint(host, port):
    host = host.strip().strip("[]")
    try:
        if ipaddress.ip_address(host).version == 6:
            return f"[{host}]:{port}"
    except ValueError:
        pass
    return f"{host}:{port}"


def fields_from_conf(conf):
    """Flatten a parsed conf (one peer) into the fields of the Add/Edit dialog."""
    iface = conf["interface"]
    peer = conf["peers"][0] if conf["peers"] else {}
    host, port = ("", DEFAULTS["port"])
    if peer.get("endpoint"):
        host, port = split_endpoint(peer["endpoint"])
    return {
        "host": host, "port": str(port),
        "server_key": peer.get("publickey", ""),
        "private_key": iface.get("privatekey", ""),
        "address": iface.get("address", ""),
        "dns": iface.get("dns", ""),
        "allowed": peer.get("allowedips", ""),
        "mtu": iface.get("mtu", ""),
        "keepalive": peer.get("persistentkeepalive", ""),
        "psk": peer.get("presharedkey", ""),
    }


def build_conf(f):
    """Make .conf text from dialog fields; raises TunnelError on bad input."""
    host = (f.get("host") or "").strip()
    if not host:
        raise TunnelError("Enter your server's IP address (or host name).")
    try:
        port = int(f.get("port") or DEFAULTS["port"])
    except ValueError:
        raise TunnelError("The port must be a number, usually 51820.")
    lines = ["[Interface]",
             f"PrivateKey = {(f.get('private_key') or '').strip()}",
             f"Address = {(f.get('address') or '').strip()}"]
    if (f.get("dns") or "").strip():
        lines.append(f"DNS = {f['dns'].strip()}")
    if (f.get("mtu") or "").strip():
        if not f["mtu"].strip().isdigit() or not 576 <= int(f["mtu"]) <= 1500:
            raise TunnelError("MTU must be a number between 576 and 1500 (1280 is safe).")
        lines.append(f"MTU = {f['mtu'].strip()}")
    lines += ["", "[Peer]", f"PublicKey = {(f.get('server_key') or '').strip()}"]
    if (f.get("psk") or "").strip():
        lines.append(f"PresharedKey = {f['psk'].strip()}")
    lines += [f"Endpoint = {join_endpoint(host, port)}",
              f"AllowedIPs = {(f.get('allowed') or DEFAULTS['allowed']).strip()}"]
    if (f.get("keepalive") or "").strip():
        if not f["keepalive"].strip().isdigit():
            raise TunnelError("Keepalive must be a number of seconds, for example 25.")
        lines.append(f"PersistentKeepalive = {f['keepalive'].strip()}")
    text = "\n".join(lines) + "\n"
    check_conf(parse_conf(text))
    split_endpoint(join_endpoint(host, port))
    return text


def default_ping_target(conf):
    """Guess the server's address inside the tunnel: x.y.z.1 of our IPv4 tunnel address."""
    for a in split_list(conf["interface"].get("address")):
        try:
            iface = ipaddress.ip_interface(a)
        except ValueError:
            continue
        if iface.version == 4:
            net = iface.network if iface.network.prefixlen < 31 else ipaddress.ip_network(f"{iface.ip}/24", False)
            first = next(net.hosts())
            if first != iface.ip:
                return str(first)
    return ""


def clean_name(text):
    name = re.sub(r"[^A-Za-z0-9_=+.-]", "-", (text or "").strip())[:32].strip("-.")
    return name or "game-tunnel"


# ------------------------------------------------------------- storage

def _secure_dir():
    os.makedirs(TUNNEL_DIR, exist_ok=True)
    user = os.environ.get("USERNAME")
    domain = os.environ.get("USERDOMAIN")
    grants = ["*S-1-5-18:(OI)(CI)F", "*S-1-5-32-544:(OI)(CI)F"]  # SYSTEM, Administrators
    if user:
        grants.append(f"{domain + chr(92) if domain else ''}{user}:(OI)(CI)F")
    args = ["icacls", TUNNEL_DIR, "/inheritance:r"]
    for g in grants:
        args += ["/grant:r", g]
    subprocess.run(args, capture_output=True, creationflags=CREATE_NO_WINDOW)


def conf_path(name):
    return os.path.join(TUNNEL_DIR, name + ".conf")


def list_profiles():
    try:
        names = [f[:-5] for f in os.listdir(TUNNEL_DIR) if f.lower().endswith(".conf")]
    except OSError:
        return []
    return sorted(n for n in names if NAME_RE.match(n))


def read_profile(name):
    with open(conf_path(name), "r", encoding="utf-8-sig") as f:
        return f.read()


def save_profile(name, text, overwrite=False):
    if not NAME_RE.match(name or ""):
        raise TunnelError("Name: 1-32 letters, digits or _ = + . - (no spaces).")
    check_conf(parse_conf(text))
    _secure_dir()
    path = conf_path(name)
    if os.path.exists(path) and not overwrite:
        raise TunnelError(f"A tunnel called '{name}' already exists.")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, path)
    return path


def delete_profile(name):
    try:
        os.remove(conf_path(name))
    except FileNotFoundError:
        pass


# ------------------------------------------------------------ WireGuard

def wireguard_dir():
    for base in (os.environ.get("ProgramW6432"), os.environ.get("ProgramFiles"), r"C:\Program Files"):
        if base and os.path.isfile(os.path.join(base, "WireGuard", "wireguard.exe")):
            return os.path.join(base, "WireGuard")
    return None


def wireguard_exe():
    d = wireguard_dir()
    return os.path.join(d, "wireguard.exe") if d else None


def _run(args, timeout=60):
    try:
        proc = subprocess.run(args, capture_output=True, text=True, timeout=timeout,
                              creationflags=CREATE_NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise TunnelError(str(exc))
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def install_wireguard():
    """Install WireGuard for Windows with winget (official package)."""
    code, out = _run(["winget", "install", "--id", "WireGuard.WireGuard", "-e", "--silent",
                      "--accept-package-agreements", "--accept-source-agreements"], timeout=600)
    if not wireguard_exe():
        raise TunnelError("WireGuard did not install. Download it from wireguard.com/install.\n\n" + out[-400:])
    return True


def running_tunnels():
    """Names of WireGuard tunnel services that are running (any, not only LagLock's)."""
    import psutil
    names = []
    try:
        for svc in psutil.win_service_iter():
            n = svc.name()
            if n.startswith(SERVICE_PREFIX):
                try:
                    if svc.status() in ("running", "start_pending"):
                        names.append(n[len(SERVICE_PREFIX):])
                except Exception:
                    pass
    except Exception:
        pass
    return names


def _service_state(name):
    import psutil
    try:
        return psutil.win_service_get(SERVICE_PREFIX + name).status()
    except Exception:
        return None


def connect(name, stop_others=()):
    """Start tunnel `name` as a Windows service. Stops the tunnels in `stop_others` first."""
    exe = wireguard_exe()
    if not exe:
        raise TunnelError("WireGuard for Windows is not installed.")
    path = conf_path(name)
    if not os.path.isfile(path):
        raise TunnelError(f"Tunnel file missing: {path}")
    for other in stop_others:
        if other != name:
            disconnect(other)
    if _service_state(name) is not None:  # installed but stopped, or an old copy: start clean
        disconnect(name)
    code, out = _run([exe, "/installtunnelservice", path])
    if code != 0:
        raise TunnelError(out.strip() or "wireguard.exe could not start the tunnel.")
    for _ in range(30):
        if _service_state(name) == "running":
            return True
        time.sleep(0.5)
    raise TunnelError("The tunnel service did not start. Open the WireGuard app to see its log.")


def disconnect(name):
    exe = wireguard_exe()
    if not exe or _service_state(name) is None:
        return
    _run([exe, "/uninstalltunnelservice", name])
    for _ in range(20):
        if _service_state(name) is None:
            return
        time.sleep(0.5)


def stats(name):
    """Live numbers from `wg show <name> dump`: handshake age, bytes in/out, endpoint."""
    d = wireguard_dir()
    if not d:
        return None
    code, out = _run([os.path.join(d, "wg.exe"), "show", name, "dump"], timeout=10)
    lines = [l for l in out.splitlines() if l.strip()]
    if code != 0 or len(lines) < 2:
        return None
    p = lines[1].split("\t")
    if len(p) < 7:
        return None
    hs = int(p[4]) if p[4].isdigit() else 0
    return {"endpoint": p[2] if p[2] != "(none)" else "",
            "handshake_age": int(time.time()) - hs if hs else None,
            "rx": int(p[5]) if p[5].isdigit() else 0,
            "tx": int(p[6]) if p[6].isdigit() else 0}


def ping(target, count=10, timeout_ms=1000):
    """Ping `target` with Windows ping.exe. Returns {"sent", "lost", "min", "avg", "max", "times"}."""
    if not target:
        raise TunnelError("No address to ping. Set one with Edit…")
    try:
        ipaddress.ip_address(target)
    except ValueError:
        if not re.match(r"^[A-Za-z0-9.-]+$", target):
            raise TunnelError(f"'{target}' is not an address.")
    code, out = _run(["ping", "-n", str(count), "-w", str(timeout_ms), target], timeout=count * 3 + 10)
    times = []
    for line in out.splitlines():
        if "TTL=" in line.upper() or "ttl=" in line:
            m = re.search(r"[=<]\s*(\d+)\s*ms", line)
            if m:
                times.append(int(m.group(1)))
    if not times:
        return {"sent": count, "lost": count, "min": None, "avg": None, "max": None, "jitter": None, "times": []}
    jitter = round(sum(abs(b - a) for a, b in zip(times, times[1:])) / (len(times) - 1), 1) if len(times) > 1 else 0.0
    return {"sent": count, "lost": count - len(times), "min": min(times),
            "avg": round(sum(times) / len(times), 1), "max": max(times), "jitter": jitter, "times": times}


# --------------------------------------------------------- split tunnelling

AWS_IP_RANGES_URL = "https://ip-ranges.amazonaws.com/ip-ranges.json"
AWS_GAME_REGIONS = [
    ("AWS Mumbai (ap-south-1 — Valorant / Riot India)", "ap-south-1"),
    ("AWS Singapore (ap-southeast-1)", "ap-southeast-1"),
    ("AWS Tokyo (ap-northeast-1)", "ap-northeast-1"),
    ("AWS Frankfurt (eu-central-1)", "eu-central-1"),
    ("AWS Virginia (us-east-1)", "us-east-1"),
    ("AWS Oregon (us-west-2)", "us-west-2"),
]


def _resolve_ipv4(host):
    host = (host or "").strip().strip("[]")
    if not host:
        return None
    try:
        ip = ipaddress.ip_address(host)
        return ip if ip.version == 4 else None
    except ValueError:
        pass
    try:
        info = socket.getaddrinfo(host, None, socket.AF_INET)
        if info:
            return ipaddress.ip_address(info[0][4][0])
    except OSError:
        pass
    return None


def exclude_endpoint(cidrs, endpoint_host):
    """Return sorted, collapsed IPv4 CIDRs with `endpoint_host` excluded so the tunnel never loops."""
    nets = []
    for c in cidrs:
        try:
            n = ipaddress.ip_network(c.strip(), strict=False)
        except ValueError:
            continue
        if n.version == 4:
            nets.append(n)
    ep = _resolve_ipv4(endpoint_host)
    if ep is not None:
        ep_net = ipaddress.ip_network(f"{ep}/32")
        out = []
        for n in nets:
            if ep in n:
                out.extend(n.address_exclude(ep_net))
            else:
                out.append(n)
        nets = out
    return [str(n) for n in ipaddress.collapse_addresses(nets)]


def fetch_aws_region_cidrs(region, endpoint_host="", timeout=15):
    """Fetch EC2 IPv4 ranges for an AWS region, excluding the tunnel endpoint itself."""
    req = urllib.request.Request(AWS_IP_RANGES_URL, headers={"User-Agent": "LagLock"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.load(r)
    raw = [p["ip_prefix"] for p in data.get("prefixes", [])
           if p.get("region") == region and p.get("service") == "EC2" and p.get("ip_prefix")]
    if not raw:
        raise TunnelError(f"No AWS EC2 IPv4 ranges found for region '{region}'.")
    return ", ".join(exclude_endpoint(raw, endpoint_host))


def learn_game_cidrs(game_folders, endpoint_host="", running_ips=None):
    """Collect /24 IPv4 subnets for global IPs a running game connects to, excluding `endpoint_host`."""
    ips = list(running_ips) if running_ips is not None else []
    if running_ips is None:
        try:
            import psutil
        except ImportError:
            raise TunnelError("psutil is required to inspect running game connections.")
        prefixes = [os.path.normcase(os.path.normpath(f)) + os.sep for f in game_folders if f]
        game_pids = set()
        for p in psutil.process_iter(["pid", "exe"]):
            try:
                exe = p.info.get("exe")
                if exe and (not prefixes or any(
                        os.path.normcase(os.path.normpath(exe)).startswith(pre) for pre in prefixes)):
                    game_pids.add(p.info["pid"])
            except (psutil.Error, OSError):
                pass
        for c in psutil.net_connections(kind="inet"):
            if c.pid in game_pids and c.raddr:
                ips.append(c.raddr.ip)
    nets = []
    for raw in ips:
        try:
            ip = ipaddress.ip_address(raw)
        except ValueError:
            continue
        if ip.version == 4 and ip.is_global:
            nets.append(f"{ip}/24")
    if not nets:
        return ""
    return ", ".join(exclude_endpoint(nets, endpoint_host))


# --------------------------------------------------------- server script

def server_script(client_public_key, client_address, port=51820, tunnel_net="10.66.0.0/24",
                  server_address="10.66.0.1/24"):
    """Bash script for a fresh Ubuntu/Debian server that sets up WireGuard for this PC.

    It prints the server's public key at the end, which goes into LagLock.
    """
    _decode_key(client_public_key)
    client_ip = str(ipaddress.ip_interface(split_list(client_address)[0]).ip)
    return f"""#!/bin/bash
# LagLock game tunnel: WireGuard server setup. Run on a fresh Ubuntu/Debian VM:
#   sudo bash laglock-server.sh
# Then open UDP port {port} (IPv4 and IPv6) in your cloud provider's firewall.
set -e
export DEBIAN_FRONTEND=noninteractive
apt-get update -y
apt-get install -y wireguard iptables
umask 077
[ -f /etc/wireguard/server.key ] || wg genkey > /etc/wireguard/server.key
SERVER_KEY=$(cat /etc/wireguard/server.key)
NIC=$(ip route show default | awk '{{print $5; exit}}')
cat > /etc/wireguard/wg0.conf <<EOF
[Interface]
Address = {server_address}
ListenPort = {port}
PrivateKey = $SERVER_KEY
MTU = 1280
PostUp = iptables -t nat -A POSTROUTING -s {tunnel_net} -o $NIC -j MASQUERADE; iptables -I FORWARD 1 -i wg0 -j ACCEPT; iptables -I FORWARD 1 -o wg0 -m state --state RELATED,ESTABLISHED -j ACCEPT; iptables -I INPUT 1 -p udp --dport {port} -j ACCEPT
PostDown = iptables -t nat -D POSTROUTING -s {tunnel_net} -o $NIC -j MASQUERADE; iptables -D FORWARD -i wg0 -j ACCEPT; iptables -D FORWARD -o wg0 -m state --state RELATED,ESTABLISHED -j ACCEPT; iptables -D INPUT -p udp --dport {port} -j ACCEPT

[Peer]
PublicKey = {client_public_key}
AllowedIPs = {client_ip}/32
EOF
echo 'net.ipv4.ip_forward=1' > /etc/sysctl.d/99-laglock-wg.conf
sysctl -p /etc/sysctl.d/99-laglock-wg.conf
systemctl enable wg-quick@wg0
systemctl restart wg-quick@wg0
echo
echo "=============================================================="
echo " Server public key (paste into LagLock):"
wg pubkey < /etc/wireguard/server.key
echo " Server IPv4: $(curl -4 -s --max-time 5 https://api.ipify.org || echo unknown)"
echo " Server IPv6: $(curl -6 -s --max-time 5 https://api6.ipify.org || echo none)"
echo "=============================================================="
"""
