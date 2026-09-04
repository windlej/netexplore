"""Aruba Networks OS-CX (AOS-CX) platform driver.

Commands:
  * config:     ``show running-config``
  * version:    ``show version``
  * vlans:      ``show vlan``
  * neighbors:  ``show lldp neighbor-info``
  * interfaces: ``show interface brief``
"""

from __future__ import annotations

import re

from netexplore.platforms.base import PlatformDriver, clean_config, register_platform
from netexplore.platforms.parsers import extract_kv, parse_simple_table
from netexplore.platforms.types import DeviceFacts, Interface, Neighbor, Vlan


@register_platform
class ArubaAoscxDriver(PlatformDriver):
    name = "aruba_aoscx"
    netmiko_types = ("aruba_aoscx",)
    vendor = "Aruba"
    display_name = "Aruba OS-CX"

    command_vlans = "show vlan"
    command_neighbors = "show lldp neighbor-info"
    command_interfaces = "show interface brief"

    # -- config ---------------------------------------------------------------------
    def parse_config(self, raw: str) -> str:
        return clean_config(raw)

    # -- version / facts -----------------------------------------------------------------
    def parse_version(self, raw: str) -> str:
        for line in raw.splitlines():
            s = line.strip()
            if "Version" in s and ":" in s:
                return s
        return raw.strip().splitlines()[0] if raw.strip() else "unknown"

    def build_facts(self, *, version_summary: str, **extra: str) -> DeviceFacts:
        ver = version_summary.split(":", 1)[1].strip() if ":" in version_summary else version_summary
        return DeviceFacts(
            hostname=extra.get("hostname", "") or "unknown",
            vendor=self.vendor,
            os_version=ver or None,
            platform=self.name,
        )

    # -- vlans -------------------------------------------------------------------------------
    def parse_vlans(self, raw: str) -> list[Vlan]:
        vlans: list[Vlan] = []
        rows = parse_simple_table(raw)
        for row in rows:
            vid = row.get("vlan")
            if vid and vid.isdigit():
                vlans.append(
                    Vlan(
                        vlan_id=int(vid),
                        name=row.get("name", ""),
                        status=row.get("status"),
                    )
                )
        return vlans

    # -- neighbors (best effort) --------------------------------------------------------------
    def parse_neighbors(self, raw: str) -> list[Neighbor]:
        neighbors: list[Neighbor] = []
        # OS-CX: entry blocks keyed by 'Port: <n>' and include 'Chassis-Name'.
        local: str | None = None
        for block in raw.split("\n\n"):
            if not block.strip():
                continue
            pm = re.search(r"Port:\s*(\S+)", block)
            if pm:
                local = pm.group(1)
            dev = extract_kv(block, key="Chassis-Name")
            if dev:
                neighbors.append(
                    Neighbor(
                        local_int=local or "",
                        remote_device=dev,
                        remote_int=None,
                        protocol="LLDP",
                    )
                )
        return neighbors

    # -- interfaces -------------------------------------------------------------------------------
    def parse_interfaces(self, raw: str) -> list[Interface]:
        interfaces: list[Interface] = []
        rows = parse_simple_table(raw)
        for row in rows:
            port = row.get("port") or row.get("interface")
            if not port:
                continue
            vlan_raw = row.get("vlan")
            vlan: int | None = None
            if vlan_raw and vlan_raw.isdigit():
                vlan = int(vlan_raw)
            interfaces.append(
                Interface(name=port, status=row.get("status"), vlan=vlan)
            )
        return interfaces
