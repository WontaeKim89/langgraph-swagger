# ruff: noqa: E501
"""Which code a run can reach, and which names a variable name taken from the code can be.

``os.getenv(key)`` inside ``for key in REQUIRED`` names nothing by itself: the names are in the list. ``Names.names``
follows the expression to where they are written: a list, tuple, set or dict (module constant, class or self attribute,
``**`` and ``+`` merges, comprehensions, a one-line helper), a loop over one, or an argument, through every call of the
function. Only text the code proves is returned; ``whole`` says whether that is all of it.

``reach`` starts at the graph, the API routes and the modules the build imported and follows imports; inside those files
a function counts when its name is used in code that counts. Reading the source only: nothing is imported or run.
"""

from __future__ import annotations

import ast
import itertools
import json
import os
import re
from typing import Any

from langgraph_swagger.uses import _ups

MAX = 500  # names or list items; what is larger is not followed
DEPTH = 14
FN = (ast.FunctionDef, ast.AsyncFunctionDef)
COMP = (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)
GROW, SHRINK = {"append", "extend", "add", "update", "insert", "setdefault"}, {"remove", "pop", "clear", "discard", "popitem"}
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_.\-]{0,120}")


class S(str):
    """A text of the code and where it is written."""

    at: tuple[str, int] | None = None


def _s(text: str, at: tuple[str, int] | None) -> S:
    out = S(text)
    out.at = at
    return out


class Seq(tuple):
    """A list, tuple or set. ``open``: something in it is not known."""

    open = False


def _seq(items: Any, open_: bool = False) -> Seq:
    out = Seq(items)
    out.open = open_
    return out


class Map(dict):
    open = False


class Got(list):
    """What an expression can be. ``open``: it can be something else too."""

    open = False


def _got(items: Any = (), open_: bool = False) -> Got:
    out = Got()
    for x in items:
        if len(out) >= MAX:
            open_ = True
            break
        out.append(x)
    out.open = open_
    return out


UNKNOWN = _got((), True)


def prepare(t: ast.Module) -> None:
    """One walk for everything: ``up`` and ``slot`` of each node (as ``uses._link``), the function it runs in (``own``;
    the main block of a script counts as one nothing calls), and the nodes by type (``t.by``)."""
    if hasattr(t, "by"):
        return
    by: dict[type, list] = {}
    todo: list[tuple[ast.AST, Any]] = [(t, None)]
    while todo:
        p, own = todo.pop()
        inner = p if isinstance(p, FN) or is_main(p) else None
        for name in p._fields:
            val = getattr(p, name, None)
            for c in val if isinstance(val, list) else (val,):
                if isinstance(c, ast.AST) and not isinstance(c, (ast.expr_context, ast.operator, ast.boolop, ast.unaryop, ast.cmpop)):
                    mine = inner if inner is not None and name == "body" else own
                    c.up, c.slot, c.own = p, name, mine  # type: ignore[attr-defined]
                    by.setdefault(type(c), []).append(c)
                    todo.append((c, mine))
    t.by = by  # type: ignore[attr-defined]


def is_main(n: ast.AST) -> bool:
    return isinstance(n, ast.If) and isinstance(n.test, ast.Compare) and "__name__" in ast.unparse(n.test) and "__main__" in ast.unparse(n.test)


def scope_of(n: ast.AST) -> ast.AST:
    """The function (or lambda, or module) ``n`` runs in. A default value or a decorator runs outside of its function."""
    below = n
    for p in _ups(n):
        if isinstance(p, ast.Module) or isinstance(p, (*FN, ast.Lambda)) and (below in p.body if isinstance(p, FN) else below is p.body):
            return p
        below = p
    return below


class Names:
    def __init__(self, trees: dict[str, ast.Module], model: dict | None = None, exclude: tuple = (), loaded: Any = (), mods: tuple = (), partial: bool = False) -> None:
        self.T = trees  # each one ``prepare``d
        self.partial = partial  # some files were not read: a call may be missing
        self.exclude = tuple(e.strip("/") for e in exclude if e.strip("/"))
        self.mods: dict[str, str] = {}
        for f in self.T:
            self.mods[f[:-3].replace("/", ".").removesuffix(".__init__")] = f
        self._ends: dict[str, set[str]] = {}
        self._imp: dict[str, dict] = {}
        self._calls: dict[str, list] | None = None
        self._pokes: set[tuple[str, str]] | None = None
        self._subs: dict[int, list] | None = None
        self._alias: set[str] | None = None
        self.files, self.live = self._reach(model or {}, set(loaded) | {self.file_of(m) for m in mods})

    def nodes(self, f: str, *kinds: type) -> list[Any]:
        return [n for k in kinds for n in self.T[f].by.get(k, ())]  # type: ignore[attr-defined]

    # ------------------------------------------------------------------ files and imports
    def side(self, f: str) -> bool:
        """A file that is not the agent: left out by the project, or a test."""
        base = f.rsplit("/", 1)[-1]
        return any(f == e or f.startswith(e + "/") for e in self.exclude) or base.startswith("test_") or base.endswith("_test.py") or base == "conftest.py"

    def file_of(self, mod: str, frm: str = "") -> str | None:
        """The file of ``import mod`` in ``frm``: from the root, src/, or a folder above the importing file."""
        tops = [""]
        d = frm.split("/")[:-1]
        tops += [".".join(d[:i]) + "." for i in range(len(d), 0, -1)] + ["src."]
        hit = next((self.mods[t + mod] for t in tops if t + mod in self.mods), None)
        if hit or "." not in mod:
            return hit
        if not self._ends:  # a package kept in another folder of the repo (packages/core/shop/...): the only one so named
            for m, f in self.mods.items():
                parts = m.split(".")
                for i in range(1, len(parts) - 1):
                    self._ends.setdefault(".".join(parts[i:]), set()).add(f)
        ends = self._ends.get(mod, ())
        return next(iter(ends)) if len(ends) == 1 else None

    def imports(self, f: str) -> dict[str, tuple[str | None, str | None]]:
        """local name -> (file, name in it, or None for the module itself)."""
        if f in self._imp:
            return self._imp[f]
        out = self._imp[f] = {}
        pkg = f.split("/")[:-1]
        for n in self.nodes(f, ast.ImportFrom, ast.Import):
            if isinstance(n, ast.ImportFrom):
                base = n.module or ""
                if n.level:
                    base = ".".join([*pkg[: len(pkg) - n.level + 1], *([base] if base else [])])
                for a in n.names:
                    sub = self.file_of(f"{base}.{a.name}" if base else a.name, f)
                    out[a.asname or a.name] = (sub, None) if sub else (self.file_of(base, f), a.name)
            elif isinstance(n, ast.Import):
                for a in n.names:
                    out[a.asname or a.name] = (self.file_of(a.name, f), None)
        return out

    def _imported(self, f: str) -> set[str]:
        """Every file that is run when ``f`` is imported, packages included."""
        out: set[str] = set()
        pkg = f.split("/")[:-1]
        for n in self.nodes(f, ast.Import, ast.ImportFrom, ast.Call):
            if isinstance(n.own, ast.If):
                continue
            mods: list[str] = []
            if isinstance(n, ast.Import):
                mods = [a.name for a in n.names]
            elif isinstance(n, ast.ImportFrom):
                base = n.module or ""
                if n.level:
                    base = ".".join([*pkg[: len(pkg) - n.level + 1], *([base] if base else [])])
                mods = [base, *(f"{base}.{a.name}" for a in n.names)]
            elif isinstance(n, ast.Call) and getattr(n.func, "attr", getattr(n.func, "id", "")) in ("import_module", "__import__", "iter_modules", "walk_packages"):
                a = n.args[0] if n.args else None
                if isinstance(a, ast.Constant) and isinstance(a.value, str):
                    mods = [a.value]
                else:  # a name made while running: any module under the part that is written, or beside this file
                    pre = a.values[0].value if isinstance(a, ast.JoinedStr) and isinstance(a.values[0], ast.Constant) else ""
                    under = pre.rstrip(".").replace(".", "/") or "/".join(pkg)
                    out |= {x for x in self.T if under and (x.startswith(under + "/") or "/" + under + "/" in "/" + x) and not self.side(x)}
            for m in mods:
                p = m.split(".")
                for i in range(len(p), 0, -1):
                    got = self.file_of(".".join(p[:i]), f)
                    if got:
                        out.add(got)
        return out

    # ------------------------------------------------------------------ what a run can reach
    def _reach(self, m: dict, loaded: set[str]) -> tuple[set[str], set[int]]:
        """(files, ids of the functions in them) a run of the graph or its API can get to. No start: every file but the side ones."""
        graphs = [g for g in m.get("graphs") or [] if g.get("kind") != "orphan"]
        roots = {(g.get("built_at") or {}).get("file") for g in graphs} | {((n.get("func") or {}).get("file")) for g in graphs for n in g.get("nodes") or []}
        words = {n["name"] for g in graphs for n in g.get("nodes") or []}
        words |= {str((n.get("func") or {}).get("qualname") or "").rsplit(".", 1)[-1] for g in graphs for n in g.get("nodes") or []}
        for e in m.get("entrypoints") or []:
            app = (e.get("request") or {}).get("app") or {}
            roots |= {e.get("file"), app.get("file") if isinstance(app, dict) else None}
            words.add(str(e.get("function") or "").rsplit(".", 1)[-1])
        target = str((m.get("meta") or {}).get("target") or "")
        mod = target.partition(":")[0]
        roots.add(self.file_of(mod.removesuffix(".py").replace("/", ".").strip(".")) if mod else None)
        words |= set(re.findall(r"\w+", target.partition(":")[2]))
        files: set[str] = set()
        todo = [f for f in roots | loaded if f in self.T]
        if not todo:
            files = {f for f in self.T if not self.side(f)}
        while todo:
            f = todo.pop()
            if f not in files:
                files.add(f)
                todo += self._imported(f) - files
        # inside them: a function whose name is used in code that runs. By name alone, so rather too many than too few
        units: dict[str, list[int]] = {}
        said: dict[int, set[str]] = {0: words}  # function -> the names it uses; 0: what runs on import
        with_it: dict[int, list[int]] = {}  # function -> those inside it that something else may call: a decorator, a base class
        for f in files:
            for x in self.nodes(f, ast.Name, ast.Attribute, ast.Constant, ast.JoinedStr):
                w = x.id if isinstance(x, ast.Name) else x.attr if isinstance(x, ast.Attribute) else x.value if isinstance(x, ast.Constant) else None
                if isinstance(x, ast.JoinedStr) and x.values and isinstance(x.values[0], ast.Constant):
                    w = str(x.values[0].value) + "*"  # getattr(self, f"_on_{kind}")
                if isinstance(w, str) and (w.isidentifier() or w[-1:] == "*"):
                    said.setdefault(id(x.own) if x.own else 0, set()).add(w)
            for d in self.nodes(f, *FN):
                cls = d.up if isinstance(d.up, ast.ClassDef) else None
                if d.decorator_list or d.name.startswith("__") and d.name.endswith("__") or cls and any(not self._class(f, b) for b in cls.bases):
                    with_it.setdefault(id(d.own) if d.own else 0, []).append(id(d))
                else:
                    units.setdefault(d.name, []).append(id(d))
        live: set[int] = set()
        seen: set[str] = set()
        now = [0]
        while now:
            u = now.pop()
            if u in live:
                continue
            live.add(u)
            now += with_it.get(u, ())
            for w in said.get(u, set()) - seen:
                seen.add(w)
                for name in [w] if w[-1:] != "*" else [x for x in units if w[:-1] and x.startswith(w[:-1])]:
                    now += units.get(name, ())
        return files, live

    def _class(self, f: str, b: ast.AST) -> tuple[str, ast.ClassDef] | None:
        got = self.look(f, b)
        return got if got and isinstance(got[1], ast.ClassDef) else None

    def reached(self, f: str, n: ast.AST) -> bool:
        if f not in self.files:
            return False
        return all(id(p) in self.live for p in _ups(n) if isinstance(p, FN)) and not any(is_main(p) for p in _ups(n))

    # ------------------------------------------------------------------ looking names up
    def look(self, f: str | None, e: ast.AST, depth: int = 0) -> tuple[str, ast.AST] | None:
        """``X`` / ``module.X`` / ``Class.X`` at module level -> (file, its def, class or assignment)."""
        if f not in self.T or depth > 5:
            return None
        if isinstance(e, ast.Name):
            for st in self._top(f):
                if isinstance(st, (*FN, ast.ClassDef)) and st.name == e.id or isinstance(st, (ast.Assign, ast.AnnAssign)) and st.value is not None and e.id in _targets(st):
                    return f, st
            to = self.imports(f).get(e.id)
            return self.look(to[0], ast.Name(to[1]), depth + 1) if to and to[1] else None
        if isinstance(e, ast.Attribute):
            to = self.imports(f).get(ast.unparse(e.value))
            if to and to[1] is None:
                return self.look(to[0], ast.Name(e.attr), depth + 1)
            c = self._class(f, e.value) if isinstance(e.value, (ast.Name, ast.Attribute)) else None
            if c:
                return next(((c[0], st) for st in c[1].body if isinstance(st, FN) and st.name == e.attr or isinstance(st, (ast.Assign, ast.AnnAssign)) and st.value is not None and e.attr in _targets(st)), None)
        return None

    def _top(self, f: str) -> list[ast.stmt]:
        """Module-level statements, those under a plain if / try too."""
        t = self.T[f]
        if not hasattr(t, "_top"):
            out: list[ast.stmt] = []
            todo = list(t.body)
            while todo:
                st = todo.pop(0)
                out.append(st)
                if isinstance(st, (ast.If, ast.Try, ast.With)) and not is_main(st):
                    todo += [x for k in ("body", "orelse", "finalbody") for x in getattr(st, k, [])] + [x for h in getattr(st, "handlers", []) for x in h.body]
            t._top = out  # type: ignore[attr-defined]
        return t._top  # type: ignore[attr-defined]

    def _changed(self, scope: ast.AST, text: str) -> tuple[list[ast.AST], bool]:
        """(what is added to the list or dict called ``text`` in ``scope``, is something taken out or replaced)."""
        if not hasattr(scope, "_edits"):
            edits: dict[str, tuple[list, list]] = {}
            for n in ast.walk(scope):
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in GROW | SHRINK and isinstance(n.func.value, (ast.Name, ast.Attribute)):
                    edits.setdefault(ast.unparse(n.func.value), ([], []))[n.func.attr in SHRINK].append(n)
                elif isinstance(n, ast.AugAssign) and isinstance(n.target, (ast.Name, ast.Attribute)):
                    edits.setdefault(ast.unparse(n.target), ([], []))[not isinstance(n.op, (ast.Add, ast.BitOr))].append(n)
                elif isinstance(n, ast.Subscript) and not isinstance(n.ctx, ast.Load) and isinstance(n.value, (ast.Name, ast.Attribute)):
                    edits.setdefault(ast.unparse(n.value), ([], []))[isinstance(n.ctx, ast.Del)].append(n)
            scope._edits = edits  # type: ignore[attr-defined]
        add, cut = scope._edits.get(text, ([], []))  # type: ignore[attr-defined]
        return add, bool(cut)

    def _poked(self, f: str, name: str) -> bool:
        """Something outside of its own class or module may change it: ``config.names = ...``, ``mod.KEYS.append(...)``."""
        if self._pokes is None:
            self._pokes = set()
            for g in self.T:
                if self.side(g) and g not in self.files:
                    continue
                for n in self.nodes(g, ast.Attribute, ast.Subscript, ast.Call, ast.AugAssign):
                    x: Any = n if isinstance(n, ast.Attribute) and not isinstance(n.ctx, ast.Load) else n.value if isinstance(n, ast.Subscript) and not isinstance(n.ctx, ast.Load) else n.target if isinstance(n, ast.AugAssign) else None
                    if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in GROW | SHRINK:
                        x = n.func.value
                    if isinstance(x, ast.Attribute) and getattr(x.value, "id", "") not in ("self", "cls"):
                        self._pokes.add(("", x.attr))
                    elif isinstance(x, ast.Name) and (to := self.imports(g).get(x.id)) and to[0] and to[1]:
                        self._pokes.add((to[0], to[1]))
        return bool({("", name), (f, name)} & self._pokes)

    # ------------------------------------------------------------------ what an expression can be
    def ev(self, f: str, e: ast.AST | None, env: dict, depth: int = 0) -> Got:
        """``env``: values already bound (arguments of a helper that is being followed, variables of a comprehension)."""
        if e is None or depth > DEPTH:
            return UNKNOWN
        go = lambda x: self.ev(f, x, env, depth + 1)  # noqa: E731
        if isinstance(e, ast.Constant):
            return _got([_s(e.value, (f, e.lineno)) if isinstance(e.value, str) else e.value])
        if isinstance(e, (ast.List, ast.Tuple, ast.Set)):
            items, open_ = [], False
            for x in e.elts:
                got = go(x.value if isinstance(x, ast.Starred) else x)
                if isinstance(x, ast.Starred):
                    open_ |= got.open or any(not isinstance(v, (Seq, Map)) or v.open for v in got)
                    items += [y for v in got if isinstance(v, (Seq, Map)) for y in v]
                elif isinstance(e, ast.Tuple) and not got.open and len(got) == 1 or len(got) == 1:
                    items.append(got[0])
                    open_ |= got.open
                else:
                    open_ = True
                    items += got
            return _got([_seq(items[:MAX], open_ or len(items) > MAX)])
        if isinstance(e, ast.Dict):
            out = Map()
            for k, v in zip(e.keys, e.values):
                vals = go(v)
                if k is None:
                    if len(vals) == 1 and isinstance(vals[0], Map):
                        out.update(vals[0])
                        out.open |= vals.open or vals[0].open
                    else:
                        out.open = True
                    continue
                keys = go(k)
                if len(keys) == 1 and not keys.open and isinstance(keys[0], (str, int)):
                    out[keys[0]] = vals
                else:
                    out.open = True
            return _got([out])
        if isinstance(e, ast.JoinedStr):
            parts = [go(x.value) if isinstance(x, ast.FormattedValue) else go(x) for x in e.values]
            if any(isinstance(x, ast.FormattedValue) and x.format_spec for x in e.values):
                return UNKNOWN
            return self._join(parts)
        if isinstance(e, ast.IfExp):
            a, b = go(e.body), go(e.orelse)
            return _got([*a, *b], a.open or b.open)
        if isinstance(e, ast.BoolOp):
            alls = [go(x) for x in e.values]
            return _got([v for a in alls for v in a if v is not None], any(a.open for a in alls))
        if isinstance(e, ast.NamedExpr):
            return go(e.value)
        if isinstance(e, ast.BinOp):
            a, b = go(e.left), go(e.right)
            if isinstance(e.op, ast.Add):
                if any(isinstance(x, str) for x in [*a, *b]):
                    return self._join([a, b])
                if len(a) == len(b) == 1 and isinstance(a[0], Seq) and isinstance(b[0], Seq):
                    return _got([_seq([*a[0], *b[0]], a[0].open or b[0].open or a.open or b.open)])
                known = [x for g in (a, b) for x in g if isinstance(x, Seq)]
                return _got([_seq([y for x in known for y in x], True)]) if known else UNKNOWN
            if isinstance(e.op, ast.BitOr) and len(a) == len(b) == 1 and type(a[0]) is type(b[0]) and isinstance(a[0], (Map, Seq)):
                if isinstance(a[0], Seq):
                    return _got([_seq([*a[0], *b[0]], a[0].open or b[0].open or a.open or b.open)])
                both = Map({**a[0], **b[0]})
                both.open = a[0].open or b[0].open or a.open or b.open
                return _got([both])
            if isinstance(e.op, ast.Mod) and len(a) == 1 and isinstance(a[0], str) and a[0].count("%") == a[0].count("%s") == 1:
                pre, _, post = a[0].partition("%s")
                b = _got([x[0] if isinstance(x, Seq) and len(x) == 1 else x for x in b], b.open)
                return self._join([_got([_s(pre, a[0].at)]), b, _got([post])])
            return UNKNOWN
        if isinstance(e, COMP):
            return self._comp(f, e, env, depth)
        if isinstance(e, ast.Subscript):
            box, key = go(e.value), go(e.slice)
            return self._item(box, key)
        if isinstance(e, ast.Call):
            return self._call(f, e, env, depth)
        if isinstance(e, ast.Attribute):
            return self._attr(f, e, env, depth)
        if isinstance(e, ast.Name):
            return self._name(f, e, env, depth)
        return UNKNOWN

    @staticmethod
    def _join(parts: list[Got]) -> Got:
        """Every text the parts make together; nothing when one of them is not known at all."""
        n = 1
        for p in parts:
            n *= len(p)
        if not n or n > MAX or any(not isinstance(x, (str, int)) or isinstance(x, bool) for p in parts for x in p):
            return UNKNOWN
        out = []
        for row in itertools.product(*parts):
            at = next((x.at for x in reversed(row) if isinstance(x, S) and x.at and re.search(r"\w", x)), None)
            out.append(_s("".join(str(x) for x in row), at))
        return _got(out, any(p.open for p in parts))

    @staticmethod
    def _item(box: Got, key: Got) -> Got:
        out, open_ = [], box.open or key.open
        for b in box:
            if isinstance(b, Map):
                if key and not key.open and all(isinstance(k, (str, int)) for k in key):
                    hit = [b[k] for k in key if k in b]
                    open_ |= b.open or len(hit) < len(key)
                else:  # which one is not known: any of them
                    hit, open_ = list(b.values()), open_ and (box.open or b.open) or b.open
                out += [v for g in hit for v in g]
                open_ |= any(g.open for g in hit)
            elif isinstance(b, Seq):
                if len(key) == 1 and isinstance(key[0], int) and not b.open and -len(b) <= key[0] < len(b):
                    out.append(b[key[0]])
                else:
                    out += b
                    open_ |= b.open
            else:
                open_ = True
        return _got(out, open_)

    @staticmethod
    def _each(got: Got) -> Got:
        """What a loop over this gives."""
        out: list = []
        open_ = got.open
        for v in got:
            if isinstance(v, (Seq, Map)):
                out += v
                open_ |= v.open
            else:
                open_ = True
        return _got(out, open_)

    def _bind(self, target: ast.AST, item: Any, env: dict) -> None:
        """``a`` / ``a, b`` = one item: a Got of what it can be, or one known value."""
        got = item if isinstance(item, Got) else _got([item])
        if isinstance(target, ast.Name):
            env[target.id] = got
        elif isinstance(target, (ast.Tuple, ast.List)):
            rows = [v for v in got if isinstance(v, Seq) and len(v) == len(target.elts)]
            for i, t in enumerate(target.elts):
                vals = [y for r in rows for y in (r[i] if isinstance(r[i], Got) else [r[i]])]
                self._bind(t, _got(vals, got.open or len(rows) < len(got) or any(r.open or isinstance(r[i], Got) and r[i].open for r in rows)), env)

    def _comp(self, f: str, e: Any, env: dict, depth: int) -> Got:
        rows, open_ = [dict(env)], False
        for g in e.generators:
            if g.ifs:  # some of them are left out, which ones is not known
                return UNKNOWN
            nxt = []
            for r in rows:
                src = self.ev(f, g.iter, r, depth + 1)
                if len(src) != 1:
                    return UNKNOWN
                each = self._each(src)
                open_ |= each.open
                for v in each:
                    r2 = dict(r)
                    self._bind(g.target, v, r2)
                    nxt.append(r2)
                if len(nxt) > MAX:
                    return UNKNOWN
            rows = nxt
        if isinstance(e, ast.DictComp):
            out = Map()
            for r in rows:
                k, v = self.ev(f, e.key, r, depth + 1), self.ev(f, e.value, r, depth + 1)
                if len(k) == 1 and not k.open and isinstance(k[0], (str, int)):
                    out[k[0]] = v
                else:
                    open_ = True
            out.open = open_
            return _got([out])
        items: list = []
        for r in rows:
            v = self.ev(f, e.elt, r, depth + 1)
            items += v
            open_ |= v.open or len(v) != 1
        return _got([_seq(items[:MAX], open_ or len(items) > MAX)])

    def _call(self, f: str, e: ast.Call, env: dict, depth: int) -> Got:
        fn = e.func
        if any(isinstance(a, ast.Starred) for a in e.args) or any(k.arg is None for k in e.keywords):
            return UNKNOWN
        go = lambda x: self.ev(f, x, env, depth + 1)  # noqa: E731
        if isinstance(fn, ast.Name) and fn.id in ("list", "tuple", "set", "frozenset", "sorted", "dict", "reversed", "iter", "enumerate", "str") and not self.look(f, fn):
            if len(e.args) != 1:
                return _got([Map({_s(k.arg, (f, k.value.lineno)): go(k.value) for k in e.keywords})]) if fn.id == "dict" and not e.args else _got([_seq([])]) if not e.args and fn.id != "str" else UNKNOWN
            got = go(e.args[0])
            if fn.id in ("dict", "str"):
                return got if fn.id == "dict" and not e.keywords or fn.id == "str" and all(isinstance(x, str) for x in got) else UNKNOWN
            each = self._each(got)
            return _got([_seq([_seq([i, v]) for i, v in enumerate(each)] if fn.id == "enumerate" else each, each.open)]) if len(got) == 1 else UNKNOWN
        if isinstance(fn, ast.Attribute):
            chain = ast.unparse(fn)
            if chain.endswith(("chain.from_iterable", "itertools.chain")):
                eaches = [self._each(go(a)) for a in e.args]
                if chain.endswith("from_iterable"):
                    eaches = [self._each(_got([v], x.open)) for x in eaches for v in x]
                return _got([_seq([v for x in eaches for v in x], any(x.open for x in eaches))])
            if fn.attr in ("items", "values", "keys", "get", "copy", "upper", "lower", "strip", "replace", "removeprefix", "removesuffix", "join", "format", "union"):
                box = go(fn.value)
                if fn.attr == "copy":
                    return box
                if box and all(isinstance(b, str) for b in box) and fn.attr not in ("items", "values", "keys", "get"):
                    return self._text(box, fn.attr, [go(a) for a in e.args], e)
                if box and all(isinstance(b, Map) for b in box):
                    if fn.attr == "get" and e.args:
                        got = self._item(box, go(e.args[0]))
                        if len(e.args) > 1:
                            other = go(e.args[1])
                            got = _got([*got, *other], got.open or other.open)
                        return got
                    open_ = box.open or any(b.open for b in box)
                    if fn.attr == "keys":
                        return _got([_seq([k for b in box for k in b], open_)])
                    if fn.attr == "values":
                        return _got([_seq([v for b in box for g in b.values() for v in g], open_ or any(g.open for b in box for g in b.values()))])
                    if fn.attr == "items":
                        return _got([_seq([_seq([k, g]) for b in box for k, g in b.items()], open_)])
                if fn.attr == "union" and box and all(isinstance(b, Seq) for b in box):
                    eaches = [self._each(box), *(self._each(go(a)) for a in e.args)]
                    return _got([_seq([v for x in eaches for v in x], any(x.open for x in eaches))])
        # a helper of the project that only makes a value: its return, with these arguments
        to = self._target(f, e)
        if to:
            mod, d, skip = to
            body = [st for st in d.body if not (isinstance(st, ast.Expr) and isinstance(st.value, ast.Constant))]
            if body and isinstance(body[-1], ast.Return) and all(isinstance(st, (ast.Assign, ast.AnnAssign)) and st.value is not None for st in body[:-1]) and not isinstance(d, ast.AsyncFunctionDef):
                env2: dict = {}
                for p in _params(d)[skip:]:
                    a, where = self._arg(e, d, p, skip)
                    env2[p] = self.ev(f if where == "call" else mod, a, env if where == "call" else {}, depth + 1) if a is not None else UNKNOWN
                for st in body[:-1]:
                    v = self.ev(mod, st.value, env2, depth + 1)
                    for t in st.targets if isinstance(st, ast.Assign) else [st.target]:
                        self._bind(t, v, env2)
                return self.ev(mod, body[-1].value, env2, depth + 1)
        return UNKNOWN

    @staticmethod
    def _text(box: Got, how: str, args: list[Got], e: ast.Call) -> Got:
        if e.keywords or how in ("format", "union") or any(len(a) != 1 or a.open for a in args):
            return UNKNOWN
        a = [x[0] for x in args]
        if how == "join":
            if len(box) != 1 or not isinstance(a[0], Seq) or a[0].open or not all(isinstance(x, str) for x in a[0]):
                return UNKNOWN
            return _got([_s(str(box[0]).join(a[0]), next((x.at for x in a[0] if isinstance(x, S)), None))], box.open)
        if not all(isinstance(x, str) for x in a):
            return UNKNOWN
        try:
            return _got([_s(getattr(str, how)(str(b), *map(str, a)), getattr(b, "at", None)) for b in box], box.open)
        except TypeError:
            return UNKNOWN

    def _attr(self, f: str, e: ast.Attribute, env: dict, depth: int) -> Got:
        if e.attr == "value" and isinstance(e.value, ast.Attribute):  # Key.OPENAI.value of an Enum
            c = self._class(f, e.value.value)
            if c and any("Enum" in ast.unparse(b) for b in c[1].bases):
                return self._attr(f, e.value, env, depth + 1)
        if isinstance(e.value, ast.Name) and e.value.id in ("self", "cls"):
            cls = next((p for p in _ups(e) if isinstance(p, ast.ClassDef)), None)
            return self._field(f, cls, e.attr, depth) if cls else UNKNOWN
        got = self.look(f, e)
        if got and isinstance(got[1], (ast.Assign, ast.AnnAssign)):
            return self._value(got[0], got[1], e.attr, depth)
        owner = self.type_of(f, e.value, depth)
        return self._field(owner[0], owner[1], e.attr, depth) if owner else UNKNOWN

    def _field(self, f: str, cls: ast.ClassDef, name: str, depth: int, seen: tuple = (), below: bool = False) -> Got:
        """``self.name``: everything the class (or a parent) puts there."""
        out, open_, found = [], False, False
        for n in ast.walk(cls):
            if not (isinstance(n, (ast.Assign, ast.AnnAssign)) and n.value is not None):
                continue
            here = n in cls.body and name in _targets(n) or any(isinstance(t, ast.Attribute) and t.attr == name and getattr(t.value, "id", "") in ("self", "cls") for t in (n.targets if isinstance(n, ast.Assign) else [n.target]))
            if here:
                found = True
                v = self.ev(f, n.value, {}, depth + 1)
                out += v
                open_ |= v.open
        for text in (f"self.{name}", f"cls.{name}"):
            add, cut = self._changed(cls, text)
            if cut:
                return UNKNOWN
            open_ |= bool(add)
        if self._subs is None:
            self._subs = {}
            for g in self.T:
                for d in self.nodes(g, ast.ClassDef):
                    for b in d.bases:
                        if c := self._class(g, b):
                            self._subs.setdefault(id(c[1]), []).append((g, d))
        if not below and found:  # the object may be of a class that puts something else there
            for g, d in self._subs.get(id(cls), ()):
                if id(d) not in seen:
                    got = self._field(g, d, name, depth + 1, (*seen, id(cls)), True)
                    out += [x for x in got if x not in out]
                    open_ |= got.open
        if found:
            return _got(out, open_ or self._poked(f, name))
        if below:
            return _got()
        for b in cls.bases:
            c = self._class(f, b)
            if c and id(c[1]) not in seen:
                got = self._field(c[0], c[1], name, depth + 1, (*seen, id(cls)))
                if got:
                    return got
        return UNKNOWN

    def _value(self, f: str, st: ast.AST, name: str, depth: int) -> Got:
        """A module constant: its value, with what the module adds to it later."""
        same = [x for x in self._top(f) if isinstance(x, (ast.Assign, ast.AnnAssign)) and x.value is not None and name in _targets(x)]
        same = same if st in same else [st]  # a class attribute stands alone
        out, open_ = [], False
        for x in same:
            v = self.ev(f, x.value, {}, depth + 1) if name in _targets(x, True) else UNKNOWN
            out += v
            open_ |= v.open
        add, cut = self._changed(self.T[f], name)
        if cut or any(name in n.names for n in self.nodes(f, ast.Global)):
            return UNKNOWN
        return _got(out, open_ or bool(add) or self._poked(f, name))

    def _name(self, f: str, e: ast.Name, env: dict, depth: int) -> Got:
        if e.id in env:
            return env[e.id]
        if not hasattr(e, "up"):
            got = self.look(f, e)
            return self._value(got[0], got[1], e.id, depth) if got and isinstance(got[1], (ast.Assign, ast.AnnAssign)) else UNKNOWN
        below: ast.AST = e
        for p in _ups(e):  # from the inside out: comprehension, loop, function, module
            if isinstance(p, COMP) and any(e.id in _names(g.target) for g in p.generators):
                i = next(i for i, g in enumerate(p.generators) if e.id in _names(g.target))
                g = p.generators[i]
                if below is not g or not _inside(e, g.iter):
                    return self._loop(f, g.target, g.iter, e.id, env, depth, g.ifs)
            if isinstance(p, (ast.For, ast.AsyncFor)) and e.id in _names(p.target) and not _inside(e, p.iter) and below in p.body:
                if any(isinstance(x, ast.Name) and x.id == e.id and isinstance(x.ctx, ast.Store) for st in p.body for x in ast.walk(st)):
                    return UNKNOWN
                return self._loop(f, p.target, p.iter, e.id, env, depth, _tests(e, p, e.id))
            if isinstance(p, (*FN, ast.Lambda)) and scope_of(e) is not self.T[f] and p in _scopes(e):
                got = self._local(f, p, e.id, env, depth, e.lineno)
                if got is not None:
                    return got
            below = p
        to = self.look(f, e)
        return self._value(to[0], to[1], e.id, depth) if to and isinstance(to[1], (ast.Assign, ast.AnnAssign)) else UNKNOWN

    def _loop(self, f: str, target: ast.AST, it: ast.AST, name: str, env: dict, depth: int, tests: list) -> Got:
        got = self._each(self.ev(f, it, env, depth + 1))
        box: dict = {}
        self._bind(target, got, box)
        out = box.get(name, UNKNOWN)
        return UNKNOWN if any(not _about_env(t, name) for t in tests) else out  # only some of them get here

    def _local(self, f: str, fn: Any, name: str, env: dict, depth: int, line: int) -> Got | None:
        """A variable of a function: what is assigned to it, or what its callers give."""
        out, open_, found = [], False, False
        if isinstance(fn, FN):
            puts = [n for n in ast.walk(fn) if isinstance(n, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and n.value is not None and scope_of(n) is fn and name in _targets(n)]
            if name in _params(fn) and puts or any(isinstance(x, ast.Name) and x.id == name for n in puts for x in ast.walk(n.value)):
                # name = name.upper(): once, before everything else that uses it
                if len(puts) > 1 or puts[0] not in fn.body or line < puts[0].lineno or name not in _params(fn) or not isinstance(puts[0], (ast.Assign, ast.AnnAssign)):
                    return UNKNOWN
                return self.ev(f, puts[0].value, {**env, name: self.given(f, fn, name, depth + 1)}, depth + 1)
            for n in ast.walk(fn):
                if isinstance(n, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and n.value is not None and scope_of(n) is fn:
                    ts = n.targets if isinstance(n, ast.Assign) else [n.target]
                    if any(isinstance(t, ast.Name) and t.id == name for t in ts):
                        found = True
                        v = self.ev(f, n.value, env, depth + 1)
                        out += v
                        open_ |= v.open
                    elif any(name in _names(t) for t in ts):
                        return UNKNOWN
                elif isinstance(n, (ast.For, ast.AsyncFor)) and name in _names(n.target) or isinstance(n, ast.withitem) and n.optional_vars is not None and name in _names(n.optional_vars):
                    return UNKNOWN  # used after or outside of the loop that sets it
            if found:
                add, cut = self._changed(fn, name)
                if cut:
                    return UNKNOWN
                return _got(out, open_ or bool(add))
        if name in _params(fn):
            return self.given(f, fn, name, depth + 1) if isinstance(fn, FN) else UNKNOWN
        return None

    # ------------------------------------------------------------------ the environment under another name
    def _os(self, f: str) -> dict[str, str]:
        """local name -> ``os``, ``os.environ`` or ``os.getenv`` (``import os as o``, ``from os import environ as env``)."""
        t = self.T[f]
        if not hasattr(t, "_os"):
            t._os = {a.asname or a.name: "os" for n in self.nodes(f, ast.Import) for a in n.names if a.name == "os"}  # type: ignore[attr-defined]
            t._os |= {a.asname or a.name: f"os.{a.name}" for n in self.nodes(f, ast.ImportFrom) if n.module == "os" and not n.level for a in n.names}  # type: ignore[attr-defined]
        return t._os  # type: ignore[attr-defined]

    def _puts(self, fn: ast.AST) -> dict[str, list[ast.AST]]:
        """name or ``self.name`` -> what is assigned to it in a function (or anywhere in a class)."""
        if not hasattr(fn, "_put"):
            out: dict[str, list] = {}
            for n in ast.walk(fn):
                if isinstance(n, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and n.value is not None:
                    for x in n.targets if isinstance(n, ast.Assign) else [n.target]:
                        if isinstance(x, ast.Name) and scope_of(n) is fn or isinstance(x, ast.Attribute) and getattr(x.value, "id", "") in ("self", "cls"):
                            out.setdefault(x.id if isinstance(x, ast.Name) else "self." + x.attr, []).append(n.value)
            fn._put = out  # type: ignore[attr-defined]
        return fn._put  # type: ignore[attr-defined]

    def _others(self) -> set[str]:
        """Every name ``os.environ`` or ``os.getenv`` goes under somewhere, followed from where they are written: only these are looked into."""
        if self._alias is None:
            index: dict[str, list] = {}
            for g in self.T:
                for n in self.nodes(g, ast.Name, ast.Attribute) if not self.side(g) else ():
                    if isinstance(n.ctx, ast.Load):
                        index.setdefault(n.id if isinstance(n, ast.Name) else n.attr, []).append((g, n))
            self._alias = {"environ", "getenv"} | {k for g in self.T for k, v in self._os(g).items() if v in ("os.environ", "os.getenv")}
            todo = list(self._alias)
            while todo:
                for g, n in index.get(todo.pop(), ()):
                    c, p = n, n.up
                    while isinstance(p, (ast.BoolOp, ast.IfExp, ast.Dict)) or isinstance(p, ast.Attribute) and p.attr in ("copy", "get") or isinstance(p, ast.Call) and (c is p.func and getattr(c, "attr", "") == "copy" or ast.unparse(p.func) in ("dict", "copy.copy")):
                        c, p = p, p.up
                    new: set[str] = set()
                    if isinstance(p, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and c is p.value:
                        new = {x.id if isinstance(x, ast.Name) else x.attr for x in (p.targets if isinstance(p, ast.Assign) else [p.target]) if isinstance(x, (ast.Name, ast.Attribute))}
                    elif isinstance(p, ast.keyword):
                        new = {p.arg} if p.arg else set()
                    elif isinstance(p, ast.arguments):
                        new = {a.arg for a in [*p.posonlyargs, *p.args, *p.kwonlyargs]}
                    elif isinstance(p, ast.Call) and c in p.args and (hit := self._target(g, p)):
                        new = set(_params(hit[1]))
                    todo += new - self._alias
                    self._alias |= new
        return self._alias

    def is_os(self, f: str, e: ast.AST | None, what: str = "environ", depth: int = 0) -> bool:
        """Is ``e`` ``os.environ`` (or a copy of it), or with ``what="getenv"`` the function: under another name, as an
        argument or its default, as an attribute of the object."""
        if e is None or depth > 6 or f not in self.T or self.side(f) or isinstance(e, (ast.Name, ast.Attribute)) and (e.id if isinstance(e, ast.Name) else e.attr) not in self._others() | {"get"}:
            return False
        go = lambda x, g=f: self.is_os(g, x, what, depth + 1)  # noqa: E731
        if isinstance(e, ast.Attribute):
            if isinstance(e.value, ast.Name) and self._os(f).get(e.value.id) == "os":
                return e.attr == what
            if what == "getenv" and e.attr == "get":
                return self.is_os(f, e.value, "environ", depth + 1)
            owner = self.type_of(f, e.value) if getattr(e.value, "id", "") in ("self", "cls") else None
            return bool(owner) and any(go(v, owner[0]) for v in self._puts(owner[1]).get("self." + e.attr, ()))
        if isinstance(e, ast.BoolOp):
            return any(go(v) for v in e.values)
        if isinstance(e, ast.IfExp):
            return go(e.body) or go(e.orelse)
        if what == "environ" and isinstance(e, ast.Call):  # dict(os.environ), os.environ.copy()
            return len(e.args) == 1 and not e.keywords and ast.unparse(e.func) in ("dict", "copy.copy") and go(e.args[0]) or not e.args and isinstance(e.func, ast.Attribute) and e.func.attr == "copy" and go(e.func.value)
        if what == "environ" and isinstance(e, ast.Dict):
            return len(e.keys) == 1 and e.keys[0] is None and go(e.values[0])
        if not isinstance(e, ast.Name):
            return False
        for fn in _scopes(e) if hasattr(e, "up") else ():
            if not isinstance(fn, FN):
                continue
            kept = fn.__dict__.setdefault("_isos", {})
            if (e.id, what) in kept:
                return kept[e.id, what]
            puts = self._puts(fn).get(e.id, [])
            if any(go(v) for v in puts):
                kept[e.id, what] = True
                return True
            if e.id in _params(fn):
                if getattr(fn, "_asked", False):
                    return False
                fn._asked = True  # type: ignore[attr-defined]  # a function that calls itself
                try:
                    kept[e.id, what] = any(go(a, g if where == "call" else f) for g, c, skip in self.calls(f, fn)[0] or [(f, ast.Call(ast.Name(fn.name), [], []), 0)] for a, where in [self._arg(c, fn, e.id, skip)])
                    return kept[e.id, what]
                finally:
                    fn._asked = False  # type: ignore[attr-defined]
            if puts:
                return False
        if self._os(f).get(e.id) == f"os.{what}":
            return True
        got = self.look(f, e)
        return bool(got) and isinstance(got[1], (ast.Assign, ast.AnnAssign)) and go(got[1].value, got[0])

    # ------------------------------------------------------------------ arguments, through the calls
    def calls(self, f: str, fn: Any) -> tuple[list[tuple[str, ast.Call, int]], bool]:
        """([(file, call, 1 when self is not among the arguments)], every use of the function is one of them).
        Calls in tests and in left-out files do not count: they are not the agent."""
        if self._calls is None:
            self._calls = {}
            for g in self.T:
                if self.side(g) and g not in self.files:
                    continue
                for n in self.nodes(g, ast.Name, ast.Attribute):
                    k = n.id if isinstance(n, ast.Name) else n.attr
                    if isinstance(n.ctx, ast.Load):
                        self._calls.setdefault(k, []).append((g, n))
            for g in self.T:  # from x import read as r
                if not self.side(g) or g in self.files:
                    for local, (_, was) in self.imports(g).items():
                        if was and was != local:
                            self._calls.setdefault(was, []).extend(self._calls.get(local, []))
        out, whole = [], True
        for g, n in self._calls.get(fn.name, ()):
            c = getattr(n, "up", None)
            hit = self._target(g, c) if isinstance(c, ast.Call) and c.func is n else None
            if hit and hit[1] is fn:
                out.append((g, c, hit[2]))
            elif hit is None and (isinstance(n, ast.Attribute) or (self.look(g, n) or (0, 0))[1] is fn):
                whole = False  # handed on, or called on something whose class is not known
        return out, whole and not fn.decorator_list and not self.partial

    def _target(self, f: str, c: ast.Call) -> tuple[str, Any, int] | None:
        """The project function a call runs, and how many of its first parameters are not in the call (self)."""
        fn = c.func
        if isinstance(fn, ast.Name) and hasattr(c, "up"):  # a function inside this one
            for p in _scopes(c):
                d = next((x for x in p.body if isinstance(x, FN) and x.name == fn.id), None) if isinstance(p, FN) else None
                if d:
                    return f, d, 0
        got = self.look(f, fn) if isinstance(fn, (ast.Name, ast.Attribute)) else None
        if got and isinstance(got[1], FN):
            d = got[1]
            in_class = isinstance(d.up, ast.ClassDef)
            return got[0], d, int(in_class and "classmethod" in _decos(d))
        if got and isinstance(got[1], ast.ClassDef):
            d = next((x for x in got[1].body if isinstance(x, FN) and x.name == "__init__"), None)
            return (got[0], d, 1) if d else None
        if isinstance(fn, ast.Attribute):
            owner = self.type_of(f, fn.value)
            while owner:
                d = next((x for x in owner[1].body if isinstance(x, FN) and x.name == fn.attr), None)
                if d:
                    return owner[0], d, 0 if "staticmethod" in _decos(d) else 1
                owner = next((c2 for b in owner[1].bases if (c2 := self._class(owner[0], b))), None)
        return None

    def type_of(self, f: str, e: ast.AST, depth: int = 0) -> tuple[str, ast.ClassDef] | None:
        """The project class of ``self`` / ``Config()`` / a variable or function that gives one."""
        if depth > 5:
            return None
        if isinstance(e, ast.Name) and e.id in ("self", "cls"):
            c = next((p for p in _ups(e) if isinstance(p, ast.ClassDef)), None)
            return (f, c) if c else None
        if isinstance(e, ast.Call):
            got = self.look(f, e.func) if isinstance(e.func, (ast.Name, ast.Attribute)) else None
            if got and isinstance(got[1], ast.ClassDef):
                return got[0], got[1]
            if got and isinstance(got[1], FN):
                if got[1].returns is not None and (c := self._class(got[0], got[1].returns)):
                    return c
                rets = [r.value for r in ast.walk(got[1]) if isinstance(r, ast.Return) and r.value is not None]
                types = [self.type_of(got[0], r, depth + 1) for r in rets]
                return types[0] if types and types[0] and all(t and t[1] is types[0][1] for t in types) else None
            return None
        if isinstance(e, ast.Name) and hasattr(e, "up"):
            for p in _scopes(e):
                if not isinstance(p, FN):
                    continue
                a = next((a for a in [*p.args.posonlyargs, *p.args.args, *p.args.kwonlyargs] if a.arg == e.id), None)
                if a is not None:
                    return self._class(f, a.annotation) if a.annotation is not None else None
                if not hasattr(p, "_given"):
                    p._given = {}  # type: ignore[attr-defined]
                    for n in ast.walk(p):
                        for x in _targets(n) if isinstance(n, ast.Assign) else ():
                            p._given.setdefault(x, []).append(n.value)  # type: ignore[attr-defined]
                put = p._given.get(e.id)  # type: ignore[attr-defined]
                if put:
                    return self.type_of(f, put[0], depth + 1) if len(put) == 1 else None
        got = self.look(f, e) if isinstance(e, (ast.Name, ast.Attribute)) else None
        if got and isinstance(got[1], (ast.Assign, ast.AnnAssign)):
            return self.type_of(got[0], got[1].value, depth + 1)
        return None

    @staticmethod
    def _arg(c: ast.Call, d: Any, p: str, skip: int) -> tuple[ast.AST | None, str]:
        """(the expression a call gives for parameter ``p``, "call" or "default")."""
        for k in c.keywords:
            if k.arg == p:
                return k.value, "call"
        pos = [a.arg for a in [*d.args.posonlyargs, *d.args.args]]
        if p in pos:
            i = pos.index(p) - skip
            if 0 <= i < len(c.args) and not any(isinstance(a, ast.Starred) for a in c.args[: i + 1]):
                return c.args[i], "call"
        if any(isinstance(a, ast.Starred) for a in c.args) or any(k.arg is None for k in c.keywords):
            return None, "call"
        first = len(pos) - len(d.args.defaults)
        if p in pos and pos.index(p) >= first:
            return d.args.defaults[pos.index(p) - first], "default"
        return next((v for a, v in zip(d.args.kwonlyargs, d.args.kw_defaults) if a.arg == p and v is not None), None), "default"

    def given(self, f: str, fn: Any, name: str, depth: int) -> Got:
        if depth > DEPTH or getattr(fn, "_busy", False) or name in ((fn.args.vararg or ast.arg("")).arg, (fn.args.kwarg or ast.arg("")).arg):
            return UNKNOWN
        fn._busy = True
        try:
            out, (sites, whole) = [], self.calls(f, fn)
            open_ = not whole or not sites
            for g, c, skip in sites:
                if not self.reached(g, c):
                    continue
                a, where = self._arg(c, fn, name, skip)
                v = self.ev(g if where == "call" else f, a, {}, depth + 1)
                out += v
                open_ |= v.open
            return _got(out, open_)
        finally:
            fn._busy = False

    # ------------------------------------------------------------------ the answer
    def sites(self, f: str, n: ast.AST) -> list[tuple[dict, bool]]:
        """[(its arguments, the call is inside a try)] for every reached call of the function ``n`` is in, so that a name
        and its default stay together. One empty row when there is nothing to tell apart."""
        fn = scope_of(n)
        used = {x.id for x in ast.walk(n) if isinstance(x, ast.Name)}
        if isinstance(fn, FN):
            used |= {x.id for p in _ups(n) if isinstance(p, (ast.For, ast.AsyncFor)) and scope_of(p) is fn for x in ast.walk(p.iter) if isinstance(x, ast.Name)}
            used -= {t for x in ast.walk(fn) if isinstance(x, (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.NamedExpr, ast.For)) for t in _targets(x)}
            mine = [p for p in _params(fn) if p in used and p not in ("self", "cls")]
            calls, whole = self.calls(f, fn) if mine else ([], False)
            calls = [c for c in calls if self.reached(c[0], c[1])] if any(self.reached(c[0], c[1]) for c in calls) else calls
            if calls and whole and len(calls) <= MAX:
                rows = []
                for g, c, skip in calls:
                    env = {}
                    for p in mine:
                        a, where = self._arg(c, fn, p, skip)
                        env[p] = self.ev(g if where == "call" else f, a, {}, 1)
                    rows.append((env, any(isinstance(p, ast.Try) and p.handlers and any(_inside(c, st) for st in p.body) for p in _ups(c))))
                return rows
        return [({}, False)]

    def names(self, f: str, e: ast.AST, env: dict | None = None) -> tuple[list[S], bool]:
        """(the variable names ``e`` can be, are these all of them)."""
        got = self.ev(f, e, env or {})
        good = {x: x for x in reversed(got) if isinstance(x, S) and NAME.fullmatch(x)}
        return list(reversed(good.values())), not got.open and len(good) == len({x for x in got if x is not None}) and bool(good)


    def maybe(self, f: str, n: ast.AST, depth: int = 0) -> bool:
        """Only one way through the code gets here: a branch (``if provider == "a"``, ``case``), or a function that is
        only called from one."""
        below = n
        for p in _ups(n):
            if isinstance(p, (ast.If, ast.IfExp, ast.While)) and below is not p.test and not is_main(p) or isinstance(p, ast.BoolOp) and below is not p.values[0] or type(p).__name__ == "match_case" or isinstance(p, ast.ExceptHandler):
                return True
            if isinstance(p, FN):
                self.calls(f, p)
                uses = [(g, x) for g, x in (self._calls or {}).get(p.name, ()) if self.reached(g, x) and (isinstance(x, ast.Attribute) or (self.look(g, x) or (0, 0))[1] is p)]
                return depth < 3 and bool(uses) and all(isinstance(x.up, ast.Call) and x.up.func is x and self.maybe(g, x.up, depth + 1) for g, x in uses)
            below = p
        return False

    def every(self, f: str, n: ast.AST, key: ast.AST, env: dict) -> ast.AST | None:
        """The loop or comprehension that gives ``key`` each name of one list, and goes through all of it. None: one of
        them is picked, or the loop stops at the first that fits."""
        if not isinstance(key, ast.Name) or key.id in env:
            return None
        for p in _ups(n):
            if isinstance(p, FN):
                return None
            if isinstance(p, (ast.For, ast.AsyncFor)) and key.id in _names(p.target):
                stops = any(isinstance(x, (ast.Break, ast.Return)) for st in p.body for x in ast.walk(st))
                return p if not stops and len(self.ev(f, p.iter, env)) == 1 else None
            if isinstance(p, COMP) and (g := next((g for g in p.generators if key.id in _names(g.target)), None)):
                first = isinstance(getattr(p, "up", None), ast.Call) and getattr(p.up.func, "id", "") == "next"  # type: ignore[attr-defined]
                return p if not first and len(self.ev(f, g.iter, env)) == 1 else None
        return None


# ---------------------------------------------------------------------------- small helpers
def _targets(st: Any, plain: bool = False) -> set[str]:
    ts = st.targets if isinstance(st, ast.Assign) else [st.target]
    return {t.id for t in ts if isinstance(t, ast.Name)} if plain else {n for t in ts for n in _names(t)}


def _names(t: ast.AST) -> set[str]:
    return {t.id} if isinstance(t, ast.Name) else {n for x in t.elts for n in _names(x)} if isinstance(t, (ast.Tuple, ast.List)) else _names(t.value) if isinstance(t, ast.Starred) else set()


def _params(fn: Any) -> list[str]:
    a = fn.args
    return [x.arg for x in [*a.posonlyargs, *a.args, *a.kwonlyargs, *([a.vararg] if a.vararg else []), *([a.kwarg] if a.kwarg else [])]]


def _decos(d: Any) -> set[str]:
    return {getattr(x, "id", getattr(x, "attr", "")) for x in d.decorator_list}


def _inside(n: ast.AST, top: ast.AST) -> bool:
    return n is top or any(p is top for p in _ups(n))


def _scopes(n: ast.AST) -> list[ast.AST]:
    """The functions around ``n``, from the inside out."""
    out, at = [], n
    while not isinstance(at := scope_of(at), ast.Module):
        out.append(at)
        if not hasattr(at, "up"):
            break
    return out


def _tests(e: ast.AST, loop: ast.AST, name: str) -> list[ast.AST]:
    """Conditions between the loop and the read that speak of the loop's variable."""
    out: list[ast.AST] = []
    below = e
    for p in _ups(e):
        if p is loop:
            break
        test = getattr(p, "test", None) if isinstance(p, (ast.If, ast.IfExp, ast.While)) else None
        if test is not None and below is not test and name in {x.id for x in ast.walk(test) if isinstance(x, ast.Name)}:
            out.append(test)
        below = p
    for st in getattr(loop, "body", []):  # if not key.startswith("X"): continue
        if isinstance(st, ast.If) and st.lineno < e.lineno and any(isinstance(b, (ast.Continue, ast.Break)) for b in st.body) and name in {x.id for x in ast.walk(st.test) if isinstance(x, ast.Name)}:
            out.append(st.test)
    return out


def _about_env(test: ast.AST, name: str) -> bool:
    """The condition only asks whether the variable has a value: every name of the list gets there."""
    if not any(isinstance(x, ast.Name) and x.id == name for x in ast.walk(test)):
        return True
    rest = re.sub(r"(os\.)?(getenv|environ\.get)\([^()]*\)|" + re.escape(name) + r" (not )?in (os\.)?environ", "", ast.unparse(test))
    return not re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", rest)


def roots_of(root: str) -> set[str]:
    """Files ``langgraph.json`` starts from."""
    try:
        with open(os.path.join(root, "langgraph.json"), encoding="utf-8") as fh:
            text = json.dumps(json.load(fh))
    except (OSError, ValueError):
        return set()
    return {os.path.normpath(x).replace(os.sep, "/") for x in re.findall(r"([\w./\-]+\.py)", text)}


# ---------------------------------------------------------------------------- self-check: python -m langgraph_swagger.envnames
_DEMO = {
    "app/graph.py": """
import os
from app import settings, tables
from app.keys import must, opt
from app.nested import Loader

def node_a(state):
    must("ROOM_API_KEY")
    try:
        must("SOFT_KEY")
    except KeyError:
        pass
    opt("ROOM_REGION", "kr")
    opt("ROOM_NOTE")
    return settings.Settings().load()

def node_b(state):
    if state["kind"] == "a":
        os.environ["ONLY_A"]
    else:
        for_b()
    tables.first(tables.NAMES["room"])
    Loader().go(state["kind"])
    return os.environ["BOTH_KEY"]

def for_b():
    os.environ["ONLY_B"]
""",
    "app/keys.py": """
import os

def must(name):
    return os.environ[name]

def opt(name, default=None):
    return os.getenv(name, default)

def never_called(name="IDLE_KEY"):
    return os.environ["IDLE_KEY"]
""",
    "app/settings.py": """
import os, logging

class Base:
    common = ("COMMON_A", "COMMON_B")

class Settings(Base):
    def __init__(self):
        self.must_have = ["HOTEL_URL", "HOTEL_KEY"]
        self.nice_to_have = ["HOTEL_LANG"]

    def load(self):
        out = {}
        for key in self.must_have:
            value = os.getenv(key)
            if not value:
                logging.warning("no value")
            out[key] = value
        for key in self.nice_to_have + list(self.common):
            out[key] = os.getenv(key)
        missing = [k for k in ("STOP_A", "STOP_B") if not os.getenv(k)]
        if missing:
            raise RuntimeError(missing)
        for k in STRICT:
            if k not in os.environ:
                raise RuntimeError(k)
        return out

STRICT = {"STRICT_A"} | {"STRICT_B"}
""",
    "app/tables.py": """
import os

PRE = ("", "old-")

def spell(names):
    return [f"{p}{n}" for n in names for p in PRE]

ROOMS: dict[str, list[str]] = {"room": spell(["room-url"]) + ["ROOM_URL"]}
NAMES = {**ROOMS, "pay": ["PAY_URL", "PAY_HOST"]}

def first(candidates):
    for key in candidates:
        value = os.getenv(key)
        if value:
            return value
    raise RuntimeError("none of them")

ALL = {name: first(c) for name, c in NAMES.items()}
""",
    "app/nested.py": """
import os

KEYS = {"card": "CARD_KEY", "bank": "BANK_KEY"}
GROWS = ["GROW_A"]
GROWS.append(input())

class Loader:
    def go(self, kind):
        for k in GROWS:
            os.getenv(k)
        for k in ["PICK_A", "OTHER_B"]:
            if k.startswith("PICK"):
                os.environ[k]
        for k in ["cut-a"]:
            k = k.removeprefix("cut-")
            os.getenv(k)
        os.getenv(kind)
        return os.environ[KEYS[kind]]
""",
    "tests/test_a.py": "import os\nos.environ['TEST_ONLY']\nos.environ['HOTEL_LANG']\nfrom app.keys import must\nmust('TEST_ARG')\n",
    "scripts/run.py": "import os\nos.environ['SCRIPT_ONLY']\n",
    "other/tool.py": "import os\nos.environ['OTHER_TOOL']\n",
}
_WANT = {
    True: "ROOM_API_KEY BOTH_KEY STOP_A STOP_B STRICT_A STRICT_B",
    None: "SOFT_KEY CARD_KEY BANK_KEY IDLE_KEY ONLY_A ONLY_B",
    False: "ROOM_REGION ROOM_NOTE HOTEL_URL HOTEL_KEY HOTEL_LANG COMMON_A COMMON_B room-url old-room-url ROOM_URL PAY_URL PAY_HOST GROW_A",
}
_HARD: list[tuple[str, dict, int]] = [  # one file each: (code, {name: required}, places left)
    ("for k in ['A1', 'B1']:\n    if k == 'A1': continue\n    os.getenv(k)", {}, 1),
    ("K = ['A1', 'B1']\nK.remove('A1')\nfor k in K: os.getenv(k)", {}, 1),
    ("miss = []\nfor k in ('A1', 'B1'):\n    if not os.getenv(k): miss.append(k)\nif miss: raise SystemExit", {"A1": True, "B1": True}, 0),
    ("miss = []\nfor k in ('A1', 'B1'):\n    if not os.getenv(k): miss.append(k)\nif miss: print(miss)", {"A1": False, "B1": False}, 0),
    ("if not any(os.getenv(k) for k in ('A1', 'B1')): raise SystemExit", {"A1": False, "B1": False}, 0),
    ("if not all(os.getenv(k) for k in ('A1', 'B1')): raise SystemExit", {"A1": True, "B1": True}, 0),
    ("v = [os.environ[k] for k in ('A1', 'B1') if k in os.environ]", {"A1": False, "B1": False}, 0),
    ("def f(p, s='KEY'): return os.getenv(f'{p}_{s}')\nf('A'); f('B', s='URL')", {"A_KEY": False, "B_URL": False}, 0),
    ("def f(p): return os.getenv(f'{p}_KEY')\nf('A'); f(input())", {"A_KEY": False}, 1),
    ("def f(n):\n    n = n.upper()\n    return os.getenv(n)\nf('a1')", {"A1": False}, 0),
    ("def f(n): return os.getenv(n)\nlist(map(f, ['A1']))", {}, 1),
    ("class B:\n    names = ['A1']\n    def go(self):\n        for n in self.names: os.getenv(n)\nclass C(B):\n    names = ['B1']\nC().go()", {"A1": False, "B1": False}, 0),
    ("class B:\n    names = ['A1']\n    def go(self):\n        for n in self.names: os.getenv(n)\nb = B(); b.names = [input()]; b.go()", {"A1": False}, 1),
    ("K = 'A1'\ndef s():\n    global K\n    K = input()\nos.environ[K]", {}, 1),
    ("def f(n):\n    os.getenv(n)\n    f(n + 'X')\nf('A1')", {"A1": False, "A1X": False}, 1),
]


def _demo() -> None:
    import tempfile
    from pathlib import Path

    from langgraph_swagger import infra, runenv

    with tempfile.TemporaryDirectory() as t:
        for f, text in _DEMO.items():
            Path(t, f).parent.mkdir(exist_ok=True)
            Path(t, f).write_text(text, "utf-8")
        nodes = [{"name": n, "func": {"file": "app/graph.py", "qualname": n}} for n in ("node_a", "node_b")]
        model = {"graphs": [{"name": "g", "built_at": {"file": "app/graph.py", "line": 1}, "nodes": nodes}]}
        model["infra"] = infra.scan(t, model, ("scripts",))
        rows, made = runenv.needs(model)
        got: dict = {need: {r["name"] for r in rows if r["required"] is need} for need in _WANT}
        for need, names in _WANT.items():
            assert got[need] == set(names.split()), (need, got[need] ^ set(names.split()))
        left = {(m["file"], _DEMO[m["file"]].splitlines()[m["line"] - 1].strip()) for m in made}
        assert left == {("app/nested.py", x) for x in ("os.getenv(k)", "os.environ[k]", "os.getenv(kind)")}, left
        by = {e["name"]: e for e in model["infra"]["env"]}
        assert next(r for r in rows if r["name"] == "ROOM_REGION")["value"] == '"kr"'
        assert by["HOTEL_URL"]["read_by"][0]["named"] == ["app/settings.py", 9], by["HOTEL_URL"]
        assert "required" not in by["TEST_ONLY"] and "required" not in by["SCRIPT_ONLY"] and by["OTHER_TOOL"]["required"] is True
        # no graph to start from: everything but the tests and the left-out folder counts
        alone = {r["name"] for r in runenv.needs({"infra": infra.scan(t, None, ("scripts",))})[0]}
        assert "OTHER_TOOL" in alone and not alone & {"TEST_ONLY", "SCRIPT_ONLY"}
    for code, want, places in _HARD:
        with tempfile.TemporaryDirectory() as t:
            Path(t, "a.py").write_text("import os\n" + code + "\n", "utf-8")
            rows, made = runenv.needs({"infra": infra.scan(t)})
            assert ({r["name"]: r["required"] for r in rows}, len(made)) == (want, places), (code, rows, made)
    print("ok")


if __name__ == "__main__":
    _demo()
