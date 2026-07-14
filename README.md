# ZDTickets

Pull open Zendesk tickets assigned to me — plus the Jira issues and Teams
threads they reference — into local JSON, so Claude can read them and help
me work through the queue.

See [CLAUDE.md](./CLAUDE.md) for project intent, scope, and roadmap.

## Setup

One-time:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# edit .env and fill in all five values
```

Secrets you need to create / obtain:

- **Zendesk API token** — Admin Center → Apps and integrations → Zendesk API → Add API token.
- **Atlassian API token** — https://id.atlassian.com/manage-profile/security/api-tokens
- **Teams Flow URL** — HTTP-trigger URL of the Power Automate Flow that
  wraps the Graph calls; contains an embedded auth signature, treat as a secret.

## Usage

Activate the venv each new shell session, then run the scripts:

Single-command shortcut (runs pull → enrich → teams → digest → snapshot; stops on failure):

```bash
./zd_refresh.sh
```

Or run the four scripts individually:

```bash
source .venv/bin/activate
python zd_pull.py      # Zendesk: open tickets assigned to me
python zd_enrich.py    # Jira:    each linked Jira issue
python zd_teams.py     # Teams:   each referenced thread (parent + replies)
python zd_digest.py    # Triage:  flags + triage.md
python zd_snapshot.py  # Snapshot: dated index (also run by zd_refresh.sh)
```

Weekly look-back:

```bash
python zd_pull_solved.py   # refresh solved history (~weekly)
python zd_weekly.py          # closed + queue diff + chat mentions → weekly.md
```

Optional / separate flow — priority audit (org-wide, not just your queue):

```bash
python zd_priority_audit.py                       # last 50 urgent + last 100 high  → CSV
python zd_priority_audit.py --history             # urgent→high transitions, last 1 year → CSV
python zd_priority_audit.py --history --years 4   # urgent→high transitions, last 4 years → CSV
```

Run `deactivate` to exit the venv.

## Output

- `data/tickets.json`       — array of all open tickets assigned to me.
- `data/tickets/<id>.json`  — full ticket blob (ticket + comments + users/groups/orgs).
- `data/jira/<KEY>.json`    — Jira issue (core + description + all comments).
- `data/teams/<id>.json`    — parent Teams messages referenced from ticket #id.
- `triage.md`               — triage digest (closure-ready, awaiting-ack, by-priority).
- `weekly.md`               — weekly look-back (`zd_weekly.py`).
- `data/snapshots/YYYY-MM-DD/` — dated queue index from each refresh.
- `data/audit/*.csv`        — output of `zd_priority_audit.py`.

Each script wipes and rewrites its own output directory.
