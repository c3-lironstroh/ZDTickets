---
name: coe-escalate
description: Draft a CoE Teams channel post (and, if needed, an internal Jira ticket) from a Zendesk ticket, following the customer's CoE runbook. Currently supports the Shell CoE (CV/CE). Use when Liron says "escalate ZD #### to the CoE", "draft a Teams post for ticket ####", "post this to the Shell channel", "create a CoE Jira for this", or invokes /coe-escalate. Drafts only — Liron creates the Jira and posts to Teams himself.
---

# CoE Escalate — Teams post + Jira draft from a Zendesk ticket

When this skill is invoked, follow these steps. The user is Liron; his queue lives in this
repo (`/Users/lironstroh/github/ZDTickets`). This skill produces **drafts only** — Liron
files the Jira and posts to Teams manually. Never call Jira or Teams APIs.

Currently only the **Shell** CoE is supported (rules below). The structure is meant to be
extended to other CoEs later; if asked about a non-Shell ticket, say Shell is the only CoE
wired up so far and stop.

## 0. Get the ticket ID

If Liron didn't give a ZD ticket number, ask for one. Everything keys off `data/tickets/<id>.json`.

## 1. Check data freshness

Look at the modification time of `data/tickets/<id>.json`.

- **If it doesn't exist**, run `./zd_refresh.sh` (pull + enrich + teams), then continue. Stop only on failure.

- **If it's >24h old**, note the age and run refresh unless Liron prefers stale data for this draft.

## 2. Read context

From `data/tickets/<id>.json`:
- `ticket.id`, `ticket.subject`, `ticket.description`, `ticket.priority`
  (`urgent`/`high`/`normal`/`low`), `ticket.status`, `ticket.tags`.
- `ticket.custom_fields` → field id **`21128838`** holds linked issue keys,
  comma-separated (e.g. `"EXC-37219, SHEL-5827"`). Parse all keys.
- Attachments live on **`comments[].attachments[]`** (`file_name`, `content_url`).
  Collect the unique set across all comments.
- Org name from sideloaded `organizations[].name`.

Also read, if present:
- `data/jira/<KEY>.json` for any linked key (note: `zd_enrich.py` only pulls the **first**
  key — see `feedback_multi_jira_ticket`; read the custom field directly for the full list).
- `data/teams/<id>.json` for any existing Teams thread context.
- For a standalone Teams URL (not yet on the ticket), run
  `python teams_fetch.py --url "<url>"` and read the resulting markdown/JSON.

## 3. Confirm CoE = Shell or Baker Hughes

Check `organizations[].name`:
- `"Shell"` → use the **Shell runbook rules** (step 4, CV/CE).
- `"Baker Hughes"` → use the **Baker Hughes runbook rules** (below, "### Baker Hughes runbook
  rules"). Steps 5–7 are replaced by that block for BH tickets.
- Anything else → say only the Shell and Baker Hughes CoEs are supported right now and stop.

## 4. Determine CV vs CE

This drives the parent epic and who gets tagged. Decide from, in order:
1. **Subject tag** — `[CVREL]` / `CVREL` / `CV REL` → **CV**; `[CE-REL]` / `CEREL` /
   `CE REL` → **CE**.
2. **Description / body / env links** — `cv` app or `*shell-cv*` / CvToRel URLs → CV;
   `ce` app or `*cepdmrel*` / `cepdm` / CeToRel URLs → CE.
3. **Tags / custom fields** — e.g. `coe/dm` hints, product field values.

If it's genuinely ambiguous (e.g. a "CV/CE" cross-cutting ticket), ask Liron which track
with `AskUserQuestion` before drafting.

### Shell runbook rules (source: Shell Runbook, SAM space, page 1442189841)

| Track | Jira parent epic | Tag these CoE members |
| ----- | ---------------- | --------------------- |
| **CV** | `SHEL-4282` (Shell CvToRel - W3 After GoLive) | Marco Sordi, Ravi Khadka, Ebun Adebiyi, Rik van der Kooij, Kesiana Meco |
| **CE** | `SHEL-3835` (Shell CeToRel - W3) | Marco Sordi, Ravi Khadka, Niharika Miryala |

These are the defaults; Liron may add/remove names per ticket (the real posts sometimes add
Niharika, Kris Low, etc.).

For **CV** tickets, also point Liron at the **CV Jobs Troubleshooting** runbook for triage:
`https://c3energy.atlassian.net/wiki/spaces/SAM/pages/10222960703`.

### Baker Hughes runbook rules (source: SAM space, "Baker Hughes Runbook", page 1442222571)

Baker Hughes does **not** use CV/CE tracks. Route by **app** and **environment** instead.
Steps 5–7 (Jira reuse, freeform prompt, Shell drafts) follow this block for BH tickets.

**Detect the app** (ticket URL / custom field `24363935`):
- `inventoryopt` / `c3bhioapp` / `inventory_optimization` → **IO** (Inventory Optimization)
- `sourcingopt` / `c3bhsov8` → **SO** (Supply Optimization). Field `24363935` may show
  `cyberphysix` for SO tickets, so trust the URL over that value.
- Otherwise ask Liron which app.

**Detect the environment** (ticket URL, `Environment:` line, subject):
- `pecoeprod` / "Production" / "Prod" → **Prod**
- `pecoepreprod` / UAT / Pre-Prod / Trials → **Non-Prod / UAT**
- Splunk, OpenSearch, cluster/env down, infra → **Operations**

**Jira target** (project, parent epic; summary = ZD subject unless there's a strong reason to change it;
link back via ZD custom field `21128838`):

| Track | Project | Parent epic |
| ----- | ------- | ----------- |
| IO Non-Prod / UAT | `BHIOAPPDEV` | `BHIOAPPDEV-2353` (Internal Backlog for FDE, Non Prod) |
| IO Prod | `BHIOAPPDEV` | `BHIOAPPDEV-2481` (Prod IO issues) |
| SO Non-Prod / UAT | `BHSO` | `BHSO-2130` (Internal Backlog for FDE, Non Prod) |
| SO Prod | `BHSO` | `BHSO-1390` (SO 3.0 Prod issues) |
| Operations | `OP` (non-urgent) or `IN` (urgent Prod outage) | none in runbook; tag people in the Jira |

Platform bugs (confirmed, not app) go to `EXC`, tag Dinc Basar. Data/SA issues go `EXC` → SA (Chaoying).

**Jira template (reference: BHSO-2319, "[Zendesk 37593] [Defect] Alerts Savings Tab: ..."):**
- **Issue type:** `Bug`
- **Summary:** `[Zendesk <id>] [Defect] <Page/Area>: <short description>`. Keep the ZD title and add the
  `[Zendesk <id>]` prefix, plus the `[Defect]` tag for BH defects.
- **Description:** use these headings in this order, mirroring BH's intake form. Copy BH's details; don't
  paraphrase them:
  ```
  Description:
  <what is broken, plus context such as related tickets or an earlier regression>

  Environment:
  <UAT / Pre-Prod / Prod>

  Build Details:
  Server Version: <x>
  Package Version: <x>

  User Type:
  <role, or "Not role-specific">

  Steps to Reproduce:
  1. ...

  Expected Result: ...

  Actual Result: ...

  Zendesk ticket: https://c3energy.zendesk.com/agent/tickets/<id>
  ```
- **Attachments:** the ZD screenshots, named with the ID and environment (BHSO-2319 used
  `532_Retest_Pre-Prod_<what>.png` and `532_Retest_Prod_<what>.png`).
- **Parent:** the Non-Prod epic (BHSO-2130 on the reference ticket).
- **Priority:** BH's SO priority scheme, not the ZD P0–P4 map. The reference uses
  `P2 - Critical, but workaround exists`. Ask Liron for the IO (BHIOAPPDEV) priority choice.
- **Assignee / labels / watchers:** the reference has assignee Jacob Lear, a release label
  (`3.3Sept15`), and 3 watchers. Confirm these per ticket.
- **Comments after creation:** link the internal SO ticket (for example `SO-11363`) and add context from
  any related BHSO tickets.

**Required BH details before filing** (send back or chase if missing):
1. BH internal tracker ID
2. Ticket type (Bug, Feature Request, Question, etc.)
3. Reproduction steps (required for bugs)
4. BH priority (kept in an internal ZD note)
5. Environment (UAT / Pre-Prod / Prod URL)

**Priority:** BH often submits UAT defects as Urgent/High. Keep BH's priority in an internal ZD
note, then set ZD priority to Normal/Low for UAT. Reserve Urgent for Prod outages. No P0–P4
mapping on BH tickets.

**Teams:** no Teams post for UAT handling. Post in **General | Baker Hughes Support** only when:
- BH has not provided required details (chase post), tagging **JR Diaz Stransky** and
  **Saloni Khasgiwala**. Also tag **Akhilesh Singh** for CoE or Operations issues. If BH SO is
  silent, also tag Nikhil Holey, Deyan Stoyanov, Charles McChesney, Mahnoor Khan, then escalate
  to JR / Sarah Patoli.
- It's a CoE or Operations issue the team should see (tag JR, Saloni, and Akhilesh).

Prod defects: file the Jira, link it to ZD, tag relevant people in the Jira. No Teams post unless
details are missing.

**UAT close-out:** 24 hours after the Jira exists and details are complete, close the ZD ticket with
the **Uat** macro ("This is an issue in UAT. A corresponding Jira ticket has been created. We will go
ahead and close this ticket in Zendesk. The COE will reach out to you with progress on this issue.").

**Output for BH:** Teams draft only if one of the Teams conditions applies. Otherwise give the Jira
draft fields. Do not use the Shell Teams template ("Shell reports that…") for BH.

### Adding another CoE / project (how to extend this skill)

This skill is Shell-only today but built to extend. To onboard a new customer CoE, gather the
details below (usually from that customer's runbook), then make the edits listed after.

**Details to collect per CoE:**
1. **Org match** — the exact string in the ticket's `organizations[].name` (step 3 keys off it).
2. **Track taxonomy** — does this CoE split work into sub-tracks (Shell = CV / CE) or is it a
   single track? List the tracks and how to detect each from the ticket (subject tags,
   env/app URLs, tags, product custom fields) — the equivalents of step 4's signals.
3. **Jira target per track** — project key, issue type (default `Bug`), and parent epic key.
4. **CoE member tag list per track** — full display names to @mention.
5. **Teams channel** — the team + channel the post goes to.
6. **Triage/runbook links** — any "follow these steps" page to surface (CV's troubleshooting
   page is the Shell example).
7. **Priority mapping** — only if it differs from the default Urgent→P0 / High→P1 / Normal→P3
   / Low→P4.

**Edits to make once you have them:**
- **Step 3** — add the new org name to the supported set (stop only if the org matches no
  configured CoE).
- **Step 4** — add a new "### <Customer> runbook rules" block: the detection signals, a
  track → parent-epic → tag-list table (like Shell's), and any triage link.
- Leave steps 5–8 as-is — Jira/Teams draft mechanics are CoE-agnostic; they just consume the
  parent epic, project, tag list, and channel chosen above.

Keep each CoE's rules in its own clearly-labeled block so they don't bleed together. When a
ticket's org matches a configured CoE, use that CoE's block; otherwise say the org isn't
configured yet and stop.

## 5. Jira: reuse or create?

- If a `SHEL-####` key is already linked (step 2), **reuse it** — no new Jira. Use its
  browse URL in the Teams post.
- Otherwise, ask Liron whether a Jira is needed for this one (his call). Only draft a Jira if
  he wants one.

## 6. Gather freeform details

Ask Liron for anything to add that isn't in the ticket data: asset/platform, extra context,
specific question to the CoE, whether to attach screenshots, override priority, etc. Keep it
to one focused prompt.

## 7. Produce the drafts

### 7a. Teams channel post (always)

Match the house style from real Shell posts. Shape:

```
ZD <id> - <ticket subject>
Link to the Zendesk ticket: https://c3energy.zendesk.com/agent/tickets/<id>
<If a Jira exists/created:> Link to Jira: https://c3energy.atlassian.net/browse/<KEY>

Hi <CoE members for this track>,

<2–5 sentence issue description, REWRITTEN for the CoE — not a copy of the ZD
description. Lead with "Shell reports that…". Include concrete specifics: error
messages, asset/model names, alert IDs, job IDs, model/alert links. End with a
clear ask ("Can you please take a look?" / a specific question).>

<Attachment filenames, one per line, if any>
```

Notes:
- **Title** = `ZD <id> - <subject>` (the subject already carries `[CVREL]`/`[CE-REL]`).
- **Description must differ from the ZD description** — summarize and sharpen it using the
  ticket body, comments, Teams thread, and Jira context. Pull out IDs and links.
- **Voice: C3 is "we"/"us".** Liron and the CoE are all C3 — write about C3 in the first
  person, never in the third person. E.g. "can Shell add these units, or do **we** need to?"
  — not "…or does **C3** need to?". The customer is "Shell" / "they"; our side is "we"/"us"/
  "our team".
- List attachment **file names** (from step 2) at the bottom and remind Liron to attach the
  actual files in Teams.
- Render it as a ready-to-paste block.

### 7b. Jira ticket (only if creating one — step 5)

Present these fields for Liron to file manually in the **SHELL-COE** (`SHEL`) project:

- **Project:** `SHEL` (SHELL-COE)
- **Issue type:** `Bug`
- **Parent:** `SHEL-4282` (CV) or `SHEL-3835` (CE)
- **Summary:** short, names the asset/subject (mirror SHEL-5221: "Model Job Failure During
  Tag Retraining – Bonga Asset")
- **Priority (mapped from ZD):** Urgent→**P0**, High→**P1**, Normal→**P3**, Low→**P4**.
  Surface the exact ZD priority and the mapped value so Liron can eyeball it; SHEL priority
  labels may read slightly differently in the UI.
- **Reporter:** Liron Stroh
- **Assignee:** *(leave blank)*
- **Labels:** `jira_escalated`
- **Description:** the rewritten issue detail + `Link to Zendesk ticket:
  https://c3energy.zendesk.com/agent/tickets/<id>`
- **Attachments:** list the same file names; remind Liron to attach them to the Jira too.

## 8. Wrap up

- State plainly which track (CV/CE) you picked and why.
- Remind Liron this is draft-only: he files the Jira (if any), then posts to the Shell
  customer support channel and attaches the files.
- One-line future note: a Power Automate Flow (like `zd_teams.py`) could post to Teams, and a
  Jira-create call could file the ticket — not built yet.

## Important behaviors

- **Run `./zd_refresh.sh` when ticket data is missing or >24h old** — but **never create the Jira or post to Teams yourself**; draft only.
- **Rewrite, don't copy** the ZD description for the CoE audience.
- **Be honest about thin data** — if the ticket body is sparse, say so rather than inventing
  error messages or IDs.
- **Reuse an existing `SHEL-` Jira** rather than drafting a duplicate.
