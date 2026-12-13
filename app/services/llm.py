from __future__ import annotations

import os
from functools import lru_cache

from dotenv import load_dotenv

load_dotenv()

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_MODEL = "openrouter/free"


def get_provider() -> str:
    # OpenRouter only (single provider, multi-model via OPENROUTER_MODEL).
    return "openrouter"


def has_llm_key() -> bool:
    return bool(os.getenv("OPENROUTER_API_KEY", "").strip())


@lru_cache(maxsize=4)
def get_chat_model(model_name: str | None = None, temperature: float = 0, timeout: float = 60):
    # OpenRouter exposes an OpenAI-compatible API, so ChatOpenAI is used
    # with its base_url. Any OpenRouter model id works, e.g. "openrouter/free"
    # (auto-routes to a free model) or "<provider>/<model>:free".
    from langchain_openai import ChatOpenAI

    name = (
        model_name
        or os.getenv("OPENROUTER_MODEL")
        or os.getenv("MODEL_NAME")
        or DEFAULT_MODEL
    )
    return ChatOpenAI(
        model=name,
        temperature=temperature,
        api_key=os.getenv("OPENROUTER_API_KEY") or None,
        base_url=OPENROUTER_BASE_URL,
        timeout=timeout,
        default_headers={
            "HTTP-Referer": "http://localhost:8000",
            "X-Title": "Talent Market Scout Agent",
        },
    )


def fast_mode() -> bool:
    """FAST_MODE (default on): deterministic-first pipeline targeting <10s/run.

    Measured latency (2026-12-13): the configured reasoning/VL free model took
    30-38s per structured call; SerpApi search takes ~0.5s. A full-LLM run is
    60-180s. Fast mode therefore does intake/clarify/plan/fetch/stats without
    LLM calls and allows only the brief one short-timeout LLM attempt.
    Set FAST_MODE=false for the full-LLM path (tool-calling loop, batch
    analysis, fallback-model rotation) — slower but deeper.
    """
    return os.getenv("FAST_MODE", "true").strip().lower() not in {"false", "0", "no"}


def structured_llm(schema, model_name: str | None = None, temperature: float = 0, timeout: float = 60):
    model = get_chat_model(model_name=model_name, temperature=temperature, timeout=timeout)
    return model.with_structured_output(schema)


def fallback_models() -> list[str]:
    """Extra OpenRouter models from OPENROUTER_FALLBACK_MODELS (comma-separated)."""
    raw = os.getenv("OPENROUTER_FALLBACK_MODELS", "")
    return [m.strip() for m in raw.split(",") if m.strip()]


def invoke_structured(schema, messages, model_name: str | None = None, temperature: float = 0, retries: int = 2):
    import time

    if fast_mode():
        # Single attempt, fast auto-routed model, hard timeout. Callers'
        # deterministic fallbacks handle failure instantly.
        fast_model = model_name or os.getenv("OPENROUTER_FAST_MODEL") or DEFAULT_MODEL
        try:
            timeout = float(os.getenv("FAST_LLM_TIMEOUT", "8"))
        except ValueError:
            timeout = 8.0
        llm = structured_llm(schema, model_name=fast_model, temperature=temperature, timeout=timeout)
        return llm.invoke(messages)

    # Full mode: primary model (with retries+backoff), then each configured
    # fallback model — the assessment's "retries or a fallback model" item.
    primary = model_name or os.getenv("OPENROUTER_MODEL") or os.getenv("MODEL_NAME") or DEFAULT_MODEL
    candidates = [primary] + [m for m in fallback_models() if m != primary]
    last_err = None
    for model in candidates:
        llm = structured_llm(schema, model_name=model, temperature=temperature)
        for attempt in range(retries + 1):
            try:
                return llm.invoke(messages)
            except Exception as e:  # noqa: BLE001
                last_err = e
                if attempt >= retries:
                    break
                # Backoff helps with free-tier rate limits (429) instead of
                # hammering retries instantly (validated: Auckland run).
                time.sleep(1.5 * (attempt + 1))
    raise last_err
