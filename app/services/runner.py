from __future__ import annotations

import json
import os
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from langgraph.types import Command

from app.graph import GRAPH
from app.services.render import render_json


ROOT = Path(__file__).resolve().parents[2]
SAMPLES_DIR = ROOT / "samples"


def _ensure_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)


def save_run_artifacts(state: dict, run_name: str | None = None) -> str:
    """Save brief and run artifacts to samples/<run_name>/ and return folder path."""
    thread_id = state.get("thread_id") or "run"
    req = state.get("request") or {}
    role = (req.get("role") or "role").lower().replace(" ", "_")[:40]
    loc = (req.get("location") or "location").lower().replace(" ", "_")[:40]
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    name = run_name or f"{role}_{loc}_{ts}"
    # sanitize
    name = "".join(c for c in name if c.isalnum() or c in ("-", "_"))[:80] or thread_id
    folder = SAMPLES_DIR / name
    _ensure_dir(folder)

    # request
    (folder / "request.json").write_text(json.dumps({
        "thread_id": thread_id,
        "raw_request": state.get("raw_request"),
        "request": req,
    }, indent=2, ensure_ascii=False), encoding="utf-8")

    # clarifications
    if state.get("clarification_questions") or state.get("clarification_answers"):
        (folder / "clarifications.json").write_text(json.dumps({
            "questions": state.get("clarification_questions") or [],
            "answers": state.get("clarification_answers") or {},
        }, indent=2, ensure_ascii=False), encoding="utf-8")

    # plan/stats
    if state.get("search_plan"):
        (folder / "search_plan.json").write_text(json.dumps(state.get("search_plan"), indent=2, ensure_ascii=False), encoding="utf-8")
    if state.get("market_stats"):
        (folder / "market_stats.json").write_text(json.dumps(state.get("market_stats"), indent=2, ensure_ascii=False), encoding="utf-8")

    # brief
    if state.get("brief"):
        (folder / "brief.json").write_text(render_json(state.get("brief")), encoding="utf-8")
    if state.get("brief_markdown"):
        (folder / "brief.md").write_text(state.get("brief_markdown"), encoding="utf-8")
    if state.get("brief"):
        try:
            from app.services.export_pdf import render_pdf

            (folder / "brief.pdf").write_bytes(render_pdf(state.get("brief"), state.get("market_stats")))
        except Exception:
            pass  # PDF is a bonus artifact; json/md remain the canonical outputs

    # run notes
    (folder / "run_notes.json").write_text(json.dumps({
        "thread_id": thread_id,
        "run_notes": state.get("run_notes") or [],
        "fetch_errors": state.get("fetch_errors") or [],
        "broaden_history": state.get("broaden_history") or [],
    }, indent=2, ensure_ascii=False), encoding="utf-8")

    return str(folder)


def _extract_interrupt(result: dict) -> dict | None:
    intr = result.get("__interrupt__")
    if not intr:
        return None
    # intr is usually a tuple/list of Interrupt objects
    item = intr[0] if isinstance(intr, (list, tuple)) and intr else intr
    value = getattr(item, "value", None)
    if value is None and isinstance(item, dict):
        value = item.get("value")
    if isinstance(value, dict):
        return value
    return {"message": str(value), "questions": []}


def start_run(raw_request: str, thread_id: str | None = None, run_name: str | None = None,
              request_fields: dict[str, Any] | None = None) -> dict[str, Any]:
    tid = thread_id or f"run_{uuid.uuid4().hex[:10]}"
    config = {"configurable": {"thread_id": tid}}
    initial = {
        "raw_request": raw_request,
        "run_notes": [],
        "broaden_attempts": 0,
        "fetch_errors": [],
        "thread_id": tid,
        "status": "running",
    }
    if request_fields and request_fields.get("role") and request_fields.get("location"):
        # Structured UI fields: intake uses them directly (no LLM parse call).
        initial["request"] = {**request_fields, "raw_text": raw_request}
    result = GRAPH.invoke(initial, config=config)
    interrupt_payload = _extract_interrupt(result)
    state = dict(result)
    state["thread_id"] = tid
    if interrupt_payload:
        state["status"] = "paused"
        state["interrupt"] = interrupt_payload
        return {"status": "paused", "thread_id": tid, "interrupt": interrupt_payload, "state": state}

    state["status"] = "completed"
    try:
        artifact_dir = save_run_artifacts(state, run_name=run_name)
    except OSError:
        artifact_dir = ""  # read-only FS (e.g. Vercel serverless): brief still returned in state
    state["artifact_dir"] = artifact_dir
    return {"status": "completed", "thread_id": tid, "state": state, "artifact_dir": artifact_dir}


def resume_run(thread_id: str, answers: dict[str, str] | str, run_name: str | None = None) -> dict[str, Any]:
    config = {"configurable": {"thread_id": thread_id}}
    resume_payload = answers
    result = GRAPH.invoke(Command(resume=resume_payload), config=config)
    interrupt_payload = _extract_interrupt(result)
    state = dict(result)
    state["thread_id"] = thread_id
    if interrupt_payload:
        state["status"] = "paused"
        state["interrupt"] = interrupt_payload
        return {"status": "paused", "thread_id": thread_id, "interrupt": interrupt_payload, "state": state}

    state["status"] = "completed"
    try:
        artifact_dir = save_run_artifacts(state, run_name=run_name)
    except OSError:
        artifact_dir = ""
    state["artifact_dir"] = artifact_dir
    return {"status": "completed", "thread_id": thread_id, "state": state, "artifact_dir": artifact_dir}


def get_run_state(thread_id: str) -> dict[str, Any] | None:
    config = {"configurable": {"thread_id": thread_id}}
    try:
        snap = GRAPH.get_state(config)
    except Exception:
        return None
    if not snap or not snap.values:
        return None
    vals = dict(snap.values)
    vals["thread_id"] = thread_id
    # detect pending interrupt
    interrupts = []
    if snap.tasks:
        for t in snap.tasks:
            if getattr(t, "interrupts", None):
                for intr in t.interrupts:
                    v = getattr(intr, "value", intr)
                    interrupts.append(v)
    if interrupts:
        vals["status"] = "paused"
        vals["interrupt"] = interrupts[0] if isinstance(interrupts[0], dict) else {"message": str(interrupts[0])}
    return vals
