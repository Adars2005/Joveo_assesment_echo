from datetime import datetime, timezone

from app.tools.serpapi import normalize_serpapi_job, parse_posted_at, parse_salary


def test_parse_salary_variants():
    s = parse_salary("$120K - $150K a year")
    assert s["salary_currency"] == "USD" and s["salary_period"] == "year"
    assert s["salary_min"] == 120000 and s["salary_max"] == 150000

    s = parse_salary("16.25–18.44 an hour")
    assert s["salary_period"] == "hour" and s["salary_min"] == 16.25

    s = parse_salary("₹8L - ₹12L a year")
    assert s["salary_currency"] == "INR" and s["salary_min"] == 800000

    # Shared suffix: "5-35 LPA" must read as 5 lakh - 35 lakh, not Rs.5.
    s = parse_salary("₹5 - 35 LPA a year")
    assert s["salary_min"] == 500000 and s["salary_max"] == 3500000

    s = parse_salary("$100-150K a year")
    assert s["salary_min"] == 100000 and s["salary_max"] == 150000

    assert parse_salary("")["salary_min"] is None


def test_parse_posted_at():
    now = datetime(2026, 12, 13, tzinfo=timezone.utc)
    assert parse_posted_at("3 days ago", now) == "2026-12-10"
    assert parse_posted_at("1 week ago", now) == "2026-12-06"
    assert parse_posted_at("Just posted", now) == "2026-12-13"
    assert parse_posted_at(None, now) is None


def test_normalize_serpapi_job():
    job = {
        "title": "Data Analyst",
        "company_name": "Acme",
        "location": "Bangalore, India",
        "via": "LinkedIn",
        "job_id": "abc123",
        "description": "SQL role",
        "detected_extensions": {"posted_at": "2 days ago", "salary": "₹10L - ₹14L a year", "schedule_type": "Full-time"},
        "apply_options": [{"title": "LinkedIn", "link": "https://example.com/apply"}],
        "job_highlights": [{"title": "Qualifications", "items": ["Python", "Excel"]}],
    }
    p = normalize_serpapi_job(job, "in")
    assert p["source_id"] == "abc123" and p["company"] == "Acme"
    assert p["salary_min"] == 1000000 and p["salary_currency"] == "INR"
    assert p["redirect_url"] == "https://example.com/apply"
    assert "Python" in p["description"] and p["created"]
