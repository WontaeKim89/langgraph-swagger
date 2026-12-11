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

	BIN=$("$UV" tool dir --bin 2>/dev/null || echo "$HOME/.local/bin")
	STAMP="$SUPPORT/last-upgrade"
	if [ ! -x "$BIN/lgs" ]; then
		notify "처음 실행: langgraph-swagger 를 설치하는 중입니다"
		say "installing $SRC"
		"$UV" tool install --quiet --force "$SRC" >>"$LOG" 2>&1 \
			|| fail "langgraph-swagger 설치에 실패했습니다 (git 과 인터넷 연결이 필요합니다)."
		touch "$STAMP"
	elif [ -z "$(find "$STAMP" -mtime -1 2>/dev/null)" ]; then
		say "daily upgrade"
		"$UV" tool install --quiet --force --upgrade "$SRC" >>"$LOG" 2>&1 || say "upgrade failed; using the installed version"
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
