"""``lgs app``: the map in a window, for people who would rather not use a terminal.

    lgs app             # start the local UI (127.0.0.1, random port) and open it
    lgs app --no-open   # only print the URL

Pick a project folder; the app finds the graph and the project's Python exactly
as ``lgs`` does, builds the map and shows it. It rebuilds when a ``.py`` file
changes, publishes with ``lgs publish``, and explains failures (no virtualenv,
no graph, import errors) with a button that fixes them where it can.

One server per user: a second ``lgs app`` opens a window on the running one.
Recent projects and the server address live in the per-user app folder
(macOS ``~/Library/Application Support/langgraph-swagger``).
"""

from __future__ import annotations

import argparse
import datetime as _dt
import importlib.util
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from langgraph_swagger.cli import STATE_DIR, build_command
from langgraph_swagger.lgs import (
    find_graphs,
    load_build_json,
    plan,
    project_python,
    project_root,
    py_files,
)

MAX_BODY = 64 * 1024
LOG_LINES = 3000
POLL_SECONDS = 2.0
DEBOUNCE_SECONDS = 1.5


# --------------------------------------------------------------------------- per-user files
def support_dir() -> Path:
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    elif os.name == "nt":
        base = Path(os.environ.get("APPDATA") or Path.home())
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    d = base / "langgraph-swagger"
    d.mkdir(parents=True, exist_ok=True)
    return d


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


# --------------------------------------------------------------------------- native dialogs
def _osascript(script: str) -> str | None:
    # `activate` first, or the dialog opens behind the browser window.
    r = subprocess.run(
        ["osascript", "-e", "activate", "-e", script], capture_output=True, text=True
    )
    return r.stdout.strip() or None  # cancel exits 1 with nothing on stdout


def pick_folder(prompt: str) -> str | None:
    if sys.platform == "darwin":
        return _osascript(f'POSIX path of (choose folder with prompt "{prompt}")')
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
        r = subprocess.run(cmd, capture_output=True, text=True)
    except OSError:
        return None
    return r.stdout.strip() or None


def venv_python(folder: Path) -> str | None:
    """``folder`` is a virtualenv, or a project that has ``.venv``/``venv`` in it."""
    bindir = "Scripts" if os.name == "nt" else "bin"
    for venv in (folder, folder / ".venv", folder / "venv"):
        for exe in ("python", "python.exe"):
            if (venv / bindir / exe).exists():
                # keep the venv path: resolving the symlink would lose the venv's packages
                return str(venv / bindir / exe)
    return None


# --------------------------------------------------------------------------- jobs
class Job:
    """One subprocess whose combined output the page shows live."""

    def __init__(
        self, kind: str, path: str, cmd: list[str], cwd: str, on_done=None, title: str = ""
    ) -> None:
        self.kind, self.path, self.cmd = kind, path, cmd
        self.log: list[str] = [f"$ {title or ' '.join(cmd)}"]
        self.code: int | None = None
        self.started = time.time()
        self.seconds = 0.0
        env = {**os.environ, "PYTHONUNBUFFERED": "1", "NO_COLOR": "1"}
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
            )
        except OSError as e:
            self.proc = None
            self.log.append(str(e))
            self.code = 127
            if on_done:
                on_done(self)
            return
        threading.Thread(target=self._pump, args=(on_done,), daemon=True).start()

    def _pump(self, on_done) -> None:
        assert self.proc and self.proc.stdout
        for line in self.proc.stdout:
            # publish redraws one status line with \r; keep the last state of it
            self.log.append(line.rstrip("\n").split("\r")[-1].replace("\x1b[K", ""))
            del self.log[:-LOG_LINES]
        self.code = self.proc.wait()
        self.seconds = round(time.time() - self.started, 1)
        if on_done:
            on_done(self)

    @property
    def running(self) -> bool:
        return self.code is None

    def view(self, tail: int = 400) -> dict:
        return {
            "kind": self.kind,
            "path": self.path,
            "running": self.running,
            "code": self.code,
            "log": "\n".join(self.log[-tail:]),
            "elapsed": round((time.time() - self.started) if self.running else self.seconds, 1),
            "url": _last_url(self.log) if self.kind == "publish" else None,
        }


def _last_url(lines: list[str]) -> str | None:
    for line in reversed(lines):
        m = re.search(r"https://[^\s\x1b]+", line)
        if m:
            return m.group(0).rstrip(".,)")
    return None


# --------------------------------------------------------------------------- app state
class App:
    def __init__(self, home: Path) -> None:
        self.home = home
        self.lock = threading.RLock()
        self.recent: list[dict] = _read_json(home / "recent.json", [])
        self.current: str | None = None
        self.job: Job | None = None
        self.cands: dict[str, list[dict]] = {}
        self.sig: tuple | None = None  # .py files of the current project, as last seen
        self.built_sig: tuple | None = None
        self.changed_at = 0.0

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

    def python_for(self, e: dict) -> tuple[list[str], str]:
        """The interpreter for a build, and where it came from."""
        if e.get("python"):
            return [e["python"]], "chosen"
        root = Path(e["path"])
        remembered = load_build_json(root).get("python")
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
        return py, "uv run" if py[0] == "uv" else "detected"

    def status(self, e: dict) -> dict:
        root = Path(e["path"])
        page = root / STATE_DIR / "index.html"
        spec = load_build_json(root)
        py, source = self.python_for(e) if root.is_dir() else ([], "missing")
        return {
            **e,
            "name": root.name,
            "exists": root.is_dir(),
            "map": page.exists(),
            "map_version": page.stat().st_mtime if page.exists() else 0,
            "target": e.get("target") or (spec.get("argv") or [None])[0],
            "python_used": " ".join(py),
            "python_source": source,
            "has_pyproject": (root / "pyproject.toml").exists(),
            "has_requirements": (root / "requirements.txt").exists(),
        }

    def state(self) -> dict:
        with self.lock:
            cur = next((e for e in self.recent if e["path"] == self.current), None)
            return {
                "current": self.status(cur) if cur else None,
                "recent": [self.status(e) for e in self.recent],
                "job": self.job.view() if self.job else None,
                "watching": bool(cur),
            }

    # ---- actions
    def open(self, raw: str) -> dict:
        path = Path(raw).expanduser()
        if not path.is_dir():
            return {"error": f"폴더가 없습니다: {raw}"}
        root = str(project_root(path.resolve()))
        with self.lock:
            e = self.entry(root)
            self.recent.remove(e)
            self.recent.insert(0, e)
            e["opened_at"] = _now()
            self.current = root
            self.sig = self.built_sig = None
            self.save()
        page = Path(root, STATE_DIR, "index.html")
        if not page.exists() or e.get("error"):
            self.build(root)
        else:  # map is there: show it, and rebuild only when code changes
            self.sig = self.built_sig = _signature(Path(root))
        return {"ok": True, "path": root}

    def candidates(self, path: str) -> list[dict]:
        if path not in self.cands:
            self.cands[path] = find_graphs(Path(path))
        return self.cands[path]

    def _busy(self) -> bool:
        return bool(self.job and self.job.running)

    def build(self, path: str, target: str | None = None) -> dict:
        with self.lock:
            if self._busy():
                return {"error": "다른 작업이 진행 중입니다"}
            e = self.entry(path)
            root = Path(path)
            self.sig = self.built_sig = _signature(root)  # failed or not, wait for the next edit
            if target:
                e["target"] = target
            argv = [e["target"]] if e.get("target") else []
            build_argv, _ = plan(root, argv, load_build_json(root))
            if build_argv is None:
                e["error"] = {"kind": "no_graph", "message": "LangGraph 그래프를 찾지 못했습니다."}
                self.save()
                return {"error": e["error"]["message"]}
            py, source = self.python_for(e)
            if source == "none":
                e["error"] = {
                    "kind": "no_env",
                    "message": "이 프로젝트의 Python 환경(.venv)이 없습니다.",
                }
                self.save()
                return {"error": e["error"]["message"]}
            cmd = build_command({"python": py, "argv": build_argv})
            title = f"{' '.join(py)}  (langgraph-swagger build {build_argv[0]})"
            self.job = Job("build", path, cmd, path, on_done=self._built, title=title)
            return {"ok": True}

    def _built(self, job: Job) -> None:
        with self.lock:
            e = self.entry(job.path)
            tail = [ln for ln in job.log[1:] if ln.strip()]
            summary = next((ln for ln in reversed(tail) if ln.startswith("graphs=")), "")
            e["last_build"] = {"at": _now(), "ok": job.code == 0, "seconds": job.seconds}
            if job.code == 0:
                e.pop("error", None)
                e["last_build"]["summary"] = summary
            else:
                text = "\n".join(tail)
                kind = "no_env" if "No module named 'langgraph'" in text else "build_failed"
                e["error"] = {
                    "kind": kind,
                    "message": "그래프를 불러오다 실패했습니다 (import 오류)."
                    if kind == "build_failed"
                    else "이 Python 에는 langgraph 가 설치돼 있지 않습니다.",
                    "traceback": "\n".join(tail[-40:]),
                }
            self.save()

    def set_options(self, path: str, python: str | None, target: str | None) -> dict:
        with self.lock:
            e = self.entry(path)
            if python:
                given = Path(python).expanduser()
                found = (
                    venv_python(given) if given.is_dir() else (python if given.is_file() else None)
                )
                if not found:
                    return {"error": f"Python 을 찾지 못했습니다: {python}"}
                e["python"] = found
            elif python is not None:
                e["python"] = None  # "" = back to auto-detect
            if target is not None:
                e["target"] = target or None
            self.save()
        return self.build(path)

    def sync(self, path: str) -> dict:
        uv = shutil.which("uv") or next(
            (
                str(p)
                for p in (Path.home() / ".local/bin/uv", Path.home() / ".cargo/bin/uv")
                if p.exists()
            ),
            None,
        )
        if not uv:
            return {"error": "uv 가 설치돼 있지 않습니다."}
        root = Path(path)
        if (root / "pyproject.toml").exists():
            cmd = [uv, "sync"]
        elif (root / "requirements.txt").exists():
            sh = f'"{uv}" venv .venv && "{uv}" pip install -p .venv -r requirements.txt'
            cmd = ["/bin/sh", "-c", sh]
        else:
            return {"error": "pyproject.toml 도 requirements.txt 도 없어 설치할 수 없습니다."}
        with self.lock:
            if self._busy():
                return {"error": "다른 작업이 진행 중입니다"}
            self.job = Job("sync", path, cmd, path, on_done=self._synced)
        return {"ok": True}

    def _synced(self, job: Job) -> None:
        if job.code == 0:
            with self.lock:
                self.entry(job.path).pop("error", None)
            threading.Timer(0.2, self.build, args=(job.path,)).start()

    def publish(self, path: str) -> dict:
        cmd = [sys.executable, "-m", "langgraph_swagger.lgs", "publish", "-y", "--no-open", path]
        with self.lock:
            if self._busy():
                return {"error": "다른 작업이 진행 중입니다"}
            title = f"lgs publish -y --no-open {path}"
            self.job = Job("publish", path, cmd, path, on_done=self._published, title=title)
        return {"ok": True}

    def _published(self, job: Job) -> None:
        url = _last_url(job.log)
        if job.code == 0 and url:
            with self.lock:
                self.entry(job.path)["publish_url"] = url
                self.save()

    def forget(self, path: str) -> dict:
        with self.lock:
            self.recent = [e for e in self.recent if e["path"] != path]
            if self.current == path:
                self.current = None
            self.save()
        return {"ok": True}

    # ---- auto-rebuild
    def watch_forever(self) -> None:
        while True:
            time.sleep(POLL_SECONDS)
            try:
                self._tick()
            except Exception as exc:  # never let the watcher die
                print(f"lgs app: watch: {exc}", file=sys.stderr)

    def _tick(self) -> None:
        path = self.current
        if not path or self._busy():
            return
        sig = _signature(Path(path))
        if sig != self.sig:
            self.sig, self.changed_at = sig, time.time()
            return
        if sig != self.built_sig and time.time() - self.changed_at >= DEBOUNCE_SECONDS:
            print(f"lgs app: change in {path}, rebuilding", file=sys.stderr)
            self.build(path)


def _signature(root: Path) -> tuple:
    # ponytail: full walk each poll; fine for a few thousand files, use FSEvents/inotify past that
    total, newest = 0, 0.0
    for f in py_files(root):
        try:
            newest = max(newest, f.stat().st_mtime)
        except OSError:
            continue
        total += 1
    return total, newest


# --------------------------------------------------------------------------- http
class _Handler(BaseHTTPRequestHandler):
    app: App
    port: int = 0
    stop: threading.Event

    def log_message(self, fmt: str, *args) -> None:
        return

    def _send(self, code: int, body: bytes, ctype: str = "application/json") -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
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
        origin = self.headers.get("Origin")
        return origin is None or urlparse(origin).netloc in ok

    def _known(self, path: str) -> bool:
        return any(e["path"] == path for e in self.app.recent)

    def do_GET(self) -> None:
        if not self._local():
            self._send(403, b"forbidden", "text/plain")
            return
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        if url.path in ("/", "/index.html"):
            page = resources.files("langgraph_swagger").joinpath("app.html").read_bytes()
            self._send(200, page, "text/html; charset=utf-8")
        elif url.path == "/api/ping":
            self._json({"app": "langgraph-swagger", "pid": os.getpid()})
        elif url.path == "/api/state":
            self._json(self.app.state())
        elif url.path == "/api/candidates" and self._known(q.get("path", "")):
            self._json({"candidates": self.app.candidates(q["path"])})
        elif url.path == "/map" and self._known(q.get("path", "")):
            page = Path(q["path"], STATE_DIR, "index.html")
            if page.exists():
                self._send(200, page.read_bytes(), "text/html; charset=utf-8")
            else:
                self._send(404, "아직 지도가 없습니다".encode(), "text/plain; charset=utf-8")
        else:
            self._send(404, b"not found", "text/plain")

    def do_POST(self) -> None:
        if not self._local():
            self._json({"error": "cross-origin request refused"}, 403)
            return
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            self._json({"error": "too large"}, 413)
            return
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            self._json({"error": "bad json"}, 400)
            return
        app, route, path = self.app, urlparse(self.path).path, str(body.get("path") or "")
        if route == "/api/pick":
            chosen = pick_folder("LangGraph 프로젝트 폴더를 고르세요")
            self._json(app.open(chosen) if chosen else {"cancelled": True})
        elif route == "/api/pick-python":
            chosen = pick_folder("Python 환경 폴더(.venv) 또는 그 .venv 가 있는 프로젝트 폴더")
            if not chosen:
                self._json({"cancelled": True})
            elif self._known(path):
                self._json(app.set_options(path, chosen, None))
            else:
                self._json({"error": "unknown project"}, 400)
        elif route == "/api/open":
            self._json(app.open(path))
        elif route == "/api/quit":
            self._json({"ok": True})
            self.stop.set()
        elif route == "/api/home":
            app.current = None
            self._json({"ok": True})
        elif not self._known(path):
            self._json({"error": "unknown project"}, 400)
        elif route == "/api/build":
            self._json(app.build(path))
        elif route == "/api/options":
            self._json(app.set_options(path, body.get("python"), body.get("target")))
        elif route == "/api/sync":
            self._json(app.sync(path))
        elif route == "/api/publish":
            self._json(app.publish(path))
        elif route == "/api/forget":
            self._json(app.forget(path))
        elif route == "/api/browser":
            page = Path(path, STATE_DIR, "index.html")
            webbrowser.open(page.as_uri())
            self._json({"ok": True})
        else:
            self._json({"error": "not found"}, 404)


# --------------------------------------------------------------------------- window
def open_window(url: str) -> None:
    """A standalone app window (Chrome/Edge ``--app``) when one is installed."""
    args = [f"--app={url}", "--window-size=1440,920"]
    if sys.platform == "darwin":
        for name in ("Google Chrome", "Microsoft Edge"):
            dirs = ("/Applications", Path.home() / "Applications")
            if any(Path(d, f"{name}.app").exists() for d in dirs):
                subprocess.run(["open", "-na", name, "--args", *args])
                return
    else:
        for exe in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge", "msedge"):
            if shutil.which(exe):
                subprocess.Popen([shutil.which(exe), *args], start_new_session=True)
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
    server = ThreadingHTTPServer(("127.0.0.1", args.port), _Handler)
    port = server.server_address[1]
    server.RequestHandlerClass = type("H", (_Handler,), {"app": app, "port": port, "stop": stop})
    url = f"http://127.0.0.1:{port}/"
    _write_json(home / "server.json", {"url": url, "pid": os.getpid(), "started": _now()})
    threading.Thread(target=server.serve_forever, daemon=True).start()
    threading.Thread(target=app.watch_forever, daemon=True).start()
    if args.folder:
        app.open(args.folder)
    print(f"lgs app: {url}  (Ctrl+C or the 종료 button to stop)", file=sys.stderr)
    print(url, flush=True)
    if not args.no_open:
        open_window(url)
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    try:
        while not stop.wait(0.5):
            pass
    except KeyboardInterrupt:
        pass
    server.shutdown()
    if _read_json(home / "server.json", {}).get("pid") == os.getpid():
        (home / "server.json").unlink(missing_ok=True)
    print("lgs app: stopped", file=sys.stderr)
    return 0
