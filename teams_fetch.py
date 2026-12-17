#!/usr/bin/env python3
"""Fetch a standalone Teams thread by URL and write markdown.

Uses the same Power Automate Flow (TEAMS_FLOW_URL) as zd_teams.py. Separate
from the daily refresh — does not scan Zendesk tickets or wipe data/teams/.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from zd_teams import TEAMS_URL_RE, call_flow, load_flow_url


REPO_ROOT = Path(__file__).resolve().parent
FETCH_DIR = REPO_ROOT / "data" / "teams" / "fetch"

HTML_TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"[ \t]+\n")
MULTI_NL_RE = re.compile(r"\n{3,}")


def validate_teams_url(url: str) -> bool:
    return bool(TEAMS_URL_RE.fullmatch(url.rstrip(".,;)]")))


def message_id_from_url(url: str) -> str:
    path = urlparse(url).path
    tail = path.rsplit("/", 1)[-1]
    if tail.isdigit():
        return tail
    qs = parse_qs(urlparse(url).query)
    for key in ("parentMessageId", "createdTime"):
        vals = qs.get(key)
        if vals and vals[0].isdigit():
            return vals[0]
    return "thread"


def url_metadata(url: str) -> dict[str, str]:
    qs = parse_qs(urlparse(url).query)
    out: dict[str, str] = {}
    for key in ("teamName", "channelName"):
        vals = qs.get(key)
        if vals:
            out[key] = unquote(vals[0])
    return out


def sender_name(msg: dict[str, Any]) -> str:
    user = (msg.get("from") or {}).get("user") or {}
    app = (msg.get("from") or {}).get("application") or {}
    return user.get("displayName") or app.get("displayName") or "(unknown sender)"


def format_timestamp(dt_str: str | None) -> str:
    if not dt_str:
        return "(unknown time)"
    try:
        dt = datetime.fromisoformat(dt_str.replace("Z", "+00:00"))
        return dt.astimezone().strftime("%Y-%m-%d %H:%M %Z")
    except ValueError:
        return dt_str


def html_to_text(content: str) -> str:
    content = html.unescape(content)
    content = re.sub(r"(?i)<br\s*/?>", "\n", content)
    content = re.sub(r"(?i)</p>", "\n\n", content)
    content = re.sub(r"(?i)<p[^>]*>", "", content)

    def repl_pre(match: re.Match[str]) -> str:
        inner = HTML_TAG_RE.sub("", match.group(1))
        return f"\n```\n{inner.strip()}\n```\n"

    content = re.sub(
        r"(?i)<pre[^>]*><code[^>]*>(.*?)</code></pre>",
        repl_pre,
        content,
        flags=re.DOTALL,
    )
    content = HTML_TAG_RE.sub("", content)
    content = MULTI_NL_RE.sub("\n\n", content)
    content = WS_RE.sub("\n", content)
    return content.strip()


def message_text(msg: dict[str, Any]) -> str:
    body = msg.get("body") or {}
    content = body.get("content") or ""
    if content:
        return html_to_text(content)
    subject = msg.get("subject")
    if subject:
        return html_to_text(subject)
    return "(empty message)"


def attachment_names(msg: dict[str, Any]) -> list[str]:
    names: list[str] = []
    for att in msg.get("attachments") or []:
        name = att.get("name")
        if name:
            names.append(name)
    return names


def parse_flow_result(result: dict[str, Any], source_url: str) -> dict[str, Any]:
    if "_error" in result:
        return {"source_url": source_url, "error": result}
    msgs = result.get("messages") or []
    entry = msgs[0] if msgs else {}
    message = entry.get("message") or {}
    replies = entry.get("replies") or []
    replies = sorted(replies, key=lambda r: r.get("createdDateTime") or "")
    return {
        "source_url": source_url,
        "message": message,
        "replies": replies,
    }


def default_output_path(url: str) -> Path:
    meta = url_metadata(url)
    team = (meta.get("teamName") or "teams").replace(" ", "-")
    return REPO_ROOT / f"teams-{team}-{message_id_from_url(url)}.md"


def default_json_path(url: str) -> Path:
    return FETCH_DIR / f"{message_id_from_url(url)}.json"


def thread_to_markdown(
    thread: dict[str, Any],
    *,
    fetched_at: datetime,
    meta: dict[str, str],
) -> str:
    source_url = thread["source_url"]
    if "error" in thread:
        err = thread["error"]
        return (
            f"# Teams thread fetch failed\n\n"
            f"**Source:** {source_url}\n\n"
            f"**Error:** `{err.get('_error')}`\n\n"
            f"```\n{json.dumps(err, indent=2)}\n```\n"
        )

    message = thread.get("message") or {}
    replies = thread.get("replies") or []
    team = meta.get("teamName") or "Teams"
    channel = meta.get("channelName") or "General"
    title = message.get("subject") or message_text(message).split("\n", 1)[0][:120]
    title = title.strip() or f"{team} / {channel}"

    lines = [
        f"# {title}",
        "",
        f"**Team / channel:** {team} / {channel}",
        f"**Source:** {source_url}",
        f"**Fetched:** {fetched_at.astimezone().strftime('%Y-%m-%d %H:%M %Z')}",
        "",
        "## Parent message",
        "",
        f"- **From:** {sender_name(message)}",
        f"- **When:** {format_timestamp(message.get('createdDateTime'))}",
    ]
    if message.get("webUrl"):
        lines.append(f"- **Web:** {message['webUrl']}")
    atts = attachment_names(message)
    if atts:
        lines.append(f"- **Attachments:** {', '.join(atts)}")
    lines.extend(["", message_text(message), ""])

    if replies:
        lines.append(f"## Replies ({len(replies)})")
        lines.append("")
        for idx, reply in enumerate(replies, start=1):
            lines.append(
                f"### Reply {idx} — {sender_name(reply)} @ "
                f"{format_timestamp(reply.get('createdDateTime'))}"
            )
            reply_atts = attachment_names(reply)
            if reply_atts:
                lines.append(f"**Attachments:** {', '.join(reply_atts)}")
            lines.append("")
            lines.append(message_text(reply))
            lines.append("")
    else:
        lines.append("_No replies on this thread._")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Fetch a Teams thread by URL and write markdown.",
    )
    parser.add_argument(
        "--url",
        required=True,
        help="Full teams.microsoft.com/l/message/... URL",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        help="Markdown output path (default: teams-<team>-<messageId>.md in repo root)",
    )
    parser.add_argument(
        "--json",
        type=Path,
        help="Optional JSON sidecar path (default: data/teams/fetch/<messageId>.json)",
    )
    parser.add_argument(
        "--no-json",
        action="store_true",
        help="Skip writing the JSON sidecar",
    )
    args = parser.parse_args()

    url = args.url.strip()
    if not validate_teams_url(url):
        sys.stderr.write(
            "Expected a Teams message URL like "
            "https://teams.microsoft.com/l/message/...\n"
        )
        return 1

    flow_url = load_flow_url()
    fetched_at = datetime.now(timezone.utc)
    meta = url_metadata(url)

    print(f"Fetching Teams thread {message_id_from_url(url)}...")
    result = call_flow(flow_url, url)
    thread = parse_flow_result(result, url)

    if "error" in thread:
        err = thread["error"]
        sys.stderr.write(
            f"Flow error: {err.get('_error')} "
            f"{err.get('_detail') or err.get('_text') or ''}\n"
        )

    md_path = (args.output or default_output_path(url)).resolve()
    md_path.parent.mkdir(parents=True, exist_ok=True)
    md_path.write_text(
        thread_to_markdown(thread, fetched_at=fetched_at, meta=meta)
    )
    print(f"Wrote {md_path.relative_to(REPO_ROOT)}")

    if not args.no_json:
        json_path = (args.json or default_json_path(url)).resolve()
        json_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "fetched_at": fetched_at.isoformat(),
            **thread,
        }
        json_path.write_text(json.dumps(payload, indent=2, default=str))
        print(f"Wrote {json_path.relative_to(REPO_ROOT)}")

    if "error" in thread:
        return 1

    reply_count = len(thread.get("replies") or [])
    print(f"Done — parent message + {reply_count} reply/replies.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
