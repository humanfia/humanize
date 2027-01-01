"""One session of the owner's: its engine agent, its conversation and where both work."""

from __future__ import annotations

import contextlib
import shutil
import threading
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from hmz.drivers._internal.wire import Fault

from . import landing
from .channel import Channel
from .cutting import Origin
from .faults import session_error, told, unsupported
from .moments import Moments, Program, Tool
from .placing import apart, runs_at
from .printing import Printer
from .recorded import Record
from .waiting import waited

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from hmz.coganchor.agents import AgentBase, AgentConfig, Event, SessionBase, Usage
    from hmz.coganchor.machines import MachineConfig
    from hmz.coganchor.owned import Owned, Owner, Runs
    from hmz.coganchor.prices import Listing
    from hmz.coganchor.types import Billing, Counting
    from hmz.drivers._internal.peer import Cancelled, Peer

    from . import params
    from .asking import Machines
    from .configuring import Agent
    from .placing import Placement

__all__ = ["Session"]


class Session:
    """A session, whose calls that change it the host makes one at a time.

    Attributes:
      id: What the owner calls it.
      agent: What it was opened as.
      engine: The engine's agent, which is this session's alone.
      conversation: The engine's conversation.
      channel: The wire of the turn in flight, or else of the last one, or None before any.
      printer: What tells the owner the lines its CLI writes to its standard error.
      hung: The hooks that decide how the CLI is started, as they are hung.
      placement: Where it works.
      steering: Held while a word is put into the CLI, and for a turn to begin.
      unasked: Whether a new turn was taken that no attempt has got as far as the engine with:
        one that goes on with it is its first there.
    """

    engine: AgentBase
    conversation: SessionBase

    def __init__(
        self,
        id_: str,
        agent: Agent,
        peer: Peer,
        machines: Machines,
        *,
        placement: Placement,
        permission: params.Permission,
        prices: Listing,
        asked: params.SessionOpen,
        origin: Origin | None,
        owner: Owner | None = None,
    ) -> None:
        self.id = id_
        self.agent = agent
        self.placement = placement
        self.hung = frozenset[str](asked.hooks)
        self.channel: Channel | None = None
        account = asked.agent.account
        self.printer = Printer(peer, id_, {} if account is None else account.env)
        self.sessions = asked.sessions
        self._owner = owner
        #: Where and how the owner runs its CLI, where that starts it.
        self._runs = asked.runs
        self._peer = peer
        self._machines = machines
        self._permission = permission
        self._prices = prices
        self._skills = [(one.name, Path(one.at)) for one in asked.skills]
        self._tools = [
            Tool(one.name, one.about, one.takes, self) for one in asked.tools
        ]
        self._programs = [Program(one, self) for one in asked.clis]
        #: The kept conversation it carries on, until a turn has cut one of its own from it: a
        #: session moved before that is cut from it again, wherever it moves to.
        self._carries = asked.carry_on
        #: Whether it goes on with that one in its place, as its own of a process that is gone.
        self._regains = asked.regain
        #: What its conversation is to be cut from, until a turn has: the session it is a fork
        #: of, or itself before it moved.
        self._origin = origin
        #: What it has moved on from, kept until it closes: a conversation moved is a fork, cut
        #: from the one before by the turn after.
        self._left: list[tuple[AgentBase, SessionBase]] = []
        kept_in = Path(asked.sessions) if asked.sessions else None
        self._epic = Record(peer, id_, kept_in, self._ran)
        self._moments = Moments(self)
        self.steering = threading.Lock()
        self.unasked = False
        #: Set once the attempt that opened last is over.
        self._attempted = threading.Event()
        self._attempted.set()

    @property
    def carries(self) -> str:
        """The kept conversation it carries on, until a turn has landed.

        Whether its CLI still has it, only that turn may say.
        """
        return "" if self._carries is None else self._carries.id

    @property
    def cut_from(self) -> str:
        """The conversation its own is still to be cut from, until a turn has."""
        origin = self._origin
        if origin is None or self.conversation.named is not None:
            return ""
        return origin.conversation.named or ""

    @property
    def resumes(self) -> str:
        """That conversation, where it is gone on with in its place."""
        return self.carries if self._regains else ""

    @property
    def offers(self) -> bool:
        """Whether its agent is offered tools of the flow's own."""
        return bool(self._tools)

    # ---------------------------------------------------------------------- opening

    def opens(self, cancelled: Cancelled) -> None:
        """Makes its agent and its conversation, which starts no CLI until its first turn.

        Raises:
          Fault: What refuses it.
        """
        origin, kept = self._origin, self._carries
        if origin is not None:
            origin.reaches(self.agent, self.placement, doing="fork")
        if kept is not None:
            self._keeps_to(kept)
        self.engine, self.conversation = self._built(
            self.placement,
            cancelled,
            origin=origin,
            kept=kept,
        )
        self._offers(self.engine, self.conversation, self.placement)
        self._listens()

    def _keeps_to(self, kept: params.Kept) -> None:
        """Refuses a kept conversation the harness cannot carry on, wherever it works."""
        agent = self.agent
        same = kept.harness == agent.said.harness or (
            agent.served.id != "acp" and agent.served.answers(kept.harness)
        )
        if not same:
            raise unsupported(
                f"{agent.harness} cannot carry on a conversation {kept.harness} kept"
            )
        if self._regains:
            if self.sessions and Path(kept.at).parent != Path(self.sessions):
                raise session_error(
                    f"the session cannot go on with {kept.id}: it is kept at {kept.at}, "
                    f"which is not among the sessions of {self.sessions}"
                )
            if agent.profile is not None and not agent.profile.resumes:
                raise unsupported(f"{agent.harness} cannot go on with a session")
            return
        if agent.profile is None or not agent.profile.forks:
            raise unsupported(f"{agent.harness} cannot fork a session")

    def _built(
        self,
        placement: Placement,
        cancelled: Cancelled,
        *,
        origin: Origin | None,
        kept: params.Kept | None,
    ) -> tuple[AgentBase, SessionBase]:
        """An agent of its own where it works, and its conversation there."""
        agent = self.agent
        if self._owner is not None:
            return self._given(self._owner, placement, cancelled, origin, kept)
        cwd = placement.opened_at()
        config = waited(
            lambda: agent.settled(
                self._permission, placement, self.hung, placement.machine
            ),
            cancelled,
        )
        # A copy is cut here, where what it is cut from is. One gone on with in its place is
        # where the harness was: here, if it is found here, or wherever that is decided anew.
        here = kept is not None and (
            not self._regains
            or (
                placement.harness.kind == "auto"
                and self._had_here(kept, config, placement)
            )
        )
        machine = landing.landed(
            agent,
            placement,
            config,
            self._machines,
            cancelled,
            hung=self.hung,
            was=None if origin is None else origin.machine,
            follows=origin is not None,
            carrying=here,
        )
        if machine is None and (why := waited(agent.missing, cancelled)):
            raise told("HarnessNotInstalled", why)
        # Its fence drawn again for the machine it was put on: around the mirror of the work
        # here, for a CLI run here in one.
        return waited(
            lambda: self._made(
                agent.settled(self._permission, placement, self.hung, machine),
                placement,
                cwd,
                origin,
                kept,
            ),
            cancelled,
            undo=lambda made: _stopped(*made),
        )

    def _given(
        self,
        owner: Owner,
        placement: Placement,
        cancelled: Cancelled,
        origin: Origin | None,
        kept: params.Kept | None,
    ) -> tuple[AgentBase, SessionBase]:
        """The same, of a CLI the owner starts where it says, held as it says."""
        from .owning import held

        agent = self.agent
        owned = held(
            owner, self.id, self._runs, self._permission, placement, agent.profile
        )
        here = owned.runs.where == "here"
        if kept is not None and not self._regains and not here:
            raise unsupported(
                f"{agent.harness} cannot carry a kept conversation onto another machine its "
                "CLI runs on"
            )
        if origin is not None and origin.where != owned.runs.where:
            raise unsupported(
                f"{agent.harness} carries a session on only where its harness first ran"
            )
        if not here:
            landing.ungated(agent, self.hung)
        if why := waited(lambda: agent.missing(here=here), cancelled):
            raise told("HarnessNotInstalled", why)
        config = waited(
            lambda: agent.settled(
                self._permission, placement, self.hung, None, owned=True
            ),
            cancelled,
        )
        if not here and agent.stays(config):
            if placement.harness.kind == "env":
                raise landing.remembering(agent, placement, config)
            # Its owner opens it again where it can.
            raise unsupported(
                f"{agent.harness} keeps its own memory as it was asked to only where it runs "
                "on this machine"
            )
        return waited(
            lambda: self._made(
                config, placement, owned.runs.cwd, origin, kept, owned=owned
            ),
            cancelled,
            undo=lambda made: _stopped(*made),
        )

    def _had_here(
        self, kept: params.Kept, config: AgentConfig, placement: Placement
    ) -> bool:
        """Whether a CLI here holds a conversation of its run's.

        Among those of the run, as the owner says; or where the CLI keeps its own, as it does
        where none are kept with the run.
        """
        kind = self.agent.kind
        if kind.has(Path(kept.at), kept.id):
            return True
        try:
            engine = self.agent.asked(config)
        except ValueError:
            return False  # which building the session's own says
        engine.env_vars = dict(placement.harness.env_vars or {})
        engine.epic = self._epic
        own = engine.kept()
        return own is not None and kind.has(own, kept.id)

    def _made(
        self,
        config: AgentConfig,
        placement: Placement,
        cwd: str | None,
        origin: Origin | None,
        kept: params.Kept | None,
        *,
        owned: Owned | None = None,
    ) -> tuple[AgentBase, SessionBase]:
        from hmz.coganchor.agents.skills import Loaded

        landing.crossed(self.agent, config.machine, cwd)
        engine = self.agent.builds(
            config,
            prices=self._prices,
            env_vars=placement.harness.env_vars,
            owned=owned,
        )
        engine.loads(Loaded(name=name, at=at) for name, at in self._skills)
        engine.epic = self._epic
        engine.errors_to = self.printer
        try:
            if kept is not None and self._regains:
                return engine, engine.resume(kept.id, cwd)
            if kept is not None:
                held = engine.recall(kept.id, Path(kept.at), cwd)
                self._mirrored(
                    held,
                    mirrored=apart(config.machine)
                    if owned is None
                    else owned.afar
                    and owned.runs.where == "here"
                    and owned.runs.cwd != str(placement.workdir),
                )
                return engine, held.fork()
            if origin is not None:
                return engine, origin.conversation.fork(into=engine, cwd=cwd)
            return engine, engine.new(cwd)
        except BaseException as why:
            with contextlib.suppress(Exception):
                engine.stop()
            if isinstance(why, NotImplementedError):
                said = unsupported(str(why))
                is_afar = owned is not None and owned.runs.where != "here"
                if is_afar and placement.harness.kind == "env":
                    said = landing.refused(self.agent, placement, said)
                raise said from why
            if isinstance(why, (RuntimeError, ValueError, OSError)):
                does = "go on" if self._regains and kept is not None else "be forked"
                raise session_error(f"the session cannot {does}: {why}") from why
            raise

    def _mirrored(self, held: SessionBase, *, mirrored: bool) -> None:
        """Refuses to carry a conversation on in a mirror its CLI would not find it in.

        One that forks only in the directory a conversation was had in, in a mirror named for
        this run's environment.
        """
        if mirrored and not type(held).forks_elsewhere:
            held.close()
            raise unsupported(
                f"{self.agent.harness} cannot carry a kept conversation into a mirror of "
                "another machine's work"
            )

    def _offers(
        self, engine: AgentBase, conversation: SessionBase, placement: Placement
    ) -> None:
        """Has an agent made for it offered the flow's own tools, or ends one that cannot be.

        Raises:
          Fault: UnsupportedOperation, where its CLI cannot be offered them where it runs.
        """
        try:
            # A fork comes with its original's, which are the original's owner's to answer.
            if self._tools or conversation.tools:
                conversation.offers(self._tools)
            if self._programs or conversation.clis:
                conversation.shelves(self._programs)
        except BaseException as why:
            _stopped(engine, conversation)
            if not isinstance(why, NotImplementedError):
                raise
            said, runs = unsupported(str(why)), engine.runs
            is_afar = runs is not None and runs.where != "here"
            if is_afar and placement.harness.kind == "env":
                said = landing.refused(self.agent, placement, said)
            raise said from why

    def _listens(self) -> None:
        """Has what its agent says, spends and asks reach the owner."""
        self._moments.hangs(self.hung)
        self.engine.watch(self._heard)
        self.conversation.bills(self._bills)
        self.conversation.pid_told(self.hosts)

    def _ran(self, engine: AgentBase) -> str | None:
        """Where an agent of its own runs its CLI, where that was left to be decided here."""
        if self._owner is not None:
            return None  # Which it decided, and records.
        if self.placement.harness.kind != "auto" or self.placement.machine is None:
            return None
        return "env" if runs_at(engine.config.machine)[0] else "local"

    def _heard(
        self, agent: AgentBase, session: SessionBase | None, event: Event
    ) -> None:
        del session
        if agent is self.engine and self.channel is not None:
            self.channel.tells(event)

    def hosts(self) -> None:
        """Tells the owner the process its CLI runs in, where another program started that."""
        if self._owner is not None:
            return  # Which started it.
        pid = self.conversation.pid_here
        if pid is not None and self.channel is not None:
            self.channel.runs(pid)

    def _bills(
        self, agent: AgentBase
    ) -> Callable[[Mapping[str, Usage], Counting, Billing], None]:
        # Bound as the attempt opens: what it reports after its turn is still that turn's.
        channel = self.channel
        return _unbilled if channel is None else channel.attempts(agent.counting)

    # ------------------------------------------------------------------------ a turn

    @property
    def machine(self) -> MachineConfig | None:
        """Where its CLI's turns land."""
        return self.engine.config.machine

    def turns(self, turn_id: str) -> Channel:
        """The wire of a turn, which its attempt is to open on."""
        return Channel(self._peer, self.id, turn_id)

    def attempts(
        self, channel: Channel, over: threading.Event, cancelled: Cancelled
    ) -> None:
        """Has what the CLI says and asks go to a turn's wire from now on.

        Once the attempt before is over: one that was interrupted may outlive its turn, and
        what its CLI still says and reaches for is of that turn.

        Raises:
          Fault: Cancelled, where the turn was given up first.
        """
        before = self._attempted
        if not before.is_set():
            waited(before.wait, cancelled)
        self._attempted, self.channel = over, channel

    def follows(self) -> None:
        """Refuses a first turn whose conversation can no longer be cut as it was asked for.

        Raises:
          Fault: SessionError.
        """
        if self._origin is not None and self.conversation.named is None:
            self._origin.follows()

    def settles(self, hung: frozenset[str]) -> None:
        """Sets the CLI up for the hooks hung now, started again where that takes it.

        Raises:
          Fault: UnsupportedOperation, where one would gate the tools of a CLI driven on
            another machine.
        """
        agent, was, runs = self.agent, self.engine.config, self.engine.runs
        if runs_at(was.machine)[0] if runs is None else runs.where != "here":
            try:
                landing.ungated(agent, hung)
            except Fault as why:
                raise landing.refused(agent, self.placement, why) from why
        self._moments.gates(hung)
        if hung == self.hung:
            return
        now = agent.settled(
            self._permission,
            self.placement,
            hung,
            was.machine,
            base=was,
            owned=self._owner is not None,
        )
        if now != was:
            if getattr(now, "features", ()) != getattr(was, "features", ()):
                # An argument of the server its turns run on.
                self.conversation.starts_again()
            self.engine.reconfigure(now)
        self.hung = hung

    def cut_loose(self) -> None:
        """Lets go of what its first turn cut its conversation from."""
        self._origin = self._carries = None

    # ----------------------------------------------------------------------- between

    def origin(self) -> Origin:
        """What a copy of its conversation asked for now is cut from.

        Which is what its own is still to be cut from, where no turn has yet.
        """
        conversation = self.conversation
        if self._origin is not None and conversation.named is None:
            return self._origin
        try:
            landed = bool(conversation.id)
        except RuntimeError:
            landed = False
        return Origin(
            agent=self.agent,
            conversation=conversation,
            placement=self.placement,
            machine=self.machine,
            sessions=self.sessions,
            landed=landed,
            sent=conversation.sent,
            where="" if self.engine.runs is None else self.engine.runs.where,
        )

    def moves(
        self,
        placement: Placement,
        cancelled: Cancelled,
        runs: params.Runs | None = None,
    ) -> bool:
        """Has its next turns work somewhere else, and says whether in a new conversation.

        In the same place nothing moves, but for a harness asked to run elsewhere before its
        first turn. Anywhere else the conversation carries on as a fork of itself, from an
        agent of its own built there; one that has taken no turn starts afresh there, unless
        it goes on with a conversation in its place.

        Args:
          placement: Where to.
          cancelled: Whether the call was given up.
          runs: Where and how the owner runs its CLI there, where that starts it.

        Raises:
          Fault: What refuses it, which leaves it where it was.
        """
        if self._owner is None:
            return self._moves(placement, cancelled)
        before, self._runs = self._runs, runs
        try:
            return self._goes(self._owner, placement, cancelled)
        except BaseException:
            self._runs = before
            raise

    def _goes(
        self,
        owner: Owner,
        placement: Placement,
        cancelled: Cancelled,
    ) -> bool:
        """The same, for a CLI the owner starts.

        One that works in the same place in the same way is only told what else its next process
        is started with, and started again where that is anything new.
        """
        from .owning import held

        agent, was = self.agent, self.placement
        owned = held(
            owner, self.id, self._runs, self._permission, placement, agent.profile
        )
        now, then = owned.runs, cast("Runs", self.engine.runs)
        named = self.conversation.named is not None
        if named and now.where != then.where:
            raise unsupported(
                f"{agent.harness} carries a session on only where its harness first ran"
            )
        same = was.machine == placement.machine and was.workdir == placement.workdir
        where = (now.where, now.cwd, now.home, now.kept)
        if same and where == (then.where, then.cwd, then.home, then.kept):
            self.engine.owned = owned
            self.engine.env_vars = dict(placement.harness.env_vars or {})
            if now != then or was.harness.env_vars != placement.harness.env_vars:
                self.conversation.starts_again()
            self.placement = placement
            return False
        return self._rebuilt(placement, cancelled, named=named)

    def _moves(self, placement: Placement, cancelled: Cancelled) -> bool:
        """The same, for a CLI this process starts."""
        was, agent = self.placement, self.agent
        named = self.conversation.named is not None
        there = was.harness.kind, was.harness.on
        same = was.machine == placement.machine and was.workdir == placement.workdir
        if same and (named or there == (placement.harness.kind, placement.harness.on)):
            now = waited(
                lambda: agent.settled(
                    self._permission,
                    placement,
                    self.hung,
                    self.machine,
                    base=self.engine.config,
                ),
                cancelled,
            )
            if there != (placement.harness.kind, placement.harness.on):
                landing.landed(
                    agent,
                    placement,
                    now,
                    self._machines,
                    cancelled,
                    hung=self.hung,
                    was=self.machine,
                    follows=True,
                )
            if was.harness.env_vars != placement.harness.env_vars:
                # Where its account is reached, which its fence lets it to, may be one of them.
                self.engine.reconfigure(now)
                self.engine.env_vars = dict(placement.harness.env_vars)
                self.conversation.starts_again()
            self.placement = placement
            return False
        return self._rebuilt(placement, cancelled, named=named)

    def _rebuilt(
        self, placement: Placement, cancelled: Cancelled, *, named: bool
    ) -> bool:
        """Goes on in a conversation of its own there, cut from the one it has had so far."""
        # A conversation gone on with in its place is there to be cut from, as one that has
        # taken a turn is.
        origin = self.origin() if named else self._origin
        if origin is not None:
            origin.reaches(self.agent, placement, doing="move")
        engine, conversation = self._built(
            placement,
            cancelled,
            origin=origin,
            kept=None if origin is not None else self._carries,
        )
        # Before anything of the one it has is let go of: refused there, it stays where it is.
        self._offers(engine, conversation, placement)
        self._left.append((self.engine, self.conversation))
        self._moments.lets_go()
        self.engine, self.conversation = engine, conversation
        self.placement, self._origin = placement, origin
        self._listens()
        return True

    def keeps(self, sessions: Path) -> dict[str, str]:
        """Copies its conversation as it stands, for another session to carry on.

        Raises:
          Fault: UnsupportedOperation, where it cannot be kept here; SessionError, where there
            is nothing to keep.
        """
        from hmz.coganchor.agents.base import KEPT, afar

        harness = self.agent.harness
        if afar(self.machine):
            raise unsupported(
                f"{harness} keeps a conversation on another machine, not here"
            )
        named = self.conversation.named
        if named is None:
            raise session_error(f"{harness}: the session has not been named yet")
        cli = self.engine.backend if self.agent.profile is None else self.agent.named
        into = sessions / cli / KEPT / uuid.uuid4().hex
        try:
            self.conversation.keep(into)
        except BaseException as why:
            shutil.rmtree(into, ignore_errors=True)
            if isinstance(why, NotImplementedError):
                raise unsupported(str(why)) from why
            if isinstance(why, (RuntimeError, OSError, ValueError)):
                raise session_error(f"the session cannot be kept: {why}") from why
            raise
        return {"harness": self.agent.said.harness, "id": named, "at": str(into)}

    def natives(self) -> list[dict[str, str]]:
        """The native input its harness takes in a chat."""
        return [
            {
                "sigil": one.sigil,
                "name": one.name,
                "about": one.about,
                "how": one.how,
            }
            for one in self.conversation.natives()
        ]

    def fence(self) -> dict[str, Any] | None:
        """What a command run beside it is held to, or None for nothing."""
        from hmz.coganchor.launch import Launch

        fence = self.engine.fenced()
        if fence is None or fence.open:
            return None
        backend = self.engine.config.fence_backend
        return Launch(()).fenced(fence, sandbox=backend).fence

    def closes(self) -> None:
        """Lets go of its conversations and of the CLIs serving them."""
        for made in [(self.engine, self.conversation), *self._left]:
            _stopped(*made)
        if self._owner is not None:
            self._owner.leaves(self.id)
        self.printer.closes()
        self._left = []
        self.cut_loose()


def _unbilled(
    charged: Mapping[str, Usage], counting: Counting, billing: Billing
) -> None:
    """Charges nobody, for an attempt opened before any turn, which nothing was sent for."""
    del charged, counting, billing


def _stopped(engine: AgentBase, conversation: SessionBase) -> None:
    """Lets go of one conversation and of the CLI serving it, whatever either raises."""
    with contextlib.suppress(Exception):
        conversation.close()
    with contextlib.suppress(Exception):
        engine.stop()
