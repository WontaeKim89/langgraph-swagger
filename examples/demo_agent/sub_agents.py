"""Specialist sub-agents (pattern: hidden sub-graphs behind a registry)."""

from typing import Any

from langchain_core.messages import HumanMessage
from langchain_core.runnables import RunnableLambda
from langchain_core.tools import BaseTool, StructuredTool
from langgraph.graph import END, StateGraph

from demo_agent.llm import llm
from demo_agent.state import SubState
from demo_agent.tools import COVERAGE_TOOLS, QUOTE_TOOLS

_REGISTRY: dict[str, Any] = {}
_TOOL_REGISTRY: dict[str, BaseTool] = {}


def _traced(name: str, executor: Any) -> Any:
    """Wrap an executor in a runnable (pattern: closure -> runnable -> closure)."""

    async def _run(payload: dict[str, Any]) -> Any:
        return await executor(payload["args"], payload["state"])

    runnable = RunnableLambda(_run, name=f"sub_agent:{name}").with_config(run_name=name)

    async def traced(args: dict, state: Any) -> Any:
        return await runnable.ainvoke({"args": args, "state": state})

    return traced


def get_executor(name: str) -> Any:
    """Look up an executor (pattern: dict registry dispatch)."""
    return _REGISTRY.get(name)


def get_agent_tools() -> list[BaseTool]:
    """All sub-agents exposed to the supervisor as tools."""
    return list(_TOOL_REGISTRY.values())


class BaseSubAgent:
    """Template-method sub-agent: subclasses override single nodes."""

    name = "base"
    description = "base"
    tools: list[BaseTool] = []

    def __init__(self) -> None:
        self._graph = None

    def create_graph(self) -> Any:
        workflow = StateGraph(SubState)
        workflow.add_node("plan", self._plan_node)
        workflow.add_node("call_tool", self._call_tool_node)
        workflow.add_node("respond", self._respond_node)
        workflow.set_entry_point("plan")
        workflow.add_edge("plan", "call_tool")
        workflow.add_conditional_edges(
            "call_tool", self._after_tool, {"retry": "call_tool", "done": "respond"}
        )
        workflow.add_edge("respond", END)
        self._graph = workflow.compile()
        return self._graph

    def _after_tool(self, state: SubState) -> str:
        if state.tool_result is None and state.retries < 2:
            return "retry"
        return "done"

    async def _plan_node(self, state: SubState) -> dict:
        planner = llm.bind_tools(self.tools)
        await planner.ainvoke([HumanMessage(state.query)])
        return {"retries": 0}

    async def _call_tool_node(self, state: SubState) -> dict:
        result = await self.tools[0].ainvoke({"product": state.query})
        return {"tool_result": result, "retries": state.retries + 1}

    async def _respond_node(self, state: SubState) -> dict:
        text = await llm.ainvoke_text([HumanMessage(str(state.tool_result))])
        return {"answer": text}

    def create_executor(self) -> Any:
        agent = self

        async def execute(args: dict, parent_state: Any) -> dict:
            result = await agent._graph.ainvoke({"query": args.get("query", "")})
            return {"answer": result["answer"]}

        return execute

    def register(self) -> None:
        self.create_graph()
        _REGISTRY[self.name] = _traced(self.name, self.create_executor())

        async def _placeholder(query: str) -> str:
            return query

        _TOOL_REGISTRY[self.name] = StructuredTool.from_function(
            coroutine=_placeholder, name=self.name, description=self.description
        )


class QuoteAgent(BaseSubAgent):
    """Premium quotes."""

    name = "quote_agent"
    description = "Premium quotes"
    tools = QUOTE_TOOLS


class CoverageAgent(BaseSubAgent):
    """Coverage questions; overrides one node (pattern: subclass override)."""

    name = "coverage_agent"
    description = "Coverage explanations"
    tools = COVERAGE_TOOLS

    async def _respond_node(self, state: SubState) -> dict:
        structured = llm.with_structured_output(dict)
        await structured.ainvoke([HumanMessage(state.query)])
        return {"answer": "coverage", "retries": 0}


quote_agent = QuoteAgent()
quote_agent.register()
coverage_agent = CoverageAgent()
coverage_agent.register()
