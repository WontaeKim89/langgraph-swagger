# ruff: noqa: E501
"""Read-only code viewer for ``lgs app``: file tree, file list and highlighted source.

Everything is confined to one project root: paths are resolved (symlinks too) and
anything that lands outside the root is refused. Python is highlighted with the
stdlib tokenizer; json/yaml/toml/md get a few regexes; the rest is plain text.
"""

from __future__ import annotations

import builtins
import html
import io
import keyword
import os
import re
import subprocess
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
    text = redact.text(data.decode("utf-8", errors="replace").replace("\r\n", "\n"))
    lang = language(rel)
    return {**info, "lang": lang, "lines": highlight(text, lang)}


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
    print("codeview ok")
