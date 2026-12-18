"""`client.envdrivers`: the env drivers as typed calls through a mocked client."""

from __future__ import annotations

from typing import Any
from unittest import mock

import pytest

from hmz.sdk.families.envdrivers import Driver, EnvDrivers, Installed, Skipped

ONE: dict[str, Any] = {
    "id": "e2b",
    "name": "E2B",
    "description": "Sandboxes.",
    "origin": "flowverse",
    "verse": "team",
    "at": "/d/e2b",
    "object": "e2b_driver:E2B",
    "env_mixins": ["image"],
    "pool": "compute",
    "here_default": False,
    "dependencies": ["e2b>=1.5"],
    "requires_python": ">=3.12",
    "url": "",
    "installed": {
        "version": "v1",
        "commit": "c" * 40,
        "url": "https://example.com/e2b.tgz",
        "path": "e2b",
    },
    "site": "/c/site",
    "ready": True,
}

TYPED = Driver(
    "e2b",
    "E2B",
    "Sandboxes.",
    "flowverse",
    "team",
    "/d/e2b",
    "e2b_driver:E2B",
    ("image",),
    "compute",
    False,
    ("e2b>=1.5",),
    ">=3.12",
    "",
    Installed("v1", "c" * 40, "https://example.com/e2b.tgz", "e2b"),
    "/c/site",
    True,
)

KEPT: dict[str, Any] = {
    "env_drivers": [ONE],
    "shadowed": [ONE | {"origin": "builtin", "installed": None, "verse": ""}],
    "skipped": [{"at": "/w/x", "why": "it is not TOML"}],
}


@pytest.fixture
def client() -> mock.Mock:
    return mock.Mock(spec=["call", "heard"])


def test_the_drivers_are_listed_typed(client: mock.Mock) -> None:
    client.call.return_value = KEPT

    kept = EnvDrivers(client).list("/w")

    assert kept.drivers == (TYPED,)
    (shadowed,) = kept.shadowed
    assert (shadowed.origin, shadowed.installed) == ("builtin", None)
    assert kept.skipped == (Skipped("/w/x", "it is not TOML"),)
    assert kept.touched is None
    client.call.assert_called_once_with(
        "envdrivers.list", {"workspace": "/w"}, idem=None, seconds=None
    )


def test_one_is_got_installed_and_removed(client: mock.Mock) -> None:
    client.call.return_value = ONE | {"shadowed": []}
    shown = EnvDrivers(client).get("e2b")
    assert (shown.driver, shown.shadowed) == (TYPED, ())
    client.call.assert_called_with(
        "envdrivers.get", {"id": "e2b"}, idem=None, seconds=None
    )

    client.call.return_value = KEPT | {
        "said": "installed @team/e2b v1",
        "touched": ONE,
    }
    kept = EnvDrivers(client).install("@team/e2b", "v1", workspace="/w", idem="k")
    assert (kept.said, kept.touched) == ("installed @team/e2b v1", TYPED)
    client.call.assert_called_with(
        "envdrivers.install",
        {"source": "@team/e2b", "version": "v1", "workspace": "/w"},
        idem="k",
        seconds=None,
    )

    client.call.return_value = KEPT | {"said": "removed e2b", "removed": True}
    assert EnvDrivers(client).remove("e2b").answer["removed"] is True
    client.call.assert_called_with(
        "envdrivers.remove", {"id": "e2b"}, idem=None, seconds=None
    )
