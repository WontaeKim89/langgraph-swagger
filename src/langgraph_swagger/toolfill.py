"""Who fills each tool argument: the model, the code, or the model and then the code.

For every graph that uses a tool, the code between the model's tool call and the tool's run is walked in order, and the
argument object itself is followed: ``args = tc["args"]`` is the same object, ``dict(args)`` is a copy, so a copy that
is masked for a log or used as a cache key changes nothing. What is written into the object on its way becomes the
answer, with its line and whether a condition decides it. The name of an argument alone never proves anything.

A value that depends on a branch, an early return or an exception is kept with its conditions (``phi``), and each
answer is read off by trying every way those conditions can turn out: only when the model's own value is left over in
none of them is the argument always the code's. A method is looked up on the class the node belongs to, so a base
class's executor runs with its subclass's hooks and settings.

``args[k]["fill"]`` = ``[{who: "llm" | "code" | "both" | "maybe" | "none", expr, site, cond, by: ["graph › node"]}]``, one entry
per different answer; ``more``: the other values it can get, ``gone``: or none at all, ``etc``: or one that is not
known here, ``tidy``: the line that may clean up the model's value. ``maybe``: a write on the way whose argument name is
only known when it runs. ``none``: the code runs the tool without it, so its default is used. No way from the call to the run was found, code that cannot be followed: no entry.
"""

from __future__ import annotations

import ast
import itertools
from typing import Any

from langgraph_swagger.api_request import DEF, _annotated, _name, _shown
from langgraph_swagger.static import Project, _by_method, _self_method

RUN = {"invoke", "ainvoke", "run", "arun"}
DIRECT = {"func", "coroutine", "_run", "_arun"}
FIELDS = {"args", "args_schema", "tool_call_schema", "get_input_schema", "input_schema"}
SAFE = {"print", "len", "str", "repr", "sorted", "list", "tuple", "set", "bool", "dumps", "append", "extend", "add", "format", "isinstance",
        "type", "debug", "info", "warning", "error", "exception", "log", "interrupt", "any", "all", "min", "max", "sum", "hash", "join", "write",
        "enumerate", "zip", "pformat", "pprint", "writer", "get_stream_writer", "keys", "values", "items", "get", "startswith", "hexdigest",
        "map", "filter", "iter", "next", "int", "float", "abs", "round", "reversed", "id", "getattr", "hasattr", "callable", "model_validate", "validate_python", "parse_obj"}  # fmt: skip
READS = {"get", "items", "keys", "values", "copy", "index", "count"}  # what leaves a settings dict as it is
DEPTH, BUDGET, WAYS, LEAVES = 9, 1500, 16, 2000
NEVER = ("any", (), True)  # a condition that is never met
SERIAL = itertools.count(1)


class V:
    """What a name stands for. ``kind``: tcs (the model's tool calls), tc (one), name (its tool's name), obj (an argument
    dict), arg (one value of it), own (the name of one, in a loop over them), human (an interrupt's answer), tool, tools,
    map, toolnode, fields (of a tool's schema), field, need, const, consts, lit (a setting written on a class or module),
    tuple, list, expr, fn, phi (one of several, each with its conditions)."""

    def __init__(self, kind: str, **kw: Any) -> None:
        self.kind = kind
        self.__dict__.update(kw)

    def __getattr__(self, k: str) -> Any:  # a field this kind does not have
        if k.startswith("__"):
            raise AttributeError(k)
        return None


class Op:
    """One write into an argument dict. key: None = a name only known at run time, ``*`` = all of them, ``?`` = the
    only one, a V = read per tool. kind: set, drop, tidy (the value made from itself), lost (code that cannot be read
    has it). llm: the model's own arguments are part of what is written."""

    def __init__(self, key: Any, expr: ast.AST | None, value: V | None, site: list, conds: tuple, kind: str = "set", llm: bool = False) -> None:
        self.key, self.expr, self.value, self.site, self.conds, self.kind, self.llm = key, expr, value, site, conds, kind, llm
        self.n, self.all = next(SERIAL), conds


NONE = V("const", value=None)
OPAQUE = object()  # a value in a setting that is not a plain one


class TooMany(Exception):
    pass


def obj(base: str, ops: list | None = None) -> V:
    """base: ``llm`` (the model's arguments), ``dict`` (written out in the code), ``state`` (of a call kept in the state),
    ``human``, ``?``."""
    return V("obj", base=base, ops=list(ops or []))


def twin(o: V, more: list | None = None) -> V:
    """A copy of an argument dict: what is written into it later does not change the first one."""
    out = obj(o.base, o.ops + (more or []))
    out.of = o.of or o
    return out


def opts(v: V | None) -> list[tuple]:
    return v.opts if v is not None and v.kind == "phi" else [((), v)]


def phi(ways: list[tuple]) -> V | None:
    """One of several values, by condition."""
    if ways and all(v is ways[0][1] for _, v in ways):
        return ways[0][1]
    flat = [(tuple(c) + tuple(c2), v2) for c, v in ways for c2, v2 in opts(v)]
    first = flat[0][1] if flat else None
    if all(v is first for _, v in flat):
        return first
    if all(v is None or v.kind == "expr" for _, v in flat):
        return V("expr", llm=any(v and v.llm for _, v in flat), own=all(v and v.own for _, v in flat))
    if first is not None and first.kind in ("own", "pairs", "each") and all(v and v.kind == first.kind for _, v in flat):  # a loop over either
        return V(first.kind, of=phi([(c, v.of) for c, v in flat]))
    if first is not None and first.kind in ("name", "fields") and all(v and v.kind == first.kind for _, v in flat):
        return first
    same: dict[int, list] = {}
    for c, v in flat:
        same.setdefault(id(v), []).append((c, v))
    flat = [(w[0][0] if len(w) == 1 else (("any", tuple(c for c, _ in w), True),), w[0][1]) for w in same.values()]
    return V("phi", opts=flat) if len(flat) <= WAYS else None


def flip(c: tuple) -> tuple:
    return (*c[:2], not c[2], *c[3:])


def text(c: tuple) -> str | None:
    t = c[3] if len(c) > 3 else None
    return t if c[2] or not t else "예외가 없을 때" if t == "예외가 났을 때" else t[4:] if t.startswith("not ") and " " not in t[4:] else f"not ({t})" if " " in t else f"not {t}"


class Walk:
    def __init__(self, x: Fill, mod: str, fn: ast.AST, env: dict, conds: tuple = (), stack: tuple = (), cls: tuple | None = None, owner: tuple | None = None) -> None:
        self.x, self.p, self.mod, self.fn, self.env, self.conds, self.stack = x, x.p, mod, fn, env, conds, stack
        self.cls, self.owner = cls, owner  # what ``self`` is; the class this code is written in
        self.rets: list[tuple] = []
        self.got: dict[int, V | None] = {}  # what an expression was when it was last worked out
        self.rel = self.p.rel(mod)
        self.n = next(SERIAL)  # tells the same test in two calls, or two turns of a loop, apart
        self.loops = any(map(self.derived, env.values()))  # there is a value that was reached by going over the arguments
        self.into: set[str] | None = set()  # the names this statement puts something in; None: it is what the function returns
        self.outs = {n.id for r in ast.walk(fn) if isinstance(r, ast.Return) and r.value is not None for n in ast.walk(r.value) if isinstance(n, ast.Name)}

    def run(self) -> V | None:
        if isinstance(self.fn, ast.Lambda):
            return self.ev(self.fn.body)
        start = len(self.conds)
        if not self.block(self.fn.body):
            self.rets.append((self.fall, NONE))
        return phi([(c[start:], v) for c, v in self.rets])

    def op(self, key: Any, expr: ast.AST | None, value: V | None, site: list, kind: str = "set", conds: tuple | None = None) -> Op:
        if kind == "set" and isinstance(key, V) and key.kind == "own":
            kind = "same" if value is not None and value.kind == "default" else "tidy" if self.derived(value) or self.own(expr) else kind
        if isinstance(expr, ast.Name) and value is not None and value.shown is not None:
            expr, site = value.shown, [self.rel, value.shown.lineno]
        elif isinstance(expr, ast.Name) and value is not None and value.kind == "expr" and value.at is self.fn and not isinstance(value.node, (ast.Name, ast.Constant)):
            expr = value.node  # ``args[k] = value``: what ``value`` was given a few lines before says more
        return Op(key, expr, value, site, self.conds if conds is None else conds, kind, self.mentions(expr))

    def mentions(self, e: ast.AST | None) -> bool:
        """The model's own arguments are somewhere in this expression."""
        for n in ast.walk(e) if e is not None else ():
            if isinstance(n, (ast.Name, ast.Subscript, ast.Attribute)):
                for _, v in opts(self.quiet(n)):
                    if v and (v.kind == "arg" and self.llm(v.obj) or self.llm(v) or v.kind == "expr" and v.llm):
                        return True
        return False

    @staticmethod
    def llm(v: V | None) -> bool:
        return any(o is not None and o.kind == "obj" and o.base == "llm" for _, o in opts(v))

    def derived(self, v: V | None) -> bool:
        """In a loop over the arguments: the value is made from the value that is being replaced, and nothing else."""
        if v is None:
            return False
        if v.kind == "phi":
            each = [self.derived(o) or o is not None and o.kind == "const" and all(c[0] != "other" or c[4:] == (True,) for c in cs) for cs, o in v.opts]
            return all(each) and any(self.derived(o) for _, o in v.opts)
        return v.kind == "arg" and isinstance(v.key, V) or bool(v.own)

    def own(self, e: ast.AST | None) -> bool:
        return self.loops and self._own(e) is True

    def _own(self, e: ast.AST | None) -> bool | None:
        """True: made from the value itself. False: something else is in it. None: neither (a name of a module, a constant)."""
        if e is None or isinstance(e, ast.Constant):
            return None
        if isinstance(e, (ast.Name, ast.Subscript, ast.Call)) and self.derived(self.quiet(e)):
            return True
        if isinstance(e, ast.Name):
            v = self.env.get(e.id)
            return None if e.id not in self.env or v is not None and v.kind in ("own", "fields", "field", "const", "consts", "tool", "fn") else False
        got = [self._own(c) for c in ast.iter_child_nodes(e) if isinstance(c, (ast.expr, ast.keyword, ast.comprehension))]
        return False if False in got else True if True in got else None

    # ---- statements. Each one says whether the code after it in the same block is never reached
    def block(self, body: list) -> bool:
        keep = self.conds
        ended = False
        for st in body:
            if self.stmt(st):
                ended = True
                break
        self.fall, self.conds = self.conds, keep
        return ended

    def under(self, conds: tuple, body: list) -> bool:
        keep, self.conds = self.conds, self.conds + conds
        ended = self.block(body)
        self.left = self.fall[len(keep) + len(conds) :]  # what an early exit in the body leaves for the code after it
        self.conds = keep
        return ended

    def ways(self, ways: list[tuple]) -> bool:
        """[(conditions, body, names to bind first)] of which one is taken: what every name stands for afterwards."""
        before, after = dict(self.env), []
        for conds, body, names in ways:
            self.reset(before | names)
            if not self.under(conds, body):
                after.append((conds, dict(self.env), self.left))
        self.join(after)
        return not after

    def reset(self, env: dict) -> None:
        self.env.clear()  # the same dict: functions defined here look names up in it later
        self.env.update(env)

    def join(self, after: list[tuple]) -> None:
        """After a branch: the ways that go on, [(conditions, names, conditions its early exits leave)]."""
        if len(after) == 1:  # the rest runs only on this one
            self.conds += tuple(c for c in after[0][0] + after[0][2] if c not in self.conds)
            self.reset(after[0][1])
            return
        if any(left for _, _, left in after):
            self.conds += (("any", tuple((*c, *left) for c, _, left in after), True, None),)
        for name in dict.fromkeys(n for _, env, _ in after for n in env):
            self.env[name] = phi([(c, env.get(name)) for c, env, _ in after])

    def stmt(self, st: ast.AST) -> bool:
        to = st.targets if isinstance(st, ast.Assign) else [st.target] if isinstance(st, (ast.AnnAssign, ast.AugAssign)) else [st.value.func] if isinstance(st, ast.Expr) and isinstance(st.value, ast.Call) else []
        self.into = None if isinstance(st, ast.Return) else {_name(t.value if isinstance(t, (ast.Subscript, ast.Attribute)) else t) for t in to}
        if isinstance(st, DEF):
            self.env[st.name] = V("fn", node=st, mod=self.mod, env=self.env, cls=self.cls, owner=self.owner)
        elif isinstance(st, ast.Assign):
            v = self.ev(st.value)
            for t in st.targets:
                self.bind(t, v, st.value)
        elif isinstance(st, ast.AnnAssign):
            if st.value is not None:
                self.bind(st.target, self.ev(st.value), st.value)
        elif isinstance(st, ast.AugAssign):
            v, t = self.ev(st.value), self.ev(st.target) if isinstance(st.target, ast.Name) else None
            if any(o and o.kind == "obj" for _, o in opts(t)):
                self.merge(t, v, st.value)
            elif t and t.kind == "list":
                t.items.append((self.conds, v))
            elif isinstance(st.target, (ast.Subscript, ast.Attribute)):
                self.bind(st.target, None, st.value)
            elif isinstance(st.target, ast.Name):
                self.env[st.target.id] = V("expr", node=st.value, llm=self.mentions(st.value) or self.mentions(st.target))
        elif isinstance(st, ast.Return):
            self.rets.append((self.conds, self.ev(st.value) if st.value is not None else NONE))
            return True
        elif isinstance(st, (ast.Raise, ast.Continue, ast.Break)):
            return True
        elif isinstance(st, ast.Expr):
            self.ev(st.value)
        elif isinstance(st, ast.Delete):
            for t in st.targets:
                if isinstance(t, ast.Subscript):
                    self.each(self.ev(t.value), lambda b, t=t: b.ops.append(self.op(self.key(t.slice), None, None, [self.rel, st.lineno], "drop")))
        elif isinstance(st, ast.If):
            self.ev(st.test)
            yes, no = self.test(st.test, True), self.test(st.test, False)
            before = dict(self.env)
            after = []
            for conds, body in ((yes, st.body), (no, st.orelse)):
                self.reset(before)
                if not self.under(conds, body):
                    after.append((conds, dict(self.env), self.left))
            self.join(after)
            return not after
        elif isinstance(st, (ast.For, ast.AsyncFor)):
            turns, on = self.turns(st.iter), self.looped(st)
            before, n = dict(self.env), self.n
            for got in turns:
                self.n = next(SERIAL)
                self.under(on + self.enter(st.target, got), st.body)
            self.n = n
            if on:
                self.join([(on, dict(self.env), ()), ((flip(on[0]),), before, ())])
            self.block(st.orelse)
        elif isinstance(st, ast.While):
            self.ev(st.test)
            on = self.test(st.test, True) if not isinstance(st.test, ast.Constant) else ()
            before = dict(self.env)
            self.under(on, st.body)
            if on:
                self.join([(on, dict(self.env), ()), (self.test(st.test, False), before, ())])
        elif isinstance(st, (ast.With, ast.AsyncWith)):
            for i in st.items:
                self.ev(i.context_expr)
                if i.optional_vars is not None:
                    self.enter(i.optional_vars, None)
            return self.inner(st.body)
        elif isinstance(st, ast.Try):
            return self.attempt(st)
        elif isinstance(st, ast.Match):
            v = self.ev(st.subject)
            ways, whole = [], False
            for c in st.cases:
                lits = [x.value.value for x in ast.walk(c.pattern) if isinstance(x, ast.MatchValue) and isinstance(x.value, ast.Constant)]
                named = v and v.kind == "name" and lits
                whole |= isinstance(c.pattern, ast.MatchAs) and c.pattern.pattern is None and c.guard is None
                ways.append(((("name", frozenset(lits), True),) if named else (("other", (id(c), self.n), True, f"case {ast.unparse(c.pattern)}"),), c.body, {}))
            if not whole:
                ways.append(((("other", (id(st), self.n), True, None),), [], {}))
            return self.ways(ways)
        return False

    def inner(self, body: list) -> bool:
        """A block whose end is the next statement's start (``with``): its early exits hold for the rest."""
        ended = self.block(body)
        self.conds = self.fall
        return ended

    def attempt(self, st: ast.Try) -> bool:
        bad = ("other", (id(st), self.n), True, "예외가 났을 때")
        ok = (flip(bad),) if st.handlers else ()
        before = dict(self.env)
        after = []
        ended = self.under(ok, [*st.body, *st.orelse])
        if not ended:
            after.append((ok, dict(self.env), self.left))
        for h in st.handlers:
            self.reset(before | ({h.name: None} if h.name else {}))
            which = (("other", (id(h), self.n), True, None),) if len(st.handlers) > 1 else ()
            if not self.under((bad, *which), h.body):
                after.append(((bad, *which), dict(self.env), self.left))
        self.join(after)
        return self.inner(st.finalbody) or not after

    def looped(self, st: ast.AST) -> tuple:
        """The condition that a loop has a turn at all. The loop over the model's calls is where a call comes from."""
        it = st.iter
        if isinstance(it, (ast.Tuple, ast.List)) and it.elts:
            return ()
        v = self.quiet(it)
        if v is not None and (v.kind in ("tcs", "tools", "consts", "own", "pairs", "each", "list") or v.kind == "phi" and any(o and o.kind in ("tcs", "list") for _, o in v.opts)):
            return ()
        if isinstance(it, ast.Call) and _name(it.func) in ("enumerate", "zip", "reversed") and any(k and k.kind in ("tcs", "list") for k in map(self.quiet, it.args)):
            return ()
        if v is not None and v.kind == "lit":
            return (("lit", v, True, None, "turn"),)
        if isinstance(it, ast.Call) and _name(it.func) == "items" and isinstance(it.func, ast.Attribute) and len(self.turns(it)) > 1:
            return ()
        return (("other", (id(st), self.n), True, f"for {ast.unparse(st.target)} in {self.x.written(it, self.rel)}"),)

    def turns(self, it: ast.AST) -> list[Any]:
        """What a loop's target gets each turn. A short list written in the code is walked item by item."""
        if isinstance(it, (ast.Tuple, ast.List)) and len(it.elts) <= 12:
            return [(self.listed(e), e) for e in it.elts]
        if isinstance(it, ast.Call) and _name(it.func) == "items" and isinstance(it.func, ast.Attribute):
            d = it.func.value
            if isinstance(d, ast.Name) and isinstance(self.env.get(d.id), V) and self.env[d.id].node is not None:
                d = self.env[d.id].node
            if isinstance(d, ast.Dict) and 0 < len(d.keys) <= 12 and None not in d.keys:
                self.ev(d)
                return [((self.ev(k), k), (self.listed(v), v)) for k, v in zip(d.keys, d.values)]
        if isinstance(it, ast.Call) and _name(it.func) in ("enumerate", "zip"):
            got = [self.ev(a) for a in it.args]
            got = ([None] if _name(it.func) == "enumerate" else []) + got
            return [tuple((self.item(v), None) for v in got)]
        v = self.ev(it)
        if v and v.kind == "pairs":
            return [((V("own"), None), (V("field", key=V("own")) if v.of.kind == "fields" else V("arg", obj=v.of, key=V("own")), None))]
        return [(V("const", value=c), None) for c in v.values] if v and v.kind == "consts" and len(v.values) <= 12 else [(self.item(v), None)]

    def listed(self, e: ast.AST) -> V:
        """One item of a list written in the code: where it is used, its own text says more than the loop's variable."""
        v = self.ev(e)
        if v is None or v.kind == "const":
            v = V(v.kind if v else "expr", value=v.value if v else None, llm=self.mentions(e))
            v.node = v.shown = e
        return v

    def item(self, v: V | None) -> V | None:
        if v is None:
            return None
        if v.kind == "phi":  # there is no turn over nothing
            return phi([(c, self.item(o)) for c, o in v.opts if not (o and (o.kind == "const" or o.kind == "list" and not o.items))])
        if v.kind == "tcs":
            return self.x.call(v.only or ())
        if v.kind == "expr" and v.node is not None and self.stored(v.node):
            return V("kept")
        if v.kind == "list":
            return phi([((*c, *((("other", (id(v), i), True, None),) if len(v.items) > 1 else ())), self.item(o) if o and o.kind in ("tcs", "list") else o) for i, (c, o) in enumerate(v.items)]) if v.items else None
        if v.kind == "lit":
            return self.x.lit(v, lambda t: [x for a in self.x.some(v, t) for x in a])
        if v.kind in ("obj", "fields", "each"):
            return V("own", of=v)
        return V("tool", names=v.names) if v.kind == "tools" else V("expr") if v.kind == "human" else None

    def enter(self, target: ast.AST, got: Any) -> tuple:
        """Bind a loop's target; the conditions its item stands under."""
        only: tuple = ()
        if isinstance(target, (ast.Tuple, ast.List)) and isinstance(got, tuple) and got and isinstance(got[0], tuple):
            for t, g in zip(target.elts, got):
                only += self.enter(t, g)
            return only
        v = got[0] if isinstance(got, tuple) and (got[0] is None or isinstance(got[0], V)) else None
        if isinstance(target, (ast.Tuple, ast.List)):
            self.bind(target, v, target)
        elif isinstance(target, ast.Name):
            self.env[target.id] = v
            self.loops |= v is not None and v.kind == "own"
        return v.only or () if v and v.kind == "tc" else ()

    def part(self, v: V | None, i: int, n: int) -> V | None:
        """The i-th of the values ``v`` is unpacked into."""
        if v is None:
            return None
        if v.kind == "phi":
            return phi([(c, self.part(o, i, n)) for c, o in v.opts])
        if v.kind == "tuple" and len(v.items) == n:
            return v.items[i]
        if v.kind == "consts" and len(v.values) == n:
            return V("const", value=v.values[i])
        if v.kind == "lit":
            return self.x.lit(v, lambda t: [x[i] for x in self.x.some(v, t) if x is not OPAQUE and len(x) == n])
        return None

    def bind(self, t: ast.AST, v: V | None, expr: ast.AST) -> None:
        site = [self.rel, t.lineno]
        if isinstance(t, ast.Name):
            if v is None:
                v = V("expr", node=expr, llm=self.mentions(expr), own=self.own(expr), at=self.fn)
            elif v.kind == "human" and not isinstance(expr, ast.Name):
                v = V("human", node=expr, site=site)
            self.env[t.id] = v
        elif isinstance(t, ast.Subscript):
            base = self.ev(t.value)
            if base is not None and base.kind == "lit":
                base.root.bad.append(self.conds)
            for c, b in opts(base):
                if b and b.kind == "obj":
                    b.ops.append(self.op(self.key(t.slice), expr, v, site, conds=self.conds + c))
                elif b and b.kind == "tc":
                    k = self.key(t.slice)
                    if k == "args" or k is None:
                        self.x.remake(b, v if k else None, self, expr, site, self.conds + c)
        elif isinstance(t, ast.Attribute):
            if t.attr == "tool_calls":
                self.x.rewritten(v, self, expr)
            for c, b in opts(self.ev(t.value)):
                if b and b.kind == "tc" and t.attr == "args":
                    self.x.remake(b, v, self, expr, site, self.conds + c)
        elif isinstance(t, (ast.Tuple, ast.List)):
            for i, e in enumerate(t.elts):
                if isinstance(e, ast.Name):
                    self.env[e.id] = self.part(v, i, len(t.elts))

    def each(self, v: V | None, f: Any) -> None:
        """``f`` for every argument dict ``v`` can be, under the conditions it is that one."""
        keep = self.conds
        for c, o in opts(v):
            if o and o.kind == "obj":
                self.conds = keep + c
                f(o)
        self.conds = keep

    def stored(self, e: ast.AST | None) -> bool:
        """Read from the state as it is (``state.next_call``, ``state["next_call"]["args"]``), not from a message."""
        if isinstance(e, ast.Name):
            v = self.env.get(e.id)
            params = [a.arg for a in self.fn.args.posonlyargs + self.fn.args.args] if hasattr(self.fn, "args") else []
            return e.id in params and (v is None or v.kind == "expr" and isinstance(v.node, ast.Name)) or v is not None and v.kind == "expr" and v.node is not e and isinstance(v.node, (ast.Attribute, ast.Subscript, ast.Call)) and self.stored(v.node)
        if isinstance(e, ast.Call):
            return isinstance(e.func, ast.Attribute) and e.func.attr == "get" and bool(e.args) and self.key(e.args[0]) not in (None, "messages") and self.stored(e.func.value)
        if isinstance(e, ast.Subscript):
            return self.key(e.slice) not in (None, "messages") and self.stored(e.value)
        return isinstance(e, ast.Attribute) and e.attr != "messages" and self.stored(e.value)

    # ---- conditions
    def test(self, e: ast.AST, yes: bool) -> tuple:
        """A test as conditions: which tool the call is for, whether the tool has a field, or anything else (its text)."""
        if isinstance(e, ast.UnaryOp) and isinstance(e.op, ast.Not):
            return self.test(e.operand, not yes)
        if isinstance(e, ast.NamedExpr):
            return self.test(e.target, yes)
        if isinstance(e, ast.BoolOp):
            got = [self.test(v, yes) for v in e.values]
            if isinstance(e.op, ast.And if yes else ast.Or):
                return tuple(c for g in got for c in g)
            return () if () in got else (("any", tuple(got), True, self.x.written(e, self.rel) if yes else f"not ({self.x.written(e, self.rel)})"),)
        told = self.x.written(e, self.rel)
        if isinstance(e, ast.Compare) and len(e.ops) == 1:
            op, a, b = e.ops[0], self.quiet(e.left), self.quiet(e.comparators[0])
            pos = yes == isinstance(op, (ast.Eq, ast.In, ast.Is))
            if b is not None and b.kind == "const" and b.value is None and isinstance(op, (ast.Eq, ast.NotEq, ast.Is, ast.IsNot)):
                got = self.sure(a, False, self.x.written(e.left, self.rel) + " is not None", not pos)
                return got if got is not None else self.other(e, yes, told)
            if isinstance(op, (ast.Eq, ast.NotEq)):
                if b and b.kind == "name":
                    a, b = b, a
                if a and a.kind == "name" and b and b.kind == "const":
                    return (("name", frozenset([b.value]), pos),)
                if a and a.kind == "name" and b and b.kind == "lit":
                    return (("lit", b, pos, told, "is"),)
            if isinstance(op, (ast.In, ast.NotIn)):
                if a and a.kind == "name" and b and b.kind == "consts":
                    return (("name", frozenset(v for v in b.values if isinstance(v, str)), pos),)
                if a and a.kind == "const" and isinstance(a.value, str) and b and b.kind == "name":  # "search" in name
                    return (("name", frozenset(t for t in self.x.tools if a.value in t), pos),)
                if a and a.kind == "name" and b and b.kind in ("map", "tools"):
                    return ()
                if a and a.kind == "name" and b and b.kind == "lit":
                    return (("lit", b, pos, told, "in"),)
                if a and b and b.kind == "fields":
                    if a.kind == "const":
                        return (("field", a.value, pos),)
                    if a.kind == "lit":
                        return (("field", a, pos, told),)
                    if a.kind == "own":
                        return () if pos else (NEVER,)
        v = self.quiet(e)
        if v is not None and v.kind == "need":
            return (("need", v.key, yes, told),) if isinstance(v.key, (str, V)) else self.other(e, yes, told)
        if isinstance(e, ast.Call) and _name(e.func) == "isinstance" and len(e.args) == 2 and _name(e.args[1]) == "AIMessage":
            return () if yes else (NEVER,)  # a call of the tool is in one
        if isinstance(e, ast.Call) and isinstance(e.func, ast.Attribute) and e.func.attr in ("startswith", "endswith") and len(e.args) == 1:
            a, b = self.quiet(e.func.value), self.quiet(e.args[0])
            part = b.value if b and b.kind == "const" else tuple(b.values) if b and b.kind == "consts" else None
            if a and a.kind == "name" and part and all(isinstance(x, str) for x in ([part] if isinstance(part, str) else part)):
                return (("name", frozenset(t for t in self.x.tools if getattr(t, e.func.attr)(part)), yes),)
        got = self.sure(v, True, told, yes)
        return got if got is not None else self.other(e, yes, told)

    def other(self, e: ast.AST, yes: bool, told: str) -> tuple:
        return (("other", (id(e), self.n), yes, told, *((True,) if self.own(e) else ())),)

    def sure(self, v: V | None, truth: bool, told: str, yes: bool) -> tuple | None:
        """``v`` is true (truth) or not None, as conditions; () when it always is. None: this pass cannot tell."""
        got = self._sure(v, truth, told)
        if got is None:
            return None
        if isinstance(got, bool):
            return () if got == yes else (NEVER,)
        return (got if yes else flip(got),)

    def _sure(self, v: V | None, truth: bool, told: str) -> bool | tuple | None:
        if v is None:
            return None
        k = v.kind
        if k == "phi":
            ways = []
            for i, (c, o) in enumerate(v.opts):
                got = self._sure(o, truth, told)
                if got is not False:
                    ways.append(c if got is True else (*c, got if got is not None else ("other", (id(v), i, truth), True, told)))
            return ("any", tuple(ways), True, told)
        if k == "const":
            return bool(v.value) if truth else v.value is not None
        if k == "lit":
            return ("lit", v, True, told, "true" if truth else "some")
        if k == "tc" and v.maybe and v.only:
            return ("has", v, True, told)
        if k in ("tool", "tc") and v.maybe:
            return ("other", ("none", v), True, told)
        if k in ("tool", "tc", "tcs", "fields", "field", "toolfn", "fn", "map", "toolnode", "tools", "name"):
            return True
        if k in ("obj", "tuple", "list") and not truth:
            return True
        return None

    def quiet(self, e: ast.AST) -> V | None:
        if id(e) in self.got and not isinstance(e, ast.Name):
            return self.got[id(e)]
        keep, self.x.mute = self.x.mute, True
        try:
            return self.ev(e)
        finally:
            self.x.mute = keep

    def key(self, e: ast.AST) -> Any:
        v = self.quiet(e)
        if v is not None and v.kind in ("lit", "own"):
            return v
        k = v.value if v and v.kind == "const" else self.p.const(self.mod, e)
        return k if isinstance(k, str) else None

    # ---- expressions
    def ev(self, e: ast.AST | None) -> V | None:
        if e is None:
            return None
        f = getattr(self, "e_" + type(e).__name__, None)
        if f:
            v = self.got[id(e)] = f(e)
            return v
        for c in ast.iter_child_nodes(e):
            if isinstance(c, ast.expr):
                self.ev(c)
        return None

    def e_Constant(self, e: ast.Constant) -> V | None:
        return V("const", value=e.value) if e.value is not None else NONE

    def e_Name(self, e: ast.Name) -> V | None:
        if e.id in self.env:
            return self.env[e.id]
        return self.x.outside(self.mod, e)

    def e_Await(self, e: Any) -> V | None:
        return self.ev(e.value)

    e_Starred = e_Await

    def e_NamedExpr(self, e: ast.NamedExpr) -> V | None:
        v = self.ev(e.value)
        self.bind(e.target, v, e.value)
        return self.env.get(e.target.id)

    def mine(self, e: ast.AST) -> bool:
        return isinstance(e, ast.Name) and e.id in ("self", "cls") and self.cls is not None

    def e_Attribute(self, e: ast.Attribute) -> V | None:
        if e.attr == "tool_calls":
            self.ev(e.value)
            return V("tcs", only=())
        if self.mine(e.value) and self.env.get(e.value.id) is None:
            return self.x.setting(self.cls, e.attr)
        b = self.ev(e.value)
        if b is None:
            return self.x.outside(self.mod, e, self.fn)
        return phi([(c, self.attr(o, e.attr)) for c, o in opts(b)])

    @staticmethod
    def attr(b: V | None, name: str) -> V | None:
        if b is None:
            return None
        if b.kind == "tc":
            return b.args if name == "args" else V("name") if name == "name" else None
        if b.kind in ("human", "fields"):
            return b
        if b.kind == "field":
            return V("default", key=b.key) if name == "default" else None
        if b.kind == "tool":
            return V("fields") if name in FIELDS else V("name") if name == "name" else V("toolfn", names=b.names) if name in DIRECT else None
        return None

    def e_Subscript(self, e: ast.Subscript) -> V | None:
        base = self.ev(e.value)
        if isinstance(e.slice, ast.Slice):
            return base if any(o and o.kind in ("tcs", "human", "list") for _, o in opts(base)) else None
        self.ev(e.slice)
        k = self.key(e.slice)
        if k == "tool_calls":
            return V("tcs", only=())
        return phi([(c, self.sub(b, k, e.slice)) for c, b in opts(base)])

    def sub(self, b: V | None, k: Any, at: ast.AST) -> V | None:
        if b is None:
            return None
        if b.kind == "tcs":
            return self.x.call(b.only)
        if b.kind == "tc":
            return b.args if k == "args" else V("name") if k == "name" else None
        if b.kind == "kept":
            return obj("state") if k == "args" else None
        if b.kind == "obj":
            return b if b.base == "human" else V("arg", obj=b, key=k)
        if b.kind == "map":
            return V("tool", names=b.names)
        if b.kind == "fields":
            return V("field", key=k)
        if b.kind == "lit":
            return self.look(b, at, None)
        if b.kind == "tuple" and isinstance(at, ast.Constant) and isinstance(at.value, int) and -len(b.items) <= at.value < len(b.items):
            return b.items[at.value]
        if b.kind == "list":
            return self.item(b)
        return b if b.kind == "human" else None

    def look(self, b: V, at: ast.AST, default: ast.AST | None) -> V | None:
        """``SETTING[tool.name]`` / ``SETTING.get(tool.name, {})``: read for each tool on its own."""
        x, k = self.x, self.quiet(at)
        rest = [] if default is None else [x.default(self.mod, default)]
        whole = self.p.const(self.mod, at) if k is None or k.kind == "expr" else None

        def got(t: str) -> list:
            out: list = []
            for a in x.some(b, t):
                if isinstance(a, dict):
                    keys = [t] if k is not None and k.kind == "name" else [k.value] if k is not None and k.kind == "const" else x.some(k, t) if k is not None and k.kind == "lit" else [whole] if whole is not None else None
                    out += [a[q] for q in keys if q in a] if keys is not None else a.values()
                    out += rest if keys is None or any(q not in a for q in keys) else []
                elif a is OPAQUE:
                    return [OPAQUE]
                elif k is not None and k.kind == "const" and isinstance(k.value, int) and isinstance(a, tuple) and k.value < len(a):
                    out.append(a[k.value])
            return out

        return x.lit(b, got)

    def e_Dict(self, e: ast.Dict) -> V | None:
        for k in e.keys:
            self.ev(k)
        return self.made(e, [self.ev(v) for v in e.values])

    def made(self, e: ast.Dict, vals: list) -> V | None:
        for i, (k, v) in enumerate(zip(e.keys, vals)):
            if k is None and v is not None and v.kind == "phi":
                out, keep = [], self.conds
                for c, o in v.opts:
                    self.conds = keep + c
                    out.append((c, self.made(e, [*vals[:i], o, *vals[i + 1 :]])))
                self.conds = keep
                return phi(out)
        out, call, names = None, None, []
        rows: list[Op] = []
        for k, v, got in zip(e.keys, e.values, vals):
            if k is None:
                if got and got.kind == "tc":
                    call = got
                elif got and got.kind == "obj":
                    out = twin(got, None) if out is None and not rows else obj(got.base, (out.ops if out else rows) + got.ops) if out is None or got.base == out.base else obj("?")
                    rows = []
                elif got and got.kind == "human":
                    out = obj("human", [self.op("*", v, got, [self.rel, v.lineno])])
                else:
                    (out.ops if out else rows).append(self.op(None, v, None, [self.rel, v.lineno], "lost"))
                continue
            key = self.key(k)
            if got and got.kind == "tool":
                names.append(got.names)
            (out.ops if out else rows).append(self.op(key, v, got, [self.rel, k.lineno]))
        if out is None:
            out = obj("dict", rows)
        ops = {o.key: o for o in out.ops if not isinstance(o.key, V)}
        if call or "args" in ops and {"name", "id", "type"} & set(ops) and out.base == "dict":  # a tool call written out
            a, n = ops.get("args"), ops.get("name")
            tc = V("tc", args=call.args if call else obj("?"), only=call.only if call else (), new=True)
            if n is not None:
                only = (("name", frozenset([n.value.value]), True),) if n.value and n.value.kind == "const" else () if n.value and n.value.kind == "name" else None
                tc.only = None if only is None else tc.only + only
            if a is not None:
                self.x.remake(tc, a.value, self, a.expr, a.site, self.conds)
                tc.fixed = call is None and self.stored(a.expr)
            return tc
        if "tool_calls" in ops:  # a message written out, or model_copy(update={"tool_calls": ...})
            self.x.rewritten(ops["tool_calls"].value, self, ops["tool_calls"].expr)
        if e.keys and len(names) == len(e.keys):
            return V("map", names=self.x.union(names))
        return out

    def e_BinOp(self, e: ast.BinOp) -> V | None:
        a, b = self.ev(e.left), self.ev(e.right)
        if a and b and isinstance(e.op, ast.BitOr) and self.llmish(a):
            out = phi([(c, twin(o) if o and o.kind == "obj" else o) for c, o in opts(a)])
            self.merge(out, b, e.right)
            return out
        if a and b and isinstance(e.op, ast.Add) and {a.kind, b.kind} == {"tools"}:
            return V("tools", names=self.x.union([a.names, b.names]))
        if isinstance(e.op, ast.Add) and {"tools"} & {x.kind for x in (a, b) if x}:
            return V("tools", names=None)
        if a and b and isinstance(e.op, ast.Add) and {a.kind, b.kind} <= {"list", "tcs"}:
            return V("list", items=[((), a), ((), b)])
        return None

    @staticmethod
    def llmish(v: V | None) -> bool:
        return any(o and o.kind == "obj" for _, o in opts(v))

    def e_IfExp(self, e: ast.IfExp) -> V | None:
        self.ev(e.test)
        return phi([(self.test(e.test, True), self.ev(e.body)), (self.test(e.test, False), self.ev(e.orelse))])

    def e_BoolOp(self, e: ast.BoolOp) -> V | None:
        got = [self.ev(v) for v in e.values]
        first, last = got[0], e.values[-1]
        empty = isinstance(last, (ast.Dict, ast.List, ast.Constant)) and not (getattr(last, "keys", None) or getattr(last, "elts", None) or getattr(last, "value", None))
        if isinstance(e.op, ast.Or) and first and empty:
            if first.kind == "lit":
                rest = self.x.default(self.mod, last)
                return self.x.lit(first, lambda t: [a or rest for a in self.x.some(first, t)])
            if any(o and o.kind in ("obj", "tcs", "tc", "list") for _, o in opts(first)):  # tc.get("args") or {}
                return phi([(c, got[-1] if o and o.kind == "const" and not o.value else o) for c, o in opts(first)])
        if first is None and empty:
            return None  # not known, or nothing
        if isinstance(e.op, ast.Or) and len(got) == 2 and any(self.llmish(v) or v and v.kind in ("tcs", "tc") for v in got):
            if first is not None and first.kind == "phi" or got[0] is None:
                return phi([(self.test(e.values[0], True), first), (self.test(e.values[0], False), got[1])])
        return obj("?") if any(self.llmish(x) for x in got) else None

    def e_List(self, e: Any) -> V | None:
        got = [self.ev(x) for x in e.elts]
        if got and all(v and v.kind == "const" for v in got):
            return V("consts", values=[v.value for v in got])
        if got and all(v and v.kind in ("tool", "tools") for v in got):
            return V("tools", names=self.x.union([v.names for v in got]))
        if got and any(v and v.kind in ("tool", "tools") for v in got) and not isinstance(e, ast.Tuple):
            return V("tools", names=None)
        if isinstance(e, ast.Tuple):
            return V("tuple", items=got)
        return V("list", items=[((), v) for v in got]) if all(any(o and o.kind in ("tc", "tcs", "list") for _, o in opts(v)) for v in got) else None

    e_Tuple = e_Set = e_List

    def comp(self, e: Any, last: list) -> V | None:
        keep, env, n = self.conds, dict(self.env), self.n
        self.n = next(SERIAL)
        for g in e.generators:
            turn = self.turns(g.iter)
            self.conds += self.enter(g.target, turn[0] if turn else (None, None))
            for t in g.ifs:
                self.ev(t)
                self.conds += self.test(t, True)
        got = [self.ev(x) for x in last]
        found = self.found(e, last[-1])
        only, self.conds, self.n = self.conds[len(keep):], keep, n
        self.reset(env)
        v = got[-1]
        if v and v.kind == "tc" and not v.new and v.args.kind == "obj" and v.args.base == "llm" and not v.args.ops:
            return V("tcs", only=tuple(c for c in only if c[0] == "name"))
        if any(o and o.kind == "tc" for _, o in opts(v)):
            return V("list", items=[(only, v)])
        if v and v.kind == "tool":
            return V("tools" if len(got) == 1 else "map", names=v.names)
        return V("tools" if len(got) == 1 else "map", names=None) if found else None

    def found(self, e: Any, elt: ast.AST) -> bool:
        """``t for t in anything if t.name == tool_name`` / ``{t.name: t for t in anything}``: a tool, by its name."""
        t = e.generators[0].target
        if len(e.generators) != 1 or not isinstance(t, ast.Name) or _name(elt) != t.id or not isinstance(elt, ast.Name):
            return False
        named = lambda n: isinstance(n, ast.Attribute) and n.attr == "name" and _name(n.value) == t.id  # noqa: E731
        if isinstance(e, ast.DictComp):
            return named(e.key)
        return any(isinstance(c, ast.Compare) and len(c.ops) == 1 and isinstance(c.ops[0], ast.Eq) and any(
            named(a) and (v := self.quiet(b)) is not None and v.kind == "name" for a, b in ((c.left, c.comparators[0]), (c.comparators[0], c.left))) for c in e.generators[0].ifs)  # fmt: skip

    def e_ListComp(self, e: Any) -> V | None:
        return self.comp(e, [e.elt])

    e_GeneratorExp = e_SetComp = e_ListComp

    def e_DictComp(self, e: ast.DictComp) -> V | None:
        return self.over(e) or self.comp(e, [e.key, e.value])

    def over(self, e: ast.DictComp) -> V | None:
        """``{k: f(v) for k, v in args.items()}``: the same names, each value made again."""
        g = e.generators[0]
        it = self.ev(g.iter)
        t = g.target
        if len(e.generators) != 1 or it is None:
            return None
        if it.kind == "lit" and isinstance(t, ast.Tuple) and len(t.elts) == 2 and _name(e.key) == _name(t.elts[0]) != "" and not g.ifs:
            v = e.value
            if isinstance(v, ast.Call) and (_name(v.func) == "dict" and len(v.args) == 1 or _name(v.func) == "copy"):
                v = v.args[0] if v.args else v.func.value
            if isinstance(v, ast.Name) and v.id == _name(t.elts[1]):  # a copy of a setting
                return self.x.lit(it, lambda n: [dict(a) if a is not OPAQUE else a for a in self.x.some(it, n)])
        if it.kind != "pairs" or not self.llmish(it.of):
            return obj("?") if it.kind == "each" and self.llmish(it.of) else None
        keep, env, n = self.conds, dict(self.env), self.n
        self.n = next(SERIAL)
        self.enter(t, self.turns(g.iter)[0])
        same = (k := self.quiet(e.key)) is not None and k.kind == "own"
        ops = []
        for c in g.ifs if same else ():
            self.ev(c)
            left = self.test(c, False)
            tidy = all(len(x) > 4 and x[0] == "other" for x in left)
            if left != (NEVER,):
                ops.append(self.op(V("own"), c, None, [self.rel, c.lineno], "tidy" if tidy else "lost", conds=keep + left))
        v = self.ev(e.value)
        if same and not (v is not None and all(o and o.kind == "arg" and isinstance(o.key, V) for _, o in opts(v))):
            ops.append(self.op(V("own"), e.value, v, [self.rel, e.value.lineno], conds=keep))
        out = phi([(c, twin(o, ops) if o and o.kind == "obj" else o) for c, o in opts(it.of)]) if same else obj("?")
        self.conds, self.n = keep, n
        self.reset(env)
        return out

    def e_Lambda(self, e: ast.Lambda) -> V | None:
        return V("fn", node=e, mod=self.mod, env=self.env, cls=self.cls, owner=self.owner)

    def toolish(self, e: ast.AST) -> bool:
        """The thing that is run looks a tool up, or is called one (a sub-graph can be given a tool's arguments too)."""
        v = self.env.get(e.id) if isinstance(e, ast.Name) else None
        return "tool" in (ast.unparse(e) + (ast.unparse(v.node) if v and v.kind == "expr" and v.node is not None else "")).lower()

    # ---- calls
    def merge(self, into: V | None, v: V | None, expr: ast.AST) -> None:
        keep, site = self.conds, [self.rel, expr.lineno]
        for c, d in opts(into):
            for c2, o in opts(v) if d is not None and d.kind == "obj" else ():
                self.conds = keep + c + c2
                if o is not None and o.kind == "obj" and o.base == "dict":
                    d.ops += [self.op(p.key, p.expr, p.value, p.site, p.kind, conds=self.conds + p.conds) for p in o.ops]
                elif o is not None and (o.kind == "human" or o.kind == "obj" and o.base == "human"):
                    d.ops.append(self.op("*", expr, o, site))
                else:
                    d.ops.append(self.op(None, expr, None, site, "lost"))
        self.conds = keep

    def e_Call(self, e: ast.Call) -> V | None:
        f = e.func
        sup = isinstance(f, ast.Attribute) and isinstance(f.value, ast.Call) and _name(f.value.func) == "super"
        base = self.ev(f.value) if isinstance(f, ast.Attribute) and not sup else None
        if base is None and isinstance(f, ast.Attribute) and not sup:
            base = self.x.outside(self.mod, f.value, self.fn)
        args = [self.ev(a) for a in e.args]
        kws = {k.arg: self.ev(k.value) for k in e.keywords}
        if base is None or base.kind != "phi":
            return self.call(e, base, args, kws)
        out, keep = [], self.conds
        for c, b in base.opts:
            self.conds = keep + c
            out.append((c, self.call(e, b, args, kws)))
        self.conds = keep
        return phi(out)

    def call(self, e: ast.Call, base: V | None, args: list, kws: dict) -> V | None:
        f, name = e.func, _name(e.func)
        every = [*args, *kws.values()]
        kind = base.kind if base else None
        site = [self.rel, e.lineno]
        first = args[0] if args else kws.get("input") or kws.get("tool_input")
        if name == "interrupt":
            return V("human")
        if kind == "tc" and name in ("get", "pop"):
            k = self.key(e.args[0]) if e.args else None
            return base.args if k == "args" else V("name") if k == "name" else None
        if kind == "kept":
            return obj("state") if name in ("get", "pop") and e.args and self.key(e.args[0]) == "args" else None
        if kind == "human":
            return base
        if kind == "field":
            return V("need", key=base.key) if name == "is_required" else V("default", key=base.key) if name == "get_default" else None
        if kind == "fields":
            return V("pairs", of=base) if name == "items" else V("each", of=base) if name == "keys" else V("field", key=self.key(e.args[0])) if name == "get" and e.args else base
        if kind == "lit":
            if name == "get" and e.args:
                return self.look(base, e.args[0], e.args[1] if len(e.args) > 1 else ast.Constant(None))
            if name == "copy":
                return base
            if name in ("items", "keys", "values"):
                return self.x.lit(base, lambda t: [tuple(getattr(a, name)()) if isinstance(a, dict) else OPAQUE for a in self.x.some(base, t)])
            if name not in READS:
                base.root.bad.append(self.conds)
                return self.look(base, e.args[0], None) if name == "setdefault" and e.args else None
            return None
        if name == "getattr" and first and len(e.args) > 1:
            k = self.key(e.args[1])
            if k == "tool_calls":
                return V("tcs", only=())
            if first.kind == "tool" and k in FIELDS:
                return V("fields")
        if name in ("set", "list", "tuple", "sorted", "frozenset") and first and first.kind in ("fields", "lit", "pairs", "each", "own"):
            return first
        if name in ("list", "sorted", "set", "tuple") and len(args) == 1 and self.llmish(first):
            return V("each", of=first)
        if kind == "tc" and name == "copy":
            return V("tc", args=base.args, only=base.only)
        if kind == "tcs" and name == "copy":
            return base
        if kind == "list":
            if name == "append" and args or name == "extend" and args:
                base.items.append((self.conds, args[0]))
            return base if name == "copy" else None
        if kind == "obj":
            if name == "copy":
                return twin(base)
            if name in ("items", "keys"):
                return V("pairs" if name == "items" else "each", of=base)
            if name == "update":
                for a, x in zip(args, e.args):
                    self.merge(base, a, x)
                for k in e.keywords:
                    if k.arg is None:
                        self.merge(base, kws[None], k.value)
                    else:
                        base.ops.append(self.op(k.arg, k.value, kws[k.arg], [self.rel, k.value.lineno]))
                return None
            if name in ("get", "pop", "setdefault") and e.args:
                k = self.key(e.args[0])
                got = V("arg", obj=base, key=k) if base.base != "human" else V("human")
                if name == "pop":
                    base.ops.append(self.op(k, None, None, site, "drop"))
                if name == "setdefault":
                    has = ("other", (id(e), self.n), True, f"{ast.unparse(e.args[0])} not in {ast.unparse(f.value)}")
                    base.ops.append(self.op(k, e.args[1] if len(e.args) > 1 else None, args[1] if len(args) > 1 else NONE, site, conds=(*self.conds, has)))
                return got
            if name in ("clear", "popitem", "__setitem__"):
                base.ops.append(self.op(None, e, None, site, "lost"))
            return None
        if kind == "map" and name in ("get", "pop"):
            return V("tool", names=base.names, maybe=True)
        if kind == "map" and name == "values":
            return V("tools", names=base.names)
        if name == "next" and first:
            if first.kind == "tcs":
                got = self.x.call(first.only)
                got.maybe = len(e.args) > 1
                return got
            if first.kind == "tools":
                return V("tool", names=first.names, maybe=len(e.args) > 1)
            if first.kind == "list":
                return self.item(first)
        if kind == "toolnode" and name in RUN:
            self.x.ran(V("tool", names=base.names), obj("?") if base.wraps else obj("llm"), self.conds, site)
            return None
        if kind == "toolfn" or kind == "tool" and name in DIRECT:
            whole = [k for k in e.keywords if k.arg is None]
            own = [self.op(k.arg, k.value, kws[k.arg], [self.rel, k.value.lineno]) for k in e.keywords if k.arg]
            if len(whole) == 1 and self.llmish(kws[None]):
                for c, o in opts(kws[None]):
                    self.x.ran(base, twin(o, own) if o and o.kind == "obj" else obj("?"), self.conds + c, site)
            else:
                self.x.ran(base, obj("?") if whole or e.args else obj("dict", own), self.conds, site)
            return None
        if name in RUN and isinstance(f, ast.Attribute):
            given = e.args[0] if e.args else next((k.value for k in e.keywords if k.arg in ("input", "tool_input")), None)
            if [self.start(e, base, c, o, given) for c, o in opts(first)].count(True):
                return None
        if name in ("dict", "copy", "deepcopy", "cast") and every and args:
            v = args[-1]
            if v is None and name == "dict" or v is not None and any(o and o.kind in ("obj", "tc") for _, o in opts(v)):
                return phi([(c, self.copied(name, o, e, kws)) for c, o in opts(v)])
            if v is not None and v.kind in ("tcs", "human", "map", "tools", "lit", "list"):
                return v
        if name == "dict" and not e.args and None not in kws:
            return obj("dict", [self.op(k.arg, k.value, kws[k.arg], [self.rel, k.value.lineno]) for k in e.keywords])
        if name in ("list", "tuple", "reversed", "sorted") and args and args[0] and any(o and o.kind in ("tcs", "tools", "consts", "list") for _, o in opts(args[0])):
            return args[0]
        if name == "ToolNode":
            t = first or kws.get("tools")
            return V("toolnode", names=t.names if t and t.kind == "tools" else None, wraps=any(k and "wrap" in k for k in kws))
        if name == "ToolCall" and not args and None not in kws:
            return self.made(ast.Dict(keys=[ast.copy_location(ast.Constant(k.arg), k.value) for k in e.keywords], values=[k.value for k in e.keywords]), list(kws.values()))
        if "tool_calls" in kws:
            self.x.rewritten(kws["tool_calls"], self, next(k.value for k in e.keywords if k.arg == "tool_calls"))
        got = self.follow(e, f, name, args, kws)
        if got is not NOTHING:
            return got
        if name not in SAFE and not name[:1].isupper():
            for v in every:  # code that cannot be read has the object in its hands
                for _, w in opts(v):
                    self.each(w.args if w and w.kind == "tc" else w, lambda o: o.ops.append(self.op(None, e, None, site, "lost")) if o.base == "llm" else None)
        return None

    @classmethod
    def idle(cls, v: V | None) -> bool:
        """Nothing in it that this pass follows."""
        return v is None or v.kind in ("const", "consts") or v.kind == "expr" and not v.llm or v.kind == "obj" and v.base == "dict" and not Fill.touched(v.ops) and all(cls.idle(o.value) for o in v.ops) or (
            v.kind == "tuple" and all(map(cls.idle, v.items)) or v.kind == "phi" and all(cls.idle(o) for _, o in v.opts))  # fmt: skip

    def copied(self, name: str, v: V | None, e: ast.Call, kws: dict) -> V | None:
        """``dict(args)``, ``copy.deepcopy(tool_call)``."""
        if v is not None and v.kind == "tc":
            return V("tc", args=v.args if name in ("copy", "dict", "cast") else phi([(c, twin(o) if o else o) for c, o in opts(v.args)]), only=v.only, new=True)
        if v is not None and v.kind not in ("obj", "expr"):
            return v
        if v is not None and v.kind == "obj" and name == "cast":
            return v
        out = twin(v) if v is not None and v.kind == "obj" else obj("?")
        if name == "dict":
            out.ops += [self.op(k.arg, k.value, kws[k.arg], [self.rel, k.value.lineno]) for k in e.keywords if k.arg]
        return out

    def start(self, e: ast.Call, tool: V | None, way: tuple, first: V | None, given: ast.AST | None) -> bool:
        """``x.invoke(first)`` with one of the things ``first`` can be: does it run a tool?"""
        known = tool is not None and tool.kind == "tool"
        site, conds = [self.rel, e.lineno], self.conds + way
        if not known and not (self.toolish(e.func.value) and first and (first.kind in ("tc", "human") or first.kind == "obj" and first.base in ("llm", "human", "state", "?"))):
            return False
        if first is None or first.kind in ("expr", "const", "arg"):
            o = obj("dict", [self.op("?", given, first, site)]) if given is not None else obj("?")
            if first and first.kind == "expr" and isinstance(first.node, (ast.Dict, ast.Call, ast.Name, ast.Attribute, ast.Subscript)) or first is None and isinstance(given, (ast.Name, ast.Attribute, ast.Call)):
                o = obj("?")  # a dict or a text: the code does not say
        elif first.kind == "tc":
            o, conds = first.args or obj("?"), conds + (first.only or ())
        elif first.kind == "human":
            o = obj("human", [self.op("*", first.node if first.node is not None and isinstance(given, ast.Name) else given, first, first.site or site, conds=conds)])
        else:
            o = first if first.kind == "obj" else obj("?")
        if known and tool.maybe:
            conds += (("other", ("none", tool), True, None),)  # it is there, or this line would fail
        for c, one in opts(o):
            self.x.ran(tool if known else V("tool", names=None), one if one is not None and one.kind == "obj" else obj("?"), conds + c, site)
        return True

    def follow(self, e: ast.Call, f: ast.AST, name: str, args: list, kws: dict) -> Any:
        """Into a project function, with what is known about its arguments."""
        got = self.env.get(f.id) if isinstance(f, ast.Name) else None
        env: dict = {}
        cls = owner = None
        if got is not None and got.kind == "fn":
            mod, fn, env, cls, owner = got.mod, got.node, dict(got.env), got.cls, got.owner
        elif isinstance(f, ast.Name) and f.id in self.env:
            return NOTHING
        else:
            hit = None
            if isinstance(f, ast.Attribute):
                sup = isinstance(f.value, ast.Call) and _name(f.value.func) == "super"
                if self.cls is not None and (sup or self.mine(f.value) and self.env.get(f.value.id) is None):
                    hit = self.x.method(self.cls, f.attr, self.owner if sup else None)
                    if hit is None:
                        return NOTHING
                    mod, fn, owner = hit
                    cls = self.cls
            if hit is None:
                hit = self.x.find(self.mod, f)
                if hit is None and isinstance(f, ast.Attribute):
                    hit = _self_method(self.p, self.mod, self.fn, f.attr) if _name(f.value) in ("self", "cls") else _by_method(self.p, self.mod, f)
                if not hit or not isinstance(hit[1], DEF):
                    return NOTHING
                mod, fn = hit
                cls = owner = self.x.home(mod, fn)
        if fn in self.stack or fn is self.fn or len(self.stack) >= DEPTH or self.x.left <= 0:
            return NOTHING
        every = [*args, *kws.values()]
        if not env and id(fn) not in self.x.matters and all(map(self.idle, every)):
            return None
        call = (id(fn), id(cls and cls[1]), id(self.x.open), *map(self.shape, every), *kws)
        if call in self.x.known and not env:
            return self.x.known[call]
        self.x.left -= 1
        a = fn.args
        names = [x.arg for x in a.posonlyargs + a.args]
        if names[:1] in (["self"], ["cls"]) and isinstance(f, ast.Attribute):
            names = names[1:]
        if any(isinstance(x, ast.Starred) for x in e.args) or len(args) > len(names) and not a.vararg:
            return NOTHING
        for n in names + [x.arg for x in a.kwonlyargs]:
            env[n] = None
        for n in ("self", "cls"):
            env.pop(n, None)
        given = {k: v for k, v in kws.items() if k}
        more = kws.get(None)
        if more is not None and more.kind == "obj" and more.base == "dict" and all(isinstance(o.key, str) for o in more.ops):
            given |= {o.key: o.value for o in more.ops}  # f(**kwargs), handed on
        named = [*names, *(x.arg for x in a.kwonlyargs)]
        env |= dict(zip(names, args)) | {k: v for k, v in given.items() if k in named}
        if a.kwarg is not None:
            env[a.kwarg.arg] = obj("dict", [Op(k, next((x.value for x in e.keywords if x.arg == k), None), v, [self.rel, e.lineno], ()) for k, v in given.items() if k not in named])
        for n, x in [*zip(names, e.args), *((k.arg, k.value) for k in e.keywords)]:
            if n in named and env.get(n) is None:
                env[n] = V("expr", node=x)
        w = Walk(self.x, mod, fn, env, self.conds, (*self.stack, self.fn), cls, owner)
        before = self.x.mark(), *map(self.size, every)
        ret = w.run()
        if before == (self.x.mark(), *map(self.size, every)):  # it changed nothing and ran nothing: the same the next time
            if all(map(self.idle, (o for _, o in opts(ret)))):
                ret = self.x.known[call] = None  # no more than a yes or no, or a text
            elif all(map(self.idle, every)) and ret.kind in ("lit", "tool", "tools", "map", "toolnode"):
                self.x.known[call] = ret
        return ret

    @classmethod
    def shape(cls, v: V | None) -> Any:
        if v is None or v.kind == "expr":
            return v is not None and bool(v.llm)
        if v.kind == "phi":
            return frozenset(cls.shape(o) for _, o in v.opts)
        return v.kind, v.base, v.names, repr(v.value) if v.kind == "const" else repr(v.values) if v.kind == "consts" else id(v) if v.kind in ("lit", "fn") else None

    @classmethod
    def size(cls, v: V | None) -> Any:
        return [(id(o.args), cls.size(o.args)) if o.kind == "tc" else (len(o.ops or ()), len(o.items or ())) for _, o in opts(v) if o is not None]


NOTHING = object()


class Unknown(Exception):
    """A setting that cannot be read from the source."""


class Fill:
    """Runs the walk for a model's graphs and turns what it saw into one answer per tool argument and user."""

    def __init__(self, p: Project, model: dict) -> None:
        self.p, self.model = p, model
        self.mods = {p.rel(m): m for m in p.files}
        self.tools = {t["name"]: t for t in model["tools"]}
        self.at: dict[tuple, str] = {}  # (file, function name) -> tool
        for t in model["tools"]:
            fn = t.get("func") or {}
            if fn.get("file"):
                self.at.setdefault((fn["file"], fn["qualname"].split(".")[-1], fn["line"]), t["name"])
        self.memo: dict[tuple, Any] = {}
        self.known: dict[tuple, V | None] = {}  # what a call to a function came to, when it did nothing else
        self.lines: dict[str, list[str]] = {}
        self.seen: dict[tuple, tuple] = {}
        self.classes: dict[int, tuple] = {}  # a method -> (module, its class)
        self.having: dict[str, list[tuple]] = {}  # a method or a setting -> the classes whose body has it
        self.open: ast.ClassDef | None = None  # a class that may stand for one of its subclasses
        self.changed: set[str] = set()  # names something is written into, set on an object, or called to change
        self.kept: set[str] = set()  # attributes set through ``self``
        self.settings: set[str] = set()  # names given a value in a class body
        for mod, t in p.trees.items():
            for n in ast.walk(t):
                if isinstance(n, ast.ClassDef):
                    self.classes |= {id(st): (mod, n) for st in n.body if isinstance(st, DEF)}
                    for st in n.body:
                        for x in [st.name] if isinstance(st, DEF) else map(_name, st.targets if isinstance(st, ast.Assign) else [st.target] if isinstance(st, ast.AnnAssign) else []):
                            self.having.setdefault(x, []).append((mod, n))
                    self.settings |= {_name(x) for st in n.body if isinstance(st, (ast.Assign, ast.AnnAssign)) and st.value is not None and not isinstance(st.value, ast.Constant) for x in (st.targets if isinstance(st, ast.Assign) else [st.target])}
                elif isinstance(n, ast.Subscript) and not isinstance(n.ctx, ast.Load):
                    self.changed.add(_name(n.value))
                elif isinstance(n, ast.Attribute) and not isinstance(n.ctx, ast.Load):
                    (self.kept if _name(n.value) == "self" else self.changed).add(n.attr)
                elif isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr not in READS:
                    self.changed.add(_name(n.func.value))
                elif isinstance(n, ast.AugAssign):
                    self.changed.add(_name(n.target))
                elif isinstance(n, ast.Global):
                    self.changed.update(n.names)
        self.matters = self.near()
        self.mute = False
        self.reset()

    def near(self) -> set[int]:
        """The functions worth a look when nothing known is handed to them: they, or what they call, deal with tools."""
        calls: dict[str, set[str]] = {}  # name -> the names called in the functions of that name
        ids: dict[str, list[int]] = {}
        todo: list[str] = []
        mine = {"tool_calls", "ToolNode", "ToolCall"} | {name for _, name, _ in self.at} | self.settings
        for t in self.p.trees.values():
            for fn in ast.walk(t):
                if isinstance(fn, DEF):
                    ids.setdefault(fn.name, []).append(id(fn))
                    calls.setdefault(fn.name, set())
                    hit = "tool" in fn.name.lower()
                    for n in ast.walk(fn):
                        if isinstance(n, (ast.Name, ast.Attribute)):
                            calls[fn.name].add(_name(n))
                            hit |= _name(n) in mine
                        elif isinstance(n, ast.keyword):
                            hit |= n.arg == "tool_calls"
                        elif isinstance(n, ast.Constant):
                            hit |= n.value == "tool_calls"
                        elif isinstance(n, ast.Call) and _name(n.func) in RUN and isinstance(n.func, ast.Attribute):
                            hit |= "tool" in ast.unparse(n.func.value).lower()
                        elif isinstance(n, ast.Return) and n.value is not None:
                            hit |= any(isinstance(q, (ast.Name, ast.Attribute)) and "tool" in _name(q).lower() for q in ast.walk(n.value))
                    if hit:
                        todo.append(fn.name)
        users: dict[str, list[str]] = {}
        for name, used in calls.items():
            for u in used & calls.keys():
                users.setdefault(u, []).append(name)
        seen = set(todo)
        while todo:
            for u in users.get(todo.pop(), ()):
                if u not in seen:
                    seen.add(u)
                    todo.append(u)
        return {i for n in seen for i in ids[n]}

    def reset(self) -> None:
        self.runs: list[dict] = []
        self.calls: list[V] = []
        self.changes: list[tuple] = []  # (conditions, arguments) of a call that is written back into the message
        self.made: list[tuple] = []  # (conditions, arguments) of a call the code writes itself
        self.tampered = False
        self.left = BUDGET

    def mark(self) -> tuple:
        return len(self.runs), len(self.calls), len(self.changes), len(self.made), self.tampered

    def call(self, only: tuple) -> V:
        """One tool call of the model, as it came."""
        v = V("tc", args=obj("llm"), only=tuple(only or ()))
        v.first = v.args
        self.calls.append(v)
        return v

    @staticmethod
    def union(names: list) -> frozenset | None:
        return None if None in names else frozenset().union(*names)

    def remake(self, tc: V, v: V | None, w: Walk, expr: ast.AST | None, site: list, conds: tuple) -> None:
        """``tool_call["args"] = v`` / ``{**tool_call, "args": v}`` (a new one: nothing else holds it yet)."""
        ways = []
        for c, o in opts(v):
            if o is not None and o.kind == "human":
                o = obj("human", [w.op("*", o.node if o.node is not None and isinstance(expr, ast.Name) else expr, o, o.site or site, conds=conds + c)])
            ways.append((c, o if o is not None and o.kind == "obj" else obj("?")))
        now = phi(ways) or obj("?")
        fresh = tc.new and not tc.set
        tc.set = True
        tc.args = now if fresh or not conds else phi([(conds, now), ((("any", (conds,), False),), tc.args)]) or obj("?")

    def rewritten(self, v: V | None, w: Walk, e: ast.AST | None = None) -> None:
        """A message gets new tool calls. Kept as they were: nothing. Changed, or edited by a person: one more way the
        arguments of a call can be. Written by the code and returned: a call that is not the model's. Anything else: it
        is not known what happens to the model's calls."""
        if self.mute:
            return
        if v is None and isinstance(e, ast.List):
            for x in e.elts:
                got = w.quiet(x)
                if got is not None and got.kind != "expr":
                    self.rewritten(got, w, x)
                elif not w.stored(x):
                    self.tampered = True
            return
        for c, o in opts(v):
            keep, w.conds = w.conds, w.conds + tuple(c)
            if o is None or o.kind not in ("tcs", "list", "tc"):
                self.tampered = True
            elif o.kind == "list":
                for c2, x in o.items:
                    inner, w.conds = w.conds, w.conds + tuple(c2)
                    self.rewritten(x, w)
                    w.conds = inner
            elif o.kind == "tc":
                for c2, args in opts(o.args) if o.new or o.args is not o.first else ():
                    conds = w.conds + tuple(c2) + (o.only or ())
                    if o.new and (o.fixed or args.base == "dict" and not self.touched(args.ops)):
                        if args.base == "dict" and o.only is not None and (w.into is None or w.into & w.outs):
                            self.made.append((conds, args))
                    else:
                        self.changes.append((conds, args))
            w.conds = keep

    def ran(self, tool: V, o: V, conds: tuple, site: list) -> None:
        if not self.mute:
            self.runs.append({"tools": tool.names, "obj": twin(o), "conds": conds, "site": site})

    # ---- classes and settings
    def home(self, mod: str, fn: ast.AST) -> tuple | None:
        return self.classes.get(id(fn))

    def mro(self, cls: tuple) -> list[tuple]:
        key = ("mro", id(cls[1]))
        if key not in self.memo:
            self.memo[key] = [cls]
            out = [cls]
            for b in cls[1].bases:
                hit = self.p.resolve(cls[0], b)
                if hit and isinstance(hit[1], ast.ClassDef):
                    out += self.mro(hit)
            last = {id(c): i for i, (_, c) in enumerate(out)}
            self.memo[key] = [x for i, x in enumerate(out) if last[id(x[1])] == i]
        return self.memo[key]

    def elsewhere(self, cls: tuple, name: str) -> bool:
        """The graph's own class is not known (a map drawn from source text), and a subclass has its own ``name``."""
        if self.open is not cls[1]:
            return False
        key = ("own", id(cls[1]), name)
        if key not in self.memo:
            self.memo[key] = any(c is not cls[1] and any(x is cls[1] for _, x in self.mro((m, c))) for m, c in self.having.get(name, ()))
        return self.memo[key]

    def method(self, cls: tuple, name: str, after: tuple | None = None) -> tuple | None:
        """(module, def, class) of ``self.name`` / ``super().name``."""
        line = self.mro(cls)
        if after is None and self.elsewhere(cls, name):
            return None
        if after is not None:
            line = line[next((i for i, (_, c) in enumerate(line) if c is after[1]), len(line)) + 1 :]
        for mod, c in line:
            for st in c.body:
                if isinstance(st, DEF) and st.name == name:
                    return None if any(_name(d) == "property" for d in st.decorator_list) else (mod, st, (mod, c))
        return None

    def setting(self, cls: tuple, attr: str) -> V | None:
        """``self.tools_by_name``, set once in the class, or a setting written in the class body."""
        key = ("set", id(cls[1]), attr)
        if self.elsewhere(cls, attr):
            return None
        if key in self.memo:
            return self.memo[key]
        self.memo[key] = None
        line = self.mro(cls)
        if attr in self.kept:
            vals = [(m, c, fn, n.value) for m, c in line for fn in c.body if isinstance(fn, DEF) for n in ast.walk(fn) if isinstance(n, (ast.Assign, ast.AnnAssign)) and n.value is not None and any(
                isinstance(t, ast.Attribute) and _name(t.value) == "self" and t.attr == attr for t in (n.targets if isinstance(n, ast.Assign) else [n.target]))]  # fmt: skip
            if len(vals) == 1:
                mod, _, fn, node = vals[0]
                self.memo[key] = self.shaped(Walk(self, mod, fn, {}, cls=cls), node, ("tool", "tools", "map", "toolnode"))
            return self.memo[key]
        for mod, c in line:
            for st in c.body:
                if isinstance(st, (ast.Assign, ast.AnnAssign)) and st.value is not None and any(_name(t) == attr for t in (st.targets if isinstance(st, ast.Assign) else [st.target])):
                    v = self.shaped(Walk(self, mod, st, {}), st.value, ("tool", "tools", "map", "toolnode"))
                    self.memo[key] = v or (self.literal(mod, st.value) if attr not in self.changed else None)
                    return self.memo[key]
        return None

    def shaped(self, w: Walk, node: ast.AST, kinds: tuple) -> V | None:
        """What an expression outside the code that is being walked stands for; what it runs does not count."""
        keep, self.mute = self.mute, True
        try:
            v = w.ev(node)
        finally:
            self.mute = keep
        return v if v and v.kind in kinds else None

    def literal(self, mod: str, node: ast.AST) -> V | None:
        try:
            val = self.plain(mod, node)
        except (Unknown, RecursionError, TypeError):
            return None
        v = V("lit", at=lambda t: [val], bad=[])
        v.root = v
        return v

    def lit(self, of: V, at: Any) -> V:
        return V("lit", at=at, root=of.root)

    def plain(self, mod: str, e: ast.AST, deep: int = 0) -> Any:
        """A setting's value, as far as it is written out; OPAQUE for an object in it."""
        if deep > 12:
            raise Unknown
        if isinstance(e, ast.Constant):
            return e.value
        if isinstance(e, ast.Dict):
            out: dict = {}
            for k, v in zip(e.keys, e.values):
                got = self.plain(mod, v, deep + 1)
                key = None if k is None else self.plain(mod, k, deep + 1)
                if key is OPAQUE or k is None and not isinstance(got, dict):
                    raise Unknown
                out |= got if k is None else {key: got}
            return out
        if isinstance(e, (ast.List, ast.Tuple, ast.Set)):
            return tuple(self.plain(mod, x, deep + 1) for x in e.elts)
        if isinstance(e, ast.Call):
            if isinstance(e.func, ast.Name) and e.func.id in ("dict", "frozenset", "set", "list", "tuple") and len(e.args) + len(e.keywords) <= 1 and not e.keywords:
                return self.plain(mod, e.args[0], deep + 1) if e.args else {} if e.func.id == "dict" else ()
            return OPAQUE
        if isinstance(e, (ast.Name, ast.Attribute)):
            c = self.p.const(mod, e)
            if c is not None:
                return c
            hit = self.p.resolve(mod, e)
            if hit and isinstance(hit[1], (ast.Assign, ast.AnnAssign)) and hit[1].value is not None and _name(e) not in self.changed:
                return self.plain(hit[0], hit[1].value, deep + 1)
            if hit and isinstance(hit[1], (*DEF, ast.ClassDef)):
                return OPAQUE
        raise Unknown

    def default(self, mod: str, e: ast.AST) -> Any:
        try:
            return self.plain(mod, e)
        except (Unknown, TypeError):
            return OPAQUE

    def some(self, v: V, t: str) -> list:
        """What a setting can be for tool ``t``."""
        if v.root.bad:
            if v.root.busy:
                raise Unknown
            v.root.busy = True
            try:
                if any(all(self.holds(q, self.tools[t], {}) is not False for q in c) for c in v.root.bad):
                    raise Unknown  # written into on a way that is possible for this tool
            finally:
                v.root.busy = False
        return v.at(t)

    def names(self, v: V, tool: dict) -> list | None:
        """The argument or tool names a setting can be; None: not known."""
        try:
            got = self.some(v, tool["name"])
        except (Unknown, TypeError, AttributeError, KeyError, IndexError):
            return None
        return None if any(x is OPAQUE for x in got) else list(dict.fromkeys(x for x in got if x.__hash__ is not None))

    # ---- names from outside a function
    def find(self, mod: str, e: ast.AST) -> tuple | None:
        key = ("find", id(e))
        if key not in self.memo:
            self.memo[key] = self.p.resolve(mod, e)
        return self.memo[key]

    def outside(self, mod: str, e: ast.AST, fn: ast.AST | None = None) -> V | None:
        if not isinstance(e, (ast.Name, ast.Attribute)):
            return None
        hit = self.find(mod, e)
        if hit is None and isinstance(e, ast.Attribute) and _name(e.value) == "self" and fn is not None:
            cls = self.home(mod, fn)
            return self.setting(cls, e.attr) if cls else None
        if not hit:
            return None
        key = (id(hit[1]), _name(e))
        if key not in self.memo:
            self.memo[key] = None
            self.memo[key] = self._outside(*hit, _name(e))
        return self.memo[key]

    def _outside(self, mod: str, node: ast.AST, name: str) -> V | None:
        t = self.tool_of(mod, node)
        if t:
            return V("tool", names=frozenset([t]))
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
            c = node.value
            if isinstance(c, ast.Call):  # StructuredTool.from_function(f), tool(f), Search()
                fns = [x for a in [*c.args, *(k.value for k in c.keywords), c.func] if (x := self.p.resolve(mod, a) if isinstance(a, (ast.Name, ast.Attribute)) else None)]
                named = {t for h in fns if (t := self.tool_of(*h))}
                if len(named) == 1:
                    return V("tool", names=frozenset(named))
            v = self.shaped(Walk(self, mod, node, {}), c, ("tool", "tools", "map", "toolnode", "const", "consts"))
            return v or (self.literal(mod, c) if name not in self.changed and isinstance(c, (ast.Dict, ast.List, ast.Tuple, ast.Set, ast.Call)) else None)
        return None

    def tool_of(self, mod: str, node: ast.AST) -> str | None:
        rel = self.p.rel(mod)
        for (file, name, line), tool in self.at.items():
            if file == rel:
                defs = [node] if isinstance(node, DEF) else [st for st in node.body if isinstance(st, DEF)] if isinstance(node, ast.ClassDef) else []
                for d in defs:
                    if d.name == name and min([d.lineno, *(x.lineno for x in d.decorator_list)]) <= line <= d.end_lineno:
                        return tool
        return None

    def source(self, t: dict) -> tuple | None:
        """(module, def) of a tool's function."""
        fn = t.get("func") or {}
        mod = self.mods.get(fn.get("file"))
        for n in ast.walk(self.p.trees[mod]) if mod else ():
            if isinstance(n, DEF) and n.name == fn["qualname"].split(".")[-1] and min([n.lineno, *(d.lineno for d in n.decorator_list)]) <= fn["line"] <= n.end_lineno:
                return mod, n
        return None

    def written(self, e: ast.AST, rel: str) -> str:
        """The expression as it is in the file (a longer one, or one over several lines, tidied)."""
        key = ("text", id(e))
        if key not in self.memo:
            self.memo[key] = self._written(e, rel)
        return self.memo[key]

    def _written(self, e: ast.AST, rel: str) -> str:
        mod = self.mods.get(rel)
        if mod and e.lineno == e.end_lineno:
            if mod not in self.lines:
                with open(self.p.files[mod], encoding="utf-8") as fh:
                    self.lines[mod] = fh.read().splitlines()
            line = self.lines[mod][e.lineno - 1].encode() if e.lineno <= len(self.lines[mod]) else b""
            text = line[e.col_offset : e.end_col_offset].decode(errors="ignore")
            try:
                if ast.dump(ast.parse(text, mode="eval").body) == ast.dump(e):
                    return text[:120]
            except SyntaxError:
                pass
        return ast.unparse(e)[:120]

    # ---- one graph
    def walk(self, fn_info: dict) -> tuple:
        """(runs, changes to the model's own calls, tool calls rewritten) of one node function."""
        line = fn_info["line"]
        mod = self.mods.get(fn_info["file"])
        fn = next((n for n in ast.walk(self.p.trees[mod]) if isinstance(n, (*DEF, ast.Lambda)) and min([n.lineno, *(d.lineno for d in getattr(n, "decorator_list", []))]) <= line <= n.end_lineno and (
            n.lineno == line or line in [d.lineno for d in getattr(n, "decorator_list", [])])), None) if mod else None  # fmt: skip
        if fn is None:
            return [], [], [], False
        owner = self.home(mod, fn)
        cls, self.open = owner, owner and owner[1]
        if owner and fn_info.get("cls"):  # the class of the object the graph was built from, not the one the code is in
            self.open = None
            file, at = fn_info["cls"]
            cls = next(((m, n) for m in [self.mods.get(file)] if m for n in ast.walk(self.p.trees[m]) if isinstance(n, ast.ClassDef) and n.lineno == at), owner)
        key = (id(fn), id(cls and cls[1]), self.open is None)
        if key not in self.seen:
            self.reset()
            w = Walk(self, mod, fn, {x.arg: None for x in fn.args.posonlyargs + fn.args.args + fn.args.kwonlyargs}, cls=cls, owner=owner)
            try:
                w.run()
            except RecursionError:
                self.tampered = True
            used = {id(r["obj"].of) for r in self.runs}
            mine = [(c, o) for v in self.calls if (v.args is not v.first or v.first.ops) and id(v.first) not in used for c, o in opts(v.args) if id(o) not in used]
            self.seen[key] = self.runs, self.changes + mine, self.made, self.tampered
        return self.seen[key]

    def graph(self, g: dict, agents: bool) -> list[tuple]:
        """[(tool, argument, answer, node)] of one graph."""
        out: list[tuple] = []
        bound = {t for n in g["nodes"] for e in n["events"] for t in e["extra"].get("tools") or []}
        runs: list[dict] = []
        changes: list[tuple] = []
        made: list[tuple] = []
        tampered = False
        boxes = [n for n in g["nodes"] if n["kind"] == "tools"]
        lib = {n["name"] for n in g["nodes"] if n["kind"] == "opaque"} & {"agent", "model"}
        if lib and boxes:  # create_agent / create_react_agent binds what its tool node runs
            others = {n["name"] for n in g["nodes"]} - lib - {b["name"] for b in boxes} - {"generate_structured_response"}
            if others or agents:
                tampered = True  # hooks and middleware can change a call
            bound |= {e["extra"].get("tool") for b in boxes for e in b["events"]}
        for b in boxes:
            names = frozenset(e["extra"].get("tool") for e in b["events"])
            runs.append({"tools": names, "obj": obj("?" if b.get("wraps") else "llm"), "conds": (), "site": None, "node": b["name"]})
        for n in g["nodes"]:
            if n.get("func"):
                r, c, own, t = self.walk(n["func"])
                made += [(*x, n["name"]) for x in own]
                runs += [{**x, "node": n["name"]} for x in r]
                changes += [(*x, n["name"]) for x in c]
                tampered |= t
        for name, tool in self.tools.items():
            seen = [k for k, a in tool["args"].items() if not a.get("injected")]
            mine = [r for r in runs if (r["tools"] is None or name in r["tools"]) and self.can(r["conds"], tool)]
            code = [r for r in mine if r["obj"].base == "dict" and not self.touched(r["obj"].ops)]
            for r in code if len(code) <= 6 else ():
                for k in tool["args"] if r["tools"] is not None else ():
                    got = self.answer(k, [r], [], tool, seen, True)
                    if got:
                        out.append((name, k, got, r["node"]))
            llm = [r for r in mine if r not in code]
            if name not in bound or not llm or tampered:
                continue
            told = [c[:2] for c in changes if self.can(c[0], tool)]
            else_ = [x for x in made if self.can(x[0], tool)]
            for k in seen:
                got = self.answer(k, llm, told, tool, seen)
                if got:
                    out.append((name, k, got, "·".join(dict.fromkeys(r["node"] for r in llm))))
                for conds, args, node in else_ if len(else_) <= 6 else ():
                    if (got := self.answer(k, [{**r, "conds": conds + r["conds"]} for r in llm], [((), args)], tool, seen, True)):
                        out.append((name, k, got, node))
        return out

    def can(self, conds: tuple, tool: dict) -> bool:
        """Could all of ``conds`` hold for this tool? Too many ways to try: yes."""
        self.leaves = 0
        try:
            return self.sat(list(dict.fromkeys(conds)), {}, tool)
        except TooMany:
            self.unsure = True
            return True

    def sat(self, conds: list, a: dict, tool: dict) -> bool:
        self.leaves += 1
        if self.leaves > LEAVES:
            raise TooMany
        a, todo = dict(a), conds
        while True:  # what follows on its own
            left, more = [], []
            for c in todo:
                got = self.holds(c, tool, a)
                if got is False:
                    return False
                if got is True:
                    continue
                if c[0] != "any":
                    a[got] = c[2]
                elif c[2]:
                    ways = [w for w in c[1] if all(self.holds(q, tool, a) is not False for q in w)]
                    more += ways[0] if len(ways) == 1 else []
                    left += [c] if len(ways) > 1 else []
                else:
                    for w in c[1]:
                        open_ = [q for q in w if self.holds(q, tool, a) is not True]
                        more += [flip(open_[0])] if len(open_) == 1 else []
                        left += [("any", (tuple(open_),), False)] if len(open_) > 1 and all(self.holds(q, tool, a) is not False for q in open_) else []
            if not more:
                break
            todo = left + more
        if not left:
            return True
        c, rest = left[0], left[1:]  # one of several: try each
        if c[2]:
            return any(self.sat([*rest, *w], a, tool) for w in c[1])
        return any(self.sat([*rest, flip(q)], a, tool) for q in c[1][0])

    def atoms(self, c: tuple) -> frozenset:
        """What a condition depends on."""
        key = ("atoms", id(c))
        if key not in self.memo:
            got = frozenset().union(*(self.atoms(q) for way in c[1] for q in way)) if c[0] == "any" else frozenset([(c[0], c[1])]) if c[0] not in ("name", "field", "need") or isinstance(c[1], V) else frozenset()
            self.memo[key] = got
            self.memo["keep", id(c)] = c
        return self.memo[key]

    def near_to(self, conds: tuple, ask: list) -> tuple:
        """Those of ``conds`` that say something about what ``ask`` depends on; to leave one out only allows for more."""
        about = frozenset().union(*map(self.atoms, ask))
        return tuple(sorted((c for c in dict.fromkeys(conds) if self.atoms(c) & about), key=lambda c: len(self.atoms(c))))

    def about(self, v: V, k: str, tool: dict, run: tuple) -> V:
        """The arguments with only what matters for ``k``, under what the run does not stand under anyway."""
        ops = []
        for o in v.ops:
            if self.hits(o, k, tool)[0]:
                new = Op(o.key, o.expr, o.value, o.site, tuple(c for c in o.conds if c not in run), o.kind, o.llm)
                new.n, new.all = o.n, o.conds
                ops.append(new)
        return obj(v.base, ops)

    def answer(self, k: str, runs: list[dict], changes: list[tuple], tool: dict, seen: list, code: bool = False) -> dict | None:
        """One argument over every run of the tool in a graph: who fills it, with what, on which condition; None: not sure."""
        self.leaves, self.only, self.tidy = 0, seen[0] if len(seen) == 1 else None, []
        changes, sent = list(changes), []
        ends: list[tuple] = []
        self.unsure = False
        if not code:
            for i, (c, v) in enumerate(changes):  # a call that is always changed is not the model's and the code's in turn
                v = self.about(v, k, tool, c)
                got = {e[0] for e in self.read(v, k, tool, (), [])}
                if got & {"op", "gone", "dyn"} and "llm" not in got and not self.told(c, (), tool):
                    return None
                if got - {"llm"}:
                    sent += c
                changes[i] = ((("other", ("sent", i), True, None),), v) if got - {"llm"} else None
            changes = [c for c in changes if c]
        for r in runs:
            v = self.about(r["obj"], k, tool, r["conds"])
            run = self.near_to(r["conds"], [c for o in v.ops for c in o.conds] + [c for _, w in changes for o in w.ops for c in o.conds])
            found = {(e[0], e[1] and e[1].n): e for e in self.read(v, k, tool, run, changes)}
            ends += [(*e, r) for e in found.values()]
        kinds = {e[0] for e in ends} - {"state"}  # who made a call that is kept in the state is told where it was made
        if self.unsure and len(kinds) > 1 or not kinds or "lost" in kinds or "absent" in kinds and not code:
            return None
        ops: dict[tuple, tuple] = {}
        for kind, o, r in ends:
            if kind == "op":
                ops.setdefault((self.written(o.expr, o.site[0]), tuple(o.site)), (o, r))
        gone = next(((o, r) for kind, o, r in ends if kind == "gone"), None)
        dyn = next((o for kind, o, _ in ends if kind == "dyn"), None)
        if code:
            if not ops or dyn:
                return {"who": "none"} if kinds == {"absent"} and not tool["args"][k].get("required") else None
        elif dyn and "llm" in kinds:
            return {"who": "maybe", "op": dyn}
        elif not ops and not gone:
            return None if dyn else {"who": "llm", **({"tidy": self.tidy[0].site} if self.tidy else {})}
        elif any(r["tools"] is None for r in runs) and len({r["node"] for r in runs}) > 1 and len({frozenset((e[0], e[1] and tuple(e[1].site)) for e in ends if e[2] is r) for r in runs}) > 1:
            return None  # which of these runs is this tool's is not known
        left = sorted(ops.values(), key=lambda x: x[0].n) or [gone]
        o, r = left[0]
        cond = None
        if kinds & ({"absent", "gone"} if code else {"llm"}):
            cond = self.told(o.all, r["conds"], tool) or self.told((*r["conds"], *sent), (), tool) or True
        more = list(dict.fromkeys(t for x, _ in left[1:] if (t := self.written(x.expr, x.site[0])) != self.written(o.expr, o.site[0])))
        return {"who": "code" if code else "both", "op": o, **({"cond": cond} if cond else {}), **({"more": more[:4]} if more else {}),
                **({"gone": True} if gone and not code else {}), **({"etc": True} if dyn or len(more) > 4 else {})}  # fmt: skip

    # ---- what an argument is, for every way the conditions can turn out
    def read(self, v: V | None, k: str, tool: dict, a: tuple, changes: list) -> Any:
        """(``llm`` | ``op`` | ``gone`` | ``dyn`` | ``lost`` | ``absent``, the write) for every way ``a`` leaves open."""
        if v is None or v.kind != "obj":
            yield "lost", None
            return
        for i in range(len(v.ops) - 1, -1, -1):  # the last write that holds, from the end
            o = v.ops[i]
            hit, extra = self.hits(o, k, tool)
            here = (*o.conds, *extra)
            if not hit or here and not self.can((*a, *here), tool):
                continue
            on = (*a, *here)
            same = o.value is not None and o.value.kind == "arg" and o.value.key == k and o.value.obj.base != "dict"  # handed on as it is
            if o.kind in ("same", "tidy") or o.kind == "drop" and isinstance(o.key, V) and o.key.kind == "own" and self.clean(o, tool):
                self.tidy += [o] if o.kind != "same" else []
                continue
            if same and any(p.n == o.n for p in o.value.obj.ops):
                continue
            if same:
                yield from self.read(o.value.obj, k, tool, on, changes)
            else:
                yield "lost" if o.kind == "lost" or o.kind == "set" and o.expr is None else "dyn" if hit == "dyn" else "gone" if o.kind == "drop" else "op", o
            if not here:
                return
            a = (*a, ("any", (here,), False))
            if not self.can(a, tool):
                return
        if v.base != "llm":
            yield {"dict": "absent", "state": "state"}.get(v.base, "lost"), None
            return
        for c, w in changes:  # what another node made of the call before it ran
            if self.can((*a, *c), tool):
                yield from self.read(w, k, tool, (*a, *c), [])
        if not any(not c for c, _ in changes):
            yield "llm", None

    def clean(self, o: Op, tool: dict) -> bool:
        """Taken out only for what its own value is (``if args[k] is None: del args[k]``)."""
        left = [c for c in o.conds if self.holds(c, tool, {}) is not True]
        return any(len(c) > 4 for c in left) and o.key.kind == "own"

    def hits(self, o: Op, k: str, tool: dict) -> tuple:
        """Is this write one into argument ``k``? (yes / no / ``dyn``: the name is only known at run time, what it depends on)"""
        if o.key is None:
            return "dyn", ()
        if isinstance(o.key, str):
            return o.key in (k, "*") or o.key == "?" and self.only == k, ()
        if o.key.kind == "own":
            return True, ()
        got = self.names(o.key, tool)
        return ("dyn", ()) if got is None else (k in got, () if len(got) == 1 else (("other", ("name", o.n, k), True, None),))

    # ---- conditions
    def holds(self, c: tuple, tool: dict, a: dict) -> Any:
        """True, False, or what has to be assumed first."""
        kind, x = c[0], c[1]
        got: Any = None
        if kind == "name":
            got = tool["name"] in x
        elif kind in ("field", "need"):
            names = [x] if isinstance(x, str) else self.names(x, tool)
            each = {(n in tool["args"]) and (kind == "field" or bool(tool["args"][n].get("required"))) for n in names or ()}
            got = each.pop() if len(each) == 1 else None
        elif kind == "lit":
            try:
                each = {self.fits(v, c[4], tool["name"]) for v in self.some(x, tool["name"])}
                got = (False if c[4] in ("turn", "is") else None) if not each else True if c[4] == "turn" else each.pop() if len(each) == 1 else None
            except (Unknown, TypeError, AttributeError, KeyError, IndexError):
                got = None
        elif kind == "has":
            if all(self.holds(n, tool, a) is True for n in x.only):
                got = True
        elif kind == "any":
            wait = None
            for way in x:
                each = [r for q in way if (r := self.holds(q, tool, a)) is not True]
                if not each:
                    return c[2]
                wait = wait if False in each else each[0]
            return wait if wait is not None else not c[2]
        if got is None:
            token = (kind, x, c[4]) if kind == "lit" else (kind, x)
            if token not in a:
                return token
            got = a[token]
        return got == c[2]

    @staticmethod
    def fits(v: Any, how: str, name: str) -> bool | None:
        if how == "in":
            return None if v is OPAQUE else name in v
        if how == "is":
            return None if v is OPAQUE else v == name
        return v is not None if how == "some" else True if how == "turn" else bool(v)

    def told(self, conds: tuple, run: tuple, tool: dict) -> str | None:
        """The conditions of a write that the run itself does not stand under, as code."""
        left = [c for c in dict.fromkeys(conds) if c not in run and text(c) and self.holds(c, tool, {}) is not True and self.can((*self.near_to(run, [c]), flip(c)), tool)]
        for c in list(left) if 1 < len(left) <= 6 else ():  # one that the others and the run already say
            rest = [x for x in left if x is not c]
            if not self.can((*self.near_to(run, [c]), *rest, flip(c)), tool):
                left = rest
        first = [c for c in left if not text(c).startswith("not ") and text(c) != "예외가 없을 때"]
        return " and ".join(dict.fromkeys(text(c) for c in first or left)) or None

    @staticmethod
    def touched(ops: list[Op]) -> bool:
        """The model's arguments are used in what the code passes."""
        return any(o.llm or o.value and o.value.kind == "human" for o in ops)


def attach(model: dict, p: Project) -> None:
    """``tools[].args[].fill`` and ``tools[].fill_users`` (the graphs that use the tool)."""
    if not model.get("tools"):
        return
    x = Fill(p, model)
    agents = any(isinstance(n, ast.Call) and _name(n.func) in ("create_agent", "create_react_agent") and any(k.arg in ("middleware", "post_model_hook", "pre_model_hook") for k in n.keywords)
                 for t in p.trees.values() for n in ast.walk(t))  # fmt: skip
    rows: dict[tuple, dict] = {}
    users: dict[str, set] = {}
    for g in model["graphs"]:
        for name, k, got, node in x.graph(g, agents):
            o = got.pop("op", None)
            if o is not None:
                got |= {"site": o.site} | ({"expr": _shown(k, x.written(o.expr, o.site[0]))} if o.expr is not None and o.kind != "drop" else {})
                if "more" in got:
                    got["more"] = [_shown(k, m) for m in got["more"]]
            row = rows.setdefault((name, k, repr(sorted(got.items(), key=str))), {**got, "by": []})
            if (user := f"{g['id']} › {node}") not in row["by"]:
                row["by"].append(user)
    for t in model["tools"]:
        users[t["name"]] = {w.split(" › ")[0] for w in [*t["bound_by"], *t["called_by"]]}
    for (name, k, *_), row in rows.items():
        x.tools[name]["args"][k].setdefault("fill", []).append(row)
    for t in model["tools"]:
        t["fill_users"] = sorted(users[t["name"]])
        for a in t["args"].values():
            if a.get("injected"):
                a.pop("fill", None)
        hit = x.source(t)
        for q in hit[1].args.posonlyargs + hit[1].args.args + hit[1].args.kwonlyargs if hit else ():
            if q.annotation is None:
                continue
            ann, metas = _annotated(q.annotation)
            mark = next((m for m in metas if "Injected" in ast.unparse(m)), None)
            lib = next((n for n in ast.walk(ann) if _name(n) in ("ToolRuntime", "RunnableConfig")), None)
            a = t["args"].get(q.arg)
            if (lib is not None or mark is not None) and a is None:  # not in the tool's schema at all
                a = t["args"][q.arg] = {"type": ast.unparse(ann)[:80], "required": False, "injected": True}
            how = lib if lib is not None else mark
            if a and a.get("injected") and _name(getattr(how, "func", how)) != "InjectedToolArg":  # that one only hides it from the model
                a["fill"] = [{"who": "code", "expr": ast.unparse(how)[:120], "site": [p.rel(hit[0]), q.lineno], "by": []}]


def _demo() -> None:
    import os
    import re
    import tempfile

    src = '''from langgraph.types import interrupt
def find(city: str, nights: int = 1, user_id: str = "", hint: Annotated[int, InjectedToolArg] = 3, st: Annotated[dict, InjectedState] = None): ...
def plain(state):
    for tc in state["messages"][-1].tool_calls:
        shown = {**tc["args"], "city": "***"}
        print(shown)
        find.invoke(tc["args"])
def change(state):
    for tc in state["messages"][-1].tool_calls:
        args = tc["args"]
        if tc["name"] == "find":
            if state["closed"] and not state["admin"]:
                continue  # so the call never runs without the next line
            args["user_id"] = state["user_id"]
        if not args.get("nights"):
            args["nights"] = 2
        if tc["name"].startswith("book_") or "hotel" in tc["name"]:
            args["city"] = state["city"]
        find.invoke(args)
def names(state):
    for tc in state["messages"][-1].tool_calls:
        args = dict(tc["args"])
        for k in state["keys"]:
            args[k] = state[k]
        find.invoke(args)
def person(state):
    for tc in state["messages"][-1].tool_calls:
        answer = interrupt(tc)
        if answer["type"] == "accept":
            find.invoke(tc["args"])
        elif answer["type"] == "edit":
            find.invoke(answer["args"])
def direct(state):
    find.invoke({"city": state["city"], "nights": 3})  # and no user_id
class Failure(Exception): ...
class Base:
    pick = {}
    def fill(self, tool, given, state):
        args = {k: v for k, v in given.items() if v is not None}
        fields = tool.args_schema.model_fields
        if "user_id" in fields:
            args["user_id"] = state.user_id
        name = self.pick.get(tool.name)
        if name and name in fields:
            args[name] = self.chosen(state)
        return args
    def ready(self, tool, given, state):
        try:
            return self.fill(tool, given, state), None
        except Failure as e:
            return {}, str(e)
    def run(self, tool, args):
        return tool.invoke(args)
    def execute(self, state):
        for tc in state.messages[-1].tool_calls:
            tool = {t.name: t for t in self.tools}.get(tc["name"])
            args, error = self.ready(tool, tc["args"], state)
            if error is not None:
                continue
            self.run(tool, args)
class Trip(Base):
    tools = [find]
    pick = {"find": "nights"}
'''
    line = {n: i for i, ln in enumerate(src.split("\n"), 1) for n in re.findall(r"^ *(?:def|class) (\w+)", ln)}
    llm = {"name": "ask", "kind": "function", "func": None, "events": [{"kind": "llm", "extra": {"tools": ["find"]}}]}

    def graph(n: str) -> dict:
        node = {"name": n, "kind": "function", "func": {"file": "m.py", "line": line.get(n), "qualname": n}, "events": []}
        if n in ("execute", "subclass"):  # "subclass": which class the graph was built from is not known
            node["func"] |= {"line": line["execute"], **({"cls": ["m.py", line["Trip"]]} if n == "execute" else {})}
        return {"id": n, "nodes": [node] if n == "direct" else [llm, node]}

    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, "m.py"), "w") as fh:
            fh.write(src)
        args = {"city": {"required": True}, "nights": {"required": False}, "user_id": {"required": False}, "hint": {"injected": True}}
        ways = ["plain", "change", "names", "person", "direct", "execute", "subclass"]
        m = {"graphs": [graph(n) for n in ways], "tools": [
            {"name": "find", "args": args, "bound_by": [f"{n} › ask" for n in ways], "called_by": [], "func": {"file": "m.py", "line": 2, "qualname": "find"}}]}  # fmt: skip
        attach(m, Project(d))
        got: dict = {}
        for k, a in m["tools"][0]["args"].items():
            for f in a.get("fill", []):
                for w in f["by"] or ["*"]:
                    got.setdefault(w.split(" ")[0], {})[k] = (f["who"], f.get("expr"), f.get("cond"))
        same = ("llm", None, None)
        assert got == {
            "plain": {"city": same, "nights": same, "user_id": same},  # the masked copy is only printed
            "change": {"city": same, "nights": ("both", "2", 'not args.get("nights")'), "user_id": ("both", 'state["user_id"]', None)},
            "person": {k: ("both", 'answer["args"]', 'answer["type"] == "edit"') for k in ("city", "nights", "user_id")},
            "direct": {"city": ("code", 'state["city"]', None), "nights": ("code", "3", None), "user_id": ("none", None, None)},
            "*": {"st": ("code", "InjectedState", None)},  # InjectedToolArg alone does not say who fills it
                    "names": {k: ("maybe", "state[k]", None) for k in ("city", "nights", "user_id")},  # which one the code writes is only known when it runs
            "execute": {"city": same, "nights": ("both", "self.chosen(state)", None), "user_id": ("both", "state.user_id", None)},  # through methods, with the class's own settings
            "subclass": {k: ("maybe", "self.chosen(state)", None) for k in ("city", "nights")} | {"user_id": ("both", "state.user_id", None)},
        }, got
    print("toolfill ok")


if __name__ == "__main__":
    _demo()
