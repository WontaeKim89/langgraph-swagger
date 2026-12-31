"""``lgs``: one word to map the LangGraph project you are standing in.

    lgs                       # find the graph, build the map, open it
    lgs app.graph:build_graph # pick the graph yourself (remembered next time)
    lgs serve --open          # any other langgraph-swagger command passes through
    lgs app                   # the same in a window: pick a folder, see the map

The tool is usually installed globally (``uv tool install`` / ``pipx``), but the
build must import *your* project, so it is re-run with the project's Python
(``.venv``, ``venv``, ``$VIRTUAL_ENV`` or ``uv run``). Set ``LGS_PYTHON`` to force one.
Finding the graph is static (AST only): nothing is imported until the build.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import webbrowser
from pathlib import Path

from langgraph_swagger.cli import COMMANDS, STATE_DIR, build_command, load_spec, main
from langgraph_swagger.pyver import choose

SKIP_DIRS = {"tests", "test", "scripts", "node_modules", "site-packages", "build", "dist"}
DEFAULT_EXCLUDES = ["tests", "scripts", ".venv", "venv"]
PREFERRED = re.compile(r"^((create|build|get|make)_(\w+_)?graph|graph)$")


# --------------------------------------------------------------------------- project
def project_root(cwd: Path) -> Path:
    """cwd, or the first parent that is not a package (so ``pkg.mod`` imports work)."""
    root = cwd
    while (root / "__init__.py").exists() and root.parent != root:
        root = root.parent
    return root


def py_files(root: Path):
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [
            d
            for d in dirs
            if not d.startswith((".", "__"))
            and d not in SKIP_DIRS
            and d != "venv"
            and not (Path(dirpath, d) / "pyvenv.cfg").exists()
        ]
        for f in files:
            if f.endswith(".py") and not (
                f.startswith("test_") or f.endswith("_test.py") or f == "conftest.py"
            ):
                yield Path(dirpath, f)


def infra_files(root: Path):
    """The non-Python files the Infra view reads (Terraform, Dockerfile, compose, k8s, CI, .env
    templates, .sql): watched for changes and touched before a build like the .py files."""
    from langgraph_swagger.infra import SKIP_DIRS as INFRA_SKIP
    from langgraph_swagger.infra import _Scan

    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [
            d for d in dirs
            if (not d.startswith((".", "__")) or d == ".github")
            and d not in INFRA_SKIP and d != "venv"
            and not (Path(dirpath, d) / "pyvenv.cfg").exists()
        ]  # fmt: skip
        for f in files:
            if f.endswith(".sql") or f[-3:] != ".py" and _Scan.kind_of_file(f, f.lower()):
                yield Path(dirpath, f)


def touch_files(root: Path):
    """Read one byte of every file a build reads, yielding (phase, n, total, path).

    A cloud-synced folder (iCloud "Desktop & Documents") can hold files that are not
    downloaded yet; reading one blocks until it arrives, possibly forever. Doing it
    up front, where a watchdog can see it stop, beats hanging somewhere deep inside.
    """
    files = []
    for f in py_files(root):
        files.append(f)
        yield "scan", len(files), 0, f
    for f in infra_files(root):
        files.append(f)
        yield "scan", len(files), 0, f
    extra = [root / "langgraph.json", root / "pyproject.toml", root / STATE_DIR / "build.json"]
    files += [f for f in extra if f.exists()]
    for i, f in enumerate(files, 1):
        yield "read", i, len(files), f  # before the read, so a watcher sees which one hangs
        try:
            with open(f, "rb") as fh:
                fh.read(1)
        except OSError:
            pass


def icloud_place(path: Path) -> str:
    """ "iCloud Drive", "~/Desktop" or "~/Documents" when ``path`` is iCloud-synced, else ""."""
    home, p = Path.home(), Path(os.path.abspath(path))
    mobile = home / "Library" / "Mobile Documents"
    if p == mobile or mobile in p.parents:
        return "iCloud Drive"
    for name in ("Desktop", "Documents"):
        top = home / name
        if (p == top or top in p.parents) and (mobile / "com~apple~CloudDocs" / name).exists():
            return f"~/{name}"
    return ""


def is_dataless(path: Path) -> bool:
    """macOS: the file's contents are still only in the cloud (SF_DATALESS)."""
    try:
        return bool(getattr(os.lstat(path), "st_flags", 0) & 0x40000000)
    except OSError:
        return False


def module_name(root: Path, path: Path) -> str:
    parts = list(path.relative_to(root).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


# --------------------------------------------------------------------------- detection
def _is_compile(node: ast.AST | None) -> bool:
    """``<builder>.compile(...)``, not ``re.compile("pattern")``."""
    if not (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "compile"
    ):
        return False
    recv = node.func.value
    if isinstance(recv, ast.Name) and recv.id in ("re", "regex"):
        return False
    return not (node.args and isinstance(node.args[0], (ast.Constant, ast.JoinedStr)))


def _is_stategraph(node: ast.AST | None) -> bool:
    if not isinstance(node, ast.Call):
        return False
    f = node.func
    return (isinstance(f, ast.Name) and f.id == "StateGraph") or (
        isinstance(f, ast.Attribute) and f.attr == "StateGraph"
    )


def _add_nodes(tree: ast.AST, receiver: str | None = None) -> int:
    return sum(
        1
        for n in ast.walk(tree)
        if isinstance(n, ast.Call)
        and isinstance(n.func, ast.Attribute)
        and n.func.attr == "add_node"
        and (
            receiver is None or (isinstance(n.func.value, ast.Name) and n.func.value.id == receiver)
        )
    )


def _no_required_args(fn: ast.FunctionDef) -> bool:
    a = fn.args
    positional = a.posonlyargs + a.args
    return len(a.defaults) == len(positional) and all(d is not None for d in a.kw_defaults)


def _returns_graph(fn: ast.FunctionDef) -> bool:
    built = {
        t.id
        for n in ast.walk(fn)
        if isinstance(n, ast.Assign) and _is_stategraph(n.value)
        for t in n.targets
        if isinstance(t, ast.Name)
    }
    return any(
        isinstance(n, ast.Return)
        and (
            _is_compile(n.value)
            or _is_stategraph(n.value)
            or (isinstance(n.value, ast.Name) and n.value.id in built)
        )
        for n in ast.walk(fn)
    )


def _imported(tree: ast.AST) -> dict[str, str]:
    """local name -> module.name of every ``from module import name`` in a file."""
    return {
        a.asname or a.name: f"{n.module}.{a.name}"
        for n in ast.walk(tree)
        if isinstance(n, ast.ImportFrom) and n.module
        for a in n.names
    }


def is_agent_call(node: ast.AST | None, names: dict[str, str]) -> bool:
    """``create_agent(...)`` (LangChain) or LangGraph's ``create_react_agent(...)``: a compiled graph.
    LangChain's older function of the second name returns no graph, so the import decides."""
    if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
        return False
    return bool(re.fullmatch(r"langchain\.agents(\.\w+)*\.create_agent|langgraph\.prebuilt(\.\w+)*\.create_react_agent",
                             names.get(node.func.id, "")))  # fmt: skip


def is_entrypoint(node: ast.AST, names: dict[str, str]) -> bool:
    """A function under LangGraph's ``@entrypoint(...)`` (Functional API)."""
    return any(
        isinstance(d, ast.Call) and isinstance(d.func, ast.Name) and names.get(d.func.id) == "langgraph.func.entrypoint"
        for d in getattr(node, "decorator_list", [])
    )


def _inner_graphs(tree: ast.Module) -> set[str]:
    """Names this file gives to ``add_node``, or uses inside a function it gives to ``add_node``:
    a compiled graph among them is a sub-graph, not where the agent starts."""
    given = {
        n.id
        for c in ast.walk(tree)
        if isinstance(c, ast.Call) and getattr(c.func, "attr", "") == "add_node"
        for a in [*c.args, *(k.value for k in c.keywords)]
        for n in ast.walk(a)
        if isinstance(n, ast.Name)
    }
    for fn in tree.body:
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) and fn.name in given:
            given |= {n.id for n in ast.walk(fn) if isinstance(n, ast.Name)}
    return given


def scan_file(root: Path, path: Path) -> list[dict]:
    """Compiled graphs, agents, entrypoints and graph-returning functions defined at module level."""
    try:
        text = path.read_text("utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    if not any(w in text for w in (".compile(", "StateGraph", "create_agent", "create_react_agent", "entrypoint")):
        return []
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    mod, out, names, inner = module_name(root, path), [], _imported(tree), _inner_graphs(tree)
    for node in tree.body:
        if isinstance(node, ast.Assign) and (_is_compile(node.value) or is_agent_call(node.value, names)):
            recv = getattr(node.value.func, "value", None)
            size = _add_nodes(tree, recv.id) if isinstance(recv, ast.Name) else 0
            for t in node.targets:
                if isinstance(t, ast.Name):
                    out.append({"target": f"{mod}:{t.id}", "name": t.id, "nodes": size, "inner": t.id in inner})
        elif is_entrypoint(node, names):
            out.append({"target": f"{mod}:{node.name}", "name": node.name, "nodes": 0})
        elif isinstance(node, ast.FunctionDef) and _no_required_args(node) and _returns_graph(node):
            out.append(
                {"target": f"{mod}:{node.name}", "name": node.name, "nodes": _add_nodes(node)}
            )
    return out


def from_langgraph_json(root: Path) -> list[dict]:
    path = root / "langgraph.json"
    if not path.exists():
        return []
    try:
        graphs = json.loads(path.read_text("utf-8")).get("graphs", {})
    except (OSError, ValueError):
        return []
    out = []
    for key, spec in graphs.items() if isinstance(graphs, dict) else ():
        if isinstance(spec, dict):  # {"path": "./agent.py:graph", "description": ...}
            spec = spec.get("path") or ""
        file, _, attr = str(spec).partition(":")
        if file.endswith(".py"):
            try:
                file = module_name(root, Path(os.path.normpath(root / file)))
            except ValueError:  # ../elsewhere.py: not in this project
                continue
        out.append({"target": f"{file}:{attr}", "name": attr, "nodes": 0, "langgraph_json": True})
        out[-1]["key"] = key
    return out


def find_graphs(root: Path) -> list[dict]:
    """Best first: langgraph.json (the key main or agent, then most nodes, then as listed), then graphs
    that are not a sub-graph of another one, create_*graph-style names, most nodes."""
    cands = {c["target"]: c for c in reversed(from_langgraph_json(root))}  # listed twice: its first place counts
    for f in py_files(root):
        for c in scan_file(root, f):
            cands.setdefault(c["target"], c)["nodes"] = c["nodes"]
    listed = [c for c in reversed(cands.values()) if c.get("langgraph_json")]
    listed.sort(key=lambda c: (c["key"] not in ("main", "agent"), -c["nodes"]))
    rank = {c["target"]: i for i, c in enumerate(listed)}
    return sorted(
        cands.values(),
        key=lambda c: (
            rank.get(c["target"], len(rank)),
            c.get("inner", False),
            not PREFERRED.match(c["name"]),
            -c["nodes"],
            c["target"],
        ),
    )


def find_api(root: Path, target: str) -> str | None:
    """The one FastAPI app (or, failing that, router) file that imports the target module."""
    tmod = target.partition(":")[0]
    apps, routers = [], []
    for f in py_files(root):
        try:
            text = f.read_text("utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if tmod not in text or ("FastAPI(" not in text and "APIRouter(" not in text):
            continue
        mod = module_name(root, f)
        if mod == tmod:
            continue
        try:
            tree = ast.parse(text)
        except SyntaxError:
            continue
        if any(
            (isinstance(n, ast.ImportFrom) and n.module == tmod)
            or (isinstance(n, ast.Import) and any(a.name == tmod for a in n.names))
            for n in ast.walk(tree)
        ):
            (apps if "FastAPI(" in text else routers).append(mod)
    for group in (apps, routers):
        if len(group) == 1:
            return group[0]
    return None  # ponytail: ambiguous or none -> skip; pass --import yourself


# --------------------------------------------------------------------------- interpreter
def envs_dir() -> Path:
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "langgraph-swagger" / "envs"


def own_env(root: Path) -> Path:
    """The environment ``uv run`` makes for a project that has a lock file but no .venv: in the cache folder,
    so that opening a project adds nothing to it."""
    root = Path(os.path.abspath(root))
    return envs_dir() / f"{root.name}-{hashlib.sha1(str(root).encode()).hexdigest()[:8]}"


STATE_NOTE = "environment from uv.lock, kept outside the project"
UV_FAILED = 97  # the exit code of uv_python's command when uv could not make the environment


def uv_python(root: Path) -> list[str]:
    """``python`` for a project with a lock file and no .venv: ``uv sync`` into ``own_env`` first, then that Python.
    The lock file is used as it is (--frozen), and the project itself is not built (egg-info would land in its
    folder); ``load_target`` finds a src/ layout by itself."""
    uv, env, ver = shutil.which("uv") or "uv", str(own_env(root)), choose(root)["version"]  # uv's newest may lack wheels
    code = (
        "import os, subprocess as s, sys; uv, root, env, ver, *args = sys.argv[1:]; "
        "os.environ['UV_PROJECT_ENVIRONMENT'] = env; "
        f"s.run([uv, 'sync', '--frozen', '--no-install-project', '--project', root, '--python', ver]).returncode and sys.exit({UV_FAILED}); "
        "open(os.path.join(env, 'lgs-ready'), 'w').close(); "  # an install that was cut off must not pass for a whole one
        "sys.exit(s.run([os.path.join(env, *(('Scripts', 'python.exe') if os.name == 'nt' else ('bin', 'python'))), *args]).returncode)"
    )
    return [sys.executable, "-c", code, uv, str(root), env, ver]


def runs(python: Path) -> bool:
    """Is there a Python behind this path? A virtualenv copied from another computer, or whose Python was removed,
    has a launcher that only prints an error (on Windows; elsewhere it is a dead link)."""
    if not python.exists() or os.name != "nt":
        return python.exists()
    try:
        cfg = (python.parent.parent / "pyvenv.cfg").read_text("utf-8", errors="replace")
    except OSError:
        return True
    home = re.search(r"^home\s*=\s*(.+?)\s*$", cfg, re.M)
    return not home or Path(home.group(1)).exists()


def project_python(root: Path, remembered: str | None) -> list[str]:
    if os.environ.get("LGS_PYTHON"):
        return [os.environ["LGS_PYTHON"]]
    if remembered and runs(Path(remembered)) and envs_dir() not in Path(remembered).parents:
        return [remembered]
    bindir = "Scripts" if os.name == "nt" else "bin"
    # root, then parents up to the repo top (e.g. examples/ inside a repo with one .venv)
    for d in (root, *root.parents):
        for venv in (d / ".venv", d / "venv"):
            for exe in ("python", "python.exe"):
                if runs(venv / bindir / exe):
                    return [str(venv / bindir / exe)]
        if (d / ".git").exists():
            break
    if os.environ.get("VIRTUAL_ENV"):
        exe = Path(os.environ["VIRTUAL_ENV"], bindir, "python.exe" if os.name == "nt" else "python")
        if exe.exists():
            return [str(exe)]
    if (root / "uv.lock").exists() and shutil.which("uv"):
        made, exe = own_env(root), "Scripts/python.exe" if os.name == "nt" else "bin/python"
        try:
            if runs(made / exe) and (made / "lgs-ready").stat().st_mtime >= (root / "uv.lock").stat().st_mtime:
                return [str(made / exe)]
        except OSError:
            pass
        return uv_python(root)
    return [sys.executable]


# --------------------------------------------------------------------------- plan
def load_build_json(root: Path) -> dict:
    return load_spec(root / STATE_DIR)


def plan(root: Path, argv: list[str], remembered: dict) -> tuple[list[str] | None, list[dict]]:
    """Build arguments for ``lgs [argv]`` in ``root``: (None, []) when no graph is found.

    No arguments reuses ``build.json``; a leading ``module:attr`` names the target,
    otherwise the best detected candidate is used. The candidates come back too.
    """
    if not argv and remembered.get("argv"):
        return remembered["argv"], []
    cands = find_graphs(root)
    if argv and not argv[0].startswith("-"):
        target, rest = argv[0], argv[1:]
    elif cands:
        target, rest = cands[0]["target"], argv
    else:
        return None, []
    build_argv = [target, *rest]
    if not _has(rest, "--root"):
        build_argv += ["--root", str(root)]
    if not _has(rest, "--exclude"):
        for e in DEFAULT_EXCLUDES:
            build_argv += ["--exclude", e]
    if "--quiet-target-logs" not in rest:
        build_argv.append("--quiet-target-logs")
    if not _has(rest, "--import"):
        api = find_api(root, target)
        if api:
            build_argv += ["--import", api]
    return build_argv, cands


# --------------------------------------------------------------------------- entry
def _has(argv: list[str], flag: str) -> bool:
    return any(a == flag or a.startswith(flag + "=") for a in argv)


def run(argv: list[str]) -> int:
    no_open = "--no-open" in argv
    argv = [a for a in argv if a != "--no-open"]
    if argv and argv[0] == "build":
        argv = argv[1:]
    root = project_root(Path.cwd())
    remembered = load_build_json(root)

    build_argv, cands = plan(root, argv, remembered)
    if build_argv is None:
        print(
            f"lgs: no LangGraph graph found under {root}; run `lgs <module:attr>` to name it",
            file=sys.stderr,
        )
        return 1
    if not argv and remembered.get("argv"):
        print(f"lgs: {build_argv[0]} (from {STATE_DIR}/build.json)", file=sys.stderr)
    else:
        print(f"lgs: {build_argv[0]}", file=sys.stderr)
        if len(cands) > 1 and not (argv and not argv[0].startswith("-")):
            print("     other graphs (pick one with `lgs <target>`):", file=sys.stderr)
            for c in cands[1:8]:
                print(f"       {c['target']}", file=sys.stderr)
        if _arg(build_argv, "--import") and not _has(argv, "--import"):
            print(f"lgs: API entry {_arg(build_argv, '--import')}", file=sys.stderr)

    python = project_python(root, remembered.get("python") if not argv else None)
    cmd = build_command({"python": python, "argv": build_argv})
    shown = f"uv ({STATE_NOTE})" if len(python) > 1 else python[0]
    print(f"lgs: building with {shown}", file=sys.stderr)
    code = subprocess.run(cmd, cwd=root).returncode
    if code == UV_FAILED and len(python) > 1:  # offline, a package without a wheel, ...: a map from the source text instead
        print("lgs: uv could not make the project's environment; reading the source text only", file=sys.stderr)
        cmd = build_command({"python": sys.executable, "argv": build_argv})
        code = subprocess.run(cmd, cwd=root).returncode
    if code:
        return code
    out_dir = Path(
        _arg(build_argv, "--dir") or Path(_arg(build_argv, "--root") or root) / STATE_DIR
    )
    page = out_dir.resolve() / "index.html"
    print(f"lgs: {page}", file=sys.stderr)
    if not no_open:
        webbrowser.open(page.as_uri())
    return 0


def _arg(argv: list[str], flag: str) -> str | None:
    for i, a in enumerate(argv):
        if a == flag and i + 1 < len(argv):
            return argv[i + 1]
        if a.startswith(flag + "="):
            return a.split("=", 1)[1]
    return None


def utf8_mode(module: str) -> None:
    """Windows: rerun in Python's UTF-8 mode. Its default code page (cp1252, cp949 on a
    Korean PC) cannot decode git's / the build's UTF-8 output, nor Korean file names in
    every path. Children (the probe, the build, uv) inherit PYTHONUTF8=1. Every git the
    app runs also gets core.longpaths (hidden checkouts sit deep in %LOCALAPPDATA%)."""
    if os.name != "nt":
        return
    if "GIT_CONFIG_COUNT" not in os.environ:  # git >= 2.31; never overrides the user's own
        os.environ.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="core.longpaths",
                          GIT_CONFIG_VALUE_0="true")  # fmt: skip
    if sys.flags.utf8_mode:
        return
    os.environ["PYTHONUTF8"] = "1"
    p = subprocess.Popen([sys.executable, "-X", "utf8", "-m", module, *sys.argv[1:]])
    while True:
        try:
            raise SystemExit(p.wait())
        except KeyboardInterrupt:  # Ctrl+C reaches the child too: wait for it to stop
            pass


def no_git_dialog() -> None:
    """A Mac without Apple's command line tools has a /usr/bin/git that only opens a dialog asking to install
    them, at every call. There, git is simply missing: a stand-in on PATH says so and nothing pops up."""
    if sys.platform != "darwin" or shutil.which("git") != "/usr/bin/git":
        return
    if subprocess.run(["/usr/bin/xcode-select", "-p"], capture_output=True).returncode == 0:
        return
    d = envs_dir().parent / "no-git"
    d.mkdir(parents=True, exist_ok=True)
    (d / "git").write_text("#!/bin/sh\necho 'git is not installed (run: xcode-select --install)' >&2\nexit 127\n")
    (d / "git").chmod(0o755)
    os.environ["PATH"] = f"{d}{os.pathsep}{os.environ['PATH']}"


def entry(argv: list[str] | None = None) -> int:
    if argv is None:
        utf8_mode("langgraph_swagger.lgs")
        no_git_dialog()
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] in (["--version"], ["-V"]):  # before v1.23.2 this was taken for a folder to map
        return main(argv)
    if argv and argv[0] == "app":
        from langgraph_swagger import app

        return app.main(argv[1:])
    if argv and argv[0] == "mcp":  # the in-app chat engine's tools (stdio MCP server)
        from langgraph_swagger import mcp

        return mcp.main(argv[1:])
    if argv and argv[0] == "make-app":
        from langgraph_swagger import macapp

        return macapp.main(argv[1:])
    if argv and (argv[0] in COMMANDS - {"build"} or argv[0] in ("-h", "--help")):
        if argv[0] in ("-h", "--help"):
            print(__doc__)
            return 0
        return main(argv)
    return run(argv)


def _demo() -> None:
    """python -m langgraph_swagger.lgs --selftest: which graph is picked first."""
    import tempfile

    sub = """
from langgraph.graph import StateGraph
from langgraph.prebuilt import create_react_agent
from langgraph.func import entrypoint
s = StateGraph(dict)
s.add_node("a", a); s.add_node("b", b); s.add_node("c", c)
inner_search = s.compile()
m = StateGraph(dict)
m.add_node("search", inner_search)
main_app = m.compile()
helper = create_react_agent("openai:x", [])
@entrypoint()
def flow(x): ...
"""
    old = "from langchain.agents import create_react_agent\nexecutor = create_react_agent(llm, tools, prompt)\n"
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / "agent.py").write_text(sub, "utf-8")
        (root / "old.py").write_text(old, "utf-8")
        (root / "cron.py").write_text("graph = g.compile()\n", "utf-8")
        got = [c["target"] for c in find_graphs(root)]
        assert got[:2] == ["cron:graph", "agent:main_app"] and got[-1] == "agent:inner_search", got
        assert {"agent:helper", "agent:flow"} <= set(got) and "old:executor" not in got, got
        spec = {"graphs": {"cron": "./cron.py:graph", "first": {"path": "./agent.py:main_app"}, "agent": "./agent.py:helper"}}
        (root / "langgraph.json").write_text(json.dumps(spec), "utf-8")
        got = [c["target"] for c in find_graphs(root)]
        assert got[:3] == ["agent:helper", "agent:main_app", "cron:graph"], got
        assert len(got) == len(set(got)), got
    _demo_moved()
    print("ok")


def _demo_moved() -> None:
    """build.json read from a project that was moved, renamed or copied: the folder it is in now decides."""
    import tempfile

    with tempfile.TemporaryDirectory() as d:
        top = Path(os.path.realpath(d))
        old, new, site = top / "내 작업" / "old agent", top / "내 작업" / "새 agent", top / "site"
        py = Path(".venv", "Scripts" if os.name == "nt" else "bin", "python")
        for p in (old, new):
            (p / STATE_DIR).mkdir(parents=True)
            (p / py).parent.mkdir(parents=True)
            (p / py).write_text("")
        site.mkdir()

        def at(where: Path, base: str, sep: str = os.sep, **kw) -> dict:
            j = lambda *x: sep.join([base, *x])  # noqa: E731
            argv = ["app.graph:make", "--exclude", "docs", "--import", "app.api", "--out", j("docs", "map.html"),
                    "--json", str(site / "m.json"), "--mermaid-js", str(top / "gone.js"), "--root", base, "--dir", j(STATE_DIR)]
            spec = {"python": j(*py.parts), "pkg": j("gone"), "argv": argv, "schema": 3, **kw}
            (where / STATE_DIR / "build.json").write_text(json.dumps(spec), "utf-8")
            return load_build_json(where)

        here = lambda *x: str(new.joinpath(*x))  # noqa: E731
        want = ["app.graph:make", "--exclude", "docs", "--import", "app.api", "--out", here("docs", "map.html"),
                "--json", str(site / "m.json"), "--root", str(new), "--dir", here(STATE_DIR)]
        same = at(old, str(old))
        assert same["argv"][-1] == str(old / STATE_DIR) and "--mermaid-js" in same["argv"], same  # not moved: as recorded
        for got in (at(new, str(old)), at(new, str(top / "gone")), at(new, "/Users/김 철수/old", "/"),
                    at(new, "C:\\Users\\김 철수\\old", "\\")):  # copied, moved, from a Mac, from Windows
            assert got["argv"] == want and got["python"] == here(*py.parts) and "pkg" not in got, got
        assert build_command(got)[-len(want):] == want
        assert "python" not in at(new, str(old), python=str(top / "gone" / "python"))
        assert at(new, str(old), python=sys.executable)["python"] == sys.executable  # outside the project, still there
        # the code in a sub-folder, the map at the top: the user's choice stays
        (new / "backend").mkdir()
        got = at(new, str(old), argv=["g:g", f"--out={old / 'x.html'}", "--root", str(old / "backend"), "--dir", str(old / STATE_DIR)])
        assert got["argv"] == ["g:g", "--out", here("x.html"), "--root", here("backend"), "--dir", here(STATE_DIR)], got


if __name__ == "__main__":
    if sys.argv[1:] == ["--selftest"]:
        raise SystemExit(_demo())
    raise SystemExit(entry())
