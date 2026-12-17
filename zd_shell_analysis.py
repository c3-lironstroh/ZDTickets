#!/usr/bin/env python3
"""Pull and classify recent Shell Zendesk tickets.

The analysis is intentionally heuristic and keeps its evidence in the output
so ambiguous CV/CE and bug/fix/enhancement classifications can be reviewed.
"""

from __future__ import annotations

import argparse
import csv
import html
import json
import re
import shutil
import sys
import time
from collections import Counter
from datetime import date, datetime
from pathlib import Path
from typing import Any

from zd_shell_email import (
    ORG_QUERY,
    build_blob,
    fetch_ticket_comments,
    fetch_ticket_detail,
    load_creds,
    make_session,
    search_all,
)


ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data" / "shell-analysis"
REPORT_DIR = ROOT / "reports"
HTML_RE = re.compile(r"<[^>]+>")
WORD_RE = re.compile(r"[a-z][a-z0-9]{2,}")
STOPWORDS = {
    "and", "are", "c3", "for", "from", "has", "have", "inc", "issue",
    "not", "please", "production", "reported", "request", "required",
    "shell", "support", "that", "the", "this", "ticket", "user", "was",
    "with",
}

APP_RULES: dict[str, list[tuple[str, re.Pattern[str]]]] = {
    "CV": [
        ("CVREL/CV-REL marker", re.compile(r"\bcv[\s-]?rel(?:iability)?\b", re.I)),
        ("CV application marker", re.compile(r"\b(?:c3\s+)?cv\b|\bcv application\b", re.I)),
        (
            "CV domain language",
            re.compile(
                r"\b(model (?:config|configuration|validation|reconstruction|trend|setup)"
                r"|sensor correlation|correlation value|nuisance alert|risk score"
                r"|feature tag|divested alert|hierarchy file)\b",
                re.I,
            ),
        ),
    ],
    "CE": [
        ("CEREL/CE-REL marker", re.compile(r"\bce[\s-]?rel(?:iability)?\b", re.I)),
        ("CE application marker", re.compile(r"\bce\b|\bconnected equipment\b", re.I)),
        (
            "CE domain language",
            re.compile(r"\b(event hub|whale asset|equipment health|equipment reliability)\b", re.I),
        ),
    ],
}

ENHANCEMENT_RE = re.compile(
    r"\b(enhancement|feature request|new feature|improvement request)\b", re.I
)
BUG_RE = re.compile(
    r"\b(discrepanc\w*|unexpected\w*|incorrect\w*|wrong|not working|not available"
    r"|not generating|not predicting|failure|failed|failing|error|stuck|flatline"
    r"|zero values?|not showing|not updating|not loading|not syncing|not ingested"
    r"|missing|nuisance|abnormal|inaccessible|slow performance|negative side"
    r"|issue with|zoom issue|long running)\b",
    re.I,
)
FIX_RE = re.compile(
    r"\b(configur\w*|cleanup|remediat\w*|decommission\w*|upload\w*|access"
    r"|provision\w*|assistance|required|data correction|mapping|enable|disable"
    r"|refresh|shutdown|reset|sas token|vulnerabilit\w*)\b",
    re.I,
)

THEME_RULES: list[tuple[str, re.Pattern[str]]] = [
    (
        "Model configuration / sensor-correlation jobs",
        re.compile(r"\b(model config|sensor correlation|sensor corelation|connection closed)\b", re.I),
    ),
    (
        "Data ingestion / synchronization / integrity",
        re.compile(r"\b(data integr|ingest|not syncing|delayed alert sync|seeq data|flatline|zero value)\b", re.I),
    ),
    (
        "Alerts / risk score behavior",
        re.compile(r"\b(alert|risk score|nuisance)\b", re.I),
    ),
    (
        "Model output / validation / reconstruction",
        re.compile(r"\b(model|correlation|reconstruction|validation|feature tag|prediction)\b", re.I),
    ),
    (
        "Environment / Studio availability",
        re.compile(r"\b(environment|studio|restart|unavailable|v8 env)\b", re.I),
    ),
    (
        "UI values / display mismatch",
        re.compile(r"\b(page|showing|display|chart|value mismatch)\b", re.I),
    ),
]


def clean(value: str | None) -> str:
    return re.sub(r"\s+", " ", HTML_RE.sub(" ", html.unescape(value or ""))).strip()


def ticket_text(ticket: dict[str, Any]) -> str:
    tags = " ".join(ticket.get("tags") or [])
    return " ".join((ticket.get("subject") or "", clean(ticket.get("description")), tags))


def classify_application(text: str) -> tuple[str, str, str]:
    hits: dict[str, list[str]] = {"CV": [], "CE": []}
    for app, rules in APP_RULES.items():
        for reason, pattern in rules:
            if pattern.search(text):
                hits[app].append(reason)
    cv_explicit = any("marker" in reason for reason in hits["CV"])
    ce_explicit = any("marker" in reason for reason in hits["CE"])
    if cv_explicit and ce_explicit:
        return "Both", "medium", "; ".join(hits["CV"] + hits["CE"])
    if cv_explicit:
        return "CV", "high", "; ".join(hits["CV"])
    if ce_explicit:
        return "CE", "high", "; ".join(hits["CE"])
    if hits["CV"] and hits["CE"]:
        return "Both", "low", "; ".join(hits["CV"] + hits["CE"])
    if hits["CV"]:
        return "CV", "medium", "; ".join(hits["CV"])
    if hits["CE"]:
        return "CE", "medium", "; ".join(hits["CE"])
    return "Other/Unclear", "low", "No explicit CV/CE marker or domain match"


def classify_type(ticket: dict[str, Any], text: str) -> tuple[str, str, str]:
    tags = set(ticket.get("tags") or [])
    subject = ticket.get("subject") or ""
    if ENHANCEMENT_RE.search(subject):
        return "Enhancement", "high", "Explicit enhancement/feature language in subject"
    if "abnormal_system_behavior" in tags:
        return "Bug", "high", "Zendesk tag: abnormal_system_behavior"
    if BUG_RE.search(subject):
        return "Bug", "high", "Unexpected or broken behavior in subject"
    if FIX_RE.search(subject):
        return "Fix", "high", "Configuration/data/access/remediation work in subject"
    if ENHANCEMENT_RE.search(text):
        return "Enhancement", "medium", "Enhancement/feature language in description"
    if BUG_RE.search(text):
        return "Bug", "medium", "Unexpected or broken behavior in description"
    if tags & {"configuration", "how_to", "task", "access", "deployment", "data"}:
        matched = ", ".join(sorted(tags & {"configuration", "how_to", "task", "access", "deployment", "data"}))
        return "Fix", "medium", f"Zendesk tag(s): {matched}"
    return "Review", "low", "No decisive issue-type signal"


def classify_theme(text: str) -> str:
    for name, pattern in THEME_RULES:
        if pattern.search(text):
            return name
    return "Other bug pattern"


def is_test(ticket: dict[str, Any]) -> bool:
    return bool(re.search(r"\[TEST\b|please ignore", ticket.get("subject") or "", re.I))


def tokens(text: str) -> set[str]:
    return {w for w in WORD_RE.findall(text.lower()) if w not in STOPWORDS and not w.isdigit()}


def jaccard(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def similar_pairs(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    bugs = [r for r in rows if r["issue_type"] == "Bug" and not r["excluded"]]
    pairs: list[dict[str, Any]] = []
    for i, left in enumerate(bugs):
        for right in bugs[i + 1:]:
            score = jaccard(tokens(left["analysis_text"]), tokens(right["analysis_text"]))
            if score >= 0.18:
                pairs.append(
                    {
                        "left_id": left["id"],
                        "right_id": right["id"],
                        "score": round(score, 3),
                        "left_subject": left["subject"],
                        "right_subject": right["subject"],
                    }
                )
    return sorted(pairs, key=lambda p: p["score"], reverse=True)


def render_markdown(
    rows: list[dict[str, Any]],
    pairs: list[dict[str, Any]],
    start: date,
    end: date,
    subdomain: str,
) -> str:
    included = [r for r in rows if not r["excluded"]]
    excluded_count = len(rows) - len(included)
    app_counts = Counter(r["application"] for r in included)
    lines = [
        "# Shell Zendesk analysis",
        "",
        f"_Created {start.isoformat()} through {end.isoformat()} · {len(rows)} records pulled · "
        f"{len(included)} substantive tickets analyzed · {excluded_count} explicit tests excluded · "
        "classification is heuristic and evidence is included in the CSV/JSON._",
        "",
        "## Application coverage",
        "",
    ]
    for app in ("CV", "CE", "Both", "Other/Unclear"):
        if app_counts[app]:
            lines.append(f"- **{app}:** {app_counts[app]}")
    lines.extend(["", "## Bug / fix / enhancement by application", ""])
    for app in ("CV", "CE", "Both", "Other/Unclear"):
        subset = [r for r in included if r["application"] == app]
        if not subset:
            continue
        counts = Counter(r["issue_type"] for r in subset)
        pieces = [f"{k} {counts[k]}" for k in ("Bug", "Fix", "Enhancement", "Review") if counts[k]]
        lines.append(f"- **{app}:** " + " · ".join(pieces))

    bug_rows = [r for r in included if r["issue_type"] == "Bug"]
    themes: dict[str, list[dict[str, Any]]] = {}
    for row in bug_rows:
        themes.setdefault(row["recurring_theme"], []).append(row)
    lines.extend(["", "## Recurring bug themes", ""])
    for theme, members in sorted(themes.items(), key=lambda item: (-len(item[1]), item[0])):
        if len(members) < 2:
            continue
        apps = Counter(r["application"] for r in members)
        app_note = ", ".join(f"{k} {v}" for k, v in apps.items())
        lines.append(f"### {theme} ({len(members)} · {app_note})")
        lines.append("")
        for row in sorted(members, key=lambda r: r["created_at"], reverse=True):
            url = f"https://{subdomain}.zendesk.com/agent/tickets/{row['id']}"
            lines.append(f"- [#{row['id']}]({url}) — {row['subject']}")
        lines.append("")

    if pairs:
        lines.extend(["## Closest bug-to-bug text matches", ""])
        for pair in pairs[:12]:
            lines.append(
                f"- **{pair['score']:.2f}** — #{pair['left_id']} {pair['left_subject']} "
                f"↔ #{pair['right_id']} {pair['right_subject']}"
            )
        lines.append("")

    low_conf = [r for r in included if r["application_confidence"] == "low" or r["type_confidence"] == "low"]
    lines.extend(
        [
            "## Review notes",
            "",
            f"- {len(low_conf)} tickets have at least one low-confidence classification.",
            "- **Bug** means broken/unexpected behavior; **Fix** means configuration, data, access, "
            "deployment, cleanup, or remediation work; **Enhancement** means an explicit feature/improvement request.",
            "- Recurring themes are keyword-based; text-match scores are Jaccard similarity over ticket subject and description.",
            "",
        ]
    )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Analyze six months of Shell Zendesk tickets.")
    parser.add_argument("--start", required=True, help="Inclusive creation date, YYYY-MM-DD")
    parser.add_argument("--end", required=True, help="Inclusive creation date, YYYY-MM-DD")
    parser.add_argument("--reuse", action="store_true", help="Reclassify previously pulled blobs without API calls")
    args = parser.parse_args()
    start = date.fromisoformat(args.start)
    end = date.fromisoformat(args.end)
    if end < start:
        parser.error("--end must be on or after --start")

    subdomain, email, token = load_creds()
    run_dir = DATA_DIR / f"{start.isoformat()}_to_{end.isoformat()}"
    session = make_session(email, token)
    base = f"https://{subdomain}.zendesk.com/api/v2"
    if args.reuse:
        blobs = [json.loads(path.read_text()) for path in run_dir.glob("[0-9]*.json")]
        hits = [blob.get("ticket") or {} for blob in blobs]
        blob_by_id = {int(blob["ticket"]["id"]): blob for blob in blobs}
        if not hits:
            sys.stderr.write(f"No saved ticket blobs in {run_dir}\n")
            return 1
        print(f"Reusing {len(hits)} Shell tickets")
    else:
        query = f"type:ticket {ORG_QUERY} created>={start.isoformat()} created<={end.isoformat()}"
        hits = search_all(session, base, query)
        if len(hits) >= 1000:
            sys.stderr.write("WARNING: Zendesk Search may have hit its 1000-result cap.\n")
        print(f"Found {len(hits)} Shell tickets")
        if run_dir.exists():
            shutil.rmtree(run_dir)
        run_dir.mkdir(parents=True)
        blob_by_id = {}

    rows: list[dict[str, Any]] = []
    for index, hit in enumerate(sorted(hits, key=lambda h: h["created_at"]), 1):
        ticket_id = int(hit["id"])
        print(f"[{index}/{len(hits)}] #{ticket_id}")
        if args.reuse:
            blob = blob_by_id[ticket_id]
        else:
            detail = fetch_ticket_detail(session, base, ticket_id)
            comments = fetch_ticket_comments(session, base, ticket_id)
            blob = build_blob(detail, comments)
            (run_dir / f"{ticket_id}.json").write_text(json.dumps(blob, indent=2))
        ticket = blob.get("ticket") or {}
        text = ticket_text(ticket)
        subject = ticket.get("subject") or ""
        app, app_conf, app_reason = classify_application(subject)
        if app == "Other/Unclear":
            app, app_conf, app_reason = classify_application(text)
        issue_type, type_conf, type_reason = classify_type(ticket, text)
        rows.append(
            {
                "id": ticket_id,
                "created_at": ticket.get("created_at"),
                "updated_at": ticket.get("updated_at"),
                "status": ticket.get("status"),
                "priority": ticket.get("priority"),
                "subject": subject,
                "excluded": is_test(ticket),
                "application": app,
                "application_confidence": app_conf,
                "application_evidence": app_reason,
                "issue_type": issue_type,
                "type_confidence": type_conf,
                "type_evidence": type_reason,
                "recurring_theme": classify_theme(text) if issue_type == "Bug" else "",
                "analysis_text": text,
            }
        )
        if not args.reuse:
            time.sleep(0.15)

    pairs = similar_pairs(rows)
    stem = f"shell-analysis-{start.isoformat()}_to_{end.isoformat()}"
    REPORT_DIR.mkdir(exist_ok=True)
    csv_path = REPORT_DIR / f"{stem}.csv"
    json_path = REPORT_DIR / f"{stem}.json"
    md_path = REPORT_DIR / f"{stem}.md"
    csv_fields = [k for k in rows[0] if k != "analysis_text"] if rows else []
    with csv_path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=csv_fields)
        writer.writeheader()
        writer.writerows({k: row[k] for k in csv_fields} for row in rows)
    json_path.write_text(json.dumps({"tickets": rows, "similar_bug_pairs": pairs}, indent=2))
    md_path.write_text(render_markdown(rows, pairs, start, end, subdomain))
    print(f"Wrote {csv_path.relative_to(ROOT)}")
    print(f"Wrote {json_path.relative_to(ROOT)}")
    print(f"Wrote {md_path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
