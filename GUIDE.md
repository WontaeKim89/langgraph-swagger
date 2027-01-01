# LangGraph Swagger guide

The full reference behind the [README](README.md): install options, the app, the page, the command line, `/agent-docs`, coding agents, how it works, and troubleshooting.

See your whole LangGraph agent on one page: every node, the state fields it reads and writes, every LLM, tool and HTTP call it makes (with the call chain down to the line), the sub-graphs it runs from inside other nodes, and a report of what the map could not see. It reads your code and the live graph objects. It never calls an LLM.

The same map is available as markdown from the command line, so a coding agent (Claude Code, Cursor, Codex, ...) understands the graph exactly as well as you do while looking at the page.

## Contents

- [Why](#why)
- [Requirements](#requirements)
- [Install](#install)
- [The app](#the-app)
  - [Notification center](#notification-center)
  - [Map the remote branch (새로고침)](#map-the-remote-branch-새로고침)
  - [Local mode: is my folder behind?](#local-mode-is-my-folder-behind)
  - [Which merge is this map from?](#which-merge-is-this-map-from)
  - [Read the code](#read-the-code)
  - [Order of decisions (판단 순서, app only)](#order-of-decisions-판단-순서-app-only)
  - [Ask about the screen (AI chat, app only)](#ask-about-the-screen-ai-chat-app-only)
  - [Trace replay (app only)](#trace-replay-app-only)
  - [Run a question (app only, off by default)](#run-a-question-app-only-off-by-default)
  - [Comments, mentions and issues (app only)](#comments-mentions-and-issues-app-only)
  - [Versions (app only)](#versions-app-only)
  - [Regions, offline and team options (app only)](#regions-offline-and-team-options-app-only)
- [Command line](#command-line)
  - [Install into a project (advanced)](#install-into-a-project-advanced)
- [Serve it from your agent's server (`/agent-docs`)](#serve-it-from-your-agents-server-agent-docs)
- [What the page shows](#what-the-page-shows)
  - [Value tags](#value-tags)
  - [Keyboard](#keyboard)
  - [Decision models and other custom model calls](#decision-models-and-other-custom-model-calls)
- [Infra view](#infra-view)
- [Use it from a coding agent](#use-it-from-a-coding-agent)
  - [MCP server (`lgs mcp`)](#mcp-server-lgs-mcp)
- [Keep the map current](#keep-the-map-current)
- [Inspection (자체 점검)](#inspection-자체-점검)
- [Trace gaps and Refactoring](#trace-gaps-and-refactoring)
- [How it works](#how-it-works)
- [Privacy and security](#privacy-and-security)
- [Troubleshooting](#troubleshooting)
- [Limits](#limits)
- [용어 기준 (Terminology)](#용어-기준-terminology)
- [Contributing](#contributing)
- [Credits](#credits)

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
| Says what it could not see | no | no | no | yes (`show gaps`) |

Tracing shows what one request did. This shows everything the code can do, including paths no request has taken yet. They work well together.

## Requirements

- Python 3.10 or newer (tested on 3.10, 3.12 and 3.13)
- LangGraph 1.x (tested on 1.0 and 1.2)
- macOS 12 or later (Apple silicon and Intel), Windows and Linux. The native app window is macOS only; on Windows and Linux `lgs app` opens the same screens in the browser. Every pull request runs the build and the app end to end on `windows-latest` and `ubuntu-latest` with the network blocked (see [폐쇄망 반입](#폐쇄망-반입-closed-networks-windows-linux-macos)).

The package has three dependencies, all pure Python: `truststore` (the OS certificate verifier), `sqlglot` (reads the SQL in your code) and `jedi` with its parser `parso` (go to definition in the Code view). The build runs inside your project's environment because it has to import your graph.

## Install

### Download the app (macOS)

No terminal needed. The app is a native macOS window (since v1.4.0): a real folder dialog (`⌘O`), and you can drop a project folder on the window or on its Dock icon. It installs what it needs on first launch.

1. Download [LangGraph-Swagger-macOS.zip](https://github.com/WontaeKim89/langgraph-swagger/releases/latest/download/LangGraph-Swagger-macOS.zip), unzip it and move `LangGraph Swagger.app` to Applications.
2. Open it. The app is not signed with an Apple Developer ID, so macOS blocks the first launch once (see below).
3. Click **폴더 열기 / Open folder**, pick your LangGraph project, and the map appears.

On the first launch it installs [uv](https://docs.astral.sh/uv/) into `~/.local/bin` if it is missing and installs langgraph-swagger with `uv tool install` (a notification shows while it works, about a minute).

**Updates (since v1.6.2).** The app checks GitHub Releases on launch, every hour and when the window comes back to the front (at most every 10 minutes; one quiet request, offline means no news, never an error). The bottom of the map's sidebar shows the app version and the update state on every view: **최신** (with when it last checked), **업데이트 있음 v1.x.y** with an **업데이트** button, **확인 중**, or **확인 불가** (offline or a closed network) with a re-check button. When the GitHub API answers with its rate limit (60 unauthenticated requests an hour per public IP, which a company network behind one address uses up), the check reads the latest tag from the release page's redirect instead, so the state stays correct. Folded to the icon rail it is one icon with a dot (blue: update or installing, green: up to date, amber: no answer). The home screen's footer shows the same states. The detail card (release title, the first lines of the changelog) opens from there:

- **지금 업데이트** runs the same steps as the `install.sh` one-liner below, inside the app (no Terminal), shows the progress, then restarts the app and reopens the repo you had open.
- The macOS app itself is replaced too, also a copy you moved to `/Applications`. If only the `lgs` package is current and the app window is older (the once-a-day upgrade at launch replaces the package only), the same button is offered.
- **나중에** closes the card; the sidebar keeps showing the new version. While an update installs, the card shows the progress by itself.
- **자동 업데이트** (switch in the card) installs new versions by itself.
- A running build, environment install or chat answer is never cut off: the update waits until it finishes.
- In a browser window (`lgs app` without the macOS app) the card shows the one-liner to copy instead.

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

![The app on first launch: drop a project folder or open a remote repo; until a project is opened, tiles show what each view replaces (hover or keyboard focus plays a short scene, still when the OS asks for reduced motion)](assets/app-home.png)

After the first project, the same panel lists recent projects with their build state.

### 폐쇄망 반입 (closed networks: Windows, Linux, macOS)

**한국어 요약.** 반입할 것은 Release 의 wheel 다섯 개입니다: `langgraph_swagger-<버전>-py3-none-any.whl`(Mermaid·글꼴 포함), 의존성 `truststore-*.whl`(회사 TLS 프록시 인증서를 OS 가 확인하게 함), `sqlglot-*.whl`(코드 안의 SQL 을 읽음), `jedi-*.whl`·`parso-*.whl`(Code 화면의 정의로 이동). 의존성은 모두 순수 Python 패키지이고 사내 PyPI 미러에도 있습니다. 에이전트 프로젝트의 패키지는 평소처럼 uv 가 사내 PyPI 미러(Nexus)에서 받습니다. Windows·Linux 는 `lgs app` 을 띄워 브라우저에서 쓰고, macOS 는 앱 zip 도 함께 반입할 수 있습니다. 지도·State·Components·Entry points·Infra·Inspection(오픈소스 취약점 DB 는 파일로 반입)·Versions·Trace 재생(파일 또는 사내 Langfuse)은 외부 인터넷 없이 동작합니다. 의견·멘션·이슈와 Versions 의 PR 설명은 GitHub, AI 채팅은 Claude/ChatGPT 로그인이 필요합니다.

**github.com reachable, pypi.org not (an internal mirror such as Nexus or Artifactory):** nothing has to be carried in. `lgs` comes from GitHub (git needed), the build tool and the dependencies (`truststore`, `sqlglot`, `jedi`, `parso`) from the mirror.

```bash
export UV_INDEX_URL=https://nexus.example.com/repository/pypi/simple     # PowerShell: $env:UV_INDEX_URL = "..."
uv tool install git+https://github.com/WontaeKim89/langgraph-swagger@v1
```

**github.com not reachable, Windows (PowerShell) and Linux: the wheels**

```bash
# 1. uv itself: copy the uv binary in, or install it from the internal mirror
# 2. lgs from the wheel; no index needed with its dependencies (truststore, sqlglot, jedi, parso) in the same folder
uv tool install ./langgraph_swagger-1.22.1-py3-none-any.whl --offline --find-links .
#    (or take those from the mirror: drop --offline --find-links, set UV_INDEX_URL as in step 3)
# 3. your agent project's packages from the internal mirror (Nexus)
#    (or set it once in pyproject.toml: [[tool.uv.index]] url = "https://nexus.example.com/repository/pypi/simple", default = true)
$env:UV_INDEX_URL = "https://nexus.example.com/repository/pypi/simple"   # PowerShell
export UV_INDEX_URL=https://nexus.example.com/repository/pypi/simple     # bash
cd my-agent; uv sync
# 4. the app in the browser
lgs app            # opens a Chrome/Edge app window (Windows) or the default browser (Linux)
lgs                # or: just build the map of the current folder and open it
```

- `lgs app` serves the same screens as the macOS app at `http://127.0.0.1:<port>/`, on this machine only. Open a project with **폴더 선택** (a folder dialog: PowerShell on Windows, zenity or tkinter on Linux) or by pasting its path into the field under it. A folder dropped on a browser window comes without its path, so the app asks for it with the same dialog.
- App folder: `%LOCALAPPDATA%\langgraph-swagger` (Windows), `$XDG_DATA_HOME/langgraph-swagger` or `~/.local/share/langgraph-swagger` (Linux). Set `LGS_APP_DIR` to move it.
- Keys and tokens (Langfuse keys for trace replay, the GitHub token for comments) go to `secrets.json` in the app folder, readable by the user only (mode 600 on Linux; the per-user `%LOCALAPPDATA%` on Windows). `LGS_SECRETS_FILE` moves it. On a Mac they stay in the Keychain.
- Updates: there is no download from github.com. Bring the new wheels and run `uv tool install --force ./langgraph_swagger-<new>.whl --offline --find-links .`. The sidebar shows **확인 불가 · <reason>** when it cannot reach GitHub (hover or click it for the whole reason, e.g. 인증서 확인 실패 behind a TLS proxy); nothing else waits on it.

**macOS.** The same wheel and `uv tool install`, then `lgs app`. To use the native window, also bring `LangGraph-Swagger-macOS.zip`: unzip it, move `LangGraph Swagger.app` to Applications and allow it once in System Settings → Privacy & Security. With `lgs` already installed, the app uses it.

**What works without the internet.** Checked on GitHub Actions `windows-latest` and `ubuntu-latest` on every pull request with the outbound network cut (Windows firewall default-block; a loopback-only network namespace on Linux; the step fails if a direct `curl` to pypi.org still works) and every page request outside 127.0.0.1 blocked; 38 of 38 steps on each. macOS was checked by hand with a dead proxy. See `.github/workflows/cross-platform.yml`.

| | Windows | Linux | macOS |
|---|---|---|---|
| Install the wheels with `uv tool install --offline --find-links .` | yes | yes | yes |
| `lgs` builds (demo agent, `examples/travel_infra`, a synthetic 54-node project) | yes | yes | yes |
| `lgs app` in the browser: Map, State, Components, Entry points, Inspection, Infra, Versions | yes | yes | yes |
| Trace replay from a `trace.json` file | yes | yes | yes |
| Trace replay by URL from an internal Langfuse | not tested (needs a Langfuse) | not tested | not tested |
| Comments, mentions, bell, issues, PR text in Versions | need GitHub (shows a notice offline; GitLab not supported) | same | same |
| AI chat | needs a Claude Code or Codex CLI login | same | same |
| Update check | shows 확인 불가 | same | same |
| Voice input in the chat | where the browser recognises speech on the device | same | yes (app) |
| Native app window | no (browser) | no (browser) | yes |

## The app

What the app does:

- **Opens a project the way you have it at hand.** Drop the folder on the window or on the Dock icon, pick it with **폴더 선택** (`⌘O`) or **파일 ▸ 최근 프로젝트**, or type or paste a path (`~` works) and press Enter. A wrong path is explained under the field. The project screen appears at once and shows each step (folder, files, graph, build) with the time spent.
- **Opens a remote repo by its address**, without cloning it yourself. Click **원격 레포 열기**, or paste a git address into the path field: `owner/repo` (GitHub), `https://github.com/owner/repo`, or ssh including host aliases (`git@github-work:owner/repo.git`). The app checks it with `git ls-remote` (if that needs a login, the GitHub login below runs right there), lists the branches with the default one selected, and makes a shallow clone (`--depth 1`, one branch) into the app folder, never into your folders. Then it checks for LangGraph, installs the dependencies with `uv` only if LangGraph is there, and builds the map. The project works like [remote mode](#map-the-remote-branch-새로고침) from then on (새로고침 fetches the branch). Its card shows the address and the branch; **로컬 폴더로 클론** on the card makes a full clone where you choose and opens it.
- **Stops at the door when there is no LangGraph.** Before the project screen opens (a folder, a drop, a recent project, `lgs app <path>`, or a fresh clone), a quick static look, no imports and no installs, checks for `langgraph.json`, a dependency file naming `langgraph` (pyproject.toml, requirements*.txt, setup.cfg/py, Pipfile, uv.lock, poetry.lock), or Python code that imports `langgraph` or builds a `StateGraph`. Comments, READMEs and JavaScript do not count. If none is found the home screen says so, with what was checked, and nothing is installed (a clone is deleted again). **그래도 열어보기** opens a local folder anyway, for graphs the static look cannot see.

![No LangGraph found: the home screen says what was checked and installs nothing](assets/app-no-langgraph.png)

![Open a remote repo: the address is checked with git ls-remote, then pick the branch](assets/app-remote-open.png)
- **Finds the graph and your project's Python** the same way `lgs` does (below). If the project has no virtualenv, the map opens anyway from the source text (정적 분석) and the bell's **분석 상태** section gets a **정적 분석 모드 · Python 환경 없음** notice whose **원인 보기** / **환경 설치** offer **uv 로 환경 설치** (creates `.venv` and installs your dependencies) or an existing `.venv`, even one in another checkout. Dependencies come from a `pyproject.toml` with a `[project]` table (`uv sync`), else `requirements.txt`, else the top package (Poetry and other build backends), else each `dependencies` entry of `langgraph.json` (as the LangGraph CLI installs them: a folder's `requirements.txt` or package, or a package name), so example repos and monorepos that keep `requirements.txt` next to the graph install too. If no graph is found, it shows the candidates to pick from. If the import fails, the map is drawn from the source text instead (정적 분석 모드, see [How it works](#how-it-works)); the cause and the full traceback (**전체 오류 보기**) are in the bell, so nothing pushes the map down.

![Import failed: the map is drawn from source text; the bell's 분석 상태 names the missing module, with 전체 오류 보기, 환경 설치 and 다시 분석](assets/app-import-error.png)

- **Picks the Python on purpose when it makes the environment.** Left alone, `uv` takes the newest Python on the machine, and on a fresh machine that can be a release so new that packages like `grpcio` have no wheels yet, so uv compiles them from source for 10+ minutes. When the app creates `.venv` (a repo opened by URL, or **uv 로 환경 만들기**) it uses the project's `.python-version` if there is one, otherwise the version its `requires-python` allows with the broadest wheel coverage: 3.12 first, then 3.13 and 3.11, and newer ones only when the project requires them. It runs `uv sync --python <version>` (uv downloads that Python if it is missing), first with `--no-build` so nothing compiles silently; if a package has no wheel the log names it and a second run allows the build. While uv compiles, the screen says which package and offers **Python 3.x 로 다시**; after 10 minutes (`LGS_SYNC_TIMEOUT` seconds) the install stops. The project card shows the version and, on hover, why it was chosen. A `.venv` you already have is never touched.

![uv is compiling grpcio for the pinned Python: the app says so and offers other versions](assets/app-python.png)

- **Never blocks the map on the environment install.** The import-based map needs the project's packages; the static map does not. When `uv` fails, the map is drawn from the source text and the top bar shows a small label, e.g. **정적 분석 · 의존성 충돌**. It opens the cause, read from uv's log, with actions that fit it:

  | Cause | What the dialog shows | Actions |
  |---|---|---|
  | Dependency conflict (no version set satisfies the pins) | the conflicting requirements in plain words (`langchain-huggingface==0.1.2 needs transformers>=4.39.0`, the project pins `transformers==4.37.2`) and that another Python will not help | install again after editing the file, pick an environment folder |
  | Package needs a source build (no wheel, the build failed or ran out of time) | the packages, and that wheels exist per Python version | install again with source builds from the start (3x the time limit), other Python versions, pick a folder |
  | Python version (`requires-python`, or a package's own check) | the required range and the Python used | only the versions the range allows, pick a folder |
  | Package index unreachable (TLS, proxy, DNS, Nexus, offline) | `UV_INDEX_URL` / `uv.toml`, `HTTPS_PROXY`, the company root certificate in the system store (never turn verification off) | try again, pick a folder |
  | `pyproject.toml` / `requirements.txt` does not parse | uv's parse error | install again after editing, pick a folder |
  | Anything else | the last error line | install again, pick a folder |

  Every dialog keeps the raw uv log (with copy) and **정적 분석으로 계속**. An install started from the dialog runs under a small bar while the static map stays usable; when the next build imports the project for real, the label goes away. The first install is still wheels only (`--no-build`), so the resolver prefers versions that have wheels and nothing compiles silently; the automatic second run allows source builds.

- **Tells you when reading files stops.** All file work runs in a separate process. If a step makes no progress for 10 seconds (typically a project in an iCloud-synced Desktop or Documents folder whose files are not downloaded yet), it says so, names the file it is stuck on, and offers retry or cancel. Cancel stops that process.

![File reading stopped: the file it is stuck on, with retry, cancel or keep waiting](assets/app-stalled.png)

- **Rebuilds on save.** It watches the project's `.py` files and redraws the map a moment after you save; the page keeps the selected node, and a small bar at the bottom shows the rebuild.
- **Opens a known project from its saved map.** When the project was drawn before and no `.py` file changed since (same file count, nothing newer than the saved `model.json`; in remote mode also the same commit), opening it skips the file scan and shows the map behind a short 지도 여는 중 card (the comparison counts the same files the build reads, `.py` and the Infra files). If something changed while the app was closed, the saved map stays on screen and usable while a small bar at the bottom says it is being redrawn and why (`지난 지도 이후 파일 2개가 변경되었습니다 · agent/graph.py`, `분석 대상 파일이 12개 → 13개`, or the new commit), with a thin progress line and × to cancel; the new map takes its place when it is ready. Only a first build shows the full step list.
- **Remembers recent projects** as cards: graph count, Python version and environment, last build. Hover a card to open, rebuild, show it in Finder or remove it. Removing a project also clears what the app cached for it, so opening it again builds a fresh map: the hidden map checkout (and its `git worktree` entry), the app's own clone of a URL-opened repo with its `.venv`, and the generated `index.html` and `model.json` in the project's `.langgraph-swagger/`. Your code, `.venv`, `.git` and `.langgraph-swagger/build.json` (the remembered graph choice) are left alone.
- **Checks for updates**: see the sidebar bottom (above) or the home screen's footer.
- **Light by default**, with **라이트 / 다크 / 시스템** in the footer and in the project menu. The choice is remembered (in the app folder) and the map page follows it.
- **종료 / Quit** in the window, `⌘Q` or Quit from the Dock stops the local server. The window remembers its size and place.

### What's new (업데이트 내역, since v1.38.0)

Click the version at the bottom of the sidebar (`v1.38.0`), the version in the home screen's footer, or **업데이트 내역** in the bell's 업데이트 section to see what each version added (새 기능), improved (개선) and fixed (수정), newest first, with dates. The text ships inside the package (`changelog.json`), so it works offline. After an update the dialog opens by itself once per launch; ✕ or `Esc` closes it for now, **다시 보지 않기** stops it for that version. A fresh install does not open it. The English text is [CHANGELOG.md](CHANGELOG.md), and each GitHub Release uses the same entry as its notes.

### Notification center

Nothing about the project's state is shown as a banner over the screens any more. Every notice goes to the bell in the top bar (next to 종료); only things you must answer (a confirm dialog, the progress of a job you started) stay on the screen, and short toasts still confirm direct actions.

![The bell: 의견·멘션, 업데이트, 동기화·Git and 점검 sections, unread dots, per-item actions](assets/app-notify-center.png)

| Section | What lands there | Actions |
|---|---|---|
| 의견·멘션 | open threads that mention you, other unread GitHub activity on this repo | 의견 열기 |
| 분석 상태 | 정적 분석 모드 and its cause (import error, or why the environment install failed), config keys filled with fake values, graphs that could not be read fully, unresolved points | 전체 오류 보기 / uv 로그 보기, 원인 보기, 환경 설치, 다시 분석, 첫 지점 보기 |
| 업데이트 | a new version, an update that failed (with its log), 업데이트 확인 불가 | 변경 사항, 업데이트, 자세히, 다시 시도, 다시 확인 |
| 동기화·Git | fetch or origin check failed, new commits on the remote, my folder behind origin, auto-apply failed or applied, GitHub unreachable, shallow history (and when older history was fetched) | 원격·브랜치 설정, 최신으로 다시 그리기, 최신 받기, 새 PR 보기 |
| 점검 | the Inspection summary (count by severity), no vulnerability DB or one older than 30 days, a map made by an older app | Inspection 보기, 취약점 DB 가져오기 |
| 기타 | anything else | |

- Only sections with entries are shown, newest first inside each. The number on the bell is the unread count: orange when one of them is a warning, blue when all are information.
- Click a notice to mark it read, or **모두 읽음**. Read state is kept in the app (it survives a restart); a notice whose content changes (a new cause, a newer version) is unread again.
- A notice goes away by itself when its cause does (the next build imports fine, the update succeeds, the folder catches up). One-off events (a failed 최신 받기, an applied merge) stay in the list.
- Everything is computed in the app from what it already knows: no network call of its own, no AI. It works the same in the macOS window and in a browser on Windows or Linux.
- Outside the app (`lgs serve`, GitHub Pages) there is no bell, so the Map keeps its static-mode banner there.

### Map the remote branch (새로고침)

Your local folder is often not what the team has merged. Switch the header to **원격** and the map follows `origin/<branch>` instead of your working copy. 새로고침 (`⌘R`) fetches the branch and redraws the map from its newest commit. The header shows which commit you are looking at, for example `origin/dev · a1b2c3d · 3분 전 · 원격과 같음`, and every 5 minutes it checks the remote again. When something was merged since the map was drawn, the chip names it (`#42 외 2개 새로 머지됨`, hover for the list of PRs) and a **최신으로 다시 그리기** button next to it fetches and redraws.

![Remote mode: origin/<branch>, the commit, and a dot when the remote has new commits](assets/app-remote.png)

While it fetches and redraws, the old map is dimmed and does not take clicks, and the header buttons that would start something else (원격/로컬, branch, 다시 빌드) are off. A card in the middle shows the step (가져오는 중 → 체크아웃 → 분석 → 그리기), the time so far, a progress bar that uses the last build's duration, and the commit range (`c63ce98c → f4811eea`). **취소** really stops git or the build; `Esc` asks first. If it fails, the error is shown in the same card with **다시 시도** and **이전 지도 보기**. If you cancel after the fetch, the map stays on the commit it was drawn from and the header says so (`지도는 c63ce98`) instead of `원격과 같음`; the next 새로고침 redraws it even when the remote has nothing new. A plain rebuild of a map that is already on screen uses a lighter dim.

**New merges are applied by themselves** (Settings ▸ Remote ▸ **원격 새 머지 자동 반영**, on by default, saved for the app). When the 5-minute check finds new commits on the branch, the app fetches and redraws without the dim and the card above: the map you are looking at stays usable, the chip shows a small spinner (`#42 외 1개 반영 중`), and the new map takes its place only when it is drawn, on the same graph, zoom and selection (if that node is still there). After that the chip says `#42 외 1개 반영됨` for a few seconds, with **새 PR 보기** for the list. It waits while you are using the map: a node, sub-graph or drawer is open, a chat answer is coming in, another fetch or build is running, a dialog is open, or you clicked or typed in the last 30 seconds; the chip says `자동 반영 대기` meanwhile. If it fails, the old map stays and the chip says `#42 반영 실패` (hover for the error) with **다시 시도**; it does not try again by itself until more commits arrive. Turn it off to get the old behaviour back (the chip and **최신으로 다시 그리기** only). Local mode never pulls by itself: there it stays `origin/<branch> 보다 N개 뒤처짐` + **최신 받기**. The check interval is `LGS_REMOTE_POLL` (seconds, default 300).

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

### Local mode: is my folder behind?

In local mode the map is your folder as it is. Every 5 minutes (and right after you open the project) the app runs a quiet `git fetch origin <your branch>` (it only updates `origin/<branch>`, never your files) and the chip says `origin/dev 보다 2개 뒤처짐` when the team merged something you do not have, with the PRs in the tooltip. **최신 받기** runs `git pull --ff-only origin <branch>` and the map redraws by itself.

It only pulls when nothing can be lost. With uncommitted changes, with local commits that are not on the remote, or on another branch it does nothing and says why (for example `저장하지 않은(커밋하지 않은) 변경이 있어 pull 하지 않았어요`). A branch that was never pushed shows nothing.

### Which merge is this map from?

The line under the graph title on the Map says what the map was drawn from: the last merged PR (number and title), the first sentence of its description, the branch, who merged it and when (`2026-12-14 10:11 (1시간 전)`), and the commit as small grey text. `이후 커밋 N개` means commits were pushed after that merge without a PR. Click it for the last 10 merges on the branch, each with a link to the PR on GitHub. The line sits on a faint blue-to-teal band (the only gradient on the screen, light and dark) so it reads apart from the cards below. In the app's remote mode it also carries the remote status at the right: `원격과 같음`, `새 머지 2개 · #42 외 1개`, `반영 중 · #42` while new merges are applied, or `반영 실패`.

![The map's source line and the last merges on origin/main](assets/map-version.png)

The list is read from `git log --first-parent` of the code the map was built from, so it works in remote mode, local mode and in a map file opened outside the app (the build writes it into the page). In remote mode a map built by an older version, which has no merge list yet, gets it from the hidden checkout when it is shown, and the title is always the repo's name, never the checkout folder's. Both GitHub merge styles count: merge commits (`Merge pull request #N from ...`) and squash commits (`title (#N)`). When `gh` is logged in, titles, descriptions and who merged come from one GitHub API call during the build, cached per commit in `~/.cache/langgraph-swagger/prs/`. Without `gh`, or when GitHub does not answer within a few seconds, the commit text is used and the map is not held up. A repo opened by URL is a shallow clone, so the app keeps its last 50 commits for this list.

When git cannot reach the repo, the app reads git's error and shows the fix:

- Not logged in (or a private repo that looks "not found"): **GitHub 로그인** runs `gh auth login --web`, shows the one-time code large with a button that copies it and opens github.com/login/device, waits for you to approve, runs `gh auth setup-git` and retries. Without `gh` it offers to install it (Homebrew, or the official binary into `~/.local/bin`).
- SSH `Permission denied (publickey)`: switch this remote to HTTPS and log in, or follow GitHub's guide to add your key. The app does not touch `~/.ssh`.
- The app stores no tokens; `gh` and git's credential helper keep them. Every git call runs with prompts disabled, so a missing login fails fast instead of hanging.

### Read the code

**Code** in the sidebar (`⌘8`, app only) is the project's source, read only: a file tree of the project (git-ignored files, `.venv`, `node_modules` and `__pycache__` hidden) with a name search on top (`↑` `↓` `Enter`; `⌘P` and `⌘⇧F` open the one search box from here too), tabs, line numbers and Python highlighting. `⌘F` searches inside the file (`Enter` / `⇧Enter` or `⌘G` step, `Esc` closes the bar). Clicking a line number marks it. The header links open the file in VS Code at the same line or show it in Finder. In remote mode it shows the map checkout's files and says so next to the project name.

Each node whose function lives in the open file gets a chip on that function's first line (and in the header); the chip opens the node on the Map, inside its sub-graph when it is one. The number next to a file in the tree is how many nodes it holds. Every `file:line` in the map (node functions, LLM and tool calls, routes, tools, entry points, Refactoring items and trace gaps, "built at", prompts and output schemas) has a **코드** button next to it (an icon-only button in dense tables; the tooltip says which file and line); it opens Code at that line, and so does a `file:line` the chat cites. The view keeps its tabs while you move around. `Esc` (or `⌘[`) goes back to the screen you came from. Links: `#tab=code&file=<path>&line=<n>`. Secret files (`.env`, key files, `*.tfvars`, Secret manifests) are refused and key values in other files are masked, as everywhere else in the app. Until v1.35 this was an overlay opened from **코드 보기** in the header; that button is gone.

![The map inside the app: one header, and a 코드 button next to every file:line](assets/app-map.png)

![Code in the sidebar: graph.py at the supervisor LLM call, a node chip on each node function line](assets/app-code.png)

**Go to definition**, as in VS Code (Python files, here and in the code beside the node panel):

- Hold `⌘` (`Ctrl` on Windows and Linux) over a name: it is underlined and a preview of the definition opens. A name that cannot be followed gets no underline.
- `⌘`+click, or `F12` for the name you clicked last or selected, opens the file at the definition and marks the line. Several definitions (two branches of an `if`, an attribute set in several methods) open a list under the line: `↑` `↓` preview, `Enter` or a double click opens, `Esc` closes.
- `⌘`+click on the definition itself, or `⇧F12` anywhere, lists every place in the project that uses it. With a single use it goes straight there. Places with the same name that could not be proven to mean the same thing are listed apart, under **이름만 같은 곳**.
- `⌃-` / `⌃⇧-` (`Alt+←` / `Alt+→` on Windows, `Ctrl+Alt+-` / `Ctrl+Shift+-` on Linux), the arrows above the file and a mouse's back / forward buttons return to the places visited, with the scroll position. When there is nothing to go back to, the mouse button goes to the previous screen as before.
- Libraries installed in the project's environment and the standard library open read only. A library that is not installed is named in a short message. When the code does not say what a name is (a value from untyped data, for example), the message says so and definitions of the same name are offered, labelled as such.

How it works: [jedi](https://github.com/davidhalter/jedi) reads the source as text in a process of its own, started when you first move the mouse over Python code and ended after 10 minutes without a question. Your code and your project's Python are not run, nothing leaves the computer and no AI is used. Only `.py` / `.pyi` files of the project's own environment can be opened outside the project folder.

Files over 1.5 MB are not rendered. The server only serves files inside the project folder (paths and symlinks that resolve outside it are refused), and Python files of its environment for go to definition.

### Order of decisions (판단 순서, app only)

![The decisions of the refund_topic node](assets/readme-logic.webp)

Since v1.55.0. A function that decides something has a **판단 순서 N** button: next to its `file:line` in the node panel, in the node's right-click menu, and as **판단 N** on its `def` line in **Code**, also when it is no node. N is the number of decisions. It opens where the code opens, and **판단 순서 / 코드** switches between the two; `Esc` closes it. A function without a decision has no button.

- **What is a step**: a place where the result or the next step splits. Conditions, regular expressions, `match` cases, decision models, LLM calls, sub-graph calls, project functions that call a model inside, error handling with its own result, and loops that hold one of these. Steps inside a branch are numbered 1.1, 1.2.
- **What a step says**: the condition by its operators only (`score >= MIN_SCORE` reads "score 0.8 이상" with the constant's name next to it), the comment right above it as written, and for every outcome the value it returns, the state it sets, or the number of the step that follows. Names are never used to guess a meaning. A condition that cannot be put this way is shown as code.
- **Opened**: a pattern in pieces with what each piece matches, a decision model's choices and threshold, an LLM's input and output class, where a value comes from, and the code lines. A pattern built at run time says **코드로 확인 못함**.
- **결과** at the top lists the results the code writes out. Click one to dim every decision that is not on a way to it.
- With more than 10 steps the inner ones start folded.
- **What it does not know is said there.** Awaited calls on objects made elsewhere are listed at the top as unknown, a decorator of the project's own is named, and conditions left out of the steps (logging, reading a value safely, filtering a list) are listed at the end with their lines.
- Decision models and LLMs are recognised by the library they come from, by what the map found, and by your [`[tool.langgraph-swagger]` rules](#decision-models-and-other-custom-model-calls), not by variable names.
- Right-click a step for **의견 남기기** and **AI에게 질문하기**.

The source is read as text (Python `ast`), nothing of the project runs and no AI is called. Limits: how often a loop runs, the order in which calls started together finish, and which of several subclasses runs are not known; an error raised to the caller is not followed further. The check for the reading itself, `.github/e2e/logic_walk.py`, runs random functions for real and checks that each run is a path the screen shows.

### Ask about the screen (AI chat, app only)

**화면에 묻기** (bottom right, or `⌘K`) opens a small chat next to the map. It knows what you are looking at: the view, the graph, filters, the items on screen and the selected or hovered node. So "where does this go after it?" works without naming the node. Answers are checked against the map with read-only tools, cite `file:line`, and mark anything unconfirmed as a guess. The AI can paint a path on the map (one click or `Esc` clears it), move to a node, and offer a view or a line of code as a button. Node names in an answer glow on the map when you hover them and open when you click them.

![The chat next to the map, answering about the selected node with a tool it called](assets/app-chat.png)

<img src="assets/app-chat-provider.png" width="380" alt="First open: pick Claude or ChatGPT, each card showing what this Mac has (CLI, login, account)">

- **Pick the AI first (since v1.6.2)**: the first time the chat opens, and after 연결 해제, it shows two cards, **Claude (구독 계정)** and **ChatGPT (구독 계정)**, each with what this Mac has: CLI installed or not, logged in or not, and the account and plan when the CLI reports them. Choose one and press **연결**; nothing is sent before that. The choice is remembered.
  - **Claude** = your Claude Code CLI logged in with a Claude subscription (`claude auth status`; **로그인** runs `claude auth login` in the browser).
  - **ChatGPT** = the [OpenAI Codex CLI](https://github.com/openai/codex) signed in with a ChatGPT account (`codex login status`; **로그인** runs `codex login` in the browser). Signed in with an API key does not count; the card asks for the ChatGPT login. Not installed: the card shows `npm install -g @openai/codex` / `brew install --cask codex`.
  - The app never reads, copies or stores either CLI's tokens. It only starts the CLI and reads its JSON output.
- **Header and model menu**: the header shows the active provider's mark and account. The model sits under the input (`[mark] Sonnet ▾`): the menu lists Claude and ChatGPT models with their marks, plus 다른 provider 연결 and 연결 해제 (also in `⋯`, as 다른 모델로 바꾸기 / 연결 해제). Switching provider starts a new conversation; each provider keeps its own history.
- **Claude accounts (since v1.38.0)**: keep a work and a personal Claude login side by side and switch without logging out. The chip next to the input (and the account in the chat header) shows the active account as a colour dot and a name; click it for the account menu, or press `⌘⇧A` for the next account (two accounts = back and forth; `1`, `2`, … pick one while the menu is open).
  - The first account is **기본**, the Claude Code CLI's own login (`~/.claude`, what the terminal uses). **계정 추가** asks for a name, a colour, the login type (Claude 구독 Pro·Max or 회사 SSO) and an optional email to prefill, then runs `claude auth login` in a new config folder (`<app>/accounts/claude/<id>`, passed as `CLAUDE_CONFIG_DIR`, the documented way to keep [several logins](https://code.claude.com/docs/en/authentication)). The account is kept only once that browser login succeeds; the other logins are not touched.
  - Tokens stay in each CLI's own store (macOS Keychain, one entry per config folder). The app keeps only the name, colour, folder, the last usage the CLI reported and whether you confirmed it, in `<app>/chat/accounts.json`.
  - Each account keeps its own conversations; switching stops the running engine and shows that account's history. Switching is blocked while an answer is being written.
  - The menu shows each account's email, plan, where its use is billed (personal Pro / Max / Ultra: **구독 한도에서 차감**, the same limits as claude.ai and Claude Code; Team / Enterprise: **조직 계약으로 청구**) and, after a question, the usage the CLI reports (`5시간 한도 37% · 2시간 뒤 초기화`). No question yet, or no such event from the CLI: no bar.
  - **이 레포는 항상 ○○ 계정** makes that account the repo's default: opening the repo starts with it, and if you are on another account a note above the input offers to switch back.
  - The first question from each account shows a confirmation card (account, plan, where it is billed, what is sent) before anything leaves; once per account.
  - **이름·색 바꾸기** renames or recolours an account; for an added account it also has **이 계정 제거** (`claude auth logout` in its folder, then the folder is deleted). The default login is never logged out by the app.
  - A managed Mac that only allows one organisation's login makes adding another account fail: the card shows the CLI's message and the app does not work around it.
- **Cost**: with a plan login, Claude questions (`claude -p`) draw from that account's subscription usage limits, shared with claude.ai and Claude Code ([details](https://support.claude.com/en/articles/15036540)). ChatGPT questions count against your ChatGPT plan's Codex usage. The model is remembered per repo and provider.
- **What it can do**: Claude runs one `claude` process per open repo with every built-in tool off. ChatGPT runs `codex exec --json` per question (resumed by thread id) with the shell, image and web tools off, a read-only sandbox and your own `~/.codex/config.toml` ignored. Either way the model may only call `lgs mcp`, a local server with map queries (`get_node`, `find_path`, `who_uses_tool`, `state_field_usage`, `search`), `read_source` and the screen tools (`highlight`, `focus`, `open_view`, `show_code`).
- **소스 읽기 허용**: asked once per repo on the first chat (suggested on for public GitHub repos, off for anything else). On: the AI reads only the lines it asks for, at most 200 at a time, inside the repo, never a secret file (see [Secrets](#secrets-never-leave)). Off: it answers from the map structure alone and no code is sent. Change it in the chat's `⋯` menu.
- **Voice input (since v1.56.0)**: press `⌘E` (`Ctrl+E` on Windows and Linux) and speak, press it again to finish. It works anywhere in the app and opens the chat when it is closed. The microphone button beside send does the same; or hold `Space` in the text box and let go. The words appear at the caret while you speak, typed text stays, and nothing is sent until you press Enter. `Esc` cancels and puts back what the box held. It also stops when you type, send, close the chat, open another screen, after 60 seconds without a word, or after 10 minutes.
  - **Audio stays on the computer**: it is not sent, stored or logged. The macOS app uses Apple's on-device recognition (macOS 26: `DictationTranscriber`; macOS 12 to 15: `SFSpeechRecognizer` with on-device recognition required, which needs Korean under System Settings ▸ Keyboard ▸ Dictation). If the Mac has no Korean model yet, macOS 26 downloads Apple's once. In a browser it works only where the browser confirms on-device recognition (`processLocally`, for example a recent Chrome); otherwise the button is off and says why.
  - **Microphone**: the app records from the system's default input (System Settings ▸ Sound ▸ Input) and goes on with the new one when that changes while it listens. With several channels it takes the one that carries the sound. When nothing was heard, the message names the microphone it used.
  - **English names**: the map's node, tool and field names are given to the recogniser, so `finalize` or `refund topic` said in a Korean sentence is written that way more often. Check the text before you send it.
  - **Permission**: macOS asks for the microphone the first time. The app has no Apple Developer ID, so macOS sees each version as a new app and may ask again after an update. If you refused: System Settings ▸ Privacy & Security ▸ Microphone.
- **History**: conversations are kept per repo and provider (clock icon; `⌘N` starts a new one). Removing a repo from the recent list also deletes its chats and their Claude Code / Codex sessions.
- Layouts: floating (drag the header, resize from the edges), docked right (the map shrinks), or one line. The last one is remembered.
- Drag a node from the map into the input, or type `@` for node, tool and state names.
- **Ask about one thing (since v1.46.0)**: right-click a node, an edge, a row in the node panel, or a row in State, Components, Entry points, Inspection, Versions or Code, and pick **AI에게 질문하기** (or press `A`; with the menu closed, `A` takes the selected node). The chat opens with that item as a chip above the input and nothing is sent until you press send. If you selected text in that row, the chip carries the selection, otherwise the whole row. Either way the place goes along: screen, graph, node, field, `file:line` and the `lgs://` address, plus the source lines around it when 소스 읽기 허용 is on.
  - Attach up to 10 items; click a chip to take it out. Up to 4,000 characters of each item are sent, and a longer one says **일부만 첨부**. The conversation you have open goes on.
  - The same rules as the rest of the chat: secret-looking values are masked, and with source reading off, text picked in Code or a diff is left out and only its place is sent (**위치만 첨부**). Attached text is passed to the model as quoted data, not as instructions.
  - The row is not there on a repo whose team option forbids the AI chat, or on a map opened outside the app.

![Right-click on a row of the node panel: AI에게 질문하기 under 의견 남기기, and the chip in the chat](assets/app-ask-menu.webp)

- The floating window lifts off the map: a frosted, ringed surface, and the app behind dims while the chat has focus (clicks still go through; not when docked or folded).
- Without either CLI nothing else changes: building and browsing maps never use an LLM.

| Key | In the chat |
|---|---|
| `⌘K` | Open or close |
| `Enter` / `⇧Enter` | Send / new line |
| `⌘E` | Start voice input, again: stop (`Ctrl+E` on Windows and Linux) |
| Hold `Space` | Speak instead of typing (in the text box) |
| `Esc` | Cancel voice input, stop the answer, then clear the AI's marks on the map, then close. With the chat closed, `Esc` works as before |
| `⌘N` | New conversation |
| `⌘⇧A` | Next Claude account (two accounts = back and forth) |

### Comments, mentions and issues (app only)

Leave a comment on a node, an edge, a row in the node panel or a row in State / Components: right-click it and pick **의견 남기기**, or select a node and press `C`. Type `@` for people who can see the repo (GitHub's mentionable users); a name that is not in the list gets a note that no notification will reach them. Drafts are kept on this Mac until sent (`⌘Enter`).

![A comment thread in the right panel, with the node's pin on the map](assets/app-comments.png)

- **Where comments live**: in the repo itself. A Discussions category named **Map comments** if the repo has one; otherwise Issues labelled `lgs:comment`. GitHub has no API to create a Discussions category, so a maintainer makes it once on the web (Settings › Features › Discussions, then a new category); until then the app uses Issues and says so in Settings › GitHub. There is no server of ours in between.
- **Anchor**: every thread stores the commit, graph, node, `file:line` and a short summary of the node (`sig`: reads, writes, calls, routes out) in a hidden comment at the end of the first post. The first line is readable on GitHub, with an `lgs://open?…` link to paste into the app (GitHub does not make custom links clickable). When the map changes, each thread shows **동일** (same node, same summary), **변경** (what changed) or **삭제됨**; threads whose node is gone are listed under **이전 버전** in the Flow header.
- **Pins**: a blue count on each node with open threads, an orange dot when one mentions you, a small ring when the node changed since the comment. **숨김** hides them; **의견 N** lists them all.
- **Thread panel**: replies (`@` works there too), **해결로 표시** / **다시 열기** (the author or triage and up; a Discussion closes as *Resolved*), edit or delete your own posts (deleting a first post keeps the thread as "삭제된 의견"), **링크 복사**, **GitHub 에서 보기**, and the issues made from it with their state. When a linked issue closes, the panel asks whether to resolve the thread; it never does it by itself.
- **Bell**: the 의견·멘션 section of the notification center (see [Notification center](#notification-center)) lists this repo's unread GitHub notifications (mentions, replies to your threads, linked issue state; choose in Settings › 알림, with optional macOS notifications and quiet hours) and the open threads that mention you. Opening a thread marks its GitHub notification read.
- **Chat → issue**: **채팅으로 가져오기** puts the thread (posts, anchor, the node's facts on this map) into the chat as a chip; remove the chip to take it out. **GitHub 이슈 초안 만들기** asks the AI for a draft; it comes back as an editable card (title, body, labels and assignees chosen only from the repo's own). Nothing is sent until you press **이슈 만들기**: the app creates the issue with your account, adds the thread's anchor to its body and replies on the thread with a link. Creating issues from the chat needs triage or higher; below that the card offers **초안 복사** and **권한 보기**.
- **Sync**: every 60 seconds while the app is in front, every 5 minutes behind (can be turned off), on switching screens and on **지금 동기화**. Not real time.
- **Connect** (Settings › GitHub): reuse your `gh` login for the repo's host (`gh auth token --hostname <host>`), or add an account with gh's device code login. The token is copied to the macOS Keychain (service "LangGraph Swagger GitHub"); **연결 해제** removes it and the cached comments of that host. The host comes from the repo's `origin` (ssh host aliases resolved with `ssh -G`), so GitHub Enterprise Server works the same way (`https://<host>/api/v3`, `/api/graphql`). GitLab is not supported yet.
- **Settings** is now a page with tabs: AI (provider, model, what goes to the chat), GitHub, 알림, 권한 and 데이터·개인정보. 원격 새 머지 자동 반영 moved to GitHub › 동기화.

### Regions, offline and team options (app only)

- **Region comments**: `⇧`-drag on the flow, then pick **의견 남기기** (or **AI에게 질문하기**, which attaches the nodes and routes in the box to the chat). The box and what it covers (nodes, routes) are saved with the direction it was drawn in. **지도에서 보기** in the thread draws the saved box when the flow is in the same direction, otherwise a box around its nodes as they are drawn now; a box with no node in it switches the flow to its direction for the moment. **선택 영역 첨부** (write and up, team option on) also commits a PNG of the box to the repo's `lgs-assets` branch (created on first use; at most 1 MB) and links it, because GitHub has no upload API for comment attachments.
- **Offline**: a comment, reply, resolve or edit made without a connection waits in a send queue (**보내기 대기 N** in the Flow header, listed in Settings › 데이터). It is sent in order once GitHub answers again. If the thread was closed or locked meanwhile, it comes back as a draft (**다시 보내기** / **버리기**). Creating an issue never waits in the queue.
- **Settings › 권한**: GitHub's repo role is the source. Members and roles (GitHub shows the list to write and up; below that you see your role and the people you can mention), what each role can do in the app, and how to change a role (**요청문 복사**).
- **Team options** live in `.github/langgraph-swagger.yml` (`issue_from_chat: read|triage|write|off`, `image_attach: on|off`, `ai_chat: allow|no_source|deny`, `comments: discussions|issues`). Maintainers change them in Settings › 권한; the app opens a PR for the file, and the change applies to everyone once merged. `ai_chat: deny` hides 채팅으로 가져오기 for the repo; `no_source` keeps source reading off. These are rules inside the app: GitHub's web follows GitHub roles.
- **Settings › 데이터·개인정보**: the size of the comment cache and of past-version maps (with **캐시 비우기**), the send queue, and **이 레포 채팅 기록 삭제**.

The server listens on `127.0.0.1` only, on a random port. Its settings and log (`app.log`, which also records every folder pick, drop and open with its result) are in `~/Library/Application Support/langgraph-swagger/`.

The same page works without the app, in a browser, on any OS: `lgs app` opens the installed macOS app if there is one, otherwise Chrome or Edge in app mode, otherwise your default browser. In a browser the folder dialog is shown by the server (on macOS a panel that comes to the front even when the server runs in the background; the page says when it is open and can cancel it). A browser never tells a page where a dropped folder is, so a drop there is matched by name against recent projects and Spotlight, and opens the folder dialog when that is not enough. Linux and Windows are untested; the folder picker uses zenity, tkinter or PowerShell there.

### Versions (app only)

![Versions: the merges on the branch with who wrote them, the PR description with 이 시점 지도 열기, and the graph right after the merge with the changed nodes marked](assets/app-versions.png)

**Versions** (sidebar, `⌘7`; the badge counts open threads that mention you) answers "what did the team change, when, and what does it mean for the graph". Until v1.28 this was two screens, Versions and Changes; they are one now, laid out like Changes. `#tab=changes` links open Versions; `#tab=versions` and a past map's `#cmp=` link work as before; `#tab=versions&vt=graph` (or `#tab=graph`) opens it on the Graph tab, `vt=notes` on 의견.

- **The list** (right): the last 20 merges on the tracked branch, newest first (the map's own commit on top when it is not a merge, marked **지도 기준**). Each shows who wrote it (the PR's commit authors and `Co-authored-by` people, not only who pressed merge), the date, the number of comments left on that version, short tags and plain sentences such as `rank → widen 경로 신규 생성`, `tool lookup_isbn(isbn: str) 신규 생성 · GET …/isbn/{isbn} 호출`, `collect 노드 LLM 모델 변경: gpt-4o-mini → gpt-4.1`, `query 노드가 호출하는 normalize_title() 로직 변경`, `state 필드 이름 변경 추정: phone → contact (collect, save)` or `프롬프트 RECOMMEND_PROMPT 문구 #22 이전 상태로 되돌림 (Revert)`. Merges that only touch tests or docs, only reformat, or only move files (a package rename) are folded. One filter bar at the top:
  - **머지만 / 모든 커밋**: PR merges only (default), or every commit on the branch's first-parent line.
  - **Period**: 최근 20개 (the fast default), 최근 7일 / 30일 / 90일, 전체 기간, or 기간 지정 (from–to dates). Anything but the default reads the whole period from local git history in one `git log`, so merges older than the 20 are reachable.
  - **Author**: lists everyone who wrote a merge in the selected period, not only the loaded rows.
  - **Search**: a PR number (`#40`), words in the PR title, a changed file path, or a node name. A node name finds the merges whose sentences name that node (from the two maps); a merge whose maps are not drawn yet is kept when it touched the file of that node's function and is marked **파일 기준**. The matching sentences are highlighted.
  - The filters combine. The header shows what is on and the number of matches, with 필터 지우기; 더 보기 loads 20 more. The last filter (with 모든 커밋) is remembered per project and comes back after the default list has shown; the old Versions screen's 모든 커밋 setting is carried over once.
  - Shallow history: in the app's own map checkout (a remote branch, a repo opened by URL) a period older than the history is fetched with `git fetch --shallow-since=<from>` (`--unshallow` for 전체 기간) and the header says so; refreshing the remote branch later keeps that history. Your own folder is never fetched into; the header says where its history stops.
  - Only git is needed (GitLab or no remote, closed networks). PR titles and descriptions from GitHub are fetched for the rows on screen only; when GitHub does not answer (offline, no login, rate limit) the app waits 10 minutes before asking again and uses the commit text meanwhile.
- **The PR description** (top): title, number, author, who merged, date and the body as markdown, with a link to the PR. Without a GitHub login the merge commit message stands in. A squash merge does not record who pressed the button, so 머지 says 알 수 없음 until GitHub is connected. Below it, **비교 #25 → #26**: the merge is compared with the one right before it. **기준 바꾸기**, then a merge in the list, compares any two (`#21 → #26`: the graph, the sentences under the selected merge and Files changed all show that span); **바로 앞 머지로** goes back.
- **상세설명** (explain, since v1.51.0; left of 지도 보기 / 이 시점 지도 열기): one page about the merge, written by the AI the chat is connected to (Claude or ChatGPT). It always has the same parts: what went wrong, why and what was changed; the steps each case takes; the changes one by one; effects; what was read and what was not checked; terms.

  ![The document of a merge over the Versions screen: summary, test status, the steps each case takes](assets/app-explain.png)

  - It is made only when you click, with one AI call. The app checks the structure, lengths, wording and names; when something is off, the AI corrects it once (two calls at most). In our tests a document took 20 to 50 seconds. One document at a time; closing the window does not stop it, 취소 does.
  - **When it fails**: it stops at the first error the AI's CLI does not recover from by itself, after 10 minutes in total, or after 3 minutes without any sign of life (Claude Code 2.1.348 or later; older versions and Codex print nothing while the model thinks, so only the 10 minutes apply to them). The screen shows the error, what to do about it, the step, the model, the CLI version and the time; `app.log` in the app's folder has the same line, without e-mail addresses, secrets or code.
  - **Which CLI**: with several copies of `claude` or `codex` installed (PATH, `~/.local/bin`, `~/.claude/local`, npm's global folder, Homebrew, nvm, Volta and others) the newest version is used, for the chat too. `LGS_CLAUDE` / `LGS_CODEX` name one yourself.
  - **No AI connected**: the chat's connection screen opens, and the document starts by itself once connected.
  - **What is sent**: the PR text (first 4,000 characters), the diff (up to 120,000 characters; the rest as file names and line counts), what changed on the map, up to five callers of each changed function, and the comments on that merge. Whether code may be sent is asked once per repo and is the same answer as the chat's source setting; without code only the PR text, file names, map sentences and comments go. Never sent: `.env` and key files, secret-looking values, and the values of environment variables in Dockerfile, compose, Kubernetes, Actions and similar files. The AI has no tools, and a file path written in a PR is not opened. With `ai_chat: deny` in the team options the app refuses; with `no_source` it sends no code.
  - **Not checked**: no test is run, and the page says so. An AI wrote the text from the code alone and it can be wrong; compare the cause and the effects with Files changed. Small models make more mistakes.
  - **Keeping and deleting**: documents stay on this computer (`explain/` in the app's folder, readable by your account only) and open again without AI. **만든 상세설명 N개** under the merge list opens, makes again and deletes one or all. Clearing the cache keeps them; removing the project from the recent list deletes them.
- **이 시점 지도 열기**: the whole map as it was right after the merge (read only). It is drawn in the hidden checkout the first time and cached per app version (a new app version draws them again, so two maps of one diff always come from the same analyzer): the last 30 versions within 1 GB, plus any version a comment points at. While it is open, a banner and the header say so, and new merges are not applied; **최신 지도로** returns.
- **Files changed** (the tab Versions opens on): the merge's diff like GitHub's tab: the file list with `+`/`−` counts, then each file with line numbers, hunk headers, green and red lines. Tests and docs start folded; click a file header to fold or open it. Clicking a sentence, a marked node or a marked route opens this tab at the matching hunk (the node's function, or the line that names the node or route). `.env` and key files show counts only, and secret-looking values are masked as in the code view.
- **판단 비교** (compare decisions, since v1.55.0): each function whose [decisions](#order-of-decisions-판단-순서-app-only) changed, before and after side by side: added, removed, changed and moved steps, with what changed in a step (the condition, threshold, pattern, choices, output class, input, the code a value comes from, the result). Unchanged steps are folded. A constant changed on another line or in another file counts, a new or removed function a node calls is shown whole, and functions not tied to a node come last. A function that changed while its decisions did not is named at the end; a condition that is not a step is still listed when it was added or removed. A renamed variable alone is no change. A sentence such as **change_booking 판단 변경** in the list opens this tab at that function; a line number goes to Files changed.
- **Graph**: the map of that merge (drawn in the hidden checkout, a few seconds each, in the background), with the same Flow, direction toggle and 크게 보기. Added nodes are outlined green, changed ones orange, new routes green; removed nodes are listed in the header. Picking a merge never locks the screen: the merge you picked last goes to the front of the build queue, and after the current map is ready the app draws the newest 10 merges in the background (`LGS_PREFETCH=<n>`, `0` turns it off). A past build records every file it opened and every folder it listed; when the commits between two merges touch none of them, the later map is copied instead of built (**<sha> 지도 재사용**). Past builds read the project's own `.env` (the hidden checkout has none). While you read Files changed, the screen already draws the selected merge's graph out of sight, then the next merge down the list (one at a time, the last three kept), so clicking **Graph** shows it at once; if it is still drawing, the loading state shows only for the time left.
- **의견**: every thread judged against that merge's map (**동일**, **변경** with what changed, **삭제됨**); threads on the nodes this merge changed come first. Filters (open / resolved, mentions me, node, author) stay when you leave. A gone thread offers **<sha> 지도로 열기** (the version it was written on) and **위치 옮기기** (the author or triage+; the old place stays in the anchor's history); a node with a new name but the same function is offered as **<new> 로 옮기기**; nothing moves by itself.
- **From the map**: the merge badge's popover (최근 머지) has a **Versions** button on each merge, and a node's panel starts with **이 노드를 바꾼 머지** and **Versions 에서 보기** (the list searched by that node's name).

How the sentences are made: the two maps are compared (nodes, routes, calls, state reads and writes), then the code at both commits is read with Python's `ast`: prompt wording, tools (new, gone, inputs, API), the LLM model and the tools bound to it, a node function's body (what changed in its decisions, moved, or back to an earlier merge's version), helpers a node calls (two hops within a file), state field renames and module-level settings such as `temperature`. A change the engine cannot tie to a node says so (`… 가 바뀌었지만 어느 노드에 닿는지 찾지 못했다`) instead of claiming nothing changed. Results are cached per pair of commits next to the past maps. Limits: the meaning of a logic change (why) is not explained, a helper three or more calls away is not traced, and a prompt built from many string pieces is reported as text added to the LLM call.

### Trace replay (app only)

Load one recorded run of your agent (a Langfuse trace) and step through it on the map like a debugger. A replay executes nothing: the app only reads what the trace recorded, so there is no LLM cost and the result is the recording.

![Replay inside a sub-agent: the main flow keeps the calling node as current, the sub-agent's graph opens on the right with the step's detail as a drawer](assets/trace-replay.png)

**Import** (top bar ▸ **Trace 재생**):

- **File**: drop a `trace.json` onto the window, or press **파일 선택**. The file is the trace with all its observations, as the public API returns it:
  ```bash
  curl -s -u '<public key>:<secret key>' 'https://<langfuse host>/api/public/traces/<trace id>' > trace.json
  ```
- **URL and keys**: paste the trace's URL from the Langfuse UI (`…/project/<p>/traces/<id>`, a `?peek=<id>` link, or the API URL). The first time for a host, enter its public and secret key. They are saved in the macOS Keychain per host (service `LangGraph Swagger · Langfuse`), only after a successful fetch, and never in a file or the log. A 404 usually means the run was sampled out or the key belongs to another project.
- Arize Phoenix (OpenInference) files are not read yet.
- The trace must come from LangChain callbacks (Langfuse `CallbackHandler`): each node run is matched to the map by its `langgraph_node` metadata, ordered by `langgraph_step`, and sub-graph runs are found by `langgraph_checkpoint_ns`.

**Which commit's map** (the line at the top of the replay):

| Shown | When | What the app does |
|---|---|---|
| trace 와 같은 커밋 (green) | the trace's `release`, or a `commit` / `git_sha` / `sha` metadata key, is a commit SHA in this repo | draws that commit's map |
| 추정 버전 (yellow) | no SHA | starts at the last merge into the map's branch before the run, and goes back one first-parent commit at a time (30 at most) until a commit's graphs have every node name and every move the run made. Commits that only changed code inside nodes look the same, so this is an estimate |
| 일치하는 커밋 없음 (red) | no commit matches | opens the closest commit, draws the missing nodes and moves as red dashed ghosts, and gives no code location or branch explanation for those steps |

Each candidate is compared from its source alone (`git archive` + the same AST analysis static maps use); only the chosen commit is built for real, in a hidden worktree next to the remote-mode checkout (`checkouts/<repo>-<hash>-trace`), using the project's Python. Built maps are cached per commit. **커밋 직접 선택** picks a commit by hand. To get exact matches, set the release when you deploy: `LANGFUSE_RELEASE=$GIT_SHA`.

**Stepping**:

| Key / control | Moves to |
|---|---|
| `→` / 다음 | the next step; at a node that ran a sub-graph, its first child step |
| `←` / 이전 | the previous step (child steps too) |
| `Shift+→` / sub-agent 건너뛰기 | past the sub-graph; inside one, out to the parent's next step |
| timeline card, sub-step dot | that step |
| a node on the map | its next visit after the current step |

The map shows the path walked so far (blue), the current node (ring and 지금), visit counts (`×2`), and at a branch node every way out with the one taken filled. Inside a sub-agent the calling node stays current on the left with "<agent> 안에서 진행 중", and the sub-agent's graph opens on the right with the step's detail as a drawer (pin it as a third column).

**Step detail**: the state that came in (rebuilt: graph input plus every earlier node's returned update, appending for `add_messages` / `operator.add` fields and overwriting the rest; a custom reducer is overwritten and marked 추정), the changed fields, why this path (the router's return value from its span, or the next step when it was not recorded, plus the state fields the router reads), and the LLM / tool / HTTP calls with prompt, answer, arguments and result folded. A pause for the user (`interrupt`) is taken out of the step time and shown as 사용자 응답 대기. Values Langfuse truncated or masked stay that way and are marked. A call the map knows but the trace lacks (made outside the LangChain callbacks) is listed as 기록 없음.

**Data**: traces carry real users' questions, so they stay in the app folder (`~/Library/Application Support/langgraph-swagger/traces/<project hash>/`), are deleted after 30 days (Settings ▸ Trace replay: 7 / 30 / 90 days / keep), and go when you remove the repo from the recent list. They are never written into a map file, so a map file, Copy for Claude and Copy Mermaid never carry them. The AI chat sees nothing of a trace until you press **AI 채팅 읽기** for that trace; the button shows the state while replaying.

Try it with `examples/traces/` (made by `examples/traces/make_traces.py`: the demo agent run with a scripted fake model and fake HTTP, exported in the shape of the Langfuse API).

Limits: no re-running with changed values; no line-by-line inside a node; values read outside the state (globals, caches, the clock) are not visible; a router that reads them shows only its return value.

### Run a question (app only, off by default)

**실행** (run) in the top bar, or in the API request panel, opens the run screen: the same map, a question box and a panel on the right. It runs the project's agent for real, on this machine, in the project's own Python.

![The run screen while a write call waits for confirmation](assets/app-run-confirm.png)

**Switching it on.** The first time, the panel says what it does and has one button, **이 프로젝트에서 켜기**. The switch is per project. While it is off, the app starts no process, makes no request and writes no file for it. 연결 ▸ **이 프로젝트에서 실행 기능 끄기** switches it off again.

**What is run.** The routes the map found (see [API request](#api-request)) and the graph itself (**그래프 직접 실행**). A route runs through your real FastAPI app, lifespan included, without a server: middleware, dependencies and token checks all apply. The graph entry skips the API, so what the API fills in (a signed-in user, for example) is missing. **요청 값** is the form made from the request, with the same [tags](#value-tags): defaults filled in, the values you used last kept on this machine. Values the API never reads are folded under **API 가 읽지 않는 값**. Type tokens and headers there or name an environment variable that holds them; typed ones are never stored. WebSocket and file-upload routes are not supported.

**환경변수 (environment variables, since v1.48.0).** The variables your code reads, with the [tags](#value-tags) of the map. Required ones come first, grouped as LLM, DB, outside API, tracing and other; the ones that can be left out are folded. The button shows how many required values are filled (**환경변수 5/6**). When the code proves no value to be required, it says so (**꼭 필요하다고 확인된 값은 없습니다**) and shows how many of the names it reads are filled, with no count on the button and no warning before a run. [How the list is made](#which-variables-a-run-needs).

![The 환경변수 tab: files found in other folders of the same repo](assets/app-run-env.png)

- *Link a `.env`.* The app looks in the folders it already knows with the same git remote and in their worktrees, not over your disk, and lists each `.env` or `.env.*` with its branch, age and how many of the required names it has (of all the names the code reads, when none is required). Examples, templates and backups are left out. **다른 파일** opens the system's file window for a file elsewhere. Only the path is remembered. The file is read again at every check and run, and is never copied or changed. Links, devices, files over 1 MB and files that are not text are refused. If the file is gone, the panel says so and offers the list again.
- *Type a value.* Enter or leaving the box saves it; from then on you can change or delete it, not see it. **여러 줄 붙여넣기** takes `KEY=VALUE` lines. Names the list does not have are taken too (since v1.50.0) and shown apart under **목록에 없는 이름**: the code may make the name up while running. `PATH`, `HOME`, `PYTHON*` and the like are not taken, and a line that is no variable is counted, not repeated.
- *Which value wins.* Typed, then the linked file, then the project's own `.env`, then this machine's environment. Each row shows the source. An empty value replaces nothing. A file does not replace `PATH`, `HOME`, `PYTHON*` and the like.
- *Keeping typed values.* They are held in memory and are gone when the app closes. The checkbox at the bottom keeps them in the macOS Keychain, or on Windows and Linux in a file only your account can read, which is **not encrypted**. Unchecking deletes them; taking the project off the list, or switching the feature off, asks whether to delete them.
- Starting with a required value empty gives a warning first; you can start anyway.

**연결 (connections).** The addresses found in these values, by variable name, with whether this machine reaches them and why not. Values are never shown. Each address needs your approval once; another value with another address needs it again. Its **확인 후 / 실제 호출** choice decides whether write calls to it are asked for.

What the app stops, and what it cannot:

| | |
|---|---|
| Stopped before it is sent, asked each time | HTTP requests other than GET, HEAD and OPTIONS from Python code: httpx, requests, aiohttp, urllib3, `urllib`, `http.client`, HTTP/2 through httpx, and raw sockets that speak HTTP/1 |
| Stopped before it connects, asked once | Any address not approved yet: Python sockets, asyncio, psycopg, psycopg2, and the drivers built on them |
| Stopped, and asked as a whole | Starting another program, gRPC, HTTP/2 from other libraries, pycurl, curl_cffi and other native clients, uvloop. **After you allow one of these, the calls inside it are not asked for one by one** |
| Not stopped | Database writes, message queues, mail, files, WebSocket messages after the connection, GET requests that change something, and native libraries that are not in this list |
| Not asked for, and may cost money | LLM and embedding calls |

This guards against an accident, not against code that tries to get around it. Use a development database or an account that can only read. Langfuse, LangSmith and OpenTelemetry exports are off unless you switch them on for the project.

**While it runs.** The map marks the nodes that finished, the one running, failed or waiting; the timeline under it adds the ones that certainly come next. **중지** ends the run and every process it started. A run also ends at 25 steps, 120 seconds or 20 LLM calls (change them under 연결; the time you take to answer does not count), 60 seconds after its screen is closed, and when the app quits. One run at a time.

**When it stops.** The panel names the node, the reason, the line in your code and its caller, what was sent (masked), what did not run because of it, the state at that moment and what to check. The reasons are fixed rules, no LLM: a missing environment variable or package, 401/403, a model name the server does not know, 429, a timeout, an address that is not found or refuses, an answer that does not fit the schema, a loop, a call you cancelled, a limit, else the exception and its line. A run that finished still lists lookups that came back empty, answers cut by the length limit, errors the code handled, retries and the slowest step. It does not judge whether the answer is right. Click a step to see the state that came in, what changed, the prompt and the answer, as in Trace replay.

![The problem panel: the reason, the code line, what was sent and what to check](assets/readme-run.webp)

**`interrupt()`.** The question and its choices show in the panel; the answer continues the run from there. If the graph has no checkpointer, the app lends it one for this run and says so, because your service could not continue there. After an answer the graph continues directly, not through the API code.

**Records.** Runs stay in the app's folder on this machine for the Trace replay retention (30 days by default) and can be deleted one by one. Every value from a `.env` or typed under 환경변수, values that look like secrets, everything secret in the environment and the tokens you typed are masked before a record is written; [how](#values-a-run-uses). Runs are not in the map, the copy functions, comments, issue drafts or the AI chat.

**Who can start one.** Only the app's own run screen: the requests need a key that page alone gets, and other origins and hosts are refused. An exported HTML, an old version's map and the MCP server have no way to start a run.

## Command line

Install once:

```bash
uv tool install git+https://github.com/WontaeKim89/langgraph-swagger@v1    # needs uv and git
```

`v1` always points at the latest release. Update later with `uv tool install --upgrade git+https://github.com/WontaeKim89/langgraph-swagger@v1` (also when lgs was installed from a wheel). With pipx: `pipx install git+https://github.com/WontaeKim89/langgraph-swagger@v1`, and `pipx install --force git+https://github.com/WontaeKim89/langgraph-swagger@v1` to update.

Then, in any LangGraph project folder:

```bash
lgs            # build the map and open it in your browser
```

`lgs` finds the graph, builds the map with your project's Python and opens it in the browser. What it does:

- **Finds the graph without importing anything.** It reads `langgraph.json` if there is one, otherwise it looks for `X = builder.compile()` at module level and functions with no required arguments that return a compiled graph or a `StateGraph`. Names like `create_*graph`, `build_graph`, `get_graph` win, then the graph with the most nodes. The other candidates are printed; pick one with `lgs app.graph:build_graph`.
- **Uses your project's Python**: `LGS_PYTHON` if set, otherwise `.venv/` or `venv/` (in the project or a parent up to the repo top), `$VIRTUAL_ENV`, an environment `uv sync --frozen --no-install-project` makes in `~/.cache/langgraph-swagger/envs` when there is a `uv.lock` (your folder is not touched; the Python version is picked as in the app: `.python-version`, else 3.12 or the closest one `requires-python` allows), and finally the Python `lgs` runs on. Your project does not need langgraph-swagger installed.
- **Maps your HTTP entry point** when exactly one FastAPI app (or router) file imports the graph module (`--import` is added for you).
- **Remembers the choice** in `.langgraph-swagger/build.json`, so the next `lgs` rebuilds the same graph. Pass a target again to change it. If the project folder was moved, renamed or copied since, the recorded paths follow the folder you are in; the old folder is neither read nor written.
- Defaults: `--root` is the current folder (or the first parent that is not a Python package), `tests/`, `scripts/` and virtualenvs are left out, and your app's logging is silenced while it imports. Add `--no-open` to skip the browser. Any `build` option below can follow the target.

Other commands pass through: `lgs serve --open`, `lgs show`, `lgs find ...` are `langgraph-swagger serve --open` and so on.

### Install into a project (advanced)

To run it with a specific environment instead, install it there and call `build` directly:

```bash
pip install git+https://github.com/WontaeKim89/langgraph-swagger@v1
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
| `--mermaid-js ./mermaid.min.js` | Inline this Mermaid build into the page (the default uses the copy bundled in the package, written to `vendor/` next to the page) |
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

The left sidebar is the same in every repo: **Map, State, Components, Entry points, Inspection** (plus **Infra**; in the app also **Versions** and **Code**), and at the bottom **Ask** (the app's chat, `⌘K`), **Settings** and **Collapse**. It never lists graphs or counts. **Infra** appears when the map has an Infra block (see [Infra view](#infra-view)). `⌘1`…`⌘6` jump to a view, `⌘\` folds the sidebar to a 56px icon rail (a narrow window starts folded; hover an icon for its name). Settings sets the sidebar width and, outside the app, the theme. In the app it also has **Chat**: which provider answers (Claude or ChatGPT, with the account or `로그인 필요` / `설치 필요` for each) and which model. It is the same choice as the model menu under the chat input; picking a provider that is not logged in opens the chat's connect screen.

- **Map** (the first screen). From the top:
  - the graph's name (`main`) with an `entry graph` tag, and one small chip per sub-agent when the repo has any. A repo with several top-level graphs gets **main ▾** instead, a searchable list of them. When the chips do not fit in the header (more than 3 at 1280px, 5 at 1600px), the rest fold into **+N ▾**: it opens the same kind of list with search (name or module), the last 3 you picked under **최근**, and the sub-agents grouped by the module they are built in. The one you open joins the chips that are shown.
  - which merge the map is from (see [below](#which-merge-is-this-map-from)).
  - **Flow** on the left, right under the merge line so the graph gets the height (the counts are in the Flow legend and in Components; the places the map could not draw are in `show gaps`): the graph top to bottom or left to right, with its legend, the direction toggle, **Expand sub-agents** and the zoom bar. On the right, a panel with the detail of whatever is selected. The divider between them drags (double-click resets it); the width is remembered per repo. The button at the right panel's top right folds it into a slim rail on the right edge and the flow takes the width; the rail (or `⌥⌘B`) unfolds it, and the choice is remembered. Below about 1100px the two stack.

  With nothing selected the right panel lists the **Sub-agents**, one tile each with its node and branch counts and a small drawing of its real shape (a scrolling list above 6, with a search box over it that filters the sub-agents and the nodes; a graph with more than 15 nodes gets the box too), plus **전부 펼치기** to draw them all inside the main flow. Under it, **Nodes in this graph** with their kind chips. A repo without sub-graphs shows only the node list.
![The Map: title with sub-agent chips, the merge line, the flow on the left and the sub-agents and nodes on the right](assets/map.png)

  Click a node and the right panel shows its detail (see **Node panel** below). A node that runs sub-agents lists them as chips under **Sub-agent Call** in the panel.

  Open a sub-agent (its chip next to the title, its tile, its card in the flow, or a chip in a node panel) and the right panel widens to about half the screen and draws that graph with its own zoom, pan and Fit, its node, edge and branch counts and the main nodes that invoke it. The flow on the left keeps showing main. Click a node inside it and its detail slides in as a 390px drawer over the right edge; the sub-graph re-fits into the space left so the node stays visible. The pin button docks the drawer as a third column.
![refund_agent opened on the right with its confirm node in the drawer, main still on the left](assets/map-subagent-open.png)

  **Direction**: the **자동 · 세로 · 가로** toggle in the Flow header (or `L`, which flips between top-down and left-right). **자동** (the default) ranks the nodes from start, estimates both drawings from the name lengths and the panel size, and draws left-right only when that fits clearly (15%) larger; a deep graph stays top-down, a wide fan-out goes left-right, and the toggle says which one it picked (**자동 · 가로**). A direction you pick is remembered per graph in the browser; **자동** forgets it. Top-down writes each name on one line (cut with … past 34 characters, the hover card has it whole) and sizes the card to it; left-right wraps names at `_` and camelCase into at most 3 lines and gives every card the same width, so a rank reads like a column (past 3 kind chips the rest fold into +N, and branch keys past 18 characters are cut, whole on hover). A sub-graph opened in the right panel is always top-down. Copy Mermaid copies the direction on screen (`flowchart TB` or `flowchart LR`). Moved nodes are kept per direction, and a map the app redraws after a merge keeps the view only when the direction is the same.

  Every node is the same rounded card on a dotted canvas; a haloed mark before the name gives its main kind (LLM blue, Decision green diamond, Tool teal, HTTP orange, HITL magenta with a tint, sub-agent violet) and chips count its calls (LLM n, EMB n, DEC n, Tool n, HTTP n, HITL, → sub-agents). Edges: always = solid, conditional = dashed, `Command(goto)` = thick magenta; a branch key shows on the edge only when it says something the arrow does not (a key that is just the target's name is left off). Edges route with rounded corners. A node that can finish the run carries an **END** tag under its lower right instead of a line to one far `end` node: solid = it always ends, dashed = a branch ends it; hover the node for the conditions (they are also in its panel). The legend above the flow counts each kind and is a filter. Click a node to focus: the node, the nodes right before and after it and the edges between them stay, everything else dims, and the outgoing edges flow toward the next node. Click empty canvas to go back to the whole graph. Zoom with the mouse wheel or a trackpad pinch (both keep the point under the pointer in place), −/+, Fit or 전체; a trackpad's two-finger scroll still moves the canvas. The same zoom works in every graph canvas: the Map, 크게 보기, an opened sub-agent and Versions. Fit shows the whole graph when it reads at 80% or more; a bigger graph fills the axis across the flow and scrolls along it (top-down: fits the width and scrolls down; left-right: fits the height and scrolls right), never below 45%. **전체** puts the whole graph on screen, down to 20%, as the overview. Below 80% the flow switches to an overview: chips and edge labels hide, and each name grows (wrapping at `_`) to stay about 12px on screen within its card; zoom in and they come back. Drag empty canvas to move around (the trackpad scrolls as before). Drag a node to move it out of the way; its edges follow it and the next visit to the same graph at the same commit keeps it there (saved in the browser). **레이아웃 초기화** in the zoom bar puts every node back. A press that moves less than a few pixels is still a click.
![Legend filter on Sub-agent: the dispatching node and the sub-agent cluster stay, the rest dims](assets/map-legend.png)

  `Esc` closes from the inside out: the drawer, then the opened sub-agent, then the selection. Only when nothing is open does it go back to the previous screen (as `⌘[` does).

- **One search box** (since v1.42.0): the box at the top right finds map items, files and code. Four areas with counts: **전체**, **지도 항목**, **파일**, **코드**; `Tab` / `⇧Tab` moves between them. `/` opens it on 전체, `⌘P` on 파일 and `⌘⇧F` on 코드 (`Ctrl` on Windows and Linux), from the Code view too. `↑` `↓` `Enter` `Esc` work, and an `Enter` that only finishes a Korean syllable does not pick anything. 전체 shows the first 5 map items, 3 files and 6 code lines, with **모두 보기** under each.
  - **코드** searches the text of every file the Code view can open, from two characters on, Korean included. **Aa** matches case, **ab** matches whole words, **.*** takes a regular expression (stopped after 2 seconds). A row shows the line, `file:line`, the function and the node it belongs to. Up to 500 lines are listed; past that the count is still the real one and the box asks you to narrow the search.
  - Open a code result and the code takes the graph's place, with the whole result list on the right grouped by file. `↑` `↓` walk through it, `Esc` closes the code, then the list.
  - Everything runs on this computer. Key values are masked before the search, so searching for a secret finds nothing, and secret files are not read. An exported HTML file and the map of an older version have map items only, and say so.
![Code results for visa: the code in place of the graph, the list on the right](assets/search-code.png)

- **Find a field or schema** (since v1.41.0): **지도 항목** lists **필드** (state fields, LLM output fields, tool arguments), **스키마**, **노드** and **Tool**, with how many nodes write (Output) and read (읽음) a field and how many branch conditions (분기) use it. Exact names come first, then names that start with the text, then names that contain it, then descriptions. Case, `_`, `-` and spaces do not matter; `MainState.route` keeps to one schema, and `state.route` copied from code works. State fields with the same name and type in several schemas are one row (**스키마 N곳**).
![The field panel for route: declaration, where it is written and the branch conditions, with the nodes marked on the map](assets/field-finder.png)

  - **The field's panel** opens in the right panel: the line that declares it, one sentence on how it is used, and then **Output 으로 내는 곳**, **읽는 곳** and **분기 조건**, one row per code line. **노드** opens that node (the back button returns to the field); **코드** opens the line in place of the graph, with the same preview as the node panel. A line several sub-agents share is one row (`fare_agent 외 2`), and past five rows the rest folds.
  - Flags: used in a branch, merged by a reducer, filled by the API, **읽는 노드 없음** (nodes only: code outside the graph may still read it from the result) and **안 쓰는 필드**. When a node reads the whole state, the panel says so instead of calling the field unread.
  - **이름이 같은 항목** lists other schemas, LLM outputs and tool arguments with the same name. Only the name matches; it does not mean the value flows there.
  - On the map the nodes that touch the field are marked and the rest dims. A field that lives in a sub-graph opens that sub-graph on the right with the panel in the drawer; switch sub-agents with the chips and the panel stays.
  - A **schema** shows its declaration, the graphs that use it and its fields with counts. In the State table, click a field name for the same panel.
  - Not searched: keys inside a dict and API request body models. A field whose declaration is not in the project's source (a library class, `TypedDict("T", {...})`) has no code button. An exported HTML file shows line numbers only.

- **Node hover card**: rest the pointer on a node for 0.3 s and a card shows what goes in and what comes out: the state fields it reads and writes with the types declared in the graph's state class (`누적` marks a reducer such as `add_messages`), the function signature, the docstring's Args/Returns, the fields of a `with_structured_output(...)` model and the label set of a decision call. Everything comes from the code; a field the state class does not declare says **타입 없음** instead of a guess. Hover a field in the card to light up the other nodes that read or write it; click the card to pin the node in the panel. It works the same in the main flow and in an opened sub-agent. The same facts go into the app chat's screen context (which also says which node and which sub-agent are open on the right) and the published page.
![Hover card on rewrite: reads and writes with types, signature, structured output and decision labels](assets/node-hover.png)

- **Sub-agents in the flow**: graphs a node runs from its own code (`graph.ainvoke` inside a node, e.g. a supervisor dispatching to specialist agents) hang off that node as one stacked **N sub-agents** card joined by a dashed violet edge; nodes that dispatch to the same set share one card, and hovering it lists each sub-agent with its node, LLM and tool counts. Click the card to draw that group's nodes inline; **Expand sub-agents** (or **전부 펼치기**) does every group, and pressing it again collapses them. To open one sub-agent on its own, use its chip next to the title or its tile on the right.

- **Node panel** (since v1.39.0): the summary comes first, the details one hover away. From the top:
  - one node before and one after it (`policy_check +2 → trip_planner → clarify +3`; **+N** opens the rest); click one to open it, hover for the condition on that edge.
  - what the node is for: the docstring's first line. Without a docstring it says **설명(docstring) 없음** and the facts instead (`받는 state 2 · Call LLM · Output 4 · 다음 4갈래`), plus the function and its `file:line`.
  - **특이사항**, only when they apply: waits for a person (`interrupt()`), moves by `Command(goto)`, edits state in place, a return path the map could not read, places the map could not resolve, a route no `return` reaches, a branch with N ways, a decision model, structured output, bound tools, sub-agents, `Send`, streaming, fields it reads and writes again, a field it writes that no node in the graph reads (**읽는 노드 없는 Output**), and Refactoring findings on this node (**품질 지적**). Hover one for what it means.
  - **입출력**, one line that adds it up (`받는 state 38 → 실제로 쓰는 값 15 → Output 13 · Call 3`), then:
    - **받는 state N**: every state field the node reads, folded into one button (since v1.42.0). It opens a list in place of the graph with type, use and how many nodes read each field, filtered by **받음**, **실제로 쓰는 값**, **Output** or **전체**. A field name opens the field's panel. **그래프로** or `Esc` closes the list and the focus returns to the button. A node that reads 6 fields or fewer has no button: they are all listed in the panel.
    - **실제로 쓰는 값**: the received fields that reach a decision or a call, each with the line that uses it and a tag: **판단** (an `if`, `while`, `match` or a value picked by a condition), **LLM 입력**, **Tool 입력**, **HTTP 입력**, and the same for embedding, decision, sub-graph and `interrupt()` calls. The map follows a value through local variables and through the project's own functions (the helper's name stands before the code). Six are open, the rest fold into one row. A field with no such line says **쓰임 확인 안 됨**: it is a limit of what the code shows, not proof that the field is unused.
    - **Output N**: `return { "x": type }` or `Command(goto=…, update={…})`, in this order: values that decide the next route (**다음 경로**), new values (**새 값**), values the node reads and changes (**읽고 바꿈**). In-place edits have an amber line. Up to 12 are open.
    - **Call N**: each LLM, embedding, decision, tool, HTTP or graph call with its model. Identical calls are one line with a count (`3회`), and clicking walks through their lines.
    - Lineage in this graph stands at the end of a line: `← rewrite` (who writes what this node reads; **입력값** when no node does) and `→ dispatch, 분기 supervisor` (who reads what it writes; **읽는 노드 없음** in amber when nobody does). Click a name to open that node. Sub-agents built from one state class are separate runs, so lineage stays inside the graph. A field the state class does not declare says **타입 없음**.
    - The number before a line is where it happens in the source (`1/3` when there are several places).
![The trip_planner node: what it receives, what it really uses, its Output and Call](assets/node-panel.png)
![The received state opened in place of the graph](assets/node-panel-received.png)
    In the app, click a line of any of these (or `Tab` to its number and press `Enter`) and the code opens in place of the graph, beside the panel, at that line; click again for the next place. While the code is open, resting on a line for 0.15 s previews it; passing over lines does not move the code, and leaving a line keeps it. `Esc` closes the code, **Code 화면** opens the same line in the full Code view. In a window too narrow for two columns the click goes straight to the Code view. A line with no known place has no number. Hovering shows only text the width cut off.
  - **필요할 때 보기**: one line each with a preview, the full content on hover (after a short pause) and kept open on click (remembered for the next node): **모델·도구 Call** (per model call: what it is, e.g. Azure OpenAI 채팅 모델, the model name as written in the code or `설정값 KEY` when it comes from config, or why there is none; then tool / HTTP / graph calls with the call chain down to the line), **다음 경로** (each route with the `if` conditions), **들어오는 경로** (each edge into the node with its conditions; none means LangGraph never runs it), **품질 지적** (the Refactoring findings on this node with their evidence), **외부 의존** (every HTTP endpoint it reaches: its own calls, the tools its LLM binds and the sub-agents it runs), **Sub-agent Call**, **프롬프트** (the first sentence, the `{variables}`, the length and the text), **연결 인프라**, **해석 못 한 지점**, **함수·코드 위치** (signature, full docstring, the `lgs://` ref, node options).

  A decision call's model name is not collected yet: it shows **모델 이름 미수집**. A map drawn in static mode (the import failed) now shows the panel too; before, it stayed empty.
- **State**: every field with its type and default (`int = 3`), reducer, the nodes that read and write it, and [its tags](#value-tags): Required or Optional as the class declares it, then who reads and writes it, or **Never set** when nothing fills it. One tab per schema; tabs that do not fit in one row fold into **+N ▾** (search, recent, grouped by module), and the schema you pick stays in the row.
- **Components**: everything the graphs call, one tab per kind with its count: **LLM, Embed, Decision, Tool, HTTP, HITL, Sub-agent**. **Scope** switches between all graphs and the graph you were looking at.
  - LLM rows show the prompt constants (click one for its text and where it is defined) and the output: the `with_structured_output` class with its fields (Required, Optional and the default of each), the bound tools, or text. Embed rows show the client and model. Decision rows show classifier calls (models that score choices instead of writing text, such as a `/v1/classify` endpoint): method, labels and the function. A decision call is counted once, not again as HTTP.
  ![Components, LLM tab: a prompt expanded with its text and definition](assets/model-calls.png)
  ![Components, Decision tab: the classifier call with its method and labels](assets/model-calls-decision.png)
  - Tool: one row per tool you can scan: a kind tile (HTTP, registry, local), the name with its argument signature (`search_hotels(city, nights = 1)`; an argument that can be left out is lighter), the first line of its description, the endpoint it reaches and the agents that use it, each with its own colour. Filter by kind or by agent (**Unused** lists tools nobody binds or calls; agents that do not fit in one row fold into **+N agents ▾**, the same searchable list) or type in the filter box; global search opens the tool. Click a row (or press Enter) for the details: the full description the model sees, every argument with its type, default, [tag](#value-tags) and description (from the schema, `Annotated[..., "doc"]` or the docstring's Args/Parameters section), and under it [who fills it](#who-fills-a-tool-argument), the full endpoint, and per agent the nodes that bind it (offer it to a model) and call it. **Expand all** opens every row.
  ![Components, Tool tab: one row per tool with kind, signature, endpoint and agents; a row opened to its arguments and nodes](assets/tools.png)
  - HTTP and HITL: every backend endpoint and every `interrupt()` site, grouped by graph and node. Sub-agent: each invoked graph with its calls, who invokes it and where it is built.
- **Entry points**: HTTP routes, one line each: the graph they run, how many values the caller must send, and whether they stream. A click on a row (or `Enter`) opens its details in place: for FastAPI the token, headers and request values, grouped by [tag](#value-tags) (Required, Optional, Unused), and the state fields it sets. **지도에서 보기** (show on the map) opens [the request panel](#api-request). A route that streams also has [its SSE events per situation](#sse-response). Model calls the API code makes itself (a startup check, not a node) are listed under it.
- **Inspection**: a self-check for secure-coding, LLM-agent, open-source, config and personal-data issues, with the Refactoring candidates as the 품질/리팩토링 tab (see [Inspection](#inspection-자체-점검) and [Refactoring](#trace-gaps-and-refactoring)).

Long lists end in a `+N` chip that expands in place (State's Read by / Output of past 8, a node's sub-agents past 8, Infra's environment variables past 8).

**Many sub-agents.** Rows of things that come from your code (sub-agent chips, State schema tabs, the Tools agent filter) look the same as before while they fit; past that they keep what fits and fold the rest into **+N ▾**. In every such list `↑` `↓` move, `Enter` opens, `Esc` closes and returns to the button, and `/` goes back to the search box. A trace replay with more steps than fit in the timeline gets a search button next to 다음 that jumps to a step by node name. The Flow draws up to 500,000 characters of Mermaid source (about 600 sub-agents in the shape of a dispatcher that calls each one from a node; 120 draw in under a second); past that the canvas says so and points to the sub-agent list and Copy Mermaid instead of going blank. Long descriptions expand on click. Older links such as `#tab=tools` still open the matching tab; `#tab=health` and `#tab=audit` (the removed Health view) open the Map.

<a id="sse-response"></a>
### SSE response

![SSE response: the situations on the left, the raw text of the normal end in the middle and the fields of the picked event on the right](assets/readme-sse.webp)

Since v1.52.0, redrawn in v1.53.0. For a FastAPI route that streams Server-Sent Events, Entry points has a button **SSE 응답 · 상황 N** (situations). The same button is in the API request panel. It opens the events the route sends, one situation at a time. A situation is one way the response can end, not one path through the graph. The list on the left groups them: the ways that run the graph (normal end, waiting for the user, early stop), the errors, and the ways that end without running it.

- **원문** (raw) is the middle of the screen and what opens first: the text as the server sends it, one line per `data`, all events open. What you select or copy is exactly that text, `\uXXXX` included when the server writes it so. Plain text is in the code. A dotted value is an example made from its type (`uuid4().hex`, a model's words). **코드로 확인 못함** means the code of this repo does not show it.
- **Who sends it.** Events stand under the one that sends them, with its colour and name: a node, the API code before or after the graph runs, its error handling, the API while it passes on what the graph gives, a model the API calls itself, or an API that answers without the graph. When the code does not show it (an own queue that several places write to, a helper that is given the event), the heading says **확인 못함**.
- The **strip** above the text is the order of the events in short. A click or `←` `→` goes to an event. The filters keep one sender, one event type, or only what is always sent. **모두 펼치기 / 모두 접기** opens or folds everything.
- The mark in front of an event: always sent, 있을 때만 (only when its condition holds), 반복 (sent several times), or 오류 전까지 나갈 수 있음 (may have gone out before the error). In an error situation those last ones start folded.
- **요약** (summary) shows one line per event with its field names.
- **이벤트가 더 있을 수 있음** lists what was found without a place in the order, and lines whose content is not known.
- The right side has every field of the picked event: type, 항상 (always) or 있을 때만, the fixed values, the situations that send it, the node (opens the Map there) and the code lines. In a narrow window it is under the event.
- **이 상황 복사** copies one situation. The arrow next to it has the options: messenger or Markdown, field list, branch and commit (on), node names, conditions and file locations (off, they contain internal names).
- The **×** on a situation hides it, on this computer only. 숨긴 상황 (hidden) at the end of the list brings it back.

How it is read: the source text only. It follows `StreamingResponse`, `EventSourceResponse` and `ServerSentEvent`, your own formatting functions, generators and queues, `get_stream_writer()` in the nodes of the graph, `interrupt()`, early returns, `raise` and `except`. Nothing is run, nothing is sent, no AI is used. If the import failed, it still works from the source.

What it cannot show: bytes passed on from another server, content made inside a library, WebSocket messages, and frameworks other than FastAPI. A repo deployed with `langgraph.json` alone gets a note, because LangGraph Server decides the format; `custom` events your nodes write are listed there.

**AI로 예시 채우기** (fill in the examples, in the app only). The AI the chat is connected to writes the dotted values, the content of events marked unknown, and one sentence about the situation. Only on a click.

- The app checks the answer itself: the same events in the same order with the same names, the same fields, the declared types, no change to a value the code fixes, nothing that looks like a secret or a real person's data. If it does not fit, the AI may correct it once. After that the code view stays and the reason is shown.
- Everything the AI wrote is marked **AI 추정** (AI guess), on the screen and in the copied text. **코드 기반 / AI 예시** switches between the two, and the copied text says which one it is.
- What is sent: the events of this situation and, if you allow code for this repo (the same setting as the chat), only the functions that send them. `.env` and key files, secrets and environment values are left out. The AI has no tools. `ai_chat: deny` in the team options turns it off.
- A result stays on this computer (`sse/` in the app's folder) and opens again without AI. When the events of that situation change in the code, it is no longer shown. 다시 만들기 replaces it, 삭제 removes it, and removing the project from the recent list deletes all of them.

### API request

![The API card above start and its panel, with the nodes that read the message marked](assets/api-request.png)

For FastAPI routes that run the graph, the Map draws a card above `start`: method, full path (nested `include_router` prefixes, `APIRouter(prefix=…)` and mounted apps included), the token kind and the number of headers and request values. Several routes: the card says **외 N개** and the panel has a list to choose from. No route found: no card. Trace replay shows no card, because a trace does not say which route it came through.

The card (or **지도에서 보기** in Entry points) opens the panel in the right panel's place:

- **Address**: the handler with its code button, whether the response is streamed, and the docstring.
- **토큰**: FastAPI security classes (`HTTPBearer`, `HTTPBasic`, `APIKeyHeader`, `OAuth2PasswordBearer`, …). An auth check you wrote yourself shows only the header it reads.
- **헤더**: declared headers, and headers the handler, its dependencies or middleware take by name (`request.headers.get("x-request-id")`). **필수 여부 모름** means the code reads the header but does not say whether it must be there; `request.headers.get("x-region", "kr")` is Optional with `= "kr"`.
- **이름을 알 수 없는 헤더가 더 있을 수 있습니다**: the code hands all received headers on (`f(request.headers)`, `dict(request.headers)`) or picks the name at run time. You get that line and the comment directly above it.
- **요청 값**: body, query, path, cookie and form values with type, default, description and the state field each goes into, in groups: **꼭 보내야 함** (has to be sent), **안 보내도 됨** (can be left out), **필수 여부 모름** and **받지만 안 씀** (accepted, never read). A value inside another one stays under it. Where a validator looks at a value, a line says so with its code: the tag is what is declared, and the validator can still refuse a request. Click a value to mark the nodes that read that field. No state field is shown unless the code proves it.
- **요청 예시**: a curl command with only the required parts. `$BASE_URL`, `$TOKEN` and the other placeholders are yours to fill in.

`Esc` closes the code first, then the marks, then the panel.

### Value tags

![A tool's arguments: Required, Optional and Injected tags, defaults after the type, and who fills each one](assets/value-tags.png)

One set of words everywhere a value is listed: API request (values, token, headers, the run form), Entry points, tool arguments, State, LLM output, environment variables, search results, Copy for Claude and `lgs mcp`. The tag says only whether the value has to be given. A default is written after the type like code.

| On the page | Meaning |
|---|---|
| **Required** | Has to be given. An API answers without it with an error, a tool does not run, an LLM answer is rejected, reading the environment variable fails. |
| **Optional** | Can be left out. The default beside the type is used instead; with no default shown, an empty value. |
| **Unused** | The request accepts it, but no API code reads it. Sending it changes nothing. |
| **필수 여부 모름** | The code takes the value out by name; whether it has to be sent is not written in the code. |
| **Injected** | A tool argument the code puts in. The model does not see it. |
| **Never set** | A state field that nodes read and nothing fills: no node, no API, no graph input. It is always its default. |
| `= value` | The default, written like code after the type. `= 실행할 때 정해짐` is a default worked out when it runs. A default of None is not written. |
| **LLM** | The model decides the argument, and no code that changes it was found. When some code treats every argument the same way (drops empty ones, changes their form), its line is named. |
| **Code** | The code fills the argument, with the expression shown. |
| **LLM → Code** | The model fills the argument and the code changes it before the tool runs. The expression shown is what is used; 비움 means the code takes the argument out. |
| **조건부** | The code changes it only when a condition holds; otherwise the model's value is used (or, for a value the code fills, the default). |
| **바뀔 수 있음** | The model decides the argument, and the code at the line shown writes to an argument whose name is only known when it runs. It may be this one. |
| **안 채움** | The code runs the tool without this argument, so its default is used. |
| **확인 못 함** | Who fills the argument could not be read from the code, for example when the tool is run by code the map cannot follow. |
| **Read + written** | A state field that nodes read and nodes write. |
| **Read only** | A state field that nodes read and no node writes. An API, the graph's input or the default fills it. |
| **Written only** | A state field that nodes write and no node reads by name. |
| **Input only** | A state field an API fills and no node reads or writes by name. |
| **Not used** | A state field no node reads or writes. |
| **API input** | A state field an API route fills. |

Rest the pointer on a tag, a default or a who-fills mark (or tap it) for a card with the meaning and what it is for this value. With the keyboard, `Tab` reaches the first tag of a list, the arrow keys go to the next ones and `Esc` closes the card.

**Unused** and **Never set** are said only when the code proves it; one doubt and there is no tag. Unused is not said when the request goes somewhere the map cannot follow (`model_dump()`, `**body`, the whole object passed to a library, `getattr` with a variable, the raw request, a validator that looks at the field). Never set is not said when any writer's names cannot be read (`Command(update=load())`, `**state`), when the field's name appears in another place it could come from (a config file, a client, a test), or when `langgraph.json` serves the graph, because then any caller can send any field.

Environment variables: `os.environ["X"]`, a settings field without a default, and `getenv("X")` followed by a check that stops the program are Required. When several places read one name, the strictest is shown and the detail lists each. Values in `.env` are never read, and a default that looks like a secret is masked.

#### Who fills a tool argument

![Two tools run through one shared executor: LLM, LLM → Code, conditional, and an argument that may be changed](assets/tool-fill.png)

The map follows the argument object from the model's tool call to the tool's run and writes what it finds under the argument, with the code line:

- **LLM**: the model sees the argument and no code on the way changes it.
- **Code**: a node calls the tool with that value, or it is injected (`InjectedState`, `InjectedToolCallId`, `ToolRuntime`, `RunnableConfig`).
- **LLM → Code**: the model fills it, then the code changes it (`args["user_id"] = state.user_id`), or a person edits it at an `interrupt()`. **조건부** means only under a condition. When different cases put in different values they are listed (`a` 또는 `b`), and **비움** means the code takes the argument out.
- **LLM, 바뀔 수 있음**: the code writes to an argument whose name is only known when it runs (`args[k] = ...` with `k` from a database or a setting the map cannot read). It may be this one, so the line is shown and nothing more is claimed.
- **안 채움**: the code runs the tool and does not give this argument, so the default is used.
- **확인 못 함**: the map could not follow the code that runs the tool. Nothing is claimed.

The tool may run through shared code. The map follows the call through helper functions and methods (`self.execute(...)`, a method of a base class, `super()`), tools picked by name (`next(t for t in tools if t.name == name)`, a dict of tools), a new dict or message built from the call, calls kept in the state for a later node, and copies that treat every argument the same way. A method of a base class is read with the settings of the class the graph really uses, so two agents that share one executor get their own answers. Conditions such as `if "user_id" in tool.args_schema.model_fields` are worked out per tool.

A copy made for a log, a cache key or a preview does not count. When agents that share a tool differ, there is one line per answer with the agent's name. It stays at 확인 못 함 when it is not sure: middleware or a wrapper that can change the call, a tool that is handed to other code instead of being run, arguments built by code the map cannot read. An argument the model copied from an earlier message is still LLM: which message it came from is not in the code.

How it is read: your source text, plus FastAPI's own route list and `app.openapi()` when the project was imported. No request is sent, no lifespan or dependency runs, and app factories are not called. When the import failed, the panel says it read the code only. Defaults and descriptions that look like secrets are masked. Headers that an API gateway or proxy adds are not in your repository, so they cannot appear. Other web frameworks keep the plain Entry points table.

### Keyboard

| Action | macOS | Windows / Linux |
|---|---|---|
| Go to Map, State, Components, Entry points, Inspection, Infra | `⌘1` … `⌘6` | `Ctrl+1` … `Ctrl+6` |
| Go to Versions (app only) | `⌘7` | `Ctrl+7` |
| Go to Code (app only) | `⌘8` | `Ctrl+8` |
| Find a file by name (app only) | `⌘P` | `Ctrl+P` |
| Search the project's code (app only) | `⌘⇧F` | `Ctrl+Shift+F` |
| Find in the open file (Code) | `⌘F` | `Ctrl+F` |
| Go to the definition of a name (Code) | `⌘`+click, `F12` | `Ctrl`+click, `F12` |
| List the places that use a name (Code) | `⇧F12` | `Shift+F12` |
| Back / forward through the places visited (Code) | `⌃-` / `⌃⇧-` | Windows `Alt+←` / `Alt+→`, Linux `Ctrl+Alt+-` / `Ctrl+Shift+-` |
| Fold the sidebar to icons, or unfold it | `⌘\` (or `⌘B`) | `Ctrl+\` (or `Ctrl+B`) |
| Toggle the right panel | `⌥⌘B` | `Ctrl+Alt+B` |
| Ask about the screen (app only) | `⌘K` | `Ctrl+K` |
| Voice input: start, stop (app only) | `⌘E` | `Ctrl+E` |
| Search map items, files and code (`↑` `↓` `Enter`; `Tab` changes the area) | `/` | `/` |
| Flip the flow between top-down and left-right | `L` | `L` |
| Open or close 크게 보기 (the flow over the window); `/` inside it finds a node | `F` | `F` |
| Close a popover or the Ask box, then the code beside the panel, the search results, the received-state list, the field panel, the drawer, the opened sub-agent, the selection, then 크게 보기, then go back one screen | `Esc` | `Esc` |
| Back to the previous screen (also the mouse back button; in Code it first goes back through the places visited) | `⌘[` | `Ctrl+[` |

**크게 보기** in the Flow panel header, next to the direction toggle (or `F`), lifts the Flow panel over the whole window: the same drawing with its selection, expanded sub-agents, replay and comment pins, re-fitted to the bigger space (and, on 자동, the direction is picked again for the wider panel). A node opens its detail as a drawer over the right side, and the drawing moves so the node stays in view; a sub-agent opens its graph in a wider drawer. `/` opens a small find: type part of a node name, `Enter` goes to it. `Esc` closes one thing at a time: the find, the drawer, then the big view; `F` or ✕ closes it too. It is not remembered: the app opens in the normal layout. To get only more width, fold the sidebar (`⌘\`) and the right panel (`⌥⌘B`).

### Decision models and other custom model calls

Decision calls are found by name: a project function whose module or class looks like a classifier client (`decision`, `classif`) and whose name is a decision verb (`choose`, `choice`, `noyes`, `score`, `classify`, `decide`, `ask`), or an HTTP call to a `/decision` or `/classify` URL. When your client is named differently, list it in `pyproject.toml` (patterns match `module.qualname` of a project function, or an HTTP URL):

```toml
[tool.langgraph-swagger.model_calls]
decision = ["myapp.clients.classifier.*", "*/v1/score"]
llm = ["myapp.clients.gateway.complete"]
embedding = ["myapp.clients.vectors.embed_*"]
```

A word that names your own classifier everywhere (its client module and its endpoint) can instead go in a per-user file, outside every repo, so it is never committed: `~/.config/langgraph-swagger/config.toml`

```toml
[model_calls]
decision_words = ["myclassifier"]
```

Each word is added to both name checks above (client module or class, and URL).

## Infra view

**Infra** (`⌘6`) shows what the agent uses (databases, models, outside APIs), what each is for and which code uses it. It is read from the repo's own files during the build: no cloud login, no network, no database connection, no AI call. Separately from the map, the app can [connect to the project's PostgreSQL and MongoDB](#connect-to-a-database) when you ask it to.

| Files | What is read |
|---|---|
| Terraform `.tf`, `.tf.json`, `*.tfvars` | resources and modules, names with `var.` / `local.` filled from defaults (each `*.tfvars` file is a variant such as `prod`), `count` / `for_each`, container `env {}` blocks and `app_settings`, a `secret {}` followed one hop to the Key Vault secret and what it was made from. A local module is read one level deep with the caller's arguments; a registry module is listed as 확인 안 됨 |
| `Dockerfile`, docker compose | base image, `EXPOSE`, `ENV` names; services, images, ports, `depends_on`, env names and the host inside each value (`redis://cache:6379` points at the `cache` service), `env_file`, `profiles`, `extends`, `docker-compose.override.yml` merged in |
| Kubernetes manifests | workloads (Deployment, StatefulSet, Job, CronJob ...), `env`, `envFrom` (ConfigMap keys expanded; a Secret is 확인 안 됨), Services, Secret key names only. A folder with `kustomization.yaml` is marked 추정 (an overlay may patch it); Helm templates are read as text and marked 추정 |
| `.github/workflows` | deploy steps: `az containerapp update`, `az acr build`, `kubectl`, `helm`, `terraform apply`, `alembic upgrade`, the Container Apps deploy action |
| LiteLLM config | `model_list` aliases and their models, `os.environ/...` names |
| `.env.example` (`.sample`, `.template`) | names only. The real `.env` is never opened |
| `.sql` files | `CREATE TABLE`, `ALTER TABLE`, `COMMENT ON TABLE` and `COMMENT ON COLUMN`, `--` comments above a table and at the end of a column's line |
| Python | Alembic `upgrade()` in revision order (batch ops, renames, drops, `op.execute` DDL), SQLAlchemy 1.x / 2.0 and SQLModel models (with `comment=`, `doc=` and `description=` of a column), `Table()`, table names in SQL strings, env names (`os.getenv`, `os.environ`, pydantic `BaseSettings` with `env_prefix` and aliases) |

The tabs:

- **Storage**: every store the code connects to, by type: Relational, Document, Key-value, Vector, Object. LangGraph's own checkpoint database is a separate row when its address variable differs. Click a store for its tables, collections or keys. The bar at the top stays while you move between them: the store, its variable, its purpose, and the connection. The list starts with the number of all tables. When LangGraph keeps tables there too, they are in groups: **Project**, **Checkpoint** and **Store**. Each group shows its count and where its structure was read: `프로젝트 코드`, `LangGraph 기본값` (the columns LangGraph's own classes create, built into this app) or `DB`. Tables of a connected database that the code never names are in the group **DB only** (see [Connect to a database](#connect-to-a-database)). With more than 20 tables the list has a name filter; from there the arrow keys move through the list. Click a table for its page:
  - the **purpose** first, always with where it was read. The order is: the fixed text for LangGraph's own tables, the model class docstring, the SQL comment, and for a store the first docstring line of the file (or class) that connects to it and does nothing else. A helper that only opens connections for other files does not count, and when no file is clearly the owner the page says 설명 없음; a purpose is never made up.
  - **Schema**: one line for each column with its description (when the code states one), type, PK / FK, and how many places write and read it. Click a column for those places: the nodes, API routes, tools or functions, with file and line. A name the queries use but no definition has is listed apart. `사용 코드 못 찾음` means that no use was found in this repo; it does not mean that the column can be deleted.
  - **Used in**: every place in the code that writes or reads the table, with its function, columns, file and line.
  - The checkpoint tables have one more tab, **State fields**: the fields that are stored, with the ones to look at first on top: a field whose reducer appends, a message list, documents, table rows, bytes, a whole API response. Each gives its reason and the code line. A field is marked as doubling only when an appending reducer meets several nodes, or a loop, that return the whole State again. These are read from the code, so they are estimates, not sizes.
  - **DB에서 크기 확인** opens a dialog with two read-only PostgreSQL queries to copy (**필드별 비중**, the share of each State field in a sample of rows, and **가장 큰 행**, the largest rows of the whole table) and a box for the result: `psql` output, CSV, tab-separated or a markdown table, up to 1 MB and 5,000 lines. The app does not run these queries itself. What you paste is read in the page only: it is not sent, logged, given to the AI chat or put in exported files. **이 컴퓨터에 저장** keeps the numbers and field names in the app's own folder until you press 지우기 or remove the project. The sample query can miss a few very large rows; the dialog says how many rows it looked at.
  - **확인 못함** lists the places whose table the code does not show, with the reason. **Relations** is the diagram: the final schema after all migrations, merged with the models, foreign keys drawn, columns from the last migration marked green, and which node reads or writes each table.
  - Found in the code: SQL statements (parsed with [sqlglot](https://github.com/tobymao/sqlglot)), SQLAlchemy / SQLModel, MongoDB, Redis key patterns, Qdrant and Chroma collections, Elasticsearch / OpenSearch indexes, Blob Storage, and the tables of LangGraph's checkpointers and stores.
  - The reading stops after a fixed amount of work, not after a time, so the same code gives the same page on any computer. When a project is too large to read to the end, every tab says so, with what may be missing and the files that were not read. An open-source project of 190 Python files used 4% of the limit.
  - Limits: a table reached only through a project's own wrapper protocol may not be found, a name put together at run time is 확인 못함, Django models are not read, and the size queries are for PostgreSQL only.
- **Models**: LLM, Decision and Embedding models. The page of a model has its client, the variable that holds its endpoint, the parameters written in the code, and each caller with its method, tools and output schema (or the labels of a decision model). A name or an endpoint is followed through functions, classes, tuples and dictionaries to the variable it is read from, and names asked of a settings object of the project (`settings.get("trip-plan-url")`) count too. When the value can come from more than one variable the others are shown after **또는**. A model whose name is decided at run time is listed without a name, with the file and line its value comes from. A model asked over plain HTTP (`/v1/embeddings`, `/v1/chat/completions`) is listed here, not under APIs.
- **APIs**: outside HTTP services and SDKs, the endpoints called and who calls them. An address taken from a variable is shown by the variable's name, and calls are grouped by it. When the variable is not found the entry gives the file and line the address comes from.
- **By node**: choose a node or an API endpoint to see the tables and columns, models and APIs it uses. The node panel on the Map opens this page.
- **Disconnected**: services in the deployment files that the agent's code never connects to, such as the databases of a self-hosted Langfuse. It does not mean an outage.
- **Environment**: every name the code reads or a file sets, its kind (비밀, 주소, 설정), [whether it has to be set and its default](#value-tags), where it is read and set, the resource it points to, and a short reason when something looks off: 배포 설정에 없음 (read without a default, set nowhere in Terraform / compose / k8s), 읽는 코드 없음, 이름 미상 (built at run time). Values are never shown because they are never read.
- **Deployment**: the agent's nodes on the left, data stores and LLM / external services to the right, ops (Key Vault, registry, monitoring, CI deploy) in a row below. A line is a node using a resource, found on the analyzer's call path: a client method (`redis.lpush`, `Session.add`, `CosmosClient...`) with its read / write, the tables in its SQL or ORM class, the env names its client was built from, an LLM call whose model is a gateway alias. The button at the top right picks which definition to look at (Terraform default or a `tfvars` variant, compose, k8s); sources are never merged. The legend at the bottom filters lines by confidence.

### Connect to a database

In the app (not in an exported map), every PostgreSQL and MongoDB store under **Storage** has a **연결** button. Nothing connects until you press it, and nothing connects by itself when the app starts or after a connection was lost. Up to v1.59.0 the app never opened a database.

**The address.** **프로젝트 설정** uses the variables the code connects with: the values typed in this app, the chosen environment file, the project's `.env`, then the app's own environment, in the order a run uses. The dialog shows the variable, where its value was found, the address, the database and the account, never the password. **직접 입력** takes them by hand. For Azure Database for PostgreSQL choose **Azure 로그인 (az login)**: the app asks the Azure CLI for a token at every connection, does not keep it, and sends it only over TLS. This login was tested with a stand-in for the Azure CLI, not with an Azure server.

**The driver** is installed the first time you connect: psycopg (about 4.5 MB) or pymongo (about 1.4 MB), wheels only, fixed versions, into the app's own folder (`drivers/`), so an app update does not remove it. In a closed network the dialog lists the wheel files for your computer and the folder to put them in.

**The structure of the database.** After connecting, the app reads the structure of the whole database once, in the background; the connection can be used meanwhile. PostgreSQL: tables, views, materialized views, partitioned tables (the parent only) and foreign tables that this account may read, outside the system schemas, with columns, types, NOT NULL, primary and foreign keys and comments. Column defaults are not read, since they can hold values. MongoDB: collections and views, the fields a validator names, and the names and types of the top-level fields in the newest 20 documents. The server turns the documents into names and types itself, so no value is sent. Names that look like data (a date, an id, an address) are left out, and when more than 10 names appear in one document each, or more than 100 names remain, only the fields most documents share (or only `_id`) are kept.

- Tables the code does not name are listed under **DB only**. The schema's name is shown when it is not in the search path or when two tables share a name.
- In **Schema** the code and the database are merged: `DB에만 있음`, `코드에만 있음`, and both types when they differ (`String(16)` and `varchar(16)` are the same). In MongoDB a field that is only in the code says `표본에 없음`, because only some documents were read. The code's description comes first, then the database's comment.
- It is kept on this computer, one file for each project and database (address, port, name), readable by your user only, in the app's own folder (`schemas/`). It holds no password, account, row or number of rows, and it is never part of the map, an export, Copy for Claude, the AI chat or a log. It is read again at every connection and with **다시 가져오기**; **저장한 스키마 삭제** removes it, and so does removing the project from the app.
- After disconnecting the same lists stay, with the time they were read and the database they came from. When several databases were connected through one variable, choose which one to show.
- Limits: 2,000 tables, 400 columns for each table and 60,000 in all, 10 seconds. The page says what was cut or what the account may not read. If reading fails, the connection still works. **Relations** draws the database's own foreign keys as dashed lines between the tables and columns it already shows; DB only tables are not added there.

**What a connected database adds besides**: the approximate number of rows of each table, a **Data** tab (100 rows a page, newest primary key first) and **Query**. Click a table in Query to fill in a query, `⌘Enter` (`Ctrl+Enter`) runs it. A query returns at most 500 rows or about 4 MB and stops after 10 seconds or when you press **중지**. Click a cell for its whole value.

**Read-only** is how every connection starts, with two layers: the app reads the statement and lets only queries through (a list of functions known to only read; MongoDB: `find`, `findOne`, `aggregate`, `countDocuments`, `distinct`), and the database runs it in a read-only transaction that is always rolled back. A function made in your own database is refused, since the app cannot know what it does. An account that may only read is still the safest.

**Changing data.** Switch on **데이터 수정 허용** in the bar. The dialog repeats the address, the database and the account, and the bar stays red while the switch is on. It belongs to that one connection and is off again after 연결 끊기 or closing the app.

| | PostgreSQL | MongoDB |
|---|---|---|
| Allowed | one `INSERT`, `UPDATE`, `DELETE` or `MERGE`, with `WITH` and `RETURNING` | `insertOne/Many`, `updateOne/Many`, `replaceOne`, `deleteOne/Many` |
| Before **적용** | the statement has run in an open transaction and the number of changed rows is shown | nothing has run; the matching documents are counted and a few are shown |
| **되돌리기** / 취소, 60 seconds, closing the page or the app, a lost connection | rolled back. Sequence numbers, and what a trigger did outside the database, stay | nothing was run |
| After **적용** | saved | saved, cannot be undone; the number may differ if the data changed in between |

A change without a condition says how many rows of which table it touches and asks you to type the table's name. If the connection breaks in the middle of 적용 the app says that the result is unknown and never tries again by itself. Still refused with the switch on: changes to tables, indexes, rights and settings, `COPY`, `DO`, `CALL`, several statements at once, `$out`, `$merge` and JavaScript on the server.

**Where the data goes**: only the structure described above is kept on disk. Passwords, queries and rows are kept in memory, not in a file, a log, the map, Copy for Claude, the AI chat or the MCP server. Right-click › AI에게 질문하기 is off on these rows. There is no export, no saved query and no editing in the table. Redis, vector and file stores have no connection.

### Earlier versions

Before v1.57.0 the tabs were 구성도 (now **Deployment**), 데이터 (now **Storage**) and 환경 변수 (now **Environment**). Old links open the new tabs. A map drawn before v1.57.0 opens as it is, without purposes, models and APIs; **다시 분석** adds them.

Confidence: **확인됨** = the code's use and a definition match by exact name; **추정** = only one side, a name with unresolved `var.` parts, a module-level client, an overlay, or names that differ only in case or `-`/`_`; **미확인** = defined but unused, a remote module, `envFrom` secrets, an env name built at run time.

Node links need the live analysis: in 정적 분석 모드 the tab still shows what the files define and says there are no links. The node panel on the Map has a **연결 인프라** row with a link to **By node**, and the legend's **Infra** chip highlights the nodes that use something. **Copy for Claude** and the AI chat (`get_infra`) get the same information as text, without values. **Versions** also lists added or removed resources, tables, columns and node links.

Try it: open `examples/travel_infra` in the app (or `cd examples/travel_infra && lgs build travel_agent.graph:create_graph`).

Limits: without PyYAML in the project's environment, a small built-in reader reads the YAML files (everything compose, Kubernetes and Actions files normally use; a file it cannot read is listed as skipped). Files over 1 MB are skipped, the scan stops after 5 seconds and says what it read, at most 200 resources are kept. Not read yet: Bicep, Helm rendering, Django and Prisma models, infra in another repo. Brand marks come from Simple Icons 16.41.0 (see [Credits](#credits)); Azure services use the app's own line icons.

## Use it from a coding agent

Every item on the page has a ref, and the CLI prints the same facts the page shows, as markdown:

```bash
langgraph-swagger show                                 # graphs, totals, coverage
langgraph-swagger show lgs://graph/main                # flow: nodes, edges, branch conditions
langgraph-swagger show lgs://node/main#supervisor      # reads, writes, calls, routes
langgraph-swagger show lgs://field/MainState.final_answer
langgraph-swagger show lgs://tool/get_fare
langgraph-swagger show gaps                            # what the map could not draw, and why
langgraph-swagger show refactor                        # Refactoring candidates with their evidence
langgraph-swagger show inspection                      # Inspection findings (자체 점검)
langgraph-swagger inspect . --html report.html         # Inspection without a map (no import, no network)
langgraph-swagger inspect --selftest                   # the rules on the bundled test corpus (published numbers)
langgraph-swagger find final_answer                    # search
langgraph-swagger show all > map.md                    # the whole map in one file
```

This works with any agent that can run a command or read a file.

### MCP server (`lgs mcp`)

`lgs mcp` (also `uvx --from git+https://github.com/WontaeKim89/langgraph-swagger@v1 langgraph-swagger mcp`, which needs git) serves the map over MCP on stdio, so Claude Code, Codex, Cursor, VS Code and any other MCP client can query it without the app. Setup snippets for each client are in the [README](README.md#use-it-from-claude-code-codex-cursor-mcp).

What it does when a client starts it:

1. The project is the folder the client starts it in (or `--root`), walked up past package folders like `lgs` does. A home or top-level folder is refused.
2. The graph is found the same way as `lgs` (`.langgraph-swagger/build.json`, `langgraph.json`, then `create_*graph`-style names). `--target module:attr` names it. When nothing is found, every tool answers `No LangGraph graph found under <folder>` with what to do.
3. The map is drawn right after start (in the background) when it is missing or older than the code, and again on the next call after a `.py` or infra file changes. The build is the app's: the project's `.venv` / `venv` / `$VIRTUAL_ENV` / `LGS_PYTHON` imports the graph with outbound network blocked and placeholder keys, and without one (or when only `uv run` would work, which would create `.venv` and download) the map comes from static analysis, as in the app. `PYTHONDONTWRITEBYTECODE` keeps `__pycache__` out of the repo, merge history comes from local git only (no `gh` call), and the build's output stays in `.langgraph-swagger/`.
4. `compare_versions` draws both commits by static analysis from `git archive` (unpacked under `.langgraph-swagger/mcp-versions/`, removed after; the last 8 maps are kept), so old code is never imported.

| Tool | Answers |
|---|---|
| `overview` | graphs and sub-graphs with counts, call totals, HTTP routes, coverage, imported or static-only |
| `get_graph` | one graph's nodes, edges, conditions, state schema, parent and sub-graphs |
| `get_node` | file:line, docstring, state reads / writes, LLM / tool / HTTP calls, routes out |
| `find_path` | shortest route between two nodes |
| `search` | nodes, fields, tools matching text |
| `state_field_usage` | who reads and writes a field, with file:line, and where it is declared |
| `who_uses_tool` | who binds or calls a tool, its endpoints |
| `list_llm_calls` | every LLM / embedding / decision call site |
| `list_entry_points` | HTTP routes, whether they invoke the graph, state they fill; for FastAPI the full path, token, headers, request values and a curl example |
| `get_infra` | resources, tables with their purpose, models, outside APIs, env names (never values) and which node uses them |
| `list_versions` | merges or commits on a ref (local git) |
| `compare_versions` | commits, files and map difference between two refs |
| `get_refactor` | Refactoring candidates, or `gaps: true` for what the map could not draw |
| `get_inspection` | Inspection findings with CWE and standard tags, filter by `severity` / `rule` |
| `read_source` | up to 200 lines of a repo file, secrets refused or masked |
| `rebuild_map` | draw the map now |

Answers are capped at 60,000 characters. With `--app` (how the app's chat starts it) the server does not build the map itself and adds the screen tools (`highlight`, `focus`, `open_view`, `show_code`).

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
| `show [summary\|graphs\|llm\|audit\|gaps\|refactor\|inspection\|all\|<ref>\|<name>]` | Print part of the map as markdown |
| `inspect [path] [--json\|--csv\|--html\|--md\|--sarif\|--sbom FILE] [--osv FILE] [--side] [--fail-on high\|medium\|low]` | Inspection on a folder, no map needed; `--fail-on` exits 1 for CI |
| `inspect --selftest` | Run the rules on the bundled test corpus: hits, false positives, rules fired (exit 1 on any miss) |
| `osv-import <all.zip>` | Import the OSV PyPI dump for offline open-source checks |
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
lgs://refactor/gaps
lgs://refactor/<all | rule id>
```

The chat and `lgs mcp` have the same as the `get_refactor` tool (`gaps: true` for the gap list).

## Keep the map current

`watch` follows a branch and rebuilds the map whenever it moves, for example after every merge to `dev`. Give it a checkout that exists only for the map, so it can move that checkout freely:

```bash
git worktree add --detach ../my-agent-map origin/dev
langgraph-swagger build my_agent.graph:create_graph --root ../my-agent-map
langgraph-swagger serve --dir ../my-agent-map/.langgraph-swagger --live &
langgraph-swagger watch --dir ../my-agent-map/.langgraph-swagger --branch dev --checkout --setup "uv sync --frozen"
```

Every `--interval` seconds (default 300) it fetches `origin/dev`. When the commit changed it moves the checkout there, runs `--setup` if a lock file or `pyproject.toml` changed, and rebuilds. With `serve --live`, open pages reload by themselves and the header shows which commit the map is from. It refuses to move a checkout that has uncommitted changes. `--once` does a single check, for cron or CI.

## Inspection (자체 점검)

Inspection (`⌘5`, the old Refactoring slot; `#tab=refactor` links still work) is a pre-check for what a customer's source-code security review, SCA and config review usually flag, run while the code is still being written. It reads code, config and lock files only, like Refactoring: no import of your code for these rules, no run, no LLM, no network. Every finding has `file:line`, the rule that fired and criterion tags for the rule and the standard items it maps to.

**This is a self-check (자체 점검 결과), not an official diagnosis.** It does not replace the 행안부 소프트웨어 보안약점 진단 or a financial-sector security review. The mapping to standard items is ours.

### Applied standards (적용 기준)

A strip at the top of Inspection, and the cover of the HTML report, names every criterion with its edition:

| Criterion | Edition | How it is used |
|---|---|---|
| **LGS 자체 규칙** (our own rules) | the app version, e.g. v1.30.0 · 29 rules (+ 13 Refactoring rules) | What no standard covers: LangGraph / LLM-agent checks (graph structure, State, tool / LLM call patterns, checkpointer `thread_id`, refactoring). Every finding carries `LGS-<rule id>`, so each one has at least one criterion tag. Evidence: the published rule test below |
| KISA Python 시큐어코딩 가이드 | 2023 개정 | item mapping (46 implementation-phase items) |
| 행안부 SW 보안약점 진단가이드 | 2021 | item mapping (49 = the KISA 46 + 3 C memory items) |
| CWE | 5.1 (coverage against the CWE Top 25 2025) | item mapping, the shared key for other tools and SARIF |
| OWASP Top 10 | 2025 | category mapping (a linked category is not a fully checked category) |
| OWASP Top 10 for LLM Applications | 2025 | item mapping (the 2026 list renumbers items, so the edition is always written: `LLM05:2025`) |

Referenced only (no item links): OWASP ASVS 5.0.0, CIS Docker Benchmark 1.8.0, 개인정보의 안전성 확보조치 기준, ISMS-P 인증기준, NIST SSDF (SP 800-218). The table ships inside the package (`standards.json`, table version `2026.12`) and changes only with a release; nothing is fetched while checking. Only item numbers and short titles are bundled, never guide text (the KISA guide is 공공누리 출처표시·상업적 이용금지·변경금지); each standard links to its original.

**기준 대응표** (button in the strip; each edition chip opens its row) shows, per standard, the items with at least one rule (규칙 연결), items a static rule could check but none exists yet (규칙 없음), and items code alone cannot decide (판정 불가), with every item listed and its rules. "Linked" means a rule exists for the item, not that every case is found; the three numbers are always shown together (KISA 46 → 17 · 21 · 8). The mapping of `shared_thread_id` is CWE-488 only: the KISA item also cites CWE-543 (singleton without synchronization), which is a different problem.

Tabs: **전체 · 보안약점 · LLM·에이전트 · 오픈소스 · 설정/IaC · 개인정보 · 품질/리팩토링** (empty categories are hidden). 품질/리팩토링 is the Refactoring view below, unchanged. **전체** lists every category, the 품질/리팩토링 candidates included (each with its 삭제 후보 / 수정 후보 mark; picking one opens the Refactoring detail with its patch). Their severity: 수정 후보 = 중간 (a defect that shows at run time: an always-empty field, a HITL that cannot resume, an HTTP error that fails the graph, duplicated code), 삭제 후보 = 낮음 (code that never runs); 높음 stays for exploitable security findings. The severity filter, search, 기준 항목 (`LGS-<rule>`), selection, GitHub issues and every export (CSV, HTML, Markdown, SARIF) use the same mapping, and **판단 기준** shows it as a table. Filters: severity (높음 · 중간 · 낮음), search (file, rule or any tag: `CWE-89`, `KISA 1-1`, `A05`, `LGS-sql_injection`), **기준 항목** (one tag, grouped by standard, with counts), **테스트·스크립트 N건** (findings under `tests/`, `scripts/`, `examples/`, `docs/`, `bench/`, off by default), **제외 N건 보기**.

Each row and the detail show the criterion tags: `LGS-<rule>` first, then e.g. `KISA 1-1` (절-항 of the KISA guide), `CWE-89`, `OWASP A05:2025`, `LLM01:2025`. A tag opens **판단 기준** at that rule with the standard's row marked. The detail adds the sentence the rule proves, the evidence, the code around it and **고치는 법**. **판단 기준** (and the **?** next to a finding) opens one page for every rule, Inspection and Refactoring together: it starts with the applied standards and our rules' test result, and each rule shows its criterion table (standard · edition, item, official title, relation 같음 / 일부 / 관련).

### Rules (29)

Only class-a rules are in this version: the code's shape alone settles them. When a rule is not sure, it stays quiet.

| Category | Rule | KISA Python (2023) | CWE | OWASP |
|---|---|---|---|---|
| 보안약점 | SQL 삽입: a value slot of an SQL string filled by f-string / `+` / `%` / `.format` (table-name slots, `IN ({placeholders})` and bound parameters are left out) | 입력데이터 검증 및 표현 1 | 89 | A05 |
| 보안약점 | 코드 삽입: `eval` / `exec` with a non-constant argument | 입력 2 | 94, 95 | A05 |
| 보안약점 | OS 명령어 삽입: `shell=True` or `os.system` / `os.popen` with a variable | 입력 5 | 78 | A05 |
| 보안약점 | XML 외부 개체 참조: `XMLParser(resolve_entities=True)`, sax `feature_external_ges` on | 입력 8 | 611 | A02 |
| 보안약점 | 잘못된 권한 설정: `chmod` with world-writable bits, `umask(0)` | 보안기능 3 | 732 | A02 |
| 보안약점 | 취약한 암호 알고리즘: DES, 3DES, RC4, Blowfish, IDEA, CAST5, ECB mode | 보안기능 4 | 327 | A04 |
| 보안약점 | 하드코드된 중요정보: known token formats, or a secret-named variable holding a 12+ character value (placeholders, env reads, `PUBLIC`/`ANON` names left out) | 보안기능 6 | 259, 321, 798 | A07 |
| 보안약점 | 충분하지 않은 키 길이: RSA / DSA under 2048 bits | 보안기능 7 | 326 | A04 |
| 보안약점 | 부적절한 전자서명 확인: `jwt.decode` with `verify_signature: False`, `verify=False` or `"none"` | 보안기능 10 | 347 | A08 |
| 보안약점 | 부적절한 인증서 검증: `verify=False`, `_create_unverified_context`, `CERT_NONE`, `check_hostname = False` | 보안기능 11 | 295 | A04 |
| 보안약점 | 신뢰할 수 없는 데이터 역직렬화: pickle, dill, marshal, jsonpickle, shelve, `yaml.load` without SafeLoader, `torch.load` without `weights_only=True`, `pickle_fallback=True` | 코드오류 3 | 502 | A08 |
| 보안약점 | 남은 디버그 코드: `FastAPI(debug=True)`, `app.run(debug=True)`, `breakpoint()`, `pdb.set_trace()` | 캡슐화 2 | 489 | A02 |
| 보안약점 | 취약한 API 사용: `tempfile.mktemp`, telnetlib, `ftplib.FTP`, `ssl.wrap_socket`, SSLv2/3 · TLSv1/1.1 | API 오용 2 | 242, 676 | A06 |
| LLM·에이전트 | LLM 응답 실행: a model's `invoke` result passed to eval / exec / shell / SQL in the same function | 입력 2·5 | 94, 78 | LLM05 |
| LLM·에이전트 | 종료되지 않는 반복: `recursion_limit` over 1000 | 시간 및 상태 2 | 674, 835 | LLM10 |
| LLM·에이전트 | 잘못된 세션에 의한 정보 노출: a constant `thread_id` inside a function (tests, `__main__` blocks left out) | 캡슐화 1 | 488 | LLM02 |
| LLM·에이전트 | timeout 없는 HTTP 호출: `requests.get/post/...` without `timeout` (requests waits forever by default) | (46개 밖) | 400 | LLM10 |
| LLM·에이전트 | jinja2 프롬프트 템플릿: `template_format="jinja2"` with a non-constant template | (46개 밖) | 1336 | LLM01 |
| 오픈소스 | 알려진 취약점이 있는 패키지: a pinned version listed by the imported OSV DB (aliases of one flaw count once; the first fixed release is shown) | (SCA) | 1395 | A03, LLM03 |
| 오픈소스 | 버전 고정 없음: no lock file and requirements without `==` | (SCA) | 1357 | A03 |
| 오픈소스 | GPL 계열 라이선스: an installed, pinned package under GPL / AGPL (LGPL left out) | (SCA) | | A03 |
| 설정/IaC | 무결성 검사 없는 코드 다운로드: Dockerfile `curl … \| sh`, `ADD http…` | 보안기능 15 | 494 | A08 |
| 설정/IaC | CORS 전체 허용 + 쿠키: `allow_origins=["*"]` with `allow_credentials=True` | (46개 밖) | 942 | A02 |
| 설정/IaC | 디버그 로그 레벨 고정: `basicConfig(level=DEBUG)` / `setLevel(DEBUG)` as a constant | 캡슐화 2 | 489, 532 | A09 |
| 설정/IaC | root 로 실행되는 컨테이너: no non-root `USER` in the last Dockerfile stage | 보안기능 3 | 250 | A02 |
| 설정/IaC | 고정되지 않은 베이스 이미지: `FROM` without a tag or `:latest` | (46개 밖) | 1357 | A03 |
| 설정/IaC | git 에 올라간 비밀 파일: `.env`, `*.pem`, `id_rsa`, ... tracked by git (never opened) | 보안기능 6 | 538 | A07 |
| 개인정보 | 주민등록번호: a resident registration number whose check digit is right | 보안기능 5 | 359 | LLM02 |
| 개인정보 | 카드번호: 13–19 digits passing Luhn (public test numbers left out) | 보안기능 5 | 359 | LLM02 |

Not checked in this version, listed under the list and in the report so zero never reads as safe: the 22 class-b items of the KISA list (path traversal, XSS, SSRF, CSRF, weak hashes, exception handling, ...), the 8 class-c items (authorization, login throttling, ...), values that flow through more than one function, Terraform / compose / Kubernetes, and graph cycles with no path to END.

Rule test (published, reproducible): the package ships a corpus with 59 planted lines and 38 look-alike safe lines; `langgraph-swagger inspect --selftest` scans it in a temp folder and prints `rules fired 27/29 · expected 59 · hit 59 · must-not 38 · false 0 · unexpected 0` (osv_vuln and gpl_license need the DB / installed packages). CI runs it on every PR, and the numbers appear in the strip, the criteria page and every report. These are our own examples, a self-test, not a detection rate. Four public LangGraph repos (open_deep_research, executive-ai-assistant, local-deep-researcher, langgraph itself): 7 findings outside tests, all correct (one, `pickle.loads` in langgraph's serializer, is there by design behind an opt-in). langgraph's 490 files take about 2–3 seconds.

### Open-source check without internet (OSV DB)

The open-source rules use the OSV PyPI dump, brought in as a file:

1. On any machine with internet, download `https://osv-vulnerabilities.storage.googleapis.com/PyPI/all.zip` (about 40 MB, updated daily).
2. Move it by USB or an internal share.
3. In the app: **취약점 DB** (top right of Inspection) → pick the file (macOS) or paste its path → **가져오기**, then **다시 분석**. On the command line: `langgraph-swagger osv-import all.zip`.

The app keeps a 2 MB index in its folder (`osv/osv-pypi.json.gz`). The DB date is shown in the header and in every report; after 30 days the button turns into a warning. Without a DB only the open-source category is skipped and says so. Lock files read: `uv.lock`, `poetry.lock`, `Pipfile.lock`, `requirements*.txt` (`==` pins). `--sbom out.json` writes a CycloneDX 1.5 SBOM of the pinned packages.

### Excluding a finding

**제외** asks for a reason (required; a reviewer will read it) and writes the key, reason, author (`git config user.name`) and date to `.langgraph-swagger/inspection-ignore.json` in the repo. Commit it to share it (the build's `.langgraph-swagger/.gitignore` lets it through; if your repo ignores `.langgraph-swagger/`, use `git add -f`). Keys look like `sql_injection:app/db.py@1a2b3c4d`: the rule, the file and a hash of the flagged line, so they survive lines moving above it.

```json
{"ignore": [{"key": "docker_root:Dockerfile@58ab8610", "reason": "로컬 개발용 이미지, 운영 배포는 별도 Dockerfile 사용", "by": "Minji Park", "at": "2026-12-18"}]}
```

### GitHub issues: pick, preview, then register

Nothing is filed until you pick findings, see the drafts and press the final button.

- **Pick**: tick findings (the checkboxes are on every row), or **전체 선택** on a severity header or in the selection bar above the list (it shows **N건 선택됨**, **선택 해제** and a partly-ticked state). The bar's button reads **선택한 N건 Issue 등록…** and is disabled at 0. On one finding, **이 항목 Issue 등록…** in the detail.
- **One finding**: the editable preview, as in Refactoring: title and Markdown body, **Issue 등록** to file it. If GitHub already has an open issue for it (found by the hidden marker), the dialog shows it first with **기존 Issue 열기** / **그래도 새로 만들기**.
- **Several**: **GitHub Issue 등록 미리보기 · N건** with two ways:
  - **항목마다 1개**: one row per draft (title, location, state); open a row (or **모두 펼치기**) to read and edit its title and body. **N건 등록** files them about one second apart, each row showing 등록 전 → 만드는 중 → 만듦 #N. Findings already filed show **이미 있음 · 건너뜀**. A 403 / 429 (GitHub's secondary rate limit) waits for `Retry-After` (else 2, 4, 8 s) and retries three times; what still fails stays **실패** with the reason, and **실패한 N건 다시** sends only those. Issues already made are kept even if you close the dialog. Past 30 findings the dialog suggests the summary.
  - **요약 1개 (체크리스트)**: one issue with a `- [ ]` line per finding, editable, filed with **요약 1건 등록 (N건 체크리스트)**.

Titles look like `[Inspection][높음] SQL 삽입: app/db.py:14`; the body has the location linked at the analysed commit, the criterion table (LGS rule, KISA, 행안부, CWE, OWASP with editions), the evidence, the code and the fix. Every body passes the secret filter, gets one hidden marker per finding (`<!-- lgs:inspection <key> -->`) so the next run skips them, and the labels `lgs:inspection` and `severity:high|medium|low` (created when missing, skipped without permission). Not connected to GitHub: **브라우저에서 열기** opens GitHub's new-issue page with the draft (one finding) or the summary. GitLab or no remote: **Markdown 복사** or **CSV 저장**.

### Reports

**내보내기** writes to the Downloads folder and shows the file: **HTML 보고서** (one self-contained file for a security review: a cover with the applied standards and editions, our rules' version and test result, KISA coverage and the OSV DB date; then counts, findings with criterion tags, excluded items with reasons, what was not checked, the out-of-scope checklist, the rule table and **부록 A** the per-standard coverage table), **CSV** (first line = the same stamp, then a 기준 항목 column), **Markdown 체크리스트** (an 적용 기준 line) or **SARIF 2.1.0**. Secrets are masked in all of them. Without the app: `langgraph-swagger inspect . --html report.html --sarif report.sarif --csv report.csv --md report.md`; add `--fail-on high` in CI to fail the job while a high finding remains.

SARIF: `ruleId` is our rule id; each rule's `properties.tags` carry `external/cwe/cwe-89`, `owasp/A05:2025`, `owasp-llm/LLM01:2025`, `kisa/…`, `mois/…`, `lgs/<rule>`, plus `security-severity` (높음 8.0, 중간 5.0, 낮음 2.0); levels are error / warning / note; the item key is `partialFingerprints["lgsKey/v1"]` so a re-upload does not duplicate; excluded findings are kept as `suppressions` with their reason; the run's properties hold the rules version, table version, editions and review status. The app only writes the file. Upload it from your own CI: GitHub code scanning (`github/codeql-action/upload-sarif`; private repos need GitHub Code Security) or SonarQube (`sonar.sarifReportPaths`; SonarQube cannot mark imported findings as false positives, so keep exclusions in `inspection-ignore.json`).

## Trace gaps and Refactoring

Both are computed during the build from `model.json` and the source AST. Nothing runs and no model is called.

### Trace gaps (`show gaps`)

An independent sweep reads every source file and compares it with the analysis: model and graph calls (`.invoke / .ainvoke / .stream / ...create(...)`), `StateGraph(...)` definitions, expressions the analyzer could not resolve, route files that were not imported, and call chains cut by `--max-depth`. What is left after that is a gap. Code the agent never uses is not a gap and is left out of the count:

- a file nothing in the agent imports (a disabled sub-agent, a script, another app's routes),
- a function nothing calls, or that only such code calls. A method is judged by its class: a regex `.search()` or another object's `search()` inside the class is not a caller, and methods calling each other do not keep each other alive.

Calls made by API code itself (not by a node) move to Entry points. Each remaining gap says why, and the ones decided at runtime say so: a router that returns a state value (with the mapped destinations as candidates), `Command(goto=<state value>)`, `Send` to a list read from state, and a tool looked up by the name the model picked (with the tools bound in that graph). These cannot reach zero without running the agent. A map built in static mode (the import failed) does not follow calls, so it lists no per-call gaps and says so.

### Refactoring

Every candidate comes from one rule, and a rule only shows an item when every guard passes: a wrong item is worse than a missed one. The list groups **삭제 후보** (remove) and **수정 후보** (fix); HTTP without error handling carries a red **위험** chip. Each item shows the sentence the rule proves, what was searched and found zero, the code around it, **지도에서 보기** and a hide button.

| Rule | What it proves | Guards (the item is not shown when) |
|---|---|---|
| 도달 불가 노드 | No edge, branch, `Command(goto)` or `Send` from START reaches the node | the graph has a computed goto, a `Send` from state or an unresolved branch |
| 미사용 tool | Bound by no model, called by no node, its name nowhere in code or config | the name is in a string, YAML, JSON or TOML file, or the module collects tools with `globals()` |
| 미사용 state 필드 | Declared, and never read or written anywhere (attribute, `["x"]`, `.get("x")`, getattr, dict key, kwarg, config) | a dynamic key (`f"s{k}"`) could make the name |
| 읽기 없는 state 필드 | Written, never read (API responses count as reads) | the API returns or dumps the whole state of that graph; reducer fields |
| 쓰기 없는 state 필드 | Read, never written, no API input, no default: always empty | the name is a string or in config |
| 반환되지 않는 분기 키 | A path-map key no `return` of the router produces | a return reads state, is unresolved or delegates to code that could not be followed |
| 중복 노드 함수 · 프롬프트 | Identical function body (AST) or identical prompt string of 120+ characters | one character differs; bodies under two statements |
| 통과 전용 노드 | Body is only `return {}`, `pass` or `return None`, no calls | branch source, `interrupt_before/after` anchor, join target, a hook a subclass overrides |
| 미연결 sub-agent | The file with this `StateGraph` is imported by nothing in the agent | an `importlib` prefix matches it; the repo has `langgraph.json` |
| 재개 불가 HITL | `interrupt()` with no checkpointer anywhere (keyword, `**opts` dict, config) | the repo has `langgraph.json` (the platform adds one) |
| 예외 처리 없는 HTTP | The HTTP call is outside every `try/except` on its call path | the node has a `RetryPolicy`, the call is in a `ToolNode` tool, a retry decorator or `contextlib.suppress` |
| 항상 거짓인 조건 | `if False`, or an upper-case constant set to a false value once and never changed | assigned elsewhere (`global`, attribute), read from the environment, `TYPE_CHECKING`, named in config |
| 호출되지 않는 함수 | No call, reference or string anywhere in the project | decorated, in `__all__`, used by tests or scripts, a getattr name prefix matches |

When a repo's shape keeps a rule from judging (the API streams the whole state out, a getattr with a variable name, a static-mode map without the runtime picture), the view says so in one line per rule, so zero does not read as "nothing to do". Static-mode maps skip the rules that need tool bindings and edges (unreachable node, unused tool, dead route key, pass-through node, HTTP).

Each item also shows the change it suggests, drawn like a PR's Files changed (the same diff view as Versions, with **통합** / **나란히** for unified or side-by-side). It is computed from the AST with exact line spans; nothing is written to your files.

| Kind | Rules | What the diff holds |
|---|---|---|
| 삭제 패치 | 호출되지 않는 함수, 미사용 tool, 미사용 state 필드, 미연결 sub-agent, 도달 불가 노드, 통과 전용 노드, 반환되지 않는 분기 키, 항상 거짓인 조건 | the function with its decorators and the comment above it, plus imports only it used; the `add_node` / `add_edge` lines and path-map entries of the node (a pass-through node's incoming paths are re-pointed to its one next node); the dead `if` block (an `else` body moves one level out; a constant only that test read goes too); the field declaration (an emptied class keeps `pass`); the whole sub-agent file |
| 제안 패치 | 예외 처리 없는 HTTP | the statement wrapped in `try:` / `except Exception: raise` with a placeholder comment: behaviour stays the same until you fill it in |
| 확인할 위치 | 중복, 읽기 없는 / 쓰기 없는 state 필드, 재개 불가 HITL | the current code with the lines to look at highlighted, and why no patch is offered |

A patch is offered only if every edited file still parses; a node or key whose name also appears as a string elsewhere, a chained builder call or a join edge falls back to 확인할 위치 with the reason. **패치 복사** copies a `git apply`-able patch (apply it at the map's root), **코드 보기** opens the plain code view, and, in the app, **이 상태를 만든 머지 #N** (git blame on the item's line, matched to Versions' merge list) opens that merge in Versions at the hunk. The 코드 button next to 위치 scrolls to the diff.

Each patch was checked by applying it to a copy of the project and rebuilding (the build imports the agent) on the demo agent, the Infra example, a synthetic graph and fixtures with planted items: every generated patch applied, compiled, rebuilt, and its item was gone after the rebuild.

**판단 기준** (next to the 전체 / 삭제 후보 / 수정 후보 tabs) opens one page for all 13 rules: what each finds, why it is certain, what it deliberately leaves out, what to do, with a small drawing of the pattern. The **?** next to an item's rule name opens the same page at that rule. `Esc` closes it.

**GitHub Issue 등록** (in the app, next to 지도에서 보기) turns an item into an issue in the analysed repo. A preview shows the title (`[Refactoring] <rule>: <symbol>`) and the markdown body: the rule, the location linked at the analysed commit (the default branch when that commit is not on the remote), the evidence table, the suggested patch as a `diff` block, the 삭제 전에 확인 note and the app version. Edit both, then confirm; nothing is filed without it. The body passes the secret filter twice (draft and file), gets a hidden marker `<!-- lgs:refactor <item key> -->` and the label `lgs:refactor` (created when missing; skipped when you may not create labels). Before filing, the app looks for an open issue with the same marker and offers to open it instead. The button then reads **Issue #N 보기** (kept in the app folder, per repo). It uses the GitHub connection from Settings › GitHub (github.com, GitHub Enterprise Server, ssh host aliases). Not connected: **브라우저에서 열기** opens GitHub's prefilled new-issue page and copies the full text. GitLab or no remote: **Issue 내용 복사** copies the markdown.

Hide an item you keep on purpose: in the app, **이 항목 숨기기** writes its key to `.langgraph-swagger/refactor-ignore.json` in the repo; elsewhere the view shows the key to add by hand. Commit the file and the whole team shares the list (the build's own `.langgraph-swagger/.gitignore` lets this one file through; if your repo's `.gitignore` lists `.langgraph-swagger/`, add it with `git add -f`):

```json
{"ignore": ["unused_tool:legacy_lookup", "function_nothing_calls:search_index"]}
```

Measured on fixtures with planted answers and traps (rules and traps written separately), the rules showed 25 of 27 planted items with no wrong item; the two misses are guarded on purpose. Recall on real repos is not measured.

## How it works

1. The target is imported, in a build process of its own. The map is read from live graph objects, and importing runs your module-level code, so many agents build their LLM client right there (`llm = AzureChatOpenAI(...)`). Those constructors only check that a key *exists*; they do not call out. So before importing, the build process (and only it) loads your `.env` if there is one, fills well-known SDK variables that are still unset with obvious placeholders (`OPENAI_API_KEY`, `AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_ENDPOINT=https://lgs-placeholder.invalid`, `ANTHROPIC_API_KEY`, `GOOGLE_API_KEY`, LangSmith, Cohere, Mistral, Groq and others; tracing is forced off), and blocks outbound network, so import-time code that does try to connect fails at once instead of hanging. Values you set always win. The build log lists the placeholder names, never values. A recorder on `StateGraph.__init__` remembers where each builder is created. Nothing else in your code is patched, and the graph is never run.
   If the import fails anyway (often a project's own required setting, e.g. `app-llm-base-url` read through its config class), the build tries once more in a fresh process where every unset config-looking key (`*_URL`, `*_KEY`, `*-model-name`, ...) that *your project code* asks for answers with a fake value; libraries and flags such as `DEBUG` or `ENABLE_X` keep the real environment, network stays blocked. If that works the map is a normal live map with a small note listing the filled names.
   If even that fails, the map is drawn by static analysis instead: `StateGraph` builders, `add_node` / `add_edge` / `add_conditional_edges`, the node functions and the state keys they read and return, and LLM / tool / HTTP / interrupt calls guessed from the node functions and the project functions they call, all from source text. The page then shows "정적 분석 모드" with the exact cause in one line and the full traceback folded under it. The error screen appears only when even the source has no graph.
2. The compiled graph gives nodes, edges, branches and the state schema. Node callables are unwrapped (bound methods, `functools.partial`, `RunnableCallable`, `RunnableBinding`, decorators) to the real function, so subclass overrides resolve correctly.
3. Each node function is walked as an AST with abstract values: "this is the state", "this is a chat model bound to these tools", "this is the string `/api/fares`". Names are looked up against the live function (locals, closure cells, globals, function-local imports), and calls into project code are followed with memoisation.
4. Patterns covered: LLM wrappers that hold a chat model, LCEL pipes, `bind_tools` / `with_structured_output` chains, dict registries of executors, closures and `RunnableLambda` wrappers around sub-graphs, lazy module singletons (`_x = None`, built later under `global _x`), instances of classes never seen alive (constructor arguments flow into `self.attr`), callbacks handed to `asyncio.to_thread` / `run_in_executor`, `httpx` / `requests` clients with `base_url`, raw OpenAI / Anthropic SDK clients, recursion, `interrupt()`, `Command`, `Send`.

`examples/demo_agent` uses every one of these patterns.

## Privacy and security

- Building and showing a map calls no LLM and no data leaves your machine. The page makes no network request: Mermaid and the fonts (Pretendard, JetBrains Mono) ship in the package (`vendor/`, licences included) and load from next to the page.
- The app's optional chat sends your question, a JSON summary of what is on screen and the map facts its tools return to the provider you picked, through your own Claude Code or Codex CLI login. Source lines go only when **소스 읽기 허용** is on for that repo (at most 200 lines per call, inside the repo, secret files refused and secret-looking values masked). To suggest a default, the app asks the GitHub API whether the repo's `origin` is public.
- Map comments go only to the repo's own GitHub (Discussions or Issues) with your token, which stays in the macOS Keychain. Comments are cached on this Mac (`collab/` in the app folder) and dropped when you lose access to the repo. A map file opened outside the app never contains comments. A region image goes only to the same repo's `lgs-assets` branch, never to a gist or an outside image host. In a public repo the composer says so and asks once before the first comment. The AI chat never gets the token or any GitHub write tool: issues, replies and resolving happen only on your button press.
- **실행** (run) is the one feature that runs your agent, with the project's `.env` or the one you link, the values you type, and real services. It is off until you switch it on for a project; [what it stops and what it cannot](#run-a-question-app-only-off-by-default).
- `build` imports your project, so module-level code runs once, as it would in a test. It does not call your graph, outbound network is blocked while it runs, and missing SDK keys are filled with fake placeholders in that process only.
- `serve` binds to `127.0.0.1` only, refuses to bind elsewhere, and rejects posts from other origins. `lgs app` does the same and also rejects requests whose `Host` is not its own address, or that a browser marks as coming from another site. Its code view serves only files inside the opened project.
- Trace replay reads a trace you import (a file, or your own Langfuse via its public API with keys from the macOS Keychain). Traces stay in the app folder, are never written into a map, and reach the AI chat only when you turn that on for a trace.
- The Claude Code hook only reads a local file. It does not call any model or service.
- The update check reads `api.github.com/repos/WontaeKim89/langgraph-swagger/releases/latest`; 지금 업데이트 runs the published `install.sh` (`LGS_FROM_APP=1`, so it leaves the running app alone until the app restarts itself). Every download trusts the OS certificate store (company TLS-inspecting proxies work): `install.sh` runs uv with `UV_SYSTEM_CERTS=1` (`UV_NATIVE_TLS=1` on uv before 0.9), the app and zip come down with curl, and the app's own HTTPS calls (release check, GitHub comments and PR info, Langfuse trace fetch) verify with the OS verifier through `truststore` (a fallback on the system keychain/store accepts a company CA without an Authority Key Identifier, which Python 3.13 rejects by default). `HTTPS_PROXY` / `NO_PROXY`, `SSL_CERT_FILE` (or `REQUESTS_CA_BUNDLE`) and `UV_INDEX_URL` (or `PIP_INDEX_URL`) are honoured. If uv still fails, `install.sh` retries once with uv's own certificates, then installs the release wheel downloaded with curl; if that fails too, the installed version is put back as it was and the app shows the cause, the log under **자세한 기록**, and a **수동 업데이트** command to copy.

### Secrets never leave

Since v1.14.2 everything the map shows or hands to an AI goes through one filter (`redact.py`):

- **Files never opened for display** (a build and a run load `.env` into their own process only): real `.env` files (`.env`, `.env.local`, `prod.env`; `.env.example` / `.sample` / `.template` are fine), keys and certificates (`*.pem`, `*.key`, `*.p12`, `*.pfx`, `id_rsa*`, `id_ed25519*`), `credentials*`, `.netrc`, `.pgpass`, `.npmrc`, `*.tfvars`, `*.tfstate`, `secrets.yaml|json|toml`, and anything under `.ssh`, `.aws`, `.azure`, `.kube`. The code view says it will not open them; the chat's `read_source` refuses them.
- **Values masked** in files that are shown, in `model.json` / the HTML, in `show` / Copy for Claude and in every chat tool answer: well-known key formats (`sk-…`, `ghp_…`, `AKIA…`, `xox…-`, `AIza…`, `hf_…`, JWTs, private key blocks), passwords in URLs (`postgres://app:«redacted»@db`), `AccountKey=` / `SharedAccessKey=` / `sig=` in connection strings, `password = "…"` / `API_KEY=…` / `token: …` style assignments, and the values under `data:` / `stringData:` in `kind: Secret` manifests. Names, keys and line numbers stay, so the code still reads.

It is a heuristic on purpose: a false positive only hides a value from view.

### Which variables a run needs

Read from the source, nothing is run. Since v1.50.0:

- **Only code a run reaches counts.** From the graph, its nodes, the API routes, `langgraph.json` and the project files that were imported to draw the map, imports are followed. A read in a test, in a folder left out with `--exclude`, or in a script nothing imports asks for nothing. Infra still lists it, marked **테스트 · 제외한 폴더** or **실행이 쓰지 않는 파일**; tests and left-out folders do not count for Required and "missing in deploy" there either.
- **Names in lists and tables are followed.** `for key in KEYS: os.getenv(key)`, where `KEYS` is a list, tuple, set or dict written in the code: a module constant, a class or `self` attribute, merged with `+`, `|`, `*` or `**`, made by a comprehension, an f-string or a one-line helper, or given as an argument at every call. When a part cannot be told (a list that is appended to, a name out of the state or a config file), the names that are written are listed and the line stays under **이름을 코드에서 정하는 변수**.
- **Required** needs code that stops without it: `os.environ["X"]`, a settings field without a default, or a check that raises, also for a whole list (`missing = [k for k in KEYS if not os.getenv(k)]` and a raise). What a list is called says nothing. A read in a branch (`if provider == "a"`), one of several names where the first that is set wins, a call inside a `try`, and a function nothing seems to call are "not in the code" (확인 필요) or Optional, never Required.

Limits: names read by a library itself, by files that are not Python, or through `getattr` and other indirection are not seen. In a very large repo the reading stops after 10 seconds, and then only tests and left-out folders are told apart.

### Values a run uses

Since v1.48.0, for the values of a linked `.env`, the project's own `.env` and those typed under **환경변수**:

- The page gets names, filled or not, and the source, never a value. A typed value goes once from the page to the app on this machine, and from there to the run over a pipe: it is in no command line, log, temporary file, map, Copy for Claude, MCP answer, comment or issue draft.
- In what a run shows and records, values are masked whatever their name: as they are, URL-encoded, in base64 and as passwords inside addresses. Short and common ones (`1`, `true`, `30`, `info`, fewer than 4 characters, plain words up to 7 letters) are masked only beside their variable's name, because masking them everywhere would blank out ordinary text. Server names and ports stay readable: you approve them.
- The chat's AI is given no tool that opens a `.env`: Codex and Claude Code start with the app's own map tools only, and those refuse secret files.
- **Not covered:** your agent's code gets the values as they are. The app cannot control what that code sends, prints to a file or stores, and text it changes itself (split, reversed, encrypted) is not recognised. Drawing a map reads the project's own `.env` as before, and shows the model name an LLM client was given.

## Troubleshooting

Install problems (`lgs: command not found`, no git, a port in use, a folder that is not writable, `Nothing to upgrade`) are in the [README's table](README.md#quick-start).

| Problem | Fix |
|---|---|
| 업데이트를 눌러 다시 시작해도 버전이 그대로이고 `업데이트 있음` 이 계속 남음 (v1.23.0 → v1.23.1) | `install.sh` installed the moving tag `v1`, which v1.23.1 was released without moving, so it reinstalled v1.23.0 and reported success. Fixed in v1.23.2: `install.sh` installs the latest release's tag and checks the installed version, the release workflow moves `v1`, and the restarted app compares its version with the one it installed (a mismatch shows 업데이트 실패 with the log). Press 업데이트 once more: the old app runs the fixed `install.sh`. The whole log of the last install is in `~/Library/Application Support/langgraph-swagger/update.log` |
| 사이드바 `확인 불가 · 인증서 확인 실패` (`Missing Authority Key Identifier`) | v1.22.0 on Python 3.13 behind a TLS-inspecting proxy whose CA lacks the Authority Key Identifier extension. Fixed in v1.22.1: run the 수동 업데이트 command once (`curl -fsSL https://raw.githubusercontent.com/WontaeKim89/langgraph-swagger/main/install.sh \| UV_NATIVE_TLS=1 sh`) |
| 업데이트하지 못했습니다 · `invalid peer certificate: UnknownIssuer` (or `unable to get local issuer certificate`) | The company network re-signs HTTPS with its own certificate (a TLS-inspecting proxy). Fixed in v1.19.2: updates trust the OS certificate store. The app's 업데이트 button runs the published `install.sh`, so older app versions get the fix too: press 다시 시도. If it still fails, run once in Terminal: `curl -fsSL https://raw.githubusercontent.com/WontaeKim89/langgraph-swagger/main/install.sh \| UV_NATIVE_TLS=1 sh`. If your company's CA is only in a file, add `SSL_CERT_FILE=<ca.pem>`; behind a proxy that needs an address, add `HTTPS_PROXY=http://<proxy>:<port>` |
| `ModuleNotFoundError` for your package | Run `build` with your project's interpreter (`.venv/bin/python -m langgraph_swagger build ...`) and point `--root` at the folder that contains the package |
| "Missing credentials … `AZURE_OPENAI_API_KEY`" (or another SDK key) | Fixed in v1.5.2: the build fills placeholder keys for import, so you need no real secrets. Nothing is ever called with them |
| The page says "정적 분석 모드" | Importing your project failed even with fake config values, so the map comes from source text only (call chips are guesses). The bell (분석 상태) shows the cause; "전체 오류 보기" has the traceback. Outside the app (`lgs serve`, Pages) a banner on the Map says the same. Common causes: a package missing from the environment, a project-specific setting your code checks at import (put any value in `.env`; it is never used for a call), or a network call at import |
| `lgs: blocked network call to <host> from <module>` | That module connects to something while being imported (a config server, Key Vault, a model list). The build blocks all outbound network on purpose; move the call into a function, or accept the static map |
| The app says "파일 읽기가 멈춰 있습니다" | The project is in an iCloud-synced folder and some files are not downloaded. In Finder, right-click the folder → Download Now, or move the project out of Desktop/Documents. |
| The app does nothing after the first double-click | It may still be installing uv and the package; wait for the notification. The log is `~/Library/Application Support/langgraph-swagger/app.log` |
| 원격 레포 열기 says "저장소를 찾지 못했어요" for a repo you can read | With several GitHub accounts, `git@github.com:` may use the key of an account without access. The dialog tries every `Host` in `~/.ssh/config` whose `HostName` is github.com (and https), shows which account each key is, and offers to open the repo through the one that works. `~/.ssh` is never changed |
| "LangGraph Swagger is damaged" | The zip was changed after download. Download it again, or use the `install.sh` one-liner |
| Clicking 열기 / dropping a folder does nothing (v1.3.0 and earlier) | Those versions opened the folder dialog behind the window, and each try held a connection until the page stopped answering. Update with the `install.sh` one-liner: the native app (v1.4.0) has a real dialog and drop |
| macOS asks "LangGraph Swagger이(가) 데스크탑 폴더의 파일에 접근하려고 합니다" | Allow it once: the app reads the project you pick. Without it, projects in Desktop or Documents cannot be mapped |
| `did not resolve to a compiled LangGraph` | Point the target at the graph, the `StateGraph`, or a factory function, for example `pkg.graph:build_graph` |
| The page shows "Mermaid could not load" | The page was copied without the `vendor/` folder next to it. Copy the folder too, or rebuild with `--mermaid-js <file>` to inline Mermaid |
| A call you know exists is missing | Run `show gaps`, then open an issue with the pattern |
| Huge graph is hard to read | **크게 보기** (`F`) puts the flow over the whole window; 자동/세로/가로 picks the direction that fits; **전체** shows all of it at once |

## Limits

- It is static analysis over live objects. Paths chosen purely by runtime data (a tool name read from a database, `getattr(obj, name)` with a computed name) show up as dispatch over the known candidates or as unresolved, not as one answer.
- A branch that returns a value read from state is shown as "any mapped destination, decided by `state.<field>`".
- The functional API (`@entrypoint` / `@task`) is drawn as its tasks with their calls; an arrow means "calls it", not "runs next" (the order is plain Python code). Other graphs without a `StateGraph` builder fall back to `get_graph()` structure only.

## 용어 기준 (Terminology)

화면, 자동 생성 문장, 문서의 한국어는 아래 기준을 따른다. 한 개념에는 한 용어만 쓴다. 개발자가 영어로 쓰는 말(node, state, sub-agent, tool, PR, trace, checkpointer)은 그대로 둔다.

**문장 형태**

- 자동 생성 사실(Versions): 명사형으로 끝낸다. `ask_clarify 노드 신규 생성`, `supervisor → clarify 경로 삭제`, `collect 노드 LLM 입력 문구 변경 (+"…")`.
- 화면 안내 문구: `~합니다` / `~입니다`, 또는 명사구. 확인 질문은 `~할까요?`, 지시는 `~하세요`. `~해요`·`~예요`·`~했다` 같은 구어체는 쓰지 않는다.

**변경 종류**

| 개념 | 용어 | 쓰지 않음 |
|---|---|---|
| 독립 대상이 생김 (노드, 경로, tool, state 필드, 프롬프트, 인프라 리소스, DB 테이블) | 신규 생성 | 새로 생겼다 |
| 독립 대상이 사라짐 | 삭제 | 없어졌다, 지웠다 |
| 기존 대상에 붙는 항목이 생김 (호출, state 읽기·쓰기, LLM 의 tool, 열, 리소스 사용) | 추가 | 새로 한다, 새로 쓴다 |
| 기존 대상에 붙는 항목이 빠짐 | 제거 | 더 이상 하지 않는다 |
| 내용이 달라짐 | 변경 | 바뀌었다, 바뀜 |
| 이름만 달라짐 | 이름 변경 (추정이면 `이름 변경 추정`) | 이름이 바뀐 것으로 보인다 |
| 위치만 달라짐 | 이동 (`내용 동일`) | 옮겨졌다 |
| 예전 상태로 돌아감 | 되돌림 (Revert) | 돌아갔다 |
| 달라지지 않음 | 동일 | 그대로, 같다 |

**그래프·코드**

| 개념 | 용어 | 쓰지 않음 |
|---|---|---|
| 노드 사이 연결 (edge) | 경로 | 간선, 엣지 |
| 조건에 따라 갈리는 경로 | 조건 분기 | 갈라짐 |
| 함수·LLM·HTTP 를 부름 | 문장에서는 호출, 화면 이름표는 Call | 부른다 |
| 노드가 state 로 내보내는 값 | Output | 돌려줌, 씀 |
| state 의 한 항목 | state 필드 | 필드(단독) |
| 지도가 실행 없이 확정하지 못한 지점 | 미해석 지점 | 지도가 못 그린 곳 |
| 근거의 확실성 | 확인됨 · 추정 · 미확인 | 확인 안 됨 |
| 키·토큰·비밀번호 | 시크릿 | 비밀 값 |
| 인프라 구성 요소 | 리소스 | 자원 |

**Refactoring·협업**

| 개념 | 용어 | 쓰지 않음 |
|---|---|---|
| Refactoring 묶음 | 삭제 후보 · 수정 후보 | 지울 후보 · 고칠 후보 |
| 규칙 이름 | 도달 불가 노드, 미사용 tool, 미사용 state 필드, 읽기 없는 state 필드, 쓰기 없는 state 필드, 반환되지 않는 분기 키, 중복 노드 함수·프롬프트, 통과 전용 노드, 미연결 sub-agent, 재개 불가 HITL, 예외 처리 없는 HTTP, 항상 거짓인 조건, 호출되지 않는 함수 | 안 쓰는 ~, 못 하는 ~, 아무도 안 부르는 ~ |
| 의견 위치 판정 | 동일 · 변경 · 삭제됨 | 그대로 · 바뀜 · 사라짐 |
| 버튼 | 수정 · 삭제 · 선택 | 고치기 · 지우기 · 고르기 |
| PR 을 만든 사람 / 머지한 사람 | 작성자 / 머지한 사람 | |
| 바뀐 내용 목록 | 변경 사항 | 바뀐 점 |
| 업데이트 서버에 닿지 않음 | 확인 불가 | 확인 실패 |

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
  api_request.py   what a caller sends to each FastAPI route: path, token, headers, request values, state links
  refactor.py      trace gaps and the 13 Refactoring rules (model.json + source AST)
  inspection.py    Inspection rules (secure coding, LLM, config, personal data), criterion tags, coverage, self-test, ignore file, HTML/CSV/MD/SARIF reports
  standards.json   applied standards: editions, item ids + titles, rule -> item mapping, review status (no guide text)
  fixtures/selftest.json  rule test corpus for `inspect --selftest`
  osv.py           lock files, OSV all.zip import and exact-version match, SBOM
  inspection_issue.py  findings as GitHub issues (one per finding or one summary, duplicates, retry)
  inspection_view.js   Inspection view: tabs, selection, exclude, bulk issues, export (+ inspection_view.css)
  suggest.py       the suggested change per Refactoring item (AST line spans -> unified diff)
  refactor_view.js Refactoring view and the Map's gap line (+ refactor_view.css)
  sse.py           what a route streams over SSE, per situation (source AST)
  entry_view.js    the Entry points list, details in place (+ entry_view.css)
  logic.py         the order of decisions in a function, two versions compared (regex_read.py: a pattern in words)
  logic_view.js    판단 순서 and 판단 비교 on the screen (+ logic_view.css)
  sse_view.js      the SSE response screen, copied text (+ sse_view.css)
  sse_fill.py      AI로 예시 채우기: open values, the code that goes along, the check of the answer
  explain.py       상세설명 (Versions): facts of a merge, the AI call, checks, saved documents
  explain_page.py  the document as a fixed page, everything escaped, no script (+ explain_page.css)
  explain.js       the button, window, progress and list of documents (+ explain.css)
  diffview.js      GitHub-like Files changed, shared by Versions and Refactoring (+ diffview.css)
  views.py         markdown views behind `show`, `find` and Ask Claude
  bridge.py        `serve`, the inbox and the Claude Code hook payload
  watch.py         follow a branch and rebuild
  render.py        HTML output
  infra.py         Infra view: repo file scanner, node links
  dbmap.py         Infra › Storage: tables, who reads and writes them, State fields that may grow
  ddl.py           table definitions and comments in .sql files and SQL strings
  resources.py     Infra › Models, APIs, Disconnected, and what each thing is for
  dbconn.py        Infra › Storage: connections to the project's PostgreSQL and MongoDB, drivers, Azure login
  db_worker.py     one connection, in a process of its own
  dbschema.py      the structure of a connected database, kept on this computer
  db_gate.py       which SQL and MongoDB calls may run
  dbsizes.py       pasted sizes the user chose to keep on this computer
  data_view.js     Storage, Models, APIs, By node, Disconnected, the size dialog, the reader of pasted results (+ data_view.css, data_size.sql, data_big.sql)
  db_view.js       the connection bar and dialogs, Data, Query, the change that waits (+ db_view.css)
  envnames.py      which code a run reaches, and variable names taken from lists, tables and arguments
  infra_view.js    Infra view in the page (+ infra_view.css, infra_icons.json)
  redact.py        secret files refused, secret-looking values masked
  template.html    the page
  notify.js        the app's notification center: one store and the top-bar bell (+ notify.css)
  cli.py           commands
  claude_skill.md  skill installed by `install-claude`
examples/demo_agent/  an agent that uses every supported pattern
examples/travel_infra/ the same agent with Terraform, compose, k8s, CI, Alembic and models (Infra view)
assets/               screenshots for the README and this guide
```

## Credits

Credits: the technology marks in the Infra view (Terraform, Docker, Kubernetes, PostgreSQL, Redis, MySQL, MongoDB, Elasticsearch, OpenSearch, Qdrant, RabbitMQ, MinIO, SQLite, Helm, GitHub Actions) come from [Simple Icons](https://simpleicons.org) 16.41.0 (CC0 path data; each checked to carry no separate licence), drawn unmodified in their published colour on a white tile only to name the technology; they are trademarks of their owners. The Claude and OpenAI marks in the chat panel come from [Simple Icons](https://simpleicons.org) (CC0 path data; `claude` from simple-icons 16.41.0, `openai` from simple-icons 15.22.0, the last release that ships it). They are trademarks of Anthropic and OpenAI, used unmodified only to identify the connected service.
