"""Layered (BFS) layout for the topology graph.

Breadth-first search from a chosen root assigns every device a *layer* equal to
its shortest-path distance from the root. Within a layer, devices are ordered
by name so the layout is fully deterministic for a given graph. Devices that
are unreachable from the root form their own trailing layers.

The result maps ``device -> (layer, order)``; renderers use it to place boxes
in columns (layers) and rows (order).
"""

from __future__ import annotations

from collections import deque
from typing import TypeAlias

from netexplore.render.graph import Topology

Position: TypeAlias = tuple[int, int]


def layered_layout(topology: Topology, root: str | None = None) -> dict[str, Position]:
    """Assign ``(layer, order)`` coordinates to every node.

    ``root`` picks the BFS starting device (default: the alphabetically first
    node). Disjoint components are laid out after the root's component, each in
    its own trailing layer block.
    """
    if topology.empty():
        return {}
    root_name = root if root is not None else min(topology.nodes)
    positions: dict[str, Position] = {}
    placed: set[str] = set()
    for component_root in [root_name, *(n for n in sorted(topology.nodes) if n != root_name)]:
        if component_root in placed:
            continue
        base = _next_free_layer(positions)
        for layer, names in _bfs_layers(topology, component_root):
            for order, name in enumerate(sorted(names)):
                positions[name] = (base + layer, order)
        placed |= _component(topology, component_root)
    return positions


def _bfs_layers(topology: Topology, root: str) -> list[tuple[int, set[str]]]:
    """Return ``(layer, devices)`` groups from a BFS over the component of root."""
    distance: dict[str, int] = {root: 0}
    queue: deque[str] = deque([root])
    while queue:
        device = queue.popleft()
        for neighbor in topology.neighbors(device):
            if neighbor not in distance:
                distance[neighbor] = distance[device] + 1
                queue.append(neighbor)
    grouped: dict[int, set[str]] = {}
    for device, layer in distance.items():
        grouped.setdefault(layer, set()).add(device)
    return sorted(grouped.items())


def _component(topology: Topology, seed: str) -> set[str]:
    """Return every device name in the connected component of ``seed``."""
    visited: set[str] = {seed}
    queue: deque[str] = deque([seed])
    while queue:
        current = queue.popleft()
        for neighbor in topology.neighbors(current):
            if neighbor not in visited:
                visited.add(neighbor)
                queue.append(neighbor)
    return visited


def _next_free_layer(positions: dict[str, Position]) -> int:
    """Return the smallest layer index not yet used by ``positions``."""
    used = {layer for layer, _order in positions.values()}
    layer = 0
    while layer in used:
        layer += 1
    return layer
