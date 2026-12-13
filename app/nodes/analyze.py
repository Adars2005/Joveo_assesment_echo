from __future__ import annotations

"""Batched analysis with LangGraph Send (parallel map-reduce).

Flow: analyze_dispatch (deterministic stats over ALL postings + chunk into
batches of 60) -> Send fan-out to analyze_batch per batch (LLM extraction,
capped at 5 batches for cost/time) -> analyze_merge (barrier, final note).
Deterministic stats never depend on LLM batch results, so a failed batch
degrades qualitative notes only.
"""

import json
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.types import Send

from app.schemas import BatchAnalysis
from app.services.llm import invoke_structured
from app.services.stats import compute_market_stats


SYSTEM = """You analyze a batch of job postings for a talent market brief.
Extract:
- top_skills: skills mentioned (canonical names). Count once per posting. Return top 10-15.
- salary_observations: only if salary is present. Normalize to annual amounts when possible (use min_annual/max_annual/mid_annual).
- top_employers: employer names with counts in this batch.
- notes: any data quality issues (missing salary, mixed seniority, irrelevant postings).
Be factual. Do not invent numbers.
"""

MAX_LLM_BATCHES = 5
BATCH_SIZE = 60


def _chunk(items: list, size: int) -> list[list]:
    return [items[i:i+size] for i in range(0, len(items), size)]


def _slim_posting(p: dict[str, Any]) -> dict[str, Any]:
    return {
        "source_id": p.get("source_id"),
        "title": p.get("title"),
        "company": p.get("company"),
        "location": p.get("location"),
        "created": (p.get("created") or "")[:10],
        "salary_min": p.get("salary_min"),
        "salary_max": p.get("salary_max"),
        "salary_currency": p.get("salary_currency"),
        "salary_period": p.get("salary_period"),
        "description": (p.get("description") or "")[:500],
    }


def analyze_dispatch_node(state: dict) -> dict:
    """Compute deterministic stats once; prepare slim batches for Send fan-out."""
    postings = list(state.get("deduped_postings") or [])
    plan = state.get("search_plan") or {}
    notes = list(state.get("run_notes") or [])

    total_fetched = len(state.get("raw_postings") or postings)
    default_currency = plan.get("currency") or ("INR" if plan.get("country_code") == "in" else "GBP" if plan.get("country_code") == "gb" else "EUR" if plan.get("country_code") in {"de", "fr", "nl", "it"} else "USD")

    stats = compute_market_stats(postings, total_fetched=total_fetched, default_currency=default_currency)
    notes.append(f"Computed deterministic stats: {stats['relevant_postings']} unique postings, {stats['salary_count']} salary observations, {stats['unique_employers']} employers.")

    batches = _chunk(postings, BATCH_SIZE)
    if not postings:
        notes.append("No postings to analyze; stats are empty and the brief will be Low confidence.")
    elif len(postings) > 200:
        notes.append(f"Large posting set ({len(postings)}); split into {len(batches)} batches for parallel analysis via Send.")
    else:
        notes.append(f"Analyzing {len(postings)} postings in {len(batches)} batch(es) (parallel via Send).")
    if len(batches) > MAX_LLM_BATCHES:
        notes.append(f"Only first {MAX_LLM_BATCHES} batches were LLM-analyzed (cost/time cap); deterministic stats cover all {len(postings)} postings.")

    from app.services.llm import fast_mode

    if fast_mode():
        # Fast path: skip LLM batch extraction (measured 30s+/call on the
        # configured free model); deterministic stats above are the evidence.
        notes.append("Fast mode: LLM batch analysis skipped; deterministic stats used.")
        slim_batches = []
    else:
        slim_batches = [[_slim_posting(p) for p in batch] for batch in batches[:MAX_LLM_BATCHES]]
    return {
        "market_stats": stats,
        "analysis_batches": slim_batches,
        "run_notes": notes,
    }


def route_after_dispatch(state: dict):
    """Fan out one Send per batch; with nothing to analyze go straight to merge."""
    batches = state.get("analysis_batches") or []
    if not batches:
        return "analyze_merge"
    req = state.get("request") or {}
    return [
        Send("analyze_batch", {
            "batch_index": idx,
            "batch_postings": batch,
            "request": req,
        })
        for idx, batch in enumerate(batches)
    ]


def analyze_batch_node(state: dict) -> dict:
    """One Send branch: LLM-extract signals for a single batch (failure-isolated)."""
    batch = list(state.get("batch_postings") or [])
    idx = int(state.get("batch_index") or 0)
    req = state.get("request") or {}
    payload = {
        "role": req.get("role"),
        "location": req.get("location"),
        "batch_index": idx,
        "batch_size": len(batch),
        "postings": batch,
    }
    try:
        analysis: BatchAnalysis = invoke_structured(
            BatchAnalysis,
            [SystemMessage(content=SYSTEM), HumanMessage(content=json.dumps(payload, ensure_ascii=False))],
            temperature=0,
        )
        analysis.batch_index = idx
        analysis.postings_analyzed = len(batch)
        result = analysis.model_dump()
    except Exception as e:  # noqa: BLE001
        result = {
            "batch_index": idx,
            "postings_analyzed": len(batch),
            "relevant_postings": len(batch),
            "top_skills": [],
            "salary_observations": [],
            "top_employers": [],
            "seniority_signals": [],
            "work_mode_signals": [],
            "notes": [f"Batch analysis failed: {e.__class__.__name__}"],
        }
    # Append-reducer on batch_analyses merges parallel branch outputs.
    return {"batch_analyses": [result]}


def analyze_merge_node(state: dict) -> dict:
    """Barrier after all Send branches complete."""
    batches = state.get("analysis_batches") or []
    if not batches:
        return {}
    done = len(state.get("batch_analyses") or [])
    failed = sum(1 for b in (state.get("batch_analyses") or []) if any("failed" in str(n) for n in (b.get("notes") or [])))
    notes = list(state.get("run_notes") or [])
    notes.append(f"Parallel batch analysis complete: {done} batch(es) merged via Send" + (f" ({failed} failed, deterministic stats unaffected)" if failed else "") + ".")
    # NOTE: do not return batch_analyses here — the append reducer would
    # duplicate branch results. Branches append in completion order.
    return {"run_notes": notes}
