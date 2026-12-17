#!/usr/bin/env python3
"""Create Jira issues from Zendesk tickets (batch draft → confirm).

Reads ticket blobs from, in order:
  data/fetch/<id>.json   (zd_fetch.py — any assignee)
  data/tickets/<id>.json (zd_pull.py — open, assigned to me)
  data/solved/<id>.json  (zd_pull_solved.py)

Defaults come from jira_create.json (project, parent epic, issue type,
priority map). CLI flags override the config.

Default mode prints a batch draft only. Pass --confirm to create issues,
upload attachments, and append the new key to Zendesk custom field
21128838.

Not part of ./zd_refresh.sh — ad-hoc / skill-driven.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import requests
from dotenv import load_dotenv


REPO_ROOT = Path(__file__).resolve().parent
DATA_DIR = REPO_ROOT / "data"
FETCH_DIR = DATA_DIR / "fetch"
TICKETS_DIR = DATA_DIR / "tickets"
SOLVED_DIR = DATA_DIR / "solved"
DEFAULT_CONFIG = REPO_ROOT / "jira_create.json"

ATLASSIAN_BASE = "https://c3energy.atlassian.net"
JIRA_CUSTOM_FIELD_ID = 21128838
JIRA_KEY_RE = re.compile(r"^[A-Z][A-Z0-9]+-\d+$")


def load_config(path: Path) -> dict[str, Any]:
    if not path.exists():
        sys.stderr.write(f"Config not found: {path}\n")
        sys.exit(1)
    return json.loads(path.read_text())


def load_atlassian_creds() -> tuple[str, str]:
    load_dotenv(REPO_ROOT / ".env")
    token = os.environ.get("ATLASSIAN_API_TOKEN")
    email = os.environ.get("ATLASSIAN_EMAIL") or os.environ.get("ZENDESK_EMAIL")
    if not token or not email:
        sys.stderr.write(
            "Need ATLASSIAN_API_TOKEN and ATLASSIAN_EMAIL (or ZENDESK_EMAIL).\n"
        )
        sys.exit(1)
    return email, token


def load_zendesk_creds() -> tuple[str, str, str]:
    load_dotenv(REPO_ROOT / ".env")
    subdomain = os.environ.get("ZENDESK_SUBDOMAIN")
    email = os.environ.get("ZENDESK_EMAIL")
    token = os.environ.get("ZENDESK_API_TOKEN")
    if not subdomain or not email or not token:
        sys.stderr.write(
            "Need ZENDESK_SUBDOMAIN, ZENDESK_EMAIL, ZENDESK_API_TOKEN.\n"
        )
        sys.exit(1)
    return subdomain, email, token


def jira_session(email: str, token: str) -> requests.Session:
    s = requests.Session()
    s.auth = (email, token)
    s.headers.update({"Accept": "application/json"})
    return s


def zd_session(email: str, token: str) -> requests.Session:
    s = requests.Session()
    s.auth = (f"{email}/token", token)
    s.headers.update({"Accept": "application/json"})
    return s


def load_ticket_blob(tid: int) -> dict[str, Any] | None:
    # Prefer explicit fetches (any assignee) over my open/solved queue.
    for directory in (FETCH_DIR, TICKETS_DIR, SOLVED_DIR):
        path = directory / f"{tid}.json"
        if path.exists():
            return json.loads(path.read_text())
    return None


def find_jira_keys(ticket: dict[str, Any]) -> list[str]:
    for cf in ticket.get("custom_fields") or []:
        if cf.get("id") != JIRA_CUSTOM_FIELD_ID:
            continue
        value = cf.get("value")
        if not isinstance(value, str) or not value.strip():
            return []
        seen: set[str] = set()
        keys: list[str] = []
        for part in re.split(r"[,\s]+", value.strip()):
            if JIRA_KEY_RE.match(part) and part not in seen:
                seen.add(part)
                keys.append(part)
        return keys
    return []


def collect_attachments(blob: dict[str, Any]) -> list[dict[str, Any]]:
    """Unique attachments across all comments, keyed by Zendesk attachment id."""
    seen: set[int] = set()
    out: list[dict[str, Any]] = []
    for comment in blob.get("comments") or []:
        for att in comment.get("attachments") or []:
            aid = att.get("id")
            if aid is None or aid in seen:
                continue
            if not att.get("content_url") or not att.get("file_name"):
                continue
            seen.add(aid)
            out.append(att)
    return out


def map_priority(zd_priority: str | None, cfg: dict[str, Any]) -> tuple[str, str]:
    """Return (P-label, jira_priority_id)."""
    raw = (zd_priority or "normal").lower()
    pmap: dict[str, str] = cfg.get("priority_map") or {}
    ids: dict[str, str] = cfg.get("priority_ids") or {}
    label = pmap.get(raw) or pmap.get("normal") or "P2"
    pid = ids.get(label)
    if not pid:
        sys.stderr.write(f"No priority_ids entry for {label!r} in config.\n")
        sys.exit(1)
    return label, pid


def text_to_adf(text: str) -> dict[str, Any]:
    """Convert plain Zendesk description text into a minimal ADF document."""
    cleaned = (text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not cleaned:
        cleaned = "(no description)"
    blocks: list[dict[str, Any]] = []
    for para in re.split(r"\n\s*\n", cleaned):
        lines = para.split("\n")
        # Keep single newlines as hard breaks inside one paragraph.
        content: list[dict[str, Any]] = []
        for i, line in enumerate(lines):
            if i:
                content.append({"type": "hardBreak"})
            if line:
                content.append({"type": "text", "text": line})
        if not content:
            content = [{"type": "text", "text": " "}]
        blocks.append({"type": "paragraph", "content": content})
    return {"type": "doc", "version": 1, "content": blocks}


def append_zd_link_adf(doc: dict[str, Any], tid: int) -> dict[str, Any]:
    url = f"https://c3energy.zendesk.com/agent/tickets/{tid}"
    extra = [
        {"type": "paragraph", "content": [{"type": "text", "text": "---"}]},
        {
            "type": "paragraph",
            "content": [
                {"type": "text", "text": "Zendesk: ", "marks": [{"type": "em"}]},
                {
                    "type": "text",
                    "text": f"#{tid}",
                    "marks": [{"type": "link", "attrs": {"href": url}}],
                },
            ],
        },
    ]
    content = list(doc.get("content") or [])
    content.extend(extra)
    return {"type": "doc", "version": 1, "content": content}


def build_summary(tid: int, subject: str) -> str:
    subject = (subject or "").strip() or "(no subject)"
    return f"[Zendesk {tid}] {subject}"


def build_draft(
    tid: int,
    blob: dict[str, Any],
    cfg: dict[str, Any],
) -> dict[str, Any]:
    ticket = blob.get("ticket") or {}
    subject = ticket.get("subject") or ""
    description = ticket.get("description") or ""
    zd_priority = ticket.get("priority")
    plabel, pid = map_priority(zd_priority, cfg)
    atts = collect_attachments(blob)
    existing = find_jira_keys(ticket)
    return {
        "tid": tid,
        "subject": subject,
        "summary": build_summary(tid, subject),
        "description": description,
        "zd_priority": zd_priority or "-",
        "jira_priority": plabel,
        "jira_priority_id": pid,
        "project": cfg["project"],
        "parent": cfg.get("parent") or "",
        "issue_type": cfg.get("issue_type") or "Bug",
        "labels": list(cfg.get("labels") or []),
        "attachments": atts,
        "existing_jira_keys": existing,
        "status": ticket.get("status") or "-",
    }


def print_batch(drafts: list[dict[str, Any]], cfg: dict[str, Any]) -> None:
    print("=== Jira create draft (batch) ===")
    print(
        f"Config: project={cfg['project']}  parent={cfg.get('parent') or '(none)'}  "
        f"type={cfg.get('issue_type') or 'Bug'}"
    )
    print(
        f"Link back to Zendesk field: {cfg.get('link_back_to_zendesk', True)}  "
        f"Jira app sidebar link: {cfg.get('link_jira_app', True)}  "
        f"Upload attachments: {cfg.get('upload_attachments', True)}"
    )
    print()
    for d in drafts:
        att_names = ", ".join(a["file_name"] for a in d["attachments"]) or "(none)"
        existing = ", ".join(d["existing_jira_keys"]) or "(none)"
        print(f"#{d['tid']}  [{d['zd_priority']}/{d['status']}] → {d['jira_priority']}")
        print(f"  Summary : {d['summary']}")
        print(f"  Project : {d['project']}  Parent: {d['parent'] or '(none)'}  Type: {d['issue_type']}")
        if d["labels"]:
            print(f"  Labels  : {', '.join(d['labels'])}")
        print(f"  Existing ZD Jira field: {existing}")
        print(f"  Attachments ({len(d['attachments'])}): {att_names}")
        desc_preview = (d["description"] or "").replace("\r\n", "\n").strip()
        if len(desc_preview) > 200:
            desc_preview = desc_preview[:200] + "…"
        print(f"  Description preview: {desc_preview or '(empty)'}")
        print()


def create_issue(
    session: requests.Session,
    draft: dict[str, Any],
) -> dict[str, Any]:
    fields: dict[str, Any] = {
        "project": {"key": draft["project"]},
        "issuetype": {"name": draft["issue_type"]},
        "summary": draft["summary"],
        "description": append_zd_link_adf(text_to_adf(draft["description"]), draft["tid"]),
        "priority": {"id": draft["jira_priority_id"]},
    }
    if draft.get("parent"):
        fields["parent"] = {"key": draft["parent"]}
    if draft.get("labels"):
        fields["labels"] = draft["labels"]

    resp = session.post(
        f"{ATLASSIAN_BASE}/rest/api/3/issue",
        json={"fields": fields},
        headers={"Content-Type": "application/json"},
        timeout=60,
    )
    if resp.status_code == 429:
        retry_after = int(resp.headers.get("Retry-After", "10"))
        time.sleep(retry_after)
        return create_issue(session, draft)
    if not resp.ok:
        return {"_error": resp.status_code, "_body": resp.text}
    return resp.json()


def download_attachment(
    zd: requests.Session, att: dict[str, Any], dest_dir: Path
) -> Path | None:
    """Download a Zendesk attachment to dest_dir.

    content_url returns binary; Zendesk responds 406 if Accept is
    application/json (the default on our JSON session).
    """
    url = att["content_url"]
    name = att["file_name"]
    # Sanitize filename lightly for local path safety.
    safe = re.sub(r"[^\w.\- ()\[\]]+", "_", name) or "attachment"
    path = dest_dir / safe
    # Avoid clobbering duplicates.
    if path.exists():
        path = dest_dir / f"{att.get('id', 'x')}_{safe}"
    while True:
        # Override session Accept — binary download, not JSON.
        resp = zd.get(
            url,
            headers={"Accept": "*/*"},
            timeout=120,
            allow_redirects=True,
        )
        if resp.status_code == 429:
            time.sleep(int(resp.headers.get("Retry-After", "10")))
            continue
        if not resp.ok:
            sys.stderr.write(
                f"  Failed to download {name}: HTTP {resp.status_code}\n"
            )
            return None
        if not resp.content:
            sys.stderr.write(f"  Failed to download {name}: empty body\n")
            return None
        path.write_bytes(resp.content)
        return path


def upload_attachments(
    jira: requests.Session,
    issue_key: str,
    files: list[Path],
) -> list[str]:
    """Upload local files to the Jira issue. Returns list of uploaded names."""
    uploaded: list[str] = []
    url = f"{ATLASSIAN_BASE}/rest/api/3/issue/{issue_key}/attachments"
    headers = {"X-Atlassian-Token": "no-check"}
    for path in files:
        while True:
            with path.open("rb") as fh:
                resp = jira.post(
                    url,
                    headers=headers,
                    files={"file": (path.name, fh)},
                    timeout=120,
                )
            if resp.status_code == 429:
                time.sleep(int(resp.headers.get("Retry-After", "10")))
                continue
            if not resp.ok:
                sys.stderr.write(
                    f"  Failed to upload {path.name}: HTTP {resp.status_code} "
                    f"{resp.text[:200]}\n"
                )
                break
            uploaded.append(path.name)
            break
    return uploaded


def link_zendesk_field(
    zd: requests.Session,
    api_base: str,
    tid: int,
    existing: list[str],
    new_key: str,
) -> bool:
    """Append new_key to Zendesk custom field 21128838 (title: JIRA ID).

    Verifies by re-reading the ticket so a silent no-op is not reported as OK.
    This is NOT the same as the sidebar Jira app "Link issue" button.
    """
    keys = list(existing)
    if new_key not in keys:
        keys.append(new_key)
    value = ", ".join(keys)
    resp = zd.put(
        f"{api_base}/tickets/{tid}.json",
        json={
            "ticket": {
                "custom_fields": [{"id": JIRA_CUSTOM_FIELD_ID, "value": value}]
            }
        },
        headers={"Content-Type": "application/json"},
        timeout=30,
    )
    if resp.status_code == 429:
        time.sleep(int(resp.headers.get("Retry-After", "10")))
        return link_zendesk_field(zd, api_base, tid, existing, new_key)
    if not resp.ok:
        sys.stderr.write(
            f"  Failed to update Zendesk #{tid} field {JIRA_CUSTOM_FIELD_ID}: "
            f"HTTP {resp.status_code} {resp.text[:200]}\n"
        )
        return False

    check = zd.get(f"{api_base}/tickets/{tid}.json", timeout=30)
    if not check.ok:
        sys.stderr.write(
            f"  Wrote JIRA ID but could not re-read ticket #{tid}: "
            f"HTTP {check.status_code}\n"
        )
        return False
    ticket = (check.json() or {}).get("ticket") or {}
    actual_keys = find_jira_keys(ticket)
    if new_key not in actual_keys:
        sys.stderr.write(
            f"  Zendesk #{tid} JIRA ID field did not retain {new_key}; "
            f"now={actual_keys!r}\n"
        )
        return False
    print(f"  Zendesk JIRA ID field now: {', '.join(actual_keys)}")
    return True


def link_jira_app(
    zd: requests.Session,
    site_base: str,
    tid: int,
    issue_id: str,
    issue_key: str,
) -> bool:
    """Create the sidebar Jira-app link (same as UI "Link issue").

    Uses POST /api/services/jira/links — the official Zendesk Support for Jira
    integration link, not the custom JIRA ID text field.
    """
    resp = zd.post(
        f"{site_base}/api/services/jira/links",
        json={
            "link": {
                "ticket_id": str(tid),
                "issue_id": str(issue_id),
                "issue_key": issue_key,
            }
        },
        headers={"Content-Type": "application/json"},
        timeout=30,
    )
    if resp.status_code == 429:
        time.sleep(int(resp.headers.get("Retry-After", "10")))
        return link_jira_app(zd, site_base, tid, issue_id, issue_key)
    if resp.status_code == 422 and "already exists" in (resp.text or "").lower():
        print(f"  Jira app link already exists for #{tid} ↔ {issue_key}")
        return True
    if not resp.ok:
        sys.stderr.write(
            f"  Failed to create Jira app link #{tid} ↔ {issue_key}: "
            f"HTTP {resp.status_code} {resp.text[:300]}\n"
        )
        return False

    check = zd.get(
        f"{site_base}/api/v2/jira/links",
        params={"filter[ticket_id]": tid},
        timeout=30,
    )
    if check.ok:
        links = (check.json() or {}).get("links") or []
        keys = [lnk.get("issue_key") for lnk in links]
        if issue_key in keys:
            print(f"  Jira app link OK: #{tid} ↔ {issue_key} (sidebar)")
            return True
        sys.stderr.write(
            f"  Jira app link POST succeeded but {issue_key} not in "
            f"ticket links: {keys!r}\n"
        )
        return False
    print(f"  Jira app link created for #{tid} ↔ {issue_key} (could not verify list)")
    return True


def run_create(
    drafts: list[dict[str, Any]],
    cfg: dict[str, Any],
) -> int:
    atlassian_email, atlassian_token = load_atlassian_creds()
    jira = jira_session(atlassian_email, atlassian_token)

    need_zd = (
        cfg.get("link_back_to_zendesk", True)
        or cfg.get("link_jira_app", True)
        or cfg.get("upload_attachments", True)
    )
    zd = None
    zd_api = ""
    zd_site = ""
    if need_zd:
        subdomain, zd_email, zd_token = load_zendesk_creds()
        zd = zd_session(zd_email, zd_token)
        zd_site = f"https://{subdomain}.zendesk.com"
        zd_api = f"{zd_site}/api/v2"

    ok = 0
    failed = 0
    for d in drafts:
        print(f"Creating for #{d['tid']} …")
        result = create_issue(jira, d)
        if "_error" in result:
            failed += 1
            print(f"  FAIL create: HTTP {result['_error']} {result.get('_body', '')[:300]}")
            continue
        key = result.get("key")
        issue_id = result.get("id")
        if not key:
            failed += 1
            print(f"  FAIL create: no key in response {result}")
            continue
        print(f"  Created {key}  https://c3energy.atlassian.net/browse/{key}")

        if cfg.get("upload_attachments", True) and d["attachments"] and zd is not None:
            with tempfile.TemporaryDirectory(prefix="zd_jira_att_") as tmp:
                tmp_path = Path(tmp)
                local_files: list[Path] = []
                for att in d["attachments"]:
                    path = download_attachment(zd, att, tmp_path)
                    if path is not None:
                        local_files.append(path)
                uploaded = upload_attachments(jira, key, local_files)
                print(
                    f"  Attachments: uploaded {len(uploaded)}/"
                    f"{len(d['attachments'])}"
                )

        if cfg.get("link_back_to_zendesk", True) and zd is not None:
            if link_zendesk_field(zd, zd_api, d["tid"], d["existing_jira_keys"], key):
                print(
                    f"  Linked on Zendesk #{d['tid']} "
                    f"(JIRA ID / field {JIRA_CUSTOM_FIELD_ID})"
                )
            else:
                print(
                    f"  WARN: Jira created but Zendesk JIRA ID field "
                    f"failed for #{d['tid']}"
                )

        if cfg.get("link_jira_app", True) and zd is not None:
            if not issue_id:
                got = jira.get(
                    f"{ATLASSIAN_BASE}/rest/api/3/issue/{key}",
                    params={"fields": "summary"},
                    timeout=30,
                )
                if got.ok:
                    issue_id = got.json().get("id")
            if not issue_id:
                print(
                    f"  WARN: no Jira issue id for {key}; "
                    f"cannot create sidebar app link"
                )
            elif not link_jira_app(zd, zd_site, d["tid"], str(issue_id), key):
                print(
                    f"  WARN: Jira created but sidebar app link "
                    f"failed for #{d['tid']}"
                )

        ok += 1
        time.sleep(0.3)

    print(f"\nDone: {ok} created, {failed} failed.")
    return 0 if failed == 0 else 1


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description=(
            "Draft (default) or create (--confirm) Jira issues from Zendesk tickets."
        )
    )
    p.add_argument(
        "tickets",
        nargs="+",
        type=int,
        help="Zendesk ticket id(s)",
    )
    p.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG,
        help=f"Config JSON (default: {DEFAULT_CONFIG.name})",
    )
    p.add_argument("--project", help="Override config project key")
    p.add_argument("--parent", help="Override config parent epic key (empty string clears)")
    p.add_argument("--issue-type", help="Override config issue type (default Bug)")
    p.add_argument(
        "--confirm",
        action="store_true",
        help="Actually create issues (default is draft-only batch)",
    )
    p.add_argument(
        "--no-link",
        action="store_true",
        help="Skip Zendesk JIRA ID field and sidebar Jira app link",
    )
    p.add_argument(
        "--no-jira-app-link",
        action="store_true",
        help="Skip sidebar Jira app link only (still write JIRA ID field)",
    )
    p.add_argument(
        "--no-attachments",
        action="store_true",
        help="Skip downloading/uploading attachments",
    )
    return p.parse_args()


def main() -> int:
    args = parse_args()
    cfg = load_config(args.config)

    if args.project:
        cfg["project"] = args.project
    if args.parent is not None:
        cfg["parent"] = args.parent
    if args.issue_type:
        cfg["issue_type"] = args.issue_type
    if args.no_link:
        cfg["link_back_to_zendesk"] = False
        cfg["link_jira_app"] = False
    if args.no_jira_app_link:
        cfg["link_jira_app"] = False
    if args.no_attachments:
        cfg["upload_attachments"] = False

    if not cfg.get("project"):
        sys.stderr.write("Config missing required 'project'.\n")
        return 1

    drafts: list[dict[str, Any]] = []
    missing: list[int] = []
    for tid in args.tickets:
        blob = load_ticket_blob(tid)
        if blob is None:
            missing.append(tid)
            continue
        drafts.append(build_draft(tid, blob, cfg))

    if missing:
        sys.stderr.write(
            "Missing local ticket data for: "
            + ", ".join(f"#{t}" for t in missing)
            + "\nRun: python zd_fetch.py "
            + " ".join(str(t) for t in missing)
            + "\n(or zd_pull.py / zd_pull_solved.py for your own queue).\n"
        )
        if not drafts:
            return 1

    print_batch(drafts, cfg)

    if not args.confirm:
        print(
            "Draft only. Re-run with the same ticket ids and --confirm to create.\n"
            "Example:\n"
            f"  python zd_jira_create.py {' '.join(str(d['tid']) for d in drafts)} --confirm"
        )
        return 0

    print("Creating (batch confirm)…\n")
    return run_create(drafts, cfg)


if __name__ == "__main__":
    sys.exit(main())
