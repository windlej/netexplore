"""Machine-friendly plain-text edge list rendering.

``--format list`` prints one undirected link per line in the form
``device -- memory-friendly port triple`` that scripts can parse without any
rich or box-drawing markup.
"""

from __future__ import annotations

from netexplore.render.graph import Topology


def _port_label(port: str | None) -> str:
    if not port:
        return "-"
    return port


def _side(source_port: str | None, target_port: str | None) -> str:
    """Render the port pair between two devices in a parseable form.

    Symmetric-looking links (identical ports) collapse to a single token;
    otherwise the ``local:remote`` pair keeps the asymmetric case explicit.
    """
    s = _port_label(source_port)
    t = _port_label(target_port)
    if s == t:
        return s
    return f"{s}:{t}"


def edge_list_lines(topology: Topology) -> list[str]:
    """Return one plain line per edge.

    Each line reads ``<device> -- <ports>`` where ``<ports>`` is the collapsed
    local/remote port pair (see :func:`_side`).
    """
    seen: set[tuple[str, str]] = set()
    lines: list[str] = []
    for edge in sorted(topology.edges, key=lambda e: (e.source, e.target)):
        pair = (edge.source, edge.target) if edge.source < edge.target else (edge.target, edge.source)
        if pair in seen:
            continue
        seen.add(pair)
        source, target = edge.source, edge.target
        source_port, target_port = edge.source_port, edge.target_port
        if pair != (source, target):
            source, target = target, source
            source_port, target_port = target_port, source_port
        lines.append(f"{source} -- {_side(source_port, target_port)} -- {target}")
    return lines
