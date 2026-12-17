#!/usr/bin/env python3
"""Download Zendesk ticket attachments and extract readable content.

For each ticket id, downloads every comment attachment into
data/attachments/<id>/ and extracts what an agent can read:

  .docx            -> <name>.txt (paragraph text) + embedded images in
                      <name>_media/ (screenshots are often the real error)
  .txt/.log/.csv/.json/.md/.xml/.yaml/.yml -> printed (truncated)
  images (png/jpg/gif/webp) -> path printed; view with an image-capable tool
  .pdf             -> text via pypdf when installed, else path only
  anything else    -> path only

Reads ticket blobs from data/fetch/, data/tickets/, data/solved/ (same order
as zd_jira_create.py). Run zd_fetch.py first if the ticket is not local.

Wipes only data/attachments/<id>/ for the ids passed. Not part of
./zd_refresh.sh — used by the c3code-jira skill.

Usage:
    python zd_attachments.py 37844
    python zd_attachments.py 37844 37850 --max-chars 6000
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from zd_jira_create import (
    REPO_ROOT,
    collect_attachments,
    download_attachment,
    load_ticket_blob,
    load_zendesk_creds,
    zd_session,
)

OUT_DIR = REPO_ROOT / "data" / "attachments"
TEXT_EXT = {".txt", ".log", ".csv", ".json", ".md", ".xml", ".yaml", ".yml", ".out"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def docx_text(path: Path) -> str:
    with zipfile.ZipFile(path) as z:
        root = ET.fromstring(z.read("word/document.xml"))
    paras: list[str] = []
    for p in root.iter(f"{W_NS}p"):
        parts: list[str] = []
        for node in p.iter():
            if node.tag == f"{W_NS}t" and node.text:
                parts.append(node.text)
            elif node.tag == f"{W_NS}tab":
                parts.append("\t")
            elif node.tag in (f"{W_NS}br", f"{W_NS}cr"):
                parts.append("\n")
        paras.append("".join(parts))
    return "\n".join(paras).strip()


def docx_media(path: Path, dest: Path) -> list[Path]:
    out: list[Path] = []
    with zipfile.ZipFile(path) as z:
        for name in z.namelist():
            if name.startswith("word/media/") and not name.endswith("/"):
                dest.mkdir(parents=True, exist_ok=True)
                target = dest / Path(name).name
                target.write_bytes(z.read(name))
                out.append(target)
    return out


def pdf_text(path: Path) -> str | None:
    try:
        from pypdf import PdfReader  # type: ignore
    except ImportError:
        return None
    try:
        reader = PdfReader(str(path))
        return "\n".join((pg.extract_text() or "") for pg in reader.pages).strip()
    except Exception:
        return None


def show(label: str, text: str, max_chars: int) -> None:
    text = text.strip()
    if not text:
        print(f"    ({label}: empty)")
        return
    clipped = text[:max_chars] + ("\n    …[truncated]" if len(text) > max_chars else "")
    print(f"    --- {label} ---")
    for line in clipped.splitlines():
        print(f"    {line}")


def process(tid: int, session, max_chars: int) -> int:
    blob = load_ticket_blob(tid)
    if blob is None:
        sys.stderr.write(f"#{tid}: no local blob. Run: python zd_fetch.py {tid}\n")
        return 1
    atts = collect_attachments(blob)
    dest = OUT_DIR / str(tid)
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    print(f"#{tid}: {len(atts)} attachment(s)")
    for att in atts:
        path = download_attachment(session, att, dest)
        if path is None:
            print(f"  - {att['file_name']}: DOWNLOAD FAILED")
            continue
        ext = path.suffix.lower()
        print(f"  - {path.name} ({att.get('content_type', '?')}, {path.stat().st_size} bytes)")
        print(f"    saved: {path}")
        try:
            if ext == ".docx":
                text = docx_text(path)
                (dest / f"{path.stem}.txt").write_text(text)
                show("docx text", text, max_chars)
                media = docx_media(path, dest / f"{path.stem}_media")
                if media:
                    print(f"    embedded images ({len(media)}) — view these, they may hold the error:")
                    for m in media:
                        print(f"      {m}")
                elif not text:
                    print("    (no text or images found in docx)")
            elif ext in TEXT_EXT:
                show("text", path.read_text(errors="replace"), max_chars)
            elif ext in IMAGE_EXT:
                print("    image — view it to read the error/screenshot")
            elif ext == ".pdf":
                text = pdf_text(path)
                if text:
                    show("pdf text", text, max_chars)
                else:
                    print("    pdf — could not extract text; open manually")
            else:
                print("    unsupported type — open manually")
        except Exception as exc:  # corrupt/odd files should not abort the batch
            print(f"    could not parse: {exc}")
    return 0


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("tickets", nargs="+", type=int, help="Zendesk ticket id(s)")
    p.add_argument("--max-chars", type=int, default=8000, help="Max text chars printed per file")
    return p.parse_args()


def main() -> int:
    args = parse_args()
    subdomain, email, token = load_zendesk_creds()
    session = zd_session(email, token)
    rc = 0
    for tid in args.tickets:
        rc |= process(tid, session, args.max_chars)
        print()
    return rc


if __name__ == "__main__":
    sys.exit(main())
