"""Trace replay: read one recorded run (a Langfuse trace) and lay it over the map, step by step.

Nothing is executed here. A step is one node run (a span with ``langgraph_node`` metadata); LLM,
tool and HTTP calls are listed inside it; a sub-graph's node runs are child steps. The state
at each step is rebuilt from the graph input plus every node's returned update, with the
reducers the map read from the State class.

Traces are personal data (real users' questions): they live in the app folder only, one
sub-folder per project, and never go into a map file, the repo, or a copy feature.
"""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from langgraph_swagger import secretstore
from langgraph_swagger.update import tls

SHA = re.compile(r"^[0-9a-f]{7,40}$")
SHA_KEYS = (
    "commit",
    "commit_sha",
    "git_sha",
    "git_commit",
    "sha",
    "revision",
    "release_sha",
    "gitsha",
)
HTTP_NAME = re.compile(r"^(GET|POST|PUT|PATCH|DELETE|HEAD)\b")
APPEND = re.compile(r"add_messages|^_?add$|operator\.add|concat|extend|append")
TRUNC = re.compile(r"(\.\.\.|…)\s*\[?(truncated|TRUNCATED)[^\]]*\]?\s*$|\[TRUNCATED[^\]]*\]")
SIZE = re.compile(r"(\d+(?:\.\d+)?\s*[KMG]?B)\b")
MASKED = {"<masked>", "[masked]", "[MASKED]", "[REDACTED]", "<redacted>", "***", "****", "*****"}
KEEP_DAYS = 30
CANDIDATES = 30


class TraceError(ValueError):
    """A message for the user (Korean, says what to do)."""


# --------------------------------------------------------------------------- parse
def _ts(s) -> float:
    if not s:
        return 0.0
    try:
        return dt.datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def parse(raw) -> dict:
    """A Langfuse trace (GET /api/public/traces/{id}: the trace with its observations)."""
    if isinstance(raw, (bytes, str)):
        try:
            raw = json.loads(raw)
        except ValueError as e:
            raise TraceError(f"JSON 이 아닙니다 ({e.msg}, {e.lineno}번째 줄).") from e
    if isinstance(raw, dict) and isinstance(raw.get("data"), list) and len(raw["data"]) == 1:
        raw = raw["data"][0]  # a list export with one trace
    if not isinstance(raw, dict) or not isinstance(raw.get("observations"), list):
        raise TraceError(
            "Langfuse trace 형식이 아닙니다. /api/public/traces/<trace id> 로 받은 JSON "
            "(observations 가 들어 있는 trace 한 건)을 입력하세요."
        )
    obs = [o for o in raw["observations"] if isinstance(o, dict) and o.get("id")]
    if not any((o.get("metadata") or {}).get("langgraph_node") for o in obs):
        raise TraceError(
            "이 trace 에는 LangGraph 노드 기록(metadata.langgraph_node)이 없습니다. "
            "LangChain 콜백(Langfuse CallbackHandler)으로 기록한 LangGraph 실행인지 확인하세요."
        )
    sha, where = find_sha(raw, obs)
    inp = raw.get("input")
    return {
        "id": str(
            raw.get("id") or hashlib.sha1(json.dumps(raw, default=str).encode()).hexdigest()[:16]
        ),
        "name": raw.get("name") or "",
        "timestamp": raw.get("timestamp")
        or min((o.get("startTime") or "" for o in obs), default=""),
        "release": raw.get("release"),
        "sha": sha,
        "sha_from": where,
        "input": inp,
        "output": raw.get("output"),
        "question": question(inp),
        "observations": obs,
        "html_path": raw.get("htmlPath"),
    }


def find_sha(raw: dict, obs: list[dict]) -> tuple[str | None, str | None]:
    """A commit SHA the run names: ``release`` first, then commit-like metadata keys."""
    rel = str(raw.get("release") or "").strip().lower()
    if SHA.match(rel):
        return rel, "release"
    roots = [o for o in obs if not o.get("parentObservationId")]
    for where, meta in [("metadata", raw.get("metadata"))] + [
        ("metadata", o.get("metadata")) for o in roots
    ]:
        if isinstance(meta, dict):
            for k, v in meta.items():
                if k.lower().replace("-", "_") in SHA_KEYS and SHA.match(str(v).strip().lower()):
                    return str(v).strip().lower(), f"{where}.{k}"
    return None, None


def question(inp) -> str:
    """The user's words, for the trace list (the last human message, or a query-like field)."""
    if isinstance(inp, str):
        return inp[:200]
    if not isinstance(inp, dict):
        return ""
    for k in ("user_query", "query", "question", "input", "prompt"):
        if isinstance(inp.get(k), str) and inp[k].strip():
            return inp[k].strip()[:200]
    for m in reversed(inp.get("messages") or []):
        if isinstance(m, dict) and (m.get("role") in ("user", "human") or m.get("type") == "human"):
            c = m.get("content")
            return (c if isinstance(c, str) else json.dumps(c, ensure_ascii=False))[:200]
    return ""


# --------------------------------------------------------------------------- values
def mark(v):
    """Langfuse values cut or masked at ingestion stay as they are, with a marker the page shows."""
    if isinstance(v, str):
        if v.strip() in MASKED:
            return {"__lgs": "masked"}
        if TRUNC.search(v):
            size = SIZE.search(v[-80:])
            return {
                "__lgs": "trunc",
                "text": TRUNC.sub("", v).rstrip(),
                "size": size.group(1) if size else None,
            }
        return v
    if isinstance(v, dict):
        return {k: mark(x) for k, x in v.items()}
    if isinstance(v, list):
        return [mark(x) for x in v]
    return v


def _is_cmd(v) -> bool:
    return (
        isinstance(v, dict)
        and "goto" in v
        and "update" in v
        and set(v) <= {"update", "goto", "resume", "graph"}
    )


def _msg_id(m):
    return m.get("id") if isinstance(m, dict) else None


def apply(state: dict, update, fields: dict) -> tuple[dict, list[dict], bool]:
    """state + one node's update -> (new state, changed fields, used a guessed reducer)."""
    if _is_cmd(update):
        update = update.get("update")
    if not isinstance(update, dict) or "__interrupt__" in update:
        return state, [], False
    new, changed, guess = dict(state), [], False
    for k, v in update.items():
        red = fields.get(k)
        before = state.get(k)
        if red and APPEND.search(red) and isinstance(v, list):
            cur = list(before) if isinstance(before, list) else []
            added = v
            if "message" in red:  # add_messages: same id replaces, new ones append
                ids = {_msg_id(m): i for i, m in enumerate(cur) if _msg_id(m)}
                added = []
                for m in v:
                    if _msg_id(m) in ids:
                        cur[ids[_msg_id(m)]] = m
                    else:
                        cur.append(m)
                        added.append(m)
            else:
                cur += v
            new[k] = cur
            if added:
                changed.append(
                    {
                        "field": k,
                        "op": "append",
                        "added": added,
                        "before_len": len(before) if isinstance(before, list) else 0,
                    }
                )
        else:
            if red and not APPEND.search(red):
                guess = True
            new[k] = v
            if before != v:
                changed.append(
                    {
                        "field": k,
                        "op": "set" if k in state and before is not None else "add",
                        "before": before,
                        "after": v,
                        "reducer_guess": bool(red and not APPEND.search(red)),
                    }
                )
    return new, changed, guess


# --------------------------------------------------------------------------- steps
def _ns(o) -> str:
    return str((o.get("metadata") or {}).get("langgraph_checkpoint_ns") or "")


def _node(o) -> str | None:
    return (o.get("metadata") or {}).get("langgraph_node")


def _depth(ns: str) -> int:
    return ns.count("|") + 1 if ns else 0


def node_spans(obs: list[dict]) -> list[dict]:
    """One span per node run: it carries langgraph_node, and its parent is not in the same task."""
    by = {o["id"]: o for o in obs}
    out = []
    for o in obs:
        n, ns = _node(o), _ns(o)
        if not n or not ns or not ns.split("|")[-1].startswith(f"{n}:"):
            continue
        p = by.get(o.get("parentObservationId"))
        if p and _ns(p) == ns:
            continue  # a call inside the node (LLM, tool, router) inherits the node's metadata
        out.append(o)
    return out


def _graph_name(g: dict) -> str:
    """Same rule as the page's displayName()."""
    if g.get("kind") == "main":
        return "main"
    p = [x for x in re.split(r"[./]", str(g.get("name") or g.get("id"))) if x]
    last = p.pop() if p else str(g["id"])
    while p and (last.startswith("_") or last in ("graph", "compiled", "app", "workflow")):
        last = p.pop()
    return last


def _fields(model: dict, g: dict | None) -> dict:
    sc = (model.get("schemas") or {}).get((g or {}).get("state_schema") or "") or {}
    return {f["name"]: f.get("reducer") for f in sc.get("fields") or []}


def _calls(
    o_list: list[dict], g: dict | None, tools: set[str], t0: float
) -> tuple[list[dict], dict | None]:
    """The LLM / tool / HTTP calls in one step (time order), and the router's return value."""
    branch_fns = {e["branch"]["name"] for e in (g or {}).get("edges", []) if e.get("branch")}
    calls, route = [], None
    for o in sorted(o_list, key=lambda x: x.get("startTime") or ""):
        typ, name, meta = (
            (o.get("type") or "").upper(),
            o.get("name") or "",
            o.get("metadata") or {},
        )
        s, e = _ts(o.get("startTime")), _ts(o.get("endTime"))
        base = {
            "name": name,
            "start": round(s - t0, 3),
            "dur": round(max(0.0, e - s), 3) if e else None,
            "level": o.get("level"),
            "status": o.get("statusMessage"),
        }
        if typ == "GENERATION":
            u = o.get("usageDetails") or o.get("usage") or {}
            tin = u.get("input") or u.get("promptTokens") or u.get("input_tokens") or 0
            tout = u.get("output") or u.get("completionTokens") or u.get("output_tokens") or 0
            out = o.get("output")
            calls.append(
                {
                    **base,
                    "kind": "llm",
                    "model": o.get("model") or name,
                    "tin": tin,
                    "tout": tout,
                    "input": mark(o.get("input")),
                    "output": mark(out),
                    "tool_calls": [
                        c.get("name") for c in (out.get("tool_calls") or []) if isinstance(c, dict)
                    ]
                    if isinstance(out, dict)
                    else [],
                }
            )
        elif typ == "TOOL" or name in tools:
            calls.append(
                {
                    **base,
                    "kind": "tool",
                    "args": mark(o.get("input")),
                    "result": mark(o.get("output")),
                }
            )
        elif meta.get("http.url") or meta.get("url.full") or HTTP_NAME.match(name):
            url = meta.get("http.url") or meta.get("url.full") or ""
            calls.append(
                {
                    **base,
                    "kind": "http",
                    "method": meta.get("http.method") or name.split()[0],
                    "url": url,
                    "status_code": meta.get("http.status_code"),
                    "args": mark(o.get("input")),
                    "result": mark(o.get("output")),
                }
            )
        elif name in branch_fns:
            route = {"fn": name, "value": o.get("output")}
    return calls, route


def build(tr: dict, model: dict) -> dict:
    """The replay the page draws: steps (with child steps), state, calls, routes, totals."""
    obs = tr["observations"]
    by = {o["id"]: o for o in obs}
    graphs = {g["id"]: g for g in model.get("graphs") or []}
    main = next(
        (g for g in model.get("graphs") or [] if g.get("kind") == "main"),
        (model.get("graphs") or [None])[0],
    )
    tools = {t["name"] for t in model.get("tools") or []}
    spans = node_spans(obs)
    t0 = min((_ts(o.get("startTime")) for o in obs if o.get("startTime")), default=0.0)

    # the same task twice (paused for the user, then resumed) is one step
    tasks: dict[str, list[dict]] = {}
    for o in spans:
        tasks.setdefault(_ns(o), []).append(o)
    owner = {}  # observation id -> the task (ns) it belongs to
    for o in obs:
        cur, seen = o, 0
        while cur and seen < 200:
            if cur["id"] in {x["id"] for x in tasks.get(_ns(cur), [])}:
                owner[o["id"]] = _ns(cur)
                break
            cur, seen = by.get(cur.get("parentObservationId")), seen + 1
    wrappers = (
        set()
    )  # spans between a node and its sub-graph's steps (a sub-agent runnable, the inner graph)
    for runs in tasks.values():
        for r in runs:
            cur = by.get(r.get("parentObservationId"))
            while cur and owner.get(cur["id"]) and owner[cur["id"]] != _ns(r):
                wrappers.add(cur["id"])
                if cur in tasks.get(owner[cur["id"]], []):
                    break
                cur = by.get(cur.get("parentObservationId"))
    inside: dict[str, list[dict]] = {}
    for o in obs:
        ns = owner.get(o["id"])
        if ns and o not in tasks[ns] and _ns(o) == ns and o["id"] not in wrappers:
            inside.setdefault(ns, []).append(o)

    def task_info(ns: str) -> dict:
        runs = sorted(tasks[ns], key=lambda x: x.get("startTime") or "")
        first, last = runs[0], runs[-1]
        s, e = _ts(first.get("startTime")), _ts(last.get("endTime") or last.get("startTime"))
        paused = [
            r
            for r in runs[:-1]
            if (r.get("statusMessage") or "").startswith("GraphInterrupt")
            or (isinstance(r.get("output"), dict) and "__interrupt__" in r["output"])
        ]
        wait = 0.0
        for a, b in zip(runs, runs[1:]):
            wait += max(0.0, _ts(b.get("startTime")) - _ts(a.get("endTime") or a.get("startTime")))
        out = last.get("output")
        intr = isinstance(out, dict) and "__interrupt__" in out
        asked = next(
            (
                r["output"]["__interrupt__"]
                for r in runs
                if isinstance(r.get("output"), dict) and "__interrupt__" in r["output"]
            ),
            None,
        )
        return {
            "ns": ns,
            "node": _node(first),
            "step": (first.get("metadata") or {}).get("langgraph_step"),
            "start": s,
            "end": e,
            "wait": wait,
            "runs": runs,
            "output": None if intr else out,
            "paused": bool(paused) or intr,
            "still_paused": intr,
            "running": not last.get("endTime"),  # a live run (runner.py); an imported trace has every end
            "asked": asked,
            "error": next(
                (r.get("statusMessage") for r in runs if r.get("level") == "ERROR"), None
            ),
            "input": first.get("input"),
        }

    infos = {ns: task_info(ns) for ns in tasks}

    def children(parent_ns: str) -> list[dict]:
        d = _depth(parent_ns) + 1
        kids = [
            i
            for ns, i in infos.items()
            if _depth(ns) == d and (ns.startswith(parent_ns + "|") if parent_ns else True)
        ]
        return sorted(
            kids, key=lambda i: (i["step"] if isinstance(i["step"], int) else 0, i["end"])
        )

    def sub_graph(parent: dict, parent_g: dict | None, kids: list[dict]) -> dict | None:
        """Which map graph the child steps belong to: a sub-agent span name, else node names."""
        names = {k["node"] for k in kids}
        node = next(
            (n for n in (parent_g or {}).get("nodes", []) if n["name"] == parent["node"]), None
        )
        cands = []
        if node:
            if node.get("subgraph") in graphs:
                cands.append(graphs[node["subgraph"]])
            cands += [
                graphs[e["extra"]["graph"]]
                for e in node.get("events") or []
                if e.get("kind") == "subgraph" and (e.get("extra") or {}).get("graph") in graphs
            ]
        if not cands:
            cands = [g for g in graphs.values() if g is not main]
        # a span between the node and its child steps named like a graph ("refund_agent")
        between = set()
        for k in kids[:1]:
            cur = by.get(k["runs"][0].get("parentObservationId"))
            while cur and cur["id"] not in {r["id"] for r in parent["runs"]}:
                between.add(cur.get("name") or "")
                cur = by.get(cur.get("parentObservationId"))
        named = [g for g in cands if _graph_name(g) in between or str(g.get("name")) in between]
        fits = [g for g in (named or cands) if names <= {n["name"] for n in g["nodes"]}]
        return (fits or named or [None])[0]

    steps: list[dict] = []
    totals = {"llm": 0, "tool": 0, "http": 0, "tin": 0, "tout": 0, "wait": 0.0, "agents": {}}

    def walk(
        level: list[dict], g: dict | None, state: dict, prefix: str, parent: dict | None
    ) -> None:
        fields = _fields(model, g)
        names = {n["name"]: n for n in (g or {}).get("nodes", [])}
        edges = {(e["source"], e["target"]) for e in (g or {}).get("edges", [])}
        prev = "__start__"
        visits: dict[str, int] = {}
        for i, info in enumerate(level):
            sid = f"{prefix}{i + 1}"
            before = state
            state, changed, guess = apply(state, info["output"], fields)
            node = names.get(info["node"])
            calls, route = _calls(inside.get(info["ns"], []), g, tools, t0)
            for c in calls:
                totals[c["kind"]] += 1
                totals["tin"] += c.get("tin") or 0
                totals["tout"] += c.get("tout") or 0
            if not parent:  # a pause inside a sub-graph is inside its parent step's pause
                totals["wait"] += info["wait"]
            visits[info["node"]] = visits.get(info["node"], 0) + 1
            nxt = level[i + 1]["node"] if i + 1 < len(level) else None
            parallel = (
                sum(1 for x in level if x["step"] == info["step"] and isinstance(info["step"], int))
                > 1
            )
            st = {
                "id": sid,
                "node": info["node"],
                "graph": (g or {}).get("id"),
                "parent": parent["id"] if parent else None,
                "start": round(info["start"] - t0, 3),
                "dur": round(max(0.0, info["end"] - info["start"] - info["wait"]), 3),
                "wait": round(info["wait"], 3),
                "at": dt.datetime.fromtimestamp(info["start"], dt.timezone.utc).isoformat(
                    timespec="milliseconds"
                ),
                "visit": visits[info["node"]],
                "in_map": node is not None,
                "edge_in_map": (prev, info["node"]) in edges if g else False,
                "from": prev,
                "input_state": mark(before),
                "update": mark(info["output"]),
                "changed": mark(changed),
                "reducer_guess": guess,
                "calls": calls,
                "paused": info["paused"],
                "still_paused": info["still_paused"],
                "running": info["running"],
                "asked": mark(info["asked"]),
                "error": info["error"],
                "parallel": parallel,
                "file": ((node or {}).get("func") or {}).get("file"),
                "line": ((node or {}).get("func") or {}).get("line"),
                "doc": ((node or {}).get("func") or {}).get("doc") if node else None,
                "route": why(g, info, route, state, nxt, i + 1 == len(level), level, names),
                "children": [],
            }
            steps.append(st)
            kids = children(info["ns"])
            if kids:
                sg = sub_graph(info, g, kids)
                kid_in = next(
                    (
                        r.get("input")
                        for r in [by.get(kids[0]["runs"][0].get("parentObservationId"))]
                        if r and isinstance(r.get("input"), dict)
                    ),
                    None,
                )
                st["sub"] = {
                    "graph": (sg or {}).get("id"),
                    "name": _graph_name(sg) if sg else None,
                    "agent": bool(sg and sg.get("kind") == "hidden"),
                }
                if sg and sg.get("kind") == "hidden":
                    totals["agents"][_graph_name(sg)] = totals["agents"].get(_graph_name(sg), 0) + 1
                start = (
                    kid_in
                    if isinstance(kid_in, dict) and not _is_cmd(kid_in)
                    else (kids[0]["input"] if isinstance(kids[0]["input"], dict) else {})
                )
                n0 = len(steps)
                walk(kids, sg, dict(start), f"{sid}-", st)
                st["children"] = [s["id"] for s in steps[n0:] if s["parent"] == sid]
            prev = info["node"]

    start = (
        tr["input"]
        if isinstance(tr["input"], dict)
        else ({"input": tr["input"]} if tr["input"] is not None else {})
    )
    walk(children(""), main, dict(start), "", None)
    mains = [s for s in steps if not s["parent"]]
    t_end = max((_ts(o.get("endTime") or o.get("startTime")) for o in obs), default=t0)
    missing_nodes = sorted({s["node"] for s in steps if not s["in_map"]})
    missing_edges = [[s["from"], s["node"]] for s in steps if s["graph"] and not s["edge_in_map"]]
    return {
        "trace": {
            "id": tr["id"],
            "question": tr["question"],
            "timestamp": tr["timestamp"],
            "release": tr["release"],
            "sha": tr["sha"],
            "sha_from": tr["sha_from"],
        },
        "steps": steps,
        "order": [s["id"] for s in steps],
        "main": [s["id"] for s in mains],
        "totals": {
            **totals,
            "steps": len(mains),
            "all_steps": len(steps),
            "dur": round(max(0.0, t_end - t0 - totals["wait"]), 3),
            "wait": round(totals["wait"], 3),
        },
        "missing": {
            "nodes": missing_nodes,
            "edges": [list(x) for x in dict.fromkeys(map(tuple, missing_edges))],
        },
    }


def why(
    g: dict | None,
    info: dict,
    route: dict | None,
    state: dict,
    nxt: str | None,
    last: bool,
    level: list,
    names: dict,
) -> dict | None:
    """Where the run could go from this node, where it went, and the values that decided it."""
    if not g:
        return None
    out = [e for e in g.get("edges", []) if e["source"] == info["node"]]
    cmd = info["output"] if _is_cmd(info["output"]) else None
    went = (
        cmd.get("goto")
        if cmd and isinstance(cmd.get("goto"), str)
        else nxt or ("__end__" if last and not info["still_paused"] and not info["running"] else None)
    )
    cond = [e for e in out if e.get("kind") == "conditional"]
    if route and route.get("value") is not None and cond and not nxt:
        v = route["value"]
        v = v[0] if isinstance(v, list) and v else v
        hit = next(
            (
                e
                for e in cond
                if str(v) in (e.get("label"), e["target"])
                or (str(v) in ("END", "__end__") and e["target"] == "__end__")
            ),
            None,
        )
        if hit:
            went = hit["target"]
    if not cond:
        return {
            "kind": "command" if cmd else "edge",
            "went": went,
            "edges": [{"target": e["target"], "kind": e.get("kind")} for e in out],
            "in_map": any(e["target"] == went for e in out) if went else True,
        }
    b = next((e.get("branch") for e in cond if e.get("branch")), {}) or {}
    reads = b.get("reads") or []
    seen, opts = set(), []
    for e in cond:
        if e["target"] in seen:
            continue
        seen.add(e["target"])
        conds = [c for x in e.get("conds") or [] for c in (x.get("conds") or [])[-1:]]
        opts.append(
            {
                "target": e["target"],
                "label": e.get("label") or e["target"],
                "cond": conds[0] if conds else None,
            }
        )
    return {
        "kind": "branch",
        "fn": b.get("name") or (route or {}).get("fn"),
        "file": (b.get("func") or {}).get("file"),
        "line": (b.get("func") or {}).get("line"),
        "value": (route or {}).get("value"),
        "from_span": bool(route),
        "went": went,
        "options": opts,
        "values": [{"field": f, "value": mark(state.get(f))} for f in reads],
        "outside": not reads,
        "in_map": any(o["target"] == went for o in opts) if went else True,
    }


# --------------------------------------------------------------------------- versions
def skeleton(model: dict) -> dict:
    """What a trace is checked against: node names and edges, main graph and all graphs."""
    gs = model.get("graphs") or []
    main = next(
        (g for g in gs if g.get("kind") == "main"), gs[0] if gs else {"nodes": [], "edges": []}
    )
    edges = lambda g: [[e["source"], e["target"]] for e in g.get("edges", [])]  # noqa: E731
    return {
        "main_nodes": sorted(n["name"] for n in main["nodes"]),
        "main_edges": edges(main),
        "nodes": sorted({n["name"] for g in gs for n in g["nodes"]}),
        "edges": [x for g in gs for x in edges(g)],
    }


def walked(r: dict) -> dict:
    """The node names and moves a replay used: [(graph level, from, to)]."""
    out = {"main_nodes": set(), "nodes": set(), "main_moves": [], "moves": []}
    for s in r["steps"]:
        top = s["parent"] is None
        out["main_nodes" if top else "nodes"].add(s["node"])
        (out["main_moves"] if top else out["moves"]).append((s["from"], s["node"]))
    out["nodes"] |= out["main_nodes"]
    return out


def compare(sk: dict, w: dict) -> dict:
    """How far one commit's map agrees with a run: missing node names and moves."""
    me, ae = {tuple(x) for x in sk["main_edges"]}, {tuple(x) for x in sk["edges"]}
    wild = {s for s, t in ae if t == "?"}  # an edge the analysis could not resolve: any target
    miss_n = sorted((w["main_nodes"] - set(sk["main_nodes"])) | (w["nodes"] - set(sk["nodes"])))
    miss_e = [m for m in dict.fromkeys(w["main_moves"]) if m not in me] + [
        m for m in dict.fromkeys(w["moves"]) if m not in ae and m[0] not in wild
    ]
    total = len(w["nodes"]) + len(set(w["main_moves"])) + len(set(w["moves"]))
    return {
        "ok": not miss_n and not miss_e,
        "missing_nodes": miss_n,
        "missing_edges": [list(m) for m in miss_e],
        "score": total - len(miss_n) - len(miss_e),
        "total": total,
    }


def git(cwd: str, *args: str, timeout: float = 30) -> str:
    r = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, timeout=timeout)
    if r.returncode:
        raise RuntimeError(r.stderr.strip() or f"git {' '.join(args)} failed")
    return r.stdout


def commit_info(cwd: str, sha: str) -> dict | None:
    try:
        f = git(
            cwd, "show", "-s", "--format=%H%x1f%h%x1f%cI%x1f%s%x1f%b%x1f%P", f"{sha}^{{commit}}"
        ).split("\x1f")
    except (RuntimeError, subprocess.TimeoutExpired, OSError):
        return None
    m = re.match(r"Merge pull request #(\d+)", f[3])
    body = f[4].strip().splitlines()
    return {
        "sha": f[0],
        "short": f[1],
        "date": f[2],
        "subject": (body[0] if m and body else f[3]),
        "pr": int(m.group(1)) if m else None,
        "merge": len(f[5].split()) > 1,
    }


def candidates(cwd: str, ref: str, when: str, limit: int = CANDIDATES) -> list[dict]:
    """Commits to try, newest first: the last merge into ``ref`` before the run, then one by one back."""
    rows = []
    for line in git(
        cwd, "log", "--first-parent", "--format=%H%x1f%P%x1f%cI", ref, "-n", "2000"
    ).splitlines():
        h, p, d = line.split("\x1f")
        rows.append((h, len(p.split()) > 1, _ts(d)))
    t = _ts(when) or time.time()
    before = [r for r in rows if r[2] <= t] or rows[-1:]
    start = next((i for i, r in enumerate(before) if r[1]), 0)
    return [commit_info(cwd, r[0]) for r in before[start : start + limit]]


def static_skeleton(cwd: str, sha: str, subdir: str, target: str, cache: Path) -> dict | None:
    """A commit's node names and edges from its source alone (git archive + the AST analysis)."""
    f = cache / f"{sha}.json"
    try:
        return json.loads(f.read_text("utf-8"))
    except (OSError, ValueError):
        pass
    from langgraph_swagger import static

    with tempfile.TemporaryDirectory(prefix="lgs-skel-") as tmp:
        arch = subprocess.run(
            ["git", "-C", cwd, "archive", "--format=tar", sha, *([subdir] if subdir else [])],
            capture_output=True,
            timeout=60,
        )
        if arch.returncode:
            return None
        with tarfile.open(fileobj=__import__("io").BytesIO(arch.stdout)) as tf:
            tf.extractall(tmp, filter="data")
        try:
            m = static.static_model(str(Path(tmp, subdir)), target or "", "", {})
        except Exception:
            m = None
    sk = skeleton(m) if m else None
    if sk:
        cache.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(sk), "utf-8")
    return sk


def estimate(
    r: dict,
    cwd: str,
    ref: str,
    subdir: str,
    target: str,
    cache: Path,
    current: tuple[str, dict] | None,
    limit: int = CANDIDATES,
) -> dict:
    """The plan's estimate-and-verify: newest commit (before the run) whose map has every node and move."""
    w = walked(r)
    tried, best = [], None
    for c in candidates(cwd, ref, r["trace"]["timestamp"], limit):
        if not c:
            continue
        sk = (
            current[1]
            if current and current[0] == c["sha"]
            else static_skeleton(cwd, c["sha"], subdir, target, cache)
        )
        res = (
            compare(sk, w)
            if sk
            else {"ok": False, "missing_nodes": [], "missing_edges": [], "score": -1, "total": 0}
        )
        tried.append({**c, **res})
        if res["ok"]:
            return {
                "kind": "est",
                "commit": c,
                "tried": len(tried),
                "first": tried[0],
                "result": res,
            }
        if not best or res["score"] > best[1]["score"]:
            best = (c, res)
    if not best:
        return {"kind": "none", "commit": None, "tried": 0, "result": None}
    return {
        "kind": "none",
        "commit": best[0],
        "tried": len(tried),
        "first": tried[0] if tried else None,
        "result": best[1],
    }


# --------------------------------------------------------------------------- storage
def store_dir(home: Path, path: str) -> Path:
    return home / "traces" / hashlib.sha1(path.encode()).hexdigest()[:16]


def safe_id(tid: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "_", tid)[:80] or "trace"


def save(home: Path, path: str, raw_text: str, tr: dict, source: str) -> dict:
    d = store_dir(home, path)
    d.mkdir(parents=True, exist_ok=True)
    tid = safe_id(tr["id"])
    (d / f"{tid}.json").write_text(raw_text, "utf-8")
    old = read_meta(home, path, tid) or {}
    meta = {
        "id": tid,
        "trace_id": tr["id"],
        "question": tr["question"],
        "timestamp": tr["timestamp"],
        "release": tr["release"],
        "sha": tr["sha"],
        "sha_from": tr["sha_from"],
        "imported_at": time.time(),
        "source": source,
        "steps": len({_ns(o) for o in node_spans(tr["observations"]) if "|" not in _ns(o)}),
        "ai": old.get("ai", False),
        "version": None,
        "pin": old.get("pin"),
    }
    write_meta(home, path, meta)
    return meta


def read_meta(home: Path, path: str, tid: str) -> dict | None:
    try:
        return json.loads((store_dir(home, path) / f"{safe_id(tid)}.meta.json").read_text("utf-8"))
    except (OSError, ValueError):
        return None


def write_meta(home: Path, path: str, meta: dict) -> None:
    f = store_dir(home, path) / f"{meta['id']}.meta.json"
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(meta, ensure_ascii=False), "utf-8")
    os.replace(tmp, f)


def load(home: Path, path: str, tid: str) -> dict:
    f = store_dir(home, path) / f"{safe_id(tid)}.json"
    return parse(f.read_text("utf-8"))


def listing(home: Path, path: str) -> list[dict]:
    d = store_dir(home, path)
    out = []
    for f in d.glob("*.meta.json") if d.is_dir() else []:
        try:
            out.append(json.loads(f.read_text("utf-8")))
        except (OSError, ValueError):
            continue
    return sorted(out, key=lambda m: -m.get("imported_at", 0))


def delete(home: Path, path: str, tid: str) -> bool:
    d, tid = store_dir(home, path), safe_id(tid)
    hit = False
    for f in (d / f"{tid}.json", d / f"{tid}.meta.json"):
        if f.exists():
            f.unlink()
            hit = True
    return hit


def sweep(home: Path, days: int) -> int:
    """Delete imported traces older than ``days`` (every project). 0 = keep forever."""
    if not days or days <= 0:
        return 0
    cut, n = time.time() - days * 86400, 0
    for f in (home / "traces").glob("*/*.meta.json"):
        try:
            m = json.loads(f.read_text("utf-8"))
        except (OSError, ValueError):
            continue
        if m.get("imported_at", 0) < cut:
            for x in (f, f.with_name(f"{m['id']}.json")):
                x.unlink(missing_ok=True)
            n += 1
    return n


def forget(home: Path, path: str) -> None:
    shutil.rmtree(store_dir(home, path), ignore_errors=True)


# --------------------------------------------------------------------------- Langfuse URL + keys
def parse_url(url: str) -> tuple[str, str]:
    """A Langfuse trace URL (UI page, peek link, or the public API path) -> (base URL, trace id)."""
    u = urllib.parse.urlparse(url.strip())
    if u.scheme not in ("http", "https") or not u.netloc:
        raise TraceError("Langfuse trace 주소(https://…/traces/<trace id>)를 붙여넣으세요.")
    q = urllib.parse.parse_qs(u.query)
    m = re.search(r"/traces/([^/?#]+)", u.path)
    tid = (q.get("peek") or [None])[0] or (m.group(1) if m else None)
    if not tid:
        raise TraceError(
            "주소에서 trace id 를 찾지 못했습니다. trace 화면의 주소를 그대로 붙여넣으세요."
        )
    pre = (
        u.path.split("/project/")[0]
        if "/project/" in u.path
        else u.path.split("/api/public/")[0]
        if "/api/public/" in u.path
        else ""
    )
    pre = "" if "/traces" in pre else pre.rstrip("/")
    return f"{u.scheme}://{u.netloc}{pre}", urllib.parse.unquote(tid)


def fetch(base: str, tid: str, pk: str, sk: str, timeout: float = 20) -> str:
    req = urllib.request.Request(f"{base}/api/public/traces/{urllib.parse.quote(tid)}")
    req.add_header("Authorization", "Basic " + base64.b64encode(f"{pk}:{sk}".encode()).decode())
    req.add_header("Accept", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=tls()) as r:
            return r.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise TraceError(
                "키가 맞지 않습니다. 이 Langfuse 프로젝트의 public key 와 secret key 인지 확인하세요."
            ) from e
        if e.code == 404:
            raise TraceError(
                "trace 를 찾지 못했습니다. 샘플링으로 기록되지 않은 실행이거나, 다른 프로젝트의 키일 수 있습니다."
            ) from e
        raise TraceError(f"Langfuse 가 {e.code} 오류를 돌려줬습니다.") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise TraceError(
            f"Langfuse({urllib.parse.urlparse(base).netloc})에 연결하지 못했습니다. 사내망이면 VPN 이나 사내 PC 에서 다시 시도하세요."
        ) from e


SERVICE = "LangGraph Swagger · Langfuse"
KEY_OK = re.compile(r"^[A-Za-z0-9_\-.]{4,200}$")


def _chain() -> list[str]:
    k = os.environ.get("LGS_KEYCHAIN")  # tests: a scratch keychain file
    return [k] if k else []


def keys_get(host: str) -> tuple[str, str] | None:
    """The host's keys from the macOS Keychain (Windows / Linux: a user-only file, see secretstore)."""
    if not secretstore.keychain():
        v = secretstore.get(SERVICE, host)
        try:
            d = json.loads(v) if v else None
            return (d["pk"], d["sk"]) if d else None
        except (ValueError, KeyError, TypeError):
            return None
    if not shutil.which("security"):
        return None
    r = subprocess.run(
        ["security", "find-generic-password", "-s", SERVICE, "-a", host, "-w", *_chain()],
        capture_output=True,
        text=True,
        timeout=10,
    )
    if r.returncode:
        return None
    try:
        v = json.loads(r.stdout.strip())
        return v["pk"], v["sk"]
    except (ValueError, KeyError, TypeError):
        return None


def keys_set(host: str, pk: str, sk: str) -> None:
    if not (KEY_OK.match(pk) and KEY_OK.match(sk) and KEY_OK.match(host.replace(":", "_"))):
        raise TraceError("키 형식이 올바르지 않습니다 (pk-lf-… / sk-lf-…).")
    if not secretstore.keychain():
        if not secretstore.put(SERVICE, host, json.dumps({"pk": pk, "sk": sk})):
            raise TraceError("키를 저장하지 못했습니다.")
        return
    if not shutil.which("security"):
        raise TraceError("키를 저장할 macOS 키체인을 쓸 수 없습니다.")
    secret = json.dumps({"pk": pk, "sk": sk}).replace('"', '\\"')
    chain = " ".join(f'"{c}"' for c in _chain())
    # through stdin (security -i), so the secret never shows in the process list
    cmd = f'add-generic-password -U -s "{SERVICE}" -a "{host}" -l "{SERVICE} ({host})" -w "{secret}" {chain}\n'
    r = subprocess.run(["security", "-i"], input=cmd, capture_output=True, text=True, timeout=10)
    if r.returncode or "error" in (r.stderr + r.stdout).lower():
        raise TraceError("키를 저장하지 못했습니다.")


def keys_delete(host: str) -> None:
    if not secretstore.keychain():
        secretstore.put(SERVICE, host, None)
    elif shutil.which("security"):
        subprocess.run(
            ["security", "delete-generic-password", "-s", SERVICE, "-a", host, *_chain()],
            capture_output=True,
            timeout=10,
        )


def masked(pk: str) -> dict:
    return {"pk": pk[:6] + "•" * 4 + pk[-3:], "sk": "sk-lf-•••••"}


# --------------------------------------------------------------------------- self-check
def _demo() -> None:
    """python -m langgraph_swagger.trace: parse, rebuild state, branch, versions (no files)."""

    def o(
        i,
        name,
        node=None,
        ns=None,
        step=None,
        parent=None,
        typ="SPAN",
        s=0.0,
        e=0.1,
        inp=None,
        out=None,
        **kw,
    ):
        meta = (
            {"langgraph_node": node, "langgraph_step": step, "langgraph_checkpoint_ns": ns}
            if node
            else {}
        )
        iso = lambda t: dt.datetime.fromtimestamp(1765600000 + t, dt.timezone.utc).isoformat()  # noqa: E731
        return {
            "id": i,
            "name": name,
            "type": typ,
            "parentObservationId": parent,
            "metadata": meta,
            "startTime": iso(s),
            "endTime": iso(e),
            "input": inp,
            "output": out,
            **kw,
        }

    raw = {
        "id": "t1",
        "release": "abc1234",
        "input": {"q": "hi", "messages": [{"type": "human", "content": "hi", "id": "m1"}]},
        "observations": [
            o("r", "LangGraph", s=0, e=9),
            o(
                "a",
                "plan",
                "plan",
                "plan:1",
                1,
                "r",
                s=0.1,
                e=1,
                out={"messages": [{"type": "ai", "content": "x", "id": "m2"}], "n": 1},
            ),
            o(
                "a1",
                "ChatOpenAI",
                "plan",
                "plan:1",
                1,
                "a",
                "GENERATION",
                0.2,
                0.9,
                model="gpt-4.1",
                usageDetails={"input": 10, "output": 2},
            ),
            o("a2", "route", "plan", "plan:1", 1, "a", s=0.9, e=0.95, out="ask"),
            o(
                "b",
                "ask",
                "ask",
                "ask:2",
                2,
                "r",
                s=1,
                e=1.1,
                out={"__interrupt__": [{"value": "which?"}]},
                statusMessage="GraphInterrupt",
            ),
            o(
                "b2",
                "ask",
                "ask",
                "ask:2",
                2,
                "r",
                s=6,
                e=6.1,
                out={
                    "update": {"n": 2, "answer": "the late one"},
                    "goto": "work",
                    "resume": None,
                    "graph": None,
                },
            ),
            o("c", "work", "work", "work:3", 3, "r", s=6.1, e=8),
            o("c1", "LangGraph", "work", "work:3", 3, "c", s=6.2, e=7.9, inp={"job": "j"}),
            o("c2", "step", "step", "work:3|step:9", 1, "c1", s=6.3, e=7, out={"done": True}),
            o(
                "c3",
                "get_x",
                "step",
                "work:3|step:9",
                1,
                "c2",
                "TOOL",
                6.4,
                6.9,
                inp={"k": 1},
                out={"v": "[REDACTED]"},
            ),
            o(
                "c4",
                "POST /api/x",
                "step",
                "work:3|step:9",
                1,
                "c3",
                s=6.5,
                e=6.8,
                metadata={
                    "langgraph_node": "step",
                    "langgraph_checkpoint_ns": "work:3|step:9",
                    "http.url": "https://b/api/x",
                },
            ),
        ],
    }
    tr = parse(json.dumps(raw))
    assert tr["sha"] == "abc1234" and tr["question"] == "hi"
    model = {
        "schemas": {
            "S": {
                "fields": [
                    {"name": "messages", "reducer": "_add_messages"},
                    {"name": "n", "reducer": None},
                ]
            }
        },
        "tools": [{"name": "get_x"}],
        "graphs": [
            {
                "id": "main",
                "kind": "main",
                "state_schema": "S",
                "nodes": [
                    {"name": "plan", "func": {"file": "a.py", "line": 3}},
                    {"name": "ask"},
                    {"name": "work", "events": [{"kind": "subgraph", "extra": {"graph": "sub"}}]},
                ],
                "edges": [
                    {"source": "__start__", "target": "plan"},
                    {
                        "source": "plan",
                        "target": "ask",
                        "kind": "conditional",
                        "label": "ask",
                        "branch": {"name": "route", "reads": ["n"]},
                    },
                    {
                        "source": "plan",
                        "target": "work",
                        "kind": "conditional",
                        "label": "work",
                        "branch": {"name": "route", "reads": ["n"]},
                    },
                    {"source": "ask", "target": "work", "kind": "command"},
                ],
            },
            {
                "id": "sub",
                "kind": "hidden",
                "name": "pkg.sub_agent._graph",
                "nodes": [{"name": "step"}],
                "edges": [{"source": "__start__", "target": "step"}],
            },
        ],
    }
    r = build(tr, model)
    ids = [s["id"] for s in r["steps"]]
    assert ids == ["1", "2", "3", "3-1"], ids
    s1, s2, s3, s31 = r["steps"]
    assert [m["id"] for m in s2["input_state"]["messages"]] == ["m1", "m2"]  # add_messages appended
    assert s1["route"]["went"] == "ask" and s1["route"]["values"] == [{"field": "n", "value": 1}]
    assert (
        s2["wait"] == 4.9 and s2["dur"] < 0.3 and s2["paused"]
    )  # paused for the user: not step time
    assert s2["route"]["kind"] == "command" and s2["route"]["went"] == "work"
    assert s3["sub"]["name"] == "sub_agent" and s31["input_state"] == {"job": "j"}
    assert [c["kind"] for c in s31["calls"]] == ["tool", "http"] and s31["calls"][0]["result"] == {
        "v": {"__lgs": "masked"}
    }
    assert (
        r["totals"]["llm"] == 1
        and r["totals"]["tin"] == 10
        and r["totals"]["agents"] == {"sub_agent": 1}
    )
    assert not r["missing"]["nodes"] and not r["missing"]["edges"], r["missing"]
    w = walked(r)
    assert compare(skeleton(model), w)["ok"]
    old = json.loads(json.dumps(model))
    old["graphs"][0]["nodes"][1]["name"] = "asker"
    old["graphs"][0]["edges"] = [
        e for e in old["graphs"][0]["edges"] if "ask" not in (e["source"], e["target"])
    ]
    c = compare(skeleton(old), w)
    assert (
        not c["ok"] and c["missing_nodes"] == ["ask"] and ["plan", "ask"] in c["missing_edges"]
    ), c
    assert mark("abc... [truncated, 3.2KB]") == {"__lgs": "trunc", "text": "abc", "size": "3.2KB"}
    assert parse_url("https://lf.example.com/project/p1/traces/abc?timestamp=1") == (
        "https://lf.example.com",
        "abc",
    )
    assert parse_url("https://lf.example.com/project/p1/traces?peek=xyz") == (
        "https://lf.example.com",
        "xyz",
    )
    assert parse_url("http://127.0.0.1:9/api/public/traces/t9") == ("http://127.0.0.1:9", "t9")
    try:
        parse('{"observations": [{"id": "x", "name": "n"}]}')
        raise AssertionError("no langgraph metadata must be refused")
    except TraceError:
        pass
    print("trace self-check ok")


if __name__ == "__main__":
    _demo()
