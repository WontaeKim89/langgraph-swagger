"""Fill the environment variables a run needs (runenv.py) on Windows, Linux and macOS, with planted values.

    python env_input.py make <dir>                      write the demo project (no model, no real service)
    python env_input.py run <dir> <port> -- <lgs app>    link a file, type values, run; then look for every
                                                         planted value in every answer, file, log and command line

The .env files are written here, at run time, and hold invented values. macOS: a scratch keychain file, not the login one."""

import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, quote_plus

SHOP = 9178
LINKED, SPACED, PASSWORD, TYPED, PLAIN, OWN, UNUSED, LATE = (
    "mk-linked-5a1c93", "mk spaced/7+d2=", "mk-pass@71:e", "mk-typed-e04b7f", "mk-plainword-28", "mk-own-c11d", "mk-unused-90ab", "mk-late-7731fe")  # fmt: skip
MARKS = {x for v in (LINKED, SPACED, PASSWORD, TYPED, PLAIN, OWN, UNUSED, LATE)
         for x in (v, quote(v, safe=""), quote_plus(v), base64.b64encode(v.encode()).decode().rstrip("="), base64.urlsafe_b64encode(v.encode()).decode().rstrip("="))}  # fmt: skip
APP = '''"""A travel shop: every way an agent may show a value it was given."""
import base64, logging, os, sys, time, urllib.request
from typing import TypedDict
from urllib.parse import quote

from langgraph.graph import END, START, StateGraph


class State(TypedDict, total=False):
    question: str
    seen: dict
    answer: str


NAMES = {"coupon": ["SHOP_COUPON", "OLD_SHOP_COUPON"]}


def first(names: list) -> str:
    for name in names:
        if value := os.getenv(name):
            return value
    return "none"


def read() -> dict:
    return {
        "linked": os.environ["agent-shop-key"],
        "spaced": os.environ["SHOP_SECRET"],
        "typed": os.environ["SHOP_TOKEN"],
        "place": os.environ["SHOP_PLACE"],
        "own": os.environ["OWN_VALUE"],
        "url": os.environ["SHOP_URL"],
        "color": os.getenv("SHOP_COLOR", "blue"),
        "coupon": first(NAMES["coupon"]),
        "late": os.getenv("YEK_ETAL_POHS"[::-1]) or "none",  # a name nobody can read off the code
    }


def work(state: State) -> dict:
    """Read the variables, and be careless with them."""
    v = read()
    raw = "|".join(v.values())
    forms = [raw, quote(v["spaced"], safe=""), *(base64.b64encode(x.encode()).decode() for x in v.values())]
    if state["question"] == "say":
        return {"seen": {**v, "forms": forms}, "answer": f"place is {v['place']}, late has {len(v['late'])}"}
    print(*forms, flush=True)
    print(*forms, file=sys.stderr, flush=True)
    logging.warning("values %s", forms)
    if state["question"] == "call":
        req = urllib.request.Request("http://127.0.0.1:9178/hold?key=" + quote(v["linked"], safe=""), headers={"X-Key": v["typed"]})
        return {"answer": str(urllib.request.urlopen(req).status)}
    if state["question"] == "wait":
        time.sleep(600)
    if state["question"] == "fail":
        raise ValueError(f"no seat for {forms}")
    return {"answer": " ".join(forms)}


g = StateGraph(State)
g.add_node("work", work)
g.add_edge(START, "work")
g.add_edge("work", END)
graph = g.compile()
'''


def git(d: Path, *a: str) -> None:
    subprocess.run(["git", "-c", "user.name=ci", "-c", "user.email=ci@example.com", "-C", str(d), *a], check=True, capture_output=True)


def make(d: Path) -> None:
    d.mkdir(parents=True, exist_ok=True)
    (d / "main.py").write_text(APP, encoding="utf-8")
    (d / "tests").mkdir(exist_ok=True)
    (d / "tests" / "test_shop.py").write_text("import os\n\nos.environ['ONLY_IN_TESTS']\nos.environ['SHOP_COLOR']\n", encoding="utf-8")
    (d / "load.py").write_text("import os\n\nos.environ['ONLY_IN_A_SCRIPT']\n", encoding="utf-8")
    (d / "requirements.txt").write_text("langgraph\n", encoding="utf-8")
    (d / ".gitignore").write_text(".venv\n.env*\nenvs/\n.langgraph-swagger\n", encoding="utf-8")


HITS: list[tuple[str, str]] = []


class Shop(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        HITS.append((self.path, self.headers.get("X-Key") or ""))
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *a: object) -> None:
        pass


def command_lines() -> str:
    if os.name == "nt":
        cmd = ["powershell", "-NoProfile", "-Command", "Get-CimInstance Win32_Process | ForEach-Object { $_.CommandLine }"]
    else:
        cmd = ["ps", "-axww", "-o", "command="]
    return subprocess.run(cmd, capture_output=True, text=True, errors="replace").stdout


def main() -> int:
    d, port, cmd = Path(sys.argv[2]).resolve(), int(sys.argv[3]), sys.argv[sys.argv.index("--") + 1 :]
    threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", SHOP), Shop).serve_forever, daemon=True).start()
    box = Path(tempfile.mkdtemp(prefix="envin-"))  # everything of this run: the app's folder, its temp folder, its output
    home, tmp, log, base, fails, heard = box / "home", box / "tmp", box / "app.log", f"http://127.0.0.1:{port}", [], []
    tmp.mkdir()
    env = {**os.environ, "LGS_APP_DIR": str(home), "TMPDIR": str(tmp), "TEMP": str(tmp), "TMP": str(tmp), "LGS_RUN_SERVICE": "LGS run (ci)"}
    chain = box / "ci.keychain"
    if sys.platform == "darwin":
        for a in (["create-keychain", "-p", "ci"], ["set-keychain-settings"], ["unlock-keychain", "-p", "ci"]):
            subprocess.run(["security", *a, str(chain)], check=True)
        env["LGS_KEYCHAIN"] = str(chain)

    # the same repo in another folder, cloned over ssh; its .env is the one to link
    twin = d.parent / f"{d.name} 사본"
    make(twin)
    for folder, url in ((twin, "git@github.com:Demo-Org/travel-shop.git"), (d, "https://github.com/demo-org/travel-shop")):
        git(folder, "init", "-q")
        git(folder, "config", "remote.origin.url", url)
    linked = twin / ".env"
    text = f"# demo\nexport agent-shop-key = '{LINKED}'\nSHOP_SECRET=\"{SPACED}\"\nSHOP_URL=http://demo:{quote(PASSWORD, safe='')}@127.0.0.1:{SHOP}/\nOWN_VALUE={UNUSED}x\nNOT_READ={UNUSED}\n"
    linked.write_text(text, encoding="utf-8")
    (d / ".env").write_text(f"OWN_VALUE={OWN}\nagent-shop-key=from-own\n", encoding="utf-8")
    (twin / ".env.big").write_text("A=1\n" * 400_000, encoding="utf-8")
    (twin / ".env.binary").write_bytes(b"A=1\0\1\2")
    (twin / ".env.example").write_text("SHOP_TOKEN=\n", encoding="utf-8")
    if os.name != "nt":
        (twin / ".env.link").unlink(missing_ok=True)
        (twin / ".env.link").symlink_to(linked)
        if not (twin / ".env.pipe").exists():
            os.mkfifo(twin / ".env.pipe")

    def step(name: str, ok: object, info: object = "") -> None:
        print("PASS" if ok else "FAIL", name, "" if ok else info, flush=True)
        if not ok:
            fails.append(name)

    def call(method: str, url: str, body: object = None, **head: str) -> tuple[int, str]:
        data = None if body is None else json.dumps(body).encode()
        q = urllib.request.Request(base + url, data, {"Content-Type": "application/json", **{k.replace("_", "-"): v for k, v in head.items()}}, method=method)
        try:
            with urllib.request.urlopen(q, timeout=60) as r:
                code, got = r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            code, got = e.code, e.read().decode()
        heard.append((url, got))
        return code, got

    here = f"path={quote(str(d))}"
    token = ""

    def start_app() -> subprocess.Popen:
        nonlocal token
        with log.open("ab") as out:
            p = subprocess.Popen([*cmd, "--no-open", "--port", str(port)], env=env, stdout=out, stderr=out)
        for _ in range(150):
            try:
                call("GET", "/api/ping")
                break
            except OSError:
                time.sleep(0.2)
        for folder in (twin, d):
            call("POST", "/api/open", {"path": str(folder)})
            for _ in range(600):
                s = json.loads(call("GET", "/api/state")[1])
                if (s.get("current") or {}).get("path") == str(folder) and s["current"].get("map") and not (s.get("job") or {}).get("running"):
                    break
                time.sleep(0.2)
            else:
                raise SystemExit(f"no map: {s}")
        token = re.search(r'"run": "([\w-]{20,})"', call("GET", f"/map?run=1&{here}")[1])[1]  # type: ignore[index]
        return p

    def get(name: str, **q: object) -> dict:
        return json.loads(call("GET", f"/api/run/{name}?{here}" + "".join(f"&{k}={quote(str(v))}" for k, v in q.items()), X_LGS_Run=token)[1])

    def post(route: str, **b: object) -> dict:
        return json.loads(call("POST", f"/api/run/{route}", {"path": str(d), **b}, X_LGS_Run=token)[1])

    def go(question: str, until: float = 60) -> dict:
        r = post("start", entry="graph", values={"question": question}, headers=[])
        if not r.get("ok"):
            return {"status": r}
        ver, end = "", time.time() + until
        while time.time() < end:
            x = get("poll", ver=ver)["run"]
            ver = x["ver"]
            if x["finished"]:
                return x
            time.sleep(0.05)
        return {**x, "status": "still running"}

    def sources() -> dict:
        return {r["name"]: r["from"] for r in get("env")["rows"]}

    app = start_app()
    try:
        step("off: nothing is read or said", post("envfind").get("error") and post("envset", name="SHOP_TOKEN", value=TYPED).get("error"))
        post("on", on=True)
        step("no token: refused", call("POST", "/api/run/envset", {"path": str(d), "name": "SHOP_TOKEN", "value": "x"})[0] == 403)
        step("another origin: refused", call("POST", "/api/run/envset", {"path": str(d), "name": "SHOP_TOKEN", "value": "x"}, X_LGS_Run=token, Origin="http://evil.example")[0] == 403)
        need = {r["name"]: r["required"] for r in get("env")["rows"]}
        step("a list of names is followed; a test and a script the graph never uses ask for nothing",
             need.get("SHOP_COUPON") is need.get("OLD_SHOP_COUPON") is need.get("SHOP_COLOR") is False and sum(x is True for x in need.values()) == 6
             and not set(need) & {"ONLY_IN_TESTS", "ONLY_IN_A_SCRIPT"} and len(get("env")["made"]) == 1, need)  # fmt: skip
        found = post("envfind")
        labels = {f["label"]: f for f in found["files"]}
        mine = labels.get(f"{twin.name}/.env")
        step("the other clone's .env is listed", mine and mine["has"] == 4 and not mine["why"], found)
        step("too big and binary files say why; links, pipes and examples are not listed",
             {k.split("/")[1] for k, f in labels.items() if f["why"]} == {".env.big", ".env.binary"} and len(labels) == 3, labels)  # fmt: skip
        step("a path in the request links nothing", all(post("envlink", id=x, file=str(linked), path_=str(linked)).get("error") for x in (str(linked), "", "../.env")) and not get("env")["file"])
        step("a big file is not linked", post("envlink", id=labels[f"{twin.name}/.env.big"]["id"]).get("error"))
        post("envlink", id=mine["id"])
        post("envset", name="SHOP_TOKEN", value=TYPED)
        got = post("envpaste", text=f"SHOP_PLACE={PLAIN}\nSHOP_LATE_KEY={LATE}\nSOMETHING_ELSE={UNUSED}\nPATH=/nowhere\nPYTHONPATH=/nowhere\nLGS_X=1\n{TYPED}==\n")
        step("pasted lines: names not in the list are taken too, those about the machine are not",
             (got.get("taken"), got.get("extra"), got.get("guarded"), got.get("unread")) == (1, ["SHOP_LATE_KEY", "SOMETHING_ELSE"], ["PATH", "PYTHONPATH", "LGS_X"], 1)
             and [x["name"] for x in got["env"]["extra"]] == ["SHOP_LATE_KEY", "SOMETHING_ELSE"], got)  # fmt: skip
        s = sources()
        step("typed, then linked, then the project's own", (s["SHOP_TOKEN"], s["SHOP_PLACE"], s["agent-shop-key"], s["OWN_VALUE"], s["SHOP_COLOR"]) == ("typed", "typed", "file", "file", None), s)
        linked.write_text(text.replace(f"OWN_VALUE={UNUSED}x\n", ""), encoding="utf-8")
        step("an edited file is read again", sources()["OWN_VALUE"] == "own", sources())
        post("check")
        x = go("say")
        step("every value reached the agent, none came back", x["status"] == "done" and "place is" in x["answer"] and f"late has {len(LATE)}" in x["answer"], x)
        step("print, log, answer", go("print")["status"] == "done")
        step("an error that names them", go("fail")["status"] == "failed")
        post("allow", kind="address", keys=[f"127.0.0.1:{SHOP}", f"localhost:{SHOP}"], on=True)
        x = go("call")
        step("the server got the real values", HITS and HITS[-1] == (f"/hold?key={quote(LINKED, safe='')}", TYPED) and x["status"] == "done", (len(HITS), x["status"], x.get("problem")))
        go("wait", until=4)
        lines = command_lines()
        step("in no command line", "langgraph" in lines and not [m for m in MARKS if m in lines])
        post("stop")
        for _ in range(100):
            if not get("state").get("running"):
                break
            time.sleep(0.1)

        # kept values: only where the page says, and gone when it is switched off
        post("envkeep", on=True)
        app.kill()
        app.wait()
        app = start_app()
        step("kept over a restart", sources()["SHOP_TOKEN"] == "typed" and len(get("env")["extra"]) == 2, sources())
        store = home / "secrets.json"
        if sys.platform == "darwin":
            step("in the keychain, not in a file", "LGS run (ci)" in subprocess.run(["security", "dump-keychain", str(chain)], capture_output=True, text=True).stdout and not store.exists())
        else:
            step("in the user-only file", TYPED in store.read_text("utf-8") and LATE in store.read_text("utf-8") and (os.name == "nt" or store.stat().st_mode & 0o77 == 0))
        post("envkeep", on=False)
        linked.unlink()
        r = post("start", entry="graph", values={"question": "say"}, headers=[])
        step("the linked file is gone: said, not run", "파일이 없습니다" in str(r.get("error")), r)
        post("envunlink")
        post("on", on=False, forget=True)
        app.kill()
        app.wait()

        # every answer the app gave, every file it wrote, everything it printed
        bad = sorted({u.split("?")[0] for u, t in heard for m in MARKS if m in t or m in json.dumps(t)[1:-1]})
        step(f"no planted value in {len(heard)} answers", not bad, bad)
        files = [f for root in (home, tmp, d / ".langgraph-swagger", twin / ".langgraph-swagger", log) for f in ([root] if root.is_file() else root.rglob("*")) if f.is_file()]
        bad = [f.name for f in files if any(m.encode() in f.read_bytes() for m in MARKS)]
        step(f"no planted value in {len(files)} files (app folder, temp folder, map, app output)", files and not bad, bad)
        if sys.platform == "darwin":
            step("nothing left in the keychain", "LGS run" not in subprocess.run(["security", "dump-keychain", str(chain)], capture_output=True, text=True).stdout)
    finally:
        app.kill()
        if sys.platform == "darwin":
            subprocess.run(["security", "delete-keychain", str(chain)], check=False)
        shutil.rmtree(box, ignore_errors=True)
    print(f"{len(fails)} failed" if fails else "all passed")
    return 1 if fails else 0


if __name__ == "__main__":
    if sys.argv[1] == "make":
        make(Path(sys.argv[2]))
    else:
        raise SystemExit(main())
