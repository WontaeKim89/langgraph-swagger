"""``lgs app``: the map in a window, for people who would rather not use a terminal.

    lgs app             # start the local UI (127.0.0.1, random port) and open it
    lgs app --no-open   # only print the URL

Pick a project folder; the app finds the graph and the project's Python exactly
as ``lgs`` does, builds the map and shows it. It rebuilds when a ``.py`` file
changes, and explains failures (no virtualenv,
no graph, import errors) with a button that fixes them where it can.

One server per user: a second ``lgs app`` opens a window on the running one.
Recent projects and the server address live in the per-user app folder
(macOS ``~/Library/Application Support/langgraph-swagger``).
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as _dt
import importlib.metadata
import importlib.util
import itertools
import json
import os
import plistlib
import re
import secrets
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler
from importlib import resources
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from langgraph_swagger import changes as changesmod
from langgraph_swagger import (
    changelog,
    chat,
    codehost,
    codeview,
    logic,
    collab,
    envfail,
    gitsync,
    presence,
    pyver,
    redact,
    secretstore,
    update,
)
from langgraph_swagger import explain as explainmod
from langgraph_swagger import dbconn, explain_page, goto, sse_fill
from langgraph_swagger import trace as tracemod
from langgraph_swagger import versions as vermod
from langgraph_swagger import runs as runsmod
from langgraph_swagger.bridge import Server
from langgraph_swagger.cli import SCHEMA, STATE_DIR, build_command, port_error
from langgraph_swagger.lgs import (
    UV_FAILED,
    find_graphs,
    icloud_place,
    infra_files,
    is_dataless,
    load_build_json,
    own_env,
    plan,
    project_python,
    project_root,
    py_files,
    runs,
    touch_files,
)

MAX_BODY = 64 * 1024
TRACE_MAX = 32 * 1024 * 1024  # an imported trace.json (POST /api/trace/import)
THEMES = ("light", "dark", "system")
PROGRESS = re.compile(r"^(?:remote: )?([A-Z][\w ]+):\s+\d+%")
LOG_LINES = 3000
POLL_SECONDS = 2.0
DEBOUNCE_SECONDS = 1.5
STALL_SECONDS = 10.0
SYNC_TIMEOUT = float(os.environ.get("LGS_SYNC_TIMEOUT", "600"))  # uv sync 최대 시간
REMOTE_POLL_SECONDS = float(os.environ.get("LGS_REMOTE_POLL", "300"))  # 새 커밋 확인 주기


# --------------------------------------------------------------------------- per-user files
def support_dir() -> Path:
    return secretstore.app_dir()  # per OS (LGS_APP_DIR for tests)


def _now() -> str:
    return _dt.datetime.now().astimezone().isoformat(timespec="seconds")


def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return default


def _write_json(path: Path, obj) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1), "utf-8")
    os.replace(tmp, path)


def applog(msg: str) -> None:
    """One line in app.log (the per-user app folder), where the shell and bootstrap log too."""
    try:
        with open(support_dir() / "app.log", "a", encoding="utf-8") as f:
            f.write(f"[{_dt.datetime.now():%Y-%m-%d %H:%M:%S}] app: {msg}\n")
    except OSError:
        pass


# --------------------------------------------------------------------------- native dialogs
PICK_TIMEOUT = 300.0
_picker: list = []  # the open folder dialog's process (one at a time)

# AppleScript `choose folder` from a background server opens its dialog behind the
# browser window, or not at all (macOS 14+ will not let a background process take
# focus), and the request then hangs. An NSOpenPanel ordered front regardless of
# focus shows on top of every window.
_PANEL_JXA = """
ObjC.import("AppKit");
function run(argv) {
  const app = $.NSApplication.sharedApplication;
  app.setActivationPolicy($.NSApplicationActivationPolicyRegular);
  app.activateIgnoringOtherApps(true);
  const p = $.NSOpenPanel.openPanel;
  p.canChooseDirectories = true; p.canChooseFiles = false; p.allowsMultipleSelection = false;
  p.message = argv[0]; p.prompt = "열기"; p.level = $.NSModalPanelWindowLevel;
  p.center; p.makeKeyAndOrderFront(null); p.orderFrontRegardless;
  return p.runModal == $.NSModalResponseOK ? p.URL.path.js : "";
}
"""


def pick_folder_mac(prompt: str, jxa: str = _PANEL_JXA) -> tuple[str | None, str | None]:
    """(path, None), (None, None) when cancelled, or (None, error)."""
    if _picker and _picker[0].poll() is None:
        return None, "선택 창이 이미 열려 있습니다. 화면이나 Dock 을 확인하세요."
    cmd = ["osascript", "-l", "JavaScript", "-e", jxa, prompt]
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    except OSError as e:
        return None, f"폴더 선택 창을 열지 못했습니다: {e}"
    _picker[:] = [proc]
    try:
        out, err = proc.communicate(timeout=PICK_TIMEOUT)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()
        return None, "폴더 선택 창이 응답하지 않아 닫았습니다. 경로를 직접 붙여넣으세요."
    finally:
        _picker[:] = []
    if proc.returncode < 0:  # /api/pick-cancel
        return None, None
    if proc.returncode != 0 and "-128" not in err:  # -128: the user pressed Cancel
        return None, f"폴더 선택 창 오류: {err.strip()[-200:]}"
    return out.strip() or None, None


def pick_file(prompt: str, ext: str = "json") -> tuple[str | None, str | None]:
    """A file dialog (trace.json import, the OSV all.zip)."""
    if sys.platform != "darwin":
        return None, "trace.json 을 창에 끌어 놓으세요." if ext == "json" else "파일 경로를 입력하세요."
    jxa = _PANEL_JXA.replace(
        "p.canChooseDirectories = true; p.canChooseFiles = false;",
        f'p.canChooseDirectories = false; p.canChooseFiles = true; p.allowedFileTypes = $(["{ext}"]);',
    )
    return pick_folder_mac(prompt, jxa)


_WIN_ENV = (
    "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Add-Type -AssemblyName System.Windows.Forms;"
    "$d=New-Object System.Windows.Forms.OpenFileDialog; $d.Title='.env'; $d.DereferenceLinks=$false;"
    "$d.Filter='.env|.env;.env.*;*.env|All files|*.*';"
    "$o=New-Object System.Windows.Forms.Form; $o.TopMost=$true; if($d.ShowDialog($o) -eq 'OK'){$d.FileName}"
)
_TK_ENV = """
import tkinter as t, tkinter.filedialog as f
r = t.Tk(); r.withdraw()
try: r.tk.call("tk_getOpenFile", "-foobar")
except t.TclError: pass
r.tk.call("set", "::tk::dialog::file::showHiddenBtn", "1"); r.tk.call("set", "::tk::dialog::file::showHiddenVar", "1")
print(f.askopenfilename(title=".env") or "")
"""


def pick_env_file(prompt: str) -> tuple[str | None, str | None]:
    """The system's file window for a .env, with hidden files shown: (path, error); both None when cancelled."""
    if sys.platform == "darwin":
        jxa = _PANEL_JXA.replace("p.canChooseDirectories = true; p.canChooseFiles = false;",
                                 "p.canChooseDirectories = false; p.canChooseFiles = true; p.showsHiddenFiles = true;")  # fmt: skip
        return pick_folder_mac(prompt, jxa)
    if os.name == "nt":
        cmds = [["powershell", "-NoProfile", "-STA", "-Command", _WIN_ENV]]
    else:  # tk can show hidden files from the start; in zenity it is Ctrl+H
        cmds = [[sys.executable, "-c", _TK_ENV]]
        if shutil.which("zenity"):
            cmds.append(["zenity", "--file-selection", f"--title={prompt} (숨김 파일 보기: Ctrl+H)"])
    if _picker and _picker[0].poll() is None:
        return None, "선택 창이 이미 열려 있습니다. 화면을 확인하세요."
    for cmd in cmds:
        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8", errors="replace",
                                    creationflags=0x08000000 if os.name == "nt" else 0)  # fmt: skip
        except OSError:
            continue
        _picker[:] = [proc]
        try:
            out, err = proc.communicate(timeout=PICK_TIMEOUT)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            return None, "파일 선택 창이 응답하지 않아 닫았습니다."
        finally:
            _picker[:] = []
        if proc.returncode < 0 or not proc.returncode or cmd[0] == "zenity" and proc.returncode == 1 and not err.strip():
            return out.strip() or None, None
    return None, "파일 선택 창을 열지 못했습니다. 값을 직접 입력하거나 여러 줄로 붙여넣으세요."


def cancel_pick() -> bool:
    if _picker and _picker[0].poll() is None:
        _picker[0].kill()
        return True
    return False


def pick_folder(prompt: str) -> tuple[str | None, str | None]:
    """A folder dialog shown by the server: (path, error); both None when cancelled."""
    if sys.platform == "darwin":
        return pick_folder_mac(prompt)
    if os.name == "nt":
        ps = (
            "Add-Type -AssemblyName System.Windows.Forms;"
            "$d=New-Object System.Windows.Forms.FolderBrowserDialog;"
            f"$d.Description='{prompt}';"
            "if($d.ShowDialog() -eq 'OK'){$d.SelectedPath}"
        )
        cmd = ["powershell", "-NoProfile", "-STA", "-Command", ps]
    elif shutil.which("zenity"):
        cmd = ["zenity", "--file-selection", "--directory", f"--title={prompt}"]
    else:
        code = (
            "import tkinter as t, tkinter.filedialog as f; r=t.Tk(); r.withdraw();"
            f"print(f.askdirectory(title={prompt!r}) or '')"
        )
        cmd = [sys.executable, "-c", code]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=PICK_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as e:
        return None, f"폴더 선택 창을 열지 못했습니다: {e}"
    return r.stdout.strip() or None, None


def venv_python(folder: Path) -> str | None:
    """``folder`` is a virtualenv, or a project that has ``.venv``/``venv`` in it."""
    bindir = "Scripts" if os.name == "nt" else "bin"
    for venv in (folder, folder / ".venv", folder / "venv"):
        for exe in ("python", "python.exe"):
            if runs(venv / bindir / exe):
                # keep the venv path: resolving the symlink would lose the venv's packages
                return str(venv / bindir / exe)
    return None


# --------------------------------------------------------------------------- jobs
def _cpu_seconds(pgid: int) -> float | None:
    """CPU time used so far by a process group (None where ``ps`` cannot tell)."""
    try:
        out = subprocess.run(
            ["ps", "-A", "-o", "pgid=,time="], capture_output=True, text=True, timeout=3
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    total = 0.0
    for line in out.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0] == str(pgid):
            for chunk in parts[1].replace("-", ":").split(":"):
                total = total * 60 + float(chunk)
    return total


class Job:
    """One subprocess whose combined output the page shows live.

    Lines ``@step {json}`` / ``@result {json}`` (from ``--probe``) are progress and the
    answer, not log. ``stalled`` is set by the watcher when the job stops making progress.
    """

    def __init__(
        self,
        kind: str,
        path: str,
        cmd: list[str],
        cwd: str,
        on_done=None,
        title: str = "",
        mode: str = "",
        env: dict | None = None,
        timeout: float | None = None,
    ) -> None:
        self.kind, self.path, self.cmd, self.mode = kind, path, cmd, mode
        self.cwd, self.env = cwd, env or {}
        self.timed_out = False
        self.log: list[str] = [f"$ {title or ' '.join(cmd)}"]
        self.code: int | None = None
        self.started = time.time()
        self.seconds = 0.0
        self.step: dict = {}
        self.result: dict | None = None
        self.cancelled = False
        self.quiet = False  # an auto-apply of new merges: no lock card, the map stays usable
        self.stalled: dict | None = None
        self.last_out = time.monotonic()
        self.cpu: tuple[float, float] | None = None  # (cpu seconds, when) while silent
        env = {**os.environ, "PYTHONUNBUFFERED": "1", "NO_COLOR": "1", **(env or {})}
        env.pop("VIRTUAL_ENV", None)  # the app's own venv must not steer the project's uv sync
        try:
            self.proc = subprocess.Popen(
                cmd,
                cwd=cwd,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                text=True,
                errors="replace",
                start_new_session=True,  # its own process group: cancel kills uv's children too
            )
        except OSError as e:
            self.proc = None
            self.log.append(str(e))
            self.code = 127
            if on_done:
                on_done(self)
            return
        threading.Thread(target=self._pump, args=(on_done,), daemon=True).start()
        if timeout:
            timer = threading.Timer(timeout, self._expire)
            timer.daemon = True
            timer.start()

    def _expire(self) -> None:
        """Too long (e.g. uv compiling a package from source): kill it; on_done still runs."""
        if self.running:
            self.timed_out = True
            self.log.append(f"lgs: {round(time.time() - self.started)}초가 지나 중단했습니다")
            self._kill()

    def _pump(self, on_done) -> None:
        assert self.proc and self.proc.stdout
        for line in self.proc.stdout:
            self.last_out, self.cpu, self.stalled = time.monotonic(), None, None
            line = line.rstrip("\n")
            if line.startswith(("@step ", "@result ")):
                tag, _, data = line.partition(" ")
                try:
                    obj = json.loads(data)
                except ValueError:
                    continue
                if tag == "@step":
                    self.step = obj
                else:
                    self.result = obj
                continue
            # a job may redraw one status line with \r; keep the last state of it
            line = line.split("\r")[-1].replace("\x1b[K", "")
            m = PROGRESS.match(line)  # git clone: "Receiving objects:  45% (..)" redraws
            if m and self.log and self.log[-1].startswith(m.group(1) + ":"):
                self.log[-1] = line
                continue
            self.log.append(line)
            del self.log[:-LOG_LINES]
        self.code = self.proc.wait()
        self.seconds = round(time.time() - self.started, 1)
        if on_done and not self.cancelled:
            on_done(self)

    @property
    def running(self) -> bool:
        return self.code is None and not self.cancelled

    def cancel(self) -> None:
        self.cancelled = True
        self._kill()

    def _kill(self) -> None:
        if self.proc and self.code is None:
            try:
                if os.name == "nt":  # the whole tree: uv / git children too
                    subprocess.run(["taskkill", "/F", "/T", "/PID", str(self.proc.pid)],
                                   capture_output=True, timeout=10)  # fmt: skip
                    self.proc.kill()
                else:
                    os.killpg(self.proc.pid, signal.SIGKILL)
            except (OSError, subprocess.SubprocessError):
                pass

    def check_stall(self) -> None:
        """Probe: silent for STALL_SECONDS. Build: silent *and* no CPU used that long."""
        if not self.running or self.kind not in ("probe", "build") or not self.proc:
            return
        now = time.monotonic()
        if now - self.last_out < STALL_SECONDS:
            return
        if self.kind == "build":
            cpu = _cpu_seconds(self.proc.pid)
            if cpu is None:
                return
            if self.cpu is None or abs(cpu - self.cpu[0]) > 0.05:
                self.cpu = (cpu, now)
                return
            if now - self.cpu[1] < STALL_SECONDS:
                return
        if not self.stalled:
            f = Path(self.step.get("file") or self.path)
            self.stalled = {
                "file": str(f),
                "place": _with_timeout(lambda: icloud_place(f), 2, ""),
                "dataless": _with_timeout(lambda: is_dataless(f), 2, False),
            }

    def view(self, tail: int = 400) -> dict:
        return {
            "kind": self.kind,
            "mode": self.mode,
            "path": self.path,
            "started": self.started,
            "running": self.running,
            "cancelled": self.cancelled,
            "quiet": self.quiet,
            "code": self.code,
            "log": "\n".join(self.log[-tail:]),
            "step": self.step,
            "stalled": self.stalled,
            "silent": round(time.monotonic() - self.last_out),
            "elapsed": round((time.time() - self.started) if self.running else self.seconds, 1),
            "url": _last_url(self.log) if self.kind == "login" else None,
            "device_code": _device_code(self.log) if self.kind == "login" else None,
            "building": _building(self.log) if self.kind == "sync" and self.running else [],
        }


_BUILDING = re.compile(r"^\s*(Building|Built) ([\w.-]+)==")
_NO_WHEEL = re.compile(r"Distribution `([\w.-]+)==[^`]*` can't be installed")


def _building(lines: list[str]) -> list[str]:
    """Packages uv is compiling from source right now (registry ones, not the project)."""
    now: list[str] = []
    for line in lines:
        m = _BUILDING.match(line)
        if m and m[1] == "Building" and m[2] not in now:
            now.append(m[2])
        elif m and m[2] in now:
            now.remove(m[2])
    return now


def _needs_build(lines: list[str]) -> list[str]:
    """Every package that had no wheel for the chosen Python, in the order uv met them."""
    out: list[str] = []
    for line in lines:
        m = _BUILDING.match(line) or _NO_WHEEL.search(line)
        name = m and m[m.lastindex]
        if name and name not in out:
            out.append(name)
    return out


def install_plan(root: Path) -> tuple[str, list[str] | None] | None:
    """What installs this project: ``(file it comes from, pip args)``; args None = ``uv sync``.

    A pyproject.toml with a ``[project]`` table is synced. Otherwise pip-style, as the
    LangGraph CLI does: the top requirements.txt, else the top package (Poetry and other
    build backends), else each ``dependencies`` entry of langgraph.json (a folder with a
    requirements.txt or a package in it, or a package name). None: nothing to install.
    """
    try:
        text = (root / "pyproject.toml").read_text("utf-8", errors="replace")
    except OSError:
        text = ""
    if re.search(r"^\[project\]", text, re.M):
        return "pyproject.toml", None
    if (root / "requirements.txt").exists():
        return "requirements.txt", ["-r", "requirements.txt"]
    if re.search(r"^\[build-system\]", text, re.M) or (root / "setup.py").exists():
        return "pyproject.toml" if text else "setup.py", ["."]
    deps = _read_json(root / "langgraph.json", {})
    args: list[str] = []
    for d in deps.get("dependencies") or [] if isinstance(deps, dict) else []:
        if not isinstance(d, str) or not d.strip() or d.startswith("-"):
            continue  # an option smuggled in as a dependency is not passed on
        if not d.startswith("."):
            args.append(d)  # a package name
            continue
        sub = (root / d).resolve()
        if sub == root.resolve() or root.resolve() not in sub.parents:
            continue
        rel = sub.relative_to(root.resolve()).as_posix()
        if (sub / "requirements.txt").exists():
            args += ["-r", f"{rel}/requirements.txt"]
        elif (sub / "pyproject.toml").exists() or (sub / "setup.py").exists():
            args.append(f"./{rel}")
    return ("langgraph.json", args) if args else None


def sync_command(
    uv: str, root: Path, python: str | None, build: bool = False
) -> list[str] | None:
    """Install a project's environment with ``python`` (None: whatever ``.venv`` has).

    Wheels only first (``--no-build``) so nothing compiles silently and the resolver
    prefers versions that have wheels; when that fails the log names the packages without
    a wheel, and a second run allows builds. ``build``: source builds from the start.
    """
    q, py, frozen = shlex.quote(uv), f" --python {shlex.quote(python)}" if python else "", ""
    if (root / "uv.lock").exists():  # install what the lock says; never rewrite the project's lock file
        frozen = " --frozen"
    plan = install_plan(root)
    if not plan:
        return None
    if plan[1] is None:
        first, second = f"{q} sync{frozen}{py} --no-build", f"{q} sync{frozen}{py}"
    else:
        pip = f"{q} pip install -p .venv {' '.join(shlex.quote(a) for a in plan[1])}"
        venv = f"{q} venv .venv --clear{py}"
        first, second = f"{venv} && {pip} --only-binary :all:", pip
        if build:  # no first run made the venv
            second = f"{venv} && {pip}"
    if build:
        return [_sh(), "-c", second]
    say = "echo 'lgs: wheel 만으로는 설치할 수 없습니다 — 소스 빌드를 허용하고 다시 설치합니다'"
    return [_sh(), "-c", f"{{ {first}; }} || {{ {say}; {second}; }}"]


def _sh() -> str:
    """A POSIX shell. Windows has none built in: Git for Windows ships one (Git/bin/sh.exe)."""
    if os.name != "nt":
        return "/bin/sh"
    git = shutil.which("git")
    alt = git and Path(git).parents[1] / "bin" / "sh.exe"  # Git/cmd/git.exe -> Git/bin/sh.exe
    return shutil.which("sh") or (str(alt) if alt and alt.exists() else "sh")


def _last_url(lines: list[str]) -> str | None:
    for line in reversed(lines):
        m = re.search(r"https://[^\s\x1b]+", line)
        if m:
            return m.group(0).rstrip(".,)")
    return None


def _device_code(lines: list[str]) -> str | None:
    for line in lines:
        m = re.search(r"\b([A-Z0-9]{4}-[A-Z0-9]{4})\b", line)
        if m:
            return m.group(1)
    return None


def _with_timeout(fn, seconds: float, default):
    """``fn()`` in a thread; ``default`` if it does not return in time (it is left blocked)."""
    box = [default]

    def run() -> None:
        try:
            box[0] = fn()
        except Exception:  # a filesystem probe: any failure means `default`
            pass

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(seconds)
    return box[0] if not t.is_alive() else default


def pick_python(root: Path, chosen: str | None, spec: dict) -> tuple[list[str], str]:
    """The interpreter for a build, and where it came from."""
    if chosen:
        return [chosen], "chosen"
    remembered = spec.get("python")
    if remembered == sys.executable:  # a static map drawn without an environment: not a choice
        remembered = None
    py = project_python(root, remembered if isinstance(remembered, str) else None)
    if py == [sys.executable] and not os.environ.get("LGS_PYTHON"):
        # nothing found but the app's own Python, which (installed as a tool) has no langgraph
        if importlib.util.find_spec("langgraph") is None:
            return py, "none"
        return py, "this app"
    if os.environ.get("LGS_PYTHON"):
        return py, "LGS_PYTHON"
    if remembered and py == [remembered]:
        return py, "build.json"
    return py, "uv run" if len(py) > 1 else "detected"


def _py_version(py: list[str]) -> str | None:
    if len(py) != 1:
        return None
    try:
        text = (Path(py[0]).parent.parent / "pyvenv.cfg").read_text("utf-8")
    except OSError:
        return None
    m = re.search(r"^version(?:_info)?\s*=\s*(\d+\.\d+)", text, re.M)
    return m.group(1) if m else None


def version() -> str:
    from langgraph_swagger import __version__

    return __version__


# --------------------------------------------------------------------------- app state
class App:
    """All filesystem work happens off the HTTP threads: in ``--probe`` / build
    subprocesses (cancellable, watched for stalls) or in background status checks.
    A folder whose files hang (iCloud, not downloaded) can then never freeze the UI."""

    def __init__(self, home: Path) -> None:
        self.home = home
        self.lock = threading.RLock()
        self.recent: list[dict] = _read_json(home / "recent.json", [])
        for e in self.recent:  # before v1.23.1 a failed install blocked the project
            if (e.get("error") or {}).get("kind") in ("sync_failed", "no_env"):
                e.pop("error")
        self.prefs: dict = _read_json(home / "prefs.json", {})
        self.blocked: dict | None = (
            None  # the home screen's "LangGraph 를 찾지 못했습니다" (or a failed clone)
        )
        self.current: str | None = None
        self.job: Job | None = None
        self.cands: dict[str, list[dict]] = {}
        self.info: dict[str, dict] = {}  # path -> last background status check
        self.checks: dict[str, tuple[threading.Thread, float]] = {}
        self.sig: tuple | None = None  # .py files of the current project, as last seen
        self.built_sig: tuple | None = None
        self.changed_at = 0.0
        self.sig_check: threading.Thread | None = None
        self.chat = chat.Chat(home)
        self.collab = collab.Collab(home, gitsync.gh_path)
        self.remotes: dict[str, codehost.Remote | None] = {}  # code root -> its code host repo
        self.updater = update.Updater(self, version())
        self.explain = explainmod.Explain(self)  # Versions › 상세설명: made on a click only
        self.fill = sse_fill.Fill(self)  # Entry points › SSE 응답 › AI 예시: the same
        self.makers = (self.explain, self.fill)  # one job at a time between them
        self.explain_token = secrets.token_urlsafe(24)  # in the map page only; every /api/explain/* request needs it
        self.runs = runsmod.Runs(self)  # the agent run from the app: off until switched on for a project
        self.db = dbconn.DB(self)  # Infra › Storage: databases the person connects to, on a click only
        self._whatsnew_mark()
        # left over if the app quit while forget() was deleting in the background
        threading.Thread(target=shutil.rmtree, args=(home / "trash", True), daemon=True).start()
        self.vbuild: dict[str, dict] = {}  # path -> the Versions screen's map build (sha, step, since)  # noqa: E501
        self.tr_lock = threading.Lock()  # ponytail: one trace checkout build at a time (all projects)
        self.tr_busy: dict[str, str] = {}  # "<path>|<trace id>" -> what the version check is doing
        threading.Thread(target=self.trace_sweep, daemon=True).start()

    def save_prefs(self) -> None:
        with self.lock:
            _write_json(self.home / "prefs.json", self.prefs)

    def _whatsnew_mark(self) -> None:
        """After an update, 업데이트 내역 opens once (until closed): remember the version that runs.

        An app folder from before v1.38.0 has no ``last_version`` but has a recent list: that is an
        update too. A brand-new install shows nothing.
        """
        cur, last = version(), self.prefs.get("last_version")
        if last is None and (self.home / "recent.json").exists():
            last = "older"
        if last == cur:
            return
        self.prefs["last_version"] = cur
        if last and changelog.entry(cur):
            self.prefs["whatsnew"] = cur
        self.save_prefs()

    # ---- recent projects
    def save(self) -> None:
        _write_json(self.home / "recent.json", self.recent)

    def entry(self, path: str) -> dict:
        for e in self.recent:
            if e["path"] == path:
                return e
        e = {"path": path}
        self.recent.insert(0, e)
        del self.recent[20:]
        return e

    def _rekey(self, old: str, new: str) -> dict:
        """The folder picked was inside a package; its project root is ``new``."""
        e = self.entry(old)
        self.recent.remove(e)
        other = next((x for x in self.recent if x["path"] == new), None)
        if other:
            self.recent.remove(other)
            e = {**other, **{k: v for k, v in e.items() if v is not None}}
        e["path"] = new
        self.recent.insert(0, e)
        if self.current == old:
            self.current = new
        return e

    # ---- background status (never on an HTTP thread)
    def check(self, path: str) -> None:
        t = self.checks.get(path)
        if t and t[0].is_alive():
            return  # still waiting on the filesystem; view() reports it as stalled
        e = dict(self.entry(path))
        th = threading.Thread(target=self._check, args=(path, e), daemon=True)
        self.checks[path] = (th, time.monotonic())
        th.start()

    def _check(self, path: str, e: dict) -> None:
        root = Path(path)
        page = Path(code_root(e)) / STATE_DIR / "index.html"
        exists = root.is_dir()
        spec = load_build_json(root) if exists else {}
        py, source = pick_python(root, e.get("python"), spec) if exists else ([], "missing")
        self.info[path] = {
            "checked": time.time(),
            "exists": exists,
            "map": page.exists(),
            "map_version": page.stat().st_mtime if page.exists() else 0,
            "spec_target": (spec.get("argv") or [None])[0],
            "python_used": " ".join(py),
            "python_source": source,
            "py_version": _py_version(py),
            "has_pyproject": (root / "pyproject.toml").exists(),
            "has_requirements": (root / "requirements.txt").exists(),
            "install_from": (install_plan(root) or (None,))[0] if exists else None,
            # what "uv 로 환경 만들기" would install with (no env yet)
            "py_plan": pyver.choose(root) if exists and source == "none" else None,
        }

    def view(self, e: dict) -> dict:
        path = e["path"]
        info = self.info.get(path) or {"pending": True, "exists": True}
        t = self.checks.get(path)
        stuck = bool(t and t[0].is_alive() and time.monotonic() - t[1] > STALL_SECONDS)
        summary = (e.get("last_build") or {}).get("summary") or ""
        m = re.search(r"graphs=(\d+)", summary)
        return {
            **info,
            **e,
            "name": e.get("repo_name") or Path(path).name or path,
            "target": e.get("target") or info.get("spec_target"),
            "graphs": int(m.group(1)) if m else None,
            "stuck": stuck,
            "source": e.get("source") or "local",
            "code_root": code_root(e),
        }

    def state(self) -> dict:
        with self.lock:
            cur = next((e for e in self.recent if e["path"] == self.current), None)
            return {
                "version": version(),
                "current": self.view(cur) if cur else None,
                "recent": [self.view(e) for e in self.recent],
                "job": self.job.view() if self.job else None,
                "candidates": self.cands.get(self.current or "", []),
                "blocked": self.blocked,
                "gh": bool(gitsync.gh_path()),
                "sync_timeout": SYNC_TIMEOUT,
                "update": self.updater.view(),
                "auto_apply": self.prefs.get("auto_apply_remote", True),
                # 업데이트 내역 to open by itself (the version just updated to), until it is closed
                "whatsnew": self.prefs.get("whatsnew") if self.prefs.get("whatsnew") == version() else None,
            }

    # ---- actions
    def _busy(self) -> bool:
        return bool(self.job and self.job.running)

    def _free_for(self, path: str) -> str | None:
        """Make room for a new job on ``path``; an error message when we cannot."""
        if not self._busy():
            return None
        j = self.job
        if j.quiet:  # the user acts: an auto-apply in the background gives way
            j.cancel()
            self.entry(j.path).pop("auto_run", None)
            return None
        if j.kind in ("probe", "build") and (j.path != path or j.stalled):
            j.cancel()  # switching projects (or retrying a stuck one) stops the old work
            return None
        return {
            "upgrade": "업데이트하는 중입니다. 끝난 뒤 다시 시도하세요.",
            "fetch": "원격 브랜치를 가져오는 중입니다.",
            "clone": "원격 저장소를 받는 중입니다.",
            "login": "GitHub 로그인을 기다리는 중입니다. 끝내거나 취소한 뒤 다시 시도하세요.",
            "install": "GitHub CLI 를 설치하는 중입니다.",
        }.get(j.kind, "다른 작업이 진행 중입니다.")

    def open(self, raw: str, via: str = "", force: bool = False) -> dict:
        r = self._open(raw, force)
        applog(
            f"open via {via or 'api'}: {raw!r} -> {r.get('error') or r.get('path') or 'blocked'}"
        )
        return r

    def _open(self, raw: str, force: bool = False) -> dict:
        raw = (raw or "").strip().strip("'\"")  # a path pasted from a terminal may be quoted
        if not raw:
            return {"error": "폴더 경로가 비어 있습니다."}
        if raw.startswith("file://"):
            raw = urllib.request.url2pathname(urlparse(raw).path)  # file:///C:/x -> C:\\x on Windows
        path = os.path.abspath(os.path.expanduser(raw))
        # only a short look: an iCloud folder may hang, and --probe checks it properly
        kind = _with_timeout(
            lambda: "dir" if os.path.isdir(path) else "file" if os.path.exists(path) else "none",
            2, "slow",
        )  # fmt: skip
        if kind == "none":
            return {"error": f"폴더가 없습니다: {path}"}
        if kind == "file":
            return {"error": f"파일이 아니라 폴더를 선택하세요: {path}"}
        known = next((x for x in self.recent if x["path"] == path), None)
        # a map drawn before: compare its .py files with now (stat only; a stuck folder -> probe)
        fresh = _with_timeout(lambda: map_freshness(dict(known)), 3, None) if known else None
        # no LangGraph, no map: stop at the door (a slow folder is let through, --probe watches it)
        hit = None
        if not (force or fresh):
            hit = _with_timeout(lambda: presence.find_langgraph(path), 3, None)
        self.blocked = None
        if hit and hit["found"] is False:
            self.blocked = {
                "kind": "no_langgraph",
                "name": Path(path).name,
                "path": path,
                "checked": hit["checked"],
            }
            return {"blocked": self.blocked}
        with self.lock:
            busy = self._free_for(path)
            if busy:
                return {"error": busy}
            e = self.entry(path)
            self.recent.remove(e)
            self.recent.insert(0, e)
            e["opened_at"] = _now()
            self.current = path
            self.sig = self.built_sig = None
            if fresh:  # a map is on disk: the screen can show it before the background check
                page = Path(code_root(e), STATE_DIR, "index.html")
                self.info[path] = {
                    **self.info.get(path, {}),
                    "exists": True,
                    "map": True,
                    "map_version": page.stat().st_mtime,
                }
            if fresh and fresh["ok"]:  # the map on disk is of this code: show it, no probe
                e.pop("stale", None)
                e.setdefault("map_sig", list(fresh["sig"]))  # maps from before map_sig: adopt
                self.sig = self.built_sig = fresh["sig"]
                self.cands.setdefault(path, e.get("cands") or [])
                self.save()
                self.check(path)  # python / pyproject details, in the background
                threading.Thread(target=self.prefetch, args=(path,), daemon=True).start()
                return {"ok": True, "path": path, "cached": True}
            if fresh:  # stale: say why while it is drawn again
                e["stale"] = fresh["why"]
            self.save()
            self._probe(path, "build" if fresh else "open")
        return {"ok": True, "path": path}

    def build(self, path: str) -> dict:
        with self.lock:
            busy = self._free_for(path)
            if busy:
                return {"error": busy}
            self._probe(path, "build")
        return {"ok": True}

    def _probe(self, path: str, mode: str, python: str | None = None) -> None:
        e = self.entry(path)
        root = code_root(e)
        cmd = [sys.executable, "-m", "langgraph_swagger.app", "--probe", root, "--mode", mode]
        if root != path:  # remote mode: the map checkout's code, this project's Python
            cmd += ["--pyroot", path]
        if e.get("target"):
            cmd += ["--target", e["target"]]
        py = python if python is not None else e.get("python")
        if py:
            cmd += ["--python", py]
        # cwd is not the project: even chdir into a stuck folder could hang this thread
        self.job = Job(
            "probe", path, cmd, str(self.home), on_done=self._probed, title="확인", mode=mode
        )
        self.job.quiet = "auto_run" in e

    def _probed(self, job: Job) -> None:
        self._step_probed(job)
        self._auto_end(job)

    def _step_probed(self, job: Job) -> None:
        r = job.result
        with self.lock:
            e = self.entry(job.path)
            if not r:
                tail = [ln for ln in job.log[1:] if ln.strip()]
                e["error"] = {
                    "kind": "probe_failed",
                    "message": "프로젝트를 확인하다 실패했습니다.",
                    "traceback": "\n".join(tail[-40:]),
                }
                self.save()
                return
            remote = code_root(e) != job.path
            if r.get("root") and r["root"] != job.path and not remote:
                e = self._rekey(job.path, r["root"])
            path = e["path"]
            if "candidates" in r:
                self.cands[path] = e["cands"] = r["candidates"]
            if "chosen" in r:
                e["python"] = r["chosen"]
            if r.get("error"):
                e["error"] = r["error"]
                self.save()
                return
            if r["python_source"] == "none" and not e.get("env_issue"):
                # no environment: the map is drawn from source text (static analysis) and a
                # notice offers the install, instead of a screen that blocks the map
                e["env_issue"] = {"kind": "no_env", "at": time.time()}
            self.sig = self.built_sig = tuple(r["sig"])
            old = (load_build_json(Path(r["root"])).get("schema") or 0) < SCHEMA  # an older app's map in a folder new to this app
            if job.mode == "open" and r["map"] and not old and not e.get("error"):
                self.save()
                self.check(path)
                return  # map is there: show it, and rebuild only when code changes
            bad = e.get("env_issue") or {}
            if len(r["python"]) > 1 and bad.get("kind") == "sync_failed" and time.time() - bad["at"] < 600:
                r["python"] = [sys.executable]  # uv just failed here: not again at every save
            cmd = build_command({"python": r["python"], "argv": r["build_argv"]})
            who = r["python"][0] if len(r["python"]) == 1 else "uv sync --frozen"
            title = f"{who}  (langgraph-swagger build {r['build_argv'][0]})"
            # the map names what it was drawn from: the checkout is detached in remote mode
            ref = (
                {"LGS_MAP_REF": f"origin/{e['branch']}", "LGS_MAP_NAME": project_name(e)}
                if code_root(e) != path
                else {}
            )
            if e.get("env_issue"):  # the map's banner then says why, in one short line
                ref["LGS_STATIC_REASON"] = "env"
            self.job = Job("build", path, cmd, r["root"], on_done=self._built, title=title, env=ref)
            self.job.quiet = "auto_run" in e
            self.job.argv = r["build_argv"]
            self.job.sig = r["sig"]  # the code this map is drawn from (map_sig once it succeeds)
            self.save()

    def _built(self, job: Job) -> None:
        self._step_built(job)
        self._auto_end(job)
        if job.code == 0:  # past maps in the background, newest first
            threading.Thread(target=self.prefetch, args=(job.path,), daemon=True).start()

    def _step_built(self, job: Job) -> None:
        with self.lock:
            e = self.entry(job.path)
            if job.code == UV_FAILED:
                # uv could not make the environment (offline, no wheel, ...): the build never started.
                # Say why in the bell and draw the map from the source text.
                e["env_issue"] = self._env_failed(job, pyver.choose(Path(job.path))["version"], [])
                self.save()
                cmd = build_command({"python": sys.executable, "argv": job.argv})
                self.job = Job("build", job.path, cmd, job.cwd, on_done=self._built, title="langgraph-swagger build",
                               env={**job.env, "LGS_STATIC_REASON": "env"})  # fmt: skip
                self.job.quiet, self.job.sig = job.quiet, getattr(job, "sig", None)
                return
            tail = [ln for ln in job.log[1:] if ln.strip()]
            summary = next((ln for ln in reversed(tail) if ln.startswith("graphs=")), "")
            e["last_build"] = {"at": _now(), "ok": job.code == 0, "seconds": job.seconds}
            if job.code == 0:
                e.pop("error", None)
                e.pop("stale", None)
                e["map_sig"] = getattr(job, "sig", None)
                e["last_build"]["summary"] = summary
                e["static"] = "mode=static" in summary
                if "mode=static" not in summary:  # imported for real: the environment works
                    e.pop("env_issue", None)
                if e.get("source") == "remote" and e.get("remote"):
                    e["map_sha"], e["map_short"] = e["remote"]["sha"], e["remote"]["short"]
            else:
                text = "\n".join(tail)
                kind = "no_env" if "No module named 'langgraph'" in text else "build_failed"
                if job.code == 3 and "cannot write the map" in text:
                    kind = "read_only"
                e["error"] = {
                    "kind": kind,
                    "message": {
                        "build_failed": "그래프를 불러오지 못했습니다.",
                        "no_env": "이 Python 에는 langgraph 가 설치돼 있지 않습니다.",
                        "read_only": "이 폴더에 지도를 저장할 수 없습니다.",
                    }[kind],
                    "traceback": "\n".join(tail[-40:]),
                }
            self.save()
        self.check(job.path)

    def set_options(self, path: str, python: str | None, target: str | None) -> dict:
        with self.lock:
            busy = self._free_for(path)
            if busy:
                return {"error": busy}
            e = self.entry(path)
            if target is not None:
                e["target"] = target or None
            if python == "":
                e["python"] = None  # back to auto-detect
            e.pop("error", None)
            self.save()
            # a new python is checked by the probe (it may live in a slow folder too)
            self._probe(path, "build", python=python or None)
        return {"ok": True}

    def sync(self, path: str, python: str | None = None, build: bool = False) -> dict:
        if not _uv():
            return {"error": "환경 설치에는 uv 가 필요합니다. https://docs.astral.sh/uv/ 의 한 줄로 설치하고 앱을 다시 실행하세요. 이미 만든 환경이 있으면 그 폴더를 선택해도 됩니다."}
        if python is not None and not re.fullmatch(r"[\w.+-]{1,32}", python):
            return {"error": f"Python 버전이 올바르지 않습니다: {python}"}
        with self.lock:
            busy = self._free_for(path)
            if busy:
                return {"error": busy}
            return self._start_sync(path, python, build)

    def _start_sync(self, path: str, python: str | None = None, build: bool = False) -> dict:
        """Lock held. Picks the Python on purpose when this app makes the environment."""
        root, e = Path(path), self.entry(path)
        if python:  # 다른 Python 버전으로 다시
            auto = pyver.choose(root)
            alts = [v for v in [auto["version"], *auto["alts"]] if v != python][:2]
            choice: dict | None = {"version": python, "why": "직접 선택한 버전", "alts": alts}
        elif (root / ".venv").exists() and not e.get("py_choice"):
            choice = None  # the user's own .venv: keep its Python
        else:
            choice = pyver.choose(root)
        cmd = sync_command(_uv() or "uv", root, choice and choice["version"], build)
        if not cmd:
            return {"error": "설치 파일(pyproject.toml · requirements.txt · langgraph.json dependencies)이 없어 설치할 수 없습니다."}  # noqa: E501
        e["py_choice"] = choice
        e.pop("error", None)
        self.save()
        plan = install_plan(root) or ("", None)
        title = "uv sync" if plan[1] is None else f"uv pip install {' '.join(plan[1])}"
        title += f" --python {choice['version']}" if choice else ""
        title += "  (소스 빌드 허용)" if build else "  (wheel 만 먼저, 안 되면 소스 빌드 허용)"
        # a retry that asked for source builds gets 3x the time: compiling is the point
        limit = SYNC_TIMEOUT * (3 if build else 1)
        self.job = Job("sync", path, cmd, path, on_done=self._synced, title=title, timeout=limit)
        return {"ok": True}

    def _synced(self, job: Job) -> None:
        """Installed or not, the map is drawn next: the static analysis needs no environment.
        A failed install is kept as ``env_issue`` (a notice on the map, not a blocking screen)."""
        with self.lock:
            e = self.entry(job.path)
            e.pop("error", None)
            if job.code != 0:
                choice = e.get("py_choice") or {}
                e["env_issue"] = self._env_failed(job, choice.get("version"), choice.get("alts") or [])
            else:
                e.pop("env_issue", None)
            self.save()
            first = e.get("source") == "remote" and not e.get("remote")  # a fresh clone
        threading.Timer(0.2, self.refresh if first else self.build, args=(job.path,)).start()

    def _env_failed(self, job: Job, py: str | None, alts: list[str]) -> dict:
        """Why uv could not make the project's environment, for the bell and its dialog."""
        issue = {
            "kind": "sync_failed",
            "at": time.time(),
            "python": py,
            "alts": alts or [v for v in pyver.ORDER[:3] if v != py][:2],
            "minutes": round(job.seconds / 60, 1),
            "manifest": (install_plan(Path(job.path)) or ("설치 파일",))[0],
            **envfail.classify(job.log, job.timed_out, _needs_build(job.log)),
            "free_mb": shutil.disk_usage(self.home).free >> 20,
            "log": "\n".join([ln for ln in job.log if ln.strip()][-80:]),
        }
        need = issue.get("requires")
        if need:  # Python versions the project / package allows, best wheel coverage first
            issue["alts"] = [v for v in pyver.ORDER if v != py and pyver.allows(need, v)][:2]
        return issue

    # ---- open a repo by URL: ls-remote -> branch -> shallow clone -> check -> sync -> map
    def clone(self, url: str, branch: str) -> dict:
        url = repo_url(url) or ""
        if not url:
            return {"error": "원격 저장소 주소가 올바르지 않습니다."}
        if not gitsync.BRANCH_OK.match(branch or ""):
            return {"error": f"브랜치 이름이 올바르지 않습니다: {branch}"}
        dest = clone_dir(self.home, url)
        path = str(dest)
        with self.lock:
            busy = self._free_for(path)
            if busy:
                return {"error": busy}
            self.blocked = None
            e = self.entry(path)
            self.recent.remove(e)
            self.recent.insert(0, e)
            if branch != e.get("branch"):
                e.pop("remote", None)
            e.update(
                source="remote",
                branch=branch,
                clone_url=url,
                repo_name=repo_name(url),
                opened_at=_now(),
            )
            e.pop("git_error", None)
            e.pop("error", None)
            self.current = path
            self.sig = self.built_sig = None
            self.save()
            if (dest / ".git").exists():  # opened before: the remote mode's 새로고침 does the rest
                self._fetch(path)
                return {"ok": True, "path": path}
            dest.parent.mkdir(parents=True, exist_ok=True)
            shallow = ["--depth", "1", "--single-branch", "--no-tags"]
            cmd = [*gitsync.GIT, "clone", *shallow, "--branch", branch, "--progress", url, path]
            title = f"git clone --depth 1 --branch {branch} {url}"
            self.job = Job(
                "clone", path, cmd, str(self.home), self._cloned, title=title, env=gitsync.ENV
            )
        return {"ok": True, "path": path}

    def _drop_clone(self, path: str, blocked: dict) -> None:
        self.recent = [x for x in self.recent if x["path"] != path]
        if self.current == path:
            self.current = None
        self.blocked = blocked
        self.save()
        shutil.rmtree(path, ignore_errors=True)

    def _cloned(self, job: Job) -> None:
        with self.lock:
            e = self.entry(job.path)
            name, url = e.get("repo_name"), e.get("clone_url")
            if job.code != 0:
                err = gitsync.classify("\n".join(job.log[1:]))
                self._drop_clone(
                    job.path, {"kind": "clone_failed", "name": name, "url": url, **err}
                )
                return
            hit = presence.find_langgraph(job.path)  # before any install
            if hit["found"] is False:
                blocked = {
                    "kind": "no_langgraph",
                    "name": name,
                    "url": url,
                    "checked": hit["checked"],
                }
                self._drop_clone(job.path, blocked)
                return
            if not (_uv() and self._start_sync(job.path).get("ok")):
                self._fetch(job.path)

    def clone_local(self, path: str, dest_parent: str) -> dict:
        """A URL-opened project, cloned (full) into a folder the user chose, then opened."""
        e = next((x for x in self.recent if x["path"] == path), None)
        if not e or not e.get("clone_url"):
            return {"error": "원격 주소로 연 프로젝트가 아닙니다."}
        dest = Path(dest_parent, e.get("repo_name") or "repo")
        if dest.exists():
            return {"error": f"이미 있는 폴더입니다: {dest}"}
        with self.lock:
            if self._busy():
                return {"error": "다른 작업이 진행 중입니다."}
            cmd = [*gitsync.GIT, "clone", "--progress", "--branch", e["branch"], e["clone_url"], str(dest)]
            title = f"git clone --branch {e['branch']} {e['clone_url']}"
            done = lambda j: j.code == 0 and self.open(str(dest), "clone-local")  # noqa: E731
            self.job = Job(
                "clone", str(dest), cmd, str(self.home), done, title=title, env=gitsync.ENV
            )
        return {"ok": True, "path": str(dest)}

    def cancel(self) -> dict:
        with self.lock:
            j = self.job
            if not j or not j.running:
                return {"ok": True}
            j.cancel()
            self.entry(j.path).pop("auto_run", None)
            if j.kind == "probe" and j.path == self.current:
                info = self.info.get(j.path) or {}
                if not info.get("map"):
                    self.current = None  # nothing to show for it: back to the start screen
        return {"ok": True}

    def forget(self, path: str, values: bool | None = None) -> dict:
        """Drop a project from the list *and* everything the app cached for it, so opening
        it again builds a fresh map. The user's folder keeps its code, .venv and .git:
        only the generated map files in its .langgraph-swagger/ go (build.json, the
        remembered graph choice, and inbox.jsonl stay). Values typed for a run and kept in the
        Keychain are asked about first (``values`` None -> ``ask``)."""
        if values is None and self.runs.settings(path)["keep"]:
            return {"ask": "keychain" if secretstore.keychain() else "file"}
        with self.lock:
            if self.job and self.job.running and self.job.path == path:
                self.job.cancel()  # its on_done would put the entry (and a map) back
            self.recent = [e for e in self.recent if e["path"] != path]
            if self.current == path:
                self.current = None
                self.sig = self.built_sig = None
            for d in (self.info, self.cands, self.checks):
                d.pop(path, None)
            self.save()
            self.db.drop(path)
            for x in self.makers:  # its 상세설명 documents and AI 예시, and one being made
                x.forget(path)
            from langgraph_swagger import dbschema, dbsizes

            dbsizes.forget(self.home, path)  # table sizes kept on this computer
            dbschema.forget(self.home, path)  # and what its databases look like
            self.chat.forget(path)  # its chat history and Claude Code sessions go with it
            # renamed away at once (same volume): a reopen right after must not find them
            own_clone = Path(path).parent == self.home / "repos"  # opened by URL
            folders = [gitsync.checkout_dir(self.home, path), trace_checkout(self.home, path)]
            folders += [Path(path)] * own_clone
            tracemod.forget(self.home, path)  # imported traces are this project's: they go too
            self.runs.forget(path, values is not False)  # so are its runs and what it was allowed
            trash = [t for t in (_to_trash(self.home, p) for p in folders) if t]
            cleared = [str(t) for t in trash]
            trash.append(own_env(Path(path)))  # the environment uv made for it
            if not own_clone:  # a slow (iCloud) folder must not hold the request
                cleared += _with_timeout(lambda: _clear_map(Path(path)), 3, [])
        threading.Thread(target=_empty_trash, args=(trash,), daemon=True).start()
        applog(f"forget {path}: cleared {cleared}")
        return {"ok": True, "cleared": len(cleared)}

    def upgrade(self) -> dict:
        return self.updater.request()

    # ---- remote branch mode (the user's folder is never pulled into; see gitsync)
    def set_source(self, path: str, source: str, branch: str | None) -> dict:
        if source not in ("local", "remote"):
            return {"error": "bad source"}
        if branch is not None and not gitsync.BRANCH_OK.match(branch):
            return {"error": f"브랜치 이름이 올바르지 않습니다: {branch}"}
        with self.lock:
            busy = self._free_for(path)
            if busy:
                return {"error": busy}
            e = self.entry(path)
            if branch and branch != e.get("branch"):
                e["branch"] = branch
                e.pop("remote", None)  # another branch: its checkout head is unknown
            if source == "remote" and not e.get("branch"):
                return {"error": "먼저 원격 브랜치를 선택하세요."}
            e["source"] = source
            e.pop("git_error", None)
            self.sig = self.built_sig = None
            self.save()
            if source == "remote":
                self._fetch(path)
            else:
                self._probe(path, "open")
        return {"ok": True}

    def refresh(self, path: str, auto: bool = False) -> dict:
        with self.lock:
            e = self.entry(path)
            if auto:  # the page asks once the user is idle (it knows what is open)
                if self._busy():
                    return {"error": "busy"}
                if not self.prefs.get("auto_apply_remote", True) or e.get("source") != "remote":
                    return {"error": "off"}
                if not e.get("behind") or e.get("auto_error"):
                    return {"error": "nothing new"}
            busy = self._free_for(path)
            if busy:
                return {"error": busy}
            if not e.get("branch"):
                return {"error": "먼저 원격 브랜치를 선택하세요."}
            if auto:
                e["auto_run"] = {"new": e.get("remote_new") or [], "at": time.time()}
            else:
                e.pop("auto_run", None)
                e.pop("auto_error", None)
            self._fetch(path)
        return {"ok": True}

    def _auto_end(self, job: Job) -> None:
        """The last step of an auto-apply: an error goes to the merge line (never the lock
        card or the git popup), success leaves a short "#N 외 M개 반영됨"."""
        with self.lock:
            e = self.entry(job.path)
            run = e.get("auto_run")
            nxt = self.job
            if not run or (nxt is not job and nxt and nxt.running and nxt.path == job.path):
                return  # not an auto-apply, or its next step is running
            e.pop("auto_run")
            err = e.pop("git_error", None) or e.pop("error", None)
            if err:
                e["auto_error"] = {**err, "new": run["new"], "at": time.time()}
            else:
                e["auto_applied"] = {
                    "new": run["new"],
                    "short": e.get("map_short"),
                    "at": time.time(),
                }
            self.save()

    def _fetch(self, path: str) -> None:
        e = self.entry(path)
        co = gitsync.checkout_dir(self.home, path)
        cmd = [
            sys.executable,
            "-m",
            "langgraph_swagger.gitsync",
            path,
            "--branch",
            e["branch"],
            "--co",
            str(co),
        ]
        title = f"git fetch origin {e['branch']}  (지도용 체크아웃 → origin/{e['branch']})"
        self.job = Job("fetch", path, cmd, str(self.home), on_done=self._fetched, title=title)
        self.job.quiet = "auto_run" in e

    def _fetched(self, job: Job) -> None:
        self._step_fetched(job)
        self._auto_end(job)

    def _step_fetched(self, job: Job) -> None:
        r = job.result
        with self.lock:
            e = self.entry(job.path)
            if not r or r.get("error"):
                e["git_error"] = (r or {}).get("error") or gitsync.classify("\n".join(job.log))
                self.save()
                return
            same = (e.get("remote") or {}).get("sha") == r["sha"]
            e["remote"] = {
                k: r[k] for k in ("sha", "short", "subject", "date", "author", "co_root")
            }
            e["fetched_at"] = _now()
            e["behind"], e["remote_new"] = 0, []
            e.pop("git_error", None)
            self.save()
            page = Path(r["co_root"], STATE_DIR, "index.html")
            # map_sha: the commit the map was last drawn from (a cancelled or failed build
            # leaves it behind the checkout, so 새로고침 must rebuild even with nothing new)
            drawn = e.get("map_sha", r["sha"]) == r["sha"]
            if same and drawn and page.exists() and not e.get("error"):
                self.check(job.path)
                return  # remote has nothing new: the map is already of this commit
            self._probe(job.path, "build")

    def check_remote(self, path: str) -> None:
        """Background: fetch and count commits the map has not seen (the 새 커밋 dot)."""
        e = self.entry(path)
        co_root = (e.get("remote") or {}).get("co_root")
        if not co_root or not e.get("branch"):
            return
        e["remote_checked_at"] = time.time()
        r = gitsync.behind(gitsync.checkout_dir(self.home, path), e["branch"])
        with self.lock:
            if "error" in r:
                e["remote_check_error"] = r["error"]
            else:
                e.pop("remote_check_error", None)
                if r["behind"] != e.get("behind"):
                    e.pop("auto_error", None)  # more merges came in: auto-apply may try again
                e["behind"], e["remote_new"] = r["behind"], r["new"]

    def check_local(self, path: str) -> None:
        """Background (local mode): quiet ``git fetch`` and how far the folder is behind
        origin/<its branch> (the "N개 뒤처짐 · 최신 받기" chip)."""
        r = gitsync.local_behind(path)
        with self.lock:
            e = self.entry(path)
            if r is None:
                e.pop("local_sync", None)
            else:
                e["local_sync"] = {**r, "at": time.time()}

    def pull_local(self, path: str) -> dict:
        """최신 받기 / 내 작업 폴더도 pull: ff-only, clean folder on the same branch only.
        Local mode redraws at once (the map is of this folder)."""
        e = self.entry(path)
        local = e.get("source", "local") != "remote"
        branch = (e.get("local_sync") or {}).get("branch") if local else e.get("branch")
        if not branch:
            branch = (gitsync.info(path).get("local_branch") or "") if local else ""
        r = gitsync.pull_local(path, branch or "")
        if r.get("ok") and local:
            with self.lock:
                ls = e.get("local_sync")
                if ls:
                    ls.update(behind=0, new=[])
            self.build(path)
            threading.Thread(target=self.check_local, args=(path,), daemon=True).start()
        return r

    def gh_login(self, path: str) -> dict:
        gh = gitsync.gh_path()
        if not gh:
            return {"error": "GitHub CLI(gh) 가 없습니다."}
        with self.lock:
            busy = self._free_for(path)
            if busy:
                return {"error": busy}
            cmd = [gh, "auth", "login", "--web", "--git-protocol", "https", "-h", "github.com"]
            # no tty: gh prints the one-time code and polls; the app opens the browser itself
            env = {"GH_BROWSER": "true", "BROWSER": "true", "GH_PROMPT_DISABLED": "1"}
            self.job = Job("login", path, cmd, str(self.home), on_done=self._logged_in, env=env)
        return {"ok": True}

    def _logged_in(self, job: Job) -> None:
        if job.code != 0:
            return
        gh = gitsync.gh_path()
        if gh:
            subprocess.run(
                [gh, "auth", "setup-git", "-h", "github.com"], capture_output=True, timeout=30
            )
        if not job.path:  # from the "원격 레포 열기" dialog: it retries ls-remote itself
            return
        with self.lock:
            e = self.entry(job.path)
            e.pop("git_error", None)
            if e.get("source") == "remote" and e.get("branch"):
                self._fetch(job.path)  # retry what failed

    def remote(self, e: dict) -> codehost.Remote | None:
        root = code_root(e)
        if root not in self.remotes:  # ponytail: per run; a changed origin needs an app restart
            self.remotes[root] = codehost.remote_of(root)
        return self.remotes[root]

    def refactor_issue(self, path: str, body: dict) -> dict:
        """draft (title/body + how to file + duplicate) / create (confirmed text) / forget."""
        from langgraph_swagger import refactor_issue as ri

        e = self.entry(path) or {}
        r, store = self.remote(e), ri.Store(self.home)
        client = self.collab.client(r) if r and not codehost.unsupported(r) else None
        act = body.get("action")
        if act == "draft":
            it = body.get("item") or {}
            if not re.match(r"^[a-z_]+:.+$", str(it.get("key") or "")):
                return {"error": "항목 키 형식이 아닙니다."}
            link, sha = ri.permalink(r, code_root(e), str(body.get("git") or ""), it.get("file") or "", it.get("line"))
            ctx = {"link": link, "commit": sha, "short": str(body.get("git") or ""), "version": version(),
                   "proves": str(body.get("proves") or ""), "before": str(body.get("before") or "")}  # fmt: skip
            out = ri.draft(r, client, store, it, ctx)
            if out["mode"] == "url":
                out["url"], out["cut"] = ri.new_issue_url(r, out["title"], out["body"] + "\n\n" + out["marker"])
            return out
        key = str(body.get("key") or "")
        if not re.match(r"^[a-z_]+:.+$", key):
            return {"error": "항목 키 형식이 아닙니다."}
        if act == "create":
            if not client:
                return {"error": "GitHub 에 연결되어 있지 않습니다. 설정 › GitHub 에서 연결하세요."}
            return ri.create(r, client, store, key, str(body.get("title") or ""), str(body.get("body") or ""))
        if act == "forget" and r:  # the issue was deleted / moved: let the button file again
            store.put(r, key, None)
            return {"ok": True}
        return {"error": "no such action"}

    def inspection_issue(self, path: str, body: dict) -> dict:
        """plan (drafts + duplicates + how to file) / create (one issue: a finding or the summary) / forget."""
        from langgraph_swagger import inspection_issue as ii
        from langgraph_swagger import refactor_issue as ri

        e = self.entry(path) or {}
        r, store = self.remote(e), ri.Store(self.home)
        client = self.collab.client(r) if r and not codehost.unsupported(r) else None
        act, git = body.get("action"), str(body.get("git") or "")
        if act == "plan":
            items = [i for i in body.get("items") or [] if isinstance(i, dict) and ii.KEY_RE.match(str(i.get("key") or ""))
                     and (i.get("rule") in ii.inspection.RULES
                          or i.get("rule") in ii.refactor.RULES)][:200]  # fmt: skip
            if not items:
                return {"error": "선택한 항목이 없습니다."}
            ctxs = {}
            for it in items:
                link, sha = ri.permalink(r, code_root(e), git, it.get("file") or "", it.get("line"))
                ctxs[it["key"]] = {"link": link, "commit": sha}
            ctx = {"short": git, "version": version(), "commit": next((c["commit"] for c in ctxs.values() if c["commit"]), "")}
            out = ii.plan(r, client, store, items, ctxs, ctx)
            if out["mode"] == "url":
                out["url"], out["cut"] = ri.new_issue_url(r, out["summary"]["title"], out["summary"]["body"]
                                                          + "\n\n" + "\n".join(ii.marker(i["key"]) for i in items))  # fmt: skip
            return out
        keys = [str(k) for k in body.get("keys") or [] if ii.KEY_RE.match(str(k))][:200]
        if act == "create":
            if not client or not keys:
                return {"error": "GitHub 에 연결되어 있지 않습니다. 설정 › GitHub 에서 연결하세요." if not client else "항목 키가 없습니다."}
            sev = str(body.get("severity") or "")
            return ii.create(r, client, store, keys, str(body.get("title") or ""), str(body.get("body") or ""), sev)
        if act == "forget" and r:
            for k in keys:
                store.put(r, k, None)
            return {"ok": True}
        return {"error": "no such action"}

    def gh_install(self, path: str) -> dict:
        with self.lock:
            busy = self._free_for(path)
            if busy:
                return {"error": busy}
            cmd = ["/bin/sh", "-c", gitsync.GH_INSTALL]
            self.job = Job("install", path, cmd, str(self.home), title="GitHub CLI(gh) 설치")
        return {"ok": True}

    # ---- background loop: status checks, stall watch, auto-rebuild
    def run_page(self, path: str) -> bytes | None:
        """The current map as the run screen. Only this page holds the token the /api/run/* requests need."""
        from langgraph_swagger.render import render_html

        model = _read_json(Path(code_root(self.entry(path)), STATE_DIR, "model.json"), None)
        if not model:
            return None
        model["meta"]["project"] = project_name(self.entry(path))
        read = lambda n: resources.files("langgraph_swagger").joinpath(n).read_text("utf-8")  # noqa: E731
        none = {"id": "", "question": "", "observations": [], "input": None, "timestamp": "", "release": None, "sha": None, "sha_from": None}
        data = {"replay": tracemod.build(none, model), "meta": {"id": "", "trace_id": "", "question": "", "ai": False}, "run": self.runs.token}
        html = render_html(model).replace("/*__TRACE__*/null", json.dumps(data, ensure_ascii=False, default=str).replace("</", "<\\/"))
        return html.replace("/*__RUN_JS__*/", read("run_view.js").replace("/*__RUN_ENV_JS__*/", read("run_env.js"))).replace("</head>", "<link rel='stylesheet' href='/code_view.css'><style>" + read("run_view.css") + "</style></head>", 1).replace("</body>", "<script src='/code_view.js'></script><script src='/code_goto.js'></script></body>", 1).encode()

    # ---- trace replay (recorded runs laid over the map; nothing is executed, see trace.py)
    def keep_days(self) -> int:
        return int(self.prefs.get("trace_keep_days", tracemod.KEEP_DAYS))

    def trace_sweep(self) -> None:
        n = tracemod.sweep(self.home, self.keep_days())
        if n:
            applog(f"trace: deleted {n} imported trace(s) older than {self.keep_days()} days")

    def trace_list(self, path: str) -> dict:
        self.trace_sweep()
        items = [m for m in tracemod.listing(self.home, path) if m.get("source") != "run"]  # runs have their own list
        for m in items:
            m["busy"] = self.tr_busy.get(f"{path}|{m['id']}")
        return {"traces": items, "keep_days": self.keep_days()}

    def trace_import(self, path: str, body: dict) -> dict:
        u = str(body.get("url") or "").strip().strip('"')
        if u and not re.match(r"https?://", u, re.I):  # a trace.json path pasted in the address box
            body = {**body, "url": None, "file": u}
        try:
            if body.get("url"):
                base, tid = tracemod.parse_url(str(body["url"]))
                host = urlparse(base).netloc
                given = body.get("pk") and body.get("sk")
                keys = (str(body["pk"]).strip(), str(body["sk"]).strip()) if given else tracemod.keys_get(host)
                if not keys:
                    return {"need_keys": True, "host": host}
                text, source = tracemod.fetch(base, tid, *keys), f"url:{host}"
                if given:  # kept only once they worked
                    tracemod.keys_set(host, *keys)
            elif body.get("file"):
                f = Path(str(body["file"])).expanduser()
                if f.suffix.lower() != ".json" or not f.is_file():
                    return {"error": "trace.json 파일을 선택하세요."}
                if f.stat().st_size > TRACE_MAX:
                    return {"error": "파일이 너무 큽니다 (32MB 까지)."}
                text, source = f.read_text("utf-8"), "file"
            else:
                text, source = str(body.get("content") or ""), "file"
            tr = tracemod.parse(text)
        except tracemod.TraceError as e:
            return {"error": str(e)}
        except (OSError, UnicodeDecodeError) as e:
            return {"error": f"파일을 읽지 못했습니다: {e}"}
        meta = tracemod.save(self.home, path, text, tr, source)
        applog(f"trace: imported {meta['id']} ({source}, {meta['steps']} node runs) for {path}")
        self.trace_verify(path, meta["id"])
        return {"ok": True, "trace": meta}

    def trace_keys(self, url: str) -> dict:
        try:
            base, _ = tracemod.parse_url(url)
        except tracemod.TraceError as e:
            return {"error": str(e)}
        host = urlparse(base).netloc
        k = tracemod.keys_get(host)
        return {"host": host, "keys": tracemod.masked(k[0]) if k else None}

    def trace_update(self, path: str, tid: str, **kw) -> dict:
        m = tracemod.read_meta(self.home, path, tid)
        if not m:
            return {"error": "trace 를 찾지 못했습니다. 목록에서 다시 선택하세요."}
        m.update(kw)
        tracemod.write_meta(self.home, path, m)
        if "pin" in kw:  # a commit picked by hand: check and draw that one
            self.trace_verify(path, tid)
        return {"ok": True, "trace": m}

    def trace_verify(self, path: str, tid: str) -> None:
        key = f"{path}|{tid}"
        if key in self.tr_busy:
            return
        self.tr_busy[key] = "버전 확인 중"
        threading.Thread(target=self._trace_verify, args=(path, tid, key), daemon=True).start()

    def _trace_verify(self, path: str, tid: str, key: str) -> None:
        t0 = time.time()
        try:
            v = self._trace_version(path, tid, key)
        except Exception as exc:
            v = {"kind": "error", "error": str(exc)[-400:]}
        m = tracemod.read_meta(self.home, path, tid)
        if m:
            m["version"] = {**v, "seconds": round(time.time() - t0, 1), "at": time.time()}
            tracemod.write_meta(self.home, path, m)
        self.tr_busy.pop(key, None)
        applog(
            f"trace: {tid} version {v.get('kind')} {v.get('short') or ''} {v.get('error') or ''}"
        )

    def _trace_version(self, path: str, tid: str, key: str) -> dict:
        """Which commit's map to replay on (the trace's SHA, a pick, or the estimate), and draw it."""
        e = dict(self.entry(path))
        cwd = code_root(e)
        tr = tracemod.load(self.home, path, tid)
        meta = tracemod.read_meta(self.home, path, tid) or {}
        cur_model = _read_json(Path(cwd, STATE_DIR, "model.json"), None)
        if not cur_model:
            return {"kind": "error", "error": "지도가 아직 없습니다. 지도를 먼저 그리세요."}
        try:
            top = tracemod.git(cwd, "rev-parse", "--show-toplevel").strip()
            head = tracemod.git(cwd, "rev-parse", "HEAD").strip()
        except (RuntimeError, OSError, subprocess.TimeoutExpired):
            return {
                "kind": "nogit",
                "map": "current",
                "note": "git 저장소가 아니라 지금 지도로 재생합니다.",
            }
        sub = os.path.relpath(Path(cwd).resolve(), Path(top).resolve()).replace(os.sep, "/")
        sub = "" if sub == "." else sub
        ref = f"origin/{e['branch']}" if e.get("source") == "remote" and e.get("branch") else "HEAD"
        cache = tracemod.store_dir(self.home, path) / "skel"
        r = tracemod.build(tr, cur_model)
        note = None
        if meta.get("pin"):
            c = tracemod.commit_info(cwd, meta["pin"])
            v = {"kind": "pick", "commit": c} if c else None
            if not c:
                note = f"선택한 커밋 {meta['pin'][:7]} 을 찾지 못했습니다."
        else:
            v = None
        if not v and tr["sha"]:
            c = tracemod.commit_info(cwd, tr["sha"])
            if not c and e.get("source") == "remote":  # not fetched yet: one more try
                with contextlib.suppress(Exception):
                    tracemod.git(cwd, "fetch", "--quiet", "origin", timeout=60)
                c = tracemod.commit_info(cwd, tr["sha"])
            if c:
                v = {"kind": "same", "commit": c}
            else:
                note = f"trace 의 {tr['sha_from']} 커밋 {tr['sha'][:7]} 을 이 저장소에서 찾지 못해 추정했습니다."
        if not v:
            self.tr_busy[key] = "커밋 대조 중"
            target = e.get("target") or (load_build_json(Path(path)).get("argv") or [""])[0]
            v = tracemod.estimate(
                r, cwd, ref, sub, target, cache, (head, tracemod.skeleton(cur_model))
            )
        c = v.get("commit")
        if not c:
            return {
                "kind": "none",
                "map": "current",
                "note": "비교할 커밋이 없어 지금 지도로 재생합니다.",
            }
        # the map of that commit: the current one, a cached one, or a build in a hidden checkout
        if c["sha"] == head:
            where = "current"
        else:
            self.tr_busy[key] = f"숨은 checkout 에서 {c['short']} 지도를 그리는 중"
            with self.tr_lock:
                where = self._trace_map(path, e, top, sub, c["sha"])
        model = cur_model if where == "current" else _read_json(Path(where), cur_model)
        chk = tracemod.compare(tracemod.skeleton(model), tracemod.walked(tracemod.build(tr, model)))
        res = v.get("result") or chk
        return {
            "kind": v["kind"] if v["kind"] != "same" or chk["ok"] else "same",
            "sha": c["sha"],
            "short": c["short"],
            "subject": c["subject"],
            "pr": c["pr"],
            "date": c["date"],
            "tried": v.get("tried"),
            "first": (v.get("first") or {}).get("short"),
            "from": tr["sha_from"],
            "note": note,
            "missing_nodes": chk["missing_nodes"],
            "missing_edges": chk["missing_edges"],
            "score": res.get("score"),
            "total": res.get("total"),
            "map": where,
            "ok": chk["ok"],
            "head": head[:7],
        }

    def _trace_map(self, path: str, e: dict, top: str, sub: str, sha: str) -> str:
        """Build the map of ``sha`` in this project's hidden trace checkout (cached per commit
        and app version), or reuse a cached map when the commits between touch nothing it
        was built from."""
        out = self._vmaps(path) / f"{sha}.json"
        if out.exists():
            return str(out)
        base = self._reuse(top, sha, out)
        if base == out:
            return str(out)
        co = trace_checkout(self.home, path)
        if (co / ".git").exists():
            tracemod.git(str(co), "checkout", "--quiet", "--detach", "--force", sha, timeout=120)
        else:
            co.parent.mkdir(parents=True, exist_ok=True)
            tracemod.git(
                top, "worktree", "add", "--quiet", "--detach", "--force", str(co), sha, timeout=120
            )
        root = co / sub if sub else co
        cmd = [
            sys.executable,
            "-m",
            "langgraph_swagger.app",
            "--probe",
            str(root),
            "--mode",
            "build",
            "--pyroot",
            path,
        ]
        # a target that moved (a package rename) is left out: the probe finds the graphs again
        if e.get("target") and target_here(root, e["target"]):
            cmd += ["--target", e["target"]]
        if e.get("python"):
            cmd += ["--python", e["python"]]
        pr = subprocess.run(cmd, capture_output=True, text=True, timeout=300, cwd=str(self.home))
        res = next(
            (
                json.loads(ln[8:])
                for ln in reversed(pr.stdout.splitlines())
                if ln.startswith("@result ")
            ),
            None,
        )
        if not res or res.get("error"):
            raise RuntimeError(
                (res or {}).get("error", {}).get("message") or "그래프를 찾지 못했습니다."
            )
        env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
        env.update({"LGS_MAP_NAME": project_name(e), "LGS_MAP_REF": sha[:7], "LGS_PAST_BUILD": "1"})
        # the project's .env (git never has it): same config as the current map, no retry
        env["LGS_DOTENV_DIR"] = path
        if base:  # no file the graph was drawn from changed: only the repo-wide scans run
            env["LGS_REUSE_GRAPH"] = str(base)
        elif _needs_stub([Path(code_root(e), STATE_DIR, "model.json"), *sorted(out.parent.glob("*.json"), key=lambda f: -f.stat().st_mtime)[:1]]):  # noqa: E501
            env["LGS_CONFIG_STUB"] = "1"  # its import needs fake config: skip the failing first try
        b = subprocess.run(
            build_command({"python": res["python"], "argv": res["build_argv"]}),
            capture_output=True,
            text=True,
            timeout=900,
            cwd=res["root"],
            env=env,
        )
        built = Path(res["root"], STATE_DIR, "model.json")
        if b.returncode or not built.exists():
            tail = (b.stderr or b.stdout).strip().splitlines()
            raise RuntimeError(
                "이 커밋의 지도를 그리지 못했습니다: " + (tail[-1] if tail else "빌드 실패")
            )
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(built, out.with_suffix(".tmp"))
        os.replace(out.with_suffix(".tmp"), out)
        return str(out)

    # ---- Versions (map comments, phase 2): maps of past commits, built on demand and cached
    def _vmaps(self, path: str) -> Path:
        """Past maps of this project, drawn by this app version and the way the current map is (another
        builder's map, or one from the source text beside an imported one, would make every diff noisy)."""
        way = "-static" if any(e["path"] == path and e.get("static") for e in self.recent) else ""
        return tracemod.store_dir(self.home, path) / "maps" / (re.sub(r"[^\w.+-]", "_", version()) + way)

    def _reuse(self, top: str, sha: str, out: Path) -> Path | None:
        """Look for a cached map to reuse for ``sha``. When the commits between touch none of
        its inputs (every file its build opened, every folder it listed) it is copied as the
        map of ``sha`` (returns ``out``). When they touch only what the repo-wide scans read
        (Infra, Refactoring), its graph part is still right: returns that map, for a build
        that skips the import. None: a full build."""
        have = [f.stem for f in out.parent.glob("*.json")] if out.parent.exists() else []
        if not have:
            return None
        lines = gitsync.out(gitsync.git(["-C", top, "show", "-s", "--format=%H %ct", sha, *have], timeout=20))  # noqa: E501
        at = dict(ln.split() for ln in lines.splitlines() if len(ln.split()) == 2)
        if sha not in at:
            return None
        near = sorted((c for c in have if c in at), key=lambda c: abs(int(at[c]) - int(at[sha])))
        graph = None
        for c in near[:6]:  # ponytail: the 6 nearest in time; a full search adds little
            m = _read_json(out.parent / f"{c}.json", None)
            inp = ((m or {}).get("meta") or {}).get("inputs")
            if not inp or not inp.get("graph"):
                continue
            ns = gitsync.git(["-C", top, "diff", "--name-status", "--no-renames", c, sha], timeout=30)  # noqa: E501
            if ns.returncode:
                continue
            if not vermod.touches(ns.stdout, inp):
                m["meta"]["git"] = sha[:7]
                m["meta"]["reused"] = {"from": c, "short": c[:7]}
                tmp = out.with_suffix(".tmp")
                tmp.write_text(json.dumps(m, ensure_ascii=False), "utf-8")
                os.replace(tmp, out)
                out.with_suffix(".reused").write_text(c[:7])  # for the list, without reading maps
                return out
            if graph is None and not vermod.touches(ns.stdout, inp["graph"]):
                graph = out.parent / f"{c}.json"
        return graph

    def version_model(self, path: str, sha: str) -> dict | None:
        e = self.entry(path)
        cwd = code_root(e)
        head = gitsync.out(gitsync.git(["-C", cwd, "rev-parse", "HEAD"], timeout=10))
        if sha and head.startswith(sha):
            return _read_json(Path(cwd, STATE_DIR, "model.json"), None)
        f = next(iter(sorted(self._vmaps(path).glob(f"{sha}*.json"))), None) if sha else None
        if f:
            vermod.touch(f)
        return _read_json(f, None) if f else None

    def sweep_maps(self, path: str, keep: set[str]) -> None:
        """Past maps of other app versions go; of ours, the 30 most recently used (and any version a
        comment points at) stay."""
        maps = self._vmaps(path)
        vermod.prune(maps)
        if maps.exists():
            vermod.sweep(maps, keep)

    def version_build(self, path: str, shas: list[str], low: bool = False) -> dict:
        """Queue the maps of ``shas`` (missing ones) for the hidden checkout. A click goes to
        the front of the queue (the build already running finishes: its map is cached); a
        prefetch (``low``) goes to the back and waits while the app builds the current map."""
        e = dict(self.entry(path))
        cwd = code_root(e)  # full SHAs: the cache is keyed by them
        full = [gitsync.out(gitsync.git(["-C", cwd, "rev-parse", "--verify", f"{x}^{{commit}}"], timeout=10)) for x in shas if x]  # noqa: E501
        todo = [x for x in dict.fromkeys(full) if x and not self.version_model(path, x)]
        if not todo:
            return {"ok": True, "ready": True}
        with self.lock:
            st = self.vbuild.get(path)
            if st and not st["done"]:
                q = st["queue"]
                if low:
                    new = [x for x in todo if x not in q and x != st.get("sha")]
                    q += new
                    st["low"] += new
                else:
                    st["queue"] = [x for x in todo if x != st.get("sha")] + [x for x in q if x not in todo]  # noqa: E501
                    st["low"] = [x for x in st["low"] if x not in todo]
                    st["cancel"] = False
                return {"ok": True}
            st = self.vbuild[path] = {"queue": todo, "low": list(todo) if low else [], "sha": None,
                                      "step": "", "since": time.time(), "done": False, "error": None,  # noqa: E501
                                      "failed": {}, "reused": [], "built": 0, "cancel": False}  # fmt: skip  # noqa: E501
        threading.Thread(target=self._version_run, args=(path, e, st), daemon=True).start()
        return {"ok": True}

    def _version_run(self, path: str, e: dict, st: dict) -> None:
        _, top, sub, _ = _ver_ctx(e)
        while True:
            with self.lock:
                if st["cancel"]:
                    st["queue"], st["low"] = [], []
                    st["error"] = "취소했습니다."
                if not st["queue"]:
                    st["done"], st["sha"] = True, None
                    break
                sha = st["queue"][0]
                if sha in st["low"] and self._busy():  # the current map first
                    st["step"] = "지금 지도를 그리는 동안 미리 그리기는 쉬어요"
                    pause = True
                else:
                    st["queue"].pop(0)
                    st["sha"], st["started"], pause = sha, time.time(), False
                    st["step"] = f"{sha[:7]} 지도 그리는 중"
            if pause:
                time.sleep(2)
                continue
            try:
                if not (self._vmaps(path) / f"{sha}.json").exists():
                    with self.tr_lock:
                        self._trace_map(path, e, top, sub, sha)
                    m = _read_json(self._vmaps(path) / f"{sha}.json", {})
                    if (m.get("meta") or {}).get("reused"):
                        st["reused"].append(sha)
                    else:
                        st["built"] += 1
            except (RuntimeError, OSError, subprocess.SubprocessError, ValueError) as ex:
                st["failed"][sha] = str(ex)
                st["error"] = str(ex)
            self.collab.ver += 1
        self.collab.ver += 1

    def prefetch(self, path: str, n: int = int(os.environ.get("LGS_PREFETCH", "10"))) -> None:
        """After the current map is ready: the newest ``n`` merges and the one before each,
        built in the background (newest first) so moving through Versions hits
        the cache."""
        if n <= 0:
            return
        try:
            e = self.entry(path)
            cwd, _, _, ref = _ver_ctx(e)
            rows = vermod.listing(cwd, ref, limit=n + 1)[: n + 1]
            if rows:
                self.version_build(path, [r["sha"] for r in rows], low=True)
        except (KeyError, OSError, subprocess.SubprocessError, ValueError):
            pass

    def version_page(self, path: str, sha: str) -> bytes | None:
        """A past version's map (read only): its own model, rendered with this app's template."""
        from langgraph_swagger.render import render_html

        model = self.version_model(path, sha)
        if not model:
            return None
        e = self.entry(path)
        c = tracemod.commit_info(code_root(e), sha) or {}
        model["meta"]["project"] = project_name(e)
        model["meta"].pop("history", None)
        model["meta"]["git"] = c.get("short") or sha[:7]
        model["meta"]["version_view"] = {"sha": c.get("sha", sha), "short": c.get("short", sha[:7]),
                                         "pr": c.get("pr"), "subject": c.get("subject")}  # fmt: skip  # noqa: E501
        html = render_html(model)
        tags = "<script src='/loading.js'></script>"
        tags += "<link rel='stylesheet' href='/collab.css'><script src='/collab.js'></script>"
        tags += "<link rel='stylesheet' href='/diffview.css'><script src='/diffview.js'></script>"
        tags += "<link rel='stylesheet' href='/changes.css'><script src='/changes.js'></script>"
        return html.replace("</body>", tags + "</body>", 1).encode()

    def trace_page(self, path: str, tid: str) -> bytes | None:
        """The map with one trace laid over it (served, never written to a map file)."""
        from langgraph_swagger.render import render_html

        e = self.entry(path)
        meta = tracemod.read_meta(self.home, path, tid)
        if not meta:
            return None
        v = meta.get("version") or {}
        cur = Path(code_root(e), STATE_DIR, "model.json")
        src = (
            Path(v["map"])
            if v.get("map") and v["map"] != "current" and Path(v["map"]).exists()
            else cur
        )
        model = _read_json(src, None) or _read_json(cur, None)
        if not model:
            return None
        model["meta"]["project"] = project_name(e)
        if src != cur:  # the commit the trace ran on: its merge line comes from the version check
            model["meta"].pop("history", None)
            model["meta"]["git"] = v.get("short") or model["meta"].get("git")
        r = tracemod.build(tracemod.load(self.home, path, tid), model)
        data = {"replay": r, "meta": meta, "keep_days": self.keep_days()}
        html = render_html(model).replace(
            "/*__TRACE__*/null",
            json.dumps(data, ensure_ascii=False, default=str).replace("</", "<\\/"),
        )
        return html.encode()

    def watch_forever(self) -> None:
        last_tick = 0.0
        while True:
            time.sleep(1.0)
            try:
                if self.job:
                    self.job.check_stall()
                now = time.time()
                for e in list(self.recent):
                    info = self.info.get(e["path"])
                    if not info or now - info.get("checked", 0) > 3:
                        self.check(e["path"])
                if now - last_tick >= POLL_SECONDS:
                    last_tick = now
                    self._tick()
                    self._remote_tick(now)
            except Exception as exc:  # never let the watcher die
                print(f"lgs app: watch: {exc}", file=sys.stderr)

    def _remote_tick(self, now: float) -> None:
        path = self.current
        e = next((x for x in self.recent if x["path"] == path), None)
        if not e or self._busy() or REMOTE_POLL_SECONDS <= 0:
            return
        if now - e.get("remote_checked_at", 0) < REMOTE_POLL_SECONDS:
            return
        e["remote_checked_at"] = now
        local = e.get("source", "local") != "remote"
        check = self.check_local if local else self.check_remote
        threading.Thread(target=check, args=(path,), daemon=True).start()

    def _tick(self) -> None:
        path = self.current
        if not path or self._busy() or self.built_sig is None:
            return
        if code_root(self.entry(path)) != path:
            return  # remote mode: the map follows origin, not saves in this folder
        if self.sig_check and self.sig_check.is_alive():
            return  # the last walk is still stuck on the filesystem
        box: list = []
        self.sig_check = threading.Thread(
            target=lambda: box.append(_signature(Path(path))), daemon=True
        )
        self.sig_check.start()
        self.sig_check.join(5)
        if not box:
            return
        sig = box[0]
        if sig != self.sig:
            self.sig, self.changed_at = sig, time.time()
            return
        if sig != self.built_sig and time.time() - self.changed_at >= DEBOUNCE_SECONDS:
            print(f"lgs app: change in {path}, rebuilding", file=sys.stderr)
            self.build(path)


def repo_url(raw: str) -> str | None:
    """A git URL to clone from what was pasted: ``owner/repo`` (GitHub), https, ssh, or an
    ssh host alias (``git@github-work:owner/repo.git``). Anything else (a path, ``ext::``,
    an option) is not one."""
    raw = (raw or "").strip().strip("'\"")
    if re.fullmatch(r"[\w.-]+/[\w.-]+", raw) and not raw.startswith((".", "-")):
        return f"https://github.com/{raw.removesuffix('.git')}.git"
    m = re.fullmatch(r"https?://github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?(?:/.*)?", raw)
    if m:  # a browser address (…/tree/main) works too
        return f"https://github.com/{m.group(1)}/{m.group(2)}.git"
    if re.fullmatch(r"(https?|ssh|git)://[\w.@:%-]+/[\w./~%-]+", raw):
        return raw
    if re.fullmatch(r"[\w.-]+@[\w.-]+:[\w./~-]+", raw):  # scp-like ssh, aliases included
        return raw
    return None


def repo_name(url: str) -> str:
    return re.sub(r"\.git$", "", url.rstrip("/").replace(":", "/").split("/")[-1]) or "repo"


MAP_FILES = ("index.html", "model.json")  # what a build writes; build.json is a choice


def _clear_map(root: Path) -> list[str]:
    """Remove the generated map in a project folder (never its code, .venv or .git)."""
    gone = []
    for name in MAP_FILES:
        p = root / STATE_DIR / name
        try:
            p.unlink()
            gone.append(str(p))
        except FileNotFoundError:
            pass
    return gone


def _to_trash(home: Path, p: Path) -> Path | None:
    """Rename an app-owned folder into <home>/trash (instant) for deleting in the background.
    A map checkout is a git worktree: its record in the user's repo goes too, and only it."""
    if not p.exists():
        return None
    try:  # a worktree's .git is a file: "gitdir: <repo>/.git/worktrees/<name>"
        line = (p / ".git").read_text("utf-8").strip()
    except OSError:  # a clone (.git is a folder) or a plain folder
        line = ""
    t = home / "trash" / f"{p.name}-{time.time_ns()}"
    t.parent.mkdir(parents=True, exist_ok=True)
    for left in range(29, -1, -1):  # Windows holds the folder of a program that was just ended for a moment
        try:
            p.rename(t)
            break
        except PermissionError as e:
            if not left:
                applog(f"could not clear {p}: {e.strerror}")
                return None
            time.sleep(0.1)
    admin = Path(line[len("gitdir: ") :]) if line.startswith("gitdir: ") else None
    if admin and admin.parent.name == "worktrees" and admin.is_dir():
        shutil.rmtree(admin, ignore_errors=True)  # = git worktree remove, without the wait
    return t


def target_here(root: Path, target: str) -> bool:
    """Does ``pkg.mod:attr`` (or a file target) exist under ``root``? An old commit may lack it."""
    t = target.split(":")[0]
    if t.endswith(".py") or "/" in t:
        return (root / t).exists()
    mod = t.replace(".", "/")
    return (root / f"{mod}.py").exists() or (root / mod / "__init__.py").exists()


def _ver_ctx(e: dict) -> tuple[str, str, str, str]:
    """(code root, repo top, sub dir, branch ref) for the Versions screen."""
    cwd = code_root(e)
    top = gitsync.out(gitsync.git(["-C", cwd, "rev-parse", "--show-toplevel"], timeout=10)) or cwd
    sub = os.path.relpath(Path(cwd).resolve(), Path(top).resolve()).replace(os.sep, "/")
    ref = f"origin/{e['branch']}" if e.get("source") == "remote" and e.get("branch") else "HEAD"
    return cwd, top, "" if sub == "." else sub, ref


def _needs_stub(maps: list[Path]) -> bool:
    """Did the latest build of this project need fake config values to import?"""
    return any((_read_json(f, {}).get("meta") or {}).get("config_stub") for f in maps if f.exists())


def trace_checkout(home: Path, path: str) -> Path:
    """The hidden worktree where a trace's commit is checked out to draw its map."""
    co = gitsync.checkout_dir(home, path)
    return co.with_name(co.name + "-trace")


def _empty_trash(trash: list[Path]) -> None:
    for t in trash:
        shutil.rmtree(t, ignore_errors=True)


def clone_dir(home: Path, url: str) -> Path:
    """Where a URL-opened repo lives: the app's folder, never the user's."""
    import hashlib

    return home / "repos" / f"{repo_name(url)}-{hashlib.sha1(url.encode()).hexdigest()[:8]}"


def code_root(e: dict) -> str:
    """Where the map's code lives: the project folder, or (remote mode) its map checkout."""
    co = (e.get("remote") or {}).get("co_root")
    return co if e.get("source") == "remote" and co else e["path"]


def goto_env(e: dict) -> dict:
    """The folders of the project's Python packages, for Cmd+click in the Code view (nothing is started)."""

    def find() -> str | None:
        py, _ = pick_python(Path(e["path"]), e.get("python"), load_build_json(Path(e["path"])))
        return py[0] if len(py) == 1 else None

    return goto.environment(code_root(e), find)


def _uv() -> str | None:
    return shutil.which("uv") or next(
        (
            str(p)
            for p in (Path.home() / ".local/bin/uv", Path.home() / ".cargo/bin/uv")
            if p.exists()
        ),
        None,
    )


def map_freshness(e: dict) -> dict | None:
    """Can the map on disk be shown as it is? ``{"ok": True, "sig": …}`` when no .py file changed
    since it was drawn, ``{"ok": False, "why": …}`` when it is stale, None when there is no map to
    trust (no map, an error, a map from before ``map_sig`` was kept and nothing to compare)."""
    root = Path(code_root(e))
    model = root / STATE_DIR / "model.json"
    if e.get("error") or not (root / STATE_DIR / "index.html").exists() or not model.exists():
        return None
    drawn = model.stat().st_mtime
    total, newest, changed = 0, 0.0, []
    # the same files as _signature (map_sig comes from it): .py alone counted infra files as deleted
    for f in itertools.chain(py_files(root), infra_files(root)):
        try:
            m = f.stat().st_mtime
        except OSError:
            continue
        total, newest = total + 1, max(newest, m)
        if m > drawn:
            changed.append(f.relative_to(root).as_posix())
    sig, old = (total, newest), e.get("map_sig")
    remote = e.get("source") == "remote" and (e.get("remote") or {}).get("co_root")
    why: dict = {}
    if remote and e.get("map_sha") and e["map_sha"] != e["remote"].get("sha"):
        why["commit"] = e["remote"].get("short") or e["remote"]["sha"][:7]
    if changed:
        why["changed"], why["count"] = sorted(changed)[:5], len(changed)
    # drawn by an older app: the code is the same but newer screens (Inspection…) need a redraw
    built = load_build_json(root).get("schema") or 0
    if built < SCHEMA:
        why["schema"] = [built, SCHEMA]
    if old and old[0] != total:
        why["files"] = [old[0], total]  # a .py file was added or deleted
    elif old and tuple(old) != sig and not changed:
        why["count"] = 0  # mtimes moved back (a checkout of older files)
    return {"ok": not why, "sig": sig, "why": why or None}


def _signature(root: Path) -> tuple:
    # ponytail: full walk each poll; fine for a few thousand files, use FSEvents/inotify past that
    total, newest = 0, 0.0
    for f in itertools.chain(py_files(root), infra_files(root)):
        try:
            newest = max(newest, f.stat().st_mtime)
        except OSError:
            continue
        total += 1
    return total, newest


def _walk_locate(name: str, children: list[str], depth: int = 4, budget: float = 3.0) -> list[str]:
    """Windows / Linux (no Spotlight): folders named ``name`` up to ``depth`` levels under
    the home folder (and OneDrive Desktop / Documents), hidden ones skipped.
    ponytail: a bounded walk; a big home may miss a deep folder, the path box covers it."""
    end, hits = time.monotonic() + budget, []
    starts = [Path.home(), *(Path.home() / "OneDrive" / d for d in ("Desktop", "Documents"))]
    for start in starts:
        if not start.is_dir():
            continue
        for top, dirs, _ in os.walk(start):
            if time.monotonic() > end:
                return hits
            dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("node_modules", "AppData", "__pycache__")]
            if len(Path(top).relative_to(start).parts) >= depth:
                dirs[:] = []
            if os.path.normcase(Path(top).name) == os.path.normcase(name):
                if all((Path(top) / c).exists() for c in children[:12]) and top not in hits:
                    hits.append(top)
    return hits


def locate(name: str, children: list[str]) -> list[str]:
    """Folders named ``name`` (Spotlight) that contain ``children``: a browser drop only
    gives the folder's name and listing, never its path."""
    if not name:
        return []
    if sys.platform != "darwin":
        return _walk_locate(name, children)
    q = name.replace("\\", "\\\\").replace('"', '\\"')
    try:
        out = subprocess.run(
            ["mdfind", "-onlyin", str(Path.home()),
             f'kMDItemFSName == "{q}" && kMDItemContentType == "public.folder"'],
            capture_output=True, text=True, timeout=4,
        ).stdout  # fmt: skip
    except (OSError, subprocess.SubprocessError):
        return []
    hits = []
    for line in out.splitlines():
        p = Path(line)
        if p.name == name and all((p / c).exists() for c in children[:12]):
            hits.append(line)
    return hits


# --------------------------------------------------------------------------- http
class _Handler(BaseHTTPRequestHandler):
    app: App
    port: int = 0
    stop: threading.Event
    restart: list

    def log_message(self, fmt: str, *args) -> None:
        return

    def _send(self, code: int, body: bytes, ctype: str = "application/json", extra: dict | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "SAMEORIGIN")  # no other site may put the app in a frame
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj: dict, code: int = 200) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode())

    def _local(self) -> bool:
        # Host check stops DNS rebinding; Origin check stops other sites posting.
        ok = {f"127.0.0.1:{self.port}", f"localhost:{self.port}"}
        if self.headers.get("Host") not in ok:
            return False
        if self.headers.get("Sec-Fetch-Site") not in (None, "same-origin", "none"):
            return False  # a page on another site, even a no-cors GET
        origin = self.headers.get("Origin")
        return origin is None or urlparse(origin).netloc in ok

    def _explain_ok(self, given: str = "") -> bool:
        given = self.headers.get("X-LGS-Explain") or given
        return secrets.compare_digest(given.encode("utf-8", "replace"), self.app.explain_token.encode())

    def _known(self, path: str) -> bool:
        return any(e["path"] == path for e in self.app.recent)

    def _entry(self, path: str) -> dict | None:
        return next((e for e in self.app.recent if e["path"] == path), None)

    def do_GET(self) -> None:
        if not self._local():
            self._send(403, b"forbidden", "text/plain")
            return
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        if q.get("path"):
            q["path"] = _norm_path(q["path"])
        if url.path in ("/", "/index.html"):
            page = resources.files("langgraph_swagger").joinpath("app.html").read_bytes()
            mode = self.app.prefs.get(
                "theme"
            )  # set before first paint: no flash of the wrong theme
            if mode in THEMES:
                page = page.replace(
                    b'<html lang="ko">', f'<html lang="ko" data-mode="{mode}">'.encode(), 1
                )
            if os.environ.get("LGS_FPS"):  # frame meter for perf work (see app.html)
                page = page.replace(b'<html lang="ko"', b'<html lang="ko" data-fps', 1)
            self._send(200, page, "text/html; charset=utf-8")
        elif url.path == "/api/ping":
            self._json({"app": "langgraph-swagger", "pid": os.getpid()})
        elif url.path == "/api/state":
            self._json(self.app.state())
        elif url.path == "/api/changelog":  # 업데이트 내역: the changelog inside the package (offline)
            self._json({**changelog.load(), "current": version()})
        elif url.path == "/map" and q.get("run") and self._known(q.get("path", "")):
            page = self.app.run_page(q["path"])
            self._send(200 if page else 404, page or "아직 지도가 없습니다".encode(), "text/html; charset=utf-8")
        elif url.path.startswith("/api/run/") and self._known(q.get("path", "")):
            self._json(*self.app.runs.route(url.path[9:], q["path"], self.headers.get("X-LGS-Run") or "", q, False))
        elif url.path.startswith("/api/explain/") and self._known(q.get("path", "")):
            # the document's frame cannot send a header: its address carries the token
            if not self._explain_ok(q.get("t", "") if url.path == "/api/explain/doc" else ""):
                self._json({"error": "이 앱의 지도 화면에서만 쓸 수 있습니다."}, 403)
            elif url.path == "/api/explain/state":
                self._json(self.app.explain.state(q["path"]))
            else:
                key = q.get("key", "")
                rec = self.app.explain.read(q["path"], key) if url.path == "/api/explain/doc" and explainmod.KEY.fullmatch(key) else None
                if rec:
                    self._send(200, explain_page.page(rec["doc"], q.get("theme", "")), "text/html; charset=utf-8", {"Content-Security-Policy": explain_page.CSP})
                else:
                    self._send(404, "문서가 없습니다".encode(), "text/plain; charset=utf-8")
        elif url.path == "/api/sse/state" and self._known(q.get("path", "")):
            if self._explain_ok():
                self._json(self.app.fill.state(q["path"]))
            else:
                self._json({"error": "이 앱의 지도 화면에서만 쓸 수 있습니다."}, 403)
        elif url.path == "/map" and q.get("trace") and self._known(q.get("path", "")):
            page = self.app.trace_page(q["path"], q["trace"])
            if page:
                self._send(200, page, "text/html; charset=utf-8")
            else:
                self._send(404, "trace 를 찾지 못했습니다".encode(), "text/plain; charset=utf-8")
        elif url.path == "/api/trace/list" and self._known(q.get("path", "")):
            self._json(self.app.trace_list(q["path"]))
        elif url.path == "/map" and q.get("ver") and self._known(q.get("path", "")):
            page = self.app.version_page(q["path"], q["ver"])
            if page:
                self._send(200, page, "text/html; charset=utf-8")
            else:
                self._send(404, "이 버전의 지도가 아직 없습니다".encode(), "text/plain; charset=utf-8")  # noqa: E501
        elif url.path == "/api/collab/data" and self._known(q.get("path", "")):
            size = lambda d: sum(f.stat().st_size for f in Path(d).rglob("*") if f.is_file()) if Path(d).exists() else 0  # noqa: E501, E731
            r = self.app.chat.repo(q["path"], code_root(self._entry(q["path"])))
            self._json({"collab_bytes": size(self.app.collab.dir), "maps_bytes": size(self.app._vmaps(q["path"])),  # noqa: E501
                        "chats": len(r.convs), "maps": len(list(self.app._vmaps(q["path"]).glob("*.json"))) if self.app._vmaps(q["path"]).exists() else 0})  # fmt: skip  # noqa: E501
        elif url.path == "/api/collab/version-diff" and self._known(q.get("path", "")):
            a, b = self.app.version_model(q["path"], q.get("a", "")), self.app.version_model(q["path"], q.get("b", ""))  # noqa: E501
            d = None
            if a and b:  # the Changes engine, plus the "unchanged" line Versions shows last
                d = changesmod.cached(self.app, q["path"], q.get("a", ""), q.get("b", ""))
            if d:
                d = {**d, "judge": None, "lines": d["lines"] + [{"kind": "keep", "text": d["keep"], "code": None}]}
            self._json(d or {"error": "두 버전의 지도가 아직 없습니다.", "need": "build"})
        elif url.path == "/api/logic" and self._known(q.get("path", "")):  # the order of decisions of a file's functions
            root, f = code_root(self._entry(q["path"])), q.get("file", "")
            fn = lambda: logic.answer(root, f, int(q["line"]) if q.get("line", "").isdigit() else None) if codeview.safe(root, f) else {"error": "프로젝트 밖의 파일입니다."}  # noqa: E731
            self._json(_with_timeout(fn, 60, {"error": "코드를 읽는 데 너무 오래 걸립니다."}))
        elif url.path.startswith(("/api/changes", "/api/logic/compare")) and self._known(q.get("path", "")):
            if url.path == "/api/changes" and not q.get("n"):  # the Versions list's first answer
                keep = {t["anchor"]["sha"] for t in (self.app.collab.state(self.app.remote(self._entry(q["path"]))).get("threads") or []) if t.get("anchor") and t["anchor"].get("sha")}  # noqa: E501
                self.app.sweep_maps(q["path"], keep)
            self._json(changesmod.route(self.app, url.path, q))
        elif url.path == "/api/collab/version-model" and self._known(q.get("path", "")):
            m = self.app.version_model(q["path"], q.get("sha", ""))
            self._json({"graphs": m["graphs"]} if m else {"error": "이 버전의 지도가 아직 없습니다.", "need": "build"})  # noqa: E501
        elif url.path == "/map" and self._known(q.get("path", "")):
            page = Path(code_root(self._entry(q["path"])), STATE_DIR, "index.html")
            if page.exists():
                codeview.warm(code_root(self._entry(q["path"])))
                body = map_page(page, self._entry(q["path"]))
                # map comments exist only in the app: a map file opened elsewhere never has them
                tags = b"<script src='/loading.js'></script>"  # the shared loading state (Versions, Changes)
                tags += b"<link rel='stylesheet' href='/collab.css'>"
                tags += b"<script src='/collab.js'></script>"
                # maps built before v1.19 lack the shared diff view: the app serves it with Changes
                tags += b"<link rel='stylesheet' href='/diffview.css'>"
                tags += b"<script src='/diffview.js'></script>"
                tags += b"<link rel='stylesheet' href='/changes.css'>"
                tags += b"<script src='/changes.js'></script>"
                tags += f"<script>window.LGS_EXPLAIN = '{self.app.explain_token}'</script>".encode()
                tags += f"<script>window.LGS_DB = '{self.app.db.token}'</script>".encode()
                tags += b"<link rel='stylesheet' href='/explain.css'>"  # Versions › 상세설명
                tags += b"<script src='/explain.js'></script>"
                tags += b"<link rel='stylesheet' href='/code_view.css'>"  # the Code view (⌘8)
                tags += b"<script src='/code_view.js'></script>"
                tags += b"<script src='/code_goto.js'></script>"  # Cmd+click in it
                tags += b"<link rel='stylesheet' href='/logic_view.css'>"  # the order of decisions in a function
                tags += b"<script src='/logic_view.js'></script>"
                body = body.replace(b"</body>", tags + b"</body>", 1)
                self._send(200, body, "text/html; charset=utf-8")
            else:
                self._send(404, "아직 지도가 없습니다".encode(), "text/plain; charset=utf-8")
        elif url.path in ("/api/tree", "/api/files", "/api/file", "/api/code/search") and self._known(
            q.get("path", "")
        ):
            e = self._entry(q["path"])
            root = code_root(e)
            if url.path == "/api/tree":
                fn = lambda: codeview.list_dir(root, q.get("dir", "").strip("/"))  # noqa: E731
            elif url.path == "/api/files":
                fn = lambda: {"files": codeview.all_files(root)}  # noqa: E731
            elif url.path == "/api/code/search":
                on = [q.get(k) == "1" for k in ("case", "word", "regex")]
                fn = lambda: codeview.search(root, q.get("q", ""), *on, page=q.get("page", ""))  # noqa: E731
            elif q.get("file", "").startswith("lib:"):  # a library's source, reached by Cmd+click
                fn = lambda: goto.read(root, goto_env(e), q["file"])  # noqa: E731
            else:
                fn = lambda: codeview.read(root, q.get("file", ""))  # noqa: E731
            # a slow (iCloud) file must not hold the request forever
            self._json(
                _with_timeout(fn, 20, {"error": "파일을 읽는 데 너무 오래 걸립니다 (iCloud?)."})
            )
        elif url.path in ("/api/code/def", "/api/code/refs", "/api/code/warm") and self._known(q.get("path", "")):
            e = self._entry(q["path"])
            root = code_root(e)
            num = lambda k: int(q[k]) if q.get(k, "").isdigit() and len(q[k]) < 9 else 0  # noqa: E731
            at = (q.get("file", ""), num("line"), num("col"), q.get("word", "")[:200])
            if url.path == "/api/code/warm":
                fn = lambda: goto.warm(root, goto_env(e)) or {"ok": True}  # noqa: E731
            elif url.path == "/api/code/def":
                fn = lambda: goto.definition(root, goto_env(e), *at, same=q.get("same") == "1")  # noqa: E731
            else:
                fn = lambda: goto.usages(root, goto_env(e), *at)  # noqa: E731
            self._json(_with_timeout(fn, 50, {"targets": [], "refs": [], "why": goto.NOT["slow"]}))
        elif url.path == "/api/collab/state" and self._known(q.get("path", "")):
            r = self.app.remote(self._entry(q["path"]))
            front, nav = q.get("front") != "0", q.get("nav") == "1"
            self._json(self.app.collab.state(r, front=front, nav=nav))
        elif url.path.startswith("/vendor/"):  # bundled mermaid + fonts (no CDN)
            from langgraph_swagger.render import vendor_file

            got = vendor_file(url.path[len("/vendor/"):])
            if got:
                self._send(200, got[0], got[1])
            else:
                self._send(404, b"not found", "text/plain")
        elif url.path in ("/chat.js", "/chat.css", "/update.js", "/update.css",
                          "/collab.js", "/collab.css", "/changes.js", "/changes.css",
                          "/diffview.js", "/diffview.css", "/loading.js",
                          "/home.js", "/home.css", "/notify.js", "/notify.css", "/tips.js",
                          "/code_view.js", "/code_view.css", "/code_goto.js", "/logic_view.js", "/logic_view.css",
                          "/explain.js", "/explain.css", "/explain_page.css"):  # fmt: skip
            body = resources.files("langgraph_swagger").joinpath(url.path[1:]).read_bytes()
            ctype = "text/javascript" if url.path.endswith(".js") else "text/css"
            self._send(200, body, ctype + "; charset=utf-8")
        elif url.path in ("/api/chat/state", "/api/chat/poll") and self._known(q.get("path", "")):
            r = self.app.chat.repo(q["path"], code_root(self._entry(q["path"])))
            if url.path == "/api/chat/poll":
                self.app.chat.wait(r, int(q.get("ver") or -1))
            st = self.app.chat.state(r, q.get("conv") or None)
            if url.path == "/api/chat/state":
                st.update(chat_extras(r, self.app.prefs))
            self._json(st)
        elif url.path == "/api/refactor/issues" and self._known(q.get("path", "")):
            from langgraph_swagger import refactor_issue

            r = self.app.remote(self._entry(q["path"]))
            c = self.app.collab.client(r) if r and not codehost.unsupported(r) else None
            self._json({"links": refactor_issue.Store(self.app.home).of(r), "mode": refactor_issue.how(r, c)[0]})
        elif url.path == "/api/inspection/ignore" and self._known(q.get("path", "")):
            from langgraph_swagger import inspection, osv

            db = osv.header(osv.db_path(str(self.app.home)))
            self._json({"ignore": inspection.load_ignore(q["path"]), "db": db})
        elif url.path == "/api/refactor/ignore" and self._known(q.get("path", "")):
            from langgraph_swagger import refactor

            # the repo file, newer than the saved map
            self._json({"ignore": refactor.load_ignore(q["path"])})
        elif url.path == "/api/git" and self._known(q.get("path", "")):
            i = gitsync.info(q["path"])
            i["gh_logged_in"] = gitsync.gh_logged_in(gitsync.gh_path()) if q.get("gh") else None
            self._json(i)
        else:
            self._send(404, b"not found", "text/plain")

    def do_POST(self) -> None:
        if not self._local():
            self._json({"error": "cross-origin request refused"}, 403)
            return
        length = int(self.headers.get("Content-Length") or 0)
        big = {"/api/trace/import": TRACE_MAX, "/api/collab/act": 2 << 20, "/api/inspection/export": 16 << 20, "/api/inspection/issue": 16 << 20, "/api/db/query": 256 << 10}  # a trace file; a region PNG (1 MB); the page's findings  # noqa: E501
        if length > big.get(urlparse(self.path).path, MAX_BODY):
            self._json({"error": "too large"}, 413)
            return
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            self._json({"error": "bad json"}, 400)
            return
        app, route, path = self.app, urlparse(self.path).path, str(body.get("path") or "")
        if path and route != "/api/open":  # open() resolves a typed path itself (~, relative, a git URL)
            path = body["path"] = _norm_path(path)
        if route.startswith("/api/run/"):  # starts a process: this app's run page only (its token), known projects only
            if self._known(path):
                self._json(*app.runs.route(route[9:], path, self.headers.get("X-LGS-Run") or "", body, True))
            else:
                self._json({"error": "모르는 프로젝트입니다."}, 404)
        elif route.startswith(("/api/explain/", "/api/sse/")):  # sends code to the user's AI: the map page only (its token), known projects only
            if not self._explain_ok():
                self._json({"error": "이 앱의 지도 화면에서만 쓸 수 있습니다."}, 403)
            elif self._known(path):
                name = route.rsplit("/", 1)[-1]
                self._json(*(sse_fill if route.startswith("/api/sse/") else explainmod).route(app, name, path, body))
            else:
                self._json({"error": "모르는 프로젝트입니다."}, 404)
        elif route.startswith("/api/db/"):  # opens a database: the map page only (its token), known projects only, never a GET
            if self._known(path):
                self._json(*app.db.route(route[8:], path, self.headers.get("X-LGS-DB") or "", body))
            else:
                self._json({"error": "모르는 프로젝트입니다."}, 404)
        elif route == "/api/data/sizes":  # sizes the user pasted and asked to keep (numbers only): the map page only (its token)
            from langgraph_swagger import dbsizes

            if self._explain_ok() and self._known(path):
                self._json(*dbsizes.route(app.home, path, body))
            else:
                self._json({"error": "이 앱의 지도 화면에서만 쓸 수 있습니다."}, 403)
        elif route == "/api/pick":
            prompt = str(body.get("prompt") or "LangGraph 프로젝트 폴더를 선택하세요")[:200]
            applog("picker (server): open")
            chosen, err = pick_folder(prompt)
            applog(f"picker (server): {err or chosen or 'cancelled'}")
            if err:
                self._json({"error": err})
            else:
                self._json(app.open(chosen, "picker-server") if chosen else {"cancelled": True})
        elif route == "/api/chat/screen":  # from `lgs mcp` (the engine's tools), token-checked
            self._json(
                app.chat.screen(path, str(body.get("token") or ""), body.get("action") or {})
            )
        elif route == "/api/chat/login":
            self._json(app.chat.start_login(body.get("provider")))
        elif route == "/api/chat/auth":
            self._json(app.chat.auth(fresh=True))
        elif route == "/api/chat/connect":  # the user's explicit provider choice
            self._json(app.chat.connect(str(body.get("provider") or "")))
        elif route == "/api/chat/disconnect":
            self._json(app.chat.disconnect())
        elif route == "/api/chat/account":  # Claude accounts: switch / add / edit / remove / confirm
            c, aid = app.chat, str(body.get("id") or "")
            if body.get("add"):
                self._json(c.add_account(str(body.get("label") or ""), str(body.get("color") or ""),
                                         bool(body.get("sso")), str(body.get("email") or "")))  # fmt: skip
            elif body.get("edit"):
                self._json(c.edit_account(aid, str(body.get("label") or ""), str(body.get("color") or "")))
            elif body.get("remove") and any(x.uses(aid) for x in app.makers):
                self._json({"error": "이 계정으로 AI 가 쓰는 중입니다. 끝난 뒤에 제거할 수 있습니다."})
            elif body.get("remove"):
                self._json(c.remove_account(aid))
            elif body.get("confirm"):
                self._json(c.confirm_account(aid))
            else:
                self._json(c.use_account(aid))
        elif (
            route == "/api/chat/ui"
        ):  # window layout, remembered (the port, so localStorage, changes)
            with app.lock:
                app.prefs["chat_ui"] = {
                    k: body.get(k) for k in ("mode", "prev", "x", "y", "w", "h")
                }
                _write_json(app.home / "prefs.json", app.prefs)
            self._json({"ok": True})
        elif route.startswith("/api/chat/") and self._known(path):
            r = app.chat.repo(path, code_root(self._entry(path)))
            conv = str(body.get("conv") or "") or None
            if route == "/api/chat/send":
                self._json(app.chat.send(r, conv, str(body.get("text") or ""),
                                         body.get("screen") or {}, body.get("shown") or {},
                                         body.get("attached") or []))  # fmt: skip
            elif route == "/api/chat/stop":
                self._json(app.chat.stop(r))
            elif route == "/api/chat/delete":
                self._json(app.chat.delete_conv(r, conv or ""))
            elif route == "/api/chat/settings":
                if isinstance(body.get("source"), bool):
                    r.set(source=body["source"])
                if "account" in body:  # this repo's default Claude account ("" = none)
                    r.set(account=str(body["account"] or "") or None)
                if body.get("model"):
                    got = app.chat.set_model(r, str(body["model"]))
                    if got.get("error"):
                        self._json(got)
                        return
                p = app.chat.provider
                self._json({"settings": {**r.settings, "model": p and app.chat.model(r, p)}})
            else:
                self._json({"error": "no such route"}, 404)
        elif route == "/api/prefs" and "trace_keep_days" in body:
            app.prefs["trace_keep_days"] = max(0, min(365, int(body["trace_keep_days"] or 0)))
            app.save_prefs()
            app.trace_sweep()
            self._json({"ok": True, "keep_days": app.keep_days()})
        elif route.startswith("/api/collab/") and (
            self._known(path) or route == "/api/collab/find"
        ):
            r = None if route == "/api/collab/find" else app.remote(self._entry(path))
            if route == "/api/collab/find":  # which recent project is this repo (an lgs:// link)
                want = str(body.get("repo") or "").lower()
                hit = next((e["path"] for e in app.recent
                            if (x := app.remote(e)) and x.slug.lower() == want), None)  # fmt: skip
                self._json({"path": hit} if hit else {"error": f"{want} 레포를 먼저 여세요."})
            elif route == "/api/collab/version-build":  # no code host needed: git + build only
                self._json(app.version_build(path, [str(x) for x in body.get("shas") or []][:64], bool(body.get("low"))))  # noqa: E501
            elif route == "/api/collab/chat-clear":  # Settings › 데이터: this repo's chat history
                app.chat.forget(path)
                self._json({"ok": True})
            elif route == "/api/collab/cache-clear":  # comment cache + past-version maps of this repo  # noqa: E501
                app.collab.clear_cache(r)
                shutil.rmtree(app._vmaps(path), ignore_errors=True)
                self._json({"ok": True})
            elif route == "/api/collab/version-cancel":
                (app.vbuild.get(path) or {})["cancel"] = True
                self._json({"ok": True})
            elif not r or codehost.unsupported(r):
                self._json({"error": "이 레포의 코드 호스트에는 연결할 수 없습니다."})
            elif route == "/api/collab/connect":
                self._json(app.collab.connect(r, "gh", str(body.get("user") or "") or None))
            elif route == "/api/collab/login":  # gh device code; the page then calls connect
                self._json(app.collab.device_login(r.host))
            elif route == "/api/collab/disconnect":
                self._json(app.collab.disconnect(r.host))
            elif route == "/api/collab/act":
                self._json(app.collab.act(r, body))
            elif route == "/api/collab/notify":
                self._json(app.collab.set_notify(body))
            elif route == "/api/collab/sync":
                app.collab.sync(r, force=True)
                self._json({"ok": True})
            else:
                self._json({"error": "no such route"}, 404)
        elif route == "/api/prefs" and "auto_apply" in body:
            app.prefs["auto_apply_remote"] = bool(body["auto_apply"])
            app.save_prefs()
            self._json({"ok": True})
        elif route == "/api/prefs":
            theme = body.get("theme")
            if theme not in THEMES:
                self._json({"error": "bad theme"}, 400)
                return
            with app.lock:
                app.prefs["theme"] = theme
                _write_json(app.home / "prefs.json", app.prefs)
            self._json({"ok": True})
        elif route == "/api/pick-cancel":
            self._json({"ok": cancel_pick()})
        elif route == "/api/log":  # what only the page sees (a drop with no path, a cancel)
            applog(f"page: {str(body.get('msg') or '')[:500]}")
            self._json({"ok": True})
        elif route == "/api/pick-python":
            chosen, err = (
                (str(body["chosen"]), None)
                if body.get("chosen")
                else pick_folder("Python 환경 폴더(.venv) 또는 그 .venv 가 있는 프로젝트 폴더")
            )
            if err:
                self._json({"error": err})
            elif not chosen:
                self._json({"cancelled": True})
            elif self._known(path):
                self._json(app.set_options(path, chosen, None))
            else:
                self._json({"error": UNKNOWN}, 400)
        elif route == "/api/open":
            self._json(app.open(path, str(body.get("via") or "")[:40], bool(body.get("force"))))
        elif route == "/api/dismiss":
            app.blocked = None
            self._json({"ok": True})
        elif route == "/api/remote-branches":  # validate a URL and list its branches (ls-remote)
            url = repo_url(str(body.get("url") or ""))
            if not url:
                self._json(
                    {
                        "error": {
                            "kind": "bad_url",
                            "message": "원격 저장소 주소가 아닙니다. 예: owner/repo, https://github.com/owner/repo",
                        }
                    }
                )
            else:
                self._json(
                    {
                        "url": url,
                        "name": repo_name(url),
                        "gh": bool(gitsync.gh_path()),
                        **gitsync.branches(url, None),
                    }
                )
        elif route == "/api/clone":
            self._json(app.clone(str(body.get("url") or ""), str(body.get("branch") or "")))
        elif route == "/api/clone-local":
            dest = str(body.get("dest") or "")
            if not dest:  # a browser: the server shows the folder dialog
                dest, err = pick_folder("클론할 위치(상위 폴더)를 선택하세요")
                if not dest:
                    self._json({"error": err} if err else {"cancelled": True})
                    return
            if self._known(path):
                self._json(app.clone_local(path, dest))
            else:
                self._json({"error": UNKNOWN}, 400)
        elif route == "/api/locate":
            children = [str(c) for c in body.get("children") or [] if "/" not in str(c)]
            name = str(body.get("name") or "")
            hits = locate(name, children) if "/" not in name else []
            self._json({"paths": hits})
        elif route == "/api/cancel":
            self._json(app.cancel())
        elif route == "/api/quit":
            self._json({"ok": True})
            self.stop.set()
        elif route == "/api/home":
            app.current = None
            self._json({"ok": True})
        elif route == "/api/check-update":
            self._json(app.updater.check())
        elif route == "/api/changelog":  # 업데이트 내역 closed: it does not open by itself again
            app.prefs.pop("whatsnew", None)
            app.save_prefs()
            self._json({"ok": True})
        elif route == "/api/update":  # the update notice: check / start / later / auto / client
            u, act = app.updater, body.get("action")
            if act == "client":
                u.native = bool(body.get("native"))
                shell = body.get("shell")
                u.old_shell = not isinstance(shell, int) or shell < update.SHELL
                self._json(u.view())
            elif act == "start":
                self._json(u.request())
            elif act == "later":
                app.prefs["update_later"] = (u.latest or {}).get("tag")
                app.save_prefs()
                self._json(u.view())
            elif act == "focus":
                u.nudge()
                self._json({"ok": True})
            elif act == "auto":
                app.prefs["auto_update"] = bool(body.get("on"))
                app.save_prefs()
                if u.auto and u.newer and u.native and u.phase == "idle":
                    u.request(auto=True)
                self._json(u.view())
            else:
                threading.Thread(target=u.check, daemon=True).start()
                self._json({"ok": True})
        elif route == "/api/upgrade":
            self._json(app.upgrade())
        elif route == "/api/restart":
            self._json({"ok": True})
            self.restart.append(True)
            self.stop.set()
        elif route in ("/api/gh-login", "/api/gh-install") and not path:
            # the 원격 레포 열기 dialog: no project yet (this used to toast "unknown project")
            self._json((app.gh_login if route == "/api/gh-login" else app.gh_install)(""))
        elif not self._known(path):
            self._json({"error": UNKNOWN}, 400)
        elif route == "/api/build":
            self._json(app.build(path))
        elif route == "/api/trace/import":
            self._json(app.trace_import(path, body))
        elif route == "/api/trace/keys":
            self._json(app.trace_keys(str(body.get("url") or "")))
        elif route == "/api/trace/delete":
            ok = tracemod.delete(app.home, path, str(body.get("id") or ""))
            self._json({"ok": ok} if ok else {"error": "이미 삭제된 trace 입니다."})
        elif route == "/api/refactor/issue" and self._known(path):  # Refactoring: a candidate as an issue
            self._json(app.refactor_issue(path, body))
        elif route == "/api/inspection/issue" and self._known(path):  # Inspection: bulk / single issues
            self._json(app.inspection_issue(path, body))
        elif route == "/api/inspection/ignore" and self._known(path):  # Inspection: exclude with a reason
            e = self._entry(path) or {}
            key = str(body.get("key") or "")[:300]
            if e.get("source") == "remote":
                self._json({"error": "원격으로 연 지도는 제외 목록을 저장하지 않습니다. 레포의 inspection-ignore.json 에 입력하세요."})
            elif not re.match(r"^[a-z_]+:.+$", key):
                self._json({"error": "항목 키 형식이 아닙니다."})
            else:
                from langgraph_swagger import inspection

                try:
                    rows = inspection.save_ignore(path, key, bool(body.get("on")), str(body.get("reason") or ""), inspection.git_user(path))
                    self._json({"ok": True, "ignore": rows})
                except (ValueError, OSError) as exc:
                    self._json({"error": str(exc)})
        elif route == "/api/inspection/export" and self._known(path):  # HTML / CSV / Markdown report
            self._json(inspection_export(self._entry(path) or {}, body))
        elif route == "/api/osv/import":  # the OSV PyPI all.zip (closed network: a file brought in)
            from langgraph_swagger import osv

            src = str(body.get("file") or "").strip()
            if body.get("pick"):
                src, err = pick_file("OSV 취약점 DB(PyPI all.zip)를 선택하세요", "zip")
                if err or not src:
                    self._json({"error": err} if err else {"cancelled": True})
                    return
            src = os.path.expanduser(src.strip("\"'"))
            if not src.lower().endswith(".zip") or not os.path.isfile(src):
                self._json({"error": "all.zip 파일 경로를 확인하세요."})
            else:
                try:
                    self._json({"ok": True, "db": osv.import_zip(src, os.path.dirname(osv.db_path(str(app.home))))})
                except (OSError, ValueError, KeyError) as exc:
                    self._json({"error": f"가져오지 못했습니다: {exc}"})
        elif route == "/api/refactor/ignore" and self._known(path):  # Refactoring: hide / show one item
            e = self._entry(path) or {}
            key = str(body.get("key") or "")[:300]
            if e.get("source") == "remote":
                self._json({"error": "원격으로 연 지도는 숨김 목록을 저장하지 않습니다. 레포의 refactor-ignore.json 에 입력하세요."})
            elif not re.match(r"^[a-z_]+:.+$", key):
                self._json({"error": "항목 키 형식이 아닙니다."})
            else:
                from langgraph_swagger import refactor

                self._json({"ok": True, "ignore": refactor.save_ignore(path, key, bool(body.get("on")))})
        elif route == "/api/trace/ai":
            self._json(app.trace_update(path, str(body.get("id") or ""), ai=bool(body.get("on"))))
        elif route == "/api/trace/pin":  # a commit picked by hand (empty: back to the estimate)
            pin = str(body.get("sha") or "").strip().lower() or None
            if pin and not tracemod.SHA.match(pin):
                self._json({"error": "커밋 SHA 형식이 아닙니다."})
            else:
                self._json(app.trace_update(path, str(body.get("id") or ""), pin=pin))
        elif route == "/api/trace/commits":  # the list the user picks from (newest first)
            e = self._entry(path)
            ref = (
                f"origin/{e['branch']}"
                if e.get("source") == "remote" and e.get("branch")
                else "HEAD"
            )
            try:
                rows = tracemod.git(
                    code_root(e),
                    "log",
                    "--first-parent",
                    "-n",
                    "40",
                    "--format=%H%x1f%h%x1f%cI%x1f%s",
                    ref,
                ).splitlines()
                self._json(
                    {
                        "commits": [
                            dict(zip(("sha", "short", "date", "subject"), r.split("\x1f")))
                            for r in rows
                        ]
                    }
                )
            except (RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
                self._json({"error": str(exc)[:300]})
        elif route == "/api/trace/pick-file":
            chosen, err = pick_file("Langfuse 에서 받은 trace.json 을 선택하세요")
            self._json(
                {"error": err}
                if err
                else app.trace_import(path, {"file": chosen})
                if chosen
                else {"cancelled": True}
            )
        elif route == "/api/options":
            self._json(app.set_options(path, body.get("python"), body.get("target")))
        elif route == "/api/sync":
            py = body.get("python")
            self._json(app.sync(path, str(py) if py else None, bool(body.get("build"))))
        elif route == "/api/forget":
            self._json(app.forget(path, body["values"] if isinstance(body.get("values"), bool) else None))
        elif route == "/api/reveal":
            reveal(path)
            self._json({"ok": True})
        elif route == "/api/reveal-file":
            f = codeview.safe(code_root(self._entry(path)), str(body.get("file") or ""))
            if f:
                reveal(str(f))
            self._json({"ok": True} if f else {"error": "프로젝트 밖의 파일입니다."})
        elif route == "/api/source":
            branch = body.get("branch")
            self._json(
                app.set_source(path, str(body.get("source")), str(branch) if branch else None)
            )
        elif route == "/api/refresh":
            self._json(app.refresh(path, auto=bool(body.get("auto"))))
        elif route == "/api/git-branches":
            url = str(body.get("url") or "").strip()
            if url.startswith("-"):
                self._json({"error": "주소가 올바르지 않습니다."})
            else:
                self._json(gitsync.branches(url or "origin", path))
        elif route == "/api/git-connect":
            self._json(git_connect(path, str(body.get("url") or "").strip()))
        elif route == "/api/git-init":
            r = gitsync.git(["-C", path, "init"], timeout=20)
            self._json({"ok": True} if r.returncode == 0 else {"error": r.stderr.strip() if gitsync.has_git() else gitsync.classify(r.stderr)["message"]})  # noqa: E501
        elif route == "/api/https-remote":
            self._json(use_https(path))
        elif route == "/api/pull-local":
            known = self._entry(path)
            self._json(app.pull_local(path) if known else {"error": "모르는 프로젝트입니다."})
        elif route == "/api/gh-login":
            self._json(app.gh_login(path))
        elif route == "/api/gh-install":
            self._json(app.gh_install(path))
        else:
            self._json({"error": "not found"}, 404)


def project_name(e: dict) -> str:
    """The repo's name as the user knows it (never the hidden checkout folder's name)."""
    return e.get("repo_name") or Path(e["path"]).name


def map_page(page: Path, e: dict | None = None) -> bytes:
    """The built map, re-rendered with this app's template when its model.json is there, so a
    map built by an older version still has what the app's chat needs (screen state, highlight).
    Remote mode: the map names the repo, not its checkout folder, and a map built before
    merge history existed gets it from the checkout (git only, cached PR titles)."""
    from langgraph_swagger.render import MERMAID_CDN, MERMAID_LOCAL, render_html

    raw = page.read_bytes()
    model_file = page.with_name("model.json")
    linked = MERMAID_CDN.encode() in raw or MERMAID_LOCAL.encode() in raw
    if not linked or not model_file.exists():
        return raw  # an inlined mermaid build (--mermaid-js): keep the page as built
    try:
        model = json.loads(model_file.read_text("utf-8"))
        _fill_scans(model, model_file)
        if e:
            model["meta"]["project"] = project_name(e)
        if e and code_root(e) != e["path"] and not model["meta"].get("history"):
            # ponytail: git log on the app's own checkout (not an iCloud folder), a few ms
            from langgraph_swagger import history

            env = {**os.environ, "LGS_MAP_REF": f"origin/{e.get('branch') or ''}".rstrip("/")}
            model["meta"]["history"] = history.collect(code_root(e), env, gh=False)
        return render_html(model).encode()
    except (OSError, ValueError, KeyError):
        return raw


_SCANS: dict[tuple, dict] = {}  # (model.json, its mtime) -> what _fill_scans added


def _fill_scans(model: dict, model_file: Path) -> None:
    """A map drawn before Refactoring / Inspection existed: run those scans here (code and lock
    files only, no import, a second or two) so the screen has them at once, while the app
    redraws the whole map in the background (map_freshness: an older SCHEMA is stale)."""
    if "inspection" in model and "refactor" in model:
        return
    key = (str(model_file), model_file.stat().st_mtime_ns)
    if key not in _SCANS:
        root, add = str(model_file.parent.parent), {}
        # ponytail: no --exclude from build.json; the background redraw applies it seconds later
        try:
            if "refactor" not in model:
                from langgraph_swagger import refactor

                part = {**model}
                refactor.attach(part, root)
                add.update({k: part[k] for k in ("gaps", "refactor") if k in part})
            if "inspection" not in model:
                from langgraph_swagger import inspection

                # env=False: the app's own installed packages are not the project's
                add["inspection"] = inspection.scan(root, env=False)
        except Exception as exc:  # the old map still shows; the redraw brings the rest
            applog(f"map: scans for an old map failed ({type(exc).__name__}: {exc})")
        _SCANS.clear()  # ponytail: one map at a time is what the app shows
        _SCANS[key] = redact.scrub(add)  # as the build does: no literal key reaches the page
    for k, v in _SCANS[key].items():
        model.setdefault(k, v)


_PUBLIC: dict[str, bool | None] = {}


def public_repo(origin: str, cwd: str) -> bool | None:
    """True for a public GitHub repo, False for anything else we can tell, None when offline."""
    if origin in _PUBLIC:
        return _PUBLIC[origin]
    url = gitsync.https_url(origin, cwd) if origin else None
    if not url:
        _PUBLIC[origin] = False
        return False
    slug = url.removeprefix("https://github.com/").removesuffix(".git")
    try:
        req = urllib.request.Request(f"https://api.github.com/repos/{slug}",
                                     headers={"Accept": "application/vnd.github+json"})  # fmt: skip
        with urllib.request.urlopen(req, timeout=4, context=update.tls()) as r:
            _PUBLIC[origin] = not json.load(r).get("private", True)
    except urllib.error.HTTPError:
        _PUBLIC[origin] = False  # 404: private (or gone)
    except (OSError, ValueError):
        return None
    return _PUBLIC[origin]


def chat_extras(r: chat.Repo, prefs: dict) -> dict:
    """What the chat window shows besides the conversation: map vs HEAD, repo visibility."""
    head = gitsync.out(gitsync.git(["-C", r.code_root, "rev-parse", "--short", "HEAD"], timeout=5))
    origin = gitsync.out(
        gitsync.git(["-C", r.code_root, "config", "--get", "remote.origin.url"], timeout=5)
    )
    return {
        "head": head,
        "public": _with_timeout(lambda: public_repo(origin, r.code_root), 6, None),
        "ui": prefs.get("chat_ui") or {},
    }


def git_connect(path: str, url: str) -> dict:
    """Test ``url`` with ls-remote, then add it as ``origin`` (only when there is none)."""
    if not url or url.startswith("-") or any(c.isspace() for c in url):
        return {"error": "원격 저장소 주소를 확인하세요."}
    i = gitsync.info(path)
    if not i.get("repo"):
        return {"error": "git 저장소가 아닙니다."}
    if i.get("origin"):
        return {"error": f"이미 origin 이 있습니다: {i['origin']}"}
    found = gitsync.branches(url, path)
    if "error" in found:
        return found
    r = gitsync.git(["-C", i["top"], "remote", "add", "origin", url], timeout=10)
    if r.returncode:
        return {"error": r.stderr.strip()}
    return {"ok": True, **found}


def use_https(path: str) -> dict:
    """Point ``origin`` at the https form of its GitHub ssh URL (the user's choice)."""
    i = gitsync.info(path)
    url = gitsync.https_url(i.get("origin") or "", i.get("top"))
    if not url:
        return {"error": "origin 이 GitHub 저장소가 아니라 https 주소를 만들 수 없습니다."}
    r = gitsync.git(["-C", i["top"], "remote", "set-url", "origin", url], timeout=10)
    return {"error": r.stderr.strip()} if r.returncode else {"ok": True, "url": url}


def _norm_path(p: str) -> str:
    """The form recent.json keeps a project path in (Windows: back slashes, the drive as typed by
    open()). A path from a page or a test with "/" on Windows still finds its project."""
    return os.path.normpath(p) if os.name == "nt" and re.match(r"^[A-Za-z]:[\\/]", p) else p


def inspection_export(e: dict, body: dict) -> dict:
    """Write the report the page shows (its own data: ignore changes since the build included)
    to the Downloads folder and show it in the file manager."""
    from langgraph_swagger import inspection

    fmt, data = str(body.get("fmt") or ""), body.get("data")
    if fmt not in ("html", "csv", "md", "sarif") or not isinstance(data, dict) or not isinstance(data.get("items"), list):
        return {"error": "내보낼 내용이 없습니다."}
    ref = body.get("refactor") if isinstance(body.get("refactor"), dict) else None
    side, name = bool(body.get("side")), project_name(e) if e else "project"
    try:
        text = (inspection.to_html(data, ref, side, name, str(body.get("git") or ""), version()) if fmt == "html"
                else inspection.to_sarif(data, side, name, str(body.get("git") or ""), version(), ref) if fmt == "sarif"
                else inspection.to_csv(data, ref, side) if fmt == "csv" else inspection.to_md(data, ref, side, name))  # fmt: skip
    except (KeyError, TypeError) as exc:
        return {"error": f"보고서를 만들지 못했습니다: {exc}"}
    out_dir = Path.home() / "Downloads"
    if not out_dir.is_dir():
        out_dir = Path.home()
    base = re.sub(r"[^\w.\-]+", "-", name).strip("-") or "project"
    f = out_dir / f"{base}-inspection-{_dt.datetime.now():%Y%m%d-%H%M}.{fmt}"
    f.write_text(text, encoding="utf-8", newline="")
    reveal(str(f))
    return {"ok": True, "file": str(f)}


def reveal(path: str) -> None:
    if sys.platform == "darwin":
        cmd = ["open", "-R", path]
    elif os.name == "nt":
        cmd = ["explorer", path]
    else:
        cmd = ["xdg-open", path]
    try:
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


# --------------------------------------------------------------------------- probe (subprocess)
def _emit(tag: str, **data) -> None:
    print(f"@{tag} {json.dumps(data, ensure_ascii=False)}", flush=True)


def probe_main(argv: list[str]) -> int:
    """``python -m langgraph_swagger.app --probe PATH``: all filesystem work for opening
    or building a project, reporting each step, so the app can watch it and kill it."""
    p = argparse.ArgumentParser(prog="langgraph_swagger.app --probe")
    p.add_argument("path")
    p.add_argument("--mode", default="open")
    p.add_argument("--target")
    p.add_argument("--python")
    p.add_argument("--pyroot", help="take the Python (and remembered graph) from this folder")
    args = p.parse_args(argv)
    _emit("step", step="root", file=args.path)
    given = Path(args.path)
    if not given.is_dir():
        _emit("result", error={"kind": "missing", "message": f"폴더가 없습니다: {args.path}"})
        return 0
    root = project_root(given.resolve())
    last = 0.0
    for phase, n, total, f in touch_files(root):
        now = time.monotonic()
        if now - last >= 0.2 or n == total:
            last = now
            _emit("step", step=phase, n=n, total=total, file=str(f))
    _emit("step", step="detect", file=str(root))
    out: dict = {"root": str(root)}
    chosen = None
    if args.python:
        py = Path(args.python).expanduser()
        chosen = venv_python(py) if py.is_dir() else (str(py) if py.is_file() else None)
        if not chosen:
            msg = f"Python 을 찾지 못했습니다: {args.python}"
            _emit("result", **out, error={"kind": "bad_python", "message": msg})
            return 0
        out["chosen"] = chosen
    spec = load_build_json(Path(args.pyroot) if args.pyroot else root)
    target = args.target or (spec.get("argv") or [None])[0] if args.pyroot else args.target
    if target and args.pyroot and not target_here(root, target):
        target = None  # a past commit before the package was renamed: look for the graphs again
    # a map checkout ignores build.json argv: its --root/--dir point at the user's folder
    build_argv, cands = plan(root, [target] if target else [], {} if args.pyroot else spec)
    if args.mode == "open" or build_argv is None:
        out["candidates"] = cands or find_graphs(root)
    if build_argv is None:
        err = {"kind": "no_graph", "message": "LangGraph 그래프를 찾지 못했습니다."}
        _emit("result", **out, error=err)
        return 0
    _emit("step", step="python", file=str(root))
    py, source = pick_python(Path(args.pyroot) if args.pyroot else root, chosen or None, spec)
    _emit(
        "result",
        **out,
        build_argv=build_argv,
        python=py,
        python_source=source,
        sig=list(_signature(root)),
        map=(root / STATE_DIR / "index.html").exists(),
    )
    return 0


UNKNOWN = "이 프로젝트를 찾지 못했습니다. 처음 화면에서 다시 여세요."


# --------------------------------------------------------------------------- window
def native_app() -> Path | None:
    """The installed native "LangGraph Swagger.app" (``lgs make-app --native``), if any."""
    for d in (Path.home() / "Applications", Path("/Applications")):
        for name in (
            "LangGraph Swagger",
            "LangGraphSwagger",
        ):  # the second: v1.5.5-v1.5.6, until migrated
            app = d / f"{name}.app"
            info = _read_plist(app / "Contents" / "Info.plist")
            if info.get("LGSNativeShell"):
                return app
    return None


def _read_plist(path: Path) -> dict:
    try:
        return plistlib.loads(path.read_bytes())
    except (OSError, ValueError, plistlib.InvalidFileException):
        return {}


def open_window(url: str) -> None:
    """The native app window when it is installed (it finds this server), else a standalone
    Chrome/Edge ``--app`` window, else the default browser."""
    args = [f"--app={url}", "--window-size=1440,920"]
    if sys.platform == "darwin":
        app = native_app()
        if app:
            subprocess.run(["open", "-a", str(app)])
            return
        for name in ("Google Chrome", "Microsoft Edge"):
            dirs = ("/Applications", Path.home() / "Applications")
            if any(Path(d, f"{name}.app").exists() for d in dirs):
                subprocess.run(["open", "-na", name, "--args", *args])
                return
    else:
        found = [shutil.which(x) for x in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge", "msedge", "chrome")]
        if os.name == "nt":  # not on PATH there: the usual install folders
            pf = [os.environ.get(k) for k in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
            found += [str(Path(b, *rel)) for b in pf if b for rel in (("Google", "Chrome", "Application", "chrome.exe"),
                      ("Microsoft", "Edge", "Application", "msedge.exe")) if Path(b, *rel).exists()]  # fmt: skip
        exe = next((x for x in found if x), None)
        if exe:
            subprocess.Popen([exe, *args], start_new_session=True)
            return
    webbrowser.open(url)


def running_url(home: Path) -> str | None:
    info = _read_json(home / "server.json", {})
    if not info.get("url"):
        return None
    try:
        with urllib.request.urlopen(info["url"] + "api/ping", timeout=1) as r:
            return info["url"] if json.load(r).get("app") == "langgraph-swagger" else None
    except (OSError, ValueError):
        return None


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="lgs app", description=__doc__.split("\n\n")[0])
    p.add_argument("--no-open", action="store_true", help="print the URL, do not open a window")
    p.add_argument("--port", type=int, default=0, help="port (default: any free one)")
    p.add_argument("--open", dest="folder", help="open this project folder right away")
    args = p.parse_args(argv)
    home = support_dir()

    url = running_url(home)
    if url:  # one server per user: reuse it
        print(f"lgs app: already running at {url}", file=sys.stderr)
        if args.folder:
            req = urllib.request.Request(
                url + "api/open",
                data=json.dumps({"path": args.folder}).encode(),
                headers={"Content-Type": "application/json"},
            )
            urllib.request.urlopen(req, timeout=10).close()
        if not args.no_open:
            open_window(url)
        print(url)
        return 0

    app = App(home)
    stop = threading.Event()
    try:
        server = Server(("127.0.0.1", args.port), _Handler)
    except OSError as e:
        print(port_error(args.port, e), file=sys.stderr)
        return 1
    port = server.server_address[1]
    restart: list = []
    attrs = {"app": app, "port": port, "stop": stop, "restart": restart}
    server.RequestHandlerClass = type("H", (_Handler,), attrs)
    url = f"http://127.0.0.1:{port}/"
    app.chat.app_url = url
    _write_json(home / "server.json", {"url": url, "pid": os.getpid(), "started": _now()})
    threading.Thread(target=server.serve_forever, daemon=True).start()
    threading.Thread(target=app.watch_forever, daemon=True).start()
    threading.Thread(target=app.updater.loop, daemon=True).start()

    def _restart(app_path) -> None:  # after an update (see update.Updater)
        if app_path:  # the macOS app: quit and reopen it, its server starts the new version
            update.relaunch(app_path, os.getpid())
        else:  # a browser window: same port, the page reconnects by itself
            restart.append(True)
        stop.set()

    app.updater.restart = _restart
    if sys.platform == "darwin":  # an update replaces "LangGraphSwagger.app" (v1.5.5-v1.5.6)
        from langgraph_swagger import macapp

        threading.Thread(target=macapp.migrate, daemon=True).start()
    reopen = app.prefs.pop("reopen", None)  # the project open before an update restart
    if reopen:
        app.save_prefs()
    if args.folder or reopen:
        app.open(args.folder or reopen, via="" if args.folder else "update-restart")
    print(f"lgs app: {url}  (Ctrl+C or the 종료 button to stop)", file=sys.stderr)
    print(url, flush=True)
    if not args.no_open:
        open_window(url)
    # from another thread: the handler runs inside stop.wait() and would wait for the lock this thread holds
    signal.signal(signal.SIGTERM, lambda *_: threading.Thread(target=stop.set).start())
    try:
        while not stop.wait(0.5):
            pass
    except KeyboardInterrupt:
        pass
    server.shutdown()
    server.server_close()
    if app.job and app.job.running:
        app.job.cancel()  # do not leave a build (or a probe stuck on a file) behind
    app.runs.close()  # nor a run of the agent
    app.db.close()  # nor a connection to a database: what was not applied is rolled back
    for x in app.makers:  # nor an AI call for a 상세설명 or AI 예시
        x.close()
    for r in list(app.chat.repos.values()):  # chat engines (their sessions resume next time)
        if r.engine:
            r.engine.stop()
    if restart:  # after an upgrade: same port, so the open window reconnects by itself
        print("lgs app: restarting", file=sys.stderr, flush=True)
        cmd = [sys.executable, "-m", "langgraph_swagger.lgs", "app", "--no-open"]
        os.execv(sys.executable, [*cmd, "--port", str(port)])
    if _read_json(home / "server.json", {}).get("pid") == os.getpid():
        (home / "server.json").unlink(missing_ok=True)
    print("lgs app: stopped", file=sys.stderr)
    return 0


if __name__ == "__main__" and sys.argv[1:2] == ["--probe"]:
    raise SystemExit(probe_main(sys.argv[2:]))
