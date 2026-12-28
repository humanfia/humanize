"""Which coding agent CLI an agent is, and where an environment's machine is.

The two words `-a` and `-e` name after the role, which the flow API hands a flow, the runtime
reads off a command line, and every frontend draws. Written here, at the bottom, so that naming
`claude` or `ssh` costs neither the flow API nor the runtime that drives them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import (
    PurePosixPath,  # noqa: TC003 -- EnvSpec.workdir's annotation, resolved at run time
)

from hmz.flows import EnvDriverKind, HarnessKind

__all__ = [
    "ENV_DRIVER_ID",
    "HARNESS_ID",
    "AgentSpec",
    "EnvDriverKind",
    "EnvSpec",
    "HarnessKind",
    "where",
]


#: What a harness's id may be: what `-a <role>=<id>/...` names it by, and a harness driver's `id`.
HARNESS_ID = re.compile(r"[a-z][a-z0-9-]*\Z")

ENV_DRIVER_ID = re.compile(r"[a-z][a-z0-9-]*\Z")


def where(driver: str, provider: str, workdir: str | PurePosixPath = "") -> str:
    """Where an environment is, as `-e` spells it after `<role>=`.

    Args:
      driver: Which kind of machine.
      provider: Which one: a saved runtime's name, an ssh host in brackets, or "" for this
        machine.
      workdir: The directory there -- absolute, or `~/...` --, or "" for none written.

    Returns:
      `<driver>[@<provider>][/<workdir>]`.
    """
    named = f"@{provider}" if provider else ""
    at = str(workdir).lstrip("/")
    return f"{driver}{named}/{at}" if workdir else f"{driver}{named}"


@dataclass(frozen=True, slots=True)
class AgentSpec:
    """One agent, as `-a` names it.

    Attributes:
      role: The role it fills.
      harness: Which CLI it is; `ACP` for one added by hand.
      provider: The account its turns run as, or "" for whoever the CLI is logged in as.
      model: The model.
      effort: The effort in the CLI's own words, or "" for the CLI's default.
      cli: The name the CLI is known by: the harness's own, or the name one added by hand
        was added under.
      nous: The virtual nous it was named by, or "" for one named by its concrete nous. The
        rest is then the concrete nous that virtual one starts at.
    """

    role: str
    harness: HarnessKind
    provider: str
    model: str
    effort: str
    cli: str
    nous: str = ""

    def __str__(self) -> str:
        """The spec written back as `-a` takes it."""
        from hmz.drivers._internal.model.accounts import AUTO

        if self.nous:
            return f"{self.role}={self.nous}"
        account = f"@{self.provider}" if self.provider else ""
        return f"{self.role}={self.cli}{account}/{self.model}:{self.effort or AUTO}"


@dataclass(frozen=True, slots=True)
class EnvSpec:
    """One environment, as `-e` names it.

    Attributes:
      role: The role it fills.
      driver: Which kind of machine.
      provider: The runtime saved under this name for that driver; for ssh alone, a host
        nobody saved, in the brackets `-e` writes one in -- `[me@gpu-box:2222]`; or "" for
        this machine: a directory here, docker's default here, the swarm this machine
        manages, this Mac's Apple containers.
      workdir: The directory there: absolute, or `~/...` under the home of whoever ssh
        logs in as. A docker one is a directory of the daemon's host, and a swarm one a
        directory of whichever node its task lands on.
    """

    role: str
    driver: EnvDriverKind
    provider: str
    workdir: PurePosixPath

    def __str__(self) -> str:
        """The spec written back as `-e` takes it."""
        return f"{self.role}={where(self.driver, self.provider, self.workdir)}"
