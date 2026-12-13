from __future__ import annotations

import re

from langchain_core.messages import HumanMessage, SystemMessage

from app.schemas import HiringRequest
from app.services.llm import fast_mode, invoke_structured
from app.services.normalize import clean_location


SYSTEM = """You extract a hiring market request into structured fields.
Be faithful to the user's text. Do not invent details.
If seniority/work mode/currency/country code is not stated, leave null.
country_code should be an Adzuna country code like us, gb, in, au, ca, de, fr, nl, nz, sg, za, br when inferable; otherwise null.
"""


def _heuristic_parse(raw: str) -> HiringRequest:
    """Deterministic parser (LLM fallback AND fast-mode primary path).

    Survives BOTH formats: "Role, City (intern, Remote)" (legacy UI) and
    "Role, City, intern, Remote" (current UI). Regression history: the old
    comma-split turned location into "Hyderabad (intern" -> SerpApi 400.
    """
    paren = re.search(r"\(([^)]*)\)", raw)
    paren_details = [d.strip() for d in (paren.group(1).split(",") if paren else []) if d.strip()]
    base = re.sub(r"\([^)]*\)", "", raw).split("(", 1)[0].strip().strip(",")
    parts = [p.strip() for p in base.split(",") if p.strip()]
    role = parts[0] if parts else raw
    location = clean_location(parts[1]) if len(parts) > 1 else ""
    seniority = work_mode = currency = None
    for extra in paren_details + parts[2:]:
        el = extra.lower().strip()
        if any(w in el for w in ["intern", "junior", "senior", "lead", "principal", "fresher", "entry"]) and not seniority:
            seniority = extra.strip().title()
        elif any(w in el for w in ["remote", "hybrid", "on-site", "onsite", "on site", "wfh"]) and not work_mode:
            work_mode = extra.strip().title()
        else:
            m = re.search(r"\b(usd|inr|gbp|eur|aud|cad|nzd|sgd)\b", el)
            if m and not currency:
                currency = m.group(1).upper()
    return HiringRequest(role=role.strip(), location=location, seniority=seniority,
                         work_mode=work_mode, currency=currency, raw_text=raw)


def intake_node(state: dict, store=None) -> dict:
    raw = (state.get("raw_request") or "").strip()
    preset = state.get("request") or {}
    if not raw:
        raw = preset.get("raw_text") or f"{preset.get('role','')} {preset.get('location','')}".strip()

    parsed: HiringRequest | None = None
    if preset.get("role") and preset.get("location"):
        # Structured fields supplied directly by the UI: no LLM parse needed
        # (saves a measured 30s+ call on the configured free model).
        parsed = HiringRequest(
            role=str(preset["role"]).strip(), location=clean_location(str(preset["location"])),
            seniority=preset.get("seniority") or None, work_mode=preset.get("work_mode") or None,
            currency=preset.get("currency") or None, country_code=preset.get("country_code") or None,
            raw_text=raw or preset.get("raw_text", ""),
        )
    elif fast_mode():
        candidate = _heuristic_parse(raw)
        if candidate.role and candidate.location:
            parsed = candidate
        else:
            try:
                parsed = invoke_structured(
                    HiringRequest,
                    [SystemMessage(content=SYSTEM), HumanMessage(content=f"Hiring request: {raw}")],
                    temperature=0,
                )
                if not parsed.raw_text:
                    parsed.raw_text = raw
            except Exception:
                parsed = candidate
    else:
        try:
            parsed = invoke_structured(
                HiringRequest,
                [SystemMessage(content=SYSTEM), HumanMessage(content=f"Hiring request: {raw}")],
                temperature=0,
            )
            if not parsed.raw_text:
                parsed.raw_text = raw
        except Exception:
            parsed = _heuristic_parse(raw)

    notes = list(state.get("run_notes") or [])
    notes.append(f"Request intake: role='{parsed.role}', location='{parsed.location}'.")

    # Long-term memory (LangGraph Store): apply remembered preferences to
    # fields the user didn't specify this run, then remember any new ones.
    from app.services.memory import apply_preferences, get_preferences, save_preferences

    req_dict = parsed.model_dump()
    applied = apply_preferences(req_dict, get_preferences(store))
    if applied:
        notes.append(f"Remembered preference applied: {', '.join(f'{k}={req_dict[k]}' for k in applied)}.")
    before = get_preferences(store)
    merged = save_preferences(store, {k: req_dict.get(k) for k in ("currency", "work_mode", "country_code")})
    newly = [k for k in ("currency", "work_mode", "country_code") if req_dict.get(k) and before.get(k) != merged.get(k)]
    if newly:
        notes.append(f"Preference remembered for next runs: {', '.join(f'{k}={merged[k]}' for k in newly)}.")
    parsed = HiringRequest(**req_dict)
    return {
        "request": parsed.model_dump(),
        "run_notes": notes,
        "status": "running",
    }
