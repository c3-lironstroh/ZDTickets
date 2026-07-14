#!/usr/bin/env python3
"""Save a dated index of the current open queue for weekly diffs.

Called at the end of zd_refresh.sh after zd_digest.py. Writes:

  data/snapshots/YYYY-MM-DD/manifest.json  — compact ticket index + flag counts
  data/snapshots/YYYY-MM-DD/triage.md      — copy of triage.md at snapshot time

Prunes snapshot directories older than --keep-days (default 28).
"""

from __future__ import annotations

import argparse
import json
import shutil
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

from zd_digest import TRIAGE_MD, compute_rows


REPO_ROOT = Path(__file__).resolve().parent
SNAPSHOTS_DIR = REPO_ROOT / "data" / "snapshots"
DEFAULT_KEEP_DAYS = 28


def rows_to_manifest(rows: list[dict], now: datetime) -> dict:
    flag_counts: Counter[str] = Counter()
    tickets: dict[str, dict] = {}
    for r in rows:
        flag_names = [name for name, _ in r["flags"]]
        for name in flag_names:
            flag_counts[name] += 1
        tickets[str(r["tid"])] = {
            "subject": r["subject"],
            "priority": r["priority"],
            "status": r["status"],
            "jira_keys": [j["key"] for j in r["jiras"]],
            "flags": flag_names,
        }
    return {
        "generated_at": now.isoformat(),
        "ticket_count": len(rows),
        "flagged_count": sum(1 for r in rows if r["flags"]),
        "flag_counts": dict(sorted(flag_counts.items())),
        "tickets": tickets,
    }


def prune_old_snapshots(keep_days: int, now: datetime) -> list[str]:
    if not SNAPSHOTS_DIR.exists():
        return []
    cutoff = (now - timedelta(days=keep_days)).date()
    removed: list[str] = []
    for child in sorted(SNAPSHOTS_DIR.iterdir()):
        if not child.is_dir():
            continue
        try:
            snap_date = datetime.strptime(child.name, "%Y-%m-%d").date()
        except ValueError:
            continue
        if snap_date < cutoff:
            shutil.rmtree(child)
            removed.append(child.name)
    return removed


def main() -> int:
    parser = argparse.ArgumentParser(description="Save dated queue snapshot.")
    parser.add_argument(
        "--keep-days",
        type=int,
        default=DEFAULT_KEEP_DAYS,
        help=f"Delete snapshots older than N days (default {DEFAULT_KEEP_DAYS}).",
    )
    args = parser.parse_args()

    now = datetime.now(timezone.utc)
    day_dir = SNAPSHOTS_DIR / now.strftime("%Y-%m-%d")
    day_dir.mkdir(parents=True, exist_ok=True)

    rows = compute_rows(now)
    manifest = rows_to_manifest(rows, now)
    manifest_path = day_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")

    if TRIAGE_MD.exists():
        shutil.copy2(TRIAGE_MD, day_dir / "triage.md")

    removed = prune_old_snapshots(args.keep_days, now)
    rel = manifest_path.relative_to(REPO_ROOT)
    print(f"Wrote {rel} ({manifest['ticket_count']} tickets, "
          f"{manifest['flagged_count']} flagged).")
    if removed:
        print(f"Pruned {len(removed)} old snapshot(s): {', '.join(removed)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
