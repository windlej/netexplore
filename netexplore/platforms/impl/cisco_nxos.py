"""Cisco NX-OS platform driver.

Commands:
  * config:    ``show running-config``
  * version:   ``show version``
  * vlans:     ``show vlan brief``
  * neighbors: ``show cdp neighbors detail`` (CDP)
  * interfaces: ``show interface status``
"""

from __future__ import annotations

import re

from netexplore.platforms.base import register_platform
from netexplore.platforms.impl.cisco_ios import CiscoIOSDriver
from netexplore.platforms.types import DeviceFacts, Neighbor


@register_platform
class CiscoNXOSDriver(CiscoIOSDriver):
    name = "cisco_nxos"
    netmiko_types: tuple[str, ...] = ("cisco_nxos",)
    vendor = "Cisco"
    display_name = "Cisco NX-OS (Nexus)"

    command_interfaces = "show interface status"

    def build_facts(self, *, version_summary: str, **extra: str) -> DeviceFacts:
        hostname = extra.get("hostname", "")
        model = ""
        m = re.search(r"\b(\w+)\s+(\d+)\(", version_summary)
        if m:
            model = f"{m.group(1)} {m.group(2)}"
        return DeviceFacts(
            hostname=hostname,
            vendor=self.vendor,
            model=model or None,
            os_version=version_summary or None,
            platform=self.name,
        )

    def parse_neighbors(self, raw: str) -> list[Neighbor]:
        # NX-OS CDP detail has the same shape as IOS.
        return super().parse_neighbors(raw)
