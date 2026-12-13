from app.services.render import confidence_for
from app.services.stats import compute_market_stats


def _postings():
    return [
        {
            "source_id": str(i),
            "title": "Data Analyst",
            "company": "Acme" if i % 2 else "Globex",
            "location": "Bangalore",
            "created": "2026-12-01T09:00:00Z",
            "description": "SQL Excel Python Tableau work",
            "salary_min": 1000000,
            "salary_max": 1400000,
            "salary_currency": "INR",
            "salary_period": "year",
        }
        for i in range(20)
    ]


def test_stats_median_and_disclosure():
    stats = compute_market_stats(_postings(), total_fetched=20, default_currency="INR")
    assert stats["relevant_postings"] == 20
    assert stats["salary_disclosure_rate"] == 1.0
    assert stats["salary_median"] == 1200000
    assert stats["salary_p25"] <= stats["salary_median"] <= stats["salary_p75"]
    assert stats["top_skills"][0]["count"] == 20  # counted once per posting


def test_confidence_thresholds():
    assert confidence_for(60) == "High"
    assert confidence_for(20) == "Medium"
    assert confidence_for(5) == "Low"
    assert confidence_for(60, disclosure_rate=0.1, kind="compensation") == "Low"
    assert confidence_for(30, disclosure_rate=0.3, kind="compensation") == "Medium"
