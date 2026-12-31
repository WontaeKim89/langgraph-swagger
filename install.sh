#!/bin/sh
# Install langgraph-swagger and "LangGraph Swagger.app" without Gatekeeper prompts:
#   curl -fsSL https://raw.githubusercontent.com/WontaeKim89/langgraph-swagger/main/install.sh | sh
# It installs uv (if missing) and the `lgs` command, and on macOS puts the app in
# ~/Applications: the prebuilt native app from the latest GitHub Release (fetched
# with curl, which does not quarantine it, so Gatekeeper never asks), or, if that
# download fails, an AppleScript launcher built on this machine. No Xcode needed.
#
# Company networks often re-sign HTTPS with their own CA (a TLS-inspecting proxy).
# curl, git and the OS trust it once IT puts it in the system store, but uv by default
# trusts only its bundled roots ("invalid peer certificate: UnknownIssuer"). So uv
# here uses the OS store; HTTPS_PROXY / NO_PROXY / SSL_CERT_FILE pass through as set.
# A failed update leaves the installed version as it was, and says so (exit 1).
#
# What gets installed is the latest GitHub Release's tag, read from the releases/latest
# redirect (curl: not the rate-limited API), and the result is checked: the installed
# package must be that version, or this counts as a failure. (Before v1.23.2 it
# installed the moving tag v1, which was moved by hand: v1.23.1 was released without
# moving it, so every update reinstalled v1.23.0 and reported success.)
# LGS_REF=<branch|tag> installs that ref instead (no version check).
set -eu
REPO="${LGS_REPO:-https://github.com/WontaeKim89/langgraph-swagger}"
REF="${LGS_REF:-}"
TAG=""
if [ -z "$REF" ]; then
	TAG=$(curl -fsSLI -o /dev/null -w '%{url_effective}' "$REPO/releases/latest" 2>/dev/null | sed -n 's#.*/releases/tag/##p' || true)
	[ -n "$TAG" ] || echo "    could not read the latest release; installing the v1 tag"
	REF="${TAG:-v1}"
fi
SRC="git+$REPO@$REF"
RELEASE=$REPO/releases/latest/download
[ -n "$TAG" ] && RELEASE=$REPO/releases/download/$TAG  # the app from the same release as lgs
ZIP="${LGS_APP_ZIP:-$RELEASE/LangGraph-Swagger-macOS.zip}"
ZIP_OLD="$RELEASE/LangGraphSwagger-macOS.zip"  # v1.5.5-v1.5.6 asset name, still attached to every release
USER_PATH=$PATH
PATH="$HOME/.local/bin:$HOME/.cargo/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
[ -n "${REQUESTS_CA_BUNDLE:-}" ] && [ -z "${SSL_CERT_FILE:-}" ] && export SSL_CERT_FILE="$REQUESTS_CA_BUNDLE"
[ -n "${PIP_INDEX_URL:-}" ] && [ -z "${UV_INDEX_URL:-}${UV_DEFAULT_INDEX:-}" ] && export UV_INDEX_URL="$PIP_INDEX_URL"

if command -v uv >/dev/null 2>&1; then
	UV=$(command -v uv)
else
	echo "==> installing uv (https://docs.astral.sh/uv/)"
	curl -LsSf https://astral.sh/uv/install.sh | sh
	UV="$HOME/.local/bin/uv"
fi

# certs on|off: uv trusts the OS certificate store, or only its bundled roots.
# uv 0.9+ names it UV_SYSTEM_CERTS (and warns about the old UV_NATIVE_TLS).
certs() {
	unset UV_NATIVE_TLS UV_SYSTEM_CERTS
	[ "$1" = on ] || return 0
	if "$UV" help tool install 2>/dev/null | grep -q -- --system-certs; then
		export UV_SYSTEM_CERTS=1
	else
		export UV_NATIVE_TLS=1
	fi
}
# the release's wheels (lgs + its dependencies), downloaded with curl (OS trust) and
# installed without an index
from_wheel() {
	[ -n "$TAG" ] || return 1
	W="langgraph_swagger-${TAG#v}-py3-none-any.whl"
	mkdir -p "$WORK/whl"
	for f in $(curl -fsSL "$REPO/releases/expanded_assets/$TAG" | grep -oE '[A-Za-z0-9_.]+-[^"/]*\.whl' | grep -v '^langgraph_swagger-' | sort -u); do
		curl -fsSL "$REPO/releases/download/$TAG/$f" -o "$WORK/whl/$f"
	done
	curl -fsSL "$REPO/releases/download/$TAG/$W" -o "$WORK/$W" \
		&& "$UV" tool install --quiet --force --no-index --find-links "$WORK/whl" "$WORK/$W"
}

# the installed lgs works and, for a release, is that release's version
ok() {
	"$BIN/langgraph-swagger" --help >/dev/null 2>&1 || { echo "    langgraph-swagger does not start"; return 1; }
	[ -n "$TAG" ] || return 0
	GOT=$("$ENV/bin/python" -c 'import importlib.metadata as m; print(m.version("langgraph-swagger"))' 2>/dev/null || true)
	[ "$GOT" = "${TAG#v}" ] && return 0
	echo "    installed version is ${GOT:-unknown}, expected ${TAG#v}"
	return 1
}

echo "==> installing langgraph-swagger ($REF)"
BIN=$("$UV" tool dir --bin)
LGS="$BIN/lgs"
ENV="$("$UV" tool dir)/langgraph-swagger"
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
[ -d "$ENV" ] && cp -Rp "$ENV" "$WORK/env"  # the installed version, restored if this fails
certs on
# A Mac without Apple's command line tools has a /usr/bin/git that only opens a dialog to install them:
# take the release's files instead.
GIT=$(command -v git || true)
if [ "$GIT" = /usr/bin/git ] && [ "$(uname)" = Darwin ] && ! xcode-select -p >/dev/null 2>&1; then GIT=""; fi
{ [ -n "$GIT" ] && "$UV" tool install --quiet --force --upgrade "$SRC" && ok; } \
	|| { [ -n "$GIT" ] && echo "    retrying with uv's own certificates" && certs off && "$UV" tool install --quiet --force --upgrade "$SRC" && ok; } \
	|| { echo "    installing from the release files (curl)"; certs on; from_wheel && ok; } \
	|| FAILED=1
if [ "${FAILED:-}" ]; then
	if [ -d "$WORK/env" ]; then
		rm -rf "$ENV" && mv "$WORK/env" "$ENV"
		ln -sf "$ENV/bin/lgs" "$BIN/lgs" && ln -sf "$ENV/bin/langgraph-swagger" "$BIN/langgraph-swagger"
		echo "    kept the installed version"
	fi
	echo "error: could not install langgraph-swagger ${TAG:-$REF} (see the lines above)" >&2
	exit 1
fi
echo "    installed langgraph-swagger ${GOT:-$REF}"
certs on
# `lgs` in the user's own terminals: neither uv from Homebrew nor uv's installer (which sees the PATH set above and
# takes the shell for configured) adds the tool folder to the shell's start-up files
case ":$USER_PATH:" in
	*":$BIN:"*) ;;
	*) PATH=$USER_PATH "$UV" tool update-shell >/dev/null 2>&1 || true; echo "    open a new terminal to use \`lgs\` (it is in $BIN)" ;;
esac

if [ "$(uname)" = Darwin ]; then
	APP="$HOME/Applications/LangGraph Swagger.app"
	SUPPORT="$HOME/Library/Application Support/langgraph-swagger"
	# stop a running app and server, so the new version is what opens next
	# (also "LangGraphSwagger.app", the name in v1.5.5-v1.5.6). The app's own
	# [지금 업데이트] sets LGS_FROM_APP: it restarts itself once this finishes.
	if [ -z "${LGS_FROM_APP:-}" ]; then
		pkill -f "LangGraph ?Swagger.app/Contents/MacOS/" 2>/dev/null || true
		PID=$(sed -n 's/.*"pid": *\([0-9][0-9]*\).*/\1/p' "$SUPPORT/server.json" 2>/dev/null || true)
		[ -n "$PID" ] && kill "$PID" 2>/dev/null || true
	fi

	mkdir -p "$HOME/Applications"
	NEW="$HOME/Applications/.lgs-update"  # same volume as $APP: the swap is two renames
	rm -rf "$NEW"
	echo "==> downloading LangGraph Swagger.app (latest release)"
	if { curl -fsSL "$ZIP" -o "$WORK/app.zip" || curl -fsSL "$ZIP_OLD" -o "$WORK/app.zip"; } \
		&& ditto -x -k "$WORK/app.zip" "$NEW" && ls -d "$NEW"/*.app >/dev/null 2>&1; then
		rm -rf "$APP.old"
		[ -e "$APP" ] && mv "$APP" "$APP.old"
		if mv "$NEW"/*.app "$APP"; then
			rm -rf "$APP.old"
		else
			[ -e "$APP.old" ] && mv "$APP.old" "$APP"
		fi
		# a copy moved to /Applications by hand (the Dock may point at it) gets the same version
		SYS="/Applications/LangGraph Swagger.app"
		if [ -w "$SYS" ] && grep -q io.github.wontaekim89.langgraph-swagger "$SYS/Contents/Info.plist" 2>/dev/null; then
			rm -rf "$SYS.new" "$SYS.old"
			if ditto "$APP" "$SYS.new" && mv "$SYS" "$SYS.old"; then
				mv "$SYS.new" "$SYS" || mv "$SYS.old" "$SYS"
			fi
			rm -rf "$SYS.new" "$SYS.old"
		fi
		mkdir -p "$SUPPORT" && touch "$SUPPORT/last-upgrade"  # just installed: no upgrade on first launch
	elif [ -e "$APP" ]; then
		echo "    download failed: keeping the installed app"
	else
		echo "    download failed: building the launcher here instead"
		APP=$("$LGS" make-app "$HOME/Applications")
	fi
	rm -rf "$NEW"
	# remove "LangGraphSwagger.app" (only if its bundle id is ours) and move its Dock item;
	# recents and settings stay in $SUPPORT
	"$LGS" make-app --migrate "$APP" || true
	echo "done: $APP"
	echo "     open it from Launchpad or Spotlight (\"LangGraph Swagger\")"
	[ "${LGS_NO_LAUNCH:-}" ] || open "$APP"
else
	echo "done: run \`lgs app\` (window) or \`lgs\` (in a project folder)"
fi
