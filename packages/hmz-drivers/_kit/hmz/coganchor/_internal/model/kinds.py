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
from typing import TYPE_CHECKING, ClassVar

if TYPE_CHECKING:
    from collections.abc import Iterator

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


class _Harnesses(type):
    """`HarnessKind` as a class: iterating it is iterating Humanize's own harnesses."""

    def __iter__(cls) -> Iterator[HarnessKind]:
        return iter(_HARNESSES.values())

    def __len__(cls) -> int:
        return len(_HARNESSES)


class HarnessKind(str, metaclass=_Harnesses):
    """Which coding agent CLI an agent is -- or `litellm`, a model -- by the name `-a` gives it.

    Any id a harness driver may have (:data:`HARNESS_ID`) is one, whether or not a driver of
    that id is found: which ones are is what the runtime finds, not what is written here. Made
    of the id of one of Humanize's own, it is that one's constant -- the very object -- so `is`
    holds as it did of an enum; iterating the class is iterating those.

    Raises:
      ValueError: Made of what is no id, such as `cursor_agent`.
    """

    __slots__ = ()

    CLAUDE: ClassVar[HarnessKind]
    CODEX: ClassVar[HarnessKind]
    CURSOR_AGENT: ClassVar[HarnessKind]
    OPENCODE: ClassVar[HarnessKind]
    MIMO: ClassVar[HarnessKind]
    MCODE: ClassVar[HarnessKind]
    QWEN: ClassVar[HarnessKind]
    KIMI: ClassVar[HarnessKind]
    GROK: ClassVar[HarnessKind]
    PI: ClassVar[HarnessKind]
    OMP: ClassVar[HarnessKind]
    AGY: ClassVar[HarnessKind]
    DSH: ClassVar[HarnessKind]
    DEVIN: ClassVar[HarnessKind]
    #: A model called directly, one chat completion a turn over the session's history: no
    #: CLI, no tools, no filesystem, and so no environment -- `env` on its turns is None.
    LITELLM: ClassVar[HarnessKind]
    #: A CLI somebody added by hand, driven over the Agent Client Protocol.
    ACP: ClassVar[HarnessKind]

    def __new__(cls, value: object) -> HarnessKind:  # noqa: PYI034 -- an own one is no `cls()`
        """The harness of an id; Humanize's own constant for one of its own."""
        held = _HARNESSES.get(value) if isinstance(value, str) else None
        if held is not None:
            return held
        if not isinstance(value, str) or not HARNESS_ID.match(value):
            raise ValueError(
                f"{value!r} is not a harness id: {HARNESS_ID.pattern[:-2]}"
            )
        return super().__new__(cls, value)

    @property
    def value(self) -> str:
        """The id, as a `str`: what an enum member's `value` was."""
        return str(self)

    @property
    def name(self) -> str:
        """The constant's name for one of Humanize's own -- `CURSOR_AGENT` -- else the id."""
        return next((named for named, one in _NAMES.items() if one is self), str(self))

    def __repr__(self) -> str:
        """`<HarnessKind.CLAUDE: 'claude'>`, as an enum member's was."""
        return f"<HarnessKind.{self.name}: {str(self)!r}>"


#: Humanize's own harnesses, by id, in the order they are offered.
_HARNESSES: dict[str, HarnessKind] = {}
#: The same by the constant's name.
_NAMES: dict[str, HarnessKind] = {}
for _name, _id in (
    ("CLAUDE", "claude"),
    ("CODEX", "codex"),
    ("CURSOR_AGENT", "cursor-agent"),
    ("OPENCODE", "opencode"),
    ("MIMO", "mimo"),
    ("MCODE", "mcode"),
    ("QWEN", "qwen"),
    ("KIMI", "kimi"),
    ("GROK", "grok"),
    ("PI", "pi"),
    ("OMP", "omp"),
    ("AGY", "agy"),
    ("DSH", "dsh"),
    ("DEVIN", "devin"),
    ("LITELLM", "litellm"),
    ("ACP", "acp"),
):
    _HARNESSES[_id] = str.__new__(HarnessKind, _id)
    _NAMES[_name] = _HARNESSES[_id]
    setattr(HarnessKind, _name, _HARNESSES[_id])
del _name, _id


#: What an env driver's id may be: what `-e <id>@<runtime>/...` and `runtimes.<id>` name it by.
ENV_DRIVER_ID = re.compile(r"[a-z][a-z0-9-]*\Z")


class _Drivers(type):
    """`EnvDriverKind` as a class: iterating it is iterating Humanize's own drivers."""

    def __iter__(cls) -> Iterator[EnvDriverKind]:
        return iter(_OWN.values())

    def __len__(cls) -> int:
        return len(_OWN)


class EnvDriverKind(str, metaclass=_Drivers):
    """An env driver, by its id: where an environment's machine is, and so how it is reached.

    Any id an env driver package may have (:data:`ENV_DRIVER_ID`) is one, whether or not a
    driver of that id is found: which ones are is what the runtime finds, not what is written
    here. Made of the id of one of Humanize's own, it is that one's constant -- the very
    object -- so `is` holds as it did of an enum; iterating the class is iterating those.

    Raises:
      ValueError: Made of what is no id, such as `apple_container`.
    """

    __slots__ = ()

    #: This machine.
    LOCAL: ClassVar[EnvDriverKind]
    #: A machine reached over ssh, by a host name `ssh` itself resolves.
    SSH: ClassVar[EnvDriverKind]
    #: A container of its own, on a docker daemon a runtime names.
    DOCKER: ClassVar[EnvDriverKind]
    #: A container of its own, as the one task of a service on a docker swarm a runtime
    #: names, on whichever node the swarm placed it.
    SWARM: ClassVar[EnvDriverKind]
    #: A container of its own, a small Linux virtual machine Apple's `container` runs on this
    #: Mac.
    APPLE_CONTAINER: ClassVar[EnvDriverKind]
    #: A job of its own on the Slurm cluster this machine submits to, as a runtime asks for
    #: one, on whichever node the cluster gave it.
    SLURM: ClassVar[EnvDriverKind]

    def __new__(cls, value: object) -> EnvDriverKind:  # noqa: PYI034 -- an own one is no `cls()`
        """The driver of an id; Humanize's own constant for one of its own."""
        held = _OWN.get(value) if isinstance(value, str) else None
        if held is not None:
            return held
        if not isinstance(value, str) or not ENV_DRIVER_ID.match(value):
            raise ValueError(
                f"{value!r} is not an env driver id: {ENV_DRIVER_ID.pattern[:-2]}"
            )
        return super().__new__(cls, value)

    @property
    def value(self) -> str:
        """The id, as a `str`: what an enum member's `value` was."""
        return str(self)


#: Humanize's own drivers, by id, before each is a package of its own.
_OWN: dict[str, EnvDriverKind] = {}
for _name, _id in (
    ("LOCAL", "local"),
    ("SSH", "ssh"),
    ("DOCKER", "docker"),
    ("SWARM", "swarm"),
    ("APPLE_CONTAINER", "apple-container"),
    ("SLURM", "slurm"),
):
    _OWN[_id] = str.__new__(EnvDriverKind, _id)
    setattr(EnvDriverKind, _name, _OWN[_id])
del _name, _id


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
        from hmz.coganchor._internal.model.accounts import AUTO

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
