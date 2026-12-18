"""Make the demo trace files in this folder: run examples/demo_agent with a scripted fake
model and fake HTTP, and write what Langfuse's LangChain callback would have stored, in the
shape of ``GET /api/public/traces/{id}`` (a trace with every observation).

Nothing calls a model or the network. Times come from a virtual clock, so the files are the
same on every run. Run from the repo root:

    uv run python examples/traces/make_traces.py [--release <sha>] [--out examples/traces]
"""

from __future__ import annotations

import argparse
import asyncio
import dataclasses
import datetime as dt
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import RunnableLambda
from pydantic import BaseModel


# --------------------------------------------------------------------------- serializing
def ser(v: Any) -> Any:
    """Roughly what Langfuse's serializer stores for LangChain values."""
    if isinstance(v, BaseMessage):
        out = {"type": v.type, "content": v.content}
        if getattr(v, "tool_calls", None):
            out["tool_calls"] = [
                {"name": c["name"], "args": c["args"], "id": c.get("id")} for c in v.tool_calls
            ]
        if v.id:
            out["id"] = v.id
        return out
    if isinstance(v, BaseModel):
        return ser(v.model_dump())
    if type(v).__name__ == "Command":
        return {
            "update": ser(v.update),
            "goto": ser(v.goto),
            "resume": ser(v.resume),
            "graph": v.graph,
        }
    if type(v).__name__ == "Interrupt":
        return {"value": ser(v.value), "id": getattr(v, "id", None)}
    if dataclasses.is_dataclass(v) and not isinstance(v, type):
        return ser(dataclasses.asdict(v))
    if isinstance(v, dict):
        return {str(k): ser(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [ser(x) for x in v]
    if v is None or isinstance(v, (str, int, float, bool)):
        return v
    return str(v)


def role(m: BaseMessage) -> dict:
    r = {"human": "user", "ai": "assistant", "system": "system", "tool": "tool"}.get(m.type, m.type)
    return {"role": r, "content": m.content}


# --------------------------------------------------------------------------- the exporter
class Clock:
    def __init__(self, start: dt.datetime) -> None:
        self.t = start

    def tick(self, seconds: float) -> None:
        self.t += dt.timedelta(seconds=seconds)

    def iso(self) -> str:
        return (
            self.t.astimezone(dt.timezone.utc)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z")
        )


class Exporter(BaseCallbackHandler):
    """LangChain runs -> Langfuse observations (one trace, parent ids kept, hidden runs dropped)."""

    run_inline = True

    def __init__(self, trace_id: str, clock: Clock) -> None:
        self.trace_id, self.clock = trace_id, clock
        self.obs: dict[Any, dict] = {}
        self.order: list[dict] = []
        self.skip: dict[Any, Any] = {}  # hidden run -> its visible parent
        self.stack: list[dict] = []
        self.n = 0

    def _id(self) -> str:
        self.n += 1
        return hashlib.sha1(f"{self.trace_id}:{self.n}".encode()).hexdigest()[:16]

    def _parent(self, parent_run_id):
        while parent_run_id in self.skip:
            parent_run_id = self.skip[parent_run_id]
        return self.obs.get(parent_run_id)

    def _start(self, run_id, parent_run_id, name, typ, inp, metadata, tags, **extra) -> None:
        if "langsmith:hidden" in (tags or []):
            self.skip[run_id] = parent_run_id
            return
        p = self._parent(parent_run_id)
        meta = {
            k: v
            for k, v in (metadata or {}).items()
            if not k.startswith("__") and k != "checkpoint_ns"
        }
        o = {
            "id": self._id(),
            "traceId": self.trace_id,
            "type": typ,
            "name": name,
            "startTime": self.clock.iso(),
            "endTime": None,
            "parentObservationId": p["id"] if p else None,
            "input": inp,
            "output": None,
            "metadata": ser(meta),
            "level": "DEFAULT",
            "statusMessage": None,
            **extra,
        }
        self.obs[run_id] = o
        self.order.append(o)
        self.stack.append(o)
        self.clock.tick(0.004)

    def _end(self, run_id, output, level=None, status=None, cost=0.006) -> None:
        o = self.obs.get(run_id)
        if not o:
            return
        self.clock.tick(cost)
        o["endTime"], o["output"] = self.clock.iso(), output
        if level:
            o["level"], o["statusMessage"] = level, status
        if o in self.stack:
            self.stack.remove(o)

    # chains: the graph, each node, routing functions
    def on_chain_start(
        self, serialized, inputs, *, run_id, parent_run_id=None, tags=None, metadata=None, **kw
    ):
        name = kw.get("name") or (serialized or {}).get("name") or "chain"
        self._start(run_id, parent_run_id, name, "SPAN", ser(inputs), metadata, tags)

    def on_chain_end(self, outputs, *, run_id, **kw):
        self._end(run_id, ser(outputs))

    def on_chain_error(self, error, *, run_id, **kw):
        kind = type(error).__name__
        if kind == "GraphInterrupt":  # paused for the user: Langfuse keeps the interrupt value
            self._end(
                run_id,
                {"__interrupt__": ser(list(error.args[0]) if error.args else [])},
                "DEFAULT",
                "GraphInterrupt",
            )
        else:
            self._end(run_id, None, "ERROR", f"{kind}: {error}")

    # chat models
    def on_chat_model_start(
        self, serialized, messages, *, run_id, parent_run_id=None, tags=None, metadata=None, **kw
    ):
        params = kw.get("invocation_params") or {}
        self._start(
            run_id,
            parent_run_id,
            kw.get("name") or "ChatOpenAI",
            "GENERATION",
            [role(m) for m in messages[0]],
            metadata,
            tags,
            model=params.get("model") or "gpt-4.1",
            modelParameters={"temperature": 0},
        )

    def on_llm_end(self, response, *, run_id, **kw):
        msg = response.generations[0][0].message
        u = msg.usage_metadata or {}
        o = self.obs.get(run_id)
        if o:
            o["usage"] = {
                "input": u.get("input_tokens", 0),
                "output": u.get("output_tokens", 0),
                "total": u.get("total_tokens", 0),
                "unit": "TOKENS",
            }
            o["usageDetails"] = {
                "input": u.get("input_tokens", 0),
                "output": u.get("output_tokens", 0),
                "total": u.get("total_tokens", 0),
            }
            o["model"] = msg.response_metadata.get("model_name", o.get("model"))
        out = {"role": "assistant", "content": msg.content}
        if msg.tool_calls:
            out["tool_calls"] = [
                {"name": c["name"], "args": c["args"], "id": c["id"]} for c in msg.tool_calls
            ]
        self._end(run_id, out, cost=msg.response_metadata.get("latency", 0.7))

    # tools
    def on_tool_start(
        self,
        serialized,
        input_str,
        *,
        run_id,
        parent_run_id=None,
        tags=None,
        metadata=None,
        inputs=None,
        **kw,
    ):
        self._start(
            run_id,
            parent_run_id,
            kw.get("name") or (serialized or {}).get("name") or "tool",
            "TOOL",
            ser(inputs) if inputs else input_str,
            metadata,
            tags,
        )

    def on_tool_end(self, output, *, run_id, **kw):
        self._end(run_id, ser(output), cost=0.05)

    # an HTTP call made inside the current run (what an httpx instrumentation would add)
    def http(self, method: str, url: str, body: Any, result: Any, latency: float) -> None:
        p = self.stack[-1] if self.stack else None
        self.order.append(
            {
                "id": self._id(),
                "traceId": self.trace_id,
                "type": "SPAN",
                "name": f"{method} {httpx.URL(url).path}",
                "startTime": self.clock.iso(),
                "endTime": None,
                "parentObservationId": p["id"] if p else None,
                "input": body,
                "output": result,
                "level": "DEFAULT",
                "statusMessage": None,
                "metadata": {
                    **(p or {}).get("metadata", {}),
                    "http.method": method,
                    "http.url": url,
                    "http.status_code": 200,
                },
            }
        )
        self.clock.tick(latency)
        self.order[-1]["endTime"] = self.clock.iso()


# --------------------------------------------------------------------------- fakes
class Scripted(BaseChatModel):
    """Answers from a list, in order. bind_tools/with_structured_output keep the same list."""

    replies: list = []
    model: str = "gpt-4.1"

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def _identifying_params(self) -> dict:
        return {"model": self.model}

    def _get_invocation_params(self, stop=None, **kw) -> dict:
        return {"model": self.model, "_type": "scripted"}

    def _generate(self, messages, stop=None, run_manager=None, **kw) -> ChatResult:
        r = self.replies.pop(0)
        msg = AIMessage(
            content=r.get("content", ""),
            tool_calls=[
                {"name": n, "args": a, "id": f"call_{i}{n[:3]}"}
                for i, (n, a) in enumerate(r.get("tools", []))
            ],
            usage_metadata={
                "input_tokens": r["tin"],
                "output_tokens": r["tout"],
                "total_tokens": r["tin"] + r["tout"],
            },
            response_metadata={
                "model_name": r.get("model", self.model),
                "latency": r.get("s", 0.7),
            },
        )
        return ChatResult(generations=[ChatGeneration(message=msg)])

    def bind_tools(self, tools, **kw):
        return self

    def with_structured_output(self, schema, **kw):
        def parse(m: AIMessage):
            data = json.loads(m.content)
            return (
                schema(**data)
                if isinstance(schema, type) and issubclass(schema, BaseModel)
                else data
            )

        return self | RunnableLambda(parse, name="parse_structured")


def fake_http(ex: Exporter, answers: list):
    class R:
        def __init__(self, data):
            self._d = data

        def json(self):
            return self._d

    def post(url, json=None, **kw):
        data, latency = answers.pop(0)
        ex.http("POST", str(url), json, data, latency)
        return R(data)

    return post


# --------------------------------------------------------------------------- scenarios
def tin(n):
    return n


SCENARIOS = {
    # refund with two pauses for the user: which booking (clarify) and confirm inside refund_agent
    "refund-two-bookings": {
        "trace": "7f3a91c24be0d1e8a6b2c9d03e5f7a14",
        "at": "2026-12-13T09:32:01.115+00:00",
        "query": "다음 주 금요일 부산 가는 항공권 환불돼요?",
        "user": "u-3f9c",
        "llm": [
            {
                "content": '{"standalone_query": "다음 주 금요일(12월 18일) 부산행 항공권 예약을 환불할 수 있나요?", "changed": true}',
                "tin": 1204,
                "tout": 36,
                "s": 0.58,
            },
            {
                "tools": [
                    (
                        "ask_user",
                        {
                            "question": "12월 18일 예약이 2건 있습니다. 09:30 출발(KE1101)과 18:00 출발(KE1151) 중 어느 건인가요?"
                        },
                    )
                ],
                "tin": 1688,
                "tout": 52,
                "s": 0.69,
            },
            {
                "tools": [("refund_agent", {"query": "12월 18일 18:00 KE1151 환불 가능 여부"})],
                "tin": 1842,
                "tout": 41,
                "s": 0.74,
            },
            {
                "content": "",
                "tools": [("get_refund_status", {"booking_id": "QXRTBN"})],
                "tin": 612,
                "tout": 28,
                "s": 0.41,
                "model": "gpt-4.1-mini",
            },
            {
                "content": "출발 7일 전이라 환불 수수료 4,000원을 빼고 89,000원이 환불됩니다.",
                "tin": 702,
                "tout": 44,
                "s": 0.88,
                "model": "gpt-4.1-mini",
            },
            {
                "content": "12월 18일 18:00 김포→부산 KE1151 예약은 취소했고, 수수료 4,000원을 뺀 89,000원이 3~5영업일 안에 카드로 환불됩니다.",
                "tin": 1508,
                "tout": 96,
                "s": 0.92,
            },
        ],
        "tool_args": [{"booking_id": "QXRTBN"}],
        "http": [
            (
                {
                    "answers": {
                        "q": {
                            "choice": "followup",
                            "probabilities": {"followup": 0.91, "standalone": 0.09},
                        }
                    }
                },
                0.21,
            ),
            (
                {
                    "booking_id": "QXRTBN",
                    "refundable": True,
                    "fee": 4000,
                    "paid": 93000,
                    "rule": "출발 1일 전까지 수수료 4,000원",
                },
                0.33,
            ),
        ],
        "resumes": [("18:00 출발이요", 18.4), (True, 6.2)],
        "messages": True,
    },
    # hotel search: the tool returns nothing once, call_tool retries (a loop inside the sub-agent)
    "hotel-retry": {
        "trace": "5c0d9e17a2b84f61c3e9d70a8b1f2c45",
        "at": "2026-12-13T18:05:44.502+00:00",
        "query": "부산 해운대 근처 숙소 2박 추천해줘",
        "user": "u-81a2",
        "llm": [
            {
                "tools": [("hotel_agent", {"query": "부산 해운대 2박 숙소 추천"})],
                "tin": 1590,
                "tout": 38,
                "s": 0.66,
            },
            {
                "content": "",
                "tools": [("search_hotels", {"city": "busan", "nights": 2})],
                "tin": 540,
                "tout": 24,
                "s": 0.39,
                "model": "gpt-4.1-mini",
            },
            {
                "content": "해운대 해변 도보 5분 안의 숙소 3곳을 찾았어요.",
                "tin": 820,
                "tout": 61,
                "s": 0.95,
                "model": "gpt-4.1-mini",
            },
            {
                "content": "해운대 근처 2박이면 '오션뷰 호텔'(1박 128,000원)이 해변에서 가장 가깝고, 조용한 곳을 원하면 '달맞이 스테이'를 추천해요.",
                "tin": 1320,
                "tout": 88,
                "s": 0.84,
            },
        ],
        "tool_args": [{"city": "busan", "nights": 2}, {"city": "busan", "nights": 2}],
        "http": [
            (None, 2.1),
            (
                {
                    "city": "busan",
                    "results": [
                        {"name": "오션뷰 호텔", "price": 128000},
                        {"name": "달맞이 스테이", "price": 96000},
                        {"name": "센텀 레지던스", "price": 89000},
                    ],
                },
                0.44,
            ),
        ],
        "resumes": [],
        "messages": False,
    },
    # an older build had a `policy_router` node between rewrite and dispatch: no commit of the map has it
    "baggage-old-router": {
        "trace": "2b81e4d0c7f3a95e1d6b8c2f4a0e9d37",
        "at": "2026-12-09T00:12:45.310+00:00",
        "query": "제주 갈 때 수하물 23kg 넘으면 얼마 더 내요?",
        "user": "u-12d7",
        "variant": "policy_router",
        "llm": [
            {
                "content": "baggage_agent",
                "tin": 702,
                "tout": 22,
                "s": 0.88,
                "model": "gpt-4.1-mini",
            },
            {
                "content": "",
                "tools": [("get_baggage_rules", {"fare_class": "economy"})],
                "tin": 498,
                "tout": 21,
                "s": 0.36,
                "model": "gpt-4.1-mini",
            },
            {
                "content": '{"allowance_kg": 23, "over_fee_per_kg": 10000}',
                "tin": 640,
                "tout": 30,
                "s": 0.52,
                "model": "gpt-4.1-mini",
            },
            {"content": "", "tin": 905, "tout": 3, "s": 0.61},
            {
                "content": "일반석은 23kg까지 무료이고, 넘으면 1kg에 10,000원이 더 붙어요.",
                "tin": 1131,
                "tout": 58,
                "s": 0.71,
            },
        ],
        "tool_args": [{"fare_class": "economy"}],
        "http": [
            ({"fare_class": "economy", "allowance_kg": 23, "over_fee_per_kg": 10000}, 0.31),
        ],
        "resumes": [],
        "messages": False,
    },
}


def variant_graph(checkpointer):
    """The older main graph: a cheap router picked the agent before the supervisor existed."""
    from demo_agent import graph as g
    from demo_agent.llm import llm
    from demo_agent.state import MainState
    from langchain_core.messages import HumanMessage
    from langgraph.graph import END, START, StateGraph

    async def policy_router_node(state: MainState) -> dict:
        name = await llm.ainvoke_text([HumanMessage(state.rewritten_query or state.user_query)])
        return {"selected_agent": name.strip(), "route": "agent"}

    w = StateGraph(MainState)
    w.add_node("guardrail", g.guardrail_graph)
    w.add_node("rewrite", g.rewrite_node)
    w.add_node("policy_router", policy_router_node)
    w.add_node("dispatch", g.dispatch_node)
    w.add_node("supervisor", g.supervisor_node)
    w.add_node("finalize", g.finalize_node)
    w.add_edge(START, "guardrail")
    w.add_edge("guardrail", "rewrite")
    w.add_edge("rewrite", "policy_router")
    w.add_edge("policy_router", "dispatch")
    w.add_edge("dispatch", "supervisor")
    w.add_conditional_edges(
        "supervisor",
        g.route_after_supervisor,
        {"finalize": "finalize", "clarify": "finalize", "dispatch": "finalize", "__end__": END},
    )
    w.add_edge("finalize", END)
    return w.compile(checkpointer=checkpointer)


async def run(key: str, sc: dict, release: str | None) -> dict:
    import demo_agent.backend as backend
    import demo_agent.classifier as classifier
    from demo_agent import graph as g
    from demo_agent import sub_agents
    from demo_agent.llm import llm
    from demo_agent.sub_agents import BaseSubAgent
    from langgraph.checkpoint.memory import MemorySaver
    from langgraph.types import Command

    clock = Clock(dt.datetime.fromisoformat(sc["at"]))
    ex = Exporter(sc["trace"], clock)
    llm._llm = Scripted(replies=[dict(r) for r in sc["llm"]])
    post = fake_http(ex, list(sc["http"]))
    classifier.httpx.post = backend.httpx.post = post
    args = list(sc["tool_args"])

    async def call_tool(
        self, state
    ):  # the demo passes {"query": ...}; real tools take their own args
        result = await self.tools[0].ainvoke(args.pop(0))
        return {"tool_result": result, "retries": state.retries + 1}

    BaseSubAgent._call_tool_node = call_tool
    for agent in (
        sub_agents.fare_agent,
        sub_agents.baggage_agent,
        sub_agents.hotel_agent,
        sub_agents.refund_agent,
    ):
        agent.create_graph()  # compiled at import with the old method
    cp = MemorySaver()
    graph = variant_graph(cp) if sc.get("variant") else g.create_graph(checkpointer=cp)
    cfg = {
        "configurable": {"thread_id": key},
        "callbacks": [ex],
        "run_name": "LangGraph",
        "metadata": {"langfuse_user_id": sc["user"], "langfuse_session_id": f"s-{key}"},
    }
    inp = {"user_query": sc["query"]}
    if sc["messages"]:  # a follow-up: the conversation so far
        inp["messages"] = [
            {"role": "user", "content": "부산 가는 항공권 예약했어요"},
            {"role": "assistant", "content": "12월 18일 예약 2건을 찾았어요."},
        ]
    out = await graph.ainvoke(inp, cfg)
    for answer, wait in sc["resumes"]:
        clock.tick(wait)
        out = await graph.ainvoke(Command(resume=answer), cfg)
    obs = ex.order
    first = min(o["startTime"] for o in obs)
    last = max(o["endTime"] or o["startTime"] for o in obs)
    trace = {
        "id": sc["trace"],
        "projectId": "cm3x8k-demo",
        "name": "LangGraph",
        "timestamp": first,
        "environment": "production",
        "tags": ["travel-assistant"],
        "userId": sc["user"],
        "sessionId": f"s-{key}",
        "release": release,
        "version": None,
        "public": False,
        "bookmarked": False,
        "input": ser(inp),
        "output": ser({k: v for k, v in out.items() if k != "__interrupt__"}),
        "metadata": {"source": "demo_agent", "scenario": key},
        "latency": round(
            (
                dt.datetime.fromisoformat(last.replace("Z", "+00:00"))
                - dt.datetime.fromisoformat(first.replace("Z", "+00:00"))
            ).total_seconds(),
            3,
        ),
        "totalCost": 0,
        "htmlPath": f"/project/cm3x8k-demo/traces/{sc['trace']}",
        "observations": obs,
        "scores": [],
    }
    return trace


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(Path(__file__).parent))
    ap.add_argument(
        "--release",
        action="append",
        default=[],
        metavar="SCENARIO=SHA",
        help="put a commit SHA in a scenario's release (e.g. refund-two-bookings=7b143e6)",
    )
    ap.add_argument("--only", default=None)
    a = ap.parse_args()
    rel = dict(x.split("=", 1) for x in a.release)
    for key, sc in SCENARIOS.items():
        if a.only and key != a.only:
            continue
        t = asyncio.run(run(key, json.loads(json.dumps(sc)), rel.get(key)))
        p = Path(a.out, f"{key}.json")
        p.write_text(json.dumps(t, ensure_ascii=False, indent=1) + "\n", "utf-8")
        print(f"{p}: {len(t['observations'])} observations, {t['latency']}s")


if __name__ == "__main__":
    main()
