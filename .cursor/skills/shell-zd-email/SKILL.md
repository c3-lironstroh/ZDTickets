---
name: shell-zd-email
description: >-
  Drafts Liron's recurring Shell Zendesk status email for all agents (not just
  his queue): pull org-wide open tickets, count solves in the last 30 days, and
  write an Outlook .eml. Use when Liron asks for a Shell Zendesk tickets update
  email, Shell CoE status email, org-wide Shell queue email, or invokes
  /shell-zd-email.
---

# Shell Zendesk status email

When this skill is invoked, follow these steps. The user is Liron; the repo is
`/Users/lironstroh/github/ZDTickets`.

This skill **runs** `zd_shell_email.py`. It **drafts only** — never send the
email and never post to Outlook/Graph. Liron opens the `.eml` and hits Send.

Do **not** wipe or refresh `data/tickets/` for this. Org-wide Shell tickets go
to `data/shell/` only.

## 1. Run the script

```bash
cd /Users/lironstroh/github/ZDTickets
source .venv/bin/activate
python zd_shell_email.py --pull --open
```

`--pull` fetches every Shell ticket with `status<solved` (any assignee).
`--open` tries to open the `.eml` in Microsoft Outlook on macOS.

You may run this when the skill is invoked — Liron delegated that.

If `data/shell/` is already fresh from this conversation, `--pull` can be
omitted. Prefer `--pull` when he asks for a new update.

## 2. What the script does

- **Query:** `type:ticket organization:"Shell" status<solved`
- **Solved last 30 days:** Search solved/closed updated in-window, then ticket
  audits for the real solve/close time. Subjects matching `[TEST` / `please
  ignore` are dropped from the headline count (raw count noted in parentheses
  if it differs).
- **Buckets:**
  - Zendesk `pending` → pending Shell’s response (counted, **not** listed)
  - `open` / `new` / `hold` → listed under “next steps”
- **Jira:** custom field `21128838`; each key becomes a browse link
- **Output:** `emails/shell-zendesk-update-YYYY-MM-DD.eml` (+ `.md`)
  - `X-Unsent: 1` so Outlook treats it as a compose draft
  - To/CC hardcoded in `zd_shell_email.py` (CoE + C3 support CC)
  - Numbered layout matching the existing Shell update (1 / 2 / 2.1 / 2.2 / 3 / 3.x)
  - Ticket title → Zendesk URL; Jira key → `https://c3energy.atlassian.net/browse/<KEY>`
  - Oldest listed tickets first

Dashboard URL defaults in the script. Password comes from
`SHELL_ZD_DASHBOARD_PASSWORD` in `.env` (see `.env.example`). If unset, the
Password line is omitted — do not invent one and do not commit it.

## 3. Present in chat

Show Liron:

- Path to the `.eml`
- Counts (solved 30d, unsolved, open vs pending Shell)
- That this is a draft only
- If Outlook did not open: double-click the `.eml`, or File → Open. If it
  opens as a received mail, Forward and drop the `FW:` prefix.

Do not dump the full HTML. Offer to tweak recipients, include a pending ticket,
or re-pull.

## Important behaviors

- **Never send.** Draft file only.
- **Never touch `data/tickets/`** — `zd_pull.py` owns the personal queue.
- **Do not wire into `./zd_refresh.sh`.**
- Auth: same Zendesk vars as the rest of the project.
- If Zendesk Search hits the 1000-result cap, say so; open Shell volume is
  expected to stay well under that.
