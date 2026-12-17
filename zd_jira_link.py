#!/usr/bin/env python3
"""Link an already-created Jira issue back to a Zendesk ticket.

Used by the c3code-jira skill after the issue is created through the
Atlassian MCP. Does the same post-create steps as zd_jira_create.py --confirm,
but for an existing key:

  1. Append the key to Zendesk custom field 21128838 (JIRA ID text field).
  2. Create the sidebar Jira-app link (POST /api/services/jira/links).
  3. Optionally (--attachments) download all ZD comment attachments and
     upload them to the Jira issue.

Never creates or edits the Jira issue itself.

Usage:
    python zd_jira_link.py 37844 PLAT-160531
    python zd_jira_link.py 37844 PLAT-160531 --attachments
    python zd_jira_link.py 37844 PLAT-160531 --no-jira-app-link
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

from zd_jira_create import (
    ATLASSIAN_BASE,
    JIRA_KEY_RE,
    collect_attachments,
    download_attachment,
    find_jira_keys,
    jira_session,
    link_jira_app,
    link_zendesk_field,
    load_atlassian_creds,
    load_ticket_blob,
    load_zendesk_creds,
    upload_attachments,
    zd_session,
)


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("ticket", type=int, help="Zendesk ticket id")
    p.add_argument("key", help="Existing Jira issue key, e.g. PLAT-160531")
    p.add_argument("--attachments", action="store_true", help="Also upload ZD attachments to Jira")
    p.add_argument("--no-field", action="store_true", help="Skip the JIRA ID custom field")
    p.add_argument("--no-jira-app-link", action="store_true", help="Skip the sidebar Jira app link")
    return p.parse_args()


def main() -> int:
    args = parse_args()
    key = args.key.strip().upper()
    if not JIRA_KEY_RE.match(key):
        sys.stderr.write(f"Not a Jira key: {args.key!r}\n")
        return 1

    blob = load_ticket_blob(args.ticket)
    if blob is None:
        sys.stderr.write(f"No local blob. Run: python zd_fetch.py {args.ticket}\n")
        return 1
    ticket = blob.get("ticket") or {}

    jira = jira_session(*load_atlassian_creds())
    got = jira.get(f"{ATLASSIAN_BASE}/rest/api/3/issue/{key}", params={"fields": "summary"}, timeout=30)
    if not got.ok:
        sys.stderr.write(f"Cannot read {key}: HTTP {got.status_code} {got.text[:200]}\n")
        return 1
    issue_id = got.json().get("id")
    print(f"{key}: {got.json()['fields'].get('summary')}")

    subdomain, zd_email, zd_token = load_zendesk_creds()
    zd = zd_session(zd_email, zd_token)
    site = f"https://{subdomain}.zendesk.com"

    failed = 0
    if not args.no_field:
        if link_zendesk_field(zd, f"{site}/api/v2", args.ticket, find_jira_keys(ticket), key):
            print(f"  Zendesk #{args.ticket}: JIRA ID field updated")
        else:
            failed += 1
    if not args.no_jira_app_link:
        if not link_jira_app(zd, site, args.ticket, str(issue_id), key):
            failed += 1
    if args.attachments:
        atts = collect_attachments(blob)
        with tempfile.TemporaryDirectory(prefix="zd_jira_att_") as tmp:
            files = [p for a in atts if (p := download_attachment(zd, a, Path(tmp))) is not None]
            uploaded = upload_attachments(jira, key, files)
        print(f"  Attachments: uploaded {len(uploaded)}/{len(atts)}")
        if len(uploaded) != len(atts):
            failed += 1
    print("Done." if not failed else f"Done with {failed} failure(s).")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
