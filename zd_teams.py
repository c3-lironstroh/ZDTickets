#!/usr/bin/env python3
"""Enrich pulled Zendesk tickets with the full Teams threads they reference.

For each ticket in data/tickets/*.json, find every Teams message URL in
the description + comment bodies, deduplicate per ticket, then POST each
unique URL to the configured Power Automate Flow (TEAMS_FLOW_URL). The
Flow returns the parent message + all replies on that thread. Result
written to data/teams/<ticket-id>.json as a list of one
{source_url, message, replies} blob per URL.

Each run wipes data/teams/ so stale threads do not linger.
"""

from __future__ import annotations

import html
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
TICKETS_DIR = DATA_DIR / "tickets"
TEAMS_DIR = DATA_DIR / "teams"

TEAMS_URL_RE = re.compile(r"https?://teams\.microsoft\.com/l/message/[^\s\"'<>]+")

REQUEST_TIMEOUT = 120  # the Flow + Graph round-trip can be slow
SLEEP_BETWEEN_CALLS = 0.5


def load_flow_url() -> str:
    load_dotenv(REPO_ROOT / ".env")
    url = os.environ.get("TEAMS_FLOW_URL")
    if not url:
        sys.stderr.write(
            "Missing env var TEAMS_FLOW_URL.\n"
            "Add the Power Automate trigger URL to .env.\n"
        )
        sys.exit(1)
    return url


def extract_teams_urls(ticket_blob: dict[str, Any]) -> list[str]:
    """Deduplicated, ordered list of Teams message URLs in this ticket."""
    haystacks: list[str] = []
    ticket = ticket_blob.get("ticket") or {}
    if ticket.get("description"):
        haystacks.append(ticket["description"])
    for cm in ticket_blob.get("comments") or []:
        for field in ("body", "html_body", "plain_body"):
            v = cm.get(field)
            if v:
                haystacks.append(v)
    seen: list[str] = []
    for h in haystacks:
        for raw in TEAMS_URL_RE.findall(html.unescape(h)):
            url = raw.rstrip(".,;)]")  # trim trailing punctuation from prose
            if url not in seen:
                seen.append(url)
    return seen


def call_flow(flow_url: str, message_url: str) -> dict[str, Any]:
    try:
        resp = requests.post(
            flow_url,
            json={"message_url": message_url, "folder_name": ""},
            timeout=REQUEST_TIMEOUT,
        )
    except requests.RequestException as exc:
        return {"_error": "request_failed", "_detail": str(exc)}
    if resp.status_code >= 400:
        return {"_error": resp.status_code, "_text": resp.text[:300]}
    try:
        return resp.json()
    except ValueError:
        return {"_error": "non_json_response", "_text": resp.text[:300]}


def reset_output_dir() -> None:
    if TEAMS_DIR.exists():
        for f in TEAMS_DIR.glob("*.json"):
            f.unlink()
    TEAMS_DIR.mkdir(parents=True, exist_ok=True)


def main() -> int:
    flow_url = load_flow_url()

    if not TICKETS_DIR.exists():
        sys.stderr.write(
            f"{TICKETS_DIR.relative_to(REPO_ROOT)}/ not found. Run zd_pull.py first.\n"
        )
        return 1

    ticket_files = sorted(TICKETS_DIR.glob("*.json"))
    print(f"Scanning {len(ticket_files)} ticket file(s) for Teams URLs...")

    ticket_to_urls: dict[int, list[str]] = {}
    ticket_subjects: dict[int, str] = {}
    for fp in ticket_files:
        blob = json.loads(fp.read_text())
        urls = extract_teams_urls(blob)
        if urls:
            t = blob.get("ticket") or {}
            tid = t.get("id")
            if tid is not None:
                ticket_to_urls[tid] = urls
                ticket_subjects[tid] = t.get("subject") or "(no subject)"

    total_urls = sum(len(v) for v in ticket_to_urls.values())
    print(f"Found {total_urls} Teams URL(s) across {len(ticket_to_urls)} ticket(s).")

    if not total_urls:
        print("Nothing to fetch.")
        reset_output_dir()
        return 0

    reset_output_dir()

    total_calls = 0
    failed = 0
    failed_tids: list[int] = []
    for tid in sorted(ticket_to_urls):
        urls = ticket_to_urls[tid]
        threads: list[dict[str, Any]] = []
        ticket_had_error = False
        for url in urls:
            if total_calls > 0:
                time.sleep(SLEEP_BETWEEN_CALLS)
            total_calls += 1
            result = call_flow(flow_url, url)
            if "_error" in result:
                failed += 1
                ticket_had_error = True
                threads.append({"source_url": url, "error": result})
                print(f"  #{tid}  {url[:70]}  -> error {result.get('_error')}")
                continue
            msgs = result.get("messages") or []
            entry = msgs[0] if msgs else {}
            message = entry.get("message") or {}
            replies = entry.get("replies", []) or []
            threads.append({
                "source_url": url,
                "message": message,
                "replies": replies,
            })
            subject = message.get("subject") or "(no subject)"
            print(f"  #{tid}  {subject[:60]:60}  +{len(replies)} reply/replies")
        if ticket_had_error:
            failed_tids.append(tid)
        (TEAMS_DIR / f"{tid}.json").write_text(
            json.dumps(threads, indent=2, default=str)
        )

    print(
        f"\nWrote Teams threads for {len(ticket_to_urls)} ticket(s) to "
        f"{TEAMS_DIR.relative_to(REPO_ROOT)}/ ({total_calls} Flow calls"
        + (f", {failed} failed" if failed else "")
        + ")."
    )
    if failed_tids:
        print("Failed (post may be inaccessible / deleted / upstream error):")
        for tid in failed_tids:
            print(f"  #{tid}  {ticket_subjects.get(tid, '')[:70]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
