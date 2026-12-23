"""What a node does with each state field it receives: ``node["uses"]``.

A second pass over the finished map, so the live and the static analysis give the same answer. For every
``read_sites`` line it finds the expression that reads the field and follows the value a few steps:

* a test (``if`` / ``while`` / ``match`` / a ternary that does more than supply a default) -> ``"if"``
* an argument of a call the map already lists (LLM, tool, HTTP, ...) -> that call's kind

The value is followed through local variables, text building and project functions it is passed to. It stops where
the source no longer shows the same value (another function's result, one key of a dict it was put in), so a field
without an entry means "not proven", never "not used". Whether a field is required cannot be read from the code.
"""

from __future__ import annotations

import ast
import re

from langgraph_swagger import codeview
from langgraph_swagger.static import Project

FN = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
KINDS = ("llm", "decision", "embedding", "tool", "http", "subgraph", "interrupt")
HTTP = {"get", "post", "put", "patch", "delete", "head", "options", "request", "send", "stream"}
ADDERS = {"append", "extend", "insert", "add", "update"}
SAME = {"str", "int", "float", "bool", "len", "list", "tuple", "set", "sorted", "reversed", "cast", "copy", "deepcopy"}
TEXT = {"join", "format", "dumps", "dedent", "repr", "format_messages", "format_prompt", "model_dump_json"}
MESSAGE = re.compile(r"^[A-Z]\w*Message$|^dict$")
STEPS, HOPS = 6, 3  # variables followed in a row, project functions entered in a row
WHOLE, BLEND, INSIDE = 0, 1, 2  # the value itself; text it is part of; one item of a list / dict / message


def _link(tree: ast.AST) -> None:
    for p in ast.walk(tree):
        for name, val in ast.iter_fields(p):
            for c in val if isinstance(val, list) else [val]:
                if isinstance(c, ast.AST) and not isinstance(c, (ast.expr_context, ast.operator)):
                    c.up, c.slot = p, name  # type: ignore[attr-defined]


def _ups(n: ast.AST):
    while (n := getattr(n, "up", None)) is not None:
        yield n


def _fn(n: ast.AST) -> ast.AST | None:
    return next((p for p in _ups(n) if isinstance(p, FN)), None)


def _name(call: ast.Call) -> str:
    return getattr(call.func, "attr", None) or getattr(call.func, "id", "")


def _params(fn: ast.AST) -> list[str]:
    a = fn.args
    return [x.arg for x in a.posonlyargs + a.args + a.kwonlyargs]


def _line(n: ast.AST) -> int:
    """The line that shows the name: a chained ``state\\n.x`` starts above it."""
    if isinstance(n, ast.Subscript):
        return n.slice.lineno
    if isinstance(n, ast.Call):
        return n.args[-1 if _name(n) == "get" and len(n.args) == 1 else 0 if _name(n) == "get" else 1].lineno
    return n.end_lineno if isinstance(n, ast.Attribute) else n.lineno


def _start(n: ast.AST) -> tuple:
    return n.lineno, n.col_offset


def _end(n: ast.AST) -> tuple:
    return n.end_lineno, n.end_col_offset


class Tracer:
    def __init__(self, root: str, exclude: tuple[str, ...] = (), p: Project | None = None) -> None:
        self.p = p or Project(root, exclude)
        self.mods = {self.p.rel(m): m for m in self.p.files}
        self._reads: dict[str, dict] = {}
        self._names: dict[int, tuple] = {}
        self._calls: dict[int, dict] = {}
        self._code: dict[str, list] = {}

    # ---- where a field is read
    def reads(self, mod: str) -> dict:
        """(line, field) -> the expressions that read it (``state.x``, ``state["x"]``, ``.get("x")``, ``getattr``)."""
        if mod in self._reads:
            return self._reads[mod]
        tree, out = self.p.trees[mod], {}
        _link(tree)
        for n in ast.walk(tree):
            key, base, at = None, None, ()
            if isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Load):
                key, base, at = n.attr, n.value, (n.lineno,)
            elif isinstance(n, ast.Subscript) and isinstance(n.ctx, ast.Load) and not isinstance(n.slice, ast.Slice):
                key, base, at = self.p.const(mod, n.slice), n.value, (n.lineno,)
            elif isinstance(n, ast.Call) and len(n.args) > 0:
                nm = _name(n)
                arg = n.args[0] if nm == "get" and isinstance(n.func, ast.Attribute) else n.args[1] if nm in ("getattr", "hasattr") and len(n.args) > 1 else None  # fmt: skip
                if arg is not None:
                    key, base, at = self.p.const(mod, arg), n.func.value if nm == "get" else n.args[0], {n.lineno, arg.lineno}
            if key and base is not None:
                fns = [p for p in _ups(n) if isinstance(p, FN)]
                param = isinstance(base, ast.Name) and any(base.id in _params(f) for f in fns)
                for ln in at:
                    out.setdefault((ln, key), []).append((param, n))
        # `msg.status == state.status` on one line: the parameter is the state
        self._reads[mod] = {k: [n for p, n in v if p] or [n for _, n in v] for k, v in out.items()}
        return self._reads[mod]

    def names(self, fn: ast.AST) -> tuple[dict, dict]:
        """name -> loads, name -> [(binding, where it ends)] in ``fn``."""
        if id(fn) not in self._names:
            loads: dict[str, list] = {}
            stores: dict[str, list] = {}
            for n in ast.walk(fn):
                if isinstance(n, ast.Name):
                    if isinstance(n.ctx, ast.Load):
                        loads.setdefault(n.id, []).append(n)
                    else:
                        by = next(p for p in _ups(n) if isinstance(p, (ast.stmt, ast.comprehension, ast.NamedExpr)))
                        if not isinstance(by, ast.AugAssign):
                            stores.setdefault(n.id, []).append(by)
            self._names[id(fn)] = loads, stores
        return self._names[id(fn)]

    def calls(self, fn: ast.AST) -> dict[str, list]:
        """callee name -> calls in ``fn``."""
        if id(fn) not in self._calls:
            got = self._calls[id(fn)] = {}
            for c in ast.walk(fn):
                if isinstance(c, ast.Call):
                    got.setdefault(_name(c), []).append(c)
        return self._calls[id(fn)]

    def later(self, name: str, fn: ast.AST, by: ast.AST | None) -> list:
        """Loads of ``name`` that can still hold what ``by`` (None: the call's argument) put there."""
        loads, stores = self.names(fn)
        after = _end(by.iter if isinstance(by, (ast.For, ast.AsyncFor)) else by) if by is not None else (0, 0)
        out = []
        for n in loads.get(name, ()):
            if _start(n) < after:
                continue
            chain = list(_ups(n))
            inner = chain[: chain.index(fn)]
            if any(isinstance(f, FN) and name in _params(f) for f in inner):
                continue  # a nested function's own argument
            under = {(id(c.up), c.slot) for c in [n, *inner]}
            if by is not None and any(isinstance(p, ast.If) and (id(p), "orelse" if c.slot == "body" else "body") in under
                                      for c, p in zip([by, *_ups(by)], _ups(by))):  # fmt: skip
                continue  # the other branch
            gone = False
            for s in stores.get(name, ()):
                if s is by:
                    continue
                if isinstance(s, ast.comprehension):
                    gone = s.up in inner
                elif isinstance(s, (ast.For, ast.AsyncFor)):
                    gone = _start(s) >= after and (id(s), "body") in under
                elif not isinstance(s, ast.NamedExpr):
                    gone = _start(s) >= after and _end(s) <= _start(n) and (id(s.up), s.slot) in under
                if gone:
                    break
            if not gone:
                out.append(n)
        return out

    # ---- where the value goes
    def node(self, n: dict) -> dict:
        func = n.get("func") or {}
        self.events: dict[tuple, list] = {}
        for e in n.get("events") or []:
            if e["kind"] in KINDS and e.get("file"):
                last = re.split(r"[ (]", e["label"])[0].split(".")[-1].lower()
                self.events.setdefault((e["file"], e["line"]), []).append((e["kind"], {last, str(e["extra"].get("method") or "").lower()}))
        out = {}
        found = {}
        for field, sites in (n.get("read_sites") or {}).items():
            at = [s if isinstance(s, (list, tuple)) else (func.get("file"), s) for s in sites]
            found[field] = [(m, x) for f, ln in at if (m := self.mods.get(f)) for x in self.reads(m).get((ln, field), ())]
        reached = {(m, f) for v in found.values() for m, x in v if (f := _fn(x))}
        for field, exprs in found.items():
            self.hits: dict[tuple, None] = {}
            for mod, x in exprs:
                self.seen: set = set()
                part, fn = self.flow(mod, x, None, WHOLE, STEPS, HOPS), _fn(x)
                for _ in range(HOPS):  # a helper read it from the state and returned it: go on where it was called
                    if part is None:
                        break
                    back = [(m, c) for m, f in reached for c in self.calls(f).get(getattr(fn, "name", None), ())
                            if (t := self.callee(m, c)) and t[1] is fn]  # fmt: skip
                    got = [(self.flow(m, c, (mod, x), part, STEPS, HOPS), _fn(c)) for m, c in back]
                    part, fn = next((g for g in got if g[0] is not None), (None, None))
            rows = []
            for mod, at, kind in self.hits:
                file, line = self.p.rel(mod), _line(at)
                f, own = _fn(at), False
                for p in [f, *_ups(f)] if f is not None else ():
                    own = own or file == func.get("file") and isinstance(p, FN) and func.get("line") in (
                        p.lineno, *(d.lineno for d in getattr(p, "decorator_list", ())))  # fmt: skip
                rows.append([not own, file, line, kind, "" if own else getattr(f, "name", "lambda")])
            if rows:
                # one row a line; a line that decides and feeds a call keeps the call apart
                rows = sorted({tuple(r) for r in rows}, key=lambda r: (r[0], r[1] != func.get("file"), r[1], r[2], r[3] != "if"))
                out[field] = [[f, ln, k, fn, self.code(f, ln)] for _, f, ln, k, fn in rows]
        return out

    def code(self, file: str, line: int) -> str:
        """The line as the Code view shows it (masked over the whole file, not line by line)."""
        if file not in self._code:
            self._code[file] = codeview.plain(self.p.root, file).split("\n")
        lines = self._code[file]
        return lines[line - 1].strip()[:200] if line <= len(lines) else ""

    def event(self, mod: str, call: ast.Call) -> str | None:
        name = _name(call).lower()
        for kind, names in self.events.get((self.p.rel(mod), call.lineno), ()):
            if name in names or (kind == "http" and name in HTTP):
                return kind
        return None

    def flow(self, mod: str, n: ast.AST, mark: tuple | None, part: int, steps: int, hops: int) -> int | None:
        """Follow the value of expression ``n``; records hits (``mark``: the (module, expression) to show for a call
        when the value reaches it through text or a list built earlier). Returns how it is held when its function returns it."""
        if (id(n), part) in self.seen:
            return None
        self.seen.add((id(n), part))
        # 1. inside a call the map lists, or a test: that is its use
        c = n
        for p in _ups(n):
            if isinstance(p, ast.Call) and c is not p.func and (kind := self.event(mod, p)):
                self.hits[(*(mark or (mod, n)), kind)] = None
                return None
            if isinstance(p, (ast.If, ast.While, ast.Match, ast.IfExp)) and part == WHOLE and c.slot in ("test", "subject"):
                if isinstance(p, ast.IfExp) and any(ast.dump(x) == ast.dump(n) for b in (p.body, p.orelse) for x in ast.walk(b)):
                    return None  # `x if x else ""` only supplies a default
                if hops == HOPS or not self.guard(n):
                    self.hits[(*(mark if mark and isinstance(n, ast.Call) else (mod, n)), "if")] = None
                return None
            if isinstance(p, (ast.stmt, ast.Lambda)):
                break
            c = p
        # 2. otherwise climb while the expression around it still carries the value
        c = n
        for p in _ups(n):
            if isinstance(p, ast.Call):
                if c is p.func:
                    if part == INSIDE:
                        return None
                    c = p
                    continue
                name, f = _name(p), p.func
                if name in ADDERS and isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and _fn(p):
                    return self.bind(mod, [f.value.id], _fn(p), p, mark or (mod, n), INSIDE, steps, hops)
                if name in TEXT:
                    part = BLEND
                elif MESSAGE.match(name):
                    part = INSIDE
                elif name not in SAME:
                    got = self.enter(mod, p, c, mark or (None if c is n else (mod, n)), part, steps, hops)
                    if got is None:
                        return None
                    part, mark = max(part, got) if got != WHOLE else part, mark or (mod, n)
            elif isinstance(p, (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.NamedExpr)):
                fn = _fn(p)
                got = None
                for t, whole in self.targets(p, c):
                    if fn is None:
                        break
                    keep = part if whole else INSIDE
                    r = self.bind(mod, t, fn, p, mark or (None if c is n and whole else (mod, n)), keep, steps, hops)
                    got = r if got is None else got if r is None else max(got, r)
                if not isinstance(p, ast.NamedExpr):
                    return got
            elif isinstance(p, (ast.For, ast.AsyncFor)):
                if c is not p.iter or part != WHOLE or _fn(p) is None:
                    return None
                names = [x.id for x in ast.walk(p.target) if isinstance(x, ast.Name)]
                return self.bind(mod, names, _fn(p), p, mark, part, steps, hops)
            elif isinstance(p, ast.comprehension):
                names = {x.id for x in ast.walk(p.target) if isinstance(x, ast.Name)}
                elt = [getattr(p.up, k) for k in ("elt", "key", "value") if hasattr(p.up, k)]
                if c is not p.iter or part != WHOLE or not any(isinstance(x, ast.Name) and x.id in names for e in elt for x in ast.walk(e)):
                    return None
            elif isinstance(p, ast.Return) or (isinstance(p, ast.Lambda) and c is p.body):
                return part
            elif isinstance(p, (ast.List, ast.Tuple, ast.Set, ast.Dict)):
                part = INSIDE
            elif isinstance(p, (ast.JoinedStr, ast.FormattedValue)):
                part = BLEND
            elif isinstance(p, (ast.Attribute, ast.Subscript)):
                if part == INSIDE or c is not p.value:
                    return None
            elif isinstance(p, ast.IfExp):
                if c is p.test:
                    return None
            elif not isinstance(p, (ast.BinOp, ast.BoolOp, ast.UnaryOp, ast.Compare, ast.Starred, ast.Await, ast.keyword,
                                    ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):  # fmt: skip
                return None
            c = p
        return None

    @staticmethod
    def guard(n: ast.AST) -> bool:
        """``isinstance(x, ...)`` / ``x is None``: a helper checking its argument decides nothing about the field."""
        p = n.up
        return isinstance(p, ast.Call) and _name(p) == "isinstance" or (
            isinstance(p, ast.Compare) and isinstance(p.ops[0], (ast.Is, ast.IsNot)))  # fmt: skip

    def targets(self, st: ast.AST, value: ast.AST) -> list[tuple[list[str], bool]]:
        """Names an assignment gives the value to; False: it became one item of that name's dict / list."""
        out = []
        for t in st.targets if isinstance(st, ast.Assign) else [st.target]:
            if isinstance(t, ast.Name):
                out.append(([t.id], True))
            elif isinstance(t, (ast.Tuple, ast.List)):
                out.append(([x.id for x in t.elts if isinstance(x, ast.Name)], not isinstance(value, (ast.Tuple, ast.List))))
            elif isinstance(t, ast.Subscript) and isinstance(t.value, ast.Name):
                out.append(([t.value.id], False))
        return out

    def bind(self, mod: str, names: list[str], fn: ast.AST, by: ast.AST | None, mark: tuple | None, part: int, steps: int, hops: int) -> int | None:  # fmt: skip
        out = None
        for name in names if steps else ():
            for n in self.later(name, fn, by):
                r = self.flow(mod, n, mark, part, steps - 1, hops)
                out = r if out is None else out if r is None else max(out, r)
        return out

    def enter(self, mod: str, call: ast.Call, arg: ast.AST, mark: tuple | None, part: int, steps: int, hops: int) -> int | None:  # fmt: skip
        """The value goes into a project function: follow the parameter there."""
        hit = self.callee(mod, call) if hops and not any(isinstance(a, ast.Starred) for a in call.args) else None
        if not hit:
            return None
        tmod, fn, bound = hit
        pos = [a.arg for a in fn.args.posonlyargs + fn.args.args][bound:]
        name = arg.arg if isinstance(arg, ast.keyword) else pos[i] if (i := call.args.index(arg)) < len(pos) else None
        if name not in _params(fn):
            return None
        return self.bind(tmod, [name], fn, None, mark, part, steps, hops - 1)

    def callee(self, mod: str, call: ast.Call) -> tuple[str, ast.AST, int] | None:
        """The project function a call runs: (module, def, 1 when ``self`` is bound). None unless the name says so."""
        f, me, bound = call.func, _fn(call), 0
        if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id in ("self", "cls"):
            cls = next((p for p in _ups(call) if isinstance(p, ast.ClassDef)), None)
            hit = next(((mod, st) for st in cls.body if isinstance(st, FN) and st.name == f.attr), None) if cls else None
            bound = int(bool(hit) and not any(getattr(d, "id", "") == "staticmethod" for d in hit[1].decorator_list))
        elif isinstance(f, ast.Name) and me is not None and (f.id in self.names(me)[1] or f.id in _params(me)):
            return None  # a local name, not the module's function
        else:
            hit = self.p.resolve(mod, f)
        if not hit or not isinstance(hit[1], (ast.FunctionDef, ast.AsyncFunctionDef)):
            return None
        self.reads(hit[0])  # links the tree
        return *hit, bound


def attach(model: dict, root: str, exclude: tuple[str, ...] = (), p: Project | None = None) -> None:
    t = Tracer(root, exclude, p)
    for g in model["graphs"]:
        for n in g["nodes"]:
            if n.get("read_sites"):
                n["uses"] = t.node(n)


def _demo() -> None:
    import os
    import tempfile

    src = '''
def helper(state, limit):
    if state.retries > limit:
        return 1

def wants(route):
    if route == "a":
        return True

def note(state):
    text = state.hint
    return f"Note: {text}"

def prompt(q):
    return f"Q: {q}"

async def node(state, llm):
    if state.count >= 8:
        return {}
    status = state["status"]
    if status == "done":
        return {}
    status = other()
    if status:
        pass
    text = state.maybe if state.maybe else ""
    log(state.logged)
    wants(state.route)
    msgs = [Sys("x")]
    msgs.append(HumanMessage(state.question))
    if msgs:
        pass
    box = {"a": state.boxed}
    if box["b"]:
        pass
    helper(state, 3)
    full = prompt(state.topic)
    while (
        state.get("open")
    ):
        api_key = "abcd1234efgh"
    match state.mode:
        case _:
            pass
    label = "long" if state.words > 9 else "short"
    client.post("/x", json={"n": state.size})
    x = pick(state.lost)
    if x:
        pass
    return await llm.ainvoke([*msgs, full, note(state)])
'''
    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, "m.py"), "w") as fh:
            fh.write(src)
        at = {k: [["m.py", i] for i, ln in enumerate(src.split("\n"), 1) if k in ln]
              for k in "count status maybe logged route question boxed retries topic open mode size lost words hint".split()}  # fmt: skip
        at = {k: [s for s in v if f"state.{k}" in src.split("\n")[s[1] - 1] or f'"{k}"' in src.split("\n")[s[1] - 1]] for k, v in at.items()}
        top = src.split("\n").index("async def node(state, llm):") + 1
        end = next(i for i, ln in enumerate(src.split("\n"), 1) if "ainvoke" in ln)
        post = next(i for i, ln in enumerate(src.split("\n"), 1) if "client.post" in ln)
        ev = [{"kind": "llm", "label": "llm.ainvoke", "file": "m.py", "line": end, "extra": {}},
              {"kind": "http", "label": "POST /x", "file": "m.py", "line": post, "extra": {"method": "POST"}}]  # fmt: skip
        m = {"graphs": [{"nodes": [{"func": {"file": "m.py", "line": top}, "read_sites": at, "events": ev}]}]}
        attach(m, d)
        u = m["graphs"][0]["nodes"][0]["uses"]
        got = {k: [(x[2], x[3], x[4]) for x in v] for k, v in u.items()}
        assert got == {
            "count": [("if", "", "if state.count >= 8:")],
            "status": [("if", "", 'if status == "done":')],  # not `if status:` after it was replaced
            "route": [("if", "wants", 'if route == "a":')],
            "question": [("llm", "", "msgs.append(HumanMessage(state.question))")],
            "retries": [("if", "helper", "if state.retries > limit:")],
            "topic": [("llm", "", "full = prompt(state.topic)")],
            "open": [("if", "", 'state.get("open")')],
            "mode": [("if", "", "match state.mode:")],
            "hint": [("llm", "note", "text = state.hint")],
            "words": [("if", "", 'label = "long" if state.words > 9 else "short"')],
            "size": [("http", "", 'client.post("/x", json={"n": state.size})')],
        }, got
    print("uses ok")


if __name__ == "__main__":
    _demo()
