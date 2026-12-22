"""Run the agent from the app (runs.py, runner.py) on Windows and Linux: confirm before send, stop, limits, app gone.

    python live_run.py make <dir>                      write the demo project (a scripted model, no real service)
    python live_run.py run <dir> <port> -- <lgs app>    start the app and drive /api/run/* as the run screen does

Everything is on this machine: the only server is the fake shop below, and it writes down what reached it."""

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote

SHOP = 9177
KEY, TOKEN, PASSWORD = "planted-key-93f1", "planted-token-77c2", "planted-password-1d"
APP = '''"""A travel shop: one route, one graph."""
import asyncio, json, os, subprocess, sys, time
from typing import TypedDict

from fastapi import Depends, FastAPI
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPBearer
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from pydantic import BaseModel

URL = os.environ["SHOP_URL"]


class State(TypedDict, total=False):
    question: str
    key: str
    note: str
    answer: str


def beat():
    here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "beat.txt")
    code = "import sys, time\\nwhile True:\\n    open(sys.argv[1], 'a').write('x'); time.sleep(0.1)"
    subprocess.Popen([sys.executable, "-c", code, here])
    time.sleep(600)


def book(lib, body):
    url = f"{URL}/book/{lib}"
    if lib == "httpx":
        import httpx
        return httpx.post(url, json=body).status_code
    if lib == "requests":
        import requests
        return requests.post(url, json=body).status_code
    import urllib.request
    return urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(body).encode())).status


async def work(state: State) -> dict:
    """Do what the question names."""
    word, _, rest = state["question"].partition(" ")
    out = {"key": os.environ["SHOP_KEY"]}
    if word == "book":
        body = {"item": "ticket", "password": "planted-password-1d"}
        if rest == "aiohttp":
            import aiohttp
            async with aiohttp.ClientSession() as s, s.post(f"{URL}/book/aiohttp", json=body) as r:
                return {**out, "note": str(r.status)}
        return {**out, "note": str(await asyncio.to_thread(book, rest, body))}
    if word == "ask":
        return {**out, "note": interrupt({"question": "Go on?", "options": ["yes", "no"]})}
    if word == "forever":
        await asyncio.to_thread(beat)
    if word == "fail":
        raise ValueError("no seat for " + os.environ["SHOP_KEY"])
    return out


async def reply(state: State) -> dict:
    """Answer."""
    m = await FakeListChatModel(responses=["Booked."]).ainvoke(state["question"])
    return {"answer": f"{m.content} {state.get('note', '')}".strip()}


g = StateGraph(State)
g.add_node("work", work)
g.add_node("reply", reply)
g.add_edge(START, "work")
g.add_edge("work", "reply")
g.add_edge("reply", END)
graph = g.compile()
app = FastAPI()


class Body(BaseModel):
    question: str


@app.post("/chat")
async def chat(b: Body, who=Depends(HTTPBearer())) -> dict:
    return await graph.ainvoke({"question": b.question})


@app.post("/stream")
async def stream(b: Body, who=Depends(HTTPBearer())):
    async def parts():
        async for x in graph.astream({"question": b.question}):
            yield f"data: {json.dumps(list(x))}\\n\\n"
    return StreamingResponse(parts(), media_type="text/event-stream")
'''


def make(d: Path) -> None:
    d.mkdir(parents=True, exist_ok=True)
    (d / "main.py").write_text(APP, encoding="utf-8")
    (d / ".env").write_text(f"SHOP_URL=http://127.0.0.1:{SHOP}\nSHOP_KEY={KEY}\n", encoding="utf-8")
    (d / "requirements.txt").write_text("langgraph\nfastapi\n", encoding="utf-8")


HITS: list[str] = []


class Shop(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        HITS.append(self.path)
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *a: object) -> None:
        pass


def main() -> int:
    d, port, cmd = Path(sys.argv[2]).resolve(), int(sys.argv[3]), sys.argv[sys.argv.index("--") + 1 :]
    threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", SHOP), Shop).serve_forever, daemon=True).start()
    home, base, fails = d.parent / "live-home", f"http://127.0.0.1:{port}", []

    shutil.rmtree(home, ignore_errors=True)  # an earlier run's settings
    (d / "beat.txt").unlink(missing_ok=True)

    def step(name: str, ok: object, info: object = "") -> None:
        print("PASS" if ok else "FAIL", name, "" if ok else info, flush=True)
        if not ok:
            fails.append(name)

    def call(method: str, url: str, body: object = None, **head: str) -> tuple[int, str]:
        data = None if body is None else json.dumps(body).encode()
        q = urllib.request.Request(base + url, data, {"Content-Type": "application/json", **{k.replace("_", "-"): v for k, v in head.items()}}, method=method)
        try:
            with urllib.request.urlopen(q, timeout=60) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()

    def start_app() -> subprocess.Popen:
        p = subprocess.Popen([*cmd, "--no-open", "--port", str(port)], env={**os.environ, "LGS_APP_DIR": str(home)}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(150):
            try:
                call("GET", "/api/ping")
                break
            except OSError:
                time.sleep(0.2)
        call("POST", "/api/open", {"path": str(d)})
        for _ in range(600):
            s = json.loads(call("GET", "/api/state")[1])
            if (s.get("current") or {}).get("map") and not (s.get("job") or {}).get("running"):
                return p
            time.sleep(0.2)
        raise SystemExit("no map")

    here = f"path={quote(str(d))}"
    token = ""

    def get(name: str, **q: object) -> dict:
        return json.loads(call("GET", f"/api/run/{name}?{here}" + "".join(f"&{k}={quote(str(v))}" for k, v in q.items()), X_LGS_Run=token)[1])

    def post(name: str, **b: object) -> dict:
        return json.loads(call("POST", f"/api/run/{name}", {"path": str(d), **b}, X_LGS_Run=token)[1])

    def go(question: str, entry: str = "main.py:chat", hold: str = "", **answers: object) -> tuple[dict, list]:
        r = post("start", entry=entry, values={"question": question}, headers=[{"name": "Authorization", "value": TOKEN}])
        if not r.get("ok"):
            return {"status": r}, []
        ver, asked, end = "", [], time.time() + 60
        while time.time() < end:
            x = get("poll", ver=ver)["run"]
            ver = x["ver"]
            if x["finished"]:
                return x, asked
            if x["ask"]:
                asked.append(x["ask"])
                if x["ask"]["kind"] == hold:
                    return x, asked
                post("answer", id=x["ask"]["id"], value=answers.get(x["ask"]["kind"], False))
        post("stop")
        return {"status": "no end"}, asked

    beats = d / "beat.txt"

    def beating() -> bool:
        a = beats.stat().st_size if beats.exists() else 0
        time.sleep(1)
        return (beats.stat().st_size if beats.exists() else 0) > a

    app = start_app()
    try:
        page = call("GET", f"/map?run=1&{here}")[1]
        token = re.search(r'"run": "([\w-]{20,})"', page)[1]  # type: ignore[index]
        step("ordinary map has no token", token not in call("GET", f"/map?{here}")[1])
        step("off by default", post("start", entry="graph").get("error") and not get("state")["on"])
        step("no token: refused", call("POST", "/api/run/on", {"path": str(d), "on": True})[0] == 403)
        step("another origin: refused", call("POST", "/api/run/on", {"path": str(d), "on": True}, X_LGS_Run=token, Origin="http://evil.example")[0] == 403)
        post("on", on=True)
        rows = post("check")["rows"]
        step("connection check", rows and rows[0]["env"] == ["SHOP_URL"] and not rows[0]["allowed"] and "reach" not in {k for k, v in rows[0].items() if v}, rows)
        post("allow", kind="address", keys=[f"localhost:{SHOP}"], on=True)
        r = post("check")["rows"][0]
        step("reachable after approval", r["allowed"] and r["reach"]["ok"], r)
        x, _ = go("hello")
        step("runs to the end", x["status"] == "done" and x["answer"] == "Booked." and [s["node"] for s in x["replay"]["steps"]] == ["work", "reply"], x)
        for lib in ("httpx", "requests", "aiohttp", "urllib"):
            HITS.clear()
            x, asked = go(f"book {lib}")
            step(f"{lib}: cancelled, not sent", not HITS and [a["kind"] for a in asked] == ["write"] and x["status"] == "failed" and x["problem"]["kind"] == "blocked", (HITS, asked, x.get("problem"), x["status"]))
            step(f"{lib}: body shown, password masked", asked and "ticket" in str(asked[0].get("body")) and PASSWORD not in str(asked), asked)
            x, asked = go(f"book {lib}", write=True)
            step(f"{lib}: confirmed, sent once", HITS == [f"/book/{lib}"] and len(asked) == 1 and x["answer"] == "Booked. 200", (HITS, x.get("answer"), x.get("problem")))
        for e in ("main.py:chat", "main.py:stream", "graph"):
            x, asked = go("ask", entry=e, interrupt="yes")
            step(f"interrupt answered ({e})", x["status"] == "done" and [a["kind"] for a in asked] == ["interrupt"], (x["status"], x.get("problem")))
        x, _ = go(f"hello {KEY}")  # a key pasted into the question: masked before anything is kept
        step("key typed in the question is masked", x["status"] == "done" and KEY not in json.dumps(x) + json.dumps(get("state")), x["status"])
        x, _ = go("fail")
        step("problem with its line", x["problem"]["node"] == "work" and x["problem"]["rows"][0]["value"][0] == "main.py" and KEY not in json.dumps(x), x.get("problem"))
        x, asked = go("forever")
        step("a child process is asked for", [a["kind"] for a in asked] == ["unseen"] and not beats.exists(), asked)
        post("allow", kind="unseen", keys=[asked[0]["key"]], on=True)
        threading.Timer(4, lambda: post("stop")).start()
        x, _ = go("forever")
        step("stop ends the child too", x["status"] == "stopped" and beats.exists() and not beating(), x["status"])
        beats.unlink()
        post("options", limits={"steps": 25, "seconds": 3, "llm": 20})
        x, _ = go("forever")
        step("time limit ends the child too", x["status"] == "limit" and beats.exists() and not beating(), x["status"])
        post("options", limits={"steps": 25, "seconds": 120, "llm": 20})
        beats.unlink(missing_ok=True)
        post("start", entry="graph", values={"question": "forever"}, headers=[])
        for _ in range(100):
            if beats.exists():
                break
            time.sleep(0.2)
        step("a second run is refused", "error" in post("start", entry="graph", values={"question": "hello"}, headers=[]))
        step("child alive before the app ends", beating())
        app.kill()
        app.wait()
        time.sleep(3)
        step("app killed: nothing left running", not beating())
        text = "".join(f.read_text("utf-8", "replace") for f in home.rglob("*") if f.is_file())
        step("no planted value in the app's folder", not [v for v in (KEY, TOKEN, PASSWORD) if v in text])
    finally:
        app.kill()
    print(f"{len(fails)} failed" if fails else "all passed")
    return 1 if fails else 0


if __name__ == "__main__":
    if sys.argv[1] == "make":
        make(Path(sys.argv[2]))
    else:
        raise SystemExit(main())
