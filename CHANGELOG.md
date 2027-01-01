# Changelog

What changed in each release. Generated from `src/langgraph_swagger/changelog.json`
(`python -m langgraph_swagger.changelog md CHANGELOG.md`); the app shows the same
entries in Korean (click the version at the bottom of the sidebar).

## v1.62.1 · 2027-01-02

**Small fixes**

### Fixed

- Selecting a node on the Map no longer moves the page up by 6px.
- Table cards no longer cover the legend at the bottom of Infra Relations.
- The top bar stays inside a narrow window. At 760px and below it takes two rows.
- Environment finds variables it used to miss: fields of classes made from a project's own settings class, and code that reads os.environ through an argument or another name.
- The tooltip that appeared over the map while the mouse rested on it is gone.
- Sentences, CTEs and SQL functions are no longer listed as tables, and no table has an empty name. A table whose schema is decided at run time is listed by its name.
- A quality finding in Inspection appears once per place when several graphs use the same node. Saved false alarms and linked issues are kept.

## v1.62.0 · 2027-01-02

**Inspection, redesigned**

### New

- Inspection shows one finding in a fixed order: the flagged code, why it was flagged, how to tell a false alarm, the fix and the rule behind it. The titles and explanations of all 42 rules were rewritten in plain words.
- Findings can be marked as 오탐 (false alarm). Pick a reason or write one; it is saved in the project folder. Several can be marked or taken back at once. What older versions excluded or hid appears in the 오탐 list.

### Improved

- The list is grouped by severity and problem. Select one place, one problem or a whole severity, then file issues or mark false alarms.
- Findings are split into 고칠 곳 (to fix), Issue 등록됨 (filed) and 오탐. A filed finding can go back to 고칠 곳 after you close or delete its issue.
- Quality (refactoring) items are in the same list. Their separate tab and hide button are gone.
- The body of a GitHub issue follows the order on screen. Issues filed by older versions are still found, so nothing is filed twice.
- Files read, rules, the vulnerability DB and what is not checked are under 검사 범위 (what was checked) at the top right.
- The applied standards and their coverage table moved off the screen and stay in the HTML report. Searching by number, such as CWE-89 or KISA 1-1, still works.

### Fixed

- A broken file of saved false alarms is no longer overwritten; the app says what is wrong.
- Filing more than 200 findings at once did not open the dialog. They now go 200 at a time, and the dialog says how many are left.

## v1.61.0 · 2027-01-01

**Connecting to a database reads and keeps its whole schema**

### New

- Connecting to a database reads its whole table structure and keeps it on this computer. Tables the code does not mention are listed under DB only, and everything stays visible after you disconnect.
- The Schema tab of a table shows the code and the database together. Columns only one side has are marked DB에만 있음 (only in the database) or 코드에만 있음 (only in the code), and both types are shown when they differ. Where the code has no description, the database's own comment is used.
- MongoDB works the same way with collections and fields. Only names and types are read, from the newest 20 documents of each collection, never a value.
- A list of more than 20 tables has a name filter.

### Improved

- The structure is read again on every connection and with 다시 가져오기 (read again). While disconnected, 저장한 스키마 삭제 (delete the saved structure) removes it. If one variable was used for several databases, you choose which one to look at.
- What is kept: names, types, keys and comments of tables and columns. Not kept: passwords, accounts, rows and column defaults. It is never part of a map file or the AI chat.
- Relations draws foreign keys that only the database has as dashed lines.

### Fixed

- When a locked database could not list its tables, every table was marked DB에 없음 (not in the database). It now says the structure could not be read.

## v1.60.1 · 2027-01-01

**Infra: the table list shows its groups**

### Improved

- The table list in Infra › Storage starts with the number of all tables. When LangGraph's own tables are there, they are grouped into Project, Checkpoint and Store. Each group shows how many tables it has.
- Each group says where the structure (columns) was read: the project's code, LangGraph's defaults or the connected database. The page of a LangGraph table says the same.

## v1.60.0 · 2027-01-01

**Connect to your databases in Infra: rows and queries**

### New

- Infra › Storage can connect to the PostgreSQL and MongoDB databases your project uses. It connects only when you press the button, with the address from your project's settings or one you type in. The driver is installed the first time (PostgreSQL about 4.5 MB, MongoDB about 1.4 MB).
- Once connected, a table's Data tab shows its rows, 100 at a time, and Query runs SQL or a MongoDB call: at most 500 rows, 10 seconds, and it can be stopped.
- A connection starts read-only. With the data-change switch on, inserts, updates and deletes show how many rows they change and are saved only when you apply them; after 60 seconds they are rolled back. MongoDB cannot roll back an applied change.
- Passwords and rows are not written to files or logs and are not given to the AI chat. For a production database, an account that may only read is the safest.
- Azure Database for PostgreSQL also works with az login. This has not been tried on a real Azure server yet.

### Improved

- The table page is new: the tables stay on the left and the chosen one is on the right, in the tabs Schema, State fields and Used in. A column opens to the code that writes and reads it.
- Columns show their description, read from COMMENT ON COLUMN and end-of-line comments in SQL and from comment, doc and description in models.

## v1.59.0 · 2026-12-31

**⌘+click goes to the definition in the Code view**

### New

- ⌘+click on a name in the Code view (Ctrl+click on Windows and Linux) goes to its definition, as in VS Code. Holding ⌘ underlines the name and previews the definition; F12 does the same. Several definitions open a list.
- ⌘+click on the definition itself, or ⇧F12, lists the places in the project that use it. Places that could not be proven to mean the same thing are listed apart.
- ⌃- and ⌃⇧- (Alt+← → on Windows), the arrows above the file and the mouse's back button return to the places visited, with the scroll position.
- Libraries installed in the project's environment and the standard library open read only. When the code does not say where a name comes from, it says so and shows definitions of the same name apart.

### Improved

- Finding a definition does not run your project's code and uses no AI. Closed networks need two more dependency wheels (jedi, parso).

## v1.58.1 · 2026-12-31

**Infra reads large projects to the end**

### Improved

- The Infra analysis is about 1.7 times faster and reads up to a fixed amount of work instead of a time. The same code gives the same result on a busy computer. If it cannot read to the end, every tab says what may be missing.
- Model names and addresses are followed through functions, classes and settings objects to the name of their environment variable, and outside APIs are listed by it. When no name is found, the file and line the value comes from are shown.
- Embedding and chat models called over plain HTTP are listed under Models, and Azure AI Search under Storage.
- Calls made through a class that wraps an LLM, or in a function handed to a thread, are listed with their callers.

### Fixed

- Large projects showed only some of their stores, tables and models.
- The description of a file that only opens connections for others, or that does several things, was shown as the purpose of a store, model or API. When it is not certain, no purpose is shown.

## v1.58.0 · 2026-12-31

**Voice input with ⌘E, and microphones that were not heard**

### New

- ⌘E (Ctrl+E on Windows and Linux) starts voice input and stops it when pressed again. It works anywhere in the app and opens the chat when it is closed. The words stay in the text box and are not sent.

### Improved

- When the default microphone changes while listening, or a USB microphone is plugged in or pulled out, it goes on with the new default.
- When nothing was heard, the message names the microphone that was used.
- The microphone is switched on first, so words said right after the key press are kept.

### Fixed

- A microphone with several channels, such as a wireless receiver, was not heard when its first channel was silent.

## v1.57.0 · 2026-12-31

**Infra rebuilt around stores, models and APIs**

### New

- Infra now has the tabs Storage, Models, APIs, By node and Disconnected. Stores are grouped by type (Relational, Document, Key-value, Vector, Object); click one for its tables, and a table for its page.
- A table page states the purpose first, then for every column the nodes, API routes and functions that write and read it, with the code line. Click a column to filter the code, or a place in the code to mark its columns.
- Purposes come from what the code says (docstrings, SQL comments), with the source shown. When there is none, the page says so.
- Models lists LLM, Decision and Embedding models with the client, endpoint variable, parameters, callers, tools and output schema or labels.
- By node shows the tables and columns, models and APIs one node or API endpoint uses. The node panel on the Map opens it.
- Disconnected lists services in the deployment files that the agent's code does not connect to. It does not mean an outage.

### Improved

- Also read: tables and comments in .sql files, CREATE TABLE and ALTER TABLE inside code, Elasticsearch and OpenSearch.
- Tabs were renamed: 데이터 is Storage, 환경 변수 is Environment, 구성도 is Deployment. Old links open the new tabs. The checkpoint fields that may grow, the database size check and the relation diagram (Relations) are inside Storage.
- A map drawn by an earlier version opens as before; 다시 분석 (analyse again) adds purposes, models and APIs.

### Fixed

- A SELECT alias (AS name) could show as a table column, and system tables such as sqlite_master could appear in the list.

## v1.56.1 · 2026-12-31

**An empty chat answer no longer looks like a finished one**

### Improved

- When the Claude CLI does not load the map tools, for example because of a company account's policy, the chat says the answer was written without checking the map and the source, and what to ask the administrator. The next question loads the tools again.
- When an answer ends early (tool-use limit, a refused tool, length limit, usage limit), the chat says why in Korean and shows the retry button.

### Fixed

- In the chat, an answer with no text, or one that only said it would look, was shown as a finished answer.
- When an answer ended quickly, the chat could stay at thinking…

## v1.56.0 · 2026-12-31

**Ask the chat by voice**

### New

- The microphone button beside send in the chat writes what you say into the text box as you speak. Holding Space in the box works too. Nothing is sent until you press Enter; Esc cancels and puts back what the box held.
- Speech is turned into text on this computer only. Audio is not sent or stored. In a browser it is on only where on-device recognition is confirmed.
- The map's node, tool and field names help it write English names said in a Korean sentence as they are in the code.

### Improved

- An update also replaces an app you moved to /Applications yourself. When only the app window is an older version, the update button says so.

## v1.55.1 · 2026-12-29

**Versions no longer stops at 준비 중 right after the app starts**

### Fixed

- Right after the app starts, the newest merge in Versions could stay at 문장 준비 중 (preparing) and its 판단 비교 (compare decisions) tab did not open.

## v1.55.0 · 2026-12-29

**The order of decisions in a function, before and after a merge**

### New

- Order of decisions: the conditions, patterns, decision models and LLM calls of a function, numbered in the order they run, each with where every outcome leads. Open it from the node panel, a node's right-click menu or a function's def line in Code. It works for functions that are not nodes too.
- A pattern is explained piece by piece, and a threshold shows its number and its name. Click a result to keep only the decisions on the way to it. A line number opens the code in the same place.
- 판단 비교 (compare decisions) in Versions: the decisions before and after a merge side by side. Only what changed is open: conditions added or removed, thresholds, patterns, choices, results. Functions a node calls are included.

### Improved

- The merge list says what changed in a function instead of only that its logic changed, for example one condition added, two changed (threshold 5 to 3). When the function changed but its decisions did not, it says that.
- Calls the code does not explain, and conditions not shown as a step, are listed on the same screen with their lines.
- In a narrow window Versions and Code stack from top to bottom.

### Fixed

- In a narrow window, the close and confirm buttons of the What's new window were off the screen.

## v1.54.0 · 2026-12-29

**Infra: the DB schema tab is now Data**

### New

- The Data tab of Infra shows which nodes and API routes read and write each table, with the file and line. It finds SQL statements, SQLAlchemy, SQLModel, MongoDB, Redis, Qdrant and Chroma in the code. When the code does not show a table's name, it says so and why.
- For the checkpoint tables it shows which State fields are stored and which may grow as a conversation goes on, each with its reason and the code line. What is a guess is marked as a guess.
- Real sizes come from a query result you paste. Two read-only PostgreSQL queries can be copied. What you paste does not leave this computer; numbers and field names are kept only if you choose to save them. There is no field for a database address or password.
- The Map's search finds tables and their columns, and the node and State field panels link to the tables they concern.

### Improved

- The former DB schema screen is unchanged, under 관계도 (diagram) in the Data tab.
- The Infra answer for the AI chat and MCP includes who uses each table and the fields that may grow. Pasted sizes are never in it.

### Fixed

- On Windows, removing a project from the list while an AI job was running on it could fail.

## v1.53.0 · 2026-12-29

**Entry points and the SSE response, redesigned**

### New

- SSE response: the centre of the screen is the raw text the server sends, one line per data. What you select or copy is the same text. In an error situation the events that may have gone out before the error start folded.
- Each event shows who sends it, by colour and name: a node, the API code before or after the graph runs, error handling, a model the API calls itself, or an API that answers without the graph. What the code does not show is said to be unknown.
- A strip above the text sums up the order of the events; a click goes to that event. Filters: sender, event type, only what is always sent.

### Improved

- The API list has one line per API, so more of them fit on a screen. A click opens token, headers and request values in place; the map opens by its button.
- The situations are grouped by whether the graph runs and how the response ends, and are named after what happens on the client's screen.
- SSE response: the comparison tab was removed. Picking an event lists the situations that send its type.
- The copy options can add node names. They are left out unless you tick them.
- In a narrow window the fields of the picked event are right under it.

### Fixed

- When an API handles errors inside its loop, the events that report the error were shown as sent before it.
- 상세설명 (explain): in a narrow window the close button of the document was cut off.
- 상세설명 (explain): before you choose what to send, the button that starts it now looks disabled.

## v1.52.2 · 2026-12-29

**Tooltips no longer stay after the mouse has left**

### Fixed

- Tooltips and explanation cards stayed on the screen after the mouse had left. On every screen they now go away when the mouse leaves, and at once on a scroll, zoom, drag, click, Esc, a change of screen or of window.
- Only one tooltip is open at a time. The node card and the explanation cards, which you can click and copy from, stay while the mouse is on them.
- A saved map is drawn again once when it is first opened after the update, because the old map page has the problem in it.

## v1.52.1 · 2026-12-29

**The AI example confirmations can be read again**

### Fixed

- SSE response: the confirmations before the first AI example, before making one again and before deleting one were squashed to a thin strip, so the title, the text and the buttons could not be seen.

## v1.52.0 · 2026-12-29

**What a streaming API sends over SSE, per situation**

### New

- Entry points: the SSE 상황 (situations) button of a streaming route shows the events a client receives at the normal end, when it waits for the user, at an early stop and at each error. It is read from the code; the server is not run.
- Values in the code and example values look different, and what the code does not show is said to be unknown. A comparison table shows which events and values differ.
- 이 상황 복사 (copy this situation) gives text for a messenger or a document. Branch and commit are in it, file names and conditions are not; the options change that. A situation can be hidden on this computer only.
- AI로 예시 채우기 (fill in the examples): the connected Claude or ChatGPT writes example values and a sentence about the situation. The app refuses an answer that changes events, fields or values fixed in the code. What the AI wrote is marked AI 추정 (AI guess).

### Improved

- The streaming tag in the API request panel leads to the SSE response of that API.

## v1.51.1 · 2026-12-29

**상세설명 (explain) no longer runs for 15 minutes before it fails**

### Improved

- With several Claude or ChatGPT CLIs installed the app uses the newest one, and it looks in the npm global folder too. The chat and the login check use the same choice.
- When 상세설명 (explain) fails, the screen shows the real error, what to do, the step, the model, the CLI version and the time it took; app.log gets the same line. E-mail addresses, secrets and the code that was sent are left out.
- One document may take 10 minutes in total, a correction included. When the correction fails, a first version that can be shown is kept.

### Fixed

- An old Claude CLI did not end after an error from the AI server, so 상세설명 waited 15 minutes and gave no reason. It now stops at the first error.

## v1.51.0 · 2026-12-29

**A document that explains a merge, written by your AI**

### New

- The PR description in Versions has a 상세설명 (explain) button. The connected Claude or ChatGPT writes one page about that merge: what went wrong, why, what was changed, the steps each case takes, effects and terms.
- Documents stay on this computer and open again without AI. 만든 상세설명 under the merge list opens, makes again and deletes one or all of them. Clearing the cache keeps them; removing the project from the recent list deletes them.
- Without a connected AI the chat's connection screen opens, and the document starts by itself once connected.

### Improved

- Whether changed code may be sent is asked once per repo and shared with the chat's source setting. .env and key files, secret values and the values of environment variables in configuration files are never sent. Not available where the team options turn AI off.

## v1.50.0 · 2026-12-23

**The list of environment variables follows the code a run uses**

### New

- Variable names kept in a list or dict and read in a loop are found: class attributes, merged dicts and lists given as an argument too. Only names the code proves are shown; the rest stays under 이름을 코드에서 정하는 변수 (names the code makes up).
- Pasted lines whose name is not in the list are taken for the run too, shown apart under 목록에 없는 이름 (names not in the list), and hidden, kept and deleted like any typed value. PATH, HOME, PYTHON* and the like are not taken.

### Improved

- Required is decided only by code a run can reach. Names read only in tests, scripts or left-out folders are no longer asked for.
- A value read in one branch only, or one of several names where any will do, is not called Required.
- When no value is proven to be required, the screen says so and shows how many of the names the code reads are filled. The .env files found are ordered by that count.

### Fixed

- The count stayed at 0/6 with the right .env linked, and every run began with a warning: names read by test code were counted.

## v1.49.0 · 2026-12-23

**Who fills a tool argument, through shared executors too**

### New

- Projects whose agents run tools through a method of a base class or a shared function now show who fills each argument. Most of these rows were empty before. Agents that share one executor are read separately, each with the settings of its own class.
- An argument the map cannot follow to the end says 확인 못 함 (not known). It used to be an unexplained blank.
- When the code changes an argument whose name is only known at run time, the row says LLM and 바뀔 수 있음 (may be changed) with that code line. An argument the code leaves out when it runs the tool says 안 채움 (not filled).

### Improved

- Different values for different cases are listed with 또는 (or), and 비움 means the code takes the value out.
- Conditions on the tool's name and schema are worked out per tool, so a condition that is not about this tool no longer makes a row 조건부 (conditional).
- A value that goes through a variable is shown as the code that made it, not as the variable's name.

### Fixed

- Never set was not shown at all in a graph with a method of an object as a node, such as add_node("search", HotelSearch().execute).
- The code line buttons (graph.py:53) in Components did nothing when clicked. They now open that line.

## v1.48.0 · 2026-12-23

**Fill the environment variables a run needs**

### New

- The run screen has an 환경변수 (environment variables) tab: the variables your code reads, grouped as LLM, DB, outside API, tracing and other, with how many of the required ones are filled (환경변수 5/6).
- The app looks for .env files in other folders and worktrees of the same repo, and you link one. It remembers only where the file is and reads it at each run. It never copies or changes it. 다른 파일 (another file) opens the system's file window.
- Type what is missing, or paste several KEY=VALUE lines. Typed values win over the linked file, then the project's own .env, then this machine's environment. Every row says where its value comes from.
- Typed values are gone when the app closes. If you choose to keep them, they go to the Keychain on macOS and to a file only your account can read on Windows and Linux (that file is not encrypted).

### Improved

- Run records and error texts hide every value from a .env or typed by you, whatever its name, also when it is URL-encoded, in base64 or a password inside an address. Common short values (1, true, info) are hidden only next to their variable's name.
- In a run, the project's own .env now wins over this machine's environment. It was the other way round.
- Variables whose name is made up while the code runs are no longer counted. They are listed apart with their code line.
- A chat question that contains @.env does not make Claude Code read that file.

### Fixed

- .env names with a hyphen or a dot (app-llm-api-key), values over several lines, export and ${OTHER} are read.
- On Macs that always show scroll bars, a black strip was drawn at the right edge of Flow.

## v1.47.0 · 2026-12-23

**Tags for what has to be given, its default, and who fills it**

### New

- API request values come in groups: has to be sent, can be left out, accepted but never read. The tags are Required, Optional and Unused, and the default stands after the type like code (locale str = "ko").
- The same tags are used for tokens, headers, the run form, Entry points, tool arguments, State, LLM output, environment variables, search results, Copy for Claude and lgs mcp. Environment variables that stop the program when missing are told apart from those that can be left out.
- State has Never set: a field nodes read and nothing fills, so it is always its default.
- Each tool argument shows who fills it: LLM, Code or LLM → Code. A value the code puts in or changes is shown as written, with a button to its line, and 조건부 (conditional) when only a condition changes it.
- Rest the pointer on a tag, a default or a who-fills mark for a small card with its meaning and what it is for this value. It also opens with the keyboard (Tab, arrows) and by touch.

### Improved

- Unused, Never set and who fills an argument are said only when the code proves it. Nothing is said when the whole request is handed on or a name comes from a variable.
- Values and headers read by name show their default too (data.get("lang", "ko")).
- Reading the API of a large repo takes less time.

### Fixed

- Clicking a row in the API request panel opened the code and closed it at once.
- The API could not be read when code stores self in an attribute.

## v1.46.0 · 2026-12-23

**Right-click anything and ask the AI about it**

### New

- The right-click menu has AI에게 질문하기 (ask the AI, A) under 의견 남기기 (comment). It works on nodes, edges, rows of the node panel, rows in State, Components, Entry points, Inspection and Versions, and lines of code.
- It opens the chat with that item above the input: the text you selected, or else the row, with its screen, node, field and place in the code. Nothing is sent until you press send.
- Attach several items one after another and take any of them out. Of a long one the first 4,000 characters are sent, and the chip says so.
- After a ⇧ drag over an area of the map, choose between a comment and a question.

### Improved

- A right click keeps the text you selected, and the menu no longer covers that row. The menu works with ↑ ↓ Enter.
- On a repo with source reading off, selected code is not sent either, only its place.

### Fixed

- A project folder that was moved or renamed could not be drawn again.
- Opening a copy of a project read the original folder and overwrote the original's map. Now only the folder you open is read and written.

## v1.45.0 · 2026-12-23

**Ask a question and run the real agent**

### New

- Press 실행 (run) in the top bar and type a question: the project's agent runs for real on this machine, through its API code. It is off by default and switched on per project. It uses the real LLM and database from .env, so it can cost money or change data.
- The map shows the nodes that finished, the one running, failed or waiting. When a run stops, a panel gives the reason, the code line, what was sent and what to check, without an LLM.
- An address not seen before needs approval, and HTTP calls other than GET, HEAD and OPTIONS stop before they are sent and show the address and body. Database writes, queues and mail are not stopped: use a development database or a read-only account.
- interrupt() questions are answered on the screen and the run continues. Stop ends the run and every process it started.
- Runs are kept with secrets masked, only in the app's folder on this machine, for 30 days.

### Improved

- Drawing a map is unchanged and never runs the graph. Older maps are redrawn when you open them.

### Fixed

- The app process could stay behind after it was told to end.

## v1.44.0 · 2026-12-23

**Installs and opens on everyone's computer**

### New

- Agents made with create_agent, create_react_agent and the Functional API (@entrypoint, @task) are drawn, with their model, tools and the calls of each task.
- Infra reads YAML (compose, Kubernetes and others) for projects without a Python environment too.

### Improved

- Opening a project changes nothing in it except the .langgraph-swagger folder: uv.lock stays as it is, and no egg-info or __pycache__ is left.
- The graph shown first is picked better: main or agent in langgraph.json, then the graph with the most nodes, with sub-graphs last.
- When git is missing, the folder is not writable, the port is taken or the disk is full, the app says what to do.
- Older maps are redrawn when you open them.

### Fixed

- On a Mac that never had uv, lgs was not found in the terminal after the install. If you installed before, run ~/.local/bin/uv tool update-shell once and open a new terminal.
- The install works on a Mac without Apple's command line tools.
- A project with a .venv copied from another computer showed no map.
- LLM calls through init_chat_model or a function that returns a model were missing.
- The same graph appeared twice in projects with a src folder, and the State screen stopped on graphs without a state schema.
- Static maps missed nodes reached with Send and edges added by helper functions.
- After installing the environment, Versions said that merges changing only dependencies added nodes.
- On a Mac the first start no longer asks for access to the local network, which the app never uses.
- On a Mac whose home folder has non-English letters in its name, the app reopened after an update without the recent projects, or did not start.
- Packages that let you choose the license were reported as GPL.

## v1.43.0 · 2026-12-22

**What an API request needs**

### New

- The map shows the API that runs the graph as a card above start (FastAPI): the full path, the token kind and how many headers and request values it takes. With several routes the card says so and the panel lets you choose.
- Click the card for the address, token, headers, request values (type, required, default, description and the state field each goes into) and a curl example to copy, each line with a button to its code.
- Click a request value to mark the nodes that read the state field it goes into.
- When the code hands every received header on, the panel does not make up names: it shows that line and the comment above it.

### Improved

- The Entry points table has token, header and request value columns, and a row opens the same panel. The MCP tool list_entry_points answers with the same information.
- Entry points are also filled in on maps drawn without importing the project. Older maps are redrawn when you open them.

### Fixed

- Routes were shown without their router prefix. The full path now includes nested include_router prefixes and mounted apps.

## v1.42.1 · 2026-12-22

**Missing Output on maps drawn without running the code**

### Fixed

- Maps drawn without running the code (static analysis mode) now include in-place edits such as state.log.append(...), so a node that only edits state no longer shows an empty Output.
- On the same maps, a node that is a whole sub-graph now shows the state fields its inner nodes read and write. Maps drawn by v1.42.0 are redrawn when you open them.
- Whole word in code search also finds a name followed by a Korean particle (plan_trip을).

## v1.42.0 · 2026-12-22

**A clearer node panel and one search box**

### New

- The node panel now starts with the values the node really uses: only the received state fields that reach a decision or an LLM, tool or HTTP input, each with its code line. Click a line to go there.
- The full received state is folded into one button. It opens a list in place of the graph, filtered by received, really used, Output or all.
- One search box finds map items, files and code. / searches everything, ⌘P files and ⌘⇧F code (Ctrl on Windows and Linux); Tab switches the area.
- Code search takes Korean text, match case, whole word and regular expressions. A result opens the code in place of the graph, and ↑ ↓ walk through the result list on the right.

### Improved

- Output lists the values that decide the next route first, then new values, then values read and changed, each with the nodes that read it. Identical calls are merged into one line with a count.
- Two labels changed on every screen: 호출 is now Call and 돌려줌 is now Output.
- A field whose use the map could not find in the code says so instead of guessing. Older maps are redrawn when you open them.
- Maps drawn without running the code also follow reads inside functions that receive the whole state.

## v1.41.0 · 2026-12-22

**Find a field or schema**

### New

- The search box at the top right also finds state fields, schemas, LLM output fields and tool arguments. Pick a field and one panel shows the line that declares it and every place that writes it, reads it or branches on it, each with a node button and a code button.
- On the map, only the nodes that touch the field stay lit, marked 씀 (write), 읽음 (read) or 분기 (branch). A field that lives in a sub-graph opens that sub-graph.
- Pick a schema to see where it is declared, which graphs use it and how often each field is written and read. A field name in the State table opens the same panel.

### Improved

- Choose a search result with the arrow keys and Enter. Case, underscores and spaces do not matter, and MainState.route or state.route copied from code works as is.
- Maps now record the lines that declare each field and schema and the lines where a branch reads a field (older maps are redrawn when you open them). The MCP tool state_field_usage answers with file:line too.
- Two LLM output classes with the same name in different modules are no longer mixed up.
- The macOS autocorrect bubble no longer hangs under a search box and covers the first result.

## v1.40.0 · 2026-12-22

**From the node panel to the code**

### New

- Click an input/output line in the node panel (read, call, returned value, in-place edit) and the code opens where the graph was, with that line highlighted and the panel still beside it. Esc or ✕ brings the graph back.
- While the code is open, resting on a line for a moment (0.15 s) previews its place. Passing over lines moves nothing, and leaving a line keeps the position.
- A value read or returned on several lines shows 1/3; click again for the next one.

### Improved

- The number before each line is the real source line, not a counter. Maps now record where each returned value is set (older maps are redrawn when you open them).
- The tooltip that repeated the name and type is gone. A small one beside the panel shows only what the width cuts off.

## v1.39.0 · 2026-12-22

**Node panel redesign · model names · data lineage**

### New

- Node panel: the nodes before and after, what it is for, what to watch and its inputs and outputs come first. Inputs and outputs read like code: reads, calls, then return {…} or Command(goto=…).
- Model and tool calls name each LLM, embedding and decision model: what it is and the model name written in the code (or the config key when it comes from config).
- Each field line ends with its lineage: the node that wrote it (← rewrite) and the nodes that read it next (→ dispatch). A value no node writes says input, one nobody reads says 읽는 노드 없음.
- What to watch now also lists fields no node reads and the Refactoring findings on the node.
- The fold-out rows add incoming routes with conditions, quality findings, external dependencies (APIs reached through tools and sub-agents) and the prompt's first sentence and variables.

### Improved

- Calls, routes, prompts and the code location fold into one-line previews: hover to see them, click to keep them open (also for the next node).
- A node without a docstring says what it does from its reads, calls, writes and branches.

### Fixed

- The node panel stayed empty on a map drawn in static mode.
- On Windows, the app server refused some connections when a screen opened many at once.

## v1.38.2 · 2026-12-22

**Install and update from GitHub**

### Improved

- On Windows and Linux, the install and update commands now get the latest release from GitHub. The one update command the app shows works for installs from GitHub and from a wheel (needs uv and git).
- The MCP setup (Claude Code, Codex, Cursor, VS Code) and the Claude Code plugin also run the latest release from GitHub. Installing and updating the macOS app is unchanged.

## v1.38.1 · 2026-12-21

**Node detail panel no longer shifts**

### Fixed

- On macOS with a mouse, switching nodes no longer makes the right detail panel shift sideways as its scrollbar comes and goes: the scrollbar space is always reserved.
- The map's scrollbars follow the app theme (light / dark) instead of the OS.

## v1.38.0 · 2026-12-21

**Switch Claude accounts · What's new**

### New

- Ask about the screen: keep several Claude accounts and switch with the account chip next to the input or ⌘⇧A. Each account keeps its own login and conversations; adding one leaves the other logins alone.
- Pick a default account per repo and the chat starts with it when you open that repo. The first question from each account asks for a confirmation once.
- What's new: click the version at the bottom of the sidebar, or What's new in the notification center, to see what each version added and fixed. It opens once by itself after an update.

### Improved

- The account menu shows the email, plan, where usage is billed (subscription limits / organization contract) and the latest usage.

### Fixed

- With CLAUDE_CONFIG_DIR set, deleting a conversation left its Claude Code session file behind.

## v1.37.3 · 2026-12-18

**Extra decision-model names move to user settings**

### Improved

- The built-in rule that finds decision-model (classifier) calls by name only looks at decision·classif and /decision·/classify URLs. Add your own names in the user settings ~/.config/langgraph-swagger/config.toml, [model_calls] decision_words. Per-project settings stay as they are.
- The repository restarted with a fresh history. In-app updates and install.sh keep working.

## Earlier versions

- The map: nodes, State, LLM / tool / HTTP calls and hidden sub-graphs, read from the code without running the graph.
- A macOS app, a browser mode for Windows, Linux and closed networks, and lgs mcp for coding agents.
- Ask about the screen (Claude / ChatGPT plan logins), the notification center, the Code view, Versions (merge history and the map at that point), trace replay and map comments.
- Inspection (self-check), Refactoring suggestions, the Infra view and secret blocking.
