"""Tests for the snapshot sanitizer.

Key guarantee: a shared-secret style password (e.g. ``cisco123``) must never
appear in any file under the snapshot repo, and sanitized output must be stable
across secret rotation (no diff churn).
"""

from __future__ import annotations

from netexplore.snapshot.sanitizer import REDACTED, Sanitizer, sanitize_config

CISCO_CONFIG = """\
Building configuration...

Current configuration : 4200 bytes
!
version 15.2
service timestamps debug datetime msec
!
hostname core-rtr01
!
enable secret 5 $1$abcd$efgh
!
username admin privilege 15 secret 5 $1$abcd$efgh
username operator password cisco123
!
snmp-server community s3cr3tCoM RW
!
interface GigabitEthernet0/0
 ip address 10.0.0.2 255.255.255.0
!
vlan 10
 name SERVERS
!
end
"""

JUNIPER_CONFIG = """\
system {
    host-name core-jr01;
    root-authentication {
        encrypted-password "$6$znMSOHneUhehUHF";
        authentication-key "$9$iGYBLJHsQNOKe5k";
    }
}
"""

FORTINET_CONFIG = """\
config system interface
    edit "wan1"
        set psksecret ENC 6d6f6e6b6579342e57626137465769
        set secret ENC 6d6f6e6b6579342e57626137465769
    next
end
"""


def test_shared_secret_password_never_appears() -> None:
    scrubbed = sanitize_config(CISCO_CONFIG)
    assert "cisco123" not in scrubbed
    assert "s3cr3tCoM" not in scrubbed


def test_all_secret_lines_redacted() -> None:
    scrubbed = sanitize_config(CISCO_CONFIG)
    assert REDACTED in scrubbed
    for marker in ("$1$abcd$efgh", "cisco123", "s3cr3tCoM"):
        assert marker not in scrubbed


def test_redaction_is_deterministic() -> None:
    assert sanitize_config(CISCO_CONFIG) == sanitize_config(CISCO_CONFIG)


def test_secret_rotation_does_not_change_scraped_output() -> None:
    pre = sanitize_config("username admin password cisco123")
    post = sanitize_config("username admin password anotherPass99")
    # The scrubbed text is identical regardless of the underlying secret.
    assert pre == post
    assert "anotherPass99" not in post


def test_non_secret_lines_are_preserved() -> None:
    scrubbed = sanitize_config(CISCO_CONFIG)
    assert "hostname core-rtr01" in scrubbed
    assert " ip address 10.0.0.2 255.255.255.0" in scrubbed
    assert "name SERVERS" in scrubbed
    assert "version 15.2" in scrubbed


def test_juniper_quoted_secrets_redacted() -> None:
    scrubbed = sanitize_config(JUNIPER_CONFIG)
    assert "znMSOHneUhehUHF" not in scrubbed
    assert "iGYBLJHsQNOKe5k" not in scrubbed
    assert "host-name core-jr01" in scrubbed


def test_fortinet_enc_secret_redacted() -> None:
    scrubbed = sanitize_config(FORTINET_CONFIG)
    assert "6d6f6e6b6579342e57626137465769" not in scrubbed
    assert "edit \"wan1\"" in scrubbed


def test_custom_rule() -> None:
    sanitizer = Sanitizer()  # no default secrets; only the custom rule applies
    sanitizer.add_rule(r"(?i)mysecret[:=]\s*\S+")
    assert sanitizer.scrub("mysecret=abc123") == REDACTED
    assert sanitizer.scrub("mysecret: 0xDEADBEEF") == REDACTED
