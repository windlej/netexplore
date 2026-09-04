"""Zero-dependency ASCII box-drawing renderer for the layered topology.

Each device becomes a fixed-height box (top border, name, vendor, bottom
border) stacked vertically within its layer column. Edges are drawn with
Unicode box-drawing characters: horizontal runs between columns joined by a
vertical bus in the gap. The output is a plain string of newline-separated
lines, so both the CLI and the future Textual TUI can consume it unchanged.
"""

from __future__ import annotations

from collections import defaultdict
from typing import TypeAlias

from netexplore.render.graph import Topology, TopologyNode
from netexplore.render.layout import Position

Grid: TypeAlias = list[list[str]]

_BOX_PADDING = 4
_GAP_WIDTH = 5


def render_ascii(topology: Topology, layout: dict[str, Position]) -> str:
    """Render ``topology`` at the given ``layout`` to ASCII lines.

    ``layout`` maps device names to ``(layer, order)`` (see
    :func:`netexplore.render.layout.layered_layout`) and must cover every node.
    """
    if topology.empty():
        return "(no topology)"
    ranked = _rank_layers(topology, layout)
    if not ranked:
        return "(no topology)"
    columns = [_layer_column(nodes, layout) for nodes in ranked]
    frame, offsets, widths = _build_frame(columns)
    col_of = {node.device: layer for layer, nodes in enumerate(ranked) for node in nodes}
    centers = _center_rows(ranked)

    for edge in topology.edges:
        s_pos = layout.get(edge.source)
        t_pos = layout.get(edge.target)
        if s_pos is None or t_pos is None or edge.source == edge.target:
            continue
        if s_pos[0] == t_pos[0]:
            _draw_same_layer(frame, offsets, widths, col_of, centers, edge.source, edge.target)
        elif s_pos[0] > t_pos[0]:
            _draw_across(frame, offsets, widths, col_of, centers, edge.target, edge.source)
        else:
            _draw_across(frame, offsets, widths, col_of, centers, edge.source, edge.target)

    return "\n".join("".join(row).rstrip() for row in frame)


def _rank_layers(
    topology: Topology, layout: dict[str, Position]
) -> list[list[TopologyNode]]:
    """Return nodes grouped into per-layer lists, ordered within each layer."""
    layers: dict[int, list[TopologyNode]] = defaultdict(list)
    for name, (layer, _order) in layout.items():
        node = topology.nodes.get(name)
        if node is not None:
            layers[layer].append(node)
    ranked = [layers[layer] for layer in sorted(layers)]
    for nodes in ranked:
        nodes.sort(key=lambda node: layout[node.device][1])
    return ranked


def _layer_column(nodes: list[TopologyNode], layout: dict[str, Position]) -> list[str]:
    """Build the column text for one layer's boxes."""
    width = max(max((len(node.device), len(node.vendor or ""))) for node in nodes) + _BOX_PADDING
    lines: list[str] = []
    for index, node in enumerate(nodes):
        if index > 0:
            lines.append("")
        lines.extend(_box_lines(node, width))
    return lines


def _box_lines(node: TopologyNode, width: int) -> list[str]:
    """Return the four text lines of a device box at ``width`` characters."""
    inner = width - 2
    border = "+" + "-" * inner + "+"
    return [
        border,
        "|" + node.device.center(inner) + "|",
        "|" + (node.vendor or "").center(inner) + "|",
        border,
    ]


def _build_frame(
    columns: list[list[str]],
) -> tuple[Grid, list[int], list[int]]:
    """Merge layer columns into one grid; return grid, x offsets, widths."""
    col_widths = [len(column[0]) if column else 0 for column in columns]
    height = max((len(column) for column in columns), default=1)
    width = sum(col_widths) + _GAP_WIDTH * max(len(columns) - 1, 0)
    frame: Grid = [[" "] * width for _ in range(height)]
    offsets: list[int] = []
    widths: list[int] = []
    cursor = 0
    for column, col_width in zip(columns, col_widths, strict=True):
        offsets.append(cursor)
        widths.append(col_width)
        for row, line in enumerate(column):
            for col, char in enumerate(line):
                if cursor + col < width:
                    frame[row][cursor + col] = char
        cursor += col_width + _GAP_WIDTH
    return frame, offsets, widths


def _center_rows(ranked: list[list[TopologyNode]]) -> dict[str, int]:
    """Map each device to its name-line (center) row in the frame.

    A name sits on the second row of its box; boxes stack with a 1-row gap.
    """
    centers: dict[str, int] = {}
    for nodes in ranked:
        row = 0
        for node in nodes:
            centers[node.device] = row + 1
            row += 5
    return centers


def _draw_across(
    frame: Grid,
    offsets: list[int],
    widths: list[int],
    col_of: dict[str, int],
    centers: dict[str, int],
    source: str,
    target: str,
) -> None:
    """Draw an edge between adjacent layer columns through a shared bus."""
    s_row = centers[source]
    t_row = centers[target]
    s_col = col_of[source]
    t_col = col_of[target]
    s_right = offsets[s_col] + widths[s_col] - 1
    t_left = offsets[t_col]
    bus_x = min(s_right, t_left - 1) + 1 + max(0, (abs(t_left - s_right) - 2) // 2)

    _join(frame, s_row, s_right, "├")
    for col in range(s_right + 1, bus_x):
        _set(frame, s_row, col, "─")
    lo, hi = min(s_row, t_row), max(s_row, t_row)
    for row in range(lo, hi + 1):
        if row == s_row == t_row:
            _join(frame, row, bus_x, "─")
        elif row == s_row:
            _join(frame, row, bus_x, "├")
        elif row == t_row:
            _join(frame, row, bus_x, "┤")
        else:
            _join(frame, row, bus_x, "│")
    _join(frame, t_row, t_left, "┤")
    for col in range(bus_x + 1, t_left):
        _set(frame, t_row, col, "─")


def _draw_same_layer(
    frame: Grid,
    offsets: list[int],
    widths: list[int],
    col_of: dict[str, int],
    centers: dict[str, int],
    first: str,
    second: str,
) -> None:
    """Draw an edge between two nodes stacked in the same layer column.

    The link runs through a vertical spur in the gap to the right of the
    column, connecting each box's name row.
    """
    a_row, b_row = centers[first], centers[second]
    right = offsets[col_of[first]] + widths[col_of[first]] - 1
    bus_x = right + 2
    lo, hi = min(a_row, b_row), max(a_row, b_row)
    for row in range(lo, hi + 1):
        if row == lo == hi:
            _join(frame, row, right, "├")
            for col in range(right + 1, bus_x):
                _set(frame, row, col, "─")
            _join(frame, row, bus_x, "┤")
        elif row == lo:
            _join(frame, row, right, "├")
            for col in range(right + 1, bus_x):
                _set(frame, row, col, "─")
        elif row == hi:
            _join(frame, row, right, "┤")
            for col in range(right + 1, bus_x):
                _set(frame, row, col, "─")
        else:
            _join(frame, row, bus_x, "│")


def _set(frame: Grid, row: int, col: int, char: str) -> None:
    if 0 <= row < len(frame) and 0 <= col < len(frame[row]):
        frame[row][col] = char


def _join(frame: Grid, row: int, col: int, char: str) -> None:
    """Place a line character, upgrading to a junction when already occupied."""
    if not (0 <= row < len(frame) and 0 <= col < len(frame[row])):
        return
    current = frame[row][col]
    if current == " " or current == char:
        frame[row][col] = char
    elif current in ("│", "|"):
        if char in ("├", "┤", "┼", "│"):
            frame[row][col] = char
        else:
            frame[row][col] = "┼"
    elif current == "─":
        frame[row][col] = "┼" if char != "─" else "─"
    else:
        frame[row][col] = "┼"
