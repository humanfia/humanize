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

from hmz.coganchor.types import accounts
from hmz.harnessdrivers._shared.host import named_merger
from hmz.harnessdrivers._shared.yamlcore import CoreLoader
from hmz.harnessdrivers.engine import (
    EVERYWHERE,
    SUBAGENTS,
    AgentBase,
    AgentConfig,
    CommandSessionBase,
    Event,
    Failed,
    Moment,
    Unrecoverable,
    Unserved,
    Usage,
    copied,
    merged,
    models,
    opened,
    program,
    strict,
    unlinked,
)

from .mcode_profile import PROFILE

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator

    from hmz.harnessdrivers.engine import Fence, Home, Loaded, Virtual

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
#: (:attr:`~hmz.coganchor.agents.config.AgentConfig.memory`); MiniMax Code reads no layer over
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

#: What under :data:`_STATE` it reaches only through its database, and so through a link: the
#: databases a session is resumed out of. Made where the link leads where it is not there yet,
#: so that the first turn's lands there rather than in a home that goes with the turn.
_DATABASES = "sqlite"

#: What its migration lock is called, and what it names the lock taken to reclaim a stale one:
#: taken in the home a turn starts in and let go as it ends, so never copied into it.
_LOCKS = ("migration.lock", "migration.lock.reclaim")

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
    if not effort or effort == accounts.AUTO or not model:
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


def _subdirectories(at: Path) -> list[Path]:
    """The directories directly in `at`, by name: each a directory there, never a link to one."""
    return sorted(one for one in at.iterdir() if one.is_dir(follow_symlinks=False))


@named_merger("mcode:state")
def _unlinked(
    home: Path,
    given: dict[str, Any],
    readable: Callable[[str], bool],
    writable: Callable[[str], bool],
) -> tuple[str, ...]:
    """Makes the runtime's state in a virtual home a directory of that home's own.

    MiniMax Code refuses to start on a data directory whose `v2` is a link, and to write a
    record of a migration or anything of a session along a path with a link on it -- checked
    against 0.7.9 and 0.8.7, which stop a turn with `Unsafe migration lock symlink path`. So
    the link the virtual home was built with is made a directory: what it reaches only through
    its database is linked, as the rest of the home is; what it has migrated is copied in, the
    lock it takes there being the turn's own; and its sessions are a directory a day of the
    home's own, every session in it a link but the one this turn carries on, which is copied in
    whole. What it writes there is written back as the home is dropped: a file at a time, each
    new or changed one, to where the link led -- the user's home, or where this agent's
    sessions are kept.

    This runs outside the agent's fence, on state its CLI changes: so only where the agent may
    read where the link leads, and what is copied in is reached and copied through no link, a
    file of it only where the agent may read it (:func:`~hmz.harnessdrivers.engine.copied`);
    the directory a day is listed only where it is one, never through a link, so a day, month
    or year that is a link is left out; and the directory of databases, where nothing is there
    yet, is made where the link leads only where the agent may write, through no link
    (:func:`~hmz.harnessdrivers.engine.unlinked`).

    Args:
      home: The virtual home, built moments ago and not yet started in.
      given: `session`, the session the turn carries on, or None for one opening a new one.
      readable: What the agent may read, judging a path where its links lead.
      writable: What it may write, judged the same way.

    Returns:
      `v2`, whose files are still the user's, where it was a link; nothing otherwise.

    Raises:
      Unrecoverable: Where the agent may not read where the link leads or a directory to be
        copied in, the directory of databases is not there and may not be made, or anything
        could not be copied -- which is no home to start the CLI in, however often it is tried.
    """
    state = home / _STATE
    if not state.is_symlink():
        return ()
    theirs = state.resolve()
    try:
        if not readable(str(theirs)):
            raise PermissionError(f"the agent may not read {theirs}")
        databases = theirs / _DATABASES
        if not databases.exists(follow_symlinks=False):
            made = str(databases)
            if not writable(made):
                raise PermissionError(f"the agent may not make {made}")
            os.close(unlinked(made, make=lambda at: at == made and writable(at)))
        state.unlink()
        state.mkdir()
        for entry in sorted(theirs.iterdir()):
            if entry.name not in (_MIGRATED, _SESSIONS):
                (state / entry.name).symlink_to(entry)
        if (theirs / _MIGRATED).is_dir():
            copied(str((theirs / _MIGRATED).resolve()), state / _MIGRATED, readable)
            for lock in _LOCKS:
                (state / _MIGRATED / lock).unlink(missing_ok=True)
        kept = theirs / _SESSIONS
        session = given.get("session")
        carried = f"-{_folder(str(session))}" if session else None
        if not kept.is_dir(follow_symlinks=False):
            return (_STATE,)
        for year in _subdirectories(kept):
            for month in _subdirectories(year):
                for day in _subdirectories(month):
                    into = state / _SESSIONS / year.name / month.name / day.name
                    into.mkdir(parents=True)
                    for one in sorted(day.iterdir()):
                        if carried is not None and one.name.endswith(carried):
                            copied(str(one.resolve()), into / one.name, readable)
                        else:
                            (into / one.name).symlink_to(one)
    except OSError as refused:
        # Before anything was started, and the same however often it is tried: never a CLI
        # that is not installed, as a spawn that raised would be taken for.
        said = (
            f"{_COMMAND}: the state its home links to cannot be taken in as the agent may "
            f"read and write it ({refused})"
        )
        raise Unrecoverable(1, [_COMMAND], "", said) from refused
    return (_STATE,)


@named_merger("mcode:servers")
def _plugged(
    home: Path,
    given: dict[str, Any],
    readable: Callable[[str], bool],
    writable: Callable[[str], bool],
) -> None:
    """Merges the flow's callbacks into a virtual home's copy of the user's `mcp.json`.

    The server wins for its own name and nothing of the user's is dropped: their servers stay
    beside it, and so does anything else their file says. Checked against the bundle of
    MiniMax Code 0.8.7, which reads `mcp.json` in its data directory -- the virtual home, as
    `MINIMAX_DATA_DIR` names it -- as `mcpServers`, each a stdio server where it names a
    `command`, merged under a workspace's `.mcp.json` and the servers an ACP client sends.

    Args:
      home: The virtual home, whose copy is not there for a user with no file of their own.
      given: `servers`, the entries :meth:`~hmz.harnessdrivers.engine.Toolbox.config`
        makes.
      readable: What the agent may read, which this merge has no need to ask.
      writable: What it may write, which it has no need to ask either.

    Raises:
      Unrecoverable: If the user's file is there and is not a JSON object whose
        `mcpServers` is one. Refused rather than written over: MiniMax Code would read
        none of the servers in it, and a turn run without the tools a flow offered is a
        flow that does not do what it says.
    """
    del readable, writable
    at = home / _SERVERS
    try:
        raw: object = json.loads(at.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raw = {}
    except (OSError, UnicodeError, ValueError) as unread:
        said = (
            f"{_COMMAND}: the user's {_SERVERS} cannot be read as JSON ({unread}), so the "
            "flow's own tools cannot be added to a copy of it"
        )
        raise Unrecoverable(1, [_COMMAND], "", said) from unread
    held = cast("dict[str, Any]", raw) if isinstance(raw, dict) else None
    theirs: object = {} if held is None else held.get("mcpServers") or {}
    if held is None or not isinstance(theirs, dict):
        said = (
            f"{_COMMAND}: the user's {_SERVERS} is not a JSON object with an object of "
            "mcpServers, so the flow's own tools cannot be added to a copy of it"
        )
        raise Unrecoverable(1, [_COMMAND], "", said)
    servers = cast("dict[str, Any]", given["servers"])
    held["mcpServers"] = {**cast("dict[str, Any]", theirs), **servers}
    at.write_text(json.dumps(held, indent=2), encoding="utf-8")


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


@named_merger("mcode:memory")
def _forgotten(
    home: Path,
    given: object,
    readable: Callable[[str], bool],
    writable: Callable[[str], bool],
) -> None:
    """Says its memory off in a virtual home's copy of the user's `config.yaml`.

    Over what their file says of memory rather than in place of it: only :data:`_FORGETTING`'s
    keys are the run's, and the rest of their file says what it said, read as MiniMax Code
    reads it (:class:`_Settings`): an `off` or a `yes` of theirs is a word there and stays
    one, written back quoted, and what a `<<` merged in is written out where it was merged.

    Args:
      home: The virtual home, whose copy is not there for a user with no file of their own.
      given: Nothing.
      readable: What the agent may read, which this merge has no need to ask.
      writable: What it may write, which it has no need to ask either.

    Raises:
      Unrecoverable: If the user's file is there and is not a YAML mapping, whose memory a
        copy could not say off -- refused rather than written over.
    """
    del given, readable, writable
    at = home / _SETTINGS
    try:
        loaded: object = yaml.load(at.read_text(encoding="utf-8"), Loader=_Settings)  # noqa: S506 -- SafeLoader with YAML 1.2's scalars
        raw: object = {} if loaded is None else loaded
    except FileNotFoundError:
        raw = {}
    except (OSError, UnicodeError, yaml.YAMLError):
        raw = None
    if not isinstance(raw, dict):
        said = (
            f"{_COMMAND}: the user's {_SETTINGS} is not a YAML mapping, so its memory "
            "cannot be said off in a copy of it; fix that file"
        )
        raise Unrecoverable(1, [_COMMAND], "", said)
    held = cast("dict[str, Any]", raw)
    theirs: object = held.get("memory")
    memory = cast("dict[str, Any]", theirs) if isinstance(theirs, dict) else {}
    v2: object = memory.get("v2")
    nested = cast("dict[str, Any]", v2) if isinstance(v2, dict) else {}
    held["memory"] = memory | _FORGETTING | {"v2": nested | _FORGETTING["v2"]}
    at.write_text(yaml.safe_dump(held, sort_keys=False), encoding="utf-8")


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
        parent = unlinked(str(prefix))
        try:
            with contextlib.suppress(FileExistsError):
                os.mkdir(active.name, mode=0o700, dir_fd=parent)
        finally:
            os.close(parent)
        os.close(unlinked(str(active)))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as why:
        raise Unrecoverable(
            1, [_COMMAND], "", f"mcode: unsafe {active}: {why}"
        ) from why
    return active


@named_merger("mcode:config")
def _explicit(
    home: Path,
    given: object,
    readable: Callable[[str], bool],
    writable: Callable[[str], bool],
) -> None:
    """An explicit config must exist, even for an account with no config.yaml yet."""
    del given, readable, writable
    settings = home / _SETTINGS
    if not settings.exists():
        settings.write_text("{}\n", encoding="utf-8")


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
            *(_GRANTED if configured.fence is not None else ()),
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

    def _spawning(
        self, argv: list[str]
    ) -> tuple[Any, dict[str, str] | None, Home | None]:
        """Keep a local Mac sign-in at its native path; move only the turn's config.

        0.9.2 rejects a linked auth directory and keys its Keychain account by that
        directory's path. A copy would lose both the account and the refresh lock.
        On macOS the CLI already owns its sessions locally, without a supervisor.
        """
        if sys.platform != "darwin" or self._agent.config.machine is not None:
            return super()._spawning(argv)
        environ = self._environ()
        auth = PROFILE.directory(environ) / "auth"
        try:
            os.close(unlinked(str(auth)))
        except FileNotFoundError:
            return super()._spawning(argv)
        except OSError as why:
            raise Unrecoverable(
                1, [_COMMAND], "", f"mcode: unsafe {auth}: {why}"
            ) from why
        if self._agent.toolbox.offered() or self._carrying():
            # Neither mcp.json nor skills can be moved with --config. Never silently
            # omit a flow's tools or install them into the user's own account.
            raise Unrecoverable(
                1,
                [_COMMAND],
                "",
                "mcode: a local macOS sign-in cannot isolate flow tools or skills; "
                "use an API-key account in a separate data directory",
            )
        merges = [merged(_explicit)]
        if not self._agent.config.memory:
            merges.append(merged(_forgotten))
        home = self._agent.homed((), merges)
        assert home is not None  # noqa: S101 -- local, with an explicit config
        try:
            # Keep the same home variable as other turns, so an inherited profile
            # cannot select a different account after the directory was checked.
            home = replace(home, sets=((PROFILE.home_var, str(home.real)),))
            command = [*argv, "--config", str(home.at / _SETTINGS)]
            launch = self._agent.spawned(command, self.cwd, home)
            return launch, home.environ(environ), home
        except BaseException:
            home.drop()
            raise

    def _merges(self) -> tuple[tuple[str, str], ...]:
        """What each turn merges into the virtual home it is started in.

        Its runtime state made the home's own (:func:`_unlinked`), with the session the turn
        carries on copied in; the flow's callbacks, for the home's copy of `mcp.json`,
        where any are offered -- asked of the agent's toolbox as each turn is started, so a
        turn after the flow changed what it offers is told what it offers now, and no file is
        written while it offers nothing; and its memory said off, for an agent that keeps the
        CLI's memory out (:func:`_forgotten`).
        """
        merges = [merged(_unlinked, {"session": self._id})]
        box = self._agent.toolbox
        if box.offered():
            merges.append(merged(_plugged, {"servers": box.config()["mcpServers"]}))
        if not self._agent.config.memory:
            merges.append(merged(_forgotten))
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
    """MiniMax Code, driven through its own command line, one run per turn."""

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

    def refuses(self, fence: Fence) -> str:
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
    ) -> Virtual | None:
        """A config-only home has no credential links, session copies or writeback."""
        spec = super().virtual(skills, merges)
        if spec is None or merged(_explicit) not in spec.merges:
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

    def fenced(self) -> Fence | None:
        """The fence, with the directory a fenced turn takes its lock in to write.

        Returns:
          The fence, or None for an agent nobody said one for.
        """
        fence = super().fenced()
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
        from hmz.harnessdrivers.engine import named, supervises

        if not kept and self._config.machine is None and not supervises():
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
        """Opens a new MiniMax Code session, in the directory it is given or in this one."""
        return MiniMaxCodeSession(self, cwd)
