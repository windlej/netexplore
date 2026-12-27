"""Deterministic scrubbing of secrets from device config text.

Every secret-ish value matched by the configured patterns is replaced with a
single constant (:data:`REDACTED`). Because the replacement is stable, a
rotated password produces *no* diff churn in the snapshot repo -- the scrubbed
output is byte-for-byte identical before and after a secret rotation.

The default rules cover secrets in Cisco, Aruba, Extreme, Fortinet and Juniper configs:
settings named like a secret, SNMP communities and users, routing and first-hop protocol
keys, private keys, URL and HTTP credentials, and values that look like a hash or a long hex
key. Free text such as descriptions is covered where a word like ``pass`` or ``password``
gives the secret away.

This is best effort, not a guarantee. A secret in a setting no rule knows is stored as it is,
so treat the snapshot repo as sensitive.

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


class SectionRule(SanitizerRule):
    """A rule that applies only between a ``config ...`` header and its ``end`` (FortiOS)."""

    def __init__(self, header: str, pattern: str, replacement: str = REDACTED) -> None:
        super().__init__(pattern, replacement)
        # Without a matching ``end`` the section runs to the end of the text.
        self.section = re.compile(
            rf"^([ \t]*){header}[ \t]*\r?$.*?(?:^\1end\b|\Z)",
            re.IGNORECASE | re.MULTILINE | re.DOTALL,
        )

    def redact(self, text: str) -> str:
        return self.section.sub(lambda match: super(SectionRule, self).redact(match[0]), text)


# -- Building blocks ---------------------------------------------------------------
# Rules never cross a line break unless they say so: ``\s`` would let ``key 1`` swallow the
# first word of the next line and leave the secret after it.
_WS = r"[ \t]+"

# A quoted or bare value. A closing ``;`` is kept, and an opening brace is not a value.
_VALUE = (
    r"(?![{\[][ \t]*\r?$)"
    r"(?:\"(?:[^\"\\\r\n]|\\.)*\"(?=[\s;,\])}]|$)|\S+?(?=;?(?:\s|$)))"
)

# Words between a setting and its secret, such as ``7``, ``ENC`` or ``ciphertext``. Taking one
# of them for the secret would leave the real one in place.
_QUALIFIERS = (
    r"(?:(?:\d{1,2}|(?-i:ENC)|hash|encrypted|ciphertext|cipher|plaintext|cleartext|ascii-text"
    rf"|hexadecimal|ascii|hex|local|remote|localized-key|is|-|level{_WS}\d+){_WS})*"
)

# Settings whose argument is a secret, with any prefix: ``server-key``, ``_api_token``.
_SECRET_NAME = (
    r"(?<![\w-])(?<!crypto )(?<!tunnel )[\w-]*(?:password|passwd|passphrase|passcode|secret|pwd|psk|pmk|keytab"
    r"|community-name|[_-]pass|(?<!forti)token|(?<!public-)(?<!trusted-)(?<!host)key"
    r"|key-(?:octet-)?string)(?:-remote|-value|-l[12])?(?![\w-])"
)

# What may follow such a name without being a secret.
_NOT_A_SECRET = (
    rf"(?!(?:encryption|address|hostname|chain|set-key){_WS})"
    rf"(?!\d+{_WS}(?:type|md5|hmac|cmac|sha|secret))"  # a key id, so the secret comes later
)


def _hide(before: str, value: str = _VALUE) -> SanitizerRule:
    """Keep what matches ``before`` and hide the value after it."""
    return SanitizerRule(rf"(?m)({before}){value}", rf"\1{REDACTED}")


DEFAULT_RULES: list[SanitizerRule] = [
    # -- Several lines ---------------------------------------------------------------
    SanitizerRule(r"-----BEGIN [A-Z ]*PRIVATE KEY-----(?s:.*?)-----END [A-Z ]*PRIVATE KEY-----"),
    # FortiOS keeps an SNMP community as a plain ``name``, and a header's value beside its key.
    SectionRule(
        "config system snmp community",
        rf"(?m)(\bset{_WS}name{_WS}){_VALUE}",
        rf"\1{REDACTED}",
    ),
    _hide(rf"\bset{_WS}key{_WS}[^\r\n]+\r?\n[ \t]*set{_WS}value{_WS}"),
    # -- A whole line: Cisco passwords may contain spaces --------------------------------
    _hide(
        rf"^[ \t]*(?:enable{_WS})?(?:secret|password){_WS}{_QUALIFIERS}",
        rf"(?!encryption{_WS})(?![\"{{\[])[^\r\n]+",
    ),
    _hide(
        rf"^[ \t]*(?:key-string|(?:radius|tacacs)-server\b[^\r\n]*?{_WS}key){_WS}{_QUALIFIERS}",
        r"(?![\"{\[])[^\r\n]+",
    ),
    # -- Extreme accounts: the password has no keyword of its own ---------------------------
    _hide(rf"\bcreate{_WS}account{_WS}\S+{_WS}(?:\"[^\"\r\n]*\"|\S+){_WS}{_QUALIFIERS}"),
    _hide(rf"\bconfigure{_WS}account{_WS}\S+{_WS}encrypted{_WS}"),
    # -- SNMP ------------------------------------------------------------------------
    _hide(
        rf"^[ \t]*snmp-server{_WS}host{_WS}\S+"
        rf"(?:{_WS}(?:(?:use-|filter-)?vrf|source-interface|udp-port){_WS}\S+"
        rf"|{_WS}(?:traps?|informs?)|{_WS}version{_WS}v?(?:1|2c))*{_WS}"
        r"(?!(?:version|(?:use-|filter-)?vrf|source-interface|udp-port|traps?|informs?"
        r"|community)(?:\s|$))"
    ),
    _hide(
        rf"^[ \t]*(?:snmp-server|snmpv3){_WS}user\b[^\r\n]*?\bauth{_WS}(?:md5|sha\S*){_WS}"
        rf"(?!auth-pass){_QUALIFIERS}"
    ),
    _hide(
        rf"^[ \t]*(?:snmp-server|snmpv3){_WS}user\b[^\r\n]*?\bpriv{_WS}"
        rf"(?:(?:des|3des|aes\S*){_WS})?(?:(?:128|192|256){_WS})?"
        rf"(?!(?:des|3des|aes\S*|128|192|256|priv-pass){_WS}){_QUALIFIERS}"
    ),
    _hide(rf"\bsnmpv3{_WS}add{_WS}community\b[^\r\n]*?\bname{_WS}"),
    _hide(
        rf"\bsnmpv3{_WS}add{_WS}user\b[^\r\n]*?\bauthentication{_WS}(?:md5|sha\S*){_WS}"
        rf"{_QUALIFIERS}"
    ),
    _hide(
        rf"\bsnmpv3{_WS}add{_WS}user\b[^\r\n]*?\bprivacy{_WS}(?:des|3des|aes\S*){_WS}"
        rf"(?:(?:128|192|256){_WS})?{_QUALIFIERS}"
    ),
    # A single digit is an encryption type only if something long follows it.
    _hide(
        rf"(?<![\w-])community{_WS}(?:read(?:only|write){_WS})?(?:encrypted{_WS})?(?:\d{_WS}(?=\S{{6}}))?"
    ),
    _hide(rf"(?<![\w-])trap-group{_WS}"),
    # -- Routing and first-hop protocols ---------------------------------------------------
    _hide(
        rf"\b(?:standby|vrrp|glbp|hsrp)(?:{_WS}\d+)?{_WS}authentication{_WS}(?:text{_WS})?"
        rf"(?!(?:md5|text){_WS})"
    ),
    _hide(rf"^[ \t]*authentication{_WS}text{_WS}"),
    _hide(rf"\bnhrp{_WS}authentication{_WS}"),
    _hide(
        rf"-key{_WS}\d+{_WS}(?:type{_WS})?(?:md5|hmac\S*|cmac\S*|sha\S*){_WS}"
        rf"(?:value{_WS})?{_QUALIFIERS}"
    ),
    _hide(rf"\bmode{_WS}hmac-sha-256{_WS}{_QUALIFIERS}"),
    _hide(rf"\besp{_WS}(?:des|3des|aes-cbc){_WS}(?:(?:128|192|256){_WS})?{_QUALIFIERS}"),
    _hide(rf"(?<![\w-])(?:md5|sha1){_WS}(?!key-(?:string|chain)\b)(?!\d+{_WS}key\b){_QUALIFIERS}"),
    # -- Anything named like a secret ------------------------------------------------------
    _hide(rf"{_SECRET_NAME}{_WS}{_NOT_A_SECRET}{_QUALIFIERS}"),
    _hide(rf"{_SECRET_NAME}[\\\"]*[ \t]*[:=][ \t]*[\\\"]*"),
    _hide(rf"\b(?-i:ENC){_WS}"),
    # -- HTTP and URLs ---------------------------------------------------------------------
    _hide(rf"\bset{_WS}headers{_WS}"),
    _hide(r"\bauthorization[\\\"]*[ \t]*:[ \t]*", r"[^\"\r\n]+"),
    _hide(
        r"\b(?:hooks\.slack\.com|webhook\.office\.com|discord(?:app)?\.com/api/webhooks)/",
        r"[^\s\"]+",
    ),
    SanitizerRule(r"(://[^\s:/@\"]+:)\S+@", rf"\1{REDACTED}@"),
    SanitizerRule(r"(\bhttps?://)[^\s:/@\"]+@", rf"\1{REDACTED}@"),
    # -- Free text, such as descriptions -----------------------------------------------------
    # ``pass`` and ``pw`` are ordinary words, so without a colon the next word must contain a digit.
    _hide(r"(?<![a-z])(?:pass|pw)[ \t]*[:=][ \t]*"),
    _hide(rf"(?<![a-z])(?:pass|pw){_WS}(?=\S*\d)"),
    _hide(r"(?<![a-z])pin[ \t]*[:=]?[ \t]*", r"\d{4,}"),
    # -- By shape, wherever they are ---------------------------------------------------------
    # "$<type>$<hash>": Cisco type 5/8/9, Juniper $6$/$9$, bcrypt, yescrypt.
    SanitizerRule(r"\$(?:\d{1,2}|2[abxy]|y)\$[^\s\";]+"),
    # 128 bits or more of hex. Certificate fingerprints are public.
    SanitizerRule(
        r"(?<![0-9a-z])(?<!fingerprint )(?<!fingerprint \")(?:0x)?[0-9a-f]{32,}(?![0-9a-z])"
    ),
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
