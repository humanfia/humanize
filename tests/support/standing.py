"""A run that reaches nothing outside its own process: what every unit test starts from.

Each of these replaces what would reach out of the process -- a build of `coganchor`, an env
driver imported and made -- with a stand-in. `tests/support/unit.py` applies every one to every
unit test; an integration test of a harness driver's agent run against stand-in processes applies
them itself, with those of the Python client of `coganchor`
(`packages/hmz-drivers/tests/support/client.py`).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from hmz.cli._internal.reach import ssh
from tests.support.cogs import VARIABLE
from tests.support.homes import setting

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

__all__ = [
    "coganchor",
    "coganchor_stand_in",
    "drivers_are_not_loaded",
    "offline",
]


def coganchor_stand_in(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """An empty file standing in for a build of `coganchor`."""
    stand_in = tmp_path_factory.mktemp("coganchor") / "coganchor"
    stand_in.write_text("")
    return stand_in


def coganchor(stand_in: Path) -> None:
    """`HUMANIZE_COGANCHOR` naming the stand-in, whatever is built or not.

    The command lines a unit test reads name `coganchor` by its path, and a unit test runs
    nothing: it must not depend on whether this checkout has a build of the crate, or where
    one is. A test about finding the build says for itself what the variable names.
    """
    setting(VARIABLE, value=str(stand_in))


def drivers_are_not_loaded(monkeypatch: pytest.MonkeyPatch) -> None:
    """An env driver that is never loaded, opening every machine as this one.

    Opening is asking the driver, imported into this process from a package of its own,
    which a unit test of another package does not load; and every run opens its own
    workspace, a machine of the `local` driver. So the host a test is handed answers as that
    driver does -- this machine, in the directory asked, nothing brought up -- and a test
    about another driver says for itself what its host answers.
    """
    from hmz.drivers.envdriving import hosting
    from hmz.envdrivers import Check, Sandbox

    class Here:
        def __init__(self, driver: Any) -> None:
            self.driver = driver

        async def can(self) -> frozenset[str]:
            return frozenset()

        async def open(self, config: Any, req: Any) -> Sandbox:
            del config
            return Sandbox(
                handle=req.name, target="local", workdir=req.workdir, managed=False
            )

        async def close(self, box: Any) -> None:
            del box

        async def check(self, config: Any) -> Check:
            del config
            return Check(ok=True)

        def stop(self) -> None:
            pass

    monkeypatch.setattr(hosting, "hosted", Here)


def offline(stand_in: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Every stand-in above at once, as every unit test runs under them."""

    def ssh_config(argv: list[str], **_: object) -> bytes:
        return f"hostname {argv[-1]}\ncontrolmaster false\n".encode()

    monkeypatch.setattr(ssh, "check_output", ssh_config)
    coganchor(stand_in)
    drivers_are_not_loaded(monkeypatch)
