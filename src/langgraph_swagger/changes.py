# ruff: noqa: E501, E731
"""Recent changes: who changed what in each merge, said in plain sentences, plus the code diff.

``explain`` adds to ``versions.diff`` (nodes, routes, calls, state reads/writes) what only the
code at both commits can tell: prompt wording, tools (new, gone, inputs, API), the LLM's
model and bound tools, a node function's body (changed / moved / back to an older state),
a helper a node calls (one hop), state field renames, module-level settings. Merges that touch
only tests, docs, formatting or file places are marked ``noise`` so a list can fold them.
``who`` finds the people: the PR's commit authors and Co-authored-by trailers (merge commit or
squash), and who merged. ``files`` / ``unified`` give the diff the way a PR's "Files changed"
tab shows it. Git only, no network, no AI; results are cached per commit pair by the caller.
The Versions screen uses it (list sentences, the graph marks, and any two versions compared).
"""

from __future__ import annotations

import ast
import difflib
import hashlib
import json
import os
import re
import threading
from functools import lru_cache

from langgraph_swagger import history, logic, redact
from langgraph_swagger import versions as v
from langgraph_swagger.gitsync import has_git

NOISE = re.compile(
    r"(^|/)(tests?|docs?)/|\.(md|rst|txt)$|(^|/)test_[^/]*\.py$|(^|/)[^/]*_test\.py$|(^|/)conftest\.py$|(^|/)(LICENSE|\.github/)"
)
BOTS = re.compile(r"^(GitHub|GitHub Enterprise|web-flow)$", re.I)
CO = re.compile(r"^Co-authored-by:\s*(.+?)\s*<", re.I | re.M)
MAX_DIFF_LINES = 3000  # per file: a bigger one shows as "too big to show"


def git(root: str, *a: str, timeout: float = 20) -> str:
    return history._git(root, *a, timeout=timeout)


@lru_cache(maxsize=2048)
def show(root: str, sha: str, path: str | None) -> str:
    """A file's text at a commit; ``path`` is relative to ``root`` (the code root, maybe a sub dir)."""
    return git(root, "show", f"{sha}:./{path}") if path and sha else ""


@lru_cache(maxsize=1024)
def _tree(text: str) -> ast.Module | None:
    try:
        return ast.parse(text)
    except (SyntaxError, ValueError):
        return None


@lru_cache(maxsize=256)  # fn() asks one module for many defs: walk its tree once
def _defs(text: str) -> dict[str, ast.AST]:
    t = _tree(text)
    return (
        {n.name: n for n in ast.walk(t) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
        if t
        else {}
    )


@lru_cache(maxsize=256)
def _lines(text: str) -> list[str]:
    return text.splitlines(keepends=True)


def _seg(text: str, n: ast.AST) -> str:
    """``ast.get_source_segment`` without splitting the module again for every def."""
    ln = _lines(text)[n.lineno - 1 : n.end_lineno]
    if not ln:
        return ""
    b = lambda s: s.encode()  # col offsets count UTF-8 bytes
    if len(ln) == 1:
        return b(ln[0])[n.col_offset : n.end_col_offset].decode()
    return b(ln[0])[n.col_offset :].decode() + "".join(ln[1:-1]) + b(ln[-1])[: n.end_col_offset].decode()


def fn(text: str, qualname: str | None) -> tuple[str | None, str | None, tuple[int, int] | None]:
    """(hash of the body without positions, source, (first, last) line) of a def in a module text."""
    n = _defs(text).get((qualname or "").split(".")[-1])
    if not n:
        return None, None, None
    body = ast.dump(ast.Module(body=n.body, type_ignores=[]), include_attributes=False)
    return (
        hashlib.sha1(body.encode()).hexdigest()[:12],
        _seg(text, n),
        (n.lineno, n.end_lineno or n.lineno),
    )


def _toplevel(text: str) -> dict[str, str]:
    t = _tree(text)
    out = {}
    for st in t.body if t else []:
        if (
            isinstance(st, ast.Assign)
            and len(st.targets) == 1
            and isinstance(st.targets[0], ast.Name)
        ):
            out[st.targets[0].id] = ast.unparse(st.value)
    return out


def _same_ast(a: str, b: str) -> bool:
    x, y = _tree(a), _tree(b)
    return x is not None and y is not None and ast.dump(x) == ast.dump(y)


def _nodes(m: dict) -> dict[tuple[str, str], dict]:
    return {(v._gname(g), n["name"]): n for g in m.get("graphs", []) for n in g["nodes"]}


def _end(s: str) -> str:
    return s.replace("__end__", "END").replace("__start__", "START")


# --------------------------------------------------------------------------- people
@lru_cache(maxsize=4096)  # keyed by commit SHAs: never changes (a whole period's merges for the filters)
def who(root: str, sha: str) -> dict:
    """``authors`` (PR commit authors, most commits first), ``co`` (Co-authored-by), ``merger``."""
    parents = git(root, "rev-list", "--parents", "-n1", sha).split()
    an, cn, body = (
        git(root, "log", "-1", "--format=%an%x1f%cn%x1f%B", sha).split("\x1f", 2) + ["", "", ""]
    )[:3]
    if len(parents) > 2:  # a merge commit: the branch's own commits
        log = git(root, "log", "--no-merges", "--format=%an%x1f%B%x1e", f"{sha}^1..{sha}^2")
        recs = [r.strip("\n").split("\x1f", 1) for r in log.split("\x1e") if r.strip()]
        count: dict[str, int] = {}
        for r in recs:
            count[r[0]] = count.get(r[0], 0) + 1
        authors = sorted(count, key=lambda k: -count[k])
        co = [c for r in recs for c in CO.findall(r[1] if len(r) > 1 else "")]
        merger = an  # GitHub writes the person who pressed merge as the merge commit's author
    else:  # squash (or a plain commit): the commit's author, and the trailers GitHub adds for the others
        authors, co = [an], CO.findall(body)
        merger = "" if BOTS.match(cn) else cn
    co = [c for c in dict.fromkeys(co) if c not in authors]
    return {"authors": [a for a in authors if a], "co": co, "merger": merger}


# --------------------------------------------------------------------------- files and diffs
@lru_cache(maxsize=512)  # keyed by commit SHAs: never changes
def files(root: str, a: str, b: str) -> list[dict]:
    """``[{path, old, add, del, binary, noise}]`` between two commits (renames followed)."""
    out = git(root, "diff", "--relative", "-M", "--numstat", "-z", a, b, timeout=60).split("\0")
    rows, i = [], 0
    while i < len(out):
        f = out[i].split("\t")
        if len(f) < 3:
            i += 1
            continue
        add, rem, path = f
        old = None
        if not path:  # a rename: "add\tdel\t" then old\0 new\0
            old, path = out[i + 1], out[i + 2]
            i += 2
        i += 1
        rows.append({"path": path, "old": old, "add": int(add) if add.isdigit() else 0, "del": int(rem) if rem.isdigit() else 0,
                     "binary": add == "-", "noise": bool(NOISE.search(path))})  # fmt: skip
    return rows


HUNK = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@ ?(.*)$")


def unified(root: str, a: str, b: str, context: int = 3) -> list[dict]:
    """The diff per file: ``{path, old, status, add, del, binary, noise, big, hunks: [{head, ctx, old, new,
    lines: [[t, old_no, new_no, text]]}]}`` with t one of ' ', '+', '-'."""
    text = git(
        root,
        "diff",
        "--relative",
        "-M",
        f"-U{context}",
        "--no-color",
        "--no-ext-diff",
        a,
        b,
        timeout=60,
    )
    out: list[dict] = []
    cur = h = None
    on = nn = 0
    for ln in text.split("\n"):
        if ln.startswith("diff --git "):
            m = re.match(r"diff --git a/(.*) b/(.*)$", ln)
            cur = {
                "path": m[2] if m else ln[11:],
                "old": None,
                "status": "modified",
                "add": 0,
                "del": 0,
                "binary": False,
                "big": False,
                "hunks": [],
            }
            out.append(cur)
            h = None
        elif cur is None:
            continue
        elif h is None and ln.startswith(
            (
                "new file mode",
                "deleted file mode",
                "rename from ",
                "rename to ",
                "Binary files",
                "similarity index",
            )
        ):
            if ln.startswith("new file"):
                cur["status"] = "added"
            elif ln.startswith("deleted file"):
                cur["status"] = "deleted"
            elif ln.startswith("rename from "):
                cur["old"], cur["status"] = ln[12:], "renamed"
            elif ln.startswith("Binary"):
                cur["binary"] = True
        elif m := HUNK.match(ln):
            on, nn = int(m[1]), int(m[2])
            h = {"head": ln, "ctx": m[3], "old": on, "new": nn, "lines": []}
            cur["hunks"].append(h)
        elif h is not None and ln[:1] in (" ", "+", "-") and not ln.startswith(("+++ ", "--- ")):
            t = ln[0]
            cur["add" if t == "+" else "del" if t == "-" else "ctx"] = (
                cur.get("add" if t == "+" else "del" if t == "-" else "ctx", 0) + 1
            )
            if sum(len(x["lines"]) for x in cur["hunks"]) < MAX_DIFF_LINES:
                h["lines"].append([t, on if t != "+" else None, nn if t != "-" else None, ln[1:]])
            else:
                cur["big"] = True
            on += t != "+"
            nn += t != "-"
        elif ln.startswith("\\ No newline"):
            continue
    for f in out:
        f.pop("ctx", None)
        f["noise"] = bool(NOISE.search(f["path"]))
        if redact.denied(f["path"]) or (f["old"] and redact.denied(f["old"])):
            f["hunks"], f["denied"] = [], True  # a .env or key file: counts only, never its lines
        for h in f["hunks"]:  # secret-looking values masked, line by line numbers kept
            masked = redact.text("\n".join(x[3] for x in h["lines"])).split("\n")
            if len(masked) == len(h["lines"]):
                for x, t in zip(h["lines"], masked):
                    x[3] = t
            else:
                h["lines"] = [[x[0], x[1], x[2], redact.MASK] for x in h["lines"]]
    return out


# --------------------------------------------------------------------------- what the code says
def _line(
    tag: str,
    text: str,
    graph: str = "",
    node: str = "",
    kind: str = "chg",
    code: str | None = None,
    span=None,
) -> dict:
    return {
        "kind": kind,
        "tag": tag,
        "graph": graph,
        "node": node,
        "code": code,
        "span": span,
        "text": text,
    }


def extra(
    a: dict,
    b: dict,
    root: str,
    sa: str,
    sb: str,
    changed_files: list[dict],
    older: list[tuple[str, str]] = (),
    skip_logic=(),
) -> list[dict]:
    """Sentences ``versions.diff`` does not make (see the module doc). ``older``: earlier versions
    (sha, label) oldest first, ending with ``sa``, to recognise a node body that went back."""
    out: list[dict] = []
    pa, pb = a.get("prompts") or {}, b.get("prompts") or {}
    pnode = {p: k for k, n in _nodes(b).items() for p in n.get("prompts") or []}
    for k in sorted(pa.keys() | pb.keys()):
        x, y = (pa.get(k) or {}).get("text"), (pb.get(k) or {}).get("text")
        if x == y:
            continue
        g, n = pnode.get(k, ("", ""))
        if x is None:
            out.append(_line("prompt", f"프롬프트 {k} 신규 생성", g, n, "add"))
        elif y is None:
            out.append(_line("prompt", f"프롬프트 {k} 삭제", g, n, "del"))
        else:
            f = pb[k].get("file")
            back = f and _back(
                older, lambda sha: _const_at(root, sha, f, k), _toplevel(show(root, sb, f)).get(k)
            )
            if back:
                out.append(
                    _line("revert", f"프롬프트 {k} 문구 {back} 이전 상태로 되돌림 (Revert)", g, n)
                )
                continue
            d = [
                ln
                for ln in difflib.unified_diff(x.splitlines(), y.splitlines(), lineterm="", n=0)
                if ln[:1] in "+-" and ln[:3] not in ("+++", "---")
            ]
            add, rem = sum(ln[0] == "+" for ln in d), sum(ln[0] == "-" for ln in d)
            out.append(_line("prompt", f"프롬프트 {k} 문구 변경 (+{add}줄 −{rem}줄)", g, n))
    # tools: catalog, inputs, endpoints
    ta, tb = (
        {t["name"]: t for t in a.get("tools") or []},
        {t["name"]: t for t in b.get("tools") or []},
    )
    sig = lambda t: ", ".join(
        f"{p['name']}: {p.get('type')}" if p.get("type") else p["name"]
        for p in ((t.get("func") or {}).get("sig") or {}).get("params", [])
    )
    tloc = lambda t: (
        f"{t['func']['file']}:{t['func']['line']}" if (t.get("func") or {}).get("file") else None
    )
    for k in sorted(tb.keys() - ta.keys()):
        ep = tb[k].get("endpoints") or []
        out.append(
            _line(
                "tool",
                f"tool {k}({sig(tb[k])}) 신규 생성"
                + (f" · {', '.join(map(str, ep))} 호출" if ep else ""),
                kind="add",
                code=tloc(tb[k]),
            )
        )
    for k in sorted(ta.keys() - tb.keys()):
        out.append(_line("tool", f"tool {k} 삭제", kind="del"))
    for k in sorted(ta.keys() & tb.keys()):
        if sig(ta[k]) != sig(tb[k]):
            out.append(
                _line(
                    "tool",
                    f"tool {k} 입력 변경: ({sig(ta[k])}) → ({sig(tb[k])})",
                    code=tloc(tb[k]),
                )
            )
        if sorted(map(str, ta[k].get("endpoints") or [])) != sorted(
            map(str, tb[k].get("endpoints") or [])
        ):
            out.append(_line("tool", f"tool {k} 호출 API 변경", code=tloc(tb[k])))
    # per node: the LLM's model and bound tools, the function's body and place
    na, nb = _nodes(a), _nodes(b)
    moved: list[str] = []
    for k in sorted(na.keys() & nb.keys()):
        x, y = na[k], nb[k]
        llm = lambda n: [e for e in n.get("events", []) if e["kind"] == "llm"]
        ma = {(e.get("extra") or {}).get("model") for e in llm(x)} - {None}
        mb = {(e.get("extra") or {}).get("model") for e in llm(y)} - {None}
        short = lambda s: ", ".join(sorted(m.split(":")[-1] for m in s))
        if ma and mb and short(ma) != short(mb):
            out.append(
                _line(
                    "model",
                    f"{k[1]} 노드 LLM 모델 변경: {short(ma)} → {short(mb)}",
                    *k,
                    code=v._loc(y),
                )
            )
        ba = {t for e in llm(x) for t in (e.get("extra") or {}).get("tools") or []}
        bb = {t for e in llm(y) for t in (e.get("extra") or {}).get("tools") or []}
        if bb - ba:
            out.append(
                _line(
                    "tool",
                    f"{k[1]} 노드 LLM 에 tool {', '.join(sorted(bb - ba))} 추가",
                    *k,
                    code=v._loc(y),
                )
            )
        if ba - bb:
            out.append(
                _line(
                    "tool",
                    f"{k[1]} 노드 LLM 의 tool {', '.join(sorted(ba - bb))} 제거",
                    *k,
                    code=v._loc(y),
                )
            )
        fa, fb = x.get("func") or {}, y.get("func") or {}
        if not (fa.get("qualname") and fb.get("qualname")):
            continue
        ha, _, _ = fn(show(root, sa, fa.get("file")), fa["qualname"])
        hb, _, span = fn(show(root, sb, fb.get("file")), fb["qualname"])
        if not (ha and hb):
            continue
        if ha == hb and fa.get("file") != fb.get("file"):
            moved.append(k[1])
            out.append(
                _line(
                    "move",
                    f"{k[1]} 함수 이동: {fa['file']} → {fb['file']} (내용 동일)",
                    *k,
                    code=v._loc(y),
                    span=span,
                )
            )
        elif ha != hb:
            back = _back(older, lambda sha: _body_at(root, sha, fb), hb)
            if back:
                out.append(
                    _line(
                        "revert",
                        f"{k[1]} 로직 {back} 이전 상태로 되돌림 (Revert)",
                        *k,
                        code=v._loc(y),
                        span=span,
                    )
                )
            elif llm(y) and (
                said := _strings(
                    show(root, sa, fa.get("file")),
                    show(root, sb, fb.get("file")),
                    fa["qualname"],
                    fb["qualname"],
                )
            ):
                # ponytail: any new string in an LLM node reads as prompt wording; a log message would too
                out.append(
                    _line(
                        "prompt",
                        f"{k[1]} 노드 LLM 입력 문구 변경 ({said})",
                        *k,
                        code=v._loc(y),
                        span=span,
                    )
                )
            elif list(k) not in skip_logic:
                out.append(
                    _line("logic", f"{k[1]} 함수 내부 로직 변경", *k, code=v._loc(y), span=span)
                )
    # state schema: renamed / added / removed fields
    fa_ = {
        f["name"]: f.get("type")
        for s in (a.get("schemas") or {}).values()
        for f in s.get("fields", [])
    }
    fb_ = {
        f["name"]: f.get("type")
        for s in (b.get("schemas") or {}).values()
        for f in s.get("fields", [])
    }
    gone, new = sorted(fa_.keys() - fb_.keys()), sorted(fb_.keys() - fa_.keys())
    if len(gone) == 1 and len(new) == 1 and fa_[gone[0]] == fb_[new[0]]:
        out.append(_line("state", f"state 필드 이름 변경 추정: {gone[0]} → {new[0]}"))
    else:
        out += [_line("state", f"state 필드 {x} 신규 생성", kind="add") for x in new]
        out += [_line("state", f"state 필드 {x} 삭제", kind="del") for x in gone]
    # module-level settings (temperature, constants) in changed code files; prompts and tool lists said already
    new_tools = set(tb) - set(ta)
    code = [f for f in changed_files if f["path"].endswith(".py") and not f["noise"]]
    for f in code:
        old = f.get("old") or f["path"]
        x, y = _toplevel(show(root, sa, old)), _toplevel(show(root, sb, f["path"]))
        for name in sorted(x.keys() & y.keys()):
            if (
                x[name] != y[name]
                and name not in pa
                and name not in pb
                and not any(t in y[name] for t in new_tools)
            ):
                out.append(
                    _line(
                        "config", f"{f['path']} 설정 {name} 변경: {_cut(x[name])} → {_cut(y[name])}"
                    )
                )
    # helpers: a changed def that is no node's function -> the nodes that call it (one hop)
    nodefn = {
        (
            (n.get("func") or {}).get("file"),
            ((n.get("func") or {}).get("qualname") or "").split(".")[-1],
        )
        for n in nb.values()
    }
    toolfn = {
        (
            (t.get("func") or {}).get("file"),
            ((t.get("func") or {}).get("qualname") or "").split(".")[-1],
        )
        for t in tb.values()
    }
    for f in code:
        da, db = _defs(show(root, sa, f.get("old") or f["path"])), _defs(show(root, sb, f["path"]))
        for name in sorted(n for n in da.keys() & db.keys() if (f["path"], n) not in nodefn | toolfn
                           and ast.dump(da[n], include_attributes=False) != ast.dump(db[n], include_attributes=False)):  # fmt: skip
            callers = []
            for kk, y in nb.items():
                fb = y.get("func") or {}
                _, src, _ = (
                    fn(show(root, sb, fb.get("file")), fb.get("qualname"))
                    if fb.get("qualname")
                    else (None, None, None)
                )
                if src and re.search(rf"\b{re.escape(name)}\(", src):
                    callers.append(kk)
            n = db[name]
            if not callers:  # two hops: a def in the same file calls it, and a node calls that def
                src = show(root, sb, f["path"])
                mids = [
                    m
                    for m, d in db.items()
                    if m != name
                    and re.search(rf"\b{re.escape(name)}\(", _seg(src, d) or "")
                ]
                for kk, y in nb.items():
                    fb = y.get("func") or {}
                    _, s2, _ = (
                        fn(show(root, sb, fb.get("file")), fb.get("qualname"))
                        if fb.get("qualname")
                        else (None, None, None)
                    )
                    if s2 and any(re.search(rf"\b{re.escape(m)}\(", s2) for m in mids):
                        callers.append(kk)
                if callers:
                    name = f"{mids[0]}() 내부의 {name}"
            if callers:
                g = callers[0][0]
                out += [
                    _line(
                        "logic",
                        f"{', '.join(c[1] for c in callers)} 노드가 호출하는 {name}() 로직 변경",
                        g,
                        c[1],
                        code=f"{f['path']}:{n.lineno}",
                        span=(n.lineno, n.end_lineno),
                    )
                    for c in callers[:1]
                ]
                out[-1]["also"] = [c[1] for c in callers[1:]]
            else:
                out.append(
                    _line(
                        "unexplained",
                        f"{name}() 변경 · 연결된 노드 미확인",
                        code=f"{f['path']}:{n.lineno}",
                        span=(n.lineno, n.end_lineno),
                    )
                )
    for x in out:
        x["text"] = redact.text(_end(x["text"]))
    return out


def _cut(s: str, n: int = 60) -> str:
    return s if len(s) <= n else s[: n - 1] + "…"


def _strings(ta: str, tb: str, qa: str, qb: str) -> str:
    """Inline text added to / removed from a function body: '+"Answer in Korean."'."""
    lit = lambda t, q: {n.value.strip() for n in ast.walk(_defs(t).get(q.split(".")[-1]) or ast.Module(body=[], type_ignores=[]))
                        if isinstance(n, ast.Constant) and isinstance(n.value, str) and len(n.value.strip()) >= 8}  # fmt: skip
    a, b = lit(ta, qa), lit(tb, qb)
    return " ".join(
        [f'+"{_cut(x, 40)}"' for x in sorted(b - a)][:2]
        + [f'−"{_cut(x, 40)}"' for x in sorted(a - b)][:2]
    )


def _body_at(root: str, sha: str, fb: dict) -> str | None:
    """The body hash of ``fb``'s function at ``sha``: in its file, else wherever ``def name`` was then."""
    h = fn(show(root, sha, fb.get("file")), fb.get("qualname"))[0]
    if h:
        return h
    name = (fb.get("qualname") or "").split(".")[-1]
    for hit in git(
        root, "grep", "-l", "-E", rf"def {re.escape(name)} *\(", sha, "--", "*.py"
    ).split():
        h = fn(show(root, sha, hit.split(":", 1)[1]), name)[0]
        if h:
            return h
    return None


def _const_at(root: str, sha: str, path: str, name: str) -> str | None:
    """A module-level constant's source at ``sha``: in ``path``, else wherever ``NAME =`` was then (a moved file)."""
    v_ = _toplevel(show(root, sha, path)).get(name)
    if v_ is None:
        for hit in git(
            root, "grep", "-l", "-E", rf"^{re.escape(name)} *=", sha, "--", "*.py"
        ).split()[:3]:
            v_ = _toplevel(show(root, sha, hit.split(":", 1)[1])).get(name)
            if v_ is not None:
                break
    return v_


def _back(older, at, now) -> str | None:
    """The label of the version whose change ``now`` undoes: an older version had this exact value
    (``at(sha)``: a body hash, a constant's source) and the version after it changed it."""
    if len(older) < 2 or now is None:
        return None
    hs = [at(sha) for sha, _ in older]
    for i in range(
        len(hs) - 2, -1, -1
    ):  # newest older version first; the last one is the version before
        if hs[i] == now and hs[i + 1] != now:
            return older[i + 1][1]
    return None


def explain(
    old: dict, new: dict, root: str, sa: str, sb: str, older: list[tuple[str, str]] = ()
) -> dict:
    """``versions.diff`` plus ``extra`` lines, with what to colour on the map (``nodes``, ``edges``) and
    ``noise`` (None, "tests" = tests/docs only, "format" = formatting only, "move" = file places only)."""
    d = v.diff(old, new)
    fl = files(root, sa, sb)
    code = [f for f in fl if not f["noise"]]
    # a node with a structural sentence already (new call, reads a field) gets no extra "logic changed"
    ex = extra(old, new, root, sa, sb, fl, older, skip_logic=d["changed"])
    base = [dict(x, tag=_tag(x), text=_end(x["text"])) for x in d["lines"] if x["kind"] != "keep"]
    # a state rename: one sentence naming the nodes, not a read/write pair per node
    for r in [x for x in ex if x["tag"] == "state" and "이름 변경" in x["text"]]:
        old_, new_ = re.match(r"state 필드 이름 변경 추정: (\S+) → (\S+)", r["text"]).groups()
        hit = [
            x
            for x in base
            if x["tag"] == "state"
            and re.search(rf"state ({re.escape(old_)}|{re.escape(new_)}) (읽기|쓰기)", x["text"])
        ]
        names = list(dict.fromkeys(x["node"] for x in hit))
        if names:
            r["text"] += f" ({', '.join(names)})"
            r["graph"], r["node"], r["also"] = hit[0]["graph"], names[0], names[1:]
        base = [x for x in base if x not in hit]
    # files moved (a package rename): a call to old.module.x and to new.module.x is the same call
    mods = {
        _mod(f["old"]): _mod(f["path"]) for f in fl if f.get("old") and f["path"].endswith(".py")
    }
    if mods:
        norm = lambda t: re.sub(
            r"[\w.]+",
            lambda m: next(
                (m[0].replace(o, n_, 1) for o, n_ in mods.items() if m[0].startswith(o)), m[0]
            ),
            t,
        )
        key = lambda x: (
            x["node"],
            norm(re.sub(r"^\S+ 노드(에|의) | (추가|제거)$", "", x["text"])),
        )
        adds = {key(x) for x in base if x["tag"] == "call" and x.get("op") == "add"}
        dels = {
            key(x) for x in base if x["tag"] == "call" and x.get("op") == "del"
        }
        base = [x for x in base if x["tag"] != "call" or key(x) not in adds & dels]
    mv = [x for x in ex if x["tag"] == "move"]
    if len(mv) >= 3:  # many functions moved: one sentence
        pairs = {re.search(r"함수 이동: (\S+) → (\S+)", x["text"]).groups() for x in mv}
        src, dst = (os.path.commonpath([p[i] for p in pairs]) or "." for i in (0, 1))
        one = _line("move", f"함수 {len(mv)}개 이동: {src}/ → {dst}/ (내용 동일)")
        one["also"] = [x["node"] for x in mv]
        ex = [x for x in ex if x["tag"] != "move"] + [one]
    got = judge(old, new, root, sa, sb, fl)
    lines = _judged(base + ex, got, new)
    for x in lines:
        x["text"], x["sub"] = redact.text(x["text"]), redact.text(x.get("sub") or "")
    keep = [x for x in d["lines"] if x["kind"] == "keep"]
    fmt = bool(code) and all(
        f["path"].endswith(".py")
        and _same_ast(show(root, sa, f.get("old") or f["path"]), show(root, sb, f["path"]))
        for f in code
    )
    noise = None
    if fl and not code:
        noise = "tests"
    elif fmt and not any(x["tag"] not in ("move",) for x in lines):
        noise = "format" if not any(f.get("old") for f in code) else "move"
    elif code and lines and all(x["tag"] == "move" for x in lines):
        noise = "move"
    if bool((old.get("meta") or {}).get("static")) != bool((new.get("meta") or {}).get("static")):
        lines.insert(
            0,
            _line(
                "unexplained",
                "한쪽 지도는 import 실패로 코드만 읽어 그림 · 아래 비교는 부정확할 수 있음",
            ),
        )
    if not lines and code and not noise:
        lines.append(
            _line(
                "unexplained",
                f"코드 파일 {len(code)}개 변경 · 지도상 변화 미확인",
            )
        )
    nodes = list(
        dict.fromkeys((x["graph"], x["node"]) for x in lines if x["node"] and x["tag"] != "route")
    )
    edges = []
    for x in lines:
        if x["tag"] == "route" and x.get("edge"):
            edges.append([*x["edge"], "add" if x["kind"] == "add" else "del"])
    return {"lines": lines, "keep": keep[0]["text"] if keep else "", "nodes": [list(k) for k in nodes], "edges": edges,
            "added": d["added"], "removed": d["removed"], "changed": d["changed"], "rename": d["rename"],
            "noise": noise, "files": len(fl), "empty": not lines, "judge": got}  # fmt: skip


SAY = {"new": "추가", "gone": "삭제", "changed": "변경"}
SAID = re.compile(r"함수 내부 로직 변경$|\(\) 로직 변경$|\(\) 변경 · 연결된 노드 미확인$")


def judge(old: dict, new: dict, root: str, sa: str, sb: str, fl: list[dict]) -> list[dict]:
    """The order of decisions, before and after, of every function the change touched (logic.compare)."""
    nodes: dict[tuple[str, str], list[str]] = {}
    for (_, n), x in _nodes(new).items():
        f = x.get("func") or {}
        if f.get("file") and f.get("qualname"):
            at = nodes.setdefault((f["file"], f["qualname"].split(".")[-1]), [])
            at += [n] if n not in at else []
    ch = [(f.get("old") or f["path"], f["path"]) for f in fl if f["path"].endswith(".py") and not f["noise"]]
    if not ch:
        return []
    try:
        return logic.compare(logic.Src(root, sa, logic.map_events(old)), logic.Src(root, sb, logic.map_events(new)), ch, nodes)
    except (RecursionError, ValueError, KeyError, AttributeError, TypeError, IndexError, OSError):
        return []  # the sentences stay as they were


def _judged(lines: list[dict], got: list[dict], new: dict) -> list[dict]:
    """``lines`` with "함수 내부 로직 변경" told as what changed in the decisions (``sub``; ``cmp`` = the key of the comparison),
    and without the sentences the comparison already tells (a model call, a pattern or threshold in a constant)."""
    graph = {n: g for g, n in reversed(_nodes(new))}
    told: set[str] = set()  # constants a changed step names
    for d in got:
        name, by = d["fn"].split(".")[-1], d.get("by")
        who = d["nodes"] or (by[0] if by else [])
        at = [x for x in lines if x["tag"] in ("logic", "unexplained") and SAID.search(x["text"]) and (
            x["code"] == f"{d['file']}:{d['line']}" or d["nodes"] and x["node"] in d["nodes"] and "호출하는" not in x["text"])]  # fmt: skip
        if d.get("error"):
            continue
        key = f"{d['file']}::{d['fn']}"
        if d.get("keep"):  # the function changed, its decisions did not
            for x in at:
                x.update(sub="판단은 그대로", tag="logic", text=f"{x['node'] if d['nodes'] else name} 함수 변경", cmp=key)
            continue
        for r in d["rows"]:
            for s in (r["a"], r["b"]):
                if r["op"] == "~" and s:
                    g = s.get("gate") or {}
                    told |= {x for x in (g.get("name"), *[q["name"] for q in s.get("regex", [])], (s.get("choices") or {}).get("name")) if x}
                    told |= set(re.findall(r"[A-Z][A-Z0-9_]{2,}", s.get("ask") or "")) if "value" in r["what"] else set()
        if d["nodes"] and (rv := next((x for x in lines if x["tag"] == "revert" and x["node"] in d["nodes"] and "로직" in x["text"]), None)):
            rv.update(sub=d["sub"], cmp=key)
            continue
        only = d["rows"] and all(r["op"] == "~" and set(r["what"]) <= {"input", "form"} for r in d["rows"])
        if not who and not at or only and not at:  # not on the map (the tab lists it); an LLM's input wording has its own sentence
            continue
        x = at[0] if at else _line("logic", "", graph.get(who[0], "") if who else "", who[0] if who else "", {"new": "add", "gone": "del"}.get(d["what"], "chg"), f"{d['file']}:{d['line']}", (d["line"], d["end"]))
        x["also"] = [n for n in who if n != x["node"]]
        x["text"] = f"{x['node']} 판단 변경" if d["nodes"] and d["what"] == "changed" else f"{name} 판단 변경" if d["what"] == "changed" else f"{name} 함수 {SAY[d['what']]}"
        x["sub"] = d["sub"] + (f" · {', '.join(who[:2])}{f' 외 {len(who) - 2}' if len(who) > 2 else ''} 노드가 호출" if who and not d["nodes"] else "")
        x["tag"], x["cmp"] = "logic", key
        if not at:
            lines.append(x)
        lines[:] = [y for y in lines if y is x or not (y in at or _said_by(y, d) or _wording(y, d))]
    return [x for x in lines if not (x["tag"] == "config" and (m := re.search(r" 설정 (\S+) 변경: ", x["text"])) and m[1] in told)]


def _wording(x: dict, d: dict) -> bool:
    """An "LLM input wording" sentence: the texts in it that are results or conditions of a changed step go; True when none is left."""
    if x["tag"] != "prompt" or x["node"] not in d["nodes"] or " 노드 LLM 입력 문구 변경 (" not in x["text"]:
        return False
    head, said = x["text"].split(" (", 1)
    told, bits = json.dumps(d["rows"], ensure_ascii=False), re.findall(r'[+−]".*?"(?=\)$| [+−]")', said)
    left = [b for b in bits if json.dumps(b[2:-1].rstrip("…"), ensure_ascii=False)[1:-1] not in told]
    x["text"] = f"{head} ({' '.join(left)})" if left else x["text"]
    return bool(bits) and not left


def _said_by(x: dict, d: dict) -> bool:
    """A "node calls an LLM" sentence whose call is a step the comparison adds or removes."""
    m = re.search(r"(?:에|의) (?:LLM|판정 모델) 호출.* (추가|제거)$", x["text"]) if x["tag"] == "call" and x["node"] in d["nodes"] else None
    return bool(m) and any(r["op"] == ("+" if m[1] == "추가" else "-") and (r["b"] or r["a"])["kind"] in ("llm", "decision") for r in d["rows"])  # type: ignore[index]


def _mod(path: str) -> str:
    return re.sub(r"(/__init__)?\.py$", "", path).replace("/", ".")


def _tag(x: dict) -> str:
    t = x["text"]
    if x.get("area") == "infra":
        return "infra"
    if x.get("what") in ("route", "node", "state"):
        return x["what"]
    if "state" in t:
        return "state"
    return "call"


def chips(e: dict) -> list[str]:
    """Short tags for a version row from ``explain``: 노드 +1 −1, 경로 +1 −1, 프롬프트, 로직 2 ..."""
    L = e["lines"]
    out = []
    na, nd = len(e["added"]), len(e["removed"])
    if na or nd:
        out.append(
            "노드 " + " ".join(x for x in (f"+{na}" if na else "", f"−{nd}" if nd else "") if x)
        )
    ea, ed = (
        sum(1 for x in L if x["tag"] == "route" and x["kind"] == "add"),
        sum(1 for x in L if x["tag"] == "route" and x["kind"] == "del"),
    )
    if ea or ed:
        out.append(
            "경로 " + " ".join(x for x in (f"+{ea}" if ea else "", f"−{ed}" if ed else "") if x)
        )
    names = {
        "prompt": "프롬프트",
        "tool": "tool",
        "model": "모델",
        "logic": "로직",
        "state": "state",
        "config": "설정",
        "revert": "되돌림",
        "move": "이동",
        "call": "Call",
        "infra": "인프라",
    }
    for tag, nm in names.items():
        n = sum(1 for x in L if x["tag"] == tag)
        if n:
            out.append(nm if n == 1 else f"{nm} {n}")
    return out[:4]


# --------------------------------------------------------------------------- the app (lgs app)
ENGINE = 3  # bump when the sentences change: cached results are keyed by it
LIST_N = 20


def older_of(root: str, sha: str, n: int = 20) -> list[tuple[str, str]]:
    """Merges up to ``sha`` (oldest first, ``sha`` last) with a label, for revert detection."""
    rows = v.listing(root, sha, limit=n)
    if not rows or rows[0]["sha"] != sha:
        rows = v.listing(root, sha, True, 1) + rows
    return [(r["sha"], f"#{r['pr']}" if r["pr"] else r["short"]) for r in reversed(rows)]


_memo: dict[tuple, dict] = {}  # pairs with the working map: keyed by its model.json mtime
_bg: dict[str, list] = {}  # path -> pairs waiting for their sentences (one worker per path)
_bg_lock = threading.Lock()


def cached(app, path: str, a: str, b: str, older=None, wait: bool = True) -> dict | None:
    """``explain`` for two versions whose maps the app has, cached on disk per pair (in memory
    for the working map). ``wait=False``: None now, computed by a background worker (lists
    answer at once; the sentences come with a later poll, see ``pending``)."""
    import json

    from langgraph_swagger.app import STATE_DIR, code_root

    root = code_root(app.entry(path))
    head = git(root, "rev-parse", "HEAD").strip()
    f = app._vmaps(path) / "changes" / f"{ENGINE}-{a[:12]}-{b[:12]}.json"
    key = None
    if head in (a, b):
        try:
            key = (path, a, b, os.stat(os.path.join(root, STATE_DIR, "model.json")).st_mtime_ns)
        except OSError:
            pass
        if key in _memo:
            return _memo[key]
    elif f.exists():
        try:
            return json.loads(f.read_text("utf-8"))
        except (OSError, ValueError):
            pass
    if not wait:  # None: only what is cached already (no background work)
        if wait is not None:
            _later(app, path, a, b, older)
        return None
    ma, mb = app.version_model(path, a), app.version_model(path, b)
    if not (ma and mb):
        return None
    e = explain(ma, mb, root, a, b, older if older is not None else older_of(root, a))
    if head in (a, b):
        if key:
            if len(_memo) > 64:
                _memo.clear()
            _memo[key] = e
    else:
        try:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps(e, ensure_ascii=False), "utf-8")
        except OSError:
            pass
    return e


def _later(app, path: str, a: str, b: str, older) -> None:
    with _bg_lock:
        q = _bg.setdefault(path, [])
        if any(x[:2] == (a, b) for x in q):
            return
        q.append((a, b, older))
        if len(q) > 1:
            return  # the worker is running and will get to it
    threading.Thread(target=_drain, args=(app, path), daemon=True).start()


def _drain(app, path: str) -> None:
    while True:
        with _bg_lock:
            q = _bg.get(path)
            if not q:
                _bg.pop(path, None)
                return
            a, b, older = q[0]
        try:
            cached(app, path, a, b, older)
        except Exception:  # one odd pair must not stop the others; it is tried again next list
            pass
        with _bg_lock:
            q.pop(0)


def pending(path: str) -> int:
    """Pairs whose sentences the background worker has not written yet."""
    with _bg_lock:
        return len(_bg.get(path) or ())


@lru_cache(maxsize=512)  # keyed by commit SHAs: never changes
def _body(root: str, sha: str, merge: bool) -> str:
    """The PR description without GitHub: the merge commit message (after the title), or the squash body."""
    b = git(root, "log", "-1", "--format=%b", sha)
    lines = b.strip("\n").splitlines()
    if merge and lines:
        lines = lines[1:]  # GitHub puts the PR title on the first body line
    text = redact.text("\n".join(ln for ln in lines if not CO.match(ln)).strip())
    return (
        "" if re.match(r"^\s*\*\s", text) else text
    )  # a squash body listing commits is no description


# --------------------------------------------------------------------------- filters (period, person, text)
DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
PAGE_MAX = 200  # rows one filtered answer carries ("더 보기" asks again with 20 more)
_deep_lock = threading.Lock()
_deep_done: dict[str, str] = {}  # map checkout -> the oldest day fetched for ("" = all of it)


@lru_cache(maxsize=32)  # keyed by the tip and the oldest commit: a new merge or a deeper history is a new key
def period(root: str, tip: str, since: str, until: str, oldest: str, commits: bool = False) -> list[dict]:
    """PR merges (``commits``: every commit) on ``tip``'s first-parent line between two days (either
    may be ""), newest first, with the files each changed (against its first parent). One ``git log``."""
    args = ["log", "--first-parent", "-m", "--name-only", "--relative", "--format=%x1e%H%x1f%h%x1f%s%x1f%b%x1f%an%x1f%cI%x1d"]
    if since:
        args.append(f"--since={since} 00:00:00")
    if until:
        args.append(f"--until={until} 23:59:59")
    rows = []
    for rec in git(root, *args, tip, timeout=120).split("\x1e"):
        head, _, names = rec.partition("\x1d")
        f = head.split("\x1f")
        if len(f) < 6:
            continue
        sha, short, subject, body, author, date = f[:6]
        if m := history.MERGE.match(subject):
            pr, title = int(m[1]), (body.strip().splitlines() or [subject])[0]
            body = "\n".join(body.splitlines()[1:])
        elif m := history.SQUASH.match(subject):
            pr, title = int(m[2]), m[1]
        elif commits:
            pr, title = None, subject
        else:
            continue
        if rows and rows[-1]["sha"] == sha:  # -m prints a merge once per parent; first parent only here
            continue
        rows.append({"sha": sha, "short": short, "subject": title, "pr": pr, "by": author, "date": date,
                     "summary": history.summary(body), "paths": [x for x in names.split("\n") if x.strip()]})  # fmt: skip
    return rows


def _whos(app, path: str, root: str, shas: list[str]) -> dict[str, dict]:
    """``who`` for many merges: from the project's disk cache, the rest 8 at a time (then saved)."""
    import json
    from concurrent.futures import ThreadPoolExecutor

    f = app._vmaps(path) / "changes" / "who.json"
    try:
        have = json.loads(f.read_text("utf-8"))
    except (OSError, ValueError):
        have = {}
    miss = [s for s in shas if s not in have]
    if miss:
        with ThreadPoolExecutor(8) as ex:
            have.update(zip(miss, ex.map(lambda s: who(root, s), miss)))
        try:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps(have, ensure_ascii=False), "utf-8")
        except OSError:
            pass
    return {s: have[s] for s in shas}


def _node_files(root: str, q: str) -> set[str]:
    """Files holding the nodes whose name contains ``q`` (the working map), so "search a node" works."""
    import json

    from langgraph_swagger.app import STATE_DIR

    try:
        with open(os.path.join(root, STATE_DIR, "model.json"), encoding="utf-8") as fh:
            m = json.load(fh)
    except (OSError, ValueError):
        return set()
    return {(n.get("func") or {}).get("file") for g in m.get("graphs", []) for n in g.get("nodes", [])
            if q in str(n.get("name", "")).lower() and (n.get("func") or {}).get("file")}  # fmt: skip


def _deepen(e: dict, root: str, ref: str, since: str) -> dict:
    """A shallow history that may stop inside the period: fetch more of it, in the app's map checkout
    only (the user's own folder is never fetched into). ``{note, deep|shallow}`` for the header."""
    if git(root, "rev-parse", "--is-shallow-repository").strip() != "true":
        return {}
    first = (git(root, "log", "--first-parent", "--format=%cs", ref).split() or [""])[-1]
    if since and first and since >= first:
        return {}  # the period is all here
    if root in _deep_done and (_deep_done[root] == "" or (since and _deep_done[root] <= since)):
        return {}  # fetched for this period already: the history simply starts later
    if e.get("source") != "remote" or not e.get("branch"):
        return {"note": f"이 폴더의 git 기록이 {first} 까지만 있습니다(얕은 복제). 작업 폴더는 건드리지 않아 그 이전 머지는 보이지 않습니다. 원격 브랜치로 열면 지도용 checkout 에 이전 기록을 가져옵니다.", "shallow": True}
    from langgraph_swagger import gitsync

    how = f"--shallow-since={since}" if since else "--unshallow"
    with _deep_lock:
        r = gitsync.git(["-C", root, "fetch", "--no-tags", how, "origin", gitsync.refspec(e["branch"])], timeout=300)
    if r.returncode:
        msg = ((r.stderr or "").strip().splitlines() or [""])[-1]
        return {"note": f"git 기록이 {first} 까지만 있어 이전 기록을 가져오려 했지만 실패했습니다: {redact.text(msg)[:160]}", "shallow": True}
    _deep_done[root] = since
    return {"note": f"git 기록이 {first} 까지만 있어 지도용 checkout 에 이전 기록을 더 가져왔습니다 (git fetch {how}).", "deep": True}


def _names(ex: dict) -> list[str]:
    """The node names a pair's sentences are about (what the graph marks, and the ``also`` ones)."""
    return [k[1] for k in ex["nodes"]] + [n for x in ex["lines"] for n in x.get("also") or ()] + [
        n for x in ex["edges"] for n in x[1:3]
    ]


def filtered(app, path: str, e: dict, root: str, ref: str, f: dict, n: int, commits: bool = False) -> tuple[list[dict], dict]:
    """The merges matching a filter (period, person, text; they combine), first ``n`` of them with
    ``prev`` set, and the header facts: total, the period's people, a note on a short history."""
    since, until = (x if DAY.match(x or "") else "" for x in (f.get("since"), f.get("until")))
    note = _deepen(e, root, ref, since)
    tip = git(root, "rev-parse", ref).strip()
    rows = period(root, tip, since, until, (git(root, "log", "--first-parent", "--format=%h", ref).split() or [""])[-1], commits)
    people = _whos(app, path, root, [r["sha"] for r in rows])
    names: dict[str, int] = {}
    for r in rows:
        for p in dict.fromkeys(people[r["sha"]]["authors"] + people[r["sha"]]["co"]):
            names[p] = names.get(p, 0) + 1
    want, q = f.get("who") or "", (f.get("q") or "").strip().lower()
    nf = _node_files(root, q) if q and not q.lstrip("#").isdigit() else set()
    hit = []
    for i, r in enumerate(rows):
        w = people[r["sha"]]
        if want and want not in w["authors"] + w["co"]:
            continue
        prev = rows[i + 1]["sha"] if i + 1 < len(rows) else (git(root, "rev-parse", f"{r['sha']}^1").strip() or r["sha"])
        by_file = False
        if q and not (
            (q.lstrip("#").isdigit() and int(q.lstrip("#")) == r["pr"]) or q in r["subject"].lower()
            or any(q in p.lower() for p in r["paths"])
        ):
            if not nf.intersection(r["paths"]):
                continue
            # a node name: the merge touched a file holding it. With both maps at hand, only when the
            # sentences name the node; without, it stays, marked "by file" (the maps come later)
            ex = cached(app, path, prev, r["sha"], wait=None)
            if ex is not None and not any(q in x.lower() for x in _names(ex)):
                continue
            by_file = ex is None
        hit.append({**r, "prev": prev, "by_file": by_file})
    return hit[:n], {"total": len(hit), "authors": sorted(names, key=lambda k: (-names[k], k)), **note}


def listing(app, path: str, n: int = LIST_N, f: dict | None = None, commits: bool = False) -> dict:
    """The Versions screen: the last ``n`` merges (``commits``: every commit), newest first, each with
    people, files, sentences."""
    from langgraph_swagger.app import _ver_ctx

    e = app.entry(path)
    root, _, _, ref = _ver_ctx(e)
    head = git(root, "rev-parse", "HEAD").strip()
    meta: dict = {}
    if f:  # a filter: any period, person or text, from the whole history (fetched deeper if needed)
        rows, meta = filtered(app, path, e, root, ref, f, n, commits)
        people = _whos(app, path, root, [r["sha"] for r in rows])
    else:  # the fast default: the latest ``n``
        rows, people = v.listing(root, ref, commits, limit=n), {}
        if head and not any(r["sha"] == head for r in rows):  # the map's own commit (no PR) on top
            rows = v.listing(root, head, True, 1) + rows[: n - 1]
        first = git(root, "rev-list", "--max-parents=0", "-n1", ref).strip()
        for i, r in enumerate(rows):
            r["prev"] = (
                rows[i + 1]["sha"]
                if i + 1 < len(rows)
                else (git(root, "rev-parse", f"{r['sha']}^1").strip() or first)
            )
    slug = history.slug_of(root)
    gh = [
        {
            "sha": r["sha"],
            "pr": r["pr"],
            "title": r["subject"],
            "summary": r["summary"],
            "by": r["by"],
            "date": r["date"],
        }
        for r in rows
        if r["pr"]
    ]
    try:
        history.enrich(gh, slug, timeout=6)
    except Exception:  # GitHub is a bonus: the commit text stands in
        gh = []
    ghs = {m["sha"]: m for m in gh}
    if (
        slug and gh
    ):  # the PR descriptions enrich cached (it keeps only the first sentence on the merge)
        import json

        try:
            bodies = json.loads(history._cache_file(slug).read_text("utf-8"))
        except (OSError, ValueError):
            bodies = {}
        for m in gh:
            m["body"] = redact.text((bodies.get(m["sha"]) or {}).get("body") or "")
    have = {f.stem for f in app._vmaps(path).glob("*.json")} if app._vmaps(path).exists() else set()
    reused = {f.stem: f.read_text().strip() for f in app._vmaps(path).glob("*.reused")}
    older = [(r["sha"], f"#{r['pr']}" if r["pr"] else r["short"]) for r in reversed(rows)]
    out, need, late = [], [], 0
    for i, r in enumerate(rows):
        g = ghs.get(r["sha"]) or {}
        merge = len(git(root, "rev-list", "--parents", "-n1", r["sha"]).split()) > 2
        fl = files(root, r["prev"], r["sha"])
        ok = lambda x: x == head or x in have
        ex = (
            cached(
                app, path, r["prev"], r["sha"], older[: len(rows) - i - 1] or [(r["prev"], "이전 버전")],
                wait=False,
            )
            if ok(r["sha"]) and ok(r["prev"])
            else None
        )
        if ex is None:
            miss = [x for x in (r["sha"], r["prev"]) if not ok(x)]
            need += miss
            late += not miss  # asked for just now: the worker may be done before this answer is, and the screen must still ask again
        out.append({
            "sha": r["sha"], "short": r["short"], "prev": r["prev"], "pr": r["pr"], "title": g.get("title") or r["subject"],
            "date": g.get("date") or r["date"], "who": people.get(r["sha"]) or who(root, r["sha"]), "gh_author": g.get("author") or "", "gh_merger": g.get("by") if g.get("gh") else "",
            "body": (g.get("body") if g.get("gh") else None) or _body(root, r["sha"], merge), "gh": bool(g.get("gh")), "url": g.get("url"),
            "merge": merge, "files": len(fl), "add": sum(f["add"] for f in fl), "del": sum(f["del"] for f in fl),
            "noise": ex["noise"] if ex else ("tests" if fl and all(f["noise"] for f in fl) else None),
            "lines": ex["lines"] if ex else None, "nodes": ex["nodes"] if ex else [], "edges": ex["edges"] if ex else [],
            "removed": ex["removed"] if ex else [], "rename": ex.get("rename", []) if ex else [], "chips": chips(ex) if ex else [],
            "current": r["sha"] == head, "reused": reused.get(r["sha"]), "by_file": bool(r.get("by_file")),
        })  # fmt: skip
    return {"rows": out, "no_git": not has_git(), "ref": ref, "head": head, "need": list(dict.fromkeys(need)), "build": app.vbuild.get(path), "pending": max(pending(path), late),
            "repo_url": f"https://github.com/{slug[0]}/{slug[1]}" if slug else None, **meta,
            "saved": (app.prefs.get("chg_filter") or {}).get(path)}  # fmt: skip


def origin(app, path: str, file: str, line: int) -> dict:
    """The listed merge that brought ``file:line`` in (git blame), for Refactoring's "이 상태를 만든 머지"."""
    from langgraph_swagger.app import _ver_ctx

    if line < 1 or not file or file.startswith(("/", "-")) or ".." in file.split("/"):
        return {"sha": None}
    root, _, _, ref = _ver_ctx(app.entry(path))
    c = (git(root, "blame", "--porcelain", "-L", f"{line},{line}", "--", file).split() or [""])[0]
    if not re.fullmatch(r"[0-9a-f]{40}", c) or set(c) == {"0"}:
        return {"sha": None}  # not committed yet
    for r in v.listing(root, ref, limit=LIST_N):
        if c in git(root, "rev-list", f"{r['sha']}^1..{r['sha']}").split():
            return {"sha": r["sha"], "short": r["short"], "pr": r["pr"], "title": r["subject"]}
    return {"sha": None}


def route(app, url_path: str, q: dict) -> dict:
    """GET /api/changes (the list), /api/changes/diff?a=&b= (the files changed), /api/logic/compare?a=&b= (the decisions)."""
    from langgraph_swagger.app import code_root

    if url_path == "/api/changes":
        f = {k: q[k] for k in ("since", "until", "who", "q", "all") if q.get(k)}
        if q.get("save"):  # the user changed the filter: the next visit starts from it
            app.prefs.setdefault("chg_filter", {})[q["path"]] = {k: q.get(k, "") for k in ("p", "since", "until", "who", "q", "c") if k != "c" or q.get(k)}
            app.save_prefs()
        n = min(int(q.get("n") or LIST_N), PAGE_MAX if f else 60)
        return listing(app, q["path"], n, f or None, q.get("c") == "1")
    if url_path == "/api/changes/origin":
        return origin(app, q["path"], q.get("file", ""), int(q.get("line") or 0))
    if url_path == "/api/logic/compare":  # None: the two maps are not both here yet
        a, b = q.get("a", ""), q.get("b", "")
        if not (re.fullmatch(r"[0-9a-f]{7,40}", a) and re.fullmatch(r"[0-9a-f]{7,40}", b)):
            return {"error": "커밋을 알 수 없습니다."}
        e = cached(app, q["path"], a, b)
        return {"fns": e.get("judge", [])} if e else {"need": "build"}
    if url_path == "/api/changes/diff":
        a, b = q.get("a", ""), q.get("b", "")
        if not (re.fullmatch(r"[0-9a-f]{7,40}", a) and re.fullmatch(r"[0-9a-f]{7,40}", b)):
            return {"error": "커밋을 알 수 없습니다."}
        return {"files": unified(code_root(app.entry(q["path"])), a, b)}
    return {"error": "unknown"}


if __name__ == "__main__":  # self-check on a throwaway git repo: people, files, diff, revert, noise
    import json
    import os
    import subprocess
    import tempfile
    from pathlib import Path

    d = tempfile.mkdtemp()
    env = {
        **os.environ,
        "GIT_AUTHOR_DATE": "2026-01-01T00:00:00",
        "GIT_COMMITTER_DATE": "2026-01-01T00:00:00",
    }
    sh = lambda *a, **k: subprocess.run(
        ["git", "-C", d, *a], check=True, capture_output=True, text=True, env={**env, **k}
    ).stdout.strip()

    def w(p: str, t: str) -> None:
        f = Path(d, p)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(t)

    sh("init", "-q", "-b", "main")
    sh("config", "user.name", "Merger")
    sh("config", "user.email", "m@x")
    w("a.py", "def node(s):\n    return {'x': 1}\n\ndef helper(q):\n    return q\n")
    sh("add", ".")
    sh("commit", "-qm", "init")
    c0 = sh("rev-parse", "HEAD")
    sh("checkout", "-qb", "feat")
    w("a.py", "def node(s):\n    return {'x': 2}\n\ndef helper(q):\n    return q\n")
    sh("commit", "-qam", "two\n\nCo-authored-by: Pair Person <p@x>", GIT_AUTHOR_NAME="Ann Author")
    sh("checkout", "-q", "main")
    sh("merge", "-q", "--no-ff", "feat", "-m", "Merge pull request #1 from o/feat")
    c1 = sh("rev-parse", "HEAD")
    assert who(d, c1) == {"authors": ["Ann Author"], "co": ["Pair Person"], "merger": "Merger"}, (
        who(d, c1)
    )
    w("a.py", "def node(s):\n    return {'x': 1}\n\ndef helper(q):\n    return q\n")
    w("tests/test_a.py", "x = 1\n")
    sh("add", ".")
    sh(
        "commit",
        "-qm",
        "Revert two (#2)\n\nCo-authored-by: Bo <b@x>",
        GIT_AUTHOR_NAME="Sam Squash",
        GIT_COMMITTER_NAME="GitHub",
    )
    c2 = sh("rev-parse", "HEAD")
    assert who(d, c2) == {"authors": ["Sam Squash"], "co": ["Bo"], "merger": ""}, who(d, c2)
    fs = files(d, c1, c2)
    assert {f["path"]: (f["add"], f["del"], f["noise"]) for f in fs} == {
        "a.py": (1, 1, False),
        "tests/test_a.py": (1, 0, True),
    }, fs
    u = unified(d, c1, c2)
    a = next(f for f in u if f["path"] == "a.py")
    assert (
        a["hunks"][0]["lines"][0][:3] == [" ", 1, 1]
        and ["-", 2, None, "    return {'x': 2}"] in a["hunks"][0]["lines"]
    ), a
    m = {
        "graphs": [
            {
                "id": "main",
                "kind": "main",
                "nodes": [
                    {
                        "name": "node",
                        "events": [],
                        "reads": [],
                        "writes": [],
                        "func": {"file": "a.py", "line": 1, "qualname": "node"},
                    }
                ],
                "edges": [],
            }
        ]
    }
    e = explain(m, m, d, c1, c2, [(c0, "init"), (c1, "#1")])
    assert [x["text"] for x in e["lines"]] == ["node 로직 #1 이전 상태로 되돌림 (Revert)"] and e[
        "nodes"
    ] == [["main", "node"]], e["lines"]
    assert explain(m, m, d, c0, c1)["lines"][0]["tag"] == "logic"
    w("a.py", "def node(s):\n    return {'x':  1}\n\n\ndef helper(q):\n    return q\n")
    sh("commit", "-qam", "fmt")
    assert explain(m, m, d, c2, sh("rev-parse", "HEAD"))["noise"] == "format"
    assert explain(m, m, d, c1, c2)["noise"] is None
    per = period(d, sh("rev-parse", "HEAD"), "", "", "x")  # the filters' index: PR merges, files per merge
    assert [(r["pr"], r["paths"]) for r in per] == [(2, ["a.py", "tests/test_a.py"]), (1, ["a.py"])], per
    assert period(d, sh("rev-parse", "HEAD"), "2026-01-02", "", "x") == []
    w("b.py", "MAX = 5\n\ndef node(s):\n    if s['n'] > MAX:\n        return {'x': 1}\n    return {'x': 2}\n")
    sh("add", ".")
    sh("commit", "-qm", "three")
    c3 = sh("rev-parse", "HEAD")
    w("b.py", "MAX = 3\n\ndef node(s):\n    if s['n'] > MAX:\n        return {'x': 1}\n    return {'x': 2}\n")
    sh("commit", "-qam", "four")
    c4 = sh("rev-parse", "HEAD")
    m2 = {"graphs": [{"id": "main", "kind": "main", "nodes": [{"name": "limit", "events": [], "reads": [], "writes": [], "func": {"file": "b.py", "line": 3, "qualname": "node"}}], "edges": []}]}
    e4 = explain(m2, m2, d, c3, c4)  # only the constant changed: told on the node, once
    assert [(x["text"], x["sub"], x["cmp"]) for x in e4["lines"]] == [("limit 판단 변경", "조건 변경 1 (기준 5 → 3)", "b.py::node")], e4["lines"]
    print(json.dumps(chips(e), ensure_ascii=False), "changes ok")
