"""Page ↔ coding-agent bridge.

``serve`` hosts the page on 127.0.0.1 and accepts "Ask Claude" posts from it.
Each post is appended to ``<dir>/inbox.jsonl`` together with the same markdown
``langgraph-swagger show <ref>`` prints, so the agent gets structured context
(file:line, state fields, call chains) instead of a screenshot.

``inbox`` reads pending items. ``inbox --hook`` prints them in the
UserPromptSubmit hook format, so Claude Code picks them up on the next prompt.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import subprocess
import sys
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from socketserver import TCPServer

from langgraph_swagger import views
from langgraph_swagger.render import render_html, vendor_file

MODEL_FILE = "model.json"
INBOX_FILE = "inbox.jsonl"
CURSOR_FILE = "inbox.cursor"
MAX_BODY = 64 * 1024


def load_model(state_dir: str) -> dict:
    with open(os.path.join(state_dir, MODEL_FILE), encoding="utf-8") as fh:
        return json.load(fh)


def append_inbox(state_dir: str, ref: str, question: str, model: dict) -> dict:
    item = {
        "id": uuid.uuid4().hex[:8],
        "at": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "ref": ref,
        "question": question.strip(),
        "context": views.render_ref(model, ref),
        "map": {"root": model["meta"].get("root"), "git": model["meta"].get("git")},
    }
    with open(os.path.join(state_dir, INBOX_FILE), "a", encoding="utf-8") as fh:
        fh.write(json.dumps(item, ensure_ascii=False) + "\n")
    return item


def read_inbox(state_dir: str, consume: bool = True, everything: bool = False) -> list[dict]:
    path = os.path.join(state_dir, INBOX_FILE)
    if not os.path.exists(path):
        return []
    cursor_path = os.path.join(state_dir, CURSOR_FILE)
    start = 0
    if not everything and os.path.exists(cursor_path):
        try:
            with open(cursor_path) as fh:
                start = int(fh.read().strip() or 0)
        except ValueError:
            start = 0
    with open(path, encoding="utf-8") as fh:
        lines = fh.readlines()
    items = []
    for line in lines[start:]:
        try:
            items.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    if consume:
        with open(cursor_path, "w") as fh:
            fh.write(str(len(lines)))
    return items


def inbox_md(items: list[dict]) -> str:
    if not items:
        return "No new questions from the langgraph-swagger page."
    parts = [
        f"The user sent {len(items)} item(s) from the langgraph-swagger page "
        "(map of their LangGraph agent). Each has the exact map context they were looking at."
    ]
    for it in items:
        parts.append(
            f"## {it['ref']}  ({it['at']})\n"
            f"**Question:** {it['question'] or '(no question, just shared)'}\n\n"
            f"{it['context']}"
        )
    parts.append(
        "Refresh the map after editing code: `langgraph-swagger build` (same arguments as "
        "before) or the Re-analyze button on the page."
    )
    return "\n\n---\n\n".join(parts)


def hook_output(state_dir: str) -> str:
    """UserPromptSubmit hook payload, or "" when nothing is pending."""
    items = read_inbox(state_dir, consume=True)
    if not items:
        return ""
    return json.dumps(
        {
            "hookSpecificOutput": {
                "hookEventName": "UserPromptSubmit",
                "additionalContext": inbox_md(items),
            }
        },
        ensure_ascii=False,
    )


class _Handler(BaseHTTPRequestHandler):
    state_dir: str = ""
    rebuild_cmd: list[str] | None = None
    mermaid_js: str | None = None
    live: bool = False
    lock = threading.Lock()

    def log_message(self, fmt: str, *args) -> None:  # quiet
        return

    def _send(self, code: int, body: bytes, ctype: str = "application/json") -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj: dict) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode())

    def _same_origin(self) -> bool:
        # Only the page we served may post (blocks other sites in the same browser).
        # Compare host:port only, so a TLS proxy in front (e.g. `tailscale serve`) still works.
        from urllib.parse import urlparse

        origin = self.headers.get("Origin")
        host = self.headers.get("X-Forwarded-Host") or self.headers.get("Host", "")
        return origin is None or urlparse(origin).netloc == host

    def do_GET(self) -> None:
        path = self.path.split("?")[0]
        model_path = os.path.join(self.state_dir, MODEL_FILE)
        if path in ("/", "/index.html"):
            try:
                model = load_model(self.state_dir)
            except FileNotFoundError:
                self._send(404, b"model.json not found: run langgraph-swagger build", "text/plain")
                return
            bridge = {"enabled": True, "rebuild": bool(self.rebuild_cmd), "live": self.live}
            html = render_html(model, mermaid_js=self.mermaid_js, bridge=bridge)
            self._send(200, html.encode(), "text/html; charset=utf-8")
        elif path.startswith("/vendor/"):
            got = vendor_file(path[len("/vendor/"):])
            if got:
                self._send(200, got[0], got[1])
            else:
                self._send(404, b"not found", "text/plain")
        elif path == "/api/version":
            mtime = os.path.getmtime(model_path) if os.path.exists(model_path) else 0
            watch_path = os.path.join(self.state_dir, "watch.json")
            watch = {}
            if os.path.exists(watch_path):
                with open(watch_path, encoding="utf-8") as fh:
                    watch = json.load(fh)
            self._json(200, {"version": mtime, "watch": watch})
        elif path == "/api/show":
            from urllib.parse import parse_qs, urlparse

            ref = parse_qs(urlparse(self.path).query).get("ref", [""])[0]
            self._json(
                200, {"ref": ref, "markdown": views.render_ref(load_model(self.state_dir), ref)}
            )
        else:
            self._send(404, b"not found", "text/plain")

    def do_POST(self) -> None:
        if not self._same_origin():
            self._json(403, {"error": "cross-origin request refused"})
            return
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            self._json(413, {"error": "too large"})
            return
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            self._json(400, {"error": "bad json"})
            return
        path = self.path.split("?")[0]
        if path == "/api/ask":
            ref = str(body.get("ref") or "")
            if not ref.startswith("lgs://"):
                self._json(400, {"error": "ref must start with lgs://"})
                return
            with self.lock:
                item = append_inbox(
                    self.state_dir, ref, str(body.get("question") or ""), load_model(self.state_dir)
                )
            self._json(200, {"ok": True, "id": item["id"]})
        elif path == "/api/rebuild":
            if not self.rebuild_cmd:
                self._json(400, {"error": "serve was started without a target"})
                return
            with self.lock:
                proc = subprocess.run(self.rebuild_cmd, capture_output=True, text=True)
            self._json(
                200 if proc.returncode == 0 else 500,
                {"ok": proc.returncode == 0, "log": (proc.stderr or proc.stdout)[-4000:]},
            )
        else:
            self._json(404, {"error": "not found"})


class Server(ThreadingHTTPServer):
    """The stdlib default lets 5 connections wait to be accepted. A page opens 15 or more at once
    (fonts, scripts, polling), and Windows refuses the ones that do not fit in the queue."""

    request_queue_size = 128
    # On Windows SO_REUSEADDR lets a second server take a port that is in use, and requests go to either one
    allow_reuse_address = os.name != "nt"

    def server_bind(self) -> None:
        """The stdlib also looks up this machine's name, which nothing here uses: on macOS 15+ that lookup asks
        the user to let the app "find devices on local networks"."""
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


def serve(
    state_dir: str,
    host: str = "127.0.0.1",
    port: int = 8790,
    rebuild_cmd: list[str] | None = None,
    mermaid_js: str | None = None,
    live: bool = False,
) -> Server:
    handler = type(
        "Handler",
        (_Handler,),
        {
            "state_dir": state_dir,
            "rebuild_cmd": rebuild_cmd,
            "mermaid_js": mermaid_js,
            "live": live,
        },
    )
    return Server((host, port), handler)


def rebuild_command(build_argv: list[str]) -> list[str]:
    return [sys.executable, "-m", "langgraph_swagger", "build", *build_argv]
