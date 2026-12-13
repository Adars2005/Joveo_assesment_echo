import app.services.llm as llm


class _FakeLLM:
    def __init__(self, model, fail):
        self.model = model
        self.fail = fail

    def invoke(self, messages):
        if self.fail:
            raise RuntimeError("429 rate limited")
        return {"model_used": self.model}


def test_fallback_model_used_after_primary_fails(monkeypatch):
    monkeypatch.setenv("FAST_MODE", "false")  # full mode exercises candidate rotation
    monkeypatch.setenv("OPENROUTER_MODEL", "primary/model")
    monkeypatch.setenv("OPENROUTER_FALLBACK_MODELS", "fallback/one, fallback/two")
    monkeypatch.setattr(llm.time, "sleep", lambda *_: None) if hasattr(llm, "time") else None
    import time

    monkeypatch.setattr(time, "sleep", lambda *_: None)

    def fake_structured(schema, model_name=None, temperature=0):
        return _FakeLLM(model_name, fail=(model_name == "primary/model"))

    monkeypatch.setattr(llm, "structured_llm", fake_structured)
    out = llm.invoke_structured(object, [], retries=1)
    assert out == {"model_used": "fallback/one"}


def test_all_models_fail_raises_last(monkeypatch):
    monkeypatch.setenv("FAST_MODE", "false")
    monkeypatch.setenv("OPENROUTER_MODEL", "primary/model")
    monkeypatch.setenv("OPENROUTER_FALLBACK_MODELS", "fallback/one")
    import time

    monkeypatch.setattr(time, "sleep", lambda *_: None)

    def fake_structured(schema, model_name=None, temperature=0):
        return _FakeLLM(model_name, fail=True)

    monkeypatch.setattr(llm, "structured_llm", fake_structured)
    try:
        llm.invoke_structured(object, [], retries=0)
        raise AssertionError("expected failure")
    except RuntimeError as e:
        assert "429" in str(e)
