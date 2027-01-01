<!-- mcp-name: io.github.WontaeKim89/langgraph-swagger -->
**English** | [한국어](https://github.com/WontaeKim89/langgraph-swagger/blob/main/README.ko.md)

# LangGraph Swagger

See your LangGraph agent the way the code actually wires it: every node, the state it reads and writes, and every LLM, tool and HTTP call inside it, each with its `file:line`. The map is drawn from your code without running the graph. If you want to see a real run, you can switch that on per project and ask your agent a question in the app.

![The Map of the demo travel agent: the merge it was drawn from, counts per call kind, the flow on the left and its sub-agents on the right](https://raw.githubusercontent.com/WontaeKim89/langgraph-swagger/main/assets/readme-map.webp)

## Why

- **The graph as it really is.** `draw_mermaid()` gives you boxes and arrows. This adds what each node reads and writes in the state, the calls it makes (down to the line, through helper functions), where `Command(goto=...)` really goes, the conditions on each branch, and the sub-graphs a node invokes from its own code.
- **Drawing the map runs nothing and sends nothing.** No agent run, no API key, no server. (The app's [Run](#run-a-question-optional-off-by-default) does run your agent. It is off until you switch it on for a project.) The build imports your module in a sandboxed process with the network blocked and fake values for missing SDK keys, then reads the graph objects and the source.
- **Works on a real repo in seconds.** Open a folder or paste a GitHub address. In the app the map redraws when you save a `.py` file, and a remote branch picks up new merges by itself (checked every 5 minutes).

Tracing (LangSmith, Langfuse) shows what one request did. This shows everything the code can do, including paths no request has taken yet.

## Quick start

| | macOS | Windows | Linux |
|---|---|---|---|
| You get | app window + `lgs` | `lgs`, screens in the browser | `lgs`, screens in the browser |
| Needs | macOS 12 or later, Apple silicon or Intel | [uv](https://docs.astral.sh/uv/) and [git](https://git-scm.com/downloads) | uv and git |
| Installed for you | uv, Python | Python | Python |

**macOS**: one line in Terminal puts `LangGraph Swagger.app` in `~/Applications` and installs `lgs`.

```bash
curl -fsSL https://raw.githubusercontent.com/WontaeKim89/langgraph-swagger/main/install.sh | sh
```

Without a terminal: download `LangGraph-Swagger-macOS.zip` from [Releases](https://github.com/WontaeKim89/langgraph-swagger/releases/latest). The app is not signed with an Apple Developer ID, so macOS asks you to allow it once (see [GUIDE](https://github.com/WontaeKim89/langgraph-swagger/blob/main/GUIDE.md#download-the-app-macos)).

**Windows** (PowerShell). The first line installs uv; skip it if you have it, and open a new terminal after it:

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
uv tool install git+https://github.com/WontaeKim89/langgraph-swagger@v1
lgs app
```

**Linux**, or the `lgs` command alone on a Mac. The same, with uv's own installer first:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
uv tool install git+https://github.com/WontaeKim89/langgraph-swagger@v1
lgs app
```

`v1` always points at the latest release. With pipx instead of uv: `pipx install git+https://github.com/WontaeKim89/langgraph-swagger@v1` (the button that installs a project's environment still needs uv).

**Update.** macOS: the **업데이트** (update) button at the bottom of the app's sidebar, or the install line again. Elsewhere: `uv tool install --upgrade git+https://github.com/WontaeKim89/langgraph-swagger@v1` (also for an install made from a wheel), or `pipx install --force git+https://github.com/WontaeKim89/langgraph-swagger@v1`. A failed update keeps the version you have; recent projects and settings stay. Click the version in the sidebar to see what each release changed ([CHANGELOG.md](CHANGELOG.md)).

**Uninstall.** Quit the app, then:

```bash
uv tool uninstall langgraph-swagger
rm -rf ~/Applications/LangGraph\ Swagger.app ~/Library/Application\ Support/langgraph-swagger ~/.cache/langgraph-swagger   # macOS
rm -rf ~/.local/share/langgraph-swagger ~/.cache/langgraph-swagger   # Linux
```

On Windows the folders are `%LOCALAPPDATA%\langgraph-swagger` and `%USERPROFILE%\.cache\langgraph-swagger`. Each project you opened keeps its map in `.langgraph-swagger/`, which you can delete too.

**If it does not work**

| You see | Do this |
|---|---|
| `lgs: command not found` / `'lgs' is not recognized` right after the install | Open a new terminal. Still missing (an install before v1.44.0, or the app from the zip): `~/.local/bin/uv tool update-shell`, then a new terminal |
| `uv: command not found` / `'uv' is not recognized` | Open a new terminal; if uv is not installed, run the first line above |
| `Git executable not found` | Install [git](https://git-scm.com/downloads) and open a new terminal, or install the wheels (see offline networks below). `install.sh` and the macOS app do not need git |
| macOS: "'LangGraph Swagger' Not Opened" (열지 않음) | System Settings → Privacy & Security → **Open Anyway**, once. The `curl` line above avoids it |
| `uv tool upgrade` says `Nothing to upgrade` (the command versions before v1.38.2 show) | `uv tool install --upgrade git+https://github.com/WontaeKim89/langgraph-swagger@v1` |
| `lgs: cannot listen on 127.0.0.1:<port>` | Another program uses that port: leave `--port` out, or give another |
| `lgs: cannot write the map to ...` / 이 폴더에 지도를 저장할 수 없습니다 | Allow writing to the project folder, or open a copy in a folder of yours |
| 정적 분석 모드 (static mode) in the bell | The map is drawn from source text because the project's Python environment is missing or does not import. Press **환경 설치** (needs uv), or install the project as its README says and press **다시 분석** |
| `invalid peer certificate: UnknownIssuer` | A company proxy: set `UV_SYSTEM_CERTS=1` (uv before 0.9: `UV_NATIVE_TLS=1`) and run the line again |

More: [GUIDE: Troubleshooting](https://github.com/WontaeKim89/langgraph-swagger/blob/main/GUIDE.md#troubleshooting).

**Company networks that reach github.com but not pypi.org:** set `UV_INDEX_URL` to your internal mirror (Nexus, Artifactory) first, for example `https://nexus.example.com/repository/pypi/simple`. The build tool and the dependencies (`truststore`, `sqlglot`, `jedi`, `parso`) come from there; lgs itself still comes from GitHub.

**Offline or air-gapped networks, or github.com blocked:** bring the five wheels from the latest release (`langgraph_swagger-<version>-py3-none-any.whl`, `truststore-*.whl`, `sqlglot-*.whl`, `jedi-*.whl` and `parso-*.whl`) and install with `uv tool install ./langgraph_swagger-<version>-py3-none-any.whl --offline --find-links .`. Steps and what works offline: [GUIDE](https://github.com/WontaeKim89/langgraph-swagger/blob/main/GUIDE.md#폐쇄망-반입-closed-networks-windows-linux-macos).

Then open a project:

- **A local folder:** `⌘O` in the app, drop the folder on the window, or `lgs app <path>`. If the project has no virtualenv, the app offers to create one with `uv`.
- **A remote repo:** **원격 레포 열기** (Open remote repo) takes `owner/repo`, an https or ssh address, then a branch. The app clones it into its own folder, never into yours.

Until the first project is opened, the home screen lists what each view replaces, drawn on the demo travel agent. Hover or focus a tile to play its short scene. Once a project is open, the same panel lists recent projects instead.

![Home on first launch: drop a folder or open a remote repo; tiles for Map, State, Trace replay, Inspection, Versions and Ask, each with the manual task it replaces](https://raw.githubusercontent.com/WontaeKim89/langgraph-swagger/main/assets/readme-home.webp)

Or stay in the terminal:

```bash
lgs                                   # find the graph in this folder, build the map, open it in the browser
lgs show lgs://node/main#supervisor   # one node as markdown: reads, writes, calls, routes
lgs find final_answer                 # search nodes, state fields, tools and calls
lgs show refactor                     # Refactoring candidates with their evidence
lgs inspect . --html report.html      # Inspection (self-check) report, no map needed
```

`show` and `find` print the same facts the page shows, so you can hand them to a coding agent such as Claude Code, Cursor or Codex.

Try it without your own agent: open `examples/demo_agent` (a fictional travel assistant that uses every supported pattern) or `examples/travel_infra`.

## Feature tour

The examples below are the demo travel agent in this repo. Most of the app's buttons and messages are in Korean; view names, the map and code are as shown.

### Map

The first screen. The graph top to bottom or left to right, with a legend that doubles as a filter (LLM, Decision, Tool, HTTP, HITL, Sub-agent). Click a node to see which of the state fields it receives it really uses and on which line, its Output, every Call with its model, bound tools and prompts, and the outgoing routes with the `if` conditions behind them. The line above the graph says which merged PR the map was drawn from. Zoom with the mouse wheel or a trackpad pinch, and fold the right panel to give the graph the full width.

- **Direction:** 자동 (auto) picks top-down for deep graphs and left-right for wide ones; 세로 / 가로 force one (`L` flips).
- **One search box** (`/`): state fields, schemas, nodes, tools, files (`⌘P`) and code (`⌘⇧F`; case, whole word, regex). A code result opens beside the list of all results.
- **Node panel**: the values the node really uses come first, each with its code line and why it counts (a decision, an LLM, tool or HTTP input). The full received state opens as a list in place of the graph.
- **Find a field**: a field shows where it is declared and every place that writes it, reads it or branches on it, with the nodes marked on the map and a button to each code line.
- **Big view** (크게 보기, `F`): the flow over the whole window, node details in a drawer, `/` to jump to a node by name.
- **Sub-agents** that a node invokes from code fold into one card; click to expand them in place or open one on the right.
- **Many sub-agents, schemas or agents**: a row keeps what fits and folds the rest into **+N ▾**, a list with search, recent picks and module groups (`↑` `↓` `Enter` `Esc`, `/` to search). 120 sub-agents still draw in about a second.

![The trip_planner node: 38 fields received, 15 really used, then Output and Call](https://raw.githubusercontent.com/WontaeKim89/langgraph-swagger/main/assets/readme-node-panel.webp)

![The search box: map items first, then code lines with their file, function and node](https://raw.githubusercontent.com/WontaeKim89/langgraph-swagger/main/assets/readme-search.webp)

![The route field: its declaration, the four places that write it and the two branch conditions, with the nodes marked on the map](https://raw.githubusercontent.com/WontaeKim89/langgraph-swagger/main/assets/readme-field-finder.webp)

![Left-right direction](https://raw.githubusercontent.com/WontaeKim89/langgraph-swagger/main/assets/readme-flow-lr.webp)

![Big view with the dispatch node's detail: what it reads, calls and returns, written like code](https://raw.githubusercontent.com/WontaeKim89/langgraph-swagger/main/assets/readme-big-view.webp)

### Code

The project's source, read only, as a sidebar view of the app (`⌘8`). A file tree with name search, tabs, line numbers, Python highlighting and find in file (`⌘F`); `⌘P` finds a file and `⌘⇧F` searches all the code. Each node's function line carries a chip that opens the node on the Map, and every **코드** button in the map (and every `file:line` the chat cites) lands here at that line. Links look like `#tab=code&file=<path>&line=<n>`. Secret files (`.env`, key files, `*.tfvars`) are never opened and key values in other files are masked.

`⌘`+click on a name (`Ctrl`+click on Windows and Linux) goes to its definition, as in VS Code: hold `⌘` for an underline and a preview, `F12` does the same, `⇧F12` or a click on the definition itself lists the places that use it, and `⌃-` / `⌃⇧-` or the arrows above the file go back and forward. Installed libraries open read only. When the code does not say where a name comes from, it says so instead of guessing.

![Code: graph.py with a node chip on each node's function line](https://raw.githubusercontent.com/WontaeKim89/langgraph-swagger/main/assets/readme-code.webp)

### Order of decisions

**판단 순서 N** in the node panel, in a node's right-click menu and on a function's first line in Code lists what the function decides, in the order it runs: conditions, regular expressions, decision models and LLM calls, each with where every outcome leads. A pattern is explained piece by piece, a threshold shows its number and its name, and a click on a result keeps only the decisions on the way to it. It is read from the code, without AI and without running anything. A call the code does not explain is listed as unknown at the top, and conditions left out of the steps are listed at the end.

![The decisions of the refund_topic node: an empty question, a pattern explained in pieces, then the decision model with its choices and threshold](https://raw.githubusercontent.com/WontaeKim89/langgraph-swagger/main/assets/readme-logic.webp)

### State

Every field of each state class with its type, default and reducer, the nodes that read it and the nodes that write it. Tags say which fields must be there at the start, which are only read, only written or not used, and which are **Never set**: read by nodes, filled by nothing, so always the default.

![State: MainState fields with readers, writers and status](https://raw.githubusercontent.com/WontaeKim89/langgraph-swagger/main/assets/readme-state.webp)

### Components

Everything the graphs call, one tab per kind: LLM, Embed, Decision, Tool, HTTP, HITL, Sub-agent. LLM rows show the prompt constants and the output (structured-output class, bound tools or text). Tool rows show the argument signature, the endpoint and the agents that use it. Open one to see who fills each argument: the model (**LLM**), your code (**Code**), or the model first and then your code (**LLM → Code**), with the line that does it. This also works when tools run through shared code, such as an executor method of a base class: it is read once per agent, with that agent's own settings. When the code cannot be followed to the end, the row says 확인 못 함 (not known).

![Tool arguments with their tags, defaults and who fills each one](https://raw.githubusercontent.com/WontaeKim89/langgraph-swagger/main/assets/value-tags.png)

![Components, LLM tab](https://raw.githubusercontent.com/WontaeKim89/langgraph-swagger/main/assets/readme-components.webp)

### Entry points

What a caller has to send, read from your FastAPI code without sending a request. The map shows the route that runs the graph as a card above `start`; click it for the full address, token, headers, request values and a curl example. A request value shows the state field it goes into, and clicking it marks the nodes that read that field. Values are grouped by what the caller has to do: **Required**, **Optional** (with the default used instead, `locale str = "ko"`) and **Unused**, which the request accepts but no code reads. Rest the pointer on a tag for its meaning. Names the code does not show, such as headers that are passed on as a whole, are said to be unknown and never made up.

![The API card above start and its panel: the request values in groups with their tags and defaults, the card that explains Unused, and the nodes that read the message marked](https://raw.githubusercontent.com/WontaeKim89/langgraph-swagger/main/assets/readme-api-request.webp)

The Entry points list has one line per route. A click opens its token, headers and request values in place.

![Entry points: one line per route, one opened with its token, headers and request values](https://raw.githubusercontent.com/WontaeKim89/langgraph-swagger/main/assets/readme-entry-points.webp)

A route that streams has an **SSE 응답 · 상황 N** (situations) button. It shows the text the server sends, line by line, in each way the request can end: the normal end, waiting for the user, an early stop, each error. Every event says who sends it, a node or the API code. All of it is read from the code, nothing is run. Text the code fixes is shown as it goes out, a value that is only known at run time is a marked example, and what the code does not show is said to be unknown. Copy a situation as text for a frontend developer. Node names, file names and conditions stay out of the copied text unless you tick them.

![SSE response: the situations, the raw text of the normal end by sender and the fields of the picked event](https://raw.githubusercontent.com/WontaeKim89/langgraph-swagger/main/assets/readme-sse.webp)

**AI로 예시 채우기** (fill in the examples) asks the Claude or ChatGPT account of the chat for more realistic values, only on a click. The AI cannot change events, fields or fixed values: the app checks the answer and refuses one that does. Its values are marked **AI 추정** (AI guess), in the copied text too.

### Versions

Every merge on the branch, newest first, each with who wrote it (commit authors and co-authors, not only who pressed merge) and plain sentences such as `ask_clarify 노드 신규 생성` (node created) or `dispatch 노드에 HTTP 호출 POST /api/policies/refund 추가` (HTTP call added). The sentences come from comparing the two maps and the code with Python's `ast`; no AI writes them. One filter bar: merges only or every commit, period, author, and a search by PR, file or node name (a node name finds the merges that changed that node).

Pick a merge to see its PR description, a GitHub-style **Files changed** tab (the one it opens on), the graph right after it with changed nodes marked (drawn in the background while you read the diff, so **Graph** opens at once), and the comments judged against that version. **이 시점 지도 열기** opens the whole map as it was then; **기준 바꾸기** compares any two merges. Clicking a sentence jumps to the matching hunk. (Until v1.28 this was two screens, Versions and Changes.)

![Versions: the PR description with 이 시점 지도 열기, the graph after the merge, the merge list with its filter bar](https://raw.githubusercontent.com/WontaeKim89/langgraph-swagger/main/assets/readme-versions.webp)

**판단 비교** (compare decisions) puts the decisions of each changed function before and after the merge side by side: a condition added or removed, a threshold from 5 to 3, a new pattern, other choices or results. What stayed the same is folded.

![Compare decisions: the pattern before and after, a removed condition and a new decision model](https://raw.githubusercontent.com/WontaeKim89/langgraph-swagger/main/assets/readme-logic-diff.webp)

**상세설명** (explain) next to it has the Claude or ChatGPT account of the chat write one page about the merge: what went wrong, why, what was changed, the steps each case takes and what to check. Only on a click; the document stays on your computer. The app asks once per repo whether code may be sent, and never sends `.env` files, secrets or environment values. The AI runs nothing and can be wrong, so compare it with the diff.

![The document of a merge: summary, test status, the steps each case takes](https://raw.githubusercontent.com/WontaeKim89/langgraph-swagger/main/assets/readme-explain.webp)

![Files changed, opened at the hunk of the clicked sentence](https://raw.githubusercontent.com/WontaeKim89/langgraph-swagger/main/assets/readme-versions-files.webp)

### Inspection (self-check)

A pre-check for what a customer's security review usually flags, run while you write the code: 29 rules over code, config and lock files. Secure coding (SQL / OS command / code injection, hard-coded keys, TLS verification off, unsafe deserialization, weak crypto, JWT without signature check, ...), LLM agents (model output run as code or SQL, constant `thread_id`, huge `recursion_limit`, `requests` without timeout, jinja2 prompt templates), open source (pinned versions in the OSV database, GPL / AGPL, no lock file), config (Dockerfile running as root, `curl | sh`, CORS `*` with credentials, `.env` tracked by git) and personal data (resident registration and card numbers that pass their check digits). Each finding has `file:line`, the evidence, the fix and criterion tags: our own rule (`LGS-sql_injection`) and the standard items it maps to (`KISA 1-1`, `CWE-89`, `OWASP A05:2025`, `LLM01:2025`). A tag opens the rule's criteria page at that standard, and the list can be filtered by tag.

Applied standards are shown with their editions at the top of the view and on the report cover: LGS own rules (versioned with the app, for the LangGraph / LLM-agent checks no standard covers), KISA Python 시큐어코딩 가이드 2023 개정, 행안부 SW 보안약점 진단가이드 2021, CWE 5.1, OWASP Top 10 2025 and OWASP Top 10 for LLM Applications 2025. A coverage table lists every item of each standard as linked to a rule, no rule yet, or not decidable from code (KISA: 46 items → 17 · 21 · 8). The table ships with the package (ids, titles and links only, no guide text) and changes only with a release.

It is a self-check, not an official audit, and the mapping to standard items is our own; the screen and every report say it is a self-check. Exclusions need a reason and live in `.langgraph-swagger/inspection-ignore.json`. To file GitHub issues, tick findings (or 전체 선택), press **선택한 N건 Issue 등록…**, check or edit the drafts in the preview, then press the final button: one issue per finding or one checklist issue. Findings already filed are skipped, and a failed one can be sent again. Reports export as HTML, CSV, Markdown or SARIF 2.1.0 (GitHub code scanning, SonarQube). The vulnerability DB is the OSV PyPI dump imported as a file, so a closed network works the same. Without the app: `langgraph-swagger inspect . --html report.html`.

The Refactoring rules below are the 품질/리팩토링 tab of the same view.

### Refactoring

Clean-up candidates proven from the code alone, in two groups: remove (unreachable node, unused tool or state field, route key no router returns, duplicate function or prompt, sub-agent nothing imports, function nothing calls, ...) and fix (HTTP call without error handling, `interrupt()` without a checkpointer, ...). 13 rules in all. A rule only shows an item when every guard passes, and when your repo's shape keeps a rule from judging, the view says so instead of showing zero.

Each item shows the suggested patch as a diff (unified or side by side): the lines to delete, or a `try/except` wrapper for the HTTP case. **패치 복사** copies a patch you can `git apply`. Your files are never changed.

![Refactoring: an HTTP call without error handling and the suggested patch](https://raw.githubusercontent.com/WontaeKim89/langgraph-swagger/main/assets/readme-refactoring.webp)

### Infra

What the agent uses and what each thing is for, read from the repo's code and its infra files (Terraform, Dockerfile, docker compose, Kubernetes, GitHub Actions, LiteLLM config, Alembic, `.sql` files, SQLAlchemy / SQLModel models). Drawing the map connects to no database and calls no AI, and it reads only the names of environment variables, not their values.

![Infra, Storage: databases, caches and file stores by type, each with its purpose and who uses it](https://raw.githubusercontent.com/WontaeKim89/langgraph-swagger/main/assets/readme-infra.webp)

- **Storage**: databases by type (Relational, Document, Key-value, Vector, Object). Open one for its tables. A table has its purpose, a line for each column that opens to the code writing and reading it (**Schema**), and every place that uses it (**Used in**).
- **Models**: LLM, Decision and Embedding models with the client, endpoint variable, parameters, callers, tools and output schema or labels.
- **APIs**: outside services the code calls. **By node**: choose a node or an API endpoint and see everything it uses.
- **Disconnected**: services in the deployment files that the agent's code does not connect to. **Environment** and **Deployment** show the variables and the diagram.

![A table: its purpose, and its columns with the number of places that write and read each one](https://raw.githubusercontent.com/WontaeKim89/langgraph-swagger/main/assets/readme-data.webp)

A purpose is shown only when the code states it (a docstring or an SQL comment), together with its file and line. For the checkpoint tables the page also lists the State fields that may grow. To see real sizes, copy a read-only PostgreSQL query, run it yourself and paste the result: it stays on your computer.

**Connect to a database.** The app can also open the project's own PostgreSQL and MongoDB databases, only when you press **연결**. It uses the address in your project's settings or one you type in, and Azure Database for PostgreSQL also works with `az login`. Once connected, a table shows its rows (**Data**), and **Query** runs SQL or a MongoDB call: at most 500 rows, 10 seconds, and it can be stopped.

Connecting also reads the structure of the whole database. Tables the code does not mention are listed under **DB only**, and a table's columns show what only the code or only the database has. The structure (names, types, keys, comments) is kept on your computer, so it stays after you disconnect.

![Query on a connected database: a SQL query and its result](https://raw.githubusercontent.com/WontaeKim89/langgraph-swagger/main/assets/readme-query.webp)

- A connection starts read-only. Every query is checked before it is sent, and the database's own read-only mode is on as well.
- To change data, switch on **데이터 수정 허용** for that connection. An INSERT, UPDATE, DELETE or MERGE then shows how many rows it changes and is saved only when you press **적용** (after 60 seconds it is rolled back). MongoDB cannot roll back, so the app counts the documents first and runs the change on **적용**. Statements that change tables or rights stay blocked.
- Passwords, accounts and rows are never saved, they are kept in memory only. They are not written to files or logs and are not given to the AI chat or the MCP server. An account that may only read is still the safest choice.

### Trace replay

Load one recorded run from Langfuse (a `trace.json`, or a trace URL with your keys) and step through it on the map like a debugger: the state that came in, what changed, which branch was taken and why, and the LLM, tool and HTTP calls of each step. The replay re-executes nothing. If the trace carries a commit SHA, the map of that commit opens; otherwise the app finds the closest matching commit and says it is an estimate. Sample traces are in `examples/traces/`.

![Trace replay at step 4 of 7: the path so far, the current node, the step detail on the right](https://raw.githubusercontent.com/WontaeKim89/langgraph-swagger/main/assets/readme-trace-replay.webp)

### Run a question (optional, off by default)

Press **실행** (run), type a question, and the project's own agent runs on your machine through its API code, with the real LLM and database its environment variables point to. The map shows which node is running, waiting or failed. When something stops, a panel says which node, the reason, the line of your code and what was sent, by fixed rules and without an LLM. `interrupt()` questions are answered on the screen and the run continues.

The **환경변수** (environment variables) tab lists what the code reads and which required values are still empty. Link a `.env` from another folder or worktree of the same repo, or type the values. The app keeps only the path of a linked file and never changes it, and does not send a value back to the screen.

![The environment variables tab: a linked .env and one typed value, all six required values filled](https://raw.githubusercontent.com/WontaeKim89/langgraph-swagger/main/assets/readme-run-env.webp)

It can cost money and change data, so read this first:

- It is off until you switch it on for each project. While it is off the app starts no process and opens no connection for it.
- An address the project has not used from the app before needs your approval. HTTP calls other than GET, HEAD and OPTIONS made by Python libraries (httpx, requests, aiohttp, urllib and others) stop before they are sent and show the method, address and body.
- **Not stopped:** database writes, message queues, mail, files, LLM and embedding calls, and whatever a child process, gRPC or a native client does after you allow it. Use a development database or a read-only account.
- 25 steps, 120 seconds and 20 LLM calls per run by default. **중지** (stop) ends the run and every process it started. Langfuse and LangSmith exports are off for these runs.
- Typed values are gone when the app closes, unless you choose to keep them (macOS Keychain; on Windows and Linux a file only your account can read, not encrypted). Your agent's code gets the values as they are, and the app cannot control what it does with them.
- Runs stay in the app's folder for 30 days, with secrets masked. The MCP server, exported maps and old versions cannot start a run.

![A run that stopped: the failed node on the map, the reason, the code line and what was sent on the right](https://raw.githubusercontent.com/WontaeKim89/langgraph-swagger/main/assets/readme-run.webp)

### Comments and mentions

Right-click a node (or press `C`) to comment on it, and `@` someone to notify them through GitHub. Threads live in the repo's own GitHub Discussions, or Issues if there is no Discussions category; there is no server in between. Each thread remembers the node as it was, so later maps show whether it is the same, changed or deleted. From a thread you can ask the chat for an issue draft, edit it, and create the issue with your account.

![A comment thread on the dispatch node, with pins on the map](https://raw.githubusercontent.com/WontaeKim89/langgraph-swagger/main/assets/readme-comments.webp)

### Notification center

Notices no longer sit on top of the screens. The bell in the top bar collects them in sections: 의견·멘션 (comments), 분석 상태 (static mode and its cause, an environment install that failed, unresolved points), 업데이트 (new version, a failed update with its log), 동기화·Git (fetch failures, new commits, folder behind origin) and 점검 (Inspection summary, vulnerability DB age). Only sections with entries show, newest first, with read/unread and each notice's own buttons (전체 오류 보기, 환경 설치, 다시 분석, open the screen). The count turns orange when a warning is unread. All local, no AI.

![The notification center: sections, unread dots and per-notice actions](assets/app-notify-center.png)

### Ask (optional)

`⌘K` opens a chat that knows what you are looking at: the view, the selected node, the filters. Answers cite `file:line` and can highlight a path on the map. To ask about one thing, select it or right-click its row (a node, a field, a line of code, a finding) and pick **AI에게 질문하기**: it is attached to the chat with its place in the code, and nothing is sent until you press send. `⇧`-drag does the same for an area of the map. The chat uses the Claude Code CLI or the Codex CLI already logged in on your machine (your Claude or ChatGPT subscription); the app takes no API key and never reads the CLI's tokens. Keep a work and a personal Claude account side by side and switch with the chip next to the input or `⌘⇧A`; each account has its own login folder and conversations, and a repo can have a default account. Whether source lines may be sent is a per-repo switch, off by default for private repos. Without either CLI, everything else works the same.

Ask by voice with `⌘E` (`Ctrl+E` on Windows and Linux; press it again to stop), the microphone button in the text box, or by holding `Space` there. The words appear as you speak and wait for you to press Enter. In the macOS app the speech is recognised on your Mac, and node and tool names on the map help it write English terms inside a Korean sentence. In a browser the button works only where the browser confirms on-device recognition; the audio never goes to a speech service.

![The chat answering where the run goes after supervisor, with the path painted on the map](https://raw.githubusercontent.com/WontaeKim89/langgraph-swagger/main/assets/readme-ask.webp)

## Use it from Claude Code, Codex, Cursor (MCP)

`lgs mcp` is a read-only MCP server (stdio) over the same map. Start it in your agent's repository and your coding assistant can ask about graphs, nodes, edges, state readers and writers, LLM / tool / HTTP calls per node, sub-agents, HTTP entry points, what changed between two git refs, Refactoring candidates and Inspection findings. The app is not needed: the first call draws the map the way the app does (your project's Python with network blocked, or static analysis when there is no working environment) and later calls redraw it when `.py` or infra files change. It never runs the graph, calls no LLM, makes no network call and writes only inside `.langgraph-swagger/`. Source lines go through the same secret filter as the app (`.env` and key files are refused, literal keys are masked).

The snippets below need [uv](https://docs.astral.sh/uv/) and git: `uvx` runs the latest release straight from GitHub. The first start downloads and builds it (about 20 seconds); later starts only ask GitHub whether there is a newer release, so github.com has to be reachable. If lgs is already installed, `lgs mcp` is the same server and starts without a network: use `"command": "lgs", "args": ["mcp"]` instead.

**Claude Code** (plugin: the server plus a short skill on how to use it)

```
/plugin marketplace add WontaeKim89/langgraph-swagger
/plugin install langgraph-swagger@langgraph-swagger
```

(Claude Code 2.1.275 or later does both in one step: `/plugin install langgraph-swagger --marketplace WontaeKim89/langgraph-swagger`.) Or just the server, for this project:

```bash
claude mcp add langgraph-swagger -- uvx --from git+https://github.com/WontaeKim89/langgraph-swagger@v1 langgraph-swagger mcp
```

or check it into the repo as `.mcp.json` for the whole team:

```json
{
  "mcpServers": {
    "langgraph-swagger": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/WontaeKim89/langgraph-swagger@v1", "langgraph-swagger", "mcp"]
    }
  }
}
```

**Codex** (`~/.codex/config.toml`, or `codex mcp add langgraph-swagger -- uvx --from git+https://github.com/WontaeKim89/langgraph-swagger@v1 langgraph-swagger mcp`)

```toml
[mcp_servers.langgraph-swagger]
command = "uvx"
args = ["--from", "git+https://github.com/WontaeKim89/langgraph-swagger@v1", "langgraph-swagger", "mcp"]
```

**Cursor** (`.cursor/mcp.json`) and **VS Code** (`.vscode/mcp.json`, top-level key `"servers"` instead of `"mcpServers"`)

```json
{
  "mcpServers": {
    "langgraph-swagger": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/WontaeKim89/langgraph-swagger@v1", "langgraph-swagger", "mcp", "--root", "${workspaceFolder}"]
    }
  }
}
```

Questions that work well:

- "Which nodes write `final_answer`, and which LLM calls feed it?"
- "Walk me through what happens after `POST /chat`, with file:line."
- "What changed in the agent between `v1.2.0` and HEAD?"
- "Which sub-agents can call `get_fare`, and what endpoint does it hit?"
- "List the high-severity Inspection findings with their CWE."

Tools: `overview`, `get_graph`, `get_node`, `find_path`, `search`, `state_field_usage`, `who_uses_tool`, `list_llm_calls`, `list_entry_points`, `get_infra`, `list_versions`, `compare_versions`, `get_refactor`, `get_inspection`, `read_source`, `rebuild_map`. Options: `--root <project>` when the client does not start the server in the repo, `--target package.module:attr` when the graph is not found by itself. Without access to pypi.org, set `UV_INDEX_URL` to your mirror for the build tool and `truststore`.

## How it works

1. `lgs` (or the app) finds the graph without importing anything: `langgraph.json` if present, otherwise a module-level `builder.compile()` or a no-argument factory that returns a graph.
2. A separate build process imports that module with your project's own Python. Before importing it loads your `.env`, fills missing SDK keys (OpenAI, Azure OpenAI, Anthropic, Google, ...) with fake placeholders, turns tracing off, and blocks outbound network, so import-time code that tries to connect fails at once.
3. The compiled graph gives nodes, edges, branches and the state schema. Each node function is then walked as an AST with abstract values ("this is the state", "this is a chat model bound to these tools", "this is the URL `/api/fares`"), following calls into your own code.
4. If the import fails, the map is drawn from source text alone (static mode) and the bell in the app's top bar says why.

The graph is never invoked and no LLM is called while building or showing a map. Only **실행** (run) in the app invokes it, after you switch it on for that project. Details: [GUIDE: How it works](https://github.com/WontaeKim89/langgraph-swagger/blob/main/GUIDE.md#how-it-works).

## Privacy and security

- Building and viewing a map makes no network request. Mermaid and fonts ship with the package.
- **실행** (run) is off by default. Once you switch it on for a project it runs that project's code with its `.env` or the one you link; see [what it stops and what it does not](#run-a-question-optional-off-by-default).
- Secret files (`.env`, keys, certificates, `*.tfvars`, `*.tfstate`, ...) are never opened for display, and secret-looking values (API keys, passwords in URLs, connection-string keys) are masked everywhere the map shows or exports code.
- The app's server listens on `127.0.0.1` only and serves files from the opened project only.
- Optional features talk only to what you connect: comments to your repo's GitHub, trace replay to your Langfuse, chat to the provider you picked through your own CLI login. Tokens and keys stay in the macOS Keychain (a user-only file on Windows and Linux).

More: [GUIDE: Privacy and security](https://github.com/WontaeKim89/langgraph-swagger/blob/main/GUIDE.md#privacy-and-security).

## Requirements and limits

- Your project: Python 3.10 or newer, LangGraph 1.x.
- macOS gets a native app window. On Windows and Linux, `lgs app` serves the same screens in the browser; both are tested on every pull request with the network cut.
- GitHub is needed for comments, mentions, issues and PR descriptions in Versions. GitHub Enterprise Server works; GitLab is not supported.
- Paths decided only at runtime (a router returning a state value, a tool picked by name from a database) are shown as the known candidates or listed as unresolved, not guessed.
- The functional API (`@entrypoint` / `@task`) is drawn as its tasks and the LLM, tool and HTTP calls in them; an arrow means "calls it", not "runs next", because the order is plain Python. `create_agent` / `create_react_agent` graphs show the model and tools they were given. Other graphs without a `StateGraph` builder get the `get_graph()` structure only.
- Opening a project writes only its `.langgraph-swagger/` folder: no lock file, `egg-info` or `__pycache__`. A project with a `uv.lock` and no virtualenv gets its environment in `~/.cache/langgraph-swagger/envs`.
- Refactoring rules were checked on fixtures with planted items (25 of 27 found, no wrong item). Recall on real repos has not been measured.
- Inspection rules: 59 of 59 planted lines found and 0 of 38 safe look-alikes flagged (`langgraph-swagger inspect --selftest` runs the same corpus from the installed package; it is our own corpus, not a detection rate); on four public LangGraph repos the 7 findings outside tests were all correct. Only one-function data flow is followed, and the KISA list's class-b and class-c items are not checked yet.
- The interface text is mostly Korean.

## FAQ

**Does it run my agent or call my LLM?**
Not to draw the map: it imports the module that builds the graph (so module-level code runs once, like in a test) with the network blocked, and never invokes the graph. The app can also run your agent with a question you type, with its real LLM and database. That is off until you switch it on for a project ([details](#run-a-question-optional-off-by-default)).

**My project needs real secrets to import. Do I have to provide them?**
No. Missing SDK keys get fake values in the build process only. If your own config class still refuses to load, the build retries with fake values for the settings your code asks for, and falls back to static mode if that fails too.

**How is this different from LangGraph Studio or LangSmith?**
Those show runs. This shows the code's full set of possible paths and calls without a run, a server or an API key. Trace replay puts one recorded run on top of it, and **실행** (run) one you start from the app.

**Can a coding agent use the map?**
Yes. `lgs show` and `lgs find` print markdown, and `langgraph-swagger install-claude --hook` adds a Claude Code skill. See [GUIDE: Use it from a coding agent](https://github.com/WontaeKim89/langgraph-swagger/blob/main/GUIDE.md#use-it-from-a-coding-agent).

**Can I serve the map next to my API, like FastAPI's `/docs`?**
Yes: `mount_agent_docs(app, graph=get_graph)` adds `/agent-docs`. It is off when `ENV` (or similar) is `prod`, because it exposes your agent's internals. See [GUIDE](https://github.com/WontaeKim89/langgraph-swagger/blob/main/GUIDE.md#serve-it-from-your-agents-server-agent-docs).

**A call I know exists is missing.**
Run `lgs show gaps` to see what the analyzer could not follow and why, then open an issue with a minimal example of the pattern.

## Documentation

[GUIDE.md](https://github.com/WontaeKim89/langgraph-swagger/blob/main/GUIDE.md) covers install options, every screen, keyboard shortcuts, the command line, `/agent-docs`, keeping a map current with `watch`, troubleshooting and the full list of Refactoring rules and guards.

## Contributing

Issues and pull requests are welcome, especially code patterns the analyzer misses; a minimal example added to `examples/demo_agent` is the best bug report.

```bash
uv sync
uv run ruff check src examples
uv run langgraph-swagger build demo_agent.graph:create_graph --root examples --import demo_agent.api
```

## License

MIT
