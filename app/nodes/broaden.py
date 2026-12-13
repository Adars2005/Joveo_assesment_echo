from __future__ import annotations

from langchain_core.messages import HumanMessage, SystemMessage

from app.schemas import SearchPlan
from app.services.llm import invoke_structured


MIN_POSTINGS = 15
MAX_BROADEN_ATTEMPTS = 2


def sufficiency_router(state: dict) -> str:
    postings = state.get("deduped_postings") or []
    attempts = int(state.get("broaden_attempts") or 0)
    if len(postings) >= MIN_POSTINGS or attempts >= MAX_BROADEN_ATTEMPTS:
        return "analyze"
    return "broaden"


SYSTEM = """You broaden a job search plan because too few postings were found.
Broaden carefully (max changes): 
- add/adjust title variants (more generic or related), 
- broaden location (e.g. city -> metro/state/region) OR widen max_days_old (30->60->90),
- keep country_code the same unless clearly wrong.
Do not make it irrelevant. Return an updated SearchPlan.
"""


def broaden_node(state: dict) -> dict:
    plan = state.get("search_plan") or {}
    attempts = int(state.get("broaden_attempts") or 0) + 1
    postings_count = len(state.get("deduped_postings") or [])
    notes = list(state.get("run_notes") or [])
    notes.append(f"Only {postings_count} postings found; broadening search (attempt {attempts}/{MAX_BROADEN_ATTEMPTS}).")

    prompt = f"""Current plan: {plan}
Postings found so far: {postings_count}
Broaden attempt: {attempts}
Make the search broader to find more relevant postings."""
    try:
        new_plan: SearchPlan = invoke_structured(
            SearchPlan,
            [SystemMessage(content=SYSTEM), HumanMessage(content=prompt)],
            temperature=0,
        )
        updated = new_plan.model_dump()
    except Exception:
        # deterministic broaden
        updated = dict(plan)
        titles = list(updated.get("title_variants") or [])
        role = updated.get("role_canonical") or (titles[0] if titles else "engineer")
        # add generic variants
        extra = [role.replace("Senior ", "").replace("Junior ", "").strip()]
        rl = role.lower()
        if "ai" in rl.split() or "artificial intelligence" in rl or "machine learning" in rl:
            extra += ["Machine Learning Engineer", "Artificial Intelligence Engineer", "AI Developer"]
        elif "engineer" in rl:
            extra += [role.replace("Engineer", "Developer"), role.replace("Engineer", "Engineering")]
        elif "analyst" in rl:
            extra += [role.replace("Analyst", "Analytics"), f"Data {role}".replace("Data Data", "Data")]
        elif "developer" in rl:
            extra += [role.replace("Developer", "Engineer")]
        extra += [f"Junior {role}", f"Senior {role}"] if "junior" not in rl and "senior" not in rl else []
        for t in extra:
            if t and t not in titles:
                titles.append(t)
        updated["title_variants"] = titles[:6]
        updated["max_days_old"] = min(90, int(updated.get("max_days_old") or 30) + 30)
        updated.setdefault("notes", []).append("Deterministic broaden applied.")

    history = list(state.get("broaden_history") or [])
    history.append(f"attempt {attempts}: titles={updated.get('title_variants')}, location={updated.get('location_query')}, max_days_old={updated.get('max_days_old')}")
    return {
        "search_plan": updated,
        "broaden_attempts": attempts,
        "broaden_history": history,
        "run_notes": notes,
    }
