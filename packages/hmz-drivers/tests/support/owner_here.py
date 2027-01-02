"""An owner that starts programs, in this very process: with no wire between them."""

from __future__ import annotations

import base64
import errno
from concurrent.futures import Future
from itertools import count
from typing import TYPE_CHECKING, Any, cast

from hmz.harnessdrivers._engine.owned import (
    Missing,
    Owned,
    Owner,
    Permit,
    Refused,
    Runs,
)

from .harness_programs import Programs

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

    import pytest

    from hmz.harnessdrivers._engine.base import AgentBase
    from hmz.harnessdrivers._engine.config import AgentConfig


class Here:
    """One, whose programs are really run.

    Attributes:
      owner: What the engine asks.
      programs: What answers it.
      asked: Everything it was asked, in order: `(method, params)`.
    """

    def __init__(self, at: Path, harness: str = "switched") -> None:
        self.at = at
        (at / "work").mkdir(exist_ok=True)
        self.on: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {}
        self.asked: list[tuple[str, dict[str, Any]]] = []
        self.owner = Owner(self._asks)
        self.programs = Programs(cast("Any", self), at, harness)

    def session(
        self, name: str = "s1", rules: Sequence[tuple[str, str]] = (), **over: Any
    ) -> Owned:
        """A session whose CLI runs here, held to nothing or to those rules."""
        given, unpacked = (self.at / name / one for one in ("given", "unpacked"))
        for one in (given, unpacked):
            one.mkdir(parents=True, exist_ok=True)
        said: dict[str, Any] = {
            "where": "here",
            "cwd": str(self.at / "work"),
            "home": None,
            "kept": None,
            "given": str(given),
            "unpacked": str(unpacked),
            "skills": None,
            "answers": False,
            "fenced": bool(rules),
            "native": False,
            "tools": ("tools",),
            "hook": ("hook",),
            **over,
        }
        self.programs.opened[name] = {"runs": said}
        permit = Permit(
            rules=tuple(rules), cwd=said["cwd"], online=True, fenced=bool(rules)
        )
        self.programs.permits[name] = permit
        return Owned(owner=self.owner, session=name, runs=Runs(**said), permit=permit)

    def loses(self) -> None:
        """Kills the program started last, and waits until the engine has heard that it ended."""
        last = self.programs.last()
        last.ran.kill()
        assert last.told.wait(30)

    def of(self, method: str) -> list[dict[str, Any]]:
        return [params for name, params in self.asked if name == method]

    def _asks(
        self, method: str, given_up: Any = None, /, **params: Any
    ) -> dict[str, Any]:
        del given_up
        self.asked.append((method, params))
        said = self.on[method](params)
        if "error" not in said:
            return said
        why = said["error"]
        missing = why["data"]["kind"] == "HarnessNotInstalled"
        made = (Missing if missing else Refused)(errno.ENOENT, why["message"])
        made.kind = why["data"]["kind"]
        raise made

    # ------------------------------------------------------- what the programs call

    def start(self, method: str, /, **params: Any) -> Future[None]:
        taken: Future[None] = Future()
        answers = (lambda: taken.set_result(None),) * 2
        if method == "process.output":
            data = base64.b64decode(params["data"])
            self.owner.output(params["process"], params["stream"], data, *answers)
        else:
            self.owner.exited(
                params["process"], params["code"], params["signal"], *answers
            )
        return taken

    def call(self, method: str, /, **params: Any) -> None:
        self.start(method, **params).result(60)


def owning(
    made: type[AgentBase],
    harness: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    **said: Any,
) -> Here:
    """Has each agent of a class have an owner that starts its CLI, as its driver has one.

    It starts what is of no session too. Held to nothing, but by
    :func:`~.owner_scripted.fenced`, which is all that such an owner is told: nothing here puts a
    fence up. What `runs` says besides is `said`.
    """
    here = Here(tmp_path, harness)
    here.programs.keeps.of_user(tmp_path / "home").mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr("hmz.harnessdrivers._engine.owned._bound", here.owner)
    names, makes = count(1), made.__init__

    def owned(self: AgentBase, config: AgentConfig, *rest: Any, **over: Any) -> None:
        makes(self, config, *rest, **over)
        name = f"s{next(names)}"
        home = here.programs.keeps.of_user(tmp_path / "home")
        at: dict[str, Any] = {"home": str(home), "kept": str(home), **said}
        self.owned = here.session(name, **at)

    monkeypatch.setattr(made, "__init__", owned)
    return here
