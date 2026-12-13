from __future__ import annotations

"""Labelled demo postings used only when SerpApi/Adzuna return no live postings.

This keeps the agent demoable offline. Every demo posting carries
``source="demo-fixture"`` and the fetch node records a run note saying
demo data was used, so a brief built from it is never mistaken for live
evidence. With real credentials set, real API data is used.
"""

import os
from typing import Any

COMPANIES_IN = ["Flipkart", "Swiggy", "Zomato", "Freshworks", "CRED", "Razorpay", "Meesho", "PhonePe"]
COMPANIES_US = ["Shopify", "Stripe", "HubSpot", "Datadog", "Snowflake", "Airbnb", "DoorDash", "Notion"]


def demo_enabled() -> bool:
    return os.getenv("USE_DEMO_DATA", "true").strip().lower() not in {"false", "0", "no"}


def _posting(i: int, title: str, company: str, location: str, salary: int, skills: str, days_ago: int) -> dict[str, Any]:
    month = 12 if days_ago < 31 else 11
    day = max(1, 28 - days_ago % 28)
    return {
        "source_id": f"demo-{title}-{i}",
        "title": title,
        "company": company,
        "location": location,
        "created": f"2026-{month:02d}-{day:02d}T09:00:00Z",
        "description": f"We are hiring a {title} in {location}. You will work with {skills}. "
        "Strong communication and stakeholder management skills are a plus. Agile environment.",
        "salary_min": int(salary * 0.85),
        "salary_max": int(salary * 1.15),
        "salary_currency": "INR" if "Bangalore" in location or "Bengaluru" in location else "USD",
        "salary_period": "year",
        "redirect_url": "https://example.com/demo-posting",
        "category": "demo",
        "contract_type": "full_time",
        "country": "in" if "Bangalore" in location or "Bengaluru" in location else "us",
        "source": "demo-fixture",
        "raw": {"id": f"demo-{i}"},
    }


def demo_postings_for(plan: dict) -> list[dict[str, Any]]:
    """Demo postings must match the requested role — never borrow another
    role's titles/skills (that produced nonsense briefs in testing)."""
    location = plan.get("location_query") or ""
    role = (plan.get("role_canonical") or "role").strip()
    role_l = role.lower()
    loc_l = location.lower()
    out: list[dict[str, Any]] = []

    is_data = any(k in role_l for k in ["data", "analyst", "analytics"])
    is_software = any(k in role_l for k in ["software", "engineer", "developer", "backend", "frontend"])
    is_india = any(x in loc_l for x in ["bangalore", "bengaluru", "india"])

    if is_india and is_data:
        titles = ["Data Analyst", "Data Analyst", "Business Analyst", "Senior Data Analyst"]
        skills = "SQL, Excel, Power BI, Tableau, Python and stakeholder management"
        for i in range(28):
            out.append(_posting(i, titles[i % 4], COMPANIES_IN[i % len(COMPANIES_IN)], "Bangalore", 1200000 + (i % 5) * 200000, skills, i % 40))
        return out

    if not is_india and is_software and any(x in loc_l for x in ["austin", "texas", "dallas", "houston"]):
        titles = ["Software Engineer", "Software Engineer", "Backend Developer", "Senior Software Engineer"]
        skills = "Python, JavaScript, PostgreSQL, AWS, Docker, Kubernetes and Git"
        for i in range(26):
            out.append(_posting(i, titles[i % 4], COMPANIES_US[i % len(COMPANIES_US)], "Austin, Texas", 130000 + (i % 5) * 15000, skills, i % 35))
        return out

    # Generic role-aware fallback: titles are the requested role itself and
    # skills are only generic workplace ones, never another profession's stack.
    if is_india:
        companies, loc = COMPANIES_IN, (location or "Bangalore")
        base_salary, step = 600000, 50000
    else:
        companies, loc = COMPANIES_US, (location or "Demo City")
        base_salary, step = 100000, 10000
    generic_skills = "Excel, SQL, Communication, Stakeholder Management, presentation and reporting"
    if is_data:
        generic_skills = "SQL, Excel, Power BI, Tableau, Python and stakeholder management"
    elif is_software:
        generic_skills = "Python, JavaScript, SQL, Git, communication and Agile"
    for i in range(18):
        out.append(_posting(i, role, companies[i % len(companies)], loc, base_salary + (i % 4) * step, generic_skills, i % 30))
    return out
