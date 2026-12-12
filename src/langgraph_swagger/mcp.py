"""``lgs mcp``: the read-only tools the in-app chat's Claude engine may call (MCP over stdio).

    lgs mcp --root <code root> [--app <url> --token <t> --repo <path> --settings <file>]

Query tools read the built map (``.langgraph-swagger/model.json``) and, when the repo
allows it, a few lines of source. Screen tools (highlight, focus, open_view, show_code)
check their arguments against the map and hand them to the running app, which shows
them next to the answer. Nothing here writes a file or runs a command.

One JSON-RPC message per line on stdin/stdout (the MCP stdio transport).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from collections import deque

from langgraph_swagger import codeview, views
from langgraph_swagger.cli import STATE_DIR

MAX_LINES = 200
VIEWS = ("map", "state", "tools", "llm", "entry", "audit", "hitl", "http")

_S = {"type": "string"}
_TOOLS = [
    ("get_node", "A node's file:line, docstring, state reads/writes, model/tool/HTTP calls and routes out.",
     {"name": _S, "graph": {**_S, "description": "graph name, when the node name is not unique"}}, ["name"]),
    ("find_path", "Shortest route between two nodes of one graph, with each edge's kind and condition.",
     {"from": _S, "to": _S, "graph": _S}, ["from", "to"]),
    ("who_uses_tool", "Which nodes bind or call a tool, and its endpoints.", {"name": _S}, ["name"]),
    ("state_field_usage", "Which nodes read or write a state field (`field` or `Schema.field`).",
     {"field": _S}, ["field"]),
    ("search", "Find nodes, state fields and tools whose name (or reads/writes/calls) contain text.",
     {"text": _S}, ["text"]),
    ("read_source", f"Lines start..end (1-based, at most {MAX_LINES}) of a file in the repo. "
     "Refused when source reading is off for this repo.",
     {"file": _S, "start": {"type": "integer"}, "end": {"type": "integer"}}, ["file", "start", "end"]),
    ("highlight", "Paint nodes and edges on the user's map (cleared by the user). Edges as 'a->b'.",
     {"nodes": {"type": "array", "items": _S}, "edges": {"type": "array", "items": _S}, "graph": _S},
     ["nodes"]),
    ("focus", "Move the user's map to a node and open its panel.", {"node": _S, "graph": _S}, ["node"]),
    ("open_view", f"Suggest opening another view ({', '.join(VIEWS)}) with a filter; the user clicks it.",
     {"view": _S, "filter": _S}, ["view"]),
    ("show_code", "Offer to open the code viewer at file:line.", {"file": _S, "line": {"type": "integer"}},
     ["file"]),
]  # fmt: skip
TOOLS = [
    {"name": n, "description": d, "inputSchema": {"type": "object", "properties": p, "required": r}}
    for n, d, p, r in _TOOLS
]
SCREEN = {"highlight", "focus", "open_view", "show_code"}


class Tools:
    def __init__(self, root: str, settings: str | None, app: str | None, token: str, repo: str):
        self.root, self.settings, self.app, self.token, self.repo = root, settings, app, token, repo
        self._model: dict | None = None
        self._mtime = 0.0

    @property
    def model(self) -> dict:
        p = os.path.join(self.root, STATE_DIR, "model.json")
        m = os.path.getmtime(p)
        if self._model is None or m != self._mtime:  # the map was rebuilt mid-conversation
            with open(p, encoding="utf-8") as fh:
                self._model, self._mtime = json.load(fh), m
        return self._model

    def source_ok(self) -> bool:
        if not self.settings:
            return True
        try:
            with open(self.settings, encoding="utf-8") as fh:
                return bool(json.load(fh).get("source"))
        except (OSError, ValueError):
            return False  # unknown: do not send code

    def _graphs_with(self, *names: str, graph: str | None = None) -> list[dict]:
        gs = [views.find_graph(self.model, graph)] if graph else self.model["graphs"]
        names = tuple(x for x in names if x not in ("__start__", "__end__"))
        return [g for g in gs if g and all(any(n["name"] == x for n in g["nodes"]) for x in names)]

    # ---- query
    def get_node(self, name: str, graph: str | None = None) -> str:
        hit = views.find_node(self.model, graph, name)
        if not hit:
            raise ValueError(f"No node `{name}`.\n\n" + views.find_md(self.model, name))
        return views.node_md(self.model, *hit)

    def find_path(self, start: str, end: str, graph: str | None = None) -> str:
        start = "__start__" if start.upper() in ("START", "__START__") else start
        end = "__end__" if end.upper() in ("END", "__END__") else end
        for g in self._graphs_with(start, graph=graph):
            prev: dict[str, dict | None] = {start: None}
            q = deque([start])
            while q:
                x = q.popleft()
                if x == end:
                    break
                for e in g["edges"]:
                    if e["source"] == x and e["target"] not in prev:
                        prev[e["target"]] = e
                        q.append(e["target"])
            if end not in prev:
                continue
            hops, x = [], end
            while prev[x]:
                hops.append(prev[x])
                x = prev[x]["source"]
            lines = [
                f"# Path in graph `{views.display_name(g)}`: {start} -> {end} ({len(hops)} hops)"
            ]
            for e in reversed(hops):
                lines.append(f"- {e['source']} " + views._edge_line(self.model, e).lstrip("- "))
            return "\n".join(lines)
        raise ValueError(f"No path from `{start}` to `{end}` inside one graph.")

    def who_uses_tool(self, name: str) -> str:
        return views.tool_md(self.model, name)

    def state_field_usage(self, field: str) -> str:
        return views.field_md(self.model, field)

    def search(self, text: str) -> str:
        return views.find_md(self.model, text)

    def read_source(self, file: str, start: int, end: int) -> str:
        if not self.source_ok():
            raise PermissionError(
                "Source reading is off for this repo. Answer from the map tools only, and say so."
            )
        p = codeview.safe(self.root, file[2:] if file.startswith("./") else file)
        if not p or not p.is_file():
            raise ValueError(f"`{file}` is not a file inside the repo.")
        start = max(1, int(start))
        end = min(int(end), start + MAX_LINES - 1)
        with open(p, encoding="utf-8", errors="replace") as fh:
            lines = fh.read().splitlines()
        body = "\n".join(f"{i:>5}  {lines[i - 1]}" for i in range(start, min(end, len(lines)) + 1))
        return f"# {file}:{start}-{min(end, len(lines))} (of {len(lines)})\n{body}"

    # ---- screen
    def _send(self, action: dict) -> str:
        if not self.app:
            return "The app is not connected; nothing was shown."
        req = urllib.request.Request(
            self.app.rstrip("/") + "/api/chat/screen",
            data=json.dumps({"path": self.repo, "token": self.token, "action": action}).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=5) as r:
            j = json.load(r)
        if j.get("error"):
            raise RuntimeError(j["error"])
        return "Shown to the user."

    def highlight(self, nodes: list, edges: list | None = None, graph: str | None = None) -> str:
        nodes = [str(n) for n in nodes or []][:60]
        pairs = []
        for e in edges or []:
            a, sep, b = str(e).partition("->")
            if sep:
                pairs.append([a.strip(), b.strip()])
        names = (set(nodes) | {x for p in pairs for x in p}) - {"__start__", "__end__"}
        gs = self._graphs_with(*names, graph=graph) if names else []
        if not gs:
            unknown = [x for x in names if not views.find_node(self.model, graph, x)]
            raise ValueError(
                f"Not all in one graph, or unknown: {', '.join(sorted(unknown)) or names}"
            )
        g = gs[0]
        self._send({"kind": "highlight", "graph": g["id"], "nodes": nodes, "edges": pairs})
        return (
            f"Highlighted {len(nodes)} nodes and {len(pairs)} edges in `{views.display_name(g)}`."
        )

    def focus(self, node: str, graph: str | None = None) -> str:
        hit = views.find_node(self.model, graph, node)
        if not hit:
            raise ValueError(f"No node `{node}`.")
        return self._send({"kind": "focus", "graph": hit[0]["id"], "node": node})

    def open_view(self, view: str, filter: str | None = None) -> str:
        if view not in VIEWS:
            raise ValueError(f"view must be one of {', '.join(VIEWS)}")
        self._send({"kind": "open_view", "view": view, "filter": filter or ""})
        return "Offered to the user as a button (the view does not switch by itself)."

    def show_code(self, file: str, line: int | None = None) -> str:
        if not codeview.safe(self.root, file):
            raise ValueError(f"`{file}` is not inside the repo.")
        self._send({"kind": "show_code", "file": file, "line": int(line or 1)})
        return "Offered to the user as a file:line link."

    def call(self, name: str, args: dict) -> str:
        if name not in {t["name"] for t in TOOLS}:
            raise ValueError(f"unknown tool {name}")
        if name == "find_path":
            args = {
                "start": args.get("from", ""),
                "end": args.get("to", ""),
                "graph": args.get("graph"),
            }
        return getattr(self, name)(**args)


def serve(tools: Tools, inp=sys.stdin, out=sys.stdout) -> None:
    def reply(mid, result=None, error=None):
        msg = {"jsonrpc": "2.0", "id": mid}
        msg.update({"error": error} if error else {"result": result})
        out.write(json.dumps(msg, ensure_ascii=False) + "\n")
        out.flush()

    for line in inp:
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        mid, method, params = msg.get("id"), msg.get("method"), msg.get("params") or {}
        if mid is None:
            continue  # notifications (initialized, cancelled)
        if method == "initialize":
            reply(mid, {
                "protocolVersion": params.get("protocolVersion", "2024-11-05"),
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "lgs", "version": "1"},
            })  # fmt: skip
        elif method == "tools/list":
            reply(mid, {"tools": TOOLS})
        elif method == "tools/call":
            try:
                text, bad = tools.call(params.get("name", ""), params.get("arguments") or {}), False
            except Exception as e:  # the model reads the message and tries something else
                text, bad = str(e) or type(e).__name__, True
            reply(mid, {"content": [{"type": "text", "text": text}], "isError": bad})
        elif method == "ping":
            reply(mid, {})
        else:
            reply(mid, error={"code": -32601, "message": f"no method {method}"})


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="lgs mcp", description=__doc__.split("\n\n")[0])
    p.add_argument(
        "--root", required=True, help="the project's code root (holds .langgraph-swagger/)"
    )
    p.add_argument("--repo", default="", help="the app's id for the project (its recent-list path)")
    p.add_argument("--app", help="the running app's URL, for the screen tools")
    p.add_argument("--token", default=os.environ.get("LGS_CHAT_TOKEN", ""))
    p.add_argument("--settings", help="per-repo chat settings JSON (source reading on/off)")
    a = p.parse_args(argv)
    serve(Tools(a.root, a.settings, a.app, a.token, a.repo or a.root))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
