<p align="center">
  <img src="laglock/assets/laglock-256.png" width="110" alt="LagLock logo">
</p>

<h1 align="center">LagLock</h1>

<p align="center">
  <b>Free, open-source internet control for Windows gamers.</b><br>
  Block any app, cap any app's speed, and keep everything except your game offline while you play.
</p>

<p align="center">
  <a href="https://github.com/rasmis1235/LagLock/releases/latest"><img src="https://img.shields.io/github/v/release/rasmis1235/LagLock?label=download&color=7c3aed" alt="Download"></a>
  <a href="https://github.com/rasmis1235/LagLock/releases"><img src="https://img.shields.io/github/downloads/rasmis1235/LagLock/total?color=7c3aed" alt="Downloads"></a>
  <a href="https://github.com/rasmis1235/LagLock/actions"><img src="https://img.shields.io/github/actions/workflow/status/rasmis1235/LagLock/build.yml?label=build" alt="Build"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache%202.0-blue" alt="License"></a>
  <img src="https://img.shields.io/badge/Windows-10%20%7C%2011-0078d4" alt="Windows 10 and 11">
  <a href="https://github.com/rasmis1235/LagLock/stargazers"><img src="https://img.shields.io/github/stars/rasmis1235/LagLock?style=social" alt="Stars"></a>
</p>

<p align="center">
  <a href="https://github.com/rasmis1235/LagLock/releases/latest"><b>⬇ Download LagLock.exe</b></a>
  ·
  <a href="#how-to-use">How to use</a>
  ·
  <a href="https://github.com/rasmis1235/LagLock/issues/new/choose">Report a problem</a>
</p>

![LagLock gaming mode](docs/screenshot.png)

## Why LagLock?

Windows updates, OneDrive, browsers and launchers download in the background while you play. That causes **lag spikes and packet loss** in online games. Tools that fix this per app usually cost money. LagLock is a **free NetLimiter alternative** made for gamers:

| | |
|---|---|
| ⛔ **Block apps** | Cut any program off the internet. Blocks are Windows Firewall rules, so they keep working after LagLock closes. |
| ⏱ **Speed limits** | Set a download and upload cap per app, for example Steam at 2 MB/s while you play. |
| 🎧 **Squad mode** | Only your game, its launcher, its anti-cheat, **Discord** and **your browsers** can use the internet. |
| 🎯 **Focus mode** | Only your game, its launcher and its anti-cheat. Nothing else gets online. |
| 🔗 **Game tunnel** | Route your game through **your own WireGuard server** close to the game's servers, for a shorter, steadier path than your internet provider's. Add your server's IP and keys, or import a `.conf`. |
| 🔍 **Finds your games** | Scans Steam (all libraries), Epic, Riot and `X:\Games` folders. Any other game can be added by hand. |
| 🛡 **Safe to undo** | One click on *Back to normal* restores everything. If your PC crashes in a gaming mode, LagLock offers to undo it on the next start. |
| 🪶 **Light** | Your game's traffic never passes through LagLock, so it adds **no delay** to your game. |

<p align="center"><img src="docs/limit-dialog.png" alt="Speed limit dialog" width="320"></p>

## Download

**[⬇ LagLock.exe from the latest release](https://github.com/rasmis1235/LagLock/releases/latest)**. One file, no Python needed.

The first time it opens, LagLock offers to **install itself**: it copies itself to `%LOCALAPPDATA%\Programs\LagLock`, adds Start menu and desktop shortcuts and appears in Windows **Settings → Apps → Installed apps**, where you can uninstall it like any other program. You can say no and keep using the single file, or install later from the **About** tab.

**Automatic updates:** LagLock checks GitHub for a new release when it starts and every 6 hours. A new `LagLock.exe` is downloaded, checked against the SHA-256 checksum GitHub publishes for it and swapped in; restart LagLock to use it (it asks, except during a gaming mode). Turn this off under **Settings → Updates**.

Windows asks for administrator rights when it starts: LagLock needs them to change firewall rules and to limit speed. Because the exe is new and not code-signed, Windows SmartScreen may warn you. Click **More info → Run anyway**, or build it yourself from source (below).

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

Need one more program online while gaming, such as OBS or a voice app? Add it under **Settings → Always allowed in gaming modes**: **Add…** to browse for an exe, **From running…** to pick programs that are open right now (ones using the internet are marked ●), or **Bulk edit…** to paste a whole list of paths, one per line.

### Boost mode
Frees CPU, disk and RAM while you play. In the **Gaming mode** tab click **⚡ Boost on**; click **↩ Boost off** to put everything back. It works on its own or together with Squad/Focus mode.

Boost on:
- **pauses background Windows services** that are safe to stop: SysMain (Superfetch), the Search indexer, telemetry, Windows Update, BITS, Delivery Optimization, error reporting, Edge/Google/Adobe updaters and a few more. Only services that are running and that nothing else needs are stopped. Nothing is disabled: Boost off starts them again, and so does restarting Windows.
- **closes background apps**: OneDrive, Google Drive and Dropbox (reopened by Boost off), Widgets, Phone Link and Adobe helpers.
- **switches to the Ultimate or High performance power plan** if your PC has one. Boost off puts your old plan back.

**Choose what Boost stops…** lets you switch every item on or off and add your own programs to close. Services that keep games, sound, network, input, anti-cheat and security working are never on the list. If LagLock closes or crashes while Boost is on, it offers to turn it off next time, and `LagLock.exe --restore` turns it off too.

### Game tunnel
Sends your game's traffic through your own WireGuard server. If your internet provider takes a long or unsteady route to the game's servers (mobile data, CGNAT, far-away peering), a server in the **same city or cloud region as the game's servers** can lower ping and jitter. Example: Valorant Mumbai over Indian mobile data went from about 77 ms to 58 ms through an AWS Mumbai server reached over IPv6.

You need your own server, which is often free: a free-tier or always-free cloud VM, or any VPS with WireGuard. LagLock does not provide one.

1. Open the **Game tunnel** tab and click **Add your server…**.
2. **Already have a WireGuard server?** Fill in its IP (IPv4 or IPv6) and port, the server's public key and your tunnel address. LagLock makes your key pair; put **Your public key** on the server. Or click **Import .conf…** to use a config file from your server or provider.
3. **No server yet?** Fill in a name, click **Server setup script…**, run that script on a fresh Ubuntu VM (`sudo bash laglock-server.sh`) and open UDP port 51820 in your cloud firewall. Paste the server public key and IP it prints back into LagLock.
4. Click **Save**, pick the tunnel and click **🔗 Connect**. **Test ping** checks the route through the tunnel. **⛓ Disconnect** goes back to your normal internet.

Tips:
- Your mobile provider gives you **native IPv6**? Try the server's IPv6 address as the server IP. It can skip your provider's IPv4 translation (464XLAT/CGNAT) and save a few more ms.
- While connected **all** your PC's traffic goes through the server. Disconnect for big downloads so you don't use up the server's free data allowance.
- The tunnel keeps running after LagLock closes, like any VPN. Gaming modes allow WireGuard automatically.
- Switching tunnels drops the connection for a few seconds: do it between matches.

The tunnel uses the official [WireGuard for Windows](https://www.wireguard.com/install/); LagLock offers to install it the first time. Your private key is stored in `%APPDATA%\LagLock\tunnels`, a folder only you, administrators and SYSTEM can read, and never leaves your PC.

## Run from source

Needs [Python 3.9+](https://www.python.org/downloads/).

```powershell
git clone https://github.com/rasmis1235/LagLock.git
cd LagLock
.\run.bat
```

`run.bat` installs the requirements the first time (`psutil`, `pydivert`) and starts LagLock. To build your own `LagLock.exe`, run `.\build.bat`.

## How it works

- **Blocking and gaming modes** use the built-in **Windows Firewall**. LagLock adds rules in two groups, `LagLock Block` and `LagLock Gaming`, which you can see in *Windows Defender Firewall with Advanced Security*. A gaming mode sets the default for outgoing traffic to *block* and adds *allow* rules for the game's programs, its launcher, anti-cheat services (Vanguard, EasyAntiCheat, BattlEye, EA AC, ACE, FACEIT), DNS and DHCP. Back to normal puts the old default back and removes those rules.
- **Speed limits** use the open-source [WinDivert](https://github.com/basil00/WinDivert) driver through [pydivert](https://github.com/ffalcinelli/pydivert). LagLock reads which network ports belong to which program and diverts **only the traffic of limited apps**. Each limited app gets a token bucket per direction. Packets above the limit wait briefly, or are dropped if the backlog grows, which makes the sender slow down.

- **Game tunnel** drives the official WireGuard for Windows: each profile is a standard WireGuard `.conf`, started as the Windows service `WireGuardTunnel$<name>` with `wireguard.exe /installtunnelservice`, and stopped with `/uninstalltunnelservice`. Key pairs are made in LagLock (Curve25519, RFC 7748), so you can set up a server before installing anything.

## Undo everything

From the app: **Settings → Remove all LagLock rules**.

From an administrator terminal, even if the app will not start:

```powershell
LagLock.exe --restore      # turn a gaming mode and Boost off (from source: python -m laglock --restore)
LagLock.exe --uninstall    # remove every LagLock rule (from source: python -m laglock --uninstall)
```

As a last resort, without LagLock, in an administrator PowerShell:

```powershell
Set-NetFirewallProfile -All -DefaultOutboundAction NotConfigured
```

## FAQ

**Is it safe with anti-cheat?** LagLock only uses Windows Firewall rules and, for apps you limit, the signed WinDivert driver. It never touches the game's process or memory. If a game complains, clear all speed limits while you play it. Gaming modes need no driver.

**A game can't connect in a gaming mode.** Its launcher or anti-cheat probably lives outside the game folder. Add that program under *Settings → Always allowed*, and please [open an issue](https://github.com/rasmis1235/LagLock/issues/new/choose) so it can be added for everyone.

**Will the game tunnel lower my ping?** Only if your provider's route to the game is the problem. A tunnel can't make the first hop (your Wi-Fi or mobile network) faster, and a server far from the game's servers makes ping worse. Pick a server in the same city or cloud region as the game's servers. Compare the in-game ping with the tunnel on and off.

**Is the game tunnel allowed by anti-cheat?** It is an ordinary VPN at the network level and never touches the game. Riot, Valve and others allow VPN use in general, but follow your game's rules.

**Does it work on Windows 11 Home?** Yes.

**Where are my settings?** `%APPDATA%\LagLock\config.json`.

## Contributing

Bug reports, game fixes and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md).

If LagLock helped you, **give it a ⭐**. It helps other gamers find it.

## License and credit

LagLock is © 2026 **Rasmi Ranjan Sahoo** and licensed under the [Apache License 2.0](LICENSE).

You may use, change and share it for free, **as long as you give credit**. Keep the [NOTICE](NOTICE) file and the copyright notices, and credit the author in your README, docs or About screen:

> Based on [LagLock](https://github.com/rasmis1235/LagLock) by Rasmi Ranjan Sahoo

### Third-party software

- [pydivert](https://github.com/ffalcinelli/pydivert) and [WinDivert](https://github.com/basil00/WinDivert): LGPL-3.0 or GPL-2.0
- [psutil](https://github.com/giampaolo/psutil): BSD-3-Clause
- [WireGuard for Windows](https://www.wireguard.com/) (not bundled; installed separately when you use the game tunnel): MIT. WireGuard is a registered trademark of Jason A. Donenfeld.
