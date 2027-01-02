"""What a harness is asked beside its sessions: where it is, what it logs and what that says."""

from __future__ import annotations

import importlib.util
import math
import os
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from hmz.harnessdrivers._engine import harnessed

from .info import described
from .reading import Nothing

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from types import ModuleType

    from hmz.drivers._internal.peer import Cancelled
    from hmz.drivers.tracing.session import Session
    from hmz.harnessdrivers._engine.harnessed import Tallying

    from . import params
    from .reading import Shape
    from .served import Served

    type Answers = Callable[[Any, Cancelled], Mapping[str, Any]]

__all__ = ["Listing"]


class Listing:
    """The calls that open no session, each a method given its parameters."""

    def __init__(self, served: Served) -> None:
        self._served = served
        #: Each method, with what says the shape of its parameters and what carries it out.
        self.methods: dict[str, tuple[Callable[[], type[Shape]], Answers]] = {
            "driver.info": (lambda: Nothing, self._info),
            "install.check": (lambda: _params().InstallCheck, self._installed),
            "account.check": (lambda: _params().AccountCheck, self._account),
            "models.list": (lambda: _params().ModelsList, self._models),
            "skills.list": (lambda: _params().SkillsList, self._skills),
            "traces.collect": (lambda: _params().TracesCollect, self._traces),
            "sessions.adopt.list": (lambda: _params().SessionsAdopt, self._adoptable),
            "mirror.programs": (lambda: _params().Programs, self._programs),
            "tally.parse": (lambda: _params().TallyParse, self._tallied),
        }

    def _info(self, asked: Nothing, cancelled: Cancelled) -> dict[str, Any]:
        del asked, cancelled
        return described(self._served.driver())

    def _installed(
        self, asked: params.InstallCheck, cancelled: Cancelled
    ) -> dict[str, Any]:
        del cancelled
        driver = self._served.capable(harnessed.CanInstall, "say what it needs here")
        said = driver.installing()
        here = all(importlib.util.find_spec(one) is not None for one in said.modules)
        ready = said.ready is None or said.ready(Path(asked.workspace))
        return {
            "installed": here,
            "missing": "" if here else said.missing,
            "ready": here and ready,
        }

    def _account(
        self, asked: params.AccountCheck, cancelled: Cancelled
    ) -> dict[str, Any]:
        del cancelled
        driver = self._served.capable(harnessed.CanAccount, "check an account")
        usable = driver.accounting().usable
        one = self._lent(asked.account)
        return {"usable": usable is None or usable(one)}

    def _models(self, asked: params.ModelsList, cancelled: Cancelled) -> dict[str, Any]:
        self._served.capable(harnessed.CanListModels, "list its models")
        from . import accounts

        name = "" if asked.account is None else self._lent(asked.account).name
        found = accounts.models(
            self._served.profile(), name, kept=asked.kept, cancelled=cancelled
        )
        return {"models": found}

    def _skills(self, asked: params.SkillsList, cancelled: Cancelled) -> dict[str, Any]:
        del cancelled
        driver = self._served.capable(harnessed.CanListSkills, "list its skills")
        return {
            "skills": [
                {
                    "name": one.name,
                    "about": " ".join(one.about.split()),
                    "whose": one.whose,
                }
                for one in driver.skills(Path(asked.workspace))
            ]
        }

    def _traces(
        self, asked: params.TracesCollect, cancelled: Cancelled
    ) -> dict[str, Any]:
        del cancelled
        driver = self._served.capable(harnessed.CanReadTraces, "read its logs back")
        found = driver.collect(
            Path(asked.home),
            None if asked.workspace is None else Path(asked.workspace),
            None if asked.sessions is None else tuple(asked.sessions),
            (asked.window[0], asked.window[1]),
        )
        return {"sessions": [_traced(one) for one in found]}

    def _adoptable(
        self, asked: params.SessionsAdopt, cancelled: Cancelled
    ) -> dict[str, Any]:
        del cancelled
        from . import adopting

        driver = self._served.capable(harnessed.CanAdopt, "list its own sessions")
        found = adopting.listed(
            self._served.id,
            driver.adoption(),
            Path(asked.home),
            Path(asked.workspace),
        )
        return {"sessions": found}

    def _programs(self, asked: params.Programs, cancelled: Cancelled) -> dict[str, Any]:
        del cancelled
        driver = self._served.capable(harnessed.CanMirror, "say what it runs beside it")
        programs = driver.mirroring().programs
        named = programs(asked.program, tuple(asked.shebang)) if programs else []
        return {"programs": [one for one in named if os.path.isabs(one)]}  # noqa: PTH117

    def _tallied(
        self, asked: params.TallyParse, cancelled: Cancelled
    ) -> dict[str, Any]:
        del cancelled
        driver = self._served.capable(harnessed.CanTally, "read what its log says")
        said = driver.tallying()
        return {"entries": [_entry(said, row) for row in asked.rows]}

    def _lent(self, account: params.Account) -> Any:
        from . import accounts

        profile = self._served.profile()
        names = {*profile.aliases, *self._served.package().manifest.names}
        return accounts.lend(account, tuple(names), profile.name)


def _params() -> ModuleType:
    """The parameters of every call, which most processes are asked none of but the first."""
    from . import params

    return params


def _entry(said: Tallying, row: dict[str, Any]) -> dict[str, Any]:
    """What one row says was spent; a row is the CLI's own, and any of it may be missing."""
    model, tokens, kinds, request = said.spent(row)
    return {
        "model": model,
        "tokens": max(int(tokens), 0),
        "kinds": {kind: max(count, 0) for kind, count in kinds.items()},
        "request": request,
        "written": said.written(row),
        "hour": max(int(said.hour(row)), 0) if said.hour is not None else 0,
        "tier": said.tier(row) if said.tier is not None else "",
    }


def _traced(one: Session) -> dict[str, Any]:
    return {
        "key": one.key,
        "backend": one.backend,
        "ident": one.ident,
        "label": one.label,
        "title": one.title,
        "parent": one.parent,
        "agent": one.agent,
        "args": _plain(one.args),
        "actions": [
            {
                "name": action.name,
                "category": action.category,
                "start": action.start,
                "end": action.end,
                "args": _plain(action.args),
                "spawn": action.spawn,
            }
            for action in one.actions
        ],
    }


def _plain(value: object) -> Any:
    """A value as JSON has it: what it has no word for as its text, and no number as null."""
    match value:
        case None | bool() | int() | str():
            return value
        case float():
            return value if math.isfinite(value) else None
        case dict():
            members = cast("dict[object, object]", value)
            return {str(key): _plain(one) for key, one in members.items()}
        case list() | tuple():
            return [_plain(one) for one in cast("list[object]", value)]
        case _:
            return str(value)
