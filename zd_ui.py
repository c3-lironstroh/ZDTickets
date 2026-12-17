#!/usr/bin/env python3
"""Local approval UI for zd_actions.py.

Serves ui/index.html on 127.0.0.1 only. Every write (send, skip, mark seen,
draft, refresh) needs a per-launch token and a localhost Host header, so other
web pages in your browser cannot drive it. Nothing is sent to Zendesk or Jira
except when you click "Approve and send" for one item.

Usage:
    python zd_ui.py            # http://127.0.0.1:8765/
    python zd_ui.py --open     # also opens the browser
"""

from __future__ import annotations

import argparse
import hmac
import json
import secrets
import subprocess
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import zd_actions as core


REPO_ROOT = core.REPO_ROOT
UI_HTML = REPO_ROOT / "ui" / "index.html"
MAX_BODY = 1_000_000


def state() -> dict:
    queue = core.read_json(core.QUEUE_JSON, {"generated_at": None, "actions": []})
    cards = core.read_json(core.CARDS_JSON, {"generated_at": None, "cards": []})
    sent = core.read_json(core.SENT_JSON, [])
    skipped = core.read_json(core.SKIPPED_JSON, {})
    return {
        "queue_generated_at": queue.get("generated_at"),
        "cards_generated_at": cards.get("generated_at"),
        "actions": queue.get("actions", []),
        "cards": cards.get("cards", []),
        "sent": list(reversed(sent[-100:])),
        "skipped": skipped,
    }


def run_refresh() -> dict:
    """Run the daily pipeline, then rebuild the plan and status cards."""
    proc = subprocess.run(
        ["bash", str(REPO_ROOT / "zd_refresh.sh")],
        cwd=REPO_ROOT, capture_output=True, text=True, timeout=1800,
    )
    log = (proc.stdout + proc.stderr).splitlines()[-25:]
    if proc.returncode != 0:
        return {"ok": False, "log": log}
    core.build_plan()
    core.build_status()
    return {"ok": True, "log": log}


class Handler(BaseHTTPRequestHandler):
    server_version = "zd-ui"

    def log_message(self, fmt: str, *args) -> None:  # keep the terminal quiet
        return

    def _host_ok(self) -> bool:
        return self.headers.get("Host", "") in self.server.allowed_hosts

    def _json(self, code: int, payload: dict) -> None:
        body = json.dumps(payload, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if not self._host_ok():
            return self._json(403, {"error": "Host not allowed"})
        path = urlparse(self.path).path
        if path == "/":
            page = UI_HTML.read_text().replace("__ZD_TOKEN__", self.server.token)
            body = page.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/api/state":
            return self._json(200, state())
        if path == "/api/jira-users":
            # Read-only, but it calls Jira on your behalf, so it needs the token too.
            if not hmac.compare_digest(self.headers.get("X-Token", ""), self.server.token):
                return self._json(403, {"error": "Missing or wrong token. Reload the page."})
            params = parse_qs(urlparse(self.path).query)
            try:
                users = core.search_jira_users(
                    (params.get("issue") or [""])[0], (params.get("q") or [""])[0])
            except core.ActionError as exc:
                return self._json(409, {"error": str(exc)})
            except SystemExit as exc:
                return self._json(500, {"error": f"Missing credentials or config ({exc})"})
            except Exception as exc:
                return self._json(500, {"error": f"{type(exc).__name__}: {exc}"})
            return self._json(200, {"users": users})
        return self._json(404, {"error": "not found"})

    def do_POST(self) -> None:
        if not self._host_ok():
            return self._json(403, {"error": "Host not allowed"})
        if not hmac.compare_digest(self.headers.get("X-Token", ""), self.server.token):
            return self._json(403, {"error": "Missing or wrong token. Reload the page."})
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            return self._json(413, {"error": "Body too large"})
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            return self._json(400, {"error": "Bad JSON"})

        path = urlparse(self.path).path
        try:
            result: object = None
            if path == "/api/send":
                result = core.send_action(
                    body["action_id"], body=body.get("body"), mentions=body.get("mentions"))
                core.build_status()
            elif path == "/api/skip":
                core.skip_action(
                    body["action_id"],
                    days=body.get("days"),
                    forever=bool(body.get("forever")),
                )
            elif path == "/api/seen":
                core.mark_seen(int(body["ticket_id"]))
                core.build_status()
            elif path == "/api/draft":
                core.set_draft(body["action_id"], body["text"])
            elif path == "/api/refresh":
                result = run_refresh()
            else:
                return self._json(404, {"error": "not found"})
        except core.ActionError as exc:
            return self._json(409, {"error": str(exc)})
        except SystemExit as exc:  # zd_jira_create exits when credentials are missing
            return self._json(500, {"error": f"Missing credentials or config ({exc})"})
        except KeyError as exc:
            return self._json(400, {"error": f"Missing field {exc}"})
        except Exception as exc:  # show the failure in the UI, do not crash the server
            return self._json(500, {"error": f"{type(exc).__name__}: {exc}"})
        return self._json(200, {"ok": True, "result": result, "state": state()})


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--open", action="store_true", help="Open the page in the browser")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if not UI_HTML.exists():
        sys.stderr.write(f"Missing {UI_HTML}\n")
        return 1
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    server.token = secrets.token_urlsafe(24)
    server.allowed_hosts = {f"127.0.0.1:{args.port}", f"localhost:{args.port}"}
    url = f"http://127.0.0.1:{args.port}/"
    print(f"ZD actions UI: {url}  (Ctrl+C to stop)")
    if args.open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
