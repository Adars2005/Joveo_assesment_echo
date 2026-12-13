import app.tools.serpapi as serpapi


def _clean_env(monkeypatch):
    for name in serpapi.PRIMARY_KEY_ENVS + serpapi.FALLBACK_KEY_ENVS:
        monkeypatch.delenv(name, raising=False)


def test_keys_order_and_dedupe(monkeypatch):
    _clean_env(monkeypatch)
    monkeypatch.setenv("SERPAPI_API_KEY2", "fallback-key")
    monkeypatch.setenv("SERPAPI_API_KEY", "primary-key")
    assert serpapi.serpapi_keys() == ["primary-key", "fallback-key"]
    monkeypatch.setenv("SERP_API_KEY", "primary-key")  # duplicate value -> deduped
    assert serpapi.serpapi_keys() == ["primary-key", "fallback-key"]


def test_fallback_only_on_error(monkeypatch):
    _clean_env(monkeypatch)
    monkeypatch.setenv("SERPAPI_API_KEY", "primary-key")
    monkeypatch.setenv("SERPAPI_API_KEY2", "fallback-key")
    calls = []

    def fake(api_key, *args, **kwargs):
        calls.append(api_key)
        if api_key == "primary-key":
            return {"ok": False, "error": "SerpApi rate limited (429).", "postings": [], "count": 0}
        return {"ok": True, "error": None, "postings": [{"title": "X"}], "count": 1}

    monkeypatch.setattr(serpapi, "_fetch_with_key", fake)
    r = serpapi.search_google_jobs("Data Analyst", "Bangalore", "in")
    assert r["ok"] and r["serpapi_key_index"] == 2
    assert calls == ["primary-key", "fallback-key"]


def test_no_fallback_on_legit_empty(monkeypatch):
    _clean_env(monkeypatch)
    monkeypatch.setenv("SERPAPI_API_KEY", "primary-key")
    monkeypatch.setenv("SERPAPI_API_KEY2", "fallback-key")
    calls = []

    def fake(api_key, *args, **kwargs):
        calls.append(api_key)
        return {"ok": False, "error": "SerpApi error: Google hasn't returned any results for this query.",
                "postings": [], "count": 0}

    monkeypatch.setattr(serpapi, "_fetch_with_key", fake)
    r = serpapi.search_google_jobs("Obscure Role", "Nowhere", "in")
    assert not r["ok"] and r["serpapi_key_index"] == 1
    assert calls == ["primary-key"]  # fallback NOT burned on a genuinely empty query


def test_primary_success_skips_fallback(monkeypatch):
    _clean_env(monkeypatch)
    monkeypatch.setenv("SERPAPI_API_KEY", "primary-key")
    monkeypatch.setenv("SERPAPI_API_KEY2", "fallback-key")
    calls = []

    def fake(api_key, *args, **kwargs):
        calls.append(api_key)
        return {"ok": True, "error": None, "postings": [], "count": 0}

    monkeypatch.setattr(serpapi, "_fetch_with_key", fake)
    r = serpapi.search_google_jobs("Data Analyst", "Bangalore", "in")
    assert r["ok"] and r["serpapi_key_index"] == 1 and calls == ["primary-key"]
