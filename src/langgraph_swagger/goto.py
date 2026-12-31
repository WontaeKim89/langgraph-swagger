# ruff: noqa: E501
"""Go to definition and usages for the Code view (Cmd+click, F12), resolved by jedi.

jedi (MIT, pure Python, static) follows imports, scopes, ``self``, annotations and return values, and reads the
sources of installed libraries. It runs in a process of its own, started when code is first looked at:

* it never runs the project. jedi reads ``.py`` files as text, but would import a C extension to look inside; here
  only the standard library's own may be imported, and an audit hook refuses any other code, process, socket or
  written file. The project's Python is never started: its packages are found by their folder.
* a question that takes too long is cut off with its process, and the memory goes when nobody asks for a while.

This file is also that process (``python -I goto.py serve``), so the package is imported only by the app's half below.
A file outside the project is named ``lib:site/...`` (installed packages), ``lib:std/...`` (standard library) or
``lib:stub/...`` (typeshed, inside jedi): read-only, and nothing else outside the project can be opened.
"""

from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
from pathlib import Path

DEF_WAIT, REF_WAIT, IDLE = 8.0, 25.0, 600.0
MAX_REFS, MAX_SAME, PREVIEW = 1000, 20, 8
SOFT = {"match", "case", "type", "_"}


# --------------------------------------------------------------------------- the process that runs jedi
def _guard() -> None:
    """From here on this process only reads: no foreign code, child process, connection or written file."""
    ours = tuple({os.path.realpath(p) + os.sep for p in (sys.prefix, sys.base_prefix, sys.exec_prefix, *sys.path) if p})
    mine = lambda f: f.startswith("<") or os.path.realpath(f).startswith(ours)  # noqa: E731

    def hook(event: str, args: tuple) -> None:
        if event == "exec":
            bad = not mine(getattr(args[0], "co_filename", "<") or "<")
        elif event == "import":
            bad = bool(args[1]) and not mine(str(args[1]))  # the file of a C extension
        elif event == "open":
            mode, flags = args[1], args[2] or 0
            bad = any(c in mode for c in "wax+") if isinstance(mode, str) else bool(flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT))
        else:
            bad = event in ("subprocess.Popen", "os.system", "os.exec", "os.fork", "os.forkpty", "os.posix_spawn", "os.spawn",
                            "os.startfile", "socket.connect", "socket.bind", "ctypes.dlopen", "os.remove", "os.rename", "os.mkdir")  # fmt: skip
        if bad:
            raise PermissionError(f"refused: {event}")

    sys.addaudithook(hook)


class Reader:
    def __init__(self, root: str, dirs: list[str]) -> None:
        import jedi
        import jedi.inference.references as refs
        from jedi.api.environment import InterpreterEnvironment
        from jedi.inference.compiled import access

        jedi.settings.use_filesystem_cache = False  # the project's source is not copied anywhere
        jedi.settings.auto_import_modules = []
        load, base = access.load_module, list(sys.path)
        access.load_module = lambda state, dotted_name, sys_path: (  # type: ignore[assignment]
            load(state, dotted_name, base) if dotted_name.split(".")[0] in sys.stdlib_module_names else None)  # fmt: skip
        self.files: list[str] = []
        self.unsure: list = []  # names with the same text that lead nowhere, met while looking for usages
        self.until = 0.0
        self.cut = False
        refs.get_module_contexts_containing_name = self._modules  # jedi's own search stops after 30 files
        find = refs._find_names

        def names(ctx, leaf):  # type: ignore[no-untyped-def]
            got = find(ctx, leaf)
            if len(got) == 1 and not leaf.is_definition(include_setitem=True):
                self.unsure.append((str(ctx.py__file__()), *leaf.start_pos))
            return got

        refs._find_names = names
        self.jedi, self.root, self.dirs = jedi, root, dirs
        self.env = InterpreterEnvironment()
        src = os.path.join(root, "src")
        self.own = [root, src]
        self.project = jedi.Project(root, sys_path=[root, *([src] if os.path.isdir(src) else []), *dirs])

    def _modules(self, state, mods, name, limit_reduction=1):  # type: ignore[no-untyped-def]
        """The project files that contain the name (``self.files``: found by the app's text index)."""
        from jedi.file_io import KnownContentFileIO
        from jedi.inference.imports import load_module_from_path

        mods = list(mods)
        yield from mods
        if limit_reduction != 1:  # jedi guessing a parameter's type from its callers: this file only
            return
        seen = {str(m.py__file__()) for m in mods}
        for f in self.files:
            if f in seen:
                continue
            if time.monotonic() > self.until:
                self.cut = True
                return
            try:
                m = load_module_from_path(state, KnownContentFileIO(Path(f), _text(f)))
            except Exception:  # one unreadable file does not hide the others
                self.cut = True
                continue
            if not m.is_compiled():
                yield m.as_context()

    def script(self, file: str, line: int, col: int, word: str):  # type: ignore[no-untyped-def]
        """(script, column): None when the word is not there (the page masks values, and the file may have changed)."""
        text = _text(file)
        lines = text.split("\n")
        if not 0 < line <= len(lines):
            return None
        s = lines[line - 1]
        at = [m.start() for m in re.finditer(rf"(?<!\w){re.escape(word)}(?!\w)", s)]
        if col not in at:
            if len(at) != 1:
                return None
            col = at[0]
        # a script answers less and less (jedi counts what it inferred): a new one for each question; parsed files are kept
        return self.jedi.Script(text, path=file, project=self.project, environment=self.env), col

    @staticmethod
    def place(n) -> dict:  # type: ignore[no-untyped-def]
        return {"path": str(n.module_path) if n.module_path else "", "line": n.line or 1, "col": n.column or 0,
                "name": n.name, "type": n.type, "full": n.full_name or ""}  # fmt: skip

    def definition(self, q: dict) -> dict:
        got = self.script(q["file"], q["line"], q["col"], q["word"])
        if not got:
            return {"targets": [], "gone": True}
        s, col = got
        try:
            names = s.goto(q["line"], col, follow_imports=True, follow_builtin_imports=True)
            if not any(n.module_path for n in names):  # datetime and others are partly C: typeshed knows them
                names = s.goto(q["line"], col, follow_imports=True, follow_builtin_imports=True, prefer_stubs=True) or names
        except Exception:  # jedi gives up on some code (RecursionError, ...)
            names = []
        out = {(t["path"], t["line"], t["col"]): t for t in map(self.place, self._bound(names, q["file"], s))}
        targets = sorted((t for t in out.values() if t["path"]), key=lambda t: (t["path"] != q["file"], t["path"], t["line"]))
        r: dict = {"targets": targets}
        if not targets:
            leaf = s._module_node.get_name_of_position((q["line"], col))
            r["name"] = leaf is not None and q["word"] not in SOFT  # a comment, a string or a keyword is no name
            r["built_in"] = next((t["full"] or t["name"] for t in out.values()), "")
            r["folder"] = any(t["type"] == "namespace" for t in out.values())
            if leaf is not None:
                r.update(self.library(s, leaf))
        elif len(targets) == 1 and self._is_import(s, targets[0], q["file"]):  # it could not be followed further
            r.update(self.library(s, s._module_node.get_name_of_position((targets[0]["line"], targets[0]["col"]))), targets=[])
            r["name"] = True
        return r

    @staticmethod
    def _bound(names: list, file: str, s) -> list:  # type: ignore[no-untyped-def]
        """jedi stops at ``kw["x"] = 1`` for ``kw``: go on to where the name itself is given a value."""
        out, left, met = [], list(names), set()
        while left:
            n = left.pop(0)
            leaf = n._name.tree_name
            if not leaf or leaf.is_definition() or str(n.module_path) != file:
                out.append(n)
            elif leaf.start_pos not in met and len(met) < 50:
                met.add(leaf.start_pos)
                left += [x for x in s.goto(*leaf.start_pos) if x._name.tree_name is not leaf]
        return out or names

    def _is_import(self, s, t: dict, file: str) -> bool:  # type: ignore[no-untyped-def]
        if t["path"] != file:
            return False
        leaf = s._module_node.get_name_of_position((t["line"], t["col"]))
        d = leaf and leaf.get_definition(import_name_always=True)
        return bool(d) and d.type in ("import_from", "import_name")

    @staticmethod
    def _defines(n) -> bool:  # type: ignore[no-untyped-def]
        """An import uses the name, whatever jedi calls it."""
        d = n._name.tree_name and n._name.tree_name.get_definition(import_name_always=True)
        return bool(d) and d.type not in ("import_from", "import_name")

    def library(self, s, leaf) -> dict:  # type: ignore[no-untyped-def]
        """The library a name (or the first name of ``a.b.c``) is imported from, when that is what the code says."""
        first = leaf
        if leaf.parent.type == "trailer" and leaf.parent.parent.type in ("atom_expr", "power"):
            first = leaf.parent.parent.children[0]
        for _ in range(2):  # the name itself, then the import it stands for
            d = first.type == "name" and first.get_definition(import_name_always=True)
            if d and d.type in ("import_from", "import_name"):
                path = d.get_from_names() if d.type == "import_from" else d.get_path_for_name(first)
                if getattr(d, "level", 0) or not path:
                    return {"missing": "." * getattr(d, "level", 0) + ".".join(n.value for n in path)}
                top = path[0].value
                if any(os.path.exists(os.path.join(d, top + x)) for d in self.own for x in ("", ".py")):
                    return {"missing": ".".join(n.value for n in path)}
                return {"lib": top, "here": self._found(top)}
            try:
                at = s.goto(*first.start_pos) if first.type == "name" else []
            except Exception:
                return {}
            first = at[0]._name.tree_name if at and at[0]._name.tree_name else None
            if first is None:
                return {}
        return {}

    def _found(self, top: str) -> bool:
        from importlib.machinery import PathFinder

        try:
            return top in sys.stdlib_module_names or PathFinder.find_spec(top, [self.root, *self.dirs]) is not None
        except (ImportError, ValueError):
            return False

    def usages(self, q: dict) -> dict:
        got = self.script(q["file"], q["line"], q["col"], q["word"])
        if not got:
            return {"refs": [], "same": [], "gone": True}
        s, col = got
        self.files, self.unsure, self.cut = q["files"], [], False
        self.until = time.monotonic() + REF_WAIT * 0.7
        try:
            found = s.get_references(q["line"], col, include_builtins=False)
        except Exception:
            return {"refs": [], "same": [], "failed": True}
        root = self.root + os.sep
        refs = {(t["path"], t["line"], t["col"]): t["def"] for t in ({**self.place(n), "def": self._defines(n)} for n in found)}
        same = sorted({u for u in self.unsure if u not in refs and u[0].startswith(root)})
        return {"refs": [[*k, d] for k, d in sorted(refs.items()) if k[0].startswith(root)], "same": [list(u) for u in same],
                "cut": self.cut}  # fmt: skip


def _text(file: str) -> str:
    """As the Code view splits it into lines (codeview._masked), with the values."""
    with open(file, "rb") as fh:
        return fh.read().decode("utf-8", errors="replace").replace("\r\n", "\n")


def _serve() -> None:
    out, sys.stdout = sys.stdout, sys.stderr
    send = lambda o: (out.write(json.dumps(o) + "\n"), out.flush())  # noqa: E731
    try:
        first = json.loads(sys.stdin.readline())
        reader = Reader(first["root"], first["dirs"])
        import jedi

        jedi.Script("import os\nos.path.join('a').upper()", project=reader.project, environment=reader.env).goto(2, 21)  # typeshed's builtins
        _guard()
    except ImportError:
        send({"error": "jedi"})
        return
    send({"ready": True})
    for line in sys.stdin:
        q = json.loads(line)
        try:
            r = reader.usages(q) if q["op"] == "refs" else reader.definition(q)
        except Exception as e:  # an answer for every question
            r = {"error": type(e).__name__}
        send(r)


# --------------------------------------------------------------------------- the app's half
class Process:
    def __init__(self, root: str, dirs: list[str]) -> None:
        import queue
        import subprocess

        self.root, self.dirs = root, dirs
        self.lock, self.ready = threading.Lock(), False
        self.lines: queue.Queue = queue.Queue()
        self.proc = subprocess.Popen(
            [sys.executable, "-I", os.path.abspath(__file__), "serve"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, cwd=os.path.dirname(sys.executable), text=True, encoding="utf-8",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )  # fmt: skip
        threading.Thread(target=self._listen, daemon=True).start()
        self.timer: threading.Timer | None = None
        self._send({"root": root, "dirs": dirs})
        self._rest()

    def _listen(self) -> None:
        for line in self.proc.stdout:  # type: ignore[union-attr]
            self.lines.put(line)
        self.lines.put("")

    def _send(self, o: dict) -> None:
        try:
            self.proc.stdin.write(json.dumps(o) + "\n")  # type: ignore[union-attr]
            self.proc.stdin.flush()  # type: ignore[union-attr]
        except (OSError, ValueError):
            pass  # it ended: the answer is ""

    def _rest(self) -> None:
        if self.timer:
            self.timer.cancel()
        self.timer = threading.Timer(IDLE, self.stop)
        self.timer.daemon = True
        self.timer.start()

    def stop(self) -> None:
        if self.timer:
            self.timer.cancel()
        self.proc.kill()
        self.proc.wait()

    def ask(self, q: dict, wait: float) -> dict:
        import queue

        with self.lock:
            self._rest()
            try:
                if not self.ready:
                    hello = json.loads(self.lines.get(timeout=20) or '{"error": "ended"}')
                    if "error" in hello:
                        return hello
                    self.ready = True
                self._send(q)
                return json.loads(self.lines.get(timeout=wait) or '{"error": "ended"}')
            except queue.Empty:
                self.stop()
                return {"error": "slow"}


_procs: dict[str, Process] = {}
_procs_lock = threading.Lock()
_envs: dict[str, tuple[float, dict]] = {}


def process(root: str, dirs: list[str]) -> Process:
    with _procs_lock:
        p = _procs.get(root)
        if p and (p.proc.poll() is not None or p.dirs != dirs):
            p.stop()
            p = _procs.pop(root) and None
        if not p:
            while len(_procs) > 1:  # two projects side by side at most
                _procs.pop(next(iter(_procs))).stop()
            p = _procs[root] = Process(root, dirs)
        return p


def environment(root: str, find) -> dict:  # type: ignore[no-untyped-def]
    """Folders of the project's Python: {"site": [...], "std": folder}. ``find()`` -> its python; nothing is started."""
    old = _envs.get(root)
    if old and time.monotonic() - old[0] < 30:
        return old[1]
    py = Path(find() or sys.executable)
    top = py.parent.parent if py.parent.name.lower() in ("bin", "scripts") else py.parent
    own = str(py) == sys.executable
    std = os.path.dirname(os.__file__)
    try:
        cfg = (top / "pyvenv.cfg").read_text("utf-8", errors="replace")
    except OSError:
        cfg = ""
    home = re.search(r"^home\s*=\s*(.+?)\s*$", cfg, re.M)
    base = Path(home.group(1)) if home else py.parent
    ver = re.search(r"^version(?:_info)?\s*=\s*(\d+\.\d+)", cfg, re.M)
    tag = f"python{ver.group(1)}" if ver else "python3.*"
    for d in (*sorted((base.parent / "lib").glob(tag)), base / "Lib"):
        if (d / "os.py").is_file():
            std = str(d)
    site = [] if own else [str(d) for d in (*sorted((top / "lib").glob("python3*/site-packages")), top / "Lib" / "site-packages") if d.is_dir()]
    more = []  # packages of this project installed as "editable": folders named in .pth files, only inside the project
    for s in site:
        for pth in sorted(Path(s).glob("*.pth")):
            try:
                lines = pth.read_text("utf-8", errors="replace").splitlines()
            except OSError:
                continue
            for ln in lines:
                d = os.path.realpath(os.path.join(s, ln.strip()))
                if ln.strip() and not ln.startswith(("#", "import ", "import\t")) and d.startswith(os.path.realpath(root) + os.sep) and os.path.isdir(d):
                    more.append(d)
    _envs[root] = (time.monotonic(), {"site": site, "std": std, "more": more})
    return _envs[root][1]


def _stubs() -> str:
    import importlib.util

    spec = importlib.util.find_spec("jedi")
    return os.path.join(os.path.dirname(spec.origin), "third_party", "typeshed") if spec and spec.origin else ""


def _roots(env: dict) -> list[tuple[str, str]]:
    return [*((f"lib:site{i or ''}", d) for i, d in enumerate(env["site"])), ("lib:std", env["std"]), ("lib:stub", _stubs())]


def _name(root: str, env: dict, path: str) -> str | None:
    """How the page calls a file: its path in the project, ``lib:...``, or None when it may not be opened."""
    p = os.path.realpath(path)
    for name, d in _roots(env):  # first: .venv is inside the project, the standard library around site-packages
        if d and p.startswith(os.path.realpath(d) + os.sep):
            return f"{name}/{os.path.relpath(p, os.path.realpath(d))}".replace(os.sep, "/")
    top = os.path.realpath(root)
    return os.path.relpath(p, top).replace(os.sep, "/") if p.startswith(top + os.sep) else None


def _place(root: str, env: dict, file: str) -> tuple[str, str] | None:
    """(folder, path inside it) of a name the page sent."""
    if not file.startswith("lib:"):
        return root, file
    head, _, rest = file.partition("/")
    d = dict(_roots(env)).get(head)
    return (d, rest) if d and rest.endswith((".py", ".pyi")) else None


def read(root: str, env: dict, file: str) -> dict:
    """``codeview.read`` for a file outside the project (the same checks and masking)."""
    from langgraph_swagger import codeview

    at = _place(root, env, file)
    if not at:
        return {"error": "라이브러리의 Python 파일만 열 수 있습니다."}
    r = codeview.read(*at)
    r.pop("abs", None)
    return {**r, "file": file, "lib": _label(file)} if "error" not in r else r


def _label(file: str) -> str:
    kind, _, rest = file.partition("/")
    top = rest.split("/")[0].removesuffix(".py").removesuffix(".pyi")
    return f"{top} 라이브러리" if kind.startswith("lib:site") else "Python 표준 라이브러리" if kind == "lib:std" else "Python 타입 정의(typeshed)"


def _absolute(root: str, env: dict, file: str) -> str | None:
    from langgraph_swagger import codeview, redact

    at = _place(root, env, file)
    p = at and codeview.safe(*at)
    ok = p and p.is_file() and p.suffix in (".py", ".pyi") and not redact.denied(file) and p.stat().st_size <= codeview.MAX_BYTES
    return str(p) if ok else None


def _preview(root: str, env: dict, name: str, line: int, cache: dict) -> tuple[str, list[str]]:
    """The definition's first lines as VS Code previews them: to the next line with the same indent, at most eight."""
    from langgraph_swagger import codeview

    if name not in cache:
        cache[name] = codeview.plain(*(_place(root, env, name) or (root, name))).split("\n")
    lines = cache[name]
    if line > len(lines):
        return "", []
    ind = lambda s: len(s) - len(s.lstrip())  # noqa: E731
    end = line
    while end < min(len(lines), line + PREVIEW - 1) and (not lines[end].strip() or ind(lines[end]) > ind(lines[line - 1])):
        end += 1
    part = lines[line - 1 : end]
    cut = min((ind(x) for x in part if x.strip()), default=0)
    return lines[line - 1].strip()[:240], codeview.highlight("\n".join(x[cut:] for x in part).rstrip(), "python")


NOT = {
    "jedi": "코드 이동에 쓰는 부품(jedi)이 설치되어 있지 않습니다. 앱을 업데이트하거나 다시 설치하면 됩니다.",
    "slow": "너무 오래 걸려 멈췄습니다. 다시 시도해 보세요.",
}


def _why(word: str, r: dict) -> str:
    if r.get("error"):
        return NOT.get(r["error"], "코드를 분석하지 못했습니다. 다시 시도해 보세요.")
    if r.get("gone"):
        return "파일이 바뀌었거나 가려진 줄이라 찾지 못했습니다. 지도를 새로 고친 뒤 다시 해 보세요."
    if r.get("folder"):
        return f"{r['built_in']} 은 __init__.py 가 없는 폴더라 열 파일이 없습니다."
    if r.get("lib") and not r.get("here"):
        return f"{r['lib']} 라이브러리의 코드입니다. 이 프로젝트의 Python 환경에서 찾지 못해 열 수 없습니다."
    if r.get("lib"):
        return f"{r['lib']} 라이브러리 안에서 '{word}' 의 정의를 찾지 못했습니다."
    if r.get("missing"):
        return f"import 한 모듈 {r['missing']} 을 프로젝트에서 찾지 못했습니다."
    if r.get("built_in"):
        return f"{r['built_in']} 은 열 수 있는 Python 파일이 없습니다."
    return f"'{word}' 의 정의를 확정하지 못했습니다."


def definition(root: str, env: dict, file: str, line: int, col: int, word: str, same: bool = False) -> dict:
    """Where the name at a place is defined. ``same``: when that is not known, also list definitions of the same name."""
    path = _absolute(root, env, file)
    if not path or not word.isidentifier():
        return {"targets": []}
    dirs = [env["std"], *env["site"], *env["more"]]
    r = process(os.path.realpath(root), dirs).ask({"op": "def", "file": path, "line": line, "col": col, "word": word}, DEF_WAIT)
    out, cache, outside = [], {}, False
    for t in r.get("targets") or []:
        name = _name(root, env, t["path"])
        if not name:
            outside = True
            continue
        text, code = _preview(root, env, name, t["line"], cache)
        out.append({"file": name, "line": t["line"], "col": t["col"], "text": text, "code": code, "lib": _label(name) if name.startswith("lib:") else "",
                    "module": t["type"] == "module"})  # fmt: skip
    if out:
        here = any((t["file"], t["line"]) == (file, line) and t["col"] <= col < t["col"] + len(word) and not t["module"] for t in out)
        return {"targets": out, "here": here}
    if r.get("name") is False:  # a keyword, a comment, a string
        return {"targets": [], "none": True}
    ans = {"targets": [], "why": "프로젝트와 그 Python 환경 밖의 파일이라 열지 않습니다." if outside else _why(word, r)}
    if same and not outside and not any(r.get(k) for k in ("error", "gone", "folder", "lib", "missing")):
        ans["same"] = _same(root, word, (file, line), cache, env)
    return ans


def _files_with(root: str, word: str) -> list[str]:
    from langgraph_swagger import codeview

    ix = codeview.index(root)
    ix.refresh()
    rx = re.compile(rf"(?<!\w){re.escape(word)}(?!\w)")
    return [f for f, (_, t) in ix.files.items() if f.endswith((".py", ".pyi")) and word in t and rx.search(t)]


def _same(root: str, word: str, but: tuple, cache: dict, env: dict) -> list[dict]:
    """Functions, classes, attributes and module names called ``word``: the same name, nothing more is claimed."""
    import ast

    out: list[dict] = []
    for f in _files_with(root, word):
        try:
            tree = ast.parse(_text(os.path.join(root, f)))
        except (OSError, SyntaxError, ValueError, RecursionError):
            continue
        lines: set[tuple[int, int]] = set()
        tops = [tree, *(n for n in ast.walk(tree) if isinstance(n, ast.ClassDef))]
        for n in ast.walk(tree):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.name == word:
                lines.add((n.lineno, n.col_offset))
            elif isinstance(n, ast.Attribute) and n.attr == word and isinstance(n.ctx, ast.Store):
                lines.add((n.end_lineno or n.lineno, n.col_offset))
        for top in tops:
            for st in top.body:
                for t in st.targets if isinstance(st, ast.Assign) else [st.target] if isinstance(st, ast.AnnAssign) else []:
                    if isinstance(t, ast.Name) and t.id == word:
                        lines.add((t.lineno, t.col_offset))
        for ln, _ in sorted(lines):
            if (f, ln) == but:
                continue
            text, _code = _preview(root, env, f, ln, cache)
            out.append({"file": f, "line": ln, "col": max(0, _column(root, f, ln, word)), "text": text})
            if len(out) >= MAX_SAME:
                return out
    return out


def _column(root: str, f: str, line: int, word: str) -> int:
    m = re.search(rf"(?<!\w){re.escape(word)}(?!\w)", _text(os.path.join(root, f)).split("\n")[line - 1])
    return m.start() if m else 0


def usages(root: str, env: dict, file: str, line: int, col: int, word: str) -> dict:
    """Every place in the project that means the same thing as the name at a place, its definition included."""
    path = _absolute(root, env, file)
    if not path or not word.isidentifier():
        return {"refs": []}
    top = os.path.realpath(root)
    files = [os.path.join(top, f) for f in _files_with(root, word)]
    dirs = [env["std"], *env["site"], *env["more"]]
    r = process(top, dirs).ask({"op": "refs", "file": path, "line": line, "col": col, "word": word, "files": files}, REF_WAIT)
    if r.get("error") or r.get("gone") or r.get("failed"):
        return {"refs": [], "why": _why(word, r)}
    cache: dict = {}

    def rows(places: list) -> list[dict]:
        got = []
        for p, ln, c, *d in places[:MAX_REFS]:
            name = _name(root, env, p)
            if name and not name.startswith("lib:"):
                if name not in cache:
                    from langgraph_swagger import codeview

                    cache[name] = codeview.plain(root, name).split("\n")
                text = cache[name][ln - 1].strip()[:240] if ln <= len(cache[name]) else ""
                got.append({"file": name, "line": ln, "col": c, "text": text, "def": bool(d and d[0])})
        return got

    return {"refs": rows(r["refs"]), "same": rows(r["same"]), "cut": bool(r.get("cut")) or len(r["refs"]) > MAX_REFS}


def warm(root: str, env: dict) -> None:
    """Start the process, so the first Cmd+hover does not wait for it."""
    process(os.path.realpath(root), [env["std"], *env["site"], *env["more"]])


def _demo() -> None:
    """Definitions and usages on an invented agent: ``«name»`` marks the place asked about, ``#: file:line`` the answer."""
    import tempfile

    files = {
        "app/__init__.py": "from .graph import build as make\nfrom .state import State\n",
        "app/consts.py": 'LIMIT = 3\nname = "global"\n',
        "app/state.py": "from dataclasses import dataclass\n\n\n@dataclass\nclass State:\n    question: str\n    tries: int = 0\n\n    def short(self):\n        return self.«question»  #: app/state.py:6\n",
        "app/deco.py": "def logged(fn):\n    return fn\n",
        "app/base.py": "class Base:\n    def run(self, q):\n        return self.«prepare»(q)  #: app/base.py:5\n\n    def prepare(self, q):\n        return q\n",
        "app/graph.py": """from app import consts
from app.base import Base as Parent
from .consts import «LIMIT», name  #: app/consts.py:1
from .deco import logged
from .state import State
import missing_lib
from missing_lib.sub import Thing


class Agent(Parent):
    kind = "a"

    def __init__(self, llm):
        self.llm = llm
        self.state = State("q")

    @«logged»  #: app/deco.py:1
    def step(self):
        self.«run»("x")  #: app/base.py:2
        self.«llm».invoke("x")  #: app/graph.py:14
        return self.state.«short»()  #: app/state.py:9


def make_agent() -> Agent:
    return Agent(None)


def build(limit=«consts».LIMIT):  #: app/consts.py:1
    name = "local"
    print(«name»)  #: app/graph.py:29
    agent = make_agent()
    agent.«step»()  #: app/graph.py:18
    agent.«kind»  #: app/graph.py:11
    for item in [State("a")]:
        item.«tries»  #: app/state.py:7
    if limit > consts.«LIMIT»:  #: app/consts.py:1
        «limit» = 1  #: app/graph.py:37
    return State(«question»="x")  #: app/state.py:6


def outer(limit):
    def inner():
        return «limit»  #: app/graph.py:41
    return [«n» for n in range(3)], inner  #: app/graph.py:44


def unknown(thing):
    thing.«step»()  #: ?
    «missing_lib».go()  #: !missing_lib
    «Thing»()  #: !missing_lib
    x = "«step»"  #: -
    return x  # «step»  #: -
""",
        "parts/tool.py": "def go():\n    return 1\n",
        "names.py": "from «parts».tool import go  #: !__init__.py\nfrom parts.tool import «go»  #: parts/tool.py:1\nkw = {}\nkw['a'] = 1\nprint(«kw»)  #: names.py:3\nfrom app import «nothing»  #: !app\n",
        "main.py": "import app\nfrom app import «make», State as S  #: app/graph.py:28\n\nagent = app.«make»()  #: app/graph.py:28\n«S»(\"q\")  #: app/state.py:5\nopen(\"x\").«read»  #: lib:\nfrom datetime import datetime\ndatetime.«fromisoformat»(\"x\")  #: lib:\n",
        "evil.py": "open(__file__ + '.ran', 'w').close()\nclass E:\n    pass\n",
        "uses_evil.py": "import evil\nevil.«E»()  #: evil.py:2\n",
        "json.py": "open(__file__ + '.ran', 'w').close()\n",
    }
    ask = []
    with tempfile.TemporaryDirectory() as d:
        root = os.path.realpath(d)
        for f, text in files.items():
            Path(root, f).parent.mkdir(exist_ok=True)
            for i, ln in enumerate(text.split("\n"), 1):
                want = ln.split("#: ")[1] if "#: " in ln else ""
                for m in re.finditer("«(.+?)»", ln):
                    col = len(ln[: m.start()].replace("«", "").replace("»", ""))
                    ask.append((f, i, col, m[1], want))
            Path(root, f).write_text(text.replace("«", "").replace("»", ""), encoding="utf-8")
        Path(root, ".env").write_text("STEP=1\n")
        env = environment(root, lambda: None)
        bad = []
        for f, line, col, word, want in ask:
            r = definition(root, env, f, line, col, word, same=True)
            at = [f"{t['file']}:{t['line']}" for t in r["targets"]]
            ok = (r.get("none") and not at if want == "-" else want[1:] in r.get("why", "") and not at if want[:1] == "!"
                  else not at and [x["line"] for x in r.get("same", [])] == [18] if want == "?"
                  else bool(at) and at[0].startswith("lib:st") if want == "lib:" else at == [want])  # fmt: skip
            if not ok:
                bad.append((f, line, word, want, at, r.get("why"), env if not bad else ""))
        if bad:  # what the process itself says
            import subprocess

            ask = [{"root": root, "dirs": [env["std"]]}, {"op": "def", "file": str(Path(root, "names.py")), "line": 5, "col": 6, "word": "kw"}]
            out = subprocess.run([sys.executable, "-I", os.path.abspath(__file__), "serve"], input="\n".join(map(json.dumps, ask)) + "\n", capture_output=True, text=True)
            raise AssertionError("\n".join(map(str, bad[:5])) + f"\n{out.returncode} {out.stdout[-500:]}\n{out.stderr[-2500:]}")
        r = definition(root, env, "app/graph.py", 24, 4, "make_agent")
        assert r["here"] and "Agent" in r["targets"][0]["code"][0], r
        use = lambda *a: [(x["file"], x["line"], x["def"]) for x in usages(root, env, *a)["refs"]]  # noqa: E731
        got = use("app/consts.py", 1, 0, "LIMIT")
        assert [x[:2] for x in got] == [("app/consts.py", 1), ("app/graph.py", 3), ("app/graph.py", 28), ("app/graph.py", 36)], got
        r = usages(root, env, "app/graph.py", 18, 8, "step")
        assert [x["line"] for x in r["refs"]] == [18, 32] and [x["line"] for x in r["same"]] == [48], r
        # nothing of the project ran, and nothing outside it can be asked for
        assert not list(Path(root).rglob("*.ran"))
        for f in (".env", "../x.py", "/etc/hosts", "lib:std/../../x.py", "lib:std/LICENSE.txt", "lib:nope/a.py"):
            assert "error" in read(root, env, f) or not f.startswith("lib:"), f
            assert not definition(root, env, f, 1, 0, "STEP")["targets"], f
        p = process(root, [env["std"], *env["site"], *env["more"]])
        first = p.proc.pid
        os.environ["LGS_X"] = "1"
        p.proc.kill()
        p.proc.wait()
        assert definition(root, env, "uses_evil.py", 2, 5, "E")["targets"] and process(root, p.dirs).proc.pid != first  # started again
        for p in _procs.values():
            p.stop()
    print(f"goto ok ({len(ask)} names)")


if __name__ == "__main__":
    if sys.argv[1:] == ["serve"]:
        threading.stack_size((128 if sys.maxsize > 2**32 else 16) << 20)  # jedi recurses deeply (Windows takes less than 256 MB)
        t = threading.Thread(target=_serve)
        t.start()
        t.join()
    else:
        _demo()
