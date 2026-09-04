"""Tests for the platform registry, driver parsers, and collection via a fake connection."""

from __future__ import annotations

from typing import Any

import pytest

from netexplore.platforms import (
    get_platform,
    load_builtin_platforms,
    register_platform,
    registered_platforms,
)
from netexplore.platforms.base import PlatformDriver
from netexplore.platforms.types import CollectedState

load_builtin_platforms()

from tests.fixtures import (  # noqa: E402  (after side-effect registration)
    ARUBA_CONFIG,
    ARUBA_INT_BRIEF,
    ARUBA_LLDP,
    ARUBA_VERSION,
    ARUBA_VLANS,
    CISCO_IOS_CDP_DETAIL,
    CISCO_IOS_INT_STATUS,
    CISCO_IOS_RUNNING,
    CISCO_IOS_VERSION,
    CISCO_IOS_VLAN_BRIEF,
    CISCO_NXOS_INT_STATUS,
    CISCO_NXOS_VERSION,
    EXOS_CONFIG,
    EXOS_LLDP,
    EXOS_PORTS,
    EXOS_VERSION,
    EXOS_VLANS,
    FORTINET_CONFIG,
    FORTINET_INTERFACES,
    FORTINET_STATUS,
    JUNIPER_CONFIG,
    JUNIPER_INT_TERSE,
    JUNIPER_LLDP_DETAIL,
    JUNIPER_VERSION,
    JUNIPER_VLANS,
)


def _driver(name: str) -> PlatformDriver:
    cls = get_platform(name)
    assert cls is not None, f"platform {name!r} not registered"
    return cls()


# --------------------------------------------------------------------------
# Registry
# --------------------------------------------------------------------------


def test_all_builtins_registered() -> None:
    names = set(registered_platforms())
    assert {"cisco_ios", "cisco_nxos", "juniper", "fortinet", "extreme_exos", "aruba_aoscx"} <= names


def test_unknown_platform_is_none() -> None:
    assert get_platform("does-not-exist") is None


def test_register_duplicate_name_raises() -> None:
    with pytest.raises(ValueError, match="already registered"):
        register_platform(_driver("cisco_ios").__class__)


# --------------------------------------------------------------------------
# Cisco IOS
# --------------------------------------------------------------------------


def test_cisco_ios_config() -> None:
    cfg = _driver("cisco_ios").parse_config(CISCO_IOS_RUNNING)
    assert "hostname core-rtr01" in cfg
    assert cfg.strip() == cfg  # trimmed


def test_cisco_ios_version_and_facts() -> None:
    d = _driver("cisco_ios")
    summary = d.parse_version(CISCO_IOS_VERSION)
    assert "15.2(2)E7" in summary
    facts = d.build_facts(version_summary=summary, hostname="core-rtr01")
    assert facts.hostname == "core-rtr01"
    assert facts.vendor == "Cisco"
    assert facts.model  # some model extracted


def test_cisco_ios_vlans() -> None:
    vlans = _driver("cisco_ios").parse_vlans(CISCO_IOS_VLAN_BRIEF)
    by_id = {v.vlan_id: v for v in vlans}
    assert set(by_id) >= {1, 10, 20}
    assert by_id[10].name == "SERVERS"
    assert by_id[20].status == "active"


def test_cisco_ios_neighbors() -> None:
    nbrs = _driver("cisco_ios").parse_neighbors(CISCO_IOS_CDP_DETAIL)
    assert len(nbrs) == 2
    first = nbrs[0]
    assert first.remote_device == "dist-sw01"
    assert first.local_int == "GigabitEthernet0/1"
    assert first.remote_int == "GigabitEthernet0/24"
    assert first.protocol == "CDP"


def test_cisco_ios_interfaces() -> None:
    ints = _driver("cisco_ios").parse_interfaces(CISCO_IOS_INT_STATUS)
    by_name = {i.name: i for i in ints}
    assert by_name["Gi0/1"].status == "connected"
    assert by_name["Gi0/1"].vlan == 10
    assert by_name["Gi0/1"].description == "uplink to sw"
    assert by_name["Gi0/2"].vlan == 1


# --------------------------------------------------------------------------
# Cisco NX-OS
# --------------------------------------------------------------------------


def test_cisco_nxos_facts() -> None:
    d = _driver("cisco_nxos")
    summary = d.parse_version(CISCO_NXOS_VERSION)
    facts = d.build_facts(version_summary=summary, hostname="core-sw01")
    assert facts.vendor == "Cisco"
    assert "NX-OS" in (facts.os_version or "")


def test_cisco_nxos_interfaces() -> None:
    ints = _driver("cisco_nxos").parse_interfaces(CISCO_NXOS_INT_STATUS)
    by_name = {i.name: i for i in ints}
    assert by_name["Ethernet1/1"].vlan == 10
    assert by_name["Ethernet1/1"].description == "uplink to spine"
    assert by_name["Ethernet1/3"].status == "disabled"


# --------------------------------------------------------------------------
# Juniper
# --------------------------------------------------------------------------


def test_juniper_config_strips_commit_headers() -> None:
    cfg = _driver("juniper").parse_config(JUNIPER_CONFIG)
    assert "## Last commit" not in cfg
    assert "host-name core-jr01;" in cfg


def test_juniper_facts() -> None:
    d = _driver("juniper")
    summary = d.parse_version(JUNIPER_VERSION)
    facts = d.build_facts(version_summary=summary, raw_version=JUNIPER_VERSION)
    assert facts.hostname == "core-jr01"
    assert facts.model == "mx480"
    assert "22.4R3.9" in (facts.os_version or "")


def test_juniper_vlans() -> None:
    vlans = _driver("juniper").parse_vlans(JUNIPER_VLANS)
    by_id = {v.vlan_id: v for v in vlans}
    assert by_id[10].name == "mgmt"
    assert by_id[20].interfaces == ["ge-0/0/2"]


def test_juniper_neighbors() -> None:
    nbrs = _driver("juniper").parse_neighbors(JUNIPER_LLDP_DETAIL)
    assert len(nbrs) == 2
    assert nbrs[0].local_int == "ge-0/0/1"
    assert nbrs[0].remote_device == "dist-sw01"
    assert nbrs[0].remote_int == "ge-0/0/24"


def test_juniper_interfaces() -> None:
    ints = _driver("juniper").parse_interfaces(JUNIPER_INT_TERSE)
    by_name = {i.name: i for i in ints}
    assert by_name["ge-0/0/0"].ip == "10.0.3.2/24"
    assert by_name["ge-0/0/2"].status == "down"
    assert by_name["lo0"].ip == "127.0.0.1/32"


# --------------------------------------------------------------------------
# Fortinet
# --------------------------------------------------------------------------


def test_fortinet_config() -> None:
    cfg = _driver("fortinet").parse_config(FORTINET_CONFIG)
    assert "config system interface" in cfg


def test_fortinet_facts() -> None:
    d = _driver("fortinet")
    summary = d.parse_version(FORTINET_STATUS)
    facts = d.build_facts(version_summary=summary)
    assert facts.hostname == "edge-fw01"
    assert "7.4.1" in (facts.os_version or "")


def test_fortinet_vlans() -> None:
    vlans = _driver("fortinet").parse_vlans(FORTINET_INTERFACES)
    by_id = {v.vlan_id: v for v in vlans}
    assert by_id[10].name == "vlan10"
    assert by_id[20].name == "vlan20"


def test_fortinet_interfaces() -> None:
    ints = _driver("fortinet").parse_interfaces(FORTINET_INTERFACES)
    by_name = {i.name: i for i in ints}
    assert by_name["vlan10"].vlan == 10
    assert by_name["vlan10"].ip == "10.0.10.1 255.255.255.0"


# --------------------------------------------------------------------------
# Extreme EXOS
# --------------------------------------------------------------------------


def test_exos_config() -> None:
    cfg = _driver("extreme_exos").parse_config(EXOS_CONFIG)
    assert 'create vlan "server-vlan"' in cfg


def test_exos_facts() -> None:
    d = _driver("extreme_exos")
    summary = d.parse_version(EXOS_VERSION)
    facts = d.build_facts(version_summary=summary)
    assert "32.1.1.6" in (facts.os_version or "")


def test_exos_vlans() -> None:
    vlans = _driver("extreme_exos").parse_vlans(EXOS_VLANS)
    by_id = {v.vlan_id: v for v in vlans}
    assert by_id[1].name == "Default"
    assert by_id[10].name == "mgmt"
    assert set(by_id[20].interfaces) >= {"2", "3", "4"}


def test_exos_neighbors() -> None:
    nbrs = _driver("extreme_exos").parse_neighbors(EXOS_LLDP)
    assert len(nbrs) == 2
    assert nbrs[0].local_int == "2"
    assert nbrs[0].remote_device == "core-sw01"
    assert nbrs[0].remote_int == "Gi0/1"


def test_exos_interfaces() -> None:
    ints = _driver("extreme_exos").parse_interfaces(EXOS_PORTS)
    by_name = {i.name: i for i in ints}
    assert by_name["2"].status == "up"
    assert by_name["3"].status == "down"


# --------------------------------------------------------------------------
# Aruba OS-CX
# --------------------------------------------------------------------------


def test_aruba_config() -> None:
    cfg = _driver("aruba_aoscx").parse_config(ARUBA_CONFIG)
    assert 'hostname "dist-sw01"' in cfg


def test_aruba_facts() -> None:
    d = _driver("aruba_aoscx")
    summary = d.parse_version(ARUBA_VERSION)
    facts = d.build_facts(version_summary=summary, hostname="dist-sw01")
    assert "10.04.1000" in (facts.os_version or "")
    assert facts.hostname == "dist-sw01"


def test_aruba_vlans() -> None:
    vlans = _driver("aruba_aoscx").parse_vlans(ARUBA_VLANS)
    by_id = {v.vlan_id: v for v in vlans}
    assert by_id[10].name == "MGMT"
    assert by_id[20].status == "Up"


def test_aruba_neighbors() -> None:
    nbrs = _driver("aruba_aoscx").parse_neighbors(ARUBA_LLDP)
    assert len(nbrs) == 2
    assert nbrs[0].remote_device == "core-sw01"
    assert nbrs[0].local_int == "1/1/1"


def test_aruba_interfaces() -> None:
    ints = _driver("aruba_aoscx").parse_interfaces(ARUBA_INT_BRIEF)
    by_name = {i.name: i for i in ints}
    assert by_name["1/1/1"].status == "up"
    assert by_name["1/1/3"].status == "down"


# --------------------------------------------------------------------------
# Collection via a fake netmiko connection
# --------------------------------------------------------------------------


class _FakeConn:
    """Minimal stand-in for a netmiko connection that returns canned output."""

    def __init__(self, responses: dict[str, str]) -> None:
        self._responses = responses
        self.commands: list[str] = []

    def send_command(self, command: str) -> str:
        self.commands.append(command)
        return self._responses.get(command, "")


def _collect(driver_name: str, responses: dict[str, str]) -> CollectedState:
    return _driver(driver_name).collect(_FakeConn(responses))


def test_collect_ios_gathers_all_state() -> None:
    state = _collect(
        "cisco_ios",
        {
            "show running-config": CISCO_IOS_RUNNING,
            "show version": CISCO_IOS_VERSION,
            "show vlan brief": CISCO_IOS_VLAN_BRIEF,
            "show cdp neighbors detail": CISCO_IOS_CDP_DETAIL,
            "show interfaces status": CISCO_IOS_INT_STATUS,
        },
    )
    assert state.facts is not None
    assert len(state.vlans) >= 3
    assert len(state.neighbors) == 2
    assert len(state.interfaces) == 3
    # config_raw is stored verbatim
    assert "hostname core-rtr01" in state.config_raw


def test_collect_empty_responses_are_tolerated() -> None:
    state = _collect("cisco_ios", {"show running-config": CISCO_IOS_RUNNING})
    assert state.config_raw
    assert state.vlans == []
    assert state.neighbors == []
    assert state.interfaces == []
    assert state.facts is None


def test_collect_error_ok_for_optional_commands() -> None:
    state = _driver("cisco_ios").collect(_BrokenConn())
    assert "hostname" in state.config_raw
    assert state.facts is None  # version command failed -> skipped


class _BrokenConn:
    """Connection whose send_command only supports the config command."""

    def send_command(self, command: str) -> Any:
        if command == "show running-config":
            return CISCO_IOS_RUNNING
        raise RuntimeError(f"unsupported command {command}")
