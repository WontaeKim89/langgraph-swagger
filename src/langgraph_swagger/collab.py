# ruff: noqa: E501
"""Map comments, mentions and chat -> issue, for ``lgs app``.

The shared data lives in the repo's own code host (Discussions category "Map comments",
or Issues + ``lgs:comment``); this module keeps a local cache of it, decides who may do
what (from the user's repo role), and runs every write on a user's button press only.
All code-host calls go through ``codehost`` (one backend now: GitHub / GHES).

Local files (app folder ``collab/``): ``settings.json`` (connected login per host, alert
choices, public repos already confirmed) and ``repos/<id>.json`` (the last sync). The token
is in the Keychain. Nothing here is ever given to the AI chat engine.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from langgraph_swagger import codehost
from langgraph_swagger.codehost import GitHub, HostError, Remote, role_at_least

SYNC_FRONT = float(os.environ.get("LGS_COLLAB_SYNC", "60"))  # app in front: every 60 s
SYNC_BACK = 300.0  # app in the back: every 5 minutes (when allowed)
DEFAULT_OPTIONS = {
    "issue_min": "TRIAGE",
    "image_attach": True,
    "ai_chat": "allow",
    "storage": "discussions",
}
OPTIONS_FILE = ".github/langgraph-swagger.yml"  # team options: one file in the repo, changed by PR
OPT_KEYS = {  # file key -> (option, {file value: option value})
    "issue_from_chat": ("issue_min", {"read": "READ", "triage": "TRIAGE", "write": "WRITE", "off": "OFF"}),
    "image_attach": ("image_attach", {"on": True, "off": False}),
    "ai_chat": ("ai_chat", {"allow": "allow", "no_source": "no_source", "deny": "deny"}),
    "comments": ("storage", {"discussions": "discussions", "issues": "issues"}),
}
QUEUE_OK = {"comment", "reply", "resolve", "reopen", "outdated", "edit"}  # offline: sent later, in order
NOTIFY_DEFAULT = {"mention": True, "reply": True, "issue": True, "macos": False, "quiet": ""}
HEADER_RE = re.compile(r"^\*\*지도 의견\*\*[^\n]*\n+")
DELETED = "_(삭제된 의견)_"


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


def human_line(a: dict) -> str:
    """The first line of a post, for people reading it on GitHub's web."""
    where = {"node": a.get("node"), "edge": " → ".join(a.get("edge") or []),
             "item": a.get("item", {}).get("name"), "region": f"영역 · 노드 {len(a.get('nodes') or [])}개",
             "view": a.get("view_name")}.get(a.get("kind"), "") or ""  # fmt: skip
    link = "lgs://open?" + "&".join(f"{k}={v}" for k, v in (
        ("repo", a.get("repo", "")), ("sha", a.get("sha", "")), ("ref", (a.get("ref") or "").replace("#", "%23"))))  # fmt: skip
    bits = [f"**지도 의견** · {where} ({a.get('graph', '')})", f"커밋 {a.get('sha', '')}"]
    if a.get("code"):
        bits.append(a["code"])
    return (
        " · ".join(bits) + f" · 앱에서 열기 `{link}`"
    )  # GitHub drops non-http links: copyable text


def compose(anchor: dict, text: str) -> str:
    return f"{human_line(anchor)}\n\n{text.strip()}\n\n<!-- lgs:anchor {json.dumps(anchor, ensure_ascii=False)} -->"


def strip_header(body: str) -> str:
    return HEADER_RE.sub("", body or "", count=1)


def parse_options(text: str | None) -> dict:
    """The team options file (flat ``key: value`` YAML) over the defaults; unknown values are ignored."""
    out = dict(DEFAULT_OPTIONS)
    for line in (text or "").splitlines():
        m = re.match(r"^\s*([a-z_]+)\s*:\s*([A-Za-z_]+)", line.split("#", 1)[0])
        if m and m[1] in OPT_KEYS and m[2].lower() in OPT_KEYS[m[1]][1]:
            out[OPT_KEYS[m[1]][0]] = OPT_KEYS[m[1]][1][m[2].lower()]
    return out


def options_text(o: dict) -> str:
    back = {k: {v: f for f, v in vals.items()} for k, (_, vals) in ((k, v) for k, v in OPT_KEYS.items())}
    inv = {opt: (key, back[key]) for key, (opt, _) in OPT_KEYS.items()}
    lines = ["# LangGraph Swagger team options (the app's 설정 › 권한 › 팀 옵션 changes this file by PR)",
             "# issue_from_chat: read | triage | write | off · image_attach: on | off",
             "# ai_chat: allow | no_source | deny · comments: discussions | issues"]  # fmt: skip
    for opt, (key, vals) in inv.items():
        lines.append(f"{key}: {vals.get(o.get(opt, DEFAULT_OPTIONS[opt]))}")
    return "\n".join(lines) + "\n"


def mentions(text: str) -> set[str]:
    return {m.lower() for m in re.findall(r"(?<![\w/])@([A-Za-z0-9][\w-]{0,38})", text or "")}


class Collab:
    def __init__(self, home: Path, gh_path) -> None:
        self.dir = home / "collab"
        self.gh_path = gh_path  # callable: where gh is (or None)
        self.lock = threading.RLock()
        self.settings: dict = _read(self.dir / "settings.json", {})
        self.clients: dict[str, GitHub] = {}  # "host/owner/repo" -> client (keeps ETags)
        self.syncing: dict[str, threading.Thread] = {}
        self.cache: dict[str, dict] = {}
        self.ver = 0
        self.login_job: dict = {}
        self.again: set[str] = set()

    # ---- files
    def save_settings(self) -> None:
        _write(self.dir / "settings.json", self.settings)

    def _cfile(self, key: str) -> Path:
        return self.dir / "repos" / (hashlib.sha1(key.encode()).hexdigest()[:16] + ".json")

    def _cached(self, key: str) -> dict:
        if key not in self.cache:
            self.cache[key] = _read(self._cfile(key), {})
        return self.cache[key]

    def _store(self, key: str, data: dict) -> None:
        self.cache[key] = data
        _write(self._cfile(key), data)
        self.ver += 1

    def _wipe(self, key: str) -> None:
        self.cache.pop(key, None)
        try:
            self._cfile(key).unlink()
        except OSError:
            pass
        self.ver += 1

    # ---- connection
    def host_conf(self, host: str) -> dict:
        return self.settings.setdefault("hosts", {}).get(host) or {}

    def token(self, host: str) -> str | None:
        return codehost.keychain_get(host) if self.host_conf(host).get("login") else None

    def client(self, remote: Remote) -> GitHub | None:
        key = f"{remote.host}/{remote.slug}"
        tok = self.token(remote.host)
        if not tok:
            self.clients.pop(key, None)
            return None
        c = self.clients.get(key)
        if not c or c.token != tok:
            c = self.clients[key] = GitHub(remote, tok)
        return c

    def connect(self, remote: Remote, method: str, user: str | None = None) -> dict:
        """``gh``: reuse the gh login for this host (named with --hostname). The token
        is copied to the Keychain and checked against the repo before it counts."""
        gh = self.gh_path()
        tok = codehost.gh_token(remote.host, gh, user)
        if not tok:
            return {
                "error": f"{remote.host} 에 로그인된 gh 가 없습니다. 기기 코드 로그인을 사용하세요."
            }
        try:
            info = GitHub(remote, tok).repo_info()
        except HostError as e:
            return {"error": str(e)}
        if not codehost.keychain_set(remote.host, tok):
            return {"error": "토큰을 저장하지 못했습니다."}
        with self.lock:
            self.settings.setdefault("hosts", {})[remote.host] = {
                "login": info["viewer"], "name": info["viewer_name"], "method": method,
                "at": time.strftime("%Y-%m-%dT%H:%M:%S")}  # fmt: skip
            self.save_settings()
            self.ver += 1
        self.sync(remote, force=True)
        return {"ok": True, "login": info["viewer"]}

    def disconnect(self, host: str) -> dict:
        codehost.keychain_delete(host)
        with self.lock:
            self.settings.get("hosts", {}).pop(host, None)
            self.save_settings()
            for k in [k for k in self.clients if k.startswith(host + "/")]:
                self.clients.pop(k)
            for f in (self.dir / "repos").glob("*.json"):  # the cache of every repo on that host
                if _read(f, {}).get("host") == host:
                    f.unlink(missing_ok=True)
            self.cache.clear()
            self.ver += 1
        return {"ok": True}

    def device_login(self, host: str) -> dict:
        """gh's own device-code login (a code to type at https://<host>/login/device)."""
        gh = self.gh_path()
        if not gh:
            return {"error": "GitHub CLI(gh) 가 필요합니다. 설치한 뒤 다시 시도하세요."}
        j = self.login_job
        if j.get("proc") and j["proc"].poll() is None:
            return {"ok": True}
        env = {**os.environ, "GH_BROWSER": "true", "BROWSER": "true", "GH_PROMPT_DISABLED": "1"}
        p = subprocess.Popen([gh, "auth", "login", "--web", "--git-protocol", "https", "--hostname", host],
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                             text=True, env=env, start_new_session=True)  # fmt: skip
        self.login_job = {
            "proc": p,
            "host": host,
            "code": None,
            "out": "",
            "done": False,
            "ok": False,
        }

        def pump() -> None:
            for line in p.stdout:
                self.login_job["out"] += line
                m = re.search(r"one-time code:\s*([A-Z0-9]{4}-[A-Z0-9]{4})", line)
                if m:
                    self.login_job["code"] = m[1]
                    self.ver += 1
            self.login_job.update(done=True, ok=p.wait() == 0)
            self.ver += 1

        threading.Thread(target=pump, daemon=True).start()
        return {"ok": True}

    def login_state(self) -> dict:
        j = self.login_job
        return {k: j.get(k) for k in ("host", "code", "done", "ok")} if j else {}

    # ---- sync
    def sync(self, remote: Remote, force: bool = False, front: bool = True) -> None:
        key = f"{remote.host}/{remote.slug}"
        t = self.syncing.get(key)
        if t and t.is_alive():
            if force:  # a write landed while a sync ran: fetch again right after it
                self.again.add(key)
            return
        data = self._cached(key)
        age = time.time() - (data.get("synced") or 0)
        if not force and age < (SYNC_FRONT if front else SYNC_BACK):
            return
        if not front and not force and not self.settings.get("sync_back", True):
            return
        c = self.client(remote)
        if not c:
            return
        th = threading.Thread(target=self._sync, args=(remote, c, key), daemon=True)
        self.syncing[key] = th
        th.start()

    def _sync(self, remote: Remote, c: GitHub, key: str) -> None:
        old = self._cached(key)
        try:
            info = c.repo_info()
            # every sync, but conditional (ETag): an unchanged file costs nothing against the rate limit
            opts = parse_options(c.read_file(OPTIONS_FILE, info["default_branch"]))
            hist = c.file_history(OPTIONS_FILE, info["default_branch"])
            if opts["storage"] == "issues":  # the team chose Issues even where Discussions is set up
                info["mode"] = "issues"
            threads = c.threads(info["mode"])
            notifs = c.notifications()
            linked = sorted({n for t in threads for n in t["issues"]})
            issues = c.issue_states(linked)
            fresh = old.get("people_at", 0) > time.time() - 3600  # mentionable people: hourly
            people = old["people"] if fresh else c.mentionable()
            members = old.get("members") if fresh and "members" in old else (
                c.collaborators() if role_at_least(info["role"], "WRITE") else None)  # fmt: skip
            me = info["viewer"].lower()
            for t in threads:
                t["me"] = any(me in mentions(p["body"]) for p in [t, *t["replies"]])
            data = {"host": remote.host, "slug": remote.slug, "info": info, "threads": threads,
                    "notifs": notifs, "issues": {str(k): v for k, v in issues.items()},
                    "people": people, "people_at": old["people_at"] if fresh else time.time(),
                    "members": members, "options": opts, "options_history": hist,
                    "synced": time.time(), "error": None, "rate": c.rate}  # fmt: skip
            _mock(data)
            self._alert(old, data)
            self._store(key, data)
            self._flush(remote, key, data)
        except HostError as e:
            if e.status in (404,):  # access lost (or repo gone): drop what we cached of it
                self._wipe(key)
                self._store(
                    key,
                    {
                        "host": remote.host,
                        "slug": remote.slug,
                        "error": str(e),
                        "synced": time.time(),
                    },
                )
            else:  # status 0 = no answer (offline, closed network): keep the cache, say so
                self._store(key, {**old, "error": str(e), "offline": e.status == 0, "synced": time.time()})
        if key in self.again:
            self.again.discard(key)
            self._sync(remote, c, key)

    def _alert(self, old: dict, new: dict) -> None:
        """A macOS notification for new unread items, when the user turned it on."""
        n = {**NOTIFY_DEFAULT, **self.settings.get("notify", {})}
        if sys.platform != "darwin" or not n["macos"] or not old.get("synced") or _quiet(n["quiet"]):
            return  # macOS notification centre only
        seen = {x["id"] for x in old.get("notifs") or [] if x["unread"]}
        fresh = [x for x in new["notifs"] if x["unread"] and x["id"] not in seen and wanted(x, n)]
        if fresh:
            msg = f"{fresh[0]['title']}" + (f" 외 {len(fresh) - 1}건" if len(fresh) > 1 else "")
            subprocess.run(["osascript", "-e", f"display notification {json.dumps(msg)} with title \"LangGraph Swagger\""],
                           capture_output=True, timeout=5)  # fmt: skip

    # ---- what the screens see
    def state(self, remote: Remote | None, front: bool = True, nav: bool = False) -> dict:
        if not remote:
            return {"remote": None, "reason": "GitHub 원격(origin)이 없는 레포입니다."}
        why = codehost.unsupported(remote)
        hc = self.host_conf(remote.host)
        gh = self.gh_path()
        base = {"remote": {"host": remote.host, "slug": remote.slug, "web": remote.web},
                "reason": why, "login": hc.get("login"), "method": hc.get("method"),
                "gh": {"installed": bool(gh), "accounts": codehost.gh_accounts(remote.host, gh) if not hc else []},
                "notify": {**NOTIFY_DEFAULT, **self.settings.get("notify", {})},
                "sync_back": self.settings.get("sync_back", True),
                "public_ok": remote.slug in self.settings.get("public_ok", []),
                "options": DEFAULT_OPTIONS, "ver": self.ver, "login_job": self.login_state()}  # fmt: skip
        if why or not hc.get("login"):
            return base
        key = f"{remote.host}/{remote.slug}"
        self.sync(
            remote,
            force=nav and time.time() - (self._cached(key).get("synced") or 0) > 15,
            front=front,
        )
        d = self._cached(key)
        k = self.syncing.get(key)
        q = _read(self.dir / "queue.json", {})
        return {**base, **{x: d.get(x) for x in ("info", "threads", "notifs", "issues", "people", "error", "rate", "synced",
                                                  "members", "options_history", "offline")},
                "options": d.get("options") or DEFAULT_OPTIONS, "queue": q.get("send", {}).get(key, []),
                "returned": q.get("back", {}).get(key, []),
                "busy": bool(k and k.is_alive())}  # fmt: skip

    # ---- writes: each one is a user's button press in the app
    def act(self, remote: Remote, a: dict) -> dict:
        """Do it now, or (offline, or others still waiting) put it in the send queue."""
        key = f"{remote.host}/{remote.slug}"
        what = a.get("do")
        if what == "drop":  # a returned draft the user threw away
            q = _read(self.dir / "queue.json", {})
            back = q.setdefault("back", {}).setdefault(key, [])
            back[:] = [x for x in back if x.get("qid") != a.get("qid")]
            _write(self.dir / "queue.json", q)
            self.ver += 1
            return {"ok": True}
        if what in QUEUE_OK and (_read(self.dir / "queue.json", {}).get("send", {}).get(key)):
            return self._enqueue(key, a)
        res = self._act(remote, a)
        if res.get("offline") and what in QUEUE_OK:
            return self._enqueue(key, a)
        return res

    def _enqueue(self, key: str, a: dict) -> dict:
        q = _read(self.dir / "queue.json", {})
        item = {k: v for k, v in a.items() if k not in ("image", "path")}  # an image is not kept offline
        item.update(qid=uuid.uuid4().hex[:8], at=time.strftime("%Y-%m-%dT%H:%M:%S"))
        q.setdefault("send", {}).setdefault(key, []).append(item)
        _write(self.dir / "queue.json", q)
        self.ver += 1
        return {"ok": True, "queued": True, "note": "연결되면 순서대로 보냅니다." + (" 이미지는 빼고 보냅니다." if a.get("image") else "")}

    def _flush(self, remote: Remote, key: str, data: dict) -> None:
        """Send what waited, oldest first. A thread closed or locked meanwhile: back to the user."""
        q = _read(self.dir / "queue.json", {})
        items = q.get("send", {}).get(key) or []
        if not items:
            return
        back = q.setdefault("back", {}).setdefault(key, [])
        while items:
            a = items[0]
            t = next((x for x in data.get("threads") or [] if x["id"] == a.get("thread")), None)
            if a.get("thread") and (not t or t["locked"] or (t["closed"] and a["do"] in ("reply", "edit"))):
                back.append({**a, "reason": "그사이 스레드가 닫히거나 잠겨 보내지 않았습니다."})
                items.pop(0)
                continue
            res = self._act(remote, {**a, "public_ok": True})
            if res.get("offline"):
                break
            items.pop(0)
            if res.get("error"):
                back.append({**a, "reason": res["error"]})
        _write(self.dir / "queue.json", q)
        self.ver += 1

    def _act(self, remote: Remote, a: dict) -> dict:
        c = self.client(remote)
        if not c:
            return {"error": "먼저 설정 › GitHub 에서 연결하세요."}
        key = f"{remote.host}/{remote.slug}"
        d = self._cached(key)
        what = a.get("do")
        try:
            # a new thread goes where comments live right now (Discussions may have just been set up)
            info = c.repo_info() if what in ("comment", "options") else d.get("info") or c.repo_info()
            opts = d.get("options") or DEFAULT_OPTIONS
            m = _read(Path(os.environ["LGS_COLLAB_MOCK"]), {}) if os.environ.get("LGS_COLLAB_MOCK") else {}
            if "private" in m:  # tests only (see _mock)
                info["private"] = m["private"]
            if what == "comment" and opts["storage"] == "issues":
                info["mode"] = "issues"
            me, role = info["viewer"], info["role"]
            t = next((x for x in d.get("threads") or [] if x["id"] == a.get("thread")), None)
            if what == "comment":
                if (
                    not info["private"]
                    and not a.get("public_ok")
                    and remote.slug not in self.settings.get("public_ok", [])
                ):
                    return {
                        "error": "공개 레포입니다. 누구나 이 의견을 볼 수 있습니다.",
                        "need": "public_ok",
                    }
                if not info["private"] and a.get("public_ok"):
                    self.settings.setdefault("public_ok", []).append(remote.slug)
                    self.save_settings()
                anchor, text = a["anchor"], (a.get("text") or "").strip()
                if not text:
                    return {"error": "내용이 비어 있습니다."}
                anchor = {**anchor, "v": 1, "repo": remote.slug}
                where = (
                    anchor.get("node")
                    or " → ".join(anchor.get("edge") or [])
                    or anchor.get("item", {}).get("name")
                    or "영역"
                )
                if a.get("image"):  # the region as a PNG on the lgs-assets branch (push access)
                    if not role_at_least(role, "WRITE") or not opts["image_attach"]:
                        return {"error": "이미지 첨부는 write 이상이고 팀 옵션이 켜져 있어야 합니다. 좌표만 저장할 수 있습니다.", "need": "role"}
                    raw = base64.b64decode(str(a["image"]).split(",", 1)[-1])
                    if len(raw) > 1 << 20:
                        return {"error": "이미지가 1MB 를 넘습니다. 영역을 줄이거나 좌표만 보내세요."}
                    name = re.sub(r"[^\w.-]+", "-", str(anchor.get("node") or "region"))[:40]
                    url = c.upload_asset(f"{time.strftime('%Y%m%d-%H%M%S')}-{name}.png", raw, f"Map comment image ({anchor.get('graph', '')})")
                    text += f"\n\n![선택 영역]({url})"
                first = re.sub(r"@[\w-]+", "", text.splitlines()[0]).strip()
                title = f"[지도] {anchor.get('graph', '')} › {where}: {first[:60]}"
                out = c.create_thread(info["mode"], title, compose(anchor, text))
            elif what == "options":  # team options: maintain and up, through a PR (the history stays in git)
                if not role_at_least(role, "MAINTAIN"):
                    return {"error": "팀 옵션은 maintain 이상이 바꿉니다.", "need": "role"}
                new = {**opts, **{k: v for k, v in (a.get("options") or {}).items() if k in DEFAULT_OPTIONS}}
                diff = [k for k in DEFAULT_OPTIONS if new[k] != opts[k]]
                if not diff:
                    return {"error": "변경된 옵션이 없습니다."}
                out = c.propose_file(OPTIONS_FILE, options_text(new), info["default_branch"],
                                     "LangGraph Swagger 팀 옵션 변경: " + ", ".join(diff),
                                     "앱의 설정 › 권한 › 팀 옵션에서 만든 PR 입니다. 머지되면 팀 전체에 적용됩니다.\n\n```yaml\n" + options_text(new) + "```")  # fmt: skip
            elif not t:
                return {"error": "스레드를 찾지 못했습니다. 동기화 후 다시 시도하세요."}
            elif what == "reply":
                if t["locked"]:
                    return {"error": "잠긴 스레드입니다."}
                out = c.reply(t["kind"], t["id"], t["number"], a["text"].strip())
            elif what in ("resolve", "reopen", "outdated"):
                if t["author"] != me and not role_at_least(role, "TRIAGE"):
                    return {
                        "error": "다른 사람의 스레드는 triage 이상만 해결·다시 열 수 있습니다.",
                        "need": "role",
                    }
                c.set_closed(t["kind"], t["id"], t["number"], what != "reopen",
                             "outdated" if what == "outdated" else "resolved")  # fmt: skip
                out = {}
            elif what == "edit":
                post = (
                    t
                    if a.get("post") == t["id"]
                    else next((p for p in t["replies"] if p["id"] == a.get("post")), None)
                )
                if not post or post["author"] != me:
                    return {"error": "내가 쓴 글만 수정할 수 있습니다."}
                if post is t:  # keep the header line and the hidden anchor as they were
                    body = compose(t["anchor"], a["text"]) if t["anchor"] else a["text"]
                else:
                    body = a["text"]
                c.edit(t["kind"], post["id"], body, post is t)
                out = {}
            elif what == "delete":
                post = (
                    t
                    if a.get("post") == t["id"]
                    else next((p for p in t["replies"] if p["id"] == a.get("post")), None)
                )
                if not post or post["author"] != me:
                    return {"error": "내가 쓴 글만 삭제할 수 있습니다."}
                if post is t:  # the thread stays (replies keep their place) and reads "삭제된 의견"
                    c.edit(
                        t["kind"],
                        t["id"],
                        compose(t["anchor"], DELETED) if t["anchor"] else DELETED,
                        True,
                    )
                    if not t["closed"]:
                        c.set_closed(t["kind"], t["id"], t["number"], True, "outdated")
                else:
                    c.delete_reply(t["kind"], post["id"])
                out = {}
            elif what == "move":  # a renamed node: point the thread at its new name, keep the old one as history
                if t["author"] != me and not role_at_least(role, "TRIAGE"):
                    return {"error": "위치 옮기기는 작성자나 triage 이상만 할 수 있습니다.", "need": "role"}
                old = dict(t["anchor"] or {})
                moved = [*old.get("moved", []), {"node": old.get("node"), "sha": old.get("sha"), "by": me, "at": time.strftime("%Y-%m-%d")}]
                anchor = {**old, "node": a["node"], "ref": f"lgs://node/{old.get('graph', '')}#{a['node']}",
                          "sha": a.get("sha") or old.get("sha"), "sig": a.get("sig") or old.get("sig"), "moved": moved}  # fmt: skip
                c.edit(t["kind"], t["id"], compose(anchor, strip_header(t["body"])), True)
                out = {}
            elif what == "read":
                for n in d.get("notifs") or []:
                    if n["unread"] and _matches(n, t):
                        c.mark_read(n["id"])
                out = {}
            elif what == "issue":
                need = opts["issue_min"]
                if need == "OFF" or not role_at_least(role, need):
                    return {
                        "error": f"이 레포에서 채팅으로 이슈를 만들려면 {need.lower()} 이상 역할이 필요합니다.",
                        "need": "role",
                    }
                labels = [x for x in a.get("labels") or [] if x in info["labels"]]
                people = [x for x in a.get("assignees") or [] if x in info["assignable"]]
                ref = t["anchor"] or {}
                body = (a.get("body") or "").rstrip() + f"\n\n---\n지도 의견 #{t['number']} 에서 만든 이슈 · " \
                    f"{ref.get('graph', '')} › {ref.get('node') or ''} @ {ref.get('sha', '')}\n" \
                    f"<!-- lgs:from-thread {json.dumps({'thread': t['number'], 'anchor': ref}, ensure_ascii=False)} -->"  # fmt: skip
                out = c.create_issue(a["title"].strip(), body, labels, people)
                c.reply(t["kind"], t["id"], t["number"],
                        f"이슈 #{out['number']} 을 만들었습니다. <!-- lgs:issue {out['number']} -->")  # fmt: skip
            else:
                return {"error": "알 수 없는 작업입니다."}
        except HostError as e:
            return {"error": str(e), "offline": e.status == 0}
        except (KeyError, TypeError, ValueError):
            return {"error": "요청 형식이 맞지 않습니다."}
        self.sync(remote, force=True)
        return {"ok": True, **(out or {})}

    def clear_cache(self, remote: Remote | None) -> None:
        if remote:
            self._wipe(f"{remote.host}/{remote.slug}")

    def set_notify(self, kw: dict) -> dict:
        n = self.settings.setdefault("notify", {})
        for k in NOTIFY_DEFAULT:
            if k in kw:
                n[k] = kw[k]
        if "sync_back" in kw:
            self.settings["sync_back"] = bool(kw["sync_back"])
        self.save_settings()
        self.ver += 1
        return {"ok": True}


def _mock(data: dict) -> None:
    """Tests only: ``LGS_COLLAB_MOCK=<json file>`` overrides the role, adds people and notifications,
    so read / triage / admin screens can be checked with one GitHub account. Never set in the app."""
    f = os.environ.get("LGS_COLLAB_MOCK")
    m = _read(Path(f), {}) if f else {}
    if m.get("role"):
        data["info"]["role"] = m["role"]
    if "private" in m:  # the public-repo warning, without posting to a public repo
        data["info"]["private"] = m["private"]
    if m.get("members"):
        data["members"] = m["members"]
    for t in data["threads"]:  # someone else's thread, for "다른 사람의 스레드" rules
        t["author"] = m.get("authors", {}).get(str(t["number"]), t["author"])
    data["people"] = data["people"] + [p for p in m.get("people", []) if p not in data["people"]]
    data["notifs"] = m.get("notifs", []) + data["notifs"]


def wanted(n: dict, conf: dict) -> bool:
    """Which GitHub notification reasons the bell counts (Settings › 알림)."""
    r = n["reason"]
    return (conf["mention"] and r in ("mention", "team_mention")) or \
        (conf["reply"] and r in ("author", "comment")) or (conf["issue"] and r == "state_change")  # fmt: skip


def _matches(n: dict, t: dict) -> bool:
    if n.get("number") and n["number"] == t["number"]:
        return True
    return (
        n["title"] == t["title"]
    )  # Discussions: GitHub gives no number, the title is the thread's


def _quiet(span: str) -> bool:
    """'22-08' style do-not-disturb hours."""
    m = re.fullmatch(r"(\d{1,2})-(\d{1,2})", span or "")
    if not m:
        return False
    h, a, b = time.localtime().tm_hour, int(m[1]), int(m[2])
    return a <= h < b if a < b else h >= a or h < b


if __name__ == "__main__":  # self-check (no network)
    a = {"kind": "node", "node": "supervisor", "graph": "main", "sha": "3f9c2a1", "repo": "o/r",
         "ref": "lgs://node/main#supervisor", "code": "agent/graph.py:88"}  # fmt: skip
    body = compose(a, "@jaeho 환불 문의가 이상합니다")
    text, anchor = codehost.split_body(body)
    assert anchor == a and strip_header(text) == "@jaeho 환불 문의가 이상합니다", (text, anchor)
    assert "ref=lgs://node/main%23supervisor" in body
    assert mentions("@jaeho 와 @Min-ji, mail a@b.c") == {"jaeho", "min-ji"}
    assert wanted({"reason": "mention"}, NOTIFY_DEFAULT) and not wanted(
        {"reason": "subscribed"}, NOTIFY_DEFAULT
    )
    assert _matches({"number": None, "title": "x"}, {"number": 3, "title": "x"})
    o = {**DEFAULT_OPTIONS, "issue_min": "WRITE", "ai_chat": "deny"}
    assert parse_options(options_text(o)) == o and parse_options("ai_chat: nonsense") == DEFAULT_OPTIONS
    print("collab ok")
