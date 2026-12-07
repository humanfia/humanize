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

import hashlib
import json
import os
import subprocess
import threading
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar, cast

from hmz.coganchor import models
from hmz.coganchor.backends import AUTO
from hmz.coganchor.homes import merged, merger

from .base import AgentBase, CommandSessionBase
from .config import AgentConfig, Unfenced, Unserved
from .event import Event, Failed, Unrecoverable, Usage
from .hooks import EVERYWHERE, SUBAGENTS, Moment

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator
    from pathlib import Path

    from hmz.coganchor.fence import Fence
    from hmz.coganchor.homes import Home

    from .skills import Loaded

#: What the CLI is installed as.
_COMMAND = "mcode"

#: What a fenced turn is run at, as `--permission`: `full`, which asks nothing and leaves the
#: fence to hold the grant, rather than failing a turn on a question nobody is there to answer.
#: An agent with no fence is given no flag at all. See the module.
#:
#: Nothing can forbid it, so nothing is read for it first: `--permission` outranks the
#: `permissionMode` of a `config.yaml`, and MiniMax Code reads no managed or system one.
_GRANTED = ("--permission", "full")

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

#: What a provider added to it is asked for by, in front of the name it was added under, and
#: the variable `mcode provider add` reads the key out of -- the gateway ways' own.
_CUSTOM = "custom_provider:"
_KEY = "MCODE_PROVIDER_API_KEY"

#: The file in its data directory the MCP servers a person adds are read out of, every turn.
_SERVERS = "mcp.json"

#: How long `mcode provider` is given to change its configuration, which asks nobody anything.
_CONFIGURING = 120.0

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


@merger
def _plugged(home: Path, given: dict[str, Any]) -> None:
    """Merges the flow's callbacks into a virtual home's copy of the user's `mcp.json`.

    The server wins for its own name and nothing of the user's is dropped: their servers stay
    beside it, and so does anything else their file says. Checked against the bundle of
    MiniMax Code 0.7.9, which reads `mcp.json` in its data directory -- the virtual home, as
    `MINIMAX_DATA_DIR` names it -- as `mcpServers`, each a stdio server where it names a
    `command`, merged under a workspace's `.mcp.json` and the servers an ACP client sends.

    Args:
      home: The virtual home, whose copy is not there for a user with no file of their own.
      given: `servers`, the entries :meth:`~hmz.coganchor.agents.tools.Toolbox.config`
        makes.

    Raises:
      Unrecoverable: If the user's file is there and is not a JSON object whose
        `mcpServers` is one. Refused rather than written over: MiniMax Code would read
        none of the servers in it, and a turn run without the tools a flow offered is a
        flow that does not do what it says.
    """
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
        #: Whether the turn now running asked for its model as a provider a LiteLLM gateway
        #: was added as, whose name is the gateway's port rather than anything of the model's.
        self._through = False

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
        self._through = False
        configured = self._agent.config
        taken(configured.model, self.effort, self._agent.node().name)
        argv = [
            _COMMAND,
            "exec",
            "--output-format",
            "stream-json",
            "--input",
            "-",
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
            asked = configured.model
            if isinstance(self._agent, MiniMaxCodeAgent):
                asked = self._agent.through(asked)
            self._through = asked != configured.model
            argv += ["--model", asked]
        if self.effort:
            argv += ["--effort", self.effort]
        if (schema := self._shaping) is not None:
            # Held closed and with every property required, as the strict structured output
            # it asks its models for has to be.
            from .codex import strict

            argv += [
                "--output-schema",
                json.dumps(strict(schema.model_json_schema())),
            ]
        if self._id is not None:
            argv += ["--session", self._id]
        return argv, prompt

    def _merges(self) -> tuple[tuple[str, str], ...]:
        """The flow's callbacks, for the virtual home's copy of `mcp.json`, where any are offered.

        Asked of the agent's toolbox as each turn is started, so a turn after the flow changed
        what it offers is told what it offers now; nothing, and no file written, while it
        offers nothing.
        """
        box = self._agent.toolbox
        if not box.offered():
            return ()
        return (merged(_plugged, {"servers": box.config()["mcpServers"]}),)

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
        model = configured if self._through else self._ran or configured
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

    def __init__(self, config: AgentConfig, *, name: str | None = None) -> None:
        """Initializes an agent that has added no gateway to MiniMax Code's providers yet."""
        super().__init__(config, name=name)
        #: The providers it adds for a LiteLLM gateway, by name, as the gateway's key and what
        #: follows `mcode provider add` for each, and what guards them: see :meth:`through`.
        self._added: dict[str, tuple[str, tuple[str, ...]]] = {}
        self._adding = threading.Lock()

    def _serves(self, config: AgentConfig) -> None:
        """Refuses a config this backend cannot express, this account's catalogue too.

        Args:
          config: What the agent is to run at.

        Raises:
          Unserved: For what the base class refuses, for a rung the catalogue this account
            last gave says the model has not got, and for no model at all under an account a
            LiteLLM gateway holds -- which MiniMax Code would run its own default for.
        """
        super()._serves(config)
        taken(config.model, config.effort, config.provider)
        if not config.model and config.provider:
            from hmz.coganchor import providers

            if providers.routed(providers.find(self.backend, config.provider)):
                raise Unserved(
                    f"{_COMMAND}: the {config.provider} account goes through a LiteLLM "
                    "gateway, which runs the model a turn names; name one"
                )

    def through(self, model: str) -> str:
        """What a turn asks MiniMax Code for `model` by, which through a gateway is a provider.

        MiniMax Code reads no variable for where a model is: an endpoint is a provider added
        to its `config.yaml`, which `mcode provider add` writes -- the gateway ways' own
        command. So a LiteLLM gateway is added as one for every turn asking for a model
        through it: with that one model, which is what a provider runs, and without `--use`,
        which would spend a turn of the model testing it and make it the account's default.
        Under a name of its own -- the gateway's port, and a digest of its key and the model
        -- so that nothing already there is ever replaced.

        Added to the copy of `config.yaml` in the virtual home the turn is started in
        (:meth:`homed`), never to the account's own: it goes with that home, the key the
        gateway's own beside it -- a key to a port of loopback, good while the gateway is.

        Args:
          model: The model, as the gateway names it.

        Returns:
          The model as MiniMax Code asks for it: `model` itself for an account no gateway
          holds, and `custom_provider:hmz-PORT-DIGEST/model` for one that is.
        """
        held = self.gateway
        if held is None:
            return model
        digest = hashlib.sha256(f"{held.key}\n{model}".encode()).hexdigest()[:8]
        named = f"hmz-{held.port}-{digest}"
        said = self.environment()
        with self._adding:
            self._added[named] = (
                held.key,
                (
                    "--name",
                    named,
                    "--base-url",
                    said.get("MCODE_GATEWAY_URL", held.url),
                    "--api-format",
                    said.get("MCODE_GATEWAY_FORMAT", "openai-completions"),
                    "--model",
                    model,
                    "--api-key-env",
                    _KEY,
                ),
            )
        return f"{_CUSTOM}{named}/{model}"

    def homed(
        self,
        skills: Iterable[Loaded] | None = None,
        merges: Iterable[tuple[str, str]] = (),
    ) -> Home | None:
        """The virtual home a turn starts in, with every gateway provider added to its copy.

        As every CLI's (:meth:`AgentBase.homed`), and then each provider :meth:`through` has
        named added to the copy of `config.yaml` in it -- so that what `mcode provider add`
        writes goes with the home rather than into the account's own.

        Args:
          skills: The flow's skills the turn is to carry, or None for every one.
          merges: What its session merges into it besides.

        Returns:
          The home, or None for a turn started somewhere it is not built.

        Raises:
          subprocess.CalledProcessError: If MiniMax Code would not add one.
          OSError: If it could not be built.
        """
        home = super().homed(skills, merges)
        if home is None:
            return None
        # Only the gateway's up now: one gone from its port is a provider nothing answers.
        held = self.gateway
        with self._adding:
            added = [
                one
                for one in self._added.values()
                if held is not None and one[0] == held.key
            ]
        try:
            for key, args in added:
                self._configures(home, "add", *args, key=key)
        except BaseException:
            home.drop()
            raise
        return home

    def _configures(self, home: Home, *args: str, key: str = "") -> None:
        """Runs one `mcode provider` in a virtual home of this agent's.

        Without anything the account hushes -- but not inside the fence nor under the
        gateway's variables, neither of which a change to the home's copy of `config.yaml`
        needs.

        Args:
          home: The virtual home whose `config.yaml` it changes.
          args: What follows `mcode provider`.
          key: The key `add` reads out of :data:`_KEY`.

        Raises:
          subprocess.CalledProcessError: If it fails, or does not finish in time.
        """
        from hmz.coganchor.backends import elsewhere

        hushed = self.hushed()
        env = home.environ(
            {name: value for name, value in os.environ.items() if name not in hushed}
        )
        if key:
            env[_KEY] = key
        argv = [elsewhere(_COMMAND) or _COMMAND, "provider", *args]
        try:
            done = subprocess.run(
                argv,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=_CONFIGURING,
                check=False,
                env=env,
            )
        except subprocess.TimeoutExpired as late:
            said = f"{_COMMAND} provider did not finish in {_CONFIGURING:g}s"
            raise Failed(1, argv, "", said) from late
        if done.returncode != 0:
            raise Failed(done.returncode, argv, done.stdout, done.stderr)

    def _fences(self, config: AgentConfig) -> None:
        """Refuses a fence as the base class does, and every one that cuts the network.

        Asked of the fence as it was written, because the hosts a cut network still lets
        through are where its web search runs: see the module.

        Args:
          config: What the agent is to run at.

        Raises:
          Unfenced: If the base class refuses it, or if it cuts the network.
        """
        super()._fences(config)
        if config.fence is not None and not config.fence.online:
            raise Unfenced(
                f"{_COMMAND}: this permission cuts the network, and {_COMMAND}'s web search "
                "runs on MiniMax's own service, through the same hosts as its model, where "
                "nothing here can take it away; grant it network=True to use "
                f"{_COMMAND}"
            )

    def _locks(self) -> Path:
        """Where a fenced turn takes the lock beside its home instead, which its fence writes.

        Beside where this agent's sessions are kept, and for one no run drives -- which keeps
        none of its own -- in this machine's own directory: a lock is held only while a turn
        runs, and nothing of it outlives the machine it was taken on.
        """
        keeps = self.keeps
        if keeps is None:
            from hmz import machine

            return machine() / _COMMAND
        return keeps / _COMMAND

    def fenced(self) -> Fence | None:
        """The fence, with the directory a fenced turn takes its lock in to write.

        Returns:
          The fence, or None for an agent nobody said one for.
        """
        fence = super().fenced()
        if fence is None or self.keeps is not None:
            # Where its sessions are kept is written already, the lock beside them with it.
            return fence
        return fence.granting(write=[self._locks()])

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
        from hmz.coganchor.backends import named
        from hmz.coganchor.providers.redirect import supervises

        if not kept and self._config.machine is None and not supervises():
            return kept
        profile = named(self.backend)
        assert profile is not None  # noqa: S101 -- mcode's profile is always there
        home = profile.directory(self._environ())
        instead = str(self._locks() / f"{home.name}.lock")
        spellings = {str(home), os.path.realpath(home)}
        return (*kept, *((f"{one}.lock", instead) for one in sorted(spellings)))

    def new(self, cwd: str | os.PathLike[str] | None = None) -> MiniMaxCodeSession:
        """Opens a new MiniMax Code session, in the directory it is given or in this one."""
        return MiniMaxCodeSession(self, cwd)
