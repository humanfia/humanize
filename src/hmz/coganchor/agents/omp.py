"""omp: Oh My Pi, pi's fork, held open as pi is and spoken to in pi's protocol as omp spells it.

`omp --mode rpc` is pi's RPC mode carried on: one process for the session, a turn a `prompt`
written to its stdin, a word put in mid-turn a `steer`, and what the agent did the same
`message_update`s pi says it with. So what drives it is pi's driver, and what is here is where
the two part company -- most of a command line, and four things about the protocol:

- A turn ends on the `agent_end` that is terminal. There is no `agent_settled`: omp's own
  reference says so, and a reader waiting for one waits for ever.
- A session cannot be given its id up front -- there is no `--session-id` -- so the id is asked
  for, as `get_state`, ahead of the first prompt, and `--resume` takes it back after that.
- A `toolcall_start` names neither the call nor the tool. Both are on the message so far that
  comes with it, which pi stopped sending at 0.84.0 and omp still sends.
- What a chat may type at it is said unasked: omp has no `get_commands`, and says its slash
  commands -- its own built-ins that its RPC `prompt` runs among them -- as an
  `available_commands_update` as it comes up and whenever they change. A native `!`, `!!` and
  `/compact` are served by the same `bash` and `compact` commands as pi's.

Here rather than as a second dialect in :mod:`hmz.coganchor.agents.pi` because it is a second
backend: it has its own home, its own models and its own place at a prompt, and a reader
looking for what drives `omp` should find a file called that.
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar, cast

from .config import AgentConfig
from .event import Event
from .pi import PiAgent, PiSession, listed
from .tools import serve

if TYPE_CHECKING:
    import os
    from collections.abc import Iterator, Mapping
    from pathlib import Path

#: The command omp is installed as.
_COMMAND = "omp"

#: The approval mode omp is run at under any fence. omp has no sandbox, so nothing it is told
#: keeps an edit inside the workspace or a command off the network, and it has no way to be
#: started without a tool: every tool it runs, extensions' and MCP servers' included, says which
#: tier of its gate it is -- a read, a write, or something it executes -- and the gate only asks.
#: Asking is not a grant hmz may hold (protocol/daemon/agents.md, Section 6.2.2), and a turn waiting
#: on an approval nobody is there to give is a flow that has stopped. So whatever the fence writes,
#: omp is asked nothing and the fence holds the grant; an agent with no fence, one driven by
#: hand, is told no mode at all, leaving omp wherever its own configuration leaves it.
#:
#: Nothing can forbid it, so nothing is read for it first: `--approval-mode` is a runtime
#: override, above every layer omp reads -- the agent directory's `config.yml`, a project's,
#: `--config` -- and omp reads no managed or system layer at all.
_UNATTENDED = "yolo"

#: What the `get_state` asking a new process which session it opened is sent under, so that
#: its answer is told from one to a command somebody else sent.
_NAMING = "hmz-session"

#: What the `set_host_tools` putting a flow's own callbacks in front of the agent is sent
#: under, so that omp refusing it is told from its refusing anything else.
_HOSTING = "hmz-tools"

#: What a flow's callback is called in front of the agent, ahead of the name the flow gave it:
#: omp's own tools are called what a flow's may be -- a `write` of the flow's would otherwise
#: be omp's -- and opencode's are called this too.
PREFIX = "humanize_"

#: The files omp declares providers of its own in, under its home, in the order it reads them.
_MODELS = ("models.yml", "models.yaml")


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

    def _command(self) -> list[str]:
        """Builds the ``omp --mode rpc`` that reads commands on stdin and says events on stdout.

        A session that has an id resumes it, and one forked from another forks it; one that
        has neither is opened fresh, and is named by what omp says it opened -- asked as its
        first prompt is written, which is the moment there is a process to ask.
        """
        config = self._agent.config
        argv = [
            _COMMAND,
            "--mode",
            "rpc",
            "--model",
            config.model,
            # Out of pi's ladder, which omp's is. An agent at no rung says nothing, and omp
            # leaves the model at its own thinking level.
            *(["--thinking", self.effort] if self.effort else []),
        ]
        if self._id is not None:
            argv += ["--resume", self._id]
        else:
            # Whatever the process before this one opened is not this one's: a turn that
            # never landed may have left one, and resuming it would resume a turn that never
            # happened.
            self._named = None
            if self._forked_from is not None:
                argv += ["--fork", self._forked_from]
        if config.fence is not None:
            argv += ["--approval-mode", _UNATTENDED]
        return argv

    def _stale(self) -> bool:
        """Whether the fence moved since the process up was started inside one.

        A moved fence is also whether omp is told `--approval-mode` at all, so it restarts
        omp as it restarts pi (:meth:`PiSession._refenced`). Never for the callbacks, which omp is
        told of without being started again.
        """
        return self._refenced() or super(PiSession, self)._stale()

    def _restarted(self) -> None:
        """Forgets what the last process was told of, which this one has not been."""
        super()._restarted()
        self._hosting = ()

    def _environment(self) -> Mapping[str, str]:
        """What a turn is run with, which is the provider's and nothing of pi's.

        Neither the compile cache nor the preload pi's driver puts in `NODE_OPTIONS`: omp
        reads neither, and what would read them is the programs a turn of it starts, which are
        the agent's tools rather than the agent.
        """
        return super(PiSession, self)._environment()

    def _write(self, text: str, ticket: str = "") -> str:
        """Renders one thing to say as pi's driver does, asking which session it is first.

        Asked once per process that has not said: ahead of the prompt that opens the session,
        since omp runs commands in the order they arrive and so answers this before the turn
        has done anything at all.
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
        if ticket or (self._id or self._named_as) is not None:
            return line
        return json.dumps({"type": "get_state", "id": _NAMING}) + "\n" + line

    def _hosts(self, said: dict[str, Any], asking: object) -> None:
        """Runs one callback omp asked for, and tells omp what it answered.

        On a thread of its own, since a callback may take as long as the flow it starts, and
        omp goes on saying things that are read in the meantime.

        Args:
          said: The `host_tool_call`, as read.
          asking: The process that asked. A callback that outlived it is answered to nobody:
            the process up now never made the call, and an id of its own may be the same one.
        """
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
        if self._proc is asking:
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
            case "response" if said.get("id") == _NAMING:
                data = said.get("data")
                if isinstance(data, dict) and (
                    named := cast("dict[str, Any]", data).get("sessionId")
                ):
                    self._named = str(named)
                    if self._id is None:
                        # The run's from here, whether or not the turn lands.
                        self._tells(self._named)
            case "agent_end":
                # Terminal unless it says it is not: retrying, compacting or answering a
                # reminder of its own is omp still at work on the turn, and `yielded` -- which
                # a release older than it does not send -- says the same thing.
                if (
                    said.get("isTerminal") is not False
                    and said.get("yielded") is not False
                ):
                    self._aborted.set()  # a run told to stop has, whatever comes after
                    yield self._answered()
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
            case "host_tool_call":
                threading.Thread(
                    target=self._hosts,
                    args=(said, self._proc),
                    name="hmz-omp-tool",
                    daemon=True,
                ).start()
            case _:
                yield from super()._event(said)

    def _reaches(self, event: dict[str, Any]) -> Iterator[Event]:
        """Says what the agent reached for, naming the call off the message omp sends with it.

        Args:
          event: The `assistantMessageEvent`, as read.

        Yields:
          What pi's driver says of the call, which it can say as early as pi's does once the
          start names it.
        """
        if event.get("type") == "toolcall_start" and "toolName" not in event:
            content = cast("dict[str, Any]", event.get("partial") or {}).get("content")
            at = event.get("contentIndex")
            if isinstance(content, list) and isinstance(at, int):
                parts = cast("list[Any]", content)
                if 0 <= at < len(parts) and isinstance(parts[at], dict):
                    call = cast("dict[str, Any]", parts[at])
                    event = {
                        **event,
                        "id": call.get("id"),
                        "toolName": call.get("name"),
                    }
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

    def _declared(self, home: Path) -> Any:
        """What this machine's omp declares of its own providers, read out of `models.yml`.

        Args:
          home: omp's home, as a turn will find it.

        Returns:
          The file, as read.

        Raises:
          OSError: If there is neither spelling of it, or it cannot be read.
          ValueError: If it is not YAML.
        """
        import yaml

        for name in _MODELS:
            try:
                text = (home / name).read_text(encoding="utf-8")
            except FileNotFoundError:
                continue
            try:
                return yaml.safe_load(text)
            except yaml.YAMLError as unread:
                raise ValueError(str(unread)) from unread
        raise FileNotFoundError(home / _MODELS[0])

    def new(self, cwd: str | os.PathLike[str] | None = None) -> OhMyPiSession:
        """Opens a new omp session, in the directory it is given or in this one."""
        return OhMyPiSession(self, cwd)
