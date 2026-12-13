from app.services.export_pdf import brief_to_lines, render_pdf

BRIEF = {
    "role": "Data Analyst",
    "location": "Bangalore",
    "summary": "Steady demand.",
    "insights": [{"text": "Demand is solid.", "confidence": "Medium", "evidence_count": 28, "evidence_basis": "28 postings"}],
    "recommendations": {"suggested_job_title": "Data Analyst", "salary_band": "₹14L - ₹18L", "top_skills_to_lead": ["SQL"]},
    "hiring_outlook": {"label": "Favourable", "reason": "28 postings found."},
    "run_notes": ["Demo run."],
}


def test_pdf_bytes_are_valid_header():
    pdf = render_pdf(BRIEF, {"relevant_postings": 28, "salary_median": 1600000, "salary_p25": 1400000, "salary_p75": 1800000, "salary_currency": "INR"})
    assert pdf.startswith(b"%PDF-1.4")
    assert pdf.rstrip().endswith(b"%%EOF")
    assert b"Data Analyst" in pdf
    # Regression (blank-PDF bug): Kids must be indirect refs (5 0 R), not bare numbers (5 7).
    assert b"/Kids [5 0 R" in pdf
    assert b"/Kids [5 7]" not in pdf


def test_long_brief_paginates():
    brief = dict(BRIEF, run_notes=["x " * 200 for _ in range(30)])
    pdf = render_pdf(brief)
    assert pdf.count(b"/Type /Page") >= 2
    assert brief_to_lines(brief)[0][0].startswith("Talent Market Brief")
