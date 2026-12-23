"""What a caller has to send: the full path, token, headers and request values of each FastAPI route.

``build`` returns the map's ``entrypoints``. Everything comes from the source text first (so a project that cannot be
imported has it too): the routers and their prefixes, the declared parameters, and the code a request runs through
(handler, dependencies, middleware), followed into project functions for

* headers taken by name (``request.headers.get("x")``) and headers handed on as a whole (their names are not in the code),
* which request value ends up in which state field, and which graph the route runs.

When the project was imported, FastAPI's own data goes on top: the registered routes give the real paths and
``app.openapi()`` the exact parameters. FastAPI versions store included routers differently, so neither is relied on
alone. No request is sent, no lifespan or dependency runs, and no app factory is called.

Nothing is guessed: a name, link or path the code does not show stays unknown and is marked so.
"""

from __future__ import annotations

import ast
import inspect
import json
import os
import re
import sys
from typing import Any

from langgraph_swagger import redact
from langgraph_swagger.static import INVOKE, Project, _self_method, find_builders
from langgraph_swagger.uses import SAME, TEXT

DEF = (ast.FunctionDef, ast.AsyncFunctionDef)
VERBS = {"get", "post", "put", "patch", "delete", "options", "head", "trace"}
PARAMS = {"Header": "header", "Query": "query", "Cookie": "cookie", "Path": "path", "Body": "body", "Form": "form", "File": "form"}
EMPTY = {"list": "[]", "dict": "{}", "str": '""', "set": "set()", "tuple": "()", "int": "0", "float": "0.0", "bool": "False"}  # default_factory=list
CONTAINERS = {"dict", "Dict", "list", "List", "set", "Set", "tuple", "Tuple", "Mapping", "Sequence"}
REQUEST = {"Request", "WebSocket", "HTTPConnection"}
SECURITY = {"HTTPBearer": "bearer", "HTTPBasic": "basic", "HTTPDigest": "digest", "APIKeyHeader": "apikey", "APIKeyQuery": "apikey",
            "APIKeyCookie": "apikey", "OAuth2PasswordBearer": "oauth2", "OAuth2AuthorizationCodeBearer": "oauth2", "OAuth2": "oauth2",
            "OpenIdConnect": "openid"}  # fmt: skip
QUIET = {"len", "bool", "isinstance", "type", "id", "hasattr", "inject"}  # inject: tracing writes into it, nothing is read
STRING = {"strip", "lstrip", "rstrip", "lower", "upper", "replace", "removeprefix", "removesuffix", "copy", "model_dump", "dict"}
DEPTH, BUDGET = 6, 400  # project functions entered in a row / per route
Site = list  # [file, line]


def _pairs(call: ast.Call) -> dict[str | None, ast.AST]:
    return {k.arg: k.value for k in call.keywords}


def _name(expr: ast.AST | None) -> str:
    return getattr(expr, "attr", None) or getattr(expr, "id", None) or ""


def _const(expr: ast.AST | None, other: Any = None) -> Any:
    return expr.value if isinstance(expr, ast.Constant) else other


def _header(name: str) -> str:
    """``x_client_id`` / ``x-client-id`` -> ``X-Client-Id``; a name written with capitals stays as written."""
    return "-".join(w[:1].upper() + w[1:] for w in name.split("-")) if name == name.lower() else name


def _shown(name: str, value: Any) -> str | None:
    """A default as text, masked when it looks like a secret by its own shape or by the name it is given to."""
    if value is None:
        return None
    text = redact.text(str(value))
    key = name.split(".")[-1].replace("-", "_")
    return redact.MASK if redact.text(f'{key} = "{_unquote(text)}"') != f'{key} = "{_unquote(text)}"' else text


def _unquote(s: str) -> str:
    return s[1:-1] if len(s) > 1 and s[0] in "\"'" and s[-1] == s[0] else s


# ---------------------------------------------------------------------- the source side
class Fields:
    """What a class declares: names, types, defaults and descriptions, from the source text."""

    def __init__(self, p: Project) -> None:
        self.p = p
        self.text: dict[str, list[str]] = {}

    def words(self, mod: str, expr: ast.AST | None) -> tuple[str, bool]:
        """(text, known) of a path expression: a literal, a constant, or both put together."""
        if expr is None:
            return "", True
        v = self.p.const(mod, expr)
        if v is not None and v not in ("__start__", "__end__"):
            return v, True
        parts = expr.values if isinstance(expr, ast.JoinedStr) else [expr.left, expr.right] if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add) else None  # fmt: skip
        if parts is not None:
            got = [self.words(mod, x.value if isinstance(x, ast.FormattedValue) else x) for x in parts]
            return "".join(g[0] for g in got), all(g[1] for g in got)
        return "<" + ast.unparse(expr)[:60] + ">", False

    def code(self, rel: str) -> list[str]:
        """The file as the Code view shows it: secrets masked, line numbers kept."""
        if rel not in self.text:
            with open(os.path.join(self.p.root, rel), encoding="utf-8") as fh:
                self.text[rel] = redact.text(fh.read()).split("\n")
        return self.text[rel]

    def fields(self, mod: str, cls: ast.ClassDef, depth: int = 0) -> list[dict]:
        """The fields a request model declares, base classes first."""
        out: list[dict] = []
        for b in cls.bases if depth < 5 else ():
            hit = self.p.resolve(mod, b)
            if hit and isinstance(hit[1], ast.ClassDef):
                out += self.fields(hit[0], hit[1], depth + 1)
        for st in cls.body:
            if not (isinstance(st, ast.AnnAssign) and isinstance(st.target, ast.Name)) or st.target.id[0] == "_" or _name(getattr(st.annotation, "value", None)) == "ClassVar":  # fmt: skip
                continue
            ann, metas = _annotated(st.annotation)
            info = next((m for m in [st.value, *metas] if isinstance(m, ast.Call) and _name(m.func) in ("Field", "field")), None)
            d = {"attr": st.target.id, "name": st.target.id, "type": _type(ann), "ann": (mod, ann), "site": [self.p.rel(mod), st.lineno]}
            d |= self._info(mod, st.target.id, info, st.value if st.value is not info else None)
            out = [f for f in out if f["attr"] != d["attr"]] + [d]
        return out

    def _info(self, mod: str, name: str, info: ast.Call | None, plain: ast.AST | None) -> dict:
        """default, required, description, alias from ``Field(...)`` / ``Header(...)`` and a plain default."""
        kw = _pairs(info) if info else {}
        first = info.args[0] if info and info.args else None
        val = plain if plain is not None else kw.get("default", first)
        if _const(val, 0) is Ellipsis:
            val = None
        factory = kw.get("default_factory")
        out: dict = {"required": val is None and factory is None}
        if factory is not None:
            made = EMPTY.get(_name(factory)) if isinstance(factory, ast.Name) else None
            out["default"] = made or redact.text(f"{ast.unparse(factory)}()" if _name(factory) else ast.unparse(factory))[:80]
            if not made:
                out["runtime"] = True
        elif isinstance(val, ast.Constant) and val.value is None:  # "= None": just optional
            out["empty"] = True
        elif val is not None:
            if any(isinstance(n, ast.Call) for n in ast.walk(val)):  # = datetime.now(), = os.getenv("X")
                out["runtime"] = True
            v = _const(val, val)
            out["default"] = _shown(name, ast.unparse(val)[:80] if v is val else json.dumps(v, ensure_ascii=False) if isinstance(v, str) else repr(v))  # fmt: skip
        alias = next((self.p.const(mod, kw[k]) for k in ("alias", "validation_alias") if k in kw), None)
        if alias:
            out["name"] = alias
        if "description" in kw:
            out["description"] = redact.text(self.words(mod, kw["description"])[0])
        return out

    def model(self, mod: str, ann: ast.AST | None) -> tuple[str, ast.ClassDef, bool] | None:
        """(module, class, is a list of it) of the one project class with fields in an annotation."""
        found, many = [], False
        for n in ast.walk(ann) if ann is not None else ():
            if isinstance(n, ast.Subscript) and _name(n.value) in CONTAINERS:
                many = True
            hit = self.p.resolve(mod, n) if isinstance(n, (ast.Name, ast.Attribute)) else None
            if hit and isinstance(hit[1], ast.ClassDef) and not any(_name(b).endswith(("Enum", "Flag")) for b in hit[1].bases) and hit[1] not in [f[1] for f in found]:  # fmt: skip
                found.append(hit)
        return (*found[0], many) if len(found) == 1 else None

    def flat(self, mod: str, cls: ast.ClassDef, pre: str = "", seen: tuple = (), path: tuple = ()) -> list[dict]:
        """The model's fields, with the fields of nested models under ``parent.child`` / ``parent[].child``."""
        out = []
        for f in self.fields(mod, cls):
            m, ann = f.pop("ann")
            at = (*path, f["attr"])  # as the code names it; "name" is what a caller sends (an alias)
            out.append({**f, "name": pre + f["name"], "attr": pre.replace("[]", "") + f["attr"], "_own": (mod, cls, f["attr"]), "_path": at})
            sub = self.model(m, ann)
            if sub and sub[1] not in (cls, *seen) and len(seen) < 3:
                inner = self.flat(sub[0], sub[1], f"{pre}{f['name']}{'[]' if sub[2] else ''}.", (*seen, cls), at)
                out += inner
        return out


def _classes(p: Project) -> Any:
    from langgraph_swagger.values import Classes

    return Classes(p)


class Source(Fields):
    """FastAPI objects, routes and what a request runs through, from the source text of a whole project."""

    def __init__(self, p: Project, schemas: dict, graphs: list[dict]) -> None:
        super().__init__(p)
        self.mods = {p.rel(m): m for m in p.files}
        self.scope: dict[int, ast.AST | None] = {}  # id(node) -> the function it is written in
        self.objects: dict[tuple, dict] = {}  # (module, id(scope), name) -> an app or router
        self.schemas = {(s.get("file"), s.get("line")): sid for sid, s in schemas.items() if s.get("file")}
        self.state_fields = {sid: {f["name"] for f in s["fields"]} for sid, s in schemas.items()}
        self.graph_schema = {g["id"]: g.get("state_schema") for g in graphs}
        self.classes = _classes(p)
        self.calls: dict[str, list[tuple[str, ast.Call]]] = {}  # callee name -> calls, for app setup functions
        self.globals: set[tuple] = set()  # (id(function), name) declared global there
        self._made_of: dict[tuple, set] = {}  # (id(expression), depth) -> _made
        self.routes: list[dict] = []
        self.graph_of: dict[int, str | None] = {}  # id(def or assignment that gives a compiled graph) -> graph id
        at = {(g["built_at"]["file"], g["built_at"]["line"]): g["id"] for g in reversed(graphs) if g.get("built_at")}
        for b in find_builders(p):
            gid = at.get((p.rel(b["mod"]), b["call"].lineno))  # None: a graph this map does not have
            for name in [*b["compiled"], b["scope"], None if b["scope"] else b["var"]]:
                hit = p.lookup(b["mod"], name) if name else None
                if hit:
                    self.graph_of.setdefault(id(hit[1]), gid)
        for mod, tree in p.trees.items():
            self._index(mod, tree, None)
        # app.state.graph = create_graph(), global _graph; _graph = create_graph(): name -> what it is set to
        self.attrs: dict[Any, set] = {}
        for mod, tree in p.trees.items():
            for n in ast.walk(tree):
                t = n.targets[0] if isinstance(n, ast.Assign) else n.target if isinstance(n, ast.AnnAssign) else None
                fn = self.scope.get(id(n))
                shared = isinstance(t, ast.Name) and (id(fn), t.id) in self.globals
                if (isinstance(t, ast.Attribute) or shared) and n.value is not None:
                    self.attrs.setdefault((mod, t.id) if shared else t.attr, set()).update(self._made(mod, fn, n.value))
        self._apps()

    def _made(self, mod: str, fn: Any, e: ast.AST, depth: int = 0) -> set:
        """The graph(s) an expression gives, through one local name or the callers of ``set_graph(graph)``."""
        key = (id(e), depth)
        if key not in self._made_of:
            self._made_of[key] = self._find_made(mod, fn, e, depth)
        return self._made_of[key]

    def _find_made(self, mod: str, fn: Any, e: ast.AST, depth: int) -> set:
        r = Walk(self, mod, fn, {}, None).ref(e)
        if r or not isinstance(e, ast.Name) or fn is None or depth > 3:
            return {r if r and r[0] == "graph" else None}
        names = [a.arg for a in fn.args.posonlyargs + fn.args.args]
        if e.id in names:
            i = names.index(e.id) - (names[0] in ("self", "cls"))
            return {x for m, c in self.calls.get(fn.name, []) if (a := c.args[i] if 0 <= i < len(c.args) else _pairs(c).get(e.id)) is not None
                    for x in self._made(m, self.scope.get(id(c)), a, depth + 1)}  # fmt: skip
        return {x for n in ast.walk(fn) if isinstance(n, ast.Assign) and _name(n.targets[0]) == e.id and not isinstance(n.targets[0], ast.Attribute)
                for x in self._made(mod, fn, n.value, depth + 1)}  # fmt: skip

    def _index(self, mod: str, node: ast.AST, fn: ast.AST | None) -> None:
        for c in ast.iter_child_nodes(node):
            self.scope[id(c)] = fn
            if isinstance(c, ast.Call):
                self.calls.setdefault(_name(c.func), []).append((mod, c))
            elif isinstance(c, ast.Global):
                self.globals |= {(id(fn), n) for n in c.names}
            self._index(mod, c, c if isinstance(c, DEF) else fn)

    # ---- names
    def lib(self, mod: str, expr: ast.AST | None, names: Any) -> str | None:
        """The name in ``names`` when ``expr`` is that FastAPI / Starlette class (also imported ``as``)."""
        if isinstance(expr, ast.Name):
            src = self.p._imports(mod).get(expr.id)
        elif isinstance(expr, ast.Attribute) and isinstance(expr.value, ast.Name):
            base = self.p._imports(mod).get(expr.value.id)
            src = base and (f"{base[0]}.{base[1]}" if base[1] else base[0], expr.attr)
        else:
            return None
        return src[1] if src and src[0].split(".")[0] in ("fastapi", "starlette") and src[1] in names else None

    def comment(self, rel: str, line: int) -> str:
        """The comment lines directly above ``line``, as written; for the first line of an ``if`` / ``with`` / ``try``
        block, the ones above that."""
        rows, out = self.code(rel), []
        while line > 1 and re.match(r"(if|with|async with|try)\b.*:$", rows[line - 2].strip()):
            line -= 1
        while line > 1 and (s := rows[line - 2].strip()).startswith("#"):
            out.insert(0, s.lstrip("#").strip())
            line -= 1
        return "\n".join(out)

    # ---- apps, routers and how they are put together
    def _apps(self) -> None:
        nodes = [(m, n) for m, t in self.p.trees.items() for n in ast.walk(t)]
        for mod, n in nodes:
            if isinstance(n, (ast.Assign, ast.AnnAssign)) and isinstance(n.value, ast.Call):
                kind = self.lib(mod, n.value.func, ("FastAPI", "APIRouter"))
                own = None if kind else self.p.resolve(mod, n.value.func)
                if own and isinstance(own[1], ast.ClassDef):  # class App(FastAPI)
                    kind = next((k for b in own[1].bases if (k := self.lib(own[0], b, ("FastAPI", "APIRouter")))), None)
                t = n.targets[0] if isinstance(n, ast.Assign) else n.target
                if kind and isinstance(t, ast.Name):
                    kw = _pairs(n.value)
                    scope = self.scope.get(id(n))
                    self.objects[(mod, id(scope) if scope else 0, t.id)] = {
                        "app": kind == "FastAPI", "prefix": self.words(mod, kw.get("prefix")), "up": [], "mw": [],
                        "deps": self._deps(mod, kw.get("dependencies")), "mod": mod, "var": t.id, "scope": scope, "blind": "route_class" in kw,
                        "routes": []}  # fmt: skip
                    for m in getattr(kw.get("middleware"), "elts", []):
                        if isinstance(m, ast.Call) and m.args:
                            self.objects[(mod, id(scope) if scope else 0, t.id)]["mw"].append((mod, m.args[0]))
        if not self.objects:
            return
        for mod, n in nodes:
            if isinstance(n, DEF):
                for d in n.decorator_list:
                    self._decorated(mod, n, d)
            elif isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute):
                verb = n.func.attr
                if verb not in ("include_router", "mount", "add_middleware", "add_api_route", "add_api_websocket_route"):
                    continue
                at = self.scope.get(id(n))
                o, kw = self.obj(mod, at, n.func.value), _pairs(n)
                if o is None:
                    continue
                arg = lambda i, k: n.args[i] if len(n.args) > i else kw.get(k)  # noqa: E731, B023
                if verb == "add_middleware":
                    o["mw"].append((mod, arg(0, "middleware_class")))
                elif verb == "include_router":
                    for child in self._each(mod, at, n, arg(0, "router")):
                        child["up"].append((o, self.words(mod, kw.get("prefix")), self._deps(mod, kw.get("dependencies"))))
                elif verb == "mount":
                    for child in self._each(mod, at, n, arg(1, "app")):
                        child["up"].append((o, self.words(mod, arg(0, "path")), None))  # its own app: no shared dependencies
                else:
                    hit = self.p.resolve(mod, arg(1, "endpoint"))
                    if hit and isinstance(hit[1], DEF):
                        methods = self._methods(kw.get("methods")) if verb == "add_api_route" else ["WEBSOCKET"]
                        self._route(o, hit[0], hit[1], self.words(mod, arg(0, "path")), methods, self._deps(mod, kw.get("dependencies")), kw.get("response_class"))  # fmt: skip

    def _each(self, mod: str, at: ast.AST | None, call: ast.Call, expr: ast.AST | None) -> list[dict]:
        """The router(s) an include names, also through ``for r in (a, b): app.include_router(r)``."""
        o = self.obj(mod, at, expr)
        if o is not None or not isinstance(expr, ast.Name):
            return [o] if o is not None else []
        for loop in ast.walk(at or self.p.trees[mod]):
            if isinstance(loop, ast.For) and _name(loop.target) == expr.id and any(x is call for x in ast.walk(loop)):
                it = loop.iter
                hit = self.p.resolve(mod, it)
                it = hit[1].value if hit and isinstance(hit[1], (ast.Assign, ast.AnnAssign)) else it
                m = hit[0] if hit else mod
                return [x for e in getattr(it, "elts", []) if (x := self.obj(m, at, e)) is not None]
        return []

    def obj(self, mod: str, at: ast.AST | None, expr: ast.AST | None, depth: int = 0) -> dict | None:
        """The app / router ``expr`` stands for where it is written (``at``: the enclosing function)."""
        if expr is None or depth > 4:
            return None
        if isinstance(expr, ast.Call):  # include_router(build_router())
            hit = self.p.resolve(mod, expr.func)
            if hit and isinstance(hit[1], DEF):
                for r in ast.walk(hit[1]):
                    if isinstance(r, ast.Return) and isinstance(r.value, ast.Name):
                        return self.obj(hit[0], hit[1], r.value, depth + 1)
            return None
        fn = at
        while isinstance(expr, ast.Name) and fn is not None:
            got = self.objects.get((mod, id(fn), expr.id))
            if got:
                return got
            names = [a.arg for a in fn.args.posonlyargs + fn.args.args + fn.args.kwonlyargs]
            if expr.id in names:  # def add_routes(app): ... called with one app
                seen = []
                for m, c in self.calls.get(fn.name, []):
                    i = names.index(expr.id)
                    a = c.args[i] if i < len(c.args) else _pairs(c).get(expr.id)
                    got = self.obj(m, self.scope.get(id(c)), a, depth + 1) if self.p.resolve(m, c.func) == (mod, fn) else None
                    if got is not None and got not in seen:
                        seen.append(got)
                return seen[0] if len(seen) == 1 else None
            fn = self.scope.get(id(fn))
        hit = self.p.resolve(mod, expr)
        return self.objects.get((hit[0], 0, _name(hit[1].targets[0] if isinstance(hit[1], ast.Assign) else hit[1].target))) if hit and isinstance(hit[1], (ast.Assign, ast.AnnAssign)) else None  # fmt: skip

    def _deps(self, mod: str, expr: ast.AST | None) -> list:
        return [(mod, d) for d in getattr(expr, "elts", []) if isinstance(d, ast.Call)]

    @staticmethod
    def _methods(expr: ast.AST | None) -> list[str]:
        return [str(_const(e, "")).upper() for e in getattr(expr, "elts", [])] or ["GET"]

    def _decorated(self, mod: str, fn: Any, d: ast.AST) -> None:
        call = d if isinstance(d, ast.Call) else None
        f = call.func if call else d
        if not call or not isinstance(f, ast.Attribute):
            return
        verb = f.attr
        if verb not in VERBS | {"api_route", "websocket", "middleware"}:
            return
        o = self.obj(mod, self.scope.get(id(fn)), f.value)
        if o is None:
            return
        if verb == "middleware":
            o["mw"].append((mod, fn))
            return
        kw = _pairs(call)
        methods = self._methods(kw.get("methods")) if verb == "api_route" else [verb.upper()]
        self._route(o, mod, fn, self.words(mod, call.args[0] if call.args else kw.get("path")), methods, self._deps(mod, kw.get("dependencies")), kw.get("response_class"))  # fmt: skip

    def _route(self, o: dict, mod: str, fn: Any, path: tuple, methods: list[str], deps: list, response: Any) -> None:
        self.routes.append({"o": o, "mod": mod, "fn": fn, "path": path, "methods": methods, "deps": deps, "response": response})

    def paths(self, o: dict, seen: tuple = ()) -> list[dict]:
        """Every way ``o`` is reached from an app: prefix, whether it is known, dependencies and middleware on the way."""
        text, known = o["prefix"]
        here = {"prefix": text, "known": known, "deps": o["deps"], "mw": o["mw"], "app": o["app"], "root": o}
        if not o["up"] or id(o) in seen:
            return [here]
        out = []
        for up, (pre, ok), deps in o["up"]:
            for w in self.paths(up, (*seen, id(o))):
                out.append({"prefix": w["prefix"] + pre + text, "known": w["known"] and ok and known, "app": w["app"], "root": w["root"], "mw": w["mw"] + o["mw"],
                            "deps": o["deps"] if deps is None else w["deps"] + deps + o["deps"]})  # fmt: skip
        return out

    def served(self, rs: list[dict]) -> dict | None:
        """Where the app that serves these routes is: a module-level name, or a function without required arguments
        that makes it (a run from the app loads it). None: no app found, or one only code with arguments can make."""
        for r in rs:
            for o in [w["root"] for w in self.paths(r["o"]) if w["app"]]:
                fn = o["scope"]
                if fn is None:
                    return {"module": o["mod"], "name": o["var"], "factory": False}
                a = fn.args
                if self.scope.get(id(fn)) is None and len(a.posonlyargs + a.args) == len(a.defaults) and all(a.kw_defaults) and any(
                        isinstance(x, ast.Return) and _name(x.value) == o["var"] for x in ast.walk(fn)):  # fmt: skip
                    # app = create_app() at module level: the project's own instance, made once
                    for t in self.p.trees[o["mod"]].body:
                        if isinstance(t, ast.Assign) and isinstance(t.value, ast.Call) and _name(t.value.func) == fn.name and isinstance(t.targets[0], ast.Name):
                            return {"module": o["mod"], "name": t.targets[0].id, "factory": False}
                    return {"module": o["mod"], "name": fn.name, "factory": True}
        return None

    # ---- one route
    def trace(self, r: dict, way: dict) -> Trace:
        T = Trace(self, r["path"][0])
        for mod, mw in way["mw"]:
            T.middleware(mod, mw, r["methods"] == ["WEBSOCKET"])
        for mod, d in [*way["deps"], *r["deps"]]:
            T.depends(mod, d)
        T.function(r["mod"], r["fn"], "handler")
        return T

    def request(self, rs: list[dict]) -> dict:
        """Everything a caller of the route sends, as far as the source shows it. ``rs``: the paths of one handler."""
        r = rs[0]
        ways = {}  # the same handler behind other dependencies or middleware: they can read a value too
        for x in rs:
            for w in self.paths(x["o"]):
                ways.setdefault(tuple(id(d[1]) for d in [*w["mw"], *w["deps"], *x["deps"]]), (x, w))
        traces = [self.trace(*w) for w in list(ways.values())[:8]]
        T = traces[0]
        if len(ways) > 8:
            T.blind = True
        rel = self.p.rel(r["mod"])
        models = {v["key"][0]: (v["cls"], bool(v.get("many"))) for t in traces for v in t.values if v.get("cls")}
        for t in traces:
            models |= {k: (c, False) for k, c in t.bundles.items()}
        body = [v for v in T.values if v["in"] in ("body", "form")]
        out: list[dict] = [v for v in T.values if v not in body]
        kinds = {v["in"] for v in body}
        whole = len(body) == 1 and not body[0].get("embed")
        for v in body:
            cls = v.pop("cls", None)
            pre = "" if (whole or v["in"] == "form") and cls else f"{v['name']}[]." if v.get("many") else f"{v['name']}."
            rows = self.flat(cls[0], cls[1], pre) if cls else []
            for f in rows:
                out.append({**f, "in": v["in"], "key": (v["key"][0], f["attr"][len(pre.replace("[]", "")):])})
            if not rows or pre:
                at = next((i for i, x in enumerate(out) if x.get("key", ("",))[0] == v["key"][0]), len(out))
                out.insert(at, {**v, "whole": whole and v["in"] == "body"})
            if cls and whole and v["in"] == "body":
                T.model = {"name": cls[1].name, "file": self.p.rel(cls[0]), "line": cls[1].lineno, "many": bool(v.get("many"))}
        for key, x in T.read.items():  # a body without a model: the names the code takes out of it
            if key[0] in T.loose and key[1]:
                where = {"$json": "body", "$form": "form", "$query": "query", "$cookie": "cookie"}.get(key[0], "body")
                got = next((o for o in out if o.get("whole") and o["key"][0] == key[0]), None)
                if got:
                    out.remove(got)
                if not any(o["name"] == key[1] and o["in"] == where for o in out):
                    out.append({"name": key[1], "attr": key[1], "key": key, "in": where, "type": None, "required": x["required"], "by_name": True, "site": x["site"], "given": x["given"]})  # fmt: skip
        for v in out:
            key = v.pop("key", None)
            v.pop("embed", None), v.pop("many", None)
            v["state"] = T.links_of(key, self.state_fields)
            v["read"] = key in T.read or bool(v["state"])
            v["key"] = key
        from langgraph_swagger.values import unread

        unread(self, traces, rs, out, models)
        for x in [*out, *T.headers.values()]:
            given = x.pop("given", None) or {None}
            if x["required"] is None and len(given) == 1 and None not in given:  # .get("lang", "ko") wherever it is read
                x["required"], x["default"] = False, _shown(x["name"], next(iter(given)))
            for k in ("key", "_own", "_path", "_arg", "also"):
                x.pop(k, None)
        return {
            "stream": T.stream or _name(r["response"]) in STREAM or _name(r["fn"].returns) in STREAM,
            "auth": T.auth, "headers": sorted(T.headers.values(), key=lambda h: (h["via"] != "declared", not h["required"])),
            "values": out, "model": T.model, "forwards": T.forwards, "file": rel, "raw": bool(T.loose & {"$json", "$form"}) or any(v.get("whole") for v in out),
            "form": "multipart" if any("UploadFile" in (v.get("type") or "") or (v.get("type") or "").startswith("bytes") for v in body) else "form" if "form" in kinds or "$form" in T.loose else None,
            "graphs": T.graphs, "invokes": T.invokes, "source": "code",
            "sets": [(x["schema"], x["field"], x["site"]) for x in T.links if "field" in x],
        }  # fmt: skip


STREAM = {"StreamingResponse", "EventSourceResponse"}


def _annotated(ann: ast.AST | None) -> tuple[ast.AST | None, list[ast.AST]]:
    if isinstance(ann, ast.Subscript) and _name(ann.value) == "Annotated" and isinstance(ann.slice, ast.Tuple):
        return ann.slice.elts[0], ann.slice.elts[1:]
    return ann, []


def _type(ann: ast.AST | None) -> str | None:
    return (ann.value if isinstance(ann, ast.Constant) and isinstance(ann.value, str) else ast.unparse(ann)[:80]) if ann is not None else None


class Trace:
    """What one request meets on its way: collected while its functions are walked."""

    def __init__(self, s: Source, path: str) -> None:
        self.s = s
        self.in_path = set(re.findall(r"\{(\w+)", path))
        self.auth: list[dict] = []
        self.headers: dict[str, dict] = {}
        self.values: list[dict] = []
        self.forwards: list[dict] = []
        self.read: dict[tuple, dict] = {}  # (parameter, "a.b") -> where the code takes it
        self.links: list[dict] = []  # request value -> state field
        self.loose: set[str] = set()  # parameters whose fields are only known by the code that reads them
        self.graphs: list[str] = []
        self.model: dict | None = None
        self.stream = self.invokes = False
        self.kind, self.who = "handler", ""
        self.left = BUDGET
        self.done: dict[tuple, Any] = {}  # FastAPI runs one dependency once per request
        # for the values nobody reads (values.unread): the functions FastAPI runs with what it gives them, ...
        self.ran: list[tuple] = []
        self.mws: list[tuple] = []  # ... the project's middleware, header parameters, models taken apart, ...
        self.hargs: list[tuple] = []
        self.bundles: dict[str, tuple] = {}
        self.blind = False  # ... and whether something runs that the source does not show

    # ---- declared parameters
    def function(self, mod: str, fn: Any, kind: str, own: Any = None) -> Any:
        """Read ``fn``'s parameters as FastAPI does, then walk its body. Returns what it returns."""
        was, self.kind, self.who = (self.kind, self.who), kind, getattr(fn, "name", "")
        env: dict = {}
        if own is not None:
            env["self"] = own
        a = fn.args
        names = a.posonlyargs + a.args
        defaults = dict(zip([x.arg for x in names][len(names) - len(a.defaults):], a.defaults))
        defaults |= {x.arg: d for x, d in zip(a.kwonlyargs, a.kw_defaults) if d is not None}
        for x in names + a.kwonlyargs:
            if x.arg not in env and x.arg not in ("self", "cls"):
                env[x.arg] = self.param(mod, fn, x, defaults.get(x.arg))
        self.ran.append((mod, fn, dict(env)))
        ret = Walk(self.s, mod, fn, env, self).run()
        self.kind, self.who = was
        return ret

    def param(self, mod: str, fn: Any, x: ast.arg, default: ast.AST | None) -> Any:
        ann = x.annotation
        if isinstance(ann, ast.Constant) and isinstance(ann.value, str):
            try:
                ann = ast.parse(ann.value, mode="eval").body
            except SyntaxError:
                ann = None
        hit = self.s.p.resolve(mod, ann) if isinstance(ann, (ast.Name, ast.Attribute)) else None
        amod = mod
        if hit and isinstance(hit[1], (ast.Assign, ast.AnnAssign)) and isinstance(hit[1].value, ast.Subscript):
            amod, ann = hit[0], hit[1].value  # UserDep = Annotated[User, Depends(get_user)]
        ann, metas = _annotated(ann)
        site = [self.s.p.rel(mod), x.lineno]
        marks = [(amod, m) for m in metas] + ([(mod, default)] if isinstance(default, ast.Call) else [])
        for m, c in marks:
            if self.s.lib(m, getattr(c, "func", c), ("Depends", "Security")):
                got = self.depends(m, c if isinstance(c, ast.Call) else ast.Call(c, [], []), (amod, ann), site)
                return got or self._typed(amod, ann)
        if any(self.s.lib(amod, n, REQUEST) for n in ast.walk(ann or ast.Pass())):
            return ("req",)
        info = next(((m, c, k) for m, c in marks if (k := self.s.lib(m, getattr(c, "func", c), PARAMS))), None)
        if any(self.s.lib(amod, n, ("Response", "BackgroundTasks", "SecurityScopes")) for n in ast.walk(ann or ast.Pass())) and not info:
            return None
        plain = None if info and default is info[1] else default
        d = {"name": x.arg, "attr": x.arg, "type": _type(ann), "site": site, "key": (x.arg, "")}
        call = info[1] if info and isinstance(info[1], ast.Call) else None
        got = self.s._info(info[0] if info else mod, x.arg, call, plain)
        cls = self.s.model(amod, ann)
        where = PARAMS[info[2]] if info else "path" if x.arg in self.in_path else None
        if where is None:
            up = "UploadFile" in (d["type"] or "")
            bare = [n for n in ast.walk(ann or ast.Pass()) if isinstance(n, ast.Subscript) or isinstance(n, ast.Name)]
            where = "form" if up else "body" if cls or any(_name(getattr(n, "value", n)) in CONTAINERS or _name(n) in CONTAINERS for n in bare) else "query"
        d |= {**got, "in": where}
        if where == "path":
            d["required"] = True
        if where == "header":
            under = _const(_pairs(call).get("convert_underscores"), True) if call else True
            if cls:  # Header() on a model: one header per field
                for f in self.s.fields(cls[0], cls[1]):
                    f.pop("ann")
                    self.header(f["name"].replace("_", "-") if f["name"] == f["attr"] else f["name"], f["required"], f["site"], "declared", {**f, "_arg": f["attr"]})
                self.hargs.append((mod, fn, x.arg, None, cls[:2]))
                return None
            name = got.get("name") or (x.arg.replace("_", "-") if under else x.arg)
            self.header(name, d["required"], site, "declared", {**d, "_arg": x.arg})
            self.hargs.append((mod, fn, x.arg, x.arg, None))
            return None
        if cls and where in ("body", "form"):
            d |= {"cls": cls[:2], "many": cls[2]}
        elif cls:  # Query() on a model: one parameter per field
            self.bundles[x.arg] = cls[:2]
            for f in self.s.flat(cls[0], cls[1]):
                self.value({**f, "in": where, "key": (x.arg, f["attr"])})
            return ("val", x.arg, "")
        elif where == "body":
            self.loose.add(x.arg)
            d["whole"] = True
        if call and _const(_pairs(call).get("embed")) is True:
            d["embed"] = True
        self.value(d)
        return ("val", x.arg, "")

    def _typed(self, mod: str, ann: ast.AST | None) -> Any:
        hit = self.s.p.resolve(mod, ann) if ann is not None else None
        return ("inst", *hit) if hit and isinstance(hit[1], ast.ClassDef) else None

    def value(self, d: dict) -> None:
        if not any(v["name"] == d["name"] and v["in"] == d["in"] for v in self.values):
            self.values.append(d)

    def header(self, name: str, required: bool | None, site: Site, via: str, d: dict | None = None) -> None:
        h, given = self.headers.get(name.lower()), (d or {}).pop("given", None)
        if h is None:
            self.headers[name.lower()] = {**({"given": set()} if via == "read" else {}),
                "name": _header(name), "required": required, "via": via, "site": site, "where": self.kind, "by": self.who,
                **{k: d[k] for k in ("type", "default", "description", "runtime", "empty", "_arg") if d and d.get(k)}}  # fmt: skip
        elif h["via"] == "declared":
            h["also"] = True
        elif via == "read" and h["via"] == "read":
            h["required"] = h["required"] and required  # both ["x"] and .get("x"): not certain
        if via == "read" and "given" in self.headers[name.lower()]:
            self.headers[name.lower()]["given"].add(given)

    def depends(self, mod: str, call: ast.Call, typed: tuple | None = None, site: Site | None = None) -> Any:
        """``Depends(x)``: a token scheme, a function, a class, or an object that is called."""
        target = call.args[0] if call.args else _pairs(call).get("dependency")
        if target is None and typed:  # Depends(): the annotation is the dependency
            mod, target = typed
        if target is None:
            self.blind = True
            return None
        hit = (mod, target) if isinstance(target, ast.Call) else self.s.p.resolve(mod, target)
        if hit and isinstance(hit[1], (ast.Assign, ast.AnnAssign)):
            hit = (hit[0], hit[1].value)
        if not hit:
            self.blind = True  # a library's dependency
            return None
        key = (hit[0], ast.dump(hit[1]) if isinstance(hit[1], ast.Call) else id(hit[1]))
        if key not in self.done:
            self.done[key] = None
            self.done[key] = self._depend(*hit)
        return self.done[key]

    def _depend(self, mod: str, node: ast.AST) -> Any:
        if isinstance(node, DEF):
            return self.function(mod, node, "dependency")
        if isinstance(node, ast.ClassDef):
            init = self.method((mod, node), "__init__")
            if init:
                self.function(*init, "dependency", ("inst", mod, node))
            else:  # a dataclass / model as a bundle of query parameters
                self.bundles[node.name] = (mod, node)
                for f in self.s.fields(mod, node):
                    f.pop("ann")
                    self.value({**f, "in": "query", "key": (node.name, f["attr"])})
            return ("inst", mod, node)
        if not isinstance(node, ast.Call):
            self.blind = True
            return None
        cls = self.s.p.resolve(mod, node.func)
        known = self.scheme(mod, node, cls)
        if cls and isinstance(cls[1], ast.ClassDef):  # Depends(RoleChecker("admin"))
            run = self.method(cls, "__call__")
            self.blind |= not run and not known
            return self.function(*run, "dependency", ("inst", *cls)) if run else None
        if cls and isinstance(cls[1], DEF):  # Depends(require("admin")): the function it builds
            for st in cls[1].body:
                if isinstance(st, DEF) and any(isinstance(r, ast.Return) and _name(r.value) == st.name for r in cls[1].body):
                    return self.function(cls[0], st, "dependency")
        self.blind |= not known
        return None

    def scheme(self, mod: str, call: ast.Call, cls: tuple | None) -> bool:
        """A FastAPI security class (or a project class made from one) -> one row under the token heading."""
        kind, kw = self.s.lib(mod, call.func, SECURITY), _pairs(call)
        site = [self.s.p.rel(mod), call.lineno]
        c = cls
        while not kind and c and isinstance(c[1], ast.ClassDef):
            kind = next((k for b in c[1].bases if (k := self.s.lib(c[0], b, SECURITY))), None)
            sup = [n for n in ast.walk(c[1]) if isinstance(n, ast.Call) and _name(n.func) == "__init__"]
            kw = {**(_pairs(sup[0]) if sup else {}), **kw}
            c = next((h for b in c[1].bases if (h := self.s.p.resolve(c[0], b))), None)
        if not kind:
            return False
        s = SECURITY[kind]
        a = {"scheme": s, "in": "header", "name": "Authorization", "required": _const(kw.get("auto_error"), True) is not False, "site": site}
        if s == "apikey":
            a |= {"in": kind[6:].lower(), "name": self.s.p.const(mod, kw.get("name"))}
        if "tokenUrl" in kw:
            a["token_url"] = self.s.words(mod, kw["tokenUrl"])[0]
        if "description" in kw:
            a["description"] = redact.text(self.s.words(mod, kw["description"])[0])
        if (a["name"], a["scheme"]) not in [(x["name"], x["scheme"]) for x in self.auth]:
            self.auth.append(a)
        return True

    def method(self, cls: tuple, name: str) -> tuple | None:
        for m, c in [cls, *(h for b in cls[1].bases if (h := self.s.p.resolve(cls[0], b)))]:
            for st in getattr(c, "body", []):
                if isinstance(st, DEF) and st.name == name:
                    return m, st
        return None

    def middleware(self, mod: str, mw: ast.AST | None, socket: bool) -> None:
        if isinstance(mw, DEF):  # @app.middleware("http"): the first argument is the request
            if socket:
                return
            args = mw.args.posonlyargs + mw.args.args
            self.mws.append((mod, mw, args[0].arg if args else None, tuple(a.arg for a in args[1:])))
            Walk.enter(self, mod, mw, {args[0].arg: ("req",)} if args else {}, "middleware", mw.name)
            return
        hit = self.s.p.resolve(mod, mw) if mw is not None else None
        if not hit or not isinstance(hit[1], ast.ClassDef):
            src = self.s.p._imports(mod).get(_name(getattr(mw, "value", None)) or _name(mw))  # a library's middleware (CORS, gzip, ...)
            self.blind |= src is None or src[0].split(".")[0] in {m.split(".")[0] for m in self.s.p.trees}
            return
        for name, ref in (("dispatch", ("req",)), ("__call__", ("scope",))):  # BaseHTTPMiddleware / plain ASGI
            run = None if socket and name == "dispatch" else self.method(hit, name)
            if run:
                args = [a.arg for a in run[1].args.posonlyargs + run[1].args.args]
                self.mws.append((*run, args[1] if name == "dispatch" and len(args) > 1 else None, tuple(args[2:])))
                env = {"self": ("inst", *hit), **({args[1]: ref} if len(args) > 1 else {})}
                Walk.enter(self, *run, env, "middleware", hit[1].name)

    def forward(self, rel: str, st: ast.AST, line: int, to: str | None, named: bool = False) -> None:
        """A place whose header names the code does not show."""
        if not any(f["site"] == [rel, line] for f in self.forwards):
            self.forwards.append({"site": [rel, line], "to": to, "code": self.s.code(rel)[line - 1].strip(), "comment": self.s.comment(rel, st.lineno), "where": self.kind, "by": self.who, **({"by_name": True} if named else {})})  # fmt: skip

    def links_of(self, key: tuple | None, state_fields: dict) -> list[dict]:
        out = []
        for ln in self.links if key else ():
            if ln.get("spread") == key[0]:  # State(**body.model_dump()): the fields both sides have
                f = key[1]
                hit = f if f and "." not in f and f in state_fields.get(ln["schema"], ()) else None
            else:
                hit = ln["field"] if "spread" not in ln and ln["key"] == key else None
            if hit:
                got = next((o for o in out if (o["schema"], o["field"]) == (ln["schema"], hit)), None)
                if got is None:
                    out.append(got := {"schema": ln["schema"], "field": hit, "sites": []})
                if ln["site"] not in got["sites"]:
                    got["sites"].append(ln["site"])
        return out


class Walk:
    """One function body in source order. ``env``: what a local name stands for, only where that is certain:
    the request, its headers, a request value, an object of a project class, a graph, a state or an input dict."""

    def __init__(self, s: Source, mod: str, fn: Any, env: dict, t: Trace | None, stack: tuple = (), seen: tuple = ()) -> None:
        self.seen = seen
        self.s, self.mod, self.fn, self.env, self.t, self.stack = s, mod, fn, env, t, stack
        self.rel = s.p.rel(mod)
        self.st: ast.AST = fn
        self.rets: list = []
        self.copies: dict[int, tuple] = {}  # a copy of the headers, until it is handed on
        self.locals: dict[str, ast.AST] = {}

    @classmethod
    def enter(cls, t: Trace, mod: str, fn: Any, env: dict, kind: str, who: str) -> None:
        was, t.kind, t.who = (t.kind, t.who), kind, who
        cls(t.s, mod, fn, env, t).run()
        t.kind, t.who = was

    def run(self) -> Any:
        body = self.fn.body if isinstance(self.fn.body, list) else [self.fn.body]
        self.block(body)
        for st, line in self.copies.values():
            self.t.forward(self.rel, st, line, None)
        got = [r for r in self.rets if r is not None]
        return got[0] if got and all(r == got[0] for r in got) else None

    # ---- statements
    def block(self, body: list) -> None:
        for st in body:
            self.stmt(st)

    def stmt(self, st: ast.AST) -> None:
        if isinstance(st, DEF):
            self.locals[st.name] = st
            return
        if isinstance(st, ast.ClassDef):
            return
        self.st = st
        if isinstance(st, (ast.Assign, ast.AnnAssign)) and st.value is not None:
            targets = st.targets if isinstance(st, ast.Assign) else [st.target]
            for t in targets:
                if isinstance(t, ast.Tuple) and isinstance(st.value, ast.Tuple) and len(t.elts) == len(st.value.elts):
                    for a, b in zip(t.elts, st.value.elts):
                        self.bind(a, self.see(b), b)
                    break
            else:
                got = self.see(st.value)
                for t in targets:
                    self.bind(t, got, st.value)
            return
        if isinstance(st, (ast.Return, ast.Expr)) and st.value is not None:
            v = st.value
            got = self.see(v.value if isinstance(v, ast.Yield) and v.value is not None else v)
            if isinstance(st, ast.Return) or isinstance(v, ast.Yield):
                self.rets.append(got if got else ("parts", tuple(sorted(p))) if (p := self.parts(v)) else None)
                if got == ("hdr",):
                    self.t.forward(self.rel, st, v.lineno, None)
            return
        for name, val in ast.iter_fields(st):  # tests, loop sources, with items; then the blocks inside
            for c in val if isinstance(val, list) else [val]:
                if isinstance(c, ast.expr) and name != "target":
                    self.see(c)
                elif isinstance(c, ast.withitem):
                    got = self.see(c.context_expr)
                    if c.optional_vars is not None:
                        self.bind(c.optional_vars, got, None)
                elif isinstance(c, ast.stmt):
                    self.stmt(c)
                elif isinstance(c, (ast.excepthandler, ast.match_case)):
                    self.block(c.body)

    def bind(self, t: ast.AST, got: Any, value: ast.AST | None) -> None:
        if isinstance(t, ast.Name):
            if got is None and value is not None and (p := self.parts(value)):
                got = ("parts", tuple(sorted(p)))
            old = self.env.get(t.id, got)
            # two different values under one name (a branch, a rewrite): no longer certain
            self.env[t.id] = got if old == got or not (_val(old) or _val(got)) or _same(old, got) else ("mixed",)
        elif isinstance(t, ast.Attribute):
            base = self.ref(t.value)
            if got == ("hdr",):
                self.t.forward(self.rel, self.st, self.st.lineno, None)
            if base and base[0] == "state":
                self.link(base[1], t.attr, value, t.lineno)
        elif isinstance(t, ast.Subscript):
            base, k = self.ref(t.value), self.s.p.const(self.mod, t.slice)
            if base and base[0] == "dict" and k and value is not None:
                base[1].append((k, self.parts(value), [self.rel, t.lineno]))
        elif isinstance(t, (ast.Tuple, ast.List)):
            for e in t.elts:
                self.bind(e, None, None)

    # ---- expressions
    def see(self, e: ast.AST) -> Any:
        """Note every read inside ``e`` and return what ``e`` itself stands for."""
        got = self.ref(e, True)
        if got and got[0] == "copy":  # headers = dict(request.headers): reported where it is handed on
            self.copies.setdefault(id(e), (self.st, e.lineno))
            return ("copy", id(e)) if len(got) == 1 else got
        return got

    def kids(self, e: ast.AST) -> None:
        for c in ast.iter_child_nodes(e):
            if isinstance(c, (ast.expr, ast.keyword, ast.comprehension)):
                if isinstance(c, ast.expr):
                    got = self.ref(c, True)
                    if got == ("copy",):
                        self.copies.setdefault(id(c), (self.st, c.lineno))
                else:
                    self.kids(c)

    def ref(self, e: ast.AST | None, note: bool = False) -> Any:
        if e is None:
            return None
        if isinstance(e, ast.Name):
            if e.id in self.env:
                return self.env[e.id]
            return self.known(e)
        if isinstance(e, (ast.Await, ast.Starred, ast.NamedExpr)):
            got = self.ref(e.value, note)
            if isinstance(e, ast.NamedExpr):
                self.bind(e.target, got, e.value)
            return got
        if isinstance(e, ast.BoolOp) or isinstance(e, ast.IfExp):
            xs = [e.body, e.orelse] if isinstance(e, ast.IfExp) else e.values
            if note and isinstance(e, ast.IfExp):
                self.ref(e.test, True)
            got = [r for x in xs if (r := self.ref(x, note)) is not None]
            return got[0] if got and all(g == got[0] for g in got) else None
        if isinstance(e, ast.Attribute):
            return self.attribute(e, note)
        if isinstance(e, ast.Subscript):
            return self.item(e, e.value, e.slice, True, note)
        if isinstance(e, ast.Call):
            return self.call(e, note)
        if isinstance(e, ast.Dict):
            whole = any(k is None and self.ref(v) == ("hdr",) for k, v in zip(e.keys, e.values))
            if note:
                self.kids(e)
            if whole:
                return ("copy",)
            rows = [(k, self.parts(v), [self.rel, x.lineno]) for x, v in zip(e.keys, e.values) if x is not None and (k := self.s.p.const(self.mod, x))]
            rows += [("**", {r[1:]}, [self.rel, v.lineno]) for x, v in zip(e.keys, e.values) if x is None and (r := self.ref(v)) and r[0] == "val"]
            return ("dict", rows)
        if note:
            if isinstance(e, ast.Compare) and len(e.ops) == 1 and isinstance(e.ops[0], (ast.In, ast.NotIn)) and self.ref(e.comparators[0]) in (("hdr",), ("copy",)):  # fmt: skip
                self.name_read(e.left, e, None)
                return None
            if isinstance(e, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
                for g in e.generators:
                    if self.ref(g.iter) == ("hdr",) and self.t:
                        self.t.forward(self.rel, self.st, g.iter.lineno, None)
            if not isinstance(e, ast.Lambda):
                self.kids(e)
        return None

    def known(self, e: ast.AST) -> Any:
        """A name from outside the function: a compiled graph, or an object of a project class."""
        hit = self.s.p.resolve(self.mod, e)
        if not hit:
            return None
        if isinstance(hit[1], (ast.Assign, ast.AnnAssign)):
            if id(hit[1]) in self.s.graph_of:
                return ("graph", self.s.graph_of[id(hit[1])])
            v = hit[1].value
            if one := self.shared((hit[0], _name(e))):
                return one
            made = self.s.p.resolve(hit[0], v.func) if isinstance(v, ast.Call) else None
            if made and id(made[1]) in self.s.graph_of:
                return ("graph", self.s.graph_of[id(made[1])])
            return ("inst", *made) if made and isinstance(made[1], ast.ClassDef) else None
        return None

    def attribute(self, e: ast.Attribute, note: bool) -> Any:
        base = self.ref(e.value, note)
        k = base[0] if base else None
        if k == "req":
            if e.attr in ("query_params", "cookies"):
                key = "$query" if e.attr == "query_params" else "$cookie"
                if self.t:
                    self.t.loose.add(key)
                return ("val", key, "")
            return ("hdr",) if e.attr == "headers" else ("scope",) if e.attr == "scope" else None
        if k == "hdr" and e.attr == "raw":
            return ("copy",)
        if k == "val":
            return self.take(base, e.attr, e, True, note)
        return self.shared(e.attr) or (None if base else self.known(e))

    def shared(self, key: Any) -> Any:
        """app.state.graph / self.graph / a global: set to one graph in the whole project."""
        got = self.s.attrs.get(key, set()) - {None}
        return next(iter(got)) if len(got) == 1 else None

    def take(self, base: tuple, key: str, e: ast.AST, required: bool | None, note: bool) -> tuple:
        """One field of a request value."""
        got = ("val", base[1], f"{base[2]}.{key}" if base[2] else key)
        if note and self.t:
            r = self.t.read.setdefault(got[1:], {"required": required, "site": [self.rel, e.end_lineno]})
            r["required"] = r["required"] and required
            r.setdefault("given", set()).add(_given(e))
        return got

    def item(self, e: ast.AST, box: ast.AST, key: ast.AST, required: bool | None, note: bool) -> Any:
        base = self.ref(box, note)
        if base in (("hdr",), ("copy",)) or base and base[0] == "copy":
            if note:
                self.name_read(key, e, required)
            return None
        name = self.s.p.const(self.mod, key)
        if base and base[0] == "scope":
            return ("hdr",) if name == "headers" else None
        if base and base[0] == "val":
            if name:
                return self.take(base, name, e, required, note)
            return None if isinstance(key, ast.Constant) or not isinstance(key, ast.Slice) else base
        if note:
            self.ref(key, True)
        return None

    def name_read(self, key: ast.AST, e: ast.AST, required: bool | None) -> None:
        name = self.s.p.const(self.mod, key)
        if isinstance(_const(key), bytes):
            name = key.value.decode("latin-1")
        if name:
            self.t.header(name, required, [self.rel, key.lineno], "read", {"given": _given(e)})
        else:
            self.t.forward(self.rel, self.st, e.lineno, ast.unparse(key)[:80], True)

    def call(self, c: ast.Call, note: bool) -> Any:
        f, name = c.func, _name(c.func)
        base = self.ref(f.value, note) if isinstance(f, ast.Attribute) else None
        kind = base[0] if base else None
        args = [*c.args, *(k.value for k in c.keywords)]
        if kind in ("hdr", "copy", "val") and name in ("get", "getlist", "pop") and c.args:
            if note and len(args) > 1:
                self.ref(args[1], True)
            return self.item(c, f.value, c.args[0], None, note)
        if kind == "hdr" and name in ("items", "keys", "values", "mutablecopy", "copy"):
            return ("copy",)
        if kind == "copy":
            return base if name == "copy" else None
        if kind == "req" and name in ("json", "form"):
            if self.t:
                self.t.loose.add("$" + name)
            return ("val", "$" + name, "")
        if kind == "val" and name in STRING:
            if note:
                [self.ref(a, True) for a in args]
            return base if not (args and name in ("model_dump", "dict") and {"include", "exclude"} & set(_pairs(c))) else None
        if self.s.lib(self.mod, f, REQUEST) and args and (self.ref(args[0]) or [""])[0] in ("scope", "req"):
            return ("req",)
        if self.s.lib(self.mod, f, ("Headers",)) and any((self.ref(a) or [""])[0] in ("scope", "copy") for a in args):
            return ("hdr",)
        if name == "cast" and len(args) == 2:
            return self.ref(args[1], note)
        refs = [self.ref(a, note) for a in args]
        if isinstance(f, ast.Name) and name == "dict" and any(r and r[0] in ("hdr", "copy") for r in refs):
            return ("copy",)
        if self.t and name in STREAM:
            self.t.stream = True
        hit = self.target(c, base)
        if hit and id(hit[1]) in self.s.graph_of:
            return ("graph", self.s.graph_of[id(hit[1])])
        if hit and isinstance(hit[1], ast.ClassDef):
            sid = self.s.schemas.get((self.s.p.rel(hit[0]), hit[1].lineno))
            if sid:
                for k in c.keywords if note else ():
                    self.link(sid, k.arg, k.value, k.value.lineno if k.arg is None else k.lineno)
                return ("state", sid)
        if not note or not self.t:
            return ("inst", *hit) if hit and isinstance(hit[1], ast.ClassDef) else None
        if name in INVOKE and isinstance(f, ast.Attribute) and (kind == "graph" or "graph" in ast.unparse(f.value).lower()):
            self.invoke(base, refs[0] if refs else None)
            return None
        whole = [(a, r) for a, r in zip(args, refs) if r and r[0] in ("hdr", "copy")]
        before = len(self.t.forwards)
        ret, entered = self.follow(c, hit, base, refs)
        if not entered:  # a graph given to code outside the project: it runs there
            self.t.graphs += [r[1] for r in refs if r and r[0] == "graph"]
        if whole and name not in QUIET and (not entered or len(self.t.forwards) > before):
            del self.t.forwards[before:]
            for a, r in whole:
                self.copies.pop(r[1] if len(r) > 1 else id(a), None)
                self.t.forward(self.rel, self.st, a.lineno if a.lineno == self.st.lineno else c.lineno, f"{ast.unparse(f)[:60]}()")
        return ret

    def target(self, c: ast.Call, base: Any) -> tuple | None:
        """The project function or class a call goes to."""
        f = c.func
        if isinstance(f, ast.Name) and f.id in self.locals:
            return self.mod, self.locals[f.id]
        if isinstance(f, ast.Attribute):
            if base and base[0] == "inst":
                return Trace.method(self.t, base[1:], f.attr) if self.t else None  # type: ignore[arg-type]
            if _name(f.value) in ("self", "cls"):
                return _self_method(self.s.p, self.mod, self.fn, f.attr)
        hit = self.s.p.resolve(self.mod, f)
        return hit if hit and isinstance(hit[1], (*DEF, ast.ClassDef)) else None

    def follow(self, c: ast.Call, hit: tuple | None, base: Any, refs: list) -> tuple[Any, bool]:
        """Walk the called project function with what is known about its arguments."""
        t = self.t
        inst = ("inst", *hit) if hit and isinstance(hit[1], ast.ClassDef) else None
        if inst:
            hit = t.method(hit, "__init__")
        useful = any(r and r[0] != "inst" for r in refs)
        inner = bool(hit) and hit[1] in self.locals.values()  # defined in this very function: same depth
        stack = self.stack if inner else (*self.stack, self.fn)
        if not hit or hit[1] in (*self.seen, self.fn) or len(self.stack) >= DEPTH or t.left <= 0 or not (useful or inner or len(self.stack) < 2):
            return inst, False
        t.left -= 1
        a = hit[1].args
        names = [x.arg for x in a.posonlyargs + a.args]
        if inst or isinstance(c.func, ast.Attribute) and names[:1] in (["self"], ["cls"]):
            names = names[1:]
        env = dict(zip(names, refs[: len(c.args)]))
        env |= {k.arg: r for k, r in zip(c.keywords, refs[len(c.args):]) if k.arg}
        for n, x in [*zip(names, c.args), *((k.arg, k.value) for k in c.keywords)]:
            if env.get(n) is None and (p := self.parts(x)):
                env[n] = ("parts", tuple(sorted(p)))
        for x in a.posonlyargs + a.args + a.kwonlyargs:  # an argument typed as a project class
            if env.get(x.arg) is None and x.annotation is not None:
                env[x.arg] = t._typed(hit[0], x.annotation)
        env["self"] = inst or (base if base and base[0] == "inst" else self.env.get("self"))
        env = {k: v if not v or v[0] != "copy" else ("hdr",) for k, v in env.items() if v is not None}
        who, t.who = t.who, hit[1].name if t.kind == "handler" else t.who
        w = Walk(self.s, hit[0], hit[1], env, t, stack, (*self.seen, self.fn))
        if inner:
            w.env, w.locals = {**self.env, **w.env}, dict(self.locals)
        ret = w.run()
        t.who = who
        return inst or ret, True

    def invoke(self, base: Any, given: Any) -> None:
        t = self.t
        t.invokes = True
        gid = base[1] if base and base[0] == "graph" else None
        if base and base[0] == "graph":
            t.graphs.append(gid)
        sid = self.s.graph_schema.get(gid) if gid else None
        if sid and given and given[0] == "dict":
            for k, keys, site in given[1]:
                if k == "**":
                    t.links += [{"schema": sid, "spread": key[0], "site": site} for key in keys if not key[1]]
                else:
                    t.links += [{"schema": sid, "field": k, "key": key, "site": site} for key in [None, *keys]]
        elif sid and given and given[0] == "val" and not given[2]:  # graph.invoke(body.model_dump())
            t.links.append({"schema": sid, "spread": given[1], "site": [self.rel, self.st.lineno]})

    def link(self, sid: str, field: str | None, value: ast.AST | None, line: int) -> None:
        if not self.t or value is None:
            return
        if field is None:
            r = self.ref(value)
            if r and r[0] == "val" and not r[2]:
                self.t.links.append({"schema": sid, "spread": r[1], "site": [self.rel, line]})
            return
        self.t.links.append({"schema": sid, "field": field, "key": None, "site": [self.rel, line]})  # set by the API, from no request value
        for key in self.parts(value):
            self.t.links.append({"schema": sid, "field": field, "key": key, "site": [self.rel, line]})

    def parts(self, e: ast.AST | None) -> set[tuple]:
        """The request values that end up in ``e`` itself; through a call only when it surely keeps them."""
        if e is None:
            return set()
        r = self.ref(e)
        if r and r[0] == "val":
            return {r[1:]}
        if r and r[0] == "parts":
            return set(r[1])
        sub: list = []
        if isinstance(e, (ast.JoinedStr, ast.BoolOp)):
            sub = e.values
        elif isinstance(e, (ast.FormattedValue, ast.Await, ast.Starred, ast.NamedExpr)):
            sub = [e.value]
        elif isinstance(e, ast.BinOp):
            sub = [e.left, e.right]
        elif isinstance(e, (ast.List, ast.Tuple, ast.Set)):
            sub = e.elts
        elif isinstance(e, ast.Dict):
            sub = e.values
        elif isinstance(e, ast.IfExp):
            sub = [e.body, e.orelse]
        elif isinstance(e, (ast.ListComp, ast.GeneratorExp)) and len(e.generators) == 1:
            names = {n.id for n in ast.walk(e.generators[0].target) if isinstance(n, ast.Name)}
            sub = [e.generators[0].iter] if any(isinstance(n, ast.Name) and n.id in names for n in ast.walk(e.elt)) else []
        elif isinstance(e, ast.Call):
            nm = _name(e.func)
            if nm in SAME | TEXT | STRING or nm[:1].isupper():  # str(x), "".join(x), HumanMessage(x)
                sub = [*e.args, *(k.value for k in e.keywords), *([e.func.value] if isinstance(e.func, ast.Attribute) else [])]
        return set().union(*(self.parts(x) for x in sub)) if sub else set()


def _val(r: Any) -> bool:
    return bool(r) and r[0] in ("val", "parts")


def _same(a: Any, b: Any) -> bool:
    """message = body.message; message = message.strip()"""
    def keys(r: Any) -> set:
        return {r[1:]} if r and r[0] == "val" else set(r[1]) if r and r[0] == "parts" else set()

    return bool(keys(a)) and keys(a) == keys(b)


# ---------------------------------------------------------------------- FastAPI's own data (the project was imported)
JSON_TYPE = {"string": "str", "integer": "int", "number": "float", "boolean": "bool", "object": "dict", "null": "None"}


def _schema_type(s: dict) -> str:
    if "$ref" in s:
        return s["$ref"].split("/")[-1]
    for k in ("anyOf", "oneOf", "allOf"):
        if s.get(k):
            return " | ".join(dict.fromkeys(_schema_type(x) for x in s[k]))
    if "const" in s:
        return repr(s["const"])
    if s.get("enum"):
        return " | ".join(repr(x) for x in s["enum"][:8])
    if s.get("type") == "array":
        return f"list[{_schema_type(s.get('items') or {})}]"
    if s.get("format") in ("date-time", "date", "binary"):
        return {"date-time": "datetime", "date": "date", "binary": "UploadFile"}[s["format"]]
    if s.get("contentMediaType") == "application/octet-stream":
        return "UploadFile"
    return JSON_TYPE.get(s.get("type"), "Any")


def _schema_rows(s: dict, comps: dict, pre: str = "", seen: tuple = ()) -> list[dict]:
    """The fields of a JSON schema, nested models under ``parent.child`` like ``Source.flat``."""
    name = s.get("$ref", "").split("/")[-1]
    s = comps.get(name, s)
    out = []
    for k, v in (s.get("properties") or {}).items():
        row = {"name": pre + k, "type": _schema_type(v), "required": k in (s.get("required") or [])}
        if v.get("default") is not None:
            row["default"] = _shown(k, json.dumps(v["default"], ensure_ascii=False)[:80])
        if v.get("description"):
            row["description"] = redact.text(v["description"])
        out.append(row)
        inner = [x for x in (v.get("anyOf") or v.get("allOf") or [v]) if x.get("type") != "null"]
        if len(inner) == 1:
            many = inner[0].get("type") == "array"
            one = (inner[0].get("items") or {}) if many else inner[0]
            ref = one.get("$ref", "").split("/")[-1]
            if ref and ref not in (name, *seen) and len(seen) < 3:
                out += _schema_rows(one, comps, f"{pre}{k}{'[]' if many else ''}.", (*seen, name))
    return out


def _live_routes(routes: Any, pre: str = "", depth: int = 0) -> list[tuple[str, Any]]:
    """(full path, route) of every registered route. Older FastAPI copies an included router's routes into the app;
    newer ones keep the router itself with the prefix beside it."""
    out = []
    for r in routes if depth < 12 else ():
        sub = getattr(r, "original_router", None)
        if sub is not None:
            out += _live_routes(sub.routes, pre + (getattr(getattr(r, "include_context", None), "prefix", "") or ""), depth + 1)
        elif callable(getattr(r, "endpoint", None)):
            out.append((pre + r.path, r))
        elif getattr(getattr(r, "app", None), "routes", None) is not None:  # app.mount("/sub", other_app)
            out += _live_routes(r.app.routes, pre + (getattr(r, "path", "") or ""), depth + 1)
    return out


def live(modules: list, prefix_of: Any = None) -> tuple[dict, dict]:
    """({(file, function name): [(METHOD, path)]}, {(METHOD, path): (operation, schemas, security schemes)})."""
    fastapi = sys.modules.get("fastapi")
    paths: dict[tuple, list] = {}
    ops: dict[tuple, tuple] = {}
    if fastapi is None:
        return paths, ops
    found = {id(v): v for m in modules for v in list(vars(m).values()) if isinstance(v, (fastapi.FastAPI, fastapi.APIRouter))}
    apps = [v for v in found.values() if isinstance(v, fastapi.FastAPI)]

    def code(fn: Any) -> tuple | None:
        c = getattr(inspect.unwrap(fn), "__code__", None)
        return c and (os.path.realpath(c.co_filename), c.co_name)

    def read(app: Any, pre: str, only_ops: bool, strip: str = "") -> None:
        try:
            doc = app.openapi()
        except Exception as exc:  # a model that has no JSON schema, ...: the source has to do
            print(f"lgs: openapi() failed ({type(exc).__name__}); request values come from the source", file=sys.stderr)
            doc = {}
        comp = doc.get("components") or {}
        for path, item in (doc.get("paths") or {}).items():
            for verb, op in item.items():
                if verb in VERBS:
                    ops[(verb.upper(), pre + path.removeprefix(strip))] = (op, comp.get("schemas") or {}, comp.get("securitySchemes") or {}, doc.get("security"))
        for r in app.routes:
            sub = getattr(r, "app", None)
            if isinstance(sub, fastapi.FastAPI):
                read(sub, pre + r.path, only_ops)

    mounted = {id(getattr(r, "app", None)) for a in apps for r in a.routes}
    for app in apps:
        if id(app) in mounted:
            continue
        for path, r in _live_routes(app.routes):
            key = code(r.endpoint)
            for m in sorted((getattr(r, "methods", None) or {"WEBSOCKET"}) - {"HEAD"}) if key else ():
                if (m, path) not in paths.setdefault(key, []):
                    paths[key].append((m, path))
        read(app, "", False)
    # a router whose app was not imported: FastAPI still describes it, its place comes from the source
    lone = [v for v in found.values() if not isinstance(v, fastapi.FastAPI) and any(code(r.endpoint) not in paths for _, r in _live_routes(v.routes))]
    for i, router in enumerate(lone):
        app = fastapi.FastAPI()
        try:
            app.include_router(router, prefix=f"/lgs{i}")
        except Exception:
            continue
        here = dict(ops)
        read(app, "", True, f"/lgs{i}")
        new = {k: v for k, v in ops.items() if k not in here}
        ops.clear()
        ops.update(here)
        for path, r in _live_routes(router.routes):
            for m in getattr(r, "methods", None) or ():
                if (m, path) in new and code(r.endpoint):
                    ops[(code(r.endpoint), m)] = new[(m, path)]
    return paths, ops


def overlay(req: dict, found: tuple) -> None:
    """FastAPI's answer over the source's: exact names, types and what is required; the source keeps where it is
    written, which state field it feeds, and the default's text (the running value may come from the environment)."""
    op, comps, schemes, everywhere = found
    norm = lambda s: re.sub(r"[_\-]", "", s).lower()  # noqa: E731
    old = req["values"]

    def merged(row: dict, where: str) -> dict:
        was = next((v for v in old if v["in"] == where and v["name"] == row["name"]), None) or next(
            (v for v in old if v["in"] == where and norm(v["name"]) == norm(row["name"])), None)  # fmt: skip
        if not was:
            return {**row, "in": where, "state": [], "read": False, "site": None}
        keep = {k: was[k] for k in ("type", "default", "description") if was.get(k)}
        if was.get("empty"):
            row = {k: v for k, v in row.items() if k != "default"}
        return {**was, **row, **keep}

    rows = []
    for x in op.get("parameters") or []:
        s = x.get("schema") or {}
        row = {"name": x["name"], "type": _schema_type(s), "required": bool(x.get("required"))}
        if s.get("default") is not None:
            row["default"] = _shown(x["name"], json.dumps(s["default"], ensure_ascii=False)[:80])
        if x.get("description"):
            row["description"] = redact.text(x["description"])
        if x["in"] != "header":
            rows.append(merged(row, x["in"]))
            continue
        h = next((h for h in req["headers"] if h["name"].lower() == x["name"].lower()), None)
        if h is None:
            req["headers"].append({**row, "name": _header(x["name"]), "via": "declared", "where": "", "by": "", "site": None})
        else:
            h["required"] = row["required"]
            for k in ("type", "description"):
                if row.get(k) and not h.get(k):
                    h[k] = row[k]
    content = (op.get("requestBody") or {}).get("content") or {}
    kind = next(iter(content), "")
    body = (content.get(kind) or {}).get("schema") or {}
    where = "form" if "form" in kind else "body"
    if content:
        many = body.get("type") == "array"
        got = _schema_rows((body.get("items") or {}) if many else body, comps)
        if got:
            rows += [merged(r, where) for r in got]
        else:
            rows += [v for v in old if v["in"] in ("body", "form")]
        ref = _schema_type(body)
        if req["model"] is None and "$ref" in body and not ref.startswith("Body_"):
            req["model"] = {"name": ref, "file": None, "line": None, "many": False}
        if where == "form":
            req["form"] = "multipart" if "multipart" in kind else "form"
    rows += [v for v in old if v.get("by_name") and v not in rows]
    req["values"] = rows
    for need in op.get("security") or everywhere or []:
        for name in need:
            s = schemes.get(name) or {}
            kinds = {"http": s.get("scheme", "bearer").lower(), "apiKey": "apikey", "oauth2": "oauth2", "openIdConnect": "openid"}
            a = {"scheme": kinds.get(s.get("type"), "bearer"), "in": s.get("in", "header"), "name": s.get("name", "Authorization"), "required": True, "site": None}
            if not any((x["scheme"], x["name"] or a["name"]) == (a["scheme"], a["name"]) for x in req["auth"]):
                req["auth"].append(a)
    for x in req["auth"]:
        x["name"] = x["name"] or next((s.get("name") for s in schemes.values() if s.get("in") == x["in"]), None)
    req["source"] = "openapi"


# ---------------------------------------------------------------------- the example and the list
def curl(method: str, path: str, req: dict) -> str | None:
    """A request to copy. Only what the code requires; every value is a shell variable or a ``<name>`` to fill in."""
    if method == "WEBSOCKET":
        return None
    var = lambda s: "$" + re.sub(r"\W+", "_", s).strip("_").upper()  # noqa: E731
    vals = [v for v in req["values"] if v["required"]]
    url = re.sub(r"\{(\w+)[^}]*\}", lambda m: "${" + m.group(1).upper() + "}", path)
    query = [f"{v['name']}={var(v['name'])}" for v in vals if v["in"] == "query"]
    out, cookies = [], [f"{v['name']}={var(v['name'])}" for v in vals if v["in"] == "cookie"]
    sent = set()
    for a in req["auth"]:
        if not a["required"] and len(req["auth"]) > 1 or a["name"] is None:
            continue
        if a["in"] == "query":
            query.append(f"{a['name']}=$TOKEN")
        elif a["in"] == "cookie":
            cookies.append(f"{a['name']}=$TOKEN")
        elif a["name"].lower() not in sent:
            sent.add(a["name"].lower())
            out.append('-u "$USER:$PASSWORD"' if a["scheme"] == "basic" else f'-H "{a["name"]}: $TOKEN"' if a["scheme"] == "apikey" else f'-H "{a["name"]}: Bearer $TOKEN"')  # fmt: skip
    out += [f'-H "{h["name"]}: {var(h["name"])}"' for h in req["headers"] if h["required"] and h["name"].lower() not in sent]
    if cookies:
        out.append(f'-b "{"; ".join(cookies)}"')
    if req.get("form"):
        flag = "-F" if req["form"] == "multipart" else "--data-urlencode"
        out += [f'{flag} "{v["name"]}={"@" if "UploadFile" in (v["type"] or "") or (v["type"] or "").startswith("bytes") else ""}{var(v["name"])}"' for v in vals if v["in"] == "form"]  # fmt: skip
    elif any(v["in"] == "body" for v in req["values"]):
        out.append('-H "Content-Type: application/json"')
        body = json.dumps(_example([v for v in req["values"] if v["in"] == "body"], req.get("model")), ensure_ascii=False)
        out.append("-d '" + body.replace("'", "'\\''") + "'")
    head = "curl" + (" -N" if req["stream"] else "") + (f" -X {method}" if method != "GET" else "")
    return " \\\n  ".join([f'{head} "$BASE_URL{url}{"?" + "&".join(query) if query else ""}"', *out])


def _example(rows: list[dict], model: dict | None) -> Any:
    whole = next((r for r in rows if r.get("whole")), None)
    if whole:
        return _sample(whole["type"], whole["name"])
    use = [r for r in rows if r["required"]] or [r for r in rows if "." not in r["name"]]
    names = {r["name"] for r in use}
    out: dict = {}
    for r in use:
        steps = r["name"].split(".")
        # a required field of an optional parent stays out with its parent
        if any(".".join(steps[:i]).removesuffix("[]") not in names for i in range(1, len(steps))):
            continue
        at: Any = out
        for s in steps[:-1]:
            nxt = at.get(s.removesuffix("[]"))
            if s.endswith("[]"):
                if not isinstance(nxt, list) or not nxt:
                    nxt = at[s[:-2]] = [{}]
                nxt = nxt[0]
            elif not isinstance(nxt, dict):
                nxt = at[s] = {}
            at = nxt
        at[steps[-1]] = _sample(r["type"], steps[-1])
    return [out] if model and model.get("many") else out


def _given(e: ast.AST) -> str | None:
    """The ``"ko"`` of ``data.get("lang", "ko")``, as code."""
    d = e.args[1] if isinstance(e, ast.Call) and len(e.args) > 1 else None
    if not isinstance(d, ast.Constant) or d.value is None:
        return None
    return json.dumps(d.value, ensure_ascii=False) if isinstance(d.value, str) else repr(d.value)


def _sample(kind: str | None, name: str) -> Any:
    t = (kind or "").replace("Optional[", "").split("|")[0].strip().split("[")[0]
    return {"int": 0, "float": 0.0, "bool": False, "dict": {}, "Dict": {}, "list": [], "List": [], "Any": None}.get(t, f"<{name}>")


def build(root: str, exclude: tuple[str, ...], graphs: list[dict], schemas: dict, found: list[dict] | None = None,
          modules: list | None = None, p: Project | None = None) -> list[dict]:  # fmt: skip
    """The map's entry points. ``found``: the routes the live analysis already listed (with the calls it followed)."""
    out = found or []
    p = p or Project(root, exclude)
    if not any(v[0].split(".")[0] == "fastapi" for m in p.trees for v in p._imports(m).values()):
        return out
    s = Source(p, schemas, graphs)
    paths, ops = live(modules) if modules else ({}, {})
    roots = [g["id"] for g in graphs if not g.get("parent") and g.get("kind") != "orphan"]
    by_fn: dict[int, list[dict]] = {}
    for r in s.routes:
        by_fn.setdefault(id(r["fn"]), []).append(r)
    for rs in by_fn.values():
        fn, rel = rs[0]["fn"], p.rel(rs[0]["mod"])
        code = (os.path.realpath(p.files[rs[0]["mod"]]), fn.name)
        named: list[tuple[str, str, bool]] = []
        for r in rs:
            for w in s.paths(r["o"]):
                known = w["known"] and r["path"][1] and w["app"]
                named += [(m, w["prefix"] + r["path"][0], known) for m in r["methods"]]
        if paths.get(code):  # what FastAPI registered wins over what the source looks like
            named = [(m, path, True) for m, path in paths[code]]
        named = list(dict.fromkeys(named))
        req = s.request(rs)
        op = next((ops[k] for m, path, _ in named for k in ((m, path), (code, m)) if k in ops), None)
        if op:
            overlay(req, op)
        req["path_known"] = named[0][2]
        req["app"] = s.served(rs)
        req["curl"] = curl(named[0][0], named[0][1], req)
        ep = next((e for e in out if e["file"] == rel and e["function"] == fn.name and e["line"] == fn.lineno), None)
        if ep is None:
            ep = {"function": fn.name, "file": rel, "line": fn.lineno, "doc": (ast.get_docstring(fn) or "").split("\n\n")[0],
                  "invokes_graph": False, "graph_calls": [], "state_inputs": [], "input_sites": {}, "events": []}  # fmt: skip
            out.append(ep)
        ep["routes"] = [f"{m} {path}" for m, path, _ in named]
        gids = [*req.pop("graphs"), *(e["extra"].get("graph") for e in ep["events"] if e["kind"] == "subgraph")]
        ep["graphs"] = list(dict.fromkeys(g for g in gids if g))
        ep["invokes_graph"] = bool(req.pop("invokes") or ep["invokes_graph"] or gids)
        if ep["invokes_graph"] and not gids and len(roots) == 1:
            ep["graphs"] = roots  # one graph in the project: there is nothing else it could run
        sites: dict[str, list] = {k: [list(x) for x in v] for k, v in (ep.get("input_sites") or {}).items()}
        by_id = {g["id"]: g for g in graphs}
        main = next((by_id[g].get("state_schema") for g in ep["graphs"]), None)
        for v in req["values"]:  # a value can fill several schemas: the ones of the graph this route runs come first
            v["state"].sort(key=lambda x: x["schema"] != main)
        for sid, name, site in req.pop("sets") + [(x["schema"], x["field"], at) for v in req["values"] for x in v["state"] for at in x["sites"]]:
            if sid == main and site not in sites.setdefault(name, []):
                sites[name].append(site)
        sites = {k: v for k, v in sites.items() if v}
        ep["input_sites"], ep["state_inputs"] = sites, sorted(sites)
        ep["request"] = req
    return sorted(out, key=lambda e: (not e["invokes_graph"], e["file"], e["line"]))


def request_md(ep: dict) -> list[str]:
    """One route's request as text lines (the MCP tool)."""
    q = ep.get("request")
    if not q:
        return []
    at = lambda x: f" ({x['site'][0]}:{x['site'][1]})" if x.get("site") else ""  # noqa: E731
    from langgraph_swagger.terms import need

    look = lambda x: f"; validator code looks at it: `{x['check']['code']}`{at(x['check'])}" if x.get("check") else ""  # noqa: E731
    out = []
    if not q["path_known"]:
        out.append("  - path: part of it is not in the code (`<...>`) or no app includes this router")
    if q["stream"]:
        out.append("  - response: streaming")
    out += [f"  - token ({a['scheme']}) in {a['in']} `{a['name'] or '?'}`, {need(a)}{at(a)}" for a in q["auth"]]
    for h in q["headers"]:
        how = "declared" if h["via"] == "declared" else f"read by {h['where']} `{h['by']}`"
        out.append(f"  - header `{h['name']}`: {need(h)}, {how}{at(h)}" + (f": {h['description']}" if h.get("description") else ""))
    for f in q["forwards"]:
        out.append(f"  - more headers may be needed, their names are not in the code: `{f['code']}`{at(f)}" + (f"; comment: \"{f['comment']}\"" if f["comment"] else ""))  # fmt: skip
    for v in q["values"]:
        to = ", ".join(dict.fromkeys(x["field"] for x in v["state"]))
        out.append(f"  - {v['in']} `{v['name']}`: {v['type'] or 'type unknown'}, {need(v)}" + (f", goes into state `{to}`" if to else "") + at(v) + look(v) + (f": {v['description']}" if v.get("description") else ""))  # fmt: skip
    if q["source"] == "code":
        out.append("  - read from the source only (FastAPI's own description was not available)")
    return out + (["", "```sh", q["curl"], "```", ""] if q.get("curl") else [])


def _demo() -> None:
    """Self-check on a small project: read from the source alone and, when FastAPI is installed, imported too."""
    import importlib
    import tempfile

    files = {
        "lgs_api_state.py": '''
            from typing import TypedDict
            from langgraph.graph import StateGraph
            class State(TypedDict):
                question: str
                city: str
                note: str
            def create_graph():
                g = StateGraph(State)
                g.add_node("a", print)
                g.set_entry_point("a")
                return g.compile()
            ''',
        "lgs_api_auth.py": '''
            from fastapi import Depends, Request as Req, Security
            from fastapi.security import APIKeyHeader, HTTPBearer
            class Bearer(HTTPBearer):
                def __init__(self): super().__init__(auto_error=False)
            key = APIKeyHeader(name="X-Service-Key")
            USER = "x-user"
            def who(r: Req, k: str = Security(key), b=Depends(Bearer())):
                return r.headers[USER], r.headers.get("x-region")
            ''',
        "lgs_api_app.py": '''
            from typing import Annotated, Optional
            from fastapi import APIRouter, Body, Depends, FastAPI, Header, Request, WebSocket
            from pydantic import BaseModel, Field
            from lgs_api_auth import who
            from lgs_api_state import State, create_graph
            class Place(BaseModel):
                city: str
            class Ask(BaseModel):
                question: str = Field(description="What to ask")
                place: Place
                top_k: int = Field(5, alias="topK")
                api_key: str = "hunter2222"
                hint: Optional[str] = None
            User = Annotated[str, Depends(who)]
            one, two = APIRouter(prefix="/bot"), APIRouter()
            bot = APIRouter(prefix="/bot")
            @bot.post("/ask")
            async def ask(body: Ask, req: Request, user: User, x_client_id: Annotated[str, Header()], note: str = ""):
                """Ask one question."""
                q = body.question.strip()
                state = {"question": q, "city": f"{body.place.city}!", "note": rewrite(body.hint)}
                # The gateway's headers go on as they are
                send(dict(req.headers))
                return await req.app.state.flow.ainvoke(state)
            def rewrite(text):
                return PLUGIN.run(text)
            def send(h):
                CLIENT.headers.update(h)
            @bot.post("/raw")
            async def raw(payload: dict, http: Request):
                return create_graph().invoke(State(question=payload["q"], note=http.headers.get(PLUGIN.name)))
            @bot.websocket("/ws")
            async def ws(sock: WebSocket):
                sock.headers.get("x-lang")
            CLIENT = PLUGIN = None
            v1 = APIRouter()
            for r in (bot,):
                v1.include_router(r, prefix="/v1")
            def setup(target):
                target.include_router(v1, prefix="/api")
                target.state.flow = create_graph()
            app = FastAPI()
            setup(app)
            @app.middleware("http")
            async def trace(request, call_next):
                out = {}
                propagate.inject(out)
                request.headers.get("x-request-id")
                return await call_next(request)
            sub = FastAPI()
            @sub.get("/items/{item_id}")
            def item(item_id: int, limit: int = 10): ...
            app.mount("/sub", sub)
            ''',
    }
    import textwrap

    with tempfile.TemporaryDirectory() as d:
        d = os.path.realpath(d)
        for name, text in files.items():
            with open(os.path.join(d, name), "w", encoding="utf-8") as fh:
                fh.write(textwrap.dedent(text))
        graphs = [{"id": "main", "kind": "main", "state_schema": "S", "built_at": {"file": "lgs_api_state.py", "line": 9}}]
        schemas = {"S": {"file": "lgs_api_state.py", "line": 4, "fields": [{"name": n} for n in ("question", "city", "note")]}}
        ways: list = [None]
        try:
            import fastapi  # noqa: F401

            sys.path.insert(0, d)
            ways.append([importlib.import_module("lgs_api_app"), importlib.import_module("lgs_api_auth")])
        except ImportError:
            print("(FastAPI is not installed: source only)")
        for mods in ways:
            eps = {e["function"]: e for e in build(d, (), graphs, schemas, modules=mods)}
            e, q = eps["ask"], eps["ask"]["request"]
            assert e["routes"] == ["POST /api/v1/bot/ask"] and q["path_known"] and e["graphs"] == ["main"], e["routes"]
            assert q["source"] == ("openapi" if mods else "code")
            assert q["app"] == {"module": "lgs_api_app", "name": "app", "factory": False}, q["app"]
            assert [(a["scheme"], a["name"], a["required"]) for a in q["auth"]] == [("apikey", "X-Service-Key", True), ("bearer", "Authorization", False)], q["auth"]
            h = {x["name"]: (x["required"], x["via"], x["where"]) for x in q["headers"]}
            assert h == {"X-Client-Id": (True, "declared", "handler"), "X-User": (True, "read", "dependency"), "X-Region": (None, "read", "dependency"),
                         "X-Request-Id": (None, "read", "middleware")}, h  # fmt: skip
            assert [(f["to"], f["comment"]) for f in q["forwards"]] == [("send()", "The gateway's headers go on as they are")], q["forwards"]
            v = {x["name"]: (x["in"], x["required"], x.get("default"), [s["field"] for s in x["state"]]) for x in q["values"]}
            assert v == {"question": ("body", True, None, ["question"]), "place": ("body", True, None, []), "place.city": ("body", True, None, ["city"]),
                         "topK": ("body", False, "5", []), "api_key": ("body", False, redact.MASK, []), "hint": ("body", False, None, []),
                         "note": ("query", False, '""', [])}, v  # fmt: skip
            assert q["curl"].endswith("""-d '{"question": "<question>", "place": {"city": "<city>"}}'""") and "Bearer" not in q["curl"], q["curl"]
            raw = eps["raw"]["request"]
            assert [(x["name"], x["type"], x["required"], x["state"][0]["field"]) for x in raw["values"]] == [("q", None, True, "question")], raw["values"]
            assert [f.get("by_name") for f in raw["forwards"]] == [True] and eps["raw"]["graphs"] == ["main"], raw
            assert eps["ws"]["routes"] == ["WEBSOCKET /api/v1/bot/ws"] and eps["ws"]["request"]["curl"] is None
            assert [x["name"] for x in eps["ws"]["request"]["headers"]] == ["X-Lang"]
            assert eps["item"]["routes"] == ["GET /sub/items/{item_id}"] and "${ITEM_ID}" in eps["item"]["request"]["curl"]
            assert "hunter" not in json.dumps(list(eps.values())) and request_md(e)
        sys.path[:] = [x for x in sys.path if x != d]


if __name__ == "__main__":  # self-check: python -m langgraph_swagger.api_request
    _demo()
    print("ok")
