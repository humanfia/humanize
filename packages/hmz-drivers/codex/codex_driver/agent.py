"""Codex: every turn on the app server, which is the same binary its own client speaks to.

``codex exec`` runs a turn and stops, which leaves nowhere to put a later word: by the time
there is something to say to a turn, the process saying it has gone. ``codex app-server``
holds the thread instead, so a turn is a message on a conversation that is still running --
which is what ``turn/steer`` steers, and what ``thread/goal/set`` sets a goal on. Both are
features of the thread rather than flags of a command line, and neither is a word in a prompt.

Which is the answer to the question anyone reading this asks first: Codex's own headless mode
is ``codex exec``, and this drives ``codex app-server`` instead. Three things live on the app
server and on nothing else. A flow's own callbacks reach a turn as ``mcp_servers.humanize`` on
a server started for this agent, so a tool is offered without a line being written into the
person at this machine's ``config.toml``. A word typed at a turn already running is
``turn/steer`` on a thread that is still there, which a process that has already exited has no
answer to. And an approval is a request the server makes and waits on, which is the one gate
``Moment.PERMISSION_REQUEST`` can actually refuse something at -- Codex's hook table cannot
be reached headlessly at all, since a hook is untrusted until its hash is in that same
``config.toml`` and the flag that lifts it, ``--dangerously-bypass-hook-trust``, is on
``codex exec`` and not on ``codex app-server`` (checked against codex-cli 0.153.4). So the
transport is chosen for what it can be asked to do, not for what it is called; everything
this driver would have written on a ``codex exec`` command line is sent as a parameter of the
thread or the turn instead, where it belongs to this agent alone.

What this driver writes that a bare ``codex app-server`` would not, each reachable and each
declared so a flow can ask beforehand: ``-c web_search=`` in both directions, which
:attr:`~hmz.harnessdrivers.engine.AgentConfig.web_search` says and `search` names;
``--disable goals`` when :attr:`~hmz.harnessdrivers.engine.AgentConfig.goals` is off, which
`pursue` and `goal` name; a ``serviceTier`` of ``priority`` when
:attr:`~hmz.harnessdrivers.engine.AgentConfig.service_tier` is ``fast``, which `tier:fast`
names; and a sandbox and approval policy read off the permission it is held to
(:func:`sandboxing`): `read-only` for one that writes nothing, `danger-full-access` for one that
writes somewhere, and approval `never` at both, the fence holding where the writes land. Two of
those have a third answer that is neither on nor off: a `web_search` nobody said writes no ``-c``
at all, and an agent held to nothing -- one driven by hand -- opens the thread with no sandbox and
no approval policy, which is this driver saying nothing, and the app server left wherever it
leaves itself. Codex's own settings that none of those already answer are
:class:`~.config.CodexAgentConfig`'s, and every one of them
defaults to whatever the bare CLI does: an install that sets nothing runs the command line
Codex would have run for itself.

A permission is held from outside, by a fence that whoever starts Codex puts around it, all of
it, although Codex is the one CLI here with a sandbox that speaks of writable roots, read
restrictions and allowed domains. That sandbox is put around the commands the agent runs and
around nothing else: not around Codex's own process, which reaches `ab.chatgpt.com` beside
its model on every turn (seen refused by the fence's proxy on codex-cli 0.153.4, the turn
going on without it), and not around the MCP servers and hooks it starts -- Humanize's own
callbacks, and whatever the person at this machine's `config.toml` names -- which run as
Codex runs. A permission said to be held by Codex would be one those reach straight past, so it is
said to hold none of it. And on a machine that lends no user namespace the claim would be empty
besides: bubblewrap cannot start there, and the Landlock backend 0.153.4 falls back to
(:data:`_LANDLOCK`) holds nothing but `read-only`. Unless the person at the machine names `codex`
in `sandbox.native`: then Codex's sandbox is told of the permission, turn by turn, where it can
say all of it, and nothing is put around Codex -- its commands held, and Codex itself, its MCP
servers and its hooks not (:meth:`CodexAgent.holds`), which the agent is told once. What the fence
does lean on Codex for is what no wall around a process can stop, being run by OpenAI rather than
here: its web search, and the ChatGPT apps an account has connected. A fence that cuts the network
turns both off, whatever `web_search` says -- ``-c web_search="disabled"``, which is the setting
that does, and ``--disable apps``. And at `read-only` a fence that grants it is not cut by Codex
instead: that sandbox cuts a command's network with its writes, so a `read-only` turn whose fence
grants the network is sent that sandbox with the network left on (:data:`_REACHING`). On Linux and
macOS a sandbox under a fence held around Codex is left to that fence (:func:`held_outside`):
Codex's own sandbox cannot start inside it.

What the app server is started with -- the web search, the fence, the features, the overrides
-- it reads once, so an agent set up as something else there runs its next turn on a server
started again, as :meth:`CodexAgent._knowing` says.

A chat's native input is the app server's too, which has
a call for most of what Codex's own prompt does with a line: a `$` skill and an `@` file go
into the turn as input items of their own, `!` is `thread/shellCommand`, and `/compact`,
`/review` and `/rename` are `thread/compact/start`, `review/start` and `thread/name/set`
(:meth:`CodexSession.natives`). What it has no call for is a dialog of Codex's interactive
interface, and is refused.
"""

# A session and the agent holding it are two halves of one object declared in one
# file, which is what the underscore keeps out of the package rather than out of them.
# pyright: reportPrivateUsage=false

from __future__ import annotations

import contextlib
import functools
import json
import re
import sys
import threading
import weakref
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, cast

from hmz.harnessdrivers._shared.host import NotOpenError, rules_merged
from hmz.harnessdrivers._shared.placed import (
    grant,
    granted,
    is_local,
    is_online,
    is_there,
    trusts_own_sandbox,
)
from hmz.harnessdrivers.engine import (
    EVERYWHERE,
    SUBAGENTS,
    AgentBase,
    AgentConfig,
    Counting,
    Edits,
    Event,
    Failed,
    Moment,
    NativeCommand,
    SessionBase,
    Strictness,
    Unrecoverable,
    Usage,
    Watchdog,
    say,
    strict,
)

from . import accounted
from .ledger import LIVE, Ledger
from .server import (
    _AppServer,
    _Knows,
    _Running,
)
from .settings import (
    _AGENTS,
    _ASIDE,
    _DRAWN,
    _EXTERNAL,
    _FULL,
    _HOLDING,
    _LANDLOCK,
    _MEMORIES,
    _MULTI_AGENT,
    _REACHING,
    _READING,
    _SANDBOXED,
    _landlocked,
    _offered,
    _starts,
    held_outside,
    held_policy,
    sandboxing,
    turning,
)

if TYPE_CHECKING:
    import os
    from collections.abc import (
        Callable,
        Generator,
        Iterable,
        Iterator,
        Mapping,
    )

    from pydantic import BaseModel

    from hmz.harnessdrivers._shared.placed import Grant
    from hmz.harnessdrivers.engine import Loaded

#: The feature that offers the agent the ChatGPT apps its account has connected, as tools
#: `chatgpt.com` serves and runs: a connector reaches whatever service it connects to from
#: OpenAI's side, where no fence around the CLI is. On by default on codex-cli 0.153.4, and
#: switched off for a fence that cuts the network, as the web search is.
_APPS = "apps"

#: The feature that has Codex take its proxy from the system's own settings -- on a Mac, the
#: network panel's -- rather than from `HTTPS_PROXY`. Under development and off by default on
#: codex-cli 0.154.0, but a `config.toml` may turn it on, and a Codex that has it on reaches
#: past the proxy a fence that cuts the network hands it in the environment: on 0.154.0 every
#: request of a turn so started went straight to `chatgpt.com`, was refused by the fence, and
#: was retried until the turn timed out. Switched off for such a fence, where this Codex has it
#: at all: one that does not know the name refuses to start (:func:`_offered`).
_SYSTEM_PROXY = "respect_system_proxy"

#: The feature that has Codex capture its shell's start-up state once per thread and source
#: it before every command, rather than start each one as a login shell. On by default on
#: codex-cli 0.153.4, which writes the capture into its own home and then checks it by running
#: `. <that file>` in a shell -- a command, which a supervised Codex runs on the target, where
#: its home is not. Every thread so started logged `Shell snapshot validation failed: ...: No
#: such file or directory` and went on as a login shell per command. So it is switched off for
#: a Codex whose commands land on another machine: each command is still a login shell on
#: that machine, which is the state a capture taken there would have restored.
_SHELL_SNAPSHOT = "shell_snapshot"

#: What the agent is noted to have been told where its own sandbox holds its permission, beside
#: the sandbox it has been told it runs below (:meth:`CodexAgent._stepped`).
_NATIVE = "sandbox.native"


#: The `/` commands of Codex's own prompt that hmz serves by calling the app server, with what
#: each does, in the words of Codex's own list where it has one (codex-cli 0.163.0).
_CALLED_COMMANDS = (
    ("compact", "summarize conversation to prevent hitting the context limit"),
    ("review", "review my current changes and find issues"),
    ("rename", "rename the current thread"),
    ("model", "choose what model to use from the next turn on"),
    ("effort", "choose what reasoning effort to use from the next turn on"),
)

#: The `/` commands of Codex's own prompt that are a dialog, a picker or a setting of its own
#: interactive interface, which the app server has no call for (codex-cli 0.163.0). The ones a
#: frontend keeps for hmz -- `/clear`, `/resume`, `/exit`, `/quit`, `/btw` and the rest
#: -- and the ones that are a conversation of their own rather
#: than a turn of this one -- `/new`, `/fork`, `/archive` -- are no entry of the catalogue at all.
_INTERACTIVE = (
    "permissions",
    "approvals",
    "mcp",
    "apps",
    "plugins",
    "hooks",
    "memories",
    "skills",
    "experimental",
    "status",
    "diff",
    "theme",
    "statusline",
    "title",
    "keymap",
    "vim",
    "logout",
    "feedback",
)

#: What a refused command is said to be.
_REFUSED = "served only by Codex's own interactive interface"

#: The files an `@` names that go as an image rather than as a mention, by suffix.
_IMAGES = frozenset({".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"})

#: A `/` command as typed: its name, and whatever follows it. A first word with another `/` in
#: it is a path rather than a command, and is not matched.
_SLASH = re.compile(r"/([A-Za-z0-9_-]+)(?:\s+(.*))?", re.DOTALL)

#: A `$` skill and an `@` path, each at the start of a word.
_DOLLAR = re.compile(r"(?<!\S)\$([A-Za-z0-9_.:-]+)")
_AT = re.compile(r"(?<!\S)@(\S+)")


@dataclass(frozen=True)
class _Skill:
    """One skill of Codex's own, as `skills/list` says it."""

    name: str
    path: str
    about: str


@dataclass(frozen=True)
class _Served:
    """How one native line is served.

    Attributes:
      method: The app server's call that serves it -- `turn/start`, `review/start`,
        `thread/shellCommand`, `thread/compact/start` or `thread/name/set` -- or "" for a line
        answered with :attr:`said` and nothing called.
      params: What that call is made with, besides the thread.
      said: What a line nothing is called for is answered with.
      line: What a turn of the model is given.
      native: Whether that turn is a native line, whose skills and files go beside it as
        items of their own.
    """

    method: str
    params: dict[str, Any] = field(default_factory=dict[str, Any])
    said: str = ""
    line: str = ""
    native: bool = False


def _target(args: str) -> dict[str, Any]:
    """What `/review` is to review, out of what was typed after it.

    Codex's own `/review` offers four targets in a picker, and typed they are its entries'
    words: nothing for the working tree's uncommitted changes, `base <branch>` for the changes
    against a base branch, `commit <sha>` for one commit, and anything else as the review's
    own instructions.

    Args:
      args: What followed `/review`.

    Returns:
      The `target` of `review/start`.
    """
    words = args.split()
    if not words:
        return {"type": "uncommittedChanges"}
    head = words[0].lower().lstrip("-")
    if len(words) == 2 and head in ("base", "branch"):  # noqa: PLR2004
        return {"type": "baseBranch", "branch": words[1]}
    if len(words) == 2 and head == "commit":  # noqa: PLR2004
        return {"type": "commit", "sha": words[1]}
    return {"type": "custom", "instructions": args.strip()}


class CodexSession(SessionBase):
    """A Codex conversation, held as a thread by the app server the agent runs.

    Every turn goes to the server rather than to a `codex exec` of its own, which is what
    leaves the turn somewhere to be talked to: the thread is still there, still running, so
    :meth:`interject` steers the turn under way instead of waiting for the next one.
    """

    _agent: CodexAgent  # every turn is run on the app server this agent holds

    #: `outputSchema` is the server's own: a turn started with one is constrained to answer
    #: in it, so the shape is asked for where the turn is started rather than in the prompt.
    shapes: ClassVar[bool] = True

    #: An app server takes a tool server as a `-c` of its own, so a flow's own callbacks
    #: reach this turn without a line being written into anybody's `config.toml`.
    takes_tools: ClassVar[bool] = True

    #: The thread is still there and still running, so a word put in is steered into the turn
    #: under way rather than answered as the next one -- which is what an app server buys.
    steers: ClassVar[bool] = True

    #: `thread/fork` takes the `cwd` the child is opened at, and reads the thread it cuts from
    #: out of the account's own store, which is not kept per directory.
    forks_elsewhere: ClassVar[bool] = True

    #: The app server holds every thread of the agent, and hears an interrupt only once the
    #: turn has answered; a goal is not a turn at all.
    cuts_transport: ClassVar[bool] = True

    def __init__(
        self, agent: AgentBase, cwd: str | os.PathLike[str] | None = None
    ) -> None:
        """Initializes a session holding no thread yet.

        Args:
          agent: The agent whose config every turn of this session runs at.
          cwd: The directory this conversation works in, as for `SessionBase`.
        """
        super().__init__(agent, cwd)
        #: The turn under way, which is what a word put in has to name.
        self._running = _Running()
        #: What the server is doing that takes no word until it is done, or "".
        self._closed_to = ""
        #: Where this conversation was last picked up, asked for again by name when the next
        #: turn wants a server: a thread taken to another one is read back off the disk there.
        self._on: _AppServer | None = None
        #: The model this conversation was moved to by a `/model` of a chat, or None for the
        #: agent's own.
        self._model: str | None = None
        self._overridden_on: _AppServer | None = None
        self._default_effort: str | None = None
        #: Codex's own skills for this conversation's workspace, by name, as `skills/list`
        #: last said them; None until asked, and again whenever a conversation opens.
        self._listed: dict[str, _Skill] | None = None
        #: Where this conversation's last turn of the model was sent, and the sandbox policy
        #: it was sent, which the thread keeps for the turns after -- a review's included.
        self._policed: tuple[_AppServer, str, str] | None = None
        #: Why this conversation's thread, as it was last opened or picked up on an accounted
        #: server, cannot be accounted, or "" (:meth:`_thread`).
        self._unaccounted = ""
        #: Whether the sign-in read for the call under way is a plan that includes its use.
        self._included = False

    @property
    def model(self) -> str:
        """The model the next turn of this conversation runs on.

        The agent's, unless a `/model` said in a chat has moved this conversation to another.
        """
        return self._model or self._agent.config.model

    def fork(
        self,
        *,
        into: AgentBase | None = None,
        cwd: str | os.PathLike[str] | None = None,
    ) -> SessionBase:
        """A second conversation carrying this one's history, on the model this one is on.

        As :meth:`SessionBase.fork`, which carries the effort a conversation has got to: the
        model a `/model` moved it to goes with it too.
        """
        made = super().fork(into=into, cwd=cwd)
        if isinstance(made, CodexSession):
            made._model = self._model
        return made

    def natives(self) -> list[NativeCommand]:
        """Codex's native input, as its app server can be asked for it.

        Its skills for this conversation's workspace as `$`, each sent as a skill input item;
        `@` for a file, sent as a mention or, for an image, as the image; `!` for a command,
        run by the app server's own `thread/shellCommand` -- unless Codex's own sandbox is what
        holds this agent (:meth:`CodexAgent.holds`), where nothing around Codex holds a command
        that call runs unsandboxed, and `!` is left to the chat to emulate inside a fence; the
        `/` commands the app server has a call for; and its interactive interface's own `/`
        commands, refused.

        Returns:
          The catalogue. The skills are listed once and again after a conversation opens; a
          Codex that cannot be asked for them yet has none listed.
        """
        held = self._agent.holds()
        return [
            *(
                NativeCommand(sigil="$", name=one.name, about=one.about, how="call")
                for one in self._listing().values()
            ),
            NativeCommand(sigil="@", name="", about="mention a file", how="call"),
            NativeCommand(
                sigil="!",
                name="",
                about="run a shell command",
                how="emulate" if held else "call",
            ),
            *(
                NativeCommand(sigil="/", name=name, about=about, how="call")
                for name, about in _CALLED_COMMANDS
            ),
            *(
                NativeCommand(sigil="/", name=name, about=_REFUSED, how="refuse")
                for name in _INTERACTIVE
            ),
        ]

    def _listing(self) -> dict[str, _Skill]:
        """Codex's own skills for this conversation's workspace, by name.

        Asked of the server this conversation is on, or of any of the agent's where it is on
        none yet; and asked again once a conversation opens (:meth:`_thread`), which is where
        Codex reads a workspace's skills afresh.

        Returns:
          Every enabled skill, the first of a name where two scopes have one; none where the
          server cannot be asked, which is not remembered.
        """
        if self._listed is not None:
            return self._listed
        try:
            server = self._on or self._agent.server
            answered: dict[str, Any] = (
                server.call("skills/list", {"cwds": [self._workspace()]}) or {}
            )
        except (Failed, OSError, ValueError):
            return {}
        listed: dict[str, _Skill] = {}
        entries: list[dict[str, Any]] = answered.get("data") or []
        for entry in entries:
            skills: list[dict[str, Any]] = entry.get("skills") or []
            for one in skills:
                name = str(one.get("name") or "")
                if not name or one.get("enabled") is False or name in listed:
                    continue
                interface: dict[str, Any] = one.get("interface") or {}
                about = str(
                    interface.get("shortDescription")
                    or one.get("shortDescription")
                    or one.get("description")
                    or ""
                )
                listed[name] = _Skill(name, str(one.get("path") or ""), about)
        self._listed = listed
        return listed

    def _served(self, prompt: str) -> _Served:
        """How a turn's prompt is served: as text, or -- in a native turn -- as Codex would.

        A native line is read as Codex's own prompt reads it. `!<command>` is the app server's
        shell command, run on the thread with no turn of the model; `/compact`, `/review`,
        `/rename`, `/model` and `/effort` are the server's own calls or this conversation's
        settings; a `/` command only Codex's interactive interface serves is refused, and one
        Codex has never heard of is answered as Codex answers it. Anything else is a turn whose
        input carries, beside the line itself, a skill item for every `$<skill>` in it and a
        mention -- or an image -- for every `@<path>` that names a file.

        What a command reads is the line's first paragraph: whatever the turn was handed after
        it -- words put in while nobody was working, or what a hook added -- is not a command,
        and is not run as one.

        Args:
          prompt: What the turn was given.

        Returns:
          How to serve it.
        """
        if not self.native_turn:
            return _Served("turn/start", line=prompt)
        line = prompt.split("\n\n", 1)[0].strip()
        if line.startswith("!") and line[1:].strip():
            return _Served("thread/shellCommand", {"command": line[1:].strip()})
        if (slash := _SLASH.fullmatch(line)) is not None:
            return self._commanded(slash[1], (slash[2] or "").strip())
        return _Served("turn/start", line=prompt, native=True)

    def _commanded(self, name: str, args: str) -> _Served:
        """How one `/` command of a native line is served.

        Args:
          name: The command, without its `/`.
          args: What followed it.

        Returns:
          How to serve it.
        """
        match name:
            case "compact":
                return _Served("thread/compact/start")
            case "review":
                return _Served(
                    "review/start", {"target": _target(args), "delivery": "inline"}
                )
            case "rename" if args:
                return _Served("thread/name/set", {"name": args})
            case "rename":
                return _Served("", said="/rename needs the thread's new name")
            case "model":
                return self._shifted(*args.split(maxsplit=1))
            case "effort":
                return self._shifted(self.model, args) if args else self._shifted()
            case _ if name in _INTERACTIVE:
                return _Served("", said=f"/{name} is {_REFUSED}")
            case _:
                # What Codex's own prompt answers a command it has no entry for with, rather
                # than sending it to the model.
                return _Served(
                    "",
                    said=f"Unrecognized command '/{name}'. "
                    'Type "/" for a list of supported commands.',
                )

    def _shifted(self, model: str = "", effort: str = "") -> _Served:
        """Moves this conversation to another model or effort, from the next turn on.

        Args:
          model: The model, or "" to say what it is now rather than move it.
          effort: The effort, in Codex's own words, or "" to leave it.

        Returns:
          What the line is answered with: what the conversation now runs at.
        """
        if model:
            if effort:
                try:
                    self._set_effort(effort, native=True)
                except ValueError as refused:
                    return _Served("", said=str(refused))
            self._model = None if model == self._agent.config.model else model
        shown = self._persistent_effort() or "Codex default"
        said = f"model {self.model}, effort {shown}"
        return _Served("", said=f"{said}, from the next turn on" if model else said)

    def _inputs(self, prompt: str, text: dict[str, Any]) -> list[dict[str, Any]]:
        """The input of a native turn: the line, and an item for each skill and file it names.

        Ordered as Codex's own prompt orders them: the images, the text, the skills, the
        mentions. The text is the line whole, `$` and `@` included, as Codex's own prompt
        sends it beside the items it names.

        Only the line's own first paragraph is read for them: what the turn was handed after
        it -- words put in while nobody was working, or what a hook added -- names nothing on
        the person's behalf.

        Args:
          prompt: The line, and whatever the turn was handed after it.
          text: The text item of it.

        Returns:
          The `input` of `turn/start`.
        """
        images: list[dict[str, Any]] = []
        mentions: list[dict[str, Any]] = []
        named: set[str] = set()
        line = prompt.split("\n\n", 1)[0]
        for word in _AT.findall(line):
            raw = str(word).rstrip(",.;:!?)]}'\"")
            given = local = Path(raw)
            try:
                given = Path(raw).expanduser()
                local = given if given.is_absolute() else Path(self.cwd, given)
                there = bool(raw) and local.exists()
            except (OSError, RuntimeError):  # `~nobody`, or a name no file could have
                there = False
            if not there or raw in named:
                continue  # not a file: an `@` that names none is text
            named.add(raw)
            sent = str(local if given.is_absolute() else Path(self._workspace(), given))
            if local.suffix.lower() in _IMAGES:
                images.append({"type": "localImage", "path": sent})
            else:
                mentions.append({"type": "mention", "name": local.name, "path": sent})
        listed = self._listing() if _DOLLAR.search(line) is not None else {}
        skills = [
            {"type": "skill", "name": skill.name, "path": skill.path}
            for name in dict.fromkeys(_DOLLAR.findall(line))
            if (skill := listed.get(str(name))) is not None
        ]
        return [*images, text, *skills, *mentions]

    def _stream(
        self, prompt: str, *, schema: type[BaseModel] | None = None
    ) -> Iterator[Event]:
        """Sends one turn to the server, saying what the agent says as it says it.

        Args:
          prompt: The input prompt for this turn.
          schema: The shape to answer in, which is a setting of the turn here: the server
            takes it as `outputSchema` and holds the last message to it.

        Yields:
          What the agent said, in the order it said it.

        Raises:
          subprocess.CalledProcessError: If the turn was refused, or the server stopped.
        """
        served = self._served(prompt)
        if not served.method:
            # Answered here: a setting of this conversation, or a command Codex would not run.
            yield Event(kind="result", text=served.said)
            return
        with self._lock:  # a conversation is a sequence: one turn at a time
            # Taken once and held for the whole turn: asking the agent for a server again may
            # be starting another one, and the thread this turn is on is the first one's.
            server = self._agent._taken(self._on)
            if self._cut:
                # Cut off while a server was being found or started for it: a cut that came
                # before there was a server to put down ends the turn here, before anything of
                # it is sent, as one that came later ends it at the server.
                server.give()
                raise Failed(
                    1, server._argv, "", f"cut off before it began: {self._cut}"
                )
            if served.method == "thread/shellCommand" and self._agent.holds(server):
                # Which that call would run outside the sandbox that alone holds it.
                served = _Served("turn/start", line=prompt, native=True)
            try:
                self._on = server
                # This turn runs on it: what holds the server holds the session.
                self._runs_in(server._argv)
                # Cleared first, so that a thread kept from a failed go that cannot be picked
                # back up is let go of like one whose turn was never taken.
                self._running.answered = False
                thread = self._thread(server)
                self._steps(server)
                # Known before the turn starts, so a word put in has a thread to name even
                # though the session is only opened once the turn has landed. The book goes
                # with it: the server reads every session's stream, and only this one knows
                # what it put in. The server too, so a steer goes to the one running this
                # rather than to whichever the agent hands out by the time somebody types.
                self._running.on = server
                self._running.thread = thread
                self._running.session = self
                self._running.strictly_capped = self.strictly_capped
                included = self._included = self._signs(server)
                if server.ledger is not None and (
                    why := server.refused or self._unaccounted
                ):
                    self._unaccountable(server, why)
                if self._id is None:
                    # The run's from here, as its rollout is, whether or not the turn lands.
                    self._tells(thread)
                self._running.took = self.took
                # This try's, at the turn's model, which nothing the server says names.
                self._running.landed = functools.partial(self._checks, landed=True)
                self._running.attempt = self._attempting()
                if included and served.method == "turn/start":
                    # A ChatGPT plan that includes its use, as read just now: what this try
                    # spends is API-equivalent, its use priced at list rates. Said of a turn
                    # alone, past every refusal: a review or a compaction is refused before
                    # anything is sent under a strict cap, and its attempt told nothing.
                    self._running.attempt.subscribed()
                self._running.model = self.model
                said = ""
                spent: Mapping[str, int] = {}
                costing = Usage()
                models: Mapping[str, Usage] = {}
                # Under a clock: a turn here waits on a queue the server's reader fills, and
                # an app server that has stopped filling it without stopping fills it never.
                # The server's own process is what the clock looks at -- a wedge and a long
                # build are told apart by what the machine is doing -- but the profile says that
                # this one is shared, so the watchdog puts it down through `_lets_go`
                # rather than signalling it out from under the agent's other conversations.
                with Watchdog(self, riding=lambda: server._proc) as watch:
                    for event in self._served_on(server, thread, served, schema):
                        watch.saw()
                        if event.kind == "result":
                            said, spent, costing = event.text, event.tokens, event.spent
                            models = event.models
                            continue
                        if not self._agent._watchers:
                            # On stderr, where every other backend puts its progress: a turn
                            # nobody can watch is a flow that reads as hung for as long as
                            # the turn takes. Something watching the agent shows the turn
                            # itself, and would then be showing it twice.
                            say(event.text, sys.stderr)
                        with (
                            watch.held()
                        ):  # a reader that pauses is not the server's silence
                            yield event
            except BaseException:
                # An opening turn the server never took: the thread opened for it may hold
                # nothing the server kept, so the next go opens another rather than picking it
                # up. One it did take stays this session's, for the next go to take again.
                if self._id is None and not self._running.answered:
                    self._running.thread = None
                raise
            finally:
                # Back for the next turn that wants one, whether this one ended or was
                # abandoned: a server nobody hands back is one the agent starts another beside.
                server.give()
            if not self._agent._watchers:
                # Where `codex exec` would have put the answer. Something watching the agent
                # has had it already, as the turn said it.
                say(said, sys.stdout)
            self._adopt(thread)  # a turn has landed, so the session is open
            yield Event(
                kind="result", text=said, tokens=spent, spent=costing, models=models
            )

    def _thinking(self, server: _AppServer) -> dict[str, Any]:
        """An omitted or null turn/start.effort keeps the previous override."""
        model, effort = self.model, self.effort
        if effort:
            self._overridden_on = server
        elif self._overridden_on is server:
            effort = self._default_effort
            if not effort:
                # A null effort in the mode's settings clears the override. Codex
                # picks the model default, even for a model absent from model/list.
                settings = {
                    "model": model,
                    "reasoning_effort": None,
                    # null injects the mode's built-in instructions on 0.153.4.
                    "developer_instructions": "",
                }
                return {
                    "model": model,
                    "collaborationMode": {"mode": "default", "settings": settings},
                }
        return {"model": model, "effort": effort} if effort else {"model": model}

    def _served_on(
        self,
        server: _AppServer,
        thread: str,
        served: _Served,
        schema: type[BaseModel] | None,
    ) -> Iterator[Event]:
        """Makes the call a turn is served by, saying what it says.

        Args:
          server: The server the turn is taken on.
          thread: The thread it is on.
          served: How it is served.
          schema: The shape to answer in, which only a turn of the model is asked for.

        Yields:
          What the call said, ending on its `result`.
        """
        params = {"threadId": thread, **served.params}
        turned = self._turned(server)
        policy = json.dumps(turned.get("sandboxPolicy"), sort_keys=True)
        match served.method:
            case "turn/start":
                text = {"type": "text", "text": served.line}
                started = params | {
                    "input": self._inputs(served.line, text)
                    if served.native
                    else [text],
                    **self._thinking(server),
                }
                if schema is not None:
                    started["outputSchema"] = strict(schema.model_json_schema())
                while True:
                    try:
                        yield from server.turn(started | turned, self._running)
                        if "collaborationMode" in started:
                            self._overridden_on = None
                        break
                    except Unrecoverable:
                        raise
                    except Failed as refused:
                        # Refused for requirements that changed under a running server: the
                        # thread is picked up under what they leave, and the turn taken again.
                        if self._running.answered or not server.learns(refused):
                            raise
                        self._thread(server)
                        self._steps(server)
                        if server.ledger is not None and (
                            why := server.refused or self._unaccounted
                        ):
                            self._unaccountable(server, why)
                        turned = self._turned(server)
                        policy = json.dumps(turned.get("sandboxPolicy"), sort_keys=True)
                # Kept by the thread for every turn after, a review's among them.
                self._policed = (server, thread, policy)
            case "review/start" if "sandboxPolicy" in turned and self._policed != (
                server,
                thread,
                policy,
            ):
                # `review/start` takes no sandbox of its own: it runs at what the thread's
                # last turn was sent. A thread no turn has yet been held to it on would run it
                # at the bare rung, which is wider.
                yield Event(
                    kind="result",
                    text="/review runs at what this conversation's last turn was held to, "
                    "and no turn of it here has been held to its fence yet: say something "
                    "first, then review",
                )
            case "review/start":
                # A review is a turn of the thread's own, on what the thread last ran on --
                # which the server charges it at. Codex runs it by a reviewer of its own, at
                # the model it reviews with, whose counts reach the thread as the reviewer's
                # own, whose spending nothing reports: not known exactly.
                if server.ledger is not None:
                    self._unaccountable(server, _REVIEWED)
                self._attempting().inexact()
                if self._included:
                    # Admitted, past every refusal: what it spends is a plan's included use.
                    self._attempting().subscribed()
                yield from server.turn(params, self._running, served.method)
            case "thread/name/set":
                server.call(served.method, params)
                yield Event(kind="result", text=f"renamed to {served.params['name']}")
            case _:
                if server.ledger is not None and served.method != "thread/shellCommand":
                    # A shell command reaches no model; a compaction asked for does, and
                    # admitted, past every refusal, it spends a plan's included use.
                    self._unaccountable(server, _COMPACTED)
                    if self._included:
                        self._attempting().subscribed()
                spent_in = (self._attempting(), self.model)
                with self._takes_none("it runs a command of its own"):
                    yield from server.operate(served.method, params, spent_in)

    @contextlib.contextmanager
    def _takes_none(self, doing: str) -> Generator[None]:
        """Refuses every word put in meanwhile, which no turn of the thread is open to."""
        self._closed_to = doing
        try:
            yield
        finally:
            self._closed_to = ""

    def interject(self, text: str) -> None:
        """Steers the turn under way, which the server takes into the turn it is running.

        Args:
          text: What to say to the agent.

        The server takes it and answers at once, and that answer is not the agent having
        heard: it says only that the word is bound to the turn. What says the model has it is
        the `userMessage` item the turn plays back, which is a `took` event.

        Raises:
          NotOpenError: If the server is running no turn for it to steer, or none yet: nothing
            of the word is sent.
          RuntimeError: Where the server takes none in what it is doing, however long that
            lasts; or, on a server launched accounted, if a strict cost cap holds the turn.
        """
        if self._closed_to:
            raise RuntimeError(f"codex takes no word while {self._closed_to}")
        running = self._running
        if running.turn is None or running.thread is None or running.on is None:
            raise NotOpenError("no turn is running to be talked to")
        if running.on.ledger is not None:
            # Put in while a response may be in flight, which Codex may then leave
            # unrecorded: refused before it is sent where a strict cost cap holds the turn --
            # a flow's word is then taken as the next turn -- and otherwise the turn's cost is
            # not known from here on.
            if self.strictly_capped:
                raise RuntimeError(_STEERED)
            if running.attempt is not None:
                running.attempt.inexact()
        ticket = self.steering(text)
        try:
            # The server the turn is on rather than the agent's now: they are the same one
            # unless something moved under it, and that is the case this is for.
            running.on.steer(running.thread, running.turn, text, ticket)
        except BaseException:
            self.took(ticket)
            raise

    def _permitted(self, server: _AppServer) -> dict[str, Any]:
        """What this session's calls tell the server the agent may do, and who is asked.

        What the agent wants (:meth:`CodexAgent.wants`), as the requirements the server runs
        under allow it (:meth:`_AppServer.chooses`).

        Args:
          server: The server the call is made on.

        Returns:
          The settings to send.

        Raises:
          Unrecoverable: Where those requirements allow nothing that will do.
        """
        agent = self._agent
        return server.chooses(
            agent.wants(server), lambda sandbox: agent.outside(sandbox, server)
        )

    def _under(self, server: _AppServer, call: Callable[[dict[str, Any]], Any]) -> Any:
        """Makes a call carrying what the agent may do, again each time Codex refuses that.

        Each refusal for the requirements it runs under is noted (:meth:`_AppServer.learns`)
        and the call made again under what they leave, until it is taken, refused for
        something else, or nothing is left (:meth:`_permitted`).

        Args:
          server: The server the call is made on.
          call: Makes it, given the settings.

        Returns:
          What it answered.
        """
        while True:
            try:
                return call(self._permitted(server))
            except Unrecoverable:
                raise
            except Failed as refused:
                if not server.learns(refused):
                    raise

    def _turned(self, server: _AppServer) -> dict[str, Any]:
        """What a turn of this session tells the server the agent may do.

        The thread's settings less those only a thread takes (:func:`turning`), and one more
        where the turn lands on another machine whose fence holds the sandbox, or on this
        Linux or Mac one where a fence is held around Codex at all -- the sandbox left to that
        fence (:data:`_EXTERNAL`) -- or where the sandbox is `read-only` and the permission
        it is held to grants the network. Codex's `read-only` sandbox cuts a command's network as
        well as its writes, which is narrower than a fence that writes nothing and reaches the
        web: so such a turn is sent :data:`_REACHING`, the same sandbox with the network left
        to its commands. Held by the Landlock sandbox a fenced thread runs (:data:`_LANDLOCK`)
        as it holds the bare sandbox -- on codex-cli 0.153.4 a `curl` under it answers 200 and
        a `touch` is refused.

        Args:
          server: The server the turn is taken on.

        Returns:
          The settings to send with `turn/start`.
        """
        settings = self._permitted(server)
        said = turning(settings)
        agent = self._agent
        held = grant(agent)
        if held is None:
            return said
        if agent.holds(server):
            runs = agent.runs
            cwd = self.cwd if runs is None else runs.cwd
            said["sandboxPolicy"] = held_policy(held, cwd, server.tmpdir)
            if self._agent._stepped(_NATIVE):
                self._narrates(
                    "codex: held to its permission by Codex's own sandbox, as sandbox.native "
                    "asks: that holds the commands the agent runs, reading everything, and "
                    "not Codex itself, its MCP servers or its hooks"
                )
        # Read off the sandbox as this server runs it, after any step down.
        elif held_outside(held, settings.get("sandbox"), local=is_local(agent)):
            said["sandboxPolicy"] = _EXTERNAL | {
                "networkAccess": "enabled" if held.online else "restricted"
            }
        elif settings.get("sandbox") == _READING["sandbox"] and held.online:
            said["sandboxPolicy"] = dict(_REACHING)
        return said

    def _thread(self, server: _AppServer) -> str:
        """The thread this session is, started or picked back up as needed.

        Args:
          server: The server to start it on, bound by the caller: a thread started on one
            server and a turn taken on another are a turn naming a thread nobody has.

        Returns:
          The thread's id, which is also the session's.

        Raises:
          Unrecoverable: Where the requirements Codex runs under allow nothing that will do,
            before the thread is asked for.
        """
        # A thread opened for a turn that failed is still this conversation, though no turn
        # has landed on it yet: taken again on it rather than on another -- a fork's child
        # rather than another child -- so that what that turn did is still in it.
        if (thread := self._id or self._running.thread) is None:

            def opening(settings: dict[str, Any]) -> tuple[str, dict[str, Any]]:
                opened = {"cwd": self._workspace(), "model": self.model, **settings}
                if self._forked_from is not None:
                    # Forked rather than started, for a session cut from another: the server
                    # loads that thread and answers with a thread of its own holding what it
                    # had got to, which is this session.
                    forked = {"threadId": self._forked_from, **opened}
                    result = server.call("thread/fork", forked)
                elif server.ledger is None or server.refused:
                    result = server.call("thread/start", opened)
                else:
                    # Told what each response spends as it lands (:mod:`.ledger`); opened
                    # without it where it is refused, and then not accounted.
                    try:
                        result = server.call(
                            "thread/start", opened | {"experimentalRawEvents": True}
                        )
                    except Failed as refused:
                        result = server.call("thread/start", opened)
                        why = f"its app server refused it raw events ({refused})"
                        self._unaccounted = self._unaccounted or why
                    else:
                        said = result["thread"]
                        server.ledger.opened(
                            str(said["id"]), str(said.get("path") or "")
                        )
                        answer = accounted.unanswered(
                            result, cast("accounted.Route", server.route)
                        )
                        self._unaccounted = self._unaccounted or answer
                # A configured workspace effort is already in the opening reply.
                self._overridden_on = None
                self._default_effort = result.get("reasoningEffort")
                return str(result["thread"]["id"]), settings

            self._unaccounted = ""
            self._confirms(server)
            started, settings = self._under(server, opening)
            server.holding(
                started,
                settings,
                self,
                replays=self._forked_from is not None,
            )
            self._confirms(server)
            if self._forked_from is not None:
                self._unaccounted = self._unaccounted or _FORKED
            self._listed = None  # a conversation opens: its skills are asked for afresh
            return started
        if server.holds(thread, self._permitted(server)):
            # Already open here, under exactly what this turn asks for -- which is the whole
            # of what `holds` says, so there is nothing left to tell it. Picking a thread up
            # reads it off the disk again, minutes of conversation read back to say what it
            # already says, and saying it again here would change nothing but the wait.
            return thread

        def resuming(settings: dict[str, Any]) -> dict[str, Any]:
            # Naming the model also keeps a cold resume from restoring the saved effort.
            resumed = server.call(
                "thread/resume", {"threadId": thread, "model": self.model, **settings}
            )
            answered = (
                cast("dict[str, Any]", resumed) if isinstance(resumed, dict) else None
            )
            # A live rejoin echoes our last override.
            if self._overridden_on is not server:
                self._overridden_on = None
                self._default_effort = (
                    answered.get("reasoningEffort") if answered is not None else None
                )
            if server.ledger is not None:
                # A thread still loaded may be picked up under what it was loaded with.
                said = (
                    accounted.unanswered(
                        answered, cast("accounted.Route", server.route)
                    )
                    if answered is not None
                    else "its thread/resume answer said nothing of it"
                )
                self._unaccounted = self._unaccounted or said
            return settings

        # Said again on the way back in: a thread picked up is picked up under the settings it
        # was left with, and this session's are what its agent's permission says now. What kept it
        # from being accounted stays for as long as the thread does.
        self._confirms(server)
        server.holding(thread, self._under(server, resuming), self, replays=True)
        self._confirms(server)
        if server.ledger is not None and not server.ledger.holds(thread):
            self._unaccounted = self._unaccounted or _COLD
        self._listed = None
        return thread

    def _confirms(self, server: _AppServer) -> None:
        """Asks of a thread opened or picked up what its server was started to hold.

        Asked of every one, which Codex configures afresh: before, for what outranks its
        command line now, and after, for what the workspace's own layer adds once Codex trusts
        it there. Codex's own agents and its memory kept out where the flow asked
        (:meth:`_AppServer.confirm_alone`), refused whatever the run; and on a server started
        accounted, what keeps the thread from being so (:meth:`_AppServer.unaccounted`), which
        the next turn is refused for only where a strict cost cap holds it
        (:meth:`_unaccountable`).

        Args:
          server: The server the thread is opened or picked up on.
        """
        config = self._agent.config
        if server.alone and (
            server.ledger is None or getattr(config, "own_agents", None) is False
        ):
            server.confirm_alone(self._workspace(), forgets=not config.memory)
        if server.ledger is not None and not self._unaccounted:
            self._unaccounted = server.unaccounted(self._workspace(), self.model)

    def _signs(self, server: _AppServer) -> bool:
        """Reads a sign-in's account again before a turn: whether its plan includes its use.

        Its thread was verified as it opened; what Codex reads the account by can change under a
        running server, so it is read again for each turn, and what keeps it from being
        accounted then stays for the thread's life (:meth:`_unaccountable`).

        Args:
          server: The server the turn is taken on.

        Returns:
          Whether what the turn spends is API-equivalent; False for any server but an accounted
          sign-in's, and for a thread not accounted.
        """
        route = server.route
        if route is None or not route.subscribed or server.refused or self._unaccounted:
            return False
        try:
            auth = server.call(
                "getAuthStatus", {"includeToken": False, "refreshToken": False}
            )
            account = server.call("account/read", {"refreshToken": False})
        except Failed as failed:
            why, included = (
                f"its app server did not say what it signs in as ({failed})",
                False,
            )
        else:
            why, included = accounted.signed(auth, account)
        self._unaccounted = why
        return included and not why

    def _unaccountable(self, server: _AppServer, why: str) -> None:
        """What a call about to be made here does where it cannot be accounted.

        Where a strict cost cap holds the turn
        (:attr:`~hmz.harnessdrivers.engine.SessionBase.strictly_capped`), it is refused before
        anything of it is sent, rather than sent to be stopped once it had begun to spend, and
        the attempt is told nothing: it spent nothing, and a charge not known would answer for
        it in place of the refusal. Otherwise what it spends is not known from the start.

        Args:
          server: The server it would have been made on.
          why: Why it cannot be accounted.

        Raises:
          Unrecoverable: Where a strict cost cap holds the turn.
        """
        if self.strictly_capped:
            said = f"codex: what this turn spends cannot be accounted: {why}"
            raise Unrecoverable(1, server._argv, "", said)
        self._attempting().inexact()

    def _steps(self, server: _AppServer) -> None:
        """Says, once for the agent, that this machine's Codex will not run it as it wants.

        Where the requirements the server runs under have it run the agent at another sandbox
        or approval policy than it wants -- found for this call or for another agent's on it
        -- and nobody has said so for this agent yet: on a server it started before, or one
        it starts after, the agent is told once and no more.

        Args:
          server: The server the thread was just opened or picked up on.
        """
        wanted = self._agent.wants(server)
        if "sandbox" not in wanted:
            return  # Held to nothing, so nothing asked of Codex for it to forbid.
        chosen = self._permitted(server)
        was = f"sandbox {wanted['sandbox']} with approval {wanted['approvalPolicy']}"
        now = f"sandbox {chosen['sandbox']} with approval {chosen['approvalPolicy']}"
        if now == was or not self._agent._stepped(now):
            return
        if chosen["approvalPolicy"] == wanted["approvalPolicy"]:
            asked = ""
        elif not self._agent.grants(server):
            asked = ", where what it asks for beyond that sandbox is refused"
        else:
            asked = ", where what it asks for is granted"
        self._narrates(
            f"codex: this machine's requirements will not run an agent at {was}, so it runs"
            f" at {now}{asked}"
        )

    def close(self) -> None:
        """Interrupt a holding background wait when closing the session."""
        if self._running.holding and not self._cutting() and not self._agent.stopped:
            self.interrupt(why="the session was closed")
        super().close()

    def _cuts(self) -> None:
        """Wakes a holding background wait and asks Codex to interrupt the turn."""
        running = self._running
        if running.holding:
            if running.on is not None and running.thread and running.turn:
                running.on.interrupt_turn(running.thread, running.turn)
            if running.wake is not None:
                running.wake("cut")
        super()._cuts()

    def _lets_go(self) -> None:
        """Takes down the app server, which is what a wedged turn here is waiting on.

        The agent's rather than this session's: one server holds every thread of it, so there
        is nothing of this conversation's own to put down. Every other turn on this agent goes
        with it, which is why this is the last thing tried rather than the first -- and why
        the watchdog says whose server it is before it does it. The threads survive on disk:
        the next turn starts another server and resumes this one by the id it already has.
        """
        self._agent._down()

    def _pursue(self, objective: str) -> Iterator[Event]:
        """Set the thread goal and stream the turns Codex starts until it is met."""
        with self._takes_none("it pursues a goal"):
            yield from self._pursued(objective)

    def _pursued(self, objective: str) -> Iterator[Event]:
        """The turns of a goal, which Codex opens and names itself."""
        server = self._agent._taken(self._on)
        try:
            self._on = server
            self._runs_in(server._argv)  # as for a turn
            thread = self._thread(server)
            self._steps(server)
            if self._id is None:
                self._tells(thread)
            server.call("thread/goal/set", {"threadId": thread, "objective": objective})
            thinking = self._thinking(server)
            while True:
                try:
                    for event in server.pursue(
                        {
                            "threadId": thread,
                            "input": [{"type": "text", "text": objective}],
                            **thinking,
                            **self._turned(server),
                        },
                        (self._attempting(), self.model),
                    ):
                        if not self._agent._watchers:
                            say(
                                event.text,
                                sys.stdout if event.kind == "result" else sys.stderr,
                            )
                        yield event
                    if "collaborationMode" in thinking:
                        self._overridden_on = None
                    break
                except Unrecoverable:
                    raise
                except Failed as refused:
                    if refused.output or not server.learns(refused):
                        raise
                    self._thread(server)
                    self._steps(server)
        finally:
            server.give()
        self._adopt(thread)


#: The execpolicy file of Humanize's in the `rules/` of a home of its own, under it.
_RULES = "rules/hmz.rules"

#: The database of what Codex remembers, under its home, named for its schema's version.
_REMEMBERED = "memories_*.sqlite*"

#: Why a thread Codex opens without raw events is not accounted: forked from another, or picked
#: up by an app server that did not open it -- one started again, say -- each of which Codex
#: attaches with them off, whatever it is asked (:mod:`.ledger`).
_FORKED = (
    "it was forked from another conversation, which Codex opens without raw events"
)
_COLD = (
    "it was picked up by an app server that did not open it, which Codex does without raw "
    "events"
)

#: Why a call other than a turn of the model is not accounted on an accounted server: each is a
#: turn Codex takes outside the one its ledger settles, or by a model of Codex's own.
_REVIEWED = (
    "a review is taken by a reviewer of Codex's own, whose spending nothing reports"
)
_COMPACTED = "a compaction asked for is a turn of its own, which nothing settles"
_STEERED = (
    "codex: a word put into a turn a strict cost cap holds cannot be accounted, since Codex "
    "may leave a response it cuts off unrecorded"
)


def _stop_all(servers: list[_AppServer]) -> None:
    """Takes down every server of a list."""
    for server in list(servers):
        server.stop()


def _forget_all(servers: list[_AppServer]) -> None:
    """Has every server of a list taken down, which is what an agent's finalizer holds."""
    for server in list(servers):
        server.forgets()


class CodexAgent(AgentBase):
    """Codex, driven over the app server so that a turn can be steered while it runs.

    Every moment a turn passes through, and one more: where the agent may ask for more than
    it has -- approval `untrusted` while a hook is hung on `PERMISSION_REQUEST`, or one of
    :data:`_ASKING` on a machine whose requirements forbid `never` or the sandbox the agent
    wants (:meth:`_Requirements.choose`) -- the server asks and waits for the
    answer, so that is the one place a hook here can say no to something and have the agent
    hear it. Everywhere else it is never asked, and a hook hung on that moment never fires.
    """

    moments: ClassVar[frozenset[Moment]] = (
        EVERYWHERE | SUBAGENTS | {Moment.PERMISSION_REQUEST}
    )

    service_tiers = ("default", "fast")

    #: codex keeps itself going toward an objective, which is what `pursue` reaches for.
    pursues: ClassVar[bool] = True

    #: What it counts, read off the same table its driver reads a usage with: the cached
    #: reads the server counts inside the input are reported beside it, as `cache_read`.
    counts: ClassVar[frozenset[str]] = frozenset(LIVE)

    # Not `attributes`: what Codex reports is each thread's running total rather than each
    # request at the model that served it, and some of what it spends is reported nowhere --
    # its own agents where they run, a request retried or cut off, a response the stream never
    # finished -- so no setting here makes every token known at its model. What one of its
    # custom providers or a ChatGPT sign-in spends can be accounted, off its per-response
    # records (:attr:`counting`).

    def __init__(self, config: AgentConfig, *, name: str | None = None) -> None:
        """Initializes an agent whose app server is not running yet.

        Args:
          config: The model and effort every session of this agent runs at.
          name: What to call this agent, defaulting to one nothing else answers to.
        """
        #: What this machine's Codex said of itself to this agent (:meth:`_finds`), which is
        #: asked for while its config is checked.
        self._learnt: dict[tuple[object, ...], bool] = {}
        super().__init__(config, name=name)
        #: The servers this agent has started, oldest first. As many as it has ever had
        #: conversations opened at once, and no more: a conversation is opened on a server
        #: nothing is running on, so a flow taking its turns one after another has exactly one
        #: however many sessions it opens and drops.
        self._servers: list[_AppServer] = []
        #: Every server this agent has started and not yet seen down, whatever the account or
        #: settings it is on now: one let go of from dispatch, one retired with a turn still
        #: running on it (:meth:`_knowing`) or one still being introduced to is this agent's
        #: to take down all the same. Pruned in place, so a server once down is not held on to.
        self._owned: list[_AppServer] = []
        #: What takes them down when the agent is collected, and at exit for one held to the
        #: end: holding the list rather than the agent. Made with the first server, so it runs
        #: before the sweep of the directory their homes are in, which is made with the first
        #: home.
        self._reaping: weakref.finalize[..., Any] | None = None
        #: Whether this agent has ever started one, which a server let go of is not enough to
        #: say: what goals cannot be disabled after is a server having run with them on, and
        #: one dropped for an account that moved is still up and still holding conversations.
        self._ever = False
        self._serving = threading.Lock()
        #: The sandboxes this machine's Codex was found to refuse that the agent has been told
        #: it runs below, and :data:`_NATIVE`, so that it is told once whatever server found
        #: it out.
        self._stepping: set[str] = set()

    @property
    def counting(self) -> Counting:
        """Accounted where the run takes what is accounted and nothing here keeps it from it.

        Each turn then runs on a server launched accounted -- its controls on the command
        line (:func:`~.accounted.controls`), each thread
        verified as it opens and opted into raw events, each turn settled off its records
        (:mod:`~.ledger`). Not known otherwise
        (:attr:`uncounted`).
        """
        if self.strictness is Strictness.ACCOUNTED and not self.uncounted:
            return Counting.ACCOUNTED
        return Counting.UNKNOWN

    @property
    def goals_enabled(self) -> bool:
        """Whether this agent may be run under a goal, which an accounted one may not.

        A goal is turns Codex takes by itself, outside the turn the ledger settles, and an
        ordinary turn's model can set one: an accounted launch turns the feature off
        (:func:`~.accounted.controls`), and `pursue` is refused.
        """
        return super().goals_enabled and self.counting is not Counting.ACCOUNTED

    @property
    def uncounted(self) -> str:
        """Why this agent's turns cannot be accounted, where the run takes what is, or "".

        The way its account was made, or a setting of the flow's that turns on what Codex
        spends outside its records (:func:`~.accounted.uncounted`).
        "" under any other strictness, which asks nothing more of a Codex agent than that it
        is not exact.

        Raises:
          ValueError: If this agent was configured with a provider there is no such thing as.
        """
        if self.strictness is not Strictness.ACCOUNTED:
            return ""
        return accounted.uncounted(
            self.node().way,
            own_agents=getattr(self.config, "own_agents", None),
            memory=self.config.memory,
            features=dict(getattr(self.config, "features", ())),
        )

    def _stepped(self, refused: str) -> bool:
        """Notes that the agent has been told it runs below what it was meant to here.

        Args:
          refused: The sandbox refused, or :data:`_NATIVE`.

        Returns:
          Whether this is the first it has been told of it, and so something to say.
        """
        with self._serving:
            if refused in self._stepping:
                return False
            self._stepping.add(refused)
            return True

    def disable_goals(self) -> None:
        """Disables both ``pursue`` and Codex's goal tools for this agent.

        The feature is selected when the app server starts, so a running server cannot be
        changed underneath sessions it already holds.

        Raises:
          RuntimeError: If this agent's app server has already started with goals enabled.
        """
        with self._serving:
            if self._ever and self.goals_enabled:
                raise RuntimeError(
                    f"{self.id}: goals must be disabled before its first turn"
                )
            super().disable_goals()

    @property
    def server(self) -> _AppServer:
        """One of this agent's app servers, started the first time one is needed.

        Whichever of them is up, and without saying a turn is running on it: this is for a
        caller with something to ask of Codex rather than a turn to run. A turn asks through
        :meth:`_taken`, which is what says a server is busy for as long as the turn takes.
        """
        with self._serving:
            knows, going = self._knowing()
            first = self._servers[0] if self._servers else None
        for one in going:
            one.stop()
        return first if first is not None else self._start(knows)

    def _taken(self, held: _AppServer | None = None) -> _AppServer:
        """The app server a turn about to start runs on, started if none of this agent's is free.

        A conversation belongs to the server that opened it: Codex will not pick a thread up
        on a second server while the first still holds its rollout open, so a session goes
        back to the one it was opened on for every turn it ever takes. What is chosen here is
        therefore where a session with no server yet is opened -- one nothing is running on,
        and one more only when every server this agent has is busy. So an agent runs as many
        as it has ever had conversations going at once: one for a flow that takes its turns in
        sequence however many sessions it opens and drops, and one apiece for a fleet that
        opens them all at once and works them all at once.

        They are taken down when the agent is collected, or at exit for one held to the end.
        One whose work is on another machine starts them here, holding the thread, and its work
        is done there -- the same split ``codex exec`` runs under. A flow that never sets a goal
        never starts one.

        Args:
          held: The server this session was opened on, if it has been opened: every later turn
            of it runs there, beside whatever else that server is running.

        Returns:
          The server, held for one turn until :meth:`_AppServer.give` hands it back.
        """
        with self._serving:
            knows, going = self._knowing()
            if held is not None and held in self._servers:
                held.share()
                taken: _AppServer | None = held
            else:
                taken = next((one for one in self._servers if one.take()), None)
        # Outside the lock, and before anything is started or picked up: a thread the retired
        # server still holds is one no other server can pick up until it is down.
        for one in going:
            one.stop()
        return taken if taken is not None else self._start(knows, taking=True)

    def _unsandboxed(self) -> list[str]:
        """Which of the `cli`-mode tools this agent shelves Codex runs outside its own sandbox.

        The ones :attr:`~.config.CodexAgentConfig.unsandboxed` names, and no other.
        """
        shelved = {one.name for one in self.shelf.shelved()}
        named = getattr(self.config, "unsandboxed", ())
        return [name for name in named if name in shelved]

    def _edits(self) -> Edits | None:
        """What is asked of the home each app server is started in.

        An execpolicy rule for each `cli`-mode tool that Codex is to run outside its sandbox
        (:meth:`_unsandboxed`): a command a rule allows is one Codex runs without it -- checked
        against codex-cli 0.160.0 on 2026-10-17, where under `--sandbox read-only` a script ruled
        `allow` reached a Unix socket and the same script under another name was refused it. In a
        `rules/` of the home's own, beside a link to each of the user's rule files, whose own
        directory is never written. Not where the CLI is the target's, which is told no rule.

        And the flow's directory for what Codex remembers, where it is given one, with a database
        of the home's own beside it.
        """
        names = [] if is_there(self) else self._unsandboxed()
        rules = "".join(
            f'prefix_rule(pattern=[{json.dumps(name)}], decision="allow")\n'
            for name in names
        )
        memory = self.config.memory_dir if self.config.memory else None
        if not rules and memory is None:
            return None
        return Edits(
            own=(("rules", False),) if rules else (),
            files={_RULES: rules} if rules else {},
            scoped=() if memory is None else (("memories", str(memory / "memories")),),
            without=() if memory is None else (_REMEMBERED,),
        )

    def virtual(
        self,
        skills: Iterable[Loaded] | None = None,
        merges: Iterable[tuple[str, str]] = (),
    ) -> Any:
        """What :meth:`_edits` asks, for a server this process starts itself.

        Which is one of a copy of this package: it goes with the last driver that does.
        """
        if names := self._unsandboxed():
            merges = (*merges, rules_merged(names))
        spec = super().virtual(skills, merges)
        memory = self.config.memory_dir if self.config.memory else None
        if spec is None or memory is None:
            return spec
        return replace(
            spec,
            kept=tuple(one for one in spec.kept if one != _REMEMBERED),
            private=(*spec.private, _REMEMBERED),
            scoped=(*spec.scoped, ("memories", str(memory / "memories"))),
        )

    def _knowing(self) -> tuple[_Knows, list[_AppServer]]:
        """What a server started now would know, dropping this agent's that know otherwise.

        Held with :attr:`_serving`. Read once for both the deciding and the starting: what a
        running server can be wrong about is which callbacks it enumerated, and a flow that
        builds an equal list of them afresh each turn has changed nothing.

        And what it was started with, as :meth:`_argv` writes it, and what it is held to. The web
        search, whether it has the network, the features, the overrides and the
        config's strictness are the server's command line and are read once, as it starts,
        so an agent :meth:`reconfigure`-d onto others is one whose server has to start again
        for its next turn to run at them -- a network cut while the server that searched stayed
        up would be cut from nothing. Restarted as the one that was said to stop
        asking is (:meth:`_down`), the threads staying on disk and each picked back up on the
        next server by the id it already has. And so is one started with nothing around it,
        Codex's own sandbox holding it (:meth:`holds`), once the agent is moved onto
        settings under which that sandbox no longer does -- a hook hung on
        `PERMISSION_REQUEST` between two turns, or the person taking `codex` out of
        `sandbox.native`: it is then held from outside, which only a server started inside it is.

        Returns:
          The account to start one as, the names of the flow's own callbacks to tell it about,
          the command that starts it and what it is held to -- and the servers the
          caller is to stop once it has let go of the lock. A server started as an account
          this agent has since left, or knowing a list of callbacks that is not the list it is
          offering now, is let go of rather than taken down: a turn on another thread may
          still be talking to it. The agent still owns it, and it goes down when the agent
          stops, a cut or the watchdog takes its servers down (:meth:`_down`), or the agent
          is collected. One started with settings the agent has since been moved off
          is retired (:meth:`_AppServer.retire`): among those returned where no turn is
          running on it, and taken down by the last turn that is where one is.
        """
        offering = self.toolbox.names()
        # Read before the environment is built out of it: a fallback landing between the two
        # reads would name the account the new server is *not* signed into, and a server that
        # believes it is already elsewhere is one nothing ever starts again.
        held = self.node()
        # Where an accounted launch's turns go, read with the account it is started as: what
        # its command line is given, and what its threads are verified against.
        route = (
            accounted.route(held.way, held.args)
            if self.counting is Counting.ACCOUNTED
            else None
        )
        # Asked once: what is started on it is told of the one answer.
        alone = self.holds()
        knows: _Knows = (
            held.name,
            offering,
            tuple(self._argv(offering, route, alone=alone)),
            self.config.fence if self.permit is None else self.permit,
            self.shelf.names(),
            tuple(one.name for one in self.loaded),
            alone,
            route,
        )
        self._forget_stopped()
        kept: list[_AppServer] = []
        going: list[_AppServer] = []
        for one in self._servers:
            if one._gone or one._proc.poll() is not None:
                # Exited under us: its threads are on disk, and picked up on the next server
                # rather than written to a pipe nobody reads.
                going.append(one)
            elif one.knows == knows:
                kept.append(one)
            elif one.knows[2:] != knows[2:] and one.retire():
                going.append(one)
        self._servers = kept
        return knows, going

    def _start(self, knows: _Knows, *, taking: bool = False) -> _AppServer:
        """Starts one more app server for this agent and remembers it.

        Called with :attr:`_serving` let go of. Its process is started and owned under it, so
        a stop cannot return with one still being started that it never saw; it is introduced
        to outside it, since a server takes a moment to answer for the first time and a fleet
        opening its sessions at once would otherwise start them in a queue, each session
        waiting out every start before its own.

        Args:
          knows: The account to start it as, the callbacks to tell it about and the command
            to start it with, as :meth:`_knowing` read them. Kept on the server rather than
            on the agent, so that two starting at once cannot leave the agent believing
            either is the other's.
          taking: Whether it is started for a turn, and so taken for it before anything else
            can see it: a server listed with no turn on it is one another thread's
            :meth:`_knowing` may retire and stop under the turn it was started for.

        Returns:
          The server, taken for one turn where `taking` says so and by no turn otherwise.

        Raises:
          subprocess.CalledProcessError: If it will not be introduced to, or the agent was
            stopped while it started.
        """
        # In a virtual home of its own, carrying every skill this agent was given: what the
        # server writes of its `config.toml` -- the trust of each workspace it opens a thread
        # in -- lands in the copy there, and goes with the server.
        home = self.homed() if self.owned is None else self.housed(self._edits())
        try:
            environ = self._environ()
            # With no fence around it where its own sandbox was found to hold it as this was
            # read, which is what its turns are then told.
            native = {"native": True} if self.owned is not None and knows[6] else {}
            argv = self.spawned(list(knows[2]), home=home, **native)
            with self._serving:
                server = None
                if not self.stopped:
                    server = _AppServer(
                        argv,
                        environ if home is None else home.environ(environ),
                        home,
                        self._errors(),
                    )
                    # Read off the command it was started with, which the agent's config may
                    # have moved on from since: listed only once that is said.
                    server.alone = f"{_AGENTS}=false" in knows[2]
                    if knows[7] is not None:
                        server.route = knows[7]
                        server.ledger = Ledger(self.kept())
                    self._forget_stopped()
                    if self._reaping is None:
                        self._reaping = weakref.finalize(self, _forget_all, self._owned)
                    self._owned.append(server)
        except BaseException:
            if home is not None:
                with contextlib.suppress(OSError):
                    home.drop()
            raise
        if server is None:
            if home is not None:
                with contextlib.suppress(OSError):
                    home.drop()
            raise Failed(1, argv, "", "agent stopped while app server started")
        server.knows = knows
        server.prices = self.prices
        server._held.append(weakref.ref(self))
        server.initialize(forgets=not self.config.memory)
        with self._serving:
            # Put down while it was introduced to -- by the agent stopping, or by a cut or the
            # watchdog taking every server down -- it is no server to hand a turn.
            stopped = self.stopped or server._gone or server._proc.poll() is not None
            if not stopped:
                if taking:
                    server.share()
                self._servers.append(server)
                self._ever = True
        if stopped:
            server.stop()
            raise Failed(1, argv, "", "app server stopped while it started")
        return server

    def natively(self, fence: Any) -> Any:
        """None of a fence, but where Codex's own sandbox holds this agent (:meth:`holds`).

        What an agent held by the engine's fence says of it, which one whose owner starts its CLI
        says as that is started.

        Args:
          fence: The fence this agent is held to.

        Returns:
          A fence that holds nothing from outside, where Codex's sandbox holds it; `fence`
          itself otherwise.
        """
        if self._alone(granted(fence)):
            return fence.without(filesystem=True, network=True)
        return fence

    def holds(self, server: _AppServer | None = None) -> bool:
        """Whether Codex's own sandbox holds what this agent is held to, and no fence does.

        That sandbox holds the commands the agent runs and nothing else, as the module says, so it
        holds nothing by default. Where the person at this machine named `codex` in
        `sandbox.native`, trading the rest for it; the CLI runs here, with its work, since a
        sandbox Codex makes on this machine holds nothing of a command run on another; the
        permission is one that sandbox can be told in full (:func:`held_policy`), which reads
        everything and takes nothing back beneath what it writes, `writableRoots` having no word
        for either; this Codex's sandbox starts here (:func:`_starts`); and the agent is asked
        nothing. An approval policy said in place of `never` -- `untrusted`, while a hook is hung
        on `PERMISSION_REQUEST` -- puts commands to this client, which grants them, and a command
        Codex was granted it runs outside its own sandbox, which then holds nothing. Otherwise
        it is held from outside, as though nothing had been named: never wider than the person
        asked for. Requirements that forbid `never` leave it held so, asking: what the agent then
        asks for is what would leave the sandbox, and is refused (:meth:`grants`).

        Args:
          server: The server of what is asked about, or None for one started now. What holds one
            that is up is what it was started with, whatever would be so by now.
        """
        if server is not None:
            return server.native
        held = grant(self)
        return held is not None and self._alone(held)

    def _alone(self, held: Grant) -> bool:
        """Whether Codex's own sandbox would hold this agent to a permission (:meth:`holds`)."""
        return (
            trusts_own_sandbox(self, "codex")
            and held.plain
            and not held.open
            and not self._asks()
            and self._finds(_starts)
        )

    def _finds[**P](
        self, asks: Callable[P, bool], *args: P.args, **kwargs: P.kwargs
    ) -> bool:
        """What this machine's Codex says of itself, False where it could not be asked.

        One answer for as long as this agent is there, that one too: what a server was started
        with is what its turns are told, and an owner that could not run Codex once may the next
        time. Another agent asks again.
        """
        if (key := (asks, *args)) not in self._learnt:
            try:
                said = asks(*args, **kwargs)
            except OSError:
                said = False
            return self._learnt.setdefault(key, said)
        return self._learnt[key]

    def _asks(self) -> bool:
        """Whether the config asks for an approval policy of its own in place of `never`.

        `untrusted`, while a hook is hung on `PERMISSION_REQUEST`. A config saying `never`
        says what it is told already, and is read as saying nothing.
        """
        return getattr(self.config, "approvals", "") not in ("", "never")

    def wants(self, server: _AppServer | None = None) -> dict[str, Any]:
        """What this agent's threads would be opened under, were nothing forbidden.

        What :func:`sandboxing` reads off the permission, with the approval policy the config says
        in place of `never` where it says one: the sandbox is the permission's, and whether the
        server asks before a command is something a flow may want a say in without the
        sandbox moving. Where Codex's own sandbox holds the permission (:meth:`holds`), that
        sandbox in place of full access (:data:`_HOLDING`).

        Args:
          server: The server they are opened on, as :meth:`holds` takes it.

        Returns:
          The settings.
        """
        config = self.config
        settings = sandboxing(grant(self), config.service_tier)
        if self.holds(server):
            if settings.get("sandbox") == _FULL:
                settings |= _HOLDING
        elif self._asks() and "approvalPolicy" in settings:
            settings["approvalPolicy"] = str(getattr(config, "approvals", ""))
        return settings

    def outside(self, sandbox: str, server: _AppServer | None = None) -> bool:
        """Whether a fence around Codex, rather than its own sandbox, holds it at a sandbox.

        Never where Codex's own sandbox holds it (:meth:`holds`). At `read-only` and
        `workspace-write` where a turn leaves Codex's sandbox to the fence (:func:`held_outside`);
        at full access, which Codex holds nothing of, wherever the fence is put up at all --
        around Codex on this Linux or Mac, or on the machine its turns land on.

        Args:
          sandbox: The sandbox.
          server: The server of what runs in it, as :meth:`holds` takes it.

        Returns:
          Whether it is held so.
        """
        held = grant(self)
        if held is None or held.open or self.holds(server):
            return False
        local = is_local(self)
        if sandbox in _SANDBOXED:
            return held_outside(held, sandbox, local=local)
        return not local or sys.platform in ("darwin", "linux")

    def confines(self, server: _AppServer | None = None) -> bool:
        """Whether Codex's own sandbox is all that holds what this agent is held to.

        Where it holds it natively (:meth:`holds`), and where the sandbox the agent wants is
        one no fence around Codex holds (:meth:`outside`). Then no wider sandbox will do, and
        nothing it asks to leave that sandbox for is granted (:meth:`grants`).

        Args:
          server: The server of what runs in it, as :meth:`holds` takes it.
        """
        return grant(self) is not None and not self.outside(
            str(self.wants(server).get("sandbox")), server
        )

    def grants(self, server: _AppServer | None = None) -> bool:
        """Whether what this agent asks for is granted, unless a hook refuses it.

        Where it is held to something, which holds what is granted -- but not where Codex's own
        sandbox is the only thing holding it (:meth:`confines`) and Humanize asked only because
        the requirements forbid `never`: there a yes is a command run outside everything that
        holds it. A policy the config asks for is the flow's, whose hook decides, but on a server
        that Codex's own sandbox holds (:meth:`holds`), which was told none.

        Args:
          server: The server that asks, as :meth:`holds` takes it.
        """
        if grant(self) is None or self.holds(server):
            return False
        return self._asks() or not self.confines(server)

    def _argv(
        self,
        offering: tuple[str, ...],
        route: accounted.Route | None = None,
        *,
        alone: bool = False,
    ) -> list[str]:
        """The command that starts one more app server for this agent.

        Args:
          offering: The names of the flow's own callbacks this server is to be told about,
            read by the caller so that the deciding and the starting see one list.
          route: Where the turns of a launch to be accounted go, None for one that is not
            (:attr:`counting`), read by the caller with the account it is started as.
          alone: Whether Codex's own sandbox is to hold it (:meth:`holds`).

        Returns:
          The command, before whatever the agent's provider adds to it.
        """
        argv = ["codex", "app-server"]
        if getattr(self.config, "strict_config", False):
            # First, because it decides how every `-c` after it is read. Off unless the
            # flow asked, which is what a bare app server does: it is the person at this
            # machine's `config.toml` this would also refuse, and theirs is not ours to fail.
            argv += ["--strict-config"]
        if not self.goals_enabled:
            # Per server rather than in config, so this flow changes no other Codex
            # session belonging to the user.
            argv += ["--disable", "goals"]
        if not self.config.memory:
            # Per server too, by both its names, its threads none a memory is drawn from.
            for name in _MEMORIES:
                argv += ["--disable", name]
            argv += ["-c", f"{_DRAWN}=false"]
        elif self.config.memory_dir is not None:
            if "memories" not in dict(getattr(self.config, "features", ())):
                argv += ["--enable", "memories"]
            argv += ["-c", f"{_DRAWN}=true"]
        # Launched to be accounted where its turns can be (:attr:`counting`): with what Codex
        # would spend outside its records off where the flow left it at its default.
        accounting = route is not None
        own = getattr(self.config, "own_agents", None)
        if own is False or (own is None and accounting):
            # And by both of what lets Codex run agents of its own, and what runs a model of
            # its own aside: as flags, which a workspace Codex trusts cannot outrank.
            argv += ["-c", f"{_AGENTS}=false", "--disable", _MULTI_AGENT]
            for name in _ASIDE:
                argv += ["--disable", name]
        offline = not is_online(self)
        features = getattr(self.config, "features", ())
        for name, on in features:
            # The rest of Codex's own switches, beside the one goals is. `codex features
            # list` is where the names and the defaults come from, and nothing is said here
            # for a feature nobody named -- so an agent configured with none of them starts
            # a server at exactly the defaults that command prints.
            if not (offline and name in (_APPS, _SYSTEM_PROXY)):
                argv += ["--enable" if on else "--disable", name]
        if offline:
            # Off whatever the flow said of it, for the reason the web search is below.
            argv += ["--disable", _APPS]
            # And this, so that the proxy the fence hands it is the one it goes through --
            # where this machine's Codex is the one started: a native one is the target's,
            # whose features `codex features list` here does not say, and a name it does not
            # know would keep it from starting. Left out there, the fence still cuts what a
            # system proxy would reach.
            if not is_there(self) and self._finds(_offered, _SYSTEM_PROXY):
                argv += ["--disable", _SYSTEM_PROXY]
        held = grant(self)
        sandboxed = sandboxing(held).get("sandbox")
        if (
            is_local(self)
            and _LANDLOCK not in dict(features)
            and (
                (held is not None and not held.open and not alone)
                or (sandboxed in _SANDBOXED and self._finds(_landlocked))
            )
        ):
            # Inside the fence, whatever it writes: a process Landlock holds may not mount
            # anything, and bubblewrap cannot build its sandbox without mounting, so there it
            # fails wherever it runs -- in the sandbox asked for, or in the one a Codex whose
            # requirements forbid full access steps a thread down to. Outside it, in a sandbox
            # Codex holds itself, where this machine lends bubblewrap no user namespace.
            # Either way a `read-only` thread would otherwise refuse every command it holds.
            # Not said where the flow named the feature either way, nor for a turn that lands
            # on another machine, whose sandbox is that machine's to start.
            argv += ["--enable", _LANDLOCK]
        if (
            not is_local(self)
            and not is_there(self)
            and _SHELL_SNAPSHOT not in dict(features)
        ):
            # Off where this Codex is supervised and its commands land on another machine,
            # which would be asked to read a capture kept in this one's home. A Codex that is
            # the target's own keeps its home there and captures there too.
            argv += ["--disable", _SHELL_SNAPSHOT]
        # Off where the fence cuts the network, whatever `web_search` says: the one tool the
        # fence cannot stop, left on beside a network it has cut, would be the network. Off
        # for an accounted launch too, a search being billed outside the response records:
        # the network permission it follows is kept.
        searching = False if offline or accounting else self.config.web_search
        if searching is not None:
            # Said in both directions, and as the top-level `web_search` mode rather than
            # `tools.web_search`: on codex-cli 0.153.4 a bare Codex searches -- its default
            # mode is `cached` -- and a turn told `-c tools.web_search=false` was seen to
            # search all the same, where the same turn told `-c web_search="disabled"` said
            # it had no such tool. The web search is run by the model's own API rather than
            # by a process here, so no fence around the CLI can stop it: this is the only
            # thing that does. `live` is the other direction, being what an agent that may
            # search is asked to do. Neither where nobody said one: an agent no flow was
            # asked about starts a server told nothing about searching at all, which leaves
            # it wherever the person at this machine's `config.toml` leaves it.
            mode = "live" if searching else "disabled"
            argv += ["-c", f'web_search="{mode}"']
        if route is not None:
            argv += accounted.controls(route)
        # Which is what `--listen stdio://` already is on 0.153.4, so this changes nothing
        # about how the server behaves -- it is said because this client can speak over one
        # transport and no other, and a default is a thing a CLI is free to move. A day when
        # it moves is a day this line is the difference between a clear refusal of a flag and
        # an app server listening on a socket nothing here is reading.
        argv += ["--stdio"]
        for key, value in getattr(self.config, "overrides", ()):
            # The same `-c` Codex's own client takes, scoped to this server: a
            # window asked for here is this agent's, and the user's config.toml is
            # left exactly as it was.
            argv += ["-c", f"{key}={value}"]
        if offering:
            # The flow's own callbacks, as the one thing Codex takes a tool it was
            # not shipped with on. Scoped to this server for the reason the overrides
            # are: nothing of the user's `config.toml` is written, and no other Codex
            # they are running is told about a tool that belongs to this flow.
            held = self.toolbox.command()
            argv += [
                "-c",
                f"mcp_servers.humanize.command={json.dumps(held[0])}",
                "-c",
                f"mcp_servers.humanize.args={json.dumps(held[1:])}",
                # Codex hands a server only the variables it names, and the bridge finds its
                # turn by this one.
                "-c",
                'mcp_servers.humanize.env_vars=["HMZ_CALLBACK"]',
            ]
        # And no hook table, which is the one thing this same `-c` will not carry. Codex has
        # one -- `hooks.pre_tool_use` takes a matcher and a command, and a table given here is
        # a source it knows by name -- but a hook is not run until it has been trusted, and
        # trust is a hash written into `hooks.state` in the user's own `config.toml`. The two
        # ways past it are a review screen in the TUI, where nobody is sitting, and
        # `--dangerously-bypass-hook-trust`, which `codex exec` takes and `codex app-server`
        # -- the one transport every turn here is driven over -- does not. So the only route
        # left is writing that hash into their config.toml, which is the thing this layer
        # exists not to do. Codex keeps the gate it already has: `PERMISSION_REQUEST` comes
        # over this same app server, and a hook hung there refuses a tool and is waited on.
        #
        # Last checked against codex-cli 0.153.4, where `hooks` is a stable feature that is on,
        # `codex exec --help` lists `--dangerously-bypass-hook-trust` and `codex app-server
        # --help` does not -- so it is still the whole of the reason, and a reader with a newer
        # Codex in front of them has a version to compare against and two `--help` to run.
        return argv

    def stop(self) -> None:
        """Takes no further turn, and takes down the servers a turn under way is waiting on.

        The servers first, so that closing the sessions never waits on one, and again after,
        for one a session started while they closed. Said to be stopped before either, so
        that a turn whose server goes down under it reads as stopped rather than as failed.
        """
        self._stopped = True
        self._down()
        super().stop()
        self._down()

    def _down(self) -> None:
        """Takes down every server this agent owns, one let go of from dispatch included.

        A server an account or a list of callbacks has since moved the agent off may still be
        carrying a turn (:meth:`_knowing`), and a cut or the watchdog putting the transport
        down means that turn as much as one on a server dispatch would hand out now.

        Taken under the lock they are started under and stopped outside it: a session on
        another thread may be starting one while this runs, and a list read twice would either
        stop that one or leave it running with nothing holding it.
        """
        with self._serving:
            servers = list(self._owned)
            self._servers = []
        _stop_all(servers)
        with self._serving:
            self._forget_stopped()

    def _forget_stopped(self) -> None:
        """Lets go of the servers seen down, held with :attr:`_serving`.

        Pruned in place: the list is the one the finalizer holds.
        """
        self._owned[:] = [one for one in self._owned if not one._stopped]

    def new(self, cwd: str | os.PathLike[str] | None = None) -> CodexSession:
        """Opens a new Codex session, in the directory it is given or in this one."""
        return CodexSession(self, cwd)
