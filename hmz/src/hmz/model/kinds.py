"""Which coding agent CLI an agent is, and where an environment's machine is.

The two words `-a` and `-e` name after the role, which the flow API hands a flow, the runtime
reads off a command line, and every frontend draws. Written here, at the bottom, so that naming
`claude` or `ssh` costs neither the flow API nor the runtime that drives them.
"""

from __future__ import annotations

import re
from enum import StrEnum
from typing import TYPE_CHECKING, ClassVar

if TYPE_CHECKING:
    from collections.abc import Iterator

__all__ = ["ENV_BACKEND_ID", "EnvBackendKind", "HarnessKind"]


class HarnessKind(StrEnum):
    """Which coding agent CLI an agent is -- or `litellm`, a model -- by the name `-a` gives it."""

    CLAUDE = "claude"
    CODEX = "codex"
    CURSOR_AGENT = "cursor-agent"
    OPENCODE = "opencode"
    MIMO = "mimo"
    MCODE = "mcode"
    QWEN = "qwen"
    KIMI = "kimi"
    GROK = "grok"
    PI = "pi"
    OMP = "omp"
    AGY = "agy"
    DSH = "dsh"
    #: A model called directly, one chat completion a turn over the session's history: no
    #: CLI, no tools, no filesystem, and so no environment -- `env` on its turns is None.
    LITELLM = "litellm"
    #: A CLI somebody added by hand, driven over the Agent Client Protocol.
    ACP = "acp"


#: What an env backend's id may be: what `-e <id>@<runtime>/...` and `runtimes.<id>` name it by.
ENV_BACKEND_ID = re.compile(r"[a-z][a-z0-9-]*\Z")


class _Backends(type):
    """`EnvBackendKind` as a class: iterating it is iterating Humanize's own backends."""

    def __iter__(cls) -> Iterator[EnvBackendKind]:
        return iter(_OWN.values())

    def __len__(cls) -> int:
        return len(_OWN)


class EnvBackendKind(str, metaclass=_Backends):
    """An env backend, by its id: where an environment's machine is, and so how it is reached.

    Any id an env backend package may have (:data:`ENV_BACKEND_ID`) is one, whether or not a
    backend of that id is found: which ones are is what the runtime finds, not what is written
    here. Made of the id of one of Humanize's own, it is that one's constant -- the very
    object -- so `is` holds as it did of an enum; iterating the class is iterating those.

    Raises:
      ValueError: Made of what is no id, such as `apple_container`.
    """

    __slots__ = ()

    #: This machine.
    LOCAL: ClassVar[EnvBackendKind]
    #: A machine reached over ssh, by a host name `ssh` itself resolves.
    SSH: ClassVar[EnvBackendKind]
    #: A container of its own, on a docker daemon a runtime names.
    DOCKER: ClassVar[EnvBackendKind]
    #: A container of its own, as the one task of a service on a docker swarm a runtime
    #: names, on whichever node the swarm placed it.
    SWARM: ClassVar[EnvBackendKind]
    #: A container of its own, a small Linux virtual machine Apple's `container` runs on this
    #: Mac.
    APPLE_CONTAINER: ClassVar[EnvBackendKind]
    #: A job of its own on the Slurm cluster this machine submits to, as a runtime asks for
    #: one, on whichever node the cluster gave it.
    SLURM: ClassVar[EnvBackendKind]

    def __new__(cls, value: object) -> EnvBackendKind:  # noqa: PYI034 -- an own one is no `cls()`
        """The backend of an id; Humanize's own constant for one of its own."""
        held = _OWN.get(value) if isinstance(value, str) else None
        if held is not None:
            return held
        if not isinstance(value, str) or not ENV_BACKEND_ID.match(value):
            raise ValueError(
                f"{value!r} is not an env backend id: {ENV_BACKEND_ID.pattern[:-2]}"
            )
        return super().__new__(cls, value)

    @property
    def value(self) -> str:
        """The id, as a `str`: what an enum member's `value` was."""
        return str(self)


#: Humanize's own backends, by id, before each is a package of its own.
_OWN: dict[str, EnvBackendKind] = {}
for _name, _id in (
    ("LOCAL", "local"),
    ("SSH", "ssh"),
    ("DOCKER", "docker"),
    ("SWARM", "swarm"),
    ("APPLE_CONTAINER", "apple-container"),
    ("SLURM", "slurm"),
):
    _OWN[_id] = str.__new__(EnvBackendKind, _id)
    setattr(EnvBackendKind, _name, _OWN[_id])
del _name, _id
