from __future__ import annotations

import os
from typing import Any

from langgraph.types import interrupt


def _should_pause(state: dict) -> bool:
    """PLAN_APPROVAL_MODE: always | auto (default) | off.

    auto = pause only when the plan was produced by the deterministic
    fallback (LLM unavailable during planning) — low-confidence plans get a
    human check, LLM plans flow straight through (preserves the clear-run
    "goes straight through" sample behaviour).
    """
    mode = os.getenv("PLAN_APPROVAL_MODE", "auto").strip().lower()
    if mode == "off":
        return False
    if mode == "always":
        return True
    plan = state.get("search_plan") or {}
    notes = list(state.get("run_notes") or []) + list(plan.get("notes") or [])
    return any("Fallback plan" in str(n) for n in notes)


def plan_approval_node(state: dict) -> dict:
    """Second HITL pause (recommended item): approve/edit the search plan.

    Pauses via interrupt() only when _should_pause() says so. On resume the
    payload may be {"approve": true}, {"approve": false, "edits": {...}} or
    a full edited plan under "plan". Edits are merged over the current plan;
    title_variants may be given as a comma-separated string.
    """
    if not _should_pause(state):
        return {}

    plan = dict(state.get("search_plan") or {})
    payload = {
        "type": "plan_approval",
        "message": "Please approve or edit the search plan before fetching postings.",
        "plan": plan,
        "request": state.get("request") or {},
    }
    answer = interrupt(payload)

    edits: dict[str, Any] = {}
    if isinstance(answer, dict):
        if isinstance(answer.get("edits"), dict):
            edits = answer["edits"]
        elif isinstance(answer.get("plan"), dict):
            edits = answer["plan"]
    merged = {**plan, **{k: v for k, v in edits.items() if v not in (None, "")}}
    variants = merged.get("title_variants")
    if isinstance(variants, str):
        merged["title_variants"] = [v.strip() for v in variants.split(",") if v.strip()]
    if isinstance(merged.get("max_days_old"), str) and merged["max_days_old"].isdigit():
        merged["max_days_old"] = int(merged["max_days_old"])

    notes = list(state.get("run_notes") or [])
    notes.append(f"Search plan approved by user (edits: {sorted(edits.keys()) if edits else 'none'}).")
    return {"search_plan": merged, "run_notes": notes}
