"""Fortinet FortiOS platform driver.

Commands:
  * config:     ``show full-configuration``
  * version:    ``get system status``
  * vlans:      ``show system interface``  (VLANs are tagged subinterfaces)
  * neighbors:  ``get lldp neighbor-info`` (best-effort; varies by firmware)
  * interfaces: ``show system interface``

FortiOS `show` output redacts secret values, which is desirable for git storage.
"""

from __future__ import annotations

import re

from netexplore.platforms.base import PlatformDriver, clean_config, register_platform
from netexplore.platforms.parsers import extract_kv, split_blocks
from netexplore.platforms.types import DeviceFacts, Interface, Neighbor, Vlan


@register_platform
class FortinetDriver(PlatformDriver):
    name = "fortinet"
    netmiko_types = ("fortinet",)
    vendor = "Fortinet"
    display_name = "Fortinet FortiOS"

    command_config = "show full-configuration"
    command_version = "get system status"
    command_vlans = "show system interface"
    command_neighbors = "get lldp neighbor-info"
    command_interfaces = "show system interface"

    # -- config ---------------------------------------------------------------------
    def parse_config(self, raw: str) -> str:
        return clean_config(raw)

    # -- version / facts ---------------------------------------------------------------
    def parse_version(self, raw: str) -> str:
        ver = extract_kv(raw, key="Version")
        hostname = extract_kv(raw, key="Hostname")
        return f"{hostname or 'fortigate'} | {ver or 'unknown'}"

    def build_facts(self, *, version_summary: str, **extra: str) -> DeviceFacts:
        hostname = version_summary.split("|")[0].strip() if version_summary else ""
        os_ver = version_summary.split("|")[1].strip() if "|" in version_summary else None
        return DeviceFacts(
            hostname=hostname,
            vendor=self.vendor,
            os_version=os_ver or None,
            platform=self.name,
        )

    # -- shared interface/VLAN block parsing ---------------------------------------------
    def _parse_interface_blocks(self, raw: str) -> list[dict[str, dict[str, str | list[str]]]]:
        """Parse FortiOS 'config system interface' blocks into list of {
        name: {ip, vlanid, status, type, desc} }."""
        result: list[dict[str, dict[str, str | list[str]]]] = []
        current_name: str | None = None
        current: dict[str, str | list[str]] = {}
        for line in raw.splitlines():
            m = re.match(r'\s*edit\s+"([^"]+)"', line)
            if m:
                if current_name and "vlanid" in current:
                    result.append({current_name: current})
                current_name = m.group(1)
                current = {}
                continue
            m = re.match(r"\s*set\s+(\S+)\s+(.+)", line)
            if m and current_name is not None:
                key, value = m.group(1), m.group(2).strip()
                if key == "ip":
                    current["ip"] = value
                elif key == "vlanid":
                    current["vlanid"] = value
                elif key == "alias":
                    current["desc"] = value
                elif key == "status":
                    current["status"] = value
                elif key == "type":
                    current["type"] = value
        if current_name and "vlanid" in current:
            result.append({current_name: current})
        return result

    # -- vlans -------------------------------------------------------------------------------
    def parse_vlans(self, raw: str) -> list[Vlan]:
        vlans: list[Vlan] = []
        for block in self._parse_interface_blocks(raw):
            for name, attrs in block.items():
                vlanid = attrs.get("vlanid")
                if not isinstance(vlanid, str) or not vlanid.isdigit():
                    continue
                status = str(attrs.get("status", "")) or None
                vlans.append(
                    Vlan(
                        vlan_id=int(vlanid),
                        name=name,
                        status=status,
                        interfaces=[],
                    )
                )
        return vlans

    # -- interfaces --------------------------------------------------------------------------------
    def parse_interfaces(self, raw: str) -> list[Interface]:
        interfaces: list[Interface] = []
        for block in self._parse_interface_blocks(raw):
            for name, attrs in block.items():
                vlanid = attrs.get("vlanid")
                vlan: int | None = None
                if isinstance(vlanid, str) and vlanid.isdigit():
                    vlan = int(vlanid)
                interfaces.append(
                    Interface(
                        name=name,
                        description=str(attrs.get("desc", "")) or None,
                        vlan=vlan,
                        ip=str(attrs.get("ip", "")) or None,
                        status=str(attrs.get("status", "")) or None,
                    )
                )
        return interfaces

    # -- neighbors (best effort, firmware-dependent) ---------------------------------------------------
    def parse_neighbors(self, raw: str) -> list[Neighbor]:
        """Parse FortiOS 'get lldp neighbor-info' output.

        Format varies by FortiOS version. This parser handles a small set of
        known layouts; empty results simply mean 'unsupported on this firmware'.
        """
        neighbors: list[Neighbor] = []
        for block in split_blocks(raw):
            local = extract_kv(block, key="Port")
            if not local:
                continue
            dev = extract_kv(block, key="Name") or extract_kv(block, key="System Name")
            if not dev:
                continue
            remote_int = extract_kv(block, key="Remote Port")
            neighbors.append(
                Neighbor(
                    local_int=local,
                    remote_device=dev,
                    remote_int=remote_int,
                    protocol="LLDP",
                )
            )
        return neighbors
