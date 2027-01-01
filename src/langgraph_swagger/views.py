"""Text views of the model, for coding agents and terminals.

Every view prints the same facts the HTML page shows, so an agent reading
``langgraph-swagger show ...`` understands the graph exactly as well as the
person looking at the page.

Items are addressed with refs, which the page also copies and sends::

    lgs://graph/<graph>
    lgs://node/<graph>#<node>
    lgs://field/<Schema>.<field>
    lgs://tool/<name>
    lgs://audit/<section>
    lgs://refactor/<gaps|all|rule id>
"""

from __future__ import annotations

import json
import re

from langgraph_swagger import redact, terms

KIND_LABEL = {
    "llm": "LLM",
    "embedding": "Embedding",
    "decision": "Decision",
    "tool": "Tool",
    "http": "HTTP",
    "interrupt": "Interrupt (human-in-the-loop)",
    "subgraph": "Graph call",
    "dispatch": "Dispatch",
    "command": "Command(goto)",
    "send": "Send",
}
ORDER = ["llm", "embedding", "decision", "tool", "http", "interrupt", "subgraph", "dispatch", "command", "send"]
AUDIT_SECTIONS = [
    "sites",
    "graphs",
    "unresolved",
    "unreachable",
    "fields",
    "tools",
    "routes",
    "truncated",
]


# --------------------------------------------------------------------------- lookup
def display_name(g: dict) -> str:
    """Same short name the page shows (``fare_agent`` for ``...fares.fare_agent._graph``)."""
    if g.get("kind") == "main":
        return "main"
    parts = [p for p in re.split(r"[./]", str(g.get("name") or g["id"])) if p]
    last = parts.pop() if parts else str(g["id"])
    while parts and (last.startswith("_") or last in ("graph", "compiled", "app", "workflow")):
        last = parts.pop()
    return last


def find_graph(model: dict, key: str) -> dict | None:
    for g in model["graphs"]:
        if key in (g["id"], display_name(g)):
            return g
    return None


def find_node(model: dict, graph_key: str | None, node: str) -> tuple[dict, dict] | None:
    graphs = [find_graph(model, graph_key)] if graph_key else model["graphs"]
    for g in graphs:
        if not g:
            continue
        for n in g["nodes"]:
            if n["name"] == node:
                return g, n
    return None


def node_ref(g: dict, n: dict) -> str:
    return f"lgs://node/{display_name(g)}#{n['name']}"


def parse_ref(ref: str) -> tuple[str, str]:
    """``lgs://node/main#x`` -> ("node", "main#x"). Bare words are treated as search."""
    m = re.match(r"^lgs://(graph|node|field|tool|audit|infra|refactor)/(.+)$", ref.strip())
    return (m.group(1), m.group(2)) if m else ("find", ref)


def render_ref(model: dict, ref: str) -> str:
    return redact.text(_render_ref(model, ref))  # show / Copy for Claude / inbox: never a secret


def _render_ref(model: dict, ref: str) -> str:
    kind, rest = parse_ref(ref)
    if kind == "graph":
        g = find_graph(model, rest)
        return graph_md(model, g) if g else f"No graph `{rest}`.\n\n" + graphs_index(model)
    if kind == "node":
        gkey, _, name = rest.partition("#")
        hit = find_node(model, gkey or None, name)
        return node_md(model, *hit) if hit else f"No node `{rest}`.\n\n" + find_md(model, name)
    if kind == "field":
        return field_md(model, rest)
    if kind == "tool":
        return tool_md(model, rest)
    if kind == "audit":
        return audit_md(model, rest)
    if kind == "infra":
        return infra_md(model, rest)
    if kind == "refactor":
        return gaps_md(model) if rest == "gaps" else refactor_md(model, rest)
    return find_md(model, rest)


# --------------------------------------------------------------------------- helpers
def _section(title: str, items: list[str], empty: str) -> list[str]:
    return ["", title] + (items or [f"- {empty}"])


def _loc(file: str | None, line: int | None) -> str:
    return f"{file}:{line}" if file else "?"


def _counts(n: dict) -> dict:
    c: dict = {}
    for e in n.get("events", []):
        c[e["kind"]] = c.get(e["kind"], 0) + 1
    return c


def _badges(n: dict) -> str:
    c = _counts(n)
    return ", ".join(f"{KIND_LABEL[k].split(' ')[0]} {c[k]}" for k in ORDER if c.get(k))


def _edge_line(model: dict, e: dict) -> str:
    target = "END" if e["target"] == "__end__" else e["target"]
    how = {"conditional": "if", "command": "Command(goto)", "join": "join"}.get(e["kind"], "always")
    out = f"→ {target} ({how}"
    if e["kind"] == "conditional" and e.get("label"):
        out += f", key {e['label']}"
    out += ")"
    conds = [c["conds"] for c in e.get("conds") or []]
    if conds:
        out += " when " + " | ".join(" and ".join(c) if c else "otherwise" for c in conds)
    if e.get("unreachable_by_code"):
        out += "  [no return statement reaches this key]"
    return out


def _event_md(model: dict, e: dict) -> str:
    x = e.get("extra") or {}
    label = e["label"]
    if e["kind"] == "subgraph" and x.get("graph"):
        g = find_graph(model, x["graph"])
        label = f"{display_name(g) if g else x['graph']}.{label.split('.')[-1]}"
    bits = []
    for key, name in (
        ("model", "model"),
        ("structured_output", "structured output"),
        ("method", None),
        ("url", None),
    ):
        if x.get(key) and name:
            bits.append(f"{name}: {x[key]}")
    if x.get("tools"):
        bits.append("tools bound: " + ", ".join(x["tools"]))
    if x.get("stream"):
        bits.append("streaming")
    if x.get("prompts"):
        bits.append("prompts: " + ", ".join(x["prompts"]))
    if x.get("candidates"):
        bits.append("candidates: " + ", ".join(x["candidates"]))
    if x.get("graph"):
        g = find_graph(model, x["graph"])
        bits.append(f"opens lgs://graph/{display_name(g) if g else x['graph']}")
    if x.get("confidence"):
        bits.append(f"confidence: {x['confidence']}")
    if x.get("deferred"):
        bits.append("deferred (inner function, not called inline)")
    line = f"- **{KIND_LABEL.get(e['kind'], e['kind'])}** `{label}` at {_loc(e['file'], e['line'])}"
    if bits:
        line += "\n  - " + "; ".join(bits)
    if e.get("chain"):
        line += "\n  - reached via: " + " → ".join(e["chain"])
    return line


# --------------------------------------------------------------------------- views
def graphs_index(model: dict) -> str:
    rows = ["| graph | kind | nodes | LLM | tool | parent | ref |", "|---|---|---|---|---|---|---|"]
    for g in model["graphs"]:
        llm = sum(_counts(n).get("llm", 0) for n in g["nodes"])
        tool = sum(_counts(n).get("tool", 0) for n in g["nodes"])
        parent = find_graph(model, g["parent"]) if g.get("parent") else None
        rows.append(
            f"| {display_name(g)} | {g['kind']} | {len(g['nodes'])} | {llm} | {tool} | "
            f"{display_name(parent) if parent else ''} | lgs://graph/{display_name(g)} |"
        )
    return "\n".join(rows)


def summary_md(model: dict) -> str:
    m, a = model["meta"], model["audit"]["summary"]
    total = {k: 0 for k in ORDER}
    for g in model["graphs"]:
        for n in g["nodes"]:
            for k, v in _counts(n).items():
                total[k] = total.get(k, 0) + v
    endpoints = sorted({u for t in model["tools"] for u in t["endpoints"]})
    out = [
        f"# LangGraph map: {m['root']}",
        f"target `{m['target']}` · git {m.get('git')} · generated {m.get('generated_at')} · "
        f"langgraph {m.get('langgraph')}",
        "",
        "## Graphs",
        graphs_index(model),
        "",
        "## Totals",
        f"- LLM calls {total['llm']}, embedding calls {total['embedding']}, decision calls "
        f"{total['decision']}, tool calls "
        f"{total['tool']}, HTTP calls {total['http']}, interrupts {total['interrupt']}",
        f"- tools {len(model['tools'])}, backend endpoints {len(endpoints)}, HTTP routes "
        f"{len(model['entrypoints'])}",
        "",
        "## Coverage (what this map may be missing)",
        f"- call sites reached {a['invoke_sites_reached']}/{a['invoke_sites_total']}, "
        f"model-like sites not reached {a['unreached_llm_like']}",
        f"- unresolved {a['unresolved']}, unreachable nodes {a.get('unreachable_nodes', 0)}, "
        f"depth-limited {a['truncated']}, unmapped StateGraph {a['statgraph_sites_unmapped']}",
        "",
        "Drill down: `langgraph-swagger show lgs://graph/main`, "
        "`langgraph-swagger show lgs://node/main#<node>`, `langgraph-swagger find <text>`.",
    ]
    return "\n".join(out)


def graph_md(model: dict, g: dict) -> str:
    schema = model["schemas"].get(g.get("state_schema") or "", {})
    parent = find_graph(model, g["parent"]) if g.get("parent") else None
    callers = [
        f"{display_name(pg)} › {n['name']}"
        for pg in model["graphs"]
        for n in pg["nodes"]
        for e in n["events"]
        if e["kind"] == "subgraph" and (e.get("extra") or {}).get("graph") == g["id"]
    ]
    built = g.get("built_at") or {}
    out = [
        f"# Graph `{display_name(g)}` ({g['kind']})",
        f"- id: `{g['id']}`",
        f"- built at: {_loc(built.get('file'), built.get('line'))}"
        + (" (inferred)" if built.get("inferred") else ""),
        f"- state: `{schema.get('name', '?')}` ({len(schema.get('fields', []))} fields)",
    ]
    if parent:
        out.append(f"- parent graph: {display_name(parent)}")
    if callers:
        out.append("- invoked from: " + ", ".join(sorted(set(callers))))
    for note in g.get("notes", []):
        out.append(f"- note: {note}")
    entry = [e["target"] for e in g["edges"] if e["source"] == "__start__"]
    out += ["", "## Flow", f"start → {', '.join(entry) or '?'}"]
    for n in g["nodes"]:
        badges = _badges(n)
        head = f"- **{n['name']}** [{n['kind']}]" + (f" ({badges})" if badges else "")
        out.append(head)
        for e in g["edges"]:
            if e["source"] == n["name"]:
                out.append("  " + _edge_line(model, e))
        for e in n["events"]:
            if e["kind"] == "subgraph" and (e.get("extra") or {}).get("graph"):
                sub = find_graph(model, e["extra"]["graph"])
                out.append(f"  ⇢ runs graph {display_name(sub) if sub else e['extra']['graph']}")
    out += [
        "",
        "## Nodes",
        "| node | reads | writes | calls | function |",
        "|---|---|---|---|---|",
    ]
    for n in g["nodes"]:
        fn = n.get("func") or {}
        out.append(
            f"| {n['name']} | {len(n.get('reads', []))} | {len(n.get('writes', []))}"
            f"{'+?' if n.get('writes_partial') else ''} | {_badges(n) or '-'} | "
            f"{_loc(fn.get('file'), fn.get('line')) if fn else n['kind']} |"
        )
    out += ["", f"Node detail: `langgraph-swagger show lgs://node/{display_name(g)}#<node>`"]
    return "\n".join(out)


def node_md(model: dict, g: dict, n: dict) -> str:
    fn = n.get("func") or {}
    out = [f"# Node `{n['name']}` in graph `{display_name(g)}`", f"ref: {node_ref(g, n)}"]
    if fn:
        out += [
            f"- function: `{fn.get('qualname')}` at {_loc(fn.get('file'), fn.get('line'))}",
        ]
        if fn.get("doc_full") or fn.get("doc"):
            out += ["", "> " + (fn.get("doc_full") or fn.get("doc")).replace("\n", "\n> ")]
    if n.get("subgraph"):
        sub = find_graph(model, n["subgraph"])
        out.append(f"- this node is a compiled subgraph: lgs://graph/{display_name(sub)}")
    incoming = [e for e in g["edges"] if e["target"] == n["name"]]
    out += _section(
        "## Comes from",
        [
            f"- {e['source']} ({e['kind']}{', ' + e['label'] if e.get('label') else ''})"
            for e in incoming
        ],
        "nothing",
    )

    def sites(mapping: dict, field: str) -> str:
        locs = mapping.get(field) or []
        return ", ".join(_loc(f, line) for f, line in locs[:4]) + (" …" if len(locs) > 4 else "")

    out += ["", f"## Input: state fields read ({len(n.get('reads', []))})"]
    if n.get("io_via_subgraph"):
        out.append("(collected from the subgraph's inner nodes)")
    out += [f"- `{f}`: {sites(n.get('read_sites', {}), f)}" for f in n.get("reads", [])] or [
        "- none"
    ]
    out += ["", f"## Output: state fields written ({len(n.get('writes', []))})"]
    if n.get("returns_state"):
        out.append(
            "(the node returns the state object; the fields it edits in place are the writes)"
        )
    if n.get("writes_partial"):
        out.append("(partial: some return paths could not be resolved)")
    out += [f"- `{f}`" for f in n.get("writes", [])] or ["- none"]
    if n.get("mutations"):
        out += ["", "## In-place mutations"]
        out += [f"- `{f}`: {sites(n.get('mutation_sites', {}), f)}" for f in n["mutations"]]
    events = sorted(
        n.get("events", []), key=lambda e: ORDER.index(e["kind"]) if e["kind"] in ORDER else 99
    )
    out += ["", f"## Calls ({len(events)})"]
    out += [_event_md(model, e) for e in events] or ["- none"]
    outgoing = [e for e in g["edges"] if e["source"] == n["name"]]
    if outgoing:
        branch = next((e.get("branch") for e in outgoing if e.get("branch")), None)
        title = "## Routes out"
        if branch and branch.get("func"):
            bf = branch["func"]
            title += f" (router `{bf.get('qualname')}` at {_loc(bf.get('file'), bf.get('line'))})"
        out += ["", title] + ["- " + _edge_line(model, e) for e in outgoing]
    if n.get("prompts"):
        out += ["", "## Prompts referenced", "- " + ", ".join(n["prompts"])]
    if n.get("unresolved"):
        out += ["", "## Not resolved by the analyzer"]
        out += [
            f"- {u['reason']}: `{u['what']}` at {_loc(u.get('file'), u.get('line'))}"
            for u in n["unresolved"]
        ]
    if n.get("meta"):
        out += ["", "## Node options"] + [f"- {k} = {v}" for k, v in n["meta"].items()]
    return "\n".join(out)


def _field_at(model: dict, who: str, field: str, *keys: str) -> str:
    """Where ``graph › node`` (or ``graph › branch:node``) touches a field: `` at a.py:3, a.py:9``, or nothing."""
    gid, _, node = who.partition(" › ")
    g = next((x for x in model["graphs"] if x["id"] == gid), {"edges": [], "nodes": []})
    if node.startswith("branch:"):
        owners = [e.get("branch") or {} for e in g["edges"] if e["source"] == node[7:]]
    else:
        owners = [n for n in g["nodes"] if n["name"] == node]
    at = set()
    for o in owners:
        for k in keys:
            for s in (o.get(k) or {}).get(field, []):  # static maps hold node lines only (the node's own file)
                at.add(tuple(s) if isinstance(s, (list, tuple)) else ((o.get("func") or {}).get("file"), s))
    locs = sorted(x for x in at if x[0])
    return " at " + ", ".join(_loc(*x) for x in locs[:4]) + (" …" if len(locs) > 4 else "") if locs else ""


def field_md(model: dict, key: str) -> str:
    schema_name, _, field = key.rpartition(".")
    hits = []
    for sid, s in model["schemas"].items():
        if schema_name and s["name"] != schema_name and sid != schema_name:
            continue
        for f in s["fields"]:
            if f["name"] == (field or key):
                hits.append((s, f))
    if not hits:
        return f"No state field `{key}`.\n\n" + find_md(model, field or key)
    out = []
    for s, f in hits:
        out += [
            f"# State field `{s['name']}.{f['name']}`",
            f"ref: lgs://field/{s['name']}.{f['name']}",
            f"- type: `{f['type']}`, reducer: {f.get('reducer') or 'replace'}, "
            + (terms.need(f, "need") if "need" in f else f"default: {f.get('default') or '-'}"),
            f"- status: {f.get('status', 'not used by a mapped graph')}"
            + (" · set by an HTTP route" if f.get("api_input") else ""),
        ]
        if f.get("never") and "need" not in f:
            out.append("- Never set: no node, API or graph input fills it, so nodes always read its default")
        if f.get("check"):
            out.append(f"- validator code looks at it: `{f['check']['code']}` {_loc(*f['check']['site'])}")
        if f.get("description"):
            out.append(f"- description: {f['description']}")
        inherited = f" in `{f['owner']}`" if f.get("owner") and f["owner"] != s["name"] else ""
        if inherited or f.get("site"):
            out.append(f"- declared{inherited}" + (f" at {_loc(*f['site'])}" if f.get("site") else ""))
        at = {r: _field_at(model, r, f["name"], "read_sites") for r in f.get("readers", [])}
        out += _section("## Read by", [f"- {r}{x}" for r, x in at.items()], "nobody")
        at = {w: _field_at(model, w, f["name"], "write_sites", "mutation_sites") for w in f.get("writers", [])}
        out += _section("## Written by", [f"- {w}{x}" for w, x in at.items()], "nobody")
        out.append("")
    return "\n".join(out)


def _arg(v: dict) -> dict:
    """A tool argument in the words of terms.need: its default is a JSON value in the map."""
    d = v.get("default")
    return {**v, "default": None if d is None or v.get("runtime") else repr(d) if not isinstance(d, str) else json.dumps(d, ensure_ascii=False), "empty": d is None}


def tool_md(model: dict, name: str) -> str:
    t = next((x for x in model["tools"] if x["name"] == name), None)
    if t is None:
        return f"No tool `{name}`.\n\n" + find_md(model, name)
    fn = t.get("func") or {}
    defined = _loc(fn.get("file"), fn.get("line")) if fn else t.get("defined_as") or "?"
    out = [
        f"# Tool `{t['name']}`",
        f"ref: lgs://tool/{t['name']}",
        f"- defined at: {defined}",
        "",
        "## Description (what the model sees)",
        t["description"] or "(empty)",
        "",
        "## Arguments",
    ]
    args = [
        f"- `{k}`: {v.get('type', '?')}, {terms.need(_arg(v))}" + (f": {v['description']}" if v.get("description") else "")
        + "".join(f"\n  - filled by {terms.fill(x)}" + (f" in {', '.join(x['by'])}" if x["by"] else "") for x in v.get("fill") or [])
        + (f"\n  - filled by: not known{' in ' + ', '.join(left) if v.get('fill') else ''}" if (left := terms.unknown(t, v)) else "")
        for k, v in t["args"].items()
    ]
    if any(v.get("fill") for v in t["args"].values()):
        args.append(f"({terms.legend('llm', 'code', 'both')}.)")
    out += args or ["- none"]
    reaches = [f"- {u}" for u in t["endpoints"]] + [f"- {c}" for c in t.get("llm_calls", [])]
    out += _section("## Reaches", reaches, "nothing outside the process")
    out += _section(
        "## Bound by (offered to a model in)", [f"- {w}" for w in t["bound_by"]], "nobody"
    )
    out += _section("## Called by", [f"- {w}" for w in t["called_by"]], "nobody")
    return "\n".join(out)


def llm_md(model: dict) -> str:
    out = [
        "# Model calls (LLM, embedding, decision)",
        "",
        "| graph › node | call | shape | site | depth |",
        "|---|---|---|---|---|",
    ]
    for g in model["graphs"]:
        for n in g["nodes"]:
            for e in n["events"]:
                if e["kind"] not in ("llm", "embedding", "decision"):
                    continue
                x = e.get("extra") or {}
                if e["kind"] == "decision":
                    x = {**x, "structured_output": x.get("method") and f"decision {x['method']}"}
                shape = (
                    ", ".join(
                        s
                        for s in (
                            x.get("structured_output") and f"structured {x['structured_output']}",
                            x.get("tools") and f"{len(x['tools'])} tools",
                            x.get("stream") and "stream",
                        )
                        if s
                    )
                    or "plain"
                )
                out.append(
                    f"| {display_name(g)} › {n['name']} | `{e['label']}` | {shape} | "
                    f"{_loc(e['file'], e['line'])} | {len(e.get('chain', []))} |"
                )
    return "\n".join(out)


def gaps_md(model: dict) -> str:
    """What the map could not draw (code the agent never uses is left out: see refactor)."""
    g = model.get("gaps")
    if not g:
        return "No trace-gap data in this map (rebuild with a newer langgraph-swagger)."
    out = [f"# Trace gaps: {g['count']}", ""]
    for it in g["items"]:
        where = f"{it['graph']} › {it['node']}: " if it.get("node") else ""
        cand = f" (candidates: {', '.join(it['candidates'])})" if it.get("candidates") else ""
        out.append(
            f"- {where}`{it['what']}` at {_loc(it.get('file'), it.get('line'))}: {it['reason']}"
            + (" [decided at runtime]" if it.get("runtime") else "")
            + cand
        )
    if g.get("outside"):
        out += ["", "Left out (code the agent never uses): "
                + ", ".join(f"{k} {v}" for k, v in g["outside"].items())]  # fmt: skip
    for c in g.get("api_calls", []):
        out.append(f"- called from API code, not a node: `{c['call']}` in {c['function']} at {c['file']}:{c['line']}")
    return "\n".join(out)


def refactor_md(model: dict, rule: str = "all") -> str:
    """Refactoring candidates, each proved by a guarded rule over the code (no run, no LLM)."""
    r = model.get("refactor")
    if not r:
        return "No refactoring data in this map (rebuild with a newer langgraph-swagger)."
    items = [i for i in r["items"] if not i.get("ignored") and rule in ("all", "", i["rule"])]
    out = [f"# Refactoring candidates: {len(items)}", ""]
    for group, title in (("remove", "Remove"), ("fix", "Fix")):
        rows = [i for i in items if i["group"] == group]
        if rows:
            out += [f"## {title} ({len(rows)})"] + [
                f"- [{i['rule']}] `{i['target']}` at {_loc(i.get('file'), i.get('line'))}: {i['why']}"
                + (" RISK" if i.get("risk") else "")
                for i in rows
            ] + [""]
    if r.get("silenced"):
        out += ["## Rules this repo keeps from judging"]
        out += [f"- {s['rule']}: {s['why']}" for s in r["silenced"]]
    ign = sum(1 for i in r["items"] if i.get("ignored"))
    if ign:
        out.append(f"\n{ign} item(s) marked as a false alarm in {r['ignore_file']}.")
    return "\n".join(out)


def audit_md(model: dict, section: str = "") -> str:
    a = model["audit"]
    if section not in AUDIT_SECTIONS:
        s = a["summary"]
        lines = ["# Coverage", ""] + [f"- {k}: {v}" for k, v in s.items()]
        lines += ["", "Sections: " + ", ".join(f"lgs://audit/{x}" for x in AUDIT_SECTIONS)]
        return "\n".join(lines)
    rows: list[str] = [f"# Coverage › {section}", ""]
    if section == "sites":
        for s in a["invoke_sites"]:
            state = (
                "reached"
                if s["reached"]
                else ("NOT REACHED (model-like)" if s["llm_like"] else "not reached")
            )
            rows.append(
                f"- {state}: `{s['call']}` in {s['function']} at {s['file']}:{s['line']}"
                + (
                    ""
                    if s["imported"]
                    else " (import failed: static analysis)"
                    if model["meta"].get("static")
                    else " (module never imported)"
                )
            )
    elif section == "graphs":
        rows += [
            f"- {g['status']}: StateGraph at {g['file']}:{g['line']}" for g in a["graph_sites"]
        ]
    elif section == "unresolved":
        rows += [
            f"- {u['graph']} › {u['node']}: {u['reason']} `{u['what']}` at "
            f"{_loc(u.get('file'), u.get('line'))}"
            for u in a["unresolved"]
        ] or ["- none"]
    elif section == "unreachable":
        rows += [
            f"- {u['graph']} › {u['node']}: {u['hint']}" for u in a.get("unreachable_nodes", [])
        ] or ["- none"]
    elif section == "fields":
        rows += [f"- {f['schema']}.{f['field']}: {f['status']}" for f in a["fields"]] or ["- none"]
    elif section == "tools":
        rows += [f"- {t['name']} ({t.get('defined_as')})" for t in a["tools_unused"]] or ["- none"]
    elif section == "routes":
        rows += [
            f"- {r['file']}:{r['line']}: {r['hint']}" for r in a.get("route_files_not_imported", [])
        ] or ["- none"]
    elif section == "truncated":
        rows += [f"- {t['function']} at {t['file']}:{t['line']}" for t in a["truncated"]] or [
            "- none"
        ]
    return "\n".join(rows)


def find_md(model: dict, text: str) -> str:
    q = text.lower().strip()
    hits: list[str] = []
    for g in model["graphs"]:
        for n in g["nodes"]:
            hay = (
                [n["name"]]
                + n.get("reads", [])
                + n.get("writes", [])
                + [e["label"] for e in n.get("events", [])]
            )
            if any(q in h.lower() for h in hay):
                why = "name" if q in n["name"].lower() else "reads/writes/calls"
                hits.append(f"- node {node_ref(g, n)} (matches {why})")
    for s in model["schemas"].values():
        for f in s["fields"]:
            if q in f["name"].lower():
                hits.append(f"- field lgs://field/{s['name']}.{f['name']}")
    for t in model["tools"]:
        if q in t["name"].lower() or any(q in u.lower() for u in t["endpoints"]):
            hits.append(f"- tool lgs://tool/{t['name']}")
    if not hits:
        return f"Nothing matches `{text}`."
    return f"# Matches for `{text}` ({len(hits)})\n" + "\n".join(hits[:200])


def everything_md(model: dict) -> str:
    """Whole map in one document (summary, every graph, every node)."""
    parts = [summary_md(model)]
    for g in model["graphs"]:
        parts.append(graph_md(model, g))
        parts.extend(node_md(model, g, n) for n in g["nodes"])
    parts.append(llm_md(model))
    parts.append(audit_md(model))
    return "\n\n---\n\n".join(parts)


def infra_md(model: dict, key: str = "") -> str:
    """The Infra view as text: the whole summary, or one resource / table / env name. No values."""
    from langgraph_swagger import dbmap, infra

    inf = model.get("infra")
    if not key or not inf:
        return infra.summary_md(model) + "\n" + dbmap.summary_md(model)
    k = key.lower()
    r = next((x for x in inf["resources"] if x["id"].lower() == k or k in [str(v).lower() for v in x["names"].values()]), None)
    if r:
        out = [f"# {r['label']} `{r['id']}`", f"- defined in {_loc(r.get('file'), r.get('line'))} ({r['source']}, {r['conf']})"]
        out += [f"- name ({v}): {n}" for v, n in r["names"].items()]
        out += [f"- {a}: {v}" for a, v in r["attrs"].items()]
        users = [x for x in inf["links"] if x["to"] == r["id"]]
        out += [f"- used by node `{x['node']}` ({x['graph']}): {x['rw']}, {x['conf']}" for x in users] or ["- no node uses it (or static mode)"]
        env = [e["name"] for e in inf["env"] if any(d.get("ref") == r["id"] or d.get("resource") == r["id"] for d in e["defined_in"])]
        if env:
            out.append("- env names: " + ", ".join(env))
        return "\n".join(out)
    t = next((x for x in inf["tables"] if x["name"].lower() == k.removeprefix("table.")), None)
    if t:
        out = [f"# table `{(t['schema'] + '.') if t['schema'] else ''}{t['name']}` ({t['conf']})"]
        out += [f"- {c['name']}: {c['type']}{' PK' if c['pk'] else ''}{' FK ' + c['fk'] if c['fk'] else ''}" for c in t["columns"]]
        out += [f"- source: {s['kind']} {_loc(s['file'], s['line'])}" for s in t["sources"][:8]]
        out += [f"- node `{x['node']}` {x['rw']}" for x in inf["links"] if x["to"] == "table." + t["name"].lower()]
        return "\n".join([*out, *filter(None, [dbmap.summary_md(model, k)])])
    e = next((x for x in inf["env"] if x["name"].lower() == k), None)
    if e:
        out = [f"# env `{e['name']}` ({e['kind']}; value never read)"]
        out += [f"- {terms.need(e)}" + (" (the readers differ; this is the strictest)" if e.get("differ") else "")] if "required" in e else []
        out += [f"- read at {_loc(r['file'], r['line'])}" + (f": {terms.need(r)}" if "required" in r else " (has a default)" if r.get("default") else "")
                + (f" (the name is written at {_loc(*r['named'])})" if r.get("named") else "") + (" (a test or a left-out folder: does not count)" if r.get("side") else " (a file no run gets to)" if r.get("off") else "") for r in e["read_by"]]
        out += [f"- set by {d['source']} {_loc(d['file'], d['line'])}{' -> ' + d['ref'] if d.get('ref') else ''}" for d in e["defined_in"]]
        if e["flags"]:
            out.append("- flags: " + ", ".join(e["flags"]))
        return "\n".join(out)
    if data := dbmap.summary_md(model, k):  # a table only the code shows (MongoDB, Redis, a checkpointer's)
        return data
    return f"No infra item `{key}`.\n\n" + infra.summary_md(model)
