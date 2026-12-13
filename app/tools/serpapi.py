from __future__ import annotations

"""SerpApi Google Jobs client (primary jobs source).

Docs: https://serpapi.com/google-jobs-api
GET https://serpapi.com/search.json?engine=google_jobs&api_key=..&q=..&location=..
    &gl=..&hl=en&next_page_token=..
10 results per page; pagination via serpapi_pagination.next_page_token
(the old `start` offset was discontinued by Google).
"""

import os
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import httpx
from dotenv import load_dotenv

load_dotenv()

SERPAPI_URL = "https://serpapi.com/search.json"

_CURRENCY_BY_SYMBOL = {"$": "USD", "₹": "INR", "£": "GBP", "€": "EUR", "¥": "JPY", "A$": "AUD", "C$": "CAD"}


# Dual-key rotation: primary key first, fallback key only on error/rate-limit
# (not on legitimately empty results — that would burn quota for the same answer).
# Multiple spellings accepted so .env naming stays forgiving.
PRIMARY_KEY_ENVS = ("SERPAPI_API_KEY", "SERP_API_KEY")
FALLBACK_KEY_ENVS = ("SERPAPI_API_KEY2", "SERPAPI_KEY_2", "SERPAPI_API_KEY_2", "SERP_API_KEY_2", "SERP_API_KEY2")


def serpapi_keys() -> list[str]:
    keys: list[str] = []
    for name in PRIMARY_KEY_ENVS + FALLBACK_KEY_ENVS:
        v = os.getenv(name, "").strip()
        if v and v not in keys:
            keys.append(v)
    return keys


def serpapi_configured() -> bool:
    return bool(serpapi_keys())


def parse_posted_at(text: str | None, now: datetime | None = None) -> str | None:
    """Turn SerpApi relative dates ('3 days ago', 'Just posted') into ISO dates."""
    if not text:
        return None
    now = now or datetime.now(timezone.utc)
    t = text.strip().lower()
    if t in {"just posted", "today", "posted today", "hiring ongoing"} or t.startswith("just"):
        return now.date().isoformat()
    m = re.match(r"(\d+)\s+(hour|day|week|month)s?\s+ago", t)
    if m:
        n, unit = int(m.group(1)), m.group(2)
        delta = {"hour": timedelta(hours=n), "day": timedelta(days=n),
                 "week": timedelta(weeks=n), "month": timedelta(days=30 * n)}[unit]
        return (now - delta).date().isoformat()
    # already a date?
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date().isoformat()
    except Exception:
        return None


def parse_salary(text: str | None) -> dict[str, Any]:
    """Parse strings like '$120K - $150K a year', '16.25–18.44 an hour', '₹8L - ₹12L a year'."""
    out: dict[str, Any] = {"salary_min": None, "salary_max": None, "salary_currency": None, "salary_period": "year"}
    if not text:
        return out
    t = text.strip()
    low = t.lower()
    for word, period in [("year", "year"), ("annum", "year"), ("month", "month"),
                          ("week", "week"), ("day", "day"), ("hour", "hour"),
                          ("a year", "year"), ("an hour", "hour"), ("per hour", "hour")]:
        if word in low:
            out["salary_period"] = period
            break
    for sym, cur in _CURRENCY_BY_SYMBOL.items():
        if sym in t:
            out["salary_currency"] = cur
            break
    pairs: list[tuple[float, str]] = []
    for num, suffix in re.findall(r"(\d[\d,]*(?:\.\d+)?)\s*([kKmMlL])?", t):
        try:
            pairs.append((float(num.replace(",", "")), suffix.lower()))
        except ValueError:
            continue

    def _factor(s: str) -> int:
        return {"k": 1_000, "m": 1_000_000, "l": 100_000}.get(s, 1)

    # Shared-suffix ranges like "5 - 35 LPA" or "$100-150K": apply the
    # largest suffix factor to bare small numbers too (validated bug: a
    # bare "5" was read as Rs.5/year instead of Rs.5 lakh).
    shared = max((_factor(s) for _, s in pairs), default=1)
    nums = []
    for v, s in pairs:
        if s:
            if s == "m" and v >= 1000:
                continue  # e.g. "2024" matched as a year, not a salary in millions
            nums.append(v * _factor(s))
        elif shared > 1 and v < 1000:
            nums.append(v * shared)
        else:
            nums.append(v)
    if nums:
        out["salary_min"] = min(nums)
        out["salary_max"] = max(nums)
    return out


def normalize_serpapi_job(job: dict[str, Any], country: str = "us") -> dict[str, Any]:
    detected = job.get("detected_extensions") or {}
    salary = parse_salary(detected.get("salary") or job.get("salary"))
    apply_options = job.get("apply_options") or []
    apply_link = ""
    if apply_options and isinstance(apply_options[0], dict):
        apply_link = apply_options[0].get("link") or ""
    highlights = []
    for h in job.get("job_highlights") or []:
        if isinstance(h, dict):
            highlights.extend(h.get("items") or [])
    description = (job.get("description") or "").strip()
    if highlights:
        description = (description + "\n" + " ".join(str(x) for x in highlights)).strip()
    posted = detected.get("posted_at") or (job.get("extensions") or [None])[0]
    return {
        "source_id": str(job.get("job_id") or ""),
        "title": (job.get("title") or "").strip(),
        "company": (job.get("company_name") or "").strip(),
        "location": (job.get("location") or "").strip(),
        "created": parse_posted_at(posted),
        "description": description,
        "salary_min": salary["salary_min"],
        "salary_max": salary["salary_max"],
        "salary_currency": salary["salary_currency"],
        "salary_period": salary["salary_period"],
        "redirect_url": apply_link or job.get("share_link") or "",
        "category": str(detected.get("schedule_type") or ""),
        "contract_type": str(detected.get("schedule_type") or ""),
        "country": country,
        "source": job.get("via") or "google_jobs",
        "raw": {"job_id": job.get("job_id"), "via": job.get("via")},
    }


# Google Jobs (via SerpApi) only supports a subset of gl countries;
# sending an unsupported one (e.g. "nz") is a hard 400. Omit gl then and
# let the location parameter carry the geography. (Validated live.)
GL_SUPPORTED = {
    "us", "uk", "in", "au", "ca", "de", "fr", "es", "it", "nl", "sg", "za", "br", "mx",
    "ae", "at", "be", "ch", "dk", "fi", "ie", "se", "no", "pt", "pl", "kr", "jp", "id", "ph",
}


def _gl_for(country: str) -> str | None:
    c = (country or "us").lower()
    gl = "uk" if c == "gb" else c[:2]
    return gl if gl in GL_SUPPORTED else None


def _fetch_with_key(
    api_key: str,
    role: str,
    location: str,
    country: str = "us",
    page: int = 1,
    results_per_page: int = 10,
    max_days_old: int = 30,
    next_page_token: Optional[str] = None,
) -> dict[str, Any]:
    """Fetch one page (10 results) with a specific SerpApi key."""

    query = f"{role} jobs" + (f" in {location}" if location else "")
    params: dict[str, Any] = {
        "engine": "google_jobs",
        "api_key": api_key,
        "q": query,
        "hl": "en",
        "output": "json",
    }
    gl = _gl_for(country)
    if gl:
        params["gl"] = gl
    if location:
        # Strip parenthetical fragments (SerpApi 400s on "Hyderabad (intern").
        loc = re.sub(r"\s*\([^)]*\)", "", location).split("(", 1)[0].strip(" ,;:")
        loc = re.sub(r"\s+", " ", loc)
        # Disambiguate places whose country SerpApi cannot express via gl.
        if (country or "").lower() == "nz" and "new zealand" not in loc.lower():
            loc = f"{loc}, New Zealand"
        if loc:
            params["location"] = loc
    if next_page_token:
        params["next_page_token"] = next_page_token

    # Fast mode: fail over to the next key quickly instead of sleeping on
    # 429 retries (measured: sleep ladder alone cost ~8s/run under quota).
    _fast = os.getenv("FAST_MODE", "true").strip().lower() not in {"false", "0", "no"}
    max_attempts = 2 if _fast else 3
    last_err = None
    for attempt in range(max_attempts):
        try:
            with httpx.Client(timeout=30.0) as client:
                resp = client.get(SERPAPI_URL, params=params)
            if resp.status_code == 429:
                time.sleep(0.4 * (attempt + 1))
                last_err = "SerpApi rate limited (429)."
                continue
            if resp.status_code >= 500:
                time.sleep(0.5 * (attempt + 1))
                last_err = f"SerpApi server error {resp.status_code}."
                continue
            if resp.status_code != 200:
                return {"ok": False, "error": f"SerpApi error {resp.status_code}: {resp.text[:300]}", "postings": [], "count": 0}
            data = resp.json()
            if data.get("error"):
                return {"ok": False, "error": f"SerpApi error: {data['error']}", "postings": [], "count": 0}
            postings = [normalize_serpapi_job(j, country.lower()) for j in (data.get("jobs_results") or [])]
            # Post-filter by recency when the posting date is known.
            if max_days_old:
                cutoff = (datetime.now(timezone.utc).date() - timedelta(days=int(max_days_old))).isoformat()
                postings = [p for p in postings if not p.get("created") or p["created"] >= cutoff]
            pagination = data.get("serpapi_pagination") or {}
            return {
                "ok": True,
                "error": None,
                "postings": postings,
                "count": len(postings),
                "page": page,
                "next_page_token": pagination.get("next_page_token"),
                "source": "serpapi_google_jobs",
            }
        except Exception as e:  # noqa: BLE001
            last_err = str(e)
            time.sleep((0.3 if _fast else 0.8) * (attempt + 1))
    return {"ok": False, "error": f"SerpApi request failed after retries: {last_err}", "postings": [], "count": 0}


def search_google_jobs(
    role: str,
    location: str,
    country: str = "us",
    page: int = 1,
    results_per_page: int = 10,
    max_days_old: int = 30,
    next_page_token: Optional[str] = None,
) -> dict[str, Any]:
    """Fetch one page from SerpApi Google Jobs with dual-key rotation.

    Primary key (SERPAPI_API_KEY) is tried first. The fallback key
    (SERPAPI_API_KEY2) is used only when the primary errors (rate limit,
    quota, 5xx after retries) — not when Google legitimately returns no
    results for the query, where a second key would burn quota for the
    same empty answer. Returns postings plus `next_page_token`, and
    `serpapi_key_index` (1=primary, 2=fallback) for traceability.
    """
    keys = serpapi_keys()
    if not keys:
        return {"ok": False, "error": "Missing SERPAPI_API_KEY (primary) / SERPAPI_API_KEY2 (fallback). Set them in .env.", "postings": [], "count": 0}

    last: dict[str, Any] = {"ok": False, "error": "no keys tried", "postings": [], "count": 0}
    for idx, key in enumerate(keys, start=1):
        result = _fetch_with_key(key, role, location, country, page, results_per_page, max_days_old, next_page_token)
        result["serpapi_key_index"] = idx
        if result.get("ok"):
            return result
        last = result
        err = str(result.get("error") or "")
        if "hasn't returned any results" in err:
            return result  # genuine empty result — other key would agree; save quota
    return last
