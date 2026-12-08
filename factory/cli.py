"""CLI entry point (Phase 1 stub; expanded in later phases)."""

from __future__ import annotations

import typer

app = typer.Typer(help="Small Software Factory — turn a GitHub issue into a reviewed PR.")


@app.command()
def version() -> None:
    """Print the factory version."""
    from factory import __version__

    typer.echo(f"small-software-factory {__version__}")


if __name__ == "__main__":
    app()
