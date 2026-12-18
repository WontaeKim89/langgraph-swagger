---
description: Answer questions about the LangGraph agent in this repository from its map (graphs, nodes, edges, state fields, LLM / tool / HTTP calls, sub-agents, entry points, version changes, inspection findings) with the langgraph-swagger MCP tools. Use when the user asks how a request flows through the graph, which node reads or writes a state field, where a tool or model is called, what changed between two versions, or before editing a node.
---

# LangGraph map (langgraph-swagger)

The `langgraph-swagger` MCP server maps the agent by static analysis (the project's
own Python imports the graph with network blocked, or source text alone when that
fails). The graph is never run and no LLM is called. The map lives in
`.langgraph-swagger/` and is redrawn by itself when `.py` or infra files change.

1. `overview` first: graphs and sub-graphs, totals, HTTP routes, coverage, and whether
   the map is static-only (then LLM / tool call tracing may be partial: say so).
2. Drill down: `get_graph` (flow and conditions), `get_node` (file:line, reads,
   writes, calls, routes), `state_field_usage`, `who_uses_tool`, `find_path`,
   `search`, `list_llm_calls`, `list_entry_points`, `get_infra`.
3. Code: `read_source` gives at most 200 lines; secret files (.env, keys) are refused
   and literal secrets are masked. Do not try to work around that.
4. History: `list_versions`, then `compare_versions` with two refs for nodes, routes,
   calls and state reads/writes that changed.
5. Quality: `get_refactor` (dead code / fixes with evidence; `gaps: true` for what the
   map could not draw), `get_inspection` (self-check findings with CWE / standard tags;
   not an official audit).

Cite `file:line` from the tool answers. When a tool says no graph was found, tell the
user to open Claude Code in the agent's repository (or pass `--target module:attr`).
