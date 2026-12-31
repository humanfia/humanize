"""What the process of a harness driver serves: `protocol/harnessdriver/openrpc.json`.

What a call names -- a session, a turn -- is claimed on the thread that reads, in the order the
calls came, and carried out on a thread of its own.

What drives a session is imported with the first that is opened, and what the parameters of the
other calls are with the first of those: most processes are started to say what their driver is.
"""

from __future__ import annotations

import contextlib
import dataclasses
import os
import shutil
import threading
from importlib import import_module
from pathlib import Path
from typing import TYPE_CHECKING, Any

from hmz.coganchor.providers import lent
from hmz.drivers import _internal
from hmz.drivers._internal.peer import Cancelled
from hmz.drivers._internal.wire import METHOD_NOT_FOUND, Fault, Shapes, named

from .faults import (
    conflict,
    raised,
    session_error,
    unknown,
    unrecoverable,
    unsupported,
)
from .listing import Listing
from .reading import Nothing, read, unread
from .served import Served, Unprepared
from .switch import OWNER
from .waiting import Turnstile, waited

if TYPE_CHECKING:
    from collections.abc import Callable

    from hmz.coganchor.owned import Owner
    from hmz.drivers._internal.hello import Hello
    from hmz.drivers._internal.peer import Call, Peer

    from . import params
    from .asking import Machines
    from .reading import Shape
    from .session import Session
    from .turn import Turn

__all__ = ["ENDING_SECONDS", "Harness"]

#: How many seconds the sessions still open as the input ends are given to end their CLIs,
#: which are killed after: well short of what the owner waits before it kills this process.
ENDING_SECONDS: float = 12.0


@dataclasses.dataclass(eq=False, slots=True)
class _Held:
    """A session by the id the owner gave it, from the call that opens it on.

    Attributes:
      gone: Set as it is closed, which gives up what is being done to it.
      session: It, once it is open.
      busy: What is being done to it that nothing else may be done beside, or "".
      idle: Set while nothing is.
      turn: The turn in flight.
      last: The one begun last, whether or not it is over.
      steers: The order its words are put in, which is the one they came in.
    """

    gone: Cancelled = dataclasses.field(default_factory=Cancelled)
    session: Session | None = None
    busy: str = ""
    idle: threading.Event = dataclasses.field(default_factory=threading.Event)
    turn: Turn | None = None
    last: Turn | None = None
    steers: Turnstile = dataclasses.field(default_factory=Turnstile)

    def begins(self, doing: str) -> None:
        """Claims it for something, which nothing else is done beside."""
        self.busy = doing
        self.idle.clear()

    def ends(self) -> None:
        """Lets go of it."""
        self.turn, self.busy = None, ""
        self.idle.set()


class Harness:
    """One harness driver's package, served to the process that started this one.

    Attributes:
      starts: What it answers `driver.hello` with: `owner`, where its driver has whoever started
        this process start its CLIs; or None, where it starts them itself.
    """

    def __init__(self, peer: Peer, hello: Hello) -> None:
        self._peer = peer
        shapes = Path(_internal.__path__[0], "shapes.json")
        self._shapes = peer.shapes = Shapes(shapes)
        self._served = Served(hello.plugin)
        self._served.registers()
        # What the owner sends is all this process knows of accounts and catalogues.
        lent.lends(on=True)
        self._machines: Machines | None = None
        self._listing = Listing(self._served)
        self._lock = threading.Lock()
        self._sessions: dict[str, _Held] = {}
        #: Every id a session that opened or a turn ever had here.
        self._used: set[tuple[str, str]] = set()
        self._working = 0
        self._closing: set[_Held] = set()
        self._idle = threading.Condition(self._lock)
        self._claims: dict[str, Callable[[Call], None]] = {
            "driver.prepare": self._prepares,
            "session.open": self._opens,
            "session.move": self._moves,
            "session.keep": self._keeps,
            "session.natives": self._natives,
            "session.fence": self._fence,
            "session.close": self._closes,
            "turn.start": self._starts,
            "turn.steer": self._steers,
            "agent.check": self._checks,
        }
        self.starts = OWNER if self._served.starts else None
        self._owner: Owner | None = None

    def _has_started(self) -> None:
        """Has every program of this process's started by whoever started it, from now on.

        As it is first asked for more than what it is, which starts nothing: what this imports, a
        process only asked that goes without.
        """
        from hmz.coganchor.owned import bind

        from . import owning

        owner = self._owner = owning.owner(self._peer)
        bind(owner)
        self._claims |= {
            "process.output": lambda call: owning.takes_output(owner, call),
            "process.exited": lambda call: owning.takes_exited(owner, call),
        }

    # ----------------------------------------------------------------------- serving

    def serve(self, call: Call) -> None:
        """Takes a call, on the thread that reads."""
        if self.starts and self._owner is None and call.method != "driver.info":
            self._has_started()
        if (claims := self._claims.get(call.method)) is not None:
            claims(call)
            return
        listed = self._listing.methods.get(call.method)
        if listed is None:
            said = f"There is no method {call.method}."
            raise Fault(METHOD_NOT_FOUND, "MethodNotFound", said)
        says, does = listed
        shape = says()

        def answered(asked: Any) -> dict[str, Any]:
            self._served.knows(call.cancelled)
            return waited(lambda: dict(does(asked, call.cancelled)), call.cancelled)

        self._runs(call, shape, answered)

    def _fails(self, error: BaseException, cancelled: Cancelled) -> Exception:
        """What a call is answered with that raised something, given up on or not."""
        if isinstance(error, Fault) and error.kind == "Cancelled":
            return error
        if cancelled:
            # Whatever it failed with is what giving it up did to it.
            return Fault.cancelled()
        return error if isinstance(error, Exception) else raised(error, self._served.id)

    def fault(self, error: Exception) -> Fault:
        """What a call that raised this is answered with."""
        return raised(error, self._served.id)

    def _runs[T: Shape](
        self,
        call: Call,
        shape: type[T],
        does: Callable[[T], dict[str, Any]],
        *,
        lets_go: Callable[[], None] = lambda: None,
        answered: Callable[[], None] = lambda: None,
    ) -> None:
        """Has a call carried out on a thread of its own, its parameters checked first.

        Args:
          call: The call.
          shape: What its parameters are.
          does: What answers it.
          lets_go: What gives back what it claimed, before it is answered: once it is, the
            owner may ask for the same again.
          answered: What is told that it is.

        Raises:
          Fault: InvalidParams, where they can be checked now.
        """
        whole = self._shapes.params(call.method)
        ready: T | None = None
        if not named(call.params, whole):
            try:
                ready = read(shape, call.params)
            except Fault:
                lets_go()
                answered()
                raise
        with self._lock:
            self._working += 1

        def run() -> None:
            try:
                try:
                    asked = ready
                    if asked is None:
                        self._peer.restores(call.params, whole)
                        asked = read(shape, call.params)
                    result = does(asked)
                finally:
                    lets_go()
            except BaseException as error:  # noqa: BLE001 -- whatever it is, the call is answered
                call.fails(self._fails(error, call.cancelled))
            else:
                call.answers(result)
            finally:
                answered()
                with self._idle:
                    self._working -= 1
                    self._idle.notify_all()

        threading.Thread(target=run, name=f"call-{call.method}", daemon=True).start()

    def _prepares(self, call: Call) -> None:
        def does(asked: Nothing) -> dict[str, Any]:
            del asked
            try:
                self._served.prepares(call.cancelled)
            except Unprepared as why:
                raise unrecoverable(str(why)) from why
            return {}

        self._runs(call, Nothing, does)

    # ---------------------------------------------------------------------- sessions

    def _opens(self, call: Call) -> None:
        from . import params

        id_ = _id(call, "session_id")
        held = _Held(busy="being opened")
        with self._lock:
            if id_ in self._sessions or ("session", id_) in self._used:
                raise conflict(f"There was a session {id_} before.")
            self._sessions[id_] = held
        forked = call.params.get("fork_of")
        original = self._sessions.get(forked) if isinstance(forked, str) else None
        # As it stands now: a turn it is sent after this is no part of the copy.
        origin = (
            None
            if original is None or original.session is None
            else original.session.origin()
        )
        # Closed meanwhile, its opening is given up as if the owner had cancelled it.
        given_up = _either(call.cancelled, held.gone)

        def does(asked: params.SessionOpen) -> dict[str, Any]:
            from .opening import opened

            made = opened(
                self._served,
                asked,
                self._peer,
                self._asks(),
                given_up,
                origin,
                self._owner,
            )
            with self._lock:
                late, twice = bool(given_up), self._is_open(made)
                if not late and not twice:
                    held.session = made
                    self._used.add(("session", id_))
            if late or twice:
                made.closes()
            if late:
                raise Fault.cancelled()
            if twice:
                raise session_error(
                    f"The conversation {made.resumes} is open in another session."
                )
            return {}

        def lets_go() -> None:
            with self._lock:
                if held.session is None and self._sessions.get(id_) is held:
                    del self._sessions[id_]
            held.ends()

        self._runs(call, params.SessionOpen, does, lets_go=lets_go)

    def _is_open(self, made: Session) -> bool:
        """Whether what a session goes on with in place is had in another, called under the lock.

        Two CLIs would write into one conversation.
        """
        name = made.resumes
        others = [one.session for one in (*self._sessions.values(), *self._closing)]
        return bool(name) and any(
            one is not None and one.conversation.named == name for one in others
        )

    def _asks(self) -> Machines:
        """What the machines sessions are put on said, one for all of them."""
        from .asking import Machines

        with self._lock:
            if self._machines is None:
                self._machines = Machines()
            return self._machines

    def _held(self, id_: str) -> _Held:
        """The session the owner calls this, open.

        Raises:
          Fault: NotFound.
        """
        held = self._sessions.get(id_)
        if held is None or held.session is None:
            raise unknown("session", id_)
        return held

    def _claimed(self, id_: str, doing: str) -> _Held:
        """The same, with nothing else done to it until it is let go of.

        Raises:
          Fault: NotFound, or Conflict where something is.
        """
        with self._lock:
            held = self._held(id_)
            if held.busy:
                raise conflict(f"The session {id_} is {held.busy}.")
            held.begins(doing)
            return held

    def _changes[T: params.SessionOf | params.SessionMove | params.SessionKeep](
        self,
        call: Call,
        shape: type[T],
        doing: str,
        does: Callable[[Session, T, Cancelled], dict[str, Any]],
    ) -> None:
        """Runs a call nothing else may be done to its session beside."""
        held = self._claimed(_id(call, "session_id"), doing)
        given_up = _either(call.cancelled, held.gone)

        def run(asked: T) -> dict[str, Any]:
            return does(_open(held), asked, given_up)

        self._runs(call, shape, run, lets_go=held.ends)

    def _moves(self, call: Call) -> None:
        from . import params
        from .placing import placed

        def does(
            session: Session, asked: params.SessionMove, given_up: Cancelled
        ) -> dict[str, Any]:
            to = placed(asked.placement)
            return {"renamed": session.moves(to, given_up, asked.runs)}

        self._changes(call, params.SessionMove, "being moved", does)

    def _keeps(self, call: Call) -> None:
        from . import params

        def does(
            session: Session, asked: params.SessionKeep, given_up: Cancelled
        ) -> dict[str, Any]:
            return waited(
                lambda: session.keeps(Path(asked.sessions)),
                given_up,
                undo=lambda kept: shutil.rmtree(kept["at"], ignore_errors=True),
            )

        self._changes(call, params.SessionKeep, "being kept", does)

    def _natives(self, call: Call) -> None:
        self._reads(call, lambda session: {"commands": session.natives()})

    def _fence(self, call: Call) -> None:
        if self._owner is not None:
            raise unsupported(
                f"{self._served.id} is held to nothing by its driver: its owner starts it"
            )
        self._reads(call, lambda session: {"fence": session.fence()})

    def _reads(self, call: Call, does: Callable[[Session], dict[str, Any]]) -> None:
        """Runs a call that changes nothing of its session."""
        from . import params

        session = _open(self._held(_id(call, "session_id")))
        self._runs(
            call,
            params.SessionOf,
            lambda _asked: waited(lambda: does(session), call.cancelled),
        )

    def _closes(self, call: Call) -> None:
        from . import params

        id_ = _id(call, "session_id")
        read(params.SessionClose, call.params)
        with self._lock:
            held = self._sessions.pop(id_, None)
            if held is not None:
                self._closing.add(held)
        if held is None:
            call.answers({})
            return

        def does(asked: params.SessionClose) -> dict[str, Any]:
            del asked
            # Closed to its end, whoever still waits for that.
            waited(lambda: self._closed(held), call.cancelled)
            return {}

        self._runs(call, params.SessionClose, does)

    def _ends(self, held: _Held) -> None:
        """Ends a session and all it runs, its turn in flight answered first."""
        held.gone.set()
        if (turn := held.turn) is not None:
            turn.halts()
        else:
            held.idle.wait()
        if held.session is not None:
            held.session.closes()
        if held.last is not None:
            held.last.answered.wait()

    # ------------------------------------------------------------------------- turns

    def _starts(self, call: Call) -> None:
        from . import params
        from .turn import Turn

        turn_id = _id(call, "turn_id")
        id_ = _id(call, "session_id")
        held = self._claimed(id_, "taking a turn")
        with self._lock:
            again = ("turn", turn_id) in self._used
            self._used.add(("turn", turn_id))
        if again:
            held.ends()
            raise conflict(f"There was a turn {turn_id} before.")
        turn = held.turn = held.last = Turn(_open(held), turn_id, call.cancelled)
        self._runs(
            call,
            params.TurnStart,
            turn.taken,
            lets_go=held.ends,
            answered=turn.answered.set,
        )

    def _steers(self, call: Call) -> None:
        from . import params

        if "steering" not in self._served.mixins:
            raise unsupported(f"{self._served.id} cannot be steered")
        turn_id = _id(call, "turn_id")
        held = self._held(_id(call, "session_id"))
        turn = held.turn
        if turn is None or turn.id != turn_id:
            raise session_error(
                f"There is no turn {turn_id} in flight.", refusal="no-turn"
            )
        passes = held.steers.ticket()

        def does(asked: params.TurnSteer) -> dict[str, Any]:
            with passes:
                turn.steered(asked.text)
            return {}

        self._runs(call, params.TurnSteer, does, lets_go=passes.lets_go)

    def _checks(self, call: Call) -> None:
        from . import params

        def does(asked: params.AgentCheck) -> dict[str, Any]:
            _whole()
            from .checking import checked

            return checked(self._served, asked, call.cancelled)

        self._runs(call, params.AgentCheck, does)

    # ------------------------------------------------------------------------ ending

    def ends(self) -> None:
        """Ends everything this process started, whoever started it being gone."""
        if self._owner is not None:
            # First, for a turn reads its CLI until this says that there is no more.
            self._owner.lost()
        with self._lock:
            open_, self._sessions = list(self._sessions.values()), {}
            self._closing.update(open_)
        for one in open_:
            threading.Thread(
                target=self._closed, args=(one,), name="ends", daemon=True
            ).start()
        with self._idle:
            self._idle.wait_for(
                lambda: self._working == 0 and not self._closing,
                timeout=ENDING_SECONDS,
            )
        # What a call given up on had started may be there still, whether or not all ended.
        _kills()

    def _closed(self, held: _Held) -> None:
        try:
            self._ends(held)
        finally:
            with self._idle:
                self._closing.discard(held)
                self._idle.notify_all()


def _whole() -> None:
    """Imports what sessions are driven with, in a process that is about to have some.

    It is one release from here on: an update may put another in this one's place before the
    first of its sessions opens.
    """
    import_module("hmz.drivers.harnessdriving.asking")
    import_module("hmz.drivers.harnessdriving.opening")
    import_module("hmz.drivers.harnessdriving.turn")


def _kills() -> None:
    """Kills every program this process started and left running, and what those did."""
    try:
        os.waitid(os.P_ALL, 0, os.WEXITED | os.WNOHANG | os.WNOWAIT)
    except ChildProcessError:
        return  # it has none, as most that only said what their driver is
    import psutil

    for one in psutil.Process().children(recursive=True):
        with contextlib.suppress(psutil.Error):
            one.kill()


def _open(held: _Held) -> Session:
    if held.session is None:
        raise session_error("The session is not open.")
    return held.session


def _either(one: Cancelled, other: Cancelled) -> Cancelled:
    """What is given up as either of two is."""
    both = Cancelled()
    one.then(both.set)
    other.then(both.set)
    return both


def _id(call: Call, name: str) -> str:
    """An id a call names, which is read before the rest of it is."""
    said = call.params.get(name)
    if not isinstance(said, str) or not said:
        raise unread(name)
    return said
