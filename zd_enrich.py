#!/usr/bin/env python3
"""Enrich pulled Zendesk tickets with details of any linked Jira issues.

For each ticket in data/tickets.json whose Zendesk custom field 21128838
holds a valid Jira issue key (e.g. CONED-1172), fetch the full Jira issue
— core fields, description, and the full paginated comment thread — and
write data/jira/<KEY>.json.

Each Jira blob includes a `_zendesk_ticket_ids` list so consumers can join
back to the Zendesk side without a separate index file.

Each run wipes data/jira/ so stale issues do not linger.

Teams enrichment is intentionally NOT handled here — the Microsoft Graph
endpoints needed are only reachable via Claude's M365 MCP. See CLAUDE.md.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

import requests
from dotenv import load_dotenv


REPO_ROOT = Path(__file__).resolve().parent
DATA_DIR = REPO_ROOT / "data"
TICKETS_JSON = DATA_DIR / "tickets.json"
JIRA_DIR = DATA_DIR / "jira"

ATLASSIAN_BASE = "https://c3energy.atlassian.net"
JIRA_CUSTOM_FIELD_ID = 21128838
JIRA_KEY_RE = re.compile(r"^[A-Z][A-Z0-9]+-\d+$")

JIRA_ISSUE_FIELDS = (
    "summary,status,priority,assignee,reporter,issuetype,labels,"
    "created,updated,description,resolution,resolutiondate,project,duedate"
)


def load_creds() -> tuple[str, str]:
    """Return (email, token). ATLASSIAN_EMAIL falls back to ZENDESK_EMAIL."""
    load_dotenv(REPO_ROOT / ".env")
    token = os.environ.get("ATLASSIAN_API_TOKEN")
    email = os.environ.get("ATLASSIAN_EMAIL") or os.environ.get("ZENDESK_EMAIL")
    if not token:
        sys.stderr.write(
            "Missing env var ATLASSIAN_API_TOKEN.\n"
            "Create a Jira API token at "
            "https://id.atlassian.com/manage-profile/security/api-tokens\n"
        )
        sys.exit(1)
    if not email:
        sys.stderr.write(
            "No email found. Set ATLASSIAN_EMAIL in .env "
            "(or ensure ZENDESK_EMAIL is set, which is used as a fallback).\n"
        )
        sys.exit(1)
    return email, token


def make_session(email: str, token: str) -> requests.Session:
    s = requests.Session()
    s.auth = (email, token)
    s.headers.update({"Accept": "application/json"})
    return s


def get_json(
    session: requests.Session, url: str, params: dict | None = None
) -> dict[str, Any]:
    while True:
        resp = session.get(url, params=params, timeout=30)
        if resp.status_code == 429:
            retry_after = int(resp.headers.get("Retry-After", "10"))
            sys.stderr.write(f"Rate limited; sleeping {retry_after}s\n")
            time.sleep(retry_after)
            continue
        if resp.status_code == 401:
            sys.stderr.write(
                "401 Unauthorized — check ATLASSIAN_EMAIL and ATLASSIAN_API_TOKEN.\n"
            )
            sys.exit(2)
        if resp.status_code in (403, 404):
            return {"_error": resp.status_code, "_url": url}
        resp.raise_for_status()
        return resp.json()


def find_jira_keys(ticket: dict[str, Any]) -> list[str]:
    """Return all valid Jira keys in custom field 21128838 (order preserved, deduped)."""
    for cf in ticket.get("custom_fields") or []:
        if cf.get("id") != JIRA_CUSTOM_FIELD_ID:
            continue
        value = cf.get("value")
        if not isinstance(value, str):
            return []
        seen: set[str] = set()
        keys: list[str] = []
        for part in re.split(r"[,\s]+", value.strip()):
            if JIRA_KEY_RE.match(part) and part not in seen:
                seen.add(part)
                keys.append(part)
        return keys
    return []


def fetch_issue(session: requests.Session, key: str) -> dict[str, Any]:
    return get_json(
        session,
        f"{ATLASSIAN_BASE}/rest/api/3/issue/{key}",
        params={"fields": JIRA_ISSUE_FIELDS, "expand": "renderedFields"},
    )


def fetch_all_comments(session: requests.Session, key: str) -> list[dict[str, Any]]:
    """Page through /comment so we get every comment, not just the first batch."""
    url = f"{ATLASSIAN_BASE}/rest/api/3/issue/{key}/comment"
    out: list[dict[str, Any]] = []
    start_at = 0
    while True:
        data = get_json(
            session,
            url,
            params={"startAt": start_at, "maxResults": 100, "expand": "renderedBody"},
        )
        if "_error" in data:
            return out
        batch = data.get("comments", [])
        out.extend(batch)
        total = data.get("total", 0)
        start_at += len(batch)
        if not batch or start_at >= total:
            return out


def reset_output_dir() -> None:
    if JIRA_DIR.exists():
        for f in JIRA_DIR.glob("*.json"):
            f.unlink()
    JIRA_DIR.mkdir(parents=True, exist_ok=True)


def main() -> int:
    email, token = load_creds()
    session = make_session(email, token)

    if not TICKETS_JSON.exists():
        sys.stderr.write(
            f"{TICKETS_JSON.relative_to(REPO_ROOT)} not found. Run zd_pull.py first.\n"
        )
        return 1

    tickets = json.loads(TICKETS_JSON.read_text())
    print(f"Loaded {len(tickets)} ticket(s) from {TICKETS_JSON.relative_to(REPO_ROOT)}")

    # Group Zendesk ticket IDs by linked Jira key so we only fetch each issue once.
    # A single ticket can list multiple keys (comma-separated in the custom field).
    key_to_tids: dict[str, list[int]] = {}
    for blob in tickets:
        ticket = blob.get("ticket") or {}
        for key in find_jira_keys(ticket):
            key_to_tids.setdefault(key, []).append(ticket.get("id"))

    tickets_with_jira = sum(len(v) for v in key_to_tids.values())
    print(
        f"Found Jira links in {tickets_with_jira} ticket(s) "
        f"covering {len(key_to_tids)} unique Jira issue(s)."
    )

    reset_output_dir()

    fetched = 0
    failed = 0
    for key, tids in sorted(key_to_tids.items()):
        issue = fetch_issue(session, key)
        if "_error" in issue:
            failed += 1
            print(f"  {key}: HTTP {issue['_error']} (skipped)")
            continue
        comments = fetch_all_comments(session, key)
        fields = issue.setdefault("fields", {})
        fields["comment"] = {"comments": comments, "total": len(comments)}
        issue["_zendesk_ticket_ids"] = tids
        (JIRA_DIR / f"{key}.json").write_text(json.dumps(issue, indent=2, default=str))
        fetched += 1
        status = (fields.get("status") or {}).get("name", "?")
        priority = (fields.get("priority") or {}).get("name", "?")
        assignee = (fields.get("assignee") or {}).get("displayName") or "unassigned"
        summary = fields.get("summary") or ""
        print(f"  {key:14}  [{status}/{priority}]  {assignee:22}  {summary[:60]}")

    print(
        f"\nWrote {fetched} Jira issue(s) to {JIRA_DIR.relative_to(REPO_ROOT)}/"
        + (f" ({failed} failed)" if failed else "")
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
