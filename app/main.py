from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.services.runner import get_run_state, resume_run, start_run

load_dotenv()

ROOT = Path(__file__).resolve().parents[1]
STATIC_DIR = ROOT / "static"

app = FastAPI(title="Talent Market Scout Agent", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# In-memory run cache for UI convenience
RUNS: dict[str, dict[str, Any]] = {}


class StartRunRequest(BaseModel):
    request_text: str = Field("", description="Free-form hiring request")
    role: str = ""
    location: str = ""
    seniority: str = ""
    work_mode: str = ""
    currency: str = ""


class ResumeRequest(BaseModel):
    answers: dict[str, str] | list[dict[str, str]] | str


def _compose_request_text(payload: StartRunRequest) -> str:
    if payload.request_text.strip():
        return payload.request_text.strip()
    parts = [payload.role.strip(), payload.location.strip()]
    details = []
    if payload.seniority.strip():
        details.append(payload.seniority.strip())
    if payload.work_mode.strip():
        details.append(payload.work_mode.strip())
    if payload.currency.strip():
        details.append(f"currency {payload.currency.strip()}")
    # Comma-join everything (no parentheses): the heuristic intake fallback
    # splits on commas, and "(intern, Remote)" used to corrupt the location
    # into "Hyderabad (intern" -> SerpApi HTTP 400 unsupported location.
    all_parts = [p for p in parts if p] + details
    return ", ".join(all_parts).strip()


def _slim_state(state: dict[str, Any]) -> dict[str, Any]:
    # keep UI-useful fields only
    keys = [
        "thread_id", "status", "request", "clarification_questions", "clarification_answers",
        "search_plan", "market_stats", "brief", "brief_markdown", "run_notes", "fetch_errors",
        "broaden_history", "broaden_attempts", "artifact_dir", "interrupt",
    ]
    out = {k: state.get(k) for k in keys if k in state}
    # include a small postings summary
    postings = state.get("deduped_postings") or []
    out["postings_count"] = len(postings)
    out["sample_postings"] = [
        {
            "title": p.get("title"),
            "company": p.get("company"),
            "location": p.get("location"),
            "created": (p.get("created") or "")[:10],
            "salary_min": p.get("salary_min"),
            "salary_max": p.get("salary_max"),
            "salary_currency": p.get("salary_currency"),
            "redirect_url": p.get("redirect_url"),
        }
        for p in postings[:8]
    ]
    return out


@app.get("/api/health")
@app.get("/health")
def health():
    import os

    from app.services.demo_data import demo_enabled
    from app.services.llm import fast_mode
    from app.tools.serpapi import serpapi_keys

    return {
        "ok": True,
        "llm_provider": "openrouter",
        "llm_model": os.getenv("OPENROUTER_MODEL") or os.getenv("MODEL_NAME") or "openrouter/free",
        "llm_configured": bool(os.getenv("OPENROUTER_API_KEY")),
        "jobs_provider": "serpapi" if serpapi_keys() else "adzuna",
        "serpapi_configured": bool(serpapi_keys()),
        "serpapi_keys_count": len(serpapi_keys()),
        "adzuna_configured": bool(os.getenv("ADZUNA_APP_ID") and os.getenv("ADZUNA_APP_KEY")),
        "demo_data_enabled": demo_enabled(),
        "fast_mode": fast_mode(),
    }


@app.get("/api/samples")
def list_samples():
    """Return bundled sample briefs (clear + ambiguous) for the Samples page."""
    samples_dir = ROOT / "samples"
    out = []
    if samples_dir.exists():
        for folder in sorted(p for p in samples_dir.iterdir() if p.is_dir()):
            brief_file = folder / "brief.json"
            md_file = folder / "brief.md"
            if not brief_file.exists():
                continue
            try:
                brief = json.loads(brief_file.read_text(encoding="utf-8"))
            except Exception:
                continue
            req = {}
            clar = {}
            req_file = folder / "request.json"
            clar_file = folder / "clarifications.json"
            if req_file.exists():
                try:
                    req = json.loads(req_file.read_text(encoding="utf-8"))
                except Exception:
                    pass
            if clar_file.exists():
                try:
                    clar = json.loads(clar_file.read_text(encoding="utf-8"))
                except Exception:
                    pass
            stats = {}
            stats_file = folder / "market_stats.json"
            if stats_file.exists():
                try:
                    stats = json.loads(stats_file.read_text(encoding="utf-8"))
                except Exception:
                    pass
            out.append(
                {
                    "name": folder.name,
                    "request": req,
                    "clarifications": clar,
                    "brief": brief,
                    "stats": stats,
                    "markdown": md_file.read_text(encoding="utf-8") if md_file.exists() else "",
                }
            )
    return {"samples": out}


@app.post("/api/runs")
def create_run(payload: StartRunRequest):
    text = _compose_request_text(payload)
    if not text:
        raise HTTPException(status_code=400, detail="Please provide a hiring request (role + location).")
    # Structured-field submissions (web form) skip the intake LLM parse entirely.
    fields = None
    if not payload.request_text.strip() and payload.role.strip() and payload.location.strip():
        fields = {
            "role": payload.role.strip(), "location": payload.location.strip(),
            "seniority": payload.seniority.strip() or None, "work_mode": payload.work_mode.strip() or None,
            "currency": payload.currency.strip() or None, "country_code": None,
        }
    try:
        result = start_run(text, request_fields=fields)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Run failed: {e}")
    state = result.get("state") or {}
    RUNS[result["thread_id"]] = state
    return {
        "status": result["status"],
        "thread_id": result["thread_id"],
        "interrupt": result.get("interrupt"),
        "artifact_dir": result.get("artifact_dir"),
        "state": _slim_state(state),
    }


@app.post("/api/runs/{thread_id}/resume")
def resume(thread_id: str, payload: ResumeRequest):
    answers = payload.answers
    # normalize list form [{question, answer}]
    if isinstance(answers, list):
        mapped = {}
        for item in answers:
            if isinstance(item, dict):
                q = item.get("question") or item.get("q") or ""
                a = item.get("answer") or item.get("a") or ""
                if q:
                    mapped[str(q)] = str(a)
        answers = mapped
    try:
        result = resume_run(thread_id, answers)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Resume failed: {e}")
    state = result.get("state") or {}
    RUNS[thread_id] = state
    return {
        "status": result["status"],
        "thread_id": thread_id,
        "interrupt": result.get("interrupt"),
        "artifact_dir": result.get("artifact_dir"),
        "state": _slim_state(state),
    }


@app.get("/api/runs/{thread_id}")
def get_run(thread_id: str):
    state = RUNS.get(thread_id) or get_run_state(thread_id)
    if not state:
        raise HTTPException(status_code=404, detail="Run not found")
    return {"thread_id": thread_id, "status": state.get("status", "unknown"), "state": _slim_state(state)}


@app.get("/api/runs/{thread_id}/brief.json")
def get_brief_json(thread_id: str):
    state = RUNS.get(thread_id) or get_run_state(thread_id)
    if not state or not state.get("brief"):
        raise HTTPException(status_code=404, detail="Brief not found")
    return JSONResponse(state["brief"])


@app.get("/api/runs/{thread_id}/brief.md")
def get_brief_md(thread_id: str):
    state = RUNS.get(thread_id) or get_run_state(thread_id)
    if not state or not state.get("brief_markdown"):
        raise HTTPException(status_code=404, detail="Brief not found")
    return PlainTextResponse(state["brief_markdown"], media_type="text/markdown")


class ExportPdfRequest(BaseModel):
    brief: dict = Field(default_factory=dict)
    stats: dict = Field(default_factory=dict)


@app.post("/api/export/pdf")
def export_pdf(payload: ExportPdfRequest):
    """Render the current brief (live run or sample) as a downloadable PDF."""
    from fastapi.responses import Response

    from app.services.export_pdf import render_pdf

    if not payload.brief:
        raise HTTPException(status_code=400, detail="No brief to export")
    pdf = render_pdf(payload.brief, payload.stats or None)
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": "attachment; filename=brief.pdf"})


@app.get("/")
def index():
    index_file = STATIC_DIR / "index.html"
    if not index_file.exists():
        return HTMLResponse("<h1>Talent Market Scout Agent</h1><p>Frontend not built.</p>")
    return FileResponse(index_file)


# Mount static after routes
if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
