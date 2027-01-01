"""pi: one ``pi --mode rpc`` held open, spoken to in JSON a line at a time.

``pi -p`` runs a turn and stops, which leaves nowhere to put a later word and no way to move
the thinking level once a session is going. ``pi --mode rpc`` is the same binary headless: the
session stands, turns are commands written to its stdin, and what it says comes back as the
same events its print mode writes. Steering a running turn, changing the effort mid-session
and asking what the session has spent are all commands there, and none of them is a flag.

The same commands are what a person's own input at pi's prompt is served by in a chat
(:class:`~hmz.harnessdrivers.engine.NativeCommand`), and only those: what the RPC mode takes
is what a chat here can do, and pi's own interactive interface -- its settings, its login,
its hotkeys -- is not on the pipe at all. Read off pi's RPC reference (`docs/rpc-commands.md` in
`@earendil-works/pi-coding-agent`):

- `/<name>` for every command `get_commands` lists -- an extension's command, a prompt
  template, a skill as `/skill:<name>` -- is passed: the `prompt` command expands it as the
  prompt does. pi's own built-in commands are not listed, because a `prompt` would not run
  them.
- `!<command>` is pi's `bash` command, whose output pi carries into the next prompt as it
  does at its own prompt, and `!!<command>` the same with `excludeFromContext`, which runs it
  without the model ever being shown it.
- `/compact [instructions]` is pi's `compact` command.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shutil
import subprocess
import threading
import uuid
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, cast

from hmz.harnessdrivers._shared.clouds import place
from hmz.harnessdrivers._shared.host import places
from hmz.harnessdrivers._shared.placed import (
    hosts_needed,
    is_online,
    ported,
    starts_in,
    users_own,
    users_said,
    writes,
)
from hmz.harnessdrivers.engine import (
    AgentBase,
    AgentConfig,
    Edits,
    Event,
    Failed,
    NativeCommand,
    Question,
    StreamSessionBase,
    Usage,
    Watchdog,
    arriving,
    ended,  # pyright: ignore[reportPrivateUsage] -- exported by the driver engine
    loaded,
    popen,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping

    from pydantic import BaseModel

    from hmz.harnessdrivers.engine import SessionBase

#: What each kind of thing pi says a turn did reads as. A message is a list of parts and pi
#: says each of them three times -- as it starts, once per fragment, and once with the whole
#: of it -- and for words the end is the only one worth reading: a row per fragment is one
#: paragraph broken into fifty answers of a word each. Tool calls are not in here: all three
#: of theirs are read, in :meth:`PiSession._reaches`, because for those the end is too late.
_PARTS = {"text_end": "text", "thinking_end": "reasoning"}

#: The three pi says a tool call under, and all three are read. A call's end is the moment its
#: arguments have all arrived, and its arguments are what it was called with -- so for a
#: `write` that end is the whole of the file, and a row held for it is a minute in which the
#: agent has reached for something and the turn has said nothing at all. pi hands over the
#: fragments as they came, so the row goes out at the first one there is anything to say it
#: about.
_REACHING = ("toolcall_start", "toolcall_delta", "toolcall_end")

#: How much of a tool call fits on a row of a transcript.
_ROOM = 120

#: How much of a call's arguments is worth holding on to while they are still arriving, which
#: is exactly as much of them as :func:`hmz.coganchor.agents.hooks.arriving` ever reads. Anything
#: past it cannot change what a row says, and a `write` is five megabytes of it. Written here
#: rather than imported, that being a private of another module's;
#: `hmz/tests/unit/agents/test_reaching.py` is what holds the two to each other.
_SCANNED = 4096

#: The ways an extension may stop a turn to ask the person at the prompt something. The rest
#: of what one may put on the screen -- a notice, a status, a widget -- is told rather than
#: asked, and pi waits on none of it.
_ASKS = ("select", "confirm", "input", "editor")

#: What pi offers for a question that is a yes or a no, so that it reads as a question
#: wherever it is shown rather than as one with nothing to answer it with.
_YES_NO = ("yes", "no")

#: What each kind of token is called in the usage pi reports on every message. Reasoning is
#: counted inside the output rather than beside it, which is why it is not a kind of its own.
_KINDS = {
    "input": "input",
    "output": "output",
    "cache_read": "cacheRead",
    "cache_write": "cacheWrite",
}

#: Where node is told to keep what it compiled of pi, and so what a second pi reads back
#: instead of compiling again. A quarter of a pi start is that compiling -- the CLI is one
#: bundle of some twenty megabytes -- and a session here is a process of its own, so eight
#: sessions at once on four cores spend their first second compiling the same file eight
#: times. Node's own cache and none of ours: it keys every entry on the file it came from and
#: on the node reading it, so an upgrade of either compiles once more and writes the entry
#: again, and a directory it cannot write leaves the saving unmade and nothing else.
#:
#: The one thing on this command line that is Humanize's idea rather than pi's, and so the one
#: with a way out: `PiAgentConfig(compiled=False)` leaves the variable alone and a turn starts
#: exactly as a bare `pi` would. It stays on by default because the saving is real and the
#: cache is node's own -- but a flow timing a cold start, or one that must leave nothing on
#: this machine, is asking a fair question and gets an answer rather than a monkeypatch.
_COMPILED = "NODE_COMPILE_CACHE"

#: Where that cache goes, under Humanize's directory for this machine: it outlives one run of
#: one flow, which is the whole point of it, it is bytecode for this machine's node and nothing
#: another machine sharing the home could read, and it is not the CLI's own directory to put
#: anything in.
_CACHE = ("compiled", "pi")

#: The extension that registers a flow's own callbacks as tools of pi's, shipped beside this
#: module, and the variable it reads the bridge to them out of: pi takes an extension by path
#: on its command line, and takes it under `--no-extensions` too.
_TOOLS = Path(__file__).with_name("pi_tools.cjs")
#: The extension pi is handed for one process: `pi_tools.cjs`, told the bridge's argv.
_EXTENSION = """"use strict";
module.exports = (pi) => require({tools}).registers(pi, {argv});
"""

#: The tools of pi's own that write files, which are what an agent whose fence writes nothing
#: is not given. Its shell is kept -- `bash`, and `powershell`, the same tool on Windows -- since
#: what it would write the fence refuses, and an agent that may look at a repository and run
#: its tests is one that needs a shell to do it.
#:
#: Withheld rather than asked about because there is nothing in pi to ask with. Checked again
#: against 1.9.0, because `--approve`/`--no-approve` arrived recently and looks like the
#: beginning of a gate. It is not one, and it was made to say so rather than read: a turn run
#: under `--no-approve`, which is the stricter of the pair, ran `bash` to completion and was
#: never asked anything. pi's own security notes say why -- there is no sandbox, and project
#: trust is "only an input-loading guard" over settings, extensions, skills and prompts that
#: "does not restrict what the model can ask tools to do". So the grant is two agents: one
#: with these withheld and one with every tool, the fence holding where either writes. An
#: agent with no fence, one driven by hand, is told nothing and has every tool pi ships.
#: A denylist rather than the `--tools read,grep,find,ls,bash` allowlist pi documents for the
#: same job, because that one also switches off every extension tool and turns on three
#: built-ins pi ships disabled -- which is a different agent, not a stricter one.
_WRITING = ("edit", "write")

#: How long a turn being cut off is given to be aborted by pi itself before its process is
#: ended outright. pi answers `abort` once the run has stopped, having written the call it was
#: in the middle of into the session with a result saying it was aborted; a process ended
#: before then leaves that call with no result at all, and the next turn's model is shown
#: pi's own `No result provided` for it -- which some models read as the prompt before still
#: being theirs to answer, and answer that instead of their own.
_ABORTING = 5.0

#: What pi called its Azure provider before 1.0.3 named it `azure`.
_AZURE_BEFORE = "azure-openai-responses"

#: What every provider Humanize declares in pi's `models.json` is called, before its hash.
_DECLARED = "humanize-"

#: The file pi declares its providers in, under its home.
_MODELS = "models.json"

#: What the command asking a new process for its commands is sent under, so that its answer
#: is told from an answer to anything else.
_LISTING = "hmz-commands"

#: What the command a native turn is served by -- a `bash`, a `compact` -- is sent under. Its
#: answer is the whole of that turn: neither starts a run, so no `agent_settled` follows it.
_NATIVE = "hmz-native"

#: The native input pi's RPC mode serves with a command of its own whatever else the process
#: says it has. `!` and `!!` are typed after the one sigil, so `!!` is the `!` entry named `!`.
_CALLED = (
    NativeCommand(
        "!", "", "run a shell command; its output goes into the next prompt", "call"
    ),
    NativeCommand("!", "!", "run a shell command without telling the model", "call"),
)
_COMPACT = NativeCommand(
    "/", "compact", "compact the conversation, with optional instructions", "call"
)


def listed(commands: object) -> list[NativeCommand]:
    """The commands a pi lists, as the native entries a chat passes to it.

    Read off what `get_commands` answers with, and off what omp says in its
    `available_commands_update`: a list of objects, each with a `name` and a `description`,
    omp's adding `aliases` that run the same command. Each is passed, since a `prompt` is
    what runs it.

    Args:
      commands: The list, as read; anything that is not one says nothing.

    Returns:
      The entries, `/compact` left out: it is served by a command of its own.
    """
    entries: list[NativeCommand] = []
    for one in cast("list[Any]", commands) if isinstance(commands, list) else []:
        if not isinstance(one, dict):
            continue
        said = cast("dict[str, Any]", one)
        about = str(said.get("description") or said.get("source") or "")
        aliases = said.get("aliases")
        aliases = cast("list[Any]", aliases) if isinstance(aliases, list) else []
        entries.extend(
            NativeCommand("/", name, about, "pass")
            for name in (said.get("name"), *aliases)
            if isinstance(name, str) and name and name != _COMPACT.name
        )
    return entries


def spelled(model: str) -> str:
    """A model as the pi of today names it, for one named as an older pi did.

    1.0.3 renamed the Azure provider from `azure-openai-responses` to `azure`, its variables
    unchanged, and refuses the old name: an agent configured before then names its model the
    old way, and is the same model on the same resource.

    Args:
      model: The model, as `provider/id` or bare.

    Returns:
      The same model, under `azure/` where it was under the old name.
    """
    provider, sep, rest = model.partition("/")
    return f"azure/{rest}" if sep and provider == _AZURE_BEFORE else model


def _gateway(said: Mapping[str, str]) -> tuple[str, dict[str, Any]] | None:
    """The provider of pi's own a gateway account comes to, and what pi calls it.

    Read out of the variables the three gateway ways keep, which pi never reads itself: pi has
    no variable for where a vendor is, only providers declared in `models.json`, each with the
    protocol it speaks and a model to start from. The key is written as a reference to its
    variable rather than as itself, which pi resolves out of the environment a turn runs
    under, so the secret never lands in a file that is the user's own.

    The name is made of what is declared, so that two accounts on two gateways are two
    providers and one account's every turn is the one. Not the account's name: that is
    Humanize's, and nothing the way was answered with.

    Args:
      said: The variables the account sets.

    Returns:
      The provider's name and what declares it, or None for an account on no gateway.
    """
    url = said.get("PI_GATEWAY_URL", "").strip()
    if not url:
        return None
    model = said.get("PI_GATEWAY_MODEL", "").strip()
    declared: dict[str, Any] = {
        "baseUrl": url,
        "api": said.get("PI_GATEWAY_API", "").strip() or "openai-completions",
        "apiKey": "$PI_GATEWAY_KEY",
        "models": [{"id": model}] if model else [],
    }
    spelled = json.dumps(declared, sort_keys=True).encode()
    return f"{_DECLARED}{hashlib.sha256(spelled).hexdigest()[:12]}", declared


def _declare(given: Mapping[str, Any], reads: Callable[[], str | None]) -> str:
    """Adds one provider to what pi's `models.json` says, and nothing else.

    Everything the file already holds is kept: it is where whoever uses pi here declares their
    own endpoints, and what is added is one more provider beside them. What comes of it is a
    process's own (:meth:`PiSession._edits`), so the user's file is never written.

    Args:
      given: `named`, what the provider is called, and `declared`, what it is.
      reads: What reads the user's file, None for a user with none of their own.

    Returns:
      The file the process is to have.

    Raises:
      ValueError: If the file is there but is not JSON this can read -- pi takes comments in
        it, which this cannot keep -- or holds something other than providers by name.
        Refused rather than run against half of somebody's own configuration.
    """
    named, declared = given["named"], given["declared"]
    try:
        text = reads()
        said: object = {} if text is None else json.loads(text)
    except ValueError as unread:
        msg = (
            f"{_MODELS} is not JSON Humanize can read (pi takes comments, which Humanize "
            f"cannot keep), so the gateway {declared['baseUrl']} cannot be added to a copy "
            f"of it: add {json.dumps({named: declared})} under its providers by hand"
        )
        raise ValueError(msg) from unread
    held = cast("dict[str, Any]", said) if isinstance(said, dict) else None
    providers = held.setdefault("providers", {}) if held is not None else None
    if held is None or not isinstance(providers, dict):
        msg = f"{_MODELS} holds no providers by name to add the gateway to"
        raise ValueError(msg)
    cast("dict[str, Any]", providers)[named] = declared
    return json.dumps(held, indent=2) + "\n"


#: The same, for a driver that starts its CLI itself.
_MERGES = ported("pi:provider", _MODELS, _declare)


def _about(called: dict[str, Any]) -> str:
    """What a tool was called with, as the one line a row of a transcript has room for.

    Args:
      called: The tool's arguments, as pi sent them.

    Returns:
      The first thing in it that is words -- the command, the path, the query -- or "".
    """
    return next(
        (
            str(value)
            for value in called.values()
            if isinstance(value, str) and value.strip()
        ),
        "",
    )


@dataclass(frozen=True, kw_only=True)
class PiAgentConfig(AgentConfig):
    """What pi is configured with: the common model and effort, and what pi alone takes.

    The model is written as pi writes it, `provider/id`, since a model here belongs to the
    provider that serves it and pi is asked for the pair. Written that way rather than as a
    bare id and a `--provider` beside it, because pi's `--provider` defaults to `google` and a
    turn that named only the id would run on whichever Gemini that account has.

    Every field here is defaulted to what a bare `pi` already does, so an agent that sets none
    of them starts the CLI as it ships. Three things Humanize imposes whatever this says, and
    each is written down where it is imposed: ``--mode rpc``, which is the transport this
    driver is -- a turn is a line written to a process that is already up, and steering and
    moving the effort mid-session are commands there rather than flags; ``--session-id``,
    because the alternative is ``--continue`` picking whichever session in this directory is
    newest and a second agent working alongside stealing the resume; and ``--exclude-tools``
    under a fence that writes nothing, which is the only thing that grant can be made of on a
    CLI with no permission gate.

    Attributes:
      compiled: Whether node may keep what it compiled of pi in Humanize's directory for this
        machine, which is what makes the second session on a machine start in three quarters of
        the time. True, which is Humanize's choice rather than pi's: the CLI sets no
        `NODE_COMPILE_CACHE` itself. False leaves the variable exactly as it was found. Either
        way one already set -- by a provider, or by whoever started this process -- is left
        alone, and a turn that lands on another machine is given none.
      context_files: Whether pi discovers `AGENTS.md` and `CLAUDE.md` where the turn works.
        True, as pi ships. False is ``--no-context-files``: a run that has to answer the same
        way tomorrow, or on a machine whose checkout carries somebody else's instructions.
      extensions: Whether pi discovers the extensions installed on this machine. True, as pi
        ships. False is ``--no-extensions`` -- and worth knowing that an extension is what
        registers a flag of its own and what stops a turn to ask the person at the prompt, so
        switching them off is switching off the only thing that ever asks.
      offline: Whether pi is started with its startup network work switched off -- the model
        catalogue refresh and the update check, not the turn itself. False, as pi ships. True
        is ``--offline``, the same as `PI_OFFLINE=1`.
      append_system_prompt: Text -- or the path of a file holding it -- added to pi's own
        coding-assistant prompt, once per entry, as ``--append-system-prompt``. Empty, as pi
        ships. This adds to that prompt rather than replacing it: Humanize does not hand a
        backend a system prompt of its own, and a flow that means to say something to every
        turn of one agent says it here.
      skill_paths: Skill files or directories for pi to load by path, once per entry, as
        ``--skill``. Empty, as pi ships. This is pi's only road for a skill that is not
        already installed on the machine: the two directories it discovers under the workspace
        -- `.pi/skills` and `.agents/skills` -- are gated on the project having been trusted,
        which a headless run has nobody to press, so a skill put in one of them would be
        read by nothing. ``--skill`` is not gated and is additive even under
        ``--no-skills``, so a path named here is loaded.
    """

    compiled: bool = True
    context_files: bool = True
    extensions: bool = True
    offline: bool = False
    append_system_prompt: tuple[str, ...] = ()
    skill_paths: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        """Checks that what is to go on the command line is something pi can be given.

        Raises:
          TypeError: If either repeatable option was written as one entry rather than as a
            sequence of them.
          ValueError: If either carries an empty entry. pi would take the flag and the blank
            after it and load nothing, which is a skill the turn was meant to have and
            silently has not.
        """
        super().__post_init__()
        for field, held in (
            ("append_system_prompt", self.append_system_prompt),
            ("skill_paths", self.skill_paths),
        ):
            # A string is a sequence of strings, so this one slip is the one that would not
            # be caught anywhere: `skill_paths="/x"` is a `--skill` per character, and pi
            # takes every one of them.
            if isinstance(held, str):
                raise TypeError(
                    f"{field} must be a sequence of entries rather than one entry: "
                    f"{field}=({held!r},)"
                )
            if any(not one.strip() for one in held):
                raise ValueError(f"{field} entries must each say something")


class PiSession(StreamSessionBase):
    """A pi conversation, addressed by an id chosen up front.

    Pinning beats ``--continue``, which resumes whichever session in this directory is newest:
    a second agent working alongside would steal the resume. The process stands for the life
    of the session rather than the length of a turn, which is what the RPC mode buys: the
    turns of one conversation are commands written to a pi that is already there, and so is
    anything said to it while a turn is running.
    """

    #: `pi --mode rpc` takes a prompt as a command on the stdin of the process holding the
    #: session, so one written while a turn is running is spliced into that turn -- and the
    #: user message pi answers with is the model having it.
    steers: ClassVar[bool] = True

    #: Through an extension of Humanize's own (:data:`_TOOLS`), since pi takes no MCP server
    #: anywhere but in a file of the user's.
    takes_tools: ClassVar[bool] = True

    def __init__(
        self, agent: AgentBase, cwd: str | os.PathLike[str] | None = None
    ) -> None:
        """Initializes a session that has spent nothing yet.

        Args:
          agent: The agent whose config every turn of this session runs at.
          cwd: The directory this conversation works in, as for `SessionBase`.
        """
        super().__init__(agent, cwd)
        #: The id the process is started under while this session has none of its own,
        #: noted as the command line is built. Ours rather than pi's: an RPC pi announces
        #: nothing when it comes up. `--mode json` writes the session file's own header as its
        #: first line and that line says the id; `--mode rpc` writes only what the session
        #: emits, which begins with the answer to the first command, and the id is there for
        #: the asking as `get_state` and nowhere else. It does not have to say it:
        #: `--session-id` is the exact id, pi creates it where there is none, and a `--fork`
        #: given one alongside forks into that id or exits rather than choosing another -- so
        #: the id asked for is the id there is, once pi has taken a prompt into it.
        self._asked: str | None = None
        #: What the CLI calls this conversation, once it calls it anything: for pi, the id it
        #: took a prompt into, and nothing before -- an id a process was only asked to open,
        #: by a pi that never started or never took the prompt, is nobody's. Taken as the
        #: session's own only once a turn has landed in it.
        self._named: str | None = None
        #: What the agent has said so far in the turn now running, and what went wrong with
        #: it if anything did. Both are cleared as the turn's answer is given.
        self._said = ""
        self._failed: str | None = None
        #: Why the last request to the model stopped, as pi says it: `aborted` for one cut
        #: off, which is what omp -- with no `agent_settled` to say so -- is read by.
        self._stop = ""
        #: What the turn now running has cost, added up as pi reports each request: as one
        #: number for the model it ran on, and by the kind each token went on.
        self._spent = 0
        self._costing = Usage()
        #: A saved session replays the last level, even when opened on another model.
        self._defaults: dict[str, str] = {}
        self._at: str | None = None  # unknown until the process or a setter confirms it
        self._turn_config = agent.config
        self._level: str | None = (
            ""  # None needs a lookup, "" leaves a fresh default alone
        )
        self._deferred = ""
        self._gate = threading.Lock()
        self._waiting: deque[str] | None = None
        #: The model and what holds the process are fixed when it starts.
        self._model: str | None = None
        self._inside: object = None
        #: Set once pi has answered an `abort`, which is once the run it was told to stop has,
        #: and the thread that would read that answer.
        self._aborted = threading.Event()
        self._reading = 0
        #: Whether the run now going has been told to stop, for a fork with no word of its own
        #: for a run that was.
        self._halting = False
        #: The calls this turn has already said, by pi's own id for each, so that the row goes
        #: out at the first fragment of the arguments that says anything and not again at
        #: every fragment after it.
        self._reaching: set[str] = set()
        #: The calls being written now, by the place in the message pi is numbering them at:
        #: each is the call's id, what it is called, and as much of the JSON its arguments are
        #: written as has arrived. Kept because 1.9.0 sends those three things on three
        #: different events -- the id and the name once at the start, the arguments as bare
        #: fragments after it -- and a row needs the name and the arguments together.
        self._calling: dict[int, tuple[str, str, str]] = {}
        #: The names of the callbacks the process now up was started with. The extension
        #: lists them once, as pi loads it, so a flow offering others is a pi started again.
        self._telling: tuple[str, ...] = ()
        #: The directory that what :meth:`_lends` copies is in, made with the first.
        self._lending: Path | None = None
        #: The provider an account on a gateway is declared as for the process about to
        #: start, as :func:`_gateway` names it, or None for an account on none.
        self._declaring: tuple[str, dict[str, Any]] | None = None
        #: The commands the last process up said it has, as native entries; whether anybody
        #: has asked for the catalog, which is what a process is asked for them for; and
        #: whether the process now up has been. Kept across a restart until the new process
        #: answers, since what a pi has is the same pi's. Only once asked for: a flow never
        #: reads a catalog, and an anchored one starts a process a turn.
        self._commands: list[NativeCommand] = []
        self._wanted = False
        self._listed = False

    def fork(
        self,
        *,
        into: AgentBase | None = None,
        cwd: str | os.PathLike[str] | None = None,
    ) -> SessionBase:
        """A fork on the same model already knows its default, even if that is no level."""
        child = super().fork(into=into, cwd=cwd)
        if self._answered_at is None and isinstance(child, PiSession):
            child._defaults = self._defaults.copy()  # noqa: SLF001
        return child

    def _command(self) -> list[str]:
        """Builds the ``pi --mode rpc`` that reads commands on stdin and says events on stdout.

        Opens the session while it is unopened and resumes it once it has an id -- pi takes
        the same flag for both, making the session it is given when there is none. Which is
        what an anchored session needs: its process ends with each turn, so the next one has a
        conversation to rejoin.

        Everything after the first four flags is a flow's own doing and defaults to absent, so
        an agent nobody has configured is started as a bare `pi` would be.
        """
        config = self._turn_config
        # A fresh id per attempt: an opening turn that failed may still have left pi holding
        # the session it was given, and retrying under that one would resume a turn that never
        # happened. Asked for, and named by nothing until pi has taken a prompt into it.
        pinned = self._id or str(uuid.uuid4())
        if self._id is None:
            self._asked, self._named = pinned, None
        argv = ["pi", "--mode", "rpc", "--model", spelled(config.model)]
        said = dict(self._agent.environment())
        if (gateway := _gateway(said)) is not None:
            # An account on a gateway is one provider of pi's own, declared in the copy of
            # its `models.json` in the virtual home the process starts in (:meth:`_edits`),
            # and the turn is held to it: pi given
            # `--provider` takes the model as an id of that provider's -- the gateway's own
            # spelling, bare, or with the provider in front -- and one the file does not list
            # as a custom id of the same provider, so whatever the gateway serves is a model
            # this account can name. Only for a turn on this machine: an anchored one's pi
            # reads the home of the machine it runs on, which nothing here builds -- so it is
            # refused here, saying why, rather than started to refuse a provider it has never
            # heard of in words that would send somebody looking at the wrong machine.
            named, _ = gateway
            if self._agent.works_afar:
                msg = (
                    f"pi: the {config.provider} account is a gateway, which pi "
                    "reads only from models.json on the machine it runs on, and this turn "
                    "runs on another one: declare the gateway in that machine's own "
                    "models.json, or run this agent here"
                )
                raise ValueError(msg)
            argv += ["--provider", named]
        self._declaring = gateway
        if writes(self._agent) is False:
            # Not a mode it is put in but tools it is not given: an agent without the ones
            # that write files, its shell kept and the fence refusing whatever that writes.
            argv += ["--exclude-tools", ",".join(_WRITING)]
        for said in getattr(config, "append_system_prompt", ()):
            argv += ["--append-system-prompt", said]
        for path in getattr(config, "skill_paths", ()):
            argv += ["--skill", path]
        if not getattr(config, "context_files", True):
            argv.append("--no-context-files")
        if not getattr(config, "extensions", True):
            argv.append("--no-extensions")
        # Also wherever the fence cuts the network, which is where startup network work would
        # only be refused: not needed for a turn in 1.9.0, whose print and RPC modes do none,
        # but the grep and find tools fetch `rg` and `fd` from GitHub where this machine has
        # neither, and offline they say so at once rather than retrying into a wall.
        if getattr(config, "offline", False) or not is_online(self._agent):
            argv.append("--offline")
        self._thinking(argv)
        argv += ["--session-id", pinned]
        if self._id is None and self._forked_from is not None:
            argv += ["--fork", self._forked_from]
        self._telling = self._agent.toolbox.names()
        if self._telling:
            argv += ["--extension", str(self._extension())]
        return argv

    @property
    def _fresh(self) -> bool:
        return self._id is None and self._forked_from is None

    def _thinking(self, argv: list[str]) -> None:
        """Learn a new conversation's default in place. Saved ones can replay an override."""
        if self._fresh:
            return
        if self._level is None:
            self._level = self._default_level([*argv, "--no-session"])
            self._defaults[self._turn_config.model] = self._level
        if level := self._cli_level(self._level):
            argv += ["--thinking", level]

    def _cli_level(self, level: str) -> str:
        return level

    def _state_level(self, data: dict[str, Any]) -> str | None:
        return data.get("thinkingLevel") or None

    def _reported_level(self, reply: dict[str, Any]) -> str | None:
        data = reply.get("data")
        if reply.get("success") is not True or not isinstance(data, dict):
            return None
        level = self._state_level(cast("dict[str, Any]", data))
        return level if isinstance(level, str) else None

    def _default_level(self, argv: list[str]) -> str:
        """Ask the same CLI and model without the conversation's recorded override."""
        # A one-shot command has its own lifetime. Never publish it as the conversation
        # process: it must take neither a steer nor an RPC abort.
        launch, env, home = self._spawning(argv)
        with contextlib.ExitStack() as stack:
            if home is not None:
                stack.callback(home.drop)
            proc = stack.enter_context(
                popen(
                    launch,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    encoding="utf-8",
                    errors="replace",
                    env=env,
                    cwd=starts_in(self),
                )
            )
            self._underway = proc
            stack.callback(self._ends_command)
            if self._cutting():
                raise Failed(1, argv, "", self._cutting())
            assert proc.stdout is not None  # noqa: S101
            assert proc.stdin is not None  # noqa: S101
            # An early exit can close stdin first. Drain the CLI's diagnostic below.
            try:
                proc.stdin.write('{"type":"get_state"}\n')
                proc.stdin.flush()
            except (OSError, ValueError):
                with contextlib.suppress(OSError, ValueError):
                    proc.stdin.close()
            complaints: list[str] = []
            with Watchdog(self, riding=lambda: proc) as watch:
                for line in proc.stdout:
                    watch.saw()
                    try:
                        said = loaded(line)
                    except (TypeError, ValueError):
                        complaints.append(line)
                        continue
                    if said.get("command") != "get_state":
                        continue
                    if level := self._reported_level(said):
                        if self._cutting():
                            raise Failed(1, argv, "", self._cutting())
                        return level
                    why = said.get("error") or "missing default thinking level"
                    raise Failed(1, argv, str(why), "")
                raise Failed(proc.wait() or 1, argv, "", "".join(complaints))

    def _environment(self) -> Mapping[str, str]:
        """What a turn is run with: the provider's, and where node may cache pi.

        Returns:
          Those variables. `NODE_COMPILE_CACHE` is left exactly as it was found where somebody has
          set one already -- whether the provider names it or this process was started with it,
          theirs is the cache they meant -- is not set at all for a turn that lands somewhere
          else, since the path would name a directory on this machine rather than on the one the
          turn runs on, and is not set for an agent configured `compiled=False`, which is the
          way out of the one thing here Humanize decided rather than read off pi.
        """
        added = dict(super()._environment())
        chosen = added.get(_COMPILED) or os.environ.get(_COMPILED)
        if (
            not chosen
            and not self._agent.works_afar
            and getattr(self._turn_config, "compiled", True)
        ):
            # A machine directory that is not this user's alone is a cache unmade, not a turn
            # refused: the compile it would have saved is all that is lost.
            with contextlib.suppress(OSError):
                added[_COMPILED] = str(places.machine().joinpath(*_CACHE))
        return added

    def _extension(self) -> Path:
        """The extension registering the flow's callbacks, written for the process to start.

        The bridge's argv is written into it, so that nothing but the file pi is told to load
        says what to run.
        """
        tools = self._lends(_TOOLS)
        at = tools.with_name("tools.cjs")
        at.write_text(
            _EXTENSION.format(
                tools=json.dumps(str(tools)),
                argv=json.dumps(self._agent.toolbox.command()),
            ),
            encoding="utf-8",
        )
        return at

    def _lends(self, shipped: Path) -> Path:
        """A copy of a file Humanize ships, for the CLI to load.

        In a directory of this session's own, taken away with all that is given its CLI
        (`AgentBase.given`), which the CLI reads and no program of the agent's changes: what is
        shipped is part of Humanize's program, which no permission of the agent's has to let be
        read.
        """
        given = self._agent.given()
        if self._lending is None or self._lending.parent != given:
            self._lending = given / f"lent-{uuid.uuid4().hex}"
            self._lending.mkdir(mode=0o700)
        at = self._lending / shipped.name
        if not at.exists():
            shutil.copyfile(shipped, at)
        return at

    def _merges(self) -> tuple[tuple[str, str], ...]:
        """The provider :meth:`_command` held the turn to, for the home's `models.json`.

        The home is the user's own as :mod:`hmz.coganchor.homes` builds it -- copies of their
        `models.json` and `settings.json`, links to everything else, the flow's skills beside
        theirs -- and the provider is added to that copy (:func:`_declare`), which goes with
        the process: the user's own is never written. Nothing for a turn no gateway holds.
        """
        given = self._gated()
        return () if given is None else _MERGES(given)

    def _edits(self) -> Edits | None:
        """The same, of a home the owner builds."""
        given = self._gated()
        if given is None:
            return None
        return Edits(
            reads=(_MODELS,),
            files=lambda read: {
                _MODELS: _declare(given, lambda: users_said(self._agent, read, _MODELS))
            },
        )

    def _gated(self) -> dict[str, Any] | None:
        """What :func:`_declare` is given, or None for a turn no gateway holds."""
        if self._declaring is None:
            return None
        named, declared = self._declaring
        return {"named": named, "declared": declared}

    def _starts(self) -> Mapping[str, Any]:
        """What each process of it reaches beyond the session's permission: its model's host."""
        agent = cast("PiAgent", self._agent)
        hosts = hosts_needed(agent, agent.hosts, self._workspace())
        return {"needs": {"hosts": hosts}} if hosts else {}

    #: The command a process is asked for its commands with, or "" for a fork that says them
    #: unasked.
    _LIST: ClassVar[str] = "get_commands"

    def natives(self) -> list[NativeCommand]:
        """`!`, `!!` and `/compact`, and the commands pi lists once a process has listed them.

        Asking is what has the next process asked for its commands, ahead of its first turn.

        Returns:
          The catalog, as far as pi has said it.
        """
        self._wanted = True
        return [*_CALLED, _COMPACT, *self._commands]

    def _called(self, text: str) -> dict[str, Any] | None:
        """The command of pi's own a native line is served by, or None for a prompt.

        Args:
          text: The line, as typed.

        Returns:
          A `bash` for `!` and `!!`, a `compact` for `/compact`, and None for anything else,
          which a `prompt` carries -- pi expanding it where it is a command it listed.
        """
        line = text.strip()
        if line.startswith("!"):
            quiet = line.startswith("!!")
            command = line[2 if quiet else 1 :].strip()
            if not command:
                return None
            ran: dict[str, Any] = {"type": "bash", "command": command}
            return ran | ({"excludeFromContext": True} if quiet else {})
        name, _, rest = line.partition(" ")
        if name == f"/{_COMPACT.name}":
            told: dict[str, Any] = {"type": "compact"}
            rest = rest.strip()
            return told | ({"customInstructions": rest} if rest else {})
        return None

    def _write(self, text: str, ticket: str = "") -> str:
        """Renders one thing to say as the `prompt` command pi reads it as.

        A native turn's `!`, `!!` and `/compact` are the commands of pi's own that serve
        them instead (:meth:`_called`). A turn's own line, on a process not yet asked, asks
        it for its commands first, where somebody has asked for the catalog.

        Args:
          text: What to say.
          ticket: What to name the command by, or "" to leave it unnamed -- pi answers a
            command under the name it was sent with, and the turn's own prompt needs none:
            the turn beginning is what says that one landed.

        Returns:
          The line, newline included.
        """
        called = self._called(text) if not ticket and self.native_turn else None
        said: dict[str, Any] = (
            {"type": "prompt", "message": text}
            if called is None
            else called | {"id": _NATIVE}
        )
        if ticket:
            said["id"] = ticket
        line = json.dumps(said) + "\n"
        if not ticket and self._wanted and not self._listed and self._LIST:
            self._listed = True
            line = json.dumps({"type": self._LIST, "id": _LISTING}) + "\n" + line
        if ticket:
            return line
        # A fresh process tells us its default before we change it. Omp also
        # needs this call on a fork to learn the id it was given.
        query = self._state_query()
        if self._level and self._level != self._at:
            self._deferred = line
            return query or self._setting()
        return query + line

    def _state_query(self) -> str:
        return '{"type":"get_state","id":"hmz-default"}\n' if self._fresh else ""

    def _setting(self) -> str:
        # The process can persist the new level and die before acknowledging it.
        self._at = None
        return json.dumps({"type": "set_thinking_level", "level": self._level}) + "\n"

    def _say(self, text: str, ticket: str = "") -> None:
        super()._say(text, ticket)
        if not self._deferred:
            self._release_steers()

    def _release_steers(self) -> None:
        """Only release a steer once its prompt has reached the conversation."""
        with self._gate:
            while self._waiting:
                self._steer(self._waiting[0])
                self._waiting.popleft()
            self._waiting = None

    def interject(self, text: str) -> None:
        """Steers the turn under way, which pi takes into the turn it is running.

        Written rather than said: pi answers a whole agent run with one `agent_settled`,
        however many things it was told along the way, so a word put in is not a turn owed an
        answer of its own. What says the model has it is the user message pi splices into the
        conversation as it takes it in, which is a `took` event.

        Args:
          text: What to say to the agent.

        Raises:
          BetweenTurns: If no run is being read to take it -- the turn's run has settled, or no
            process is up, which a session no turn has opened is too: the word is the next
            turn's.
          RuntimeError: If the process stopped while being told.
        """
        with self._gate:
            if self._waiting is not None:
                self._waiting.append(text)
            else:
                self._steer(text)

    def _steer(self, text: str) -> None:
        # Named by its own words: pi splices a steered message into the conversation as the
        # user saying it, and the words are what both ends have to go on.
        self.steering(text, ticket=text)
        try:
            # Only mid-turn, as any word put in (`_mid_turn`): once the reader has settled the
            # turn, the word is refused here and is the next turn's instead.
            self._write_line(
                json.dumps({"type": "steer", "message": text}) + "\n", word=True
            )
        except BaseException:
            self.unsteered(text)  # nothing is coming back for a word that never went in
            raise

    def _tries(
        self,
        prompt: str,
        step: Any,
        *,
        schema: type[BaseModel] | None = None,
        goal: bool = False,
    ) -> Iterator[Event]:
        """Snapshot after submit hooks, once per prompt including all its retries."""
        self._turn_config = self._agent.config
        self._level = self.effort
        model = self._turn_config.model
        if (
            not self._level
            and not self._fresh
            and (self._at != "" or self._model != model)
        ):
            self._level = self._defaults.get(model)
        self._reading = threading.get_ident()
        with self._gate:
            self._waiting = deque()
        try:
            yield from super()._tries(prompt, step, schema=schema, goal=goal)
        finally:
            with self._gate:
                self._waiting = None
            self._deferred = ""
            self._reading = 0

    def _cuts(self) -> None:
        """Has pi abort the run first, and then ends its process as every one held open is.

        Not where the cut is made on the thread reading the turn -- a budget spent, read off
        what the turn said -- since that thread is the one pi's answer would be read on, and
        there the process is ended at once, as it always was.
        """
        # Capture the target while this cut still belongs to the running turn.
        with self._turn_guard:
            if not self._cutting():
                return
            lookup, proc = self._underway, self._proc
        if lookup is not None:
            ended(lookup)
            return
        if proc is None:
            return
        if proc.poll() is None and threading.get_ident() != self._reading:
            self._aborted.clear()
            self._halting = True
            # Written beside the wait: a pi that does not read takes no word of ours either.
            threading.Thread(
                target=self._send,
                args=(json.dumps({"type": "abort"}) + "\n",),
                daemon=True,
            ).start()
            self._aborted.wait(_ABORTING)
        ended(proc)

    def _stale(self) -> bool:
        """Whether startup settings or the extension's callbacks changed."""
        return self._startup_changed() or self._telling != self._agent.toolbox.names()

    def _startup_changed(self) -> bool:
        """Restart on a model or fence change, or when no reset level can be sent."""
        config = self._turn_config
        changed = self._model != config.model or self._inside != self._held()
        return self._model is not None and (changed or self._level is None)

    def _held(self) -> object:
        """What holds a process started now, to be told from what holds the one that is up."""
        return self._turn_config.fence, self._agent.permit

    def _restarted(self) -> None:
        """Forgets the turn the last process was in the middle of, which this one is not."""
        self._model, self._inside = self._turn_config.model, self._held()
        self._said, self._failed, self._spent, self._costing = "", None, 0, Usage()
        self._stop, self._halting = "", False
        self._reaching, self._calling = set(), {}
        # An RPC-only reset still has to clear the level the CLI just restored.
        self._at = "" if self._fresh else self._cli_level(self._level or "")
        self._deferred = ""
        self._listed = False

    def _write_line(self, line: str, *, word: bool = False) -> None:
        """Send a required line without counting another answer or hiding a broken pipe.

        A `word` put into the turn is refused between turns, as the base refuses one
        (:meth:`_mid_turn`).
        """
        with self._writing:
            if word:
                self._mid_turn()
            proc = self._proc
            if proc is None or proc.stdin is None:
                raise RuntimeError("the agent is no longer listening")
            try:
                proc.stdin.write(line)
                proc.stdin.flush()
            except (OSError, ValueError) as gone:
                raise RuntimeError(str(gone)) from gone

    def _continue_prompt(self) -> Iterator[Event]:
        """Advance from get_state to the setter, or from its acceptance to the prompt."""
        if not self._deferred or self._halting:
            return
        try:
            if self._level != self._at:
                self._write_line(self._setting())
            else:
                self._write_line(self._deferred)
                self._deferred = ""
                self._release_steers()
        except RuntimeError as gone:
            yield Event(kind="failed", text=str(gone))

    def _read(self, line: str) -> Iterator[Event]:
        """Reads one line pi wrote, as the things it says the agent did.

        Args:
          line: The line, as written.

        Yields:
          What :meth:`_event` makes of the event on it, and nothing for a line that is not one.
        """
        try:
            said: dict[str, Any] = json.loads(line)
        except json.JSONDecodeError:
            return  # not ours: pi prints the odd plain line among the JSON
        yield from self._event(said)

    def _event(self, said: dict[str, Any]) -> Iterator[Event]:
        """Reads one event pi wrote, once the line it came on has been parsed.

        Apart from :meth:`_read` so that a fork speaking its own dialect of this protocol can
        read the events it spells differently and hand every other one here with each line
        parsed once: omp's `message_update` may carry the whole message so far, and a second
        parse of it would be a second copy of every answer, fragment by fragment.

        Args:
          said: The event, as read.

        Yields:
          What it said, which is nothing for an event saying nothing worth showing: a fragment
          of a message still being written, a tool's result coming back, or an answer to a
          command nobody is waiting on.
        """
        match said.get("type"):
            case "response" if said.get("command") == "get_state":
                if self._fresh and (level := self._reported_level(said)):
                    self._defaults[self._turn_config.model] = level
                    self._at = self._cli_level(level)
                yield from self._continue_prompt()
            case "response" if said.get("id") == _LISTING:
                if said.get("success") is not False:
                    data = cast("dict[str, Any]", said.get("data") or {})
                    self._commands = listed(data.get("commands"))
            case "response" if said.get("id") == _NATIVE:
                yield self._served(said)
            case "response" if said.get("command") == "abort":
                self._aborted.set()
            case "response" if said.get("command") == "set_thinking_level":
                if said.get("success") is not True:
                    error = said.get("error") or f"thinking level {self._level} refused"
                    yield Event(kind="failed", text=str(error))
                else:
                    self._at = self._level
                    yield from self._continue_prompt()
            case "response" if said.get("success") is False:
                # A command pi would not take. The one that matters is the prompt: a turn that
                # was never started is a failed turn, and there is no `agent_settled` coming.
                if said.get("command") == "prompt":
                    yield Event(
                        kind="failed", text=str(said.get("error") or "the turn failed")
                    )
            case "response" if said.get("command") == "prompt":
                # The prompt taken into the session pi was started under, which it makes
                # where there is none: named from here, and the run's, whether or not the
                # turn lands.
                if self._named is None:
                    self._named = self._asked
                if self._id is None and self._named is not None:
                    self._tells(self._named)
                data = cast("dict[str, Any]", said.get("data") or {})
                if data.get("disposition") == "handled":
                    # Consumed where it was said -- an extension's command, an input hook --
                    # with no run started, so no `agent_settled` is coming for it.
                    yield self._answered()
            case "extension_ui_request":
                self._answer(said)
            case "message_update":
                yield from self._part(
                    cast("dict[str, Any]", said.get("assistantMessageEvent") or {})
                )
            case "message_start":
                # A word put into the turn, come back around: pi splices it into the
                # conversation at the step that takes it in, and that splice is the agent
                # saying it has it. The turn's own prompt arrives the same way and was never
                # put into anything, so it is not on the book and says nothing here.
                message: dict[str, Any] = said.get("message") or {}
                if message.get("role") == "user":
                    words = "".join(
                        str(cast("dict[str, Any]", part).get("text") or "")
                        for part in cast("list[Any]", message.get("content") or [])
                        if isinstance(part, dict)
                    )
                    if self.took(words) is not None:
                        yield Event(kind="took", text=words)
            case "message_end":
                self._message(cast("dict[str, Any]", said.get("message") or {}))
            case "agent_settled":
                # The whole of the run pi was told to make, the words put into it included:
                # it says this once it has stopped and has nothing queued behind -- and, since
                # 1.1.0, whether it stopped because it was told to.
                yield self._answered(aborted=said.get("aborted") is True)
            case _:  # every other event is a step of a turn already read another way
                pass

    def _part(self, event: dict[str, Any]) -> Iterator[Event]:
        """Reads one part of a message pi is writing.

        Args:
          event: The `assistantMessageEvent`, as read.

        Yields:
          What the agent said, once its part is written, and what it reached for, as soon as
          there is enough of the call to say what it is about.
        """
        named = str(event.get("type") or "")
        if named in _REACHING:
            yield from self._reaches(event)
            return
        kind = _PARTS.get(named)
        if kind is None:
            return
        if (words := str(event.get("content") or "")).strip():
            yield Event(kind=kind, text=words)

    def _reaches(self, event: dict[str, Any]) -> Iterator[Event]:
        """Says that the agent has reached for something, once, as early as it can be said.

        The row goes out at the first fragment that finishes a value in the arguments rather
        than at the end, because the end is where the arguments stop arriving and the
        arguments are the file: for a `write` that is minutes in which the agent has reached
        for something and the turn has said nothing at all.

        Which takes assembling, because 1.9.0 hands the call over in three pieces and no one
        of them is the call. The start carries its id and what it is called and no arguments;
        each fragment after it carries the next piece of the JSON those arguments are written
        as and nothing else, not even the id; and only the end carries the call whole. Until
        0.84.0 every one of them also carried the message so far, which is what this used to
        read the name off -- that field was taken out, for the good reason that resending the
        whole of a message on every fragment of it is quadratic in the length of the answer.

        Read off those fragments as they came rather than off the `arguments` pi parses them
        into, which is what :func:`hmz.coganchor.agents.hooks.arriving` is for: the parse repairs
        what is half-written, so a value still arriving would read as a whole one and the row
        would say `write /tmp/se`.

        Args:
          event: The `assistantMessageEvent`, which is a `toolcall_start`, a `toolcall_delta`
            or a `toolcall_end`.

        Yields:
          The call: `bash echo hi`, `write src/x.py`. Only what will fit on a row, and nothing
          at all for a call already said or one whose arguments have said nothing yet.
        """
        named = str(event.get("type"))
        # Which part of the message this is about, which is what the fragments carry instead
        # of the call's id and so is the only thing there is to hold the pieces together by.
        at = int(cast("int", event.get("contentIndex") or 0))
        if named == "toolcall_start":
            self._calling[at] = (
                str(event.get("id") or ""),
                str(event.get("toolName") or "tool"),
                "",
            )
            return  # nothing to say yet: a row of `bash` and no command says nothing
        if named == "toolcall_delta":
            held = self._calling.get(at)
            if held is None:
                return  # fragments of a call whose start was never seen
            marked, calls, sofar = held
            if marked and marked in self._reaching:
                return  # said already: the rest of these is the file being written
            # Only ever as much as `arriving` reads. The rest of a `write` is the file, and
            # keeping it would put five megabytes through a string join once per fragment of
            # itself -- which is the quadratic pi took its own cumulative message out of
            # `message_update` to be rid of, put back on this side of the pipe.
            sofar = (sofar + str(event.get("delta") or ""))[:_SCANNED]
            self._calling[at] = (marked, calls, sofar)
            if not (words := arriving(sofar)):
                return  # nothing among the arguments has finished arriving to say it about
        else:
            called: dict[str, Any] = event.get("toolCall") or {}
            self._calling.pop(at, None)
            if not called:
                return  # an end carrying no call at all is nothing to say a row about
            marked = str(called.get("id") or "")
            calls = str(called.get("name") or "tool")
            words = _about(cast("dict[str, Any]", called.get("arguments") or {}))
        if not marked:
            # A call pi gave no id is said where it always was, at the end: there is nothing
            # to tell it from the next one, and folding every unnamed call onto one blank id
            # would say the first and silently drop every call after it.
            if named != "toolcall_end":
                return
        elif marked in self._reaching:
            return  # said already, as the model reached for it
        else:
            self._reaching.add(marked)
        yield Event(kind="tool", text=f"{calls} {words}".strip()[:_ROOM])

    def _message(self, message: dict[str, Any]) -> None:
        """Takes what one request to the model came to, as it comes back.

        pi answers a prompt with as many requests as the work takes, and says what each of
        them cost as it lands -- so a turn's spending is known while the turn is still
        running rather than once it is over. What it said last is the answer the turn ends
        on, and what it complained of last is why it did not.

        Args:
          message: The message just finished, as read.
        """
        if message.get("role") != "assistant":
            return
        self._stop = str(message.get("stopReason") or "")
        # Off the finished message alone. `message_update` carries the response's usage so far
        # too, since 0.84.2, but cumulatively: read there as well it would count every request
        # once per fragment of it.
        usage: dict[str, Any] = message.get("usage") or {}
        # Every kind of token counts: what a rate is measuring is the traffic, and a cache
        # read crosses the wire like anything else. Told as it lands rather than once the run
        # is over, since that is what a rate read while the turn runs is made of.
        counted = Usage(
            {
                kind: float(usage.get(named) or 0)
                for kind, named in _KINDS.items()
                if usage.get(named)
            }
        )
        self._spent += int(counted.total)
        self._costing = self._costing + counted
        self._spends(counted)
        self._failed = (
            str(message["errorMessage"]) if message.get("errorMessage") else None
        )
        words = "".join(
            str(cast("dict[str, Any]", part).get("text") or "")
            for part in cast("list[Any]", message.get("content") or [])
            if isinstance(part, dict)
            and cast("dict[str, Any]", part).get("type") == "text"
        )
        if words.strip():
            self._said = words

    def _answered(self, *, aborted: bool = False) -> Event:
        """The turn's answer, and what it cost, once pi has gone quiet.

        Args:
          aborted: Whether the run stopped because it was told to rather than because it was
            done.

        Returns:
          The `result` the turn ends on, or the `failed` that closes it the other way: a run
          whose last request came back as an error and left nothing to answer with did not
          land, and a loop fed that error would be running on it as the work of the turn. A
          run cut off is the same -- whatever it had said by then is half of an answer -- but
          it did land: pi wrote the prompt and what it had done of it into the session, with
          a result for the call it was cut off in, so the next turn rejoins that conversation.
        """
        said, failed, spent, turn = self._said, self._failed, self._spent, self._costing
        self._said, self._failed, self._spent, self._costing = "", None, 0, Usage()
        self._stop, self._halting = "", False
        # The turn is over, so what it reached for is nothing the next one has to know about:
        # a session takes thousands of turns, and this would grow with all of them.
        self._reaching, self._calling = set(), {}
        tokens = {self._turn_config.model: spent} if spent > 0 else {}
        if aborted:
            if self._named is not None:
                self._adopt(self._named)
            return Event(
                kind="failed", text="the run was aborted", tokens=tokens, spent=turn
            )
        if failed is not None and not said:
            return Event(kind="failed", text=failed, tokens=tokens, spent=turn)
        if self._named is not None:
            self._adopt(self._named)  # a turn has landed, so the session is open
        return Event(kind="result", text=said.strip(), tokens=tokens, spent=turn)

    def _served(self, said: dict[str, Any]) -> Event:
        """The answer to a native turn a command of pi's own served, which is the whole turn.

        Args:
          said: The `response` to the `bash` or the `compact`, as read.

        Returns:
          A `result` saying what it came to -- a command's output, with how it ended where it
          did not end well; what a compaction started from, and what it cost -- or the
          `failed` pi refused it with.
        """
        if said.get("success") is False:
            return Event(kind="failed", text=str(said.get("error") or "pi refused it"))
        data = cast("dict[str, Any]", said.get("data") or {})
        spent = Usage()
        if said.get("command") == "bash":
            notes = [
                *([f"exit code {data['exitCode']}"] if data.get("exitCode") else []),
                *(["cancelled"] if data.get("cancelled") else []),
                *(
                    [f"truncated, the whole of it in {data.get('fullOutputPath')}"]
                    if data.get("truncated")
                    else []
                ),
            ]
            text = str(data.get("output") or "").rstrip()
            if notes:
                text = f"{text}\n({'; '.join(notes)})".lstrip()
        else:
            usage = cast("dict[str, Any]", data.get("usage") or {})
            spent = Usage(
                {
                    kind: float(usage.get(named) or 0)
                    for kind, named in _KINDS.items()
                    if usage.get(named)
                }
            )
            self._spends(spent)
            before = data.get("tokensBefore")
            text = "compacted" + (
                f" from {before} tokens" if before is not None else ""
            )
        # Taken into the session pi was started under, as a prompt is: what it ran is in
        # that conversation now, and the next turn has to rejoin it to be shown it.
        if self._named is None:
            self._named = self._asked
        if self._id is None and self._named is not None:
            self._tells(self._named)
        if self._named is not None:
            self._adopt(self._named)  # a turn has landed, so the session is open
        tokens = {self._turn_config.model: int(spent.total)} if spent.total > 0 else {}
        return Event(kind="result", text=text, tokens=tokens, spent=spent)

    def _answer(self, said: dict[str, Any]) -> None:
        """Answers something an extension of pi's stopped the turn to ask.

        pi waits on the answer, so one left unanswered is a turn that never ends. A question
        nobody is there to answer is cancelled, which pi reads as the person having walked
        away from it and carries on from.

        Args:
          said: The `extension_ui_request`, as read.
        """
        method = str(said.get("method") or "")
        if method not in _ASKS:
            return  # told rather than asked: a notice, a status, a widget, a title
        offers: list[Any] = said.get("options") or []
        answer = self._agent.asked(
            Question(
                text=str(said.get("title") or said.get("message") or ""),
                options=tuple(str(one) for one in offers)
                if method == "select"
                else (_YES_NO if method == "confirm" else ()),
            )
        )
        if answer is None:
            self._send(
                json.dumps(
                    {
                        "type": "extension_ui_response",
                        "id": said.get("id"),
                        "cancelled": True,
                    }
                )
                + "\n"
            )
            return
        answered: dict[str, Any] = {
            "type": "extension_ui_response",
            "id": said.get("id"),
        }
        if method == "confirm":
            answered["confirmed"] = answer.strip().lower() not in ("no", "n", "false")
        else:
            answered["value"] = answer
        self._send(json.dumps(answered) + "\n")


class PiAgent(AgentBase):
    """pi, driven over its RPC protocol so a turn can be talked to while it runs.

    Every moment here is one read off the turn itself: pi asks nothing of a client before it
    reaches for a tool, so there is no permission for a hook to be hung on.
    """

    #: What it counts, read off the same table its driver reads a usage with. Its reasoning
    #: is counted inside the output rather than beside it, so it is not a kind of its own.
    counts: ClassVar[frozenset[str]] = frozenset(_KINDS)

    def fenced(self) -> Any:
        """The fence of a CLI this process starts, with :meth:`hosts` let through."""
        fence = super().fenced()
        if fence is None:
            return None
        hosts = self.hosts(self._environ() or os.environ)
        return fence.granting(hosts=hosts) if hosts else fence

    def hosts(self, environ: Mapping[str, str], work: str | None = None) -> list[str]:
        """The model APIs this machine's `models.json` points pi at.

        pi has no sandbox -- no mode, no flag, nothing its security notes will call one -- so
        every rule of a permission is held from outside, and :meth:`natively` is left as it is.
        The one thing whoever holds it cannot read off the backend's table is this: pi takes
        providers of its own from `models.json` in its home, each at a `baseUrl` written there
        and in no variable, and a turn on one of them talks to that host and no other. So a
        machine whose pi runs on a gateway declared there would have its every turn cut at
        `network=False`, which is the model API the permission promises to leave.

        Only the provider the model is named under: that provider's `baseUrl` and any of its
        models', and nothing where the file does not declare it -- a built-in provider's hosts
        are the backend's own. A model named without a provider is one pi matches across all
        of them, so every one declared is let through.

        Args:
          environ: What pi finds its home by.
          work: Where the turn works, for what its user's own file says alone, or None for
            whatever file that is.
        """
        from hmz.harnessdrivers.engine import backends

        profile = backends.named(self.backend)
        if profile is None:
            return []
        home = profile.directory(environ)
        try:
            said = self._declared(lambda name: users_own(home / name, work))
            declared = cast("dict[str, dict[str, Any]]", said["providers"])
            named, _, rest = self.config.model.partition("/")
            if not rest:
                chosen = list(declared.values())
            else:
                chosen = [declared[named]] if named in declared else []
            urls = [
                url
                for one in chosen
                for url in (
                    one.get("baseUrl"),
                    *(model.get("baseUrl") for model in one.get("models") or ()),
                )
                if isinstance(url, str) and "://" in url
            ]
        # A file that is not there, or not what pi reads, is one pi falls back from too.
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return []
        return [host for host in dict.fromkeys(place(url) for url in urls) if host]

    def _declared(self, read: Callable[[str], str | None]) -> Any:
        """What this machine's pi declares of its own providers, read out of `models.json`.

        Apart from :meth:`hosts` because it is the one part of it a fork keeping its
        providers in a file of another name or format answers differently.

        Args:
          read: The text of a file of the user's in pi's home, by its name, or None for none.

        Returns:
          The file, as read, or None where there is none.

        Raises:
          OSError: If it cannot be read.
          ValueError: If it is not JSON.
        """
        text = read(_MODELS)
        return None if text is None else json.loads(text)

    def new(self, cwd: str | os.PathLike[str] | None = None) -> PiSession:
        """Opens a new pi session, in the directory it is given or in this one."""
        return PiSession(self, cwd)
