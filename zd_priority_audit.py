#!/usr/bin/env python3
"""Pull recent Zendesk tickets at a given priority into CSV for spot-checking
whether the priority was assigned correctly, or audit historical priority
changes.

Two modes (selected by --history):

Default (no flag):
    data/audit/urgent_last_50.csv   — last 50 urgent tickets by created_at desc
    data/audit/high_last_100.csv    — last 100 high tickets by created_at desc

  Scope: ALL tickets across the org (any assignee, any status). The
  point is to audit how priorities were assigned, not just your queue.
  Each CSV row includes the ticket `description` (the customer's
  initial message) so you can verify the priority against the report.

With --history [--years N]:
    data/audit/priority_changes_urgent_to_high_last_{N}_year(s).csv
        — one row per detected urgent -> high transition in the last
          N years (default N=1), across tickets currently at
          priority=high that have been updated in that window.

  This walks the per-ticket audit log (/tickets/{id}/audits.json) and
  filters for priority field changes with previous_value=urgent and
  value=high whose audit timestamp falls within the chosen window.

  Known limits:
   - The Zendesk Search API caps at 1000 results. If more than 1000
     high-priority tickets were updated in the window, some will be
     missed; the script prints a warning when it hits the cap. Longer
     windows make this more likely.
   - Zendesk archives closed tickets after ~120 days; archived tickets
     do not show up in Search. Historical transitions on tickets that
     were closed long ago will be missed.
"""

from __future__ import annotations

import argparse
import csv
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests
from dotenv import load_dotenv


REPO_ROOT = Path(__file__).resolve().parent
DATA_DIR = REPO_ROOT / "data"
AUDIT_DIR = DATA_DIR / "audit"

REQUIRED_ENV = ("ZENDESK_SUBDOMAIN", "ZENDESK_EMAIL", "ZENDESK_API_TOKEN")

TICKET_COLUMNS = [
    "ticket_id",
    "created_at",
    "updated_at",
    "status",
    "current_priority",
    "requester_name",
    "requester_email",
    "organization_name",
    "assignee_name",
    "subject",
    "description",
]

HISTORY_COLUMNS = [
    "ticket_id",
    "subject",
    "current_priority",
    "current_status",
    "created_at",
    "transition_at",
    "previous_priority",
    "new_priority",
    "changed_by_id",
    "changed_by_name",
]

SEARCH_CAP = 1000  # Zendesk Search hard limit


def load_creds() -> tuple[str, str, str]:
    load_dotenv(REPO_ROOT / ".env")
    vals = {k: os.environ.get(k) for k in REQUIRED_ENV}
    missing = [k for k, v in vals.items() if not v]
    if missing:
        sys.stderr.write(f"Missing env vars: {', '.join(missing)}\n")
        sys.exit(1)
    return vals["ZENDESK_SUBDOMAIN"], vals["ZENDESK_EMAIL"], vals["ZENDESK_API_TOKEN"]


def make_session(email: str, token: str) -> requests.Session:
    s = requests.Session()
    s.auth = (f"{email}/token", token)
    s.headers.update({"Accept": "application/json"})
    return s


def get_json(session: requests.Session, url: str, params: dict | None = None) -> dict[str, Any]:
    while True:
        resp = session.get(url, params=params, timeout=60)
        if resp.status_code == 429:
            retry_after = int(resp.headers.get("Retry-After", "10"))
            sys.stderr.write(f"Rate limited; sleeping {retry_after}s\n")
            time.sleep(retry_after)
            continue
        if resp.status_code == 401:
            sys.stderr.write(
                "401 Unauthorized — check ZENDESK_EMAIL and ZENDESK_API_TOKEN.\n"
            )
            sys.exit(2)
        if resp.status_code in (403, 404):
            return {"_error": resp.status_code}
        resp.raise_for_status()
        return resp.json()


def resolve_users(
    session: requests.Session,
    base: str,
    ids: set,
    cache: dict[int, dict],
) -> None:
    """Batch-fetch user records for IDs not already in cache via show_many.

    Used to backfill agent names for audit `author_id`s that weren't in
    the Search-API sideload cache (Search only sideloads requester /
    assignee / etc., not arbitrary historical actors).
    """
    missing = sorted({int(i) for i in ids if i and int(i) not in cache})
    if not missing:
        return
    print(f"Resolving {len(missing)} agent name(s) via show_many...")
    CHUNK = 100
    for start in range(0, len(missing), CHUNK):
        chunk = missing[start:start + CHUNK]
        data = get_json(
            session,
            f"{base}/users/show_many.json",
            params={"ids": ",".join(str(i) for i in chunk)},
        )
        if "_error" in data:
            continue
        for u in data.get("users") or []:
            cache[u["id"]] = u


def search_tickets(
    session: requests.Session,
    base: str,
    query: str,
    limit: int,
    users_cache: dict[int, dict] | None = None,
    orgs_cache: dict[int, dict] | None = None,
) -> tuple[list[dict], bool]:
    """Page through Zendesk Search; sideload users + organizations.

    Returns (tickets, hit_cap). hit_cap is True if we stopped at the
    Search API's 1000-result hard limit while more results were available.
    """
    tickets: list[dict] = []
    page = 1
    per_page = 100
    hit_cap = False
    while len(tickets) < limit:
        params = {
            "query": query,
            "sort_by": "created_at",
            "sort_order": "desc",
            "per_page": per_page,
            "page": page,
            "include": "users,organizations",
        }
        data = get_json(session, f"{base}/search.json", params=params)
        if "_error" in data:
            break
        results = data.get("results") or []
        if not results:
            break
        if users_cache is not None:
            for u in data.get("users") or []:
                users_cache[u["id"]] = u
        if orgs_cache is not None:
            for o in data.get("organizations") or []:
                orgs_cache[o["id"]] = o
        for t in results:
            if len(tickets) >= limit:
                break
            tickets.append(t)
        if len(tickets) >= SEARCH_CAP and data.get("next_page"):
            hit_cap = True
            break
        if not data.get("next_page"):
            break
        page += 1
    return tickets[:limit], hit_cap


def row_for_ticket(
    t: dict, users: dict[int, dict], orgs: dict[int, dict]
) -> dict:
    req = users.get(t.get("requester_id")) or {}
    org = orgs.get(t.get("organization_id")) or {}
    ass = users.get(t.get("assignee_id")) or {}
    return {
        "ticket_id": t.get("id"),
        "created_at": t.get("created_at"),
        "updated_at": t.get("updated_at"),
        "status": t.get("status"),
        "current_priority": t.get("priority"),
        "requester_name": req.get("name"),
        "requester_email": req.get("email"),
        "organization_name": org.get("name"),
        "assignee_name": ass.get("name"),
        "subject": t.get("subject"),
        "description": t.get("description"),
    }


def write_csv(path: Path, rows: list[dict], columns: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)


def pull_recent_priority(session: requests.Session, base: str) -> int:
    AUDIT_DIR.mkdir(parents=True, exist_ok=True)
    users_cache: dict[int, dict] = {}
    orgs_cache: dict[int, dict] = {}
    targets = [
        ("urgent", 50, AUDIT_DIR / "urgent_last_50.csv"),
        ("high", 100, AUDIT_DIR / "high_last_100.csv"),
    ]
    for prio, limit, path in targets:
        print(f"Fetching last {limit} {prio} tickets...")
        tickets, _ = search_tickets(
            session, base,
            query=f"type:ticket priority:{prio}",
            limit=limit,
            users_cache=users_cache,
            orgs_cache=orgs_cache,
        )
        rows = [row_for_ticket(t, users_cache, orgs_cache) for t in tickets]
        write_csv(path, rows, TICKET_COLUMNS)
        print(f"  Wrote {len(rows)} row(s) to {path.relative_to(REPO_ROOT)}")
    return 0


def fetch_audits(session: requests.Session, base: str, tid: int) -> list[dict]:
    out: list[dict] = []
    url = f"{base}/tickets/{tid}/audits.json"
    next_url: str | None = url
    while next_url:
        data = get_json(session, next_url)
        if "_error" in data:
            return out
        out.extend(data.get("audits") or [])
        next_url = data.get("next_page")
    return out


def transitions_from_audits(
    audits: list[dict], since_dt: datetime
) -> list[tuple[dict, dict]]:
    """Return (audit, event) for each priority urgent->high change in window."""
    hits = []
    for audit in audits:
        a_dt = parse_iso(audit.get("created_at"))
        if a_dt is None or a_dt < since_dt:
            continue
        for event in audit.get("events") or []:
            if event.get("type") != "Change":
                continue
            if event.get("field_name") != "priority":
                continue
            if event.get("previous_value") == "urgent" and event.get("value") == "high":
                hits.append((audit, event))
    return hits


def parse_iso(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None


def pull_priority_history(session: requests.Session, base: str, years: int = 1) -> int:
    AUDIT_DIR.mkdir(parents=True, exist_ok=True)
    since = datetime.now(timezone.utc) - timedelta(days=365 * years)
    since_str = since.strftime("%Y-%m-%d")
    query = f"type:ticket priority:high updated>{since_str}"
    label = f"last {years} year{'s' if years != 1 else ''} (since {since_str})"
    print(f"Searching candidates — {label}: {query}")

    users_cache: dict[int, dict] = {}
    orgs_cache: dict[int, dict] = {}
    candidates, hit_cap = search_tickets(
        session, base,
        query=query,
        limit=SEARCH_CAP,
        users_cache=users_cache,
        orgs_cache=orgs_cache,
    )
    print(f"  {len(candidates)} candidate(s) found.")
    if hit_cap:
        print(
            "  WARNING: hit the Zendesk Search 1000-result cap. "
            "Some tickets may be missed."
        )

    rows: list[dict] = []
    for i, t in enumerate(candidates, 1):
        tid = t["id"]
        if i > 1:
            time.sleep(0.1)  # rate-limit polite
        audits = fetch_audits(session, base, tid)
        hits = transitions_from_audits(audits, since)
        for audit, event in hits:
            author_id = audit.get("author_id")
            author = users_cache.get(author_id) or {}
            rows.append({
                "ticket_id": tid,
                "subject": t.get("subject"),
                "current_priority": t.get("priority"),
                "current_status": t.get("status"),
                "created_at": t.get("created_at"),
                "transition_at": audit.get("created_at"),
                "previous_priority": event.get("previous_value"),
                "new_priority": event.get("value"),
                "changed_by_id": author_id,
                "changed_by_name": author.get("name"),
            })
        if i % 50 == 0 or i == len(candidates):
            print(f"  scanned {i}/{len(candidates)} ({len(rows)} hit(s) so far)")

    # Backfill changed_by_name for author_ids not in the search-sideload cache.
    author_ids = {r["changed_by_id"] for r in rows if r.get("changed_by_id")}
    resolve_users(session, base, author_ids, users_cache)
    for r in rows:
        if not r.get("changed_by_name") and r.get("changed_by_id"):
            u = users_cache.get(int(r["changed_by_id"])) or {}
            r["changed_by_name"] = u.get("name")

    suffix = f"last_{years}_year{'s' if years != 1 else ''}"
    path = AUDIT_DIR / f"priority_changes_urgent_to_high_{suffix}.csv"
    write_csv(path, rows, HISTORY_COLUMNS)
    print(
        f"\nWrote {len(rows)} transition(s) to "
        f"{path.relative_to(REPO_ROOT)}"
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "--history",
        action="store_true",
        help="Scan for urgent->high priority transitions in the lookback "
             "window instead of pulling the latest 50/100 CSVs.",
    )
    parser.add_argument(
        "--years",
        type=int,
        default=1,
        help="Lookback window in years for --history (default: 1). "
             "Typical max useful value is 4; larger windows hit the "
             "Zendesk Search 1000-result cap and the 120-day archive cutoff.",
    )
    args = parser.parse_args()
    if args.years < 1:
        parser.error("--years must be >= 1")

    sub, email, token = load_creds()
    base = f"https://{sub}.zendesk.com/api/v2"
    session = make_session(email, token)

    if args.history:
        return pull_priority_history(session, base, years=args.years)
    return pull_recent_priority(session, base)


if __name__ == "__main__":
    raise SystemExit(main())
