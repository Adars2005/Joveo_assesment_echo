from __future__ import annotations

import os
import time
from typing import Any, Optional

import httpx
from langchain_core.tools import tool
from dotenv import load_dotenv

load_dotenv()

ADZUNA_BASE = "https://api.adzuna.com/v1/api/jobs"


def _cred() -> tuple[str, str]:
    return os.getenv("ADZUNA_APP_ID", "").strip(), os.getenv("ADZUNA_APP_KEY", "").strip()


def _normalize(posting: dict[str, Any], country: str) -> dict[str, Any]:
    loc = posting.get("location") or {}
    company = posting.get("company") or {}
    category = posting.get("category") or {}
    return {
        "source_id": str(posting.get("id", "")),
        "title": (posting.get("title") or "").strip(),
        "company": (company.get("display_name") or "").strip(),
        "location": (loc.get("display_name") or "").strip(),
        "created": posting.get("created"),
        "description": (posting.get("description") or "").strip(),
        "salary_min": posting.get("salary_min"),
        "salary_max": posting.get("salary_max"),
        "salary_currency": posting.get("salary_currency"),
        "salary_period": "year",  # Adzuna returns annualized unless noted; we normalize later
        "redirect_url": posting.get("redirect_url") or "",
        "category": (category.get("label") or "").strip(),
        "contract_type": posting.get("contract_type") or "",
        "country": country,
        "raw": {
            "id": posting.get("id"),
            "label": posting.get("label"),
            "salary_is_predicted": posting.get("salary_is_predicted"),
        },
    }


def search_jobs_api(
    role: str,
    location: str,
    country: str = "us",
    page: int = 1,
    results_per_page: int = 20,
    max_days_old: int = 30,
    full_time: Optional[int] = None,
) -> dict[str, Any]:
    """Call Adzuna search API and return normalized postings + meta."""
    app_id, app_key = _cred()
    if not app_id or not app_key or "your_" in app_id:
        return {
            "ok": False,
            "error": "Missing ADZUNA_APP_ID/ADZUNA_APP_KEY. Set them in .env.",
            "postings": [],
            "count": 0,
        }

    url = f"{ADZUNA_BASE}/{country.lower()}/search/{page}"
    params: dict[str, Any] = {
        "app_id": app_id,
        "app_key": app_key,
        "results_per_page": max(1, min(results_per_page, 50)),
        "what": role,
        "where": location,
        "max_days_old": max_days_old,
        "content-type": "application/json",
    }
    if full_time is not None:
        params["full_time"] = full_time

    last_err = None
    for attempt in range(3):
        try:
            with httpx.Client(timeout=20.0) as client:
                resp = client.get(url, params=params)
            if resp.status_code == 429:
                wait = 1.5 * (attempt + 1)
                time.sleep(wait)
                last_err = f"Rate limited (429). Retried {attempt+1}/3."
                continue
            if resp.status_code >= 500:
                time.sleep(1.0 * (attempt + 1))
                last_err = f"Server error {resp.status_code}."
                continue
            if resp.status_code != 200:
                return {
                    "ok": False,
                    "error": f"Adzuna error {resp.status_code}: {resp.text[:300]}",
                    "postings": [],
                    "count": 0,
                }
            data = resp.json()
            results = data.get("results") or []
            postings = [_normalize(p, country.lower()) for p in results]
            return {
                "ok": True,
                "error": None,
                "postings": postings,
                "count": data.get("count", len(postings)),
                "page": page,
            }
        except Exception as e:  # noqa: BLE001
            last_err = str(e)
            time.sleep(0.8 * (attempt + 1))

    return {"ok": False, "error": f"Request failed after retries: {last_err}", "postings": [], "count": 0}


@tool("search_jobs")
def search_jobs(
    role: str,
    location: str,
    country: str = "us",
    page: int = 1,
    results_per_page: int = 20,
    max_days_old: int = 30,
) -> dict:
    """
    Search real job postings from Adzuna.

    Use this to gather market evidence for a hiring request.
    Args:
        role: Job title or role keywords to search for (e.g. "data analyst", "software engineer").
        location: City/state/region to search in (e.g. "Bangalore", "Texas").
        country: Adzuna country code (us, gb, in, au, ca, de, fr, etc.).
        page: Page number starting at 1.
        results_per_page: Number of results per page (max 50).
        max_days_old: Only return postings newer than this many days.
    Returns:
        Dict with ok, postings (normalized), count, and error if any.
    """
    return search_jobs_api(
        role=role,
        location=location,
        country=country,
        page=page,
        results_per_page=results_per_page,
        max_days_old=max_days_old,
    )
