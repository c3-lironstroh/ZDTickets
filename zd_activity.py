#!/usr/bin/env python3
"""Build a Sat→Fri activity / timesheet report from pulled events.

Reads data/activity/<sat>_to_<fri>/{meta,events}.json and writes
activity-<sat>_to_<fri>.md at the repo root.

Hour heuristic (v1):
  - Cluster each ticket's events into sessions when gaps ≤ 45 minutes
  - Session length = last − first activity, floor 15 min, cap 120 min
  - Soft warn when a calendar day exceeds 9 hours
  - If the week total exceeds 40 hours, scale all estimates proportionally to 40

Usage:
  python zd_activity.py --week last
  python zd_activity.py --start 2026-07-19
  python zd_activity.py --start 2026-07-19 --pull   # pull then report
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from zd_activity_pull import (
    ACTIVITY_DIR,
    LONDON,
    parse_dt,
    pull_week,
    resolve_week,
    week_bounds_london,
    week_id,
)
from zd_activity_chats import format_chat_section, scan_chat_sessions


REPO_ROOT = Path(__file__).resolve().parent

SESSION_GAP = timedelta(minutes=45)
SESSION_FLOOR = timedelta(minutes=15)
SESSION_CAP = timedelta(minutes=120)
DAY_SOFT_CAP_HOURS = 9.0
WEEK_CAP_HOURS = 40.0


@dataclass
class Session:
    key: str
    client: str
    subject: str
    system: str
    start: datetime
    end: datetime
    events: list[dict[str, Any]] = field(default_factory=list)
    raw_hours: float = 0.0
    hours: float = 0.0  # after optional week scaling

    @property
    def day(self) -> date:
        return self.start.astimezone(LONDON).date()


def load_week_dir(sat: date, fri: date) -> Path:
    d = ACTIVITY_DIR / week_id(sat, fri)
    if not (d / "events.json").exists():
        sys.stderr.write(
            f"No pulled data at {d.relative_to(REPO_ROOT)}/. "
            f"Run with --pull or python zd_activity_pull.py first.\n"
        )
        sys.exit(1)
    return d


def cluster_sessions(events: list[dict[str, Any]]) -> list[Session]:
    by_key: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for e in events:
        by_key[e["key"]].append(e)

    sessions: list[Session] = []
    for key, evs in by_key.items():
        evs = sorted(evs, key=lambda e: e["ts"])
        current: list[dict[str, Any]] = []
        for e in evs:
            ts = parse_dt(e["ts"])
            assert ts is not None
            if not current:
                current = [e]
                continue
            prev = parse_dt(current[-1]["ts"])
            assert prev is not None
            if ts - prev <= SESSION_GAP:
                current.append(e)
            else:
                sessions.append(_session_from_events(key, current))
                current = [e]
        if current:
            sessions.append(_session_from_events(key, current))
    return sessions


def _session_from_events(key: str, evs: list[dict[str, Any]]) -> Session:
    start = parse_dt(evs[0]["ts"])
    end = parse_dt(evs[-1]["ts"])
    assert start and end
    duration = end - start
    if duration < SESSION_FLOOR:
        duration = SESSION_FLOOR
    if duration > SESSION_CAP:
        duration = SESSION_CAP
    raw_hours = duration.total_seconds() / 3600.0
    head = evs[0]
    return Session(
        key=key,
        client=head.get("client") or "(unknown)",
        subject=head.get("subject") or "",
        system=head.get("system") or "",
        start=start,
        end=end,
        events=evs,
        raw_hours=raw_hours,
        hours=raw_hours,
    )


def apply_week_cap(sessions: list[Session]) -> tuple[list[Session], float, bool]:
    total = sum(s.raw_hours for s in sessions)
    if total <= WEEK_CAP_HOURS or total == 0:
        return sessions, total, False
    scale = WEEK_CAP_HOURS / total
    for s in sessions:
        s.hours = round(s.raw_hours * scale, 2)
    # Fix rounding drift on the largest session
    drift = WEEK_CAP_HOURS - sum(s.hours for s in sessions)
    if sessions and abs(drift) >= 0.01:
        biggest = max(sessions, key=lambda s: s.hours)
        biggest.hours = round(biggest.hours + drift, 2)
    return sessions, WEEK_CAP_HOURS, True


def fmt_hours(h: float) -> str:
    return f"{h:.2f}"


def event_summary(evs: list[dict[str, Any]]) -> str:
    bits: list[str] = []
    for e in evs:
        detail = e.get("detail") or e.get("event_type") or ""
        local = parse_dt(e["ts"])
        assert local is not None
        t = local.astimezone(LONDON).strftime("%H:%M")
        bits.append(f"{t} {detail}")
    # Cap long lists
    if len(bits) > 6:
        return "; ".join(bits[:5]) + f"; …(+{len(bits) - 5} more)"
    return "; ".join(bits)


def weekday_label(d: date) -> str:
    name = d.strftime("%A")
    if d.weekday() >= 5:
        return f"{name} (weekend)"
    return name


def build_markdown(
    sat: date,
    fri: date,
    meta: dict[str, Any],
    sessions: list[Session],
    week_total: float,
    scaled: bool,
    chats: list[dict[str, Any]] | None = None,
) -> str:
    lines: list[str] = []
    lines.append(
        f"# Activity timesheet — {sat.isoformat()} (Sat) → {fri.isoformat()} (Fri)"
    )
    lines.append("")
    lines.append(
        f"_Europe/London · generated {meta.get('generated_at', '')} · "
        f"events={meta.get('event_count', 0)} "
        f"(ZD {meta.get('zendesk_event_count', 0)} / Jira {meta.get('jira_event_count', 0)})_"
    )
    lines.append("")
    lines.append("## Summary")
    lines.append("")
    lines.append(f"- **Estimated hours:** {fmt_hours(week_total)} / {WEEK_CAP_HOURS:.0f}")
    if scaled:
        raw = sum(s.raw_hours for s in sessions)
        lines.append(
            f"- _Scaled down from {fmt_hours(raw)}h raw estimate to fit the {WEEK_CAP_HOURS:.0f}h week cap._"
        )
    lines.append(
        f"- Heuristic: sessions gap ≤ {int(SESSION_GAP.total_seconds() // 60)}m, "
        f"floor {int(SESSION_FLOOR.total_seconds() // 60)}m, "
        f"cap {int(SESSION_CAP.total_seconds() // 60)}m per session."
    )

    by_day: dict[date, list[Session]] = defaultdict(list)
    for s in sessions:
        by_day[s.day].append(s)

    over_days = [
        d for d in sorted(by_day) if sum(x.hours for x in by_day[d]) > DAY_SOFT_CAP_HOURS
    ]
    if over_days:
        lines.append(
            "- **Days over 9h (soft):** "
            + ", ".join(
                f"{d.isoformat()} ({fmt_hours(sum(x.hours for x in by_day[d]))}h)"
                for d in over_days
            )
        )
    weekend_hours = sum(
        s.hours for s in sessions if s.day.weekday() >= 5
    )
    if weekend_hours > 0:
        lines.append(f"- **Weekend / on-call hours:** {fmt_hours(weekend_hours)}")

    zd_keys = {s.key for s in sessions if s.system == "zendesk"}
    jira_keys = {s.key for s in sessions if s.system == "jira"}
    lines.append(f"- Zendesk tickets touched: **{len(zd_keys)}**")
    lines.append(f"- Jira issues touched: **{len(jira_keys)}**")
    if chats is not None:
        chat_h = sum(c.get("est_hours") or 0 for c in chats)
        lines.append(
            f"- Cursor/Claude chat sessions: **{len(chats)}** "
            f"(~{fmt_hours(chat_h)}h wall-clock, not in ticket total)"
        )
    lines.append("")

    # Per-day sections for every day in the week (even empty weekdays).
    lines.append("## Per-day breakdown")
    lines.append("")
    d = sat
    while d <= fri:
        day_sessions = sorted(by_day.get(d, []), key=lambda s: s.start)
        day_total = sum(s.hours for s in day_sessions)
        flag = ""
        if day_total > DAY_SOFT_CAP_HOURS:
            flag = " ⚠️ over 9h"
        lines.append(f"### {weekday_label(d)} {d.isoformat()} — {fmt_hours(day_total)}h{flag}")
        lines.append("")
        if not day_sessions:
            lines.append("_No recorded activity._")
            lines.append("")
            d += timedelta(days=1)
            continue
        lines.append("| Client | Ticket | Est. h | Activity |")
        lines.append("| ------ | ------ | -----: | -------- |")
        # Collapse multiple sessions same ticket same day into one row (sum hours).
        grouped: dict[str, list[Session]] = defaultdict(list)
        for s in day_sessions:
            grouped[s.key].append(s)
        for key, group in sorted(grouped.items(), key=lambda kv: kv[1][0].start):
            head = group[0]
            hours = sum(g.hours for g in group)
            all_evs = [e for g in group for e in g.events]
            all_evs.sort(key=lambda e: e["ts"])
            subj = (head.subject or "").replace("|", "·")
            if len(subj) > 60:
                subj = subj[:57] + "…"
            ticket_cell = f"`{key}`"
            if subj:
                ticket_cell += f" — {subj}"
            activity = event_summary(all_evs).replace("|", "·")
            lines.append(
                f"| {head.client} | {ticket_cell} | {fmt_hours(hours)} | {activity} |"
            )
        lines.append("")
        d += timedelta(days=1)

    # Per-client per-day summary
    lines.append("## Per-client per-day summary")
    lines.append("")
    lines.append("| Date | Client | Hours |")
    lines.append("| ---- | ------ | ----: |")
    client_day: dict[tuple[date, str], float] = defaultdict(float)
    for s in sessions:
        client_day[(s.day, s.client)] += s.hours
    for (day, client), hours in sorted(client_day.items(), key=lambda x: (x[0][0], x[0][1])):
        lines.append(f"| {day.isoformat()} | {client} | {fmt_hours(hours)} |")
    if not client_day:
        lines.append("| — | — | 0.00 |")
    lines.append("")

    # Client totals for the week
    lines.append("## Per-client week totals")
    lines.append("")
    client_tot: dict[str, float] = defaultdict(float)
    for s in sessions:
        client_tot[s.client] += s.hours
    lines.append("| Client | Hours |")
    lines.append("| ------ | ----: |")
    for client, hours in sorted(client_tot.items(), key=lambda x: (-x[1], x[0])):
        lines.append(f"| {client} | {fmt_hours(hours)} |")
    if not client_tot:
        lines.append("| — | 0.00 |")
    lines.append("")

    # Cursor / Claude chat sessions (informational)
    lines.extend(format_chat_section(chats or [], sat, fri))

    lines.append("## Notes")
    lines.append("")
    lines.append(
        "- Hours are **estimates** from activity timestamps (not a timer). "
        "Adjust before submitting timesheets."
    )
    lines.append(
        "- Zendesk: comments you authored + status changes to solved/closed by you."
    )
    lines.append(
        "- Jira: issues you created, commented on, or whose status/resolution you changed."
    )
    lines.append(
        "- Client = Zendesk organization when known; otherwise Jira project name "
        "(for Jira-only issues)."
    )
    lines.append(
        "- Weekend rows are included so on-call work is visible; leave them at 0 when idle."
    )
    lines.append(
        "- Cursor/Claude sessions are listed for context; their wall-clock hours are "
        "**not** added to the ticket total (same work often already counted via ZD/Jira)."
    )
    lines.append("")
    return "\n".join(lines)


def run_report(sat: date, fri: date) -> Path:
    week_dir = load_week_dir(sat, fri)
    meta = json.loads((week_dir / "meta.json").read_text())
    events = json.loads((week_dir / "events.json").read_text())
    sessions = cluster_sessions(events)
    sessions, week_total, scaled = apply_week_cap(sessions)

    win_start, win_end = week_bounds_london(sat, fri)
    chats = scan_chat_sessions(win_start, win_end)
    (week_dir / "chats.json").write_text(json.dumps(chats, indent=2))
    print(f"Chat sessions in window: {len(chats)}")

    md = build_markdown(sat, fri, meta, sessions, week_total, scaled, chats=chats)
    out = REPO_ROOT / f"activity-{week_id(sat, fri)}.md"
    out.write_text(md)
    print(f"Wrote {out.relative_to(REPO_ROOT)} ({fmt_hours(week_total)}h estimated)")
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--week", choices=["last"], help="Most recently completed Sat→Fri week")
    parser.add_argument("--start", help="Saturday YYYY-MM-DD")
    parser.add_argument("--end", help="Friday YYYY-MM-DD (optional)")
    parser.add_argument(
        "--pull",
        action="store_true",
        help="Run zd_activity_pull for this week before building the report",
    )
    args = parser.parse_args()

    if not args.week and not args.start:
        # Default to last completed week for convenience when invoked by skill with --week last
        sys.stderr.write(
            "Specify --week last or --start YYYY-MM-DD (Saturday).\n"
            "If the week is unclear, ask before running.\n"
        )
        return 2

    sat, fri = resolve_week(args.start, args.end, args.week)
    if args.pull:
        pull_week(sat, fri)
    run_report(sat, fri)
    return 0


if __name__ == "__main__":
    sys.exit(main())
