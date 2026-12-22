# Changelog

What changed in each release. Generated from `src/langgraph_swagger/changelog.json`
(`python -m langgraph_swagger.changelog md CHANGELOG.md`); the app shows the same
entries in Korean (click the version at the bottom of the sidebar).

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
