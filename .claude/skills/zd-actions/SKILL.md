---
name: zd-actions
description: Action queue for Liron's Zendesk and Jira work. Finds Jira follow-ups (no update for 3+ days), pending ZD follow-ups (3+ days since our last reply), and pending ZD close notes (pending over 7 days). Also shows what is new on ZD, Jira and Teams since last seen, with a suggested next step, and launches the approval UI. Use when Liron says "zd actions", "what needs a follow-up", "what's new on my tickets", "open the actions UI", or invokes /zd-actions. Nothing is sent without his explicit approval per item.
---

# ZD Actions

Repo: `/Users/lironstroh/github/ZDTickets` (branch `zd-actions`). Read `zd-status-full` for the queue walkthrough. This skill adds actions and new-activity tracking on top of it.

## Hard rules

1. **Never send anything without Liron's explicit approval of the exact text.** "Approve" means he has seen the final text (the UI textarea or a message you quoted in chat) and said to send it.
2. Writes go only through `python zd_actions.py send <action-id>`. Never call Zendesk or Jira APIs directly from this skill.
3. Show drafts before sending. If Liron edits the text, send the edited version, not the template.
4. If `send` refuses (for example "changed since the plan"), do not retry on your own. Run the refresh and plan again, then show the new state.

## 1. Check data freshness

Same as `zd-status-full`:

- Check the mtime of `data/actions/queue.json`, falling back to `triage.md`.
- If missing or older than 24h, run `./zd_refresh.sh`, then continue. Stop only if the refresh fails.

## 2. Build the queue and status

```bash
cd /Users/lironstroh/github/ZDTickets
.venv/bin/python zd_actions.py plan     # actions from local blobs, no network
.venv/bin/python zd_actions.py status   # status cards + new activity, no network
```

`status` baselines every ticket on its first run, so the first run reports nothing as new. After that, new items are shown until Liron marks a ticket seen.

## 3. Read the results

- `data/actions/queue.json`: the actions (`id`, `type`, `ticket_id`, `jira_key`, `reason`, `draft`).
- `data/actions/cards.json`: one card per open ticket. Each card has `latest_status`, `next_step`, `new_activity` (items with `source`, `when`, `author`, `excerpt`, `suggestion`), `zd_recent`, `jira`, `teams`, and `flags`.
- `data/actions/status/<id>.md`: a readable card for one ticket.
- `data/actions/sent.json`: everything sent from this tool.

## 4. Present in chat

Lead with **New since last time**, one line per ticket with new activity: `#id subject`, the source, the author, a short excerpt, and the suggested next step.

Then, **Actions to approve**, grouped by type:

- **Jira follow-ups** (`jira_followup`): Jira key, age, and the draft comment.
- **ZD follow-ups** (`zd_pending_nudge`): ticket, last reply age, and the draft.
- **ZD close notes** (`zd_pending_close`): ticket, pending age, and the draft. Say that this also sets the ticket to Solved.

Keep it short. Use the walkthrough from `zd-status-full` only for tickets Liron asks about.

For a draft Liron wants changed, store the edit with `.venv/bin/python zd_actions.py draft <action-id> --text "..."`. The override survives the next `plan`.

## 5. Approve and send

Two ways. The UI is the default:

- **UI:** `.venv/bin/python zd_ui.py --open` opens http://127.0.0.1:8765/. Each item has its own "Approve and send" with a confirm dialog. There is no bulk send.
- **Chat:** only when Liron says something like "send zd_pending_nudge-37927" after seeing the exact text. Run a dry run first, then the real send:

  ```bash
  .venv/bin/python zd_actions.py send <action-id> --dry-run
  .venv/bin/python zd_actions.py send <action-id> --body-file <path-to-approved-text>
  ```

  Show the dry-run output and wait for the go-ahead before the real send.

To drop an action for now: `zd_actions.py skip <action-id> [--days N | --forever]`. To mark a ticket's activity seen without the UI: `zd_actions.py seen <ticket-id>`.

## What each action does

| Type | Trigger | Write |
|---|---|---|
| `jira_followup` | Linked Jira not Done, Jira `updated` 3+ days ago, no follow-up for that key in the last 3 days | Jira comment on the issue |
| `zd_pending_nudge` | ZD pending, customer has not replied, our last public reply 3+ days ago | Public ZD comment, status stays pending |
| `zd_pending_close` | ZD pending more than 7 days since it started waiting, our last reply at least 1 day ago, customer has not replied | Public ZD comment, status set to Solved |

**Jira follow-ups tag the assignee.** The draft starts with `Hi @<assignee name>,` and is sent as a real Jira mention, so the assignee is notified. Unassigned issues get `Hi team,` and show an "Unassigned" badge in the UI. In the UI you can tag anyone else with the "Tag someone" box under the draft (it searches people who can see that issue). A tag only counts while its `@Name` is still in the text. `zd_actions.py send <id> --dry-run` prints the mention nodes. When sending from chat, the action's default mention (the assignee) is used.

**Jira follow-up templates.** The Jira draft is rendered from a template picked per project (Jira key prefix such as IO, SO, SHEL; `*` is the fallback). Shipped templates: `short` (default), `blocked`, `customer_waiting`, `detailed`. Placeholders: `{assignee_tag}`, `{key}`, `{tid}`, `{org}`, `{days}`, `{requester}`. On a card, the Template dropdown lists the project's recommended ones first (starred) and re-renders the draft; it asks before replacing text Liron edited. The `+ Name` chips under the draft tag that project's regular people. The UI **Settings** tab edits the templates, per-project default and recommended lists, and quick tags (stored in `data/actions/prefs.json`, merged over `zd_actions.json`). Applies to Jira only; ZD messages keep their fixed wording. When drafting from chat, use the project's default template and show the text for approval as usual.

**Status page:** the UI Status tab is grouped by org (A to Z or Z to A, your choice is remembered).

"Pending since" is the first public agent reply after the customer's last comment. The 7-day total is measured from that point. The nudge and the 1-day quiet period are measured from our most recent public reply, so a fresh message is never followed up or closed the same day. Thresholds are in `zd_actions.json`.

## New activity: what counts

A ticket is flagged when, since the last seen mark, it has:

- a Zendesk comment (public or internal) from anyone but Liron
- a Jira comment from anyone but Liron, or a Jira status change
- a Teams reply from anyone but Liron

Anything Liron wrote himself (in ZD, Jira or Teams, from this tool or from the apps) never counts, so a ticket with only his own updates drops out of Needs attention. Identity is worked out offline: the Zendesk user and Jira comment author whose email is `ZENDESK_EMAIL`/`ATLASSIAN_EMAIL`, and the Teams sender with his name. If he cannot be identified, nothing is hidden. Jira status changes are always shown, because the Jira data on disk does not say who made the change.

The suggested next step comes from the rules in `zd_actions.py`: a customer reply, a Jira comment with resolution language, a Jira question for the customer, a Jira move to Done, or a Teams fix mention.

## Stop conditions

- `plan` or `status` fails on missing blobs: run `./zd_refresh.sh`.
- `send` reports a credentials error: check `.env` (`ZENDESK_*` and `ATLASSIAN_*`). Do not print the values.
- A refresh fails: show the last lines of the log and stop.
