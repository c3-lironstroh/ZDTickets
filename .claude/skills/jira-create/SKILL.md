---
name: jira-create
description: Create Jira issues from Zendesk tickets via zd_jira_create.py (batch draft, then --confirm). Default project BHSO / parent BHSO-2130 from jira_create.json. Use when Liron says "create BHSO tickets", "file Jira from ZD", "create Jira for these Zendesk tickets", or invokes /jira-create.
---

# Jira Create — Zendesk → Jira (batch)

When this skill is invoked, follow these steps. The user is Liron; his queue
lives in this repo (`/Users/lironstroh/github/ZDTickets`).

This skill **runs** `zd_jira_create.py`. Default is draft-only; creation
requires an explicit `--confirm` after Liron has reviewed the batch draft.

## 0. Get ticket IDs

If Liron did not give Zendesk ticket number(s), ask for them.

Local blob lookup order (first hit wins):
1. `data/fetch/<id>.json` — from `zd_fetch.py` (any assignee)
2. `data/tickets/<id>.json` — open queue (`zd_pull.py`, assigned to me)
3. `data/solved/<id>.json` — solved history (`zd_pull_solved.py`)

## 1. Ensure local ticket data

For each requested id, check the paths above.

- **If any are missing** (or Liron wants a fresh copy / tickets not assigned
  to him), run:
  ```bash
  python zd_fetch.py <id> [<id> ...]
  ```
  This writes `data/fetch/<id>.json` without wiping the daily queue. Prefer
  this over `./zd_refresh.sh` when the tickets are not in his assigned open
  queue.
- **If they are in his open queue and data is >24h old**, he may refresh with
  `./zd_refresh.sh`, or just re-fetch those ids with `zd_fetch.py`.
- Stop only on fetch/refresh failure.

## 2. Read / adjust config

Defaults live in **`jira_create.json`** at the repo root:

| Key | Default | Meaning |
| --- | ------- | ------- |
| `project` | `BHSO` | Jira project key (changeable) |
| `parent` | `BHSO-2130` | Parent epic (changeable; empty = no parent) |
| `issue_type` | `Bug` | Issue type name |
| `labels` | `["jira_escalated"]` | Labels on create |
| `priority_map` | urgent→P0, high→P1, normal→P2, low→P3 | ZD → Jira P-label |
| `priority_ids` | P0=`1` … P3=`4` | Site priority option ids |
| `link_back_to_zendesk` | `true` | Append new key to ZD field `21128838` (JIRA ID text field) |
| `link_jira_app` | `true` | Create sidebar "Link issue" via `/api/services/jira/links` |
| `upload_attachments` | `true` | Download ZD attachments → upload to Jira |

If Liron wants a different project or epic for this run, either:

- Edit `jira_create.json`, or
- Pass CLI overrides: `--project KEY --parent KEY` (use `--parent ""` to clear).

Confirm the effective project/parent with Liron before `--confirm` if they
differ from the usual BHSO / BHSO-2130 path.

## 3. Field mapping (fixed)

- **Summary:** `[Zendesk <id>] <ZD subject>`
- **Description:** Zendesk `description` (plain text → ADF), plus a Zendesk
  link footer
- **Priority:** per `priority_map` / `priority_ids` in config
- **Attachments:** all files on the ticket’s comments (download from ZD
  `content_url`, upload after create)
- **Zendesk link-back (two steps):**
  1. Append the new key to custom field **`21128838`** (JIRA ID text field)
  2. Create the **sidebar Jira app link** (`POST /api/services/jira/links`) —
     same as clicking **Link issue** in the agent UI. Without this, the JIRA
     panel still shows “There are no linked issues.”

## 4. Draft batch (always first)

From the repo root, with venv active. If the tickets are not already local
(or not assigned to Liron), fetch first:

```bash
cd /Users/lironstroh/github/ZDTickets
source .venv/bin/activate
python zd_fetch.py <id> [<id> ...]
python zd_jira_create.py <id> [<id> ...]
```

Optional overrides:

```bash
python zd_jira_create.py 37100 37101 --project BHSO --parent BHSO-2130
python zd_jira_create.py 37100 --no-attachments
python zd_jira_create.py 37100 --no-link
```

Show Liron the script’s batch draft output (summary, priority map, parent,
existing Jira keys on the ZD field, attachment names). **Do not create yet.**

## 5. Confirm with Liron

Ask Liron to approve the batch (or adjust project/parent/ticket list). Only
after he says to proceed, run with `--confirm`:

```bash
python zd_jira_create.py <id> [<id> ...] --confirm
```

Include the same `--project` / `--parent` / `--no-*` flags used in the draft.

## 6. Report results

For each ticket, report:

- New Jira key + browse URL (`https://c3energy.atlassian.net/browse/<KEY>`)
- Whether Zendesk field `21128838` was updated
- Attachment upload count (`uploaded N/M`)
- Any failures (create / upload / link)

## Important behaviors

- **Never pass `--confirm` until Liron has reviewed the draft and asked to create.**
- **Do not invent ticket content** — use local `data/tickets/` (or solved) blobs.
- **Do not wire this into `./zd_refresh.sh`** — ad-hoc only.
- If a ticket already has keys in field `21128838`, still create (unless Liron
  says skip); the new key is **appended**, not replaced.
- Auth: same `.env` as the rest of the project (`ATLASSIAN_*`, `ZENDESK_*`).
