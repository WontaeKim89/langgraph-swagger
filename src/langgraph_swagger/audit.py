"""Coverage audit: say out loud what the map does *not* show.

A diagram that silently drops things is worse than none. Every check here
compares the analyzed model against an independent, dumb sweep of the source.
"""

from __future__ import annotations

import ast
import os
import re
import sys
from typing import Any

from langgraph_swagger.analyzer import INVOKE_RE

SKIP_DIRS = {
    ".venv",
    "venv",
    "site-packages",
    "node_modules",
    ".git",
    "__pycache__",
    ".tox",
    ".mypy_cache",
    ".ruff_cache",
    ".pytest_cache",
    "build",
    "dist",
    ".claude",
}
LLMISH = re.compile(r"llm|model|chat|chain|structured|openai|client|planner|judge", re.I)


def iter_source_files(root: str, exclude: tuple[str, ...] = ()) -> list[str]:
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = os.path.relpath(dirpath, root).replace(os.sep, "/")
        dirnames[:] = [
            d
            for d in dirnames
            if d not in SKIP_DIRS
            and not d.startswith(".")
            and not any(_match(os.path.join(rel_dir, d), p) for p in exclude)
        ]
        for name in filenames:
            # test files are not the agent: leave them out of the sweep by default
            if name.startswith("test_") or name.endswith("_test.py") or name == "conftest.py":
                continue
            if name.endswith(".py"):
                path = os.path.join(dirpath, name)
                if not any(_match(os.path.relpath(path, root).replace(os.sep, "/"), p) for p in exclude):
                    out.append(path)
    return sorted(out)


def _match(rel: str, pattern: str) -> bool:
    rel = rel.replace(os.sep, "/").lstrip("./")
    pattern = pattern.strip("/")
    return rel == pattern or rel.startswith(pattern + "/")


def _enclosing(tree: ast.AST) -> dict[int, str]:
    """line -> qualified name of the innermost function containing it."""
    spans: list[tuple[int, int, str]] = []

    def visit(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                name = f"{prefix}{child.name}"
                if not isinstance(child, ast.ClassDef):
                    spans.append((child.lineno, child.end_lineno or child.lineno, name))
                visit(child, name + ".")
            else:
                visit(child, prefix)

    visit(tree, "")
    lookup: dict[int, str] = {}
    for start, end, name in sorted(spans, key=lambda s: s[1] - s[0], reverse=True):
        for line in range(start, end + 1):
            lookup[line] = name
    return lookup


def audit(builder: Any, model: dict) -> dict:
    an = builder.an
    root = an.root
    exclude = tuple(getattr(builder, "exclude", ()) or ())
    files = iter_source_files(root, exclude)
    imported = {
        os.path.realpath(getattr(m, "__file__", "") or "")
        for m in list(sys.modules.values())
        if getattr(m, "__file__", None)
    }

    invoke_sites: list[dict] = []
    graph_sites: list[dict] = []
    tool_defs: list[dict] = []
    route_files: list[dict] = []
    for path in files:
        tree = an.module_ast(path)
        if tree is None:
            continue
        real = os.path.realpath(path)
        enclosing = None
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    for dec in node.decorator_list:
                        d = dec.func if isinstance(dec, ast.Call) else dec
                        if (
                            isinstance(d, ast.Attribute)
                            and d.attr
                            in ("get", "post", "put", "patch", "delete", "websocket", "api_route")
                            and real not in imported
                            and not any(r["file"] == an.rel(path) for r in route_files)
                        ):
                            route_files.append(
                                {
                                    "file": an.rel(path),
                                    "line": node.lineno,
                                    "hint": "not imported: pass --import <module>",
                                }
                            )
                        if (isinstance(d, ast.Name) and d.id == "tool") or (
                            isinstance(d, ast.Attribute) and d.attr == "tool"
                        ):
                            tool_defs.append(
                                {"file": an.rel(path), "line": node.lineno, "name": node.name}
                            )
                continue
            func = node.func
            if isinstance(func, ast.Attribute) and (
                INVOKE_RE.match(func.attr)
                or (
                    func.attr == "create"
                    and re.search(r"embedd|completions|messages|responses", ast.unparse(func))
                )
            ):
                if enclosing is None:
                    enclosing = _enclosing(tree)
                receiver = ast.unparse(func.value)
                invoke_sites.append(
                    {
                        "file": an.rel(path),
                        "line": node.lineno,
                        "call": receiver[-60:] + "." + func.attr,
                        "function": enclosing.get(node.lineno, "<module>"),
                        "reached": (real, node.lineno) in an.visited_sites,
                        "imported": real in imported,
                        "llm_like": bool(LLMISH.search(receiver)) or func.attr.endswith("_text"),
                    }
                )
            elif (isinstance(func, ast.Name) and func.id == "StateGraph") or (
                isinstance(func, ast.Attribute) and func.attr == "StateGraph"
            ):
                graph_sites.append(
                    {"file": an.rel(path), "line": node.lineno, "imported": real in imported}
                )

    # --- StateGraph construction sites vs graphs we mapped
    mapped_sites = {
        (g["built_at"]["file"], g["built_at"]["line"]) for g in model["graphs"] if g.get("built_at")
    }
    from langgraph_swagger.model import _BUILDERS

    runtime_sites = set()
    for ref in _BUILDERS:
        b = ref()
        site = getattr(b, "_lgs_site", None) if b is not None else None
        if site:
            runtime_sites.add((an.rel(site[0]), site[1]))
    for gs in graph_sites:
        key = (gs["file"], gs["line"])
        gs["mapped"] = key in mapped_sites
        gs["constructed_at_runtime"] = key in runtime_sites
        gs["status"] = (
            "mapped"
            if gs["mapped"]
            else "built but not linked"
            if gs["constructed_at_runtime"]
            else "module imported, builder never ran"
            if gs["imported"]
            else "never imported"
        )

    # --- tools: defined vs used
    tool_names_used = {t["name"] for t in model["tools"] if t["bound_by"] or t["called_by"]}
    tools_unused = [t for t in model["tools"] if not (t["bound_by"] or t["called_by"])]
    tool_defs_unknown = [
        d for d in tool_defs if d["name"] not in {t["name"] for t in model["tools"]}
    ]

    # --- state fields usage
    field_usage: dict[str, dict] = {}
    for g in model["graphs"]:
        sid = g.get("state_schema")
        if not sid:
            continue
        for n in g["nodes"]:
            usage = field_usage.setdefault(sid, {})
            for f in n.get("reads", []):
                usage.setdefault(f, {"r": set(), "w": set()})["r"].add(f"{g['id']} › {n['name']}")
            for f in n.get("writes", []) + n.get("mutations", []):
                usage.setdefault(f, {"r": set(), "w": set()})["w"].add(f"{g['id']} › {n['name']}")
            for e in g["edges"]:
                for f in (e.get("branch") or {}).get("reads", []):
                    usage.setdefault(f, {"r": set(), "w": set()})["r"].add(
                        f"{g['id']} › branch:{e['source']}"
                    )
    api_inputs = {f for ep in model["entrypoints"] for f in ep.get("state_inputs", [])}
    fields_report = []
    for sid, schema in model["schemas"].items():
        usage = field_usage.get(sid)
        if usage is None:
            continue
        wildcard = "*all*" in usage
        for f in schema["fields"]:
            u = usage.get(f["name"], {"r": set(), "w": set()})
            f["readers"] = sorted(u["r"])
            f["writers"] = sorted(u["w"])
            f["api_input"] = f["name"] in api_inputs
            if not u["r"] and not u["w"]:
                status = "unused" if not f["api_input"] else "input only"
            elif not u["w"]:
                status = "read, never written by a node" + (
                    " (API input)" if f["api_input"] else ""
                )
            elif not u["r"]:
                status = "written, never read by a node"
            else:
                status = "ok"
            if wildcard and status != "ok":
                status += " (a node reads the whole state)"
            f["status"] = status
            if status != "ok":
                fields_report.append(
                    {"schema": schema["name"], "field": f["name"], "status": status}
                )
        unknown = sorted(
            k
            for k in usage
            if k not in {f["name"] for f in schema["fields"]} and not k.startswith("*")
        )
        for k in unknown:
            fields_report.append(
                {
                    "schema": schema["name"],
                    "field": k,
                    "status": "accessed but not declared in schema",
                }
            )

    # --- per-node gaps
    unresolved, partial_writes = [], []
    for g in model["graphs"]:
        for n in g["nodes"]:
            for u in n.get("unresolved", []):
                unresolved.append({"graph": g["id"], "node": n["name"], **u})
            if n.get("writes_partial"):
                partial_writes.append({"graph": g["id"], "node": n["name"]})
        for e in g["edges"]:
            if e.get("target") == "?":
                unresolved.append(
                    {
                        "graph": g["id"],
                        "node": e["source"],
                        "file": None,
                        "line": None,
                        "what": "branch return value not resolvable",
                        "reason": "dynamic route",
                    }
                )

    # --- nodes no path from START reaches (static edges + Command(goto) + declared ends)
    unreachable_nodes = []
    for g in model["graphs"]:
        adj: dict[str, set] = {}
        for e in g["edges"]:
            adj.setdefault(e["source"], set()).add(e["target"])
        seen, stack = set(), ["__start__"]
        while stack:
            cur = stack.pop()
            if cur in seen:
                continue
            seen.add(cur)
            stack.extend(adj.get(cur, ()))
        for n in g["nodes"]:
            if n["name"] not in seen:
                unreachable_nodes.append(
                    {
                        "graph": g["id"],
                        "node": n["name"],
                        "hint": "no edge, branch or Command(goto) reaches it",
                    }
                )

    unreached = [s for s in invoke_sites if not s["reached"]]
    summary = {
        "invoke_sites_total": len(invoke_sites),
        "invoke_sites_reached": len(invoke_sites) - len(unreached),
        "invoke_sites_unreached": len(unreached),
        "unreached_llm_like": sum(1 for s in unreached if s["llm_like"]),
        "graphs_mapped": len(model["graphs"]),
        "statgraph_sites": len(graph_sites),
        "statgraph_sites_unmapped": sum(1 for g in graph_sites if not g["mapped"]),
        "tools_unused": len(tools_unused),
        "fields_flagged": len(fields_report),
        "unresolved": len(unresolved),
        "partial_writes": len(partial_writes),
        "unreachable_nodes": len(unreachable_nodes),
        "truncated": len(an.truncated),
        "files_scanned": len(files),
        "route_files_not_imported": len(route_files),
    }
    return {
        "summary": summary,
        "invoke_sites": sorted(
            invoke_sites, key=lambda s: (s["reached"], not s["llm_like"], s["file"], s["line"])
        ),
        "graph_sites": graph_sites,
        "tools_unused": [{"name": t["name"], "defined_as": t["defined_as"]} for t in tools_unused],
        "tool_defs_not_loaded": tool_defs_unknown,
        "route_files_not_imported": route_files,
        "tools_used": sorted(tool_names_used),
        "fields": fields_report,
        "unresolved": unresolved,
        "partial_writes": partial_writes,
        "unreachable_nodes": unreachable_nodes,
        "truncated": an.truncated,
    }
