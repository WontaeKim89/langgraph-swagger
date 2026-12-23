# ruff: noqa: E501
"""Runs of the real agent, started from the app: settings per project, the process, its events, and what went wrong.

The run itself happens in ``runner.py`` under the project's Python. This side starts and ends that process, keeps the
limits, turns its events into Trace replay's shape (``trace.build``) and explains errors from their type, status and
code line (``explain``): no model is asked, the same error always gets the same words.

Off until the person switches it on for a project. Records are stored like imported traces (app folder only, deleted
after ``trace_keep_days``); typed tokens and headers are held in memory for one run and never stored.
"""

from __future__ import annotations

import ast
import contextlib
import hashlib
import json
import os
import re
import secrets
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

from langgraph_swagger import infra, redact, runenv, runner
from langgraph_swagger import trace as tracemod
from langgraph_swagger.cli import PKG_PARENT, STATE_DIR

LIMITS = {"steps": 25, "seconds": 120, "llm": 20}
TOP = {"steps": 500, "seconds": 3600, "llm": 500}  # the most a person can set
QUESTION = ("message", "question", "query", "user_query", "user_input", "input", "prompt", "text", "content", "utterance", "q", "messages")
LIVE = ("starting", "running", "waiting")
MAX_EVENTS = 20_000
ALONE = 60  # seconds without a screen before a run is stopped: nobody can answer it or press stop
_BOOT = "import sys; p = sys.argv.pop(1); sys.path.insert(0, p); import langgraph_swagger.runner as r; sys.path.remove(p); r.main()"


class RunError(ValueError):
    """A message for the user."""


# ---------------------------------------------------------------------- what can be asked, and with which form
def _default(v: dict) -> Any:
    """A declared default as a value (the map keeps it as text); None when it is only known at run time."""
    text = v.get("default")
    if text is None or redact.MASK in text:
        return None
    with contextlib.suppress(ValueError, SyntaxError):
        return ast.literal_eval(text)
    return None


def _said(v: dict) -> dict:
    """What the page says beside the field: its tags and its default as written in the code."""
    return {**({"shown": v["default"]} if v.get("default") is not None else {}), **{k: v[k] for k in ("empty", "runtime", "unused") if v.get(k)},
            **({"required": None} if v.get("required") is None else {})}  # fmt: skip


def _field(v: dict, nested: bool) -> dict:
    t = re.sub(r"^Optional\[(.*)\]$", r"\1", (v.get("type") or "")).split("|")[0].strip()
    base = t.split("[")[0]
    kind = "bool" if base == "bool" else "int" if base == "int" else "float" if base == "float" else "text" if base in ("str", "UUID", "EmailStr", "date", "datetime", "") and not nested else "enum" if base == "Literal" else "json"
    given, req = _default(v), bool(v.get("required"))
    if given is None and req and kind == "text" and re.search(r"(^|_)(id|key)$|Id$", v["name"]):
        given = str(uuid.uuid5(uuid.NAMESPACE_DNS, v["name"])) if base == "UUID" else "test-1"
    out = {"name": v["name"], "in": v["in"], "type": v.get("type") or "", "kind": kind, "required": req, "default": given,
           "doc": v.get("description") or "", "secret": redact._secret_key(v["name"].split(".")[-1].replace("-", "_")), **_said(v)}  # fmt: skip
    if kind == "enum":
        out["options"] = [x.strip().strip("'\"") for x in t[8:-1].split(",")]
    return out


def _question(fields: list[dict], links: dict[str, set] | None = None) -> str | None:
    ok = [f for f in fields if f["kind"] in ("text", "json") and not f["secret"]]
    for name in QUESTION:
        hit = next((f["name"] for f in ok if f["name"].lower() == name or name in (links or {}).get(f["name"], ())), None)
        if hit:
            return hit
    return next((f["name"] for f in ok if f["kind"] == "text" and f["required"] and f["default"] is None), None)


def entries(model: dict) -> list[dict]:
    """The ways into the agent: each HTTP route that runs a graph, then the graph itself."""
    out = []
    for ep in model.get("entrypoints") or []:
        q = ep.get("request")
        if not q or not ep.get("invokes_graph"):
            continue
        method, _, path = ep["routes"][0].partition(" ")
        why = "WebSocket 은 지원하지 않습니다" if method == "WEBSOCKET" else "파일을 보내는 API 는 지원하지 않습니다" if q.get("form") == "multipart" else "이 라우터를 붙인 FastAPI 앱을 코드에서 찾지 못했습니다" if not q.get("app") else ""
        top = [v for v in q["values"] if not ("." in v["name"] and any(v["name"].replace("[]", "").startswith(p["name"] + ".") for p in q["values"]))]
        fields = [_field(v, any(x["name"].replace("[]", "").startswith(v["name"] + ".") for x in q["values"])) for v in top]
        for f, v in zip(fields, top):
            f["whole"] = bool(v.get("whole"))
            sub = [x for x in q["values"] if x["name"].startswith((v["name"] + ".", v["name"] + "[]."))]
            if sub and f["default"] is None and f["required"]:
                from langgraph_swagger.api_request import _example

                f["default"] = _example([v, *sub], None).get(v["name"])
        links = {v["name"]: {x["field"] for x in v.get("state") or []} for v in top}
        head = [{"name": a["name"] or "", "in": a["in"], "scheme": a["scheme"], "required": bool(a["required"]), "secret": True} for a in q["auth"] if a["name"]]
        head += [{"name": h["name"], "in": "header", "scheme": "", "secret": True, "required": bool(h["required"]), **_said(h)} for h in q["headers"] if h["name"].lower() not in {x["name"].lower() for x in head}]
        out.append({"key": f"{ep['file']}:{ep['function']}", "kind": "api", "route": ep["routes"][0], "method": method, "path": path, "why": why, "fields": fields,
                    "headers": head, "forwards": bool(q["forwards"]), "question": _question(fields, links), "many": bool((q.get("model") or {}).get("many")), "form": bool(q.get("form"))})  # fmt: skip
    main = next((g for g in model.get("graphs") or [] if g.get("kind") == "main"), None)
    if main and (model.get("meta") or {}).get("target"):
        sc = (model.get("schemas") or {}).get(main.get("state_schema") or "") or {}
        rows = [_field({"name": f["name"], "in": "state", "type": f.get("type"), "default": f.get("default"), "required": False}, False) for f in sc.get("fields") or []]
        for f, src in zip(rows, sc.get("fields") or []):
            if "message" in (src.get("reducer") or ""):
                f["kind"] = "json"
        if not rows:  # the map does not know the fields (an old langgraph, a schema made at run time)
            rows = [{**_field({"name": "state", "in": "state", "type": "dict", "default": {}, "required": True}, True), "kind": "json", "whole": True}]
        out.append({"key": "graph", "kind": "graph", "route": "그래프 직접 실행", "why": "", "fields": rows, "headers": [], "forwards": False, "question": _question(rows)})
    return out


def _value(f: dict, v: Any) -> Any:
    """A form value in the type the field declares."""
    if f["kind"] == "json" and isinstance(v, str):
        if f["name"].rpartition(".")[2] == "messages" and not v.lstrip().startswith(("[", "{")):
            return [{"role": "user", "content": v}]
        try:
            return json.loads(v)
        except ValueError:
            raise RunError(f"{f['name']}: JSON 형식이 아닙니다.") from None
    if f["kind"] in ("int", "float") and isinstance(v, str):
        try:
            return int(v) if f["kind"] == "int" else float(v)
        except ValueError:
            raise RunError(f"{f['name']}: 숫자를 입력하세요.") from None
    if f["kind"] == "bool" and isinstance(v, str):
        return v == "true"
    return v


def request_of(e: dict, values: dict, headers: list[dict]) -> tuple[dict, list[str]]:
    """The request for entry ``e`` out of the form, and the typed values that must be masked everywhere."""
    hide: list[str] = []
    got: dict[str, Any] = {}
    for f in e["fields"]:
        v = values.get(f["name"])
        if v is None or v == "" and f["kind"] != "text" or v == "" and not f["required"]:
            if f["required"] and v is None and f["kind"] != "text":
                raise RunError(f"{f['name']} 값이 필요합니다.")
            continue
        got[f["name"]] = _value(f, v)
        if f["secret"]:
            hide.append(str(v))
    if e["kind"] == "graph":
        whole = next((f["name"] for f in e["fields"] if f.get("whole")), None)
        if whole and not isinstance(got.get(whole), dict):
            raise RunError("state 는 {\"필드\": 값} 형식의 JSON 이어야 합니다.")
        return {"kind": "graph", "input": got[whole] if whole else got}, hide
    where = {f["name"]: f for f in e["fields"]}
    of = lambda k: {n: v for n, v in got.items() if where[n]["in"] == k}  # noqa: E731
    path = e["path"]
    for n, v in of("path").items():
        path = re.sub(r"\{" + re.escape(n) + r"(:[^}]*)?\}", lambda m, v=v: quote(str(v), safe="/" if (m.group(1) or "") == ":path" else ""), path)
    if "{" in path:
        raise RunError("주소에 들어갈 값이 비어 있습니다: " + ", ".join(re.findall(r"\{(\w+)", path)))
    req: dict = {"query": [{"name": n, "value": v if isinstance(v, (str, int, float)) else json.dumps(v)} for n, v in of("query").items()],
                 "cookies": [{"name": n, "value": str(v)} for n, v in of("cookie").items()], "headers": []}  # fmt: skip
    known = {(h["name"], h["in"]): h for h in e["headers"]}
    for h in headers:
        name, value, env = str(h.get("name") or "").strip(), str(h.get("value") or ""), str(h.get("env") or "").strip()
        d = known.get((name, h.get("in") or "header"), {})
        if not value and not env:
            if d.get("required"):
                raise RunError(f"{name} 값을 넣거나 환경변수 이름을 적어 주세요.")
            continue
        if not re.fullmatch(r"[A-Za-z0-9!#$%&'*+.^_`|~\-]{1,100}", name) or re.search(r"[\r\n]", value):
            raise RunError(f"헤더 {name[:40]} 의 이름이나 값에 쓸 수 없는 글자가 있습니다.")
        if env and not re.fullmatch(r"[A-Za-z_][\w\-.]{0,100}", env):
            raise RunError("환경변수 이름이 올바르지 않습니다.")
        hide.append(value)
        prefix = "Bearer " if d.get("scheme") in ("bearer", "oauth2", "openid") and not value.lower().startswith("bearer ") else ""
        if d.get("scheme") == "basic" and not value.lower().startswith("basic "):
            import base64

            value, prefix = base64.b64encode(value.encode()).decode(), "Basic "
        spot = {"query": "query", "cookie": "cookies"}.get(d.get("in", ""), "headers")
        req[spot].append({"name": name, "env": env, "prefix": prefix} if env else {"name": name, "value": value, "prefix": prefix})
    body = of("body")
    whole = next((n for n in body if where[n].get("whole")), None)
    if any(f["in"] == "body" for f in e["fields"]):
        req["json"] = body[whole] if whole else [body] if e.get("many") else body
    elif e.get("form"):
        req["form"] = {n: v if isinstance(v, str) else json.dumps(v) for n, v in of("form").items()}
    return {"kind": "api", "method": e["method"], "path": path, "request": req}, [h for h in hide if h]


# ---------------------------------------------------------------------- names for people
def label_of(env: list[str], key: str) -> str:
    """BOOKING_API_URL -> "Booking API"; without a variable, the address."""
    for n in env:
        words = re.sub(r"(?:^|[_\-]+)(BASE[_\-]*URL|URL|URI|ENDPOINT|HOSTNAME|HOST|SERVER|ADDR(ESS)?|DSN|BASE|CONN(ECTION)?[_\-]*STR(ING)?)$", "", n, flags=re.I)
        words = [w for w in re.split(r"[_\-]+", words) if w]
        if words:
            return " ".join(w.upper() if w.upper() in ("API", "LLM", "DB", "AI", "SQL", "URL", "RAG", "MCP") or len(w) < 3 else w.capitalize() for w in words)
    return key


def kind_of(row: dict) -> str:
    """llm / db / trace / http / other, for one address of the environment."""
    names = " ".join(row["env"])
    if re.search(r"LANGFUSE|LANGSMITH|LANGCHAIN|OTEL|PHOENIX|SENTRY|DATADOG|APPLICATIONINSIGHTS|JAEGER", names, re.I):
        return "trace"
    if row["scheme"] in ("postgres", "postgresql", "mysql", "mariadb", "redis", "rediss", "mongodb", "mssql", "sqlserver", "oracle", "clickhouse", "neo4j", "bolt", "amqp", "amqps", "kafka", "nats"):
        return "db"
    if re.search(r"OPENAI|ANTHROPIC|GEMINI|COHERE|MISTRAL|GROQ|OLLAMA|VLLM|LITELLM|LLM|EMBED|BEDROCK", names, re.I):
        return "llm"
    if row["scheme"] in ("http", "https"):
        return "http"
    return "db" if infra.kind_of(names)[1] == "data" and row["scheme"] != "https" else "other"


# ---------------------------------------------------------------------- an error in words
NOT_FOUND = re.compile(r"getaddrinfo|name or service not known|nodename nor servname|name resolution|no address associated|could not translate host", re.I)
REFUSED = re.compile(r"connection refused|connect call failed|all connection attempts failed|actively refused|could not connect|failed to establish", re.I)
ENV_NAME = re.compile(r"\b([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)\b")


def explain(t: dict, ctx: dict) -> dict:
    """{kind, title, checks} for the facts of runner.trouble(). ``ctx``: who (label of the address), model, llm (the
    failure is a model call), answer (the model's last text in this node), stage."""
    bases, types, msg, status = set(t.get("bases") or []), t.get("types") or [""], f"{t.get('message')}\n{t.get('root_message')}", t.get("status")
    env, who = t.get("env") or [], ctx.get("who") or t.get("host") or ("LLM" if ctx.get("llm") else "서버")
    where = f"{', '.join(env)}의 서버가 켜져 있는지" if env else f"{t.get('host') or '코드에 적힌 주소'}의 서버가 켜져 있는지"
    last = types[-1].rpartition(".")[2]
    out = lambda kind, title, *checks: {"kind": kind, "title": title, "checks": [c for c in checks if c]}  # noqa: E731
    if t.get("blocked"):
        text = str(t.get("root_message") or "")
        if "허용하지" in text or "추적" in text:
            what = "실행" if "사용을" in text else "연결"
            return out("blocked", f"허용하지 않은 {what} 때문에 멈췄습니다", text, "추적 도구가 필요한 코드면 연결 확인에서 켜세요" if "추적" in text else "필요한 연결이면 다시 실행해서 허용을 누르세요")
        return out("blocked", "취소한 호출 때문에 멈췄습니다", text, "다시 실행해서 확인을 누르거나, 연결 확인에서 이 주소의 방식을 바꾸세요")
    if "LinkedEnvFile" in bases:
        return out("env", "연결한 .env 파일을 읽지 못했습니다", runenv.WHY.get(t.get("key") or "", ""), "환경변수 탭에서 파일을 다시 고르세요")
    if "GraphRecursionError" in bases:
        return out("loop", "같은 노드를 계속 돌아 반복 한도를 넘었습니다", "반복에서 빠져나오는 조건이 이번 값으로 참이 되는지", "분기에 쓰는 state 필드를 쓰는 노드가 있는지")
    if re.search(r"no checkpointer set|requires.*checkpointer", msg, re.I):
        return out("checkpointer", "사람에게 묻고 이어 가려면 저장 기능(checkpointer)이 필요합니다", "그래프를 compile 할 때 checkpointer 를 넘기는지")
    if ctx.get("stage") == "import":
        miss = re.search(r"cannot import name '(\w+)' from '([\w.]+)'", msg)
        if miss:
            return out("import", f"{miss[2]} 에 {miss[1]} 이(가) 없습니다", "설치된 패키지의 버전이 서로 맞는지", "서로를 import 하는 파일이 있는지")
        if t.get("module") or "ImportError" in bases:
            return out("import", f"패키지 {t['module']} 를 불러오지 못했습니다" if t.get("module") else "프로젝트를 불러오지 못했습니다", "이 프로젝트의 Python 환경에 설치되어 있는지 (상단 설정에서 환경을 확인)")
        names = [n for n in dict.fromkeys(ENV_NAME.findall(msg)) if re.search(r"KEY|URL|ENDPOINT|HOST|TOKEN|SECRET|NAME|BASE|DSN|MODEL|VERSION|ID", n)][:4]
        names = names or ([f["name"] for f in t.get("fields") or [] if f.get("type") == "missing"][:6] if "Settings" in msg or "settings" in msg else [])
        if "KeyError" in bases and t.get("key") and re.fullmatch(r"[A-Za-z][\w\-]+", t["key"]) and "environ" in str(t.get("code")):
            names = [t["key"]]
        if names:
            return out("env", f"환경변수 {', '.join(names)} 가 비어 있습니다", "환경변수 탭에서 이 값이 채워져 있는지")
    if status in (401, 403) or bases & {"AuthenticationError", "PermissionDeniedError"}:
        return out("auth", f"{who}가 요청을 거절했습니다 ({status or 401}). 키가 없거나 권한이 없습니다", "키를 담는 환경변수가 이 서버의 것인지", "키가 만료되지 않았는지")
    if status == 404 or "NotFoundError" in bases:
        if ctx.get("llm") or re.search(r"model|deployment", msg, re.I):
            return out("model", "모델 또는 배포 이름을 찾지 못했습니다", f"요청한 이름 {ctx['model']} 이 이 서버에 있는지" if ctx.get("model") else "요청한 모델 이름이 이 서버에 있는지")
        return out("notfound", f"{who}에 이 주소가 없습니다 (404)", "주소의 앞부분과 경로가 맞는지")
    if status == 429 or "RateLimitError" in bases:
        return out("rate", f"{who}의 호출 한도를 넘었습니다 (429)", "잠시 뒤 다시 실행했을 때도 같은지", "같은 키를 다른 곳에서 많이 쓰고 있는지")
    if status and status >= 400:
        return out("http", f"{who}가 오류로 답했습니다 ({status})", "보낸 값이 그 API 가 받는 형식인지" if status < 500 else where)
    if bases & {"TimeoutError", "Timeout", "TimeoutException", "ReadTimeout", "ConnectTimeout", "APITimeoutError", "ServerTimeoutError", "timeout"} or re.search(r"timed out|timeout expired", msg, re.I):
        sec = re.search(r"=\s*([\d.]+)\s*$", t.get("timeout") or "")
        s = f"{float(sec.group(1)):g}초 안에" if sec else f"{ctx['took']:.0f}초 동안" if (ctx.get("took") or 0) >= 1 else "정해진 시간 안에"
        return out("timeout", f"{who}가 {s} 응답하지 않았습니다", where, "이 PC 에서 그 주소로 접속되는지", "원래 오래 걸리는 호출인지")
    if NOT_FOUND.search(msg):
        return out("dns", f"{who}의 주소를 찾지 못했습니다", f"{', '.join(env)} 에 적힌 주소가 맞는지" if env else "주소에 오타가 없는지", "사내 주소라면 VPN 에 연결되어 있는지")
    if bases & {"ConnectionError", "ConnectError", "APIConnectionError", "ClientConnectorError", "NewConnectionError", "InterfaceError"} or REFUSED.search(msg):
        return out("connect", f"{who}에 연결하지 못했습니다", where, "이 PC 에서 그 주소로 접속되는지")
    if bases & {"SQLAlchemyError", "DatabaseError", "PostgresError"}:
        return out("db", "데이터베이스가 요청을 처리하지 못했습니다", "표와 열 이름이 지금 DB 와 맞는지", "이 계정에 권한이 있는지")
    if "OutputParserException" in bases or ("ValidationError" in bases and (ctx.get("answer") or t.get("llm_output"))):
        return out("schema", "LLM 답이 정한 스키마와 맞지 않습니다", "프롬프트가 요구하는 필드와 스키마가 같은지", "답이 길이 제한으로 잘리지 않았는지")
    if "ValidationError" in bases:
        return out("value", "값이 코드에 정한 형식과 맞지 않습니다", "아래 필드에 들어가는 값의 타입")
    if "MemoryError" in bases:
        return out("memory", "메모리가 부족합니다")
    detail = f"{last}: {t['key']}" if last == "KeyError" and t.get("key") else last
    return out("code", f"코드에서 오류가 났습니다 ({detail})", "오류 줄에서 쓰는 값이 그때의 state 에 있는지" if last in ("KeyError", "AttributeError", "TypeError", "IndexError") else "")


# ---------------------------------------------------------------------- one run
class Run:
    def __init__(self, mgr: Runs, path: str, spec: dict, about: dict, model: dict) -> None:
        self.mgr, self.path, self.about, self.model = mgr, path, about, model
        self.id = "run-" + time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
        self.limits = spec["limits"]
        self.cond = threading.Condition()
        self.ver, self.status, self.stage = 1, "starting", "import"
        self.started = self.t_stage = time.time()
        self.waited, self.wait_from, self.w0 = 0.0, 0.0, 0.0
        self.obs: dict[str, dict] = {}
        self.nodes: set[str] = set()  # observation ids that are node runs
        self.log: list[dict] = []
        self.asks: list[dict] = []
        self.signals: list[dict] = []
        self.fail: dict | None = None
        self.response: dict | None = None
        self.limit: dict | None = None
        self.finished = False
        self.result: dict = {}
        self.events = 0
        self.masked = False  # the runner, which knows every value in use, has gone over the question
        self.seen = time.time()  # the last time a screen asked for this run
        self.proc = start_process(mgr.python(path), spec, mgr.root(path))
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=self._watch, daemon=True).start()

    # ---- the process
    def _read(self) -> None:
        for line in self.proc.stdout:  # type: ignore[union-attr]
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if isinstance(ev, dict):
                with self.cond:
                    self.events += 1
                    if self.events <= MAX_EVENTS:
                        with contextlib.suppress(KeyError, TypeError, AttributeError):  # a broken event is dropped
                            self._event(ev)
                    self.ver += 1
                    self.cond.notify_all()
        code = self.proc.wait()
        err = (self.proc.stderr.read() if self.proc.stderr else "")[-3000:]
        with self.cond:
            if self.status in LIVE:  # it ended without saying so
                self.status = "failed"
                self.fail = {"stage": "process", "trouble": None, "code": code, "text": redact.text(err)}
            self._finish()

    def _watch(self) -> None:
        """The time limit, kept here so code that never comes back cannot outlast it. Waiting for a person is free."""
        while self.status in LIVE:
            time.sleep(0.25)
            if time.time() - self.seen > ALONE:
                self._say("", "실행 화면이 닫혀서 중지했습니다")
                return self.stop()
            with self.cond:
                if self.status in ("starting", "running") and self.active() > self.limits["seconds"]:
                    self.limit = {"kind": "seconds", "max": self.limits["seconds"], "stage": self.stage}
                    self.status = "limit"
            if self.status == "limit":
                runner.kill_tree(self.proc.pid)

    def active(self) -> float:
        """Seconds spent since this stage began, without the time a person took to answer."""
        now = time.time()
        return now - self.t_stage - (self.waited - self.w0) - (now - self.wait_from if self.wait_from else 0)

    def stop(self, status: str = "stopped") -> None:
        with self.cond:
            if self.status not in LIVE:
                return
            self.status = status
            self.ver += 1
            self.cond.notify_all()
        runner.kill_tree(self.proc.pid)

    def tell(self, aid: str, value: Any) -> bool:
        with self.cond:
            if not any(a["id"] == aid for a in self.asks):
                return False
            self.asks = [a for a in self.asks if a["id"] != aid]
        try:
            self.proc.stdin.write(json.dumps({"id": aid, "value": value}) + "\n")  # type: ignore[union-attr]
            self.proc.stdin.flush()  # type: ignore[union-attr]
        except OSError:
            return False
        return True

    # ---- its events
    def _say(self, kind: str, text: str, node: str | None = None) -> None:
        self.log.append({"t": round(time.time() - self.started, 2), "kind": kind, "text": text, "node": node})
        del self.log[:-400]

    def _event(self, ev: dict) -> None:
        kind = ev["ev"]
        if self.status not in LIVE:
            return
        if kind == "typed":  # back from the runner without the project's secrets, which only it reads: now it may be kept
            self.about["question"], self.masked = ev["question"], True
            self.mgr.change(self.path, last={**self.mgr.settings(self.path)["last"], ev["entry"]: ev["keep"], "entry": ev["entry"]})
            return
        if kind == "stage":
            self.stage, self.t_stage, self.w0 = ev["stage"], time.time(), self.waited
            if ev["stage"] == "run":
                self.status = "running"
                self._say("start", f"{self.about['route']} 요청" if self.about["kind"] == "api" else "그래프 실행")
            else:
                self._say("start", "프로젝트를 불러오는 중")
        elif kind == "start":
            o = ev["o"]
            self.obs[o["id"]] = o
            if ev.get("node"):
                self.nodes.add(o["id"])
                self._say("node", "시작", o["metadata"]["langgraph_node"])
            elif o["type"] == "GENERATION":
                self._say("llm", f"LLM 호출 · {o.get('model') or ''}", o["metadata"].get("langgraph_node"))
            elif o["type"] == "TOOL":
                self._say("tool", f"{o['name']} 호출", o["metadata"].get("langgraph_node"))
        elif kind == "end":
            e = ev["o"]
            o = self.obs.get(e["id"])
            if not o:
                return
            o.update({k: v for k, v in e.items() if v is not None})
            if "http_status" in e:
                o["metadata"]["http.status_code"] = e["http_status"]
                self._say("http", f"{o['name']} · {e['http_status'] or '실패'}", o["metadata"].get("langgraph_node"))
            if o["id"] in self.nodes:
                out = o.get("output")
                keys = [k for k in (out.get("update") if tracemod._is_cmd(out) and isinstance(out.get("update"), dict) else out) if not k.startswith("__")] if isinstance(out, dict) else []
                text = "오류" if o.get("level") == "ERROR" else "사람 응답 대기" if isinstance(out, dict) and "__interrupt__" in out else f"{', '.join(keys[:4])}{' 외' if len(keys) > 4 else ''} 바뀜" if keys else "끝"
                self._say("bad" if o.get("level") == "ERROR" else "node", text, o["metadata"]["langgraph_node"])
        elif kind == "ask":
            if not self.asks and not self.wait_from:
                self.wait_from = time.time()
            self.asks.append({k: v for k, v in ev.items() if k not in ("ev", "t")})
            self.status = "waiting"
        elif kind == "asked":
            self.asks = [a for a in self.asks if a["id"] != ev["id"]]
            if not self.asks and self.wait_from:
                self.waited += time.time() - self.wait_from
                self.wait_from, self.status = 0.0, "running" if self.stage == "run" else "starting"
        elif kind == "signal":
            self.signals.append({k: v for k, v in ev.items() if k not in ("ev", "t")})
        elif kind == "response":
            self.response = {k: ev.get(k) for k in ("status", "type", "body")}
            self._say("start", f"응답 {ev.get('status')}")
        elif kind == "limit":
            self.limit = {k: v for k, v in ev.items() if k not in ("ev", "t")}
            self.status = "limit"
        elif kind == "fail":
            self.fail = {"stage": self.stage, "trouble": ev["trouble"]}
        elif kind == "done":
            self.status = "done" if ev["ok"] and not self.fail and (self.response or {}).get("status", 200) < 400 else "failed"

    # ---- what the page reads
    def tr(self) -> dict:
        roots = [o for o in self.obs.values() if o["type"] == "SPAN" and not o.get("parentObservationId") and "http.url" not in o["metadata"]]
        return {"id": self.id, "name": "run", "timestamp": runner._iso(self.started), "release": None, "sha": None, "sha_from": None,
                "input": next((o["input"] for o in roots if isinstance(o.get("input"), dict)), None), "output": roots[-1].get("output") if roots else None,
                "question": self.about["question"], "observations": list(self.obs.values()), "html_path": None}  # fmt: skip

    def replay(self) -> dict:
        return tracemod.build(self.tr(), self.model)

    def _finish(self) -> None:
        now = runner._iso()
        for o in self.obs.values():
            if not o.get("endTime"):  # the run ended in the middle of it
                o["endTime"], o["cut"] = now, True
        if not self.masked:
            self.about["question"] = ""
        self.result = {**self.verdict(), "seconds": round(time.time() - self.started - self.waited, 2)}
        try:
            self.save()
        except Exception as e:  # the answer on screen matters more than its copy
            self.mgr.log(f"run {self.id}: not saved ({type(e).__name__})")
        self.finished = True
        self.mgr.log(f"run {self.id}: {self.status}, {len(self.nodes)} node runs")
        self.asks = []
        self.ver += 1
        self.cond.notify_all()

    def save(self) -> None:
        tr = self.tr()
        about = {**self.about, "status": self.status, **self.result}
        raw = {k: tr[k] for k in ("id", "name", "timestamp", "input", "output", "observations")} | {"lgs_run": about}
        home = self.mgr.app.home
        meta = tracemod.save(home, self.path, json.dumps(raw, ensure_ascii=False), tr, "run")
        meta["run"] = {k: about.get(k) for k in ("route", "status", "seconds")} | {"node": (self.result.get("problem") or {}).get("node")}
        meta["version"] = {"kind": "now", "map": "current"}
        tracemod.write_meta(home, self.path, meta)
        with contextlib.suppress(OSError):  # what the agent saw may be personal: this account only
            tracemod.store_dir(home, self.path).chmod(0o700)

    def verdict(self) -> dict:
        r = self.replay()
        return {"problem": self.problem(r), "signals": self.notices(r), "answer": self.answer(), "response": self.response}

    def answer(self) -> str | None:
        """The text a person would read: the last message or an answer-like field of the graph's output."""
        out = self.tr()["output"]
        if isinstance(out, dict):
            for k in ("final_answer", "answer", "response", "output", "result", "reply", "generation"):
                if isinstance(out.get(k), str) and out[k].strip():
                    return out[k]
            msgs = out.get("messages")
            if isinstance(msgs, list) and msgs and isinstance(msgs[-1], dict) and msgs[-1].get("type") in ("ai", "assistant") and msgs[-1].get("content"):
                c = msgs[-1]["content"]
                return c if isinstance(c, str) else json.dumps(c, ensure_ascii=False)
        return None

    def problem(self, r: dict) -> dict | None:
        """The one thing that ended the run, with where it is, what was sent and what it left undone."""
        if self.status in ("done", "stopped"):
            return None
        if self.limit:
            return self._limit_problem(r)
        bad = [o for o in self.obs.values() if o["id"] in self.nodes and o.get("trouble")]
        bad.sort(key=lambda o: (-o["metadata"].get("langgraph_checkpoint_ns", "").count("|"), o["startTime"]))
        o = bad[0] if bad and (self.fail or (self.response or {}).get("status", 200) >= 400) else None
        t = o["trouble"] if o else (self.fail or {}).get("trouble")
        if not t:
            if self.fail and self.fail["stage"] == "process":
                return {"kind": "process", "title": "실행 프로세스가 갑자기 끝났습니다", "node": None, "sub": f"종료 코드 {self.fail['code']}", "raw": self.fail["text"],
                        "checks": ["이 프로젝트의 Python 이 실행되는지 (상단 설정)", "네이티브 라이브러리가 죽지 않았는지"], "rows": []}  # fmt: skip
            st = (self.response or {}).get("status")
            words = {401: "토큰이 없거나 맞지 않습니다", 403: "이 토큰에는 권한이 없습니다", 404: "이 주소를 찾지 못했습니다", 422: "요청 값이 API 가 받는 형식과 다릅니다"}
            return {"kind": "api", "title": f"API 가 {st} 로 답했습니다" + (f". {words[st]}" if st in words else ""), "node": None, "sub": "그래프가 실행되기 전에 API 가 답했습니다." if not self.nodes else "",
                    "rows": [], "raw": str((self.response or {}).get("body") or "")[:4000], "checks": ["요청 값과 토큰, 헤더"] if st in words else []}  # fmt: skip
        ns = o["metadata"].get("langgraph_checkpoint_ns") if o else None
        near = [x for x in self.obs.values() if ns and x["metadata"].get("langgraph_checkpoint_ns") == ns and x["id"] not in self.nodes]
        gens = [x for x in near if x["type"] == "GENERATION"]
        https = [x for x in near if "http.url" in x["metadata"]]
        llm = bool(gens and gens[-1].get("level") == "ERROR")
        call = None if llm else next((x for x in reversed(https) if x.get("level") == "ERROR" or (x["metadata"].get("http.status_code") or 0) >= 400 or t.get("url") == x["metadata"]["http.url"]), None)
        ends = lambda x: tracemod._ts(x.get("endTime")) - tracemod._ts(x["startTime"])  # noqa: E731
        last_text = (gens[-1].get("output") or {}) if gens and gens[-1].get("level") != "ERROR" else None
        ctx = {"stage": (self.fail or {}).get("stage"), "llm": llm, "model": gens[-1].get("model") if gens else None, "answer": last_text,
               "who": label_of(t.get("env") or [], t.get("host") or "") or None, "took": ends(call) if call else ends(gens[-1]) if llm else None}  # fmt: skip
        p = {**explain(t, ctx), "node": o["metadata"]["langgraph_node"] if o else None, "raw": t["raw"], "rows": []}
        row = lambda label, kind, value: value and p["rows"].append({"label": label, "kind": kind, "value": value})  # noqa: E731
        p["sub"] = f"{p['node']} 노드에서 실행이 멈췄습니다." if p["node"] else {"import": "프로젝트를 불러오다 멈췄습니다. 그래프는 실행되지 않았습니다.", "run": "그래프 밖에서 멈췄습니다."}.get(ctx["stage"] or "", "")
        row("코드", "loc", t.get("at"))
        row("부른 곳", "loc", t.get("by"))
        row("오류", "text", t["message"][:300] if p["kind"] in ("code", "db", "import", "memory") else None)
        if call:
            row("보낸 값", "sent", {"line": f"{call['metadata']['http.method']} {call['metadata']['http.url']}", "body": call.get("input")})
        elif t.get("host"):
            row("주소", "text", t["host"])
        row("환경변수", "names", t.get("env") if p["kind"] in ("timeout", "dns", "connect", "auth", "notfound", "http", "rate") else None)
        if p["kind"] == "auth":
            row("키 이름", "names", self._keys(t))
        if p["kind"] == "timeout":
            row("제한 시간", "code", t.get("timeout"))
            row("걸린 시간", "text", f"{ctx['took']:.2f}초" if ctx["took"] else None)
        if p["kind"] in ("model", "rate", "schema", "auth", "timeout", "connect") and llm or p["kind"] == "schema":
            row("모델", "text", ctx["model"])
        if p["kind"] == "rate":
            T = r["totals"]
            row("이번 실행", "text", f"LLM 호출 {T['llm']}번 · 토큰 {T['tin'] + T['tout']:,}")
        row("틀린 필드", "fields", t.get("fields"))
        if p["kind"] == "schema":
            got = t.get("llm_output") or (last_text.get("content") or last_text.get("tool_calls") if isinstance(last_text, dict) else last_text)
            row("LLM 답", "pre", got if isinstance(got, str) else json.dumps(got, ensure_ascii=False, indent=1) if got else None)
        if p["kind"] == "loop":
            row("반복한 순서", "text", self._loop(r))
            row("분기 값", "values", self._branch(r))
        row("영향", "text", self._effect(r, p["node"]))
        step = next((s for s in reversed(r["steps"]) if s["node"] == p["node"] and s["error"]), None)
        row("그때의 state", "state", self._state(step, t))
        return p

    def _keys(self, t: dict) -> list[str]:
        """Names of the variables that may hold the refused key: beside the address's own, else read in that file."""
        secret = [x for x in (self.model.get("infra") or {}).get("env") or [] if x.get("kind") == "secret"]
        near = [x["name"] for x in secret for n in t.get("env") or [] if x["name"].split("_")[0] == n.split("_")[0]]
        return sorted(set(near) or {x["name"] for x in secret if any(b.get("file") == (t.get("at") or [""])[0] for b in x.get("read_by") or [])})[:6]

    def _limit_problem(self, r: dict) -> dict:
        k, n = self.limit["kind"], self.limit["max"]  # type: ignore[index]
        title = {"steps": f"한도인 {n}단계를 넘어 멈췄습니다", "seconds": f"한도인 {n}초를 넘어 멈췄습니다", "llm": f"LLM 호출 한도 {n}번을 넘어 멈췄습니다"}[k]
        if k == "seconds" and self.limit.get("stage") == "import":  # type: ignore[union-attr]
            title = f"프로젝트를 불러오는 데 {n}초가 넘어 멈췄습니다"
        cut = next((o for o in reversed(list(self.obs.values())) if o["id"] in self.nodes and o.get("cut")), None)
        node = cut["metadata"]["langgraph_node"] if cut else None
        rows = [{"label": "반복한 순서", "kind": "text", "value": self._loop(r)}] if k != "seconds" and self._loop(r) else []
        if k == "steps" and self._branch(r):
            rows.append({"label": "분기 값", "kind": "values", "value": self._branch(r)})
        return {"kind": "limit", "title": title, "node": node, "sub": "다음 호출을 보내기 전에 끝냈습니다." if k == "llm" else "실행 프로세스를 끝냈습니다.", "rows": rows,
                "checks": ["원래 이만큼 필요한 실행이면 연결 확인 아래에서 한도를 늘리세요", "같은 노드를 반복하고 있지 않은지" if k != "seconds" else "오래 걸린 단계가 무엇인지"], "raw": ""}  # fmt: skip

    @staticmethod
    def _loop(r: dict) -> str | None:
        """The shortest tail of node names that repeats at the end of a level: "a → b → a" ."""
        for level in {s["parent"] for s in r["steps"]}:
            names = [s["node"] for s in r["steps"] if s["parent"] == level]
            for n in range(1, 9):
                if len(names) >= n * 3 and names[-n:] * 2 == names[-3 * n : -n]:
                    k = 1
                    while names[-n * (k + 1) : -n * k] == names[-n:]:
                        k += 1
                    return " → ".join(names[-n:]) + f" ({k}번)"
        return None

    @staticmethod
    def _branch(r: dict) -> list[dict] | None:
        s = next((s for s in reversed(r["steps"]) if (s.get("route") or {}).get("kind") == "branch"), None)
        return [{"name": v["field"], "value": v["value"]} for v in s["route"]["values"]][:6] or None if s else None

    def _effect(self, r: dict, node: str | None) -> str | None:
        """What certainly did not run after this node: the edges without a condition."""
        g = next((g for g in self.model.get("graphs") or [] if g.get("kind") == "main"), None)
        top = next((s for s in reversed(r["steps"]) if not s["parent"]), None)
        if not g or not node or not top:
            return None
        cur, left = top["node"], []
        while len(left) < 20:
            nxt = [e for e in g.get("edges") or [] if e["source"] == cur]
            if len(nxt) != 1 or nxt[0].get("kind") == "conditional" or nxt[0]["target"] in ("__end__", "?", *left):
                break
            cur = nxt[0]["target"]
            left.append(cur)
        return (f"{', '.join(left)} 가 실행되지 않아 답변이 없습니다" if left else "답변이 없습니다") if not self.answer() else None

    @staticmethod
    def _state(step: dict | None, t: dict) -> list[dict] | None:
        if not step:
            return None
        st = step.get("input_state") or {}
        code = str(t.get("code") or "")
        short = [k for k, v in st.items() if isinstance(v, (str, int, float, bool)) and v not in ("", None)]
        short.sort(key=lambda k: k not in code)  # the ones the failing line names come first
        return [{"name": k, "value": st[k] if not isinstance(st[k], str) else st[k][:120]} for k in short[:8]] or None

    def notices(self, r: dict) -> list[dict]:
        """Things that are certain and worth a look although nothing stopped: no judgement of the answer itself."""
        out = []
        for s in self.signals:
            if s["kind"] == "retry":
                same = next((x for x in out if x["kind"] == "retry" and x["node"] == s.get("node")), None)
                text = f"{s.get('what') or '호출'} 을(를) 다시 보냈습니다 ({s.get('attempt')}번째{', ' + str(s['status']) if s.get('status') else ''})"
                if same:
                    same["text"] = text
                else:
                    out.append({"kind": "retry", "node": s.get("node"), "text": text})
            elif s["kind"] == "no_dotenv":
                out.append({"kind": "env", "node": None, "text": "이번 실행에 쓴 .env 나 입력한 값이 없습니다"})
            elif s["kind"] == "no_httpx":
                out.append({"kind": "entry", "node": None, "text": "이 환경에 httpx 가 없어 API 를 거치지 않고 그래프를 직접 불렀습니다"})
            elif s["kind"] == "lent":
                out.append({"kind": "entry", "node": None, "text": "이 그래프에는 checkpointer 가 없어 앱이 이번 실행에만 임시 저장소를 붙여 이어 갔습니다. 서비스에서는 멈춘 뒤 이어 갈 수 없습니다"})
            elif s["kind"] == "no_state":
                out.append({"kind": "entry", "node": None, "text": "그래프의 저장소가 이미 닫혀 멈춘 질문이 있는지 확인하지 못했습니다"})
        runs: dict[str, int] = {}
        for o in self.obs.values():
            node, res = o["metadata"].get("langgraph_node"), o.get("output")
            if o["id"] in self.nodes:
                ns = o["metadata"].get("langgraph_checkpoint_ns") or ""
                runs[ns] = runs.get(ns, 0) + (o.get("level") == "ERROR")
                if o.get("level") == "ERROR" and self.status == "done":
                    out.append({"kind": "handled", "node": node, "text": f"노드 오류가 났지만 실행은 이어졌습니다: {o.get('statusMessage')}"[:300], "at": o["trouble"].get("at")})
                continue
            if o["type"] in ("TOOL", "GENERATION") and o.get("level") == "ERROR" and self.status == "done":
                out.append({"kind": "handled", "node": node, "text": f"{o['name']} 오류를 코드가 처리했습니다: {o.get('statusMessage')}"[:300], "at": (o.get("trouble") or {}).get("at")})
            if "http.url" in o["metadata"] and self.status == "done" and (o.get("level") == "ERROR" or (o["metadata"].get("http.status_code") or 0) >= 400):
                out.append({"kind": "handled", "node": node, "text": f"{o['name']} 이 {o['metadata'].get('http.status_code') or '실패'} 로 끝났지만 실행은 이어졌습니다"})
            if o["type"] == "GENERATION" and re.fullmatch(r"length|max_tokens|max_output_tokens|MAX_TOKENS", str(o.get("finish") or "")):
                out.append({"kind": "cut", "node": node, "text": f"LLM 답이 길이 제한으로 잘렸습니다 ({o.get('model') or o['name']})"})
            if (o["type"] == "TOOL" or "http.url" in o["metadata"]) and o.get("endTime") and not o.get("cut") and o.get("level") != "ERROR" and empty(res) and ("output" in o or o["type"] == "TOOL"):
                out.append({"kind": "empty", "node": node, "text": f"{o['name']} 의 결과가 비어 있습니다"})
        mains = [s for s in r["steps"] if not s["parent"]]
        if len(mains) > 1:
            s = max(mains, key=lambda s: s["dur"])
            if s["dur"] >= 0.5:
                out.append({"kind": "slow", "node": s["node"], "text": f"가장 오래 걸린 단계: {s['dur']:.2f}초"})
        return out[:40]

    def view(self) -> dict:
        r = self.replay()
        if not self.finished:  # the values come once, at the end
            r["steps"] = [{**s, "input_state": {}, "update": None, "changed": [], "calls": [{k: c.get(k) for k in ("kind", "name", "model", "dur")} for c in s["calls"]]} for s in r["steps"]]
        return {"id": self.id, "ver": self.ver, "status": self.status, "stage": self.stage, "finished": self.finished, "about": self.about, "limits": self.limits,
                "active": round(max(0.0, time.time() - self.started - self.waited - (time.time() - self.wait_from if self.wait_from else 0)), 1),
                "log": self.log[-120:], "ask": self.asks[0] if self.asks else None, "asks": len(self.asks), "replay": r, **self.result}  # fmt: skip


def empty(v: Any) -> bool:
    """[] / {} / "" / null, also as JSON text, or an object whose lists are all empty ({"results": []})."""
    if isinstance(v, str):
        s = v.strip()
        if s[:1] in "[{":
            with contextlib.suppress(ValueError):
                return empty(json.loads(s))
        return s in ("", "null", "None")
    if isinstance(v, dict):
        lists = [x for x in v.values() if isinstance(x, list)]
        return not v or bool(lists) and not any(lists) and not any(isinstance(x, (str, dict)) and x for x in v.values())
    return v is None or v == []


def start_process(python: list[str], spec: dict, cwd: str) -> subprocess.Popen:
    """The runner in the project's Python, in its own process group. The spec (it can hold typed tokens) goes over
    stdin: it is in no argument list, no environment and no file."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("LGS_") and k not in ("VIRTUAL_ENV", "PYTHONSTARTUP")}
    env |= {"PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1", "NO_COLOR": "1"}
    kw: dict = {"creationflags": 0x00000200 | 0x08000000} if os.name == "nt" else {"start_new_session": True}  # new group, no console window
    p = subprocess.Popen([*python, "-c", _BOOT, PKG_PARENT], cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", **kw)  # fmt: skip
    with contextlib.suppress(OSError):
        p.stdin.write(json.dumps(spec) + "\n")  # type: ignore[union-attr]
        p.stdin.flush()  # type: ignore[union-attr]
    return p


# ---------------------------------------------------------------------- the app's side of it
class Runs:
    def __init__(self, app: Any) -> None:
        self.app = app
        self.token = secrets.token_urlsafe(24)  # only in the run page this app serves
        self.lock = threading.RLock()
        self.run: Run | None = None
        self.checking: subprocess.Popen | None = None
        self.env = runenv.RunEnv(self)  # the variables a run needs: typed values, the linked .env

    def log(self, text: str) -> None:
        from langgraph_swagger.app import applog

        applog(text)

    # ---- per project: on / off, allowed addresses, last form values (never a token or header value)
    def _file(self, path: str) -> Path:
        return self.app.home / "runs" / f"{hashlib.sha1(path.encode()).hexdigest()[:16]}.json"

    def settings(self, path: str) -> dict:
        try:
            got = json.loads(self._file(path).read_text("utf-8"))
        except (OSError, ValueError):
            got = {}
        base = {"on": False, "allow": [], "real": [], "unseen": [], "tracing": False, "limits": dict(LIMITS), "last": {}, "envfile": None, "keep": False}
        return {**base, **(got if isinstance(got, dict) else {})}

    def change(self, path: str, **kw: Any) -> dict:
        with self.lock:
            s = {**self.settings(path), **kw}
            f = self._file(path)
            f.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            tmp = f.with_suffix(".tmp")
            tmp.write_text(json.dumps(s, ensure_ascii=False), "utf-8")
            os.replace(tmp, f)
            return s

    def forget(self, path: str, values: bool = True) -> None:
        """The project left the list. ``values``: also delete typed values that were kept (the person is asked)."""
        if self.run and self.run.path == path:
            self.run.stop()
        kept = self.settings(path)["keep"]
        if kept and values:
            with contextlib.suppress(runenv.EnvError):  # said in the app log; the list entry goes all the same
                self.env.wipe(path)
                kept = False
            if kept:
                self.log("run: kept values could not be deleted")
        self.env.forget(path)
        self._file(path).unlink(missing_ok=True)
        if kept:
            self.change(path, keep=True)  # so they are found, and can be deleted, when the project comes back

    def close(self) -> None:
        for p in (self.run and self.run.proc, self.checking):  # whatever its state says: nothing outlives the app
            if p and p.poll() is None:
                runner.kill_tree(p.pid)

    # ---- the project
    def root(self, path: str) -> str:
        from langgraph_swagger.app import code_root

        return code_root(self.app.entry(path))

    def python(self, path: str) -> list[str]:
        from langgraph_swagger.app import pick_python
        from langgraph_swagger.lgs import load_build_json

        py, src = pick_python(Path(path), self.app.entry(path).get("python"), load_build_json(Path(self.root(path))))
        if src == "none":
            raise RunError("이 프로젝트의 Python 환경을 찾지 못했습니다. 상단의 설정에서 환경을 설치하거나 고른 뒤 다시 실행하세요.")
        if len(py) > 1:  # uv would first download the environment: that belongs to a build, not to a run
            raise RunError("이 프로젝트의 Python 환경이 아직 없습니다. 상단의 다시 빌드로 환경을 만든 뒤 실행하세요.")
        return py

    def model(self, path: str) -> dict:
        try:
            return json.loads(Path(self.root(path), STATE_DIR, "model.json").read_text("utf-8"))
        except (OSError, ValueError):
            raise RunError("지도가 아직 없습니다. 지도를 먼저 그려 주세요.") from None

    def _spec(self, path: str, model: dict, s: dict, mode: str) -> dict:
        """What the runner is told. It holds typed values: it goes over stdin and is never logged or stored."""
        rows, _ = runenv.needs(model)
        return {"mode": mode, "root": self.root(path), "dotenv": path, "target": model["meta"].get("target"), "limits": s["limits"], "tracing": s["tracing"],
                "allow": s["allow"], "real": s["real"], "unseen": s["unseen"], "llm": s.get("llm") or [],
                "env": [x["name"] for x in rows if x["kind"] in ("address", "secret")], **self.env.spec(path)}  # fmt: skip

    def state(self, path: str) -> dict:
        s = self.settings(path)
        if not s["on"]:
            return {"on": False}
        run = self.run if self.run and self.run.path == path else None
        out = {"on": True, "limits": s["limits"], "tracing": s["tracing"], "real": s["real"], "unseen": s["unseen"], "last": s["last"], "recent": self.recent(path), "run": None}
        with contextlib.suppress(RunError):
            out["entries"] = entries(self.model(path))
            out["env"] = self.env.view(path)
        if run:
            with run.cond:
                out["run"] = run.view()
        return out

    def recent(self, path: str) -> list[dict]:
        self.app.trace_sweep()
        return [{k: m.get(k) for k in ("id", "question", "timestamp", "run")} for m in tracemod.listing(self.app.home, path) if m.get("source") == "run"][:30]

    def check(self, path: str) -> dict:
        """The addresses the environment names, and whether the allowed ones answer (runner.check in a short process)."""
        s, model = self.settings(path), self.model(path)
        p = start_process(self.python(path), self._spec(path, model, s, "check"), self.root(path))
        self.checking = p
        timer = threading.Timer(30, runner.kill_tree, (p.pid,))
        timer.start()
        try:
            got = next((e for e in (json.loads(x) for x in p.stdout if x.startswith("{")) if e.get("ev") == "connections"), None)  # type: ignore[union-attr]
        finally:
            timer.cancel()
            p.stdin.close()  # type: ignore[union-attr]
        if not got:
            tail = redact.text(p.stderr.read() if p.stderr else "").strip().splitlines()
            raise RunError("연결을 확인하지 못했습니다. " + (tail[-1][:300] if tail else "실행 프로세스가 응답하지 않았습니다."))
        rows = []
        for r in got["rows"]:
            kind = kind_of(r)
            rows.append({**r, "kind": kind, "label": label_of(r["env"], r["key"]), "allowed": r["key"] in s["allow"], "real": r["key"] in s["real"]})
        known = {r["key"] for r in rows}
        rows += [{"key": k, "scheme": "", "env": [], "kind": "code", "label": k, "allowed": True, "real": k in s["real"]} for k in s["allow"] if k not in known]
        order = {"llm": 0, "db": 1, "http": 2, "other": 3, "code": 4, "trace": 5}
        rows.sort(key=lambda r: (order[r["kind"]], r["label"]))
        self.change(path, llm=[r["key"] for r in rows if r["kind"] == "llm"])
        return {"rows": rows, "proxy": got["proxy"], "unseen": s["unseen"]}

    def start(self, path: str, body: dict) -> dict:
        s, model = self.settings(path), self.model(path)
        e = next((x for x in entries(model) if x["key"] == body.get("entry")), None)
        if not e:
            raise RunError("실행할 API 를 찾지 못했습니다. 지도를 다시 그린 뒤 시도하세요.")
        if e["why"]:
            raise RunError(e["why"])
        values = body.get("values") if isinstance(body.get("values"), dict) else {}
        heads = [h for h in body.get("headers") or [] if isinstance(h, dict)]
        entry, hide = request_of(e, values, heads)
        question = str(values.get(e["question"]) or "")[:2000] if e["question"] else ""
        if e["kind"] == "api":
            entry["app"] = next(x["request"]["app"] for x in model["entrypoints"] if x.get("request") and f"{x['file']}:{x['function']}" == e["key"])
        graph = next((x for x in entries(model) if x["kind"] == "graph"), None)
        qf = next((f for f in graph["fields"] if f["name"] == graph["question"]), None) if graph else None
        spec = {**self._spec(path, model, s, "run"), "entry": entry, "secrets": hide, "direct": {qf["name"]: _value(qf, question)} if qf else {}}
        keep = {"values": {f["name"]: values[f["name"]] for f in e["fields"] if f["name"] in values and not f["secret"]},
                "env": {h["name"]: h["env"] for h in heads if h.get("env") and h.get("name")}}  # fmt: skip
        with self.lock:
            if self.run and self.run.status in LIVE:
                raise RunError("이미 실행 중입니다. 끝나거나 중지한 뒤 다시 실행하세요.")
            for h in sorted(hide, key=len, reverse=True):
                question = question.replace(h, redact.MASK) if len(h) > 3 else question
            spec["typed"] = {"question": question, "entry": e["key"], "keep": keep}
            self.run = Run(self, path, spec, {"route": e["route"], "kind": e["kind"], "question": redact.text(question)}, model)
        self.log(f"run {self.run.id}: started")
        return {"ok": True, "id": self.run.id}

    def answer(self, path: str, body: dict) -> dict:
        run = self.run
        ask = next((a for a in run.asks if a["id"] == body.get("id")), None) if run and run.path == path else None
        if not run or not ask:
            raise RunError("이미 답했거나 끝난 질문입니다.")
        v = body.get("value")
        if ask["kind"] in ("address", "unseen") and v:
            name = "allow" if ask["kind"] == "address" else "unseen"
            self.change(path, **{name: sorted({*self.settings(path)[name], ask["key"]})})
        if ask["kind"] == "write":
            if v == "always":
                self.change(path, real=sorted({*self.settings(path)["real"], ask["key"]}))
            elif v is not True:
                v = False
            with run.cond:
                run._say("http" if v else "bad", f"{ask['method']} {urlsplit(ask['url']).path} {'확인 받음 · 보냄' if v else '취소함'}", ask.get("node"))
        return {"ok": run.tell(ask["id"], v)}

    def record(self, path: str, tid: str) -> dict:
        """One stored run on the current map."""
        meta = tracemod.read_meta(self.app.home, path, tid)
        if not meta or meta.get("source") != "run":
            raise RunError("실행 기록을 찾지 못했습니다.")
        f = tracemod.store_dir(self.app.home, path) / f"{tracemod.safe_id(tid)}.json"
        raw = json.loads(f.read_text("utf-8"))
        about = raw["lgs_run"]
        tr = {**raw, "release": None, "sha": None, "sha_from": None, "question": meta["question"]}
        return {"id": tid, "ver": 0, "finished": True, "about": about, "log": [], "ask": None, "asks": 0, "replay": tracemod.build(tr, self.model(path)),
                **{k: about.get(k) for k in ("status", "problem", "signals", "answer", "response", "seconds")}}  # fmt: skip

    # ---- HTTP: every /api/run/* request (app.py checked Host and Origin)
    def route(self, name: str, path: str, token: str, body: dict, post: bool) -> tuple[dict, int]:
        if not secrets.compare_digest(token.encode(), self.token.encode()):
            return {"error": "실행 화면에서만 부를 수 있습니다."}, 403
        try:
            if name == "state" and not post:
                return self.state(path), 200
            if name == "on" and post:
                if not body.get("on") and self.run and self.run.path == path:
                    self.run.stop()
                if not body.get("on") and body.get("forget"):
                    self.env.wipe(path)
                self.change(path, on=bool(body.get("on")))
                return self.state(path), 200
            if not self.settings(path)["on"]:
                return {"error": "이 프로젝트에서는 실행 기능이 꺼져 있습니다."}, 409
            if name == "poll" and not post:
                run = self.run
                if not run or run.path != path:
                    return {"run": None}, 200
                with run.cond:
                    seen = str(body.get("ver") or "")
                    run.cond.wait_for(lambda: str(run.ver) != seen or run.finished, timeout=15)
                    run.seen = time.time()
                    return {"run": run.view()}, 200
            if name == "env" and not post:
                return self.env.view(path), 200
            if name == "record" and not post:
                return self.record(path, str(body.get("id") or "")), 200
            if not post:
                return {"error": "not found"}, 404
            if name == "check":
                return self.check(path), 200
            if name == "envfind":
                return self.env.find(path), 200
            if name in ("envlink", "envpick", "envunlink", "envset", "envpaste", "envdrop", "envkeep"):
                return self._env(name, path, body), 200
            if name == "allow":  # an address or a way out, allowed or taken back; a write mode
                known = {"address": "allow", "real": "real", "unseen": "unseen"}[str(body.get("kind"))]
                keys = [str(k)[:300] for k in body.get("keys") or []][:200]
                have = set(self.settings(path)[known])
                self.change(path, **{known: sorted(have | set(keys) if body.get("on") else have - set(keys))})
                return {"ok": True}, 200
            if name == "options":
                kw: dict = {}
                if "tracing" in body:
                    kw["tracing"] = bool(body["tracing"])
                if isinstance(body.get("limits"), dict):
                    kw["limits"] = {k: max(1, min(TOP[k], int(body["limits"].get(k) or LIMITS[k]))) for k in LIMITS}
                s = self.change(path, **kw)
                return {"limits": s["limits"], "tracing": s["tracing"]}, 200
            if name == "start":
                return self.start(path, body), 200
            if name == "answer":
                return self.answer(path, body), 200
            if name == "stop":
                if self.run and self.run.path == path:
                    self.run.stop()
                return {"ok": True}, 200
            if name == "delete":
                tid = str(body.get("id") or "")
                if self.run and self.run.id == tid and self.run.finished:
                    self.run = None
                m = tracemod.read_meta(self.app.home, path, tid)
                ok = bool(m and m.get("source") == "run") and tracemod.delete(self.app.home, path, tid)
                return {"ok": ok, "recent": self.recent(path)}, 200
        except (RunError, runenv.EnvError) as e:
            return {"error": str(e)}, 200
        except (KeyError, TypeError, ValueError) as e:
            return {"error": f"요청을 이해하지 못했습니다 ({type(e).__name__})."}, 400
        return {"error": "not found"}, 404

    def _env(self, name: str, path: str, body: dict) -> dict:
        """One change to the variables, answered with how things are now (names and sources, no value)."""
        out: dict = {}
        try:
            if name == "envlink":
                self.env.link(path, str(body.get("id") or ""))
            elif name == "envpick":
                out["cancelled"] = not self.env.pick(path)
            elif name == "envunlink":
                self.change(path, envfile=None)
            elif name == "envset":
                self.env.set_one(path, str(body.get("name") or ""), body.get("value"))
            elif name == "envpaste":
                out = self.env.paste(path, body.get("text"))
            elif name == "envdrop":
                self.env.drop(path, str(body.get("name") or ""))
            else:
                self.env.keep(path, bool(body.get("on")))
        except runenv.EnvError as e:
            out["error"] = str(e)
        return {**out, "env": self.env.view(path)}


# ---------------------------------------------------------------------- self-check: python -m langgraph_swagger.runs
def _demo() -> None:
    t = lambda **k: {"types": ["builtins.X"], "bases": [], "message": "", "root_message": "", **k}  # noqa: E731
    table = [
        (t(bases=["ConnectError"], env=["BOOKING_API_URL"]), {"who": "Booking API"}, "connect", "Booking API에 연결하지 못했습니다"),
        (t(message="[Errno 8] nodename nor servname provided", bases=["ConnectError"]), {"who": "Booking API"}, "dns", "주소를 찾지 못했습니다"),
        (t(bases=["ReadTimeout"], timeout="timeout=10"), {"who": "Booking API"}, "timeout", "10초 안에 응답하지 않았습니다"),
        (t(status=401), {}, "auth", "키가 없거나 권한이 없습니다"), (t(status=403), {}, "auth", "403"),
        (t(status=404, message="The model x does not exist"), {"llm": True, "model": "x"}, "model", "모델 또는 배포 이름"),
        (t(status=404), {"who": "Booking API"}, "notfound", "404"), (t(status=429), {}, "rate", "호출 한도"),
        (t(status=503), {}, "http", "503"), (t(bases=["ValidationError"]), {"answer": {"content": "{}"}}, "schema", "스키마"),
        (t(bases=["ValidationError"]), {}, "value", "형식"), (t(types=["builtins.KeyError"], bases=["KeyError"], key="fare"), {}, "code", "KeyError: fare"),
        (t(bases=["GraphRecursionError"]), {}, "loop", "반복 한도"), (t(message="No checkpointer set"), {}, "checkpointer", "checkpointer"),
        (t(bases=["ModuleNotFoundError", "ImportError"], module="acme"), {"stage": "import"}, "import", "acme"),
        (t(message="Missing credentials. Set the OPENAI_API_KEY environment variable"), {"stage": "import"}, "env", "OPENAI_API_KEY"),
        (t(blocked=True, root_message="POST /x 를 보내지 않았습니다"), {}, "blocked", "취소한 호출"),
        (t(blocked=True, root_message="a:1 연결을 허용하지 않았습니다"), {}, "blocked", "허용하지 않은"),
    ]  # fmt: skip
    for facts, ctx, kind, words in table:
        got = explain(facts, ctx)
        assert got["kind"] == kind and words in got["title"], (kind, got)
    assert label_of(["BOOKING_API_URL"], "x") == "Booking API" and label_of([], "h:1") == "h:1" and label_of(["DATABASE_URL"], "") == "Database"
    assert empty("[]") and empty({"results": []}) and empty(None) and not empty("ok") and not empty({"results": [], "note": "x"})
    ep = {"file": "a.py", "function": "chat", "invokes_graph": True, "routes": ["POST /v1/{room}/chat"], "request": {
        "app": {"module": "a", "name": "app", "factory": False}, "form": None, "forwards": [], "model": {"name": "Q"},
        "auth": [{"name": "Authorization", "in": "header", "scheme": "bearer", "required": True}], "headers": [{"name": "X-Client", "required": None}],
        "values": [{"name": "message", "type": "str", "in": "body", "required": True, "state": []}, {"name": "chat_id", "type": "str", "in": "body", "required": True, "state": []},
                   {"name": "top_k", "type": "int", "in": "body", "required": False, "default": "5", "state": []}, {"name": "room", "type": "str", "in": "path", "required": True, "state": []}]}}  # fmt: skip
    e = entries({"entrypoints": [ep], "graphs": [], "meta": {}})[0]
    assert e["question"] == "message" and [f["default"] for f in e["fields"]] == [None, "test-1", 5, None], e
    got, hide = request_of(e, {"message": "hi", "chat_id": "c", "top_k": "7", "room": "a/b"}, [{"name": "Authorization", "value": "tok-123456"}, {"name": "X-Client", "env": "CLIENT"}])
    assert got["path"] == "/v1/a%2Fb/chat" and got["request"]["json"] == {"message": "hi", "chat_id": "c", "top_k": 7} and hide == ["tok-123456"], got
    assert got["request"]["headers"] == [{"name": "Authorization", "value": "tok-123456", "prefix": "Bearer "}, {"name": "X-Client", "env": "CLIENT", "prefix": ""}]
    for bad in ({"values": {"message": "x", "chat_id": "c", "room": "r", "top_k": "x"}, "headers": [{"name": "Authorization", "value": "t"}]},
                {"values": {"message": "x", "chat_id": "c", "room": "r"}, "headers": [{"name": "Authorization", "value": "a\r\nX: y"}]},
                {"values": {"message": "x", "chat_id": "c"}, "headers": [{"name": "Authorization", "value": "t"}]}):  # fmt: skip
        try:
            request_of(e, **bad)
            raise AssertionError(bad)
        except RunError:
            pass
    names = lambda *n: {"steps": [{"parent": None, "node": x} for x in n]}  # noqa: E731
    assert Run._loop(names("a", "b", "c", "b", "c", "b", "c")) == "b → c (3번)" and Run._loop(names("a", "b", "c")) is None
    print("ok")


if __name__ == "__main__":
    _demo()
