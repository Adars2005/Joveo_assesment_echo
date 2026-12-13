# Talent Market Scout Agent

A human-in-the-loop LangGraph agent that turns a free-form hiring request
(“Data Analyst, Bangalore”, “Engineer, Texas”) into an evidence-backed market
brief — demand, pay, top skills, and one hiring outlook — with every number
traceable to counted job postings.

**Live demo:** https://where-is-capital.vercel.app · **Repo:** https://github.com/Adars2005/Joveo_assesment_echo

## What it does

1. **Intake** — parses role/location (LLM structured output, deterministic fallback).
2. **Clarify (HITL)** — if the request is ambiguous, the graph calls
   `interrupt()` with 1–3 targeted questions and pauses. Resume with
   `Command(resume=...)` on the same `thread_id` (`MemorySaver` checkpointer).
   Clear requests skip the pause entirely.
3. **Plan (+ approval pause)** — LLM `SearchPlan` (title variants, location query, country, date window). A second HITL pause (`plan_approval`) lets the user approve/edit the plan before fetching when it was fallback-generated (`PLAN_APPROVAL_MODE=auto`, default) or always (`always`); `off` disables it.
   Preferences (currency/work mode/country) are remembered across runs via LangGraph **Store** and re-applied when unspecified.
4. **Fetch** — model-bound LangChain `@tool` `search_jobs` calls SerpApi Google Jobs (primary, `next_page_token` pagination), falling back to the Adzuna API automatically;
   postings are normalized and deduped. If results are thin (<15), a
   **broaden** node widens the search — max 2 attempts — then proceeds anyway.
5. **Analyze** — postings are batched (60/batch) and analyzed **in parallel via LangGraph `Send`** (fan-out dispatch → per-batch LLM branches → merge barrier; first 5 batches LLM-analyzed, deterministic stats always cover all postings, so >200 is safe). Python computes the
   ground truth: counts, unique employers, recency, salary median/P25–P75,
   disclosure rate, skill frequency (once per posting, canonicalized aliases).
6. **Brief** — Pydantic-validated `MarketBrief` (LLM, with deterministic
   fallback) rendered to `brief.json` + `brief.md` + `brief.pdf`, with confidence tags
   (High ≥50 / Medium 15–49 / Low <15 postings; compensation also needs
   disclosure thresholds) and exactly one outlook
   (Favourable / Competitive / Hard to fill) with a metric-grounded reason.

```text
START → intake → clarify_router ──clear──► plan → plan_approval ─► fetch ──enough──► analyze_dispatch ─Send fan-out─► analyze_batch ×N ─► analyze_merge → write_brief → END
                      │                                      ▲          │
                      └──ambiguous──► clarify (interrupt)    │          │
                                          │                  broaden ◄┘ (max 2, if <15 postings)
                                          └─ Command(resume) ┘        (plan_approval may also interrupt: approve/edit)
```

## Quick start (setup)

```bash
pip install -r requirements.txt
cp .env.example .env   # add OPENROUTER_API_KEY (+ OPENROUTER_MODEL=openrouter/free) and ADZUNA_APP_ID/KEY
```

### Web UI (recommended demo)

```bash
py -m uvicorn app.main:app --host 127.0.0.1 --port 8000
# open http://127.0.0.1:8000
```

Pages (all connected, bottom nav): **Home** (recent runs, popular searches) ·
**Scout** (intake form, agent-step checklist, pause/resume questions) ·
**Brief** (segmented Brief/Evidence/Postings/JSON tabs, outlook, insights with
confidence badges, salary P25–P75 bar, skill bar chart, downloads) ·
**Samples** (bundled sample runs + API/demo status).

Try: `Data Analyst, Bangalore` (runs straight through), then `Engineer, Texas`
(pauses, asks 2 questions, resumes) — answers like “Software Engineer” / “Austin”.

### CLI

```bash
py -m app.run run --request "Data Analyst, Bangalore"
py -m app.run run --request "Engineer, Texas"   # prompts for answers, resumes in-process
```

> Note: `MemorySaver` is in-process, so CLI resume prompts happen in the same
> process/session. The web server keeps one graph+checkpointer for all requests.

## API

| Endpoint | Description |
|---|---|
| `GET /api/health` | LLM (OpenRouter) / SerpApi / Adzuna configured? demo mode? |
| `POST /api/runs` | Start run → `{status: paused\|completed, thread_id, interrupt?, state}` |
| `POST /api/runs/{thread_id}/resume` | Resume paused run with clarified answers |
| `GET /api/runs/{thread_id}` | Run state |
| `GET /api/runs/{thread_id}/brief.json` / `brief.md` | Download brief |
| `POST /api/export/pdf` | Render current brief (live or sample) as downloadable PDF (UI’s Export ▾ button) |
| `GET /api/samples` | Bundled sample briefs for the Samples page |

## Offline / demo mode (no keys)

With no LLM (OpenRouter) or jobs-API keys the pipeline still completes end-to-end:
deterministic fallbacks are used for intake/clarify/plan/brief, and — only
when SerpApi/Adzuna return no live postings — labelled `demo-fixture` postings are
used (`USE_DEMO_DATA=false` disables). Every such run records this explicitly
in `run_notes`, so a demo brief is never mistaken for live evidence. Set real
keys in `.env` (`SERPAPI_API_KEY` primary, `ADZUNA_*` fallback, `OPENROUTER_API_KEY`) for live behaviour.

## Sample runs

´samples/clear_data_analyst_bangalore/` — no pause (28 postings, median
₹16,00,000, outlook Favourable).
´samples/ambiguous_engineer_texas/` — paused with 2 questions, resumed to
Software Engineer · Austin (26 postings, median $160,000, outlook Favourable).

Each folder: `request.json`, `clarifications.json` (ambiguous only),
`search_plan.json`, `market_stats.json`, `brief.json`, `brief.md`, `brief.pdf`, `run_notes.json`.

> The bundled samples were generated offline (demo-fixture postings, see run
> notes). Re-run with real keys to regenerate them from live SerpApi/Adzuna data.

## Tests

```bash
py -m pytest tests -q   # dedupe, salary normalization, skill canonicalization, stats/confidence, routing
```

## Repo layout

```text
app/graph.py        StateGraph + MemorySaver + conditional edges
app/state.py        AgentState (typed dict, field-by-field)
app/schemas.py      Pydantic models (HiringRequest, ClarityDecision, SearchPlan, JobPosting, MarketBrief…)
app/nodes/          intake, clarify (interrupt), plan, fetch (tool loop), broaden, analyze (batched), brief
app/tools/adzuna.py LangChain @tool search_jobs (httpx, retries/backoff)
app/services/       llm (OpenRouter-only via OPENROUTER_API_KEY/MODEL), normalize (dedupe/salary/skills), stats (deterministic),
                    render (md/json + confidence), runner (start/resume/artifacts), demo_data (offline fallback)
app/run.py          Typer CLI
app/main.py         FastAPI API + static UI
static/index.html   Single-page UI (Nova/MindFlow-inspired design)
samples/  tests/  plan.md  WRITEUP.md  DEMO.md
```

## Known limitations

- Checkpointer defaults to in-memory `MemorySaver` (server restart loses paused runs). Set `CHECKPOINTER=sqlite` + `CHECKPOINT_DB_PATH` for durable local threads. On Vercel serverless, a cold start between pause and resume can still lose the thread (per-instance storage) — clear runs and exports are unaffected.
- Skill extraction from descriptions uses a keyword taxonomy + alias map; the LLM
  batch analysis supplements it when a model is configured.
- Salary is normalized to annual (hourly×2080, daily×260, monthly×12, weekly×52); currency conversion is not performed.
- Relevance is title/location heuristic based; no embedding reranking.
- Google Jobs (SerpApi) has no coverage for some countries (validated: New Zealand returns zero results for any title, and `gl=nz` is rejected). For those markets the agent correctly reports no evidence — add Adzuna keys and the same dispatcher falls back to Adzuna, which covers NZ.
