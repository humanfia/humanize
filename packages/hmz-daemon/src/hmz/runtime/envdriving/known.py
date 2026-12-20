"""The env drivers an environment may be on, and what each of them can be asked for.

An `-e`, a role typed as a driver's own and a runtime falling back to another each name a
driver by its id; one is there exactly when :func:`kinds` has it. That is every driver
found as a package (:mod:`.finding`), Humanize's own among them.

Nothing here imports a driver: what one can do is what its `hmz.toml` says.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from .finding import drivers

if TYPE_CHECKING:
    from .finding import Driver

__all__ = ["MIXINS", "Kind", "kind", "kinds"]

#: The machine mixins of `hmz.flows` a driver may serve, by the name `env-mixins` gives each.
MIXINS = ("cpu", "memory", "gpu", "image")

type Pool = Literal["accelerated", "compute", "none"]


@dataclass(frozen=True, slots=True)
class Kind:
    """One env driver there is, as far as what a flow may ask of it.

    Attributes:
      id: What `-e` names it by.
      env_mixins: The machine mixins -- `cpu`, `memory`, `gpu`, `image` -- an environment on
        it may be declared with.
      pool: The pool roles it fills: `accelerated` those capping GPUs too, `compute` those
        capping CPUs and memory alone, `none` no pool at all.
      here_default: Whether `-e <id>/<path>`, naming no runtime, is it on this machine.
      package: The package it is, or None for one made otherwise than :meth:`of` makes it.
      address: What `-e <id>@[<address>]/...` may hold in its brackets, matched whole, for a
        machine nobody saved; None for a driver that takes no such machine.
    """

    id: str
    env_mixins: frozenset[str]
    pool: Pool
    here_default: bool
    package: Driver | None = None
    address: re.Pattern[str] | None = None

    @staticmethod
    def of(package: Driver) -> Kind:
        """What one found package says it can be asked for."""
        said = package.manifest.driver
        return Kind(
            package.id,
            frozenset(said.env_mixins),
            said.pool,
            said.here_default,
            package,
            re.compile(said.address) if said.address is not None else None,
        )


def kinds() -> dict[str, Kind]:
    """Every env driver there is, by id, in the order of their ids.

    A package found answers its id, Humanize's own included.
    """
    return dict(sorted((one.id, Kind.of(one)) for one in drivers().drivers))


def kind(id_: str) -> Kind | None:
    """The env driver of an id, or None for one there is none of."""
    return kinds().get(id_)
