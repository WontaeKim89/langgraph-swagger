# ruff: noqa: E501
"""The Versions screen: which maps a branch went through, and what changed between two.

A version is a commit the map was drawn from: by default the merges on the tracked branch
(first-parent history), or every commit. Maps of past commits are built on demand in the
hidden trace checkout (``App._trace_map``) and cached per SHA; ``sweep`` keeps the cache
small. ``diff`` compares two models and says what changed in sentences, with code
locations: nodes, routes, calls (LLM / tool / HTTP / ...), and the state fields a node
reads and writes.
"""

from __future__ import annotations

import re
import time
from pathlib import Path

from langgraph_swagger import history

KEEP_MAPS = 30
MAX_BYTES = 1 << 30
KIND_KO = {"llm": "LLM 호출", "decision": "판정 모델 호출", "tool": "tool 호출", "http": "HTTP 호출",
           "interrupt": "사람 확인(HITL)", "subgraph": "sub-graph 호출", "embedding": "임베딩 호출",
           "dispatch": "분기 dispatch", "command": "Command 이동", "resource": "저장소 사용"}  # fmt: skip


def listing(root: str, rev: str, all_commits: bool = False, limit: int = 30) -> list[dict]:
    """Newest first: ``{sha, short, subject, pr, by, date, body}`` (``pr`` None for a plain commit)."""
    args = ["log", "--first-parent", f"-{limit if all_commits else 400}", f"--format={history.FMT}", rev]
    out, rows = history._git(root, *args), []
    for rec in out.split("\x1e"):
        f = rec.strip("\n").split("\x1f")
        if len(f) < 6:
            continue
        sha, short, subject, body, author, date = f[:6]
        pr = title = None
        if m := history.MERGE.match(subject):
            pr, title = int(m[1]), (body.strip().splitlines() or [subject])[0]
        elif m := history.SQUASH.match(subject):
            pr, title = int(m[2]), m[1]
        if not all_commits and pr is None:
            continue
        text = "\n".join(body.splitlines()[1:]) if history.MERGE.match(subject) else body
        rows.append({"sha": sha, "short": short, "subject": title or subject, "pr": pr, "by": author,
                     "date": date, "summary": history.summary(text)})  # fmt: skip
        if len(rows) >= limit:
            break
    return rows


# --------------------------------------------------------------------------- comparing two maps
def _gname(g: dict) -> str:
    if g.get("kind") == "main":
        return "main"
    p = [x for x in re.split(r"[./]", str(g.get("name") or g.get("id"))) if x]
    last = p.pop() if p else str(g.get("id"))
    while p and (last.startswith("_") or re.fullmatch(r"graph|compiled|app|workflow", last)):
        last = p.pop()
    return last


def _ev(e: dict) -> str:
    x = e.get("extra") or {}
    what = x.get("url") or x.get("tool") or x.get("graph") or e.get("label") or ""
    if e["kind"] == "http" and x.get("method"):
        what = f"{x['method']} {what}"
    return f"{e['kind']}|{what}"


def _nodes(model: dict) -> dict[tuple[str, str], dict]:
    return {(_gname(g), n["name"]): {**n, "_edges": sorted({x["target"] for x in g["edges"] if x["source"] == n["name"]})}
            for g in model.get("graphs", []) for n in g["nodes"]}  # fmt: skip


def _edges(model: dict) -> set[tuple[str, str, str]]:
    return {(_gname(g), e["source"], e["target"]) for g in model.get("graphs", []) for e in g["edges"]}


def _loc(n: dict) -> str | None:
    f = n.get("func") or {}
    return f"{f['file']}:{f['line']}" if f.get("file") else None


def _say(e: str) -> str:
    kind, what = e.split("|", 1)
    what = re.sub(r"^(\w+ )?https?://[^/]+", r"\1", what)  # GET /policies/refund: the path tells it
    return f"{KIND_KO.get(kind, kind)} {what}".strip()


def diff(old: dict, new: dict) -> dict:
    """What changed from ``old`` to ``new``: ``lines`` (kind add/del/chg/keep, text, graph, node,
    code), the node names to colour on a map, and rename guesses (same function, new name)."""
    a, b = _nodes(old), _nodes(new)
    ea, eb = _edges(old), _edges(new)
    lines, added, removed, changed = [], [], [], []
    for k in sorted(b.keys() - a.keys()):
        added.append(k)
        lines.append({"kind": "add", "graph": k[0], "node": k[1], "code": _loc(b[k]), "what": "node", "text": f"{k[1]} 노드 신규 생성"})
    for k in sorted(a.keys() - b.keys()):
        removed.append(k)
        lines.append({"kind": "del", "graph": k[0], "node": k[1], "code": _loc(a[k]), "what": "node", "text": f"{k[1]} 노드 삭제"})
    for k in sorted(a.keys() & b.keys()):
        n0, n1, what = a[k], b[k], []
        e0, e1 = {_ev(e) for e in n0.get("events", [])}, {_ev(e) for e in n1.get("events", [])}
        what += [("call", "add", f"{k[1]} 노드에 {_say(e)} 추가") for e in sorted(e1 - e0)]
        what += [("call", "del", f"{k[1]} 노드의 {_say(e)} 제거") for e in sorted(e0 - e1)]
        r0, r1, w0, w1 = set(n0.get("reads", [])), set(n1.get("reads", [])), set(n0.get("writes", [])), set(n1.get("writes", []))
        what += [("state", "add", f"{k[1]} 노드에 state {x} 읽기 추가") for x in sorted(r1 - r0)]
        what += [("state", "del", f"{k[1]} 노드의 state {x} 읽기 제거") for x in sorted(r0 - r1)]
        what += [("state", "add", f"{k[1]} 노드에 state {x} 쓰기 추가") for x in sorted(w1 - w0)]
        what += [("state", "del", f"{k[1]} 노드의 state {x} 쓰기 제거") for x in sorted(w0 - w1)]
        if what:
            changed.append(k)
            lines += [{"kind": "chg", "graph": k[0], "node": k[1], "code": _loc(n1), "what": w, "op": op, "text": t} for w, op, t in what]
    for g, s, t in sorted(eb - ea):
        if (g, s) in b and (g, t) in b or "__" in s + t:
            lines.append({"kind": "add", "graph": g, "node": s, "code": None, "what": "route", "edge": [g, s, t], "text": f"{s} → {t} 경로 신규 생성"})
    for g, s, t in sorted(ea - eb):
        lines.append({"kind": "del", "graph": g, "node": s, "code": None, "what": "route", "edge": [g, s, t], "text": f"{s} → {t} 경로 삭제"})
    infra_lines = _infra_diff(old.get("infra"), new.get("infra"))
    lines += infra_lines
    same = len(a.keys() & b.keys()) - len(changed)
    branches = sum(1 for g in new.get("graphs", []) for e in g["edges"] if e.get("kind") == "conditional")
    lines.append({"kind": "keep", "graph": "", "node": "", "code": None,
                  "text": f"노드 {same} · 경로 {len(ea & eb)} · 조건 분기 {branches} 이전 버전과 동일"})  # fmt: skip
    rename = []
    for k in removed:  # same function (file + qualname) under a new name: probably renamed
        f = (a[k].get("func") or {})
        for k2 in added:
            f2 = (b[k2].get("func") or {})
            if f.get("qualname") and f.get("qualname") == f2.get("qualname") and f.get("file") == f2.get("file"):
                rename.append({"graph": k[0], "from": k[1], "to": k2[1]})
    return {"lines": lines, "added": [list(k) for k in added], "removed": [list(k) for k in removed],
            "changed": [list(k) for k in changed], "rename": rename,
            "empty": not (added or removed or changed or (eb ^ ea) or infra_lines)}  # fmt: skip


def _infra_diff(i0: dict | None, i1: dict | None) -> list[dict]:
    """Infra changes between two maps (resources, tables and columns, node links). Nothing when
    either map was built before the Infra view existed, or with a reduced Infra view (old Pages builds)."""
    if not i0 or not i1 or i0.get("level") or i1.get("level"):
        return []
    out = []

    def line(kind, text, code=None, node=""):
        out.append({"kind": kind, "graph": "", "node": node, "code": code, "text": text, "area": "infra"})

    def code(x):
        return f"{x['file']}:{x['line']}" if x.get("file") else None

    def nm(r):
        n = (r.get("names") or {}).get("default")
        return f"{r['label']} {n}" if n else f"{r['label']} {r['id']}"

    r0, r1 = {r["id"]: r for r in i0.get("resources", [])}, {r["id"]: r for r in i1.get("resources", [])}
    for k in sorted(r1.keys() - r0.keys()):
        line("add", f"인프라 {nm(r1[k])} 신규 생성", code(r1[k]))
    for k in sorted(r0.keys() - r1.keys()):
        line("del", f"인프라 {nm(r0[k])} 삭제", code(r0[k]))
    for k in sorted(r0.keys() & r1.keys()):
        a, b = r0[k].get("attrs") or {}, r1[k].get("attrs") or {}
        for at in sorted(set(a) | set(b)):
            if at in ("sku", "version", "replicas", "port", "image", "model") and str(a.get(at)) != str(b.get(at)):
                line("chg", f"인프라 {nm(r1[k])} {at} 변경: {a.get(at, '없음')} → {b.get(at, '없음')}", code(r1[k]))
    t0, t1 = {t["name"].lower(): t for t in i0.get("tables", [])}, {t["name"].lower(): t for t in i1.get("tables", [])}
    for k in sorted(t1.keys() - t0.keys()):
        line("add", f"DB 테이블 {t1[k]['name']} 신규 생성")
    for k in sorted(t0.keys() - t1.keys()):
        line("del", f"DB 테이블 {t0[k]['name']} 삭제")
    for k in sorted(t0.keys() & t1.keys()):
        c0, c1 = {c["name"] for c in t0[k]["columns"]}, {c["name"] for c in t1[k]["columns"]}
        for c in sorted(c1 - c0):
            line("chg", f"DB 테이블 {t1[k]['name']} 에 {c} 열 추가")
        for c in sorted(c0 - c1):
            line("chg", f"DB 테이블 {t1[k]['name']} 의 {c} 열 제거")
    def lk(i):
        return {(x["node"], x["to"]): x for x in i.get("links", [])}
    l0, l1 = lk(i0), lk(i1)
    def what(to, res):
        if to.startswith("table."):
            return f"테이블 {to[6:]}"
        return nm(res[to]) if to in res else to

    rw = {"read": "읽기", "write": "쓰기", "read+write": "읽기·쓰기", "use": "사용"}
    for k in sorted(l1.keys() - l0.keys()):
        line("chg", f"{k[0]} 노드에 {what(k[1], r1)} 사용 추가 ({rw.get(l1[k]['rw'], l1[k]['rw'])})", code(l1[k]), k[0])
    for k in sorted(l0.keys() - l1.keys()):
        line("chg", f"{k[0]} 노드의 {what(k[1], r0)} 사용 제거", None, k[0])
    return out


def chips(d: dict) -> list[str]:
    """Short tags for a version row: 노드 +1, 변경 2, HTTP +1, 경로 -1."""
    out = []
    infra = sum(1 for x in d["lines"] if x.get("area") == "infra")
    lines = [x for x in d["lines"] if x.get("area") != "infra"]
    add = sum(1 for x in lines if x["kind"] == "add" and x.get("what") != "route")
    rem = sum(1 for x in lines if x["kind"] == "del" and x.get("what") != "route")
    http = sum(1 for x in d["lines"] if x.get("what") == "call" and x.get("op") == "add" and "HTTP" in x["text"])
    edges = sum(1 if x["kind"] == "add" else -1 for x in d["lines"] if x.get("what") == "route")
    if add or rem:
        out.append(" ".join(x for x in (f"노드 +{add}" if add else "", f"−{rem}" if rem else "") if x).replace("노드 −", "노드 −") if add else f"노드 −{rem}")
    if d["changed"]:
        out.append(f"변경 {len(d['changed'])}")
    if http:
        out.append(f"HTTP +{http}")
    if edges:
        out.append(f"경로 {'+' if edges > 0 else '−'}{abs(edges)}")
    if infra:
        out.append(f"인프라 {infra}")
    return out


def sweep(maps: Path, keep: set[str], now: float | None = None) -> int:
    """Keep the 30 most recently used maps (and any version a comment points at) under 1 GB."""
    files = sorted(maps.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    total, dropped = 0, 0
    for i, f in enumerate(files):
        total += f.stat().st_size
        if f.stem[:7] in keep or any(f.stem.startswith(k) for k in keep):
            continue
        if i >= KEEP_MAPS or total > MAX_BYTES:
            f.unlink(missing_ok=True)
            f.with_suffix(".reused").unlink(missing_ok=True)
            dropped += 1
    return dropped


def touches(name_status: str, inputs: dict) -> bool:
    """Does a ``git diff --name-status --no-renames`` (repo paths) touch what a map was built
    from? ``inputs`` = the build's ``meta.inputs``: files it opened and folders it listed,
    relative to the repo top. An edited or deleted file counts when it was opened; an added
    one also when its folder was listed (a new module, a new Dockerfile could be read).
    ponytail: a deleted file the build listed but never opened is taken as not read; a
    scanner that counted folder entries would break that (validate.py checks it on real
    repos: reused maps equal fresh builds)."""
    import posixpath

    files, dirs = set(inputs.get("files") or ()), set(inputs.get("dirs") or ())
    for ln in name_status.splitlines():
        st, _, path = ln.partition("\t")
        if not path:
            continue
        if path in files:
            return True
        if st[:1] == "A" and (posixpath.dirname(path) or ".") in dirs:
            return True
    return False


def prune(maps: Path) -> None:
    """Maps drawn by another app version (other folders, or the old flat layout) go:
    a diff between two builders' maps would be noise."""
    import shutil

    for p in maps.parent.iterdir() if maps.parent.exists() else ():
        if p != maps and p.name != ".DS_Store":
            shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)
    old = maps.parent.parent / "changes"  # before v1.19: the sentence cache beside the maps
    shutil.rmtree(old, ignore_errors=True)


def touch(p: Path) -> None:
    t = time.time()
    try:
        import os

        os.utime(p, (t, t))
    except OSError:
        pass


if __name__ == "__main__":  # self-check, no git or network
    g0 = {"id": "main", "kind": "main", "name": "LangGraph", "nodes": [
        {"name": "supervisor", "reads": ["messages"], "writes": ["route"], "events": [{"kind": "llm", "label": "llm.ainvoke"}], "func": {"file": "a.py", "line": 3, "qualname": "supervisor"}},
        {"name": "booking", "reads": [], "writes": [], "events": [], "func": {"file": "a.py", "line": 9, "qualname": "book"}},
        {"name": "refund", "reads": [], "writes": [], "events": [], "func": {"file": "r.py", "line": 1, "qualname": "refund"}}],
        "edges": [{"source": "__start__", "target": "supervisor", "kind": "normal"}, {"source": "supervisor", "target": "booking", "kind": "conditional"}]}
    import copy

    g1 = copy.deepcopy(g0)
    g1["nodes"][0]["reads"].append("booking_ref")
    g1["nodes"][2]["events"].append({"kind": "http", "label": "GET https://x/policies/refund", "extra": {"url": "https://x/policies/refund", "method": "GET"}})
    g1["nodes"][1]["name"] = "booking_router"
    g1["edges"][1]["target"] = "booking_router"
    d = diff({"graphs": [g0]}, {"graphs": [g1]})
    texts = [x["text"] for x in d["lines"]]
    assert "refund 노드에 HTTP 호출 GET /policies/refund 추가" in texts, texts
    assert "supervisor 노드에 state booking_ref 읽기 추가" in texts, texts
    assert d["rename"] == [{"graph": "main", "from": "booking", "to": "booking_router"}], d["rename"]
    assert "변경 2" in chips(d) and "HTTP +1" in chips(d), chips(d)
    assert diff({"graphs": [g0]}, {"graphs": [g0]})["empty"]
    inp = {"files": ["sub/graph.py", "sub/prompts/a.md", "shared/util.py"], "dirs": ["sub", "sub/prompts"]}  # noqa: E501
    assert not touches("M\tsub/README.md\nM\tdocs/x.md", inp)  # edits to files never read
    assert touches("M\tsub/prompts/a.md", inp) and touches("M\tshared/util.py", inp)
    assert touches("A\tsub/prompts/b.md", inp) and not touches("A\tsub/docs/b.md", inp)
    assert touches("D\tsub/graph.py", inp) and not touches("D\tsub/old.md", inp)
    assert not touches("A\tREADME.md", inp) and touches("A\tsub/new.py", inp)
    print("versions ok")
