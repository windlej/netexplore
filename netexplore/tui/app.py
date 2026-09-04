"""The netexplore Textual application and its command palette entries.

``NetExploreApp`` hosts the six screens from :mod:`netexplore.tui.screens`
over a workspace-backed :class:`WorkspaceContext`. It is launched by the
``netexplore tui`` CLI command.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any, ClassVar

from textual.app import App
from textual.binding import Binding
from textual.command import Hit, Hits, Provider
from textual.screen import Screen

from netexplore import __version__
from netexplore.config.settings import Workspace, get_workspace
from netexplore.tui.context import WorkspaceContext
from netexplore.tui.screens import (
    SCREEN_ORDER,
    ConfigsScreen,
    DashboardScreen,
    DevicesScreen,
    GroupRunsScreen,
    SnapshotsScreen,
    TopologyScreen,
    VLANsScreen,
)

SCREENS: dict[str, Callable[[], Screen[Any]]] = {
    "dashboard": DashboardScreen,
    "devices": DevicesScreen,
    "vlans": VLANsScreen,
    "topology": TopologyScreen,
    "snapshots": SnapshotsScreen,
    "group-runs": GroupRunsScreen,
    "configs": ConfigsScreen,
}


class NavProvider(Provider):
    """Command-palette commands for jumping between the six screens."""

    async def search(self, query: str) -> Hits:
        matcher = self.matcher(query)
        for screen_id, title in SCREEN_ORDER:
            score = matcher.match(title)
            if score > 0:
                yield Hit(
                    score,
                    title,
                    _open_command(self, screen_id),
                    text=title,
                    help=f"Open the {title} screen",
                )

    async def discover(self) -> Hits:
        for screen_id, title in SCREEN_ORDER:
            yield Hit(
                1.0,
                title,
                _open_command(self, screen_id),
                text=title,
                help=f"Open the {title} screen",
            )


def _open_command(provider: NavProvider, screen_id: str) -> Callable[[], Awaitable[None]]:
    async def open_screen() -> None:
        await provider.app.switch_screen(screen_id)

    return open_screen


class NetExploreApp(App[None]):
    """Seven-screen dashboard over a netexplore workspace."""

    TITLE = "netexplore"
    SUB_TITLE = f"netexplore {__version__}"
    SCREENS = SCREENS
    COMMANDS: ClassVar[set[type[Provider] | Callable[[], type[Provider]]]] = {
        *App.COMMANDS,
        NavProvider,
    }
    BINDINGS = [
        Binding("ctrl+q", "quit", "Quit", show=True),
        Binding("ctrl+c", "quit", "Quit", show=False),
        Binding("d", "open_dashboard", "Dashboard", show=False),
        Binding("v", "open_devices", "Devices", show=False),
        Binding("l", "open_vlans", "VLANs", show=False),
        Binding("t", "open_topology", "Topology", show=False),
        Binding("s", "open_snapshots", "Snapshots", show=False),
        Binding("g", "open_group_runs", "Group Runs", show=False),
        Binding("c", "open_configs", "Configs", show=False),
    ]
    AUTO_FOCUS = "#nav"

    def __init__(self, workspace: Workspace) -> None:
        super().__init__()
        self._workspace = workspace
        self.context = WorkspaceContext(workspace)

    @property
    def workspace(self) -> Workspace:
        return self._workspace

    def on_mount(self) -> None:
        self.sub_title = f"v{__version__} — {self._workspace.home}"
        self.push_screen("dashboard")

    def action_open_dashboard(self) -> None:
        self._nav_to("dashboard")

    def action_open_devices(self) -> None:
        self._nav_to("devices")

    def action_open_vlans(self) -> None:
        self._nav_to("vlans")

    def action_open_topology(self) -> None:
        self._nav_to("topology")

    def action_open_snapshots(self) -> None:
        self._nav_to("snapshots")

    def action_open_group_runs(self) -> None:
        self._nav_to("group-runs")

    def action_open_configs(self) -> None:
        self._nav_to("configs")

    def _nav_to(self, screen_id: str) -> None:
        self.run_worker(self._switch_screen(screen_id), name=f"nav-{screen_id}")

    async def _switch_screen(self, screen_id: str) -> None:
        await self.switch_screen(screen_id)


def make_app(home: str | None = None) -> NetExploreApp:
    """Build a TUI app for the given ``--home`` workspace."""
    return NetExploreApp(workspace=get_workspace(home))
