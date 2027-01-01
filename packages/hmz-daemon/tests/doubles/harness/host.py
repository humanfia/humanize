"""What the host of the harness drivers refuses, refused by a double alike and in its words.

It keeps what the calls before have come to: which sessions are open, what each is busy with, and
what the conversation of each is cut from. What a double does with a call that is let through is its
own; that a kept conversation is where it is said to be is the double's to say too, as only it knows
how it keeps one.
"""

import contextlib
import dataclasses
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

#: The hooks whose answer decides whether a tool runs.
GATES = {"pre_tool_use", "permission_request"}


class RefusedError(Exception):
    def __init__(self, kind: str, why: str, **fields: object) -> None:
        super().__init__(why)
        self.data = {"kind": kind, **fields}


@dataclasses.dataclass(eq=False)
class Conversation:
    """One conversation of a harness: whether it has a name yet, and how many turns it was sent.

    One gone on with in its place has the one it had.
    """

    named: bool = False
    sent: int = 0


@dataclasses.dataclass(frozen=True)
class Origin:
    """A conversation as it stood when a copy of it was asked for."""

    session: "Session"
    conversation: Conversation
    placement: dict[str, Any]
    where: str
    landed: bool
    sent: int


@dataclasses.dataclass(eq=False)
class Session:
    """A session, from the call that opens it on."""

    asked: dict[str, Any]
    busy: str = "being opened"
    is_open: bool = False
    conversation: Conversation = dataclasses.field(default_factory=Conversation)
    placement: dict[str, Any] = dataclasses.field(default_factory=dict)
    #: Where its owner starts its CLI, as it says it.
    runs: dict[str, Any] = dataclasses.field(default_factory=dict)
    origin: Origin | None = None
    carries: dict[str, Any] | None = None

    @property
    def regains(self) -> bool:
        return bool(self.asked.get("regain"))

    def cut_from(self) -> Origin:
        """What a copy of it asked for now is cut from: what its own is still to be cut from."""
        if self.origin is not None and not self.conversation.named:
            return self.origin
        now = self.conversation
        where = self.runs["where"]
        return Origin(self, now, self.placement, where, now.named, now.sent)


class Host:
    """What serves the calls of one process.

    Args:
      manifest: What the package says of itself.

    Attributes:
      forks: Whether its harness makes a copy of a conversation, as it stands.
      counting: How well what a turn spends is counted: `accounted` or `exact`.
    """

    def __init__(self, manifest: dict[str, Any]) -> None:
        self.id: str = manifest["id"]
        self.names = {self.id, *manifest["driver"].get("aliases", [])}
        self.mixins = {*manifest["driver"].get("agent-mixins", [])}
        self.works: bool = manifest["driver"].get("environment", True)
        both = ["cli", "mcp"] if self.works else ["mcp"]
        self.reflective = {*manifest["driver"].get("reflective", both)}
        makes = bool({"fork", "fork-in-place"} & self.mixins)
        self.forks: Callable[[], bool] = lambda: makes
        self.counting = "accounted"
        self.lock = threading.Lock()
        self.sessions: dict[str, Session] = {}
        self.used: set[tuple[str, str]] = set()

    # ------------------------------------------------------------------ as it is read

    def claims(self, method: str, params: dict[str, Any]) -> Session | None:
        """Takes what a call is about, in the order the calls came.

        Returns:
          The session nothing else may be done to until the call is over, where there is one.
        """
        id_ = params.get("session_id", "")
        with self.lock:
            match method:
                case "session.open":
                    return self._begins(id_, params)
                case "session.move":
                    return self._claimed(id_, "being moved")
                case "session.keep":
                    return self._claimed(id_, "being kept")
                case "turn.start":
                    session = self._claimed(id_, "taking a turn")
                    if ("turn", params["turn_id"]) in self.used:
                        session.busy = ""
                        why = f"There was a turn {params['turn_id']} before."
                        raise RefusedError("Conflict", why)
                    self.used.add(("turn", params["turn_id"]))
                    return session
                case "turn.steer":
                    if "steering" not in self.mixins:
                        raise unsupported(f"{self.id} cannot be steered")
                    self._held(id_)
                case "session.natives":
                    self._held(id_)
                case "session.close":
                    self.sessions.pop(id_, None)
        return None

    def _begins(self, id_: str, params: dict[str, Any]) -> Session:
        if id_ in self.sessions or ("session", id_) in self.used:
            raise RefusedError("Conflict", f"There was a session {id_} before.")
        of = self.sessions.get(params.get("fork_of", ""))
        # As it stands now: a turn it is sent after this is no part of the copy.
        origin = of.cut_from() if of is not None and of.is_open else None
        session = Session(params, origin=origin, carries=params.get("carry_on"))
        self.sessions[id_] = session
        return session

    def _held(self, id_: str) -> Session:
        held = self.sessions.get(id_)
        if held is None or not held.is_open:
            raise RefusedError("NotFound", f"There is no session {id_}.")
        return held

    def _claimed(self, id_: str, doing: str) -> Session:
        held = self._held(id_)
        if held.busy:
            raise RefusedError("Conflict", f"The session {id_} is {held.busy}.")
        held.busy = doing
        return held

    # --------------------------------------------------------------- as it is carried out

    @contextlib.contextmanager
    def serving(
        self, method: str, params: dict[str, Any], session: Session | None
    ) -> Iterator[None]:
        """Refuses a call the host would, and otherwise has what comes of it known here."""
        try:
            match method, session:
                case "session.open", Session():
                    self._opens(params, session)
                    yield
                    self._opened(params["session_id"], session)
                case "session.move", Session():
                    placement, runs = params["placement"], params["runs"]
                    stays = self._stays(session, params)
                    origin = self._moves(session, placement, runs, stays=stays)
                    yield
                    if not stays:
                        session.conversation = Conversation()
                        session.origin = origin
                    session.placement, session.runs = placement, runs
                case "session.keep", Session():
                    if session.runs["where"] != "here":
                        why = "keeps a conversation on another machine, not here"
                        raise unsupported(f"{self.id} {why}")
                    if not session.conversation.named:
                        why = f"{self.id}: the session has not been named yet"
                        raise RefusedError("SessionError", why)
                    yield
                case "turn.start", Session():
                    self._turns(params, session)
                    session.conversation.sent += 1
                    yield
                    session.origin = session.carries = None
                case _:
                    yield
        finally:
            if session is not None:
                with self.lock:
                    id_ = params["session_id"]
                    if not session.is_open and self.sessions.get(id_) is session:
                        del self.sessions[id_]
                    session.busy = ""

    def named(self, id_: str) -> None:
        """Has the conversation of a session be one its harness has named."""
        if (session := self.sessions.get(id_)) is not None:
            session.conversation.named = True

    def _opens(self, params: dict[str, Any], session: Session) -> None:
        agent = params["agent"]
        if agent["harness"] not in self.names and self.id != "acp":
            why = f"agent.harness: {agent['harness']} is not driven by {self.id}"
            raise RefusedError("InvalidParams", why)
        if agent.get("memory_dir") is not None and "memory" not in self.mixins:
            raise unsupported(f"{self.id} does not support scoped memory")
        origin = session.origin
        if (of := params.get("fork_of")) is not None:
            if origin is None:
                why = f"There is no session {of} to fork."
                raise RefusedError("SessionError", why)
            was = origin.session.asked
            if _signed(was["agent"]) != _signed(agent):
                why = "agent: a fork is of the harness and account of its original"
                raise RefusedError("InvalidParams", why)
            if was["sessions"] != params["sessions"]:
                why = "sessions: a fork is kept where its original is"
                raise RefusedError("InvalidParams", why)
        for mode, given in (("mcp", params["tools"]), ("cli", params["clis"])):
            if given and mode not in self.reflective:
                why = f"{self.id} takes no {mode}-mode tools of a flow's own"
                raise unsupported(why)
        if origin is not None:
            self._reaches(origin, params["placement"], "fork")
        if session.carries is not None:
            self._keeps_to(session)
        self._lands(session, params["placement"], params["runs"], origin)
        session.placement, session.runs = params["placement"], params["runs"]

    def _opened(self, id_: str, session: Session) -> None:
        with self.lock:
            # Closed meanwhile, its opening is given up.
            if self.sessions.get(id_) is not session:
                raise RefusedError("Cancelled", "It was closed as it was opened.")
            session.is_open = True
            self.used.add(("session", id_))

    def _keeps_to(self, session: Session) -> None:
        """Refuses a kept conversation the harness cannot carry on, wherever it works."""
        kept, agent = session.carries, session.asked["agent"]
        assert kept is not None
        same = kept["harness"] == agent["harness"] or (
            self.id != "acp" and kept["harness"] in self.names
        )
        if not same:
            why = f"cannot carry on a conversation {kept['harness']} kept"
            raise unsupported(f"{self.id} {why}")
        if session.regains:
            sessions = session.asked["sessions"]
            if sessions and Path(kept["at"]).parent != Path(sessions):
                why = (
                    f"the session cannot go on with {kept['id']}: it is kept at {kept['at']}, "
                    f"which is not among the sessions of {sessions}"
                )
                raise RefusedError("SessionError", why)
            session.conversation.named = True
        elif not self.forks():
            raise unsupported(f"{self.id} cannot fork a session")

    def _reaches(self, origin: Origin, to: dict[str, Any], doing: str) -> None:
        """Refuses to carry a conversation on where it cannot go."""
        if not origin.landed:
            why = f"the session to {doing} has taken no turn to carry on from"
            raise RefusedError("SessionError", why)
        if not self.forks():
            raise unsupported(f"{self.id} cannot {doing} a session")
        was = origin.placement
        if _machine(was) != _machine(to):
            raise unsupported(
                f"{self.id} cannot {doing} a session onto another machine"
            )
        if was["workdir"] != to["workdir"] and "fork" not in self.mixins:
            raise unsupported(
                f"{self.id} cannot {doing} a session into another workdir"
            )

    def renames(self, params: dict[str, Any]) -> bool:
        """Whether a session that is being moved goes on in a conversation of its own there."""
        return not self._stays(self.sessions[params["session_id"]], params)

    def _stays(self, session: Session, params: dict[str, Any]) -> bool:
        """Whether its CLI goes on where it is, in the same home and the same directory."""
        was, to, runs = session.placement, params["placement"], params["runs"]
        same = _machine(was) == _machine(to) and was["workdir"] == to["workdir"]
        lasts = ("where", "cwd", "home", "kept")
        return same and all(session.runs[one] == runs[one] for one in lasts)

    def _moves(
        self,
        session: Session,
        to: dict[str, Any],
        runs: dict[str, Any],
        *,
        stays: bool,
    ) -> Origin | None:
        """What its conversation is cut from once it is moved."""
        named = session.conversation.named
        if named and session.runs["where"] != runs["where"]:
            raise self._elsewhere()
        if stays:
            return session.origin
        origin = session.cut_from() if named else session.origin
        if origin is not None:
            self._reaches(origin, to, "move")
        self._lands(session, to, runs, origin)
        return origin

    def _elsewhere(self) -> RefusedError:
        why = "carries a session on only where its harness first ran"
        return unsupported(f"{self.id} {why}")

    def _lands(
        self,
        session: Session,
        to: dict[str, Any],
        runs: dict[str, Any],
        origin: Origin | None,
    ) -> None:
        """Refuses a session what it cannot have where its owner starts its CLI."""
        is_here = runs["where"] == "here"
        copies = session.carries is not None and not session.regains
        if copies and not is_here:
            raise unsupported(
                f"{self.id} cannot carry a kept conversation onto another machine its CLI "
                "runs on"
            )
        if origin is not None and origin.where != runs["where"]:
            raise self._elsewhere()
        gates = GATES & {*session.asked["hooks"]}
        if not is_here and gates:
            raise _ungated(gates)
        if not is_here and session.asked["agent"].get("memory_dir") is not None:
            raise unsupported(
                f"{self.id} scopes its own memory to this machine's run directory only where "
                "this machine starts it"
            )
        mirrored = to["driver"] != "local" and runs["cwd"] != to["workdir"]
        if copies and mirrored and "fork" not in self.mixins:
            raise unsupported(
                f"{self.id} cannot carry a kept conversation into a mirror of another "
                "machine's work"
            )

    def _turns(self, params: dict[str, Any], session: Session) -> None:
        """Refuses a turn that cannot be taken as it is asked for, before anything is sent."""
        if params.get("goal") and "goal-command" not in self.mixins:
            raise unsupported(f"{self.id} has no goal command")
        strictness = session.asked["agent"]["strictness"]
        exact = self.counting == "exact" or strictness != "exact"
        if params.get("strictly_capped") and not exact:
            raise RefusedError(
                "HarnessUnrecoverable",
                "what this turn spends cannot be counted as well as a strict cost cap takes",
            )
        origin = None if session.conversation.named else session.origin
        if origin is not None and origin.conversation.sent != origin.sent:
            why = "the session this one was forked from has taken a turn since; fork it again"
            raise RefusedError("SessionError", why)
        gates = GATES & {*params["hooks"]}
        if session.runs["where"] != "here" and gates:
            raise _ungated(gates)


def unsupported(why: str) -> RefusedError:
    return RefusedError("UnsupportedOperation", why)


def _ungated(gates: set[str]) -> RefusedError:
    named = " and a ".join(sorted(gates))
    return unsupported(
        f"a {named} hook cannot gate the tools of a CLI on another machine"
    )


def _signed(agent: dict[str, Any]) -> tuple[str, str]:
    return agent["harness"], (agent.get("account") or {}).get("name", "")


def _machine(placement: dict[str, Any]) -> tuple[str, str]:
    """Which machine a session works on, which nothing says how to reach."""
    return placement["driver"], placement["provider"]
