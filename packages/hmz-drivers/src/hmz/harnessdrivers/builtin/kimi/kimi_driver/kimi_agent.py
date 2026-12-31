"""Kimi Code: the app server it serves itself from, where a session is more than its prompts.

``kimi --prompt`` takes a prompt and nothing else. A ``/goal`` written into one is text the model
reads rather than a goal its runtime keeps, there is no flag for swarm mode, the effort an agent
is configured with has nowhere to go, and a turn already running has nowhere to be talked to.
``kimi web`` is the same binary serving the sessions its own browser client drives, and there
all four are things done to the session a turn is submitted to.

Which is the whole answer to why this backend is not driven through its headless mode. The
CLI has a real one -- ``kimi -p <prompt> --output-format stream-json`` prints a turn as it
happens, and for a driver that only wanted the words that would be the shorter road. It is not
taken because three of the things this driver is for are not in it. There is no route to a turn
that is already running, so :meth:`KimiCodeCLISession.interject` -- the reason ``steers`` is
True here at all -- would have nothing to write to. There is no per-session profile, so the
permission mode an agent runs at, its thinking level and its swarm width would have to be the
process's own flags, fixed for the life of a prompt that is one turn long anyway. And a turn that
stops -- to ask, or for a tool it wants approving -- stops against a terminal there, not against
an object with an id that something else can resolve; the daemon holds each as an interaction
of its session (`GET /sessions/<id>/interactions`), which is what lets a flow answer or refuse
one with nobody at a keyboard. The server is the only surface in this CLI where a session is a
thing rather than an invocation, so the daemon it is, and the cost of that choice -- one
``kimi web`` per agent, and its argv -- is paid below.

Which daemon: one speaking the Kimi Agent Protocol 1.x, which is Kimi Code 2.7.0 or later --
the release that dropped the last of the routes older drivers read (`/status`, `/goal`,
`/messages`, `/approvals`, `/questions`) for the session's `activity`, its agents' turns and its
interactions. Read off 2.9.1's own `kap.md`, `openapi.json` and `asyncapi.json`, and driven
against a live 2.9.1 through an approval, a question, a goal, a steer and a compaction. An older
daemon is refused as it starts (:class:`_AppServer`), by name, rather than failing every turn.

What a person types at Kimi's own prompt reaches a chat here as far as that server reaches,
and no further (:mod:`hmz.coganchor.agents.native`). Read off the routes 2.9.1 serves, which
are what Kimi's own web client sends them as:

- `/<skill>` for every skill `GET /sessions/<id>/skills` lists that a person may activate is
  called, as the prompt's `skills` -- the activation the server renders the skill into, with
  what follows the name as its arguments.
- `/compact [instructions]` is called, as `POST /sessions/<id>:compact`, and the turn is over
  once the session stops being busy with it.

Both only once there is a conversation: until then a `/` line is text, as the catalog says.

And nothing else, because nothing else has a route: there is no shell route for a `!`, no
mention for an `@` beyond the text the model reads, and Kimi's other slash commands are its
terminal's. Until the server holds a conversation there are no skills to list, so the catalog
is empty and every line is text.
"""

# A session and the agent holding it are two halves of one object declared in one
# file, which is what the underscore keeps out of the package rather than out of them.
# pyright: reportPrivateUsage=false

from __future__ import annotations

import collections
import contextlib
import importlib
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import weakref
from collections import Counter
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, ClassVar, cast

from hmz.coganchor.types import accounts
from hmz.harnessdrivers._shared.host import NotOpenError, named_merger
from hmz.harnessdrivers.engine import (
    BACKGROUND_CLEANUP as _DEFAULT_BACKGROUND_CLEANUP,
)
from hmz.harnessdrivers.engine import (
    BACKGROUND_WAIT as _DEFAULT_BACKGROUND_WAIT,
)
from hmz.harnessdrivers.engine import (
    EVERYWHERE,
    AgentBase,
    AgentConfig,
    BackgroundWait,
    Event,
    Failed,
    Moment,
    NativeCommand,
    Question,
    SessionBase,
    Unrecoverable,
    Usage,
    Watchdog,
    merged,
    popen,
    run,
    say,
    signalled,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator, Mapping
    from pathlib import Path
    from types import ModuleType

    from pydantic import BaseModel
    from websockets.sync.client import ClientConnection

    from hmz.harnessdrivers.engine import Fence, Home, Loaded, Virtual

#: Bounded background-work wait and teardown defaults for Kimi sessions reporting
#: `activity == "background"`.
BACKGROUND_WAIT = _DEFAULT_BACKGROUND_WAIT
BACKGROUND_CLEANUP = _DEFAULT_BACKGROUND_CLEANUP

#: What to say when the websocket client a session is told about its own turn over is not
#: in this Python environment. Kimi Code is an extra rather than part of every install, so
#: this is a choice somebody made rather than an install gone wrong, and the way back is
#: named where it is missed.
_EXTRA = (
    "Kimi Code needs the websocket client its app server's notifications ride on, which is "
    "the [kimi] extra and is not installed in this Python environment: uv sync --extra kimi "
    "from a checkout, or pip install 'websockets>=17.4,<18'"
)

#: The one line `kimi web` prints once it is listening, and the only place the port it took --
#: asked for as 0, so that two flows on one machine cannot collide -- and its token are said.
#:
#: Printed only by a server whose log level is *not* `silent`, which is the whole reason
#: :attr:`KimiCodeCLIAgentConfig.log_level` exists and does not default to the CLI's own
#: default. `kimi web` writes one of two ready outputs: the compact line this reads at any
#: level from `fatal` to `trace`, and a drawn banner -- logo, ANSI colour, the token on a
#: line of its own -- at `silent`. Omitting `--log-level` is `silent`, so the bare command a
#: person runs is the one shape a machine cannot read, and a daemon started without the flag
#: would leave this loop reading banner lines that never match until the agent was collected.
#: Verified against 0.42.0 by starting both, and again against 2.9.1.
_LISTENING = re.compile(r"^Kimi server: (\S+)/#token=(\S+)$")

#: What `kimi web --log-level` takes, and the one of them this driver cannot be run at. The
#: level is the daemon's own logging, which nothing here reads -- what it decides for us is
#: the shape of the ready line above, so `silent` is refused where the config arrives rather
#: than hung on where the daemon starts.
LOG_LEVELS = ("fatal", "error", "warn", "info", "debug", "trace", "silent")
_BANNERED = "silent"

#: The levels left once the unreadable one is out, which is what a flow that named something
#: Kimi has never heard of is offered. Listing `silent` there would be offering the refusal
#: below as the way out of the refusal above.
READABLE = tuple(level for level in LOG_LEVELS if level != _BANNERED)

#: The highest port there is, which is as much as this driver can say about one: whether the
#: number is free is the system's answer and it gives it by refusing to bind, not by refusing
#: the config. 0 is the useful end of the range and the default -- it means ask for any.
_PORT_MAX = 65535


@dataclass
class _Running:
    """The turn under way, if one is: which session it is in, and what it is running at.

    Written as the turn opens and cleared when it is over, read by whoever wants to put a word
    in. A prompt sent to a session that is working is queued rather than run, and steering it
    is what moves it into the turn already running instead of leaving it for the next one.
    """

    session: str | None = None
    config: dict[str, Any] = field(default_factory=dict[str, Any])
    #: The daemon the turn is running on, and the prompt it is: what a cut aborts, and what
    #: the turn asks what it is waiting on -- never a daemon started after it was put down.
    server: _AppServer | None = None
    prompt: str | None = None


#: How often a running turn is asked whether it is still running, how long one call may take,
#: and how long a daemon being taken down is given to go before it is left to the system.
_POLL_SECONDS = 1.0
_CALL_SECONDS = 60.0
_STOP_SECONDS = 5.0

#: How many of the last lines a daemon printed are kept to say why it never listened.
_TOLD = 20

#: The one line `kimi fork` prints, which is where the session it cut is named.
_FORKED = re.compile(r"Forked to (\S+)")

#: Event-capable daemons need polling only as recovery while the model is thinking.
_RECOVERY_SECONDS = 10.0

#: The protocol major this driver speaks, as `GET /meta` names it in
#: `kimi_agent_protocol_version`. A daemon that names none predates the protocol -- Kimi Code
#: before 2.7.0 -- and serves routes this driver no longer reads.
_PROTOCOL = "1"

#: The status a daemon answers with for a route it does not serve.
_ABSENT = 404

#: What to tell somebody whose `kimi` is too old for this driver.
_UPGRADE = "npm i -g @moonshot-ai/kimi-code@latest"

#: The agent of a session a turn is put to, and the only one whose turns are read back. A
#: swarm's members and a delegated subagent are agents of the same session under ids of their
#: own; what they say reaches the main agent as tool output, and what they cost is counted off
#: the event socket (:class:`_Updates`), where every agent's steps are published.
_MAIN = "main"

#: How many of an agent's turns one read asks for: the route takes up to 200 and answers with
#: the newest. A turn is usually one, a goal or a steered word a few more, and a turn that ran
#: past this many is paged back through with `before_ordinal`.
_PAGE = 50


def _websockets(name: str) -> ModuleType:
    """Loads part of the websocket client only when a kimi session needs one."""
    try:
        return importlib.import_module(name)
    except ModuleNotFoundError as why:
        if why.name != "websockets":
            raise
        raise ModuleNotFoundError(_EXTRA) from why


def _failure() -> type[Exception]:
    """What the websocket client raises, which every read of one here is caught by."""
    module = _websockets("websockets.exceptions")
    return cast("type[Exception]", vars(module)["WebSocketException"])


def _update(socket: ClientConnection, deadline: float) -> dict[str, Any]:
    """Read one bounded event frame, refusing malformed or stalled event streams."""
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError
    message = json.loads(socket.recv(timeout=remaining))
    if not isinstance(message, dict):
        raise TypeError("Kimi event frames must be objects")
    return cast("dict[str, Any]", message)


class _Updates:
    """Wake a session reader when its daemon has something new to read, and count steps.

    REST remains authoritative for turns, interactions and whether the session is working. A
    refused subscription or a lost connection returns to polling a second apart without
    resubmitting a prompt.

    Two things are carried here rather than merely announced here. What each step of every
    agent of the session cost: `turn.updated` frames carry a step's `usage`, and the event
    socket is the only place a swarm member's or a subagent's steps are said at all -- the
    turns route is read for `main` alone. And whether the session's goal is still being
    pursued: the `goal` frame is the only place 2.7.0 onwards says it, the `/goal` route having
    gone.
    """

    def __init__(
        self,
        base: str,
        token: str,
        session: str,
        stepped: dict[tuple[str, str, int], Counter[str]],
    ) -> None:
        """Subscribes to one session of the daemon, falling back to polling if it cannot.

        Args:
          base: Where the daemon is listening.
          token: What it takes to be let in.
          session: The one session of it this listener carries, and the only one it counts.
          stepped: That session's own steps, by agent, turn and index, each with what it cost.
            The session's rather than this listener's, because a turn spends what the turns
            before it spent as well: the meter is told the rise across a total. Keyed rather
            than added up, so a step the daemon publishes twice is counted once.
        """
        # Loaded here rather than where this module is read, so that an install without
        # the `kimi` extra still holds every other backend. Before the try below, because
        # what the client raises is half of what that try catches.
        connect = cast(
            "Callable[..., ClientConnection]",
            vars(_websockets("websockets.sync.client"))["connect"],
        )
        self._failed = _failure()
        self._session = session
        self._stepped = stepped
        self._socket: ClientConnection | None = None
        self._contexts = contextlib.ExitStack()
        #: Whether the main agent's latest turn has ended, as the daemon last said.
        self.ended = False
        #: What the daemon last said of the session's goal: its `status`, or None for no
        #: goal -- and None too while nothing has been heard, which is what a reader without
        #: this listener assumes.
        self.goal: str | None = None
        try:
            socket = self._contexts.enter_context(
                connect(
                    base.replace("http:", "ws:", 1) + "/ws",
                    additional_headers={"Authorization": f"Bearer {token}"},
                    proxy=None,
                    compression=None,
                    ping_interval=None,
                    open_timeout=1,
                    # A full notification queue can delay its close handshake; REST has
                    # already settled the turn, so disposing this listener needs little grace.
                    close_timeout=0.1,
                )
            )
            self._socket = socket
            socket.send(
                json.dumps(
                    {"type": "subscribe", "request_id": "hmz", "session_id": session}
                )
            )
            deadline = time.monotonic() + 1
            while True:
                message = _update(socket, deadline)
                if (
                    message.get("type") == "response"
                    and message.get("request_id") == "hmz"
                ):
                    if message.get("code") != 0:
                        self.close()
                    break
                self._heard(message)
        except (OSError, self._failed, ValueError, TypeError):
            self.close()

    def _heard(self, message: Mapping[str, Any]) -> str | None:
        """Takes in one frame of this session: a step's cost, a turn's end, the goal.

        Returns:
          The frame's type where it is about this session, else None.
        """
        if message.get("session_id") != self._session:
            return None
        kind = str(message.get("type"))
        main = message.get("agent_id", _MAIN) == _MAIN
        if kind == "turn.updated":
            step = message.get("step")
            if isinstance(step, dict):
                said = cast("dict[str, Any]", step)
                # Every agent of it, not only `main`: a swarm's members and a delegated
                # subagent run inside this session and their requests are its bill.
                index = said.get("index")
                if isinstance(index, int) and (spent := _spent(said)):
                    key = (
                        str(message.get("agent_id") or _MAIN),
                        # A frame naming no turn is told apart by when it was sent, so
                        # that the first step of every such turn is not the same one.
                        str(
                            message.get("turn_id")
                            or message.get("event_created_at")
                            or len(self._stepped)
                        ),
                        index,
                    )
                    self._stepped[key] = spent
        elif kind == "turn.started" and main:
            self.ended = False
        elif kind == "turn.ended" and main:
            self.ended = True
        elif kind == "goal" and main:
            goal = message.get("goal")
            self.goal = (
                str(cast("dict[str, Any]", goal).get("status"))
                if isinstance(goal, dict)
                else None
            )
        return kind

    def wait(self, *, settled: bool) -> None:
        """Wait for progress, falling back to ordinary polling after a disconnect."""
        socket = self._socket
        if socket is None:
            # Nothing is being told, so everything is asked: this is the plain polling the
            # backend ran on before there were notifications.
            time.sleep(_POLL_SECONDS)
            return
        # Keep the extra REST read after completion, without its polling delay once the
        # daemon has confirmed that this turn's final events have been published.
        if settled and self.ended:
            return
        started = time.monotonic()
        deadline = started + (_POLL_SECONDS if settled else _RECOVERY_SECONDS)
        try:
            while True:
                message = _update(socket, deadline)
                if message.get("type") == "ping":
                    socket.send(json.dumps({"type": "pong"}))
                    continue
                kind = self._heard(message)
                if kind is None:
                    continue
                if kind == "turn.ended" and message.get("agent_id", _MAIN) == _MAIN:
                    return
                if kind == "interaction" and message.get("status") == "pending":
                    # A turn that stopped to ask is read at once -- unless it is the grace a
                    # stopped one is given, which only `turn.ended` above cuts short.
                    if not settled:
                        return
                    continue
                # Everything else is progress, read back at the cadence a stream of it can
                # afford: one `kimi web` serves every session of its agent, and a reader
                # woken per streamed token would spend it on one session's `cat`.
                deadline = min(deadline, started + _POLL_SECONDS)
        except TimeoutError:
            return  # Event delivery is never the only way to finish.
        except (OSError, self._failed, ValueError, TypeError):
            self.close()

    def close(self) -> None:
        """Release the subscription, including a partially completed handshake."""
        if self._socket is not None:
            self._socket = None
            # Nothing heard any more is nothing known: a reader carrying on without this
            # listener goes by REST alone.
            self.goal = None
            with contextlib.suppress(OSError, self._failed):
                self._contexts.close()


#: The four kinds a step or a turn reports its usage in, and what each is here. `input_other`
#: is **not** the input: the CLI's own total input is `input_other + input_cache_read +
#: input_cache_creation`, so `input_other` is the part of the input no cache served. That is
#: exactly what :data:`hmz.coganchor.agents.event.KINDS` means by `input` -- the kinds there
#: are counted so that adding them up is the whole of what crossed the wire, which they only
#: are if the cached part is not also inside the input -- so the two line up kind for kind.
#: Reading `input_other` as the whole input, or adding the caches into it, would report a turn
#: at several times what it cost. Every kind of token counts: what a rate is measuring is the
#: traffic, and a cache read crosses the wire like anything else.
_STEPPED = {
    "input": "input_other",
    "output": "output",
    "cache_read": "input_cache_read",
    "cache_write": "input_cache_creation",
}


def _spent(said: Mapping[str, Any]) -> Counter[str]:
    """What a step or a turn says it cost, by the kind this package counts in.

    Args:
      said: A step of a `turn.updated` frame, or a turn as the turns route reads it back.

    Returns:
      Its four counts, and nothing at all for one that carried none -- `usage` is optional in
      the daemon's own schema, and one that does not say adds nothing rather than costing
      nothing.
    """
    usage = said.get("usage")
    if not isinstance(usage, dict):
        return Counter()
    told = cast("dict[str, Any]", usage)
    return Counter(
        {
            kind: tokens
            for kind, named in _STEPPED.items()
            # Nothing below zero: a running total a turn's spending is the rise across must
            # not be bought back by a count that went the wrong way.
            if isinstance(count := told.get(named), (int, float))
            and (tokens := int(count)) > 0
        }
    )


#: What each kind of item a turn is written in reads as. An item of a kind that is not here
#: is not shown: a notification or a compaction record is not a line of a transcript.
_ITEMS = {"assistant_message": "text", "reasoning": "reasoning", "tool_call": "tool"}

#: What a decision on an approval is, as the interactions route takes one. `approved` lets
#: the tool run; `rejected` hands the model back a line saying it was not run, with whatever
#: `feedback` said appended as the reason -- a turn that carries on having been refused rather
#: than one that ends. `cancelled` is the third, and nothing here sends it.
#:
#: `scope` is left off deliberately. `session` there writes the approval down as a rule the
#: session keeps, so every later call matching it is approved by the daemon without ever being
#: raised -- which would be a hook hung on `PERMISSION_REQUEST` seeing the first `Bash` of a
#: turn and none of the twenty after it. An approval answered here is answered once, for the
#: call that raised it. `selected_label` names which option a plan review offered was taken,
#: and a plan review is a thing shown to a person.
_ANSWERS = ("approved", "rejected")

#: The two permission modes a fenced Kimi session is run at, by the names 0.42.0's daemon
#: takes in `permission_mode`. Plan mode, the other key the profile takes beside it, is always
#: sent off where either is sent.
#:
#: The names mislead, so here is 0.42.0's own ladder. Kimi calls them Always Ask (`manual`),
#: Ask When Needed (`yolo`) and Never Ask (`auto`), loosest last -- `yolo` is the middle one
#: and not the top one the word suggests. What decides it is the order its permission policies
#: are consulted in, the first to answer winning: the one that approves everything on `auto`
#: is consulted fourth, ahead of every policy that would ask, while the one that approves
#: everything on `yolo` is consulted tenth, behind them. So a `yolo` turn still stops to ask
#: before a Bash command the parser rates dangerous *or cannot parse at all*, before a
#: sensitive file, before a path under `.git`, and -- in plan mode -- before the `ExitPlanMode`
#: the model is told to end a plan with. `manual` adds no policy of its own at all: it is the
#: absence of the other two, so what survives it is the list of tools approved by default --
#: `Read`, `Grep`, `Glob`, `WebSearch`, `FetchURL`, `Agent`, `Skill`, `AskUserQuestion` and
#: the plan and todo tools -- plus a `Write` or `Edit` inside a git worktree's own workspace.
#: Bash asks, every time.
#:
#: A fenced agent runs at `auto`, whatever its fence writes, because what it may do is the
#: fence's to hold and not a mode's: nothing is put to
#: approval, and a write the agent is not granted is either a tool it was never handed --
#: :data:`_WRITING_TOOLS` -- or a `Bash` command the fence refuses as it runs. Plan mode is
#: off for the same reason. It would refuse `Write` and `Edit` well enough, but it holds the
#: grant by a mode the model is told it is in, it gates its own `ExitPlanMode`, and it says
#: nothing about `Bash` -- Kimi's own plan-mode reminder tells the model "Use Bash only when
#: needed; Bash follows the normal permission mode and rules". Withholding the tools says the
#: same thing to the model by not giving it the tools, which is the stronger way to say it.
#:
#: The one thing `auto` costs is the question. It denies `AskUserQuestion` outright -- "Make a
#: reasonable decision and continue without asking the user" -- so a turn there does not stop
#: to ask a person, and `NOTIFICATION` does not fire. Nor does it ever raise an approval, so a
#: hook hung on `PERMISSION_REQUEST` would have nothing to refuse. So while either is hung --
#: a hook on the approvals, or somebody to answer the questions -- the session runs at `yolo`
#: instead: `AskUserQuestion` is approved by default there and its question is read off the
#: session's interactions, and what `yolo` still asks about -- the dangerous
#: command, the sensitive file, the path under `.git` -- reaches
#: :meth:`KimiCodeCLISession._approved`, which grants it unless the hook says no. Which is
#: still every request granted, the bargain asked of a harness that
#: cannot withhold what it asks about; the fence holds the grant either way.
#:
#: An agent hmz does not fence -- one driven by hand -- is told neither key, and the session
#: runs at whatever `kimi web` would have run it at on its own. Which is this file's own rule
#: about defaults: an install that configures nothing behaves as the bare CLI does. 0.42.0
#: reads `default_permission_mode` out of the install's config as it bootstraps a session and
#: leaves the mode at `manual` where there is none, so what an install that says nothing gets
#: is Always Ask, the same as the person who starts `kimi web` at a terminal and answers it
#: from the browser. Nobody is at that browser here, which is why every approval it raises is
#: read and answered by :meth:`KimiCodeCLISession._approved` rather than left to stall the
#: turn until the watchdog ends it.
#:
#: Above the install there may be an administrator. Since 2.9.0 Kimi Code reads a managed
#: policy -- `config.toml`, `config.d/*.toml`, `policy.toml`, `AGENTS.md`, `rules/*.md` and
#: `mcp.json` under `/Library/Application Support/Kimi/Code` on macOS, `/etc/kimi/code`
#: elsewhere, kept only where root owns them -- whose `allowed_modes` or pinned mode can forbid
#: either of these. Its daemon then refuses the profile (`Blocked by managed policy:
#: permission mode "auto" is not in allowed_modes`) rather than run the session at another
#: mode. So nothing is probed before a session is profiled; what the profile route answers is
#: read instead, by :func:`_unheld`, and a refusal of the mode ends the session before its
#: prompt goes in.
_NEVER_ASK = "auto"
_ASK_WHEN_NEEDED = "yolo"

#: The tools a Kimi agent changes a file with, by the names 0.42.0 registers them under, and
#: so the ones withheld from an agent whose fence writes nothing. `Write` writes a file whole and
#: `Edit` replaces a string in one; they are the two
#: plan mode vetoes as file writes, beside `TaskStop` and the two cron tools, which change no
#: file and so stay. `Bash` stays too: the fence refuses whatever it would write, and an agent
#: that may only read still needs a shell to read with.
#:
#: Withheld through `disabled_tools`, on the prompt body, the same lever as :data:`_WEB_TOOLS`
#: and for the same reasons: a disabled tool is not in the request the model is sent at all,
#: and one reached for anyway is answered by the executor's call guard, not raised as an
#: approval. The `tools` key of the session profile is not that lever, which is the thing to
#: say plainly because this file once said the opposite. `sessionAgentConfigSchema` does
#: declare `tools`, so a body carrying one is taken with a 200 -- and `applySessionAgentConfig`
#: then reads `model`, `thinking`, `permission_mode`, `plan_mode`, `swarm_mode`, `tower_mode`
#: and the two goal keys, and nothing else. The allow-list is accepted and dropped. Both
#: checked against 0.42.0, the first of them live.
_WRITING_TOOLS = ("Write", "Edit")

#: The two tools a Kimi agent reaches the web with, by the names 0.42.0 registers them under.
#: `WebSearch` is the search -- registered only where the install has a search provider, which
#: is why a daemon signed into nothing does not list it -- and `FetchURL` is the one that reads
#: a page it is given. Both are approved by default at every mode this driver sets, so neither
#: is a tool the mode above ever takes away.
#:
#: They are withheld through `disabled_tools`, which the prompt body takes and the profile body
#: does not: `promptSubmissionSchema` declares it, and the route hands it to
#: `AgentToolPolicyService.setSessionDisabledTools` before the prompt is enqueued. What that
#: sets is session state rather than a word to the model. Two things read it, and both are the
#: whole of what the model is given: `activeEntries` filters the tool list a request carries by
#: `isToolActive`, so a disabled tool is not in the request at all; and the executor's own
#: call guard answers `Tool "<name>" is disabled by the active tool policy` for one reached for
#: anyway. The policy is session-scoped rather than agent-scoped, so a swarm's subagents are
#: inside it too.
#:
#: Said in both directions, because Kimi's is a list rather than a switch. `setSessionDisabledTools`
#: replaces the whole list and the state it replaces is written to the session's own
#: `state.json`, so a session resumed or forked from one that had the web withheld comes back
#: with it still withheld -- and an agent that may search would then be an agent that does not.
#: The same list carries :data:`_WRITING_TOOLS`, so the same is true of an agent whose fence
#: wrote nothing, resumed by one whose fence writes. An empty list is what a session that was
#: never told carries, so saying it costs a turn nothing. An agent nobody fenced or asked
#: about says neither, the way it sends no permission mode.
#:
#: One thing it cannot do, which is true of every backend here: `Bash` can still `curl`. What
#: this takes away is the web the CLI hands its agent, which is what `web_search` is about.
_WEB_TOOLS = ("WebSearch", "FetchURL")

#: The kinds of skill a person may activate, as Kimi's `isUserActivatableSkillType` reads them:
#: an untyped skill, a prompt or inline one, and a flow. A `reference` is the model's to read,
#: and the server refuses it activated.
_ACTIVATED = (None, "prompt", "inline", "flow")

#: Kimi's own compaction, which has a route of its own.
_COMPACT = NativeCommand(
    "/", "compact", "compact the conversation, with optional instructions", "call"
)


#: What calls the daemon. It listens on this machine's loopback, where no proxy the environment
#: names has a part: one would be told every prompt, and the token that lets it in.
_DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class _AppServer:
    """A `kimi web` daemon of our own, and the calls one turn of a session is made of."""

    def __init__(
        self,
        argv: list[str],
        env: Mapping[str, str] | None = None,
        home: Home | None = None,
    ) -> None:
        """Starts the daemon and waits for it to say where it is listening.

        Args:
          argv: The command that starts it, already wrapped for wherever its work is to land.
          env: The whole environment to start it in, which is this process's own less what the
            agent's provider hushes and plus what it sets, or None to inherit this one. The
            daemon is the agent's, so its account is the agent's too.
          home: The virtual home it is started in, which is dropped once it is down; None for
            one started in the user's own.

        Raises:
          subprocess.CalledProcessError: If it stops without ever saying, which would leave a
            flow waiting on a server that is not there. Reported as a failed turn, because it
            is the turn that starts it that has nowhere to run.
        """
        self._argv = argv
        #: What each model a profile named is called here (:meth:`alias`), as first asked.
        self._aliases: dict[str, str] = {}
        #: The default thinking level Kimi resolved for each model alias on a fresh session.
        self._defaults: dict[str, str] = {}
        self._stopping = threading.Lock()
        self._stopped = False
        #: How many turns are running on it, and whether its agent has started another in its
        #: place: a retired daemon goes once the last turn on it is over.
        self._turns = 0
        self._retired = False
        #: The virtual home it was started in, dropped once it is down.
        self.home = home
        self._proc = popen(
            argv,
            # Its log is nobody's to read; what is wanted from it is the one line below.
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            encoding="utf-8",
            errors="replace",
            env=dict(env) if env else None,
            start_new_session=os.name != "nt",
        )
        assert self._proc.stdout is not None  # noqa: S101
        # The last of what it said before it stopped, which is the only account there is of
        # why a daemon that never listened did not.
        said: collections.deque[str] = collections.deque(maxlen=_TOLD)
        for line in self._proc.stdout:
            if (listening := _LISTENING.match(line.strip())) is not None:
                self._base = f"{listening[1]}/api/v1"
                self._token = listening[2]
                break
            if line.strip():
                said.append(line.rstrip())
        else:
            why = f"{argv[0]} stopped without listening"
            raise Failed(
                self._proc.wait(), argv, "", "\n".join((why, *said)) if said else why
            )
        # A pipe nobody drains stops the daemon writing to it, so the rest of the log is read
        # and dropped rather than left to fill.
        threading.Thread(
            target=collections.deque, args=(self._proc.stdout, 0), daemon=True
        ).start()
        try:
            self._speaks()
        except BaseException:
            self.stop()
            raise

    def _speaks(self) -> None:
        """Refuses a daemon older than the protocol this driver speaks, naming the fix.

        Raises:
          Unrecoverable: For a daemon that names no protocol, or another major of it. Not a
            turn to try again: the same `kimi` answers the same way until it is upgraded.
          subprocess.CalledProcessError: If it will not say at all.
        """
        try:
            meta = self.call("GET", "/meta")
        except Failed as refused:
            # A route it does not serve -- by status, or in its envelope -- is a daemon older
            # than the route: one the protocol names no version for. A daemon that could not
            # be reached is something else, and is said as itself.
            if refused.returncode != _ABSENT and not str(refused.stderr).startswith(
                "/meta: "
            ):
                raise
            meta = None
        except ValueError:  # answered with something that is not JSON: a page, say
            meta = None
        said = (
            cast("dict[str, Any]", meta).get("kimi_agent_protocol_version")
            if isinstance(meta, dict)
            else None
        )
        if isinstance(said, str) and said.split(".")[0] == _PROTOCOL:
            return
        version = (
            cast("dict[str, Any]", meta).get("server_version")
            if isinstance(meta, dict)
            else None
        )
        raise Unrecoverable(
            1,
            self._argv,
            "",
            f"kimi: Kimi Code {version or '(an unknown version)'} speaks "
            f"{f'agent protocol {said}' if said else 'no agent protocol'}; this driver "
            f"needs protocol {_PROTOCOL}.x, which is Kimi Code 2.7.0 or later: {_UPGRADE}",
        )

    def call(
        self, method: str, path: str, body: Any = None, seconds: float = _CALL_SECONDS
    ) -> Any:
        """Makes one call to the daemon.

        Args:
          method: The HTTP method to make it with.
          path: The path under the daemon's API root.
          body: What to send as JSON, or None to send nothing.
          seconds: How long it is given.

        Returns:
          What the daemon answered with, unwrapped from its envelope.

        Raises:
          subprocess.CalledProcessError: If it refuses the call or cannot be reached, which is
            a failed turn however it failed -- reported the way every other backend reports one,
            so that a flow catches turns rather than transports.
        """
        # The address is the one this process just watched its own server announce, so the
        # scheme is http and the host is loopback whatever the audit rule fears.
        request = urllib.request.Request(  # noqa: S310
            self._base + path,
            data=None if body is None else json.dumps(body).encode(),
            method=method,
            headers={
                "Authorization": f"Bearer {self._token}",
                "Content-Type": "application/json",
            },
        )
        try:
            with _DIRECT.open(request, timeout=seconds) as response:
                said: dict[str, Any] = json.load(response)
        except urllib.error.HTTPError as refused:
            raise Failed(
                refused.code, self._argv, "", refused.read().decode(errors="replace")
            ) from refused
        except OSError as unreachable:  # a daemon that died, or a call that timed out
            raise Failed(1, self._argv, "", str(unreachable)) from unreachable
        # A refusal arrives inside a 200: a word steered into a turn that has already ended
        # comes back as `{"code": 40402, "msg": ...}` with the status still OK. Read as an
        # answer, that is a word which never landed reading as one that did.
        if said.get("code"):
            raise Failed(
                1, self._argv, "", f"{path}: {said.get('msg') or said['code']}"
            )
        return said.get("data")

    def alias(self, model: str) -> str:
        """The name this daemon takes a model under, for one named as its endpoint names it.

        A profile names a model by its alias in the daemon's configuration, and a model it
        has no alias for is refused (`Model "..." is not configured in config.toml`). An
        account made of `KIMI_MODEL_*` is one provider built in memory, whose one model's
        alias is `__kimi_env_model__` whatever it runs -- while the model a flow names is the
        one the endpoint serves, which `GET /models` lists as that alias's `display_name`. So
        a name that is no alias but is the display name of exactly one is that alias; any
        other is said as it was, for the daemon to refuse in its own words.

        Args:
          model: The model as the agent's config names it.

        Returns:
          Its alias, where it has one under another name.
        """
        if model in self._aliases:
            return self._aliases[model]
        named = model
        with contextlib.suppress(Failed, ValueError):
            said = self.call("GET", "/models")
            items = (
                cast("dict[str, Any]", said).get("items")
                if isinstance(said, dict)
                else None
            )
            listed = [
                cast("dict[str, Any]", one)
                for one in cast("list[Any]", items or [])
                if isinstance(one, dict)
            ]
            if not any(one.get("model") == model for one in listed):
                shown = [one for one in listed if one.get("display_name") == model]
                if len(shown) == 1 and isinstance(alias := shown[0].get("model"), str):
                    named = alias
            self._aliases[model] = named
        return named

    def default_thinking(self, model: str, workspace: str) -> str:
        """Ask a fresh session on `model` what thinking level Kimi resolves for it."""
        if model in self._defaults:
            return self._defaults[model]
        created = self.call(
            "POST",
            "/sessions",
            {"workspace_root": workspace, "agent_config": {"model": model}},
        )
        probe = (
            str(cast("dict[str, Any]", created).get("id") or "")
            if isinstance(created, dict)
            else ""
        )
        if not probe:
            raise Unrecoverable(
                1, self._argv, "", f"Kimi did not open a session for {model}"
            )
        try:
            held = self.call(
                "POST",
                f"/sessions/{probe}/profile",
                {"agent_config": {"model": model}},
            )
        finally:
            with contextlib.suppress(Failed, ValueError):
                self.call("POST", f"/sessions/{probe}:delete", {})
        level = _thinking_of(held)
        if not level:
            raise Unrecoverable(
                1,
                self._argv,
                "",
                f"Kimi did not report a default thinking level for {model}",
            )
        self._defaults[model] = level
        return level

    def hold(self) -> bool:
        """Says a turn is running on it, so that it is not retired out from under the turn.

        Returns:
          Whether it was held: False for one already retired or down, which a turn is not to
          start on.
        """
        with self._stopping:
            if self._stopped or self._retired:
                return False
            self._turns += 1
            return True

    def release(self) -> None:
        """Says a turn :meth:`hold` was said for is over, and takes a retired daemon down."""
        with self._stopping:
            self._turns -= 1
            idle = self._retired and not self._turns
        if idle:
            self._down()

    def retire(self) -> None:
        """Says another daemon has taken its place, so it goes once no turn is running on it."""
        with self._stopping:
            self._retired = True
            idle = not self._turns
        if idle:
            self._down()

    def _down(self) -> None:
        """Takes it down on a thread of its own, so that whoever let go of it is not kept."""
        threading.Thread(target=self.stop, name="kimi-retired", daemon=True).start()

    def stop(self) -> None:
        """Takes the daemon and its children down, leaving its sessions on disk."""
        with self._stopping:
            if self._stopped:
                return
            self._stopped = True
            if os.name == "nt":
                if self._proc.poll() is None:
                    self._proc.terminate()
                    try:
                        self._proc.wait(timeout=_STOP_SECONDS)
                    except subprocess.TimeoutExpired:
                        self._proc.kill()
                self._proc.wait()
                if self.home is not None:
                    self.home.drop()
                return

            # Provider wrappers and Kimi share this dedicated group. Taking down the group
            # prevents a stopped flow from leaving either wrapper or daemon behind. And the
            # rest of the tree after it: Kimi starts each command a tool runs in a session of
            # its own, which the group does not reach, so a command a turn was in when its
            # daemon went would otherwise run on to its end with nothing waiting for it.
            import psutil

            kin: list[psutil.Process] = []
            if self._proc.poll() is None:
                # Only while it is ours: the pid of one already gone and reaped is anybody's.
                with contextlib.suppress(psutil.Error):
                    kin = psutil.Process(self._proc.pid).children(recursive=True)
            with contextlib.suppress(ProcessLookupError):
                signalled(self._proc, signal.SIGTERM)
            with contextlib.suppress(subprocess.TimeoutExpired):
                self._proc.wait(timeout=_STOP_SECONDS)
            with contextlib.suppress(ProcessLookupError):
                signalled(self._proc, signal.SIGKILL)
            self._proc.wait()
            for one in kin:
                with contextlib.suppress(psutil.Error):
                    one.kill()
            if self.home is not None:
                self.home.drop()


@dataclass(frozen=True, kw_only=True)
class KimiCodeCLIAgentConfig(AgentConfig):
    """What Kimi Code is configured with: a model, an effort saying width too, and a daemon.

    The daemon fields are here because of a rule this repository holds every backend to: the
    default of an option is the harness's own default, so that an install which sets nothing
    behaves as the bare CLI does, and anything Humanize puts on top is a field somebody can
    take back off. Three of the four below break that rule on purpose, and say which way.
    ``kimi web`` is written for a person who runs one of them at a terminal and wants a
    browser; this driver runs one per agent, unattended, and reads its first line. Left at the
    CLI's own defaults, two agents would collide on port 58627, eight would open eight browser
    windows, and none of them would print an address a machine can read. So the defaults here
    are the unattended ones, the departure is named in each attribute, and a flow that wants
    the CLI's behaviour back can have it -- except at ``silent``, which is the one setting that
    would leave the daemon unreachable rather than merely different.

    Attributes:
      effort: How hard to think, in Kimi's own wording, optionally prefixed `swarm` to run
        every turn as a fleet of subagents rather than as one agent -- `max` and `swarmmax` are
        the same thinking at either width.
      port: What to bind the daemon to. 0, not the CLI's 58627, and this is the one departure
        that is not a preference: one daemon per agent means a flow with two Kimi agents
        starts two, and a fixed port makes the second one fail to bind. 0 asks the system for
        a free one and the ready line says which it got. Setting it -- for a flow that means
        to reach the same daemon from outside, say -- is taking on both of the ways that can
        go wrong: that nothing else on the machine wants that port, and that this agent never
        starts a second daemon. It starts one whenever its account changes, and lets go of the
        old one rather than stopping it, so an agent that falls back on a fixed port tries to
        bind a port its own predecessor is still holding and fails the turn that asked.
      open_browser: Whether to open the web UI as the daemon comes up. False, where the CLI
        opens one, because a flow running unattended has no browser to open and a run on a
        headless machine would be asking `xdg-open` to do something about it. True is for
        watching a flow work: the UI is a real client of the same session the turns go to.
      log_level: How loudly the daemon logs, out of :data:`READABLE`. `error`, where the CLI
        logs nothing, and this is the departure that is load-bearing rather than merely
        sensible: at `silent` -- which is what omitting the flag means -- `kimi web` draws its
        ready output as a banner instead of printing the one line :data:`_LISTENING` reads, and
        a daemon whose address cannot be read is a daemon no turn can be submitted to. `error`
        is the quietest level that still prints the line, so it buys the address at the least
        noise. Raise it to watch the daemon; `silent` is refused.
      web_title: What the web UI calls itself in a browser tab, or None for the CLI's own
        `<workspace dir> | Kimi Code`. Worth having only because there is one daemon per agent:
        opened side by side, eight agents on one project are eight identical tabs, and the
        agent's name in the title is what tells them apart.
      asks: Whether a fenced agent runs at Kimi's `yolo` rather than its `auto`, so that what
        `yolo` still asks about -- the dangerous command, the sensitive file, the path under
        `.git` -- is put to a hook hung on `PERMISSION_REQUEST` and granted unless it says no,
        and so that `AskUserQuestion`, which `auto` denies outright, reaches whoever answers
        the agent's questions. None, the default, is on while such a hook is hung or something
        is set to answer (`agent.ask`); a flow says which, since it hangs a hook of its own on
        every agent it drives and answers through it only while the flow's own is hung.
        Nothing for an agent nobody fenced, which is told no mode at all.
    """

    port: int = 0
    open_browser: bool = False
    log_level: str = "error"
    web_title: str | None = None
    asks: bool | None = None

    def __post_init__(self) -> None:
        """Checks the daemon settings, where a flow can still be told which one it got wrong.

        Raises:
          ValueError: If the port is not one, if the log level is not one Kimi takes, or if it
            is `silent` -- which the daemon accepts and this driver cannot read back.
        """
        super().__post_init__()
        if not 0 <= self.port <= _PORT_MAX:
            raise ValueError(f"port must be between 0 and {_PORT_MAX}, not {self.port}")
        if self.log_level == _BANNERED:
            raise ValueError(
                f"log_level {_BANNERED!r} makes `kimi web` draw its ready banner instead of "
                "printing the line this driver reads its address from"
            )
        if self.log_level not in READABLE:
            raise ValueError(
                f"log_level must be one of {', '.join(READABLE)}, "
                f"not {self.log_level!r}"
            )
        if self.web_title is not None and not self.web_title.strip():
            raise ValueError("web_title must say something, or be None for Kimi's own")


class KimiCodeCLISession(SessionBase):
    """A Kimi Code conversation, held by the app server and named by it as it opens.

    The id is the server's, handed out before the turn rather than read back out of a resume
    hint, so a second agent working alongside cannot be resumed by mistake.
    """

    _agent: KimiCodeCLIAgent  # every turn is submitted to the server this agent holds

    #: A prompt sent to a session the daemon is already working is queued behind as a turn of
    #: its own; steering moves it into the turn that is running, which is what makes it a word
    #: put in rather than one waiting.
    steers: ClassVar[bool] = True

    #: The flow's own callbacks reach it as an MCP server in the `mcp.json` of the virtual home
    #: its daemon is started in (:func:`_served`), and the daemon is started again whenever
    #: what is offered changes, since Kimi reads that file as a session opens and not again.
    takes_tools: ClassVar[bool] = True

    #: `kimi fork --cwd` cuts the child where it is told to work, out of the account's own
    #: store rather than one kept beside the directory the parent is in.
    forks_elsewhere: ClassVar[bool] = True

    #: The daemon holds every conversation of the agent, and nothing reaches into one of its
    #: turns to stop it.
    cuts_transport: ClassVar[bool] = True

    def __init__(
        self, agent: AgentBase, cwd: str | os.PathLike[str] | None = None
    ) -> None:
        """Initializes a session running nothing yet.

        Args:
          agent: The agent whose config every turn of this session runs at.
          cwd: The directory this conversation works in, as for `SessionBase`.
        """
        super().__init__(agent, cwd)
        #: The turn under way, which is what a word put in is steered into.
        self._running = _Running()
        #: Whether the turn is a compaction, which no word is steered into.
        self._compacting = False
        #: What this session has cost so far, by kind: a running total for the whole
        #: conversation, so what one turn cost is the rise across it.
        self._counted: Counter[str] = Counter()
        #: What each step of every agent of the session said it cost, as the event socket
        #: published them (:class:`_Updates`), by agent, turn and step.
        self._stepped: dict[tuple[str, str, int], Counter[str]] = {}
        #: What each of the main agent's turns said it cost, as the turns route reads them
        #: back, by turn: the same spending as the main agent's steps, read off REST, so a
        #: socket that never connected still leaves the turn counted.
        self._turned: dict[str, Counter[str]] = {}
        #: What the daemon was last told this session runs at, so a turn at the same
        #: settings does not tell it again -- and which daemon was told it. Both, because a
        #: profile is state that daemon holds rather than a fact about the session: an agent
        #: that fell back, or whose daemon the watchdog put down, is served by one that was
        #: never told, and a cache that outlived the thing it describes would leave that
        #: turn running at the CLI's own settings instead of at this agent's.
        self._profile: dict[str, Any] = {}
        self._profiled: _AppServer | None = None
        #: Every interaction this session has already answered. The daemon goes on listing
        #: one as pending until it has acted on the answer, and a second answer is refused
        #: (`40902 interaction already ended`) -- so it is remembered here, which also keeps
        #: `PERMISSION_REQUEST` at one firing per tool call rather than one per poll.
        self._answered: set[str] = set()
        #: The skills the server last listed for this conversation, by name, as native
        #: entries: kept for when the daemon is down, and what a native turn is read against.
        self._activatable: dict[str, NativeCommand] = {}

    def natives(self) -> list[NativeCommand]:
        """`/compact`, and every skill the server lists that a person may activate.

        Asked of the server holding the conversation each time, since a skill installed
        mid-chat is one Kimi offers at once; what it listed last stands while it will not say,
        or while no daemon is up to ask. Nothing before there is a conversation: there is
        nothing to list skills for, and a `/` line then is text.

        Returns:
          The catalog, as far as the server has said it.
        """
        session, server = self._id, self._agent._server
        if session is None:
            return []
        if server is not None:
            # A daemon that will not say, or says something this cannot read, leaves the
            # catalog as it last stood rather than failing whoever asked for it.
            with contextlib.suppress(subprocess.CalledProcessError, ValueError):
                said = server.call("GET", f"/sessions/{session}/skills")
                listed = (
                    cast("dict[str, Any]", said).get("skills")
                    if isinstance(said, dict)
                    else None
                )
                if not isinstance(listed, list):
                    return [_COMPACT, *self._activatable.values()]
                skills: dict[str, NativeCommand] = {}
                for one in cast("list[Any]", listed):
                    if not isinstance(one, dict):
                        continue
                    told = cast("dict[str, Any]", one)
                    name = str(told.get("name") or "")
                    # `/compact` is Kimi's compaction, whatever a skill is called.
                    if (
                        name not in ("", _COMPACT.name)
                        and told.get("type") in _ACTIVATED
                    ):
                        about = str(told.get("description") or "")
                        skills[name] = NativeCommand("/", name, about, "call")
                self._activatable = skills
        return [_COMPACT, *self._activatable.values()]

    def interject(self, text: str) -> None:
        """Puts a word into the turn already running, rather than into the next one.

        A prompt sent to a session that is working is queued, and would be answered as a turn
        of its own once this one ended. Steering moves it into the turn that is running, which
        is what makes it a word put in rather than a turn queued behind.

        Args:
          text: What to say to the agent.

        Raises:
          NotOpenError: If the server is running no turn to steer it into, or none yet:
            nothing of the word is sent.
          RuntimeError: If the conversation is being compacted, which takes none.
          subprocess.CalledProcessError: If the daemon refuses either call.
        """
        if self._compacting:
            raise RuntimeError("kimi takes no word while it compacts the conversation")
        running = self._running
        if running.session is None:
            raise NotOpenError("no turn is running to be talked to")
        # Named by its own words: Kimi mints a fresh id for a steered prompt, so the id it
        # answers with is not the one it took, and the words are what both ends have.
        self.steering(text, ticket=text)
        # The turn's own daemon, never one started for this: a word for a turn whose daemon
        # has been put down is a word with no turn to go into.
        server = running.server or self._agent.server
        queued = server.call(
            "POST",
            f"/sessions/{running.session}/prompts",
            {"content": [{"type": "text", "text": text}], **running.config},
        )
        try:
            server.call(
                "POST",
                f"/sessions/{running.session}/prompts:steer",
                {"prompt_ids": [queued["prompt_id"]]},
            )
        except BaseException:
            self.unsteered(text)  # nothing is coming back for a word that never went in
            raise

    def _stream(
        self,
        prompt: str,
        *,
        schema: type[BaseModel] | None = None,  # noqa: ARG002
    ) -> Iterator[Event]:
        """Sends one turn, opening the session on the first call and resuming it after.

        The daemon answers a turn whole, but it writes the turn down as it goes: what the
        agent said is read back as it is written, which is what makes the turn watchable.

        A shape is not a setting of a turn here -- the daemon takes a prompt and nothing
        else about the answer -- so a turn asked for one has already been asked in the
        prompt, which is what :attr:`SessionBase.shapes` says of this backend.

        A native turn's `/compact` is the server's compaction, and a `/<skill>` the prompt
        with that skill activated -- the line as typed beside the activation, as Kimi's own
        prompt sends a skill typed into it; any other line, and any line before there is a
        conversation, is a prompt like any other.
        """
        name, _, rest = prompt.strip().partition(" ")
        rest = rest.strip()
        if self.native_turn and name.startswith("/") and self._id is not None:
            if name == f"/{_COMPACT.name}":
                self._compacting = True
                try:
                    yield from self._compact(self._id, rest)
                finally:
                    self._compacting = False
                return
            named = name.removeprefix("/")
            if named not in self._activatable:
                # A skill installed since the catalog was last read, or a daemon not up
                # yet in this process to have read it from.
                self._agent.server  # noqa: B018 -- started, for the catalog to be asked of
                self.natives()
            if named in self._activatable:
                activated = {"name": named} | ({"args": rest} if rest else {})
                yield from self._submit(prompt, goal=False, skills=[activated])
                return
        yield from self._submit(prompt, goal=False)

    def _compact(self, session: str, instruction: str) -> Iterator[Event]:
        """Compacts the conversation as Kimi's own `/compact` does, and waits for it to finish.

        The route starts the compaction and answers at once; the session's `activity` is
        `background` for as long as it runs, which is what the turn waits on. Over once it has
        been seen busy and then idle, or idle twice a poll apart: a compaction too quick to be
        seen running is one that has finished, and a session read once as idle before the
        server had marked it is not. The compaction is written down as a `system` turn of its
        own, whose one item says whether it worked.

        Args:
          session: The conversation, by the id the daemon gave it.
          instruction: What to keep, or "" for Kimi's own say.

        Yields:
          The `result` saying it is done, with what it cost.

        Raises:
          subprocess.CalledProcessError: If the daemon refuses -- one compaction already
            running is refused -- the compaction failed, or the turn is cut off while it waits.
        """
        with self._lock:
            server = self._agent.server
            self._runs_in(server._argv)  # as for a turn
            since = self._latest(server, session)
            server.call(
                "POST",
                f"/sessions/{session}:compact",
                {"instruction": instruction} if instruction else {},
            )
            seen, idle = False, 0
            while idle < (1 if seen else 2):
                if self._cut:
                    raise Failed(1, server._argv, "", f"cut off: {self._cut}")
                if _activity(server.call("GET", f"/sessions/{session}")) != "idle":
                    seen, idle = True, 0
                else:
                    idle += 1
                if idle < (1 if seen else 2):
                    time.sleep(_POLL_SECONDS)
            turns: list[dict[str, Any]] = []
            with contextlib.suppress(subprocess.CalledProcessError):
                turns = self._turns_after(server, session, since)
            for turn in turns:
                for item in _items(turn):
                    if (
                        item.get("kind") == "compaction"
                        and item.get("outcome") == "failed"
                    ):
                        raise Failed(1, server._argv, "", _erred(item.get("error")))
            costing = self._counting(turns)
            spent = (
                {self._agent.config.model: int(costing.total)}
                if costing.total > 0
                else {}
            )
            yield Event(kind="result", text="compacted", tokens=spent, spent=costing)

    def _latest(self, server: _AppServer, session: str) -> int:
        """The ordinal of the main agent's newest turn, or -1 for a session with none yet.

        Read before a prompt goes in, so that what is read back afterwards is the turns after
        it: the prompt's own, and whatever the daemon went on to run of it -- a goal's next
        turn, or the one a steered word opened.
        """
        said = server.call(
            "GET", f"/sessions/{session}/agents/{_MAIN}/turns?page_size=1"
        )
        turns = _turns(said)
        return max((_ordinal(one) for one in turns), default=-1)

    def _turns_after(
        self, server: _AppServer, session: str, after: int
    ) -> list[dict[str, Any]]:
        """The main agent's turns after the one numbered `after`, oldest first.

        Args:
          server: The daemon holding the session.
          session: The session, by the id the daemon gave it.
          after: The ordinal of the last turn not wanted, or -1 for every one.

        Returns:
          Each turn as the daemon reads it back -- items, usage, outcome -- with whatever is
          still being written flushed into it, which is what makes a turn watchable.
        """
        route = f"/sessions/{session}/agents/{_MAIN}/turns?page_size={_PAGE}"
        held = {_ordinal(one): one for one in _turns(server.call("GET", route))}
        # Paged back while the oldest read is still after the first one wanted, and only
        # while a page goes further back: a page that does not is the end of what there is.
        while held and (lowest := min(held)) > max(after + 1, 0):
            older = _turns(server.call("GET", f"{route}&before_ordinal={lowest}"))
            held |= {_ordinal(one): one for one in older if _ordinal(one) < lowest}
            if min(held) >= lowest:
                break
        return [held[one] for one in sorted(held) if one > after]

    def _interact(self, session: str) -> None:
        """Answers whatever the session has stopped on: an approval, or a question.

        The daemon holds each as an interaction of the session until it is answered, and the
        turn waits on it, so a session that has stopped on one and is not answered never moves
        again. Every agent's, not only the main one's: a subagent's approval stops the turn
        that delegated to it as surely.

        Args:
          session: The session the turn is running in.

        Raises:
          subprocess.CalledProcessError: If the daemon will not say what is pending, or will
            not take an answer.
        """
        server = self._running.server or self._agent.server
        held = server.call("GET", f"/sessions/{session}/interactions")
        items = (
            cast("dict[str, Any]", held).get("items")
            if isinstance(held, dict)
            else None
        )
        for raw in cast("list[Any]", items or []):
            if not isinstance(raw, dict):
                continue
            pending = cast("dict[str, Any]", raw)
            named = str(pending.get("interaction_id") or "")
            if not named or named in self._answered:
                continue  # not one, or answered already: the daemon takes one answer
            if pending.get("status", "pending") != "pending":
                continue  # ended already, where a build lists those too
            request = pending.get("request")
            asked = cast("dict[str, Any]", request) if isinstance(request, dict) else {}
            if pending.get("kind") == "approval":
                answer = {"kind": "approval", **self._approved(asked)}
            elif pending.get("kind") == "question":
                answer = {"kind": "question", "answers": self._asked(asked)}
            else:
                continue  # a kind this driver has no answer for, left to the watchdog
            server.call("POST", f"/sessions/{session}/interactions/{named}", answer)
            # Only once it is taken: one the daemon did not take is asked again next round.
            self._answered.add(named)

    def _approved(self, request: Mapping[str, Any]) -> dict[str, str]:
        """What to answer a tool the turn has stopped to have approved, and lets a hook refuse.

        Every mode but `auto` raises them: `yolo`, which a fenced agent runs at while a hook
        is hung, for what it still asks about, and `manual`, which an agent nobody fenced
        bootstraps at, for nearly everything.

        Answered yes for a fenced agent, because nobody is at a prompt and a mode is not what
        holds its grant: the fence is, and a write it does not grant is refused there whatever
        was approved here. A harness that cannot withhold what it asks about runs with every
        request granted. Answered no for an agent nobody fenced: it was told nothing, so
        nothing said what it may do, and nothing is not a yes -- `manual` is what it
        bootstraps at, and granting there would be Humanize handing out, one call at a time,
        what nobody granted. Except for a tool of the flow's own (:meth:`_flows_own`):
        offering it is the flow saying the agent may reach for it, so it is granted there too.

        Put to `PERMISSION_REQUEST` first, because this is the moment the backend actually
        waits on and so the one place a hook here can stop an agent doing something -- which
        is why the session runs at `yolo` rather than `auto` while one is hung. A refusal is
        `rejected` with the hook's reason, which the daemon hands the model as a line saying
        the tool was not run: the turn goes on, having been refused, rather than ending or
        hanging. A hook can refuse what would have been granted and never more: a
        :class:`~hmz.coganchor.agents.hooks.Verdict` refuses or says nothing.

        Args:
          request: The approval's `request`: the tool, the one line the CLI would have shown
            a person (`action`), and the call itself (`tool_input_display`).

        Returns:
          The decision, and the reason for a refusal.
        """
        tool = str(request.get("tool_name") or "")
        asking = self._fire(
            Moment.PERMISSION_REQUEST,
            tool=tool,
            about=str(request.get("action") or ""),
            called=dict(request),
        )
        allowed, refused = _ANSWERS
        if asking.refused:
            return {
                "decision": refused,
                "feedback": asking.because or "refused by a hook",
            }
        if self._agent.config.fence is not None or tool in self._flows_own():
            return {"decision": allowed}
        return {"decision": refused, "feedback": "nothing said what this agent may do"}

    def _flows_own(self) -> frozenset[str]:
        """The flow's own tools, by the names Kimi Code asks to have them approved under.

        Granted whoever fenced the agent: the flow offered them, so the flow said the agent
        may reach for them, and a call of one is the flow's own function running in its own
        process. Asked about at `manual`, the mode an agent nobody fenced bootstraps at.
        """
        toolbox = self._agent.toolbox
        names = toolbox.names()
        if not names:
            return frozenset()
        return frozenset(
            f"{_MCP_PREFIX}{server}__{name}"
            for server in _entries(toolbox.config())
            for name in names
        )

    def _asked(self, request: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
        """What to answer a question the turn has stopped to ask.

        An answer is matched to one of the options where it names one, since a question that
        offered them need not take anything else; a question nobody is there to answer is
        skipped, which the tool reads as an answer and carries on from.

        Args:
          request: The question's `request`, holding up to four questions, each with its id,
            its words and its options.

        Returns:
          The answers, by the id of the question each answers.
        """
        answers: dict[str, dict[str, Any]] = {}
        for asked in cast("list[Any]", request.get("questions") or []):
            if not isinstance(asked, dict):
                continue
            question = cast("dict[str, Any]", asked)
            offers = [
                cast("dict[str, Any]", option)
                for option in cast("list[Any]", question.get("options") or [])
                if isinstance(option, dict)
            ]
            options = {
                str(option.get("label", "")).lower(): option.get("id")
                for option in offers
            }
            said = self._agent.asked(
                Question(
                    text=str(question.get("question") or question.get("header") or ""),
                    options=tuple(
                        str(option["label"]) for option in offers if option.get("label")
                    ),
                )
            )
            if said is None:
                answers[str(question["id"])] = {"kind": "skipped"}
            elif (chosen := options.get(said.strip().lower())) is not None:
                answers[str(question["id"])] = {"kind": "single", "option_id": chosen}
            else:
                answers[str(question["id"])] = {"kind": "other", "text": said}
        return answers

    def _cuts(self) -> None:
        """Aborts the prompt the turn is running, which is what stops a command it is in.

        Before the daemon is put down, which is what cutting a turn here goes on to do:
        Kimi starts a tool's command in a session of its own, and aborting the prompt is how
        it is told to take that down -- the daemon going takes down only its own group.
        """
        running = self._running
        if running.server is None or running.session is None or not running.prompt:
            return
        with contextlib.suppress(subprocess.CalledProcessError, ValueError):
            running.server.call(
                "POST",
                f"/sessions/{running.session}/prompts/{running.prompt}:abort",
                seconds=_STOP_SECONDS,
            )

    def _lets_go(self) -> None:
        """Takes down the daemon, which is what a wedged turn here is waiting on.

        The agent's rather than this session's: one daemon serves every conversation with it,
        so there is nothing of this one's own to put down, and every other turn on this agent
        goes with it. The sessions survive: the next turn starts another daemon and resumes
        this one by the id it already has.
        """
        self._agent._down()

    def _counting(self, turns: Iterable[Mapping[str, Any]]) -> Usage:
        """What this session has spent since the last time it was asked.

        Two reckonings of the same conversation, and the larger of the two kind by kind: what
        the main agent's turns say they cost, as the turns route reads them back, and what
        every agent's steps said they cost on the event socket. The second is the only one
        that holds a swarm member's or a subagent's requests; the first is the one a socket
        that dropped leaves whole. Larger is also what keeps the reading rising, which is
        what a rise across it can be read from at all.

        Args:
          turns: Turns of the main agent just read back, whose usage is taken in.

        Returns:
          The rise since the last reading, by kind, which is nothing at all where it has not
          moved. Told to the meters as it is read, which is what a rate taken while the turn
          is still running is made of.
        """
        for turn in turns:
            if (spent := _spent(turn)) and (ident := turn.get("turn_id")):
                self._turned[str(ident)] = spent
        turned = sum(self._turned.values(), Counter[str]())
        stepped = sum(self._stepped.values(), Counter[str]())
        counted = Counter(
            {
                kind: tokens
                for kind in _STEPPED
                if (tokens := max(turned[kind], stepped[kind])) > 0
            }
        )
        risen = Usage(
            {
                kind: tokens
                for kind in set(counted) | set(self._counted)
                if (tokens := counted[kind] - self._counted[kind]) > 0
            }
        )
        self._counted = counted
        self._spends(risen)
        return risen

    def _pursue(self, objective: str) -> Iterator[Event]:
        """Set the session goal and submit its objective as the first prompt."""
        return self._submit(objective, goal=True)

    def _fork(self, whence: str) -> str:
        """Cuts a second conversation from one the daemon is holding, as `kimi fork` does.

        The CLI's own command rather than the daemon's route for it: `POST /sessions/<id>
        ::fork` is dispatched to a manager that knows none of the workspaces the sessions are
        actually in, and refuses every one of them as a session that does not exist. The
        command is the same engine doing the same thing from the outside, and it says which
        session it made on the one line it prints -- which is the whole of what is read back.

        Run as this agent's account and in this conversation's directory, so that a fork is
        cut where the conversation is and out of the store that account writes.

        Args:
          whence: The conversation to cut from, by the id the daemon gave it.

        Returns:
          The new session's id, which is this session's from here on.

        Raises:
          subprocess.CalledProcessError: If the fork will not run, will not answer, or runs
            and names no session -- which leaves this session unopened, so the next turn
            tries again.
        """
        argv = self._agent.spawned(
            ["kimi", "fork", whence, "--yes", "--cwd", self._workspace()], self.cwd
        )
        try:
            ran = run(
                argv,
                capture_output=True,
                text=True,
                check=False,
                env=self._environ(),
                # The same ceiling every call to this backend is under: a fork is one read
                # and one write of a conversation, and a flow waiting forever on one is a
                # flow that has stopped.
                timeout=_CALL_SECONDS,
            )
        except subprocess.TimeoutExpired as slow:
            out = slow.stdout or ""
            if found := _FORKED.search(
                out.decode(errors="replace") if isinstance(out, bytes) else out
            ):
                # Named before it ran out of time: a session the daemon holds and logs,
                # which is the run's whether or not the fork then finished.
                self._tells(found.group(1))
            raise Failed(
                1, argv, "", f"kimi fork took longer than {_CALL_SECONDS:.0f}s"
            ) from slow
        found = _FORKED.search(ran.stdout)
        if ran.returncode != 0 or found is None:
            if found is not None:
                # Named before it failed: the run's all the same, as one that works is.
                self._tells(found.group(1))
            raise Failed(
                ran.returncode or 1,
                argv,
                ran.stdout,
                ran.stderr.strip() or "kimi fork named no session",
            )
        return found.group(1)

    def _told(self) -> tuple[dict[str, Any], dict[str, Any]]:
        """What one turn of this session is run at, in the two halves the daemon takes it in.

        Two halves rather than one body because the two routes a turn is made of do not take
        the same keys. The session profile reads the model, the thinking level, the
        permission mode and the width; the prompt body reads `disabled_tools`. The prompt
        body still takes the first four too, but 2.9.1 marks every one of them deprecated in
        favour of the profile, so they are said there alone.

        Returns:
          The settings the profile takes, and beside them the ones only the prompt body has
          anywhere to put.
        """
        config = self._agent.config
        fence = config.fence
        effort = self.effort
        level = effort.removeprefix(accounts.SWARM)
        turn: dict[str, Any] = {
            "model": config.model,
            # A new session binds the chosen model at its default. An existing one needs
            # an explicit level to clear an override, even when changing models.
            **({"thinking": level} if level and level != accounts.AUTO else {}),
            "swarm_mode": effort.startswith(accounts.SWARM),
        }
        if fence is not None:
            # Nothing put to approval and no plan mode, whatever the fence writes: see
            # :data:`_NEVER_ASK`. An agent nobody fenced sends neither key and is left wherever
            # this install's own `kimi web` leaves it.
            turn["permission_mode"] = _ASK_WHEN_NEEDED if self._asks() else _NEVER_ASK
            turn["plan_mode"] = False
        # And which tools are withheld, where anybody said: the writing ones where the fence
        # writes nothing, and the web where the agent may not search. An agent nobody fenced
        # or asked about sends neither the key nor an empty list: the session is then left
        # carrying whatever it already carried, which for one this driver opened is nothing.
        #
        # A fence that cuts the network takes the web away whatever was said about searching.
        # `FetchURL` is stopped by the proxy, but `WebSearch` is a search a Kimi install asks
        # its own service for, and that service is on the hosts the fence has to keep open for
        # the model. So a search from inside the fence would get out through the one door that
        # was left. Saying the tools are disabled closes that door.
        searching = config.web_search
        if fence is not None and not fence.online:
            searching = False
        if fence is None and searching is None:
            return turn, {}
        withheld = [
            *(_WRITING_TOOLS if fence is not None and not fence.writes else ()),
            *(_WEB_TOOLS if searching is False else ()),
        ]
        return turn, {"disabled_tools": withheld}

    def _asks(self) -> bool:
        """Whether a fenced session is to run at `yolo` rather than `auto`.

        Returns:
          What the config says, and where it says nothing, whether anybody is listening for
          what `yolo` raises and `auto` does not: a hook hung on `PERMISSION_REQUEST`, for the
          approvals, or something to put a question to, for the `AskUserQuestion` that `auto`
          denies outright.
        """
        said: bool | None = getattr(self._agent.config, "asks", None)
        if said is not None:
            return said
        return (
            self._agent.hooks.hooked(Moment.PERMISSION_REQUEST)
            or self._agent._answering().ask is not None
        )

    def _applied(
        self,
        server: _AppServer,
        profile: dict[str, Any],
        *,
        fresh: bool,
    ) -> dict[str, Any]:
        """Resolve automatic thinking only when a saved profile can carry another level."""
        if "thinking" in profile or fresh:
            return profile
        if (
            "thinking" not in self._profile
            and self._profile.get("model") == profile["model"]
            and server is self._profiled
        ):
            return profile
        return profile | {
            "thinking": server.default_thinking(
                str(profile["model"]), self._workspace()
            )
        }

    def _submit(
        self,
        prompt: str,
        *,
        goal: bool,
        skills: list[dict[str, str]] | None = None,
    ) -> Iterator[Event]:
        """Runs one turn, saying what the agent says as it says it.

        A goal-driven turn is many turns of the model, and it is over when the goal is no
        longer being pursued rather than when the first of them ends. The session is asked
        whether it is still working before its turns are read, so that nothing said between
        the two is missed.

        Args:
          prompt: The input prompt for this turn, which is the objective as well when it is
            a goal the session is being set.
          goal: Whether to set the prompt as the session's goal before sending it.
          skills: The skills to activate with the prompt, each by `name` and with the `args`
            it was typed with, as Kimi's own `/<skill>` activates one; None for none.

        Yields:
          What the agent said, in the order it said it, and the answer it ended on.

        Raises:
          subprocess.CalledProcessError: If the daemon refuses any of the calls a turn is made
            of, leaving the session unopened so that the next call retries the turn.
        """
        turn, web = self._told()
        updates: _Updates | None = None
        with self._lock:  # a conversation is a sequence: one turn at a time
            # A turn that failed is as over as one that landed: neither leaves
            # anything for a word to be steered into.
            holding: _AppServer | None = None
            try:
                server = self._agent.server
                # Held for the length of the turn, so that a daemon its agent replaces -- for
                # other tools, another account, another fence -- goes once the turn is over
                # rather than under it. One retired between being handed out and held is
                # already replaced, and the agent hands out the one that replaced it.
                while not server.hold():
                    server = self._agent.server
                holding = server
                # This turn runs on it: what holds the daemon holds the session.
                self._runs_in(server._argv)
                turn["model"] = server.alias(str(turn["model"]))
                fresh = self._id is None and self._forked_from is None
                # A session of its own per attempt while this one is unopened: an opening turn that
                # failed leaves the daemon holding a conversation nothing landed in, and resuming
                # that one would be resuming a turn that never happened.
                if (session := self._id) is None:
                    # A fork cuts its conversation from the one it came from rather than
                    # starting one; anything else starts one here, in the directory the
                    # conversation works in -- `workspace_root`, which is where a session
                    # created with nothing else runs (`metadata.cwd` is deprecated).
                    session = (
                        self._fork(self._forked_from)
                        if self._forked_from is not None
                        else server.call(
                            "POST",
                            "/sessions",
                            {
                                "workspace_root": self._workspace(),
                                "agent_config": {"model": turn["model"]},
                            },
                        )["id"]
                    )
                    # The run's from here, as the daemon names it: setting the session up,
                    # prompting it and pursuing a goal in it may each fail yet, and what the
                    # daemon holds and logs under this id is the run's whether or not they do.
                    self._tells(session)
                    # A session of its own is a session set nothing yet.
                    self._profile, self._profiled = {}, None
                # The settings are the session's rather than the turn's, which is the whole
                # reason there is a server here -- so a second turn at the same settings is
                # a session that already has them. Said again only when it would say
                # something different, because one daemon serves every session of its agent
                # and a call that changes nothing is a call the others wait behind. A goal
                # is the exception: it is something the runtime is set going on rather than
                # a setting it holds, and the same objective again is asking for it again.
                # Listened to before the goal is set, so that the frame saying it is being
                # pursued is not published before anybody is there to hear it.
                updates = _Updates(server._base, server._token, session, self._stepped)
                profile = turn | ({"goal_objective": prompt} if goal else {})
                if goal or profile != self._profile or server is not self._profiled:
                    route = f"/sessions/{session}/profile"
                    model = str(profile["model"])
                    if (
                        fresh
                        and "thinking" in profile
                        and model not in server._defaults
                    ):
                        probed = server.call(
                            "POST", route, {"agent_config": {"model": model}}
                        )
                        if level := _thinking_of(probed):
                            server._defaults[model] = level
                    applied = self._applied(server, profile, fresh=fresh)
                    # A rejected profile may already have changed the session's model.
                    self._profile, self._profiled = {}, None
                    try:
                        held = server.call("POST", route, {"agent_config": applied})
                    except Failed as refused:
                        # Only the route's own refusal, in its envelope: a status, or a
                        # daemon gone, is the transport and is tried again as one.
                        if str(refused.stderr).startswith(f"{route}: "):
                            _unheld(applied, refused.stderr, server._argv)
                        raise
                    _unheld(applied, held, server._argv)
                    if (
                        fresh
                        and "thinking" not in applied
                        and (level := _thinking_of(held))
                    ):
                        server._defaults[model] = level
                    self._profile, self._profiled = profile, server
                # The last turn before this one, so that what is read back is this prompt's
                # turns and whatever the daemon goes on to run of it.
                since = self._latest(server, session)
                # Said before the prompt goes in, so that a word put in has a session to be
                # steered into from the moment there is a turn to interrupt. The web is part
                # of what the turn is running at rather than part of what the session was set
                # to, so it is carried here: a word steered in is a prompt submitted to the
                # same route, and one that said nothing about the web would be the one body of
                # this session that did not.
                self._running = _Running(session=session, config=web, server=server)
                posted = server.call(
                    "POST",
                    f"/sessions/{session}/prompts",
                    {
                        "content": [{"type": "text", "text": prompt}],
                        **web,
                        **({"skills": skills} if skills else {}),
                    },
                )
                mine = str(posted.get("user_message_id") or "")
                self._running.prompt = str(posted.get("prompt_id") or "") or None
                yield from self._follow(
                    server, session, since, mine, updates, goal=goal
                )
            finally:
                if updates is not None:
                    updates.close()
                self._running = _Running()
                if holding is not None:
                    holding.release()

    def _follow(
        self,
        server: _AppServer,
        session: str,
        since: int,
        mine: str,
        updates: _Updates,
        *,
        goal: bool,
    ) -> Iterator[Event]:
        """Reads a turn back as it runs, answering what it stops on, until it is over.

        Args:
          server: The daemon running it.
          session: The session, by the id the daemon gave it.
          since: The ordinal of the last turn before it.
          mine: The id of the prompt's own message, which is not shown back.
          updates: The event socket that wakes this up.
          goal: Whether it is a goal being pursued, which goes on through the quiet between
            its turns.

        Yields:
          What the agent said, and the answer it ended on.
        """
        answer = ""
        shown: set[str] = set()  # the items already passed on, by id
        settled = False
        refused = 0.0  # since when the daemon has not answered about its interactions
        # Whether anything at all has been seen of this turn: the session working, or the
        # prompt written down in a turn. Until one of them a session that is not working is a
        # session that has not started -- the daemon takes a prompt before it runs it, and
        # holds one behind a compaction -- and a turn read back there would answer with what
        # had not been said. A daemon that says neither for a whole recovery window has said
        # all it is going to.
        stirred = False
        # A daemon that named no message for the prompt has nothing to look for.
        landed = not mine
        opened = time.monotonic()
        costing = Usage()  # what this turn has come to, added up as it goes
        counted_at = 0.0  # when what it has come to was last read

        # Under a clock. Nothing here blocks forever on its own -- every call the daemon takes
        # is bounded -- but a session that answers `turn` and never says another word is a
        # turn that polls until somebody stops it, which is the same hang read off a
        # different pipe. So the clock is patted by what the agent says rather than by the
        # daemon answering, and looks at the daemon's own process before believing anything
        # is wrong.
        def _cancel_bg() -> None:
            with contextlib.suppress(subprocess.CalledProcessError, OSError):
                server.call("POST", f"/sessions/{session}:cancel", {})

        bg_wait = BackgroundWait(
            self,
            limit=BACKGROUND_WAIT,
            cleanup=BACKGROUND_CLEANUP,
            on_due=_cancel_bg,
        )
        try:
            with Watchdog(self, riding=lambda: server._proc) as watch:
                while True:
                    if self._cut:
                        # Ended here rather than on the next call to a daemon that has been put
                        # down, which is a call that fails -- or, for one that asks the agent for
                        # its daemon, one that starts another.
                        raise Failed(1, server._argv, "", f"cut off: {self._cut}")
                    if bg_wait.overdue:
                        raise Unrecoverable(
                            1,
                            server._argv,
                            answer,
                            bg_wait.timeout_message(
                                "kimi", "background work still active"
                            ),
                        )
                    # Whether it is still working, which is the reading a turn ends on -- and
                    # whether it has stopped to ask, which is read off the same answer.
                    held = server.call("GET", f"/sessions/{session}")
                    activity = _activity(held)
                    busy = activity == "turn"
                    if _pending(held):
                        # A turn that has stopped waits on the answer. One refusal is a hiccup
                        # on a daemon eight sessions are queueing on, not a turn to throw minutes
                        # of work away over: it is carried on from and asked again on the next
                        # round. A daemon that has refused it for a whole recovery window has
                        # stopped answering it, and a stop nobody can answer is a turn that never
                        # ends -- so that one is a failed turn.
                        try:
                            self._interact(session)
                            refused = 0.0
                        except subprocess.CalledProcessError:
                            refused = refused or time.monotonic()
                            if time.monotonic() - refused >= _RECOVERY_SECONDS:
                                raise
                    turns = self._turns_after(server, session, since)
                    # What it has come to so far, read each second rather than once at the end: a
                    # turn is minutes long, and a rate that only moved when one ended would stand
                    # still for all of them.
                    if time.monotonic() - counted_at >= _POLL_SECONDS:
                        counted_at = time.monotonic()
                        costing = costing + self._counting(turns)
                    latest = turns[-1] if turns else {}
                    # Whether the prompt's own message is written down yet. Until it is, a session
                    # doing anything at all is doing what the prompt waits behind -- a compaction,
                    # or a turn queued ahead of it -- rather than being done with the prompt.
                    landed = landed or any(
                        one.get("item_id") == mine
                        for turn in turns
                        for one in _items(turn)
                    )
                    busy = busy or (activity != "idle" and not landed)
                    # A session reporting `activity == "background"` after the prompt has
                    # landed holds the turn under the shared bounded wait controller so
                    # turn-owned background work finishes without tripping the watchdog.
                    if (
                        not busy
                        and landed
                        and activity == "background"
                        and latest.get("outcome") != "failed"
                    ):
                        bg_wait.arm(waiting=True)
                        bg_wait.suspend_watchdog()
                        busy = True
                    elif bg_wait.armed and activity == "turn":
                        bg_wait.resume_watchdog()
                    # A turn the daemon has already lined another up behind -- a steered word,
                    # or the next turn of a goal -- is not the end of this one.
                    busy = busy or (
                        latest.get("status") == "ended"
                        and latest.get("continuation") == "turn"
                    )
                    if goal and not busy:
                        # A goal runs through the quiet between its turns: Kimi starts the next
                        # one itself, so a session that has stopped is a goal that has stopped
                        # only when the goal is no longer being pursued.
                        busy = updates.goal == "active"
                    stirred = (
                        stirred
                        or busy
                        or landed
                        or time.monotonic() - opened >= _RECOVERY_SECONDS
                    )
                    for item in (one for turn in turns for one in _items(turn)):
                        ident = str(item.get("item_id") or "")
                        if not ident or ident in shown:
                            continue
                        kind = str(item.get("type"))
                        if kind == "user_message":
                            if item.get("status") != "ended":
                                continue
                            shown.add(ident)
                            # A word put into the turn: the daemon writing it down is the agent
                            # saying it has it. The prompt's own message is not shown back.
                            words = str(item.get("text") or "")
                            if ident != mine and self.took(words) is not None:
                                watch.saw()
                                with watch.held():
                                    yield Event(kind="took", text=words)
                            continue
                        shows = _ITEMS.get(kind)
                        if shows is None:
                            shown.add(ident)
                            continue
                        # A message or a thought is readable while it is still being written,
                        # so one still running is half a sentence until it ends or the turn is
                        # over. A tool is named the moment it is there and grows no further, so a
                        # turn that reaches for one says so as it reaches.
                        if (
                            shows != "tool"
                            and item.get("status") != "ended"
                            and not settled
                        ):
                            continue
                        words = str(
                            (item.get("name") if shows == "tool" else item.get("text"))
                            or ""
                        )
                        if shows == "tool" and not words.strip() and not settled:
                            continue  # named once its name is there
                        shown.add(ident)
                        if not words.strip():
                            continue
                        if shows == "text":
                            answer = words
                        if not self._agent._watchers:
                            # On stderr, where every other backend puts its progress: a turn
                            # nobody can watch is a flow that reads as hung for as long as the
                            # turn takes. Something watching the agent shows the turn itself,
                            # and would be showing it twice.
                            say(words, sys.stderr)
                        watch.saw()
                        with watch.held():  # a pause of ours is not its silence
                            yield Event(kind=shows, text=words)
                    if stirred and settled and not busy:
                        bg_wait.settle(outstanding=False)
                        if latest.get("outcome") == "failed":
                            # Stopped as a turn that answered stops, and with nothing to say:
                            # read as one, it was a loop going round on an empty turn as the work
                            # of the turn before it.
                            raise Failed(
                                1, server._argv, answer, _erred(latest.get("error"))
                            )
                        # Taken note of before it is passed on: a turn that landed is a session
                        # this agent opened, whether or not there is anywhere left to say so.
                        self._adopt(session)
                        if not self._agent._watchers:
                            # Where the CLI would have put the response. Something watching the
                            # agent has had it already, as the turn said it.
                            say(answer, sys.stdout)
                        # What the turn cost: the rise across the session, added up as the turn
                        # went, and read once more here off the turns as they stand.
                        costing = costing + self._counting(turns)
                        spent = (
                            {self._agent.config.model: int(costing.total)}
                            if costing.total > 0
                            else {}
                        )
                        yield Event(
                            kind="result",
                            text=answer.strip(),
                            tokens=spent,
                            spent=costing,
                        )
                        return
                    # A session says it has stopped before the last thing it said can be read
                    # back, so what it said is read once more after it stops rather than at the
                    # moment it does -- otherwise a turn returns everything but its answer. It
                    # takes two of them, a wait apart, and a turn that has stirred, for what is
                    # read back to be this turn rather than the moment before it.
                    settled = not busy
                    updates.wait(settled=settled)
        finally:
            bg_wait.finish()


def _activity(said: object) -> str:
    """What a session read back says it is doing: `idle`, `turn` or `background`."""
    if isinstance(said, dict):
        return str(cast("dict[str, Any]", said).get("activity") or "idle")
    return "idle"


def _pending(said: object) -> bool:
    """Whether a session read back says it has stopped on an approval or a question."""
    if isinstance(said, dict):
        return cast("dict[str, Any]", said).get("pending_interaction") not in (
            None,
            "none",
        )
    return False


def _turns(said: object) -> list[dict[str, Any]]:
    """The turns a turns route answered with, each a mapping."""
    held = cast("dict[str, Any]", said).get("turns") if isinstance(said, dict) else None
    return [
        cast("dict[str, Any]", one)
        for one in cast("list[Any]", held or [])
        if isinstance(one, dict)
    ]


def _ordinal(turn: Mapping[str, Any]) -> int:
    """Where a turn comes in its agent's history, from 0."""
    said = turn.get("ordinal")
    return said if isinstance(said, int) else -1


def _items(turn: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The items a turn is written in, each a mapping, in the order they were written."""
    return [
        cast("dict[str, Any]", one)
        for one in cast("list[Any]", turn.get("items") or [])
        if isinstance(one, dict)
    ]


def _thinking_of(said: object) -> str:
    """The thinking level a profile response reported on `agent.thinking`, or empty."""
    agent: object = (
        cast("dict[str, Any]", said).get("agent") if isinstance(said, dict) else None
    )
    if not isinstance(agent, dict):
        return ""
    thinking = cast("dict[str, Any]", agent).get("thinking")
    return thinking.strip() if isinstance(thinking, str) else ""


def _unheld(profile: Mapping[str, Any], said: object, argv: list[str]) -> None:
    """Fails the opening of a session whose daemon will not run it at the mode it was told.

    What a session runs at is read back off the profile route rather than probed
    beforehand: the route answers with the agent's state, its mode included, and a refusal is
    the route's own -- a build that has no such mode refuses the key by name, and since 2.9.0 a
    managed policy whose `allowed_modes` or pinned mode leaves it out refuses it as `Blocked by
    managed policy: permission mode ...`. Either is said here, before the prompt goes in,
    rather than as a failed turn tried again or one stalled on an approval nobody answers. A
    build whose route says nothing of the mode is taken at its word.

    Args:
      profile: What the session was told.
      said: What the route answered: its data, or what it refused with.
      argv: The daemon's command line, which is what failed.

    Raises:
      Unrecoverable: If a mode was told and the daemon refused it or holds another.
    """
    told = profile.get("permission_mode")
    if told is None:
        return
    if isinstance(said, str):
        if "permission_mode" not in said and "permission mode" not in said:
            return
        why = said
    else:
        agent: object = cast("dict[str, Any]", said or {}).get("agent")
        held = cast("dict[str, Any]", agent).get("permission_mode") if agent else None
        if held in (None, told):
            return
        why = f"it holds the session at `{held}`"
    raise Unrecoverable(
        1,
        argv,
        "",
        f"kimi: Kimi Code will not run a fenced session at permission mode `{told}`: {why}",
    )


def _erred(error: object) -> str:
    """What the daemon said a failed turn failed of, in its own words where it gave any.

    Args:
      error: The `error` of a failed turn or compaction, `{code, message, ...}` as 2.9.1 reads
        it back, and anything else written out whole.

    Returns:
      Its message, or the whole of it written out, and something to say where it said nothing.
    """
    if isinstance(error, dict):
        said = cast("dict[str, Any]", error)
        if message := said.get("message") or said.get("errorMessage"):
            return str(message)
    if error:
        return error if isinstance(error, str) else json.dumps(error)
    return "the turn failed, and the daemon did not say why"


def _free() -> int:
    """A TCP port on loopback that nothing is listening on as this is asked.

    Asked of the system rather than guessed, and let go of at once for the daemon to take. A
    port some other process takes in between is a daemon that fails to bind, which fails the
    turn that started it rather than a turn run anywhere but where it was told.
    """
    import socket

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


#: The file a Kimi Code home keeps its user-level MCP servers in, which the flow's own tools
#: are added to as the server they are bridged through.
_MCP = "mcp.json"

#: What every MCP tool is called in Kimi Code, before its server's name and the tool's own:
#: `mcp__<server>__<tool>`, which is the name an approval for one arrives under.
_MCP_PREFIX = "mcp__"


@named_merger("kimi:servers")
def _served(
    home: Path,
    servers: dict[str, Any],
    readable: Callable[[str], bool],
    writable: Callable[[str], bool],
) -> None:
    """Puts the flow's tools into a virtual home's copy of the user's `mcp.json`, as a server.

    Kimi Code takes no MCP server on its command line or in a session's body. It reads them
    out of two files as a session opens: the user's `$KIMI_CODE_HOME/mcp.json` and the
    workspace's `.kimi-code/mcp.json`, the second of which is the project's and not a driver's
    to write. The first is in the virtual home a daemon is started in, as a copy of the user's
    own (:attr:`~hmz.coganchor.backends.Profile.rewrites`), so the bridge is written into that
    copy and goes with the daemon; every server the user configured is kept beside it.

    Args:
      home: The virtual home, whose copy is not there for a user with no file of their own.
      servers: The entries to add, by the name each is to have.
      readable: What the agent may read, which this merge has no need to ask.
      writable: What it may write, which it has no need to ask either.

    Raises:
      Unrecoverable: If the file is there and is not a JSON object holding servers, which
        Kimi Code would refuse too: it is somebody's to correct.
    """
    del readable, writable
    at = home / _MCP
    said: Any = {}
    try:
        said = json.loads(at.read_text(encoding="utf-8"))
    except FileNotFoundError:
        pass
    except (ValueError, UnicodeDecodeError) as error:
        why = f"{at} cannot be read as JSON ({error}): correct it"
        raise Unrecoverable(1, ["kimi"], "", why) from error
    whole = cast("dict[str, Any]", said) if isinstance(said, dict) else None
    held: object = None if whole is None else whole.get("mcpServers", {})
    if whole is None or not isinstance(held, dict):
        why = f"{at} is not an object with `mcpServers` in it: correct it"
        raise Unrecoverable(1, ["kimi"], "", why)
    whole["mcpServers"] = {**cast("dict[str, Any]", held), **servers}
    at.write_text(json.dumps(whole, indent=2), encoding="utf-8")


def _entries(config: Mapping[str, Any]) -> dict[str, Any]:
    """The flow's tools as the stdio entries Kimi Code's `mcp.json` documents.

    What :meth:`~hmz.coganchor.agents.tools.Toolbox.config` hands every CLI, less the `type`
    Kimi's own format has no key for: a stdio server there is the one with a `command`.
    """
    servers = cast("dict[str, dict[str, Any]]", config["mcpServers"])
    return {
        name: {key: value for key, value in entry.items() if key != "type"}
        for name, entry in servers.items()
    }


class KimiCodeCLIAgent(AgentBase):
    """Kimi Code, driven through an app server of its own so a whole session is settable.

    Every moment a turn passes through, and one more: the daemon holds the tool it is about
    to run as an approval interaction until somebody resolves it, and that is the one place a
    hook here can say no to something and have the agent hear it.
    """

    #: Said of the backend and not of the mode, by the rule this repository settles the
    #: question with: a backend that holds a tool until its client answers is a backend where
    #: this moment is real. Kimi holds it -- the interaction keeps the call, the turn waits, and
    #: a `rejected` is a line the model reads -- so the moment is declared, once, for the
    #: class. What a given mode does with it is a fact about the run, the way a turn that
    #: calls no tool is a run in which `PRE_TOOL_USE` never arrives. :class:`Unhooked` is for
    #: a hook hung where the backend could never have answered it, which is not this.
    #:
    #: Being exact about what a hook here buys. Hanging one is itself what moves a fenced
    #: session from Kimi's `auto`, which approves before any policy can ask and so would never
    #: fire it, to `yolo`, where the dangerous command, the sensitive file and the `.git` path
    #: are asked about and the hook is the whole decision: granted where it says nothing,
    #: refused where it says no. An agent nobody fenced runs at `manual`, where nearly every
    #: tool is asked about and the answer is already no, so what a hook there gets is the sight
    #: of the tool and the chance to say why -- not the casting vote. It cannot turn that no
    #: into a yes, and should not be able to: a
    #: :class:`~hmz.coganchor.agents.hooks.Verdict` can refuse or say nothing, and a hook that
    #: only watches must never be the thing that widens a grant.
    moments: ClassVar[frozenset[Moment]] = EVERYWHERE | {Moment.PERMISSION_REQUEST}

    #: Kimi keeps itself going toward an objective, which is what `pursue` reaches for.
    pursues: ClassVar[bool] = True

    #: What it counts, read off the same table its driver reads a usage with, so that
    #: what a run is told this backend reports is what its driver actually parses.
    counts: ClassVar[frozenset[str]] = frozenset(_STEPPED)

    def __init__(self, config: AgentConfig, *, name: str | None = None) -> None:
        """Initializes an agent whose server is not running yet.

        Args:
          config: The model and effort every session of this agent runs at.
          name: What to call this agent, defaulting to one nothing else answers to.
        """
        #: The one port the daemon starting now was told to listen on inside a fence that
        #: cuts the network, which :meth:`natively` hands the wrapper to let it bind. Set
        #: before the base class is, which asks :meth:`natively` about the fence it is given.
        self._listening: int | None = None
        super().__init__(config, name=name)
        self._server: _AppServer | None = None
        #: Which account the daemon up now was started as, and inside which fence: an agent
        #: that has fallen back starts another rather than going on submitting turns as
        #: somebody else, and one set up with another fence starts another rather than going
        #: on running turns inside the walls the old one was put up with -- the fence is put
        #: around the daemon once, where it starts, and every session of the agent is a
        #: session of that one process. With the flow's command lines on its PATH, as
        #: the shelf held them. And the flow's skills its virtual home was
        #: built carrying: one carrying others is started again in a home carrying those. And
        #: the flow's own tools its `mcp.json` names, which Kimi reads as a session opens: one
        #: offered others is started again naming those.
        self._server_as: (
            tuple[
                str,
                Fence | None,
                tuple[str, ...],
                tuple[str, ...],
                tuple[object, ...],
            ]
            | None
        ) = None
        self._serving = threading.Lock()
        #: The flow's tools as the daemon starting now is to be told of them, read once where
        #: it starts and handed to :meth:`virtual` from there; None while none is starting.
        self._naming: dict[str, Any] | None = None

    def natively(self, fence: Fence) -> Fence:
        """None of the fence, which Kimi has no way of holding itself to; plus its port.

        Kimi Code has no sandbox, in 2.9.1 as in 0.42. Its permission modes decide what is
        asked about rather than what can be reached -- a session's `permission_rules` can only
        approve -- and the
        one guard that reads paths, the workspace access policy its file tools consult, is a
        constant the CLI does not let be configured and that neither `Bash` nor anything
        `Bash` starts ever passes through. So the whole fence is put around it from outside.

        What the driver adds is the port. The daemon is reached over loopback, and a fence
        that cuts the network governs what may be bound as well as what may be connected to,
        so the one port :attr:`server` told it to listen on is granted to bind -- that port
        and no other, and nothing where the network is left alone.

        Args:
          fence: The fence this agent is held to.

        Returns:
          `fence`, with the daemon's port to bind where the network is cut and one is
          starting.
        """
        if self._listening is None or fence.online:
            return fence
        return fence.granting(listen=[self._listening])

    @property
    def server(self) -> _AppServer:
        """The daemon this agent's turns are submitted to, started the first time it is asked for.

        One per agent rather than one per session, so that a flow dropping a session a turn
        does not start a server a turn; it is taken down when the agent is collected, or at
        exit for one held to the end. An anchored agent starts it through coganchor, which
        leaves the server here, holding the conversation, and its work on the target -- the
        same split the CLI ran under.
        """
        with (
            self._serving
        ):  # two sessions of one agent share the server rather than start two
            if self._server is not None and self._server_as != (
                self.node().name,
                self.config.fence,
                self.shelf.names(),
                tuple(one.name for one in self.loaded),
                self._offered(),
            ):
                # Started as an account this agent has since left, inside a fence it has since
                # been set up with another of, or naming tools it no longer offers. Retired
                # rather than taken down: a turn on another thread may still be talking to it,
                # and it goes once the last of those is over -- a flow offering other tools
                # every round would otherwise be a daemon a round, all still up.
                self._server.retire()
                self._server, self._server_as = None, None
            if self._server is None:
                # Read off the config with defaults beside them, because an agent may be
                # given the common `AgentConfig` rather than Kimi's own: a flow that never
                # asked for any of this gets the daemon this driver has always started.
                # `--no-open` and the level are written out rather than left off, since
                # what the CLI does when they are missing is a browser and a banner.
                argv = ["kimi", "web"]
                if not getattr(self.config, "open_browser", False):
                    argv.append("--no-open")
                port: int = getattr(self.config, "port", 0)
                fence = self.config.fence
                if fence is not None and not fence.online:
                    # A fence that cuts the network lets bind only the ports it names, and
                    # "any" is not one of them: the port is chosen here, before the daemon is
                    # spawned, so that the one it binds is the one the wrapper was told.
                    port = port or _free()
                argv += [
                    "--port",
                    str(port),
                    "--log-level",
                    getattr(self.config, "log_level", "error"),
                ]
                if title := getattr(self.config, "web_title", None):
                    argv += ["--web-title", title]
                # Read before the environment is built out of it: a fallback landing
                # between the two reads would name the account this server is *not* signed
                # into, and a server that believes it is already elsewhere is one nothing ever
                # starts again.
                account, pathed = self.node().name, self.shelf.names()
                lodged = tuple(one.name for one in self.loaded)
                # Read once, and what the home is built naming: a session offering others on
                # another thread in between would otherwise be a daemon recorded as naming
                # one list while its `mcp.json` names another, and never started again.
                names = self.toolbox.names()
                if names and (anchor := self.anchor) is not None and anchor.native:
                    # The home a native anchor builds on the target is made of the profile
                    # alone, with nothing merged into it, so the bridge would never be named.
                    raise ValueError(
                        f"{self.backend}: a daemon driven by the target's own CLI cannot be "
                        "offered the flow's own tools -- they reach Kimi Code in the "
                        "mcp.json of a home this machine builds, and that home is built there"
                    )
                offered = (names,) if names else ()
                self._naming = _entries(self.toolbox.config()) if names else {}
                self._listening = port or None
                home: Home | None = None
                try:
                    # In a virtual home of its own, carrying every skill this agent was given
                    # -- the flow's own beside links to the user's, and none in the workspace
                    # -- and the flow's tools, which goes once the daemon is down.
                    home = self.homed()
                    spawned = self.spawned(argv, home=home)
                    environ = self._environ()
                    self._server = _AppServer(
                        spawned,
                        environ if home is None else home.environ(environ),
                        home,
                    )
                except BaseException:
                    if home is not None:
                        home.drop()
                    raise
                finally:
                    self._listening, self._naming = None, None
                self._server_as = (account, fence, pathed, lodged, offered)
                # Held by the finalizer alone, which is what takes the daemon down: when the
                # agent is collected, and at exit for one held to the end.
                weakref.finalize(self, self._server.stop)
            return self._server

    def virtual(
        self,
        skills: Iterable[Loaded] | None = None,
        merges: Iterable[tuple[str, str]] = (),
    ) -> Virtual | None:
        """The virtual home its daemon is started in, naming the flow's tools where any are.

        Wherever the home is built -- here, or by the anchor supervising the CLI on a
        harness's machine -- the bridge to the flow's callbacks is merged into its `mcp.json`
        (:func:`_served`), which is the one place Kimi Code is told about an MCP server. That
        file is then a copy of the user's rather than a link to it, so the bridge goes with the
        daemon; a daemon offering nothing links the user's own as it links the rest.
        """
        naming = self._naming
        if naming is None:
            names = self.toolbox.names()
            naming = _entries(self.toolbox.config()) if names else {}
        spec = super().virtual(skills, merges)
        if spec is None or not naming:
            return spec
        from dataclasses import replace

        return replace(
            spec,
            rewrites=(*spec.rewrites, _MCP),
            merges=(*spec.merges, merged(_served, naming)),
        )

    def _offered(self) -> tuple[object, ...]:
        """What the flow's callbacks are for the daemon: their names."""
        names = self.toolbox.names()
        return (names,) if names else ()

    def stop(self) -> None:
        """Takes no further turn, and takes down the server the turn under way is waiting on."""
        super().stop()
        self._down()

    def _down(self) -> None:
        """Takes down the daemon this agent holds, if it is holding one."""
        with self._serving:
            server, self._server, self._server_as = self._server, None, None
        if server is not None:
            server.stop()

    def new(self, cwd: str | os.PathLike[str] | None = None) -> KimiCodeCLISession:
        """Opens a new Kimi session, in the directory it is given or in this one."""
        return KimiCodeCLISession(self, cwd)
