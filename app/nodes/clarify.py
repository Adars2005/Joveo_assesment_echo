from __future__ import annotations

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.types import interrupt

from app.schemas import ClarityDecision, HiringRequest
from app.services.llm import fast_mode, invoke_structured


SYSTEM = """You are a hiring-intake assistant. Decide if a hiring market request is clear enough to search job postings.

A request is CLEAR when we can confidently identify:
- the role/job function (e.g. "software engineer" is clear enough; "engineer" alone is ambiguous across disciplines)
- the location scope (a city/metro is clear; a broad region like "Texas" or "Europe" is ambiguous unless the user says statewide/region-wide)

If ambiguous, ask 1-3 targeted clarifying questions. Questions should be specific and practical.
Do NOT ask unnecessary questions. If clear, return an empty questions list.
Also infer country_code when confident (Adzuna codes: us, gb, in, au, ca, de, fr, nl, nz, pl, sg, za, br, mx).
"""


_GENERIC_ROLES = {"engineer", "developer", "analyst", "manager", "consultant", "designer", "scientist"}
_BROAD_LOCATIONS = {"texas", "california", "india", "europe", "us", "usa", "uk", "america", "florida", "washington", "new york state"}


def _heuristic_decision(req: dict, reason_prefix: str) -> ClarityDecision:
    """Deterministic clarity rules (same logic as the old LLM-failure fallback).

    Clear: specific multi-word role + specific location. Ambiguous: missing
    fields, a bare generic role ("engineer"), or a broad-region location.
    """
    role = (req.get("role") or "").strip()
    location = (req.get("location") or "").strip()
    questions: list[str] = []
    role_l = role.lower()
    if not role or role_l in _GENERIC_ROLES or (len(role_l.split()) == 1 and role_l in _GENERIC_ROLES):
        questions.append("Which specific role/function do you mean (e.g., software engineer, civil engineer, data analyst)?")
    if not location or location.lower() in _BROAD_LOCATIONS:
        questions.append(
            f"Which city or metro area in {location or 'that region'} should we focus on (or should we use the whole region)?"
        )
    return ClarityDecision(
        is_clear=len(questions) == 0,
        questions=questions[:3],
        reason=f"{reason_prefix} (role='{role}', location='{location}').",
    )


def clarify_router_node(state: dict) -> dict:
    req = state.get("request") or {}
    raw = req.get("raw_text") or state.get("raw_request") or ""
    # If we already have answers merged and marked clear, skip
    if state.get("is_clear") and state.get("clarification_answers"):
        return {}

    if fast_mode():
        # Fast path: heuristic decides instantly (measured LLM call: ~30s).
        # Grey-zone default is "clear" — the broaden/relevance stages protect
        # quality if the search turns out thin.
        decision = _heuristic_decision(req, "Fast heuristic clarity check")
    else:
        try:
            decision: ClarityDecision = invoke_structured(
                ClarityDecision,
                [
                    SystemMessage(content=SYSTEM),
                    HumanMessage(content=f"Hiring request: {raw}\nParsed so far: {req}"),
                ],
                temperature=0,
            )
        except Exception as e:
            decision = _heuristic_decision(req, f"Fallback clarity check used ({e.__class__.__name__})")

    # Normalize questions
    questions = [q.strip() for q in (decision.questions or []) if q.strip()][:3]
    is_clear = bool(decision.is_clear) and len(questions) == 0
    notes = list(state.get("run_notes") or [])
    notes.append(f"Clarity check: {'clear' if is_clear else 'ambiguous'} ({decision.reason}).")

    # apply inferred fields
    new_req = dict(req)
    if decision.inferred_role and not new_req.get("role"):
        new_req["role"] = decision.inferred_role
    if decision.inferred_location and not new_req.get("location"):
        new_req["location"] = decision.inferred_location
    if decision.inferred_country_code and not new_req.get("country_code"):
        new_req["country_code"] = decision.inferred_country_code
    if decision.inferred_seniority and not new_req.get("seniority"):
        new_req["seniority"] = decision.inferred_seniority
    if decision.inferred_work_mode and not new_req.get("work_mode"):
        new_req["work_mode"] = decision.inferred_work_mode

    return {
        "request": new_req,
        "is_clear": is_clear,
        "clarification_questions": questions,
        "clarify_reason": decision.reason,
        "run_notes": notes,
    }


def clarify_node(state: dict) -> dict:
    """Pause for human input when request is ambiguous, then merge answers."""
    questions = state.get("clarification_questions") or []
    req = state.get("request") or {}
    if not questions:
        return {"is_clear": True}

    # This pauses the graph and resumes when Command(resume=...) is provided.
    payload = {
        "type": "clarification_needed",
        "message": "I need a bit more detail to run an accurate market search.",
        "questions": questions,
        "request_so_far": req,
    }
    answer = interrupt(payload)

    # answer can be dict {question: answer} or {"answers": {...}} or a string
    answers: dict[str, str] = {}
    if isinstance(answer, dict):
        if isinstance(answer.get("answers"), dict):
            answers = {str(k): str(v) for k, v in answer["answers"].items() if str(v).strip()}
        else:
            # maybe direct mapping or {text: ...}
            for k, v in answer.items():
                if k == "text" and isinstance(v, str):
                    # map to first question
                    if questions:
                        answers[questions[0]] = v
                elif isinstance(v, str) and v.strip():
                    answers[str(k)] = v.strip()
    elif isinstance(answer, str) and answer.strip():
        # single blob answer mapped to first question
        answers[questions[0]] = answer.strip()

    # Merge answers into request using LLM for robustness
    merged = dict(req)
    notes = list(state.get("run_notes") or [])
    notes.append(f"Clarifying questions asked: {questions}")
    notes.append(f"User answers received: {answers}")

    merge_prompt = f"""Original hiring request: {req.get('raw_text','')}
Parsed request: {req}
Clarifying questions: {questions}
User answers: {answers}

Return an updated HiringRequest merging the answers. Keep original meaning. Fill country_code when inferable."""
    try:
        updated: HiringRequest = invoke_structured(
            HiringRequest,
            [SystemMessage(content="Merge clarification answers into the hiring request. Be faithful and concrete."), HumanMessage(content=merge_prompt)],
            temperature=0,
        )
        # preserve raw_text
        if not updated.raw_text:
            updated.raw_text = req.get("raw_text", "")
        merged = updated.model_dump()
    except Exception:
        # best-effort manual merge
        blob = " ".join(answers.values()).lower()
        if "software" in blob:
            merged["role"] = "Software Engineer"
            merged["country_code"] = merged.get("country_code") or "us"
        if "civil" in blob:
            merged["role"] = "Civil Engineer"
        if "mechanical" in blob:
            merged["role"] = "Mechanical Engineer"
        if "data" in blob and "engineer" in blob:
            merged["role"] = "Data Engineer"
        # location hints
        for city in ["austin", "dallas", "houston", "san antonio", "bangalore", "bengaluru", "london", "new york"]:
            if city in blob:
                merged["location"] = city.title()
        # if answer gave a full location
        for q, a in answers.items():
            if "city" in q.lower() or "location" in q.lower() or "where" in q.lower():
                merged["location"] = a.strip()
            if "role" in q.lower() or "which" in q.lower() and "engineer" in q.lower():
                # only override if answer looks like a role
                if len(a.strip().split()) <= 6:
                    merged["role"] = a.strip()

    return {
        "request": merged,
        "clarification_answers": answers,
        "is_clear": True,
        "run_notes": notes,
        "status": "running",
    }
