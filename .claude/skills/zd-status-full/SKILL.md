---
name: zd-status-full
description: Full per-priority walkthrough of Liron's Zendesk queue. Reads `triage.md` + `data/` and walks Urgent → High → Normal/Low with flagged tickets and recommendations per ticket. Use when Liron wants the deep dive (vs the quick `zd-status` brief), or asks for a "full review", "complete walkthrough", or invokes /zd-status-full.
---

# Zendesk Status — Full Walkthrough

When this skill is invoked, do the following. The user is Liron; his queue lives in this repo (`/Users/lironstroh/github/ZDTickets`).

## 1. Check data freshness

Same as `zd-status`:

- Look at the modification time of `triage.md` (or `data/tickets.json` as fallback).
- If neither exists → run `./zd_refresh.sh`, then continue (stop only on failure).
- If >24h old → run `./zd_refresh.sh` unless Liron is explicitly reviewing stale data; note age and proceed.
- If ≤24h old → note the timestamp in one line and proceed.

## 2. Read the data

- `triage.md` — primary source for the layout and flags.
- `data/tickets/<id>.json` — when you need a specific ticket's full detail (description, last comment, assignee).
- `data/jira/<KEY>.json` — when a ticket links to a Jira and you need its current status / latest comment.
- `data/teams/<id>.json` — when a ticket has a Teams thread you want to summarize.

`zd_digest.py` is the source of truth for flags. Don't re-derive.

## 3. Produce the full walkthrough

Use this structure:

### Snapshot (1–2 lines)
- triage.md timestamp, totals (open / flagged), high-level counts by flag.

### Closure-ready (cross-priority section at top)
- If empty, say so in one line and skip. Otherwise, list each ticket with:
  - `#<id>` [priority/status] subject
  - Jira `<KEY>` → resolution + assignee
  - One-line recommendation (usually: "send the close note").

### Awaiting customer ack (cross-priority section)
- Same format. Recommendation depends on age since Liron last replied:
  - <3 days → "wait"
  - 3–7 days → "consider a soft nudge"
  - >7 days → "follow up now"

### Per-priority sections (Urgent → High → Normal → Low)

For each priority tier that has tickets:
- Header with count + flagged count.
- Walk flagged tickets first, then unflagged.
- Per ticket show: `#<id>` [status] subject · Jira info · flags · 1-line action.

**Skip Low entirely unless flagged tickets exist.** Skip unflagged Normal/Low unless there's a specific reason to mention them.

### Patterns worth flagging
If there are repeated themes across tickets (e.g. multiple unassigned IO-* Jiras, multiple non-prod tickets at high priority, a customer with many open tickets), call out the pattern explicitly in a "Patterns" subsection at the bottom.

## 4. End conversationally

After the walkthrough, ask Liron where to dig in. Use `AskUserQuestion` with options that match what was actually surfaced:

- "Draft a close note for closure-ready tickets"
- "Draft a nudge for awaiting-ack tickets >7 days"
- "Open a specific ticket — give me the ID"
- "Look at the Teams thread / Jira issue for ticket X"
- "Switch back to quick brief (invoke `zd-status`)"

## Output sizing

Aim for length proportional to flag count, not ticket count. A queue of 38 tickets with 8 flagged should produce a focused brief; don't list 30 unflagged tickets.

## Important behaviors

- **Run `./zd_refresh.sh` when data is missing or >24h old** — Liron delegated script runs to the agent.
- **Lean on `triage.md`.** It's already grouped and flagged. Use the JSON files only for ticket-specific deep-dives the user asks for.
- **Don't try to reclassify priorities** based on the P1/P2 rubric here. That's the `zd_priority_audit.py` flow — out of scope for status briefing.
- **Stay honest.** If a flag is firing because of an edge case (e.g. PSO ALL-failure → P2) and you think the recommendation should differ, say so.
