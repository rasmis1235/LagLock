# LagLock

**Free per-app internet control for Windows gamers.** Block any app from the internet, cap how fast an app can download or upload, and switch on a gaming mode that cuts off everything except your game, in one click.

![LagLock gaming mode](docs/screenshot.png)

## Features

| | |
|---|---|
| ⛔ **Block apps** | Cut any program off the internet (in and out). Blocks are Windows Firewall rules, so they keep working after LagLock closes. |
| ⏱ **Speed limits** | Set a download and upload cap per app in KB/s (for example Steam at 2 MB/s while you play). |
| 🎧 **Squad mode** | Only your game, its launcher, its anti-cheat, **Discord** and **your browsers** can use the internet. |
| 🎯 **Focus mode** | Only your game, its launcher and its anti-cheat. Nothing else gets online. |
| 🔍 **Finds your games** | Scans Steam (all libraries), Epic, Riot and `X:\Games` folders. You can add any other game folder by hand. |
| 🛡 **Safe to undo** | One click on *Back to normal* restores everything. If your PC crashes in a gaming mode, LagLock offers to undo it on next start. |

<p align="center"><img src="docs/limit-dialog.png" alt="Speed limit dialog" width="320"></p>

## Requirements

- Windows 10 or 11 (Home works)
- [Python 3.9+](https://www.python.org/downloads/) (tick *Add python.exe to PATH* when installing)
- Administrator rights (LagLock asks for them when it starts)

## Install and run

```powershell
git clone https://github.com/rasmis1235/LagLock.git
cd LagLock
.\run.bat
```

`run.bat` installs the two requirements the first time (`psutil`, `pydivert`), then starts LagLock and asks for administrator rights.

Or by hand:

```powershell
python -m pip install -r requirements.txt
python -m laglock
```

## How to use

### Block an app
1. Open the **Apps** tab. It lists every program that is using the internet right now.
2. Select one or more apps (use **Add program…** for apps that are not running).
3. Click **⛔ Block**. Click **✅ Unblock** to undo.

### Limit an app's speed
1. In the **Apps** tab, double-click an app (or select it and click **⏱ Set speed limit…**).
2. Enter the download and upload limits in KB/s, or use *Quick pick*. `0` means no limit.
3. The **↓ now / ↑ now** columns show the app's current speed.

Speed limits are active while LagLock is open.

### Gaming modes
1. Open the **Gaming mode** tab and pick your game.
2. Click **🎧 Squad mode** (game + Discord + browsers) or **🎯 Focus mode** (game only).
3. When you are done, click **⏹ Back to normal**.

Need one more program online while gaming, such as OBS or a voice app? Add it under **Settings → Always allowed in gaming modes**.

## How it works

- **Blocking and gaming modes** use the built-in **Windows Firewall**. LagLock adds rules in two groups, `LagLock Block` and `LagLock Gaming`, which you can see in *Windows Defender Firewall with Advanced Security*. A gaming mode sets the default for outgoing traffic to *block* and adds *allow* rules for the game's programs, its launcher, anti-cheat services (Vanguard, EasyAntiCheat, BattlEye, EA AC, ACE, FACEIT), DNS and DHCP. Back to normal puts the old default back and removes those rules.
- **Speed limits** use the open-source [WinDivert](https://github.com/basil00/WinDivert) driver through [pydivert](https://github.com/ffalcinelli/pydivert). LagLock reads which network ports belong to which program and diverts **only the traffic of limited apps**, so your game's packets never pass through LagLock and get no extra delay. Each limited app gets a token bucket per direction. Packets above the limit wait briefly, or are dropped if the backlog grows, which makes the sender slow down.

## Undo everything

From the app: **Settings → Remove all LagLock rules**.

From an administrator PowerShell, even if the app will not start:

```powershell
python -m laglock --restore     # turn a gaming mode off
python -m laglock --uninstall   # remove every LagLock rule
```

As a last resort, without Python:

```powershell
Set-NetFirewallProfile -All -DefaultOutboundAction NotConfigured
```

## Good to know

- Games with anti-cheat that lives outside the game folder are covered for the common systems listed above. If a game cannot connect in a gaming mode, add the missing program under *Always allowed*.
- Some anti-cheat systems dislike packet drivers. LagLock only diverts traffic of apps you limit, but if a game complains, clear all limits while you play it.
- Settings are stored in `%APPDATA%\LagLock\config.json`.

## Project layout

```
laglock/
  __main__.py   start, admin prompt, --restore / --uninstall
  app.py        the window (tkinter)
  firewall.py   block rules and gaming modes (Windows Firewall)
  shaper.py     per-app speed limiter (WinDivert)
  games.py      game detection and allow lists
  config.py     settings file
run.bat         one-click start
```

## Third-party software

- [pydivert](https://github.com/ffalcinelli/pydivert) and [WinDivert](https://github.com/basil00/WinDivert): LGPL-3.0 or GPL-2.0, installed from PyPI as a separate dependency.
- [psutil](https://github.com/giampaolo/psutil): BSD-3-Clause.

## License

[MIT](LICENSE) © 2026 Rasmi Ranjan Sahoo
