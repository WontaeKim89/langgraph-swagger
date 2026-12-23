"""Who fills each tool argument: the model, the code, or the model and then the code.

For every graph that uses a tool, the code between the model's tool call and the tool's run is walked in order, and the
argument object itself is followed: ``args = tc["args"]`` is the same object, ``dict(args)`` is a copy, so a copy that
is masked for a log or used as a cache key changes nothing. What is written into the object on its way becomes the
answer, with its line and whether a condition decides it. The name of an argument alone never proves anything.

``args[k]["fill"]`` = ``[{who: "llm" | "code" | "both", expr, site, cond, by: ["graph › node"]}]``, one entry per
different answer. No way from the call to the run was found, a name that is only known at run time, code that cannot be
followed: no entry.
"""

from __future__ import annotations

import ast
from typing import Any

from langgraph_swagger.api_request import DEF, _annotated, _name, _shown
from langgraph_swagger.static import Project, _by_method, _self_method

RUN = {"invoke", "ainvoke", "run", "arun"}
DIRECT = {"func", "coroutine", "_run", "_arun"}
FIELDS = {"args", "args_schema", "tool_call_schema", "get_input_schema", "input_schema"}
SAFE = {"print", "len", "str", "repr", "sorted", "list", "tuple", "set", "bool", "dumps", "append", "extend", "add", "format", "isinstance",
        "type", "debug", "info", "warning", "error", "exception", "log", "interrupt", "any", "all", "min", "max", "sum", "hash", "join", "write",
        "enumerate", "zip", "pformat", "pprint", "writer", "get_stream_writer", "keys", "values", "items", "get", "startswith", "hexdigest"}  # fmt: skip
DEPTH, BUDGET = 6, 300


class V:
    """What a name stands for. ``kind``: tcs (the model's tool calls), tc (one), name (its tool's name), obj (an argument
    dict), arg (one value of it), human (an interrupt's answer), tool, tools, map, toolnode, fields, const, expr, fn."""

    def __init__(self, kind: str, **kw: Any) -> None:
        self.kind = kind
        self.__dict__.update(kw)

    def __getattr__(self, k: str) -> Any:  # a field this kind does not have
        if k.startswith("__"):
            raise AttributeError(k)
        return None


class Op:
    """One write into an argument dict. key: None = a name only known at run time, ``*`` = all of them, ``?`` = the
    only one. llm: the model's own arguments are part of what is written."""

    def __init__(self, key: str | None, expr: ast.AST | None, value: V | None, site: list, conds: tuple, kind: str = "set", llm: bool = False) -> None:
        self.key, self.expr, self.value, self.site, self.conds, self.kind, self.llm = key, expr, value, site, conds, kind, llm


def obj(base: str, ops: list | None = None, shared: bool = False) -> V:
    """base: ``llm`` (the model's arguments), ``dict`` (written out in the code), ``human``, ``?``."""
    return V("obj", base=base, ops=list(ops or []), shared=shared)


class Walk:
    def __init__(self, x: Fill, mod: str, fn: ast.AST, env: dict, conds: tuple = (), stack: tuple = ()) -> None:
        self.x, self.p, self.mod, self.fn, self.env, self.conds, self.stack = x, x.p, mod, fn, env, conds, stack
        self.at: dict[str, tuple] = {}  # name -> the conditions it was bound under
        self.rets: list[V | None] = []
        self.rel = self.p.rel(mod)

    def run(self) -> V | None:
        if isinstance(self.fn, ast.Lambda):
            return self.ev(self.fn.body)
        self.block(self.fn.body)
        got = [r for r in self.rets if r is not None]
        return got[0] if len(got) == len(self.rets) and got and all(r is got[0] or r.kind == got[0].kind != "obj" and r.kind != "tc" for r in got) else (
            got[0] if len(got) == 1 == len(self.rets) else None)  # fmt: skip

    def op(self, key: str | None, expr: ast.AST | None, value: V | None, site: list, conds: tuple, kind: str = "set") -> Op:
        if isinstance(expr, ast.Name) and value is not None and value.shown is not None:
            expr, site = value.shown, [self.rel, value.shown.lineno]
        return Op(key, expr, value, site, conds, kind, self.mentions(expr))

    def mentions(self, e: ast.AST | None) -> bool:
        """The model's own arguments are somewhere in this expression."""
        for n in ast.walk(e) if e is not None else ():
            if isinstance(n, (ast.Name, ast.Subscript, ast.Attribute)) and (v := self.quiet(n)) is not None:
                if v.kind == "arg" and v.obj.base == "llm" or v.kind == "obj" and v.base == "llm" or v.kind == "expr" and v.llm:
                    return True
        return False

    # ---- statements
    def block(self, body: list) -> None:
        keep = self.conds
        for st in body:
            self.stmt(st)
            if isinstance(st, ast.If) and not st.orelse and isinstance(st.body[-1], (ast.Continue, ast.Return, ast.Raise, ast.Break)):
                self.conds += self.test(st.test, False)  # the rest runs only when the test was false
        self.conds = keep

    def under(self, conds: tuple, body: list) -> None:
        keep, self.conds = self.conds, self.conds + conds
        self.block(body)
        self.conds = keep

    def stmt(self, st: ast.AST) -> None:
        if isinstance(st, DEF):
            self.env[st.name] = V("fn", node=st, mod=self.mod, env=self.env)
        elif isinstance(st, ast.Assign):
            v = self.ev(st.value)
            for t in st.targets:
                self.bind(t, v, st.value)
        elif isinstance(st, ast.AnnAssign):
            if st.value is not None:
                self.bind(st.target, self.ev(st.value), st.value)
        elif isinstance(st, ast.AugAssign):
            v, t = self.ev(st.value), self.ev(st.target) if isinstance(st.target, ast.Name) else None
            if t and t.kind == "obj":
                self.merge(t, v, st.value)
            elif isinstance(st.target, (ast.Subscript, ast.Attribute)):
                self.bind(st.target, None, st.value)
        elif isinstance(st, ast.Return):
            self.rets.append(self.ev(st.value) if st.value is not None else None)
        elif isinstance(st, ast.Expr):
            self.ev(st.value)
        elif isinstance(st, ast.Delete):
            for t in st.targets:
                if isinstance(t, ast.Subscript) and (b := self.ev(t.value)) and b.kind == "obj":
                    b.ops.append(self.op(self.key(t.slice), None, None, [self.rel, st.lineno], self.conds, "drop"))
        elif isinstance(st, ast.If):
            self.ev(st.test)
            self.under(self.test(st.test, True), st.body)
            self.under(self.test(st.test, False), st.orelse)
        elif isinstance(st, (ast.For, ast.AsyncFor)):
            for env in self.turns(st.iter):
                self.under(self.enter(st.target, env), st.body)
            self.block(st.orelse)
        elif isinstance(st, ast.While):
            self.ev(st.test)
            self.block(st.body)
        elif isinstance(st, (ast.With, ast.AsyncWith)):
            for i in st.items:
                self.ev(i.context_expr)
            self.block(st.body)
        elif isinstance(st, ast.Try):
            self.block(st.body)
            for h in st.handlers:
                self.under((("other", id(h), True, "예외가 났을 때"),), h.body)
            self.block(st.orelse)
            self.block(st.finalbody)
        elif isinstance(st, ast.Match):
            v = self.ev(st.subject)
            for c in st.cases:
                lits = [x.value.value for x in ast.walk(c.pattern) if isinstance(x, ast.MatchValue) and isinstance(x.value, ast.Constant)]
                self.under((("name", frozenset(lits), True),) if v and v.kind == "name" and lits else (("other", id(c), True, f"case {ast.unparse(c.pattern)}"),), c.body)

    def turns(self, it: ast.AST) -> list[Any]:
        """What a loop's target gets each turn. A short list written in the code is walked item by item."""
        if isinstance(it, (ast.Tuple, ast.List)) and len(it.elts) <= 12:
            return [(self.listed(e), e) for e in it.elts]
        if isinstance(it, ast.Call) and _name(it.func) == "items" and isinstance(it.func, ast.Attribute):
            d = it.func.value
            if isinstance(d, ast.Name) and isinstance(self.env.get(d.id), V) and self.env[d.id].node is not None:
                d = self.env[d.id].node
            if isinstance(d, ast.Dict) and len(d.keys) <= 12 and None not in d.keys:
                self.ev(d)
                return [((self.ev(k), k), (self.listed(v), v)) for k, v in zip(d.keys, d.values)]
        if isinstance(it, ast.Call) and _name(it.func) in ("enumerate", "zip"):
            got = [self.ev(a) for a in it.args]
            got = ([None] if _name(it.func) == "enumerate" else []) + got
            return [tuple((self.item(v), None) for v in got)]
        v = self.ev(it)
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
        if v.kind == "tcs":
            return self.x.call(v.only or ())
        return V("tool", names=v.names) if v.kind == "tools" else V("expr") if v.kind == "human" else None

    def enter(self, target: ast.AST, got: Any) -> tuple:
        """Bind a loop's target; the conditions its item stands under."""
        only: tuple = ()
        if isinstance(target, (ast.Tuple, ast.List)) and isinstance(got, tuple) and got and isinstance(got[0], tuple):
            for t, g in zip(target.elts, got):
                only += self.enter(t, g)
            return only
        v = got[0] if isinstance(got, tuple) and (got[0] is None or isinstance(got[0], V)) else None
        for t in target.elts if isinstance(target, (ast.Tuple, ast.List)) else [target]:
            if isinstance(t, ast.Name):
                self.env[t.id] = v if t is target else None
                self.at.pop(t.id, None)
        return v.only or () if v and v.kind == "tc" else ()

    def bind(self, t: ast.AST, v: V | None, expr: ast.AST) -> None:
        site = [self.rel, t.lineno]
        if isinstance(t, ast.Name):
            old, was = self.env.get(t.id), self.at.get(t.id)
            if v is None:
                v = V("expr", node=expr, llm=self.mentions(expr))
            elif v.kind == "human" and not isinstance(expr, ast.Name):
                v = V("human", node=expr, site=site)
            if was is not None and was[: len(self.conds)] != self.conds:  # rebound in a branch: afterwards it can be one or the other
                v = self.either(old, was, v, expr, site) if old else obj("?")
            self.env[t.id], self.at[t.id] = v, self.conds
        elif isinstance(t, ast.Subscript):
            b = self.ev(t.value)
            if b and b.kind == "obj":
                b.ops.append(self.op(self.key(t.slice), expr, v, site, self.conds))
            elif b and b.kind == "tc":
                k = self.key(t.slice)
                if k == "args" or k is None:
                    self.x.remake(b, v if k else None, self, expr, site)
        elif isinstance(t, ast.Attribute):
            if t.attr == "tool_calls" and not (v and v.kind == "tcs"):
                self.x.tampered = True
            b = self.ev(t.value)
            if b and b.kind == "tc" and t.attr == "args":
                self.x.remake(b, v, self, expr, site)
        elif isinstance(t, (ast.Tuple, ast.List)):
            for e in t.elts:
                if isinstance(e, ast.Name):
                    self.env[e.id] = None

    def either(self, a: V, was: tuple, b: V | None, expr: ast.AST, site: list) -> V | None:
        """One name, two values: the arguments with what either branch does to them."""
        if b is a:
            return a
        if a.kind == "human" and b and b.kind == "obj" and b.base != "human":
            a, b, expr = b, a, None
        if a.kind != "obj":
            return b if a.kind == (b.kind if b else None) and a.kind in ("tool", "expr") and a.names == b.names else None
        human = b is not None and (b.kind == "human" or b.kind == "obj" and b.base == "human")
        if human:
            out = obj(a.base, a.ops)
            node = b.node if b.node is not None else expr
            out.ops.append(self.op("*", node, b, b.site or site, self.conds if expr is not None else was))
            return out
        if b is not None and b.kind == "obj" and b.base == a.base:
            return obj(a.base, a.ops + [o for o in b.ops if o not in a.ops])
        return obj("?")

    # ---- conditions
    def test(self, e: ast.AST, yes: bool) -> tuple:
        """A test as conditions: which tool the call is for, whether the tool has a field, or anything else (its text)."""
        if isinstance(e, ast.UnaryOp) and isinstance(e.op, ast.Not):
            return self.test(e.operand, not yes)
        if isinstance(e, ast.BoolOp) and isinstance(e.op, ast.And if yes else ast.Or):
            return tuple(c for v in e.values for c in self.test(v, yes))
        if isinstance(e, ast.BoolOp):
            got = [self.test(v, yes) for v in e.values]
            if all(len(g) == 1 and g[0][0] == "name" and g[0][2] == yes for g in got):
                names = [g[0][1] for g in got]
                return (("name", frozenset().union(*names), True),) if yes else (("name", frozenset().union(*names), False),)
        if isinstance(e, ast.Compare) and len(e.ops) == 1:
            op, a, b = e.ops[0], self.quiet(e.left), self.quiet(e.comparators[0])
            pos = yes == isinstance(op, (ast.Eq, ast.In, ast.Is))
            if isinstance(op, (ast.Eq, ast.NotEq)):
                if b and b.kind == "name":
                    a, b = b, a
                if a and a.kind == "name" and b and b.kind == "const":
                    return (("name", frozenset([b.value]), pos),)
            if isinstance(op, (ast.In, ast.NotIn)):
                if a and a.kind == "name" and b and b.kind == "consts":
                    return (("name", frozenset(b.values), pos),)
                if a and a.kind == "name" and b and b.kind in ("map", "tools"):
                    return ()
                if a and a.kind == "const" and b and b.kind == "fields":
                    return (("field", a.value, pos),)
        text = self.x.written(e, self.rel)
        return (("other", id(e), yes, text if yes else f"not ({text})" if isinstance(e, (ast.BoolOp, ast.Compare)) else f"not {text}"),)

    def quiet(self, e: ast.AST) -> V | None:
        keep, self.x.mute = self.x.mute, True
        try:
            return self.ev(e)
        finally:
            self.x.mute = keep

    def key(self, e: ast.AST) -> str | None:
        v = self.quiet(e)
        k = v.value if v and v.kind == "const" else self.p.const(self.mod, e)
        return k if isinstance(k, str) else None

    # ---- expressions
    def ev(self, e: ast.AST | None) -> V | None:
        if e is None:
            return None
        f = getattr(self, "e_" + type(e).__name__, None)
        if f:
            return f(e)
        for c in ast.iter_child_nodes(e):
            if isinstance(c, ast.expr):
                self.ev(c)
        return None

    def e_Constant(self, e: ast.Constant) -> V | None:
        return V("const", value=e.value) if isinstance(e.value, str) else None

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
        return v

    def e_Attribute(self, e: ast.Attribute) -> V | None:
        if e.attr == "tool_calls":
            self.ev(e.value)
            return V("tcs", only=())
        b = self.ev(e.value)
        if b is None:
            return self.x.outside(self.mod, e, self.fn)
        if b.kind == "tc":
            return b.args if e.attr == "args" else V("name") if e.attr == "name" else None
        if b.kind == "human":
            return b
        if b.kind in ("tool", "fields"):
            return b if b.kind == "fields" else V("fields") if e.attr in FIELDS else V("name") if e.attr == "name" else V("toolfn", names=b.names) if e.attr in DIRECT else None
        return None

    def e_Subscript(self, e: ast.Subscript) -> V | None:
        b = self.ev(e.value)
        if not isinstance(e.slice, ast.Slice):
            self.ev(e.slice)
        k = self.key(e.slice) if not isinstance(e.slice, ast.Slice) else None
        if k == "tool_calls":
            return V("tcs", only=())
        if b is None:
            return None
        if b.kind == "tcs":
            return b if isinstance(e.slice, ast.Slice) else self.x.call(b.only)
        if b.kind == "tc":
            return b.args if k == "args" else V("name") if k == "name" else None
        if b.kind == "obj":
            return b if b.base == "human" else V("arg", obj=b, key=k)
        if b.kind == "map":
            return V("tool", names=b.names)
        return b if b.kind in ("human", "fields") else None

    def e_Dict(self, e: ast.Dict) -> V | None:
        out, call, names = None, None, []
        rows = []
        for k, v in zip(e.keys, e.values):
            got = self.ev(v)
            if k is None:
                if got and got.kind == "tc":
                    call = got
                elif got and got.kind == "obj":
                    out = obj(got.base, (out.ops if out else rows) + got.ops) if out is None or got.base == out.base else obj("?")
                    rows = []
                elif got and got.kind == "human":
                    out = obj("human", [self.op("*", v, got, [self.rel, v.lineno], self.conds)])
                else:
                    (out.ops if out else rows).append(self.op(None, v, None, [self.rel, v.lineno], self.conds))
                continue
            self.ev(k)
            key = self.key(k)
            if got and got.kind == "tool":
                names.append(got.names)
            (out.ops if out else rows).append(self.op(key, v, got, [self.rel, k.lineno], self.conds))
        if out is None:
            out = obj("dict", rows)
        ops = {o.key: o for o in out.ops}
        if call or "args" in ops and {"name", "id", "type"} & set(ops) and out.base == "dict":  # a tool call written out
            a = ops.get("args")
            tc = V("tc", args=call.args if call else None, only=call.only if call else ())
            if a is not None:
                self.x.remake(tc, a.value, self, a.expr, a.site, made=True)
            return tc
        if "tool_calls" in ops:  # a message written out, or model_copy(update={"tool_calls": ...})
            self.x.rewritten(ops["tool_calls"].value)
        if e.keys and len(names) == len(e.keys):
            return V("map", names=self.x.union(names))
        return out

    def e_BinOp(self, e: ast.BinOp) -> V | None:
        a, b = self.ev(e.left), self.ev(e.right)
        if a and b and isinstance(e.op, ast.BitOr) and a.kind == "obj":
            out = obj(a.base, a.ops)
            self.merge(out, b, e.right)
            return out
        if a and b and isinstance(e.op, ast.Add) and {a.kind, b.kind} == {"tools"}:
            return V("tools", names=self.x.union([a.names, b.names]))
        if isinstance(e.op, ast.Add) and {"tools"} & {x.kind for x in (a, b) if x}:
            return V("tools", names=None)
        return None

    def e_IfExp(self, e: ast.IfExp) -> V | None:
        self.ev(e.test)
        a, b = self.ev(e.body), self.ev(e.orelse)
        return a if a is b else a if a and b and a.kind == b.kind and a.kind in ("tool",) and a.names == b.names else obj("?") if "obj" in {x.kind for x in (a, b) if x} else None

    def e_BoolOp(self, e: ast.BoolOp) -> V | None:
        got = [self.ev(v) for v in e.values]
        first = got[0]
        if isinstance(e.op, ast.Or) and first and first.kind in ("obj", "tcs", "tc") and isinstance(e.values[-1], (ast.Dict, ast.List)) and not (getattr(e.values[-1], "keys", None) or getattr(e.values[-1], "elts", None)):  # fmt: skip
            return first  # tc.get("args") or {}
        return obj("?") if any(x and x.kind == "obj" for x in got) else None

    def e_List(self, e: Any) -> V | None:
        got = [self.ev(x) for x in e.elts]
        if got and all(v and v.kind == "const" for v in got):
            return V("consts", values=[v.value for v in got])
        if got and all(v and v.kind in ("tool", "tools") for v in got):
            return V("tools", names=self.x.union([v.names for v in got]))
        if got and any(v and v.kind in ("tool", "tools") for v in got):
            return V("tools", names=None)
        return V("tcs", only=()) if len(got) == 1 and got[0] and got[0].kind == "tc" else None

    e_Tuple = e_Set = e_List

    def comp(self, e: Any, last: list) -> V | None:
        keep, env = self.conds, dict(self.env)
        for g in e.generators:
            turn = self.turns(g.iter)
            self.conds += self.enter(g.target, turn[0] if turn else (None, None))
            for t in g.ifs:
                self.ev(t)
                self.conds += self.test(t, True)
        got = [self.ev(x) for x in last]
        only, self.conds, self.env = self.conds[len(keep):], keep, env
        v = got[-1]
        if v and v.kind == "tc":
            return V("tcs", only=tuple(c for c in only if c[0] == "name")) if v.args and v.args.base == "llm" and not v.args.ops else None
        return V("tools" if len(got) == 1 else "map", names=v.names) if v and v.kind == "tool" else None

    def e_ListComp(self, e: Any) -> V | None:
        return self.comp(e, [e.elt])

    e_GeneratorExp = e_SetComp = e_ListComp

    def e_DictComp(self, e: ast.DictComp) -> V | None:
        return self.comp(e, [e.key, e.value]) or self.over(e)

    def over(self, e: ast.DictComp) -> V | None:
        """``{k: f(v) for k, v in args.items()}``: the same names, values no one can tell."""
        return obj("?") if any(isinstance(n, ast.Name) and (v := self.env.get(n.id)) is not None and v.kind == "obj" for g in e.generators for n in ast.walk(g.iter)) else None

    def e_Lambda(self, e: ast.Lambda) -> V | None:
        return V("fn", node=e, mod=self.mod, env=self.env)

    def toolish(self, e: ast.AST) -> bool:
        """The thing that is run looks a tool up, or is called one (a sub-graph can be given a tool's arguments too)."""
        v = self.env.get(e.id) if isinstance(e, ast.Name) else None
        return "tool" in (ast.unparse(e) + (ast.unparse(v.node) if v and v.kind == "expr" and v.node is not None else "")).lower()

    # ---- calls
    def merge(self, into: V, v: V | None, expr: ast.AST) -> None:
        if v is not None and v.kind == "obj" and v.base == "dict":
            into.ops += [self.op(o.key, o.expr, o.value, o.site, self.conds + o.conds) for o in v.ops]
        elif v is not None and (v.kind == "human" or v.kind == "obj" and v.base == "human"):
            into.ops.append(self.op("*", expr, v, [self.rel, expr.lineno], self.conds))
        else:
            into.ops.append(self.op(None, expr, None, [self.rel, expr.lineno], self.conds))

    def e_Call(self, e: ast.Call) -> V | None:
        f, name = e.func, _name(e.func)
        base = self.ev(f.value) if isinstance(f, ast.Attribute) else None
        if base is None and isinstance(f, ast.Attribute):
            base = self.x.outside(self.mod, f.value, self.fn)
        args = [self.ev(a) for a in e.args]
        kws = {k.arg: self.ev(k.value) for k in e.keywords}
        every = [*args, *kws.values()]
        kind = base.kind if base else None
        site = [self.rel, e.lineno]
        first = args[0] if args else kws.get("input") or kws.get("tool_input")
        given = e.args[0] if e.args else next((k.value for k in e.keywords if k.arg in ("input", "tool_input")), None)
        if name == "interrupt":
            return V("human")
        if kind == "tc" and name in ("get", "pop"):
            k = self.key(e.args[0]) if e.args else None
            return base.args if k == "args" else V("name") if k == "name" else None
        if kind in ("human", "fields"):
            return base
        if name == "getattr" and first and first.kind == "tool" and len(e.args) > 1 and self.key(e.args[1]) in FIELDS:
            return V("fields")
        if name in ("set", "list", "tuple", "sorted") and first and first.kind == "fields":
            return first
        if kind == "tc" and name == "copy":
            return V("tc", args=base.args, only=base.only)
        if kind == "tcs" and name == "copy":
            return base
        if kind == "obj":
            if name == "copy":
                return obj(base.base, base.ops)
            if name == "update":
                for a, x in zip(args, e.args):
                    self.merge(base, a, x)
                for k in e.keywords:
                    base.ops.append(self.op(k.arg, k.value, kws[k.arg], [self.rel, k.value.lineno], self.conds))
                return None
            if name in ("get", "pop", "setdefault") and e.args:
                k = self.key(e.args[0])
                got = V("arg", obj=base, key=k) if base.base != "human" else V("human")
                if name == "pop":
                    base.ops.append(self.op(k, None, None, site, self.conds, "drop"))
                if name == "setdefault":
                    base.ops.append(self.op(k, e.args[1] if len(e.args) > 1 else None, None, site, (*self.conds, ("other", id(e), True, f"{ast.unparse(e.args[0])} not in {ast.unparse(f.value)}"))))
                return got
            if name in ("clear", "popitem", "__setitem__"):
                base.ops.append(self.op(None, e, None, site, self.conds))
            return None
        if kind == "map" and name in ("get", "pop"):
            return V("tool", names=base.names)
        if kind == "map" and name == "values":
            return V("tools", names=base.names)
        if kind == "toolnode" and name in RUN:
            self.x.ran(V("tool", names=base.names), obj("?") if base.wraps else obj("llm"), self.conds, site, self)
            return None
        if kind == "toolfn" or kind == "tool" and name in DIRECT:
            whole = [k for k in e.keywords if k.arg is None]
            o = obj("dict", [self.op(k.arg, k.value, kws[k.arg], [self.rel, k.value.lineno], self.conds) for k in e.keywords if k.arg])
            if len(whole) == 1 and kws[None] and kws[None].kind == "obj":
                o = obj(kws[None].base, kws[None].ops + o.ops)
            elif whole or e.args:
                o = obj("?")
            self.x.ran(base, o, self.conds, site, self)
            return None
        if name in RUN and isinstance(f, ast.Attribute):
            if kind == "tool" or self.toolish(f.value) and first and (first.kind == "tc" or first.kind == "obj" and first.base in ("llm", "human", "?") or first.kind == "human"):
                conds = self.conds
                if first is None or first.kind in ("expr", "const", "arg"):
                    o = obj("dict", [self.op("?", given, first, site, self.conds)]) if given is not None else obj("?")
                    if first and first.kind == "expr" and isinstance(first.node, (ast.Dict, ast.Call, ast.Name, ast.Attribute, ast.Subscript)) or first is None and isinstance(given, (ast.Name, ast.Attribute, ast.Call)):
                        o = obj("?")  # a dict or a text: the code does not say
                elif first.kind == "tc":
                    o, conds = first.args or obj("?"), conds + (first.only or ())
                else:
                    o = first if first.kind == "obj" else obj("human", [self.op("*", first.node if first.node is not None and isinstance(given, ast.Name) else given, first, first.site or site, self.conds)]) if first.kind == "human" else obj("?")
                self.x.ran(base if kind == "tool" else V("tool", names=None), o, conds, site, self)
                return None
        if name in ("dict", "copy", "deepcopy", "cast") and every and (v := args[-1] if args else None) is not None:
            if v.kind == "obj":
                out = obj(v.base, v.ops)
                out.ops += [self.op(k.arg, k.value, kws[k.arg], [self.rel, k.value.lineno], self.conds) for k in e.keywords if k.arg] if name == "dict" else []
                return out
            if v.kind == "tc":
                return V("tc", args=v.args if name in ("copy", "dict", "cast") else obj(v.args.base, v.args.ops), only=v.only)
            if v.kind in ("tcs", "human", "map", "tools"):
                return v
        if name == "dict" and not e.args and None not in kws:
            return obj("dict", [self.op(k.arg, k.value, kws[k.arg], [self.rel, k.value.lineno], self.conds) for k in e.keywords])
        if name in ("list", "tuple", "reversed", "sorted") and args and args[0] and args[0].kind in ("tcs", "tools", "consts"):
            return args[0]
        if name == "ToolNode":
            t = first or kws.get("tools")
            return V("toolnode", names=t.names if t and t.kind == "tools" else None, wraps=any(k and "wrap" in k for k in kws))
        if "tool_calls" in kws:
            self.x.rewritten(kws["tool_calls"])
        got = self.follow(e, f, name, base, args, kws)
        if got is not NOTHING:
            return got
        if name not in SAFE and not name[:1].isupper():
            for v in every:  # code that cannot be read has the object in its hands
                o = v.args if v and v.kind == "tc" else v
                if o is not None and o.kind == "obj" and o.base == "llm":
                    o.ops.append(self.op(None, e, None, site, self.conds))
        return None

    def follow(self, e: ast.Call, f: ast.AST, name: str, base: V | None, args: list, kws: dict) -> Any:
        """Into a project function, with what is known about its arguments."""
        got = self.env.get(f.id) if isinstance(f, ast.Name) else None
        env: dict = {}
        if got is not None and got.kind == "fn":
            mod, fn, env = got.mod, got.node, dict(got.env)
        elif isinstance(f, ast.Name) and f.id in self.env:
            return NOTHING
        else:
            hit = self.p.resolve(self.mod, f)
            if hit is None and isinstance(f, ast.Attribute):
                hit = _self_method(self.p, self.mod, self.fn, f.attr) if _name(f.value) in ("self", "cls") else _by_method(self.p, self.mod, f)
            if not hit or not isinstance(hit[1], DEF):
                return NOTHING
            mod, fn = hit
        if fn in self.stack or fn is self.fn or len(self.stack) >= DEPTH or self.x.left <= 0:
            return NOTHING
        self.x.left -= 1
        a = fn.args
        names = [x.arg for x in a.posonlyargs + a.args]
        if names[:1] in (["self"], ["cls"]) and isinstance(f, ast.Attribute):
            names = names[1:]
        if any(isinstance(x, ast.Starred) for x in e.args) or len(args) > len(names) and not a.vararg:
            return NOTHING
        for n in names + [x.arg for x in a.kwonlyargs]:
            env[n] = None
        env |= dict(zip(names, args)) | {k: v for k, v in kws.items() if k}
        for n, x in [*zip(names, e.args), *((k.arg, k.value) for k in e.keywords)]:
            if n and env.get(n) is None:
                env[n] = V("expr", node=x)
        w = Walk(self.x, mod, fn, env, self.conds, (*self.stack, self.fn))
        w.at = {n: () for n in names}
        ret = w.run()
        return ret


NOTHING = object()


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
        self.lines: dict[str, list[str]] = {}
        self.seen: dict[int, tuple] = {}
        self.mute = False
        self.reset()

    def reset(self) -> None:
        self.runs: list[dict] = []
        self.calls: list[V] = []
        self.tampered = False
        self.made: list[tuple] = []  # tool calls the code writes out itself: (arguments, conditions, site)
        self.left = BUDGET

    def call(self, only: tuple) -> V:
        """One tool call of the model, as it came."""
        v = V("tc", args=obj("llm", shared=True), only=tuple(only or ()))
        self.calls.append(v.args)
        return v

    @staticmethod
    def union(names: list) -> frozenset | None:
        return None if None in names else frozenset().union(*names)

    def remake(self, tc: V, v: V | None, w: Walk, expr: ast.AST, site: list, made: bool = False) -> None:
        """``tool_call["args"] = v`` / ``{**tool_call, "args": v}``."""
        if v is not None and v.kind == "human":
            v = obj("human", [w.op("*", v.node if v.node is not None and isinstance(expr, ast.Name) else expr, v, v.site or site, w.conds)])
        elif v is None or v.kind != "obj":
            v = obj("?")
        if made:
            tc.args = v
            if not self.mute:
                self.made.append((v, w.conds, site))
        elif tc.args is not None and tc.args.shared and v is not tc.args:
            tc.args.ops += v.ops if v.base == "human" else [Op(None, expr, v, site, w.conds)] if v.base == "?" else [] if v.base == tc.args.base and not v.ops else v.ops if v.base == "llm" else [Op(None, expr, v, site, w.conds)]  # fmt: skip
        else:
            tc.args = v

    def rewritten(self, v: V | None) -> None:
        """A message gets new tool calls. Kept as they were, or as a person edited them: the edit counts as one more
        way the tool runs. Anything else: the calls of this graph are not the model's alone."""
        if self.mute or v is not None and v.kind == "tcs" and not self.made:
            return
        if not self.made or any(a.base not in ("llm", "human") or a.base == "llm" and a.ops for a, _, _ in self.made):
            self.tampered = True
        for a, conds, site in self.made:
            if a.base == "human":
                self.runs.append({"tools": None, "obj": a, "ops": list(a.ops), "conds": conds, "site": site, "edit": True})

    def ran(self, tool: V, o: V, conds: tuple, site: list, w: Walk) -> None:
        if not self.mute:
            self.runs.append({"tools": tool.names, "obj": o, "ops": list(o.ops), "conds": conds, "site": site})

    # ---- names from outside a function
    def outside(self, mod: str, e: ast.AST, fn: ast.AST | None = None) -> V | None:
        if not isinstance(e, (ast.Name, ast.Attribute)):
            return None
        hit = self.p.resolve(mod, e)
        if hit is None and isinstance(e, ast.Attribute) and _name(e.value) == "self" and fn is not None:
            return self.on_self(mod, fn, e.attr)
        if not hit:
            return None
        key = (id(hit[1]), _name(e))
        if key not in self.memo:
            self.memo[key] = None
            self.memo[key] = self._outside(*hit)
        return self.memo[key]

    def _outside(self, mod: str, node: ast.AST) -> V | None:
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
            keep = self.runs, self.calls, self.tampered
            v = Walk(self, mod, node, {}).ev(c)
            self.runs, self.calls, self.tampered = keep
            return v if v and v.kind in ("tool", "tools", "map", "toolnode", "const", "consts") else None
        return None

    def on_self(self, mod: str, fn: ast.AST, attr: str) -> V | None:
        """``self.tools_by_name``: set once in the class."""
        for cls in ast.walk(self.p.trees[mod]):
            if isinstance(cls, ast.ClassDef) and any(n is fn for n in ast.walk(cls)):
                vals = [n.value for n in ast.walk(cls) if isinstance(n, ast.Assign) and any(isinstance(t, ast.Attribute) and _name(t.value) == "self" and t.attr == attr for t in n.targets)]
                if len(vals) == 1:
                    keep = self.runs, self.calls, self.tampered
                    v = Walk(self, mod, fn, {}).ev(vals[0])
                    self.runs, self.calls, self.tampered = keep
                    return v if v and v.kind in ("tool", "tools", "map", "toolnode") else None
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
    def walk(self, file: str, line: int) -> tuple:
        """(runs, changes to the model's own calls, tool calls rewritten) of one node function."""
        mod = self.mods.get(file)
        fn = next((n for n in ast.walk(self.p.trees[mod]) if isinstance(n, (*DEF, ast.Lambda)) and min([n.lineno, *(d.lineno for d in getattr(n, "decorator_list", []))]) <= line <= n.end_lineno and (
            n.lineno == line or line in [d.lineno for d in getattr(n, "decorator_list", [])])), None) if mod else None  # fmt: skip
        if fn is None:
            return [], [], False
        if id(fn) not in self.seen:
            self.reset()
            w = Walk(self, mod, fn, {x.arg: None for x in fn.args.posonlyargs + fn.args.args + fn.args.kwonlyargs})
            w.run()
            self.seen[id(fn)] = self.runs, [o for o in self.calls if o.ops], self.tampered
        return self.seen[id(fn)]

    def graph(self, g: dict, agents: bool) -> list[tuple]:
        """[(tool, argument, who, expression, site, condition, node)] of one graph."""
        out: list[tuple] = []
        bound = {t for n in g["nodes"] for e in n["events"] for t in e["extra"].get("tools") or []}
        runs: list[dict] = []
        changed: list[V] = []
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
            runs.append({"tools": names, "obj": obj("?" if b.get("wraps") else "llm"), "ops": [], "conds": (), "site": None, "node": b["name"]})
        for n in g["nodes"]:
            fn = n.get("func")
            if fn:
                r, c, t = self.walk(fn["file"], fn["line"])
                runs += [{**x, "node": n["name"]} for x in r]
                used = {id(x["obj"]) for x in r}
                changed += [o for o in c if id(o) not in used]
                tampered |= t
        for name, tool in self.tools.items():
            seen = [k for k, a in tool["args"].items() if not a.get("injected")]
            mine = []
            for r in runs:
                if r["tools"] is not None and name not in r["tools"]:
                    continue
                conds = self.fits(r["conds"], tool)
                if conds is None:
                    continue
                ops = self.apply(r["ops"], tool, conds)
                for o in ops:
                    o.key = seen[0] if o.key == "?" and len(seen) == 1 else o.key
                mine.append({**r, "conds": conds, "ops": ops})
            code = [r for r in mine if r["obj"].base == "dict" and not self.touched(r["ops"])]
            for r in code if len(code) <= 6 else ():
                if r["tools"] is None or any(o.key is None for o in r["ops"]):
                    continue
                for k in tool["args"]:
                    w = [o for o in r["ops"] if o.key == k]
                    if len(w) == 1 and w[0].kind == "set" and w[0].expr is not None:
                        out.append((name, k, "code", w[0], self.when(w[0].conds, r["conds"]), r["node"]))
            llm = [r for r in mine if r not in code]
            if name not in bound or not llm or tampered:
                continue
            for k in seen:
                got = self.answer(k, llm, changed, tool)
                if got:
                    out.append((name, k, *got, "·".join(dict.fromkeys(r["node"] for r in llm))))
        return out

    def answer(self, k: str, runs: list[dict], changed: list[V], tool: dict) -> tuple | None:
        """(who, write, condition) of one argument over every run of the tool in a graph; None: not sure."""
        if any(o.key in (k, None, "*") for c in changed for o in self.apply(c.ops, tool, ())):
            return None  # another node writes into the model's call
        got = []
        for r in runs:
            if r["obj"].base == "?" or any(o.key is None for o in r["ops"]):
                return None
            w = [o for o in r["ops"] if o.key in (k, "*") and not (o.value and o.value.kind == "arg" and o.value.key == k and o.value.obj.base == "llm")]
            if any(o.kind != "set" or o.expr is None for o in w) or len(w) > 1:
                return None
            if r["obj"].base == "human" and not w:
                return None
            if r["obj"].base == "dict" and not any(o.key == k for o in r["ops"]):
                return None  # the code does not pass it on
            got.append((w[0], self.when(w[0].conds, r["conds"])) if w else None)
        writes = {id(x[0]): x for x in got if x}
        if not writes:
            return "llm", None, None
        # runs that cannot be told apart, or two different writes: which one holds is not known
        if len({tuple(x[0].site) for x in writes.values()}) > 1 and len({ast.dump(x[0].expr) for x in writes.values()}) > 1:
            return None
        if any(r["tools"] is None and not r.get("edit") for r in runs) and len({r["node"] for r in runs}) > 1 and None in got:
            return None
        o, cond = next(iter(writes.values()))
        if None in got and not cond:  # one run takes the changed value, another the model's own
            r = next(r for r, x in zip(runs, got) if x)
            cond = self.when(r["conds"], ()) or True
        return "both", o, cond

    # ---- conditions
    def fits(self, conds: tuple, tool: dict) -> tuple | None:
        """The conditions that are left for this tool; None: they rule it out."""
        out = []
        for c in conds:
            if c[0] == "name":
                if (tool["name"] in c[1]) != c[2]:
                    return None
            elif c[0] == "field":
                if (c[1] in tool["args"]) != c[2]:
                    return None
            else:
                out.append(c)
        return tuple(out)

    def apply(self, ops: list[Op], tool: dict, run: tuple) -> list[Op]:
        out = []
        against = {(c[1], not c[2]) for c in run}
        for o in ops:
            conds = self.fits(o.conds, tool)
            if conds is None or any((c[1], c[2]) in against for c in conds):
                continue
            out.append(Op(o.key, o.expr, o.value, o.site, conds, o.kind, o.llm))
        return out

    @staticmethod
    def when(conds: tuple, run: tuple) -> str | None:
        """The conditions of a write that the run itself does not stand under, as code."""
        left = [c for c in conds if c not in run]
        return " and ".join(c[3] for c in [c for c in left if c[2]] or left) or None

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
        for name, k, who, o, cond, node in x.graph(g, agents):
            expr = _shown(k, x.written(o.expr, o.site[0])) if o else None
            row = rows.setdefault((name, k, who, expr, tuple(o.site) if o else None, str(cond)), {
                "who": who, **({"expr": expr, "site": o.site} if o else {}), **({"cond": cond} if cond else {}), "by": []})  # fmt: skip
            row["by"].append(f"{g['id']} › {node}")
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
        args["user_id"] = state["user_id"]
        if not args.get("nights"):
            args["nights"] = 2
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
    find.invoke({"city": state["city"], "nights": 3})
'''
    line = {n: i for i, ln in enumerate(src.split("\n"), 1) if ln.startswith("def ") for n in [ln[4:].split("(")[0]]}
    llm = {"name": "ask", "kind": "function", "func": None, "events": [{"kind": "llm", "extra": {"tools": ["find"]}}]}

    def graph(n: str) -> dict:
        node = {"name": n, "kind": "function", "func": {"file": "m.py", "line": line[n], "qualname": n}, "events": []}
        return {"id": n, "nodes": [node] if n == "direct" else [llm, node]}

    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, "m.py"), "w") as fh:
            fh.write(src)
        args = {"city": {"required": True}, "nights": {"required": False}, "user_id": {"required": False}, "hint": {"injected": True}}
        ways = ["plain", "change", "names", "person", "direct"]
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
            "direct": {"city": ("code", 'state["city"]', None), "nights": ("code", "3", None)},
            "*": {"st": ("code", "InjectedState", None)},  # InjectedToolArg alone does not say who fills it
        }, got  # nothing for "names": which argument the code writes is only known when it runs
    print("toolfill ok")


if __name__ == "__main__":
    _demo()
