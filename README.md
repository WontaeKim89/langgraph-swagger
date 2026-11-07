# langgraph-swagger

langgraph-swagger reads a LangGraph project and writes one HTML file that shows every node, what it reads and writes in state, every LLM and tool call it makes (with the call chain that reaches it), the graphs it runs inside other nodes, and a coverage report of what the map could not see. It does not call an LLM.

`graph.get_graph().draw_mermaid()` gives you the skeleton. It does not show state I/O, model or tool calls, sub-graphs that are invoked from inside a node, or where a `Command(goto=...)` really goes. In a real agent that is most of the picture.

## Quickstart

`build` imports your graph, so run it with your project's interpreter. The package has no dependencies of its own.

```bash
pip install langgraph-swagger                      # into the project's venv
langgraph-swagger build my_agent.graph:create_graph --root .
open .langgraph-swagger/index.html
```

`target` is `module:attr`, where `attr` is a compiled graph, a `StateGraph`, or a zero-argument function that returns one. The map goes to `<root>/.langgraph-swagger/` (`model.json`, `index.html`, `build.json`), which ignores itself in git.

Useful `build` flags:

| Flag | What it does |
|---|---|
| `--import my_app.api` | Also import your API routers, so HTTP routes are mapped to the graph input |
| `--exclude tests --exclude scripts` | Leave paths out of the coverage sweep |
| `--dir PATH` | Write the map somewhere else |
| `--out map.html` / `--json map.json` | Extra copies of the page or the model |
| `--mermaid-js ./mermaid.min.js` | Inline Mermaid for fully offline viewing (default loads it from a CDN) |
| `--quiet-target-logs` | Silence your app's logging while it imports |
| `--no-chdir` | Do not `chdir` into `--root` before importing (default does, so `.env` files load) |

Try it on the bundled example:

```bash
uv sync
uv run langgraph-swagger build demo_agent.graph:create_graph --root examples --import demo_agent.api
uv run langgraph-swagger serve --dir examples/.langgraph-swagger --open
```

## Commands

| Command | What it does |
|---|---|
| `build <module:attr>` | Analyze the graph and write the map |
| `show [summary\|graphs\|llm\|audit\|all\|<ref>\|<name>]` | Print part of the map as markdown |
| `find <text>` | Search nodes, state fields, tools and calls |
| `serve [--open]` | Host the page on 127.0.0.1 with Ask Claude and Re-analyze |
| `inbox [--peek\|--all\|--hook]` | Read what the page sent |
| `install-claude [--hook] [--dir]` | Put the Claude Code skill (and hook) into a project |

Every item on the page has a ref, and `show` takes the same refs:

```
lgs://graph/main
lgs://node/main#supervisor
lgs://field/MainState.final_answer
lgs://tool/get_quote
lgs://audit/unresolved
```

## Use it from Claude Code

The page and `show` read the same `model.json`, and `show` prints the same facts the node panel shows (state reads and writes with file:line, calls with model, schema, bound tools and call chain, branch conditions). An agent reading `show` understands the graph as well as the person looking at the page.

```bash
langgraph-swagger install-claude --hook     # .claude/skills/langgraph-swagger + UserPromptSubmit hook
langgraph-swagger serve --open
```

On the page, "Ask Claude" on a node, field, tool or graph opens a box with the exact context Claude will get. Sending appends it to `.langgraph-swagger/inbox.jsonl`. On your next prompt in Claude Code the hook adds it as context, so "look at the thing I just sent" is enough. Without the hook, `langgraph-swagger inbox` prints it. Without `serve` (opening `index.html` directly), the button copies the ref and the `show` command instead.

After Claude changes code, the page's Re-analyze button (or the command in `build.json`) rebuilds the map, and open pages show a reload banner.

`serve` binds to localhost only and refuses posts from other origins. The hook only reads a local file; it does not call any model.

## Keyboard

| Keys | Action |
|---|---|
| `⌘B` / `Ctrl+B` | Toggle the graph list (left) |
| `⌥⌘B` / `Ctrl+Alt+B` | Toggle the node panel (right) |
| `⌘\` / `Ctrl+\` | Hide or show both, so the map takes the whole width |
| `/` | Search |
| `Esc` | Close search or the Ask box |

## What the page shows

- Map: the flow per graph. Node badges count LLM, embedding, tool, HTTP, interrupt and graph calls. Conditional edges carry the branch key, `Command(goto)` edges are drawn thick, and graphs invoked from inside a node hang off it as dashed boxes you can open. Long lists end in a `+N` chip that expands in place, and tool descriptions expand to the full text on click.
- Node panel: reads, writes, in-place mutations, every call with model name, `with_structured_output` schema, bound tools and referenced prompts, the call chain down to the line, and outgoing routes with the `if` conditions that lead to each one.
- State: every field with type, reducer, default, which nodes read it and which write it.
- Tools: arguments, the backend endpoint each tool reaches, and which nodes bind or call it.
- LLM calls: every model and embedding call site in one table.
- Entry points: HTTP routes, the graph call they make and the state fields they set.
- Coverage: what is missing from the map (see below).

## How it works

1. The target is imported. A recorder on `StateGraph.__init__` remembers where every builder is created. Nothing else in your code is patched.
2. The compiled graph gives nodes, edges, branches and the state schema. Node callables are unwrapped (bound methods, `functools.partial`, `RunnableCallable`, `RunnableBinding`, decorators) to the real function, so subclass overrides resolve correctly.
3. Each node function is walked as an AST with abstract values: "this is the state", "this is a chat model bound to these tools", "this is the string `/api/quote`". Names are looked up against the live function (locals, closure cells, globals, function-local imports), and calls into project code are followed with memoisation.
4. Patterns this covers: LLM wrappers that hold a chat model, LCEL pipes, `bind_tools` / `with_structured_output` chains, dict registries of executors, closures and `RunnableLambda` wrappers around sub-graphs, lazy module singletons (`_x = None`, built later under `global _x`), instances of classes never seen alive (constructor arguments flow into `self.attr`), callbacks handed to `asyncio.to_thread` / `run_in_executor`, `httpx` / `requests` clients with `base_url`, raw OpenAI / Anthropic SDK clients, `interrupt()`, `Command`, `Send`.
5. An independent sweep then reads every source file and compares.

## Coverage report

The map is only useful if it says what it missed. The Coverage tab lists:

- Call sites: every `.invoke / .ainvoke / .stream / .batch / ...create(...)` in the source, and whether the analysis reached it from the graph. Unreached model-like calls are marked first.
- Graph definitions: every `StateGraph(...)` and whether it was mapped, built at runtime but not linked, or never imported.
- Unresolved: calls the analyzer saw but could not classify, and state passed into code it could not follow.
- Unreachable nodes: nodes with no edge, branch or `Command(goto)` leading to them.
- State fields: unused, read but never written, written but never read, or accessed but not declared.
- Unused tools, route files that were not imported, and call chains cut by `--max-depth`.

## Limits

- It is static analysis over live objects. Code paths chosen purely by runtime data (a tool name from a database, `getattr(obj, name)` with a computed name) show up as dispatch over the known candidates or as unresolved, not as a single answer.
- A branch that returns a value read from state is shown as "any mapped destination, decided by `state.<field>`".
- Target code is imported, so module-level side effects in your project run once.

## Repository layout

```
src/langgraph_swagger/
  analyzer.py   abstract interpretation of functions
  model.py      graphs, nodes, edges, schemas, tools, entry points
  audit.py      independent source sweep and coverage checks
  render.py     HTML output
  template.html the page
  views.py      markdown views behind `show` / `find` / Ask Claude
  bridge.py     `serve`, inbox and the Claude Code hook payload
  cli.py        commands
  claude_skill.md  skill installed by `install-claude`
examples/demo_agent/  a small agent that uses every pattern above
```

## License

MIT
