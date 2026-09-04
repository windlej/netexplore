"""Platform drivers: abstraction, registry, and vendor implementations.

Usage::

    from netexplore.platforms import load_builtin_platforms, get_platform

    load_builtin_platforms()          # registers cisco_ios, cisco_nxos, ...
    driver_type = get_platform("fortinet")
    driver = driver_type()
"""

from __future__ import annotations

from netexplore.platforms.base import (
    PlatformDriver,
    PlatformError,
    clean_config,
    get_platform,
    load_builtin_platforms,
    parse_hostname,
    register_platform,
    registered_platforms,
)
from netexplore.platforms.types import (
    CollectedState,
    DeviceFacts,
    Interface,
    Neighbor,
    Vlan,
)

__all__ = [
    "CollectedState",
    "DeviceFacts",
    "Interface",
    "Neighbor",
    "PlatformDriver",
    "PlatformError",
    "Vlan",
    "clean_config",
    "get_platform",
    "load_builtin_platforms",
    "parse_hostname",
    "register_platform",
    "registered_platforms",
]
