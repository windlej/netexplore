"""Topology rendering: graph model, layered layout, ASCII and list views.

M6 adds the in-memory graph (:class:`Topology`), the BFS layered layout, a
zero-dependency ASCII renderer for the CLI/TUI, and an Excalidraw JSON
exporter for the ``export excalidraw`` command.
"""

from __future__ import annotations

from netexplore.render.ascii import render_ascii
from netexplore.render.excalidraw import (
    to_excalidraw,
    to_excalidraw_json,
)
from netexplore.render.graph import Topology, TopologyEdge, TopologyNode
from netexplore.render.layout import Position, layered_layout
from netexplore.render.listfmt import edge_list_lines

__all__ = [
    "Position",
    "Topology",
    "TopologyEdge",
    "TopologyNode",
    "edge_list_lines",
    "layered_layout",
    "render_ascii",
    "to_excalidraw",
    "to_excalidraw_json",
]
