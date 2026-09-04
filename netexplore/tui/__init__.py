"""Textual TUI for netexplore (M8).

The whole dashboard is a ``NetExploreApp``: seven screens (Dashboard, Devices,
VLANs, Topology, Snapshots, Group Runs, Configs) navigable via a sidebar,
single-key shortcuts, or the command palette. The screens read the same catalog
rows, git history, topology graph, and group-run metadata as the CLI commands,
so the TUI never shows a different picture of a workspace than the command line
does.
"""

from __future__ import annotations

from netexplore.tui.app import NetExploreApp, make_app
from netexplore.tui.context import WorkspaceContext

__all__ = ["NetExploreApp", "WorkspaceContext", "make_app", "run_tui"]


def run_tui(home: str | None = None) -> None:
    """Launch the TUI (blocking) against a workspace."""
    make_app(home).run()
