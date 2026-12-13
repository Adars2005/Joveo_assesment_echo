from __future__ import annotations

import json

import typer
from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel

from app.services.runner import resume_run, start_run

app = typer.Typer(help="Talent Market Scout Agent — CLI runner (interactive pause/resume in one process).")
console = Console()


def _print_result(result: dict) -> None:
    console.print(Panel(f"thread_id: {result.get('thread_id')}\nstatus: {result.get('status')}", title="Run"))
    intr = result.get("interrupt") or {}
    if intr:
        if intr.get("type") == "plan_approval":
            console.print("[bold yellow]Paused — approve/edit the search plan:[/]")
            console.print(f"  plan: {intr.get('plan')}")
        else:
            console.print("[bold yellow]Paused — clarification needed:[/]")
            for i, q in enumerate(intr.get("questions", []), 1):
                console.print(f"  {i}. {q}")
    if result.get("artifact_dir"):
        console.print(f"[green]Artifacts saved to:[/] {result['artifact_dir']}")
    state = result.get("state") or {}
    if state.get("brief_markdown"):
        console.print(Markdown(state["brief_markdown"]))


@app.command()
def run(request: str = typer.Option(..., "--request", "-r", help="Free-form hiring request, e.g. 'Engineer, Texas'")):
    """Start a run; if it pauses for clarification, prompt and resume in-process."""
    result = start_run(request)
    _print_result(result)
    # Handle both pause types in a loop: clarify questions, then plan approval.
    for _ in range(4):
        if result["status"] != "paused":
            break
        intr = result.get("interrupt") or {}
        if intr.get("type") == "plan_approval":
            approve = typer.confirm("Approve this search plan?", default=True)
            if approve:
                payload: dict = {"approve": True}
            else:
                raw_edits = typer.prompt("Edits as JSON (blank to approve as-is)", default="")
                payload = {"approve": False, "edits": json.loads(raw_edits) if raw_edits.strip() else {}}
        else:
            payload = {q: typer.prompt(q) for q in intr.get("questions", [])}
        result = resume_run(result["thread_id"], payload)
        _print_result(result)


@app.command()
def resume(thread_id: str, answers_json: str = typer.Option(..., "--answers", help='JSON dict, e.g. \'{"Which role?":"Software Engineer"}\'')):
    """Resume a paused run (note: MemorySaver is in-process, so use this within one session/service)."""
    answers = json.loads(answers_json)
    _print_result(resume_run(thread_id, answers))


if __name__ == "__main__":
    app()
