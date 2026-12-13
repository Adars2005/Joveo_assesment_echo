"""Fast-mode (<10s target) short-circuits: no LLM calls on hot path."""

import app.nodes.fetch as fetch_mod
import app.nodes.intake as intake
import app.nodes.plan as plan_mod
from app.nodes.clarify import clarify_router_node
from app.services.llm import fast_mode


def _no_llm(*a, **k):
    raise AssertionError("LLM must not be called in fast mode here")


def test_fast_mode_default_on(monkeypatch):
    monkeypatch.delenv("FAST_MODE", raising=False)
    assert fast_mode() is True
    monkeypatch.setenv("FAST_MODE", "false")
    assert fast_mode() is False


def test_intake_structured_preset_skips_llm(monkeypatch):
    monkeypatch.setenv("FAST_MODE", "true")
    monkeypatch.setattr(intake, "invoke_structured", _no_llm)
    out = intake.intake_node({
        "raw_request": "AI Engineer, Hyderabad, intern, Remote",
        "request": {"role": "AI Engineer", "location": "Hyderabad (intern", "seniority": "intern", "work_mode": "Remote"},
        "run_notes": [],
    })
    assert out["request"]["role"] == "AI Engineer"
    assert out["request"]["location"] == "Hyderabad"  # cleaned
    assert out["request"]["seniority"] == "intern"


def test_intake_fast_heuristic_skips_llm(monkeypatch):
    monkeypatch.setenv("FAST_MODE", "true")
    monkeypatch.setattr(intake, "invoke_structured", _no_llm)
    out = intake.intake_node({"raw_request": "Data Analyst, Bangalore", "run_notes": []})
    assert out["request"]["role"] == "Data Analyst"
    assert out["request"]["location"] == "Bangalore"


def test_clarify_fast_heuristic_clear_and_ambiguous(monkeypatch):
    monkeypatch.setenv("FAST_MODE", "true")
    import app.nodes.clarify as cl

    monkeypatch.setattr(cl, "invoke_structured", _no_llm)
    clear = clarify_router_node({"request": {"role": "Data Analyst", "location": "Bangalore", "raw_text": "Data Analyst, Bangalore"}, "run_notes": []})
    assert clear["is_clear"] is True and clear["clarification_questions"] == []

    amb = clarify_router_node({"request": {"role": "Engineer", "location": "Texas", "raw_text": "Engineer, Texas"}, "run_notes": []})
    assert amb["is_clear"] is False and len(amb["clarification_questions"]) == 2


def test_plan_fast_deterministic(monkeypatch):
    monkeypatch.setenv("FAST_MODE", "true")
    monkeypatch.setattr(plan_mod, "invoke_structured", _no_llm)
    out = plan_mod.plan_node({"request": {"role": "AI Engineer", "location": "Hyderabad", "seniority": "intern"}, "run_notes": []})
    plan = out["search_plan"]
    assert plan["location_query"] == "Hyderabad"
    assert plan["country_code"] == "in"
    assert any("Intern" in v for v in plan["title_variants"])


def test_brief_fast_budget_falls_back_quickly(monkeypatch):
    import time

    import app.nodes.brief as brief_mod

    monkeypatch.setenv("FAST_MODE", "true")
    monkeypatch.setenv("FAST_BRIEF_TIMEOUT", "0.2")

    def slow(*a, **k):
        time.sleep(2)
        raise AssertionError("unreachable")

    monkeypatch.setattr(brief_mod, "invoke_structured", slow)
    state = {
        "request": {"role": "Data Analyst", "location": "Bangalore"},
        "search_plan": {},
        "market_stats": {"relevant_postings": 20, "salary_count": 10, "salary_disclosure_rate": 0.5,
                         "salary_currency": "INR", "salary_median": 800000, "salary_p25": 700000,
                         "salary_p75": 900000, "unique_employers": 5, "recent_postings_30d": 20,
                         "top_skills": [{"skill": "SQL", "count": 15}], "top_employers": []},
        "clarification_answers": {}, "broaden_history": [], "fetch_errors": [], "run_notes": [],
    }
    t0 = time.time()
    out = brief_mod.brief_node(state)
    assert time.time() - t0 < 1.5  # budget enforced, fallback brief used
    assert out["status"] == "completed"
    assert out["brief"]["role"] == "Data Analyst"
    assert any("fallback" in n.lower() for n in out["run_notes"])


def test_fetch_fast_skips_tool_loop(monkeypatch):
    monkeypatch.setenv("FAST_MODE", "true")

    def boom(plan):
        raise AssertionError("tool loop must be skipped in fast mode")

    monkeypatch.setattr(fetch_mod, "_run_tool_call_loop", boom)
    monkeypatch.setattr(fetch_mod, "_direct_fetch", lambda plan: ([{"source_id": "1", "title": "Data Analyst", "company": "A", "location": "Bangalore"}], []))
    out = fetch_mod.fetch_node({
        "search_plan": {"role_canonical": "Data Analyst", "title_variants": ["Data Analyst"], "location_query": "Bangalore", "country_code": "in"},
        "request": {"role": "Data Analyst"}, "run_notes": [], "fetch_errors": [], "deduped_postings": [],
    })
    assert len(out["deduped_postings"]) == 1
    assert any("Fast mode" in n for n in out["run_notes"])
