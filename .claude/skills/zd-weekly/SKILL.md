---
name: zd-weekly
description: Weekly look-back on Liron's Zendesk work — closed tickets (A), open-queue changes vs prior snapshots (B), and ticket IDs discussed in Cursor chats (C). Use when Liron asks to "review last week", "weekly recap", "what did I close this week", or invokes /zd-weekly.
---

# Zendesk Weekly Review

When this skill is invoked, follow these steps. The user is Liron; his queue lives in this repo (`/Users/lironstroh/github/ZDTickets`).

## 1. Ensure data is fresh enough

- If `data/tickets.json` or `triage.md` is missing or **>24 hours old**, run:
  ```
  cd /Users/lironstroh/github/ZDTickets
  ./zd_refresh.sh
  ```
  This also saves a dated snapshot under `data/snapshots/` for future diffs.

- For section **A** (closed work), check `data/solved/*.json`. If empty or clearly stale, run:
  ```
  python zd_pull_solved.py
  ```
  then continue.

## 2. Generate the report

Run (default 7-day lookback; use `--days 14` if Liron asked for two weeks):

```
cd /Users/lironstroh/github/ZDTickets
source .venv/bin/activate
python zd_weekly.py
```

This writes `weekly.md` with three sections:

| Section | Source | What it answers |
| ------- | ------ | --------------- |
| **A** | `data/solved/*.json` | Tickets you closed/solved recently |
| **B** | `data/snapshots/` vs current queue | New, gone, priority/status/flag changes |
| **C** | Cursor `agent-transcripts/` | What we discussed in prior chats |

## 3. Present the brief

- Read `weekly.md` and summarize in prose — **do not dump the full file**.
- Call out gaps honestly:
  - No snapshots yet → section B is thin until `./zd_refresh.sh` runs regularly.
  - No solved pull → section A empty until `zd_pull_solved.py`.
  - Chats without ticket IDs → section C lists sessions but not ticket links.
- Offer to drill into any ticket from A/B/C.

## 4. End conversationally

Use `AskUserQuestion` with options like:

- "Walk through closed tickets (section A)"
- "Walk through queue changes (section B)"
- "Revisit a chat topic / ticket from section C"
- "Switch to today's queue (`zd-status` or `zd-status-full`)"

## Important behaviors

- **You may run `zd_refresh.sh`, `zd_pull_solved.py`, and `zd_weekly.py`** when this skill is invoked — Liron delegated script runs to the agent.
- **Section C is Cursor-only** for now; older Claude Code chats are not scanned unless Liron provides a path.
- Mention ticket IDs in chat as `#36802` or `ZD 36802` so future weekly reports can link discussions to tickets.
