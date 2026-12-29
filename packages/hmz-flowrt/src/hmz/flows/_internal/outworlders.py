"""Whoever is outside a run, as a flow asks them: a person, or a hook of a flow's own."""

from __future__ import annotations

import asyncio
import json
from typing import TYPE_CHECKING, Any, ClassVar, Self, cast

from hmz.flows.agents import HarnessKind, Permission
from hmz.flows.errors import CapabilityNotGranted, SessionError, UnsupportedOperation

from . import link
from .actors import checked_effort
from .answers import answered, away_answer, schema_of
from .environments import EnvView
from .leaving import joined, stays
from .nodes import CALLING, asking
from .saying import budget_said
from .sessions import SessionView

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Mapping, Sequence

    import pydantic

    from hmz.flows.agents import Budget
    from hmz.flows.hooks import OutworlderRunHookParams, OutworlderRunHookResult

    from .nodes import Call
    from .reflective import ReflectiveTool

    type Answers = Callable[
        [OutworlderRunHookParams], Awaitable[OutworlderRunHookResult]
    ]

__all__ = ["Conversation", "Made", "OutworlderView"]

#: The most bytes the context of one question comes to.
_MOST = 16 << 20


class Made:
    """An outworlder a flow answers for itself, whichever call it is handed to.

    Attributes:
      hook: What answers, or None before one is hung: nobody is there till then.
      node: The call it was made in, or first hung a hook in.
    """

    __slots__ = ("hook", "node")

    def __init__(self, node: Call | None) -> None:
        self.hook: Answers | None = None
        self.node = node


class Conversation:
    """Whom a session with an outworlder is with, and its face."""

    __slots__ = ("face", "made")

    def __init__(self, made: Made | None, face: Any) -> None:
        self.made = made
        self.face = face


def _blocks(context: Sequence[Any]) -> tuple[Any, ...]:
    """The blocks a flow gave as context.

    Raises:
      TypeError: One is no block.
    """
    if isinstance(context, (str, bytes)):
        raise TypeError(f"context={context!r} is text, not a sequence of blocks")
    blocks = tuple(context)
    for block in blocks:
        if not callable(getattr(block, "as_json", None)) and not isinstance(
            block, dict
        ):
            raise TypeError(f"{block!r} is not a context block")
    return blocks


def _said(blocks: tuple[Any, ...]) -> list[dict[str, Any]]:
    """Context as the contract writes it, each block told by its `type` and its `kind` alike.

    Raises:
      ValueError: It comes to more than a question may carry.
    """
    said: list[dict[str, Any]] = []
    for block in blocks:
        form: dict[str, Any] = dict(
            cast("dict[str, Any]", block)
            if isinstance(block, dict)
            else block.as_json()
        )
        said.append({"type": str(form.get("kind", form.get("type", ""))), **form})
    # What is no JSON is said as text, as a person reads it.
    text = json.dumps(said, ensure_ascii=False, default=str)
    size = len(text.encode(errors="replace"))
    if size > _MOST:
        raise ValueError(f"the context comes to {size} bytes, past 16 MiB")
    return json.loads(text)


class OutworlderView:
    """An outworlder, as the call it was handed to sees it.

    Attributes:
      node: That call, or None for one a flow made and has handed to nobody.
      id: What the daemon calls it, or None for one a flow made.
      made: What answers for one a flow made, or None for whoever is outside the run.
    """

    default_agent: ClassVar[str | None] = None
    permission: ClassVar[Permission] = Permission()
    skills: ClassVar[tuple[str, ...]] = ()
    tools: ClassVar[tuple[ReflectiveTool, ...]] = ()
    _permission: ClassVar[Permission] = Permission()
    _skills: ClassVar[tuple[str, ...]] = ()

    __slots__ = ("_role", "id", "made", "node")

    def __init__(
        self, node: Call | None, role: str, *, id_: str | None, made: Made | None
    ) -> None:
        self.node = node
        self._role = role
        self.id = id_
        self.made = made

    @classmethod
    def new(cls) -> Self:
        """An outworlder the flow making it stands in for."""
        return cls(None, "", id_=None, made=Made(CALLING.get()))

    def __repr__(self) -> str:
        whose = "the run's" if self.made is None else "made"
        return f"<outworlder {self._role or '(unassigned)'}: {whose}>"

    @property
    def away(self) -> bool:
        """Whether nobody is there to answer."""
        if self.made is not None:
            return self.made.hook is None
        return link.asks("outworlder.status", {"outworlder": self.id})["away"]

    @property
    def effort(self) -> str:
        """Nothing: whoever is outside thinks as they please."""
        return ""

    @property
    def harness(self) -> HarnessKind:
        """The harness of what is known by the protocol it speaks alone."""
        return HarnessKind.ACP

    @property
    def model(self) -> str:
        """Nothing: it runs none."""
        return ""

    @property
    def provider(self) -> str:
        """Nothing: it runs as no account."""
        return ""

    @property
    def role(self) -> str:
        """The role it fills, or "" for one that fills none."""
        return self._role

    def derive(
        self,
        *,
        permission: Permission | None = None,
        skills: tuple[str, ...] | None = None,
    ) -> Self:
        """The same outworlder: there is nothing of one to narrow."""
        if permission is not None:
            if not isinstance(permission, Permission):  # pyright: ignore[reportUnnecessaryIsInstance] -- a flow's value
                raise TypeError(f"permission={permission!r} is not a Permission")
            if not self._permission.covers(permission):
                raise CapabilityNotGranted(
                    f"{self._role}: {permission} is wider than the {self._permission} an "
                    "outworlder is granted"
                )
        if skills:
            raise CapabilityNotGranted(f"{self._role}: an outworlder has no skills")
        return self

    def _asking(self) -> Call:
        # One made and handed to nobody is asked by whichever call asks it.
        node = self.node or asking("an outworlder")
        node.check()
        return node

    async def spawn(self, face: Any = None) -> SessionView:
        """Opens a new session with whoever is outside."""
        if face is not None and not all(
            hasattr(face, one) for one in ("html", "title", "hash")
        ):
            raise TypeError(f"face={face!r} is not a Face")
        node = self._asking()
        view = SessionView(self, None, Conversation(self.made, face))
        if self.made is not None:
            return view
        said: dict[str, Any] = {"outworlder": self.id}
        if face is not None:
            said["face"] = {"html": face.html, "title": face.title, "hash": face.hash}
        opened = await node.run.at_once(node, "outworlder.open", said)
        view.handle = opened["session"]
        return view

    def _own(self, session: object) -> SessionView:
        if type(session) is SessionView:
            theirs = session.conversation
            if theirs is not None and theirs.made is self.made:
                return session
        raise SessionError(f"{self._role}: {session!r} is not one of this outworlder's")

    async def show(self, context: Sequence[Any], *, session: SessionView) -> None:
        """Tells whoever is outside something, with nothing to answer."""
        said = _said(_blocks(context))
        taken = self._own(session)
        node = self._asking()
        if self.made is not None or not said:
            return
        await node.run.at_once(
            node,
            "outworlder.show",
            {"outworlder": self.id, "session": taken.handle, "context": said},
        )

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
        context: Sequence[Any] = (),
    ) -> str | pydantic.BaseModel:
        """Asks whoever is outside, and answers with what they said."""
        who = self._role or "outworlder"
        if harness_env is not None:
            raise UnsupportedOperation(
                f"{who}: whoever is outside the run has no harness to run anywhere"
            )
        if checked_effort(effort, who) not in (None, "auto"):
            raise UnsupportedOperation(f"{who}: no per-turn reasoning effort")
        if env is not None and type(env) is not EnvView:
            raise TypeError(f"{env!r} is not an environment this run handed out")
        blocks = _blocks(context)
        said = _said(blocks)
        taken = self._own(session)
        node = self._asking()
        limits = {} if budget is None else {"budget": budget_said(budget)}
        if self.made is not None:
            id_ = link.daemon().fresh()
            async with node.run.asked(node, id_):
                await link.calls("call.check", {"call": node.id, **limits}, id=id_)
            return await self._hooked(self.made, prompt, taken, output_schema, blocks)
        asked: dict[str, Any] = {
            "outworlder": self.id,
            "session": taken.handle,
            "prompt": prompt,
            "context": said,
            **limits,
        }
        id_ = link.daemon().fresh()
        if output_schema is not None:
            asked["output_schema"] = schema_of(output_schema)
            node.run.asks[id_] = output_schema
        try:
            async with node.run.asked(node, id_):
                answer = await link.calls("outworlder.run", asked, id=id_)
        finally:
            node.run.asks.pop(id_, None)
        node.check()
        return self._read(answer, output_schema, who)

    @staticmethod
    def _read(
        answer: Mapping[str, Any], model: type[pydantic.BaseModel] | None, who: str
    ) -> str | pydantic.BaseModel:
        if answer.get("away"):
            return away_answer(model)
        return answered(answer.get("text", answer.get("value")), model, who)

    async def _hooked(
        self,
        made: Made,
        prompt: str,
        session: SessionView,
        model: type[pydantic.BaseModel] | None,
        blocks: tuple[Any, ...],
    ) -> str | pydantic.BaseModel:
        """Has the hook of an outworlder a flow made answer, as the call it was made in."""
        hook = made.hook
        if hook is None:
            return away_answer(model)
        from hmz.flows.hooks import OutworlderRunHookParams

        node = self._asking()
        owner = made.node or node
        assert session.conversation is not None  # noqa: S101 -- so by construction
        params = OutworlderRunHookParams(
            ctx=cast("Any", owner),
            session=cast("Any", session),
            prompt=prompt,
            output_schema=model,
            context=blocks,
            face=session.conversation.face,
        )
        token = CALLING.set(owner)
        try:
            # In a task of its own, which the end of the run cancels though the one that asks
            # was cancelled before.
            answering = asyncio.create_task(stays(lambda: hook(params)))
        finally:
            CALLING.reset(token)
        result = await joined(answering)
        node.check()
        return answered(result.output, model, self._role or "outworlder")

    def on_outworlder_run(self, fn: Answers | None) -> None:
        """Hangs a hook that answers every `run` of an outworlder a flow made."""
        made = self.made
        if made is None:
            raise CapabilityNotGranted(
                f"{self._role}: only an outworlder made with Outworlder.new() is "
                "answered by a hook"
            )
        if fn is not None:
            # As for a hook of an agent.
            from hmz.flows.hooks import OutworlderRunHookParams

            del OutworlderRunHookParams
        if made.node is None:
            made.node = self.node or CALLING.get()
        made.hook = fn

    # An outworlder reaches none of the moments an agent does, so a hook hung on one of them
    # is never called.
    def on_session_start(self, fn: object) -> None:
        """Hangs a hook that is never called."""

    def on_user_prompt_submit(self, fn: object) -> None:
        """Hangs a hook that is never called."""

    def on_pre_tool_use(self, fn: object) -> None:
        """Hangs a hook that is never called."""

    def on_notification(self, fn: object) -> None:
        """Hangs a hook that is never called."""

    def on_stop(self, fn: object) -> None:
        """Hangs a hook that is never called."""

    def on_session_end(self, fn: object) -> None:
        """Hangs a hook that is never called."""
