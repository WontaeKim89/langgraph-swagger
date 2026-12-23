# ruff: noqa: E501
"""The environment variables a run needs: which there are, where each one comes from, and which .env may be linked.

Order: typed on the run screen > the linked .env > the project's own .env > what the app inherited. The runner puts
them together (``runner.environment``); this side only looks which names are filled, with the same reader.

* A linked .env is a path in the project's run settings, nothing more. It is read each time, never copied or written.
* Typed values are held in this process until the app closes. The person can keep them: macOS Keychain, on Windows
  and Linux the user-only secrets file, which is not encrypted.
* No value is ever returned to a page: ``view`` answers names, filled or not, and the source.

Files to choose from come from the folders the app already knows and their git worktrees, when the repo is the same.
Every look at a folder has a time limit: macOS may be asking the person for access, or a cloud folder may be slow.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import secrets
import threading
import time
from pathlib import Path
from typing import Any

from langgraph_swagger import codeview, gitsync, importguard, infra, redact, runner, secretstore

SERVICE = "LangGraph Swagger · Run values"
VALUE_MAX, PASTE_MAX = 200_000, 1_000_000
LOOK_SECONDS = float(os.environ.get("LGS_ENV_LOOK_SECONDS", "8"))  # one round of looking for files; what is slower is named, not waited for
READ_SECONDS = 5.0
NOT_REAL = re.compile(r"(^|[._\-])(example|sample|template|tmpl|tpl|dist|bak|backup|old|orig|save|swp|copy|vault|gpg|age|enc|sops)\d*([._\-]|$)|~$", re.I)
GROUPS = (
    ("trace", r"LANGFUSE|LANGSMITH|LANGCHAIN|OTEL|PHOENIX|SENTRY|DATADOG|APPLICATIONINSIGHTS|JAEGER|(^|_)TRAC(E|ING)(_|$)|TELEMETRY"),
    ("llm", r"OPENAI|ANTHROPIC|CLAUDE|GEMINI|COHERE|MISTRAL|GROQ|OLLAMA|VLLM|LITELLM|LLM|EMBED|BEDROCK|VERTEX|HUGGINGFACE|(^|_)HF_|(^|_)GPT|RERANK"),
    ("db", r"DATABASE|POSTGRES|(^|_)PG|MYSQL|MARIADB|SQL|MONGO|REDIS|(^|_)DB(_|$)|QDRANT|PINECONE|WEAVIATE|MILVUS|CHROMA|ELASTIC|OPENSEARCH|NEO4J|CHECKPOINT|VECTOR|CLICKHOUSE|KAFKA|RABBIT"),
    ("api", r"API|URL|URI|ENDPOINT|HOST|KEY|TOKEN|SECRET|WEBHOOK|CLIENT_ID|PASSWORD|SERVER"),
)
WHY = {"gone": "파일이 없습니다", "refused": "파일을 읽을 권한이 없습니다", "link": "다른 파일을 가리키는 링크(symlink)는 쓰지 않습니다", "kind": "일반 파일이 아닙니다",
       "big": "1MB 가 넘는 파일입니다", "binary": "글자로 된 파일이 아닙니다", "slow": "파일이 정해진 시간 안에 열리지 않았습니다", "other": "파일을 열지 못했습니다",
       "name": ".env 로 시작하거나 끝나는 이름의 파일만 쓸 수 있습니다", "sample": "예시나 백업 파일입니다"}  # fmt: skip


class EnvError(ValueError):
    """A message for the person. Never holds a value."""


def group_of(name: str) -> str:
    up = name.upper().replace("-", "_").replace(".", "_")
    return next((g for g, pat in GROUPS if re.search(pat, up)), "db" if infra.kind_of(up)[1] == "data" else "etc")


def needs(model: dict) -> tuple[list[dict], list[dict]]:
    """(the variables a run can read, the places where it makes the name up while running). Reads in tests, in folders
    left out of the map and in files a run never gets to do not count (``envnames``)."""
    rows: dict[str, dict] = {}
    made: list[dict] = []
    for e in (model.get("infra") or {}).get("env") or []:
        by_name: dict[str, list[dict]] = {}
        for r in e.get("read_by") or []:
            if r.get("side") or r.get("off"):
                continue
            name = r.get("name") or e["name"]
            if "{" in name or "*" in name or "dynamic" in (e.get("flags") or []) and name == e["name"]:
                at = {"file": r["file"], "line": r["line"]}
                if at not in made:
                    made.append(at)
            else:
                by_name.setdefault(name, []).append(r)
        put = e.get("set_at") or []
        for name, reads in by_name.items():  # two spellings are two variables
            one: dict = {"read_by": [{"required": not r.get("default"), **r} for r in reads]}
            infra._env_need(one, put if len(put) == 2 else None)  # a third item: only code outside of a run sets it
            need = one["required"]
            rows[name] = {"name": name, "required": need, "group": group_of(name), "kind": e.get("kind") or "config", "settings": any(r.get("via") for r in reads),
                          **{k: one[k] for k in ("value", "empty", "runtime") if one.get(k)}}  # fmt: skip
    return list(rows.values()), made


_STUCK: dict[str, threading.Thread] = {}  # file -> the look that has not come back: not asked again meanwhile


def _in_time(key: str, fn: Any, seconds: float, default: Any) -> Any:
    old = _STUCK.get(key)
    if old and old.is_alive():
        old.join(0.05)
        if old.is_alive():
            return default
    box = [default]

    def run() -> None:
        with contextlib.suppress(Exception):
            box[0] = fn()

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(seconds)
    if not t.is_alive():
        return box[0]
    _STUCK[key] = t
    return default


def names_in(path: str, follow: bool = False) -> dict:
    """{names, why, at}: the variables of a .env that hold something. ``why`` says what stood in the way."""

    def look() -> dict:
        try:
            got = importguard.parse_dotenv(importguard.read_env_file(path, follow))
            return {"names": {k for k, v in got.items() if v}, "why": None, "at": os.stat(path).st_mtime}
        except importguard.EnvFileError as e:
            return {"names": set(), "why": e.args[0], "at": 0.0}

    return _in_time(path, look, READ_SECONDS, {"names": set(), "why": "slow", "at": 0.0})


def usable(path: str) -> str | None:
    """Why this file cannot be linked (a key of ``WHY``), or None. The name has to be one the app never shows or hands
    to the AI (``redact.denied``), so linking a file cannot make it readable anywhere."""
    base = os.path.basename(path)
    if not re.search(r"^\.env(\.|$)|\.env$", base, re.I):
        return "name"
    if not redact.denied(base):
        return "sample"
    return names_in(path)["why"]


# ---------------------------------------------------------------------- which repo a folder belongs to
def repo_key(url: str, cwd: str | None = None) -> str | None:
    """One text for every way to write the same remote: ssh, an ssh alias of ~/.ssh/config, https, with or without .git."""
    url = url.strip()
    m = re.match(r"(?P<scheme>[a-z][a-z0-9+.\-]*)://(?:[^@/]*@)?(?P<host>[^/:]+)(?::(?P<port>\d+))?/(?P<path>.+)$", url, re.I)
    ssh = bool(m) and "ssh" in m["scheme"].lower()
    if not m and "://" not in url:
        m = re.match(r"(?:[^@/:\\]+@)?(?P<host>[^/:\\]{2,}):(?!\\)(?P<path>.+)$", url)
        ssh = bool(m)
    if not m or (m.groupdict().get("scheme") or "").lower() == "file":
        path = re.sub(r"^file://", "", url)
        return "file:" + os.path.realpath(os.path.join(cwd or "", path)) if path else None
    host = m["host"].lower()
    if ssh and re.fullmatch(r"[\w.\-]+", host) and not host.startswith("-"):
        host = gitsync._hostname(gitsync._ssh(cwd), host) or host
    host = {"ssh.github.com": "github.com", "altssh.gitlab.com": "gitlab.com", "altssh.bitbucket.org": "bitbucket.org"}.get(host, host)
    path = re.sub(r"(\.git)?/*$", "", m["path"].strip("/")).lower()
    return f"{host}/{path}"


def repo_of(folder: str) -> tuple[str, str] | None:
    """(top folder, repo key) of the repo ``folder`` is in. Without an ``origin`` only its own worktrees are the same repo."""
    top, _, common = gitsync.out(gitsync.git(["-C", folder, "rev-parse", "--show-toplevel", "--git-common-dir"], timeout=5)).partition("\n")
    if not top:
        return None
    url = gitsync.out(gitsync.git(["-C", top, "remote", "get-url", "origin"], timeout=5))
    return top, (repo_key(url, top) if url else None) or "dir:" + os.path.realpath(os.path.join(folder, common))


def worktrees(top: str) -> list[tuple[str, str]]:
    """[(folder, branch)] of ``git worktree list``."""
    out: list[tuple[str, str]] = []
    for block in gitsync.out(gitsync.git(["-C", top, "worktree", "list", "--porcelain"], timeout=5)).split("\n\n"):
        d = dict(ln.partition(" ")[::2] for ln in block.splitlines())
        # git also calls a folder it may not enter "prunable": that one is still there, and is named as held back
        if d.get("worktree") and "bare" not in d and ("prunable" not in d or os.path.isdir(d["worktree"])):
            out.append((d["worktree"], d.get("branch", "").removeprefix("refs/heads/") or (d.get("HEAD") or "")[:7]))
    return out


class Finder:
    """Looks for .env files of the same repo. One look per folder at a time: a folder macOS holds back is not asked twice."""

    def __init__(self) -> None:
        self.stuck: dict[str, threading.Thread] = {}
        self.lock = threading.Lock()

    def _each(self, items: list, fn: Any, until: float) -> tuple[list, list]:
        """``fn`` for every item at once: what came back in time, and the items that did not."""
        done: dict[int, Any] = {}

        def one(i: int, x: Any) -> None:
            with contextlib.suppress(Exception):
                done[i] = fn(x)
                return
            done[i] = None

        todo = []
        with self.lock:
            for i, x in enumerate(items):
                old = self.stuck.get(repr((fn.__name__, x)))
                if old and old.is_alive():
                    continue
                t = threading.Thread(target=one, args=(i, x), daemon=True)
                self.stuck[repr((fn.__name__, x))] = t
                todo.append(t)
                t.start()
        for t in todo:
            t.join(max(0.05, until - time.monotonic()))
        done = dict(done)  # a late thread may still add to the other one
        return [done[i] for i in sorted(done) if done[i] is not None], [x for i, x in enumerate(items) if i not in done]

    def find(self, project: str, known: list[str], skip: Path, want: list[dict], rest: list[dict], match: Any) -> dict:
        """The files that fill the most of ``want``, then of ``rest``. {files: [...], slow: [folder], refused: [folder]}"""
        until = time.monotonic() + LOOK_SECONDS

        def look(folder: str) -> tuple | None:
            hit = repo_of(folder)
            return (folder, *hit) if hit else None

        def trees(top: str) -> list:
            return worktrees(top)

        folders = list(dict.fromkeys([project, *known]))
        found, slow = self._each(folders, look, until)
        mine = next((x for x in found if x[0] == project), None)
        if not mine:
            return {"files": [], "slow": slow if project in slow else [], "refused": [], "repo": False}
        rel = os.path.relpath(os.path.realpath(project), os.path.realpath(mine[1]))
        same = [x for x in found if x[2] == mine[2]]
        lists, late = self._each(sorted({x[1] for x in same}), trees, until)
        slow += late
        where = dict(b for xs in lists for b in xs)
        for x in same:
            where.setdefault(x[1], "")
        places: dict[str, tuple[str, str]] = {}
        own = os.path.realpath(skip)
        for top, branch in where.items():
            if (os.path.realpath(top) + os.sep).startswith(own + os.sep) and top != mine[1]:
                continue  # the app's own hidden checkouts
            for d in dict.fromkeys([os.path.normpath(os.path.join(top, rel)), os.path.normpath(top)]):
                places.setdefault(os.path.normcase(os.path.realpath(d)), (d, branch))
        for x in same:  # a project in a subfolder of the repo
            places.setdefault(os.path.normcase(os.path.realpath(x[0])), (x[0], where.get(x[1], "")))
        refused: list[str] = []
        mine_env = os.path.normcase(os.path.join(os.path.realpath(project), ".env"))

        def files(place: tuple) -> list[dict]:
            folder, branch = place
            out = []
            try:
                names = sorted(n for n in os.listdir(folder) if n == ".env" or n.startswith(".env."))
            except PermissionError:
                refused.append(folder)
                return []
            for n in names[:40]:
                f = os.path.join(os.path.realpath(folder), n)
                if NOT_REAL.search(n[1:].removeprefix("env")) or os.path.normcase(f) == mine_env:
                    continue
                got = names_in(f)
                if got["why"] in ("link", "kind", "gone"):
                    continue
                out.append({"file": f, "label": f"{os.path.basename(folder)}/{n}", "folder": folder, "branch": branch, "at": got["at"], "why": got["why"],
                            "has": sum(match(w, got["names"]) for w in want), "reads": sum(match(w, got["names"]) for w in [*want, *rest])})  # fmt: skip
            return out

        lists, late = self._each(list(places.values()), files, until + 2)
        rows = [r for xs in lists for r in xs]
        for r in rows:  # two folders with one name: the folder above tells them apart
            if sum(x["label"] == r["label"] for x in rows) > 1:
                r["label"] = f"{os.path.basename(os.path.dirname(r['folder']))}/{r['label']}"
        rows.sort(key=lambda r: (bool(r["why"]), -r["has"], -r["reads"], -r["at"]))
        return {"files": rows[:30], "slow": [*slow, *(p[0] for p in late)], "refused": refused, "repo": True}


# ---------------------------------------------------------------------- one app's values
class RunEnv:
    def __init__(self, runs: Any) -> None:
        self.runs = runs
        self.lock = threading.RLock()
        self.typed: dict[str, dict[str, str]] = {}  # project -> name -> value; only here, and where the person asked to keep it
        self.loaded: dict[str, bool] = {}  # project -> its kept values are in self.typed (False: the store did not answer)
        self.rev: dict[str, int] = {}  # project -> how often its typed values changed
        self.offers: dict[str, dict[str, str]] = {}  # project -> id of a listed file -> its path
        self.finder = Finder()

    @staticmethod
    def _account(path: str) -> str:
        return hashlib.sha1(path.encode()).hexdigest()[:16]

    @staticmethod
    def _service() -> str:
        return os.environ.get("LGS_RUN_SERVICE") or SERVICE

    # ---- typed values
    def values(self, path: str) -> dict[str, str]:
        with self.lock:
            if self.runs.settings(path).get("keep") and path not in self.loaded:  # asked once: a locked Keychain is not asked at every look
                try:
                    kept = json.loads(secretstore.load(self._service(), self._account(path)) or "{}")
                    self.typed[path] = {**{k: v for k, v in kept.items() if isinstance(v, str)}, **self.typed.get(path, {})}
                    self.loaded[path] = True
                except (OSError, ValueError, AttributeError):
                    self.loaded[path] = False
            return self.typed.get(path, {})

    def _store(self, path: str) -> None:
        self.rev[path] = self.rev.get(path, 0) + 1
        if not self.runs.settings(path).get("keep"):
            return
        if self.loaded.get(path) is False:
            raise EnvError(f"{self.store_name()}에 저장하지 못했습니다. 입력한 값은 앱을 끌 때까지만 씁니다.")
        got = self.typed.get(path)
        try:
            secretstore.save(self._service(), self._account(path), json.dumps(got) if got else None)
        except OSError:
            raise EnvError(f"{self.store_name()}에 저장하지 못했습니다. 입력한 값은 앱을 끌 때까지만 씁니다.") from None

    @staticmethod
    def store_name() -> str:
        return "키체인" if secretstore.keychain() else "앱 폴더의 파일"

    def _wanted(self, path: str) -> set[str]:
        return {r["name"] for r in needs(self.runs.model(path))[0]}

    def put(self, path: str, given: dict[str, str]) -> None:
        with self.lock:
            now = self.values(path)
            self.typed[path] = {**now, **given}
            self._store(path)

    def set_one(self, path: str, name: str, value: Any) -> None:
        if name not in self._wanted(path) and name not in self.values(path):  # one that was pasted
            raise EnvError("이 프로젝트가 쓰는 변수가 아닙니다.")
        value = value.strip() if isinstance(value, str) else ""
        if not value:
            raise EnvError("값이 비어 있습니다.")
        if len(value) > VALUE_MAX or "\0" in value:
            raise EnvError("값이 너무 길거나 쓸 수 없는 글자가 있습니다.")
        self.put(path, {name: value})

    def paste(self, path: str, text: Any) -> dict:
        """Several ``KEY=VALUE`` lines. A name the map does not list is taken too (``extra``): the code may make it up
        while running. Names about the machine are not (``guarded``), as with a .env."""
        if not isinstance(text, str) or len(text) > PASTE_MAX:
            raise EnvError("붙여넣은 내용이 너무 깁니다.")
        rows = needs(self.runs.model(path))[0]
        want = {r["name"] for r in rows}
        fold = {r["name"].upper(): r["name"] for r in rows if r["settings"] or os.name == "nt"}
        given, out = {}, {"taken": 0, "extra": [], "guarded": [], "unread": 0}
        for k, v in importguard.parse_dotenv(text.replace("\0", "")).items():
            k = k if k in want else fold.get(k.upper(), k)
            # a line that is no variable at all may be a piece of a secret: counted, not repeated
            if k not in want and (not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.\-]{0,60}", k) or redact.text(k) != k or not v.strip("=")) or len(v) > VALUE_MAX:
                out["unread"] += bool(v)
            elif not v:
                continue
            elif k in want:
                given[k] = v
                out["taken"] += 1
            elif runner.MACHINE.match(k):
                out["guarded"].append(k)
            else:
                given[k] = v
                out["extra"].append(k)
        if given:
            self.put(path, given)
        return out

    def drop(self, path: str, name: str) -> None:
        with self.lock:
            now = dict(self.values(path))
            now.pop(name, None)
            self.typed[path] = now
            self._store(path)

    def keep(self, path: str, on: bool) -> None:
        with self.lock:
            if on and self.loaded.get(path) is False:  # "read them again"
                self.loaded.pop(path)
                self.values(path)
                return
            now = self.values(path)
            if on:
                self.runs.change(path, keep=True)
                self.loaded[path] = True
                try:
                    self._store(path)
                except EnvError:
                    self.runs.change(path, keep=False)
                    raise
                return
            self._delete(path)
            self.typed[path] = now

    def _delete(self, path: str) -> None:
        try:
            secretstore.save(self._service(), self._account(path), None)
        except OSError:
            raise EnvError(f"{self.store_name()}에서 지우지 못했습니다. 다시 시도하세요.") from None
        self.runs.change(path, keep=False)
        self.loaded.pop(path, None)

    def wipe(self, path: str) -> None:
        """Everything typed for this project, here and in the store."""
        with self.lock:
            if self.runs.settings(path).get("keep"):
                self._delete(path)
            self.typed.pop(path, None)
            self.loaded.pop(path, None)
            self.rev[path] = self.rev.get(path, 0) + 1

    def forget(self, path: str) -> None:
        with self.lock:
            for d in (self.typed, self.loaded, self.offers):
                d.pop(path, None)

    # ---- the linked file
    def find(self, path: str) -> dict:
        rows, _ = needs(self.runs.model(path))
        want, rest = [r for r in rows if r["required"]], [r for r in rows if not r["required"]]
        app = self.runs.app
        known = [e["path"] for e in list(app.recent)]
        got = self.finder.find(path, known, app.home, want, rest, has)
        with self.lock:
            offer = self.offers[path] = {secrets.token_urlsafe(9): r["file"] for r in got["files"]}
        for fid, r in zip(offer, got["files"]):
            r["id"] = fid
            r["why"] = WHY.get(r["why"]) if r["why"] else None
            r["folder"] = _home(r["folder"])
            del r["file"]
        return {**got, "slow": [_home(x) for x in got["slow"]], "refused": [_home(x) for x in got["refused"]], "need": len(want), "reads": len(rows)}

    def link(self, path: str, fid: str) -> None:
        file = self.offers.get(path, {}).get(fid)
        if not file:
            raise EnvError("목록이 바뀌었습니다. 다시 찾아 주세요.")
        self._link(path, file)

    def pick(self, path: str) -> bool:
        """The system's own file window. The page never names a path."""
        from langgraph_swagger.app import pick_env_file

        chosen, err = pick_env_file("실행에 쓸 .env 파일을 고르세요")
        if err:
            raise EnvError(err)
        if not chosen:
            return False
        self._link(path, os.path.abspath(chosen))
        return True

    def _link(self, path: str, file: str) -> None:
        why = usable(file)
        if why:
            raise EnvError(f"이 파일은 연결할 수 없습니다. {WHY[why]}.")
        self.runs.change(path, envfile=file)

    # ---- what the page sees
    def view(self, path: str) -> dict:
        rows, made = needs(self.runs.model(path))
        s = self.runs.settings(path)
        typed = {k for k, v in self.values(path).items() if v}
        file, linked = s.get("envfile"), {"names": set(), "why": None, "at": 0.0}
        if file:
            linked = names_in(file)
        own = names_in(os.path.join(path, ".env"), follow=True)
        machine = {k for k, v in os.environ.items() if v and not k.startswith("LGS_")}
        layers = (("typed", typed), ("file", linked["names"]), ("own", own["names"]), ("env", machine))
        for r in rows:
            r["from"] = next((k for k, names in layers if has(r, names)), None)
        extra = sorted((k for k in typed if not any(has(r, {k}) for r in rows)), key=str.lower)
        order = {g: i for i, g in enumerate(("llm", "db", "api", "trace", "etc"))}
        rows.sort(key=lambda r: (order[r["group"]], r["name"].lower()))
        root = self.runs.root(path)
        texts: dict[str, list[str]] = {}
        for m in made:
            lines = texts.setdefault(m["file"], codeview.plain(root, m["file"]).splitlines())
            m["code"] = lines[m["line"] - 1].strip()[:160] if 0 < m["line"] <= len(lines) else ""
        # changes whenever another set of values may be in use: the page then looks at the addresses again
        stamp = [file, linked["at"], own["at"], sorted(typed), self.rev.get(path, 0)]
        return {"rows": rows, "extra": [{"name": k, "from": "typed", "extra": True} for k in extra], "made": made[:50], "file": {"label": _label(file), "folder": _home(os.path.dirname(file)), "at": linked["at"], "why": WHY.get(linked["why"]) if linked["why"] else None,
                          "denied": linked["why"] in ("refused", "slow")} if file else None,
                "own": own["why"] is None, "keep": bool(s.get("keep")), "lost": bool(s.get("keep")) and self.loaded.get(path) is False, "typed": len(typed),
                "store": "keychain" if secretstore.keychain() else "file", "stamp": hashlib.sha1(repr(stamp).encode()).hexdigest()[:12]}  # fmt: skip

    def spec(self, path: str) -> dict:
        """What the runner needs for the environment (it goes over stdin). Says so when the linked file is not there."""
        rows, _ = needs(self.runs.model(path))
        file = self.runs.settings(path).get("envfile")
        if file:
            why = names_in(file)["why"]
            if why:
                raise EnvError(f"연결한 .env 파일을 읽지 못했습니다. {WHY[why]}. 환경변수에서 파일을 다시 고르거나 연결을 끊으세요.")
        want = {r["name"] for r in rows}  # a name about the machine counts only while the project reads it
        return {"envfile": file, "typed_env": {k: v for k, v in self.values(path).items() if k in want or not runner.MACHINE.match(k)}, "settings": [r["name"] for r in rows if r["settings"]]}


def has(row: dict, names: set[str]) -> bool:
    """Is this variable among ``names``? Pydantic settings, and Windows, ignore upper and lower case."""
    if row["name"] in names:
        return True
    return (row["settings"] or os.name == "nt") and row["name"].upper() in {n.upper() for n in names}


def _home(folder: str) -> str:
    home = str(Path.home())
    return "~" + folder[len(home) :] if folder == home or folder.startswith(home + os.sep) else folder


def _label(file: str) -> str:
    return f"{os.path.basename(os.path.dirname(file))}/{os.path.basename(file)}"


if __name__ == "__main__":  # self-check: python -m langgraph_swagger.runenv
    import tempfile

    same = ("git@github.com:Acme/Shop.git", "https://github.com/acme/shop", "https://u:tok\x40github.com/acme/shop.git/", "ssh://git@ssh.github.com:443/acme/shop.git", "github.com:acme/shop")
    assert {repo_key(u) for u in same} == {"github.com/acme/shop"}, [repo_key(u) for u in same]
    assert repo_key("https://git.example/a/b/c.git") == "git.example/a/b/c" and repo_key("https://github.com/acme/shop2") != repo_key(same[0])
    assert repo_key("/x/../y") == repo_key("file:///y") != repo_key("C:\\y")
    reads = lambda *r: [{"file": "a.py", "line": i + 1, **x} for i, x in enumerate(r)]  # noqa: E731
    rows, made = needs({"infra": {"env": [
        {"name": "APP_LLM_KEY", "required": None, "flags": [], "read_by": reads({"name": "app-llm-key", "required": True}, {"name": "APP_LLM_KEY", "required": False, "value": '"x"'})},
        {"name": "{key}", "flags": ["dynamic"], "read_by": reads({"default": False})}, {"name": "DATABASE_URL", "required": True, "flags": [], "read_by": reads({"required": True, "via": "S.database_url"})},
        {"name": "ONLY_IN_INFRA", "flags": [], "read_by": []}, {"name": "OLD_MAP", "flags": [], "read_by": reads({"default": True})}]}})  # fmt: skip
    assert [(r["name"], r["required"], r["group"]) for r in rows] == [("app-llm-key", True, "llm"), ("APP_LLM_KEY", False, "llm"), ("DATABASE_URL", True, "db"), ("OLD_MAP", False, "etc")], rows
    assert made == [{"file": "a.py", "line": 1}] and rows[1]["value"] == '"x"'
    assert has(rows[2], {"database_url"}) and (os.name == "nt" or not has(rows[0], {"APP-LLM-KEY"})) and not has(rows[0], {"APP_LLM_KEY"})
    for n, bad in ((".env", 0), (".env.local", 0), (".env.example", 1), (".env.bak", 1), (".env.local.sample", 1), (".env.backup2", 1), (".env.old", 1), (".env.sampler", 0), (".env.copy", 1)):
        assert bool(NOT_REAL.search(n[1:].removeprefix("env"))) == bool(bad), n
    began, gate = time.monotonic(), threading.Event()
    assert [_in_time("f", gate.wait, 0.3, "slow") for _ in range(20)] == ["slow"] * 20 and time.monotonic() - began < 3  # one thread, not twenty
    gate.set()
    assert _in_time("f", lambda: "ok", 1, "slow") == "ok"
    with tempfile.TemporaryDirectory() as t:
        os.environ |= {"LGS_SECRETS_FILE": os.path.join(t, "s.json")}

        class Fake:
            s: dict = {}

            def settings(self, path: str) -> dict:
                return self.s

            def change(self, path: str, **kw: Any) -> None:
                self.s |= kw

            def model(self, path: str) -> dict:
                return {"infra": {"env": [{"name": n, "required": True, "flags": [], "read_by": reads({"required": True})} for n in ("A_KEY", "B_URL")]}}

            def root(self, path: str) -> str:
                return t

        env = RunEnv(Fake())
        for n, v in (("NOPE", "x"), ("A_KEY", " "), ("A_KEY", "a\0b"), ("A_KEY", 3)):
            try:
                env.set_one(t, n, v)
                raise AssertionError((n, v))
            except EnvError:
                pass
        env.set_one(t, "A_KEY", "planted-1")
        got = env.paste(t, "export B_URL='http://h/x' # c\nOTHER=planted-2\nEMPTY=\nPATH=/planted\nPYTHONPATH=/planted\nsk-" + "a1" * 20 + "=planted-3\nplantedtoken==\nnothing\n")
        assert got == {"taken": 1, "extra": ["OTHER"], "guarded": ["PATH", "PYTHONPATH"], "unread": 2}, got
        v = env.view(t)
        assert v["extra"] == [{"name": "OTHER", "from": "typed", "extra": True}] and env.spec(t)["typed_env"]["OTHER"] == "planted-2"
        env.set_one(t, "OTHER", "planted-4")
        env.drop(t, "OTHER")
        assert not env.view(t)["extra"]
        assert [r["from"] for r in v["rows"]] == ["typed", "typed"] and "planted" not in json.dumps(v) and not os.path.exists(os.path.join(t, "s.json"))
        env.keep(t, True)
        assert "planted-1" in Path(t, "s.json").read_text("utf-8")
        again = RunEnv(env.runs)
        assert again.values(t) == {"A_KEY": "planted-1", "B_URL": "http://h/x"}
        again.keep(t, False)
        assert "planted" not in Path(t, "s.json").read_text("utf-8") and again.values(t)["A_KEY"] == "planted-1"
        Path(t, "my.env").write_text("B_URL=http://file/\n", "utf-8")
        again.offers[t] = {"id1": os.path.join(t, "my.env")}
        again.link(t, "id1")
        again.drop(t, "B_URL")
        assert {r["name"]: r["from"] for r in again.view(t)["rows"]} == {"A_KEY": "typed", "B_URL": "file"}
        os.remove(os.path.join(t, "my.env"))
        try:
            again.spec(t)
            raise AssertionError("a file that is gone was accepted")
        except EnvError as e:
            assert "파일이 없습니다" in str(e)
        for n in ("notes.txt", ".env.example"):
            Path(t, n).write_text("A=1\n", "utf-8")
            assert usable(os.path.join(t, n)), n
    print("ok")
