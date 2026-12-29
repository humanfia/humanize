"""Harness, env driver and hook identifier types owned by `hmz-flowrt`."""

from __future__ import annotations

import re
from enum import StrEnum, auto
from typing import TYPE_CHECKING, ClassVar

if TYPE_CHECKING:
    from collections.abc import Iterator

__all__ = [
    "ENV_DRIVER_ID",
    "HARNESS_ID",
    "EnvDriverKind",
    "HarnessKind",
    "HookKind",
]

HARNESS_ID = re.compile(r"[a-z][a-z0-9-]*\Z")


class _Harnesses(type):
    """`HarnessKind` as a class: iterating it is iterating Humanize's own harnesses."""

    def __iter__(cls) -> Iterator[HarnessKind]:
        return iter(_HARNESSES.values())

    def __len__(cls) -> int:
        return len(_HARNESSES)


class HarnessKind(str, metaclass=_Harnesses):
    """Which coding agent CLI an agent is -- or `litellm`, a model -- by the name `-a` gives it."""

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
    LITELLM: ClassVar[HarnessKind]
    ACP: ClassVar[HarnessKind]

    def __new__(cls, value: object) -> HarnessKind:  # noqa: PYI034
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
        return str(self)

    @property
    def name(self) -> str:
        return next((named for named, one in _NAMES.items() if one is self), str(self))

    def __repr__(self) -> str:
        return f"<HarnessKind.{self.name}: {str(self)!r}>"


_HARNESSES: dict[str, HarnessKind] = {}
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


ENV_DRIVER_ID = re.compile(r"[a-z][a-z0-9-]*\Z")


class _Drivers(type):
    """`EnvDriverKind` as a class: iterating it is iterating Humanize's own drivers."""

    def __iter__(cls) -> Iterator[EnvDriverKind]:
        return iter(_OWN.values())

    def __len__(cls) -> int:
        return len(_OWN)


class EnvDriverKind(str, metaclass=_Drivers):
    """An env driver, by its id: where an environment's machine is, and so how it is reached."""

    __slots__ = ()

    LOCAL: ClassVar[EnvDriverKind]
    SSH: ClassVar[EnvDriverKind]
    DOCKER: ClassVar[EnvDriverKind]
    SWARM: ClassVar[EnvDriverKind]
    APPLE_CONTAINER: ClassVar[EnvDriverKind]
    SLURM: ClassVar[EnvDriverKind]

    def __new__(cls, value: object) -> EnvDriverKind:  # noqa: PYI034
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
        return str(self)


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


class HookKind(StrEnum):
    """Every moment a hook can be hung on, across every harness."""

    #: A session is about to take its first turn.
    SESSION_START = auto()
    #: A prompt is about to go to the agent.
    USER_PROMPT_SUBMIT = auto()
    #: The agent has reached for a tool, which has not run yet.
    PRE_TOOL_USE = auto()
    #: The harness is asking whether a tool may run.
    PERMISSION_REQUEST = auto()
    #: The agent has stopped to tell its user something.
    NOTIFICATION = auto()
    #: A turn is about to end.
    STOP = auto()
    #: A session is being closed.
    SESSION_END = auto()
    #: The agent has started a subagent of its own.
    SUBAGENT_START = auto()
    #: One of those is about to finish.
    SUBAGENT_STOP = auto()
    #: The agent has stopped mid-turn to ask its user a question.
    ASK_USER = auto()
    #: An outworlder made with `Outworlder.new()` has been asked to take a turn.
    OUTWORLDER_RUN = auto()
