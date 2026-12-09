"""Drive coding agent CLIs as agents and the sessions they hold."""

from __future__ import annotations

from hmz.coganchor.faking import ReflectiveCommand, ReflectiveTool
from hmz.model.accounts import SWARM
from hmz.model.board import ANYONE, FLOW, USER, WHOSE

from .acp import AcpAgent, AcpAgentConfig, AcpSession, McpServer
from .agy import (
    AntigravityCLIAgent,
    AntigravityCLIAgentConfig,
    AntigravityCLISession,
)
from .allowance import (
    MILLION,
    Allowance,
    Ledger,
    Reading,
    blinded,
)
from .base import (
    KEEPING,
    WINDOW,
    AgentBase,
    CommandSessionBase,
    Meter,
    SessionBase,
    StreamSessionBase,
)
from .board import Board, Item, Refused
from .claude import ClaudeCodeAgent, ClaudeCodeAgentConfig, ClaudeCodeSession
from .clis import Shelf
from .codex import CodexAgent, CodexAgentConfig, CodexSession
from .config import (
    CUTOFFS,
    OUTCOMES,
    SERVICE_TIERS,
    AgentConfig,
    Budget,
    Unfenced,
    Unserved,
    anchored,
)
from .cursor import CursorAgent, CursorAgentConfig, CursorSession
from .dsh import DshAgent, DshAgentConfig, DshSession
from .event import (
    KINDS,
    Event,
    Failed,
    Question,
    Saying,
    Stopped,
    Unrecoverable,
    Usage,
)
from .grok import GrokBuildAgent, GrokBuildAgentConfig, GrokBuildSession
from .hooks import (
    EVERYWHERE,
    SUBAGENTS,
    Gate,
    Hook,
    Hooks,
    Hung,
    Moment,
    Occasion,
    Unhooked,
    Verdict,
)
from .human import HumanAgent, HumanSession
from .kimi import KimiCodeCLIAgent, KimiCodeCLIAgentConfig, KimiCodeCLISession
from .litellm import LiteLLMAgent, LiteLLMAgentConfig, LiteLLMSession
from .mimo import MimoCodeAgent, MimoCodeAgentConfig, MimoCodeSession
from .minimax import MiniMaxCodeAgent, MiniMaxCodeAgentConfig, MiniMaxCodeSession
from .omp import OhMyPiAgent, OhMyPiAgentConfig, OhMyPiSession
from .opencode import OpencodeAgent, OpencodeAgentConfig, OpencodeSession
from .pi import PiAgent, PiAgentConfig, PiSession
from .qwen import QwenCodeAgent, QwenCodeAgentConfig, QwenCodeSession
from .tools import Toolbox

#: What each coding agent CLI is driven by here, under the name a command line calls it --
#: and litellm, which is a model called from this process rather than a CLI.
#: One table rather than one apiece: whoever reads an `-a` builds an agent from it, and
#: whoever offers the backends at a prompt asks what each of them can do, and neither should
#: have to know that `kimi` is a `KimiCodeCLIAgent` for itself.
DRIVEN: dict[str, tuple[type[AgentBase], type[AgentConfig]]] = {
    "agy": (AntigravityCLIAgent, AntigravityCLIAgentConfig),
    "claude": (ClaudeCodeAgent, ClaudeCodeAgentConfig),
    "codex": (CodexAgent, CodexAgentConfig),
    "cursor-agent": (CursorAgent, CursorAgentConfig),
    "dsh": (DshAgent, DshAgentConfig),
    "grok": (GrokBuildAgent, GrokBuildAgentConfig),
    "kimi": (KimiCodeCLIAgent, KimiCodeCLIAgentConfig),
    "litellm": (LiteLLMAgent, LiteLLMAgentConfig),
    "mcode": (MiniMaxCodeAgent, MiniMaxCodeAgentConfig),
    "mimo": (MimoCodeAgent, MimoCodeAgentConfig),
    "omp": (OhMyPiAgent, OhMyPiAgentConfig),
    "opencode": (OpencodeAgent, OpencodeAgentConfig),
    "pi": (PiAgent, PiAgentConfig),
    "qwen": (QwenCodeAgent, QwenCodeAgentConfig),
}


def driver(backend: str) -> tuple[type[AgentBase], type[AgentConfig]]:
    """What drives one backend, whether Humanize wrote the driver or somebody added the CLI.

    Args:
      backend: The backend, by the name a command line calls it.

    Returns:
      The agent class and the config class to build it from: a harness driver's own where
      one answers the name (:mod:`hmz.coganchor.harnessed`), else the driver :data:`DRIVEN`
      names. A CLI added by hand is driven by the one class that speaks the Agent Client
      Protocol, since the protocol is the whole of what is known about it.

    Raises:
      KeyError: If nothing here drives it and nobody has added it.
      ValueError: If it was written down as an added CLI that cannot be read as one, or a
        harness driver answers it that will not load.
    """
    from hmz.coganchor import backends, harnessed

    packaged = harnessed.driven(backend, prepare=True)
    if packaged is not None:
        return (packaged.agent, packaged.config)
    held = DRIVEN.get(backend)
    if held is not None:
        return held
    if backend in backends.speaking():
        return (AcpAgent, AcpAgentConfig)
    why = backends.broken(backend)
    if why is not None:
        raise ValueError(why)
    raise KeyError(backend)


__all__ = [
    "ANYONE",
    "CUTOFFS",
    "DRIVEN",
    "EVERYWHERE",
    "FLOW",
    "KEEPING",
    "KINDS",
    "MILLION",
    "OUTCOMES",
    "SERVICE_TIERS",
    "SUBAGENTS",
    "SWARM",
    "USER",
    "WHOSE",
    "WINDOW",
    "AcpAgent",
    "AcpAgentConfig",
    "AcpSession",
    "AgentBase",
    "AgentConfig",
    "Allowance",
    "AntigravityCLIAgent",
    "AntigravityCLIAgentConfig",
    "AntigravityCLISession",
    "Board",
    "Budget",
    "ClaudeCodeAgent",
    "ClaudeCodeAgentConfig",
    "ClaudeCodeSession",
    "CodexAgent",
    "CodexAgentConfig",
    "CodexSession",
    "CommandSessionBase",
    "CursorAgent",
    "CursorAgentConfig",
    "CursorSession",
    "DshAgent",
    "DshAgentConfig",
    "DshSession",
    "Event",
    "Failed",
    "Gate",
    "GrokBuildAgent",
    "GrokBuildAgentConfig",
    "GrokBuildSession",
    "Hook",
    "Hooks",
    "HumanAgent",
    "HumanSession",
    "Hung",
    "Item",
    "KimiCodeCLIAgent",
    "KimiCodeCLIAgentConfig",
    "KimiCodeCLISession",
    "Ledger",
    "LiteLLMAgent",
    "LiteLLMAgentConfig",
    "LiteLLMSession",
    "McpServer",
    "Meter",
    "MimoCodeAgent",
    "MimoCodeAgentConfig",
    "MimoCodeSession",
    "MiniMaxCodeAgent",
    "MiniMaxCodeAgentConfig",
    "MiniMaxCodeSession",
    "Moment",
    "Occasion",
    "OhMyPiAgent",
    "OhMyPiAgentConfig",
    "OhMyPiSession",
    "OpencodeAgent",
    "OpencodeAgentConfig",
    "OpencodeSession",
    "PiAgent",
    "PiAgentConfig",
    "PiSession",
    "Question",
    "QwenCodeAgent",
    "QwenCodeAgentConfig",
    "QwenCodeSession",
    "Reading",
    "ReflectiveCommand",
    "ReflectiveTool",
    "Refused",
    "Saying",
    "SessionBase",
    "Shelf",
    "Stopped",
    "StreamSessionBase",
    "Toolbox",
    "Unfenced",
    "Unhooked",
    "Unrecoverable",
    "Unserved",
    "Usage",
    "Verdict",
    "anchored",
    "blinded",
]
