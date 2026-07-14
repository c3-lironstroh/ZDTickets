---
name: zd-status
description: Quick status update on Liron's Zendesk queue. Reads `triage.md` and `data/` and gives a short brief — counts by flag plus top 3 things to act on today. Always ends with a conversational "where to dig in?" prompt. Use when Liron asks for a status update, queue summary, "what's in my queue", or invokes /zd-status. Pairs with `zd-status-full` for deeper walkthroughs.
---

# Zendesk Status — Quick Brief

When this skill is invoked, follow these steps. The user is Liron; his queue lives in this repo (`/Users/lironstroh/github/ZDTickets`).

## 1. Check data freshness

Look at the modification time of `triage.md` (or fall back to `data/tickets.json`). Compute the age in hours.

- **If neither file exists**, the daily pipeline has never run. Run it:
  ```
  cd /Users/lironstroh/github/ZDTickets
  ./zd_refresh.sh
  ```
  Then continue once the refresh completes. Stop only if refresh fails.

- **If the data is >24 hours old**, run `./zd_refresh.sh` (or ask Liron whether to refresh first if he's mid-review of stale data). Note the timestamp either way and proceed.

- **If the data is ≤24 hours old**, note the timestamp in one line and proceed.

## 2. Read the digest

- Read `triage.md` for headline counts and the closure-ready / awaiting-ack sections.
- Read `data/tickets/*.json` only as needed to look up a specific ticket's detail.
- Use `data/jira/*.json` and `data/teams/*.json` only to enrich a specific ticket on demand.

Do **not** re-derive flags yourself — `triage.md` is the source of truth produced by `zd_digest.py`. If the user has questions about *how* a flag was computed, point at `zd_digest.py`.

## 3. Produce the quick brief (≤200 words)

Use this shape:

```
**Snapshot** (triage.md generated <timestamp>)
- N open tickets, M flagged

**Action signals**
- closure_ready: X
- awaiting_customer_ack: X
- customer_waiting: X
- unassigned_jira: X
- stale: X
- resolution_lang: X

**Top 3 things to do today**
1. #<id> [priority/status] — <subject> — <one-line why>
2. ...
3. ...
```

**Priority for "top 3":** rank in this order, stop at 3:
1. `customer_waiting` items (Liron owes a reply) — by Zendesk priority desc
2. `closure_ready` items (Jira resolved + customer spoke last → send close note)
3. P1/Urgent items with NO Jira link (need a Jira filed)
4. P1/Urgent items flagged but not above (e.g. unassigned_jira)
5. `awaiting_customer_ack` items where Liron's last comment is >7 days old (nudge time)

If there are fewer than 3 candidates, that's fine — show what there is and note "queue looks healthy on the urgent front".

## 4. End conversationally

After the brief, ask Liron where to focus next. Use `AskUserQuestion` with concrete options drawn from what's actually flagged this run. Typical option set:

- "Walk through `closure_ready` / `awaiting_customer_ack`"
- "Walk through `customer_waiting`"
- "Walk through P1/Urgent items"
- "Look at a specific ticket — tell me the ID"
- "Switch to full per-priority walkthrough (i.e. invoke `zd-status-full`)"

Tailor the options to what the digest actually shows — if there are zero closure_ready, don't offer it.

## Important behaviors

- **Run `./zd_refresh.sh` when data is missing or >24h old** — Liron delegated script runs to the agent. Note the timestamp and proceed.
- **Don't dump `triage.md` in full.** The whole point of the quick brief is to be short.
- **Be honest about uncertainty.** If a ticket's data is thin, say so rather than inventing a recommendation.
- **No analysis of the 50/100 priority-audit CSVs here.** Those are a separate flow (`zd_priority_audit.py`); the status skill is only for the daily triage.
