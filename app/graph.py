from __future__ import annotations

import os

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.store.memory import InMemoryStore

from app.nodes.analyze import analyze_batch_node, analyze_dispatch_node, analyze_merge_node, route_after_dispatch
from app.nodes.brief import brief_node
from app.nodes.broaden import broaden_node, sufficiency_router
from app.nodes.clarify import clarify_node, clarify_router_node
from app.nodes.fetch import fetch_node
from app.nodes.intake import intake_node
from app.nodes.plan import plan_node
from app.nodes.plan_approval import plan_approval_node
from app.state import AgentState


def route_after_clarify(state: AgentState) -> str:
    # Decision 1: clarify or skip
    if state.get("is_clear"):
        return "plan"
    return "clarify"


def build_checkpointer():
    """MemorySaver by default (assessment minimum). CHECKPOINTER=sqlite gives
    durable threads across restarts (CHECKPOINT_DB_PATH, default ./checkpoints.db;
    on Vercel use /tmp/... — still per-instance, see README limitations)."""
    if os.getenv("CHECKPOINTER", "memory").strip().lower() == "sqlite":
        try:
            from langgraph.checkpoint.sqlite import SqliteSaver

            path = os.getenv("CHECKPOINT_DB_PATH", "checkpoints.db")
            saver = SqliteSaver.from_conn_string(path)
            saver.setup()
            return saver
        except Exception:
            return MemorySaver()
    return MemorySaver()


def build_graph():
    builder = StateGraph(AgentState)

    builder.add_node("intake", intake_node)
    builder.add_node("clarify_router", clarify_router_node)
    builder.add_node("clarify", clarify_node)
    builder.add_node("plan", plan_node)
    builder.add_node("plan_approval", plan_approval_node)
    builder.add_node("fetch", fetch_node)
    builder.add_node("broaden", broaden_node)
    builder.add_node("analyze_dispatch", analyze_dispatch_node)
    builder.add_node("analyze_batch", analyze_batch_node)
    builder.add_node("analyze_merge", analyze_merge_node)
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
    builder.add_edge("plan", "plan_approval")
    builder.add_edge("plan_approval", "fetch")

    # Decision 2: enough postings or broaden (max 2)
    builder.add_conditional_edges(
        "fetch",
        sufficiency_router,
        {"broaden": "broaden", "analyze": "analyze_dispatch"},
    )
    builder.add_edge("broaden", "fetch")

    # Parallel batch analysis: dispatch fans out via Send to analyze_batch
    # branches; analyze_merge is the fan-in barrier after all branches finish.
    builder.add_conditional_edges(
        "analyze_dispatch",
        route_after_dispatch,
        {"analyze_batch": "analyze_batch", "analyze_merge": "analyze_merge"},
    )
    builder.add_edge("analyze_batch", "analyze_merge")
    builder.add_edge("analyze_merge", "write_brief")
    builder.add_edge("write_brief", END)

    return builder.compile(checkpointer=build_checkpointer(), store=InMemoryStore())


# Singleton compiled graph for app usage
GRAPH = build_graph()
