from app.graph import route_after_clarify
from app.nodes.broaden import MAX_BROADEN_ATTEMPTS, sufficiency_router


def test_clarify_routing():
    assert route_after_clarify({"is_clear": True}) == "plan"
    assert route_after_clarify({"is_clear": False}) == "clarify"


def test_sufficiency_routing_and_max_broaden():
    assert sufficiency_router({"deduped_postings": [{}] * 20, "broaden_attempts": 0}) == "analyze"
    assert sufficiency_router({"deduped_postings": [{}] * 3, "broaden_attempts": 0}) == "broaden"
    # After max attempts, proceed with what we have instead of looping forever.
    assert sufficiency_router({"deduped_postings": [{}] * 3, "broaden_attempts": MAX_BROADEN_ATTEMPTS}) == "analyze"
