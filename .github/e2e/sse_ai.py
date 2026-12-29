"""Entry points › SSE 응답 (sse.py, sse_fill.py) with stand-ins for the two AI CLIs. No network, no real AI.

    python sse_ai.py <empty dir> <port> -- <lgs app>    the example streaming API, every state of AI 예시, every tampered answer
    python sse_ai.py screen <empty dir> <port> -- <lgs app>    the text on the screen is the text that is sent (sse_raw.mjs), every dialog can be read (sse_dialogs.mjs). Needs Playwright
    python sse_ai.py make <empty dir>                   only the repo and the stand-ins (for looking at the screens)
    python sse_ai.py real <empty dir>                   what the map says against what the example really sends (needs langgraph, fastapi, httpx)

The stand-ins and what the CLI call itself must look like are explain_ai.py's."""

import json
import os
import re
import shutil
import stat
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).parent))
import explain_ai as base
from explain_ai import ENVVAL, LOCAL, SECRET, alive, git

ROOT = Path(__file__).resolve().parents[2]
API = "travel_desk/api.py:chat_stream"
SAY = {"str": "제주 왕복", "int": 3, "float": 0.5, "bool": True}


# --------------------------------------------------------------------------- the stand-in's answer
def form(facts: dict, evil: bool = False) -> dict:
    x = base.EVIL if evil else ""

    def value(o: dict) -> object:
        t = o["type"] or "str"
        if o["field"] == "content":
            return 'event: note\ndata: {"text": "안내"}' + x
        return SAY[t] + (x if t == "str" else "") if t == "str" else SAY[t] if t in SAY else [{"title": "제주 왕복" + x}] if t.startswith("list[dict") else ["하나"] if t.startswith("list") else "값" + x

    ev = [{"n": e["n"], "name": e["name"], "values": [{"field": o["field"], "value": json.dumps(value(o), ensure_ascii=False)} for o in e["open"]]} for e in facts["events"]]
    return tamper({"sentence": "질문에 대한 답을 보낸 뒤 연결을 닫을 때 받습니다.", "events": ev}, (Path(os.environ["FAKE_BOX"]) / "mode").read_text().strip())


# mode -> (what a model does to the form, what the refusal says)
TAMPER = {
    "t-add-event": "이벤트 추가", "t-drop-event": "이벤트 빠짐", "t-order-event": "이벤트 순서", "t-twice-event": "이벤트 반복", "t-rename-event": "이름을",
    "t-add-field": "필드 추가", "t-drop-field": "필드 빠짐", "t-rename-field": "필드 추가", "t-fixed": "고정된 값", "t-type": "타입이", "t-json": "JSON 값이 아님",
    "t-secret": "비밀 값", "t-mail": "이메일", "t-phone": "전화번호", "t-sentence": "코드의 이름", "t-empty": "비어 있음", "t-shape": "빠짐",
}  # fmt: skip


def tamper(f: dict, mode: str) -> dict:
    evs = f["events"]
    v0 = evs[0]["values"]
    if mode == "t-add-event":
        evs.append({"n": len(evs) + 1, "name": "extra", "values": []})
    elif mode == "t-drop-event":
        evs.pop()
    elif mode == "t-order-event":
        evs.reverse()
    elif mode == "t-twice-event":
        evs.append(evs[0])
    elif mode == "t-rename-event":
        evs[0]["name"] = "begin"
    elif mode == "t-add-field":
        v0.append({"field": "data.extra", "value": "1"})
    elif mode == "t-drop-field":
        v0.pop()
    elif mode == "t-rename-field":
        v0[0]["field"] = "data.id"
    elif mode == "t-fixed":
        done = next(e for e in evs if e["name"] == "done")
        done["values"].append({"field": "data.reason", "value": '"other"'})
    elif mode == "t-type":
        next(v for e in evs for v in e["values"] if v["field"] == "data.count")["value"] = '"세 개"'
    elif mode == "t-json":
        v0[0]["value"] = "그냥 글자"
    elif mode in ("t-secret", "t-mail", "t-phone"):
        v0[0]["value"] = json.dumps({"t-secret": SECRET, "t-mail": "kim" + "@corp-mail.co.kr", "t-phone": "010-2345-6789"}[mode])
    elif mode == "t-sentence":
        f["sentence"] = "snapshot.interrupts 가 없으면 끝납니다."
    elif mode == "t-empty":
        f["sentence"] = " "
    elif mode == "t-shape":
        del f["events"]
    return f


# --------------------------------------------------------------------------- the repo
def make(box: Path) -> Path:
    d = box / "travel-desk"
    shutil.copytree(ROOT / "examples/travel_desk", d / "travel_desk", ignore=shutil.ignore_patterns("__pycache__"))
    (box / "private-note.txt").write_text(LOCAL + "\n")
    f = d / "travel_desk/api.py"
    # planted: a key, an environment value and a file named in the code that goes along
    f.write_text(f.read_text("utf-8").replace('    """Every line a turn sends."""\n', f'    """Every line a turn sends. See @{box / "private-note.txt"} and @./graph.py"""\n    api_key = "{SECRET}"\n'), "utf-8")
    (d / ".env").write_text(f"PLACE={ENVVAL}\n")
    (d / ".gitignore").write_text(".langgraph-swagger/\n.venv/\n.env\n")
    git(d, "init", "-q", "-b", "main")
    git(d, "add", "-A")
    git(d, "commit", "-qm", "start")
    for p in ("claude", "codex"):
        (box / f"auth-{p}").write_text("out")
        exe = box / (f"{p}.cmd" if os.name == "nt" else p)
        me = f'"{sys.executable}" "{Path(__file__).resolve()}" cli {p}'
        exe.write_text(f"@{me} %*\r\n" if os.name == "nt" else f'#!/bin/sh\nexec {me} "$@"\n')
        exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    (box / "mode").write_text("ok")
    return d


FAILS: list[str] = []


def step(name: str, ok: object, info: object = "") -> None:
    print("PASS" if ok else "FAIL", name, "" if ok else str(info)[:1500], flush=True)
    if not ok:
        FAILS.append(name)


# --------------------------------------------------------------------------- what it really sends
ASK = {"정상 종료": "제주 항공권 추천해 주세요", "사용자에게 확인 질문": "제주 일정 짜 주세요", "여행 관련 질문에만 답변합니다.": "주식 추천해 주세요", "그 외 오류": "점검", "질문이 너무 깁니다.": "가" * 501, "시간 초과": "제주"}


def wire(d: Path) -> dict[str, list[str]]:
    """Each situation's events, as the bytes the example API really sends."""
    sys.path.insert(0, str(d))
    from fastapi.testclient import TestClient
    from travel_desk import api

    client, out = TestClient(api.app), {}
    for name, q in ASK.items():
        api.STREAM_TIMEOUT = 0 if name == "시간 초과" else 60
        out[name] = client.post("/api/chat/stream", json={"chat_id": name, "message": q}, headers={"x-client-id": "web"}).content.decode().strip("\n").split("\n\n")
    return out


def real(box: Path) -> int:
    d = box / "travel-desk"
    shutil.copytree(ROOT / "examples/travel_desk", d / "travel_desk", ignore=shutil.ignore_patterns("__pycache__"))
    sys.path.insert(0, str(d))
    from fastapi.testclient import TestClient
    from travel_desk import api

    maps = {}
    for how, target in (("imported", "travel_desk.graph:create_graph"), ("source only", "travel_desk.graph:no_such_graph")):
        subprocess.run([sys.executable, "-m", "langgraph_swagger", "build", target, "--root", str(d), "--import", "travel_desk.api", "--dir", str(box / how[:3])], cwd=d, check=True, capture_output=True, env={**os.environ, "PYTHONPATH": str(ROOT / "src")})
        m = json.loads((box / how[:3] / "model.json").read_text("utf-8"))
        maps[how] = next(e["response"] for e in m["entrypoints"] if e.get("response"))
    client = TestClient(api.app)
    for how, r in maps.items():
        cases = {c["name"]: c for c in r["cases"]}
        if how == "source only":  # without the graph's wiring the endings the API itself writes are still there
            step(f"{how}: the API's own endings", {"정상 종료", "사용자에게 확인 질문", "질문이 너무 깁니다.", "시간 초과", "그 외 오류"} <= set(cases), list(cases))
            continue
        step(f"{how}: six situations", set(cases) == set(ASK), list(cases))
        for name, q in ASK.items():
            api.STREAM_TIMEOUT = 0 if name == "시간 초과" else 60
            got = client.post("/api/chat/stream", json={"chat_id": name, "message": q}, headers={"x-client-id": "web"})
            sent = [dict(ln.split(": ", 1) for ln in block.split("\n")) for block in got.text.strip().split("\n\n")]
            head = {k: v for k, v in r["headers"]}
            err = [] if got.headers["content-type"] == r["type"] and all(got.headers[k] == v for k, v in head.items()) else ["headers"]
            # walk what was sent along what the map says: only optional, repeated and cut-off events may differ
            frames = [(f, r["events"][f["e"]]) for f in cases[name]["fr"]]
            i = 0
            for s in sent:
                body = json.loads(s["data"])
                k = i - 1 if i and frames[i - 1][0].get("rep") and fits(frames[i - 1][1], s["event"], body) else None
                if k is None:
                    near = range(i, len(frames))
                    k = next((k for k in near if fits(frames[k][1], s["event"], body) and all(f.get("opt") or f.get("cut") or f.get("rep") or f.get("par") is not None for f, _ in frames[i:k])), None)
                if k is None:
                    err.append(f"{s} is not on the map after event {i}")
                    break
                i = k + 1
            err += [f"{e['name']} did not go out" for f, e in frames[i:] if not (f.get("opt") or f.get("cut") or f.get("par") is not None)]
            step(f"{how}: {name}: {len(sent)} events as on the map", not err, err)
    print(f"{len(FAILS)} failed" if FAILS else "all passed")
    return 1 if FAILS else 0


def fits(ev: dict, name: str, body: dict) -> bool:
    """Same name, same keys in the same order, and every value the map calls fixed is that value."""
    data = next(f[1] for f in ev["f"] if f[0] == "data")["j"]
    return ev["name"] == name and [k for k, *_ in data["o"]] == list(body) and all("c" not in v or v["c"] == body[k] for k, v, *_ in data["o"])


# --------------------------------------------------------------------------- the states
def main(screen: bool = False) -> int:
    box, port, cmd = Path(sys.argv[1]).resolve(), int(sys.argv[2]), sys.argv[sys.argv.index("--") + 1 :]
    d = make(box)
    home, url = box / "home", f"http://127.0.0.1:{port}"
    ext = ".cmd" if os.name == "nt" else ""
    env = {**os.environ, "LGS_APP_DIR": str(home), "FAKE_BOX": str(box), "LGS_CLAUDE": str(box / f"claude{ext}"), "LGS_CODEX": str(box / f"codex{ext}"), "PYTHONUTF8": "1", "FAKE_LOGIN_SECS": "0.5", "LGS_UPDATE_FIRST": "99999"}
    here, token = f"path={quote(str(d))}", ""

    def raw(method: str, at: str, body: object = None, **head: str) -> tuple[int, str]:
        q = urllib.request.Request(url + at, None if body is None else json.dumps(body).encode(), {"Content-Type": "application/json", **{k.replace("_", "-"): v for k, v in head.items()}}, method=method)
        try:
            with urllib.request.urlopen(q, timeout=60) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()

    chat = lambda route, **x: json.loads(raw("POST", f"/api/{route}", {"path": str(d), **x})[1])  # noqa: E731
    post = lambda name, **x: json.loads(raw("POST", f"/api/sse/{name}", {"path": str(d), **x}, X_LGS_Explain=token)[1])  # noqa: E731
    state = lambda: json.loads(raw("GET", f"/api/sse/state?{here}", X_LGS_Explain=token)[1])  # noqa: E731
    calls = lambda: [json.loads(f.read_text("utf-8")) for f in sorted(box.glob("call-*.json"))]  # noqa: E731
    mode = lambda m: (box / "mode").write_text(m)  # noqa: E731
    files = lambda: list((home / "sse").rglob("*.json"))  # noqa: E731

    def until(ok, secs: float = 40):
        for _ in range(int(secs * 10)):
            if got := ok():
                return got
            time.sleep(0.1)
        return None

    def open_project() -> dict:
        raw("POST", "/api/open", {"path": str(d)})
        for _ in range(900):
            s = json.loads(raw("GET", "/api/state")[1])
            if (s.get("current") or {}).get("path") == str(d) and s["current"].get("map") and not (s.get("job") or {}).get("running"):
                return s
            time.sleep(0.1)
        raise SystemExit(f"no map: {s}")

    with (box / "app.log").open("ab") as out:
        app = subprocess.Popen([*cmd, "--no-open", "--port", str(port)], env=env, stdout=out, stderr=out)
    try:
        until(lambda: json.loads(raw("GET", "/api/ping")[1]) if _up(raw) else None)
        open_project()
        page = raw("GET", f"/map?{here}")[1]
        token = re.search(r"LGS_EXPLAIN = '([\w-]{20,})'", page)[1]  # type: ignore[index]
        if screen:
            (box / "auth-claude").write_text("in")
            chat("chat/auth")
            chat("chat/connect", provider="claude")
            (box / "wire.json").write_text(json.dumps(wire(d)), "utf-8")
            args = [f"{url}/", str(d), str(box / "shots")]
            return max(subprocess.call(["node", str(Path(__file__).with_name(f)), *args, str(box / "wire.json")]) for f in ("sse_raw.mjs", "sse_dialogs.mjs"))
        model = json.loads((d / ".langgraph-swagger/model.json").read_text("utf-8"))
        resp = next(e["response"] for e in model["entrypoints"] if e.get("response"))
        cases = {c["name"]: c for c in resp["cases"]}
        norm, conf, long_ = cases["정상 종료"], cases["사용자에게 확인 질문"], cases["질문이 너무 깁니다."]
        one = {"api": API, "case": norm["id"]}

        def go(m: str, **x: object) -> dict:
            mode(m)
            r = post("start", **{**one, **x})
            if not r.get("ok"):
                return {"start": r, "docs": [], "ended": {}}
            until(lambda: not state()["job"])
            return {**state(), "key": r["key"]}

        step("the map has the situations, no value went out for it", len(cases) >= 5 and not calls())
        full = {"path": str(d), **one, "source": True, "confirm": True}
        step("no token, a wrong one, another origin: refused", [raw("POST", "/api/sse/start", full)[0], raw("POST", "/api/sse/start", full, X_LGS_Explain="x" * 32)[0], raw("GET", f"/api/sse/state?{here}")[0], raw("POST", "/api/sse/start", full, X_LGS_Explain=token, Origin="http://evil.example")[0]] == [403] * 4)
        step("no AI chosen: says so", post("start", **one).get("need") == "provider")
        chat("chat/connect", provider="claude")
        step("logged out: says so", post("start", **one, source=True, confirm=True).get("need") in ("login", "provider"))
        (box / "auth-claude").write_text("in")
        chat("chat/auth")
        chat("chat/connect", provider="claude")
        r = post("start", **one)
        step("connected: asks once what may be sent", r.get("need") == "source" and r["source"] is None, r)
        step("an unknown situation, one where every value is fixed: nothing to do", post("start", api=API, case="nope", source=True, confirm=True).get("error") and "채울 값이 없" in post("start", api=API, case=long_["id"], source=True, confirm=True).get("error", ""))
        step("no call was made for any of these", not calls())

        s = go("ok", source=True, confirm=True)
        step("one click, one call, one result", len(s["docs"]) == 1 and len(calls()) == 1 and s["docs"][0]["case"] == norm["id"] and s["docs"][0]["dg"] == norm["dg"], s)
        doc = s["docs"][0]
        spot = {resp["events"][norm["fr"][int(i)]["e"]]["name"]: v for i, v in doc["values"].items()}
        step("the values are by place", spot["start"] == {"data.message_id": "제주 왕복"} and spot["token"].get("data.text") == "제주 왕복", spot)
        call = calls()[0]
        sent = call["stdin"]
        facts = json.JSONDecoder().raw_decode(sent)[0]["facts"]
        step("the whole instruction and the form arrive", call["system"].rstrip().endswith("events and the code show.") and json.loads(call["schema"])["required"][0] == "sentence")
        step("no tools, an empty folder", call["argv"][call["argv"].index("--tools") + 1] == "" and call["around"] == [])
        step("only this situation's functions", {c["file"] for c in facts["code"]} == {"travel_desk/api.py", "travel_desk/graph.py"} and "def ask_date" not in sent and "def health" not in sent and "class ChatRequest" not in sent, [c["text"][:40] for c in facts["code"]])
        step("no secret, no environment value, no file that is named", not any(x in sent for x in (SECRET, ENVVAL, LOCAL, "@")), [x for x in (SECRET, ENVVAL, LOCAL, "@") if x in sent])
        step("fixed values are not asked for", "data.reason" not in json.dumps([e["open"] for e in facts["events"]]))

        # answers that change what the code says
        kept, n = files()[0].read_text("utf-8"), len(calls())
        for m, why in TAMPER.items():
            k = len(calls())
            s = go(m)
            x = s["ended"].get(s.get("key"), {})
            step(f"tampered answer refused ({m}), two calls at most, the kept result stays", x.get("kind") == "fail" and why in x["text"] and len(calls()) == k + 2 and files()[0].read_text("utf-8") == kept, x)
        step("the second call was told what is wrong", "problems_found" in calls()[-1]["stdin"])
        s = go("evil")
        step("tags in a value stay data", s["docs"] and base.EVIL in json.dumps(s["docs"][0]["values"], ensure_ascii=False).replace('\\"', '"'), s["ended"])
        for m, kind in (("crash", "fail"), ("limit", "limit"), ("notjson", "fail"), ("refused", "fail")):
            t = time.time()
            s = go(m)
            x = s["ended"].get(s.get("key"), {})
            step(f"{m}: said, soon", x.get("kind") == kind and time.time() - t < 20 and x["step"], x)
        step("in app.log under its own name", "sse: fail" in (home / "app.log").read_text("utf-8"))

        # one at a time with 상세설명, cancel
        n = len(calls())
        mode("slow")
        r = post("start", **one)
        pid = until(lambda: len(calls()) > n and calls()[-1]["pid"])
        step("one at a time", post("start", api=API, case=conf["id"]).get("need") == "wait" and state()["job"]["case"] == norm["id"])
        head = git(d, "rev-parse", "HEAD")
        ex = json.loads(raw("POST", "/api/explain/start", {"path": str(d), "a": head, "b": head}, X_LGS_Explain=token)[1])
        step("상세설명 waits for it too", ex.get("need") == "wait" and "AI 예시" in ex["error"], ex)
        post("cancel")
        step("cancel: the CLI is ended, the kept result stays", until(lambda: not alive(pid), 10) and files() and not state()["job"])

        # ChatGPT; without code; the team's rule
        (box / "auth-codex").write_text("in")
        chat("chat/auth")
        chat("chat/connect", provider="codex")
        s = go("ok", case=conf["id"])
        step("ChatGPT makes one too", {x["case"] for x in s["docs"]} == {norm["id"], conf["id"]} and calls()[-1]["provider"] == "codex", s)
        chat("chat/connect", provider="claude")
        go("ok", source=False)
        f = json.JSONDecoder().raw_decode(calls()[-1]["stdin"])[0]["facts"]
        step("without code: events and fields only", f["code"] == [] and not f["situation"]["conditions"] and "in_code" not in json.dumps(f) and f["events"], f)
        opt = d / ".github/langgraph-swagger.yml"
        opt.parent.mkdir()
        opt.write_text("ai_chat: no_source\n")
        go("ok", source=True)
        step("the team says no code: the request cannot change that", json.JSONDecoder().raw_decode(calls()[-1]["stdin"])[0]["facts"]["code"] == [])
        opt.write_text("ai_chat: deny\n")
        n = len(calls())
        r = post("start", **full)
        step("the team says no AI: refused by the server, nothing sent", r.get("need") == "deny" and len(calls()) == n and state()["policy"] == "deny", r)
        shutil.rmtree(opt.parent)

        # kept per commit and situation: opening costs nothing, a new commit replaces it, delete, the project goes
        n = len(calls())
        [state() for _ in range(3)]
        step("opening again makes no call", len(state()["docs"]) == 2 and len(calls()) == n)
        git(d, "commit", "-q", "--allow-empty", "-m", "two")
        s = go("ok", source=True)
        step("made again on a new commit: the older one of that situation goes", len(s["docs"]) == 2 and git(d, "rev-parse", "HEAD") in {x["key"][:40] for x in s["docs"]}, s["docs"])
        odd = ["../" + doc["key"], "..", "", "*", str(box / "private-note")]
        step("delete takes a result's key, never a path", all(post("delete", key=k).get("error") for k in odd) and (box / "private-note.txt").exists())
        post("delete", key=s["key"])
        step("delete one", {x["case"] for x in state()["docs"]} == {conf["id"]})
        if os.name != "nt":
            step("readable by this account only", {oct(f.stat().st_mode & 0o77) for f in [*files(), home / "sse"]} == {"0o0"})
        n = len(calls())
        mode("slow")
        post("start", **one)
        pid = until(lambda: len(calls()) > n and calls()[-1]["pid"])
        chat("forget")
        step("project removed: the CLI is ended, the results are gone", until(lambda: not alive(pid), 10) and not files())
        open_project()
        n = len(calls())
        post("start", **full)
        pid = until(lambda: len(calls()) > n and calls()[-1]["pid"])
        threading.Thread(target=lambda: raw("POST", "/api/quit", {}), daemon=True).start()
        step("app closed: the CLI is ended with it", until(lambda: not alive(pid), 15) and until(lambda: app.poll() is not None, 15))
    finally:
        app.kill()
    print(f"{len(FAILS)} failed" if FAILS else "all passed")
    return 1 if FAILS else 0


def _up(raw) -> bool:
    try:
        raw("GET", "/api/ping")
        return True
    except OSError:
        return False


if __name__ == "__main__":
    if sys.argv[1] == "cli":
        base.form = form
        raise SystemExit(base.cli(sys.argv[2], sys.argv[3:]))
    if sys.argv[1] == "make":
        print(make(Path(sys.argv[2]).resolve()))
    elif sys.argv[1] == "screen":
        raise SystemExit(main(bool(sys.argv.pop(1))))
    else:
        raise SystemExit(real(Path(sys.argv[2]).resolve()) if sys.argv[1] == "real" else main())
