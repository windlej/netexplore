"""Bundled platform drivers.

Importing this package has the side effect of registering every driver in the
global registry via the ``@register_platform`` decorator.
"""

from __future__ import annotations

from netexplore.platforms.impl.aruba_aoscx import ArubaAoscxDriver
from netexplore.platforms.impl.cisco_ios import CiscoIOSDriver
from netexplore.platforms.impl.cisco_nxos import CiscoNXOSDriver
from netexplore.platforms.impl.extreme_exos import ExtremeEXOSDriver
from netexplore.platforms.impl.fortinet_fortios import FortinetDriver
from netexplore.platforms.impl.juniper_junos import JuniperDriver

__all__ = [
    "ArubaAoscxDriver",
    "CiscoIOSDriver",
    "CiscoNXOSDriver",
    "ExtremeEXOSDriver",
    "FortinetDriver",
    "JuniperDriver",
]
