"""Claude Code: one ``claude --print`` held open, spoken to in JSON a line at a time.

The agent and the session of Humanize's own harness driver of Claude Code
(:mod:`hmz.harnessdrivers.builtin.claude.claude_driver`), written with the engine every harness
driver is written with (:mod:`hmz.harnessdrivers.engine`).

The session is built in layers, each a module that imports only the ones below it: what its
process starts with and under (:mod:`.claude_launch`), what each try spends and how the process
spending it is billed (:mod:`.claude_accounting`), and what the process says on its stream
(:mod:`.claude_reading`). The reading layer calls up to this one once, for what to say when
`bypassPermissions` is refused, through `_refused`, which it declares abstract. This one adds
its command line and settings, the life of its process, its native commands and controls, and
the turn.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import uuid
from collections import Counter
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, ClassVar, cast

from hmz.harnessdrivers.engine import (
    DRAIN_SECONDS,
    EVERYWHERE,
    SUBAGENTS,
    WAITING,
    AgentBase,
    AgentConfig,
    Event,
    Failed,
    Gate,
    Moment,
    NativeCommand,
    Unrecoverable,
    Unserved,
    Watchdog,
)

from . import claude_billing, claude_reading
from . import claude_records as records
from .background import Background
from .claude_accounting import Refused
from .claude_launch import ASKING, BYPASS, BYPASS_OFF, DECLINED
from .claude_reading import GATE, Reading
from .claude_settings import POLICED, said

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from pydantic import BaseModel

    from hmz.harnessdrivers.engine import Fence


#: Noninteractive orchestration tools that can move work beyond the ordinary turn HMZ owns.
#: An agent whose goals are disabled remains able to use its ordinary permission-bound tools,
#: but cannot escape into a hidden goal, subagent, wakeup, or cron lifecycle.
#:
#: `Agent` is the name the subagent tool is registered under and `Task` is an alias of it, so
#: the name is the whole of what has to be said: a 2.1.272 given `--disallowedTools Agent`
#: reports neither spelling in the tool list of its `system/init`, which is the tool having
#: gone rather than one of its names. `Workflow` is the same escape arriving under a newer
#: one -- a script the model writes that Claude compiles and runs, forking agents of its own
#: in the background out of it -- so an agent refused the first is refused this too.
#:
#: Re-checked against 2.1.337 on 2026-12-10, which warns of a rule that names no tool it
#: has: the `system/init` of a turn run with all six in `--disallowedTools` lists none of
#: `Task`, `ScheduleWakeup`, `CronCreate`, `CronDelete`, `CronList` or `Workflow`, where a
#: turn without the rule lists every one, and says nothing on stderr.
_CONTINUATION_TOOLS = (
    "Agent",
    "ScheduleWakeup",
    "CronCreate",
    "CronDelete",
    "CronList",
    "Workflow",
)

#: The tools that reach the web, by the names Claude calls them. Both, because searching and
#: fetching are one question here: an agent told not to search the web that went on reading
#: whatever page it liked would be answering the same question the other way.
#:
#: Withheld where the answer is no and nowhere else. Silence is not a no: an agent nobody said
#: anything about is one Claude ships these two to, so a rule written for it would be Humanize
#: taking a tool away in the name of a question it was never asked.
#:
#: And withheld from an agent whose fence cuts the network, which is a no said another way --
#: and the one way a fence from outside cannot say it. `WebSearch` is a server tool: the
#: search is run by the model API, which is the one host such a fence still lets through, so
#: a 2.1.284 held offline by the wall alone searches the web and quotes what it found.
#: `WebFetch` fetches from Claude's own process and would be stopped at the proxy, but a tool
#: refused by rule is one the model is told it cannot use rather than one that fails on it.
_WEB_TOOLS = ("WebSearch", "WebFetch")


_ALLOWED_TOOLS_MAX = 32

#: How long a directory spelled as a name may be before Claude cuts it short and tells it
#: apart from others cut the same way by a hash of the whole.
_PROJECT_MAX = 200


def _project(where: str) -> str:
    """A directory as Claude names the folder its conversations there are kept in.

    Every character that is not an ASCII letter or digit is a dash -- counted as Claude counts
    them, in UTF-16 code units, so a character outside the basic plane is two -- and a name
    longer than :data:`_PROJECT_MAX` is cut there and given the base-36 of a 32-bit string
    hash of the whole path. Read off Claude Code 2.1.282, where it is the one function that
    names a project directory.

    Args:
      where: The directory, absolute.

    Returns:
      The folder's name.
    """
    units = where.encode("utf-16-le")
    codes = [
        int.from_bytes(units[at : at + 2], "little") for at in range(0, len(units), 2)
    ]
    said = "".join(
        chr(code) if chr(code).isascii() and chr(code).isalnum() else "-"
        for code in codes
    )
    if len(said) <= _PROJECT_MAX:
        return said
    hashed = 0
    for code in codes:
        hashed = (hashed * 31 + code) & 0xFFFFFFFF
    if hashed >= 1 << 31:
        hashed -= 1 << 32
    return f"{said[:_PROJECT_MAX]}-{_base36(abs(hashed))}"


def _base36(number: int) -> str:
    """A non-negative number written in base 36, as JavaScript's `toString(36)` writes it."""
    digits = "0123456789abcdefghijklmnopqrstuvwxyz"
    said = ""
    while True:
        number, digit = divmod(number, 36)
        said = digits[digit] + said
        if not number:
            return said


_ALLOWED_TOOL_RULE_MAX_CHARS = 4096


#: The built-in tools Claude writes files with, withheld from an agent whose fence writes
#: nothing: taken off the tools it is shipped with rather than refused as it reaches for them,
#: so the model never plans around a tool it cannot use. Its shell stays -- a command it runs
#: is how it reads, searches and runs the tests -- and a write the shell attempts is the
#: fence's to refuse, as every write of every process the CLI starts is.
#:
#: Said as `--tools default` with these three in `--disallowedTools`, because `--tools` names a
#: set and cannot take one away from another, and the default set is not one list: a 2.1.316
#: ships `Glob`, `Grep` and `WebFetch` on some accounts and not on others, and tools of the
#: account's own on some (`Artifact` and its kin). Spelling the default out would hand an
#: agent tools its account does not ship and take away ones it does. A tool named in
#: `--disallowedTools` is gone from the tool list of the `system/init` -- withheld, not
#: refused on the call -- which is what `--tools` naming the rest would have said.
_WRITING_TOOLS = ("Edit", "Write", "NotebookEdit")


#: What Claude says, and exits on, when told `bypassPermissions` as root outside a sandbox it
#: was told of: 2.1.285 word for word.
_ROOT = "cannot be used with root/sudo privileges"


#: Why a gate is refused to a turn run by the Claude of the machine its work is on, and what to
#: do instead: that Claude runs under the settings of the account there, which nothing here reads.
_ANCHORED = (
    "a PreToolUse hook cannot gate this turn: its Claude Code runs on another machine, under "
    "settings Humanize cannot check there. Run this role in a LocalEnv or a local/PATH "
    "environment, or remove the PreToolUse hook"
)

#: The managed settings that drop a hook table from the command line.
_UNHOOKED = (
    "allowManagedHooksOnly",
    "disableAllHooks",
    "strictPluginOnlyCustomization",
)


#: Claude Code's commands that only its own interactive interface serves: a dialog, a picker,
#: a terminal it sets up, an account it signs in to. Print mode lists some of them among its
#: slash commands all the same, so they are taken out of what is passed and refused instead,
#: saying why.
_INTERACTIVE = (
    "config",
    "mcp",
    "agents",
    "login",
    "logout",
    "permissions",
    "doctor",
    "ide",
    "terminal-setup",
    "vim",
    "theme",
    "statusline",
    "hooks",
)

#: Why one of :data:`_INTERACTIVE` is refused.
_INTERACTIVE_ABOUT = "served only by Claude Code's own interactive interface"

#: The commands hmz serves by calling Claude Code's own operation rather than by passing the
#: line, so that the agent the chat records moves with the conversation.
_CALLED = {
    "model": "change the model this conversation runs on",
    "effort": "change how hard this conversation thinks",
}

#: The names frontends keep for hmz: Claude Code has a `/clear` of its
#: own, and a chat's is a new chat rather than Claude's.
_RESERVED = frozenset(
    {
        "clear",
        "resume",
        "exit",
        "quit",
        "btw",
        "flow",
        "epics",
        "settings",
        "chat",
        "prefer",
    }
)

#: A native line that is one of :data:`_CALLED`, with what it was given: the rest of the one
#: line, so that a prompt of more lines than that is no call and is passed as it was.
_CALLING = re.compile(r"/(model|effort)(?:[ \t]+(\S[^\n]*?))?[ \t]*")

#: What a try going on in a failed try's conversation is told in place of the ask, which that
#: conversation holds already.
_PICKING_UP = (
    "Your last reply was cut off by a failure between you and this session. Carry on with "
    "the request above from where you left off."
)

#: The failures a try is taken again in the conversation it left work in, rather than
#: started over: the connection's, the service's or the account's, which the conversation had
#: no part in. A request the API refused -- a conversation too long to go on with, a part of
#: it the API will not take -- would be refused again in it.
_RESUMES = frozenset({"dropped", "killed", "throttled", "spent"})


def _answer_to(line: str, named: str) -> dict[str, Any] | None:
    """Claude's answer to the control request sent as `named`, where this line is it.

    Args:
      line: A line Claude wrote.
      named: The `request_id` the request was sent under.

    Returns:
      The `response` it carries -- `subtype` `success` or `error`, and what was said with
      it -- or None for any other line.
    """
    try:
        said: Any = json.loads(line)
    except json.JSONDecodeError:
        return None  # not ours: Claude prints the odd plain line among the JSON
    if not isinstance(said, dict):
        return None
    held = cast("dict[str, Any]", said)
    answered: Any = held.get("response")
    if held.get("type") != "control_response" or not isinstance(answered, dict):
        return None
    response = cast("dict[str, Any]", answered)
    return response if response.get("request_id") == named else None


@dataclass(frozen=True, kw_only=True)
class ClaudeCodeAgentConfig(AgentConfig):
    """The common settings, plus what this CLI takes that Humanize has no word for.

    Everything else on Claude's command line is left at what `claude` itself does when it is
    passed nothing, so an agent nobody has configured takes its turn as the bare CLI would
    take it. A few of those omissions are chosen rather than merely unwritten, and are worth
    saying so that nobody adds them back as an obvious improvement. `--fallback-model` would
    have the CLI answer quietly on another model when the one asked for is overloaded, and
    Humanize already falls back by naming the whole place a turn moves to -- both at once is
    a turn that ran somewhere `agent.spec` does not say. `--max-budget-usd` counts dollars
    over the process, and this driver ends the process and resumes the conversation whenever
    the effort, the hook table or the offered callbacks move, so a cap spelled that way would
    start again in the middle of a session; what a turn may spend is :class:`Budget`, which is
    measured over the turn. `--no-session-persistence` would take away the resume and the fork
    this backend is written down as having, `--disable-slash-commands` would take away
    `/goal`, which is what :meth:`ClaudeCodeSession._pursue` runs on, and
    `--strict-mcp-config` would take the MCP servers of the person at this machine away for
    the length of a flow, which is not a flow's to do.

    Attributes:
      allowed_tools: Exact `--allowedTools` rules, in Claude's own spelling, for a bounded
        unattended flow. Empty for an agent held to nothing beyond what its fence says, which
        is the turn the CLI takes when it is passed no such flag.
      partial_messages: Whether a turn says what it is reaching for while the arguments are
        still being written, which is `--include-partial-messages`. On, and the one thing
        this driver asks of the CLI that the CLI does not do by itself: without it a tool call
        is announced only once the whole of what it was called with has arrived, and for a
        `Write` that is the file -- a minute of silence on a large edit, which reads from
        outside as a turn that has hung. Off is the flow's to choose, and the turn then says
        each reach once and whole, the way every backend with no such flag says it.
        `narrate` is the name a flow asks for it under before it is handed an agent.
      asks: Whether a fenced agent asks before every tool that would change something, for
        Humanize to answer: yes, unless a hook hung on `PERMISSION_REQUEST` says no. Off, it
        runs at Claude's `bypassPermissions`, which asks nothing, so such a hook would have
        nothing to refuse. None, the default, is on while such a hook is hung on the agent; a
        flow says which, since it hangs one on every agent it drives. Nothing for an agent
        with no fence, which Humanize tells nothing.
    """

    allowed_tools: tuple[str, ...] = ()
    partial_messages: bool = True
    asks: bool | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        if (
            len(self.allowed_tools) > _ALLOWED_TOOLS_MAX
            or self.allowed_tools != tuple(sorted(set(self.allowed_tools)))
            or any(
                not rule or len(rule) > _ALLOWED_TOOL_RULE_MAX_CHARS or "," in rule
                for rule in self.allowed_tools
            )
        ):
            raise ValueError("allowed_tools must be unique sorted Claude tool rules")


class ClaudeCodeSession(Reading):
    """A Claude Code conversation, addressed by an id chosen up front.

    Pinning beats ``--continue``, which resumes whichever session in this directory is newest:
    a second agent working alongside would steal the resume.

    The process stands for the life of the session rather than the length of a turn, which is
    what streaming input buys: the turns of one conversation are lines written to a Claude that
    is already there, and so is anything said to it while a turn is running.
    """

    #: `--json-schema` is Claude's own: it validates the answer against the schema before it
    #: hands it back, so a turn asked for a shape answers in it or does not answer.
    shapes: ClassVar[bool] = True

    #: `--mcp-config` takes a server on the command line, so a flow's own callbacks reach
    #: this turn without anything of the person at this machine's being written.
    takes_tools: ClassVar[bool] = True

    #: The process stands for the life of the session, so a word typed at a turn already
    #: running reaches it: `interject` writes it on the stream Claude is reading, and the
    #: `command_lifecycle` `started` that comes back under its own uuid is the agent having
    #: heard rather than the pipe having taken it.
    steers: ClassVar[bool] = True

    #: `--include-partial-messages`, which this CLI takes and the rest here have no flag for:
    #: a tool call is said the moment the model reaches for it rather than once the whole of
    #: what it was called with has been written. What is said here is that it can be asked
    #: for; whether a given agent asks is `ClaudeCodeAgentConfig.partial_messages`, on unless
    #: a flow says otherwise. A fact about driving this CLI rather than one about the CLI
    #: itself -- it is this driver that asks for the fragments and :meth:`_streaming` that
    #: reads them -- which is why it is declared here rather than in `hmz.coganchor.backends`.
    narrates: ClassVar[bool] = True

    #: Claude keeps a conversation under the directory it was held in, and `--resume` looks
    #: for it under the directory it is run in. A fork opened elsewhere is carried there first,
    #: by :meth:`_carry`.
    forks_elsewhere: ClassVar[bool] = True

    def __init__(
        self, agent: AgentBase, cwd: str | os.PathLike[str] | None = None
    ) -> None:
        """Initializes a session that has spent nothing yet.

        Args:
          agent: The agent whose config every turn of this session runs at.
          cwd: The directory this conversation works in, as for `SessionBase`.
        """
        super().__init__(agent, cwd)
        #: The conversation the process starting now resumes, or forks, by id: whose totals it
        #: starts from (:meth:`_restarted`). None for one it opens.
        self._resumed: str | None = None
        #: Whether the process starting now goes on in a failed try's conversation, where the
        #: ask is in already: told to go on rather than asked again (:meth:`_write`).
        self._picking_up = False
        #: The prompt a process was last asked, which is the one a failed try's conversation
        #: holds.
        self._prompted = ""
        #: The lines that conversation held before that prompt, by uuid: an answer among them
        #: is of an earlier turn, and says nothing of whether this one was begun.
        self._before = frozenset[str]()
        #: What the process now up was started to think at, so that a flow moving the effort
        #: mid-session is answered by starting one that thinks at the new one.
        self._at: str | None = None
        #: And the model, for the same reason: `--model` is read when Claude starts, and a
        #: model the conversation was moved to over the control protocol is the process's
        #: model from then on without starting another.
        self._modeled: str | None = None
        #: Which of the flow's own callbacks the process now up was told about, by the names
        #: it was told them under, so that a session whose offer changes between two turns is
        #: answered by starting one that was told what this turn is offering.
        self._offering: tuple[str, ...] | None = None
        #: What the command line just built said they were, read once while it was built and
        #: kept for the process it starts. Read once rather than twice: an offer landing from
        #: a sibling session between the two reads would be written down as a name the process
        #: was told about when the process was told nothing at all, and never asked again.
        self._telling: tuple[str, ...] = ()
        #: What of the config the process now up was built with, out of the settings only a
        #: command line can carry, or None while nothing is up. `reconfigure` says that every
        #: turn from then on runs at the new one, and these are read when Claude starts.
        self._built: tuple[tuple[str, ...], bool, bool, bool | None, bool] | None = None

    def _holding(self) -> list[str]:
        """Which conversation this process is to be holding: this one, or a fork of another.

        Three ways in, and the flag says which. A session with an id resumes it. A fork has
        no id of its own yet and the id of the one it was cut from: `--fork-session` is
        `--resume` told to mint a new id rather than reuse the one it was handed, so Claude
        loads the parent's turns and calls what follows a session of its own -- which it says
        on the first line it writes, and which this session then takes for good. Anything
        else is a conversation that does not exist yet, and is named up front.

        Returns:
          The flags, to go on the command line as they are.
        """
        if self._id is not None:
            self._resumed = self._id
            return ["--resume", self._id]
        if (worked := self._resumable()) is not None:
            # Another try at an opening turn the model had already worked on: that work is in
            # the conversation the failed try opened, which this one goes on in -- a turn of
            # hours lost to a dropped connection is not to be started over. Named before it
            # starts, so that a turn cut off while it does lands in it rather than nowhere.
            self._tells(worked)
            self._resumed = worked
            return ["--resume", worked]
        self._resumed = self._forked_from
        if self._forked_from is not None:
            return ["--resume", self._forked_from, "--fork-session"]
        # A fresh id per attempt: an opening turn that failed may still have left Claude
        # holding the id it was given, and retrying under that one would collide forever.
        # Taken as the try's own as it starts, whether or not Claude gets to say so.
        fresh = str(uuid.uuid4())
        self._tried_in = (self._nth_ask, fresh)
        return ["--session-id", fresh]

    def _resumable(self) -> str | None:
        """The conversation a failed try at the ask now being tried left work in, if any.

        Only the ask's own: an ask that failed every try leaves the session unopened, and the
        next starts a conversation of its own, as it always has. Only one the model answered
        in, as Claude wrote it down -- a try the model never answered left nothing worth going
        on with, and a conversation Claude never wrote down is one `--resume` cannot find.
        And only where Claude runs on this machine, which is where what it wrote down can be
        read: a home on another machine is the next process's own, and need not hold it.

        Returns:
          Its id, or None for none.
        """
        if (
            self._tried_in is None
            or self._tried_in[0] != self._nth_ask
            or self._faulted not in _RESUMES
        ):
            return None
        named = self._tried_in[1]
        if self._resuming == named:
            # The last try was told to go on in it and Claude never said it had: what it
            # wrote down holds no conversation to go on with. Started over, as before.
            self._tried_in = self._resuming = None
            return None
        written = self._written(named)
        # A fork's file starts with its parent's lines, whose answers are not the fork's.
        parent = None if self._forked_from is None else self._written(self._forked_from)
        try:
            besides = frozenset(
                str(one.get("uuid"))
                for one in (() if parent is None else records.lines(parent))
            )
        except OSError:
            besides = frozenset[str]()  # none that can be read
        if written is None or not records.answered(written, besides):
            return None
        self._resuming = named
        return named

    def _written(self, named: str) -> Path | None:
        """The file Claude wrote a conversation down in, where it can be read from here.

        Only where Claude runs on this machine: a home on another one is that process's own.

        Args:
          named: The conversation's id.

        Returns:
          Its file, or None for none to read.
        """
        import glob

        from hmz.harnessdrivers.engine import runs_elsewhere as elsewhere

        anchor = self._agent.anchor
        if anchor is not None and (anchor.native or elsewhere(anchor)):
            return None
        kept = self._agent.kept()
        if kept is None:
            return None
        # Under the directory this session works in first: an earlier fork carried elsewhere
        # left a copy of it there, as it stood then, which is not where it stands now. And
        # then anywhere, the id matched as it is rather than as a pattern.
        projects, name = kept / "projects", f"{named}.jsonl"
        return next(
            (
                found
                for spelled in self._spelled(self.cwd)
                if (found := projects / _project(spelled) / name).is_file()
            ),
            None,
        ) or next(projects.glob(f"*/{glob.escape(name)}"), None)

    def _spelled(self, where: str) -> tuple[str, ...]:
        """The directory Claude is run in for work in `where`, as either spelling of it."""
        at = os.path.abspath(where)  # noqa: PTH100
        if (anchor := self._agent.anchor) is not None:
            at = self._mirrored(anchor, at)
        return tuple(dict.fromkeys((at, os.path.realpath(at))))

    def _command(self) -> list[str]:
        """Builds the ``claude --print`` that reads turns from stdin and says events on stdout.

        Opens the session while it is unopened and resumes it once it has an id, which is what
        an anchored session needs: its process ends with each turn, so the next one has a
        conversation to rejoin. An unanchored session opens once and stays open.
        """
        # A process up whose sign-in or managed settings moved since it launched is not the
        # one that was classified (:meth:`_drifts`): it ends here, and this try starts afresh.
        starting = self._proc is None or self._proc.poll() is not None
        if not starting and self._held is not None and self._drifts(self._held):
            self._shut()
            starting = True
        # Read before anything is started, so that a launch the account's managed settings
        # make impossible is refused here rather than started and failed -- and not again
        # for a process already up, which was started under what was read then.
        if starting:
            self._held = None
            self._last_seen = None
            self._surrounding = self._around()
            self._forbidding = self._policy()
            self._refuses()
            self._switch = self._background_switch()
            if self._switch != "1":
                if isinstance(self._agent, ClaudeCodeAgent):
                    self._agent.check_background(self._check_version)
                else:
                    self._check_version()
        # Kept for the process it starts, as the offer below is: what its `system/init` says
        # it is running at is read against what it was told (:meth:`_declined`).
        self._launching = self._mode()
        argv = [
            "claude",
            "--print",
            "--input-format",
            "stream-json",
            "--output-format",
            "stream-json",
            "--verbose",
            # Also gives us the runId of a task completion delivered mid-reply.
            *(["--replay-user-messages"] if self._switch != "1" else []),
            *(
                # A message arrives whole when the block it is a part of has finished, and a
                # tool call's block is not finished until the whole of what it was called
                # with has been written -- which for a `Write` is the file. Without this the
                # turn says nothing from the moment the model reaches for something to the
                # moment it has finished saying what it reached with, which is a minute of
                # silence on a large edit and reads as a turn that has hung. With it the
                # reach is announced as it happens, and :meth:`_streaming` is what reads it.
                # The one thing this line asks for that the CLI would not do by itself, which
                # is why it is the config's to take back.
                ["--include-partial-messages"]
                if getattr(self._agent.config, "partial_messages", True)
                else []
            ),
            *self._holding(),
            *(
                # The mode the fence means, where there is a fence (:data:`BYPASS`), said
                # the way the effort below is. An agent with no fence at all is one Humanize
                # says nothing to Claude about, which leaves it at whatever mode `claude
                # --print` would have run at on this account. The flag carrying "" would not
                # be that -- it would be a mode named badly -- and Claude has no mode of its
                # own meaning "whatever you were going to do", so the two words go onto the
                # line together or neither of them does.
                ["--permission-mode", self._launching] if self._launching else []
            ),
            *(
                # A fence that writes nothing holds its agent by the tools it is given: its
                # file-writing ones taken off the default set (:data:`_WRITING_TOOLS`, where
                # the `--disallowedTools` half of it is said), its shell kept.
                ["--tools", "default"] if self._grant() is False else []
            ),
            *(
                # A fenced agent runs where nothing is asked, so nobody is at a prompt to
                # answer for it -- and what is still asked, Humanize answers: whatever Claude
                # asks at `bypassPermissions` regardless (a question for its user, which an
                # `ASK_USER` hook is hung for), everything the account's own mode asks where
                # it forbids that one, and everything while a hook is hung on
                # `PERMISSION_REQUEST`. An agent with no fence is not that agent: what it
                # stops to ask about is between it and the account it runs on, and taking
                # the deciding for one would be Humanize answering a question nobody put to
                # it.
                #
                # `stdio` routes every request to us: each one is read as a
                # `control_request` and answered -- `allow`, unless a `PERMISSION_REQUEST`
                # hook says no, with the account's own hard `deny` list still the CLI's to
                # enforce.
                #
                # Not in `claude --help` any more. What 2.1.272 documents is
                # `--permission-prompts <host|none>`, "who answers permission prompts with
                # --print", defaulting to `host` -- "the SDK host or --permission-prompt-tool"
                # -- which reads as though the routing were already the default and this the
                # legacy spelling of it. Tried, it is not: a 2.1.272 run at `--permission-mode
                # manual` without this flag sends no `control_request` at all, with or without
                # `--permission-prompts host` said outright. It denies the tool by itself and
                # names it in the result's `permission_denials`, and the turn ends having
                # asked for something and changed nothing. The host it means is one that
                # announced itself over the control protocol, and a reader of the stream is
                # not that. So the flag stays: without it a fenced agent would decide
                # nothing, a flow's `PERMISSION_REQUEST` hooks would see none of what they
                # are hung for, and a question for its user would be declined before any
                # `ASK_USER` hook heard it.
                ["--permission-prompt-tool", "stdio"]
                if self._grant() is not None
                else []
            ),
            "--settings",
            told := json.dumps(self._settings(), separators=(",", ":")),
            "--model",
            self._agent.config.model,
            # The rung, where there is one. An agent at no rung is one Humanize says nothing
            # to Claude about, which leaves the model at whatever effort the account gives it
            # -- a flag carrying nothing would be read as a rung named badly, and 2.1.x warns
            # about an effort it does not know and then runs at its default anyway, which is
            # the same turn with a line of noise in front of it.
            *(["--effort", self.effort] if self.effort else []),
        ]
        if self._shaping is not None:
            # Claude validates the answer against this itself, so a turn that lands has
            # answered in the shape: what comes back is the object, and nothing else.
            argv += ["--json-schema", json.dumps(self._shaping.model_json_schema())]
        # A tool call is a tool call, and `--disallowedTools` is that call written as a rule.
        # Three things are said with it and the flag takes one list, so they are one list: an
        # agent whose goals were switched off is refused the tools that would carry work past
        # the turn Humanize is holding -- a subagent of its own, a wakeup, anything on the
        # scheduler -- one told not to search the web is refused the two that reach it, and
        # one whose fence writes nothing the three it writes files with. Everything else it
        # may reach for is what its fence lets it reach.
        denied: list[str] = []
        if self._grant() is False:
            denied += _WRITING_TOOLS
        if not self._agent.goals_enabled:
            denied += _CONTINUATION_TOOLS
        # `is False` rather than falsy, because the answer has three states and the third is
        # nobody having been asked: a rule written for that one would take the two tools away
        # in the name of a question this flow never put. A fence that cuts the network is
        # asked, whatever `web_search` says.
        if self._offline():
            denied += _WEB_TOOLS
        # One comma-joined word per flag rather than the rules as words of their own, which
        # is the one spelling every 2.1.x reads the same -- 2.1.333 tightened how it takes a
        # list split over several. Re-checked against 2.1.337.
        if denied:
            argv += ["--disallowedTools", ",".join(denied)]
        allowed_tools = getattr(self._agent.config, "allowed_tools", ())
        if allowed_tools:
            argv += ["--allowedTools", ",".join(allowed_tools)]
        # Read once and kept, so that what the process is recorded as having been told is
        # what this line actually tells it.
        self._telling = self._agent.toolbox.names()
        if self._telling:
            # The flow's own callbacks, as the one thing Claude takes a tool it was not
            # shipped with on: a server on the command line rather than a line written into
            # anybody's settings file. Added to whatever the person at this machine has
            # configured rather than replacing it -- `--strict-mcp-config` would take their
            # own servers away for the length of this flow, which is not this flow's to do.
            argv += [
                "--mcp-config",
                json.dumps(self._agent.toolbox.config(), separators=(",", ":")),
            ]
        # How the process about to start is billed, read before anything of it is sent; the
        # one up is told to this try where the spawn is decided (:meth:`_start`).
        if starting:
            self._classifies(told)
        return argv

    def _start(self, argv: list[str]) -> subprocess.Popen[str]:
        """Starts the process if it is not up, the one decision of whether one starts.

        The process up, still up, goes on taking turns under the classification its launch
        was read for, told to this try. One that went away since the command was built for it
        is not the one any command was built for: the command is built again, and the launch
        it is for classified afresh, before it starts.
        """
        proc = self._proc
        if proc is not None and proc.poll() is None:
            if self._held is not None:
                self._bills(self._held.billed)
            return proc
        if not self._fresh:
            argv = self._command()
        return super()._start(argv)

    def _settings(self) -> dict[str, Any]:
        """What this process is to run under, as the settings named on its own command line.

        A JSON literal rather than a path, and never a file: `--settings` is how Claude Code
        is told something for the length of one run, and what is said here is this flow's for
        the length of this one. Nothing of the user's own settings is written or replaced --
        what they have configured goes on being theirs, and what is here is added to it in the
        way Claude adds a command line to a file. Which is why nothing is said that this turn
        is not asking for: a key written here is the same key in their own settings answered
        over, so the hook table is here when something is hung on that moment and `fastMode`
        when the tier asked for is `fast`, and neither is here to say no on the turns that
        want neither.

        `disableAllHooks` goes with the table, said false, and never without it. A gate holds
        only if it holds for the whole of the run, and that one setting answers for every hook
        at once: so a turn that is gated says its table stays in force, and a turn with no
        table to serve says nothing of it and leaves whatever answers it alone. Which would
        answer the user's own `true` over too, and switch their own hooks back on with the
        table: so a gated turn on an account whose own settings say it is refused instead,
        which is the one thing read here of theirs.

        The hook table is the part that matters. Every other moment of a turn is read off the
        stream this session is already reading, and read there a `PreToolUse` arrives after
        Claude has announced the tool and is about to run it: a flow refusing one would be
        describing what already happened. Claude's own table is the one place it stops and
        waits to be told, so that is where Humanize puts the moment -- pointed at
        `coganchor internal hook`, which the turn's cog carries back to the hooks hung on this
        agent.

        Said only where something is actually hung on that moment. A table is a program Claude
        starts and then waits for before every tool it runs, one call after another -- so a
        table written for hooks that are not there is a relay spawned per file read and a
        quarter of a second added to each, for nothing. A hook hung or taken down between two
        turns is answered the way a moved effort is, by ending this process and resuming the
        conversation in one started under the new answer; one hung while a turn is running is
        read off that turn's own stream instead, watching the tool rather than gating it,
        which is what `Hooks.gated` says and what every backend without a table does anyway.

        A turn anchored to another machine is refused one: run in a mirror of that machine
        (:meth:`Gate.tabled`), or by that machine's own Claude, which runs under the settings of
        the account there, which nothing here reads.

        Returns:
          The settings, as the mapping the flag takes.

        Raises:
          Unserved: For a gated turn anchored to another machine, and for a turn a table would
            gate on an account whose own settings switch every hook off.
        """
        settings: dict[str, Any] = {}
        # Every other choice of model, made the agent's where it is not Anthropic's: in the
        # settings rather than the environment, since the settings Claude keeps for the
        # person outrank its environment and this line outranks them. Kept as told, so that
        # what the process is compared against later is what it was started with.
        self._aliases_told = self._aliased()
        if self._aliases_told:
            settings["env"] = dict(self._aliases_told)
        # Under a strict cost cap, every input of the process's classification said at what
        # it resolved to as it launched (:func:`~.claude_billing.pins`): the command line
        # outranks the layers a session's own tools can write, so what the process was
        # classified as holds for its life however those change while it runs.
        if self.strictly_capped and self._surrounding.read:
            pinned = claude_billing.pins(self._surrounding)
            settings["env"] = pinned.pop("env") | settings.get("env", {})
            settings.update(pinned)
        # Said where the tier asked for is `fast`, and left out otherwise. `--settings` is
        # layered over the settings the person at this machine keeps, so a key written here is
        # an answer of theirs overruled: `"fastMode": false` on every ordinary turn is their
        # own `fastMode` decided for them by a flow that was never asking about it. What the
        # CLI does with the key unsaid is its own business -- a 2.1.272 in print mode reports
        # `fast_mode_disabled_reason: sdk_opt_in_required` and runs at the ordinary tier --
        # and that is the answer to leave standing.
        self._hurrying = self._agent.config.service_tier == "fast"
        if self._hurrying:
            settings["fastMode"] = True
        config = self._agent.config
        if config.memory and config.memory_dir is not None:
            config.memory_dir.mkdir(parents=True, exist_ok=True)
            settings["autoMemoryDirectory"] = str(config.memory_dir)
        # Read once and kept, so that what the process is recorded as having been told is what
        # this line actually tells it: a hook hung by a sibling session between two reads
        # would otherwise be written down as a table the process never got.
        self._gating = self._hooking()
        if self._gating:
            # Refused before the table or the stream is chosen: a turn run in a mirror holds
            # neither.
            Gate.tabled(self._agent.anchor)
        # Seconds, which is the unit Claude Code reads this number in. Nothing at all for a
        # gate that could not be served, which is a turn whose `PreToolUse` is read off the
        # stream again rather than one pointed at a socket nothing is listening on.
        # Where the managed settings drop a table from the command line, the moment is served
        # as a hook the SDK registers over the stream instead, which they leave running
        # (:meth:`_restarted`).
        self._serving = self._gating and any(
            key in self._forbidding for key in _UNHOOKED
        )
        if (
            self._gating
            and not self._serving
            and (table := self._agent.hooks.gate().table(WAITING))
        ):
            # Only where Claude runs here: the flag below answers over the settings of the
            # account Claude runs as, and those of one on another machine go unread.
            if self._agent.anchor is not None:
                raise Unserved(_ANCHORED)
            # Read off the account's own file, the one its virtual home is given a copy of,
            # before anything starts.
            theirs = self._home() / "settings.json"
            if POLICED["disableAllHooks"](said(theirs).get("disableAllHooks")):
                raise Unserved(
                    f"Claude Code hooks are disabled by disableAllHooks in {theirs}. This "
                    "flow requires a PreToolUse gate. Humanize will not re-enable your hooks "
                    "automatically. Review that setting before retrying, or use a flow that "
                    "does not require this gate."
                )
            # A call the table's command gives no answer to -- it fails, or Claude stops
            # waiting for it -- refused by a Claude that honours the setting. Said on each
            # command, where a settings table takes it; the table itself is shared with other
            # CLIs, which are told nothing of it.
            for entries in table.values():
                for entry in entries:
                    for command in entry["hooks"]:
                        command["onFailure"] = "block"
            settings["hooks"] = table
            # With the table and only with it: the table in force for the whole of the run.
            settings["disableAllHooks"] = False
        return settings

    def _write(self, text: str, ticket: str = "") -> str:
        """Renders one thing to say as the user message Claude reads it as.

        A word put into a turn carries a `uuid`, which is what Claude names it by in the
        `command_lifecycle` lines it answers with -- so a turn told three things says which
        of them it has taken in, one at a time. Without one it says nothing at all, and a
        word put in would only ever be as good as the write that sent it.

        Args:
          text: What to say.
          ticket: The uuid to name it by, or "" for a turn's own prompt: the turn beginning
            is what says that one landed.

        Returns:
          The line, newline included.
        """
        said: dict[str, Any] = {
            "type": "user",
            "message": {
                "role": "user",
                "content": [{"type": "text", "text": text}],
            },
        }
        if ticket:
            said["uuid"] = ticket
        else:
            # A turn's own prompt, which is an answer owed from here: named too, so that its
            # answer is told apart from that of a turn Claude starts by itself.
            self._ticket = said["uuid"] = str(uuid.uuid4())
            self._answering = True
            if self._picking_up and self._begun(text):
                # In a failed try's conversation, which holds the ask and what the model did
                # about it: asked again, a step it took would be taken twice. A new turn that
                # says the same words asks for those steps once more, and is asked as it is.
                said["message"]["content"][0]["text"] = _PICKING_UP
            else:
                self._before = self._holds() if self._picking_up else frozenset[str]()
            self._picking_up, self._prompted, self._anew = False, text, False
            if self._switch != "1":
                self._background = Background(self._detached)
        return json.dumps(said) + "\n"

    def _begun(self, text: str) -> bool:
        """Whether the conversation gone on in holds this very ask and an answer to it.

        Claude writes both down a moment after they happen: a process ended in that moment
        leaves neither, and told to go on, the next would go on with the turn before.
        """
        if self._anew or text != self._prompted or self._resumed is None:
            return False
        written = self._written(self._resumed)
        return written is not None and records.answered(written, self._before)

    def _holds(self) -> frozenset[str]:
        """The lines of the conversation gone on in, by uuid."""
        written = None if self._resumed is None else self._written(self._resumed)
        if written is None:
            return frozenset()
        try:
            return frozenset(str(one.get("uuid")) for one in records.lines(written))
        except OSError:
            return frozenset()

    def _salvaged(self) -> None:
        """Counts what a process that failed saved it had spent beyond what was heard.

        Claude writes a conversation's totals down as its process ends, and a process whose
        output was lost on the way -- a connection or a pipe gone -- may have spent more than
        it said. Counted in the turn it was spent in, once: the next process goes on from
        those totals (:meth:`_restarted`), and counting them there would charge them to
        whichever turn starts it. The conversation is the session's own once it is open;
        before that, the one this ask's try was told to open or go on in, or a fork's once
        Claude has named it (:attr:`_tried_in`).

        Not a `result`, though: the process may live on -- a prompt Claude took into a turn of
        its own is tried again in it -- with totals newer than the ones written down. So the
        count never goes back (:meth:`_rises`), and nothing beyond it is nothing to charge, or
        to hold a budget against. What it holds beyond what was counted is charged as a
        result's totals are (:meth:`_tells_totals`); where it cannot be read, what was spent
        beyond what was heard is not known.
        """
        tried = self._tried_in
        named = self._id or (
            tried[1] if tried is not None and tried[0] == self._nth_ask else None
        )
        if named is None:
            return  # no conversation was ever named, so no request was made
        written = self._written(named)
        restored = None if written is None else records.restored(written)
        if restored is None:
            # What it spent beyond what was heard is not known.
            self._attempting().inexact()
            return
        self._tells_totals(self._rises(restored, stale=True), stale=True)

    def _restarted(self) -> None:
        """Forgets what the last process had spent, unless the new one goes on counting it.

        Claude 2.1.345 restores what a conversation had cost as it resumes it -- the last
        `cost-state` it wrote down (:func:`~.claude_records.restored`) -- and states its
        totals from there: a process resuming or forking a conversation starts where those
        stood, whatever was
        charged before, or the whole of the conversation so far would be counted a second
        time. One that opens a conversation starts from nothing, a reset known. Where what it
        restores cannot be read, where it starts from is not known, and neither is what its
        totals then add (:meth:`~hmz.coganchor.agents.metering.Attempt.inexact`).
        """
        # A process started again behind a command built for the one before it -- that one
        # ended as the try was being made -- was not classified for itself: it goes on under
        # the same classification, which its own `system/init` has yet to confirm.
        if not self._fresh and self._held is not None:
            self._held = self._held.anew()
        self._fresh = False
        carried: dict[str, Counter[str]] = {}
        if self._resumed is not None:
            written = self._written(self._resumed)
            restored = None if written is None else records.restored(written)
            if restored is not None:
                # Exactly what Claude restores: a fork its parent's, a process killed before
                # it could say what it had spent nothing of that.
                carried = restored
            else:
                # Not readable here -- a process on another machine, say, or a file that will
                # not be read. The last `result`'s totals are the likeliest start, but not a
                # known one.
                self._attempting().inexact()
                if self._resumed == self._id:
                    carried = {
                        model: Counter(total) for model, total in self._counted.items()
                    }
        self._counted = {}
        for model, total in carried.items():
            self._counted.setdefault(self._canonical(model), Counter()).update(total)
        self._reported, self._seen = {}, {}
        self._served_by, self._served_at = {}, {}
        self._opened, self._closed, self._done = set(), set(), set()
        self._pending = set()
        self._messages.clear()
        self._picking_up = (
            self._resuming is not None and self._resumed == self._resuming
        )
        # And whatever was under the turn the last process was taking: it went with it.
        self._fleet = {}
        self._detached.clear()
        self._reaching, self._announced, self._worded = {}, set(), []
        self._answering = False
        self._ticket, self._lifecycle, self._ours, self._merged = "", False, None, False
        self._at = self.effort
        self._modeled = self._agent.config.model
        self._aliasing = self._aliases_told
        # The models its requests are asked of, where its choices of model were pointed: the
        # one it runs on and every one a choice points at (:meth:`_asked`).
        self._asked_of = (
            frozenset(
                records.bare(one)
                for one in (
                    self._runs_on(self._surroundings()),
                    *(
                        model
                        for name, model in self._aliasing.items()
                        if name != "CLAUDE_CODE_SUBAGENT_MODEL_FORCE"
                    ),
                )
                if one
            )
            if self._aliasing
            else frozenset[str]()
        )
        self._offering = self._telling
        self._gated = self._gating
        self._built = self._configured()
        self._served = self._serving
        self._hurried = self._hurrying
        if self._served:
            # Before the turn's prompt: Claude reads its stdin in order, so the hook is
            # registered by the time the model can reach for a tool. Told to block on
            # failure, so that a Claude that honours the setting refuses a call whose
            # callback fails or goes unanswered past its timeout.
            self._send(
                json.dumps(
                    {
                        "type": "control_request",
                        "request_id": f"hmz-{uuid.uuid4()}",
                        "request": {
                            "subtype": "initialize",
                            "hooks": {
                                Moment.PRE_TOOL_USE.value: [
                                    {
                                        "matcher": None,
                                        "hookCallbackIds": [GATE],
                                        "timeout": WAITING,
                                        "onFailure": "block",
                                    }
                                ]
                            },
                        },
                    }
                )
                + "\n"
            )

    def _stale(self) -> bool:
        """Whether the process up was started for something this turn is no longer.

        `--effort` is an argument of the process, so a flow that moves it mid-session is
        answered by ending this one and resuming the conversation in a process started at the
        new one -- exactly as asking for a shape is. So is `--mcp-config`: Claude reads what
        an MCP server has when it starts it and holds that list for the life of the process,
        so a flow that changes which callbacks it offers between two turns is answered the
        same way. What is compared is the list the process was actually told, not whether it
        was told anything: a tool swapped for another is one the model has never heard of and
        one it can still reach for and be told is not there.

        And so is the hook table: `--settings` is read when Claude starts, so a hook hung
        after it started is one the CLI would never stop to ask about, and one taken down is a
        relay still being spawned before every tool for nobody. The first turn after either
        runs in a process told which it is. So is fast mode, which the same settings ask for:
        a service tier moved by `reconfigure` is the tier the next turn's process is asked.

        And so are the settings of the config that only a command line carries -- the native
        allow rules, the web tools withheld for a flow's `web_search` or its fence, and
        whether the reach is said as it happens. `reconfigure` is the
        one thing that changes a frozen config, and what it says is that every turn from then
        on runs at the new one; a process built under the old one would go on running at it
        until something else happened to end it. The model is one of those: an agent set up
        on another one runs on it from its next turn, unless the process was already moved
        to it over the control protocol (:meth:`_remodel`) -- and then only while the
        families Claude names models by stay where they were (:meth:`_aliased`), since those
        are read once, from its environment, as it starts.
        """
        if self._proc is not None and self._switch != self._background_switch():
            return True
        if self._held is not None and self._held.pinned != self.strictly_capped:
            return True  # its command line holds its billing under a strict cap, or does not
        if self._at is not None and self._at != self.effort:
            return True
        if self._modeled is not None and self._modeled != self._agent.config.model:
            return True
        if self._aliasing is not None and self._aliasing != self._aliased():
            return True
        if self._gated is not None and self._gated != self._hooking():
            return True
        if self._built is not None and self._built != self._configured():
            return True
        if self._built is not None and self._hurried != (
            self._agent.config.service_tier == "fast"
        ):
            return True  # asked for fast mode, or not, as it started: `--settings` is read then
        return (
            self._offering is not None and self._offering != self._agent.toolbox.names()
        )

    def _mode(self) -> str:
        """The permission mode a Claude started now is told, or "" for none.

        None for an agent with no fence. A fenced one runs at :data:`BYPASS`, whatever its
        fence writes, except :data:`ASKING` while the config asks for every request to be put
        to Humanize, and :data:`DECLINED` where this machine's managed settings forbid
        `bypassPermissions` or the account was already found to.

        Returns:
          The mode, in Claude's own spelling.
        """
        if self._grant() is None:
            return ""
        if self._asks():
            return ASKING
        if BYPASS_OFF in self._forbidding or (
            isinstance(self._agent, ClaudeCodeAgent) and self._agent.declines()
        ):
            return DECLINED
        return BYPASS

    def _refused(self, why: str = "") -> str:
        """Remembers that `bypassPermissions` is refused this agent where it runs.

        Args:
          why: The managed setting that refuses it, and where, where one was read.

        Returns:
          What to say about it, the first time for the agent and account, and "" after.
        """
        if not isinstance(self._agent, ClaudeCodeAgent) or not self._agent.declined():
            return ""
        return (
            "claude: this account will not run an agent at bypassPermissions"
            + (f" ({why})" if why else "")
            + f", so it runs at {DECLINED}, where what it asks for is granted"
        )

    def natives(self) -> list[NativeCommand]:
        """What a chat may type to this conversation as at Claude Code's own prompt.

        Every command and skill its `system/init` lists, passed as typed: print mode expands a
        `/name` at the start of a user message as the interactive prompt does, and so it does
        an `@path`, reading the file into the turn itself. Less the names hmz keeps for its
        frontends and the commands only the interactive interface serves, which are listed as
        refused instead; and `/model` and `/effort`, which are called, so that the agent the
        chat records is the one the conversation runs as. `!` is the chat's own to emulate.

        Until a conversation has said its `system/init` -- before its first turn -- which
        commands it has is not known, and none is listed as passed: a chat then passes a `/`
        line naming no entry as text, which print mode expands as it
        would have anyway, rather than refusing a `/compact` it merely has not heard of yet. What is
        called and what is refused does not hang on what a conversation says, and is listed
        from the start: a `/model` typed as a chat's first line is called, not said.

        Returns:
          The catalog of `claude`.
        """
        fixed = [
            NativeCommand(
                "!",
                "",
                "run a shell command; its output goes into the next turn",
                "emulate",
            ),
            NativeCommand("@", "", "a file, read into the message", "pass"),
        ]
        kept = {*_RESERVED, *_INTERACTIVE, *_CALLED}
        listed = [
            NativeCommand(
                "/",
                name,
                "a skill" if name in self._skilled else "a Claude Code command",
                "pass",
            )
            for name in self._commands
            # A name opening on `_` is one Claude keeps for itself, not one it offers.
            if name not in kept and not name.startswith("_")
        ]
        return [
            *listed,
            *(NativeCommand("/", name, said, "call") for name, said in _CALLED.items()),
            *(
                NativeCommand("/", name, _INTERACTIVE_ABOUT, "refuse")
                for name in _INTERACTIVE
            ),
            *fixed,
        ]

    def _calls(self, prompt: str) -> str | None:
        """Serves a native `/model` or `/effort`, without the model being asked anything.

        Args:
          prompt: The turn's prompt.

        Returns:
          What to answer the turn with, or None where it is no such line, or not a native
          turn: a flow's prompt is text, whatever it starts with.
        """
        if (
            not self.native_turn
            or (called := _CALLING.fullmatch(prompt.strip())) is None
        ):
            return None
        named, given = called.group(1), called.group(2) or ""
        return self._remodel(given) if named == "model" else self._rethink(given)

    def _remodel(self, model: str) -> str:
        """Moves the conversation to another model, as Claude Code's own `/model` does.

        The agent is set up as running on it, so that the chat records the agent the
        conversation is and the next process this session starts -- a restart, an anchored
        turn -- is started on it. Where a process is up on the agent's account, it is moved
        too, over the control protocol's `set_model`, which it answers at once and which
        checks the name against what the account offers: a model it does not know is refused
        here, and the agent is put back. That holds for a process the next turn starts again
        anyway, its families to be pointed anew (:meth:`_aliased`), so that a second `/model`
        is checked as the first was. Where none is up, the next turn's `--model` says it, and a name
        Claude does not know is said then (:meth:`_running`).

        Args:
          model: The model, as Claude Code takes it: an alias or an id; "" to be told which.

        Returns:
          What to answer the turn with, a refusal included.
        """
        was = self._agent.config
        if not model:
            return f"Model: {was.model}"
        # Asked of the agent as it was, before it is anything else: a process up on its
        # account checks the name, whether or not the next turn goes on speaking to it.
        warm = self._up()
        try:
            self._agent.reconfigure(replace(was, model=model))
        except ValueError as refused:
            return str(refused)
        if not warm:
            # Cold: the next turn starts at the new model, and what it stands for there is
            # said when it does.
            return f"Set model to {model}"
        try:
            answered = self._control({"subtype": "set_model", "model": model})
        except BaseException:
            self._agent.reconfigure(was)
            raise
        if answered.get("subtype") != "success":
            self._agent.reconfigure(was)
            return str(answered.get("error") or f"Claude Code would not run {model!r}")
        self._modeled = model
        if self._stale():
            # The next turn starts another process anyway -- one whose families are pointed
            # for this model (:meth:`_aliased`) -- and what this one makes of the name is not
            # what that one will: it is said when that one starts.
            return f"Set model to {model}"
        said: dict[str, Any] = answered.get("response") or {}
        running = str(said.get("model") or "")
        return f"Set model to {model}" + (
            f" ({running})" if running and running != model else ""
        )

    def _rethink(self, effort: str) -> str:
        """Moves the conversation to another effort, as Claude Code's own `/effort` does.

        Claude has no control request for it, and `--effort` is read when it starts, so the
        agent is set up at the new rung and the next turn resumes the conversation in a
        process started at it (:meth:`_stale`). A rung the agent or this conversation was
        told by a flow goes: what the person said last is what it thinks at.

        Args:
          effort: The rung, in Claude's own words, or `auto` for none; "" to be told which.

        Returns:
          What to answer the turn with, a rung Claude has no word for included.
        """
        if not effort:
            return f"Effort: {self.effort or 'auto'}"
        try:
            self._agent.reconfigure(replace(self._agent.config, effort=effort))
        except ValueError as refused:
            return str(refused)
        self._agent.effort = self.effort = ""
        return f"Set effort to {effort}"

    def _up(self) -> bool:
        """Whether a process is up on this agent's account and home, the next turn's or not.

        Returns:
          False where none is, for an anchored session, whose process ends with each turn,
          and where the one up was started under another account or in another home.
        """
        proc = self._proc
        return (
            proc is not None
            and proc.poll() is None
            and self._agent.anchor is None
            and not self.elsewhere()
            and not self._relodged()
        )

    def _control(self, request: dict[str, Any]) -> dict[str, Any]:
        """Asks the process up something over the control protocol, and waits for its answer.

        Between turns, where nobody else is reading what it says: anything else it says while
        the answer is awaited -- the end of a turn of its own -- is read as a turn would read
        it, so that what that cost is still this session's.

        Args:
          request: The request, `subtype` and all.

        Returns:
          Claude's `response`: `subtype` `success` or `error`, and what it said with it.

        Raises:
          Failed: If Claude exits rather than answering.
        """
        proc = self._proc
        assert proc is not None  # noqa: S101
        assert proc.stdout is not None  # noqa: S101
        # What it says besides its answer -- the end of a turn of its own -- is charged to this
        # try under how the process is billed, read again before and after: told what an init
        # confirmed, and not known where it moved, the process then ended.
        moved = self._held_around()
        try:
            named = f"hmz-{uuid.uuid4()}"
            self._send(
                json.dumps(
                    {"type": "control_request", "request_id": named, "request": request}
                )
                + "\n"
            )
            with Watchdog(self, riding=lambda: self._proc) as watch:
                for line in proc.stdout:
                    watch.saw()
                    answered = _answer_to(line, named)
                    if answered is not None:
                        return answered
                    for _ in self._read(line):
                        pass  # nothing of a turn of ours: there is none
            status = proc.wait()
            if self._draining is not None:
                self._draining.join(timeout=DRAIN_SECONDS)
            complained = "".join(self._complaints)
            self._shut()
            raise Failed(status or 1, ["claude"], "", complained)
        finally:
            # However the ask ended: billing that moved, before it or since, leaves what was
            # drained not known and the process ended, even where the second read matches.
            if self._held_around(after=True) or moved:
                self._attempting().inexact()
                self._shut()
                self._held = None

    def close(self) -> None:
        """Do not retry the prompt when closing the session breaks a held read."""
        if (
            self._background is not None
            and self._background.timer is not None
            and not self._cutting()
            and not self._agent.stopped
        ):
            self.interrupt(why="the session was closed")
        super().close()

    def _attempt(self, prompt: str, schema: type[BaseModel] | None) -> Iterator[Event]:
        """Tie the hold to this stream, including all exits through cuts and failures."""
        try:
            yield from super()._stream(prompt, schema=schema)
        except (subprocess.CalledProcessError, OSError, ValueError) as error:
            work = self._background
            if not (work and work.timer) or self._wedged:
                raise
            if not self._cut:
                # Retrying the original prompt after Claude has already answered
                # could repeat its side effects and launch the same tasks twice.
                if isinstance(error, Failed) and not isinstance(error, Unrecoverable):
                    raise Unrecoverable(
                        error.returncode,
                        error.cmd,
                        error.output,
                        error.stderr,
                        fault=error.fault,
                        fix=error.fix,
                    ) from error
                raise
            # The reader normally reconstructs a cut answer from streamed text.
            # It cannot see the replies Claude has already charged to this turn.
            models = {model: Counter(spent) for model, spent in work.models.items()}
            heard: dict[str, Counter[str]] = {}
            for (request, model), counted in self._reported.items():
                if request not in self._pending:
                    heard.setdefault(model, Counter()).update(counted)
            for model, fed in heard.items():
                if model:
                    models.setdefault(model, Counter()).update(fed)
            yield Event(
                kind="result",
                text="\n".join(self._sofar).strip(),
                tokens=work.tokens
                + Counter(
                    {
                        model: int(records.usage(fed).total)
                        for model, fed in heard.items()
                    }
                ),
                spent=work.usage + records.usage(sum(heard.values(), Counter[str]())),
                models={model: records.usage(spent) for model, spent in models.items()},
            )
        finally:
            if work := self._background:
                with work.guard:
                    self._background = None
                    if work.timer is not None:
                        work.timer.cancel()
                    if work.cleanup is not None:
                        work.cleanup.cancel()
                work.quiet.close()
                waited = work.cleanup is not None and work.timer is not None
                if waited and work.timer is not None:
                    # No late stop requests on a reused stream, and before the shut below,
                    # which takes the lock a held-up stop request is written under.
                    self._joined(work.timer)
                if work.outstanding:
                    # A ceiling, failure or abandoned stream must not let this
                    # process answer a different turn with its late notifications.
                    self._shut()
                if waited and work.unfinished and not self._cutting():
                    # EOF during cleanup is a failed wait, even before the grace runs out.
                    raise Unrecoverable(
                        1,
                        ["claude"],
                        "",
                        work.timeout(claude_reading.BACKGROUND_WAIT),
                    )

    def _joined(self, timer: threading.Timer) -> None:
        """Waits for the wait timer's thread, which may be writing stop requests to the process.

        A write held up on a process that does not read is what the cleanup window's lapse
        breaks, and the window is cancelled with the attempt: so the wait is for as long as the
        window, and then the process is cut, which ends the write, and waited for again.
        """
        timer.join(claude_reading.BACKGROUND_CLEANUP)
        if timer.is_alive():
            self._cuts()
            timer.join()

    def _stream(
        self, prompt: str, *, schema: type[BaseModel] | None = None
    ) -> Iterator[Event]:
        """Takes one turn, again at :data:`DECLINED` where Claude refused `bypassPermissions`.

        Claude will not start at `bypassPermissions` as root outside a sandbox it was told of
        (`IS_SANDBOX=1`): it says so on stderr and exits before it has read the turn -- and
        root is a container's usual user, where the CLI runs in one. That is the mode
        disallowed as surely as an account's managed settings disallow it, so the turn is
        taken again at :data:`DECLINED`, as every later one of the agent is on that account.

        Args:
          prompt: The input prompt for this turn.
          schema: The shape to answer in, or None to take what the agent says.

        Yields:
          What the agent said, in the order it said it.

        Raises:
          Failed: If the turn failed for anything else, or after it had begun.
        """
        if (called := self._calls(prompt)) is not None:
            # A person's `/model` or `/effort`, which Claude's own prompt answers without
            # asking the model anything: the turn is the confirmation, and costs nothing.
            yield Event(kind="result", text=called)
            return
        began = False
        try:
            for event in self._launched(prompt, schema):
                began = True
                yield event
        except Unrecoverable:
            raise
        except Failed as failed:
            if self._draining is not None:
                self._draining.join(timeout=DRAIN_SECONDS)
            said = f"{failed.stderr or ''}{''.join(self._complaints)}"
            if began or self._launching != BYPASS or _ROOT not in said:
                raise
            self._shut()
            if refused := self._refused():
                yield Event(kind="notice", text=refused)
            if not isinstance(self._agent, ClaudeCodeAgent):
                raise
            yield from self._launched(prompt, schema)

    def _launched(self, prompt: str, schema: type[BaseModel] | None) -> Iterator[Event]:
        """One process taking the turn, what it saved counted if it fails, and its billing read.

        A try refused before anything of it was sent spent nothing and saved nothing. Every
        other try, however it ends, has its process's billing read again as it does
        (:meth:`_settles`).
        """
        refused = False
        try:
            yield from self._attempt(prompt, schema)
        except Refused:
            refused = True
            raise
        except Failed:
            self._salvaged()
            raise
        finally:
            if not refused:
                self._settles()

    def _carry(self, cwd: str) -> None:
        """Copies this conversation to where a Claude run in another directory looks for it.

        Claude keeps a conversation as `projects/<the directory, spelled as a name>/<id>.jsonl`
        under its home, and `--resume <id> --fork-session` reads it from under the directory
        it is run in -- which, for an agent whose turns land on another machine and whose
        Claude runs here, is this machine's mirror of the directory the fork works in. So a
        fork opened elsewhere is given a copy there to be cut from; the copy is this
        conversation as it stands, which is what the fork carries on from. Each is written
        whole before it is moved into place, so that a fork reading one as another writes it
        finds it whole; and as the agent's fence lets it read and write, through no link
        (:meth:`~hmz.harnessdrivers.engine.SessionBase._brought`), where it keeps its
        conversations being a directory it writes.

        A conversation recalled from a copy of where it was kept stands as that copy has it:
        its own transcript there -- the longest, where it has more than one, another being one
        an earlier fork left in a directory of its own, as the conversation stood then -- as
        brought in, and not a transcript this agent kept in `cwd` before.

        Args:
          cwd: The directory the fork is to work in.

        Raises:
          NotImplementedError: For an agent whose Claude runs on another machine -- that
            machine's own, or one under a harness put elsewhere -- which keeps its
            conversations there rather than here.
          RuntimeError: If this conversation cannot be found where Claude keeps it.
          ValueError: If `cwd` is outside the workspace the agent's turns land in.
        """
        import filecmp
        import glob

        from hmz.harnessdrivers.engine import runs_elsewhere as elsewhere

        anchor = self._agent.anchor
        if anchor is not None and (anchor.native or elsewhere(anchor)):
            raise NotImplementedError(
                "claude cannot carry a conversation into another directory on another machine"
            )

        # Where this agent's sessions are, which is its run's directory for them rather than
        # Claude's home wherever a turn keeps them there.
        kept = self._agent.kept()
        assert kept is not None  # noqa: S101 -- Claude's home is always known
        projects = kept / "projects"
        name = f"{self.id}.jsonl"
        literal = glob.escape(name)
        found: Path | None
        # Of its transcripts, only one a regular file reached through no link, as what carrying
        # a kept conversation on brings in is (`_naming`).
        if (recalled := self._recalled_from) is not None:
            transcripts = [
                one
                for one in recalled.glob(f"projects/*/{literal}")
                if one.is_file(follow_symlinks=False)
            ]
            longest = max(
                transcripts, key=lambda one: one.lstat().st_size, default=None
            )
            found = None if longest is None else projects / longest.parent.name / name
        else:
            found = self._written(self.id)
            if found is not None and not found.is_file(follow_symlinks=False):
                found = next(
                    (
                        one
                        for one in projects.glob(f"*/{literal}")
                        if one.is_file(follow_symlinks=False)
                    ),
                    None,
                )
        if found is None or not found.is_file(follow_symlinks=False):
            raise RuntimeError(f"claude: no conversation {self.id} under {projects}")
        copies = [
            (found, copy)
            for spelled in self._spelled(cwd)
            if (copy := projects / _project(spelled) / name) != found
            and not (
                copy.is_file(follow_symlinks=False)
                and filecmp.cmp(found, copy, shallow=False)
            )
        ]
        self._brought(copies, replace=True)

    def _tells_answer(self, end: Event) -> None:
        """Says nothing: each answer was told the attempt as it settled (:meth:`_settle`)."""

    def _pursue(self, objective: str) -> str:
        """Runs the turn as Claude Code's own ``/goal``, which print mode expands like any other.

        Claude keeps the session going itself, by refusing to stop while the objective is
        unmet, so the turn is over only once it has been reached or given up on.
        """
        return self._goal_turn(f"/goal {objective}")


class ClaudeCodeAgent(AgentBase):
    """Claude Code, driven over its streaming JSON protocol so a turn can be talked to."""

    service_tiers = ("default", "fast")

    #: Every moment a turn passes through, and three more: Claude asks before it uses a tool,
    #: over the same stream the turn is read from, and waits for the answer -- so this is the
    #: one backend here where a hook can say no to something and have the agent hear it -- and
    #: it says on the same stream when it starts an agent of its own and when that one is done.
    moments: ClassVar[frozenset[Moment]] = (
        EVERYWHERE | SUBAGENTS | {Moment.PERMISSION_REQUEST}
    )

    #: Claude keeps itself going toward an objective, which is what `pursue` reaches for.
    pursues: ClassVar[bool] = True

    #: What it counts, read off the same table its driver reads a usage with, so that
    #: what a run is told this backend reports is what its driver actually parses.
    counts: ClassVar[frozenset[str]] = frozenset(records.KINDS)

    def __init__(self, config: AgentConfig, *, name: str | None = None) -> None:
        """Initializes an agent that has found out nothing about its accounts yet.

        Args:
          config: The model and effort every session of this agent runs at.
          name: What to call this agent, defaulting to one nothing else answers to.
        """
        super().__init__(config, name=name)
        #: The accounts found to forbid `bypassPermissions`, by name: one refusal is the whole
        #: cost of finding out, rather than one per process started.
        self._declining: set[str] = set()
        self._versions: set[str] = set()
        self._probing = threading.Lock()
        self._noting = threading.Lock()

    @property
    def attributes(self) -> bool:
        """True: every model Claude ran is reported with what it spent.

        Each message names the model that wrote it as it lands, and the totals each turn ends
        on (`modelUsage`) name every model the process ran -- its subagents' and its own side
        requests' included -- with what each of them spent, which is what each is charged
        at. A result without those totals would say nothing of the side requests no message
        shows; Claude Code's results carry them.
        """
        return True

    def check_background(self, probe: Callable[[], None]) -> None:
        """Check only the first opted-in launch on each account of this agent."""
        account = self.node().name
        with self._probing:
            if account not in self._versions:
                probe()
                self._versions.add(account)

    def declines(self) -> bool:
        """Whether the account this agent is on now is known to forbid `bypassPermissions`."""
        with self._noting:
            return self.node().name in self._declining

    def declined(self) -> bool:
        """Notes that the account this agent is on now forbids `bypassPermissions`.

        Returns:
          Whether this is the first anybody has heard of it, and so something to say.
        """
        account = self.node().name
        with self._noting:
            if account in self._declining:
                return False
            self._declining.add(account)
            return True

    def natively(self, fence: Fence) -> Fence:
        """None of it: Claude is fenced from outside, on every machine.

        Claude Code has a sandbox of its own -- `sandbox` in its settings, with paths to read
        and write and domains to reach, and `failIfUnavailable` to refuse to start without it
        -- and it does not hold what a fence has to. It is put around the commands the Bash
        tool runs and nothing else: Claude's own process, the MCP servers it starts, and the
        hooks and status line a user's settings name all run outside it, reaching every path
        and host the user can. Its file tools are held by permission rules instead, which are
        a check in the process a tool runs in and not a wall. A fence is the CLI and
        everything it starts, so the sandbox enforces no part of one.

        Nor can it be turned on beneath the fence from outside for good measure. On Linux it
        is bubblewrap, which builds its view of the filesystem by mounting, and a process
        Landlock holds may not mount. Nor can it start at all on a host that gives no
        unprivileged process a user namespace, or that lacks the `socat` it relays the
        network through -- which a 2.1.284 told `failIfUnavailable` answers by not starting.

        What Claude is told is the web tools taken away where the fence cuts the network (see
        :data:`_WEB_TOOLS`), which the wall cannot do for it, and its file-writing tools where
        the fence writes nothing (see :data:`_WRITING_TOOLS`), so that it does not reach for
        what the wall would refuse.

        Args:
          fence: The fence this agent is held to.

        Returns:
          `fence`, unchanged.
        """
        return fence

    def new(self, cwd: str | os.PathLike[str] | None = None) -> ClaudeCodeSession:
        """Opens a new Claude Code session, in the directory it is given or in this one."""
        return ClaudeCodeSession(self, cwd)
