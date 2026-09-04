"""Pydantic models describing the network inventory and credential profiles."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator


class CredentialProfile(BaseModel):
    """A named credential set.

    Secrets are never stored in plaintext on disk. Instead we store:
      * ``username`` - the login user (safe to keep in YAML), and
      * a reference to an external secret source (env var / keyring).

    The actual password/secret is resolved at runtime by
    :mod:`netexplore.inventory.credentials`.
    """

    model_config = ConfigDict(extra="forbid")

    name: str = Field(description="Unique name used to reference this profile.")
    username: str = Field(description="Login username.")
    password_env: str | None = Field(
        default=None, description="Name of env var holding the password."
    )
    secret_env: str | None = Field(
        default=None, description="Name of env var holding the enable/secret."
    )
    keyring_user: str | None = Field(
        default=None,
        description="Keyring username; if set, secrets come from the OS keyring.",
    )
    port: int | None = Field(default=None, description="Optional SSH port override.")
    use_keys: bool = Field(default=False, description="Use SSH keys instead of password.")


class Device(BaseModel):
    """A single network device to manage/snapshot."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(description="Unique hostname used as the snapshot filename.")
    host: str = Field(description="Hostname or IP address to connect to.")
    platform: str = Field(
        description=(
            "netmiko device_type / netexplore platform key, e.g. 'cisco_ios', "
            "'juniper_junos', 'fortinet', 'extreme_exos', 'aruba_aoscx'."
        )
    )
    creds: str = Field(description="Name of a CredentialProfile to use.")
    site: str | None = Field(default=None, description="Site/location grouping.")
    role: str | None = Field(
        default=None, description="Role grouping (e.g. core/dist/access/firewall)."
    )
    tags: list[str] = Field(default_factory=list, description="Arbitrary tags.")
    port: int | None = Field(default=None, description="Override credential port.")
    timeout: float = Field(
        default=30.0, ge=1.0, description="Per-command timeout in seconds."
    )

    def effective_port(self, profile: CredentialProfile) -> int:
        """Resolve the SSH port, preferring the device override."""
        return self.port or profile.port or 22

    @field_validator("name")
    @classmethod
    def _name_not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("device name must not be blank")
        return v.strip()


class Site(BaseModel):
    """Optional site metadata."""

    model_config = ConfigDict(extra="ignore")

    name: str
    description: str | None = None


class Inventory(BaseModel):
    """Top-level parsed inventory file."""

    credentials: list[CredentialProfile] = Field(default_factory=list)
    devices: list[Device] = Field(default_factory=list)
    sites: dict[str, Site] = Field(default_factory=dict)

    def credential(self, name: str) -> CredentialProfile:
        for prof in self.credentials:
            if prof.name == name:
                return prof
        raise KeyError(f"credential profile not found: {name!r}")

    def device(self, name: str) -> Device:
        for dev in self.devices:
            if dev.name == name:
                return dev
        raise KeyError(f"device not found: {name!r}")

    def devices_for_site(self, site: str | None, role: str | None) -> list[Device]:
        """Filter devices by optional site and role."""
        result = self.devices
        if site is not None:
            result = [d for d in result if d.site == site]
        if role is not None:
            result = [d for d in result if d.role == role]
        return result
