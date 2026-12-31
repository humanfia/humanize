"""MiniMax Code: one run of `mcode exec` per turn, read as the JSON lines it answers in.

`mcode exec` is the whole of a turn without its interface: a prompt in, the Runtime its
terminal interface runs on taking the turn, and the answer out. Its command line says
everything an agent here is configured with -- which model, how hard it thinks, how much it
may do unasked, which session to carry on -- so a turn is one run of it, and the session it
opened is carried on with `--session` and the id it was given.

What `--output-format stream-json` writes is a protocol rather than the agent talking: a JSON
object a line, each stamped with the run, the session and the turn, and tagged by `type`. The
turn opens on `exec.started`, says what it does as `item.*` -- a message, a piece of reasoning,
a tool call -- and ends on `turn.completed` or `turn.failed` and then `exec.completed`, which
carries the whole result. The session's id is on every one of them, including the first, so
it is known before anything can go wrong. What the turn cost is on `turn.completed`, once, as
four figures: the input already net of what the cache answered, the output with the reasoning
inside it, and the cache read and written beside them -- the same reckoning as everywhere else
here. Nothing is said about tokens while a turn is running; the log it keeps is where the tally
reads them as they are spent.

How hard it thinks is `--effort`, and a model is asked for one only where its own table says
it takes one: MiniMax Code refuses a turn given a rung its model has not got rather than run it
at some other strength, so a rung this account's catalogue says the model lacks is refused here
before a turn is spent finding out.

What it may do unasked is three words on its command line, `--permission`, and none of them
withholds a tool: `smart`, where its own reviewer decides what is safe and anything it would
have asked about fails the turn, there being nobody at a headless run to ask; `full`, where
nothing is asked; and `off`, where nothing is even reviewed. It has no sandbox of its own that
holds a turn to a directory, and no way of being started without its writing tools. So a fenced
agent is run at `full` whatever its fence says, every request granted and the fence holding the
grant -- one that writes nothing is held to that from
outside, which is the one read-only it can honestly be held to -- and an agent nobody fenced is told
nothing at all, and runs wherever `mcode exec` by itself would have put it.

Nor can it be told to leave the web alone. Its `web_search` is not run here: the model asks for
it and MiniMax's own service answers, on the very hosts a turn cannot be taken without -- so a
proxy letting the model through lets the search through too, and nothing a driver owns takes
the tool away. A fence that cuts the network would be one it reaches the web around, so it is
refused, and the permission is to grant network=True.

The flow's own callbacks reach it as one more MCP server of the user's: MiniMax Code takes
none on its command line, and reads the servers a person adds out of `mcp.json` in its data
directory, every turn afresh. So the server is merged into the copy of that file in the
virtual home a turn starts in (:func:`_plugged`) -- the user's own is never written, and a
turn after the flow changed what it offers is a turn started with what it offers now.

In a chat every line is said as text, with no catalog of native input: `mcode exec` is the
Runtime without its terminal interface, and the `/` commands, `@` mentions and `!` shell mode
of that interface are the interface's, with no flag of `exec` to ask for any of them.
"""

from __future__ import annotations

import base64
import contextlib
import json
import os
import re
import sys
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, cast

import yaml

from hmz.harnessdrivers._shared.alone import (
    answers,
    explicit,
    migrating,
    rewriting,
)
from hmz.harnessdrivers._shared.placed import stays, straight, takes_in, writes
from hmz.harnessdrivers._shared.ways import AUTO
from hmz.harnessdrivers._shared.yamlcore import CoreLoader
from hmz.harnessdrivers.engine import (
    EVERYWHERE,
    SUBAGENTS,
    AgentBase,
    AgentConfig,
    CommandSessionBase,
    Edits,
    Event,
    Failed,
    Moment,
    Unrecoverable,
    Unserved,
    Usage,
    models,
    opened,
    program,
    strict,
)

from .mcode_profile import PROFILE

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Mapping

    from hmz.harnessdrivers.engine import Loaded

#: What the CLI is installed as.
_COMMAND = "mcode"

#: What a fenced turn is run at, as `--permission`: `full`, which asks nothing and leaves the
#: fence to hold the grant, rather than failing a turn on a question nobody is there to answer.
#: An agent with no fence is given no flag at all. See the module.
#:
#: Nothing can forbid it, so nothing is read for it first: `--permission` outranks the
#: `permissionMode` of a `config.yaml`, and MiniMax Code reads no managed or system one.
_GRANTED = ("--permission", "full")

#: How a turn has it call its tools: one at a time, as itself, rather than through a program.
#: Since 0.8.1 `mcode exec` turns Programmatic Tool Calling on by default, where the model writes
#: a `run_code` script and the real calls are made inside it -- so a transcript would show the
#: script as one more tool, and an agent it starts as a call nested in it. `--no-ptc` holds the
#: sessions this run opens or compacts to direct calls without touching the user's `config.yaml`;
#: one opened with it on before keeps its mode until it is next compacted, and is read all the
#: same: the script is a row of its own, and each call made inside it is stated as a call of its
#: own too (with a `parentToolCallId`), as 0.8.7 was seen to do.
_DIRECT = "--no-ptc"

#: The tool it starts an agent of its own with, by the name its stream calls it. A turn that
#: reaches for it is a turn with an agent under it, which is worth showing as that.
_SUBAGENTS = ("task",)

#: How much of a tool call fits on a row of a transcript.
_ROOM = 120

#: What each kind of token is called on the `usage` a turn ends on. The input is already net of
#: the cache, so these are four figures which together are the traffic; the reasoning is inside
#: the output, as it is on every answer the model gave.
_KINDS = {
    "input": "inputTokens",
    "output": "outputTokens",
    "cache_read": "cacheReadTokens",
    "cache_write": "cacheWriteTokens",
}

#: The file in its data directory the MCP servers a person adds are read out of, every turn.
_SERVERS = "mcp.json"

#: The file in its data directory its own settings are read out of, which a virtual home holds
#: a copy of.
_SETTINGS = "config.yaml"

#: What its memory is, said off: the memory it recalls into a session and writes after one --
#: V2's summaries and notes, kept in its data directory and so in a virtual home the user's own
#: -- and the older memory the first switch alone turns back on. All four on but `proactive` in
#: the defaults of 0.8.8, and each said here, since one said alone leaves the others as they
#: were: V2 off is the older memory on, and that memory off is V2 left on recalling nothing.
#: Merged into the home's copy of :data:`_SETTINGS` for an agent that keeps the CLI's memory out
#: (`AgentConfig.memory`); MiniMax Code reads no layer over
#: that file.
_FORGETTING: dict[str, Any] = {
    "enabled": False,
    "v2_enabled": False,
    "proactive": False,
    "v2": {"writeEnabled": False, "recallEnabled": False},
}

#: Where under its data directory its runtime keeps everything it writes as it runs.
_STATE = "v2"

#: What under :data:`_STATE` it writes along a path no link may be on: the records of what it
#: has migrated, and the sessions -- a directory a day, and one per session under that.
_MIGRATED = "migration"
_SESSIONS = "sessions"

#: What under :data:`_MIGRATED` holds a file for each migration that is done.
_RECEIPTS = "manifests"

#: What under :data:`_STATE` it reaches only through its database, and so through a link: the
#: databases a session is resumed out of. Made where the link leads where it is not there yet,
#: so that the first turn's lands there rather than in a home that goes with the turn.
_DATABASES = "sqlite"

#: What its migration lock is called, and what it names the lock taken to reclaim a stale one:
#: taken in the home a turn starts in and let go as it ends, so never copied into it.
_LOCKS = ("migration.lock", "migration.lock.reclaim")

#: What it notes of the layout of its databases, which it neither reads nor writes through a link.
_LAYOUT = f"{_STATE}/{_MIGRATED}/layout-receipt.json"

#: The status a tool call is stated at once it has finished, as the CLI numbers them: `2` for
#: one that succeeded and `3` for one that failed. The earlier ones are the call being written,
#: queued and running.
_DONE = (2, 3)


def _about(given: object) -> str:
    """What a tool was called with, as the one line a row of a transcript has room for.

    Args:
      given: The tool call's input, as MiniMax Code stated it.

    Returns:
      The first thing in it that is words -- the command, the path, the description -- or "".
    """
    if not isinstance(given, dict):
        return ""
    return next(
        (
            str(value)
            for value in cast("dict[str, Any]", given).values()
            if isinstance(value, str) and value.strip()
        ),
        "",
    )


def _named(said: object) -> str:
    """A model as a `model.replaced` line names one: `provider/id`, or "" for none it names."""
    if not isinstance(said, dict):
        return ""
    model = cast("dict[str, Any]", said)
    if not model.get("modelId"):
        return ""
    if not model.get("providerId"):
        return str(model["modelId"])
    return f"{model['providerId']}/{model['modelId']}"


def _replaced(said: dict[str, Any]) -> Iterator[Event]:
    """What a `model.replaced` line comes to: a notice of which model answered instead.

    Args:
      said: The line, as read: `requestedModel` and `actualModel`, and why, as `reason`.

    Yields:
      One notice, or nothing for a line that does not name both models.
    """
    asked, ran = _named(said.get("requestedModel")), _named(said.get("actualModel"))
    if not asked or not ran or asked == ran:
        return
    bare = "/" not in asked or "/" not in ran
    if bare and asked.rpartition("/")[2] == ran.rpartition("/")[2]:
        return  # one of them named without its provider, and the same model
    why = str(said.get("reason") or "").replace("_", " ")
    yield Event(
        kind="notice",
        text=f"{_COMMAND} ran {ran} instead of {asked}" + (f" ({why})" if why else ""),
    )


def _offered(model: str, account: str) -> tuple[str, ...] | None:
    """The rungs one model is offered at on this account, as its catalogue last said.

    Args:
      model: The model, as `provider/id`.
      account: The account, by the name its provider was made under, or "" for the CLI as
        whoever is at this machine already runs it.

    Returns:
      Its rungs, hardest first, and None for a model the catalogue says nothing about -- one
      nobody has asked this account about yet, or one kept where it cannot be read -- which is
      a turn MiniMax Code answers for itself rather than one to refuse here.
    """
    try:
        listed = models.offered(_COMMAND, account)
    except (OSError, ValueError):
        return None
    return next((one.efforts for one in listed if one.name == model), None)


def taken(model: str, effort: str, account: str) -> None:
    """Refuses a rung this account's catalogue says the model has not got.

    Args:
      model: The model, as `provider/id`.
      effort: The rung, or "" for none.
      account: The account the turn runs as.

    Raises:
      Unserved: If the catalogue lists the model and not at that rung. A model listed at no
        rung at all is one MiniMax Code refuses any `--effort` for, which is most of its own.
    """
    if not effort or effort == AUTO or not model:
        return
    rungs = _offered(model, account)
    if rungs is None or effort in rungs:
        return
    runs = (
        ", ".join(rungs) if rungs else "at no rung at all: its effort is written `auto`"
    )
    raise Unserved(f"{_COMMAND} runs {model} {runs}, not at {effort!r}")


def _folder(ident: str) -> str:
    """What the directory of the session `ident` is named after: `session_` and its id."""
    encoded = base64.urlsafe_b64encode(ident.encode()).decode().rstrip("=")
    return f"session_{encoded}"


def _refused(said: str) -> Unrecoverable:
    """What no turn is started over, however often it is tried."""
    return Unrecoverable(1, [_COMMAND], "", f"{_COMMAND}: {said}")


def _plugged(theirs: str | bytes | None, servers: Mapping[str, Any]) -> str:
    """The user's `mcp.json` with the flow's callbacks in it, as a home has it.

    The server wins for its own name and nothing of the user's is dropped: their servers stay
    beside it, and so does anything else their file says. Checked against the bundle of
    MiniMax Code 0.8.7, which reads `mcp.json` in its data directory -- the virtual home, as
    `MINIMAX_DATA_DIR` names it -- as `mcpServers`, each a stdio server where it names a
    `command`, merged under a workspace's `.mcp.json` and the servers an ACP client sends.

    Args:
      theirs: What the user's says, or None for a user with no file of their own.
      servers: The entries :meth:`~hmz.harnessdrivers.engine.Toolbox.config` makes.

    Raises:
      Unrecoverable: If the user's file is there and is not a JSON object whose
        `mcpServers` is one. Refused rather than written over: MiniMax Code would read
        none of the servers in it, and a turn run without the tools a flow offered is a
        flow that does not do what it says.
    """
    try:
        raw: object = {} if theirs is None else json.loads(theirs)
    except ValueError as unread:
        raise _refused(
            f"the user's {_SERVERS} cannot be read as JSON ({unread}), so the "
            "flow's own tools cannot be added to a copy of it"
        ) from unread
    held = cast("dict[str, Any]", raw) if isinstance(raw, dict) else None
    named: object = {} if held is None else held.get("mcpServers") or {}
    if held is None or not isinstance(named, dict):
        raise _refused(
            f"the user's {_SERVERS} is not a JSON object with an object of "
            "mcpServers, so the flow's own tools cannot be added to a copy of it"
        )
    held["mcpServers"] = {**cast("dict[str, Any]", named), **servers}
    return json.dumps(held, indent=2)


class _Settings(CoreLoader):
    """A `config.yaml` as MiniMax Code's js-yaml reads one, merge keys and all.

    YAML 1.2's core schema, as dsh's runtime reads it too, and a `<<` key merging the mappings
    it names into its own.
    """


def _mapping(loader: yaml.SafeLoader, node: yaml.MappingNode) -> dict[Any, Any]:
    """A mapping, with what a `<<` in it names merged in under what it says itself."""
    return loader.construct_mapping(node, deep=True)


_Settings.yaml_implicit_resolvers = {
    first: list(said) for first, said in CoreLoader.yaml_implicit_resolvers.items()
}
_Settings.yaml_implicit_resolvers.setdefault("<", []).append(
    ("tag:yaml.org,2002:merge", re.compile(r"^(?:<<)$"))
)
_Settings.add_constructor("tag:yaml.org,2002:map", _mapping)


def _forgotten(theirs: str | bytes | None) -> str:
    """The user's `config.yaml` with its memory said off, as a home has it.

    Over what their file says of memory rather than in place of it: only :data:`_FORGETTING`'s
    keys are the run's, and the rest of their file says what it said, read as MiniMax Code
    reads it (:class:`_Settings`): an `off` or a `yes` of theirs is a word there and stays
    one, written back quoted, and what a `<<` merged in is written out where it was merged.

    Args:
      theirs: What the user's says, or None for a user with no file of their own.

    Raises:
      Unrecoverable: If the user's file is there and is not a YAML mapping, whose memory a
        copy could not say off -- refused rather than written over.
    """
    try:
        said = theirs.decode() if isinstance(theirs, bytes) else theirs or ""
        loaded: object = yaml.load(said, Loader=_Settings)  # noqa: S506 -- SafeLoader with YAML 1.2's scalars
        raw: object = {} if loaded is None else loaded
    except (UnicodeError, yaml.YAMLError):
        raw = None
    if not isinstance(raw, dict):
        raise _refused(
            f"the user's {_SETTINGS} is not a YAML mapping, so its memory "
            "cannot be said off in a copy of it; fix that file"
        )
    held = cast("dict[str, Any]", raw)
    named: object = held.get("memory")
    memory = cast("dict[str, Any]", named) if isinstance(named, dict) else {}
    v2: object = memory.get("v2")
    nested = cast("dict[str, Any]", v2) if isinstance(v2, dict) else {}
    held["memory"] = memory | _FORGETTING | {"v2": nested | _FORGETTING["v2"]}
    return yaml.safe_dump(held, sort_keys=False)


#: The same of a copy of this driver, which has the engine build its CLI's home.
_plugs = rewriting(
    "mcode:servers", _SERVERS, lambda text, given, _at: _plugged(text, given["servers"])
)
_forgets = rewriting(
    "mcode:memory", _SETTINGS, lambda text, _given, _at: _forgotten(text)
)


def _registration() -> Path | None:
    """The managed installation's PID directory, never a path supplied by its marker."""
    prefix = Path.home() / ".minimax-code"
    command = program(_COMMAND)
    if not command or Path(command) != prefix / "bin" / _COMMAND:
        return None
    active = prefix / ".mcode-active"
    try:
        with os.fdopen(opened(prefix / "install.json"), encoding="utf-8") as marker:
            raw: object = json.load(marker)
        if not isinstance(raw, dict):
            return None
        install = cast("dict[str, object]", raw)
        if not (
            install.get("updateOwner") == "npm-prefix"
            and install.get("packageName") == "@minimax-ai/code"
            and install.get("prefix") == str(prefix)
        ):
            return None
        # Make the first registration directory as privately as mcode would, holding
        # the prefix throughout. Never grant a link or create a missing installation.
        parent = straight(str(prefix))
        try:
            with contextlib.suppress(FileExistsError):
                os.mkdir(active.name, mode=0o700, dir_fd=parent)
        finally:
            os.close(parent)
        os.close(straight(str(active)))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as why:
        raise Unrecoverable(
            1, [_COMMAND], "", f"mcode: unsafe {active}: {why}"
        ) from why
    return active


class MiniMaxCodeSession(CommandSessionBase):
    """A MiniMax Code session, carried on by the id its first turn was given.

    The id is minted as `mcode exec` opens the session and stated on the first line it writes,
    so it is read back out of the turn that opened it and handed to every turn after.
    """

    #: What it writes on stdout is the turn as events rather than the agent talking.
    protocol: ClassVar[bool] = True

    #: `--output-schema` holds the answer to a shape, and fails the turn where it does not
    #: fit, rather than asking the model nicely in the prompt.
    shapes: ClassVar[bool] = True

    #: The flow's callbacks reach it as a server of the virtual home's `mcp.json`
    #: (:func:`_plugged`), read again by every turn, which is a run of its own.
    takes_tools: ClassVar[bool] = True

    def __init__(
        self, agent: AgentBase, cwd: str | os.PathLike[str] | None = None
    ) -> None:
        """Initializes a session that has run no turn yet.

        Args:
          agent: The agent whose config every turn of this session runs at.
          cwd: The directory this conversation works in, as for `SessionBase`.
        """
        super().__init__(agent, cwd)
        #: What the agent has said so far in the turn now running, and what went wrong with it
        #: if anything did. Each message is stated whole once it is done.
        self._said: list[str] = []
        self._failed: str | None = None
        #: The answer as a shape, where one was asked for: the result carries it parsed, and
        #: it is what the turn answers with rather than the words it came in.
        self._shaped: str | None = None
        #: Which tool calls have been shown, a call being stated at every status it passes
        #: through and a row per status being a transcript of statuses.
        self._shown: set[str] = set()
        #: What the turn now running has cost, and which model it says it ran on. Stated once,
        #: on the line the turn ends on.
        self._spent = 0
        self._costing = Usage()
        self._ran = ""

    def _turn(self, prompt: str) -> tuple[list[str], str | None]:
        """Builds the `mcode exec` one turn is.

        Args:
          prompt: The input prompt for this turn.

        Returns:
          The command, and the prompt to write to its stdin: `--input -` reads it from
          there, which keeps a prompt that opens with a dash a prompt and one longer than a
          command line may be a prompt at all.
        """
        self._said, self._failed, self._shaped, self._shown = [], None, None, set()
        self._spent, self._costing, self._ran = 0, Usage(), ""
        configured = self._agent.config
        taken(configured.model, self.effort, self._agent.node().name)
        argv = [
            _COMMAND,
            "exec",
            "--output-format",
            "stream-json",
            "--input",
            "-",
            _DIRECT,
            # The workspace is a session's rather than a run's, and a session carried on is
            # refused one it was not opened in -- so it is said, not left to the directory
            # the command happens to start in. Said as the directory on the machine `mcode`
            # runs on: work on another machine is worked on here in its copy, and the far
            # path is one this machine may not have at all.
            "--cwd",
            self._workspace(),
            *(_GRANTED if writes(self._agent) is not None else ()),
        ]
        if configured.model:
            argv += ["--model", configured.model]
        if self.effort:
            argv += ["--effort", self.effort]
        if (schema := self._shaping) is not None:
            # Held closed and with every property required, as the strict structured output
            # it asks its models for has to be.
            argv += [
                "--output-schema",
                json.dumps(strict(schema.model_json_schema())),
            ]
        if self._id is not None:
            argv += ["--session", self._id]
        return argv, prompt

    def _spawning(self, argv: list[str]) -> tuple[Any, dict[str, str] | None, Any]:
        """One turn, in a home of its own: on a Mac with a sign-in, in the user's.

        0.9.2 rejects a linked auth directory and keys its Keychain account by that
        directory's path. A copy would lose both the account and the refresh lock. So there
        only the turn's config is moved, and named to it; the CLI already owns its sessions
        locally, without a supervisor.
        """
        auth = self._signed()
        if auth is not None and (self._agent.toolbox.offered() or self._carrying()):
            # Neither mcp.json nor skills can be moved with --config. Never silently
            # omit a flow's tools or install them into the user's own account.
            raise _refused(
                "a local macOS sign-in cannot isolate flow tools or skills; "
                "use an API-key account in a separate data directory"
            )
        if self._agent.owned is None:
            return self._spawns(argv, auth)
        home = self._agent.housed(self._edits() if auth is None else self._configured())
        assert home is not None  # noqa: S101 -- something is asked of it
        try:
            environ = self._environ()
            if auth is not None:
                argv = [*argv, "--config", f"{home.at}/{_SETTINGS}"]
                # Said though it is the home the CLI has anyway, so an inherited profile
                # cannot select a different account after the directory was checked.
                environ = {
                    **(os.environ if environ is None else environ),
                    PROFILE.home_var: str(auth.parent),
                }
            elif not self._answers():
                self._brings(home)
            launch = self._agent.spawned(argv, home=home, **self._starts_in(home.at))
        except BaseException:
            with contextlib.suppress(OSError):
                home.drop()
            raise
        return launch, environ, home

    def _spawns(
        self, argv: list[str], auth: Path | None
    ) -> tuple[Any, dict[str, str] | None, Any]:
        """The same of a copy of this driver, which starts its CLI itself."""
        if auth is None:
            return super()._spawning(argv)
        merges = [explicit()]
        if not self._agent.config.memory:
            merges.append(_forgets(None))
        home: Any = self._agent.homed((), merges)
        assert home is not None  # noqa: S101 -- local, with an explicit config
        try:
            home = replace(home, sets=((PROFILE.home_var, str(home.real)),))
            command = [*argv, "--config", str(home.at / _SETTINGS)]
            launch = self._agent.spawned(command, self.cwd, home)
            return launch, home.environ(self._environ()), home
        except BaseException:
            home.drop()
            raise

    def _signed(self) -> Path | None:
        """The directory of a sign-in that is to stay where it is, or None where none is.

        Raises:
          Unrecoverable: It is a link, or is reached through one.
        """
        if sys.platform != "darwin" or self._agent.works_afar:
            return None
        auth = Path(self._home()) / "auth"
        try:
            os.close(straight(str(auth)))
        except FileNotFoundError:
            return None
        except OSError as why:
            raise _refused(f"unsafe {auth}: {why}") from why
        return auth

    def _home(self) -> str:
        """The user's own data directory, or the account's where that has one."""
        runs = self._agent.runs
        if runs is None or runs.home is None:
            return str(PROFILE.directory(self._environ()))
        return runs.home

    def _is_kept(self) -> bool:
        """Whether the run keeps its sessions, whose paths are then answered from there."""
        runs = self._agent.runs
        return runs is not None and runs.answers and runs.kept != runs.home

    def _answers(self) -> bool:
        """Whether a path that its CLI opens can be answered with another."""
        runs = self._agent.runs
        return runs is not None and runs.answers

    def _brings(self, home: Any) -> None:
        """Has what no link may lead to copied into the home of a turn, as the agent may read it.

        What is copied into a home as that is built does not go back. So this is beside that:
        the note of the layout, and the directory of the session that the turn carries on. Of
        what the turn then changes all goes back, and nothing of what it did not.

        Raises:
          Unrecoverable: It could not all be.
        """
        whence = Path(self._home())
        found = [whence / _LAYOUT]
        if self._id is not None:
            found += whence.glob(f"{_STATE}/{_SESSIONS}/*/*/*/*-{_folder(self._id)}")
        for one in found:
            name = str(one.relative_to(whence))
            try:
                if one.exists() and not os.path.lexists(f"{home.at}/{name}"):
                    takes_in(self._agent, str(one), home.at, name)
            except OSError as why:
                said = f"{name} cannot be taken in as the agent may read it: {why}"
                raise _refused(said) from why

    def _edits(self) -> Edits:
        """What is asked of the home each turn is started in.

        MiniMax Code refuses to start on a data directory whose `v2` is a link, and to write a
        record of a migration or anything of a session along a path with a link on it -- checked
        against 0.7.9 and 0.8.7, which stop a turn with `Unsafe migration lock symlink path`. So
        `v2` is a directory of the home's own: what the CLI reaches only through its database is
        linked, as the rest of the home is; the records of what it has migrated are, in a
        directory of the home's own with none of the locks, each turn taking its own; and the
        sessions are a directory a day of the home's own. What is new or changed there goes back
        as the home closes, so that nothing is migrated twice.

        Where a path can be answered with another, the sessions are where they are kept all the
        same (:meth:`_starts_in`). Where none can, each is a link but the one the turn carries
        on, which is left out: :meth:`_brings` copies it in.

        Beside that, the flow's callbacks, where any are offered -- asked of the agent's toolbox
        as each turn is started, so a turn after the flow changed what it offers is told what it
        offers now -- and its memory said off, for an agent that keeps the CLI's memory out.
        """
        agent = self._agent
        box = agent.toolbox
        servers: dict[str, Any] = {}
        reads: tuple[str, ...] = ()
        if box.offered():
            servers, reads = box.config()["mcpServers"], (_SERVERS,)
        if not agent.config.memory:
            reads = (*reads, _SETTINGS)
        sessions, migrated = f"{_STATE}/{_SESSIONS}", f"{_STATE}/{_MIGRATED}"
        own = [_STATE, sessions, migrated, f"{migrated}/{_RECEIPTS}"]
        without = [f"{migrated}/{lock}" for lock in _LOCKS]
        if not self._answers():
            days = [f"{sessions}{'/*' * deep}" for deep in (1, 2, 3)]
            own += days
            without.append(_LAYOUT)
            if self._id is not None:
                without.append(f"{days[-1]}/*-{_folder(self._id)}")

        def files(read: Mapping[str, str | None]) -> dict[str, str]:
            says: dict[str, str] = {}
            if _SERVERS in read:
                says[_SERVERS] = _plugged(read[_SERVERS], servers)
            if _SETTINGS in read:
                says[_SETTINGS] = _forgotten(read[_SETTINGS])
            return says

        return Edits(
            reads=reads,
            files=files,
            without=tuple(without),
            own=tuple((path, True) for path in own),
            makes=(migrated, *(() if self._is_kept() else (f"{_STATE}/{_DATABASES}",))),
        )

    def _configured(self) -> Edits:
        """What is asked of a home that is a `config.yaml` alone, which must be there."""
        forgets = not self._agent.config.memory

        def files(read: Mapping[str, str | None]) -> dict[str, str]:
            theirs = read[_SETTINGS]
            if forgets:
                return {_SETTINGS: _forgotten(theirs)}
            return {_SETTINGS: "{}\n"} if theirs is None else {}

        return Edits(bare=True, reads=(_SETTINGS,), rewrites=(_SETTINGS,), files=files)

    def _starts_in(self, at: str | None) -> dict[str, Any]:
        """What else a turn is started with, in the home at `at`.

        MiniMax Code locks its whole data directory as it starts, by making a directory of the
        same name with `.lock` on the end -- beside the home rather than inside it, which is a
        directory of the user's home and not one a fence lets be written unless the whole home
        may be. So for a fenced turn the lock is answered: beside where the run keeps the
        sessions, or in that home where it keeps none, for all such turns to take the same one --
        unless nothing can be answered here, where it is left to the CLI.

        And a managed installation on a Mac registers each process of it, in a directory of the
        installation that its fence lets be written.
        """
        agent, runs, permit = self._agent, self._agent.runs, self._agent.permit
        assert runs is not None  # noqa: S101 -- an owner says both
        assert permit is not None  # noqa: S101
        over: dict[str, Any] = {}
        answered: list[tuple[str, str]] = []
        if runs.answers and runs.home is not None:
            if at is not None:
                answered.append((f"{at}/{_LAYOUT}", f"{runs.home}/{_LAYOUT}"))
            if at is not None and not self._is_kept():
                # Its own sessions, along a path with no link on it.
                sessions = f"{_STATE}/{_SESSIONS}"
                answered.append((f"{at}/{sessions}", f"{runs.home}/{sessions}"))
            if permit.fenced:
                instead = runs.kept if self._is_kept() else runs.home
                name = f"{Path(runs.home).name}.lock"
                answered += (
                    (f"{one}.lock", f"{instead}/{name}")
                    for one in sorted({runs.home, os.path.realpath(runs.home)})
                )
        if answered:
            over["answered"] = tuple(answered)
        if sys.platform == "darwin" and permit.fenced and not agent.works_afar:
            if (active := _registration()) is not None:
                over["needs"] = {"write": [str(active)]}
        return over

    def _merges(self) -> tuple[tuple[str, str], ...]:
        """What a copy of this driver merges into the home of each turn: as :meth:`_edits`."""
        merges = [migrating({"session": self._id})]
        box = self._agent.toolbox
        if box.offered():
            merges.append(_plugs({"servers": box.config()["mcpServers"]}))
        if not self._agent.config.memory:
            merges.append(_forgets(None))
        return tuple(merges)

    def _reads(self, line: str, *, error: bool) -> Iterator[Event]:
        """Reads one line `mcode exec` wrote, as the things it says the agent did.

        Args:
          line: The line, as written.
          error: Whether it came from stderr, which is where it says why a run failed --
            kept for a failed turn's diagnostic and shown nowhere.

        Yields:
          What it said, which is nothing for a line saying nothing worth showing.
        """
        if error:
            return
        try:
            loaded: object = json.loads(line)
        except json.JSONDecodeError:
            return  # not ours: the protocol is JSON and nothing else
        if not isinstance(loaded, dict):
            return
        said = cast("dict[str, Any]", loaded)
        kind = str(said.get("type") or "")
        if kind == "exec.started" and said.get("sessionId"):
            # Noted, not taken: this is the first line out, said before anything can go
            # wrong, and a session is only opened by a turn that lands in it. But the run's
            # from here, whose log this is from its first line whether or not the turn lands.
            if self._id is None:
                self._tells(str(said["sessionId"]))
        elif kind in ("item.started", "item.updated", "item.completed"):
            item = cast("dict[str, Any]", said.get("item") or {})
            yield from self._item(item, done=kind == "item.completed")
        elif kind == "turn.completed":
            self._counts(cast("dict[str, Any]", said.get("usage") or {}))
            ran = cast("dict[str, Any]", said.get("model") or {})
            if ran.get("providerId") and ran.get("modelId"):
                self._ran = f"{ran['providerId']}/{ran['modelId']}"
        elif kind == "model.replaced":
            # Said after the turn, when what answered is not the model it was asked for: the
            # runtime fell back or chose another. The cost is the one that ran's, off
            # `turn.completed` or else off this; this is told so the substitution is not silent.
            if not self._ran:
                self._ran = _named(said.get("actualModel"))
            yield from _replaced(said)
        elif kind == "turn.failed":
            error_ = cast("dict[str, Any]", said.get("error") or {})
            self._failed = str(error_.get("message") or said.get("status") or "failed")
        elif kind == "exec.completed":
            result = cast("dict[str, Any]", said.get("result") or {})
            if result.get("status") != "succeeded":
                error_ = cast("dict[str, Any]", result.get("error") or {})
                self._failed = self._failed or str(
                    error_.get("message") or result.get("status") or "failed"
                )
            elif (output := result.get("output")) is not None and self._shaping:
                # A shape, parsed already: what the turn answers with is the object, and
                # the words it was written in are the same object as text.
                self._shaped = output if isinstance(output, str) else json.dumps(output)

    def _item(self, item: dict[str, Any], *, done: bool) -> Iterator[Event]:
        """One thing a turn did, said once and whole.

        A message and a piece of reasoning are stated a piece at a time as they are written
        and then whole when they are done, so only the whole is said: a watcher is told
        utterances, not the fragments they arrived in. A tool call is stated at each status
        it passes through, and is said once, as soon as what it was called with is known.

        Args:
          item: The item, as stated.
          done: Whether this is the line saying it is finished.

        Yields:
          What it comes to, which is nothing for a statement that says nothing new.
        """
        kind = item.get("type")
        if kind in ("agent_message", "reasoning"):
            words = str(item.get("content") or "")
            if not done or not words.strip():
                return
            if kind == "agent_message":
                self._said.append(words)
                yield Event(kind="text", text=words)
            else:
                yield Event(kind="reasoning", text=words)
            return
        if kind != "tool_call":
            return
        call = cast("dict[str, Any]", item.get("toolCall") or {})
        marked = str(call.get("id") or item.get("id") or "")
        named = str(call.get("name") or "tool")
        about = _about(call.get("input"))
        ending = done or call.get("status") in _DONE
        if marked not in self._shown and ("input" in call or ending):
            self._shown.add(marked)
            if named.lower() in _SUBAGENTS:
                # A fleet of its own rather than another tool: what is under this turn is
                # agents, and whatever is watching draws them as agents.
                yield Event(
                    kind="subagent",
                    text=f"{named} {about}".strip()[:_ROOM],
                    whose=marked,
                )
            else:
                yield Event(kind="tool", text=f"{named} {about}".strip()[:_ROOM])
        if done and named.lower() in _SUBAGENTS:
            yield Event(
                kind="subagent-ends",
                text=f"{named} {about}".strip()[:_ROOM],
                whose=marked,
            )

    def _counts(self, usage: dict[str, Any]) -> None:
        """Takes what the turn cost, off the line it ends on.

        Args:
          usage: The `usage` object, as read, which is empty for a turn whose model said
            nothing about what it spent.
        """
        counted = Usage(
            {
                kind: float(usage.get(named) or 0)
                for kind, named in _KINDS.items()
                if usage.get(named)
            }
        )
        if not counted.total:
            return
        self._spent += int(counted.total)
        self._costing = self._costing + counted
        self._spends(counted)

    def _result(self, transcript: str) -> Event:
        """The turn's answer, out of the lines it wrote.

        Args:
          transcript: The whole of stdout, already read line by line.

        Returns:
          The `result` the turn ends on.

        Raises:
          subprocess.CalledProcessError: If the turn failed. It says so on the lines it ends
            on as well as in its exit status, and a loop fed that as an answer would be
            running on it as the work of the turn.
        """
        said = "".join(self._said) if self._shaped is None else self._shaped
        if self._failed is not None:
            raise Failed(1, [_COMMAND], said, self._failed)
        if not transcript.strip():
            raise Failed(1, [_COMMAND], "", f"{_COMMAND} said nothing at all")
        configured = self._agent.config.model
        model = self._ran or configured
        return Event(
            kind="result",
            text=said.strip(),
            tokens={model: self._spent} if self._spent > 0 else {},
            spent=self._costing,
        )

    def _read_session_id(self, transcript: str) -> str:
        """Reads back the session `mcode exec` opened, which every line it wrote names.

        Args:
          transcript: Everything the turn printed.

        Returns:
          The session's id.

        Raises:
          ValueError: If nothing the turn wrote names one, which is a turn that landed
            somewhere nobody can find again.
        """
        for line in transcript.splitlines():
            try:
                said: object = json.loads(line)
            except ValueError:
                continue
            if isinstance(said, dict) and (
                named := cast("dict[str, Any]", said).get("sessionId")
            ):
                return str(named)
        raise ValueError(f"{_COMMAND} named no session")


@dataclass(frozen=True, kw_only=True)
class MiniMaxCodeAgentConfig(AgentConfig):
    """What MiniMax Code is configured with: the common settings, and nothing of its own.

    The model is written as MiniMax Code writes it, `provider/id` -- `minimax/MiniMax-M3` for
    its own, `custom_provider:NAME/ID` for one added to it -- and left empty for whichever model
    its configuration makes the default. The effort is a rung its catalogue lists for that
    model, or `auto` for the many that take none.
    """


class MiniMaxCodeAgent(AgentBase):
    """MiniMax Code, driven through its own command line, one run per turn.

    Held from outside alone, on every machine: `native` is asked of no owner, as the CLI has no
    sandbox (see the module). Each turn is started in a home of its own that is given directories
    and copies, which none on another machine can be, so its owner is to run it on this one: a
    session whose CLI is to run on another is refused as it opens.
    """

    #: What the `usage` on the line a turn ends on counts: the input, the output, and the cache
    #: read and written to -- four figures, the input already net of the other two.
    counts: ClassVar[frozenset[str]] = frozenset(_KINDS)

    #: Every moment a turn passes through, and the two about a fleet: its stream says when a
    #: turn starts an agent of its own and when that one has come back.
    moments: ClassVar[frozenset[Moment]] = EVERYWHERE | SUBAGENTS

    #: Its memory is said off in the virtual home's `config.yaml` (:func:`_forgotten`),
    #: which a home built on another machine is built without.
    forgets_afar: ClassVar[bool] = False

    def _serves(self, config: AgentConfig) -> None:
        """Refuses a config this backend cannot express, this account's catalogue too.

        Args:
          config: What the agent is to run at.

        Raises:
          Unserved: For what the base class refuses, for a rung the catalogue this account
            last gave says the model has not got.
        """
        super()._serves(config)
        taken(config.model, config.effort, config.provider)

    def refuses(self, fence: Any) -> str:
        """Every fence that cuts the network, wherever MiniMax Code would run.

        Asked of the fence as it was written, because the hosts a cut network still lets
        through are where its web search runs: see the module.

        Args:
          fence: The fence this agent would be held to.

        Returns:
          Why, where the fence cuts the network; "" otherwise.
        """
        if fence.online:
            return ""
        return (
            f"{_COMMAND}: this permission cuts the network, and {_COMMAND}'s web search "
            "runs on MiniMax's own service, through the same hosts as its model, where "
            "nothing here can take it away; grant it network=True to use "
            f"{_COMMAND}"
        )

    def virtual(
        self,
        skills: Iterable[Loaded] | None = None,
        merges: Iterable[tuple[str, str]] = (),
    ) -> Any:
        """A config-only home has no credential links, session copies or writeback."""
        spec: Any = super().virtual(skills, merges)
        if spec is None or explicit() not in spec.merges:
            return spec
        return replace(spec, private=("*",), made=(), lodges="", rewrites=(_SETTINGS,))

    def _locks(self) -> Path:
        """Where a fenced turn takes the lock beside its home instead, which its fence writes.

        Beside where this agent's sessions are kept, and for one no run drives -- which keeps
        none of its own -- in this machine's own directory: a lock is held only while a turn
        runs, and nothing of it outlives the machine it was taken on.
        """
        keeps = self.keeps
        if keeps is None:
            from hmz.harnessdrivers._shared.host import places

            return places.machine() / _COMMAND
        return keeps / _COMMAND

    def fenced(self) -> Any:
        """The fence, with the directory a fenced turn takes its lock in to write.

        Returns:
          The fence, or None for an agent nobody said one for.
        """
        fence: Any = super().fenced()
        if fence is None:
            return fence
        if self.keeps is None:
            fence = fence.granting(write=[self._locks()])
        if sys.platform == "darwin" and self.config.machine is None and not fence.open:
            if (active := _registration()) is not None:
                fence = fence.granting(write=[active])
        return fence

    def _keeping_swaps(self) -> tuple[tuple[str, str], ...]:
        """Where its sessions are kept, and where a fenced turn takes the lock beside its home.

        MiniMax Code locks its whole data directory as it starts, by making a directory of the
        same name with `.lock` on the end -- beside the home rather than inside it, which is a
        directory of the user's home and not one a fence lets be written unless the whole home
        may be. Landlock cannot grant one name inside a directory without granting the
        directory, so the lock is answered by a supervisor from :meth:`_locks`, which every
        fence of it lets be written: every fenced turn of it takes the same lock. So too where
        no session is kept -- `sessions_in_epic = false`, or an agent no run drives -- since the
        directory is made before a fenced turn is spawned whether or not a session is kept in
        it, and the lock is then all that is ever in it, the CLI taking it away again as it
        exits.

        Returns:
          The kept sessions' pairs, and for a fenced turn the lock's under both spellings of
          the home where it is reached through a link -- unless the turn is run here, keeps
          no session, and this machine cannot supervise one, where it is left to the CLI.
        """
        kept = super()._keeping_swaps()
        fence = self._config.fence
        if fence is None or fence.open:
            return kept
        from hmz.harnessdrivers.engine import named

        if not kept and self._config.machine is None and not answers():
            return kept
        profile = named(self.backend)
        assert profile is not None  # noqa: S101 -- mcode's profile is always there
        home = profile.directory(self._environ())
        instead = str(self._locks() / f"{home.name}.lock")
        spellings = {str(home), os.path.realpath(home)}
        return (*kept, *((f"{one}.lock", instead) for one in sorted(spellings)))

    @classmethod
    def has(cls, at: Path, session_id: str) -> bool:
        """Whether there is a directory for it, which its id names encoded."""
        return any(at.glob(f"v2/sessions/*/*/*/*-{_folder(session_id)}"))

    def new(self, cwd: str | os.PathLike[str] | None = None) -> MiniMaxCodeSession:
        """Opens a new MiniMax Code session, in the directory it is given or in this one.

        Raises:
          NotImplementedError: Its owner runs the CLI on another machine than this.
        """
        stays(self)
        return MiniMaxCodeSession(self, cwd)
