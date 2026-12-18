"""Drive `lgs mcp` (standalone) over stdio the way an MCP client does, and check the answers.

    python mcp_stdio.py <project folder> <mode> -- <server command ...>

mode: ``import`` (the project's own .venv imports the graph), ``static`` (no environment:
static analysis), ``nograph`` (a folder without a LangGraph graph: a clear error, no crash).
Also checks that nothing was written outside ``.langgraph-swagger/`` (git status).
Prints one JSON line per check; exits 1 on the first failure.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time


def main() -> int:
    i = sys.argv.index("--")
    project, mode, cmd = sys.argv[1], sys.argv[2], sys.argv[i + 1 :]
    before = git_status(project)
    # a client's environment: no VIRTUAL_ENV left by `uv run` (it would pick the Python to build with)
    env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
    p = subprocess.Popen(cmd, cwd=project, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True, encoding="utf-8", env=env)  # fmt: skip
    n = 0

    def rpc(method: str, params: dict | None = None) -> dict:
        nonlocal n
        n += 1
        p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": n, "method": method, "params": params or {}}) + "\n")
        p.stdin.flush()
        line = p.stdout.readline()
        if not line:
            raise SystemExit(f"server closed stdout; stderr:\n{p.stderr.read()}")
        msg = json.loads(line)
        assert msg["id"] == n, msg
        return msg["result"]

    def call(tool: str, **args) -> tuple[str, bool]:
        t0 = time.time()
        r = rpc("tools/call", {"name": tool, "arguments": args})
        text = r["content"][0]["text"]
        print(json.dumps({"tool": tool, "args": args, "error": r["isError"], "seconds": round(time.time() - t0, 1),
                          "head": text[:160]}, ensure_ascii=False))  # fmt: skip
        return text, r["isError"]

    init = rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "e2e", "version": "1"}})
    assert init["serverInfo"]["name"] == "langgraph-swagger" and init["instructions"], init
    p.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
    names = {t["name"] for t in rpc("tools/list")["tools"]}
    print(json.dumps({"tools": sorted(names)}))
    assert {"overview", "get_graph", "get_node", "compare_versions", "rebuild_map"} <= names, names
    assert not names & {"highlight", "focus", "open_view", "show_code"}, "screen tools without an app"

    text, bad = call("overview")
    if mode == "nograph":
        assert bad and "No LangGraph graph found" in text, text
        text, bad = call("get_node", name="x")
        assert bad and "No LangGraph graph found" in text, text
    else:
        assert not bad and "## Graphs" in text, text
        assert ("static analysis only" in text) == (mode == "static"), text
        graph = text.split("lgs://graph/")[1].split(" ")[0].strip("|")
        g, bad = call("get_graph", graph=graph)
        assert not bad, g
        node = re.search(r"^- \*\*(\w+)\*\*", g, re.M).group(1)
        for name, args in [("get_node", {"name": node}), ("search", {"text": node[:4]}), ("list_llm_calls", {}),
                           ("list_entry_points", {}), ("get_inspection", {}), ("get_refactor", {}),
                           ("list_versions", {"all_commits": True})]:  # fmt: skip
            t, bad = call(name, **args)
            assert not bad, (name, t)
        t, bad = call("read_source", file=".env", start=1, end=5)
        assert bad, "a .env file must never be read"
        t, bad = call("compare_versions", base="HEAD~1")
        assert not bad and "## Map difference" in t, t
        t, bad = call("compare_versions", base="--output=/tmp/x")
        assert bad, "an option must not pass for a ref"
        t, bad = call("rebuild_map")
        assert not bad and "Map drawn again" in t, t
    p.stdin.close()
    p.wait(timeout=30)
    after = git_status(project)
    outside = [x for x in after - before if ".langgraph-swagger" not in x]
    print(json.dumps({"written_outside": outside}))
    assert not outside, outside
    print(json.dumps({"ok": True, "mode": mode}))
    return 0


def git_status(project: str) -> set[str]:
    out = subprocess.run(["git", "-C", project, "status", "--porcelain", "--ignored", "-uall"],
                         capture_output=True, text=True, encoding="utf-8").stdout  # fmt: skip
    return set(out.splitlines())


if __name__ == "__main__":
    raise SystemExit(main())
