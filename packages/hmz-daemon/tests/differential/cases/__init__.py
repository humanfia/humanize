"""The scripts both daemons are held to, a module per family of methods."""

from __future__ import annotations

import importlib
import pkgutil
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

    from sides import Side

__all__ = ["Case", "case", "every"]


@dataclass(frozen=True)
class Case:
    """One script.

    Attributes:
      name: What it is run by, and its golden kept under.
      does: The script.
      drives: Whether it needs flows or drivers, and so a Python with `hmz-drivers`.
      differs: What is meant to differ, a pattern of where to why: the requirement that says so.
        With a pattern of what the right side says there, only that is meant.
      due: What is still to be done before it is the same, whose differences are said and pass.
      unrecorded: Why it is only compared with Python: what it does is another on each machine.
      reads: The case whose golden it lays out and reads, and is recorded with.
    """

    name: str
    does: Callable[[Side], None]
    drives: bool = False
    differs: dict[str, str | tuple[str, str]] = field(default_factory=dict)
    due: str = ""
    unrecorded: str = ""
    reads: str = ""

    def meant(self, at: str, theirs: object) -> str | None:
        for pattern, meant in self.differs.items():
            why, says = (meant, None) if isinstance(meant, str) else meant
            if not re.fullmatch(pattern, at):
                continue
            if says is None or (isinstance(theirs, str) and re.fullmatch(says, theirs)):
                return why
        return None


_CASES: dict[str, Case] = {}


def case(
    *,
    drives: bool = False,
    differs: dict[str, str | tuple[str, str]] | None = None,
    due: str = "",
    unrecorded: str = "",
    reads: str = "",
) -> Callable[[Callable[[Side], None]], Callable[[Side], None]]:
    """Makes a function a case, named after its module and itself."""

    def names(does: Callable[[Side], None]) -> Callable[[Side], None]:
        family = does.__module__.rpartition(".")[2]
        name = f"{family}-{does.__name__.replace('_', '-')}"
        _CASES[name] = Case(name, does, drives, differs or {}, due, unrecorded, reads)
        return does

    return names


def every() -> list[Case]:
    for one in pkgutil.iter_modules(__path__):
        importlib.import_module(f"{__name__}.{one.name}")
    return [_CASES[name] for name in sorted(_CASES)]
