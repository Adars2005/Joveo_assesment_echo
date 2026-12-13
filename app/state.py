from __future__ import annotations

import operator
from typing import Annotated, Any, TypedDict


class AgentState(TypedDict, total=False):
    """Typed graph state, one field group per pipeline stage.

    Design rule: everything the graph needs to resume after an interrupt
    lives here (never in node-local variables), because MemorySaver only
    persists this dict per thread_id. Dicts (not Pydantic models) are used
    for nested values so LangGraph checkpoints stay trivially serializable;
    values are validated against the Pydantic schemas in schemas.py at the
    node boundaries where they are produced.
    """

    # Input: what the user typed, and the parsed/normalized request.
    raw_request: str  # original free-form text, kept verbatim for traceability
    request: dict[str, Any]  # HiringRequest fields: role, location, seniority, work_mode, currency, country_code

    # HITL clarification: output of the clarify router, filled by the pause.
    clarification_questions: list[str]  # 0-3 questions when ambiguous, empty when clear
    clarification_answers: dict[str, str]  # question -> answer, merged into `request` on resume
    is_clear: bool  # router decision driving the first conditional edge
    clarify_reason: str  # router's one-line justification, kept for run notes/interview

    # Search planning: plan is rewritten by the broaden node (max 2 retries).
    search_plan: dict[str, Any]  # SearchPlan: title_variants, location_query, country_code, max_days_old, target_postings
    broaden_attempts: int  # 0..2, guards the second conditional edge against infinite loops
    broaden_history: list[str]  # human-readable log of each broadening for the brief's run notes

    # Fetched data: accumulates across broaden retries, deduped after each fetch.
    raw_postings: list[dict[str, Any]]  # every posting fetched, before dedupe
    deduped_postings: list[dict[str, Any]]  # unique postings the stats are computed over (evidence base)
    fetch_errors: list[str]  # provider errors, surfaced in run notes instead of crashing

    # Analysis: LLM batch outputs are kept for audit; market_stats is the
    # deterministic ground truth (counts/medians/skill frequencies in Python).
    # batch_analyses uses an append reducer so parallel Send branches merge.
    batch_analyses: Annotated[list[dict[str, Any]], operator.add]  # per-batch BatchAnalysis dicts (60 postings/batch)
    analysis_batches: list[list[dict[str, Any]]]  # slim postings per batch, set by analyze_dispatch for Send fan-out
    batch_index: int  # Send branch payload: which batch this branch owns
    batch_postings: list[dict[str, Any]]  # Send branch payload: slim postings for this batch
    market_stats: dict[str, Any]  # MarketStats: relevant count, employers, salary median/P25/P75, disclosure, top skills

    # Output: the same brief in structured and rendered form.
    brief: dict[str, Any]  # MarketBrief dict (Pydantic-validated in the brief node)
    brief_markdown: str  # rendered Markdown twin of `brief`
    run_notes: list[str]  # append-only audit trail: decisions, assumptions, limitations

    # Meta
    status: str  # running|paused|completed|error, mirrored to the UI/API layer
    thread_id: str  # checkpointer key: pause and resume must use the same thread
