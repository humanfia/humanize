"""The scripts both daemons are held to, a module per family of methods."""

from __future__ import annotations

import importlib
import json
import pkgutil
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable

    from sides import Side

__all__ = ["Case", "Meant", "case", "every", "puts", "why_ended"]

#: Why something differs, and what the right side then says: a pattern of the whole of it, which
#: anything but text is held to as JSON, or what makes it of what the left side says.
Meant = tuple[str, "str | Callable[[Any], object]"]


#: What names the repositories its refs lead to, by addresses that may hold a sign-in, is its
#: owner's alone (docs/reference/files.md), where Python left it to the umask.
UNREAD: dict[str, Meant] = {
    "/files/data/hmz/flowverses/theirs/tags.json/mode": (
        "an address in it may hold a sign-in, which is read by nobody else",
        "0o600",
    )
}


def puts(*changes: tuple[str, str]) -> Callable[[Any], object]:
    """What a text is with each pattern in it replaced; each of them has to be there."""

    def made(said: Any) -> object:
        if not isinstance(said, str):
            return None
        for pattern, put in changes:
            said, many = re.subn(pattern, put, said)
            if not many:
                return None
        return said

    return made


def why_ended(stamp: int, why: str, what: str = "epic") -> dict[str, Meant]:
    """That why an epic or a chat ended is in its `host.log`, which Python has nothing in."""

    def made(said: Any) -> object:
        text = f"hmz-daemon: the {what} ended {why}\n"
        return {"mode": "0o600", "text": text} if said == "<absent>" else None

    at = rf"/files/data/hmz/{what}s/<root>-project/<stamp {stamp}>/host\.log"
    return {at: ("its record has the class alone: why is kept beside it", made)}


@dataclass(frozen=True)
class Case:
    """One script.

    Attributes:
      name: What it is run by, and its golden kept under.
      does: The script.
      drives: Whether it needs flows or drivers, and so a Python with `hmz-drivers`.
      differs: What is meant to differ, a pattern of where to why, the requirement that says so,
        and to what is said there instead. What it is not is a difference like any other, and so
        is one that is declared and is not there.
      reorders: What is meant to be told in the other order: a pattern of where the first of the
        two records is, as `/told/0/records/7`, and why. Only that order is let differ: each of
        the two is held to the other's place whole. One that is not so is a difference too.
      due: What is still to be done before it is the same, whose differences are said and pass.
      unrecorded: Why it is only compared with Python: what it does is another on each machine.
      reads: The case whose golden it lays out and reads, and is recorded with.
    """

    name: str
    does: Callable[[Side], None]
    drives: bool = False
    differs: dict[str, Meant] = field(default_factory=dict)
    reorders: tuple[tuple[str, str], ...] = ()
    due: str = ""
    unrecorded: str = ""
    reads: str = ""

    def meant(self, at: str, mine: object, theirs: object) -> tuple[str, str] | None:
        """Which declaration says what differs there, and why it does; None for none."""
        for pattern, (why, says) in self.differs.items():
            if not re.fullmatch(pattern, at):
                continue
            if not isinstance(says, str):
                made = says(mine)
                same = made is not None and made == theirs
            else:
                same = re.fullmatch(says, _said(theirs)) is not None
            if same:
                return pattern, why
        return None

    def reordered(self, at: str) -> tuple[str, str] | None:
        """Which declaration says that the record there and the next change places, and why."""
        found = (one for one in self.reorders if re.fullmatch(one[0], at))
        return next(found, None)


def _said(value: object) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


_CASES: dict[str, Case] = {}


def case(
    *,
    drives: bool = False,
    differs: dict[str, Meant] | None = None,
    reorders: tuple[tuple[str, str], ...] = (),
    due: str = "",
    unrecorded: str = "",
    reads: str = "",
) -> Callable[[Callable[[Side], None]], Callable[[Side], None]]:
    """Makes a function a case, named after its module and itself."""

    def names(does: Callable[[Side], None]) -> Callable[[Side], None]:
        family = does.__module__.rpartition(".")[2]
        name = f"{family}-{does.__name__.replace('_', '-')}"
        _CASES[name] = Case(
            name, does, drives, differs or {}, reorders, due, unrecorded, reads
        )
        return does

    return names


def every() -> list[Case]:
    for one in pkgutil.iter_modules(__path__):
        importlib.import_module(f"{__name__}.{one.name}")
    return [_CASES[name] for name in sorted(_CASES)]
