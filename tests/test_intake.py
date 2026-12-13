import app.nodes.intake as intake


def _raise(*args, **kwargs):
    raise RuntimeError("LLM rate limited (simulated)")


def test_intake_fallback_parenthetical_details(monkeypatch):
    # Regression: UI used to compose "AI Engineer, Hyderabad (intern, Remote)";
    # the old fallback produced location="Hyderabad (intern" -> SerpApi 400 -> 0 postings.
    monkeypatch.setattr(intake, "invoke_structured", _raise)
    out = intake.intake_node({"raw_request": "AI Engineer, Hyderabad (intern, Remote)", "run_notes": []})
    req = out["request"]
    assert req["role"] == "AI Engineer"
    assert req["location"] == "Hyderabad"
    assert req["seniority"] == "Intern"
    assert req["work_mode"] == "Remote"


def test_intake_fallback_comma_details(monkeypatch):
    monkeypatch.setattr(intake, "invoke_structured", _raise)
    out = intake.intake_node({"raw_request": "AI Engineer, Hyderabad, intern, Remote", "run_notes": []})
    req = out["request"]
    assert req["location"] == "Hyderabad"
    assert req["seniority"] == "Intern"
    assert req["work_mode"] == "Remote"


def test_intake_fallback_simple(monkeypatch):
    monkeypatch.setattr(intake, "invoke_structured", _raise)
    out = intake.intake_node({"raw_request": "Data Analyst, Bangalore", "run_notes": []})
    req = out["request"]
    assert req["role"] == "Data Analyst" and req["location"] == "Bangalore"
    assert req["seniority"] is None and req["work_mode"] is None
