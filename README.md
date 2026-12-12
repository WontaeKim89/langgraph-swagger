# langgraph-swagger

See your whole LangGraph agent on one page: every node, the state fields it reads and writes, every LLM, tool and HTTP call it makes (with the call chain down to the line), the sub-graphs it runs from inside other nodes, and a report of what the map could not see. It reads your code and the live graph objects. It never calls an LLM.

The same map is available as markdown from the command line, so a coding agent (Claude Code, Cursor, Codex, ...) understands the graph exactly as well as you do while looking at the page.

![The map: flow on the left, the selected node's reads, writes, calls and routes on the right](assets/map.png)

## Why

`graph.get_graph().draw_mermaid()` gives you the skeleton. In a real agent the important parts live somewhere else:

| | `draw_mermaid()` | LangGraph Studio | Tracing (LangSmith, Langfuse) | langgraph-swagger |
|---|---|---|---|---|
| Nodes and edges | yes | yes | from runs | yes |
| State fields each node reads / writes | no | per run | per run | yes, with file:line |
| LLM / tool / HTTP calls inside a node | no | per run | per run | yes, every call site and its call chain |
| Sub-graphs invoked from inside a node | no | partly | per run | yes |
| Where `Command(goto=...)` really goes | no | per run | per run | yes |
| Branch conditions on edges | no | no | no | yes |
| Needs a run, an API key or a server | no | yes | yes | no |
| Says what it could not see | no | no | no | yes (Coverage) |

Tracing shows what one request did. This shows everything the code can do, including paths no request has taken yet. They work well together.

## Requirements

- Python 3.10 or newer (tested on 3.10, 3.12 and 3.13)
- LangGraph 1.x (tested on 1.0 and 1.2)
- Developed and tested on macOS. It is pure Python with no native code, so Linux and Windows should work, but they are not tested yet; reports are welcome. The page works in any current browser.

The package itself has no dependencies. It runs inside your project's environment because it has to import your graph.

## Quickstart

### Download the app (macOS)

No terminal needed. The app is a native macOS window (since v1.4.0): a real folder dialog (`⌘O`), and you can drop a project folder on the window or on its Dock icon. It installs what it needs on first launch.

1. Download [LangGraph-Swagger-macOS.zip](https://github.com/WontaeKim89/langgraph-swagger/releases/latest/download/LangGraph-Swagger-macOS.zip), unzip it and move `LangGraph Swagger.app` to Applications.
2. Open it. The app is not signed with an Apple Developer ID, so macOS blocks the first launch once (see below).
3. Click **폴더 열기 / Open folder**, pick your LangGraph project, and the map appears.

On the first launch it installs [uv](https://docs.astral.sh/uv/) into `~/.local/bin` if it is missing and installs langgraph-swagger with `uv tool install` (a notification shows while it works, about a minute). After that it checks for an update at most once a day.

**First launch on macOS 15 and later.** Double-clicking shows "‘LangGraph Swagger’을(를) 열지 않음" with only **휴지통으로 이동 / Move to Trash** and **완료 / Done**. Right-click → Open no longer gets past it. Do this once:

1. Click **완료 / Done**.
2. Open System Settings → Privacy & Security, scroll to Security, and click **그래도 열기 / Open Anyway** next to "Mac을 보호하기 위해 ‘LangGraph Swagger’을(를) 차단했습니다".
3. Confirm with your password or Touch ID, then **열기 / Open**.

On macOS 14 and earlier, right-click the app → Open → Open also works.

**Or skip the warning entirely** with one line in Terminal. It installs uv and langgraph-swagger and puts the app in `~/Applications`: it downloads the same app from the latest release with `curl` (a file `curl` downloads is not quarantined, so macOS does not ask), or builds a simple launcher on your Mac if the download fails. No Xcode needed. Run the same line again to update:

```bash
curl -fsSL https://raw.githubusercontent.com/WontaeKim89/langgraph-swagger/main/install.sh | sh
```

In v1.5.5 and v1.5.6 the app was called "LangGraphSwagger.app" (no space). `install.sh` and the app's own update replace it with `LangGraph Swagger.app`: the old bundle is removed only if its bundle id is ours, a Dock item is moved to the new app, and recent projects and settings stay where they were (`~/Library/Application Support/langgraph-swagger/`).

![The app: drop a project folder or open a remote repo, recent projects with their build state](assets/app-home.png)

What the app does:

- **Opens a project the way you have it at hand.** Drop the folder on the window or on the Dock icon, pick it with **폴더 고르기** (`⌘O`) or **파일 ▸ 최근 프로젝트**, or type or paste a path (`~` works) and press Enter. A wrong path is explained under the field. The project screen appears at once and shows each step (folder, files, graph, build) with the time spent.
- **Opens a remote repo by its address**, without cloning it yourself. Click **원격 레포 열기**, or paste a git address into the path field: `owner/repo` (GitHub), `https://github.com/owner/repo`, or ssh including host aliases (`git@github-work:owner/repo.git`). The app checks it with `git ls-remote` (if that needs a login, the GitHub login below runs right there), lists the branches with the default one selected, and makes a shallow clone (`--depth 1`, one branch) into the app folder, never into your folders. Then it checks for LangGraph, installs the dependencies with `uv` only if LangGraph is there, and builds the map. The project works like [remote mode](#map-the-remote-branch-새로고침) from then on (새로고침 fetches the branch). Its card shows the address and the branch; **로컬 폴더로 클론** on the card makes a full clone where you choose and opens it.
- **Stops at the door when there is no LangGraph.** Before the project screen opens (a folder, a drop, a recent project, `lgs app <path>`, or a fresh clone), a quick static look, no imports and no installs, checks for `langgraph.json`, a dependency file naming `langgraph` (pyproject.toml, requirements*.txt, setup.cfg/py, Pipfile, uv.lock, poetry.lock), or Python code that imports `langgraph` or builds a `StateGraph`. Comments, READMEs and JavaScript do not count. If none is found the home screen says so, with what was checked, and nothing is installed (a clone is deleted again). **그래도 열어보기** opens a local folder anyway, for graphs the static look cannot see.

![No LangGraph found: the home screen says what was checked and installs nothing](assets/app-no-langgraph.png)

![Open a remote repo: the address is checked with git ls-remote, then pick the branch](assets/app-remote-open.png)
- **Finds the graph and your project's Python** the same way `lgs` does (below). If the project has no virtualenv, it offers **uv 로 환경 만들기** (creates `.venv` and installs your dependencies) or lets you pick an existing `.venv`, even one in another checkout. If no graph is found, or the import fails, it shows the candidates to pick from and the traceback with the failing line in red.

![Import error: the traceback with the failing line in red, rebuild or switch graph and Python](assets/app-import-error.png)

- **Picks the Python on purpose when it makes the environment.** Left alone, `uv` takes the newest Python on the machine, and on a fresh machine that can be a release so new that packages like `grpcio` have no wheels yet, so uv compiles them from source for 10+ minutes. When the app creates `.venv` (a repo opened by URL, or **uv 로 환경 만들기**) it uses the project's `.python-version` if there is one, otherwise the version its `requires-python` allows with the broadest wheel coverage: 3.12 first, then 3.13 and 3.11, and newer ones only when the project requires them. It runs `uv sync --python <version>` (uv downloads that Python if it is missing), first with `--no-build` so nothing compiles silently; if a package has no wheel the log names it and a second run allows the build. While uv compiles, the screen says which package and offers **Python 3.x 로 다시**; after 10 minutes (`LGS_SYNC_TIMEOUT` seconds) the install stops with an error card that offers the other versions. The project card shows the version and, on hover, why it was chosen. A `.venv` you already have is never touched.

![uv is compiling grpcio for the pinned Python: the app says so and offers other versions](assets/app-python.png)

- **Tells you when reading files stops.** All file work runs in a separate process. If a step makes no progress for 10 seconds (typically a project in an iCloud-synced Desktop or Documents folder whose files are not downloaded yet), it says so, names the file it is stuck on, and offers retry or cancel. Cancel stops that process.

![File reading stopped: the file it is stuck on, with retry, cancel or keep waiting](assets/app-stalled.png)

- **Rebuilds on save.** It watches the project's `.py` files and redraws the map a moment after you save; the page keeps the selected node, and a small bar at the bottom shows the rebuild.
- **Publishes for the team** with one button: it runs `lgs publish -y --no-open` (see [Share it with your team](#share-it-with-your-team-github-pages)) in a side panel with the live log and ends with the Pages URL to copy. It needs `gh` logged in.
- **Remembers recent projects** as cards: graph count, Python version and environment, last build, whether it is published. Hover a card to open, rebuild, show it in Finder or remove it. Removing a project also clears what the app cached for it, so opening it again builds a fresh map: the hidden map checkout (and its `git worktree` entry), the app's own clone of a URL-opened repo with its `.venv`, and the generated `index.html` and `model.json` in the project's `.langgraph-swagger/`. Your code, `.venv`, `.git` and `.langgraph-swagger/build.json` (the remembered graph choice) are left alone.
- **Checks for updates** from the footer (the app also upgrades itself once a day).
- **Light by default**, with **라이트 / 다크 / 시스템** in the footer and in the project menu. The choice is remembered (in the app folder) and the map page follows it.
- **종료 / Quit** in the window, `⌘Q` or Quit from the Dock stops the local server. The window remembers its size and place.

### Map the remote branch (새로고침)

Your local folder is often not what the team has merged. Switch the header to **원격** and the map follows `origin/<branch>` instead of your working copy. 새로고침 (`⌘R`) fetches the branch and redraws the map from its newest commit. The header shows which commit you are looking at, for example `origin/dev · a1b2c3d · 3분 전 · 원격과 같음`, and every 5 minutes it checks the remote again and shows `새 커밋 N개` when there is something new.

![Remote mode: origin/<branch>, the commit, and a dot when the remote has new commits](assets/app-remote.png)

While it fetches and redraws, the old map is dimmed and does not take clicks, and the header buttons that would start something else (원격/로컬, branch, 다시 빌드, 팀에 게시) are off. A card in the middle shows the step (가져오는 중 → 체크아웃 → 분석 → 그리기), the time so far, a progress bar that uses the last build's duration, and the commit range (`c63ce98c → f4811eea`). **취소** really stops git or the build; `Esc` asks first. If it fails, the error is shown in the same card with **다시 시도** and **이전 지도 보기**. If you cancel after the fetch, the map stays on the commit it was drawn from and the header says so (`지도는 c63ce98`) instead of `원격과 같음`; the next 새로고침 redraws it even when the remote has nothing new. A plain rebuild of a map that is already on screen uses a lighter dim.

![Fetching origin/dev: the map is dimmed, the card shows the step, elapsed time and commit range](assets/app-lock.png)

The app never pulls into the folder you opened. That folder may be on a feature branch or have unsaved work, and pulling `dev` into it would merge into your work or stop on a conflict. Instead each project gets a hidden checkout used only for the map, in the app folder (`~/Library/Application Support/langgraph-swagger/checkouts/`):

```bash
git worktree add --detach <app folder>/checkouts/<project> origin/<branch>   # first time
git fetch origin <branch> && git checkout --detach --force origin/<branch>    # every 새로고침
```

The map is built from that checkout with your project's own Python, so nothing in your folder changes (a shallow clone is used when a worktree cannot be made). `git worktree list` in your repo shows it; removing the project from the app removes the checkout and its worktree entry too.

Click the branch chip to set things up:

- **No remote yet:** paste the URL (https or ssh, ssh host aliases such as `git@github-work:owner/repo.git` work), the app tests it with `git ls-remote` and adds it as `origin`.
- **Pick the branch** from the remote's branches (search, the default branch is marked). The choice is remembered per project.
- **내 작업 폴더도 pull** updates your own folder as well, but only with `git pull --ff-only` and only when the folder is on that branch and has no uncommitted changes. Otherwise it tells you why it did nothing.
- **로컬** goes back to the working copy, rebuilt on every save as before.

When git cannot reach the repo, the app reads git's error and shows the fix:

- Not logged in (or a private repo that looks "not found"): **GitHub 로그인** runs `gh auth login --web`, shows the one-time code large with a button that copies it and opens github.com/login/device, waits for you to approve, runs `gh auth setup-git` and retries. Without `gh` it offers to install it (Homebrew, or the official binary into `~/.local/bin`).
- SSH `Permission denied (publickey)`: switch this remote to HTTPS and log in, or follow GitHub's guide to add your key. The app does not touch `~/.ssh`.
- The app stores no tokens; `gh` and git's credential helper keep them. Every git call runs with prompts disabled, so a missing login fails fast instead of hanging.

### Read the code

Every `file:line` in the map (node functions, LLM and tool calls, routes, tools, entry points, coverage rows, "built at", prompts and output schemas) has a **코드** button next to it (an icon-only button in dense tables; the tooltip says which file and line). It opens a read-only code view at that line: a file tree of the project (git-ignored files, `.venv`, `node_modules` and `__pycache__` hidden), tabs, line numbers and Python highlighting. `⌘P` finds a file by name, `⌘F` searches inside the file, and the header links open the file in VS Code at the same line or show it in Finder. **코드 보기** in the header opens it without a line. In remote mode it shows the map checkout's files and says so above the code.

![The map inside the app: one header, and a 코드 button next to every file:line](assets/app-map.png)

![Code view opened from an LLM call in the map, at the exact line](assets/app-code.png)

Files over 1.5 MB are not rendered. The server only serves files inside the project folder (paths and symlinks that resolve outside it are refused).

### Ask about the screen (AI chat, app only)

**화면에 묻기** (bottom right, or `⌘K`) opens a small chat next to the map. It knows what you are looking at: the view, the graph, filters, the items on screen and the selected or hovered node. So "where does this go after it?" works without naming the node. Answers are checked against the map with read-only tools, cite `file:line`, and mark anything unconfirmed as a guess. The AI can paint a path on the map (one click or `Esc` clears it), move to a node, and offer a view or a line of code as a button. Node names in an answer glow on the map when you hover them and open when you click them.

![The chat next to the map, answering about the selected node with a tool it called](assets/app-chat.png)

- **Engine**: your own Claude Code, logged in with your Claude account (no API key). The chat checks `claude auth status`; when you are logged out, **Claude 로 로그인** runs `claude auth login` and you finish in the browser. When Claude Code is not installed, the chat shows how to install it. The app never reads or stores Claude credentials.
- **Cost**: questions run on your subscription's Agent SDK monthly credit (it is programmatic use of Claude Code). Sonnet is the default; Opus is in the model menu, remembered per repo.
- **What it can do**: one `claude` process per open repo, with every built-in tool turned off (no file writes, no shell, no web). It may only call `lgs mcp`, a local server with map queries (`get_node`, `find_path`, `who_uses_tool`, `state_field_usage`, `search`), `read_source` and the screen tools (`highlight`, `focus`, `open_view`, `show_code`).
- **소스 읽기 허용**: asked once per repo on the first chat (suggested on for public GitHub repos, off for anything else). On: the AI reads only the lines it asks for, at most 200 at a time, inside the repo. Off: it answers from the map structure alone and no code is sent. Change it in the chat's `⋯` menu.
- **History**: conversations are kept per repo (clock icon; `⌘N` starts a new one). Removing a repo from the recent list also deletes its chats and their Claude Code sessions.
- Layouts: floating (drag the header, resize from the edges), docked right (the map shrinks), or one line. The last one is remembered.
- Drag a node from the map into the input, right-click a node, or type `@` for node, tool and state names.
- Without Claude Code nothing else changes: building and browsing maps never use an LLM.

| Key | In the chat |
|---|---|
| `⌘K` | Open or close |
| `Enter` / `⇧Enter` | Send / new line |
| `Esc` | Stop the answer, then clear the AI's marks on the map, then close. With the chat closed, `Esc` works as before |
| `⌘N` | New conversation |

The server listens on `127.0.0.1` only, on a random port. Its settings and log (`app.log`, which also records every folder pick, drop and open with its result) are in `~/Library/Application Support/langgraph-swagger/`.

The same page works without the app, in a browser, on any OS: `lgs app` opens the installed macOS app if there is one, otherwise Chrome or Edge in app mode, otherwise your default browser. In a browser the folder dialog is shown by the server (on macOS a panel that comes to the front even when the server runs in the background; the page says when it is open and can cancel it). A browser never tells a page where a dropped folder is, so a drop there is matched by name against recent projects and Spotlight, and opens the folder dialog when that is not enough. Linux and Windows are untested; the folder picker uses zenity, tkinter or PowerShell there.

### Command line

Install once:

```bash
uv tool install git+https://github.com/WontaeKim89/langgraph-swagger    # or: pipx install git+...
```

Update later with `uv tool upgrade langgraph-swagger` (or `pipx upgrade langgraph-swagger`).

Then, in any LangGraph project folder:

```bash
lgs            # build the map and open it in your browser
lgs publish    # done: the team URL is live, printed and opened (see below)
```

`lgs` finds the graph, builds the map with your project's Python and opens it in the browser. What it does:

- **Finds the graph without importing anything.** It reads `langgraph.json` if there is one, otherwise it looks for `X = builder.compile()` at module level and functions with no required arguments that return a compiled graph or a `StateGraph`. Names like `create_*graph`, `build_graph`, `get_graph` win, then the graph with the most nodes. The other candidates are printed; pick one with `lgs app.graph:build_graph`.
- **Uses your project's Python**: `LGS_PYTHON` if set, otherwise `.venv/` or `venv/` (in the project or a parent up to the repo top), `$VIRTUAL_ENV`, `uv run --python <version>` when there is a `uv.lock` (the version is picked as in the app: `.python-version`, else 3.12 or the closest one `requires-python` allows), and finally the Python `lgs` runs on. Your project does not need langgraph-swagger installed.
- **Maps your HTTP entry point** when exactly one FastAPI app (or router) file imports the graph module (`--import` is added for you).
- **Remembers the choice** in `.langgraph-swagger/build.json`, so the next `lgs` rebuilds the same graph. Pass a target again to change it.
- Defaults: `--root` is the current folder (or the first parent that is not a Python package), `tests/`, `scripts/` and virtualenvs are left out, and your app's logging is silenced while it imports. Add `--no-open` to skip the browser. Any `build` option below can follow the target.

Other commands pass through: `lgs serve --open`, `lgs show`, `lgs find ...` are `langgraph-swagger serve --open` and so on.

## Share it with your team (GitHub Pages)

One command sets up a GitHub Actions workflow that rebuilds the map on every push to your branch and publishes it at `https://<owner>.github.io/<repo>/`. Live example: [wontaekim89.github.io/lgs-demo](https://wontaekim89.github.io/lgs-demo/), the map of [WontaeKim89/lgs-demo](https://github.com/WontaeKim89/lgs-demo) (this repo's `examples/demo_agent`), set up with nothing but `lgs publish`.

```bash
lgs publish                     # in the repo; or: lgs publish ~/code/my-agent
lgs publish --branch dev        # follow dev instead of the default branch
lgs publish --repo owner/name   # name the GitHub repo yourself (or set LGS_REPO=owner/name)
```

The GitHub repo comes from `origin`: `https://github.com/...` (with or without `user@`), `git@github.com:...`, `ssh://...`, and SSH host aliases such as `git@github-work:owner/repo.git`, where `~/.ssh/config` maps the alias to `HostName github.com` (the usual setup for separate personal and work accounts). Aliases are resolved with `ssh -G`, honoring `GIT_SSH_COMMAND` and `core.sshCommand`. Pushes still go through `origin` as is, and every `gh` call names the repo explicitly.

1. It finds the graph and the GitHub repo, shows what it will do and asks once (`-y` skips the question).
2. It commits `.github/workflows/langgraph-swagger.yml` on a new branch, opens a PR and merges it (`--no-merge` leaves the PR open; `--direct` commits to your current branch and pushes instead; if the workflow is already there it just starts a rebuild). With `gh` logged in it also turns Pages on with Source: GitHub Actions. If branch protection blocks the merge, it turns on auto-merge, prints why and the PR link, and stops.
3. It follows the workflow run, waits (up to 10 minutes) until the Pages URL serves the new build, then prints the URL on its own line and opens it in your browser (`--no-open` only prints it). Without Pages it prints and opens the run instead, where the map is the artifact.

From then on every push to the branch rebuilds the map; the page header shows the repo, branch and commit it was built from.

Without `gh`, it prints the two steps to do by hand: Settings → Pages → Source: **GitHub Actions**, and (only if importing your graph needs env vars) a repo secret `LGS_ENV`. To only write the workflow file, with no network and no commit, use `lgs init-ci [--branch dev]`.

**Plans.** Pages is free for public repos. A private repo needs a paid plan (Pro, Team or Enterprise), and on Pro and Team the Pages URL is public to anyone who has it; only Enterprise Cloud can restrict it to repo members. Without Pages, every run still keeps the map as the `langgraph-swagger` artifact (Actions → the run → Artifacts, a zip with `index.html`), and the deploy job is allowed to fail.

**No LLM keys.** The build imports your graph but never calls a model. If a module reads settings at import time (`os.environ["OPENAI_API_KEY"]`, a pydantic `Settings()`), put dummy `KEY=value` lines in a repo secret named `LGS_ENV` and uncomment `env-file: ${{ secrets.LGS_ENV }}` in the workflow. They are written to `.env` and exported before the import.

The workflow uses the action in this repo, which you can also call from your own workflow:

```yaml
- uses: actions/checkout@v7
- id: map
  uses: WontaeKim89/langgraph-swagger@v1
  with:
    target: app.graph:build_graph   # default: auto-detect, as `lgs` does
- uses: actions/upload-pages-artifact@v5
  with:
    path: ${{ steps.map.outputs.site-dir }}
```

| Input | Default |
|---|---|
| `target` | auto-detect |
| `working-directory` | `.` (the folder with `pyproject.toml` or `requirements.txt`) |
| `python-version` | what the project asks for (`.python-version`, `requires-python`), else the runner's 3.12 |
| `install` | `uv sync --frozen` with a `uv.lock`, else `pip install -e .` or `-r requirements.txt` into `.venv` |
| `env-file` | none; dotenv text, usually `${{ secrets.LGS_ENV }}` |
| `exclude` | `tests scripts .venv venv` (space-separated) |
| `mermaid` | `true`: mermaid.js is inlined, so the page needs no CDN |

## Install into a project (advanced)

To run it with a specific environment instead, install it there and call `build` directly:

```bash
pip install "git+https://github.com/WontaeKim89/langgraph-swagger"
langgraph-swagger build my_agent.graph:create_graph --root .
open .langgraph-swagger/index.html        # Linux: xdg-open, Windows: start
```

`my_agent.graph:create_graph` is `module:attribute`, where the attribute is a compiled graph, a `StateGraph`, or a function with no required arguments that returns one. The map is written to `.langgraph-swagger/` in your project (`model.json`, `index.html`, `build.json`). The folder ignores itself in git.

Try it on the example agent in this repository:

```bash
git clone https://github.com/WontaeKim89/langgraph-swagger && cd langgraph-swagger
uv sync
uv run langgraph-swagger build demo_agent.graph:create_graph --root examples --import demo_agent.api
uv run langgraph-swagger serve --dir examples/.langgraph-swagger --open
```

Useful `build` options:

| Option | What it does |
|---|---|
| `--import my_app.api` | Also import your API routers, so HTTP routes are mapped to the graph input |
| `--exclude tests --exclude scripts` | Leave paths out of the coverage sweep |
| `--dir PATH` | Write the map somewhere else |
| `--out map.html` / `--json map.json` | Extra copies of the page or the model |
| `--mermaid-js ./mermaid.min.js` | Inline Mermaid for offline or air-gapped use (the default loads it from a CDN) |
| `--quiet-target-logs` | Silence your app's logging while it imports |
| `--no-chdir` | Do not `chdir` into `--root` before importing (the default does, so `.env` files load) |

## Serve it from your agent's server (`/agent-docs`)

Like FastAPI's `/docs` for HTTP routes, the map can live next to your API:

```python
from langgraph_swagger.integrations.fastapi import mount_agent_docs

mount_agent_docs(app, graph=get_graph)   # then open http://localhost:8000/agent-docs
```

- `graph` is the compiled graph, or a function that returns it when the graph is built later (for example in a lifespan handler).
- The map is built from the live graph on the first request (a few seconds) and cached for the process. `?refresh=1` rebuilds; `--reload` restarts it anyway. `/agent-docs/model.json` returns the raw model.
- Your app's own routes are mapped as entry points, no `--import` needed.
- It is **off when `ENV`, `APP_ENV`, `ENVIRONMENT` or `STAGE` is `prod`/`production`**, unless you pass `enabled=True`. Use `dependencies=[Depends(your_auth)]` to put it behind your existing auth. The page exposes your agent's internal structure (node names, state fields, prompts, backend paths), so treat it like an admin page.
- Plain Starlette apps work too. Other options: `path=`, `root=`, `exclude=`.

## What the page shows

- **Map**: the flow per graph. Every node is the same rounded card; a coloured dot before the name gives its main kind (LLM blue, Decision green diamond, Tool teal, HTTP orange, HITL magenta with a tint, sub-agent violet) and chips count its calls (LLM n, EMB n, DEC n, Tool n, HTTP n, HITL, → sub-agents). Edges: always = solid, conditional = dashed with the branch key, `Command(goto)` = thick magenta. The legend above the flow counts each kind and is a filter. Hover a node for a summary with the first paragraph of its docstring (or the comment above the `def`); click it to focus: the node, the nodes right before and after it and the edges between them stay, everything else dims, and the outgoing edges flow toward the next node. Click empty canvas or press `Esc` to go back to the whole graph. Zoom with −/+, ⌘ + wheel, or Fit. Drag empty canvas to move around (the trackpad scrolls as before). Drag a node to move it out of the way; its edges follow it and the next visit to the same graph at the same commit keeps it there (saved in the browser). **레이아웃 초기화** in the zoom bar puts every node back. A press that moves less than a few pixels is still a click.
![Legend filter on Sub-agent: the dispatching node and the sub-agent cluster, with the hover card](assets/map-legend.png)

- **Sub-agents**: graphs a node runs from its own code (`graph.ainvoke` inside a node, e.g. a supervisor dispatching to specialist agents) hang off that node as a cluster of cards joined by a dashed **invokes** edge; nodes that dispatch to the same set share one cluster. Each card shows the sub-agent's node, LLM and tool counts. Click a card for where it is invoked from, then **Expand inline** to draw its nodes inside the cluster, or **Open map** to jump to it. **Expand sub-agents** opens all of them.
![A sub-agent expanded inline, with its panel: invoked from dispatch, its nodes and counts](assets/map-subagents.png)

- **Node panel**: reads, writes and in-place mutations; every call with model name, `with_structured_output` schema, bound tools and referenced prompts; the call chain down to the line; outgoing routes with the `if` conditions that lead to each one.
- **State**: every field with type, reducer, default, and the nodes that read and write it.
- **Tools**: one row per tool you can scan: a kind tile (HTTP, registry, local), the name with its argument signature (`get_quote(product, age?)`, `?` = optional), the first line of its description, the endpoint it reaches and the agents that use it, each with its own colour. Filter by kind or by agent (**Unused** lists tools nobody binds or calls) or type in the filter box; global search opens the tool. Click a row (or press Enter) for the details: the full description the model sees, every argument with its type, required/optional/default and description (from the schema, `Annotated[..., "doc"]` or the docstring's Args/Parameters section; injected arguments are marked), the full endpoint, and per agent the nodes that bind it (offer it to a model) and call it. **Expand all** opens every row.
![Tools: one row per tool with kind, signature, endpoint and agents; a row opened to its arguments and nodes](assets/tools.png)
- **Model calls**: every call site, in tabs: 전체 / LLM / Embedding / Decision. LLM rows show the prompt constants (click one for its text and where it is defined) and the output: the `with_structured_output` class with its fields, the bound tools, or text. Embedding rows show the client and model. Decision rows show classifier calls (models that score choices instead of writing text, such as a `/v1/systemone` endpoint): method, labels and the function. A decision call is counted once, not again as HTTP.
![Model calls, LLM tab: a prompt expanded with its text and definition](assets/model-calls.png)
![Model calls, Decision tab: the classifier call with its method and labels](assets/model-calls-decision.png)
- **Human-in-the-loop** and **HTTP endpoints**: every `interrupt()` site and every backend endpoint, grouped by graph and node. Open them from the left sidebar or the stat cards.
- **Entry points**: HTTP routes, the graph call they make and the state fields they set.
- **Coverage**: what is missing from the map (see below).

Long lists end in a `+N` chip that expands in place. Long descriptions expand on click.

### Keyboard

| Action | macOS | Windows / Linux |
|---|---|---|
| Toggle the graph list (left) | `⌘B` | `Ctrl+B` |
| Toggle the node panel (right) | `⌥⌘B` | `Ctrl+Alt+B` |
| Hide or show both, so the map takes the full width | `⌘\` | `Ctrl+\` |
| Search | `/` | `/` |
| Close search or the Ask box, leave focus mode, then go back one screen | `Esc` | `Esc` |
| Back to the previous screen (also the mouse back button) | `⌘[` | `Ctrl+[` |

### Decision models and other custom model calls

Decision calls are found by name: a project function whose module or class looks like a classifier client (`decision`, `classif`, `systemone`) and whose name is a decision verb (`choose`, `choice`, `noyes`, `score`, `classify`, `decide`, `ask`), or an HTTP call to a `/systemone`, `/decision` or `/classify` URL. When your client is named differently, list it in `pyproject.toml` (patterns match `module.qualname` of a project function, or an HTTP URL):

```toml
[tool.langgraph-swagger.model_calls]
decision = ["agent.services.d3_client.*", "*systemone"]
llm = ["agent.services.gateway.complete"]
embedding = ["agent.services.vectors.embed_*"]
```

## Use it from a coding agent

Every item on the page has a ref, and the CLI prints the same facts the page shows, as markdown:

```bash
langgraph-swagger show                                 # graphs, totals, coverage
langgraph-swagger show lgs://graph/main                # flow: nodes, edges, branch conditions
langgraph-swagger show lgs://node/main#supervisor      # reads, writes, calls, routes
langgraph-swagger show lgs://field/MainState.final_answer
langgraph-swagger show lgs://tool/get_quote
langgraph-swagger find final_answer                    # search
langgraph-swagger show all > map.md                    # the whole map in one file
```

This works with any agent that can run a command or read a file.

### Claude Code

```bash
langgraph-swagger install-claude --hook    # adds .claude/skills/langgraph-swagger and a UserPromptSubmit hook
langgraph-swagger serve --open
```

![Ask Claude: the question and the exact context Claude Code will receive](assets/ask-claude.png)

On the page, **Ask Claude** on a node, field, tool or graph opens a box that shows the exact context Claude Code will receive. Sending it appends the question to `.langgraph-swagger/inbox.jsonl`. On your next prompt the hook adds it to the conversation, so "look at what I just sent" is enough. Without the hook, `langgraph-swagger inbox` prints it. If you open `index.html` directly instead of using `serve`, the button copies the ref and the `show` command to paste.

After the agent changes code, **Re-analyze** on the page (or the command saved in `build.json`) rebuilds the map, and open pages show a reload banner.

| Command | What it does |
|---|---|
| `build <module:attr>` | Analyze the graph and write the map |
| `show [summary\|graphs\|llm\|audit\|all\|<ref>\|<name>]` | Print part of the map as markdown |
| `find <text>` | Search nodes, state fields, tools and calls |
| `serve [--open] [--port]` | Host the page on localhost with Ask Claude and Re-analyze |
| `inbox [--peek\|--all\|--hook]` | Read what the page sent |
| `install-claude [--hook] [--dir]` | Install the Claude Code skill, and optionally the hook |
| `watch [--branch dev] [--checkout] [--setup CMD]` | Rebuild the map whenever a remote branch moves |

Refs:

```
lgs://graph/<graph>
lgs://node/<graph>#<node>
lgs://field/<StateSchema>.<field>
lgs://tool/<tool>
lgs://audit/<section>
```

## Keep the map current

`watch` follows a branch and rebuilds the map whenever it moves, for example after every merge to `dev`. Give it a checkout that exists only for the map, so it can move that checkout freely:

```bash
git worktree add --detach ../my-agent-map origin/dev
langgraph-swagger build my_agent.graph:create_graph --root ../my-agent-map
langgraph-swagger serve --dir ../my-agent-map/.langgraph-swagger --live &
langgraph-swagger watch --dir ../my-agent-map/.langgraph-swagger --branch dev --checkout --setup "uv sync --frozen"
```

Every `--interval` seconds (default 300) it fetches `origin/dev`. When the commit changed it moves the checkout there, runs `--setup` if a lock file or `pyproject.toml` changed, and rebuilds. With `serve --live`, open pages reload by themselves and the header shows which commit the map is from. It refuses to move a checkout that has uncommitted changes. `--once` does a single check, for cron or CI.

## Coverage report

![Coverage: every LLM-like call site in the source, and whether the map reached it](assets/coverage.png)

The map is only useful if it says what it missed. An independent sweep reads every source file and compares it with the analysis:

- **Call sites**: every `.invoke / .ainvoke / .stream / .batch / ...create(...)` in the source and whether the analysis reached it from the graph. Unreached model-like calls are listed first.
- **Graph definitions**: every `StateGraph(...)` and whether it was mapped, built at runtime but not linked, or never imported.
- **Unresolved**: calls the analyzer saw but could not classify, and state passed into code it could not follow.
- **Unreachable nodes**: nodes with no edge, branch or `Command(goto)` leading to them.
- **State fields**: unused, read but never written, written but never read, or accessed but not declared.
- Unused tools, route files that were not imported, and call chains cut by `--max-depth`.

## How it works

1. The target is imported, in a build process of its own. The map is read from live graph objects, and importing runs your module-level code, so many agents build their LLM client right there (`llm = AzureChatOpenAI(...)`). Those constructors only check that a key *exists*; they do not call out. So before importing, the build process (and only it) loads your `.env` if there is one, fills well-known SDK variables that are still unset with obvious placeholders (`OPENAI_API_KEY`, `AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_ENDPOINT=https://lgs-placeholder.invalid`, `ANTHROPIC_API_KEY`, `GOOGLE_API_KEY`, LangSmith, Cohere, Mistral, Groq and others; tracing is forced off), and blocks outbound network, so import-time code that does try to connect fails at once instead of hanging. Values you set always win. The build log lists the placeholder names, never values. A recorder on `StateGraph.__init__` remembers where each builder is created. Nothing else in your code is patched, and the graph is never run.
   If the import fails anyway (often a project's own required setting, e.g. `agent-litellm-base-url` read through its config class), the build tries once more in a fresh process where every unset config-looking key (`*_URL`, `*_KEY`, `*-model-name`, ...) that *your project code* asks for answers with a fake value; libraries and flags such as `DEBUG` or `ENABLE_X` keep the real environment, network stays blocked. If that works the map is a normal live map with a small note listing the filled names.
   If even that fails, the map is drawn by static analysis instead: `StateGraph` builders, `add_node` / `add_edge` / `add_conditional_edges`, the node functions and the state keys they read and return, and LLM / tool / HTTP / interrupt calls guessed from the node functions and the project functions they call, all from source text. The page then shows "정적 분석 모드" with the exact cause in one line and the full traceback folded under it. The error screen appears only when even the source has no graph.
2. The compiled graph gives nodes, edges, branches and the state schema. Node callables are unwrapped (bound methods, `functools.partial`, `RunnableCallable`, `RunnableBinding`, decorators) to the real function, so subclass overrides resolve correctly.
3. Each node function is walked as an AST with abstract values: "this is the state", "this is a chat model bound to these tools", "this is the string `/api/quote`". Names are looked up against the live function (locals, closure cells, globals, function-local imports), and calls into project code are followed with memoisation.
4. Patterns covered: LLM wrappers that hold a chat model, LCEL pipes, `bind_tools` / `with_structured_output` chains, dict registries of executors, closures and `RunnableLambda` wrappers around sub-graphs, lazy module singletons (`_x = None`, built later under `global _x`), instances of classes never seen alive (constructor arguments flow into `self.attr`), callbacks handed to `asyncio.to_thread` / `run_in_executor`, `httpx` / `requests` clients with `base_url`, raw OpenAI / Anthropic SDK clients, recursion, `interrupt()`, `Command`, `Send`.

`examples/demo_agent` uses every one of these patterns.

## Privacy and security

- Building and showing a map calls no LLM and no data leaves your machine. The only network request is the page loading Mermaid from jsDelivr; use `--mermaid-js` to avoid it.
- The app's optional chat sends your question, a JSON summary of what is on screen and the map facts its tools return to Claude through your own Claude Code login. Source lines go only when **소스 읽기 허용** is on for that repo (at most 200 lines per call, inside the repo). To suggest a default, the app asks the GitHub API whether the repo's `origin` is public.
- `build` imports your project, so module-level code runs once, as it would in a test. It does not call your graph, outbound network is blocked while it runs, and missing SDK keys are filled with fake placeholders in that process only.
- `serve` binds to `127.0.0.1` only, refuses to bind elsewhere, and rejects posts from other origins. `lgs app` does the same and also rejects requests whose `Host` is not its own address, or that a browser marks as coming from another site. Its code view serves only files inside the opened project.
- The Claude Code hook only reads a local file. It does not call any model or service.

## Troubleshooting

| Problem | Fix |
|---|---|
| `ModuleNotFoundError` for your package | Run `build` with your project's interpreter (`.venv/bin/python -m langgraph_swagger build ...`) and point `--root` at the folder that contains the package |
| "Missing credentials … `AZURE_OPENAI_API_KEY`" (or another SDK key) | Fixed in v1.5.2: the build fills placeholder keys for import, so you need no real secrets. Nothing is ever called with them |
| The page says "정적 분석 모드" | Importing your project failed even with fake config values, so the map comes from source text only (call chips are guesses). The banner shows the cause; "전체 오류 보기" has the traceback. Common causes: a package missing from the environment, a project-specific setting your code checks at import (put any value in `.env`; it is never used for a call), or a network call at import |
| `lgs: blocked network call to <host> from <module>` | That module connects to something while being imported (a config server, Key Vault, a model list). The build blocks all outbound network on purpose; move the call into a function, or accept the static map |
| `lgs publish` says `origin is not a GitHub repo` | `origin` points at a host lgs could not map to github.com (for example an SSH alias missing from `~/.ssh/config`). Check `ssh -G <alias> \| grep ^hostname`, or run `lgs publish --repo owner/name` (or `LGS_REPO=owner/name lgs publish`) |
| The app says "파일 읽기가 멈춰 있습니다" | The project is in an iCloud-synced folder and some files are not downloaded. In Finder, right-click the folder → Download Now, or move the project out of Desktop/Documents. `lgs publish` stops with the same message instead of hanging |
| The app does nothing after the first double-click | It may still be installing uv and the package; wait for the notification. The log is `~/Library/Application Support/langgraph-swagger/app.log` |
| 원격 레포 열기 says "저장소를 찾지 못했어요" for a repo you can read | With several GitHub accounts, `git@github.com:` may use the key of an account without access. The dialog tries every `Host` in `~/.ssh/config` whose `HostName` is github.com (and https), shows which account each key is, and offers to open the repo through the one that works. `~/.ssh` is never changed |
| "LangGraph Swagger is damaged" | The zip was changed after download. Download it again, or use the `install.sh` one-liner |
| Clicking 열기 / dropping a folder does nothing (v1.3.0 and earlier) | Those versions opened the folder dialog behind the window, and each try held a connection until the page stopped answering. Update with the `install.sh` one-liner: the native app (v1.4.0) has a real dialog and drop |
| macOS asks "LangGraph Swagger이(가) 데스크탑 폴더의 파일에 접근하려고 합니다" | Allow it once: the app reads the project you pick. Without it, projects in Desktop or Documents cannot be mapped |
| `did not resolve to a compiled LangGraph` | Point the target at the graph, the `StateGraph`, or a factory function, for example `pkg.graph:build_graph` |
| The page shows "Mermaid could not load" | You are offline; download `mermaid.min.js` once and pass `--mermaid-js` |
| A call you know exists is missing | Check Coverage → Call sites and Unresolved, then open an issue with the pattern |
| Huge graph is hard to read | `⌘\` / `Ctrl+\` hides both sidebars; "Actual size" plus scrolling keeps text legible |

## Limits

- It is static analysis over live objects. Paths chosen purely by runtime data (a tool name read from a database, `getattr(obj, name)` with a computed name) show up as dispatch over the known candidates or as unresolved, not as one answer.
- A branch that returns a value read from state is shown as "any mapped destination, decided by `state.<field>`".
- The functional API (`@entrypoint`) and graphs without a `StateGraph` builder fall back to `get_graph()` structure only.

## Contributing

Issues and pull requests are welcome, especially new code patterns the analyzer misses (a minimal example in `examples/demo_agent` is the best bug report).

```bash
uv sync
uv run ruff check src examples
uv run ruff format src examples
uv run langgraph-swagger build demo_agent.graph:create_graph --root examples --import demo_agent.api
```

Repository layout:

```
src/langgraph_swagger/
  analyzer.py      abstract interpretation of functions
  model.py         graphs, nodes, edges, schemas, tools, entry points
  audit.py         independent source sweep and coverage checks
  views.py         markdown views behind `show`, `find` and Ask Claude
  bridge.py        `serve`, the inbox and the Claude Code hook payload
  watch.py         follow a branch and rebuild
  render.py        HTML output
  template.html    the page
  cli.py           commands
  claude_skill.md  skill installed by `install-claude`
examples/demo_agent/  an agent that uses every supported pattern
assets/               screenshots for this README
```

## License

MIT
