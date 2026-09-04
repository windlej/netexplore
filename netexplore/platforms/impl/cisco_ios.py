"""Cisco IOS / IOS-XE platform driver.

Collection commands:
  * running config: ``show running-config``
  * version:        ``show version``
  * vlans:          ``show vlan brief``
  * neighbors:      ``show cdp neighbors detail`` (CDP)
  * interfaces:     ``show interfaces status``

Parsing is tested against representative output; firmware quirks are expected
and parsers degrade gracefully rather than raising.
"""

from __future__ import annotations

import re

from netexplore.platforms.base import PlatformDriver, clean_config, register_platform
from netexplore.platforms.parsers import (
    extract_kv,
    parse_simple_table,
    split_blocks,
)
from netexplore.platforms.types import DeviceFacts, Interface, Neighbor, Vlan


@register_platform
class CiscoIOSDriver(PlatformDriver):
    name = "cisco_ios"
    netmiko_types: tuple[str, ...] = ("cisco_ios", "cisco_ios_xe", "cisco_ios_telnet")
    vendor = "Cisco"
    display_name = "Cisco IOS / IOS-XE"

    command_vlans = "show vlan brief"
    command_neighbors = "show cdp neighbors detail"
    command_interfaces = "show interfaces status"

    # -- config -----------------------------------------------------------------
    def parse_config(self, raw: str) -> str:
        return clean_config(raw)

    # -- version / facts ---------------------------------------------------------
    def parse_version(self, raw: str) -> str:
        """Return a short one-line version summary."""
        first = raw.strip().splitlines()
        if not first:
            return "unknown"
        return first[0].strip()

    def build_facts(self, *, version_summary: str, **extra: str) -> DeviceFacts:
        hostname = extra.get("hostname", "")
        model = ""
        m = re.search(r"\.(\S+-[A-Za-z0-9]+(?:-[A-Za-z0-9]+)?)\s+", version_summary)
        if m:
            model = m.group(1)
        if not model:
            m2 = re.search(r"(\bCisco\s+\S+)", version_summary)
            model = m2.group(1) if m2 else model
        uptime = ""
        # 'show version' tails with uptime lines; not always available here.
        return DeviceFacts(
            hostname=hostname,
            vendor=self.vendor,
            model=model or None,
            os_version=version_summary or None,
            uptime=uptime or None,
            platform=self.name,
        )

    # -- vlans --------------------------------------------------------------------
    def parse_vlans(self, raw: str) -> list[Vlan]:
        vlans: list[Vlan] = []
        for row in parse_simple_table(raw):
            vid_raw = row.get("vlan") or row.get("id")
            if not vid_raw or not vid_raw.isdigit():
                continue
            interfaces = []
            # Ports may wrap to a second column; gather from the row values.
            for col, val in row.items():
                if col in ("vlan", "name", "status"):
                    continue
                if "," in val:
                    interfaces.append(val)
            name = row.get("name", "")
            vlans.append(
                Vlan(
                    vlan_id=int(vid_raw),
                    name=name,
                    status=row.get("status"),
                    interfaces=interfaces,
                )
            )
        return vlans

    # -- neighbors (CDP) -----------------------------------------------------------
    def parse_neighbors(self, raw: str) -> list[Neighbor]:
        neighbors: list[Neighbor] = []
        for block in split_blocks(raw):
            device_id = extract_kv(block, key="Device ID")
            if not device_id:
                continue
            local = ""
            remote_int: str | None = None
            m = re.search(r"Interface:\s*(\S+),\s*Port ID \(outgoing port\):\s*(\S+)", block)
            if m:
                local, remote_int = m.group(1), m.group(2)
            else:
                m2 = re.search(r"Interface:\s*(\S+)", block)
                if m2:
                    local = m2.group(1)
            if not local:
                continue
            neighbors.append(
                Neighbor(
                    local_int=local,
                    remote_device=device_id,
                    remote_int=remote_int,
                    protocol="CDP",
                )
            )
        return neighbors

    # -- interfaces -----------------------------------------------------------------
    def parse_interfaces(self, raw: str) -> list[Interface]:
        interfaces: list[Interface] = []
        for row in parse_simple_table(raw):
            port = row.get("port") or row.get("interface")
            if not port:
                continue
            status = row.get("status")
            vlan_raw = row.get("vlan") or row.get("vlan_id")
            vlan: int | None = None
            if vlan_raw and vlan_raw.strip().isnumeric():
                vlan = int(vlan_raw)
            interfaces.append(
                Interface(
                    name=port,
                    description=row.get("name") or None,
                    vlan=vlan,
                    status=status,
                    ip=row.get("ip"),
                )
            )
        return interfaces
