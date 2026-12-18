"""App updates: notice a newer GitHub Release, install it the way install.sh does, restart.

The check is quiet: on launch, every hour and when the window comes back (at most every
10 minutes), one HTTPS request with a short timeout;
offline or rate-limited means "no news", never an error on screen. Installing runs the
published install.sh (``curl … | sh``) with ``LGS_FROM_APP=1`` so it leaves this app
running; the app then restarts itself and reopens the project that was open. A running
build or chat answer is never cut off: the update waits for it.
"""

from __future__ import annotations

import json
import os
import re
import ssl
import subprocess
import sys
import threading
import time
import urllib.request
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from langgraph_swagger.app import App, Job

RELEASES_URL = os.environ.get(
    "LGS_RELEASES_URL", "https://api.github.com/repos/WontaeKim89/langgraph-swagger/releases/latest"
)
INSTALL_URL = os.environ.get(
    "LGS_INSTALL_URL",
    "https://raw.githubusercontent.com/WontaeKim89/langgraph-swagger/main/install.sh",
)
COMMAND = f"curl -fsSL {INSTALL_URL} | sh"
if sys.platform != "darwin":  # Windows / Linux: lgs is a uv tool (a wheel or an internal PyPI mirror)
    COMMAND = "uv tool upgrade langgraph-swagger"
# 수동 업데이트: the same install, uv told to trust the OS certificate store (install.sh does
# this by default since v1.19.2; older copies of it did not)
MANUAL = f"curl -fsSL {INSTALL_URL} | UV_NATIVE_TLS=1 sh"
if sys.platform != "darwin":
    MANUAL = COMMAND
EVERY = float(os.environ.get("LGS_UPDATE_EVERY", "3600"))
STALE = float(os.environ.get("LGS_UPDATE_STALE", "600"))  # window focus re-checks at most this often
APP_PROC = os.environ.get("LGS_APP_PROC", "LangGraph ?Swagger.app/Contents/MacOS/")  # pkill -f
FIRST = float(os.environ.get("LGS_UPDATE_FIRST", "4"))  # after launch, once the window is up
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


def tls() -> ssl.SSLContext:
    """Verify HTTPS against what the OS trusts, so a company proxy's CA (put in the system
    store by IT) is accepted. truststore when this environment has it; otherwise the default
    store plus, on macOS, the keychains' certificates (``security``), since a uv-managed Python
    reads only its own bundle. The package stays dependency-free (it runs inside the target
    project's interpreter), so truststore is not required. SSL_CERT_FILE / REQUESTS_CA_BUNDLE
    are added when set. Verification is never turned off."""
    global _ctx
    if _ctx:
        return _ctx
    try:
        import truststore  # type: ignore[import-not-found]

        ctx = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except ImportError:
        ctx = ssl.create_default_context()
        if sys.platform == "darwin":
            # ponytail: every cert in the keychains becomes a root, ignoring per-cert trust
            # settings ("Never Trust"); truststore honours them, use it if that matters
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


def fetch(url: str = RELEASES_URL, timeout: float = 8) -> dict | None:
    """The latest release, or None when offline / rate-limited / malformed."""
    try:
        req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json"})
        # urlopen honours HTTPS_PROXY / NO_PROXY (and the macOS proxy settings)
        with urllib.request.urlopen(req, timeout=timeout, context=tls()) as r:
            j = json.load(r)
    except (OSError, ValueError):
        return None
    tag = str(j.get("tag_name") or "")
    if not re.match(r"^v?\d+\.\d+", tag):
        return None
    name = str(j.get("name") or "").strip()
    return {
        "tag": tag,
        "version": tag.lstrip("v"),
        "title": name or tag,
        "notes": notes(str(j.get("body") or "")),
        "url": j.get("html_url") or "",
        "published": j.get("published_at") or "",
    }


class Updater:
    def __init__(self, app: App, current: str) -> None:
        self.app, self.current = app, current
        self.latest: dict | None = None
        self.checked = 0.0
        self.checking = False  # a request to GitHub is in flight
        self.ok: bool | None = None  # the last check got an answer (False: offline / rate-limited)
        self.phase = "idle"  # idle | queued | running | restarting | failed
        self.error: str | None = None
        self.cause: str | None = None  # why it failed, in plain Korean (None: unknown)
        self.detail: list[str] = []  # the install log's last lines, under a fold
        self.native = False  # the macOS app window is the client (it can install + relaunch)
        self.job: Job | None = None
        self.restart = None  # set by app.main: restart(relaunch_app_path or None)
        self.lock = threading.Lock()
        self.wake = threading.Event()

    # ---- settings (prefs.json)
    @property
    def auto(self) -> bool:
        return bool(self.app.prefs.get("auto_update"))

    @property
    def newer(self) -> bool:
        return bool(
            self.latest
            and self.current != "dev"
            and vtuple(self.latest["version"]) > vtuple(self.current)
        )

    def view(self) -> dict:
        j = self.job
        step = None
        if j:
            seen = " ".join(x for x in j.log if x.startswith("==> ")).lower()
            i = max((i for i, (k, _) in enumerate(STEPS) if k in seen), default=0)
            step = {"i": i, "of": len(STEPS), "label": STEPS[i][1]}
        return {
            "current": self.current,
            "latest": self.latest if self.newer else None,
            "checked": self.checked,
            "checking": self.checking,
            "ok": self.ok,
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
        if job.code != 0:
            self.phase = "failed"
            last = next((x for x in reversed(job.log) if x.strip()), "")
            self.error = (last or "설치에 실패했습니다")[:300]
            self.cause = cause(job.log)
            self.detail = [x for x in job.log if x.strip()][-15:]
            return
        (self.app.home / "last-upgrade").touch()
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
    print("ok")
