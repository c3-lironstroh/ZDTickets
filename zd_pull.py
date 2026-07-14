#!/usr/bin/env python3
"""Pull open Zendesk tickets assigned to the authenticated user to JSON on disk.

Writes:
  data/tickets.json         — array of full blobs for all current open tickets
  data/tickets/<id>.json    — one full blob per ticket

Each run wipes data/tickets/ so stale tickets do not linger.
"""

from __future__ import annotations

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
TICKETS_DIR = DATA_DIR / "tickets"
TICKETS_JSON = DATA_DIR / "tickets.json"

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
        resp.raise_for_status()
        return resp.json()


def paginate(
    session: requests.Session,
    url: str,
    params: dict | None,
    results_key: str,
) -> Iterator[dict[str, Any]]:
    """Yield items from a Zendesk endpoint using classic offset pagination."""
    next_url: str | None = url
    next_params = params
    while next_url:
        data = get_json(session, next_url, next_params)
        for item in data.get(results_key, []):
            yield item
        next_url = data.get("next_page")
        next_params = None  # next_page is a fully-qualified URL


def fetch_me(session: requests.Session, base: str) -> dict[str, Any]:
    return get_json(session, f"{base}/users/me.json")["user"]


def search_my_open_tickets(session: requests.Session, base: str) -> list[dict[str, Any]]:
    params = {
        "query": "type:ticket assignee:me status<solved",
        "per_page": 100,
    }
    return list(paginate(session, f"{base}/search.json", params, "results"))


def fetch_ticket_detail(session: requests.Session, base: str, ticket_id: int) -> dict[str, Any]:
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


def reset_output_dir() -> None:
    if TICKETS_DIR.exists():
        for f in TICKETS_DIR.glob("*.json"):
            f.unlink()
    TICKETS_DIR.mkdir(parents=True, exist_ok=True)
    if TICKETS_JSON.exists():
        TICKETS_JSON.unlink()


def main() -> int:
    subdomain, email, token = load_creds()
    base = f"https://{subdomain}.zendesk.com/api/v2"
    session = make_session(email, token)

    me = fetch_me(session, base)
    print(f"Authenticated as {me.get('email')} (id={me.get('id')})")

    tickets = search_my_open_tickets(session, base)
    print(f"Found {len(tickets)} open ticket(s) assigned to me.")

    reset_output_dir()

    blobs: list[dict[str, Any]] = []
    for t in tickets:
        tid = t["id"]
        detail = fetch_ticket_detail(session, base, tid)
        comments = fetch_ticket_comments(session, base, tid)
        blob = build_blob(detail, comments)
        (TICKETS_DIR / f"{tid}.json").write_text(json.dumps(blob, indent=2, default=str))
        blobs.append(blob)
        ticket = blob["ticket"] or {}
        subject = ticket.get("subject") or "(no subject)"
        status = ticket.get("status")
        priority = ticket.get("priority") or "-"
        print(f"  #{tid}  [{status}/{priority}]  {subject}")

    TICKETS_JSON.write_text(json.dumps(blobs, indent=2, default=str))
    print(f"\nWrote {len(blobs)} ticket(s) to {TICKETS_JSON.relative_to(REPO_ROOT)} "
          f"and {TICKETS_DIR.relative_to(REPO_ROOT)}/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
