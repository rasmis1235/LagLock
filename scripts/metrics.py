"""Snapshot public GitHub repository, release, and traffic metrics safely.

Pure stdlib so it runs both in GitHub Actions and locally without extra
dependencies. Stores daily snapshots in JSON + CSV and renders a Markdown
summary suitable for $GITHUB_STEP_SUMMARY or terminal output.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

DEFAULT_REPO = "rasmis1235/LagLock"
API_ROOT = "https://api.github.com"

CSV_FIELDS = [
    "date",
    "stars",
    "forks",
    "total_downloads",
    "latest_tag",
    "latest_downloads",
    "views_14d",
    "unique_views_14d",
    "clones_14d",
    "unique_clones_14d",
]


def _local_gh_token() -> str:
    """Return local `gh auth token` if available, else empty string."""
    try:
        out = subprocess.check_output(
            ["gh", "auth", "token"],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=5,
        )
        return out.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def _resolve_token(preferred: str | None = None) -> tuple[str, str]:
    """Return (public_token, traffic_token)."""
    gh_token = preferred or os.environ.get("GITHUB_TOKEN", "").strip()
    metrics_token = os.environ.get("METRICS_TOKEN", "").strip()
    if not gh_token and not metrics_token:
        local = _local_gh_token()
        return local, local
    return (gh_token or metrics_token), (metrics_token or gh_token)


def fetch_json(path: str, token: str = "") -> dict | list:
    """GET a GitHub REST API JSON endpoint."""
    url = path if path.startswith("http") else f"{API_ROOT}/{path.lstrip('/')}"
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "LagLock-Metrics/1.0",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_all_releases(repo: str, token: str = "") -> list[dict]:
    """Fetch all releases for `repo` across paginated responses."""
    releases: list[dict] = []
    page = 1
    while True:
        batch = fetch_json(f"repos/{repo}/releases?per_page=100&page={page}", token)
        if not isinstance(batch, list) or not batch:
            break
        releases.extend(batch)
        if len(batch) < 100:
            break
        page += 1
    return releases


def summarize_releases(releases: list[dict]) -> tuple[int, str, int, list[dict]]:
    """Return (total_downloads, latest_tag, latest_downloads, per_release_rows)."""
    rows: list[dict] = []
    total_downloads = 0
    for rel in releases:
        if rel.get("draft"):
            continue
        assets = rel.get("assets") or []
        dl = sum(int(a.get("download_count", 0) or 0) for a in assets)
        total_downloads += dl
        rows.append({
            "tag": rel.get("tag_name", ""),
            "published_at": (rel.get("published_at") or "")[:10],
            "prerelease": bool(rel.get("prerelease")),
            "downloads": dl,
        })
    stable = [r for r in rows if not r["prerelease"]]
    latest = stable[0] if stable else (rows[0] if rows else {"tag": "", "downloads": 0})
    return total_downloads, latest["tag"], latest["downloads"], rows


def collect_snapshot(repo: str = DEFAULT_REPO, fetcher=fetch_json, releases_fetcher=fetch_all_releases,
                     public_token: str = "", traffic_token: str = "",
                     today: str | None = None) -> tuple[dict, list[dict]]:
    """Collect today's metrics snapshot and release breakdown."""
    today_str = today or dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    repo_info = fetcher(f"repos/{repo}", public_token)
    releases = releases_fetcher(repo, public_token)
    total_dl, latest_tag, latest_dl, release_rows = summarize_releases(releases)

    views_14d = unique_views_14d = clones_14d = unique_clones_14d = None
    if traffic_token:
        try:
            views = fetcher(f"repos/{repo}/traffic/views", traffic_token)
            views_14d = int(views.get("count", 0))
            unique_views_14d = int(views.get("uniques", 0))
        except urllib.error.HTTPError:
            pass
        try:
            clones = fetcher(f"repos/{repo}/traffic/clones", traffic_token)
            clones_14d = int(clones.get("count", 0))
            unique_clones_14d = int(clones.get("uniques", 0))
        except urllib.error.HTTPError:
            pass

    snapshot = {
        "date": today_str,
        "stars": int(repo_info.get("stargazers_count", 0)),
        "forks": int(repo_info.get("forks_count", 0)),
        "total_downloads": total_dl,
        "latest_tag": latest_tag,
        "latest_downloads": latest_dl,
        "views_14d": views_14d,
        "unique_views_14d": unique_views_14d,
        "clones_14d": clones_14d,
        "unique_clones_14d": unique_clones_14d,
    }
    return snapshot, release_rows


def update_history(history_path: Path, csv_path: Path, snapshot: dict) -> list[dict]:
    """Upsert today's snapshot into JSON history and rewrite CSV history."""
    history: list[dict] = []
    if history_path.exists():
        try:
            loaded = json.loads(history_path.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                history = loaded
        except json.JSONDecodeError:
            history = []

    by_date = {row["date"]: row for row in history if isinstance(row, dict) and "date" in row}
    by_date[snapshot["date"]] = snapshot
    ordered = [by_date[d] for d in sorted(by_date)]

    history_path.parent.mkdir(parents=True, exist_ok=True)
    history_path.write_text(json.dumps(ordered, indent=2) + "\n", encoding="utf-8")

    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_FIELDS)
        writer.writeheader()
        for row in ordered:
            writer.writerow({k: row.get(k, "") for k in CSV_FIELDS})
    return ordered


def format_markdown(repo: str, snapshot: dict, releases: list[dict], history: list[dict]) -> str:
    """Render a concise Markdown report for GitHub Actions Summary or CLI."""
    lines = [
        f"# LagLock Metrics — {snapshot['date']}",
        "",
        f"Repository: `{repo}`",
        "",
        "| Metric | Value |",
        "| --- | ---: |",
        f"| Stars | {snapshot['stars']} |",
        f"| Forks | {snapshot['forks']} |",
        f"| Total Release Downloads | {snapshot['total_downloads']} |",
        f"| Latest Release (`{snapshot['latest_tag'] or 'n/a'}`) Downloads | {snapshot['latest_downloads']} |",
    ]
    if snapshot.get("unique_views_14d") is not None:
        lines.append(f"| 14-day Unique Views (total) | {snapshot['unique_views_14d']} ({snapshot['views_14d']}) |")
    if snapshot.get("unique_clones_14d") is not None:
        lines.append(f"| 14-day Unique Clones (total) | {snapshot['unique_clones_14d']} ({snapshot['clones_14d']}) |")

    if releases:
        lines.extend(["", "## Top / Recent Releases", "", "| Release | Published | Downloads |", "| --- | --- | ---: |"])
        for rel in releases[:10]:
            lines.append(f"| `{rel['tag']}` | {rel['published_at'] or '-'} | {rel['downloads']} |")

    if len(history) > 1:
        prev = history[-2]
        dl_delta = snapshot["total_downloads"] - int(prev.get("total_downloads", 0))
        star_delta = snapshot["stars"] - int(prev.get("stars", 0))
        lines.extend([
            "",
            f"Change since `{prev['date']}`: `{star_delta:+d}` stars, `{dl_delta:+d}` downloads.",
        ])
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Snapshot LagLock GitHub metrics.")
    parser.add_argument("--repo", default=DEFAULT_REPO, help="GitHub owner/repo")
    parser.add_argument("--out", default="", help="Optional output directory for history.json/csv/LATEST.md")
    args = parser.parse_args(argv)

    public_token, traffic_token = _resolve_token()
    snapshot, releases = collect_snapshot(
        repo=args.repo,
        public_token=public_token,
        traffic_token=traffic_token,
    )

    history = [snapshot]
    if args.out:
        out_dir = Path(args.out)
        history = update_history(out_dir / "history.json", out_dir / "history.csv", snapshot)
        md = format_markdown(args.repo, snapshot, releases, history)
        (out_dir / "LATEST.md").write_text(md, encoding="utf-8")
    else:
        md = format_markdown(args.repo, snapshot, releases, history)

    print(md, end="")
    summary_file = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
    if summary_file:
        with open(summary_file, "a", encoding="utf-8") as fh:
            fh.write(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
