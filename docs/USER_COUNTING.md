# Measuring LagLock Usage Safely

LagLock controls Windows Firewall rules and WinDivert packet shaping, so **never** add hidden telemetry or silent background tracking. Here are two clean, privacy-first ways to measure how many people actually use LagLock.

---

## 1. Zero-Telemetry Permanent GitHub Archive (Already Active)

Because LagLock checks GitHub Releases on startup and every 6 hours (`auto_update: True`), most active installations automatically download each new release shortly after you publish it. Meanwhile, GitHub deletes traffic views and clones older than 14 days.

This repository includes:
- [`scripts/metrics.py`](../scripts/metrics.py) — pure-Python script that snapshots stars, forks, per-release `.exe` downloads, total downloads, and 14-day unique views/clones.
- [`.github/workflows/metrics.yml`](../.github/workflows/metrics.yml) — runs automatically every day at `01:15 UTC` (and via manual *Run workflow*), storing `history.json`, `history.csv`, and `LATEST.md` in a separate `metrics` branch without cluttering `main`.

### Quick local check anytime

```powershell
python scripts/metrics.py
```

### Optional: save 14-day views & clones in GitHub Actions too

GitHub's default `GITHUB_TOKEN` can read releases and stars, **not** repository traffic views/clones. To archive views and clones automatically:
1. Create a fine-grained GitHub PAT with **Administration: Read** (or classic PAT with `public_repo`) on `rasmis1235/LagLock`.
2. Add it under **Repo Settings → Secrets and variables → Actions** as `METRICS_TOKEN`.

### Reading real active installs from Release Downloads
- Each release asset (`LagLock.exe`) count includes both direct downloads and **WinGet** installs (WinGet downloads from your GitHub Release URL).
- Whenever you publish a release, the download count of that latest release over the first 7–14 days is your best zero-telemetry lower bound of **active updating installations**.

---

## 2. Optional Exact DAU / MAU via Anonymous Opt-In Counter

If you ever want exact **Daily Active Users (DAU)** and **Monthly Active Users (MAU)** (including users who turn off auto-updates):

1. Deploy [`docs/telemetry-worker.js`](telemetry-worker.js) on Cloudflare Workers (Free plan: 100,000 requests/day) with a KV namespace bound as `COUNTS`.
2. Add a strictly **opt-in** toggle in LagLock Settings (unchecked by default, or clearly explained on first run), documented in `README.md`.
3. Only send rotating daily/monthly salted hashes:
   - `day_id = sha256(local_random_salt + YYYY-MM-DD)`
   - `month_id = sha256(local_random_salt + YYYY-MM)`
   - `v` (LagLock version) and `os` (`win10` or `win11`)
4. **Never** collect or store IP addresses, hardware IDs, Windows usernames, MAC addresses, or game/app lists. Because `day_id` rotates every UTC midnight, users cannot even be tracked across days.
