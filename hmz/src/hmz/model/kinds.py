"""Which coding agent CLI an agent is, and where an environment's machine is.

The two words `-a` and `-e` name after the role, which the flow API hands a flow, the runtime
reads off a command line, and every frontend draws. Written here, at the bottom, so that naming
`claude` or `ssh` costs neither the flow API nor the runtime that drives them.
"""

from __future__ import annotations

from enum import StrEnum, auto

__all__ = ["EnvBackendKind", "HarnessKind"]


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


class EnvBackendKind(StrEnum):
    """Where an environment's machine is, and so how it is reached."""

    #: This machine.
    LOCAL = auto()
    #: A machine reached over ssh, by a host name `ssh` itself resolves.
    SSH = auto()
    #: A container of its own, on a docker daemon a runtime names.
    DOCKER = auto()
    #: A container of its own, as the one task of a service on a docker swarm a runtime
    #: names, on whichever node the swarm placed it.
    SWARM = auto()
    #: A container of its own, a small Linux virtual machine Apple's `container` runs on this
    #: Mac. Spelled out rather than `auto()`, which would say `apple_container` where `-e` and
    #: the runtimes say `apple-container`.
    APPLE_CONTAINER = "apple-container"
    #: A job of its own on the Slurm cluster this machine submits to, as a runtime asks for
    #: one, on whichever node the cluster gave it.
    SLURM = auto()
