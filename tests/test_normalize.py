from app.services.normalize import canonical_skill, clean_location, dedupe_postings, filter_relevant_by_title, normalize_salary_to_annual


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
    kept, dropped, _a = filter_relevant_by_title(postings, "Forward Deployed Engineer")
    assert [p["title"] for p in kept] == ["Forward Deployed Engineer (GovTech)"]
    assert len(dropped) == 4

    kept2, _, _a2 = filter_relevant_by_title(postings, "Data Analyst")
    assert [p["title"] for p in kept2] == ["Data Analyst"]  # Business Analyst dropped: no "data" token


def test_clean_location_and_ai_synonyms():
    assert clean_location("Hyderabad (intern") == "Hyderabad"
    assert clean_location("Hyderabad (intern, Remote)") == "Hyderabad"
    assert clean_location("Bangalore") == "Bangalore"

    intern_titles = [
        {"title": "Machine Learning Intern"},
        {"title": "Artificial Intelligence Intern"},
        {"title": "AI/ML Intern"},
        {"title": "Data Science Intern"},
    ]
    kept, _, _a3 = filter_relevant_by_title(intern_titles, "AI Engineer intern")
    # AI synonyms (ML / Artificial Intelligence) now evidence the "ai" token;
    # Data Science Intern still drops (no AI evidence in title).
    assert [p["title"] for p in kept] == [
        "Machine Learning Intern", "Artificial Intelligence Intern", "AI/ML Intern"]

    # Seniority pass: intern searches keep only intern-titled evidence.
    mixed = [{"title": "AI Intern"}, {"title": "Senior AI Engineer"}, {"title": "Machine Learning Intern"}]
    kept3, _, applied3 = filter_relevant_by_title(mixed, "AI Engineer", seniority="intern")
    assert applied3 is True
    assert [p["title"] for p in kept3] == ["AI Intern", "Machine Learning Intern"]
