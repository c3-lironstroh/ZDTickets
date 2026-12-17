#!/usr/bin/env python3
"""Pull Zendesk macros (full definitions) into data/macros.json + macros.md.

Separate from ./zd_refresh.sh. Uses Zendesk List Macros:
  GET /api/v2/macros?access=account

Admins get every shared + personal macro on the account. Each macro blob
includes the full `actions` array (the definition). Optional:
  --definitions  also write data/macro_definitions.json (action catalog)
  --attachments  fetch GET /macros/{id}/attachments into each blob

Wipes/overwrites only its own outputs (data/macros.json, macros.md, and
optionally data/macro_definitions.json). Never touches other data/.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

import requests
from dotenv import load_dotenv


REPO_ROOT = Path(__file__).resolve().parent
DATA_DIR = REPO_ROOT / "data"
MACROS_JSON = DATA_DIR / "macros.json"
DEFINITIONS_JSON = DATA_DIR / "macro_definitions.json"
MACROS_MD = REPO_ROOT / "macros.md"

REQUIRED_ENV = ("ZENDESK_SUBDOMAIN", "ZENDESK_EMAIL", "ZENDESK_API_TOKEN")

DEFAULT_INCLUDE = "app_installation,categories,permissions,usage_1h,usage_24h,usage_7d,usage_30d"
ACCESS_CHOICES = ("account", "shared", "personal", "agents")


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
        if resp.status_code == 403:
            sys.stderr.write(
                "403 Forbidden — need admin for access=account/agents, "
                "or try --access shared|personal.\n"
            )
            sys.exit(3)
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
    page = 0
    while next_url:
        page += 1
        data = get_json(session, next_url, next_params)
        items = data.get(results_key, [])
        sys.stderr.write(f"  page {page}: {len(items)} macros\n")
        for item in items:
            yield item
        next_url = data.get("next_page")
        next_params = None


def fetch_attachments(
    session: requests.Session, base: str, macro_id: int
) -> list[dict[str, Any]]:
    data = get_json(session, f"{base}/macros/{macro_id}/attachments.json")
    return data.get("macro_attachments") or data.get("attachments") or []


def format_action(action: dict[str, Any]) -> str:
    field = action.get("field", "?")
    value = action.get("value", "")
    if isinstance(value, list):
        value_s = " | ".join(str(v) for v in value)
    elif isinstance(value, bool):
        value_s = "true" if value else "false"
    else:
        value_s = str(value)
    # Collapse long comment bodies for the markdown summary.
    if field in ("comment_value", "comment_value_html", "subject") and len(value_s) > 200:
        value_s = value_s[:200].rstrip() + "…"
    value_s = value_s.replace("\n", "\\n")
    return f"`{field}` → {value_s}"


def format_restriction(restriction: Any) -> str:
    if restriction is None:
        return "all agents"
    if not restriction:
        return "restricted (empty object)"
    rtype = restriction.get("type", "?")
    rid = restriction.get("id", "?")
    ids = restriction.get("ids")
    if ids:
        return f"{rtype} ids={ids}"
    return f"{rtype} id={rid}"


def write_markdown(macros: list[dict[str, Any]], access: str, pulled_at: str) -> None:
    active_n = sum(1 for m in macros if m.get("active"))
    inactive_n = len(macros) - active_n
    lines: list[str] = [
        "# Zendesk macros",
        "",
        f"Pulled: {pulled_at}  ",
        f"Filter: `access={access}`  ",
        f"Total: **{len(macros)}** ({active_n} active, {inactive_n} inactive)",
        "",
        "| # | ID | Title | Active | Restriction | Actions | Usage 30d |",
        "|---|----|-------|--------|-------------|---------|-----------|",
    ]
    for i, m in enumerate(macros, 1):
        title = (m.get("title") or "").replace("|", "\\|")
        active = "yes" if m.get("active") else "no"
        restriction = format_restriction(m.get("restriction")).replace("|", "\\|")
        n_actions = len(m.get("actions") or [])
        usage = m.get("usage_30d", "")
        lines.append(
            f"| {i} | {m.get('id')} | {title} | {active} | {restriction} "
            f"| {n_actions} | {usage} |"
        )

    lines.extend(["", "---", "", "## Definitions", ""])
    for m in macros:
        title = m.get("title") or "(untitled)"
        mid = m.get("id")
        active = "active" if m.get("active") else "inactive"
        lines.append(f"### [{mid}] {title}")
        lines.append("")
        lines.append(f"- Status: `{active}`")
        lines.append(f"- Restriction: {format_restriction(m.get('restriction'))}")
        if m.get("description"):
            desc = str(m["description"]).replace("\n", " ")
            lines.append(f"- Description: {desc}")
        cats = m.get("categories")
        if cats:
            lines.append(f"- Categories: {', '.join(str(c) for c in cats)}")
        usage_bits = []
        for key, label in (
            ("usage_1h", "1h"),
            ("usage_24h", "24h"),
            ("usage_7d", "7d"),
            ("usage_30d", "30d"),
        ):
            if key in m and m[key] is not None:
                usage_bits.append(f"{label}={m[key]}")
        if usage_bits:
            lines.append(f"- Usage: {', '.join(usage_bits)}")
        if m.get("created_at") or m.get("updated_at"):
            lines.append(
                f"- Created: {m.get('created_at') or '—'} · "
                f"Updated: {m.get('updated_at') or '—'}"
            )
        actions = m.get("actions") or []
        if not actions:
            lines.append("- Actions: *(none)*")
        else:
            lines.append("- Actions:")
            for a in actions:
                lines.append(f"  - {format_action(a)}")
        atts = m.get("_attachments") or []
        if atts:
            lines.append("- Attachments:")
            for a in atts:
                name = a.get("filename") or a.get("content_url") or a.get("id")
                lines.append(f"  - {name}")
        lines.append("")

    MACROS_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Pull Zendesk macros (full definitions) to data/macros.json + macros.md"
    )
    p.add_argument(
        "--access",
        choices=ACCESS_CHOICES,
        default="account",
        help="Macro access filter (default: account — all macros; needs admin)",
    )
    p.add_argument(
        "--active-only",
        action="store_true",
        help="Only active macros (API active=true)",
    )
    p.add_argument(
        "--inactive-only",
        action="store_true",
        help="Only inactive macros (API active=false)",
    )
    p.add_argument(
        "--include",
        default=DEFAULT_INCLUDE,
        help=f"Comma-separated sideloads (default: {DEFAULT_INCLUDE})",
    )
    p.add_argument(
        "--definitions",
        action="store_true",
        help="Also write data/macro_definitions.json (action catalog for this account)",
    )
    p.add_argument(
        "--attachments",
        action="store_true",
        help="Fetch attachments for each macro into _attachments on each blob",
    )
    p.add_argument(
        "--no-md",
        action="store_true",
        help="Skip writing macros.md (JSON only)",
    )
    return p.parse_args()


def main() -> None:
    args = parse_args()
    if args.active_only and args.inactive_only:
        sys.stderr.write("Use only one of --active-only / --inactive-only.\n")
        sys.exit(1)

    subdomain, email, token = load_creds()
    session = make_session(email, token)
    base = f"https://{subdomain}.zendesk.com/api/v2"

    params: dict[str, Any] = {
        "access": args.access,
        "include": args.include,
        "per_page": 100,
    }
    if args.active_only:
        params["active"] = "true"
    elif args.inactive_only:
        params["active"] = "false"

    sys.stderr.write(f"Fetching macros (access={args.access})…\n")
    macros = list(
        paginate(session, f"{base}/macros.json", params, results_key="macros")
    )
    # Stable sort: active first, then title.
    macros.sort(key=lambda m: (not bool(m.get("active")), (m.get("title") or "").lower()))

    if args.attachments:
        sys.stderr.write(f"Fetching attachments for {len(macros)} macros…\n")
        for i, m in enumerate(macros, 1):
            mid = m.get("id")
            if mid is None:
                continue
            try:
                m["_attachments"] = fetch_attachments(session, base, int(mid))
            except requests.HTTPError as exc:
                sys.stderr.write(f"  warn: attachments for {mid}: {exc}\n")
                m["_attachments"] = []
            if i % 25 == 0 or i == len(macros):
                sys.stderr.write(f"  attachments {i}/{len(macros)}\n")
            time.sleep(0.05)

    pulled_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    payload = {
        "_pulled_at": pulled_at,
        "_access": args.access,
        "_count": len(macros),
        "macros": macros,
    }

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    MACROS_JSON.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    sys.stderr.write(f"Wrote {MACROS_JSON} ({len(macros)} macros)\n")

    if not args.no_md:
        write_markdown(macros, args.access, pulled_at)
        sys.stderr.write(f"Wrote {MACROS_MD}\n")

    if args.definitions:
        sys.stderr.write("Fetching macro action definitions…\n")
        defs = get_json(session, f"{base}/macros/definitions.json")
        defs["_pulled_at"] = pulled_at
        DEFINITIONS_JSON.write_text(json.dumps(defs, indent=2) + "\n", encoding="utf-8")
        sys.stderr.write(f"Wrote {DEFINITIONS_JSON}\n")


if __name__ == "__main__":
    main()
