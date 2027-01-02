"""What reaches the flow from inside a CLI: its hooks, its answers to a question, its tools."""

from __future__ import annotations

import contextlib
import dataclasses
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Final, Literal

from hmz.drivers._internal.wire import Fault

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from hmz.harnessdrivers._engine.event import Question
    from hmz.harnessdrivers._engine.hooks import Hung, Occasion, Verdict

    from .session import Session

__all__ = ["HOOK_SECONDS", "Moments", "Program", "Tool"]

#: How many seconds a hook is waited for before the turn goes on as if nothing were hung: as
#: long as a CLI's own hook table waits. A question waits on a person, and for as long.
HOOK_SECONDS: float = 900.0

#: What each moment the engine fires is called on the wire.
_NAMES: Final[Mapping[str, str]] = MappingProxyType(
    {
        "PreToolUse": "pre_tool_use",
        "PermissionRequest": "permission_request",
        "Notification": "notification",
        "SubagentStart": "subagent_start",
        "SubagentStop": "subagent_stop",
    }
)

#: The mixin a harness names whose tools the answer to each of these moments decides about.
_GATES: Final[Mapping[str, str]] = MappingProxyType(
    {
        "pre_tool_use": "blocking-pre-tool-use-hook",
        "permission_request": "permission-request-hook",
    }
)

_CUT: Final = "the turn was cut off"


class Moments:
    """The moments of one session's agent, each asked of the owner on the CLI's own thread."""

    def __init__(self, session: Session) -> None:
        self._session = session
        self._mixins = session.agent.served.mixins
        self._pre: Hung | None = None

    def hangs(self, hung: frozenset[str]) -> None:
        """Hangs what carries a moment on an agent just built."""
        agent = self._session.engine
        for moment in agent.hooks.moments:
            if _NAMES.get(moment.value) not in (None, "pre_tool_use"):
                agent.hooks.on(moment, self._moment)
        agent.ask = self._answered
        self.gates(hung)

    def gates(self, hung: frozenset[str]) -> None:
        """Has a CLI's tools asked about before they run only while a hook is hung at that.

        A CLI that asks through a hook table of its own runs a program before every tool.
        """
        from hmz.harnessdrivers._engine.hooks import Moment

        wanted = "pre_tool_use" in hung
        if wanted and self._pre is None:
            self._pre = self._session.engine.hooks.on(Moment.PRE_TOOL_USE, self._moment)
        elif not wanted and self._pre is not None:
            self._pre.off()
            self._pre = None

    def lets_go(self) -> None:
        """Takes down what is hung on an agent about to be left."""
        if self._pre is not None:
            self._pre.off()
            self._pre = None

    def _moment(self, occasion: Occasion) -> Verdict | None:
        """Asks what is to be done about a moment, and does it where the harness can."""
        from hmz.harnessdrivers._engine.hooks import Verdict

        name = _NAMES[occasion.moment.value]
        gate = _GATES.get(name)
        channel = self._session.channel
        if channel is None:
            return None
        try:
            said = channel.asks(
                "hook.invoke",
                timeout=HOOK_SECONDS,
                moment={"hook": name, **_fields(name, occasion)},
            )
        except Fault as why:
            # The hook failed, and the owner ends the turn: its tool is not to run meanwhile.
            return None if gate is None else Verdict(refused=True, because=str(why))
        if said == "cut" and gate is not None:
            return Verdict(refused=True, because=_CUT)
        if isinstance(said, str) or gate is None or gate not in self._mixins:
            return None
        refused = said.get("block") if name == "pre_tool_use" else not said.get("allow")
        if not refused:
            return None
        because = str(said.get("reason") or "refused by a hook")
        flowing = self._session.agent.flowing
        if name == "permission_request" and flowing is not None and flowing.reasonless:
            # The CLI takes a refusal with no reason, so the reason is put into the turn.
            with contextlib.suppress(Exception):
                self._session.conversation.interject(
                    f"Using {occasion.tool or 'that tool'} was refused: {because}"
                )
        return Verdict(refused=True, because=because)

    def _answered(self, question: Question) -> str | None:
        """Asks what a question the agent stopped to ask its user is answered with."""
        channel = self._session.channel
        if channel is None:
            return None
        moment = {
            "hook": "ask_user",
            "question": question.text,
            "options": list(question.options),
        }
        try:
            said = channel.asks("hook.invoke", moment=moment)
        except Fault:
            return None
        if isinstance(said, str) or "ask-user-hook" not in self._mixins:
            return None
        answer = said.get("answer")
        return answer if isinstance(answer, str) else None


def _fields(name: str, occasion: Occasion) -> dict[str, Any]:
    """What a hook is told of a moment.

    A tool read off a CLI's stream rather than asked about carries only the line a transcript
    shows of it, which is its input then, under `about`.
    """
    match name:
        case "pre_tool_use" | "permission_request":
            about = {"about": occasion.about} if occasion.about else {}
            return {"tool": occasion.tool, "input": dict(occasion.input) or about}
        case "notification":
            return {"message": occasion.said}
        case "subagent_start":
            return {"subagent": occasion.tool, "task": occasion.about}
        case _:
            return {"subagent": occasion.tool, "said": occasion.said}


@dataclasses.dataclass(frozen=True, slots=True)
class Tool:
    """A tool of the flow's, called by the owner.

    Attributes:
      name: What the agent calls it.
      about: What the agent is told of it.
      given: The JSON Schema of what it takes.
      session: The session it is offered in.
    """

    name: str
    about: str
    given: Mapping[str, Any]
    session: Session
    mode: Literal["mcp", "cli"] = "mcp"
    takes: None = None
    call: Callable[..., Any] | None = None
    commands: Sequence[Any] = ()

    def schema(self) -> dict[str, Any]:
        """What the agent is told it takes."""
        return dict(self.given)

    def called(self, given: Mapping[str, Any]) -> str:
        """Has the flow run it, and says what it answered.

        Raises:
          ToolFailed: It failed, in the words the agent reads.
        """
        from hmz.harnessdrivers._engine.tools import ToolFailed

        call = {"mode": "mcp", "tool": self.name, "arguments": dict(given)}
        said = _invoked(self.session, call)
        if isinstance(said, str):
            raise ToolFailed(said)
        if said["failed"]:
            raise ToolFailed(said["text"])
        return said["text"]

    def run(self, argv: Sequence[str]) -> tuple[int, str, str]:
        """Refuses, being no program."""
        raise ValueError(f"{self.name} is a tool and no program: {argv}")


@dataclasses.dataclass(frozen=True, slots=True)
class Program:
    """A command line of the flow's on the agent's PATH, answered by the owner.

    Attributes:
      name: What the program is called.
      session: The session it is offered in.
    """

    name: str
    session: Session
    about: str = ""
    mode: Literal["mcp", "cli"] = "cli"
    takes: None = None
    call: Callable[..., Any] | None = None
    commands: Sequence[Any] = ()

    def schema(self) -> dict[str, Any]:
        """Refuses, having flags rather than a schema."""
        raise ValueError(f"{self.name} is a program, which has flags")

    def called(self, given: Mapping[str, Any]) -> str:
        """Refuses, being no tool."""
        raise ValueError(f"{self.name} is a program and no tool: {given}")

    def run(self, argv: Sequence[str]) -> tuple[int, str, str]:
        """Has the flow answer one run of it: its exit status and both its streams."""
        call = {"mode": "cli", "tool": self.name, "argv": list(argv)}
        said = _invoked(self.session, call)
        if isinstance(said, str):
            return 1, "", f"{self.name}: {said}\n"
        return said["code"], said["out"], said["err"]


def _invoked(session: Session, call: dict[str, Any]) -> dict[str, Any] | str:
    """What the owner answered a call of a tool, or why it did not."""
    channel = session.channel
    if channel is None:
        return "no turn is in flight"
    try:
        said = channel.asks("tool.invoke", call=call)
    except Fault as why:
        return str(why)
    return _CUT if isinstance(said, str) else said
