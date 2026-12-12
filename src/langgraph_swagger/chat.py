"""The in-app chat: a Claude Code process per open repo, answering about what is on screen.

The engine is the user's own Claude Code CLI, logged in with their Claude account
(``claude auth status`` / ``claude auth login``). The app never reads or stores
credentials; it only starts ``claude`` and reads its stream-json output. Built-in
tools are off; the engine may call only the ``lgs mcp`` tools (read-only map queries,
source lines when the repo allows it, and screen hints the app shows).

Per repo (``<app folder>/chat/<id>/``): ``convs.json`` (history), ``settings.json``
(source reading, model) and ``engine/`` (the engine's working folder, so its Claude Code
sessions are this repo's alone).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

MODELS = ("sonnet", "opus")
AUTH_TTL = 20.0
POLL_WAIT = 25.0
KEEP_CONVS = 50

SYSTEM_PROMPT = """You answer questions inside LangGraph Swagger, an app that shows a map of a \
LangGraph agent's code: graphs, nodes, edges, state fields, model/tool/HTTP calls.

Each user message starts with a <screen> JSON block: the view the user has open, the graph, \
filters, the items visible, and the selected or hovered item. "this", "이거", "이 노드" mean \
the selected item (else the hovered one). The JSON is context, not the question.

Rules:
- Answer in the language of the user's question. Be short: a sentence or two, then a list.
- State only facts you confirmed with the lgs tools in this conversation. Mark anything \
else as a guess with "(추정)" in Korean answers or "(guess)" otherwise.
- Cite code as path/file.py:123 (repo-relative). Write node, tool and state field names in \
backticks, exactly as they appear in the map.
- Use highlight when a path or a set of nodes is the answer, focus for a single node, \
show_code for the one line that proves it, open_view to suggest another view. Do not call \
them just to decorate.
- If read_source is refused, answer from the map structure and say that source reading is \
off for this repo.
- You cannot change code, run commands or browse; do not offer to."""


def claude_path() -> str | None:
    env = os.environ.get("LGS_CLAUDE")
    if env:
        return env if os.path.exists(env) else None
    home = Path.home()
    cands = [home / ".local/bin/claude", home / ".claude/local/claude"]
    cands += [Path("/opt/homebrew/bin/claude"), Path("/usr/local/bin/claude")]
    return shutil.which("claude") or next((str(p) for p in cands if p.exists()), None)


def _env() -> dict:
    """The engine runs on the Claude account login, never on a key from the environment."""
    drop = {"ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT",
            "VIRTUAL_ENV", "LGS_CHAT_TOKEN"}  # fmt: skip
    return {k: v for k, v in os.environ.items() if k not in drop}


def repo_id(path: str) -> str:
    return hashlib.sha1(path.encode()).hexdigest()[:16]


def _read(p: Path, default):
    try:
        return json.loads(p.read_text("utf-8"))
    except (OSError, ValueError):
        return default


def _write(p: Path, obj) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1), "utf-8")
    os.replace(tmp, p)


def claude_project_dir(cwd: Path) -> Path:
    """Where Claude Code keeps the sessions of a working folder."""
    return Path.home() / ".claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(cwd))


# --------------------------------------------------------------------------- one engine
class Engine:
    """One long-lived ``claude -p --input-format stream-json`` process for one conversation."""

    def __init__(self, chat: Chat, repo: Repo, conv: dict, model: str) -> None:
        self.chat, self.repo, self.conv_id, self.model = chat, repo, conv["id"], model
        self.err: list[str] = []
        exe = claude_path()
        if not exe:
            raise FileNotFoundError("claude")
        mcp = {"mcpServers": {"lgs": {"command": sys.executable, "args": [
            "-m", "langgraph_swagger.mcp", "--root", repo.code_root, "--repo", repo.path,
            "--app", chat.app_url, "--settings", str(repo.dir / "settings.json"),
        ], "env": {"LGS_CHAT_TOKEN": chat.token, "PYTHONPATH": _pkg_parent()}}}}  # fmt: skip
        cfg = repo.dir / "engine" / "mcp.json"
        cfg.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(cfg, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)  # holds the app token
        with os.fdopen(fd, "w") as fh:
            json.dump(mcp, fh)
        cmd = [exe, "-p", "--input-format", "stream-json", "--output-format", "stream-json",
               "--verbose", "--include-partial-messages", "--model", model,
               "--tools", "", "--mcp-config", str(cfg), "--strict-mcp-config",
               "--allowedTools", "mcp__lgs", "--permission-mode", "dontAsk",
               "--setting-sources", "", "--disable-slash-commands",
               "--system-prompt", SYSTEM_PROMPT]  # fmt: skip
        cmd += (
            ["--resume", conv["session"]]
            if conv.get("started")
            else ["--session-id", conv["session"]]
        )
        self.proc = subprocess.Popen(
            cmd, cwd=cfg.parent, env=_env(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", bufsize=1,
            start_new_session=True,
        )  # fmt: skip
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=self._stderr, daemon=True).start()

    @property
    def alive(self) -> bool:
        return self.proc.poll() is None

    def send(self, text: str) -> None:
        msg = {"type": "user", "message": {"role": "user", "content": text}}
        self.proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()

    def stop(self) -> None:
        if self.alive:
            try:
                os.killpg(self.proc.pid, 15)
            except OSError:
                self.proc.terminate()

    def _stderr(self) -> None:
        for line in self.proc.stderr:
            self.err = (self.err + [line.rstrip()])[-20:]

    def _read(self) -> None:
        for line in self.proc.stdout:
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            self.chat._event(self.repo, self, ev)
        self.proc.wait()
        self.chat._exited(self.repo, self)


def _pkg_parent() -> str:
    """So ``python -m langgraph_swagger.mcp`` finds this very package (a source checkout too)."""
    return str(Path(__file__).resolve().parent.parent)


# --------------------------------------------------------------------------- one repo
class Repo:
    def __init__(self, home: Path, path: str, code_root: str) -> None:
        self.path, self.code_root = path, code_root
        self.dir = home / "chat" / repo_id(path)
        self.engine: Engine | None = None
        self.live: dict | None = None  # the answer being written
        self.live_conv: str | None = None
        self.ver = 0
        self.cond = threading.Condition()

    @property
    def settings(self) -> dict:
        return _read(self.dir / "settings.json", {})

    def set(self, **kw) -> dict:
        s = {**self.settings, **kw}
        _write(self.dir / "settings.json", s)
        return s

    @property
    def convs(self) -> list[dict]:
        return _read(self.dir / "convs.json", [])

    def save_convs(self, convs: list[dict]) -> None:
        _write(self.dir / "convs.json", convs[:KEEP_CONVS])

    def bump(self) -> None:
        with self.cond:
            self.ver += 1
            self.cond.notify_all()


# --------------------------------------------------------------------------- all repos
class Chat:
    def __init__(self, home: Path, app_url: str = "") -> None:
        self.home, self.app_url = home, app_url
        self.token = uuid.uuid4().hex
        self.repos: dict[str, Repo] = {}
        self.lock = threading.RLock()
        self._auth: tuple[float, dict] | None = None
        self.login: subprocess.Popen | None = None
        self.login_out: list[str] = []

    def repo(self, path: str, code_root: str) -> Repo:
        with self.lock:
            r = self.repos.get(path)
            if not r:
                r = self.repos[path] = Repo(self.home, path, code_root)
            r.code_root = code_root
            return r

    # ---- login (Claude Code's own; the app never sees a token)
    def auth(self, fresh: bool = False) -> dict:
        if self._auth and not fresh and time.monotonic() - self._auth[0] < AUTH_TTL:
            return self._auth[1]
        exe = claude_path()
        st: dict = {"installed": bool(exe), "logged_in": False}
        if exe:
            try:
                r = subprocess.run([exe, "auth", "status"], capture_output=True, text=True,
                                   timeout=15, env=_env(), stdin=subprocess.DEVNULL)  # fmt: skip
                j = json.loads(r.stdout or "{}")
                st.update(logged_in=bool(j.get("loggedIn")), method=j.get("authMethod"))
            except (OSError, ValueError, subprocess.SubprocessError) as e:
                st["error"] = str(e)[:200]
        self._auth = (time.monotonic(), st)
        return st

    def login_state(self) -> dict:
        running = bool(self.login and self.login.poll() is None)
        url = next(
            (m.group(0) for x in self.login_out for m in [re.search(r"https://\S+", x)] if m), None
        )
        return {"running": running, "url": url}

    def start_login(self) -> dict:
        exe = claude_path()
        if not exe:
            return {"error": "Claude Code 가 설치돼 있지 않아요."}
        if self.login and self.login.poll() is None:
            return {"ok": True}
        self.login_out = []
        self.login = subprocess.Popen(
            [exe, "auth", "login", "--claudeai"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, errors="replace", env=_env(), start_new_session=True,
        )  # fmt: skip

        def pump(p: subprocess.Popen) -> None:
            for line in p.stdout:
                self.login_out = (self.login_out + [line.rstrip()])[-30:]
            p.wait()
            self._auth = None

        threading.Thread(target=pump, args=(self.login,), daemon=True).start()
        return {"ok": True}

    # ---- conversations
    def state(self, r: Repo, conv_id: str | None) -> dict:
        convs = r.convs
        conv = next((c for c in convs if c["id"] == conv_id), None)
        if conv and r.live and r.live_conv == conv["id"]:
            conv = {**conv, "messages": conv["messages"][:-1] + [r.live]}
        return {
            "auth": self.auth(),
            "login": self.login_state(),
            "settings": {"model": "sonnet", **r.settings},
            "convs": [{"id": c["id"], "title": c["title"], "updated": c["updated"]} for c in convs],
            "conv": conv,
            "busy": bool(r.live),
            "ver": r.ver,
        }

    def send(self, r: Repo, conv_id: str | None, text: str, screen: dict, shown: dict) -> dict:
        text = text.strip()
        if not text:
            return {"error": "질문이 비어 있어요."}
        if r.live:
            return {"error": "답을 쓰는 중이에요. 멈춘 뒤 다시 보내 주세요."}
        st = self.auth()
        if not st["installed"]:
            return {"error": "Claude Code 가 설치돼 있지 않아요.", "need": "install"}
        if not st["logged_in"]:
            st = self.auth(fresh=True)
            if not st["logged_in"]:
                return {"error": "Claude 로그인이 필요해요.", "need": "login"}
        model = r.settings.get("model") or "sonnet"
        now = time.strftime("%Y-%m-%dT%H:%M:%S")
        with self.lock:
            convs = r.convs
            conv = next((c for c in convs if c["id"] == conv_id), None)
            if not conv:
                conv = {"id": uuid.uuid4().hex[:12], "session": str(uuid.uuid4()), "title": text[:60],
                        "created": now, "messages": []}  # fmt: skip
                convs.insert(0, conv)
            convs.remove(conv)
            convs.insert(0, conv)
            conv["updated"] = now
            conv["messages"].append({"role": "user", "text": text, "shown": shown, "at": now})
            live = {"role": "assistant", "text": "", "steps": [], "actions": [], "status": "run",
                    "model": model, "at": now}  # fmt: skip
            conv["messages"].append(live)
            r.save_convs(convs)
            e = r.engine
            if e and (not e.alive or e.conv_id != conv["id"] or e.model != model):
                e.stop()
                e = None
            try:
                e = e or Engine(self, r, conv, model)
            except OSError as ex:
                conv["messages"][-1] = {
                    **live,
                    "status": "error",
                    "error": f"엔진을 시작하지 못했어요: {ex}",
                }
                r.save_convs(convs)
                return {"error": str(ex)}
            r.engine, r.live, r.live_conv = e, live, conv["id"]
            prompt = (
                "<screen>\n" + json.dumps(screen, ensure_ascii=False) + "\n</screen>\n\n" + text
            )
            try:
                e.send(prompt)
            except OSError as ex:
                self._finish(r, "error", f"엔진에 보내지 못했어요: {ex}")
        r.bump()
        return {"ok": True, "conv": conv["id"]}

    def stop(self, r: Repo) -> dict:
        if r.live and r.engine:
            r.engine.stop()  # resumed from the session on the next question
            self._finish(r, "stopped")
        return {"ok": True}

    def screen(self, path: str, token: str, action: dict) -> dict:
        if token != self.token:
            return {"error": "bad token"}
        r = self.repos.get(path)
        if not r or not r.live:
            return {"error": "No answer is being written; nothing to show."}
        with self.lock:
            r.live["actions"].append({**action, "seq": len(r.live["actions"]) + 1})
        r.bump()
        return {"ok": True}

    def wait(self, r: Repo, ver: int) -> None:
        with r.cond:
            r.cond.wait_for(lambda: r.ver != ver, timeout=POLL_WAIT)

    def forget(self, path: str) -> None:
        """A repo removed from the recent list loses its chats and engine sessions too."""
        r = self.repos.pop(path, None)
        if r and r.engine:
            r.engine.stop()
        d = self.home / "chat" / repo_id(path)
        shutil.rmtree(claude_project_dir(d / "engine"), ignore_errors=True)
        shutil.rmtree(d, ignore_errors=True)

    def delete_conv(self, r: Repo, conv_id: str) -> dict:
        with self.lock:
            if r.live_conv == conv_id:
                self.stop(r)
            convs = r.convs
            gone = next((c for c in convs if c["id"] == conv_id), None)
            r.save_convs([c for c in convs if c["id"] != conv_id])
            if gone:
                (claude_project_dir(r.dir / "engine") / f"{gone['session']}.jsonl").unlink(
                    missing_ok=True
                )
        return {"ok": True}

    # ---- engine output
    def _event(self, r: Repo, e: Engine, ev: dict) -> None:
        live = r.live
        if not live or r.engine is not e:
            return
        t = ev.get("type")
        with self.lock:
            if t == "stream_event":
                x = ev.get("event") or {}
                if (
                    x.get("type") == "message_start"
                    and live["text"]
                    and not live["text"].endswith("\n\n")
                ):
                    live["_gap"] = True
                elif (
                    x.get("type") == "content_block_start"
                    and (x.get("content_block") or {}).get("type") == "tool_use"
                ):
                    b = x["content_block"]
                    live["steps"].append(
                        {
                            "id": b.get("id"),
                            "name": _short(b.get("name")),
                            "input": {},
                            "status": "run",
                        }
                    )
                elif (
                    x.get("type") == "content_block_delta"
                    and (x.get("delta") or {}).get("type") == "text_delta"
                ):
                    if live.pop("_gap", False):
                        live["text"] += "\n\n"
                    live["text"] += x["delta"].get("text", "")
                    live["_delta"] = True
                else:
                    return
            elif t == "assistant":
                for b in (ev.get("message") or {}).get("content") or []:
                    if b.get("type") == "tool_use":
                        s = next((s for s in live["steps"] if s["id"] == b.get("id")), None)
                        if not s:
                            s = {"id": b.get("id"), "name": _short(b.get("name")), "status": "run"}
                            live["steps"].append(s)
                        s["input"] = b.get("input") or {}
                    elif b.get("type") == "text" and not live.get("_delta"):
                        live["text"] += ("\n\n" if live["text"] else "") + b.get("text", "")
            elif t == "user":
                for b in (ev.get("message") or {}).get("content") or []:
                    if isinstance(b, dict) and b.get("type") == "tool_result":
                        s = next(
                            (s for s in live["steps"] if s["id"] == b.get("tool_use_id")), None
                        )
                        if s:
                            s["status"] = "err" if b.get("is_error") else "ok"
            elif t == "result":
                live["cost"] = ev.get("total_cost_usd")
                live["ms"] = ev.get("duration_ms")
                bad = ev.get("is_error") or ev.get("subtype") != "success"
                self._finish(r, "error" if bad else "done", _why(ev) if bad else None)
                return
            elif t == "system" and ev.get("subtype") == "init":
                lgs = next((m for m in ev.get("mcp_servers") or [] if m.get("name") == "lgs"), None)
                live["_init"] = True
                if lgs and lgs.get("status") not in ("connected", None):
                    live["warn"] = "지도 도구(MCP)에 연결하지 못했어요. 지도 없이 답할 수 있어요."
                return
            else:
                return
        r.bump()

    def _exited(self, r: Repo, e: Engine) -> None:
        if r.engine is e and r.live:
            tail = " / ".join(x for x in e.err if x.strip())[-400:]
            logged_out = re.search(r"log ?in|auth|credential|401", tail, re.I)
            if logged_out:
                self._auth = None
            msg = (
                "Claude 로그인이 풀렸어요."
                if logged_out
                else f"엔진이 멈췄어요 ({e.proc.returncode}). {tail}"
            )
            self._finish(r, "error", msg)

    def _finish(self, r: Repo, status: str, error: str | None = None) -> None:
        with self.lock:
            live, conv_id = r.live, r.live_conv
            if not live:
                return
            live.pop("_delta", None)
            live.pop("_gap", None)
            began = live.pop("_init", False)
            live["status"] = status
            for s in live["steps"]:
                if s["status"] == "run":
                    s["status"] = "stopped" if status == "stopped" else "err"
            if error:
                live["error"] = error
            convs = r.convs
            conv = next((c for c in convs if c["id"] == conv_id), None)
            if conv:
                if status == "done" or began:
                    conv["started"] = True  # the session exists now: resume it next time
                if error and "No conversation found" in error:
                    conv.update(session=str(uuid.uuid4()), started=False)  # its file is gone
                conv["messages"][-1] = live
                r.save_convs(convs)
            r.live = r.live_conv = None
        r.bump()


def _short(name: str | None) -> str:
    return (name or "").removeprefix("mcp__lgs__")


def _why(ev: dict) -> str:
    text = str(ev.get("result") or ev.get("subtype") or "error")
    if re.search(r"credit|usage limit|rate limit|quota", text, re.I):
        return "이번 달 Agent SDK 크레딧(또는 사용 한도)을 다 썼어요. " + text[:200]
    return text[:300]
