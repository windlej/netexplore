"""Juniper Junos platform driver.

Commands:
  * config:    ``show configuration``
  * version:   ``show version``
  * vlans:     ``show vlans``
  * neighbors: ``show lldp neighbors detail``
  * interfaces: ``show interfaces terse``

Note: Junos configs start with ``## Last commit: ...`` headers we strip in
``parse_config`` so diffs stay meaningful.
"""

from __future__ import annotations

import re

from netexplore.platforms.base import PlatformDriver, clean_config, register_platform
from netexplore.platforms.parsers import extract_kv, split_blocks
from netexplore.platforms.types import DeviceFacts, Interface, Neighbor, Vlan

_SKIP_HEADERS = ("## Last commit", "## Last changed")


@register_platform
class JuniperDriver(PlatformDriver):
    name = "juniper"
    netmiko_types = ("juniper", "juniper_junos", "juniper_mx", "juniper_junos_telnet")
    vendor = "Juniper"
    display_name = "Juniper Junos"

    command_config = "show configuration"
    command_vlans = "show vlans"
    command_neighbors = "show lldp neighbors detail"
    command_interfaces = "show interfaces terse"

    # -- config -------------------------------------------------------------------
    def parse_config(self, raw: str) -> str:
        lines: list[str] = []
        for line in raw.splitlines():
            if line.strip().startswith(_SKIP_HEADERS):
                continue
            lines.append(line)
        return clean_config("\n".join(lines))

    # -- version / facts ------------------------------------------------------------
    def parse_version(self, raw: str) -> str:
        lines = raw.splitlines()
        for line in lines:
            s = line.strip()
            if s.lower().startswith("hostname"):
                return s
        return lines[0].strip() if lines else "unknown"

    def build_facts(self, *, version_summary: str, **extra: str) -> DeviceFacts:
        hostname = version_summary
        if ":" in hostname:
            hostname = hostname.split(":", 1)[1].strip()
        model = ""
        junos_ver = ""
        for line in extra.get("raw_version", "").splitlines():
            if line.strip().startswith("Model:"):
                model = line.strip().split(":", 1)[1].strip()
            if line.strip().startswith("Junos:"):
                junos_ver = line.strip().split(":", 1)[1].strip()
        return DeviceFacts(
            hostname=hostname,
            vendor=self.vendor,
            model=model or None,
            os_version=junos_ver or version_summary or None,
            platform=self.name,
        )

    # -- vlans -----------------------------------------------------------------------
    def parse_vlans(self, raw: str) -> list[Vlan]:
        vlans: list[Vlan] = []
        for line in raw.splitlines():
            # Routing instance   VLAN name    Tag    Interfaces
            # default            default      1      ae0, ae1
            parts = line.split()
            if not parts:
                continue
            if parts[0].lower() == "routing" or parts[0].lower() == "default" and len(parts) < 3:
                continue
            # row: <routing-instance> <vlan-name> <tag> <interfaces...>
            if len(parts) >= 3 and parts[2].isdigit():
                vlan_name = parts[1]
                tag = int(parts[2])
                interfaces = parts[3:] if len(parts) > 3 else []
                vlans.append(
                    Vlan(
                        vlan_id=tag,
                        name=vlan_name,
                        status=None,
                        interfaces=[i for i in interfaces if i != "-"],
                    )
                )
        return vlans

    # -- neighbors (LLDP) --------------------------------------------------------------
    def parse_neighbors(self, raw: str) -> list[Neighbor]:
        neighbors: list[Neighbor] = []
        # Junos 'show lldp neighbors detail' has per-neighbor blocks separated
        # by a line of dashes. Each block contains 'Local interface: ...'.
        current_local: str | None = None
        for block in split_blocks(raw):
            m_local = re.search(r"Local interface:\s*([^\s,]+)", block)
            if m_local:
                current_local = m_local.group(1)
            dev = extract_kv(block, key="System name")
            if not dev:
                continue
            remote_int = extract_kv(block, key="Port id")
            neighbors.append(
                Neighbor(
                    local_int=current_local or "",
                    remote_device=dev,
                    remote_int=remote_int,
                    protocol="LLDP",
                )
            )
        return neighbors

    # -- interfaces --------------------------------------------------------------------
    def parse_interfaces(self, raw: str) -> list[Interface]:
        interfaces: list[Interface] = []
        for line in raw.splitlines():
            # Interface        Admin Link Proto Local   Remote
            # ge-0/0/0         up    up   inet   10.0.0.1/24
            parts = line.split()
            if not parts or parts[0].lower() in {"interface", "---"}:
                continue
            if set(line.strip()) <= {"-"}:  # underline
                continue
            name = parts[0]
            if name.endswith("."):  # skip table decoration
                name = name[:-1]
            admin = parts[1] if len(parts) > 1 else None
            oper = parts[2] if len(parts) > 2 else None
            ip = None
            if len(parts) >= 5 and parts[3].lower() == "inet":
                ip = parts[4]
            status: str | None = None
            if oper and (oper.lower() == "up" or oper.lower() == "down"):
                status = "up" if oper.lower() == "up" else "down"
            elif admin:
                status = admin
            interfaces.append(
                Interface(
                    name=name,
                    status=status,
                    ip=ip,
                    description=None,
                )
            )
        return interfaces
