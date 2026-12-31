"""App updates: notice a newer GitHub Release, install it the way install.sh does, restart.

The check is quiet: on launch, every hour and when the window comes back (at most every
10 minutes), one HTTPS request with a short timeout;
offline or rate-limited means "no news", never an error on screen. Installing runs the
published install.sh (``curl … | sh``) with ``LGS_FROM_APP=1`` so it leaves this app
running; the app then restarts itself and reopens the project that was open. A running
build or chat answer is never cut off: the update waits for it.

Every install's whole output is kept in ``update.log`` (the app folder), and the version it
aimed at in ``update-pending.json``: the restarted app compares its own version with that
target, and if the install changed nothing it shows the failure with the log instead of
the same 업데이트 있음 notice again (before v1.23.2 that looped silently).
"""

from __future__ import annotations

import json
import os
import re
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from langgraph_swagger.app import App, Job

RELEASES_URL = os.environ.get(
    "LGS_RELEASES_URL", "https://api.github.com/repos/WontaeKim89/langgraph-swagger/releases/latest"
)
# the same release as a web page: github.com/<repo>/releases/latest redirects to .../releases/tag/<tag>.
# Used when the API answers 403/429: unauthenticated API calls share 60 an hour per public IP, which a
# company network behind one address uses up; the web redirect is not counted against that limit.
_m = re.match(r"https://api\.github\.com/repos/([^/]+/[^/]+)/releases/latest$", RELEASES_URL)
RELEASES_PAGE = os.environ.get(
    "LGS_RELEASES_PAGE", f"https://github.com/{_m.group(1)}/releases/latest" if _m else ""
)
INSTALL_URL = os.environ.get(
    "LGS_INSTALL_URL",
    "https://raw.githubusercontent.com/WontaeKim89/langgraph-swagger/main/install.sh",
)
COMMAND = f"curl -fsSL {INSTALL_URL} | sh"
if sys.platform != "darwin":
    # Windows / Linux: lgs is a uv tool, installed from GitHub or from a wheel. `uv tool upgrade` does
    # nothing for a wheel or a pinned tag; this installs the latest release (the moving tag v1) over both.
    COMMAND = "uv tool install --upgrade git+https://github.com/WontaeKim89/langgraph-swagger@v1"
# 수동 업데이트: the same install, uv told to trust the OS certificate store (install.sh does
# this by default since v1.19.2; older copies of it did not)
MANUAL = f"curl -fsSL {INSTALL_URL} | UV_NATIVE_TLS=1 sh"
if sys.platform != "darwin":
    MANUAL = COMMAND
EVERY = float(os.environ.get("LGS_UPDATE_EVERY", "3600"))
STALE = float(os.environ.get("LGS_UPDATE_STALE", "600"))  # window focus re-checks at most this often
APP_PROC = os.environ.get("LGS_APP_PROC", "LangGraph ?Swagger.app/Contents/MacOS/")  # pkill -f
FIRST = float(os.environ.get("LGS_UPDATE_FIRST", "4"))  # after launch, once the window is up
SHELL = 3  # the app window this version needs (Shell.swift, lgsNative.version)
STEPS = (  # install.sh's "==> " lines, in order
    ("installing uv", "uv 설치"),
    ("installing langgraph-swagger", "langgraph-swagger 설치"),
    ("downloading", "앱 내려받기"),
    ("done", "마무리"),
)
CERT = "회사 네트워크가 보안 인증서를 바꿔 끼워 연결을 막았습니다. "
CAUSES = (  # (pattern in the install log, the cause in plain Korean), first match wins
    (r"UnknownIssuer|local issuer|CERTIFICATE_VERIFY_FAILED|certificate verify failed"
     r"|self[- ]signed certificate|invalid peer certificate",
     CERT + "아래 수동 업데이트 명령은 이 Mac 이 믿는 인증서로 연결합니다."),
    (r"\b407\b|[Pp]roxy",
     "프록시 서버가 연결을 막았습니다. 프록시 주소(HTTPS_PROXY)나 프록시 로그인을 확인하세요."),
    (r"Could not resolve|resolve host|dns error|failed to lookup address"
     r"|nodename nor servname|Name or service not known|name resolution",
     "인터넷에 연결되지 않았거나 GitHub 주소를 찾지 못했습니다(DNS). 네트워크를 확인하세요."),
    (r"Failed to connect|[Cc]onnection refused|[Cc]ouldn't connect|tunnel error",
     "서버에 연결하지 못했습니다. 프록시 주소(HTTPS_PROXY)나 방화벽 설정을 확인하세요."),
    (r"[Tt]imed? ?out|deadline has elapsed",
     "연결 시간이 초과되었습니다. 네트워크가 느리거나 끊겼습니다."),
    (r"No space left|ENOSPC|[Dd]isk quota",
     "디스크 공간이 부족합니다. 공간을 비운 뒤 다시 시도하세요."),
)  # fmt: skip
LOG = "update.log"  # the last install's whole output
PENDING = "update-pending.json"  # {"from", "to"}: what the restarted app must be running
KINDS = {"build": "빌드", "probe": "프로젝트 확인", "sync": "환경 설치",
         "fetch": "원격 가져오기", "clone": "클론",
         "login": "GitHub 로그인", "install": "설치"}  # fmt: skip


def vtuple(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3])


def notes(body: str, n: int = 3) -> list[str]:
    """The first few changelog lines of a release body (above the macOS install notes)."""
    body = re.split(r"^#+\s*macOS", body or "", maxsplit=1, flags=re.M | re.I)[0]
    lines = [x.strip() for x in body.splitlines()]
    bullets = [re.sub(r"^[-*•]\s+", "", x) for x in lines if re.match(r"^[-*•]\s+", x)]
    plain = [x for x in lines if x and not x.startswith(("#", "|", "```", "<"))]
    return [re.sub(r"\*\*([^*]+)\*\*", r"\1", x)[:160] for x in (bullets or plain)[:n]]


def cause(log: list[str]) -> str | None:
    text = "\n".join(log)
    return next((c for pat, c in CAUSES if re.search(pat, text)), None)


_ctx: ssl.SSLContext | None = None
failure: tuple[str, str] | None = None  # the last fetch's failure: (short label, full reason)


def tls() -> ssl.SSLContext:
    """The context for every HTTPS call the app makes: verify against what the OS trusts, so a
    company proxy's CA (put in the system store by IT) is accepted. truststore (a dependency)
    hands verification to the OS verifier on macOS / Windows / Linux. Without it (lgs's modules
    imported into a project's interpreter) the default store plus, on macOS, the keychains'
    certificates (``security``), since a uv-managed Python reads only its own bundle; there
    VERIFY_X509_STRICT is cleared, as Python 3.13 turns it on and a corporate CA often has no
    Authority Key Identifier (curl and the OS accept it). SSL_CERT_FILE / REQUESTS_CA_BUNDLE
    are added when set. Verification itself is never turned off."""
    global _ctx
    if _ctx:
        return _ctx
    try:
        import truststore

        ctx = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except ImportError:
        ctx = ssl.create_default_context()
        # only the RFC 5280 strictness (3.13+); chain, expiry and hostname are still checked
        ctx.verify_flags &= ~getattr(ssl, "VERIFY_X509_STRICT", 0)
        if sys.platform == "darwin":
            # ponytail: every cert in the keychains becomes a root, ignoring per-cert trust
            # settings ("Never Trust"); truststore honours them
            for args in ([], ["/System/Library/Keychains/SystemRootCertificates.keychain"]):
                try:
                    cmd = ["security", "find-certificate", "-a", "-p", *args]
                    pem = subprocess.run(cmd, capture_output=True, text=True, timeout=10).stdout
                    if "BEGIN CERTIFICATE" in pem:
                        ctx.load_verify_locations(cadata=pem)
                except (OSError, ssl.SSLError, subprocess.SubprocessError, ValueError):
                    pass
    for key in ("SSL_CERT_FILE", "REQUESTS_CA_BUNDLE"):
        f = os.environ.get(key)
        if f and os.path.isfile(f):
            ctx.load_verify_locations(f)
    _ctx = ctx
    return ctx


def why(e: BaseException) -> tuple[str, str]:
    """A failed HTTPS request in plain Korean: (short label for the sidebar, full reason)."""
    r = getattr(e, "reason", e)
    if isinstance(e, urllib.error.HTTPError):
        if e.code in (403, 429):
            return "GitHub 요청 한도", f"GitHub 요청 한도 초과 (HTTP {e.code}). 잠시 뒤 다시."
        return f"서버 응답 {e.code}", f"업데이트 서버가 HTTP {e.code} 로 응답했습니다."
    if isinstance(r, ssl.SSLCertVerificationError) or "CERTIFICATE_VERIFY_FAILED" in str(r):
        msg = getattr(r, "verify_message", "") or str(r)
        return "인증서 확인 실패", CERT + f"이 컴퓨터가 믿는 인증서로 확인하지 못했습니다: {msg}"
    if isinstance(r, socket.gaierror):
        return "인터넷 연결 없음", "GitHub 주소를 찾지 못했습니다(DNS). 네트워크를 확인하세요."
    if isinstance(r, TimeoutError) or "timed out" in str(r):
        return "응답 시간 초과", "업데이트 서버가 제때 응답하지 않았습니다(느리거나 막힌 네트워크)."
    if isinstance(e, ValueError):
        return "응답 형식 오류", "릴리스 정보를 읽지 못했습니다."
    return "연결 실패", f"업데이트 서버에 연결하지 못했습니다(프록시·방화벽): {r}"


def fetch(url: str = RELEASES_URL, timeout: float = 8) -> dict | None:
    """The latest release, or None when offline / rate-limited / malformed (see ``failure``)."""
    global failure
    try:
        req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json"})
        # urlopen honours HTTPS_PROXY / NO_PROXY (and the macOS proxy settings)
        with urllib.request.urlopen(req, timeout=timeout, context=tls()) as r:
            j = json.load(r)
    except (OSError, ValueError) as e:
        failure = why(e)
        if isinstance(e, urllib.error.HTTPError) and e.code in (403, 429) and RELEASES_PAGE:
            return from_page(RELEASES_PAGE, timeout)  # rate-limited: ask the web page instead
        return None
    tag = str(j.get("tag_name") or "")
    if not re.match(r"^v?\d+\.\d+", tag):
        failure = ("응답 형식 오류", "릴리스 정보에 버전 태그가 없습니다.")
        return None
    failure = None
    name = str(j.get("name") or "").strip()
    return {
        "tag": tag,
        "version": tag.lstrip("v"),
        "title": name or tag,
        "notes": notes(str(j.get("body") or "")),
        "url": j.get("html_url") or "",
        "published": j.get("published_at") or "",
    }


def from_page(url: str, timeout: float = 8) -> dict | None:
    """The latest release's tag from the web page's redirect (no changelog lines there). Keeps
    ``failure`` (the API's answer) when this fails too."""
    global failure
    try:
        with urllib.request.urlopen(url, timeout=timeout, context=tls()) as r:
            final = r.geturl()  # .../releases/tag/v1.2.3 (the page itself is not read)
    except (OSError, ValueError):
        return None
    tag = tag_of(final)
    if not tag:
        return None
    failure = None
    return {"tag": tag, "version": tag.lstrip("v"), "title": tag, "notes": [], "url": final,
            "published": ""}  # fmt: skip


def tag_of(url: str) -> str | None:
    m = re.search(r"/releases/tag/(v?\d+\.\d+[^/?#]*)$", url)
    return urllib.parse.unquote(m.group(1)) if m else None


class Updater:
    def __init__(self, app: App, current: str) -> None:
        self.app, self.current = app, current
        self.latest: dict | None = None
        self.checked = 0.0
        self.checking = False  # a request to GitHub is in flight
        self.ok: bool | None = None  # the last check got an answer (False: offline / rate-limited)
        self.why: tuple[str, str] | None = None  # why it did not: (short label, full reason)
        self.phase = "idle"  # idle | queued | running | restarting | failed
        self.error: str | None = None
        self.cause: str | None = None  # why it failed, in plain Korean (None: unknown)
        self.detail: list[str] = []  # the install log's last lines, under a fold
        self.native = False  # the macOS app window is the client (it can install + relaunch)
        self.old_shell = False  # that window is older than this package needs (SHELL)
        self.mismatch = False  # failed: an update restart kept the old version
        self.job: Job | None = None
        self.restart = None  # set by app.main: restart(relaunch_app_path or None)
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.verify()

    def verify(self) -> None:
        """After an update restart: is this the version the install aimed at? If not, the
        install reported success but changed nothing: show it as a failure with its log."""
        f = self.app.home / PENDING
        try:
            want = json.loads(f.read_text(encoding="utf-8"))
            f.unlink()
        except (OSError, ValueError):
            return
        to = str(want.get("to") or "")
        if not to or self.current == "dev" or vtuple(self.current) >= vtuple(to):
            return
        from langgraph_swagger.app import applog

        applog(f"update: still {self.current} after installing {to} (see {LOG})")
        self.phase = "failed"
        self.mismatch = True
        self.error = f"설치가 끝났는데도 v{self.current} 그대로입니다 (목표 v{to})."
        self.cause = (f"설치 스크립트는 성공으로 끝났지만 v{to} 가 설치되지 않아 "
                      f"v{self.current} 로 다시 시작했습니다. 아래 자세한 기록을 확인하고, "
                      "다시 시도하거나 수동 업데이트 명령을 터미널에서 실행하세요.")  # fmt: skip
        try:
            lines = (self.app.home / LOG).read_text(encoding="utf-8").splitlines()
        except OSError:
            lines = []
        self.detail = [x for x in lines if x.strip()][-15:] or [f"({LOG} 없음)"]

    # ---- settings (prefs.json)
    @property
    def auto(self) -> bool:
        return bool(self.app.prefs.get("auto_update"))

    @property
    def newer(self) -> bool:
        if not self.latest or self.current == "dev":
            return False
        new, cur = vtuple(self.latest["version"]), vtuple(self.current)
        # bootstrap.sh's daily upgrade replaces only the package: the app itself comes with an update
        return new > cur or (new == cur and self.native and self.old_shell)

    def view(self) -> dict:
        j = self.job
        step = None
        latest = self.latest if self.newer else None
        if latest and vtuple(latest["version"]) == vtuple(self.current):
            latest = {**latest, "title": "앱 창 업데이트", "notes": [
                "앱 창이 예전 버전이라 음성 입력처럼 앱 창이 하는 일에 새 기능과 수정이 빠져 있습니다. 업데이트하면 앱을 새로 내려받습니다."]}  # fmt: skip
        if j:
            seen = " ".join(x for x in j.log if x.startswith("==> ")).lower()
            i = max((i for i, (k, _) in enumerate(STEPS) if k in seen), default=0)
            step = {"i": i, "of": len(STEPS), "label": STEPS[i][1]}
        return {
            "current": self.current,
            "latest": latest,
            "checked": self.checked,
            "checking": self.checking,
            "ok": self.ok,
            "why": None if self.ok is not False else self.why,
            "phase": self.phase,
            "error": self.error,
            "auto": self.auto,
            "later": self.app.prefs.get("update_later") == (self.latest or {}).get("tag"),
            "native": self.native,
            "command": COMMAND,
            "manual": MANUAL,
            "cause": self.cause,
            "detail": self.detail,
            "step": step,
            "log": j.log[-6:] if j else [],
            "elapsed": round(time.time() - j.started, 1) if j else 0,
            "busy": self.busy_why(),
            "mismatch": self.mismatch,
        }

    # ---- checking
    def loop(self) -> None:
        self.wake.wait(FIRST)
        while True:
            self.wake.clear()
            self.check()
            self.wake.wait(EVERY)

    def nudge(self) -> None:
        """The window came back: re-check unless one ran within STALE seconds."""
        if time.time() - self.checked > STALE:
            self.checked = time.time()  # throttle concurrent nudges too
            threading.Thread(target=self.check, daemon=True).start()

    def check(self) -> dict:
        self.checking = True
        try:
            info = fetch()
        finally:
            self.checking = False
        self.checked, self.ok = time.time(), info is not None
        self.why = None if info else (failure or ("확인 불가", ""))
        if info:
            self.latest = info
            if not self.newer and self.phase == "failed":
                self.phase, self.error = "idle", None  # nothing to install any more
            tried = self.app.prefs.get("update_tried") == info["tag"]  # once per version
            if self.newer and self.auto and self.native and not tried and self.phase == "idle":
                self.request(auto=True)
        return self.view()

    # ---- installing
    def busy_why(self) -> str | None:
        """What must finish first: a build/sync/publish job or a chat answer being written."""
        j = self.app.job
        if j and j.running and j.kind != "upgrade":
            return KINDS.get(j.kind, "작업")
        if any(r.live for r in list(self.app.chat.repos.values())):
            return "채팅 답변"
        return None

    def request(self, auto: bool = False) -> dict:
        with self.lock:
            if self.phase in ("queued", "running", "restarting"):
                return {"ok": True}
            if not self.newer:
                return {"error": "이미 최신 버전입니다."}
            self.phase, self.error, self.cause, self.detail = "queued", None, None, []
            self.mismatch = False
        self.app.prefs.pop("update_later", None)
        threading.Thread(target=self._when_idle, args=(self._start,), daemon=True).start()
        return {"ok": True, "auto": auto}

    def _when_idle(self, then) -> None:
        while self.busy_why():
            time.sleep(1.0)
        then()

    def _start(self) -> None:
        from langgraph_swagger.app import Job, applog

        env = {"LGS_FROM_APP": "1", "LGS_NO_LAUNCH": "1"}
        with self.app.lock:
            if self.busy_why():  # something started in between: wait again
                threading.Thread(target=self._when_idle, args=(self._start,), daemon=True).start()
                return
            applog(f"update: {self.current} -> {self.latest and self.latest['tag']}")
            self.app.prefs["update_tried"] = (self.latest or {}).get("tag")
            self.app.save_prefs()
            self.phase = "running"
            self.job = self.app.job = Job(
                "upgrade", "", ["/bin/sh", "-c", COMMAND], str(self.app.home),
                on_done=self._done, title=COMMAND, env=env, timeout=900,
            )  # fmt: skip

    def _done(self, job: Job) -> None:
        from langgraph_swagger.app import applog

        to = (self.latest or {}).get("version") or ""
        try:  # the whole output, success or not (the page keeps only the last lines)
            head = f"# {time.strftime('%Y-%m-%d %H:%M:%S')} {self.current} -> {to} exit {job.code}"
            (self.app.home / LOG).write_text("\n".join([head, *job.log, ""]), encoding="utf-8")
        except OSError:
            pass
        applog(f"update: install exited {job.code} ({LOG})")
        if job.code != 0:
            self.phase = "failed"
            last = next((x for x in reversed(job.log) if x.strip()), "")
            self.error = (last or "설치에 실패했습니다")[:300]
            self.cause = cause(job.log)
            self.detail = [x for x in job.log if x.strip()][-15:]
            return
        (self.app.home / "last-upgrade").touch()  # bootstrap.sh's once-a-day upgrade stamp
        try:
            want = {"from": self.current, "to": to}
            (self.app.home / PENDING).write_text(json.dumps(want), encoding="utf-8")
        except OSError:
            pass
        self.phase = "restarting"
        # reopen what is open now, after the restart
        if self.app.current:
            self.app.prefs["reopen"] = self.app.current
        self.app.save_prefs()
        self._when_idle(self._restart)  # a chat answer started meanwhile finishes first

    def _restart(self) -> None:
        time.sleep(1.5)  # the window shows "다시 시작하는 중" first
        if self.restart:
            self.restart(native_app_path() if self.native else None)


def native_app_path():
    from langgraph_swagger.app import native_app

    return native_app() if sys.platform == "darwin" else None


def relaunch(app_path, server_pid: int) -> None:
    """After an update in the macOS app: quit its window, wait for this server, open it again."""
    script = (
        f'sleep 0.5; pkill -f "{APP_PROC}" 2>/dev/null; '
        f"i=0; while kill -0 {server_pid} 2>/dev/null && [ $i -lt 100 ]; "
        "do sleep 0.2; i=$((i+1)); done; "
        'open "$0"'
    )
    subprocess.Popen(
        ["/bin/sh", "-c", script, str(app_path)],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        start_new_session=True,
    )  # fmt: skip


if __name__ == "__main__":  # self-check
    assert vtuple("v1.6.2") > vtuple("1.6.1") and vtuple("1.10.0") > vtuple("1.9.9")
    body = "## 바뀐 점\n- **채팅** 처음 열 때 모델 선택\n- 업데이트 알림\n- b\n- c\n"
    body += "\n## macOS 앱\n- x"
    assert notes(body) == ["채팅 처음 열 때 모델 선택", "업데이트 알림", "b"], notes(body)
    assert notes("## macOS 앱 / macOS app\n\n**한국어**: blah") == []
    assert notes("Plain line one\nline two") == ["Plain line one", "line two"]
    assert cause(["error: invalid peer certificate: UnknownIssuer"]).startswith("회사 네트워크")
    assert cause(["curl: (6) Could not resolve host: github.com"]).startswith("인터넷")
    assert cause(["Received HTTP code 407 from proxy after CONNECT"]).startswith("프록시")
    assert cause(["OSError: [Errno 28] No space left on device"]).startswith("디스크")
    assert cause(["curl: (7) Failed to connect to 127.0.0.1 port 8899"]).startswith("서버에")
    assert cause(["error: something else"]) is None
    assert isinstance(tls(), ssl.SSLContext)
    err = ssl.SSLCertVerificationError(1, "x")
    err.verify_message = "Missing Authority Key Identifier"
    short, full = why(urllib.error.URLError(err))
    assert short == "인증서 확인 실패" and "Authority Key" in full, (short, full)
    assert why(urllib.error.URLError(socket.gaierror(8, "x")))[0] == "인터넷 연결 없음"
    assert why(urllib.error.URLError(TimeoutError("timed out")))[0] == "응답 시간 초과"
    assert why(urllib.error.URLError(ConnectionRefusedError(61, "refused")))[0] == "연결 실패"
    assert tag_of("https://github.com/o/r/releases/tag/v1.22.1") == "v1.22.1"
    assert tag_of("https://github.com/o/r/releases") is None
    assert fetch("https://127.0.0.1:9/", timeout=1) is None and failure[0] == "연결 실패", failure
    # an update restart that kept the old version is a failure with the install log
    import tempfile
    import types
    from pathlib import Path

    with tempfile.TemporaryDirectory() as d:
        os.environ["LGS_APP_DIR"] = d  # applog
        home, pend = Path(d), json.dumps({"from": "1.0.0", "to": "1.0.1"})
        fake = types.SimpleNamespace(home=home, prefs={})
        (home / PENDING).write_text(pend)
        (home / LOG).write_text("$ curl … | sh\n==> installing\nboom\n")
        u = Updater(fake, "1.0.0")  # type: ignore[arg-type]
        assert u.phase == "failed" and u.mismatch and u.detail[-1] == "boom", u.detail
        assert "v1.0.1" in u.error and not (home / PENDING).exists()
        (home / PENDING).write_text(pend)
        assert Updater(fake, "1.0.1").phase == "idle"  # type: ignore[arg-type]  # no file: idle
        # the package is current, the app window is not: offered in that window only
        u = Updater(fake, "1.0.1")  # type: ignore[arg-type]
        u.latest = {"tag": "v1.0.1", "version": "1.0.1"}
        assert not u.newer
        u.old_shell = True
        assert not u.newer
        u.native = True
        assert u.newer
        u.old_shell, u.current = False, "1.0.0"
        assert u.newer
    print("ok")
