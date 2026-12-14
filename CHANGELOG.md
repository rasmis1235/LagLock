# Changelog

## 1.9.2 - 2026-12-14

- **More stores & voice apps**: scans Xbox / PC Game Pass, Battle.net, EA App, Ubisoft Connect and GOG Galaxy; Squad mode now also allows TeamSpeak and Mumble alongside Discord
- **Start with Windows & global hotkeys**: optional silent logon launch directly to the tray (`--tray`, no UAC prompt) plus `Ctrl+Alt+Shift+G` (gaming mode) and `Ctrl+Alt+Shift+B` (Boost)
- **Bandwidth diagnostics & presets**: Apps tab shows active connection counts (`Conns`) and adds a one-click **⚡ Limit updaters & browsers** (512/256 KB/s) toggle; Game tunnel adds jitter readout and a **Live monitor** ping toggle
- **Game-only split tunnelling**: populate `AllowedIPs` from AWS game-region ranges or active game connections while automatically excluding the tunnel server's own IP
- **Stream setup checklist & refreshed visuals**: live 3-step setup checklist in the Stream tab and updated dark UI screenshots in `README.md`

## 1.9.1 - 2026-12-14

- **WinGet compatibility**: detects when LagLock runs from a WinGet package folder so it does not prompt to self-install a second copy or overwrite itself outside WinGet, and adds automatic WinGet manifest updates on release tags

## 1.9.0 - 2026-12-14

- **Dark UI redesign**: modern dark slate & purple theme with Windows dark title bars across the main window and all dialogs
- **Sidebar navigation**: left navigation rail (`Ctrl+1`–`Ctrl+6`) with header status pills for gaming mode and speed limiter
- **Card-based layouts & scrolling**: clean bordered cards across every tab, vertical scroll support on Stream and Settings, a scrollbar for **Always allowed**, and a live **Search** filter in **Gaming mode**
- **Apps summary**: live shown / blocked / limited counts in the **Apps** header

## 1.8.3 - 2026-12-13

- **Start streaming** now also creates your main YouTube live (public, title from *Edit texts → live_title*)
  before OBS starts sending. Before, only the vertical live was created, so without a live scheduled in
  YouTube Studio the main stream went nowhere. A live you scheduled yourself is used instead

## 1.8.2 - 2026-12-13

- **Build stream scenes** uses GPU encoding again on NVIDIA PCs with current Windows 11: the NVIDIA check used
  `wmic`, which Windows removed, so it fell back to x264 (CPU) and made games lag
- Streams now send a keyframe every 2 seconds (Advanced output, NVENC preset p4). YouTube had marked
  streams "bad" for a too-long keyframe interval; the vertical stream uses the same setting
- Lighter on the CPU: overlays render at 30 fps and pause while their scene is hidden

## 1.8.1 - 2026-12-13

- Fix: after an update or the switch to administrator, the restarted LagLock.exe could fail with
  "couldn't read file ..._tcl_data" because it reused the old copy's unpack folder, which is deleted
  when the old copy exits

## 1.8.0 - 2026-12-13

- **Vertical stream for YouTube Shorts**: stream a 1080x1920 copy at the same time as your normal stream
  - **Set up vertical…** installs the free Aitum Vertical plugin for OBS (official GitHub release, checksum checked) and gives it its own YouTube stream key
  - **Build stream scenes** also builds V Starting Soon / V Live Game / V BRB / V Ending with a new vertical overlay (game cropped to the middle, channel and goal above, chat and alerts below)
  - **Start / Stop streaming** and the scene buttons (and automatic scene switching) drive both streams; Start streaming creates the vertical YouTube live by itself
- Scene buttons also work with scene collections made by other setups (for example "2 Live Game")
- The alert bot follows your main (horizontal) live when both are running

## 1.7.0 - 2026-12-13

- **Stream tab** for streaming while you game:
  - **Streaming apps stay online in gaming modes**: OBS (and its browser sources), Streamlabs, XSplit, Twitch Studio and LagLock's alert bot are allowed in Squad and Focus mode (on by default)
  - **OBS setup in one click**: switches on OBS's remote control and builds the *LagLock Stream* scene collection with animated Starting Soon (countdown + highlight clips), Live Game (game capture + overlay, animated fallback when the game is not on screen), BRB and Ending scenes; sets 1080p, NVENC or x264 and the bitrate
  - Scene buttons, Start/Stop streaming and live stream health (dropped frames) in LagLock; **scenes switch by themselves** when the game starts (Live Game) and closes (BRB)
  - **Free YouTube alerts and chat bot** with your own Google sign-in: new subscribers, Super Chats and Super Stickers (name, amount, message), members and like goals pop up on stream with sound and confetti; live chat on screen; thank-you messages and like/subscribe reminders in chat
  - Overlay colours, tagline, clips folder and every text and chat message can be changed; test buttons and a control panel page (dockable in OBS)
- New requirement: `obsws-python`

## 1.6.0 - 2026-12-11

- **Tray icon**: closing the window keeps LagLock running next to the clock. Click the icon to open it; right-click for **Back to normal**, **Automatic game mode** and **Quit**. Switch it off in Settings
- **Automatic game mode**: when a game from your list starts, LagLock turns on that game's last gaming mode (Squad or Focus), **Boost** and the tunnel it used last time. When the game closes, gaming mode, Boost and the tunnel are turned off again. Switch it off in Settings or from the tray
- **Always allowed works after updates**: an entry now allows the whole app (for example Claude, Discord or Overwolf), including the new version folder an update installs (`app-1.2.3`, `0.270.0.12`, Store packages). While a gaming mode is on, programs of an always-allowed app or of the game that start from a new folder are allowed within seconds
- Fixed: apps on the Always allowed list (such as Claude, or Overwolf apps like Valorant trackers) were still blocked when they ran from a different exe or folder than the one saved in the list

## 1.5.0 - 2026-12-08

- **Game tunnel** tab: route your game through your own WireGuard server close to the game's servers for lower, steadier ping
  - **Add your server…**: enter the server's IP (IPv4, IPv6 or host name), port, public key and your tunnel address; LagLock makes your key pair and shows the public key to put on the server
  - **Import .conf…** for configs from your server or a provider
  - **Server setup script…**: a ready bash script that turns a fresh Ubuntu VM into a WireGuard server for this PC and prints the key to paste back
  - **Connect / Disconnect**, live handshake and data counters, **Test ping** through the tunnel
  - Uses the official WireGuard for Windows (offers to install it with winget); keys stay in `%APPDATA%\LagLock\tunnels`, readable only by you, administrators and SYSTEM
- Gaming modes allow WireGuard automatically, so a tunnel keeps working in Squad and Focus mode
- Uninstalling LagLock turns its tunnel off

## 1.4.0 - 2026-12-08

- **Boost mode** (Gaming mode tab): pauses safe background services (SysMain, Search indexer, telemetry, Windows Update, BITS, Delivery Optimization, updaters…), closes background apps (OneDrive, Google Drive, Dropbox, Widgets, Phone Link, Adobe helpers) and switches to the Ultimate/High performance power plan. **Boost off** starts exactly those services again, reopens the sync apps and restores the old power plan
- **Choose what Boost stops…**: switch each service and app on or off, add your own programs to close
- Boost state survives a crash: LagLock offers to turn it off on next start, and `--restore` / uninstall turn it off too

## 1.3.0 - 2026-12-08

- **Install like a normal app**: on first start LagLock offers to install itself to `%LOCALAPPDATA%\Programs\LagLock` with Start menu and desktop shortcuts and an entry in Windows *Installed apps* (uninstalling there also removes every LagLock firewall rule)
- **Automatic updates**: checks the latest GitHub release at start and every 6 hours, downloads `LagLock.exe`, verifies its SHA-256 and swaps it in; restart to use it. Can be turned off in *Settings → Updates*
- *About → Check for updates* now installs the update instead of opening the download page
- **From running…** in *Settings → Always allowed*: pick programs that are open right now, ones using the internet listed first

## 1.2.0 - 2026-12-08

- **Bulk edit** for *Settings → Always allowed in gaming modes*: paste a whole list of program paths at once, one per line (quotes, blank lines and `#` comments are ignored, `%VARIABLES%` are expanded, duplicates removed, missing paths flagged before saving)

## 1.1.0 - 2026-12-08

- Standalone **LagLock.exe** download (no Python needed), built automatically by GitHub Actions
- App icon and Windows file details
- **About** tab with credits, "Check for updates" and "Report a problem"
- Finds Steam games that have no Steam manifest (copied game folders)
- License changed to **Apache 2.0** with a NOTICE file: credit to the author is required
- Unit tests and CI

## 1.0.0 - 2026-12-08

- Block any app from the internet (Windows Firewall rules)
- Per-app download and upload speed limits (WinDivert)
- Squad mode (game + Discord + browsers) and Focus mode (game only)
- Finds Steam, Epic, Riot and folder-installed games
- Crash-safe restore, `--restore` and `--uninstall`
