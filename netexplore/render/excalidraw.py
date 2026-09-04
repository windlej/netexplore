"""Minimal Excalidraw JSON export for the topology graph.

Follows the Excalidraw JSON schema (``version 2``): one rectangle + one text
element per device, and one arrow per edge, placed from the same layered layout
the ASCII renderer uses. The output is deterministic — node/element ids are
stable and coordinates derive directly from ``(layer, order)``.
"""

from __future__ import annotations

import json
from typing import Any

from netexplore.render.graph import Topology
from netexplore.render.layout import Position, layered_layout

SHEET_SIZE = 120.0
NODE_WIDTH = 150.0
NODE_HEIGHT = 60.0
LAYER_STRIDE = 260.0
ORDER_STRIDE = 80.0


def to_excalidraw(topology: Topology, layout: dict[str, Position]) -> dict[str, Any]:
    """Build an Excalidraw document dict for ``topology`` at ``layout``."""
    elements: list[dict[str, Any]] = []
    origin = _origin(layout)
    coords = {name: _coords(pos, origin) for name, pos in layout.items() if name in topology.nodes}

    for name in sorted(coords):
        x, y = coords[name]
        node = topology.nodes.get(name)
        box_id = f"node-{name}"
        elements.append(
            {
                "type": "rectangle",
                "id": box_id,
                "x": x,
                "y": y,
                "width": NODE_WIDTH,
                "height": NODE_HEIGHT,
                "angle": 0,
                "strokeColor": "#1e1e1e",
                "backgroundColor": "transparent",
                "fillStyle": "solid",
                "strokeWidth": 1,
                "strokeStyle": "solid",
                "roughness": 1,
                "opacity": 100,
                "groupIds": [],
                "frameId": None,
                "roundness": {"type": 3},
                "seed": _seed(box_id),
                "version": 1,
                "versionNonce": 0,
                "isDeleted": False,
                "boundElements": [{"type": "text", "id": f"text-{name}"}],
                "updated": 0,
                "link": None,
                "locked": False,
            }
        )
        label = name if not node or node.vendor is None else f"{name}\n({node.vendor})"
        elements.append(
            {
                "type": "text",
                "id": f"text-{name}",
                "x": x,
                "y": y + NODE_HEIGHT / 2 - 10,
                "width": NODE_WIDTH,
                "height": 20,
                "text": label,
                "fontSize": 16,
                "fontFamily": 1,
                "textAlign": "center",
                "verticalAlign": "middle",
                "baseline": 18,
                "angle": 0,
                "strokeColor": "#1e1e1e",
                "backgroundColor": "transparent",
                "fillStyle": "solid",
                "strokeWidth": 1,
                "strokeStyle": "solid",
                "roughness": 1,
                "opacity": 100,
                "groupIds": [],
                "frameId": None,
                "roundness": None,
                "seed": _seed(f"text-{name}"),
                "version": 1,
                "versionNonce": 0,
                "isDeleted": False,
                "boundElements": None,
                "updated": 0,
                "link": None,
                "locked": False,
                "containerId": box_id,
            }
        )

    for index, edge in enumerate(topology.edges):
        start = coords.get(edge.source)
        end = coords.get(edge.target)
        if start is None or end is None:
            continue
        elements.append(
            {
                "type": "arrow",
                "id": f"edge-{index}",
                "x": start[0] + NODE_WIDTH / 2,
                "y": start[1] + NODE_HEIGHT / 2,
                "width": 0,
                "height": 0,
                "angle": 0,
                "strokeColor": "#1e1e1e",
                "backgroundColor": "transparent",
                "fillStyle": "solid",
                "strokeWidth": 1,
                "strokeStyle": "solid",
                "roughness": 1,
                "opacity": 100,
                "groupIds": [],
                "frameId": None,
                "roundness": {"type": 2},
                "seed": _seed(f"edge-{index}"),
                "version": 1,
                "versionNonce": 0,
                "isDeleted": False,
                "boundElements": None,
                "updated": 0,
                "link": None,
                "locked": False,
                "points": [
                    [0, 0],
                    [end[0] - start[0], end[1] - start[1]],
                ],
                "lastCommittedPoint": None,
                "startBinding": {
                    "elementId": f"node-{edge.source}",
                    "focus": 0,
                    "gap": 1,
                },
                "endBinding": {
                    "elementId": f"node-{edge.target}",
                    "focus": 0,
                    "gap": 1,
                },
                "startArrowhead": None,
                "endArrowhead": "arrow",
                "elbowed": False,
            }
        )

    return {
        "type": "excalidraw",
        "version": 2,
        "source": "https://github.com/jeremiahwindle/netexplore",
        "elements": elements,
        "appState": {
            "gridSize": None,
            "viewBackgroundColor": "#ffffff",
        },
        "files": {},
    }


def to_excalidraw_json(topology: Topology, layout: dict[str, Position] | None = None) -> str:
    """Serialize the topology to a compact Excalidraw JSON string."""
    if layout is None:
        layout = layered_layout(topology)
    return json.dumps(to_excalidraw(topology, layout), indent=2)


def _origin(layout: dict[str, Position]) -> tuple[int, int]:
    min_layer = min((layer for layer, _order in layout.values()), default=0)
    min_order = min((order for _layer, order in layout.values()), default=0)
    return (min_layer, min_order)


def _coords(pos: Position, origin: tuple[int, int]) -> tuple[float, float]:
    layer = pos[0] - origin[0]
    order = pos[1] - origin[1]
    return (layer * LAYER_STRIDE + SHEET_SIZE, order * ORDER_STRIDE + SHEET_SIZE)


def _seed(name: str) -> int:
    return sum(ord(char) for char in name)
