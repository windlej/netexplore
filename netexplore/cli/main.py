"""netexplore CLI entry point.

The full command set (diff, history, vlans, topology, export, tui) is
implemented in M4+. This module wires up the Typer app, a version command, and
the ``snapshot`` subcommand (M3). The ``snapshot`` loop is non-interactive and
cron-safe.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import typer
from rich.console import Console

from netexplore import __version__
from netexplore.cli.views import (
    device_diff_lines,
    device_status_rows,
    device_status_summary_lines,
    device_status_table,
    device_status_text,
    device_table,
    devices_text,
    diff_stat_counts,
    diff_stat_table,
    group_run_rows,
    group_run_summary_lines,
    group_runs_table,
    group_runs_text,
    history_table,
    history_text,
    stats_table,
    unified_diff_lines,
    vlan_table,
    word_diff_lines,
)
from netexplore.config.settings import get_workspace
from netexplore.discovery import DiscoveryEngine
from netexplore.render import edge_list_lines, layered_layout, render_ascii, to_excalidraw
from netexplore.snapshot import (
    GROUP_BRANCH_PREFIX,
    GroupRun,
    GroupSnapshotter,
    SnapshotEngine,
    build_device_report,
    list_runs,
)
from netexplore.snapshot.git_store import GitStore, GitStoreError
from netexplore.store import catalog

app = typer.Typer(
    name="netexplore",
    help="Network documentation & snapshot tool.",
    no_args_is_help=True,
    invoke_without_command=True,
)

HISTORY_FORMATS = ("table", "oneline", "csv")
HISTORY_FORMAT_HELP = "Output format: table, oneline, or csv."
TOPOLOGY_FORMATS = ("ascii", "list")
DEVICE_FORMATS = ("table", "csv")
DEVICE_FORMAT_HELP = "Output format: table or csv."
GROUP_RUN_FORMATS = ("table", "csv")
GROUP_RUN_FORMAT_HELP = "Output format: table or csv."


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


snapshot_group_app = typer.Typer(
    name="snapshot-group",
    help="Collect snapshots for a group's devices, or list past group runs.",
    no_args_is_help=True,
    invoke_without_command=True,
)
app.add_typer(snapshot_group_app)


@snapshot_group_app.callback()
def snapshot_group_callback(
    ctx: typer.Context,
    group: str | None = typer.Option(
        None, "--group", "-g", help="Snapshot a single group by name."
    ),
    all_groups: bool = typer.Option(
        False, "--all", "-a", help="Snapshot every group branch in the store."
    ),
    home: str | None = typer.Option(
        None, "--home", help="Workspace directory (default: $NETEXPLORE_HOME or ~/.netexplore)."
    ),
) -> None:
    """Collect snapshots for the devices of one or more groups.

    A group is covered by a git branch named ``netexplore/group-<group>``; its
    devices are those with a ``.facts.json`` sidecar on that branch, including
    head devices whose facts live in ``head_facts/``. Each run is named
    ``<group>-<YYYYMMDD>-<index>`` and a JSON run record is written under the
    workspace app directory alongside the SQLite snapshot metadata. Without a
    subcommand this callback runs the fan-out; ``list`` shows the recorded run
    metadata instead.
    """
    if ctx.invoked_subcommand is not None:
        return
    if (group is not None) == all_groups:
        typer.echo("provide exactly one of --group <name> or --all", err=True)
        raise typer.Exit(code=2)

    workspace = get_workspace(home)
    snapshotter = GroupSnapshotter(workspace)
    try:
        if all_groups:
            groups = snapshotter.group_branches()
            if not groups:
                typer.echo(
                    "no group branches found (create a branch like "
                    f"{GROUP_BRANCH_PREFIX}<group>)",
                    err=True,
                )
                raise typer.Exit(code=1)
            runs = [snapshotter.snapshot(name, branch) for name, branch in sorted(groups.items())]
        else:
            assert group is not None
            runs = [snapshotter.snapshot(group, f"{GROUP_BRANCH_PREFIX}{group}")]
    except (GitStoreError, RuntimeError, KeyError) as exc:
        typer.echo(f"snapshot-group failed: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    for run in runs:
        _render_group_run(run, workspace.runs_dir)


@snapshot_group_app.command("list")
def snapshot_group_list(
    group: str | None = typer.Option(
        None, "--group", "-g", help="Show runs for a single group only."
    ),
    format_: str = typer.Option("table", "--format", help=GROUP_RUN_FORMAT_HELP),
    home: str | None = typer.Option(
        None, "--home", help="Workspace directory (default: $NETEXPLORE_HOME or ~/.netexplore)."
    ),
) -> None:
    """List group snapshot runs recorded in the workspace ``runs/`` directory.

    Each row is one run (name, group, date, timestamp, branch, live/catalogued
    counts, and per-device outcome). ``--format csv`` mirrors ``history`` and
    ``devices`` for scripting.
    """
    if format_ not in GROUP_RUN_FORMATS:
        typer.echo(f"invalid --format {format_!r} (choose {', '.join(GROUP_RUN_FORMATS)})", err=True)
        raise typer.Exit(code=2)
    workspace = get_workspace(home)
    runs = list_runs(workspace.runs_dir, group=group)
    if not runs:
        target = f" for group {group!r}" if group else ""
        typer.echo(f"no group runs found{target} (run snapshot-group first)", err=True)
        raise typer.Exit(code=1)
    rows = group_run_rows(runs)
    if format_ == "table":
        Console().print(group_runs_table(rows))
        for line in group_run_summary_lines(runs):
            typer.echo(line)
    else:
        typer.echo(group_runs_text(rows, format_))


@snapshot_group_app.command("status")
def snapshot_group_status(
    group: str | None = typer.Option(
        None, "--group", "-g", help="Show status for a single group's devices only."
    ),
    format_: str = typer.Option("table", "--format", help=GROUP_RUN_FORMAT_HELP),
    home: str | None = typer.Option(
        None, "--home", help="Workspace directory (default: $NETEXPLORE_HOME or ~/.netexplore)."
    ),
) -> None:
    """Show a consolidated per-device status report from the ``runs/`` layer.

    Every device named by a group branch appears (``-g`` restricts to one
    group); its latest outcome, commit, and error come from the recorded run
    metadata. Devices never seen in a run report as ``pending`` -- use this as
    a read-only pre-flight check without re-snapshotting anything.
    """
    if format_ not in GROUP_RUN_FORMATS:
        typer.echo(f"invalid --format {format_!r} (choose {', '.join(GROUP_RUN_FORMATS)})", err=True)
        raise typer.Exit(code=2)
    workspace = get_workspace(home)
    snapshotter = GroupSnapshotter(workspace)
    branches = snapshotter.group_branches()
    if not branches:
        typer.echo(
            "no group branches found (create a branch like "
            f"{GROUP_BRANCH_PREFIX}<group>)",
            err=True,
        )
        raise typer.Exit(code=1)
    if group is not None and group not in branches:
        typer.echo(
            f"no group branch found for {group!r} "
            f"(expected {GROUP_BRANCH_PREFIX}{group})",
            err=True,
        )
        raise typer.Exit(code=1)
    statuses = build_device_report(workspace, group=group)
    rows = device_status_rows(statuses)
    if format_ == "table":
        Console().print(device_status_table(rows))
        for line in device_status_summary_lines(statuses):
            typer.echo(line)
    else:
        typer.echo(device_status_text(rows, format_))


def _render_group_run(run: GroupRun, runs_dir: Path) -> None:
    """Render one finished group run: membership, uncommitted stat, records."""
    typer.echo(f"group {run.group}: {len(run.live_devices)}/{len(run.devices)} device(s) live")
    if run.uncommitted:
        for device, added, removed in run.uncommitted:
            typer.echo(f"  ~ {device}: {added} insertions(+), {removed} deletions(-) (uncommitted)")
    else:
        typer.echo("  ~ no uncommitted changes")
    for record in run.records:
        status = "ok" if record.outcome == "ok" else f"failed: {record.error or 'unknown error'}"
        commit = f" (commit {record.git_commit})" if record.git_commit else ""
        typer.echo(f"  {record.device}: {status}{commit}")
    if not run.records:
        typer.echo("  (no live devices to snapshot)")
    typer.echo(f"  snapshot {run.name}")
    typer.echo(f"  wrote {runs_dir / f'{run.name}.json'}")


@app.command()
def diff(
    device: str | None = typer.Argument(
        None, help="Inventory name of a device (or use --all)."
    ),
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
    stat: bool = typer.Option(False, "--stat", help="Show per-device line counts."),
    word_diff: bool = typer.Option(
        False, "--word-diff", help="Highlight intra-line token changes."
    ),
    all_devices: bool = typer.Option(
        False, "--all", help="Diff every device in the store between revisions."
    ),
) -> None:
    """Show a unified diff between two snapshot revisions."""
    if stat and word_diff:
        typer.echo("--stat and --word-diff cannot be combined", err=True)
        raise typer.Exit(code=2)

    store = GitStore(get_workspace(home).repo_path)
    if all_devices:
        # The device slot is re-read as the older revision in --all mode, so
        # ``--all [a] [b]`` keeps the [a] [b] positional revision arguments.
        older = commit_a or "HEAD~1"
        newer = commit_b or "HEAD"
        if device is not None:
            if commit_a is not None:
                newer = commit_a
            older = device
        _diff_all_command(store, older, newer, context=context, stat=stat, word_diff=word_diff)
    else:
        if device is None:
            typer.echo("provide a device name or --all", err=True)
            raise typer.Exit(code=2)
        older = commit_a or "HEAD~1"
        newer = commit_b or "HEAD"
        _diff_one_command(store, device, older, newer, context=context, stat=stat, word_diff=word_diff)


def _rev_label(rev: str, info: dict[str, str] | None) -> str:
    """Return ``<rev> (subject)`` when the revision resolves, else just ``rev``."""
    if info is None:
        return rev
    return f"{rev} ({info['subject']})"


def _diff_one_command(
    store: GitStore,
    device: str,
    older: str,
    newer: str,
    *,
    context: int,
    stat: bool,
    word_diff: bool,
) -> None:
    """Render ``diff <device>`` (optionally ``--stat`` / ``--word-diff``)."""
    a_text = store.show(device, older)
    b_text = store.show(device, newer)
    if not a_text and not b_text:
        typer.echo(f"no snapshots found for {device!r}", err=True)
        raise typer.Exit(code=1)

    if stat:
        added, removed = diff_stat_counts(a_text, b_text)
        if added == 0 and removed == 0:
            typer.echo(f"{device!r}: no differences between {older} and {newer}")
        else:
            typer.echo(f"{device!r}: {added} insertions(+), {removed} deletions(-)")
        return

    a_label = _rev_label(older, store.node_info(older))
    b_label = _rev_label(newer, store.node_info(newer))
    if word_diff:
        lines = word_diff_lines(a_label, a_text, b_label, b_text, context=context)
    else:
        lines = unified_diff_lines(a_label, a_text, b_label, b_text, context=context)
    if not lines:
        typer.echo(f"{device!r}: no differences between {older} and {newer}")
        return
    console = Console()
    for line in lines:
        console.print(line)


def _diff_all_command(
    store: GitStore,
    older: str,
    newer: str,
    *,
    context: int,
    stat: bool,
    word_diff: bool,
) -> None:
    """Render ``diff --all``: per-device status + diffs across the store."""
    a_names = store.config_files(older)
    b_names = store.config_files(newer)
    changes = store.changed_configs(older, newer)
    names = sorted(a_names | b_names)
    if not names:
        typer.echo("no configs found in the snapshot repo")
        return

    if stat:
        console = Console()
        console.print(diff_stat_table(_stat_rows(store, names, a_names, b_names, changes, older, newer)))
        return

    a_label = _rev_label(older, store.node_info(older))
    b_label = _rev_label(newer, store.node_info(newer))
    console = Console()
    for name in names:
        status = _device_status(name, a_names, b_names, changes)
        a_text = store.show(name, older)
        b_text = store.show(name, newer)
        for line in device_diff_lines(
            name,
            status,
            a_label,
            a_text,
            b_label,
            b_text,
            context=context,
            word_diff=word_diff,
        ):
            console.print(line)
        console.print()


def _stat_rows(
    store: GitStore,
    names: Sequence[str],
    a_names: set[str],
    b_names: set[str],
    changes: dict[str, str],
    older: str,
    newer: str,
) -> list[dict[str, Any]]:
    """Build per-device stat rows for ``diff --all --stat``."""
    rows: list[dict[str, Any]] = []
    for name in names:
        status = _device_status(name, a_names, b_names, changes)
        if status == "unchanged":
            rows.append({"device": name, "status": status, "added": 0, "removed": 0})
            continue
        added, removed = diff_stat_counts(store.show(name, older), store.show(name, newer))
        rows.append({"device": name, "status": status, "added": added, "removed": removed})
    return rows


def _device_status(
    name: str, a_names: set[str], b_names: set[str], changes: dict[str, str]
) -> str:
    """Classify a device between two revisions: changed/added/removed/unchanged."""
    if name not in a_names:
        return "added"
    if name not in b_names:
        return "removed"
    if name in changes:
        return "changed"
    return "unchanged"


@app.command()
def history(
    device: str | None = typer.Argument(None, help="Optional device name filter."),
    home: str | None = typer.Option(
        None, "--home", help="Workspace directory (default: $NETEXPLORE_HOME or ~/.netexplore)."
    ),
    limit: int = typer.Option(20, "--limit", "-n", help="Max commits to show."),
    format_: str = typer.Option("table", "--format", help=HISTORY_FORMAT_HELP),
    stats: bool = typer.Option(
        False, "--stats", help="Show snapshot-outcome stats instead of the commit list."
    ),
) -> None:
    """List snapshot commits for the configs/ store (optionally one device)."""
    if stats:
        _history_stats_command(home)
        return
    if format_ not in HISTORY_FORMATS:
        typer.echo(f"invalid --format {format_!r} (choose {', '.join(HISTORY_FORMATS)})", err=True)
        raise typer.Exit(code=2)
    store = GitStore(get_workspace(home).repo_path)
    rows = store.log(device, max_count=limit)
    if not rows:
        target = f" for {device!r}" if device else ""
        typer.echo(f"no snapshot history{target}")
        return
    console = Console()
    if format_ == "table":
        console.print(history_table(rows))
    else:
        typer.echo(history_text(rows, format_))


def _history_stats_command(home: str | None) -> None:
    """Render per-device snapshot-outcome stats from the SQLite catalog.

    M7 decision: stats ride on ``history --stats`` (mirroring ``diff --stat``)
    rather than a separate command so all snapshot-history views live under
    one command. It is read-only and queries only the catalog ``snapshot_index``.
    """
    workspace = get_workspace(home)
    conn = catalog.open_db(workspace.db_path)
    try:
        stats = catalog.snapshot_index_stats(conn)
    finally:
        conn.close()
    if stats["total"] == 0:
        typer.echo("no snapshot stats (run a snapshot first)", err=True)
        raise typer.Exit(code=1)
    console = Console()
    console.print(stats_table(stats))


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


@app.command()
def devices(
    site: str | None = typer.Option(
        None, "--site", help="Show only devices catalogued at a site."
    ),
    format_: str = typer.Option("table", "--format", help=DEVICE_FORMAT_HELP),
    home: str | None = typer.Option(
        None, "--home", help="Workspace directory (default: $NETEXPLORE_HOME or ~/.netexplore)."
    ),
) -> None:
    """List device metadata from the SQLite catalog."""
    if format_ not in DEVICE_FORMATS:
        typer.echo(f"invalid --format {format_!r} (choose {', '.join(DEVICE_FORMATS)})", err=True)
        raise typer.Exit(code=2)
    workspace = get_workspace(home)
    conn = catalog.open_db(workspace.db_path)
    try:
        rows = catalog.device_rows(conn, site=site)
    finally:
        conn.close()
    if not rows:
        target = f" at site {site!r}" if site else ""
        typer.echo(f"no devices catalogued{target} (run a snapshot first)", err=True)
        raise typer.Exit(code=1)
    console = Console()
    if format_ == "table":
        console.print(device_table(rows))
    else:
        typer.echo(devices_text(rows, format_))


@app.command()
def topology(
    device: str | None = typer.Option(
        None, "--device", "-d", help="Show only the subgraph reachable from one device."
    ),
    format_: str = typer.Option(
        "ascii", "--format", help="Output format: ascii (graph) or list (edge list)."
    ),
    home: str | None = typer.Option(
        None, "--home", help="Workspace directory (default: $NETEXPLORE_HOME or ~/.netexplore)."
    ),
) -> None:
    """Render the discovered device topology from the catalog."""
    if format_ not in TOPOLOGY_FORMATS:
        typer.echo(f"invalid --format {format_!r} (choose {', '.join(TOPOLOGY_FORMATS)})", err=True)
        raise typer.Exit(code=2)

    workspace = get_workspace(home)
    graph = DiscoveryEngine(workspace).topology()
    if device is not None:
        graph = graph.subgraph(device)
    if graph.empty():
        if device is not None:
            typer.echo(f"no topology found for device {device!r}", err=True)
        else:
            typer.echo("no topology discovered (run a snapshot first)", err=True)
        raise typer.Exit(code=1)

    if format_ == "list":
        for line in edge_list_lines(graph):
            typer.echo(line)
        return

    layout = layered_layout(graph, root=device)
    typer.echo(render_ascii(graph, layout))


export_app = typer.Typer(
    no_args_is_help=True,
    help="Export netexplore data in external formats.",
)
app.add_typer(export_app, name="export")


@export_app.command("excalidraw")
def export_excalidraw(
    output_path: str = typer.Argument(..., help="Output .excalidraw-style JSON file."),
    device: str | None = typer.Option(
        None, "--device", "-d", help="Export only the subgraph reachable from one device."
    ),
    home: str | None = typer.Option(
        None, "--home", help="Workspace directory (default: $NETEXPLORE_HOME or ~/.netexplore)."
    ),
) -> None:
    """Export the topology graph as Excalidraw JSON."""
    workspace = get_workspace(home)
    graph = DiscoveryEngine(workspace).topology()
    if device is not None:
        graph = graph.subgraph(device)
    if graph.empty():
        if device is not None:
            typer.echo(f"no topology found for device {device!r}", err=True)
        else:
            typer.echo("no topology discovered (run a snapshot first)", err=True)
        raise typer.Exit(code=1)

    layout = layered_layout(graph, root=device)
    payload = to_excalidraw(graph, layout)
    try:
        with open(output_path, "w", encoding="utf-8") as handle:
            handle.write(f"{json.dumps(payload, indent=2)}\n")
    except OSError as exc:
        typer.echo(f"export failed: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(f"wrote {output_path}")


@app.command()
def tui(
    home: str | None = typer.Option(
        None, "--home", help="Workspace directory (default: $NETEXPLORE_HOME or ~/.netexplore)."
    ),
) -> None:
    """Launch the Textual TUI dashboard."""
    from netexplore.tui import run_tui

    run_tui(home)


if __name__ == "__main__":
    app()
