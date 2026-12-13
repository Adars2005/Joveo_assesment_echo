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
    if result.get("interrupt"):
        console.print("[bold yellow]Paused — clarification needed:[/]")
        for i, q in enumerate(result["interrupt"].get("questions", []), 1):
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
    if result["status"] == "paused":
        questions = (result.get("interrupt") or {}).get("questions", [])
        answers: dict[str, str] = {}
        for q in questions:
            answers[q] = typer.prompt(q)
        result = resume_run(result["thread_id"], answers)
        _print_result(result)


@app.command()
def resume(thread_id: str, answers_json: str = typer.Option(..., "--answers", help='JSON dict, e.g. \'{"Which role?":"Software Engineer"}\'')):
    """Resume a paused run (note: MemorySaver is in-process, so use this within one session/service)."""
    answers = json.loads(answers_json)
    _print_result(resume_run(thread_id, answers))


if __name__ == "__main__":
    app()
