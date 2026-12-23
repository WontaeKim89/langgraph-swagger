"""Does a value have to be sent, and what is it when it is not: ``required``, ``default``, ``unused``, ``never``.

One pass over the source text for the live and the static map, so both say the same:

* ``unread``: request values the API code cannot read. Every place the value is in reach is looked at (the handler, its
  dependencies, middleware, project functions it is handed to, validators of its model). As soon as the value could go
  somewhere this pass cannot follow, nothing is said about it.
* ``never``: a state field that something reads and nothing fills. Every writer of the graph (node results, Command,
  Send, update_state, the graph's input wherever it is run) must have names that can be read, and the field's name must
  not be among them, nor anywhere else it could come from. One writer with unknown names: nothing is said.
* state, LLM output: what the class declares.

What a class declares is not all: a validator can still refuse a request. ``check`` is the line of the validator that
looks at the field.
"""

from __future__ import annotations

import ast
import os
import re
from typing import Any

from langgraph_swagger import redact
from langgraph_swagger.api_request import DEF, VERBS, Fields, _annotated, _name, _pairs, _shown
from langgraph_swagger.audit import SKIP_DIRS
from langgraph_swagger.static import (
    INVOKE,
    Project,
    _self_method,
    find_builders,
    helper_io,
    node_io,
)
from langgraph_swagger.uses import FN, _link, _ups

VALIDATORS = {"field_validator", "validator", "model_validator", "root_validator"}
AUTO = {"__init__", "__new__", "__post_init__", "model_post_init", "__pydantic_init_subclass__", "__init_subclass__"}
MODEL = {"BaseModel", "SQLModel", "RootModel", "GenericModel", "BaseSettings"}
PLAIN = MODEL | {"TypedDict", "Generic", "Protocol", "ABC", "object", "Enum", "str", "int"}  # bases without field code of their own
DEEP = 6


def link(p: Project, mod: str) -> None:
    """Parent links (``node.up``) for a module, once."""
    done = p.__dict__.setdefault("_linked", set())
    if mod not in done:
        done.add(mod)
        _link(p.trees[mod])


def _args(fn: ast.AST) -> list[str]:
    return [x.arg for x in fn.args.posonlyargs + fn.args.args]


def _every(fn: ast.AST) -> list[str]:
    a = fn.args
    return [x.arg for x in a.posonlyargs + a.args + a.kwonlyargs + [y for y in (a.vararg, a.kwarg) if y]]


def _str(e: ast.AST | None) -> str | None:
    return e.value if isinstance(e, ast.Constant) and isinstance(e.value, str) else None


def _handed(call: ast.Call, node: ast.AST) -> Any:
    """The parameter an argument goes to: its place or its name. None: ``*`` / ``**`` are in the way."""
    if any(isinstance(a, ast.Starred) for a in call.args):
        return None
    return next((i for i, a in enumerate(call.args) if a is node), None) if node in call.args else next((k.arg for k in call.keywords if k.value is node), None)


class Classes(Fields):
    """Project classes: bases, methods, kind, validators."""

    def mro(self, mod: str, cls: ast.ClassDef, seen: tuple = ()) -> list[tuple[str, ast.ClassDef]]:
        out = [(mod, cls)]
        for b in cls.bases if len(seen) < 6 else ():
            hit = self.p.resolve(mod, b)
            if hit and isinstance(hit[1], ast.ClassDef) and hit[1] not in (cls, *seen):
                out += self.mro(*hit, (*seen, cls))
        return out

    def closed(self, mod: str, cls: ast.ClassDef) -> bool:
        """Every base is a project class or a plain library one: no code of the class is out of sight."""
        for m, c in self.mro(mod, cls):
            for b in c.bases:
                hit = self.p.resolve(m, b)
                if not (hit and isinstance(hit[1], ast.ClassDef)) and _name(b.value if isinstance(b, ast.Subscript) else b) not in PLAIN:
                    return False
        return True

    def kind(self, mod: str, cls: ast.ClassDef) -> str | None:
        """``model`` (pydantic), ``dataclass``, ``dict`` (TypedDict), or None when the source does not show it."""
        for m, c in self.mro(mod, cls):
            if any(_name(getattr(d, "func", d)) == "dataclass" for d in c.decorator_list):
                return "dataclass"
            names = {_name(b.value if isinstance(b, ast.Subscript) else b) for b in c.bases}
            if names & MODEL:
                return "model"
            if "TypedDict" in names:
                return "dict"
        return None

    def method(self, mod: str, cls: ast.ClassDef, name: str) -> tuple[str, ast.AST] | None:
        return next(((m, st) for m, c in self.mro(mod, cls) for st in c.body if isinstance(st, DEF) and st.name == name), None)

    def names(self, mod: str, cls: ast.ClassDef) -> dict[str, dict]:
        return {f["attr"]: f for f in self.fields(mod, cls)}

    # ---- where a value goes
    def callee(self, mod: str, call: ast.Call) -> tuple[str, ast.AST] | None:
        """The project function a call surely runs, unless a decorator could look at the arguments."""
        f, hit = call.func, None
        if isinstance(f, ast.Name):
            for fn in [x for x in _ups(call) if isinstance(x, FN)]:
                made = [n for n in ast.walk(fn) if isinstance(n, DEF) and n.name == f.id and n is not fn]
                if f.id in _every(fn) or any(isinstance(n, ast.Name) and n.id == f.id and not isinstance(n.ctx, ast.Load) for n in ast.walk(fn)):
                    return None
                if made:
                    if len(made) > 1:
                        return None
                    hit = mod, made[0]
                    break
            hit = hit or self.p.resolve(mod, f)
        elif isinstance(f, ast.Attribute):
            hit = self.p.resolve(mod, f)
            if hit and hit[1] not in self.p.trees[hit[0]].body:
                return None  # Class.method
        if not hit or not isinstance(hit[1], DEF) or hit[1].decorator_list:
            return None
        return hit

    def goes(self, mod: str, node: ast.AST) -> tuple[str, ast.AST, str] | None:
        """(module, function, parameter) an argument is handed to."""
        up = node.up
        call = up.up if isinstance(up, ast.keyword) else up
        if not isinstance(call, ast.Call) or call.func is node:
            return None
        at, hit = _handed(call, node), self.callee(mod, call)
        if at is None or not hit:
            return None
        name = at if isinstance(at, str) else (_args(hit[1]) + [None] * (at + 1))[at]
        a = hit[1].args
        return (*hit, name) if name in [x.arg for x in a.posonlyargs + a.args + a.kwonlyargs] else None

    def reads(self, mod: str, fn: ast.AST, name: str, cls: tuple | None, seen: tuple = (), back: bool = False) -> set[str] | None:
        """What ``fn`` can read of ``name`` (a model instance of ``cls``, else one plain value: ``""``): dotted field
        names. None when the value goes where this cannot follow. ``back``: returning it is no use of it (a validator)."""
        if (id(fn), name) in seen:
            return set()
        if len(seen) > DEEP:
            return None
        link(self.p, mod)
        out: set[str] = set()
        for n in ast.walk(fn):
            if isinstance(n, ast.Call) and _name(n.func) in ("locals", "eval", "exec", "vars") and not n.args[:1]:
                return None
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in ("eval", "exec"):
                return None
            if not (isinstance(n, ast.Name) and n.id == name and isinstance(n.ctx, ast.Load)):
                continue
            if cls is None:
                if any(isinstance(u, ast.arguments) for u in _ups(n)) and not any(u in fn.body for u in _ups(n)):
                    continue  # its own default
                return {""}
            got = self.use(mod, fn, n, cls, (*seen, (id(fn), name)), back)
            if got is None:
                return None
            out |= got
        return out

    def use(self, mod: str, fn: ast.AST, n: ast.AST, cls: tuple, seen: tuple, back: bool) -> set[str] | None:
        """What this one mention of a model instance reads."""
        up = n.up
        if isinstance(up, ast.Attribute):
            got = self.names(*cls)
            if up.attr in got:
                if isinstance(up.ctx, (ast.Store, ast.Del)) and not isinstance(up.up, ast.AugAssign):
                    return set()
                m, ann = got[up.attr]["ann"]
                sub = self.model(m, ann)
                if sub and not sub[2] and isinstance(up.up, ast.Attribute):
                    inner = self.use(mod, fn, up, sub[:2], seen, back)
                    return {up.attr} if inner is None else {f"{up.attr}.{x}" for x in inner} or {up.attr}
                return {up.attr}
            hit = self.method(*cls, up.attr)
            if hit and _args(hit[1]):
                deco = {_name(getattr(d, "func", d)) for d in hit[1].decorator_list}
                if deco <= {"property", "cached_property", "computed_field"}:
                    return self.reads(*hit, _args(hit[1])[0], cls, seen)
            return None
        if isinstance(up, ast.Compare) and all(isinstance(o, (ast.Is, ast.IsNot)) for o in up.ops) or isinstance(up, (ast.Expr, ast.Pass)):
            return set()
        if isinstance(up, ast.UnaryOp) and isinstance(up.op, ast.Not) or isinstance(up, (ast.If, ast.While, ast.IfExp, ast.Assert)) and up.test is n:
            return set()
        if back and isinstance(up, ast.Return):
            return set()
        if isinstance(up, ast.Assign) and all(isinstance(t, ast.Name) for t in up.targets) or isinstance(up, ast.AnnAssign) and isinstance(up.target, ast.Name):
            out: set[str] = set()
            for t in up.targets if isinstance(up, ast.Assign) else [up.target]:
                if isinstance(next((u for u in _ups(up) if isinstance(u, (*FN, ast.ClassDef))), None), ast.ClassDef):
                    return None
                got = self.reads(mod, fn, t.id, cls, seen, back)
                if got is None:
                    return None
                out |= got
            return out
        call = up.up if isinstance(up, ast.keyword) else up
        if isinstance(call, ast.Call) and call.func is not n:
            f = _name(call.func)
            if isinstance(call.func, ast.Name) and f in ("isinstance", "type", "id") and call.args[0] is n:
                return set()
            if isinstance(call.func, ast.Name) and f in ("getattr", "hasattr") and len(call.args) > 1 and call.args[0] is n:
                key = self.p.const(mod, call.args[1])
                return {key} if key else None
            to = self.goes(mod, n)
            return self.reads(*to, cls, seen) if to else None
        return None

    # ---- what a model runs by itself
    def checks(self, mod: str, cls: ast.ClassDef) -> tuple[dict[str, list], bool]:
        """({field: [file, line] its validators look at it}, whether they could look at others too)."""
        out: dict[str, list] = {}
        blind = not self.closed(mod, cls)
        fields = self.names(mod, cls)
        by_key = {k: a for a, f in fields.items() for k in (a, f["name"])}
        for m, c in self.mro(mod, cls):
            link(self.p, m)
            rel = self.p.rel(m)
            for st in c.body:
                if isinstance(st, ast.AnnAssign) and isinstance(st.target, ast.Name) and re.search(r"\w*Validator\(", ast.unparse(st.annotation)):
                    out.setdefault(st.target.id, [rel, st.lineno])  # Annotated[str, AfterValidator(f)]
                if not isinstance(st, DEF):
                    continue
                deco = {_name(getattr(d, "func", d)): d for d in st.decorator_list}
                mine = VALIDATORS & set(deco)
                if not mine and st.name not in AUTO:
                    continue
                first = 0 if st.name in AUTO or not {"classmethod", "staticmethod"} & set(deco) and mine == {"model_validator"} and "before" not in ast.unparse(deco["model_validator"]) else 1  # fmt: skip
                if mine & {"field_validator", "validator"}:
                    for d in deco.values():
                        for a in d.args if isinstance(d, ast.Call) and _name(d.func) in ("field_validator", "validator") else ():
                            for k in fields if _str(a) == "*" else [_str(a)]:
                                out.setdefault(k, [rel, st.lineno])
                names = _args(st)
                if st.args.vararg or st.args.kwarg and st.name != "__new__":
                    blind = True
                for i, x in enumerate(names):
                    if i < first or i == first and mine & {"field_validator", "validator"}:
                        continue
                    if x in fields and st.name in AUTO:
                        blind = True  # def __init__(self, city): it is the class's own parameter
                        continue
                    hits, ok = self.dict_use(m, st, x, by_key, (mod, cls) if i == first and "before" not in "".join(map(ast.unparse, deco.values())) else None)
                    blind |= not ok
                    for k, ln in hits.items():
                        out.setdefault(k, [rel, ln])
        return out, blind

    def dict_use(self, mod: str, fn: ast.AST, name: str, keys: dict, cls: tuple | None) -> tuple[dict[str, int], bool]:
        """What a validator reads of ``self`` / ``values`` / ``data`` / ``info``: {field: line}, and whether that is all."""
        out: dict[str, int] = {}
        ok = True
        for n in ast.walk(fn):
            if not (isinstance(n, ast.Name) and n.id == name and isinstance(n.ctx, ast.Load)):
                continue
            up = n.up
            if isinstance(up, ast.Attribute) and up.attr == "data" and "data" not in keys:  # info.data
                n, up = up, up.up
            if isinstance(up, ast.Attribute) and up.attr in keys:
                if isinstance(up.ctx, ast.Load) or isinstance(up.up, ast.AugAssign):
                    out.setdefault(keys[up.attr], up.end_lineno)
                continue
            if isinstance(up, ast.Subscript) and up.value is n and (k := self.p.const(mod, up.slice)):
                if isinstance(up.ctx, ast.Load) and k in keys:
                    out.setdefault(keys[k], up.lineno)
                continue
            if isinstance(up, ast.Attribute) and up.attr in ("get", "pop", "setdefault") and isinstance(up.up, ast.Call) and up.up.args and (k := self.p.const(mod, up.up.args[0])):  # fmt: skip
                if k in keys:
                    out.setdefault(keys[k], up.up.lineno)
                continue
            if isinstance(up, ast.Compare) and isinstance(up.ops[0], (ast.In, ast.NotIn)) and (k := _str(up.left)):
                if k in keys:
                    out.setdefault(keys[k], up.lineno)
                continue
            if isinstance(up, ast.Return) or isinstance(up, ast.Call) and isinstance(up.func, ast.Name) and up.func.id == "isinstance":
                continue
            if cls and isinstance(up, ast.Attribute):
                got = self.use(mod, fn, n, cls, ((id(fn), name),), True)
                if got is not None:
                    out.update({x.split(".")[0]: up.lineno for x in got if x.split(".")[0] not in out})
                    continue
            ok = False
        return out, ok


# ---------------------------------------------------------------------- request values nobody reads
SAFE_REQUEST = {"app", "client", "method", "state", "is_disconnected", "user", "auth", "session", "base_url", "url_for", "accept", "close"}
SCOPE = {"type", "method", "path", "client", "server", "app", "state", "user", "root_path", "scheme", "http_version", "route", "endpoint"}
ALL = {"body", "form", "query", "path", "cookie", "header"}


def request_use(c: Classes, mod: str, fn: ast.AST, name: str, hand: tuple = (), seen: tuple = ()) -> set:
    """What code with the raw request in hand can read past the declared parameters: a kind of value (``"body"``) or
    one of them by name (``("query", "q")``). ``hand``: parameters the request may be given to (``call_next``)."""
    if (id(fn), name) in seen or len(seen) > DEEP:
        return set() if (id(fn), name) in seen else set(ALL)
    link(c.p, mod)
    out: set = set()
    for n in ast.walk(fn):
        if not (isinstance(n, ast.Name) and n.id == name and isinstance(n.ctx, ast.Load)):
            continue
        up = n.up
        if isinstance(up, ast.Attribute):
            at = up.attr
            if at in SAFE_REQUEST or at.startswith(("send", "receive_")):
                continue
            where = {"headers": "header", "query_params": "query", "cookies": "cookie", "path_params": "path"}.get(at)
            if where:
                nx = up.up
                key = nx.slice if isinstance(nx, ast.Subscript) else nx.up.args[0] if isinstance(nx, ast.Attribute) and nx.attr == "get" and isinstance(nx.up, ast.Call) and nx.up.args else None  # fmt: skip
                k = c.p.const(mod, key) if key is not None else None
                out.add((where, k.lower().replace("_", "-") if where == "header" else k) if k else where)
                continue
            out |= {"query", "path"} if at == "url" else {"body", "form"} if at in ("json", "body", "form", "stream", "_body", "_json") else ALL
            continue
        call = up.up if isinstance(up, ast.keyword) else up
        if isinstance(call, ast.Call) and (_name(call.func) in hand or isinstance(call.func, ast.Name) and call.func.id == "isinstance"):
            continue
        to = c.goes(mod, n)
        out |= request_use(c, *to, (), (*seen, (id(fn), name))) if to else ALL
    return out


def scope_use(c: Classes, mod: str, fn: ast.AST, names: list[str]) -> set:
    """A plain ASGI middleware: ``self.app(scope, receive, send)`` and a look at the path or the headers are no reads."""
    link(c.p, mod)
    for n in ast.walk(fn):
        if isinstance(n, ast.Name) and n.id in names[1:3] and isinstance(n.ctx, ast.Load):
            up = n.up
            key = up.slice if isinstance(up, ast.Subscript) else up.up.args[0] if isinstance(up, ast.Attribute) and up.attr == "get" and isinstance(up.up, ast.Call) and up.up.args else None  # fmt: skip
            if key is not None and _str(key) in SCOPE | {"headers"}:
                continue
            if isinstance(up, ast.Call) and isinstance(up.func, ast.Attribute) and up.func.attr == "app" and _name(up.func.value) == "self":
                continue
            return set(ALL)
    return set()


def unread(s: Any, traces: list, routes: list[dict], rows: list[dict], models: dict) -> None:
    """Mark the request values (``unused``) and headers of one handler that no code can read, and put the line of the
    validator that looks at a value beside it (``check``)."""
    c = s.classes
    T = traces[0]
    # --- what the validators of the request models look at
    looked: dict[int, tuple] = {}
    for v in rows:
        own = v.get("_own")
        if own:
            if id(own[1]) not in looked:
                looked[id(own[1])] = c.checks(own[0], own[1])
            at = looked[id(own[1])][0].get(own[2])
            if at:
                v["check"] = {"site": at, "code": s.code(at[0])[at[1] - 1].strip()[:160]}
    # --- somewhere this pass cannot see
    fn = routes[0]["fn"]
    if any(t.blind for t in traces) or any(r["fn"] is not fn or r["o"].get("blind") for r in routes):
        return
    body = [x for x in fn.body if not (isinstance(x, ast.Expr) and isinstance(x.value, ast.Constant))]
    if all(isinstance(x, (ast.Pass, ast.Raise)) for x in body):
        return  # not written yet, or there for the docs only: nothing is read, and that says nothing
    for d in fn.decorator_list:
        f = d.func if isinstance(d, ast.Call) else d
        if not (isinstance(d, ast.Call) and isinstance(f, ast.Attribute) and f.attr in VERBS | {"api_route", "websocket"}):
            return
    # --- what the code reads
    raw: set = set()
    got: dict[str, set | None] = {}  # parameter -> field paths read; None: could be any
    head: set = set()
    for t in traces:
        for m, f, req, hand in t.mws:
            raw |= request_use(c, m, f, req, hand) if req else scope_use(c, m, f, _args(f))
        for m, f, env in t.ran:
            for name, ref in env.items():
                if not ref or name == "self":
                    continue
                if ref[0] == "req":
                    raw |= request_use(c, m, f, name)
                elif ref[0] == "val" and not ref[2]:
                    cls, many = models.get(ref[1], (None, False))
                    r = c.reads(m, f, name, None if many else cls)
                    r = None if many and r else r
                    got[ref[1]] = None if r is None or got.get(ref[1], set()) is None else got.get(ref[1], set()) | r
                elif ref[0] == "inst":
                    r = c.reads(m, f, name, ref[1:3])
                    key = ref[2].name
                    got[key] = None if r is None or got.get(key, set()) is None else got.get(key, set()) | r
        for m, f, name, h, cls in t.hargs:
            r = c.reads(m, f, name, cls)
            head |= {"*"} if r is None else {h} if h and r else {x.split(".")[0] for x in r}
    for v in rows:
        key, own = v.get("key"), v.get("_own")
        if not key or v.get("by_name") or v["read"] or v["state"] or key[0] not in got or key[0].startswith("$"):
            continue
        paths, path = got[key[0]], ".".join(v.get("_path") or ())
        if paths is None or "" in paths or any(p == path or p.startswith(path + ".") or path.startswith(p + ".") or not path for p in paths):
            continue
        if v["in"] in raw or (v["in"], v["name"]) in raw:
            continue
        # its own validators, and those of the models around it
        if own and (own[2] in looked[id(own[1])][0] or looked[id(own[1])][1]):
            continue
        top = models.get(key[0], (None,))[0]
        if top and top[1] is not (own or (None, None))[1]:
            seen, blind = c.checks(*top)
            if blind or (v.get("_path") or ("",))[0] in seen:
                continue
        v["unused"] = True
    for h in T.headers.values():
        if h["via"] == "declared" and h.get("_arg") and "header" not in raw and "*" not in head and not T.forwards \
                and h["_arg"] not in head and ("header", h["name"].lower()) not in raw and not h.get("also"):  # fmt: skip
            h["unused"] = True


# ---------------------------------------------------------------------- state fields nothing fills
NOT_GRAPH = re.compile(r"llm|model|chain|prompt|tool|retriev|chat|structured|openai|claude|gpt|parser|judge|embed|client\b|runnable_lambda", re.I)
GRAPHY = re.compile(r"graph|app|workflow|agent|flow|compiled", re.I)
RUN = INVOKE | {"astream_log", "abatch_as_completed", "batch_as_completed", "transform", "atransform", "stream_events"}
QUIET = {"print", "isinstance", "type", "id", "len", "repr", "add_node", "bool", "str"}
MANAGED = re.compile(r"RemainingSteps|IsLastStep|Managed")
TEXT_FILES = (".json", ".yaml", ".yml", ".toml", ".ipynb", ".js", ".jsx", ".ts", ".tsx", ".html", ".vue", ".svelte", ".sh", ".http", ".md")


class Never:
    """Which state fields nothing can fill. See the module text: every doubt means no."""

    def __init__(self, c: Classes, exclude: tuple[str, ...]) -> None:
        self.c, self.p = c, c.p
        self.trees = dict(self.p.trees)
        self.yes: set[int] = set()
        self.no: set[int] = set()
        self.texts: list[str] | None = None
        self.platform = False  # langgraph.json: the server takes any input the graph's input schema has
        self.shut = ""  # why nothing at all can be said
        files = []
        for d, ds, fs in os.walk(self.p.root):
            ds[:] = [x for x in ds if x not in SKIP_DIRS and not x.startswith(".")]
            self.platform |= "langgraph.json" in fs
            files += [os.path.join(d, f) for f in fs if f.endswith(".py")]
        self._builders()
        if self.shut or not any("input" in b for b in self.builders) and (self.platform or not self.builders):
            self.shut = self.shut or "no graph, or any field can come in from outside"
            return
        for path in set(files) - set(self.p.files.values()):  # tests call the graph too
            try:
                with open(path, encoding="utf-8") as fh:
                    self.trees["?" + os.path.relpath(path, self.p.root)] = ast.parse(fh.read())
            except (OSError, ValueError, SyntaxError):
                self.shut = "a file that cannot be parsed"
                return
        self._names()

    def _names(self) -> None:
        """Every name something could be set under: keys, keywords, attributes set, strings not used to read."""
        self.sets: set[str] = set()
        self.declared: dict[str, list] = {}  # field name -> the classes that declare it
        self.sites: dict[str, list] = {}  # callee name -> [(module, call)]
        self.used: set[str] = set()  # functions named without being called: their callers are not all known
        for mod, t in self.trees.items():
            if mod[0] == "?":
                _link(t)
            else:
                link(self.p, mod)
            for n in ast.walk(t):
                if isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Store):
                    self.sets.add(n.attr)
                elif isinstance(n, ast.keyword) and n.arg:
                    self.sets.add(n.arg)
                elif isinstance(n, ast.Constant) and isinstance(n.value, str) and not self._reading(n):
                    self.sets.add(n.value)
                elif isinstance(n, ast.ClassDef):
                    for st in n.body:
                        if isinstance(st, ast.AnnAssign) and isinstance(st.target, ast.Name):
                            self.declared.setdefault(st.target.id, []).append(n)
                elif isinstance(n, ast.Call):
                    self.sites.setdefault(_name(n.func), []).append((mod, n))
                    if isinstance(n.func, ast.Name) and n.func.id == "setattr" and len(n.args) > 1 and not isinstance(n.args[1], ast.Constant) and _name(n.args[0]) not in ("self", "cls"):  # fmt: skip
                        self.shut = "setattr with a name from a variable"
                elif isinstance(n, (ast.Name, ast.Attribute)) and isinstance(n.ctx, ast.Load) and not (isinstance(n.up, ast.Call) and n.up.func is n):
                    self.used.add(_name(n))

    @staticmethod
    def _reading(n: ast.Constant) -> bool:
        up = n.up
        if isinstance(up, ast.Subscript):
            return isinstance(up.ctx, ast.Load)
        if isinstance(up, ast.Call):
            f = _name(up.func)
            return f == "get" and up.args[0] is n or f in ("getattr", "hasattr") and len(up.args) > 1 and up.args[1] is n
        return isinstance(up, ast.Compare)

    def _builders(self) -> None:
        p = self.p
        self.builders = []
        self.compiled: set[int] = set()  # defs and assignments that give a compiled graph
        found = find_builders(p)
        for b in found:
            for name in [*b["compiled"], b["scope"]]:
                hit = p.lookup(b["mod"], name) if name else None
                if hit:
                    self.compiled.add(id(hit[1]))
        calls = {id(b["call"]) for b in found}
        for mod, t in self.p.trees.items():
            for n in ast.walk(t):
                if isinstance(n, ast.Call) and _name(n.func) == "StateGraph" and id(n) not in calls:
                    found.append({"mod": mod, "call": n, "calls": [], "lost": True, "compiled": [], "scope": None, "var": None})
        state: dict[int, tuple] = {}
        for b in found:
            call = b["call"]
            if not isinstance(call, ast.Call):
                continue
            kw = _pairs(call)
            agent = b.get("shape") == "agent"
            arg = kw.get("state_schema") or (None if agent or not call.args else call.args[0])
            b["schema"] = p.resolve(b["mod"], arg) if arg is not None else None
            if b["schema"] and not isinstance(b["schema"][1], ast.ClassDef):
                b["schema"] = None
            if arg is not None and not b["schema"]:
                root = arg.value if isinstance(arg, ast.Attribute) else arg
                src = p._imports(b["mod"]).get(_name(root))
                if not src or src[0].split(".")[0] in {m.split(".")[0] for m in p.trees}:
                    self.shut = self.shut or "a graph whose state class is not in the code"
                continue
            for k in ("input_schema", "input"):
                if k in kw:
                    hit = p.resolve(b["mod"], kw[k])
                    b["input"] = set(self.c.names(*hit)) if hit and isinstance(hit[1], ast.ClassDef) else None
                    if hit:
                        state[id(hit[1])] = hit
            if b["schema"]:
                self.builders.append(b)
                state[id(b["schema"][1])] = b["schema"]
        # what is a state class: the ones graphs use, the project classes they are made from, and those made from them
        self.state: set[int] = {id(x) for m, cl in state.values() for _, x in self.c.mro(m, cl)}
        for mod, t in p.trees.items():
            for n in t.body:
                if isinstance(n, ast.ClassDef) and any(id(x) in {id(cl) for _, cl in state.values()} for _, x in self.c.mro(mod, n)):
                    self.state.add(id(n))

    # ---- are the names of what is written known?
    def known(self, mod: str, e: ast.AST | None, seen: tuple = ()) -> bool:
        """Every key of the dict / state / Command / Send ``e`` stands for is written out in the code (``self.sets``)."""
        if e is None:
            return True
        key = id(e)
        if key in seen:
            return True  # a loop adds nothing new
        if len(seen) > 40:
            return False
        if key in self.no or key in self.yes:
            return key in self.yes
        if not seen:
            self.trial: set[int] = set()
        if key in self.trial:
            return True
        ok = self._known(mod, e, (*seen, key))
        # "yes" inside a loop holds only when the whole question ends in yes
        (self.trial if ok else self.no).add(key)
        if not seen and ok:
            self.yes |= self.trial
        return ok

    def _known(self, mod: str, e: ast.AST, seen: tuple) -> bool:
        k = lambda x: self.known(mod, x, seen)  # noqa: E731
        if isinstance(e, (ast.Constant, ast.JoinedStr)):
            return True
        if isinstance(e, ast.Dict):
            return all(k(v) if x is None else self._key(mod, x) for x, v in zip(e.keys, e.values))
        if isinstance(e, (ast.Await, ast.Starred, ast.NamedExpr, ast.YieldFrom)):
            return k(e.value)
        if isinstance(e, ast.Yield):
            return k(e.value)
        if isinstance(e, ast.IfExp):
            return k(e.body) and k(e.orelse)
        if isinstance(e, ast.BoolOp):
            return all(map(k, e.values))
        if isinstance(e, ast.BinOp):
            return k(e.left) and k(e.right)
        if isinstance(e, (ast.List, ast.Tuple)):
            return all(map(k, e.elts))
        if isinstance(e, (ast.ListComp, ast.GeneratorExp)):
            return k(e.elt)
        if isinstance(e, ast.DictComp):  # {k: v for k, v in state.items() if ...}
            it, t = e.generators[0].iter, e.generators[0].target
            return isinstance(it, ast.Call) and _name(it.func) == "items" and isinstance(t, ast.Tuple) and _name(e.key) == _name(t.elts[0]) != "" and k(it.func.value)
        if isinstance(e, ast.Name):
            return self._variable(mod, e, seen)
        if isinstance(e, ast.Attribute):
            hit = self.p.resolve(mod, e) if mod in self.p.trees else None
            return bool(hit) and isinstance(hit[1], (ast.Assign, ast.AnnAssign)) and self.known(hit[0], hit[1].value, seen)
        if isinstance(e, ast.Call):
            return self._call(mod, e, seen)
        return False

    def _key(self, mod: str, x: ast.AST) -> bool:
        return isinstance(x, ast.Constant) or mod in self.p.trees and self.p.const(mod, x) is not None

    def _call(self, mod: str, e: ast.Call, seen: tuple) -> bool:
        f, name = e.func, _name(e.func)
        kw = _pairs(e)
        spread = all(self.known(mod, v, seen) for a, v in ((k.arg, k.value) for k in e.keywords) if a is None)
        if name == "Command":
            return spread and self.known(mod, kw.get("update"), seen) and not e.args
        if name == "Send":
            return spread and len(e.args) + len(kw) == 2 and self.known(mod, e.args[1] if len(e.args) > 1 else kw.get("arg"), seen)
        if name == "dict" and isinstance(f, ast.Name) or name in ("copy", "deepcopy", "cast") and e.args:
            return spread and self.known(mod, e.args[-1] if e.args else None, seen)
        if isinstance(f, ast.Attribute) and name in ("copy", "model_copy"):
            return self.known(mod, f.value, seen) and self.known(mod, kw.get("update"), seen)
        if isinstance(f, ast.Attribute) and name in ("model_dump", "dict"):
            hit = self._typed(mod, f.value)
            if hit and id(hit[1]) not in self.state and self.c.closed(*hit) and "extra" not in ast.unparse(hit[1]):
                return True  # its field names are in self.declared
            return self.known(mod, f.value, seen)
        if mod not in self.p.trees:
            return False
        hit = self.p.resolve(mod, f)
        if hit and isinstance(hit[1], ast.ClassDef):
            return spread and not e.args and self.c.kind(*hit) is not None
        if isinstance(f, ast.Attribute) and name in RUN and self._is_graph(mod, f.value):
            return True  # its result has the state's own fields
        if hit is None and isinstance(f, ast.Attribute) and _name(f.value) in ("self", "cls"):
            hit = _self_method(self.p, mod, e, name)
        if hit is None and isinstance(f, ast.Name):
            made = [n for fn in _ups(e) if isinstance(fn, FN) for n in ast.walk(fn) if isinstance(n, DEF) and n.name == f.id]
            hit = (mod, made[0]) if len(made) == 1 else None
        return bool(hit) and isinstance(hit[1], DEF) and self.returns(hit[0], hit[1], seen)

    def _typed(self, mod: str, e: ast.AST) -> tuple | None:
        """The project class of a parameter, as its annotation says."""
        for fn in [x for x in _ups(e) if isinstance(x, DEF)] if isinstance(e, ast.Name) and mod in self.p.trees else ():
            for a in fn.args.posonlyargs + fn.args.args + fn.args.kwonlyargs:
                if a.arg == e.id:
                    hit = self.p.resolve(mod, a.annotation) if a.annotation is not None else None
                    stored = any(isinstance(n, ast.Name) and n.id == e.id and isinstance(n.ctx, ast.Store) for n in ast.walk(fn))
                    return hit if hit and isinstance(hit[1], ast.ClassDef) and not stored else None
        return None

    def returns(self, mod: str, fn: ast.AST, seen: tuple = ()) -> bool:
        """Everything ``fn`` returns or yields has known names."""
        if isinstance(fn, ast.Lambda):
            return self.known(mod, fn.body, seen)
        link(self.p, mod)
        mine = [n for n in ast.walk(fn) if isinstance(n, (ast.Return, ast.Yield, ast.YieldFrom)) and next((u for u in _ups(n) if isinstance(u, FN)), None) is fn]
        return all(self.known(mod, n.value, seen) for n in mine)

    def _variable(self, mod: str, e: ast.Name, seen: tuple) -> bool:
        for fn in [x for x in _ups(e) if isinstance(x, FN)]:
            binds = [n for n in ast.walk(fn) if isinstance(n, ast.Name) and n.id == e.id and isinstance(n.ctx, ast.Store)]
            param = e.id in _every(fn)
            if not binds and not param:
                continue
            if not self._clean(mod, fn, e.id, seen):
                return False
            for b in binds:
                up = b.up
                if isinstance(up, (ast.Assign, ast.AnnAssign, ast.NamedExpr, ast.AugAssign)):
                    if up.value is not None and not self.known(mod, up.value, seen):
                        return False
                else:
                    return False  # a loop, with, tuple
            return not param or self._param(mod, fn, e.id, seen)
        hit = self.p.lookup(mod, e.id) if mod in self.p.trees else None
        return bool(hit) and isinstance(hit[1], (ast.Assign, ast.AnnAssign)) and self.known(hit[0], hit[1].value, seen)

    def _clean(self, mod: str, fn: ast.AST, name: str, seen: tuple) -> bool:
        """Nothing in ``fn`` adds a key to ``name`` under a name that is not written out."""
        for n in ast.walk(fn):
            if isinstance(n, ast.Subscript) and isinstance(n.ctx, ast.Store) and _name(n.value) == name and isinstance(n.value, ast.Name) and not self._key(mod, n.slice):
                return False
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name) and n.func.value.id == name:
                if n.func.attr == "update" and not all(self.known(mod, a, seen) for a in [*n.args, *(k.value for k in n.keywords if k.arg is None)]):
                    return False
                if n.func.attr == "setdefault" and n.args and not self._key(mod, n.args[0]):
                    return False
        return True

    def _param(self, mod: str, fn: ast.AST, name: str, seen: tuple) -> bool:
        """A parameter: the state a node gets, else what every caller gives."""
        if id(fn) in self.nodes and name == self.nodes[id(fn)]:
            return True
        if not isinstance(fn, DEF) or name not in [x.arg for x in fn.args.posonlyargs + fn.args.args + fn.args.kwonlyargs]:
            return False
        calls = self.sites.get(fn.name, [])
        if not calls or fn.name in self.used or fn.decorator_list:
            return False
        names = _args(fn)
        for m, call in calls:
            if any(isinstance(a, ast.Starred) for a in call.args) or any(k.arg is None for k in call.keywords):
                return False
            off = int(names[:1] in (["self"], ["cls"]) and isinstance(call.func, ast.Attribute))
            i = names.index(name) - off if name in names else 10**6
            got = call.args[i] if 0 <= i < len(call.args) else _pairs(call).get(name)
            if got is None:
                a = fn.args
                d = dict(zip([x.arg for x in (a.posonlyargs + a.args)][::-1], a.defaults[::-1])) | {x.arg: v for x, v in zip(a.kwonlyargs, a.kw_defaults) if v}
                got = d.get(name)
                m = mod
            if not self.known(m, got, seen):
                return False
        return True

    # ---- the graph's own writers, and what runs it
    def _is_graph(self, mod: str, e: ast.AST) -> bool:
        """``e`` is a graph compiled in this project."""
        if isinstance(e, ast.Await):
            return self._is_graph(mod, e.value)
        if isinstance(e, ast.Call):
            if _name(e.func) in ("compile", "with_config"):
                return True
            hit = self.p.resolve(mod, e.func)
            return bool(hit) and id(hit[1]) in self.compiled
        if mod in self.p.trees and (hit := self.p.resolve(mod, e)) and id(hit[1]) in self.compiled:
            return True
        if isinstance(e, ast.Name):
            for fn in [x for x in _ups(e) if isinstance(x, FN)]:
                vals = [n.value for n in ast.walk(fn) if isinstance(n, ast.Assign) and any(_name(t) == e.id for t in n.targets)]
                if vals:
                    return any(isinstance(v, (ast.Call, ast.Await)) and self._is_graph(mod, v) for v in vals)
        return False

    def _node(self, mod: str, scope: ast.AST, e: ast.AST | None) -> tuple | str | None:
        """What ``add_node`` runs: (module, function), ``"lib"`` for a library node with fixed keys, None: not known."""
        p = self.p
        if isinstance(e, ast.Lambda):
            return mod, e
        if isinstance(e, ast.Call):
            name = _name(e.func)
            if name == "partial" and e.args:
                return self._node(mod, scope, e.args[0])
            if name in ("ToolNode", "create_react_agent", "create_agent"):
                return "lib"
            hit = p.resolve(mod, e.func)
            if hit and id(hit[1]) in self.compiled or name == "compile":
                return "lib"
            if hit and isinstance(hit[1], ast.ClassDef):
                return self.c.method(*hit, "__call__")
            return None
        hit = p.resolve(mod, e) if e is not None else None
        if hit is None and isinstance(e, ast.Attribute) and _name(e.value) == "self":
            hit = _self_method(p, mod, scope, e.attr)
        if hit is None and isinstance(e, ast.Attribute) and isinstance(e.value, ast.Call):  # add_node("search", HotelSearch().execute)
            made = p.resolve(mod, e.value.func)
            hit = self.c.method(*made, e.attr) if made and isinstance(made[1], ast.ClassDef) else None
        if hit is None:
            return None
        if id(hit[1]) in self.compiled:
            return "lib"
        if isinstance(hit[1], DEF):
            return hit
        if isinstance(hit[1], (ast.Assign, ast.AnnAssign)):
            return self._node(hit[0], hit[1], hit[1].value)
        return None

    def run(self) -> dict[int, set[str]]:
        """{id(state class): fields nothing fills}."""
        p = self.p
        self.nodes: dict[int, str] = {}  # node and router functions -> the name of their state parameter
        plan: list[tuple] = []
        for b in self.builders:
            ok, fns = not b.get("lost") and not b.get("shape"), []
            for call in b["calls"] if ok else ():
                verb, mod = call.func.attr, getattr(call, "lgs_mod", b["mod"])
                kw = _pairs(call)
                if verb == "add_sequence":
                    ok = False
                if verb not in ("add_node", "add_conditional_edges"):
                    continue
                e = call.args[1] if len(call.args) > 1 else kw.get("action") or kw.get("path") or (call.args[0] if call.args and verb == "add_node" else None)
                got = self._node(mod, call, e)
                if got is None:
                    ok = False
                elif got != "lib":
                    names = [x for x in _args(got[1]) if x not in ("self", "cls")]
                    if names:
                        self.nodes[id(got[1])] = names[0]
                    fns.append((verb, *got))
            plan.append((b, ok, fns))
        if self.shut or not plan:
            return {}
        # one Command / Send / update_state with names from somewhere else: any field could be filled
        for name in ("Command", "Send"):
            for mod, call in self.sites.get(name, []):
                if not self.known(mod, call):
                    return {}
        for name in ("update_state", "aupdate_state"):
            for mod, call in self.sites.get(name, []):
                v = call.args[1] if len(call.args) > 1 else _pairs(call).get("values")
                if v is None or not self.known(mod, v):
                    return {}
        if self.sites.get("bulk_update_state") or self.sites.get("abulk_update_state"):
            return {}
        open_in = self.platform or not self._inputs()
        reads: dict[int, set[str]] = {}
        shut: set[str] = set()  # fields of a graph with a writer that cannot be read
        for b, ok, fns in plan:
            sid = id(b["schema"][1])
            fields = set(self.c.names(*b["schema"]))
            if not ok or not all(self.returns(m, fn) for verb, m, fn in fns if verb == "add_node"):
                shut |= fields
            if open_in:
                shut |= fields if b.get("input", 0) in (0, None) else b["input"]
            for _, m, fn in fns:
                io = helper_io(p, m, fn, node_io(p, m, fn))
                reads.setdefault(sid, set()).update(io["reads"])
        out: dict[int, set[str]] = {}
        for b, ok, fns in plan:
            mod, cls = b["schema"]
            names = self.c.names(mod, cls)
            for k in reads.get(id(cls), set()) & set(names) - shut - self.sets:
                if MANAGED.search(names[k]["type"] or "") or names[k]["name"] in self.sets:
                    continue
                if any(id(x) not in self.state for x in self.declared.get(k, [])) or self._written_about(k):
                    continue
                out.setdefault(id(cls), set()).add(k)
        return out

    def _inputs(self) -> bool:
        """Every place that runs a graph gives it an input whose names are known, and there is one."""
        ran = False
        for name in RUN:
            for mod, call in self.sites.get(name, []):
                f = call.func
                if not isinstance(f, ast.Attribute):
                    continue
                arg = call.args[0] if call.args else _pairs(call).get("input")
                graph = mod in self.p.trees and self._is_graph(mod, f.value)
                text = ast.unparse(f.value)
                if not graph:
                    if isinstance(arg, (ast.List, ast.JoinedStr, ast.ListComp)) or _str(arg) is not None:
                        continue
                    last = text.rsplit(".", 1)[-1]
                    if NOT_GRAPH.search(last) and not re.search(r"graph|workflow", last, re.I) or NOT_GRAPH.search(self._made(call, f.value)) or self._is_tool(mod, f.value):
                        continue
                ran |= graph or bool(GRAPHY.search(text))
                if arg is not None and not self.known(mod, arg):
                    return False
        for mod, t in self.trees.items():
            for n in ast.walk(t):
                if isinstance(n, ast.Call) and any(k.arg == "input" for k in n.keywords) and ".runs" in ast.unparse(n.func):  # LangGraph SDK
                    ran = True
                    if not self.known(mod, _pairs(n)["input"]):
                        return False
                if isinstance(n, ast.Call) and mod in self.p.trees:  # the graph handed to a library that runs it
                    for a in [*n.args, *(k.value for k in n.keywords)]:
                        if isinstance(a, (ast.Name, ast.Attribute, ast.Call)) and _name(n.func) not in QUIET and self._is_graph(mod, a):
                            hit = self.p.resolve(mod, n.func)
                            if not (hit and isinstance(hit[1], DEF)):
                                return False
        return ran

    def _is_tool(self, mod: str, e: ast.AST) -> bool:
        """``search.invoke(...)`` of a ``@tool`` function, or ``BY_NAME[name].invoke(...)`` with ``BY_NAME`` made of tools."""
        if isinstance(e, ast.Subscript):
            hit = self.p.resolve(mod, e.value) if mod in self.p.trees and isinstance(e.value, (ast.Name, ast.Attribute)) else None
            made = hit[1].value if hit and isinstance(hit[1], (ast.Assign, ast.AnnAssign)) else None
            if isinstance(made, (ast.DictComp, ast.ListComp)):
                it = made.generators[0].iter
                hit = self.p.resolve(hit[0], it) if isinstance(it, (ast.Name, ast.Attribute)) else None
                made = hit[1].value if hit and isinstance(hit[1], (ast.Assign, ast.AnnAssign)) else None
            each = made.values if isinstance(made, ast.Dict) else made.elts if isinstance(made, (ast.List, ast.Tuple)) else []
            return bool(each) and all(self._is_tool(hit[0], x) for x in each)
        hit = self.p.resolve(mod, e) if mod in self.p.trees and isinstance(e, (ast.Name, ast.Attribute)) else None
        return bool(hit and isinstance(hit[1], DEF) and any(_name(d.func if isinstance(d, ast.Call) else d) == "tool" for d in hit[1].decorator_list))

    def _made(self, call: ast.Call, e: ast.AST) -> str:
        """The code a local receiver was made by (``chain = prompt | llm``)."""
        out = []
        for fn in [x for x in _ups(call) if isinstance(x, (*FN, ast.Module))] if isinstance(e, ast.Name) else ():
            out += [ast.unparse(n.value) for n in ast.walk(fn) if isinstance(n, ast.Assign) and any(_name(t) == e.id for t in n.targets)]
            if out:
                break
        return " ".join(out)

    def _written_about(self, name: str) -> bool:
        """The name is in a file that is not Python (a config, a notebook, the web client): it could be sent from there."""
        if self.texts is None:
            self.texts, left = [], 30_000_000
            for d, ds, fs in os.walk(self.p.root):
                ds[:] = [x for x in ds if x not in SKIP_DIRS and not x.startswith(".")]
                for f in fs:
                    path = os.path.join(d, f)
                    if f.endswith(TEXT_FILES) and "lock" not in f and left > 0:
                        try:
                            left -= os.path.getsize(path)
                            with open(path, encoding="utf-8", errors="ignore") as fh:
                                self.texts.append(fh.read(3_000_000))
                        except OSError:
                            continue
        pat = re.compile(r"(?<![\w-])" + re.escape(name) + r"(?![\w-])")
        return any(pat.search(t) for t in self.texts)


# ---------------------------------------------------------------------- the pass over a finished map
def _dict_field(ann: ast.AST | None, total: bool, name: str) -> dict:
    """What a TypedDict used as an LLM output says: ``NotRequired``, ``total=False``, ``Annotated[str, "ko", "..."]``."""
    text = _name(getattr(ann, "value", None))
    if text in ("NotRequired", "Required"):
        return {"required": text == "Required"}
    _, metas = _annotated(ann)
    if len(metas) > 1 and isinstance(metas[0], ast.Constant) and metas[0].value is not Ellipsis:
        v = metas[0].value
        return {"required": False, **({"empty": True} if v is None else {"default": _shown(name, repr(v) if not isinstance(v, str) else f'"{v}"')})}
    return {"required": total}


KEEP = ("required", "default", "empty", "runtime")


def attach(model: dict, root: str, exclude: tuple[str, ...] = (), p: Project | None = None) -> None:
    """``schemas[].fields[]``: ``need`` (True / False: what the class declares; missing: a TypedDict declares nothing),
    ``value`` / ``empty`` / ``runtime`` (its default), ``never``. ``output_schemas[].fields[]``: ``required``, ``default``,
    ``empty``, ``runtime``. Both: ``check``, the validator that looks at the field."""
    p = p or Project(root, exclude)
    c = Classes(p)
    at = {(p.rel(m), n.lineno): (m, n) for m, t in p.trees.items() for n in ast.walk(t) if isinstance(n, ast.ClassDef)}

    def check(f: dict, seen: dict, name: str) -> None:
        if name in seen:
            rel, ln = seen[name]
            f["check"] = {"site": [rel, ln], "code": c.code(rel)[ln - 1].strip()[:160]}

    for o in (model.get("output_schemas") or {}).values():
        hit = at.get((o.get("file"), o.get("line")))
        if not hit:
            continue
        kind, seen = c.kind(*hit), c.checks(*hit)[0]
        names = c.names(*hit)
        for f in o["fields"]:
            d = names.get(f["name"])
            if not d or not kind:
                continue
            if kind == "dict":
                d = _dict_field(_field_ann(c, *hit, f["name"]), _total(c, *hit), f["name"])
            for k in KEEP:
                f.pop(k, None)
                if k in d:
                    f[k] = d[k]
            if not f.get("description") and d.get("description"):
                f["description"] = d["description"]
            check(f, seen, f["name"])
    try:
        n = Never(c, exclude)
        never = n.run()
    except RecursionError:
        n, never = None, {}
    asks: dict[int, bool] = {}  # a graph that takes another input, or a node that takes another class: not all of it is needed
    for b in n.builders if n else ():
        cls = b["schema"][1]
        other = "input" in b or any(
            i in n.nodes and (a := (fn.args.posonlyargs + fn.args.args)) and _name(next(x for x in a if x.arg == n.nodes[i]).annotation) not in ("", cls.name)
            for call in b["calls"] for got in [n._node(getattr(call, "lgs_mod", b["mod"]), call, call.args[1] if len(call.args) > 1 else call.args[0] if call.args else None)]
            if isinstance(got, tuple) for i, fn in [(id(got[1]), got[1])])  # fmt: skip
        asks[id(cls)] = asks.get(id(cls), False) or other
    api = {f for ep in model.get("entrypoints") or [] for f in ep.get("state_inputs") or []}
    for s in model["schemas"].values():
        hit = at.get((s.get("file"), s.get("line")))
        if not hit:
            continue
        kind, seen, names = c.kind(*hit), c.checks(*hit)[0], c.names(*hit)
        for f in s["fields"]:
            d = names.get(f["name"])
            if not d:
                continue
            if kind in ("model", "dataclass") and id(hit[1]) in asks and not (d["required"] and asks[id(hit[1])]):
                f["need"] = d["required"]
            if kind in ("model", "dataclass"):
                for k, to in (("default", "value"), ("empty", "empty"), ("runtime", "runtime")):
                    if d.get(k):
                        f[to] = d[k]
                if d.get("default") and redact.MASK in d["default"]:
                    f["default"] = d["default"]
            check(f, seen, f["name"])
            if f["name"] in never.get(id(hit[1]), ()) and f["name"] not in api and not f.get("writers"):
                f["never"] = True


def _field_ann(c: Classes, mod: str, cls: ast.ClassDef, name: str) -> ast.AST | None:
    return next((st.annotation for _, k in c.mro(mod, cls) for st in k.body if isinstance(st, ast.AnnAssign) and _name(st.target) == name), None)


def _total(c: Classes, mod: str, cls: ast.ClassDef) -> bool:
    return not any(k.arg == "total" and isinstance(k.value, ast.Constant) and k.value.value is False for k in cls.keywords)


def _demo() -> None:
    import tempfile
    import textwrap

    from langgraph_swagger import api_request, static

    files = {
        "app/__init__.py": "",
        "app/graph.py": """
            from typing import Optional
            from langgraph.graph import END, START, StateGraph
            from pydantic import BaseModel
            class State(BaseModel):
                question: str
                route: Optional[str] = None
                max_retries: int = 3
                from_config: str = ""
            def pick(state: State):
                if state.max_retries > 2 and state.from_config and state.route:
                    return {"route": state.question}
                return {}
            class Step:
                def run(self, state: State): return {"route": state.question}
            class Look(Step): ...
            def create_graph():
                g = StateGraph(State)
                g.add_node("pick", pick)
                g.add_node("look", Look().run)
                g.add_edge(START, "pick")
                g.add_edge("pick", END)
                return g.compile()
            """,
        "app/api.py": """
            from typing import Annotated, Optional
            from fastapi import FastAPI, Header
            from pydantic import BaseModel, Field, field_validator
            from .graph import create_graph
            app = FastAPI()
            graph = create_graph()
            class Ask(BaseModel):
                message: str
                locale: str = "ko"
                voice: bool = False
                coupon: Optional[str] = None
                note: Optional[str] = None
                @field_validator("note")
                @classmethod
                def _note(cls, v): return v
            def tail(b): return b.locale
            @app.post("/clean")
            async def clean(body: Ask, x_region: Annotated[str, Header()] = ""):
                tail(body)
                return await graph.ainvoke({"question": body.message})
            @app.post("/dump")
            async def dump(body: Ask): return keep(body.model_dump())
            @app.post("/unpack")
            async def unpack(body: Ask): return keep(**body)
            @app.post("/hand")
            async def hand(body: Ask): return CLIENT.send(body)
            @app.post("/any")
            async def any_(body: Ask, k: str): return getattr(body, k)
            @app.post("/later")
            async def later(body: Ask): raise NotImplementedError
            """,
        "conf.yaml": "from_config: x\n",
    }
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "app"))
        for name, text in files.items():
            with open(os.path.join(d, name), "w", encoding="utf-8") as fh:
                fh.write(textwrap.dedent(text))
        m = static.static_model(d, "app.graph:create_graph", "", {})
        assert m is not None
        eps = {e["routes"][0]: e["request"] for e in api_request.build(d, (), m["graphs"], m["schemas"])}
        got = {r.split("/")[1]: {v["name"] for v in q["values"] + q["headers"] if v.get("unused")} for r, q in eps.items()}
        assert got == {"clean": {"voice", "coupon", "X-Region"}, "dump": set(), "unpack": set(), "hand": set(), "any": set(), "later": set()}, got
        assert next(v for v in eps["POST /clean"]["values"] if v["name"] == "note")["check"]["site"][0] == "app/api.py"
        attach(m, d)
        f = {x["name"]: x for x in m["schemas"]["app.graph.State"]["fields"]}
        assert {k for k, x in f.items() if x.get("never")} == {"max_retries"}, f  # from_config is in a YAML file
        assert f["max_retries"]["value"] == "3" and f["question"]["need"] and f["route"]["empty"], f
        with open(os.path.join(d, "app", "more.py"), "w") as fh:
            fh.write("from langgraph.types import Command\ndef n(state): return Command(update=load())\n")
        m = static.static_model(d, "app.graph:create_graph", "", {})
        attach(m, d)
        assert not any(x.get("never") for s in m["schemas"].values() for x in s["fields"])  # a writer that cannot be read
    print("values ok")


if __name__ == "__main__":
    _demo()
