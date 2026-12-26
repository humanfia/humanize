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
one run (:func:`merged`, :func:`merger`, and what a merger copies the user's files with and
makes a directory among them with, outside the agent's fence: :func:`copied` and
:func:`unlinked`), the flow's own
tools served to a CLI
(:class:`Toolbox`, :func:`serve`),
a skill as a listing of a CLI's says it (:class:`Skill`, :func:`shortened_skill`), and the
session readers a trace is built
of (:class:`Session`, :class:`Action`, ..., and :mod:`wire`, protobuf read by field number
with no schema to read it against), which read a CLI's home through no link
(:func:`records`, :func:`opened`, and :func:`reached` for what is opened by name).

What a driver asks its CLI's catalogue with is here too: :func:`loaded`, the one JSON object
a CLI printed; :func:`rungs`, the efforts one model takes; and :func:`strict`, a JSON Schema
held closed as a strict structured output takes it -- beside :func:`supervises`, whether a
turn can be supervised on this machine at all, and :func:`open_everywhere`, whether a fence
holds nothing on any machine it is drawn on, rather than on this one alone.

Everything here is the very object Humanize's own drivers use, re-exported: a package
importing it from here rather than from `hmz.coganchor` keeps working when the engine's
modules move. The modules a driver reaches for whole -- the facts of every CLI
(:mod:`~hmz.coganchor.backends`), the accounts (:mod:`~hmz.coganchor.providers`), the models
(:mod:`~hmz.coganchor.models`), prices, settings and a litellm account as litellm's own
parameters (:mod:`~hmz.coganchor.litellm_params`) -- are here as modules.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, cast

from hmz.coganchor import backends, litellm_params, models, prices, providers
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
from hmz.coganchor.agents.background import (
    BACKGROUND_CLEANUP,
    BACKGROUND_WAIT,
    BackgroundWait,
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
    open_everywhere,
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
from hmz.coganchor.agents.metering import Attempt
from hmz.coganchor.agents.native import NativeCommand
from hmz.coganchor.agents.schemas import strict
from hmz.coganchor.agents.session import (
    _IN_SHAPE as IN_SHAPE,  # pyright: ignore[reportPrivateUsage] -- litellm's structured answer
)
from hmz.coganchor.agents.session import (
    _ended as ended,  # pyright: ignore[reportPrivateUsage]
)
from hmz.coganchor.agents.skills import SKILLS, Loaded, Skill
from hmz.coganchor.agents.skills import shortened as shortened_skill
from hmz.coganchor.agents.tools import Toolbox, serve
from hmz.coganchor.agents.watchdog import Watchdog
from hmz.coganchor.anchor import AnchorConfig
from hmz.coganchor.anchor import elsewhere as runs_elsewhere
from hmz.coganchor.backends import elsewhere, named, program
from hmz.coganchor.beneath import copied, opened, reached, unlinked
from hmz.coganchor.fence import Fence, inside, natives
from hmz.coganchor.homes import Home, Virtual, merged, merger
from hmz.coganchor.launch import popen, run, signalled, spawnable
from hmz.coganchor.machines import AnchoredConfig
from hmz.coganchor.providers.redirect import supervises
from hmz.coganchor.statepaths import programs
from hmz.coganchor.types import ReflectiveToolProtocol
from hmz.drivers._internal import settings
from hmz.drivers._internal.model.budget import Counting, Strictness
from hmz.drivers._internal.model.reflective import ReflectiveCommand, ReflectiveTool
from hmz.drivers.tracing.readers import _wire as wire
from hmz.drivers.tracing.session import (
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
    "BACKGROUND_CLEANUP",
    "BACKGROUND_WAIT",
    "CUTOFFS",
    "DRAIN_SECONDS",
    "EVERYWHERE",
    "IN_SHAPE",
    "KEEPING",
    "KINDS",
    "OUTCOMES",
    "SERVICE_TIERS",
    "SKILLS",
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
    "Attempt",
    "BackgroundWait",
    "Budget",
    "CommandSessionBase",
    "Counting",
    "Event",
    "Failed",
    "Fence",
    "Gate",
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
    "ReflectiveToolProtocol",
    "Saying",
    "Session",
    "SessionBase",
    "Skill",
    "Stopped",
    "StreamSessionBase",
    "Strictness",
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
    "copied",
    "elsewhere",
    "ended",
    "fetched",
    "identifying",
    "inside",
    "label",
    "litellm_params",
    "loaded",
    "mapping",
    "merged",
    "merger",
    "models",
    "named",
    "natives",
    "open_everywhere",
    "opened",
    "popen",
    "prices",
    "program",
    "programs",
    "providers",
    "reached",
    "records",
    "run",
    "rungs",
    "runs_elsewhere",
    "say",
    "serve",
    "settings",
    "shortened_skill",
    "signalled",
    "snapshot",
    "spawnable",
    "strict",
    "summarize",
    "supervises",
    "text_of",
    "title_of",
    "truncate",
    "unlinked",
    "wanted",
    "wire",
]


def loaded(said: str) -> dict[str, Any]:
    """One JSON object out of what a CLI printed when asked which models it runs.

    Raises:
      TypeError: If it printed something that is not an object.
      ValueError: If it printed something that is not JSON at all.
    """
    held = json.loads(said)
    if not isinstance(held, dict):
        raise TypeError("expected an object saying what it runs")
    return cast("dict[str, Any]", held)


def fetched(anchor: AnchorConfig, path: str) -> bytes | None:
    """One file of the machine an anchor reaches, as that machine has it.

    For a driver whose CLI runs here for work on another machine, and reads its project's own
    files there through this machine's mirror of it.

    Args:
      anchor: What reaches the machine the work is on.
      path: The file, as that machine names it.

    Returns:
      What it holds, or None where no file is there: none of that name, or a path through
      something that is no directory.

    Raises:
      ValueError: If that machine answered that the file cannot be read -- a directory where
        the file is asked for among them, which is there and is no file.
      OSError: If it cannot be reached.
    """
    import errno

    from hmz.coganchor.opened import Opened, TargetError

    opened, _ = Opened.at(anchor)
    with opened:
        try:
            return opened.read(path)
        except TargetError as why:
            if why.errno in (errno.ENOENT, errno.ENOTDIR):
                return None
            raise ValueError(why.strerror) from why


def rungs(profile: Profile, said: object) -> tuple[str, ...]:
    """The efforts one model takes, out of what its CLI said of it: its ladder narrowed.

    Args:
      profile: The CLI's.
      said: What it said the model takes, however it said it, or nothing.

    Returns:
      The efforts, hardest first: the whole ladder where it said nothing of the model, or
      named none it has a word for. The order is how hard each is, which is the ladder's to
      say, and a rung the CLI takes without documenting it (`beyond`) is kept on a ladder that
      was narrowed, never added to one nobody spoke about.
    """
    if not isinstance(said, list) or not said:
        return profile.efforts
    spoken = {str(one) for one in cast("list[Any]", said)}
    kept = tuple(
        rung for rung in profile.efforts if rung in spoken or rung in profile.beyond
    )
    return kept or profile.efforts
