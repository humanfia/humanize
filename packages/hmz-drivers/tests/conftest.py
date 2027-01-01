"""What every test of the drivers runs under: an owner that starts what an agent runs.

An agent starts nothing itself. One that a test makes and gives no owner has one here, as the
daemon is a driver's.
"""

from __future__ import annotations

import os
from dataclasses import replace
from itertools import count
from pathlib import Path
from typing import Any

import pytest

from hmz.coganchor import backends
from hmz.coganchor.agents.base import AgentBase, SessionBase

from .support.owner_scripted import Scripted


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
