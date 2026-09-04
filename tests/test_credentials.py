"""Tests for credential profile resolution (env vars / keyring)."""

from __future__ import annotations

import pytest

from netexplore.inventory.credentials import (
    SecretResolutionError,
    resolve,
)
from netexplore.inventory.models import CredentialProfile


def test_resolve_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MY_PW", "hunter2")
    monkeypatch.setenv("MY_SECRET", "enable-secret")
    profile = CredentialProfile(
        name="c1", username="admin", password_env="MY_PW", secret_env="MY_SECRET"
    )
    cred = resolve(profile)
    assert cred.username == "admin"
    assert cred.password == "hunter2"
    assert cred.secret == "enable-secret"
    assert cred.use_keys is False


def test_resolve_missing_env_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NOPE_PW", raising=False)
    profile = CredentialProfile(name="c1", username="admin", password_env="NOPE_PW")
    with pytest.raises(SecretResolutionError, match="NOPE_PW"):
        resolve(profile)


def test_no_secret_configured_raises() -> None:
    profile = CredentialProfile(name="c1", username="admin")
    with pytest.raises(SecretResolutionError, match="no resolvable secret"):
        resolve(profile)


def test_netmiko_kwargs_shape() -> None:
    from netexplore.inventory.credentials import ResolvedCredential

    cred = ResolvedCredential(username="u", password="pw")
    kwargs = cred.as_netmiko_kwargs(port=2222)
    assert kwargs["username"] == "u"
    assert kwargs["password"] == "pw"
    assert kwargs["port"] == 2222


def test_use_keys_profile_resolution(monkeypatch: pytest.MonkeyPatch) -> None:
    profile = CredentialProfile(name="c1", username="u", use_keys=True)
    cred = resolve(profile)
    assert cred.use_keys is True
    kwargs = cred.as_netmiko_kwargs()
    assert kwargs["use_keys"] is True
