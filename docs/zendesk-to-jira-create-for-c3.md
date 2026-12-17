# Zendesk → Jira create flow — porting brief for a C3 AI application

This document summarizes the working design implemented in the personal
**ZDTickets** repo (`zd_jira_create.py`, `zd_fetch.py`, `jira_create.json`)
so another agent familiar with **C3 AI applications** can rebuild equivalent
behavior inside a C3 app (Outbound REST / BatchJob / UI action / Workflow).

It is intentionally API- and field-centric. It does **not** prescribe C3
package layout; map these steps onto `Rest` mixins, `Config`/`Secret`,
`File`/`Content`, BatchJobs, etc. as appropriate for the target app.

**Reference implementation (this repo):**

| Piece | Path |
| --- | --- |
| Create + attach + link | `zd_jira_create.py` |
| Fetch ZD ticket by id (any assignee) | `zd_fetch.py` |
| Defaults (project / parent / priority) | `jira_create.json` |
| Agent skill wrapping the CLI | `.claude/skills/jira-create/SKILL.md` |

**Atlassian site used here:** `https://c3energy.atlassian.net`  
**Zendesk subdomain used here:** `c3energy` (`https://c3energy.zendesk.com`)

---

## 1. Goal

Given one or more Zendesk ticket IDs:

1. Read ticket subject, description, priority, and comment attachments.
2. Create a Jira issue (configurable project / parent epic / issue type).
3. Upload all Zendesk attachments onto that Jira issue.
4. Link Zendesk ↔ Jira in **two** places (see §7 — both are required for
   parity with what agents expect in the Zendesk UI).

Default target in this repo (Baker Hughes SO / UAT backlog):

- Project: `BHSO`
- Parent epic: `BHSO-2130` ([browse](https://c3energy.atlassian.net/browse/BHSO-2130))
- Issue type: `Bug`
- Label: `jira_escalated`
- Summary: `[Zendesk <id>] <Zendesk subject>`
- Description: Zendesk `description` (plain text), plus a Zendesk link footer

The C3 port should keep **project** and **parent** configurable (not hardcode
only BHSO).

---

## 2. End-to-end sequence

```text
[Zendesk ticket id]
        │
        ▼
 GET /api/v2/tickets/{id}.json?include=users,groups,organizations
 GET /api/v2/tickets/{id}/comments.json   (paginated; attachments live here)
        │
        ▼
 Map fields → draft (summary, priority, ADF description, attachment list)
        │
        ▼  (optional: human confirm / dry-run)
 POST https://{jira}/rest/api/3/issue
        │  response: { key, id, ... }
        ▼
 For each attachment:
   GET content_url  (Accept: */* — see §6)
   POST /rest/api/3/issue/{key}/attachments  (X-Atlassian-Token: no-check)
        │
        ├─► PUT Zendesk ticket custom field 21128838  (= "JIRA ID" text)
        │
        └─► POST /api/services/jira/links   (= sidebar "Link issue" app link)
```

Order matters: create Jira first (need `key` + numeric `id`), then attachments,
then both Zendesk links.

---

## 3. Authentication

### 3.1 Zendesk

- Auth: HTTP Basic  
  Username: `{email}/token`  
  Password: Zendesk API token  
- Headers for JSON APIs: `Accept: application/json`  
- Base: `https://{subdomain}.zendesk.com/api/v2`

Env vars in this repo: `ZENDESK_SUBDOMAIN`, `ZENDESK_EMAIL`, `ZENDESK_API_TOKEN`.

In C3: store token in Vault / `App.SecretKey` / Config secret; do not commit.

### 3.2 Jira Cloud (Atlassian)

- Auth: HTTP Basic  
  Username: Atlassian account email  
  Password: Atlassian API token  
  (created at https://id.atlassian.com/manage-profile/security/api-tokens)
- Base: `https://c3energy.atlassian.net`  
- Cloud id (if using `api.atlassian.com/ex/jira/{cloudId}/...`):  
  `d5fcd4ce-4a08-4ae0-8a83-234042f56a24`

Env vars in this repo: `ATLASSIAN_API_TOKEN`, optional `ATLASSIAN_EMAIL`
(falls back to `ZENDESK_EMAIL`).

Same email often works for both systems.

### 3.3 Permissions needed

- Zendesk: read tickets + comments + attachments; update ticket custom fields;
  create Jira integration links (`/api/services/jira/links` — typically needs
  an agent/admin token that can use the Jira integration).
- Jira: **Create Issues** on the target project; **Add Attachments**.

BHSO is a **team-managed (next-gen)** project (`simplified: true`). Createmeta
showed only `project`, `issuetype`, and `summary` as required for Bug; parent
and priority are optional but should be set.

---

## 4. Reading Zendesk ticket data

### 4.1 Ticket + sideloads

```http
GET /api/v2/tickets/{id}.json?include=users,groups,organizations
```

Useful fields on `ticket`:

| Field | Use |
| --- | --- |
| `id` | Zendesk number |
| `subject` | Jira summary (after prefix) |
| `description` | Jira description body (plain text in practice) |
| `priority` | `urgent` / `high` / `normal` / `low` (may be null → treat as `normal`) |
| `status` | Informational |
| `custom_fields[]` | Linked Jira keys — see §7.1 |
| `assignee_id` | Not required for create |

Blob shape used locally (for reference):

```json
{
  "ticket": { "...": "..." },
  "users": [],
  "groups": [],
  "organizations": [],
  "comments": []
}
```

### 4.2 Comments + attachments

```http
GET /api/v2/tickets/{id}/comments.json?include=users&per_page=100
```

Paginate via `next_page`.

Attachments are on **comments**, not on the ticket root:

```json
"attachments": [
  {
    "id": 51215522624020,
    "file_name": "missig columns.png",
    "content_url": "https://c3energy.zendesk.com/attachments/token/.../?name=...",
    "content_type": "image/png",
    "size": 338976
  }
]
```

Deduplicate by attachment `id` across all comments. Include **all** files
unless product requirements later filter noise (inline logos, etc.).

### 4.3 Fetching tickets not assigned to the caller

Daily queue pulls often filter `assignee:me`. Ticket-by-id fetch does **not**
need that filter — use `GET /tickets/{id}.json` if the API user can see the
ticket. In this repo that is `zd_fetch.py` → `data/fetch/<id>.json`, kept
separate from the wipeable open-queue dir.

---

## 5. Creating the Jira issue

### 5.1 Endpoint

```http
POST https://c3energy.atlassian.net/rest/api/3/issue
Authorization: Basic ...
Content-Type: application/json
Accept: application/json
```

### 5.2 Field mapping (defaults used here)

| Zendesk | Jira |
| --- | --- |
| — | `project.key` = config (default `BHSO`) |
| — | `issuetype.name` = config (default `Bug`) |
| — | `parent.key` = config (default `BHSO-2130`; omit if empty) |
| `subject` | `summary` = `[Zendesk {id}] {subject}` |
| `description` | `description` = ADF (see §5.3) + Zendesk URL footer |
| `priority` | `priority.id` via map below |
| — | `labels` = e.g. `["jira_escalated"]` |

**Priority map (this flow — BHSO / site-wide P options):**

| Zendesk `priority` | Jira label | `priority.id` |
| --- | --- | --- |
| `urgent` | P0 | `"1"` |
| `high` | P1 | `"2"` |
| `normal` | P2 | `"3"` |
| `low` | P3 | `"4"` |

Full option names on this site (for UI / createmeta):

- `P0 - Blocker` (id `1`)
- `P1 - Urgent with no workaround` (id `2`)
- `P2 - Critical, but workaround exists` (id `3`)
- `P3 - Nice to fix` (id `4`)
- `P4 - Minor` (id `5`)
- `Unprioritized` (id `6`, default if unset)

**Note:** Other projects (e.g. Shell CoE `SHEL`) may use a different map
(Normal→P3, Low→P4). Always confirm via createmeta for the target project /
issue type; do not assume SHEL and BHSO share product rules even if IDs match.

**Example create body:**

```json
{
  "fields": {
    "project": { "key": "BHSO" },
    "issuetype": { "name": "Bug" },
    "parent": { "key": "BHSO-2130" },
    "summary": "[Zendesk 37221] Item details PO tab: …",
    "description": { "type": "doc", "version": 1, "content": [ "…" ] },
    "priority": { "id": "3" },
    "labels": [ "jira_escalated" ]
  }
}
```

**Success response (needed later):**

```json
{ "id": "1766190", "key": "BHSO-2276", "self": "…" }
```

Keep both `key` (human) and `id` (required for Zendesk Jira **app** link).

### 5.3 Description must be ADF

Jira Cloud REST v3 expects Atlassian Document Format for `description`, not
plain strings.

Minimal conversion used here for Zendesk plain text:

- Normalize `\r\n` → `\n`
- Split on blank lines → ADF `paragraph` nodes
- Within a paragraph, single newlines → `hardBreak`
- Append a footer paragraph with link:  
  `https://c3energy.zendesk.com/agent/tickets/{id}`

Empty description → placeholder `(no description)`.

In C3, either build ADF JSON in JS/Python, or use a markdown→ADF helper if
the app already has one. Do **not** POST a raw string as `description` to
`/rest/api/3/issue`.

### 5.4 Discovering create fields for other projects

```http
GET /rest/api/3/issue/createmeta/{projectKey}/issuetypes/{issueTypeId}
```

Or MCP / UI: project create permissions, issue types, `priority.allowedValues`.

For BHSO Bug, issue type id was `11625`. Parent is optional on create.

Common parent epics discussed for Baker Hughes SO:

| Epic | Use |
| --- | --- |
| `BHSO-2130` | Non-prod / UAT / FDE internal backlog |
| `BHSO-1390` | Prod issues (SO 3.0) |

---

## 6. Attachments: Zendesk download → Jira upload

### 6.1 Download from Zendesk

`GET {attachment.content_url}` with the **same Zendesk Basic auth**.

**Critical pitfall:** If the HTTP client sends `Accept: application/json`
(common for Zendesk JSON sessions), Zendesk returns **HTTP 406** and an empty
body for attachment URLs.

**Fix:** override Accept for the download only:

```http
Accept: */*
```

Follow redirects. Write bytes to a temp file (preserve `file_name`).

### 6.2 Upload to Jira

```http
POST /rest/api/3/issue/{issueKey}/attachments
X-Atlassian-Token: no-check
Content-Type: multipart/form-data
```

Multipart field name: `file` (filename = original Zendesk `file_name`).

Do this **after** issue create. Multipart must not use the JSON
`Content-Type` header on the request as a whole.

Handle `429` with `Retry-After` on both systems.

---

## 7. Linking Zendesk ↔ Jira (two different mechanisms)

Agents care about the **Jira app sidebar** (“Link issue”). Filling only the
text custom field is **not** enough — the sidebar still shows
“There are no linked issues.”

### 7.1 Custom field “JIRA ID” (text) — used by enrich/digest tooling

- Field id: **`21128838`**
- Title: `JIRA ID`
- Type: `text`
- Also seen: inactive regexp twin `21125696` (ignore); status sync field
  `360000069206` “JIRA Ticket Status” (read-only from integration; do not
  invent values)

**Update (append, do not wipe existing keys):**

```http
PUT /api/v2/tickets/{ticketId}.json
Content-Type: application/json

{
  "ticket": {
    "custom_fields": [
      { "id": 21128838, "value": "BHSO-2276" }
    ]
  }
}
```

If the ticket already has keys (comma/whitespace-separated), append the new
key and write the joined string back, e.g. `"IO-10062, BHSO-2276"`.

Verify with a subsequent `GET /tickets/{id}.json` and check `custom_fields`.

This field is what `zd_enrich.py` / triage reads. It does **not** populate the
sidebar app panel.

### 7.2 Sidebar “Link issue” — Zendesk Support for Jira integration

This is what the agent UI **Link issue** button does.

```http
POST https://{subdomain}.zendesk.com/api/services/jira/links
Content-Type: application/json

{
  "link": {
    "ticket_id": "37221",
    "issue_id": "1766190",
    "issue_key": "BHSO-2276"
  }
}
```

Notes:

- `issue_id` is the **numeric** Jira id (immutable); `issue_key` is also
  mandatory for sync.
- Duplicate link → HTTP **422** with detail like “A link with those details
  already exists” — treat as success on re-run.
- List / verify:

```http
GET /api/v2/jira/links?filter[ticket_id]=37221
```

Docs:

- [Jira Integration API overview](https://developer.zendesk.com/api-reference/ticketing/jira/jira/)
- [JIRA Links (legacy / services)](https://developer.zendesk.com/api-reference/ticketing/jira/jira_links_legacy/)
- Newer path variant:  
  `POST /api/v2/integrations/jira/{external_id}/links`  
  (`external_id` from Admin Center → Apps and integrations → Integrations →
  Jira → Edit). The `/api/services/jira/links` path worked with a normal
  agent API token in this environment and did **not** require looking up
  `external_id`.

**Jira remotelinks** (`GET /rest/api/3/issue/{key}/remotelink`) may stay empty;
the Zendesk integration stores the association on the Zendesk side. Do not
rely on remotelinks as proof of linking.

---

## 8. Configuration surface (recommended for C3)

Mirror `jira_create.json`:

| Key | Example | Purpose |
| --- | --- | --- |
| `project` | `BHSO` | Jira project key |
| `parent` | `BHSO-2130` | Parent epic (optional / empty) |
| `issue_type` | `Bug` | Issue type name |
| `labels` | `["jira_escalated"]` | Labels on create |
| `priority_map` | urgent→P0 … | ZD priority string → P-label |
| `priority_ids` | P0→`"1"` … | P-label → Jira priority option id |
| `link_back_to_zendesk` | `true` | Write field `21128838` |
| `link_jira_app` | `true` | `POST /api/services/jira/links` |
| `upload_attachments` | `true` | ZD → Jira files |

Also store as C3 secrets/config:

- Zendesk subdomain, email, API token  
- Atlassian email, API token  
- Optional: Jira base URL / cloudId  

Support overrides per call (different project/epic for prod vs UAT).

---

## 9. Suggested C3 application shape (non-prescriptive)

A C3-aware agent can implement this as, for example:

1. **Secrets / Config** — Zendesk + Atlassian credentials; default project/parent.
2. **Outbound REST types** (or thin wrappers):
   - ZendeskTicketClient — get ticket, list comments, download attachment,
     update custom fields, create jira link
   - JiraClient — create issue (ADF), upload attachment
3. **Action / BatchJob** — `createJiraFromZendesk(ticketIds, opts)` running the
   sequence in §2; return `{ zdId, jiraKey, jiraId, attachmentsUploaded, links }`.
4. **Optional UI** — dry-run draft (mapped fields) then confirm; same as CLI
   draft → `--confirm`.
5. **Idempotency** — if field `21128838` or app links already contain the key,
   skip create or only repair missing link/attachments (product decision).

Reuse C3 skills as needed: outbound REST, config/secrets, content/file upload,
async queues if bulk.

---

## 10. Pitfalls checklist

| Pitfall | Symptom | Fix |
| --- | --- | --- |
| `Accept: application/json` on attachment GET | HTTP **406**, 0 bytes | Use `Accept: */*` for downloads |
| Only update custom field 21128838 | Sidebar still “no linked issues” | Also `POST /api/services/jira/links` |
| Plain string Jira description | 400 from Jira | Send ADF `doc` |
| Missing numeric `issue_id` for app link | Cannot create sidebar link | Use create response `id` or GET issue |
| Wipe shared ticket cache on refresh | Ad-hoc tickets disappear | Keep by-id fetches in a separate store |
| Wrong priority map for another CoE | Wrong P0–P4 | Confirm createmeta / product rules |
| Replacing JIRA ID field instead of append | Lose existing keys | Append comma-separated |
| Jira multipart without `X-Atlassian-Token: no-check` | Upload rejected | Always set that header |

---

## 11. Smoke-test plan (any environment)

1. Fetch a known Zendesk ticket with ≥1 attachment; confirm comments JSON
   includes `content_url`.
2. Download one attachment with `Accept: */*` → non-empty bytes / correct
   content-type.
3. Create a disposable Jira Bug under a test parent; confirm `key` + `id`.
4. Upload the file; open Jira UI and see the attachment.
5. PUT field `21128838`; GET ticket and confirm value.
6. POST `/api/services/jira/links`; GET `/api/v2/jira/links?filter[ticket_id]=…`
   and refresh the Zendesk **JIRA** sidebar — issue should appear without
   clicking **Link issue**.
7. Re-POST the same link → expect 422 “already exists”; treat as OK.

---

## 12. What this repo already proved

- Create on **BHSO** Bug under **BHSO-2130** works with site priority ids 1–4.
- Attachment 406 was caused solely by Accept header; fixed and verified
  (PNG uploaded to a real BHSO issue).
- Custom field write to `21128838` works and is audited on the ticket.
- Sidebar linking requires `/api/services/jira/links`; verified list +
  duplicate-422 behavior with a real agent API token.
- Title format `[Zendesk ####] …` and Normal→**P2** / Low→**P3** are the
  product choices for this BHSO flow (not the Shell CoE map).

---

## 13. Key source files to read in this repo

When implementing in C3, treat these as the behavioral source of truth:

1. `jira_create.json` — defaults and priority ids  
2. `zd_jira_create.py` — create, ADF, attachments, both link paths  
3. `zd_fetch.py` — ticket-by-id pull shape  
4. `.claude/skills/jira-create/SKILL.md` — operator workflow (draft → confirm)

External docs:

- [Zendesk Requests / headers](https://developer.zendesk.com/api-reference/introduction/requests/)
- [Accessing attachments](https://developer.zendesk.com/documentation/ticketing/managing-tickets/accessing-end-user-uploaded-attachments/)
- [Using Zendesk Support for Jira](https://support.zendesk.com/hc/en-us/articles/4408827996058-Using-the-Zendesk-Support-for-Jira-integration)
- Jira Cloud REST: create issue, add attachment (Atlassian REST API v3)
