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
import os
import re
import secrets
import subprocess
import sys
import threading
import time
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
        "prefs": core.load_prefs(),
        "placeholders": list(core.PLACEHOLDERS),
    }


REFRESH_TIMEOUT = 1800
# Steps in the order zd_refresh.sh runs them, then the two rebuilds done here.
# Labels must match the "=== label (script) ===" lines the script prints.
REFRESH_STEPS = ["Zendesk pull", "Jira enrich", "Teams threads", "Triage digest", "Snapshot",
                 "Rebuild action queue", "Rebuild status cards"]
_STEP_START = re.compile(r"^=== (.+?) \(\S+\) ===$")
_STEP_DONE = re.compile(r"^--- (.+?) done in (\d+)s ---$")
_refresh_lock = threading.Lock()
_refresh: dict = {"running": False, "steps": [], "log": [], "error": None,
                  "started_at": None, "finished_at": None}


def _set_step(label: str, state: str, seconds: int | None = None) -> None:
    for step in _refresh["steps"]:
        if step["label"] == label:
            step["state"] = state
            if seconds is not None:
                step["seconds"] = seconds
            return
    _refresh["steps"].append({"label": label, "state": state, "seconds": seconds})


def refresh_status() -> dict:
    with _refresh_lock:
        snap = json.loads(json.dumps(_refresh))
    snap["now"] = core.iso(core.now_utc())
    return snap


def _refresh_worker() -> None:
    """Run the daily pipeline, then rebuild the plan and status cards. Runs in a thread."""
    def log(line: str) -> None:
        with _refresh_lock:
            _refresh["log"] = (_refresh["log"] + [line])[-40:]

    started = time.time()
    try:
        proc = subprocess.Popen(
            ["bash", str(REPO_ROOT / "zd_refresh.sh")], cwd=REPO_ROOT,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1,
            env={**os.environ, "PYTHONUNBUFFERED": "1"},
        )
        timer = threading.Timer(REFRESH_TIMEOUT, proc.kill)
        timer.start()
        try:
            for raw in proc.stdout:
                line = raw.rstrip()
                if not line:
                    continue
                with _refresh_lock:
                    m = _STEP_START.match(line)
                    d = _STEP_DONE.match(line)
                    if m:
                        _set_step(m.group(1), "running")
                    elif d:
                        _set_step(d.group(1), "done", int(d.group(2)))
                log(line)
            code = proc.wait()
        finally:
            timer.cancel()
        if code != 0:
            timed_out = time.time() - started >= REFRESH_TIMEOUT
            with _refresh_lock:
                running = [s for s in _refresh["steps"] if s["state"] == "running"]
                for s in running:
                    s["state"] = "failed"
                _refresh["error"] = (
                    f"Timed out after {REFRESH_TIMEOUT // 60} minutes." if timed_out
                    else f"Refresh failed in step '{running[0]['label']}'." if running
                    else "Refresh failed before the first step.")
            return
        for label, fn in (("Rebuild action queue", core.build_plan),
                          ("Rebuild status cards", core.build_status)):
            with _refresh_lock:
                _set_step(label, "running")
            t0 = time.time()
            fn()
            with _refresh_lock:
                _set_step(label, "done", int(time.time() - t0))
    except Exception as exc:  # show the failure in the UI instead of dying silently
        with _refresh_lock:
            for s in _refresh["steps"]:
                if s["state"] == "running":
                    s["state"] = "failed"
            _refresh["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        with _refresh_lock:
            _refresh["running"] = False
            _refresh["finished_at"] = core.iso(core.now_utc())


def start_refresh() -> dict:
    """Start a refresh in the background. Refuses if one is already running."""
    with _refresh_lock:
        if _refresh["running"]:
            raise core.ActionError("A refresh is already running.")
        _refresh.update(
            running=True, error=None, log=[], finished_at=None,
            started_at=core.iso(core.now_utc()),
            steps=[{"label": l, "state": "pending", "seconds": None} for l in REFRESH_STEPS])
    threading.Thread(target=_refresh_worker, daemon=True).start()
    return refresh_status()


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
        if path == "/api/refresh-status":
            return self._json(200, refresh_status())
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
            elif path == "/api/render":
                # Preview only: nothing is saved or sent.
                result = core.render_action_draft(body["action_id"], body["template"])
            elif path == "/api/prefs":
                core.save_prefs(body["prefs"])
                core.build_plan()  # re-render default drafts (hand-saved drafts are kept)
            elif path == "/api/refresh":
                result = start_refresh()  # returns at once; the page polls /api/refresh-status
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
