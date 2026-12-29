# ruff: noqa: E501
"""The decisions of one function, in the order the code takes them, and what changed between two commits.

``Src`` reads a project's Python (the files on disk, or a commit, through git); ``Fn`` turns one function
into steps: a condition, a regular expression, a decision model, an LLM, a caught error, a loop. The body is
linked as a control flow graph (every arm of a condition knows where it goes: a result, or the next step it
really reaches), so an arrow on the screen is a path in the code, not the next line. ``compare`` pairs the
steps of two versions.

Source text only: nothing is imported or run, no AI. What cannot be followed (a function chosen at run time,
an object whose type the code does not show, a pattern built from data) is a step or a value that says so.
Conditions that change neither the result nor the order are not steps; their lines are listed.
"""

from __future__ import annotations

import ast
import builtins
import difflib
import fnmatch
import json
import os
import re
import subprocess
import threading
from collections import Counter
from collections.abc import Iterator
from typing import Any

from langgraph_swagger import analyzer, redact, regex_read
from langgraph_swagger.audit import SKIP_DIRS

DEF = (ast.FunctionDef, ast.AsyncFunctionDef)
SCOPE = (*DEF, ast.ClassDef, ast.Lambda)
MODEL = ("llm", "decision", "graph")
MATCH = {"search": "안에 정규식과 맞는 부분", "match": "처음이 정규식과 일치", "fullmatch": "전체가 정규식과 일치", "findall": "안에 정규식과 맞는 부분", "finditer": "안에 정규식과 맞는 부분"}
MUTATE = {"append", "extend", "insert", "update", "pop", "setdefault", "remove", "add", "discard", "clear"}
INVOKE = {"invoke", "ainvoke", "stream", "astream", "batch", "abatch", "astream_events", "generate", "agenerate", "predict", "apredict"}
CHAIN = {"bind_tools", "with_structured_output", "with_config", "with_retry", "with_fallbacks", "bind", "configurable_fields", "configurable_alternatives", "with_types"}
CMP = {ast.Eq: "=", ast.NotEq: "≠", ast.GtE: "이상", ast.Gt: "초과", ast.LtE: "이하", ast.Lt: "미만"}
FLIP = {ast.GtE: ast.LtE, ast.Gt: ast.Lt, ast.LtE: ast.GtE, ast.Lt: ast.Gt, ast.Eq: ast.Eq, ast.NotEq: ast.NotEq}
AGAINST = {"이상": "미만", "초과": "이하", "이하": "초과", "미만": "이상"}
BUILTIN = set(dir(builtins))
# decorators that keep the function as it is: Python's own, and the ones that only register it (a route, a tool)
PLAIN_DECO = {"get", "post", "put", "patch", "delete", "head", "options", "websocket", "route", "api_route", "tool", "wraps", "traceable", "staticmethod", "classmethod", "property", "override", "abstractmethod", "cached_property", "overload"}
UNK = "코드로 확인 못함"


def un(e: ast.AST | None) -> str:
    return " ".join(ast.unparse(e).split()) if e is not None else "None"


def short(t: str, n: int = 90) -> str:
    return t if len(t) <= n else t[: n - 1] + "…"


def own(n: ast.AST) -> Iterator[ast.AST]:
    """What runs in ``n`` itself, in source order: not the bodies of functions defined inside."""
    for c in ast.iter_child_nodes(n):
        yield c
        if not isinstance(c, SCOPE):
            yield from own(c)


def names(e: ast.AST | None) -> set[str]:
    return {x.id for x in ast.walk(e) if isinstance(x, ast.Name)} if e is not None else set()


def last(f: ast.expr) -> str:
    return f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""


def bare(e: Any) -> Any:
    while isinstance(e, ast.Await):
        e = e.value
    return e


class Ref:
    """A definition and where it is written."""

    __slots__ = ("file", "node", "cls", "outer", "poly")

    def __init__(self, file: str, node: Any, cls: ast.ClassDef | None = None, outer: Fn | None = None, poly: bool = False) -> None:
        self.file, self.node, self.cls, self.outer, self.poly = file, node, cls, outer, poly


# --------------------------------------------------------------------------- the project's source
class Src:
    """A project's Python files, on disk or at a commit, parsed when first asked for."""

    def __init__(self, root: str, rev: str | None = None, events: dict | None = None) -> None:
        self.root, self.rev = root, rev
        self.text_: dict[str, str] = {}
        self.files = self._list()
        self.set = set(self.files)
        self.tree_: dict[str, ast.Module] = {}
        self.top_: dict[str, dict] = {}
        self.inner_: dict[tuple, frozenset] = {}
        self.subs_: dict[str, list] | None = None
        self.fn_: dict[tuple, Fn] = {}
        self.mods: dict[str, str | None] = {}
        self.rules = self._rules()
        self.events = events or {}  # (file, line) -> kinds the map recorded there

    def _git(self, *a: str, data: bytes | None = None) -> bytes:
        try:
            return subprocess.run(["git", "-C", self.root, *a], input=data, capture_output=True, timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        except (OSError, subprocess.SubprocessError):
            return b""

    def _list(self) -> list[str]:
        out = []
        if self.rev:
            got = [f.decode("utf-8", "replace") for f in self._git("ls-tree", "-r", "-z", "--name-only", self.rev).split(b"\0") if f]
        else:
            got = []
            for d, dirs, fs in os.walk(self.root):
                dirs[:] = [x for x in dirs if x not in SKIP_DIRS and not x.startswith(".")]
                got += [os.path.relpath(os.path.join(d, f), self.root).replace(os.sep, "/") for f in fs if f.endswith(".py")]
        for f in sorted(got):
            parts = f.split("/")
            if f.endswith(".py") and not any(p in SKIP_DIRS or p.startswith(".") for p in parts) and not redact.denied(f):
                out.append(f)
        if self.rev:  # one git call for every file
            raw = self._git("cat-file", "--batch", data="".join(f"{self.rev}:./{f}\n" for f in out).encode())
            i = 0
            for f in out:
                j = raw.find(b"\n", i)
                head = raw[i:j].split()
                if j < 0 or len(head) != 3 or not head[2].isdigit():
                    i = j + 1
                    continue
                n = int(head[2])
                self.text_[f] = raw[j + 1 : j + 1 + n].decode("utf-8", "replace")
                i = j + 2 + n
        return out

    def _rules(self) -> dict:
        if not self.rev:
            return analyzer.load_model_calls(self.root)
        try:
            import tomllib

            mc = tomllib.loads(self._git("show", f"{self.rev}:./pyproject.toml").decode("utf-8", "replace"))
            mc = mc.get("tool", {}).get("langgraph-swagger", {}).get("model_calls", {})
            return {k: [str(p) for p in v] for k, v in mc.items() if isinstance(v, list)}
        except (ImportError, ValueError, AttributeError):
            return {}

    def text(self, f: str) -> str:
        if f not in self.text_:
            try:
                with open(os.path.join(self.root, f), encoding="utf-8", errors="replace") as fh:
                    self.text_[f] = fh.read()
            except OSError:
                self.text_[f] = ""
        return self.text_[f]

    def broken(self, f: str) -> bool:
        return not self.tree(f).body and bool(self.text(f).strip())

    def tree(self, f: str) -> ast.Module:
        if f not in self.tree_:
            try:
                self.tree_[f] = ast.parse(self.text(f))
            except (SyntaxError, ValueError, RecursionError):
                self.tree_[f] = ast.Module([], [])
        return self.tree_[f]

    def module(self, dotted: str) -> str | None:
        """The file of a dotted module name: from the root, src/, or the one place that ends like it."""
        if dotted not in self.mods:
            p = dotted.replace(".", "/")
            hit = None
            for c in (p + ".py", p + "/__init__.py"):
                for base in ("", "src/"):
                    if base + c in self.set:
                        hit = base + c
                        break
                if hit:
                    break
            if not hit and dotted:
                ends = [x for x in self.files if x.endswith(("/" + p + ".py", "/" + p + "/__init__.py"))]
                hit = ends[0] if len(ends) == 1 else None
            self.mods[dotted] = hit
        return self.mods[dotted]

    def dotted(self, f: str) -> str:
        return f[:-3].removesuffix("/__init__").replace("/", ".").removeprefix("src.")

    def _import(self, f: str, n: ast.stmt, out: dict) -> None:
        if isinstance(n, ast.ImportFrom):
            base = n.module or ""
            if n.level:
                d = f.split("/")[:-1]
                d = d[: len(d) - n.level + 1]
                base = ".".join([*d, *([base] if base else [])])
            for a in n.names:
                sub, g = self.module(f"{base}.{a.name}"), self.module(base)
                name = a.asname or a.name
                if g and g != f and a.name in self.top(g):
                    out[name] = ("from", g, a.name)
                elif sub:
                    out[name] = ("module", sub)
                elif g:
                    out[name] = ("from", g, a.name)
                else:
                    out[name] = ("lib", base, a.name)
        elif isinstance(n, ast.Import):
            for a in n.names:
                g = self.module(a.name)
                if g and a.asname:
                    out[a.asname] = ("module", g)
                else:
                    out[a.asname or a.name.split(".")[0]] = ("lib", a.name if a.asname else a.name.split(".")[0], "")

    def top(self, f: str) -> dict:
        """module-level name -> its one definition, an import, or ("many",) when it is set more than once."""
        if f in self.top_:
            return self.top_[f]
        o = self.top_[f] = {}
        tree = self.tree(f)

        def put(k: str, v: Any) -> None:
            o[k] = ("many", None) if k in o and not (isinstance(o[k], tuple) and isinstance(v, tuple)) else v

        def add(body: list) -> None:
            for n in body:
                if isinstance(n, (*DEF, ast.ClassDef)):
                    put(n.name, n)
                elif isinstance(n, ast.Assign):
                    for t in n.targets:
                        if isinstance(t, ast.Name):
                            put(t.id, n.value)
                        elif isinstance(t, (ast.Tuple, ast.List)):
                            for x in t.elts:
                                if isinstance(x, ast.Name):
                                    put(x.id, ("many", None))
                elif isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name):
                    if n.value is not None:
                        put(n.target.id, n.value)
                elif isinstance(n, ast.AugAssign) and isinstance(n.target, ast.Name):
                    o[n.target.id] = ("many", None)
                elif isinstance(n, (ast.If, ast.Try, ast.With)):
                    add(n.body)
                    add(getattr(n, "orelse", []))
                    for h in getattr(n, "handlers", []):
                        add(h.body)
                elif isinstance(n, (ast.Import, ast.ImportFrom)):
                    got: dict = {}
                    self._import(f, n, got)
                    for k, v in got.items():
                        if k not in o:
                            o[k] = v

        add(tree.body)
        for fn in ast.walk(tree):  # `global X` in a function: the value above is only the first one
            if isinstance(fn, DEF):
                for g in (x for x in own(fn) if isinstance(x, ast.Global)):
                    for k in g.names:
                        if k in o:
                            got = o[k][1] if isinstance(o[k], tuple) and o[k][0] == "many" else [o[k]] if isinstance(o[k], ast.expr) else None
                            for x in own(fn):
                                if got is not None and isinstance(x, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                                    for t in x.targets if isinstance(x, ast.Assign) else [x.target]:
                                        for a, b in zip(t.elts, x.value.elts) if isinstance(t, ast.Tuple) and isinstance(x.value, ast.Tuple) and len(t.elts) == len(x.value.elts) else [(t, x.value)]:
                                            if isinstance(a, ast.Name) and a.id == k:
                                                got = [*got, b]
                            o[k] = ("many", got, f)
        return o

    def get(self, f: str, name: str, d: int = 0) -> Ref | tuple | None:
        """What a module-level name is: Ref, ("module", file), ("lib", module, name), ("many", values, file), None."""
        v = self.top(f).get(name)
        if isinstance(v, tuple):
            return self.get(v[1], v[2], d + 1) if v[0] == "from" and d < 8 else v if v[0] != "from" else None
        return Ref(f, v) if v is not None else None

    def cls_of(self, f: str, e: ast.expr | None) -> Ref | None:
        """The project class an expression names."""
        got = self.value(f, e) if e is not None else None
        return got if isinstance(got, Ref) and isinstance(got.node, ast.ClassDef) else None

    def value(self, f: str, e: ast.expr) -> Ref | tuple | None:
        """``Name`` / ``module.name`` as written at module level."""
        if isinstance(e, ast.Name):
            return self.get(f, e.id)
        if isinstance(e, ast.Attribute):
            o = self.value(f, e.value)
            if isinstance(o, tuple) and o[0] == "module":
                return self.get(o[1], e.attr)
            if isinstance(o, tuple) and o[0] == "lib":
                return ("lib", f"{o[1]}.{o[2]}".rstrip("."), e.attr)
            if isinstance(o, Ref) and isinstance(o.node, ast.ClassDef):
                return self.member(o, e.attr)
        return None

    def bases(self, c: Ref, seen: tuple = ()) -> list[Ref]:
        out = []
        for b in c.node.bases:
            r = self.cls_of(c.file, b.value if isinstance(b, ast.Subscript) else b)
            if r and r.node not in seen and len(seen) < 8:
                out += [r, *self.bases(r, (*seen, c.node))]
        return out

    def member(self, c: Ref, name: str) -> Ref | None:
        """A method or class-level value, own class first."""
        for k in [c, *self.bases(c)]:
            hit = [n for n in k.node.body if isinstance(n, DEF) and n.name == name]
            if hit:
                return Ref(k.file, hit[-1], k.node)
            for n in k.node.body:
                ts = n.targets if isinstance(n, ast.Assign) else [n.target] if isinstance(n, ast.AnnAssign) and n.value else []
                if any(isinstance(t, ast.Name) and t.id == name for t in ts):
                    return Ref(k.file, n.value, k.node)  # type: ignore[attr-defined]
        return None

    def subclasses(self, c: ast.ClassDef) -> list[Ref]:
        if self.subs_ is None:
            self.subs_ = {}
            for f in self.files:
                if re.search(r"class \w+[(\[]", self.text(f)):
                    todo: list = list(self.tree(f).body)
                    while todo:  # statements only: a class is one, and a file has far more expressions
                        n = todo.pop(0)
                        todo += [x for x in ast.iter_child_nodes(n) if isinstance(x, (ast.stmt, ast.excepthandler, ast.match_case))]
                        if isinstance(n, ast.ClassDef):
                            for b in n.bases:
                                self.subs_.setdefault(last(b.value if isinstance(b, ast.Subscript) else b), []).append(Ref(f, n))
        out, up, seen = [], [c], {c}
        while up:
            for r in self.subs_.get(up.pop().name, []):
                if r.node not in seen and any(b.node in seen for b in self.bases(r)):
                    seen.add(r.node)
                    out.append(r)
                    up.append(r.node)
        return out

    def self_values(self, c: Ref, name: str) -> list[tuple[str, ast.expr | None, Any]]:
        """Every ``self.name = value`` in the class and its bases: (file, value, the method)."""
        out: list = []
        for k in [c, *self.bases(c)]:
            for m in k.node.body:
                if isinstance(m, DEF):
                    for x in ast.walk(m):
                        if isinstance(x, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                            for t in x.targets if isinstance(x, ast.Assign) else [x.target]:
                                for y in ast.walk(t):
                                    if isinstance(y, ast.Attribute) and y.attr == name and isinstance(y.value, ast.Name) and y.value.id == "self" and isinstance(y.ctx, ast.Store):
                                        out.append((k.file, x.value if y is t and not isinstance(x, ast.AugAssign) else None, Ref(k.file, m, k.node)))
        return out

    def functions(self, f: str) -> list[tuple[str, Ref]]:
        """(qualified name, function) of a file, the ones defined inside others too."""
        out: list[tuple[str, Ref]] = []

        def rec(body: Any, q: str, cls: ast.ClassDef | None, outer: Fn | None) -> None:
            for n in body:
                if isinstance(n, DEF):
                    r = Ref(f, n, cls, outer)
                    out.append((q + n.name, r))
                    rec(ast.iter_child_nodes(n), q + n.name + ".", cls, self.fn(r))
                elif isinstance(n, ast.ClassDef):
                    rec(n.body, q + n.name + ".", n, outer)
                elif isinstance(n, (ast.stmt, ast.excepthandler, ast.match_case)):
                    rec(ast.iter_child_nodes(n), q, cls, outer)

        rec(self.tree(f).body, "", None, None)
        return out

    def fn(self, r: Ref) -> Fn:
        k = (r.file, r.node.lineno, r.node.name)
        if k not in self.fn_:
            self.fn_[k] = Fn(self, r)
        return self.fn_[k]

    def inner(self, r: Ref, seen: tuple = ()) -> frozenset:
        """What a project function reaches, itself or through the project functions it calls."""
        k = (r.file, r.node.lineno)
        if k in self.inner_:
            return self.inner_[k]
        if k in seen or len(seen) > 12:
            return frozenset(["…"])
        F, o = self.fn(r), set()
        for x in own(r.node):
            if isinstance(x, ast.Call):
                kind, info = F.kind(x, (*seen, k))
                if kind:
                    # an unknown x.ainvoke() further in may be a model; a function chosen at run time is told where it is
                    o |= set(info["has"]) if info.get("has") else {kind} if kind != "unk" or info.get("inv") else set()
        done = frozenset(o - {"…"})
        if "…" not in o or not seen:  # a cycle: complete only where it was entered
            self.inner_[k] = done
            return done
        return frozenset(o)


# --------------------------------------------------------------------------- one function
class Step:
    __slots__ = ("arm", "at", "d", "depth", "end", "kind", "kids", "links", "no", "node", "up")

    def __init__(self, kind: str, node: Any, **d: Any) -> None:
        self.kind, self.node, self.d = kind, node, d
        self.at: int = getattr(node, "lineno", 0)
        self.end: int = getattr(node, "end_lineno", self.at) or self.at
        self.links: list[list] = []  # [word, target, the values set on the way]
        self.kids: list = []  # [(arm name, items)] for the numbering
        self.no, self.depth, self.arm, self.up = "", 0, "", None


class Exit:
    """The function (or this turn of a loop) ends here."""

    def __init__(self, how: str, value: Any = None, line: int = 0, note: str = "") -> None:
        self.how, self.value, self.line, self.note = how, value, line, note


class Put:
    """A value set on the way that the result, or a later decision, depends on."""

    def __init__(self, text: str, line: int, value: Any = None) -> None:
        self.text, self.line, self.value = text, line, value


class Blind:
    """A call the code does not show the inside of."""

    def __init__(self, text: str, line: int) -> None:
        self.text, self.line = text, line


class Back:
    def __init__(self, step: Step) -> None:
        self.step = step


class Fn:
    def __init__(self, S: Src, r: Ref) -> None:
        self.S, self.f, self.n, self.cls, self.outer = S, r.file, r.node, r.cls, r.outer
        self.steps: list[Step] = []
        self.hidden: list[int] = []
        self.asks: list = []  # [line, condition] of the hidden lines
        self.asg: dict[str, list] = {}  # local name -> [(statement, value or None)]
        self.params: dict[str, ast.expr | None] = {}
        a = self.n.args
        for x in [*a.posonlyargs, *a.args, *a.kwonlyargs, *([a.vararg] if a.vararg else []), *([a.kwarg] if a.kwarg else [])]:
            self.params[x.arg] = x.annotation
        self.globals: set[str] = set()
        self.nested: dict[str, Any] = {}
        self.imports: dict[str, tuple] = {}
        self.awaited: set[int] = set()
        for x in own(self.n):
            self._bind(x)
            if isinstance(x, ast.Await):
                self.awaited.add(id(x.value))
        self._built = False
        self._catch: dict[int, list] = {}  # a try -> [(types, where its except goes, line)]
        self.items_: list = []
        self.blind: list = []
        self.fall: Any = None

    def _bind(self, x: ast.AST) -> None:
        put = lambda t, st, v: self.asg.setdefault(t, []).append((st, v))  # noqa: E731
        if isinstance(x, (ast.Global, ast.Nonlocal)):
            self.globals |= set(x.names)
        elif isinstance(x, ast.Assign):
            for t in x.targets:
                if isinstance(t, ast.Name):
                    put(t.id, x, x.value)
                else:
                    for y in ast.walk(t):
                        if isinstance(y, ast.Name) and isinstance(y.ctx, ast.Store):
                            put(y.id, x, None)
        elif isinstance(x, ast.AnnAssign) and isinstance(x.target, ast.Name) and x.value is not None:
            put(x.target.id, x, x.value)
        elif isinstance(x, ast.AugAssign) and isinstance(x.target, ast.Name):
            put(x.target.id, x, None)
        elif isinstance(x, ast.NamedExpr):
            put(x.target.id, x, x.value)
        elif isinstance(x, (ast.For, ast.AsyncFor, ast.comprehension)):
            for y in ast.walk(x.target):
                if isinstance(y, ast.Name):
                    put(y.id, x, None)
        elif isinstance(x, (ast.With, ast.AsyncWith)):
            for i in x.items:
                for y in ast.walk(i.optional_vars) if i.optional_vars else ():
                    if isinstance(y, ast.Name):
                        put(y.id, x, None)
        elif isinstance(x, ast.ExceptHandler) and x.name:
            put(x.name, x, None)
        elif isinstance(x, (ast.MatchAs, ast.MatchStar)) and x.name:
            put(x.name, x, None)
        elif isinstance(x, (*DEF, ast.ClassDef)):
            self.nested[x.name] = x
        elif isinstance(x, (ast.Import, ast.ImportFrom)):
            self.S._import(self.f, x, self.imports)

    # ---- names
    def look(self, name: str) -> Any:
        """("local", value) when set once, ("param", annotation), ("?",) when it can be several, or the module's."""
        if name in self.globals:
            return ("?",)
        if name in self.nested and name not in self.asg:
            return Ref(self.f, self.nested[name], self.cls, self)
        if name in self.asg:
            v = self.asg[name]
            return ("local", v[0][1], self) if len(v) == 1 and v[0][1] is not None and name not in self.params else ("?",)
        if name in self.params:
            return ("param", self.params[name], self)
        if name in self.imports:
            v = self.imports[name]
            return self.S.get(v[1], v[2]) if v[0] == "from" else v
        if self.outer:
            return self.outer.look(name)
        return self.S.get(self.f, name)

    def me(self) -> Ref | None:
        return Ref(self.f, self.cls) if self.cls else None

    def callee(self, c: ast.Call) -> Ref | None:
        """The project function a call runs."""
        return self.fn_of(c.func)

    def fn_of(self, f: ast.expr, d: int = 0) -> Ref | None:
        if isinstance(f, ast.Name):
            v = self.look(f.id)
            if isinstance(v, tuple) and v[0] == "local" and d < 4 and isinstance(v[1], (ast.Name, ast.Attribute)):
                return v[2].fn_of(v[1], d + 1)
            return v if isinstance(v, Ref) and isinstance(v.node, DEF) else None
        if not isinstance(f, ast.Attribute):
            return None
        o = f.value
        if isinstance(o, ast.Call) and isinstance(o.func, ast.Name) and o.func.id == "super" and self.cls:
            return next((r for b in self.S.bases(self.me()) if (r := self.S.member(b, f.attr)) and isinstance(r.node, DEF)), None)  # type: ignore[arg-type]
        c = self.type_of(o)
        if c:
            r = self.S.member(c, f.attr)
            if r and isinstance(r.node, DEF):
                r.poly = any(any(isinstance(n, DEF) and n.name == f.attr for n in s.node.body) for s in self.S.subclasses(c.node))
                return r
            return None
        if isinstance(o, ast.Name):
            v = self.look(o.id)
            if isinstance(v, tuple) and v[0] == "module":
                g = self.S.get(v[1], f.attr)
                return g if isinstance(g, Ref) and isinstance(g.node, DEF) else None
        elif isinstance(o, ast.Attribute):
            g = self.S.value(self.f, f)
            return g if isinstance(g, Ref) and isinstance(g.node, DEF) else None
        return None

    def ann(self, e: ast.expr | None) -> ast.expr | None:
        """The one class an annotation names (``X | None``, ``Optional[X]``, ``"X"``)."""
        if isinstance(e, ast.Constant) and isinstance(e.value, str):
            try:
                return self.ann(ast.parse(e.value, mode="eval").body)
            except SyntaxError:
                return None
        if isinstance(e, ast.BinOp):
            got = [x for x in (e.left, e.right) if not (isinstance(x, ast.Constant) and x.value is None)]
            return self.ann(got[0]) if len(got) == 1 else None
        if isinstance(e, ast.Subscript):
            return self.ann(e.slice) if last(e.value) == "Optional" else self.ann(e.slice.elts[0]) if last(e.value) == "Annotated" and isinstance(e.slice, ast.Tuple) else None
        return e if isinstance(e, (ast.Name, ast.Attribute)) else None

    def type_of(self, e: ast.expr, d: int = 0) -> Ref | None:
        """The project class of an object, when the code shows one."""
        e = bare(e)
        if d > 6:
            return None
        if isinstance(e, ast.Name):
            if e.id in ("self", "cls") and self.cls and e.id in (self.params or (self.outer.params if self.outer else {})):
                return self.me()
            v = self.look(e.id)
            if isinstance(v, Ref):
                return v if isinstance(v.node, ast.ClassDef) else Fn.at(self.S, v.file).type_of(v.node, d + 1) if isinstance(v.node, ast.expr) else None
            if isinstance(v, tuple) and v[0] == "local":
                return v[2].type_of(v[1], d + 1)
            if isinstance(v, tuple) and v[0] == "many" and v[1]:
                ts = [Fn.at(self.S, v[2]).type_of(x, d + 1) for x in v[1] if not (isinstance(x, ast.Constant) and x.value is None)]
                return ts[0] if ts and ts[0] and all(t and t.node is ts[0].node for t in ts) else None
            if isinstance(v, tuple) and v[0] == "param":
                a = self.ann(v[1])
                return self.S.cls_of(v[2].f, a) if a is not None else None
            return None
        if isinstance(e, ast.Call):
            c = self.S.cls_of(self.f, e.func) if not isinstance(e.func, ast.Name) else self.look(e.func.id)
            if isinstance(c, Ref) and isinstance(c.node, ast.ClassDef):
                return c
            r = self.callee(e)
            if r and r.node.returns is not None and (a := self.ann(r.node.returns)) is not None:
                return self.S.cls_of(r.file, a)
            return None
        if isinstance(e, ast.Attribute):
            if isinstance(e.value, ast.Name) and e.value.id == "self" and self.cls:
                got = self.S.self_values(self.me(), e.attr)  # type: ignore[arg-type]
                if got and all(v is not None for _, v, _ in got):
                    ts = [self.S.fn(m).type_of(v, d + 1) for _, v, m in got if not (isinstance(v, ast.Constant) and v.value is None)]
                    if ts and all(t and t.node is ts[0].node for t in ts if ts[0]) and ts[0]:
                        return ts[0]
                return None
            g = self.S.value(self.f, e)
            return Fn.at(self.S, g.file).type_of(g.node, d + 1) if isinstance(g, Ref) and isinstance(g.node, ast.expr) else g if isinstance(g, Ref) and isinstance(g.node, ast.ClassDef) else None
        return None

    @staticmethod
    def at(S: Src, f: str) -> Fn:
        """The module level of a file, as if it were a function without names of its own."""
        k = (f, 0, "")
        if k not in S.fn_:
            n = ast.parse("def _(): pass").body[0]
            S.fn_[k] = Fn(S, Ref(f, n))
        return S.fn_[k]

    # ---- fixed values
    def const(self, e: ast.expr | None, d: int = 0) -> tuple | None:
        """(value, where it can change) of an expression the code fixes; None when it does not.
        ``where``: "" fixed, or the environment variable / setting whose default this is."""
        if e is None or d > 10:
            return None
        if isinstance(e, ast.Constant):
            return (e.value, "") if e.value is None or isinstance(e.value, (str, int, float, bool)) else None
        if isinstance(e, ast.Name):
            v = self.look(e.id)
            if isinstance(v, tuple):
                return v[2].const(v[1], d + 1) if v[0] == "local" else None
            return Fn.at(self.S, v.file).const(v.node, d + 1) if isinstance(v, Ref) and isinstance(v.node, ast.expr) else None
        if isinstance(e, ast.Attribute):
            return self._attr_const(e, d)
        if isinstance(e, ast.UnaryOp) and isinstance(e.op, ast.USub):
            v = self.const(e.operand, d + 1)
            return (-v[0], v[1]) if v and isinstance(v[0], (int, float)) else None
        if isinstance(e, ast.JoinedStr):
            out, env = "", ""
            for p in e.values:
                if isinstance(p, ast.FormattedValue) and (p.format_spec or p.conversion != -1):
                    return None
                v = self.const(p.value if isinstance(p, ast.FormattedValue) else p, d + 1)
                if not v or v[0] is None:
                    return None
                out, env = out + str(v[0]), env or v[1]
            return out, env
        if isinstance(e, ast.BinOp):
            a, b = self.const(e.left, d + 1), self.const(e.right, d + 1)
            if a and b:
                x, y = a[0], b[0]
                num = all(isinstance(z, (int, float)) and not isinstance(z, bool) for z in (x, y))
                if isinstance(e.op, ast.Add) and (num or isinstance(x, str) and isinstance(y, str)):
                    return x + y, a[1] or b[1]
                if num and isinstance(e.op, (ast.Sub, ast.Mult)):
                    return (x - y if isinstance(e.op, ast.Sub) else x * y), a[1] or b[1]
                if num and isinstance(e.op, ast.Div) and y:
                    return x / y, a[1] or b[1]
            return None
        if isinstance(e, ast.Call):
            return self._call_const(e, d)
        return None

    def _attr_const(self, e: ast.Attribute, d: int) -> tuple | None:
        g = self.S.value(self.f, e) if not (isinstance(e.value, ast.Name) and (e.value.id in self.asg or e.value.id in self.params)) else None
        if isinstance(g, Ref) and isinstance(g.node, ast.expr):
            if g.cls and any(last(b) == "Enum" or last(b).endswith("Enum") for b in g.cls.bases):
                return None  # an enum member is not its value
            return Fn.at(self.S, g.file).const(g.node, d + 1)
        c = self.type_of(e.value)
        if not c:
            return None
        r = self.S.member(c, e.attr)
        if not r or not isinstance(r.node, ast.expr):
            return None
        if any(self.S.member(s, e.attr) is not None and self.S.member(s, e.attr).cls is not r.cls for s in self.S.subclasses(c.node)):  # type: ignore[union-attr]
            return None  # a subclass sets its own
        if self.S.self_values(c, e.attr):
            return None
        settings = any(last(b) == "BaseSettings" for k in [c, *self.S.bases(c)] for b in k.node.bases)
        node = r.node
        if isinstance(node, ast.Call) and last(node.func) == "Field":
            node = node.args[0] if node.args else next((k.value for k in node.keywords if k.arg == "default"), None)
        v = Fn.at(self.S, r.file).const(node, d + 1)
        plain = isinstance(e.value, ast.Name) and e.value.id == "self"
        return (v[0], v[1] or (e.attr if settings else "" if plain else un(e))) if v else None

    def _call_const(self, e: ast.Call, d: int) -> tuple | None:
        name = un(e.func)
        lib = lambda n: n in ("os.getenv", "os.environ.get", "getenv", "environ.get")  # noqa: E731
        if lib(name) and len(e.args) == 2:
            k, v = self.const(e.args[0], d + 1), self.const(e.args[1], d + 1)
            return (v[0], str(k[0])) if k and v else None
        if name in ("float", "int", "str") and len(e.args) == 1 and self.look(name) is None:
            v = self.const(e.args[0], d + 1)
            try:
                return ({"float": float, "int": int, "str": str}[name](v[0]), v[1]) if v and v[0] is not None else None  # type: ignore[operator]
            except ValueError:
                return None
        if name == "re.escape" and len(e.args) == 1:
            v = self.const(e.args[0], d + 1)
            return (re.escape(v[0]), v[1]) if v and isinstance(v[0], str) else None
        if isinstance(e.func, ast.Attribute) and e.func.attr == "join" and len(e.args) == 1:
            sep, it, esc = self.const(e.func.value, d + 1), e.args[0], False
            if isinstance(it, ast.Call) and un(it.func) == "map" and len(it.args) == 2 and un(it.args[0]) == "re.escape":
                it, esc = it.args[1], True
            if isinstance(it, (ast.GeneratorExp, ast.ListComp)) and len(it.generators) == 1 and not it.generators[0].ifs and isinstance(it.generators[0].target, ast.Name):
                t = it.generators[0].target.id
                if isinstance(it.elt, ast.Name) and it.elt.id == t:
                    it = it.generators[0].iter
                elif isinstance(it.elt, ast.Call) and un(it.elt.func) == "re.escape" and un(it.elt.args[0]) == t:
                    it, esc = it.generators[0].iter, True
            vs = self.items(it, d + 1)
            if sep and vs is not None and all(isinstance(x, str) for x in vs):
                return str(sep[0]).join(re.escape(x) if esc else x for x in vs), ""
        return None

    def literal(self, e: ast.expr | None, d: int = 0) -> tuple[Fn, ast.expr] | None:
        """The expression a name stands for, with the place its own names are read from."""
        if e is None or d > 8:
            return None
        if isinstance(e, (ast.Name, ast.Attribute)):
            v = self.look(e.id) if isinstance(e, ast.Name) else self.S.value(self.f, e)
            if isinstance(v, tuple) and v[0] == "local":
                return v[2].literal(v[1], d + 1)
            if isinstance(v, Ref) and isinstance(v.node, ast.expr):
                return Fn.at(self.S, v.file).literal(v.node, d + 1)
            return None
        return self, e

    def items(self, e: ast.expr, d: int = 0) -> list | None:
        """The fixed values of a list / tuple; a set has no order and is not one. Nothing may have changed it."""
        got = self.literal(e, d)
        if not got:
            return None
        F, v = got
        if isinstance(e, ast.Name) and self.touched(e.id):
            return None
        if not isinstance(v, (ast.List, ast.Tuple)):
            return None
        vs = [F.const(x, d + 1) for x in v.elts]
        return [x[0] for x in vs if x] if all(vs) else None

    def touched(self, name: str) -> bool:
        """The list / dict behind a local name is changed in this function."""
        return any(isinstance(x, ast.Call) and isinstance(x.func, ast.Attribute) and x.func.attr in MUTATE and isinstance(x.func.value, ast.Name) and x.func.value.id == name for x in own(self.n)) or any(
            isinstance(x, ast.Subscript) and isinstance(x.ctx, (ast.Store, ast.Del)) and isinstance(x.value, ast.Name) and x.value.id == name for x in own(self.n))

    # ---- what a call is
    def origin(self, e: ast.expr | None, d: int = 0) -> str | None:
        """"llm", "graph", "prompt", "tool", "sdk", "classifier", "http", "plain" (a value), or None: the code does not show it."""
        e = bare(e)
        if e is None or d > 10:
            return None
        if isinstance(e, ast.Constant):
            return "plain"
        if isinstance(e, ast.Name):
            v = self.look(e.id)
            if isinstance(v, Ref):
                return Fn.at(self.S, v.file).origin(v.node, d + 1) if isinstance(v.node, ast.expr) else None
            if not isinstance(v, tuple):
                return None
            if v[0] == "local":
                return v[2].origin(v[1], d + 1)
            if v[0] == "param":
                return v[2].of_ann(v[1])
            if v[0] == "?" and e.id in self.asg:
                got = {self.origin(x, d + 1) for _, x in self.asg[e.id] if not (isinstance(x, ast.Constant) and x.value is None)}
                return got.pop() if len(got) == 1 else None
            if v[0] == "many" and v[1]:
                got = {Fn.at(self.S, v[2]).origin(x, d + 1) for x in v[1] if not (isinstance(x, ast.Constant) and x.value is None)}
                return got.pop() if len(got) == 1 else None
            return lib_kind(v[1], v[2]) if v[0] == "lib" else None
        if isinstance(e, ast.Call):
            m = last(e.func)
            if isinstance(e.func, ast.Attribute):
                if m in ("with_structured_output", "bind_tools"):
                    return "llm"  # LangChain's chat model methods: nothing else has them
                o = self.origin(e.func.value, d + 1)
                if m in CHAIN and o:
                    return o
                if m == "compile" and self._builder(e.func.value):
                    return "graph"
                if o == "prompt":
                    return "prompt"
            t = self.S.value(self.f, e.func) if isinstance(e.func, ast.Attribute) else self.look(m)
            if isinstance(t, tuple) and t[0] == "lib":
                return lib_kind(t[1], t[2], args=e)
            r = self.callee(e)
            if r:
                return self.returns(r, d + 1)
            c = self.type_of(e)
            if c:
                return self.of_class(c)
            return None
        if isinstance(e, ast.BinOp) and isinstance(e.op, ast.BitOr):
            a, b = self.origin(e.left, d + 1), self.origin(e.right, d + 1)
            return next((k for k in ("llm", "graph") if k in (a, b)), "prompt" if a == b == "prompt" else None)
        if isinstance(e, (ast.IfExp, ast.BoolOp)):
            vs = [e.body, e.orelse] if isinstance(e, ast.IfExp) else e.values
            got = {self.origin(x, d + 1) for x in vs if not (isinstance(x, ast.Constant) and x.value is None)}
            return got.pop() if len(got) == 1 else None
        if isinstance(e, ast.Attribute):
            if isinstance(e.value, ast.Name) and e.value.id == "self" and self.cls:
                me = self.me()
                got = {self.S.fn(m).origin(v, d + 1) for _, v, m in self.S.self_values(me, e.attr) if v is not None and not (isinstance(v, ast.Constant) and v.value is None)}  # type: ignore[arg-type]
                if got:
                    return got.pop() if len(got) == 1 else None
                for k in [me, *self.S.bases(me)]:  # type: ignore[arg-type,list-item]
                    for n in k.node.body:  # type: ignore[union-attr]
                        if isinstance(n, ast.AnnAssign) and getattr(n.target, "id", None) == e.attr:
                            return Fn.at(self.S, k.file).of_ann(n.annotation)  # type: ignore[union-attr]
            g = self.S.value(self.f, e)
            if isinstance(g, Ref) and isinstance(g.node, ast.expr):
                return Fn.at(self.S, g.file).origin(g.node, d + 1)
            o = self.origin(e.value, d + 1)
            return o if o in ("sdk", "http") else None
        return None

    def _builder(self, e: ast.expr) -> bool:
        got = self.literal(e) if isinstance(e, (ast.Name, ast.Attribute)) else (self, e)
        if got and isinstance(got[1], ast.Call) and (r := got[0].callee(got[1])):  # workflow = self._create_workflow()
            back = [x.value for x in own(r.node) if isinstance(x, ast.Return) and x.value is not None]
            return len(back) == 1 and not (isinstance(back[0], ast.Call) and got[0].S.fn(r).callee(back[0])) and got[0].S.fn(r)._builder(back[0])
        while got and isinstance(got[1], ast.Call) and isinstance(got[1].func, ast.Attribute) and last(got[1].func) in ("add_node", "add_edge", "add_conditional_edges", "add_sequence", "set_entry_point", "set_finish_point"):
            got = (got[0], got[1].func.value)
        return bool(got and isinstance(got[1], ast.Call) and last(got[1].func) in ("StateGraph", "MessageGraph", "Graph"))

    def of_class(self, c: Ref) -> str | None:
        for b in [x for k in [c, *self.S.bases(c)] for x in k.node.bases]:
            n = last(b.value if isinstance(b, ast.Subscript) else b)
            if n in ("BaseChatModel", "SimpleChatModel", "BaseLLM", "LLM", "BaseLanguageModel") or n.startswith("Chat") and n != "ChatPromptTemplate":
                return "llm"
        ga = self.S.member(c, "__getattr__")  # a wrapper that hands every other name to one inner object
        back = [x.value for x in own(ga.node) if isinstance(x, ast.Return)] if ga and isinstance(ga.node, DEF) else []
        if len(back) == 1 and isinstance(back[0], ast.Call) and un(back[0].func) == "getattr" and isinstance(back[0].args[0], ast.Attribute):
            return self.S.fn(ga).origin(back[0].args[0], 6)  # type: ignore[arg-type]
        return None

    def of_ann(self, a: ast.expr | None) -> str | None:
        a = self.ann(a)
        if a is None:
            return None
        v = self.S.value(self.f, a)
        if isinstance(v, tuple) and v[0] == "lib":
            return lib_kind(v[1], v[2])
        return self.of_class(v) if isinstance(v, Ref) and isinstance(v.node, ast.ClassDef) else None

    def returns(self, r: Ref, d: int) -> str | None:
        F = self.S.fn(r)
        got = {F.origin(x.value, d + 1) for x in own(r.node) if isinstance(x, ast.Return) and x.value is not None and not (isinstance(x.value, ast.Constant) and x.value.value is None)}
        if len(got) == 1 and None not in got:
            return got.pop()
        return F.of_ann(r.node.returns)

    def kind(self, c: ast.Call, seen: tuple = ()) -> tuple[str | None, dict]:
        """("llm" | "decision" | "graph" | "call" | "unk" | None, facts) of one call."""
        name, m = un(c.func), last(c.func)
        if isinstance(c.func, ast.Name) and isinstance(v := self.look(c.func.id), tuple) and v[0] == "local" and v[2] is self and isinstance(v[1], ast.Attribute):  # ainvoke = model.ainvoke
            k, info = self.kind(ast.copy_location(ast.Call(v[1], c.args, c.keywords), c), seen)
            return k, {**info, "fn": name} if info else info
        at = {k for ln in range(c.lineno, (c.end_lineno or c.lineno) + 1) for k in self.S.events.get((self.f, ln, m), ())}
        r = self.callee(c)
        if r:
            dotted = f"{self.S.dotted(r.file)}.{r.cls.name + '.' if r.cls else ''}{r.node.name}"
            rule = next((k for k, ps in self.S.rules.items() if any(fnmatch.fnmatchcase(dotted, p) for p in ps)), None)
            if rule in ("llm", "decision"):
                return rule, {"fn": name, "to": r}
            if rule:
                return None, {}
            has = self.S.inner(r, seen) if r.node is not self.n else frozenset()
            if any(x.startswith("param:") for x in has):  # it calls what it is given: look at what this call gives it
                has = frozenset(x for x in has if not x.startswith("param:")) | {k for x in has if x.startswith("param:") for k in self._given(c, r, x[6:])}
            has |= at & {"llm", "decision"} | ({"graph"} if "subgraph" in at else set())
            if "llm" not in has and self._scores(r) and (has & {"out", "decision"} or at & {"decision"}):
                return "decision", {"fn": name, "to": r}
            return ("call", {"fn": name, "to": r, "has": sorted(has)}) if has else (None, {})
        if m not in INVOKE and (got := at & {"llm", "decision"} | ({"graph"} if "subgraph" in at else set())):
            return ("decision", {"fn": name}) if got == {"decision"} else ("call", {"fn": name, "has": sorted(got)})  # the map followed it, the text alone does not
        if isinstance(c.func, ast.Attribute):
            o = self.origin(c.func.value)
            path = name.split(".")
            if path[-3:-1] == ["chat", "completions"] and m in ("create", "parse", "stream") or o == "sdk" and (len(path) > 2 and path[-2] in ("messages", "responses", "completions", "models") and re.fullmatch(r"create|parse|stream|generate_content(_stream)?", m)):
                return "llm", {"fn": name}
            if o == "classifier" and m in ("predict", "predict_proba"):
                return "decision", {"fn": name}
            if o == "http":
                return "out", {"fn": name}
            if m in INVOKE:
                if o in ("llm", "graph"):
                    return o, {"fn": name}
                if o or at & {"tool", "http"}:
                    return None, {}
                for k in ("llm", "graph", "decision"):
                    if ("subgraph" if k == "graph" else k) in at:
                        return k, {"fn": name}
                if m in ("invoke", "ainvoke", "astream", "astream_events", "abatch") and self.type_of(c.func.value) is None:
                    q = c.func.value
                    given = isinstance(q, ast.Name) and q.id in self.params and q.id not in self.asg
                    return "unk", {"fn": name, "why": "무엇을 호출하는지", "inv": True, **({"has": [f"param:{q.id}"]} if given else {})}
        elif isinstance(c.func, ast.Name):
            o = self.origin(c.func) if c.func.id not in self.nested else None
            if o == "classifier":
                return "decision", {"fn": name}
            if o in ("llm", "graph") and c.func.id not in self.nested and self.type_of(c.func) is None and (isinstance(v := self.look(c.func.id), Ref) and isinstance(v.node, ast.expr) or isinstance(v, tuple) and v[0] != "lib"):
                return o, {"fn": name}  # llm(messages)
            v = self.look(c.func.id)
            if o is None and isinstance(v, tuple) and (v[0] in ("param", "?") or v[0] == "local" and isinstance(v[1], (ast.Subscript, ast.Call)) and self.type_of(c.func) is None):
                return "unk", {"fn": name, "why": "어떤 함수인지"}
        elif isinstance(c.func, (ast.Subscript, ast.Call)) and not (isinstance(c.func, ast.Call) and last(c.func.func) not in ("getattr", "")):
            return "unk", {"fn": short(name, 60), "why": "어떤 함수인지"}
        if isinstance(c.func, (ast.Name, ast.Attribute)):
            t = self.S.value(self.f, c.func)
            if isinstance(t, tuple) and t[0] == "lib" and t[1].split(".")[0] in analyzer.HTTP_MODULES:
                return "out", {"fn": name}
        return None, {}

    def _blind(self, c: ast.Call) -> bool:
        """A method of an object made elsewhere: neither the project nor a library it names shows what it does."""
        f = c.func
        if not isinstance(f, ast.Attribute) or f.attr in MUTATE or self.callee(c) or self.origin(f.value) or self.type_of(f.value) or id(c) not in self.awaited:
            return False
        q = f.value
        while isinstance(q, (ast.Attribute, ast.Subscript)):
            q = q.value
        if not isinstance(q, ast.Name):
            return False
        v = self.look(q.id)
        return not (isinstance(v, tuple) and v[0] in ("lib", "?")) and not isinstance(v, Ref)

    def _given(self, c: ast.Call, r: Ref, name: str) -> list[str]:
        a = r.node.args
        ps = [x.arg for x in [*a.posonlyargs, *a.args]]
        if ps and ps[0] in ("self", "cls") and r.cls and isinstance(c.func, ast.Attribute):
            ps = ps[1:]
        v = next((k.value for k in c.keywords if k.arg == name), None)
        if v is None and name in ps and ps.index(name) < len(c.args) and not any(isinstance(x, ast.Starred) for x in c.args):
            v = c.args[ps.index(name)]
        o = self.origin(v) if v is not None else None
        return [o] if o in ("llm", "graph") else [] if o else [f"param:{v.id}"] if isinstance(v, ast.Name) and v.id in self.params and v.id not in self.asg else ["unk"]

    def _scores(self, r: Ref) -> bool:
        """The map's own rule for a decision model's client (analyzer._model_call); here its body must also
        reach outside the project (``kind``): a function that only compares strings is no model."""
        owner = self.S.dotted(r.file) + "." + (r.cls.name if r.cls else "")
        n = r.node.name
        return bool(analyzer.DECISION_FN_RE.search(n) and analyzer.DECISION_OWNER_RE.search(owner) and "llm" not in n.lower())

    def regex(self, e: ast.expr | None, d: int = 0) -> dict | None:
        """A regular expression match: ``{how, subject, name, line, pattern | None, flags}``."""
        e = bare(e)
        if isinstance(e, ast.Name) and d < 3:  # m = RE.search(q); if m
            v = self.look(e.id)
            return v[2].regex(v[1], d + 1) if isinstance(v, tuple) and v[0] == "local" else None
        if isinstance(e, ast.Call) and un(e.func) == "bool" and len(e.args) == 1:
            return self.regex(e.args[0], d + 1)
        if not (isinstance(e, ast.Call) and isinstance(e.func, ast.Attribute) and e.func.attr in MATCH):
            return None
        o, how = e.func.value, e.func.attr
        if isinstance(o, ast.Name) and self.look(o.id) in (("lib", "re", ""), ("lib", "regex", "")):
            if len(e.args) < 2:
                return None
            fl = next((k.value for k in e.keywords if k.arg == "flags"), e.args[2] if len(e.args) > 2 else None)
            return self._rx(self, e.args[0], fl, how, e.args[1], un(e.args[0]) if not isinstance(e.args[0], (ast.Constant, ast.JoinedStr)) else "", self.f, e.args[0].lineno)
        if not e.args:
            return None
        got = self.literal(o)
        if got and self._compile(got[0], got[1]):
            F, c = got
            fl = next((k.value for k in c.keywords if k.arg == "flags"), c.args[1] if len(c.args) > 1 else None)  # type: ignore[union-attr]
            return self._rx(F, c.args[0], fl, how, e.args[0], un(o), F.f, c.lineno)  # type: ignore[union-attr]
        # for p in PATTERNS: p.search(q)
        if isinstance(o, ast.Name) and (many := self._each(o.id)) is not None:
            return {"how": how, "subject": un(e.args[0]), "name": many[0], "many": many[1], "pattern": None, "file": many[2], "line": many[3]}
        return None

    def _compile(self, F: Fn, c: Any) -> bool:
        return isinstance(c, ast.Call) and bool(c.args) and isinstance(c.func, ast.Attribute) and c.func.attr == "compile" and isinstance(c.func.value, ast.Name) and F.look(c.func.value.id) in (("lib", "re", ""), ("lib", "regex", ""))

    def _each(self, name: str) -> tuple | None:
        its = [st.iter for st, _ in self.asg.get(name, []) if isinstance(st, (ast.For, ast.AsyncFor, ast.comprehension)) and isinstance(st.target, ast.Name)]
        got = self.literal(its[0]) if len(its) == 1 and len(self.asg[name]) == 1 else None
        if not got or not isinstance(got[1], (ast.List, ast.Tuple)) or not got[1].elts or not all(self._compile(got[0], x) for x in got[1].elts):
            return None
        return un(its[0]), [self._rx(got[0], x.args[0], x.args[1] if len(x.args) > 1 else None, "", x, "", "", x.lineno) for x in got[1].elts], got[0].f, got[1].lineno  # type: ignore[attr-defined]

    def _rx(self, F: Fn, p: ast.expr, fl: ast.expr | None, how: str, subject: Any, name: str, file: str, line: int) -> dict:
        v = F.const(p)
        flags = 0
        said = un(fl) if fl is not None else ""
        known = True
        for x in ast.walk(fl) if fl is not None else ():
            if isinstance(x, ast.Attribute):
                flags |= int(getattr(re, x.attr, 0)) if x.attr.isupper() else 0
            elif isinstance(x, ast.Name) and x.id != "re":
                known = False
        text = v[0] if v and isinstance(v[0], str) else None
        return {"how": how, "subject": un(subject), "name": name, "file": file, "line": line, "pattern": text, "flags": said, "bits": flags if known else None}

    # ---- what matters to the result
    def exits(self, st: ast.AST) -> bool:
        return any(isinstance(x, (ast.Return, ast.Raise, ast.Continue, ast.Break)) for x in own(st))

    def relevant(self) -> set[str]:
        """Names the result or a decision that ends something depends on."""
        o: set[str] = set()

        def ret(e: Any) -> None:
            e = bare(e)
            if isinstance(e, ast.Name):
                o.add(e.id)
            elif isinstance(e, ast.Dict):
                for v in e.values:
                    ret(v)
            elif isinstance(e, (ast.Tuple, ast.List, ast.BoolOp)):
                for v in e.elts if not isinstance(e, ast.BoolOp) else e.values:
                    ret(v)
            elif isinstance(e, ast.Call):
                for v in [*e.args, *[k.value for k in e.keywords]]:
                    ret(v)
                if isinstance(e.func, ast.Attribute):
                    ret(e.func.value)
            elif isinstance(e, ast.IfExp):
                o.update(names(e.test))
                ret(e.body)
                ret(e.orelse)
            elif isinstance(e, (ast.Attribute, ast.Subscript, ast.Starred)):
                ret(e.value)
            elif isinstance(e, ast.JoinedStr):
                for v in e.values:
                    if isinstance(v, ast.FormattedValue):
                        ret(v.value)
            elif isinstance(e, (ast.Compare, ast.BinOp, ast.UnaryOp, ast.ListComp, ast.GeneratorExp, ast.SetComp, ast.DictComp)):
                o.update(names(e))

        body = list(own(self.n))
        for x in body:
            if isinstance(x, ast.Return) and x.value is not None:
                ret(x.value)
            elif isinstance(x, (ast.If, ast.While)) and self.exits(x):
                o.update(names(x.test))
            elif isinstance(x, ast.Match) and self.exits(x):
                o.update(names(x.subject))
            elif isinstance(x, (ast.Yield, ast.YieldFrom)) and x.value is not None:
                ret(x.value)
        for _ in range(4):
            n = len(o)
            for x in body:
                if isinstance(x, (ast.Assign, ast.AnnAssign, ast.AugAssign)) and x.value is not None:
                    for t in x.targets if isinstance(x, ast.Assign) else [x.target]:
                        if root(t) in o or root(t) in ("state", "self") and not isinstance(t, ast.Name):
                            ret(x.value)
                elif isinstance(x, ast.Call) and isinstance(x.func, ast.Attribute) and x.func.attr in MUTATE and root(x.func.value) in o:
                    for a in x.args:
                        ret(a)
            if len(o) == n:
                break
        return o

    def matters(self, t: ast.AST) -> bool:
        r = root(t)
        return r in self.main or r == "state" or r == "self"

    # ---- statements -> items
    def build(self) -> Fn:
        if self._built:
            return self
        self._built = True
        self.main = self.relevant()
        items = self.items_ = self.block(self.n.body)
        end = Exit("end", None, self.n.end_lineno or self.n.lineno)
        self.first = self.link(items, end, {})
        seen: set[Step] = set()
        self._reach(self.first, seen)
        self._number(items, seen, "", 0, "", None)
        self.fall = self._last(items, end)
        told = {ln for s in self.steps for ln in range(min(s.at, getattr(s.node, "lineno", s.at)) if s.kind != "error" else s.at, s.end + 1)}
        for s in self.steps:  # flag = a >= b; if flag: told with the condition
            for n in names(s.d.get("test")):
                if len(self.asg.get(n, [])) == 1 and self.asg[n][0][1] is not None:
                    st = self.asg[n][0][0]
                    told |= set(range(st.lineno, (getattr(st, "end_lineno", 0) or st.lineno) + 1)) if isinstance(st, (ast.Assign, ast.AnnAssign)) else set()
        caught = {c[2] for s in self.steps for c in s.d.get("fail") or []}
        for x in own(self.n):
            at = x.test if isinstance(x, (ast.If, ast.IfExp, ast.While)) else x.ifs[0] if isinstance(x, ast.comprehension) and x.ifs else x if isinstance(x, (ast.Compare, ast.Match)) else None
            if at is not None and at.lineno not in told:
                self.hidden.append(at.lineno)
            elif isinstance(x, ast.ExceptHandler) and x.lineno not in told | caught:
                self.hidden.append(x.lineno)
        self.hidden = sorted(set(self.hidden) - told)
        self.blind = [[x.text, x.line] for x in deep(items) if isinstance(x, Blind)]
        inside: set[int] = set()
        for x in own(self.n) if self.hidden else ():  # what the hidden lines ask
            at = [x.test] if isinstance(x, (ast.If, ast.IfExp, ast.While)) else x.ifs if isinstance(x, ast.comprehension) else [x] if isinstance(x, ast.Compare) else [x.subject] if isinstance(x, ast.Match) else []
            for e in at:
                if id(e) not in inside and {e.lineno, getattr(x, "lineno", e.lineno)} & set(self.hidden):
                    self.asks.append([e.lineno, short(un(e), 160)])
                inside |= {id(y) for y in ast.walk(e)}
            if isinstance(x, ast.ExceptHandler) and x.lineno in self.hidden:
                self.asks.append([x.lineno, f"except {un(x.type) if x.type else ''}".strip()])
        self.asks.sort()
        return self

    def block(self, body: list) -> list:
        out: list = []
        for st in body:
            out += self.stmt(st)
            if ends(out[-1:]):
                break  # nothing below runs
        return out

    def note(self, st: ast.AST) -> str:
        """The comment lines right above, as written."""
        lines = self.S.text(self.f).split("\n")
        i, got = getattr(st, "lineno", 1) - 2, []
        while i >= 0 and lines[i].strip().startswith("#") and len(got) < 3:
            got.insert(0, lines[i].strip().lstrip("#").strip())
            i -= 1
        return short(" ".join(x for x in got if x), 200)

    def stmt(self, st: ast.stmt) -> list:
        if isinstance(st, (*DEF, ast.ClassDef, ast.Import, ast.ImportFrom, ast.Pass, ast.Global, ast.Nonlocal)):
            return []
        if isinstance(st, ast.If):
            return self.cond(st, st.test, self.block(st.body), self.block(st.orelse))
        if isinstance(st, ast.Match):
            return [*self.calls(st.subject), *self.match(st)]
        if isinstance(st, (ast.Try, getattr(ast, "TryStar", ast.Try))):
            return self.try_(st)
        if isinstance(st, (ast.For, ast.AsyncFor)):
            return self.loop(st)
        if isinstance(st, ast.While):
            return self.while_(st)
        if isinstance(st, (ast.With, ast.AsyncWith)):
            pre = [x for i in st.items for x in self.calls(i.context_expr)]
            body = self.block(st.body)
            sup = [i.context_expr for i in st.items if isinstance(i.context_expr, ast.Call) and last(i.context_expr.func) == "suppress"]
            if sup and body:
                return [*pre, ("try", body, [(None, ast.Tuple(sup[0].args), [], st)], [], [], st)]
            return [*pre, *body]
        if isinstance(st, ast.Return):
            v = st.value
            pre = self.calls(v)
            if isinstance(v, ast.IfExp):
                return [*self.calls(v.test), *self.cond(st, v.test, [*self.calls(v.body), Exit("return", v.body, v.body.lineno)], [*self.calls(v.orelse), Exit("return", v.orelse, v.orelse.lineno)], pre=False)]
            if v is not None and self.is_bool(v) and not isinstance(v, ast.Constant):
                yes, no = ast.Constant(True), ast.Constant(False)
                return [*pre, *self.cond(st, v, [Exit("return", yes, st.lineno)], [Exit("return", no, st.lineno)], pre=False)]
            return [*pre, *self.splits(v, ""), Exit("return", v, st.lineno)]
        if isinstance(st, ast.Raise):
            return [*self.calls(st.exc), Exit("raise", st.exc, st.lineno)]
        if isinstance(st, ast.Continue):
            return [Exit("continue", None, st.lineno)]
        if isinstance(st, ast.Break):
            return [Exit("break", None, st.lineno)]
        if isinstance(st, ast.Assert):
            return [*self.calls(st.test), *self.cond(st, st.test, [], [Exit("raise", ast.Name("AssertionError"), st.lineno)], pre=False)]
        if isinstance(st, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            if st.value is None:
                return []
            ts = st.targets if isinstance(st, ast.Assign) else [st.target]
            t = ts[0]
            v = st.value
            if not any(self.matters(x) for x in ts):
                self.mute(v)
                return self.calls(v, t)
            name = un(t)
            if isinstance(v, ast.IfExp) and not self.guard(v):
                return [*self.calls(v.test), *self.cond(st, v.test, [*self.calls(v.body, t), Put(f"{name} = {self.val(v.body)}", v.body.lineno, v.body)], [*self.calls(v.orelse, t), Put(f"{name} = {self.val(v.orelse)}", v.orelse.lineno, v.orelse)], pre=False)]
            out = self.calls(v, t)
            if not isinstance(t, ast.Name) and self.is_bool(v) and not isinstance(v, ast.Constant):
                return [*out, *self.cond(st, v, [Put(f"{name} = True", st.lineno)], [Put(f"{name} = False", st.lineno)], pre=False)]
            return [*out, *self.splits(v, name), Put(f"{name} {'=' if not isinstance(st, ast.AugAssign) else OPS.get(type(st.op), '?') + '='} {self.val(v)}", st.lineno, v)]
        if isinstance(st, ast.Expr):
            v = bare(st.value)
            out = self.calls(v)
            if isinstance(v, ast.Call):
                if never(self, v):
                    return [*out, Exit("raise", v, st.lineno)]
                if isinstance(v.func, ast.Attribute) and v.func.attr in MUTATE and self.matters(v.func.value):
                    out.append(Put(self.val(v), st.lineno, v))
            elif isinstance(v, (ast.Yield, ast.YieldFrom)):
                out.append(Put(f"yield {self.val(v.value)}", st.lineno, v.value))
            self.mute(v)
            return out
        return [x for c in ast.iter_child_nodes(st) if isinstance(c, ast.expr) for x in self.calls(c)]

    def guard(self, x: ast.IfExp) -> bool:
        """``a.b if a else None``: a value read safely, not a decision."""
        empty = isinstance(x.orelse, ast.Constant) and x.orelse.value in (None, "", 0, False) or un(x.orelse) in ("[]", "{}", "()")
        seen = {un(n) for n in ast.walk(x.test) if isinstance(n, (ast.Name, ast.Attribute, ast.Subscript, ast.Call))}
        plain = isinstance(x.test, (ast.Name, ast.Attribute, ast.Subscript)) or isinstance(x.test, ast.Compare) and isinstance(x.test.ops[0], (ast.Is, ast.IsNot))
        return empty and plain and any(un(n) in seen for n in ast.walk(x.body) if isinstance(n, (ast.Name, ast.Attribute, ast.Subscript)) and un(n) not in ("self", "state"))

    def splits(self, v: ast.expr | None, name: str) -> list:
        """``{"route": a if x else b}``: a condition inside a value that is the result."""
        out: list = []
        if isinstance(v, ast.Call):
            for k in v.keywords:
                out += self._split(k.value, k.arg or "")
            for a in v.args:
                out += self._split(a, name) if isinstance(a, (ast.Dict, ast.IfExp)) else []
        elif isinstance(v, ast.Dict):
            for k, x in zip(v.keys, v.values):
                out += self._split(x, str(k.value) if isinstance(k, ast.Constant) else un(k) if k else name)
        top = {id(x.node) for x in out if isinstance(x, Step)}
        for x in ast.walk(v) if v is not None else ():
            if isinstance(x, ast.IfExp) and id(x) not in top and not self.guard(x):
                self.hidden.append(x.lineno)
        return out

    def _split(self, x: ast.expr, k: str) -> list:
        if isinstance(x, ast.IfExp) and not self.guard(x):
            return self.cond(x, x.test, [Put(f"{k}: {self.val(x.body)}", x.body.lineno, x.body)], [Put(f"{k}: {self.val(x.orelse)}", x.orelse.lineno, x.orelse)], pre=False)
        return self.splits(x, k) if isinstance(x, ast.Dict) else []

    def mute(self, v: ast.AST | None) -> None:
        for x in ast.walk(v) if v is not None else ():
            if isinstance(x, ast.IfExp) and not self.guard(x):
                self.hidden.append(x.lineno)

    def cond(self, st: ast.AST, test: ast.expr, yes: list, no: list, pre: bool = True) -> list:
        head = self.calls(test) if pre else []
        if not shown(yes) and not shown(no):
            self.hidden.append(getattr(st, "lineno", test.lineno))
            return head
        s = Step("cond", st, test=test)
        s.at, s.end = test.lineno, test.end_lineno or test.lineno
        s.kids = [("yes", yes), ("no", no)]
        return [*head, s]

    def loop(self, st: Any) -> list:
        body, orelse = self.block(st.body), self.block(st.orelse)
        pre = self.calls(st.iter)
        if not any(isinstance(x, (Step, Exit, tuple)) for x in body):
            return [*pre, *orelse]
        s = Step("loop", st, each=un(st.target), over=un(st.iter))
        s.end = st.iter.end_lineno or st.lineno
        s.kids = [("each", body), ("done", orelse)]
        return [*pre, s]

    def while_(self, st: ast.While) -> list:
        body, orelse = self.block(st.body), self.block(st.orelse)
        always = isinstance(st.test, ast.Constant) and bool(st.test.value)
        pre = self.calls(st.test)
        s = Step("loop", st) if always else Step("cond", st, test=st.test, again=True)
        s.at, s.end = st.lineno, st.test.end_lineno or st.lineno
        if always:
            s.d["always"] = True
        s.kids = [("each" if always else "yes", [*body]), ("done" if always else "no", orelse)]
        if always and not any(isinstance(x, (Step, Exit, tuple)) for x in body):
            return []
        s.d["test_calls"] = bool(pre)
        return [*pre, s]

    def match(self, st: ast.Match) -> list:
        chain: list = []
        for c in reversed(st.cases):
            body = self.block(c.body)
            rest = isinstance(c.pattern, ast.MatchAs) and c.pattern.pattern is None and c.guard is None
            if rest:
                chain = body
                continue
            s = Step("cond", c.pattern, case=[un(st.subject), un(c.pattern), un(c.guard) if c.guard else ""], names=names(st.subject) | names(c.guard))
            s.kids = [("yes", body), ("no", chain)]
            s.d["pat"] = c.pattern
            chain = [s] if shown(body) or shown(chain) else []
            if not chain:
                self.hidden.append(st.lineno)
        return chain

    def try_(self, st: Any) -> list:
        body = self.block(st.body)
        hs = [(h, h.type, self.block(h.body), h) for h in st.handlers]
        orelse = [] if body and isinstance(body[-1], Exit) else self.block(st.orelse)
        final = self.block(st.finalbody)
        if not any(isinstance(x, (Step, Exit, tuple)) for x in [*body, *orelse, *final]) and not any(shown(h[2]) for h in hs):
            return [*body, *orelse, *final]
        return [("try", body, hs, orelse, final, st)]

    # ---- expressions -> the model calls in them, in the order Python evaluates them
    def calls(self, e: ast.AST | None, target: ast.expr | None = None) -> list:
        if e is None or isinstance(e, SCOPE):
            if isinstance(e, ast.Lambda) and any(isinstance(x, ast.Call) and self.kind(x)[0] in MODEL for x in ast.walk(e.body)):
                return [Step("unk", e, fn=short(un(e), 70), why="언제 실행되는지")]
            return []
        if isinstance(e, ast.IfExp):
            a, b = self.calls(e.body, target), self.calls(e.orelse, target)
            return [*self.calls(e.test), *(self.cond(e, e.test, a, b, pre=False) if a or b else [])]
        if isinstance(e, ast.BoolOp):
            out = self.calls(e.values[0], target)
            for i, v in enumerate(e.values[1:], 1):
                for s in self.calls(v, target):
                    if isinstance(s, Step):
                        s.d["only"] = [[un(ast.BoolOp(e.op, e.values[:i])) if i > 1 else un(e.values[0]), isinstance(e.op, ast.And)], *s.d.get("only", [])]
                    out.append(s)
            return out
        if isinstance(e, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            g = e.generators
            out = self.calls(g[0].iter)
            inner = [x for i, y in enumerate(g) for x in [*(self.calls(y.iter) if i else []), *[z for t in y.ifs for z in self.calls(t)]]]
            inner += [x for p in ([e.key, e.value] if isinstance(e, ast.DictComp) else [e.elt]) for x in self.calls(p, target)]
            for s in inner:
                if isinstance(s, Step):
                    s.d.setdefault("each", ", ".join(f"{un(y.target)} in {un(y.iter)}" for y in g))
            return [*out, *inner]
        if isinstance(e, ast.Call):
            out = self.calls(e.func.value) if isinstance(e.func, ast.Attribute) else self.calls(e.func) if not isinstance(e.func, ast.Name) else []
            gather = last(e.func) in ("gather", "wait", "as_completed", "TaskGroup")
            later = last(e.func) in ("create_task", "ensure_future", "submit", "run_in_executor")
            for a in [*e.args, *[k.value for k in e.keywords]]:
                got = self.calls(a.value if isinstance(a, ast.Starred) else a, target if gather else None)
                for s in got:
                    if isinstance(s, Step):
                        if gather:
                            s.d["together"] = True
                        elif later:
                            s.d["later"] = True
                out += got
            k, info = self.kind(e)
            if k == "call":
                info["has"] = [x for x in info["has"] if x in (*MODEL, "unk")]
                if not set(info["has"]) & set(MODEL):  # it runs what it is given, and this call does not show what that is
                    k, info = ("unk", {"fn": info["fn"], "to": info["to"], "why": "안에서 모델을 호출하는지"}) if "unk" in info["has"] else (None, {})
            if k and k != "out":
                info.pop("has", None) if k == "unk" else None
                out.append(Step(k, e, target=target, **info))
            elif k is None and self._blind(e):
                out.append(Blind(short(un(e), 110), e.lineno))
            return out
        return [x for c in ast.iter_child_nodes(e) if isinstance(c, (ast.expr, ast.keyword)) for x in self.calls(c.value if isinstance(c, ast.keyword) else c, target)]

    # ---- linking: where every arm goes
    def link(self, items: list, k: Any, ctx: dict) -> Any:
        """The place the code reaches when it starts at the top of ``items``; ``k`` is what follows them."""
        for x in reversed(items):
            if isinstance(x, (Put, Blind)):
                continue
            if isinstance(x, Exit):
                k = self._leave(x, ctx)
            elif isinstance(x, tuple):
                k = self._link_try(x, k, ctx)
            elif x.kind == "loop" or x.d.get("again"):
                back = Back(x)
                body = self.link(x.kids[0][1], back, {**ctx, "break": k, "continue": back})
                done = self.link(x.kids[1][1], k, ctx) if not x.d.get("always") else None
                x.links = [["each" if x.kind == "loop" else "yes", body, x.kids[0][1]]]
                if done is not None:
                    x.links.append(["done" if x.kind == "loop" else "no", done, x.kids[1][1]])
                k = x
            elif x.kind == "cond":
                x.links = [[w, self.link(b, k, ctx), b] for w, b in x.kids]
                k = x
            else:
                x.links = [["next", k, []]]
                x.d["fail"] = ctx.get("catch", [])
                k = x
        return k

    def _leave(self, x: Exit, ctx: dict) -> Any:
        if x.how in ("break", "continue") and x.how in ctx:
            return ctx[x.how]
        if x.how == "raise":
            t = x.value.func if isinstance(x.value, ast.Call) and not never(self, x.value) else x.value
            again = ctx.get("handling") if x.value is None else None  # a bare raise: what this except caught
            for types, target, line in ctx.get("catch", []):
                got = [self._catches(types, y) for y in again] if again else [self._catches(types, t)]
                if all(got):
                    return target
                if any(g is not False for g in got) or again and any(self._catches([y], z) is not False for y in types for z in again) or again and any(self._catches(again, y) is not False for y in types):
                    return Exit("raise", x.value, x.line, f"{line}번 줄의 except 가 받을 수 있음")
        if ctx.get("final") and x.how != "end":
            return Exit(x.how, x.value, x.line, (x.note + " · " if x.note else "") + f"끝나기 전에 finally({ctx['final']}번 줄) 실행")
        return x

    def _catches(self, types: list, t: Any) -> bool | None:
        """Does ``except types`` take a raised ``t``? None: the code does not say."""
        if not types:
            return True
        known, want = True, set()
        for y in types:
            y = y.value if isinstance(y, ast.Starred) else y
            got = self.literal(y) if isinstance(y, (ast.Name, ast.Attribute)) else None
            if got and isinstance(got[1], ast.Tuple):
                more = got[0]._catches(got[1].elts, t)
                if more:
                    return True
                known = known and more is False
            elif got or not isinstance(y, (ast.Name, ast.Attribute)):
                known = False
            else:
                want.add(last(y))
                v = self.look(y.id) if isinstance(y, ast.Name) else self.S.value(self.f, y)
                known = known and (isinstance(v, Ref) or isinstance(v, tuple) and v[0] == "lib" or v is None and hasattr(builtins, last(y)))
        if want & {"Exception", "BaseException"}:
            return True
        if not isinstance(t, (ast.Name, ast.Attribute)):
            return None
        c, b = self.S.cls_of(self.f, t), getattr(builtins, last(t), None)
        if isinstance(t, ast.Name) and t.id in self.asg or not c and not isinstance(b, type):
            return True if last(t) in want else None
        mro = {x.__name__ for x in b.__mro__} if isinstance(b, type) and not c else set()
        whole = True
        for k in [c, *self.S.bases(c)] if c else []:
            mro.add(k.node.name)
            for y in k.node.bases:
                z = getattr(builtins, last(y), None)
                mro |= {q.__name__ for q in z.__mro__} if isinstance(z, type) else {last(y)}
                whole = whole and (isinstance(z, type) or self.S.cls_of(k.file, y) is not None)
        return True if want & mro else False if known and whole else None

    def _link_try(self, x: tuple, k: Any, ctx: dict) -> Any:
        _, body, hs, orelse, final, st = x
        after = self.link(final, k, ctx)
        c2 = {**ctx, "final": st.finalbody[0].lineno} if getattr(st, "finalbody", None) else dict(ctx)
        if any(isinstance(y, (Step, tuple)) for y in final):
            for w in ("break", "continue"):
                if w in ctx:
                    c2[w] = Exit(w, None, st.lineno, f"그 전에 finally({c2['final']}번 줄) 실행")
        catch = []
        for _, typ, items, node in hs:
            types = [] if typ is None else list(typ.elts) if isinstance(typ, ast.Tuple) else [typ]
            catch.append((types, self.link(items, after, {**c2, "handling": types}), getattr(node, "lineno", 0)))
        self._catch[id(x)] = catch
        out = self.link(orelse, after, c2)
        return self.link(body, out, {**c2, "catch": [*catch, *ctx.get("catch", [])]})

    def _reach(self, t: Any, seen: set) -> None:
        todo = [t]
        while todo:
            t = todo.pop()
            t = t.step if isinstance(t, Back) else t
            if isinstance(t, Step) and t not in seen:
                seen.add(t)
                todo += [x[1] for x in t.links] + [c[1] for c in t.d.get("fail") or []]

    def _number(self, items: list, seen: set, prefix: str, depth: int, arm: str, up: Step | None) -> None:
        """1, 2, 2.1 … in source order. An arm that ends leaves the other one at the same level."""
        n = [0]

        def put(xs: list, arm: str) -> None:
            for x in xs:
                if isinstance(x, tuple):
                    self._try_rows(x, seen, put, arm)
                    continue
                if not isinstance(x, Step) or x not in seen:
                    continue
                n[0] += 1
                x.no, x.depth, x.arm, x.up = f"{prefix}{n[0]}", depth, arm, up
                self.steps.append(x)
                if not x.kids:
                    continue
                (a, yes), (b, no) = x.kids
                self._number(yes, seen, x.no + ".", depth + 1, a, x)
                steps = [y for y in no if isinstance(y, (Step, tuple))]
                flat = b == "done" or ends(yes) or len(steps) == 1 and isinstance(steps[0], Step) and not any(isinstance(y, Put) for y in no)
                if flat:
                    put(no, arm)
                else:
                    k = len([y for y in self.steps if y.up is x])
                    self._offset(no, seen, x, k, depth, b)

        put(items, arm)

    def _offset(self, items: list, seen: set, x: Step, k: int, depth: int, arm: str) -> None:
        """The "no" arm's steps, numbered after the "yes" arm's."""
        a = len(self.steps)
        self._number(items, seen, x.no + ".", depth + 1, arm, x)
        for s in self.steps[a:]:
            rest = s.no[len(x.no) + 1 :].split(".")
            s.no = ".".join([x.no, str(int(rest[0]) + k), *rest[1:]])

    def _try_rows(self, x: tuple, seen: set, put: Any, arm: str) -> None:
        """The body, then one row for each except that is not told on a model call's "호출 실패" line."""
        _, body, hs, orelse, final, st = x
        put(body, arm)
        put(orelse, arm)
        models = [y for y in flat_steps(body) if y.kind in (*MODEL, "call", "unk") and y in seen]
        for (h, typ, items, node), (types, target, line) in zip(hs, self._catch.get(id(x), [])):
            holds = any(isinstance(y, (Step, tuple)) for y in items)
            if h is None or models and not holds:
                continue
            if not shown(items):
                self.hidden.append(node.lineno)
                continue
            s = Step("error", node, types=[un(t) for t in types], body=[st.body[0].lineno, st.body[-1].end_lineno], what=short(un(st.body[0]), 90) if len(st.body) == 1 else "")
            s.end = node.type.end_lineno if node.type is not None else node.lineno
            s.links = [["caught", target, items]]
            s.kids = [("caught", items), ("no", [])]
            seen.add(s)
            put([s], arm)
        put(final, arm)

    def _last(self, items: list, end: Exit) -> Exit:
        for x in reversed(items):
            if isinstance(x, Exit):
                return x
            if isinstance(x, tuple):
                got = self._last([*x[1], *x[3], *x[4]], end)
                return got
            if isinstance(x, Step):
                return end
        return end

    # ---- words
    def val(self, e: ast.expr | None, n: int = 90) -> str:
        e = bare(e)
        if isinstance(e, ast.Constant) and isinstance(e.value, str):
            return short(json.dumps(e.value, ensure_ascii=False), n)
        return short(un(e), n)

    def is_bool(self, e: ast.expr | None, d: int = 0) -> bool:
        e = bare(e)
        if isinstance(e, ast.Constant):
            return isinstance(e.value, bool)
        if isinstance(e, ast.Compare) or isinstance(e, ast.UnaryOp) and isinstance(e.op, ast.Not):
            return True
        if isinstance(e, ast.BoolOp):
            return all(self.is_bool(v, d) for v in e.values)
        if isinstance(e, ast.Call):
            if un(e.func) in ("bool", "isinstance", "any", "all", "hasattr", "callable", "issubclass") and self.look(un(e.func)) is None:
                return True
            if isinstance(e.func, ast.Attribute) and e.func.attr in ("startswith", "endswith", "isdigit", "isalpha", "isspace"):
                return True
            r = self.callee(e)
            return bool(r and r.node.returns is not None and un(r.node.returns) == "bool")
        if isinstance(e, ast.Name) and d < 4:
            v = self.look(e.id)
            if isinstance(v, tuple) and v[0] == "param":
                return un(v[1]) == "bool"
            if isinstance(v, tuple) and v[0] == "local":
                return v[2].is_bool(v[1], d + 1)
            return bool(self.asg.get(e.id)) and all(x is not None and self.is_bool(x, d + 1) for _, x in self.asg[e.id]) and e.id not in self.params
        if isinstance(e, ast.Attribute) and (c := self.type_of(e.value)):
            for k in [c, *self.S.bases(c)]:
                for n in k.node.body:
                    if isinstance(n, ast.AnnAssign) and getattr(n.target, "id", None) == e.attr:
                        return un(n.annotation) == "bool"
        return False

    def said(self, e: ast.expr) -> list:
        """A value as [["c", code] | ["v", its value, the name in the code, where it can change]]."""
        v = self.const(e)
        if isinstance(e, ast.Constant) or v is None or isinstance(v[0], bool):
            return [["c", self.val(e, 120)]]
        return [["v", short(json.dumps(v[0], ensure_ascii=False) if isinstance(v[0], str) else str(v[0]), 80), un(e), v[1]]]

    def say(self, t: ast.expr, top: bool = True) -> Any:
        """A condition by its operators only: a list of parts, ``{"all" | "any": [...]}``, or None (show the code)."""
        neg = isinstance(t, ast.UnaryOp) and isinstance(t.op, ast.Not)
        x = bare(t.operand) if neg else bare(t)  # type: ignore[union-attr]
        rx = self.regex(x)
        if rx:
            w = MATCH[rx["how"]]
            tail = (" 없음" if neg else " 있음") if w.endswith("부분") else ("하지 않음" if neg else "")
            return [["c", short(rx["subject"], 120)], ["t", w + tail]]
        if isinstance(x, (ast.Name, ast.Attribute, ast.Subscript)) or isinstance(x, ast.Call) and isinstance(x.func, ast.Attribute) and x.func.attr == "get":
            if self.is_bool(x):
                return [["c", un(x)], ["t", "= False" if neg else "= True"]]
            return [["c", un(x)], ["t", "비어 있거나 없음" if neg else "값 있음", "None, 빈 값, 0, False 는 모두 없음으로 봅니다"]]
        if neg:
            return None
        if isinstance(x, ast.Compare) and len(x.ops) == 1:
            o, a, b = type(x.ops[0]), x.left, x.comparators[0]
            if o in (ast.Is, ast.IsNot) and isinstance(b, ast.Constant):
                return [["c", un(a)], ["t", ("= " if o is ast.Is else "≠ ") + str(b.value)]]
            if o in FLIP and self.const(a) and not self.const(b):
                a, b, o = b, a, FLIP[o]
            if o in (ast.Eq, ast.NotEq):
                return [["c", un(a)], ["t", CMP[o]], *self.said(b)]
            if o in CMP:
                return [["c", un(a)], *self.said(b), ["t", CMP[o]]]
            if o in (ast.In, ast.NotIn):
                yes = o is ast.In
                vs = self.items(b)
                if vs is None and isinstance(got := (self.literal(b) or (None, None))[1], ast.Set):
                    c = [self.const(y) for y in got.elts]
                    vs = [y[0] for y in c if y] if all(c) else None
                if vs is not None and len(vs) <= 12:
                    lst = ", ".join(json.dumps(v, ensure_ascii=False) if isinstance(v, str) else str(v) for v in vs)
                    return [["c", un(a)], ["t", "다음 중 하나:" if yes else "다음에 없음:"], ["v", short(lst, 160), "" if isinstance(b, (ast.List, ast.Tuple, ast.Set)) else un(b), ""]]
                return [["c", un(b)], ["t", "안에"], *self.said(a), ["t", "있음" if yes else "없음"]]
        if isinstance(x, ast.BoolOp) and top:
            return {"all" if isinstance(x.op, ast.And) else "any": [self.say(v, False) or [["c", un(v)]] for v in x.values]}
        if isinstance(x, ast.Call) and un(x.func) == "isinstance" and len(x.args) == 2:
            return [["c", un(x.args[0])], ["t", "타입이"], ["c", un(x.args[1])]]
        return None

    def result(self, e: ast.expr | None) -> list:
        """What is returned: [[key or "", the value, "s" when the code writes it out]]."""
        e = bare(e)
        one = lambda k, v: [k, short(v.value, 120) if isinstance(v, ast.Constant) and isinstance(v.value, str) else self.val(v, 120), "s" if isinstance(v, ast.Constant) else "c"]  # noqa: E731
        if isinstance(e, ast.Dict) and e.keys:
            return [one(str(k.value) if isinstance(k, ast.Constant) else un(k) if k else "**", v) for k, v in zip(e.keys, e.values)]
        if isinstance(e, ast.Call) and last(e.func) == "Command" and e.keywords:
            out = []
            for k in e.keywords:
                out += [["goto", *one("", k.value)[1:]]] if k.arg == "goto" else [one(f"{q.value}" if isinstance(q, ast.Constant) else un(q) if q else "**", v) for q, v in zip(k.value.keys, k.value.values)] if k.arg == "update" and isinstance(k.value, ast.Dict) else [one(k.arg or "**", k.value)]
            return out
        return [one("", e if e is not None else ast.Constant(None))]

    def refs(self, *es: Any) -> list[dict]:
        """Project functions with decisions of their own that a value comes from: ``fee = change_fee(…)``."""
        out, done = [], set()
        for e in es:
            for x in ast.walk(e) if isinstance(e, ast.AST) else ():
                src, var = x, ""
                if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Load):
                    v = self.look(x.id)
                    if not (isinstance(v, tuple) and v[0] == "local" and v[2] is self):
                        continue
                    src, var = bare(v[1]), x.id
                if isinstance(src, ast.Call) and (r := self.callee(src)) and r.node is not self.n and (r.file, r.node.lineno) not in done:
                    n = self.S.fn(r).count()
                    if n:
                        done.add((r.file, r.node.lineno))
                        out.append({"var": var, "fn": r.node.name, "code": self.val(src, 120), "file": r.file, "line": r.node.lineno, "n": n, **({"poly": True} if r.poly else {})})
        return out

    def count(self) -> int:
        if not self._built and getattr(self, "_busy", False):
            return 0
        self._busy = True
        try:
            return sum(s.kind != "loop" for s in self.build().steps)
        finally:
            self._busy = False


OPS = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/", ast.BitOr: "|", ast.BitAnd: "&", ast.FloorDiv: "//", ast.Mod: "%", ast.Pow: "**", ast.BitXor: "^", ast.LShift: "<<", ast.RShift: ">>", ast.MatMult: "@"}


def root(t: ast.AST) -> str | None:
    while isinstance(t, (ast.Subscript, ast.Attribute, ast.Starred)):
        t = t.value
    return t.id if isinstance(t, ast.Name) else next((r for x in t.elts if (r := root(x))), None) if isinstance(t, (ast.Tuple, ast.List)) else None


def shown(items: list) -> bool:
    """Something here changes the result or the order."""
    return any(isinstance(x, (Step, Exit, Put, tuple)) for x in items)


def ends(items: list) -> bool:
    """Every way through these items leaves them for good."""
    for x in items:
        if isinstance(x, Exit):
            return True
        if isinstance(x, Step) and x.kind == "cond" and not x.d.get("again") and all(ends(b) for _, b in x.kids):
            return True
        if isinstance(x, Step) and x.d.get("always") and not any(isinstance(y, Exit) and y.how == "break" for y in deep(x.kids[0][1])):
            return True
        if isinstance(x, tuple) and (ends(x[4]) or (ends(x[1]) or ends(x[3])) and all(ends(h[2]) for h in x[2])):
            return True
    return False


def deep(items: list) -> Iterator[Any]:
    for x in items:
        yield x
        if isinstance(x, Step):
            for _, b in x.kids:
                yield from deep(b)
        elif isinstance(x, tuple):
            for b in (x[1], x[3], x[4], *[h[2] for h in x[2]]):
                yield from deep(b)


def flat_steps(items: list) -> list[Step]:
    return [x for x in deep(items) if isinstance(x, Step)]


def never(F: Fn, c: ast.Call) -> bool:
    """A call that does not come back: ``sys.exit()``, or a project function that only raises."""
    if un(c.func) in ("sys.exit", "os._exit", "exit", "quit"):
        return True
    r = F.callee(c)
    return bool(r and isinstance(r.node.body[-1], ast.Raise) and not any(isinstance(x, (ast.Return, ast.Yield, ast.YieldFrom)) for x in own(r.node)))


def lib_kind(mod: str, name: str, args: ast.Call | None = None) -> str | None:
    """What an object from an installed library is, by the library's own names."""
    top = mod.split(".")[0]
    if top in analyzer.HTTP_MODULES:
        return "http"
    if top == "langgraph":
        return "graph" if name in ("create_react_agent", "CompiledStateGraph", "CompiledGraph", "Pregel") else "tool" if name in ("ToolNode", "get_stream_writer", "StreamWriter", "interrupt") else None
    if top == "transformers" and name == "pipeline":
        task = args.args[0] if args and args.args else next((k.value for k in args.keywords if k.arg == "task"), None) if args else None
        t = task.value if isinstance(task, ast.Constant) else ""
        return "classifier" if "classification" in str(t) else None
    if top == "sklearn":
        return "classifier" if name.endswith(("Classifier", "Regression", "SVC", "NB")) else None
    if top in ("openai", "anthropic", "mistralai", "cohere", "groq") and name[:1].isupper():
        return "sdk"
    if mod.startswith("google.genai") or mod == "google" and name == "genai":
        return "sdk"
    if not top.startswith("langchain"):
        return None
    if name in ("init_chat_model", "BaseChatModel", "BaseLanguageModel", "BaseLLM", "LanguageModelLike"):
        return "llm"
    if "Prompt" in name or "MessagesPlaceholder" in name:
        return "prompt"
    if name in ("create_agent", "AgentExecutor", "create_tool_calling_agent", "create_openai_tools_agent", "create_react_agent"):
        return "graph"
    if "Embeddings" in name or name.endswith(("Message", "Parser", "Store", "Loader", "Splitter", "Retriever")):
        return "tool"
    if name.startswith("Chat") or name.endswith(("LLM", "OpenAI", "ChatOpenAI", "ChatModel")) or ".llms" in mod or ".chat_models" in mod and name[:1].isupper():
        return "llm"
    return "tool" if ".tools" in mod or name.endswith(("Tool", "SearchResults")) else None


# --------------------------------------------------------------------------- the answer for the screen
def view(F: Fn) -> dict:
    """One function as JSON: ``steps`` (in order), ``fall`` (where it ends when no step ended it), ``hidden`` lines."""
    F.build()
    v = Said(F)
    steps = [v.step(s) for s in F.steps if s not in v.folded]
    unk = [s["line"] for s in steps if s["kind"] == "unk"]
    deco = [un(d) for d in F.n.decorator_list if last(d.func if isinstance(d, ast.Call) else d) not in PLAIN_DECO]
    out = {"fn": F.n.name, "cls": F.cls.name if F.cls else "", "file": F.f, "line": F.n.lineno, "end": F.n.end_lineno, "doc": (ast.get_docstring(F.n) or "").split("\n")[0],
           "n": sum(s["kind"] != "loop" for s in steps), "steps": steps, "fall": v.exit(F.fall), "hidden": F.hidden, "asks": F.asks, "blind": F.blind, "unknown": unk, "deco": deco,
           "gen": any(isinstance(x, (ast.Yield, ast.YieldFrom)) for x in own(F.n))}  # fmt: skip
    return redact.scrub(out)


class Said:
    """The steps of a built function as data."""

    def __init__(self, F: Fn) -> None:
        self.F = F
        self.tries = [x for x in deep(F.items_) if isinstance(x, tuple)]
        self.folded: dict[Step, Step] = {}  # a threshold told on its decision model's step
        self.by = {}  # variable -> the model step that made it
        for i, s in enumerate(F.steps):
            t = s.d.get("target")
            if s.kind in ("decision", "llm", "call") and isinstance(t, ast.Name) and len(F.asg.get(t.id, [])) == 1:
                self.by[t.id] = s
            nx = F.steps[i + 1] if i + 1 < len(F.steps) else None
            if s.kind == "decision" and nx is not None and (g := self.gate(s, nx)):
                self.folded[nx] = s
                s.d["gate"] = g
        n = 0
        self.no = {}
        for s in F.steps:  # numbers without the folded rows
            self.no[s] = s.no
        if self.folded:
            seq: dict[str, int] = {}
            for s in F.steps:
                if s in self.folded:
                    continue
                pre = self.no_of_up(s)
                seq[pre] = n = seq.get(pre, 0) + 1
                self.no[s] = f"{pre}.{n}" if pre else str(n)

    def no_of_up(self, s: Step) -> str:
        return self.no[s.up] if s.up is not None else ""

    def gate(self, s: Step, nx: Step) -> dict | None:
        """``if picked.score >= 0.8`` right after the model, its arms without steps of their own."""
        t = nx.d.get("test")
        v = s.d.get("target")
        if nx.kind != "cond" or nx.d.get("again") or s.links[0][1] is not nx or not isinstance(v, ast.Name) or not isinstance(t, ast.Compare) or len(t.ops) != 1 or type(t.ops[0]) not in FLIP or isinstance(t.ops[0], (ast.Eq, ast.NotEq)):
            return None
        a, b, o = t.left, t.comparators[0], type(t.ops[0])
        if self.F.const(a):
            a, b, o = b, a, FLIP[o]
        c = self.F.const(b)
        if not c or not isinstance(a, (ast.Attribute, ast.Subscript)) or root(a) != v.id or any(isinstance(x, (Step, tuple)) for x in nx.kids[0][1]) or nx.arm != s.arm or nx.up is not s.up:
            return None
        return {"ask": un(t), "of": un(a), "value": str(c[0]), "name": "" if isinstance(b, ast.Constant) else un(b), "env": c[1], "op": CMP[o], "not": AGAINST[CMP[o]], "line": nx.at, "code": [nx.at, nx.end], "links": nx.links}

    # ---- targets
    def exit(self, x: Exit) -> dict:
        d: dict = {"how": x.how, "line": x.line}
        if x.how == "return":
            d["v"] = self.F.result(x.value)
            if r := self.F.refs(x.value):
                d["refs"] = r
            if (b := root(bare(x.value))) in self.by if x.value is not None else False:
                d["by"] = self.no[self.by[b]]  # type: ignore[index]
            for i, (_, t, k) in enumerate(d["v"]):
                e = bare(x.value)
                vals = e.values if isinstance(e, ast.Dict) else [e]
                if k == "c" and i < len(vals) and (q := root(vals[i])) in self.by and isinstance(vals[i], (ast.Name, ast.Attribute, ast.Subscript)):
                    d["v"][i].append(self.no[self.by[q]])  # type: ignore[index]
        elif x.how == "raise":
            d["v"] = [["", self.F.val(x.value, 120) if x.value is not None else "받은 오류 그대로", "c"]]
        if x.note:
            d["note"] = x.note
        return d

    def go(self, t: Any) -> dict:
        if isinstance(t, Back):
            return {"back": self.no[t.step]}
        if isinstance(t, Step):
            return {"to": self.no[self.folded.get(t, t)]} if t in self.no else {"exit": {"how": "?", "line": t.at}}
        return {"exit": self.exit(t)}

    def out(self, w: str, t: Any, items: list) -> dict:
        puts = []
        for x in items:
            if isinstance(x, Put):
                puts.append(x)
            elif isinstance(x, (Step, tuple, Exit)):
                break
        d = {"w": w, **self.go(t)}
        if puts:
            d["set"] = [[short(p.text, 120), p.line] for p in puts[:4]]
            d["more"] = max(0, len(puts) - 4)
            if r := self.F.refs(*[p.value for p in puts]):
                d["refs"] = r
        if not (items and ends(items)) and not any(isinstance(x, (Step, tuple)) for x in items):
            d["thru"] = True  # it goes on to whatever follows
        return d

    # ---- one step
    def step(self, s: Step) -> dict:
        F, d = self.F, s.d
        st = {"no": self.no[s], "depth": s.depth, "arm": s.arm, "up": self.no_of_up(s), "kind": s.kind, "line": s.at, "code": [min(s.at, getattr(s.node, "lineno", s.at)), s.end], "note": F.note(s.node) or (F.note(ast.Pass(lineno=s.at)) if s.at != getattr(s.node, "lineno", s.at) else "")}  # fmt: skip
        words = {"yes": "예", "no": "아니요", "each": "항목마다" if not d.get("always") else "반복", "done": "끝나면", "next": "다음", "caught": "오류가 나면"}
        if s.kind == "cond":
            self._cond(s, st, words)
        elif s.kind == "loop":
            st["ask"] = "계속 반복" if d.get("always") else d["over"]
            st["each"] = "" if d.get("always") else d["each"]
        elif s.kind == "error":
            st["ask"], st["what"], st["span"] = ", ".join(d["types"]) or "모든 오류", d["what"], d["body"]
        else:
            self._call(s, st)
        st["outs"] = [self.out(words[w], t, items) for w, t, items in s.links] if s.kind not in ("decision",) or "gate" not in d else []
        if s.kind in (*MODEL, "call", "unk"):
            if g := d.get("gate"):
                (_, a, ai), (_, b, bi) = g.pop("links") if "links" in g else d["_l"]
                d["_l"] = ((None, a, ai), (None, b, bi))
                st["gate"] = {k: v for k, v in g.items() if k != "links"}
                st["outs"] = [self.out(f"{g['value']} {g['op']}", a, ai), self.out(f"{g['value']} {g['not']}", b, bi)]
            else:
                st["outs"][0]["w"] = "호출 후"
            self._fail(s, st)
        return st

    def _fail(self, s: Step, st: dict) -> None:
        caught = False
        for types, target, line in s.d.get("fail") or []:
            names_ = [un(t) for t in types]
            items = next((h[2] for x in self.tries for h, c in zip(x[2], self.F._catch.get(id(x), [])) if c[2] == line and c[1] is target), [])
            o = self.out("호출 실패", target, items)
            o["err"], o["errline"] = ", ".join(names_), line
            st["outs"].append(o)
            if not types or {last(t) for t in types} & {"Exception", "BaseException"}:
                caught = True
                break
        if not caught:
            st["outs"].append({"w": "호출 실패" if not s.d.get("fail") else "그 밖의 오류", "none": True})

    def _cond(self, s: Step, st: dict, words: dict) -> None:
        F, d = self.F, s.d
        if "case" in d:
            subj, pat, guard = d["case"]
            st["ask"] = f"{subj} = {pat}" + (f" if {guard}" if guard else "")
            st["say"] = [["c", subj], ["t", "="], ["c", pat], *([["t", "그리고"], ["c", guard]] if guard else [])]
            return
        t = d["test"]
        st["ask"], st["say"] = un(t), F.say(t)
        if d.get("again"):
            st["again"] = True
            words["yes"], words["no"] = "예, 반복", "아니요"
        rxs, seen = [], set()
        for x in ast.walk(t):
            if isinstance(x, (ast.Call, ast.Name)) and (r := F.regex(x)):
                k = (r["name"], r["pattern"], r["subject"])
                if k not in seen:
                    seen.add(k)
                    rxs.append(rx_view(r))
        if rxs:
            st["kind"], st["regex"] = "regex", rxs
            neg = isinstance(t, ast.UnaryOp) and isinstance(t.op, ast.Not)
            if len(rxs) == 1 and F.regex(t.operand if neg else t):  # type: ignore[attr-defined]
                words["yes"], words["no"] = ("불일치", "일치") if neg else ("일치", "불일치")
        ns = [x for x in ast.walk(t) if isinstance(x, ast.Name)]
        made = []
        for n in dict.fromkeys(x.id for x in ns):
            v = F.look(n)
            if n in self.by:
                made.append([n, "", self.no[self.by[n]], 0])
            elif isinstance(v, tuple) and v[0] == "local" and v[2] is F and not F.regex(v[1]):
                made.append([n, F.val(v[1], 120), "", F.asg[n][0][0].lineno])
        if made:
            st["from"] = made[:4]
        if r := F.refs(t):
            st["refs"] = r

    def _call(self, s: Step, st: dict) -> None:
        F, d, c = self.F, s.d, s.node
        st["fn"] = d["fn"]
        for k in ("why", "only", "each", "together", "later", "has"):
            if d.get(k):
                st[k] = d[k]
        if s.kind == "call" or s.kind == "unk" and d.get("to"):
            if r := d.get("to"):
                st["to"] = {"fn": r.node.name, "file": r.file, "line": r.node.lineno, "n": F.S.fn(r).count(), **({"poly": True} if r.poly else {})}
        if s.kind == "unk":
            return
        st["input"] = [[k, F.val(a, 160)] for k, a in [*[("", a) for a in c.args], *[(k.arg or "**", k.value) for k in c.keywords]]][:6]
        if s.kind == "decision":
            kw = {k.arg: k.value for k in c.keywords}
            lab = next((kw[k] for k in ("choices", "labels", "options", "criteria", "candidates", "classes", "candidate_labels") if k in kw), c.args[1] if len(c.args) > 1 else None)
            st["choices"] = self.choices(lab)
        if s.kind == "llm" and isinstance(c.func, ast.Attribute) and (o := self.form(c.func.value)):
            st["form"] = o

    def choices(self, e: ast.expr | None) -> dict | None:
        got = self.F.literal(e) if e is not None else None
        if not got:
            return {"name": un(e), "items": None} if e is not None else None
        G, v = got
        rows = None
        if isinstance(v, ast.Dict) and v.keys and all(k is not None for k in v.keys):
            ks = [G.const(k) for k in v.keys]
            if all(ks):
                rows = [[str(k[0]), str(x[0]) if (x := G.const(q)) else un(q)] for k, q in zip(ks, v.values) if k]
        elif isinstance(v, (ast.List, ast.Tuple)):
            ks = [G.const(k) for k in v.elts]
            if ks and all(k and isinstance(k[0], str) for k in ks):
                rows = [[str(k[0]), ""] for k in ks if k]
        return {"name": un(e) if isinstance(e, (ast.Name, ast.Attribute)) else "", "items": rows, "file": G.f, "line": v.lineno}

    def form(self, e: ast.expr, d: int = 0) -> dict | None:
        """The class ``with_structured_output`` was given, with its fields when it is the project's."""
        F, e = self.F, bare(e)
        got = F.literal(e) if isinstance(e, (ast.Name, ast.Attribute)) else (F, e)
        if not got or d > 4:
            return None
        G, x = got
        while isinstance(x, ast.Call) and isinstance(x.func, ast.Attribute):
            if x.func.attr == "with_structured_output" and x.args:
                c = G.S.cls_of(G.f, x.args[0])
                fields = [[n.target.id, short(un(n.annotation), 100)] for n in c.node.body if isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name)] if c else []
                return {"name": un(x.args[0]), "fields": fields, **({"file": c.file, "line": c.node.lineno} if c else {})}
            x = x.func.value
        if isinstance(x, ast.BinOp):
            for y in (x.left, x.right):
                if isinstance(y, ast.Call) and "with_structured_output" in un(y):
                    return self.form(y, d + 1)
        return None


def rx_view(r: dict) -> dict:
    one = lambda x: {"pattern": x["pattern"], "flags": x.get("flags", ""), "parts": regex_read.read(x["pattern"], x["bits"]) if x["pattern"] is not None and x.get("bits") is not None else None}  # noqa: E731
    d = {"name": r["name"], "how": r["how"], "subject": r["subject"], "file": r["file"], "line": r["line"]}
    return {**d, "many": [{**one(x), "line": x["line"]} for x in r["many"]], "pattern": None} if "many" in r else {**d, **one(r)}


def map_events(model: dict | None) -> dict:
    """What the map recorded, by place: (file, line, name of what is called) -> kinds. A helper that leads to
    a model call counts at the line that calls the helper."""
    out: dict[tuple, set] = {}
    for g in (model or {}).get("graphs", []):
        for n in g.get("nodes", []):
            for e in n.get("events", []):
                if e["kind"] not in ("llm", "decision", "subgraph", "tool"):
                    continue
                x = e.get("extra") or {}
                name = str(x.get("function") or "").rsplit(".", 1)[-1] or re.sub(r"\(.*", "", str(e.get("label") or "")).rsplit(".", 1)[-1]
                out.setdefault((e.get("file"), e.get("line"), name), set()).add(e["kind"])
                if e["kind"] != "tool":
                    for c in e.get("chain") or []:
                        if m := re.fullmatch(r"(?:.*\.)?(\w+) \((.+):(\d+)\)", c):
                            out.setdefault((m[2], int(m[3]), m[1]), set()).add(e["kind"])
    return out


# --------------------------------------------------------------------------- before / after
WORD = {"cond": "조건", "regex": "정규식", "decision": "Decision", "llm": "LLM", "graph": "하위 그래프", "call": "함수 호출", "error": "오류 처리", "unk": "확인 못한 호출", "loop": "반복"}
OPW = {"+": "추가", "-": "삭제", "~": "변경", "^": "순서 변경"}


def _end(o: dict) -> Any:
    x = o.get("exit") or {}
    return [x.get("how"), [v[:3] for v in x.get("v", [])], bool(x.get("note"))]


def _parts(s: dict) -> dict[str, Any]:
    """What a step says, field by field, without line and step numbers."""
    outs = []
    for o in s["outs"]:
        to = "none" if o.get("none") else "next" if o.get("thru") else "again" if "back" in o else "in" if "to" in o else _end(o)
        outs.append([o["w"], o.get("err", ""), [x[0] for x in o.get("set", [])], to])
    g = s.get("gate") or {}
    say = s.get("say")
    flat = [p for q in next(iter(say.values())) for p in q] if isinstance(say, dict) else say or []
    vals = [p[1] for p in flat if p[0] == "v"]
    return {
        "ask": s.get("ask") or s.get("fn"),
        "regex": [[r["pattern"], r.get("flags", ""), [m["pattern"] for m in r.get("many", [])]] for r in s.get("regex", [])],
        "value": [vals, g.get("value"), g.get("op")],
        "choices": (s.get("choices") or {}).get("items"),
        "form": [(s.get("form") or {}).get("name"), (s.get("form") or {}).get("fields")],
        "input": s.get("input"),
        "from": [x[1] for x in s.get("from", []) if x[1]],
        "when": [s.get("only"), s.get("each"), s.get("over")],
        "outs": outs,
    }  # fmt: skip


def _under(s: dict, by: dict) -> Any:
    out = []
    while s.get("up"):
        p = by[s["up"]]
        out.append([p["kind"], p.get("ask") or p.get("fn"), s["arm"]])
        s = p
    return out


def _canon(n: Any) -> str:
    """The function with its own names numbered: two that differ in local names only are equal."""
    n = ast.parse(ast.unparse(n)).body[0]
    n.name, n.decorator_list = "_", []  # type: ignore[attr-defined]
    own_ = {x.id for x in ast.walk(n) if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Store)}
    no: dict[str, str] = {}
    for x in ast.walk(n):
        if isinstance(x, ast.Name) and x.id in own_:
            x.id = no.setdefault(x.id, f"v{len(no)}")
    return ast.dump(n)


def pair(a: dict, b: dict, same: bool = False) -> list[dict]:
    """The steps of two views of a function as rows {op, a, b, what}: "=" kept, "+", "-", "~" changed, "^" moved."""
    x, y = a["steps"], b["steps"]
    pa, pb = [_parts(s) for s in x], [_parts(s) for s in y]
    ba, bb = {s["no"]: s for s in x}, {s["no"]: s for s in y}

    def row(i: int, j: int, op: str = "") -> dict:
        what = [k for k in pa[i] if pa[i][k] != pb[j][k] and not (same and k in ("ask", "from", "input", "outs", "when"))]
        if not same and _under(x[i], ba) != _under(y[j], bb):
            what.append("under")
        return {"op": op or ("~" if what else "="), "a": x[i], "b": y[j], "what": what, "ij": (i, j)}

    if same and len(x) == len(y):
        return [row(i, i) for i in range(len(x))]
    key = lambda s: (s["kind"], s.get("ask") or s.get("fn"), s.get("each"))  # noqa: E731
    rows, gone, new = [], [], []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, [key(s) for s in x], [key(s) for s in y], autojunk=False).get_opcodes():
        if op == "equal":
            rows += [row(i, j) for i, j in zip(range(i1, i2), range(j1, j2))]
        else:
            gone += range(i1, i2)
            new += range(j1, j2)
    for i in list(gone):  # the same step, now somewhere else in the order
        j = next((j for j in new if key(y[j]) == key(x[i])), None)
        if j is not None:
            rows.append(row(i, j, "^"))
            gone.remove(i)
            new.remove(j)
    near = []
    for i in gone:
        for j in new:
            k, m = x[i]["kind"], y[j]["kind"]
            if k == m or {k, m} == {"cond", "regex"}:
                t = difflib.SequenceMatcher(None, str(pa[i]["ask"]), str(pb[j]["ask"])).ratio()
                same_out = pa[i]["outs"] == pb[j]["outs"] and any(isinstance(o[3], list) or o[2] for o in pa[i]["outs"])
                between = not any(r["op"] in "=~" and (r["ij"][0] < i) != (r["ij"][1] < j) for r in rows)  # no kept step crossed
                if between and (t >= 0.7 or t >= 0.45 and same_out):
                    near.append((t + 0.2 * same_out, -abs(i - j), i, j))
    for _, _, i, j in sorted(near, reverse=True):
        if i in gone and j in new:
            rows.append(row(i, j, "~"))
            gone.remove(i)
            new.remove(j)
    rows += [{"op": "-", "a": x[i], "b": None, "what": [], "ij": (i, None)} for i in gone] + [{"op": "+", "a": None, "b": y[j], "what": [], "ij": (None, j)} for j in new]
    at = {r["ij"][0]: r["ij"][1] for r in rows if r["ij"][0] is not None and r["ij"][1] is not None and r["op"] != "^"}

    def place(r: dict) -> tuple:
        i, j = r["ij"]
        if j is not None:
            return (j, 1)
        before = [at[k] for k in at if k < i]  # a removed step: after the kept step it stood behind
        return (max(before) if before else -1, 2, i)

    rows.sort(key=place)
    return rows


def _results(v: dict) -> tuple[list[str], set[str], bool]:
    """The first value of each result, every value the code writes out in one, and whether these are all it can return."""
    out, every, whole, by = [], set(), True, {s["no"]: s for s in v["steps"]}
    for o in [*[o for s in v["steps"] for o in s["outs"]], {"exit": v["fall"]}]:
        x = o.get("exit") or {}
        if x.get("how") == "return":
            for i, q in enumerate(x["v"]):
                picks = (by.get(q[3], {}).get("choices") or {}).get("items") if len(q) > 3 else None
                said = [q[1]] if q[2] == "s" else [k for k, _ in picks] if picks else []
                every |= set(said)
                out += said if i == 0 else []
                whole = whole and bool(said)
    return list(dict.fromkeys(out)), every, whole and not v["gen"] and not v["deco"]


def told(rows: list[dict], fall: bool) -> str:
    """조건 추가 1 · 변경 2 (기준 5 → 3)"""
    count: dict[str, dict[str, int]] = {}
    for r in rows:
        if r["op"] != "=" and (r["b"] or r["a"])["kind"] != "loop":
            k = count.setdefault((r["b"] or r["a"])["kind"], {})
            k[r["op"]] = k.get(r["op"], 0) + 1
    out = []
    for k, w in WORD.items():
        if k in count:
            out.append(f"{w} " + " · ".join(f"{OPW[o]} {n}" for o in "+-~^" if (n := count[k].get(o))))
    vals = [(p["value"][0], q["value"][0], p["value"][1], q["value"][1]) for r in rows if r["op"] in "~^" and "value" in r["what"] for p, q in [(_parts(r["a"]), _parts(r["b"]))]]
    one = [(a[0], b[0]) for a, b, *_ in vals if len(a) == len(b) == 1 and a != b] + [(c, d) for *_, c, d in vals if c and d and c != d]
    t = " · ".join(out)
    if one:
        t += f" (기준 {one[0][0]} → {one[0][1]}{f' 외 {len(one) - 1}' if len(one) > 1 else ''})"
    return t or ("마지막 결과 변경" if fall else "반복 안에서 하는 일 변경" if any(r["op"] != "=" for r in rows) else "")


def _values(S: Src, f: str) -> dict[str, str]:
    """Fixed values of a file by name: module level, and the fields of its classes."""
    out = {}
    for n in S.tree(f).body:
        for x, pre in [(n, "")] + ([(y, n.name + ".") for y in n.body] if isinstance(n, ast.ClassDef) else []):
            ts = x.targets if isinstance(x, ast.Assign) else [x.target] if isinstance(x, ast.AnnAssign) and x.value is not None else []
            for t in ts:
                if isinstance(t, ast.Name):
                    out[pre + t.id] = ast.dump(x.value)  # type: ignore[attr-defined]
    return out


def compare(A: Src, B: Src, changed: list[tuple[str, str]], nodes: dict | None = None) -> list[dict]:
    """The functions whose decisions differ. ``changed``: (old path, new path) of the changed files;
    ``nodes``: (file, function name) -> node names of the new map."""
    nodes = nodes or {}
    old = {f: a for a, f in changed}
    moved_values: set[str] = set()
    for a, b in changed:
        x, y = _values(A, a) if a in A.set else {}, _values(B, b) if b in B.set else {}
        moved_values |= {k.rsplit(".", 1)[-1] for k in x.keys() | y.keys() if x.get(k) != y.get(k)}
    word = re.compile(r"\b(?:" + "|".join(map(re.escape, moved_values)) + r")\b") if moved_values else None
    if word:
        for f in B.files:
            if f not in old and f in A.set and word.search(B.text(f)):
                old[f] = f
    fa: dict[tuple, Ref] = {}
    fb: dict[tuple, Ref] = {}
    for f, a in old.items():
        if a in A.set:
            fa.update({(f, q): r for q, r in A.functions(a)})
        if f in B.set:
            fb.update({(f, q): r for q, r in B.functions(f)})
    for k in [k for k in fa if k not in fb]:  # the same function in another file, or under another name
        c = _canon(fa[k].node)
        j = next((j for j in fb if j not in fa and (j[1] == k[1] or _canon(fb[j].node) == c)), None)
        if j is not None:
            fa[j] = fa.pop(k)
    out = []
    for k in [*fb, *[k for k in fa if k not in fb]]:
        ra, rb = fa.get(k), fb.get(k)
        try:
            d = _one(A, B, ra, rb, word)
        except (RecursionError, ValueError, KeyError, AttributeError, TypeError, IndexError) as e:
            d = {"error": type(e).__name__, "rows": [], "sub": ""} if ra and rb and ast.dump(ra.node) != ast.dump(rb.node) else None
        if d:
            r = rb or ra
            out.append({"file": r.file, "fn": k[1], "line": r.node.lineno, "end": r.node.end_lineno, "what": "changed" if ra and rb else "new" if rb else "gone", "nodes": nodes.get((r.file, r.node.name), []), **d})  # type: ignore[union-attr]
    if any(not d["nodes"] for d in out) and nodes:
        _callers(B, out, nodes)
    out.sort(key=lambda d: (0 if d["nodes"] else 1 if d.get("by") else 2, d["what"] == "gone", d["file"], d["line"]))
    return redact.scrub(out)


def _one(A: Src, B: Src, ra: Ref | None, rb: Ref | None, word: Any) -> dict | None:
    if ra and rb:
        same = ast.dump(ra.node) == ast.dump(rb.node)
        if same and not (word and word.search(ast.unparse(rb.node))):
            return None
        a, b = view(A.fn(ra)), view(B.fn(rb))
        rows = pair(a, b, not same and _canon(ra.node) == _canon(rb.node))
        fall = _end({"exit": a["fall"]}) != _end({"exit": b["fall"]}) and not (not same and _canon(ra.node) == _canon(rb.node))
        diff = [r for r in rows if r["op"] != "="]
        ha, hb = Counter(t for _, t in a["asks"]), Counter(t for _, t in b["asks"])
        off = {} if same or _canon(ra.node) == _canon(rb.node) else {k: v for k, v in (("+", list((hb - ha).elements())), ("-", list((ha - hb).elements()))) if v}
        if not diff and not fall and off:
            n = " · ".join(f"{OPW[k]} {len(v)}" for k, v in off.items())
            return {"rows": [], "same": len(rows), "na": a["n"], "nb": b["n"], "sub": f"단계로 표시하지 않는 조건 {n}", "off": off, "hidden": b["hidden"], "blind": b["blind"]}
        if not diff and not fall:
            return None if same else {"rows": [], "same": len(rows), "na": a["n"], "nb": b["n"], "sub": "", "keep": True} if a["n"] or b["n"] else None
        (xa, sa, ea), (xb, sb, eb) = _results(a), _results(b)
        return {"rows": [{k: v for k, v in r.items() if k != "ij"} for r in diff], "kept": [[r["b"]["no"], r["b"]["kind"], short(r["b"].get("ask") or r["b"].get("fn") or "", 120), r["b"]["line"]] for r in rows if r["op"] == "=" and r["b"]["kind"] != "loop"],
                "na": a["n"], "nb": b["n"], "off": off, "fall": [a["fall"], b["fall"]] if fall else None, "sub": told(diff, fall), "newres": [x for x in xb if x not in sa][:6] if ea else [], "goneres": [x for x in xa if x not in sb][:6] if eb else [],
                "old": [ra.file, ra.node.lineno], "deco": b["deco"], "hidden": b["hidden"], "blind": b["blind"]}  # fmt: skip
    r, S = (rb, B) if rb else (ra, A)
    v = view(S.fn(r))  # type: ignore[arg-type]
    return {"rows": [{"op": "+" if rb else "-", "a": None if rb else s, "b": s if rb else None, "what": []} for s in v["steps"]], "na": 0 if rb else v["n"], "nb": v["n"] if rb else 0, "last": v["fall"], "sub": f"판단 {v['n']}", "hidden": v["hidden"], "blind": v["blind"]} if v["n"] else None


def _callers(B: Src, out: list[dict], nodes: dict) -> None:
    """Which node functions lead to a changed helper: ``by`` = [node names, the function that calls it]."""
    want = {(d["file"], d["line"]): d for d in out if not d["nodes"] and d["what"] != "gone"}
    for (f, name), ns in nodes.items():
        start = next((r for q, r in B.functions(f) if r.node.name == name), None) if f in B.set else None
        todo, seen = [(start, 0)] if start else [], set()
        while todo:
            r, d = todo.pop(0)
            if (r.file, r.node.lineno) in seen or d > 4 or len(seen) > 400:
                continue
            seen.add((r.file, r.node.lineno))
            F = B.fn(r)
            for x in own(r.node):
                if isinstance(x, ast.Call) and (c := F.callee(x)):
                    k = (c.file, c.node.lineno)
                    if k in want:
                        by = want[k].setdefault("by", [[], r.node.name])
                        by[0] += [n for n in ns if n not in by[0]]
                    todo.append((c, d + 1))
            for n in F.nested.values():
                todo.append((Ref(r.file, n, r.cls, F), d + 1)) if isinstance(n, DEF) else None


# --------------------------------------------------------------------------- the app (lgs app)
_kept: dict[str, tuple] = {}
_lock = threading.Lock()


def _stamp(root: str) -> tuple:
    out = []
    for d, dirs, fs in os.walk(root):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS and not x.startswith(".")]
        for f in fs:
            if f.endswith(".py"):
                try:
                    st = os.stat(os.path.join(d, f))
                    out.append((d, f, st.st_mtime_ns, st.st_size))
                except OSError:
                    pass
    try:
        out.append(("map", "", os.stat(os.path.join(root, ".langgraph-swagger", "model.json")).st_mtime_ns, 0))
    except OSError:
        pass
    return tuple(sorted(out))


def source(root: str) -> Src:
    """The working files, parsed again only after a file changed."""
    now = _stamp(root)
    with _lock:
        if root not in _kept or _kept[root][0] != now:
            try:
                with open(os.path.join(root, ".langgraph-swagger", "model.json"), encoding="utf-8") as fh:
                    model = json.load(fh)
            except (OSError, ValueError):
                model = None
            while len(_kept) > 2:
                _kept.pop(next(iter(_kept)))
            _kept[root] = (now, Src(root, events=map_events(model)), {})
        return _kept[root][1]


def answer(root: str, file: str, line: int | None = None) -> dict:
    """GET /api/logic: the functions of a file with how many decisions each has, or one function by its line."""
    S = source(root)
    if file not in S.set:
        return {"fns": []} if line is None else {"error": "이 파일에는 판단을 표시할 함수가 없습니다."}
    with _lock:
        memo = _kept[root][2] if root in _kept else {}
        if (file, line) in memo:
            return memo[(file, line)]
        try:
            if S.broken(file):
                got: dict = {"fns": [], "error": "이 파일의 문법을 읽지 못했습니다. 앱의 Python 보다 새 문법이거나 문법 오류가 있는 파일입니다."}
            elif line is None:
                got = {"fns": []}
                for q, r in S.functions(file):
                    try:
                        n = S.fn(r).count()
                        got["fns"].append({"fn": q, "line": r.node.lineno, "end": r.node.end_lineno, "n": n - len(Said(S.fn(r)).folded)})
                    except (RecursionError, ValueError, KeyError, AttributeError, TypeError, IndexError):
                        continue  # one odd function: no button on it
            else:
                r = next((r for _, r in S.functions(file) if r.node.lineno == line), None)
                got = view(S.fn(r)) if r else {"error": "이 줄에서 시작하는 함수가 없습니다. 코드가 바뀌었으면 지도를 다시 빌드하세요."}
        except (RecursionError, ValueError, KeyError, AttributeError, TypeError, IndexError) as e:
            got = {"error": f"이 함수의 판단을 읽지 못했습니다 ({type(e).__name__}). 코드로 확인하세요."}
        memo[(file, line)] = got
        return got


if __name__ == "__main__":  # self-check: one function per shape of code, with the answer written by hand
    import subprocess as sp
    import tempfile

    CODE = '''import asyncio, os, re
from langchain_openai import ChatOpenAI
from pydantic import BaseModel
from langgraph.config import get_stream_writer
from langgraph.types import Command, StreamWriter

LIMIT = 5
FEE = re.compile(r"(refund|cancel).{0,10}fee")
llm = ChatOpenAI()

class Pick(BaseModel):
    kind: str

def fee(days):
    if days >= 7:
        return 0
    return 100

def route(state):
    q = state["q"].strip()
    if not q:
        return "empty"
    elif FEE.search(q):
        return "fee"
    if state["n"] > LIMIT:
        return "limit"
    return "other"

def model(state):
    try:
        got = llm.with_structured_output(Pick).invoke(state["q"])
    except ValueError:
        return {"kind": "unknown"}
    return {"kind": got.kind}

def loop(items):
    for x in items:
        if x is None:
            continue
        if x > 3:
            return x
    return None

def goto(state):
    f = fee(state["days"])
    if f == 0:
        return Command(goto="free")
    return Command(goto="pay", update={"fee": f})

def shape(kind):
    match kind:
        case "a":
            return 1
        case _:
            return 2

async def both(state, tool):
    a, b = await asyncio.gather(llm.ainvoke("a"), llm.ainvoke("b"))
    c = await tool.run(a)
    return {"x": [a, b, c]}

def quiet(x):
    if x:
        print("only a log line")
    return 1

def stream(state, writer: StreamWriter):
    send = get_stream_writer()
    send({"step": 1})
    writer({"step": 2})
    return {"x": llm(state["q"])}

def built(q, words):
    if re.search("|".join(words), q):
        return True
    return False
'''

    def line(s: dict) -> str:
        go = lambda o: "none" if o.get("none") else f"<{o['back']}" if "back" in o else f">{o['to']}" if "to" in o else o["exit"]["how"] + ":" + ",".join(v[1] for v in o["exit"].get("v", []))  # noqa: E731
        return f"{s['no']} {s['kind']} " + " | ".join(f"{o['w']} {go(o)}" for o in s["outs"])

    want = {
        "fee": ["1 cond 예 return:0 | 아니요 return:100"],
        "route": ["1 cond 예 return:empty | 아니요 >2", "2 regex 일치 return:fee | 불일치 >3", "3 cond 예 return:limit | 아니요 return:other"],
        "model": ["1 llm 호출 후 return:got.kind | 호출 실패 return:unknown | 그 밖의 오류 none"],
        "loop": ["1 loop 항목마다 >1.1 | 끝나면 return:None", "1.1 cond 예 <1 | 아니요 >1.2", "1.2 cond 예 return:x | 아니요 <1"],
        "goto": ["1 cond 예 return:free | 아니요 return:pay,f"],
        "shape": ["1 cond 예 return:1 | 아니요 return:2"],
        "both": ["1 llm 호출 후 >2 | 호출 실패 none", "2 llm 호출 후 return:[a, b, c] | 호출 실패 none"],
        "quiet": [],
        "stream": ["1 llm 호출 후 return:llm(state['q']) | 호출 실패 none"],  # a stream writer is no unknown call
        "built": ["1 regex 일치 return:True | 불일치 return:False"],
    }
    d = tempfile.mkdtemp()
    sh = lambda *a: sp.run(["git", "-C", d, "-c", "user.name=x", "-c", "user.email=x@example.com", *a], check=True, capture_output=True, text=True, encoding="utf-8").stdout.strip()  # noqa: E731
    put = lambda t: open(os.path.join(d, "a.py"), "w", encoding="utf-8", newline="\n").write(t)  # noqa: E731
    sh("init", "-q")
    put(CODE)
    S = Src(d)
    got = {q: view(S.fn(r)) for q, r in S.functions("a.py")}
    for q, w in want.items():
        assert [line(s) for s in got[q]["steps"]] == w, (q, [line(s) for s in got[q]["steps"]])
    st = {q: v["steps"] for q, v in got.items()}
    assert st["route"][2]["say"] == [["c", "state['n']"], ["v", "5", "LIMIT", ""], ["t", "초과"]], st["route"][2]["say"]
    assert st["route"][1]["regex"][0]["pattern"] == "(refund|cancel).{0,10}fee" and len(st["route"][1]["regex"][0]["parts"]) >= 3
    assert st["model"][0]["form"]["fields"] == [["kind", "str"]] and st["goto"][0]["refs"][0]["fn"] == "fee"
    assert all(s.get("together") for s in st["both"]) and got["both"]["blind"][0][0] == "tool.run(a)"  # what the code does not show is said
    assert got["quiet"]["asks"] == [[CODE.split("\n").index("def quiet(x):") + 2, "x"]] and st["built"][0]["regex"][0]["pattern"] is None
    # before and after: a threshold, a new condition, a function whose decisions stay
    sh("add", ".")
    sh("commit", "-qm", "one")
    put(CODE.replace("LIMIT = 5", "LIMIT = 3").replace("    if f == 0:", "    if state['vip']:\n        return Command(goto='vip')\n    if f == 0:").replace('q = state["q"].strip()', 'q = state["q"].strip().lower()').replace("    for x in items:", "    n = len(items)\n    for x in items:").replace('print("only', 'print(x, "only').replace("    return 1\n\ndef stream", "    if x > 9:\n        print(9)\n    return 1\n\ndef stream"))
    sh("commit", "-qam", "two")
    diff = {x["fn"]: x for x in compare(Src(d, "HEAD~1"), Src(d, "HEAD"), [("a.py", "a.py")], {("a.py", "goto"): ["pay"]})}
    assert set(diff) == {"route", "goto", "loop", "quiet"}, diff.keys()
    assert "기준 5 → 3" in diff["route"]["sub"] and diff["goto"]["sub"] == "조건 추가 1" and diff["goto"]["nodes"] == ["pay"], (diff["route"]["sub"], diff["goto"]["sub"])
    assert diff["loop"]["keep"] and diff["quiet"]["off"] == {"+": ["x > 9"]}  # not a step, yet never "nothing changed"
    # the app's answers: the list with counts, one function, a file of newer or broken syntax
    assert [(x["fn"], x["n"]) for x in answer(d, "a.py")["fns"]][:3] == [("fee", 1), ("route", 3), ("model", 1)]
    assert answer(d, "a.py", got["fee"]["line"])["n"] == 1 and "error" in answer(d, "a.py", 1) and answer(d, "../x.py")["fns"] == []
    put("def f(:\n")
    assert "error" in answer(d, "a.py")
    print("logic ok")
