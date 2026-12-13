"""Tests for Store memory, Send batch fan-out, and plan-approval pause."""

import app.nodes.plan_approval as pa
from app.nodes.analyze import analyze_batch_node, analyze_dispatch_node, route_after_dispatch
from app.services.memory import apply_preferences, get_preferences, save_preferences
from langgraph.store.memory import InMemoryStore


def _postings(n):
    return [
        {"source_id": str(i), "title": "Data Analyst", "company": "Acme", "location": "Bangalore",
         "created": "2026-12-01T09:00:00Z", "description": "SQL Excel Python",
         "salary_min": 1000000, "salary_max": 1400000, "salary_currency": "INR", "salary_period": "year"}
        for i in range(n)
    ]


# --- LangGraph Store preferences ---
def test_store_preferences_roundtrip_and_apply():
    store = InMemoryStore()
    merged = save_preferences(store, {"currency": "EUR", "work_mode": "Remote", "ignored": "x"})
    assert merged == {"currency": "EUR", "work_mode": "Remote"}
    assert get_preferences(store) == merged

    req = {"currency": None, "work_mode": "Hybrid", "country_code": "de"}
    applied = apply_preferences(req, merged)
    assert applied == ["currency"]  # only missing fields filled
    assert req["currency"] == "EUR" and req["work_mode"] == "Hybrid"

    # Later saves merge without losing earlier prefs
    save_preferences(store, {"currency": "INR"})
    assert get_preferences(store)["currency"] == "INR"
    assert get_preferences(store)["work_mode"] == "Remote"


def test_memory_helpers_no_store():
    assert get_preferences(None) == {}
    assert save_preferences(None, {"currency": "USD"}) == {}
    req = {"currency": None}
    assert apply_preferences(req, {}) == [] and req["currency"] is None


# --- Send fan-out ---
def test_dispatch_sends_and_stats(monkeypatch):
    monkeypatch.setenv("FAST_MODE", "false")  # fan-out logic lives in full mode
    state = {"deduped_postings": _postings(130), "raw_postings": _postings(130),
             "search_plan": {"country_code": "in"}, "request": {"role": "Data Analyst"}, "run_notes": []}
    out = analyze_dispatch_node(state)
    assert out["market_stats"]["relevant_postings"] == 130
    assert len(out["analysis_batches"]) == 3  # 60 + 60 + 10

    sends = route_after_dispatch({**state, **out})
    assert isinstance(sends, list) and len(sends) == 3
    assert all(s.node == "analyze_batch" for s in sends)
    assert [s.arg["batch_index"] for s in sends] == [0, 1, 2]


def test_dispatch_caps_llm_batches_but_stats_cover_all(monkeypatch):
    monkeypatch.setenv("FAST_MODE", "false")
    state = {"deduped_postings": _postings(250), "raw_postings": _postings(250),
             "search_plan": {"country_code": "in"}, "request": {}, "run_notes": []}
    out = analyze_dispatch_node(state)
    assert out["market_stats"]["relevant_postings"] == 250
    assert len(out["analysis_batches"]) == 5  # LLM cap; stats still cover 250


def test_dispatch_empty_routes_to_merge():
    out = analyze_dispatch_node({"deduped_postings": [], "raw_postings": [], "search_plan": {}, "request": {}, "run_notes": []})
    assert route_after_dispatch(out) == "analyze_merge"


def test_analyze_batch_fallback_on_llm_failure(monkeypatch):
    import app.nodes.analyze as az

    def boom(*a, **k):
        raise RuntimeError("429")

    monkeypatch.setattr(az, "invoke_structured", boom)
    out = analyze_batch_node({"batch_index": 2, "batch_postings": _postings(3), "request": {"role": "X"}})
    assert out["batch_analyses"][0]["batch_index"] == 2
    assert out["batch_analyses"][0]["postings_analyzed"] == 3
    assert "failed" in out["batch_analyses"][0]["notes"][0].lower()


# --- Plan approval pause ---
def test_plan_approval_off_skips(monkeypatch):
    monkeypatch.setenv("PLAN_APPROVAL_MODE", "off")

    def boom(payload):
        raise AssertionError("interrupt must not be called")

    monkeypatch.setattr(pa, "interrupt", boom)
    assert pa.plan_approval_node({"search_plan": {"x": 1}, "run_notes": ["Fallback plan used"]}) == {}


def test_plan_approval_auto_pauses_on_fallback_plan(monkeypatch):
    monkeypatch.setenv("PLAN_APPROVAL_MODE", "auto")
    seen = {}

    def fake_interrupt(payload):
        seen.update(payload)
        return {"approve": True}

    monkeypatch.setattr(pa, "interrupt", fake_interrupt)
    out = pa.plan_approval_node({
        "search_plan": {"role_canonical": "AI Engineer", "title_variants": ["AI Engineer"]},
        "run_notes": ["Fallback plan used (LLM unavailable)."],
    })
    assert seen["type"] == "plan_approval"
    assert any("approved by user" in n for n in out["run_notes"])


def test_plan_approval_applies_edits(monkeypatch):
    monkeypatch.setenv("PLAN_APPROVAL_MODE", "always")
    monkeypatch.setattr(pa, "interrupt", lambda payload: {
        "approve": False,
        "edits": {"title_variants": "AI Intern, ML Intern", "location_query": "Hyderabad", "max_days_old": "45"},
    })
    out = pa.plan_approval_node({
        "search_plan": {"role_canonical": "AI Engineer", "title_variants": ["AI Engineer"],
                        "location_query": "Bangalore", "max_days_old": 30},
        "run_notes": [],
    })
    plan = out["search_plan"]
    assert plan["title_variants"] == ["AI Intern", "ML Intern"]
    assert plan["location_query"] == "Hyderabad"
    assert plan["max_days_old"] == 45


def test_graph_has_new_nodes():
    from app.graph import GRAPH

    nodes = set(GRAPH.get_graph().nodes)
    for n in ["plan_approval", "analyze_dispatch", "analyze_batch", "analyze_merge", "write_brief"]:
        assert n in nodes
