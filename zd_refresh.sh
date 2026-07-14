#!/usr/bin/env bash
# Refresh the full daily pipeline: Zendesk -> Jira -> Teams -> Triage digest.
# Wipes and rewrites data/tickets/, data/jira/, data/teams/, and triage.md.
# Stops on the first failure.

set -euo pipefail

cd "$(dirname "$0")"

if [[ ! -d .venv ]]; then
    echo "Error: .venv not found. Create it with 'python3 -m venv .venv' first." >&2
    exit 1
fi

# shellcheck disable=SC1091
source .venv/bin/activate

run_step() {
    local label="$1"
    local script="$2"
    local start
    echo
    echo "=== ${label} (${script}) ==="
    start=$(date +%s)
    python "${script}"
    echo "--- ${label} done in $(( $(date +%s) - start ))s ---"
}

run_step "Zendesk pull"  zd_pull.py
run_step "Jira enrich"   zd_enrich.py
run_step "Teams threads" zd_teams.py
run_step "Triage digest" zd_digest.py
run_step "Snapshot"       zd_snapshot.py

echo
echo "=== Refresh complete ==="
