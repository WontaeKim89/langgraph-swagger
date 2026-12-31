#!/bin/bash
# LangGraph Swagger.app bootstrap.
#   start  install uv and langgraph-swagger if needed (upgrade at most once a day),
#          then run `lgs app`, which opens the window (or reuses a running server)
#   serve  the same, but without a window: wait for the server, print its URL
#          (the native app shell shows the page itself)
#   alive  exit 0 while starting up or while the server runs (the applet polls this)
#   stop   stop the server
set -u
SRC="${LGS_SOURCE:-git+https://github.com/WontaeKim89/langgraph-swagger@v1}"
SUPPORT="$HOME/Library/Application Support/langgraph-swagger"
LOG="$SUPPORT/app.log"
STARTING="$SUPPORT/starting.pid"
mkdir -p "$SUPPORT"

# Apps started from Finder get a bare PATH. Add the usual tool places and the
# login shell's PATH, so uv, git, gh and the project's tools are found.
PATH="$HOME/.local/bin:$HOME/.cargo/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
LOGIN_PATH=$(/bin/zsh -lc 'printf %s "$PATH"' 2>/dev/null) && PATH="$PATH:$LOGIN_PATH"
export PATH

say() { echo "[$(date '+%F %T')] $*" >>"$LOG"; }
notify() { osascript -e "display notification \"$1\" with title \"LangGraph Swagger\"" >/dev/null 2>&1; }
fail() {
	say "FAILED: $1"
	osascript -e "display alert \"LangGraph Swagger 를 시작하지 못했습니다\" message \"$1

로그: $LOG\" as critical" >/dev/null 2>&1
	exit 1
}
server_pid() { sed -n 's/.*"pid": *\([0-9][0-9]*\).*/\1/p' "$SUPPORT/server.json" 2>/dev/null; }
pid_alive() { [ -n "$1" ] && kill -0 "$1" 2>/dev/null; }

find_uv() {
	for uv in "$(command -v uv)" "$HOME/.local/bin/uv" "$HOME/.cargo/bin/uv" /opt/homebrew/bin/uv /usr/local/bin/uv; do
		[ -n "$uv" ] && [ -x "$uv" ] && { echo "$uv"; return; }
	done
}

# the release's wheels by curl: no git (a Mac without Apple's command line tools has a /usr/bin/git that only
# opens a dialog to install them), or github.com's git access is blocked
from_wheel() {
	[ -n "${TAG:-}" ] || return 1
	W=$(mktemp -d) F="langgraph_swagger-${TAG#v}-py3-none-any.whl"
	for f in "$F" $(curl -fsSL "$REPO/releases/expanded_assets/$TAG" | grep -oE '[A-Za-z0-9_.]+-[^"/]*\.whl' | grep -v '^langgraph_swagger-' | sort -u); do
		curl -fsSL "$REPO/releases/download/$TAG/$f" -o "$W/$f" || { rm -rf "$W"; return 1; }
	done
	"$UV" tool install --quiet --force --no-index --find-links "$W" "$W/$F"; r=$?
	rm -rf "$W"
	return $r
}

install_lgs() {
	GIT=$(command -v git)
	if [ "$GIT" = /usr/bin/git ] && ! xcode-select -p >/dev/null 2>&1; then GIT=""; fi
	{ [ -n "$GIT" ] && "$UV" tool install --quiet --force --upgrade "$SRC" >>"$LOG" 2>&1; } || from_wheel >>"$LOG" 2>&1
}

start() {
	if pid_alive "$(cat "$STARTING" 2>/dev/null)"; then return; fi  # already starting
	echo $$ >"$STARTING"
	trap 'rm -f "$STARTING"' EXIT

	UV=$(find_uv)
	if [ -z "$UV" ]; then
		notify "처음 실행: uv 를 설치하는 중입니다 (1분 정도)"
		say "installing uv"
		curl -LsSf https://astral.sh/uv/install.sh | env UV_NO_MODIFY_PATH=1 sh >>"$LOG" 2>&1 \
			|| fail "uv 설치에 실패했습니다. 인터넷 연결을 확인하세요."
		UV="$HOME/.local/bin/uv"
	fi

	# a company proxy's CA is in the OS store, not in uv's bundled roots (also for the
	# project installs lgs runs later); uv 0.9+ calls it UV_SYSTEM_CERTS
	if "$UV" help tool install 2>/dev/null | grep -q -- --system-certs; then
		export UV_SYSTEM_CERTS="${UV_SYSTEM_CERTS:-1}"
	else
		export UV_NATIVE_TLS="${UV_NATIVE_TLS:-1}"
	fi
	BIN=$("$UV" tool dir --bin 2>/dev/null || echo "$HOME/.local/bin")
	STAMP="$SUPPORT/last-upgrade"
	# the latest release's tag (as install.sh does): the moving tag v1 can lag behind a release,
	# and a daily upgrade from it would put back an older version than the app's update installed
	# (only when it installs: a plain start makes no request)
	if [ -z "${LGS_SOURCE:-}" ] && { [ ! -x "$BIN/lgs" ] || [ -z "$(find "$STAMP" -mtime -1 2>/dev/null)" ]; }; then
		REPO="${LGS_REPO:-https://github.com/WontaeKim89/langgraph-swagger}"
		TAG=$(curl -fsSLI --max-time 15 -o /dev/null -w '%{url_effective}' "$REPO/releases/latest" 2>/dev/null | sed -n 's#.*/releases/tag/##p')
		[ -n "$TAG" ] && SRC="git+$REPO@$TAG"
	fi
	if [ ! -x "$BIN/lgs" ]; then
		notify "처음 실행: langgraph-swagger 를 설치하는 중입니다"
		say "installing $SRC"
		install_lgs || fail "langgraph-swagger 설치에 실패했습니다. 인터넷 연결(github.com)을 확인한 뒤 앱을 다시 실행하세요."
		touch "$STAMP"
	elif [ -z "$(find "$STAMP" -mtime -1 2>/dev/null)" ]; then
		say "daily upgrade"
		# a failed `uv tool install --force` can remove the installed env: keep a copy to put back
		ENV="$("$UV" tool dir)/langgraph-swagger" BAK="$SUPPORT/env-backup"
		rm -rf "$BAK"; cp -Rp "$ENV" "$BAK" 2>/dev/null
		if ! install_lgs || ! "$BIN/langgraph-swagger" --help >/dev/null 2>&1; then
			say "upgrade failed; using the installed version"
			if [ -d "$BAK" ]; then
				rm -rf "$ENV" && mv "$BAK" "$ENV"
				ln -sf "$ENV/bin/lgs" "$BIN/lgs"; ln -sf "$ENV/bin/langgraph-swagger" "$BIN/langgraph-swagger"
			fi
		fi
		rm -rf "$BAK"
		touch "$STAMP"
	fi

	say "lgs app $*"
	# lgs app opens the window itself; with a server already running it only opens a window
	nohup "$BIN/lgs" app "$@" >>"$LOG" 2>&1 &
	for _ in $(seq 1 150); do  # stay "starting" until the server answers (or 30s)
		pid_alive "$(server_pid)" && break
		pid_alive $! || break
		sleep 0.2
	done
}

serve() {
	start --no-open
	for _ in $(seq 1 300); do  # another launch may be installing: wait for it (60s)
		pid_alive "$(server_pid)" && break
		sleep 0.2
	done
	pid_alive "$(server_pid)" || fail "서버가 시작되지 않았습니다."
	sed -n 's/.*"url": *"\([^"]*\)".*/\1/p' "$SUPPORT/server.json"
}

case "${1:-start}" in
	start) start ;;
	serve) serve ;;
	alive) pid_alive "$(cat "$STARTING" 2>/dev/null)" || pid_alive "$(server_pid)" ;;
	stop) pid=$(server_pid); pid_alive "$pid" && kill "$pid" ;;
	*) echo "usage: $0 start|serve|alive|stop" >&2; exit 2 ;;
esac
