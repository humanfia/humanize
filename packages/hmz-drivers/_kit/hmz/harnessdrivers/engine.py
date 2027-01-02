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
program as a turn of this run starts one (:func:`popen`, :func:`run`), the flow's own tools
served to a CLI (:class:`Toolbox`, :func:`serve`), a skill as a listing of a CLI's says it
(:class:`Skill`, :func:`shortened_skill`), and the session readers a trace is built of
(:class:`Session`, :class:`Action`, ..., and :mod:`wire`, protobuf read by field number with no
schema to read it against), which read a CLI's home through no link (:func:`records`,
:func:`opened`, and :func:`reached` for what is opened by name).

What a driver asks its CLI's catalogue with is here too: :func:`loaded`, the one JSON object
a CLI printed; :func:`rungs`, the efforts one model takes; and :func:`strict`, a JSON Schema
held closed as a strict structured output takes it.

The owner of a driver's process starts its CLIs, over the calls of `protocol/harnessdriver`:
:func:`popen` and :func:`run` do so as they are, and answer a :class:`Process`. For that are
:class:`Edits`, what a session's `_edits` asks of the home its CLI is started in; :class:`Runs` and
:class:`Permit`, where that CLI runs and what it is held to, an agent's `runs` and `permit`;
:func:`work_file`, a file where the work is; and :func:`relayed`, for a library that starts its CLI
itself.

Everything here is the very object Humanize's own drivers use, re-exported: a package
importing it from here keeps working when the engine's
modules move. The modules a driver reaches for whole -- the facts of every CLI
(:mod:`~hmz.harnessdrivers._engine.backends`), the models
(:mod:`~hmz.harnessdrivers._engine.models`), prices, settings and a litellm account as litellm's own
parameters (:mod:`~hmz.harnessdrivers._shared.litellm_params`) -- are here as modules.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from hmz.drivers._internal import settings
    from hmz.drivers._internal.beneath import opened, reached
    from hmz.drivers._internal.model.accounts import Model, Way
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
    from hmz.harnessdrivers._engine import backends, models, prices
    from hmz.harnessdrivers._engine._inputs import snapshot
    from hmz.harnessdrivers._engine.acp import (
        _ALWAYS as ACP_ALWAYS,  # pyright: ignore[reportPrivateUsage] -- grok's ACP mode
    )
    from hmz.harnessdrivers._engine.acp import (
        _ANSWERED as ACP_ANSWERED,  # pyright: ignore[reportPrivateUsage]
    )
    from hmz.harnessdrivers._engine.acp import (
        _CAPABILITIES as ACP_CAPABILITIES,  # pyright: ignore[reportPrivateUsage]
    )
    from hmz.harnessdrivers._engine.acp import (
        _GRANTS as ACP_GRANTS,  # pyright: ignore[reportPrivateUsage]
    )
    from hmz.harnessdrivers._engine.acp import (
        _SAYS as ACP_SAYS,  # pyright: ignore[reportPrivateUsage]
    )
    from hmz.harnessdrivers._engine.acp import (
        _VERSION as ACP_VERSION,  # pyright: ignore[reportPrivateUsage]
    )
    from hmz.harnessdrivers._engine.acp import (
        AcpAgent,
        AcpAgentConfig,
        AcpSession,
        McpServer,
    )
    from hmz.harnessdrivers._engine.acp import (
        _bridged as acp_bridged,  # pyright: ignore[reportPrivateUsage]
    )
    from hmz.harnessdrivers._engine.backends import named, program
    from hmz.harnessdrivers._engine.background import (
        BACKGROUND_CLEANUP,
        BACKGROUND_WAIT,
        BackgroundWait,
    )
    from hmz.harnessdrivers._engine.base import (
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
    from hmz.harnessdrivers._engine.config import (
        CUTOFFS,
        OUTCOMES,
        SERVICE_TIERS,
        AgentConfig,
        Budget,
        Unfenced,
        Unserved,
    )
    from hmz.harnessdrivers._engine.event import (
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
    from hmz.harnessdrivers._engine.hooks import (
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
    from hmz.harnessdrivers._engine.launch import popen, run, signalled
    from hmz.harnessdrivers._engine.metering import Attempt
    from hmz.harnessdrivers._engine.native import NativeCommand
    from hmz.harnessdrivers._engine.owned import Edits, Permit, Process, Runs, work_file
    from hmz.harnessdrivers._engine.relaying import relayed
    from hmz.harnessdrivers._engine.schemas import strict
    from hmz.harnessdrivers._engine.session import (
        _IN_SHAPE as IN_SHAPE,  # pyright: ignore[reportPrivateUsage] -- litellm's structured answer
    )
    from hmz.harnessdrivers._engine.session import (
        _ended as ended,  # pyright: ignore[reportPrivateUsage]
    )
    from hmz.harnessdrivers._engine.skills import SKILLS, Loaded, Skill
    from hmz.harnessdrivers._engine.skills import shortened as shortened_skill
    from hmz.harnessdrivers._engine.statepaths import programs
    from hmz.harnessdrivers._engine.tools import Toolbox, serve
    from hmz.harnessdrivers._engine.watchdog import Watchdog
    from hmz.harnessdrivers._shared import litellm_params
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
    "Attempt",
    "BackgroundWait",
    "Budget",
    "CommandSessionBase",
    "Counting",
    "Edits",
    "Event",
    "Failed",
    "Gate",
    "Hook",
    "Hooks",
    "Hung",
    "Loaded",
    "McpServer",
    "Meter",
    "Model",
    "Moment",
    "NativeCommand",
    "Occasion",
    "Permit",
    "Process",
    "Question",
    "ReflectiveCommand",
    "ReflectiveTool",
    "Runs",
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
    "Watchdog",
    "Way",
    "about",
    "acp_bridged",
    "answers",
    "arriving",
    "backends",
    "ended",
    "identifying",
    "label",
    "litellm_params",
    "loaded",
    "mapping",
    "models",
    "named",
    "opened",
    "popen",
    "prices",
    "program",
    "programs",
    "reached",
    "records",
    "relayed",
    "run",
    "rungs",
    "say",
    "serve",
    "settings",
    "shortened_skill",
    "signalled",
    "snapshot",
    "strict",
    "summarize",
    "text_of",
    "title_of",
    "truncate",
    "wanted",
    "wire",
    "work_file",
]

#: Which module each of them is written in, imported the first time it is named: a driver that is
#: only asked what it is needs next to none of them.
_WRITTEN = {
    "ACP_ALWAYS": "hmz.harnessdrivers._engine.acp",
    "ACP_ANSWERED": "hmz.harnessdrivers._engine.acp",
    "ACP_CAPABILITIES": "hmz.harnessdrivers._engine.acp",
    "ACP_GRANTS": "hmz.harnessdrivers._engine.acp",
    "ACP_SAYS": "hmz.harnessdrivers._engine.acp",
    "ACP_VERSION": "hmz.harnessdrivers._engine.acp",
    "AcpAgent": "hmz.harnessdrivers._engine.acp",
    "AcpAgentConfig": "hmz.harnessdrivers._engine.acp",
    "AcpSession": "hmz.harnessdrivers._engine.acp",
    "Action": "hmz.drivers.tracing.session",
    "AgentBase": "hmz.harnessdrivers._engine.base",
    "AgentConfig": "hmz.harnessdrivers._engine.config",
    "Attempt": "hmz.harnessdrivers._engine.metering",
    "BACKGROUND_CLEANUP": "hmz.harnessdrivers._engine.background",
    "BACKGROUND_WAIT": "hmz.harnessdrivers._engine.background",
    "BackgroundWait": "hmz.harnessdrivers._engine.background",
    "Budget": "hmz.harnessdrivers._engine.config",
    "CUTOFFS": "hmz.harnessdrivers._engine.config",
    "CommandSessionBase": "hmz.harnessdrivers._engine.base",
    "Counting": "hmz.drivers._internal.model.budget",
    "DRAIN_SECONDS": "hmz.harnessdrivers._engine.base",
    "EVERYWHERE": "hmz.harnessdrivers._engine.hooks",
    "Edits": "hmz.harnessdrivers._engine.owned",
    "Event": "hmz.harnessdrivers._engine.event",
    "Failed": "hmz.harnessdrivers._engine.event",
    "Gate": "hmz.harnessdrivers._engine.hooks",
    "Hook": "hmz.harnessdrivers._engine.hooks",
    "Hooks": "hmz.harnessdrivers._engine.hooks",
    "Hung": "hmz.harnessdrivers._engine.hooks",
    "IN_SHAPE": "hmz.harnessdrivers._engine.session",
    "KEEPING": "hmz.harnessdrivers._engine.base",
    "KINDS": "hmz.harnessdrivers._engine.event",
    "Loaded": "hmz.harnessdrivers._engine.skills",
    "McpServer": "hmz.harnessdrivers._engine.acp",
    "Meter": "hmz.harnessdrivers._engine.base",
    "Model": "hmz.drivers._internal.model.accounts",
    "Moment": "hmz.harnessdrivers._engine.hooks",
    "NativeCommand": "hmz.harnessdrivers._engine.native",
    "OUTCOMES": "hmz.harnessdrivers._engine.config",
    "Occasion": "hmz.harnessdrivers._engine.hooks",
    "Permit": "hmz.harnessdrivers._engine.owned",
    "Process": "hmz.harnessdrivers._engine.owned",
    "Question": "hmz.harnessdrivers._engine.event",
    "ReflectiveCommand": "hmz.drivers._internal.model.reflective",
    "ReflectiveTool": "hmz.drivers._internal.model.reflective",
    # Not offered: a driver written for an earlier release may import it by name.
    "ReflectiveToolProtocol": "hmz.drivers._internal.model.reflective",
    "Runs": "hmz.harnessdrivers._engine.owned",
    "SERVICE_TIERS": "hmz.harnessdrivers._engine.config",
    "SKILLS": "hmz.harnessdrivers._engine.skills",
    "SUBAGENTS": "hmz.harnessdrivers._engine.hooks",
    "Saying": "hmz.harnessdrivers._engine.event",
    "Session": "hmz.drivers.tracing.session",
    "SessionBase": "hmz.harnessdrivers._engine.base",
    "Skill": "hmz.harnessdrivers._engine.skills",
    "Stopped": "hmz.harnessdrivers._engine.event",
    "StreamSessionBase": "hmz.harnessdrivers._engine.base",
    "Strictness": "hmz.drivers._internal.model.budget",
    "Toolbox": "hmz.harnessdrivers._engine.tools",
    "Unfenced": "hmz.harnessdrivers._engine.config",
    "Unhooked": "hmz.harnessdrivers._engine.hooks",
    "Unrecoverable": "hmz.harnessdrivers._engine.event",
    "Unserved": "hmz.harnessdrivers._engine.config",
    "Usage": "hmz.harnessdrivers._engine.event",
    "Verdict": "hmz.harnessdrivers._engine.hooks",
    "WAITING": "hmz.harnessdrivers._engine.hooks",
    "WINDOW": "hmz.harnessdrivers._engine.base",
    "Watchdog": "hmz.harnessdrivers._engine.watchdog",
    "Way": "hmz.drivers._internal.model.accounts",
    "about": "hmz.harnessdrivers._engine.hooks",
    "acp_bridged": "hmz.harnessdrivers._engine.acp",
    "answers": "hmz.harnessdrivers._engine.hooks",
    "arriving": "hmz.harnessdrivers._engine.hooks",
    "backends": "hmz.harnessdrivers._engine.backends",
    "ended": "hmz.harnessdrivers._engine.session",
    "identifying": "hmz.harnessdrivers._engine.base",
    "label": "hmz.drivers.tracing.session",
    "litellm_params": "hmz.harnessdrivers._shared.litellm_params",
    "mapping": "hmz.drivers.tracing.session",
    "models": "hmz.harnessdrivers._engine.models",
    "named": "hmz.harnessdrivers._engine.backends",
    "opened": "hmz.drivers._internal.beneath",
    "popen": "hmz.harnessdrivers._engine.launch",
    "prices": "hmz.harnessdrivers._engine.prices",
    "program": "hmz.harnessdrivers._engine.backends",
    "programs": "hmz.harnessdrivers._engine.statepaths",
    "reached": "hmz.drivers._internal.beneath",
    "records": "hmz.drivers.tracing.session",
    "relayed": "hmz.harnessdrivers._engine.relaying",
    "run": "hmz.harnessdrivers._engine.launch",
    "say": "hmz.harnessdrivers._engine.event",
    "serve": "hmz.harnessdrivers._engine.tools",
    "settings": "hmz.drivers._internal.settings",
    "shortened_skill": "hmz.harnessdrivers._engine.skills",
    "signalled": "hmz.harnessdrivers._engine.launch",
    "snapshot": "hmz.harnessdrivers._engine._inputs",
    "strict": "hmz.harnessdrivers._engine.schemas",
    "summarize": "hmz.drivers.tracing.session",
    "text_of": "hmz.drivers.tracing.session",
    "title_of": "hmz.drivers.tracing.session",
    "truncate": "hmz.drivers.tracing.session",
    "wanted": "hmz.drivers.tracing.session",
    "wire": "hmz.drivers.tracing.readers._wire",
    "work_file": "hmz.harnessdrivers._engine.owned",
}

#: What each is called there where that is not its name here, or "" for the module itself.
_CALLED = {
    "ACP_ALWAYS": "_ALWAYS",
    "ACP_ANSWERED": "_ANSWERED",
    "ACP_CAPABILITIES": "_CAPABILITIES",
    "ACP_GRANTS": "_GRANTS",
    "ACP_SAYS": "_SAYS",
    "ACP_VERSION": "_VERSION",
    "IN_SHAPE": "_IN_SHAPE",
    "acp_bridged": "_bridged",
    "backends": "",
    "ended": "_ended",
    "litellm_params": "",
    "models": "",
    "prices": "",
    "settings": "",
    "shortened_skill": "shortened",
    "wire": "",
}


def __getattr__(name: str) -> object:
    """Hands through what this module offers, out of the module it is written in.

    Args:
      name: What was asked for.

    Returns:
      The same object that module holds, so that there is one of each however it was reached.

    Raises:
      AttributeError: If nothing here is called that, as for any other module.
    """
    from importlib import import_module

    where_ = _WRITTEN.get(name)
    if where_ is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module = import_module(where_)
    called = _CALLED.get(name, name)
    found = getattr(module, called) if called else module
    globals()[name] = found
    return found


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
