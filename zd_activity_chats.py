#!/usr/bin/env python3
"""Scan Cursor + Claude Code chat sessions for a Sat→Fri activity window.

Disk-only (no API). Used by zd_activity.py to list which AI sessions overlapped
the timesheet week, with ticket/Jira mentions and a rough wall-clock span.

By default scans **all** local projects:
  ~/.cursor/projects/*/agent-transcripts/*/*.jsonl
  ~/.claude/projects/*/*.jsonl
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator
from zoneinfo import ZoneInfo

LONDON = ZoneInfo("Europe/London")

CURSOR_PROJECTS_ROOT = Path.home() / ".cursor" / "projects"
CLAUDE_PROJECTS_ROOT = Path.home() / ".claude" / "projects"

TIMESTAMP_RE = re.compile(
    r"<timestamp>([^<]+)</timestamp>",
    re.IGNORECASE,
)
TAG_RE = re.compile(r"<[^>]+>")
TICKET_ID_RE = re.compile(
    r"(?:"
    r"zendesk\.com/agent/tickets/(\d{4,7})|"
    r"\bZD\s*#?\s*(\d{4,7})\b|"
    r"\bticket\s*#?\s*(\d{4,7})\b|"
    r"(?<!\d)#(\d{4,7})\b"
    r")",
    re.IGNORECASE,
)
JIRA_KEY_RE = re.compile(r"\b([A-Z][A-Z0-9]+-\d+)\b")
# Noise keys that look like Jira but aren't (timezone, ZD-as-Jira, tiny IDs).
JIRA_KEY_NOISE = re.compile(r"^(UTC|ZD|US)-\d+$")
USER_QUERY_RE = re.compile(
    r"<user_query>\s*(.*?)\s*</user_query>",
    re.IGNORECASE | re.DOTALL,
)

# Chat hours (informational; not added to ticket hours). Same spirit as ticket
# sessions: cluster message timestamps by gap, per London day, so a session
# resumed across several days isn't collapsed into one span.
CHAT_GAP = timedelta(minutes=45)
CHAT_FLOOR = timedelta(minutes=15)
CHAT_CAP = timedelta(hours=2)

# Rough client hint from project folder / path keywords.
PROJECT_CLIENT_HINTS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"duke", re.I), "Duke"),
    (re.compile(r"flex", re.I), "Flex PMO"),
    (re.compile(r"smith", re.I), "SmithRx"),
    (re.compile(r"sourcing|bhso|baker", re.I), "Baker Hughes"),
    (re.compile(r"shell|shel", re.I), "Shell"),
    (re.compile(r"coned|con.?edison", re.I), "Con Edison"),
    (re.compile(r"dow", re.I), "Dow"),
    (re.compile(r"nypa", re.I), "NYPA"),
    (re.compile(r"koch", re.I), "Koch GP"),
    (re.compile(r"support-ai|ZDTickets|KB-", re.I), "Internal / tooling"),
    (re.compile(r"reliability|cepdmrel", re.I), "Reliability (multi-client)"),
]


def parse_dt(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None


def parse_cursor_timestamp(raw: str) -> datetime | None:
    """Parse tags like 'Monday, Jul 13, 2026, 4:42 PM (UTC+1)'."""
    raw = raw.strip()
    # Cursor writes "(UTC)" with no offset when the machine is on UTC (e.g. Nov in London).
    m = re.search(r"\(UTC(?:([+-])(\d{1,2})(?::?(\d{2}))?)?\)$", raw)
    if not m:
        return None
    sign = m.group(1) or "+"
    hours = int(m.group(2) or 0)
    minutes = int(m.group(3) or "0")
    base = raw[: m.start()].strip()
    offset = timedelta(hours=hours, minutes=minutes)
    if sign == "-":
        offset = -offset
    tz = timezone(offset)
    for fmt in (
        "%A, %b %d, %Y, %I:%M %p",
        "%A, %B %d, %Y, %I:%M %p",
        "%b %d, %Y, %I:%M %p",
        "%B %d, %Y, %I:%M %p",
    ):
        try:
            return datetime.strptime(base, fmt).replace(tzinfo=tz)
        except ValueError:
            continue
    return None


def extract_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(block.get("text") or "")
            elif isinstance(block, str):
                parts.append(block)
        return "\n".join(parts)
    if isinstance(content, dict):
        return content.get("text") or ""
    return ""


def clean_topic(text: str) -> str:
    m = USER_QUERY_RE.search(text)
    if m:
        text = m.group(1)
    text = TIMESTAMP_RE.sub("", text)
    text = TAG_RE.sub(" ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:160] if text else ""


def is_noise_topic(cleaned: str) -> bool:
    if not cleaned:
        return True
    low = cleaned.lower()
    if low in ("(no user message)", "/clear", "clear", "/compact"):
        return True
    if low.startswith("/clear") or low.startswith("clear clear"):
        return True
    # Skill slash-commands alone aren't useful task descriptions
    if low.startswith("/") and " " not in low and len(low) < 40:
        return True
    if "manually attached" in low or "skill name:" in low:
        return True
    if len(cleaned) < 8:
        return True
    return False


def collect_topics(user_texts: list[str], *, limit: int = 5) -> list[str]:
    """Deduped meaningful topics from in-window user messages only."""
    out: list[str] = []
    seen: set[str] = set()
    # Prefer explicit user_query blocks first
    prioritized = [t for t in user_texts if USER_QUERY_RE.search(t)] + [
        t for t in user_texts if not USER_QUERY_RE.search(t)
    ]
    for text in prioritized:
        cleaned = clean_topic(text)
        if is_noise_topic(cleaned):
            continue
        key = cleaned.lower()[:80]
        if key in seen:
            continue
        seen.add(key)
        out.append(cleaned)
        if len(out) >= limit:
            break
    return out


def first_meaningful_topic(user_texts: list[str]) -> str:
    topics = collect_topics(user_texts, limit=1)
    return topics[0] if topics else "(no user message)"


def ticket_ids_in_text(text: str) -> set[str]:
    ids: set[str] = set()
    for m in TICKET_ID_RE.finditer(text):
        for g in m.groups():
            if g:
                ids.add(g)
    return ids


def jira_keys_in_text(text: str) -> set[str]:
    keys: set[str] = set()
    for k in JIRA_KEY_RE.findall(text):
        if JIRA_KEY_NOISE.match(k):
            continue
        # Require a real-looking project key (letters + optional digits), ≥2 chars before dash
        proj = k.split("-", 1)[0]
        if len(proj) < 2 or proj == "ZD":
            continue
        keys.add(k)
    return keys


def client_hint_for_project(project: str) -> str:
    for pat, client in PROJECT_CLIENT_HINTS:
        if pat.search(project):
            return client
    return "Other / unknown"


def in_window(ts: datetime | None, start: datetime, end: datetime) -> bool:
    if ts is None:
        return False
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return start <= ts <= end


def _chat_block(start: datetime, end: datetime) -> timedelta:
    dur = end - start
    if dur < CHAT_FLOOR:
        dur = CHAT_FLOOR
    if dur > CHAT_CAP:
        dur = CHAT_CAP
    return dur


def chat_hours_from_times(times: list[datetime]) -> float:
    """Cluster message times by gap (<= CHAT_GAP stays in one block), floor/cap each block."""
    if not times:
        return 0.0
    ts = sorted(times)
    total = timedelta()
    block_start = prev = ts[0]
    for t in ts[1:]:
        if t - prev > CHAT_GAP:
            total += _chat_block(block_start, prev)
            block_start = t
        prev = t
    total += _chat_block(block_start, prev)
    return round(total.total_seconds() / 3600.0, 2)


def split_by_day(hit: dict[str, Any]) -> list[dict[str, Any]]:
    """Split one scanned session into one record per London day it was active."""
    times: list[datetime] = hit.pop("_times", [])
    by_day: dict[date, list[datetime]] = {}
    for t in times:
        by_day.setdefault(t.astimezone(LONDON).date(), []).append(t)
    out: list[dict[str, Any]] = []
    for day in sorted(by_day):
        ts = sorted(by_day[day])
        rec = dict(hit)
        rec["day"] = day.isoformat()
        rec["start"] = ts[0].astimezone(timezone.utc).isoformat()
        rec["end"] = ts[-1].astimezone(timezone.utc).isoformat()
        rec["est_hours"] = chat_hours_from_times(ts)
        out.append(rec)
    return out


def humanize_project_slug(slug: str) -> str:
    """Turn Cursor/Claude folder names into a short project label."""
    s = slug
    for prefix in (
        "Users-lironstroh-github-",
        "Users-lironstroh-Documents-",
        "Users-lironstroh-Downloads-",
        "-Users-lironstroh-github-",
        "-Users-lironstroh-Documents-",
        "-Users-lironstroh-Downloads-",
        "Users-lironstroh-",
        "-Users-lironstroh-",
    ):
        if s.startswith(prefix):
            s = s[len(prefix) :]
            break
    if s.isdigit() and len(s) >= 10:
        return f"cursor-ws-{s[-6:]}"
    # Collapse long SO/reliability download package names
    if "sourcingOptimization" in s:
        return "sourcingOptimization (SO base)"
    if s.startswith("reliability--") or "reliability--" in s:
        return "reliability (base package)"
    if len(s) > 48:
        s = s[:45] + "…"
    return s or slug


def mtime_could_overlap(path: Path, start: datetime, end: datetime) -> bool:
    """Skip files last touched before the week started (no possible in-window msgs)."""
    try:
        mtime = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
    except OSError:
        return False
    return mtime >= (start - timedelta(hours=12))


def iter_cursor_jsonls(cursor_root: Path | None = None) -> Iterator[tuple[str, Path]]:
    root = cursor_root or CURSOR_PROJECTS_ROOT
    if not root.exists():
        return
    for proj in sorted(root.iterdir()):
        if not proj.is_dir():
            continue
        transcripts = proj / "agent-transcripts"
        if not transcripts.is_dir():
            continue
        label = humanize_project_slug(proj.name)
        for jsonl in transcripts.glob("*/*.jsonl"):
            yield label, jsonl
        for jsonl in transcripts.glob("*.jsonl"):
            yield label, jsonl


def iter_claude_jsonls(claude_root: Path | None = None) -> Iterator[tuple[str, Path]]:
    root = claude_root or CLAUDE_PROJECTS_ROOT
    if not root.exists():
        return
    for proj in sorted(root.iterdir()):
        if not proj.is_dir():
            continue
        if proj.name in ("memory",):
            continue
        label = humanize_project_slug(proj.name)
        for jsonl in proj.glob("*.jsonl"):
            yield label, jsonl


def _scan_cursor_session(
    jsonl_path: Path,
    start: datetime,
    end: datetime,
    *,
    project: str,
) -> dict[str, Any] | None:
    times: list[datetime] = []
    user_texts_in_win: list[str] = []
    tids: set[str] = set()
    jiras: set[str] = set()
    try:
        lines = jsonl_path.read_text(errors="replace").splitlines()
    except OSError:
        return None

    for line in lines:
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
        if not text:
            continue
        msg_times: list[datetime] = []
        for m in TIMESTAMP_RE.finditer(text):
            ts = parse_cursor_timestamp(m.group(1))
            if ts:
                msg_times.append(ts)
        # Message counts for window if any embedded ts is in window, or no ts yet
        in_this_msg = [t for t in msg_times if in_window(t, start, end)]
        if in_this_msg:
            times.extend(in_this_msg)
            user_texts_in_win.append(text)
            tids |= ticket_ids_in_text(text)
            jiras |= jira_keys_in_text(text)
        elif not msg_times:
            # Defer: may use mtime fallback later; still keep text tentatively
            pass
        # also keep all timestamps for span even outside? No — only in-window

    # Fall back to file mtime only when the transcript has no timestamps at all.
    # If it has timestamps but none fall in the window, the session is out of window.
    any_stamp = any("<timestamp>" in ln for ln in lines)
    if not times and not any_stamp:
        mtime = datetime.fromtimestamp(jsonl_path.stat().st_mtime, tz=timezone.utc)
        if not in_window(mtime, start, end):
            return None
        times = [mtime]
        # Re-scan: include all user texts when we only have mtime signal
        for line in lines:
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
            if text:
                user_texts_in_win.append(text)
                tids |= ticket_ids_in_text(text)
                jiras |= jira_keys_in_text(text)

    in_win = [t for t in times if in_window(t, start, end)]
    if not in_win:
        return None

    sess_start = min(in_win)
    sess_end = max(in_win)
    topics = collect_topics(user_texts_in_win)
    topic = topics[0] if topics else "(no user message)"
    sid = jsonl_path.parent.name
    if sid == "agent-transcripts":
        sid = jsonl_path.stem
    return {
        "source": "cursor",
        "project": project,
        "client_hint": client_hint_for_project(project),
        "session_id": sid,
        "path": str(jsonl_path),
        "topic": topic,
        "topics": topics,
        "start": sess_start.astimezone(timezone.utc).isoformat(),
        "end": sess_end.astimezone(timezone.utc).isoformat(),
        "day": sess_start.astimezone(LONDON).date().isoformat(),
        "est_hours": 0.0,  # set per day in split_by_day()
        "ticket_ids": sorted(tids, key=int),
        "jira_keys": sorted(jiras),
        "user_messages_in_window": len(in_win),
        "_times": in_win,
    }


def _scan_claude_session(
    jsonl_path: Path,
    start: datetime,
    end: datetime,
    *,
    project: str,
) -> dict[str, Any] | None:
    times: list[datetime] = []
    user_texts_in_win: list[str] = []
    tids: set[str] = set()
    jiras: set[str] = set()
    try:
        lines = jsonl_path.read_text(errors="replace").splitlines()
    except OSError:
        return None

    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if obj.get("type") != "user" or obj.get("isMeta"):
            continue
        ts = parse_dt(obj.get("timestamp"))
        msg = obj.get("message")
        if isinstance(msg, dict):
            text = extract_text(msg.get("content"))
        elif isinstance(msg, str):
            text = msg
        else:
            text = extract_text(obj.get("content"))
        if not in_window(ts, start, end):
            continue
        assert ts is not None
        times.append(ts)
        if text and text.strip():
            user_texts_in_win.append(text)
            tids |= ticket_ids_in_text(text)
            jiras |= jira_keys_in_text(text)

    # Claude transcripts modified in-window can hold only older messages (e.g. bulk
    # file touch). Only use mtime when the file has no per-message timestamps at all.
    any_ts = any('"timestamp"' in ln for ln in lines)
    if not times and not any_ts:
        mtime = datetime.fromtimestamp(jsonl_path.stat().st_mtime, tz=timezone.utc)
        if not in_window(mtime, start, end):
            return None
        times = [mtime]

    in_win = [t for t in times if in_window(t, start, end)]
    if not in_win:
        return None

    sess_start = min(in_win)
    sess_end = max(in_win)
    topics = collect_topics(user_texts_in_win)
    topic = topics[0] if topics else "(no user message)"
    return {
        "source": "claude",
        "project": project,
        "client_hint": client_hint_for_project(project),
        "session_id": jsonl_path.stem,
        "path": str(jsonl_path),
        "topic": topic,
        "topics": topics,
        "start": sess_start.astimezone(timezone.utc).isoformat(),
        "end": sess_end.astimezone(timezone.utc).isoformat(),
        "day": sess_start.astimezone(LONDON).date().isoformat(),
        "est_hours": 0.0,  # set per day in split_by_day()
        "ticket_ids": sorted(tids, key=lambda x: int(x) if x.isdigit() else 0),
        "jira_keys": sorted(jiras),
        "user_messages_in_window": len(user_texts_in_win),
        "_times": in_win,
    }


def scan_chat_sessions(
    start: datetime,
    end: datetime,
    *,
    all_projects: bool = True,
    cursor_dir: Path | None = None,
    claude_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Return chat sessions that overlap [start, end].

    Default: all Cursor + Claude projects under ~/.cursor/projects and
    ~/.claude/projects.
    """
    sessions: list[dict[str, Any]] = []
    scanned = 0
    skipped_mtime = 0

    if all_projects and cursor_dir is None and claude_dir is None:
        cursor_pairs = list(iter_cursor_jsonls())
        claude_pairs = list(iter_claude_jsonls())
    else:
        cursor_pairs = []
        cdir = cursor_dir or (
            CURSOR_PROJECTS_ROOT
            / "Users-lironstroh-github-ZDTickets"
            / "agent-transcripts"
        )
        if cdir.exists():
            label = humanize_project_slug(
                cdir.parent.name if cdir.name == "agent-transcripts" else cdir.name
            )
            cursor_pairs.extend((label, p) for p in cdir.glob("*/*.jsonl"))
            cursor_pairs.extend((label, p) for p in cdir.glob("*.jsonl"))
        claude_pairs = []
        cldir = claude_dir or (
            CLAUDE_PROJECTS_ROOT / "-Users-lironstroh-github-ZDTickets"
        )
        if cldir.exists():
            label = humanize_project_slug(cldir.name)
            claude_pairs.extend((label, p) for p in cldir.glob("*.jsonl"))

    for project, jsonl in cursor_pairs:
        scanned += 1
        if not mtime_could_overlap(jsonl, start, end):
            skipped_mtime += 1
            continue
        hit = _scan_cursor_session(jsonl, start, end, project=project)
        if hit:
            sessions.extend(split_by_day(hit))

    for project, jsonl in claude_pairs:
        scanned += 1
        if not mtime_could_overlap(jsonl, start, end):
            skipped_mtime += 1
            continue
        hit = _scan_claude_session(jsonl, start, end, project=project)
        if hit:
            sessions.extend(split_by_day(hit))

    sessions.sort(key=lambda s: s["start"])

    # Deduplicate Cursor sessions shared across worktrees / linked project folders
    # (same session_id appearing under multiple project paths). Keyed per day,
    # since one session can now yield one record per active day.
    deduped: list[dict[str, Any]] = []
    seen_ids: dict[tuple[str, str, str], int] = {}
    for s in sessions:
        key = (s["source"], s["session_id"], s["day"])
        if key in seen_ids:
            prev = deduped[seen_ids[key]]
            alts = list(prev.get("alt_projects") or [])
            if s["project"] not in alts and s["project"] != prev["project"]:
                alts.append(s["project"])
            prev["alt_projects"] = alts
            # Prefer longer topic list
            if len(s.get("topics") or []) > len(prev.get("topics") or []):
                prev["topics"] = s["topics"]
                prev["topic"] = s["topic"]
            continue
        seen_ids[key] = len(deduped)
        deduped.append(s)

    print(
        f"  chat scan: {len(deduped)} session(s) in window "
        f"(raw {len(sessions)}, files seen {scanned}, mtime-skipped {skipped_mtime})"
    )
    return deduped


def format_chat_section(chats: list[dict[str, Any]], sat: date, fri: date) -> list[str]:
    lines: list[str] = []
    lines.append("## Cursor / Claude sessions")
    lines.append("")
    lines.append(
        "_All local Cursor + Claude Code projects during the week "
        "(wall-clock span; **not** added to ticket hour totals). "
        "Includes tooling repos (e.g. `support-ai`, `ZDTickets`) and customer app work._"
    )
    lines.append("")
    if not chats:
        lines.append("_No Cursor or Claude Code sessions found in this window._")
        lines.append("")
        return lines

    # --- By project / task (timesheet-friendly) ---
    lines.append("### By project / task")
    lines.append("")
    by_proj: dict[str, list[dict[str, Any]]] = {}
    for c in chats:
        by_proj.setdefault(c.get("project") or "?", []).append(c)

    lines.append("| Project | Client hint | Source | Est. h | Tasks (in-window) | Tickets |")
    lines.append("| ------- | ----------- | ------ | -----: | ----------------- | ------- |")
    for proj in sorted(by_proj, key=lambda p: -sum(x["est_hours"] for x in by_proj[p])):
        items = by_proj[proj]
        hours = sum(x["est_hours"] for x in items)
        sources = sorted({x["source"] for x in items})
        client = items[0].get("client_hint") or client_hint_for_project(proj)
        # Collect unique topics across sessions
        topics: list[str] = []
        seen_t: set[str] = set()
        tids: set[str] = set()
        jiras: set[str] = set()
        for x in items:
            for t in x.get("topics") or ([x.get("topic")] if x.get("topic") else []):
                if not t or is_noise_topic(t):
                    continue
                k = t.lower()[:60]
                if k in seen_t:
                    continue
                seen_t.add(k)
                topics.append(t)
            tids.update(x.get("ticket_ids") or [])
            jiras.update(x.get("jira_keys") or [])
        task_s = "; ".join(topics[:3])
        if len(topics) > 3:
            task_s += f"; …(+{len(topics) - 3})"
        task_s = (task_s or "_no clear task text_").replace("|", "·")
        if len(task_s) > 100:
            task_s = task_s[:97] + "…"
        refs: list[str] = []
        if tids:
            refs.append(", ".join(f"#{t}" for t in sorted(tids, key=lambda x: int(x) if x.isdigit() else 0)[:6]))
        if jiras:
            refs.append(", ".join(sorted(jiras)[:5]))
        ref_s = "; ".join(refs) if refs else "—"
        alts = []
        for x in items:
            alts.extend(x.get("alt_projects") or [])
        proj_label = proj
        if alts:
            proj_label += f" (+{len(set(alts))} linked path(s))"
        lines.append(
            f"| `{proj_label}` | {client} | {', '.join(sources)} | {hours:.2f} | {task_s} | {ref_s} |"
        )
    lines.append("")

    by_day: dict[str, list[dict[str, Any]]] = {}
    for c in chats:
        by_day.setdefault(c["day"], []).append(c)

    projects = sorted({c.get("project") or "?" for c in chats})
    lines.append(
        f"- Deduped sessions: **{len(chats)}** across **{len(projects)}** project(s)."
    )
    lines.append("")

    # Hours per day × project (timesheet-friendly)
    lines.append("### Hours per day per project (chat wall-clock)")
    lines.append("")
    lines.append("| Date | Project | Client hint | Hours |")
    lines.append("| ---- | ------- | ----------- | ----: |")
    day_proj: dict[tuple[str, str], float] = {}
    day_proj_client: dict[tuple[str, str], str] = {}
    for c in chats:
        key = (c["day"], c.get("project") or "?")
        day_proj[key] = day_proj.get(key, 0.0) + float(c.get("est_hours") or 0)
        day_proj_client[key] = c.get("client_hint") or client_hint_for_project(key[1])
    for (day_s, proj), hours in sorted(day_proj.items(), key=lambda x: (x[0][0], -x[1])):
        lines.append(
            f"| {day_s} | `{proj}` | {day_proj_client[(day_s, proj)]} | {hours:.2f} |"
        )
    if not day_proj:
        lines.append("| — | — | — | 0.00 |")
    lines.append("")

    lines.append("### Per-day sessions")
    lines.append("")
    d = sat
    while d <= fri:
        day_s = d.isoformat()
        day_chats = by_day.get(day_s, [])
        label = d.strftime("%A")
        if d.weekday() >= 5:
            label += " (weekend)"
        total_h = sum(c["est_hours"] for c in day_chats)
        lines.append(f"#### {label} {day_s} — {total_h:.2f}h chat wall-clock")
        lines.append("")
        if not day_chats:
            lines.append("_No chat sessions._")
            lines.append("")
            d += timedelta(days=1)
            continue
        lines.append("| Source | Project | Client | Session | Est. h | Task |")
        lines.append("| ------ | ------- | ------ | ------- | -----: | ---- |")
        for c in day_chats:
            start_ts = parse_dt(c["start"])
            assert start_ts is not None
            t0 = start_ts.astimezone(LONDON).strftime("%H:%M")
            sid = c["session_id"][:8]
            proj = (c.get("project") or "?").replace("|", "·")
            if len(proj) > 24:
                proj = proj[:21] + "…"
            client = (c.get("client_hint") or "—").replace("|", "·")
            topic = (c.get("topic") or "").replace("|", "·")
            if len(topic) > 55:
                topic = topic[:52] + "…"
            extra = ""
            if c.get("ticket_ids") or c.get("jira_keys"):
                bits = []
                if c.get("ticket_ids"):
                    bits.append("ZD " + ", ".join(f"#{t}" for t in c["ticket_ids"][:5]))
                if c.get("jira_keys"):
                    bits.append(", ".join(c["jira_keys"][:4]))
                extra = " · " + "; ".join(bits)
            lines.append(
                f"| {c['source']} | `{proj}` | {client} | `{sid}…` {t0} | {c['est_hours']:.2f} | {topic}{extra} |"
            )
        lines.append("")
        d += timedelta(days=1)

    lines.append(
        f"_Sources: all under `{CURSOR_PROJECTS_ROOT}` and `{CLAUDE_PROJECTS_ROOT}` "
        f"(duplicate worktree session IDs merged)._"
    )
    lines.append("")
    return lines
