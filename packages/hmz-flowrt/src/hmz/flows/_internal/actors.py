"""The agents a flow is handed, each taking its turns through the daemon."""

from __future__ import annotations

import contextvars
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar, Self, cast

from hmz.flows.agents import (
    AskUserHookAgentMixin,
    ForkInPlaceAgentMixin,
    GoalCommandAgentMixin,
    HarnessKind,
    LoopCommandAgentMixin,
    Permission,
    PermissionRequestHookAgentMixin,
    SteeringAgentMixin,
    SubagentStartHookAgentMixin,
    SubagentStopHookAgentMixin,
)
from hmz.flows.errors import CapabilityNotGranted, SessionError

from . import link
from .answers import read_answer, schema_of
from .capabilities import mixins_named
from .environments import EnvView
from .kinds import HookKind
from .nodes import CALLING, default_env
from .saying import budget_said, permission_of, permission_said
from .sessions import Line, Opened, SessionView

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Mapping, Sequence

    import pydantic

    from hmz.flows.agents import Budget
    from hmz.flows.hooks import HookParams, HookResult
    from hmz.flows.wire import Fault

    from .nodes import Call
    from .reflective import ReflectiveTool

    type Hook = Callable[[Any], Awaitable[HookResult]]

__all__ = ["AgentView", "Hung", "checked_effort"]

#: An environment the daemon never handed out.
_NOWHERE = "nowhere"


@dataclass(frozen=True, slots=True)
class Hung:
    """One hook hung on an agent, and the call it was hung in."""

    fn: Callable[[HookParams], Awaitable[HookResult]]
    node: Call


def checked_effort(effort: object, role: str) -> str | None:
    """How hard a turn is asked to think, or None for as hard as its agent does.

    Raises:
      TypeError: It is not a word.
    """
    if effort is not None and not isinstance(effort, str):
        raise TypeError(f"{role}: effort must be a str or None")
    return effort or None


def _command(prompt: str, word: str) -> bool:
    return prompt.startswith(word) and (
        len(prompt) == len(word) or prompt[len(word)].isspace()
    )


def _misplaced(env: object) -> TypeError:
    return TypeError(f"{env!r} is not an environment this run handed out")


class AgentView:
    """An agent, as the call it was handed to sees it.

    Attributes:
      node: That call.
      id: What the daemon calls it.
      said: Its `AgentHandle`.
    """

    default_agent: ClassVar[str | None] = None

    __slots__ = ("_capabilities", "_given", "_line", "id", "node", "said")

    def __init__(
        self,
        node: Call,
        said: Mapping[str, Any],
        tools: tuple[ReflectiveTool, ...],
        line: Line | None = None,
    ) -> None:
        """Makes one.

        Args:
          node: The call it is handed to.
          said: Its `AgentHandle`.
          tools: The functions of the flow its sessions hand it.
          line: What it shares with the one it was derived from.
        """
        self.node = node
        self.id: str = said["agent"]
        self.said = said
        self._given = tools
        self._line = Line() if line is None else line
        self._capabilities = mixins_named(said["capabilities"])

    def __repr__(self) -> str:
        effort = f":{self.effort}" if self.effort else ""
        return f"<agent {self.role}: {self.harness}/{self.model}{effort}>"

    @property
    def effort(self) -> str:
        """How hard the model is asked to think, in the harness's own words."""
        return self.said["effort"]

    @property
    def harness(self) -> HarnessKind:
        """Which CLI it is."""
        return HarnessKind(self.said["harness"])

    @property
    def model(self) -> str:
        """Which model it runs."""
        return self.said["model"]

    @property
    def provider(self) -> str:
        """The account its turns run as."""
        return self.said["provider"]

    @property
    def role(self) -> str:
        """The role it fills."""
        return self.said["role"]

    @property
    def permission(self) -> Permission:
        """What its sessions run under."""
        return permission_of(self.said["permission"])

    @property
    def skills(self) -> tuple[str, ...]:
        """The skills its sessions are given."""
        return tuple(self.said["skills"])

    # The names the two had before.
    _permission = permission
    _skills = skills

    @property
    def tools(self) -> tuple[ReflectiveTool, ...]:
        """The functions of the flow its sessions hand it."""
        return self._given

    @property
    def hooks(self) -> Mapping[HookKind, Hung]:
        """The hooks hung on it, or on one it shares them with."""
        return self._line.hooks

    @property
    def hears_the_end(self) -> bool:
        """Whether a hook is hung on its sessions' end."""
        return HookKind.SESSION_END in self._line.hooks

    def _need(self, mixin: type, what: str) -> None:
        if mixin not in self._capabilities:
            raise CapabilityNotGranted(
                f"{self.role}: {what} needs {mixin.__name__} on the role"
            )

    def derive(
        self,
        *,
        permission: Permission | None = None,
        skills: tuple[str, ...] | None = None,
    ) -> Self:
        """The same agent, narrowed."""
        if permission is not None:
            if not isinstance(permission, Permission):  # pyright: ignore[reportUnnecessaryIsInstance] -- a flow's value
                raise TypeError(f"permission={permission!r} is not a Permission")
            granted = self.permission
            if not granted.covers(permission):
                raise CapabilityNotGranted(
                    f"{self.role}: {permission} is wider than the {granted} this agent "
                    "was granted"
                )
        if skills is not None:
            skills = tuple(skills)
            wider = set(skills) - set(self.skills)
            if wider:
                raise CapabilityNotGranted(
                    f"{self.role}: {', '.join(sorted(wider))} is not among the skills "
                    "this agent was granted"
                )
        said = link.asks(
            "agent.derive",
            {
                "agent": self.id,
                "permission": None
                if permission is None
                else permission_said(permission),
                "skills": None if skills is None else list(skills),
            },
        )
        return type(self)(self.node, said, self._given, self._line)

    # ------------------------------------------------------------------------- sessions

    async def spawn(self) -> SessionView:
        """Opens a new session of this agent."""
        self.node.check()
        return await self._opened(SessionView(self, None), {})

    async def fork(self, session: SessionView) -> SessionView:
        """Opens a session that carries on from another as it stands."""
        if ForkInPlaceAgentMixin not in self._capabilities:
            raise CapabilityNotGranted(
                f"{self.role}: fork needs ForkInPlaceAgentMixin or ForkAgentMixin on the "
                "role"
            )
        forked = self._own(session)
        self.node.check()
        if forked.closed:
            raise SessionError(f"{self.role}: the session to fork is over")
        if forked.handle is None or not forked.turns:
            raise SessionError(
                f"{self.role}: the session to fork has taken no turn to carry on from"
            )
        view = SessionView(self, None)
        view.forks(forked)
        return await self._opened(view, {"fork_of": forked.handle})

    async def _opened(
        self, view: SessionView, whence: Mapping[str, Any]
    ) -> SessionView:
        said = await self.node.run.at_once(
            self.node,
            "session.open",
            {"agent": self.id, **whence},
            undo=lambda opened: ("session.close", {"session": opened["session"]}),
        )
        view.handle = said["session"]
        context = contextvars.copy_context()
        context.run(CALLING.set, self.node)
        Opened(view, self, said["session"], context)
        return view

    def _own(self, session: object) -> SessionView:
        if type(session) is SessionView:
            agent = session.agent
            if type(agent) is AgentView and agent._line is self._line:  # noqa: SLF001
                return session
        raise SessionError(f"{self.role}: {session!r} is not one of this agent's")

    # ---------------------------------------------------------------------------- turns

    async def run(
        self,
        prompt: str,
        *,
        session: SessionView,
        env: EnvView | None = None,
        harness_env: EnvView | None = None,
        output_schema: type[pydantic.BaseModel] | None = None,
        budget: Budget | None = None,
        effort: str | None = None,
    ) -> str | pydantic.BaseModel:
        """Takes one turn, and answers with what the agent said."""
        taken = self._own(session)
        said: dict[str, Any] = {"agent": self.id, "prompt": prompt}
        asked = checked_effort(effort, self.role)
        if asked is not None:
            said["effort"] = asked
        # Whether an effort can be had comes first, and is the daemon's to say: with one asked
        # for, so is what the prompt needs of the role.
        ladder = asked not in (None, "", "auto")
        command = prompt.lstrip()
        if not ladder and _command(command, "/goal"):
            self._need(GoalCommandAgentMixin, "/goal")
        if not ladder and _command(command, "/loop"):
            self._need(LoopCommandAgentMixin, "/loop")
        if taken.busy:
            raise SessionError(f"{self.role}: a turn of this session is under way")
        if taken.closed:
            raise SessionError(f"{self.role}: the session is over")
        self.node.check()
        said["default_env"] = default_env(self.node).id
        misplaced: list[object] = []
        for name, at in (("env", env), ("harness_env", harness_env)):
            if type(at) is EnvView:
                said[name] = at.id
            elif at is not None:
                misplaced.append(at)
                said[name] = _NOWHERE
        if output_schema is not None:
            said["output_schema"] = schema_of(output_schema)
        if budget is not None:
            said["budget"] = budget_said(budget)
        taken.busy = True
        try:
            if taken.handle is None:
                await cast("AgentView", taken.agent)._opened(  # noqa: SLF001
                    taken, {"kept": taken.kept}
                )
            taken.fresh()
            taken.turns += 1
            answer = await self._turned(
                taken, {**said, "session": taken.handle}, misplaced
            )
        finally:
            taken.busy = False
        taken.parent = None
        self.node.check()
        text: str = answer["text"]
        return text if output_schema is None else read_answer(text, output_schema)

    async def _turned(
        self, taken: SessionView, said: dict[str, Any], misplaced: Sequence[object]
    ) -> dict[str, Any]:
        """Asks for a turn, whose hooks and tools run where it was asked for.

        One given what is no environment fails as that, unless it is refused for another reason.
        """
        run, id_ = self.node.run, link.daemon().fresh()
        opened = run.sessions.get(said["session"])
        before = None if opened is None else opened.context
        if opened is not None:
            opened.context = contextvars.copy_context()
        try:
            async with run.asked(self.node, id_) as asked:

                def refused(fault: Fault) -> None:
                    taken.refused(fault)
                    asked.hooked = "raised" in fault.data
                    if misplaced and fault.kind == "NotFound":
                        raise _misplaced(misplaced[0]) from None

                answer = await link.calls("agent.run", said, id=id_, refused=refused)
                if misplaced:
                    raise _misplaced(misplaced[0])
                return answer
        finally:
            if opened is not None and before is not None:
                # Not held for longer: the flow may hold the session itself in it.
                opened.context = before

    async def steer(
        self, prompt: str, *, session: SessionView, queued: bool = True
    ) -> None:
        """Puts a prompt into the turn under way."""
        self._need(SteeringAgentMixin, "steer")
        taken = self._own(session)
        self.node.check()
        if taken.closed:
            raise SessionError(f"{self.role}: the session is over")
        if taken.handle is None or not taken.busy:
            raise SessionError(f"{self.role}: no turn is in flight to steer")
        said = {"agent": self.id, "session": taken.handle, "prompt": prompt}
        await link.calls("agent.steer", {**said, "queued": bool(queued)})

    # ---------------------------------------------------------------------------- hooks

    def _hang(self, kind: HookKind, fn: Hook | None, mixin: type | None = None) -> None:
        if mixin is not None:
            self._need(mixin, f"a {kind} hook")
        if fn is not None:
            # Now rather than as one is run: an upgrade may replace its file until then.
            from hmz.flows.hooks import HOOK_TYPES

            del HOOK_TYPES
        hooks = self._line.hooks
        if (fn is not None) != (kind in hooks):
            said = {"agent": self.id, "hook": str(kind), "hung": fn is not None}
            link.asks("agent.hook", said)
        if fn is None:
            hooks.pop(kind, None)
        else:
            hooks[kind] = Hung(fn, self.node)

    def on_session_start(self, fn: Hook | None) -> None:
        """Hangs a hook on a session's first turn being about to start."""
        self._hang(HookKind.SESSION_START, fn)

    def on_user_prompt_submit(self, fn: Hook | None) -> None:
        """Hangs a hook on a prompt being about to go to the agent."""
        self._hang(HookKind.USER_PROMPT_SUBMIT, fn)

    def on_pre_tool_use(self, fn: Hook | None) -> None:
        """Hangs a hook on the agent having reached for a tool."""
        self._hang(HookKind.PRE_TOOL_USE, fn)

    def on_notification(self, fn: Hook | None) -> None:
        """Hangs a hook on the agent stopping to tell its user something."""
        self._hang(HookKind.NOTIFICATION, fn)

    def on_stop(self, fn: Hook | None) -> None:
        """Hangs a hook on a turn being about to end."""
        self._hang(HookKind.STOP, fn)

    def on_session_end(self, fn: Hook | None) -> None:
        """Hangs a hook on a session being closed."""
        self._hang(HookKind.SESSION_END, fn)

    def on_permission_request(self, fn: Hook | None) -> None:
        """Hangs a hook on the harness asking whether a tool may run."""
        self._hang(HookKind.PERMISSION_REQUEST, fn, PermissionRequestHookAgentMixin)

    def on_subagent_start(self, fn: Hook | None) -> None:
        """Hangs a hook on the agent starting a subagent."""
        self._hang(HookKind.SUBAGENT_START, fn, SubagentStartHookAgentMixin)

    def on_subagent_stop(self, fn: Hook | None) -> None:
        """Hangs a hook on a subagent being about to finish."""
        self._hang(HookKind.SUBAGENT_STOP, fn, SubagentStopHookAgentMixin)

    def on_ask_user(self, fn: Hook | None) -> None:
        """Hangs a hook on the agent stopping mid-turn to ask its user a question."""
        self._hang(HookKind.ASK_USER, fn, AskUserHookAgentMixin)
