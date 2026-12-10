#!/bin/sh
# Install langgraph-swagger and "LangGraph Swagger.app" without Gatekeeper prompts:
#   curl -fsSL https://raw.githubusercontent.com/WontaeKim89/langgraph-swagger/main/install.sh | sh
# It installs uv (if missing) and the `lgs` command, and on macOS builds the app
# into ~/Applications on this machine (a locally built app is not quarantined).
set -eu
REF="${LGS_REF:-v1}"
SRC="git+https://github.com/WontaeKim89/langgraph-swagger@$REF"
PATH="$HOME/.local/bin:$HOME/.cargo/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"

if command -v uv >/dev/null 2>&1; then
	UV=$(command -v uv)
else
	echo "==> installing uv (https://docs.astral.sh/uv/)"
	curl -LsSf https://astral.sh/uv/install.sh | sh
	UV="$HOME/.local/bin/uv"
fi

echo "==> installing langgraph-swagger ($REF)"
"$UV" tool install --quiet --force --upgrade "$SRC"
LGS="$("$UV" tool dir --bin)/lgs"

if [ "$(uname)" = Darwin ]; then
	echo "==> building LangGraph Swagger.app in ~/Applications"
	APP=$("$LGS" make-app "$HOME/Applications")
	echo "done: $APP"
	echo "     open it from Launchpad or Spotlight (\"LangGraph Swagger\")"
	[ "${LGS_NO_LAUNCH:-}" ] || open "$APP"
else
	echo "done: run \`lgs app\` (window) or \`lgs\` (in a project folder)"
fi
