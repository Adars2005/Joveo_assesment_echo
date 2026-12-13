from app.services.normalize import canonical_skill, dedupe_postings, filter_relevant_by_title, normalize_salary_to_annual


def test_dedupe_by_source_id():
    postings = [
        {"source_id": "1", "title": "Data Analyst", "company": "A", "location": "Bangalore", "created": "2026-01-01"},
        {"source_id": "1", "title": "Data Analyst (dup)", "company": "A", "location": "Bangalore", "created": "2026-01-01"},
        {"source_id": "2", "title": "Data Analyst", "company": "B", "location": "Bangalore", "created": "2026-01-01"},
    ]
    assert len(dedupe_postings(postings)) == 2


def test_salary_normalization():
    assert normalize_salary_to_annual(100, "hour") == 208000
    assert normalize_salary_to_annual(5000, "month") == 60000
    assert normalize_salary_to_annual(100000, "year") == 100000
    assert normalize_salary_to_annual(None, "year") is None


def test_skill_canonicalization():
    assert canonical_skill("postgres") == "PostgreSQL"
    assert canonical_skill("JS") == "JavaScript"
    assert canonical_skill("amazon web services") == "AWS"


def test_relevance_filter_drops_loose_matches():
    postings = [
        {"title": "Forward Deployed Engineer (GovTech)"},
        {"title": "Software Engineer, Backend"},
        {"title": "Support Engineer - L1/L2"},
        {"title": "Data Analyst"},
        {"title": "Business Analyst"},
    ]
    kept, dropped = filter_relevant_by_title(postings, "Forward Deployed Engineer")
    assert [p["title"] for p in kept] == ["Forward Deployed Engineer (GovTech)"]
    assert len(dropped) == 4

    kept2, _ = filter_relevant_by_title(postings, "Data Analyst")
    assert [p["title"] for p in kept2] == ["Data Analyst"]  # Business Analyst dropped: no "data" token
