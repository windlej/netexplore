"""Read-only data access shared by the netexplore TUI screens.

Every screen reads through this context so the TUI renders exactly the same
catalog rows, git history, and topology graph as the corresponding CLI
commands. Nothing here connects to live devices.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from netexplore.config.settings import Workspace
from netexplore.discovery import DiscoveryEngine
from netexplore.render.graph import Topology
from netexplore.snapshot.git_store import GitStore
from netexplore.snapshot.groups import DeviceStatus, GroupRun, build_device_report, list_runs
from netexplore.store import catalog


class ContextHolder(Protocol):
    """Anything exposing a :class:`WorkspaceContext`."""

    context: WorkspaceContext


@dataclass
class WorkspaceContext:
    """Lazily-loaded facade over a workspace's stored netexplore data."""

    workspace: Workspace

    def __post_init__(self) -> None:
        self.workspace.ensure_dirs()

    def device_rows(self) -> list[dict[str, Any]]:
        conn = catalog.open_db(self.workspace.db_path)
        try:
            return catalog.device_rows(conn)
        finally:
            conn.close()

    def vlan_rows(self, device: str) -> list[dict[str, Any]]:
        conn = catalog.open_db(self.workspace.db_path)
        try:
            return catalog.vlan_rows(conn, device)
        finally:
            conn.close()

    def vlan_counts(self) -> dict[str, int]:
        return {row["name"]: len(self.vlan_rows(row["name"])) for row in self.device_rows()}

    def snapshot_stats(self) -> dict[str, Any]:
        conn = catalog.open_db(self.workspace.db_path)
        try:
            return catalog.snapshot_index_stats(conn)
        finally:
            conn.close()

    def snapshot_index(self) -> list[dict[str, Any]]:
        conn = catalog.open_db(self.workspace.db_path)
        try:
            return catalog.snapshot_index_rows(conn)
        finally:
            conn.close()

    def git_history(self) -> list[dict[str, str]]:
        return GitStore(self.workspace.repo_path).log(max_count=50)

    def group_runs(self) -> list[GroupRun]:
        """Group-run metadata read from the workspace ``runs/`` directory."""
        return list_runs(self.workspace.runs_dir)

    def device_status(self) -> list[DeviceStatus]:
        """Consolidated per-device status over the group branches + runs."""
        return build_device_report(self.workspace)

    def topology(self) -> Topology:
        return DiscoveryEngine(self.workspace).topology()

    def config_names(self) -> list[str]:
        return sorted(GitStore(self.workspace.repo_path).config_files("HEAD"))

    def config(self, device: str) -> str:
        return GitStore(self.workspace.repo_path).show(device, "HEAD")
