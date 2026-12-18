"""synth_big.py <dest>: a larger synthetic LangGraph project (travel ops agent) for the cross-platform E2E.
Main graph 30 nodes + 3 sub-graphs x 8 nodes, 16 tools (4 never bound), 44 state fields, HTTP in nodes
and tools (some under try/except), one HITL node, one dead route key, two orphan nodes, env reads."""
import sys, textwrap
from pathlib import Path
d = Path(sys.argv[1]); pk = d / "synth_agent"; pk.mkdir(parents=True, exist_ok=True)
(pk / "__init__.py").write_text("")
(pk / "llm.py").write_text((Path(__file__).parent / "llm_tpl.py").read_text())
F = [f"f{i:02d}" for i in range(40)]
(pk / "state.py").write_text("from typing import Annotated, Any\nfrom langchain_core.messages import BaseMessage\nfrom langgraph.graph.message import add_messages\nfrom pydantic import BaseModel, Field\n\n"
  "class OpsState(BaseModel):\n    request: str = ''\n    messages: Annotated[list[BaseMessage], add_messages] = Field(default_factory=list)\n    route: str | None = None\n    approval: str | None = None\n"
  + "".join(f"    {f}: Any = None\n" for f in F) + "\n\nclass LegState(BaseModel):\n    leg: str = ''\n" + "".join(f"    s{i}: Any = None\n" for i in range(8)) + "    result: Any = None\n")
(pk / "config.py").write_text('import os\nAPI_BASE = os.getenv("OPS_API_BASE", "https://ops.example.com")\nAPI_KEY = os.getenv("OPS_API_KEY")\nPRICING_URL = os.environ.get("PRICING_URL")\nMODEL_NAME = os.getenv("OPS_MODEL", "gpt-x")\nTIMEOUT = float(os.getenv("OPS_TIMEOUT", "10"))\n')
(d / ".env.example").write_text("OPS_API_BASE=\nOPS_API_KEY=\n")
tools = []
for i in range(16):
    name = f"tool_{i:02d}"
    if i < 6:
        body = f'    r = httpx.post(f"{{API_BASE}}/api/t{i}", json={{"q": q}}, timeout=TIMEOUT)\n    return r.json()\n'
        if i < 3:
            body = '    try:\n' + textwrap.indent(body, "    ") + '    except httpx.HTTPError:\n        return {"error": "backend"}\n'
    else:
        body = f'    return {{"q": q, "n": {i}}}\n'
    tools.append(f'@tool\ndef {name}(q: str) -> dict:\n    """Ops tool {i}."""\n{body}\n')
(pk / "tools.py").write_text("import httpx\nfrom langchain_core.tools import tool\nfrom synth_agent.config import API_BASE, TIMEOUT\n\n" + "\n".join(tools)
  + "\nBOUND = [" + ", ".join(f"tool_{i:02d}" for i in range(12)) + "]\n")
nodes = []
for i in range(24):
    r, w = F[i], F[i + 1]
    extra = ""
    if i in (2, 9, 15):
        extra = f'    out = await llm.ainvoke([HumanMessage(str(state.{r}))])\n    return {{"{w}": out.content}}\n'
    elif i in (4, 11):
        extra = f'    r = httpx.get(f"{{API_BASE}}/api/n{i}", timeout=TIMEOUT)\n    return {{"{w}": r.json()}}\n'
    elif i in (6,):
        extra = f'    try:\n        r = httpx.get(f"{{API_BASE}}/api/n{i}", timeout=TIMEOUT)\n    except httpx.HTTPError:\n        return {{"{w}": None}}\n    return {{"{w}": r.json()}}\n'
    else:
        extra = f'    return {{"{w}": state.{r}}}\n'
    nodes.append(f"async def n{i:02d}(state: OpsState) -> dict:\n    \"\"\"Step {i}.\"\"\"\n{extra}\n")
subs = []
for s in range(3):
    subs.append(f'''
def _sub{s}_build():
    b = StateGraph(LegState)
''' + "".join(f'''    b.add_node("leg{s}_{k}", _leg({k}))\n''' for k in range(8)) + f'''    b.add_edge(START, "leg{s}_0")\n''' + "".join(f'''    b.add_edge("leg{s}_{k}", "leg{s}_{k+1}")\n''' for k in range(7)) + f'''    b.add_edge("leg{s}_7", END)\n    return b.compile()\n\nsub{s} = _sub{s}_build()\n''')
graph = f'''"""Travel ops agent (synthetic, for Health measurements)."""
import httpx
from langchain_core.messages import HumanMessage
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import ToolNode
from langgraph.types import Command, interrupt
from synth_agent.config import API_BASE, TIMEOUT
from synth_agent.llm import llm
from synth_agent.state import LegState, OpsState
from synth_agent.tools import BOUND


def _leg(k):
    def run(state: LegState) -> dict:
        return {{f"s{{k}}": state.leg}} if k < 7 else {{"result": state.s6}}
    return run

{"".join(subs)}
{"".join(nodes)}
async def planner(state: OpsState) -> dict:
    """Pick tools."""
    out = await llm.bind_tools(BOUND).ainvoke([HumanMessage(state.request)])
    return {{"messages": [out], "route": "a"}}


def pick(state: OpsState) -> str:
    """Route after n05."""
    if state.f05 == "b":
        return "b"
    if state.f05 == "c":
        return "c"
    return "a"


def approve(state: OpsState) -> Command:
    """Human approval."""
    ok = interrupt({{"question": "approve the rebooking?"}})
    return Command(goto="n23", update={{"approval": ok}})


async def orphan_a(state: OpsState) -> dict:
    return {{"f30": 1}}


async def orphan_b(state: OpsState) -> dict:
    return {{"f31": 1}}


def create_graph(checkpointer=None):
    g = StateGraph(OpsState)
    g.add_node("planner", planner)
    g.add_node("tools", ToolNode(BOUND))
''' + "".join(f'    g.add_node("n{i:02d}", n{i:02d})\n' for i in range(24)) + '''    g.add_node("approve", approve)
    g.add_node("rebook_leg", sub0)
    g.add_node("price_leg", sub1)
    g.add_node("notify_leg", sub2)
    g.add_node("orphan_a", orphan_a)
    g.add_node("orphan_b", orphan_b)
    g.add_edge(START, "planner")
    g.add_edge("planner", "tools")
    g.add_edge("tools", "n00")
''' + "".join(f'    g.add_edge("n{i:02d}", "n{i+1:02d}")\n' for i in range(5)) + '''    g.add_conditional_edges("n05", pick, {"a": "n06", "b": "n12", "c": "n18", "manual": "approve"})
''' + "".join(f'    g.add_edge("n{i:02d}", "n{i+1:02d}")\n' for i in list(range(6, 11)) + list(range(12, 17)) + list(range(18, 22))) + '''    g.add_edge("n11", "rebook_leg")
    g.add_edge("rebook_leg", "n22")
    g.add_edge("n17", "price_leg")
    g.add_edge("price_leg", "notify_leg")
    g.add_edge("notify_leg", "n22")
    g.add_edge("n22", "n23")
    g.add_edge("approve", "n23")
    g.add_edge("n23", END)
    return g.compile(checkpointer=checkpointer)
'''
(pk / "graph.py").write_text(graph)
(pk / "api.py").write_text('''from fastapi import APIRouter
from synth_agent.graph import create_graph
from synth_agent.state import OpsState

router = APIRouter()


@router.post("/ops")
async def ops(body: dict) -> dict:
    graph = create_graph()
    out = await graph.ainvoke(OpsState(request=body["text"], f00=body.get("ctx")))
    return {"answer": out.get("f24")}
''')
(d / "langgraph.json").write_text('{"graphs": {"ops": "./synth_agent/graph.py:create_graph"}}')
print("ok")
