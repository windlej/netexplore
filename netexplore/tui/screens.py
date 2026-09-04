"""The seven netexplore TUI screens: Dashboard, Devices, VLANs, Topology,
Snapshots, Group Runs, and Configs.

Each screen composes the shared sidebar shell from :class:`BaseScreen` and
renders the same catalog rows, git history, topology graph, and group-run
metadata that the CLI commands read, reusing the rich builders in
:mod:`netexplore.cli.views` where they already fit.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, cast

from rich.table import Table
from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import Screen
from textual.widgets import Footer, OptionList, Static
from textual.widgets.option_list import Option

from netexplore.cli.views import (
    device_status_rows,
    device_status_summary_lines,
    device_status_table,
    device_table,
    group_run_rows,
    group_run_summary_lines,
    group_runs_table,
    history_table,
    stats_table,
    vlan_table,
)
from netexplore.render import layered_layout, render_ascii
from netexplore.tui.context import ContextHolder, WorkspaceContext
from netexplore.tui.widgets import EmptyHint, Sidebar, StatCards, empty_hint_text

SCREEN_ORDER: tuple[tuple[str, str], ...] = (
    ("dashboard", "Dashboard"),
    ("devices", "Devices"),
    ("vlans", "VLANs"),
    ("topology", "Topology"),
    ("snapshots", "Snapshots"),
    ("group-runs", "Group Runs"),
    ("configs", "Configs"),
)


def snapshot_index_table(rows: Sequence[dict[str, Any]]) -> Table:
    """Build a rich table of per-run snapshot-index rows from the catalog."""
    table = Table(title="Snapshot runs")
    table.add_column("ID", style="cyan")
    table.add_column("Device")
    table.add_column("Time")
    table.add_column("Commit")
    table.add_column("Outcome")
    table.add_column("Error")
    for row in rows:
        outcome = str(row["outcome"])
        style = "green" if outcome == "ok" else ("red" if outcome == "failed" else None)
        table.add_row(
            str(row["id"])[:10],
            str(row["device"]),
            (str(row["ts"]) if row["ts"] else "")[:16],
            (str(row["git_commit"] or "") or "")[:8],
            outcome,
            str(row["error"] or ""),
            style=style,
        )
    return table


class BaseScreen(Screen[None]):
    """Shared chrome: sidebar navigation, page title, and a scrolled body."""

    screen_id = ""
    TITLE = ""

    DEFAULT_CSS = """
    Screen {
        background: $background;
    }
    #shell {
        height: 1fr;
        width: 1fr;
    }
    #pane {
        width: 1fr;
        height: 1fr;
    }
    #page-title {
        height: 1;
        padding: 0 2;
        background: $primary;
        color: $text;
        text-style: bold;
    }
    #scroll {
        width: 1fr;
        height: 1fr;
        padding: 1 2;
        overflow-x: auto;
        overflow-y: auto;
    }
    #content {
        width: 1fr;
        height: auto;
    }
    #content > * {
        margin: 0 0 1 0;
    }
    .panel {
        width: 24;
        background: $surface;
        border-right: solid $primary;
    }
    .panel-title {
        height: 1;
        padding: 0 1;
        background: $boost;
        text-style: bold;
    }
    .panel OptionList {
        width: 100%;
        height: 1fr;
    }
    #vlans-panes, #config-panes {
        width: 1fr;
        height: 1fr;
    }
    #vlans-body, #config-body {
        width: 1fr;
        height: 1fr;
        padding: 1 2;
        overflow-x: auto;
        overflow-y: auto;
    }
    """

    def body(self) -> ComposeResult:
        yield EmptyHint()

    def compose(self) -> ComposeResult:
        with Horizontal(id="shell"):
            yield Sidebar(list(SCREEN_ORDER), active=self.screen_id)
            with Vertical(id="pane"):
                yield Static(self.TITLE, id="page-title")
                yield from self.body()
        yield Footer()

    @property
    def context(self) -> WorkspaceContext:
        return cast(ContextHolder, self.app).context

    def on_screen_resume(self) -> None:
        self.query_one(Sidebar).set_active(self.screen_id)

    def on_sidebar_nav_selected(self, message: Sidebar.NavSelected) -> None:
        if message.screen != self.screen_id:
            self.run_worker(self._switch(message.screen), name=f"nav-{message.screen}")

    async def _switch(self, screen: str) -> None:
        await self.app.switch_screen(screen)


class DashboardScreen(BaseScreen):
    """Summary cards, snapshot stats, and recent commit history."""

    screen_id = "dashboard"
    TITLE = "Dashboard"

    def body(self) -> ComposeResult:
        ctx = self.context
        devices = ctx.device_rows()
        stats = ctx.snapshot_stats()
        history = ctx.git_history()
        vlan_total = sum(ctx.vlan_counts().values())
        sites = len({row["site"] for row in devices if row["site"]})
        topology = ctx.topology()
        with VerticalScroll(id="scroll"), Vertical(id="content"):
            yield StatCards(
                [
                    ("Devices", len(devices)),
                    ("VLANs", vlan_total),
                    ("Sites", sites),
                    ("Snapshots", stats["total"]),
                    ("Topology nodes", len(topology.nodes)),
                    ("Topology links", len(topology.edges)),
                ]
            )
            if not devices and stats["total"] == 0:
                yield EmptyHint()
                return
            yield Static(stats_table(stats), id="dashboard-stats")
            if history:
                yield Static(history_table(history[:10]), id="dashboard-history")


class DevicesScreen(BaseScreen):
    """Device metadata table from the catalog."""

    screen_id = "devices"
    TITLE = "Devices"

    def body(self) -> ComposeResult:
        rows = self.context.device_rows()
        with VerticalScroll(id="scroll"), Vertical(id="content"):
            if not rows:
                yield EmptyHint()
                return
            yield Static(device_table(rows), id="devices-table")


class VLANsScreen(BaseScreen):
    """Per-device VLAN catalogue with a device selector panel."""

    screen_id = "vlans"
    TITLE = "VLANs"

    def __init__(self) -> None:
        super().__init__()
        self._devices: list[str] = []

    def body(self) -> ComposeResult:
        with Horizontal(id="vlans-panes"):
            with Vertical(id="vlans-nav", classes="panel"):
                yield Static("Devices", classes="panel-title")
                yield OptionList(id="vlans-devices")
            with VerticalScroll(id="vlans-body"):
                yield Static(id="vlans-table")

    def on_mount(self) -> None:
        self._devices = [row["name"] for row in self.context.device_rows()]
        selector = self.query_one("#vlans-devices", OptionList)
        if not self._devices:
            selector.add_option(Option("(no devices)", id="none", disabled=True))
            self.query_one("#vlans-table", Static).update(empty_hint_text())
            return
        for name in self._devices:
            selector.add_option(Option(name, id=name))
        self.show_device(self._devices[0])

    def show_device(self, name: str) -> None:
        rows = self.context.vlan_rows(name)
        table = vlan_table(rows) if rows else empty_hint_text()
        self.query_one("#vlans-table", Static).update(table)

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if event.option_list.id == "vlans-devices" and event.option_id in self._devices:
            self.show_device(event.option_id)


class TopologyScreen(BaseScreen):
    """Layered ASCII rendering of the discovered device graph."""

    screen_id = "topology"
    TITLE = "Topology"

    def body(self) -> ComposeResult:
        topology = self.context.topology()
        with VerticalScroll(id="scroll"):
            if topology.empty():
                yield EmptyHint()
                return
            yield Static(
                render_ascii(topology, layered_layout(topology)),
                id="topo-view",
                markup=False,
            )


class SnapshotsScreen(BaseScreen):
    """Snapshot run index plus the git commit history."""

    screen_id = "snapshots"
    TITLE = "Snapshots"

    def body(self) -> ComposeResult:
        index = self.context.snapshot_index()
        history = self.context.git_history()
        with VerticalScroll(id="scroll"), Vertical(id="content"):
            if not index and not history:
                yield EmptyHint()
                return
            yield Static(snapshot_index_table(index), id="snapshot-index")
            if history:
                yield Static(history_table(history), id="history-table")


class GroupRunsScreen(BaseScreen):
    """Per-run group snapshot metadata + consolidated device status."""

    screen_id = "group-runs"
    TITLE = "Group Runs"

    def body(self) -> ComposeResult:
        runs = self.context.group_runs()
        status = self.context.device_status()
        with VerticalScroll(id="scroll"), Vertical(id="content"):
            if not runs and not status:
                yield EmptyHint()
                return
            if runs:
                yield Static(group_runs_table(group_run_rows(runs)), id="group-runs-table")
                yield Static(
                    "\n".join(group_run_summary_lines(runs)),
                    id="group-runs-summary",
                    markup=False,
                )
            if status:
                yield Static(
                    Text("Device status", style="bold"),
                    id="device-status-heading",
                )
                yield Static(
                    device_status_table(device_status_rows(status)),
                    id="device-status-table",
                )
                yield Static(
                    "\n".join(device_status_summary_lines(status)),
                    id="device-status-summary",
                    markup=False,
                )


class ConfigsScreen(BaseScreen):
    """Stored configs browser with a file-list panel and a reader pane."""

    screen_id = "configs"
    TITLE = "Configs"

    def __init__(self) -> None:
        super().__init__()
        self._configs: list[str] = []

    def body(self) -> ComposeResult:
        with Horizontal(id="config-panes"):
            with Vertical(id="config-nav", classes="panel"):
                yield Static("Stored configs", classes="panel-title")
                yield OptionList(id="config-list")
            with VerticalScroll(id="config-body"):
                yield Static(id="config-view", markup=False)

    def on_mount(self) -> None:
        self._configs = self.context.config_names()
        selector = self.query_one("#config-list", OptionList)
        if not self._configs:
            selector.add_option(Option("(no configs)", id="none", disabled=True))
            self.query_one("#config-view", Static).update(empty_hint_text())
            return
        for name in self._configs:
            selector.add_option(Option(name, id=name))
        self.show_config(self._configs[0])

    def show_config(self, name: str) -> None:
        self.query_one("#config-view", Static).update(self.context.config(name))

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if event.option_list.id == "config-list" and event.option_id in self._configs:
            self.show_config(event.option_id)
