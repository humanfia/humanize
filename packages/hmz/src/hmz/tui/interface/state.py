"""What the interface holds: its state, the run in front of it, and the transcripts it keeps.

The lowest layer of the interface (:class:`hmz.tui.app.Humanize`): every attribute is set in
:meth:`_State.__init__`, so each layer above reads the same ones. Beside them, what was set up here,
the run being read, its agents and the outworlders asked something now, the transcripts written
and read (what each is called, what you said put in one, the chat or the epic on the log, the
interface's own opening on its welcome box), what is asked of the runs, put in for the one thread
that asks it, and drawing from whichever thread is asking.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import re
import threading
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple, cast

from rich.box import HEAVY
from rich.console import Group
from rich.markup import escape
from rich.panel import Panel
from rich.text import Text
from textual import work
from textual.filter import NoColor
from textual.theme import Theme

from hmz.sdk.frontend import Runs
from hmz.sdk.frontend import notice_preferences as preferences
from hmz.sdk.frontend import runs_read as read_back
from hmz.tui import humanfia, own
from hmz.tui.closing import Stage
from hmz.tui.envs.reach import Reach
from hmz.tui.followed import Followed
from hmz.tui.history import History
from hmz.tui.model.figures import short
from hmz.tui.monitoring.screen import Monitoring
from hmz.tui.pick.agents import Held, opens_on, settled
from hmz.tui.pick.calls import _READING, LOCAL_DAEMON, agents_here, apart, kept_here
from hmz.tui.pick.flowsetup import budget_from, declaration, declared_of, params_of
from hmz.tui.pick.runtimes import opened_in
from hmz.tui.selecting import Transcript
from hmz.tui.shell import Shell
from hmz.tui.trusting import Trusting
from hmz.tui.words import speak, t

from .requests import Asked, Requests

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from pydantic import BaseModel

    from hmz.sdk.frontend import Budget, Link, Model, NativeCommand
    from hmz.tui.asking import Asks
    from hmz.tui.followed import Opened
    from hmz.tui.model.btw import Btw
    from hmz.tui.model.chat import Prefer
    from hmz.tui.model.flows import Declaration
    from hmz.tui.model.watching import Figures
    from hmz.tui.monitoring.model import BoardSeen
    from hmz.tui.noticing import Noticed
    from hmz.tui.pick.aichan import AiAsked
    from hmz.tui.pick.flowsetup import Declared
    from hmz.tui.pick.questions import Installs

    from .prompt import Editor

__all__ = [
    "_DOT",
    "_HOME",
    "_OUTWORLDER",
    "_RULE",
    "_YOURS",
    "_Remembered",
    "_RunSeen",
    "_State",
    "_by_path",
    "_escaped",
    "_remembered_of",
]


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


#: What the one agent of a chat is called as a role: the assistant.
_ASSISTANT = "assistant"


#: What the flow a chat was before chats were a kind of their own is called, as a record of
#: one that gives no kind names it, and as this workspace's flow was
#: written down while a chat was had in it.
_OLD_CHAT = "chat"


def _old_chat(flow: str) -> bool:
    """Whether a flow, as a record that gives no kind names it, is the flow a chat was."""
    return bool(flow) and re.split(r"[/#]", flow.rstrip("/#"))[-1] == _OLD_CHAT


def _by_path(flow: str) -> bool:
    """Whether a flow is named by its path, which no daemon offers to set up (`flows.setup`)."""
    return "/" in flow and os.path.exists(Path(flow).expanduser())  # noqa: PTH110 -- `Path` raises on 3.13


def _remembered_of(said: Declaration | str) -> dict[str, Any]:
    """What a workspace last set a flow up with, as `flows.get` answered it, or nothing.

    Args:
      said: What the daemon said the flow declares (:func:`hmz.tui.pick.flowsetup.declaration`), or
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


_YOURS = "❯"


#: What it rules the prompt with, above and below, and what it rules a sheet with.
_RULE = "─"

#: The dot Claude Code separates the parts of a line with.
_DOT = " · "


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


class _State(Stage[None]):
    """What the interface holds, and the transcripts it keeps."""

    #: Two counts `__init__` starts at nought and the layers above add to, declared here so that
    #: every layer reads them as the numbers they are.
    _chat_opens: int
    _resume_looks: int

    def __init__(
        self,
        flow: str = "",
        agents: Mapping[str, Runs] | None = None,
        params: BaseModel | None = None,
        link: Link | None = None,
        afar: tuple[str, str] | None = None,
        *,
        no_color: bool = False,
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
          afar: The daemon of another machine that link is through and the workspace there, or
            None for this machine's.
          no_color: Whether to draw as under `NO_COLOR`, which is not set for it: what this
            process starts would inherit it.
        """
        # `ansi_color` up front rather than left to the theme: Textual picks the filter it
        # runs every colour through inside `App.__init__`, before a theme set below could
        # have said anything, and under `NO_COLOR` the wrong one there turns the whole
        # interface a single shade of black.
        super().__init__(ansi_color=True)
        #: Whether no colour was asked for apart from the environment, which Textual reads.
        self.asked_no_color = no_color
        if no_color and not self.no_color:
            self.no_color = self.error_console.no_color = True
            # Where Textual puts its own: after what makes the terminal's colours true ones.
            self._filters.insert(1, NoColor())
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
        here = str(Path.cwd())
        opened_in(here)
        self._opened_on = kept_here(here)
        # What Settings > Themes and Language keep comes after those two, and the language
        # before anything is drawn (`own.py`).
        kept = own.kept(self._opened_on.get("look"))
        self.theme = humanfia.chosen(
            os.environ, self.available_themes, kept.looks(), no_color=no_color
        )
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
        #: The coding agents installed here, as the daemon last said (`_reads_agents`), and
        #: whether it has said: it may first have the packages of the agents' drivers to
        #: bring, which takes it minutes.
        self._agents: dict[str, tuple[Model, ...]] = {}
        self._agents_read = False
        #: Whether each of them has been asked what it runs, which one just installed has not;
        #: and whether it is known by now which there is to open on.
        self._models_asked = self._agents_known = False
        #: The line entered before that was known, which stays in the editor until it is
        #: (`_waits_for_agents`), with the place and the editor it was entered in; or None.
        self._unsent: tuple[str, object, Editor] | None = None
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
        #: Each chat asked to start and not answered yet, by the slot it starts on: its id, or
        #: "" for a new one. Until it is open no `chat.get` names its host, and what is said to
        #: it goes there all the same, behind its start.
        self._opening: dict[str, str] = {}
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
        #: Those of them that are not on the transcript being read, which was turned to since:
        #: put there once what its host held has all been told, or as it tells of them before.
        self._undrawn: list[str] = []
        #: What was said in the chat on the screen before its agent had a conversation to say it
        #: in, and by whom, as its host told it: put in that one as it opens.
        self._said_ahead: list[tuple[str, str]] = []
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
        #: What asks whether to trust a folder a session was refused for, once a folder.
        self._trusting = Trusting(self, self.show)
        #: Whose epics `/epics` lists: this machine's daemon until another is turned to.
        self._daemon = LOCAL_DAEMON
        #: The daemon of another machine and the workspace there whose host this follows,
        #: or None for this machine's: where every host is reached, until esc comes back.
        self._afar: tuple[str, str] | None = afar
        #: Which host the link held is attached to, as `(slot, afar)`.
        self._linked_to: tuple[str, tuple[str, str] | None] = ("", afar)
        #: And the Ai-chan conversation that host is, or None.
        self._linked_ai: dict[str, Any] | None = None
        #: Requests waiting to be asked, in order, on the one thread that asks them: a line
        #: typed twice is two lines in the order they were typed -- and moving to another host
        #: is one of them, so that what is asked after it is asked of that one, as is reading
        #: which backup targets a start may still name, just before the start names them.
        #: What opens a chat is asked beside them, and holds up that chat's alone.
        self._requests = Requests()
        #: The run going now, or None: which is what `a flow is running` means here.
        self._run: _RunSeen | None = None
        #: And the last one that went, kept once it is over: its sessions are still drawn on
        #: the monitor, and what their environments are is what that run was given.
        self._seen_last: _RunSeen | None = None
        #: The runs somebody told to stop, which have said so already and are not `done`.
        self._halted: set[int] = set()
        #: And the ones forced here, which go on unwinding but have nothing left to force.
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

    def _kept_here(self) -> dict[str, Any]:
        """What this machine's daemon has written down for this workspace: `settings.get`."""
        return kept_here(str(Path.cwd()))

    def _chat_agent(
        self,
        kept: Mapping[str, Any],
    ) -> Runs | None:
        """The agent a chat started here talks to, or None while there is none to talk to.

        Args:
          kept: What the daemon answered `settings.get` with just now. Not as it said when
            this opened: `/settings`, another frontend and the last chat here all write it.

        Returns:
          The one this workspace remembers for its chats, else the first agent there is to
          open on, as the daemon last said.
        """
        remembered = read_back(kept.get("chat") or None)
        if isinstance(remembered, Runs):
            return remembered
        spare = opens_on(self._agents)
        return spare[0] if spare else None

    def _chooses_agent(self, kept: Mapping[str, Any]) -> None:
        """Chooses the agent the next chat talks to, and has what is installed read again.

        Args:
          kept: What the daemon answered `settings.get` with just now.
        """
        self._chat_runs = self._chat_agent(kept)
        if self._chat_runs is None:
            self._agents_known = False
        self._reads_agents()

    @work(exclusive=True, group="agents")
    async def _reads_agents(self) -> None:
        """Asks the daemon what is installed here, for what falls back on it.

        Off the screen's thread, and left behind where this closes meanwhile: a daemon that
        has yet to bring the packages of the drivers answers once it has, minutes later. The
        agent of the next chat is chosen again on what it says, unless a chat has begun.
        """
        agents, unavailable = await apart(agents_here, _READING)
        # As it last said, where it was not reached now: with none installed, it says which
        # may be.
        if agents or unavailable:
            self._agents = agents
        kept = await apart(self._kept_here)
        self._agents_read = True
        if self._declared is not None:
            self._models = settled(self._models, self._declared.agents, self._agents)
        begun = (
            self._chat_id
            or self._starting
            or self._run is not None
            or self._continuing is not None
        )
        if self._chat_runs is None or (kept and not begun):
            self._chat_runs = self._chat_agent(kept)
        if not self._agents or self._models_asked or opens_on(self._agents):
            self._agents_known = True
        self._draw()

    def _sends_held(self) -> None:
        """Sends the line held, where what it waited for is known: the interface's to say."""
        raise NotImplementedError

    def _draw(self) -> None:
        """Redraws the lines around the editor: the prompt's to do."""
        raise NotImplementedError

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

    @property
    def _link(self) -> Link:
        """This interface's end of the runs, which it holds from the moment it is mounted.

        Raises:
          RuntimeError: If it is asked for before then.
        """
        if self._linked is None:
            raise RuntimeError("cannot access runs before the interface is mounted")
        return self._linked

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

    def _on_chat(self) -> bool:
        """Whether the log is on this interface's own chat, or on the next one to start.

        Not where the chat it has had goes on elsewhere, with the workspace's own host on the
        log: an Ai-chan conversation or another daemon's epic was left for it.
        """
        if self._ai is not None or self._afar is not None or not self.chatting():
            return False
        return self._slot.startswith("chat:") or not (self._chat_id or self._chat_slot)

    def _forceable(self) -> bool:
        """Whether a flow is stopping that nobody here has forced yet."""
        return self._stopping is not None and self._stopping not in self._forcing

    def asked_roles(self) -> frozenset[str]:
        """The outworlders asked something now, each by its role."""
        return frozenset(str(one.get("role") or "") for one in self._pending)

    def _asks(
        self,
        do: str,
        then: Callable[[dict[str, Any]], object] | None = None,
        *,
        refused: Callable[[], object] | None = None,
        quiet: bool = False,
        failed: Callable[[Exception], object] | None = None,
        late: bool = False,
        **said: Any,
    ) -> None:
        """Asks the runs one thing, off the event loop, in the order things were asked.

        One thread asks every request in turn: a request may take as long as what it asks
        does -- a flow is imported to start it -- and two lines typed one after the other
        must reach the run in that order. What it answers is drawn once it has; a refusal is
        said in red, in the words the runs refused it in.

        What opens a chat holds up what is asked of that chat after it, and nothing else. And
        what is asked of a chat is of that chat: the answer to one the screen has left since is
        dropped, and its refusal told in a card rather than in the transcript of another.

        Args:
          do: What to ask.
          then: What to do with the answer once it has come, on the screen, or None.
          refused: What to do once it has been refused, on the screen, or None.
          quiet: Whether a refusal is to go unsaid, for one that only says it was already so.
          failed: What to do with the refusal itself, on the screen, or None: for one whose
            further fields say more than its words -- an answer refused field by field.
          late: Whether `then` and `refused` are to be done though the screen has left the
            chat, and see to that themselves.
          said: What that takes.
        """
        # Where the screen is now, which is where it is said to, wherever it is by its turn.
        self._requests.put(
            Asked({"do": do, **said}, then, refused, quiet, failed, self._afar, late)
        )

    def _remembered(self, flow: str) -> _Remembered:
        """What this workspace last set one flow up with.

        Asked of the daemon (`flows.get` for a flow on offer, `settings.get` for one named by
        its path).

        Args:
          flow: The flow, by its name or its path.
        """
        if not _by_path(flow):
            return _Remembered.of(_remembered_of(declaration(flow)))
        return _Remembered.of(
            dict(kept_here(str(Path.cwd()), flow).get("remembered") or {})
        )

    def showing(self) -> str:
        """The chat or the epic on the log, by its id or its name; "" for neither."""
        if self.chatting():
            return self._chat_now or (self._chat_id if self._on_chat() else "")
        return self._epic_now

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


#: How long one `env.*` call is waited on: a host that stopped answering must not hold a shell
#: in raw mode, or an editor open, for good.
_ENV_PATIENCE = 60.0
