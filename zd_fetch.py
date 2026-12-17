#!/usr/bin/env python3
"""Fetch specific Zendesk tickets by id into data/fetch/ (any assignee).

Writes data/fetch/<id>.json in the same blob shape as zd_pull.py
(ticket + comments + sideloaded users/groups/organizations).

Does NOT wipe data/fetch/ — only overwrites the ids you pass. Safe to run
alongside the daily queue in data/tickets/ (which zd_pull.py still owns).

Not part of ./zd_refresh.sh. Used when you need tickets that are not
assigned to you (e.g. before zd_jira_create.py).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Iterator

import requests
from dotenv import load_dotenv


REPO_ROOT = Path(__file__).resolve().parent
DATA_DIR = REPO_ROOT / "data"
FETCH_DIR = DATA_DIR / "fetch"

REQUIRED_ENV = ("ZENDESK_SUBDOMAIN", "ZENDESK_EMAIL", "ZENDESK_API_TOKEN")


def load_creds() -> tuple[str, str, str]:
    load_dotenv(REPO_ROOT / ".env")
    values = {name: os.environ.get(name) for name in REQUIRED_ENV}
    missing = [name for name, val in values.items() if not val]
    if missing:
        sys.stderr.write(
            f"Missing env vars: {', '.join(missing)}\n"
            "Copy .env.example to .env and fill in real values.\n"
        )
        sys.exit(1)
    return values["ZENDESK_SUBDOMAIN"], values["ZENDESK_EMAIL"], values["ZENDESK_API_TOKEN"]


def make_session(email: str, token: str) -> requests.Session:
    s = requests.Session()
    s.auth = (f"{email}/token", token)
    s.headers.update({"Accept": "application/json"})
    return s


def get_json(session: requests.Session, url: str, params: dict | None = None) -> dict[str, Any]:
    while True:
        resp = session.get(url, params=params, timeout=30)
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
        if resp.status_code == 404:
            return {"_error": 404, "_url": url}
        resp.raise_for_status()
        return resp.json()


def paginate(
    session: requests.Session,
    url: str,
    params: dict | None,
    results_key: str,
) -> Iterator[dict[str, Any]]:
    next_url: str | None = url
    next_params = params
    while next_url:
        data = get_json(session, next_url, next_params)
        if "_error" in data:
            return
        for item in data.get(results_key, []):
            yield item
        next_url = data.get("next_page")
        next_params = None


def fetch_ticket_detail(
    session: requests.Session, base: str, ticket_id: int
) -> dict[str, Any]:
    return get_json(
        session,
        f"{base}/tickets/{ticket_id}.json",
        params={"include": "users,groups,organizations"},
    )


def fetch_ticket_comments(
    session: requests.Session, base: str, ticket_id: int
) -> list[dict[str, Any]]:
    return list(
        paginate(
            session,
            f"{base}/tickets/{ticket_id}/comments.json",
            params={"include": "users", "per_page": 100},
            results_key="comments",
        )
    )


def build_blob(detail: dict[str, Any], comments: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "ticket": detail.get("ticket"),
        "users": detail.get("users", []),
        "groups": detail.get("groups", []),
        "organizations": detail.get("organizations", []),
        "comments": comments,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Fetch Zendesk tickets by id into data/fetch/ (any assignee)."
    )
    parser.add_argument(
        "tickets",
        nargs="+",
        type=int,
        help="Zendesk ticket id(s)",
    )
    args = parser.parse_args()

    subdomain, email, token = load_creds()
    base = f"https://{subdomain}.zendesk.com/api/v2"
    session = make_session(email, token)

    FETCH_DIR.mkdir(parents=True, exist_ok=True)

    ok = 0
    failed = 0
    for tid in args.tickets:
        detail = fetch_ticket_detail(session, base, tid)
        if detail.get("_error") == 404:
            failed += 1
            print(f"  #{tid}: not found (HTTP 404)")
            continue
        comments = fetch_ticket_comments(session, base, tid)
        blob = build_blob(detail, comments)
        path = FETCH_DIR / f"{tid}.json"
        path.write_text(json.dumps(blob, indent=2, default=str))
        ticket = blob.get("ticket") or {}
        subject = ticket.get("subject") or "(no subject)"
        status = ticket.get("status")
        priority = ticket.get("priority") or "-"
        assignee_id = ticket.get("assignee_id")
        print(
            f"  #{tid}  [{status}/{priority}]  assignee_id={assignee_id}  "
            f"{subject}"
        )
        print(f"    → {path.relative_to(REPO_ROOT)}")
        ok += 1
        time.sleep(0.2)

    print(
        f"\nWrote {ok} ticket(s) to {FETCH_DIR.relative_to(REPO_ROOT)}/"
        + (f" ({failed} failed)" if failed else "")
    )
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
