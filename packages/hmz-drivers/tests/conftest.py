"""What every test of the drivers runs under: an owner that starts what an agent runs.

An agent starts nothing itself. One that a test makes and gives no owner has one here, as the
daemon is a driver's.
"""

from __future__ import annotations

import os
from dataclasses import replace
from itertools import count
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from hmz.harnessdrivers._engine import backends, providers
from hmz.harnessdrivers._engine.base import AgentBase, SessionBase
from tests.support import homes

from .support.owner_scripted import Scripted

if TYPE_CHECKING:
    from collections.abc import Iterator


@pytest.fixture(autouse=True)
def _finds_no_installed_agent(
    _no_real_agents: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Hides every coding agent installed here, where the test is one they are hidden from.

    A driver looks for a CLI on `PATH`, which :func:`tests.support.homes.hide_agents` narrows,
    then where an installer puts one: here to those places under the home, the test's own.
    """
    if not homes.hides_agents():
        return
    installed = backends._INSTALLED_AT  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
    under_home = tuple(one for one in installed if one.startswith("~"))
    monkeypatch.setattr(backends, "_INSTALLED_AT", under_home)


@pytest.fixture(autouse=True)
def _accounts_lent_end_with_their_test() -> Iterator[None]:
    """Has no test find the accounts, or the catalogues, that another's owner lent."""
    providers.begins()
    yield
    providers.begins()


@pytest.fixture(autouse=True)
def _owned(monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> None:
    """Gives each agent made without an owner one that holds it to nothing.

    Whose sessions work where the test opens them.
    """
    made, opened = AgentBase.__init__, SessionBase.__init__
    numbered = count()

    def makes(self: AgentBase, *rest: Any, **over: Any) -> None:
        made(self, *rest, **over)
        if self.is_owned:
            return
        at: Path = request.getfixturevalue("tmp_path")
        profile = backends.named(self.backend)
        user = None if profile is None else profile.directory(os.environ)
        owns = at / f"owner-{next(numbered)}"
        rooms = {name: owns / name for name in ("given", "unpacked")}
        for one in rooms.values():
            one.mkdir(parents=True)
        said: dict[str, Any] = {name: str(one) for name, one in rooms.items()}
        self.owned = Scripted(owns, user, self.backend).session(Path.cwd(), **said)
        vars(self)["_owned_by_test"] = self.owned.owner

    def opens(
        self: SessionBase,
        agent: AgentBase,
        cwd: str | os.PathLike[str] | None = None,
        *rest: Any,
        **over: Any,
    ) -> None:
        held, given_by = agent.owned, vars(agent).get("_owned_by_test")
        if cwd is not None and given_by is not None and held.owner is given_by:
            was, at = held.runs.cwd, str(cwd)
            rules = tuple(
                (at if path == was else path, access)
                for path, access in held.permit.rules
            )
            agent.owned = replace(
                held,
                runs=replace(held.runs, cwd=at),
                permit=replace(held.permit, cwd=at, rules=rules),
            )
        opened(self, agent, cwd, *rest, **over)

    monkeypatch.setattr(AgentBase, "__init__", makes)
    monkeypatch.setattr(SessionBase, "__init__", opens)
