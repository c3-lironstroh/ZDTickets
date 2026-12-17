#!/usr/bin/env python3
"""Pull all open Shell Zendesk tickets (any assignee) and draft the status email.

Writes:
  data/shell/<id>.json   — full blobs (does NOT touch data/tickets/)
  data/shell/open_index.json
  emails/shell-zendesk-update-YYYY-MM-DD.eml  — Outlook unsent draft
  emails/shell-zendesk-update-YYYY-MM-DD.md

Not part of ./zd_refresh.sh. Skill: shell-zd-email.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from pathlib import Path
from typing import Any, Iterator
from zoneinfo import ZoneInfo

import requests
from dotenv import load_dotenv


REPO_ROOT = Path(__file__).resolve().parent
DATA_DIR = REPO_ROOT / "data"
SHELL_DIR = DATA_DIR / "shell"
EMAILS_DIR = REPO_ROOT / "emails"

REQUIRED_ENV = ("ZENDESK_SUBDOMAIN", "ZENDESK_EMAIL", "ZENDESK_API_TOKEN")
JIRA_CUSTOM_FIELD_ID = 21128838
ORG_QUERY = 'organization:"Shell"'
TZ = ZoneInfo("Europe/London")
SOLVE_LOOKBACK_DAYS = 30
TEST_SUBJECT_RE = re.compile(r"\[TEST\b|please ignore", re.I)

JIRA_BROWSE = "https://c3energy.atlassian.net/browse"
DEFAULT_DASHBOARD_URL = (
    "https://c3energy.zendesk.com/explore/dashboard/"
    "A984CEBBB9889CEF505E94035FFE69C31B6E5C15C0A29EDF9BFABED0BB726041"
)
LINK_STYLE = "color:#548235;text-decoration:underline;"

TO_ADDRS = [
    "Ravi Khadka <Ravi.Khadka@c3.ai>",
    "Pasquale.Andriani@c3.ai",
    "Ebun.Adebiyi@c3.ai",
    "Niharika.Miryala@c3.ai",
]
CC_ADDRS = [
    "Gus.Rendle@c3.ai",
    "Tushar.Sharma@c3.ai",
    "Alex.Law@c3.ai",
    "ali.zahabi@c3.ai",
]

# Zendesk pending = waiting on requester (Shell). Everything else unsolved
# (open / new / hold) is listed for internal next steps.
PENDING_SHELL_STATUSES = {"pending"}
LIST_STATUSES = {"open", "new", "hold"}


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


def get_json(
    session: requests.Session, url: str, params: dict | None = None
) -> dict[str, Any]:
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
        for item in data.get(results_key, []):
            yield item
        next_url = data.get("next_page")
        next_params = None


def search_all(
    session: requests.Session, base: str, query: str
) -> list[dict[str, Any]]:
    params = {
        "query": query,
        "sort_by": "updated_at",
        "sort_order": "desc",
        "per_page": 100,
    }
    return list(paginate(session, f"{base}/search.json", params, "results"))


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


def jira_keys(ticket: dict[str, Any]) -> list[str]:
    raw = ""
    for cf in ticket.get("custom_fields") or []:
        if cf.get("id") == JIRA_CUSTOM_FIELD_ID:
            raw = cf.get("value") or ""
            break
    keys: list[str] = []
    for part in str(raw).replace(";", ",").split(","):
        key = part.strip()
        if key and re.fullmatch(r"[A-Z][A-Z0-9]+-\d+", key):
            keys.append(key)
    return keys


def ordinal_day(n: int) -> str:
    if 11 <= n % 100 <= 13:
        suf = "th"
    else:
        suf = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suf}"


def format_as_of(dt: datetime) -> str:
    local = dt.astimezone(TZ)
    return f"{local.strftime('%B')} {ordinal_day(local.day)}"


def parse_zd_dt(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def age_phrase(created: datetime, now: datetime) -> str:
    days = (now.date() - created.astimezone(TZ).date()).days
    if days <= 0:
        return "today"
    return f"{days} days ago"


def user_name(users: dict[int, dict], uid: int | None) -> str | None:
    if not uid:
        return None
    return (users.get(uid) or {}).get("name")


def reset_shell_dir() -> None:
    SHELL_DIR.mkdir(parents=True, exist_ok=True)
    for f in SHELL_DIR.glob("*.json"):
        f.unlink()


def pull_open(
    session: requests.Session, base: str
) -> list[dict[str, Any]]:
    query = f"type:ticket {ORG_QUERY} status<solved"
    hits = search_all(session, base, query)
    print(f"Open Shell tickets (any assignee): {len(hits)}")
    reset_shell_dir()
    blobs: list[dict[str, Any]] = []
    for i, hit in enumerate(hits, 1):
        tid = hit["id"]
        print(f"  [{i}/{len(hits)}] #{tid}")
        detail = fetch_ticket_detail(session, base, tid)
        comments = fetch_ticket_comments(session, base, tid)
        blob = build_blob(detail, comments)
        (SHELL_DIR / f"{tid}.json").write_text(
            json.dumps(blob, indent=2, default=str)
        )
        blobs.append(blob)
        time.sleep(0.2)
    return blobs


def load_open_from_disk() -> list[dict[str, Any]]:
    blobs: list[dict[str, Any]] = []
    for path in sorted(SHELL_DIR.glob("[0-9]*.json")):
        blobs.append(json.loads(path.read_text()))
    return blobs


def count_solved_last_n_days(
    session: requests.Session, base: str, now: datetime, days: int
) -> tuple[int, int]:
    """Return (substantive_count, raw_count) of Shell tickets solved/closed.

    Uses Search for candidates updated in the window, then ticket audits for
    the actual status→solved/closed timestamp.
    """
    start = now - timedelta(days=days)
    start_date = start.astimezone(TZ).date().isoformat()
    query = (
        f"type:ticket {ORG_QUERY} status:solved status:closed "
        f"updated>={start_date}"
    )
    candidates = search_all(session, base, query)
    print(f"Solved/closed candidates (updated>={start_date}): {len(candidates)}")
    raw = 0
    substantive = 0
    for t in candidates:
        audits = list(
            paginate(
                session,
                f"{base}/tickets/{t['id']}/audits.json",
                {"per_page": 100},
                "audits",
            )
        )
        solved_at: datetime | None = None
        for a in audits:
            at = parse_zd_dt(a["created_at"])
            for e in a.get("events") or []:
                if (
                    e.get("type") == "Change"
                    and e.get("field_name") == "status"
                    and e.get("value") in ("solved", "closed")
                ):
                    if at >= start and (solved_at is None or at > solved_at):
                        solved_at = at
        if solved_at is None:
            continue
        raw += 1
        subj = t.get("subject") or ""
        if not TEST_SUBJECT_RE.search(subj):
            substantive += 1
        time.sleep(0.05)
    return substantive, raw


def summaries(blobs: list[dict[str, Any]], subdomain: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for blob in blobs:
        t = blob.get("ticket") or {}
        users = {u["id"]: u for u in blob.get("users") or []}
        rows.append(
            {
                "id": t.get("id"),
                "subject": t.get("subject") or "(no subject)",
                "status": t.get("status"),
                "priority": t.get("priority"),
                "created_at": t.get("created_at"),
                "updated_at": t.get("updated_at"),
                "assignee_name": user_name(users, t.get("assignee_id")),
                "jira_keys": jira_keys(t),
                "url": f"https://{subdomain}.zendesk.com/agent/tickets/{t.get('id')}",
            }
        )
    return rows


def zd_url(subdomain: str, tid: int) -> str:
    return f"https://{subdomain}.zendesk.com/agent/tickets/{tid}"


def html_a(href: str, text: str) -> str:
    esc = (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )
    return f'<a href="{href}" style="{LINK_STYLE}">{esc}</a>'


def build_email(
    rows: list[dict[str, Any]],
    *,
    subdomain: str,
    now: datetime,
    solved_n: int,
    solved_raw: int,
    dashboard_url: str,
    dashboard_password: str | None,
) -> tuple[str, str]:
    pending = [r for r in rows if r["status"] in PENDING_SHELL_STATUSES]
    listed = [r for r in rows if r["status"] in LIST_STATUSES]
    listed.sort(key=lambda r: (r["created_at"] or "", r["id"] or 0))
    unsolved = len(rows)
    as_of = format_as_of(now)

    solved_line = f"{solved_n} tickets were solved in the last {SOLVE_LOOKBACK_DAYS} days."
    if solved_raw != solved_n:
        solved_line += (
            f" (Zendesk shows {solved_raw} in total, including test tickets.)"
        )

    def ticket_plain(r: dict[str, Any], idx: str) -> str:
        created = parse_zd_dt(r["created_at"])
        when = f"{format_as_of(created)} ( {age_phrase(created, now)})"
        lines = [
            f"   {idx}  {r['subject']} - the ticket was created on {when}."
        ]
        lines.append(f"      Zendesk: {r['url']}")
        for key in r["jira_keys"]:
            lines.append(f"      Jira: {key} {JIRA_BROWSE}/{key}")
        return "\n".join(lines)

    ticket_plain_block = "\n".join(
        ticket_plain(r, f"3.{i}") for i, r in enumerate(listed, 1)
    )

    pw_plain = f"\nPassword: {dashboard_password}" if dashboard_password else ""
    plain = f"""Hi Everyone,

As of {as_of}, Shell and C3 AI have made the following progress on Zendesk tickets.

1.  {solved_line}
2.  {unsolved} tickets remain unsolved.
    2.1  {len(listed)} tickets are open.
    2.2  {len(pending)} tickets are pending Shell's response.
3.  Can you please provide the next steps for the tickets below?
{ticket_plain_block}

Additional information can be found via Zendesk or the dashboard link below.
URL: {dashboard_url}{pw_plain}

Thank you,
"""

    def ticket_html(r: dict[str, Any], idx: str) -> str:
        created = parse_zd_dt(r["created_at"])
        when = f"{format_as_of(created)} ( {age_phrase(created, now)})"
        title = html_a(zd_url(subdomain, r["id"]), r["subject"])
        j = "".join(f" {html_a(f'{JIRA_BROWSE}/{k}', k)}" for k in r["jira_keys"])
        return (
            f'<p style="margin:0 0 0 36pt;">{idx}.&nbsp;&nbsp;'
            f"{title} - the ticket was created on {when}.{j}</p>"
        )

    ticket_html_block = "".join(
        ticket_html(r, f"3.{i}") for i, r in enumerate(listed, 1)
    )
    pw_html = (
        f'<p style="margin:0;">Password: {dashboard_password}</p>'
        if dashboard_password
        else ""
    )
    html = f"""<html>
<head><meta http-equiv="Content-Type" content="text/html; charset=utf-8"></head>
<body style="font-family:Calibri,sans-serif;font-size:11pt;color:#000000;">
<p style="margin:0 0 12pt 0;">Hi Everyone,</p>
<p style="margin:0 0 12pt 0;">As of {as_of}, Shell and C3 AI have made the following progress on Zendesk tickets.</p>
<p style="margin:0;">1.&nbsp;&nbsp;{solved_line}</p>
<p style="margin:0;">2.&nbsp;&nbsp;{unsolved} tickets remain unsolved.</p>
<p style="margin:0 0 0 36pt;">2.1&nbsp;&nbsp;{len(listed)} tickets are open.</p>
<p style="margin:0 0 0 36pt;">2.2&nbsp;&nbsp;{len(pending)} tickets are pending Shell&rsquo;s response.</p>
<p style="margin:0;">3.&nbsp;&nbsp;Can you please provide the next steps for the tickets below?</p>
{ticket_html_block}
<p style="margin:12pt 0 0 0;">Additional information can be found via Zendesk or the dashboard link below.</p>
<p style="margin:0;">URL:&nbsp;{html_a(dashboard_url, dashboard_url)}</p>
{pw_html}
<p style="margin:12pt 0 0 0;">Thank you,</p>
</body>
</html>
"""
    return plain, html


def write_outputs(
    rows: list[dict[str, Any]],
    plain: str,
    html: str,
    from_email: str,
    now: datetime,
) -> tuple[Path, Path]:
    EMAILS_DIR.mkdir(parents=True, exist_ok=True)
    day = now.astimezone(TZ).date().isoformat()
    eml_path = EMAILS_DIR / f"shell-zendesk-update-{day}.eml"
    md_path = EMAILS_DIR / f"shell-zendesk-update-{day}.md"

    msg = EmailMessage()
    msg["X-Unsent"] = "1"
    msg["From"] = f"Liron Stroh <{from_email}>"
    msg["To"] = ", ".join(TO_ADDRS)
    msg["Cc"] = ", ".join(CC_ADDRS)
    msg["Subject"] = "Shell Zendesk tickets update"
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid()
    msg.set_content(plain)
    msg.add_alternative(html, subtype="html")
    eml_path.write_bytes(msg.as_bytes())

    md_path.write_text(
        "# Shell Zendesk tickets update — "
        + day
        + "\n\n**Subject:** Shell Zendesk tickets update\n\n"
        + f"**To:** {'; '.join(TO_ADDRS)}\n\n"
        + f"**CC:** {'; '.join(CC_ADDRS)}\n\n"
        + f"Open in Outlook: `{eml_path.relative_to(REPO_ROOT)}`\n\n"
        + plain
    )
    (SHELL_DIR / "open_index.json").write_text(json.dumps(rows, indent=2, default=str))
    return eml_path, md_path


def open_in_outlook(path: Path) -> None:
    try:
        subprocess.run(
            ["open", "-a", "Microsoft Outlook", str(path)],
            check=False,
        )
    except OSError as e:
        sys.stderr.write(f"Could not open Outlook: {e}\n")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Draft the Shell Zendesk status email (all agents)."
    )
    parser.add_argument(
        "--pull",
        action="store_true",
        help="Fetch open Shell tickets into data/shell/ (does not wipe data/tickets/).",
    )
    parser.add_argument(
        "--open",
        action="store_true",
        help="Open the .eml in Microsoft Outlook (macOS).",
    )
    args = parser.parse_args()

    subdomain, email, token = load_creds()
    load_dotenv(REPO_ROOT / ".env")
    dashboard_url = os.environ.get("SHELL_ZD_DASHBOARD_URL") or DEFAULT_DASHBOARD_URL
    dashboard_password = os.environ.get("SHELL_ZD_DASHBOARD_PASSWORD") or None
    if not dashboard_password:
        sys.stderr.write(
            "Note: SHELL_ZD_DASHBOARD_PASSWORD unset — omitting Password line.\n"
        )

    base = f"https://{subdomain}.zendesk.com/api/v2"
    session = make_session(email, token)
    now = datetime.now(TZ)

    if args.pull:
        blobs = pull_open(session, base)
    else:
        blobs = load_open_from_disk()
        if not blobs:
            sys.stderr.write("No data/shell/<id>.json — re-run with --pull.\n")
            return 1
        print(f"Using {len(blobs)} blob(s) already in data/shell/")

    rows = summaries(blobs, subdomain)
    solved_n, solved_raw = count_solved_last_n_days(
        session, base, now, SOLVE_LOOKBACK_DAYS
    )
    print(f"Solved last {SOLVE_LOOKBACK_DAYS}d: {solved_n} substantive / {solved_raw} raw")

    pending = sum(1 for r in rows if r["status"] in PENDING_SHELL_STATUSES)
    listed = sum(1 for r in rows if r["status"] in LIST_STATUSES)
    print(f"Unsolved {len(rows)} · open/new/hold {listed} · pending Shell {pending}")

    plain, html = build_email(
        rows,
        subdomain=subdomain,
        now=now,
        solved_n=solved_n,
        solved_raw=solved_raw,
        dashboard_url=dashboard_url,
        dashboard_password=dashboard_password,
    )
    eml_path, md_path = write_outputs(rows, plain, html, email, now)
    print(f"Wrote {eml_path.relative_to(REPO_ROOT)}")
    print(f"Wrote {md_path.relative_to(REPO_ROOT)}")

    if args.open:
        open_in_outlook(eml_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
