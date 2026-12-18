"""Main supervisor graph."""

from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import ToolNode
from langgraph.types import Command, interrupt

from travel_agent.cache import remember_turn
from travel_agent.classifier import FOLLOWUP_CRITERIA, choose
from travel_agent.helpers import build_updates, redact, rewrite_with_llm
from travel_agent.llm import llm
from travel_agent.prompts import ROUTER_PROMPT, build_answer_prompt
from travel_agent.state import MainState
from travel_agent.sub_agents import get_agent_tools, get_executor
from travel_agent.tools import MASTER_TOOLS


# --- a real subgraph used directly as a node (pattern: compiled graph as node)
def _classify(state: MainState) -> dict:
    blocked = "attack" in state.user_query
    return {"route": "blocked" if blocked else None}


_guard_builder = StateGraph(MainState)
_guard_builder.add_node("classify", _classify)
_guard_builder.add_edge(START, "classify")
guardrail_graph = _guard_builder.compile()


async def rewrite_node(state: MainState) -> dict:
    """Rewrite follow-ups into standalone questions."""
    if not state.messages or choose(state.user_query, FOLLOWUP_CRITERIA) == "standalone":
        return {"rewritten_query": state.user_query}
    return {"rewritten_query": await rewrite_with_llm(state)}


async def supervisor_node(state: MainState) -> dict:
    """Pick a specialist via tool calling."""
    model = llm.bind_tools(get_agent_tools() + MASTER_TOOLS)
    query = state.rewritten_query or state.user_query
    response = await model.ainvoke([SystemMessage(ROUTER_PROMPT), HumanMessage(query)])
    calls = getattr(response, "tool_calls", []) or []
    if not calls:
        return {"final_answer": response.content, "messages": [response]}
    name = calls[0]["name"]
    if name == "ask_user":
        return {"route": "ask", "messages": [response]}
    return {"route": "agent", "selected_agent": name, "messages": [response]}


def route_after_supervisor(state: MainState) -> str:
    """Branch after the supervisor."""
    if state.route == "blocked" or state.final_answer:
        return END
    if state.route == "ask":
        return "clarify"
    elif state.selected_agent:
        return "dispatch"
    return "finalize"


async def dispatch_node(state: MainState) -> dict:
    """Run the selected sub-agent (pattern: registry dispatch)."""
    executor = get_executor(state.selected_agent)
    result = await executor({"query": state.rewritten_query}, state)
    return build_updates(state, result["answer"])


def clarify_node(state: MainState) -> Command:
    """Human-in-the-loop (pattern: interrupt + Command goto)."""
    answer = interrupt({"question": "Which trip do you mean?"})
    return Command(goto="supervisor", update={"clarification": answer, "route": None})


async def finalize_node(state: MainState) -> dict:
    """Compose the answer (pattern: in-place state mutation)."""
    state.audit_log.append("finalized")
    state.dialogue["done"] = True
    prompt = build_answer_prompt(state.user_query, redact(state.agent_answer or ""))
    text = await llm.ainvoke_text([HumanMessage(prompt)])
    remember_turn(state.thread_id, text)
    return {"final_answer": text, "messages": [AIMessage(text)]}


def create_graph(checkpointer: Any = None) -> Any:
    """Build the main graph."""
    workflow = StateGraph(MainState)
    workflow.add_node("guardrail", guardrail_graph)
    workflow.add_node("rewrite", rewrite_node)
    workflow.add_node("supervisor", supervisor_node)
    workflow.add_node("dispatch", dispatch_node)
    workflow.add_node("clarify", clarify_node)
    workflow.add_node("master_tools", ToolNode(MASTER_TOOLS))
    workflow.add_node("finalize", finalize_node)
    workflow.add_edge(START, "guardrail")
    workflow.add_edge("guardrail", "rewrite")
    workflow.add_edge("rewrite", "supervisor")
    workflow.add_conditional_edges(
        "supervisor",
        route_after_supervisor,
        {"clarify": "clarify", "dispatch": "dispatch", "finalize": "finalize", END: END},
    )
    workflow.add_edge("dispatch", "finalize")
    workflow.add_edge("master_tools", "supervisor")
    workflow.add_edge("finalize", END)
    return workflow.compile(checkpointer=checkpointer)
