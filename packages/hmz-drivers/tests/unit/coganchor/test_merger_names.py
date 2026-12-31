"""The names the cog knows Humanize's own mergers by, which are the ones Python gives them."""

from __future__ import annotations

import importlib
import json
import pkgutil
import re
from pathlib import Path

import pytest

import hmz.harnessdrivers
from hmz.coganchor import homes

#: The mergers the cog has a port of, and the names it matches.
PORTS = Path(__file__).parents[5] / "packages/coganchor/src/cog/mergers/mod.rs"

#: `<harness's id>:<what it merges>`.
NAME = re.compile(r"[a-z][a-z0-9-]*:[a-z]+\Z")


@pytest.fixture(scope="module", autouse=True)
def _every_driver() -> None:
    """Every module of Humanize's own harness drivers, imported."""
    for one in pkgutil.walk_packages(
        hmz.harnessdrivers.__path__, "hmz.harnessdrivers."
    ):
        importlib.import_module(one.name)
    for at in _drivers():
        for one in pkgutil.iter_modules([str(at)], f"{at.name}."):
            importlib.import_module(one.name)


def _drivers() -> list[Path]:
    """The package of each of Humanize's own harness drivers."""
    own = (Path(__file__).parents[3]).glob("*/hmz.toml")
    held = [one.parent for one in own if 'type = "harness-driver"' in one.read_text()]
    return [one / f"{one.name}_driver" for one in sorted(held)]


def _own() -> dict[str, homes.Merging]:
    """Every merger a module of Humanize's harness drivers made."""
    made = homes._MERGERS  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
    own = ("hmz.harnessdrivers.", *(f"{one.name}." for one in _drivers()))
    return {
        name: one for name, one in made.items() if f"{one.__module__}.".startswith(own)
    }


def test_the_cog_has_no_port_of_a_name_python_does_not_give() -> None:
    said = re.search(r"pub const NAMES[^=]*= \[(.*?)\];", PORTS.read_text(), re.DOTALL)
    assert said is not None

    ported = re.findall(r'"([^"]+)"', said[1])

    assert ported
    assert set(ported) <= set(_own())


def test_a_merger_of_humanizes_is_named_by_no_module() -> None:
    assert _own()
    for name in _own():
        assert NAME.match(name), name


def test_a_named_merger_is_said_by_its_name() -> None:
    for name, one in _own().items():
        assert homes.merged(one, {"x": 1}) == (name, json.dumps({"x": 1}))
