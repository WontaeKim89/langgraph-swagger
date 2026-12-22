# ruff: noqa: E501
"""Read-only code viewer for ``lgs app``: file tree, file list and highlighted source.

Everything is confined to one project root: paths are resolved (symlinks too) and
anything that lands outside the root is refused. Python is highlighted with the
stdlib tokenizer; json/yaml/toml/md get a few regexes; the rest is plain text.
"""

from __future__ import annotations

import ast
import builtins
import html
import inspect
import io
import json
import keyword
import os
import re
import subprocess
import sys
import threading
import time
import tokenize
from pathlib import Path

from . import redact

MAX_BYTES = 1_500_000
MAX_FILES = 30_000
HIDDEN = {
    ".git", ".venv", "venv", "node_modules", "__pycache__", ".mypy_cache", ".pytest_cache",
    ".ruff_cache", ".tox", ".idea", ".DS_Store", ".langgraph-swagger", ".eggs",
}  # fmt: skip
BUILTINS = set(dir(builtins))


def safe(root: str, rel: str) -> Path | None:
    """``root/rel`` when it really is inside ``root`` (after resolving symlinks), else None."""
    if "\0" in rel or os.path.isabs(rel):
        return None
    base = os.path.realpath(root)
    p = os.path.realpath(os.path.join(base, rel))
    if p != base and not p.startswith(base + os.sep):
        return None
    return Path(p)


def _hidden(rel: str) -> bool:
    return any(part in HIDDEN or part.endswith(".egg-info") for part in rel.split("/"))


def _ignored(root: str, rels: list[str]) -> set[str]:
    """Which of ``rels`` git ignores (empty when ``root`` is not in a repo)."""
    if not rels:
        return set()
    try:
        r = subprocess.run(
            ["git", "-C", root, "check-ignore", "--stdin", "-z"],
            input="\0".join(rels) + "\0", capture_output=True, text=True, timeout=10,
        )  # fmt: skip
    except (OSError, subprocess.SubprocessError):
        return set()
    return {x.rstrip("/") for x in r.stdout.split("\0") if x}


def list_dir(root: str, rel: str) -> dict:
    d = safe(root, rel)
    if not d or not d.is_dir():
        return {"error": "폴더를 열 수 없습니다."}
    items = []
    with os.scandir(d) as it:
        for e in it:
            r = f"{rel}/{e.name}" if rel else e.name
            if _hidden(r) or (e.is_symlink() and not safe(root, r)):
                continue  # a link out of the project is never shown (nor served)
            try:
                is_dir = e.is_dir()
            except OSError:
                continue
            items.append((r, e.name, is_dir))
    ignored = _ignored(root, [r for r, _, _ in items])
    items = [x for x in items if x[0] not in ignored]
    items.sort(key=lambda x: (not x[2], x[1].lower()))
    return {"entries": [{"path": r, "name": n, "dir": isd} for r, n, isd in items]}


def all_files(root: str) -> list[str]:
    """Every file under ``root`` for quick-open (git's view when it has one)."""
    try:
        r = subprocess.run(
            ["git", "-C", root, "ls-files", "-co", "--exclude-standard", "-z"],
            capture_output=True, text=True, timeout=20,
        )  # fmt: skip
        if r.returncode == 0:
            return [f for f in r.stdout.split("\0") if f and not _hidden(f)][:MAX_FILES]
    except (OSError, subprocess.SubprocessError):
        pass
    found: list[str] = []
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in HIDDEN and not d.endswith(".egg-info"))
        rel = os.path.relpath(dirpath, root).replace(os.sep, "/")
        for f in sorted(files):
            if f not in HIDDEN:
                found.append(f if rel == "." else f"{rel}/{f}".replace(os.sep, "/"))
        if len(found) >= MAX_FILES:
            break
    return found[:MAX_FILES]


def read(root: str, rel: str) -> dict:
    p = safe(root, rel)
    if not p or not p.is_file():
        return {"error": "파일을 열 수 없습니다 (프로젝트 폴더 밖이거나 없는 파일)."}
    if redact.denied(rel) or redact.denied(str(p)):
        return {"error": "시크릿 값이 들어 있을 수 있는 파일이라 열지 않습니다."}
    size = p.stat().st_size
    info = {"file": rel, "abs": str(p), "size": size}
    if size > MAX_BYTES:
        return {**info, "too_big": True}
    data = p.read_bytes()
    if b"\0" in data[:8192]:
        return {**info, "binary": True}
    lang = language(rel)
    return {**info, "lang": lang, "lines": highlight(_masked(data), lang)}


def _masked(data: bytes) -> str:
    return redact.text(data.decode("utf-8", errors="replace").replace("\r\n", "\n"))


def plain(root: str, rel: str) -> str:
    """The text ``read`` would show (same checks, same masking), without the highlighting; "" when it shows none."""
    try:
        p = safe(root, rel)
        if not p or not p.is_file() or redact.denied(rel) or redact.denied(str(p)) or p.stat().st_size > MAX_BYTES:
            return ""
        data = p.read_bytes()
    except OSError:
        return ""
    return "" if b"\0" in data[:8192] else _masked(data)


# --------------------------------------------------------------------------- code search
MAX_HITS, MAX_TEXT, SLOW = 500, 200_000_000, 2.0  # lines returned; text kept a project; seconds a regex may take
_indexes: dict[str, Index] = {}


def _scan(files, rx, cap, alive=lambda: True):  # type: ignore[no-untyped-def]  # its source also runs in the worker
    """Lines of ``files`` ((name, text), ...) that match ``rx``: totals, and the first ``cap`` with their match spans."""
    total, seen, hits = 0, 0, []
    for name, text in files:
        if not alive():
            return None
        n = 0
        for i, line in enumerate(text.split("\n"), 1):
            m = next((m for m in rx.finditer(line) if m.group()), None)
            if m:
                n += 1
                if len(hits) < cap:
                    base = len(line) - len(line.lstrip())
                    at = m.start() - 24 if m.start() - base > 48 else base  # far along the line: from just before the match
                    spans = [[max(0, x.start() - at), min(240, x.end() - at)] for x in rx.finditer(line[: at + 240]) if x.group() and x.end() > at]
                    hits.append([name, i, line[at : at + 240].rstrip(), spans[:20], at > base])
        total, seen = total + n, seen + bool(n)
    return {"total": total, "files": seen, "hits": hits}


# A pattern the user wrote can take forever ((a+)+$ on one long line) and a Python thread cannot be stopped: its own
# process can, on every system.
_WORKER = """import json, re, sys
%s
q = json.loads(sys.stdin.buffer.read())
try:
    out = _scan(q["files"], re.compile(q["rx"], q["flags"]), q["cap"])
except (re.error, OverflowError, RecursionError):
    out = {"error": "정규식이 올바르지 않습니다.", "kind": "regex"}
sys.stdout.buffer.write(json.dumps(out).encode())
"""


class Index:
    """One project's searchable text in memory: what the Code view shows, so a masked value is not in it."""

    def __init__(self, root: str) -> None:
        self.root, self.at = root, 0.0
        self.files: dict[str, tuple] = {}  # name -> ((mtime, size), text)
        self.defs: dict[str, tuple] = {}  # name -> (the same stamp, [(first line, def line, last line, function)])
        self.partial = False
        self.lock = threading.Lock()
        self.turn: dict[str, int] = {}  # page -> its newest search
        self.proc: dict[str, subprocess.Popen] = {}

    def refresh(self) -> None:
        """Read what is new or changed; every other file stays as it is."""
        with self.lock:
            if self.at and time.monotonic() - self.at < 2:
                return
            old, new, size, self.partial = self.files, {}, 0, False
            for f in sorted(all_files(self.root), key=lambda f: (not f.endswith((".py", ".pyi")), f)):
                try:
                    st = os.stat(os.path.join(self.root, f))
                except OSError:
                    continue
                stamp = (st.st_mtime_ns, st.st_size)
                new[f] = old[f] if f in old and old[f][0] == stamp else (stamp, plain(self.root, f))
                size += len(new[f][1])
                if size > MAX_TEXT:
                    self.partial = True
                    break
            self.files, self.at = new, time.monotonic()

    def functions(self, f: str) -> list[tuple]:
        stamp = self.files[f][0]
        if f not in self.defs or self.defs[f][0] != stamp:
            out = []
            try:
                tree = ast.parse(Path(self.root, f).read_bytes()) if f.endswith(".py") else ast.Module([], [])
                for n in ast.walk(tree):
                    if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        out.append((min([n.lineno, *(d.lineno for d in n.decorator_list)]), n.lineno, n.end_lineno, n.name))
            except (OSError, SyntaxError, ValueError, RecursionError):
                pass
            self.defs[f] = (stamp, sorted(out))
        return self.defs[f][1]

    def warm(self) -> None:
        self.refresh()
        for f in list(self.files):
            self.functions(f)

    def search(self, q: str, case: bool, word: bool, regex: bool, page: str) -> dict:
        mine = self.turn[page] = self.turn.get(page, 0) + 1
        alive = lambda: self.turn[page] == mine  # noqa: E731
        if page in self.proc:
            self.proc[page].kill()
        self.refresh()
        if not alive():
            return {"dropped": True}
        rx = q if regex else re.escape(q)
        if word:  # a side that is no word character ("interrupt(") has no word to end there
            w = "[A-Za-z0-9_]" if q.isascii() else r"\w"  # a Korean particle after a name ("foo를") does not extend it, as in git grep -w
            rx = ("" if not regex and not re.match(r"\w", q) else f"(?<!{w})") + f"(?:{rx})" + ("" if not regex and not re.search(r"\w$", q) else f"(?!{w})")
        flags = 0 if case else re.IGNORECASE
        files = [(f, t) for f, (_, t) in self.files.items() if t]
        if regex:
            got = self._worker(files, rx, flags, page)
        else:
            low = q.lower()
            got = _scan(((f, t) for f, t in files if (q in t if case else low in t.lower())), re.compile(rx, flags), MAX_HITS, alive)
        if not alive() or got is None:
            return {"dropped": True}
        if "error" in got:
            return got
        hits = []
        for f, line, text, at, cut in got["hits"]:
            inside = [d for d in self.functions(f) if d[0] <= line <= d[2]]
            hits.append({"file": f, "line": line, "text": ("…" if cut else "") + text, "at": [[a + cut, b + cut] for a, b in at],
                         "fn": inside[-1][3] if inside else "", "in": sorted({n for d in inside for n in d[:2]})})  # fmt: skip
        return {**got, "hits": hits, "cut": got["total"] > len(hits), "partial": self.partial}

    def _worker(self, files: list, rx: str, flags: int, page: str) -> dict | None:
        code = _WORKER % inspect.getsource(_scan)
        proc = self.proc[page] = subprocess.Popen(
            [sys.executable, "-I", "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )  # fmt: skip
        try:
            out, _ = proc.communicate(json.dumps({"files": files, "rx": rx, "flags": int(flags), "cap": MAX_HITS}).encode(), timeout=SLOW)
            return json.loads(out)
        except subprocess.TimeoutExpired:
            return {"error": "2초 안에 끝나지 않아 멈췄습니다. 정규식을 더 단순하게 써 보세요.", "kind": "slow"}
        except (OSError, ValueError):  # killed by a newer search
            return None
        finally:
            proc.kill()
            proc.communicate()
            if self.proc.get(page) is proc:
                del self.proc[page]


def index(root: str) -> Index:
    if root not in _indexes:
        while len(_indexes) > 2:  # the last few projects only: each keeps its text in memory
            _indexes.pop(next(iter(_indexes)))
        _indexes[root] = Index(root)
    return _indexes[root]


def warm(root: str) -> None:
    """Read the project in the background, so the first search does not wait for it."""
    if root not in _indexes:
        threading.Thread(target=index(root).warm, daemon=True).start()


def search(root: str, q: str, case: bool = False, word: bool = False, regex: bool = False, page: str = "") -> dict:
    if len(q) < 2 or len(q) > 300:
        return {"total": 0, "files": 0, "hits": [], "cut": False, "short": len(q) < 2}
    return index(root).search(q, case, word, regex, page)


# --------------------------------------------------------------------------- highlighting
def language(name: str) -> str:
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    return {
        "py": "python", "pyi": "python", "json": "json", "yaml": "yaml", "yml": "yaml",
        "toml": "toml", "ini": "toml", "cfg": "toml", "md": "md",
    }.get(ext, "text")  # fmt: skip


def _render(lines: list[str], spans: dict[int, list[tuple[int, int, str]]]) -> list[str]:
    out = []
    for i, line in enumerate(lines):
        parts, pos = [], 0
        for c1, c2, cls in sorted(spans.get(i, [])):
            if c1 < pos:
                continue
            parts.append(html.escape(line[pos:c1], quote=False))
            parts.append(f'<span class="t{cls}">{html.escape(line[c1:c2], quote=False)}</span>')
            pos = c2
        parts.append(html.escape(line[pos:], quote=False))
        out.append("".join(parts))
    return out


def _python_spans(text: str, lines: list[str]) -> dict:
    spans: dict[int, list] = {}

    def add(start: tuple[int, int], end: tuple[int, int], cls: str) -> None:
        (r1, c1), (r2, c2) = start, end
        for r in range(r1, r2 + 1):
            if r - 1 < len(lines):
                a = c1 if r == r1 else 0
                b = c2 if r == r2 else len(lines[r - 1])
                if b > a:
                    spans.setdefault(r - 1, []).append((a, b, cls))

    fstart = getattr(tokenize, "FSTRING_START", -1)
    fend = getattr(tokenize, "FSTRING_END", -2)
    layout = {tokenize.NEWLINE, tokenize.NL, tokenize.INDENT, tokenize.DEDENT}
    prev, line_start, deco, fdepth, fbegin = "", True, False, 0, (0, 0)
    try:
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            t, s = tok.type, tok.string
            if t == fstart:  # a whole f-string, expressions included, is one string
                if fdepth == 0:
                    fbegin = tok.start
                fdepth += 1
                continue
            if fdepth:
                if t == fend:
                    fdepth -= 1
                    if fdepth == 0:
                        add(fbegin, tok.end, "s")
                        prev, line_start = "", False
                continue
            cls = ""
            if t == tokenize.COMMENT:
                cls = "c"
            elif t == tokenize.STRING:
                cls = "s"
            elif t == tokenize.NUMBER:
                cls = "n"
            elif t == tokenize.OP and s == "@" and line_start:
                cls, deco = "d", True
            elif t == tokenize.NAME:
                if deco:
                    cls = "d"
                elif keyword.iskeyword(s):
                    cls = "k"
                elif prev in ("def", "class"):
                    cls = "f"
                elif s in ("self", "cls"):
                    cls = "v"
                elif s in BUILTINS and prev != ".":
                    cls = "b"
            if deco and not (t == tokenize.NAME or (t == tokenize.OP and s in "@.")):
                deco = False
            if cls:
                add(tok.start, tok.end, cls)
            if t not in layout and t != tokenize.COMMENT:
                prev = s
            line_start = t in layout or (line_start and t == tokenize.COMMENT)
    except (tokenize.TokenError, IndentationError, SyntaxError):
        pass  # highlight what tokenized; the rest stays plain
    return spans


_RX = {
    "json": r'(?P<k>"(?:[^"\\]|\\.)*"(?=\s*:))|(?P<s>"(?:[^"\\]|\\.)*")|(?P<b>\b(?:true|false|null)\b)|(?P<n>-?\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b)',
    "yaml": r'(?P<c>(?:^|(?<=\s))#.*$)|(?P<k>^\s*(?:- )?[\w.\-/"\']+(?=\s*:(?:\s|$)))|(?P<s>"(?:[^"\\]|\\.)*"|\'[^\']*\')|(?P<b>\b(?:true|false|null|yes|no)\b)|(?P<n>\b\d+(?:\.\d+)?\b)',
    "toml": r'(?P<c>[#;].*$)|(?P<f>^\s*\[.*\]\s*$)|(?P<k>^\s*[\w.\-"]+(?=\s*=))|(?P<s>"(?:[^"\\]|\\.)*"|\'[^\']*\')|(?P<b>\b(?:true|false)\b)|(?P<n>\b\d+(?:\.\d+)?\b)',
    "md": r"(?P<f>^#{1,6} .*$)|(?P<s>`[^`]+`)|(?P<k>\*\*[^*]+\*\*)|(?P<c>^\s*>.*$)",
}
_RXC = {k: re.compile(v) for k, v in _RX.items()}


def highlight(text: str, lang: str) -> list[str]:
    """One HTML string per line; classes ``tk ts tc tn tf tb td tv``."""
    lines = text.split("\n")
    if lang == "python":
        return _render(lines, _python_spans(text, lines))
    rx = _RXC.get(lang)
    spans: dict[int, list] = {}
    if rx:
        for i, line in enumerate(lines):
            if len(line) < 2000:
                spans[i] = [
                    (m.start(), m.end(), m.lastgroup)
                    for m in rx.finditer(line)
                    if m.end() > m.start()
                ]
    return _render(lines, spans)


if __name__ == "__main__":  # self-check
    import tempfile

    got = highlight(
        '@app.route("/x")\ndef f(self, n=1):  # hi\n    return f"{n}" + len("a")\n', "python"
    )
    assert got[0].startswith('<span class="td">@</span><span class="td">app</span>'), got[0]
    assert '<span class="tk">def</span> <span class="tf">f</span>' in got[1], got[1]
    assert '<span class="tc"># hi</span>' in got[1] and '<span class="tv">self</span>' in got[1]
    assert (
        '<span class="ts">f&quot;{n}&quot;</span>' in got[2]
        or '<span class="ts">f"{n}"</span>' in got[2]
    ), got[2]
    assert '<span class="tb">len</span>' in got[2]
    assert (
        highlight('s = """a\nb"""', "python")[1] == '<span class="ts">b&quot;&quot;&quot;</span>'
        or highlight('s = """a\nb"""', "python")[1] == '<span class="ts">b"""</span>'
    )
    assert highlight("<x>", "text") == ["&lt;x&gt;"]
    with tempfile.TemporaryDirectory() as d:
        Path(d, "a.py").write_text("x = 1\n")
        os.symlink("/etc", Path(d, "out"))
        assert (
            safe(d, "a.py")
            and not safe(d, "../x")
            and not safe(d, "out/hosts")
            and not safe(d, "/etc/hosts")
        )
        assert read(d, "a.py")["lines"][0].startswith("x = ")
        assert "error" in read(d, "out/hosts")
        key = "sk-" + "A1b2C3d4E5f6G7h8I9j0K1l2"
        Path(d, "a.py").write_text(
            f'@tool\ndef pick(x):\n    y = interrupt(x)  # 안내 문구, interrupts를\n    return interrupts\nKEY = "{key}"\n' + "z = '" + "a" * 5000 + "!'\n", encoding="utf-8")
        Path(d, ".env").write_text("TOKEN_VALUE=hunter22\n")
        Path(d, "big.txt").write_text("needle\n" * 300_000)
        os.symlink("/etc/hosts", Path(d, "hosts.txt"))
        find = lambda q, **k: [(h["file"], h["line"]) for h in search(d, q, **k)["hits"]]  # noqa: E731
        assert find("interrupt") == [("a.py", 3), ("a.py", 4)] and find("INTERRUPT(") == [("a.py", 3)]
        assert find("INTERRUPT", case=True) == [] and find("interrupt(", word=True) == [("a.py", 3)]
        assert find("interrupts", word=True) == [("a.py", 3), ("a.py", 4)] and find("문", word=True) == []
        assert find("interrupt", word=True) == [("a.py", 3)] and find("안내") == [("a.py", 3)]
        hit = search(d, "interrupt(")["hits"][0]
        assert hit["fn"] == "pick" and hit["in"] == [1, 2] and hit["text"][slice(*hit["at"][0])] == "interrupt(", hit
        # neither a masked value, a secret file, a too big one nor a link out of the project can be found
        assert not find(key) and not find(key[3:9]) and not find("hunter22") and not find("needle") and not find("localhost")
        assert find(r"^KEY\s*=", regex=True) == [("a.py", 5)]
        assert search(d, "(((", regex=True)["kind"] == "regex"
        t0 = time.monotonic()
        assert search(d, "(a+)+$", regex=True)["kind"] == "slow" and time.monotonic() - t0 < 6
        Path(d, "a.py").write_text("changed = 1\n")
        index(d).at -= 5
        assert find("changed") == [("a.py", 1)] and not find("interrupt")
    print("codeview ok")
