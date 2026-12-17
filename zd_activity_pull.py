#!/usr/bin/env python3
"""Pull Zendesk + Jira activity for a Sat→Fri week (Europe/London).

Disk-first: reuses blobs from daily refresh when present
  (`data/tickets/`, `data/solved/`, `data/fetch/`, `data/jira/`), then
  searches ZD/Jira for candidates and fetches only missing ticket/issue
  bodies. Zendesk solve audits and Jira changelogs are always API (not
  stored by the daily pipeline).

Writes (wipes only this week's folder under data/activity/):
  data/activity/<sat>_to_<fri>/meta.json
  data/activity/<sat>_to_<fri>/events.json
  data/activity/<sat>_to_<fri>/zendesk/<id>.json
  data/activity/<sat>_to_<fri>/jira/<KEY>.json

Zendesk signals:
  - Comments authored by me in the window (any assignee)
  - Status → solved/closed by me in the window (owned solves)

Jira signals (all projects):
  - Issues I created in the window
  - Comments I authored in the window
  - Status / resolution changes I made in the window

Usage:
  python zd_activity_pull.py --week last
  python zd_activity_pull.py --start 2026-07-19
  python zd_activity_pull.py --start 2026-07-19 --end 2026-07-25
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator
from zoneinfo import ZoneInfo

import requests
from dotenv import load_dotenv


REPO_ROOT = Path(__file__).resolve().parent
DATA_DIR = REPO_ROOT / "data"
ACTIVITY_DIR = DATA_DIR / "activity"

LONDON = ZoneInfo("Europe/London")
ATLASSIAN_BASE = "https://c3energy.atlassian.net"
JIRA_CUSTOM_FIELD_ID = 21128838
JIRA_KEY_RE = re.compile(r"^[A-Z][A-Z0-9]+-\d+$")
SEARCH_HARD_CAP = 1000

ZD_REQUIRED = ("ZENDESK_SUBDOMAIN", "ZENDESK_EMAIL", "ZENDESK_API_TOKEN")


# ---------------------------------------------------------------------------
# Week helpers
# ---------------------------------------------------------------------------


def parse_ymd(s: str) -> date:
    return datetime.strptime(s, "%Y-%m-%d").date()


def week_bounds_london(sat: date, fri: date) -> tuple[datetime, datetime]:
    start = datetime(sat.year, sat.month, sat.day, 0, 0, 0, tzinfo=LONDON)
    end = datetime(fri.year, fri.month, fri.day, 23, 59, 59, tzinfo=LONDON)
    return start, end


def most_recent_completed_week(now: datetime | None = None) -> tuple[date, date]:
    """Return (Saturday, Friday) for the latest Sat→Fri week that has fully ended."""
    local = (now or datetime.now(tz=timezone.utc)).astimezone(LONDON)
    today = local.date()
    for delta in range(0, 21):
        d = today - timedelta(days=delta)
        if d.weekday() != 4:  # Friday
            continue
        friday_end = datetime(d.year, d.month, d.day, 23, 59, 59, tzinfo=LONDON)
        if local > friday_end:
            fri = d
            sat = fri - timedelta(days=6)
            return sat, fri
    raise RuntimeError("Could not resolve a completed Sat→Fri week")


def resolve_week(
    start: str | None,
    end: str | None,
    week: str | None,
) -> tuple[date, date]:
    if week and week != "last":
        sys.stderr.write("--week only supports 'last' (or omit and pass --start).\n")
        sys.exit(2)
    if week == "last" and (start or end):
        sys.stderr.write("Use either --week last or --start/--end, not both.\n")
        sys.exit(2)
    if week == "last":
        return most_recent_completed_week()
    if not start:
        sys.stderr.write("Provide --start YYYY-MM-DD (Saturday) or --week last.\n")
        sys.exit(2)
    sat = parse_ymd(start)
    if sat.weekday() != 5:
        sys.stderr.write(
            f"--start {sat} is a {sat.strftime('%A')}; expected a Saturday "
            f"(Europe/London week is Sat→Fri).\n"
        )
        sys.exit(2)
    if end:
        fri = parse_ymd(end)
    else:
        fri = sat + timedelta(days=6)
    if fri != sat + timedelta(days=6):
        sys.stderr.write(
            f"--end should be Saturday+6 days ({sat + timedelta(days=6)}), got {fri}.\n"
        )
        sys.exit(2)
    if fri.weekday() != 4:
        sys.stderr.write(f"--end {fri} is not a Friday.\n")
        sys.exit(2)
    return sat, fri


def week_id(sat: date, fri: date) -> str:
    return f"{sat.isoformat()}_to_{fri.isoformat()}"


def parse_dt(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None


def in_window(ts: datetime | None, start: datetime, end: datetime) -> bool:
    if ts is None:
        return False
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return start <= ts <= end


# ---------------------------------------------------------------------------
# Creds / HTTP
# ---------------------------------------------------------------------------


def load_zd_creds() -> tuple[str, str, str]:
    load_dotenv(REPO_ROOT / ".env")
    values = {name: os.environ.get(name) for name in ZD_REQUIRED}
    missing = [n for n, v in values.items() if not v]
    if missing:
        sys.stderr.write(f"Missing env vars: {', '.join(missing)}\n")
        sys.exit(1)
    return values["ZENDESK_SUBDOMAIN"], values["ZENDESK_EMAIL"], values["ZENDESK_API_TOKEN"]


def load_jira_creds() -> tuple[str, str]:
    load_dotenv(REPO_ROOT / ".env")
    token = os.environ.get("ATLASSIAN_API_TOKEN")
    email = os.environ.get("ATLASSIAN_EMAIL") or os.environ.get("ZENDESK_EMAIL")
    if not token or not email:
        sys.stderr.write("Need ATLASSIAN_API_TOKEN and ATLASSIAN_EMAIL (or ZENDESK_EMAIL).\n")
        sys.exit(1)
    return email, token


def zd_session(email: str, token: str) -> requests.Session:
    s = requests.Session()
    s.auth = (f"{email}/token", token)
    s.headers.update({"Accept": "application/json"})
    return s


def jira_session(email: str, token: str) -> requests.Session:
    s = requests.Session()
    s.auth = (email, token)
    s.headers.update({"Accept": "application/json"})
    return s


def get_json(
    session: requests.Session,
    url: str,
    params: dict | None = None,
    *,
    label: str = "API",
) -> dict[str, Any]:
    while True:
        resp = session.get(url, params=params, timeout=60)
        if resp.status_code == 429:
            retry_after = int(resp.headers.get("Retry-After", "10"))
            sys.stderr.write(f"{label} rate limited; sleeping {retry_after}s\n")
            time.sleep(retry_after)
            continue
        if resp.status_code == 401:
            sys.stderr.write(f"{label} 401 Unauthorized.\n")
            sys.exit(2)
        if resp.status_code in (403, 404):
            return {"_error": resp.status_code, "_url": url}
        resp.raise_for_status()
        return resp.json()


def zd_paginate(
    session: requests.Session,
    url: str,
    params: dict | None,
    results_key: str,
) -> Iterator[dict[str, Any]]:
    next_url: str | None = url
    next_params = params
    while next_url:
        data = get_json(session, next_url, next_params, label="Zendesk")
        for item in data.get(results_key, []):
            yield item
        next_url = data.get("next_page")
        next_params = None


def zd_search(session: requests.Session, base: str, query: str) -> tuple[list[dict], bool]:
    params = {
        "query": query,
        "sort_by": "updated_at",
        "sort_order": "desc",
        "per_page": 100,
        "include": "organizations",
    }
    results: list[dict] = []
    orgs: dict[int, dict] = {}
    total: int | None = None
    next_url: str | None = f"{base}/search.json"
    next_params: dict | None = params
    while next_url:
        data = get_json(session, next_url, next_params, label="Zendesk")
        if total is None:
            total = data.get("count")
        for o in data.get("organizations") or []:
            orgs[o["id"]] = o
        results.extend(data.get("results", []))
        next_url = data.get("next_page")
        next_params = None
        if len(results) >= SEARCH_HARD_CAP:
            break
    hit_cap = (total is not None and total > SEARCH_HARD_CAP) or len(results) >= SEARCH_HARD_CAP
    # Attach org names onto a side map returned via mutation on results? Keep separate.
    for t in results:
        oid = t.get("organization_id")
        if oid and oid in orgs and "organization_name" not in t:
            t["_organization_name"] = orgs[oid].get("name")
    return results, hit_cap


# ---------------------------------------------------------------------------
# Local ZD → org lookup for Jira keys
# ---------------------------------------------------------------------------


def build_jira_key_to_client() -> dict[str, str]:
    """Map Jira keys → Zendesk org name from any local ticket blobs."""
    out: dict[str, str] = {}
    for sub in ("tickets", "solved", "fetch"):
        d = DATA_DIR / sub
        if not d.exists():
            continue
        for fp in d.glob("*.json"):
            try:
                blob = json.loads(fp.read_text())
            except (OSError, json.JSONDecodeError):
                continue
            ticket = blob.get("ticket") or {}
            org_name = None
            oid = ticket.get("organization_id")
            for o in blob.get("organizations") or []:
                if o.get("id") == oid:
                    org_name = o.get("name")
                    break
            if not org_name:
                continue
            tid = ticket.get("id")
            if tid is not None:
                out.setdefault(f"ZD-{tid}", org_name)
                out.setdefault(str(tid), org_name)
            for cf in ticket.get("custom_fields") or []:
                if cf.get("id") != JIRA_CUSTOM_FIELD_ID:
                    continue
                value = cf.get("value")
                if not isinstance(value, str):
                    continue
                for part in re.split(r"[,\s]+", value.strip()):
                    if JIRA_KEY_RE.match(part):
                        out.setdefault(part, org_name)
    return out


ZD_IN_SUMMARY_RE = re.compile(
    r"(?:Zendesk\s*#?\s*|ZD\s*#?\s*|#)(\d{4,7})",
    re.IGNORECASE,
)


def client_for_jira(
    key: str,
    summary: str,
    project_name: str,
    key_to_client: dict[str, str],
) -> str:
    if key in key_to_client:
        return key_to_client[key]
    m = ZD_IN_SUMMARY_RE.search(summary or "")
    if m:
        zd_id = m.group(1)
        if zd_id in key_to_client:
            return key_to_client[zd_id]
        if f"ZD-{zd_id}" in key_to_client:
            return key_to_client[f"ZD-{zd_id}"]
    return project_name


# ---------------------------------------------------------------------------
# Local disk indexes (from daily zd_refresh / zd_pull_solved / zd_fetch)
# ---------------------------------------------------------------------------


def load_local_zd_blobs() -> dict[int, tuple[dict[str, Any], str]]:
    """Return ticket_id → (blob, source_dir) from data/{tickets,solved,fetch}/.

    Preference when the same id appears in multiple dirs: tickets > fetch > solved
    (open-queue copy from daily refresh is usually the freshest).
    """
    preference = {"tickets": 0, "fetch": 1, "solved": 2}
    best: dict[int, tuple[dict[str, Any], str, int]] = {}
    for sub, rank in preference.items():
        d = DATA_DIR / sub
        if not d.exists():
            continue
        for fp in d.glob("*.json"):
            try:
                blob = json.loads(fp.read_text())
            except (OSError, json.JSONDecodeError):
                continue
            ticket = blob.get("ticket") or {}
            tid = ticket.get("id")
            if tid is None:
                continue
            tid = int(tid)
            prev = best.get(tid)
            if prev is None or rank < prev[2]:
                best[tid] = (blob, sub, rank)
    return {tid: (blob, src) for tid, (blob, src, _) in best.items()}


def load_local_jira_blobs() -> dict[str, dict[str, Any]]:
    """Return issue key → blob from data/jira/ (daily zd_enrich output)."""
    out: dict[str, dict[str, Any]] = {}
    d = DATA_DIR / "jira"
    if not d.exists():
        return out
    for fp in d.glob("*.json"):
        try:
            blob = json.loads(fp.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        key = blob.get("key") or fp.stem
        if key:
            out[key] = blob
    return out


def jira_comments_from_blob(blob: dict[str, Any]) -> list[dict[str, Any]]:
    if isinstance(blob.get("_comments"), list):
        return blob["_comments"]
    fields = blob.get("fields") or {}
    comment = fields.get("comment") or {}
    return list(comment.get("comments") or [])


def local_zd_has_my_activity(
    blob: dict[str, Any],
    me_id: int,
    start: datetime,
    end: datetime,
) -> bool:
    ticket = blob.get("ticket") or {}
    for c in blob.get("comments") or []:
        if c.get("author_id") != me_id:
            continue
        if in_window(parse_dt(c.get("created_at")), start, end):
            return True
    if ticket.get("status") in ("solved", "closed") and ticket.get("assignee_id") == me_id:
        updated = parse_dt(ticket.get("updated_at"))
        if in_window(updated, start, end):
            return True
    return False


def local_jira_has_my_activity(
    blob: dict[str, Any],
    account_id: str,
    start: datetime,
    end: datetime,
) -> bool:
    fields = blob.get("fields") or {}
    creator = fields.get("creator") or {}
    if creator.get("accountId") == account_id and in_window(
        parse_dt(fields.get("created")), start, end
    ):
        return True
    for c in jira_comments_from_blob(blob):
        author = c.get("author") or {}
        if author.get("accountId") != account_id:
            continue
        if in_window(parse_dt(c.get("created")), start, end):
            return True
    return False


# ---------------------------------------------------------------------------
# Zendesk pull
# ---------------------------------------------------------------------------


def fetch_ticket_blob(session: requests.Session, base: str, tid: int) -> dict[str, Any]:
    detail = get_json(
        session,
        f"{base}/tickets/{tid}.json",
        params={"include": "users,groups,organizations"},
        label="Zendesk",
    )
    comments = list(
        zd_paginate(
            session,
            f"{base}/tickets/{tid}/comments.json",
            {"include": "users", "per_page": 100},
            "comments",
        )
    )
    return {
        "ticket": detail.get("ticket"),
        "users": detail.get("users", []),
        "groups": detail.get("groups", []),
        "organizations": detail.get("organizations", []),
        "comments": comments,
    }


def fetch_status_solves_by_me(
    session: requests.Session,
    base: str,
    tid: int,
    me_id: int,
    start: datetime,
    end: datetime,
) -> list[datetime]:
    """Return timestamps when I set status to solved/closed in the window."""
    hits: list[datetime] = []
    next_url: str | None = f"{base}/tickets/{tid}/audits.json"
    next_params: dict | None = {"per_page": 100}
    while next_url:
        data = get_json(session, next_url, next_params, label="Zendesk")
        for audit in data.get("audits") or []:
            if audit.get("author_id") != me_id:
                continue
            created = parse_dt(audit.get("created_at"))
            if not in_window(created, start, end):
                continue
            for event in audit.get("events") or []:
                if event.get("type") != "Change":
                    continue
                if event.get("field_name") != "status":
                    continue
                if event.get("value") in ("solved", "closed"):
                    assert created is not None
                    hits.append(created)
        next_url = data.get("next_page")
        next_params = None
    return hits


def org_name_from_blob(blob: dict[str, Any]) -> str:
    ticket = blob.get("ticket") or {}
    oid = ticket.get("organization_id")
    for o in blob.get("organizations") or []:
        if o.get("id") == oid and o.get("name"):
            return o["name"]
    return "(no org)"


def events_from_zd_blob(
    blob: dict[str, Any],
    me_id: int,
    start: datetime,
    end: datetime,
) -> list[dict[str, Any]]:
    ticket = blob.get("ticket") or {}
    tid = ticket.get("id")
    client = org_name_from_blob(blob)
    subject = ticket.get("subject") or ""
    status = ticket.get("status")
    priority = ticket.get("priority")
    events: list[dict[str, Any]] = []
    for c in blob.get("comments") or []:
        if c.get("author_id") != me_id:
            continue
        created = parse_dt(c.get("created_at"))
        if not in_window(created, start, end):
            continue
        events.append(
            {
                "system": "zendesk",
                "ticket_id": str(tid),
                "key": f"ZD-{tid}",
                "client": client,
                "subject": subject,
                "status": status,
                "priority": priority,
                "event_type": "comment_public" if c.get("public") else "comment_internal",
                "ts": created.astimezone(timezone.utc).isoformat(),
                "detail": "public comment" if c.get("public") else "internal note",
            }
        )
    return events


def pull_zendesk(
    sat: date,
    fri: date,
    start: datetime,
    end: datetime,
    out_dir: Path,
) -> list[dict[str, Any]]:
    subdomain, email, token = load_zd_creds()
    base = f"https://{subdomain}.zendesk.com/api/v2"
    session = zd_session(email, token)
    me = get_json(session, f"{base}/users/me.json", label="Zendesk")["user"]
    me_id = me["id"]
    print(f"Zendesk: authenticated as {me.get('email')} (id={me_id})")

    local = load_local_zd_blobs()
    print(
        f"  local disk: {len(local)} ticket blob(s) "
        f"(data/tickets + solved + fetch)"
    )

    # Broaden search by 1 calendar day each side; filter timestamps client-side.
    q_start = (sat - timedelta(days=1)).isoformat()
    q_end = (fri + timedelta(days=1)).isoformat()
    queries = [
        f"type:ticket commenter:me updated>={q_start} updated<={q_end}",
        f"type:ticket assignee:me status:solved status:closed updated>={q_start} updated<={q_end}",
    ]
    candidate_ids: set[int] = set()
    for q in queries:
        results, hit_cap = zd_search(session, base, q)
        print(f"  search ({len(results)}): {q}")
        if hit_cap:
            sys.stderr.write("  WARNING: Zendesk Search hit 1000-result cap for this query.\n")
        for t in results:
            candidate_ids.add(int(t["id"]))

    # Also include anything already on disk with my activity in the window
    # (covers tickets the Search window might miss if refresh is fresher).
    for tid, (blob, _src) in local.items():
        if local_zd_has_my_activity(blob, me_id, start, end):
            candidate_ids.add(tid)

    zd_dir = out_dir / "zendesk"
    zd_dir.mkdir(parents=True, exist_ok=True)
    events: list[dict[str, Any]] = []
    used_disk = 0
    fetched = 0

    for tid in sorted(candidate_ids):
        if tid in local:
            blob, src = local[tid]
            source = f"disk:{src}"
            used_disk += 1
        else:
            blob = fetch_ticket_blob(session, base, tid)
            source = "api"
            fetched += 1

        ticket = blob.get("ticket") or {}
        client = org_name_from_blob(blob)
        subject = ticket.get("subject") or ""
        status = ticket.get("status")
        priority = ticket.get("priority")
        (zd_dir / f"{tid}.json").write_text(json.dumps(blob, indent=2, default=str))

        events.extend(events_from_zd_blob(blob, me_id, start, end))

        # Audits are never stored by daily refresh — still need API for solves.
        if status in ("solved", "closed"):
            for ts in fetch_status_solves_by_me(session, base, tid, me_id, start, end):
                events.append(
                    {
                        "system": "zendesk",
                        "ticket_id": str(tid),
                        "key": f"ZD-{tid}",
                        "client": client,
                        "subject": subject,
                        "status": status,
                        "priority": priority,
                        "event_type": "status_solved",
                        "ts": ts.astimezone(timezone.utc).isoformat(),
                        "detail": "set status to solved/closed",
                    }
                )

        print(f"  #{tid}  [{status}/{priority}]  ({source})  {client}  — {subject[:55]}")

    print(
        f"Zendesk: {len(candidate_ids)} ticket(s), {len(events)} event(s) "
        f"(disk {used_disk}, api-fetch {fetched}; audits still via API for solved/closed)"
    )
    return events


# ---------------------------------------------------------------------------
# Jira pull
# ---------------------------------------------------------------------------


def jira_search_jql(
    session: requests.Session, jql: str, fields: list[str]
) -> list[dict[str, Any]]:
    """Page through /rest/api/3/search/jql (or legacy /search)."""
    # Prefer new enhanced search if available; fall back to classic.
    issues: list[dict[str, Any]] = []
    next_token: str | None = None
    # Try /rest/api/3/search/jql first (newer), else /rest/api/3/search
    use_legacy = False
    while True:
        if not use_legacy:
            params: dict[str, Any] = {
                "jql": jql,
                "maxResults": 100,
                "fields": ",".join(fields),
            }
            if next_token:
                params["nextPageToken"] = next_token
            resp = session.get(
                f"{ATLASSIAN_BASE}/rest/api/3/search/jql",
                params=params,
                timeout=60,
            )
            if resp.status_code == 404:
                use_legacy = True
                continue
            if resp.status_code == 429:
                time.sleep(int(resp.headers.get("Retry-After", "10")))
                continue
            if resp.status_code >= 400:
                # Fall back to classic search on any client/server error from /jql
                use_legacy = True
                continue
            data = resp.json()
            issues.extend(data.get("issues") or [])
            next_token = data.get("nextPageToken")
            if not next_token or data.get("isLast", True):
                return issues
        else:
            break

    start_at = 0
    while True:
        data = get_json(
            session,
            f"{ATLASSIAN_BASE}/rest/api/3/search",
            {
                "jql": jql,
                "startAt": start_at,
                "maxResults": 100,
                "fields": ",".join(fields),
            },
            label="Jira",
        )
        batch = data.get("issues") or []
        issues.extend(batch)
        start_at += len(batch)
        total = data.get("total", 0)
        if not batch or start_at >= total:
            return issues


def fetch_jira_comments(session: requests.Session, key: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    start_at = 0
    while True:
        data = get_json(
            session,
            f"{ATLASSIAN_BASE}/rest/api/3/issue/{key}/comment",
            {"startAt": start_at, "maxResults": 100},
            label="Jira",
        )
        if "_error" in data:
            return out
        batch = data.get("comments") or []
        out.extend(batch)
        start_at += len(batch)
        if not batch or start_at >= data.get("total", 0):
            return out


def fetch_jira_changelog(session: requests.Session, key: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    start_at = 0
    while True:
        data = get_json(
            session,
            f"{ATLASSIAN_BASE}/rest/api/3/issue/{key}/changelog",
            {"startAt": start_at, "maxResults": 100},
            label="Jira",
        )
        if "_error" in data:
            return out
        batch = data.get("values") or []
        out.extend(batch)
        start_at += len(batch)
        if not batch or start_at >= data.get("total", 0):
            return out


def events_from_jira_parts(
    key: str,
    fields_obj: dict[str, Any],
    comments: list[dict[str, Any]],
    changelog: list[dict[str, Any]],
    account_id: str,
    client: str,
    start: datetime,
    end: datetime,
) -> list[dict[str, Any]]:
    summary = fields_obj.get("summary") or ""
    status = (fields_obj.get("status") or {}).get("name")
    priority = (fields_obj.get("priority") or {}).get("name")
    project = fields_obj.get("project") or {}
    project_key = project.get("key") or key.split("-")[0]
    events: list[dict[str, Any]] = []

    creator = fields_obj.get("creator") or {}
    created = parse_dt(fields_obj.get("created"))
    if creator.get("accountId") == account_id and in_window(created, start, end):
        events.append(
            {
                "system": "jira",
                "ticket_id": key,
                "key": key,
                "client": client,
                "subject": summary,
                "status": status,
                "priority": priority,
                "event_type": "created",
                "ts": created.astimezone(timezone.utc).isoformat(),
                "detail": f"created in {project_key}",
            }
        )

    for c in comments:
        author = c.get("author") or {}
        if author.get("accountId") != account_id:
            continue
        cts = parse_dt(c.get("created"))
        if not in_window(cts, start, end):
            continue
        events.append(
            {
                "system": "jira",
                "ticket_id": key,
                "key": key,
                "client": client,
                "subject": summary,
                "status": status,
                "priority": priority,
                "event_type": "comment",
                "ts": cts.astimezone(timezone.utc).isoformat(),
                "detail": "comment",
            }
        )

    for hist in changelog:
        author = hist.get("author") or {}
        if author.get("accountId") != account_id:
            continue
        hts = parse_dt(hist.get("created"))
        if not in_window(hts, start, end):
            continue
        items = hist.get("items") or []
        status_items = [i for i in items if i.get("field") == "status"]
        resolution_items = [i for i in items if i.get("field") == "resolution"]
        if status_items:
            it = status_items[0]
            events.append(
                {
                    "system": "jira",
                    "ticket_id": key,
                    "key": key,
                    "client": client,
                    "subject": summary,
                    "status": status,
                    "priority": priority,
                    "event_type": "status_change",
                    "ts": hts.astimezone(timezone.utc).isoformat(),
                    "detail": f"status {it.get('fromString')} → {it.get('toString')}",
                }
            )
        elif resolution_items:
            it = resolution_items[0]
            events.append(
                {
                    "system": "jira",
                    "ticket_id": key,
                    "key": key,
                    "client": client,
                    "subject": summary,
                    "status": status,
                    "priority": priority,
                    "event_type": "resolution_change",
                    "ts": hts.astimezone(timezone.utc).isoformat(),
                    "detail": f"resolution → {it.get('toString') or '(cleared)'}",
                }
            )
    return events


def pull_jira(
    sat: date,
    fri: date,
    start: datetime,
    end: datetime,
    out_dir: Path,
    key_to_client: dict[str, str],
) -> list[dict[str, Any]]:
    email, token = load_jira_creds()
    session = jira_session(email, token)
    me = get_json(session, f"{ATLASSIAN_BASE}/rest/api/3/myself", label="Jira")
    account_id = me.get("accountId")
    print(f"Jira: authenticated as {me.get('email')} (accountId={account_id})")

    local = load_local_jira_blobs()
    print(f"  local disk: {len(local)} issue blob(s) (data/jira from zd_enrich)")

    # JQL DURING end is exclusive in some docs — use day after Friday.
    jql_start = sat.isoformat()
    jql_end_excl = (fri + timedelta(days=1)).isoformat()
    jql = (
        f'(creator = currentUser() AND created >= "{jql_start}" AND created < "{jql_end_excl}") '
        f'OR (commentedBy = currentUser() AND updated >= "{jql_start}" AND updated < "{jql_end_excl}") '
        f'OR (status changed BY currentUser() DURING ("{jql_start}", "{jql_end_excl}")) '
        f'OR (resolution changed BY currentUser() DURING ("{jql_start}", "{jql_end_excl}")) '
        f"ORDER BY updated DESC"
    )
    print(f"  JQL: {jql}")
    fields = ["summary", "status", "priority", "project", "created", "updated", "creator"]
    search_issues = jira_search_jql(session, jql, fields)
    print(f"  search returned {len(search_issues)} issue(s)")

    search_by_key = {i["key"]: i for i in search_issues if i.get("key")}
    candidate_keys: set[str] = set(search_by_key)
    for key, blob in local.items():
        if local_jira_has_my_activity(blob, account_id, start, end):
            candidate_keys.add(key)

    jira_dir = out_dir / "jira"
    jira_dir.mkdir(parents=True, exist_ok=True)
    events: list[dict[str, Any]] = []
    used_disk_comments = 0
    fetched_comments = 0
    fetched_changelog = 0

    for key in sorted(candidate_keys):
        local_blob = local.get(key)
        search_hit = search_by_key.get(key)

        if local_blob:
            fields_obj = dict(local_blob.get("fields") or {})
            # Prefer search hit for fresher status/summary when present
            if search_hit:
                fields_obj.update(search_hit.get("fields") or {})
            comments = jira_comments_from_blob(local_blob)
            used_disk_comments += 1
            source = "disk+changelog"
        elif search_hit:
            fields_obj = dict(search_hit.get("fields") or {})
            comments = fetch_jira_comments(session, key)
            fetched_comments += 1
            source = "api"
        else:
            # Local-only candidate without search hit — use local fields as-is
            continue

        summary = fields_obj.get("summary") or ""
        status = (fields_obj.get("status") or {}).get("name")
        project = fields_obj.get("project") or {}
        project_name = project.get("name") or (project.get("key") or key.split("-")[0])
        client = client_for_jira(key, summary, project_name, key_to_client)

        # Changelog is never stored by zd_enrich — always fetch (lightweight vs full issue).
        changelog = fetch_jira_changelog(session, key)
        fetched_changelog += 1

        blob = {
            "key": key,
            "id": (local_blob or search_hit or {}).get("id"),
            "fields": fields_obj,
            "_comments": comments,
            "_changelog": changelog,
            "_client": client,
            "_source": source,
        }
        if local_blob and local_blob.get("_zendesk_ticket_ids"):
            blob["_zendesk_ticket_ids"] = local_blob["_zendesk_ticket_ids"]
        (jira_dir / f"{key}.json").write_text(json.dumps(blob, indent=2, default=str))

        events.extend(
            events_from_jira_parts(
                key, fields_obj, comments, changelog, account_id, client, start, end
            )
        )
        print(f"  {key:16}  [{status}]  ({source})  {client}  — {summary[:50]}")

    print(
        f"Jira: {len(candidate_keys)} issue(s), {len(events)} event(s) "
        f"(disk comments {used_disk_comments}, api comments {fetched_comments}, "
        f"changelogs fetched {fetched_changelog})"
    )
    return events


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def pull_week(sat: date, fri: date) -> Path:
    start, end = week_bounds_london(sat, fri)
    wid = week_id(sat, fri)
    out_dir = ACTIVITY_DIR / wid
    if out_dir.exists():
        for fp in out_dir.rglob("*"):
            if fp.is_file():
                fp.unlink()
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "zendesk").mkdir(exist_ok=True)
    (out_dir / "jira").mkdir(exist_ok=True)

    print(
        f"Pulling activity week {sat.isoformat()} (Sat) → {fri.isoformat()} (Fri) "
        f"Europe/London\n"
        f"  window: {start.isoformat()} → {end.isoformat()}"
    )

    key_to_client = build_jira_key_to_client()
    zd_events = pull_zendesk(sat, fri, start, end, out_dir)
    jira_events = pull_jira(sat, fri, start, end, out_dir, key_to_client)

    events = sorted(zd_events + jira_events, key=lambda e: e["ts"])
    meta = {
        "week_start": sat.isoformat(),
        "week_end": fri.isoformat(),
        "timezone": "Europe/London",
        "window_start": start.isoformat(),
        "window_end": end.isoformat(),
        "generated_at": datetime.now(tz=timezone.utc).isoformat(),
        "event_count": len(events),
        "zendesk_event_count": len(zd_events),
        "jira_event_count": len(jira_events),
    }
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=2))
    (out_dir / "events.json").write_text(json.dumps(events, indent=2))
    print(
        f"\nWrote {len(events)} event(s) → {out_dir.relative_to(REPO_ROOT)}/"
    )
    return out_dir


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--week", choices=["last"], help="Most recently completed Sat→Fri week")
    parser.add_argument("--start", help="Saturday YYYY-MM-DD (Europe/London)")
    parser.add_argument("--end", help="Friday YYYY-MM-DD (optional; default start+6)")
    args = parser.parse_args()

    if not args.week and not args.start:
        sys.stderr.write(
            "Specify --week last or --start YYYY-MM-DD (Saturday).\n"
            "The zd-activity skill should ask which week if unclear.\n"
        )
        return 2

    sat, fri = resolve_week(args.start, args.end, args.week)
    pull_week(sat, fri)
    return 0


if __name__ == "__main__":
    sys.exit(main())
