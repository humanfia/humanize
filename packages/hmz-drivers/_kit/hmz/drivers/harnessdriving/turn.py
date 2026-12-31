"""One attempt at a turn, from its call to its answer."""

from __future__ import annotations

import contextlib
import functools
import json
import re
import threading
import time
from typing import TYPE_CHECKING, Any, Final

from hmz.coganchor.types import Strictness
from hmz.drivers._internal.steering import NotOpenError
from hmz.drivers._internal.wire import Fault

from .configuring import AUTO
from .faults import (
    missing,
    raised,
    session_error,
    unrecoverable,
    unsupported,
    withheld,
)
from .landing import crossed
from .waiting import waited

if TYPE_CHECKING:
    from collections.abc import Mapping

    from hmz.drivers._internal.peer import Cancelled

    from . import params
    from .channel import Channel
    from .session import Session

__all__ = ["CUT_SECONDS", "DRAIN_SECONDS", "Turn"]

#: How many seconds a CLI that is stopped is waited for before its turn is answered without it.
DRAIN_SECONDS: float = 30.0

#: How many seconds a session being closed waits for its turn to be cut off first: less than the
#: host has to end them all in.
CUT_SECONDS: float = 5.0

#: How many seconds go by before a CLI that was cut off and goes on is cut off again: one cut
#: may come before the CLI has begun what it is to end.
_AGAIN: Final = 1.0


class Turn:
    """A turn in flight: at most one prompt, sent once.

    Attributes:
      id: What the owner calls it.
      answered: Set once its call is answered.
    """

    def __init__(self, session: Session, turn_id: str, cancelled: Cancelled) -> None:
        self.id = turn_id
        self.answered = threading.Event()
        self._session = session
        self._cancelled = cancelled
        self._over = threading.Event()
        #: Set once its CLI was told to stop, or there is nothing of it left to tell so.
        self._halted = threading.Event()
        self._stirred = threading.Event()
        self._running = False
        #: Whether its prompt went to the CLI, decided under the lock: never once given up.
        self._sent = False
        self._sending = threading.Lock()
        self._landed: dict[str, Any] = {}
        self._failed: BaseException | None = None

    # ----------------------------------------------------------------------- taking

    def taken(self, asked: params.TurnStart) -> dict[str, Any]:
        """Takes it, and says how it landed.

        Raises:
          Fault: How it failed; Cancelled, where the owner gave it up.
        """
        channel = self._session.turns(self.id)
        self._session.printer.turns(self.id)
        if not asked.onward:
            self._session.unasked = True
        # Before the CLI is stopped: a tool that waits on the owner is refused at once.
        taken_back = [
            self._cancelled.then(channel.gives_up),
            self._cancelled.then(self._stirred.set),
        ]
        threading.Thread(
            target=self._attempted,
            args=(asked, channel),
            name=f"turn-{self.id}",
            daemon=True,
        ).start()
        try:
            self._stirred.wait()
            if self._cancelled and not self._over.is_set():
                self._stops(channel)
            return self._answer(channel)
        finally:
            self._halted.set()
            for one in taken_back:
                one()
            # Before its answer, which is next: nothing told after that is of this turn.
            self._session.printer.turned()

    def interrupts(self) -> None:
        """Gives it up, as its owner does by cancelling its call."""
        self._cancelled.set()

    def halts(self) -> None:
        """Gives it up, and waits until it is cut off and over, before its session is closed.

        A conversation closed under a turn cuts it off too, and tells nobody; and one let go of
        while the turn still is has what it ran in taken away from under it.
        """
        self.interrupts()
        until = time.monotonic() + CUT_SECONDS
        for one in (self._halted, self._over):
            one.wait(max(until - time.monotonic(), 0.0))

    def _answer(self, channel: Channel) -> dict[str, Any]:
        if self._sent and not self._over.is_set():
            # Its CLI may go on spending, which nothing counts once the turn lets go of it.
            channel.unknown()
        elif self._sent and self._cancelled:
            channel.settled()
        said = channel.ends()
        failed = self._failed
        if self._cancelled:
            why = Fault.cancelled()
        elif failed is not None:
            why = raised(failed, self._session.agent.harness)
            if channel.idle:
                # Sent to nobody. Otherwise its prompt was, and whatever the CLI says as it goes
                # is of the work.
                own = self._session.carries
                gone = own or self._session.cut_from
                why = withheld(why, gone, own=bool(own)) or why
        else:
            return self._landed
        channel.gives_up()
        if said:
            why.data["said"] = said
        raise why from failed

    def _stops(self, channel: Channel) -> None:
        """Cuts the CLI off, and again until it has stopped or is given up on."""
        channel.gives_up()
        with self._sending:
            sent = self._sent
        if not sent:
            # The CLI was asked nothing, and nothing is spent: only what readies it is left.
            self._halted.set()
            self._over.wait(_AGAIN)
            return
        threading.Thread(target=self._cuts, name=f"cut-{self.id}", daemon=True).start()
        self._over.wait(DRAIN_SECONDS)

    def _cuts(self) -> None:
        # For as long as it runs, past the turn's own answer: a turn after this one waits
        # behind it, and is never what is cut, the attempt being over by then.
        while not self._over.is_set():
            with contextlib.suppress(Exception):
                self._session.conversation.cut(why="interrupted", unless=self._over)
            self._halted.set()
            self._over.wait(_AGAIN)

    def _attempted(self, asked: params.TurnStart, channel: Channel) -> None:
        try:
            self._session.attempts(channel, self._over, self._cancelled)
            self._landed = self._attempts(asked)
        except BaseException as why:  # noqa: BLE001 -- raised where the call is answered
            self._failed = why
        finally:
            self._running = False
            self._over.set()
            self._stirred.set()

    def _attempts(self, asked: params.TurnStart) -> dict[str, Any]:
        from hmz.coganchor.agents import Unfenced, Unserved

        session = self._session
        self._allows(asked)
        session.follows()
        session.settles(frozenset(asked.hooks))
        conversation, engine = session.conversation, session.engine
        self._offers()
        # Read again before every turn: a turn before may have written the settings a CLI
        # reads of its project as each one starts it.
        waited(
            lambda: crossed(session.agent, session.machine, conversation.cwd),
            self._cancelled,
        )
        conversation.strictly_capped = (
            asked.strictly_capped and engine.strictness is not Strictness.OFF
        )
        text = cut = ""
        # Once no word is on its way any more, which was put in for the turn before.
        with session.steering, self._sending:
            if self._cancelled:
                raise Fault.cancelled()
            self._running = self._sent = True
            onward = asked.onward and not session.unasked
            session.unasked = False
        # One held open since a turn before is this one's too.
        session.hosts()
        try:
            for event in conversation.attempt(
                asked.prompt,
                schema=_schema(asked.output_schema),
                native=asked.native and not asked.goal,
                onward=onward,
                effort=AUTO if asked.effort == "" else asked.effort,
                goal=asked.goal,
            ):
                if event.kind == "result":
                    text, cut = event.text, event.cut
        except Unfenced:
            raise
        except Unserved as why:
            raise missing(str(why)) from why
        session.cut_loose()
        landed = {
            "text": text,
            "model": getattr(conversation, "model", None) or engine.config.model,
            "effort": _spelled(conversation.effort),
        }
        return {**landed, "cut": cut} if cut else landed

    def _allows(self, asked: params.TurnStart) -> None:
        """Refuses a turn that cannot be taken as it is asked for, before anything is sent."""
        agent, engine = self._session.agent, self._session.engine
        if asked.goal and "goal-command" not in agent.served.mixins:
            raise unsupported(f"{agent.harness} has no goal command")
        if asked.strictly_capped and not engine.strictness.holds(engine.counting):
            why = engine.uncounted
            raise unrecoverable(
                f"{agent.spelled}: what this turn spends cannot be counted as well as a "
                f"strict cost cap takes{f': {why}' if why else ''}"
            )

    def _offers(self) -> None:
        """Refuses a turn the flow's own tools cannot be offered in, as the harness says."""
        session = self._session
        flowing = session.agent.flowing
        if flowing is None or flowing.unoffered is None or not session.offers:
            return
        engine = session.engine
        if engine.owned is None:
            held: Any = engine.config.fence
        else:
            from .owning import fence

            held = fence(engine.owned)
        if why := flowing.unoffered(held):
            raise unrecoverable(f"{session.agent.harness}: {why}")

    # --------------------------------------------------------------------- steering

    def steered(self, text: str) -> None:
        """Puts a word into the turn, once the CLI has taken it.

        Raises:
          Fault: SessionError, where it was not taken.
        """
        from hmz.coganchor.agents import BetweenTurns

        with self._session.steering:
            if not self._running or self._cancelled:
                raise session_error(
                    "the turn has nothing open to take a word", refusal="between-turns"
                )
            try:
                self._session.conversation.interject(text)
            except (BetweenTurns, NotOpenError) as why:
                raise session_error(str(why), refusal="between-turns") from why
            except NotImplementedError as why:
                raise unsupported(str(why)) from why
            except Exception as why:
                said = str(why) or type(why).__name__
                raise session_error(said, refusal="refused") from why


def _spelled(effort: str) -> str:
    return "" if effort == AUTO else effort


def _schema(said: Mapping[str, Any] | None) -> Any:
    """A JSON Schema as the class an engine asks one of."""
    return None if said is None else _shape(json.dumps(said))


@functools.lru_cache(maxsize=64)
def _shape(held: str) -> type:
    """The class of a schema written down: one for all who ask for it.

    A CLI started for one is held open for as long as each turn asks for that very class.
    """
    said = json.loads(held)

    # Its own copy a time, since what is asked for one may close it.
    def model_json_schema(*_args: object, **_named: object) -> dict[str, Any]:
        return json.loads(held)

    title = said.get("title")
    name = re.sub(r"[^A-Za-z0-9_-]", "_", title)[:64] if isinstance(title, str) else ""
    return type(
        name or "Answer", (), {"model_json_schema": staticmethod(model_json_schema)}
    )
