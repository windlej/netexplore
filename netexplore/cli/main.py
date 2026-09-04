"""netexplore CLI entry point.

The full command set (snapshot, diff, history, vlans, topology, export, tui) is
implemented in M4+. This module only wires up the Typer app and a version command
so the console script resolves and `uv run netexplore` works from M0/M1.
"""

from __future__ import annotations

import typer

from netexplore import __version__

app = typer.Typer(
    name="netexplore",
    help="Network documentation & snapshot tool.",
    no_args_is_help=True,
    invoke_without_command=True,
)


@app.callback()
def main_callback(ctx: typer.Context) -> None:
    """netexplore: network documentation & snapshot tool."""
    if ctx.invoked_subcommand is None:
        # No subcommand given -> rely on no_args_is_help to show help.
        return


@app.command()
def version() -> None:
    """Print the netexplore version."""
    typer.echo(f"netexplore {__version__}")


if __name__ == "__main__":
    app()
