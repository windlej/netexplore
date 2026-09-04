"""Runtime resolution of device secrets from environment variables or the OS keyring.

Secret values (passwords) are never written to inventory YAML. A
:class:`~netexplore.inventory.models.CredentialProfile` stores only the *name*
of an environment variable (or a keyring entry) that holds the secret, which is
resolved here at connect time.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from netexplore.inventory.models import CredentialProfile


class SecretResolutionError(RuntimeError):
    """Raised when a required secret cannot be resolved."""


@dataclass(frozen=True)
class ResolvedCredential:
    """Fully resolved login material ready for a netmiko connection."""

    username: str
    password: str | None = None
    secret: str | None = None
    use_keys: bool = False

    def as_netmiko_kwargs(self, *, port: int | None = None) -> dict[str, object]:
        """Return kwargs suitable for ``netmiko.ConnectHandler``."""
        kwargs: dict[str, object] = {"username": self.username}
        if self.password is not None:
            kwargs["password"] = self.password
        if self.secret is not None:
            kwargs["secret"] = self.secret
        if self.use_keys:
            kwargs["use_keys"] = True
        if port is not None:
            kwargs["port"] = port
        return kwargs


def _from_env(name: str, *, kind: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise SecretResolutionError(
            f"environment variable {name!r} (holding {kind}) is not set or empty"
        )
    return value


def _from_keyring(keyring_user: str) -> str:
    try:
        import keyring  # imported lazily so the module is importable w/o keyringd

        value = keyring.get_password("netexplore", keyring_user)
    except Exception as exc:  # keyring backend failure should not crash the tool
        raise SecretResolutionError(
            f"failed to read keyring entry for {keyring_user!r}: {exc}"
        ) from exc
    if not value:
        raise SecretResolutionError(
            f"no keyring entry found for user {keyring_user!r} (service 'netexplore')"
        )
    return value


def resolve(profile: CredentialProfile) -> ResolvedCredential:
    """Resolve a credential profile into concrete secrets for a connection."""
    password: str | None = None
    secret: str | None = None

    if profile.password_env:
        password = _from_env(profile.password_env, kind="password")
    elif profile.keyring_user and not profile.use_keys:
        # Password stored in the keyring.
        password = _from_keyring(profile.keyring_user)

    if profile.secret_env:
        secret = _from_env(profile.secret_env, kind="enable secret")
    elif profile.keyring_user and not profile.use_keys:
        # A keyring entry is a single secret; it cannot also hold the enable
        # secret. For both password and enable secret use password_env + secret_env.
        pass

    if not profile.use_keys and password is None and secret is None:
        raise SecretResolutionError(
            f"profile {profile.name!r} has no resolvable secret "
            "(set password_env/secret_env or keyring_user)"
        )

    return ResolvedCredential(
        username=profile.username,
        password=password,
        secret=secret,
        use_keys=profile.use_keys,
    )
