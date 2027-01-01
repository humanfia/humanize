"""One `codex app-server`, and the conversation with it: every turn of an agent on it.

The process this driver starts for an agent and speaks JSON-RPC to over its stdio
(:class:`_AppServer`): introduced, asked what its requirements allow, sent each thread's turns
and steers, and read for what each of them says back -- the stream shared out to whichever
turn a message is about. Driven by :mod:`.agent`.
"""

# The agent and its sessions hold it as their own, which is what the underscore keeps out of
# the package rather than out of them.
# pyright: reportPrivateUsage=false

from __future__ import annotations

import collections
import contextlib
import itertools
import json
import os
import queue
import signal
import subprocess
import threading
import time
import weakref
from collections import Counter, deque
from dataclasses import dataclass, field
from typing import IO, TYPE_CHECKING, Any, cast

from hmz.harnessdrivers.engine import (
    BACKGROUND_CLEANUP as _DEFAULT_BACKGROUND_CLEANUP,
)
from hmz.harnessdrivers.engine import (
    BACKGROUND_WAIT as _DEFAULT_BACKGROUND_WAIT,
)
from hmz.harnessdrivers.engine import (
    AgentBase,
    BackgroundWait,
    Event,
    Failed,
    Moment,
    Occasion,
    Process,
    Question,
    SessionBase,
    Unrecoverable,
    Usage,
    popen,
    prices,
    signalled,
)

from . import accounted
from .background import CodexBackground
from .items import _FLEET, _NAMING, _OURS, shown
from .ledger import DEADLINE, kinds
from .settings import _Requirements, served
from .settled import (
    REPORTING,
    agents_left,
    answered,
    memory_left,
    pins,
)

if TYPE_CHECKING:
    from collections.abc import (
        Callable,
        Generator,
        Iterable,
        Iterator,
        Mapping,
    )

    from hmz.harnessdrivers.engine import Attempt

    from .agent import CodexAgent
    from .ledger import Ledger


#: Bounded background-work wait and teardown defaults for Codex app-server turns.
BACKGROUND_WAIT = _DEFAULT_BACKGROUND_WAIT
BACKGROUND_CLEANUP = _DEFAULT_BACKGROUND_CLEANUP

#: What the server calls a turn stopping to ask its user something. Every other request it
#: makes of a client is an approval, which an unattended flow does not stop for.
_ASKS = "item/tool/requestUserInput"

#: Where one reader's share of the server's stream is put. It ends in None once the server
#: has stopped, so that a reader waiting on a message that is never coming is told so instead.
type _Mailbox = queue.SimpleQueue[dict[str, Any] | None]


@dataclass
class _Running:
    """Which turn of which thread is under way, if one is.

    Written by the turn as the server names it and cleared when it ends, read by whoever wants
    to put a word in: a steer must name the thread and the turn it is for, and the server
    refuses one naming a turn that has already moved on.
    """

    thread: str | None = None
    turn: str | None = None
    #: Whether `turn/start` has been sent and not yet answered: until it is, nothing the
    #: stream says of the thread can be told apart as this turn's or a turn Codex started of
    #: its own, so it is held back here and routed once the answer names the turn.
    starting: bool = False
    pending: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    #: Whether the server has taken this turn's `turn/start`: a thread opened for a turn it
    #: refused, or went down before answering, is one it may never have kept, and not one to
    #: pick back up.
    answered: bool = False
    #: The server this turn is being taken on, bound where the turn starts rather than asked
    #: for again when there is a word to put in. The agent's server is let go of and started
    #: again whenever what it was started knowing has moved -- another account, another list
    #: of the flow's callbacks, said by any session of the agent -- and a steer aimed at the
    #: one that replaced it names a thread and a turn that server has never heard of.
    on: _AppServer | None = None
    #: The session's own book of words put into this turn, asked whenever one comes back
    #: around: the server holds every session of the agent, so the turn loop has no other way
    #: to know whose word it is reading.
    took: Callable[[str], str | None] | None = None
    #: Asked as each request of this turn comes back, which is where its budget is read: the
    #: stream's reader charges it (:meth:`_AppServer._route`), and must not cut a turn off.
    landed: Callable[[], None] | None = None
    #: The attempt this turn is taken in and the model it runs on, which what the stream says
    #: of the turn is charged to and at, late too: by then the session may be taking another
    #: turn, in another attempt, on another model.
    attempt: Attempt | None = None
    model: str = ""
    #: Whether a strict cost cap holds the turn (`SessionBase.strictly_capped`): an accounted
    #: turn's settlement then waits out the ledger's deadline for its rollout and says why a
    #: turn it cannot settle is not known, where one nothing holds is neither held up nor
    #: told about for a quality nobody reads (:meth:`_AppServer._settles`).
    strictly_capped: bool = False
    #: The session taking this turn, used to arm :class:`BackgroundWait` timers and checks.
    session: SessionBase | None = None
    #: Whether the turn received ``turn/completed`` while turn-owned background work is
    #: still running and is holding its mailbox open for late completions.
    holding: bool = False
    #: Wakes a holding turn's mailbox on interruption, close, or deadline expiry.
    wake: Callable[[str], None] | None = None


#: What the server calls each of the ways it asks a client to approve something. All three are
#: answered where the agent is allowed to ask at all, and none of them ever arrives otherwise:
#: an approval policy of `never` is the server not asking.
_APPROVALS = (
    "item/commandExecution/requestApproval",
    "item/fileChange/requestApproval",
    "item/permissions/requestApproval",
)

#: What an app server knows and cannot be told again: the account it was started as, the
#: names of the flow's own callbacks it was told about, the command it was started with and
#: what it is held to -- and where the agent's shelf was, whose command lines
#: are on its PATH only if it was anywhere (:meth:`Shelf.where`), and the flow's skills its
#: virtual home was built carrying -- and whether nothing was put around it from outside, Codex's
#: own sandbox holding what it is held to (:meth:`CodexAgent.holds`) --
#: and where the turns of an account it was launched accounted for go, None for a launch that
#: is not (:func:`~.accounted.route`). See
#: :meth:`CodexAgent._knowing`.
type _Knows = tuple[
    str,
    tuple[str, ...],
    tuple[str, ...],
    object,
    tuple[str, ...],
    tuple[str, ...],
    bool,
    accounted.Route | None,
]


#: How long a server being taken down is given to go before it is left to the operating system,
#: and how long an idle thread is given to carry a goal on by itself before the goal is over.
_STOP_SECONDS = 5.0
_QUIET_SECONDS = 60.0

#: How many turns that have ended are remembered per thread, so that what the stream says of
#: one late is neither read into the next turn nor taken for a turn Codex started of its own.
_RECENT_TURNS = 16

#: How many of a server's last lines of stderr are kept, and how long a server that stopped is
#: given to finish saying them.
_STDERR_LINES = 32
_STDERR_SECONDS = 0.2

#: The items that are an agent of Codex's own at work: one called up, and what one says while it
#: works. A server started to run none may still show either, and Codex does not always show
#: the first of them -- so both are read, off every message, before anything routes it.
_DELEGATED = (*_FLEET, "subAgentActivity")

#: What a model of Codex's own reviewing an approval in the user's place says, which is an agent
#: of its own too: its spending is written into the thread's rollout and not reported here.
_REVIEWING = ("item/autoApprovalReview/started", "item/autoApprovalReview/completed")

#: What says a turn spent what this server does not report as it was spent: a compaction of the
#: context, whose request the thread's totals do not count, and a turn the service moved to
#: another model than the one it was started on.
_COMPACTING = "contextCompaction"
_REROUTED = "model/rerouted"

#: What says a request is being made again, which an `error` the server will retry after is:
#: the try before it may have done its work and been cut off before it said what it spent.
_RETRYING = "error"

#: What an accounted thread is charged by as each response lands, in place of its running
#: totals: the response completed, with its id and its usage
#: (:mod:`.ledger`).
_COMPLETED = "rawResponse/completed"


class _AppServer:
    """A `codex app-server` of our own, spoken to in JSON-RPC over its stdio."""

    def __init__(
        self,
        argv: list[str],
        env: Mapping[str, str] | None = None,
        home: Any = None,
        errors: Callable[[IO[str]], Iterable[str]] = iter,
    ) -> None:
        """Starts the server, which its owner holds before :meth:`initialize` waits on it.

        Args:
          argv: The command that starts it, already wrapped for wherever its work is to land.
          env: The whole environment to start it in, which is this process's own less what the
            agent's provider hushes and plus what it sets, or None to inherit this one. The
            server is the agent's, so its account is the agent's too.
          home: The virtual home it is started in, which is dropped once it is down; None for
            one started in the user's own.
          errors: What reads its stderr, a line at a time.

        Raises:
          OSError: If the process cannot be started.
        """
        self._argv = argv
        #: The account this server was started as, the names of the flow's own callbacks it
        #: was told about, and what it was started with and inside, written by whoever started
        #: it: an agent that has fallen back since, whose flow offers another list now, or that
        #: has been set up as something its server reads only as it starts, starts another
        #: rather than going on talking to this one. Kept here rather than on the agent, so
        #: that two starting at once cannot leave the agent believing either is the other.
        self.knows: _Knows = ("", (), (), None, (), (), False, None)
        #: The virtual home it was started in, dropped once it is down.
        self.home = home
        #: The directory for what is temporary that it was started with, "" for none.
        self.tmpdir = (env or os.environ).get("TMPDIR", "")
        #: Whose turns run here, so that what is teed can be what nobody is watching. Held
        #: weakly: the agent holds the server, and the finalizer that takes the server down is
        #: the agent's -- so a server holding its agent back would be an agent nothing could
        #: collect, and a `codex app-server` nothing would ever reap.
        self._held: list[weakref.ref[AgentBase]] = []
        self._stopping = threading.Lock()
        self._stopped = False
        #: Whether its agent has been moved off what it was started with, and so whether it
        #: goes down once no turn is running on it. Written under `_routing`.
        self._retired = False
        self._proc = popen(
            argv,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            # Its log is nobody's: what a flow watches is the agent, which comes over stdout.
            # Only its last lines are kept, for what a server that stopped said as it went.
            stderr=subprocess.PIPE,
            encoding="utf-8",
            errors="replace",
            env=dict(env) if env else None,
            start_new_session=os.name != "nt",
        )
        #: The last lines of its stderr, which a server that stopped carries as the failure's
        #: own: codex says why it would not start there and nowhere else -- one that lost the
        #: race to create its run's state database, say, which is a turn to take again.
        self._said: collections.deque[str] = collections.deque(maxlen=_STDERR_LINES)
        self._draining = threading.Thread(
            target=self._drain, args=(errors,), daemon=True
        )
        self._draining.start()
        self._pending = itertools.count(1)
        self._writing = threading.Lock()  # a line is written whole or not at all
        #: What the requirements this Codex runs under allow, read as it is introduced to and
        #: added to by every call refused for them after, so that one refusal is the whole
        #: cost of finding out rather than one per turn.
        self.requires = _Requirements()
        #: What each thread has spent so far, by kind, as the server counts it: a running
        #: total, so what one turn cost is the rise across it.
        self._counted: dict[str, Counter[str]] = {}
        #: The model each thread's turns were last asked to run on, which is what a request
        #: past a long-context line is priced at the tier of.
        self._models: dict[str, str] = {}
        #: The thread and model of each goal's start not yet answered, by its call: bound as
        #: the stream reads the answer (:meth:`_route`).
        self._accepting: dict[int, tuple[str, str]] = {}
        #: The price list the long-context lines of its requests are read off: its agent's
        #: (`AgentBase.prices`), set by whoever started it, or None for the list as it is kept.
        self.prices: prices.Listing | None = None
        #: What each thread this server has open was opened or picked back up under, so that
        #: a turn asking for exactly that does not ask the server to read the thread again.
        self._holding: dict[str, dict[str, Any]] = {}
        #: Where each reader's messages are put on the way past: by the id of the call that
        #: asked, and by the thread whose turn it is running. One stream is shared by every
        #: session of the agent, so it is taken apart here rather than queued behind a lock --
        #: two turns reading one queue would each take the other's messages, and two turns
        #: taking it in turns would make sharing a server cost what starting one saved.
        self._waiting: dict[int, _Mailbox] = {}
        self._listening: dict[str, _Mailbox] = {}
        #: The turn under way on each thread a turn is reading, told which turn it is as the
        #: stream names it rather than once its reader gets round to the message: something
        #: the turn asks of us is answered on a thread of its own, and a hook answering it
        #: may put a word into that turn before its reader has woken to hear it began.
        self._turning: dict[str, _Running] = {}
        #: The turns of each thread that have ended, most recent last, and the conversation
        #: each thread is, held weakly: what a thread spends with no turn of ours reading it
        #: -- a turn Codex started by itself, or a late total -- is still that conversation's.
        self._ended: dict[str, deque[str]] = {}
        #: The attempt each of those turns that was ours was taken in, and the model it ran on,
        #: by thread and turn, for as long as the turn is remembered as over.
        self._spent_in: dict[tuple[str, str], tuple[Attempt, str]] = {}
        self._owners: dict[str, weakref.ref[SessionBase]] = {}
        self._routing = threading.Lock()  # those books, and whether it has stopped
        self._gone = False
        #: Whether it was started to keep Codex's own agents out (`CodexAgentConfig.own_agents`),
        #: which each thread opened on it is then asked to hold (:meth:`confirm_alone`).
        self.alone = False
        #: Where its turns go -- a custom provider of Humanize's own, or a ChatGPT sign-in
        #: -- and what each thread it opens with raw events spent, for a server started with
        #: an accounted launch's controls
        #: (:func:`~.accounted.controls`), set by whoever
        #: started it before it is introduced to; None for any other.
        self.route: accounted.Route | None = None
        self.ledger: Ledger | None = None
        #: Why an accounted server tells no thread what each response spent, where it refused
        #: to be asked for raw events as it was introduced to; "" for one that took it.
        self.refused = ""
        #: The tier each thread's turns were last asked to run at, as the price list names it.
        self._tiers: dict[str, str] = {}
        #: The threads picked back up or forked here that the server may still be saying again
        #: what they had spent -- which it does after answering the pick-up and before answering
        #: anything asked after it -- by the first call asked after (:meth:`_rose`).
        self._replaying: dict[str, int] = {}
        #: Why its reader stopped reading, where something it was handing on raised.
        self._failure: Exception | None = None
        #: How many turns are running here, counted under `_routing`. A conversation belongs
        #: to the server that opened it -- Codex refuses to pick a thread up anywhere else
        #: while the first server still holds its rollout open -- so this is not a lock: it
        #: says which server a conversation with none yet should be opened on, and every turn
        #: of one that already has a server runs there whatever else is running there too.
        self._turns = 0
        # Read from a thread of its own, so that a turn can wait on the server for a while
        # rather than only for as long as it takes.
        threading.Thread(target=self._pump, daemon=True).start()

    @property
    def native(self) -> bool:
        """Whether it was started with no fence, Codex's own sandbox holding what runs on it."""
        return self.knows[6]

    def initialize(self, *, forgets: bool = False) -> None:
        """Introduces this flow to the server, taking it down where it is not introduced to.

        Called once its agent holds it: the introduction waits on the server for as long as it
        takes to answer, and a stop meanwhile has to find it to take it down.

        Args:
          forgets: Whether it was started to keep Codex's own memory out, which is then asked
            of it (:meth:`_forgets`).

        Raises:
          subprocess.CalledProcessError: If it will not be introduced to, which is every turn
            it would have been asked for failing at the first one instead -- or it keeps
            Codex's memory on where it was started to keep it out.
        """
        try:
            # What this client calls itself on the wire, which the server records against
            # every session it opens. The project's own name, so that a thread found in
            # Codex's logs says what drove it rather than what the layer driving it was once
            # called.
            introduced: dict[str, Any] = {
                "clientInfo": {"name": "humanize", "version": "0"}
            }
            # Required for turn/start.collaborationMode to clear an override, and
            # for experimentalRawEvents on an accounted server.
            asked = {"capabilities": {"experimentalApi": True}}
            try:
                self.call("initialize", introduced | asked)
            except Failed as refused:
                if self.ledger is None:
                    raise
                # Introduced without it: every turn here is then not known, and refused
                # before it is sent where a strict cost cap holds it.
                self.refused = f"its app server refused raw events ({refused})"
                self.call("initialize", introduced)
            self._write({"jsonrpc": "2.0", "method": "initialized", "params": {}})
            with contextlib.suppress(Failed):
                # What its requirements allow, asked before any thread is opened rather than
                # found out by one refused. A Codex too old to have the call is left to say
                # it as it refuses (:meth:`learns`).
                self.requires = _Requirements.read(
                    self.call("configRequirements/read", None)
                )
            if forgets:
                try:
                    configured = self.call("config/read", {})
                except Failed as failed:
                    said = (
                        f"codex: its app server did not say whether its memory is off "
                        f"({failed}); {REPORTING} reports it"
                    )
                    raise Unrecoverable(1, self._argv, "", said) from failed
                if said := memory_left(answered(configured), self.requires.pinned):
                    # Raised where it is found: the server is stopped on the way out, as for
                    # every failure here.
                    raise Unrecoverable(1, self._argv, "", said)  # noqa: TRY301
        except BaseException:
            # Reaped before its home is dropped, rather than the home pulled out from under a
            # process that is still up.
            self.stop()
            raise

    def confirm_alone(self, cwd: str, *, forgets: bool = False) -> None:
        """Refuses a thread at `cwd` where Codex may run a model of its own beside the turn's.

        Asked for each thread rather than once: Codex reads its configuration and the
        requirements it runs under afresh for every thread it opens, the workspace's own layer
        included -- which it may only read once it has trusted the workspace in opening the
        thread there -- so what held as the server started need not hold for the next one. Its
        requirements are read here as well, since `config/read` leaves out what they pin; a
        server that will not say either, or says what is no answer, is refused, as one that
        says too much is.

        Args:
          cwd: Where the thread is opened.
          forgets: Whether its memory is to be kept out too
            (:func:`~.settled.memory_left`).

        Raises:
          Unrecoverable: If Codex could run agents of its own, or another model aside
            (:data:`_ASIDE`), or keep its memory, on a thread opened there, naming what lets
            it; or if it would not say.
        """
        try:
            pinned = pins(self.call("configRequirements/read", None))
            configured = self.call("config/read", {"cwd": cwd})
        except Failed as failed:
            said = (
                f"codex: its app server did not say whether its own agents are off "
                f"({failed}); {REPORTING} says it"
            )
            raise Unrecoverable(1, self._argv, "", said) from failed
        if pinned is None:
            said = (
                "codex: its app server answered configRequirements/read with no "
                "requirements to read, so whether its own agents are off is unknown"
            )
            raise Unrecoverable(1, self._argv, "", said)
        read = answered(configured)
        said = agents_left(read, pinned)
        if said is None and forgets:
            said = memory_left(
                read, frozenset(name for name, on in pinned.items() if on)
            )
        if said is not None:
            raise Unrecoverable(1, self._argv, "", said)

    def unaccounted(self, cwd: str, model: str) -> str:
        """Why a thread at `cwd` of this accounted server cannot be accounted, as Codex says.

        Asked for each thread opened or picked up, before and after, as :meth:`confirm_alone`
        is and for its reasons (:func:`~.accounted.unverified`).

        Args:
          cwd: Where the thread is opened.
          model: The model it runs.

        Returns:
          What keeps it from being accounted, or "".
        """
        assert self.route is not None  # noqa: S101 -- asked only of an accounted server
        try:
            answer = self.call("configRequirements/read", None)
            configured = self.call("config/read", {"cwd": cwd})
            auth = self.call(
                "getAuthStatus", {"includeToken": False, "refreshToken": False}
            )
        except Failed as failed:
            return f"its app server did not say how a thread there is configured ({failed})"
        return accounted.unverified(
            configured, answer, auth, model=model, route=self.route
        )

    @property
    def _agents(self) -> list[AgentBase]:
        """Whose turns run here, and still exist: an agent that has gone is not one to tell."""
        held = [one() for one in self._held]
        return [one for one in held if one is not None]

    def take(self) -> bool:
        """Takes this server for one turn, if there is no turn running on it already.

        Returns:
          Whether it was idle. A conversation told no is opened somewhere else rather than
          waiting: what it would wait for is the whole of the turn ahead of it.
        """
        with self._routing:
            if self._turns:
                return False
            self._turns += 1
            return True

    def retire(self) -> bool:
        """Says this server is to go down as soon as no turn is running on it.

        For a server started with settings its agent has since been moved off: it is stopped
        rather than left up, so that a conversation it holds is picked up on the next server
        rather than held open on this one -- Codex picks a thread up nowhere else while the
        first server holds its rollout. A turn running on it keeps what it started with, and
        the server goes down as the last such turn hands it back (:meth:`give`).

        Returns:
          Whether it is idle now, and so the caller's to stop -- which it does once it has let
          go of whatever lock it holds, stopping being a wait of up to :data:`_STOP_SECONDS`.
        """
        with self._routing:
            self._retired = True
            if self._turns:
                return False
            # Counted as taken, so that nothing takes it between here and its going down.
            self._turns += 1
            return True

    def share(self) -> None:
        """Takes it for a turn of a conversation that already lives here.

        Whether or not a turn is running: the thread is written by this server and by no
        other, so this is the only server the turn can run on. Two turns of one server run at
        the same time -- what each is told is picked apart as it is read -- so what sharing
        costs is the moments Codex opens and picks up threads one at a time.
        """
        with self._routing:
            self._turns += 1

    def give(self) -> None:
        """Hands one turn's hold back, so an idle server can take the next conversation.

        Or, for one retired while the turn ran (:meth:`retire`), so that it goes down.
        """
        with self._routing:
            self._turns = max(0, self._turns - 1)
            last = self._retired and not self._turns
            if last:
                self._turns += 1
        if last:
            self.stop()

    def holds(self, thread: str, settings: Mapping[str, Any]) -> bool:
        """Whether this server already has that thread open, under those settings.

        Args:
          thread: The thread to ask about.
          settings: What a turn of it would be run under.

        Returns:
          Whether it is open here under exactly that, which is the case where picking it up
          again would say nothing this server has not already been told.
        """
        return self._holding.get(thread) == dict(settings)

    def holding(
        self,
        thread: str,
        settings: Mapping[str, Any],
        session: SessionBase,
        *,
        replays: bool = False,
    ) -> None:
        """Remembers that this server has that thread open under those settings, for a session.

        Args:
          thread: The thread just started or picked back up here.
          settings: What it was started or picked up under.
          session: The conversation the thread is, whether a turn or a goal opened it: what
            the thread spends while none of its turns is reading it is charged there.
          replays: Whether it was picked back up or forked, which the server may answer by
            saying again what it had spent -- spent already, where it was counted -- before it
            answers anything asked after (:meth:`_rose`).
        """
        self._holding[thread] = dict(settings)
        with self._routing:
            # At once, where the stream is routed: a replay read between the two would be
            # charged to the session as spending.
            self._owners[thread] = weakref.ref(session)
            if replays and thread not in self._counted:
                self._replaying[thread] = next(self._pending)

    def chooses(
        self, wanted: Mapping[str, Any], outside: Callable[[str], bool]
    ) -> dict[str, Any]:
        """What a call of this server is told an agent that wants that may do.

        The most of it the requirements this Codex runs under allow
        (:meth:`_Requirements.choose`).

        Args:
          wanted: What the agent wants, read off its fence.
          outside: Whether a fence around Codex holds the agent at a sandbox.

        Returns:
          The settings to send, as this Codex will take them.

        Raises:
          Unrecoverable: Where nothing they allow will do, before any thread is opened under
            it: no other try comes out otherwise while the requirements stand.
        """
        chosen = self.requires.choose(wanted, outside)
        if chosen is None:
            raise Unrecoverable(1, self._argv, "", self.requires.forbidding(wanted))
        return chosen

    def learns(self, refused: Failed) -> bool:
        """Notes what a refused call says the requirements this Codex runs under forbid.

        Args:
          refused: The refusal.

        Returns:
          Whether that was news, and the call is to be made again under what is left.
        """
        return self.requires.learns(refused)

    def call(self, method: str, params: dict[str, Any] | None) -> Any:
        """Makes one call, exactly as it stands, and reads until it is answered.

        Args:
          method: The method to call.
          params: What to call it with.

        Returns:
          What the server answered with.

        Raises:
          subprocess.CalledProcessError: If it refused the call, or stopped before answering.
        """
        ident = next(self._pending)
        # Said where the answer is to be put before it is asked for, rather than after: the
        # stream is read by a thread of its own, and an answer that came back first would
        # otherwise be routed to nobody and waited for forever.
        with self._mailbox(ident=ident) as mailbox:
            self._write(
                {"jsonrpc": "2.0", "id": ident, "method": method, "params": params}
            )
            while (message := self._take(mailbox)) is None:
                pass  # a read with no deadline ends in a message or in the server stopping
            answered = self._answer(message, "")
            if method in ("thread/start", "thread/fork"):
                thread = str(answered["thread"]["id"])
                with self._routing:
                    if method == "thread/start":
                        # A thread started here has spent nothing, so its first total is all
                        # a rise: one picked up elsewhere is what `_rose` reads `last` for.
                        self._counted.setdefault(thread, Counter())
                    if model := (params or {}).get("model"):
                        # What it runs on until a turn is started on another.
                        self._models[thread] = str(model)
            return answered

    def pursue(
        self,
        params: dict[str, Any],
        spent_in: tuple[Attempt, str] | None = None,
    ) -> Iterator[Event]:
        """Starts a turn on a thread that has a goal, and reads until the goal is done with it.

        A goal is as many turns of the model as the objective takes, and Codex starts each one
        itself once the thread falls idle -- so an idle thread is where a goal carries on, not
        where it ends. What ends it is the goal leaving the state it was set in: met, or given
        up on for a budget it ran past. The thread falling idle after that is the last turn
        finishing what it was saying, which is the answer this yields.

        A turn can also end without the goal ever saying anything -- one refused by the model,
        or stopped before it began -- and Codex then carries nothing on. So an idle thread is
        waited on for a while rather than forever, and a goal that has gone quiet for that
        long is over whatever it still calls itself: a flow may lose a turn to this, and must
        not lose the loop it was running.

        Args:
          params: What to start the first turn with.
          spent_in: The attempt the goal is taken in and the model it runs on, which what its
            turns are said to have spent once they are over is charged to -- each turn the goal
            ran, however the goal ended; None for the session's last attempt. What they spend
            meanwhile is the session's last attempt's, which is the goal's while it runs.

        Yields:
          Each item as it lands, then the goal's final answer.

        Raises:
          subprocess.CalledProcessError: If the turn was refused, a turn of the goal failed,
            or the server stopped.
        """
        thread = str(params["threadId"])
        ident = next(self._pending)
        with self._mailbox(ident=ident, thread=thread) as mailbox:
            with self._routing:  # bound as the start is answered, where it is read
                self._tiers[thread] = served(params)
                if model := params.get("model"):
                    self._accepting[ident] = (thread, str(model))
            try:
                self._write(
                    {
                        "jsonrpc": "2.0",
                        "id": ident,
                        "method": "turn/start",
                        "params": params,
                    }
                )
            except BaseException:
                with self._routing:  # never asked: nothing is to be answered
                    self._accepting.pop(ident, None)
                raise
            pursuing = (
                True  # a turn is only started here for a goal, which is set active
            )
            idle = False
            said = ""
            started: set[Any] = set()  # the items this goal has already shown
            #: The turns the goal ran that the server has not said completed, in the order they
            #: started: what is said of them late is the goal's however the goal ended.
            mine: dict[str, None] = {}
            #: Every turn the goal ran; those in which the model said or did something, and
            #: those said to have cost something: one of the second not among the third is
            #: spending nobody reported.
            ran: set[str] = set()
            worked: set[str] = set()
            costed: set[str] = set()
            try:
                while (
                    message := self._take(mailbox, _QUIET_SECONDS if idle else None)
                ) is not None:
                    told: dict[str, Any] = message.get("params") or {}
                    if message.get("id") == ident and "method" not in message:
                        self._answer(message, said)
                        if first := _turn_id(message.get("result")):
                            mine[first] = None
                            ran.add(first)
                    match message.get("method"):
                        case "item/started" | "item/completed":
                            item: dict[str, Any] = told.get("item") or {}
                            named = str(told.get("turnId") or "")
                            if item.get("type") not in _OURS and named in ran:
                                worked.add(named)
                            for event in shown(message["method"], told, started, None):
                                if event.kind == "text":
                                    said = event.text
                                yield event
                        case "thread/tokenUsage/updated" | "rawResponse/completed":
                            if message.get("_usage") is not None:
                                costed.add(str(told.get("turnId") or ""))
                        case "thread/goal/updated":
                            pursuing = told["goal"]["status"] == "active"
                        case "thread/goal/cleared":
                            pursuing = False
                        case "thread/status/changed":
                            idle = told["status"]["type"] == "idle"
                        case "turn/started":
                            begun: dict[str, Any] = told.get("turn") or {}
                            if turn := str(begun.get("id") or ""):
                                mine[turn] = None
                                ran.add(turn)
                        case "turn/completed":
                            ended: dict[str, Any] = told.get("turn") or {}
                            turn = str(ended.get("id") or "")
                            # Remembered as over, as a turn of ours is: the goal's, unless it
                            # is one already over said again, which stays whose it was.
                            with self._routing:
                                self._ends(thread, turn, spent_in)
                            mine.pop(turn, None)
                            if ended.get("status") == "failed":
                                # A turn of the goal that failed is the goal over: Codex carries
                                # nothing on from it, and its thread falls into an error rather
                                # than idle, which nothing here would otherwise stop waiting on.
                                raise Failed(
                                    1,
                                    self._argv,
                                    said,
                                    json.dumps(ended.get("error") or "failed"),
                                )
                        case _:  # every other method the server has is not this loop's
                            pass
                    if idle and not pursuing:
                        break
                yield Event(kind="result", text=said.strip())
            finally:
                if worked - costed and spent_in is not None:
                    spent_in[0].inexact()
                with self._routing:
                    self._accepting.pop(ident, None)
                    for turn in mine:
                        self._ends(thread, turn, spent_in)

    def turn(
        self,
        params: dict[str, Any],
        running: _Running,
        method: str = "turn/start",
    ) -> Iterator[Event]:
        """Runs one turn on a thread and says what the agent says as it says it.

        The turn is the one `turn/start` answers with, and nothing else on the thread is: a
        turn Codex starts by itself -- before that answer, during this turn or after it -- and
        what the stream says late of a turn already over are neither shown nor answered with,
        and what they spend is the session's but not this turn's.

        Args:
          params: What to start the turn with, naming the thread it is on.
          running: Told the turn's own id as the start answers with it, and told again when
            the turn is over -- which is what lets a word put in mid-turn say which turn it is
            for.
          method: What starts it: `turn/start`, or `review/start`, which answers with the turn
            its review runs as on the same thread and is read exactly as a turn is.

        Yields:
          What the agent said, and the answer it ended on.

        Raises:
          subprocess.CalledProcessError: If the turn was refused, failed, or was interrupted,
            or if the server stopped.
        """
        thread = str(params["threadId"])
        ident = next(self._pending)
        # The model it runs on: the one it is started with, or for a review -- started with
        # none -- the one the thread last ran on, and the session's own where it ran on none.
        model = str(params.get("model") or self._models.get(thread) or running.model)
        tier = served(params) if "serviceTier" in params else ""
        with self._routing:
            running.model = model
            self._tiers[thread] = tier
        with self._mailbox(ident=ident, thread=thread, running=running) as mailbox:
            self._write(
                {
                    "jsonrpc": "2.0",
                    "id": ident,
                    "method": method,
                    "params": params,
                }
            )
            said = ""
            failed: str | None = None
            costing = Usage()
            #: What the records of an accounted turn owed beyond what was charged as it ran,
            #: by the model each names, and whether it was settled at all.
            owed: dict[str, Usage] = {}
            settled = False
            #: Whether the start was refused, which leaves no turn that could have spent.
            refused = False
            started: set[Any] = set()  # the items this turn has already shown
            worked = False  # whether the model said or did anything in it
            bg = CodexBackground()
            bg_wait: BackgroundWait | None = None
            holding_turn_id = ""
            bg_timed_out = False
            settle_deadline: float | None = None

            def _wake(reason: str) -> None:
                mailbox.put({"_hmz_wake": reason})

            running.wake = _wake
            try:
                while True:
                    if settle_deadline is not None:
                        remaining = settle_deadline - time.monotonic()
                        if remaining <= 0:
                            if bg_wait is not None:
                                bg_wait.settle(outstanding=False)
                            break
                        message = self._take(mailbox, timeout=remaining)
                        if message is None:
                            if bg_wait is not None:
                                bg_wait.settle(outstanding=False)
                            break
                    else:
                        message = self._take(mailbox)
                        if message is None:
                            break
                    if "_hmz_wake" in message:
                        if message["_hmz_wake"] == "overdue":
                            bg_timed_out = True
                        break
                    if message.get("id") == ident and "method" not in message:
                        try:
                            self._answer(message, said)
                        except Failed:
                            refused = True
                            raise
                        running.answered = True
                        if not _turn_id(message.get("result")):
                            # Nothing on the stream could then be told apart as this turn's.
                            raise Unrecoverable(
                                1, self._argv, "", f"codex: {method} named no turn"
                            )
                        continue
                    # Whose a message is was settled where it was read: one that names a
                    # turn reached this turn only if it named this one, one that names only
                    # a thread only if it named this one, and one that names neither only
                    # because it is the single turn this server is running -- so everything
                    # read here is this turn's to act on.
                    told: dict[str, Any] = message.get("params") or {}
                    match message.get("method"):
                        case "item/started" | "item/completed":
                            reviewed: dict[str, Any] = told.get("item") or {}
                            worked = worked or reviewed.get("type") not in _OURS
                            bg.observe_item(message["method"], reviewed)
                            if reviewed.get("type") == "exitedReviewMode":
                                # A review's findings, which the message after it repeats
                                # on codex-cli 0.163.0 and which are the answer without one.
                                said = str(reviewed.get("review") or said)
                            for event in shown(
                                message["method"], told, started, running.took
                            ):
                                if event.kind == "text":
                                    said = event.text
                                yield event
                            if running.holding:
                                if not bg.outstanding:
                                    # Briefly let an immediately-following `turn/started`
                                    # (e.g. a sub-agent completion waking a follow-up turn)
                                    # arrive before settling the held turn.
                                    if settle_deadline is None:
                                        settle_deadline = time.monotonic() + 0.05
                                else:
                                    settle_deadline = None
                                    if bg_wait is not None:
                                        if bg.waiting:
                                            bg_wait.suspend_watchdog()
                                        else:
                                            bg_wait.resume_watchdog()
                        case "turn/started":
                            if running.holding:
                                follow_turn = cast(
                                    "dict[str, Any]", told.get("turn") or {}
                                )
                                follow_id = str(
                                    follow_turn.get("id") or told.get("turnId") or ""
                                )
                                bg.turn_started(follow_id)
                                settle_deadline = None
                                if bg_wait is not None:
                                    bg_wait.resume_watchdog()
                        case "thread/tokenUsage/updated" | "rawResponse/completed":
                            # Charged where the stream was read, in the order it was said
                            # (:meth:`_route`): what is left here is what this turn says it
                            # cost, and its budget read as the request lands -- as the turn
                            # spends it rather than once it is over: a turn is minutes long,
                            # and a rate that only moved at the end of one would stand still
                            # for all of them. An accounted thread's totals charge nothing:
                            # each response it completes does.
                            if (risen := message.get("_usage")) is not None:
                                costing = costing + risen
                                if running.landed is not None:
                                    running.landed()
                        case "error":
                            failed = json.dumps(told.get("error"))
                        case "turn/completed":
                            turn_said = cast("dict[str, Any]", told.get("turn") or {})
                            if turn_said.get("error") is not None or turn_said.get(
                                "status"
                            ) not in (None, "completed"):
                                failed = json.dumps(
                                    turn_said.get("error") or turn_said.get("status")
                                )
                            else:
                                # A reconnect error can precede a successful completion.
                                failed = None
                            if not running.holding:
                                if self.ledger is not None and self.ledger.holds(
                                    thread
                                ):
                                    owed = self._settles(
                                        thread,
                                        str(turn_said.get("id") or ""),
                                        str(turn_said.get("status") or ""),
                                        running,
                                        tier,
                                    )
                                    settled = True
                                if (
                                    failed is None
                                    and bg.outstanding
                                    and running.session is not None
                                    and not running.session._cutting()
                                    and not running.session._agent.stopped
                                ):
                                    with self._routing:
                                        running.holding = True
                                    holding_turn_id = str(
                                        turn_said.get("id") or running.turn or ""
                                    )

                                    def _on_due(
                                        fallback: str = holding_turn_id,
                                    ) -> None:
                                        target = bg.active_turn() or fallback
                                        if target:
                                            self.interrupt_turn(thread, target)

                                    bg_wait = BackgroundWait(
                                        running.session,
                                        limit=BACKGROUND_WAIT,
                                        cleanup=BACKGROUND_CLEANUP,
                                        on_due=_on_due,
                                        on_overdue=lambda: _wake("overdue"),
                                    )
                                    bg_wait.arm(waiting=bg.waiting)
                                    continue
                                # The thread may fall idle before this arrives. Only completion
                                # says whether its turn succeeded, so idle cannot close a reader.
                                break
                            follow_id = str(
                                turn_said.get("id") or told.get("turnId") or ""
                            )
                            bg.turn_completed(follow_id)
                            if failed is not None or not bg.outstanding:
                                if bg_wait is not None:
                                    bg_wait.settle(outstanding=bg.outstanding)
                                break
                            if bg_wait is not None and bg.waiting:
                                bg_wait.suspend_watchdog()
                        case _:  # the rest of the stream is not this turn's to show
                            pass
            finally:
                running.wake = None
                waited_bg = False
                overdue_bg = False
                if bg_wait is not None:
                    waited_bg, overdue_bg = bg_wait.finish()
                # Left before it completed -- but not refused at its start, which began
                # nothing -- an accounted turn is settled by nothing: what its records
                # already hold is charged all the same, and it is not known.
                left = (
                    self.ledger is not None
                    and self.ledger.holds(thread)
                    and not settled
                    and not refused
                )
                if left and running.turn is not None:
                    with contextlib.suppress(Exception):
                        self._owes(thread, running.turn, running, tier)
                if running.attempt is not None and (
                    (worked and not costing.total) or left
                ):
                    # The model was reached, whether or not the turn then landed, and nothing
                    # said what that cost: not known, never known to be nothing. Nor is an
                    # accounted turn left before it completed, which nothing settles.
                    running.attempt.inexact()
                # Both at once, so that nothing the stream says of this turn after it has
                # ended can tell it that it is running again: it is remembered as over.
                with self._routing:
                    running.holding = False
                    if running.turn is not None:
                        self._ends(thread, running.turn, self._spent_by(running))
                    held, running.pending = running.pending, []
                    running.turn, running.starting = None, False
                    if self._turning.get(thread) is running:
                        del self._turning[thread]
                if (
                    bg_wait is not None
                    and (
                        bg_timed_out
                        or overdue_bg
                        or (
                            waited_bg and bg_wait.unfinished(outstanding=bg.outstanding)
                        )
                    )
                    and (running.session is None or not running.session._cutting())
                ):
                    raise Unrecoverable(
                        1,
                        self._argv,
                        said,
                        bg_wait.timeout_message("codex", bg.summary()),
                    )
                # A turn left before its start was answered leaves nobody to answer what Codex
                # asked of it meanwhile, and a request left unanswered stalls its thread. What
                # the thread spent meanwhile is charged as a start never answered leaves it:
                # to a turn remembered as over where it names one, and otherwise to this one.
                for asked in held:
                    if "id" in asked and "method" in asked:
                        with contextlib.suppress(
                            Failed
                        ):  # a server gone asks nothing more
                            self._refuse(asked)
                    elif (risen := asked.get("_usage")) is not None:
                        told = cast("dict[str, Any]", asked.get("params") or {})
                        named = str(told.get("turnId") or "")
                        with self._routing:
                            late = named in self._ended.get(thread, ())
                            whose = (
                                self._spent_in.get((thread, named)) if late else None
                            )
                            owner = self._owners.get(thread)
                        self._charges(
                            thread,
                            risen,
                            late=late,
                            whose=whose or self._spent_by(running),
                            owner=owner,
                        )
            if failed is not None:
                raise Failed(1, self._argv, said, failed)
            # What the turn cost is what its own requests cost, charged to the model it ran
            # on -- not the rise across it, which is every turn the thread ran meanwhile --
            # and what its records owed beyond them, each at the model it names.
            models = {model or "codex": costing} if costing.total else {}
            for named, usage in owed.items():
                models[named] = models[named] + usage if named in models else usage
            yield Event(
                kind="result",
                text=said.strip(),
                tokens={one: int(usage.total) for one, usage in models.items()},
                spent=sum(models.values(), Usage()),
                models=models if owed else {},
            )

    def operate(
        self,
        method: str,
        params: dict[str, Any],
        spent_in: tuple[Attempt, str] | None = None,
    ) -> Iterator[Event]:
        """Asks the server for one operation of a thread that it runs as a turn of its own.

        `thread/shellCommand` and `thread/compact/start` are answered at once, with nothing,
        and what they do arrives afterwards as a turn the server starts on the thread: the
        command as a `commandExecution` item whose `source` is `userShell`, the compaction as
        a `contextCompaction` item, each ended by `turn/completed` (codex-cli 0.163.0). No
        answer names that turn, so it is read as a goal's turns are -- everything of the
        thread -- and the first turn to end on it is this one.

        Args:
          method: The operation.
          params: What to ask it with, naming the thread.
          spent_in: The attempt it is taken in and the session's model, which what its turn
            is said to have spent once it is over is charged to, however it ended -- a
            compaction is a request of the model like any other; None for the session's last
            attempt. Charged at the model the thread last ran on, which is the one the server
            runs it on, where there is one.

        Yields:
          What the turn showed, as a turn shows it, and one `result`: the output of a shell
          command -- with the status it exited on, where that was not 0 -- or what Codex's own
          interface says of a compaction.

        Raises:
          subprocess.CalledProcessError: If the server refused the operation, the turn it ran
            as failed, or the server stopped.
        """
        thread = str(params["threadId"])
        ident = next(self._pending)
        if spent_in is not None:
            # The model the thread runs on, or -- one picked up without saying which -- the
            # session's, bound now for the operation's live spending and its late alike.
            with self._routing:
                spent_in = (spent_in[0], self._models.setdefault(thread, spent_in[1]))
        with self._mailbox(ident=ident, thread=thread) as mailbox:
            self._write(
                {"jsonrpc": "2.0", "id": ident, "method": method, "params": params}
            )
            said = ""
            started: set[Any] = set()
            answered = False
            #: The turn it runs as: the first to start on the thread once it is answered.
            mine = ""
            try:
                while (message := self._take(mailbox)) is not None:
                    if message.get("id") == ident and "method" not in message:
                        self._answer(message, said)
                        answered = True
                        continue
                    told: dict[str, Any] = message.get("params") or {}
                    named: dict[str, Any] = told.get("turn") or {}
                    turn = str(told.get("turnId") or named.get("id") or "")
                    if (
                        message.get("method") == "turn/started"
                        and answered
                        and not mine
                    ):
                        mine = turn
                    if not mine or (turn and turn != mine):
                        # Before it began, or of another turn: one Codex started by itself,
                        # or what is said late of one already over, is not this operation's.
                        continue
                    match message.get("method"):
                        case "item/started" | "item/completed":
                            yield from shown(message["method"], told, started, None)
                            item: dict[str, Any] = told.get("item") or {}
                            if (
                                message["method"] == "item/completed"
                                and item.get("type") == "commandExecution"
                            ):
                                said = str(item.get("aggregatedOutput") or "")
                                if (code := item.get("exitCode")) not in (None, 0):
                                    said = f"{said.rstrip()}\n(exit {code})".lstrip()
                        case "turn/completed":
                            ended: dict[str, Any] = told.get("turn") or {}
                            if ended.get("error") is not None or ended.get(
                                "status"
                            ) not in (None, "completed"):
                                raise Failed(
                                    1,
                                    self._argv,
                                    said,
                                    json.dumps(
                                        ended.get("error") or ended.get("status")
                                    ),
                                )
                            break
                        case (
                            _
                        ):  # the rest of the stream is not this operation's to show
                            pass
            finally:
                # Remembered as over, as a turn is, however it ended.
                with self._routing:
                    self._ends(thread, mine, spent_in)
            yield Event(kind="result", text=said or _DONE.get(method, ""))

    def _settles(
        self, thread: str, turn: str, status: str, running: _Running, tier: str
    ) -> dict[str, Usage]:
        """Settles an accounted turn as it completes: what its records owe, and how well known.

        What the thread's records hold beyond what was charged as its responses landed is
        charged (:meth:`Ledger.owed`): this turn's to its attempt, an earlier turn's to the
        attempt it was taken in while that is remembered, each at the model it names. This
        turn's attempt is then accounted where the ledger settles it, and not known otherwise.

        Args:
          thread: Its thread.
          turn: The turn `turn/completed` named.
          status: The status it named.
          running: The turn, as it is being taken.
          tier: The tier it asked for, as the price list names it.

        Returns:
          What this turn's records owed, by the model each names.
        """
        ledger = self.ledger
        assert ledger is not None  # noqa: S101 -- asked only of an accounted thread
        why = ledger.settle(
            thread, turn, status, DEADLINE if running.strictly_capped else 0.0
        )
        owed = self._owes(thread, turn, running, tier)
        # Decided again on what that last read found, which may say more.
        why = why or ledger.settle(thread, turn, status, 0.0)
        if running.attempt is not None:
            (running.attempt.inexact if why else running.attempt.accounted)()
        with self._routing:
            owner = self._owners.get(thread)
        session = owner() if owner is not None else None
        if why and running.strictly_capped and session is not None:
            session._narrates(f"codex: what this turn spent is not accounted: {why}")
        return owed

    def _owes(
        self, thread: str, turn: str, running: _Running, tier: str
    ) -> dict[str, Usage]:
        """Charges what an accounted thread's records hold beyond what was charged live.

        Asked as a turn of the thread completes, and as one is left before it does: a record
        on disk is charged either way (:meth:`Ledger.owed`). This turn's go to its attempt; an
        earlier turn's to the attempt it was taken in while that is remembered, and else to the
        session's last -- which it then leaves not known, a record found after its turn settled
        being evidence its settling did not have. Each at the model it names and the tier its
        own turn asked for.

        Args:
          thread: Its thread.
          turn: The turn under way.
          running: That turn, as it is being taken.
          tier: The tier it asked for, as the price list names it.

        Returns:
          What this turn's records owed, by the model each names.
        """
        assert self.ledger is not None  # noqa: S101 -- asked only of an accounted thread
        with self._routing:
            owner = self._owners.get(thread)
        session = owner() if owner is not None else None
        owed: dict[str, Usage] = {}
        for one, named, said, asked in self.ledger.owed(thread):
            mine = one == turn
            with self._routing:
                then = self._spent_in.get((thread, one))
            attempt = running.attempt if mine else then[0] if then else None
            at = (
                tier
                if mine
                else self._tiers.get(thread, "")
                if asked is None
                else asked
            )
            usage = self._marked(said, named, at)
            self._charges(thread, usage, late=True, whose=(attempt, named), owner=owner)
            if mine:
                owed[named] = owed[named] + usage if named in owed else usage
                continue
            late = attempt or (session._attempting() if session is not None else None)
            if late is not None:
                late.inexact()
        return owed

    def _marked(self, kinds: Mapping[str, float], model: str, tier: str) -> Usage:
        """One response's usage, marked as the price list prices it: its tier and its place.

        Args:
          kinds: Its tokens by kind.
          model: The model it is priced at.
          tier: The tier it was asked at, as the price list names it, or "".

        Returns:
          The usage, with every long-context line, tier and place it is past or served at
          beside its kinds (:meth:`~hmz.harnessdrivers.engine.prices.Listing.tiered`).
        """
        listing = self.prices
        place = "" if self.route is None else self.route.place
        tiered = (prices.tiered if listing is None else listing.tiered)(
            kinds, model, tier=tier, place=place
        )
        return Usage(dict(kinds), tiered=tiered)

    def _completed(
        self, thread: str, turn: str, told: Mapping[str, Any], model: str
    ) -> tuple[Usage | None, str]:
        """What one `rawResponse/completed` of an accounted thread is charged as it lands.

        Args:
          thread: Its thread.
          turn: Its turn.
          told: The notification's params: the response's id and, where it says it, usage.
          model: The model its turn asked for, which the notification does not name.

        Returns:
          The usage, or None for none said; and why the attempt it is of is not known from
          now on, or "" (:meth:`Ledger.completed`).
        """
        ledger = self.ledger
        assert ledger is not None  # noqa: S101 -- asked only of an accounted thread
        stated = told.get("usage")
        tier = self._tiers.get(thread, "")
        said, why = ledger.completed(
            thread,
            turn,
            str(told.get("responseId") or ""),
            cast("dict[str, Any]", stated) if isinstance(stated, dict) else None,
            (model, tier),
        )
        if said is None:
            return None, why
        return self._marked(said, model, tier), why

    def _rose(self, thread: str, told: Mapping[str, Any], model: str) -> Usage | None:
        """What one `thread/tokenUsage/updated` says the thread has spent since the last.

        Sent as a turn spends it. `total` is the thread, every turn of it; `last` is the one
        request that just came back. Cached input is counted inside the input rather than
        beside it, so it is taken back out (`kinds`) and the kinds together are still the
        whole of what crossed the wire.

        Args:
          thread: The thread it is about.
          told: The notification's params.
          model: The model the request ran on, whose long-context line its prompt is read
            against.

        Returns:
          The rise by kind, and None for a notification that states nothing. The tokens of a
          request past the model's long-context line are beside the kinds as well, read off
          `last`, which is the one request whose prompt says which tier it was; what the
          thread rose by beyond that request, on a model priced past a line, is past a line
          nobody can say (`<kind>>?`).
        """
        counted: dict[str, Any] = told.get("tokenUsage") or {}
        last = {
            kind: float(tokens)
            for kind, tokens in kinds(counted.get("last") or {}).items()
        }
        listing = self.prices
        tiered = (prices.tiered if listing is None else listing.tiered)(last, model)
        usage: dict[str, Any] = counted.get("total") or {}
        held = Counter(kinds(usage))
        if not sum(held.values()):
            return None
        before = self._counted.get(thread)
        if before is not None:
            held |= before  # a total said late is an older one, and cannot wind it back
        self._counted[thread] = held
        if before is None:
            # The first word of a thread this server did not start: one picked back up after
            # a server was put down, or a fork. Its total is the thread's whole history, which
            # the server it was picked up from counted already, so what this request cost is
            # what the server says it cost -- `last` -- and the total is where the next rise
            # is read from. Unless it is the server saying that history again, which it does
            # after answering the pick-up and before answering anything asked after: then
            # nothing was spent.
            if thread in self._replaying:
                return None
            return Usage(last, tiered=tiered)
        rose = {
            kind: float(tokens)
            for kind in set(held) | set(before)
            if (tokens := held[kind] - before[kind]) > 0
        }
        # No more of a kind than the thread rose by: a total said late rose by less.
        tiered = {
            marked: min(tokens, rose.get(marked.partition(">")[0], 0.0))
            for marked, tokens in tiered.items()
        }
        try:
            listed = (prices.price if listing is None else listing.price)(model)
        except prices.PriceError:
            listed = None
        if listed is not None and listed.tiers:
            # Requests no `last` said, whose prompts nothing here shows.
            tiered |= {
                f"{kind}>?": tokens - last.get(kind, 0.0)
                for kind, tokens in rose.items()
                if tokens > last.get(kind, 0.0)
            }
        risen = Usage(rose, tiered=tiered)
        return risen if risen.total else None  # a total said again, or said late

    def steer(self, thread: str, turn: str, text: str, ticket: str) -> None:
        """Says something to a turn that is already running.

        Written straight out rather than called: the turn holds the stream while it reads, and
        what the server answers a steer with is picked up by that same reader and passed over.

        Args:
          thread: The thread the turn is on.
          turn: The turn to steer, which the server refuses to confuse with any other.
          text: What to say.
          ticket: What the server is to name it by when it says the turn has it, which comes
            back on the `userMessage` item as its `clientId`.
        """
        self._write(
            {
                "jsonrpc": "2.0",
                "id": next(self._pending),
                "method": "turn/steer",
                "params": {
                    "threadId": thread,
                    "input": [{"type": "text", "text": text}],
                    "expectedTurnId": turn,
                    "clientUserMessageId": ticket,
                },
            }
        )

    def interrupt_turn(self, thread: str, turn: str) -> None:
        """Asks the app server to interrupt an active or holding turn on ``thread``.

        Waited for only so long: a server that does not read takes no word of ours either, and
        whoever cuts the turn off goes on to what ends it.
        """
        asked = {
            "jsonrpc": "2.0",
            "id": next(self._pending),
            "method": "turn/interrupt",
            "params": {"threadId": thread, "turnId": turn},
        }

        def asks() -> None:
            with contextlib.suppress(Failed, OSError):
                self._write(asked)

        asking = threading.Thread(target=asks, daemon=True)
        asking.start()
        asking.join(timeout=1)

    def stop(self) -> None:
        """Takes the server and its children down, leaving its threads on disk.

        Said to have stopped only once it is down and its home dropped: one still going down
        is one its agent's own stop waits for rather than forgets. Down here means signalled
        and waited on for a while: one that no signal reaches is let go of all the same, its
        home with it, rather than holding the stop for ever.
        """
        with self._stopping:
            if self._stopped:
                return
            if isinstance(self._proc, Process):
                # The owner's to end, all of it at once and waited for, and to see to where it
                # will not: its home too.
                try:
                    with contextlib.suppress(OSError):
                        self._proc.stops(_STOP_SECONDS)
                    if self.home is not None:
                        with contextlib.suppress(OSError):
                            self.home.drop()
                finally:
                    self._stopped = True
                return
            if os.name == "nt":
                if self._proc.poll() is None:
                    self._proc.terminate()
                    try:
                        self._proc.wait(timeout=_STOP_SECONDS)
                    except subprocess.TimeoutExpired:
                        self._proc.kill()
            else:
                # Provider wrappers and Codex share this dedicated group. Taking down the group
                # prevents a stopped flow from leaving either wrapper or server behind. A group
                # already gone is refused on macOS as EPERM rather than ESRCH.
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    signalled(self._proc, signal.SIGTERM)
                with contextlib.suppress(subprocess.TimeoutExpired):
                    self._proc.wait(timeout=_STOP_SECONDS)
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    signalled(self._proc, signal.SIGKILL)
                # And the server itself, in case its group refused the signal.
                with contextlib.suppress(OSError):
                    self._proc.kill()
            try:
                # Reaped rather than left: a flow that runs agent after agent would otherwise
                # gather a zombie for each one it let go of. Waited on for a while rather than
                # for ever: a server no signal reaches must not hold its agent's stop, and the
                # flow's process with it, past the end of the flow.
                with contextlib.suppress(subprocess.TimeoutExpired):
                    self._proc.wait(timeout=_STOP_SECONDS)
            finally:
                try:
                    if self.home is not None:
                        self.home.drop()
                finally:
                    # Down whether or not its home would go: a group signalled again once
                    # reaped could be somebody else's by then.
                    self._stopped = True

    def forgets(self) -> None:
        """Has it taken down by another thread, where whoever says so may be the collector.

        Which may be the thread that reads what the owner says, and is then not to wait for an
        answer of it. One this process started is taken down here.
        """
        if not isinstance(self._proc, Process):
            self.stop()
            return
        self._proc.forgets()
        if self.home is not None:
            self.home.forgets()

    def _write(self, message: dict[str, Any]) -> None:
        """Puts one JSON-RPC message on the server's stdin.

        Args:
          message: The message to send.

        Raises:
          subprocess.CalledProcessError: If the server has stopped reading.
        """
        assert self._proc.stdin is not None  # noqa: S101
        try:
            with self._writing:
                self._proc.stdin.write(json.dumps(message) + "\n")
                self._proc.stdin.flush()
        except OSError as gone:
            raise Failed(1, self._argv, "", self._stopped_saying(str(gone))) from gone

    def _drain(self, errors: Callable[[IO[str]], Iterable[str]]) -> None:
        """Reads the server's stderr for as long as it is open, keeping its last lines.

        Read whether or not anyone asks for them: a pipe nobody drains fills, and a server
        that cannot write its log stops answering.
        """
        assert self._proc.stderr is not None  # noqa: S101
        with contextlib.suppress(OSError, ValueError):  # closed under us: it has gone
            for line in errors(self._proc.stderr):
                self._said.append(line)

    def _stopped_saying(self, why: str = "app server stopped mid-turn") -> str:
        """Why a server stopped, followed by what it said last on stderr.

        Args:
          why: What this side saw of it stopping.

        Returns:
          The text a failure of it carries as what the server said.
        """
        # Its stderr ends as it does, a moment after its stdout; or later, where something it
        # started still holds it open -- which is not worth waiting out.
        self._draining.join(_STDERR_SECONDS)
        return "\n".join((why, "".join(self._said.copy()))).strip()

    def _ends(
        self, thread: str, turn: str, whose: tuple[Attempt, str] | None = None
    ) -> None:
        """Remembers a turn of a thread as over, held with `_routing`: once, as it first ends.

        Args:
          thread: The thread.
          turn: The turn, or "" for none known, which is nothing to remember.
          whose: The attempt a turn of ours was taken in and the model it ran on, which what
            is said of it late is charged to for as long as it is remembered -- the last
            :data:`_RECENT_TURNS` of the thread; after that, to the session's last attempt. A
            turn remembered already keeps whose it was.
        """
        ended = self._ended.setdefault(thread, deque(maxlen=_RECENT_TURNS))
        if not turn or turn in ended:
            return
        if len(ended) == ended.maxlen:
            self._spent_in.pop((thread, ended[0]), None)
        ended.append(turn)
        if whose is not None:
            self._spent_in[(thread, turn)] = whose

    @staticmethod
    def _spent_by(running: _Running) -> tuple[Attempt, str] | None:
        """The attempt a turn of ours is taken in and the model it runs on, where it says."""
        return None if running.attempt is None else (running.attempt, running.model)

    def _whose(
        self, thread: str, turn: str, active: _Running | None
    ) -> tuple[Attempt, str] | None:
        """Whose a total the stream said of a thread is, held with `_routing`.

        A turn remembered as over is charged what is said of it late; the turn reading the
        thread what is said of it or of no turn; and anything else -- a turn Codex started by
        itself, a goal's, an operation's -- goes to the session's last attempt, which is the
        goal's or the operation's while one runs.

        Returns:
          The attempt and the model, or None for the session's last attempt at the model
          the thread was last started on.
        """
        if turn in self._ended.get(thread, ()):
            return self._spent_in.get((thread, turn))
        if active is not None and (
            active.holding or (active.turn is not None and turn in (active.turn, ""))
        ):
            return self._spent_by(active)
        return None

    def _charges(
        self,
        thread: str,
        risen: Usage,
        *,
        late: bool,
        whose: tuple[Attempt | None, str] | None,
        owner: weakref.ref[SessionBase] | None,
    ) -> None:
        """Charges one rise of a thread to the conversation it is, with no budget read.

        A budget is read at the turn's next response: cutting a turn off from here would be
        doing it on the stream's one reader. A late total settles what was counted, rather
        than being another request. `owner` is the conversation as the rise was routed, read
        under the same lock as what it rose by.
        """
        if (session := owner() if owner is not None else None) is None:
            return
        attempt, model = whose or (None, self._models.get(thread, ""))
        session._spends(risen, turn=not late, model=model, checks=False, to=attempt)

    @contextlib.contextmanager
    def _mailbox(
        self,
        ident: int | None = None,
        thread: str | None = None,
        running: _Running | None = None,
    ) -> Generator[_Mailbox]:
        """Says where one reader's messages go, for as long as it is reading them.

        Args:
          ident: The id of the call whose answer this reader is waiting for, if it made one.
          thread: The thread whose notifications are this reader's, if it is running a turn.
          running: Told which turn of that thread is under way as the stream names it, if
            this reader is running one.

        Yields:
          Where those messages arrive.
        """
        mailbox: _Mailbox = queue.SimpleQueue()
        with self._routing:
            if self._gone:
                # Registered after the stream ended: nothing more is coming, and a reader
                # that waited for it would wait for as long as its turn is allowed to take.
                mailbox.put(None)
            if ident is not None:
                self._waiting[ident] = mailbox
            if thread is not None:
                self._listening[thread] = mailbox
                if running is not None:
                    running.starting = True  # until `turn/start` is answered
                    self._turning[thread] = running
        try:
            yield mailbox
        finally:
            with self._routing:
                if ident is not None:
                    self._waiting.pop(ident, None)
                # Only if it is still this reader's: a session whose turn ended after the
                # next one on the same thread began must not take the new one's stream away.
                if thread is not None and self._listening.get(thread) is mailbox:
                    del self._listening[thread]
                if running is not None and self._turning.get(str(thread)) is running:
                    del self._turning[str(thread)]

    def _route(self, message: dict[str, Any]) -> None:
        """Hands one message to whoever it belongs to.

        An answer goes to the call that asked for it. A notification goes to the turn of the
        thread it names, and only if it names that turn, or no turn at all: a thread runs turns
        of its own too, and what one of them says is not the answer to anybody's prompt. A
        goal's reader takes all of its thread, since every turn of a goal is the goal's. Until
        a turn's start is answered nothing of its thread can be told apart, so it waits on
        the turn and is routed again, in the order it came, once the answer names the turn.

        A message naming no thread -- a warning about the installation, a rate limit nothing
        did -- goes to the one turn reading where there is one, which is what a stream held
        alone would have handed it. Where more than one turn is reading it goes nowhere:
        there is nothing in such a message saying whose it is, and a turn ended or failed by
        another conversation's word is worse than one that never heard it.

        What a thread spends is read here, on the one reader of the stream, so that a running
        total is read in the order it was said: a turn is charged what its own requests cost,
        and whatever no turn of ours is reading is charged to the thread's session alone.

        An answer nobody is waiting for is dropped too: a steer is answered the moment the
        server binds it, and what says the model has it is the item the turn plays back.

        Args:
          message: The message read.
        """
        told: dict[str, Any] = message.get("params") or {}
        thread = str(told.get("threadId") or "")
        named: dict[str, Any] = told.get("turn") or {}
        turn = str(told.get("turnId") or named.get("id") or "")
        held: list[dict[str, Any]] = []
        charging: tuple[Usage, bool, tuple[Attempt | None, str] | None] | None = None
        owner: weakref.ref[SessionBase] | None = None
        #: Why what an accounted thread just said leaves an attempt of it not known, or "".
        unknown = ""
        with self._routing:
            if (ident := message.get("id")) is not None:
                # Whatever was asked after a thread was picked up is answered after the server
                # has said again what that thread had spent, if it says it at all.
                self._replaying = {
                    one: after
                    for one, after in self._replaying.items()
                    if int(ident) < after
                }
                answering = self._waiting.get(int(ident))
                if answering is None:
                    return
                accepted = self._accepting.pop(int(ident), None)
                if accepted is not None and _turn_id(message.get("result")):
                    # A goal started: its thread runs on its model from here on, said before
                    # anything the stream says after the answer is read.
                    self._models[accepted[0]] = accepted[1]
                for name, mailbox in self._listening.items():
                    active = self._turning.get(name)
                    if mailbox is answering and active is not None:
                        active.starting = False
                        active.turn = _turn_id(message.get("result")) or None
                        if active.turn is not None:
                            # Started: the thread runs on its model from here on.
                            self._models[name] = active.model
                            if self.ledger is not None:
                                asked = (active.model, self._tiers.get(name, ""))
                                self.ledger.began(name, active.turn, asked)
                        held, active.pending = active.pending, []
                        break
                reading = [answering]
            elif thread:
                mailbox = self._listening.get(thread)
                active = self._turning.get(thread)
                # What a thread is charged by: each response it completes, for one this
                # server keeps a ledger of, and its running totals for any other.
                kept = self.ledger is not None and self.ledger.holds(thread)
                usage = message.get("method") == (
                    _COMPLETED if kept else "thread/tokenUsage/updated"
                )
                late = turn in self._ended.get(thread, ())
                if active is not None and active.starting:
                    if usage and "_usage" not in message:
                        # Read now, in the order it was said, and charged once the start
                        # names whose it is -- or as the turn ends, if it never does.
                        whose = self._spent_in.get((thread, turn)) if late else None
                        self._spent(
                            message, thread, turn, whose[1] if whose else active.model
                        )
                    active.pending.append(message)
                    return
                goal = mailbox is not None and active is None
                ours = (
                    goal
                    or not turn
                    or (active is not None and (active.turn == turn or active.holding))
                )
                if not ours and not late and message.get("method") == "turn/completed":
                    self._ends(thread, turn)
                reading = [mailbox] if ours and mailbox is not None else []
                if usage:
                    # Charged here, once, whoever reads it: whose it is is settled before
                    # anybody is handed it, and what a turn reading it states it cost goes
                    # beside what it was charged.
                    whose = self._whose(thread, turn, active)
                    if whose is None:
                        # A goal whose start is not answered yet runs on the model it was
                        # started on, whatever the thread ran on before it.
                        starting = [
                            model
                            for one, model in self._accepting.values()
                            if one == thread
                        ]
                        if starting:
                            whose = (None, starting[-1])
                    if "_usage" not in message:
                        self._spent(
                            message,
                            thread,
                            turn,
                            whose[1] if whose else self._models.get(thread, ""),
                        )
                    risen = message["_usage"]
                    unknown = message.pop("_unknown", "")
                    if kept and not (
                        active is not None and (active.turn == turn or active.holding)
                    ):
                        # A response of no turn of ours under way: one Codex took by itself,
                        # or one said after its turn settled, which nothing settles now.
                        unknown = unknown or "a response no turn of ours was taking"
                    if risen is not None:
                        charging = (risen, late, whose)
                        owner = self._owners.get(thread)
            elif len(self._listening) == 1:
                reading = list(self._listening.values())
            else:
                reading = []
        # What was held back is routed before the answer that released it is handed over,
        # so a turn refused at its start has had what Codex ran meanwhile charged by then.
        for waited in held:
            self._dispatch(waited)
        if charging is not None:
            risen, late, whose = charging
            self._charges(thread, risen, late=late, whose=whose, owner=owner)
        if unknown:
            self._inexacts(thread, turn)
        for mailbox in reading:
            mailbox.put(message)

    def _spent(
        self, message: dict[str, Any], thread: str, turn: str, model: str
    ) -> None:
        """Reads what one message charging a thread says it spent, onto it, held with `_routing`.

        Its `_usage`: what a response an accounted thread completed cost (:meth:`_completed`),
        with why that leaves its attempt not known as its `_unknown`, or what the running
        totals of any other thread rose by (:meth:`_rose`).
        """
        told: dict[str, Any] = message.get("params") or {}
        if message.get("method") == _COMPLETED:
            message["_usage"], message["_unknown"] = self._completed(
                thread, turn, told, model
            )
        else:
            message["_usage"] = self._rose(thread, told, model)

    def _pump(self) -> None:
        """Reads the server's whole stream, handing each message on to whoever it is for.

        The pieces of a message are not teed on the way past. The server sends each of them
        twice over -- once as an `item/agentMessage/delta` while it writes, and once as the
        `item/completed` the message is read from -- and a stream that put both on stderr put
        the same paragraph there twice, the second run-on from the first for want of a
        newline. What is watched is the message, said whole where every other backend says
        one.

        However the reading ends, everyone waiting is told it has: a reader that went without
        saying so would leave a turn waiting for a message that is never coming.
        """
        try:
            self._read()
        except Exception as failure:  # noqa: BLE001 -- handed to every reader of the stream
            # Something it handed on raised -- a charge, told what a turn spent: it reads
            # nothing more, so the server goes down with it, and whoever waits on the stream is
            # told why rather than left waiting on a process still up.
            self._failure = failure
            self.stop()
        finally:
            with self._routing:
                self._gone = True
                everyone = [*self._waiting.values(), *self._listening.values()]
            for mailbox in everyone:
                mailbox.put(None)  # it has stopped, and nothing more is coming

    def _read(self) -> None:
        """Reads the stream to its end for :meth:`_pump`, a message at a time."""
        assert self._proc.stdout is not None  # noqa: S101
        for line in self._proc.stdout:
            try:
                message: dict[str, Any] = json.loads(line)
            except json.JSONDecodeError:
                # Passed over rather than ending the reading: what a stop leaves of a message
                # the server was still writing, cut off where it went down, with the end of
                # the stream right after it.
                continue
            self._unreported(message)
            self._dispatch(message)

    def _unreported(self, message: dict[str, Any]) -> None:
        """Takes what Codex spends without this server reporting it at its model for what it is.

        An agent of Codex's own at work or a model of its own reviewing an approval
        (:data:`_DELEGATED`, :data:`_REVIEWING`), a compaction of the context, a request made
        again or a turn moved to another model: each is spending on threads, by requests or at
        models nothing this server reports as spent, so neither the attempt the message is of
        nor the one under way on its thread -- a turn's, a goal's or an operation's -- is exact
        (:meth:`~hmz.harnessdrivers.engine.Attempt.inexact`). Read before anything routes
        the message, which drops what a turn no longer reading its thread says.

        Args:
          message: The message read.
        """
        method = message.get("method")
        told = message.get("params")
        params = cast("dict[str, Any]", told) if isinstance(told, dict) else {}
        item = params.get("item")
        kind = (
            cast("dict[str, Any]", item).get("type") if isinstance(item, dict) else None
        )
        delegated = kind in _DELEGATED or method in _REVIEWING
        retried = method == _RETRYING and bool(params.get("willRetry"))
        if not (delegated or retried) and kind != _COMPACTING and method != _REROUTED:
            return
        thread = str(params.get("threadId") or "")
        if (
            kind == _COMPACTING
            and not (delegated or retried)
            and self.ledger is not None
            and self.ledger.holds(thread)
        ):
            return  # its records say what each compaction the turn waited for spent
        self._inexacts(thread, str(params.get("turnId") or ""))

    def _inexacts(self, thread: str, turn: str) -> None:
        """Says that what an attempt of a thread spent is not known, from the stream's reader.

        The attempt the turn named is of, and the one under way on the thread -- a turn's, a
        goal's or an operation's -- each for good
        (:meth:`~hmz.harnessdrivers.engine.Attempt.inexact`).
        """
        with self._routing:
            active = self._turning.get(thread)
            whose = self._whose(thread, turn, active)
            owner = self._owners.get(thread)
        session = owner() if owner is not None else None
        now = session._attempting() if session is not None else None
        of = whose[0] if whose is not None else now
        under = active.attempt if active is not None and active.attempt else now
        for attempt in {one for one in (of, under) if one is not None}:
            attempt.inexact()

    def _dispatch(self, message: dict[str, Any]) -> None:
        """Answers what the server asks of us, and routes everything else.

        Answering on threads of their own: what nobody may wait on here is the stream's one
        reader, which every turn of this server is being told things over. A request left
        unanswered stalls the turn holding the stream -- and with it every session of the
        agent -- so every one of them is answered. The turn asking its user something is put
        to that user; the rest are approvals, and refusing is not the answer they wanted but
        is an answer.

        An approval or a question is put to hooks and people only for the turn under way on
        its thread, or the goal being read there. One asked before that turn's start is
        answered waits for the answer to name it; one of a turn Codex started by itself, or
        of a thread nobody is reading, is refused as an error -- a hook steering its reason
        into the turn under way would be steering it into somebody else's.

        Args:
          message: The message read.
        """
        if "id" not in message or "method" not in message:
            self._route(message)
            return
        method = message["method"]
        if method in (*_APPROVALS, _ASKS):
            told: dict[str, Any] = message.get("params") or {}
            thread = str(told.get("threadId") or "")
            with self._routing:
                active = self._turning.get(thread)
                if active is not None and active.starting:
                    active.pending.append(message)
                    return
                theirs = (
                    active.turn != str(told.get("turnId") or "")
                    if active is not None
                    else thread not in self._listening
                )
            if not theirs:
                # On a thread of its own: asking waits on a person, and a hook is the flow's
                # own code, and neither may stop the stream every session is read from.
                answering = self._ask if method == _ASKS else self._approve
                threading.Thread(target=answering, args=(message,), daemon=True).start()
                return
        self._refuse(message)

    def _refuse(self, message: dict[str, Any]) -> None:
        """Answers something the server asked with an error, which is still an answer.

        Args:
          message: The request, as read.
        """
        self._write(
            {
                "jsonrpc": "2.0",
                "id": message["id"],
                "error": {"code": -32601, "message": "a flow answers nothing"},
            }
        )

    def _approve(self, message: dict[str, Any]) -> None:
        """Answers something the agent asked to be allowed to do, as its grant says.

        For an agent held to a fence the answer is yes: the server asks at all only where it
        was told to -- one of :data:`_ASKING` on a machine whose requirements forbid what the
        agent wants, `untrusted` while a hook is hung on `PERMISSION_REQUEST` -- and the fence,
        not the asking, is what holds the grant: a fence held from outside. Where Codex's own
        sandbox is all that holds it and the asking is only the requirements', the answer is
        no, a yes being a command run outside that sandbox (:meth:`CodexAgent.grants`). The one
        place a refusal actually stops an agent doing something is the moment the backend
        waits on, which is this one, so a hook hung on `PERMISSION_REQUEST` gets it first and
        may say no.

        For an agent with no fence the answer is no. Codex opened that thread at its own
        defaults and asks over them, and Humanize -- told nothing about this agent -- has
        nothing to say yes with. The hook is still fired there, so a flow watching its agent
        sees the moment and can put its own words on the refusal; what it cannot do is turn
        one round, `Verdict` carrying a refusal and no yes at all. So the answer there is no
        either way, in the hook's words where it gave any, which Codex ends as a turn that ran
        and did not do the thing.

        The three requests take two shapes of answer: a decision for a command and for a file
        change, and the permissions themselves for a request to widen the sandbox -- where
        granting is handing back the profile it asked for, and refusing is handing back none.

        Args:
          message: The request, as read.
        """
        told: dict[str, Any] = message.get("params") or {}
        wanted: dict[str, Any] = told.get("permissions") or {}
        about = next(
            (
                str(value)
                for name, value in told.items()
                if name not in _NAMING and isinstance(value, str) and value.strip()
            ),
            "",
        )
        asking = (
            self._agents[0].hooks.fire(
                Occasion(
                    moment=Moment.PERMISSION_REQUEST,
                    agent=self._agents[0].hooks.agent,
                    session=str(told.get("threadId") or ""),
                    tool=str(message["method"]).rsplit("/", 2)[-2],
                    about=about,
                    input=told,
                )
            )
            if self._agents
            else None
        )
        # A hook's no, or an agent with no fence -- and where there are no agents left to
        # ask, the grant is unreadable too, which is a request nothing here is driving and so
        # one more thing not to grant.
        granted = bool(self._agents) and cast("CodexAgent", self._agents[0]).grants(
            self
        )
        refused = not granted or (asking is not None and asking.refused)
        if message["method"] == _APPROVALS[2]:
            answer: dict[str, Any] = (
                {"permissions": {}}
                if refused
                else {"permissions": wanted, "scope": "turn"}
            )
        else:
            answer = {"decision": "decline" if refused else "accept"}
        self._write({"jsonrpc": "2.0", "id": message["id"], "result": answer})

    def _ask(self, message: dict[str, Any]) -> None:
        """Puts the questions a turn stopped on to whoever is driving the agent.

        The server takes an answer per question, keyed by the id it gave that question, and
        an answer is a list because a question may take more than one of its options. A
        question nobody is there to answer is answered with nothing, which the tool reads as
        having been skipped -- the turn goes on rather than waiting for a reply that is not
        coming.

        Args:
          message: The `item/tool/requestUserInput` request, as read.
        """
        told: dict[str, Any] = message.get("params") or {}
        answers: dict[str, dict[str, list[str]]] = {}
        questions: list[Any] = told.get("questions") or []
        for question in questions:
            labelled: list[str] = []
            for raw in cast("list[Any]", question.get("options") or []):
                option = cast("dict[str, Any]", raw)
                if isinstance(raw, dict) and option.get("label"):
                    labelled.append(str(option["label"]))
            offered = tuple(labelled)
            wanted = str(question.get("question") or question.get("header") or "")
            answer = (
                self._agents[0].asked(Question(text=wanted, options=offered))
                if (self._agents)
                else None
            )
            answers[str(question.get("id"))] = {"answers": [answer] if answer else []}
        self._write(
            {"jsonrpc": "2.0", "id": message["id"], "result": {"answers": answers}}
        )

    def _take(
        self, mailbox: _Mailbox, timeout: float | None = None
    ) -> dict[str, Any] | None:
        """Takes the next message this reader was handed.

        Args:
          mailbox: Where this reader's messages are put.
          timeout: How long to wait for one, or None to wait for as long as it takes.

        Returns:
          The message, or None if none arrived in the time given.

        Raises:
          subprocess.CalledProcessError: If the server stopped mid-turn.
        """
        try:
            message = mailbox.get(timeout=timeout)
        except queue.Empty:
            return None
        if message is None:
            mailbox.put(None)  # so that every later read finds it stopped too
            if self._failure is not None:
                said = f"codex: reading its app server failed: {self._failure!r}"
                raise Unrecoverable(1, self._argv, "", said) from self._failure
            raise Failed(self._proc.wait(), self._argv, "", self._stopped_saying())
        return message

    def _answer(self, message: dict[str, Any], said: str) -> Any:
        """Unwraps one answer.

        Args:
          message: The answer read.
          said: Whatever the agent had said by then, which a failure carries as its output.

        Returns:
          The result the server sent.

        Raises:
          subprocess.CalledProcessError: If the server sent an error instead.
        """
        if (refused := message.get("error")) is not None:
            raise Failed(1, self._argv, said, json.dumps(refused))
        return message.get("result")


def _turn_id(result: object) -> str:
    """The turn a `turn/start` answer names, or "" for an answer naming none.

    Args:
      result: The answer's result.

    Returns:
      The turn's id.
    """
    if not isinstance(result, dict):
        return ""
    turn: object = cast("dict[str, Any]", result).get("turn")
    if not isinstance(turn, dict):
        return ""
    return str(cast("dict[str, Any]", turn).get("id") or "")


#: What an operation that prints nothing is answered with, in the words Codex's own interface
#: says it in.
_DONE = {"thread/compact/start": "Context compacted"}
