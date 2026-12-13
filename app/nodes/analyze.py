from __future__ import annotations

import json
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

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


def analyze_node(state: dict) -> dict:
    postings = list(state.get("deduped_postings") or [])
    plan = state.get("search_plan") or {}
    req = state.get("request") or {}
    notes = list(state.get("run_notes") or [])

    total_fetched = len(state.get("raw_postings") or postings)
    default_currency = plan.get("currency") or ("INR" if plan.get("country_code") == "in" else "GBP" if plan.get("country_code") == "gb" else "EUR" if plan.get("country_code") in {"de","fr","nl","it"} else "USD")

    # Deterministic stats (ground truth)
    stats = compute_market_stats(postings, total_fetched=total_fetched, default_currency=default_currency)
    notes.append(f"Computed deterministic stats: {stats['relevant_postings']} unique postings, {stats['salary_count']} salary observations, {stats['unique_employers']} employers.")

    # LLM batch analysis (required by assignment) - also useful for qualitative notes
    batches = _chunk(postings, 60)
    if not postings:
        notes.append("No postings to analyze; stats are empty and the brief will be Low confidence.")
    elif len(postings) > 200:
        notes.append(f"Large posting set ({len(postings)}); split into {len(batches)} batches for analysis.")
    else:
        notes.append(f"Analyzing {len(postings)} postings in {len(batches)} batch(es).")

    batch_analyses: list[dict[str, Any]] = []
    # limit to 5 batches to control cost/time
    for idx, batch in enumerate(batches[:5]):
        payload = {
            "role": req.get("role"),
            "location": req.get("location"),
            "batch_index": idx,
            "batch_size": len(batch),
            "postings": [_slim_posting(p) for p in batch],
        }
        try:
            analysis: BatchAnalysis = invoke_structured(
                BatchAnalysis,
                [SystemMessage(content=SYSTEM), HumanMessage(content=json.dumps(payload, ensure_ascii=False))],
                temperature=0,
            )
            analysis.batch_index = idx
            analysis.postings_analyzed = len(batch)
            batch_analyses.append(analysis.model_dump())
        except Exception as e:
            batch_analyses.append({
                "batch_index": idx,
                "postings_analyzed": len(batch),
                "relevant_postings": len(batch),
                "top_skills": [],
                "salary_observations": [],
                "top_employers": [],
                "seniority_signals": [],
                "work_mode_signals": [],
                "notes": [f"Batch analysis failed: {e.__class__.__name__}"],
            })
            notes.append(f"Batch {idx} LLM analysis failed ({e.__class__.__name__}); deterministic stats still used.")

    if len(batches) > 5:
        notes.append(f"Only first 5 batches were LLM-analyzed (cost/time cap); deterministic stats cover all {len(postings)} postings.")

    return {
        "batch_analyses": batch_analyses,
        "market_stats": stats,
        "run_notes": notes,
    }
