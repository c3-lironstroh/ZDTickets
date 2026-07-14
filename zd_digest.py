#!/usr/bin/env python3
"""Compute triage flags by joining Zendesk + Jira + Teams data on disk.

Writes triage.md at repo root. Prints a short summary to stdout.

Flag rules (v2):

- closure_ready         : Jira status in {Done, Closed, Closed-Verified,
                          Won't Do, Resolved} AND the last Zendesk comment
                          is from an end-user (customer side) — real action:
                          send the final close note.
- awaiting_customer_ack : Jira status in resolved set AND the last Zendesk
                          comment is from the C3 side (admin/agent) — real
                          action: follow up if no customer reply.
- customer_silent       : Status in {open, pending} AND we replied last AND
                          the customer (end-user) last commented >= 5 days
                          ago — real action: ask the customer for an update.
                          Falls back to ticket created_at if the customer
                          has never commented (description is usually their
                          initial message).
- customer_waiting      : last Zendesk comment is from an end-user role.
                          Threshold by ZD priority:
                            urgent  -> 0 days (always flag)
                            high    -> >= 2 days
                            normal/low -> >= 7 days
- unassigned_jira       : Jira `assignee` is null. Any priority.
- stale                 : Zendesk `updated_at` OR Jira `fields.updated`
                          silent >= threshold. Disabled at urgent.
                          Threshold by ZD priority:
                            urgent  -> disabled (every urgent is action-now)
                            high    -> >= 5 days
                            normal/low -> >= 7 days
- resolution_language   : a regex (fixed in / deployed / released / merged /
                          resolved / patched / hotfix / shipped / live in /
                          available in 8.X) matches in any Teams reply on
                          the ticket's threads.

Output layout (triage.md):
  1. Closure-ready (cross-priority, top of file).
  2. Awaiting customer ack (cross-priority).
  3. Priority groups: Urgent -> High -> Normal -> Low.
     Each ticket listed once with all applicable flag tags inline.
"""

from __future__ import annotations

import html
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parent
DATA_DIR = REPO_ROOT / "data"
TICKETS_DIR = DATA_DIR / "tickets"
JIRA_DIR = DATA_DIR / "jira"
TEAMS_DIR = DATA_DIR / "teams"
TRIAGE_MD = REPO_ROOT / "triage.md"

JIRA_CF_ID = 21128838
JIRA_KEY_RE = re.compile(r"\b[A-Z][A-Z0-9]+-\d+\b")
JIRA_RESOLVED_STATUSES = {
    "Done", "Closed", "Closed-Verified", "Won't Do", "Resolved",
}

RESOLUTION_RE = re.compile(
    r"\b(?:"
    r"fixed in|fixed by|fixed on|"
    r"deployed|released|resolved|merged|"
    r"patched|hotfix|shipped|live in|"
    r"available in 8\.\d"
    r")\b",
    re.IGNORECASE,
)

# Per-priority thresholds (days). None = flag disabled at that priority.
THRESHOLDS: dict[str | None, dict[str, int | None]] = {
    "urgent": {"customer_waiting": 0,  "stale": None, "customer_silent": 5},
    "high":   {"customer_waiting": 2,  "stale": 5,    "customer_silent": 5},
    "normal": {"customer_waiting": 7,  "stale": 7,    "customer_silent": 5},
    "low":    {"customer_waiting": 7,  "stale": 7,    "customer_silent": 5},
    None:     {"customer_waiting": 7,  "stale": 7,    "customer_silent": 5},
}

PRIORITY_ORDER = ["urgent", "high", "normal", "low", None]


def parse_dt(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None


def days_since(dt: datetime | None, now: datetime) -> float | None:
    if dt is None:
        return None
    return (now - dt).total_seconds() / 86400


def user_role(author_id: Any, users: list[dict]) -> str | None:
    for u in users or []:
        if u.get("id") == author_id:
            return u.get("role")
    return None


def latest_comment(blob: dict) -> dict | None:
    comments = blob.get("comments") or []
    if not comments:
        return None
    return max(comments, key=lambda c: c.get("created_at") or "")


def latest_end_user_comment(blob: dict) -> dict | None:
    comments = blob.get("comments") or []
    role_by_id = {u.get("id"): u.get("role") for u in (blob.get("users") or [])}
    eu = [c for c in comments if role_by_id.get(c.get("author_id")) == "end-user"]
    if not eu:
        return None
    return max(eu, key=lambda c: c.get("created_at") or "")


def find_jira_keys(ticket: dict) -> list[str]:
    """Return all valid Jira keys in custom field 21128838 (order preserved, deduped)."""
    for cf in ticket.get("custom_fields") or []:
        if cf.get("id") == JIRA_CF_ID:
            v = cf.get("value")
            if isinstance(v, str):
                seen: set[str] = set()
                keys: list[str] = []
                for m in JIRA_KEY_RE.findall(v):
                    if m not in seen:
                        seen.add(m)
                        keys.append(m)
                return keys
    return []


def teams_resolution_hit(threads: list[dict]) -> tuple[str, str] | None:
    """Return (matched_phrase, snippet) from the first Teams reply that hits."""
    for thread in threads or []:
        if "error" in thread:
            continue
        for reply in thread.get("replies") or []:
            body = reply.get("body") or {}
            content = html.unescape(body.get("content") or "")
            # Strip HTML tags lightly for snippet readability
            plain = re.sub(r"<[^>]+>", " ", content)
            plain = re.sub(r"\s+", " ", plain).strip()
            m = RESOLUTION_RE.search(plain)
            if m:
                start = max(0, m.start() - 30)
                end = min(len(plain), m.end() + 60)
                snippet = plain[start:end].strip()
                return m.group(), snippet
    return None


def load_jira() -> dict[str, dict]:
    out = {}
    if JIRA_DIR.exists():
        for fp in JIRA_DIR.glob("*.json"):
            out[fp.stem] = json.loads(fp.read_text())
    return out


def load_teams() -> dict[int, list[dict]]:
    out: dict[int, list[dict]] = {}
    if TEAMS_DIR.exists():
        for fp in TEAMS_DIR.glob("*.json"):
            out[int(fp.stem)] = json.loads(fp.read_text())
    return out


def compute_rows(now: datetime) -> list[dict]:
    jira_by_key = load_jira()
    teams_by_tid = load_teams()

    rows: list[dict] = []
    for fp in sorted(TICKETS_DIR.glob("*.json")):
        blob = json.loads(fp.read_text())
        ticket = blob.get("ticket") or {}
        tid = ticket.get("id")
        if tid is None:
            continue
        priority = ticket.get("priority") or "normal"
        thresholds = THRESHOLDS.get(priority, THRESHOLDS[None])

        zd_updated = parse_dt(ticket.get("updated_at"))
        days_zd = days_since(zd_updated, now)

        jira_keys = find_jira_keys(ticket)
        # Per-Jira snapshot. Skip keys we don't have on disk (404s, etc.).
        jiras: list[dict] = []
        for key in jira_keys:
            jblob = jira_by_key.get(key)
            if jblob is None:
                continue
            f = jblob.get("fields") or {}
            jiras.append({
                "key": key,
                "status": (f.get("status") or {}).get("name"),
                "assignee": (f.get("assignee") or {}).get("displayName"),
                "priority": (f.get("priority") or {}).get("name"),
                "updated": parse_dt(f.get("updated")),
            })

        # Aggregates for flag logic. `all_resolved` requires at least one Jira
        # present and every present Jira to be in the resolved set.
        all_resolved = bool(jiras) and all(
            j["status"] in JIRA_RESOLVED_STATUSES for j in jiras
        )
        unassigned_keys = [j["key"] for j in jiras if not j["assignee"]]
        # Most-recent activity across linked Jiras — a moving sibling cancels stale.
        max_jira_updated = max(
            (j["updated"] for j in jiras if j["updated"]), default=None
        )
        days_jira = days_since(max_jira_updated, now)

        # Back-compat single-Jira display fields. When multiple keys are linked
        # the renderer uses the `jiras` list directly; these point at the first
        # known Jira for sections that show a single line.
        first_jira = jiras[0] if jiras else None
        jira_key = first_jira["key"] if first_jira else None
        jira_status = first_jira["status"] if first_jira else None
        jira_assignee = first_jira["assignee"] if first_jira else None
        jira_priority = first_jira["priority"] if first_jira else None

        threads = teams_by_tid.get(tid, [])

        flags: list[tuple[str, str]] = []

        last_c = latest_comment(blob)
        last_dt = parse_dt((last_c or {}).get("created_at"))
        days_last = days_since(last_dt, now)
        last_role = user_role((last_c or {}).get("author_id"), blob.get("users") or [])

        # Closure / ack flags fire only when EVERY linked Jira is resolved.
        # If even one sibling is still open (e.g. EXC closed but IO still open),
        # do not suggest closing the ZD — push on the open Jira instead.
        if all_resolved:
            statuses = ",".join(sorted({j["status"] for j in jiras}))
            if last_role == "end-user":
                flags.append(("closure_ready", statuses))
            else:
                flags.append(("awaiting_customer_ack", statuses))

        cw_thresh = thresholds.get("customer_waiting")
        if (
            last_role == "end-user"
            and cw_thresh is not None
            and (days_last or 0) >= cw_thresh
        ):
            tag = "today" if (days_last or 0) < 1 else f"{(days_last or 0):.0f}d ago"
            flags.append(("customer_waiting", tag))

        # customer_silent: status open/pending, we replied last,
        # customer (end-user) last spoke >= threshold days ago.
        cs_thresh = thresholds.get("customer_silent")
        status = ticket.get("status")
        if (
            status in ("open", "pending")
            and cs_thresh is not None
            and last_role != "end-user"
        ):
            last_eu_c = latest_end_user_comment(blob)
            if last_eu_c is not None:
                last_eu_dt = parse_dt(last_eu_c.get("created_at"))
            else:
                # No end-user comment — fall back to ticket creation date
                # (description is usually the customer's initial message).
                last_eu_dt = parse_dt(ticket.get("created_at"))
            days_eu = days_since(last_eu_dt, now)
            if days_eu is not None and days_eu >= cs_thresh:
                flags.append(("customer_silent", f"{days_eu:.0f}d"))

        if unassigned_keys:
            flags.append(("unassigned_jira", ",".join(unassigned_keys)))

        stale_thresh = thresholds.get("stale")
        if stale_thresh is not None:
            zd_stale = (days_zd or 0) >= stale_thresh
            jira_stale = bool(jiras) and (days_jira or 0) >= stale_thresh
            if zd_stale or jira_stale:
                bits = []
                if zd_stale:
                    bits.append(f"ZD {days_zd:.0f}d")
                if jira_stale:
                    bits.append(f"Jira {days_jira:.0f}d")
                flags.append(("stale", "/".join(bits)))

        hit = teams_resolution_hit(threads)
        if hit:
            phrase, _snippet = hit
            flags.append(("resolution_lang", phrase))

        rows.append({
            "tid": tid,
            "subject": ticket.get("subject") or "",
            "priority": priority,
            "status": ticket.get("status"),
            "jira_key": jira_key,
            "jira_status": jira_status,
            "jira_assignee": jira_assignee,
            "jira_priority": jira_priority,
            "jiras": jiras,
            "days_zd": days_zd,
            "days_jira": days_jira,
            "flags": flags,
            "teams_hit_snippet": hit[1] if hit else None,
        })
    return rows


def render(rows: list[dict], now: datetime) -> str:
    out: list[str] = []
    out.append("# Triage digest")
    out.append("")
    out.append(f"_Generated {now.strftime('%Y-%m-%d %H:%M UTC')}_")
    out.append("")
    out.append(f"Total open tickets: **{len(rows)}**  ·  "
               f"Flagged: **{sum(1 for r in rows if r['flags'])}**")
    out.append("")

    # Closure-ready at the top — customer last spoke, time to send the close note.
    ready_rows = [r for r in rows if any(f[0] == "closure_ready" for f in r["flags"])]
    out.append(f"## Closure-ready ({len(ready_rows)})")
    out.append("")
    out.append("_Jira is resolved AND the customer commented last — send the final close note._")
    out.append("")
    if not ready_rows:
        out.append("_None._")
        out.append("")
    else:
        for r in ready_rows:
            out.append(
                f"- **#{r['tid']}** [{r['priority']}/{r['status']}] — {r['subject']}"
            )
            jira_bits = [
                f"`{j['key']}` → **{j['status']}** ({j['assignee'] or 'unassigned'})"
                for j in r["jiras"]
            ]
            out.append(f"    - Jira {', '.join(jira_bits)}")
        out.append("")

    # Awaiting customer ack — we replied; follow up if no response.
    ack_rows = [r for r in rows if any(f[0] == "awaiting_customer_ack" for f in r["flags"])]
    out.append(f"## Awaiting customer ack ({len(ack_rows)})")
    out.append("")
    out.append("_Jira is resolved AND we commented last — follow up if no customer reply in a few days._")
    out.append("")
    if not ack_rows:
        out.append("_None._")
        out.append("")
    else:
        for r in ack_rows:
            out.append(
                f"- **#{r['tid']}** [{r['priority']}/{r['status']}] — {r['subject']}"
            )
            jira_bits = [
                f"`{j['key']}` → **{j['status']}** ({j['assignee'] or 'unassigned'})"
                for j in r["jiras"]
            ]
            out.append(
                f"    - Jira {', '.join(jira_bits)} · ZD idle {r['days_zd']:.0f}d"
            )
        out.append("")

    # Priority groups
    for prio in PRIORITY_ORDER:
        prio_rows = [r for r in rows if (r["priority"] or None) == prio]
        if not prio_rows:
            continue
        label = (prio or "unspecified").capitalize()
        flagged = sum(1 for r in prio_rows if r["flags"])
        out.append(f"## {label} ({len(prio_rows)} ticket(s), {flagged} flagged)")
        out.append("")
        # Sort: flagged first (by flag count desc), then unflagged
        prio_rows.sort(key=lambda r: (-len(r["flags"]), r["tid"]))
        for r in prio_rows:
            flag_tags = " ".join(
                f"`{name}:{val}`" if val else f"`{name}`"
                for name, val in r["flags"]
            ) or "_(no flags)_"
            out.append(f"- **#{r['tid']}** [{r['status']}] — {r['subject']}")
            extras = []
            if r["jiras"]:
                jira_bits = [
                    f"`{j['key']}` ({j['status']}, {j['assignee'] or 'unassigned'})"
                    for j in r["jiras"]
                ]
                extras.append("Jira " + ", ".join(jira_bits))
            if r["days_zd"] is not None:
                extras.append(f"ZD idle {r['days_zd']:.0f}d")
            if r["days_jira"] is not None:
                extras.append(f"Jira idle {r['days_jira']:.0f}d")
            out.append(f"    - {' · '.join(extras)}")
            out.append(f"    - {flag_tags}")
            if r.get("teams_hit_snippet"):
                snippet = r["teams_hit_snippet"][:160]
                out.append(f"    - Teams hit: _{snippet}_")
        out.append("")

    return "\n".join(out)


def summarize_to_stdout(rows: list[dict]) -> None:
    by_flag: dict[str, int] = {}
    for r in rows:
        for name, _ in r["flags"]:
            by_flag[name] = by_flag.get(name, 0) + 1
    print(f"Tickets: {len(rows)} total, {sum(1 for r in rows if r['flags'])} flagged.")
    for name in ("closure_ready", "awaiting_customer_ack", "customer_waiting",
                 "customer_silent", "unassigned_jira", "stale", "resolution_lang"):
        print(f"  {name:22s}: {by_flag.get(name, 0)}")
    print()
    for flag_name, header in (("closure_ready", "Closure-ready"),
                              ("awaiting_customer_ack", "Awaiting customer ack")):
        flagged = [r for r in rows if any(f[0] == flag_name for f in r["flags"])]
        if not flagged:
            continue
        print(f"{header}:")
        for r in flagged:
            jstatus = next((f[1] for f in r["flags"] if f[0] == flag_name), "?")
            print(f"  #{r['tid']:>5}  [{r['priority']}/{r['status']:7s}]  "
                  f"{r['jira_key']:12s}  {jstatus:18s}  {r['subject'][:50]}")
        print()


def main() -> int:
    now = datetime.now(timezone.utc)
    if not TICKETS_DIR.exists():
        print("data/tickets/ not found. Run zd_pull.py first.")
        return 1
    rows = compute_rows(now)
    md = render(rows, now)
    TRIAGE_MD.write_text(md)
    print(f"Wrote {TRIAGE_MD.relative_to(REPO_ROOT)}\n")
    summarize_to_stdout(rows)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
