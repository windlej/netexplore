"""Platform driver abstraction layer.

A :class:`PlatformDriver` knows how to talk to one vendor family over SSH
(via netmiko) and turns raw CLI output into normalized
:mod:`netexplore.platforms.types` dataclasses.

Parsing methods are deliberately *pure* (take raw text, return data) so they
are trivial to unit-test without any live devices. The ``collect`` method
orchestrates a live netmiko session and calls each parser.
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from typing import Any

from netexplore.platforms.types import CollectedState, DeviceFacts, Interface, Neighbor, Vlan


class PlatformError(RuntimeError):
    """Base for platform-level failures."""


class PlatformDriver(ABC):
    """Abstract base class for all vendor drivers.

    Subclasses must define at minimum ``name``, ``netmiko_types``, the command
    strings, and the pure parsing methods.
    """

    #: Canonical name used in ``inventory.yaml`` ``platform:`` and in the
    #: plugin registry.
    name: str = ""

    #: The netmiko device_type(s) this driver maps to.
    netmiko_types: tuple[str, ...] = ()

    #: Vendor label shown in the UI ("Cisco", "Juniper", ...).
    vendor: str = ""

    #: Human-readable driver name ("Cisco IOS / IOS-XE", ...).
    display_name: str = ""

    # -- Raw command strings (override in subclasses) ------------------------
    command_config: str = "show running-config"
    command_version: str = "show version"
    command_vlans: str = "show vlan"
    command_neighbors: str = "show lldp neighbors detail"
    command_interfaces: str = "show interfaces"

    # -- Pure parsing: text -> structured data --------------------------------
    @abstractmethod
    def parse_config(self, raw: str) -> str:
        """Filter/clean a raw config for storage."""

    @abstractmethod
    def parse_version(self, raw: str) -> str:
        """Return a single-line version summary for facts."""

    @abstractmethod
    def parse_vlans(self, raw: str) -> list[Vlan]:
        """Parse ``command_vlans`` output."""

    @abstractmethod
    def parse_neighbors(self, raw: str) -> list[Neighbor]:
        """Parse ``command_neighbors`` output."""

    @abstractmethod
    def parse_interfaces(self, raw: str) -> list[Interface]:
        """Parse ``command_interfaces`` output."""

    @abstractmethod
    def build_facts(self, *, version_summary: str, **extra: str) -> DeviceFacts:
        """Build normalized facts from parsed version data."""

    # -- Live collection (netmiko) --------------------------------------------
    def collect(self, conn: Any) -> CollectedState:
        """Collect all state from an open netmiko connection."""
        config_raw = self._send(conn, self.command_config)
        state = CollectedState(config_raw=config_raw)

        raw_version = self._send(conn, self.command_version, error_ok=True)
        if raw_version:
            version_summary = self.parse_version(raw_version)
            state.facts = self.build_facts(version_summary=version_summary)

        raw_vlans = self._send(conn, self.command_vlans, error_ok=True)
        if raw_vlans:
            state.vlans = self.parse_vlans(raw_vlans)

        raw_neighbors = self._send(conn, self.command_neighbors, error_ok=True)
        if raw_neighbors:
            state.neighbors = self.parse_neighbors(raw_neighbors)

        raw_interfaces = self._send(conn, self.command_interfaces, error_ok=True)
        if raw_interfaces:
            state.interfaces = self.parse_interfaces(raw_interfaces)

        return state

    # -- Helpers ---------------------------------------------------------------
    def _send(self, conn: Any, command: str, *, error_ok: bool = False) -> str:
        """Run a command via netmiko; ``error_ok`` returns '' on failure."""
        try:
            out = conn.send_command(command)
            return "" if out is None else str(out)
        except Exception:
            if error_ok:
                return ""
            raise


# ---------------------------------------------------------------------------
# Registry + entry points
# ---------------------------------------------------------------------------

_PLATFORM_REGISTRY: dict[str, type[PlatformDriver]] = {}


def register_platform(cls: type[PlatformDriver]) -> type[PlatformDriver]:
    """Class decorator adding a driver to the registry."""
    name = getattr(cls, "name", "")
    if not name:
        raise ValueError(f"{cls.__name__} must define a non-empty 'name'")
    if name in _PLATFORM_REGISTRY:
        raise ValueError(f"platform already registered: {name!r}")
    if not getattr(cls, "vendor", ""):
        cls.vendor = name.split("_")[0].title()
    if not getattr(cls, "display_name", ""):
        cls.display_name = name.replace("_", " ").title()
    _PLATFORM_REGISTRY[name] = cls
    return cls


def registered_platforms() -> dict[str, type[PlatformDriver]]:
    """Return known platform drivers (built-ins + entry points)."""
    drivers = dict(_PLATFORM_REGISTRY)
    drivers.update(_load_entry_points())
    return drivers


def get_platform(name: str) -> type[PlatformDriver] | None:
    """Look up a registered platform driver type by name."""
    return registered_platforms().get(name)


def load_builtin_platforms() -> None:
    """Import all bundled driver modules so they self-register."""
    from netexplore.platforms import impl  # noqa: F401  (side-effect registration)


def _load_entry_points() -> dict[str, type[PlatformDriver]]:
    """Load external drivers exposing the 'netexplore.platforms' entry point."""
    from importlib.metadata import entry_points

    drivers: dict[str, type[PlatformDriver]] = {}
    group = "netexplore.platforms"
    for ep in entry_points(group=group):
        try:
            cls = ep.load()
            if isinstance(cls, type) and issubclass(cls, PlatformDriver):
                drivers[getattr(cls, "name", "")] = cls
        except Exception:  # never let a bad plugin break startup
            continue
    return drivers


# ---------------------------------------------------------------------------
# Shared parsing helpers used across drivers
# ---------------------------------------------------------------------------


def clean_config(config: str) -> str:
    """Normalize a config: strip leading/trailing blank lines, fix line endings."""
    lines = config.strip().splitlines()
    return "\n".join(lines)


def parse_hostname(raw: str) -> str:
    """Extract hostname from a ``show running-config`` or first line."""
    m = re.search(r"(?:^|\n)\s*hostname\s+([^\s\"]+)", raw)
    if m:
        return m.group(1)
    stripped = raw.strip()
    if not stripped:
        return ""
    return stripped.splitlines()[0].split()[0]
