"""omp: Oh My Pi, pi's fork, held open as pi is and spoken to in pi's protocol as omp spells it.

`omp --mode rpc` is pi's RPC mode carried on: one process for the session, a turn a `prompt`
written to its stdin, a word put in mid-turn a `steer`, and what the agent did the same
`message_update`s pi says it with. So what drives it is pi's driver, and what is here is where
the two part company -- most of a command line, and six things about the protocol, read off
omp's own reference (`docs/rpc.md`) as of 19.4.10:

- A turn ends on the `agent_end` that is terminal. There is no `agent_settled`: omp's own
  reference says so, and a reader waiting for one waits for ever. Nor its `aborted`: a run
  cut off is one whose last answer stopped as `aborted`, which is how omp tells it too.
- A `toolcall_start` names neither the call nor the tool. Both are on the `block` it carries
  once omp is asked for message updates as deltas (`set_event_filter`), and otherwise on the
  message so far, which pi stopped sending at 0.84.0 and an omp older than that option sends.
- A line of omp's is at most a mebibyte. Past that, protocol v1 drops fields to fit and v2
  splits the frame into `rpc_chunk`s; v2 is asked for, and the chunks put back together.
- A session is asked which one it is, as `get_state`, ahead of the first prompt, and `--resume`
  takes it back after that. omp has taken `--session-id` since 19.4.2, but an older one exits
  on it, and asking works on every one.
- What a chat may type at it is said unasked: omp has no `get_commands`, and says its slash
  commands -- its own built-ins that its RPC `prompt` runs among them -- as an
  `available_commands_update` as it comes up and whenever they change. A native `!`, `!!` and
  `/compact` are served by the same `bash` and `compact` commands as pi's.
- A flow's own callbacks are omp's host tools, and a call aborted midway is called off with a
  `host_tool_cancel`.

A driver of its own rather than a second dialect in :mod:`hmz.harnessdrivers._shared.pi.agent`
because it is a second backend: it has its own home, its own models and its own place at a
prompt, and a reader looking for what drives `omp` should find a package called that.
"""

from __future__ import annotations

import base64
import binascii
import json
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, cast

from hmz.harnessdrivers._shared.clouds import FOUNDRY, hosts
from hmz.harnessdrivers._shared.pi.agent import PiAgent, PiSession, listed
from hmz.harnessdrivers._shared.placed import is_permitted
from hmz.harnessdrivers.engine import AgentConfig, Event, serve

if TYPE_CHECKING:
    import os
    from collections.abc import Callable, Iterator, Mapping

    from hmz.harnessdrivers.engine import AgentBase

#: The command omp is installed as.
_COMMAND = "omp"

#: What tells omp where to unpack the native addons it loads. What it unpacks in its home is
#: part of its program, which a fence keeps to reading (:func:`.omp_driver.natives`); a fenced
#: turn unpacks them into a directory of its agent's own instead (`AgentBase.unpacked`).
NATIVES = "PI_NATIVES_DIR"

#: The approval mode omp is run at under any fence. omp has no sandbox, so nothing it is told
#: keeps an edit inside the workspace or a command off the network, and it has no way to be
#: started without a tool: every tool it runs, extensions' and MCP servers' included, says which
#: tier of its gate it is -- a read, a write, or something it executes -- and the gate only asks.
#: Asking is not a grant hmz may hold, and a turn waiting
#: on an approval nobody is there to give is a flow that has stopped. So whatever the fence writes,
#: omp is asked nothing and the fence holds the grant; an agent with no fence, one driven by
#: hand, is told no mode at all, leaving omp wherever its own configuration leaves it.
#:
#: Nothing can forbid it, so nothing is read for it first: `--approval-mode` is a runtime
#: override, above every layer omp reads -- the agent directory's `config.yml`, a project's,
#: `--config` -- and omp reads no managed or system layer at all.
_UNATTENDED = "yolo"

#: What the commands a new process is told before anything else are sent under: the protocol
#: version, and how message updates are said. Neither's answer is waited on -- an omp that
#: refuses either is one speaking as it always did, which this reads as well.
_FRAMING = "hmz-framing"

#: What the `get_state` asking a new process which session it opened is sent under, so that
#: its answer is told from one to a command somebody else sent.
_NAMING = "hmz-session"

#: The protocol asked for: v2, whose frames past the limit of a line are split into chunks
#: rather than having fields dropped to fit.
_PROTOCOL = 2

#: The most a frame split into chunks may come to put back together, as omp's `ready` says it
#: (`maxReassembledFrameBytes`) and its reference fixes it.
_REASSEMBLED = 64 * 1024 * 1024

#: What the `set_host_tools` putting a flow's own callbacks in front of the agent is sent
#: under, so that omp refusing it is told from its refusing anything else.
_HOSTING = "hmz-tools"

#: What a flow's callback is called in front of the agent, ahead of the name the flow gave it:
#: omp's own tools are called what a flow's may be -- a `write` of the flow's would otherwise
#: be omp's -- and opencode's are called this too.
PREFIX = "humanize_"

#: The files omp declares providers of its own in, under its home, in the order it reads them.
_MODELS = ("models.yml", "models.yaml")

#: The overlay a turn that keeps the CLI's memory out is started with
#: (`AgentConfig.memory`): every memory backend of omp's off,
#: over the agent directory's `config.yml` and a project's, which is as high as any layer it
#: reads goes but the runtime one -- where 19.7.0's RPC mode keeps memory off by itself only
#: while neither of those names a backend. A file of this package's, so the omp of such a turn
#: is one started on this machine (:attr:`OhMyPiAgent.forgets_afar`).
_FORGETTING = Path(__file__).with_name("forgetting.yml")


def _unpacked(agent: AgentBase) -> str:
    """Where a turn held away from its work unpacks its native addons, or ""."""
    if agent.runs is None:
        fence, anchor = agent.config.fence, agent.anchor
        if fence is None or fence.open or (anchor is not None and anchor.native):
            return ""
    elif agent.runs.where == "there" or not agent.runs.fenced:
        return ""
    return str(agent.unpacked())


class OhMyPiSession(PiSession):
    """An omp conversation: pi's, opened and resumed as omp opens and resumes one.

    A flow's own callbacks are omp's host tools rather than pi's extension: omp's RPC mode
    takes tools from whoever is driving it, as `set_host_tools`, and asks for each call
    back over the same pipe -- so a callback runs here with no bridge and no socket, and a
    flow offering others between two turns is told to the process already up.
    """

    #: Not asked: omp says its commands as it comes up (`available_commands_update`).
    _LIST: ClassVar[str] = ""

    def __init__(
        self, agent: PiAgent, cwd: str | os.PathLike[str] | None = None
    ) -> None:
        """Initializes a session whose process has been offered nothing yet."""
        super().__init__(agent, cwd)
        #: The names of the callbacks the process now up was last told of.
        self._hosting: tuple[str, ...] = ()
        #: Whether the process now up has been told how to frame what it says.
        self._framed = False
        #: The frame being put back together out of chunks: its id, how many chunks and bytes
        #: it said it comes to, and the chunks so far. None between frames.
        self._chunking: tuple[str, int, int, list[bytes]] | None = None
        #: The callbacks running now, by omp's id for each call, and those of them omp has
        #: called off since. Both read and written on more than one thread.
        self._serving: set[str] = set()
        self._dropped: set[str] = set()
        self._hosted = threading.Lock()

    def _command(self) -> list[str]:
        """Builds the ``omp --mode rpc`` that reads commands on stdin and says events on stdout.

        A session that has an id resumes it, and one forked from another forks it; one that
        has neither is opened fresh, and is named by what omp says it opened -- asked as its
        first prompt is written, which is the moment there is a process to ask.
        """
        config = self._turn_config
        argv = [_COMMAND, "--mode", "rpc", "--model", config.model]
        if not config.memory:
            argv += ["--config", str(self._lends(_FORGETTING))]
        self._thinking(argv)
        if self._id is not None:
            argv += ["--resume", self._id]
        else:
            # Whatever the process before this one opened is not this one's: a turn that
            # never landed may have left one, and resuming it would resume a turn that never
            # happened.
            self._named = None
            if self._forked_from is not None:
                argv += ["--fork", self._forked_from]
        if is_permitted(self._agent):
            argv += ["--approval-mode", _UNATTENDED]
        return argv

    def _state_query(self) -> str:
        if self._id is None:
            return json.dumps({"type": "get_state", "id": _NAMING}) + "\n"
        return ""

    def _stale(self) -> bool:
        return self._startup_changed()

    def _state_level(self, data: dict[str, Any]) -> str:
        # A fixed-effort model reports neither level; RPC "inherit" clears a saved override.
        return (
            data.get("configuredThinkingLevel")
            or data.get("thinkingLevel")
            or "inherit"
        )

    def _cli_level(self, level: str) -> str:
        # omp rejects `--thinking inherit` on the CLI, so apply "inherit" over RPC instead.
        return "" if level == "inherit" else level

    def _restarted(self) -> None:
        """Forgets what the last process was told of, which this one has not been."""
        super()._restarted()
        self._hosting, self._framed, self._chunking = (), False, None
        with self._hosted:
            self._serving.clear()
            self._dropped.clear()

    def _environment(self) -> Mapping[str, str]:
        """What a turn is run with, which is the provider's and nothing of pi's.

        Neither the compile cache nor the preload pi's driver puts in `NODE_OPTIONS`: omp
        reads neither, and what would read them is the programs a turn of it starts, which are
        the agent's tools rather than the agent. And, for a turn held to a fence on this
        machine, where to unpack its native addons (:data:`NATIVES`).
        """
        said = dict(super(PiSession, self)._environment())
        if unpacked := _unpacked(self._agent):
            said[NATIVES] = unpacked
        return said

    def _write(self, text: str, ticket: str = "") -> str:
        """Renders one thing to say as pi's driver does, after whatever the process must hear.

        Ahead of the first prompt a process is written, how it is to frame what it says:
        protocol v2, and message updates as deltas. omp runs commands in the order they
        arrive, after its `ready` and before the prompt behind them, so both hold for the
        whole of the turn; an omp that knows neither refuses them and speaks as it did.
        Then which session it is, asked once per process that has not said, and the flow's
        callbacks, whenever those have changed.
        """
        line = super()._write(text, ticket)
        offered = self._agent.toolbox.offered()
        # Off the very list it is told, rather than asked for again: a flow offering others
        # in between would be one whose last word omp is then never told.
        names = tuple(sorted(one.name for one in offered))
        if not ticket and names != self._hosting:
            # Ahead of a turn's prompt, which omp runs after it, and never alongside a word
            # put into a turn already running: the tools are registered before the next model
            # call. The whole set each time, which is what replaces the last.
            self._hosting = names
            tools = [
                {
                    "name": PREFIX + one.name,
                    "description": one.about,
                    "parameters": one.schema(),
                    # Shown to the model outright rather than left to be searched for.
                    "loadMode": "essential",
                }
                for one in offered
            ]
            told = {"type": "set_host_tools", "id": _HOSTING, "tools": tools}
            line = json.dumps(told) + "\n" + line
        if ticket or self._framed:
            return line
        self._framed = True
        framing = (
            {
                "type": "negotiate_protocol",
                "id": _FRAMING,
                "protocolVersion": _PROTOCOL,
            },
            # Every event, as by default, but a message update as only what changed: the
            # message so far on each would make a long answer quadratic to read, and the
            # deltas name a tool call on its start (:meth:`_reaches`).
            {
                "type": "set_event_filter",
                "id": _FRAMING,
                "events": None,
                "messageUpdates": "delta",
            },
        )
        return "".join(json.dumps(one) + "\n" for one in framing) + line

    def _read(self, line: str) -> Iterator[Event]:
        """Reads one line omp wrote, putting a frame split into chunks back together first.

        Args:
          line: The line, as written.

        Yields:
          What :meth:`_event` makes of the event on it, or of the frame its chunk finishes;
          nothing for a chunk that does not, or for a line that is not an event.
        """
        try:
            said: object = json.loads(line)
        except json.JSONDecodeError:
            return  # not ours: omp prints the odd plain line among the JSON
        if not isinstance(said, dict):
            return
        frame = cast("dict[str, Any]", said)
        if frame.get("type") != "rpc_chunk":
            yield from self._event(frame)
        elif (whole := self._chunk(frame)) is not None:
            yield from self._event(whole)

    def _chunk(self, chunk: dict[str, Any]) -> dict[str, Any] | None:
        """Takes one chunk of a frame, and the frame once it is whole.

        Checked as omp's reference asks: every chunk of one frame in order and none of
        another between them, the count and the length each says the same, no more than the
        most a frame may come to, and the whole of it UTF-8 and one JSON object. A sequence
        that breaks any of it is dropped whole -- what it was is not there to be read -- and
        one that starts in the middle of another drops that one.

        Args:
          chunk: The `rpc_chunk`, as read.

        Returns:
          The frame, once this chunk finishes it, and None until then or for one dropped.
        """
        named = str(chunk.get("chunkId") or "")
        at, count = chunk.get("index"), chunk.get("count")
        length = chunk.get("byteLength")
        if not (
            named
            and isinstance(at, int)
            and isinstance(count, int)
            and isinstance(length, int)
            and 0 <= at < count
            and 0 <= length <= _REASSEMBLED
        ):
            self._chunking = None
            return None
        if at == 0:
            self._chunking = (named, count, length, [])
        held = self._chunking
        if held is None or held[:3] != (named, count, length) or len(held[3]) != at:
            self._chunking = None
            return None
        try:
            piece = base64.b64decode(str(chunk.get("data") or ""), validate=True)
        except (binascii.Error, ValueError):
            self._chunking = None
            return None
        held[3].append(piece)
        if sum(len(one) for one in held[3]) > length:
            self._chunking = None
            return None
        if at + 1 < count:
            return None
        self._chunking = None
        data = b"".join(held[3])
        if len(data) != length:
            return None
        try:
            whole: object = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None
        return cast("dict[str, Any]", whole) if isinstance(whole, dict) else None

    def _hosts(self, said: dict[str, Any], asking: object) -> None:
        """Runs one callback omp asked for, and tells omp what it answered.

        On a thread of its own, since a callback may take as long as the flow it starts, and
        omp goes on saying things that are read in the meantime.

        A call omp called off in the meantime is not answered: omp has already failed it as
        aborted, and stopped waiting. The callback itself runs to its end, there being no way
        to stop one partway -- what it does is the flow's, and the flow's to cut short.

        Args:
          said: The `host_tool_call`, as read.
          asking: The process that asked. A callback that outlived it is answered to nobody:
            the process up now never made the call, and an id of its own may be the same one.
        """
        marked = str(said.get("id") or "")
        called: dict[str, Any] = {
            "jsonrpc": "2.0",
            "id": 0,
            "method": "tools/call",
            "params": {
                "name": str(said.get("toolName") or "").removeprefix(PREFIX),
                "arguments": said.get("arguments") or {},
            },
        }
        answer = serve(json.dumps(called), self._agent.toolbox.offered) or {}
        result = cast("dict[str, Any]", answer.get("result") or {})
        if "error" in answer:
            why = str(cast("dict[str, Any]", answer["error"]).get("message") or "")
            result = {"content": [{"type": "text", "text": why}], "isError": True}
        told = {
            "type": "host_tool_result",
            "id": said.get("id"),
            "result": {"content": result.get("content") or []},
            "isError": bool(result.get("isError")),
        }
        if self._proc is not asking:
            return  # the sets are the process up now's, which never made this call
        with self._hosted:
            self._serving.discard(marked)
            dropped = marked in self._dropped
            self._dropped.discard(marked)
        if not dropped:
            self._send(json.dumps(told) + "\n")

    def _event(self, said: dict[str, Any]) -> Iterator[Event]:
        """Reads the events omp spells its own way, and hands pi's driver the rest.

        Args:
          said: The event, as read.

        Yields:
          The turn's answer once omp has stopped, and whatever pi's driver makes of any other
          event.
        """
        match said.get("type"):
            case "response" if said.get("id") == _FRAMING:
                pass  # taken or not, what omp says next is read either way
            case "response" if said.get("id") == _NAMING:
                data = said.get("data")
                if isinstance(data, dict) and (
                    named := cast("dict[str, Any]", data).get("sessionId")
                ):
                    self._named = str(named)
                    if self._id is None:
                        # The run's from here, whether or not the turn lands.
                        self._tells(self._named)
                yield from super()._event(said)
            case "agent_end":
                # Terminal unless it says it is not: retrying, compacting or answering a
                # reminder of its own is omp still at work on the turn, and `yielded` -- which
                # a release older than it does not send -- says the same thing.
                if (
                    said.get("isTerminal") is not False
                    and said.get("yielded") is not False
                ):
                    self._aborted.set()  # a run told to stop has, whatever comes after
                    # Cut off, as omp's own `prompt_result` reads it -- the last answer of
                    # the run stopped as `aborted` -- or told to stop by this driver, which
                    # is the only one driving it: cut off in a tool, no answer stops at all.
                    yield self._answered(
                        aborted=self._stop == "aborted" or self._halting
                    )
            case "response" if (
                said.get("command") == "prompt"
                and cast("dict[str, Any]", said.get("data") or {}).get("agentInvoked")
                is False
            ):
                yield self._answered()  # finished where it was said: a command of omp's own
            case "prompt_result" if said.get("agentInvoked") is False:
                yield self._answered()  # the same, said once it had run
            case "response" if (
                said.get("id") == _HOSTING and said.get("success") is False
            ):
                # An omp with no host tools, or one refusing these: the turn would run with
                # none of what the flow offered in front of the model, so it does not run.
                yield Event(
                    kind="failed", text=str(said.get("error") or "no host tools")
                )
            case "available_commands_update":
                self._commands = listed(said.get("commands"))
            case "host_tool_cancel":
                with self._hosted:
                    if (marked := str(said.get("targetId") or "")) in self._serving:
                        self._dropped.add(marked)
            case "host_tool_call":
                with self._hosted:
                    self._serving.add(str(said.get("id") or ""))
                threading.Thread(
                    target=self._hosts,
                    args=(said, self._proc),
                    name="hmz-omp-tool",
                    daemon=True,
                ).start()
            case _:
                yield from super()._event(said)

    def _reaches(self, event: dict[str, Any]) -> Iterator[Event]:
        """Says what the agent reached for, naming the call off what omp sends with its start.

        Which is the `block` the start carries where message updates are deltas -- the call
        with its arguments emptied -- and otherwise the message so far, the call at the place
        the start numbers.

        Args:
          event: The `assistantMessageEvent`, as read.

        Yields:
          What pi's driver says of the call, which it can say as early as pi's does once the
          start names it.
        """
        if event.get("type") == "toolcall_start" and "toolName" not in event:
            call: object = event.get("block")
            if not isinstance(call, dict):
                partial = cast("dict[str, Any]", event.get("partial") or {})
                content, at = partial.get("content"), event.get("contentIndex")
                if isinstance(content, list) and isinstance(at, int):
                    parts = cast("list[Any]", content)
                    if 0 <= at < len(parts):
                        call = parts[at]
            if isinstance(call, dict):
                named = cast("dict[str, Any]", call)
                event = {**event, "id": named.get("id"), "toolName": named.get("name")}
        yield from super()._reaches(event)


@dataclass(frozen=True, kw_only=True)
class OhMyPiAgentConfig(AgentConfig):
    """What omp is configured with: the common model and effort, written as omp writes them.

    The model is `provider/id`, as pi's is. None of what pi's config adds: each of those is a
    flag of pi's that omp does not take.
    """


class OhMyPiAgent(PiAgent):
    """omp, driven over its RPC protocol so a turn can be talked to while it runs."""

    #: Its callbacks are asked for over the pipe it is driven through, so a turn driven on
    #: another machine's omp is offered them as one driven on this one is.
    pipes_tools: ClassVar[bool] = True

    #: Its memory is said off in an overlay of this package's (:data:`_FORGETTING`), a file
    #: on this machine that an omp on another one cannot read.
    forgets_afar: ClassVar[bool] = False

    def hosts(self, environ: Mapping[str, str], work: str | None = None) -> list[str]:
        """What pi's are, and Azure's where it is switched onto that cloud."""
        return [*super().hosts(environ, work), *hosts((FOUNDRY,), environ)]

    def _declared(self, read: Callable[[str], str | None]) -> Any:
        """What this machine's omp declares of its own providers, read out of `models.yml`.

        Args:
          read: The text of a file of the user's in omp's home, by its name, or None for none.

        Returns:
          The file, as read, or None where there is neither spelling of it.

        Raises:
          OSError: If it cannot be read.
          ValueError: If it is not YAML.
        """
        import yaml

        text = next(
            (said for name in _MODELS if (said := read(name)) is not None), None
        )
        try:
            return None if text is None else yaml.safe_load(text)
        except yaml.YAMLError as unread:
            raise ValueError(str(unread)) from unread

    def new(self, cwd: str | os.PathLike[str] | None = None) -> OhMyPiSession:
        """Opens a new omp session, in the directory it is given or in this one."""
        return OhMyPiSession(self, cwd)
