"""Deterministic scrubbing of secrets from device config text.

Every secret-ish value matched by the configured patterns is replaced with a
single constant (:data:`REDACTED`). Because the replacement is stable, a
rotated password produces *no* diff churn in the snapshot repo -- the scrubbed
output is byte-for-byte identical before and after a secret rotation.

The default pattern set covers the secrets typically embedded in device
running-configs:

  * enable/hashed secrets (Cisco type-5 ``$1$...``, type-8/9 ``$8$...``),
  * plaintext and encrypted passwords (``password foo``, ``password 7 <hex>``,
    type-6 AES blobs, ``password hash <sha>``),
  * Fortinet ``ENC <hex>`` blobs on password/secret/key/psk directives,
  * SNMP community strings,
  * SSH/IPSec/RADIUS/TACACS/OSPF keys and pre-shared keys (including Juniper
    ``encrypted-password``/``authentication-key`` blocks),
  * arbitrary ``secret``/``key``/``psk``/``community`` valued directives.

Rules are configurable: add/remove :class:`SanitizerRule` instances via
:meth:`Sanitizer.add_rule` or replace the whole set in the constructor.
"""

from __future__ import annotations

import re

REDACTED = "<REDACTED>"


class SanitizerRule:
    """A single secret-scrubbing rule.

    ``pattern`` is a case-insensitive regular expression applied to the whole
    config text. Every match is replaced with ``replacement`` (a ``re.sub``
    template, so ``\\1``-style backreferences work). The default replacement
    replaces the entire match with :data:`REDACTED`.
    """

    def __init__(self, pattern: str, replacement: str = REDACTED) -> None:
        self.pattern = re.compile(pattern, re.IGNORECASE)
        self.replacement = replacement

    def redact(self, text: str) -> str:
        """Replace every match of this rule with the configured replacement."""
        return self.pattern.sub(self.replacement, text)


DEFAULT_RULES: list[SanitizerRule] = [
    # Plaintext, type-7, type-6, password hashes, and Fortinet ENC passwords.
    SanitizerRule(
        r"(?<![\w-])(\bpassword\b\s+(?:\d+\s+|ENC\s+|hash\s+)?)\S+",
        r"\1<REDACTED>",
    ),
    # Enable secrets and inline secret directives (optionally type-typed/ENC).
    SanitizerRule(
        r"(?<![\w-])((?:\benable\b\s+)?\bsecret\b\s+(?:\d+\s+|ENC\s+)?)\S+",
        r"\1<REDACTED>",
    ),
    # Keys, pre-shared keys, SNMP communities, and OSPF md5 keys.
    SanitizerRule(
        r"(?<![\w-])((?:\bpre-shared-key\b|\bpsksecret\b|\bpsk\b|\bcommunity\b"
        r"|\bkey\b|\bmd5\b)\s+(?:\d+\s+|ENC\s+)?)\S+",
        r"\1<REDACTED>",
    ),
    # Juniper quoted secrets: encrypted-password / authentication-key "...".
    SanitizerRule(
        r"((?:\bencrypted-password\b|\bauthentication-key\b|\bpre-shared-key\b)\s+\")"
        r"[^\"]*\"",
        r'\1<REDACTED>"',
    ),
    # Standalone "$<type>$<hash>" blobs (Cisco type-5/8/9, Juniper $6$/$9$).
    SanitizerRule(r"\$\d\$(?:[^\s\";]+)"),
]


class Sanitizer:
    """Applies a sequence of :class:`SanitizerRule` patterns to config text."""

    def __init__(self, rules: list[SanitizerRule] | None = None) -> None:
        self._rules = rules or list(DEFAULT_RULES)

    def add_rule(self, pattern: str, replacement: str = REDACTED) -> None:
        """Append a bespoke rule from a raw regex pattern string."""
        self._rules.append(SanitizerRule(pattern, replacement))

    @property
    def rules(self) -> list[SanitizerRule]:
        """Return the rules currently applied, in order."""
        return self._rules

    def scrub(self, text: str) -> str:
        """Return ``text`` with every matched secret replaced by REDACTED."""
        out = text
        for rule in self._rules:
            out = rule.redact(out)
        return out


default_sanitizer = Sanitizer()


def sanitize_config(config: str, sanitizer: Sanitizer | None = None) -> str:
    """Scrub secrets from a config using the default (or a custom) sanitizer."""
    return (sanitizer or default_sanitizer).scrub(config)
