from __future__ import annotations

"""Jobs search dispatcher: SerpApi Google Jobs (primary) -> Adzuna (fallback).

Both expose the same normalized posting shape, so the rest of the pipeline
(nodes/stats/render) never cares which provider answered. The LangChain
``search_jobs`` tool wraps this dispatcher and is what gets bound to the
model in the fetch node.
"""

from typing import Any

from dotenv import load_dotenv
from langchain_core.tools import tool

from app.tools.adzuna import search_jobs_api as adzuna_search
from app.tools.serpapi import search_google_jobs, serpapi_configured

load_dotenv()


def jobs_provider() -> str:
    return "serpapi" if serpapi_configured() else "adzuna"


def search_jobs_api(
    role: str,
    location: str,
    country: str = "us",
    page: int = 1,
    results_per_page: int = 25,
    max_days_old: int = 30,
    next_page_token: str | None = None,
) -> dict[str, Any]:
    errors: list[str] = []

    # Primary: SerpApi Google Jobs (10/page; caller paginates via token).
    if serpapi_configured():
        result = search_google_jobs(
            role=role,
            location=location,
            country=country,
            page=page,
            results_per_page=results_per_page,
            max_days_old=max_days_old,
            next_page_token=next_page_token,
        )
        if result.get("ok") and result.get("postings"):
            result["via"] = "serpapi"
            return result
        errors.append(f"SerpApi: {result.get('error') or 'no postings'}")
        # fall through to Adzuna

    # Fallback: Adzuna.
    fallback = adzuna_search(
        role=role,
        location=location,
        country=country,
        page=page,
        results_per_page=results_per_page,
        max_days_old=max_days_old,
    )
    if fallback.get("ok") and fallback.get("postings"):
        fallback["via"] = "adzuna" + (f" (SerpApi fallback: {errors[0]})" if errors else "")
        return fallback

    if errors:
        fallback = dict(fallback)
        fallback["error"] = "; ".join(errors + [str(fallback.get("error") or "no postings")])
    return fallback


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
    Search real job postings (SerpApi Google Jobs, Adzuna fallback).

    Use this to gather market evidence for a hiring request.
    Args:
        role: Job title or role keywords (e.g. "data analyst", "software engineer").
        location: City/state/region to search in (e.g. "Bangalore", "Texas").
        country: Country code (us, gb, in, au, ca, de, fr, etc.).
        page: Page number starting at 1.
        results_per_page: Max results to request (SerpApi returns up to 10/page).
        max_days_old: Only return postings newer than this many days.
    Returns:
        Dict with ok, postings (normalized), count, next_page_token, provider used, and error if any.
    """
    return search_jobs_api(
        role=role,
        location=location,
        country=country,
        page=page,
        results_per_page=results_per_page,
        max_days_old=max_days_old,
    )
