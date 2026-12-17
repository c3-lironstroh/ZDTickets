#!/usr/bin/env python3
"""Org-wide Baker Hughes open-ticket report (any assignee) -> CSV.

For every BH Zendesk ticket with status<solved: ZD assignee, IO/SO/Infra
category, and linked Jira key(s) with live status + assignee.

Writes bh_zd_tickets_all_jira.csv at repo root. Does NOT touch data/tickets/.
Not part of ./zd_refresh.sh.
"""

from __future__ import annotations

import csv
import os
import re
import sys
import time
from pathlib import Path

import requests
from dotenv import load_dotenv

REPO = Path(__file__).resolve().parent
JIRA_FIELD = 21128838
APP_FIELD = 24363935
QUERY = 'type:ticket organization:"Baker Hughes" status<solved'
OUT = REPO / "bh_zd_tickets_all_jira.csv"

# Manual judgement: tickets that are platform/infra/ops/security in nature even
# though they touch the IO or SO app. Everything else keeps its app category.
INFRA_IDS = {
    35681, 36336,              # security: SQL injection (platform)
    35624, 35991, 36031,       # platform: evaluate broken, slowness, c3ShowType
    36661, 37684, 37686,       # app won't start / upgrade / MapReduceQueue errors
    37788, 37784, 37531, 37893, 37619,  # image registry, EKS, pgsql CPU, normalization, stuck jobs
    36276, 35668,              # over-logging, OpenSearch retention
    37789, 37785,              # SO app error state after upgrade, artifact/server incompat
    36244, 37883, 37911,       # ActionQueue.clear, disk alert, key rotation
}

INFRA_RE = re.compile(
    r"disk|storage|key rotation|vm\b|cluster|splunk|opensearch|outage|down\b|"
    r"certificate|cert\b|okta|sso|login|vpn|memory|cpu|node|azure|kubernetes|"
    r"pod\b|restart|upgrade|actionqueue|queue|environment", re.I)


def classify(subject: str, desc: str, app: str | None, keys: list[str]) -> str:
    text = f"{subject} {desc}".lower()
    urls = text
    if "sourcingopt" in urls or "c3bhsov8" in urls or app == "cyberphysix" and re.search(r"\bso\b", text):
        app_cat = "SO"
    elif "inventoryopt" in urls or "c3bhioapp" in urls or app == "inventory_optimization":
        app_cat = "IO"
    else:
        app_cat = None
    prefixes = {k.split("-")[0] for k in keys}
    if app_cat is None:
        if prefixes & {"IO", "BHIOAPPDEV"}:
            app_cat = "IO"
        elif prefixes & {"SO", "BHSO"}:
            app_cat = "SO"
    if app_cat is None:
        return "Infra"
    return app_cat


def main() -> None:
    load_dotenv(REPO / ".env")
    sub = os.environ["ZENDESK_SUBDOMAIN"]
    zemail = os.environ["ZENDESK_EMAIL"]
    ztoken = os.environ["ZENDESK_API_TOKEN"]
    jemail = os.environ.get("ATLASSIAN_EMAIL") or zemail
    jtoken = os.environ["ATLASSIAN_API_TOKEN"]

    zs = requests.Session()
    zs.auth = (f"{zemail}/token", ztoken)
    base = f"https://{sub}.zendesk.com/api/v2"

    tickets, users = [], {}
    url = f"{base}/search.json"
    params = {"query": QUERY, "sort_by": "updated_at", "sort_order": "desc",
              "per_page": 100, "include": "users"}
    while url:
        r = zs.get(url, params=params, timeout=60)
        if r.status_code == 429:
            time.sleep(int(r.headers.get("Retry-After", "10")))
            continue
        r.raise_for_status()
        d = r.json()
        tickets += d["results"]
        users.update({u["id"]: u for u in d.get("users", [])})
        url, params = d.get("next_page"), None
    print(f"{len(tickets)} BH tickets", file=sys.stderr)

    # assignee names (search sideload may omit some)
    ids = {t["assignee_id"] for t in tickets if t.get("assignee_id")} - set(users)
    if ids:
        r = zs.get(f"{base}/users/show_many.json", params={"ids": ",".join(map(str, ids))}, timeout=60)
        r.raise_for_status()
        users.update({u["id"]: u for u in r.json()["users"]})

    js = requests.Session()
    js.auth = (jemail, jtoken)
    js.headers["Accept"] = "application/json"
    jcache: dict[str, tuple[str, str]] = {}

    def jira(key: str) -> tuple[str, str]:
        if key not in jcache:
            r = js.get(f"https://c3energy.atlassian.net/rest/api/3/issue/{key}",
                       params={"fields": "status,assignee"}, timeout=30)
            if r.status_code != 200:
                jcache[key] = (f"ERR {r.status_code}", "")
            else:
                f = r.json()["fields"]
                jcache[key] = (f["status"]["name"],
                               (f["assignee"] or {}).get("displayName") or "Unassigned")
        return jcache[key]

    rows = []
    for t in tickets:
        cf = {c["id"]: c["value"] for c in t["custom_fields"] if c["value"]}
        keys = [k.strip() for k in str(cf.get(JIRA_FIELD) or "").split(",") if k.strip()]
        a = users.get(t.get("assignee_id"))
        st, asg = [], []
        for k in keys:
            s, who = jira(k)
            st.append(f"{k}: {s}")
            asg.append(f"{k}: {who}")
        rows.append({
            "zd_id": t["id"],
            "zd_url": f"https://c3energy.zendesk.com/agent/tickets/{t['id']}",
            "zd_status": t["status"],
            "zd_priority": t["priority"],
            "zd_assignee": a["name"] if a else "Unassigned",
            "zd_subject": t["subject"].strip(),
            "category": "Infra" if t["id"] in INFRA_IDS else classify(
                t["subject"], t.get("description", ""), cf.get(APP_FIELD), keys),
            "app": classify(t["subject"], t.get("description", ""), cf.get(APP_FIELD), keys),
            "has_jira": "Yes" if keys else "No",
            "jira_keys": "; ".join(keys),
            "jira_status": "; ".join(st),
            "jira_assignee": "; ".join(asg),
        })
    rows.sort(key=lambda r: (r["category"], r["zd_assignee"], r["zd_id"]))
    with OUT.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"wrote {OUT}", file=sys.stderr)


if __name__ == "__main__":
    main()
