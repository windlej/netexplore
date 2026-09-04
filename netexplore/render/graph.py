"""In-memory topology graph model shared by discovery and rendering.

The graph is *undirected* at the topology level: a link discovered by a CDP/
LLDP neighbor table on either end contributes the same edge, so edges are
deduplicated by their unordered device pair. Ports remain asymmetric so the
list/render views can show ``local_int -- remote_int`` on each side.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class TopologyNode:
    """A device in the topology graph."""

    device: str
    vendor: str | None = None
    site: str | None = None


@dataclass(frozen=True)
class TopologyEdge:
    """A link between two devices, with the port observed from each end."""

    source: str
    source_port: str | None
    target: str
    target_port: str | None

    def other(self, device: str) -> str:
        """Return the endpoint of this edge opposite ``device``."""
        if device == self.source:
            return self.target
        if device == self.target:
            return self.source
        raise KeyError(f"{device!r} is not an endpoint of this edge")


@dataclass
class Topology:
    """An undirected graph of device-to-device links."""

    nodes: dict[str, TopologyNode] = field(default_factory=dict)
    edges: list[TopologyEdge] = field(default_factory=list)
    _pairs: set[tuple[str, str]] = field(default_factory=set, init=False, repr=False)

    def add_node(
        self, device: str, *, vendor: str | None = None, site: str | None = None
    ) -> TopologyNode:
        """Add a node, merging metadata when it already exists."""
        existing = self.nodes.get(device)
        if existing is not None:
            self.nodes[device] = TopologyNode(
                device=device,
                vendor=vendor if vendor else existing.vendor,
                site=site if site else existing.site,
            )
            return self.nodes[device]
        node = TopologyNode(device=device, vendor=vendor, site=site)
        self.nodes[device] = node
        return node

    def add_edge(
        self,
        source: str,
        source_port: str | None,
        target: str,
        target_port: str | None,
    ) -> bool:
        """Add an edge, merging ports once and skipping self-loops/duplicates.

        Returns True when the edge was newly added. Only the first observed
        pair of ports is kept; duplicates add no state.
        """
        if source == target:
            return False
        pair = (source, target) if source < target else (target, source)
        if pair in self._pairs:
            return False
        self._pairs.add(pair)
        self.add_node(source)
        self.add_node(target)
        self.edges.append(
            TopologyEdge(source=source, source_port=source_port, target=target, target_port=target_port)
        )
        return True

    def neighbors(self, device: str) -> list[str]:
        """Return the devices directly linked to ``device``, sorted."""
        adjacent: list[str] = []
        for edge in self.edges:
            if edge.source == device:
                adjacent.append(edge.target)
            elif edge.target == device:
                adjacent.append(edge.source)
        return sorted(adjacent)

    def subgraph(self, root: str) -> Topology:
        """Return the connected component reachable from ``root``.

        Only the connected component containing ``root`` is kept (an empty
        graph when ``root`` is unknown).
        """
        keep: set[str] = set()
        if root in self.nodes:
            keep.add(root)
            frontier = [root]
            while frontier:
                current = frontier.pop()
                for name in self.neighbors(current):
                    if name not in keep:
                        keep.add(name)
                        frontier.append(name)
        return Topology.from_graph(self, keep)

    @classmethod
    def from_graph(cls, graph: Topology, keep: set[str]) -> Topology:
        """Build a new topology restricted to the ``keep`` device names."""
        topo = Topology()
        for name in sorted(keep):
            node = graph.nodes.get(name)
            if node is not None:
                topo.add_node(name, vendor=node.vendor, site=node.site)
        for edge in graph.edges:
            if edge.source in keep and edge.target in keep:
                topo.add_edge(edge.source, edge.source_port, edge.target, edge.target_port)
        return topo

    @classmethod
    def from_stored(
        cls, nodes: list[TopologyNode] | None = None, edges: list[TopologyEdge] | None = None
    ) -> Topology:
        """Reconstruct a topology from persisted rows."""
        topo = Topology()
        if nodes:
            for node in nodes:
                topo.add_node(node.device, vendor=node.vendor, site=node.site)
        if edges:
            for edge in edges:
                topo.add_edge(edge.source, edge.source_port, edge.target, edge.target_port)
        return topo

    def empty(self) -> bool:
        """Whether the graph has no nodes at all."""
        return not self.nodes
