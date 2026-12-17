---
name: zd-activity
description: >-
  Sat→Fri (Europe/London) activity / timesheet report for Liron — Zendesk
  comments authored + solves owned, plus Jira creates/comments/status changes,
  with estimated hours, per-day breakdown, and per-client summaries. Use when
  Liron asks for timesheets, "what did I work on this week", weekly activity,
  hours by client, or invokes /zd-activity. Separate from zd-weekly (queue look-back).
---

# Zendesk / Jira weekly activity (timesheets)

When this skill is invoked, follow these steps. The user is Liron; data lives in
`/Users/lironstroh/github/ZDTickets`.

This is **not** `zd-weekly` (closed tickets / queue diffs / chat mentions). This
skill produces a **timesheet-oriented** activity report for one **Saturday → Friday**
week in **Europe/London**, including weekend/on-call work when it happened.

## 1. Resolve the week (ask if unclear)

Week definition: **Saturday 00:00 → Friday 23:59:59 Europe/London**.

- If Liron named dates or said "last week" / "last completed week" → use those.
- If **unclear which week**, ask before pulling. Offer concrete options, e.g.:
  - Most recently completed Sat→Fri (compute from today in London)
  - The week before that
  - A specific Saturday they will provide (`YYYY-MM-DD`)

Do **not** guess a mid-week "current week" unless they explicitly want the
in-progress week (then `--start` must still be that week's Saturday).

## 2. Pull + build the report

```bash
cd /Users/lironstroh/github/ZDTickets
source .venv/bin/activate
python zd_activity.py --week last --pull
# or:
python zd_activity.py --start YYYY-MM-DD --pull   # Saturday
```

Scripts:

| Script | Role |
| ------ | ---- |
| `zd_activity_pull.py` | Fetches ZD + Jira events → `data/activity/<sat>_to_<fri>/` |
| `zd_activity.py` | Clusters sessions, estimates hours, scans Cursor/Claude chats → `activity-*.md` |

`--pull` runs the fetch first. Re-run without `--pull` only if data for that
week folder is already fresh. Chat scan is always disk-only (no API). By default it covers **all** local
projects:

- Cursor: `~/.cursor/projects/*/agent-transcripts/`
- Claude Code: `~/.claude/projects/*/*.jsonl`

Each session is labeled with its project folder.

**You may run these scripts** when the skill is invoked — Liron delegated that.

## 3. What the report includes

- **Zendesk:** comments authored by Liron (any assignee) + status → solved/closed by him
- **Jira (all projects):** created, commented, status changed, resolution changed by him
- **Client:** Zendesk organization when known; else Jira project name
- **Per-day tables** (Sat…Fri), weekend days labeled; empty days shown as idle
- **Per-client per-day** and **per-client week totals**
- **Cursor / Claude sessions** — scans **all** local projects under
  `~/.cursor/projects/*/agent-transcripts/` and `~/.claude/projects/*/`
  (support-ai, customer apps, ZDTickets, etc.). Report includes a
  **By project / task** summary (client hint + in-window tasks) plus per-day
  session rows. Wall-clock only; not added to ticket hour totals. Duplicate
  worktree session IDs are merged.
- **Hour estimates** (heuristic, not a timer):
  - Sessions: gap ≤ 45m, floor 15m, cap 120m per session
  - Soft warn if a day > 9h
  - Scale week down to 40h if raw estimate exceeds 40h

## 4. Present the brief (required chat format)

Read `activity-<sat>_to_<fri>.md` and summarize in prose — **do not dump the full file**.

**Always include a per-day summary in the chat reply**, covering both:

1. **Ticket work** — estimated hours **per client** that day (from ZD/Jira)
2. **AI project work** — chat wall-clock hours **per Cursor/Claude project** that day
   (support-ai, Duke repos, Flex, ZDTickets, etc.)

Use this shape (adapt to real numbers; skip empty weekend days with one idle line):

```
**Week** Sat YYYY-MM-DD → Fri YYYY-MM-DD · ticket ~Xh / 40 · chat wall-clock ~Yh (not in ticket total)

### Mon DD
Tickets (~Xh): ClientA a.h · ClientB b.h · …
Projects (~Xh): `support-ai` a.h · `c3-c3duke…` b.h · `ZDTickets` c.h · …

### Tue DD
…
```

Also mention weekend idle vs on-call if relevant, days over 9h ticket estimate, and any week scaling to 40h.

Remind: ticket hours are estimates; project/chat hours are separate wall-clock and must **not** be added into the ticket total.

Offer to drill into a day, client, or project.

## 5. End conversationally

Ask where to dig in next, e.g.:

- "Break down a specific day"
- "Show one client's tickets"
- "Re-run for a different week"
- "Switch to queue status (`zd-status`) or weekly look-back (`zd-weekly`)"

## Important behaviors

- **Ask for the week** when dates are ambiguous.
- **Independent of `./zd_refresh.sh` completion**, but **disk-first**: prefers
  `data/tickets/`, `data/solved/`, `data/fetch/`, and `data/jira/` from daily
  refresh, then API-searches and fetches only missing blobs. Solve audits
  (ZD) and changelogs (Jira) still need API calls.
- Be honest about gaps: Zendesk Search 1000-cap, archived tickets (~120d),
  Jira permissions, stale disk if refresh skipped while tickets left the queue.
