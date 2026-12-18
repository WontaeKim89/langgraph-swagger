"""A suggested change for each Refactoring item: the exact lines to delete, as a unified diff.

``attach(repo, items)`` sets ``item["fix"]`` from the AST alone (no LLM, no run, nothing written):

* ``remove`` - delete what the rule proved dead: the function with its decorators and the
  imports only it used, the add_node / add_edge lines and path-map entries of a node or
  route key, the dead if-block, the field declaration, the whole file of a sub-agent.
* ``suggest`` - a mechanical, behaviour-keeping patch for a fix item (HTTP call wrapped in
  try/except that re-raises, with a placeholder comment). Labelled 제안 in the UI.
* ``highlight`` - no safe patch: the current code with the risky lines marked.

Every patch must still parse; one that would not falls back to ``highlight`` with the reason.
Each file entry has display hunks (``[sign, old, new, text]`` like changes.unified) and the
git-apply-able ``patch`` text.
"""

from __future__ import annotations

import ast
import difflib
import os
import re
import subprocess
from typing import Any

CTX = 3
SHOW_MAX = 400  # display lines per file; the patch text stays whole


class Skip(Exception):
    """This item gets no patch; the message says why (shown under the code)."""


# --------------------------------------------------------------------------- one file's edits
class Ed:
    def __init__(self, src: str) -> None:
        self.src = src
        self.lines = src.splitlines(keepends=True)
        self.start = [0]
        for ln in self.lines:
            self.start.append(self.start[-1] + len(ln))
        self.cuts: list[tuple[int, int, str]] = []  # (from, to, replacement) in characters
        self.stmts: list[ast.stmt] = []  # statements to delete, resolved in finish()
        self.tidy: set = set()  # ids of statements whose blank lines / comments above go too

    def off(self, line: int, col: int = 0) -> int:
        if line > len(self.lines):
            return len(self.src)
        raw = self.lines[line - 1].encode()[:col]
        return self.start[line - 1] + len(raw.decode(errors="ignore"))

    def text(self, line: int) -> str:
        return self.lines[line - 1] if 0 < line <= len(self.lines) else ""

    def cut_lines(self, a: int, b: int, repl: str = "") -> None:
        self.cuts.append((self.off(a), self.off(b + 1), repl))

    def cut(self, n: Any, repl: str = "", end: Any = None) -> None:
        e = end or n
        self.cuts.append(
            (self.off(n.lineno, n.col_offset), self.off(e.end_lineno, e.end_col_offset), repl)
        )

    def seg(self, n: Any) -> str:
        return self.src[self.off(n.lineno, n.col_offset) : self.off(n.end_lineno, n.end_col_offset)]

    def own_lines(self, a: Any, b: Any) -> bool:
        """a..b alone on their lines (only whitespace before, an optional comma / comment after)."""
        before = self.text(a.lineno).encode()[: a.col_offset].decode(errors="ignore")
        after = self.text(b.end_lineno).encode()[b.end_col_offset :].decode(errors="ignore")
        return not before.strip() and re.fullmatch(r"\s*,?\s*(#.*)?\s*", after) is not None

    def del_elt(self, elts: list, i: int, keys: list | None = None) -> None:
        """Drop element i of a list / tuple / dict literal (dict: pass its keys)."""
        first = lambda j: keys[j] if keys and keys[j] is not None else elts[j]  # noqa: E731
        a, b = first(i), elts[i]
        if self.own_lines(a, b):
            self.cut_lines(a.lineno, b.end_lineno)
        elif i + 1 < len(elts):
            nx = first(i + 1)
            self.cuts.append(
                (self.off(a.lineno, a.col_offset), self.off(nx.lineno, nx.col_offset), "")
            )
        elif i:
            pv = elts[i - 1]
            self.cuts.append(
                (
                    self.off(pv.end_lineno, pv.end_col_offset),
                    self.off(b.end_lineno, b.end_col_offset),
                    "",
                )
            )
        else:
            self.cut(a, end=b)

    def del_stmt(self, s: ast.stmt, tidy: bool = False) -> None:
        if all(s is not x for x in self.stmts):
            self.stmts.append(s)
        if tidy:
            self.tidy.add(id(s))

    def finish(self, tree: ast.Module) -> str:
        """Resolve statement deletions (an emptied block keeps one ``pass``) and apply every cut."""
        gone = {id(s) for s in self.stmts}
        blocks: list[list] = []
        for n in ast.walk(tree):
            for fld in ("body", "orelse", "finalbody"):
                b = getattr(n, fld, None)
                if isinstance(b, list) and b and isinstance(b[0], ast.stmt):
                    blocks.append(b)
            for h in getattr(n, "handlers", []) or []:
                blocks.append(h.body)
        for b in blocks:
            mine = [s for s in b if id(s) in gone]
            if not mine:
                continue
            emptied = len(mine) == len(b) and b is not tree.body
            for k, s in enumerate(mine):
                lo = min([s.lineno] + [d.lineno for d in getattr(s, "decorator_list", [])])
                hi = s.end_lineno
                if (
                    self.text(lo)
                    .encode()[: s.col_offset if lo == s.lineno else 0]
                    .decode(errors="ignore")
                    .strip()
                ):
                    raise Skip("한 줄에 문장이 여러 개라 줄 단위로 삭제할 수 없습니다.")
                if emptied and k == 0:
                    ind = re.match(r"\s*", self.text(lo)).group(0)
                    self.cut_lines(lo, hi, f"{ind}pass\n")
                    continue
                if id(s) in self.tidy:
                    while lo > 1 and self.text(lo - 1).strip().startswith("#"):
                        lo -= 1
                    nxt = self.text(hi + 1)
                    if hi >= len(self.lines) or not nxt.strip():
                        while lo > 1 and not self.text(lo - 1).strip():
                            lo -= 1
                self.cut_lines(lo, hi)
        return self.apply()

    def apply(self) -> str:
        cuts = sorted(set(self.cuts))
        out, at = [], 0
        for a, b, r in cuts:
            if a < at:  # overlapping cuts: both delete, keep the wider one
                if r:
                    raise Skip("삭제 범위가 겹칩니다.")
                at = max(at, b)
                continue
            out.append(self.src[at:a] + r)
            at = b
        out.append(self.src[at:])
        return "".join(out)


# --------------------------------------------------------------------------- helpers
def _const(n: Any, v: str | None = None) -> bool:
    return isinstance(n, ast.Constant) and isinstance(n.value, str) and (v is None or n.value == v)


def _cname(n: Any) -> str:
    return getattr(n, "id", getattr(n, "attr", ""))


def _parents(t: ast.AST) -> dict:
    p = {}
    for n in ast.walk(t):
        for c in ast.iter_child_nodes(n):
            p[id(c)] = n
    return p


def _stmt_of(node: Any, par: dict) -> Any:
    while node is not None and not isinstance(node, ast.stmt):
        node = par.get(id(node))
    return node


def _def_at(t: ast.Module, line: int | None, name: str = "") -> Any:
    best = None
    for n in ast.walk(t):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            lines = {n.lineno} | {d.lineno for d in n.decorator_list}
            if line in lines and (not name or n.name == name):
                return n
            if name and n.name == name and line and abs(n.lineno - line) <= 3:
                best = n
    return best


def _used(t: ast.AST) -> set:
    """Names a module still needs: loads and identifier-like words in strings (annotations, __all__)."""  # noqa: E501
    out = set()
    for n in ast.walk(t):
        if isinstance(n, ast.Name):
            out.add(n.id)
        elif _const(n):
            out |= set(re.findall(r"[A-Za-z_]\w*", n.value)) if len(n.value) < 200 else set()
    return out


def _abs_mod(repo: Any, f: str, n: ast.ImportFrom) -> str:
    base = n.module or ""
    if n.level:
        pkg = (
            repo.mod_of[f].split(".")
            if f.endswith("__init__.py")
            else repo.mod_of[f].split(".")[:-1]
        )
        base = ".".join(pkg[: len(pkg) - n.level + 1] + ([base] if base else []))
    return base


def _imported_elsewhere(repo: Any, f: str, name: str) -> bool:
    """``from <this module> import name`` in another file, or ``mod.name`` anywhere: a re-export."""
    me = repo.mod_of.get(f)
    if repo.attrs[name]:
        return True
    for g, t in repo.T.items():
        if g == f or t is None:
            continue
        for n in ast.walk(t):
            if isinstance(n, ast.ImportFrom) and _abs_mod(repo, g, n) == me:
                if any(a.name in (name, "*") for a in n.names):
                    return True
    return False


# --------------------------------------------------------------------------- the patch for one item
def _index_eol(root: str, f: str) -> str:
    """How git stores ``f``: "lf", "crlf", or "" (not tracked / no git). A CRLF file on
    disk whose blob is LF (core.autocrlf on Windows) takes an LF patch: ``git apply``
    turns the worktree file to LF before matching, the same as ``git diff`` shows it."""
    try:
        r = subprocess.run(["git", "ls-files", "--eol", "--", f], cwd=root,
                           capture_output=True, text=True, timeout=5)  # fmt: skip
    except (OSError, subprocess.SubprocessError):
        return ""
    m = re.match(r"i/(\w+)", r.stdout)
    return m.group(1) if m and m.group(1) in ("lf", "crlf") else ""


class Patch:
    def __init__(self, repo: Any) -> None:
        self.repo = repo
        self.eds: dict[str, Ed] = {}
        self.deleted: list[str] = []
        self.crlf: set[str] = set()  # files with Windows line ends: the patch keeps them
        self.orphans: dict[
            str, set
        ] = {}  # file -> function names to drop if nothing refers to them now

    def ed(self, f: str) -> Ed:
        if f not in self.eds:
            with open(os.path.join(self.repo.root, f), "rb") as fh:
                raw = fh.read()
            if b"\r\n" in raw and _index_eol(self.repo.root, f) != "lf":
                self.crlf.add(f)
            # edited with "\n" (universal newlines); _file puts "\r\n" back into the patch
            self.eds[f] = Ed(raw.decode("utf-8").replace("\r\n", "\n"))
        return self.eds[f]

    def files(self) -> list[dict]:
        out = []
        for f in self.deleted:
            out.append(_file(f, self.ed(f).src, "", "deleted", f in self.crlf))
        for f, e in self.eds.items():
            if f in self.deleted:
                continue
            old = e.src
            new = e.finish(self.repo.T[f])
            new = self._orphans(f, new)
            new = self._imports(f, old, new)
            try:
                ast.parse(new)
            except SyntaxError as exc:
                raise Skip(f"삭제하면 {f} 에 문법 오류가 생깁니다({exc.msg}).") from exc
            if new != old:
                out.append(_file(f, old, new, "modified", f in self.crlf))
        return out

    def _orphans(self, f: str, new: str) -> str:
        names = self.orphans.get(f)
        if not names:
            return new
        t = ast.parse(new)
        used = _used(t)
        e = Ed(new)
        for n in t.body:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name in names:
                elsewhere = self.repo.strs[n.name] - sum(
                    _const(x, n.name) for x in ast.walk(self.repo.T[f])
                )
                if n.name in used or elsewhere or _imported_elsewhere(self.repo, f, n.name):
                    continue
                e.del_stmt(n, tidy=True)
        return e.finish(t) if e.stmts else new

    def _imports(self, f: str, old: str, new: str) -> str:
        """Drop module-level import names the removed code was the last user of."""
        if f.endswith("__init__.py"):
            return new
        t = ast.parse(new)
        before, now = _used(ast.parse(old)), _used(t)
        e = Ed(new)
        for s in t.body:
            if not isinstance(s, (ast.Import, ast.ImportFrom)) or "noqa" in e.text(s.lineno):
                continue
            bound = lambda a: a.asname or a.name.split(".")[0]  # noqa: E731
            drop = [
                a for a in s.names
                if a.name != "*" and bound(a) in before and bound(a) not in now
                and not _imported_elsewhere(self.repo, f, bound(a))
            ]  # fmt: skip
            if not drop:
                continue
            if len(drop) == len(s.names):
                e.del_stmt(s)
                continue
            keep = [a for a in s.names if a not in drop]
            names = ", ".join(a.name + (f" as {a.asname}" if a.asname else "") for a in keep)
            head = (
                f"from {'.' * s.level}{s.module or ''} import "
                if isinstance(s, ast.ImportFrom)
                else "import "
            )
            tail = re.search(r"\s+#.*$", e.text(s.end_lineno).rstrip("\n"))
            e.cut_lines(
                s.lineno, s.end_lineno, head + names + (tail.group(0) if tail else "") + "\n"
            )
        return e.finish(t) if (e.stmts or e.cuts) else new


def _file(path: str, old: str, new: str, status: str, crlf: bool = False) -> dict:
    """One file's diff. ``crlf``: the file on disk ends lines with CRLF (a Windows checkout
    with core.autocrlf), so the patch's content lines do too, or ``git apply`` rejects it."""
    a = old.splitlines(keepends=True)
    b = new.splitlines(keepends=True)
    body = []
    for ln in difflib.unified_diff(
        a, b, f"a/{path}", "/dev/null" if status == "deleted" else f"b/{path}", n=CTX
    ):
        body.append(ln if ln.endswith("\n") else ln + "\n\\ No newline at end of file\n")
    if crlf:
        # the last line without a newline has no CR either
        body[2:] = [ln[:-1] + "\r\n" if ln[:1] in " +-" and "\\ No newline" not in ln else ln
                    for ln in body[2:]]  # fmt: skip
    head = f"diff --git a/{path} b/{path}\n" + (
        "deleted file mode 100644\n" if status == "deleted" else ""
    )
    patch = head + "".join(body)
    hunks, add, dele, shown = [], 0, 0, 0
    o = n = 0
    for ln in body[2:]:
        if ln.startswith("@@"):
            m = re.match(r"@@ -(\d+)(?:,\d+)? \+(\d+)", ln)
            o, n = int(m.group(1)), int(m.group(2))
            hunks.append({"head": ln.rstrip("\n"), "lines": []})
            continue
        if ln.startswith("\\"):
            continue
        sg, tx = ln[0], ln[1:].split("\n")[0].rstrip("\r")
        row = [sg, o if sg != "+" else None, n if sg != "-" else None, tx[:400]]
        o += sg != "+"
        n += sg != "-"
        add += sg == "+"
        dele += sg == "-"
        if shown < SHOW_MAX:
            hunks[-1]["lines"].append(row)
        shown += 1
    return {
        "path": path,
        "status": status,
        "add": add,
        "del": dele,
        "hunks": hunks,
        "big": shown > SHOW_MAX,
        "patch": patch,
    }


def _marks(repo: Any, spans: list[tuple[str, int, int]]) -> list[dict]:
    """Highlight-only view: each file's marked lines with 3 lines around them, as context hunks."""
    by: dict[str, set] = {}
    for f, a, b in spans:
        if f and a:
            by.setdefault(f, set()).update(range(a, (b or a) + 1))
    out = []
    for f, marks in by.items():
        try:
            with open(os.path.join(repo.root, f), encoding="utf-8") as fh:
                lines = fh.read().splitlines()
        except OSError:
            continue
        keep = sorted(
            {x for m in marks for x in range(m - CTX, m + CTX + 1) if 0 < x <= len(lines)}
        )
        hunks: list[dict] = []
        for x in keep[:SHOW_MAX]:
            if not hunks or x != hunks[-1]["lines"][-1][1] + 1:
                hunks.append({"head": f"@@ {x} @@", "lines": []})
            hunks[-1]["lines"].append(["!" if x in marks else " ", x, x, lines[x - 1][:400]])
        for h in hunks:
            h["head"] = f"@@ -{h['lines'][0][1]},{len(h['lines'])} @@"
        out.append(
            {
                "path": f,
                "status": "modified",
                "add": 0,
                "del": 0,
                "hunks": hunks,
                "big": len(keep) > SHOW_MAX,
            }
        )
    return out


# --------------------------------------------------------------------------- per rule
def _graph_calls(repo: Any, names: tuple) -> list[tuple[str, Any, dict]]:
    out = []
    for f, t in repo.T.items():
        if t is None:
            continue
        par = None
        for n in ast.walk(t):
            if isinstance(n, ast.Call) and _cname(n.func) in names:
                par = par or _parents(t)
                out.append((f, n, par))
    return out


def _whole_stmt(call: ast.Call, par: dict) -> ast.stmt:
    s = par.get(id(call))
    if not isinstance(s, ast.Expr) or s.value is not call:
        raise Skip("빌더 호출이 다른 식 안에 있어(연쇄 호출 등) 줄 단위로 삭제할 수 없습니다.")
    return s


def _path_map(call: ast.Call) -> Any:
    if len(call.args) > 2:
        return call.args[2]
    return next((k.value for k in call.keywords if k.arg == "path_map"), None)


def _node_wiring(repo: Any, P: Patch, name: str, out_target: str | None = None) -> tuple[int, Any]:
    """Delete (or rewire, when out_target is given) everything naming node ``name``.

    Returns (string constants handled, the node's function name if passed as a Name)."""
    handled, fn = 0, None
    calls = _graph_calls(
        repo,
        ("add_node", "add_edge", "add_conditional_edges", "set_entry_point", "set_finish_point"),
    )
    for f, c, par in calls:
        e = P.ed(f)
        a0 = c.args[0] if c.args else None
        kind = _cname(c.func)
        if kind == "add_node":
            if _const(a0, name):
                handled += 1
                if len(c.args) > 1 and isinstance(c.args[1], ast.Name):
                    fn = (f, c.args[1].id)
                P.ed(f).del_stmt(_whole_stmt(c, par))
            elif isinstance(a0, ast.Name) and a0.id == name and len(c.args) == 1:
                fn = (f, a0.id)
                P.ed(f).del_stmt(_whole_stmt(c, par))
            continue
        if kind in ("set_entry_point", "set_finish_point") and _const(a0, name):
            handled += 1
            if out_target is not None and kind == "set_entry_point":
                e.cut(a0, out_target)
            else:
                e.del_stmt(_whole_stmt(c, par))
            continue
        if kind == "add_edge" and len(c.args) > 1:
            src_hit, dst_hit = _const(a0, name), _const(c.args[1], name)
            if isinstance(a0, (ast.List, ast.Tuple)):
                src_hit = any(_const(x, name) for x in a0.elts)
                if src_hit:
                    raise Skip("여러 노드를 기다리는 경로(join)에 포함되어 있습니다.")
            if src_hit or dst_hit:
                handled += src_hit + dst_hit
                if out_target is not None and dst_hit and not src_hit:
                    e.cut(c.args[1], out_target)
                else:
                    e.del_stmt(_whole_stmt(c, par))
            continue
        if kind == "add_conditional_edges":
            if _const(a0, name):
                handled += 1
                handled += sum(_const(x) and x.value == name for x in ast.walk(c) if x is not a0)
                if out_target is not None:
                    raise Skip("조건 분기를 만드는 노드입니다.")
                e.del_stmt(_whole_stmt(c, par))
                continue
            pm = _path_map(c)
            if isinstance(pm, ast.Dict):
                for i, (k, v) in enumerate(zip(pm.keys, pm.values)):
                    if _const(v, name):
                        handled += 1 + _const(k, name)
                        if out_target is not None:
                            e.cut(v, out_target)
                        else:
                            e.del_elt(pm.values, i, pm.keys)
            elif isinstance(pm, (ast.List, ast.Tuple)):
                for i, x in enumerate(pm.elts):
                    if _const(x, name):
                        if out_target is not None:
                            raise Skip("라우터가 노드 이름을 그대로 반환합니다(목록형 path map).")
                        handled += 1
                        e.del_elt(pm.elts, i)
    # (name, fn) pairs in a list the builder loops over: for name, fn in [...]: add_node(name, fn)
    for f, t in repo.T.items():
        if t is None:
            continue
        for n in ast.walk(t):
            if isinstance(n, ast.For) and isinstance(n.iter, (ast.List, ast.Tuple)):
                if not any(
                    isinstance(x, ast.Call) and _cname(x.func) == "add_node" for x in ast.walk(n)
                ):
                    continue
                for i, x in enumerate(n.iter.elts):
                    if isinstance(x, ast.Tuple) and x.elts and _const(x.elts[0], name):
                        handled += 1
                        if len(x.elts) > 1 and isinstance(x.elts[1], ast.Name):
                            fn = (f, x.elts[1].id)
                        P.ed(f).del_elt(n.iter.elts, i)
    return handled, fn


def _remove_node(repo: Any, P: Patch, it: dict) -> None:
    name = it["target"]
    handled, fn = _node_wiring(repo, P, name)
    if not handled and not fn:
        raise Skip("add_node 줄을 찾지 못했습니다.")
    if repo.strs[name] > handled:
        raise Skip(
            f"'{name}' 이 그래프 연결 외의 위치에도 문자열로 있습니다. 직접 확인이 필요합니다."
        )
    if fn:
        P.orphans.setdefault(fn[0], set()).add(fn[1])


def _pass_through(repo: Any, P: Patch, it: dict) -> None:
    name = it["target"]
    outs = [
        (f, c) for f, c, _ in _graph_calls(repo, ("add_edge",))
        if len(c.args) > 1 and _const(c.args[0], name)
    ]  # fmt: skip
    if len(outs) != 1:
        raise Skip("나가는 경로가 하나가 아니라 연결할 대상이 분명하지 않습니다.")
    f, c = outs[0]
    handled, fn = _node_wiring(repo, P, name, P.ed(f).seg(c.args[1]))
    if any(f2 != f for f2 in P.eds if P.eds[f2].cuts):
        raise Skip("들어오는 경로가 다른 파일에 있습니다.")
    if repo.strs[name] > handled:
        raise Skip(
            f"'{name}' 이 그래프 연결 외의 위치에도 문자열로 있습니다. 직접 확인이 필요합니다."
        )
    if fn:
        P.orphans.setdefault(fn[0], set()).add(fn[1])


def _route_key(repo: Any, P: Patch, it: dict) -> None:
    for i in [i for i, ch in enumerate(it["target"]) if ch == ":"]:
        src, label = it["target"][:i], it["target"][i + 1 :]
        for f, c, _ in _graph_calls(repo, ("add_conditional_edges",)):
            if not (c.args and _const(c.args[0], src)):
                continue
            pm = _path_map(c)
            if isinstance(pm, ast.Dict):
                for j, k in enumerate(pm.keys):
                    if _const(k, label):
                        P.ed(f).del_elt(pm.values, j, pm.keys)
                        return
            if isinstance(pm, (ast.List, ast.Tuple)):
                for j, x in enumerate(pm.elts):
                    if _const(x, label):
                        P.ed(f).del_elt(pm.elts, j)
                        return
    raise Skip("분기 표에서 이 키를 찾지 못했습니다.")


def _dead_branch(repo: Any, P: Patch, it: dict) -> None:
    f, line = it["file"], it["line"]
    t = repo.T[f]
    n = next(
        (x for x in ast.walk(t) if isinstance(x, (ast.If, ast.While)) and x.lineno == line), None
    )
    if n is None:
        raise Skip("조건문을 찾지 못했습니다.")
    e = P.ed(f)
    par = _parents(t)
    up = par.get(id(n))
    is_elif = (
        isinstance(up, ast.If) and up.orelse == [n] and e.text(line).lstrip().startswith("elif")
    )
    if any(
        isinstance(x, ast.Constant) and isinstance(x.value, str) and x.end_lineno > x.lineno
        for x in ast.walk(n)
    ):
        raise Skip("안쪽에 여러 줄 문자열이 있어 들여쓰기를 옮길 수 없습니다.")
    if n.orelse:  # the line of the next clause's keyword (elif / else)
        k = n.body[-1].end_lineno + 1
        while not re.match(r"\s*(elif|else)\b", e.text(k)):
            k += 1
    if is_elif:  # "elif X: body" goes; the clauses after it stay
        e.cut_lines(line, (k - 1) if n.orelse else n.end_lineno)
    elif n.orelse and e.text(k).lstrip().startswith("elif"):  # if X: A elif Y: B  ->  if Y: B
        ln = e.text(k)
        ind = ln[: len(ln) - len(ln.lstrip())]
        e.cut_lines(line, k - 1)
        e.cuts.append((e.off(k), e.off(k) + len(ind) + 4, ind + "if"))
    elif n.orelse:  # if X: A else: B  ->  B, one level out
        d = n.orelse[0].col_offset - n.col_offset
        body = "".join(x[d:] if not x[:d].strip() else x for x in e.lines[k : n.end_lineno])
        e.cut_lines(line, n.end_lineno, body)
    else:
        e.del_stmt(n)
    # a False constant only this test read: its assignment goes too (the import follows by itself)
    tv = n.test
    if (
        isinstance(tv, ast.Name)
        and repo.names[tv.id] == 1
        and not (repo.attrs[tv.id] or repo.strs[tv.id])
    ):
        for g, tg in repo.T.items():
            for s in tg.body if tg else ():
                if isinstance(s, ast.Assign) and any(
                    getattr(x, "id", "") == tv.id for x in s.targets
                ):
                    P.ed(g).del_stmt(s, tidy=True)


def _fn_or_stmt(repo: Any, P: Patch, f: str, line: int, name: str) -> None:
    t = repo.T[f]
    d = _def_at(t, line, name)
    if d is not None:
        P.ed(f).del_stmt(d, tidy=True)
        return
    par = _parents(t)
    for n in ast.walk(t):
        if (
            isinstance(n, ast.stmt)
            and n.lineno == line
            and isinstance(par.get(id(n)), (ast.Module, ast.ClassDef))
        ):
            P.ed(f).del_stmt(n, tidy=True)
            return
    raise Skip("정의를 찾지 못했습니다.")


def _http_wrap(repo: Any, P: Patch, it: dict) -> None:
    f, line = it["file"], it["line"]
    t = repo.T[f]
    best = None
    for n in ast.walk(t):
        if isinstance(n, ast.stmt) and n.lineno <= line <= n.end_lineno:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Module)):
                continue
            if best is None or (n.end_lineno - n.lineno) <= (best.end_lineno - best.lineno):
                best = n
    if best is None:
        raise Skip("감쌀 문장을 찾지 못했습니다.")
    if any(
        isinstance(x, ast.Constant) and isinstance(x.value, str) and x.end_lineno > x.lineno
        for x in ast.walk(best)
    ):
        raise Skip("여러 줄 문자열이 있어 들여쓰기를 옮길 수 없습니다.")
    e = P.ed(f)
    ind = re.match(r"\s*", e.text(best.lineno)).group(0)
    body = "".join(
        "    " + x if x.strip() else x for x in e.lines[best.lineno - 1 : best.end_lineno]
    )
    new = (
        f"{ind}try:\n{body}"
        f"{ind}except Exception:  # 제안: 백엔드 오류 시 처리(재시도·기본값·안내)를 정하세요\n"
        f"{ind}    raise\n"
    )
    e.cut_lines(best.lineno, best.end_lineno, new)


def _spans(repo: Any, it: dict) -> list[tuple[str, int, int]]:
    """Lines to mark for a highlight-only item."""
    r, f, line = it["rule"], it.get("file"), it.get("line")
    if r == "duplicate":
        out = []
        for ev in it.get("evidence", []):
            m = re.search(r" · (.+):(\d+)$", ev)
            if m and m.group(1) in repo.T and repo.T[m.group(1)] is not None:
                d = _def_at(repo.T[m.group(1)], int(m.group(2)))
                a = int(m.group(2))
                out.append((m.group(1), a, d.end_lineno if d else a))
        return out
    if r == "hitl_no_resume":
        out = []
        for g, t in repo.T.items():
            if t is None or g not in repo.closure:
                continue
            for n in ast.walk(t):
                if isinstance(n, ast.Call) and _cname(n.func) in ("interrupt", "compile"):
                    if _cname(n.func) == "compile" and not isinstance(n.func, ast.Attribute):
                        continue
                    if _cname(n.func) == "compile" and getattr(n.func.value, "id", "") in (
                        "re",
                        "regex",
                    ):
                        continue
                    out.append((g, n.lineno, n.end_lineno))
        return out
    return [(f, line, line)] if f and line else []


REMOVE = {
    "function_nothing_calls": lambda repo, P, it: _fn_or_stmt(
        repo, P, it["file"], it["line"], it["target"].split(".")[-1]
    ),
    "unused_tool": lambda repo, P, it: _fn_or_stmt(repo, P, it["file"], it["line"], ""),
    "field_unused": lambda repo, P, it: _fn_or_stmt(repo, P, it["file"], it["line"], ""),
    "subagent_never_invoked": lambda repo, P, it: P.deleted.append(it["file"]),
    "unreachable_node": _remove_node,
    "pass_through": _pass_through,
    "dead_route_key": _route_key,
    "dead_branch": _dead_branch,
}
SUGGEST = {"http_no_error_handling": _http_wrap}
WHY_NOT = {
    "field_written_never_read": "쓰는 위치도 함께 삭제해야 해서 자동 패치를 만들지 않습니다. 선언 위치만 표시합니다.",  # noqa: E501
    "field_read_never_written": "값을 채울 위치를 정해야 하는 문제라 자동 패치를 만들지 않습니다.",
    "duplicate": "어느 쪽을 남길지 정해야 해서 자동 패치를 만들지 않습니다. 동일한 부분을 표시합니다.",  # noqa: E501
    "hitl_no_resume": "checkpointer 를 추가하면 실행 시 thread_id 가 필수가 되어 동작이 변경됩니다. interrupt() 와 compile() 위치만 표시합니다.",  # noqa: E501
}


def fix_for(repo: Any, it: dict) -> dict:
    r = it["rule"]
    build = REMOVE.get(r) or SUGGEST.get(r)
    note = WHY_NOT.get(r, "")
    if build and it.get("file") in repo.T and repo.T[it["file"]] is not None:
        P = Patch(repo)
        try:
            build(repo, P, it)
            files = P.files()
            if files:
                return {"kind": "remove" if r in REMOVE else "suggest", "files": files}
            note = "변경할 줄을 찾지 못했습니다."
        except Skip as s:
            note = str(s)
        except (OSError, ValueError, AttributeError, IndexError) as exc:
            note = f"패치를 만들지 못했습니다 ({type(exc).__name__})."
    return {"kind": "highlight", "files": _marks(repo, _spans(repo, it)), "note": note}


def attach(repo: Any, items: list[dict]) -> None:
    for it in items:
        try:
            it["fix"] = fix_for(repo, it)
        except Exception as exc:  # a bonus on top of the rule: never fail the build for it
            it["fix"] = {
                "kind": "highlight",
                "files": [],
                "note": f"패치를 만들지 못했습니다 ({type(exc).__name__}).",
            }


if (
    __name__ == "__main__"
):  # self-check: a dead function, its import, an if/else, a field; each result parses
    import tempfile
    from types import SimpleNamespace

    d = tempfile.mkdtemp()
    src = {
        "a.py": "import json\nimport os\n\nFLAG = False\n\n\n# old\ndef dead(x):\n    return json.dumps(x)\n\n\n"  # noqa: E501
        "def live(s):\n    if FLAG:\n        s = 1\n    else:\n        s = 2\n    return os.sep, s\n",  # noqa: E501
        "st.py": "from typing import TypedDict\n\n\nclass S(TypedDict):\n    gone: int\n",
    }
    for f, t in src.items():
        with open(os.path.join(d, f), "w") as fh:
            fh.write(t)
    C = __import__("collections").Counter
    T = {f: ast.parse(t) for f, t in src.items()}
    repo = SimpleNamespace(root=d, T=T, mod_of={"a.py": "a", "st.py": "st"}, closure=set(T),
                           strs=C(), attrs=C(), names=C({"FLAG": 1}))  # fmt: skip
    one = lambda it: fix_for(repo, it)["files"]  # noqa: E731
    fs = one({"rule": "function_nothing_calls", "target": "dead", "file": "a.py", "line": 8})
    p = fs[0]["patch"]
    assert (
        "-def dead(x):" in p and "-import json" in p and "-# old" in p and "-import os" not in p
    ), p
    fs = one({"rule": "dead_branch", "target": "if FLAG", "file": "a.py", "line": 13})
    p = "".join(f["patch"] for f in fs)
    assert (
        "-    if FLAG:" in p
        and "-        s = 2" in p
        and "+    s = 2" in p
        and "-FLAG = False" in p
    ), p
    fs = one({"rule": "field_unused", "target": "S.gone", "file": "st.py", "line": 5})
    assert "-    gone: int" in fs[0]["patch"] and "+    pass" in fs[0]["patch"], fs[0]["patch"]
    h = fix_for(repo, {"rule": "hitl_no_resume", "target": "x", "file": "a.py", "line": 9})
    assert h["kind"] == "highlight" and h["note"], h
    # a Windows checkout (CRLF): the patch must still `git apply`
    import subprocess

    with open(os.path.join(d, "a.py"), "wb") as fh:
        fh.write(src["a.py"].replace("\n", "\r\n").encode())
    fs = one({"rule": "function_nothing_calls", "target": "dead", "file": "a.py", "line": 8})
    assert "-def dead(x):\r\n" in fs[0]["patch"], fs[0]["patch"]
    assert all("\r" not in r[3] for h in fs[0]["hunks"] for r in h["lines"])
    pf = os.path.join(d, "p.diff")
    with open(pf, "w", newline="") as fh:
        fh.write(fs[0]["patch"])
    r = subprocess.run(["git", "apply", "--check", "p.diff"], cwd=d, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    # core.autocrlf: LF blobs, CRLF on disk → an LF patch (what git apply matches against)
    g = ["git", "-c", "user.email=t@t", "-c", "user.name=t", "-c", "core.autocrlf=true"]
    os.remove(pf)
    for c in (["init", "-q"], ["config", "core.autocrlf", "true"], ["add", "a.py", "st.py"],
              ["commit", "-qm", "x"]):  # fmt: skip
        subprocess.run([*g, *c], cwd=d, check=True, capture_output=True)
    fs = one({"rule": "function_nothing_calls", "target": "dead", "file": "a.py", "line": 8})
    assert "-def dead(x):\n" in fs[0]["patch"], fs[0]["patch"]
    with open(pf, "w", newline="") as fh:
        fh.write(fs[0]["patch"])
    r = subprocess.run([*g, "apply", "--check", "p.diff"], cwd=d, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    print("suggest ok")
