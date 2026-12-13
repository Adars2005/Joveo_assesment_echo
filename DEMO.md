# Demo Walkthrough (2–3 minutes)

## Setup (30s)
```bash
pip install -r requirements.txt
cp .env.example .env   # optional: add OPENROUTER_API_KEY (free models OK) + ADZUNA_APP_ID/KEY for live data
py -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```
Open http://127.0.0.1:8000 — note the API status on Home (“Demo-data mode” without
keys vs live data with keys).

## Script
1. **Welcome → Get Started.** Point out the design language (violet/lavender,
   pill buttons, bottom nav) and the four connected pages: Home, Scout, Brief, Samples.
2. **Clear run (≈40s).** Home → chip “Data Analyst · Bangalore” → Run Scout.
   No pause. Land on Brief: 28 postings, median ₹16,00,000 (P25–P75 band),
   outlook **Favourable**, insights tagged Medium with evidence counts.
   Flip to **Evidence** tab: salary bar, skill bar chart (% of postings),
   top employers, run notes showing exactly how numbers were produced.
3. **Ambiguous run (≈60s).** Scout → chip “Engineer · Texas” → Run Scout.
   The agent **pauses** (agent-steps checklist shows Clarify pending).
   Answer “Software Engineer” and “Austin” → Resume. Brief appears:
   Software Engineer · Austin, median $160,000. Mention: same `thread_id`,
   `interrupt()` → `Command(resume=...)`, `MemorySaver`.
4. **Under the hood (≈30s).** Show `app/graph.py` (two conditional edges),
   `app/nodes/clarify.py` (`interrupt`), `app/tools/adzuna.py` (`@tool`),
   `docs`: use the single **Export ▾** button on the Brief tab (PDF / Markdown / JSON).
5. **Samples (≈20s).** Samples tab → open either bundled run. Artifacts live in
   `samples/<run>/` (request, clarifications, plan, stats, brief.json/md, run notes).

## Honest talking points
- Numbers are Python-computed; the LLM extracts/plans/writes prose.
- Broaden caps at 2 retries; thin data ⇒ Low confidence + explicit limitation.
- Without keys, runs use labelled demo-fixture postings (run notes say so);
  add keys to `.env` (SERPAPI_API_KEY primary) and re-run for live evidence.
- CLI equivalent: `py -m app.run run --request "Engineer, Texas"`.
