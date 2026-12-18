---
name: langgraph-swagger
description: Read the langgraph-swagger map of this LangGraph agent (nodes, state reads/writes, LLM and tool calls with call chains, sub-graphs, routes, coverage gaps) before answering questions about the agent's structure or changing a node, and answer questions the user sent from the map page. Use when the user mentions a node, state field, tool, route, sub-agent, "the map", "swagger", an lgs:// ref, or asks how a request flows through the graph.
---

# langgraph-swagger

The map is a static + runtime analysis of the project's LangGraph graph, saved in
`.langgraph-swagger/model.json`. The page the user looks at and the commands below
read the same file, so `show` gives you exactly what they see.

## Read the map

```bash
langgraph-swagger show                          # graphs, totals, coverage
langgraph-swagger show lgs://graph/main         # flow: every node, edge, branch condition
langgraph-swagger show lgs://node/main#<node>   # reads, writes, calls (file:line + call chain), routes
langgraph-swagger show lgs://field/<State>.<field>
langgraph-swagger show lgs://tool/<tool>        # full description, args, endpoint, who binds/calls it
langgraph-swagger show llm                      # every model call site
langgraph-swagger show gaps                     # what the map could not draw, and why
langgraph-swagger show refactor                 # dead code / fixes proved from the code, with evidence
langgraph-swagger show audit                    # raw coverage sweep
langgraph-swagger find <text>                   # search
langgraph-swagger show all > /tmp/map.md        # whole map in one file
```

If `langgraph-swagger` is not on PATH, use `python -m langgraph_swagger` with the
project's interpreter.

## Questions sent from the page

The user can press "Ask Claude" on a node, field or tool. Those arrive automatically
through the UserPromptSubmit hook (`additionalContext` starting with "The user sent ...
from the langgraph-swagger page"), or on demand with:

```bash
langgraph-swagger inbox          # new items, marks them read
langgraph-swagger inbox --all    # history
```

Each item has the ref, the question and the same markdown as `show <ref>`. Answer the
question about that exact item; open the file:line locations it lists before
claiming anything about code.

## After changing code

1. Rebuild the map with the arguments in `.langgraph-swagger/build.json`:
   `<python> -m langgraph_swagger build <argv...>` (the user can also press Re-analyze).
2. `langgraph-swagger show lgs://node/<graph>#<node>` again and confirm the node's
   reads, writes and calls changed the way you intended.
3. Check `langgraph-swagger show gaps`: the count should not go up. `show refactor`
   lists what your change left unused (unreachable nodes, unused tools or fields).

## Reading the output

- Reads/Writes are state fields. "returns the state object" means in-place edits are
  the writes. "partial" means some return paths were not resolvable.
- `reached via: a → b → c` is the call chain from the node function to the call.
- `Command(goto)` edges come from code, not from `add_edge`.
- Graphs of kind `hidden` are compiled graphs invoked inside a node (sub-agents);
  `orphan` ones were alive but not linked to any node.
- Coverage numbers are the honest limit of the map: unresolved items are places the
  analyzer saw but could not follow, so read those files yourself.
