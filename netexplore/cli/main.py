"""netexplore CLI entry point.

The full command set (diff, history, vlans, topology, export, tui) is
implemented in M4+. This module wires up the Typer app, a version command, and
the ``snapshot`` subcommand (M3). The ``snapshot`` loop is non-interactive and
cron-safe.
"""

from __future__ import annotations

import typer

from netexplore import __version__
from netexplore.config.settings import get_workspace
from netexplore.snapshot import SnapshotEngine
from netexplore.snapshot.git_store import GitStoreError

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


@app.command()
def snapshot(
    device: str | None = typer.Option(
        None, "--device", "-d", help="Inventory name of a single device to snapshot."
    ),
    all_devices: bool = typer.Option(
        False, "--all", "-a", help="Snapshot every device in the inventory."
    ),
    home: str | None = typer.Option(
        None, "--home", help="Workspace directory (default: $NETEXPLORE_HOME or ~/.netexplore)."
    ),
) -> None:
    """Collect, sanitize, and git-store configs for the given device(s)."""
    if (device is not None) == all_devices:
        typer.echo("provide exactly one of --device <name> or --all", err=True)
        raise typer.Exit(code=2)

    workspace = get_workspace(home)
    engine = SnapshotEngine(workspace)
    try:
        if all_devices:
            records = engine.snapshot_all()
        else:
            assert device is not None
            records = engine.snapshot_devices([device])
    except (GitStoreError, RuntimeError) as exc:
        typer.echo(f"snapshot failed: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    for record in records:
        status = "ok" if record.outcome == "ok" else f"failed: {record.error}"
        typer.echo(f"{record.device}: {status} (commit {record.git_commit})")


if __name__ == "__main__":
    app()
