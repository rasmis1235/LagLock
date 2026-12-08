# Changelog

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
