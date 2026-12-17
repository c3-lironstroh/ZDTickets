---
name: c3code-jira
description: Draft a PLAT Jira bug from a "C3 Code Support" Zendesk ticket — reads the ticket, comments and attachments (including screenshots inside .docx), flags missing details and "might not be a bug" cases, and shows the proposed Jira fields. Never creates anything until Liron approves. Use when Liron says "create a Jira for C3 Code ticket", "draft PLAT bug for ZD ####", "escalate C3 Code ticket", or invokes /c3code-jira.
---

# C3 Code Support → PLAT Jira (draft, then approve)

Scope: **C3 Code Support tickets only** (subject starts `C3 Code Support:` /
submitted from the C3 Code in-app support form to support@c3.ai). For other
customers/CoEs use `coe-escalate` (Shell) or `jira-create` (BHSO).

Reference pair: Zendesk #37844 → `PLAT-160531`. Look at it with
`getJiraIssue` if you need a model of tone and structure.

**Hard rule: do not call `createJiraIssue` or run `zd_jira_link.py` until
Liron has seen the draft and explicitly approved it.** Drafting is read-only.

## 0. Input

Need one Zendesk ticket id. Ask if not given. One ticket per run.

## 1. Load the ticket

```bash
cd /Users/lironstroh/github/ZDTickets && source .venv/bin/activate
python zd_fetch.py <id>          # fresh blob -> data/fetch/<id>.json (any assignee)
python zd_attachments.py <id>    # downloads attachments, extracts docx text + embedded images
```

Read `data/fetch/<id>.json`: `ticket` (subject, status, priority, tags,
custom_fields), `comments` (public and private), `users`.

- **Attachments:** `zd_attachments.py` prints text for docx/txt/log/csv/json
  and lists image paths. **View every image with the Read tool** — in
  C3 Code tickets the real error is usually a screenshot pasted into a
  `.docx` (e.g. #37844's `Doc1.docx` held the only copy of the error text).
  Transcribe the error text verbatim into the draft.
- **Not a C3 Code ticket?** If the subject/body is not from the C3 Code
  support form, say so and stop; suggest `coe-escalate` / `jira-create`.
- **Already linked?** Custom field `21128838` holds Jira keys. If it already
  has a `PLAT-` key, tell Liron and stop unless he wants another issue.

## 2. Parse the support-form body

The first comment is the form email. Extract:

| Item | Where in the email |
| ---- | ------------------ |
| Customer | requester email domain / organization (map to company name; e.g. `questdiagnostics.com` → Quest Diagnostics) |
| Requester | `From` + name |
| Message | text after `Message` |
| Reference ID | `Reference` (use it for log search) |
| Page / environment URL | `Page` (host = environment, e.g. `accelerator3.c3.ai`; keep the full URL, it carries app/workspace IDs) |
| Attachments | `Attachments` + comment attachments |

Also read later comments (customer replies, Liron's replies, internal notes)
for new facts: versions, repro steps, workarounds, resolutions.

## 3. Check for duplicates (read-only)

Search PLAT with `searchJiraIssuesUsingJql` (cloudId `c3energy.atlassian.net`)
using the distinctive error string or symptom, e.g.

```
project = PLAT AND issuetype = Bug AND text ~ "failed to reach phase RUNNING" ORDER BY created DESC
```

List up to 5 plausible matches (key, summary, status, fix version). If an
open match looks like the same bug, recommend **linking/commenting on it
instead of creating a new issue**, and say why.

## 4. Assess: is this actually a bug?

Say it explicitly in the draft. Flag **"Might not be a bug"** when any apply:

- Customer asks a how-to / "where do I find…" question (docs or support answer).
- Access/authorization problem (e.g. `User '…' is not authorized to access …`) —
  likely a permissions/role setup issue for support/admin, not a code defect.
- Feature request or UX preference.
- Customer misconfiguration, expired license/credits, or an already-fixed issue
  (check version).
- Not reproducible and no error/log evidence.

Mixed tickets are common (#37844 had a bug **and** a question). Split them:
the bug goes in the Jira, the question stays a Zendesk reply — say which
part is which. If it is clearly not a bug, recommend **not** filing and
suggest the reply/next step instead.

## 5. Check for missing details

Mark each as ✅ present / ⚠️ missing / ❓ unclear, and say what to ask the
customer. Required for a good C3 Code bug:

- Exact error text or screenshot (transcribed, not just "attached")
- What the user was doing / steps to reproduce
- Environment URL and cluster/tenant
- Application ID / workspace ID / repo or project (when UI-related)
- **C3 / C3 Code version (Affects Version)** — required by the PLAT Bug form
- Timestamp and timezone of the failure; Reference ID
- Frequency (always / intermittent), first seen, any recent upgrade
- Impact (blocked? workaround?) and how many users
- Logs / HAR / console output when relevant
- Whether they tried restart / recreate workspace

If something critical is missing, recommend **asking the customer first**
(offer a short draft reply) before creating the Jira — unless the evidence
already supports filing and the gaps can go under "Open questions".

## 6. Draft the Jira (show this to Liron)

Fixed defaults (PLAT, per the reference issue):

| Field | Value |
| ----- | ----- |
| Project / type | `PLAT` / `Bug` |
| Summary | `C3 Code \| <Customer>: <concise symptom>` (no `[Zendesk ####]` prefix) |
| Parent epic | none (Liron sets it in Jira) |
| Labels | `c3-code` (Jira labels cannot contain spaces; this is the label other C3 Code PLAT bugs use) |
| Assignee | Jing Wang — accountId `61219c7a78fb33007751a3b5` (jing.wang@c3.ai) |
| Reporter | defaults to the API user (Liron) |
| Customers (`customfield_10033`) | leave default (`N/A`) |
| Priority | ZD Urgent→**P0**, High→**P1**, Normal→**P2**, Low→**P3**. Names: `P0 - …`, `P1 - Urgent with no workaround`, `P2 - Critical, but workaround exists`, `P3 - …`. If impact clearly differs (blocked, no workaround, but ZD says Normal), say so and suggest the higher one |
| Component (required) | Suggest from symptom: workspace / Studio / Genesis UI → `Genesis`; C3 Code agent, repo/git, chat → `C3 Code`; VS Code extension → `VSCode \| Extension`. If unsure, pull the list with `getJiraIssueTypeMetaWithFields` (projectIdOrKey `PLAT`, issueTypeId `1`) and ask |
| Affects Version (`customfield_13180`, required) | From ticket/env/version info; **never guess silently** — if unknown, mark ⚠️ and propose a value for Liron to confirm (allowed values currently 8.3 … 8.13) |

Description template (Markdown; keep the section names):

```
**From the ticket:** Zendesk #<id> (https://c3energy.zendesk.com/agent/tickets/<id>), submitted via C3 Code Support
**Customer:** <Customer> | **Requester:** <Name> (<email>)
**Environment:** <env URL>
**Reference ID:** <reference id>

### Customer report
"<verbatim customer message>"
Workspace/page: <full page URL>

### Issue 1: <bug title>
* Application ID / Workspace ID / other identifiers
* Exact error: `<verbatim error from screenshot/log>`
* Timestamp / frequency / what was tried
* Evidence already found (logs, Overseer lines, KB/Jira matches)

### Issue 2: <question, if any> (question — not a bug)
<why it's listed / what support will answer>

### Asks for engineering
1. <specific, testable ask>

### Open questions / missing details
* <each ⚠️ item from step 5>

### Next steps (support)
* <what support will do: reply, ask customer, retest>
```

Rules for the draft:
- Use only facts from the ticket/attachments/Jira. Never invent versions,
  IDs, timestamps, or root causes; label hypotheses as hypotheses.
- Keep customer PII to what the example includes (name, email).
- Transcribe screenshot text rather than writing "see attachment".

## 7. Output format to Liron

1. **Verdict** — one line: *File a bug* / *File a bug (split out the question)* /
   *Probably not a bug — recommend X* / *Ask customer first* / *Duplicate of PLAT-…*
2. **⚠️ Might not be a bug** (only if applicable) — reason + suggested alternative.
3. **⚠️ Missing details** — checklist from step 5 and suggested customer questions.
4. **Possible duplicates** (from step 3).
5. **Proposed Jira** — the field table + full description.
6. **Attachments** to upload to Jira (names).
7. End with: *"Approve to create? Reply with changes or 'create'."* Nothing is created yet.

Keep it scannable; no more than the draft needs.

## 8. After approval — create

Only after Liron explicitly approves (incorporate his edits first).

1. Create with the Atlassian MCP (`user-Atlassian-Rovo-MCP`, tool `createJiraIssue`):
   ```
   cloudId: c3energy.atlassian.net
   projectKey: PLAT
   issueTypeName: Bug
   summary: <approved summary>
   description: <approved markdown>   (contentFormat: markdown)
   assignee_account_id: 61219c7a78fb33007751a3b5   # Jing Wang
   additional_fields: {
     "priority": {"id": "<2|3|…>"},          # P1=2, P2=3; verify id if unsure
     "components": [{"name": "<component>"}],
     "labels": ["c3-code"],
     "customfield_13180": [{"value": "<version>"}],
     "customfield_10033": [{"value": "N/A"}]
   }
   ```
   If the call rejects a field value, fetch allowed values with
   `getJiraIssueTypeMetaWithFields` and retry once; otherwise report the error.
2. Link back and upload attachments (same venv):
   ```bash
   python zd_jira_link.py <zd-id> <NEW-KEY> --attachments
   ```
   This appends the key to Zendesk field `21128838`, creates the sidebar
   Jira-app link, and uploads all ZD attachments to the Jira issue.
3. Report: browse URL `https://c3energy.atlassian.net/browse/<KEY>`, whether
   the ZD field and sidebar link were set, attachments uploaded `N/M`, any failures.

## Important behaviors

- **Never create before explicit approval.** A request to "draft"/"suggest"
  means draft only.
- Do not post to Zendesk or reply to the customer; offer draft wording only.
- Always label `c3-code` and assign to Jing Wang unless Liron says otherwise.
- Do not add a parent epic (Liron's choice); mention if he asks.
- If data is missing, say so plainly rather than filling gaps.
- Auth: Jira via the Atlassian MCP; Zendesk/Atlassian REST for the helper
  scripts via `.env` (`ZENDESK_*`, `ATLASSIAN_*`).
