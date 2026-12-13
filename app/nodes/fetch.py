from __future__ import annotations

import json
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage

from app.services.llm import get_chat_model
from app.services.normalize import dedupe_postings
from app.tools.jobs import search_jobs, search_jobs_api


SYSTEM = """You are a job-market data gatherer. You have access to the search_jobs tool.
Your task: fetch real job postings for the given search plan by calling search_jobs.
Rules:
- Call search_jobs for the most relevant title variants (at least 2 if provided).
- Use the provided country_code and location_query.
- Use max_days_old from the plan.
- Start at page 1. If results look useful and we need more, you may fetch page 2 for the main title.
- Do not make excessive calls (max 6 tool calls total).
- After gathering, respond with a short JSON summary: {"queries_run": [...], "notes": "..."}.
"""


def _run_tool_call_loop(plan: dict, max_calls: int = 6) -> tuple[list[dict[str, Any]], list[str]]:
    """Use model-bound tool calling to fetch postings."""
    model = get_chat_model(temperature=0)
    model_with_tools = model.bind_tools([search_jobs])
    messages: list[Any] = [
        SystemMessage(content=SYSTEM),
        HumanMessage(content=f"Search plan:\n{json.dumps(plan, indent=2)}\n\nFetch postings now using the tool."),
    ]
    postings: list[dict[str, Any]] = []
    errors: list[str] = []
    calls = 0

    for _ in range(8):  # loop steps
        resp = model_with_tools.invoke(messages)
        messages.append(resp)
        tool_calls = getattr(resp, "tool_calls", None) or []
        if not tool_calls:
            break
        for tc in tool_calls:
            if calls >= max_calls:
                break
            calls += 1
            name = tc.get("name")
            args = tc.get("args") or {}
            if name == "search_jobs":
                try:
                    result = search_jobs.invoke(args)
                except Exception as e:
                    result = {"ok": False, "error": str(e), "postings": [], "count": 0}
                if result.get("ok"):
                    postings.extend(result.get("postings") or [])
                else:
                    errors.append(f"search_jobs({args.get('role')}, {args.get('location')}, {args.get('country')}): {result.get('error')}")
                messages.append(ToolMessage(content=json.dumps(result)[:12000], tool_call_id=tc.get("id", str(calls))))
            else:
                messages.append(ToolMessage(content=json.dumps({"ok": False, "error": f"Unknown tool {name}"}), tool_call_id=tc.get("id", str(calls))))
        if calls >= max_calls:
            # ask model to wrap up
            try:
                final = model.invoke(messages + [HumanMessage(content="Max tool calls reached. Summarize what was fetched.")])
                messages.append(final)
            except Exception:
                pass
            break
    return postings, errors


def _fetch_title_pages(title: str, pages: int, location: str, country: str,
                       max_days_old: int) -> tuple[list[dict[str, Any]], list[str]]:
    """Fetch sequential pages for one title (SerpApi token chain / Adzuna pages)."""
    found: list[dict[str, Any]] = []
    errs: list[str] = []
    token = None
    for page in range(1, pages + 1):
        res = search_jobs_api(
            role=title, location=location, country=country, page=page,
            results_per_page=25, max_days_old=max_days_old, next_page_token=token,
        )
        if res.get("ok"):
            found.extend(res.get("postings") or [])
            token = res.get("next_page_token")
            if token is None and res.get("via", "").startswith("serpapi"):
                break  # no further SerpApi pages for this title
        else:
            errs.append(f"Direct fetch '{title}' p{page}: {res.get('error')}")
    return found, errs


def _direct_fetch(plan: dict) -> tuple[list[dict[str, Any]], list[str]]:
    """Deterministic fetch using the plan — titles fetched in parallel threads."""
    from concurrent.futures import ThreadPoolExecutor

    titles = plan.get("title_variants") or [plan.get("role_canonical") or "engineer"]
    location = plan.get("location_query") or ""
    country = plan.get("country_code") or "us"
    max_days_old = int(plan.get("max_days_old") or 30)
    target = int(plan.get("target_postings") or 60)

    tasks = [(t, 3 if i == 0 else 1) for i, t in enumerate(titles[:4])]
    postings: list[dict[str, Any]] = []
    errors: list[str] = []
    with ThreadPoolExecutor(max_workers=4) as ex:
        futures = [ex.submit(_fetch_title_pages, t, p, location, country, max_days_old) for t, p in tasks]
        for fut in futures:  # preserve title order in results
            found, errs = fut.result()
            postings.extend(found)
            errors.extend(errs)
            if len(postings) >= target:
                break
    return postings[: max(target, 0) + 50], errors


def fetch_node(state: dict) -> dict:
    plan = state.get("search_plan") or {}
    notes = list(state.get("run_notes") or [])
    all_errors = list(state.get("fetch_errors") or [])

    postings: list[dict[str, Any]] = []
    errors: list[str] = []

    # Primary: model-driven tool calling (required by assignment).
    # If it already failed earlier in this run (e.g. LLM rate limit on the
    # first fetch, before broaden retries), don't re-hammer the model on
    # every retry — go straight to the deterministic fetch and say so once.
    from app.services.llm import fast_mode

    tool_loop_failed_before = any("Tool-calling loop failed" in n for n in notes)
    if fast_mode() and not tool_loop_failed_before:
        # Fast path: measured tool-loop rounds cost 10-30s+ each on free models.
        # Deterministic parallel fetch of the same plan takes ~1-3s.
        # (Full mode below retains the model-bound tool-calling loop.)
        notes.append("Fast mode: deterministic parallel fetch (tool-calling loop skipped; set FAST_MODE=false for it).")
    elif tool_loop_failed_before:
        notes.append("Tool-calling skipped (LLM unavailable earlier this run); using deterministic fetch only.")
    else:
        try:
            postings, errors = _run_tool_call_loop(plan)
            notes.append(f"Tool-calling fetch completed: collected {len(postings)} raw postings via model-bound search_jobs tool.")
        except Exception as e:
            errors.append(f"Tool-calling loop failed: {e}")
            notes.append(f"Tool-calling loop failed ({e.__class__.__name__}); falling back to deterministic fetch.")

    # Fallback/supplement if too few
    if len(postings) < 10:
        direct_postings, direct_errors = _direct_fetch(plan)
        if direct_postings:
            notes.append(f"Deterministic fallback fetch added {len(direct_postings)} raw postings.")
            postings.extend(direct_postings)
        errors.extend(direct_errors)

    # Offline demo fallback: ONLY when no jobs provider is configured at all.
    # If SerpApi/Adzuna keys exist, zero results must stay zero (honest
    # Low-confidence brief after broaden retries) — never substitute demo data.
    if len(postings) < 10:
        import os

        from app.services.demo_data import demo_enabled, demo_postings_for

        live_configured = bool(os.getenv("SERPAPI_API_KEY") or (os.getenv("ADZUNA_APP_ID") and os.getenv("ADZUNA_APP_KEY")))
        if demo_enabled() and not live_configured:
            demo = demo_postings_for(plan)
            postings.extend(demo)
            notes.append(
                f"DEMO DATA: No live postings returned (SerpApi/Adzuna keys missing or no results); "
                f"used {len(demo)} labelled demo-fixture postings so the pipeline is demoable offline. "
                "Set SERPAPI_API_KEY (primary) or ADZUNA_APP_ID/ADZUNA_APP_KEY (fallback) for live data."
            )

    all_errors.extend(errors)
    # Dedupe
    existing = list(state.get("deduped_postings") or [])
    combined = existing + postings
    deduped = dedupe_postings(combined)

    notes.append(f"Total raw postings this run: {len(combined)}; unique after dedupe: {len(deduped)}.")

    # Relevance filter: jobs APIs return loose matches; only postings whose
    # title evidences the requested role count as evidence for stats.
    # (Validated bug: generic IT-services postings poisoned FDE salary stats.)
    from app.services.normalize import filter_relevant_by_title

    role_for_filter = (state.get("request") or {}).get("role") or plan.get("role_canonical") or ""
    seniority_for_filter = (state.get("request") or {}).get("seniority") or plan.get("seniority")
    kept, dropped_sample, seniority_applied = filter_relevant_by_title(deduped, role_for_filter, seniority_for_filter)
    if kept and len(kept) < len(deduped):
        notes.append(
            f"Relevance filter (title must evidence '{role_for_filter}'): kept {len(kept)} of {len(deduped)} deduped postings; "
            f"dropped examples: {dropped_sample}."
        )
        deduped = kept
    if seniority_applied:
        notes.append(
            f"Seniority filter ({seniority_for_filter}): kept only intern-titled postings ({len(deduped)} remain) "
            f"so salary/skill stats reflect intern roles, not senior titles."
        )
    elif not kept and deduped:
        notes.append(
            f"Relevance filter for '{role_for_filter}' kept 0 of {len(deduped)} postings; retained all fetched postings "
            f"and flagged low confidence (dropped examples: {dropped_sample})."
        )
    return {
        "raw_postings": combined,
        "deduped_postings": deduped,
        "fetch_errors": all_errors,
        "run_notes": notes,
    }
