"""Random functions are run for real; the path each run takes must be a path of the order of decisions (logic.py).

Python in this repo only: the programs are made here, nothing of a project is run. logic_walk.py <seed from> <seed to>"""
# ruff: noqa: E501, E701, E702, E731
import ast, os, random, sys, tempfile

from langgraph_swagger import logic as L
HEAD = '''from langchain_openai import ChatOpenAI
llm = ChatOpenAI()
class Bad(ValueError): pass
class Worse(Bad): pass
'''
LIM = 6
class G:
    def __init__(s, r): s.r, s.n, s.out = r, 0, []
    def e(s): s.n += 1; return s.n
    def cond(s):
        k = s.r.random()
        return f"c({s.e()})" if k < .7 else f"not c({s.e()})" if k < .85 else f"(c({s.e()}) == True)"
    def block(s, ind, depth, loop, exc):
        n = s.r.randint(1, 2 if depth else 4)
        for _ in range(n):
            s.stmt(ind, depth, loop, exc)
    def w(s, ind, t): s.out.append("    " * ind + t)
    def stmt(s, ind, d, loop, exc):
        r = s.r; k = r.random()
        if d >= 3 or len(s.out) > LIM: k = k * .45
        if k < .12: s.w(ind, f"out = v({s.e()})")
        elif k < .2: s.w(ind, "log(1)")
        elif k < .32: s.w(ind, f"out = llm.invoke({s.e()})")
        elif k < .37: s.w(ind, f"return v({s.e()})")
        elif k < .40 and loop: s.w(ind, r.choice(["break", "continue"]))
        elif k < .43: s.w(ind, "raise " + r.choice(["ValueError(1)", "Bad(1)", "Worse(1)", "KeyError(1)", "RuntimeError"] + (["", ""] if exc else [])))
        elif k < .45: s.w(ind, f"out = v({s.e()}) if {s.cond()} else v({s.e()})")
        elif k < .68:
            s.w(ind, f"if {s.cond()}:"); s.block(ind + 1, d + 1, loop, exc)
            while r.random() < .3: s.w(ind, f"elif {s.cond()}:"); s.block(ind + 1, d + 1, loop, exc)
            if r.random() < .45: s.w(ind, "else:"); s.block(ind + 1, d + 1, loop, exc)
        elif k < .76:
            s.w(ind, f"for x in it({s.e()}):"); s.block(ind + 1, d + 1, True, exc)
            if r.random() < .25: s.w(ind, "else:"); s.block(ind + 1, d + 1, loop, exc)
        elif k < .81:
            s.w(ind, f"while {s.cond()}:"); s.block(ind + 1, d + 1, True, exc)
        elif k < .94:
            s.w(ind, "try:"); s.block(ind + 1, d + 1, loop, exc)
            ts = r.sample(["ValueError", "Bad", "(KeyError, Worse)", "Exception", "RuntimeError"], r.randint(1, 2))
            for t in ts: s.w(ind, f"except {t}:"); s.block(ind + 1, d + 1, loop, True)
            if r.random() < .3: s.w(ind, "else:"); s.block(ind + 1, d + 1, loop, exc)
            if r.random() < .25: s.w(ind, "finally:"); s.w(ind + 1, "log(2)" if r.random() < .5 else f"out = v({s.e()})")
        elif k < .97:
            s.w(ind, f"assert {s.cond()}")
        else:
            s.w(ind, f"match m({s.e()}):")
            for j in range(2): s.w(ind + 1, f"case {j}:"); s.block(ind + 2, d + 1, loop, exc)
            if r.random() < .5: s.w(ind + 1, "case _:"); s.block(ind + 2, d + 1, loop, exc)
class Stop(BaseException): pass
def run(src, r):
    log = []; left = [120]
    def ln(): return sys._getframe(2).f_lineno
    def tick():
        left[0] -= 1
        if left[0] < 0: raise Stop
    def c(i): tick(); b = r.random() < .5; log.append(("c", i, b)); return b
    def v(i): return i
    def m(i): tick(); x = r.randint(0, 2); log.append(("m", i, x)); return x
    def it(i):
        for j in range(r.randint(0, 2)): tick(); log.append(("i", i, True)); yield j
        log.append(("i", i, False))
    env = {}
    class LLM:
        def invoke(s, i):
            tick(); e = r.choice([None] * 4 + [ValueError, env.get("Worse"), KeyError, OSError]); log.append(("l", i, e))
            if e: raise e(i)
            return i
    body = src.replace("from langchain_openai import ChatOpenAI\nllm = ChatOpenAI()\n", "\n\n")
    env.update(c=c, v=v, m=m, it=it, log=lambda x: None, llm=LLM()); exec(compile(body, "x", "exec"), env)
    try: res = ("return", env["f"]())
    except Stop: return log, None
    except Exception as e: res = ("raise", type(e).__name__)
    return log, res
def num(e):  # the id written in the call of this step
    return next(x.args[0].value for x in ast.walk(e) if isinstance(x, ast.Call) and isinstance(x.func, (ast.Name, ast.Attribute)) and L.last(x.func) in ("c", "m", "it", "invoke"))
def walk(F, log, res, env_mro):
    t = F.first; i = 0; vis = {num(s.d["test"]) if "test" in s.d else num(s.node.iter) if s.kind == "loop" and not s.d.get("always") else None if s.kind != "llm" else num(s.node) for s in F.steps}
    vis |= {num(ast.parse(s.d["case"][0], mode="eval")) for s in F.steps if "case" in s.d}
    log = [x for x in log if x[1] in vis]; hops = 0
    while True:
        hops += 1
        if hops > 5000: return "endless"
        if isinstance(t, L.Back): t = t.step; continue
        if isinstance(t, L.Exit):
            if "except 가" in t.note: return "maybe"
            if i != len(log) : return f"exit {t.how}@{t.line} but the run went on {log[i]}"
            if res is None: return None
            if t.how == "end": return None if res == ("return", None) else f"end vs {res}"
            if t.how == "return":
                w = t.value; got = w.args[0].value if isinstance(w, ast.Call) else None
                return None if res == ("return", got) else f"return {got} vs {res}"
            if t.how == "raise":
                return None if res[0] == "raise" and (t.value is None or L.last(t.value.func if isinstance(t.value, ast.Call) else t.value) in (res[1],)) else f"raise {L.un(t.value)} vs {res}"
            return f"odd exit {t.how}"
        if i == len(log) and res is None: return None
        if t.kind == "cond" and "case" in t.d:
            idn = num(ast.parse(t.d["case"][0], mode="eval"))
            if not log[i:i+1] or log[i][1] != idn: return f"case expected {log[i:i+1]}"
            hit = str(log[i][2]) == t.d["case"][1]
            nxt = t.links[0 if hit else 1][1]
            if hit or not (isinstance(nxt, L.Step) and nxt.d.get("case") and nxt.d["case"][0] == t.d["case"][0]): i += 1
            t = nxt; continue
        if i >= len(log): return f"step {t.kind}@{t.at} but the run ended {res}"
        k, n, b = log[i]
        if t.kind == "cond":
            e = t.d["test"]
            if num(e) != n: return f"cond {num(e)} vs {log[i]}"
            if isinstance(e, ast.UnaryOp): b = not b
            i += 1; t = t.links[0 if b else 1][1]
        elif t.kind == "loop":
            if num(t.node.iter) != n: return f"loop vs {log[i]}"
            i += 1; t = t.links[0 if b else 1][1]
        elif t.kind == "llm":
            if num(t.node) != n: return f"llm vs {log[i]}"
            i += 1
            if b is None: t = t.links[0][1]; continue
            mro = {x.__name__ for x in b.__mro__}
            for types, target, line in t.d["fail"]:
                if not types or {L.last(y) for y in types} & mro: t = target; break
            else: return None if i == len(log) and res == ("raise", b.__name__) else f"uncaught {b} vs {res} {log[i:]}"
        else: return "kind " + t.kind
def main(a, b):
    d = tempfile.mkdtemp(); bad = runs = steps = noted = 0
    for seed in range(a, b):
        r = random.Random(seed); g = G(r); g.block(1, 0, False, False)
        src = HEAD + "def f():\n" + "\n".join(g.out) + "\n"
        try: ast.parse(src); compile(src, "x", "exec")
        except SyntaxError: continue
        open(os.path.join(d, "a.py"), "w").write(src); S = L.Src(d); F = S.fn(next(x for q, x in S.functions("a.py") if q == "f"))
        try: F.build(); L.view(F)
        except Exception as e: import traceback; traceback.print_exc(); print(src); return
        steps += len(F.steps)
        def notes(): 
            return any(isinstance(x, L.Exit) and "except 가" in x.note for s in F.steps for l in s.links for x in [l[1]])
        nos = [s.no for s in F.steps]
        if len(set(nos)) != len(nos): print("dup numbers", seed, nos, src); bad += 1
        for j in range(12):
            log, res = run(src, random.Random(seed * 1000 + j)); runs += 1
            w = walk(F, log, res, None)
            if w == "maybe": noted += 1; continue
            if w:
                bad += 1
                if bad < 4: print("SEED", seed, w, "\n" + "\n".join(f"{i+1:3} {x}" for i, x in enumerate(src.split("\n")) if i > 3)); print(log)
                break
    print("programs", b - a, "runs", runs, "steps", steps, "wrong", bad, "said maybe", noted)
    sys.exit(bool(bad) or steps < 100)
if __name__ == "__main__":
    main(int(sys.argv[1]), int(sys.argv[2]))
