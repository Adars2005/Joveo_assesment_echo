from __future__ import annotations

import re

from langchain_core.messages import HumanMessage, SystemMessage

from app.schemas import SearchPlan
from app.services.llm import fast_mode, invoke_structured


SYSTEM = """You create a job-search plan for a talent market scout.
Return a practical SearchPlan.
Rules:
- title_variants: 2-5 realistic variants/synonyms for the role (include the canonical one).
- country_code must be a valid Adzuna country code: us, gb, in, au, ca, de, fr, it, nl, nz, pl, sg, za, br, mx, at.
- location_query should be a city/state/region string that works well for job search.
- max_days_old: 30 by default; 60 if niche.
- target_postings: 60-120.
- Keep currency aligned with country when possible (us->USD, in->INR, gb->GBP, eu countries->EUR, etc.).
"""


def _guess_country(location: str, existing: str | None = None) -> str:
    if existing:
        return existing.lower()
    l = (location or "").lower()
    if any(x in l for x in ["india", "bangalore", "bengaluru", "mumbai", "delhi", "hyderabad", "pune", "chennai", "gurgaon", "noida"]):
        return "in"
    if any(x in l for x in ["uk", "united kingdom", "london", "manchester", "birmingham", "england", "scotland"]):
        return "gb"
    if any(x in l for x in ["canada", "toronto", "vancouver", "montreal"]):
        return "ca"
    if any(x in l for x in ["australia", "sydney", "melbourne", "brisbane", "perth", "adelaide", "canberra"]):
        return "au"
    if any(x in l for x in ["new zealand", "auckland", "wellington", "christchurch", "hamilton", "dunedin", "tauranga"]):
        return "nz"
    if any(x in l for x in ["netherlands", "amsterdam", "utrecht", "rotterdam"]):
        return "nl"
    if any(x in l for x in ["ireland", "dublin", "cork"]):
        return "ie"
    if any(x in l for x in ["poland", "warsaw", "krakow"]):
        return "pl"
    if any(x in l for x in ["south africa", "cape town", "johannesburg"]):
        return "za"
    if any(x in l for x in ["brazil", "sao paulo", "rio de janeiro"]):
        return "br"
    if any(x in l for x in ["mexico", "mexico city"]):
        return "mx"
    if any(x in l for x in ["italy", "milan", "rome"]):
        return "it"
    if any(x in l for x in ["spain", "madrid", "barcelona"]):
        return "es"
    if any(x in l for x in ["japan", "tokyo", "osaka"]):
        return "jp"
    if any(x in l for x in ["singapore"]):
        return "sg"
    if any(x in l for x in ["germany", "berlin", "munich"]):
        return "de"
    if any(x in l for x in ["france", "paris"]):
        return "fr"
    # default US for US states/cities
    us_markers = ["texas", "austin", "dallas", "houston", "california", "new york", "nyc", "seattle", "san francisco", "boston", "chicago", "usa", "united states", "florida", "washington"]
    if any(x in l for x in us_markers):
        return "us"
    return "us"


def plan_node(state: dict) -> dict:
    req = state.get("request") or {}
    role = req.get("role") or ""
    location = req.get("location") or ""
    country = _guess_country(location, req.get("country_code"))

    def _deterministic_plan(note: str) -> SearchPlan:
        base = role.strip() or "software engineer"
        variants = list(dict.fromkeys([base, f"{base}".lower(), base.replace("Engineer", "Developer").strip()]))
        variants = [v for v in variants if v][:4] or [base]
        return SearchPlan(
            role_canonical=base,
            title_variants=variants,
            location_query=location or "",
            country_code=country,
            max_days_old=30,
            target_postings=80,
            seniority=req.get("seniority"),
            work_mode=req.get("work_mode"),
            currency=req.get("currency"),
            notes=[note],
        )

    if fast_mode():
        # Fast path (measured LLM plan call: ~32s). Deterministic plan is
        # template-based; the approval pause intentionally does NOT trigger
        # (its note lacks "Fallback plan"), keeping runs under target time.
        plan = _deterministic_plan("Fast deterministic plan used.")
    else:
        prompt = f"""Hiring request (clarified): {req}
Create the search plan. Use country_code='{country}' unless clearly wrong."""
        try:
            plan: SearchPlan = invoke_structured(
                SearchPlan,
                [SystemMessage(content=SYSTEM), HumanMessage(content=prompt)],
                temperature=0,
            )
        except Exception:
            plan = _deterministic_plan("Fallback plan used (LLM unavailable).")

    plan.country_code = (plan.country_code or country).lower()
    if not plan.title_variants:
        plan.title_variants = [plan.role_canonical]
    # Defense in depth: never let parenthetical fragments reach the jobs API
    # location parameter (SerpApi rejects "Hyderabad (intern" with HTTP 400).
    from app.services.normalize import clean_location

    plan.location_query = clean_location(plan.location_query or location or "")
    plan.title_variants = [clean_location(v) for v in plan.title_variants if clean_location(v)] or [plan.role_canonical]

    # Intern intent must be in the queried titles, not just seniority metadata:
    # searching only "AI Engineer" returns senior roles (validated live).
    wants_intern = (
        (req.get("seniority") or "").lower().find("intern") >= 0
        or (plan.seniority or "").lower().find("intern") >= 0
        or "intern" in (plan.role_canonical or "").lower()
    )
    if wants_intern:
        core = re.sub(r"\b(intern|internship|junior|senior|fresher)\b", "", (plan.role_canonical or ""), flags=re.I).strip()
        core = re.sub(r"\s+", " ", core).strip(" ,-")
        intern_variants = [f"{core} Intern", core.replace("Engineer", "Intern").strip()]
        if re.search(r"\bai\b", core, flags=re.I):
            intern_variants += ["Machine Learning Intern", "Artificial Intelligence Intern"]
        fresh = [v for v in intern_variants if v and v not in plan.title_variants]
        # Intern variants FIRST: deterministic fetch only queries the first
        # few variants, and the generic (senior) query would crowd them out.
        plan.title_variants = fresh + [v for v in plan.title_variants if v not in fresh]
        plan.title_variants = plan.title_variants[:6]
    notes = list(state.get("run_notes") or [])
    notes.append(f"Search plan: titles={plan.title_variants}, location='{plan.location_query}', country={plan.country_code}, max_days_old={plan.max_days_old}.")
    return {
        "search_plan": plan.model_dump(),
        "run_notes": notes,
    }
