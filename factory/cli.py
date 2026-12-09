"""CLI entry point.

Commands:
  ssf run ISSUE        start a factory run for a GitHub issue
  ssf resume THREAD    resume an interrupted run from its SQLite checkpoint
  ssf graph            print the workflow as Mermaid (paste into the README)
  ssf version
"""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path

import typer
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from .config import Settings
from .github_client import GitHubClient
from .graph import Deps, Runtime, build_factory_graph, initial_state
from .guardrails import Limits
from .tracing import Tracer

app = typer.Typer(
    help="Small Software Factory - turn a GitHub issue into a reviewed PR.",
    no_args_is_help=True,
)

CHECKPOINT_DB = Path("runs") / "checkpoints.sqlite"


def _make_deps(settings: Settings, tracer: Tracer, limits: Limits) -> Deps:
    github = GitHubClient(
        token=settings.github_token,
        repo_full_name=settings.github_repo,
        branch_prefix=settings.factory_branch_prefix,
    )
    return Deps(settings=settings, github=github, tracer=tracer, runtime=Runtime(), limits=limits)


def _checkpointer():
    CHECKPOINT_DB.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(CHECKPOINT_DB), check_same_thread=False)
    return SqliteSaver(conn)


def _show_interrupt(payload: dict) -> None:
    typer.secho("\n== approval required ==", fg=typer.colors.YELLOW, bold=True)
    typer.echo(f"branch: {payload.get('branch')}")
    test_result = payload.get("test_result") or {}
    typer.echo(f"tests : {'PASS' if test_result.get('passed') else 'FAIL'}")
    diff = payload.get("diff") or "(no changes)"
    typer.echo("---- diff ----")
    typer.echo(diff[:6000])


def _drive(graph, input_value, config, auto_approve: bool, max_interrupts: int = 10) -> dict:
    """Invoke the graph, answering approval interrupts until it finishes."""
    result = graph.invoke(input_value, config=config)
    for _ in range(max_interrupts):
        interrupts = result.get("__interrupt__") if isinstance(result, dict) else None
        if not interrupts:
            return result
        payload = interrupts[0].value if hasattr(interrupts[0], "value") else interrupts[0]
        _show_interrupt(payload if isinstance(payload, dict) else {})
        approved = auto_approve or typer.confirm("Approve and open the pull request?", default=False)
        result = graph.invoke(Command(resume={"approved": approved}), config=config)
    return result


@app.command()
def version() -> None:
    """Print the factory version."""
    from factory import __version__

    typer.echo(f"small-software-factory {__version__}")


@app.command()
def run(
    issue: int = typer.Argument(..., help="GitHub issue number"),
    auto_approve: bool = typer.Option(False, "--auto-approve", help="Skip the approval prompt"),
    max_turns: int = typer.Option(25),
    thread: str = typer.Option("", help="Thread id (for resuming later)"),
) -> None:
    """Run the factory on one issue."""
    settings = Settings.load()
    thread_id = thread or f"issue-{issue}-{int(time.time())}"
    tracer = Tracer(run_id=thread_id)
    deps = _make_deps(settings, tracer, Limits(max_turns=max_turns))
    graph = build_factory_graph(deps, checkpointer=_checkpointer())
    config = {"configurable": {"thread_id": thread_id}, "recursion_limit": 100}

    typer.echo(f"thread: {thread_id}")
    try:
        result = _drive(graph, initial_state(issue), config, auto_approve)
    finally:
        deps.runtime.stop()
    typer.echo(f"\nsummary: {result.get('summary') if isinstance(result, dict) else result}")


@app.command()
def resume(
    thread: str = typer.Argument(..., help="Thread id printed by `ssf run`"),
    auto_approve: bool = typer.Option(False, "--auto-approve"),
) -> None:
    """Resume an interrupted run from its checkpoint (sandbox is recreated)."""
    settings = Settings.load()
    tracer = Tracer(run_id=thread)
    deps = _make_deps(settings, tracer, Limits())
    graph = build_factory_graph(deps, checkpointer=_checkpointer())
    config = {"configurable": {"thread_id": thread}, "recursion_limit": 100}

    snapshot = graph.get_state(config)
    if not snapshot or not snapshot.values:
        typer.secho(f"no checkpoint for thread {thread}", fg=typer.colors.RED)
        raise typer.Exit(1)
    if not snapshot.next:
        typer.secho(f"thread {thread} already finished (no pending step)", fg=typer.colors.YELLOW)
        raise typer.Exit(0)
    typer.echo(f"resuming thread {thread} (next: {snapshot.next})")
    try:
        # Re-invoke the pending node: the approval interrupt re-fires and _drive answers it.
        result = _drive(graph, None, config, auto_approve)
    finally:
        deps.runtime.stop()
    typer.echo(f"\nsummary: {result.get('summary') if isinstance(result, dict) else result}")


@app.command()
def serve(
    port: int = typer.Option(8765),
    read_only: bool = typer.Option(False, "--read-only", help="Browse past runs only (deployable)"),
    data_dir: str = typer.Option("logs", help="Where traces/summaries are read from"),
) -> None:
    """Open the web UI in a browser (full mode locally, read-only when deployed)."""
    import uvicorn

    from .webapp import _load_settings_or_none, create_app

    settings = None if read_only else _load_settings_or_none()
    readonly = read_only or settings is None
    app_ = create_app(settings=settings, read_only=readonly, data_dir=data_dir)
    typer.echo(f"Serving on http://127.0.0.1:{port}  (read_only={readonly})")
    uvicorn.run(app_, host="127.0.0.1", port=port, log_level="warning")


@app.command()
def graph() -> None:
    """Print the workflow as Mermaid (for the README)."""
    settings = Settings.load()
    deps = _make_deps(settings, Tracer(run_id="graph"), Limits())
    compiled = build_factory_graph(deps)
    typer.echo(compiled.get_graph().draw_mermaid())


if __name__ == "__main__":
    app()
