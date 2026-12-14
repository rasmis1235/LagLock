<p align="center">
  <img src="laglock/assets/laglock-256.png" width="110" alt="LagLock logo">
</p>

<h1 align="center">LagLock</h1>

<p align="center">
  <b>Free, open-source internet control for Windows gamers.</b><br>
  Block any app, cap any app's speed, and keep everything except your game (and your stream) offline while you play.
</p>

<p align="center">
  <a href="https://github.com/rasmis1235/LagLock/releases/latest"><img src="https://img.shields.io/github/v/release/rasmis1235/LagLock?label=download&color=7c3aed" alt="Download"></a>
  <a href="https://github.com/rasmis1235/LagLock/releases"><img src="https://img.shields.io/github/downloads/rasmis1235/LagLock/total?color=7c3aed" alt="Downloads"></a>
  <a href="https://github.com/rasmis1235/LagLock/actions"><img src="https://img.shields.io/github/actions/workflow/status/rasmis1235/LagLock/build.yml?label=build" alt="Build"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache%202.0-blue" alt="License"></a>
  <img src="https://img.shields.io/badge/Windows-10%20%7C%2011-0078d4" alt="Windows 10 and 11">
  <a href="https://github.com/rasmis1235/LagLock/discussions"><img src="https://img.shields.io/github/discussions/rasmis1235/LagLock?color=7c3aed" alt="Discussions"></a>
  <a href="https://github.com/rasmis1235/LagLock/stargazers"><img src="https://img.shields.io/github/stars/rasmis1235/LagLock?style=social" alt="Stars"></a>
</p>

<p align="center">
  <a href="https://github.com/rasmis1235/LagLock/releases/latest"><b>⬇ Download LagLock.exe</b></a>
  ·
  <a href="#how-to-use">How to use</a>
  ·
  <a href="#stream-mode">Stream setup</a>
  ·
  <a href="https://github.com/rasmis1235/LagLock/discussions">Community</a>
  ·
  <a href="https://github.com/rasmis1235/LagLock/issues/new/choose">Report a problem</a>
</p>

![LagLock gaming mode](docs/screenshot.png)

## Why LagLock?

Windows updates, OneDrive, browsers and launchers download in the background while you play. That causes **lag spikes and packet loss** in online games. Tools that fix this per app usually cost money. LagLock is a **free NetLimiter alternative** made for gamers:

| | |
|---|---|
| ⛔ **Block apps** | Cut any program off the internet. Blocks are Windows Firewall rules, so they keep working after LagLock closes. |
| ⏱ **Speed limits** | Set a download and upload cap per app (or toggle the one-click **⚡ Limit updaters & browsers** preset), and see active connection counts (`Conns`) per app. |
| 🎧 **Squad mode** | Only your game, its launcher, its anti-cheat, **Discord / TeamSpeak / Mumble** and **your browsers** can use the internet. |
| 🎯 **Focus mode** | Only your game, its launcher and its anti-cheat. Nothing else gets online. |
| 🔗 **Game tunnel** | Route your game (or **only your game's server IPs** via split tunnelling) through **your own WireGuard server** close to the game's servers, with live ping & jitter monitoring. |
| 📡 **Stream mode** | Stream while you play without lag: **OBS, Streamlabs, XSplit and Twitch Studio stay online** in gaming modes. LagLock guides your setup, sets up OBS (animated Starting Soon / Live Game / BRB / Ending + vertical Shorts scenes), switches scenes when your game starts and closes, and runs **free YouTube alerts**: new subscribers, Super Chats with name, amount and message, members and like goals pop up on stream, and a chat bot thanks people. |
| 🔍 **Finds your games** | Scans Steam (all libraries), Epic, Riot, Xbox / Game Pass, Battle.net, EA App, Ubisoft Connect, GOG Galaxy and `X:\Games` folders. Any other game can be added by hand. |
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
1. In the **Apps** tab, double-click an app (or select it and click **⏱ Set speed limit…**), or click **⚡ Limit updaters & browsers** to cap active launchers, sync apps and browsers at 512 KB/s down / 256 KB/s up.
2. Enter the download and upload limits in KB/s, or use *Quick pick*. `0` means no limit.
3. The **Conns** and **↓ now / ↑ now** columns show active connections and current speed.

Speed limits are active while LagLock is open.

### Gaming modes
1. Open the **Gaming mode** tab and pick your game.
2. Click **🎧 Squad mode** (game + Discord + browsers) or **🎯 Focus mode** (game only).
3. When you are done, click **⏹ Back to normal**. Or use global hotkeys (`Ctrl+Alt+Shift+G` for gaming mode, `Ctrl+Alt+Shift+B` for Boost) and enable **Start minimized in the tray when Windows signs in** under **Settings**.

Need one more program online while gaming, such as OBS or a voice app? Add it under **Settings → Always allowed in gaming modes**: **Add…** to browse for an exe, **From running…** to pick programs that are open right now (ones using the internet are marked ●), or **Bulk edit…** to paste a whole list of paths, one per line.

### Boost mode
Frees CPU, disk and RAM while you play. In the **Gaming mode** tab click **⚡ Boost on**; click **↩ Boost off** to put everything back. It works on its own or together with Squad/Focus mode.

Boost on:
- **pauses background Windows services** that are safe to stop: SysMain (Superfetch), the Search indexer, telemetry, Windows Update, BITS, Delivery Optimization, error reporting, Edge/Google/Adobe updaters and a few more. Only services that are running and that nothing else needs are stopped. Nothing is disabled: Boost off starts them again, and so does restarting Windows.
- **closes background apps**: OneDrive, Google Drive and Dropbox (reopened by Boost off), Widgets, Phone Link and Adobe helpers.
- **switches to the Ultimate or High performance power plan** if your PC has one. Boost off puts your old plan back.

**Choose what Boost stops…** lets you switch every item on or off and add your own programs to close. Services that keep games, sound, network, input, anti-cheat and security working are never on the list. If LagLock closes or crashes while Boost is on, it offers to turn it off next time, and `LagLock.exe --restore` turns it off too.

### Stream mode

Open the **Stream** tab. Everything here is free and optional; use only the parts you want.

#### 1. Keep your stream online in gaming modes
**Keep OBS, Streamlabs, XSplit, Twitch Studio and the alert bot online** is on by default. Squad and Focus mode then allow your streaming app (every program in its install folder, including OBS's browser sources) and LagLock itself, so your stream and alerts never drop while everything else is blocked. Other tools (a voice changer, a stream deck app) go under **Settings → Always allowed**.

#### 2. Set up OBS
You need [OBS Studio](https://obsproject.com/download) 28 or newer (free).

1. Close OBS, then click **Set up OBS connection**. LagLock switches on OBS's built-in remote control (obs-websocket) with a random password. It only listens on your PC.
2. Click **Open OBS**, pick your game in the **Gaming mode** tab, then click **Build stream scenes**. LagLock adds a scene collection **LagLock Stream**:

   | Scene | What viewers see |
   |---|---|
   | **Starting Soon** | animated countdown screen, subscriber goal, latest sub and Super Chat, your highlight clips playing in a phone frame |
   | **Live Game** | your game (Game Capture of the game you picked, or any full-screen game) with a small animated corner panel, chat and alerts. When the game is not on screen (menus, alt-tab) an animated *Match loading* screen shows instead of black |
   | **BRB** / **Ending** | animated break and thank-you screens; Ending lists the day's supporters |

   It also sets 1080p, the NVIDIA encoder (NVENC) if you have one, otherwise x264, and the bitrate.
3. In OBS, set your stream key once: **Settings → Stream → Service: YouTube → Connect account** (or paste the key from YouTube Studio → *Go live → Stream*).
4. Use **Starting Soon / Live Game / BRB / Ending** and **Start / Stop streaming** in LagLock or in OBS. With **While streaming: game starts → Live Game, game closes → BRB** on, LagLock switches scenes for you.

#### Vertical stream for YouTube Shorts (optional)
Stream a vertical 1080 × 1920 copy at the same time, so your live also shows up in the **Shorts feed**:

1. Sign in to YouTube (step 3 below) so LagLock can make the vertical stream key, then close OBS.
2. Click **Set up vertical…**. LagLock downloads the free [Aitum Vertical](https://github.com/Aitum/obs-vertical-canvas) plugin for OBS from its official GitHub page (it checks the download against GitHub's checksum), installs it and gives it a YouTube stream key of its own.
3. Open OBS and click **Build stream scenes**. Next to the normal scenes you get **V Starting Soon, V Live Game, V BRB and V Ending**: the middle of your game (1080 × 1080) with your channel, goal and ticker above it and chat and alerts below.
4. **Start streaming** creates your main YouTube live when you are signed in and OBS uses one of your channel's YouTube keys (public, title from *Edit texts → live_title*). If you already scheduled a live for that key in YouTube Studio, LagLock uses that one instead.
5. Keep **Also stream vertical** ticked. **Start streaming** now also creates the vertical live on YouTube (public, title from *Edit texts → vertical_title*) and starts it; the scene buttons and automatic scene switching move both streams; **Stop streaming** stops both.

Two streams need more upload speed (about 2 × your bitrate) and more GPU encoder work. Without an NVIDIA/AMD encoder, keep the vertical stream off.

Using Streamlabs, XSplit or another tool? Click **Copy overlay links** and add each link as a **Browser Source** (1920 × 1080).

#### 3. YouTube alerts and chat bot (free)
The bot reads your live broadcast through the official YouTube Data API with **your own** Google sign-in, so there is no account to create and nothing to pay. Setup takes about 5 minutes, once:

1. Open the [Google Cloud console](https://console.cloud.google.com/) and create a project (any name, for example *My stream*).
2. **APIs & Services → Library**: search **YouTube Data API v3** and click **Enable**.
3. **APIs & Services → OAuth consent screen**: choose **External**, fill in an app name and your email, and under **Test users** add the Google account that owns your channel.
4. **APIs & Services → Credentials → Create credentials → OAuth client ID**, application type **Desktop app**. Click **Download JSON**.
5. In LagLock: **Google client file…** → pick that JSON file, then **Sign in to YouTube** and choose your channel's account in the browser.
6. Click **▶ Start alerts**. LagLock waits until you go live, then shows events on stream:
   - 🔔 **new subscribers** (only people whose subscriptions are public; YouTube hides the rest)
   - 💸 **Super Chats and Super Stickers**: name, amount and message, coloured by amount, with sound and confetti
   - 👑 **new and gifted members**, 👍 **like goals** (every 10 likes), 💬 live chat on screen
   - with **Thank … in live chat** on, the bot thanks each new subscriber, Super Chat and member in chat, and posts a like/subscribe reminder every 15 minutes (change or set 0 to switch off)

Customise it: **Overlay colours** (fire, purple, ice, green), **Tagline** (for example the game you play), **Highlight clips folder** (any folder of `.mp4` clips for the Starting Soon and BRB screens) and **Edit texts and messages…** for every on-screen text and chat message in your language. Use the **Test** buttons to see each alert before you go live, and **Open control panel** for a small page with scene buttons and stream health that you can also dock in OBS (*Docks → Custom Browser Docks*).

Good to know:
- **API quota**: Google gives every project 10,000 units a day for free. The bot uses about 1,500 an hour (each chat message it posts costs 50), so a 4–5 hour stream fits. It slows down near the limit, and the quota resets at midnight Pacific time. Uploading videos with the same project uses the same quota.
- Alerts appear 10–30 seconds after they happen: that is how often the bot checks.
- While your Google app is in *Testing*, Google ends the sign-in after **7 days**; just click **Sign in to YouTube** again. Publishing the app (*OAuth consent screen → Publish app*) avoids that; Google shows an "unverified app" notice you can click through, since it is your own app.
- Your sign-in is saved in `%APPDATA%\LagLock\stream`, readable only by you, administrators and SYSTEM, and is only ever sent to Google.

### Game tunnel
Sends your game's traffic through your own WireGuard server. If your internet provider takes a long or unsteady route to the game's servers (mobile data, CGNAT, far-away peering), a server in the **same city or cloud region as the game's servers** can lower ping and jitter. Example: Valorant Mumbai over Indian mobile data went from about 77 ms to 58 ms through an AWS Mumbai server reached over IPv6.

You need your own server, which is often free: a free-tier or always-free cloud VM, or any VPS with WireGuard. LagLock does not provide one.

1. Open the **Game tunnel** tab and click **Add your server…**.
2. **Already have a WireGuard server?** Fill in its IP (IPv4 or IPv6) and port, the server's public key and your tunnel address. LagLock makes your key pair; put **Your public key** on the server. Or click **Import .conf…** to use a config file from your server or provider.
3. **No server yet?** Fill in a name, click **Server setup script…**, run that script on a fresh Ubuntu VM (`sudo bash laglock-server.sh`) and open UDP port 51820 in your cloud firewall. Paste the server public key and IP it prints back into LagLock.
4. Click **Save**, pick the tunnel and click **🔗 Connect**. **Test ping** (and **Live monitor**) checks ping and jitter through the tunnel. **⛓ Disconnect** goes back to your normal internet.
5. **Split tunnelling (Game only, optional):** In **Add your server…** / **Edit…**, use **Use AWS ranges** (for example `ap-south-1` for Valorant Mumbai) or **Learn from running game** to route only your game's server subnets through the tunnel while keeping Discord, OBS and downloads on your normal connection. LagLock automatically excludes your tunnel server's own IP so the tunnel never routes into itself.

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

`run.bat` installs the requirements the first time (`psutil`, `pydivert`, `obsws-python`) and starts LagLock. To build your own `LagLock.exe`, run `.\build.bat`.

## How it works

- **Blocking and gaming modes** use the built-in **Windows Firewall**. LagLock adds rules in two groups, `LagLock Block` and `LagLock Gaming`, which you can see in *Windows Defender Firewall with Advanced Security*. A gaming mode sets the default for outgoing traffic to *block* and adds *allow* rules for the game's programs, its launcher, anti-cheat services (Vanguard, EasyAntiCheat, BattlEye, EA AC, ACE, FACEIT), DNS and DHCP. Back to normal puts the old default back and removes those rules.
- **Speed limits** use the open-source [WinDivert](https://github.com/basil00/WinDivert) driver through [pydivert](https://github.com/ffalcinelli/pydivert). LagLock reads which network ports belong to which program and diverts **only the traffic of limited apps**. Each limited app gets a token bucket per direction. Packets above the limit wait briefly, or are dropped if the backlog grows, which makes the sender slow down.

- **Stream mode** adds the folders of OBS, Streamlabs, XSplit and Twitch Studio and LagLock's own exe to a gaming mode's allow rules. OBS is controlled through its built-in [obs-websocket](https://github.com/obsproject/obs-websocket) server (via [obsws-python](https://github.com/aatikturk/obsws-python)). The overlays are local web pages served by LagLock on `http://localhost:7790`; OBS shows them as Browser Sources and they get live events over Server-Sent Events. The alert bot signs in with OAuth 2.0 (loopback + PKCE) and polls the YouTube Data API: `liveBroadcasts` to find your live, `liveChatMessages` for chat, Super Chats and memberships, `subscriptions?myRecentSubscribers` for new subscribers and `videos` for likes and viewers.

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

**My stream drops when a gaming mode turns on.** Check that **Stream → Keep OBS … online** is ticked. If you stream with another app, add it under *Settings → Always allowed*.

**Alerts don't show up.** Check that the overlay works with the **Test** buttons first. Then: is LagLock's Stream tab showing *Watching … live*? Alerts only start once YouTube reports your broadcast as live, and new subscribers only show if their subscriptions are public.

**Will the game tunnel lower my ping?** Only if your provider's route to the game is the problem. A tunnel can't make the first hop (your Wi-Fi or mobile network) faster, and a server far from the game's servers makes ping worse. Pick a server in the same city or cloud region as the game's servers. Compare the in-game ping with the tunnel on and off.

**Is the game tunnel allowed by anti-cheat?** It is an ordinary VPN at the network level and never touches the game. Riot, Valve and others allow VPN use in general, but follow your game's rules.

**Does it work on Windows 11 Home?** Yes.

**Where are my settings?** `%APPDATA%\LagLock\config.json`.

## Community & Contributing

Questions, game compatibility requests, setups, and feature ideas are welcome in [GitHub Discussions](https://github.com/rasmis1235/LagLock/discussions).

Bug reports, game fixes, and pull requests are welcome too — see [CONTRIBUTING.md](CONTRIBUTING.md).

If LagLock helped you, **give it a ⭐**. It helps other gamers find it.

## License and credit

LagLock is © 2026 **Rasmi Ranjan Sahoo** and licensed under the [Apache License 2.0](LICENSE).

You may use, change and share it for free, **as long as you give credit**. Keep the [NOTICE](NOTICE) file and the copyright notices, and credit the author in your README, docs or About screen:

> Based on [LagLock](https://github.com/rasmis1235/LagLock) by Rasmi Ranjan Sahoo

### Third-party software

- [pydivert](https://github.com/ffalcinelli/pydivert) and [WinDivert](https://github.com/basil00/WinDivert): LGPL-3.0 or GPL-2.0
- [psutil](https://github.com/giampaolo/psutil): BSD-3-Clause
- [WireGuard for Windows](https://www.wireguard.com/) (not bundled; installed separately when you use the game tunnel): MIT. WireGuard is a registered trademark of Jason A. Donenfeld.
