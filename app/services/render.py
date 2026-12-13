from __future__ import annotations

import json
from typing import Any


def fmt_money(v: float | None, currency: str = "USD") -> str:
    if v is None:
        return "N/A"
    symbol = {"USD": "$", "INR": "₹", "GBP": "£", "EUR": "€", "AUD": "A$", "CAD": "C$"}.get(currency.upper(), currency.upper() + " ")
    # no decimals for large annual salaries
    if abs(v) >= 1000:
        return f"{symbol}{v:,.0f}"
    return f"{symbol}{v:,.2f}"


def confidence_for(evidence_count: int, disclosure_rate: float | None = None, kind: str = "general") -> str:
    # Deterministic thresholds (documented in write-up/plan)
    if kind == "compensation":
        rate = disclosure_rate or 0.0
        if evidence_count >= 50 and rate >= 0.5:
            return "High"
        if evidence_count >= 15 and rate >= 0.2:
            return "Medium"
        return "Low"
    # demand/skills/general
    if evidence_count >= 50:
        return "High"
    if evidence_count >= 15:
        return "Medium"
    return "Low"


def render_markdown(brief: dict[str, Any], stats: dict[str, Any] | None = None) -> str:
    stats = stats or {}
    currency = stats.get("salary_currency", "USD")
    lines = []
    lines.append(f"# Talent Market Brief: {brief.get('role','')} — {brief.get('location','')}")
    lines.append("")
    lines.append("## Summary")
    lines.append(brief.get("summary", "").strip())
    lines.append("")

    lines.append("## Market Snapshot")
    lines.append(f"- **Relevant postings analyzed:** {stats.get('relevant_postings', 'N/A')}")
    lines.append(f"- **Unique employers:** {stats.get('unique_employers', 'N/A')}")
    lines.append(f"- **Recent postings (last 30 days):** {stats.get('recent_postings_30d', 'N/A')}")
    lines.append(f"- **Salary disclosure rate:** {round((stats.get('salary_disclosure_rate', 0) or 0) * 100, 1)}%")
    if stats.get("salary_median") is not None:
        lines.append(
            f"- **Compensation (annual, {currency}):** median {fmt_money(stats.get('salary_median'), currency)} "
            f"(P25 {fmt_money(stats.get('salary_p25'), currency)} – P75 {fmt_money(stats.get('salary_p75'), currency)}, "
            f"range {fmt_money(stats.get('salary_min'), currency)} – {fmt_money(stats.get('salary_max'), currency)})"
        )
    else:
        lines.append("- **Compensation:** Not enough disclosed salary data to compute a reliable range.")
    lines.append("")

    lines.append("## Key Insights")
    for i, ins in enumerate(brief.get("insights", []), start=1):
        conf = ins.get("confidence", "Low")
        ev = ins.get("evidence_count", 0)
        basis = ins.get("evidence_basis", "")
        lines.append(f"{i}. **[{conf} | evidence: {ev} postings]** {ins.get('text','')}")
        if basis:
            lines.append(f"   - Evidence basis: {basis}")
    lines.append("")

    rec = brief.get("recommendations", {})
    lines.append("## Recommendations")
    lines.append(f"- **Suggested job title:** {rec.get('suggested_job_title','')}")
    lines.append(f"- **Recommended salary band:** {rec.get('salary_band','')}")
    skills = rec.get("top_skills_to_lead", [])
    if skills:
        lines.append(f"- **Top skills to lead the JD with:** {', '.join(skills)}")
    if rec.get("notes"):
        lines.append(f"- **Notes:** {rec.get('notes')}")
    lines.append("")

    outlook = brief.get("hiring_outlook", {})
    lines.append("## Hiring Outlook")
    lines.append(f"**{outlook.get('label','')}** — {outlook.get('reason','')}")
    lines.append("")

    lines.append("## Run Notes")
    for note in brief.get("run_notes", []):
        lines.append(f"- {note}")
    lines.append("")

    # evidence appendix
    lines.append("## Evidence (Top Employers & Skills)")
    top_emp = stats.get("top_employers", [])[:8]
    top_sk = stats.get("top_skills", [])[:10]
    if top_emp:
        lines.append("**Top hiring employers (by postings in sample):**")
        for e in top_emp:
            lines.append(f"- {e.get('skill')}: {e.get('count')}")
    if top_sk:
        lines.append("")
        lines.append("**Top requested skills (counted once per posting):**")
        for s in top_sk:
            lines.append(f"- {s.get('skill')}: {s.get('count')}")
    lines.append("")
    return "\n".join(lines)


def render_json(brief: dict[str, Any]) -> str:
    return json.dumps(brief, indent=2, ensure_ascii=False)
