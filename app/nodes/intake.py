from __future__ import annotations

from langchain_core.messages import HumanMessage, SystemMessage

from app.schemas import HiringRequest
from app.services.llm import invoke_structured


SYSTEM = """You extract a hiring market request into structured fields.
Be faithful to the user's text. Do not invent details.
If seniority/work mode/currency/country code is not stated, leave null.
country_code should be an Adzuna country code like us, gb, in, au, ca, de, fr, nl, nz, sg, za, br when inferable; otherwise null.
"""


def intake_node(state: dict) -> dict:
    raw = (state.get("raw_request") or "").strip()
    if not raw:
        # fallback from request dict
        req = state.get("request") or {}
        raw = req.get("raw_text") or f"{req.get('role','')} {req.get('location','')}".strip()

    try:
        parsed: HiringRequest = invoke_structured(
            HiringRequest,
            [SystemMessage(content=SYSTEM), HumanMessage(content=f"Hiring request: {raw}")],
            temperature=0,
        )
        if not parsed.raw_text:
            parsed.raw_text = raw
    except Exception:
        # heuristic fallback
        parts = [p.strip() for p in raw.split(",") if p.strip()]
        role = parts[0] if parts else raw
        location = parts[1] if len(parts) > 1 else ""
        parsed = HiringRequest(role=role, location=location, raw_text=raw)

    notes = list(state.get("run_notes") or [])
    notes.append(f"Request intake: role='{parsed.role}', location='{parsed.location}'.")
    return {
        "request": parsed.model_dump(),
        "run_notes": notes,
        "status": "running",
    }
