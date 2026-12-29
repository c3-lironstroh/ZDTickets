# ZDTickets

Personal project to pull Zendesk tickets (+ linked Jira issues and Teams
threads) and discuss next steps with Claude.

## Goal
Give Claude up-to-date context on my open Zendesk tickets — including the
Jira issues and Teams threads they reference — so I can ask "what's the
status of my queue?" and "what should I do next on ticket X?" without
paging through three different tools.

## Stack
- Plain Python 3 CLI. No framework, no web server.
- Dependencies: `requests`, `python-dotenv`.
- This project intentionally does NOT follow the global C3 AI instructions —
  it is a standalone personal tool, not a C3 application. Ignore any
  global rules about C3 packages, c3-mcp-cli, npm/React, etc. for this repo.

## Auth
All credentials live in `.env` (gitignored). See `.env.example`.

For `zd_pull.py` (Zendesk):
- `ZENDESK_SUBDOMAIN` — e.g. `c3energy` for `c3energy.zendesk.com`.
- `ZENDESK_EMAIL`     — the email associated with the Zendesk API token.
- `ZENDESK_API_TOKEN` — the Zendesk API token.

For `zd_enrich.py` (Jira):
- `ATLASSIAN_API_TOKEN` — Atlassian API token, created at
  `https://id.atlassian.com/manage-profile/security/api-tokens`.
- `ATLASSIAN_EMAIL`     — Atlassian login email. **Optional**: falls back
  to `ZENDESK_EMAIL` when unset, which is the common case (same email for
  both systems).

Atlassian site is hardcoded to `c3energy.atlassian.net`.

For `zd_teams.py` (Teams threads):
- `TEAMS_FLOW_URL` — full HTTP-trigger URL of the Power Automate Flow
  that wraps the Microsoft Graph calls. The URL contains an embedded
  auth signature (`sig=...`), so it is effectively a secret. Copy from
  Power Automate; never commit.

## What we pull

### Zendesk (`zd_pull.py`)
- Scope: tickets assigned to me with `status<solved` (new / open / pending / hold).
- Per ticket: all core fields, custom fields, full comment thread (public AND
  private/internal), attachments metadata, and sideloaded users / groups /
  organizations.

### Jira (`zd_enrich.py`)
- Triggered by Zendesk custom field id `21128838`, which holds the linked Jira
  issue key (e.g. `CONED-1172`, `IO-9392`).
- Per issue: summary, status, priority, assignee, reporter, issuetype, labels,
  created/updated, description (ADF + rendered HTML via
  `expand=renderedFields`), and the full paginated comment thread (ADF +
  rendered HTML).
- Each Jira blob carries a `_zendesk_ticket_ids` list so you can join back
  to Zendesk without a separate index file.

### Teams (`zd_teams.py`)
- Triggered by `teams.microsoft.com/l/message/...` URLs found in the
  Zendesk ticket `description` or any comment body (HTML-unescape `&amp;`).
- For each unique URL on each ticket, POST to a Power Automate Flow
  (`TEAMS_FLOW_URL`) which calls Microsoft Graph and returns the parent
  message **plus all replies** on that thread.
- Per ticket: writes `data/teams/<ticket-id>.json` as a list, one entry
  per Teams URL referenced, shaped as
  `{source_url, message, replies}` (replies are an array, may be empty).
- The Flow request body is `{"message_url": <url>, "folder_name": ""}`.
  We always send empty `folder_name` (caller-set, but we have no
  downstream consumer for it).
- Calls are sequential with a 0.5s sleep between requests to be polite
  to the Flow and Graph throttles.

### Standalone Teams fetch (`teams_fetch.py`) — separate from daily flow

Ad-hoc fetch of a single Teams thread by URL. Uses the same read Flow
(`TEAMS_FLOW_URL`) as `zd_teams.py` but does **not** scan Zendesk tickets
or wipe `data/teams/`.

- Input: `--url` with a full `teams.microsoft.com/l/message/...` link.
- Output: markdown file (default `teams-<team>-<messageId>.md` at repo root)
  plus optional JSON sidecar at `data/teams/fetch/<messageId>.json`.
- Parent message + all replies, with sender, timestamp, body text, and
  attachment names when Graph returns them.

Usage:
```bash
source .venv/bin/activate
python teams_fetch.py --url "https://teams.microsoft.com/l/message/..."
python teams_fetch.py --url "..." -o my-thread.md
python teams_fetch.py --url "..." --no-json   # markdown only
```

## Storage
Latest-only JSON on disk, overwritten each run (no history):
- `data/tickets.json`       — array of all current open tickets (full blobs).
- `data/tickets/<id>.json`  — one full ticket blob.
- `data/fetch/<id>.json`    — tickets fetched by id via `zd_fetch.py` (any
  assignee; not wiped by daily refresh).
- `data/jira/<KEY>.json`    — one Jira issue blob per linked key.
- `data/teams/<id>.json`    — parent Teams messages referenced from ticket #id.
- `data/teams/fetch/<id>.json` — JSON sidecar from `teams_fetch.py` (optional).
- `data/audit/*.csv`        — output of `zd_priority_audit.py` (separate flow).
- `data/macros.json`        — all macros + actions (`zd_macros.py`).
- `data/macro_definitions.json` — optional action catalog (`zd_macros.py --definitions`).
- `macros.md`               — human-readable macro dump (`zd_macros.py`).
- `data/solved.json`        — output of `zd_pull_solved.py` (separate flow).
- `data/solved/<id>.json`   — one full solved-ticket blob.
- `data/snapshots/YYYY-MM-DD/` — dated queue index from each refresh
  (`manifest.json` + copy of `triage.md`). Kept 28 days; used by `zd_weekly.py`.
- `weekly.md`               — output of `zd_weekly.py` (weekly look-back).
- `data/actions/` — output of `zd_actions.py` (queue, status cards, seen/sent/skipped/drafts state).
- `data/activity/<sat>_to_<fri>/` — output of `zd_activity_pull.py` (events +
  touched ZD/Jira blobs for one Sat→Fri week).
- `activity-<sat>_to_<fri>.md` — timesheet report from `zd_activity.py`.

Each script wipes only its own output directory before writing, so stale
data does not linger. `data/` is gitignored.

## Usage
```bash
# one-time setup
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env  # then fill in real values

# every subsequent refresh — single-command shortcut (runs all five, stops on failure):
./zd_refresh.sh

# Or run the scripts individually:
source .venv/bin/activate
python zd_pull.py      # Zendesk
python zd_enrich.py    # Jira  (reads data/tickets.json; run after zd_pull.py)
python zd_teams.py     # Teams (reads data/tickets/*.json; run after zd_pull.py)
python zd_digest.py    # Triage flags + triage.md
python zd_snapshot.py  # Dated snapshot for weekly diffs (also run by zd_refresh.sh)

# Weekly look-back (closed work + queue diff + Cursor chat mentions):
python zd_pull_solved.py   # refresh solved history first (~weekly)
python zd_weekly.py        # writes weekly.md (default: last 7 days)
python zd_weekly.py --days 14
```

## Macros dump (`zd_macros.py`) — separate from daily flow

Ad-hoc pull of Zendesk macros with full definitions (`actions`). Not wired
into `zd_refresh.sh`. Uses Zendesk `GET /api/v2/macros` (same email/token
auth as `zd_pull.py`).

- **Default:** `access=account` (all shared + personal macros; needs admin).
  Writes `data/macros.json` (full blobs) and `macros.md` (summary + per-macro
  action list). Sideloads categories, permissions, usage, app_installation.
- **`--access shared|personal|agents`** — narrower filters (`agents` = admin).
- **`--active-only` / `--inactive-only`** — filter by active flag.
- **`--definitions`** — also write `data/macro_definitions.json` (catalog of
  allowed actions + values for this account).
- **`--attachments`** — fetch each macro's attachments into `_attachments`.
- **`--no-md`** — JSON only.

Usage:
```bash
source .venv/bin/activate
python zd_macros.py                         # all macros → data/macros.json + macros.md
python zd_macros.py --access shared         # shared only
python zd_macros.py --definitions           # + action catalog
python zd_macros.py --attachments           # + per-macro attachment metadata
```

## Priority audit (`zd_priority_audit.py`) — separate from daily flow

A standalone script for spot-checking how Zendesk priorities are being
assigned. Independent of the pull/enrich/teams/digest chain — uses only
Zendesk credentials.

**Default mode** (no flag):
- Pulls the last **50 urgent** and last **100 high** tickets across the
  whole org (any assignee, any status), sorted by `created_at desc`.
- Writes `data/audit/urgent_last_50.csv` and `data/audit/high_last_100.csv`.
- Each row includes the ticket `description` (customer's initial message)
  so you can spot-check whether the priority was deserved.

**`--history` mode** (optionally `--years N`, default 1):
- Walks the per-ticket audit log to find priority transitions of
  `urgent → high` that happened within the last N years.
- Candidate set: tickets currently at `priority=high`, `updated>now-Ny`.
- Writes `data/audit/priority_changes_urgent_to_high_last_{N}_year(s).csv`
  so different lookback windows don't overwrite each other.
- Known limits:
   - Zendesk Search caps at 1000 candidate results; longer windows make
     hitting the cap more likely. The script warns when it hits the cap.
   - Zendesk archives closed tickets after ~120 days; archived tickets
     are not returned by Search, so transitions on long-closed tickets
     will be missed regardless of `--years`.
- Typical useful max for `--years` is 4. Larger values run but are
  increasingly affected by the limits above.

Usage:
```bash
source .venv/bin/activate
python zd_priority_audit.py                       # 50 urgent + 100 high CSVs
python zd_priority_audit.py --history             # last 1 year of urgent→high
python zd_priority_audit.py --history --years 4   # last 4 years
```

## Jira create from Zendesk (`zd_jira_create.py`) — separate from daily flow

Ad-hoc script to file Jira issues from local Zendesk ticket blobs. Not wired
into `zd_refresh.sh`. Skill: `jira-create`.

- **Config:** `jira_create.json` — default `project` / `parent` / `issue_type`
  / priority map / whether to link back to Zendesk and upload attachments.
  CLI `--project` / `--parent` / `--issue-type` override the file.
- **Ticket data:** looks in `data/fetch/` (any assignee, via `zd_fetch.py`),
  then `data/tickets/`, then `data/solved/`.
- **Default mode:** print a batch draft only (summary, priority, parent,
  existing linked keys, attachment names).
- **`--confirm`:** create the issue(s), download all ZD comment attachments
  and upload them to Jira, append the new key to Zendesk custom field
  `21128838`, and create the sidebar Jira-app link (same as UI
  **Link issue** via `POST /api/services/jira/links`).
- **Summary:** `[Zendesk <id>] <subject>`
- **Priority:** Urgent→P0, High→P1, Normal→P2, Low→P3 (ids in config).

**`zd_fetch.py`** — pull specific ticket ids (any assignee) into
`data/fetch/<id>.json` without wiping the daily queue. Use before
`zd_jira_create.py` when the ticket is not assigned to you.

Usage:
```bash
source .venv/bin/activate
python zd_fetch.py 37100 38001                    # any assignee → data/fetch/
python zd_jira_create.py 37100 37101              # draft batch
python zd_jira_create.py 37100 37101 --confirm    # create + attach + link
python zd_jira_create.py 37100 --project BHSO --parent BHSO-2130 --confirm
```

## C3 Code Support → PLAT Jira (`c3code-jira` skill) — separate from daily flow

Draft-then-approve flow for filing `PLAT` bugs from **C3 Code Support**
Zendesk tickets (reference: ZD #37844 → `PLAT-160531`). Independent of
`jira-create` (BHSO) and `coe-escalate` (Shell).

- Reads the ticket + comments + attachments, flags **missing details** and
  **"might not be a bug"** cases, checks PLAT for duplicates, and shows the
  proposed Jira fields. Creates nothing until Liron approves.
- **`zd_attachments.py <id>`** — downloads ZD attachments to
  `data/attachments/<id>/`; extracts `.docx` text and embedded images
  (error screenshots are often pasted into a docx), prints txt/log/csv/json,
  and lists images to view. Stdlib only.
- **`zd_jira_link.py <zd-id> <KEY> [--attachments]`** — post-create step for an
  issue made through the Atlassian MCP: appends the key to ZD field
  `21128838`, creates the sidebar Jira-app link, optionally uploads ZD
  attachments to the Jira issue. Never creates/edits the Jira issue.
- Creation itself uses Atlassian MCP `createJiraIssue`. PLAT Bug required
  fields: Components, Affects Version (`customfield_13180`), Summary,
  Customers (`customfield_10033`, default N/A). Labels: `c3-code` (Jira labels can't have spaces). Assignee: Jing Wang (`61219c7a78fb33007751a3b5`). No parent epic is set.
- Priority: Urgent→P0, High→P1, Normal→P2, Low→P3 (ids 1–4).

```bash
source .venv/bin/activate
python zd_fetch.py 37844
python zd_attachments.py 37844
python zd_jira_link.py 37844 PLAT-160531 --attachments   # only after the issue exists
```

## Similarity analysis (`zd_pull_solved.py` + `zd_similar.py`) — separate from daily flow

Ad-hoc tools for finding repeating or near-duplicate tickets across your
solved history and current open queue. Not wired into `zd_refresh.sh`.

**`zd_pull_solved.py`** — pulls Zendesk tickets `assigned:me` with
`status:solved` or `status:closed` via Search, sorted by `updated_at desc`.
Writes `data/solved.json` and `data/solved/<id>.json` (same blob shape as
`zd_pull.py`). Wipes only its own dir. Same 120-day archive limit and
1000-result Search cap as `zd_priority_audit.py` — script warns on the cap.
To reach older history we'd need to switch to `/incremental/tickets.json`
(not implemented).

**`zd_similar.py`** — reads `data/tickets/*.json` (open) and
`data/solved/*.json` (solved), writes `similar.md` with three sections:
1. **Potential duplicates in current open queue** — groups of ≥2 currently-open
   tickets that look like the same issue (same normalized subject OR Jaccard
   ≥ 0.40). Consider merging or cross-linking.
2. **Recurring solved-ticket clusters** — groups of ≥2 solved tickets that
   share a normalized subject (bracket tags / Jira keys / INC IDs stripped)
   OR a token-bigram Jaccard ≥ 0.40.
3. **Per open ticket, top-3 nearest solved matches** — Jaccard ≥ 0.25, with
   the last public C3 comment on the solved ticket as a resolution hint.

No external APIs or new deps — stdlib only. Add an embedding signal later
if these two prove insufficient.

Usage:
```bash
source .venv/bin/activate
python zd_pull_solved.py     # pulls last ~120d of your solved tickets
python zd_similar.py         # reads open + solved, writes similar.md
```

## Activity / timesheets (`zd_activity_pull.py` + `zd_activity.py`) — separate from daily flow

Sat→Fri (Europe/London) activity report for timesheets and personal recap.
Not wired into `zd_refresh.sh`. Skill: `zd-activity`. Independent of
`zd-weekly` (which is queue look-back A/B/C).

- **Window:** Saturday 00:00 → Friday 23:59:59 Europe/London. Pass `--week last`
  (most recently completed week) or `--start YYYY-MM-DD` (must be a Saturday).
- **Zendesk:** comments authored by you (any assignee) + status → solved/closed
  by you (via ticket audits).
- **Jira (all projects):** created, commented (`commentedBy`), status changed,
  or resolution changed by you.
- **Client:** Zendesk organization when known (including via local open/solved
  blobs that link the Jira key); otherwise Jira project name.
- **Hours (heuristic):** per-ticket sessions with gap ≤ 45m, floor 15m, cap 120m;
  soft warn if a day > 9h; scale week to 40h if raw estimate exceeds 40h.
- **Disk-first:** reuses `data/tickets/`, `data/solved/`, `data/fetch/`, and
  `data/jira/` from daily refresh; API search still finds candidates, then
  only missing bodies are fetched. ZD solve audits and Jira changelogs are
  always API (not stored by `zd_refresh`).
- **Chats:** `zd_activity.py` scans **all** Cursor agent transcripts under
  `~/.cursor/projects/*/agent-transcripts/` and **all** Claude Code sessions
  under `~/.claude/projects/*/` for the week (`chats.json` + report section,
  with project label). Wall-clock only; not added to ticket hour totals.
- **Output:** `data/activity/<sat>_to_<fri>/` + `activity-<sat>_to_<fri>.md`
  (per-day tables, per-client per-day, per-client week totals). Weekend days
  included so on-call work is visible.

Usage:
```bash
source .venv/bin/activate
python zd_activity.py --week last --pull
python zd_activity.py --start 2026-07-19 --pull   # Sat → Fri 2026-07-25
```

## Shell status email (`zd_shell_email.py`) — separate from daily flow

Ad-hoc org-wide Shell Zendesk status email (all agents). Skill: `shell-zd-email`.
Does **not** wipe `data/tickets/`. Writes `data/shell/` plus an Outlook unsent
`.eml` under `emails/` (gitignored). Dashboard password from
`SHELL_ZD_DASHBOARD_PASSWORD` in `.env`.

```bash
source .venv/bin/activate
python zd_shell_email.py --pull --open
```

## Claude Code skills

Project-local skills under `.claude/skills/` wrap the daily flow:

- **`zd-status`** — quick brief (≤200 words). Checks data freshness, runs
  `./zd_refresh.sh` if stale, otherwise reads `triage.md` and surfaces flag
  counts + top 3 actions. Ends with a conversational "where to dig in?" prompt.
- **`zd-status-full`** — same freshness check, then a full per-priority
  walkthrough (Urgent → High → Normal/Low) with closure-ready and
  awaiting-ack sections at the top. Same conversational ending.
- **`zd-weekly`** — weekly look-back: (A) recently closed/solved tickets,
  (B) open-queue changes vs prior snapshots, (C) ticket IDs discussed in
  Cursor agent transcripts. Runs refresh/solved-pull as needed; writes
  `weekly.md`.
- **`zd-activity`** — Sat→Fri timesheet / activity report (ZD comments+solves,
  Jira create/comment/status, estimated hours, per-day and per-client). Asks
  which week if unclear; runs `zd_activity.py --pull`.

- **`coe-escalate`** — drafts a CoE Teams channel post (and, if needed, an
  internal Jira ticket) from a Zendesk ticket, following the customer's CoE
  runbook. Shell-only for now (CV → parent SHEL-4282; CE → parent SHEL-3835),
  structured to extend to other CoEs. Detects CV vs CE from the ticket,
  reuses an already-linked `SHEL-` Jira when present, maps ZD priority to
  Jira (Urgent→P0, High→P1, Normal→P3, Low→P4), and lists ticket attachments
  to re-attach. Drafts only — Liron files the Jira and posts to Teams.

- **`shell-zd-email`** — org-wide Shell Zendesk status email (any assignee).
  Runs `zd_shell_email.py --pull --open`: open Shell tickets → `data/shell/`,
  solved-last-30d count, Outlook `.eml` draft. Lists open/new/hold; pending
  Shell tickets are counted but omitted from the next-steps list. Drafts
  only — Liron sends from Outlook.

- **`jira-create`** — creates real Jira issues from Zendesk tickets via
  `zd_jira_create.py`. Defaults in `jira_create.json` (project `BHSO`,
  parent `BHSO-2130`, type `Bug`). Batch draft first; `--confirm` to create,
  upload all ZD attachments, and append the new key to Zendesk field
  `21128838` **and** create the sidebar Jira-app link (same as UI
  "Link issue"). Priority map: Urgent→P0, High→P1, Normal→P2, Low→P3.
  Title: `[Zendesk ####] <subject>`. For tickets not assigned to Liron,
  run `zd_fetch.py` first (`data/fetch/`).

- **`c3code-jira`** — drafts a `PLAT` Jira bug from a C3 Code Support
  Zendesk ticket (reads attachments incl. docx screenshots; flags missing
  details and not-a-bug cases; checks duplicates). Creates only after Liron
  approves, via Atlassian MCP, then `zd_jira_link.py` links it back to
  Zendesk and uploads attachments.

Both `zd-status` skills and `zd-weekly` may run the pull scripts on Liron's
behalf when data is stale; `zd-activity` may run `zd_activity.py --pull`;
`coe-escalate` runs refresh when needed but still drafts only — Liron
files/posts. `shell-zd-email` may run `zd_shell_email.py --pull` and still
drafts only — Liron sends from Outlook. `jira-create` may run the create
script after Liron approves the batch draft.

## Personal metrics (Show / TTR)

AI-assisted TTR improvement snapshot (May–Jul 2026 vs Feb–Apr, methodology,
caveats, draft copy): `docs/ttr-ai-improvement.md`. Cursor rule
`.cursor/rules/ttr-ai-improvement.mdc` points agents at that file for Show /
performance narratives. Refresh numbers from Zendesk metrics before inventing
new claims.

## ZD actions queue + approval UI (`zd_actions.py`, `zd_ui.py`) — separate from daily flow

Skill: `zd-actions`. Reads the local blobs from the daily refresh. Nothing is
sent unless Liron approves that exact item.

- **Jira follow-up:** linked Jira not Done, no Jira update for 3+ days → Jira comment asking for a status update or ETA. Cooldown 3 days per key. The assignee is tagged as a real Jira @-mention (`Hi @Name,`); unassigned issues get `Hi team,` and an "Unassigned" badge. In the UI, a "Tag someone" box searches people who can see the issue (`GET /api/jira-users`, Jira `user/viewissue/search`). A tag only counts while its `@Name` stays in the text.
- **ZD pending nudge:** ZD `pending`, customer has not replied, our last public reply 3+ days ago → public follow-up, status stays pending.
- **ZD pending close:** ZD `pending` more than 7 days since it started waiting, our last reply at least 1 day ago, customer has not replied → public close note + status `solved`. Zendesk cannot set `closed` through the API, so solved is the closest equivalent.
- **New activity:** per ticket, anything new in ZD, Jira or Teams since Liron last marked it seen (`data/actions/seen.json`), with a suggested next step. The first run baselines all tickets so nothing shows as new. Comments Liron wrote himself (ZD, Jira or Teams, from this tool or the apps) are ignored, so a ticket with only his own updates drops out of Needs attention; updates from anyone else always show. Identity is matched offline (email in `.env` against the ZD users and Jira comment authors, name for Teams); if it cannot be matched nothing is hidden. Jira status changes always show, since the blob does not say who made them.
- **Jira follow-up templates:** the Jira draft comes from a template, not fixed wording. Shipped set: `short` (default, "following up on this issue"), `blocked`, `customer_waiting`, `detailed` (the old long wording). Placeholders: `{assignee_tag}` (`@Name` or `team`), `{key}`, `{tid}`, `{org}`, `{days}`, `{requester}`; unknown braces are sent as typed. Each Jira key prefix (IO, SO, SHEL, ...) has a default template, a recommended list (shown first, starred, on the card) and quick-tag people chips; `*` is the fallback. The card has a template dropdown (re-renders the draft, asks before replacing hand edits) and `+ Name` chips. Everything is editable in the UI **Settings** tab. Templates apply to Jira only; ZD messages keep fixed wording from `zd_actions.json`.
- Config: `zd_actions.json` (thresholds, ZD templates, shipped Jira templates and project defaults; no personal data). Settings-tab edits go to `data/actions/prefs.json` (people's account ids) and are merged over it.
- Storage: `data/actions/` (`queue.json`, `cards.json`, `status/<id>.md`, `seen.json`, `sent.json`, `skipped.json`, `drafts.json`, `prefs.json`). Gitignored with `data/`.

```bash
source .venv/bin/activate
python zd_actions.py plan                  # queue (no network)
python zd_actions.py status                # cards + new activity (no network)
python zd_actions.py send <action-id> --dry-run   # show the exact request
python zd_actions.py send <action-id>      # the only write path; re-checks live ticket first
python zd_ui.py --open                     # http://127.0.0.1:8765 (approval UI)
```

The UI Status tab is grouped by org with an A-Z / Z-A sort (remembered in the browser).

The UI **Refresh data** button runs `zd_refresh.sh` (plus the plan and status rebuilds) in a background thread on the server, so the page never blocks. A progress panel under the tabs shows the current step, a bar, step timings, elapsed time and the live output line (`GET /api/refresh-status`, polled every second; it survives a page reload). A failure keeps the panel open with the failing step and the last output. Only one refresh can run at a time; it times out after 30 minutes.

`send` refuses if the Zendesk ticket or Jira issue changed since the plan (run refresh, then plan). The UI binds to 127.0.0.1 only and needs a per-launch token and a localhost Host header on every write.

## Roadmap
1. [done] Pull open tickets assigned to me → JSON on disk (`zd_pull.py`).
2. [done] Enrich with linked Jira issues (`zd_enrich.py`).
3. [done] Enrich with Teams threads — parent + all replies (`zd_teams.py`,
   via a Power Automate Flow).
4. [done] Triage digest (`zd_digest.py` → `triage.md`) and Claude skills
   (`zd-status`, `zd-status-full`) for the briefing.
5. [done, phase 1] CoE escalation drafts (`coe-escalate` skill): Teams post +
   Jira draft from a ZD ticket, Shell-only, extensible to other CoEs.
5b. [done] Ad-hoc Jira create from Zendesk (`zd_jira_create.py` + `zd_fetch.py`
   + `jira-create` skill). Porting brief for a C3 AI app:
   `docs/zendesk-to-jira-create-for-c3.md`.
6. (Phase 2 — `coe-escalate` automation) Auto-file the Jira and auto-post to
   Teams instead of drafting. Readiness:
   - **Jira auto-create (~80% ready):** have Atlassian token in `.env`, site
     `c3energy.atlassian.net` (cloudId `d5fcd4ce-4a08-4ae0-8a83-234042f56a24`),
     project `SHEL`, type `Bug`, parent epics (CV `SHEL-4282` / CE `SHEL-3835`),
     label `jira_escalated`, reporter accountId `642475989d2bc6c90a8c6a79`.
     POST `/rest/api/3/issue` (description must be ADF). Gaps: real SHEL priority
     option IDs for P0/P1/P3/P4 (fetch via createmeta); attachments need the file
     bytes (download from ZD `content_url` — `zd_pull.py` keeps metadata only) and
     a 2-step upload to `/issue/{key}/attachments`.
   - **Teams auto-post (needs setup):** target = Shell Platform team, "Customer
     issues" channel (`groupId=3c4a8a96-f11a-4cdf-8f54-79da38066963`, thread
     `19:7f1d28da1ff847609a26f5718d98e2e8@thread.tacv2`, from the read Flow data).
     Gaps: (a) a NEW Power Automate Flow that POSTS a channelMessage — current
     `TEAMS_FLOW_URL` only reads; add e.g. `TEAMS_POST_FLOW_URL` to `.env`;
     (b) CoE members' AAD user IDs for Graph @mentions; (c) attachment upload
     (file → channel SharePoint → reference).
7. [done, phase 1] snapshot diffing: `zd_snapshot.py` on each refresh +
   `zd_weekly.py` for A/B/C weekly look-back. Full ticket-blob history still
   not kept — only compact daily manifests.
7b. [done, phase 1] Sat→Fri activity / timesheets (`zd_activity_pull.py` +
   `zd_activity.py` + `zd-activity` skill): ZD comments+solves, Jira
   create/comment/status, session-based hour estimates, per-day + per-client.
8. (Maybe) post replies / internal notes back to Zendesk.

## Conventions
- Never commit `.env` or anything under `data/`.
- One script per top-level verb (`zd_pull.py`, `zd_enrich.py`, later
  `zd_discuss.py`, etc.).
- Each script wipes only its own output directory; never touch another
  script's data.
- Keep it boring Python: stdlib + `requests` + `python-dotenv`. No frameworks,
  no ORM, no async unless we actually need it.
