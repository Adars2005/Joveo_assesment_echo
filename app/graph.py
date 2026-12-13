from __future__ import annotations

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from app.nodes.analyze import analyze_node
from app.nodes.brief import brief_node
from app.nodes.broaden import broaden_node, sufficiency_router
from app.nodes.clarify import clarify_node, clarify_router_node
from app.nodes.fetch import fetch_node
from app.nodes.intake import intake_node
from app.nodes.plan import plan_node
from app.state import AgentState


def route_after_clarify(state: AgentState) -> str:
    # Decision 1: clarify or skip
    if state.get("is_clear"):
        return "plan"
    return "clarify"


def build_graph():
    builder = StateGraph(AgentState)

    builder.add_node("intake", intake_node)
    builder.add_node("clarify_router", clarify_router_node)
    builder.add_node("clarify", clarify_node)
    builder.add_node("plan", plan_node)
    builder.add_node("fetch", fetch_node)
    builder.add_node("broaden", broaden_node)
    builder.add_node("analyze", analyze_node)
    builder.add_node("write_brief", brief_node)  # not "brief": collides with AgentState.brief key in newer LangGraph

    builder.add_edge(START, "intake")
    builder.add_edge("intake", "clarify_router")
    builder.add_conditional_edges(
        "clarify_router",
        route_after_clarify,
        {"clarify": "clarify", "plan": "plan"},
    )
    # After clarify (interrupt/resume happens inside), proceed to plan
    builder.add_edge("clarify", "plan")
    builder.add_edge("plan", "fetch")

    # Decision 2: enough postings or broaden (max 2)
    builder.add_conditional_edges(
        "fetch",
        sufficiency_router,
        {"broaden": "broaden", "analyze": "analyze"},
    )
    builder.add_edge("broaden", "fetch")
    builder.add_edge("analyze", "write_brief")
    builder.add_edge("write_brief", END)

    memory = MemorySaver()
    return builder.compile(checkpointer=memory)


# Singleton compiled graph for app usage
GRAPH = build_graph()
