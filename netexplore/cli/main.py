"""netexplore CLI entry point.

The full command set (diff, history, vlans, topology, export, tui) is
implemented in M4+. This module wires up the Typer app, a version command, and
the ``snapshot`` subcommand (M3). The ``snapshot`` loop is non-interactive and
cron-safe.
"""

from __future__ import annotations

import typer
from rich.console import Console

from netexplore import __version__
from netexplore.cli.views import history_table, unified_diff_lines, vlan_table
from netexplore.config.settings import get_workspace
from netexplore.snapshot import SnapshotEngine
from netexplore.snapshot.git_store import GitStore, GitStoreError
from netexplore.store import catalog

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


@app.command()
def diff(
    device: str = typer.Argument(..., help="Inventory name of a device."),
    commit_a: str | None = typer.Argument(
        None, help="Older revision (default: HEAD~1)."
    ),
    commit_b: str | None = typer.Argument(
        None, help="Newer revision (default: HEAD)."
    ),
    home: str | None = typer.Option(
        None, "--home", help="Workspace directory (default: $NETEXPLORE_HOME or ~/.netexplore)."
    ),
    context: int = typer.Option(3, "--context", "-U", help="Lines of diff context."),
) -> None:
    """Show a unified diff between two snapshots of a device's config."""
    store = GitStore(get_workspace(home).repo_path)
    older = commit_a or "HEAD~1"
    newer = commit_b or "HEAD"
    a_text = store.show(device, older)
    b_text = store.show(device, newer)
    if not a_text and not b_text:
        typer.echo(f"no snapshots found for {device!r}", err=True)
        raise typer.Exit(code=1)

    console = Console()
    lines = unified_diff_lines(older, a_text, newer, b_text, context=context)
    if not lines:
        typer.echo(f"{device!r}: no differences between {older} and {newer}")
        return
    for line in lines:
        console.print(line)


@app.command()
def history(
    device: str | None = typer.Argument(None, help="Optional device name filter."),
    home: str | None = typer.Option(
        None, "--home", help="Workspace directory (default: $NETEXPLORE_HOME or ~/.netexplore)."
    ),
    limit: int = typer.Option(20, "--limit", "-n", help="Max commits to show."),
) -> None:
    """List snapshot commits for the configs/ store (optionally one device)."""
    store = GitStore(get_workspace(home).repo_path)
    rows = store.log(device, max_count=limit)
    if not rows:
        target = f" for {device!r}" if device else ""
        typer.echo(f"no snapshot history{target}")
        return
    console = Console()
    console.print(history_table(rows))


@app.command()
def vlans(
    device: str = typer.Argument(..., help="Inventory name of a device."),
    home: str | None = typer.Option(
        None, "--home", help="Workspace directory (default: $NETEXPLORE_HOME or ~/.netexplore)."
    ),
) -> None:
    """Show the VLAN catalogue for a device from the SQLite catalog."""
    workspace = get_workspace(home)
    conn = catalog.open_db(workspace.db_path)
    try:
        rows = catalog.vlan_rows(conn, device)
    finally:
        conn.close()
    if not rows:
        typer.echo(f"no VLANs catalogued for {device!r} (run a snapshot first)", err=True)
        raise typer.Exit(code=1)
    console = Console()
    console.print(vlan_table(rows))


if __name__ == "__main__":
    app()
