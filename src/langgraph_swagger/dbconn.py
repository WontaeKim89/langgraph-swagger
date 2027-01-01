# ruff: noqa: E501
"""Infra › Storage: the connections a person opens to the project's own PostgreSQL and MongoDB databases.

* A connection is made on a click only, one per database of the map, each in a process of its own (``db_worker``).
  Nothing here connects by itself, not at start-up and not again after a connection broke.
* The address comes from the variables the code reads, by the order a run uses (``runenv``), or is typed in. The page
  gets the address, database and account; the password goes from here to the worker over stdin and nowhere else.
* Passwords, queries and rows stay in memory: no file, no log line, no error text, no command line.
* The structure of the database (tables, columns, never a value) is read after connecting and kept (``dbschema``).
* A change that waits for "적용" belongs to the page that ran it, and is undone when that page is gone.
"""

from __future__ import annotations

import base64
import contextlib
import json
import os
import platform
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

from langgraph_swagger import dbschema, importguard, runenv

KINDS = {"postgres": "PostgreSQL", "mongo": "MongoDB"}
QUIET = 15.0  # a page that has not been heard from for this long is gone
# one version each, tried out with this app. pymongo 4.18 and dnspython 2.9 need Python 3.11
OLD = sys.version_info < (3, 11)
PINS = {
    "postgres": {"psycopg": "3.3.11", "psycopg-binary": "3.3.11", "typing-extensions": "4.16.0"},
    "mongo": {"pymongo": "4.17.0" if OLD else "4.20.3", "dnspython": "2.8.0" if OLD else "2.9.2"},
}
SIZE = {"postgres": "4.5MB", "mongo": "1.4MB"}


class DbError(Exception):
    def __init__(self, text: str, code: str = "other", **more: Any) -> None:
        super().__init__(text)
        self.out = {"error": text, "code": code, **more}


# ---------------------------------------------------------------------- the drivers
def _tag() -> str:
    return f"py{sys.version_info[0]}.{sys.version_info[1]}-{sys.platform}-{platform.machine().lower()}"


def driver(home: Path, kind: str) -> str | None:
    """The folder that has the driver; "" when the app's own Python has it; None when it has to be installed first."""
    first = list(PINS[kind])[0]
    at = home / "drivers" / _tag() / f"{first}-{PINS[kind][first]}"
    if (at / "ok").is_file():
        return str(at)
    import importlib.metadata as md

    with contextlib.suppress(Exception):  # pip users may have it beside the app
        v = tuple(int(x) for x in md.version("psycopg" if kind == "postgres" else "pymongo").split(".")[:2])
        if v >= ((3, 2) if kind == "postgres" else (4, 9)) and (kind == "mongo" or any(_has(md, x) for x in ("psycopg-binary", "psycopg-c"))):
            return ""
    return None


def _has(md: Any, name: str) -> bool:
    try:
        return bool(md.version(name))
    except md.PackageNotFoundError:
        return False


def wheels(kind: str) -> list[str]:
    """The files to bring into a closed network, for this computer."""
    v, m = f"cp{sys.version_info[0]}{sys.version_info[1]}", platform.machine().lower()
    arm = m in ("arm64", "aarch64")
    if sys.platform == "darwin":
        low = sys.version_info[1]
        os_ = "macosx_11_0_arm64" if arm else f"macosx_10_{9 if low < 12 else 13 if low < 14 else 15}_x86_64"
    elif sys.platform == "win32":
        os_ = "win_arm64" if arm else "win_amd64"
    else:
        os_ = f"manylinux_…_{'aarch64' if arm else 'x86_64'}"
    out = []
    for name, ver in PINS[kind].items():
        if name == "typing-extensions" and sys.version_info >= (3, 13):
            continue
        out.append(f"{name.replace('-', '_')}-{ver}-" + (f"{v}-{v}-{os_}.whl" if name in ("psycopg-binary", "pymongo") else "py3-none-any.whl"))
    return out


def install(home: Path, kind: str) -> dict:
    """Download the driver (wheels only, fixed versions) into the app's folder, which an app update leaves alone."""
    from langgraph_swagger import update
    from langgraph_swagger.app import _uv

    first = list(PINS[kind])[0]
    base, at = home / "drivers" / _tag(), home / "drivers" / _tag() / f"{first}-{PINS[kind][first]}"
    shelf = home / "drivers" / "wheels"  # files a person brought in
    shelf.mkdir(parents=True, exist_ok=True)
    base.mkdir(parents=True, exist_ok=True)
    tmp = base / f".new-{secrets.token_hex(4)}"
    want = [f"{n}=={v}" for n, v in PINS[kind].items()]
    local = ["--no-index", "--find-links", str(shelf)] if all(any(shelf.glob(f"{n.replace('-', '_')}-{v}-*.whl")) for n, v in PINS[kind].items() if n != "typing-extensions" or sys.version_info < (3, 13)) else []
    if local and sys.version_info >= (3, 13):
        want = [w for w in want if not w.startswith("typing-extensions")]
    common = ["--target", str(tmp), "--no-deps", "--only-binary", ":all:", *local, *want]
    uv, ways = _uv(), []
    if uv:
        ways.append([uv, "pip", "install", "--quiet", "--no-config", "--python", sys.executable, *common])
    ways.append([sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", *common])
    log = ""
    env = {**os.environ, "UV_SYSTEM_CERTS": os.environ.get("UV_SYSTEM_CERTS", "1")}
    if env.get("PIP_INDEX_URL") and not env.get("UV_INDEX_URL") and not env.get("UV_DEFAULT_INDEX"):
        env["UV_INDEX_URL"] = env["PIP_INDEX_URL"]  # the company's package mirror, as install.sh does
    try:
        for cmd in ways:
            try:
                r = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=150, env=env, stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except (OSError, subprocess.TimeoutExpired) as e:
                log += f"\n{type(e).__name__}: timed out" if isinstance(e, subprocess.TimeoutExpired) else f"\n{type(e).__name__}"
                continue
            if r.returncode == 0:
                (tmp / "ok").write_text("\n".join(want), "utf-8")
                shutil.rmtree(at, ignore_errors=True)
                os.replace(tmp, at)
                return {"ok": True}
            log += "\n" + r.stderr
            shutil.rmtree(tmp, ignore_errors=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    why = update.cause(log.splitlines()) or "패키지 저장소(PyPI)에서 드라이버를 받지 못했습니다."
    raise DbError(why.split("아래 수동")[0].strip(), "driver", wheels=wheels(kind), folder=str(shelf))


# ---------------------------------------------------------------------- where to connect
def parts(url: str, kind: str) -> dict:
    """An address as the code writes it -> {host, port, db, user, password, more}. ValueError: not one of this kind."""
    url = url.strip()
    if kind == "mongo":
        if not re.match(r"mongodb(\+srv)?://", url):
            raise ValueError("scheme")
        head, _, rest = url.partition("://")
        body, _, query = rest.partition("?")
        body, _, db = body.partition("/")
        login, _, hosts = body.rpartition("@")
        user, _, pw = login.partition(":")
        if not hosts:
            raise ValueError("host")
        q = parse_qs(query)
        return {"host": hosts, "port": None, "db": unquote(db), "user": unquote(user), "password": unquote(pw), "more": {}, "query": query, "scheme": head, "tls": head.endswith("srv") or (q.get("tls") or q.get("ssl") or [""])[0] == "true"}
    if "://" not in url:  # host=... dbname=... user=...
        got = {k.lower(): (q or p).replace("\\'", "'").replace("\\\\", "\\") for k, q, p in re.findall(r"(\w+)\s*=\s*(?:'((?:[^'\\]|\\.)*)'|(\S+))", url)}
        if not {"host", "dbname", "hostaddr"} & set(got):
            raise ValueError("form")
        return {"host": got.get("host") or got.get("hostaddr") or "localhost", "port": got.get("port") or "5432", "db": got.get("dbname") or "", "user": got.get("user") or "", "password": got.get("password") or "",
                "more": {k: v for k, v in got.items() if k in KEEP}}  # fmt: skip
    if not re.match(r"(postgres|postgresql|cockroachdb)(\+\w+)?://", url):
        raise ValueError("scheme")
    head, _, rest = url.partition("://")
    # a password with "@", "/", "#" or "?" written as it is: the address starts after the last "@"
    login, _, tail = rest.rpartition("@") if "@" in rest else ("", "", rest)
    if "?" in login and "/" in login.split("?")[0]:  # that "@" was in the options
        login, tail = "", rest
    u = urlsplit("x://" + tail)
    q = {k: v[-1] for k, v in parse_qs(u.query).items()}
    user, _, pw = login.partition(":")
    more = {k: v for k, v in q.items() if k in KEEP}
    if q.get("ssl") and "sslmode" not in more:  # asyncpg's name for it
        more["sslmode"] = {"true": "require", "false": "disable"}.get(q["ssl"], q["ssl"])
    host, port = (u.netloc, None) if "," in u.netloc else (u.hostname or q.get("host") or "localhost", u.port)
    if "," in host:  # several servers: libpq takes them as two lists
        hp = [x.rpartition(":") if re.search(r":\d+$", x) else (x, "", "5432") for x in host.split(",")]
        host, port = ",".join(x[0] for x in hp), ",".join(x[2] for x in hp)
    return {"host": host, "port": str(port or q.get("port") or 5432), "db": unquote(u.path.lstrip("/")), "user": unquote(user) or q.get("user", ""), "password": unquote(pw) or q.get("password", ""), "more": more}


KEEP = {"sslmode", "sslrootcert", "sslcert", "sslkey", "sslcrl", "target_session_attrs", "channel_binding", "gssencmode"}
ROLE = (("password", r"(PASSWORD|PASSWD|PASS|PWD|PW)$"), ("port", r"PORT$"), ("user", r"(USER|USERNAME|USER_NAME|LOGIN|UID)$"), ("db", r"(DB|DATABASE|DBNAME|DB_NAME|DATABASE_NAME|NAME)$"), ("host", r"(HOST|HOSTNAME|SERVER|ADDR|ADDRESS|ENDPOINT|FQDN)$"))


def role(name: str) -> str:
    up = re.sub(r"[^A-Z0-9]", "_", name.upper())
    return next((r for r, pat in ROLE if re.search(pat, up)), "url")


def stem(name: str) -> str:
    up = re.sub(r"[^A-Z0-9]", "_", name.upper())
    for _, pat in ROLE:
        cut = re.sub(pat, "", up)
        if cut != up:
            return re.sub(r"_?(DB|DATABASE)?_?$", "", cut)
    return up


def azure_host(host: str) -> bool:
    return bool(re.search(r"\.postgres(\.cosmos)?\.(database\.)?azure\.(com|cn|us)$", host or "", re.I))


# ---------------------------------------------------------------------- Azure login
def az() -> str | None:
    """The az command: an app started from the Finder does not have Homebrew's folder on its PATH."""
    return os.environ.get("LGS_AZ") or shutil.which("az") or next((p for p in ("/opt/homebrew/bin/az", "/usr/local/bin/az", "/usr/bin/az", r"C:\Program Files\Microsoft SDKs\Azure\CLI2\wbin\az.cmd",
                                                                          r"C:\Program Files (x86)\Microsoft SDKs\Azure\CLI2\wbin\az.cmd") if os.path.isfile(p)), None)  # fmt: skip


def azure_token() -> tuple[str, str]:
    """(access token for Azure's open-source databases, the account it is for). Asked for at each connection, never kept:
    it is good for about an hour, and only the login needs it."""
    cmd = az()
    if not cmd:
        raise DbError("Azure CLI(az)를 찾지 못했습니다. 설치하고 터미널에서 az login 을 실행한 뒤 다시 연결하세요.", "azure")
    env = {**os.environ, "PATH": os.pathsep.join([os.path.dirname(cmd), os.environ.get("PATH", "")]), "AZURE_CORE_NO_COLOR": "1", "AZURE_CORE_COLLECT_TELEMETRY": "0"}
    try:
        r = subprocess.run([cmd, "account", "get-access-token", "--resource-type", "oss-rdbms", "--output", "json"], capture_output=True, text=True, errors="replace", timeout=40, env=env,
                           stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))  # fmt: skip
    except subprocess.TimeoutExpired:
        raise DbError("Azure CLI가 40초 안에 답하지 않았습니다. 터미널에서 az account show 가 되는지 확인하세요.", "azure") from None
    except OSError:
        raise DbError("Azure CLI(az)를 실행하지 못했습니다.", "azure") from None
    if r.returncode:
        low = r.stderr.lower()
        if "az login" in low or "aadsts" in low or "expired" in low or "interaction" in low:
            raise DbError("Azure 로그인이 없거나 만료되었습니다. 터미널에서 az login 을 실행한 뒤 다시 연결하세요.", "azure")
        raise DbError("Azure CLI가 토큰을 주지 않았습니다. 터미널에서 az account show 로 구독과 로그인을 확인하세요.", "azure")
    try:
        got = json.loads(r.stdout)
        token = got["accessToken"]
        until = float(got.get("expires_on") or 0) or time.mktime(time.strptime(str(got["expiresOn"])[:19], "%Y-%m-%d %H:%M:%S"))
    except (ValueError, KeyError, TypeError):
        raise DbError("Azure CLI의 답을 해석하지 못했습니다. az 를 최신 버전으로 업데이트해 보세요.", "azure") from None
    if until - time.time() < 30:
        raise DbError("Azure 토큰이 이미 만료되었습니다. 터미널에서 az login 을 실행한 뒤 다시 연결하세요.", "azure")
    who = ""
    with contextlib.suppress(Exception):  # its middle part says whose it is
        mid = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(mid + "=" * (-len(mid) % 4)))
        who = str(claims.get("upn") or claims.get("unique_name") or claims.get("preferred_username") or "")
    return token, who


# ---------------------------------------------------------------------- one connection
class Conn:
    def __init__(self, kind: str, spec: dict, name: str) -> None:
        self.kind, self.name = kind, name  # name: the variable, or "" when typed in
        self.info: dict = {}
        self.lock, self.busy = threading.Lock(), threading.Lock()
        self.waits: dict[int, dict] = {}
        self.n, self.dead = 0, False
        self.write = False
        self.wait: dict | None = None  # a change that waits: {..., "until"}, without its token
        self.page, self.seen = "", 0.0
        self.reading = threading.Lock()  # the structure is being read, beside everything else
        self.read = 0.0  # when that was last done
        self.rows: dict[str, int] = {}  # how many rows each table has, as of that reading: in memory only
        keep = ("PATH", "HOME", "USERPROFILE", "SYSTEMROOT", "TEMP", "TMP", "TMPDIR", "APPDATA", "LOCALAPPDATA", "LANG", "LC_ALL", "SSL_CERT_FILE", "SSL_CERT_DIR")
        self.proc = subprocess.Popen(  # none of PGPASSWORD, PGSERVICE, ...: libpq would use them without a word
            [sys.executable, "-I", str(Path(__file__).with_name("db_worker.py"))], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
            env={k: v for k, v in os.environ.items() if k.upper() in keep}, cwd=os.path.dirname(sys.executable), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), start_new_session=os.name != "nt",
        )  # fmt: skip
        threading.Thread(target=self._listen, daemon=True).start()
        self._say(spec)

    def _say(self, o: dict) -> None:
        with contextlib.suppress(OSError, ValueError):
            self.proc.stdin.write(json.dumps(o) + "\n")  # type: ignore[union-attr]
            self.proc.stdin.flush()  # type: ignore[union-attr]

    def _listen(self) -> None:
        with contextlib.suppress(ValueError, OSError):
            for line in self.proc.stdout:  # type: ignore[union-attr]
                got = json.loads(line)
                w = self.waits.get(got.pop("id", None))
                if w:
                    w["got"] = got
                    w["ev"].set()
        self.dead = True
        for w in list(self.waits.values()):
            w["ev"].set()

    def ask(self, op: str, seconds: float, **k: Any) -> dict:
        with self.lock:
            self.n += 1
            i, w = self.n, {"ev": threading.Event(), "got": None}
            self.waits[i] = w  # type: ignore[assignment]
            self._say({"id": i, "op": op, **k})
        if self.dead:
            w["ev"].set()  # type: ignore[attr-defined]
        came = w["ev"].wait(seconds)  # type: ignore[attr-defined]
        self.waits.pop(i, None)
        got: dict | None = w["got"]  # type: ignore[assignment]
        if op == "schema":  # beside the other requests: what these say about the connection is not its business
            return {k: v for k, v in got.items() if k not in ("wait", "write")} if got else {"error": "DB와 연결이 끊겼습니다." if came else "제한 시간 안에 끝나지 않았습니다.", "code": "lost" if came else "time"}
        if got is None:  # it hangs, or it ended: the process goes, and the server drops what was not committed
            self.close()
            if op == "apply":
                from langgraph_swagger.db_worker import UNKNOWN

                return {"error": UNKNOWN, "code": "unknown", "gone": True}
            return {"error": "DB가 응답하지 않아 연결을 끊었습니다. 다시 연결하세요." if not came else "DB와 연결이 끊겼습니다. 다시 연결하세요.", "code": "lost", "gone": True}
        self.write = bool(got.pop("write", False))
        wait = got.pop("wait", None)
        self.wait = {**{x: y for x, y in wait.items() if x not in ("token", "left")}, "until": time.monotonic() + wait["left"]} if wait else None
        if got.get("code") in ("lost", "unknown") and (got["code"] == "lost" or self.kind == "postgres"):
            self.close()
            got["gone"] = True
        return got

    def view(self) -> dict:
        w = self.wait
        left = w and w["until"] - time.monotonic()
        return {"kind": self.kind, "name": self.name, **self.info, "key": self.key, "reading": self.reading.locked(), "write": self.write, "wait": {**{k: v for k, v in w.items() if k != "until"}, "left": round(left, 1), "page": self.page} if w and left and left > 0 else None}

    @property
    def key(self) -> str:
        return dbschema.key(self.kind, self.info.get("host", ""), self.info.get("port"), self.info.get("db", ""))

    def close(self) -> None:
        self.dead = True
        self.wait = None
        with contextlib.suppress(OSError, ValueError):
            self.proc.stdin.close()  # type: ignore[union-attr]  # it cancels, rolls back and ends

        def end() -> None:
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()

        threading.Thread(target=end).start()  # not a daemon: the app does not end before this has


# ---------------------------------------------------------------------- the app's side
class DB:
    def __init__(self, app: Any) -> None:
        self.app = app
        self.token = secrets.token_urlsafe(24)  # only in the map page this app serves; every /api/db/* request needs it
        self.conns: dict[tuple[str, str], Conn] = {}
        self.lock = threading.Lock()
        self.fitting = threading.Lock()
        self.watching: threading.Thread | None = None

    # ---- the variables
    def values(self, path: str) -> list[tuple[str, dict[str, str]]]:
        """[(where from, {name: value})] in the order a run uses them. Read now, not kept."""
        env, out = self.app.runs.env, []
        out.append(("typed", {k: v for k, v in env.values(path).items() if v}))
        file = self.app.runs.settings(path).get("envfile")
        for src, f, follow in (("file", file, False), ("own", os.path.join(path, ".env"), True)):
            got: dict[str, str] = {}
            if f:
                got = runenv._in_time("db:" + f, lambda f=f, follow=follow: importguard.parse_dotenv(importguard.read_env_file(f, follow), over=True), runenv.READ_SECONDS, {})
            out.append((src, {k: v for k, v in got.items() if v}))
        out.append(("env", {k: v for k, v in os.environ.items() if v and not k.startswith("LGS_")}))
        return out

    def store(self, path: str, sid: str) -> dict:
        model = self.app.runs.model(path)
        s = next((s for s in (model.get("data") or {}).get("stores") or [] if s["id"] == sid), None)
        if not s or s.get("kind") not in KINDS:
            raise DbError("이 저장소에는 연결할 수 없습니다. PostgreSQL과 MongoDB만 연결합니다.", "kind")
        return {**s, "rows": runenv.needs(model)[0]}

    def ways(self, path: str, s: dict) -> list[dict]:
        """How the code connects to this database, one entry for each address: {name, from, host, ..., password}."""
        layers, rows = self.values(path), {r["name"]: r for r in s["rows"]}

        def val(name: str) -> tuple[str, str]:
            row = rows.get(name) or {"name": name, "settings": False}
            for src, got in layers:
                if name in got:
                    return got[name], src
                if row["settings"] or os.name == "nt":
                    for k, v in got.items():
                        if k.upper() == name.upper():
                            return v, src
            return "", ""

        out: list[dict] = []
        seen: set[str] = set()
        for c in s.get("conn") or []:
            names = [n for n in c.get("env") or [] if n not in seen]
            seen |= set(names)
            loose: dict[str, tuple[str, str, str]] = {}
            for n in names:
                v, src = val(n)
                if role(n) == "url" or "://" in v or " " in v and "=" in v:
                    out.append(self._url(n, v, src, s["kind"]))
                else:
                    loose[role(n)] = (n, v, src)
            if "host" in loose or loose and not any(role(n) == "url" for n in names):
                base = stem((loose.get("host") or next(iter(loose.values())))[0])
                for n in rows:  # the map leaves the names of secrets out of the connection: found by their first part
                    if role(n) in ("password", "user", "db", "port", "host") and stem(n) == base and role(n) not in loose:
                        loose[role(n)] = (n, *val(n))
                n, host, src = loose.get("host", ("", "", ""))
                got = {k: loose.get(k, ("", "", ""))[1] for k in ("port", "db", "user", "password")}
                if not host:
                    first = next(iter(loose.values()))
                    out.append({"name": n or first[0], "from": "", "why": "값을 찾지 못했습니다."})
                else:
                    more: dict = {"query": "", "scheme": "mongodb", "tls": False} if s["kind"] == "mongo" else {}
                    out.append({"name": n, "names": [x[0] for x in loose.values()], "from": src, "host": host, "more": {}, **got, "port": got["port"] or ("" if s["kind"] == "mongo" else "5432"), **more})
        uniq = {w["name"]: w for w in out[::-1]}
        return [w for w in list(uniq.values())[::-1]]

    @staticmethod
    def _url(name: str, v: str, src: str, kind: str) -> dict:
        if not v:
            return {"name": name, "from": "", "why": "값을 찾지 못했습니다."}
        try:
            return {"name": name, "from": src, **parts(v, kind)}
        except ValueError:
            return {"name": name, "from": src, "why": f"{KINDS[kind]} 접속 주소가 아닙니다."}

    def look(self, path: str, sid: str) -> dict:
        s = self.store(path, sid)
        ways = [{"name": w["name"], "from": w["from"], "why": w.get("why")} | ({} if w.get("why") else {"names": w.get("names"), "host": w["host"], "port": w["port"], "db": w["db"], "user": w["user"], "pw": bool(w["password"]), "azure": azure_host(w["host"])}) for w in self.ways(path, s)]
        file = self.app.runs.settings(path).get("envfile")
        d = driver(self.app.home, s["kind"])
        return {"ways": ways, "file": runenv._label(file) if file else "", "driver": d is not None, "size": SIZE[s["kind"]], "pins": [f"{n} {v}" for n, v in PINS[s["kind"]].items()], "wheels": wheels(s["kind"]) if d is None else [], "folder": str(self.app.home / "drivers" / "wheels")}

    # ---- open and close
    def connect(self, path: str, sid: str, b: dict) -> dict:
        s = self.store(path, sid)
        kind = s["kind"]
        text = lambda k: str(b.get(k) or "").strip()  # noqa: E731
        if b.get("mode") == "own":
            if not text("host"):
                raise DbError("접속할 주소를 입력해 주세요.", "field", field="host")
            w = {"name": "", "host": text("host"), "port": text("port"), "db": text("db"), "user": text("user"), "password": str(b.get("password") or ""), "more": {}, "scheme": "mongodb", "query": "", "tls": False}
            if "://" in w["host"]:  # a whole address: its parts fill what was left empty
                try:
                    p = parts(w["host"], kind)
                except ValueError:
                    raise DbError(f"{KINDS[kind]} 주소가 아닙니다. 서버 주소만 입력해 주세요. 예: db.example.com", "field", field="host") from None
                w = {**w, **p, **{k: w[k] or p[k] for k in ("db", "user", "password")}}
            elif not re.fullmatch(r"[\w.\-:\[\],%]+|/[\w.\-/]+", w["host"]):
                raise DbError("주소에 쓸 수 없는 글자가 있습니다. 예: db.example.com", "field", field="host")
            if w["port"] and not re.fullmatch(r"\d{1,5}(,\d{1,5})*", str(w["port"])):
                raise DbError("포트는 숫자로 입력해 주세요.", "field", field="port")
        else:
            w = next((x for x in self.ways(path, s) if x["name"] == b.get("name")), None)
            if not w:
                raise DbError("환경 변수를 다시 골라 주세요.", "field", field="name")
            if w.get("why"):
                raise DbError(f"{w['name']}: {w['why']} 직접 입력으로 연결할 수 있습니다.", "field", field="name")
            w = {**w, "db": w["db"] or text("db"), "user": w["user"] or text("user"), "password": w["password"] or str(b.get("password") or "")}
        if not w["db"]:
            raise DbError("DB 이름을 입력해 주세요.", "field", field="db")
        azure = kind == "postgres" and b.get("auth") == "azure"
        folder = driver(self.app.home, kind)
        if folder is None:
            raise DbError("드라이버를 먼저 설치해야 합니다.", "driver")
        if azure:
            w["password"], who = azure_token()
            w["user"] = w["user"] or who
            if not w["user"]:
                raise DbError("DB에 등록된 Azure 계정 이름을 입력해 주세요. 예: name@example.com", "field", field="user")
        tls = text("tls")
        if kind == "postgres":
            conn: dict = {"host": w["host"].strip("[]"), "port": w["port"] or "5432", "dbname": w["db"], "user": w["user"], "password": w["password"], **w["more"]}
            if tls == "on" or azure and w["more"].get("sslmode") not in ("verify-ca", "verify-full"):
                conn["sslmode"] = "require"  # a token is never sent over an open connection
        else:
            hosts = w["host"] + (f":{w['port']}" if w["port"] and w["scheme"] == "mongodb" and ":" not in w["host"] else "")
            conn = {"uri": f"{w['scheme']}://{hosts}/" + (f"?{w['query']}" if w["query"] else ""), "db": w["db"], "username": w["user"], "password": w["password"]}
            if w["user"] and "authsource" not in w["query"].lower():
                conn["authSource"] = "admin" if b.get("mode") == "own" or not w["db"] or w["db"] == text("db") else w["db"]  # an address with a database logs in there
            if tls == "on":
                conn["tls"] = True
        self.drop(path, sid)
        c = Conn(kind, {"kind": kind, "drivers": folder, "conn": conn, "azure": azure, "secrets": [w["password"]]}, w["name"])
        got = c.ask("connect", 25)
        from langgraph_swagger.app import applog

        applog(f"db: connect {kind}: {got.get('code') or 'ok'}")  # never an address, an account or what the server said
        if got.get("error"):
            c.close()
            got.pop("gone", None)
            if got["code"] == "lost":
                got = {"error": "제한 시간 안에 응답이 없습니다. 주소와 포트, 방화벽이나 VPN을 확인하세요.", "code": "timeout"}
            return got
        c.info = {**got, "host": w["host"], "port": w["port"] or got.get("port"), "azure": azure}
        if self.app.current != path:  # the project was left meanwhile
            c.close()
            raise DbError("프로젝트를 옮겨 연결을 취소했습니다.", "gone")
        with self.lock:
            old = self.conns.pop((path, sid), None)
            self.conns[path, sid] = c
            if not self.watching:
                self.watching = threading.Thread(target=self._watch, daemon=True)
                self.watching.start()
        if old:
            old.close()
        return {"conn": c.view()}

    def drop(self, path: str, sid: str | None = None) -> None:
        with self.lock:
            gone = [self.conns.pop(k) for k in list(self.conns) if k[0] == path and sid in (None, k[1])]
        for c in gone:
            c.close()

    def close(self) -> None:
        with self.lock:
            gone, self.conns = list(self.conns.values()), {}
        for c in gone:
            c.close()
        for c in gone:
            with contextlib.suppress(subprocess.TimeoutExpired):
                c.proc.wait(6)

    def _watch(self) -> None:
        """Ends what nobody looks at: a waiting change whose page is gone, and connections of a project that was left."""
        while True:
            time.sleep(1)
            for k, c in list(self.conns.items()):
                if self.app.current != k[0]:
                    self.drop(*k)
                elif c.wait and time.monotonic() - c.seen > QUIET and c.busy.acquire(blocking=False):
                    try:
                        c.ask("undo", 8)
                    finally:
                        c.busy.release()

    # ---- the structure of a database: read after connecting, kept until the next reading
    def saved(self, path: str) -> dict:
        """{storage: [its databases, the newest first]}"""
        out: dict[str, list] = {}
        for r in dbschema.load(self.app.home, path):
            for sid in r.pop("sids"):
                out.setdefault(sid, []).append(r)
        return out

    def fetch(self, path: str, sid: str, c: Conn) -> dict:
        from langgraph_swagger.app import applog

        t0 = time.monotonic()
        with c.reading:
            if c.read > t0:  # another page asked at the same time, or this one before it was loaded again
                r = next((r for r in self.saved(path).get(sid, []) if r["key"] == c.key), None)
                if r:
                    return {"rec": r, "rows": c.rows}
            got = c.ask("schema", 45)
            applog(f"db: schema {c.kind}: {got.get('code') or 'ok'}")
            if got.get("error"):
                return {"error": "10초 안에 끝나지 않아 중지했습니다." if got["code"] == "time" else got["error"], "code": got["code"]}
            c.rows = {f"{t['schema']}.{t['name']}": t["rows"] for t in got["tables"] if t["rows"] is not None}
            with self.app.lock:
                if c.dead or not any(e["path"] == path for e in self.app.recent):  # removed from the app meanwhile: nothing of it is written
                    return {"error": "연결이 끊겨 저장하지 않았습니다.", "code": "lost"}
                try:
                    r = dbschema.save(self.app.home, path, sid, {**c.info, "kind": c.kind}, got)
                except OSError:
                    return {"error": "이 컴퓨터에 저장하지 못했습니다. 디스크 공간과 폴더 권한을 확인하세요.", "code": "disk"}
            r.pop("sids")
            c.read = time.monotonic()
            return {"rec": r, "rows": c.rows}

    # ---- HTTP: every /api/db/* request is a POST (app.py checked Host and Origin)
    def route(self, name: str, path: str, token: str, b: dict) -> tuple[dict, int]:
        if not secrets.compare_digest(token.encode("utf-8", "replace"), self.token.encode()):
            return {"error": "이 앱의 지도 화면에서만 쓸 수 있습니다."}, 403
        from langgraph_swagger.runs import RunError

        try:
            return self._route(name, path, b), 200
        except DbError as e:
            return e.out, 200
        except RunError as e:
            return {"error": str(e), "code": "other"}, 200
        except Exception as e:  # its kind only: the text may hold a value
            return {"error": f"예상하지 못한 오류로 실행하지 못했습니다 ({type(e).__name__}).", "code": "other"}, 200

    def _route(self, name: str, path: str, b: dict) -> dict:
        sid, page = str(b.get("sid") or ""), str(b.get("page") or "")[:40]
        if name == "state":
            for k, c in list(self.conns.items()):
                if c.dead:
                    self.conns.pop(k, None)
            return {"conns": {k[1]: c.view() for k, c in list(self.conns.items()) if k[0] == path}}
        if name == "leave":  # the page closes: what it had open and unanswered is undone
            for k, c in list(self.conns.items()):
                if k[0] == path and c.page == page and c.wait:
                    c.ask("undo", 8)
            return {"ok": True}
        if name == "look":
            return self.look(path, sid)
        if name == "saved":
            return {"saved": self.saved(path), "rows": {k[1]: c.rows for k, c in list(self.conns.items()) if k[0] == path and c.rows}}
        if name == "unsave":
            dbschema.drop(self.app.home, path, str(b.get("key") or ""))
            return {"ok": True}
        if name == "driver":
            with self.fitting:
                kind = self.store(path, sid)["kind"]
                return {"ok": True} if driver(self.app.home, kind) is not None else install(self.app.home, kind)
        if name == "connect":
            return self.connect(path, sid, b)
        if name == "disconnect":
            self.drop(path, sid)
            return {"ok": True}
        c = self.conns.get((path, sid))
        if not c or c.dead:
            self.conns.pop((path, sid), None)
            return {"error": "DB와 연결이 끊겼습니다. 다시 연결하세요.", "code": "lost", "gone": True}
        if name == "ping":
            if page == c.page:
                c.seen = time.monotonic()
            return {"conn": c.view()}
        if name == "stop":
            c._say({"op": "stop"})
            return {"ok": True}
        if name == "schema":
            return self.fetch(path, sid, c)
        if name not in ("meta", "data", "query", "write", "apply", "undo"):
            return {"error": "no such route", "code": "other"}
        if not c.busy.acquire(timeout=20 if name in ("meta", "undo", "write") else 0.05):
            return {"error": "이 DB에서 다른 작업이 실행 중입니다. 끝난 뒤에 다시 하세요.", "code": "busy"}
        try:
            if name == "meta":
                got = c.ask("meta", 20, names=[str(x)[:200] for x in b.get("names") or []][:3000])
            elif name == "data":
                got = c.ask("data", 20, schema=str(b.get("schema") or ""), name=str(b.get("name") or ""), after=b.get("after") if isinstance(b.get("after"), list) else None, page=int(b.get("at") or 0))
            elif name == "query":
                c.page, c.seen = page, time.monotonic()
                got = c.ask("query", 20, text=str(b.get("text") or ""))
            elif name == "write":
                got = c.ask("write", 10, on=b.get("on") is True)
            elif name == "apply":
                got = c.ask("apply", 75, token=str(b.get("token") or ""), sure=str(b.get("sure") or ""))
            else:
                got = c.ask("undo", 10)
        finally:
            c.busy.release()
        return {**got, "conn": None if c.dead else c.view()}


def _demo() -> None:  # self-check: python -m langgraph_swagger.dbconn
    p = parts("postgresql+asyncpg://trip:p%40ss@db.example:6432/trip?ssl=require&options=-c%20x", "postgres")
    assert (p["host"], p["port"], p["db"], p["user"], p["password"], p["more"]) == ("db.example", "6432", "trip", "trip", "p@ss", {"sslmode": "require"}), p
    p = parts("postgres://u:a@b/c#d@h/x", "postgres")
    assert (p["host"], p["password"], p["db"], p["port"]) == ("h", "a@b/c#d", "x", "5432"), p
    p = parts("host=h1 port=1 dbname='my db' user=u password='it\\'s'", "postgres")
    assert (p["host"], p["db"], p["password"]) == ("h1", "my db", "it's"), p
    p = parts("postgresql://u@a:1,b/x", "postgres")
    assert (p["host"], p["port"]) == ("a,b", "1,5432"), p
    p = parts("mongodb+srv://u:p%2F@c.example/trip?retryWrites=true", "mongo")
    assert (p["host"], p["db"], p["password"], p["scheme"], p["tls"]) == ("c.example", "trip", "p/", "mongodb+srv", True), p
    for bad, kind in (("https://x.example.com", "postgres"), ("mysql://a/b", "postgres"), ("postgres://a/b", "mongo"), ("hello", "postgres")):
        try:
            parts(bad, kind)
            raise AssertionError(bad)
        except ValueError:
            pass
    assert [role(n) for n in ("PGHOST", "DB_PASSWORD", "TRIP_DB_URL", "POSTGRES_DB", "db-user", "PGPORT", "MONGO_URI")] == ["host", "password", "url", "db", "user", "port", "url"]
    assert stem("DB_HOST") == stem("DB_PASSWORD") == stem("DB_NAME") and stem("PGHOST") == stem("PGPASSWORD") == "PG" and stem("TRIP_HOST") != stem("LOG_HOST")
    assert azure_host("x.postgres.database.azure.com") and not azure_host("postgres.example.com")
    assert all(w.endswith(".whl") for k in PINS for w in wheels(k))
    c = Conn("postgres", {"kind": "postgres", "drivers": "", "conn": {"host": "127.0.0.1", "port": "1", "dbname": "x", "user": "x", "password": "x"}, "secrets": ["x"]}, "")
    got = c.ask("connect", 25)  # the process starts, answers, and ends with its input (no driver here, or no server)
    assert got.get("error") and got["code"] != "lost", got
    c.close()
    assert c.proc.wait(8) is not None
    print("dbconn ok")


if __name__ == "__main__":
    _demo()
