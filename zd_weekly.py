#!/usr/bin/env python3
"""Weekly look-back: closed work, queue changes, and chat discussions.

Writes weekly.md at repo root. Three sections:

  A) Closed / solved tickets updated in the last N days (data/solved/).
  B) Open-queue changes vs a prior snapshot (data/snapshots/) plus tickets
     still open that had Zendesk activity in the window.
  C) Ticket IDs mentioned in Cursor agent transcripts for this project.

Usage:
  python zd_weekly.py              # last 7 days
  python zd_weekly.py --days 14    # last 14 days

For section B, run ./zd_refresh.sh regularly so snapshots accumulate.
For section A, run python zd_pull_solved.py periodically (~weekly).
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parent
DATA_DIR = REPO_ROOT / "data"
SOLVED_DIR = DATA_DIR / "solved"
SNAPSHOTS_DIR = DATA_DIR / "snapshots"
TICKETS_DIR = DATA_DIR / "tickets"
WEEKLY_MD = REPO_ROOT / "weekly.md"

DEFAULT_TRANSCRIPTS = Path.home() / (
    ".cursor/projects/Users-lironstroh-github-ZDTickets/agent-transcripts"
)

TICKET_ID_RE = re.compile(
    r"(?:"
    r"zendesk\.com/agent/tickets/(\d{4,7})|"
    r"\bZD\s*#?\s*(\d{4,7})\b|"
    r"\bticket\s*#?\s*(\d{4,7})\b|"
    r"(?<!\d)#(\d{4,7})\b"
    r")",
    re.IGNORECASE,
)
TAG_RE = re.compile(r"<[^>]+>")
TIMESTAMP_RE = re.compile(
    r"<timestamp>([^<]+)</timestamp>",
    re.IGNORECASE,
)


def parse_dt(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None


def load_manifest(path: Path) -> dict | None:
    if not path.exists():
        return None
    return json.loads(path.read_text())


def find_baseline_snapshot(days: int, now: datetime) -> tuple[Path | None, str]:
    """Return (snapshot_dir, note) for the comparison baseline."""
    if not SNAPSHOTS_DIR.exists():
        return None, "No snapshots on disk yet — run `./zd_refresh.sh` to start collecting."

    target = (now - timedelta(days=days)).date()
    candidates: list[tuple[datetime, Path]] = []
    for child in SNAPSHOTS_DIR.iterdir():
        if not child.is_dir():
            continue
        manifest = child / "manifest.json"
        if not manifest.exists():
            continue
        try:
            snap_date = datetime.strptime(child.name, "%Y-%m-%d").date()
        except ValueError:
            data = load_manifest(manifest)
            gen = parse_dt((data or {}).get("generated_at"))
            if gen is None:
                continue
            snap_date = gen.date()
        else:
            gen = parse_dt((load_manifest(manifest) or {}).get("generated_at"))
        candidates.append(
            (datetime.combine(snap_date, datetime.min.time(), tzinfo=timezone.utc), child)
        )

    if not candidates:
        return None, "No snapshot manifests found — run `./zd_refresh.sh`."

    candidates.sort(key=lambda x: x[0])
    # Prefer snapshot on or before target date; else earliest we have.
    on_or_before = [c for c in candidates if c[0].date() <= target]
    if on_or_before:
        chosen = on_or_before[-1]
        note = f"Compared to snapshot **{chosen[1].name}** (~{days}d lookback)."
    else:
        chosen = candidates[0]
        note = (
            f"No snapshot from {days}d ago — using earliest available "
            f"**{chosen[1].name}**."
        )
    return chosen[1], note


def flag_set(flags: list[str]) -> set[str]:
    return set(flags)


def section_closed(days: int, now: datetime) -> tuple[list[str], str]:
    lines: list[str] = []
    if not SOLVED_DIR.exists() or not any(SOLVED_DIR.glob("*.json")):
        return lines, (
            "_No solved-ticket history on disk. Run `python zd_pull_solved.py` "
            "to populate section A._"
        )

    cutoff = now - timedelta(days=days)
    hits: list[tuple[datetime, dict]] = []
    for fp in SOLVED_DIR.glob("*.json"):
        blob = json.loads(fp.read_text())
        ticket = blob.get("ticket") or {}
        updated = parse_dt(ticket.get("updated_at"))
        if updated is None or updated < cutoff:
            continue
        hits.append((updated, ticket))

    hits.sort(key=lambda x: x[0], reverse=True)
    if not hits:
        return lines, f"_No solved/closed tickets updated in the last {days} days._"

    for updated, ticket in hits:
        tid = ticket.get("id")
        status = ticket.get("status")
        priority = ticket.get("priority")
        subject = ticket.get("subject") or ""
        lines.append(
            f"- **#{tid}** [{priority}/{status}] — {subject} "
            f"_(ZD updated {updated.strftime('%Y-%m-%d')})_"
        )
    return lines, ""


def section_queue_changes(days: int, now: datetime) -> tuple[list[str], str]:
    lines: list[str] = []
    baseline_dir, baseline_note = find_baseline_snapshot(days, now)
    if baseline_dir is None:
        return [], baseline_note

    baseline = load_manifest(baseline_dir / "manifest.json") or {}
    old_tickets: dict[str, dict] = baseline.get("tickets") or {}

    current: dict[str, dict] = {}
    if TICKETS_DIR.exists():
        for fp in TICKETS_DIR.glob("*.json"):
            blob = json.loads(fp.read_text())
            ticket = blob.get("ticket") or {}
            tid = ticket.get("id")
            if tid is None:
                continue
            current[str(tid)] = {
                "subject": ticket.get("subject") or "",
                "priority": ticket.get("priority"),
                "status": ticket.get("status"),
                "updated_at": ticket.get("updated_at"),
            }

    old_ids = set(old_tickets)
    cur_ids = set(current)
    new_ids = sorted(cur_ids - old_ids, key=int)
    gone_ids = sorted(old_ids - cur_ids, key=int)

    changed: list[str] = []
    flag_changes: list[str] = []
    for tid in sorted(old_ids & cur_ids, key=int):
        o, c = old_tickets[tid], current[tid]
        bits: list[str] = []
        if o.get("priority") != c.get("priority"):
            bits.append(f"priority {o.get('priority')}→{c.get('priority')}")
        if o.get("status") != c.get("status"):
            bits.append(f"status {o.get('status')}→{c.get('status')}")
        if bits:
            changed.append(
                f"- **#{tid}** — {c.get('subject', '')[:70]} — {', '.join(bits)}"
            )
        old_flags = flag_set(o.get("flags") or [])
        # Re-derive current flags from manifest if we had saved them in baseline only;
        # for current side, load from latest snapshot today if exists, else skip flags.
        today_manifest = load_manifest(
            SNAPSHOTS_DIR / now.strftime("%Y-%m-%d") / "manifest.json"
        )
        cur_flags: set[str] = set()
        if today_manifest:
            cur_flags = flag_set(
                (today_manifest.get("tickets") or {}).get(tid, {}).get("flags") or []
            )
        added = sorted(cur_flags - old_flags)
        removed = sorted(old_flags - cur_flags)
        if added or removed:
            parts = []
            if added:
                parts.append("+" + ", ".join(added))
            if removed:
                parts.append("-" + ", ".join(removed))
            flag_changes.append(
                f"- **#{tid}** — {c.get('subject', '')[:70]} — {'; '.join(parts)}"
            )

    cutoff = now - timedelta(days=days)
    active: list[str] = []
    for tid, c in sorted(current.items(), key=lambda x: int(x[0])):
        updated = parse_dt(c.get("updated_at"))
        if updated and updated >= cutoff:
            active.append(
                f"- **#{tid}** [{c.get('priority')}/{c.get('status')}] — "
                f"{c.get('subject', '')[:70]} "
                f"_(updated {updated.strftime('%Y-%m-%d')})_"
            )

    if new_ids:
        lines.append("### New in open queue")
        lines.append("")
        for tid in new_ids:
            c = current[tid]
            lines.append(
                f"- **#{tid}** [{c.get('priority')}/{c.get('status')}] — "
                f"{c.get('subject', '')}"
            )
        lines.append("")

    if gone_ids:
        lines.append("### No longer open (likely solved/closed/reassigned)")
        lines.append("")
        for tid in gone_ids:
            o = old_tickets[tid]
            lines.append(
                f"- **#{tid}** [{o.get('priority')}/{o.get('status')}] — "
                f"{o.get('subject', '')}"
            )
        lines.append("")

    if changed:
        lines.append("### Priority / status changes (still open)")
        lines.append("")
        lines.extend(changed)
        lines.append("")

    if flag_changes:
        lines.append("### Triage flag changes")
        lines.append("")
        lines.extend(flag_changes)
        lines.append("")

    if active:
        lines.append(f"### Zendesk activity in last {days} days (still open)")
        lines.append("")
        lines.extend(active)
        lines.append("")

    if not lines:
        lines.append("_No queue changes detected in this window._")
        lines.append("")

    return lines, baseline_note


def extract_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(block.get("text") or "")
        return "\n".join(parts)
    if isinstance(content, dict):
        return content.get("text") or ""
    return ""


def first_user_topic(jsonl_path: Path) -> str:
    for line in jsonl_path.read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if obj.get("role") != "user":
            continue
        text = extract_text((obj.get("message") or {}).get("content"))
        text = TIMESTAMP_RE.sub("", text)
        text = TAG_RE.sub(" ", text)
        text = re.sub(r"\s+", " ", text).strip()
        if text:
            return text[:160]
    return "(no user message)"


def transcript_activity_time(jsonl_path: Path) -> datetime:
    for line in jsonl_path.read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if obj.get("role") != "user":
            continue
        text = extract_text((obj.get("message") or {}).get("content"))
        m = TIMESTAMP_RE.search(text)
        if m:
            # Best-effort parse of human-readable timestamp in tag.
            raw = m.group(1).strip()
            for fmt in ("%A, %b %d, %Y, %I:%M %p (UTC%z)",):
                try:
                    return datetime.strptime(raw, fmt).astimezone(timezone.utc)
                except ValueError:
                    pass
        break
    mtime = datetime.fromtimestamp(jsonl_path.stat().st_mtime, tz=timezone.utc)
    return mtime


def ticket_ids_in_text(text: str) -> set[str]:
    ids: set[str] = set()
    for m in TICKET_ID_RE.finditer(text):
        for g in m.groups():
            if g:
                ids.add(g)
    return ids


def ticket_ids_in_transcript(jsonl_path: Path) -> set[str]:
    """Ticket IDs mentioned by the user (not assistant examples)."""
    ids: set[str] = set()
    for line in jsonl_path.read_text(errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if obj.get("role") != "user":
            continue
        text = extract_text((obj.get("message") or {}).get("content"))
        ids |= ticket_ids_in_text(text)
    return ids


def section_chats(days: int, now: datetime, transcripts_dir: Path) -> tuple[list[str], str]:
    if not transcripts_dir.exists():
        return [], (
            f"_No Cursor transcripts at `{transcripts_dir}`. "
            "Chats in this project will appear there over time._"
        )

    cutoff = now - timedelta(days=days)
    sessions: list[tuple[datetime, Path, set[str], str]] = []
    for jsonl in transcripts_dir.glob("*/*.jsonl"):
        when = transcript_activity_time(jsonl)
        if when < cutoff:
            continue
        tids = ticket_ids_in_transcript(jsonl)
        topic = first_user_topic(jsonl)
        sessions.append((when, jsonl, tids, topic))

    sessions.sort(key=lambda x: x[0], reverse=True)
    if not sessions:
        return [], (
            f"_No Cursor chat sessions in the last {days} days "
            f"(under `{transcripts_dir}`)._"
        )

    lines: list[str] = []
    all_tids: set[str] = set()
    for when, jsonl, tids, topic in sessions:
        chat_id = jsonl.parent.name
        date_s = when.strftime("%Y-%m-%d")
        tid_s = ", ".join(f"#{t}" for t in sorted(tids, key=int)) if tids else "_no ticket IDs_"
        lines.append(f"- **{date_s}** — {topic}")
        lines.append(f"    - Tickets: {tid_s}")
        lines.append(f"    - Chat: `{chat_id}`")
        all_tids |= tids

    note = ""
    if not any(s[2] for s in sessions):
        note = (
            "_Sessions found, but none mention ticket IDs yet — "
            "mention tickets as `#36802` or `ZD 36802` in chat for tracking._"
        )
    return lines, note


def render(days: int, now: datetime, transcripts_dir: Path) -> str:
    out: list[str] = []
    out.append("# Weekly review")
    out.append("")
    out.append(
        f"_Generated {now.strftime('%Y-%m-%d %H:%M UTC')} · "
        f"lookback **{days} days**_"
    )
    out.append("")

    out.append("## A) Closed / solved progress")
    out.append("")
    closed_lines, closed_note = section_closed(days, now)
    if closed_note:
        out.append(closed_note)
    else:
        out.extend(closed_lines)
    out.append("")

    out.append("## B) Open queue changes")
    out.append("")
    queue_lines, queue_note = section_queue_changes(days, now)
    out.append(queue_note)
    out.append("")
    out.extend(queue_lines)

    out.append("## C) Discussed in Cursor chats")
    out.append("")
    chat_lines, chat_note = section_chats(days, now, transcripts_dir)
    if chat_lines:
        out.extend(chat_lines)
        out.append("")
    if chat_note:
        out.append(chat_note)
        out.append("")

    return "\n".join(out)


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate weekly look-back report.")
    parser.add_argument(
        "--days",
        type=int,
        default=7,
        help="Lookback window in days (default: 7).",
    )
    parser.add_argument(
        "--transcripts-dir",
        type=Path,
        default=DEFAULT_TRANSCRIPTS,
        help="Cursor agent-transcripts directory for this project.",
    )
    args = parser.parse_args()

    now = datetime.now(timezone.utc)
    md = render(args.days, now, args.transcripts_dir)
    WEEKLY_MD.write_text(md)
    print(f"Wrote {WEEKLY_MD.relative_to(REPO_ROOT)} ({args.days}-day lookback).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
