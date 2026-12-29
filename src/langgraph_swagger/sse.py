# ruff: noqa: E501
"""SSE 응답 (Entry points): which Server-Sent Events an API sends, per situation, read from the source text only.

``attach`` puts ``entrypoints[].response`` on the map: the events with their fields, and one *case* per way the
stream can end. Nothing is imported or run, no model is asked, and it works offline.

How it reads. The response's generator is walked statement by statement with the values known at each place (constants,
dicts, f-strings, ``json.dumps`` and its options, pydantic models). Project functions are entered with the values of
that call; both sides of an ``if`` are walked and merged, so a key or an event that only one side has is "sometimes".
A frame is recorded where text in SSE form is yielded or put on a queue. What a node sends (``get_stream_writer`` or a
queue) is read from the node's function and put in the order of the map's graph.

A case is an *ending*: a return, an ``except`` that answers, a loop that breaks off after sending something, the graph
ending early or stopping at ``interrupt``. Its name comes from facts (interrupt, TimeoutError), else from a fixed text
only that case sends, else from the event and its fixed value, else it is the condition as written.

Each row also says who sends it (``w``): "node" with its name, the API's own code before the graph runs ("pre"), after it
("post"), in an error handler inside the graph's loop ("err") or in an ending without the graph ("own"), "api" what the API
passes on while the graph runs, and "x" when the code does not show it: what is made from something taken off
a queue of the project's own, or in a loop over something this code does not make.

Nothing is guessed: a value the code does not fix gets a made-up example of its type and is marked, an event whose
content cannot be read is listed as unknown.

Values are tuples: ("c", value, level) fixed, ("u", text, type, ann) known only at run time, ("s", parts) text,
("d", items, more) dict, ("l", items, more) list, ("json", value, options), ("or", values), ("obj", class, fields, built).
"""

from __future__ import annotations

import ast
import contextlib
import hashlib
import json
import os
import unicodedata
from typing import Any

from langgraph_swagger.static import Project

DEF = (ast.FunctionDef, ast.AsyncFunctionDef)
RESPONSES = {"StreamingResponse", "EventSourceResponse"}
LINES = ("data:", "event:", "id:", "retry:", ":")
FIELDS = ("comment", "id", "event", "data", "retry", "raw")
COMMON = {"get", "put", "run", "close", "stream", "main", "start", "__init__", "append", "update", "send", "invoke", "ainvoke"}  # too many things are called this to go by the name alone
DEPTH, BUDGET, NODE_BUDGET, CASES = 9, 60_000, 8_000, 60
START, END = "__start__", "__end__"
TYPED = {"len": "int", "int": "int", "round": "float", "float": "float", "bool": "bool", "isoformat": "str", "strftime": "str", "hexdigest": "str",
         "lower": "str", "upper": "str", "strip": "str", "replace": "str", "join": "str", "format": "str", "split": "list[str]", "uuid4": "str", "time": "float",
         "perf_counter": "float", "monotonic": "float", "sorted": "list", "list": "list", "str": "str", "sum": "float", "repr": "str"}  # fmt: skip


def text(e: Any, n: int = 90) -> str:
    s = getattr(e, "_text", None)
    if s is None:
        try:
            s = " ".join(ast.unparse(e).split())
        except Exception:
            s = "?"
        with contextlib.suppress(AttributeError):
            e._text = s  # the same places are read once per call that leads there
    return s if len(s) <= n else s[: n - 1] + "…"


def _called(n: Any) -> str:
    f = n.func if isinstance(n, ast.Call) else n
    return getattr(f, "id", None) or getattr(f, "attr", None) or ""


def own(fn: Any) -> Any:
    """The nodes of a function's body without the functions defined in it."""
    todo = list(fn.body)
    while todo:
        n = todo.pop()
        yield n
        if not isinstance(n, (*DEF, ast.Lambda)):
            todo += ast.iter_child_nodes(n)


def yields(fn: Any) -> bool:
    got = getattr(fn, "_yields", None)
    if got is None:
        got = fn._yields = any(isinstance(n, (ast.Yield, ast.YieldFrom)) for n in own(fn))
    return got


def answers(fn: Any) -> bool:
    """A short function that returns something: worth reading for its value alone."""
    got = getattr(fn, "_answers", None)
    if got is None:
        got = fn._answers = (fn.end_lineno or 0) - fn.lineno < 150 and any(isinstance(n, ast.Return) and n.value is not None for n in own(fn))
    return got


def C(v: Any, level: Any = None) -> tuple:
    return ("c", v, level)


def U(txt: str, typ: str | None = None, ann: Any = None) -> tuple:
    return ("u", txt, typ, ann)


def fixed(v: Any) -> bool:
    return v is not None and v[0] == "c"


def same(a: Any, b: Any) -> bool:
    return a is b or (fixed(a) and fixed(b) and type(a[1]) is type(b[1]) and a[1] == b[1]) or a == b


class Fn:
    """A function with the scope it was defined in and the class it was found on."""

    def __init__(self, mod: str, fn: Any, env: dict | None = None, cls: Any = None, slf: Any = None) -> None:
        self.mod, self.fn, self.env, self.cls, self.slf = mod, fn, env, cls, slf


class State:
    """One way through a function: names, what was sent so far, the conditions that led here."""

    def __init__(self, env: dict, path: Any = (), when: Any = ()) -> None:
        self.env, self.path, self.when, self.dead, self.raised = env, list(path), list(when), False, False

    def fork(self) -> State:
        return State(dict(self.env), self.path, self.when)


# A path is a list of what happens, in order: (kind, key, sure, loop, conditions).
#   kind "ev" event · "pay" what a node writes to the stream · "graph" the graph runs · "resp" · "unk" · "call" (key: its endings)
#   sure 0 always · 1 sometimes · 2 may have been sent before an error
def join(paths: list[list]) -> list:
    if len(paths) == 1:
        return list(paths[0])
    n = 0
    while all(len(p) > n for p in paths) and all(p[n][:4] == paths[0][n][:4] for p in paths):
        n += 1
    out, seen = list(paths[0][:n]), {x[:2] for x in paths[0][:n]}
    every = set.intersection(*[{x[:2] for x in p[n:]} for p in paths])
    for p in paths:
        for x in p[n:]:
            if x[:2] not in seen:
                seen.add(x[:2])
                out.append(x if x[:2] in every or x[0] == "resp" else (x[0], x[1], max(1, x[2]), *x[3:]))
    return out


class Reader:
    def __init__(self, p: Project) -> None:
        self.p = p
        self.events: list[dict] = []
        self._ids: dict[str, int] = {}
        self.calls: list[list[dict]] = []  # endings of a call, by the key in a path
        self.pays: list[dict] = []  # what nodes write: {value, chain}
        self.asks: list[tuple] = []  # what interrupt() is given
        self.resp: list[dict] = []
        self.unknown: dict[tuple, str] = {}
        self.org: dict[tuple, set] = {}  # who sends an event the API's code sends: "api", "err", "graph", "?"
        self.of_node = False  # a node's function is being read
        self.hand: dict[tuple, list] = {}  # an error answered inside a loop that is left with it: what is sent for the error
        self.queued = False  # a frame is put on a queue somewhere: what the response takes off one is that
        self.walked: set[int] = set()
        self._defs: dict[tuple, Any] = {}
        self._fields: dict[int, list] = {}
        self._adopt()
        self._short_names()
        self._index()
        self._reset(0)

    def _reset(self, gen: int, budget: int = BUDGET) -> None:
        self.cur: State = State({})
        self.loop = self.depth = self.aside = 0  # aside: functions read for their value only
        self.quiet = self.es = False
        self.gen, self.top, self.budget = gen, 0, budget
        self.rets: list[list] = [[]]
        self.gave: list[list] = [[]]  # what generators yield
        self.brk: list[list] = [[]]
        self.side: list[list] = [[]]  # endings that go on by themselves
        self.inner = [0]  # loops around the current statement, in this function
        self.active: list[tuple] = []
        self.pay: int | None = None  # the node's payload this pass is about
        self.src: list[str] = []  # what the loops around this place go over: "graph", "?" not known, "err" an error handler inside one
        self.gsrc: list[set] = [set()]  # the same for what a generator yields
        self.chunks = False  # the loop being entered reads .content of what it goes over: messages of a model, not the graph's states

    def _adopt(self) -> None:
        """A file named ``*_test.py`` that product code imports is product code (Project leaves test files out)."""
        p = self.p
        for _ in range(3):
            new = False
            for mod in list(p.trees):
                for base, _name in list(p._imports(mod).values()):
                    if not base or base in p.trees or not base.split(".")[-1].endswith("_test"):
                        continue
                    f = os.path.join(p.root, *base.split(".")) + ".py"
                    if os.path.isfile(f):
                        try:
                            with open(f, encoding="utf-8") as fh:
                                p.trees[base] = ast.parse(fh.read())
                            p.files[base] = f
                            new = True
                        except (OSError, SyntaxError, ValueError):
                            continue
            if not new:
                break

    def _short_names(self) -> None:
        """A package below the repo's top (``backend/app``) is imported by its own name: ``app.x`` is ``backend.app.x``."""
        p, tails = self.p, {}
        for mod in p.trees:
            parts = mod.split(".")
            for i in range(1, len(parts)):
                tails.setdefault(".".join(parts[i:]), []).append(mod)
        for mod in list(p.trees):
            imp = p._imports(mod)
            for name, (base, attr) in list(imp.items()):
                whole = f"{base}.{attr}" if attr else base
                if not base or base in p.trees or whole in p.trees:
                    continue
                for k in (base, whole):
                    near = [m for m in tails.get(k, ()) if m.split(".")[0] == mod.split(".")[0]] if len(tails.get(k, ())) > 1 else tails.get(k, ())
                    if len(near) == 1:
                        imp[name] = (near[0][: len(near[0]) - len(k)] + base, attr)
                        break

    def sender(self) -> str:
        return self.src[-1] if self.src else "api"

    def _said(self, kind: str, key: Any) -> None:
        if not self.of_node:
            self.org.setdefault((kind, key), set()).add(self.sender())

    # ---- which functions matter: they write a frame or call one that does
    def _index(self) -> None:
        self.fns: dict[int, tuple] = {}
        self.owner: dict[int, tuple] = {}
        self.at: dict[tuple, int] = {}
        self.names: dict[str, list[int]] = {}
        first, called = set(), {}
        for mod, tree in self.p.trees.items():
            rel = self.p.rel(mod)
            todo: list[tuple] = [(tree, None)]
            while todo:
                n, fn = todo.pop()
                if isinstance(n, ast.ClassDef):
                    for b in n.body:
                        if isinstance(b, DEF):
                            self.owner[id(b)] = (mod, n)
                elif isinstance(n, DEF):
                    i = id(n)
                    self.fns[i] = (mod, n)
                    self.at[(rel, n.lineno)] = i
                    self.names.setdefault(n.name, []).append(i)
                    fn = i if fn is None else fn
                    called[i] = set()
                if fn is not None:
                    if isinstance(n, ast.Constant):
                        if isinstance(n.value, str) and len(n.value) < 80 and n.value.lstrip().startswith(LINES[:4]) or n.value in (":", ": "):
                            first.add(fn)
                    elif isinstance(n, ast.Call):
                        nm = _called(n)
                        called[fn].add(nm)
                        if nm in ("EventSourceResponse", "ServerSentEvent", "get_stream_writer"):
                            first.add(fn)
                    elif isinstance(n, ast.arg) and n.annotation is not None and text(n.annotation).endswith("StreamWriter"):
                        first.add(fn)
                todo += [(c, fn) for c in ast.iter_child_nodes(n)]
        self.first, live = set(first), set(first)
        while True:
            hot = {self.fns[i][1].name for i in live}
            hot = {n for n in hot if n not in COMMON or (n in ("run", "stream") and len(self.names[n]) == 1)}
            new = {i for i, c in called.items() if i not in live and c & hot}
            if not new:
                break
            live |= new
        self.live, self.called = live, called

    # ---- what a name or call stands for
    def resolve(self, mod: str, e: Any) -> Any:
        if not isinstance(e, ast.Name):
            return self.p.resolve(mod, e)
        k = (mod, e.id)
        if k not in self._defs:
            self._defs[k] = self.p.lookup(mod, e.id)
        return self._defs[k]

    def target(self, mod: str, f: Any, env: dict, slf: Any) -> Any:
        """The project function (Fn) or class a call goes to; None when the code does not show it."""
        if isinstance(f, ast.Name):
            v = env.get(f.id)
            if v is not None:
                return v[1] if v[0] in ("fn", "cls") else None
            h = self.resolve(mod, f)
            return Fn(*h) if h and isinstance(h[1], DEF) else h if h and isinstance(h[1], ast.ClassDef) else None
        if not isinstance(f, ast.Attribute):
            return None
        b = f.value
        if isinstance(b, ast.Call) and _called(b) == "super" and slf:
            return self.method(slf, f.attr, up=True)
        if isinstance(b, ast.Name) and b.id in ("self", "cls") and slf:
            return self.method(slf, f.attr)
        v = self.ev(mod, b, env, slf, True)
        if v[0] == "obj":
            return self.method(v[1], f.attr)
        h = self.p.resolve(mod, f)
        if h and isinstance(h[1], DEF):
            o = self.owner.get(id(h[1]))
            return Fn(h[0], h[1], cls=o, slf=o)
        if f.attr in COMMON:
            return None
        got = [i for i in self.names.get(f.attr, ()) if i in self.live and i in self.owner]
        if len(got) > 1:  # one method and its overrides: the one they override
            got = [i for i in got if not self._overrides(i)]
        if len(got) == 1:
            m, fn = self.fns[got[0]]
            return Fn(m, fn, cls=self.owner[got[0]], slf=self.owner[got[0]])
        return None

    def _overrides(self, i: int) -> bool:
        mod, cls = self.owner[i]
        hits = [self.p.resolve(mod, b) for b in cls.bases]
        return any(h and isinstance(h[1], ast.ClassDef) and self.method(h, self.fns[i][1].name) for h in hits)

    def method(self, cls: tuple, name: str, up: bool = False, d: int = 0) -> Fn | None:
        mod, c = cls
        for b in () if up else c.body:
            if isinstance(b, DEF) and b.name == name:
                return Fn(mod, b, cls=cls, slf=cls)
        for b in c.bases if d < 5 else ():
            h = self.p.resolve(mod, b)
            if h and isinstance(h[1], ast.ClassDef) and h[1] is not c:
                r = self.method(h, name, d=d + 1)
                if r:
                    return Fn(r.mod, r.fn, cls=r.cls, slf=cls)
        return None

    def attr_of(self, cls: tuple, name: str, d: int = 0) -> tuple | None:
        mod, c = cls
        for b in c.body:
            if isinstance(b, (ast.Assign, ast.AnnAssign)) and b.value is not None:
                if any(getattr(t, "id", "") == name for t in (b.targets if isinstance(b, ast.Assign) else [b.target])):
                    return mod, b.value, b
        for b in c.bases if d < 5 else ():
            h = self.p.resolve(mod, b)
            if h and isinstance(h[1], ast.ClassDef) and h[1] is not c:
                r = self.attr_of(h, name, d + 1)
                if r:
                    return r
        return None

    def fields(self, cls: tuple, d: int = 0) -> list[tuple]:
        """(name, type, default or None, annotation) of a model or dataclass, inherited ones first."""
        mod, c = cls
        if id(c) in self._fields:
            return self._fields[id(c)]
        out: list[tuple] = []
        for b in c.bases if d < 5 else ():
            h = self.p.resolve(mod, b)
            if h and isinstance(h[1], ast.ClassDef) and h[1] is not c:
                out += self.fields(h, d + 1)
        for st in c.body:
            if not (isinstance(st, ast.AnnAssign) and isinstance(st.target, ast.Name)) or text(st.annotation).startswith("ClassVar"):
                continue
            v = st.value
            if isinstance(v, ast.Call):
                kw = {k.arg: k.value for k in v.keywords}
                v = kw.get("default", v.args[0] if v.args else None)
            dv = C(v.value) if isinstance(v, ast.Constant) and v.value is not ... else None
            out = [f for f in out if f[0] != st.target.id] + [(st.target.id, text(st.annotation), dv, (mod, st.annotation))]
        self._fields[id(c)] = out
        return out

    def model(self, mod: str, ann: Any) -> tuple | None:
        """The project class with fields an annotation names, plain (not optional, not a list of it)."""
        if isinstance(ann, ast.Constant) and isinstance(ann.value, str):
            try:
                ann = ast.parse(ann.value, mode="eval").body
            except SyntaxError:
                return None
        h = self.p.resolve(mod, ann) if isinstance(ann, (ast.Name, ast.Attribute)) else None
        return h if h and isinstance(h[1], ast.ClassDef) and self.fields(h) else None

    def given(self, mod: str, name: str, ann: Any) -> tuple:
        """A value only its declaration is known of."""
        if ann is None:
            return U(name)
        h = self.model(mod, ann)
        return ("obj", h, {}, False) if h else U(name, text(ann), (mod, ann))

    def dump(self, o: tuple, drop_none: bool = False) -> tuple:
        out = []
        for n, t, dv, ann in self.fields(o[1]):
            v = o[2].get(n) or (dv if dv is not None and o[3] else U(n, t, ann))
            out.append((C(n), v, drop_none and "None" in t))
        return ("d", out, not out)

    # ---- values
    def ev(self, mod: str, e: Any, env: dict, slf: Any, quiet: bool = False) -> tuple:
        lv = len(self.active)
        r = lambda x: self.ev(mod, x, env, slf, quiet)  # noqa: E731
        if e is None:
            return C(None, lv)
        if isinstance(e, ast.Constant):
            return C(e.value, lv)
        if isinstance(e, ast.Await):
            return r(e.value)
        if isinstance(e, ast.Name):
            return env[e.id] if e.id in env else self._name(mod, e, lv)
        if isinstance(e, ast.NamedExpr) and isinstance(e.target, ast.Name):
            v = env[e.target.id] = r(e.value)
            return v
        if isinstance(e, ast.JoinedStr):
            ps: list = []
            for x in e.values:
                if isinstance(x, ast.Constant):
                    ps.append(x.value)
                    continue
                v = r(x.value)
                plain = x.conversion == -1 and x.format_spec is None
                if fixed(v) and plain:
                    ps.append(str(v[1]))
                elif v[0] == "s" and plain:
                    ps += v[1]
                else:
                    ps.append(v if plain else U(text(x.value), "str"))
            return ("s", ps)
        if isinstance(e, ast.BinOp):
            return self._bin(e, r)
        if isinstance(e, ast.Dict):
            out: tuple = ("d", [], False)
            for k, v in zip(e.keys, e.values):
                if k is None:
                    out = self.merge(out, r(v))
                else:
                    kk = r(k)
                    out = self.setk(out, kk if fixed(kk) else U(text(k)), r(v))
            return out
        if isinstance(e, (ast.List, ast.Tuple, ast.Set)):
            return ("l", [(r(x), False) for x in e.elts if not isinstance(x, ast.Starred)], any(isinstance(x, ast.Starred) for x in e.elts))
        if isinstance(e, (ast.ListComp, ast.GeneratorExp)):
            return self._comp(mod, e, env, slf, quiet)
        if isinstance(e, ast.IfExp):
            t = self.truth(mod, e.test, env, slf)
            return r(e.body) if t is True else r(e.orelse) if t is False else self.either(r(e.body), r(e.orelse))
        if isinstance(e, ast.BoolOp):
            vs = [r(x) for x in e.values]
            if isinstance(e.op, ast.Or):
                if fixed(vs[0]) and vs[0][1]:
                    return vs[0]
                if len(vs) == 2 and fixed(vs[0]):
                    return vs[1]
                if len(vs) == 2 and (vs[1] == ("d", [], False) or fixed(vs[1]) and vs[1][1] in ("", 0, None)) and vs[0][0] != "u":
                    return vs[0]
            return U(text(e), self.kind(vs[-1]))
        if isinstance(e, ast.Compare) or isinstance(e, ast.UnaryOp) and isinstance(e.op, ast.Not):
            return U(text(e), "bool")
        if isinstance(e, ast.UnaryOp):
            v = r(e.operand)
            return C(-v[1], lv) if fixed(v) and isinstance(e.op, ast.USub) and isinstance(v[1], (int, float)) else U(text(e), self.kind(v))
        if isinstance(e, ast.Attribute):
            return self._attr(mod, e, env, slf, lv, r)
        if isinstance(e, ast.Subscript):
            return self._item(e, r)
        if isinstance(e, ast.Call):
            return self.call(mod, e, env, slf, quiet)
        return U(text(e))

    def _name(self, mod: str, e: ast.Name, lv: int) -> tuple:
        h = self.resolve(mod, e)
        if not h:
            return U(e.id)
        if isinstance(h[1], (ast.Assign, ast.AnnAssign)):
            v = h[1].value
            if isinstance(v, ast.Constant):
                return C(v.value, lv)
            if isinstance(v, ast.Call):
                k = self.p.resolve(h[0], v.func)
                if k and isinstance(k[1], ast.ClassDef):
                    return ("obj", k, {}, False)
            if isinstance(v, (ast.JoinedStr, ast.BinOp, ast.Dict, ast.List, ast.Tuple, ast.Set)):
                return self.ev(h[0], v, {}, None, True)
            return U(e.id, text(h[1].annotation) if isinstance(h[1], ast.AnnAssign) else None)
        return ("fn", Fn(*h)) if isinstance(h[1], DEF) else ("cls", h)

    def _bin(self, e: ast.BinOp, r: Any) -> tuple:
        a, b = r(e.left), r(e.right)
        if isinstance(e.op, ast.Add):
            if a[0] == "l" and b[0] == "l":
                return ("l", a[1] + b[1], a[2] or b[2])
            if fixed(a) and fixed(b) and type(a[1]) is type(b[1]) and isinstance(a[1], (int, float)):
                return C(a[1] + b[1], a[2])
            ps = self.parts(a) + self.parts(b)
            if any(isinstance(x, str) for x in ps):
                return ("s", ps)
        elif isinstance(e.op, ast.BitOr) and a[0] == "d" and b[0] == "d":
            return self.merge(a, b)
        elif fixed(a) and fixed(b) and isinstance(e.op, ast.Mult) and isinstance(a[1], (int, float)) and isinstance(b[1], (int, float)):
            return C(a[1] * b[1], a[2])
        ka, kb = self.kind(a), self.kind(b)
        return U(text(e), ka if ka == kb or kb is None else "float" if {ka, kb} <= {"int", "float"} else None)

    def _comp(self, mod: str, e: Any, env: dict, slf: Any, quiet: bool) -> tuple:
        """One element of a list comprehension, as an example of what the list holds."""
        inner = dict(env)
        for g in e.generators:
            over = self.ev(mod, g.iter, inner, slf, True)
            el = over[1][0][0] if over[0] == "l" and over[1] else self.element(over)
            for n in ast.walk(g.target):
                if isinstance(n, ast.Name):
                    inner[n.id] = el if n is g.target else U(n.id)
        self.loop += 1
        v = self.ev(mod, e.elt, inner, slf, quiet)
        self.loop -= 1
        return ("l", [(v, False)] if v[0] != "u" or v[2] else [], True)

    def element(self, v: tuple) -> tuple:
        """One element of a list whose type is declared (``list[Offer]``)."""
        ann = v[3] if v[0] == "u" else None
        if ann and isinstance(ann[1], ast.Subscript) and _called(ann[1].value) in ("list", "List", "Sequence", "Iterable", "tuple", "set"):
            a = ann[1].slice.elts[0] if isinstance(ann[1].slice, ast.Tuple) else ann[1].slice
            return self.given(ann[0], f"{v[1]}[]", a)
        return U(f"{v[1]}[]" if v[0] == "u" else "item")

    def _attr(self, mod: str, e: ast.Attribute, env: dict, slf: Any, lv: int, r: Any) -> tuple:
        if e.attr == "value" and len(self.asks) == 1 and any(getattr(x, "attr", "") == "interrupts" or getattr(x, "value", "") == "__interrupt__" for x in ast.walk(e.value)):
            return self.asks[0]  # the project asks the user in one place: this is what it asked
        if isinstance(e.value, ast.Name) and e.value.id in ("self", "cls") and slf:
            a = self.attr_of(slf, e.attr)
            if a and isinstance(a[1], ast.Constant):
                return C(a[1].value, lv)
            f = next((f for f in self.fields(slf) if f[0] == e.attr), None)
            return U(text(e), f[1], f[3]) if f else U(text(e))
        b = r(e.value)
        if b[0] == "obj":
            if e.attr in b[2]:
                return b[2][e.attr]
            f = next((f for f in self.fields(b[1]) if f[0] == e.attr), None)
            if f:
                m = self.model(*f[3])
                return ("obj", m, {}, False) if m else f[2] if f[2] is not None and b[3] else U(text(e), f[1], f[3])
        if b[0] == "cls":
            a = self.attr_of(b[1], e.attr)
            if a and isinstance(a[1], ast.Constant):
                return C(a[1].value, lv)
        if e.attr == "value" and fixed(b):  # Kind.X.value
            return b
        return U(text(e), "str" if e.attr == "hex" and "uuid" in text(e.value) else None)

    def _item(self, e: ast.Subscript, r: Any) -> tuple:
        b = r(e.value)
        if isinstance(e.slice, ast.Slice):
            k = self.kind(b)
            return U(text(e), k if k and k.split("[")[0] in ("str", "list") else None)
        k = r(e.slice)
        if b[0] == "d" and fixed(k):
            for kk, v, _ in b[1]:
                if fixed(kk) and kk[1] == k[1]:
                    return v
        if b[0] == "l" and fixed(k) and isinstance(k[1], int) and not b[2] and -len(b[1]) <= k[1] < len(b[1]):
            return b[1][k[1]][0]
        if b[0] == "u" and fixed(k) and isinstance(k[1], int):
            return self.element(b) if b[3] else U(text(e))
        return U(text(e))

    @staticmethod
    def kind(v: tuple) -> str | None:
        """The type a value has, as far as the code says."""
        if v[0] == "u":
            return v[2]
        if v[0] == "or":
            ks = {Reader.kind(x) for x in v[1] if not (fixed(x) and x[1] is None)}
            return ks.pop() if len(ks) == 1 else None
        return type(v[1]).__name__ if fixed(v) and v[1] is not None else {"d": "dict", "l": "list", "s": "str", "json": "str", "obj": "dict"}.get(v[0])

    @staticmethod
    def parts(v: tuple) -> list:
        return list(v[1]) if v[0] == "s" else [v[1]] if fixed(v) and isinstance(v[1], str) else [v]

    def either(self, a: tuple, b: tuple) -> tuple:
        """One of two values. Two dicts become one whose keys are "sometimes" where only one has them."""
        if same(a, b):
            return a
        if a[0] == "d" and b[0] == "d" and not self.differ(a, b):
            ka, kb = ({k[1]: v for k, v, _ in x[1]} for x in (a, b))
            out = [(k, self.either(v, kb[k[1]]) if k[1] in kb else v, o or k[1] not in kb) for k, v, o in a[1]]
            return ("d", out + [(k, v, True) for k, v, _ in b[1] if k[1] not in ka], a[2] or b[2])
        if a[0] == "l" and b[0] == "l":
            if len(a[1]) == len(b[1]) and a[1]:
                return ("l", [(self.either(x, y), o or q) for (x, o), (y, q) in zip(a[1], b[1])], a[2] or b[2])
            if len(a[1]) < len(b[1]):
                a, b = b, a
            n = 0
            while n < len(b[1]) and same(b[1][n][0], a[1][n][0]):
                n += 1
            return ("l", a[1][:n] + [(x, True) for x, _ in a[1][n:]] + [(x, True) for x, _ in b[1][n:]], a[2] or b[2])
        out = []
        for x in (a[1] if a[0] == "or" else [a]) + (b[1] if b[0] == "or" else [b]):
            if not any(same(x, y) for y in out):
                out.append(x)
        return ("or", out[:12])

    @staticmethod
    def differ(a: tuple, b: tuple) -> bool:
        """Two messages, not one with a missing key: their ``type`` says so."""
        ta, tb = ({k[1]: v[1] for k, v, _ in x[1] if k[1] in ("type", "event") and fixed(v)} for x in (a, b))
        return any(k in tb and tb[k] != v for k, v in ta.items())

    @staticmethod
    def setk(d: tuple, k: tuple, v: tuple, opt: bool = False) -> tuple:
        old = next(((i, o) for i, (a, _, o) in enumerate(d[1]) if a[1] == k[1]), None)
        out = [x for x in d[1] if x[0][1] != k[1]]
        if old:
            out.insert(old[0], (k, v, opt and old[1]))
        else:
            out.append((k, v, opt))
        return ("d", out, d[2])

    def merge(self, a: tuple, b: tuple) -> tuple:
        if b[0] == "obj":
            b = self.dump(b)
        if b[0] == "or":
            ds = [x for x in b[1] if x[0] == "d"]
            if ds and all(x[0] == "d" or fixed(x) for x in b[1]):
                m = ds[0]
                for x in ds[1:]:
                    m = self.either(m, x)
                b = ("d", [(k, v, o or len(ds) < len(b[1])) for k, v, o in m[1]], m[2])
        if b[0] != "d":
            return ("d", a[1], True)
        for k, v, o in b[1]:
            a = self.setk(a, k, v, o)
        return ("d", a[1], a[2] or b[2])

    def truth(self, mod: str, t: Any, env: dict, slf: Any) -> bool | None:
        """What a condition comes to with the values known here; None: decided at run time."""
        if isinstance(t, ast.UnaryOp) and isinstance(t.op, ast.Not):
            x = self.truth(mod, t.operand, env, slf)
            return None if x is None else not x
        if isinstance(t, ast.BoolOp):
            xs = [self.truth(mod, x, env, slf) for x in t.values]
            if isinstance(t.op, ast.And):
                return False if False in xs else True if all(x is True for x in xs) else None
            return True if True in xs else False if all(x is False for x in xs) else None
        v = lambda e: self.ev(mod, e, env, slf, True)  # noqa: E731
        if isinstance(t, (ast.Name, ast.Constant)):
            x = v(t)
            if fixed(x):
                return bool(x[1])
            return True if x[0] in ("obj", "fn") or x[0] == "d" and any(not o for _, _, o in x[1]) else None
        if isinstance(t, ast.Compare) and len(t.ops) == 1:
            a, b, op = v(t.left), v(t.comparators[0]), t.ops[0]
            if fixed(a) and fixed(b):
                if isinstance(op, (ast.Eq, ast.Is)):
                    return bool(a[1] == b[1])
                return bool(a[1] != b[1]) if isinstance(op, (ast.NotEq, ast.IsNot)) else None
            if fixed(b) and b[1] is None and a[0] in ("d", "l", "s", "obj", "fn"):
                return isinstance(op, (ast.IsNot, ast.NotEq))
            if fixed(a) and b[0] == "l" and not b[2] and all(fixed(x) for x, _ in b[1]) and isinstance(op, (ast.In, ast.NotIn)):
                return (a[1] in [x[1] for x, _ in b[1]]) == isinstance(op, ast.In)
            return None
        if isinstance(t, ast.Call) and len(t.args) == 2 and _called(t) == "isinstance":
            k = self.kind(v(t.args[0])) if v(t.args[0])[0] != "u" else None
            n = text(t.args[1])
            return k == n if k and n in ("dict", "list", "str", "int", "bool", "bytes", "tuple") else None
        if isinstance(t, ast.Call) and isinstance(t.func, ast.Attribute) and t.func.attr == "startswith" and t.args:
            a, b = v(t.func.value), v(t.args[0])
            return a[1].startswith(b[1]) if fixed(a) and fixed(b) and isinstance(a[1], str) and isinstance(b[1], str) else None
        return None

    # ---- calls
    def call(self, mod: str, e: ast.Call, env: dict, slf: Any, quiet: bool) -> tuple:
        f, nm, lv = e.func, _called(e), len(self.active)
        r = lambda x: self.ev(mod, x, env, slf, quiet)  # noqa: E731
        kw = {k.arg: k.value for k in e.keywords if k.arg}
        attr = isinstance(f, ast.Attribute)
        if nm == "dumps" and e.args:
            o = {k: v.value for k, v in kw.items() if isinstance(v, ast.Constant)}
            sep = r(kw["separators"]) if "separators" in kw else None
            for k in e.keywords:
                got = r(k.value) if k.arg is None else ("",)  # json.dumps(body, **options)
                for n, x, _ in got[1] if got[0] == "d" else ():
                    if fixed(n) and fixed(x):
                        o[n[1]] = x[1]
                    elif fixed(n) and n[1] == "separators":
                        sep = x
            if sep and sep[0] == "l" and len(sep[1]) == 2 and all(fixed(x) for x, _ in sep[1]):
                o["separators"] = [x[1] for x, _ in sep[1]]
            return ("json", r(e.args[0]), o)
        if attr and nm in ("model_dump_json", "json"):
            b = r(f.value)
            return ("json", self.dump(b, "exclude_none" in kw), {"compact": True}) if b[0] == "obj" else U(text(e), "str")
        if attr and nm in ("model_dump", "dict"):
            b = r(f.value)
            return self.dump(b, "exclude_none" in kw) if b[0] == "obj" else U(text(e), "dict")
        if nm == "asdict" and e.args:
            b = r(e.args[0])
            return self.dump(b) if b[0] == "obj" else U(text(e), "dict")
        if nm == "jsonable_encoder" and e.args:
            b = r(e.args[0])
            return self.dump(b) if b[0] == "obj" else b
        if nm == "dict" and not attr:
            d: tuple = ("d", [], False)
            for a in e.args:
                d = self.merge(d, r(a))
            for k in e.keywords:
                d = self.merge(d, r(k.value)) if k.arg is None else self.setk(d, C(k.arg, lv), r(k.value))
            return d
        if nm == "str" and not attr and e.args:
            v = r(e.args[0])
            return v if v[0] == "s" or fixed(v) and isinstance(v[1], str) else U(text(e.args[0]), "str")
        if attr and nm in ("encode", "decode", "strip", "rstrip", "lstrip"):
            b = r(f.value)
            return b if b[0] in ("s", "c", "json", "or") else U(text(e), "str")
        if attr and nm == "join" and e.args:
            return self._joined(e, r(f.value), r(e.args[0]))
        if attr and isinstance(f.value, ast.Name) and e.args and nm in ("append", "update", "setdefault") and f.value.id in env:
            d, k = env[f.value.id], r(e.args[0])
            if d[0] == "l" and nm == "append":
                env[f.value.id] = ("l", d[1] + [(k, self.loop > 0)], d[2])
                return C(None)
            if d[0] == "d" and nm == "update":
                env[f.value.id] = self.merge(d, k)
                return C(None)
            if d[0] == "d" and nm == "setdefault" and len(e.args) == 2 and fixed(k):
                have = next((x for x in d[1] if x[0][1] == k[1]), None)
                if not have or have[2]:
                    env[f.value.id] = self.setk(d, k, r(e.args[1]) if not d[2] else U(k[1]))
                return U(text(e))
        if nm == "ServerSentEvent":
            got = {k: r(v) for k, v in kw.items()} | ({"data": r(e.args[0])} if e.args else {})
            src = self.p._imports(mod).get("ServerSentEvent", ("",))[0]
            if src.startswith("fastapi"):  # FastAPI writes data as JSON; raw_data as it is
                raw = got.pop("raw_data", None)
                got = got | ({"data": ("json", got["data"], {"compact": True})} if "data" in got else {}) | ({"data": raw} if raw else {})
            return ("sse", got)
        if nm in RESPONSES:
            return self.response(mod, e, env, slf)
        if nm in ("put", "put_nowait", "send", "publish") and e.args and not quiet:
            v = r(e.args[-1] if nm != "put" or len(e.args) == 1 else e.args[1])
            if self.frames(v):
                self.queued = True
                self.emit(mod, e, v)
                return C(None)
        if nm in ("create_task", "wait_for", "shield", "ensure_future", "aiter", "aclosing", "anext") and e.args:
            return r(e.args[0])
        w = env.get(f.id) if isinstance(f, ast.Name) else r(f) if isinstance(f, ast.Call) and _called(f) == "get_stream_writer" else None
        if nm == "get_stream_writer":
            return ("writer",)
        if w and w[0] == "writer" and e.args and not quiet:
            chain = [a[1] for a in self.active] + [[self.p.rel(mod), e.lineno]]
            self.pays.append({"value": self._tag(r(e.args[0])), "chain": chain})
            self.cur.path.append(("pay", len(self.pays) - 1, 0, self.loop > 0, tuple(self.cur.when)))
            return C(None)
        if attr and nm in ("astream", "astream_events", "stream") and not self.target(mod, f, env, slf):
            sm = r(kw["stream_mode"]) if "stream_mode" in kw else C("events" if nm == "astream_events" else "values")
            sure = "stream_mode" in kw or nm == "astream_events" or self._compiled(mod, f.value, env)
            q = self.ev(mod, e.args[0], env, slf, True) if e.args else None  # a graph takes a state or a Command, never a text
            if q and (q[0] == "s" or fixed(q) and isinstance(q[1], str) or q[0] == "u" and q[2] == "str") or not sure and self.chunks:  # llm.astream(...): the API calls a model itself
                return ("stream", sm, "api")
            if not quiet:
                self.cur.path.append(("graph", (self.p.rel(mod), e.lineno), 0, self.loop > 0, tuple(self.cur.when)))
            return ("stream", sm, "graph" if sure else "?")
        if attr and nm in ("invoke", "ainvoke", "batch", "abatch") and not quiet and not self.target(mod, f, env, slf):
            self.cur.path.append(("inv", (self.p.rel(mod), e.lineno), 0, False, ()))  # may be a graph: no ending with it is said to run none
        t = self.target(mod, f, env, slf)
        if isinstance(t, tuple) and isinstance(t[1], ast.ClassDef):
            vals = {}
            for x, a in zip(self.fields(t), e.args):
                vals[x[0]] = r(a)
            for k, v in kw.items():
                vals[k] = r(v)
            return ("obj", t, vals, not any(k.arg is None for k in e.keywords))
        if isinstance(t, Fn):
            return self.enter(mod, e, t, env, slf, quiet)
        if not quiet:
            for a in [*e.args, *(k.value for k in e.keywords)]:  # coroutines and frames handed on
                a = a.value if isinstance(a, ast.Starred) else a
                if isinstance(a, (ast.Call, ast.ListComp, ast.GeneratorExp)):
                    r(a)
                elif isinstance(a, (ast.List, ast.Tuple)):
                    for x in a.elts:
                        if isinstance(x, ast.Call):
                            r(x)
        if attr and nm in ("get", "get_nowait") and not e.args and not e.keywords:
            return ("relay", None)  # what comes off a queue
        if attr and nm == "get" and e.args:  # a key of a known dict
            b, k = r(f.value), r(e.args[0])
            if b[0] == "d" and fixed(k):
                hit = next((x for x in b[1] if fixed(x[0]) and x[0][1] == k[1]), None)
                if hit:
                    return hit[1] if not hit[2] else self.either(hit[1], r(e.args[1]) if len(e.args) > 1 else C(None))
        return U(text(e), None if nm == "time" and not (attr and getattr(f.value, "id", "") == "time") else TYPED.get(nm) if nm not in self.names else None)

    def _compiled(self, mod: str, e: Any, env: dict, d: int = 0) -> bool:
        """The name stands for a compiled graph: ``builder.compile()``, a prebuilt agent, or a function that returns one."""
        if isinstance(e, ast.Await):
            e = e.value
        if isinstance(e, ast.Call):
            if _called(e) in ("compile", "create_react_agent", "create_agent"):
                return True
            h = self.p.resolve(mod, e.func) if isinstance(e.func, (ast.Name, ast.Attribute)) else None
            if d > 2 or not h or not isinstance(h[1], DEF):
                return False
            rets = [n.value for n in own(h[1]) if isinstance(n, ast.Return) and n.value is not None]
            local = {t.id: n.value for n in own(h[1]) if isinstance(n, ast.Assign) for t in n.targets if isinstance(t, ast.Name)}
            return bool(rets) and all(self._compiled(h[0], local.get(getattr(v, "id", ""), v), {}, d + 1) for v in rets)
        h = self.resolve(mod, e) if isinstance(e, ast.Name) and e.id not in env else None
        return bool(h and d < 3 and isinstance(h[1], (ast.Assign, ast.AnnAssign)) and h[1].value is not None and self._compiled(h[0], h[1].value, {}, d + 1))

    def _tag(self, v: tuple) -> tuple:
        """Constants of a node's payload remember that their level counts from the node, not from the API."""
        if fixed(v):
            return C(v[1], ("pay", v[2] if isinstance(v[2], int) else 10**6))
        if v[0] == "d":
            return ("d", [(self._tag(k) if fixed(k) else k, self._tag(x), o) for k, x, o in v[1]], v[2])
        return ("or", [self._tag(x) for x in v[1]]) if v[0] == "or" else v

    def _joined(self, e: ast.Call, sep: tuple, items: tuple) -> tuple:
        if not (fixed(sep) and items[0] == "l" and not items[2]):
            return U(text(e), "str")
        ps: list = []
        for i, (x, o) in enumerate(items[1]):
            y = ([sep[1]] if i else []) + self.parts(x)
            ps += [("opt", y)] if o else y
        return ("s", ps)

    def response(self, mod: str, e: ast.Call, env: dict, slf: Any) -> tuple:
        kw = {k.arg: k.value for k in e.keywords}
        gen = e.args[0] if e.args else kw.get("content")
        es = _called(e) == "EventSourceResponse"
        if self.gen:  # a response made while sending another one is read by this code, not sent
            return U("response")
        mt = self.ev(mod, kw["media_type"], env, slf, True) if "media_type" in kw else None
        if not es and mt and fixed(mt) and "event-stream" not in str(mt[1]):
            return U("not sse")
        head = self.ev(mod, kw["headers"], env, slf, True) if "headers" in kw else ("d", [], False)
        items = [(str(k[1]), str(v[1]) if fixed(v) else None) for k, v, _ in head[1] if fixed(k)] if head[0] == "d" else []
        ctype = next((v for k, v in items if k.lower() == "content-type"), None) or ("text/event-stream" if es else mt[1] if mt and fixed(mt) else None)
        if ctype and ctype.startswith("text/") and "charset" not in ctype:
            ctype += "; charset=utf-8"  # Starlette adds it to every text type
        self.resp.append({"how": _called(e), "site": [self.p.rel(mod), e.lineno], "type": ctype, "headers": [[k.lower(), v] for k, v in items if k.lower() != "content-type"],
                          "more": head[0] != "d" or head[2], "sse": es or bool(mt and fixed(mt) or ctype and "event-stream" in ctype)})  # fmt: skip
        self.cur.path.append(("resp", len(self.resp) - 1, 0, False, ()))
        keep, self.es = self.es, es
        self.gen += 1
        if gen is not None:
            self.top = len(self.active) + 1
            v = self.ev(mod, gen, env, slf)
            if v[0] == "u" and self.resp[-1]["sse"]:  # what is sent is made somewhere this code does not show
                at = (self.p.rel(mod), getattr(gen, "lineno", e.lineno))
                self.unknown[at] = text(gen, 80)
                self.org.setdefault(("unk", at), set()).add("?")
                self.cur.path.append(("unk", at, 0, True, tuple(self.cur.when)))
        self.gen -= 1
        self.es = keep
        return ("resp",)

    def enter(self, mod: str, e: ast.Call, t: Fn, env: dict, slf: Any, quiet: bool) -> tuple:
        """A project function, with the values of this call."""
        fn = t.fn
        gen = yields(fn)
        live = id(fn) in self.live or t.env is not None or gen
        plain = U(text(e), text(fn.returns) if fn.returns else None, (t.mod, fn.returns) if fn.returns else None)
        if not live and not (self.aside < 2 and answers(fn)):
            for a in [*e.args, *(k.value for k in e.keywords)] if not quiet else ():
                if isinstance(a, ast.Call):
                    self.ev(mod, a, env, slf)
            return plain
        if len(self.active) >= DEPTH or any(a[0] is fn for a in self.active) or self.budget < 0 or (quiet and gen):
            return plain
        new = self._bind(mod, e, t, env, slf, quiet)
        self.active.append((fn, [self.p.rel(mod), e.lineno]))
        if not quiet and not self.quiet:
            self.walked.add(id(fn))
        keep = (self.cur, self.loop, self.quiet)
        self.depth += 1
        self.aside += not live
        self.quiet = self.quiet or quiet
        st = self.cur = State(new, [], keep[0].when)
        self.rets.append([])
        self.gave.append([])
        self.gsrc.append(set())
        self.brk.append([])
        self.side.append([])
        self.inner.append(0)
        try:
            self.block(t.mod, fn.body, st, t.slf)
        finally:
            rets, gave, gsrc = self.rets.pop(), self.gave.pop(), self.gsrc.pop()
            self.brk.pop()
            self.inner.pop()
            rets += [(C(None), f.path, f.when, at) for f, at in self.side.pop()]
            self.active.pop()
            self.depth -= 1
            self.aside -= not live
            self.cur, self.loop, self.quiet = keep
        if not st.dead:
            rets.append((C(None), st.path, st.when, [self.p.rel(t.mod), fn.end_lineno]))
        if not quiet and not self.quiet:
            n0 = len(keep[0].when)
            ends = [{"path": p, "when": w[n0:], "at": at, "fn": fn.name} for _, p, w, at in rets]
            if any(x["path"] for x in ends):
                self.calls.append(ends)
                self.cur.path.append(("call", len(self.calls) - 1, 0, self.loop > 0, tuple(self.cur.when)))
        v = None
        for x in gave if gen else [r[0] for r in rets]:
            v = x if v is None else self.either(v, x)
        if gen:
            return ("gen", v, frozenset(gsrc))
        v = v or C(None)
        if v[0] == "u" and fn.returns is not None:
            h = self.model(t.mod, fn.returns)
            return ("obj", h, {}, False) if h else U(text(e), text(fn.returns), (t.mod, fn.returns))
        return U(text(e), v[2], v[3]) if v[0] == "u" else v

    def _bind(self, mod: str, e: ast.Call, t: Fn, env: dict, slf: Any, quiet: bool) -> dict:
        a = t.fn.args
        names, new = [x.arg for x in a.posonlyargs + a.args], dict(t.env) if t.env else {}
        defaults = dict(zip(names[len(names) - len(a.defaults) :], a.defaults)) | {x.arg: d for x, d in zip(a.kwonlyargs, a.kw_defaults) if d is not None}
        if t.cls and names and names[0] in ("self", "cls"):
            names = names[1:]
        for x in a.posonlyargs + a.args + a.kwonlyargs:
            new[x.arg] = self.ev(t.mod, defaults[x.arg], {}, None, True) if x.arg in defaults else ("writer",) if x.annotation is not None and text(x.annotation).endswith("StreamWriter") else self.given(t.mod, x.arg, x.annotation)
        extra: tuple = ("d", [], False)
        rest: list = []
        for i, x in enumerate(e.args):
            if isinstance(x, ast.Starred):
                rest = []
                break
            v = self.ev(mod, x, env, slf, quiet)
            if i < len(names):
                new[names[i]] = v
            else:
                rest.append((v, False))
        for k in e.keywords:
            v = self.ev(mod, k.value, env, slf, quiet)
            if k.arg is None:
                extra = self.merge(extra, v)
            elif k.arg in new:
                new[k.arg] = v
            else:
                extra = self.setk(extra, C(k.arg, len(self.active)), v)
        if a.kwarg:
            new[a.kwarg.arg] = extra
        elif extra[1]:  # f(**known)
            new |= {k[1]: v for k, v, _ in extra[1] if k[1] in new}
        if a.vararg:
            new[a.vararg.arg] = ("l", rest, not rest)
        return new

    # ---- frames
    def frames(self, v: tuple) -> list[dict]:
        """The SSE frames a value is, field by field; [] when it is not SSE text."""
        if v[0] == "sse":
            return [v[1]]
        if v[0] == "or":
            return next((f for f in map(self.frames, v[1]) if f), [])
        if v[0] == "json":
            return []
        flat: list[tuple] = []

        def go(xs: list, o: bool) -> None:
            for x in xs:
                if not isinstance(x, str) and x[0] == "opt":
                    go(x[1], True)
                else:
                    flat.append((x, o))

        go(self.parts(v), False)
        if not flat or not isinstance(flat[0][0], str) or not flat[0][0].lstrip().startswith(LINES):
            return []
        lines: list[list] = [[]]
        for x, o in flat:
            for i, seg in enumerate(x.replace("\r\n", "\n").split("\n") if isinstance(x, str) else [x]):
                if i:
                    lines.append([])
                if seg != "":
                    lines[-1].append((seg, o))
        out: list[dict] = [{}]
        for ln in lines:
            if not ln:
                if out[-1]:
                    out.append({})
                continue
            h = ln[0][0]
            k, colon, rest = h.partition(":") if isinstance(h, str) else ("", "", "")
            if not colon or k.strip() not in ("data", "event", "id", "retry", ""):
                continue
            val = ([rest.removeprefix(" ")] if rest.removeprefix(" ") else []) + [x for x, _ in ln[1:]]
            one = C(val[0], len(self.active)) if len(val) == 1 and isinstance(val[0], str) else val[0] if len(val) == 1 else ("s", val) if val else C("", len(self.active))
            key = k.strip() or "comment"
            if key == "data" and "data" in out[-1]:  # one value over several data: lines
                one = ("s", [*self.parts(out[-1]["data"]), "\n", *self.parts(one)])
            out[-1][key] = one
            if ln[0][1]:
                out[-1].setdefault("?", set()).add(key)
        return [f for f in out if f]

    def emit(self, mod: str, node: Any, v: tuple) -> None:
        for f in [] if self.quiet else self.frames(v):
            maybe = f.pop("?", set())
            data = f.get("data")
            body = data[1] if data and data[0] == "json" else data
            if body and body[0] == "or" and sum(x[0] == "d" for x in body[1]) > 1:  # several messages through one line
                for x in body[1]:
                    self._named(mod, node, {**f, "data": ("json", x, data[2]) if data[0] == "json" else x}, data, x, maybe, True)
                continue
            self._named(mod, node, f, data, body, maybe, False)

    def _named(self, mod: str, node: Any, f: dict, data: tuple | None, body: tuple | None, maybe: set, some: bool) -> None:
        """A frame under the name it goes by: its event: line, else the payload's own type."""
        key, name = None, f.get("event")
        if name is None and body and body[0] == "d":  # no event: line, so the payload says what it is
            key, name = next(((k[1], x) for want in ("type", "event") for k, x, _ in body[1] if fixed(k) and k[1] == want), (None, None))
        if name is None and "comment" in f and not data:
            name = C(": " + str(f["comment"][1])) if fixed(f["comment"]) else C(":")
        alts = name[1] if name and name[0] == "or" else [name]
        for one in alts:
            g = dict(f)
            if len(alts) > 1 and key:
                d = self.setk(body, C(key), one)
                g["data"] = ("json", d, data[2]) if data[0] == "json" else d
            elif len(alts) > 1:
                g["event"] = one
            self._event(mod, node, g, one, maybe, some or len(alts) > 1)

    def _event(self, mod: str, node: Any, f: dict, name: tuple | None, maybe: set, some: bool) -> None:
        chain = [a[1] for a in self.active] + [[self.p.rel(mod), node.lineno]]
        level = name[2] if fixed(name) and name[2] is not None else len(chain) - 1
        if self.pay is not None:
            chain = self.pays[self.pay]["chain"]
            level = level[1] if isinstance(level, tuple) else len(chain) - 1
        elif isinstance(level, tuple):
            level = len(chain) - 1
        site = chain[min(level, len(chain) - 1)]
        rec = {"name": str(name[1]) if fixed(name) else None, "site": site, "at": chain[-1], "f": [[k, self.out(f[k]), *([1] if k in maybe else [])] for k in FIELDS if k in f]}
        k = json.dumps(rec, ensure_ascii=False, default=str, sort_keys=True)
        i = self._ids.get(k)
        if i is None:
            i = self._ids[k] = len(self.events)
            self.events.append({**rec, "chain": [c for c in chain if c != site][-6:]})
        if self.pay is None:
            self._said("ev", i)
        self.cur.path.append(("ev", i, int(some), self.loop > 0, tuple(self.cur.when)) if self.pay is None else ("ev", i, int(some), self.loop > 0, tuple(self.cur.when), self.pay))

    # ---- what goes to the map: {c} fixed, {x,t,s} example + type + source, {o} object, {l} list, {s} text, {j} JSON, {r} one of
    def out(self, v: tuple, depth: int = 0) -> dict:
        k = v[0]
        if fixed(v):
            if v[1] is not None and not isinstance(v[1], (str, int, float, bool)):
                return {"x": "예시", "t": type(v[1]).__name__, "s": ""}
            return {"c": v[1]} | ({"p": repr(v[1])} if isinstance(v[1], float) else {})
        if k == "obj":
            return self.out(self.dump(v), depth) if depth < 5 else {"x": {}, "t": "dict", "s": ""}
        if k == "json":
            o = v[2]
            return {"j": self.out(v[1], depth), "a": o.get("ensure_ascii") is not False and not o.get("compact")} | ({"k": 1} if o.get("compact") else {}) | ({"sep": o["separators"]} if o.get("separators") else {}) | ({"n": 1} if o.get("indent") else {})
        if k == "d":
            items = [[str(a[1]), self.out(b, depth + 1), *([1] if o else [])] for a, b, o in v[1] if fixed(a)]
            return {"o": items} | ({"m": 1} if v[2] or len(items) < len(v[1]) else {})
        if k == "l":
            return {"l": [self.out(x, depth + 1) for x, _ in v[1][:12]]} | ({"m": 1} if v[2] or any(o for _, o in v[1]) else {})
        if k in ("s", "opt"):
            ps = [({"c": x} if isinstance(x, str) else self.out(x, depth + 1)) for x in v[1] if isinstance(x, str) or x[0] != "opt"]
            return {"s": ps} if ps else {"c": ""}
        if k == "or":
            alts = [x for x in v[1] if not (fixed(x) and x[1] is None)]
            got: list[dict] = []
            for x in alts:
                y = self.out(x, depth + 1)
                if y not in got:
                    got.append(y)
            none = {"z": 1} if len(alts) < len(v[1]) else {}
            return (got[0] if len(got) == 1 else {"r": got} if got else {"c": None}) | none
        if k == "u":
            if v[3] and depth < 4:
                mod, ann = v[3]
                m = self.model(mod, ann)
                if m:
                    return self.out(("obj", m, {}, False), depth + 1)
                el = self.element(v)
                if el[0] == "obj":
                    return {"l": [self.out(el, depth + 1)], "m": 1}
            return {"x": sample(v[2], v[1]), "t": bare(v[2]), "s": v[1][:80]}
        return {"x": "예시", "t": None, "s": ""}

    # ---- statements
    def block(self, mod: str, body: list, st: State, slf: Any) -> None:
        side = self.side[-1]
        for i, x in enumerate(body):
            self.budget -= 1
            if st.dead or self.budget < 0:
                return
            self.cur = st
            n = len(side)
            self.stmt(mod, x, st, slf)
            new = side[n:]
            del side[n:]
            for f, at in new:  # an ending of its own goes through the rest by itself
                self.block(mod, body[i + 1 :], f, slf)
                if not f.dead:
                    side.append((f, at))

    def stmt(self, mod: str, x: Any, st: State, slf: Any) -> None:
        rel = self.p.rel(mod)
        ev = lambda e, q=self.quiet: self.ev(mod, e, st.env, slf, q)  # noqa: E731
        if isinstance(x, DEF):
            st.env[x.name] = ("fn", Fn(mod, x, st.env, slf=slf))
        elif isinstance(x, (ast.Assign, ast.AnnAssign)):
            if x.value is not None:
                v = self._yielded(mod, x.value, st, slf) if isinstance(x.value, (ast.Yield, ast.YieldFrom)) else ev(x.value)
                if v[0] == "u" and not v[2] and isinstance(x, ast.AnnAssign):
                    v = self.given(mod, v[1], x.annotation)
                for t in x.targets if isinstance(x, ast.Assign) else [x.target]:
                    self._store(mod, t, v, st, slf)
        elif isinstance(x, ast.AugAssign):
            if isinstance(x.target, ast.Name):
                a, b = st.env.get(x.target.id), ev(x.value)
                grow = a and self.loop == 0 and isinstance(x.op, ast.Add) and a[0] in ("s", "c") and b[0] in ("s", "c", "json", "u")
                if a and a[0] == "l" and b[0] == "l":
                    st.env[x.target.id] = ("l", a[1] + b[1], a[2] or b[2] or self.loop > 0)
                else:
                    st.env[x.target.id] = ("s", self.parts(a) + self.parts(b)) if grow and isinstance(self.parts(a)[0], str) else U(x.target.id, self.kind(a) if a else None)
        elif isinstance(x, ast.Expr):
            e = x.value.value if isinstance(x.value, ast.Await) else x.value
            if isinstance(e, (ast.Yield, ast.YieldFrom)):
                self._yielded(mod, e, st, slf)
            else:
                ev(e)
        elif isinstance(x, ast.Return):
            v = ev(x.value)
            self.rets[-1].append((v, list(st.path), list(st.when), [rel, x.lineno]))
            st.dead = True
        elif isinstance(x, ast.Raise):
            st.dead = st.raised = True
        elif isinstance(x, (ast.Break, ast.Continue)):
            self.brk[-1].append((st.fork(), [rel, x.lineno], isinstance(x, ast.Break)))
            st.dead = True
        elif isinstance(x, ast.If):
            t = self.truth(mod, x.test, st.env, slf)
            self.ev(mod, x.test, st.env, slf, True)
            cond = text(x.test, 160)
            a, b = st.fork(), st.fork()
            if t is None:
                a.when.append((cond, True, rel, x.lineno))
                b.when.append((cond, False, rel, x.lineno))
            for f, body, no in ((a, x.body, False), (b, x.orelse, True)):
                if t is no:
                    f.dead = True
                else:
                    self.block(mod, body, f, slf)
            self.mix(st, [a, b], known=t is not None)
        elif isinstance(x, (ast.For, ast.AsyncFor, ast.While)):
            self._loop(mod, x, st, slf)
        elif isinstance(x, (ast.With, ast.AsyncWith)):
            for w in x.items:
                v = ev(w.context_expr)
                if isinstance(w.optional_vars, ast.Name):
                    st.env[w.optional_vars.id] = v
            self.block(mod, x.body, st, slf)
        elif isinstance(x, (ast.Try, getattr(ast, "TryStar", ast.Try))):
            self._try(mod, x, st, slf)
        elif isinstance(x, ast.Match):
            subj, forks = ev(x.subject), []
            for c in x.cases:
                pat = c.pattern
                if isinstance(pat, ast.MatchValue) and fixed(subj) and self.truth(mod, ast.Compare(ast.Constant(subj[1]), [ast.Eq()], [pat.value]), st.env, slf) is False:
                    continue
                f = st.fork()
                f.when.append((f"{text(x.subject)} = {text(pat)}", True, rel, pat.lineno))
                self.block(mod, c.body, f, slf)
                forks.append(f)
            whole = bool(x.cases) and isinstance(x.cases[-1].pattern, ast.MatchAs) and x.cases[-1].pattern.pattern is None and x.cases[-1].guard is None
            self.mix(st, forks + ([] if whole and forks else [st.fork()]))

    def _store(self, mod: str, t: Any, v: tuple, st: State, slf: Any) -> None:
        if isinstance(t, ast.Name):
            st.env[t.id] = v
        elif isinstance(t, (ast.Tuple, ast.List)):
            for j, q in enumerate(t.elts):
                if isinstance(q, ast.Name):
                    st.env[q.id] = v[1][j][0] if v[0] == "l" and not v[2] and j < len(v[1]) else U(q.id)
        elif isinstance(t, ast.Subscript) and isinstance(t.value, ast.Name):
            d, k = st.env.get(t.value.id), self.ev(mod, t.slice, st.env, slf, True)
            if d and d[0] == "d":
                st.env[t.value.id] = self.setk(d, k, v) if fixed(k) else ("d", d[1], True)
        elif isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name):
            o = st.env.get(t.value.id)
            if o and o[0] == "obj":
                st.env[t.value.id] = ("obj", o[1], {**o[2], t.attr: v}, o[3])

    def _loop(self, mod: str, x: Any, st: State, slf: Any) -> None:
        keep, self.chunks = self.chunks, isinstance(getattr(x, "target", None), ast.Name) and any(isinstance(n, ast.Attribute) and n.attr == "content" and getattr(n.value, "id", "") == x.target.id for b in x.body for n in ast.walk(b))
        over = None if isinstance(x, ast.While) else self.ev(mod, x.iter, st.env, slf, self.quiet)
        self.chunks = keep
        src = self._over(x, over)
        a = st.fork()
        if over is not None:
            val = over[1] if over[0] == "gen" and over[1] is not None else over[1][0][0] if over[0] == "l" and over[1] else self.element(over) if over[0] == "u" else U(text(x.target))
            if isinstance(x.target, ast.Name):
                a.env[x.target.id] = ("relay", val) if over[0] == "gen" and over[1] is not None and self.frames(over[1]) else val
            else:
                self._store(mod, x.target, val, a, slf)
        for n in ast.walk(x):  # a name written in the loop is not the constant it started as
            old = a.env.get(n.id) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store) and x.body and n is not getattr(x, "target", None) else None
            if old and old[0] in ("c", "s", "d", "obj", "or"):
                a.env[n.id] = U(n.id, self.kind(old))
        self.loop += 1
        self.src += src
        self.inner[-1] += 1
        n0, b0 = len(a.path), len(self.brk[-1])
        ways = self._modes(mod, x, over, a) if over is not None and over[0] == "stream" else None
        if ways:  # one pass per stream mode, and for "custom" one per payload a node writes
            got = []
            for w, pay in ways:
                self.pay = pay
                self.block(mod, x.body, w, slf)
                self.pay = None
                got.append(w.path)
            a.path = join([a.path, *got])
        else:
            self.block(mod, x.body, a, slf)
        self.loop -= 1
        del self.src[len(self.src) - len(src) :]
        self.inner[-1] -= 1
        out, left = st.fork(), self.brk[-1][b0:]
        del self.brk[-1][b0:]
        broke = [(f, at) for f, at, brk in left if brk]
        self.mix(a, [a, *(f for f, _, brk in left if not brk)])  # "continue" goes on with the next round
        a.dead = False
        once = isinstance(x, ast.While) and self.truth(mod, x.test, st.env, slf) is True
        have, ends = {p[:2] for p in a.path}, []
        for f, at in broke:  # it sends something of its own and leaves the loop: an ending. Not so inside another loop
            tail = [(*p[:3], False, *p[4:]) for p in f.path[n0:] if p[:2] not in have and p[0] != "graph"]
            if self.quiet or self.inner[-1] or not any(p[0] in ("ev", "call") and p[2] == 0 for p in tail):
                a.path = join([a.path, f.path])
                continue
            for w in f.when:
                if w[0].startswith("except"):
                    self.hand[(w[2], w[3])] = tail
            f.path = a.path[:n0] + [(*p[:2], max(1, p[2]), *p[3:]) if p[0] != "graph" else p for p in a.path[n0:]] + tail
            ends.append((f, at))
        self.mix(st, [a] if once else [out, a])
        st.when = out.when
        self.block(mod, x.orelse, st, slf)
        self.side[-1] += ends

    @staticmethod
    def _over(x: Any, over: tuple | None) -> list[str]:
        """Who sends what this loop sends: [] nothing new to say, else one of "graph" and "?"."""
        if over is None:  # while: something taken off a queue
            return ["?"] if any(isinstance(n, ast.Call) and _called(n) in ("get", "get_nowait") and not n.args and not n.keywords for b in x.body for n in ast.walk(b)) else []
        if over[0] == "stream":
            return [] if over[2] == "api" else [over[2]]
        if over[0] == "gen":
            who = {"api" if o == "err" else o for o in over[2]}
            return [] if who <= {"api"} else list(who) if len(who) == 1 else ["?"]
        return ["?"] if over[0] == "relay" or isinstance(x, ast.AsyncFor) and over[0] in ("u", "or") else []

    def _try(self, mod: str, x: Any, st: State, slf: Any) -> None:
        b, rel, n0 = st.fork(), self.p.rel(mod), len(st.path)
        self.block(mod, x.body, b, slf)
        before = st.path + [(p[0], p[1], 2, *p[3:]) for p in b.path[n0:]]
        forks = []
        for h in x.handlers:
            c = State(dict(st.env), before, st.when)
            c.when.append((f"except {text(h.type)}" if h.type else "except", True, rel, h.lineno))
            if h.name:
                c.env[h.name] = U(h.name, "Exception")
            inside = bool(self.src)
            if inside:  # the graph did not send this: the API answers its error
                self.src.append("err")
            self.block(mod, h.body, c, slf)
            if inside:
                self.src.pop()
            forks.append(c)
        if not b.dead:
            self.block(mod, x.orelse, b, slf)
        for f in [b, *forks]:
            if x.finalbody:
                dead, f.dead = f.dead, False
                self.block(mod, x.finalbody, f, slf)
                f.dead = f.dead or dead
        # an error that is answered (a frame in the handler, or only failures go on): each handler is an ending of its own
        said = [f for f in forks if not f.dead and (b.dead or any(p[0] in ("ev", "call") and p[2] == 0 for p in f.path[n0:]))]
        if said and not self.quiet and not self.inner[-1]:
            self.side[-1] += [(f, [rel, f.when[len(st.when)][3]]) for f in said]
            forks = [f for f in forks if f not in said]
        self.mix(st, [b, *forks])

    def _modes(self, mod: str, x: Any, over: tuple, a: State) -> list | None:
        m, t = over[1], x.target
        modes = [y for y, _ in m[1]] if m[0] == "l" else [m]
        pair = isinstance(t, ast.Tuple) and len(t.elts) >= 2
        if not all(fixed(y) for y in modes) or (not pair and len(modes) > 1):
            return None
        out = []
        for y in modes:
            for pay in range(len(self.pays)) if y[1] == "custom" and self.pays else [None]:
                f, d = a.fork(), t.elts[-1] if pair else t
                if pair and isinstance(t.elts[-2], ast.Name):
                    f.env[t.elts[-2].id] = y
                v = self.pays[pay]["value"] if pay is not None else U(text(d), "custom" if y[1] == "custom" else None)
                if isinstance(d, ast.Name):
                    f.env[d.id] = v if pay is not None else U(d.id)
                elif isinstance(d, ast.Tuple):
                    self._store(mod, d, v, f, None)
                f.when.append((f"stream_mode {y[1]}", True, "", 0))
                out.append((f, pay))
        return out

    def mix(self, st: State, forks: list[State], known: bool = False) -> None:
        alive = [f for f in forks if not f.dead]
        if not alive:
            st.dead = True
            st.raised = all(f.raised for f in forks)
            return
        if len(alive) == 1:
            st.env, st.path = alive[0].env, alive[0].path
            if len(forks) > 1 and not known and not all(f.raised for f in forks if f.dead):  # "if bad: raise": what goes on needs no condition
                st.when = alive[0].when
            return
        env = alive[0].env
        for f in alive[1:]:
            env = {k: self.either(env[k], f.env[k]) if k in env and k in f.env and env[k] is not f.env[k] else env.get(k, f.env.get(k)) for k in {**env, **f.env}}
        st.env, st.path = env, join([f.path for f in alive])

    def _yielded(self, mod: str, e: Any, st: State, slf: Any) -> tuple:
        v = self.ev(mod, e.value, st.env, slf, self.quiet)
        if isinstance(e, ast.YieldFrom):
            return U("yield from")
        self.gave[-1].append(v)
        self.gsrc[-1].add(self.sender())
        if self.quiet or v[0] == "relay" and v[1] is not None:
            return U("sent")
        if self.frames(v):
            self.emit(mod, e, v)
        elif self.gen and len(self.active) == self.top:  # only what the response's own generator yields goes out
            fs = [k[1] for k, _, _ in v[1] if fixed(k)] if v[0] == "d" else []
            if self.es and any(k in FIELDS for k in fs):  # sse-starlette: a dict of fields, or plain data
                self.emit(mod, e, ("sse", {k[1]: x for k, x, _ in v[1] if fixed(k)}))
            elif self.es and v[0] not in ("gen", "resp"):
                self.emit(mod, e, ("sse", {"data": v}))
            elif v[0] == "json" or v[0] == "s" and any(isinstance(x, str) and x.strip() or x[0] == "json" for x in v[1]) or fixed(v) and isinstance(v[1], str):
                kind = next((x[1] for x in self.parts(v) if not isinstance(x, str) and x[0] == "json" and x[1][0] == "d"), None)
                self._event(mod, e, {"raw": v}, next((x for k, x, _ in kind[1] if k[1] == "type" and fixed(x)), None) if kind else None, set(), False)  # text that is not in the SSE form goes out as it is
            elif v[0] in ("u", "s", "c", "or", "d", "obj", "relay"):
                at = (self.p.rel(mod), e.lineno)
                self.unknown[at] = text(e.value, 80) if e.value is not None else ""
                self._said("unk", at)
                st.path.append(("queue" if v[0] == "relay" else "unk", at, 0, self.loop > 0, tuple(st.when)))
        return U("sent")

    # ---- where reading starts
    def run(self, f: Fn, gen: int = 0, budget: int = BUDGET, es: bool = False) -> list[dict]:
        self._reset(gen, budget)
        self.es, self.top = es, 0
        self.walked.add(id(f.fn))
        a, env = f.fn.args, {}
        for x in a.posonlyargs + a.args + a.kwonlyargs:
            if x.arg not in ("self", "cls"):
                env[x.arg] = ("writer",) if x.annotation is not None and text(x.annotation).endswith("StreamWriter") else self.given(f.mod, x.arg, x.annotation)
        if a.kwarg:
            env[a.kwarg.arg] = ("d", [], True)
        if a.vararg:
            env[a.vararg.arg] = ("l", [], True)
        st = State(env)
        self.block(f.mod, f.fn.body, st, f.slf)
        out = self.rets[0] + [(None, x.path, x.when, at) for x, at in self.side[0]] + ([] if st.dead else [(None, st.path, st.when, [self.p.rel(f.mod), f.fn.end_lineno])])
        return [{"path": p, "when": w, "at": at, "fn": f.fn.name, "sent": v is not None and any(x[0] == "resp" for x in (v[1] if v[0] == "or" else [v]))} for v, p, w, at in out]

    def find_asks(self) -> None:
        for mod, fn in list(self.fns.values()):
            for n in own(fn):
                if isinstance(n, ast.Call) and _called(n) == "interrupt" and n.args:
                    self._reset(0)
                    self.asks.append(self.ev(mod, n.args[0], {}, None, True))


def bare(t: str | None) -> str | None:
    """A type without what only the server needs: ``Annotated[list[dict], add]`` is ``list[dict]``."""
    if not t or not t.startswith("Annotated["):
        return t
    try:
        return ast.unparse(ast.parse(t, mode="eval").body.slice.elts[0])
    except (SyntaxError, AttributeError):
        return t


def sample(t: str | None, src: str = "") -> Any:
    """A made-up value of a type. Never taken from the project."""
    if not t:
        return "예시"
    try:
        e = ast.parse(t.strip("'\""), mode="eval").body
    except SyntaxError:
        return "예시"
    while True:
        if isinstance(e, ast.BinOp):
            e = e.right if isinstance(e.left, ast.Constant) and e.left.value is None else e.left
        elif isinstance(e, ast.Subscript) and _called(e.value) in ("Optional", "Annotated", "Union", "Final", "Required", "NotRequired"):
            e = e.slice.elts[0] if isinstance(e.slice, ast.Tuple) else e.slice
        else:
            break
    if isinstance(e, ast.Subscript):
        nm, inner = _called(e.value), e.slice
        if nm == "Literal":
            one = inner.elts[0] if isinstance(inner, ast.Tuple) else inner
            return one.value if isinstance(one, ast.Constant) else "예시"
        if nm in ("list", "List", "Sequence", "set", "Set", "tuple", "Tuple", "Iterable"):
            one = sample(ast.unparse(inner.elts[0] if isinstance(inner, ast.Tuple) else inner))
            return [one]
        return {} if nm in ("dict", "Dict", "Mapping") else "예시"
    nm = _called(e)
    if nm == "str" and "uuid" in src:
        return "예시-0001"
    return {"int": 1, "float": 0.5, "bool": True, "dict": {}, "list": [], "NoneType": None, "datetime": "2026-01-01T09:00:00", "date": "2026-01-01", "UUID": "예시-0001"}.get(nm, "예시")


# --------------------------------------------------------------------------- the graph: what runs before an ending
class Flow:
    """Which nodes of a graph run, and in which order, when it ends at one place."""

    def __init__(self, g: dict) -> None:
        self.g = g
        self.nodes = {n["id"]: n for n in g["nodes"]}
        self.out: dict[str, list[dict]] = {}
        self.into: dict[str, list[dict]] = {}
        for e in g["edges"]:
            self.out.setdefault(e["source"], []).append(e)
            self.into.setdefault(e["target"], []).append(e)
        self.asks = [n["id"] for n in g["nodes"] if any(x["kind"] == "interrupt" for x in n.get("events") or [])]
        self.ends = [e for e in self.into.get(END, [])]

    def before(self, to: str) -> set[str]:
        seen, todo = {to}, [to]
        while todo:
            for e in self.into.get(todo.pop(), ()):
                if e["source"] not in seen:
                    seen.add(e["source"])
                    todo.append(e["source"])
        return seen

    def groups(self, n: str) -> list[tuple[set, list]]:
        """The ways on from a node: (targets that all run, conditions)."""
        always, by = set(), {}
        for e in self.out.get(n, ()):
            if e.get("kind") != "conditional":
                always.add(e["target"])
                continue
            who = (e.get("branch") or {}).get("func") or {}
            arg = next((p["name"] for p in (who.get("sig") or {}).get("params") or []), "state")
            for c in e.get("conds") or [None]:
                k = (who.get("line"), c["line"]) if c else (e["target"],)
                by.setdefault(k, (set(always), [plain(x, arg) for x in c["conds"]] if c else []))[0].add(e["target"])
        return [(t | always, c) for t, c in by.values()] or ([(always, [])] if always else [])

    def way(self, *last: str) -> dict:
        """Nodes that may run and that surely run before the graph ends at one of ``last``, their order, known conditions."""
        may = set().union(*(self.before(x) for x in last))
        ways = {n: [g for g in self.groups(n) if g[0] & may] for n in may if n not in last}
        sure = {n: set(may) for n in may} | {x: set() for x in last}
        for _ in range(len(may) + 1):
            new = {}
            for n in may:
                got = [set().union(*[{t} | sure.get(t, set()) for t in g[0] if t in may]) for g in ways.get(n, [])]
                new[n] = set.intersection(*got) if got and n not in last else set()
            if new == sure:
                break
            sure = new
        must = sure.get(START, set(may)) | (set(last) if len(last) == 1 else set())
        conds = {}
        for n in must | {START}:
            cs = [set(c) for _, c in ways.get(n, [])]
            conds[n] = set.intersection(*cs) if cs else set()
        layer = {START: 0}
        for _ in range(len(may)):
            moved = False
            for n in list(layer):
                for e in self.out.get(n, ()):
                    t = e["target"]
                    if t in may and layer.get(t, -1) < layer[n] + 1 <= len(may) and not self.back(t, n):
                        layer[t], moved = layer[n] + 1, True
            if not moved:
                break
        return {"may": may, "must": must, "conds": conds, "layer": layer, "again": {n for n in may if n in self.after(n)}}

    def back(self, t: str, n: str) -> bool:
        """``n`` -> ``t`` goes back: ``t`` already comes before ``n``."""
        return t in self.before(n) and t != n or t == n

    def after(self, n: str) -> set:
        seen, todo = set(), [n]
        while todo:
            for e in self.out.get(todo.pop(), ()):
                if e["target"] not in seen:
                    seen.add(e["target"])
                    todo.append(e["target"])
        return seen


class _Plain(ast.NodeTransformer):
    def __init__(self, arg: str) -> None:
        self.arg = arg

    def _is(self, n: Any) -> bool:
        return isinstance(n, ast.Name) and n.id == self.arg

    def visit_Name(self, n: ast.Name) -> Any:
        return ast.Name("state") if n.id == self.arg else n

    def visit_Subscript(self, n: ast.Subscript) -> Any:
        if self._is(n.value) and isinstance(n.slice, ast.Constant):
            return ast.Attribute(ast.Name("state"), str(n.slice.value))
        return self.generic_visit(n)

    def visit_Call(self, n: ast.Call) -> Any:
        if isinstance(n.func, ast.Attribute) and n.func.attr == "get" and self._is(n.func.value) and len(n.args) == 1 and isinstance(n.args[0], ast.Constant):
            return ast.Attribute(ast.Name("state"), str(n.args[0].value))
        return self.generic_visit(n)


def plain(cond: str, arg: str) -> str:
    """A condition with the state written one way: ``s["x"]``, ``s.get("x")`` and ``s.x`` are ``state.x``."""
    try:
        e = _Plain(arg).visit(ast.parse(cond, mode="eval")).body
        return negated(ast.unparse(e.operand)) if isinstance(e, ast.UnaryOp) and isinstance(e.op, ast.Not) else ast.unparse(e)
    except (SyntaxError, ValueError):
        return cond


FLIP = {ast.Is: ast.IsNot, ast.IsNot: ast.Is, ast.Eq: ast.NotEq, ast.NotEq: ast.Eq, ast.In: ast.NotIn, ast.NotIn: ast.In,
        ast.Lt: ast.GtE, ast.GtE: ast.Lt, ast.Gt: ast.LtE, ast.LtE: ast.Gt}  # fmt: skip


def negated(c: str) -> str:
    """The opposite of a condition, as one would write it: ``not x is None`` is ``x is not None``."""
    if not _parses(c):
        return f"not ({c})"
    e = ast.parse(c, mode="eval").body
    if isinstance(e, ast.UnaryOp) and isinstance(e.op, ast.Not):
        return ast.unparse(e.operand)
    if isinstance(e, ast.Compare) and len(e.ops) == 1:
        return ast.unparse(ast.Compare(e.left, [FLIP[type(e.ops[0])]()], e.comparators))
    return ast.unparse(ast.UnaryOp(ast.Not(), e))


def _parses(c: str) -> bool:
    try:
        ast.parse(c, mode="eval")
        return True
    except (SyntaxError, ValueError):
        return False


# --------------------------------------------------------------------------- endings -> cases
class Cases:
    """The cases of one API: its endings, with the graph's own endings where it runs one."""

    def __init__(self, r: Reader, nodes: dict[str, list], graphs: list[dict], known: dict[str, dict]) -> None:
        self.r, self.nodes, self.graphs, self.known = r, nodes, graphs, known

    # ---- calls inside a path
    def sig(self, path: list) -> tuple:
        """What a path sends, for telling endings apart."""
        out: list = []
        for x in path:
            if x[0] == "call":
                out += {y for e in self.r.calls[x[1]] for y in self.sig(e["path"])}
            elif x[0] in ("ev", "unk") and x[2] != 2:
                out.append((x[0], self.r.events[x[1]]["name"] or x[1] if x[0] == "ev" else x[1], self.r.events[x[1]]["site"][1] if x[0] == "ev" else 0))
        return tuple(sorted(set(out), key=str))

    def has_graph(self, path: list) -> bool:
        return any(x[0] == "graph" or x[0] == "call" and any(self.has_graph(e["path"]) for e in self.r.calls[x[1]]) for x in path)

    def flat(self, path: list) -> list:
        """Every call replaced by what it sends; more than one ending merged ("sometimes")."""
        out: list = []
        for x in path:
            if x[0] != "call":
                out.append(x)
                continue
            for y in join([self.flat(e["path"]) for e in self.r.calls[x[1]]]):
                out.append((y[0], y[1], max(x[2], y[2]), x[3] or y[3], *y[4:]))
        return out

    def ends(self, path: list, when: list, at: list, d: int = 0) -> list[dict]:
        """The endings a path has: one call is followed ending by ending (the one that runs the graph, else the last), the others are merged."""
        pick = []
        failed, errors, path = any(w[0].startswith("except") for w in when), [], list(path)
        for i, x in enumerate(path if not failed else ()):  # around the graph's run: an error that is answered is an ending of its own
            if x[0] != "call" or x[2] == 2 or x[3] or not self.has_graph(path[: i + 1]):
                continue
            es = self.r.calls[x[1]]
            bad = [e for e in es if any(w[0].startswith("except") for w in e["when"]) and any(p[0] in ("ev", "call") and p[2] != 2 for p in e["path"])]
            if bad and len(bad) < len(es):
                before = [(*p[:2], 2, *p[3:]) if p[0] != "resp" and self.has_graph([p]) else p for p in path[:i]]
                errors += [{"path": self.flat(before + e["path"] + path[i + 1 :]), "when": when + e["when"], "at": e["at"]} for e in bad]
                self.r.calls.append([e for e in es if e not in bad])
                path[i] = ("call", len(self.r.calls) - 1, *x[2:])
        if failed:  # an error can come at any moment of what ran before: that is not followed ending by ending
            path = [(*x[:2], 2, *x[3:]) if x[0] == "call" and self.has_graph([x]) else x for x in path]
        for i, x in enumerate(path):
            if x[0] == "call" and x[2] != 2 and not x[3] and not failed:
                es = self.r.calls[x[1]]
                if len({self.sig(e["path"]) for e in es}) > 1 and all(self.sig(e["path"]) for e in es) or len(es) == 1 or self.has_graph([x]):
                    pick.append((self.has_graph([x]), len(es) > 1, i))
        if not pick or d > 12:
            return [{"path": self.flat(path), "when": when, "at": at}, *errors]
        many = [p for p in pick if p[0] or p[1]] or pick
        i = max(many)[2]
        x, out, seen = path[i], [], {}
        for e in self.r.calls[x[1]]:
            k = (self.sig(e["path"]), tuple(w[0] for w in e["when"] if w[0].startswith("except")))
            if k not in seen:
                seen[k] = e
        for e in seen.values():
            mid = [(y[0], y[1], max(x[2], y[2]), *y[3:]) for y in e["path"]]
            # a call this ending goes through is followed further; what comes before and after it is merged
            for sub in self.ends(mid, when + (e["when"] if len(seen) > 1 else []), e["at"], d + 1):
                if sub["path"] or len(seen) == 1:
                    out.append({**sub, "path": self.flat(path[:i]) + sub["path"] + self.flat(path[i + 1 :])})
        return (out + errors)[:CASES]

    # ---- who sends it
    def places(self, path: list) -> list[dict]:
        """Who sends each thing on a path of the API's own code."""
        k = next((i for i, x in enumerate(path) if x[0] == "graph"), None)
        return [self.place(x, "own" if k is None else "pre" if i < k else "post") for i, x in enumerate(path)]

    def place(self, x: tuple, at: str) -> dict:
        who = self.r.org.get(("unk" if x[0] == "queue" else x[0], x[1]), {"api"})
        who = {"api"} if who == {"api", "err"} else who
        return {"w": {"?": "x", "graph": "api", "err": "err"}.get(next(iter(who)), at) if len(who) == 1 else "x"}

    # ---- the graph's part
    def node_items(self, g: dict, nid: str, events: dict[int, list], seen: tuple = ()) -> list:
        """What a node sends, in order, with the graphs inside it."""
        n = next((x for x in g["nodes"] if x["id"] == nid), None)
        if n is None:
            return []
        out = []
        for x in self.flat(self.nodes.get(f"{g['id']}\n{nid}", [])):
            if x[0] == "pay":
                out += [(*y[:2], max(x[2], y[2]), x[3], x[4]) for y in events.get(x[1], ())]
            elif x[0] in ("ev", "unk"):
                out.append(x)
        inner = [n.get("subgraph"), *((e.get("extra") or {}).get("graph") for e in n.get("events") or [] if e["kind"] == "subgraph")]
        for gid in dict.fromkeys(x for x in inner if x and x not in seen):
            sub = self.known.get(gid)
            if sub:
                fl = Flow(sub)
                way = fl.way(END) if fl.ends else None
                for m in sorted(sub["nodes"], key=lambda m: (way or {"layer": {}})["layer"].get(m["id"], 99)):
                    sure = way and m["id"] in way["must"]
                    out += [(y[0], y[1], y[2] if sure else max(1, y[2]), y[3] or bool(way and m["id"] in way["again"]), y[4]) for y in self.node_items(sub, m["id"], events, (*seen, gid))]
        return out

    def speaks(self, g: dict, nid: str, seen: tuple = ()) -> bool:
        """The node may call a model (its tokens can stream): a model call, an agent, or a graph inside it."""
        n = next((x for x in g["nodes"] if x["id"] == nid), {})
        return bool(n.get("subgraph")) or any(e["kind"] in ("llm", "subgraph", "agent") for e in n.get("events") or []) or n.get("kind") not in (None, "function")

    def guards(self, g: dict, nid: str, x: tuple, conds: set) -> int | None:
        """0 the event surely goes out, 1 sometimes, None never: its conditions against the ones known to hold after the node."""
        n = next(m for m in g["nodes"] if m["id"] == nid)
        fn = self.r.at.get(((n.get("func") or {}).get("file"), (n.get("func") or {}).get("line")))
        if fn is None or not x[4]:
            return x[2]
        fn = self.r.fns[fn][1]
        arg = next((a.arg for a in fn.args.posonlyargs + fn.args.args if a.arg not in ("self", "cls")), "state")
        rets = [v.value for v in own(fn) if isinstance(v, ast.Return) and v.value is not None]
        back = {}
        if len(rets) == 1 and isinstance(rets[0], ast.Dict):  # {"blocked": blocked}: the name is what the state gets
            back = {v.id: k.value for k, v in zip(rets[0].keys, rets[0].values) if isinstance(v, ast.Name) and isinstance(k, ast.Constant)}
        left = 0
        for cond, yes, *_ in x[4]:
            c = f"state.{back[cond]}" if cond in back else plain(cond, arg)
            if cond not in back and any(f"state.{w}" in c for w in n.get("writes") or []):
                left += 1
                continue
            pos, neg = plain(c, arg), negated(c)
            hold = True if pos in conds else False if neg in conds else None
            if hold is None:
                left += 1
            elif hold != yes:
                return None
        return 1 if left else 0

    def with_graph(self, end: dict, g: dict, events: dict[int, list]) -> list[dict]:
        """One ending of the API, once per way the graph can stop."""
        path = end["path"]
        k = next(i for i, x in enumerate(path) if x[0] == "graph")
        pre, tail = path[:k], path[k + 1 :]
        j = max((i + 1 for i, x in enumerate(tail) if x[3] or len(x) > 5), default=0)
        inside, post = [x for x in tail[:j]], tail[j:]
        asked = asks_user
        stream = [x for x in inside if len(x) < 6 and not asked(x[4])]
        ask = [(*x[:2], 0, False, x[4]) for x in inside if len(x) < 6 and asked(x[4])]
        flow, hitl = Flow(g), asked(end["when"])
        put = lambda *ps: [self.place(x, at) for at, xs in ps for x in xs]  # noqa: E731
        failed = any(w[0].startswith("except") for w in end["when"])
        if failed:
            # what the reading of the "try" left uncut goes out after the error. A "try" inside a loop says nothing about what came before the loop
            own_ = next((self.r.hand[(w[2], w[3])] for w in end["when"] if w[0].startswith("except") and (w[2], w[3]) in self.r.hand), None)
            hers = {x[:2] for x in self.flat(own_)} if own_ is not None else None
            late = [x for x in stream if x[2] != 2 and (hers is None or x[:2] in hers)]
            post, stream = late + post, [x for x in stream if x not in late]
            if hers is not None:
                pre = [(*x[:2], 2, *x[3:]) if x[2] == 1 and x[0] in ("ev", "unk") else x for x in pre]
            who: dict[tuple, list] = {}
            mid = []
            for n in self.order(flow):
                for x in self.node_items(g, n, events):
                    mid.append((*x[:2], 2, x[3], x[4]))
                    who.setdefault(x[:2], []).append(n)
            mid = uniq(mid + [(*x[:2], 2, *x[2 + 1 :]) for x in stream])
            return [{**end, "ran": 1, "path": pre + mid + post, "place": put(("pre", pre)) + [by_node(who[x[:2]]) if x[:2] in who else self.place(x, "post") for x in mid] + put(("post", post)), "stop": "error"}]
        stops: list[tuple] = []
        if flow.asks and (hitl or not self.splits_ask(end)):
            stops += [("ask", (n,), None) for n in flow.asks]
        if not hitl:
            plain_ = list(dict.fromkeys(e["source"] for e in flow.ends if e.get("kind") != "conditional"))  # one normal end, wherever it is drawn from
            stops += [("end", tuple(plain_), None)] if plain_ else []
            stops += [("end", (e["source"],), e) for e in {e["source"]: e for e in flow.ends if e.get("kind") == "conditional"}.values()]
        if not stops:
            return [{**end, "ran": 1, "path": pre + stream + ask + post, "place": put(("pre", pre), ("post", stream + ask + post)), "stop": "ask" if hitl else "end"}]
        out = []
        for how, lasts, e in stops:
            way, last = flow.way(*lasts), lasts[0]
            if not any(n in way["layer"] for n in lasts):
                continue
            final = next((c for t, c in flow.groups(last) if END in t), []) if how == "end" and e else []
            who = {}
            mid, asks_at = [], next((x["line"] for x in flow.nodes[last].get("events") or [] if x["kind"] == "interrupt"), None) if how == "ask" else None
            for layer in sorted({v for n, v in way["layer"].items() if n in way["may"]}):
                here = [n for n in way["layer"] if way["layer"][n] == layer and n in way["may"] and n in flow.nodes]
                sent = {n: self.node_items(g, n, events) for n in here}
                par = sum(bool(v) and n in way["must"] for n, v in sent.items()) > 1
                for n in here:
                    conds = way["conds"].get(n, set()) | (set(final) if n in lasts and e else set())
                    for x in sent[n]:
                        ev = self.r.events[x[1]] if x[0] == "ev" else None
                        if n == last and asks_at and ev and ev["at"][0] == (flow.nodes[n].get("func") or {}).get("file") and ev["at"][1] > asks_at:
                            continue  # after the question: the next request
                        sure = self.guards(g, n, x, conds)
                        if sure is None:
                            continue
                        some = sure or n not in way["must"]
                        who.setdefault(x[:2], []).append(n)
                        mid.append((x[0], x[1], int(bool(some)), x[3] or n in way["again"], x[4], layer if par and n in way["must"] else None))
            talk = any(self.speaks(g, n) for n in way["may"] if n in flow.nodes)
            said = [x for x in stream if talk or not any(w[0] == "stream_mode messages" for w in x[4])]
            conds = [c for n in way["layer"] if n in way["must"] for c in sorted(way["conds"].get(n, ()))] + list(final)
            mid, more = uniq(mid), said + (ask if how == "ask" else []) + post
            out.append({**end, "ran": 1, "path": pre + mid + more, "place": put(("pre", pre)) + [by_node(who[x[:2]]) for x in mid] + put(("post", more)), "last": last if len(lasts) == 1 else None, "stop": how, "graph": list(dict.fromkeys(conds)), "size": len(way["may"]) + (1000 if how == "end" and not e else 0),
                        "from": [(flow.nodes[last].get("func") or {}).get("file"), asks_at] if asks_at else self._branch(e)})  # fmt: skip
        return out or [{**end, "ran": 1, "path": pre + stream + ask + post, "place": put(("pre", pre), ("post", stream + ask + post)), "stop": "ask" if hitl else "end"}]  # the map does not show how the graph is wired

    @staticmethod
    def _branch(e: dict | None) -> list | None:
        f = ((e or {}).get("branch") or {}).get("func") or {}
        c = next((c for c in (e or {}).get("conds") or []), None)
        return [f["file"], c["line"]] if f.get("file") and c else None

    def splits_ask(self, end: dict) -> bool:
        return any(_asks(w[0]) for w in end["when"])

    @staticmethod
    def order(flow: Flow) -> list[str]:
        layer = flow.way(END)["layer"] if flow.ends else {}
        return sorted((n for n in flow.nodes), key=lambda n: layer.get(n, 99))

    # ---- one API
    def build(self, ends: list[dict], gids: list[str]) -> dict | None:
        r = self.r
        got = [e for x in ends for e in self.ends(x["path"], x["when"], x["at"])]
        got = [e for e in got if any(p[0] == "resp" for p in e["path"]) and any(p[0] in ("ev", "unk", "queue", "graph") for p in e["path"])]
        sent = [p for e in got for p in e["path"] if p[0] == "ev"]
        resps = [r.resp[p[1]] for e in got for p in e["path"] if p[0] == "resp"]
        if not got or not any(x["sse"] for x in resps) and not sent:
            return None
        graph = next((self.known[g] for g in gids if g in self.known), None)
        events: dict[int, list] = {}  # what a node's payload becomes on the wire
        for e in got:
            held = next((p[4] for p in e["path"] if p[0] == "graph"), ())
            for p in e["path"]:
                if len(p) > 5 and all(p[1] != q[1] for q in events.setdefault(p[5], [])):
                    some = any(c not in held and not c[0].startswith("stream_mode ") for c in p[4])
                    events[p[5]].append((*p[:2], int(some), *p[3:]))
        cases = []
        for e in got:
            e = {**e, "path": [("unk", *p[1:]) if p[0] == "queue" else p for p in e["path"] if p[0] != "resp" and not (p[0] == "queue" and self.r.queued)]}
            cases += self.with_graph(e, graph, events) if graph and any(p[0] == "graph" for p in e["path"]) else [{**e, "place": self.places(e["path"]), "stop": "error" if any(w[0].startswith("except") for w in e["when"]) else "ask" if asks_user(e["when"]) else "end"}]
        cases = [c for c in cases if any(p[0] in ("ev", "unk") for p in c["path"])]
        return self.finish(cases, resps[0], graph) if cases else None

    def finish(self, cases: list[dict], resp: dict, graph: dict | None = None) -> dict:
        r, used = self.r, {}
        for c in cases:
            c["ran"] = 1 if c.get("ran") or any(p[0] == "graph" for p in c["path"]) else None if any(p[0] == "inv" for p in c["path"]) else 0
            c["fr"] = self.rows([(p, w) for p, w in zip(c["path"], c["place"]) if p[0] in ("ev", "unk")], [w for w in c["when"]] + [(x, True, "", 0) for x in c.get("graph") or []], c["stop"] == "error")
        kept: dict[str, dict] = {}
        for c in cases:  # two endings that send the same are one case, unless one is an error or a question
            k = json.dumps([[(f["e"], f.get("opt"), f.get("rep")) for f in c["fr"]], c["stop"]], default=str)
            kept.setdefault(k, c)
        cases = list(kept.values())[:CASES]
        ends = [c for c in cases if c["stop"] == "end"]
        full = max(ends, key=lambda c: (bool(c.get("size")), c.get("size") or 0, not c["when"] or not c["when"][-1][1], len(c["fr"])), default=None)
        names = Names(r, cases, full)
        order = {"end": 0, "ask": 1, "stop": 2, "error": 3}
        out = []
        for c in cases:
            group = "stop" if c["stop"] == "end" and c is not full else c["stop"]
            conds, where, notes = names.conditions(c)
            name, pub, by, sub = names.name(c, group)
            out.append({"name": name, "pub": pub, "by": by, "sub": sub, "last": sub, "ran": c["ran"], "held": [w[0] for w in c["when"] if w[1] and not w[0].startswith(("stream_mode ", "except"))], "group": group, "conds": conds, "notes": notes, "where": where, "fr": c["fr"]})
        out.sort(key=lambda c: order[c["group"]])
        names.unique(out)
        self.gates(out)
        docs = {}
        for f in (f for c in out for f in c["fr"] if f.get("w") == "node"):
            for n in (f["n"], *f.get("also", ())):
                docs.setdefault(n, self.doc(graph, n))
        events = []
        for c in out:
            for f in c["fr"]:
                if isinstance(f["e"], int):
                    if f["e"] not in used:
                        used[f["e"]] = len(events)
                        events.append(r.events[f["e"]])
                    f["e"] = used[f["e"]]
        for c in out:  # changes when anything this case sends does: what an AI filled in for it no longer fits then
            c["dg"] = hashlib.sha1(json.dumps([[events[f["e"]]["f"] if f["e"] is not None else f["u"], f.get("rep"), f.get("opt"), f.get("cut")] for f in c["fr"]], ensure_ascii=False).encode()).hexdigest()
        unknown = sorted({tuple(f["u"]) for c in out for f in c["fr"] if "u" in f})
        return {"kind": "sse", "how": resp["how"], "site": resp["site"], "type": resp["type"], "headers": resp["headers"], "more_headers": bool(resp["more"]),
                "graph": (graph or {}).get("id"), "docs": {n: d for n, d in docs.items() if d}, "events": events, "cases": out, "unknown": [[*u, r.unknown.get(u, "")] for u in unknown], "partial": r.budget < 0}  # fmt: skip

    def doc(self, g: dict | None, nid: str) -> str:
        """The first line of the docstring of a node's function."""
        f = next((n.get("func") or {} for n in (g or {}).get("nodes") or [] if n["id"] == nid), {})
        i = self.r.at.get((f.get("file"), f.get("line")))
        return (ast.get_docstring(self.r.fns[i][1]) or "").strip().split("\n")[0][:160] if i is not None else ""

    @staticmethod
    def gates(out: list[dict]) -> None:
        """Endings that never run the graph, under the first condition two of them share. Said only where another ending does run it."""
        off = [c for c in out if c["ran"] == 0]
        if not any(c["ran"] for c in out):
            off = []
        for c in out:
            c.pop("ran") if c["ran"] is None or not any(x.get("ran") for x in out) else None
        for c in off:
            gate = next((h for h in c["held"] if sum(h in x["held"] for x in off) > 1), None)
            if gate:
                c["gate"] = gate
        for c in out:
            del c["held"]

    def rows(self, path: list, held: list, failed: bool) -> list[dict]:
        known = {(w[0], w[1]) for w in held}
        out: list[dict] = []
        for x, who in path:
            f: dict = {"e": x[1]} if x[0] == "ev" else {"e": None, "u": list(x[1])}
            f |= who
            if x[3]:
                f["rep"] = 1
            if x[2] == 2:
                f["cut"] = 1
            elif x[2] and not x[3]:
                f["opt"] = 1
            left = [c if yes else negated(c) for c, yes, *_ in x[4] if (c, yes) not in known and not c.startswith("stream_mode ")]
            if left and (f.get("opt") or x[3]):
                f["left"] = left[-3:]
            if len(x) > 5 and x[5] is not None and x[0] == "ev":
                f["par"] = x[5]
            out.append(f)
        if failed and any(f.get("cut") for f in out):  # the keep-alive of the loop that passes frames on: while it runs, not after the error
            live = [f for f in out if f.get("w") == "err" and f.get("rep") and not f.get("cut")]
            for f in live:
                f["cut"] = 1
                f.pop("left", None)
                out.remove(f)
            k = max(i for i, f in enumerate(out) if f.get("cut")) + 1
            out[k:k] = live
        for f in out:  # nodes that run at the same time: only a group when more than one of them sends something
            if "par" in f and sum(g.get("par") == f["par"] for g in out) < 2:
                f.pop("par")
        return out


def _asks(cond: str) -> bool:
    """The condition looks at LangGraph's own ``interrupts`` / ``__interrupt__``."""
    return _parses(cond) and any(getattr(n, "attr", "") == "interrupts" or getattr(n, "value", "") in ("__interrupt__", "interrupts") for n in ast.walk(ast.parse(cond, mode="eval")))


def asks_user(when: Any) -> bool:
    return any(w[1] and _asks(w[0]) for w in when)


def by_node(ns: list[str]) -> dict:
    ns = list(dict.fromkeys(ns))
    return {"w": "node", "n": ns[0]} | ({"also": ns[1:9]} if len(ns) > 1 else {})  # the same line sent by several nodes


def uniq(path: list) -> list:
    out, seen = [], set()
    for x in path:
        if x[:2] not in seen:
            seen.add(x[:2])
            out.append(x)
    return out


def _flat(v: dict) -> tuple[str, float] | None:
    """(a text with … where the run decides, the share of it the code fixes); None for anything else, also for one of several texts."""
    if isinstance(v.get("c"), str):
        return (v["c"], 1.0) if v["c"] else None
    if not isinstance(v.get("s"), list) or "x" in v:
        return None
    t, fix, gap = "", 0.0, 0
    for x in v["s"]:
        a = _flat(x) if "x" not in x else None
        if a:
            t, fix, gap = t + a[0], fix + len(a[0]) * a[1], gap + (0 if a[1] == 1 else 4)
        else:
            t, gap = t + ("" if t.endswith("…") else "…"), gap + 6
    return t, fix / max(1, fix + gap)


def _lines(t: str) -> list[str]:
    """The sentences of a text, without Markdown's marks. A row of a table, a rule and a code fence are none."""
    out = []
    for ln in t.split("\n"):
        ln = ln.strip()
        if ln.startswith(("|", "---", "```")):
            continue
        ln = "".join(ch for ch in ln if ch not in "*`#" and unicodedata.category(ch) not in ("So", "Cn") and ch != "\ufe0f").strip(" \t:|·-(")
        bare_ = ln.replace("…", "").strip()
        if sum(ch.isalpha() for ch in bare_) > 3 and (" " in bare_ or not bare_.isascii()):
            out.append(ln)
    return out


class Names:
    """What a case is called. Facts first, then the code's own fixed text; a meaning is never guessed from a name."""

    FACTS = {"TimeoutError": "시간 초과", "asyncio.TimeoutError": "시간 초과", "Exception": "그 외 오류", "BaseException": "그 외 오류", "": "그 외 오류",
             "asyncio.CancelledError": "연결 끊김", "CancelledError": "연결 끊김", "GraphRecursionError": "그래프 반복 한도 초과"}  # fmt: skip

    def __init__(self, r: Reader, cases: list[dict], full: dict | None) -> None:
        self.r, self.cases, self.full = r, cases, full
        self.texts = [self._texts(c) for c in cases]
        self.lines = [{ln for _, t, _ in x.values() for ln in _lines(t)} for x in self.texts]

    def _texts(self, c: dict) -> dict:
        """(place, text) -> (place, text, share the code fixes) of every text this case sends. One of several possible texts
        is left out: it may be another one that goes out."""
        out: dict = {}

        def go(v: dict, at: str) -> None:
            if "j" in v:
                go(v["j"], at)
            elif "o" in v:
                for k, x, *_ in v["o"]:
                    go(x, f"{at}.{k}" if at else k)
            elif at not in ("type", "event") and (t := _flat(v)):
                out[(at, t[0])] = (at, *t)

        for f in c["fr"]:
            if isinstance(f["e"], int) and not f.get("cut"):
                for k, v, *_ in self.r.events[f["e"]]["f"]:
                    if k == "data":
                        go(v, "")
        return out

    def name(self, c: dict, group: str) -> tuple[str, str | None, str, str | None]:
        """(name, the name for the copied text when this one is the code's, where it comes from, what tells it from one of the same name)"""
        if group == "end":
            return "정상 종료", None, "fact", None
        if group == "ask":
            return "사용자에게 확인 질문", None, "fact", c.get("last")
        exc = next((w[0][6:].strip() for w in reversed(c["when"]) if w[0].startswith("except")), None) if group == "error" else None
        if exc in self.FACTS:
            return self.FACTS[exc], None, "fact", None
        i = self.cases.index(c)
        only = [x for k, x in self.texts[i].items() if not any(k in t for j, t in enumerate(self.texts) if j != i)][::-1]
        for _, t, _ in only:  # a sentence only this case sends, more of it fixed than not
            for ln in _lines(t):
                if len("".join(ln.replace("…", "").split())) * 2 >= len(ln) + 5 * ln.count("…") and not any(ln in x for j, x in enumerate(self.lines) if j != i):
                    return (ln if len(ln) <= 46 else ln[:45] + "…"), None, "text", None
        for at, t, sure in only:  # a code word only this case sends
            if sure == 1 and 3 <= len(t) <= 40 and all(ch.isalnum() and ch.isascii() or ch in "_-." for ch in t):
                return f"{at.split('.')[-1]}: {t}" if at else t, None, "value", None
        if exc:
            return f"오류: {exc}", "오류 종료", "cond", None
        if c.get("last"):
            return f"{c['last']} 뒤에 종료", "중간에 종료", "node", None
        conds = self.conditions(c)[0]
        return conds[0] if conds else "정상 종료", "다른 종료", "cond", None

    def conditions(self, c: dict) -> tuple[list[str], list, list[str]]:
        """(conditions as written, the case's own first; the lines they are on; the constants in them)"""
        when = [w for w in c["when"] if not w[0].startswith("stream_mode ")]
        own_, rest = when[-1:], when[:-1][::-1]
        graph = [] if c["stop"] == "error" else list(c.get("graph") or [])
        if c["stop"] == "error":
            i = next((i for i, w in enumerate(when) if w[0].startswith("except")), len(when) - 1)
            own_, rest = [when[i]], (when[i + 1 :] + when[:i][::-1]) if len(when) > 1 else []
        show = lambda w: w[0] if w[1] else negated(w[0])  # noqa: E731
        first = [show(w) for w in own_]
        more = [show(w) for w in rest if w[1]][:2] if c["stop"] != "error" else [show(w) for w in when if w[1] and not w[0].startswith("except")][-1:]
        early = c["stop"] == "end" and c is not self.full and c.get("size")
        conds = (graph[::-1] + first + more) if early or c["stop"] == "ask" and not first else first + more + graph[::-1]
        where = [[w[2], w[3]] for w in own_ if w[2]] or [c["at"]]
        if c.get("from"):
            where = [c["from"], *where] if early else [*where, c["from"]]
        notes = []
        for w in [w for w in when if show(w) in conds[:4]]:
            mod = next((m for m in self.r.p.files if self.r.p.rel(m) == w[2]), None)
            for n in ast.walk(ast.parse(w[0], mode="eval")) if mod and _parses(w[0]) else ():
                if isinstance(n, ast.Name) and n.id.isupper():
                    v = self.r.ev(mod, n, {}, None, True)
                    if fixed(v) and isinstance(v[1], (int, float, str)):
                        notes.append(f"{n.id} = {v[1]!r}"[:60])
        return list(dict.fromkeys(conds))[:4], where[:3], list(dict.fromkeys(notes))[:3]

    @staticmethod
    def unique(out: list[dict]) -> None:
        """Names a reader can tell apart, and an id that stays the same as long as the conditions do."""
        ids: dict[str, int] = {}
        by: dict[str, list[dict]] = {}
        for c in out:
            by.setdefault(c["name"], []).append(c)
        for name, cs in by.items():
            for i, c in enumerate(cs, 1):
                node, c["sub"] = c["sub"], None
                if len(cs) > 1:  # what tells it apart: the node it stops at, else a condition the others do not have
                    c["sub"] = node if node and sum(d["last"] == node for d in cs) == 1 else next((x[:80] for x in c["conds"] if all(x not in d["conds"] for d in cs if d is not c)), None)
                    if i > 1:
                        c["pub"] = c["pub"] or f"{name} {i}"
                        c["name"] = name if c["sub"] else f"{name} {i}"
        pubs: dict[str, int] = {}
        for c in out:
            if c["pub"]:
                n = pubs[c["pub"]] = pubs.get(c["pub"], 0) + 1
                c["pub"] += f" {n}" if n > 1 else ""
        for c in out:
            del c["last"]
            h = hashlib.sha1(json.dumps([c["group"], c["conds"], c["where"][0][0] if c["where"] and c["where"][0] else ""], ensure_ascii=False).encode()).hexdigest()[:10]
            ids[h] = ids.get(h, 0) + 1
            c["id"] = h if ids[h] == 1 else f"{h}{ids[h]}"


# --------------------------------------------------------------------------- the map
def attach(model: dict, p: Project) -> None:
    """``response`` on every entry point that streams SSE; ``model["sse"]`` for a repo LangGraph Server serves."""
    eps = model.get("entrypoints") or []
    server = os.path.isfile(os.path.join(p.root, "langgraph.json"))
    hint = any(any(w in text_ for w in ("event-stream", "EventSourceResponse", "StreamingResponse", "get_stream_writer", "StreamWriter")) for text_ in _sources(p))
    if not hint or not (eps or server):
        if server and not eps:
            model["sse"] = {"server": True, "custom": []}
        return
    r = Reader(p)
    r.find_asks()
    graphs = model.get("graphs") or []
    nodes: dict[str, list] = {}
    cache: dict[int, list] = {}
    for g in graphs:
        for n in g["nodes"]:
            f = n.get("func") or {}
            i = r.at.get((f.get("file"), f.get("line")))
            if i is None or i not in r.live:
                continue
            if i not in cache:
                mod, fn = r.fns[i]
                r.of_node = True
                ends = r.run(Fn(mod, fn, cls=r.owner.get(i), slf=r.owner.get(i)), budget=NODE_BUDGET)
                r.of_node = False
                r.calls.append(ends)
                cache[i] = [("call", len(r.calls) - 1, 0, False, ())]
            nodes[f"{g['id']}\n{n['id']}"] = cache[i]
    known = {g["id"]: g for g in graphs}
    cases = Cases(r, nodes, graphs, known)
    sse = []
    for ep in eps:
        i = r.at.get((ep["file"], ep["line"]))
        if i is None or not any(x.startswith(("GET", "POST", "PUT", "PATCH", "DELETE")) for x in ep["routes"]):
            continue
        mod, fn = r.fns[i]
        es = any(k.arg == "response_class" and _called(k.value) == "EventSourceResponse" for d in fn.decorator_list if isinstance(d, ast.Call) for k in d.keywords)
        gen = any(isinstance(n, ast.Yield) for n in own(fn))
        if i not in r.live and not (es and gen) and not any(isinstance(n, ast.Call) and _called(n) in RESPONSES for n in own(fn)):
            continue
        ends = r.run(Fn(mod, fn), gen=int(es and gen), es=es and gen)
        if es and gen:  # the endpoint is the generator itself
            r.resp.append({"how": "EventSourceResponse", "site": [ep["file"], ep["line"]], "type": "text/event-stream; charset=utf-8", "headers": [], "more": False, "sse": True})
            for e in ends:
                e["path"].insert(0, ("resp", len(r.resp) - 1, 0, False, ()))
                e["sent"] = True
        got = cases.build([e for e in ends if e["sent"]], ep.get("graphs") or [])  # one the code makes and reads itself is no answer
        if got:
            ep["response"] = got
            sse.append((ep, got))
    if sse:
        _loose(r, sse, nodes)
    if server and not sse:
        flat = [x for v in nodes.values() for x in cases.flat(v)]
        custom = [r.out(r.pays[x[1]]["value"]) for x in uniq(flat) if x[0] == "pay"]
        model["sse"] = {"server": True, "custom": custom[:40]}


def _loose(r: Reader, sse: list[tuple], nodes: dict[str, list]) -> None:
    """Events written in functions no node or API is seen to call (a tool the model picks, for one): listed, without a place in the order."""
    refs: set[str] = set()
    for tree in r.p.trees.values():
        refs |= {getattr(n, "id", None) or getattr(n, "attr", None) or "" for n in ast.walk(tree) if isinstance(n, (ast.Name, ast.Attribute))}
    n0, left = len(r.events), BUDGET
    for i in sorted(r.live, key=lambda i: (r.p.rel(r.fns[i][0]), r.fns[i][1].lineno)):
        mod, fn = r.fns[i]
        if left > 0 and i not in r.walked and fn.name in refs and not any(isinstance(n, ast.Call) and _called(n) in RESPONSES for n in own(fn)):
            r.run(Fn(mod, fn, cls=r.owner.get(i), slf=r.owner.get(i)), budget=min(left, NODE_BUDGET))
            left -= min(left, NODE_BUDGET) - r.budget
    shown = {(e["name"], tuple(e["site"])) for _, x in sse for e in x["events"]}
    new = []
    for e in r.events[n0:]:
        k = (e["name"], tuple(e["site"]))
        if e["name"] and k not in shown:
            shown.add(k)
            new.append(e)
    with_graph = [x for ep, x in sse if ep.get("graphs")] or [x for _, x in sse][:1]
    for x in with_graph if new else ():
        x["extra"] = new[:200]


def _sources(p: Project) -> Any:
    for f in p.files.values():
        try:
            with open(f, encoding="utf-8") as fh:
                yield fh.read()
        except OSError:
            continue


if __name__ == "__main__":  # self-check (AST only). Against what a server really sends: .github/e2e/sse_ai.py real
    import tempfile

    from langgraph_swagger import api_request

    SRC = '''
import json
from uuid import uuid4
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from vendor_lib import relay

app = FastAPI()
LIMIT = 5


def frame(name, body, **kw):
    return f"event: {name}\\ndata: {json.dumps(body, **kw)}\\n\\n"


async def turn(q: str):
    if len(q) > LIMIT:
        yield frame("error", {"code": "TOO_LONG"}, ensure_ascii=False)
        return
    yield frame("start", {"id": uuid4().hex, "n": len(q)})
    try:
        for part in q.split():
            yield frame("token", {"text": part}, separators=(",", ":"))
    except TimeoutError:
        yield frame("error", {"code": "TIMEOUT"})
        return
    yield "data: [DONE]\\n\\n"


@app.post("/chat")
async def chat(q: str):
    return StreamingResponse(turn(q), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})


@app.get("/relay")
async def relayed():
    return StreamingResponse(relay(), media_type="text/event-stream")


@app.get("/health")
async def health():
    return {"ok": True}
'''

    def read(files: dict[str, str]) -> dict:
        with tempfile.TemporaryDirectory() as d:
            for name, text_ in files.items():
                with open(os.path.join(d, name), "w", encoding="utf-8") as fh:
                    fh.write(text_)
            p = Project(d, ())
            m = {"graphs": [], "schemas": {}, "entrypoints": api_request.build(d, (), [], {}, p=p)}
            attach(m, p)
            return m

    m = read({"api.py": SRC})
    got = {e["routes"][0]: e.get("response") for e in m["entrypoints"]}
    r = got["POST /chat"]
    assert r["headers"] == [["x-accel-buffering", "no"]] and r["type"].startswith("text/event-stream") and "sse" not in m
    names = {c["group"]: [r["events"][f["e"]]["name"] for f in c["fr"]] for c in r["cases"]}
    assert len(r["cases"]) == 3 and names["stop"] == ["error"] and names["end"][:2] == ["start", "token"] and names["error"][-1] == "error", names
    end = next(c for c in r["cases"] if c["group"] == "end")
    assert end["fr"][1].get("rep") and [n for n, *_ in r["events"][end["fr"][-1]["e"]]["f"]] == ["data"], end
    start = next(e for e in r["events"] if e["name"] == "start")
    data = next(f[1] for f in start["f"] if f[0] == "data")
    assert data["a"] is True and [(k, v["t"]) for k, v in data["j"]["o"]] == [("id", "str"), ("n", "int")], data  # shown as examples, never as fixed
    token = next(e for e in r["events"] if e["name"] == "token")
    assert next(f[1] for f in token["f"] if f[0] == "data")["sep"] == [",", ":"]
    assert len({c["dg"] for c in r["cases"]}) == 3 and [c["dg"] for c in read({"api.py": SRC})["entrypoints"][0]["response"]["cases"]] == [c["dg"] for c in r["cases"]]
    q = got["GET /relay"]  # bytes of a library: said to be unknown, not shown as nothing
    assert q and q["unknown"] and not q["events"] and got["GET /health"] is None
    assert not any(e.get("response") for e in read({"api.py": SRC[SRC.index("from fastapi import") : SRC.index("from fastapi.responses")] + "app = FastAPI()\n" + SRC[SRC.index('@app.get("/health")') :]})["entrypoints"])
    assert read({"langgraph.json": "{}", "g.py": "x = 1\n"})["sse"]["server"] is True
    # who sends: the API before, during and after the graph, its error handling inside the loop, a node, a queue of the project's own
    who = read({"api.py": """
import asyncio, json
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from langgraph.config import get_stream_writer
from langgraph.graph import StateGraph, START, END
from langchain_openai import ChatOpenAI

app = FastAPI()
llm = ChatOpenAI()


def look(state: dict):
    \"\"\"Look things up.\"\"\"
    get_stream_writer()({"type": "step"})
    return {}


b = StateGraph(dict)
b.add_node("look", look)
b.add_edge(START, "look")
b.add_edge("look", END)
graph = b.compile()


def out(kind, **x):
    return f"data: {json.dumps({'type': kind, **x})}\\n\\n"


async def turn(q: str, plain: bool, n: int):
    if n == 1:
        yield out("off", text="닫혀 있습니다")
        return
    yield out("begin")
    if plain:
        async for c in llm.astream_events(q):
            yield out("draft")
        return
    try:
        async for mode, x in graph.astream({"q": q}, stream_mode=["custom", "updates"]):
            try:
                if mode == "custom":
                    yield out(x["type"])
                else:
                    yield out("state")
            except ValueError:
                yield out("odd")
    except TimeoutError:
        yield out("late")
        return
    yield out("end")


@app.post("/chat")
async def chat(q: str, plain: bool, n: int):
    return StreamingResponse(turn(q, plain, n), media_type="text/event-stream")


async def queued():
    q = asyncio.Queue()

    async def work():
        await q.put(out("made"))

    asyncio.create_task(work())
    while True:
        try:
            x = await asyncio.wait_for(q.get(), 5)
        except TimeoutError:
            yield out("alive")
            continue
        yield out("log", line=x)


async def job(q, ask):
    async def run():
        async for x in graph.astream({"q": ask}):
            await q.put(out("part"))

    try:
        return await run()
    except ValueError:
        code = "BAD"
    await q.put(out("sorry", code=code))


async def background(ask: str):
    q = asyncio.Queue()
    done = asyncio.create_task(job(q, ask))
    while not (done.done() and q.empty()):
        try:
            yield await asyncio.wait_for(q.get(), 5)
        except TimeoutError:
            yield out("alive")


@app.post("/job")
async def job_route(q: str):
    return StreamingResponse(background(q), media_type="text/event-stream")


@app.get("/queue")
async def queue():
    return StreamingResponse(queued(), media_type="text/event-stream")
"""})
    said = {e["routes"][0]: {r["events"][f["e"]]["name"]: f["w"] for c in r["cases"] for f in c["fr"] if not f.get("cut")} for e in who["entrypoints"] if (r := e.get("response"))}
    assert said["POST /chat"] == {"off": "own", "begin": "pre", "draft": "own", None: "api", "state": "api", "odd": "err", "late": "post", "end": "post"}, said
    assert said["GET /queue"] == {"made": "own", "log": "x", "alive": "err"}, said
    late = next(e for e in who["entrypoints"] if e["routes"] == ["POST /job"])["response"]
    bad_ = next(c for c in late["cases"] if c["group"] == "error")
    assert [(late["events"][f["e"]]["name"], bool(f.get("cut"))) for f in bad_["fr"]] == [("part", True), ("alive", True), ("sorry", False)], (bad_, late["events"])
    ran = {c["name"]: (c["group"], c.get("ran")) for c in who["entrypoints"][0]["response"]["cases"]}
    assert ran["정상 종료"] == ("end", 1) and ran["시간 초과"] == ("error", 1) and ran["닫혀 있습니다"] == ("stop", 0), ran
    for bad in ("def f(:\n", "from fastapi.responses import StreamingResponse\nStreamingResponse(StreamingResponse)\n"):  # never raises
        read({"api.py": SRC, "bad.py": bad})
    print("sse ok")
