"""`client.harnessdrivers`: the harness drivers as typed calls through a mocked client."""

from __future__ import annotations

from typing import Any
from unittest import mock

import pytest

from hmz.sdk.families.harnessdrivers import (
    HarnessDriverPackage,
    HarnessDrivers,
    Installed,
    Skipped,
    package,
)

ONE: dict[str, Any] = {
    "id": "toy",
    "name": "Toy Code",
    "description": "A stand-in.",
    "origin": "user",
    "verse": "",
    "at": "/d/toy",
    "object": "toy_driver:Toy",
    "aliases": ["toy-code"],
    "agent_mixins": ["fork"],
    "reflective": ["mcp"],
    "environment": False,
    "dependencies": ["six"],
    "requires_python": ">=3.13",
    "url": "",
    "installed": {
        "version": "current",
        "commit": "c" * 40,
        "url": "https://example.com/toy.tgz",
        "path": "",
    },
    "site": "/c/site",
    "ready": True,
    "loads": False,
    "error": "ImportError: no",
}

TYPED = HarnessDriverPackage(
    "toy",
    "Toy Code",
    "A stand-in.",
    "user",
    "",
    "/d/toy",
    "toy_driver:Toy",
    ("toy-code",),
    ("fork",),
    ("mcp",),
    False,
    ("six",),
    ">=3.13",
    "",
    Installed("current", "c" * 40, "https://example.com/toy.tgz", ""),
    "/c/site",
    True,
    False,
    "ImportError: no",
)

KEPT: dict[str, Any] = {
    "harness_drivers": [ONE],
    "shadowed": [ONE | {"origin": "builtin", "installed": None}],
    "skipped": [{"at": "/w/x", "why": "it is not TOML"}],
}


@pytest.fixture
def client() -> mock.Mock:
    return mock.Mock(spec=["call", "heard"])


def test_the_drivers_are_listed_typed(client: mock.Mock) -> None:
    client.call.return_value = KEPT

    kept = HarnessDrivers(client).list("/w")

    assert kept.harness_drivers == (TYPED,)
    (shadowed,) = kept.shadowed
    assert (shadowed.origin, shadowed.installed) == ("builtin", None)
    assert kept.skipped == (Skipped("/w/x", "it is not TOML"),)
    assert kept.touched is None
    client.call.assert_called_once_with(
        "harnessdrivers.list", {"workspace": "/w"}, idem=None, seconds=None
    )


def test_one_is_got_installed_and_removed(client: mock.Mock) -> None:
    client.call.return_value = ONE | {"shadowed": []}
    shown = HarnessDrivers(client).get("toy")
    assert (shown.driver, shown.shadowed) == (TYPED, ())
    client.call.assert_called_with(
        "harnessdrivers.get", {"id": "toy"}, idem=None, seconds=None
    )

    client.call.return_value = KEPT | {"said": "installed toy", "touched": ONE}
    kept = HarnessDrivers(client).install("/s/toy", workspace="/w", idem="k")
    assert (kept.said, kept.touched) == ("installed toy", TYPED)
    client.call.assert_called_with(
        "harnessdrivers.install",
        {"source": "/s/toy", "workspace": "/w"},
        idem="k",
        seconds=None,
    )

    client.call.return_value = KEPT | {"said": "removed toy", "removed": True}
    assert HarnessDrivers(client).remove("toy").answer["removed"] is True
    client.call.assert_called_with(
        "harnessdrivers.remove", {"id": "toy"}, idem=None, seconds=None
    )


def test_a_legacy_driver_reads_with_nothing_of_a_package() -> None:
    one = package({"id": "codex", "name": "Codex", "origin": "legacy"})

    assert (one.name, one.at, one.object, one.installed) == ("Codex", "", "", None)
    assert (one.environment, one.ready, one.loads) == (True, True, True)
