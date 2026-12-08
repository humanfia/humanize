"""The env backends an environment may be on, and what each of them can be asked for.

An `-e`, a role typed as a backend's own and a runtime falling back to another each name a
backend by its id; one is there exactly when :func:`kinds` has it. That is every backend
found as a package (:mod:`.finding`), and, until each of Humanize's own is one, those of them
none found answers: the runtime still opens them itself, and what each can be asked for is
written down here, as its package will say it.

Nothing here imports a backend: what one can do is what its `hmz.toml` says.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Literal

from hmz.model.kinds import EnvBackendKind

from .finding import backends

if TYPE_CHECKING:
    from collections.abc import Mapping

    from .finding import Backend

__all__ = ["MIXINS", "OWN", "Kind", "kind", "kinds"]

#: The machine mixins of `hmz.flows` a backend may serve, by the name `env-mixins` gives each.
MIXINS = ("cpu", "memory", "gpu", "image")

type Pool = Literal["accelerated", "compute", "none"]


@dataclass(frozen=True, slots=True)
class Kind:
    """One env backend there is, as far as what a flow may ask of it.

    Attributes:
      id: What `-e` names it by.
      env_mixins: The machine mixins -- `cpu`, `memory`, `gpu`, `image` -- an environment on
        it may be declared with.
      pool: The pool roles it fills: `accelerated` those capping GPUs too, `compute` those
        capping CPUs and memory alone, `none` no pool at all.
      here_default: Whether `-e <id>/<path>`, naming no runtime, is it on this machine.
      package: The package it is, or None for one of Humanize's own the runtime still opens
        itself.
      address: What `-e <id>@[<address>]/...` may hold in its brackets, matched whole, for a
        machine nobody saved; None for a backend that takes no such machine.
    """

    id: str
    env_mixins: frozenset[str]
    pool: Pool
    here_default: bool
    package: Backend | None = None
    address: re.Pattern[str] | None = None

    @staticmethod
    def of(package: Backend) -> Kind:
        """What one found package says it can be asked for."""
        said = package.manifest.backend
        return Kind(
            package.id,
            frozenset(said.env_mixins),
            said.pool,
            said.here_default,
            package,
            re.compile(said.address) if said.address is not None else None,
        )


#: Humanize's own backends, as their packages will say them: what is asked of each where no
#: package of its id is found. Each serves every mixin but Apple's, which has no GPU: an image
#: declared for a machine that is no container is read past, as it always was, not refused.
OWN: Mapping[str, Kind] = MappingProxyType(
    {
        one.id: one
        for one in (
            Kind(
                EnvBackendKind.LOCAL,
                frozenset(MIXINS),
                "none",
                here_default=False,
            ),
            Kind(
                EnvBackendKind.DOCKER,
                frozenset(MIXINS),
                "accelerated",
                here_default=True,
            ),
            Kind(
                EnvBackendKind.SWARM,
                frozenset(MIXINS),
                "accelerated",
                here_default=True,
            ),
            Kind(
                EnvBackendKind.APPLE_CONTAINER,
                frozenset({"cpu", "memory", "image"}),
                "compute",
                here_default=True,
            ),
            Kind(
                EnvBackendKind.SLURM,
                frozenset(MIXINS),
                "accelerated",
                here_default=True,
            ),
        )
    }
)


def kinds() -> dict[str, Kind]:
    """Every env backend there is, by id, in the order of their ids.

    A package found answers its id, Humanize's own included; one of Humanize's own that no
    package answers is the one written down here.
    """
    found = {one.id: Kind.of(one) for one in backends().backends}
    for id_, one in OWN.items():
        found.setdefault(id_, one)
    return dict(sorted(found.items()))


def kind(id_: str) -> Kind | None:
    """The env backend of an id, or None for one there is none of."""
    return kinds().get(id_)
