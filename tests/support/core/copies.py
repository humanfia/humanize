"""Which clients keep a copy of their own of a helper of the SDK's, and which take the SDK's."""

from __future__ import annotations

import importlib
import tomllib
from typing import TYPE_CHECKING

from tests.support.core.variables import ROOT

if TYPE_CHECKING:
    import pytest

#: Every client of the daemon in Python, by the layer it is, with the package it is in.
CLIENTS = {
    "cli": "hmz-cli",
    "sdk": "hmz-sdk-python",
    "tui": "hmz-tui",
    "web": "hmz-web",
}


def copies(module: str, *among: str) -> tuple[str, ...]:
    """The clients that have a module of `_internal` of their own.

    One that has none is to take what it does from `hmz.sdk`: its package requires `hmz-sdk`,
    whose copy is always among those answered.

    Args:
      module: The module, by its path under `_internal`: `reach/daemon`, or `model` for a
        package.
      among: The clients that need what it does; every one where none is named.
    """
    found: list[str] = []
    for client in among or CLIENTS:
        package = ROOT / "packages" / CLIENTS[client]
        at = package / "src" / "hmz" / client / "_internal" / module
        if at.with_suffix(".py").is_file() or (at / "__init__.py").is_file():
            found.append(client)
            continue
        needs = tomllib.loads((package / "pyproject.toml").read_text())["project"]
        assert "hmz-sdk" in needs["dependencies"], (
            f"{client} has no {module}, nor the SDK's"
        )
    assert "sdk" in found, f"{module} is no module of the SDK"
    return tuple(found)


def finds_no_daemon(monkeypatch: pytest.MonkeyPatch) -> None:
    """Has no client of this process find an `hmz-daemon`, whichever copy it looks with."""
    for client in copies("reach/daemon"):
        finding = importlib.import_module(f"hmz.{client}._internal.reach.daemon")
        monkeypatch.setattr(finding, "found", lambda: None)
