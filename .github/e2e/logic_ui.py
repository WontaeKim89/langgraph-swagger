"""판단 순서 and 판단 비교 in the real app (logic.py, logic_view.js): a fictional repo with two merges. No network, no AI.

    python logic_ui.py <empty dir> <port> -- <lgs app>    needs Playwright, langgraph in this Python"""

import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OLD = '    blocked = "주식" in state.user_query\n'
ONE = '    if len(state.user_query) > LIMIT:\n        return {"blocked": True}\n' + OLD
TWO = '    if len(state.user_query) > LIMIT:\n        return {"blocked": True}\n    if OFF_TOPIC.search(state.user_query):\n        return {"blocked": True}\n' + OLD


def make(box: Path) -> Path:
    d = box / "trip"
    shutil.copytree(ROOT / "examples/travel_desk", d / "travel_desk", ignore=shutil.ignore_patterns("__pycache__"))
    (d / ".gitignore").write_text(".langgraph-swagger/\n__pycache__/\n")
    f = d / "travel_desk/graph.py"
    src = f.read_text("utf-8")
    assert OLD in src and "from typing import Any\n" in src

    def git(*a: str) -> None:
        subprocess.run(["git", "-C", str(d), "-c", "user.name=ci", "-c", "user.email=ci@example.com", *a], check=True, capture_output=True)

    def put(body: str, head: str) -> None:
        f.write_text(src.replace(OLD, body).replace("from typing import Any\n", "import re\nfrom typing import Any\n").replace("\n\ndef check_question", f"\n{head}\n\ndef check_question", 1), "utf-8", newline="\n")

    git("init", "-q", "-b", "main")
    put(ONE, "LIMIT = 500\n")
    git("add", ".")
    git("commit", "-qm", "Merge pull request #1 from o/one")
    put(TWO, 'LIMIT = 300\nOFF_TOPIC = re.compile(r"(주식|코인).{0,5}추천")\n')
    git("commit", "-qam", "Refuse off-topic questions earlier (#2)")
    return d


def main() -> int:
    box, port, cmd = Path(sys.argv[1]).resolve(), int(sys.argv[2]), sys.argv[sys.argv.index("--") + 1 :]
    d, url = make(box), f"http://127.0.0.1:{port}"

    def ask(at: str, body: object = None) -> dict:
        q = urllib.request.Request(url + at, None if body is None else json.dumps(body).encode(), {"Content-Type": "application/json"})
        with urllib.request.urlopen(q, timeout=60) as r:
            return json.loads(r.read().decode())

    env = {**os.environ, "LGS_APP_DIR": str(box / "home"), "PYTHONUTF8": "1", "LGS_UPDATE_FIRST": "99999", "LGS_CLAUDE": "/nonexistent", "LGS_CODEX": "/nonexistent"}
    with (box / "app.log").open("ab") as out:
        app = subprocess.Popen([*cmd, "--no-open", "--port", str(port)], env=env, stdout=out, stderr=out)
    try:
        for _ in range(300):
            try:
                ask("/api/ping")
                break
            except (urllib.error.URLError, ConnectionError, ValueError):
                time.sleep(0.1)
        ask("/api/open", {"path": str(d)})
        for _ in range(900):
            s = ask("/api/state")
            if (s.get("current") or {}).get("path") == str(d) and s["current"].get("map") and not (s.get("job") or {}).get("running"):
                break
            time.sleep(0.1)
        return subprocess.call(["node", str(Path(__file__).with_name("logic_ui.mjs")), f"{url}/", str(d), str(box / "shots")])
    finally:
        app.terminate()


if __name__ == "__main__":
    sys.exit(main())
