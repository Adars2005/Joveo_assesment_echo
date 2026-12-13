from __future__ import annotations

"""Long-term preferences via LangGraph Store (stretch goal).

Remembers user preferences (currency, work mode, country) across runs under
the ("user", "default") namespace. Every helper is defensive: with no store
(local unit tests, direct node calls) it degrades to a no-op, so nodes behave
exactly as before when Store is not compiled in.
"""

from typing import Any

NAMESPACE = ("user", "default")
KEY = "preferences"
_PREF_FIELDS = ("currency", "work_mode", "country_code")


def get_preferences(store: Any) -> dict[str, Any]:
    if store is None:
        return {}
    try:
        item = store.get(NAMESPACE, KEY)
        return dict(item.value) if item and isinstance(item.value, dict) else {}
    except Exception:
        return {}


def save_preferences(store: Any, prefs: dict[str, Any]) -> dict[str, Any]:
    """Merge non-empty preference fields into the store; return merged dict."""
    clean = {k: v for k, v in (prefs or {}).items() if k in _PREF_FIELDS and v}
    if store is None or not clean:
        return get_preferences(store)
    merged = {**get_preferences(store), **clean}
    try:
        store.put(NAMESPACE, KEY, merged)
    except Exception:
        pass
    return merged


def apply_preferences(request: dict[str, Any], prefs: dict[str, Any]) -> list[str]:
    """Fill missing request fields from stored preferences; return applied keys."""
    applied = []
    for field in _PREF_FIELDS:
        if not request.get(field) and prefs.get(field):
            request[field] = prefs[field]
            applied.append(field)
    return applied
