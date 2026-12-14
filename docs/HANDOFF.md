# LagLock handoff

State of the project as of 2026-12-14 (version **1.8.3**). Read this before changing anything.

## What LagLock is

A free, open-source (Apache-2.0) Windows app for gamers, written in Python with tkinter. It needs
administrator rights (Windows Firewall rules, WinDivert, services). Author: Rasmi Ranjan Sahoo.

Main features, by tab:

| Tab | What it does |
|---|---|
| Gaming mode | Lists installed games (Steam, Epic, Riot, `X:\Games\*`, custom). **Squad** mode allows game + launcher + anti-cheat + Discord + browsers; **Focus** allows game only. Every other program is blocked outbound. **Boost** pauses safe services, closes sync apps, switches to a fast power plan |
| Game tunnel | WireGuard tunnel profiles (official WireGuard for Windows), server setup script, live stats, ping test |
| Stream | Streaming apps stay online in gaming modes, one-click OBS setup and scenes (horizontal + vertical for Shorts), free YouTube alerts and chat bot |
| Apps | Per-app block rules and per-app speed limits (WinDivert) |
| Settings | Always allowed list, automatic game mode, close-to-tray, updates, clean up |
| About | Version, install on this PC, check for updates |

Background behaviour:

- **Tray** (`tray.py`, pure ctypes): closing the window hides LagLock in the tray.
- **Game watcher** (`app.py`, every 4 s): when a listed game starts, turns on that game's last
  mode + Boost + last tunnel; when the game has been gone for about 12 s, turns them all off and
  remembers the setup. Skips non-games such as Wallpaper Engine (`games.NOT_GAMES`).
- **Update-proof allow list** (`games.app_family`): an Always allowed entry allows the whole app
  family, including new version folders (`app-1.2.3`, `0.270.0.12`, Store packages). While a mode
  is on, newly started programs of an allowed family get allow rules (`firewall.gaming_allow`).
- **Auto update** (`updater.py`): checks the latest GitHub release at start and every 6 h,
  verifies SHA-256, swaps `LagLock.exe`.

## Code map

| File | Role |
|---|---|
| `laglock/__main__.py` | Entry point, UAC elevation, `--restore`, `--uninstall`, `--uninstall-app` |
| `laglock/app.py` | The whole tkinter UI and the glue (`LagLockApp`) |
| `laglock/config.py` | `%APPDATA%\LagLock\config.json`, defaults and type checking |
| `laglock/firewall.py` | Rules via `HNetCfg.FwPolicy2` from PowerShell; groups `LagLock Block` and `LagLock Gaming` |
| `laglock/games.py` | Game scanning, allow-list building, app families, running-game detection |
| `laglock/boost.py` | Services / apps / power plan on and off |
| `laglock/shaper.py` | Per-app speed limiter on WinDivert (`pydivert`) |
| `laglock/tunnel.py` | WireGuard keys (pure Python X25519), .conf build/parse, tunnel services |
| `laglock/stream.py` | OBS websocket control, vertical plugin, YouTube API alerts, local overlay server |
| `laglock/tray.py` | Notification-area icon and menu (ctypes, own thread) |
| `laglock/updater.py` | Install, self-update, Windows "Installed apps" registration |
| `tests/test_core.py` | Unit tests that run without admin rights |

Rules for code in `app.py`: background work goes through `run_bg(work, done, message)`; `done`
runs on the tk thread. Never touch tk from another thread (the tray hands clicks over through
the same results queue).

## Build, test, release

```powershell
python -m pip install -r requirements.txt
python -m unittest discover -s tests
.\run.bat          # run from source (asks for admin)
.\build.bat        # dist\LagLock.exe with PyInstaller
```

Release steps:

1. Bump the version in `laglock/__init__.py` and `version_info.txt` (4 places), add a
   `CHANGELOG.md` entry.
2. Commit as `LagLock X.Y.Z: short summary`, push `main`.
3. Tag `vX.Y.Z` (annotated, same message) and push the tag. GitHub Actions
   (`.github/workflows/build.yml`) runs the tests, builds `LagLock.exe` and publishes the release.
   Installed copies update themselves from that release.

Commit rule: commits and PRs carry **only the author's name**. No `Co-Authored-By` lines or other
AI attribution.

## Not verified yet

- Automatic game mode, Boost chaining and the incremental allow rules were unit tested and smoke
  tested without admin rights, but not yet confirmed end to end in a real match.
- The streaming features (1.7.0 to 1.8.3) depend on OBS 28+, the Aitum Vertical plugin and the
  user's own Google Cloud OAuth client; they have no automated tests beyond helpers.

## Ideas / next steps

- **Game-only tunnel (split tunnelling).** Today a tunnel sends all traffic (`AllowedIPs =
  0.0.0.0/0`). WireGuard routes by destination IP, not by program, so "only the game" means
  setting `AllowedIPs` to the game servers' ranges:
  - Riot's own network (AS6507) has no India ranges; Valorant Mumbai servers appear to run in AWS
    `ap-south-1`. AWS publishes its ranges at `https://ip-ranges.amazonaws.com/ip-ranges.json`
    (57 IPv4 EC2 ranges for `ap-south-1` on 2026-12-12).
  - Plan: per game a range source (publisher ASN from RIPEstat, or AWS region), plus "learn from
    this match" (record the IPs the game exe talks to). Exclude the tunnel server's own endpoint
    from `AllowedIPs`, or the tunnel routes into itself. Set ranges before a match, never during.
  - True per-exe routing (rewriting packets with WinDivert) is possible but risky with
    anti-cheat; not recommended.
- Start with Windows (tray only) so automatic game mode works without opening LagLock.
