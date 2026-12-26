"""The hooks, tools and answer checks of a flow, run as the daemon asks for them."""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import functools
import inspect
import logging
import threading
import traceback
from typing import TYPE_CHECKING, Any, cast

import pydantic

from hmz.flows.hooks import HOOK_TYPES, HookKind
from hmz.flows.wire import Fault

from .faults import errors_of, words
from .leaving import Left, joined, stays
from .nodes import CALLING

if TYPE_CHECKING:
    import contextvars
    from collections.abc import Awaitable, Callable, Mapping, Sequence

    from .nodes import Call, Run
    from .reflective import ReflectiveTool
    from .sessions import Opened

__all__ = ["checked", "fired", "ran", "used"]

log = logging.getLogger(__name__)

#: The moments the turn itself waits for the hook of: one cancelled there cancels the turn. At any
#: other it is a CLI that waits, which goes on as if nothing were hung.
_AROUND = frozenset(
    {
        HookKind.SESSION_START,
        HookKind.USER_PROMPT_SUBMIT,
        HookKind.STOP,
        HookKind.SESSION_END,
    }
)


def _missing(what: str) -> Fault:
    return Fault(404, "NotFound", what)


def _opened(run: Run, session: str) -> Opened:
    opened = run.sessions.get(session)
    if opened is None:
        raise _missing(f"no session {session!r} is open")
    return opened


async def _as_flow[T](
    run: Run, opened: Opened, node: Call, make: Callable[[], Awaitable[T]]
) -> T:
    """Awaits something of a flow's in a task of its own, as the call it belongs to.

    Args:
      run: The run.
      opened: The session it is for, whose context it runs in.
      node: The call it belongs to.
      make: What to await.
    """
    context: contextvars.Context = opened.context.copy()
    context.run(CALLING.set, node)
    task = run.loop.create_task(stays(make), context=context)
    run.own.add(task)
    task.add_done_callback(run.own.discard)
    return await joined(task)


async def _said(fn: Callable[..., Any], *given: Any) -> Any:
    """What a function of a flow's answers, sync or async."""
    said = fn(*given)
    return await said if inspect.isawaitable(said) else said


# --------------------------------------------------------------------------------- hooks


async def fired(run: Run, session: str, moment: Mapping[str, Any]) -> dict[str, Any]:
    """Runs the hook hung on a moment, and answers with its verdict.

    Raises:
      BaseException: What the hook raised.
    """
    opened = _opened(run, session)
    kind = HookKind(moment["hook"])
    if kind is HookKind.SESSION_END:
        opened.ended = True
        if run.closed(opened.agent.node):
            del run.sessions[session]
    told, answers = HOOK_TYPES[kind]
    hung = opened.agent.hooks.get(kind)
    if hung is None:
        # Taken away as the moment was reached.
        return _verdict(kind, answers())
    fields = {
        one.name: tuple(moment[one.name]) if one.name == "options" else moment[one.name]
        for one in dataclasses.fields(told)
        if one.name in moment
    }

    def make() -> Awaitable[Any]:
        return hung.fn(
            told(
                ctx=cast("Any", hung.node), session=cast("Any", opened.view()), **fields
            )
        )

    try:
        result = await _as_flow(run, opened, hung.node, make)
    except asyncio.CancelledError:
        asking = asyncio.current_task()
        if kind in _AROUND or (asking is not None and asking.cancelling()):
            raise
        result = None
    except BaseException as error:
        if kind is HookKind.SESSION_END or opened() is None:
            log.exception("a %s hook raised", kind)
        # The frames it came out of hold the session, which is closed once the flow lets go of
        # it, whoever holds the exception.
        traceback.clear_frames(error.__traceback__)
        raise
    if not isinstance(result, answers):
        # No opinion, and so what the moment comes to with no hook hung.
        if result is not None:
            log.warning(
                "a %s hook answered with a %s, which is not a %s: it changes nothing",
                kind,
                type(result).__name__,
                answers.__name__,
            )
        result = answers()
    return _verdict(kind, result)


def _verdict(kind: HookKind, result: Any) -> dict[str, Any]:
    said: dict[str, Any] = {"hook": str(kind)}
    for one in dataclasses.fields(result):
        value = getattr(result, one.name)
        if one.name in ("block", "allow"):
            said[one.name] = bool(value)
        elif one.name == "answer":
            said[one.name] = None if value is None else str(value)
        else:
            said[one.name] = str(value or "")
    return said


# --------------------------------------------------------------------------------- tools


def _tool(opened: Opened, name: str, mode: str) -> ReflectiveTool:
    for one in opened.agent.given:
        if one.name == name and one.mode == mode:
            return one
    raise _missing(f"{opened.agent.role} is given no {mode} tool {name!r}")


async def used(
    run: Run, session: str, tool: str, arguments: Mapping[str, Any]
) -> dict[str, Any]:
    """Runs a tool of the flow's, and answers with what the agent reads."""
    opened = _opened(run, session)
    one = _tool(opened, tool, "mcp")
    call = one.call
    assert call is not None  # noqa: S101 -- so by construction

    async def make() -> str:
        given = () if one.takes is None else (one.takes(**arguments),)
        said = await _said(call, *given)
        return dataclasses.replace(one, call=lambda: said, takes=None).called({})

    try:
        text = await _as_flow(run, opened, opened.agent.node, make)
    except asyncio.CancelledError:
        raise
    except BaseException as error:  # noqa: BLE001 -- the tool failing, not the flow
        name, said = type(error).__name__, words(error).strip()
        return {"text": f"{name}: {said}" if said else name, "failed": True}
    return {"text": text, "failed": False}


async def ran(run: Run, session: str, tool: str, argv: Sequence[str]) -> dict[str, Any]:
    """Runs a program of the flow's, and answers with what it prints and exits with."""
    opened = _opened(run, session)
    one = _tool(opened, tool, "cli")
    # What the thread waits for on the loop, so that a run given up lets go of it.
    waited: set[asyncio.Task[Any]] = set()
    given_up = False
    loop = run.loop
    node = opened.agent.node

    def bridged(call: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(call)
        def on_loop(*given: Any) -> Any:
            async def flowing() -> Any:
                task = asyncio.current_task()
                assert task is not None  # noqa: S101 -- so by construction
                if given_up:
                    # Asked for by the thread only after the run was given up.
                    raise asyncio.CancelledError
                waited.add(task)
                try:
                    return await _as_flow(
                        run, opened, node, lambda: _said(call, *given)
                    )
                except asyncio.CancelledError:
                    raise
                except BaseException as error:  # noqa: BLE001 -- raised on the thread
                    raise Left(error) from None
                finally:
                    waited.discard(task)

            try:
                return asyncio.run_coroutine_threadsafe(flowing(), loop).result()
            except Left as left:
                error = left.error
            raise error

        return on_loop

    program = dataclasses.replace(
        one,
        call=None if one.call is None else bridged(one.call),
        commands=tuple(
            dataclasses.replace(each, call=bridged(each.call)) for each in one.commands
        ),
    )
    running = _threaded(loop, lambda: program.run(list(argv)))
    try:
        code, out, err = await asyncio.shield(running)
    except asyncio.CancelledError:
        given_up = True
        for task in waited:
            task.cancel()
        await asyncio.wait((running,))
        raise
    except Exception as error:  # noqa: BLE001 -- the program failing, not the flow
        # It answered with what no program can print.
        why = f"{tool}: {type(error).__name__}: {words(error)}\n"
        return {"code": 1, "out": "", "err": why}
    return {"code": code, "out": out, "err": err}


def _threaded[T](
    loop: asyncio.AbstractEventLoop, run: Callable[[], T]
) -> asyncio.Future[T]:
    """Runs something on a thread of its own, since a flow may keep every other busy."""
    done: asyncio.Future[T] = loop.create_future()

    def settles(value: T | None, error: BaseException | None) -> None:
        if done.cancelled():
            return
        if error is None:
            done.set_result(cast("T", value))
        else:
            done.set_exception(error)

    def runs() -> None:
        value: T | None = None
        raised: BaseException | None = None
        try:
            value = run()
        except BaseException as error:  # noqa: BLE001 -- raised where it is waited for
            raised = error
        with contextlib.suppress(RuntimeError):
            loop.call_soon_threadsafe(settles, value, raised)

    threading.Thread(target=runs, name="hmz-flow-program", daemon=True).start()
    return done


# ------------------------------------------------------------------------------- answers


def checked(run: Run, ask: object, value: object) -> dict[str, Any]:
    """What is wrong with an answer a person gave, by the model it was asked for in."""
    model = run.asks.get(cast("int", ask))
    if model is None:
        raise _missing(f"nothing is asked as {ask!r}")
    try:
        model.model_validate(value)
    except pydantic.ValidationError as refused:
        return {"errors": errors_of(refused)}
    except Exception as error:  # noqa: BLE001 -- a validator of the flow's own
        return {
            "errors": [
                {"path": [], "message": f"{type(error).__name__}: {words(error)}"}
            ]
        }
    return {"errors": []}
