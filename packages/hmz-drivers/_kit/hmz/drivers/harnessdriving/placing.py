"""Where a session works, as its placement says."""

from __future__ import annotations

import dataclasses
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Mapping

    from . import params

__all__ = ["HERE", "Placement", "placed", "spelled"]

#: The env driver of this machine, which no other machine is placed by.
HERE: Final = "local"

#: The drivers whose machines are named by more than what is saved here.
_NAMED: Final = ("ssh", "docker", "swarm", "apple-container", "slurm")


@dataclasses.dataclass(frozen=True, slots=True)
class Runtime:
    """Where the harness of a session was asked to run.

    Attributes:
      kind: `auto`, or `env` for on a machine that was named.
      on: That machine, or None for the one the work is on.
      env_vars: What is set in the CLI's environment, None unsetting.
    """

    kind: str = "auto"
    on: Placement | None = None
    env_vars: Mapping[str, str | None] = dataclasses.field(
        default_factory=dict[str, "str | None"]
    )


@dataclasses.dataclass(frozen=True, slots=True)
class Placement:
    """Where a session works.

    Attributes:
      driver: The env driver.
      provider: Which of its machines, "" for this one.
      workdir: The directory there.
      harness: Where the harness was asked to run.
      machine_id: With `uid`, which machine it is whatever the way there.
      uid: Who the work there is done as.
    """

    driver: str
    provider: str
    workdir: PurePosixPath
    harness: Runtime = dataclasses.field(default_factory=Runtime)
    machine_id: str | None = None
    uid: int | None = None

    @property
    def where(self) -> str:
        """The machine, as `-e` spells it."""
        return spelled(self.driver, self.provider)

    @property
    def afar(self) -> bool:
        """Whether it is on another machine than this."""
        return self.driver != HERE or self.provider != ""

    @property
    def machine(self) -> tuple[str, str, str | None]:
        """The machine and the way to it, which a conversation does not leave."""
        return self.driver, self.provider, self.machine_id

    def same(self, other: Placement) -> bool:
        """Whether another placement is on the same machine, whatever the way there."""
        if self.machine_id is not None and other.machine_id is not None:
            return (self.machine_id, self.uid) == (other.machine_id, other.uid)
        return (self.driver, self.provider) == (other.driver, other.provider)


def placed(said: params.Placement) -> Placement:
    """A placement as it was sent."""
    asked = said.harness
    return Placement(
        driver=said.driver,
        provider=said.provider,
        workdir=PurePosixPath(said.workdir),
        harness=Runtime()
        if asked is None
        else Runtime(
            asked.kind,
            None if asked.on is None else placed(asked.on),
            dict(asked.env_vars),
        ),
        machine_id=said.machine_id,
        uid=said.uid,
    )


def spelled(driver: str, provider: str) -> str:
    """A machine as `-e` spells it, which turns on what is saved here.

    A host that `ssh` was handed stands in brackets, where a saved runtime's name stands bare; and
    the default of each other driver, `local` in its own words, has no name at all.
    """
    from hmz.drivers._internal.model.kinds import where
    from hmz.drivers._internal.settings import machines_in

    if (
        driver in _NAMED
        and provider
        and not provider.startswith("[")
        and provider not in machines_in().get(driver, {})
    ):
        if driver == "ssh":
            return where(driver, f"[{provider}]")
        if provider == "local":
            return driver
    return where(driver, provider)
