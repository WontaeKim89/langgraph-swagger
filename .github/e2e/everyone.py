"""A new user's machine, step by step, with the commands README.md prints (read from it, so they cannot drift apart).

    python everyone.py <candidate|published> <out dir> <scenario>...

Scenarios: ``install`` (macOS: install.sh and the downloaded zip; else uv from nothing, then `uv tool install`),
``pipx``, ``update:<old tag>`` (the command the old app shows, a failed update, the app's own button on macOS),
``firstuse`` (projects in every state a new user brings; drawn by firstuse.mjs in Chromium when it is installed).

``published`` runs the commands as they are, against GitHub. ``candidate`` runs the same commands on this checkout:
git is told to read github.com/<repo> from a local mirror whose ``v1`` and version tag are this commit, and the
release files (built into $LGS_DIST) come from a local stand-in for the releases page. Only stdlib; meant for
throw-away CI machines: it installs, replaces and removes things in the user's home.
"""

from __future__ import annotations

import http.server
import json
import os
import platform
import re
import shutil
import signal
import socketserver
import subprocess
import sys
import threading
import time
import tomllib
import traceback
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parents[2]
GITHUB = "https://github.com/WontaeKim89/langgraph-swagger"
RAW = "https://raw.githubusercontent.com/WontaeKim89/langgraph-swagger/main/"
WIN, MAC = os.name == "nt", sys.platform == "darwin"
MODE, OUT, WANT = sys.argv[1], Path(sys.argv[2]).resolve(), sys.argv[3:]
OUT.mkdir(parents=True, exist_ok=True)
WORK = Path(os.environ.get("RUNNER_TEMP") or "/tmp").resolve() / "everyone"
VERSION = tomllib.loads((HERE / "pyproject.toml").read_text("utf-8"))["project"]["version"]
APP = "LangGraph Swagger.app"
ROWS: list[dict] = []
SCENE = ""
for s in (sys.stdout, sys.stderr):
    s.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)


def check(name: str, ok, info: object = "") -> bool:
    info = str(info).strip()
    ROWS.append({"scene": SCENE, "name": name, "ok": bool(ok), "info": info[-1500:]})
    print(f"{'PASS' if ok else 'FAIL'} [{SCENE}] {name}" + (f" · {info[-1500:]}" if info else ""))
    return bool(ok)


def readme(start: str) -> str:
    """The command that starts with ``start``, as README.md prints it; README.ko.md must print the same one."""
    found = []
    for f in ("README.md", "README.ko.md"):
        text = (HERE / f).read_text("utf-8")
        code = [ln.split("  #")[0].strip() for b in re.findall(r"```\w*\n(.*?)```", text, re.S) for ln in b.splitlines()]
        code += re.findall(r"`([^`\n]+)`", text)
        found.append(next((c for c in code if c.startswith(start)), None))
    if not found[0] or found[0] != found[1]:
        raise SystemExit(f"README.md / README.ko.md disagree on {start!r}: {found}")
    return found[0]


# ---- machine -----------------------------------------------------------------------------------
def without(path: str, *tools: str) -> str:
    """PATH without the folders that hold ``tools`` (a machine that never had them)."""
    exe = (".exe", ".cmd", "") if WIN else ("",)
    keep = [d for d in path.split(os.pathsep) if d and not any(Path(d, t + x).exists() for t in tools for x in exe)]
    return os.pathsep.join(keep)


def new_home(name: str) -> dict:
    """The environment of a user whose home folder is ``name`` and who has no uv (nor its folders) yet."""
    home = WORK / name
    shutil.rmtree(home, ignore_errors=True)
    home.mkdir(parents=True)
    drop = ("UV_", "PYTHONUTF8", "PYTHONIOENCODING", "VIRTUAL_ENV", "XDG_", "PIPX_", "LGS_", "GIT_CONFIG", "ZDOTDIR",
            "INSTALLER_", "GITHUB_PATH")
    env = {k: v for k, v in os.environ.items() if not k.startswith(drop)}
    env.update(HOME=str(home), USERPROFILE=str(home), PATH=without(os.environ["PATH"], "uv", "lgs"))
    env["SHELL"] = "/bin/zsh" if MAC else "/bin/bash"  # a CI step says bash on a Mac too; uv writes the start-up file of this one
    if WIN:
        env.update(LOCALAPPDATA=str(home / "AppData" / "Local"), APPDATA=str(home / "AppData" / "Roaming"))
        # uv asks Windows for the user's folders (the registry), not these variables
        env.update(UV_TOOL_DIR=str(home / "uv" / "tools"), UV_TOOL_BIN_DIR=str(home / ".local" / "bin"),
                   UV_CACHE_DIR=str(home / "uv" / "cache"), UV_PYTHON_INSTALL_DIR=str(home / "uv" / "python"))
        for d in ("Local", "Roaming"):
            (home / "AppData" / d).mkdir(parents=True)
    if MODE == "candidate":
        env.update(GIT_CONFIG_GLOBAL=str(WORK / "gitconfig"), UV_NO_GITHUB_FAST_PATH="1", LGS_REPO=f"{FAKE}/repo",
                   LGS_RELEASES_URL=f"{FAKE}/api/latest", LGS_INSTALL_URL=f"{FAKE}/raw/install.sh")
    return env


def shell(cmd: str, env: dict, cwd: Path | None = None, timeout: float = 900, codepage: str = "") -> subprocess.CompletedProcess:
    """``cmd`` in a newly opened terminal of this user: PowerShell, or a login shell that reads the profile files."""
    if MODE == "candidate":
        cmd = cmd.replace(RAW, f"{FAKE}/raw/")
    if WIN:
        env = {**env, "PATH": str(Path(env["HOME"], ".local", "bin")) + os.pathsep + env["PATH"]}
        args = ["cmd", "/d", "/c", f"chcp {codepage} >nul & {cmd}"] if codepage else ["powershell", "-NoProfile", "-Command", cmd]
    else:
        args = [("/bin/zsh" if MAC else "/bin/bash"), "-lic", cmd]
    print(f"$ {cmd}")
    p = subprocess.Popen(args, env=env, cwd=cwd or env["HOME"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         stdin=subprocess.DEVNULL, start_new_session=not WIN)  # fmt: skip
    try:
        out = p.communicate(timeout=timeout)[0]
    except subprocess.TimeoutExpired:  # and everything it started
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True) if WIN else os.killpg(p.pid, signal.SIGKILL)
        raise
    text = out.decode("utf-8", "replace")
    print("  | " + "\n  | ".join(text.strip().splitlines()[-25:]))
    return subprocess.CompletedProcess(cmd, p.returncode, text, "")


def app_dir(env: dict) -> Path:
    if MAC:
        return Path(env["HOME"], "Library", "Application Support", "langgraph-swagger")
    return Path(env["LOCALAPPDATA"], "langgraph-swagger") if WIN else Path(env["HOME"], ".local/share/langgraph-swagger")


def api(env: dict, path: str, body: dict | None = None, timeout: float = 30) -> dict:
    url = json.loads((app_dir(env) / "server.json").read_text("utf-8"))["url"]
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url + path, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def up(env: dict, seconds: float = 180, version: str = "") -> dict | None:
    """The app's state once its server answers (and runs ``version``), or None."""
    end = time.time() + seconds
    while time.time() < end:
        try:
            st = api(env, "api/state", timeout=5)
            if not version or st["version"] == version:
                return st
        except (OSError, ValueError, KeyError):
            pass
        time.sleep(1)
    return None


def start_app(env: dict, codepage: str = "", extra: str = "") -> subprocess.Popen:
    """`lgs app --no-open` left running in a terminal, its output kept."""
    log = open(OUT / f"app-{re.sub(r'[^a-z0-9.]+', '-', SCENE.lower())}.log", "ab")
    cmd = f"lgs app --no-open {extra}".strip()
    if WIN:
        env = {**env, "PATH": str(Path(env["HOME"], ".local", "bin")) + os.pathsep + env["PATH"]}
        args = ["cmd", "/d", "/c", f"chcp {codepage or 65001} >nul & {cmd}"]
    else:
        args = [("/bin/zsh" if MAC else "/bin/bash"), "-lic", cmd]
    return subprocess.Popen(args, env=env, cwd=env["HOME"], stdout=log, stderr=log, stdin=subprocess.DEVNULL,
                            start_new_session=True)  # fmt: skip


def stop_app(env: dict) -> None:
    try:
        api(env, "api/quit", {})
    except (OSError, ValueError, KeyError):
        pass
    f = app_dir(env) / "server.json"
    for _ in range(40):
        if not f.exists():
            return
        time.sleep(0.25)


def wait_map(env: dict, path: Path, seconds: float = 240) -> dict:
    """Open ``path`` in the app and wait until nothing runs any more: the state then."""
    r = api(env, "api/open", {"path": str(path)})
    if r.get("error") or r.get("blocked"):
        return {"refused": r}
    end = time.time() + seconds
    st: dict = {}
    while time.time() < end:
        time.sleep(1)
        st = api(env, "api/state")
        cur = st.get("current") or {}
        if not (st.get("job") or {}).get("running") and (cur.get("error") or cur.get("map")):
            break
    return st


def demo(env: dict, name: str = "내 프로젝트 1") -> Path:
    """A new user's project: the demo agent with a pyproject, in a folder with a space and Korean letters."""
    p = Path(env["HOME"], "작업 폴더", name)
    shutil.rmtree(p, ignore_errors=True)
    shutil.copytree(HERE / "examples" / "demo_agent", p / "demo_agent")
    (p / "pyproject.toml").write_text(
        '[project]\nname = "demo"\nversion = "0"\nrequires-python = ">=3.10"\n'
        'dependencies = ["langgraph>=1", "langchain-core>=1", "fastapi", "httpx"]\n', "utf-8")  # fmt: skip
    return p


def expected() -> str:
    """The version an install must give: this checkout's, or the newest release."""
    if MODE == "candidate":
        return VERSION
    with urllib.request.urlopen(GITHUB + "/releases/latest", timeout=30) as r:
        return r.geturl().rsplit("/v", 1)[1]


# ---- stand-in for GitHub (candidate) -----------------------------------------------------------
FAKE = ""


def fake_github() -> None:
    """A mirror whose v1 / v<version> are this commit, and a releases page that serves $LGS_DIST."""
    global FAKE
    mirror, dist = WORK / "mirror", Path(os.environ.get("LGS_DIST") or HERE / "dist")
    shutil.rmtree(mirror, ignore_errors=True)
    git = lambda *a: subprocess.run(["git", *a], check=True, capture_output=True, cwd=HERE)  # noqa: E731
    git("clone", "--bare", "-q", str(HERE), str(mirror))
    head = subprocess.run(["git", "rev-parse", "HEAD"], check=True, capture_output=True, text=True, cwd=HERE).stdout.strip()
    for tag in ("v1", f"v{VERSION}"):
        git("-C", str(mirror), "tag", "-f", tag, head)

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a) -> None:
            pass

        def go(self, code: int, body: bytes = b"", **headers) -> None:
            self.send_response(code)
            for k, v in headers.items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def do_GET(self) -> None:
            p, tag = self.path.split("?")[0], f"v{VERSION}"
            if p == "/raw/install.sh":
                return self.go(200, (HERE / "install.sh").read_bytes())
            if p == "/repo/releases/latest":
                return self.go(302, Location=f"{FAKE}/repo/releases/tag/{tag}")
            if p == "/api/latest":
                return self.go(200, json.dumps({"tag_name": tag, "name": tag, "body": "- candidate"}).encode())
            if p.startswith("/repo/releases/tag/"):
                return self.go(200, b"release")
            if p.startswith("/repo/releases/expanded_assets/"):
                return self.go(200, " ".join(f'"{f.name}"' for f in dist.glob("*.whl")).encode())
            m = re.match(r"/repo/releases/(?:latest/download|download/([^/]+))/(.+)$", p)
            if m and m.group(1) in (None, tag) and (dist / m.group(2)).is_file():
                return self.go(200, (dist / m.group(2)).read_bytes())
            if m and m.group(1) not in (None, tag):  # an older release: the real one
                return self.go(302, Location=f"{GITHUB}/releases/download/{m.group(1)}/{m.group(2)}")
            self.go(404)

        do_HEAD = do_GET

    http.server.HTTPServer.server_bind = socketserver.TCPServer.server_bind  # no name lookup: macOS asks for the local network
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    FAKE = f"http://127.0.0.1:{srv.server_address[1]}"
    gitconfig(mirror.as_uri())


def gitconfig(source: str) -> None:
    lines = "".join(f"\tinsteadOf = {u}\n" for u in (GITHUB, f"{FAKE}/repo"))
    (WORK / "gitconfig").write_text(f'[url "{source}"]\n{lines}[safe]\n\tdirectory = *\n', "utf-8")


# ---- scenarios ---------------------------------------------------------------------------------
def tools_first(env: dict) -> None:
    """uv the way the README says, on a machine without it."""
    check("no uv before the start", not shutil.which("uv", path=env["PATH"]), env["PATH"] if shutil.which("uv", path=env["PATH"]) else "")
    r = shell(readme("powershell" if WIN else "curl -LsSf https://astral.sh/uv"), env)
    check("uv installed with the README's command", r.returncode == 0)


def use(env: dict, native: bool = False) -> None:
    """After an install: the command in a new terminal, a map from the terminal, a project in the app."""
    want = expected()
    r = shell("lgs --version", env)
    check("`lgs` works in a new terminal", r.returncode == 0 and want in r.stdout, f"want {want}: {r.stdout}")
    p = demo(env)
    r = shell("lgs --no-open", env, cwd=p)
    model = p / ".langgraph-swagger" / "model.json"
    check("`lgs` draws a map in a new project", r.returncode == 0 and model.exists() and "Traceback" not in r.stdout, r.stdout[-300:])
    st = wait_map(env, p)
    cur = st.get("current") or {}
    check("the app opens the project", cur.get("map") and not cur.get("error"), json.dumps(cur.get("error") or cur.get("last_build") or st, ensure_ascii=False)[:600])


def install_mac(env: dict, label: str) -> None:
    global SCENE
    SCENE = f"install.sh · {label}"
    app = Path(env["HOME"], "Applications", APP)
    real = env["HOME"] == str(Path.home())
    if not real:
        env = {**env, "LGS_NO_LAUNCH": "1"}  # Finder would start it as the real user
    check("no uv before the start", not shutil.which("uv", path=env["PATH"]), shutil.which("uv", path=env["PATH"]) or "")
    r = shell(readme("curl -fsSL https://raw"), env)
    check("the README's one line succeeds", r.returncode == 0, r.stdout[-400:])
    check("the app bundle is there", (app / "Contents" / "MacOS" / "LangGraph Swagger").exists())
    bundle(app)
    if not real:
        launch(app, env)
    running(env, real)
    use(env)
    quit_app(env)
    if real:  # an update opens the app with the old server's environment, where macOS garbles a Korean home folder
        subprocess.run(["open", str(app)], env={**env, "HOME": str(WORK / "없는 홈")}, check=True)
        check("opened with a broken HOME, the app uses the account's folder", up(env, 60), "" if up(env, 2) else log_tail(env))
        quit_app(env)
    uninstall(env)


def bundle(app: Path) -> None:
    arch = subprocess.run(["lipo", "-archs", str(app / "Contents/MacOS/LangGraph Swagger")], capture_output=True, text=True).stdout
    check("runs on Apple silicon and Intel", {"arm64", "x86_64"} <= set(arch.split()), arch)
    sign = subprocess.run(["codesign", "--verify", "--deep", "--strict", str(app)], capture_output=True, text=True)
    check("signature intact", sign.returncode == 0, sign.stderr)


def launch(app: Path, env: dict) -> None:
    subprocess.Popen([str(app / "Contents/MacOS/LangGraph Swagger")], env=env, start_new_session=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)  # fmt: skip


def app_pids() -> str:
    return subprocess.run(["pgrep", "-f", f"{APP}/Contents/MacOS/"], capture_output=True, text=True).stdout.split()


def running(env: dict, shot: bool = True) -> None:
    st = up(env, 300)
    check("the app's server answers", st, "" if st else log_tail(env))
    time.sleep(12)
    st = up(env, 5)
    check("app and server still run 12 s later", st and app_pids(), f"pids {app_pids()}")
    f = OUT / f"{re.sub(r'[^a-z0-9]+', '-', SCENE.lower())}.png"
    subprocess.run(["screencapture", "-x", str(f)], capture_output=True)


def log_tail(env: dict) -> str:
    try:
        return "\n".join((app_dir(env) / "app.log").read_text("utf-8", "replace").splitlines()[-25:])
    except OSError as e:
        return str(e)


def quit_app(env: dict) -> None:
    subprocess.run(["pkill", "-TERM", "-f", f"{APP}/Contents/MacOS/"], capture_output=True)
    stop_app(env)


def uninstall(env: dict) -> None:
    """The README's uninstall lines leave nothing behind."""
    keep = {**env}
    r = shell(readme("uv tool uninstall"), keep)
    check("uninstall: the command is gone", r.returncode == 0 and shell("lgs --version", keep).returncode != 0, r.stdout[-200:])
    if MAC:
        r = shell(readme("rm -rf ~/Applications/LangGraph"), keep)
        check("uninstall: app and its data are gone", r.returncode == 0 and not Path(env["HOME"], "Applications", APP).exists() and not app_dir(env).exists())


def install_zip(env: dict, label: str = "downloaded zip", source: bool = True) -> None:
    """The zip from the Releases page, on a machine without uv: the app installs what it needs."""
    global SCENE
    SCENE = label
    url = f"{FAKE}/repo" if MODE == "candidate" else GITHUB
    dl = Path(env["HOME"], "Downloads")
    dl.mkdir(exist_ok=True)
    subprocess.run(["curl", "-fsSL", f"{url}/releases/latest/download/LangGraph-Swagger-macOS.zip", "-o", str(dl / "a.zip")], check=True)
    subprocess.run(["ditto", "-x", "-k", str(dl / "a.zip"), str(dl)], check=True)
    bundle(dl / APP)
    if MODE == "candidate" and source:
        env = {**env, "LGS_SOURCE": f"git+{GITHUB}@v1"}
    launch(dl / APP, env)
    running(env)
    r = shell(readme("~/.local/bin/uv tool update-shell"), env)
    check("the README's line puts `lgs` on PATH", r.returncode == 0, r.stdout[-200:])
    use(env)
    quit_app(env)
    uninstall(env)


def scene_install() -> None:
    global SCENE
    if MAC:
        install_mac(new_home("홍 길동"), "Korean home folder with a space")
        env = new_home("plain-user")
        env["HOME"] = env["USERPROFILE"] = str(Path.home())  # the runner's own user: Finder opens the app
        SCENE = "install.sh"
        install_mac(env, "this user")
        install_zip(new_home("zip 사용자"))
        return
    env = new_home("홍 길동")
    SCENE = "uv tool install"
    tools_first(env)
    r = shell(readme("uv tool install git+"), env)
    check("the README's install command succeeds", r.returncode == 0, r.stdout[-400:])
    cp = "949" if WIN else ""
    if WIN:
        r = shell("lgs --help", env, codepage="949")
        check("`lgs --help` in a code page 949 console", r.returncode == 0 and "Traceback" not in r.stdout, r.stdout[-200:])
    start_app(env, codepage=cp)
    st = up(env, 60)
    check("`lgs app --no-open` answers", st)
    use(env)
    second = shell("lgs app --no-open", env, timeout=60)
    check("a second `lgs app` reuses the first", second.returncode == 0 and "already running" in second.stdout, second.stdout[-200:])
    port = json.loads((app_dir(env) / "server.json").read_text("utf-8"))["url"].rstrip("/").rsplit(":", 1)[1]
    other = {**env, "LGS_APP_DIR": str(Path(env["HOME"], "other"))}
    try:
        r = shell(f"lgs app --no-open --port {port}", other, timeout=30)
        check("a port in use is explained", r.returncode != 0 and "Traceback" not in r.stdout and port in r.stdout, r.stdout[-300:])
    except subprocess.TimeoutExpired:
        check("a port in use is explained", False, "a second server started on the same port")
    stop_app(env)
    uninstall(env)


def scene_macs() -> None:
    """Macs unlike the owner's: without Apple's command line tools (so no git), and with uv from Homebrew."""
    global SCENE
    brew = Path("/opt/homebrew/bin" if platform.machine() == "arm64" else "/usr/local/bin")
    moved = [g for d in ("/opt/homebrew/bin", "/usr/local/bin") if (g := Path(d, "git")).exists()]
    for g in moved:
        subprocess.run(["sudo", "mv", str(g), f"{g}.off"], check=True)
    try:
        for name, start in (("no git", None), ("no git zip", install_zip)):
            env = new_home(name)
            stub = Path(env["HOME"], "stub")
            stub.mkdir()
            (stub / "xcode-select").write_text("#!/bin/sh\nexit 2\n")  # what it answers without the tools
            (stub / "xcode-select").chmod(0o755)
            for rc in (".zshrc", ".zprofile"):
                Path(env["HOME"], rc).write_text(f'export PATH="{stub}:$PATH"\n')
            env["PATH"] = f"{stub}{os.pathsep}{env['PATH']}"
            if start:
                start(env, "downloaded zip, no git", source=False)
                continue
            SCENE = "install.sh · no git"
            r = shell(readme("curl -fsSL https://raw"), {**env, "LGS_NO_LAUNCH": "1"})
            check("installs from the release files", r.returncode == 0 and "release files" in r.stdout, r.stdout[-400:])
            check("`lgs` in a new terminal", expected() in shell("lgs --version", env).stdout)
    finally:
        for g in moved:
            subprocess.run(["sudo", "mv", f"{g}.off", str(g)], check=True)
    SCENE = "install.sh · uv from Homebrew"
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--target", str(WORK / "uvpkg"), "uv"], check=True)
    env = new_home("homebrew-user")
    shutil.copy(WORK / "uvpkg/bin/uv", brew / "uv")
    try:
        r = shell(readme("curl -fsSL https://raw"), {**env, "LGS_NO_LAUNCH": "1"})
        check("the README's one line succeeds", r.returncode == 0, r.stdout[-400:])
        r = shell("lgs --version", env)
        check("`lgs` in a new terminal", expected() in r.stdout, r.stdout[-200:])
    finally:
        (brew / "uv").unlink()


def scene_pipx() -> None:
    global SCENE
    SCENE = "pipx"
    env = new_home("pipx 사용자")
    if not WIN:  # a bare locale, another time zone
        env.update(LC_ALL="C", LANG="C", TZ="America/Los_Angeles")
    env.update(PIPX_HOME=str(Path(env["HOME"], "pipx")), PIPX_BIN_DIR=str(Path(env["HOME"], ".local", "bin")))
    env["PATH"] = os.pathsep.join([env["PATH"], str(Path(shutil.which("pipx") or ".").parent)])
    r = shell(readme("pipx install git+"), env)
    check("the README's pipx command succeeds", r.returncode == 0, r.stdout[-400:])
    if not WIN:  # pipx ensurepath's job
        env["PATH"] = env["PIPX_BIN_DIR"] + os.pathsep + env["PATH"]
    start_app(env)
    check("`lgs app --no-open` answers", up(env, 60))
    use(env)
    p = demo(env, "no uv here")
    wait_map(env, p)
    r = api(env, "api/sync", {"path": str(p)})
    check("without uv, the environment button says what to do", "uv" in str(r.get("error")) and "http" in str(r.get("error")), r)
    stop_app(env)
    r = shell(readme("pipx install --force git+"), env)
    check("the README's pipx update command succeeds", r.returncode == 0, r.stdout[-300:])


def scene_update(old: str) -> None:
    """From ``old``: a failed update keeps it, then the command its own app shows brings the new version; recents,
    settings and the project survive and the old map is drawn again. On macOS also the app's own update button."""
    global SCENE
    SCENE = f"update from {old}"
    env = new_home("업데이트 사용자")
    if MAC:  # the updated app is opened again by Finder, as the runner's own user: be that user from the start
        env["HOME"] = env["USERPROFILE"] = str(Path.home())
    tools_first(env)
    r = shell(f"uv tool install git+{GITHUB}@{old}", env)
    check(f"{old} installed", r.returncode == 0 and old[1:] in shell("lgs --version", env).stdout, r.stdout[-300:])
    p = demo(env)
    start_app(env)
    if not check("the old app answers", up(env, 60)):
        return
    st = wait_map(env, p)
    api(env, "api/prefs", {"theme": "dark"})
    cmd = api(env, "api/state")["update"]["command"]
    before = json.loads((p / ".langgraph-swagger/model.json").read_text("utf-8"))["meta"].get("schema")
    stop_app(env)
    if MODE == "candidate":
        good, mirror = (WORK / "gitconfig").read_text("utf-8"), (WORK / "mirror").as_uri()
        gitconfig(mirror + "-gone")
        bad = env if not MAC else {**env, "LGS_REPO": f"{FAKE}/gone"}
    else:
        good, bad = "", {**env, "HTTPS_PROXY": "http://127.0.0.1:9", "HTTP_PROXY": "http://127.0.0.1:9", "ALL_PROXY": "http://127.0.0.1:9"}
    if not MAC or MODE == "candidate":
        r = shell(cmd, {**bad, "LGS_NO_LAUNCH": "1", "LGS_FROM_APP": "1"})
        check("a failed update says so", r.returncode != 0, r.stdout[-400:])
    now = shell("lgs --version", env).stdout
    check("… and keeps the old version", old[1:] in now, now)
    if good:
        (WORK / "gitconfig").write_text(good, "utf-8")
    want = expected()
    if MAC:  # the button of the native app: the same install, then it starts itself again
        app = Path(env["HOME"], "Applications", APP)
        app.parent.mkdir(exist_ok=True)
        z = WORK / "old.zip"
        subprocess.run(["curl", "-fsSL", f"{GITHUB}/releases/download/{old}/LangGraph-Swagger-macOS.zip", "-o", str(z)], check=True)
        subprocess.run(["ditto", "-x", "-k", str(z), str(app.parent)], check=True)
        (app_dir(env) / "last-upgrade").touch()  # just installed: no daily upgrade on this start
        launch(app, env)
        st = up(env, 120)
        check(f"the {old} app runs", st and st["version"] == old[1:], st and st["version"])
        wait_map(env, p)
        time.sleep(3)
        for _ in range(20):
            u = api(env, "api/update", {"action": "client", "native": True})
            if u.get("latest"):
                break
            api(env, "api/check-update", {})
            time.sleep(3)
        check("it offers the new version", (u.get("latest") or {}).get("version") == want, u.get("latest") or u.get("why"))
        api(env, "api/update", {"action": "start"})
        end = time.time() + 400
        while time.time() < end:  # nothing here starts it: the app must come back by itself
            try:
                u = api(env, "api/update", {"action": "client", "native": True})
                if u["phase"] == "failed" or u["current"] == want:
                    break
            except (OSError, ValueError, KeyError):
                pass
            time.sleep(2)
        ps = "" if u["current"] == want else subprocess.run("ps -axo pid,lstart,command | grep -i -e langgraph -e 'lgs ' | grep -v grep", shell=True, capture_output=True, text=True).stdout + log_tail(env)  # noqa: E501
        check("지금 업데이트 finishes and the app comes back by itself", u["current"] == want, f"{ {k: u.get(k) for k in ('phase', 'current', 'error')} }\n{ps}")
        info = subprocess.run(["defaults", "read", str(app / "Contents/Info"), "CFBundleShortVersionString"], capture_output=True, text=True).stdout.strip()
        check("the app bundle is the new one", info == want, info)
    else:
        if cmd == "uv tool upgrade langgraph-swagger":  # before v1.38.2: does nothing for a wheel or a pinned tag,
            cmd = readme("uv tool install --upgrade")  # and that app cannot be changed: the README's line must work
        r = shell(cmd, env)
        check("the command the old app shows (or the README's) succeeds", r.returncode == 0, f"{cmd}\n{r.stdout[-300:]}")
        start_app(env)
    st = up(env, 90, want)
    check("the new version runs", st, "" if st else shell("lgs --version", env).stdout)
    if not st:
        return
    paths = [Path(e["path"]) for e in st["recent"]]
    check("recent projects are kept", p.resolve() in [x.resolve() for x in paths], paths)
    prefs = json.loads((app_dir(env) / "prefs.json").read_text("utf-8"))
    check("settings are kept", prefs.get("theme") == "dark", prefs)
    wait_map(env, p)
    time.sleep(3)
    meta = json.loads((p / ".langgraph-swagger/model.json").read_text("utf-8"))["meta"]
    tool = {"schema": meta.get("schema"), "was": before}
    schema = int(re.search(r"^SCHEMA = (\d+)", (HERE / "src/langgraph_swagger/cli.py").read_text("utf-8"), re.M).group(1))
    check("the old map is drawn again", meta.get("schema") == schema or MODE == "published" and meta.get("schema") >= (before or 0), tool)
    if MAC:
        quit_app(env)
        uninstall(env)
    else:
        stop_app(env)


def files_of(p: Path) -> str:
    """The user's files: names and contents, without the map folder and the environment."""
    import hashlib

    h = hashlib.sha256()
    for f in sorted(p.rglob("*")):
        rel = f.relative_to(p).as_posix()
        if rel.split("/")[0] not in (".venv", ".git", ".langgraph-swagger"):
            h.update(rel.encode() + (f.read_bytes() if f.is_file() else b""))
    return h.hexdigest()


def look(env: dict, name: str) -> dict:
    """The screen of the open project in Chromium, or {} when Playwright is not installed here."""
    tool = HERE / ".github" / "e2e"
    if not (tool / "node_modules" / "playwright").exists():
        return {}
    url = json.loads((app_dir(env) / "server.json").read_text("utf-8"))["url"]
    r = subprocess.run([shutil.which("node") or "node", "firstuse.mjs", url, str(OUT / f"first-{name}.png")], cwd=tool,
                       capture_output=True, timeout=180)  # fmt: skip
    try:
        return json.loads(r.stdout.decode("utf-8", "replace").strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"nodes": 0, "text": "", "errors": [r.stderr.decode("utf-8", "replace")[-600:]]}


def scene_firstuse() -> None:
    """Projects as people bring them. Each must end in a map, or in words that say what to do."""
    global SCENE
    SCENE = "first use"
    env = new_home("첫 사용자")
    tools_first(env)
    shell(readme("uv tool install git+"), env)
    uv = str(Path(env["HOME"], ".local", "bin", "uv.exe" if WIN else "uv"))
    pkgs = ["langgraph", "langchain-core", "fastapi", "httpx"]
    py = lambda p: p / ".venv" / ("Scripts/python.exe" if WIN else "bin/python")  # noqa: E731
    run = lambda *a, **k: subprocess.run([str(x) for x in a], env=env, check=True, capture_output=True, timeout=600, **k)  # noqa: E731

    empty = demo(env, "빈 venv")
    run(uv, "venv", "--python", "3.12", empty / ".venv")
    broken = demo(env, "moved venv")  # the folder was copied from another computer
    run(uv, "venv", "--python", "3.12", broken / ".venv")
    if WIN:
        (broken / ".venv/pyvenv.cfg").write_text("home = C:\\nowhere\nversion_info = 3.12.1\n", "utf-8")
    else:
        py(broken).unlink()
        py(broken).symlink_to("/nowhere/bin/python3.12")
    other = demo(env, "python 3.10")
    run(uv, "venv", "--python", "3.10", other / ".venv")
    run(uv, "pip", "install", "--python", py(other), *pkgs)
    locked = demo(env, "uv.lock only")
    run(uv, "lock", cwd=locked)
    locked_bad = demo(env, "uv.lock 설치 실패")  # its environment cannot be made: no such Python
    run(uv, "lock", cwd=locked_bad)
    (locked_bad / ".python-version").write_text("3.99\n", "utf-8")
    syntax = demo(env, "syntax error")
    (syntax / "demo_agent" / "state.py").write_text("class State(:\n", "utf-8")
    nothing = Path(env["HOME"], "작업 폴더", "랭그래프 없음")
    nothing.mkdir()
    (nothing / "main.py").write_text("print(1)\n", "utf-8")
    closed = demo(env, "읽기 전용")

    def lock(on: bool) -> None:
        if WIN:
            subprocess.run(["icacls", str(closed), *(["/deny", "*S-1-1-0:(OI)(CI)(WD,AD)"] if on else ["/remove:d", "*S-1-1-0"])], capture_output=True)
        else:
            closed.chmod(0o555 if on else 0o755)

    lock(True)
    # git is not installed: none of the folders on PATH has it
    start_app({**env, "PATH": without(env["PATH"], "git")} if not MAC else env)
    if not check("the app starts" + ("" if MAC else " without git on this machine"), up(env, 60)):
        return
    cases = [("no .venv", demo(env, "no venv"), "static"), ("empty .venv", empty, "static"),
             (".venv of another computer", broken, "static"), (".venv with Python 3.10", other, "import"),
             ("uv.lock, no .venv", locked, "import"), ("uv.lock, environment cannot be made", locked_bad, "static"),
             ("a syntax error in the code", syntax, "static"),
             ("a folder without LangGraph", nothing, "message"), ("a folder that is not writable", closed, "message")]  # fmt: skip
    for i, (name, p, want) in enumerate(cases):
        before = files_of(p)
        st = wait_map(env, p, 420)
        cur = st.get("current") or {}
        if want == "message":
            got = (st.get("refused") or {}).get("blocked") or cur.get("error") or {}
            check(f"{name}: says what is wrong", got.get("kind") in ("no_langgraph", "read_only"), got)
        else:
            model = p / ".langgraph-swagger" / "model.json"
            mode = "none" if not model.exists() else "static" if json.loads(model.read_text("utf-8"))["meta"].get("static") else "import"
            check(f"{name}: a map ({want})", cur.get("map") and not cur.get("error") and mode == want,
                  json.dumps({"mode": mode, "error": cur.get("error"), "env": cur.get("env_issue")}, ensure_ascii=False)[:900])  # fmt: skip
        check(f"{name}: the folder is as it was", files_of(p) == before)
        if i == 0 and not MAC:
            q = urllib.parse.urlencode({"path": str(p)})
            check("without git, Versions says so", api(env, f"api/changes?{q}").get("no_git") is True)
        seen = look(env, str(i + 1))
        if seen:
            ok = not seen["errors"] and (seen["nodes"] > 0 if want != "message" else len(seen["text"]) > 80)
            check(f"{name}: on screen", ok and "Traceback (most" not in seen["text"], seen)
    lock(False)
    stop_app(env)


def main() -> int:
    global SCENE
    shutil.rmtree(WORK, ignore_errors=True)
    WORK.mkdir(parents=True)
    if MODE == "candidate":
        fake_github()
    for s in WANT:
        name, _, arg = s.partition(":")
        SCENE = s
        try:
            globals()[f"scene_{name}"](*([arg] if arg else []))
        except Exception:
            check(f"{name} ran to its end", False, traceback.format_exc())
    bad = [r for r in ROWS if not r["ok"]]
    label = f"{platform.system()} {platform.release()} {platform.machine()}"
    if MAC:
        label = f"macOS {platform.mac_ver()[0]} {platform.machine()}"
    (OUT / "rows.json").write_text(json.dumps({"os": label, "mode": MODE, "version": expected(), "rows": ROWS}, ensure_ascii=False, indent=1), "utf-8")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(f"### {label} · {MODE}: {len(ROWS) - len(bad)}/{len(ROWS)}\n\n| | scenario | check |\n|---|---|---|\n")
            f.writelines(f"| {'✅' if r['ok'] else '❌'} | {r['scene']} | {r['name']} |\n" for r in ROWS)
    print(f"\n{len(ROWS) - len(bad)}/{len(ROWS)} passed")
    for r in bad:
        print("FAILED", r["scene"], "·", r["name"], "·", r["info"][-300:])
    return 1 if bad else 0


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    raise SystemExit(main())
