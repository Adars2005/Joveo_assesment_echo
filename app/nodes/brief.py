from __future__ import annotations

import json
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from app.schemas import MarketBrief, HiringRequest
from app.services.llm import invoke_structured
from app.services.render import confidence_for, fmt_money, render_markdown


SYSTEM = """You write a Talent Market Brief for a hiring manager/CSM.
You MUST be grounded in the provided computed stats and evidence. Do not invent numbers.
Output must match the MarketBrief schema.

Rules:
- Summary: 2-3 sentences, specific to role+location.
- Insights: 3-5 insights. Each must include confidence (High/Medium/Low) and evidence_count (integer) and evidence_basis.
  Use the provided evidence counts. Confidence rules:
    High: >=50 postings supporting signal AND consistent pattern (or salary disclosure >=50% for comp).
    Medium: 15-49 postings OR mixed/partial signal (salary disclosure 20-49%).
    Low: <15 postings OR very sparse disclosure (<20%) or conflicting signals.
- Recommendations: suggest a concrete job title, salary band (use computed range; if missing say "insufficient data" and explain), and top 5-8 skills to lead JD with.
- Hiring outlook: exactly one of Favourable / Competitive / Hard to fill, with a one-line reason grounded in stats.
- Run notes: include key assumptions, clarifications, data limits, broaden attempts, and any API issues.
"""


def _build_ground_truth(state: dict) -> dict[str, Any]:
    req = state.get("request") or {}
    plan = state.get("search_plan") or {}
    stats = state.get("market_stats") or {}
    return {
        "request": req,
        "search_plan": {k: plan.get(k) for k in ["role_canonical","title_variants","location_query","country_code","max_days_old","target_postings"]},
        "stats": stats,
        "clarification_questions": state.get("clarification_questions") or [],
        "clarification_answers": state.get("clarification_answers") or {},
        "broaden_history": state.get("broaden_history") or [],
        "fetch_errors": (state.get("fetch_errors") or [])[-5:],
        "notes_so_far": (state.get("run_notes") or [])[-12:],
    }


def _post_process(brief: MarketBrief, stats: dict[str, Any], state: dict) -> MarketBrief:
    # Ensure evidence counts/confidence are sane and grounded
    relevant = int(stats.get("relevant_postings") or 0)
    sal_count = int(stats.get("salary_count") or 0)
    disclosure = float(stats.get("salary_disclosure_rate") or 0.0)

    fixed_insights = []
    for ins in brief.insights:
        text_l = ins.text.lower()
        if any(k in text_l for k in ["salary", "compensation", "pay", "band"]):
            ev = sal_count if sal_count > 0 else relevant
            conf = confidence_for(ev, disclosure_rate=disclosure, kind="compensation")
            ins.evidence_count = ev
            ins.confidence = conf
            if not ins.evidence_basis:
                ins.evidence_basis = f"{sal_count} postings with salary out of {relevant} relevant postings (disclosure {round(disclosure*100,1)}%)."
        elif any(k in text_l for k in ["skill", "stack", "technology", "tool"]):
            ev = relevant
            ins.evidence_count = ev
            ins.confidence = confidence_for(ev)
            if not ins.evidence_basis:
                top = [s['skill'] for s in (stats.get('top_skills') or [])[:5]]
                ins.evidence_basis = f"Skill frequency counted once per posting across {relevant} postings. Top: {', '.join(top)}."
        else:
            ev = ins.evidence_count or relevant
            # clamp to realistic
            if ev > relevant and relevant > 0:
                ev = relevant
            ins.evidence_count = ev
            if ins.confidence not in ("High","Medium","Low"):
                ins.confidence = confidence_for(ev)
            if not ins.evidence_basis:
                ins.evidence_basis = f"Based on {ev} relevant postings from Adzuna."
        fixed_insights.append(ins)
    brief.insights = fixed_insights

    # Ensure run notes include key facts
    rn = list(brief.run_notes or [])
    req = state.get("request") or {}
    plan = state.get("search_plan") or {}
    must = [
        f"Role/location analyzed: {req.get('role')} / {req.get('location')} ({plan.get('country_code','')}).",
        f"Postings analyzed: {relevant} unique relevant postings (from {stats.get('total_fetched', relevant)} fetched).",
        f"Salary disclosure: {sal_count} postings with salary ({round(disclosure*100,1)}%).",
    ]
    qa = state.get("clarification_answers") or {}
    if qa:
        must.append(f"Clarification Q&A used: {json.dumps(qa, ensure_ascii=False)}")
    else:
        must.append("No clarification needed; request was clear.")
    bh = state.get("broaden_history") or []
    if bh:
        must.append(f"Search broadened: {' | '.join(bh)}")
    if int(state.get("broaden_attempts") or 0) >= 2 and relevant < 15:
        must.append("Reached max broaden attempts (2) with limited results; brief is based on available evidence.")
    errs = state.get("fetch_errors") or []
    if errs:
        must.append(f"Fetch issues (handled): {errs[-1]}")
    # prepend must-have notes not already present
    existing = "\n".join(rn).lower()
    for m in must:
        if m.lower()[:40] not in existing:
            rn.append(m)
    brief.run_notes = rn[:20]
    return brief


def _fallback_brief(state: dict) -> MarketBrief:
    req = state.get("request") or {}
    stats = state.get("market_stats") or {}
    currency = stats.get("salary_currency") or "USD"
    relevant = int(stats.get("relevant_postings") or 0)
    disclosure = float(stats.get("salary_disclosure_rate") or 0.0)
    sal_count = int(stats.get("salary_count") or 0)
    median = stats.get("salary_median")
    p25 = stats.get("salary_p25")
    p75 = stats.get("salary_p75")
    top_skills = [s["skill"] for s in (stats.get("top_skills") or [])[:6]]
    top_employers = [s["skill"] for s in (stats.get("top_employers") or [])[:3]]

    if median:
        band = f"{fmt_money(p25, currency)} - {fmt_money(p75, currency)} annual (median {fmt_money(median, currency)})"
    else:
        band = "Insufficient disclosed salary data to recommend a reliable band"

    demand_conf = confidence_for(relevant)
    comp_conf = confidence_for(sal_count or relevant, disclosure_rate=disclosure, kind="compensation")
    skill_conf = confidence_for(relevant)

    if relevant == 0:
        outlook = "Hard to fill"
        reason = "No relevant postings were found; market evidence is insufficient and the role/location may be too niche or mismatched."
    elif relevant < 15:
        outlook = "Competitive"
        reason = f"Limited sample ({relevant} postings) suggests a thin or specialized market; validate with a broader search."
    elif len(top_employers) >= 5 and relevant >= 30:
        outlook = "Competitive"
        reason = f"{relevant} recent postings across multiple employers show active competition for this profile."
    else:
        outlook = "Favourable"
        reason = f"{relevant} postings indicate available demand with a manageable level of competition."

    return MarketBrief(
        role=req.get("role", "Unknown role"),
        location=req.get("location", "Unknown location"),
        summary=(
            f"Based on {relevant} relevant postings for {req.get('role')} in {req.get('location')}, "
            f"the market shows {'active' if relevant >= 15 else 'limited'} hiring activity. "
            f"Salary disclosure is {round(disclosure*100,1)}% ({sal_count} postings with pay data), "
            f"and top demanded skills include {', '.join(top_skills[:4]) if top_skills else 'insufficient skill evidence'}."
        ),
        insights=[
            {
                "text": f"Demand: {relevant} relevant postings were found, with {stats.get('recent_postings_30d', 0)} posted in the last 30 days across {stats.get('unique_employers', 0)} employers.",
                "confidence": demand_conf,
                "evidence_count": relevant,
                "evidence_basis": f"Counted from deduped fetched postings ({relevant} relevant; see run notes for source)."
            },
            {
                "text": (f"Compensation: median pay is {fmt_money(median, currency)} (P25 {fmt_money(p25, currency)} - P75 {fmt_money(p75, currency)}) based on disclosed salaries." if median else "Compensation: insufficient disclosed salary data to compute a reliable range."),
                "confidence": comp_conf,
                "evidence_count": sal_count if sal_count else relevant,
                "evidence_basis": f"{sal_count} postings with salary out of {relevant} (disclosure {round(disclosure*100,1)}%)."
            },
            {
                "text": f"Skills: the most requested skills are {', '.join(top_skills) if top_skills else 'not detectable from the available postings' }.",
                "confidence": skill_conf,
                "evidence_count": relevant,
                "evidence_basis": f"Skills extracted/counted once per posting across {relevant} postings."
            },
        ],
        recommendations={
            "suggested_job_title": req.get("role", "Target role"),
            "salary_band": band,
            "top_skills_to_lead": top_skills[:8],
            "notes": "Use the top skills in the first 5 bullets of the JD and align pay to the P25-P75 band when possible.",
        },
        hiring_outlook={"label": outlook, "reason": reason},
        run_notes=list(state.get("run_notes") or []),
    )


def _invoke_brief_with_budget(ground: dict) -> MarketBrief:
    """One brief LLM attempt. In fast mode, enforce a hard wall-clock budget
    with a worker thread (SDK timeouts proved unreliable: an 8s timeout
    still took 17s measured) — on expiry the caller falls back instantly."""
    import os
    from concurrent.futures import ThreadPoolExecutor
    from concurrent.futures import TimeoutError as FutureTimeout

    from app.services.llm import fast_mode

    messages = [
        SystemMessage(content=SYSTEM),
        HumanMessage(content="Create the MarketBrief from this ground truth evidence:\n" + json.dumps(ground, ensure_ascii=False)),
    ]
    if not fast_mode():
        return invoke_structured(MarketBrief, messages, temperature=0.2)
    try:
        budget = float(os.getenv("FAST_BRIEF_TIMEOUT", "6"))
    except ValueError:
        budget = 6.0
    ex = ThreadPoolExecutor(max_workers=1)
    try:
        fut = ex.submit(invoke_structured, MarketBrief, messages, temperature=0.2)
        return fut.result(timeout=budget)
    except FutureTimeout as e:
        raise TimeoutError(f"fast brief budget {budget}s exceeded") from e
    finally:
        ex.shutdown(wait=False, cancel_futures=True)


def brief_node(state: dict) -> dict:
    ground = _build_ground_truth(state)
    notes = list(state.get("run_notes") or [])
    try:
        brief: MarketBrief = _invoke_brief_with_budget(ground)
    except Exception as e:
        notes.append(f"LLM brief generation failed ({e.__class__.__name__}); used deterministic fallback brief.")
        brief = _fallback_brief({**state, "run_notes": notes})

    brief = _post_process(brief, state.get("market_stats") or {}, {**state, "run_notes": notes})
    brief_dict = brief.model_dump()
    md = render_markdown(brief_dict, state.get("market_stats") or {})
    notes.append("Brief generated (structured JSON + Markdown).")
    return {
        "brief": brief_dict,
        "brief_markdown": md,
        "run_notes": notes,
        "status": "completed",
    }
