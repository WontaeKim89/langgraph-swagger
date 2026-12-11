#!/bin/sh
# Install langgraph-swagger and "LangGraph Swagger.app" without Gatekeeper prompts:
#   curl -fsSL https://raw.githubusercontent.com/WontaeKim89/langgraph-swagger/main/install.sh | sh
# It installs uv (if missing) and the `lgs` command, and on macOS puts the app in
# ~/Applications: the prebuilt native app from the latest GitHub Release (fetched
# with curl, which does not quarantine it, so Gatekeeper never asks), or, if that
# download fails, an AppleScript launcher built on this machine. No Xcode needed.
set -eu
REF="${LGS_REF:-v1}"
SRC="git+https://github.com/WontaeKim89/langgraph-swagger@$REF"
RELEASE=https://github.com/WontaeKim89/langgraph-swagger/releases/latest/download
ZIP="${LGS_APP_ZIP:-$RELEASE/LangGraph-Swagger-macOS.zip}"
ZIP_OLD="$RELEASE/LangGraphSwagger-macOS.zip"  # v1.5.5-v1.5.6 asset name, still attached to every release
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
	APP="$HOME/Applications/LangGraph Swagger.app"
	SUPPORT="$HOME/Library/Application Support/langgraph-swagger"
	# stop a running app and server, so the new version is what opens next
	# (also "LangGraphSwagger.app", the name in v1.5.5-v1.5.6)
	pkill -f "LangGraph ?Swagger.app/Contents/MacOS/" 2>/dev/null || true
	PID=$(sed -n 's/.*"pid": *\([0-9][0-9]*\).*/\1/p' "$SUPPORT/server.json" 2>/dev/null || true)
	[ -n "$PID" ] && kill "$PID" 2>/dev/null || true

	TMP=$(mktemp -d)
	echo "==> downloading LangGraph Swagger.app (latest release)"
	if { curl -fsSL "$ZIP" -o "$TMP/app.zip" || curl -fsSL "$ZIP_OLD" -o "$TMP/app.zip"; } \
		&& ditto -x -k "$TMP/app.zip" "$TMP/x" && ls -d "$TMP"/x/*.app >/dev/null 2>&1; then
		mkdir -p "$HOME/Applications"
		rm -rf "$APP"
		mv "$TMP"/x/*.app "$APP"
		mkdir -p "$SUPPORT" && touch "$SUPPORT/last-upgrade"  # just installed: no upgrade on first launch
	else
		echo "    download failed: building the launcher here instead"
		APP=$("$LGS" make-app "$HOME/Applications")
	fi
	rm -rf "$TMP"
	# remove "LangGraphSwagger.app" (only if its bundle id is ours) and move its Dock item;
	# recents and settings stay in $SUPPORT
	"$LGS" make-app --migrate "$APP" || true
	echo "done: $APP"
	echo "     open it from Launchpad or Spotlight (\"LangGraph Swagger\")"
	[ "${LGS_NO_LAUNCH:-}" ] || open "$APP"
else
	echo "done: run \`lgs app\` (window) or \`lgs\` (in a project folder)"
fi
