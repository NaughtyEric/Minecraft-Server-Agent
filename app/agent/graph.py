"""Optional in-process LangGraph orchestration. Nothing is persisted or traced."""

from collections.abc import Callable

from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context

from .runtime import AgentRuntime, TurnState


def build_runner(runtime: AgentRuntime) -> Callable[[TurnState], TurnState]:
    """Compile the conditional model/tool loop once per conversation."""
    graph = StateGraph(TurnState)
    graph.add_node("prepare", runtime.prepare)
    graph.add_node("model", runtime.model)
    graph.add_node("tools", runtime.execute_tools)
    graph.add_edge(START, "prepare")
    graph.add_edge("prepare", "model")
    graph.add_conditional_edges("model", lambda state: bool(state["pending"]), {True: "tools", False: END})
    graph.add_edge("tools", "model")
    compiled = graph.compile()

    def invoke(state: TurnState) -> TurnState:
        try:
            with tracing_context(enabled=False):
                return compiled.invoke(state, config={"recursion_limit": runtime.graph_limit})
        except GraphRecursionError as exc:
            raise RuntimeError("Graph step limit reached") from exc

    return invoke
