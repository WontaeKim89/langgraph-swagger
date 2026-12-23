# ruff: noqa: E501
"""One real run of the project's agent, in the project's own Python (started by ``runs.py``, never by a map build).

The app writes one JSON line with what to run, then answers; this process writes one JSON event per line.
Nothing in the project is changed: a recorder is attached with langchain-core's ``register_configure_hook`` and the
run goes through the project's real API (httpx ``ASGITransport``, with the app's lifespan) or straight into the graph.

Three things stop and ask before they happen (``Guard``):

* ``address``: a connection to an address this project has not been allowed to contact yet,
* ``write``: an HTTP request other than GET / HEAD / OPTIONS, *before* its first byte is sent. The request line is
  recognised where Python hands bytes to a socket or to TLS, so it does not depend on the client library. The
  library wrappers below only add the body to the question.
* ``unseen``: a way out that cannot be read that way (a child process, gRPC, HTTP/2 of an unknown client, pycurl
  and other native clients). The person is told that calls made there are not confirmed one by one.

Not covered, and the UI says so: writes that are not HTTP (databases, queues, mail, files) and native code this
list does not know. While a person is being asked the clock that timeouts use stands still.

Secrets (every value of a ``.env`` or typed on the run screen, values of secret-looking environment variables, typed
tokens and headers, passwords inside URLs) are masked here, before anything leaves this process: see ``add_value``.
"""

from __future__ import annotations

import ast
import asyncio
import base64
import contextlib
import contextvars
import dataclasses
import datetime as dt
import functools
import importlib
import inspect
import json
import linecache
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time
import traceback
import uuid
from typing import Any
from urllib.parse import parse_qsl, quote, quote_plus, unquote, urlsplit

from langgraph_swagger import importguard, redact

PID = os.getpid()
TEXT_MAX, VALUE_MAX, ITEMS_MAX = 20_000, 200_000, 200  # one string / one recorded value / one list
BODY_MAX = 4_000
CHECK_SECONDS = 3.0
PORTS = {"http": 80, "https": 443, "ws": 80, "wss": 443, "postgres": 5432, "postgresql": 5432, "mysql": 3306, "mariadb": 3306,
         "redis": 6379, "rediss": 6379, "mongodb": 27017, "amqp": 5672, "amqps": 5671, "kafka": 9092, "mssql": 1433, "oracle": 1521,
         "clickhouse": 8123, "bolt": 7687, "neo4j": 7687, "nats": 4222, "sqlserver": 1433}  # fmt: skip
TRACING_OFF = {"LANGFUSE_TRACING_ENABLED": "false", "LANGFUSE_ENABLED": "false", "LANGCHAIN_TRACING_V2": "false", "LANGCHAIN_TRACING": "false",
               "LANGSMITH_TRACING": "false", "LANGSMITH_TRACING_V2": "false", "OTEL_SDK_DISABLED": "true"}  # fmt: skip
TRACERS = {"langfuse", "langsmith", "opentelemetry", "openinference", "phoenix", "arize", "sentry_sdk", "ddtrace", "datadog",
           "logfire", "traceloop", "helicone", "opik", "mlflow", "wandb", "posthog", "azure.monitor", "applicationinsights", "honeycomb", "newrelic"}  # fmt: skip
LLM_SDK = {"openai", "anthropic", "google", "vertexai", "cohere", "mistralai", "groq", "ollama", "litellm", "together", "fireworks",
           "huggingface_hub", "botocore", "azure", "ibm_watsonx_ai", "voyageai", "zhipuai", "dashscope", "langchain_openai",
           "langchain_anthropic", "langchain_community", "langchain_huggingface", "langchain_ollama", "xai_sdk", "cerebras"}  # fmt: skip
INFERENCE = re.compile(
    r"/(chat/completions|completions|responses|embeddings|messages|messages/count_tokens|rerank|moderations|v\d/(chat|embed|rerank|generate)"
    r"|api/(chat|generate|embed|embeddings)|model/[^/]+/(converse|converse-stream|invoke|invoke-with-response-stream))$"
    r"|:(streamGenerateContent|generateContent|embedContent|batchEmbedContents|countTokens|predict|rawPredict|streamRawPredict)$"
)
READS = {"GET", "HEAD", "OPTIONS"}
SECRETY = re.compile(r"KEY|SECRET|PASSWORD|PASSWD|PWD|TOKEN|CONN(ECTION)?_?STR|CREDENTIAL|DSN|DATABASE_URL|PRIVATE", re.I)


# ---------------------------------------------------------------------- process tree (also used by runs.py)
def _pairs() -> list[tuple[int, int]]:
    """(pid, parent pid) of every process (POSIX)."""
    if os.path.isdir("/proc/self"):
        out = []
        for d in os.listdir("/proc"):
            if d.isdigit():
                with contextlib.suppress(OSError, ValueError, IndexError):
                    with open(f"/proc/{d}/stat", encoding="utf-8", errors="replace") as fh:
                        out.append((int(d), int(fh.read().rpartition(")")[2].split()[1])))
        return out
    r = subprocess.run(["ps", "-A", "-o", "pid=,ppid="], capture_output=True, text=True, timeout=5)
    return [(int(a), int(b)) for a, b in (ln.split() for ln in r.stdout.splitlines() if len(ln.split()) == 2)]


def kill_tree(pid: int) -> None:
    """End ``pid``, everything it started (also in another process group) and its group."""
    if os.name == "nt":  # the job object in main() takes whatever this misses when the runner is gone
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, timeout=10)
        return
    kids: dict[int, list[int]] = {}
    with contextlib.suppress(OSError, subprocess.SubprocessError, ValueError):
        for p, up in _pairs():
            kids.setdefault(up, []).append(p)
    todo, tree = [pid], []
    while todo:
        p = todo.pop()
        tree.append(p)
        todo += [k for k in kids.get(p, []) if k not in tree]
    # no SIGSTOP first: an app that ends halfway through this would leave a process that never runs again and never ends
    me = pid == os.getpid()
    for p in tree[1:] if me else tree:
        with contextlib.suppress(OSError):
            os.kill(p, signal.SIGKILL)
    if not me or os.getpgrp() == pid:  # started by the app: a group of its own
        with contextlib.suppress(OSError):
            os.killpg(pid, signal.SIGKILL)


def die() -> None:
    kill_tree(os.getpid())
    os._exit(0)


def _windows_job() -> None:
    """Put this process in a job that ends every child when its handle closes, that is, when this process is gone."""
    import ctypes
    from ctypes import wintypes as w

    class Limits(ctypes.Structure):  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
        _fields_ = [("a", ctypes.c_int64 * 2), ("flags", w.DWORD), ("b", ctypes.c_size_t * 2), ("c", w.DWORD), ("d", ctypes.c_size_t),
                    ("e", w.DWORD * 2), ("io", ctypes.c_uint64 * 6), ("f", ctypes.c_size_t * 4)]  # fmt: skip

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = w.HANDLE
    k.GetCurrentProcess.restype = w.HANDLE
    k.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
    k.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    job, lim = k.CreateJobObjectW(None, None), Limits()
    lim.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    k.SetInformationJobObject(job, 9, ctypes.byref(lim), ctypes.sizeof(lim))
    k.AssignProcessToJobObject(job, k.GetCurrentProcess())  # the handle is kept open on purpose


# ---------------------------------------------------------------------- secrets
SECRETS: list[str] = []  # masked wherever they appear, also inside a longer word
VALUES: list[str] = []  # the same for values whose name does not say "secret"; names the app itself needs are left alone
WORDS: set[str] = set()  # masked only as a whole word
NAMED: dict[str, set[str]] = {}  # VARIABLE -> values too common to look for alone: masked beside their own name only
_FIND: list[re.Pattern | None] = [None, None]  # WORDS and NAMED, compiled when they are first needed


class Shown(str):
    """A text the app cannot work without (a node's name, the address to approve, a code line's place): only what is
    certainly a secret is masked in it."""


# fixed words of the messages to the app, never a value
KEYS = frozenset("""ev t o id node kind type name metadata input output model parentObservationId startTime endTime level statusMessage trouble
    finish usageDetails http_status stage entry question keep values env key scheme rows reach ok ms why detail proxy asks at by code
    timeout types bases message root_message raw status url host fields msg llm_output module blocked max what attempt method lib body
    value langgraph_node langgraph_step langgraph_checkpoint_ns langgraph_triggers langgraph_path http.url http.method content role""".split())  # noqa: SIM905


def _forms(v: str) -> set[str]:
    """``v`` as it may be written elsewhere: in a URL, in JSON, as a Python repr, in base64 (also in the middle of one)."""
    raw = v.encode("utf-8", "surrogatepass")
    out = {v, quote(v, safe="", errors="replace"), quote(v, errors="replace"), quote_plus(v, errors="replace"), repr(v)[1:-1], json.dumps(v)[1:-1], json.dumps(v, ensure_ascii=False)[1:-1]}
    out |= {re.sub(r"%[0-9A-F]{2}", lambda m: m[0].lower(), x) for x in out if "%" in x}
    b64 = {base64.b64encode(raw).decode().rstrip("=")}
    for off in (0, 1, 2):  # "user:<v>" and the like: the part of the code that only depends on v
        whole = base64.b64encode(b"\0" * off + raw).decode().rstrip("=")
        b64.add(whole[(off * 8 + 5) // 6 : (off + len(raw)) * 8 // 6])
    return out | {y for x in b64 if len(x) >= 8 for y in (x, x.replace("+", "-").replace("/", "_"))}


def _add(to: list[str], found: set[str]) -> None:
    to[:] = sorted({*to, *found}, key=len, reverse=True)


def _common(v: str) -> bool:
    return len(v) < 4 or v.lower() in ("true", "false", "none", "null") or v.isdigit() and len(v) < 6


def add_secret(v: Any) -> None:
    v = str(v or "")
    if _common(v):
        return
    if os.path.isabs(v) and os.path.exists(v):  # the path of a key file, not the key
        return
    _add(SECRETS, _forms(v))


def add_value(name: str, v: str, depth: int = 0) -> None:
    """Register one value in use, whatever its name says.

    A secret-looking name: masked everywhere. Any other name: 16 characters or more, or 8 with a digit or a sign in
    them, everywhere; 4 or more as a whole word when it is no plain word, plain words from 8 letters. What is left (1,
    true, 30, info) would blank out ordinary text, so it is masked beside its own name only (``TIMEOUT=30``).

    An address is taken apart: server name and port stay readable, or nobody could approve them. Its user, password,
    path and query are values like any other."""
    v = v.strip()
    if not v:
        return
    _FIND[:] = [None, None]
    at = parse_address(v) if "://" in v else None
    plain_host = re.search(r"(HOST|SERVER|ADDR|ADDRESS|ENDPOINT)(NAME)?$", name, re.I) and re.fullmatch(r"[A-Za-z0-9]([\w\-]*\.)*[\w\-]+(:\d+)?", v)
    if plain_host and (":" in v or "." in v or v == "localhost"):
        return
    if at:
        with contextlib.suppress(ValueError):
            u = urlsplit(v)
            for x in {u.password, unquote(u.password or "")}:
                add_secret(x)
            if u.username:
                add_value("user", u.username, 1)
                pair = f"{unquote(u.username)}:{unquote(u.password or '')}"
                _add(SECRETS, {base64.b64encode(pair.encode()).decode().rstrip("=")})
            for k, x in parse_qsl(u.query):
                add_value(k, x, 1)
            if len(u.path) > 8 and re.search(r"\d", u.path):
                _add(VALUES, {u.path, quote(u.path, safe="")})
            for x in u.path.split("/"):
                if not re.fullmatch(r"v\d+\w{0,6}", x):  # /v1, /v1beta
                    add_value("path", x, 1)
            if u.username or u.password or u.query or u.fragment:
                add_value("fragment", u.fragment, 1)
                _add(SECRETS, _forms(v))
            return
    if depth < 3 and v[:1] in "{[":  # a key file pasted as JSON: its parts too
        with contextlib.suppress(ValueError, RecursionError):
            todo = [(name, json.loads(v))]
            while todo and len(todo) < 500:
                k, x = todo.pop()
                if isinstance(x, dict):
                    todo += x.items()
                elif isinstance(x, list):
                    todo += [(k, y) for y in x]
                elif isinstance(x, str):
                    add_value(str(k), x, depth + 1)
    if depth < 3 and "\n" in v:
        for x in v.splitlines():
            if len(x.strip()) >= 16:
                add_value(name, x, 3)
    if depth < 3 and (parts := re.findall(r"(?:^|;)\s*([\w ]+?)\s*=\s*([^;]+)", v)) and ";" in v:  # a connection string
        for k, x in parts:
            if redact._secret_key(k.replace(" ", "_")) or re.search(r"key|password|pwd|uid|user", k, re.I):
                add_secret(x)
    if _common(v):
        NAMED.setdefault(name.upper(), set()).add(v)
    elif SECRETY.search(name) or redact._secret_key(name.replace("-", "_")):
        _add(SECRETS, _forms(v))
    elif len(v) >= 16 or len(v) >= 8 and not v.isalpha():
        _add(VALUES, _forms(v))
    elif len(v) >= 8 or not v.isalpha():
        WORDS.add(v)
        _add(VALUES, _forms(v) - {x for x in _forms(v) if len(x) < 8 or x == v})
    else:
        NAMED.setdefault(name.upper(), set()).add(v)


def env_secrets() -> None:
    for k, v in os.environ.items():
        if SECRETY.search(k):
            add_secret(v)
        if "://" in v:
            with contextlib.suppress(ValueError):
                u = urlsplit(v)
                add_secret(u.password)
                for name, x in parse_qsl(u.query):
                    if redact._secret_key(name):
                        add_secret(x)


def _find() -> None:
    word = "|".join(re.escape(x) for x in sorted(WORDS, key=len, reverse=True))
    _FIND[0] = re.compile(rf"(?<![A-Za-z0-9_])(?:{word})(?![A-Za-z0-9_])" if word else r"(?!)")
    beside = "|".join(rf"{re.escape(k)}[\"']?\s{{0,3}}[=:]\s{{0,3}}[\"']?(?:{'|'.join(re.escape(x) for x in sorted(v, key=len, reverse=True))})(?![A-Za-z0-9_])" for k, v in NAMED.items())
    _FIND[1] = re.compile(rf"(?<![A-Za-z0-9])(?:{beside})" if beside else r"(?!)", re.I)


def mask(s: str) -> str:
    known = isinstance(s, Shown)
    for x in SECRETS if known else (*SECRETS, *VALUES):
        if x in s:
            s = s.replace(x, redact.MASK)
    if not known and (WORDS or NAMED):
        if not _FIND[0]:
            _find()
        s = _FIND[0].sub(redact.MASK, s)  # type: ignore[union-attr]
        s = _FIND[1].sub(lambda m: re.split(r"[=:]", m[0])[0] + "=" + redact.MASK, s)  # type: ignore[union-attr]
    # its regexes are slow on long runs of letters: skipped where no "key: value" or token can be
    return redact.text(s) if "=" in s or ":" in s or "BEGIN" in s else redact.TOKENS.sub(redact.MASK, s)


def cut(s: str, n: int) -> str:
    """The first ``n`` characters, masked first: no half of a secret is left at the end."""
    return mask(s[: n + 20_000])[:n]


def clean(v: Any) -> Any:
    """Every string masked, and the whole value under a secret-looking key or beside its variable's name."""
    if isinstance(v, str):
        return mask(v)
    if isinstance(v, dict):
        hide = lambda k, x: isinstance(x, (str, bytes)) and x and redact._secret_key(k) or NAMED and str(x) in NAMED.get(k.upper(), ())  # noqa: E731
        return {str(k) if k in KEYS else mask(str(k)): redact.MASK if not isinstance(x, Shown) and hide(str(k), x) else clean(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [clean(x) for x in v]
    return v


def clean_url(url: str) -> str:
    """No user, password or secret-looking query value."""
    try:
        u = urlsplit(url)
        q = "&".join(f"{k}={redact.MASK if redact._secret_key(k) else v}" for k, v in parse_qsl(u.query, keep_blank_values=True))
        host = (u.hostname or "") + (f":{u.port}" if u.port else "")
        return mask((f"{u.scheme}://{host}" if host else "") + u.path + (f"?{q}" if q else ""))
    except ValueError:
        return mask(url)


def body_text(b: Any) -> str | None:
    """A request body as the person sees it before it is sent."""
    if b is None or b in (b"", ""):
        return None
    if isinstance(b, (bytes, bytearray, memoryview)):
        try:
            b = bytes(b).decode()
        except UnicodeDecodeError:
            return f"(이진 데이터 {len(b):,} 바이트)"
    if isinstance(b, str):
        try:
            b = json.loads(b)
        except ValueError:
            if re.fullmatch(r"[^=&\s]+=[^&\n]*(&[^=&\s]+=[^&\n]*)*", b):
                b = dict(parse_qsl(b, keep_blank_values=True))
    if not isinstance(b, (str, dict, list, tuple, int, float)):
        return f"({type(b).__name__}: 보내기 전에 미리 볼 수 없는 본문)"
    out = clean(plain(b))
    out = out if isinstance(out, str) else json.dumps(out, ensure_ascii=False, indent=1)
    return out if len(out) <= BODY_MAX else out[:BODY_MAX] + f"\n… (전체 {len(out):,}자)"


# ---------------------------------------------------------------------- the line to the app
class Clock:
    """Monotonic time without the time spent waiting for a person. Event loops use it, so no timeout runs out meanwhile."""

    def __init__(self) -> None:
        self.lock, self.n, self.since, self.gone = threading.Lock(), 0, 0.0, 0.0

    def now(self) -> float:
        with self.lock:
            t = time.monotonic()
            return t - self.gone - (t - self.since if self.n else 0.0)

    @contextlib.contextmanager
    def hold(self) -> Any:
        with self.lock:
            self.n += 1
            if self.n == 1:
                self.since = time.monotonic()
        try:
            yield
        finally:
            with self.lock:
                self.n -= 1
                if not self.n:
                    self.gone += time.monotonic() - self.since


CLOCK = Clock()
STEPS = Clock()  # what a step's time is measured with: answering 확인 is not the node's time, an interrupt's wait is shown as one
BEGAN = time.time() - STEPS.now()
_OUT: Any = None
_LOCK = threading.RLock()
_WAIT: dict[str, tuple[threading.Event, list]] = {}


def _known(d: dict, *keys: str) -> dict:
    return {k: Shown(v) if isinstance(v, str) and (k in keys or k.startswith("langgraph_")) else v for k, v in d.items()}


def emit(ev: str, **data: Any) -> None:
    if _OUT is None or os.getpid() != PID:  # a forked child has no line to the app
        return
    data = _known(data, "id", "kind", "node", "stage", "entry", *(("key",) if data.get("kind") == "address" else ()))
    if isinstance(o := data.get("o"), dict):
        data["o"] = _known(o, "id", "parentObservationId", "type", "startTime", "endTime", "level")
        if isinstance(meta := o.get("metadata"), dict):
            data["o"]["metadata"] = _known(meta, "http.method")
    line = json.dumps(clean({"ev": Shown(ev), "t": time.time(), **data}), ensure_ascii=False, default=lambda v: f"<{type(v).__name__}>")
    with _LOCK:
        try:
            _OUT.write(line + "\n")
            _OUT.flush()
        except OSError:
            die()  # the app is gone


def ask(kind: str, **data: Any) -> Any:
    """Put a question to the person and wait. The app ends this process when the run is stopped meanwhile."""
    aid, ev, box = uuid.uuid4().hex[:8], threading.Event(), []
    _WAIT[aid] = (ev, box)
    with CLOCK.hold(), contextlib.nullcontext() if kind in ("interrupt", "breakpoint") else STEPS.hold():
        emit("ask", id=aid, kind=kind, **data)
        ev.wait()
    emit("asked", id=aid)
    return box[0]


def _listen(inp: Any) -> None:
    for line in inp:
        try:
            m = json.loads(line)
        except ValueError:
            continue
        got = _WAIT.pop(m.get("id") or "", None)
        if got:
            got[1].append(m.get("value"))
            got[0].set()
    die()  # the app closed the line: it quit, or was killed


# ---------------------------------------------------------------------- what may leave this process
class Blocked(Exception):
    """A call this run did not let out. Not an OSError: httpcore ignores those while sending and waits for an answer."""


class BlockedConnection(Blocked, ConnectionError):
    """A connection not let out: the project may treat it like any server it cannot reach."""


_OWN: list[str] = []
REQ: contextvars.ContextVar[dict | None] = contextvars.ContextVar("lgs_request", default=None)


def hostname(h: Any) -> str:
    h = (h.decode("ascii", "replace") if isinstance(h, bytes) else str(h)).strip("[]").rstrip(".").lower()
    return "localhost" if h in ("::1", "0.0.0.0", "::", "ip6-localhost") or h.startswith("127.") else h


def host_port(netloc: str, port: int) -> str:
    m = re.fullmatch(r"(\[[^\]]+\]|[^:]+)(?::(\d+))?", netloc.strip())
    return f"{hostname(m.group(1))}:{m.group(2) or port}" if m else netloc


class Guard:
    def __init__(self, spec: dict) -> None:
        self.allow, self.real, self.unseen_ok = set(spec.get("allow") or []), set(spec.get("real") or []), set(spec.get("unseen") or [])
        self.llm = set(spec.get("llm") or [])
        self.tracing = bool(spec.get("tracing"))
        self.no: set[tuple] = set()  # refused in this run: not asked again
        self.names: dict[tuple, set[str]] = {}  # (ip, port) -> the names it was looked up by
        self.passed: list[bytes] = []  # let through by asyncio's transport, about to reach its socket
        self.lock = threading.Lock()  # one question per thing, however many threads want it
        self.on = False

    def _settle(self, key: tuple, known: set, item: str, why: str, **data: Any) -> None:
        if item in known:
            return
        with self.lock:
            if item in known:
                return
            if os.getpid() == PID and key not in self.no and ask(key[0], key=item, node=RECORDER and RECORDER.where(), **data):
                known.add(item)
                return
            self.no.add(key)
        raise (BlockedConnection if key[0] == "address" else Blocked)(f"LangGraph Swagger: {why}")

    def address(self, host: Any, port: Any) -> None:
        h = hostname(host)
        key = f"{h}:{port}"
        self._settle(("address", key), self.allow, key, f"{key} 연결을 허용하지 않았습니다", at=project_line())

    def unseen(self, what: str, detail: str = "") -> None:
        self._settle(("unseen", what), self.unseen_ok, what, f"{what} 사용을 허용하지 않았습니다", detail=detail, at=project_line())

    # ---- called for every connection
    def connect(self, address: Any) -> None:
        if not self.on or not isinstance(address, tuple) or len(address) < 2:
            return  # a unix socket
        ip, port = str(address[0]), address[1]
        if any(f.f_code.co_name in ("socketpair", "_fallback_socketpair") for f in frames(6)):
            return  # Windows makes its socket pairs over loopback
        if not self.tracing and not reading() and tracer():
            raise BlockedConnection("LangGraph Swagger: 추적 전송은 꺼져 있습니다")
        names = self.names.get((ip, port)) or self.names.get((ip, 0)) or {ip}
        for n in sorted({hostname(x) for x in names}):
            self.address(n, port)

    # ---- called with the first bytes of anything written to a socket or to TLS
    def bytes_out(self, data: Any, tls: bool, sock: Any = None, again: bool = False) -> None:
        if not self.on:
            return
        with contextlib.suppress(TypeError):
            head = bytes(memoryview(data)[:16384])
            m = re.match(rb"([A-Za-z]{3,12}) (\S+)", head)
            if m and head[:512] in self.passed and not again:
                self.passed.remove(head[:512])
            elif m:
                self._request(m.group(1).decode().upper(), m.group(2).decode("latin-1"), head, tls, sock)
                if again:
                    self.passed.append(head[:512])

    def _request(self, method: str, target: str, head: bytes, tls: bool, sock: Any) -> None:
        if method == "PRI" and head.startswith(b"PRI * HTTP/2"):
            if not any(f.f_globals.get("__name__", "").startswith(("httpcore", "httpcore2")) for f in frames()):
                self.unseen("HTTP/2", "알 수 없는 라이브러리의 HTTP/2 연결")
            return  # httpcore's requests are asked for one by one in _http2
        if method == "CONNECT":  # through a proxy: the address behind it counts too
            h, _, p = target.rpartition(":")
            self.address(h, int(p) if p.isdigit() else 443)
            return
        if not target.startswith(("/", "http://", "https://", "*")):
            return
        m = re.search(rb"\r\nhost:[ \t]*([^\r\n]+)", head, re.I)
        host = m.group(1).decode("latin-1") if m else ""
        if not host and sock is not None:
            with contextlib.suppress(OSError):
                host = "{}:{}".format(*sock.getpeername()[:2])
        url = target if "://" in target else f"{'https' if tls else 'http'}://{host}{target}"
        if "://" in target:  # a plain-HTTP proxy request
            u = urlsplit(target)
            self.address(u.hostname, u.port or 80)
        self.write(method, url)

    @staticmethod
    def _refused(req: dict | None, why: str) -> Blocked:
        e = Blocked(f"LangGraph Swagger: {why}")
        if req:  # TLS under asyncio turns it into a lost connection: noted() raises this one instead
            req["refused"] = e
        return e

    def write(self, method: str, url: str) -> None:
        u = urlsplit(url)
        req = REQ.get()
        if req and not (req["method"] == method and urlsplit(req["url"]).path.rstrip("/") == u.path.rstrip("/")):
            req = None  # a redirect, or a call made inside another one
        if method in READS:
            return
        who = req["who"] if req else caller_kind(u.path)
        key = host_port(u.netloc.rpartition("@")[2], 443 if u.scheme == "https" else 80)
        if who == "trace":
            if self.tracing:
                return
            raise self._refused(req, "추적 전송은 꺼져 있습니다")
        if who == "llm" or key in self.llm and INFERENCE.search(u.path) or key in self.real:
            return
        shown = clean_url(url)
        body = req["body"] if req else None
        with self.lock:
            if os.getpid() != PID or ("write", method, url, body) in self.no:
                raise self._refused(req, f"{method} {shown} 를 보내지 않았습니다")
            data = {"method": method, "url": shown, "key": key, "body": body, "lib": req and req["lib"], "node": RECORDER and RECORDER.where(), "at": project_line()}
            got = ask("write", **data)
            if got == "always":
                self.real.add(key)
            elif not got:
                self.no.add(("write", method, url, body))
                raise self._refused(req, f"{method} {shown} 를 보내지 않았습니다")

    # ---- child processes: a process this one starts is outside every check above
    def child(self, command: Any) -> None:
        if not self.on or os.getpid() != PID:
            return
        for f in frames():
            mod = f.f_globals.get("__name__", "")
            if f.f_code is _pairs.__code__ or f.f_code is kill_tree.__code__:
                return  # this process ending itself
            if mod == __name__ or mod.startswith(("subprocess", "asyncio", "multiprocessing.util", "multiprocessing.popen", "multiprocessing.context", "multiprocessing.process")):  # fmt: skip
                continue
            if mod in ("platform", "ctypes.util", "uuid", "sysconfig", "_osx_support", "multiprocessing.resource_tracker"):
                return  # the standard library asking the OS about itself
            break
        first = command if isinstance(command, (str, bytes)) else command[0] if command else ""
        first = os.fsdecode(first)
        name = os.path.basename(first.split()[0].strip("\"'")) if first.split() else "?"
        line = first if isinstance(command, (str, bytes)) else " ".join(os.fsdecode(x) for x in command)
        self.unseen(name, line[:300])


GUARD: Guard | None = None


def frames(limit: int = 400) -> Any:
    f, n = sys._getframe(1), 0
    while f is not None and n < limit:
        yield f
        f, n = f.f_back, n + 1


def tracer() -> bool:
    for f in frames():
        mod = f.f_globals.get("__name__", "")
        if mod.split(".")[0] in TRACERS or ".".join(mod.split(".")[:2]) in TRACERS:
            return True
    return False


def reading() -> bool:
    """A tracing client may still fetch (prompts kept in Langfuse): only what it sends is off."""
    r = REQ.get()
    return bool(r and r["method"] in READS)


def caller_kind(path: str) -> str:
    """"llm" for a model or embedding call, "trace" for a tracing export, by who is calling."""
    models = tuple(c for m, n in (("langchain_core.language_models.base", "BaseLanguageModel"), ("langchain_core.embeddings", "Embeddings"))
                   if (c := getattr(sys.modules.get(m), n, None)))  # fmt: skip
    for f in frames():
        mod = f.f_globals.get("__name__", "")
        top = mod.split(".")[0]
        if top in TRACERS or ".".join(mod.split(".")[:2]) in TRACERS:
            return "trace"
        if mod.startswith("langchain_core.tools"):
            return ""  # a tool: what it sends is the agent acting
        if mod.startswith("langchain_core.language_models") or models and isinstance(f.f_locals.get("self"), models):
            return "llm"  # also when the model's method runs alone in a worker thread
        if top in LLM_SDK and INFERENCE.search(path):
            return "llm"
    return ""


def install(guard: Guard) -> None:
    """Hook the ways out. Before the project is imported, and only in this process."""

    def swap(holder: Any, name: str, make: Any) -> None:
        real = getattr(holder, name, None)
        if real is not None:
            with contextlib.suppress(TypeError, AttributeError):  # a native class that cannot be changed
                setattr(holder, name, functools.wraps(real)(make(real)))

    def audit(event: str, args: tuple) -> None:
        if not guard.on:
            return
        if event == "socket.connect" or event in ("socket.sendto", "socket.sendmsg") and args[1] is not None:
            guard.connect(args[1])
        elif event == "subprocess.Popen":
            guard.child(args[1] or args[0])
        elif event == "os.system":
            guard.child(args[0])
        elif event in ("os.exec", "os.posix_spawn", "os.spawn"):
            guard.child(args[1] if event != "os.spawn" else args[2])
        elif event in ("os.startfile", "os.startfile/2"):
            guard.child(args[0])
        elif event == "_winapi.CreateProcess" and not any(f.f_globals.get("__name__") == "subprocess" for f in frames(12)):
            guard.child(args[1] or args[0])

    sys.addaudithook(audit)

    def lookup(real: Any) -> Any:
        def getaddrinfo(host: Any, port: Any, *a: Any, **k: Any) -> Any:
            out = real(host, port, *a, **k)
            if host:
                for x in out:
                    ip, p = x[4][0], x[4][1]
                    guard.names.setdefault((ip, p if port else 0), set()).add(hostname(host))
            return out

        return getaddrinfo

    swap(socket, "getaddrinfo", lookup)

    def by_name(real: Any) -> Any:
        def gethostbyname(host: Any) -> Any:
            ip = real(host)
            guard.names.setdefault((ip, 0), set()).add(hostname(host))
            return ip

        return gethostbyname

    swap(socket, "gethostbyname", by_name)

    # the bytes: plain sockets, TLS sockets, TLS over memory (asyncio, anyio), asyncio transports
    def out(tls: bool, at: int = 0, many: bool = False) -> Any:
        def make(real: Any) -> Any:
            def send(self: Any, *a: Any, **k: Any) -> Any:
                if guard.on and len(a) > at:
                    data = a[at]
                    if many:
                        data = b"".join(bytes(x) for x in list(a[at])[:8])
                        a = (*a[:at], list(a[at]), *a[at + 1 :]) if not isinstance(a[at], (list, tuple)) else a
                    get = getattr(self, "get_extra_info", None)
                    guard.bytes_out(data, tls, get("socket") if get else self, bool(get) and os.name != "nt")
                return real(self, *a, **k)

            return send

        return make

    import ssl
    from asyncio import selector_events

    for name in ("send", "sendall", "sendto"):
        swap(socket.socket, name, out(False))
    if hasattr(socket.socket, "sendmsg"):
        swap(socket.socket, "sendmsg", out(False, many=True))
    for name in ("send", "sendall", "write"):
        swap(ssl.SSLSocket, name, out(True))
    swap(ssl.SSLObject, "write", out(True))
    swap(selector_events._SelectorSocketTransport, "write", out(False))
    swap(selector_events._SelectorSocketTransport, "writelines", out(False, many=True))
    if os.name == "nt":  # overlapped I/O: neither the socket's methods nor the audit event see it
        from asyncio import proactor_events, windows_events

        swap(proactor_events._ProactorBaseWritePipeTransport, "write", out(False))

        def connect(real: Any) -> Any:
            def go(self: Any, conn: Any, address: Any) -> Any:
                guard.connect(address)
                return real(self, conn, address)

            return go

        swap(windows_events.IocpProactor, "connect", connect)
    import multiprocessing.util

    if hasattr(multiprocessing.util, "spawnv_passfds"):

        def spawn(real: Any) -> Any:
            def go(path: Any, args: Any, fds: Any) -> Any:
                guard.child(args)
                return real(path, args, fds)

            return go

        swap(multiprocessing.util, "spawnv_passfds", spawn)

    # timeouts stand still while a person is asked
    asyncio.BaseEventLoop.time = lambda self: CLOCK.now()  # type: ignore[method-assign]
    _libraries(guard, swap)


def _libraries(guard: Guard, swap: Any) -> None:
    """Client libraries, when the project has them: the body for the question, status and time for the record."""

    def module(name: str) -> Any:
        try:
            return importlib.import_module(name)
        except Exception:
            return None

    for name in ("httpx", "httpx2"):
        m = module(name)

        def sync(real: Any, lib: str = name) -> Any:
            def send(self: Any, request: Any, *a: Any, **k: Any) -> Any:
                with noted(lib, request.method, str(request.url), getattr(request, "_content", None)) as rec:
                    r = real(self, request, *a, **k)
                    done(rec, r.status_code, None if k.get("stream") else _text(r))
                    return r

            return send

        def anon(real: Any, lib: str = name) -> Any:
            async def send(self: Any, request: Any, *a: Any, **k: Any) -> Any:
                with noted(lib, request.method, str(request.url), getattr(request, "_content", None)) as rec:
                    r = await real(self, request, *a, **k)
                    done(rec, r.status_code, None if k.get("stream") else _text(r))
                    return r

            return send

        if m:
            swap(m.Client, "send", sync)
            swap(m.AsyncClient, "send", anon)
    for core in ("httpcore", "httpcore2"):  # HTTP/2 frames are not readable as text: ask per request here
        for kind, cls in (("_sync", "HTTP2Connection"), ("_async", "AsyncHTTP2Connection")):
            m = module(f"{core}.{kind}.http2") if module(core) else None
            if not m or not hasattr(m, cls):
                continue

            def h2(real: Any, plain_fn: bool = kind == "_sync") -> Any:
                def gate(request: Any) -> None:
                    u = request.url
                    port = f":{u.port}" if u.port else ""
                    guard.write(request.method.decode(), f"{u.scheme.decode()}://{u.host.decode()}{port}{u.target.decode()}")

                def go(self: Any, request: Any, *a: Any, **k: Any) -> Any:
                    gate(request)
                    return real(self, request, *a, **k)

                async def ago(self: Any, request: Any, *a: Any, **k: Any) -> Any:
                    gate(request)
                    return await real(self, request, *a, **k)

                return go if plain_fn else ago

            swap(getattr(m, cls), "handle_request" if kind == "_sync" else "handle_async_request", h2)
    m = module("urllib3.connectionpool")
    if m:  # requests, botocore and most others: a retry comes through here again

        def urlopen(real: Any) -> Any:
            def go(self: Any, method: str, url: str, body: Any = None, *a: Any, **k: Any) -> Any:
                full = url if "://" in url else f"{self.scheme}://{self.host}{f':{self.port}' if self.port else ''}{url}"
                with noted("requests" if module_on_stack("requests") else "urllib3", method.upper(), full, body) as rec:
                    r = real(self, method, url, body, *a, **k)
                    done(rec, r.status, None)
                    return r

            return go

        swap(m.HTTPConnectionPool, "urlopen", urlopen)
    import http.client

    def request(real: Any) -> Any:  # urllib and http.client itself
        def go(self: Any, method: str, url: str, body: Any = None, *a: Any, **k: Any) -> Any:
            tls = isinstance(self, http.client.HTTPSConnection)
            full = url if "://" in url else f"http{'s' if tls else ''}://{self.host}{f':{self.port}' if self.port else ''}{url}"
            with noted("urllib", method.upper(), full, body) as rec:
                self._lgs = rec
                rec["open"] = True
                return real(self, method, url, body, *a, **k)

        return go

    def response(real: Any) -> Any:
        def go(self: Any, *a: Any, **k: Any) -> Any:
            rec, self._lgs = getattr(self, "_lgs", None), None
            try:
                r = real(self, *a, **k)
            except BaseException as e:
                if rec:
                    done(rec, None, None, e)
                raise
            if rec:
                done(rec, r.status, None)
            return r

        return go

    swap(http.client.HTTPConnection, "request", request)
    swap(http.client.HTTPConnection, "getresponse", response)
    m = module("aiohttp")
    if m:

        def session(real: Any) -> Any:
            async def go(self: Any, method: str, url: Any, **k: Any) -> Any:
                base = getattr(self, "_base_url", None)
                body = k.get("json") if k.get("json") is not None else k.get("data")
                with noted("aiohttp", method.upper(), str(base.join(type(base)(url)) if base else url), body) as rec:
                    r = await real(self, method, url, **k)
                    done(rec, r.status, None)
                    return r

            return go

        swap(m.ClientSession, "_request", session)

    # connections made by native code: the address, or at least that it cannot be seen
    def dsn(real: Any) -> Any:
        def go(*a: Any, **k: Any) -> Any:
            text = next((str(x) for x in a if isinstance(x, str)), "") or str(k.get("dsn") or k.get("conninfo") or "")
            if guard.on:
                found = parse_address(text, "postgres")
                h = k.get("host") or (found and found[0]) or os.environ.get("PGHOST")
                if h and not str(h).startswith("/"):
                    guard.address(h, k.get("port") or (found and found[1]) or os.environ.get("PGPORT") or 5432)
            return real(*a, **k)

        return go

    for name, holders in (("psycopg2", ("",)), ("psycopg", ("", "Connection", "AsyncConnection"))):
        m = module(name)
        for h in holders if m else ():
            swap(getattr(m, h) if h else m, "connect", dsn)

    def dark(what: str, detail: str) -> Any:
        def make(real: Any) -> Any:
            def go(*a: Any, **k: Any) -> Any:
                if guard.on:
                    guard.unseen(what, detail)
                return real(*a, **k)

            return go

        return make

    native = "이 라이브러리는 파이썬 밖에서 직접 통신합니다"
    for name, attrs in (("pycurl", ("Curl", "CurlMulti")), ("curl_cffi", ("Curl", "AsyncCurl")), ("curl_cffi.requests", ("Session", "AsyncSession", "request", "get", "post")),
                        ("primp", ("Client", "AsyncClient", "get", "post", "request")), ("rnet", ("Client", "BlockingClient")), ("tls_client", ("Session",)),
                        ("MySQLdb", ("connect",)), ("pyodbc", ("connect",)), ("uvloop", ("new_event_loop", "Loop"))):  # fmt: skip
        m = module(name)
        for x in attrs if m else ():
            swap(m, x, dark(name.split(".")[0], native))
    grpc = module("grpc")

    def channel(real: Any) -> Any:
        def go(target: Any, *a: Any, **k: Any) -> Any:
            if guard.on:
                if not guard.tracing and tracer():
                    return real("127.0.0.1:9", *a, **k)  # exports go nowhere, and nothing in the project fails
                guard.unseen(f"gRPC {hostname(str(target).rpartition('/')[2])}", "gRPC 호출은 하나씩 멈춰 확인할 수 없습니다")
            return real(target, *a, **k)

        return go

    for m in (grpc, module("grpc.aio") if grpc else None):
        for x in ("insecure_channel", "secure_channel") if m else ():
            swap(m, x, channel)


def module_on_stack(name: str) -> bool:
    return any(f.f_globals.get("__name__", "").split(".")[0] == name for f in frames(40))


def _text(r: Any) -> str | None:
    try:
        return r.text[:TEXT_MAX] if len(r.content) <= VALUE_MAX else f"(본문 {len(r.content):,} 바이트)"
    except Exception:  # still streaming
        return None


@contextlib.contextmanager
def noted(lib: str, method: str, url: str, body: Any) -> Any:
    """One request of a known library, from its first try to its answer."""
    if GUARD is None or not GUARD.on or _OWN and url == _OWN[0]:
        _OWN.clear()  # the run's own request to the project's API is not a call of the agent
        yield {}
        return
    path = urlsplit(url).path
    rec = {"id": uuid.uuid4().hex, "lib": lib, "method": method, "url": url, "body": body_text(body) if method not in READS else None,
           "who": caller_kind(path), "t0": time.time()}  # fmt: skip
    if not rec["who"] and host_port(urlsplit(url).netloc.rpartition("@")[2], 443 if url.startswith("https") else 80) in GUARD.llm and INFERENCE.search(path):
        rec["who"] = "llm"
    held = CLOCK.now()
    if RECORDER:
        RECORDER.http_start(rec)
    tok = REQ.set(rec)
    try:
        yield rec
    except BaseException as e:
        rec["took"] = CLOCK.now() - held
        done(rec, None, None, e)
        if "refused" in rec and rec["refused"] not in chain(e):
            raise rec["refused"] from None
        raise
    finally:
        with contextlib.suppress(ValueError):  # closed in another context
            REQ.reset(tok)


def done(rec: dict, status: int | None, text: str | None, err: BaseException | None = None) -> None:
    if RECORDER and rec and "end" not in rec:
        rec["end"] = True
        RECORDER.http_end(rec, status, text, err)


# ---------------------------------------------------------------------- values
def plain(v: Any, depth: int = 0, left: list[int] | None = None) -> Any:
    """A recorded value: JSON types only, bounded, secrets masked before anything is cut."""
    left = left if left is not None else [VALUE_MAX]
    if v is None or isinstance(v, (bool, int)):
        return v
    if isinstance(v, float):
        return v if v == v and abs(v) != float("inf") else str(v)
    if isinstance(v, str):
        n = min(TEXT_MAX, max(0, left[0]))
        out = mask(v[: n + max([4096, *(len(x[0]) for x in (SECRETS, VALUES) if x)])])
        if len(v) > n:
            out = f"{out[:n]}... [truncated {max(1, len(v) // 1024)}KB]"
        left[0] -= len(out)
        return out
    if isinstance(v, (bytes, bytearray, memoryview)):
        return f"<bytes {len(v)}>"
    if depth > 8 or left[0] <= 0:
        return "... [truncated]"
    go = lambda x: plain(x, depth + 1, left)  # noqa: E731
    name = type(v).__name__
    if hasattr(v, "content") and isinstance(getattr(v, "type", None), str):  # a LangChain message
        out = {"type": v.type, "content": go(v.content)}
        for k in ("id", "name", "tool_call_id", "tool_calls"):
            if getattr(v, k, None):
                out[k] = go(getattr(v, k))
        return out
    if name == "Command":
        goto = v.goto if isinstance(v.goto, str) else [x if isinstance(x, str) else getattr(x, "node", str(x)) for x in v.goto] if isinstance(v.goto, (list, tuple)) else getattr(v.goto, "node", None)
        return {"update": go(v.update), "goto": Shown(goto) if isinstance(goto, str) else [Shown(x) for x in goto] if goto else goto, "resume": go(v.resume), "graph": v.graph if isinstance(v.graph, str) else None}
    if name == "Send":
        return {"node": Shown(v.node), "arg": go(v.arg)}
    if name == "Interrupt":
        return {"value": go(v.value), "id": getattr(v, "id", None)}
    fields = getattr(type(v), "model_fields", None)
    if isinstance(fields, dict):
        v = {k: getattr(v, k, None) for k in fields}
    elif dataclasses.is_dataclass(v) and not isinstance(v, type):
        v = {f.name: getattr(v, f.name, None) for f in dataclasses.fields(v)}
    if isinstance(v, dict):
        rows = list(v.items())[:ITEMS_MAX]
        # at the top every field has its own share, so one large field does not hide the others
        own = lambda x: plain(x, 1, [max(TEXT_MAX, VALUE_MAX // max(1, len(rows)))]) if not depth else go(x)  # noqa: E731
        out = {str(k): redact.MASK if isinstance(x, str) and x and redact._secret_key(str(k)) else own(x) for k, x in rows}
        if len(v) > ITEMS_MAX:
            out["…"] = f"... [truncated {len(v) - ITEMS_MAX} keys]"
        return out
    if isinstance(v, (list, tuple, set, frozenset)):
        xs = list(v)
        return [go(x) for x in xs[:ITEMS_MAX]] + ([f"... [truncated {len(xs) - ITEMS_MAX} items]"] if len(xs) > ITEMS_MAX else [])
    if hasattr(v, "value") and type(v).__mro__[1:2] and "Enum" in [c.__name__ for c in type(v).__mro__]:
        return go(v.value)
    if isinstance(v, (dt.date, dt.time, uuid.UUID)):
        return str(v)
    return f"<{name}>"  # not its repr: that can be large, or run a query


# ---------------------------------------------------------------------- an exception as facts
ROOT = ""


def in_project(file: str) -> bool:
    f = os.path.realpath(file)
    return not file.startswith("<") and f.startswith(ROOT + os.sep) and not re.search(r"[\\/](site-packages|dist-packages|\.venv|venv|node_modules)[\\/]", f[len(ROOT) :])


def rel(file: str) -> str:
    return os.path.relpath(os.path.realpath(file), ROOT).replace(os.sep, "/")


def project_line() -> list | None:
    for f in frames():
        if in_project(f.f_code.co_filename):
            return [rel(f.f_code.co_filename), f.f_lineno, f.f_code.co_name]
    return None


def chain(e: BaseException | None) -> list[BaseException]:
    """The exception and what caused it, outermost first."""
    out: list[BaseException] = []
    while e is not None and e not in out and len(out) < 20:
        out.append(e)
        inner = getattr(e, "exceptions", None)
        e = inner[0] if isinstance(inner, (list, tuple)) and inner else e.__cause__ or (None if e.__suppress_context__ else e.__context__)
    return out


def written_timeout(file: str, line: int) -> str | None:
    """``timeout=…`` of the call on this line, as the code has it."""
    try:
        calls = [n for n in ast.walk(ast.parse("".join(linecache.getlines(file)))) if isinstance(n, ast.Call) and n.lineno <= line <= (n.end_lineno or n.lineno)]
    except (SyntaxError, ValueError):
        return None
    return next((f"timeout={ast.unparse(k.value)}" for c in calls for k in c.keywords if k.arg and "timeout" in k.arg.lower()), None)


def trouble(e: BaseException) -> dict:
    """What happened, for runs.explain(): types, status, address, project lines. No text is written here."""
    links = chain(e)
    out: dict = {"types": [Shown(f"{type(x).__module__}.{type(x).__qualname__}") for x in links],
                 "bases": [Shown(c.__name__) for x in links for c in type(x).__mro__ if c not in (object, BaseException, Exception)],
                 "message": cut(str(e), 2000), "root_message": cut(str(links[-1]), 2000),
                 "raw": cut("".join(traceback.format_exception_only(type(e), e)), 4000)}  # fmt: skip
    for x in reversed(links):  # the project line closest to the cause
        lines = [(f, n) for f, n in traceback.walk_tb(x.__traceback__) if in_project(f.f_code.co_filename)]
        if lines and "at" not in out:
            f, n = lines[-1]
            out["at"] = [Shown(rel(f.f_code.co_filename)), n, Shown(f.f_code.co_name)]
            out["code"] = cut(linecache.getline(f.f_code.co_filename, n).strip(), 300)
            out["timeout"] = written_timeout(f.f_code.co_filename, n)
            up = next(((g, m) for g, m in reversed(lines) if g.f_code is not f.f_code), None)
            if up:
                out["by"] = [Shown(rel(up[0].f_code.co_filename)), up[1], Shown(up[0].f_code.co_name)]
        if isinstance(x, SyntaxError) and x.filename and in_project(x.filename):  # the broken line, not the import of it
            out["at"], out["by"] = [Shown(rel(x.filename)), x.lineno or 1, ""], out.get("at")
        resp = getattr(x, "response", None)
        for v in (getattr(x, "status_code", None), getattr(resp, "status_code", None), getattr(x, "status", None), getattr(x, "code", None)):
            if isinstance(v, int) and 100 <= v < 600 and "status" not in out:
                out["status"] = v
        with contextlib.suppress(Exception):
            url = getattr(getattr(x, "request", None), "url", None) or getattr(x, "url", None)
            if url and "url" not in out:
                out["url"] = clean_url(str(url))
                out["host"] = host_port(urlsplit(str(url)).netloc.rpartition("@")[2], 443 if str(url).startswith("https") else 80)
        errs = getattr(x, "errors", None)
        if callable(errs) and "ValidationError" in type(x).__name__:
            with contextlib.suppress(Exception):
                out["fields"] = [{"name": ".".join(map(str, d.get("loc") or [])), "msg": cut(str(d.get("msg")), 200), "type": Shown(d.get("type"))} for d in errs()[:12]]
        if getattr(x, "llm_output", None):
            out["llm_output"] = cut(str(x.llm_output), 4000)
        if isinstance(x, KeyError) and x.args:
            out["key"] = cut(str(x.args[0]), 120)
        if isinstance(x, ImportError) and getattr(x, "name", None):
            out["module"] = Shown(x.name)
    # by its words: libraries raise their own error with the text of the one they caught (httpcore keeps no cause)
    said = next((m.group(1) for x in reversed(links) if (m := re.search(r"LangGraph Swagger: ([^\n]+)", str(x)))), None)
    out["blocked"] = bool(said)
    if said:
        out["root_message"] = cut(said, 2000)
    if "host" not in out and RECORDER:
        rec = RECORDER.last.get(RECORDER.ns_now())
        if rec and rec.get("failed"):
            out["url"], out["host"] = clean_url(rec["url"]), host_port(urlsplit(rec["url"]).netloc.rpartition("@")[2], 443 if rec["url"].startswith("https") else 80)
    if out.get("host"):
        out["host"] = Shown(out["host"])
    out["env"] = env_of(out.get("host"))
    return out


ENV_AT: dict[str, list[str]] = {}  # "host:port" -> names of the environment variables that hold it


def env_of(host: str | None) -> list[str]:
    return [Shown(n) for n in sorted(ENV_AT.get(host or "", []))]


# ---------------------------------------------------------------------- the recorder
RECORDER: Any = None


def _iso(t: float | None = None) -> str:
    return dt.datetime.fromtimestamp(t or BEGAN + STEPS.now(), dt.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def make_recorder(spec: dict) -> Any:
    """A LangChain callback handler that writes the observations trace.py reads (Langfuse's shape)."""
    from langchain_core.callbacks import BaseCallbackHandler
    from langchain_core.runnables import config as lc_config

    limits = spec.get("limits") or {}
    max_steps, max_llm = int(limits.get("steps") or 25), int(limits.get("llm") or 20)

    class Recorder(BaseCallbackHandler):
        run_inline = True  # in order, in the caller's thread, also under async

        def __init__(self) -> None:
            self.ns: dict[str, str] = {}  # run id -> its checkpoint namespace
            self.meta: dict[str, dict] = {}
            self.open: dict[str, str] = {}  # node run id -> node
            self.steps: dict[str, set] = {}
            self.llms = 0
            self.gen: dict[str, dict] = {}  # ns -> the LLM call in progress, to see it sent again
            self.last: dict[str, dict] = {}  # ns -> the last HTTP request
            self.seen: set[int] = set()

        # ---- where the code that is running now belongs
        def here(self) -> tuple[str | None, dict]:
            cfg = lc_config.var_child_runnable_config.get() or {}
            meta = {k: v for k, v in (cfg.get("metadata") or {}).items() if k.startswith("langgraph_") or k == "checkpoint_ns"}
            parent = getattr(cfg.get("callbacks"), "parent_run_id", None)
            if parent is None and self.open:  # Python 3.10, or a thread without the context
                rid = list(self.open)[-1]
                return rid, self.meta.get(rid, {})
            return (str(parent) if parent else None), meta

        def where(self) -> str | None:
            return self.here()[1].get("langgraph_node")

        def ns_now(self) -> str:
            return str(self.here()[1].get("langgraph_checkpoint_ns") or "")

        def _start(self, kind: str, name: str, run_id: Any, parent: Any, meta: dict | None, inp: Any, **more: Any) -> None:
            meta = {k: v for k, v in (meta or {}).items() if k.startswith("langgraph_")}
            if parent is None and not meta.get("langgraph_node") and self.open:
                parent, meta = self.here()
            rid, ns = str(run_id), str(meta.get("langgraph_checkpoint_ns") or "")
            node, last = meta.get("langgraph_node"), ns.split("|")[-1]
            is_node = bool(kind == "SPAN" and node and last.startswith(f"{node}:") and self.ns.get(str(parent)) != ns)
            self.ns[rid], self.meta[rid] = ns, meta
            if is_node:
                up = ns.rpartition("|")[0]
                seen = self.steps.setdefault(up, set())
                seen.add(meta.get("langgraph_step"))
                if len(seen) > max_steps:
                    limit("steps", max_steps, node=node)
                self.open[rid] = str(node)
            keep = is_node or kind != "SPAN" or parent is None or isinstance(inp, dict) and self.ns.get(str(parent)) != ns
            o = {"id": rid, "parentObservationId": str(parent) if parent else None, "type": kind, "name": name, "startTime": _iso(),
                 "metadata": {**meta, **more.pop("metadata", {})}, "input": plain(inp) if keep else None, **more}  # fmt: skip
            emit("start", o=o, node=is_node)

        def _end(self, run_id: Any, output: Any = None, err: BaseException | None = None, **more: Any) -> None:
            rid = str(run_id)
            self.open.pop(rid, None)
            data: dict = {"id": rid, "endTime": _iso(), **more}
            if err is None:
                data["output"] = plain(output)
            else:
                names = [c.__name__ for c in type(err).__mro__]
                data["statusMessage"] = cut(f"{type(err).__name__}: {err}", 2000) if "GraphInterrupt" not in names else "GraphInterrupt()"
                if "GraphBubbleUp" in names:  # an interrupt, or a jump to the parent graph: not a failure
                    if "GraphInterrupt" in names:
                        data["output"] = {"__interrupt__": plain(err.args[0] if err.args else [])}
                else:
                    data["level"] = "ERROR"
                    data["trouble"] = trouble(err)
            emit("end", o=data)

        def on_chain_start(self, serialized: Any, inputs: Any, *, run_id: Any, parent_run_id: Any = None, metadata: Any = None, **k: Any) -> None:
            self._start("SPAN", k.get("name") or (serialized or {}).get("name") or "chain", run_id, parent_run_id, metadata, inputs)

        def on_chain_end(self, outputs: Any, *, run_id: Any, **k: Any) -> None:
            self._end(run_id, outputs)

        def on_chain_error(self, error: BaseException, *, run_id: Any, **k: Any) -> None:
            self._end(run_id, err=error)

        def _llm(self, serialized: Any, messages: Any, run_id: Any, parent: Any, metadata: Any, k: dict) -> None:
            self.llms += 1
            if self.llms > max_llm:
                limit("llm", max_llm)
            p = {**(k.get("invocation_params") or {})}
            model = next((p[x] for x in ("model", "model_name", "azure_deployment", "deployment_name", "model_id") if isinstance(p.get(x), str)), None)
            name = k.get("name") or (serialized or {}).get("name") or "LLM"
            self._start("GENERATION", name, run_id, parent, metadata, messages, model=model or (metadata or {}).get("ls_model_name") or name)
            self.gen[self.ns.get(str(run_id), "")] = {"id": str(run_id), "sent": 0}

        def on_chat_model_start(self, serialized: Any, messages: Any, *, run_id: Any, parent_run_id: Any = None, metadata: Any = None, **k: Any) -> None:
            roles = {"human": "user", "ai": "assistant"}
            msgs = [{**plain(m), "role": roles.get(m.type, m.type)} for ms in messages for m in ms]
            self._llm(serialized, msgs, run_id, parent_run_id, metadata, k)

        def on_llm_start(self, serialized: Any, prompts: Any, *, run_id: Any, parent_run_id: Any = None, metadata: Any = None, **k: Any) -> None:
            self._llm(serialized, [{"role": "user", "content": p} for p in prompts], run_id, parent_run_id, metadata, k)

        def on_llm_end(self, response: Any, *, run_id: Any, **k: Any) -> None:
            g = response.generations[0][0] if response.generations and response.generations[0] else None
            msg, info = getattr(g, "message", None), {**(getattr(g, "generation_info", None) or {})}
            out: Any = getattr(g, "text", None)
            use = ((response.llm_output or {}).get("token_usage") or {}) if isinstance(response.llm_output, dict) else {}
            if msg is not None:
                out = {"role": "assistant", "content": msg.content, **({"tool_calls": msg.tool_calls} if getattr(msg, "tool_calls", None) else {})}
                info |= getattr(msg, "response_metadata", None) or {}
                use = getattr(msg, "usage_metadata", None) or use
            why = str(info.get("finish_reason") or info.get("stop_reason") or info.get("done_reason") or "")
            self.gen.pop(self.ns.get(str(run_id), ""), None)
            self._end(run_id, out, finish=why or None, usageDetails={"input": use.get("input_tokens") or use.get("prompt_tokens") or 0,
                                                                     "output": use.get("output_tokens") or use.get("completion_tokens") or 0})  # fmt: skip

        def on_llm_error(self, error: BaseException, *, run_id: Any, **k: Any) -> None:
            self._end(run_id, err=error)

        def on_tool_start(self, serialized: Any, input_str: str, *, run_id: Any, parent_run_id: Any = None, metadata: Any = None, inputs: Any = None, **k: Any) -> None:
            self._start("TOOL", k.get("name") or (serialized or {}).get("name") or "tool", run_id, parent_run_id, metadata, inputs if inputs is not None else input_str)

        def on_tool_end(self, output: Any, *, run_id: Any, **k: Any) -> None:
            self._end(run_id, getattr(output, "content", output))

        def on_tool_error(self, error: BaseException, *, run_id: Any, **k: Any) -> None:
            self._end(run_id, err=error)

        def on_retriever_start(self, serialized: Any, query: str, *, run_id: Any, parent_run_id: Any = None, metadata: Any = None, **k: Any) -> None:
            self._start("TOOL", k.get("name") or (serialized or {}).get("name") or "retriever", run_id, parent_run_id, metadata, {"query": query})

        def on_retriever_end(self, documents: Any, *, run_id: Any, **k: Any) -> None:
            self._end(run_id, [{"content": getattr(d, "page_content", None), "metadata": getattr(d, "metadata", None)} for d in documents])

        def on_retriever_error(self, error: BaseException, *, run_id: Any, **k: Any) -> None:
            self._end(run_id, err=error)

        def on_retry(self, retry_state: Any, *, run_id: Any, **k: Any) -> None:
            e = retry_state.outcome.exception() if retry_state.outcome else None
            emit("signal", kind="retry", node=self.where(), what=type(e).__name__ if e else "", attempt=retry_state.attempt_number)

        # ---- HTTP requests made outside LangChain (noted() above)
        def http_start(self, rec: dict) -> None:
            parent, meta = self.here()
            ns = str(meta.get("langgraph_checkpoint_ns") or "")
            rec["ns"] = ns
            self.last[ns] = rec
            if rec["who"] == "trace":
                return
            if rec["who"] == "llm":
                g = self.gen.get(ns)
                if g:
                    g["sent"] += 1
                    if g["sent"] > 1:
                        emit("signal", kind="retry", node=meta.get("langgraph_node"), what="LLM", attempt=g["sent"], status=g.get("status"))
                return
            url = clean_url(rec["url"])
            emit("start", o={"id": rec["id"], "parentObservationId": parent, "type": "SPAN", "name": f"{rec['method']} {urlsplit(url).path or '/'}", "startTime": _iso(),
                             "metadata": {**meta, "http.method": rec["method"], "http.url": url}, "input": rec["body"]}, node=False)  # fmt: skip

        def http_end(self, rec: dict, status: int | None, text: str | None, err: BaseException | None) -> None:
            rec["failed"] = err is not None or (status or 0) >= 400
            if rec["who"] == "llm" and rec["ns"] in self.gen:
                self.gen[rec["ns"]]["status"] = status
            if rec["who"]:
                return
            o: dict = {"id": rec["id"], "endTime": _iso(), "output": plain(text) if text is not None else None, "http_status": status}
            if err is not None:
                o |= {"level": "ERROR", "statusMessage": cut(f"{type(err).__name__}: {err}", 500)}
            emit("end", o=o)

    return Recorder()


def limit(kind: str, most: int, **data: Any) -> None:
    """Past a limit: say so and end here, before the next call is made."""
    emit("limit", kind=kind, max=most, **data)
    die()


# ---------------------------------------------------------------------- top-level graph runs, for interrupts
TOP: list[dict] = []
LENT: list = []  # graphs that got their store from this run


def watch_graphs() -> None:
    """Remember each top-level graph run, so a run that stopped to ask can be continued from here. A graph that
    keeps no state gets an in-memory one for this run (values are kept as they are, nothing is serialised): any
    node may ask, also one of a library that the map cannot look into."""
    from langgraph.pregel import Pregel

    def saver() -> Any:
        from langgraph.checkpoint.memory import InMemorySaver

        class Same:  # any object may be in the state: hand back the very same one
            def dumps_typed(self, obj: Any) -> tuple[str, Any]:
                return "obj", obj

            def loads_typed(self, data: tuple[str, Any]) -> Any:
                return data[1]

        return InMemorySaver(serde=Same())

    def top(graph: Any, config: Any, kw: dict, is_async: bool) -> Any:
        conf = dict((config or {}).get("configurable") or {})
        from langchain_core.runnables.config import var_child_runnable_config

        outer = (var_child_runnable_config.get() or {}).get("configurable") or {}
        if any(str(k).startswith("__pregel_") for k in (*conf, *outer)):
            return config  # inside a node: part of the run that is already known
        if graph.checkpointer is None:
            graph.checkpointer = saver()
            LENT.append(graph)
        if graph.checkpointer:
            conf.setdefault("thread_id", f"lgs-run-{uuid.uuid4().hex[:12]}")
            config = {**(config or {}), "configurable": conf}
        TOP.append({"graph": graph, "config": config, "context": kw.get("context"), "ctx": contextvars.copy_context(), "async": is_async,
                    "static": bool(kw.get("interrupt_before") or kw.get("interrupt_after") or graph.interrupt_before_nodes or graph.interrupt_after_nodes)})  # fmt: skip
        return config

    real_a, real_s = Pregel.astream, Pregel.stream

    @functools.wraps(real_a)
    async def astream(self: Any, input: Any, config: Any = None, **kw: Any) -> Any:
        gen = real_a(self, input, top(self, config, kw, True), **kw)
        try:
            async for x in gen:
                yield x
        finally:
            await gen.aclose()

    @functools.wraps(real_s)
    def stream(self: Any, input: Any, config: Any = None, **kw: Any) -> Any:
        yield from real_s(self, input, top(self, config, kw, False), **kw)

    Pregel.astream, Pregel.stream = astream, stream  # type: ignore[method-assign]
    watch_graphs.real = (real_a, real_s)  # type: ignore[attr-defined]


async def _in(ctx: contextvars.Context, make: Any, is_async: bool) -> Any:
    if not is_async:
        return await asyncio.get_running_loop().run_in_executor(None, lambda: ctx.copy().run(make))
    if sys.version_info >= (3, 11):
        return await asyncio.get_running_loop().create_task(make(), context=ctx.copy())
    return await make()


async def go_on() -> None:
    """Ask what the graph asked, and continue it with the answer, until it has no question left."""
    from langgraph.types import Command

    real_a, real_s = watch_graphs.real  # type: ignore[attr-defined]
    for t in list(TOP):
        g, cfg = t["graph"], t["config"]
        while g.checkpointer:
            base = {"configurable": {k: v for k, v in cfg["configurable"].items() if k != "checkpoint_id"}}
            try:
                st = await g.aget_state(base) if t["async"] else await asyncio.to_thread(g.get_state, base)
            except NotImplementedError:
                st = await asyncio.to_thread(g.get_state, base)
            except Exception as e:  # a store that is closed already: nothing to continue
                emit("signal", kind="no_state", what=type(e).__name__)
                break
            asked = list({getattr(i, "id", None) or id(i): i for i in [*(getattr(st, "interrupts", None) or ()), *(i for x in st.tasks for i in x.interrupts)]}.values())
            if asked:
                if any(x is g for x in LENT):
                    LENT[:] = [x for x in LENT if x is not g]
                    emit("signal", kind="lent")
                got = {}
                for n, i in enumerate(asked):
                    node = next((x.name for x in st.tasks for y in x.interrupts if y is i or getattr(y, "id", 0) == getattr(i, "id", 1)), None)
                    got[getattr(i, "id", None) or n] = await asyncio.to_thread(ask, "interrupt", node=node, value=plain(i.value), n=n + 1, of=len(asked))
                back: Any = Command(resume=got if len(asked) > 1 and all(isinstance(k, str) for k in got) else next(iter(got.values())))
            elif st.next and t["static"]:
                if not await asyncio.to_thread(ask, "breakpoint", node=", ".join(st.next)):
                    return
                back = None
            else:
                break
            kw = {"context": t["context"]} if t["context"] is not None else {}

            async def again(back: Any = back, kw: dict = kw) -> None:
                async for _ in real_a(g, back, {**cfg, **base}, **kw):
                    pass

            def again_sync(back: Any = back, kw: dict = kw) -> None:
                for _ in real_s(g, back, {**cfg, **base}, **kw):
                    pass

            await _in(t["ctx"], again if t["async"] else again_sync, t["async"])


# ---------------------------------------------------------------------- the project
def named(spec: str) -> Any:
    mod, _, attr = spec.partition(":")
    obj = importlib.import_module(mod)
    for part in attr.split("."):
        obj = getattr(obj, part) if part else obj
    return obj


async def load_graph(target: str) -> Any:
    obj = named(target)
    if not hasattr(obj, "astream") and not hasattr(obj, "add_node") and callable(obj):
        obj = obj()
        if inspect.isawaitable(obj):
            obj = await obj
    return obj.compile() if not hasattr(obj, "astream") and hasattr(obj, "compile") else obj


async def load_app(at: dict) -> Any:
    obj = named(f"{at['module']}:{at['name']}")
    if at.get("factory"):
        obj = obj()
        if inspect.isawaitable(obj):
            obj = await obj
    return obj


@contextlib.asynccontextmanager
async def lifespan(app: Any) -> Any:
    """The app's startup and shutdown, as a server does it (httpx's ASGITransport leaves them out)."""
    state: dict = {}
    inbox: asyncio.Queue = asyncio.Queue()
    answer: asyncio.Queue = asyncio.Queue()

    async def serve() -> None:
        try:
            await app({"type": "lifespan", "asgi": {"version": "3.0", "spec_version": "2.3"}, "state": state}, inbox.get, answer.put)
            await answer.put({"type": "none"})
        except BaseException as e:
            await answer.put({"type": "raised", "error": e})

    task = asyncio.get_running_loop().create_task(serve())
    await inbox.put({"type": "lifespan.startup"})
    got = await answer.get()
    if got["type"] == "lifespan.startup.failed":
        text = str(got.get("message") or "")
        nxt = None
        with contextlib.suppress(asyncio.TimeoutError):  # the exception itself follows, with its lines
            nxt = await asyncio.wait_for(answer.get(), 2)
        raise (nxt or {}).get("error") or RuntimeError(text[-2000:] or "lifespan startup failed")
    # "raised" before "complete": an app without lifespan support, which a server ignores as well
    try:
        yield state
    finally:
        if got["type"] == "lifespan.startup.complete":
            await inbox.put({"type": "lifespan.shutdown"})
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(answer.get(), 5)
        task.cancel()


def resolve(items: list[dict]) -> dict[str, str]:
    """Header / cookie / query values: typed, or taken from an environment variable by name."""
    out = {}
    for h in items:
        v = h.get("value")
        if h.get("env"):
            v = os.environ.get(h["env"])
            if v is None:
                raise LookupError(f"환경변수 {h['env']} 가 비어 있습니다")
            add_secret(v)
        if v not in (None, ""):
            out[h["name"]] = f"{h.get('prefix') or ''}{v}"
    return out


async def through_api(spec: dict, entry: dict) -> None:
    import httpx

    app = await load_app(entry["app"])
    async with lifespan(app) as state:
        emit("stage", stage="run")

        async def with_state(scope: Any, receive: Any, send: Any) -> None:
            scope.setdefault("state", dict(state))
            await app(scope, receive, send)

        req = entry["request"]
        kw: dict = {"params": resolve(req.get("query") or []), "headers": resolve(req.get("headers") or []), "cookies": resolve(req.get("cookies") or [])}
        if "json" in req:
            kw["json"] = req["json"]
        elif req.get("form"):
            kw["data"] = req["form"]
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=with_state), base_url="http://localhost", timeout=None) as c:
            ask_for = c.build_request(entry["method"], entry["path"], **kw)
            _OWN.append(str(ask_for.url))
            r = await c.send(ask_for)
        emit("response", status=r.status_code, type=r.headers.get("content-type", ""), body=plain(r.text))
        await go_on()


async def through_graph(spec: dict, entry: dict) -> None:
    from langgraph.checkpoint.base import BaseCheckpointSaver

    graph = await load_graph(spec["target"])
    emit("stage", stage="run")
    cp = getattr(graph, "checkpointer", None)
    cfg = {"configurable": {"thread_id": f"lgs-run-{uuid.uuid4().hex[:12]}"}} if cp else None
    if isinstance(cp, BaseCheckpointSaver) and type(cp).aget_tuple is BaseCheckpointSaver.aget_tuple:
        await asyncio.to_thread(graph.invoke, entry["input"], cfg)
    else:
        await graph.ainvoke(entry["input"], cfg)
    await go_on()


async def run(spec: dict) -> None:
    global RECORDER
    stage = "import"
    try:
        emit("stage", stage="import")
        importlib.import_module("langgraph.pregel")
        from langchain_core.tracers.context import register_configure_hook

        RECORDER = make_recorder(spec)
        var = contextvars.ContextVar("lgs_recorder", default=RECORDER)  # a default: every thread has it
        register_configure_hook(var, inheritable=True)
        watch_graphs()
        entry = spec["entry"]
        if entry["kind"] == "api":
            try:
                importlib.import_module("httpx")
            except ImportError:
                emit("signal", kind="no_httpx")
                entry = {"kind": "graph", "input": spec["direct"]}
        stage = "run"
        await (through_api if entry["kind"] == "api" else through_graph)(spec, entry)
        emit("done", ok=True)
    except BaseException as e:
        if isinstance(e, asyncio.CancelledError):
            emit("done", ok=False)
            return
        emit("fail", stage=stage, trouble=trouble(e))
        emit("done", ok=False)


# ---------------------------------------------------------------------- the connection check (no project code runs)
def parse_address(text: str, kind: str = "") -> tuple[str, int, str] | None:
    """(host, port, scheme) out of a URL or a connection string. None: no address in it."""
    text = text.strip()
    m = re.match(r"([a-z][a-z0-9+.\-]*)://", text, re.I)
    if m:
        scheme = m.group(1).lower().split("+")[0]
        with contextlib.suppress(ValueError):
            u = urlsplit(text.split(",")[0] if "@" not in text else text)
            if u.hostname:
                return hostname(u.hostname), u.port or PORTS.get(scheme, 443), scheme
        return None
    m = re.search(r"(?:^|[;\s])(?:host|server|data source|endpoint|accountendpoint)\s*=\s*(?:tcp:)?(?:[a-z]+://)?([\w.\-]+)(?:[:,](\d+))?", text, re.I)
    if m:
        port = m.group(2) or (re.search(r"(?:^|[;\s])port\s*=\s*(\d+)", text, re.I) or [None, None])[1]
        return hostname(m.group(1)), int(port or PORTS.get(kind, 443)), kind or "https"
    return None


def addresses(spec: dict, names: set[str]) -> list[dict]:
    """The addresses the environment names: [{key, scheme, env: [names]}]. Values stay here."""
    found: dict[str, dict] = {}
    for name in sorted(names):
        v = os.environ.get(name) or ""
        if not v:
            continue
        kind = next((k for k in ("postgres", "redis", "mysql", "mongodb", "kafka") if re.search(k[:5], name, re.I)), "")
        got = parse_address(v, kind)
        if not got and re.search(r"(HOST|SERVER|ADDR|ENDPOINT)(NAME)?$", name, re.I) and re.fullmatch(r"[A-Za-z0-9]([\w\-]*\.)*[\w\-]+(:\d+)?", v):
            h, _, p = v.partition(":")
            port = p or next((os.environ[x] for x in (re.sub(r"(HOST|SERVER|ADDR|ENDPOINT)(NAME)?$", "PORT", name, flags=re.I),) if os.environ.get(x, "").isdigit()), None)
            got = (hostname(h), int(port or PORTS.get(kind, 443)), kind or "tcp")
        if got:
            row = found.setdefault(f"{got[0]}:{got[1]}", {"key": Shown(f"{got[0]}:{got[1]}"), "scheme": Shown(got[2]), "env": []})
            row["env"].append(Shown(name))
    return list(found.values())


def reach(key: str) -> dict:
    host, _, port = key.rpartition(":")
    t0 = time.monotonic()
    try:
        socket.create_connection((host, int(port)), timeout=CHECK_SECONDS).close()
        return {"ok": True, "ms": round((time.monotonic() - t0) * 1000)}
    except socket.gaierror:
        return {"ok": False, "why": "dns"}
    except TimeoutError:
        return {"ok": False, "why": "timeout"}
    except ConnectionRefusedError:
        return {"ok": False, "why": "refused"}
    except OSError as e:
        return {"ok": False, "why": "other", "detail": e.strerror or type(e).__name__}


def check(spec: dict, names: set[str]) -> None:
    """Only addresses the person has allowed are contacted: a TCP connection is opened and closed, nothing is sent."""
    from concurrent.futures import ThreadPoolExecutor

    rows = addresses(spec, names)
    allowed = set(spec.get("allow") or [])
    todo = [r for r in rows if r["key"] in allowed]
    with ThreadPoolExecutor(16) as pool:
        for r, got in zip(todo, pool.map(lambda r: reach(r["key"]), todo)):
            r["reach"] = got
    emit("connections", rows=rows, proxy=sorted(k for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY") if os.environ.get(k) or os.environ.get(k.lower())))  # fmt: skip


class LinkedEnvFile(Exception):
    """The .env the person linked cannot be read now."""


# about the machine, not the project: a .env does not replace them (what is typed does)
MACHINE = re.compile(r"(PATH|HOME|USER|LOGNAME|SHELL|PWD|LANG|TMPDIR|TEMP|TMP|SYSTEMROOT|COMSPEC|USERPROFILE|APPDATA|LOCALAPPDATA)$|PYTHON|LD_|DYLD_|LGS_", re.I)


def environment(spec: dict) -> set[str]:
    """Put the values this run uses into the environment: typed over the linked .env over the project's own .env over
    what this machine has. An empty value replaces nothing. Returns the names, with every value registered for masking."""
    settings, names = {n.upper() for n in spec.get("settings") or []}, set()

    def put(got: dict[str, str], file: bool) -> None:
        for k, v in got.items():
            add_value(k, v)
            if k in os.environ and (not v or file and MACHINE.match(k)):
                continue
            if k.upper() in settings:  # pydantic settings ignore case: another spelling must not win
                for x in [x for x in os.environ if x != k and x.upper() == k.upper()]:
                    del os.environ[x]
            os.environ[k] = v
            names.add(k)

    linked = importguard.read_env_file(spec["envfile"]) if spec.get("envfile") else ""
    with contextlib.suppress(importguard.EnvFileError):
        put(importguard.parse_dotenv(importguard.read_env_file(os.path.join(spec["dotenv"], ".env"), follow=True), over=True), True)
    put(importguard.parse_dotenv(linked, over=True), True)
    put(spec.get("typed_env") or {}, False)
    return names


def main() -> None:
    global GUARD, ROOT, _OUT
    if os.name == "nt":
        with contextlib.suppress(Exception):
            _windows_job()
    # the line to the app gets its own descriptors; what the project prints goes nowhere
    _OUT = os.fdopen(os.dup(1), "w", encoding="utf-8", newline="\n")
    inp = os.fdopen(os.dup(0), "r", encoding="utf-8")
    spec = json.loads(inp.readline())
    null = os.open(os.devnull, os.O_RDWR)
    for fd in (0, 1, 2):
        os.dup2(null, fd)
    threading.Thread(target=_listen, args=(inp,), daemon=True).start()
    ROOT = os.path.realpath(spec["root"])
    os.chdir(ROOT)
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    src = os.path.join(ROOT, "src")  # a src/ layout, by the rule the map is made with (model.load_target)
    if os.path.isdir(src) and not {f.removesuffix(".py") for f in os.listdir(src)} & (sys.stdlib_module_names | {"__init__"}):
        sys.path.insert(1, src)
    try:
        given = environment(spec)
        problem = None
    except importguard.EnvFileError as e:  # the app looked a moment ago: it went away since
        given, problem = set(), e
    env_secrets()
    for v in spec.get("secrets") or []:
        add_secret(v)
    if spec.get("typed"):  # for the record and the form: without what turned out to be a secret
        emit("typed", **spec["typed"])
    if problem:
        emit("fail", trouble={**trouble(LinkedEnvFile("연결한 .env 파일을 읽지 못했습니다")), "key": problem.args[0]})
        emit("done", ok=False)
        os._exit(0)
    names = {*given, *(n for n in spec.get("env") or [])}
    if spec["mode"] == "check":
        check(spec, names)
        emit("done", ok=True)
        os._exit(0)
    for a in addresses(spec, names):
        ENV_AT.setdefault(a["key"], []).extend(a["env"])
    if not spec.get("tracing"):
        os.environ.update(TRACING_OFF)
    if not given:
        emit("signal", kind="no_dotenv")
    GUARD = Guard(spec)
    install(GUARD)
    GUARD.on = True
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    loop.run_until_complete(run(spec))
    die()  # also what the project left running


# ---------------------------------------------------------------------- self-check: python -m langgraph_swagger.runner
def _demo() -> None:
    import http.client
    import urllib.request
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    global GUARD, ROOT, ask
    ROOT = os.path.realpath(os.path.dirname(os.path.abspath(__file__)))
    hits: list[str] = []

    class H(BaseHTTPRequestHandler):
        def _any(self) -> None:
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            hits.append(f"{self.command} {self.path}")
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")

        do_GET = do_POST = do_DELETE = _any

        def log_message(self, *a: Any) -> None:
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    asked: list[tuple] = []
    answers = {"address": True, "write": False, "unseen": False}

    def fake(kind: str, **d: Any) -> Any:
        asked.append((kind, d))
        return answers[kind]

    ask = fake
    GUARD = Guard({})
    install(GUARD)
    base = f"http://127.0.0.1:{port}"
    GUARD.on = True
    try:
        assert urllib.request.urlopen(base + "/r").status == 200 and asked[0][0] == "address" and asked[0][1]["key"] == f"localhost:{port}"

        def refused(fn: Any, what: str) -> dict:
            n, before = len(asked), list(hits)
            try:
                fn()
            except Exception as e:
                assert any(isinstance(x, Blocked) for x in chain(e)), (what, chain(e))
            else:
                raise AssertionError(f"{what}: sent without a yes")
            assert hits == before and len(asked) == n + 1, (what, hits)
            return asked[-1][1]

        d = refused(lambda: urllib.request.urlopen(urllib.request.Request(base + "/w", data=b'{"password": "hunter22", "id": 7}')), "urllib")
        assert d["method"] == "POST" and '"id": 7' in d["body"] and "hunter22" not in d["body"], d

        def raw() -> None:  # no known library: the bytes are still seen
            s = socket.create_connection(("127.0.0.1", port))
            s.sendall(f"DELETE /raw HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode())

        assert refused(raw, "raw socket")["method"] == "DELETE"

        async def stream() -> None:
            _, w = await asyncio.open_connection("127.0.0.1", port)
            w.write(f"POST /async HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nContent-Length: 0\r\n\r\n".encode())
            await w.drain()

        assert refused(lambda: asyncio.run(stream()), "asyncio stream")["url"].endswith("/async")
        for lib in ("httpx", "requests", "urllib3"):
            try:
                m = importlib.import_module(lib)
            except ImportError:
                continue
            post = m.post if lib != "urllib3" else lambda u, json: m.PoolManager().request("POST", u, json=json, retries=False)
            assert '"q": 1' in refused(lambda: post(f"{base}/{lib}", json={"q": 1}), lib)["body"], lib
        answers["write"] = "always"
        c = http.client.HTTPConnection("127.0.0.1", port)
        c.request("POST", "/yes", body=b"x")
        assert c.getresponse().status == 200 and hits[-1] == "POST /yes"
        n = len(asked)
        urllib.request.urlopen(base + "/yes2", data=b"x")
        assert len(asked) == n and hits[-1] == "POST /yes2"  # "실제 호출" from now on
        try:
            subprocess.run([sys.executable, "-c", "1"])
            raise AssertionError("child process not asked for")
        except Blocked:
            assert asked[-1][0] == "unseen"
        import platform

        platform.processor()  # the standard library's own helpers are not the project's
    finally:
        GUARD.on = False
    for k, x in (("MY_TOKEN", "tok1"), ("PLAIN_NAME", "zq-81/x+y=="), ("SHORT", "ab12"), ("WORD", "zebrafish"), ("LEVEL", "info"), ("DEBUG", "1"),
                 ("API_BASE_URL", "http://user1:p%40ss@api.example:8080/hook/T00AA11BB?sig=qqq111"), ("DB_HOST", "db.example"), ("PLAIN_URL", "http://127.0.0.1:9/v1")):
        add_value(k, x)
    for text in ("xtok1x", "a zq-81/x+y== b", quote("zq-81/x+y==", safe=""), base64.b64encode(b"zq-81/x+y==").decode(), base64.b64encode(b"me:zq-81/x+y==").decode(),
                 "(ab12)", "zebrafish은", "LEVEL=info", "'DEBUG': '1'", "p@ss", "T00AA11BB", "http://user1:p%40ss@api.example:8080/hook/T00AA11BB?sig=qqq111"):
        assert redact.MASK in mask(text) and not any(x in mask(text) for x in ("tok1", "zq-81", "ab12", "zebrafish", "info", "'1'", "p%40ss", "T00AA", "qqq111")), (text, mask(text))
    for text in ("cab123", "zebrafishes", "information, info", "1 of 10", "http://db.example:5432", "http://127.0.0.1:9/v1/chat", "api.example:8080"):
        assert mask(text) == text, (text, mask(text))
    assert mask(Shown("zebrafish")) == "zebrafish" and mask(Shown("tok1")) == redact.MASK
    assert clean({"level": "info", "note": "info", "debug": 1}) == {"level": redact.MASK, "note": "info", "debug": redact.MASK}
    assert cut("x" * 1995 + "zq-81/x+y==", 2000)[1995:] == redact.MASK[:5]
    SECRETS.clear(), VALUES.clear(), WORDS.clear(), NAMED.clear()
    _FIND[:] = [None, None]
    add_secret("s3cr3t-value")
    v = plain({"a": "x s3cr3t-value y", "api_token": "abcd", "big": "z" * (TEXT_MAX + 5000), "o": object(), "n": [1] * 300})
    assert "s3cr3t" not in json.dumps(v) and v["api_token"] == redact.MASK and "[truncated" in v["big"] and v["o"] == "<object>" and len(v["n"]) == ITEMS_MAX + 1
    assert "s3cr3t" not in plain("z" * (TEXT_MAX - 4) + "s3cr3t-value")  # not even a piece at the cut
    assert parse_address("postgresql+asyncpg://u:p@db.example/x") == ("db.example", 5432, "postgresql")
    assert parse_address("host=pg port=6000 user=a") == ("pg", 6000, "https") and parse_address("travel-chat") is None
    assert clean_url("https://u:pw@h.example/a?api_key=zzz&q=1") == f"https://h.example/a?api_key={redact.MASK}&q=1"
    with CLOCK.hold():
        t = CLOCK.now()
        time.sleep(0.05)
        assert CLOCK.now() == t or CLOCK.now() - t < 0.001
    print("ok")


if __name__ == "__main__":
    _demo()
