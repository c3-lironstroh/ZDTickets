#!/usr/bin/env python3
"""Find repeating / similar tickets across the current queue and solved history.

Reads:
  data/tickets/*.json   — current open tickets (from zd_pull.py)
  data/solved/*.json    — solved/closed tickets (from zd_pull_solved.py)

Writes:
  similar.md            — two sections:
    1. Solved <-> solved clusters (recurring problem families)
    2. Per open ticket, top-3 nearest solved matches

Signals combined:
  * Normalized-subject exact match  — strip [Defect], [CVREL], ticket IDs,
    Jira keys, INC refs, lowercase, collapse whitespace, hash.
  * Token bigram Jaccard            — over subject + first ~500 chars of
    description (HTML stripped, "EXTERNAL EMAIL" boilerplate removed).

Embeddings are NOT used here — this is deliberately dependency-free. Add an
embedding signal later if these two prove insufficient.
"""

from __future__ import annotations

import html
import json
import re
import sys
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parent
DATA_DIR = REPO_ROOT / "data"
TICKETS_DIR = DATA_DIR / "tickets"
SOLVED_DIR = DATA_DIR / "solved"
SIMILAR_MD = REPO_ROOT / "similar.md"

# Similarity thresholds. Tuned from first-run output — bump down if too few
# matches surface; bump up if noise dominates.
MIN_JACCARD_CLUSTER = 0.40   # solved<->solved and open<->open clustering threshold
MIN_JACCARD_OPEN    = 0.20   # per-open top-N minimum (lower — we want reach)
TOP_N_PER_OPEN      = 3
DESC_TRUNCATE_CHARS = 500
# Cap how many tickets we list inside a single cluster in the report — the rest
# collapse into a "...N more" line so huge templated clusters don't dominate.
MAX_TICKETS_PER_CLUSTER_DISPLAY = 5

# Prefix tags to strip from subjects during normalization. Case-insensitive.
BRACKET_TAGS_RE = re.compile(r"^\s*(?:\[[^\]]{0,40}\]\s*)+", re.IGNORECASE)
# Ticket / Jira / incident ID patterns to strip.
ID_PATTERNS = [
    re.compile(r"\bINC\d{6,}\b", re.IGNORECASE),       # ServiceNow-style incidents
    re.compile(r"\b[A-Z][A-Z0-9]+-\d+\b"),             # Jira keys (uppercase)
    re.compile(r"\bZD\s*#?\d{4,}\b", re.IGNORECASE),   # ZD refs
    re.compile(r"#\d{4,}\b"),                          # #12345
]
# Boilerplate to strip from descriptions before tokenizing.
EXTERNAL_EMAIL_BANNER = re.compile(
    r"EXTERNAL EMAIL:.*?(?:sender\.|content is safe\.?)",
    re.IGNORECASE | re.DOTALL,
)
HTML_TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"\s+")
# Basic English stopwords + template/boilerplate words that dominated the first
# run's clusters. Adding these words drops recurring work-order templates
# (Shell "Standby Support", ENGIE "MEP PROD tag") and BH defect boilerplate
# ("defect alerts page savings") so real similarity signal wins.
STOPWORDS = {
    # English
    "the", "a", "an", "and", "or", "but", "of", "in", "on", "at", "to",
    "for", "from", "with", "by", "is", "are", "was", "were", "be", "been",
    "being", "as", "that", "this", "these", "those", "it", "its", "we",
    "you", "your", "our", "us", "them", "they", "he", "she", "his", "her",
    "not", "no", "so", "if", "then", "than", "when", "where", "which",
    "who", "what", "how", "will", "would", "should", "can", "could", "may",
    "might", "do", "does", "did", "have", "has", "had", "i", "me", "my",
    "am", "any", "all", "some", "there", "here",
    # BH defect / alerts-page boilerplate
    "defect", "alert", "alerts", "page", "savings", "issue", "error",
    # Recurring work-order / deployment templates
    "deployment", "deploy", "standby", "support", "requesting", "request",
    "planned", "provisioning", "prod", "production", "upgrade", "release",
    "tag", "hotfix", "team", "during", "information",
}


def strip_html(s: str) -> str:
    s = html.unescape(s or "")
    s = HTML_TAG_RE.sub(" ", s)
    return WS_RE.sub(" ", s).strip()


def normalize_subject(subject: str) -> str:
    """Aggressive normalization for exact-match bucketing."""
    s = html.unescape(subject or "").strip()
    # Peel prefix bracket tags repeatedly, e.g. "[Defect] [BH] Foo" -> "Foo"
    while True:
        new = BRACKET_TAGS_RE.sub("", s)
        if new == s:
            break
        s = new
    for pat in ID_PATTERNS:
        s = pat.sub("", s)
    s = re.sub(r"[^\w\s]", " ", s.lower())
    s = WS_RE.sub(" ", s).strip()
    return s


def tokenize(text: str) -> list[str]:
    text = re.sub(r"[^\w\s]", " ", text.lower())
    toks = [t for t in text.split() if len(t) >= 3 and t not in STOPWORDS and not t.isdigit()]
    return toks


def bigrams(tokens: list[str]) -> set[tuple[str, str]]:
    return {(tokens[i], tokens[i + 1]) for i in range(len(tokens) - 1)}


def jaccard(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    if not inter:
        return 0.0
    return inter / len(a | b)


def clean_description(desc: str) -> str:
    if not desc:
        return ""
    s = strip_html(desc)
    s = EXTERNAL_EMAIL_BANNER.sub("", s)
    s = WS_RE.sub(" ", s).strip()
    return s[:DESC_TRUNCATE_CHARS]


def build_features(blob: dict) -> dict:
    ticket = blob.get("ticket") or {}
    subject = ticket.get("subject") or ""
    desc = ticket.get("description") or ""
    text = f"{subject} {clean_description(desc)}"
    tokens = tokenize(text)
    org_name = ""
    org_id = ticket.get("organization_id")
    for o in blob.get("organizations", []) or []:
        if o.get("id") == org_id:
            org_name = o.get("name") or ""
            break
    return {
        "tid": ticket.get("id"),
        "subject": subject,
        "norm_subject": normalize_subject(subject),
        "priority": ticket.get("priority") or "-",
        "status": ticket.get("status") or "-",
        "org": org_name,
        "created_at": ticket.get("created_at"),
        "updated_at": ticket.get("updated_at"),
        "bigrams": bigrams(tokens),
        "token_count": len(tokens),
        "blob": blob,
    }


def load_features(dir_path: Path) -> list[dict]:
    out: list[dict] = []
    if not dir_path.exists():
        return out
    for fp in sorted(dir_path.glob("*.json")):
        try:
            blob = json.loads(fp.read_text())
        except json.JSONDecodeError:
            continue
        f = build_features(blob)
        if f["tid"] is None:
            continue
        out.append(f)
    return out


# ------------------------------- Clustering ---------------------------------


class UnionFind:
    def __init__(self) -> None:
        self.parent: dict[int, int] = {}

    def find(self, x: int) -> int:
        p = self.parent.setdefault(x, x)
        if p == x:
            return x
        root = self.find(p)
        self.parent[x] = root
        return root

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[ra] = rb


def cluster_by_similarity(feats: list[dict]) -> list[list[dict]]:
    """Group tickets by exact normalized-subject OR Jaccard >= threshold.

    Used for both solved<->solved (recurring problem families) and open<->open
    (potential duplicates in the current queue).
    """
    uf = UnionFind()
    for f in feats:
        uf.find(f["tid"])  # ensure node exists

    # Signal 1: exact normalized subject.
    by_norm: dict[str, list[dict]] = {}
    for f in feats:
        if f["norm_subject"]:
            by_norm.setdefault(f["norm_subject"], []).append(f)
    for group in by_norm.values():
        if len(group) < 2:
            continue
        first = group[0]["tid"]
        for other in group[1:]:
            uf.union(first, other["tid"])

    # Signal 2: pairwise Jaccard >= threshold (O(n^2) — fine for a few hundred).
    n = len(feats)
    for i in range(n):
        bi = feats[i]["bigrams"]
        if not bi:
            continue
        for j in range(i + 1, n):
            bj = feats[j]["bigrams"]
            if not bj:
                continue
            if uf.find(feats[i]["tid"]) == uf.find(feats[j]["tid"]):
                continue  # already grouped via subject hash
            if jaccard(bi, bj) >= MIN_JACCARD_CLUSTER:
                uf.union(feats[i]["tid"], feats[j]["tid"])

    # Materialize clusters.
    buckets: dict[int, list[dict]] = {}
    for f in feats:
        root = uf.find(f["tid"])
        buckets.setdefault(root, []).append(f)
    clusters = [c for c in buckets.values() if len(c) >= 2]
    # Sort smallest first (tight 2-5 ticket clusters are the actionable dupes;
    # 30+ ticket clusters are usually templated recurring work). Within same
    # size, most-recently-updated cluster first.
    clusters.sort(key=lambda c: (len(c), -max((_ts(x["updated_at"]) for x in c), default=0)))
    for c in clusters:
        c.sort(key=lambda f: f["updated_at"] or "", reverse=True)
    return clusters


def _ts(s: str | None) -> int:
    """Rough numeric timestamp for sorting; missing -> 0."""
    if not s:
        return 0
    try:
        return int(re.sub(r"\D", "", s)[:14] or "0")
    except ValueError:
        return 0


# --------------------------- Per-open top-N ---------------------------------


def top_n_solved_for_open(open_f: dict, solved: list[dict]) -> list[tuple[float, dict]]:
    """Return up to TOP_N_PER_OPEN (score, solved_feature) pairs."""
    scored: list[tuple[float, dict]] = []
    bi = open_f["bigrams"]
    for s in solved:
        # Boost exact normalized subject hits so they always win.
        if open_f["norm_subject"] and open_f["norm_subject"] == s["norm_subject"]:
            score = 1.0
        else:
            score = jaccard(bi, s["bigrams"])
        if score >= MIN_JACCARD_OPEN:
            scored.append((score, s))
    scored.sort(key=lambda x: x[0], reverse=True)
    return scored[:TOP_N_PER_OPEN]


def last_public_c3_comment(blob: dict) -> str | None:
    """Return the plain-text body of the last non-end-user public comment, if any."""
    comments = blob.get("comments") or []
    role_by_id = {u.get("id"): u.get("role") for u in (blob.get("users") or [])}
    for c in reversed(comments):
        if not c.get("public"):
            continue
        role = role_by_id.get(c.get("author_id"))
        if role == "end-user":
            continue
        body = c.get("plain_body") or strip_html(c.get("body") or "")
        return body.strip()
    return None


# --------------------------------- Render -----------------------------------


def render(open_feats: list[dict], solved_feats: list[dict],
           solved_clusters: list[list[dict]],
           open_clusters: list[list[dict]]) -> str:
    lines: list[str] = []
    lines.append("# Ticket similarity report")
    lines.append("")
    lines.append(
        f"_Open: **{len(open_feats)}** · Solved history: **{len(solved_feats)}** · "
        f"Open dup clusters: **{len(open_clusters)}** · "
        f"Solved clusters: **{len(solved_clusters)}**_"
    )
    lines.append("")
    lines.append(
        f"_Signals: normalized-subject exact match, token-bigram Jaccard "
        f"(cluster threshold {MIN_JACCARD_CLUSTER:.2f}, open threshold {MIN_JACCARD_OPEN:.2f})._"
    )
    lines.append("")

    # Section 1 — open <-> open duplicates -------------------------------
    lines.append(f"## Potential duplicates in current open queue ({len(open_clusters)})")
    lines.append("")
    lines.append("_Groups of ≥2 currently-open tickets that look like the same issue. Consider merging or cross-linking._")
    lines.append("")
    if not open_clusters:
        lines.append("_None._")
        lines.append("")
    else:
        for idx, cluster in enumerate(open_clusters, 1):
            orgs = sorted({f["org"] for f in cluster if f["org"]})
            lines.append(
                f"### Open dup cluster {idx} · {len(cluster)} tickets"
                + (f" · orgs: {', '.join(orgs)}" if orgs else "")
            )
            lines.append("")
            shown = cluster[:MAX_TICKETS_PER_CLUSTER_DISPLAY]
            for f in shown:
                updated = (f["updated_at"] or "")[:10]
                lines.append(
                    f"- **#{f['tid']}** [{f['priority']}/{f['status']}] "
                    f"({f['org'] or '?'}, updated {updated}) — {f['subject']}"
                )
            if len(cluster) > len(shown):
                lines.append(f"- _…{len(cluster) - len(shown)} more_")
            lines.append("")

    # Section 2 — solved <-> solved clusters -----------------------------
    lines.append(f"## Recurring solved-ticket clusters ({len(solved_clusters)})")
    lines.append("")
    if not solved_clusters:
        lines.append("_None._")
        lines.append("")
    else:
        for idx, cluster in enumerate(solved_clusters, 1):
            orgs = sorted({f["org"] for f in cluster if f["org"]})
            lines.append(
                f"### Cluster {idx} · {len(cluster)} tickets"
                + (f" · orgs: {', '.join(orgs)}" if orgs else "")
            )
            lines.append("")
            shown = cluster[:MAX_TICKETS_PER_CLUSTER_DISPLAY]
            for f in shown:
                close = (f["updated_at"] or "")[:10]
                lines.append(
                    f"- **#{f['tid']}** [{f['priority']}/{f['status']}] "
                    f"({f['org'] or '?'}, closed {close}) — {f['subject']}"
                )
            if len(cluster) > len(shown):
                lines.append(f"- _…{len(cluster) - len(shown)} more_")
            lines.append("")

    # Section 3 — open ticket -> solved matches --------------------------
    lines.append(f"## Per open ticket, closest solved matches")
    lines.append("")
    if not solved_feats:
        lines.append("_No solved-ticket history on disk. Run `python zd_pull_solved.py` first._")
        lines.append("")
        return "\n".join(lines)

    for of in sorted(open_feats, key=lambda x: x["tid"]):
        matches = top_n_solved_for_open(of, solved_feats)
        if not matches:
            continue
        lines.append(
            f"### #{of['tid']} [{of['priority']}/{of['status']}] "
            f"({of['org'] or '?'}) — {of['subject']}"
        )
        for score, s in matches:
            close = (s["updated_at"] or "")[:10]
            hint = last_public_c3_comment(s["blob"])
            hint_line = ""
            if hint:
                one_line = WS_RE.sub(" ", hint)[:180].strip()
                hint_line = f"\n    - _last C3 note:_ {one_line}"
            lines.append(
                f"- **#{s['tid']}** (score {score:.2f}, {s['org'] or '?'}, closed {close}) "
                f"— {s['subject']}" + hint_line
            )
        lines.append("")

    return "\n".join(lines)


# ---------------------------------- Main ------------------------------------


def main() -> int:
    open_feats = load_features(TICKETS_DIR)
    solved_feats = load_features(SOLVED_DIR)

    if not open_feats and not solved_feats:
        sys.stderr.write(
            "No tickets on disk. Run `python zd_pull.py` and "
            "`python zd_pull_solved.py` first.\n"
        )
        return 1
    if not solved_feats:
        sys.stderr.write(
            "No solved-ticket history on disk. Run `python zd_pull_solved.py` "
            "to enable similarity analysis.\n"
        )

    solved_clusters = cluster_by_similarity(solved_feats) if solved_feats else []
    open_clusters = cluster_by_similarity(open_feats) if open_feats else []
    md = render(open_feats, solved_feats, solved_clusters, open_clusters)
    SIMILAR_MD.write_text(md)
    print(f"Wrote {SIMILAR_MD.relative_to(REPO_ROOT)}")
    print(f"  Open tickets       : {len(open_feats)}")
    print(f"  Solved history     : {len(solved_feats)}")
    print(f"  Open dup clusters  : {len(open_clusters)}")
    print(f"  Solved clusters    : {len(solved_clusters)}")
    matched_open = sum(1 for of in open_feats if top_n_solved_for_open(of, solved_feats))
    print(f"  Open with match    : {matched_open}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
