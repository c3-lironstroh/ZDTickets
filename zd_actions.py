#!/usr/bin/env python3
"""Action queue for pending Zendesk tickets, stale Jira follow-ups, and new activity.

Read-only (no network) commands:
  plan                            Build data/actions/queue.json from local blobs.
  status                          Build data/actions/cards.json + status/<id>.md and
                                  the new-activity flags. First run baselines all tickets.
  seen <ticket-id>                Mark a ticket's current ZD / Jira / Teams activity as seen.
  skip <action-id> [--days N | --forever]
  draft <action-id> --text TEXT   Store a draft override that survives the next plan.

The only write path is:
  send <action-id> [--body TEXT | --body-file PATH] [--dry-run]

send re-reads the live Zendesk ticket or Jira issue first. If it changed since
the plan, it refuses and asks for a refresh. Every write needs an explicit action id.

Rules (thresholds in zd_actions.json):
  jira_followup      Linked Jira not Done and no update for >= jira_followup_days.
  zd_pending_nudge   ZD pending, customer has not replied, pending for >= pending_nudge_days.
  zd_pending_close   ZD pending, customer has not replied, pending for > pending_close_days.
                     Close = public note + status solved.

"Pending since" = first public agent comment after the customer's last comment.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from dotenv import dotenv_values

from zd_digest import RESOLUTION_RE, compute_rows, find_jira_keys
from zd_jira_create import (
    ATLASSIAN_BASE,
    jira_session,
    load_atlassian_creds,
    load_zendesk_creds,
    text_to_adf,
    zd_session,
)


REPO_ROOT = Path(__file__).resolve().parent
DATA_DIR = REPO_ROOT / "data"
TICKETS_DIR = DATA_DIR / "tickets"
JIRA_DIR = DATA_DIR / "jira"
TEAMS_DIR = DATA_DIR / "teams"
ACTIONS_DIR = DATA_DIR / "actions"
STATUS_DIR = ACTIONS_DIR / "status"
QUEUE_JSON = ACTIONS_DIR / "queue.json"
CARDS_JSON = ACTIONS_DIR / "cards.json"
SEEN_JSON = ACTIONS_DIR / "seen.json"
SENT_JSON = ACTIONS_DIR / "sent.json"
SKIPPED_JSON = ACTIONS_DIR / "skipped.json"
DRAFTS_JSON = ACTIONS_DIR / "drafts.json"
PREFS_JSON = ACTIONS_DIR / "prefs.json"
CONFIG_JSON = REPO_ROOT / "zd_actions.json"

ZD_WEB = "https://c3energy.zendesk.com"
AGENT_ROLES = {"agent", "admin"}
END_USER = "end-user"
ZD_STATUS_AFTER = {"zd_pending_nudge": "pending", "zd_pending_close": "solved"}
ACTION_LABELS = {
    "jira_followup": "Send Jira follow-up comment",
    "zd_pending_nudge": "Send ZD follow-up (stays pending)",
    "zd_pending_close": "Send ZD close note and solve",
}
UTC = timezone.utc


class ActionError(Exception):
    """A user-facing refusal: unknown action, stale plan, already sent, and so on."""


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

_TZ_NO_COLON = re.compile(r"([+-]\d{2})(\d{2})$")


def now_utc() -> datetime:
    return datetime.now(UTC)


def parse_ts(value: Any) -> datetime | None:
    """Parse ZD (Z suffix), Graph (Z, ms) and Jira (-0800, ms) timestamps. Naive = UTC."""
    if not value or not isinstance(value, str):
        return None
    s = value.strip().replace("Z", "+00:00")
    s = _TZ_NO_COLON.sub(r"\1:\2", s)
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def iso(dt: datetime | None) -> str | None:
    # Microseconds on purpose: Jira and Graph stamps have milliseconds, and a
    # truncated baseline would make the last seen item look new again.
    return dt.astimezone(UTC).isoformat(timespec="microseconds") if dt else None


def days_since(dt: datetime | None, now: datetime) -> float | None:
    return None if dt is None else (now - dt).total_seconds() / 86400


def ago(dt: datetime | None, now: datetime) -> str:
    d = days_since(dt, now)
    if d is None:
        return "unknown"
    return "today" if d < 1 else f"{d:.0f}d ago"


def read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text())


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, default=str))


def excerpt(text: str, limit: int = 280) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    return text if len(text) <= limit else text[: limit - 3] + "..."


def norm_text(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def html_to_text(raw: str) -> str:
    s = html.unescape(raw or "")
    s = re.sub(r"<br\s*/?>|</p>", "\n", s)
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"[ \t\xa0]+", " ", s).strip()


def adf_to_text(node: Any) -> str:
    """Flatten a Jira ADF document to plain text."""
    if node is None:
        return ""
    if isinstance(node, str):
        return node
    if isinstance(node, list):
        return "".join(adf_to_text(n) for n in node)
    if not isinstance(node, dict):
        return ""
    kind = node.get("type")
    if kind == "text":
        return node.get("text", "")
    if kind == "hardBreak":
        return "\n"
    if kind == "mention":
        return (node.get("attrs") or {}).get("text", "")
    inner = "".join(adf_to_text(c) for c in node.get("content", []))
    if kind in {"paragraph", "heading", "listItem", "blockquote", "codeBlock"}:
        return inner + "\n"
    return inner


def load_config() -> dict[str, Any]:
    if not CONFIG_JSON.exists():
        raise ActionError(f"Missing {CONFIG_JSON.name} at repo root.")
    return json.loads(CONFIG_JSON.read_text())


# ---------------------------------------------------------------------------
# Jira follow-up templates, per-project defaults, quick tags
# ---------------------------------------------------------------------------
#
# Shipped defaults live in zd_actions.json (committed, no personal data).
# Edits made in the UI Settings tab live in data/actions/prefs.json (gitignored,
# holds people's Jira account ids) and are merged over the defaults.

PLACEHOLDERS = ("assignee_tag", "key", "tid", "org", "days", "requester")
_PLACEHOLDER_RE = re.compile(r"\{(" + "|".join(PLACEHOLDERS) + r")\}")
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
_PROJECT_RE = re.compile(r"^(\*|[A-Z][A-Z0-9]{0,19})$")
MAX_TEMPLATE_CHARS = 2000
MAX_TAGS_PER_PROJECT = 30


def render_template(text: str, values: dict[str, Any]) -> str:
    """Replace only the known {placeholders}; any other brace text is left as typed."""
    return _PLACEHOLDER_RE.sub(lambda m: str(values.get(m.group(1), m.group(0))), text)


def jira_template_values(key: str, tid: int, common: dict, age: float,
                         assignee: dict | None) -> dict[str, Any]:
    return {
        "key": key, "tid": tid, "org": common["org"], "days": int(age),
        "requester": common["requester"],
        "assignee_tag": f"@{assignee['name']}" if assignee else "team",
    }


def project_of(key: str | None) -> str:
    """Project prefix of a Jira key: 'IO-9131' -> 'IO'."""
    return key.split("-", 1)[0].upper() if key and "-" in key else ""


def load_prefs() -> dict[str, Any]:
    """Effective {jira_templates, projects}: shipped defaults with prefs.json on top."""
    cfg = load_config()
    eff: dict[str, Any] = {
        "jira_templates": list(cfg.get("jira_templates", [])),
        "projects": {k: dict(v) for k, v in cfg.get("projects", {}).items()},
    }
    prefs = read_json(PREFS_JSON, {})
    if isinstance(prefs.get("jira_templates"), list) and prefs["jira_templates"]:
        eff["jira_templates"] = prefs["jira_templates"]
    for proj, settings in (prefs.get("projects") or {}).items():
        eff["projects"][proj] = {**eff["projects"].get(proj, {}), **settings}
    return eff


def find_template(prefs: dict[str, Any], template_id: str | None) -> dict | None:
    return next((t for t in prefs["jira_templates"] if t["id"] == template_id), None)


def project_settings(prefs: dict[str, Any], project: str) -> dict[str, Any]:
    """Settings for one project; any field it does not set falls back to '*'."""
    merged: dict[str, Any] = {"default_template": None, "recommended": [], "quick_tags": []}
    for source in (prefs["projects"].get("*", {}), prefs["projects"].get(project, {})):
        merged.update({k: v for k, v in source.items() if v is not None})
    return merged


def default_template_id(prefs: dict[str, Any], project: str) -> str | None:
    wanted = project_settings(prefs, project).get("default_template")
    if find_template(prefs, wanted):
        return wanted
    return prefs["jira_templates"][0]["id"] if prefs["jira_templates"] else None


def validate_prefs(data: Any) -> dict[str, Any]:
    """Return a clean {jira_templates, projects} or raise ActionError."""
    if not isinstance(data, dict):
        raise ActionError("Settings must be an object.")
    templates = data.get("jira_templates")
    if not isinstance(templates, list) or not templates:
        raise ActionError("Keep at least one template.")
    clean_templates: list[dict[str, str]] = []
    ids: set[str] = set()
    for t in templates:
        if not isinstance(t, dict):
            raise ActionError("Bad template entry.")
        tid = t.get("id")
        label = str(t.get("label") or "").strip()
        text = str(t.get("text") or "").strip()
        if not isinstance(tid, str) or not _ID_RE.match(tid):
            raise ActionError(f"Bad template id: {tid!r} (use a-z, 0-9, - and _).")
        if tid in ids:
            raise ActionError(f"Duplicate template id: {tid}.")
        if not label or not text:
            raise ActionError(f"Template '{tid}' needs a name and a message.")
        if len(text) > MAX_TEMPLATE_CHARS or len(label) > 80:
            raise ActionError(f"Template '{tid}' is too long.")
        ids.add(tid)
        clean_templates.append({"id": tid, "label": label, "text": text})

    projects = data.get("projects")
    if not isinstance(projects, dict):
        raise ActionError("Missing projects.")
    clean_projects: dict[str, dict[str, Any]] = {}
    for proj, s in projects.items():
        if not isinstance(proj, str) or not _PROJECT_RE.match(proj):
            raise ActionError(f"Bad project key: {proj!r} (use capital letters and digits, or *).")
        if not isinstance(s, dict):
            raise ActionError(f"Bad settings for {proj}.")
        default = s.get("default_template") or None
        if default is not None and default not in ids:
            raise ActionError(f"{proj}: default template '{default}' does not exist.")
        recommended = s.get("recommended") or []
        if not isinstance(recommended, list) or any(r not in ids for r in recommended):
            raise ActionError(f"{proj}: recommended list has an unknown template.")
        tags = s.get("quick_tags") or []
        if not isinstance(tags, list) or len(tags) > MAX_TAGS_PER_PROJECT:
            raise ActionError(f"{proj}: too many quick tags.")
        clean_tags: list[dict[str, str]] = []
        for tag in tags:
            name = str(tag.get("name") or "").strip() if isinstance(tag, dict) else ""
            acct = str(tag.get("accountId") or "").strip() if isinstance(tag, dict) else ""
            if not name or not acct or len(name) > 100 or len(acct) > 100:
                raise ActionError(f"{proj}: each quick tag needs a name and an account id.")
            if all(c["accountId"] != acct for c in clean_tags):
                clean_tags.append({"accountId": acct, "name": name})
        clean_projects[proj] = {
            "default_template": default,
            "recommended": list(dict.fromkeys(recommended)),
            "quick_tags": clean_tags,
        }
    return {"jira_templates": clean_templates, "projects": clean_projects}


def save_prefs(data: Any) -> dict[str, Any]:
    clean = validate_prefs(data)
    write_json(PREFS_JSON, clean)
    return load_prefs()


# ---------------------------------------------------------------------------
# Loading blobs
# ---------------------------------------------------------------------------

def load_tickets() -> dict[int, dict]:
    out: dict[int, dict] = {}
    if TICKETS_DIR.exists():
        for fp in sorted(TICKETS_DIR.glob("*.json")):
            blob = json.loads(fp.read_text())
            tid = (blob.get("ticket") or {}).get("id")
            if tid is not None:
                out[int(tid)] = blob
    return out


def load_jira_blobs() -> dict[str, dict]:
    if not JIRA_DIR.exists():
        return {}
    return {fp.stem: json.loads(fp.read_text()) for fp in JIRA_DIR.glob("*.json")}


def load_teams_threads(tid: int) -> list[dict]:
    return read_json(TEAMS_DIR / f"{tid}.json", []) or []


def user_map(blob: dict) -> dict[Any, dict]:
    return {u.get("id"): u for u in blob.get("users") or []}


def role_of(blob: dict, author_id: Any) -> str | None:
    user = user_map(blob).get(author_id)
    return user.get("role") if user else None


def author_name(blob: dict, author_id: Any) -> str:
    user = user_map(blob).get(author_id)
    return (user or {}).get("name") or "unknown"


def first_name(blob: dict) -> str:
    ticket = blob.get("ticket") or {}
    requester = user_map(blob).get(ticket.get("requester_id")) or {}
    name = (requester.get("name") or "").strip()
    return name.split()[0] if name else "there"


def org_name(blob: dict) -> str:
    ticket = blob.get("ticket") or {}
    for org in blob.get("organizations") or []:
        if org.get("id") == ticket.get("organization_id"):
            return org.get("name") or "the customer"
    return "the customer"


def zd_url(tid: int) -> str:
    return f"{ZD_WEB}/agent/tickets/{tid}"


def comment_ts(c: dict) -> datetime | None:
    return parse_ts(c.get("created_at"))


def sorted_comments(blob: dict) -> list[dict]:
    floor = datetime.min.replace(tzinfo=UTC)
    return sorted(blob.get("comments") or [], key=lambda c: comment_ts(c) or floor)


def comment_text(c: dict) -> str:
    return (c.get("plain_body") or c.get("body") or "").strip()


def jira_fields(jb: dict | None) -> dict:
    return (jb or {}).get("fields") or {}


def jira_status_name(jb: dict | None) -> str | None:
    return (jira_fields(jb).get("status") or {}).get("name")


def jira_category(jb: dict | None) -> str | None:
    return ((jira_fields(jb).get("status") or {}).get("statusCategory") or {}).get("key")


def jira_assignee(jb: dict | None) -> str:
    return (jira_fields(jb).get("assignee") or {}).get("displayName") or "unassigned"


def jira_comments(jb: dict | None) -> list[dict]:
    return ((jira_fields(jb).get("comment") or {}).get("comments")) or []


def jira_url(key: str) -> str:
    return f"{ATLASSIAN_BASE}/browse/{key}"


# ---------------------------------------------------------------------------
# Pending timeline and rules
# ---------------------------------------------------------------------------

def pending_timeline(blob: dict, now: datetime) -> tuple[datetime | None, datetime | None, bool]:
    """Return (pending_since, last_agent_public_at, customer_replied).

    pending_since = first public agent comment after the customer's last comment
                    (when the ticket started waiting on the customer). Used for the
                    total pending time.
    last_agent_public_at = our most recent public reply, of any kind. Used for
                    nudge timing and the close quiet period, so a fresh message
                    is never followed up or closed the same day.
    customer_replied = customer commented and no agent public reply came after it.
    """
    ticket = blob.get("ticket") or {}
    stamped = []
    for c in blob.get("comments") or []:
        stamped.append((comment_ts(c), role_of(blob, c.get("author_id")), bool(c.get("public"))))
    customer_times = [ts for ts, role, _ in stamped if ts and role == END_USER]
    last_customer = max(customer_times) if customer_times else None
    agent_public = [ts for ts, role, public in stamped if ts and role in AGENT_ROLES and public]
    agent_after = [ts for ts in agent_public if last_customer is None or ts > last_customer]
    last_agent = max(agent_public) if agent_public else None
    if agent_after:
        since = min(agent_after)
    elif last_customer:
        since = last_customer
    else:
        since = parse_ts(ticket.get("created_at"))
    replied = bool(last_customer) and not agent_after
    return since, last_agent, replied


def already_sent(sent: list[dict], kind: str, tid: int, key: str | None,
                 within_days: float | None, now: datetime) -> bool:
    for rec in sent:
        if rec.get("type") != kind or rec.get("ticket_id") != tid:
            continue
        if key is not None and rec.get("jira_key") != key:
            continue
        if within_days is None:
            return True
        sent_at = parse_ts(rec.get("sent_at"))
        if sent_at and (now - sent_at).total_seconds() / 86400 <= within_days:
            return True
    return False


def render_draft(cfg: dict[str, Any], template: str, values: dict[str, Any]) -> str:
    return cfg["templates"][template].format(**values)


def jira_assignee_ref(jb: dict | None) -> dict | None:
    """The assignee as a mentionable {accountId, name}, or None when unassigned."""
    a = jira_fields(jb).get("assignee") or {}
    if a.get("accountId") and a.get("displayName"):
        return {"accountId": a["accountId"], "name": a["displayName"]}
    return None


def _mention_index(mentions: list[dict] | None) -> dict[str, dict]:
    return {
        m["name"]: m for m in (mentions or [])
        if isinstance(m, dict) and m.get("accountId") and m.get("name")
    }


def _mention_pattern(by_name: dict[str, dict]) -> re.Pattern[str]:
    # Longest names first, so '@Ravi Khadka' wins over '@Ravi'.
    names = sorted(by_name, key=len, reverse=True)
    return re.compile("(" + "|".join(re.escape("@" + n) for n in names) + r")(?!\w)")


def text_to_adf_with_mentions(text: str, mentions: list[dict] | None) -> dict[str, Any]:
    """Like text_to_adf, but turns each '@Name' that is still in the text into a Jira mention.

    Only mentions whose '@Name' appears in the body are converted, so deleting the
    tag from the draft also drops the mention.
    """
    doc = text_to_adf(text)
    by_name = _mention_index(mentions)
    if not by_name:
        return doc
    pattern = _mention_pattern(by_name)
    for block in doc["content"]:
        rebuilt: list[dict[str, Any]] = []
        for node in block.get("content", []):
            if node.get("type") != "text":
                rebuilt.append(node)
                continue
            for i, part in enumerate(pattern.split(node["text"])):
                if not part:
                    continue
                if i % 2 == 1:  # a captured '@Name'
                    ref = by_name[part[1:]]
                    rebuilt.append({"type": "mention",
                                    "attrs": {"id": ref["accountId"], "text": part}})
                else:
                    rebuilt.append({"type": "text", "text": part})
        block["content"] = rebuilt
    return doc


def mentioned_names(text: str, mentions: list[dict] | None) -> list[str]:
    """Names from mentions that are actually present as '@Name' in the text."""
    by_name = _mention_index(mentions)
    if not by_name:
        return []
    found: list[str] = []
    for match in _mention_pattern(by_name).findall(text):
        if match[1:] not in found:
            found.append(match[1:])
    return found


def make_action(kind: str, tid: int, key: str | None, common: dict, *, reason: str,
                age: float, snapshot: dict, template: str, values: dict,
                cfg: dict, now: datetime, drafts: dict, extra: dict | None = None,
                text: str | None = None) -> dict:
    aid = f"{kind}-{tid}" if key is None else f"{kind}-{tid}-{key}"
    # `text` is a ready-rendered default (Jira templates); ZD uses cfg["templates"].
    default_draft = text if text is not None else render_draft(cfg, template, values)
    return {
        "id": aid,
        "type": kind,
        "ticket_id": tid,
        "jira_key": key,
        **common,
        **(extra or {}),
        "age_days": round(age, 1),
        "reason": reason,
        "draft": drafts.get(aid, default_draft),
        "default_draft": default_draft,
        "snapshot": snapshot,
        "jira_url": jira_url(key) if key else None,
        "created_at": iso(now),
    }


def plan_actions(now: datetime, cfg: dict[str, Any], tickets: dict[int, dict],
                 jira_blobs: dict[str, dict], sent: list[dict], drafts: dict,
                 prefs: dict[str, Any]) -> list[dict]:
    actions: list[dict] = []
    for tid in sorted(tickets):
        blob = tickets[tid]
        ticket = blob["ticket"]
        common = {
            "subject": ticket.get("subject") or "(no subject)",
            "priority": ticket.get("priority") or "normal",
            "zd_status": ticket.get("status"),
            "org": org_name(blob),
            "requester": first_name(blob),
            "zd_url": zd_url(tid),
        }

        if ticket.get("status") == "pending":
            since, last_agent, replied = pending_timeline(blob, now)
            total = days_since(since, now) or 0.0
            quiet = days_since(last_agent, now)
            if quiet is None:
                quiet = total
            snapshot = {"zd_updated_at": ticket.get("updated_at"), "zd_status": ticket.get("status")}
            values = {"name": common["requester"]}
            if not replied:
                if total > cfg["pending_close_days"] and quiet >= cfg["close_quiet_days"]:
                    if not already_sent(sent, "zd_pending_close", tid, None, None, now):
                        actions.append(make_action(
                            "zd_pending_close", tid, None, common,
                            reason=(f"ZD pending {total:.1f} days (limit {cfg['pending_close_days']}); "
                                    f"our last reply was {quiet:.1f} days ago, customer has not replied"),
                            age=total, snapshot=snapshot, template="zd_close", values=values,
                            cfg=cfg, now=now, drafts=drafts))
                elif quiet >= cfg["pending_nudge_days"]:
                    if not already_sent(sent, "zd_pending_nudge", tid, None, cfg["cooldown_days"], now):
                        actions.append(make_action(
                            "zd_pending_nudge", tid, None, common,
                            reason=(f"ZD pending {total:.1f} days; our last reply was {quiet:.1f} days ago, "
                                    "customer has not replied"),
                            age=total, snapshot=snapshot, template="zd_nudge", values=values,
                            cfg=cfg, now=now, drafts=drafts))

        for key in find_jira_keys(ticket):
            jb = jira_blobs.get(key)
            if not jb or jira_category(jb) == "done":
                continue
            updated = parse_ts(jira_fields(jb).get("updated"))
            age = days_since(updated, now)
            if age is None or age < cfg["jira_followup_days"]:
                continue
            if already_sent(sent, "jira_followup", tid, key, cfg["cooldown_days"], now):
                continue
            assignee = jira_assignee_ref(jb)
            project = project_of(key)
            template_id = default_template_id(prefs, project)
            values = jira_template_values(key, tid, common, age, assignee)
            tpl = find_template(prefs, template_id)
            actions.append(make_action(
                "jira_followup", tid, key, common,
                reason=f"Jira {key} ({jira_status_name(jb)}) has had no update for {age:.1f} days",
                age=age,
                snapshot={"jira_updated": jira_fields(jb).get("updated"), "jira_key": key},
                template="", values=values,
                cfg=cfg, now=now, drafts=drafts,
                text=render_template(tpl["text"], values) if tpl else "",
                extra={"assignee": assignee, "mentions": [assignee] if assignee else [],
                       "project": project, "template": template_id, "days": values["days"]}))
    return actions


def visible_actions(actions: list[dict], skipped: dict, now: datetime) -> list[dict]:
    out = []
    for a in actions:
        until = skipped.get(a["id"])
        if until == "forever":
            continue
        until_dt = parse_ts(until) if until else None
        if until_dt and until_dt > now:
            continue
        out.append(a)
    return out


# ---------------------------------------------------------------------------
# Activity: baseline marks, new items, suggestions
# ---------------------------------------------------------------------------

def current_marks(blob: dict, jira_blobs: dict[str, dict], threads: list[dict], now: datetime) -> dict:
    """Latest timestamps present on disk right now. Stored as the 'seen' baseline."""
    ticket = blob.get("ticket") or {}
    zd_times = [comment_ts(c) for c in blob.get("comments") or []]
    zd_max = max((t for t in zd_times if t), default=None)

    team_times: list[datetime | None] = []
    for th in threads:
        if "error" in th:
            continue
        team_times.append(parse_ts((th.get("message") or {}).get("createdDateTime")))
        team_times += [parse_ts(r.get("createdDateTime")) for r in th.get("replies") or []]
    teams_max = max((t for t in team_times if t), default=None)

    jira: dict[str, dict] = {}
    for key in find_jira_keys(ticket):
        jb = jira_blobs.get(key)
        if not jb:
            continue
        stamps = [parse_ts(c.get("created")) for c in jira_comments(jb)]
        at = max((s for s in stamps if s), default=None) or parse_ts(jira_fields(jb).get("updated"))
        jira[key] = {"at": iso(at), "status": jira_status_name(jb)}

    return {"zd": iso(zd_max), "teams": iso(teams_max), "jira": jira}


def my_identity(tickets: dict[int, dict], jira_blobs: dict[str, dict]) -> dict[str, Any]:
    """Who I am in each system, worked out offline from .env and the blobs on disk.

    - Zendesk: users in the ticket blobs whose email is my ZENDESK_EMAIL (their ids).
    - Jira: comment authors whose emailAddress is my email (their account ids).
    - Teams: the Graph sender has a display name only, so match on my Zendesk name.

    When nothing can be identified the sets are empty and nothing gets filtered out,
    so the failure mode is "show too much", never "hide a real update".
    """
    env = dotenv_values(REPO_ROOT / ".env")
    emails = {str(e).strip().lower() for e in (env.get("ZENDESK_EMAIL"), env.get("ATLASSIAN_EMAIL")) if e}
    zd_ids: set[Any] = set()
    names: set[str] = set()
    jira_ids: set[str] = set()
    for blob in tickets.values():
        for uid, user in user_map(blob).items():
            if (user.get("email") or "").lower() in emails:
                zd_ids.add(uid)
                if user.get("name"):
                    names.add(user["name"].strip().lower())
    for jb in jira_blobs.values():
        for c in jira_comments(jb):
            author = c.get("author") or {}
            if (author.get("emailAddress") or "").lower() in emails and author.get("accountId"):
                jira_ids.add(author["accountId"])
    return {"emails": emails, "zd_ids": zd_ids, "names": names, "jira_ids": jira_ids}


def _is_me_zd(me: dict | None, author_id: Any) -> bool:
    return bool(me) and author_id in me["zd_ids"]


def _is_me_jira(me: dict | None, author: dict | None) -> bool:
    if not me or not author:
        return False
    return (author.get("accountId") in me["jira_ids"]
            or (author.get("emailAddress") or "").lower() in me["emails"])


def _is_me_teams(me: dict | None, reply: dict) -> bool:
    if not me or not me["names"]:
        return False
    name = ((((reply.get("from") or {}).get("user")) or {}).get("displayName") or "").strip().lower()
    return bool(name) and name in me["names"]


def is_our_zd_echo(text: str, tid: int, sent: list[dict]) -> bool:
    target = norm_text(text)
    return any(
        rec.get("ticket_id") == tid and rec.get("body_norm") and rec["body_norm"] == target
        for rec in sent
    )


def is_our_jira_echo(comment_id: Any, key: str, sent: list[dict]) -> bool:
    return any(
        rec.get("jira_key") == key and str(rec.get("comment_id")) == str(comment_id)
        for rec in sent
    )


def zd_suggestion(role: str | None, public: bool, status: str | None) -> str:
    if role == END_USER:
        if status == "pending":
            return "Customer replied on a pending ticket: read it, reply, and set the ticket to open"
        return "Customer replied: read it and reply on ZD"
    if not public:
        return "Internal note added: read it, no customer action unless it asks for one"
    return "New public agent reply: check it is still accurate"


def jira_suggestion(text: str) -> str:
    if RESOLUTION_RE.search(text):
        return "Jira mentions a fix or release: verify it, then prepare the customer update"
    if "?" in text or re.search(r"\b(please|can you|could you|need|provide|share)\b", text, re.I):
        return "Jira asks for information: relay the question to the customer on ZD"
    return "Jira comment: read it and decide whether the customer needs an update"


def activity_items(blob: dict, jira_blobs: dict[str, dict], threads: list[dict],
                   seen: dict, sent: list[dict], tid: int,
                   me: dict | None = None) -> list[dict]:
    """New items since `seen`. Anything I wrote myself (ZD, Jira or Teams) is left out;
    updates from anyone else are all kept."""
    ticket = blob.get("ticket") or {}
    items: list[dict] = []

    zd_since = parse_ts(seen.get("zd"))
    if zd_since:
        for c in sorted_comments(blob):
            ts = comment_ts(c)
            if not ts or ts <= zd_since:
                continue
            if _is_me_zd(me, c.get("author_id")):
                continue
            text = comment_text(c)
            if is_our_zd_echo(text, tid, sent):
                continue
            role = role_of(blob, c.get("author_id"))
            public = bool(c.get("public"))
            items.append({
                "source": "zendesk", "kind": "public comment" if public else "internal note",
                "when": iso(ts), "author": author_name(blob, c.get("author_id")),
                "role": role, "public": public, "excerpt": excerpt(text),
                "suggestion": zd_suggestion(role, public, ticket.get("status")),
            })

    seen_jira = seen.get("jira") or {}
    for key in find_jira_keys(ticket):
        jb = jira_blobs.get(key)
        if not jb:
            continue
        prev = seen_jira.get(key) or {}
        prev_at = parse_ts(prev.get("at"))
        if prev_at:
            for c in jira_comments(jb):
                ts = parse_ts(c.get("created"))
                if not ts or ts <= prev_at or is_our_jira_echo(c.get("id"), key, sent):
                    continue
                if _is_me_jira(me, c.get("author")):
                    continue
                text = adf_to_text(c.get("body")).strip()
                items.append({
                    "source": "jira", "kind": f"comment on {key}", "when": iso(ts),
                    "author": (c.get("author") or {}).get("displayName") or "unknown",
                    "role": None, "public": None, "excerpt": excerpt(text),
                    "suggestion": jira_suggestion(text),
                })
        cur_status = jira_status_name(jb)
        if prev.get("status") and cur_status and cur_status != prev.get("status"):
            when = parse_ts(jira_fields(jb).get("updated"))
            resolved = jira_category(jb) == "done"
            items.append({
                "source": "jira", "kind": f"status change on {key}", "when": iso(when),
                "author": jira_assignee(jb), "role": None, "public": None,
                "excerpt": f"{prev.get('status')} -> {cur_status}",
                "suggestion": (
                    "Jira moved to Done: confirm the fix, then send the ZD close note or solve"
                    if resolved else "Jira status changed: consider a customer update"
                ),
            })

    teams_since = parse_ts(seen.get("teams"))
    if teams_since:
        for th in threads:
            if "error" in th:
                continue
            for r in th.get("replies") or []:
                ts = parse_ts(r.get("createdDateTime"))
                if not ts or ts <= teams_since:
                    continue
                if _is_me_teams(me, r):
                    continue
                text = html_to_text((r.get("body") or {}).get("content", ""))
                hit = RESOLUTION_RE.search(text)
                items.append({
                    "source": "teams", "kind": "Teams reply", "when": iso(ts),
                    "author": (((r.get("from") or {}).get("user")) or {}).get("displayName") or "unknown",
                    "role": None, "public": None, "excerpt": excerpt(text),
                    "suggestion": (
                        "Teams thread mentions a fix or release: confirm in Jira, then update the customer"
                        if hit else "New Teams reply: read the thread"
                    ),
                })

    items.sort(key=lambda i: i["when"] or "")
    return items


# ---------------------------------------------------------------------------
# Status cards
# ---------------------------------------------------------------------------

def jira_snapshot(key: str, jb: dict | None, now: datetime) -> dict:
    if not jb:
        return {"key": key, "url": jira_url(key), "missing": True}
    comments = jira_comments(jb)
    last = max(comments, key=lambda c: parse_ts(c.get("created")) or datetime.min.replace(tzinfo=UTC), default=None)
    updated = parse_ts(jira_fields(jb).get("updated"))
    return {
        "key": key,
        "url": jira_url(key),
        "missing": False,
        "summary": jira_fields(jb).get("summary"),
        "status": jira_status_name(jb),
        "category": jira_category(jb),
        "assignee": jira_assignee(jb),
        "assigned": bool(jira_fields(jb).get("assignee")),
        "updated": iso(updated),
        "updated_ago": ago(updated, now),
        "last_comment": None if not last else {
            "author": (last.get("author") or {}).get("displayName") or "unknown",
            "created": last.get("created"),
            "excerpt": excerpt(adf_to_text(last.get("body")).strip()),
        },
    }


def teams_snapshot(threads: list[dict]) -> list[dict]:
    out = []
    for th in threads:
        if "error" in th:
            out.append({"error": True, "source_url": th.get("source_url")})
            continue
        msg = th.get("message") or {}
        replies = th.get("replies") or []
        last = replies[-1] if replies else None
        hit = None
        for r in replies:
            m = RESOLUTION_RE.search(html_to_text((r.get("body") or {}).get("content", "")))
            if m:
                hit = m.group()
        out.append({
            "error": False,
            "source_url": th.get("source_url"),
            "subject": msg.get("subject") or "(no subject)",
            "reply_count": len(replies),
            "resolution_hit": hit,
            "last_reply": None if not last else {
                "author": (((last.get("from") or {}).get("user")) or {}).get("displayName") or "unknown",
                "created": last.get("createdDateTime"),
                "excerpt": excerpt(html_to_text((last.get("body") or {}).get("content", ""))),
            },
        })
    return out


def build_card(tid: int, blob: dict, jira_blobs: dict[str, dict], threads: list[dict],
               items: list[dict], actions: list[dict], flags: list[tuple[str, str]],
               now: datetime) -> dict:
    ticket = blob["ticket"]
    updated = parse_ts(ticket.get("updated_at"))
    since, last_agent, replied = pending_timeline(blob, now)
    recent = []
    for c in sorted_comments(blob)[-3:]:
        recent.append({
            "created": c.get("created_at"),
            "author": author_name(blob, c.get("author_id")),
            "role": role_of(blob, c.get("author_id")),
            "public": bool(c.get("public")),
            "excerpt": excerpt(comment_text(c)),
        })
    jira = [jira_snapshot(k, jira_blobs.get(k), now) for k in find_jira_keys(ticket)]
    teams = teams_snapshot(threads)

    parts = [f"ZD {ticket.get('status')}, last update {ago(updated, now)}"]
    if ticket.get("status") == "pending" and since:
        pending_days = days_since(since, now) or 0.0
        quiet_days = days_since(last_agent, now)
        quiet_txt = f", our last reply {quiet_days:.0f}d ago" if quiet_days is not None else ""
        parts.append(f"pending {pending_days:.0f}d{quiet_txt}" + (" (customer replied)" if replied else ""))
    for j in jira:
        if j.get("missing"):
            parts.append(f"Jira {j['key']} not on disk")
        else:
            parts.append(f"Jira {j['key']} {j['status']} ({j['assignee']}), updated {j['updated_ago']}")
    if teams:
        parts.append(f"Teams {len(teams)} thread(s), {sum(t.get('reply_count', 0) for t in teams)} replies")

    next_steps: list[str] = []
    for it in items:
        if it["suggestion"] not in next_steps:
            next_steps.append(it["suggestion"])
    for a in actions:
        label = ACTION_LABELS.get(a["type"], a["type"])
        if label not in next_steps:
            next_steps.append(label)

    return {
        "ticket_id": tid,
        "subject": ticket.get("subject") or "(no subject)",
        "priority": ticket.get("priority") or "normal",
        "zd_status": ticket.get("status"),
        "requester": first_name(blob),
        "org": org_name(blob),
        "zd_url": zd_url(tid),
        "zd_updated_at": ticket.get("updated_at"),
        "zd_updated_ago": ago(updated, now),
        "pending_since": iso(since) if ticket.get("status") == "pending" else None,
        "last_agent_reply": iso(last_agent),
        "customer_replied": replied,
        "zd_recent": recent,
        "jira": jira,
        "teams": teams,
        "flags": [{"name": n, "detail": d} for n, d in flags],
        "new_activity": items,
        "actions": [a["id"] for a in actions],
        "latest_status": " | ".join(parts),
        "next_step": "; ".join(next_steps) if next_steps else "No action needed",
    }


def render_status_md(card: dict) -> str:
    lines = [
        f"# ZD #{card['ticket_id']} - {card['subject']}",
        "",
        f"- ZD: {card['zd_url']} ({card['zd_status']}, priority {card['priority']}, {card['org']})",
        f"- Latest status: {card['latest_status']}",
        f"- Next step: {card['next_step']}",
        "",
    ]
    if card["new_activity"]:
        lines += ["## New since last seen", ""]
        for it in card["new_activity"]:
            lines.append(f"- [{it['source']}] {it['when']} {it['author']}: {it['excerpt']}")
            lines.append(f"  - Suggested: {it['suggestion']}")
        lines.append("")
    lines += ["## Zendesk (last 3 comments)", ""]
    for c in card["zd_recent"]:
        vis = "public" if c["public"] else "internal"
        lines.append(f"- {c['created']} {c['author']} ({c['role']}, {vis}): {c['excerpt']}")
    lines.append("")
    if card["jira"]:
        lines += ["## Jira", ""]
        for j in card["jira"]:
            if j.get("missing"):
                lines.append(f"- {j['key']}: no blob on disk")
                continue
            lines.append(f"- {j['key']} [{j['status']}] {j['summary']} - {j['assignee']}, updated {j['updated_ago']}")
            if j["last_comment"]:
                lc = j["last_comment"]
                lines.append(f"  - Last comment {lc['author']} ({lc['created']}): {lc['excerpt']}")
        lines.append("")
    if card["teams"]:
        lines += ["## Teams", ""]
        for t in card["teams"]:
            if t.get("error"):
                lines.append(f"- {t['source_url']}: fetch error")
                continue
            lines.append(f"- {t['subject']} ({t['reply_count']} replies)")
            if t["last_reply"]:
                lr = t["last_reply"]
                lines.append(f"  - Last reply {lr['author']} ({lr['created']}): {lr['excerpt']}")
        lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Commands (also used by zd_ui.py)
# ---------------------------------------------------------------------------

def build_plan(now: datetime | None = None) -> dict[str, Any]:
    now = now or now_utc()
    cfg = load_config()
    tickets = load_tickets()
    jira_blobs = load_jira_blobs()
    sent = read_json(SENT_JSON, [])
    drafts = read_json(DRAFTS_JSON, {})
    skipped = read_json(SKIPPED_JSON, {})

    prefs = load_prefs()

    actions = visible_actions(
        plan_actions(now, cfg, tickets, jira_blobs, sent, drafts, prefs), skipped, now)
    payload = {"generated_at": iso(now), "actions": actions}
    write_json(QUEUE_JSON, payload)
    return payload


def render_action_draft(action_id: str, template_id: str) -> dict[str, Any]:
    """Re-render a queued Jira follow-up with another template (nothing is saved)."""
    action = next((a for a in read_json(QUEUE_JSON, {}).get("actions", [])
                   if a["id"] == action_id), None)
    if not action:
        raise ActionError(f"Unknown action {action_id}. Refresh the plan.")
    if action["type"] != "jira_followup":
        raise ActionError("Templates only apply to Jira follow-ups.")
    prefs = load_prefs()
    tpl = find_template(prefs, template_id)
    if not tpl:
        raise ActionError(f"Unknown template {template_id}.")
    values = jira_template_values(action["jira_key"], action["ticket_id"], action,
                                  action.get("days", int(action["age_days"])), action.get("assignee"))
    return {"template": template_id, "draft": render_template(tpl["text"], values)}


def build_status(now: datetime | None = None) -> dict[str, Any]:
    now = now or now_utc()
    tickets = load_tickets()
    jira_blobs = load_jira_blobs()
    sent = read_json(SENT_JSON, [])
    seen = read_json(SEEN_JSON, {})
    queue = read_json(QUEUE_JSON, {}).get("actions", [])
    flags_by_tid = {r["tid"]: r.get("flags", []) for r in compute_rows(now)}

    me = my_identity(tickets, jira_blobs)

    baselined: list[int] = []
    cards: list[dict] = []
    for tid, blob in sorted(tickets.items()):
        threads = load_teams_threads(tid)
        marks = current_marks(blob, jira_blobs, threads, now)
        if str(tid) not in seen:
            seen[str(tid)] = marks
            baselined.append(tid)
        items = activity_items(blob, jira_blobs, threads, seen[str(tid)], sent, tid, me)
        actions = [a for a in queue if a["ticket_id"] == tid]
        card = build_card(tid, blob, jira_blobs, threads, items, actions,
                          flags_by_tid.get(tid, []), now)
        cards.append(card)
        STATUS_DIR.mkdir(parents=True, exist_ok=True)
        (STATUS_DIR / f"{tid}.md").write_text(render_status_md(card))

    write_json(SEEN_JSON, seen)
    cards.sort(key=lambda c: (-len(c["new_activity"]), c["ticket_id"]))
    payload = {"generated_at": iso(now), "cards": cards}
    write_json(CARDS_JSON, payload)
    return {"cards": len(cards), "new_activity": sum(1 for c in cards if c["new_activity"]),
            "baselined": baselined}


def mark_seen(tid: int) -> None:
    tickets = load_tickets()
    if tid not in tickets:
        raise ActionError(f"ZD #{tid} is not in the open queue data.")
    seen = read_json(SEEN_JSON, {})
    seen[str(tid)] = current_marks(tickets[tid], load_jira_blobs(), load_teams_threads(tid), now_utc())
    write_json(SEEN_JSON, seen)


def skip_action(action_id: str, days: float | None = None, forever: bool = False) -> None:
    cfg = load_config()
    skipped = read_json(SKIPPED_JSON, {})
    if forever:
        skipped[action_id] = "forever"
    else:
        span = days if days is not None else cfg["skip_default_days"]
        skipped[action_id] = iso(now_utc() + timedelta(days=span))
    write_json(SKIPPED_JSON, skipped)
    queue = read_json(QUEUE_JSON, {"actions": []})
    queue["actions"] = [a for a in queue.get("actions", []) if a["id"] != action_id]
    write_json(QUEUE_JSON, queue)


def set_draft(action_id: str, text: str) -> None:
    drafts = read_json(DRAFTS_JSON, {})
    drafts[action_id] = text
    write_json(DRAFTS_JSON, drafts)
    queue = read_json(QUEUE_JSON, {"actions": []})
    for a in queue.get("actions", []):
        if a["id"] == action_id:
            a["draft"] = text
    write_json(QUEUE_JSON, queue)


def _live_check(action: dict, zd, jira, api: str) -> None:
    """Re-read the live ticket or issue. Refuse if it changed since the plan."""
    snap = action.get("snapshot") or {}
    if action["type"] == "jira_followup":
        key = action["jira_key"]
        resp = jira.get(f"{ATLASSIAN_BASE}/rest/api/3/issue/{key}",
                        params={"fields": "status,updated"}, timeout=30)
        if not resp.ok:
            raise ActionError(f"Jira {key} lookup failed: HTTP {resp.status_code}")
        fields = resp.json().get("fields") or {}
        if fields.get("updated") != snap.get("jira_updated"):
            raise ActionError(f"Jira {key} changed since the plan. Run refresh, then plan again.")
        if ((fields.get("status") or {}).get("statusCategory") or {}).get("key") == "done":
            raise ActionError(f"Jira {key} is now Done. Nothing to follow up.")
        return
    tid = action["ticket_id"]
    resp = zd.get(f"{api}/tickets/{tid}.json", timeout=30)
    if not resp.ok:
        raise ActionError(f"ZD #{tid} lookup failed: HTTP {resp.status_code}")
    live = resp.json().get("ticket") or {}
    if live.get("updated_at") != snap.get("zd_updated_at") or live.get("status") != snap.get("zd_status"):
        raise ActionError(f"ZD #{tid} changed since the plan (status {live.get('status')}). "
                          "Run refresh, then plan again.")


def search_jira_users(issue_key: str, query: str) -> list[dict]:
    """Users who can see the issue (so they can be @-mentioned). Read-only Jira call."""
    if not re.match(r"^[A-Z][A-Z0-9]+-\d+$", issue_key or ""):
        raise ActionError("Not a Jira issue key.")
    query = (query or "").strip()
    if len(query) < 2:
        return []
    email, token = load_atlassian_creds()
    resp = jira_session(email, token).get(
        f"{ATLASSIAN_BASE}/rest/api/3/user/viewissue/search",
        params={"issueKey": issue_key, "query": query, "maxResults": 10},
        timeout=30,
    )
    if not resp.ok:
        raise ActionError(f"Jira user search failed: HTTP {resp.status_code}")
    return [
        {"accountId": u["accountId"], "name": u["displayName"]}
        for u in resp.json()
        if u.get("accountId") and u.get("displayName")
        and u.get("active", True) and u.get("accountType", "atlassian") == "atlassian"
    ]


def send_action(action_id: str, body: str | None = None, dry_run: bool = False,
                mentions: list[dict] | None = None) -> dict[str, Any]:
    """Send one approved action. `mentions` ([{accountId, name}]) only affects Jira comments;
    when omitted, the action's own default mentions (the assignee) are used."""
    if mentions is not None and not isinstance(mentions, list):
        raise ActionError("mentions must be a list of {accountId, name}.")
    queue = read_json(QUEUE_JSON, {"actions": []}).get("actions", [])
    action = next((a for a in queue if a["id"] == action_id), None)
    if action is None:
        raise ActionError(f"Unknown or expired action {action_id!r}. Run plan first.")
    sent = read_json(SENT_JSON, [])
    if any(rec.get("action_id") == action_id for rec in sent):
        raise ActionError(f"{action_id} was already sent.")

    text = (body if body is not None else action["draft"]).strip()
    if not text:
        raise ActionError("Refusing to send an empty message.")

    subdomain, zd_email, zd_token = load_zendesk_creds()
    api = f"https://{subdomain}.zendesk.com/api/v2"
    atl_email, atl_token = load_atlassian_creds()
    zd = zd_session(zd_email, zd_token)
    jira = jira_session(atl_email, atl_token)
    _live_check(action, zd, jira, api)

    tagged: list[str] = []
    if action["type"] == "jira_followup":
        key = action["jira_key"]
        mention_list = mentions if mentions is not None else (action.get("mentions") or [])
        tagged = mentioned_names(text, mention_list)
        adf = text_to_adf_with_mentions(text, mention_list)
        plan = {"method": "POST", "url": f"{ATLASSIAN_BASE}/rest/api/3/issue/{key}/comment",
                "payload": {"body": adf}, "mentioned": tagged}
        if dry_run:
            return {"dry_run": True, **plan}
        resp = jira.post(plan["url"], json={"body": adf}, timeout=30)
        if not resp.ok:
            raise ActionError(f"Jira HTTP {resp.status_code}: {resp.text[:200]}")
        comment_id = resp.json().get("id")
        record = {"jira_key": key, "comment_id": comment_id}
    else:
        tid = action["ticket_id"]
        status = ZD_STATUS_AFTER[action["type"]]
        payload = {"ticket": {"status": status, "comment": {"body": text, "public": True}}}
        plan = {"method": "PUT", "url": f"{api}/tickets/{tid}.json", "payload": payload}
        if dry_run:
            return {"dry_run": True, **plan}
        resp = zd.put(plan["url"], json=payload, timeout=30)
        if not resp.ok:
            raise ActionError(f"ZD HTTP {resp.status_code}: {resp.text[:200]}")
        record = {"jira_key": None, "comment_id": None}

    entry = {
        "action_id": action_id,
        "type": action["type"],
        "ticket_id": action["ticket_id"],
        "jira_key": record["jira_key"],
        "comment_id": record["comment_id"],
        "sent_at": iso(now_utc()),
        "body": text,
        "body_norm": norm_text(text) if action["type"] != "jira_followup" else None,
        "mentioned": tagged,
    }
    sent.append(entry)
    write_json(SENT_JSON, sent)
    queue = read_json(QUEUE_JSON, {"actions": []})
    queue["actions"] = [a for a in queue.get("actions", []) if a["id"] != action_id]
    write_json(QUEUE_JSON, queue)
    return {"dry_run": False, "sent": entry}


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def cmd_plan(_: argparse.Namespace) -> int:
    payload = build_plan()
    actions = payload["actions"]
    print(f"Queue: {len(actions)} action(s) -> {QUEUE_JSON.relative_to(REPO_ROOT)}")
    for a in actions:
        print(f"  {a['id']:28} {a['type']:18} {a['reason']}")
    return 0


def cmd_status(_: argparse.Namespace) -> int:
    result = build_status()
    print(f"Cards: {result['cards']}, with new activity: {result['new_activity']}")
    if result["baselined"]:
        print(f"Baselined as seen (first run): {len(result['baselined'])} ticket(s)")
    return 0


def cmd_seen(args: argparse.Namespace) -> int:
    mark_seen(args.ticket)
    print(f"Marked ZD #{args.ticket} as seen.")
    return 0


def cmd_skip(args: argparse.Namespace) -> int:
    skip_action(args.action, days=args.days, forever=args.forever)
    if args.forever:
        span = "forever"
    else:
        span = f"{args.days or load_config()['skip_default_days']} days"
    print(f"Skipped {args.action} ({span}).")
    return 0


def cmd_draft(args: argparse.Namespace) -> int:
    set_draft(args.action, args.text)
    print(f"Draft saved for {args.action}.")
    return 0


def cmd_send(args: argparse.Namespace) -> int:
    body = None
    if args.body_file:
        body = Path(args.body_file).read_text()
    elif args.body is not None:
        body = args.body
    result = send_action(args.action, body=body, dry_run=args.dry_run)
    print(json.dumps(result, indent=2, default=str))
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("plan", help="Build the action queue (no network)").set_defaults(func=cmd_plan)
    sub.add_parser("status", help="Build status cards + new activity (no network)").set_defaults(func=cmd_status)

    s = sub.add_parser("seen", help="Mark a ticket's current activity as seen")
    s.add_argument("ticket", type=int)
    s.set_defaults(func=cmd_seen)

    s = sub.add_parser("skip", help="Hide an action for a while")
    s.add_argument("action")
    group = s.add_mutually_exclusive_group()
    group.add_argument("--days", type=float)
    group.add_argument("--forever", action="store_true")
    s.set_defaults(func=cmd_skip)

    s = sub.add_parser("draft", help="Store a draft override for an action")
    s.add_argument("action")
    s.add_argument("--text", required=True)
    s.set_defaults(func=cmd_draft)

    s = sub.add_parser("send", help="Send one approved action (the only write path)")
    s.add_argument("action")
    group = s.add_mutually_exclusive_group()
    group.add_argument("--body")
    group.add_argument("--body-file")
    s.add_argument("--dry-run", action="store_true", help="Show the request without sending")
    s.set_defaults(func=cmd_send)
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        return args.func(args)
    except ActionError as exc:
        sys.stderr.write(f"Refused: {exc}\n")
        return 2


if __name__ == "__main__":
    sys.exit(main())
