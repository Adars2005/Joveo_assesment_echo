# Talent Market Scout Agent — Project Plan

> **Status update (built implementation):** provider choices evolved during the build — LLM is now **OpenRouter only** (`OPENROUTER_MODEL` + optional `OPENROUTER_FALLBACK_MODELS`), and the primary jobs API is **SerpApi Google Jobs** with dual-key rotation (`SERPAPI_API_KEY` primary, `SERPAPI_API_KEY2` fallback) and Adzuna as further fallback. The README is the authoritative current description; the plan below is kept as the original design record.

## 1. What Is the Problem?

Joveo’s customer success managers (CSMs) answer the same client questions at the start of every hiring campaign:
- How competitive is this role in this location?
- What should we pay?
- Which skills should the job description lead with?

Today this is done manually. It takes hours per role, is inconsistent across people, and is rarely backed by traceable evidence (actual postings, counts, salary samples). The result is slow, subjective guidance that is hard to defend to clients.

**Core problem to solve:** Turn a free-form hiring request into a fast, evidence-backed talent market brief (demand, pay, skills, hiring outlook) while keeping a human in the loop for ambiguous inputs and making every claim traceable to real job postings.

---

## 2. What Is the Idea?

Build a **Talent Market Scout Agent** — a human-in-the-loop AI agent that:
1. Accepts a hiring request (role, location, optional details).
2. Detects ambiguity and pauses to ask the user 1–3 targeted clarifying questions, then resumes from the exact same point.
3. Plans a search (title variants, location, date range), fetches real job postings via a jobs API tool, dedupes them, and retries with a broader query if results are too thin (max 2 retries).
4. Analyzes postings (demand/volume, compensation, skills) in batches to stay within context limits.
5. Produces a structured market brief (JSON + readable Markdown) with confidence tags, a hiring outlook, and run notes that make the evidence auditable.

The agent is modeled as an explicit **LangGraph StateGraph** so state, nodes, and routing decisions are visible, testable, and explainable.

---

## 3. What Is the Solution You Are Proposing?

### 3.1 Solution Overview
A Python application built on **LangGraph + LangChain** that exposes the agent as a graph with typed state, conditional routing, tool calling, and interrupt/resume for human input.

**End-to-end flow:**
1. **Intake node** — normalize the hiring request into typed state (`role`, `location`, `seniority`, `work_mode`, `currency`, `notes`).
2. **Clarify router** — LLM (structured output) decides if the request is clear enough. If ambiguous, route to a **clarify node** that calls `interrupt()` with 1–3 specific questions and pauses. On resume (`Command(resume=...)`), answers are merged into state and the graph continues.
3. **Plan node** — LLM produces a `SearchPlan` (title variants, location query, date window, target count, currency/period preference). (Good-to-have: optional second pause to approve/edit the plan.)
4. **Fetch node (tool-calling)** — LLM-bound tools call the Adzuna API to fetch postings per title variant/location. Results are normalized and deduped (by job id / canonical URL / title+company+location hash).
5. **Sufficiency router** — if relevant postings < threshold (e.g., < 20) and retries < 2, route to **broaden node** (relax title/location/date, add synonyms) then back to fetch. Otherwise continue and record the limitation in run notes.
6. **Analyze node** — split postings into batches (<= 200 per batch / token-budget-aware). For each batch, LLM extracts structured signals (skills, salary normalized, seniority hints, employer, recency). Merge batch results deterministically in code (counts, medians, percentiles, skill frequency with canonicalization).
7. **Brief node** — LLM generates the final brief as a Pydantic-validated object (summary, insights with confidence + evidence count, recommendations, hiring outlook, run notes). Render to both `brief.json` and `brief.md`.
8. **Persist/output** — save run artifacts to `samples/<run_name>/` (request, Q&A, raw postings metadata, brief.json, brief.md).

### 3.2 Human-in-the-Loop (HITL) Design
- **Pause point:** `clarify` node uses `interrupt({"questions": [...], "context": ...})`.
- **Resume:** the runner/UI collects answers and invokes the graph with `Command(resume={"answers": ...})` on the **same thread_id**.
- **Checkpointer:** `MemorySaver` (minimum bar) persists graph state so the paused run resumes exactly where it stopped. (Swappable to SQLite checkpointer for durability.)
- **Behavior:** if the request is already clear, the clarify node is skipped entirely by conditional edge.

### 3.3 Tool Calling (Jobs API)
Expose Adzuna as LangChain tools (bound to the model via `bind_tools`):
- `search_jobs(role: str, location: str, country: str, page: int, results_per_page: int, max_days_old: int, salary_min?: int, salary_max?: int)` — fetches postings.
- `get_salary_histogram(role: str, location: str, country: str)` (optional) — supplementary pay signal.

The model decides which title variants/location queries to run (within the plan); the tool layer handles HTTP, auth, pagination, rate limits, and normalization.

### 3.4 Structured Output & Reliability
- All LLM outputs that drive logic are **Pydantic models** via `with_structured_output(...)` (e.g., `ClarityDecision`, `SearchPlan`, `BatchAnalysis`, `MarketBrief`).
- No parsing of free-form text for critical fields.
- Validation failures trigger a retry-with-error loop (max 2 retries) and a fallback model if configured.
- Deterministic math (counts, medians, percentiles, skill frequencies) is computed in Python, not trusted to the LLM.

### 3.5 Confidence & Outlook Rules (explicit, defensible)
**Confidence per insight** (based on evidence count and consistency):
- **High:** >= 50 relevant postings supporting the signal AND low variance / consistent pattern (e.g., salary IQR stable, skill appears in >= 25% postings).
- **Medium:** 15–49 postings, or mixed/partial signals (e.g., pay disclosed in 20–50%).
- **Low:** < 15 postings, or very sparse disclosure (< 20% salary disclosure), or conflicting signals. Directional only.

**Hiring outlook** (one per brief):
- **Favourable:** high posting volume relative to niche skill requirements, broad talent pool indicators, median pay near market norm.
- **Competitive:** many employers hiring the same profile (high employer count / recent volume), common skill stack; pay and ad quality matter.
- **Hard to fill:** low supply signals (few relevant postings but specialized skills / senior niche) or very high demand with scarce profile; premium pay / long time-to-hire likely.
The agent will compute supporting metrics (posting count, unique employers, recency, salary disclosure rate, top-skill concentration) and the LLM will justify the chosen label with a one-line reason grounded in those metrics.

---

## 4. How (Approach & Execution Strategy)

1. **Start with the contract, not the UI.** Define the typed graph state and Pydantic schemas first; this makes the graph, tools, and outputs testable.
2. **Build a vertical slice on Day 1.** End-to-end: intake -> (clarify) -> plan -> fetch one Adzuna query -> minimal brief. Proves the graph, checkpointer, and tool call work.
3. **Make HITL real.** Implement `interrupt()`/`Command(resume=...)` with `MemorySaver` and a thread-id-based runner (CLI first, then thin web UI).
4. **Harden data handling.** Normalize/dedupe postings, handle missing salaries, normalize currency/period (hourly vs annual), and cap/batch analysis.
5. **Make analysis deterministic where it matters.** LLM extracts per-posting signals; Python aggregates stats and skill counts.
6. **Produce the two required sample runs** and capture artifacts.
7. **Polish deliverables:** README, `.env.example`, 1-page write-up, 2–3 min demo walkthrough.

**Guiding principle:** a working core with fewer extras scores better than many unfinished features (per the assessment).

---

## 5. Tech Stack

| Layer | Choice | Reason |
|---|---|---|
| Language | **Python 3.11+** | Required/preferred; best LangGraph/LangChain support |
| Agent framework | **LangGraph** (`StateGraph`, `interrupt`, `Command`, `MemorySaver`, `Send`) | Required; explicit graph/state/routing/HITL |
| LLM orchestration | **LangChain** (`@tool`, `bind_tools`, `with_structured_output`, chat models) | Required; tool calling + structured output |
| LLM provider | **OpenAI GPT-4o-mini / GPT-4o** (configurable) or **Anthropic Claude** | Reliable structured output; swappable via env; key in `.env` |
| Schema/validation | **Pydantic v2** | Required for structured brief/output models |
| Jobs data | **Adzuna API** (free tier) | Recommended; real postings, salary data, simple REST |
| HTTP client | **httpx** | Timeouts, retries, clean API |
| Config/secrets | **python-dotenv** + `.env.example` | No secrets in repo |
| CLI runner | **Typer** (or simple argparse) | Easy local runs, thread-id resume |
| Web UI (good-to-have) | **FastAPI + minimal HTML/JS** (single page) | Handles pause/resume cleanly; no heavy frontend build; easy to deploy |
| Persistence (stretch) | **SQLite checkpointer / LangGraph Store** | Durable resume; remember preferences across runs |
| Testing | **pytest** | Unit tests for normalization, dedupe, stats, routing |
| Formatting/lint | **ruff** | Keep code clean |
| Packaging | **uv** or **pip + requirements.txt** | Reproducible setup |

**Runtime artifacts:** `samples/` (run outputs), `brief.json`, `brief.md`, run logs.

---

## 6. Architecture

### 6.1 High-Level Component Diagram

```text
┌─────────────────────────────────────────────────────────────┐
│                        User Interface                       │
│  (CLI runner)  or  (FastAPI + minimal web page)             │
│   - submits hiring request                                  │
│   - displays clarifying questions (interrupt)               │
│   - resumes with answers                                    │
│   - shows final brief (Markdown/JSON)                       │
└───────────────┬─────────────────────────────┬───────────────┘
                │ invoke / stream             │ Command(resume=...)
                ▼                             ▼
┌─────────────────────────────────────────────────────────────┐
│                 LangGraph StateGraph (Agent)                │
│                                                             │
│  intake -> clarify_router -> [clarify_interrupt] -> plan    │
│                                 (pause/resume)       │      │
│                                                      ▼      │
│                                              fetch_jobs     │
│                                                      │      │
│                                              sufficiency    │
│                                               /        \    │
│                                        broaden          analyze
│                                           │           (batched)
│                                           └──> fetch     │
│                                                          ▼  │
│                                                    write_brief
│                                                          │  │
│                                                         END │
│                                                             │
│  State: TypedDict/Pydantic (AgentState)                     │
│  Checkpointer: MemorySaver (thread_id)                      │
└───────────────┬─────────────────────────────┬───────────────┘
                │                             │
                ▼                             ▼
┌──────────────────────────┐   ┌──────────────────────────────┐
│   LangChain Tools        │   │      LLM (structured out)    │
│  @tool search_jobs       │   │  - clarity decision          │
│  @tool salary_histogram  │   │  - search plan               │
│  - httpx + Adzuna API    │   │  - batch extraction          │
│  - retries/backoff       │   │  - final brief (Pydantic)    │
│  - normalize/dedupe      │   └──────────────────────────────┘
└──────────────────────────┘
                │
                ▼
        ┌──────────────┐
        │  Adzuna API  │
        └──────────────┘
```

### 6.2 Typed Graph State (AgentState)

```python
class AgentState(TypedDict):
    # Input
    request: HiringRequest            # role, location, seniority?, work_mode?, currency?, notes?
    # HITL
    clarification_questions: list[str]
    clarification_answers: dict[str, str]
    is_clear: bool
    # Planning
    search_plan: SearchPlan           # title_variants, location_query, country, max_days_old, target_count
    broaden_attempts: int             # 0..2
    # Data
    raw_postings: list[JobPosting]    # normalized
    deduped_postings: list[JobPosting]
    fetch_errors: list[str]
    # Analysis
    batch_analyses: list[BatchAnalysis]
    market_stats: MarketStats         # deterministic aggregates
    # Output
    brief: MarketBrief                # Pydantic-validated final output
    run_notes: list[str]
```

**Key Pydantic models:**
- `HiringRequest` — role, location, seniority, work_mode, currency, raw_text.
- `ClarityDecision` — `is_clear: bool`, `questions: list[str]` (max 3), `reason`.
- `SearchPlan` — title_variants, location_query, country_code, max_days_old, target_postings, salary_filters.
- `JobPosting` — id, title, company, location, created, salary_min/max, salary_currency, salary_period, description_snippet, redirect_url, source.
- `BatchAnalysis` — skills (canonical + raw), salary observations, employer counts, seniority signals.
- `MarketBrief` — summary, insights[{text, confidence, evidence_count, evidence_basis}], recommendations{title, salary_band, top_skills}, hiring_outlook{label, reason}, run_notes.

### 6.3 Graph Nodes & Routing

| Node | Responsibility | Type |
|---|---|---|
| `intake` | Parse/normalize request into state | deterministic |
| `clarify_router` | Decide clear vs ambiguous | LLM structured output + conditional edge |
| `clarify` | Ask 1–3 questions, `interrupt()`, merge answers on resume | HITL |
| `plan_search` | Produce `SearchPlan` | LLM structured output |
| `fetch_postings` | Call Adzuna tool(s), normalize, dedupe | tool-calling + Python |
| `evaluate_sufficiency` | Enough relevant postings? | conditional edge (deterministic rule) |
| `broaden_search` | Widen titles/location/date window (max 2) | LLM/deterministic |
| `analyze_market` | Batch postings, extract signals, merge stats | LLM + Python aggregation |
| `write_brief` | Produce final `MarketBrief` + render MD/JSON | LLM structured output + renderer |

**Conditional edges (the two required decisions):**
1. `clarify_router`: `is_clear == true` -> `plan_search`; else -> `clarify` -> `plan_search`.
2. `evaluate_sufficiency`: `enough_postings OR broaden_attempts >= 2` -> `analyze_market`; else -> `broaden_search` -> `fetch_postings`.

### 6.4 Data Flow & Batching
- Fetch up to target N postings (e.g., 100–300) across title variants/pages.
- Normalize: currency, period (hourly/daily/monthly -> annual equivalent), location fields, posted date.
- Dedupe key: `job_id` else `normalized(title)+company+normalized(location)+date_bucket`.
- If `len(deduped_postings) > 200`: chunk into batches of 50–75 postings; analyze each batch (optionally via `Send` for parallel map); merge deterministically.
- Skill canonicalization: lowercase, strip punctuation, alias map (`postgres`/`postgresql`, `js`/`javascript`, `py`/`python`, `aws`/`amazon web services`, etc.) + LLM-suggested canonical forms reconciled in code.

### 6.5 API / Runner Design
- **CLI (must work):** `python -m app.run --request "Engineer, Texas"` prints questions if paused; `--resume <thread_id> --answers answers.json` resumes; outputs brief paths.
- **Minimal Web UI (good-to-have):** FastAPI endpoints:
  - `POST /runs` -> start run, returns `thread_id` + status (paused/completed) + questions/brief.
  - `POST /runs/{thread_id}/resume` -> resume with answers.
  - `GET /runs/{thread_id}` -> fetch status/brief.
  Single static HTML page polls/displays questions and renders the Markdown brief.

### 6.6 File/Repo Structure (planned)

```text
joveo-talent-scout/
  app/
    __init__.py
    main.py                 # FastAPI app (optional UI)
    run.py                  # CLI entrypoint
    graph.py                # StateGraph definition & compilation
    state.py                # AgentState, reducers
    schemas.py              # Pydantic models
    nodes/
      intake.py
      clarify.py
      plan.py
      fetch.py
      analyze.py
      brief.py
    tools/
      adzuna.py             # @tool definitions + client
    services/
      normalize.py          # dedupe, salary normalization, skill canonicalization
      stats.py              # deterministic aggregates (median, IQR, counts)
      render.py             # brief.json + brief.md rendering
    prompts/
      clarify.py
      plan.py
      analyze.py
      brief.py
  samples/
    clear_data_analyst_bangalore/
      request.json
      brief.json
      brief.md
      run_notes.json
    ambiguous_engineer_texas/
      request.json
      clarifications.json
      brief.json
      brief.md
      run_notes.json
  tests/
    test_normalize.py
    test_stats.py
    test_routing.py
  .env.example
  .gitignore
  README.md
  requirements.txt (or pyproject.toml)
  WRITEUP.md
```

---

## 7. Trade-offs and How to Solve Them

| Trade-off | Options Considered | Decision | How to Solve / Mitigate |
|---|---|---|---|
| **LLM extracts numbers vs deterministic math** | Let LLM compute medians/ranges vs compute in Python | **Python computes stats** | LLM extracts per-posting structured fields; Python calculates median, IQR (p25–p75), counts, disclosure rate. Prevents hallucinated numbers. |
| **Single big prompt vs batched analysis** | One call with all postings vs chunked batches | **Batched** | Chunk postings (50–75/batch). Merge in code. Keeps within context window and handles >200 postings (required edge case). |
| **Adzuna vs other APIs** | Adzuna / JSearch / Remotive / USAJobs | **Adzuna primary** | Adzuna is recommended, free key, has salary/location data. Wrap behind a tool interface so provider can be swapped. Handle missing fields gracefully. |
| **MemorySaver vs persistent checkpointer** | MemorySaver (in-memory) vs SQLite/Postgres | **MemorySaver for MVP**, SQLite optional | Meets the minimum bar. Same thread_id resume works for demo. Document upgrade path; optionally add SqliteSaver. |
| **CLI-only vs web UI** | CLI only (faster) vs full web app | **CLI first, minimal web UI second** | CLI guarantees the core works. Add a thin FastAPI + static HTML page for the "good-to-have" pause UX without frontend complexity. |
| **Strict clarify pause vs always pause** | Always ask questions vs only when ambiguous | **Pause only when ambiguous** | Router uses a structured `ClarityDecision`. Clear requests go straight through (required sample). Ambiguous ones trigger interrupt. |
| **Aggressive broadening vs bounded retries** | Retry until enough vs cap retries | **Max 2 broaden retries** | Prevents infinite loops/cost blowups. After 2, continue with what we have and explicitly note limitation in brief/run notes. |
| **Skill extraction by LLM vs keyword list** | Fixed taxonomy vs LLM extraction | **LLM extraction + canonicalization map** | LLM handles unseen skills; deterministic alias map merges variants (Postgres/PostgreSQL, JS/JavaScript). Count once per posting. |
| **Real-time accuracy vs API limits/cost** | Many API calls vs capped calls | **Capped, cached per run** | Limit pages/title variants; backoff on 429/5xx; cache responses in-run; log fetch errors in run notes. |
| **Hourly vs annual salary mixing** | Drop non-annual vs normalize | **Normalize to annual (configurable)** | Convert hourly (x 2080), daily (x 260), monthly (x 12). Record assumption in run notes. Exclude outliers only with transparent rule. |
| **Model cost/latency vs quality** | Big model everywhere vs mixed | **Small model for extraction, strong for brief (configurable)** | Use cheaper model for batch extraction; stronger model for planning/brief. Fallback on malformed output. |
| **Over-engineering extras vs solid core** | Many stretch features vs working must-haves | **Core first** | Prioritize: graph+state, interrupt/resume, tool calling, structured brief, edge cases, samples, README, write-up. Add Send/Store/UI only after core is stable. |

**Key risk mitigations:**
- **API rate limit/timeout:** exponential backoff, max retries per request, graceful partial results, surface errors in run notes.
- **Too few postings:** broaden twice (wider title set, drop seniority, expand date window/location radius) then proceed with Low confidence.
- **Messy salary data:** compute disclosure rate; only report range when enough data points; otherwise mark compensation insight Low confidence.
- **LLM malformed output:** `with_structured_output` + validation retry (max 2) + fallback model; never crash the run.
- **Ambiguous/vague clarifying answer:** accept answer, proceed with best-effort assumptions, record assumptions in run notes.

---

## 8. Step-wise Plan to Implement

### Phase 0 — Setup (Day 1, first 1–2 hours)
1. Create repo structure (`app/`, `samples/`, `tests/`, `prompts/`).
2. Add `pyproject.toml` / `requirements.txt`, `.env.example` (`OPENAI_API_KEY=`, `ADZUNA_APP_ID=`, `ADZUNA_APP_KEY=`, `ADZUNA_COUNTRY=us`, `MODEL_NAME=`), and `.gitignore` (`.env`, `__pycache__`, `.venv`).
3. Smoke-test Adzuna API with a small script/notebook-like CLI call (confirm key works, understand response shape).
4. Decide default model and confirm structured-output support.

### Phase 1 — Core Graph Skeleton (Day 1)
5. Define Pydantic schemas in `schemas.py` (`HiringRequest`, `ClarityDecision`, `SearchPlan`, `JobPosting`, `MarketStats`, `MarketBrief`, etc.).
6. Define `AgentState` in `state.py` with clear field-by-field comments.
7. Implement `intake` node (parse raw request into `HiringRequest`).
8. Implement `clarify_router` node using LLM structured output (`ClarityDecision`).
9. Implement `clarify` node with `interrupt()` payload (questions + context) and resume handling that merges answers into state.
10. Wire graph in `graph.py`: `START -> intake -> clarify_router -> (clarify | plan_search) -> ... -> END` with `MemorySaver` checkpointer and `compile()`.
11. Build a CLI runner that supports: start run (prints questions if interrupted) and resume by `thread_id` with answers.
12. **Checkpoint:** run an ambiguous prompt ("Engineer, Texas") and confirm it pauses and resumes correctly on the same thread.

### Phase 2 — Real Data Fetch (Day 1–2)
13. Implement Adzuna client (`tools/adzuna.py`) with httpx, timeout, retries/backoff, and error handling.
14. Expose `search_jobs` as a LangChain `@tool` with clear docstring/schema.
15. Implement `plan_search` node (LLM produces `SearchPlan` with title variants, country, date range).
16. Implement `fetch_postings` node: execute planned/tool calls, normalize postings into `JobPosting`, dedupe.
17. Implement `evaluate_sufficiency` deterministic router (threshold, e.g. < 20 relevant).
18. Implement `broaden_search` node (max 2 attempts): broaden title variants / relax seniority / expand date range/location; log each attempt.
19. **Checkpoint:** run a clear prompt ("Data Analyst, Bangalore") end-to-end to fetch real postings and see deduped count.

### Phase 3 — Analysis & Brief (Day 2)
20. Implement normalization utilities: salary period conversion, currency handling, date parsing, skill canonicalization.
21. Implement deterministic stats in `services/stats.py` (median, p25/p75, disclosure rate, top employers, recency, skill frequencies once-per-posting).
22. Implement `analyze_market` node: batch postings (>200 => chunks), LLM structured extraction per batch, merge into `MarketStats`.
23. Define confidence rules in code (thresholds above) and compute confidence per insight.
24. Implement `write_brief` node: LLM produces `MarketBrief` (Pydantic) using computed stats + evidence; validate.
25. Implement renderer to output `brief.json` and `brief.md` (human-readable, includes evidence counts/confidence/outlook/run notes).
26. **Checkpoint:** generate a full brief for the clear sample; verify every number traces to postings/stats.

### Phase 4 — Robustness & Edge Cases (Day 2–3)
27. Handle >200 postings with batching (and optionally `Send` for parallel batch analysis).
28. Handle few/no postings: broaden twice, then produce Low-confidence brief with explicit limitation.
29. Handle vague clarification answers: store as-is, add assumption notes, proceed.
30. Handle missing/inconsistent salary: normalize units, compute disclosure rate, avoid fake precision.
31. Handle API failures (429/timeout/5xx): retry with backoff, partial results allowed, errors recorded in `run_notes`.
32. Add structured-output retry/fallback on validation failure.
33. Add tests for dedupe, salary normalization, stats, and routing decisions.

### Phase 5 — Good-to-Have Enhancements (Day 3, only if core is solid)
34. Add minimal FastAPI + static HTML UI for submit/pause/resume/display brief.
35. (Optional) Add second pause: approve/edit search plan before fetching (another `interrupt()`).
36. (Optional) Use `Send` for parallel batch analysis.
37. (Optional) Add LangGraph `Store` to remember user preferences (currency/country) across runs.
38. (Optional) Deploy (Render/Railway/Fly.io) and verify the public link.

### Phase 6 — Deliverables & Submission (Day 3)
39. Create two sample runs in `samples/`:
    - `clear_data_analyst_bangalore` (no pause) — include request, brief.json, brief.md, run notes.
    - `ambiguous_engineer_texas` (pause) — include request, clarifications, brief.json, brief.md, run notes.
40. Write `README.md`: what it does, architecture diagram, setup, `.env` config, how to run CLI/UI, how to resume a paused run, sample runs, known limitations.
41. Ensure `.env.example` is complete and **no secrets** are committed; confirm repo is public-safe.
42. Write 1-page write-up (`WRITEUP.md` / Google Doc): architecture & state rationale, HITL pause/resume, failure modes (honest), what’s next.
43. Record 2–3 min demo walkthrough (screen + voice): show graph/code, run ambiguous case live, show pause/resume, show final brief, explain key decisions.
44. Final check against assessment rubric: graph/state clarity, HITL correctness, traceable output, structured output, README quality, honest write-up.
45. Submit: GitHub repo link, write-up link, demo walkthrough link (and optional live/demo video link).

---

## 9. Definition of Done (Checklist)

- [ ] LangGraph `StateGraph` with typed `AgentState` (explainable field-by-field)
- [ ] `interrupt()` pause for ambiguous requests; resumes with `Command(resume=...)`
- [ ] `MemorySaver` checkpointer; same `thread_id` resume works
- [ ] Conditional edges for: clarify-or-skip AND enough-or-broaden (max 2)
- [ ] Adzuna exposed as LangChain `@tool`, model-bound tool calling
- [ ] Brief produced as Pydantic-validated structured output (JSON + Markdown)
- [ ] Handles: >200 postings, few postings, vague input/answer, missing salary, API errors
- [ ] Two sample runs in `samples/` (clear + ambiguous)
- [ ] `README.md`, `.env.example`, no secrets, public repo
- [ ] 1-page write-up + 2–3 min demo walkthrough

---

## 10. Notes / Assumptions

- Default market/country mapping will be inferred from location (e.g., Bangalore -> India/`in`, Texas -> US/`us`) and confirmed during clarification when ambiguous.
- Salary will be normalized to an annual figure in the requested/local currency when possible; conversions/assumptions will be logged in run notes.
- "Relevant postings" will be filtered by title/location match heuristics to avoid counting unrelated roles.
- The agent will prefer traceable, conservative claims over flashy but unsupported numbers. 
