"""Structured result types returned by platform drivers.

These normalize vendor-specific CLI output so that higher layers (snapshot,
topology, VLAN catalog) are vendor-agnostic.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Interface:
    """A single physical/logical interface."""

    name: str
    description: str | None = None
    vlan: int | None = None
    status: str | None = None  # up / down / administratively down
    vrf: str | None = None
    ip: str | None = None
    mac: str | None = None


@dataclass
class Vlan:
    """A VLAN discovered on a device."""

    vlan_id: int
    name: str
    status: str | None = None
    interfaces: list[str] = field(default_factory=list)


@dataclass
class Neighbor:
    """A CDP/LLDP-discovered neighbor on a local interface."""

    local_int: str
    remote_device: str
    remote_int: str | None = None
    protocol: str = "LLDP"  # 'CDP' or 'LLDP'


@dataclass
class DeviceFacts:
    """Normalized facts about a device."""

    hostname: str
    vendor: str
    model: str | None = None
    os_version: str | None = None
    serial: str | None = None
    uptime: str | None = None
    platform: str = ""


@dataclass
class CollectedState:
    """Everything a platform driver collected in one session."""

    config_raw: str
    facts: DeviceFacts | None = None
    vlans: list[Vlan] = field(default_factory=list)
    neighbors: list[Neighbor] = field(default_factory=list)
    interfaces: list[Interface] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        """Serialize for storage (git json / sqlite)."""
        return {
            "facts": self.facts.__dict__ if self.facts else None,
            "vlans": [v.__dict__ for v in self.vlans],
            "neighbors": [n.__dict__ for n in self.neighbors],
            "interfaces": [i.__dict__ for i in self.interfaces],
        }
