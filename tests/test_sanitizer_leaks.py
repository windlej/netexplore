"""Secrets the sanitizer once let through, and ordinary lines it must leave alone."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from netexplore.config.settings import Workspace
from netexplore.platforms.types import CollectedState, Interface
from netexplore.snapshot import SnapshotEngine
from netexplore.snapshot.sanitizer import sanitize_config

HEX = "0123456789abcdef" * 2  # made up; hex cannot carry a FAKE marker

LEAKS = {
    # Cisco
    "trap-host": "snmp-server host 10.0.0.1 version 2c FAKE1",
    "trap-host-vrf": "snmp-server host 10.0.0.1 vrf MGMT informs version 2c FAKE1 udp-port 162",
    "trap-host-bare": "snmp-server host 10.0.0.1 FAKE1",
    "numeric-community": "snmp-server community 48213 RO",
    "snmpv3-user": "snmp-server user u g v3 auth sha FAKE1 priv aes 128 FAKE2",
    "snmpv3-nxos": "snmp-server user u network-admin auth md5 FAKE1 priv aes-128 FAKE2 localizedkey",
    "key-chain": "key chain CORE\n key 1\n  key-string 7 FAKE1",
    "hsrp-text": " standby 1 authentication FAKE1",
    "vrrp-text": " vrrp 1 authentication text FAKE1",
    "hsrp-md5": " standby 1 authentication md5 key-string 7 FAKE1",
    "hsrp-nxos": "  authentication text FAKE1",
    "nhrp": " ip nhrp authentication FAKE1",
    "ospf-key": " ip ospf authentication-key 7 FAKE1",
    "ntp-hmac": "ntp authentication-key 1 hmac-sha2-256 FAKE1",
    "eigrp": "  authentication mode hmac-sha-256 7 FAKE1",
    "ospfv3-cipher": f" ipv6 ospf encryption ipsec spi 1 esp aes-cbc 128 {HEX} sha1 {HEX}",
    "sap-pmk": f"  sap pmk {HEX} mode-list gcm-encrypt",
    "wlan": " security wpa psk set-key ascii 0 FAKE1",
    "server-key": " client 10.0.0.1 server-key 7 FAKE1",
    "eem-token": "event manager environment _api_token FAKE1",
    "spaces-line": "line vty 0 4\n password FAKE1 FAKE2",
    "spaces-enable": "enable password level 7 FAKE1 FAKE2",
    "spaces-radius": "radius-server host 10.0.0.1 key FAKE1 FAKE2",
    "spaces-key-string": " key-string 0 FAKE1 FAKE2",
    "macsec-nxos": "   key-octet-string 7 FAKE1 cryptographic-algorithm AES_128_CMAC",
    # Aruba, Extreme
    "aruba-password": "user admin group administrators password ciphertext FAKE1",
    "aruba-key": "tacacs-server key ciphertext FAKE1",
    "aruba-snmpv3": "snmpv3 user u auth sha auth-pass ciphertext FAKE1 priv aes priv-pass ciphertext FAKE2",
    "aruba-trap": "snmp-server host 10.0.0.1 trap version v2c community FAKE1",
    "extreme-radius": 'configure radius mgmt-access primary shared-secret encrypted "FAKE1"',
    "extreme-community": 'configure snmpv3 add community "FAKE1" name "FAKE2" user "v1v2c_ro"',
    "extreme-account": 'configure account admin encrypted "FAKE1"',
    "extreme-new-account": 'create account admin bob "FAKE1"',
    "extreme-new-account-enc": 'create account admin bob encrypted "FAKE1"',
    "extreme-snmpv3": 'configure snmpv3 add user "u" authentication sha "FAKE1" privacy des "FAKE2"',
    "extreme-snmp": 'configure snmp add community readonly "FAKE1"',
    "extreme-snmp-enc": 'configure snmp add community readwrite encrypted "FAKE1"',
    # Fortinet
    "forti-quoted-space": 'set password "FAKE1 FAKE2"',
    "forti-passwd": 'set passwd "FAKE1"',
    "forti-psk-remote": 'set psksecret-remote "FAKE1"',
    "forti-enc-any": "set some-setting ENC FAKE1",
    "forti-snmp-name": 'config system snmp community\n    edit 1\n        set name "FAKE1"\n    next\nend',
    "forti-snmp-pwd": 'set auth-pwd "FAKE1"',
    "forti-api-key": 'set api-key "FAKE1"',
    "forti-header": 'set headers "Authorization: Bearer FAKE1"',
    "forti-http-headers": 'edit 1\n set key "X-Custom"\n set value "FAKE1"\nnext',
    "forti-webhook": 'set uri "hooks.slack.com/services/FAKE1"',
    "forti-body": 'set http-body "{\\"access_token\\": \\"FAKE1\\"}"',
    "forti-keytab": 'set keytab "FAKE1"',
    "forti-isis": 'set auth-password-l1 "FAKE1"',
    "private-key": 'set private-key "-----BEGIN ENCRYPTED PRIVATE KEY-----\nFAKE1\nFAKE2\n-----END ENCRYPTED PRIVATE KEY-----"',
    # Juniper
    "junos-trap-group": "trap-group FAKE1 {",
    "junos-community-name": 'community-name "FAKE1";',
    "junos-psk": 'pre-shared-key ascii-text "FAKE1"; ## SECRET-DATA',
    "junos-simple": 'simple-password "FAKE1";',
    "junos-md5": 'md5 1 key "FAKE1";',
    "junos-plain": 'plain-text-password-value "FAKE1";',
    "junos-key-chain": 'set security authentication-key-chains key-chain k key 1 secret "FAKE1"',
    # Anywhere
    "url": " path ftp://backup:FAKE1@10.0.0.1/x",
    "url-at-sign": " path ftp://backup:FAKE1@FAKE2@10.0.0.1/x",
    "url-token": " http get https://example.net/up?access_token=FAKE1",
    "text-pass": " description portal pass FAKE1",
    "text-pass-colon": " description portal pass: FAKE",
    "text-password-is": "the password is FAKE1",
    "text-pw": " description portal pw FAKE1",
    "text-pw-colon": " description portal pw: FAKE",
    "text-password-dash": " description Password - FAKE1",
    "url-bare-token": " http get https://FAKE1@example.net/x",
    "text-pin": " description door pin 48213",
    "bcrypt": "some setting $2b$12$FAKE1",
    "unknown-hex": f"some setting {HEX}",
}


@pytest.mark.parametrize("name", LEAKS)
def test_secret_is_hidden(name: str) -> None:
    scrubbed = sanitize_config(f"hostname r1\n{LEAKS[name]}\nend\n")
    leaked = any(secret in scrubbed for secret in ("FAKE", HEX, "48213"))
    assert not leaked
    assert scrubbed.startswith("hostname r1\n")
    assert scrubbed.endswith("\nend\n")


@pytest.mark.parametrize("name", LEAKS)
def test_scrubbing_twice_changes_nothing(name: str) -> None:
    once = sanitize_config(LEAKS[name])
    assert sanitize_config(once) == once


@pytest.mark.parametrize(
    "line",
    [
        "service password-encryption",
        "password encryption aes",
        "security passwords min-length 12",
        "key chain CORE",
        " tunnel key 100",
        "crypto key generate rsa modulus 2048",
        "ip ssh server algorithm hostkey rsa-sha2-256",
        " ip ospf authentication message-digest",
        " ip ospf authentication key-chain CORE",
        " standby 1 authentication md5 key-chain CORE",
        "ntp trusted-key 1",
        "snmp-server host 10.0.0.1 version 3 priv monitor",
        "snmp-server host 10.0.0.1 use-vrf management",
        "snmp-server group OPS v3 priv read ALL",
        "crypto ipsec transform-set T esp-aes 256 esp-sha256-hmac",
        " fingerprint " + HEX,
        "  pass log",
        " description bypass link, first pass done",
        " neighbor 10.0.0.1 send-community both",
        "set action pass",
        "set type password",
        'set fortitoken "FTK200EXAMPLE"',
        'set name "LAN"',
        "    password {",
        "authentication-algorithm sha1;",
        " http get http://10.0.0.1:8080/x",
        'set uuid "01234567-89ab-cdef-0123-456789abcdef"',
    ],
)
def test_ordinary_lines_are_left_alone(line: str) -> None:
    text = f"hostname r1\n{line}\nend\n"
    assert sanitize_config(text) == text


def test_snmp_names_are_hidden_only_inside_their_section() -> None:
    config = (
        'config system snmp community\n    edit 1\n        set name "FAKE1"\n    next\nend\n'
        'config system interface\n    edit "a"\n        set name "LAN"\n    next\nend\n'
    )
    scrubbed = sanitize_config(config)
    assert "FAKE1" not in scrubbed
    assert 'set name "LAN"' in scrubbed


def test_windows_line_endings_are_kept() -> None:
    assert sanitize_config("password FAKE1\r\nhostname r1\r\n") == (
        "password <REDACTED>\r\nhostname r1\r\n"
    )


def test_facts_sidecar_is_scrubbed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Descriptions reach the facts file as well as the config."""
    workspace = Workspace(home=tmp_path)
    workspace.inventory_path.write_text(
        "credentials:\n  - {name: c, username: u, password_env: NETEXPLORE_TEST_PW}\n"
        "devices:\n  - {name: r1, host: 10.0.0.1, platform: cisco_ios, creds: c}\n",
        encoding="utf-8",
    )
    state = CollectedState(
        config_raw="hostname r1\n",
        interfaces=[Interface(name="Gi0/0", description="portal pass FAKE1")],
    )
    engine = SnapshotEngine(workspace)
    monkeypatch.setattr(engine, "_collect_sanitized", lambda *_: ("hostname r1\n", state))
    (record,) = engine.snapshot_devices(["r1"])
    assert record.outcome == "ok"
    stored = (workspace.repo_path / "configs" / "r1.facts.json").read_text(encoding="utf-8")
    assert "FAKE1" not in stored
    assert json.loads(stored)["interfaces"][0]["name"] == "Gi0/0"
