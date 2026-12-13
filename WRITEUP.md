# Talent Market Scout Agent — 1-Page Write-Up

## Problem
CSMs answer the same three questions at the start of every hiring campaign —
*how competitive is this role here, what should we pay, which skills should lead
the JD?* — manually, slowly, and without traceable evidence. The fix must be
fast, consistent, and defensible to a client.

## Idea
A LangGraph agent that accepts a free-form request, pauses only when it is
genuinely ambiguous, fetches real postings with a jobs-API tool, and produces a
structured brief whose every number is computed in Python from counted postings.

## Architecture & state rationale
`StateGraph`: `intake → clarify_router → (clarify | plan) → fetch ⇄ broaden
(max 2) → analyze → brief`. `AgentState` (TypedDict) mirrors the data flow:
request → clarification Q&A → search plan + broaden attempts → raw/deduped
postings + fetch errors → batch analyses + deterministic `market_stats` → brief
+ markdown + run notes. Two conditional edges encode the two real decisions:
*clear-or-ask* and *enough-or-broaden*. `MemorySaver` on a `thread_id` makes
pause/resume exact: `interrupt()` in the clarify node, `Command(resume=...)`
in the runner/UI. All logic-driving LLM outputs are Pydantic models via
`with_structured_output` (`ClarityDecision`, `SearchPlan`, `BatchAnalysis`,
`MarketBrief`); fetch is a model-bound `@tool` (`search_jobs`, SerpApi Google Jobs via httpx with `next_page_token` pagination, Adzuna as automatic fallback — one normalized posting shape behind a dispatcher)
with retries/backoff), with a deterministic direct-fetch fallback.

Key stance: **the LLM extracts, Python counts.** Medians, P25–P75, disclosure
rate, employer and skill counts are deterministic code over deduped postings
(skill counted once per posting, alias-canonicalized). Confidence is rule-based
(High ≥50 postings; Medium 15–49; Low <15; compensation additionally gated on
salary-disclosure ≥50%/20%), and the outlook is exactly one of
Favourable/Competitive/Hard to fill with a metric-grounded reason. Analysis is
batched (60/batch) so >200 postings stay within context; stats always cover all
postings even if only the first batches get LLM analysis.

## Failure modes (honest)
- **No/thin data:** broaden twice (wider titles, 30→90-day window), then brief
  with Low confidence and an explicit limitation note — never loop forever.
- **Messy pay:** hourly/monthly salaries are annualized (×2080/×260/×12) and
  disclosed in run notes; sparse disclosure ⇒ no fake band.
- **API/LLM failures:** retries with backoff; every node has a deterministic
  fallback, so a run degrades to a weaker-but-real brief instead of crashing.
  Missing SerpApi/Adzuna keys ⇒ labelled `demo-fixture` postings (see run notes), so
  the demo is honest offline and live with keys.
- **Vague answers:** merged best-effort via LLM (or keyword fallback), recorded
  as assumptions in run notes.
- **Checkpointer:** default MemorySaver loses paused threads on restart;
  `CHECKPOINTER=sqlite` makes local threads durable. On serverless a cold
  start between pause and resume can still drop the thread (per-instance
  storage) — clear runs/exports unaffected.
- **Provider coverage:** Google Jobs (SerpApi) has no NZ coverage (validated
  live: any Auckland title returns zero; `gl=nz` is rejected). The agent
  reports honest zero evidence; Adzuna fallback covers NZ when keyed.

## What's next
Embedding-based relevance filtering (current title-token heuristic is
deliberately conservative); multi-currency conversion; a managed Postgres
checkpointer + Store backend for multi-instance serving; `Send` is already
used for batch fan-out — next would be streaming partial results to the UI.
Core first — graph, HITL, tool calling, structured output, samples — was the
priority throughout and remains the submission's strength.
