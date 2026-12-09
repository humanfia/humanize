"""What a harness's driver is written with: the supported surface of Humanize's own engine.

A harness driver's agent subclasses one of the bases here, and its sessions one of theirs:

- :class:`AgentBase`, the agent: one CLI at one account, model and effort, holding sessions.
- :class:`SessionBase`, one conversation; and the two shapes nearly every CLI takes --
  :class:`CommandSessionBase` for a CLI run once per turn (`claude -p`, `opencode run`), its
  hooks `_turn`, `_reads`, `_result` and `_read_session_id`; :class:`StreamSessionBase` for one
  held open over a stream, its hooks `_command`, `_write`, `_read`, `_stale` and `_restarted`.
- :class:`AgentConfig`, what an agent is built from, subclassed with the CLI's own fields.

Around them: the :class:`Event` a turn yields and its kinds, the hooks a flow hangs on an
agent (:class:`Moment`, :class:`Occasion`, :class:`Verdict` ...), the helpers that start a
program as a turn of this run starts one (:func:`popen`, :func:`run`), a CLI's home built for
one run (:func:`merged`, :func:`merger`), the preload that watches a Node CLI from inside
(:func:`preloaded`), the flow's own tools served to a CLI (:class:`Toolbox`, :func:`serve`),
DeepSeek Harness's own skill provider as its user configured it, which the listing of its
skills reads too (:func:`skill_configuration`), and the session readers a trace is built
of (:class:`Session`, :class:`Action`, ..., and :mod:`wire`, protobuf read by field number
with no schema to read it against).

Everything here is the very object Humanize's own drivers use, re-exported: a package
importing it from here rather than from `hmz.coganchor` keeps working when the engine's
modules move. The modules a driver reaches for whole -- the facts of every CLI
(:mod:`~hmz.coganchor.backends`), the accounts (:mod:`~hmz.coganchor.providers`), the models
(:mod:`~hmz.coganchor.models`), prices, settings and the local gateway -- are here as modules.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from hmz.coganchor import backends, gateway, models, prices, providers, settings
from hmz.coganchor.agents._inputs import snapshot
from hmz.coganchor.agents.acp import (
    _ALWAYS as ACP_ALWAYS,  # pyright: ignore[reportPrivateUsage] -- grok's ACP mode
)
from hmz.coganchor.agents.acp import (
    _ANSWERED as ACP_ANSWERED,  # pyright: ignore[reportPrivateUsage]
)
from hmz.coganchor.agents.acp import (
    _CAPABILITIES as ACP_CAPABILITIES,  # pyright: ignore[reportPrivateUsage]
)
from hmz.coganchor.agents.acp import (
    _GRANTS as ACP_GRANTS,  # pyright: ignore[reportPrivateUsage]
)
from hmz.coganchor.agents.acp import (
    _SAYS as ACP_SAYS,  # pyright: ignore[reportPrivateUsage]
)
from hmz.coganchor.agents.acp import (
    _VERSION as ACP_VERSION,  # pyright: ignore[reportPrivateUsage]
)
from hmz.coganchor.agents.acp import (
    AcpAgent,
    AcpAgentConfig,
    AcpSession,
    McpServer,
)
from hmz.coganchor.agents.acp import (
    _bridged as acp_bridged,  # pyright: ignore[reportPrivateUsage]
)
from hmz.coganchor.agents.base import (
    _IN_SHAPE as IN_SHAPE,  # pyright: ignore[reportPrivateUsage] -- litellm's structured answer
)
from hmz.coganchor.agents.base import (
    DRAIN_SECONDS,
    KEEPING,
    WINDOW,
    AgentBase,
    CommandSessionBase,
    Meter,
    SessionBase,
    StreamSessionBase,
    identifying,
)
from hmz.coganchor.agents.base import (
    _ended as ended,  # pyright: ignore[reportPrivateUsage]
)
from hmz.coganchor.agents.base import (
    _programs as programs,  # pyright: ignore[reportPrivateUsage]
)
from hmz.coganchor.agents.config import (
    CUTOFFS,
    OUTCOMES,
    SERVICE_TIERS,
    AgentConfig,
    Budget,
    Unfenced,
    Unserved,
    anchored,
)
from hmz.coganchor.agents.dsh_skills import (
    configuration as skill_configuration,  # dsh's stock skill provider, as it is configured
)
from hmz.coganchor.agents.event import (
    KINDS,
    Event,
    Failed,
    Question,
    Saying,
    Stopped,
    Unrecoverable,
    Usage,
    say,
)
from hmz.coganchor.agents.hooks import (
    EVERYWHERE,
    SUBAGENTS,
    WAITING,
    Gate,
    Hook,
    Hooks,
    Hung,
    Moment,
    Occasion,
    Unhooked,
    Verdict,
    about,
    answers,
    arriving,
)
from hmz.coganchor.agents.native import NativeCommand
from hmz.coganchor.agents.preload import preloaded
from hmz.coganchor.agents.schemas import strict
from hmz.coganchor.agents.skills import Loaded, Skill
from hmz.coganchor.agents.tools import Toolbox, serve
from hmz.coganchor.agents.watchdog import Watchdog
from hmz.coganchor.anchor import AnchorConfig
from hmz.coganchor.anchor import elsewhere as runs_elsewhere
from hmz.coganchor.backends import elsewhere, named, program
from hmz.coganchor.faking import ReflectiveCommand, ReflectiveTool
from hmz.coganchor.fence import Fence, inside, natives
from hmz.coganchor.gateway import Gateway
from hmz.coganchor.homes import Home, Virtual, merged, merger
from hmz.coganchor.launch import popen, run, signalled, spawnable
from hmz.coganchor.machines import AnchoredConfig
from hmz.coganchor.providers.redirect import supervises
from hmz.runtime.tracing.readers import _wire as wire
from hmz.runtime.tracing.session import (
    Action,
    Session,
    label,
    mapping,
    records,
    summarize,
    text_of,
    title_of,
    truncate,
    wanted,
)

if TYPE_CHECKING:
    from hmz.harnessdrivers.profile import Profile

__all__ = [
    "ACP_ALWAYS",
    "ACP_ANSWERED",
    "ACP_CAPABILITIES",
    "ACP_GRANTS",
    "ACP_SAYS",
    "ACP_VERSION",
    "CUTOFFS",
    "DRAIN_SECONDS",
    "EVERYWHERE",
    "IN_SHAPE",
    "KEEPING",
    "KINDS",
    "OUTCOMES",
    "SERVICE_TIERS",
    "SUBAGENTS",
    "WAITING",
    "WINDOW",
    "AcpAgent",
    "AcpAgentConfig",
    "AcpSession",
    "Action",
    "AgentBase",
    "AgentConfig",
    "AnchorConfig",
    "AnchoredConfig",
    "Budget",
    "CommandSessionBase",
    "Event",
    "Failed",
    "Fence",
    "Gate",
    "Gateway",
    "Home",
    "Hook",
    "Hooks",
    "Hung",
    "Loaded",
    "McpServer",
    "Meter",
    "Moment",
    "NativeCommand",
    "Occasion",
    "Question",
    "ReflectiveCommand",
    "ReflectiveTool",
    "Saying",
    "Session",
    "SessionBase",
    "Skill",
    "Stopped",
    "StreamSessionBase",
    "Toolbox",
    "Unfenced",
    "Unhooked",
    "Unrecoverable",
    "Unserved",
    "Usage",
    "Verdict",
    "Virtual",
    "Watchdog",
    "about",
    "acp_bridged",
    "anchored",
    "answers",
    "arriving",
    "backends",
    "elsewhere",
    "ended",
    "gateway",
    "identifying",
    "inside",
    "label",
    "loaded",
    "mapping",
    "merged",
    "merger",
    "models",
    "named",
    "natives",
    "popen",
    "preloaded",
    "prices",
    "program",
    "programs",
    "providers",
    "records",
    "run",
    "rungs",
    "runs_elsewhere",
    "say",
    "serve",
    "settings",
    "signalled",
    "skill_configuration",
    "snapshot",
    "spawnable",
    "strict",
    "summarize",
    "supervises",
    "text_of",
    "title_of",
    "truncate",
    "wanted",
    "wire",
]


def loaded(said: str) -> dict[str, Any]:
    """One JSON object out of what a CLI printed when asked which models it runs.

    Raises:
      TypeError: If it printed something that is not an object.
      ValueError: If it printed something that is not JSON at all.
    """
    return models._loaded(said)  # pyright: ignore[reportPrivateUsage]  # noqa: SLF001


def rungs(profile: Profile, said: object) -> tuple[str, ...]:
    """The efforts one model takes, out of what its CLI said of it: its ladder narrowed.

    Args:
      profile: The CLI's.
      said: What it said the model takes, however it said it, or nothing.

    Returns:
      The efforts, hardest first: the whole ladder where it said nothing of the model, or
      named none it has a word for.
    """
    return models._rungs(profile, said)  # pyright: ignore[reportPrivateUsage]  # noqa: SLF001
