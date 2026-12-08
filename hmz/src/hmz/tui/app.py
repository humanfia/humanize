"""Humanize as a coding agent's own terminal, with a flow underneath instead of one agent.

Laid out the way Claude Code is, and no wider: a transcript the width of the terminal, an
editor under it between two rules, and a status line under that. Nothing sits beside them --
how the run is going is the monitor, the screen `←` goes up to, and `/flow` both chooses the
loop and, inside the one it opens, sets what each of its agents runs.

The transcript is a tab per agent, and never one where all of them appear together. A flow
drives several agents and each of them holds as many conversations as it likes; every agent's
lines interleaved is none of them readable, and a screen wiped every time a loop opened its
next conversation is a screen nobody can read back through. So each agent keeps a transcript
of its own, all of its conversations running on down it, and a run lands on the agent of the
first conversation it opens -- the monitor being where somebody watches a flow rather than an
agent. tab and shift+tab step between whichever agents are working.

It opens on a chat -- one conversation with one agent, no flow around it -- so that saying
something is all it takes to start. A flow is what you reach for once talking to one agent is
not the shape of the work, and nobody knows that before they have said anything: `$<flow>` or
`/flow <flow> <task>` starts one, the chat goes on on a host of its own meanwhile, and `/chat`
comes back to it.

The editor means several things at once: a line starting with `/` is a command, a line starting
with `$` names a flow to start and what to start it on, and any other line is said -- to the
chat, or to the conversation of a flow being read. In a chat, a line starting with `/`, `$`, `!`
or `@` is first what the chat's harness makes of it at its own prompt: one of its commands or
skills, a shell command, a file.

Drawn in the terminal's own colours: every surface is the terminal's background and every
colour is one of the sixteen it already has a setting for, so nothing is read from it and
nothing is imposed on it.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import queue
import re
import shlex
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, NamedTuple, cast

from rich.box import HEAVY
from rich.console import Group
from rich.markdown import Markdown
from rich.markup import escape
from rich.padding import Padding
from rich.panel import Panel
from rich.text import Text
from textual import events, on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.content import Content
from textual.message import Message
from textual.theme import Theme
from textual.widgets import OptionList, Static, TextArea
from textual.widgets.option_list import Option

from hmz.daemon import Hmz
from hmz.model.agents import NativeCommand, read_back, written
from hmz.model.btw import Btw, FlowSnapshot, Left
from hmz.model.chat import resolve
from hmz.model.figures import short
from hmz.model.notices import preferences
from hmz.model.watching import tallied
from hmz.runtime import telemetry
from hmz.words import speak, t

from . import humanfia, own
from .asking import Asks, blocks, fields, summary
from .chats import Resumes
from .complete import Command, flow_names, hinted, offered, tagged
from .envs import Reach, opens_env, used
from .flows import INSTALLED, VERSES, Flows, Lists
from .followed import Followed
from .history import History
from .keyboard import reads_long_reports
from .monitoring import (
    BoardSeen,
    Drawn,
    Monitoring,
    Placed,
    declared_places,
    needs,
    place_key,
)
from .noticing import Noticed, local
from .pick import (
    _UNREACHED,  # pyright: ignore[reportPrivateUsage]
    AI_NEW,
    DETACHES,
    FOLLOWS,
    LOCAL_DAEMON,
    RESUMES,
    STOPS,
    AiAsked,
    AiChanNew,
    AiChans,
    Chosen,
    Declared,
    Epics,
    Held,
    Installs,
    Leaves,
    RemoteEpics,
    Reports,
    Runs,
    _rpc,  # pyright: ignore[reportPrivateUsage]
    agents_here,
    ai_chan,
    ai_scope,
    asking,
    asks,
    budget_from,
    daemon_names,
    declaration,
    declared_of,
    forget_declared,
    keeps_here,
    kept_here,
    let_go,
    named_as,
    nous_named,
    opens_on,
    params_model,
    params_of,
    ran_of,
    reached,
    reads,
    remotes,
    sets_up_here,
    settled,
)
from .selecting import Choices, Transcript
from .settings import MOVED, Adjusts, page_of
from .settings import PAGES as _PAGES
from .shell import Hints, Shell, Zone, bindings
from .views import aichan as ai_kept
from .views.navigator import told as lists_told

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from pydantic import BaseModel

    from hmz.coganchor.backends import Model
    from hmz.model.budget import Budget
    from hmz.model.chat import Prefer
    from hmz.model.epics import Ran
    from hmz.model.flows import Declaration
    from hmz.model.watching import Figures
    from hmz.reach.link import Link

    from .followed import Opened

# Once, and before any terminal is read: an input method commits what was composed as one key
# report, and Textual types out any longer than 32 characters as though it were keys.
reads_long_reports()


@dataclass(frozen=True)
class _RunSeen:
    """A run of a flow, as the frontends of the runs here are told of one.

    What `started` said of it and the `run` snapshot says again: which run it is, which flow,
    on what, and what each of its roles was given -- another frontend may have started a
    flow this one never set up, so while it goes it is read off this rather than off what
    is set up here.

    Attributes:
      number: Which run of the host it is.
      kind: `chat` for a chat, `flow` for an epic of a flow.
      flow: The flow, as it was named.
      ref: The flow's canonical ref.
      task: What it was started on.
      by: Who started it, as that frontend is named.
      roles: Its agent roles, in the order the flow declares them.
      names: What the agent filling each agent role is called, by role: what its sessions
        are keyed by and what it is read as, the role being only the parameter it fills.
      outworlders: Its `Outworlder` roles, likewise.
      agents: What each agent role runs, as `-a` spells it after `<role>=`.
      envs: What each environment role was given, as `-e` spells it after `<role>=`.
    """

    number: int
    kind: str = "flow"
    flow: str = ""
    ref: str = ""
    task: str = ""
    by: str = ""
    roles: tuple[str, ...] = ()
    names: Mapping[str, str] = field(default_factory=dict[str, str])
    outworlders: tuple[str, ...] = ()
    agents: Mapping[str, str] = field(default_factory=dict[str, str])
    envs: Mapping[str, str] = field(default_factory=dict[str, str])

    @classmethod
    def of(cls, said: Mapping[str, Any], slot: str = "") -> _RunSeen:
        """A run as a `started` record or a `run` snapshot says it.

        Its kind as the host says it, and, where an older host says none, a chat where it
        is held on a chat's own host or is of the flow a chat was before chats were a kind
        of their own, and a flow otherwise.

        Args:
          said: The record or the snapshot.
          slot: The host it was told by, as a slot names it.
        """
        flow = str(said.get("flow") or "")
        held = str(said.get("slot") or slot)
        chat = held.startswith("chat:") or _old_chat(flow)
        return cls(
            int(said.get("run") or 0),
            str(said.get("kind") or ("chat" if chat else "flow")),
            flow,
            str(said.get("ref") or ""),
            str(said.get("task") or ""),
            str(said.get("by") or ""),
            tuple(said.get("roles") or ()),
            dict(said.get("names") or {}),
            tuple(said.get("outworlders") or ()),
            dict(said.get("agents") or {}),
            dict(said.get("envs") or {}),
        )


#: How often the right-hand column and the status line are redrawn, in seconds.
_REFRESH = 0.5

#: How long the status line says that something was copied, in seconds. Long enough to be
#: read after a drag that ended somewhere else on the screen, and gone before it is mistaken
#: for a thing about the run.
_COPIED = 2.0

#: How many lines of what is waiting to be said are pinned above the prompt before the rest
#: is counted instead. A pin that grew without limit would push the transcript off the screen
#: to say that a lot is queued, which one line says. The stylesheet holds it to one row more
#: than this, for the line that does the counting.
_PINNED = 5

#: How narrow a terminal a pinned line is still given room in, so that the arithmetic below
#: cannot ask for a negative number of columns.
_NARROW = 20

#: How many transcripts are kept, and how many lines of each. One per agent, one per
#: conversation, one per outworlder and one for all of them together -- and the ones before
#: that are of flows that have already ended, which are kept until there are this many newer.
#: Two thousand lines is more of one than anybody reads back through, and about what a long
#: turn's tools and thinking come to.
_KEPT = 32
_LINES = 2000

#: What the transcript of one outworlder is kept under, ahead of the role: an outworlder is
#: no agent, and what it asks is not an agent's transcript.
_OUTWORLDER = "outworlder:"

#: What the interface's own transcript is kept under: what it opens on, and what a run stands
#: on until its first conversation opens. Nobody's, since no agent is called this -- and no
#: agent's lines go on it, there being no transcript every agent appears on.
_HOME = ""

#: The kinds of view a command is refused in or works in, in the order they are said.
_VIEWS = ("monitor", "home", "session", "outworlder")


def _viewed(kind: str) -> str:
    """How a view is said where a command is refused in it, which is saying where it works."""
    return {
        "monitor": t("the monitor"),
        "home": t("the home transcript"),
        "session": t("an agent's transcript"),
        "outworlder": t("an outworlder's transcript"),
    }[kind]


#: How long a second ctrl+c has to arrive in for the two to be one gesture. Long enough to
#: read the line that says what the next press does and then press it, and short enough that
#: a press minutes later is a first press rather than half of one nobody remembers making.
_AGAIN = 3.0

#: What stands for this interface's own person where somebody is named: no frontend's name.
_YOU = "\x00"

#: What the one agent of a chat is called as a role: the assistant.
_ASSISTANT = "assistant"

#: What `/prefer` takes, in the order it names them.
_PREFERS = ("native", "flow")

#: What a `$` may name, which is a flow by the name it is offered under,
#: `[@<flowverse>/]<id>[:<key>]`: `@<flowverse>/` for one that is not Humanize's, then its id,
#: which begins with a letter, and `:<key>` for one of the several entry points it declares.
#: Only a line whose `$` is followed by that and then by whitespace or nothing is a flow being
#: started -- anything else after the `$`, a space, a bracket, a figure, nothing at all, names
#: no flow there could be, and is a line somebody happened to begin with a `$`.
_NAMED = re.compile(r"(?:@[\w.-]+/)?(?=[A-Za-z])[\w.-]+(?::[\w.-]+)?")

#: How long a request made on the way out is given to be answered: the interface is going,
#: and a host that will not answer is not one to be left behind a frozen screen for.
_PATIENCE = 10.0

#: How long a daemon that has only just started is given to hear from PyPI which release is the
#: newest: the time it gives PyPI, and some.
_HEARD = 15.0

#: How long this machine's daemon is given to say everything it says for a report of something
#: going wrong: it may be what went wrong, and a report waits on nothing.
_GLANCE = 2.0

#: How long this machine's daemon is given to fetch one flowverse as the interface opens: a
#: first clone or download, on a slow connection, is a while.
_FETCHING = 600.0


def _first(because: str) -> str:
    """What a line left waiting when a run went was stopped by, as the host says why."""
    if because == "stopped":
        return t("the flow stopped")
    if because == "ended":
        return t("the flow ended")
    return because


#: What the flow a chat was before chats were a kind of their own is called, as a record of
#: one that gives no kind names it, and as this workspace's flow was
#: written down while a chat was had in it.
_OLD_CHAT = "chat"


def _old_chat(flow: str) -> bool:
    """Whether a flow, as a record that gives no kind names it, is the flow a chat was."""
    return bool(flow) and re.split(r"[/#]", flow.rstrip("/#"))[-1] == _OLD_CHAT


#: The calls of the chats that write nothing, which carry no `idem`.
_CHAT_READS = frozenset({"chat.commands", "chat.list", "chat.harness.list"})

#: What marks, in the list of chats, a session a harness had of its own: its id there is this, its
#: harness and its session id.
_HARNESS = "harness:"

#: The calls of the sessions each harness had of its own, which are this machine's.
_HARNESSED = ("chat.harness.list", "chat.harness.adopt")

#: The calls that name a chat as it is written down, by its id and no workspace:
#: this machine's, as the chats `/resume` lists are.
_CHAT_NAMED = frozenset(
    {
        "chat.rename",
        "chat.fork",
        "chat.archive",
        "chat.unarchive",
        "chat.backup",
        "chat.delete",
    }
)


def _prefer_of(kept: Mapping[str, Any]) -> Prefer:
    """What `$<name>` in a chat prefers, as `settings.get` answered: `native` unless `flow`."""
    return "flow" if kept.get("prefer") == "flow" else "native"


def _by_path(flow: str) -> bool:
    """Whether a flow is named by its path, which no daemon offers to set up (`flows.setup`)."""
    return "/" in flow and Path(flow).expanduser().exists()


def _remembered_of(said: Declaration | str) -> dict[str, Any]:
    """What a workspace last set a flow up with, as `flows.get` answered it, or nothing.

    Args:
      said: What the daemon said the flow declares (:func:`hmz.tui.pick.declaration`), or
        why it would not say.
    """
    return {} if isinstance(said, str) else dict(said.remembered or {})


class _Remembered(NamedTuple):
    """What a workspace last set one flow up with, as `flows.get` answers it under `remembered`.

    Nothing at all for a flow it never set up, one not on offer there, and a daemon not
    reached.
    """

    agents: dict[str, Runs] = {}  # noqa: RUF012 -- a NamedTuple's default, never changed
    envs: dict[str, str] = {}  # noqa: RUF012
    params: dict[str, Any] = {}  # noqa: RUF012
    budget: dict[str, Any] = {}  # noqa: RUF012
    profile_flow: bool = False
    profile_environment: bool = False
    backup: tuple[str, ...] | None = None

    @classmethod
    def of(cls, said: Mapping[str, Any]) -> _Remembered:
        """Reads what the daemon answered, anything it does not know read as not there.

        Args:
          said: `remembered`, as `flows.get` answers it.

        Returns:
          It, the agents as nothing at all where one of them does not read back as an agent:
          half of what was set up is not what was set up.
        """
        agents: dict[str, Runs] = {}
        for role, spec in dict(said.get("agents") or {}).items():
            runs = read_back(spec)
            if runs is None:
                agents = {}
                break
            agents[str(role)] = runs
        backup: object = said.get("backup")
        return cls(
            agents,
            {str(k): str(v) for k, v in dict(said.get("envs") or {}).items()},
            dict(said.get("params") or {}),
            dict(said.get("budget") or {}),
            said.get("profile_flow") is True,
            said.get("profile_environment") is True,
            tuple(str(one) for one in cast("list[object]", backup))
            if isinstance(backup, list)
            else None,
        )


def _chats(
    afar: tuple[str, str] | None, method: str, params: dict[str, Any]
) -> dict[str, Any]:
    """Makes one call of the chats a daemon holds, and answers it.

    Over a session of its own rather than the link: a chat is reached by its workspace and
    slot, as `chat.*` takes it, where the link's calls are those of the one epic it attached
    to. This machine's daemon over its socket, or another's over the session it is reached by.

    Args:
      afar: The daemon of another machine and its workspace, or None for this machine's.
      method: `chat.start`, `chat.say`, `chat.commands`, `chat.set`, `chat.stop`,
        `chat.list`, or one that names a chat as it is written down.
      params: What it takes, `workspace` included, and `slot` for a chat going on a host;
        or `chat`, for one that names a chat.

    Returns:
      What it answered.

    Raises:
      Refused: Where it was refused, saying why.
      OSError: Where the daemon could not be reached.
    """
    import secrets

    from hmz.model import Refused

    idem = None if method in _CHAT_READS else secrets.token_urlsafe(12)
    if afar is not None:
        with remotes().client(afar[0]) as client:
            answered: Any = client.call(
                method, params, idem=idem, seconds=_PATIENCE * 3
            )
        return dict(answered or {})
    from hmz import where
    from hmz.reach.link import dialed
    from hmz.reach.local import start
    from hmz.rpc import Closed, RpcError

    start()
    peer, _ = dialed(where.at(), kind="tui")
    try:
        answered = peer.call(
            method,
            {**params, **({"idem": idem} if idem else {})},
            timeout=_PATIENCE * 3,
        )
    except RpcError as why:
        raise Refused(why.message) from why
    except Closed as why:
        raise OSError("the daemon went away") from why
    finally:
        peer.close()
    return dict(answered or {})


def _escaped(text: str) -> list[str]:
    """The lines of something said, each escaped as markup that a tag can be put after.

    Line by line rather than the whole and then split: Rich's escape doubles a backslash only
    where it ends what it was given, so every other line ending in one would keep it -- and a
    tag put after that line is escaped by it, leaving a `[/]` that closes nothing.

    Args:
      text: What was said.

    Returns:
      Its lines, escaped, and none for nothing at all.
    """
    return [escape(line) for line in text.splitlines()]


def _where() -> str:
    """The directory this is working in, as somebody reading a status line wants it.

    Read each time rather than kept: a flow is a Python file and may change directory under
    the interface, and the one thing this line must not do is name the wrong one.

    Returns:
      The path, with a home directory written as `~` -- the shortening every shell does, and
      the only one that shortens without losing anything.
    """
    here = Path.cwd()
    try:
        home = Path.home()
    except RuntimeError:
        return str(here)  # nobody's home directory, so nothing to shorten it against
    return str("~" / here.relative_to(home)) if here.is_relative_to(home) else str(here)


def _clipped(said: str, room: int) -> str:
    """One line of what is waiting, cut to a row rather than wrapped over several.

    Args:
      said: The line.
      room: How many columns there are for it.

    Returns:
      It, or as much of it as fits with an ellipsis where the rest was.
    """
    return said if len(said) <= room else said[: room - 1] + "…"


#: How many cells the bar opencode spins in its status line is wide. Blocks, not braille --
#: watching it run is what says so.
_BLOCKS = 8

#: What Claude Code marks each thing on screen with, taken from its own source and its own
#: screen: `⏺` where it can and `●` everywhere else for anything the agent said or did, `❯`
#: for a line you typed and for the prompt itself, `⎿` under a tool for what it came back
#: with, and `✻` for the line that closes a turn.
_SAID = "⏺" if sys.platform == "darwin" else "●"
_YOURS = "❯"
_CAME_BACK = "⎿"
_WORKED = "✻"

#: What it rules the prompt with, above and below, and what it rules a sheet with.
_RULE = "─"

#: The dot Claude Code separates the parts of a line with.
_DOT = " · "


def _told(kind: str) -> str:
    """What a card telling of a notice is titled, by its kind: as the web interface titles it."""
    return {
        "done": t("Done"),
        "failed": t("Failed"),
        "stopped": t("Stopped"),
        "asked": t("Question"),
        "listening": t("Waiting"),
    }.get(kind, kind)


#: The frames Claude Code spins while a turn is running, and the words it spins them beside.
_SPINNER = ("·|·", "·/·", "·—·", "·\\·")

#: The terminal's own colours, named so that the stylesheet can ask for them.
#:
#: Every surface is `ansi_default` -- the terminal's background, whatever it has been set to --
#: and everything the interface has to draw is one of the sixteen colours that terminal already
#: has a setting for. So it is not that the colours are read and matched: there is nothing to
#: read, because none of the colours are ours. A theme that named even one of them would be a
#: guess about the background it lands on, and that guess is what a black interface in a white
#: terminal is.
#:
#: `dark` is nearly inert here. It picks the palette Textual would convert ANSI colours through,
#: and `ansi` says not to convert them at all -- they go to the terminal as the terminal's own.
_TERMINAL = Theme(
    name="terminal",
    primary="ansi_blue",
    secondary="ansi_cyan",
    accent="ansi_bright_black",
    warning="ansi_yellow",
    error="ansi_red",
    success="ansi_green",
    foreground="ansi_default",
    background="ansi_default",
    surface="ansi_default",
    panel="ansi_default",
    boost="ansi_default",
    dark=True,
    ansi=True,
    variables={
        # The two Textual's own stylesheet asks an ANSI theme for. Default, like the rest:
        # they end up as the border of an inline app, and that border is the terminal's.
        "ansi-background": "ansi_default",
        "ansi-foreground": "ansi_default",
        # Where the cursor is. Both ends of the pair are named, because a highlight is the
        # one thing that must not be left to the terminal: against `ansi_default` on
        # `ansi_default` there is nothing to see, and a row that says which one is under the
        # cursor by being a shade of the background says it to nobody. Blue with white on it
        # carries its own contrast, so it reads the same whatever it is drawn over.
        "block-cursor-background": "ansi_blue",
        "block-cursor-foreground": "ansi_bright_white",
        "block-cursor-text-style": "bold",
        "block-cursor-blurred-background": "ansi_bright_black",
        "block-cursor-blurred-foreground": "ansi_bright_white",
        "block-cursor-blurred-text-style": "none",
        "input-cursor-background": "ansi_blue",
        "input-cursor-foreground": "ansi_bright_white",
        "input-cursor-text-style": "none",
        # What is selected, in the editor and anywhere on the screen: the same pair either
        # way, since it is one gesture and means one thing. Both ends named, for the reason
        # the cursor's are -- a selection drawn as a shade of the background is one nobody
        # can see the edges of, and the edges are what somebody dragging is watching.
        "input-selection-background": "ansi_bright_black",
        "input-selection-foreground": "ansi_bright_white",
        "screen-selection-background": "ansi_bright_black",
        "screen-selection-foreground": "ansi_bright_white",
        "block-hover-background": "ansi_default",
        # Chrome and anything said quietly, at the one slot every scheme keeps a grey in.
        # Not the foreground at half strength: half of `ansi_default` is `ansi_default`,
        # since there is nothing to blend it against until it reaches the terminal.
        "text-muted": "ansi_bright_black",
        "text-disabled": "ansi_bright_black",
        "border-blurred": "ansi_bright_black",
        "scrollbar": "ansi_bright_black",
        "scrollbar-background": "ansi_default",
        "scrollbar-hover": "ansi_bright_black",
        "scrollbar-active": "ansi_blue",
    },
)


class _Shown(NamedTuple):
    """One thing that has been put in the transcript, kept so that it can be drawn again.

    Attributes:
      content: What was drawn -- markup for a line, and the box this opens with as itself.
      shrink: Whether it is drawn to fit. The box is not: it is measured against the width it
        is rendered at, and one drawn to fit comes out split down its right-hand edge.
    """

    content: object
    shrink: bool


@dataclass
class _Kept:
    """What one transcript has to show, held against it rather than against the screen.

    One per agent, and one more for the interface's own. Held rather than drawn once and
    forgotten because stepping to another agent draws that agent's from the top: a transcript
    is what that agent has done, and a screen that only ever appended would be every agent's
    lines shuffled into one another with no way of reading any of them back.

    Attributes:
      lines: What has been put in it, oldest first and held to the last `_LINES` of them, the
        ones before that falling off the front.
      unread: Whether it has said something since it was last read, which is what the line
        above the prompt marks an agent with.
      packed: Whether the last part shown was one the next may run on from. A thing about the
        transcript rather than about the screen: two agents talking at once would otherwise
        space each other's lines.
    """

    lines: deque[_Shown] = field(
        default_factory=lambda: deque[_Shown](maxlen=_LINES),
    )
    unread: bool = False
    packed: bool = False


class Editor(TextArea):
    """The prompt: multi-line, but enter sends rather than breaking the line."""

    BINDINGS: ClassVar = [
        Binding("enter", "send", "send", priority=True),
        # Both, because only one of them always arrives. A terminal reports shift+enter as
        # itself only where it speaks the keyboard protocol that has a way to say so, and
        # sends a bare carriage return where it does not -- which is enter, and would send
        # the line. `ctrl+j` is a line feed, so it reaches here from any terminal there is.
        Binding("shift+enter", "newline", "newline", priority=True),
        Binding("ctrl+j", "newline", "newline", priority=True),
    ]

    class Sent(Message):
        """What was typed, now that it has been sent."""

        def __init__(self, text: str) -> None:
            """Initializes the message.

            Args:
              text: What was typed.
            """
            super().__init__()
            self.text = text

    class Enters(Message, bubble=False):
        """The enter, on its way back to the queue the keys pressed with it are in.

        The editor's own and nobody else's: what came of it is `Sent`, and this is only how
        it waits its turn behind them.
        """

    class Breaks(Message, bubble=False):
        """The line break, waiting its turn behind the keys that arrived with it.

        The same queue and for the same reason as `Enters`: a break applied ahead of the
        characters typed before it would put the line's end in the wrong place, and the enter
        that follows would send the two lines joined.
        """

    def action_send(self) -> None:
        """Puts the enter behind whatever else arrived in the same read of the terminal.

        Bound with priority, so Textual matches it on the application's pump -- which is
        ahead of the characters of that read, still queued at this editor. A terminal hands
        over everything that has arrived since it was last read, so a pasted line, or one a
        proxy writes in a single go, reaches here with the whole line still behind it. Acting
        now would act on an editor nothing has been typed into: the line would land in the
        prompt a moment later and the enter would be gone, which is a keypress to make again
        for a person and a command that silently did nothing for anything driving this.
        Posted rather than done, so what the handler reads is the characters of that read.
        Only those: a key a binding resolves -- backspace, delete -- is resolved on the
        application's pump too, so it lands ahead of this whatever order it was typed in.
        """
        self.post_message(self.Enters())

    @on(Enters)
    def _sends(self) -> None:
        """Takes what is offered, if anything is, and otherwise sends what is in the editor.

        Enter means over the offers what it means over any list: take the one under the
        cursor. What was typed goes when the offers are gone -- which is a line they have
        nothing more to add to, or esc, which puts them away. The line left showing about a
        finished command is not one of them: it is read, and enter sends what it is about.
        """
        listing = self.screen.query_one("#offers", OptionList)
        if listing.has_class("offering") and listing.highlighted is not None:
            whole = str(listing.get_option_at_index(listing.highlighted).id)
            # The list is filled from a message the application handles, so it can be a
            # keystroke behind the editor. An offer that no longer finishes what is typed is
            # not the one enter was pressed over, and the line goes as it stands instead.
            if whole in offered(self.text, _COMMANDS):
                self.take(whole)
                return
        said, self.text = self.text.strip(), ""
        # Sent empty as well: enter on an empty prompt opens the form a question waits on.
        self.post_message(self.Sent(said))

    def action_newline(self) -> None:
        """Breaks the line, which is what enter would do anywhere else.

        Behind the keys that arrived with it, exactly as `action_send` is: bound with
        priority and so matched ahead of them, and a break put in ahead of the characters
        typed before it is a line broken in the wrong place -- which the enter after it would
        then send.
        """
        self.post_message(self.Breaks())

    @on(Breaks)
    def _breaks(self) -> None:
        """Puts the break in, now that what was typed before it is in."""
        self.insert("\n")

    #: Whether what is in the editor was put there by walking what was typed here before,
    #: rather than typed. Nothing is offered against it while that is so: a line walked to
    #: is a line that already exists, and a list opening over it would take the arrows that
    #: are walking it -- one step back through a command, and there is no step forward.
    #: Sticky, because the message saying the text changed is posted rather than called: a
    #: flag held only around the assignment is clear again by the time it arrives. The next
    #: key that is not an arrow is a key that is typing, and clears it.
    walking = False

    def check_consume_key(self, key: str, character: str | None = None) -> bool:
        """Whether a key is typing, which a space on an empty prompt under the monitor is not.

        There it opens the node under the cursor out, as the arrows walk the nodes: nothing
        has been typed for it to be the next character of. Anywhere else, and once anything
        is typed, it is a space.

        Args:
          key: The key.
          character: What it types, if anything.

        Returns:
          Whether this editor takes it, which keeps any binding of it from being matched.
        """
        if key == "space" and not self.text and isinstance(self.screen, Monitoring):
            return False
        return super().check_consume_key(key, character)

    #: Whether the offers were put away with esc and nothing has been typed since, which is
    #: a list not to bring back when what it offers changes under it.
    dismissed = False

    async def _on_key(self, event: events.Key) -> None:
        """Gives tab and the arrows to the offers, but only while there are any.

        Bound here rather than on the application, and only when the list is showing: a key
        the offers are not using is the editor's, and a prompt of more than one line needs
        its arrows back. With nothing offered they walk what was typed here before, and only
        from the ends of what is being typed now -- up off the first line, down off the last
        -- so that a prompt of several lines is still moved around in. Tab reaches here only
        while there are offers to take: with none it is the interface's, which attaches to
        the next conversation with it.
        """
        if event.key not in ("up", "down"):
            self.walking = False
        listing = self.screen.query_one("#offers", OptionList)
        if not listing.has_class("offering"):
            # textual types the property off the bare generic, so what it hands back is an
            # `App` of nothing in particular.
            showing = cast(
                "Humanize",
                self.app,  # pyright: ignore[reportUnknownMemberType]
            )
            # Out of btw mode, which is the one thing esc means while it is on; else back
            # from an epic followed on another daemon, to its list.
            if event.key == "escape" and (
                showing.leaves_btw() or showing.leaves_afar()
            ):
                event.prevent_default()
                event.stop()
                return
            if event.key in ("up", "down"):
                history = showing.history
                row, _ = self.cursor_location
                if event.key == "up" and row == 0:
                    said = history.back(self.text)
                elif event.key == "down" and row == self.document.line_count - 1:
                    said = history.forward()
                else:
                    return  # inside a prompt of more than one line, which is the editor's
                if said is None:
                    return  # nothing that way, so the key is the editor's as it always was
                event.prevent_default()
                event.stop()
                self.walking = True
                self.text = said
                self.move_cursor(self.document.end)
            return
        if event.key == "tab":
            event.prevent_default()
            event.stop()
            if listing.highlighted is not None:
                self.take(str(listing.get_option_at_index(listing.highlighted).id))
        elif event.key in ("up", "down"):
            event.prevent_default()
            event.stop()
            listing.action_cursor_down() if event.key == "down" else (
                listing.action_cursor_up()
            )
        elif event.key == "escape":
            event.prevent_default()
            event.stop()
            # Positional because textual's is: the class names follow it as *args.
            listing.set_class(False, "offering")  # noqa: FBT003
            self.dismissed = True

    def on_mouse_up(self) -> None:
        """Copies what was just dragged across in the editor, as everywhere else does.

        The editor selects for itself rather than letting the screen do it -- it holds a
        selection so that what is typed can be changed, not only read -- so the screen has
        nothing to copy after a drag in here, and this is the only place that knows there was
        one. A click rather than a drag leaves nothing selected, and copies nothing.
        """
        # textual types the property off the bare generic, so what it hands back is an
        # `App` of nothing in particular.
        cast(
            "Humanize",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        ).copied(self.selected_text)

    def take(self, whole: str) -> None:
        """Replaces the part being finished with what was offered for it.

        Args:
          whole: The offer, in full.
        """
        typed = self.text
        self.text = typed[: len(typed) - len(typed.split(" ")[-1])] + whole + " "
        self.move_cursor(self.document.end)


class Humanize(App[None]):
    """A transcript, an editor under it, and a status line under that."""

    CSS = """
    /* Nothing here names a colour of its own: every one is the theme's. Humanfia's are the
       web page's, and the terminal theme's are the sixteen the terminal already has a
       setting for, so that under it the interface reads as part of whatever it was opened
       in (`humanfia.py`). */
    Screen { background: $background; }
    /* The log in the middle, a zone either side of it that is not there until something is
       opened in it (`shell.py`). */
    #zones { width: 1fr; height: 1fr; }
    #work { width: 1fr; height: 1fr; }
    /* An ANSI surface is transparent, and Textual paints a modal over what is behind it by
       blending -- which over a transparent screen blends with nothing. Named, so a sheet is
       a sheet rather than something the transcript reads through. */
    ModalScreen { background: $background; }
    #transcript { width: 1fr; height: 1fr; padding: 0; }

    /* What was said to a flow and has not been taken yet, pinned above the prompt rather
       than written into the transcript: it has not happened, and a transcript is what has.
       Claude Code holds a queued message here too, and for the same reason -- it is still
       yours to see go, rather than something to scroll back for.

       On the left of the block that sits on the editor, beside what the run is running as:
       one thing above the prompt rather than two, so that neither pushes the other up the
       screen. As wide as what is in it, the right-hand side taking the rest. */
    #pinned { height: auto; }
    #queued { display: none; width: auto; height: auto; max-height: 6; padding: 0 2;
              color: $text-muted; }
    #queued.waiting { display: block; }

    /* Above the prompt and unbordered, at most ten rows: what Claude Code offers a
       half-typed command in. The row under the cursor is coloured, not filled. */
    #offers { display: none; max-height: 10; padding: 0 2; background: $background;
              border: none; scrollbar-size: 0 0; }
    #offers.offering, #offers.hinting { display: block; }
    #offers > .option-list--option-highlighted {
        background: $background; color: $primary; text-style: none; }

    /* The prompt: a rule across, what you are typing behind a `❯`, a rule across. Which is
       how Claude Code draws its own -- no box, no bar, no shadow. */
    #above { width: 1fr; height: auto; padding: 0 1; color: $text-muted;
             text-align: right; }
    .rule { height: 1; color: $text-muted; }
    #prompt { height: auto; background: $background; }
    #caret { width: 2; color: $text-muted; }
    #editor { height: auto; max-height: 10; border: none; padding: 0;
              background: $background; }
    /* One row, cut at its end where it is too long for it: wrapped, what is past the end
       is on a row that is not drawn, and the line reads as though it had stopped. */
    #status { height: 1; padding: 0 2; color: $text-muted;
              text-wrap: nowrap; text-overflow: clip; }
    """

    #: Off, and its key given back. Nothing here is chosen from a dialog -- a `/` offers the
    #: commands and a flag offers whatever it is for -- so a palette of them over the top is a
    #: second way to say the same things, and one nothing else in this interface leads to.
    ENABLE_COMMAND_PALETTE = False

    BINDINGS: ClassVar = [
        Binding("ctrl+c", "interrupt", "interrupt", priority=True),
        # Textual's own is bound to leaving outright, which on a run being held apart from
        # the terminal would end a day's work on one keypress and without the question
        # `/exit` asks. It is not taken away -- a key somebody's fingers know is a key they
        # will press -- but it means what `/exit` means.
        Binding("ctrl+q", "exit", "exit", show=False, priority=True),
        # Up to the monitor, the screen the log is read from, as Claude Code goes up a level
        # with the same key. Only off an empty prompt, which `check_action` says: anywhere
        # else it is the editor's, moving back along what is being typed.
        Binding("left", "monitor", "monitor", show=False, priority=True),
        # Round the views: the conversations running, then the outworlders -- forward on
        # shift+tab, as Claude Code rounds its modes, and back on tab. Priority, since tab
        # and shift+tab are the screen's own way of moving the focus about, and there is
        # nowhere here for the focus to go.
        Binding("shift+tab", "attach_next", "next view", priority=True),
        Binding("tab", "attach_previous", "previous view", priority=True),
        # Each view's own key, which opens it from anywhere (`shell.py`).
        *bindings(),
    ]

    def check_action(
        self,
        action: str,
        parameters: tuple[object, ...],  # noqa: ARG002  -- the same key, whatever it carries
    ) -> bool | None:
        """Whether one of the interface's own keys is live, with something up over it.

        Attaching to a conversation is not, twice over: a sheet is open in order to be
        answered, and both keys are its own while it is there, and the offers are open to be
        taken from, which is what tab does over them. A binding that is refused here is one
        the sheet or the editor is then offered rather than one that is swallowed, since the
        interface's own are priority bindings and would otherwise be matched first wherever
        the cursor was.

        Args:
          action: What the key would do.
          parameters: What it would do it with.

        Returns:
          Whether to run it.
        """
        if (
            action in ("monitor", "attach_next", "attach_previous")
            and self.shell.held() is not None
        ):
            # The log's own keys, and the keys are in a zone: the view open there has its
            # own use for the arrows and for tab, as a sheet has.
            return False
        if action == "monitor":
            # From the log alone, and only with nothing typed or offered: the monitor is up
            # already over anything else, and a sheet has its own use for the arrows. Never
            # in a chat, which is one conversation and has no graph to draw.
            return (
                len(self.screen_stack) == 1
                and not self.chatting()
                and not self.query_one(Editor).text
                and not self.query_one("#offers", OptionList).has_class("offering")
            )
        # Every other one of ours is either the editor's, which a sheet has taken the focus
        # from, or means the same thing wherever it is pressed.
        if action not in ("attach_next", "attach_previous"):
            return True
        if len(self.screen_stack) > 1:
            return False
        # Asked of whatever is on the screen rather than of one widget, since a key may be
        # pressed before the offers themselves have been laid out.
        offering = any(offers.has_class("offering") for offers in self.query("#offers"))
        return not (action == "attach_previous" and offering)

    def action_quit(self) -> None:  # pyright: ignore[reportIncompatibleMethodOverride]
        """Leaves, having first stopped whatever was running.

        A flow is a loop and a turn can think for minutes, so leaving without stopping it
        would leave the interface gone and the work going -- which reads as a hang. Runs held
        in this process go with it; runs a host holds are forced to a stop for everybody,
        which is what `stop it, then leave` asks for, and are otherwise left alone.
        """
        self._quitting = True
        if self._run is not None or self._stopping is not None:
            # Asked here rather than in the background: this process is about to go, and a
            # request on a thread of its own would go with it before it was sent.
            with contextlib.suppress(Exception):
                self._link.asked({"do": "force"}, seconds=_PATIENCE)
        self._close_btw()
        self.exit()

    @work
    async def action_exit(self) -> None:
        """Closes the interface, having first asked what is to become of a running flow.

        Closing the interface and stopping the run are two things wherever the runs are held
        somewhere this interface closing cannot reach: the flow goes on taking its turns for
        whoever else is reading it, and the next `hmz` here reads it from the top. So it is
        asked rather than assumed, and it is asked only where there is something to ask about
        -- with nothing running, `/exit` is a window being closed.

        What it lets go of is this interface and nothing else: another reading the same runs
        goes on reading them, and whatever this one held for a role is anybody's again.
        """
        if self._run is None or self.chatting():
            self._leaves()
            return
        said = await self.push_screen_wait(Leaves(held=True))
        if said == STOPS:
            self.action_quit()
        elif said == DETACHES:
            self._leaves()

    def _leaves(self) -> None:
        """Leaves without asking: letting go of a run a host holds, closing on any other.

        Which is all leaving a chat ever is -- leaving ends no chat, so there is nothing
        to ask -- and what `/exit` does once it has been told to leave a flow running. A run
        a host holds goes on for whoever else reads it; one held here goes with the process.
        """
        if self._run is None:
            self.action_quit()
            return
        self._quitting = True
        self._close_btw()
        self._link.close()
        self.exit()

    def get_css_variables(self) -> dict[str, str]:
        """The theme's variables, with humanfia's own given a value in a theme that has none."""
        return {**humanfia.FALLBACK, **super().get_css_variables()}

    async def action_view(self, name: str) -> None:
        """Opens a view, or closes it where it is already the one open in its zone."""
        await self.shell.toggles(name)

    def action_interrupt(self) -> None:
        """Takes back the nearest thing there is to take back, on a press or two or three.

        The half-written line first, if there is one, which is what ctrl+c does in every
        terminal there is and what nobody presses it twice for.

        With nothing typed it is the run, and it is asked twice: a flow is a day's work
        behind a key that is also pressed by mistake, so the first press says what the next
        one does and the second one does it. Every agent is told to take no further turn, so
        the turn running now is closed out and the loop ends rather than handing on.

        A third press does not wait for it. A flow that has been told to stop unwinds in its
        own time -- a loop sleeps off its round, a server is given its seconds -- and a third
        press closes every conversation still open under whatever turn it is in, which is the
        backend's process going. That is the last thing a key can do about a flow.

        With nothing running it is the interface, asked the same way: twice, because leaving
        is not what ctrl+c means anywhere else and a first press that left would be a run
        somebody ended while reaching to clear a line. In a chat it is the interface whatever
        is going on, as it is in Claude Code: a key never stops a chat, only leaves it.
        """
        editor = self._prompt()
        if editor.text:
            editor.text = ""
            self._presses = 0
            return
        now = time.monotonic()
        # A press long enough after the last is the first of its own gesture: nobody
        # remembers pressing this two minutes ago, and the line that said what the next one
        # would do has been gone for most of that.
        self._presses = self._presses + 1 if now - self._pressed < _AGAIN else 1
        self._pressed = now
        if self.chatting():
            if self._presses > 1:
                self._leaves()
            else:
                self.show(f"[dim]— {t('Press ctrl+c again to exit')} —[/dim]")
        elif self._run is not None:
            self._interrupts()
        elif self._stopping is not None:
            # A flow told to stop and not yet gone. However long ago it was told: this is
            # the one thing left that a key can do about it, and asking for it twice over
            # would be asking twice about a run that is already over.
            self._forces()
        elif self._presses > 1:
            self.action_quit()
        else:
            self.show(f"[dim]— {t('Press ctrl+c again to exit')} —[/dim]")
        self._draw()

    def _prompt(self) -> Editor:
        """The prompt on the screen: the monitor's while it is up, the log's otherwise.

        Returns:
          The editor being typed at. The log's where a sheet is up over either, as it was
          before the sheet opened.
        """
        held = self.screen.query(Editor)
        return held.first() if held else self.query_one(Editor)

    def _interrupts(self) -> None:
        """The first two presses at a flow that is running: say so, then stop it."""
        if self._presses < 2:  # noqa: PLR2004 -- the second press is what stops it
            self.show(f"[dim]— {t('Press ctrl+c again to stop the flow')} —[/dim]")
            return
        self.action_stop_flow()
        # Counted from nothing again, so that the press after this one is the one that does
        # not wait for the flow to unwind rather than the one that leaves.
        self._presses = 0

    def _forces(self) -> None:
        """The press after the one that stopped a flow, which does not wait for it to go.

        Stopping a flow interrupts the turn it was in and lets it unwind, and a backend that
        took no notice of that is the reason there is a third press: every conversation still
        open is closed, which is the backend's process going. What the flow gets back is a
        turn that failed, the same thing it would have got had the agent fallen over by itself.

        And the run reads as over from here, whatever is still unwinding behind it: nothing
        is left that a turn could still be running in, so nothing is left spinning at the
        person who has just asked twice for it to stop.
        """
        if self._stopping is not None:
            self._forcing.add(self._stopping)
        self._stopping = None
        self._presses = 0
        self._asks("force", then=self._forced)

    def _forced(self, answer: dict[str, Any]) -> None:
        """Says how many conversations forcing a run closed under their turns.

        Args:
          answer: What the host answered, which says how many as `closed`.
        """
        closed = answer.get("closed")
        if closed:
            self.show(f"[dim]— closed {closed} conversation(s) mid-turn —[/dim]")

    def __init__(
        self,
        flow: str = "",
        agents: Mapping[str, Runs] | None = None,
        params: BaseModel | None = None,
        link: Link | None = None,
    ) -> None:
        """Initializes an interface holding no agents, because nothing is running yet.

        It opens on a chat, whatever it is handed: the flow is what `/flow` and a `$` line
        start, set up and waiting, and the chat is what a line said starts.

        Args:
          flow: The flow to hold set up, which is what a run being picked up names -- or ""
            for what this workspace was last set up to run, and for none where it has run
            nothing.
          agents: What each of that flow's agent roles runs, by role, or None to open on
            what was remembered.
          params: What that flow is set up with, or None to open on what was remembered.
            Checked by whatever read the line: an interface is opened set up, not corrected.
          link: This interface's end of the runs a host holds apart from it, or None to
            hold them here, in this process -- where closing the interface and stopping the
            run are the same thing, and `/exit` offers staying here rather than an answer
            that cannot be carried out.
        """
        # `ansi_color` up front rather than left to the theme: Textual picks the filter it
        # runs every colour through inside `App.__init__`, before a theme set below could
        # have said anything, and under `NO_COLOR` the wrong one there turns the whole
        # interface a single shade of black.
        super().__init__(ansi_color=True)
        # Drawn in humanfia's colours, which are the web page's. `TEXTUAL_THEME` still wins,
        # for anyone who would rather have another -- read here rather than left to Textual,
        # whose own default for it was settled when this module was imported -- and under
        # `NO_COLOR` it is the terminal's own colours, which name none. One naming a theme
        # that is not there falls back rather than refusing to start.
        self.register_theme(_TERMINAL)
        for theme in humanfia.THEMES.values():
            self.register_theme(theme)
        #: What this machine's daemon keeps of Humanize's settings and this workspace's, as
        #: `settings.get` answered as this was made: read once, before anything is drawn and
        #: before the event loop runs, and nothing at all of a daemon not reached.
        self._opened_on = kept_here(str(Path.cwd()))
        # What Settings > Themes and Language keep comes after those two, and the language
        # before anything is drawn (`own.py`).
        kept = own.kept(self._opened_on.get("look"))
        self.theme = humanfia.chosen(os.environ, self.available_themes, kept.looks())
        speak(kept.speaks(os.environ))
        own.hears_focus(self)
        #: The zones beside the log, and what is open in them.
        self.shell = Shell(self)
        #: This interface's end of the runs: everything it draws is a message told through
        #: it, and everything it does to a run is a request asked through it. Attached as it
        #: mounts where none was handed over, through this machine's daemon.
        self._linked: Link | None = link
        #: Which of the workspace's hosts that is: "" for its own, which runs its flows one at
        #: a time, or `chat:<hex>` for one chat's -- every conversation is a host of its own,
        #: beside the flows and beside every other conversation.
        self._slot = ""
        #: The Ai-chan conversation the log screen follows, as `aichan.list` answers one, or
        #: None while it follows a workspace's own host or a chat's.
        self._ai: dict[str, Any] | None = None
        #: A new Ai-chan conversation set up on `/ai` and waiting for the first line said,
        #: which is its task and makes it, or None.
        self._ai_new: AiAsked | None = None
        #: The link whose messages are taken, which is the one attached to -- or None while
        #: this interface is moving from one host to another: what the one let go of still
        #: says on its way out is about runs nobody here is reading any more.
        self._hearing: Link | None = link
        #: The chat the next line typed carries on, by its id, as `/resume` or `/chat` went
        #: back to it, or None for a line that starts a conversation of its own.
        self._continuing: str | None = None
        #: How many times a chat has been gone back to: what a chat read off the screen
        #: checks, so that one gone to since is not undone by it.
        self._chat_opens = 0
        #: The lines said to a chat while the daemon is asked which host holds it, in the
        #: order typed, or None while it is not being asked.
        self._chat_looking: list[str] | None = None
        #: What `/env` named of a chat no host held yet, and that chat: opened once its host
        #: lists its envs, and forgotten where it is not carried on.
        self._env_wanted: tuple[str, str] | None = None
        #: Whether a flow is on the screen rather than this interface's chat: from the moment
        #: one is started or found running on the host attached to, until the chat is put
        #: back on it. The chat is what this opens on.
        self._flow_shown = False
        #: This interface's chat, once it has started: the host holding it, and its id. It
        #: goes on there while a flow is on the screen, and `/chat` comes back to it.
        self._chat_slot = ""
        self._chat_id = ""
        #: Where the chat on the screen is in its turn, as its host says it: `running`,
        #: `done`, or "" where the host attached to holds no chat.
        self._turn = ""
        #: What the chat's harness takes at its own prompt, as
        #: the host last said it, and of which host: asked as the chat starts and again after each
        #: turn, since a turn may have given it a skill or a command.
        self._natives: list[NativeCommand] = []
        self._natives_of = ""
        #: Whether that catalogue is all its harness lists, which it is once a turn was taken.
        self._listed = False
        #: The task of a chat this interface asked to start and has not yet seen start, which
        #: its host tells as said by the session that asked rather than by this link.
        self._mine = ""
        #: The epic the run in front of us writes, once it has one, or the chat the host
        #: attached to holds, by its id -- a chat is no epic, and its host names none: what
        #: a notice is told apart from the one on the screen by.
        self._epic_now = ""
        self._chat_now = ""
        #: What happened to the runs of every daemon reached worth telling, as each daemon
        #: tells it once mounted -- and the epics told of that have not been opened since,
        #: by name, which `/epics` marks.
        self._notices: Noticed | None = None
        self._unseen: set[str] = set()
        #: The environments the runs in front of us use, as the host's `envs` snapshot last
        #: said them, and how `/env` reaches them: through the link attached to then.
        self._opened_envs: list[dict[str, Any]] = []
        self._reach = Reach(
            # Late, since the link is attached later and moved between hosts after.
            lambda said: self._link.asked(said, seconds=_ENV_PATIENCE),
            lambda: self._opened_envs,
            self.show,
            lambda: self._chat_now or self._epic_now,
        )
        #: Who this interface is to the runs, as they named it: its client id and its name.
        self._me = ""
        self._named = ""
        #: Every frontend reading the runs, this one included, by client id: their names.
        self._frontends: dict[str, str] = {}
        #: Which `Outworlder` role is held by which frontend, as the runs last said.
        self._claims: dict[str, str] = {}
        #: The questions the runs are waiting on, oldest first, each saying whose it is.
        self._pending: list[dict[str, Any]] = []
        #: What has been said to the run and not taken yet, as the runs last said: the lines
        #: queued, and the ones put into a turn that the agent has not said it has.
        self._queued: list[dict[str, Any]] = []
        self._given: list[dict[str, Any]] = []
        #: The board a flow and a person share, as the runs last said it, or None for a run
        #: whose flow talks to nobody.
        self._boarded: BoardSeen | None = None
        #: Whether what the runs held when this arrived has all been told, so that what is
        #: told after it is happening now rather than being read back.
        self._live = False
        #: The lines typed here into the chat on the screen that its host has yet to tell
        #: of, oldest first: what it tells of them is not drawn a second time.
        self._typed: list[str] = []
        #: What the runs have said and the screen has not taken yet, oldest first, and
        #: whether the screen has been asked to take it.
        self._arriving = threading.Lock()
        self._arrived: deque[tuple[Link | None, dict[str, Any]]] = deque()
        self._draining = False
        #: Whether this interface is on its way out, so that the runs letting it go is not
        #: news to say.
        self._quitting = False
        #: The question whether to install hmz on a daemon's machine, while one is asked.
        self._installing: Installs | None = None
        #: Whose epics `/epics` lists: this machine's daemon until another is turned to.
        self._daemon = LOCAL_DAEMON
        #: The daemon of another machine and the workspace there whose host this follows,
        #: or None for this machine's: where every host is reached, until esc comes back.
        self._afar: tuple[str, str] | None = None
        #: Which host the link held is attached to, as `(slot, afar)`.
        self._linked_to: tuple[str, tuple[str, str] | None] = ("", None)
        #: And the Ai-chan conversation that host is, or None.
        self._linked_ai: dict[str, Any] | None = None
        #: Requests waiting to be asked, in order, on the one thread that asks them: a line
        #: typed twice is two lines in the order they were typed -- and moving to another host
        #: is one of them, so that what is asked after it is asked of that one.
        self._requests: queue.SimpleQueue[
            tuple[
                dict[str, Any],
                Callable[[dict[str, Any]], object] | None,
                Callable[[], object] | None,
                bool,
                Callable[[Exception], object] | None,
            ]
            | Callable[[], object]
            | None
        ] = queue.SimpleQueue()
        #: The run going now, or None: which is what `a flow is running` means here.
        self._run: _RunSeen | None = None
        #: And the last one that went, kept once it is over: its sessions are still drawn on
        #: the monitor, and what their environments are is what that run was given.
        self._seen_last: _RunSeen | None = None
        #: The runs somebody told to stop, which have said so already and are not `done`.
        self._halted: set[int] = set()
        #: And the ones forced, which go on unwinding but have nothing left to force.
        self._forcing: set[int] = set()
        #: Whether this interface has asked for a run to start and not yet heard it has, or
        #: that it was refused: what is typed meanwhile is said to the run it is starting.
        self._starting = False
        #: The questions this interface has answered and not yet heard were taken, which
        #: a line typed next does not answer again.
        self._answering: set[str] = set()
        #: The questions asked as a form, as they were asked, by question: what the form is
        #: drawn from, and what its answer is said back as.
        self._forms: dict[str, dict[str, Any]] = {}
        #: The faces a question of this run named, by hash, each with its title: what the
        #: epic view's Details lists.
        self._faces: dict[str, str] = {}
        #: What a form held when it was closed unanswered, by question, to open on again.
        self._drafts: dict[str, object] = {}
        #: The form up now, where one is.
        self._asking: Asks | None = None
        #: Where the web page shows an epic, as it was last worked out: the epic, the page.
        self._web = ("", "")
        #: Where each of those sessions works, as the run said as it opened it: the
        #: environment role it fills, the kind of machine, which one, and where on it.
        self._placed: dict[str, dict[str, Any]] = {}
        #: The runs as their records and the daemon's figures tell them: which is in front of
        #: us, what it has done so far and cost -- the right-hand column -- and the sessions it
        #: opened, kept once it is over since its transcripts are still on the screen and
        #: worth reading back.
        self._following = Followed()
        #: The flow calls going, as last told: the flow started and whatever it called.
        self._called: list[dict[str, Any]] = []
        #: The run in front of us as it started -- its flow, roles, params, budget, whether
        #: it is profiled -- and what it has spent against that budget, as last told: what
        #: the epic's page on the monitor reads.
        self._epic_as: dict[str, Any] = {}
        self._usage: dict[str, Any] = {}
        #: The task of the run in front of us, which `/btw` reads once, as part of a snapshot:
        #: it never reaches into a flow's conversations for context, because doing that would
        #: make the side question a turn of the flow. The same lock holds btw mode, since its
        #: thread reads it while the interface thread may leave it.
        self._flow_task = ""
        self._btw_lock = threading.Lock()
        #: Btw mode, while it is on: who it talks to and the side conversations it opened.
        self._btw: Btw | None = None
        #: Whether what a turn did on its way to an answer -- the tools it used, the thinking
        #: it did aloud, whatever it printed on its way past -- is shown, which the details
        #: switch on the first page of `/settings` turns, and which is read from what is
        #: remembered once that has been read. Off until somebody says otherwise, because a
        #: flow is watched to see where it has got to: what the agents said to each other and
        #: to you is that, and a tool row per file read is a transcript nobody is reading and
        #: the answer scrolled off the top of it.
        self._details = False
        #: Whether anybody is there to be asked, as the runs last said: `/afk` asks them to
        #: change it, and it outlives this interface. The first is every outworlder; the
        #: second is one outworlder set apart from it.
        self._afk = False
        self._afk_of: dict[str, bool] = {}
        #: The `Outworlder` roles of the run, in the order the flow declares them and then as
        #: any other first asks: one transcript apiece, and a stop on the ring each.
        self._outworlders: list[str] = []
        #: The last thing a turn answered with, and the last thing an agent stopped to ask:
        #: what the flow puts to the person is often exactly that -- a conversation says the
        #: agent's answer back to you to ask what next -- and a line already on the screen is
        #: not put there twice.
        self._last_answer = ""
        self._last_asked = ""
        #: The conversation that last answered, where it is one of the run in front of us.
        self._last_answer_in = ""
        #: Which conversation each question still waiting is part of, where it is one: what an
        #: agent stopped mid-turn to ask, and a conversation saying its answer back to ask what
        #: next. A line typed reading that conversation answers it.
        self._asked_in: dict[str, str] = {}
        #: Which transcript each question still waiting that is part of no conversation was
        #: put on, it being the one read as it was asked: a line typed there answers it, and
        #: one typed on another agent's is said to that agent rather than taken from it.
        self._shown_on: dict[str, str] = {}
        #: Who started the run in front of us, as `_by` says it, for its task put in its first
        #: conversation: "" where it was this interface.
        self._started_by = ""
        #: When something was last copied off the screen, so that the status line can say so
        #: for a moment: a clipboard is written to silently, and a gesture that says nothing
        #: is one nobody knows worked.
        self._copied = 0.0
        #: How many installed flows have a newer release, kept on the status line until none
        #: has, as the web keeps its badge: said once in the transcript is said to whoever
        #: was looking then.
        self._updates = 0
        #: Humanize, as the one object what the interface reads and writes on this machine
        #: goes through: the flows there are, the agents and accounts they run as, the runs
        #: already made here. Reached through the daemon, as the interface reaches everything
        #: of the runtime; the runs themselves are asked of through the link instead. A
        #: command line holds the same object, reached the short way.
        self.hmz = Hmz()
        #: Whether the working of each turn is shown, as this machine keeps it.
        self._details = self._opened_on.get("details") is True
        #: Which notices are told, and whether the system is told of them too: as this machine
        #: keeps them, read as this was made and again as `/settings` changes them.
        self._wanted = preferences(
            {"notifications": self._opened_on.get("notifications")}
        )
        #: The agent a chat started here talks to: the one this workspace remembers, or the
        #: first agent there is to talk to. So the first thing you say
        #: starts something rather than being told to pick a flow first: a flow is what you
        #: reach for once talking to one agent is not the shape of the work, and nobody knows
        #: that before they have said anything. Asked of the daemon as this is mounted.
        self._chat_runs: Runs | None = None
        #: What `$<name>` means in this chat where it names both a skill and a flow, and
        #: whether that is the settings file's or this chat's own;
        #: and this chat's own where it was set before the chat had started. The settings'
        #: is asked of the daemon as this is mounted.
        self._prefer: Prefer = "native"
        self._prefer_from = "settings"
        self._prefer_own: Prefer | None = None
        #: The flow to run and what each of its roles is given: the one this workspace last
        #: set up, held ready for `/flow` and a `$` line, whatever is on the screen.
        self._flow_named = flow or str(self._opened_on.get("flow") or "")
        #: What the flow declares, kept rather than read off the flow each time the line
        #: above the prompt is drawn: that means importing the flow, and this is drawn twice
        #: a second. None for a flow that will not load.
        self._declared: Declared | None = (
            declared_of(self._flow_named) if self._flow_named else None
        )
        # What this workspace last set it up with, as the daemon keeps it (`flows.get`). A
        # role nothing was remembered for falls back on what is installed here, which the
        # daemon is asked for as this is mounted (`_reads_here`).
        set_up = (
            self._remembered(self._flow_named) if self._flow_named else _Remembered()
        )
        remembered = dict(agents) if agents is not None else set_up.agents
        self._models: dict[str, Runs] = (
            settled(remembered, self._declared.agents)
            if self._declared is not None
            else remembered
        )
        #: Where each environment role is, as `-e` says it.
        self._envs: dict[str, str] = set_up.envs
        #: What the flow itself is set up with, for a flow that takes params at all: an
        #: instance of its model, or None. Read back from what this workspace last ran, so a
        #: flow of many params opens the way it was left.
        self._params: BaseModel | None = params or params_of(
            self._flow_named, set_up.params
        )
        #: What a run of it here may spend, or None for none yet. Beside the params and not
        #: inside them: it is a setting of the run rather than one of the flow's own.
        self._budget: Budget | None = budget_from(set_up.budget)
        #: Whether a run of it here profiles the flow's own Python, and the programs its
        #: agents start, as well as tracing them. Beside the budget, and remembered with it:
        #: like what a run may spend, each is a thing about a run of this flow rather than
        #: one of its params.
        self._profile_flow = set_up.profile_flow
        self._profile_environment = set_up.profile_environment
        #: The backup targets an epic of it here goes to, by name, or None for the defaults
        #: as it starts: chosen on `/flow`, and remembered with the budget per flow.
        self._backup = set_up.backup
        #: Where each agent's harness went in the run going, by its name: what the runtime it works
        #: on came to, which only the machine could say.
        self._harnessed: dict[str, str] = {}
        #: What has been typed here before, which the arrows walk. Read now rather than each
        #: time it is asked for: a run started here writes this project's own history into
        #: being, and what is being walked must not change under whoever is walking it.
        self.history = History()
        #: When each agent's turn started, for the line that closes it.
        self._began: dict[str, float] = {}
        #: What each transcript has to show: one per agent, under its name, and the
        #: interface's own under `_HOME`. Kept by name rather than by the
        #: object, since an agent's sessions come and go under it -- a Ralph loop opens one a
        #: turn -- and what is read is the agent rather than whichever of them is open.
        self._kept: dict[str, _Kept] = {}
        #: Which transcript is being read: what the screen shows, and which agent a typed
        #: line is said to. The interface's own until a run opens its first conversation,
        #: which is where that run lands.
        self._attached: str = _HOME
        #: When ctrl+c was last pressed, and how many times it has been pressed in a row, so
        #: that the second and third mean more than the first. `_AGAIN` is how long a press
        #: counts for.
        self._pressed = 0.0
        self._presses = 0
        #: A run that has been told to stop and has not finished unwinding. A third ctrl+c
        #: closes its conversations under whatever turn is still open, which is the only
        #: thing left that a key can do about a flow already on its way out.
        self._stopping: int | None = None
        #: The conversations with a turn open, by key, which are the only ones a typed line
        #: can go into: one written to a conversation between turns is answered on its own,
        #: outside the flow.
        self._working: set[str] = set()
        #: Whether the monitor draws the run as a list rather than as a graph, as `ctrl+t`
        #: last left it, and which agents it has opened out to their sessions.
        self._monitor_listed = False
        self._monitor_opened: set[str] = set()
        #: Why there is no run here for `/resume` to carry on, as it was last looked for, or
        #: "" where there is one or it has not been looked for yet. What the list goes by, and
        #: how many times it has been looked for, so that a slow look lands only if no later
        #: one has.
        self._no_resume = ""
        self._resume_looks = 0
        #: The commands the list was last worked out against, and what each was said to be
        #: for, with whether a flow could be chosen: what the offers and the keys are drawn
        #: from, compared at every redraw so that both change the moment what they are drawn
        #: from does, rather than at the next keystroke.
        self._standing: tuple[object, ...] = ()

    @property
    def settings(self) -> Any:
        """What this workspace was last set up to run, as the runtime reads it in this process.

        Read only where it is asked for: everything this interface opens on is the daemon's
        (`settings.get`, `flows.get`).
        """
        return self.hmz.settings

    def _kept_here(self) -> dict[str, Any]:
        """What this machine's daemon has written down for this workspace: `settings.get`."""
        return kept_here(str(self.hmz.workspace))

    def _chat_agent(
        self,
        kept: Mapping[str, Any] | None = None,
        agents: Mapping[str, tuple[Model, ...]] | None = None,
    ) -> Runs | None:
        """The agent a chat started here talks to, or None while there is none to talk to.

        Args:
          kept: What the daemon answered `settings.get` with just now, or None to ask it.
          agents: What the daemon answered is installed just now, or None to ask it.

        Returns:
          The one this workspace remembers for its chats, else the first agent there is to
          open on.
        """
        # As the daemon says now, not as it said when this opened: `/settings`, another
        # frontend and the last chat here all write it.
        if kept is None:
            kept = self._kept_here()
        remembered = read_back(kept.get("chat") or None)
        if isinstance(remembered, Runs):
            return remembered
        spare = opens_on(agents_here()[0] if agents is None else agents)
        return spare[0] if spare else None

    def _reads_here(self) -> None:
        """Asks the daemon what is installed here and what this workspace remembers.

        Once, as this is mounted: the agent a chat opens talking to, what `$<name>` prefers
        and the agent a role of the flow held ready falls back on.
        """
        kept = self._kept_here()
        agents, _ = agents_here()
        if self._declared is not None:
            self._models = settled(self._models, self._declared.agents, agents)
        self._chat_runs = self._chat_agent(kept, agents)
        if self._prefer_from == "settings":
            self._prefer = _prefer_of(kept)

    @property
    def _generation(self) -> int:
        """Which run is the one in front of us, as the runs number them, or 0 before any.

        A record of a run that has since been replaced is one about a run nobody is watching.
        """
        return self._following.run

    @property
    def _monitor(self) -> Figures:
        """What the run in front of us has done so far: what the right-hand column shows."""
        return self._following.figures

    @property
    def _seen(self) -> dict[str, Opened]:
        """That run's sessions, by the key each is read under, in the order they opened."""
        return self._following.seen

    @property
    def _named_by(self) -> tuple[str, ...]:
        """The agent roles somebody chooses an agent for, in the order the flow declares them.

        What a line about one says, and what every agent's transcript is named by. While a
        run goes, its own: another frontend may have started a flow this one never set up.
        For a flow that will not load, the roles something was remembered for.
        """
        if self._run is not None:
            return self._run.roles
        if self.chatting():
            return (_ASSISTANT,)
        return self._flow_roles()

    def _flow_roles(self) -> tuple[str, ...]:
        """The agent roles of the flow set up here, whatever is on the screen."""
        if self._declared is not None:
            return self._declared.roles
        return tuple(self._models)

    def _name_of(self, role: str) -> str:
        """What the agent filling one role is called, in the run going or the last one.

        Which is what its sessions are keyed by and what it is read as: the role is only the
        parameter it fills. The role itself where no run has said -- one set up here and not
        yet started, whose agent has no name until it is.
        """
        ran = self._run or self._seen_last
        return (ran.names.get(role) if ran is not None else None) or role

    def _role_named(self, agent: str) -> str:
        """The agent role one agent of the run going or the last one fills, or "" for none."""
        ran = self._run or self._seen_last
        names: Mapping[str, str] = ran.names if ran is not None else {}
        return next((role for role, name in names.items() if name == agent), "")

    def _agents_named(self) -> tuple[str, ...]:
        """Each agent role's agent as a line about it names it: by its name, then its role.

        By its name from the moment the run says it, which is before it has opened anything:
        the role is the parameter it fills, and stays the name only for a flow set up here
        and not yet started.
        """
        return tuple(
            role if (name := self._name_of(role)) == role else f"{name}{_DOT}{role}"
            for role in self._named_by
        )

    def _runs_as(self, agent: str) -> str:
        """What one agent runs, behind the role it fills: what its box says under its name."""
        role = self._role_named(agent) or agent
        return _DOT.join(
            part
            for part in (role if role != agent else "", self._runs_of(role).spec)
            if part
        )

    def _runs_of(self, role: str) -> Runs:
        """What one agent role runs: as the run going was started with, or as set up here."""
        if self._run is not None:
            said = self._run.agents.get(role, "")
            return read_back(said) or Runs(said)
        if self.chatting():
            return self._chat_runs or Runs("")
        return self._models.get(role, Runs(""))

    def _in_order(self) -> list[Runs]:
        """What each agent role runs, in the order the flow declares them."""
        return [self._runs_of(role) for role in self._named_by]

    def compose(self) -> ComposeResult:
        """The transcript, the offers, the editor, the status; a zone either side; the keys.

        Nothing sits beside the log until it is asked for: a zone is closed, and takes no
        column, until a view is opened in it, so that a transcript read on its own has the
        whole width. What the flow is doing is on the monitor, which is gone up to when it
        is wanted.
        """
        with Horizontal(id="zones"):
            yield Zone(id="navigator")
            with Vertical(id="work"):
                yield Transcript(id="transcript")
                yield Choices(id="offers")
                # Both sides of the same block, right on top of the editor: what is waiting
                # to go on the left, what it would be going to on the right. Read from the
                # bottom up -- the last thing typed and the running total sit on the row
                # above the rule.
                with Horizontal(id="pinned"):
                    yield Static(id="queued")
                    yield Static(id="above")
                yield Static(id="rule-above", classes="rule")
                with Horizontal(id="prompt"):
                    yield Static(_YOURS, id="caret")
                    yield Editor(id="editor", show_line_numbers=False)
                yield Static(id="rule-below", classes="rule")
                yield Static(id="status")
            yield Zone(id="context")
        yield Hints(id="hints")

    def on_mount(self) -> None:
        """Says what this understands, then waits to be told something."""
        # Everything printed anywhere under this process lands in the transcript, which is what
        # makes a flow watchable: a session tees each agent's streams to ours as they arrive.
        self.begin_capture_print(self)
        self._welcome()
        # Which of Ai-chan's conversations are pinned and unread, as this person left them.
        ai_kept.remembers()
        # Reached now rather than as this was made, so that nothing the runs say arrives
        # before there is a screen to say it on: through this machine's daemon where no link
        # was handed over, and the run so far first however they are reached.
        if self._linked is None:
            self._linked = self._reaches("")
        self._hearing = self._linked
        self._me = self._linked.client
        self._linked.heard(self._hears(self._linked))
        self._reads_here()
        threading.Thread(
            target=self._requested, daemon=True, name="humanize-requests"
        ).start()
        # The flows a `$` or `/flow` offers, read off the loop before the first is typed.
        threading.Thread(target=flow_names, daemon=True, name="flows-offered").start()
        self._draw()
        self.shell.starts()
        self.set_interval(_REFRESH, self._draw)
        self.set_interval(_REFRESH, self._asks_to_install)
        self._asks_what_runs()
        self._asks_about_reports()
        self._freshens_flows()
        self._looks_for_resume()
        threading.Thread(
            target=self._tells_of_releases, daemon=True, name="humanize-releases"
        ).start()
        self._notices = Noticed(
            self._hears_notice,
            local,
            lambda name: remotes().client(name),
            reached,
        )
        self._notices.start()
        # The editor is the only thing to type at, so it is the only thing that takes focus:
        # a transcript or a list that could hold it would swallow the keystrokes meant for it.
        for elsewhere in self.query("#transcript, #offers"):
            elsewhere.can_focus = False
        self.query_one(Editor).focus()

    @property
    def _link(self) -> Link:
        """This interface's end of the runs, which it holds from the moment it is mounted.

        Raises:
          RuntimeError: If it is asked for before then.
        """
        if self._linked is None:
            raise RuntimeError("cannot access runs before the interface is mounted")
        return self._linked

    def _hears(self, link: Link) -> Callable[[dict[str, Any]], None]:
        """What takes the messages of one link: each one, as long as it is the one heard."""
        return lambda message: self._told(message, link)

    def _relinks(self, slot: str) -> None:
        """Moves this interface onto another of the workspace's hosts, and reads it from the top.

        Which is what a conversation of its own is: every chat is a host of its own, so that a
        new one is a new host and going back to one is going back to its host. The one let go
        of goes on without this interface -- a flow for whoever else reads it, a chat until
        nobody has looked at it for a while, when it folds away -- and nothing it said is kept
        here: what is drawn is the host attached to now, told afresh, as it is to an interface
        just opened on it. Of the workspace followed on another daemon, while one is.

        Args:
          slot: Which host: "" for the workspace's own, `chat:<hex>` for one chat's.
        """
        self._moves(slot, self._afar)

    def _moves(
        self,
        slot: str,
        afar: tuple[str, str] | None,
        start: dict[str, Any] | None = None,
        ai: dict[str, Any] | None = None,
    ) -> None:
        """Moves this interface onto a host of this workspace, or of one on another daemon.

        Forgotten at once, so that what is done next -- a line typed, a flow started -- is
        done against the host it goes to; reached on the one thread that asks the runs
        anything, so that it is reached before whatever is asked of it after.

        Args:
          slot: Which host: "" for the workspace's own, `chat:<hex>` for one chat's, `ai:<hex>`
            for an Ai-chan conversation's.
          afar: The daemon of another machine and its workspace, or None for this one's.
          start: What to start there once it is reached, as `epic.start` takes it, or None.
          ai: The Ai-chan conversation whose host it is, as `aichan.list` answers one, or None
            for a host that is no conversation's -- which is leaving the one followed.
        """
        self._hearing = None
        self._forgets()
        self._slot, self._afar = slot, afar
        self._ai, self._ai_new = ai, None
        # Of the workspace of the conversation's host, which for the scope `daemon` is none of
        # this machine's projects.
        self._requests.put(lambda: self._reattaches(slot, afar, start, ai))

    def _reattaches(
        self,
        slot: str,
        afar: tuple[str, str] | None,
        start: dict[str, Any] | None,
        ai: dict[str, Any] | None = None,
    ) -> None:
        """Lets go of the host attached to for another, on the thread that asks the runs.

        Args:
          slot: Which host: "" for the workspace's own, `chat:<hex>` for one chat's.
          afar: The daemon of another machine and its workspace, or None for this one's.
          start: What to start there once it is reached, or None.
          ai: The Ai-chan conversation whose host it is, or None.
        """
        was = self._linked
        # Of the workspace of the conversation's host, which for the scope `daemon` is none of
        # this machine's projects.
        there = str(ai["workspace"]) if ai is not None else ""
        try:
            link = self._reaches(slot, afar, there)
        except Exception as why:  # noqa: BLE001 -- a host that will not come up is said
            self._hearing = was
            # Back on the host still attached to, unless it was moved on again meanwhile.
            if (self._slot, self._afar) == (slot, afar):
                self._slot, self._afar = self._linked_to
                self._ai = self._linked_ai
            self._on_screen(self.show, f"hmz: {why}", "red")
            return
        self._linked_to, self._linked_ai = (slot, afar), ai
        self._linked = self._hearing = link
        self._me = link.client
        link.heard(self._hears(link))
        if was is not None:
            was.close()
        if self._quitting:
            # Gone while it was being reached, which nothing else is left to let go of.
            link.close()
        elif start is not None:
            self._on_screen(self._starts_there, start)

    def _starts_there(self, start: dict[str, Any]) -> None:
        """Starts an epic set up on another daemon, on the host just reached there."""
        self._starting = True
        self._asks("start", refused=self._not_started, **start)
        self._draw()

    def _reaches(
        self, slot: str, afar: tuple[str, str] | None = None, there: str = ""
    ) -> Link:
        """This interface's end of one of the workspace's hosts, through the daemon holding it.

        This machine's, which starts one where none is; or that of another machine, over the
        session it is reached by.

        Args:
          slot: Which host: "" for the workspace's own, `chat:<hex>` for one chat's.
          afar: The daemon of another machine and its workspace, or None for this one's.
          there: The workspace of this machine the host is of, or "" for this one.

        Returns:
          The link, attached as an interface.
        """
        if afar is not None:
            from hmz.reach.link import remote

            return remote(remotes(), afar[0], afar[1], slot, figures=True)
        from hmz.reach.local import attach

        return attach(
            "tui", workspace=there or self.hmz.workspace, slot=slot, figures=True
        )

    def leaves_afar(self) -> bool:
        """Comes back from an epic followed on another daemon, for esc: to its list of epics.

        The epic goes on there. Answers whether there was one to come back from.
        """
        if self._afar is None:
            return False
        self._moves("", None)
        self.action_epics()
        return True

    def _forgets(self) -> None:
        """Forgets everything one host said, for another to say how its own runs stand.

        Everything that is about runs rather than about this interface: the run in front of
        us and the last one, their transcripts and the screen they were read on, the questions
        and the lines waiting, who else reads them. What is set up to run is this interface's
        own, and stays.
        """
        self._close_btw()
        self._following = Followed()
        self._me = self._named = ""
        self._frontends, self._claims = {}, {}
        self._pending, self._queued, self._given = [], [], []
        self._boarded = None
        self._opened_envs = []
        self._reach.moved()
        self._live = self._starting = self._afk = False
        self._typed = []
        self._run = self._seen_last = self._stopping = None
        self._halted, self._forcing, self._answering = set(), set(), set()
        if (sheet := self._asking) is not None:
            self._asking = None
            self._closes_form(sheet)
        self._forms, self._drafts, self._web = {}, {}, ("", "")
        self._faces = {}
        self._working, self._monitor_opened = set(), set()
        self._placed, self._harnessed, self._began = {}, {}, {}
        self._called, self._outworlders = [], []
        self._epic_as, self._usage, self._afk_of = {}, {}, {}
        self._asked_in, self._shown_on = {}, {}
        self._last_answer = self._last_asked = self._last_answer_in = ""
        self._started_by = self._epic_now = self._chat_now = ""
        self._continuing = None
        self._turn = ""
        with self._btw_lock:
            self._flow_task = ""
        self._presses = 0
        self._kept = {}
        self._attached = _HOME
        self.query_one("#transcript", Transcript).clear()
        self._welcome()

    @work
    async def _asks_what_runs(self) -> None:
        """Asks each backend here what it runs, for the account nobody chose, where it is due.

        Only the ones never asked or asked too long ago: what a CLI runs is kept, and this is
        the first filling of it -- the moment before that, there is nothing to offer at any
        of the sheets and nothing to open talking to -- and the refilling of one a vendor has
        since moved under.

        In the background and one at a time, because asking means starting a coding agent,
        or reaching the endpoint an account points one at: a prompt cannot wait on either, and
        six at once is six of them. A backend that will not answer is left alone rather than
        retried -- the `check again` button under its models is what asks again.

        All of it of this machine's daemon: `flows.backends` for when each was last asked,
        `accounts.models` to ask one. A daemon asks the stale ones itself as it starts, so each
        is looked at again just before it is asked, and one the daemon has asked in the
        meantime is only read.
        """
        import asyncio

        def asked() -> dict[str, str]:
            """When each installed CLI last said what it runs as the account nobody chose."""
            said = cast("dict[str, Any]", _rpc(LOCAL_DAEMON, "flows.backends") or {})
            clis = cast("dict[str, dict[str, Any]]", said.get("clis") or {})

            def own(held: dict[str, Any]) -> str:
                accounts = cast("list[dict[str, Any]]", held.get("accounts") or [])
                return next(
                    (
                        str(one.get("asked") or "")
                        for one in accounts
                        if one.get("name") == ""
                    ),
                    "",
                )

            return {cli: own(held) for cli, held in clis.items()}

        from hmz.coganchor.models import overdue

        try:
            due = [
                cli
                for cli, when in (await asyncio.to_thread(asked)).items()
                if overdue(when)
            ]
        except _UNREACHED as why:
            self.log(f"failed to read which backends report their models: {why}")
            return
        for backend in due:
            try:
                if overdue((await asyncio.to_thread(asked)).get(backend, "")):
                    await asyncio.to_thread(
                        _rpc,
                        LOCAL_DAEMON,
                        "accounts.models",
                        {"cli": backend, "name": ""},
                        writes=True,
                    )
            except _UNREACHED as why:
                # Not raised at whoever opened the interface: nobody asked for this, and a
                # backend that will not answer is one to ask again from the models.
                self.log(f"{backend} failed to report available models: {why}")
                continue
            # Which may be the first model there is to open on, for an interface that opened
            # with nothing installed to talk to.
            agents, _ = await asyncio.to_thread(agents_here)
            if self._declared is not None:
                self._models = settled(self._models, self._declared.agents, agents)
            if self._chat_runs is None:
                self._chat_runs = await asyncio.to_thread(
                    self._chat_agent, None, agents
                )
            self._draw()

    @work
    async def _freshens_flows(self) -> None:
        """Takes what each flowverse says now, quietly, and says what has a newer version.

        A flowverse is somebody else's repository or archive, and one only ever fetched again
        when somebody thinks to press a key is one that is months behind by the time anybody
        notices. Every start is the moment to do it, and often enough that the versions
        offered are the versions there are. Only the flowverses: what is installed out of them
        stays as it was installed, so a run is never somebody else's newer version by surprise
        -- and a fetch, touching nothing a flow runs from, is as safe under a running flow as
        beside one.

        In the background and one at a time, the way the backends are asked what they run: a
        fetch is a network round trip, and a prompt that waited on one would open late on a
        slow connection and not at all on a machine with no network. One that failed goes to
        the log, and what was fetched last time goes on being what is offered.

        Every one fetched from somewhere, whether or not it has ever been fetched: `official`
        on a machine Humanize was installed on this morning is a list of flows to install that
        nobody can see until this lands -- and one read where it stands on this machine too,
        whose flow-refs' repositories may have been tagged since. Not one somebody has written
        into: a fetch resets the clone to what the repository says now, which is a fair thing
        to do on a key somebody pressed and not behind them.

        Once they are in, every installed flow whose flowverse lists a newer version is said,
        once, in the transcript -- which version, and where it is updated from.

        All of it of this machine's daemon, for the flowverses of the machine and the ones the
        flowverse-refs of the workspace it runs in name: `flowverses.list` for which there are,
        `flowverses.fetch` for each, and `flowverses.get` either side of a fetch for whether it
        brought anything down.
        """
        import asyncio

        here = {"workspace": str(Path.cwd())}

        def index(name: str) -> object:
            """What one flowverse lists, or None where it would not say."""
            try:
                return _rpc(LOCAL_DAEMON, "flowverses.get", {"name": name, **here})
            except _UNREACHED:
                return None

        try:
            verses = cast(
                "dict[str, Any]",
                await asyncio.to_thread(_rpc, LOCAL_DAEMON, "flowverses.list", here)
                or {},
            )
        except _UNREACHED as why:
            self.log(f"failed to read the flowverses: {why}")
            return
        for one in cast("list[dict[str, Any]]", verses.get("verses") or []):
            name = str(one.get("name") or "")
            if not one.get("url") or (one.get("fetched") and one.get("edited")):
                continue
            was = await asyncio.to_thread(index, name)
            try:
                await asyncio.to_thread(
                    _rpc,
                    LOCAL_DAEMON,
                    "flowverses.fetch",
                    {"name": name, **here},
                    writes=True,
                    seconds=_FETCHING,
                )
            except _UNREACHED as why:
                # Not raised at whoever opened the interface: nobody asked for this, and what
                # was fetched last time is still there to install from.
                self.log(f"failed to update flowverse {name}: {why}")
                continue
            if await asyncio.to_thread(index, name) != was:
                # Something came down, so the menus holding what the flowverse listed before
                # it are holding a list that is out of date.
                self._flows_changed()
        newer = await self._counts_updates()
        if newer:
            listed = ", ".join(
                f"{one.get('flow')} {one.get('from')} \N{UPWARDS ARROW} {one.get('to')}"
                for one in newer
            )
            said = t(
                "Flow updates available: {listed}; install them from `/flow`.",
                listed=escape(listed),
            )
            self.show(f"[dim]{said}[/dim]")

    async def _counts_updates(self) -> list[dict[str, Any]]:
        """Counts the installed flows with a newer version, for the status line, and answers.

        Each as `flowverses.list` of this machine's daemon answers it for the workspace the
        interface runs in: `flow`, `from`, `to`.
        """
        import asyncio

        try:
            listed = await asyncio.to_thread(
                _rpc,
                LOCAL_DAEMON,
                "flowverses.list",
                {"workspace": str(Path.cwd())},
            )
        except _UNREACHED as why:
            self.log(f"failed to read flowverses for updates: {why}")
            return []
        newer = cast(
            "list[dict[str, Any]]",
            cast("dict[str, Any]", listed or {}).get("updates") or [],
        )
        self._updates = len(newer)
        return newer

    @work(group="updates", exclusive=True)
    async def _recounts_updates(self) -> None:
        """Counts them again, once one may have been updated or uninstalled."""
        await self._counts_updates()

    def _flows_changed(self) -> None:
        """Tells whatever is drawn that the flows and flowverses are not the ones it read.

        A sheet that lists flows reads them once and holds the list. That is right while
        nothing underneath changes and wrong the moment a fetch or an install lands: a version
        that arrived is one the menu does not offer, and an update it does not mark.

        Every sheet on the stack rather than the one on top: a fetch lands where it lands, and
        the menu underneath is the one somebody comes back to.
        """
        for screen in self.screen_stack:
            if isinstance(screen, Lists):
                screen.reread()
        self._recounts_updates()
        # And whether the last run here is of a flow that can be picked up, which is a
        # question about a flow.
        self._looks_for_resume()

    def _tells_of_releases(self) -> None:
        """Says, once, that a newer release of Humanize is out, as this machine's daemon knows it.

        The daemon asks PyPI where what it keeps has got old, as it starts and a day at a time
        after, and says what it last learned as `newer` in every `session.hello`. One that has
        only just started may not have heard back yet, so where it says nothing it is asked
        once more, after the time PyPI is given to answer.

        On a thread of its own, which is what waiting for that holds up.
        """
        newer = _newer()
        if not newer:
            time.sleep(_HEARD)
            newer = _newer()
        # Closed before the daemon said, which leaves nobody to say it to.
        with contextlib.suppress(RuntimeError):
            if newer:
                self.call_from_thread(
                    self._says,
                    t(
                        "hmz {version} is out; run `hmz update` to update.",
                        version=newer,
                    ),
                )

    def _welcome(self) -> None:
        """The box this opens with: what this is, and how to begin.

        The description is the one the package was built with rather than a second copy of
        it, so the sentence this answers to is the sentence it was published under.

        What is set up to run is not in it, nor is where it would run. Those are on the lines
        round the editor, where they are redrawn twice a second, and a second copy of either
        here could only be the copy that was true when the interface opened -- the transcript
        is append-only, so a line written into it is a line about the moment it was written.

        Its title rides in the top border and it is ruled heavy and square, as the mark is
        drawn, which is the one boxed thing on the screen: everything after it is text down
        the terminal. Drawn as a panel
        rather than as lines of rules, so that every side of it is measured against the same
        width at the moment it is rendered -- lines written to a width guessed before the
        screen was laid out come out of the transcript split down the right-hand edge. And
        it is only as wide as what is in it: a box ruled the whole way across an empty screen
        is mostly rule, and nothing in it is wider than the name drawn across the top.
        """
        from importlib.metadata import metadata, version

        self._into(
            None,
            Panel(
                Group(
                    self._banner(),
                    Text(""),
                    Text(str(metadata("hmz")["Summary"] or "")),
                ),
                # Room around it, above and below and at both ends: the name drawn large is
                # the first thing on the screen and reads as cramped without any.
                padding=(1, 4),
                box=HEAVY,
                border_style="dim",
                title=f"[dim]Humanize v{version('hmz')}[/dim]",
                title_align="left",
                expand=False,
            ),
            shrink=False,
        )

    def _banner(self) -> Text:
        """The mark, and the name beside it.

        Returns:
          The H drawn in cells with its dot in the mark's green, and the name set in capitals
          beside its foot -- the mark alone where the terminal is too narrow for both, since a
          banner that wrapped would be worse than a smaller one.
        """
        name = "H U M A N I Z E"
        beside = self.size.width - 10 >= len(humanfia.MARK[0]) + 3 + len(name)
        drawn = Text(no_wrap=True)
        for at, row in enumerate(humanfia.MARK):
            # The dot is the last four columns of the first two rows: green, and the only
            # green on the screen.
            dotted = at < 2  # noqa: PLR2004
            drawn.append(row[:12] if dotted else row, style="bold")
            if dotted:
                drawn.append(row[12:], style=f"bold {humanfia.DARK['green']}")
            if at == len(humanfia.MARK) - 1 and beside:
                drawn.append(f"   {name}", style="bold")
            drawn.append("\n" if at < len(humanfia.MARK) - 1 else "")
        return drawn

    def on_print(self, event: events.Print) -> None:
        """Puts something printed under this process into the transcript, as a barred block.

        Where the runs are held in this process, which is where what a flow prints lands; a
        host apart from it says what is printed there as a `printed` message instead, which
        lands in the same place.

        Args:
          event: What was printed.
        """
        self._prints(event.text)

    def _prints(self, text: str) -> None:
        """Puts something printed where the runs are into the transcript, as a barred block.

        Output is barred rather than indented because that is what opencode does with it:
        a command and what it said are one block, set apart from the words around them.

        Only with details on. What a backend writes on its way past is the working rather
        than the answer -- the same thing its tool rows and its thinking are -- and a flow
        watched to see where it has got to is one where all of that is in the way. The raw
        line is still retained in the bounded `/btw` snapshot when details are off.

        Args:
          text: What was printed.
        """
        # Flow-owned progress (for example, a Ralph round counter) is useful to `/btw` even
        # when details keep it out of the visible transcript.
        self._following.printed(text)
        if text.strip() and self._details:
            for line in _escaped(text.rstrip("\n")):
                self.show(f"[dim]  {_CAME_BACK}  {line}[/]")

    def on_text_selected(self) -> None:
        """Puts what was just selected with the mouse on the clipboard.

        Letting go of a selection is the whole gesture. The interface has the mouse -- it is
        drawing the highlight itself, the terminal never having been told a drag was going on
        -- so a selection nobody copied is one that goes nowhere.

        What is copied is the text the transcript was written as rather than the screen: a
        line that took four rows comes back as the line, without the breaks the width put in
        it and without the spaces that padded each row out to the edge.
        """
        self.copied(self.screen.get_selected_text() or "")

    def copied(self, text: str) -> None:
        """Puts something on the clipboard, and says on the status line that it went.

        By the escape a terminal takes for its clipboard, which is the only way to reach the
        clipboard of the machine somebody is sitting at while the interface runs on another
        one. Nothing else about it is ours: a terminal that will not take the escape is one to
        turn it on in, and holding shift while dragging is what every terminal keeps for
        itself.

        Args:
          text: What to copy, and "" for a gesture that came to nothing -- a click that
            landed on no text, an empty selection -- which is not a thing to say happened.
        """
        if not text:
            return
        self.copy_to_clipboard(text)
        self._copied = time.monotonic()
        self._draw()

    def _said_by_you(
        self, text: str, whose: str = "", by: str = "", *, shared: bool = False
    ) -> None:
        """Puts something you said in the transcript, behind the `❯` Claude Code marks it with.

        Args:
          text: What was said.
          whose: The agent it was put to, where it went to one -- so that it lands on that
            agent's transcript, as everything else that agent says does. A word put into a
            turn is part of that conversation, and would otherwise be on whichever screen
            happened to be up when the agent took it. "" for
            a line that went to nobody in particular: a command, the task that starts a flow,
            a line a flow that ended never took.
          by: Who said it, as `_by` says it, where it was another frontend rather than you.
          shared: Whether it goes on the one being read as well; see `_into`.
        """
        # What is read next starts its own part.
        self._keeping(whose or None).packed = False
        if text.startswith("!") and not by and self.chatting():
            # A shell command run for the chat, drawn as a shell draws one: dim, behind its
            # sigil rather than the prompt.
            for line in ("", *(f"[dim]{one}[/]" for one in _escaped(text))):
                self._into(whose or None, line, shared=shared)
            return
        said = escape(text).splitlines() or [""]
        # The first line on its own where who said it is put after it; see `_escaped`.
        first = f"{(_escaped(text) or [''])[0]}[dim]{escape(by)}[/]" if by else said[0]
        for line in (
            "",
            f"[dim]{_YOURS}[/] {first}",
            *(f"  {one}" for one in said[1:]),
        ):
            self._into(whose or None, line, shared=shared)

    def _by(self, said: Mapping[str, Any]) -> str:
        """Who said something the runs were told, where it was not this interface.

        Args:
          said: What the runs said of it, naming the frontend by `client` and `by`.

        Returns:
          ` · by <name>`, or "" for this interface's own and for one nobody said.
        """
        client = str(said.get("client") or "")
        if not client or client == self._me:
            return ""
        # Nor this interface by the name it goes by, as it was attached before: a chat gone
        # back to is told from its start, its first lines said by this interface's last link.
        if said.get("by") and said.get("by") == self._named:
            return ""
        return f"{_DOT}by {said.get('by') or self._frontends.get(client, client)}"

    def show(self, text: str, style: str = "") -> None:
        """Puts a line in the transcript, on whichever one is being read.

        The interface's own lines go where you are looking: what you typed, what a command
        came back with, what went wrong. They are nobody's transcript in particular, and one
        that dropped them would be a screen where half of what you did never happened.

        Args:
          text: What to show, taken as markup when no style is given and as plain text
            otherwise -- so that a bracket an agent wrote stays a bracket.
          style: How to show it, as a Rich style, or "" to show it as it is.
        """
        body = text if style == "" else f"[{style}]{escape(text)}[/{style}]"
        self._into(None, body)
        # And under the graph, where the monitor is what is on the screen: a command typed
        # there answers there, rather than on a log nobody is looking at.
        for up in self.screen_stack:
            if isinstance(up, Monitoring):
                up.says(body)

    def _into(
        self,
        whose: str | None,
        content: object,
        *,
        shrink: bool = True,
        shared: bool = False,
    ) -> None:
        """Keeps something on the transcripts it belongs on, and draws it if one is read.

        A conversation's line goes on two: that conversation's own and its agent's, which is
        what makes stepping onto a conversation a transcript of it rather than the screen
        carrying on. An outworlder's goes on its own, and on the one being read where it is
        something the person is asked rather than part of any conversation: there is no
        transcript every agent appears on to host it, and a question nobody sees is a run
        waiting on nobody.

        Args:
          whose: The transcript it is from -- a conversation, an agent, an outworlder, as
            `_now_reading` names them -- or None for the interface's own, which belongs to
            whichever transcript is being read, since that is the one it was said over.
          content: What to draw, as markup or as something Rich renders.
          shrink: Whether to draw it to fit.
          shared: Whether it goes on the one being read as well, where that is not one of
            them already.
        """
        if not whose:
            where = [self._attached]
        else:
            agent = self._agent_of(whose)
            where = [*([agent] if agent and agent != whose else []), whose]
            if shared and self._attached not in where:
                where.append(self._attached)
        for one in where:
            self._writes(one, _Shown(content, shrink))

    @staticmethod
    def _agent_of(key: str) -> str:
        """The agent a transcript is of: its own for a conversation's, "" for the rest.

        Args:
          key: The transcript, as `_now_reading` names them.

        Returns:
          The agent's name for an agent's or a conversation's, and "" for the interface's own
          and for an outworlder's, neither of which is any agent's.
        """
        if key.startswith(_OUTWORLDER):
            return ""
        return key.partition("/")[0]

    @staticmethod
    def _titled(key: str) -> str:
        """What a transcript is called where it is named: an agent, a conversation, and so on.

        Args:
          key: The transcript, as `_now_reading` names them.

        Returns:
          Its name as it is read.
        """
        if key.startswith(_OUTWORLDER):
            return t("outworlder {role}", role=key.removeprefix(_OUTWORLDER))
        agent, _, count = key.partition("/")
        if not count:
            return short(agent)
        return f"{short(agent)}{_DOT}{t('conversation {n}', n=count)}"

    def _view_kind(self) -> str:
        """Which kind of view is in front of the person, which is what a command works in.

        Returns:
          `monitor` where the run is drawn, `home` on the interface's own transcript,
          `outworlder` on what one outworlder asks, and `session` on one agent's or one of its
          conversations'.
        """
        screen = self.screen
        if screen.id == "monitor" or type(screen).__name__.startswith("Monitor"):
            return "monitor"
        if self._attached == _HOME:
            return "home"
        if self._attached.startswith(_OUTWORLDER):
            return "outworlder"
        return "session"

    def _writes(self, whose: str, shown: _Shown) -> None:
        """Puts one line on one transcript, and on the screen where that one is read.

        Args:
          whose: Which transcript, as `_keeping` names them.
          shown: The line.
        """
        kept = self._keeping(whose)
        kept.lines.append(shown)
        if whose == self._attached:
            self.query_one("#transcript", Transcript).write(
                shown.content, shrink=shown.shrink
            )
        else:
            kept.unread = True  # and the line above the prompt says so until it is read

    def _keeping(self, whose: str | None) -> _Kept:
        """What is kept of one transcript, opening one the first time.

        Args:
          whose: The agent it is of, or `_HOME` for the interface's own. None means
            the one being read, which is what the interface's own lines are said over.

        Returns:
          What it has to show, which is what stepping onto it draws.
        """
        key = self._attached if whose is None else whose
        if (kept := self._kept.get(key)) is not None:
            return kept
        kept = self._kept[key] = _Kept()
        # The oldest go first, a conversation's before an agent's, and never the one being
        # read, the interface's own, or the one just opened: a machine that has run
        # twenty flows would otherwise keep every agent of all of them, and a loop that opens
        # a conversation a turn would otherwise push its own agent's transcript out.
        over = len(self._kept) - _KEPT
        dropping = sorted(
            (one for one in self._kept if one not in (_HOME, key, self._attached)),
            key=lambda one: "/" not in one,
        )
        for gone in dropping[: max(over, 0)]:
            del self._kept[gone]
        return kept

    def _conversations(self) -> list[str]:
        """Every conversation the flow has open, in the order the flow takes its agents.

        The person is not among them: they are an agent a flow talks to rather than one it
        drives, and the conversation with them is this prompt.

        Returns:
          Their keys, agents in the order the flow takes them and each of their conversations
          oldest first -- and none once the run is over, there being nothing left to say to.
        """
        return self._driven() if self._run is not None else []

    def _driven(self) -> list[str]:
        """The conversations there are transcripts of, which are the run's or the last run's.

        The last run's once it is over, because its transcripts are still on the screen and
        still worth reading back: a run that ended is the one somebody wants to look at.
        Nothing that asks this can mistake one for a flow that is running -- what is working
        is asked of the conversations, and there are none of those once a run is over.

        Returns:
          One key per session opened, oldest first.
        """
        return list(self._seen)

    def _of(self, agent: str) -> list[str]:
        """Every session one agent has opened, by its name, oldest first."""
        return [key for key, seen in list(self._seen.items()) if seen.agent == agent]

    def _reading(self) -> str | None:
        """The conversation being read, where an agent or one of its conversations is.

        Returns:
          The conversation read, the newest of the agent read, or None on the interface's own
          transcript, on an outworlder's, and for one whose flow is over -- the transcript
          stays up either way, there being nothing to say to it.
        """
        if "/" in self._attached:
            return self._attached if self._attached in self._seen else None
        held = self._of(self._agent_of(self._attached)) if self._attached else []
        return held[-1] if held else None

    def _now_reading(self, whose: str) -> None:
        """Reads one of the transcripts there are, drawing it from the top.

        From the top, and not by carrying on where the screen was: what an agent has done is
        that agent's transcript, and a screen that only appended would be every agent's lines
        shuffled into one another. Stepping between an agent's own conversations is not this
        -- they are all one transcript, so a loop that opens one a turn goes on down the same
        screen rather than replacing it.

        Args:
          whose: Which transcript: `""` for the interface's own, which is only ever gone
            back to as a run starts, `<agent>` for one agent and all of its conversations, by
            its name, `<agent>/<n>` for the n-th conversation that agent opened, counting from
            one, and `outworlder:<role>` for what one outworlder asks.
        """
        if whose == self._attached:
            return  # already the one on the screen, so nothing has happened
        self._attached = whose
        kept = self._keeping(whose)
        kept.unread = False
        shown = self.query_one("#transcript", Transcript)
        shown.clear()
        held = len(self._of(whose)) if self._agent_of(whose) == whose else 0
        name = escape(self._titled(whose))
        named = (
            t("Reading {name} · {n} conversations", name=name, n=held)
            if held > 1
            else t("Reading {name}", name=name)
        )
        # Not in a chat, which is one conversation read as one, whoever's turn it is.
        if not self.chatting():
            shown.write(
                f"[dim]{_RULE} {named if whose else t('That flow has gone')} {_RULE}[/]"
            )
        for line in kept.lines:
            shown.write(line.content, shrink=line.shrink)

    def _unread(self, whose: str) -> bool:
        """Whether one transcript has something on it nobody has looked at.

        Args:
          whose: Which one, as `_keeping` names them.

        Returns:
          True if it has said something since it was last read.
        """
        kept = self._kept.get(whose)
        return kept is not None and kept.unread

    def _held(self) -> list[Held]:
        """How many conversations each of the flow's roles has, and which one is being read.

        Returns:
          One per agent role, in the order the flow declares them -- and nothing at all with
          no flow run, which is a line about what is set up rather than about what it is
          doing.
        """
        if not self._driven():
            return []
        # A chat is its one conversation, always the one read: nothing to mark it out by.
        chat = self.chatting()
        held: list[Held] = []
        for role in self._named_by:
            agent = self._name_of(role)
            keys = self._of(agent)
            held.append(
                Held(
                    many=len(keys),
                    reading=not chat and agent == self._agent_of(self._attached),
                    unread=not chat and self._unread(agent),
                    working=any(key in self._working for key in keys),
                )
            )
        return held

    def action_attach_next(self) -> None:
        """Reads the next view round the ring, which is what shift+tab is for."""
        self._attach_by(1)

    def action_attach_previous(self) -> None:
        """Reads the one before it, which is what tab is for."""
        self._attach_by(-1)

    def _ring(self) -> list[str]:
        """What shift+tab steps round: the conversations running, then the outworlders.

        The conversations with a turn open rather than every one the flow has opened: with
        ten agents going, what somebody is stepping between is the ones thinking. One that
        has ended can still be read, from the monitor, which is where it is picked out by
        name rather than stepped past. An outworlder is one stop however many conversations
        it is asked in, for as long as its run is going.

        Returns:
          The transcripts to step round, and none with no flow running: there is no
          transcript every agent is on to step back to, the monitor being where a flow is
          watched whole.
        """
        if self.chatting():
            return []  # one conversation, and nothing to step to from it
        running = [key for key in self._conversations() if key in self._working]
        asked = (
            [f"{_OUTWORLDER}{one}" for one in self._outworlders]
            if self._run is not None
            else []
        )
        return [*running, *asked]

    def _attach_by(self, step: int) -> None:
        """Moves what is being read one step round the ring, either way.

        Args:
          step: How far, and which way.
        """
        ring = self._ring()
        if not set(ring) - {self._attached, self._reading()}:
            return  # nowhere else to step, which the status line offers no key for
        # From where the one being read stands -- an agent's being where the conversation it
        # is in stands -- and from either end where it is not on the ring at all: an agent
        # that has stopped since it was stepped onto, which is left up until somebody asks for
        # something else, or the interface's own.
        here = self._attached if self._attached in ring else self._reading()
        at = ring.index(here) if here in ring else -1 if step > 0 else 0
        self._now_reading(ring[(at + step) % len(ring)])
        self._draw()

    @on(TextArea.Changed)
    @on(TextArea.SelectionChanged)
    def _offer(self, event: TextArea.Changed | TextArea.SelectionChanged) -> None:
        """Offers whatever the line being typed could be finished with.

        Reconsidered when the cursor moves as well as when the text does: an offer made at
        the end of a line does not still stand once the cursor is back in the middle of it.
        Over whichever prompt it was typed at -- the log's or the monitor's, each of which
        has its offers above it.

        Args:
          event: What changed, which says which prompt it was.
        """
        if isinstance(editor := event.text_area, Editor):
            editor.dismissed = (
                False  # typed at since, so what esc put away is asked again
            )
            self._offers_on(editor)

    def _offers_on(self, editor: Editor, *, keeping: bool = False) -> None:
        """Works out what one prompt's line could be finished with, and lists it above it.

        Args:
          editor: The prompt.
          keeping: Whether to keep the cursor on the offer it was on, where that is still
            offered: for a list worked out again under somebody who has not typed anything.
        """
        listing = editor.screen.query_one("#offers", OptionList)
        was = (
            listing.get_option_at_index(listing.highlighted).id
            if keeping and listing.highlighted is not None and listing.option_count
            else None
        )
        typed = editor.text
        # At the end of what is being typed, and being typed rather than walked to.
        at_end = editor.cursor_location == editor.document.end and not editor.walking
        # And nothing against a `$` while an agent is waiting on an answer: the next line
        # typed is that answer, whatever it begins with, so a list that took the enter would
        # finish a flow's name over an answer nobody ever gave.
        # Not in a chat, where every line goes to the chat whatever it waits on, and a `$` is
        # read before anything is answered.
        answering = (
            self._answers_to() is not None
            and typed.startswith("$")
            and not self.chatting()
        )
        # Only what works in the view in front of the person, and as things stand: a command
        # offered where it is refused is one offered to be told off for. The flows likewise,
        # which are offered to be chosen, and are not while one runs.
        here = self._commands_here()
        chat = self.chatting()
        offers = (
            offered(
                typed,
                here,
                flows=self._run is None or chat,
                natives=self._natives if chat else None,
            )
            if at_end and not answering
            else []
        )
        # Nothing left to finish, but a command still being written: its own line stays up,
        # since what it takes after its name is written there and is what is wanted just
        # then. Shown and not offered -- `offering` is what says a key is the list's.
        hint = hinted(typed, here) if at_end and not offers else ""
        listing.clear_options()
        listing.set_class(bool(offers), "offering")
        listing.set_class(bool(hint), "hinting")
        if hint:
            listing.add_option(self._offer_of(f"/{hint}"))
        if offers:
            # Name on the left and what it is for on the right, as opencode lists its own.
            # The bare name is kept as the option's id, since that is what replaces the text.
            # The name and what it takes on the left, what it is for on the right. The bare
            # name is the option's id, since that is what replaces the text: taking an offer
            # must not type the arguments in as well.
            # And, in a chat, the flows a `$` offer may be as well as a skill.
            flows = flow_names() if chat and typed.startswith("$") else ()
            listing.add_options([self._offer_of(offer, flows) for offer in offers])
            listing.highlighted = offers.index(was) if was in offers else 0

    def _commands_here(self) -> tuple[Command, ...]:
        """The commands that work in the view in front of the person, and would do so now."""
        kind = self._view_kind()
        return tuple(
            one
            for one in _COMMANDS
            if kind in one.where
            and not (one.refuses is not None and one.refuses(self))
            and not (one.unlisted is not None and one.unlisted(self))
        )

    def _about(self, command: Command) -> str:
        """What one command is said to be for, as things stand.

        Args:
          command: The command.

        Returns:
          What its row says beside its name.
        """
        now = command.now(self) if command.now is not None else ""
        return now or t(command.about, pages=", ".join(_PAGES))

    def _reconsiders(self) -> None:
        """Offers and binds again where what either is worked out from has moved.

        Asked at every redraw, which is twice a second and after anything the runs say: a run
        starting, stopping or ending, a view stepped to, btw mode entered or left. A list that
        went on offering `/stop` after the flow ended, or not offering it once one started,
        would be a list true as of the last key pressed rather than as of now -- so it is
        worked out again the moment it differs, and left alone, cursor and all, while not.
        """
        here = self._commands_here()
        standing = (
            self._run is None,
            self._answers_to() is None,
            self.screen,
            self.chatting(),
            len(self._natives),
            self._prefer,
            *((one.name, self._about(one)) for one in here),
        )
        if standing == self._standing:
            return
        self._standing = standing
        # Not one somebody put away with esc since they last typed: a list that came back
        # of its own accord would take the enter that was meant to send the line. Nor an
        # empty prompt, which has nothing to finish and so nothing listed to change.
        for editor in self.screen.query(Editor):
            if editor.text and not editor.dismissed:
                self._offers_on(editor, keeping=True)
        self.refresh_bindings()

    def _offer_of(self, offer: str, flows: Sequence[str] = ()) -> Option:
        """One row of the list: what would be typed, and what it is for.

        Args:
          offer: What taking it would leave in the editor, in full.
          flows: In a chat, the flows a `$` offer may name, by the name each is offered
            under: what tells a skill from a flow and from both.

        Returns:
          The row. The bare name is its id, since that is what replaces the text -- taking
          an offer must not type the arguments in as well.
        """
        # A flow is the other thing offered here, and it says nothing about itself: only a
        # `/` names a command, so a flow that happens to be called `monitor` is not one. In
        # a chat, what the harness's own input is and whether a `$` name is a skill or a flow
        # is said beside it instead.
        command = _BY_NAME.get(offer[1:]) if offer.startswith("/") else None
        takes = command.takes if command else ""
        about = (
            self._about(command)
            if command
            else tagged(offer, self._natives, flows, self._prefer)
            if self.chatting() and offer[:1] in "$/@"
            else ""
        )
        # Escaped: what a command takes is written in brackets, and a bracket left as it is
        # would be read as markup and swallowed -- which is what `[path]` did. Padded first,
        # since the escaping adds characters that are not columns.
        return Option(
            escape(f"{f'{offer} {takes}'.rstrip():<19}")
            + f"[dim]{escape(about)}[/dim]",
            id=offer,
        )

    def _draw(self) -> None:
        """Redraws the lines around the editor: what is above it, the rules, the status.

        Called on a timer, which keeps ticking while the interface is being taken down -- so
        there may be nothing left to draw on.
        """
        if not self.is_running:
            return
        # First, since the keys drawn below are read off whether anything is offered.
        self._reconsiders()
        # Left, first match wins, as opencode's status line resolves it: what is running if
        # anything is, else where this is. Right, the usage. The two ends are pushed apart.
        working = self._monitor.now_working()
        # A chat is running or done, by its turn: running while the assistant answers, done
        # once it has and waits for you. Nothing about stopping, which a chat is not.
        chat = self.chatting()
        waits = self._waits_on() if self._run is not None and not working else ""
        bar = _SPINNER[int(time.monotonic() / _REFRESH) % len(_SPINNER)]
        if self._starting:
            # Asked to start and not yet started: a host may be coming up and a flow being
            # imported, and a line that still read as idle would be a line typed into nothing.
            left = f"[$secondary]{bar}[/] {t('Starting…')}"
        elif chat and (self._turn == "done" or (self._turn != "running" and waits)):
            left = f"[$secondary]◉[/] {t('Done')}"
        elif chat and not self._turn and self._run is None:
            # No chat going here yet, or none any more: the agent the next line talks to,
            # and the directory it would talk to it in.
            agent = (
                self._chat_runs.spec if self._chat_runs is not None else t("No agent")
            )
            left = (
                f"[$secondary]◉[/] {escape(agent)}"
                f"[$text-muted]{_DOT}{escape(_where())}[/]"
            )
        elif waits:
            # A flow that has run out of things to do until it is told one. Spinning a bar at
            # it would read as a turn that has been thinking for as long as you have been
            # deciding what to say, which is the opposite of what is happening.
            waiting = (
                t("Waiting for you")
                if waits == _YOU
                else t("Waiting for {who}", who=escape(waits))
            )
            left = f"[$text-muted]{_SPINNER[0]} {waiting}{_DOT}{t('ctrl+c twice to stop')}[/]"
        elif chat or self._run is not None or working:
            # Whoever is talking and how long their turn has been going, or -- between two
            # turns -- the flow itself and how long the run has. A flow sleeps off a round,
            # commits, reads what the last turn wrote, and none of that is a flow that has
            # stopped: a clock still moving is what says so.
            since = min(
                (self._began[who] for who in working if who in self._began),
                default=self._monitor.began,
            )
            named = (
                t("Running")
                if chat
                else ", ".join(short(who) for who in working) or self._flowing()
            )
            hint = "" if chat else _DOT + t("ctrl+c twice to stop")
            left = (
                f"[$secondary]{bar}[/] {escape(named)}… "
                f"[$text-muted]({time.monotonic() - since:.0f}s{hint})[/]"
            )
        else:
            # The flow that is set up to run, and the directory it would run in. Only with
            # nothing running: the two lines above are about a run once there is one, and
            # where it is working has not changed since it started.
            left = (
                f"[$secondary]◉[/] {escape(self._flowing() or t('No flow set up'))}"
                f"[$text-muted]{_DOT}{escape(_where())}[/]"
            )
        # The modes this is in, ahead of everything else on the line. Both change what the
        # interface does without changing anything drawn on it, and a mode nobody can see
        # they are in is one they find out about from what did not happen -- an agent that
        # wanted a person and was told there is none. In front rather than beside, since
        # that is the one place on this row that survives a narrow terminal: the keys are
        # clipped from their end and the flow and the directory can fill a small screen on
        # their own, so a marker anywhere else is one that is there until it is needed.
        # `afk` in the colour of a warning, being the one that decides whether an agent may
        # reach you at all.
        # And how many flows have a newer release, until they are updated from `/flow`.
        if self._updates:
            said = t("{n} flow updates", n=self._updates)
            left = f"[$secondary]{said}[/]{_DOT}{left}"
        if self._details:
            left = f"[$text-muted]{t('Details')}[/]{_DOT}{left}"
        if away := self._away_marker():
            left = f"[$warning]{escape(away)}[/]{_DOT}{left}"
        # And the daemon of another machine whose epic this follows, until esc comes back.
        if self._afar is not None:
            daemon, there = self._afar
            named = there.rstrip("/").rsplit("/", 1)[-1] or there
            left = f"[$accent]@{escape(daemon)}{_DOT}{escape(named)}[/]{_DOT}{left}"
        # And btw mode, in the colour its answers are in: every line typed goes to a side
        # conversation rather than to the flow while it is on.
        if (mode := self._btw) is not None:
            left = f"[cyan]btw{_DOT}{escape(mode.target)}[/]{_DOT}{left}"
        # And the Ai-chan conversation followed, or the one waiting for its first line.
        if (new := self._ai_new) is not None:
            left = (
                f"[$accent]Ai-chan{_DOT}{t('New')}{_DOT}"
                f"{escape(ai_scope(new._asdict(), short=True))}[/]{_DOT}{left}"
            )
        elif (ai := self._ai) is not None:
            scope = escape(ai_scope(ai, short=True))
            left = f"[$accent]Ai-chan#{ai['id']}{_DOT}{scope}[/]{_DOT}{left}"
        # For a moment after it happens, beside whatever else the line says: writing to a
        # clipboard is silent, and a person who has just dragged across half a screen is
        # owed the one word that says it went somewhere.
        if time.monotonic() - self._copied < _COPIED:
            left += f"[$text-muted]{_DOT}{t('Copied')}[/]"
        # Above the prompt on the right, where Claude Code says what it is running as. One
        # agent to a line rather than a row of them separated by commas: a flow drives several
        # and they are read one at a time, against the name the flow calls each one by -- and
        # with the conversations each of them is holding, since one of those is what is being
        # read and what a typed line goes to.
        lines = reads(self._agents_named(), self._in_order(), self._held()) or [
            t("No harness installed") if self._named_by else t("No agents")
        ]
        lines.extend(self._outworlder_lines())
        # What the run has cost, as every frontend draws it.
        lines.extend(tallied(self._monitor) or ())
        # Beside it, and cut to what it leaves: the two are one block, and a pinned line
        # the width of the screen would push what the run is running as off the side of it.
        waiting = self._waiting_lines(max(len(line) for line in lines) + 2)
        if waiting:
            # Bottom up, both sides ending on the row above the rule: the last thing typed
            # and the running total are the two halves of where the run has got to, and one
            # of them hanging a row above the other reads as two things rather than one.
            rows = max(len(waiting), len(lines))
            lines = [""] * (rows - len(lines)) + lines
            waiting = [""] * (rows - len(waiting)) + waiting
        self.query_one("#above", Static).update(
            "[$text-muted]" + "\n".join(lines) + "[/]"
        )
        pinned = self.query_one("#queued", Static)
        pinned.set_class(bool(waiting), "waiting")
        # As content rather than as markup: this is what somebody typed, and a `[TODO]` in it
        # is a word rather than a tag. Neither escaper is safe here -- both only escape a
        # bracket that already looks like a tag to them, and the two disagree about which do.
        pinned.update(Content("\n".join(waiting)))
        for ruled in self.query(".rule").results(Static):
            ruled.update(_RULE * self.size.width)
        # Measured as drawn rather than as written: markup is not what takes up columns.
        # Textual's own, since these are Textual's markup and name its colours.
        # Against the line's own width, which a zone open beside the log takes from: hints
        # laid out to the screen's would run past its end, and off the row.
        status = self.query_one("#status", Static)
        wide = status.size.width or self.size.width - 4
        room = wide - Content.from_markup(left).cell_length
        keys = self._keys()
        while len(keys) > 1 and len(_DOT.join(keys)) + 2 > room:
            # The row is drawn against the right-hand edge, so what will not fit falls off
            # that end -- which is where the keys that change are. The ones at the front are
            # the ones that mean the same thing whenever they are pressed, so they are what
            # gives: a row that clipped `ctrl+c` to say `shift+enter New line` would be a row
            # holding the one key nobody has to be told about and losing the one they do.
            keys.pop(0)
        right = f"[$text-muted]{_DOT.join(keys)}[/]"
        gap = room - len(_DOT.join(keys))
        status.update(left + " " * max(2, gap) + right, layout=False)

    def _away(self, role: str) -> bool:
        """Whether one outworlder is away: as `/afk` set it, or as every one was set."""
        return self._afk_of.get(role, self._afk)

    def _away_marker(self) -> str:
        """What the status line says of being away: `afk`, the ones away, or nothing."""
        if self._afk and all(self._afk_of.values()):
            return "afk"
        away = [role for role, off in self._afk_of.items() if off]
        if self._afk:
            away = [one for one in self._outworlders if self._away(one)]
        return f"afk {', '.join(away)}" if away else ""

    def _whose(self, role: str) -> str:
        """Who holds one outworlder role: `_YOU`, another frontend's name, or "" for nobody."""
        owner = self._claims.get(role)
        if owner is None:
            return ""
        if owner == self._me:
            return _YOU
        return self._frontends.get(owner) or owner

    def _whose_said(self, role: str) -> str:
        """Whose one outworlder role is, in words: `yours`, `<name>'s`, or "" for nobody's."""
        whose = self._whose(role)
        if whose == _YOU:
            return t("yours")
        return t("{who}'s", who=whose) if whose else ""

    def _other(self, role: str) -> str:
        """The frontend other than this one that holds a role, by name, or "" for none."""
        whose = self._whose(role)
        return "" if whose == _YOU else whose

    def _waits_on(self) -> str:
        """Who the run is waiting on to say what next, or "" where it is not waiting.

        Returns:
          `_YOU` where this interface may answer what it waits on, the name of whoever
          holds the role asking otherwise.
        """
        listening = [one for one in self._pending if one.get("mode") == "listen"]
        if not listening:
            return ""
        if any(one.get("owner") in (None, self._me) for one in listening):
            return _YOU
        owner = str(listening[0].get("owner"))
        return self._frontends.get(owner, owner)

    def _outworlder_lines(self) -> list[str]:
        """One line per outworlder of the run going, under the agents above the prompt.

        Each says it is an outworlder, whose it is to answer where somebody has claimed it,
        whether it is asking something now, and -- as an agent's does -- whether it is the
        one being read or has something unread, since what it asks is on a transcript of its
        own.
        """
        # Nor in a chat, whose one outworlder is you: the conversation is what you say in it.
        if self._run is None or self.chatting():
            return []
        asking = {one.get("role") for one in self._pending}
        lines: list[str] = []
        for role in self._outworlders:
            key = f"{_OUTWORLDER}{role}"
            marks = [
                role,
                t("outworlder"),
                *([whose] if (whose := self._whose_said(role)) else []),
                *([t("away")] if self._away(role) else []),
                *([t("asking")] if role in asking else []),
                *(
                    [t("reading")]
                    if key == self._attached
                    else [t("unread")]
                    if self._unread(key)
                    else []
                ),
            ]
            lines.append(escape(_DOT.join(marks)))
        return lines

    def _flowing(self) -> str:
        """What is running now, flow inside flow, for the line that names one.

        A flow may reach for another by ref and run it, so what is running is a list rather
        than a name: the one that was started, and whatever it called, innermost last. Read
        from the running tree rather than asked of the flow -- a flow may branch any way it
        likes, so what it is doing is only ever visible where it is being run.

        Returns:
          The flows, innermost last, and the one that is set up to run where none is running --
          which is what this line says with nothing going on.
        """
        return (
            " ▸ ".join(named_as(one["ref"]) for one in self._called) or self._flow_named
        )

    def _waiting_lines(self, beside: int = 0) -> list[str]:
        """What has been said to the flow and not taken yet, as the pin above the prompt.

        Behind the same `❯` the transcript marks what you said with, and dim: it is yours,
        and it has not gone anywhere yet. Held to a few lines, with the rest counted -- a pin
        that grew without limit would push the transcript off the screen to say that a lot
        was queued, which the count says in one line.

        Args:
          beside: How many columns the block to the right of it takes, which are not the
            pin's to draw in.

        Returns:
          The lines to draw, oldest first, as text rather than as markup -- a bracket
          somebody typed is a bracket, and nothing here is drawn in a colour of its own.
          Nothing at all with nothing waiting.
        """
        # What has gone to an agent went before anything still queued, the queue being
        # drained from the front, so it reads oldest first the same way the transcript does.
        held = [
            (str(one.get("agent") or ""), str(one.get("text")), self._by(one))
            for one in [*self._given, *self._queued]
        ]
        if not held:
            return []
        # One line of the pin is one row of the screen: what is over is cut with an ellipsis
        # rather than wrapped, or a pasted paragraph would be five lines and fifty rows, and
        # the transcript, the editor and the status line would all go off the bottom.
        room = max(_NARROW, self.size.width - beside - len(_YOURS) - 5)
        lines: list[str] = []
        for at, (who, said, by) in enumerate(held):
            first, *rest = said.splitlines() or [""]
            # Who has it, for a word already put to somebody: a flow drives several agents,
            # and which of them is holding your line is the half of this worth knowing. And
            # who said it, where it was not this interface: several may be saying things.
            with_it = _DOT + t("with {agent}", agent=short(who)) if who else ""
            with_it += by
            # As the transcript sets one: the first line behind the marker, the rest lined
            # up under it.
            shown = [
                f"{_YOURS} {_clipped(first, room - len(with_it))}{with_it}",
                *(f"  {_clipped(line, room)}" for line in rest),
            ]
            if lines and len(lines) + len(shown) > _PINNED:
                # This one will not fit whole, so it is counted with the ones after it
                # rather than shown in half.
                lines.append(f"  … {t('{n} more waiting', n=len(held) - at)}")
                return lines
            if len(shown) > _PINNED:
                # The first, and longer on its own than there is room for: what is left of
                # it is counted too, so that half a message never reads as the whole of one.
                lines.extend(shown[: _PINNED - 1])
                over = len(shown) - _PINNED + 1
                left = (
                    t(
                        "{lines} more lines and {n} more waiting",
                        lines=over,
                        n=len(held) - at - 1,
                    )
                    if at + 1 < len(held)
                    else t("{n} more lines", n=over)
                )
                lines.append(f"  … {left}")
                return lines
            lines.extend(shown)
            if len(lines) >= _PINNED and at + 1 < len(held):
                lines.append(f"  … {t('{n} more waiting', n=len(held) - at - 1)}")
                return lines
        return lines

    def _switched(self, argv: Sequence[str], *, now: bool) -> bool | None:
        """What a switch becomes: what was asked for, or the other of what it is.

        A toggle is what you reach for at a prompt and the wrong thing to write down: a line
        that says `on` means on whichever way the switch was left, which is what anything
        replaying a session needs.

        Args:
          argv: What followed the command, which is nothing, `on`, or `off`.
          now: How the switch is set.

        Returns:
          How to set it, or None for a line that named something else -- which is said and
          left alone rather than guessed at.
        """
        said = argv[0].lower() if argv else ""
        if said in ("on", "off"):
            return said == "on"
        if said:
            self.show(
                f"hmz: {t('Expected `on` or `off`, not {said}.', said=repr(argv[0]))}",
                "red",
            )
            return None
        return not now

    def _keys(self) -> list[str]:
        """The keys that do something right now, said in the order they are reached for.

        Only the ones that work: a shortcut listed in a state it does nothing in is worse
        than one that is not listed at all, and there is nowhere else to look them up. What
        ctrl+c would do next is what it is called by, since it is the one key here that
        means something different for having just been pressed.
        """
        if self.query_one("#offers", OptionList).has_class("offering"):
            return [
                f"↑↓ {t('Move')}",
                f"tab {t('Choose')}",
                f"esc {t('Cancel')}",
            ]
        keys: list[str] = []
        typed = self.query_one(Editor).text
        named = _BY_NAME.get(typed[1:].partition(" ")[0]) if typed[:1] == "/" else None
        if typed.startswith("/"):
            # A command is run whatever else is going on -- and only one that would be: a
            # line naming one that is turned down here, or none at all, is only told off.
            if (
                named is not None
                and self._view_kind() in named.where
                and not (named.refuses is not None and named.refuses(self))
            ):
                keys.append(f"enter {t('Run')}")
        elif typed:
            # Enter does nothing with nothing typed, and a key that does nothing is not one
            # to offer: what it would do next is what it is called here. In btw mode every
            # line is a side question.
            does = (
                t("Start")
                if self._ai_new is not None
                else t("Ask")
                if self._btw is not None
                else t("Send")
                if self.chatting() and (self._turn or self._starting)
                else t("Start")
                if self.chatting()
                else t("Answer")
                if self._answers_to() is not None
                else t("Send")
                if self._run is not None
                else t("Start")
            )
            keys.append(f"enter {does}")
        if set(self._ring()) - {self._attached, self._reading()}:
            # Only with somewhere else to step: a key that lands back on what is being read,
            # or on the one conversation of the agent being read, is not a key.
            keys.append(f"shift+tab {t('Next view')}")
        keys.append(f"/ {t('Commands')}")
        keys.append(f"shift+enter {t('New line')}")
        if not self.query_one(Editor).text and not self.chatting():
            keys.append(f"← {t('Monitor')}")
        if self.query_one(Editor).text:
            does = t("Clear")
        elif self._counting():
            does = (
                t("Again to stop")
                if self._run is not None and not self.chatting()
                else t("Again to exit")
            )
        elif self.chatting():
            does = t("Exit")
        elif self._run is not None:
            does = t("Stop")
        elif self._stopping is not None:
            does = t("Force stop")
        else:
            does = t("Exit")
        keys.append(f"ctrl+c {does}")
        return keys

    def _counting(self) -> bool:
        """Whether a ctrl+c has been pressed and the next one is still the second of it.

        Read where the keys are drawn, which is twice a second, so this is also where a
        gesture nobody finished is forgotten: a line saying what the next press does is
        wrong the moment that press would be a first press again.

        Returns:
          Whether the last press still stands.
        """
        if not self._presses:
            return False
        if time.monotonic() - self._pressed < _AGAIN:
            return True
        self._presses = 0
        return False

    def _mid_run(self) -> bool:
        """Whether a flow is still going, and says so where that is why nothing happened.

        Which is the answer for anything that would change what is running while it runs.
        A flow holds the agents it was handed and drives them by its own control flow: swapped
        underneath it, the run carries on against the ones it already has, and the interface
        starts saying it is running something it is not. Stop it, then choose.

        Still going means told to stop and not yet gone as well as running: those are two
        answers rather than one, since what to do about them differs.

        Returns:
          True if a flow is running or on its way out, having said which.
        """
        if why := self._mid_run_why():
            self.show(f"hmz: {why}", "red")
            return True
        return False

    def _mid_run_why(self) -> str:
        """What `_mid_run` would say, without saying it: "" with nothing going.

        Of resuming an epic, which is the one thing turned down for it. One state reads as
        one state only while it is said in one wording, so a flow told to stop and not yet
        gone is said to be finishing the turn it was in here as it is to `/stop`.

        Returns:
          Why it is turned down, or "" where it is not.
        """
        if self._run is not None and self.chatting():
            # A chat is on a host of its own and takes no flow's turn: what starts goes on
            # the workspace's, and the chat goes on by itself.
            return ""
        if self._run is not None:
            return t(
                "An epic cannot be resumed while a flow is running; press ctrl+c twice "
                "to stop it first."
            )
        # Told to stop and not yet gone. A flow unwinds in its own time -- a loop sleeps off
        # its round, a turn is closed out -- and it writes down where it got to as it goes,
        # so a run picked up from a state that is still moving is a round done twice. And
        # `ctrl+c twice` is not the answer here: it has already been pressed.
        if self._stopping is not None:
            return t(
                "An epic cannot be resumed while the flow is still stopping; it is "
                "finishing the turn it was in."
            )
        return ""

    def flow_running(self) -> bool:
        """Whether a flow is running, as the rows of the command table read it: not a chat."""
        return self._run is not None and not self.chatting()

    @property
    def reach(self) -> Reach:
        """The host, as an environment's panes reach it: what `/env` asks, asked from a zone."""
        return self._reach

    def chatting(self) -> bool:
        """Whether the chat is on the screen: a run of kind `chat`, or none of a flow.

        A chat is one conversation with one agent, read as Claude Code reads one -- no
        monitor, no views to step round, nothing to stop but its open turn -- so everything
        that is about a flow of several agents is left out of it. Told by the run's kind,
        never by what its flow is called: a flow named `chat` is a flow like any other.
        """
        # And an Ai-chan conversation, which is drawn as one.
        if self._ai is not None:
            return True
        # And the one stopping, where one is: what is unwinding is that epic.
        run = self._run or (self._seen_last if self._stopping is not None else None)
        if run is not None:
            return run.kind == "chat"
        return not self._flow_shown

    def _typed_here(self) -> bool:
        """Whether a line this interface says is put on the screen as it is typed.

        In its own chat, every line of which goes through `_says_to_chat`. Not in an Ai-chan
        conversation, drawn as a chat though it is: past its task, a line said there is an
        answer or a word put into her turn like any flow's, drawn when her host says it.
        """
        return self.chatting() and self._ai is None

    def _typed_already(self, said: Mapping[str, Any]) -> bool:
        """Whether a line the chat's host tells of is on the screen as it was typed here.

        Only one typed since this interface reached the chat's host, and only once: a chat
        gone back to is drawn from what its host tells of it, the screen having been cleared,
        and a line another frontend said was never typed here. Told by what was typed, since
        a line of a chat names no frontend, said through the daemon as it is.

        Args:
          said: The line, as the host tells it: `said`, or `answered` to what the chat asked.

        Returns:
          Whether it is, which takes it off the lines waiting to be told.
        """
        if not self._typed_here() or self._by(said):
            return False
        text = str(said.get("text") or "")
        asked = said.get("question")
        options: Sequence[str] = next(
            (
                one.get("options") or ()
                for one in self._pending
                if asked and one.get("question") == asked
            ),
            (),
        )
        for typed in self._typed:
            # A number typed at a question is told as the answer it numbers.
            try:
                at = int(typed)
            except ValueError:  # no number, or digits `int` does not read as one
                at = 0
            if typed == text or (0 < at <= len(options) and options[at - 1] == text):
                self._typed.remove(typed)
                return True
        return False

    def refused_chat(self) -> str:
        """Why `/chat` has nothing to do now: the chat is on the screen already."""
        # An Ai-chan conversation is drawn as a chat, but is not this interface's chat.
        # Nor is what is followed on another daemon, chat or not: its own is this machine's.
        on = self.chatting() and self._ai is None and self._afar is None
        return t("The chat is already open.") if on else ""

    def refused_prefer(self) -> str:
        """Why `/prefer` cannot run now: anywhere but in a chat, which is what it is about."""
        return (
            ""
            if self.chatting() and self._ai is None
            else t("`/prefer` works only in a chat; `/chat` goes back to it.")
        )

    def refused_stop(self) -> str:
        """Why `/stop` has nothing to do now, or "" while a flow runs for it to stop.

        A flow already told to stop is said to be stopping rather than told again: stopping
        hands the agents it is holding on to the ones on their way out, and running it over an
        empty list would hand nothing on and drop the ones already there -- which is the third
        press losing its only way to the conversations still open under their turns.

        Nothing running at all is said as well. The key never says that, because with nothing
        running it is the key that leaves and what it says is about leaving; `/stop` has only
        the one thing to mean, and a command typed on purpose that answers with nothing reads
        as a command that did not work.
        """
        if self._ai is not None:
            # Her open turn, which stopping interrupts and leaves the conversation between
            # turns.
            return (
                ""
                if self._working
                else t("Ai-chan is not answering, so there is nothing to stop.")
            )
        if self.chatting():
            # Its open turn, which stopping interrupts and leaves the chat between turns.
            return (
                ""
                if self._turn == "running"
                else t("No turn is open, so there is nothing to stop.")
            )
        if self._run is not None:
            return ""
        if self._stopping is not None:
            return t(
                "The flow is already stopping; it is finishing the turn it was in."
            )
        return t("No flow is running.")

    def refused_resume(self) -> str:
        """Why `/resume` cannot run now, which is a flow still going, or "" where it can."""
        return self._mid_run_why()

    def nothing_to_resume(self) -> bool:
        """Whether there was no run here to carry on, as it was last looked for.

        As it was last looked for, which is off the screen and not as the list is drawn:
        finding the run means reading the flow it was of, and reading a flow is running it.
        Looked for again whenever what it depends on may have moved -- as the interface opens,
        as a run ends, as a menu closes, as a fetch lands -- and by `/resume` itself, which is
        why this leaves it out of the list and does not turn it down: a run another terminal
        left here since is one it finds.
        """
        return bool(self._no_resume)

    def refused_env(self) -> str:
        """Why `/env` cannot be run: there being no environment here to open.

        Never for a chat to be carried on, which no host holds: its workspace is brought up
        as it is asked for.
        """
        if self._opened_envs or self._continuing is not None:
            return ""
        return t("No environment is open here.")

    def action_env(self, named: str = "") -> None:
        """Opens the environments of the run in front of us, or one's panels where named.

        A chat to be carried on, which no host holds, is carried on with nothing said, and its
        environments open once its host lists them.

        Args:
          named: A role, a chain of roles or an environment's id, or "" for all of them.
        """
        if not self._opened_envs and self._continuing is not None:
            chat = self._continuing
            self._chat_starts("")
            if self._starting:
                self._env_wanted = named, chat
            else:
                # Not asked for: it is still the chat the next line carries on.
                self._continuing = chat
            return
        if why := opens_env(self, self._reach, named):
            self.show(f"hmz: {why}", "red")

    def held_elsewhere(self) -> dict[str, str]:
        """Whose the outworlder being read is, where it is not this interface's to act on.

        Returns:
          Its `role` and `who` holds it where another frontend does -- the runs refuse both
          `/claim` and `/afk` on a role somebody else holds -- or nothing where it is this
          one's or nobody's, and anywhere but on an outworlder's transcript.
        """
        if self._view_kind() != "outworlder":
            return {}
        role = self._attached.removeprefix(_OUTWORLDER)
        if not (other := self._other(role)):
            return {}
        return {"role": role, "who": other}

    def action_monitor(self) -> None:
        """Goes up to the monitor, the run drawn, which is what `←` off an empty prompt is.

        Never refused while a flow runs: it changes nothing about the run, so there is nothing
        for it to conflict with. It answers with the view to read -- a node picked out by
        name, working or not, which is what tab is held to -- or with nothing for `→`, which
        comes back to the one that was being read.
        """
        if any(isinstance(up, Monitoring) for up in self.screen_stack):
            return  # up already, under whatever is over it
        self.push_screen(
            Monitoring(
                monitor=lambda: self._monitor,
                drawn=self._boxes,
                sessions=self._branches,
                places=self._places,
                setup=lambda: (
                    self._run.flow if self._run is not None else self._flow_named,
                    self._agents_named(),
                    self._in_order(),
                    self._params,
                ),
                reading=lambda: self._attached,
                board=self._board,
                outworlders=self._outworlding,
                calls=lambda: self._called,
                whose=self._whose_said,
                frontends=self._reading_too,
                listed=self._monitor_listed,
                opened=self._monitor_opened,
                turned=self._turns_monitor,
                epic=self._epic,
                stop=self._stops,
                timelined=self._timelined,
                exomyth=self._exomyth,
                asking=self.asked_roles,
            ),
            self._back_from_monitor,
        )

    def _epic(self) -> dict[str, Any]:
        """The run in front of us as the epic's page reads it: as started, standing, spent.

        Returns:
          What it started as, its `state` -- `running`, `stopping`, or "" once over -- and
          what it has spent as `usage`, or nothing before any run.
        """
        spent = (
            self._usage if self._usage.get("run") == self._epic_as.get("run") else {}
        )
        return {
            **self._epic_as,
            # And over once forced, as the status line has it, however long it unwinds.
            "state": "running"
            if self._run is not None
            else "stopping"
            if self._stopping is not None and self._stopping not in self._forcing
            else "",
            "usage": spent.get("usage"),
        }

    def _stops(self, force: bool) -> None:  # noqa: FBT001 -- which of the two
        """Stops the run from the epic's page, as `/stop` does, or forces it as ctrl+c does.

        Args:
          force: Whether to close every session of a run already stopping.
        """
        if not force:
            self.action_stop()
        elif self._stopping is not None:
            self._forces()
            self._draw()

    def _timelined(self) -> bool:
        """Whether a run is going that Exomyth can draw: any but a chat, which has no timeline."""
        return self._run is not None and not self.chatting()

    def _exomyth(self) -> None:
        """Opens the epic of the run going in Exomyth, as its host names it.

        Asked rather than looked for: two runs of one flow may be going here, and the host
        says which epic is this one's.
        """

        def opens(answer: dict[str, Any]) -> None:
            self._opens_exomyth(str(answer.get("epic") or ""))

        self._asks("status", opens)

    @work(group="exomyth", exclusive=True)
    async def _opens_exomyth(self, named: str) -> None:
        """Opens one epic in Exomyth, as the daemon holding it says it whole.

        Read off the screen, of the daemon whose host runs it: this machine's, or the one
        followed.

        Args:
          named: The epic, by its name, or "" where its host has written none yet.
        """
        from .exomyth import Exomyth

        if not named:
            self.show(t("The epic has not been written yet."), "dim")
            return
        daemon = self._afar[0] if self._afar is not None else LOCAL_DAEMON
        try:
            whole = await asyncio.to_thread(_rpc, daemon, "runs.get", {"name": named})
        except _UNREACHED as why:
            self.show(f"hmz: {why}", "red")
            return
        self.push_screen(Exomyth(ran_of(whole), daemon=daemon))

    def _turns_monitor(self, listed: bool) -> None:  # noqa: FBT001 -- what it was turned to
        """Remembers whether the monitor draws a list, for the next time it opens.

        Args:
          listed: Whether it does.
        """
        self._monitor_listed = listed

    def _back_from_monitor(self, key: str | None) -> None:
        """Reads what was picked on the monitor, or the log that was being read.

        Args:
          key: The view picked, or None for the one that was up before.
        """
        if key is not None:
            self._now_reading(key)
        self._draw()

    def _outworlding(self) -> list[str]:
        """The outworlders of the run, each a node of the monitor of its own.

        Returns:
          Their roles, in the order the flow declares them and then as they first asked.
        """
        return list(self._outworlders)

    def _board(self) -> BoardSeen | None:
        """The board this run has, or None for one whose flow does not talk to the person.

        The person's rather than the flow's: a flow is a function that returns, and the board
        outlives any one turn of it. As the runs last said it, what is written on it put and
        taken off by asking them.

        Returns:
          The board, or None where the flow being run declares no person.
        """
        return self._boarded

    def _reading_too(self) -> list[str]:
        """Every frontend reading the runs, this one first and said to be this one.

        Returns:
          Their names, in the order they arrived, and `you` beside this interface's own.
        """
        return [
            f"{name}{_DOT}you" if client == self._me else name
            for client, name in sorted(
                self._frontends.items(), key=lambda one: one[0] != self._me
            )
        ]

    def _boxes(self) -> list[Drawn]:
        """The agents that have worked, as the monitor draws them, in the flow's own order.

        The ones that have worked rather than the ones the flow declares. A flow may declare
        ten roles and reach three of them, and seven boxes that have never done anything are
        seven rows saying nothing -- the monitor is what the run *is doing*. Each appears as
        its first turn starts and stays for the rest of the run, which is what makes this a
        picture of the run growing rather than a list of what was configured.

        Returns:
          One per agent that has taken a turn, in the order the flow declares its roles, and
          nothing at all before the first turn of a run -- which is a monitor about what is
          set up rather than about what it is doing.
        """
        shape = self._monitor.shape()
        drawn: list[Drawn] = []
        for who in self._agents_seen():
            working = any(key in self._working for key in self._of(who))
            if not (working or shape.turns.get(who, 0)):
                continue
            drawn.append(
                Drawn(
                    who=who,
                    named=who,
                    runs=self._runs_as(who),
                    working=working,
                    reading=who == self._attached,
                    unread=self._unread(who),
                )
            )
        return drawn

    def _branches(self) -> list[Drawn]:
        """The sessions that have worked, as the monitor hangs them under their agents.

        Returns:
          One per session that has taken a turn, keyed `<agent>/<n>`, its agent's in the order
          the flow declares the roles they fill and each agent's in the order they were
          opened -- each saying which agent it is of and which environment it works in.
        """
        shape = self._monitor.shape(sessions=True)
        seen = self._agents_seen()
        return [
            Drawn(
                who=key,
                named=f"{agent}{_DOT}session {at}",
                runs=self._runs_as(agent),
                working=key in shape.working,
                # A session read on its own where it has a log of its own, and on its agent's
                # where it does not: that is the log reading it opens.
                reading=self._attached in (key, agent),
                unread=self._unread(key if key in self._kept else agent),
                of=agent,
                env=place_key(placed) if (placed := self._placed.get(key)) else "",
            )
            for key in sorted(
                shape.turns,
                key=lambda key: (
                    seen.index(key.partition("/")[0])
                    if key.partition("/")[0] in seen
                    else len(seen),
                    int(key.partition("/")[2] or 0),
                ),
            )
            for agent, _, at in [key.partition("/")]
        ]

    def _agents_seen(self) -> list[str]:
        """The agents the run has opened sessions for, by name, in the order of their roles."""
        named = self._named_by
        seen = list(dict.fromkeys(one.agent for one in list(self._seen.values())))
        seen.sort(
            key=lambda who: (
                named.index(role)
                if (role := self._role_named(who) or who) in named
                else len(named)
            )
        )
        return seen

    def _places(self) -> list[Placed]:
        """The environments the run's sessions work in, as the monitor hangs them under them.

        What the run said of each as it opened a session there, and what the flow declares of
        the role it fills: what it may do there and what it asks of the machine.

        Returns:
          One per environment, in the order a session first worked in it.
        """
        # The run's own, while there is one to read it off: another frontend may have started
        # a flow this one never set up, and the menu may have set up another since.
        ran = self._run or self._seen_last
        declared = {
            one.name: one
            for one in declared_places(ran.flow if ran else self._flow_named)
        }
        given = ran.envs if ran is not None else self._envs
        held: dict[str, Placed] = {}
        for key, placed in list(self._placed.items()):
            known = place_key(placed)
            was = held.get(known)
            went = str(placed.get("harness") or "")
            if was is not None:
                held[known] = was._replace(
                    sessions=(*was.sessions, key), harnesses=(*was.harnesses, went)
                )
                continue
            role = str(placed.get("role") or "")
            of = declared.get(role)
            held[known] = Placed(
                key=known,
                role=role,
                kind=str(placed.get("kind") or ""),
                target=str(placed.get("target") or ""),
                workdir=str(placed.get("workdir") or ""),
                given=given.get(role, ""),
                anchored=bool(placed.get("anchored")),
                grants=tuple(one.removesuffix("EnvMixin") for one in of.capabilities)
                if of is not None
                else (),
                needs=needs(of) if of is not None else (),
                image=of.image if of is not None else "",
                sessions=(key,),
                harnesses=(went,),
            )
        return list(held.values())

    @on(Editor.Sent)
    def _sent(self, event: Editor.Sent) -> None:
        """Takes what was typed as a command, a flow to start, the chat's own input, or words.

        In the order a line is read in: a side question in btw mode; one
        of Humanize's own commands; in a chat, a line starting with a sigil read as the
        chat's harness reads it at its own prompt; a `$` line starting a flow; any other
        command; and words, said.
        """
        line = event.text
        if not line:
            # Nothing typed, which opens the form of the question waiting, where one is: the
            # one key a question arriving mid-sentence asks for, and only once it is pressed.
            if (asked := self._answers_to()) is not None and self._form_of(asked):
                self._opens_form(asked)
            return
        # Written down whatever it turns out to be: a task, a word put into a running flow,
        # a command. All three were typed, and any of them may be worth typing again.
        self.history.add(line)
        # In btw mode every line that is not a command is one more side question: that is
        # what the mode is, and the flow is not told any of it.
        if self._btw is not None and not line.startswith("/"):
            self._said_by_you(line)
            self._btw_ask(self._btw, line)
            return
        # Humanize's own commands come first, wherever they are typed: in a chat those the
        # harnesses have too -- `/clear`, `/resume`, `/exit` -- do there what the harness's
        # own would, and none of them is the harness's to serve.
        if line.startswith("/") and line[1:].partition(" ")[0] in _BY_NAME:
            self._commands(line)
            return
        # Not over an Ai-chan conversation, which is drawn as a chat but has no harness's
        # input to read a line as.
        if (
            self.chatting()
            and self._ai is None
            and line[:1] in "$/!@"
            and self._natively(line)
        ):
            return
        # A `$` names the flow to run and, after it, what to run it on. Not while a question
        # is up: the next line typed is the answer to that, whatever it begins with, and an
        # agent left waiting on an answer that went off to start a flow is a stopped turn.
        if line.startswith("$") and self._answers_to() is None:
            named = _NAMED.match(line[1:])
            # The name, and then whitespace or the end of the line. Matched rather than split
            # on, so that the space after `$` is not eaten the way splitting on runs of it
            # would eat it -- `$ ls -la` names nothing -- and so that a prompt written on the
            # line under the name is the prompt rather than part of it.
            at = 1 + named.end() if named else 0
            if named and (at == len(line) or line[at].isspace()):
                # Written down as it was typed, not as its halves go back together: a prompt
                # broken under the name is two lines, and one space is not what that was.
                self._said_by_you(line)
                self._quick_flow(named.group(), line[at:].strip())
                return
        if not line.startswith("/"):
            self._said(line)
            return
        self._commands(line)

    def _natively(self, line: str) -> bool:
        """Serves a line of the chat that starts with a sigil as its harness would, if it is one.

        Read against the chat's catalogue, the flows
        here and the chat's preference: a flow is started, the harness's own input and words are
        said to the chat, and what only the harness's own interface serves is refused saying
        so. A `/` naming nothing of a catalogue that holds no `/` entry, or of one not yet
        listed, is said as text.

        Args:
          line: The line, as it was typed.

        Returns:
          Whether it was served here; False for a line that is a command of Humanize's.
        """
        # Its name ended by any whitespace, as a `$` line's is, and a task put on the line
        # under it: read as the name and what follows it. A shell command or a path is read
        # as it was typed.
        head, *rest = line.split(None, 1) if line[0] in "$/" else [line]
        reading = " ".join([head, *(one.strip() for one in rest)])
        resolved = resolve(
            reading,
            catalog=self._natives,
            flows=flow_names(),
            prefer=self._prefer,
            listed=self._listed,
        )
        if resolved.kind == "reserved":
            return False
        if resolved.kind == "flow":
            self._said_by_you(line)
            self._quick_flow(resolved.name, resolved.rest)
        elif resolved.kind == "refused":
            self._said_by_you(line)
            self.show(f"hmz: {resolved.why}", "red")
            self._presses = 0
            self._draw()
        else:
            self._said(line)
        return True

    def _commands(self, line: str) -> None:
        """Carries out one command line, or says why it is not one that can be carried out.

        Args:
          line: The line, starting with `/`.
        """
        self._said_by_you(line)
        name, _, rest = line[1:].partition(" ")
        try:
            argv = shlex.split(rest)
        except (
            ValueError
        ) as error:  # an unbalanced quote is a line to correct, not a crash
            self.show(f"hmz: {error}", "red")
            return
        command = _BY_NAME.get(name)
        if command is None:
            self.show(f"hmz: {t('No such command: `/{name}`.', name=name)}", "red")
            return
        if (kind := self._view_kind()) not in command.where:
            works = ", ".join(_viewed(one) for one in _VIEWS if one in command.where)
            said = t(
                "`/{name}` is only available on {works}, not on {here}.",
                name=name,
                works=works,
                here=_viewed(kind),
            )
            self.show(f"hmz: {said}", "red")
            return
        # And only while there is something for it to do, which is when it is offered. Said
        # rather than done, and in the words the command would have used: a command typed out
        # while it is not offered is somebody asking why not.
        if command.refuses is not None and (why := command.refuses(self)):
            self.show(f"hmz: {why}", "red")
            # Nor is a press made before it left standing: a line typed in between is two
            # gestures, and the press after it is a first press -- not one that leaves.
            self._presses = 0
            self._draw()
            return
        command.does(self, argv)

    def action_afk(self, argv: Sequence[str] = ()) -> None:
        """Says whether anybody is here to be asked, and marks the status line with it.

        On an outworlder's own transcript it is that outworlder alone; anywhere else it is
        every one of them this interface may answer for, as one switch -- the ones set apart
        from it included, and the ones another frontend holds left as that one left them. It
        is the runs' to hold rather than this interface's, so it outlives this interface.

        Args:
          argv: What was written after the name, which is `on`, `off`, or nothing at all.
        """
        if self._view_kind() == "outworlder":
            role = self._attached.removeprefix(_OUTWORLDER)
            if (switched := self._switched(argv, now=self._away(role))) is None:
                return
            said = (
                t(
                    "You are away as {role}; agents that ask are told nobody is here.",
                    role=role,
                )
                if switched
                else t(
                    "You are here as {role}; agents may stop and ask you.", role=role
                )
            )
            self._asks("afk", then=lambda _: self._says(said), on=switched, role=role)
            return
        now = self._afk and all(self._afk_of.values())
        if (switched := self._switched(argv, now=now)) is None:
            return
        said = (
            t("You are away; agents that ask are told nobody is here.")
            if switched
            else t("You are here; an agent may stop and ask you.")
        )
        # Said once in the transcript and from then on in the status line: a line that has
        # scrolled away is not how somebody finds out that an agent may not reach them.
        self._asks("afk", then=lambda _: self._says(said), on=switched)

    def action_claim(self, argv: Sequence[str] = ()) -> None:
        """Holds the outworlder being read for this interface alone, or gives it back.

        A role claimed is answered here and nowhere else: what it asks is this interface's to
        answer, and another reading the same runs is refused it until this one gives it back
        or goes. Claiming is about answering and nothing else -- anybody may still say
        anything to the agents.

        Args:
          argv: What was written after the name, which is `on`, `off`, or nothing at all.
        """
        role = self._attached.removeprefix(_OUTWORLDER)
        mine = self._claims.get(role) == self._me
        if (switched := self._switched(argv, now=mine)) is None:
            return
        if switched:
            said = t("Only you can answer for {role}.", role=role)
            self._asks("claim", then=lambda _: self._says(said), role=role)
        else:
            said = t("Anyone can answer for {role}.", role=role)
            self._asks("release", then=lambda _: self._says(said), role=role)

    def _says(self, said: str) -> None:
        """Says something that happened, quietly, and redraws what it changed."""
        self.show(f"[dim]{escape(said)}[/dim]")
        self._draw()

    def action_btw(self, question: str = "") -> None:
        """Enters btw mode, asks in it, or leaves it, which is what `/btw` is.

        A side question must never become a steer. It is asked of the session read -- the
        newest of an agent's where the view is the agent's own -- and goes to a read-only fork
        of that session where its CLI can fork one, and otherwise to a read-only, skill-free
        copy of the same agent seeded from a snapshot, ended sessions included. The flow's own
        sessions carry on untouched on their own threads. About an
        epic as a whole, Ai-chan answers: `/ai`.

        Once in, every line typed is one more turn of the same side conversation, until
        `/btw` on its own or esc leaves it and closes what it opened.

        Args:
          question: What to ask, without the ``/btw`` command name, or "" to enter or leave.
        """
        question = " ".join(question.split())
        mode = self._btw
        if mode is None:
            mode = self._enter_btw()
            if mode is None:
                return
        elif not question:
            self._leave_btw()
            return
        if question:
            self._btw_ask(mode, question)

    def _btw_target(self) -> str:
        """The session a side question here is asked of, as `<agent>/<n>`, or "" for none.

        Returns:
          The session read, or the newest of an agent's where the view is the agent's own;
          "" off a session view, and on an agent's that has opened none yet.
        """
        if self._view_kind() != "session":
            return ""
        key = self._attached
        if "/" in key:
            return key
        keys = [held for held in self._btw_sessions() if held.startswith(f"{key}/")]
        return keys[-1] if keys else ""

    def _btw_sessions(self) -> list[str]:
        """Every conversation of this run or the last, keyed as the views name them.

        The key its transcript and its node go by, so that a side question asked of
        `NeiKos496/2` is asked of the conversation `NeiKos496/2` shows.

        Returns:
          `<agent>/<n>` apiece, `n` counting an agent's from 1, and the person's left out --
          theirs is this prompt.
        """
        return list(self._seen)

    def in_btw(self) -> bool:
        """Whether btw mode is on, as the rows of the command table read it."""
        return self._btw is not None

    def refused_btw(self) -> str:
        """Why btw mode cannot be entered here, or "" where it can -- and always to leave it.

        Returns:
          Why there is no session to ask: an Ai-chan conversation followed, whose questions
          are its own turns, or the session on the screen gone.
        """
        if self._btw is not None:
            return ""
        kind = self._view_kind()
        if self._ai is not None or kind != "session":
            # As a command is refused off the views it works in, and pointing at Ai-chan:
            # the epic as a whole is hers to answer.
            here = (
                t("an Ai-chan conversation") if self._ai is not None else _viewed(kind)
            )
            return t(
                "`/btw` is only available on {works}, not on {here}; `/ai` asks "
                "Ai-chan about the epic.",
                works=_viewed("session"),
                here=here,
            )
        target = self._btw_target()
        if not target:
            return t(
                "A side question is asked of a session, and this agent has none yet; "
                "`/ai` asks Ai-chan about the epic."
            )
        if target not in self._btw_sessions():
            return t("No conversation was found for {target}.", target=target)
        return ""

    def _enter_btw(self) -> Btw | None:
        """Starts btw mode against the session on the screen, saying so."""
        if why := self.refused_btw():
            self.show(f"hmz: {why}", "red")
            return None
        target = self._btw_target()
        mode = Btw(
            target,
            aside=self._link.aside,
            unaside=lambda side: self._asks("unaside", quiet=True, side=side),
            sessions=self._btw_sessions,
        )
        with self._btw_lock:
            self._btw = mode
        self.show(
            f"[cyan]btw · {escape(target)}[/] [dim]"
            + t("Every line is a side question; `/btw` or esc leaves")
            + "[/dim]"
        )
        self._draw()
        return mode

    def leaves_btw(self) -> bool:
        """Leaves btw mode, for esc, answering whether there was one to leave."""
        if self._btw is None:
            return False
        self._leave_btw()
        return True

    def _leave_btw(self, because: str = "") -> None:
        """Leaves btw mode, closing every side conversation it opened.

        Args:
          because: Why, where it was not asked for, or "" for `/btw` or esc.
        """
        self._close_btw()
        said = (
            t("Side questions ended: {why}", why=escape(because))
            if because
            else t("Side questions ended")
        )
        self.show(f"[dim]btw: {said}[/dim]")
        self._draw()

    def _close_btw(self) -> None:
        """Closes the side conversations without touching any flow session."""
        with self._btw_lock:
            mode, self._btw = self._btw, None
        # Asked of the runs, which hold them; and nothing to ask on the way out, since this
        # interface going is every side conversation it opened going with it.
        if mode is not None:
            mode.close(unasking=not self._quitting)

    def _btw_ask(self, mode: Btw, question: str) -> None:
        """Puts one more question to btw mode's side conversation, on a thread of its own.

        Args:
          mode: The btw mode it is asked in.
          question: What was asked.
        """
        if mode.busy:
            self.show(f"hmz: {t('A side question is still being answered.')}", "red")
            return
        try:
            snapshot = self._btw_snapshot()
        except Exception as why:  # noqa: BLE001 -- an observation failure must not break the UI
            self.show(
                f"hmz: {t("`/btw` could not read the flow's progress: {why}", why=why)}",
                "red",
            )
            return
        mode.busy = True
        worker = threading.Thread(
            target=self._run_btw,
            args=(mode, question, snapshot),
            daemon=True,
            name="humanize-btw",
        )
        try:
            worker.start()
        except RuntimeError as why:
            mode.busy = False
            self.show(f"hmz: {t('`/btw` could not start: {why}', why=why)}", "red")

    def _btw_snapshot(self) -> FlowSnapshot:
        """Copies the current run into a prompt-sized, immutable observation."""
        return self._following.snapshot(
            # A chat has no flow to name, and says what it is instead.
            flow="chat" if self.chatting() else self._flowing(),
            task=self._flow_task,
            workspace=_where(),
            going=self._run is not None,
            waiting=len(self._queued) + len(self._given),
            waiting_for_input=bool(self._waits_on()),
        )

    def _run_btw(self, mode: Btw, question: str, snapshot: FlowSnapshot) -> None:
        """Runs one side turn and posts only its final display event."""
        answer = failure = ""
        try:
            answer = mode.ask(question, snapshot)
            failure = "" if answer else t("The agent returned no answer.")
        except Left:
            pass
        except Exception as why:  # noqa: BLE001 -- a backend may fail independently
            failure = str(why) or type(why).__name__
        with self._btw_lock:
            if self._btw is not mode:
                return
        if answer:
            self._on_screen(self._btw_answer, question, answer)
        else:
            self._on_screen(self._btw_failed, question, failure)

    def _btw_answer(self, question: str, answer: str) -> None:
        """Shows a completed side answer, in cyan, in the current transcript."""
        lines = _escaped(answer) or [""]
        self._part(
            None,
            "\n".join(
                [
                    (
                        f"[cyan]{_SAID}[/] [dim]btw · {escape(question)}[/] "
                        f"[cyan]{lines[0]}[/]"
                    ),
                    *(f"  [cyan]{line}[/]" for line in lines[1:]),
                ]
            ),
            packs=False,
        )
        self._draw()

    def _btw_failed(self, question: str, failure: str) -> None:
        """Reports a side-question failure without reporting it as a flow failure."""
        del question  # The question itself is already in the transcript.
        self.show(f"hmz: /btw: {failure}", "red")

    @work
    async def action_ai(self) -> None:
        """Opens the Ai-chan conversations of the daemon and New, which is what `/ai` is.

        A conversation chosen is followed in the log screen; New asks for a conversation's
        scope, nous and preset, and leaves the log screen waiting for the first line said,
        which makes it.
        """
        try:
            listed = await asyncio.to_thread(ai_chan, "list")
        except (LookupError, OSError, RuntimeError, ValueError) as why:
            self.show(f"hmz: /ai: {why}", "red")
            return
        sheet = AiChans(list(listed.get("conversations") or ()))
        picked = await self.push_screen_wait(sheet)
        if (ai := self._ai) is not None and ai["id"] in sheet.forgotten:
            # Gone with its host: this directory's own is followed again.
            self.follows_ai(None)
        if picked is None:
            return
        if picked != AI_NEW:
            one = sheet.conversation(picked)
            if one is not None:
                self.follows_ai(one)
            return
        try:
            nouses = await asyncio.to_thread(nous_named)
        except (LookupError, OSError, RuntimeError, ValueError) as why:
            self.show(f"hmz: /ai: {why}", "red")
            return
        # The nous the last conversation was made with, which the daemon wrote down as it
        # made it: the one a new conversation is offered.
        last = (await asyncio.to_thread(self._kept_here)).get("ai_chan")
        asked = await self.push_screen_wait(
            AiChanNew(
                nouses,
                workspace=str(self.hmz.workspace),
                # The epic going or last on this directory's host, where it follows one of
                # this machine's: a scope names an epic of this daemon.
                epic=self._epic_now if self._ai is None and self._afar is None else "",
                nous=last if isinstance(last, str) else "",
            )
        )
        if asked is None:
            return
        self._ai_new = asked
        self.show(
            f"[dim]Ai-chan: {t('Your next line starts the conversation; `/clear` drops it.')}[/dim]"
        )
        self._draw()

    def ai_now(self) -> str:
        """What `/ai` does as things stand, for the row of the command table."""
        return (
            t("Continue another Ai-chan conversation, or start one")
            if self._ai is not None
            else ""
        )

    def ai_followed(self) -> dict[str, Any] | None:
        """The Ai-chan conversation the log follows, as `aichan.list` answers one, or None."""
        return self._ai

    def follows_ai(self, one: Mapping[str, Any] | None) -> None:
        """Follows one Ai-chan conversation in the log, as picking it from `/ai` does.

        Args:
          one: The conversation, as `aichan.list` answers one; or None to leave the one
            followed for this directory's own host, as `/clear` leaves it.
        """
        if one is None:
            self._moves("", None)
        else:
            self._moves(str(one["slot"]), None, ai=dict(one))
        self._draw()

    def asked_roles(self) -> frozenset[str]:
        """The outworlders asked something now, each by its role."""
        return frozenset(str(one.get("role") or "") for one in self._pending)

    def chat_followed(self) -> str:
        """The chat on the screen, by its id, or "" where the log is not on one."""
        if self._ai is not None or not self.chatting():
            return ""
        return str(self._chat_id or self._chat_now or "")

    def follows_chat(self, chat: str, slot: str | None = None) -> None:
        """Goes to one chat, to carry it on: what `/resume` does with the one picked.

        Args:
          chat: The chat, by its id.
          slot: The host holding it, "" for none; or None to ask this workspace's hosts.
        """
        self._continues(chat, slot)
        self._draw()

    def starts_chat(
        self,
        task: str,
        *,
        agent: str,
        permission: str | None = None,
        worktree: bool | None = None,
        env: str | None = None,
    ) -> None:
        """Starts a new chat of this directory on its first message, and follows it.

        On a host of its own, reached before it is started on, and
        with nothing of the chat that was on the screen.

        Args:
          task: Its first message.
          agent: What answers it, as `-a` spells one.
          permission: What it may touch, as `chat.start` names a mode; the daemon's for None.
          worktree: Whether it works in a worktree of its own.
          env: The environment it works in, as `-e` spells one; the folder itself for None.
        """
        from hmz import where

        self._flow_shown = False
        self._chat_slot = self._chat_id = ""
        self._natives, self._natives_of, self._listed = [], "", False
        self._forgets_prefer()
        if (runs := read_back(agent)) is not None:
            self._chat_runs = runs
        self._moves(where.chat(), None)
        self._said_by_you(task)
        self._starting = True
        self._mine = task
        self._asks(
            "chat.start",
            self._chat_started,
            refused=self._not_started,
            slot=self._slot,
            agent=agent,
            task=task,
            resume=None,
            prefer=None,
            permission=permission,
            worktree=worktree,
            env=env or None,
            remember=True,
        )
        self._draw()

    @work
    async def _makes_ai(self, asked: AiAsked, task: str) -> None:
        """Makes a new Ai-chan conversation by `aichan.create`, and follows it.

        Args:
          asked: The conversation as `/ai` set it up.
          task: The first line said, which is its first message.
        """
        try:
            made = await asyncio.to_thread(ai_chan, "create", **asked.made(task))
        except (LookupError, OSError, RuntimeError, ValueError) as why:
            self.show(f"hmz: /ai: {why}", "red")
            # Still waiting for its first line, which may be said again.
            if self._ai_new is None:
                self._ai_new = asked
                self._draw()
            return
        # The daemon wrote its nous down as the one last used (`ai_chan` of `settings.get`):
        # the next form opens on it.
        one = {
            **asked._asdict(),
            "id": made["id"],
            "workspace": made["workspace"],
            "slot": made["slot"],
        }
        self._moves(str(made["slot"]), None, ai=one)
        self._draw()

    def action_clear(self) -> None:
        """Clears the screen, and in a chat starts another conversation, as Claude Code's does.

        Without ending the one on the screen: it goes on on a host of its own, folds away
        once nobody has looked at it for a while, and is there to be carried on from
        `/resume`. This interface moves to a host of the next conversation's,
        and the line typed after it starts that one.

        Outside a chat there is nothing else for it to clear. A turn carries no context across
        an epic: a flow is handed agents that were made for that run and drops them at the end
        of it, so what is on screen is the whole of what starting over would have thrown away.
        What is running is left running, and what it has done so far is still beside it.

        The screen is one transcript, so what is cleared is that one: clearing every agent's
        would be `/clear` reaching into ones nobody was looking at.
        """
        if self._ai is not None:
            # Left to its host, which folds it away in its own time: this interface follows
            # this directory's own host again.
            self._moves("", None)
            self._draw()
            return
        self._ai_new = None
        if self.chatting():
            self._continuing = None
            # A new chat, with nothing of the last one's: its own host, its own catalogue,
            # its own preference, once the next line starts it.
            self._chat_slot = self._chat_id = ""
            self._natives, self._natives_of, self._listed = [], "", False
            kept = self._kept_here()
            self._forgets_prefer(kept)
            self._chat_runs = self._chat_agent(kept)
            if self._epic_as:
                from hmz import where

                # Which clears the screen, and opens it as it opens.
                self._relinks(where.chat())
                self._draw()
                return
        kept = self._keeping(self._attached)
        kept.lines.clear()
        # And what it was in the middle of saying, which is gone with the lines it was said
        # against: the next part opens its own.
        kept.packed = False
        self.query_one("#transcript", Transcript).clear()
        self._welcome()  # a cleared screen is a screen just opened, and one opens with this
        self._draw()

    def action_stop(self) -> None:
        """Stops the flow on a line typed rather than a key pressed, and asks once for it.

        The key asks twice because a day's work is behind a key that a finger also lands on
        by mistake. Nothing is typed by mistake: writing `/stop` out and sending it is the
        deliberation the second press stands in for, so asking again would be a question with
        one answer.

        Reached only while a flow runs: with none, or with one already stopping, the command
        is not offered and a line naming it is turned down saying which (`refused_stop`).

        The count of presses goes back to nothing, which is what the second press does after
        it stops a flow. A `/stop` is not a press and must not be counted as one -- but
        neither may it leave a press made before it standing, or the press made after it
        would be the second of a gesture the command interrupted.

        Following an Ai-chan conversation it stops her open turn alone, and the conversation
        goes on between turns; and so it does a chat's, which it never ends.
        """
        if self._ai is not None:
            self._asks("stop")
        elif self.chatting():
            self._asks("chat.stop", slot=self._slot)
        else:
            self.action_stop_flow()
        self._presses = 0
        self._draw()  # rather than at the next tick: it was just typed

    def action_stop_flow(self) -> None:
        """Stops the whole flow, not just the turn -- which is the second ctrl+c or `/stop`.

        The turn running now is interrupted and every call of the flow unwinds from where it
        stands, closing what it opened -- for every frontend reading it, since there is one
        run however many are reading. It is let go of here rather than when the runs say so,
        so that the press after this one is the one that does not wait for it to unwind.

        Silent when nothing is running, every caller having its own answer for that: the key
        is mid-gesture and the press after it says what it does, a flow chosen while none runs
        has nothing to say about the one that was not there, and `/stop` looks before it calls
        this and says for itself that there was nothing to stop.
        """
        run = self._run
        if run is None:
            return
        self._run, self._stopping = None, run.number
        self._asks("stop")

    def on_unmount(self) -> None:
        """Lets go of the runs as the interface goes, however it goes.

        Runs held in this process go with it -- nothing else would ever close them -- and
        runs a host holds are left to it and whoever else is reading them. Said to nobody
        rather than to the transcript, which has gone with everything else.
        """
        self._quitting = True
        self._close_btw()
        ai_kept.keeps()
        if self._notices is not None:
            self._notices.close()
        let_go()
        if self._linked is not None:
            self._linked.close()
        self._requests.put(None)

    def _asks(
        self,
        do: str,
        then: Callable[[dict[str, Any]], object] | None = None,
        *,
        refused: Callable[[], object] | None = None,
        quiet: bool = False,
        failed: Callable[[Exception], object] | None = None,
        **said: Any,
    ) -> None:
        """Asks the runs one thing, off the event loop, in the order things were asked.

        One thread asks every request in turn: a request may take as long as what it asks
        does -- a flow is imported to start it -- and two lines typed one after the other
        must reach the run in that order. What it answers is drawn once it has; a refusal is
        said in red, in the words the runs refused it in.

        Args:
          do: What to ask.
          then: What to do with the answer once it has come, on the screen, or None.
          refused: What to do once it has been refused, on the screen, or None.
          quiet: Whether a refusal is to go unsaid, for one that only says it was already so.
          failed: What to do with the refusal itself, on the screen, or None: for one whose
            further fields say more than its words -- an answer refused field by field.
          said: What that takes.
        """
        self._requests.put(({"do": do, **said}, then, refused, quiet, failed))

    def _requested(self) -> None:
        """Asks every request put in, in order, until the interface goes: the one thread."""
        while (asked := self._requests.get()) is not None:
            if callable(asked):
                asked()  # moving to another host, before whatever is asked of it
                continue
            request, answered, refused, hushed, failed = asked
            try:
                answer = (
                    self._chat_asked(request)
                    if str(request["do"]).startswith("chat.")
                    else self._link.asked(request)
                )
            except Exception as why:  # noqa: BLE001 -- a refusal, or runs gone: said either way
                if not hushed:
                    self._on_screen(self.show, f"hmz: {why}", "red")
                if refused is not None:
                    self._on_screen(cast("Callable[..., None]", refused))
                if failed is not None:
                    self._on_screen(cast("Callable[..., None]", failed), why)
                continue
            if answered is not None:
                self._on_screen(cast("Callable[..., None]", answered), answer)

    def _chat_asked(self, request: dict[str, Any]) -> dict[str, Any]:
        """Asks the daemon holding this workspace's chats one thing, on the thread that asks.

        Args:
          request: The method as `do`, and what it takes but the workspace.

        Returns:
          What it answered.
        """
        said = dict(request)
        method = str(said.pop("do"))
        # The chats listed are this machine's, which `/resume` carries on here whatever is
        # followed on another daemon.
        if method in _CHAT_NAMED:
            return _chats(None, method, said)
        afar = None if method in ("chat.list", *_HARNESSED) else self._afar
        workspace = afar[1] if afar is not None else str(self.hmz.workspace)
        return _chats(afar, method, {"workspace": workspace, **said})

    @work
    async def action_flow(
        self, named: str = "", page: str = INSTALLED, task: str = ""
    ) -> None:
        """Opens the flow menu: which flow runs, what its roles are, and where flows come from.

        One menu walked into rather than a sheet per question: what is installed, the roles of
        the one that is opened, and the flowverses more are installed from. Nothing held in it
        is applied until it is saved on the way out, so opening it to look at the flows and
        walking back out again leaves the interface exactly as ready to be typed at as it was.

        Not refused while a flow runs. Choosing one is not offered then -- a flow is chosen in
        order to be started, and there is one going -- so it opens inside the roles of the
        flow that is going, that being where somebody halfway through a run finds out that an
        agent is thinking too little or is allowed too much.

        With a flow and a task, it is a `$` line spelled as a command: the flow starts on the task
        at once where it is set up here, and the menu
        opens on it holding the task where it is not.

        Args:
          named: A flow of your own, as a path, to open the menu already holding.
          page: Which page to open on where no flow is named: what is installed, or the
            flowverses.
          task: What to start the flow named on, or "" to set it up and no more.
        """
        # A chat on the screen is no flow running: choosing one goes to the workspace's
        # host, and the chat goes on by itself.
        running = self._run is not None and not self.chatting()
        if named and running:
            self.show(
                f"hmz: {t('A flow cannot be chosen while one is running.')}", "red"
            )
            return
        if named and task:
            self._quick_flow(named, task)
            return
        chosen = await self._chooses(named, running=running, page=page)
        if chosen is None:
            return  # walked out without saving, which changes nothing at all
        self._took_flow(chosen, running=running)

    async def _chooses(
        self, named: str, *, running: bool, page: str = INSTALLED
    ) -> Chosen | None:
        """Puts the flow menu up and answers with whatever it was saved holding.

        Called from a worker, since it waits on a sheet: `/flow` opens it to be answered, and
        a `$` naming a flow this workspace has never set up opens it for the same reason --
        one menu either way, so that a flow is set up in one place however it was reached for.

        Args:
          named: A flow to open the menu already holding, or "" for the one running, or the
            one in force where none is.
          running: Whether a flow is running, which is what takes the flows away.
          page: Which page to open on where no flow is named.

        Returns:
          The flow, what its roles are given and how the flow itself is set up, or None for a
          menu walked out of -- which changes nothing at all.
        """
        # Opened whether or not there is a backend to run one on: which flow to run is worth
        # reading either way, and the sheet an agent is set up on says for itself that there
        # is nothing installed to set it up as.
        agents, unavailable = await asyncio.to_thread(agents_here)
        agents.update(unavailable)
        kept = await asyncio.to_thread(self._kept_here)
        set_up = await asyncio.to_thread(self._set_up_here, kept)
        # The backup targets there are, read once here: the menu draws them on every key.
        backups = kept.get("backup")
        # What is in hand is what is in hand for the flow the interface is set up on. A menu
        # opened straight into another flow is handed none, and reads what that one was last
        # set up with here -- which is what turning to it would have read.
        # And a menu opened under an epic is on the flow that epic runs, which another frontend may
        # have started and is then not the one in hand.
        going = self._run.flow if running and self._run is not None else ""
        flow = named or going or self._flow_named
        holding = flow == self._flow_named
        # What every flow declares is asked afresh for the menu, and the one it opens on
        # asked now, off the event loop, for the menu to find it answered.
        forget_declared()
        if flow:
            await asyncio.to_thread(declared_of, flow)
        chosen = await self.push_screen_wait(
            Flows(
                flow,
                self._models if holding else {},
                self._params if holding else None,
                agents,
                set_up,
                envs=self._envs if holding else None,
                budget=self._budget if holding else None,
                profile_flow=self._profile_flow if holding else False,
                profile_environment=self._profile_environment if holding else False,
                backup=self._backup if holding else None,
                backups=cast("dict[str, Any]", backups)
                if isinstance(backups, dict)
                else None,
                unavailable=frozenset(unavailable),
                running=running,
                # A flow that was named has been chosen, so what is left to answer is what
                # drives it -- and one named as a path is not in the list to choose from at
                # all, so a menu that opened on that list would be offering to undo it.
                inside=bool(named),
                page=page,
            )
        )
        # What was updated or uninstalled there is no longer one to count.
        self._recounts_updates()
        return chosen

    @on(Flows.Told)
    def _took_flows(self, event: Flows.Told) -> None:
        """Says what the flow menu did as it was asked for: installed, fetched, taken away.

        Args:
          event: What it did, line by line.
        """
        for one in event.lines:
            self.show(one)
        # Said by the Flows page too, as each thing lands: what it updated or uninstalled is
        # no longer one to count.
        self._recounts_updates()

    @work
    async def _quick_flow(self, named: str, task: str) -> None:
        """Starts one flow on what was typed after its name, setting it up first if it needs to.

        The whole of what `$ralph_loop fix the build` is: that flow, said that. A
        flow this workspace has already set up runs on the spot -- the menu would be answers
        already given -- and one it has not opens that menu inside it, holding the line that
        was typed until it is saved, since a flow nobody has answered for is a flow with no
        agents to run on.

        Args:
          named: The flow, by the name it is offered under.
          task: What to start it on, or "" for a `$` that named a flow and said nothing after
            it -- which is choosing that flow and no more, there being nothing to start on.

        Note:
          The line is already in the transcript: it went down as it was typed, before this.
        """
        if named == self._flow_named and self._set_up:
            # The flow set up here already, as it is held: what the menu would be saved with
            # is what is in hand, a flow named by its path included.
            if self._run is not None and not self.chatting():
                self.show(
                    f"hmz: {t('A flow cannot be chosen while one is running.')}", "red"
                )
            elif task:
                self._starts(task)
            else:
                self.show(self._task_wanted(named))
            return
        # A path is a flow of your own, which `/flow` takes as well as a name it offers.
        path = "/" in named and await asyncio.to_thread(
            lambda: Path(named).expanduser().exists()
        )
        if not path and not any(one.name == named for one in self.hmz.flows.all()):
            # Said the way `/nosuchcommand` is: the sigil was meant, and the name after it is
            # the half to correct. A path is not one of the answers -- it would swallow the
            # prose after it -- so `/flow` is where a flow of your own by path is reached.
            from hmz.model.verses import renamed

            # And a name said the way it was before the `@` is told what it is now, as `-f`
            # tells it.
            there = await asyncio.to_thread(
                lambda: [one.name for one in self.hmz.verses.all()]
            )
            now, whose = renamed(named, there), named.partition("/")[0]
            said = (
                t(
                    "No such flow: {name}; a flow of {whose} is called {now} now.",
                    name=named,
                    whose=whose,
                    now=now,
                )
                if now != named
                else t("No such flow: {name}.", name=named)
            )
            self.show(f"hmz: {said}", "red")
            return
        if self._run is not None and not self.chatting():
            # The same answer `/flow <name>` gives while one runs, since it is the same thing
            # being asked for: two ways of choosing a flow that did opposite things would be
            # one of them ending a day's work on a line meant to queue the next one up.
            self.show(
                f"hmz: {t('A flow cannot be chosen while one is running.')}", "red"
            )
            return
        chosen = await asyncio.to_thread(
            lambda: self._remembered_for(named, self._remembered(named))
        )
        if chosen is None:
            chosen = await self._chooses(named, running=False)
            if chosen is None:
                # Walked out of the menu, so nothing was chosen and nothing runs. Said, or a
                # line that was typed to start something would have vanished without a word.
                self.show(
                    f"[dim]{t('The flow is not set up, and nothing started.')}[/dim]"
                )
                return
        self._took_flow(chosen, running=False, starting=task)

    def _set_up_here(self, kept: Mapping[str, Any]) -> dict[str, Any]:
        """What every flow this workspace has set up was last set up with, by flow.

        Asked of the daemon -- what each was set up with (`flows.get`) -- off the event loop,
        as the flow menu opens.

        Args:
          kept: What the daemon answered `settings.get` with just now, which names the flows.
        """
        names: object = kept.get("flows")
        if not isinstance(names, list):
            return {}
        return {
            str(name): self.settings.flows().get(str(name)) or {}
            if _by_path(str(name))
            else _remembered_of(declaration(str(name)))
            for name in cast("list[object]", names)
        }

    def _remembered(self, flow: str) -> _Remembered:
        """What this workspace last set one flow up with.

        Asked of the daemon (`flows.get`), which sets up only the flows on offer: one named by
        its path is read where it is written, in this process.

        Args:
          flow: The flow, by its name or its path.
        """
        if not _by_path(flow):
            return _Remembered.of(_remembered_of(declaration(flow)))
        held = self.settings
        return _Remembered(
            held.agents(flow),
            held.envs(flow),
            held.params(flow),
            held.budget(flow),
            held.profile_flow(flow),
            held.profile_environment(flow),
            held.backup(flow),
        )

    def _remembered_for(self, flow: str, set_up: _Remembered) -> Chosen | None:
        """What one flow would run as here, or None for one this workspace must be asked about.

        Args:
          flow: The flow, by the name it is offered under.
          set_up: What this workspace last set it up with, as the daemon keeps it.

        Returns:
          The flow, what its roles are given and how it is set up -- exactly what the menu
          would have been saved holding -- or None for a flow to put that menu up about: one
          this workspace has never set up, one that has grown, lost or renamed a role since
          it last was, one whose kept params no longer read back through the model it
          declares now, and one given no budget that needs one. A settings file is a
          convenience, and one that no longer fits the flow is a question to ask again rather
          than a run to start on half an answer.
        """
        declared = declared_of(flow)
        agents, envs = set_up.agents, set_up.envs
        if declared is None:
            # A flow that will not load says nothing about what it declares, so nothing here
            # can tell whether it is set up. Running it is where that is said, exactly as it
            # is for the flow already in force.
            return Chosen(
                flow,
                agents,
                envs,
                budget=budget_from(set_up.budget),
                profile_flow=set_up.profile_flow,
                profile_environment=set_up.profile_environment,
                backup=set_up.backup,
            )
        if set(agents) != set(declared.roles):
            return None
        if any(role.required and role.name not in envs for role in declared.envs):
            return None
        written_ = set_up.params
        params = params_of(flow, written_)
        if written_ and params is None and params_model(flow) is not None:
            # Set up with params this flow no longer accepts, which is one that has dropped,
            # renamed or retyped a param since. Nothing here can guess what the answer that no
            # longer reads was meant to say, so it is asked where it is asked.
            return None
        budget = budget_from(set_up.budget)
        if budget is None:
            # Every flow is given one to be set up: the one that ran
            # without was the chat, which is no flow now.
            return None
        return Chosen(
            flow,
            agents,
            envs,
            params,
            budget,
            set_up.profile_flow,
            set_up.profile_environment,
            set_up.backup,
        )

    def _took_flow(self, chosen: Chosen, *, running: bool, starting: str = "") -> None:
        """Applies what the flow menu was saved with, and writes it down.

        Args:
          chosen: The flow, what its roles are given, and how the flow itself is set up.
          running: Whether a flow was running when the menu opened, which is what decides
            between starting fresh and changing the agents under a run.
          starting: What to start the flow on now that it is set up, for a `$` line that
            named the flow and said what to do in one go, or "" to leave it waiting to be
            told -- which is what every other way of choosing a flow leaves it doing.
        """
        import json

        same = (
            chosen.flow,
            chosen.agents,
            chosen.envs,
            chosen.params,
            chosen.budget,
            chosen.profile_flow,
            chosen.profile_environment,
            chosen.backup,
        ) == (
            self._flow_named,
            self._models,
            self._envs,
            self._params,
            self._budget,
            self._profile_flow,
            self._profile_environment,
            self._backup,
        )
        if chosen.flow != self._flow_named:
            self._harnessed = {}
        # Nothing running is stopped for it: a run another frontend started while the menu
        # was up is theirs as much as anybody's, and starting this one is refused while it
        # goes rather than ending it. Read again whether or not it is the same flow: a fetch
        # or an edit since may have given it roles the menu was just saved with.
        self._declared = declared_of(chosen.flow)
        self._flow_named = chosen.flow
        self._models, self._envs = dict(chosen.agents), dict(chosen.envs)
        self._params, self._budget = chosen.params, chosen.budget
        self._profile_flow = chosen.profile_flow
        self._profile_environment = chosen.profile_environment
        self._backup = chosen.backup
        if _by_path(chosen.flow):
            # No flow on offer for the daemon to set up: written where it is read.
            self.settings.remember(
                chosen.flow,
                self._models,
                self._envs,
                json.loads(chosen.params.model_dump_json())
                if chosen.params is not None
                else None,
                json.loads(chosen.budget.model_dump_json())
                if chosen.budget is not None
                else {},
                profile_flow=chosen.profile_flow,
                profile_environment=chosen.profile_environment,
                backup=chosen.backup,
            )
        else:
            self._sets_up(
                chosen.flow,
                agents={role: written(runs) for role, runs in self._models.items()},
                envs=self._envs,
                # As JSON, which is what a settings file holds and reads back through the model.
                params=json.loads(chosen.params.model_dump_json())
                if chosen.params is not None
                else None,
                budget=json.loads(chosen.budget.model_dump_json())
                if chosen.budget is not None
                else None,
                profile_flow=chosen.profile_flow,
                profile_environment=chosen.profile_environment,
                # None is the defaults, left for whatever they are when an epic starts.
                backup=list(chosen.backup) if chosen.backup is not None else None,
            )
        if running:
            self._reconfigured()
        elif not same and not starting:
            self.show(self._task_wanted(chosen.flow))
        self._draw()
        if starting:
            # Said already, `$` and all, so it starts rather than being written down twice.
            self._starts(starting)

    @work(group="sets-up", exclusive=True)
    async def _sets_up(self, flow: str, **said: Any) -> None:
        """Writes down what this workspace runs a flow with, on the daemon (`flows.setup`).

        Off the event loop, and after it is in hand here: what is held is what runs next,
        whatever the daemon says. Where it was not written -- a daemon not reached, a set-up
        it refused -- that is said.

        Args:
          flow: The flow, by the name it is offered under.
          **said: What it is set up with, as `flows.setup` takes it.
        """
        try:
            await asyncio.to_thread(sets_up_here, str(self.hmz.workspace), flow, **said)
            # What the daemon said this workspace last set the flow up with is that no longer.
            forget_declared(flow)
        except (LookupError, OSError, RuntimeError, ValueError) as why:
            self.show("[dim]" + escape(t("Not saved: {why}", why=str(why))) + "[/dim]")

    @staticmethod
    def _task_wanted(flow: str) -> str:
        """What is said of a flow set up and given nothing to do: how to give it a task.

        A line said is the chat's, so the task is given the flow by
        name, as a `$` line or `/flow` spells it.

        Args:
          flow: The flow, as it is named.

        Returns:
          The line, as markup.
        """
        return f"[dim]{t('Flow set up; `/flow {flow} <task>` starts it.', flow=escape(flow))}[/dim]"

    def _reconfigured(self) -> None:
        """Says what becomes of agents changed under a run that is going.

        A run is handed a driver per role as it starts -- the CLI, the account, the model and
        the effort -- and every session of that role is opened on it for as long as the run
        goes. Nothing under a running flow can be swapped for another without the flow
        noticing, so what was changed is written down and is what the next run starts on.
        """
        self.show(
            f"[dim]{t('The running epic keeps its roles; changes apply to the next epic.')}[/dim]"
        )

    def _asks_to_install(self) -> None:
        """Asks whether to install hmz where a daemon asks it, over whatever is on the screen.

        One daemon at a time, and the question goes, unanswered, once its daemon no longer
        asks.
        """
        names = asking()
        shown = self._installing
        if shown is None:
            if names:
                self._installing = Installs(names[0])
                self._installs(self._installing)
        elif shown.daemon not in names and shown is self.screen:
            shown.dismiss(None)

    @work
    async def _installs(self, asked: Installs) -> None:
        """Puts the question up, and gives its daemon the answer: esc is not now."""
        said = await self.push_screen_wait(asked)
        # Nothing to one that no longer asks, as where the question went unanswered.
        remotes().answer(asked.daemon, said == "yes")
        self._installing = None

    @work
    async def _asks_about_reports(self) -> None:
        """Asks, once, whether Humanize reports its own failures.

        Only where nobody has been asked yet, and only here: the interface is the one thing
        Humanize has that has somebody at it. A headless run reports if this was answered yes
        and is silent otherwise -- silence is not consent, and a question nobody is there to
        answer is a run that has stopped.

        Left unanswered by esc, which is asked again next time rather than taken as a no. And
        what the interface knows about the machine is said here either way, so that a report
        made later carries it: registered rather than gathered, so nothing is looked at on a
        machine that reports nothing.

        The answer is this machine's daemon's to keep (`reports` of `settings.*`); what this
        process reports is its own, started or stopped here on what the daemon keeps.
        """
        telemetry.about("machine", _machine)
        answer: object = self._opened_on.get("reports")
        if isinstance(answer, bool):
            telemetry.answered(enable_sentry=answer)
            return
        if "reports" not in self._opened_on:
            # A daemon not reached says nothing of what was answered: not a question to put.
            return
        said = await self.push_screen_wait(Reports())
        if said is None:
            return  # asked again next time: walking away is not an answer
        try:
            await asyncio.to_thread(
                keeps_here, str(self.hmz.workspace), reports=said == "on"
            )
        except (LookupError, OSError, RuntimeError, ValueError) as why:
            self.show(f"hmz: {escape(str(why))}", "red")
            return  # not written down, so asked again next time
        telemetry.answered(enable_sentry=said == "on")
        told = (
            t("Error reporting is enabled, and `/settings` turns it off.")
            if said == "on"
            else t("Error reporting is disabled, and `/settings` turns it on.")
        )
        self.show(f"[dim]{told}[/dim]")

    def action_settings(self, page: str = "") -> None:
        """Opens every setting Humanize has, which is what `/settings` is for.

        Five pages: what is true of this machine, what is remembered about this workspace,
        the accounts agents run as, the machines environments go on, and where a turn goes
        when it cannot run -- opened on the screen of them all, or inside the one named, so
        that the page somebody came for is not a walk away. Not refused while a flow runs --
        what lands at once does not touch what is running, and what does not says when it
        will. What it was answered with comes back as a message rather than to here.

        The flowverses were a page here once, and are `/flow`'s now: asked for by that name,
        the flow menu opens on them, saying so, rather than refusing a word somebody's fingers
        know.

        Args:
          page: Which page to open inside, by its name, or "" for none of them.
        """
        if page.lower() == MOVED:
            if self._run is not None:
                self.show(
                    "hmz: "
                    + t(
                        "Flowverses are on `/flow` now, which offers them while no flow runs."
                    ),
                    "red",
                )
                return
            self.show(f"[dim]{t('Flowverses are on `/flow` now.')}[/dim]")
            self.action_flow(page=VERSES)
            return
        opens = page_of(page) if page else None
        if page and opens is None:
            self.show(
                "hmz: "
                + t(
                    "`/settings` has no page {page}; the pages are {pages}.",
                    page=repr(page),
                    pages=", ".join(_PAGES),
                ),
                "red",
            )
            return
        agents, unavailable = agents_here()
        agents.update(unavailable)
        self.push_screen(
            Adjusts(agents, page=opens, unavailable=frozenset(unavailable))
        )

    @on(Adjusts.Settled)
    def _took_settings(self, event: Adjusts.Settled) -> None:
        """Does what the settings menu was holding, at once wherever it can be done at once.

        Args:
          event: What it answered with: only what was changed, and what the pages that
            write for themselves did.
        """
        said = event.said
        for one in said.told:
            self.show(one)
        if not self._chat_id:
            # What the pages wrote for themselves is the next chat's, and with no chat had
            # here yet the next line starts it: a chat that is going keeps its own.
            kept = self._kept_here()
            self._chat_runs = self._chat_agent(kept)
            if self._prefer_from == "settings":
                self._prefer = _prefer_of(kept)
            self._draw()
        if said.enable_sentry is not None:
            # Written down by the menu, on the daemon; reporting from this process starts or
            # stops now rather than at the next start.
            telemetry.answered(enable_sentry=said.enable_sentry)
            told = (
                t("Error reporting is enabled.")
                if said.enable_sentry
                else t("Error reporting is disabled.")
            )
            self.show(f"[dim]{told}[/dim]")
        if said.notifications is not None:
            self._wanted = preferences({"notifications": said.notifications})
        if said.details is not None:
            # Written down by the menu, on the daemon.
            self._details = said.details
            told = (
                t("Details are on: tool calls, thinking and backend output are shown.")
                if said.details
                else t("Details are off: only the responses of turns are shown.")
            )
            self.show(f"[dim]{told}[/dim]")
            self._draw()  # and the status line says which mode this is in from now on
        if said.forget:
            # Forgotten by the menu, on the daemon. What this interface opened on is already
            # in hand, so it is the next one that opens without it.
            self.show(
                "[dim]"
                + t(
                    "Cleared the settings saved for this folder; Humanize opens "
                    "without them next time."
                )
                + "[/dim]"
            )
        for cli, name in said.corrected:
            self._asks_again(cli, name)

    @work
    async def _asks_again(self, cli: str, name: str) -> None:
        """Asks a corrected account's CLI what it runs now, and says what it answered.

        In the background, as a new account's are: the list kept was the answer of where the
        account signed in before, and an agent offered models from a gateway it has left is
        an agent whose first turn fails.

        Args:
          cli: The backend.
          name: The account.
        """
        runs, why = await asks(cli, name)
        named = {"cli": escape(cli), "name": escape(name)}
        if runs:
            self.show(
                f"[dim]{t('{cli} supports {n} models as {name}.', n=runs, **named)}[/dim]"
            )
        elif why:
            self.show(
                "hmz: "
                + t(
                    "Could not get models for {cli} as {name}: {why}; retry from the "
                    "model row of an agent using this account.",
                    why=escape(why),
                    **named,
                )
            )
        else:
            self.show(
                "hmz: "
                + t(
                    "Could not get models for {cli} as {name}; retry from the model "
                    "row of an agent using this account.",
                    **named,
                )
            )

    @work
    async def action_epics(
        self, daemon: str = "", at: str = "", *, elsewhere: bool = False
    ) -> None:
        """Opens the runs of this directory or this machine, which is what `/epics` is for.

        Every run of a flow here, newest first: what it was and how it went, with enter
        going into one. Read while a flow runs -- what has already happened does not change
        under one -- but a run picked up is a flow started, so that half is refused while one
        is going, on the sheet where it was asked for. Whether one is going is asked there
        rather than handed over, since this list outlives the run it was opened during.

        Or of another daemon, reached by its routes: the one named `@<name>`, or the one last
        turned to, which the list is turned between from a button of its own.

        Args:
          daemon: The daemon, as `@<name>`, or "" for the one last listed.
          at: An epic of this machine to go straight into, by name, or "" for the list.
          elsewhere: Whether that epic ran in another directory.
        """
        if at:
            self._daemon = LOCAL_DAEMON
        if daemon:
            named = daemon.removeprefix("@")
            if not daemon.startswith("@") or named not in daemon_names():
                names = ", ".join(f"@{one}" for one in daemon_names())
                self.show(
                    "hmz: "
                    + t(
                        "`/epics` takes a daemon as `@<name>`; the daemons are {names}.",
                        names=names,
                    ),
                    "red",
                )
                return
            self._daemon = named
        elif self._daemon not in daemon_names():
            # Taken away since it was listed.
            self._daemon = LOCAL_DAEMON
        while True:
            said = await self.push_screen_wait(
                Epics(
                    running=lambda: (
                        self._run is not None and not self._slot and self._afar is None
                    ),
                    unseen=self._unseen,
                    at=at,
                    elsewhere=elsewhere,
                )
                if self._daemon == LOCAL_DAEMON
                else RemoteEpics(self._daemon)
            )
            at = ""
            if said is None or said.doing or not said.daemon:
                break
            for one in said.said:
                self.show(one)
            self._daemon = said.daemon
        # Whatever was done there -- a run taken away, a run exported -- the last run here
        # may be another one now.
        self._looks_for_resume()
        if said is None:
            return
        for one in said.said:
            self.show(one)
        if said.doing == FOLLOWS:
            # Shown as an epic of this machine is, over the session that daemon is reached by.
            self._moves(said.slot, (said.daemon, said.there), said.start)
            told = t(
                "Following {there} on {daemon}; esc comes back.",
                there=escape(said.there),
                daemon=escape(said.daemon),
            )
            self.show(f"[dim]{told}[/dim]")
            return
        if self._afar is not None and said.epic is not None:
            # An epic of this machine, picked up here rather than there.
            self._moves("", None)
        if said.doing == RESUMES and said.epic is not None:
            self._resumes_epic(said.epic)

    def opens_chat(self, chat: str, slot: str | None = None) -> None:
        """Puts one chat of this directory on the log: what picking it on `/resume` does.

        Args:
          chat: The chat, by its id.
          slot: The host holding it as `chat.list` said it, "" for none; or None to ask the
            hosts of this workspace.
        """
        self._continues(chat, slot)
        self._draw()

    def opens_epic(
        self, epic: str, slot: str | None = None, *, here: bool = True
    ) -> None:
        """Opens one epic of this machine, from a list of them elsewhere in the interface.

        On the log, where a host of this directory goes with it; otherwise as `/epics` goes
        into one, which is where an epic that ended is read, carried on and exported.

        Args:
          epic: The epic, by name.
          slot: The host of this directory that goes with it, or None for none.
          here: Whether it ran in this directory.
        """
        if slot is None:
            self.action_epics(at=epic, elsewhere=not here)
            return
        self._unseen.discard(epic)
        if (slot, None) != (self._slot, self._afar):
            self._moves(slot, None)
        self._draw()

    def showing(self) -> str:
        """The chat or the epic on the log, by its id or its name; "" for neither."""
        if self.chatting():
            return self._chat_now or self._chat_id
        return self._epic_now

    def _hears_notice(self, daemon: str, notice: dict[str, Any]) -> None:
        """Hands a notice of a kind wanted, as a daemon tells it on a thread, to the screen.

        What is wanted is asked of this machine's daemon here, off the screen's thread, as
        another interface may have changed it; or, where it is not reached, what it last said.

        Args:
          daemon: The daemon that told it, "" for this machine's.
          notice: The notice, as the daemon said it.
        """
        said = self._kept_here().get("notifications")
        if isinstance(said, dict):
            self._wanted = preferences({"notifications": said})
        wanted = self._wanted
        if not self._quitting and wanted["kinds"].get(str(notice.get("kind")), True):
            told = {**notice, "daemon": daemon}
            self.call_from_thread(self._notified, told, system=wanted["system"])

    def _notified(self, notice: dict[str, Any], *, system: bool) -> None:
        """Tells of one notice, where its epic or chat is not the one on the screen.

        A card in the corner, and a dot on its epic in `/epics` until that is opened -- a
        chat is no epic, and has no row there to dot; and,
        unless the system is turned off in Notifications, the terminal's bell and a system
        notification of it, which a terminal that knows the sequence shows.

        Args:
          notice: The notice, as its daemon said it, with `daemon`: "" for this machine's.
          system: Whether the system is told too.
        """
        shown = self._shows(notice)
        # The list of every chat and epic reads them again, and marks this one unread: this
        # machine's, which is the one it lists.
        if not notice.get("daemon"):
            lists_told(self, notice, unread=not shown)
        if shown:
            return
        kind = str(notice.get("kind") or "")
        epic = str(notice.get("epic") or "")
        # Dotted by its name, which is told apart only among this machine's epics.
        if epic and not notice.get("daemon"):
            self._unseen.add(epic)
            if isinstance(self.screen, Epics):
                self.screen.marks()
        about = str(notice.get("text") or notice.get("task") or "")
        where = Path(str(notice.get("workspace") or "")).name
        if notice.get("daemon"):
            # Of another machine: which, beside the workspace there.
            where = f"{notice['daemon']}:{where}"
        said = _DOT.join(
            one for one in (str(notice.get("flow") or ""), where, about) if one
        )
        title = _told(kind)
        self.notify(
            escape(said) or title,
            title=title,
            severity="error" if kind == "failed" else "information",
        )
        if system:
            # Through the terminal, while it is not what is being looked at (`own.py`).
            own.tells(self, os.environ, f"hmz: {title}", said)

    def _shows(self, notice: Mapping[str, Any]) -> bool:
        """Whether a notice's epic or chat is the one on the screen.

        That of the host attached to, on its log or on the monitor rather than under a menu
        -- by which it is rather than by the workspace, since every chat is on a host of its
        own and one turn done in another of them is news here; and of the daemon it is on.
        """
        epic, chat = str(notice.get("epic") or ""), str(notice.get("chat") or "")
        here = self._afar[0] if self._afar is not None else ""
        return (
            str(notice.get("daemon") or "") == here
            and (
                (bool(epic) and epic == self._epic_now)
                or (bool(chat) and chat == self._chat_now)
            )
            and (len(self.screen_stack) == 1 or isinstance(self.screen, Monitoring))
        )

    def action_resume(self, argv: Sequence[str] = ()) -> None:
        """Carries the last run here of a flow that can be picked up on: what `/resume` is for.

        `/epics` already offers this of whichever run you go into, and needing to find that
        row is the whole of what is wrong with it: a loop is left running overnight, the
        machine goes down, and what somebody who comes back to a stopped one wants is the
        work carried on rather than a list to look for it in. So this is the last run here of
        a resumable flow and no other -- a conversation had since is not a run to carry on,
        and there is nothing to choose, which is why it is a command rather than a row -- and
        a run that cannot be carried on says why rather than quietly handing the one before
        it over: a loop resumed from the day before yesterday because yesterday's died early
        is a day's work thrown away without anybody being told.

        Args:
          argv: Whatever was typed after the command, which is nothing: said back rather
            than dropped, since a run named here and quietly ignored would be somebody
            watching a different run start than the one they asked for.
        """
        if argv:
            self.show(
                "hmz: "
                + t(
                    "`/resume` takes no arguments; it resumes the last epic here, and "
                    "`/epics` chooses another."
                ),
                "red",
            )
            return
        if self.chatting():
            # What the harness's own `/resume` is in a chat: one of the chats had here, picked
            # and carried on.
            self._resumes_chat()
            return
        # Looked for again rather than taken from what the list was drawn from: that is as
        # it was, and this is somebody asking about now.
        # And what it finds is what the list goes by from now, over anything still looking.
        self._resume_looks += 1
        self._resumes_last()

    @work(group="carry", exclusive=True)
    async def _resumes_last(self) -> None:
        """Finds the last run here that `/resume` would carry on, off the screen, and carries it on.

        Off the screen because the daemon is asked: which runs this workspace has, and what
        the flow of each says now. What it finds is what the list goes by, unless a look
        begun since has already said.
        """
        looking = self._resume_looks
        try:
            epic, ran, why = await asyncio.to_thread(self._last_run)
        except _UNREACHED as failed:
            self.show(f"hmz: {failed}", "red")
            return
        if looking == self._resume_looks:
            self._no_resume = why
        if epic is None or ran is None:
            self.show(f"hmz: {why}", "red")
            return
        self._carries_on(epic, ran)

    def _last_run(self) -> tuple[Path | None, Ran | None, str]:
        """The last run here that `/resume` would carry on, or why there is none.

        Past every run of a flow that neither was nor is one to pick up -- a conversation had
        since -- and no further: a run of one that was or is is the one this settles on, and
        says for itself what stands in its way.

        As the daemon lists this workspace's runs, newest first, a page at a time: never a
        chat, which is listed among the chats.

        Returns:
          The run, by the directory it is written in, what it was, and "" -- or None, None
          and why not, in the words `/resume` says it in.

        Raises:
          LookupError, OSError, RuntimeError, ValueError: If the daemon was not reached.
        """
        workspace = str(Path.cwd())
        resumes: dict[str, bool] = {}
        found: dict[str, Any] | None = None
        offset = 0
        while found is None:
            said = _rpc(
                LOCAL_DAEMON,
                "runs.list",
                {"workspace": workspace, "offset": offset, "limit": 200},
            )
            page = cast("list[dict[str, Any]]", said.get("runs") or [])
            if not page and not offset:
                return (
                    None,
                    None,
                    t("No flow has run here, so there is nothing to resume."),
                )
            for row in page:
                flow = str(row.get("flow") or "")
                if flow not in resumes:
                    resumes[flow] = self._picks_up(flow)
                if row.get("resumable") or resumes[flow]:
                    found = row
                    break
            offset += len(page)
            if found is None and (not page or offset >= int(said.get("total") or 0)):
                return (
                    None,
                    None,
                    t(
                        "No epic here was of a flow that can be resumed, so there is "
                        "nothing to resume."
                    ),
                )
        # Why a run cannot be carried on is settled in one place for both ways in, so that a
        # run walked into on `/epics` is turned down for the same reasons in the same words.
        ran, why = self._unresumable(Path(str(found["name"])))
        if ran is None or why:
            return None, None, why
        return ran.at, ran, ""

    @work(group="resume", exclusive=True)
    async def _looks_for_resume(self) -> None:
        """Looks for the run `/resume` would carry on, off the screen, for the list to offer it.

        Off the screen because finding it asks the daemon, which reads the flow it was of,
        and reading a flow is running it. Whatever it finds is what the list goes by until it
        is looked for again. Only the list: a line naming the command looks again for itself,
        since what this found may be from before a run somebody else started here.

        And only if nothing looked since it began: a look that took longer than a later one
        found out less.
        """
        self._resume_looks += 1
        looking = self._resume_looks
        try:
            *_, why = await asyncio.to_thread(self._last_run)
        except Exception as failed:  # noqa: BLE001 -- a daemon not reached is said on use
            self.log(f"failed to look for an epic to resume: {failed}")
            why = ""
        if looking == self._resume_looks:
            self._no_resume = why
            self._draw()

    @staticmethod
    def _picks_up(flow: str) -> bool:
        """Whether one flow says now that it can be picked up, as the daemon sets it up here.

        Asked of the flow rather than read off the run, as it is wherever it is said: a flow
        is a file on disk, and one marked resumable since that run is one whose older runs
        can be carried on now.

        Args:
          flow: The flow, as the run named it.

        Returns:
          Whether it is resumable, and False for one that will not load at all -- a flow that
          cannot be read cannot be run, which is what carrying on would come to -- or that the
          daemon could not be asked of.
        """
        try:
            declared = _rpc(
                LOCAL_DAEMON, "flows.get", {"workspace": str(Path.cwd()), "name": flow}
            )
        except _UNREACHED:
            return False
        return bool(declared.get("resumable"))

    @staticmethod
    def _unresumable(epic: Path) -> tuple[Ran | None, str]:
        """What one run was, and what stands in the way of carrying it on, if anything does.

        As the daemon says it: `runs.get` for the run, whether it left anything to pick up
        and whether it came from another machine, and `flows.get` for whether its flow can
        be picked up now -- where its flow is on offer here, as `flows.list` says; one given
        by its path or git ref goes by what the run recorded, and the daemon starting it
        says the rest. Asked on a thread of its own, never the screen's.

        Args:
          epic: The run, by the directory it is written in, whose name is the epic's.

        Returns:
          The run as it was written down, or None where it cannot be read, and why it cannot
          be carried on, or "" where it can.
        """
        try:
            whole = _rpc(LOCAL_DAEMON, "runs.get", {"name": epic.name})
        except _UNREACHED:
            return None, t(
                "{name} cannot be read, so there is nothing to resume.", name=epic.name
            )
        ran = ran_of(whole)
        workspace = str(Path.cwd())
        try:
            offered = {
                str(one.get("name") or "")
                for one in _rpc(
                    LOCAL_DAEMON, "flows.list", {"workspace": workspace}
                ).get("flows")
                or ()
            }
            # A flow given by its path or its git ref is on offer nowhere: taken at what the
            # run recorded of it, it is left to the daemon to load by that as it starts, and
            # to refuse in its own words where it will not.
            declared = (
                _rpc(
                    LOCAL_DAEMON,
                    "flows.get",
                    {"workspace": workspace, "name": ran.flow},
                )
                if ran.flow in offered
                else {"resumable": ran.resumable}
            )
        except _UNREACHED as why:
            # Said as the daemon says it rather than as a flow that cannot resume: one on
            # offer that will not load is not one that changed its mind.
            return ran, t("{name} cannot be resumed: {why}", name=ran.name, why=why)
        if not declared.get("resumable"):
            return ran, t(
                "{flow} does not support resuming, so {name} cannot be resumed.",
                flow=ran.flow,
                name=ran.name,
            )
        if why := str(whole.get("foreign") or ""):
            return ran, t(
                "{name} cannot be resumed here: {why}", name=ran.name, why=why
            )
        # A journal with nothing in it is a run killed before it wrote down where it had got
        # to, and carrying it on would be a run starting from the top wearing a line that
        # says which run it came from -- a record of something that did not happen.
        if not whole.get("picks_up"):
            return ran, t(
                "{name} has no saved state to resume; enter a task to start the flow "
                "from the beginning.",
                name=ran.name,
            )
        return ran, ""

    @work(group="carry", exclusive=True)
    async def _resumes_epic(self, epic: Path) -> None:
        """Carries on one run walked into on `/epics`, once the daemon has said it can be.

        Args:
          epic: The run, by the directory it is written in.
        """
        # Before anything is asked, as `_carries_on` refuses it.
        if self._mid_run():
            return
        ran, why = await asyncio.to_thread(self._unresumable, epic)
        if ran is None or why:
            self.show(f"hmz: {why}", "red")
            return
        self._carries_on(ran.at, ran)

    def _carries_on(self, epic: Path, ran: Ran) -> None:
        """Runs the flow of one run again, picking up what that run left behind.

        Which is a run of its own: a flow's epic is one run and is never reopened -- a chat
        is, which `_continues` carries on -- so this is the flow started again from the
        journal of the run being picked up, writing into an epic of its own that says which
        one it came from.

        The flow, what its roles were given, its params, its budget and what it was asked to
        do all come from the run rather than from what the interface happens to be set up
        on: picking up a run means running what ran, and an agent swapped under it would be
        a different run wearing its name -- and one the journal would not pick up from.

        What stands in the way of carrying one on is read by `_unresumable` and nowhere else,
        whether the run was named by `/resume` or walked into on `/epics`: two ways in that
        turned the same run down for different reasons would be two answers to one question.

        Args:
          epic: The run to pick up, by the directory it is written in.
          ran: What it was, where `_unresumable` has just said nothing stands in its way.
        """
        # Checked again, since it is the one refusal that is about now rather than about the
        # record: a run picked up is a flow started, and one may have started meanwhile.
        if self._mid_run():
            return
        self._set_up_as(ran)
        # Off a chat's own host, to the workspace's, where flows run: `_flow` moves there,
        # and what is said here is said there.
        self._flow_shown = True
        if self._slot:
            self._relinks("")
        told = t(
            "Resuming {name}, running {flow} from saved state.",
            name=escape(ran.name),
            flow=escape(ran.flow),
        )
        self.show(f"[dim]{told}[/dim]")
        self._flow(ran.task, resume=epic)

    def _set_up_as(self, ran: Ran) -> None:
        """Sets this interface up to run what one run ran: its flow, its agents, everything.

        Args:
          ran: The run, as it was written down.
        """
        # Named here rather than at the top of the file: `backends` is a local elsewhere in
        # this class, and an agent at no rung has to be written back out as `auto` or the
        # spec it goes into is `MODEL:`, which nothing can read again.
        from hmz.coganchor import backends
        from hmz.model.budget import Budget

        self._flow_named = ran.flow
        self._declared = declared_of(ran.flow)
        self._models = {
            one.agent: Runs(
                f"{one.backend}/{one.model}:{backends.written(one.effort)}",
                one.provider,
            )
            for one in ran.agents
        }
        self._envs = {
            role: spec
            for role, _, spec in (one.partition("=") for one in ran.envs)
            if spec
        }
        self._params = params_of(ran.flow, ran.params)
        try:
            self._budget = Budget.model_validate(ran.budget) if ran.budget else None
        except ValueError:
            self._budget = None
        # Profiled as the run it goes on from was, so its trace is one trace of one kind.
        self._profile_flow = ran.profile_flow
        self._profile_environment = ran.profile_environment
        self._backup = self.settings.backup(ran.flow)

    @work
    async def _resumes_chat(self) -> None:
        """Puts up the earlier chats of this directory, newest first, and carries one on.

        As `chat.list` answers them, asked off the screen; the one
        on the screen is among them, ticked as the one already had, so that what the list
        offers of a chat -- renaming, forking, archiving, backing up -- is offered of it too.
        """

        def listed() -> list[dict[str, Any]]:
            found: list[dict[str, Any]] = []
            while True:
                said = self._chat_asked(
                    {"do": "chat.list", "offset": len(found), "limit": 200}
                )
                page = cast("list[dict[str, Any]]", said.get("chats") or [])
                found += page
                if not page or len(found) >= int(said.get("total") or 0):
                    return found

        try:
            chats = await asyncio.to_thread(listed)
        except Exception as why:  # noqa: BLE001 -- a refusal, or no daemon: said either way
            self.show(f"hmz: {why}", "red")
            return
        # Each with the host that holds it, "" for none.
        slots = {str(one.get("id") or ""): str(one.get("slot") or "") for one in chats}
        # After them, where the setting says so, the sessions each harness had of its own.
        outside: list[dict[str, Any]] = []
        # Read afresh: `/settings` writes it for itself, as it does what `$` prefers.
        if (await asyncio.to_thread(self._kept_here)).get("harness_sessions") is True:
            with contextlib.suppress(Exception):
                outside = await asyncio.to_thread(
                    lambda: cast(
                        "list[dict[str, Any]]",
                        self._chat_asked({"do": "chat.harness.list", "limit": 200}).get(
                            "sessions"
                        )
                        or [],
                    )
                )
        if not chats and not outside:
            self.show(
                f"hmz: {t('No chat has been had here, so there is nothing to resume.')}",
                "red",
            )
            return
        mine = self._chat_id

        def asks(method: str, **said: Any) -> dict[str, Any]:
            return self._chat_asked({"do": method, **said})

        sheet = Resumes(
            chats,
            asks,
            mine,
            # Read-only, so with no menu: one picked goes on as a chat made of a copy of it,
            # where its harness carries a copy on, and is otherwise refused saying so.
            [
                (
                    f"{_HARNESS}{one.get('harness')}:{one.get('id')}",
                    _clipped(" ".join(str(one.get("title") or "").split()), 60)
                    or str(one.get("id") or ""),
                    t(
                        "{harness} session, read-only; a copy goes on as a chat",
                        harness=one.get("harness"),
                    )
                    if one.get("continuable")
                    else t(
                        "{harness} session, read-only; it cannot be continued in a chat",
                        harness=one.get("harness"),
                    ),
                )
                for one in outside
            ],
        )
        picked = await self.push_screen_wait(sheet)
        if mine and mine in sheet.gone and mine == self._chat_id:
            # The chat on the screen was archived or deleted: a new one, as `/clear` starts.
            self.action_clear()
        if picked and picked.startswith(_HARNESS):
            harness, _, session = picked.removeprefix(_HARNESS).partition(":")
            # The daemon's own refusal: said by it for one it does not carry on.
            try:
                made = await asyncio.to_thread(
                    self._chat_asked,
                    {
                        "do": "chat.harness.adopt",
                        "harness": harness,
                        "session": session,
                    },
                )
            except Exception as why:  # noqa: BLE001 -- a refusal, or no daemon: said either way
                self.show(f"hmz: {why}", "red")
                return
            self._continues(str(made.get("chat") or ""), "")
        elif picked and picked != mine:
            # A fork just made is on no host, and is carried on by the next line.
            self._continues(picked, slots.get(picked, ""))

    def _continues(self, chat: str, slot: str | None = None) -> None:
        """Goes back to one chat chosen on `/resume` or by `/chat`, to carry the conversation on.

        To the host holding it where one still is, which is the conversation as it stands,
        read from the top. Otherwise it has folded away -- or ended some other way -- and is
        drawn with what was said in it, and the line typed next carries it on: the same chat,
        on a host of its own, by an agent that remembers what was said in it, which is what
        talking to it again is.

        Args:
          chat: The chat, by its id.
          slot: The host holding it as `chat.list` has just said it, "" for none; or None to
            ask the daemon.
        """
        self._flow_shown = False
        self._chat_opens += 1
        if slot:
            self._goes_to_chat(chat, slot)
        else:
            self._reads_chat(chat, self._chat_opens)

    def _goes_to_chat(self, chat: str, held: str) -> None:
        """Goes to the host holding one chat, which has it as it stands.

        Args:
          chat: The chat, by its id.
          held: The host's slot.
        """
        # On this machine, whose chat it is, whatever is followed on another daemon.
        if (held, None) != (self._slot, self._afar):
            self._forgets_prefer()
            self._moves(held, None)
        self._chat_slot, self._chat_id = held, chat

    @work(group="said", exclusive=True)
    async def _reads_chat(self, chat: str, opened: int) -> None:
        """Carries on one chat as the daemon says it now: on its host, or from what was said.

        As `chat.get` answers it, read off the screen's thread: which host holds it, if one
        does; otherwise what it records -- its preference among them -- and then what was
        said in it, read back out of the log its last session kept, which holds the
        conversation whole: carrying a chat on forks the session before it. Gone to only
        while nothing else has been since -- no other chat, and no flow -- and its words
        drawn only while it is still the one to be carried on, not once a line has carried
        it on; by the last reading asked for alone, so that one opened twice over is drawn
        once.

        Args:
          chat: The chat, by its id.
          opened: Which going back to a chat this is, as `_chat_opens` counted it.
        """
        from hmz import where

        whole: dict[str, Any] | None = None
        with contextlib.suppress(*_UNREACHED):
            whole = await asyncio.to_thread(
                _rpc, LOCAL_DAEMON, "chat.get", {"chat": chat}
            )
        if opened != self._chat_opens or self._flow_shown:
            return
        if whole is None:
            self.show(
                f"hmz: {t('Chat {chat} cannot be read, so it cannot be continued.', chat=chat)}",
                "red",
            )
            return
        if held := str(whole.get("slot") or ""):
            self._goes_to_chat(chat, held)
            return
        self._forgets_prefer()
        if (prefer := whole.get("prefer")) in _PREFERS:
            # Its own, as the chat records it, which carrying it on keeps.
            self._prefer, self._prefer_from = prefer, "chat"
        self._moves(where.chat(), None)
        self._continuing = chat
        self._chat_slot, self._chat_id = "", chat
        ran = ran_of(whole)
        said: list[dict[str, Any]] = []
        with contextlib.suppress(*_UNREACHED):
            traced = await asyncio.to_thread(
                _rpc, LOCAL_DAEMON, "chat.get", {"chat": chat, "trace": True}
            )
            said = cast("list[dict[str, Any]]", traced.get("trace") or [])
        if self._continuing != chat:
            return
        self._draws_said(ran, said)

    def _draws_said(self, ran: Ran, said: list[dict[str, Any]]) -> None:
        """Draws what was said in a chat that has folded away, above what carries it on.

        The last session it opened, of those its trace reads back.

        Args:
          ran: What the chat records.
          said: Its trace, as `chat.get` answers it: each session's actions, by its key.
        """
        by_key = {one["key"]: one["actions"] for one in said}
        last = next(
            (
                by_key[key]
                for one in reversed(ran.sessions)
                if (key := f"{one.backend}:{one.ident}") in by_key
            ),
            (),
        )
        for action in last:
            args = action["args"]
            if action["category"] == "turn":
                self._said_by_you(str(args.get("prompt") or action["name"]))
            elif action["category"] == "message":
                text = escape(str(args.get("text") or action["name"])).splitlines()
                self.show(
                    "\n".join(
                        [
                            f"[green]{_SAID}[/] {(text or [''])[0]}",
                            *(f"  {line}" for line in text[1:]),
                        ]
                    )
                )
        self.show(
            f"[dim]{t('Say something to continue chat {name}.', name=escape(ran.name))}[/dim]"
        )
        self._draw()

    def _forgets_prefer(self, kept: Mapping[str, Any] | None = None) -> None:
        """Drops the preference of the chat left, which is that chat's and no other's.

        The settings' again, until the chat gone to says its own.

        Args:
          kept: What the daemon answered `settings.get` with just now, or None to ask it.
        """
        said = self._kept_here() if kept is None else kept
        self._prefer, self._prefer_from = _prefer_of(said), "settings"
        self._prefer_own = None

    def action_chat(self, argv: Sequence[str] = ()) -> None:
        """Puts this interface's chat back on the screen, which went on while a flow was on it.

        Where its host still holds it, as it stands, read from the top; where it has folded
        away meanwhile, as it was left, the next line said carrying it on; and where it never
        started, as a new chat the next line starts.

        Args:
          argv: Whatever was typed after the command, which is nothing.
        """
        from hmz import where

        if argv:
            self.show(f"hmz: {t('`/chat` takes no arguments.')}", "red")
            self._presses = 0
            return
        if self._chat_id:
            self._continues(self._chat_id)
        else:
            self._flow_shown = False
            self._moves(where.chat(), None)
        self._draw()

    def action_prefer(self, argv: Sequence[str] = ()) -> None:
        """Says or sets what `$<name>` means in this chat where it names a skill and a flow.

        Alone, the preference and where it comes from; with `native` or `flow`, this chat's
        own from now on, recorded in the chat so that it outlives carrying the chat on.

        Args:
          argv: What was typed after the command: nothing, `native` or `flow`.
        """
        if not argv:
            whose = (
                t("from this chat")
                if self._prefer_from == "chat"
                else t("from the settings file")
            )
            told = t(
                "`$<name>` runs {what} where it names both ({prefer}, {whose}).",
                what=t("the skill") if self._prefer == "native" else t("the flow"),
                prefer=self._prefer,
                whose=whose,
            )
            self.show(f"[dim]{told}[/dim]")
            return
        if len(argv) > 1 or argv[0] not in _PREFERS:
            self.show(f"hmz: {t('`/prefer` takes `native` or `flow`.')}", "red")
            self._presses = 0
            return
        prefer = argv[0]

        def takes(_: object = None) -> None:
            self._prefer, self._prefer_from = prefer, "chat"
            self._says(
                t(
                    "`$<name>` runs {what} where it names both, in this chat.",
                    what=t("the skill") if prefer == "native" else t("the flow"),
                )
            )

        if self._slot.startswith("chat:") and (self._turn or self._starting):
            self._asks("chat.set", takes, slot=self._slot, prefer=prefer)
        else:
            # Not started yet: it is started with it.
            self._prefer_own = prefer
            takes()

    @staticmethod
    def _holding(chat: str) -> str | None:
        """Which host holds one chat, if one does, as the daemon's `chat.get` says it.

        Args:
          chat: The chat, by its id.

        Returns:
          The host's slot, or None where none holds it, or the daemon was not reached.
        """
        try:
            said = _rpc(LOCAL_DAEMON, "chat.get", {"chat": chat})
        except _UNREACHED:
            return None
        return str(said.get("slot") or "") or None

    def _on_screen(
        self, doing: Callable[..., None], *said: object, **and_so: object
    ) -> None:
        """Draws something from whichever thread is asking, which is not always the same one.

        A turn asks for what is waiting from its own thread; a flow between turns asks from
        the flow's; and a test drives the interface from the event loop itself. Only the
        first two can go through `call_from_thread`; the loop itself may just draw.

        Args:
          doing: What to draw with.
          said: What to draw.
          and_so: The rest of what to draw with.
        """
        try:
            asyncio.get_running_loop()
        except RuntimeError:  # no loop here, so this is a thread of somebody's own
            if not self.is_running:
                return  # and one that has gone has nothing left to draw on
            with contextlib.suppress(RuntimeError):  # or it went just now
                self.call_from_thread(lambda: doing(*said, **and_so))
            return
        if self.is_running:  # and one that has gone has nothing left to draw on
            doing(*said, **and_so)

    def _flow(self, task: str, resume: Path | None = None) -> None:
        """Asks the runs to start the flow that is set up, on what was said.

        Every frontend reading the runs reads the run it starts, as it happens: that is where
        what it says comes back from, this one included, so nothing about it is drawn here.

        Args:
          task: What it is to do.
          resume: The run to pick up, for a flow that says it can be picked up, or None for
            a run from the top.
        """
        if self._afar is not None:
            # What is set up here is this machine's: an epic there is set up as it ran there.
            daemon = escape(self._afar[0])
            self.show(
                "hmz: "
                + t(
                    "An epic is started on {daemon} with `n` on `/epics @{daemon}`, "
                    "and esc comes back here.",
                    daemon=daemon,
                ),
                "red",
            )
            return
        # On the workspace's own host, where its flows run one at a time: a chat on the
        # screen goes on on its own, and `/chat` comes back to it.
        self._flow_shown = True
        if self._slot:
            self._relinks("")
        if self._run is not None or self._starting:
            self.show(f"hmz: {t('A flow is already running.')}", "red")
            return
        import json

        self._starting = True
        self._asks(
            "start",
            refused=self._not_started,
            flow=self._flow_named,
            task=task,
            agents={
                role: written(runs)
                for role, runs in self._models.items()
                if role in self._flow_roles()
            },
            envs={
                role: spec
                for role, spec in self._envs.items()
                if self._declared is None or role in self._declared.places
            },
            params=self._params.model_dump(mode="json")
            if self._params is not None
            else None,
            # As JSON, which is what a budget crosses a socket as and reads back from.
            budget=json.loads(self._budget.model_dump_json())
            if self._budget is not None
            else None,
            profile_flow=self._profile_flow,
            profile_environment=self._profile_environment,
            backup=self._backed_up(),
            resume=str(resume) if resume is not None else False,
        )
        self._draw()

    def _backed_up(self) -> list[str] | None:
        """The backup targets chosen on `/flow` that settings still has, or None for the defaults.

        A target taken away on `/settings` since it was chosen is one an epic can no longer
        go to, rather than a reason to refuse starting one.
        """
        if self._backup is None:
            return None
        there = {one.name for one in self.hmz.backups.targets()}
        return [one for one in self._backup if one in there]

    def _not_started(self) -> None:
        """Takes a start that was refused as nothing starting, which the refusal has said."""
        self._starting = False
        if self._env_wanted is not None:
            # A chat `/env` could not bring up is still the one the next line carries on,
            # and its environments are not opened over whatever starts next.
            self._continuing, self._env_wanted = self._env_wanted[1], None
        self._draw()

    def _told(self, message: dict[str, Any], by: Link | None = None) -> None:
        """Takes one message about the runs, which is everything the interface draws them from.

        Called on the link's own thread, and taken on the screen's: what is drawn and what it
        is drawn from are then only ever touched in one place. Handed over without waiting on
        the screen, and taken there as many at a time as have arrived -- a frontend arriving
        late to a long run is told thousands at once, and a round trip and a redraw apiece
        would be it reading the run back for as long as the run took to say it.

        Args:
          message: What was told, as JSON; see `hmz.runtime.doing.hosting`.
          by: The link it was told on, which it is taken from only while that is the one
            heard, or None for one told here.
        """
        # A terminal's output, which a shell being bridged takes on this thread: the screen
        # is handed over to it, and its loop is waiting on the shell rather than drawing.
        if (by is None or by is self._hearing) and self._reach.told(message):
            return
        with self._arriving:
            self._arrived.append((by, message))
            if self._draining:
                return
            self._draining = True
        try:
            asyncio.get_running_loop()
        except (
            RuntimeError
        ):  # the link's own thread, which is not to wait on the screen
            if not self.call_later(self._drains):
                with (
                    self._arriving
                ):  # the screen has gone, and nothing is left to take it
                    self._arrived.clear()
                    self._draining = False
            return
        self._drains()

    def _drains(self) -> None:
        """Takes every message that has arrived, in order, and redraws once for all of them."""
        while True:
            with self._arriving:
                taking = list(self._arrived)
                self._arrived.clear()
                if not taking or not self.is_running:
                    self._draining = False
                    break
            for by, message in taking:
                if by is not None and by is not self._hearing:
                    continue  # of a host let go of, since it was told
                try:
                    self._takes(message)
                except Exception as why:  # noqa: BLE001 -- one message is not all of them
                    self.log(
                        f"a {message.get('type')} message could not be drawn: {why}"
                    )
        self._draw()

    def _takes(self, message: dict[str, Any]) -> None:
        """Takes one message, on the screen's own thread.

        Args:
          message: What was told.
        """
        kind = message.get("type")
        if kind == "event":
            self._heard(message)
        elif kind == "opened":
            self._opened(message)
        elif kind == "started":
            self._started(message)
        elif kind == "stopping":
            self._stopped(message)
        elif kind == "ended":
            self._ended(message)
        elif kind == "asked":
            self._show_question(message)
        elif kind == "shown":
            self._shows_context(message)
        elif kind == "withdrawn":
            self._withdrawn(message)
        elif kind in ("answered", "said") and self._typed_already(message):
            # A line of a chat this interface said is on the screen already, as it was typed.
            pass
        elif kind == "answered":
            self._answered(message)
        elif kind == "said":
            self._said_by_you(
                str(message.get("text") or ""),
                str(message.get("key") or ""),
                self._by(message),
            )
        elif kind == "refused":
            self.show(f"hmz: {message['because']}", "red")
        elif kind == "unheld":
            self._unheld(message)
        elif kind == "dropped":
            self._never_sent(message)
        elif kind == "printed":
            self._prints(str(message.get("text") or ""))
        elif kind == "shell":
            self._shell(message)
        elif kind == "env_used":
            # Somebody's hand in one of the run's environments, said quietly: what a file
            # changed under an agent came from is worth seeing, and is not the agent's.
            self.show(used(message, self._opened_envs), "dim")
            self._reach.moved()
        elif kind == "notice":
            # Humanize's own word about the run, such as a cap nothing can price: said
            # whatever the details say, as `hmz exec` says it on its stderr.
            self.show(f"hmz: {message.get('text') or ''}", "yellow")
        elif kind == "welcome":
            self._me, self._named = message["client"], message["name"]
            self._slot = str(message.get("slot") or "")
        elif kind == "live":
            self._live = True
        elif kind == "gone":
            self._gone(str(message.get("why") or ""))
        else:
            self._stands(message)

    def _stands(self, message: dict[str, Any]) -> None:
        """Takes how one thing stands now, as the runs say it whenever it changes.

        Args:
          message: The snapshot: which thing, and how it stands.
        """
        kind = message.get("type")
        if kind == "run":
            self._ran(message)
        elif kind == "usage":
            self._usage = dict(message)
        elif kind == "figures":
            # What the run has done and cost, as the daemon holding it works it out.
            self._following.took(message)
        elif kind == "sessions":
            # How things stand wins over what was read back of how they came to: a turn
            # that began before this interface arrived is working whether or not the record
            # of it beginning was kept.
            if message.get("run") == self._generation:
                working: set[str] = {str(one) for one in message.get("working") or ()}
                if self._working - working:
                    self._reach.moved()  # a turn ended, which may have changed files
                self._working = working
        elif kind == "calls":
            self._called = list(message.get("calls") or ())
        elif kind == "envs":
            self._opened_envs = [dict(one) for one in message.get("envs") or ()]
            self._reach.moved()
            if self._env_wanted is not None and self._opened_envs:
                # Asked for before its host was up: opened now that it lists them.
                (named, _), self._env_wanted = self._env_wanted, None
                self.action_env(named)
        elif kind == "clients":
            self._frontends = {
                one["client"]: one["name"] for one in message.get("clients") or ()
            }
        elif kind == "claims":
            self._claimed(dict(message.get("claims") or {}))
        elif kind == "away":
            self._afk = bool(message.get("all"))
            self._afk_of = dict(message.get("of") or {})
        elif kind == "waiting":
            self._queued = list(message.get("queued") or ())
            self._given = list(message.get("given") or ())
        elif kind == "pending":
            self._pending = list(message.get("pending") or ())
            for one in self._pending:
                self._knows_face(one)
            waiting = {str(one.get("question")) for one in self._pending}
            self._withdraws_form(waiting)
            # What is said of a question after it goes -- answered, withdrawn -- is said
            # before the snapshot it is gone from, so nothing of it is needed past here.
            self._forms = {q: one for q, one in self._forms.items() if q in waiting}
            self._drafts = {q: one for q, one in self._drafts.items() if q in waiting}
            self._asked_in = {
                asked: held
                for asked, held in self._asked_in.items()
                if asked in waiting
            }
            self._shown_on = {
                asked: on for asked, on in self._shown_on.items() if asked in waiting
            }
        elif kind == "board":
            items = message.get("items")
            self._boarded = (
                None
                if items is None
                else BoardSeen(
                    items, lambda key, value: self._asks("board", key=key, value=value)
                )
            )

    def _ran(self, message: dict[str, Any]) -> None:
        """Takes which run is going and which is stopping, as the runs say it now.

        Args:
          message: The `run` snapshot: the state, and what the run in front of us started as.
        """
        if (
            message.get("state") == "running"
            and message.get("run", 0) > self._generation
        ):
            # A run whose start was not kept for this interface to read back, which is one
            # older than the most that is kept: it starts here instead.
            self._started(message)
        self._run = (
            _RunSeen.of(message, self._slot)
            if message.get("state") == "running"
            else None
        )
        if message.get("run"):
            self._epic_as = dict(message)
        if "epic" in message:
            self._epic_now = str(message.get("epic") or "")
        if "chat" in message:
            self._chat_now = str(message.get("chat") or "")
        # Where a chat is in its turn, which a host that holds none does not say.
        turn, self._turn = self._turn, str(message.get("turn") or "")
        if self._turn and self._slot.startswith("chat:"):
            # The chat attached to is this interface's from now on, whichever way it was
            # reached on this machine -- one followed on another daemon stays that daemon's,
            # and is not carried on from here; what its harness takes is asked again as each
            # turn ends, a turn having perhaps given it a skill or a command it did not have.
            if self._afar is None:
                self._chat_slot = self._slot
                self._chat_id = self._chat_now or self._chat_id
            if self._natives_of != self._slot or (
                self._turn == "done" and turn != "done"
            ):
                self._asks_natives()
        elif self._run is not None and self._run.kind == "flow":
            self._flow_shown = True
        if self._run is not None:
            self._starting = False
            self._seen_last = self._run
        stopping = message.get("stopping")
        self._stopping = stopping if isinstance(stopping, int) else None

    def _claimed(self, claims: dict[str, str]) -> None:
        """Takes who holds which role now, saying so where one this interface held has gone.

        Args:
          claims: Each role held, and the client holding it.
        """
        was, self._claims = self._claims, claims
        if not self._live:
            return
        for role, owner in was.items():
            if owner == self._me and claims.get(role) != self._me:
                told = (
                    t(
                        "{role} is {who}'s to answer now.",
                        role=escape(role),
                        who=escape(other),
                    )
                    if (other := self._other(role))
                    else t("{role} is anybody's to answer now.", role=escape(role))
                )
                self.show(f"[dim]{told}[/dim]")

    def _gone(self, why: str) -> None:
        """Takes the runs letting go of this interface: the end of it, but for Ai-chan's host.

        Args:
          why: Why they let go of it.
        """
        if self._quitting:
            return  # asked for, on the way out
        if self._ai is not None:
            # Her host went, forgotten or folded away: the
            # interface goes on, following this directory's own host again.
            self._moves("", None)
            self._draw()
            return
        self._quitting = True
        self.exit(
            return_code=1, message=f"hmz: {why or t('Disconnected from the epics')}"
        )

    def _started(self, record: dict[str, Any]) -> None:
        """Takes a run that has just started as the one in front of us.

        Args:
          record: The run, as it started.
        """
        self._following.started(record)
        self._starting = False
        self._epic_as = dict(record)
        if _RunSeen.of(record, self._slot).kind == "chat":
            self._flow_shown = False
            # Its first message, as this interface asked for it: started through a session of
            # its own, which the host names as another frontend, but said here.
            if self._mine and record.get("task") == self._mine:
                record = {**record, "client": ""}
            self._mine = ""
        elif self._live:
            self._flow_shown = True
        # A side conversation is about the run it was opened on, and that run has gone --
        # where it has: one read back on reaching a host again is the run it was opened on.
        if self._btw is not None and self._live:
            self._leave_btw(t("a new flow started"))
        with self._btw_lock:
            self._flow_task = record["task"]
        # Nothing is left of the flow before this one to press a key about, and what is
        # being read is one of its agents unless it was the interface's own. Which is where
        # a run stands until it opens its first conversation, and lands on that.
        self._now_reading(_HOME)
        # The conversations of the run before this one went with it, and so do their numbers
        # and their transcripts: this run's first conversation is its agent's first again.
        self._working, self._placed, self._asked_in = set(), {}, {}
        self._shown_on, self._last_answer_in = {}, ""
        self._faces = {}
        # And where their harnesses went, which this run settles for itself.
        self._harnessed = {}
        for gone in [key for key in self._kept if "/" in key]:
            del self._kept[gone]
        self._outworlders = list(record.get("outworlders") or ())
        # What it was started on, where somebody else started it: what they said is what
        # this run is doing, and it went down here as it was typed where it was typed here.
        if by := self._by(record):
            self._said_by_you(str(record.get("task") or ""), by=by)
        self._started_by = by

    def _stopped(self, record: dict[str, Any]) -> None:
        """Says a run is on its way out, and who asked for it to be.

        Args:
          record: The run, as it was told to stop.
        """
        self._halted.add(int(record["run"]))
        # Not a chat that ended here, which nothing here ends: it ends as its host
        # closes, and there is nobody left here then to say so to.
        client = str(record.get("client") or "")
        quiet = self.chatting() and client in ("", self._me)
        if record["run"] == self._generation and not quiet:
            told = (
                t("Stopping the flow")
                if client in ("", self._me)
                else t(
                    "{who} is stopping the flow",
                    who=escape(str(record.get("by") or client)),
                )
            )
            self.show(f"[dim]— {told} —[/dim]")

    def _ended(self, record: dict[str, Any]) -> None:
        """Says how a run went.

        Args:
          record: The run, as it ended.
        """
        why = record["why"]
        if record["how"] in ("refused", "failed", "crashed"):
            self.show(f"hmz: {why}", "red")
        elif record["how"] == "budget":
            self.show(f"hmz: stopped -- {why}", "yellow")
        self._following.ended(record)
        # Only this run's own, and only one nobody stopped: a run stopped by hand has said
        # so already, and one still unwinding behind the next is no run anybody is watching.
        chat = (self._run or self._seen_last or _RunSeen(0)).kind == "chat"
        if record["run"] == self._generation and chat:
            self._turn = ""  # and so no chat is held here to say the next line to
        elif record["run"] == self._generation and record["run"] not in self._halted:
            self.show(f"[dim]— {t('Flow done')} —[/dim]")
        # The run in front of us is the last run here, and may be the one to carry on now.
        # Only that one: a frontend arriving late is told of every run before it as well.
        if record["run"] == self._generation:
            self._looks_for_resume()

    def _opened(self, record: dict[str, Any]) -> None:
        """Takes one session a run has just opened as one of the run's own.

        Told on the run's own thread, before the session's first turn: its transcript is its
        role's, and what its backend counts is said to the monitor. A person holds no
        conversation, and the board is all there is of them.

        Args:
          record: The session, as it opened.
        """
        if not self._following.opened(record):
            return
        if record["run"] == self._generation:
            if placed := record.get("env"):
                # With where its harness went, which is the environment's page to say.
                self._placed[record["key"]] = {
                    **placed,
                    "harness": str(record.get("harness") or ""),
                }
            self._harnessed_at(str(record.get("agent") or ""), record.get("harness"))
            if len(self._seen) == 1:
                self._lands(record)

    def _lands(self, record: dict[str, Any]) -> None:
        """Puts what a run was started on in its first conversation, and reads its agent.

        The agent rather than the conversation, so that a loop that opens one a turn is
        followed down the one transcript. Read only where nothing else has been since the run
        started -- somebody who stepped onto an outworlder in the meantime stays on it -- and
        the task, where there is one, said in it either way: it is what that conversation was
        opened on, and a chat that did not show what it was asked would read as one that
        lost it.

        Args:
          record: The session, as it opened.
        """
        if self._flow_task:
            self._said_by_you(self._flow_task, str(record["key"]), self._started_by)
        if self._attached == _HOME:
            self._now_reading(str(record["agent"]))

    def _harnessed_at(self, agent: str, where: object) -> None:
        """Says where an agent's harness went, the first time it goes somewhere this run.

        Only for work on another machine, which is the only work whose harness had anywhere
        else to be: a session that works here says nothing. Another environment's machine
        the harness was carried to is said as the run spelled it, `<backend>[@<provider>]`,
        and so is whatever else a run of before wrote.

        Args:
          agent: The agent, by its name.
          where: Where its harness runs, as the run said it -- `local`, `env` or another
            environment's machine -- or nothing for work here.
        """
        if not agent or not isinstance(where, str) or not where:
            return
        # `self` is what a run of before a flow chose where a harness runs wrote for `env`.
        where = "env" if where == "self" else where
        if self._harnessed.get(agent) == where:
            return
        self._harnessed[agent] = where
        named = escape(short(agent))
        if where == "local":
            said = t("{agent}'s harness runs here, on this machine", agent=named)
        elif where == "env":
            said = t("{agent}'s harness runs on its environment's machine", agent=named)
        else:
            said = t(
                "{agent}'s harness runs on {where}",
                agent=named,
                where=escape(where),
            )
        self.show(f"[dim]{said}[/dim]")

    def _heard(self, record: dict[str, Any]) -> None:
        """Shows what a turn said, on the transcript of the agent that said it.

        And takes what it cost into what the monitor shows, which is per agent: an agent is
        what is read, and the bill is the agent's too.

        What is shown of a turn is what the turn was for unless details say otherwise:
        the agent starting, what it said, and the agent stopping. The tools it used and the
        thinking it did aloud are how it got there, and a screen of them is a screen where
        the answer went past between two file reads. Details are what ask for all of it.

        Called from whichever thread the turn is running on, which is why everything drawn
        from here goes through `_on_screen`.

        Args:
          record: What was said, by whose turn and in which of its conversations -- or in
            none, for something the agent said rather than one of them: a question put by a
            server that speaks for every conversation it holds. Either way it is shown
            against the agent, all of whose conversations are the one transcript.
        """
        agent, kind, text = record["agent"], record["kind"], record["text"]
        now: float = record["mono"]
        # First, whatever else happens: showing a line raises once the interface has gone, and
        # what a side question is told of the run would be lost after it. What comes back is
        # the node the monitor draws that conversation as -- only while the run it is of is the
        # one in front of us; what the run has cost is the daemon's figures to say.
        numbered = self._following.heard(record)
        ours = record["run"] == self._generation
        if kind == "result":
            # Kept to tell a flow saying an agent's answer back to the person -- a
            # conversation asking what next -- from a question it asks them.
            self._last_answer = text
            self._last_answer_in = numbered or ""
        elif kind == "asks":
            self._last_asked = text
        # The conversation's own transcript, which is its agent's too.
        whose: str = record["key"] if ours else agent
        if kind == "took":
            # The agent saying a word put into its turn is now in front of it, which the runs
            # say as the word being said, with who said it.
            return
        if kind == "begins":
            self._began[agent] = now
            if numbered is not None:
                # Which is what makes it a conversation a typed line may go into: one written
                # to a conversation between turns is answered on its own, outside the flow.
                self._working.add(numbered)
            # A turn takes minutes and says nothing for most of them, so the line that says
            # one has started is the whole of what a flow looks like while it thinks. Which
            # of that agent's conversations, where it has more than one: a loop that opens
            # one a turn runs them all down the one transcript, and this is where each of
            # them begins.
            self._on_screen(
                self._part,
                whose,
                f"[dim]{_SAID} {t('{agent} is working', agent=escape(short(agent)))}"
                f"{self._conversation(numbered or '')}[/]",
                packs=False,
            )
        elif kind == "ends":
            if numbered is not None:
                self._working.discard(numbered)
            took = now - self._began.pop(agent, now)
            # The line Claude Code closes a turn with, which says how long it worked.
            self._on_screen(
                self._part,
                whose,
                f"[dim]{_WORKED} {t('Worked for {seconds}s', seconds=f'{took:.0f}')}"
                f"{_DOT}{escape(short(agent))}[/]",
                packs=False,
            )
        elif kind in ("subagent", "subagent-ends"):
            # An agent this one started of its own, drawn where the details are shown: the
            # fleet under it was counted already, whatever is shown.
            named, _, about = text.partition(" ")
            if self._details:
                self._on_screen(
                    self._part,
                    whose,
                    f"[cyan]{_SAID}[/] {escape(named)}"
                    f"[dim]({escape(about)}) "
                    f"{'started' if kind == 'subagent' else 'done'}[/]",
                    packs=True,
                )
        elif kind == "notice":
            # Not the working, so details do not hide it: this is Humanize saying what it
            # is doing about a turn -- waiting out a rate limit, carrying on as another
            # account, cutting the turn off, taking it away from a backend that had stopped
            # saying anything. Hidden with the tool rows it reads as a hang, which is the one
            # thing the line exists to tell apart from a hang.
            self._on_screen(
                self._part,
                whose,
                f"[yellow]{_SAID}[/] [dim]{escape(text)}[/]",
                packs=False,
            )
        elif kind == "tool" and (self._details or self._ai is not None):
            # Every tool Ai-chan calls is shown, whatever the details say: what she did to
            # hmz is the conversation.
            # The tool on the bullet, what it came back with under it -- Claude Code's shape.
            named, _, about = text.partition(" ")
            self._on_screen(
                self._part,
                whose,
                f"[green]{_SAID}[/] {escape(named)}[dim]({escape(about)})[/]",
                packs=True,
            )
        elif kind == "reasoning" and self._details:
            self._on_screen(
                self._part,
                whose,
                "\n".join(f"[dim italic]{line}[/]" for line in _escaped(text)),
                packs=False,
            )
        elif kind == "asks":
            self._on_screen(
                self._part,
                whose,
                f"[yellow]{_SAID}[/] {escape(text)}",
                packs=False,
            )
        elif kind == "failed":
            self._on_screen(
                self._part,
                whose,
                f"[red]hmz: {escape(text)}[/]",
                packs=False,
            )
        elif kind == "text":
            # The bullet on the first line, two spaces under it for the rest, which is how
            # Claude Code sets a message it has just written.
            said = escape(text).splitlines() or [""]
            self._on_screen(
                self._part,
                whose,
                "\n".join(
                    [
                        f"[green]{_SAID}[/] {said[0]}",
                        *(f"  {line}" for line in said[1:]),
                    ]
                ),
                packs=False,
            )

    def _shell(self, record: Mapping[str, Any]) -> None:
        """Shows what a `!` command run for the chat printed, dim, as a shell shows it.

        Under the command, which is on the screen already as it was typed: what it wrote
        out and what it wrote as errors, and how it exited where that was not well.

        Args:
          record: The command, `out`, `err` and `status`, as the chat's host tells them.
        """
        out = str(record.get("out") or "").rstrip("\n")
        err = str(record.get("err") or "").rstrip("\n")
        lines = [*_escaped(out), *(f"[red]{one}[/]" for one in _escaped(err))]
        status = record.get("status")
        if isinstance(status, int) and status:
            lines.append(f"exit {status}")
        for at, line in enumerate(lines or [f"({t('No output')})"]):
            lead = f"{_CAME_BACK}  " if at == 0 else "   "
            self._into(None, f"[dim]  {lead}{line}[/]")
        self._draw()

    def _conversation(self, key: str) -> str:
        """Which of an agent's conversations a turn is being taken in, where it has several.

        Args:
          key: The conversation, or "" where the agent said it rather than one of them.

        Returns:
          Which one, counting from one, and nothing at all for an agent holding one -- there
          being nothing to tell it apart from.
        """
        agent, _, at = key.partition("/")
        if not at:
            return ""
        opened = len(self._of(agent))
        if opened < 2:  # noqa: PLR2004 -- one is none to tell apart
            return ""
        return _DOT + t("conversation {at} of {total}", at=at, total=opened)

    def _part(
        self, whose: str | None, text: str, *, packs: bool, shared: bool = False
    ) -> None:
        """Puts one part of a turn in the transcript, spaced as opencode spaces its own.

        A blank line goes between the parts, except between two that pack -- one-line tool
        rows run together, and everything else is set apart. Spaced per transcript: two
        agents talking at once would otherwise run each other's lines together.

        Args:
          whose: The agent whose part it is, or None for one to show on whatever is read.
          text: The part, as markup.
          packs: Whether this part is one that runs on from the one before it.
          shared: Whether it goes on the one being read as well; see `_into`.
        """
        kept = self._keeping(whose)
        if not (packs and kept.packed):
            self._into(whose, "", shared=shared)
        kept.packed = packs
        self._into(whose, text, shared=shared)

    def _said(self, text: str) -> None:
        """Takes a line that is not a command, which is a message, an answer, or a word put in.

        In a chat, and wherever no flow is going, it is said to this interface's chat --
        the way a first message to Claude Code is the thing it is asked to do -- which puts
        the chat on the screen. With a flow running, it is the answer
        to whatever the flow stopped to ask that is this interface's to answer, or it goes
        to the agent taking its turn -- into the turn under way, or to the flow waiting to be
        told the next one.

        Args:
          text: What was said.
        """
        if (new := self._ai_new) is not None:
            # The first line of a new Ai-chan conversation, which is its task and makes it.
            self._ai_new = None
            self._said_by_you(text)
            self._makes_ai(new, text)
            self._draw()
        elif self.chatting() and self._ai is None:
            self._says_to_chat(text)
        elif (asked := self._answers_to()) is not None and self._form_of(asked):
            self._types_into_form(asked, text)
        elif asked is not None:
            # Set aside here rather than when the runs say it was answered, so that a second
            # line typed before they do answers the next question -- and put back where it
            # is refused, since the question is still waiting.
            question = str(asked["question"])
            self._answering.add(question)
            self._asks(
                "answer",
                refused=lambda: self._answering.discard(question),
                question=question,
                text=text,
            )
            self._draw()
        elif self._run is not None and self._view_kind() == "outworlder":
            # Nothing of its own is up, and a line typed here is for this outworlder alone:
            # left in the queue, whichever other outworlder asked next would take it.
            role = self._attached.removeprefix(_OUTWORLDER)
            said = (
                t("{role} is {who}'s to answer, not yours.", role=role, who=other)
                if (other := self._other(role))
                else t(
                    "{role} is not asking anything now; read another transcript to say "
                    "it to an agent.",
                    role=role,
                )
            )
            self.show(f"hmz: {said}", "red")
        elif self._run is not None or self._starting:
            # Into the turn on the view being read, or the next one to start there: the runs
            # pin it above the prompt until it goes, and say who said it once it has. Asked
            # after the start before it, so a run still starting is the one it is said to.
            self._asks("say", text=text, to=self._attached)
        elif self._ai is not None:
            # Her next turn, whatever her host says of it: no flow is started on her host.
            self._asks("say", text=text, to=self._attached)
        else:
            # No flow going, which leaves the chat to say it to.
            self._says_to_chat(text)

    def _says_to_chat(self, text: str) -> None:
        """Says a line to this interface's chat, putting it on the screen first where it is not.

        As its next turn where a chat is going on the host attached to, or about to; as the
        next turn of the one left going on a host of its own while a flow was on the screen,
        or the turn that carries it on where it has folded away since; and as the first
        message of a new one otherwise. Every line of a chat goes through `chat.say`,
        a question it asked mid-turn being answered by the next
        line said in it.

        Args:
          text: What was said, as it was typed.
        """
        self._flow_shown = False
        if self._chat_looking is not None:
            # Behind a line still waiting on which host holds its chat, in the order typed.
            self._chat_looking.append(text)
            return
        held = (
            self._slot
            if self._slot.startswith("chat:") and (self._starting or self._turn)
            else None
        )
        if (
            held is None
            and self._afar is None
            and self._chat_id
            and self._continuing is None
        ):
            # Its chat went on by itself while a flow was on the screen, or ended under it:
            # back to it where a host still holds it, and carried on where none does. Not
            # from an epic followed on another daemon, where this machine's chat is not said
            # to (`_chat_starts`): `/chat` comes back to it. Asked of the daemon off the
            # screen, and the line said once it has answered.
            self._chat_looking = [text]
            self._finds_chat(self._chat_id)
            return
        self._says_held(text, held)

    @work(group="holding")
    async def _finds_chat(self, chat: str) -> None:
        """Asks which host holds this interface's chat, then says what waited on the answer.

        The first line said as `_says_to_chat` would have said it to that host, or as the
        turn that carries the chat on where none holds it; each line typed meanwhile after
        it, as it would have been said then.

        Args:
          chat: The chat, by its id.
        """
        held = await asyncio.to_thread(self._holding, chat)
        if held is None:
            self._continuing = chat
        elif held != self._slot:
            self._relinks(held)
        first, *rest = self._chat_looking or [""]
        self._chat_looking = None
        self._says_held(first, held)
        for text in rest:
            self._says_to_chat(text)

    def _says_held(self, text: str, held: str | None) -> None:
        """Says one line to a chat: to the host holding it, or as a turn that starts one.

        Args:
          text: What was said, as it was typed.
          held: The slot of the host holding the chat, or None for none.
        """
        if held is None:
            self._said_by_you(text)
            self._chat_starts(text)
            return
        # Put down as typed, here and now: what the chat's host tells of a line this interface
        # said -- an answer to what the chat waits on, or a word put into its turn -- is not
        # drawn again (`_told`), and a `!` goes to nobody who would say it.
        self._said_by_you(text)
        self._typed.append(text)
        self._asks(
            "chat.say",
            # Never said, so never told of.
            refused=lambda: text in self._typed and self._typed.remove(text),
            slot=held,
            text=text,
        )

    def _chat_starts(self, task: str) -> None:
        """Starts a chat on what was said, or carries on the one `/resume` or `/chat` chose.

        On a host of its own: the one attached to, where it is a chat's that has had no chat
        yet, and a new one otherwise -- reached first, so that everything the chat says from
        its first word is told here.

        Args:
          task: Its first message, or the message that carries it on, already on the screen.
        """
        from hmz import where

        resume, self._continuing = self._continuing, None
        if resume is None and self._chat_runs is None:
            self.show(f"hmz: {t('No coding agent is installed.')}", "red")
            return
        if self._afar is not None:
            # What is set up here is this machine's, and no chat is started there from here:
            # what its own list starts is an epic of a flow.
            daemon = escape(self._afar[0])
            self.show(
                "hmz: "
                + t(
                    "An epic is started on {daemon} with `n` on `/epics @{daemon}`, "
                    "and esc comes back here.",
                    daemon=daemon,
                ),
                "red",
            )
            return
        if not self._slot.startswith("chat:") or self._epic_as:
            self._relinks(where.chat())
        self._starting = True
        self._mine = task
        self._asks(
            "chat.start",
            self._chat_started,
            refused=self._not_started,
            slot=self._slot,
            # The chat's own where one is carried on, which is the agent it was had with: ""
            # says so.
            agent=written(self._chat_runs)
            if resume is None and self._chat_runs is not None
            else "",
            task=task,
            # The id of the chat carried on, which is one of this workspace's.
            resume=resume,
            prefer=self._prefer_own,
            # Remembered for the next chat here, as the agent a chat was last started with.
            remember=resume is None,
        )
        self._draw()

    def _chat_started(self, answer: dict[str, Any]) -> None:
        """Takes the host a chat was started on and its id, and asks what its harness takes.

        Args:
          answer: What `chat.start` answered: `slot` and `chat`.
        """
        self._chat_slot = str(answer.get("slot") or self._slot)
        self._chat_id = str(answer.get("chat") or self._chat_id)
        # Recorded in the chat now, where `chat.set` changes it: not said again on carrying on.
        self._prefer_own = None
        self._asks_natives()

    def _asks_natives(self) -> None:
        """Asks the chat on the host attached to what its harness takes at its own prompt.

        Quietly: a host that has nothing to say about it leaves every sigil a word, which
        is what a chat whose harness has no catalogue reads them as anyway.
        """
        if not self._slot.startswith("chat:"):
            return
        self._natives_of = self._slot
        self._asks("chat.commands", self._took_natives, quiet=True, slot=self._slot)

    def _took_natives(self, answer: dict[str, Any]) -> None:
        """Takes the catalogue and the preference of the chat, as `chat.commands` says them.

        Args:
          answer: `entries`, each `sigil`, `name`, `about`, `how` and `source`; `prefer`;
            `prefer_from`; and `listed`.
        """
        self._listed = answer.get("listed") is True
        self._natives = [
            NativeCommand(
                one.get("sigil", "/"),
                str(one.get("name") or ""),
                str(one.get("about") or ""),
                one.get("how", "pass"),
            )
            for one in cast("list[dict[str, Any]]", answer.get("entries") or [])
            if one.get("source", "native") == "native"
            and one.get("sigil") in ("/", "$", "!", "@")
            and one.get("how") in ("pass", "call", "emulate", "refuse")
        ]
        if (prefer := answer.get("prefer")) in _PREFERS:
            self._prefer = prefer
            self._prefer_from = str(answer.get("prefer_from") or "settings")
        self._draw()

    def _starts(self, task: str) -> None:
        """Starts the flow that is chosen on what was said, which is what saying it does.

        Written down here rather than in :meth:`_said` because a `$` line reaches it the other
        way round -- the flow first and what to do with it after -- and two places starting a
        flow on different command lines is two things to drift apart.

        Args:
          task: What to start it on, which is already in the transcript.
        """
        if not self._set_up:
            self.show(f"hmz: {t('No coding agent is installed.')}", "red")
            return
        self._flow(task)

    def _answers_to(self) -> dict[str, Any] | None:
        """The question a line typed now would answer, if it would answer one.

        On an outworlder's own transcript, the oldest that outworlder asks; on the interface's
        own, and on the monitor, the oldest any of them asks, those being where every one of
        them is answered. On an agent's own, the oldest that is part of the conversation being
        read -- one its agent stopped to ask, or one saying its answer back to ask what next --
        or of none, which is shown on whichever transcript is read; anything else typed there
        is said to it. And only one this interface may answer: a role another holds is theirs.

        Returns:
          The question, as the runs said it, or None where a typed line goes elsewhere.
        """
        kind = self._view_kind()
        role = self._attached.removeprefix(_OUTWORLDER) if kind == "outworlder" else ""
        return next(
            (
                one
                for one in self._pending
                if (not role or one.get("role") == role)
                and (kind != "session" or self._read_in(one))
                and one.get("owner") in (None, self._me)
                and one.get("question") not in self._answering
            ),
            None,
        )

    def _read_in(self, asked: Mapping[str, Any]) -> bool:
        """Whether a question is part of the conversation being read, or was put on this one."""
        question = str(asked.get("question"))
        if held := self._asked_in.get(question) or asked.get("key") or "":
            return held == self._reading()
        return self._shown_on.get(question) == self._attached

    def _held_in(self, record: Mapping[str, Any], *, said_back: bool) -> str:
        """The conversation a question is part of, or "" for one asked of the run at large.

        Args:
          record: The question, as the runs said it.
          said_back: Whether it says the last answer back, to ask what next.

        Returns:
          The conversation of a turn stopped to ask it -- as the runs name it, else the one
          turn open, which is what they name -- or the one that gave the answer it says back.
        """
        if said_back:
            return self._last_answer_in
        if key := str(record.get("key") or ""):
            return key
        if record.get("mode") != "ask":
            return ""
        working = [key for key in self._conversations() if key in self._working]
        return working[0] if len(working) == 1 else ""

    def _knows_face(self, record: Mapping[str, Any]) -> None:
        """Keeps the face a question names, where it names one, for Details to list."""
        face = record.get("face")
        if isinstance(face, dict):
            named = cast("dict[str, Any]", face)
            if hashed := str(named.get("hash") or ""):
                self._faces[hashed] = str(named.get("title") or "")

    def _show_question(self, record: dict[str, Any]) -> None:
        """Shows a question the flow asks, and what it will take for an answer.

        On the transcript of the outworlder asking, and on whichever is being read, there
        being no transcript every agent is on to put it where it is seen. One that is part of
        a conversation -- what its agent stopped mid-turn to ask -- is shown in that
        conversation instead, unless its agent has just said the same thing there, which is not
        said twice; one saying a conversation's answer back to ask what next is the answer
        already there, and the next line typed reading that conversation answers it. The
        answers it offers are numbered, so that one is chosen by its number as well as by its
        words. What to say next, with nothing asked in words, is shown as nothing: the prompt
        is what asks it.

        Args:
          record: What the flow wants to know, and which outworlder wants it.
        """
        role = str(record.get("role") or "outworlder")
        if role not in self._outworlders:
            self._outworlders.append(role)
        self._knows_face(record)
        if self._form_of(record):
            self._shows_form(record, role)
            return
        asked = str(record.get("text") or "").strip()
        listening = record.get("mode") == "listen"
        repeated = bool(self._last_asked) and asked == self._last_asked.strip()
        # A conversation saying back what its agent answered, to ask what next: in that
        # conversation already.
        said_back = listening and asked == self._last_answer.strip()
        if held := self._held_in(record, said_back=said_back):
            self._asked_in[str(record.get("question"))] = held
        if listening and not asked:
            return
        key = f"{_OUTWORLDER}{role}"
        whose = self._whose(role)
        told = (
            t("Type an answer, or `/afk` to stop being asked")
            if not whose
            else t("Yours to answer · type an answer, or `/afk` to stop being asked")
            if whose == _YOU
            else t("It is {who}'s to answer", who=escape(whose))
        )
        hint = f"   [dim]{told}[/dim]"
        question = f"[yellow]{_SAID}[/] {escape(asked)}"
        # The outworlder's own transcript has all of it, and puts it on the one being read
        # where no conversation it is part of does.
        if not (held or said_back):
            self._shown_on[str(record.get("question"))] = self._attached
        self._part(key, question, packs=False, shared=not (held or said_back))
        shown = [(key, not held)]
        if held and not said_back:
            if not repeated:
                self._part(held, question, packs=False)
            shown.append((held, False))
        for into, shared in shown:
            for at, option in enumerate(record.get("options") or (), 1):
                self._into(
                    into, f"      [dim]{at}. {escape(option)}[/dim]", shared=shared
                )
            self._into(into, hint, shared=shared)

    def _answered(self, record: dict[str, Any]) -> None:
        """Shows a question answered, on its outworlder's transcript and the one being read.

        And in the conversation it is part of, where it is one: the answer is that
        conversation carried on.

        Args:
          record: What was answered, by whom, to which question.
        """
        asked = record.get("question")
        self._pending = [one for one in self._pending if one.get("question") != asked]
        held = self._asked_in.pop(str(asked), "")
        shown = self._shown_on.pop(str(asked), None)
        text, by = str(record.get("text") or ""), self._by(record)
        self._drafts.pop(str(asked), None)
        if (form := self._forms.pop(str(asked), None)) is not None:
            # A form's answer said back as what was picked and written, not as its JSON.
            text = summary(_answer_of(record), form.get("schema"))
        # Under the question where it is still on the screen, and not on one read since.
        self._said_by_you(
            text,
            f"{_OUTWORLDER}{record.get('role') or 'outworlder'}",
            by,
            shared=shown == self._attached,
        )
        if held:
            self._said_by_you(text, held, by)

    # -- Questions asked as a form ------------------------------------------------------------

    def _form_of(self, asked: Mapping[str, Any]) -> bool:
        """Whether a question is asked as a form: one with a schema for its answer.

        Args:
          asked: The question, as the runs said it -- asked, or pending.

        Returns:
          True for a schema question, and False for one answered in words.
        """
        question = str(asked.get("question"))
        schema = asked.get("schema") or self._forms.get(question, {}).get("schema")
        return isinstance(schema, dict)

    def _web_page(self) -> str:
        """Where the web page shows the epic or the chat going, or "" where that is not known.

        Only for this machine's own runs, and only where `hmz web` has listened here: a page
        on another machine is reached from that machine.
        """
        named = self._chat_now or self._epic_now
        if self._afar is not None or not named:
            return ""
        if self._web[0] == named:
            return self._web[1]
        from urllib.parse import quote

        from hmz import state

        # `<state>/web-port`, as the last `hmz web` here wrote it.
        try:
            said = (state() / "web-port").read_text(encoding="ascii").strip()
        except (OSError, UnicodeDecodeError):
            said = ""
        port = int(said) if said.isdigit() and int(said) in range(1, 1 << 16) else 0
        at = "chats" if self._chat_now else "epics"
        self._web = (
            named,
            f"http://127.0.0.1:{port}/#/{at}/{quote(named)}" if port else "",
        )
        return self._web[1]

    def _shows_form(self, record: dict[str, Any], role: str) -> None:
        """Shows a question asked as a form: its prompt, its context, and how to answer it.

        Read before it is answered: the prompt is the headline, what it carries is under
        that, and the form comes last -- a line saying it is there, which enter opens. Never
        opened by itself, which would be a screen taken from under somebody typing.

        Args:
          record: The question, with its `schema`, `context` and `face`.
          role: The outworlder asking it.
        """
        question = str(record.get("question"))
        self._forms[question] = record
        key = f"{_OUTWORLDER}{role}"
        web = self._web_page()
        first, _, rest = str(record.get("text") or "").strip().partition("\n")
        drawn: list[object] = []
        if rest.strip():
            drawn.append(Padding(Markdown(rest.strip()), (0, 0, 0, 2)))
        drawn.extend(blocks(list(record.get("context") or ()), web=web))
        drawn.append("")
        count = len(fields(record.get("schema")))
        owner = self._claims.get(role)
        if owner is not None and owner != self._me:
            who = escape(self._frontends.get(owner, owner))
            drawn.append(f"  [dim]{t('Waiting for {who}', who=who)}[/dim]")
        else:
            drawn.append(
                f"  [dim]{t('Form of {n} fields · Enter opens it', n=count)}[/dim]"
            )
        if record.get("face"):
            told = (
                t(
                    "The custom view is in the web page at {url}; Enter answers here "
                    "with the plain form.",
                    url=escape(web),
                )
                if web
                else t(
                    "The custom view is in the web page (`hmz web`); Enter answers "
                    "here with the plain form."
                )
            )
            drawn.append(f"  [dim]{told}[/dim]")
        # On the outworlder's own transcript, and on the one being read, which is where it
        # is answered from.
        self._shown_on[question] = self._attached
        self._part(
            key,
            f"[yellow]{_SAID}[/] [b]{escape(first or t('Question'))}[/b]",
            packs=False,
            shared=True,
        )
        for one in drawn:
            self._into(key, one, shared=True)

    def _shows_context(self, record: Mapping[str, Any]) -> None:
        """Shows what an outworlder was shown with nothing asked, on its own transcript.

        Args:
          record: The `shown` record: the `role`, and its `context`.
        """
        role = str(record.get("role") or "outworlder")
        if role not in self._outworlders:
            self._outworlders.append(role)
        key = f"{_OUTWORLDER}{role}"
        self._part(
            key,
            f"[cyan]{_SAID}[/] [dim]{t('{role} was shown something', role=escape(role))}[/dim]",
            packs=False,
        )
        for one in blocks(list(record.get("context") or ()), web=self._web_page()):
            self._into(key, one)

    def _opens_form(self, asked: Mapping[str, Any], typed: str = "") -> None:
        """Opens the form of a question, on what it held when it was last closed.

        Args:
          asked: The question, as the runs said it.
          typed: What was typed at the prompt for it, put in its first empty written field.
        """
        if self._asking is not None:
            return
        question = str(asked.get("question"))
        sheet = Asks(
            {**self._forms.get(question, {}), **asked},
            send=self._sends_form,
            keep=lambda draft: self._drafts.__setitem__(question, draft),
            draft=self._drafts.get(question),
            typed=typed,
        )
        self._asking = sheet
        self.push_screen(sheet, lambda _: self._closed_form(sheet))

    def _closed_form(self, sheet: Asks) -> None:
        """Lets go of a form that has closed."""
        if self._asking is sheet:
            self._asking = None

    def _types_into_form(self, asked: Mapping[str, Any], text: str) -> None:
        """Takes a line typed at a question asked as a form.

        A JSON object is the answer itself, as a caller would give it -- or any JSON, for a
        schema that is not an object. Anything else opens the form with what was typed in
        it, where it would have gone: words are how a question is answered at a prompt, and
        refusing them would be refusing the habit.

        Args:
          asked: The question.
          text: What was typed.
        """
        question = str(asked["question"])
        schema = asked.get("schema") or self._forms.get(question, {}).get("schema")
        whole = [one.name for one in fields(schema)] == [""]
        try:
            value = json.loads(text)
        except json.JSONDecodeError:
            value = None
        if not (isinstance(value, dict) or (whole and value is not None)):
            self._opens_form(asked, text)
            return
        self._answering.add(question)
        self._asks(
            "answer",
            refused=lambda: self._answering.discard(question),
            question=question,
            value=value,
        )

    def _sends_form(self, sheet: Asks, value: object) -> None:
        """Sends what a form was answered with, and closes it once the host takes it.

        What the host refuses is said on the form, beside the fields it is about.

        Args:
          sheet: The form.
          value: Its answer.
        """
        question = str(sheet.question.get("question"))
        self._answering.add(question)

        def took(_: dict[str, Any]) -> None:
            self._drafts.pop(question, None)
            self._closes_form(sheet)

        def failed(why: Exception) -> None:
            self._answering.discard(question)
            data = getattr(why, "data", None)
            errors = (
                cast("dict[str, Any]", data).get("errors")
                if isinstance(data, dict)
                else None
            )
            if self._asking is sheet:
                sheet.refused(
                    str(why),
                    [
                        cast("dict[str, Any]", one)
                        for one in cast("list[Any]", errors or [])
                        if isinstance(one, dict)
                    ],
                )
            else:
                self.show(f"hmz: {why}", "red")

        self._asks(
            "answer", took, failed=failed, quiet=True, question=question, value=value
        )

    def _closes_form(self, sheet: Asks) -> None:
        """Closes a form, and whatever was opened over it."""
        if sheet not in self.screen_stack:
            return
        while self.screen is not sheet:
            self.pop_screen()
        sheet.dismiss(None)

    def _withdrawn(self, record: Mapping[str, Any]) -> None:
        """Says why a question asked as a form went away unanswered, rather than letting it go.

        Under the question, where it is still on the screen; and the form comes down if it
        is up, saying so. A question in words is left as it always was.

        Args:
          record: The `withdrawn` record: the `question`, and `why`.
        """
        question = str(record.get("question"))
        form = self._forms.pop(question, None)
        if form is None:
            return
        self._drafts.pop(question, None)
        why = str(record.get("why") or t("it went away"))
        shown = self._shown_on.pop(question, None)
        self._into(
            f"{_OUTWORLDER}{form.get('role') or 'outworlder'}",
            f"  [dim]{t('Withdrawn: {why}', why=escape(why))}[/dim]",
            shared=shown == self._attached,
        )
        sheet = self._asking
        if sheet is not None and sheet.question.get("question") == question:
            self._asking = None
            self._closes_form(sheet)
            self.show(f"hmz: {t('The question was withdrawn: {why}', why=why)}", "dim")

    def _withdraws_form(self, waiting: set[str]) -> None:
        """Closes the form up where its question is no longer waiting, saying why.

        Args:
          waiting: The questions waiting now.
        """
        sheet = self._asking
        if sheet is None:
            return
        question = str(sheet.question.get("question"))
        if question in waiting:
            return
        self._asking = None
        self._closes_form(sheet)
        if question not in self._answering:
            self.show(
                "hmz: "
                + t(
                    "The question went away before it was answered (answered "
                    "elsewhere, or the run moved on)."
                ),
                "dim",
            )

    @property
    def _set_up(self) -> bool:
        """Whether there is an agent for each of the flow's agent roles.

        There is always a flow -- the interface opens on one -- so this is only ever short of
        an agent, which is a machine with no coding agent installed on it. A flow with no
        agent role is not short of anything: whoever is outside it is at this prompt.
        """
        return all(
            role in self._models and self._models[role].spec
            for role in self._flow_roles()
        )

    def _unheld(self, record: dict[str, Any]) -> None:
        """Says what became of the words an agent was holding when its turn ended.

        The turn is over and it never said it had them, so they are neither waiting nor
        taken: they were put to it, and what it did with them is between it and the backend.
        Every backend but codex runs such a word as a turn of its own afterwards, and codex
        drops it -- which is more than this can tell from here, so it says what it knows.

        Args:
          record: The agent whose turn ended, and what it was holding.
        """
        held = [str(one) for one in record.get("texts") or ()]
        if not held:
            return
        for text in held:
            self._said_by_you(text)
        agent = escape(short(str(record.get("agent"))))
        self.show(
            "[dim]   "
            + t(
                "Sent to {agent}, which ended its turn without acknowledging them",
                agent=agent,
                n=len(held),
            )
            + "[/dim]"
        )

    def _never_sent(self, record: dict[str, Any]) -> None:
        """Puts whatever was still waiting into the transcript, nothing being left to take it.

        A flow ends two ways -- stopped by hand, or of its own accord -- and both leave the
        pin holding lines that are not on their way anywhere. They come off it and into the
        transcript as what they turned out to be: a line typed at a flow that is gone has to
        be somewhere, or the next thing typed would quietly take its place.

        Args:
          record: What was waiting -- put to an agent, or queued -- and why it never went.
        """
        because = str(record.get("because") or "")
        because = _first(because)
        given: list[dict[str, Any]] = list(record.get("given") or ())
        queued: list[dict[str, Any]] = list(record.get("queued") or ())
        # Oldest first: what went to an agent went before what is queued.
        for one in given:
            self._said_by_you(str(one.get("text")), by=self._by(one))
        if given:
            # Put to an agent, which never said it had it: it may well have reached the
            # model, and saying it never went would be as wrong as saying it landed.
            self.show(
                "[dim]   "
                + t(
                    "Sent to the agent and not acknowledged: {why}", why=escape(because)
                )
                + "[/dim]"
            )
        for one in queued:
            self._said_by_you(str(one.get("text")), by=self._by(one))
        if queued:
            self.show(f"[dim]   {t('Never sent: {why}', why=escape(because))}[/dim]")


def _answer_of(record: Mapping[str, Any]) -> object:
    """The value a question asked as a form was answered with, as the runs said it.

    Args:
      record: The `answered` record: its `value`, or its `text` as the value's JSON.

    Returns:
      The value, or the text itself where it is not JSON.
    """
    if "value" in record:
        return record["value"]
    text = str(record.get("text") or "")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


def _machine() -> dict[str, object]:
    """What the interface knows about this machine, for a report of something going wrong.

    Which coding agents are installed, which accounts exist and how each was signed in, and
    where flows come from -- each as this machine's daemon answers it (`flows.backends`,
    `accounts.list`, `flowverses.list`), where it answers within a glance. Names and counts
    only: an account's variables are named nowhere and its values are read nowhere.

    A report is made where the daemon may be what went wrong, so none is started for it and
    none is waited on: what it does not say at once is left out, and nothing is raised.

    Returns:
      The description, as plain values something can write out as YAML.
    """
    import platform

    from .flows import source_of

    found: dict[str, object] = {
        "python": platform.python_version(),
        "system": platform.system(),
    }
    # The cheap ones first: `flows.backends` reads every account's models.
    said = _glances("accounts.list", "flowverses.list", "flows.backends")
    backends = said.get("flows.backends")
    if backends is not None:
        found["clis"] = sorted(cast("dict[str, Any]", backends.get("clis") or {}))
    accounts = said.get("accounts.list")
    if accounts is not None:
        found["accounts"] = [
            {
                "cli": str(one.get("cli") or ""),
                "name": str(one.get("name") or "") or "as local",
                "way": str(one.get("way") or "") or "-",
            }
            for one in cast("list[dict[str, Any]]", accounts.get("accounts") or [])
        ]
    verses = said.get("flowverses.list")
    if verses is not None:
        found["flowverses"] = [
            {
                "name": str(one.get("name") or ""),
                "source": source_of(str(one.get("url") or "")) or "-",
                "fetched": bool(one.get("fetched")),
                "installed": int(one.get("installed") or 0),
                **({"error": str(one["error"])} if one.get("error") else {}),
            }
            for one in cast("list[dict[str, Any]]", verses.get("verses") or [])
        ]
        if verses.get("updates"):
            found["flow_updates"] = len(verses["updates"])
    return found


def _glances(*methods: str) -> dict[str, dict[str, Any]]:
    """What this machine's daemon answers to each method, asked without starting or waiting.

    One session, and :data:`_GLANCE` for all of it, saying hello included: a method it
    refused, answered with other than an object, or had not answered by then is left out,
    and one not reached leaves everything out.

    Args:
      methods: The methods, each taking nothing.

    Returns:
      Each answer, by its method.
    """
    from hmz import where
    from hmz.reach.link import dialed

    answered: dict[str, dict[str, Any]] = {}
    until = time.monotonic() + _GLANCE
    try:
        peer, _ = dialed(where.at(), kind="tui", seconds=_GLANCE)
    except Exception:  # noqa: BLE001 -- no daemon to ask is a report without its answers
        return answered
    try:
        for method in methods:
            left = until - time.monotonic()
            if left <= 0:
                break
            try:
                said: object = peer.call(method, {}, timeout=left)
            except Exception:  # noqa: BLE001, S112 -- one it would not answer is left out
                continue
            if isinstance(said, dict):
                answered[method] = cast("dict[str, Any]", said)
    finally:
        with contextlib.suppress(Exception):
            peer.close()
    return answered


def _newer() -> str:
    """A newer release of Humanize, as this machine's daemon says it in hello, or "".

    The daemon this interface reached as it opened, which is not started again for this.
    """
    from hmz import where
    from hmz.reach.link import dialed

    try:
        peer, said = dialed(where.at(), kind="tui")
    except _UNREACHED:
        return ""
    with contextlib.suppress(Exception):
        peer.close()
    return str(said.get("newer") or "")


#: How long one `env.*` call is waited on: a host that stopped answering must not hold a shell
#: in raw mode, or an editor open, for good.
_ENV_PATIENCE = 60.0


#: What the editor understands, named as opencode names them, one step along: what answers
#: here is a flow rather than an agent, so opencode's `/agents` is `/flow`, and what a flow
#: runs on is an agent apiece rather than one model, so its `/models` is the page along from
#: it. There is no command for an agent on its own: an agent belongs to the flow that drives
#: it, and is set up on the page of `/flow` its agents are on. `coganchor cog` is not here
#: either: it is not a thing to do to a flow that is running, and it is a command line of its
#: own. What a run left behind is `/epics`, which is where the runs of this directory are --
#: and packaging one up to send is one of the things offered about the run under the cursor
#: there, rather than a command of its own about whichever run this screen happens to show.
#:
#: One table, read by everything that has anything to do with a command: the list offers what
#: is in it, the line under the editor says what each takes, and a line that was sent is
#: carried out by the row it names. Adding one is one row here rather than an entry in three
#: files that only a test kept in step.
#:
#: Written down here rather than beside the class, since a row names the method that carries
#: it out and the class has to exist first.
#: `/exit`, and `/quit` under the name the harnesses give it.
_EXIT = Command(
    "exit",
    "Exit",
    lambda app, _: app.action_exit(),
    # What becomes of the run is asked: left to the daemon holding it, or stopped.
    now=lambda app: (
        "" if not app.flow_running() else t("Exit · a running flow can be left running")
    ),
)

_COMMANDS: tuple[Command, ...] = (
    Command(
        "flow",
        "Set up a flow, or start one on a task",
        lambda app, argv: app.action_flow(
            argv[0] if argv else "", task=" ".join(argv[1:])
        ),
        takes="[flow] [task]",
        # Never refused -- the agents of a run are set up whatever is happening -- but only
        # that while one runs: no flow is offered after it, and one named is turned down.
        now=lambda app: (
            t("Set up the running flow's agents") if app.flow_running() else ""
        ),
    ),
    Command(
        "btw",
        "Ask side questions of this session; esc or /btw stops",
        lambda app, argv: app.action_btw(" ".join(argv).strip()),
        takes="[question]",
        # Of a session, which is where it is refused elsewhere -- but leaving it is not.
        refuses=lambda app: app.refused_btw(),
        now=lambda app: (
            t("Ask one more · alone, it leaves btw mode (Esc too)")
            if app.in_btw()
            else ""
        ),
    ),
    Command(
        "ai",
        "Talk to Ai-chan, who operates hmz for you",
        lambda app, _: app.action_ai(),
        now=lambda app: app.ai_now(),
    ),
    Command(
        "epics",
        "View and manage the epics here, or those of another daemon",
        lambda app, argv: app.action_epics(argv[0] if argv else ""),
        takes="[@daemon]",
    ),
    Command(
        "resume",
        "Resume the last epic in this folder",
        lambda app, argv: app.action_resume(argv),
        # Turned down with a flow going. And left out of the list with nothing here to carry
        # on, which is looked for off the screen, reading a flow being running it -- and so
        # only left out: typed, it looks again for itself, and says what it found.
        refuses=lambda app: app.refused_resume(),
        # In a chat it lists the chats had here, which it looks for as it is typed.
        unlisted=lambda app: not app.chatting() and app.nothing_to_resume(),
        now=lambda app: t("Resume an earlier chat here") if app.chatting() else "",
    ),
    Command(
        "env",
        "Files, changes and a terminal of the run's environments",
        lambda app, argv: app.action_env(argv[0] if argv else ""),
        takes="[role]",
        refuses=lambda app: app.refused_env(),
    ),
    Command(
        "settings",
        "Every setting: {pages}",
        lambda app, argv: app.action_settings(argv[0] if argv else ""),
        takes="[page]",
        offers=_PAGES,
    ),
    Command(
        "clear",
        "Clear the screen",
        lambda app, _: app.action_clear(),
        now=lambda app: t("Start a new chat") if app.chatting() else "",
    ),
    Command(
        "afk",
        "Toggle whether an agent may ask you",
        lambda app, argv: app.action_afk(argv),
        takes="[on|off]",
        # One outworlder from its own transcript, and every one of them from anywhere else.
        refuses=lambda app: (
            t(
                "{role} is held by {who}, so whether it is away cannot be said from "
                "here.",
                **held,
            )
            if (held := app.held_elsewhere())
            else ""
        ),
    ),
    Command(
        "claim",
        "Answer for this outworlder exclusively; `off` releases it",
        lambda app, argv: app.action_claim(argv),
        takes="[on|off]",
        # On the transcript of the one outworlder it holds, and nowhere else: which role is
        # meant is the one being read.
        where=frozenset({"outworlder"}),
        refuses=lambda app: (
            t("{role} is held by {who}, so it cannot be claimed here.", **held)
            if (held := app.held_elsewhere())
            else ""
        ),
    ),
    Command(
        "stop",
        "Stop the flow without asking",
        lambda app, _: app.action_stop(),
        refuses=lambda app: app.refused_stop(),
        now=lambda app: (
            t("Stop the turn, and go on with the chat") if app.chatting() else ""
        ),
    ),
    _EXIT,
    # The harnesses' own word for it, which is what fingers used to one of them type.
    replace(_EXIT, name="quit"),
    Command(
        "chat",
        "Back to the chat, which went on while a flow was on the screen",
        lambda app, argv: app.action_chat(argv),
        refuses=lambda app: app.refused_chat(),
    ),
    Command(
        "prefer",
        "What `$<name>` runs where it names both a skill and a flow",
        lambda app, argv: app.action_prefer(argv),
        takes="[native|flow]",
        offers=_PREFERS,
        refuses=lambda app: app.refused_prefer(),
    ),
)

#: The same rows by name, for the two readers that have a name in hand rather than a line to
#: finish: the row drawn beside an offer, and the command a sent line turned out to be.
_BY_NAME = {one.name: one for one in _COMMANDS}


def commands() -> tuple[Command, ...]:
    """Every command of the editor, as the table declares them."""
    return _COMMANDS
