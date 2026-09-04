"""Extreme Networks EXOS platform driver.

Commands:
  * config:     ``show configuration``
  * version:    ``show version``
  * vlans:      ``show vlan``
  * neighbors:  ``show lldp neighbors detail`` (best effort)
  * interfaces: ``show ports no-more``

EXOS formatting varies significantly across releases; parsers are lenient and
tested against representative v31+ output.
"""

from __future__ import annotations

import re

from netexplore.platforms.base import PlatformDriver, clean_config, register_platform
from netexplore.platforms.types import DeviceFacts, Interface, Neighbor, Vlan


@register_platform
class ExtremeEXOSDriver(PlatformDriver):
    name = "extreme_exos"
    netmiko_types = ("extreme", "extreme_exos", "extreme_netiron")
    vendor = "Extreme Networks"
    display_name = "Extreme Networks EXOS"

    command_config = "show configuration"
    command_version = "show version"
    command_vlans = "show vlan"
    command_neighbors = "show lldp neighbors detail"
    command_interfaces = "show ports no-more"

    # -- config ----------------------------------------------------------------------
    def parse_config(self, raw: str) -> str:
        lines = raw.splitlines()
        # EXOS annotates the config with banner/annotation lines; keep it as-is
        # except trimming blank edges (clean_config handles that).
        return clean_config("\n".join(lines))

    # -- version / facts -----------------------------------------------------------------
    def parse_version(self, raw: str) -> str:
        for line in raw.splitlines():
            s = line.strip()
            if "ExtremeXOS" in s and "version" in s.lower():
                return s
        return raw.strip().splitlines()[0] if raw.strip() else "unknown"

    def build_facts(self, *, version_summary: str, **extra: str) -> DeviceFacts:
        m = re.search(r"ExtremeXOS version\s+([^\s]+)", version_summary)
        os_ver = m.group(1) if m else version_summary or None
        switch_line = extra.get("raw_switch", "")
        hostname = ""
        # 'show switch' first data line contains the sysname in quotes.
        hm = re.search(r'SysName:\s*"([^"]+)"', switch_line) or re.search(
            r'(\S+)\s+\d+\.\d+\.\d+', switch_line
        )
        if hm:
            hostname = hm.group(1)
        return DeviceFacts(
            hostname=hostname or "unknown",
            vendor=self.vendor,
            os_version=os_ver,
            platform=self.name,
        )

    # -- vlans --------------------------------------------------------------------------------
    def parse_vlans(self, raw: str) -> list[Vlan]:
        vlans: list[Vlan] = []
        for line in raw.splitlines():
            # Name   VID  Protocol Addr  Flags  Ports
            # Default 1                     -----  *
            # mgmt   10                     -----  *:12
            parts = line.split()
            if not parts or parts[0].lower() == "name":
                continue
            if len(parts) >= 3 and parts[1].isdigit():
                name = parts[0]
                vid = int(parts[1])
                ports: list[str] = []
                # 'Flags' column then 'Ports' column: last cell(s) are ports.
                if len(parts) > 3:
                    ports = parts[3:]
                    if ports and "," in ports[0]:
                        ports = [p for p in ports[0].split(",") if p and p != "*"]
                vlans.append(Vlan(vlan_id=vid, name=name, status=None, interfaces=ports))
        return vlans

    # -- neighbors (best effort) -------------------------------------------------------------------
    def parse_neighbors(self, raw: str) -> list[Neighbor]:
        neighbors: list[Neighbor] = []
        local: str | None = None
        dev: str | None = None
        remote_port: str | None = None
        for line in raw.splitlines():
            s = line.strip()
            m = re.match(r"Local\s*Port\s*:\s*(\S+)", s)
            if m:
                local = m.group(1)
            m = re.match(r"Remote\s*Device\s*(?:Name|Id)\s*:\s*(\S+)", s)
            if m:
                dev = m.group(1)
            m = re.match(r"Remote\s*Port\s*(?:Id)?\s*:\s*(\S+)", s)
            if m:
                remote_port = m.group(1)
            if not s and dev:
                # EXOS separates neighbor entries with blank lines.
                neighbors.append(
                    Neighbor(
                        local_int=local or "",
                        remote_device=dev,
                        remote_int=remote_port,
                        protocol="LLDP",
                    )
                )
                local = dev = remote_port = None
        if dev:
            neighbors.append(
                Neighbor(
                    local_int=local or "",
                    remote_device=dev,
                    remote_int=remote_port,
                    protocol="LLDP",
                )
            )
        return neighbors

    # -- interfaces --------------------------------------------------------------------------------------
    def parse_interfaces(self, raw: str) -> list[Interface]:
        interfaces: list[Interface] = []
        for line in raw.splitlines():
            # EXOS 'show ports no-more': "<port>: <cfg> <state> ..."
            # e.g. "2: 1G --UP 10/100/1000BASE-T ... 1000 full up down ..."
            m = re.match(r"^\s*(\d+):\s+(\S+)\s+(\S+)\s+\S*\s*(\S+)?", line)
            if not m:
                continue
            port = m.group(1)
            cfg = m.group(2)
            state = m.group(3)
            status: str | None = None
            if "UP" in cfg or "UP" in state:
                status = "up"
            elif "DOWN" in cfg or "DOWN" in state:
                status = "down"
            interfaces.append(
                Interface(name=port, status=status, description=None, vlan=None)
            )
        return interfaces
