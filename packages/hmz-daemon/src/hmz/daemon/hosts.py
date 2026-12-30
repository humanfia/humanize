"""The hosts this machine's daemon holds, and the epic subscriptions attached to them.

Each host is a flow runner, a process of its own standing in its workspace, which outlives the
daemon: started here apart from it, or left running by a daemon before this one, and reached down
the link it dialled to this daemon's socket (:mod:`hmz.daemon.carrying` says what goes over it).
A client never reaches a host: its session ends at the daemon, and each epic subscription it
opens is one frontend the daemon attaches to the host for it, whose messages come back up the
link tagged with the subscription and go out to the session as `epic.event`. Two calls needing a
host of one slot of one workspace at once take on one.
"""

from __future__ import annotations

import contextlib
import itertools
import os
import shlex
import sys
import threading
import time
from collections import deque
from concurrent.futures import Future
from typing import TYPE_CHECKING, Any

from hmz import where
from hmz.daemon.carrying import RELEASE

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Generator, Mapping
    from pathlib import Path

    from hmz.daemon.reach import Links
    from hmz.daemon.sessions import Session
    from hmz.rpc import Call, Peer

__all__ = ["CLOSED", "Hosted", "Hosts", "Subscription"]

#: How long a host is given to come up.
_PATIENCE = 10.0

#: How long a daemon coming up waits for the runners left running to dial it again.
_REDIALLING = 3.0

#: How long a runner whose link closed is given to end, after which it is let be.
_ENDING = 60.0

#: How long a host is given to say how it stands before it is answered for.
_ANSWERING = 5.0

#: How long a runner that is running but not linked is let be before it is looked for again.
_LOOKING = 0.05

#: How long a host that went may still be backing its epics up before its slot is free again.
_BACKING = 15.0

#: How long a host told to close is given before its runner is terminated, and then killed.
_FORCING = 20.0

#: How many hosts that went are kept as they last stood, where nobody asks: as many as notices.
_LEFT = 200

#: How often a subscription that asked for figures has them worked out again, at most.
_FIGURING = 1.0

#: What a host that is going, or has gone, refuses what it is asked with.
CLOSED = "this host has closed"

#: Why a subscription ends whose host process ended without closing.
WENT_AWAY = "the host went away"

#: Why an epic-scoped Ai-chan's subscription ends once another epic starts on its host.
OUT_OF_SCOPE = "out of Ai-chan's scope"


class Subscription:
    """One epic subscription: one frontend the daemon attached to a host for one session.

    What the host tells it waits until the subscription has been answered with its `sub`,
    so that a client never hears of a `sub` before it knows it.

    Attributes:
      session: The session it belongs to.
      sub: Its name in that session.
      hosted: The host it is attached to.
      tag: What the host's link names it by.
      client: Its client id, once the host gave one.
    """

    def __init__(
        self, session: Session, sub: str, hosted: Hosted, *, figures: bool
    ) -> None:
        self.session = session
        self.sub = sub
        self.hosted = hosted
        self.tag = f"{id(session):x}/{sub}"
        self.client = ""
        #: The start its starter attached with and reserved, until its `epic.start` asks it.
        self.attempt = ""
        #: What is told as it ends: what it holds at the daemon let go of with it.
        self.ending: list[Callable[[], None]] = []
        self._lock = threading.RLock()
        self._open = False
        self._held: list[dict[str, Any]] = []
        self._gone = False
        self._following: Any = None
        if figures:
            from hmz.runtime.watching.following import Following

            self._following = Following()

    @property
    def gone(self) -> bool:
        """Whether it has ended."""
        with self._lock:
            return self._gone

    def opened(self) -> None:
        """Sends what the host told it so far, now that it has been answered with its `sub`."""
        with self._lock:
            self._open = True
            held, self._held = self._held, []
            for message in held:
                self._sends(message)
        if self._following is not None and not self.gone:
            threading.Thread(
                target=self._figuring, daemon=True, name="hmz-figures"
            ).start()

    def told(self, message: dict[str, Any]) -> None:
        """Takes one message the host told this frontend.

        One of an epic-scoped Ai-chan's ends once another epic than hers starts on its host.
        """
        with self._lock:
            if self._gone:
                return
            # The daemon's own frontends, side questions' among them, carry no reach.
            reach = getattr(self.session, "reach", None)
            if (
                reach is not None
                and reach.scope == "epic"
                and self._open
                and message.get("type") == "run"
                and message.get("epic") not in (None, "", reach.epic)
            ):
                self.end(OUT_OF_SCOPE)
                return
            if self._following is not None:
                _follows(self._following, message)
            if not self._open:
                self._held.append(message)
                return
            self._sends(message)

    def _sends(self, message: dict[str, Any]) -> None:
        """Sends one message, under the lock; `gone` ends the subscription."""
        if self._gone:
            return
        self.session.tell("epic.event", {"sub": self.sub, "message": message})
        if message.get("type") == "gone":
            self._ends()

    def end(self, why: str, *, detaching: bool = True) -> None:
        """Ends it, telling the session why, and lets the host's frontend go.

        Args:
          why: What `gone` says.
          detaching: Whether the host is still to be told to let its frontend go.
        """
        with self._lock:
            if self._gone:
                return
            self._open = True
            self._sends({"type": "gone", "why": why})
        if detaching and self.client:
            self.hosted.detach(self.client)

    def holding(self, then: Callable[[], None], ending: Callable[[], None]) -> None:
        """Does `then` while it is held open, and has `ending` told once it ends.

        Raises:
          RpcError: 409 where it has ended already.
        """
        from hmz.rpc import Code, RpcError

        with self._lock:
            if self._gone:
                raise RpcError(Code.CONFLICT, "This frontend has gone.")
            then()
            self.ending.append(ending)

    def dropped(self) -> None:
        """Ends it silently, its session gone, and lets the host's frontend go."""
        with self._lock:
            if self._gone:
                return
            self._ends()
        if self.client:
            self.hosted.detach(self.client)

    def _ends(self) -> None:
        """Takes it off its session and its host. Under the lock."""
        self._gone = True
        with self.session.lock:
            if self.session.subs.get(self.sub) is self:
                del self.session.subs[self.sub]
        self.hosted.forget(self)
        # Each takes no lock but the registry's, which comes after this one's.
        for one in self.ending:
            with contextlib.suppress(Exception):
                one()
        if self._following is not None:
            with contextlib.suppress(Exception):
                self._following.close()

    def _figuring(self) -> None:
        """Sends the figures of the epic as they change, at most once a second."""
        last: dict[str, Any] | None = None
        while not self.gone:
            following = self._following
            if following is not None and following.run:
                with contextlib.suppress(Exception):
                    figures = {"type": "figures", **_figures(following)}
                    if figures != last:
                        last = figures
                        with self._lock:
                            self._sends(figures)
            time.sleep(_FIGURING)


class Hosted:
    """One host the daemon took on, reached down its link.

    Attributes:
      workspace: Its workspace.
      slot: Its slot.
      said: What it said of itself: `pid`, `workspace`, `started`, `slot`, `kind`, `protocol`.
      peer: The daemon's end of its link.
    """

    def __init__(self, workspace: str, slot: str) -> None:
        self.workspace = workspace
        self.slot = slot
        self.said: dict[str, Any] = {}
        self.peer: Peer | None = None
        #: Only a runner in another process can predate this daemon's release.
        self.older = False
        #: The record of its runner, whose `pid` is what ends it by force.
        self.record: Path | None = None
        #: How it stood as it went, as it said last of all; None while it is up, or where it
        #: went without saying.
        self.last: dict[str, Any] | None = None
        #: Whether the daemon has let go of it, which it does once.
        self.let_go = False
        self._lock = threading.Lock()
        self._subs: dict[str, Subscription] = {}

    @property
    def listed(self) -> dict[str, Any]:
        """Its entry in `hosts.list`."""
        return {
            key: self.said.get(key) for key in ("pid", "workspace", "started", "slot")
        }

    @property
    def keys(self) -> dict[str, Any]:
        """Its host-process keys."""
        return {
            key: self.said.get(key)
            for key in ("pid", "workspace", "started", "kind", "protocol")
        }

    def told(self, call: Call) -> None:
        """Takes one message the host sent up the link, for the subscription it names.

        What it says as it goes, `went`, is kept as how it last stood.
        """
        if call.method == "went":
            self.last = dict(call.params)
        if call.method != "told":
            return
        with self._lock:
            sub = self._subs.get(str(call.params.get("tag")))
        message = call.params.get("message")
        if sub is not None and isinstance(message, dict):
            sub.told(message)  # pyright: ignore[reportUnknownArgumentType]

    def attach(
        self,
        sub: Subscription,
        *,
        replay: bool,
        since: dict[str, Any] | None,
    ) -> str:
        """Attaches one frontend for a subscription, and answers its client id.

        Raises:
          RpcError: 409, as the host refused it.
        """
        with self._lock:
            self._subs[sub.tag] = sub
        try:
            said = self._call(
                "attach",
                {
                    "tag": sub.tag,
                    "name": sub.session.name or f"{_user()}@{sub.session.kind}",
                    "kind": sub.session.kind,
                    "replay": replay,
                    "since": since,
                },
            )
        except BaseException:
            self.forget(sub)
            raise
        return str(said["client"])

    def check_start(self) -> None:
        """Refuses new runs on an older runner, leaving its runs and attachments alone."""
        if not self.older:
            return
        from hmz.rpc import Code, RpcError
        from hmz.trust.machine import host

        stop = ["hmz", "run", "quit", "-w", self.workspace]
        if self.slot:
            stop.extend(("--slot", self.slot))
        raise RpcError(
            Code.CONFLICT,
            f"The host (pid {self.said['pid']}) runs an earlier release of hmz, "
            f"so once its runs end, run `{shlex.join(stop)}` "
            f"on the daemon's machine ({host()}) and retry.",
        )

    def ask(self, client: str, said: dict[str, Any]) -> dict[str, Any]:
        """Asks the host what one frontend asked, as it answers it: `ok`, and `why` where not.

        Raises:
          RpcError: 409, where the host could not be asked.
        """
        do = said.get("do")
        if do == "start" or (do == "aside" and said.get("runs")):
            self.check_start()
        answer: Any = self._call("ask", {"client": client, "said": said})
        return answer if isinstance(answer, dict) else {"ok": False, "why": "no answer"}  # pyright: ignore[reportUnknownVariableType]

    def started(self, said: dict[str, Any]) -> dict[str, Any]:
        """Starts an epic on the host as the daemon's own frontend, let go of once answered.

        Args:
          said: The start: `do` `start`, and what that takes.

        Returns:
          The host's answer, which says `ok`.
        """
        attached: Any = self._call(
            "attach",
            {
                "tag": f"daemon/{id(said):x}",
                "name": "hmz",
                "kind": "daemon",
                "replay": False,
                "since": None,
            },
        )
        client = str(attached["client"])
        try:
            return self.ask(client, said)
        finally:
            self.detach(client)

    def chat(self, said: dict[str, Any]) -> dict[str, Any]:
        """Asks the chat held there what `chat.*` asks, as the host answers it.

        Answered `ok`, and `why` and the `code` to refuse it with where not.

        Raises:
          RpcError: 409, where the host could not be asked.
        """
        if said.get("do") == "start":
            self.check_start()
        answer: Any = self._call("chat", {"said": said})
        return answer if isinstance(answer, dict) else {"ok": False, "why": "no answer"}  # pyright: ignore[reportUnknownVariableType]

    def env(self, said: dict[str, Any]) -> dict[str, Any]:
        """Asks the host for one `hosts.env.*`, attaching nobody: `ok`, else `why` and `code`.

        Raises:
          RpcError: 409, where the host could not be asked.
        """
        answer: Any = self._call("env", {"said": said})
        return answer if isinstance(answer, dict) else {"ok": False, "why": "no answer"}  # pyright: ignore[reportUnknownVariableType]

    def env_on(self, env: str) -> dict[str, Any] | None:
        """The machine an environment there is on, or None where its runner cannot say.

        Raises:
          RpcError: 409, where there is no such environment, or the host could not be asked.
        """
        from hmz.rpc import Closed, Code, RpcError

        if self.peer is None:
            raise RpcError(Code.CONFLICT, CLOSED)
        try:
            said: dict[str, Any] = self.peer.call("env_on", {"env": env})
        except RpcError:
            # Of an earlier release, which knows no such call: it may be any machine.
            return None
        except Closed:
            raise RpcError(Code.CONFLICT, CLOSED) from None
        if not said.get("ok"):
            raise RpcError(Code.CONFLICT, str(said.get("why") or "refused"))
        return said["on"]

    def holds(self, said: dict[str, Any], seconds: float) -> list[dict[str, Any]]:
        """Has its turns wait for a rewind, and answers the ones open on that machine.

        Args:
          said: What names the rewind, `hold`, and the machine, `on`, or None for any.
          seconds: How long it is given to answer.

        Raises:
          RpcError: 409 where it does not say, or its runner, of an earlier release, runs
            something: it may have one open there.
          Closed: Where its link has closed: it has gone, or dials again.
        """
        from hmz.rpc import Closed, Code, RpcError

        if self.peer is None:
            raise Closed(CLOSED)
        try:
            return self.peer.call("hold", said, timeout=max(seconds, 0.0))["working"]
        except TimeoutError:
            raise _unknown(self.workspace, self.said.get("pid")) from None
        except RpcError:
            status = self.status()
        if "state" not in status:
            raise _unknown(self.workspace, self.said.get("pid"))
        if status["state"] == "idle" or status.get("turn") == "done":
            return []
        raise RpcError(
            Code.CONFLICT,
            f"The host of {self.workspace} (pid {self.said.get('pid')}) runs an earlier "
            "release of hmz, which cannot tell whether a turn of its is open here; rewind "
            "once what it runs has ended.",
        )

    def tells(self, method: str, said: dict[str, Any]) -> None:
        """Tells it something it does not answer, where its link is open still."""
        from hmz.rpc import Closed

        if self.peer is not None:
            with contextlib.suppress(Closed):
                self.peer.notify(method, said)

    def detach(self, client: str) -> None:
        """Lets one frontend go, without waiting on the host."""
        threading.Thread(
            target=self._quietly, args=("detach", {"client": client}), daemon=True
        ).start()

    def status(self) -> dict[str, Any]:
        """How the host stands, or what is known of it without asking where it will not say."""
        try:
            said: Any = self._call("status", {}, timeout=_ANSWERING)
        except Exception:  # noqa: BLE001 -- a host that will not say is answered for
            said = None
        if isinstance(said, dict):
            return said  # pyright: ignore[reportUnknownVariableType]
        return {**self.keys, "slot": self.slot, "attached": 0, "flows": [], "calls": []}

    def detach_all(self) -> int:
        """Lets every frontend go, and answers how many."""
        said: Any = self._call("detach_all", {}, timeout=_ANSWERING)
        return int(said.get("let_go") or 0) if isinstance(said, dict) else 0  # pyright: ignore[reportUnknownArgumentType, reportUnknownMemberType]

    def stop(self) -> None:
        """Closes the host, which then goes: by force, where it has not within a while."""
        from hmz.rpc import Closed

        if self.peer is not None:
            with contextlib.suppress(Closed):
                self.peer.notify("close")
            threading.Thread(target=self._forces, daemon=True, name="hmz-force").start()

    def _forces(self) -> None:
        """Ends the runner's process group where it has not gone by itself.

        Terminated first, and killed where that did not end it either.
        """
        import signal

        if self.peer is None or self.record is None:
            return
        if self.peer.wait(_FORCING):
            return
        for how in (signal.SIGTERM, signal.SIGKILL):
            pid = where.recorded(self.record).get("pid")
            if not isinstance(pid, int) or not where.running(self.record):
                return
            _signals(pid, how)
            ended = time.monotonic() + _FORCING
            while time.monotonic() < ended and where.running(self.record):
                time.sleep(0.2)

    def forget(self, sub: Subscription) -> None:
        """Stops handing a subscription what the host tells it."""
        with self._lock:
            if self._subs.get(sub.tag) is sub:
                del self._subs[sub.tag]

    def went(self) -> None:
        """Ends every subscription still attached, once the host's link has closed."""
        with self._lock:
            subs = list(self._subs.values())
        for sub in subs:
            sub.end(WENT_AWAY, detaching=False)

    def _call(
        self, method: str, params: dict[str, Any], timeout: float | None = None
    ) -> Any:
        from hmz.rpc import Closed, Code, RpcError, Unsent

        if self.peer is None:
            raise RpcError(Code.CONFLICT, CLOSED)
        try:
            return self.peer.call(method, params, timeout=timeout)
        except Unsent:
            # Closed before the call went: it was never carried out.
            raise RpcError(Code.CONFLICT, CLOSED) from None
        except Closed:
            # Carried, and the link went before the answer: what was asked may have been
            # done, which is said apart from a host closed before it was asked.
            raise RpcError(Code.CONFLICT, CLOSED, {"lost": True}) from None
        except RpcError as why:
            raise RpcError(Code.CONFLICT, _why(why.message)) from None

    def _quietly(self, method: str, params: dict[str, Any]) -> None:
        with contextlib.suppress(Exception):
            self._call(method, params, timeout=_ANSWERING)


def _signals(pid: int, how: int) -> None:
    """Signals a runner's process group, which it leads: it and every CLI it started.

    A runner whose group is this process's own -- which a runner never is -- is signalled
    alone, never this process with it.
    """
    try:
        group = os.getpgid(pid)
    except OSError:
        return
    with contextlib.suppress(OSError):
        if group == os.getpgid(0):
            os.kill(pid, how)
        else:
            os.killpg(group, how)


def _unknown(workspace: object, pid: object) -> Exception:
    """Why nothing is rewound while a host cannot be asked what it has open."""
    from hmz.rpc import Code, RpcError

    return RpcError(
        Code.CONFLICT,
        f"The host of {workspace} (pid {pid}) does not answer, so whether a turn of its is "
        "open here is not known, and nothing is rewound.",
    )


def _why(message: str) -> str:
    """A host's failure as it is refused: its own words, without what the link adds."""
    return message.removeprefix("Something went wrong here: ")


def _user() -> str:
    """Who is at this end, as a frontend is named for want of a name."""
    import getpass

    from hmz import settings

    user = settings.text("name")
    if not user:
        with contextlib.suppress(OSError, KeyError):
            user = getpass.getuser()
    return user or "somebody"


class Hosts:
    """Every host the daemon took on, by workspace and slot.

    Args:
      changed: Called whenever a host is taken on or goes.
    """

    def __init__(self, changed: Callable[[], None]) -> None:
        self._changed = changed
        self._lock = threading.Lock()
        self._held: dict[tuple[str, str], Hosted] = {}
        self._starting: dict[tuple[str, str], Future[Hosted]] = {}
        #: Every slot of a chat or an `hmz run` whose host has gone, which is not started again.
        self._gone: set[tuple[str, str]] = set()
        #: How each host that has gone stood as it went, until `left` is asked.
        self._left: dict[tuple[str, str], dict[str, Any]] = {}
        self._order = itertools.count()
        #: Whether a host was ever taken on.
        self.ever = False
        #: What starts the host of an `ai:` slot, and listens on its scoped link while it is
        #: up; None where nothing does, and every `ai:` slot is of no conversation.
        self.ai: Links | None = None
        #: The runner each record's host is waited for from, as it is started.
        self._waiting: dict[Path, Future[Hosted]] = {}
        #: The records of the runners left running that have not dialled this daemon yet.
        self._expected: set[Path] = set()
        #: Every host whose link is open, by its runner's record, whether held yet or not.
        self._linked: dict[Path, Hosted] = {}
        #: The records of the runners that said they went, which run nothing more however long
        #: they take to end.
        self._ending: set[Path] = set()
        #: Every rewind going, by what names it, as each host is told of it.
        self._rewinds: dict[str, dict[str, Any]] = {}
        #: The last ones over, for a host that dials again and may not have been told so.
        self._over: deque[dict[str, Any]] = deque(maxlen=16)
        #: Whether the daemon is letting go of every host, as it goes.
        self._releasing = False
        #: Every start reserved here, by workspace and what it is called: the subscription its
        #: starter attached with it, and whether that subscription's start of it is being
        #: handed to the host. From the attaching until the host answered that start, or the
        #: subscription ended before it was asked.
        self._attempts: dict[tuple[str, str], tuple[Subscription, bool]] = {}

    def __len__(self) -> int:
        with self._lock:
            return len(self._held) + len(self._starting)

    def listed(self) -> list[Hosted]:
        """Every host taken on, in the order taken on."""
        with self._lock:
            return list(self._held.values())

    def get(self, workspace: str, slot: str) -> Hosted | None:
        """The host of a workspace and slot, or None where none is held."""
        with self._lock:
            return self._held.get((workspace, slot))

    def gone(self, workspace: str, slot: str) -> bool:
        """Whether the host of a chat's or an `hmz run`'s slot has gone, not to come back."""
        with self._lock:
            return (workspace, slot) in self._gone

    def reserve(self, workspace: str, attempt: str, sub: Subscription) -> None:
        """Reserves a start of an epic of a workspace for the subscription that will ask it.

        Args:
          workspace: The workspace.
          attempt: What the start is called.
          sub: The subscription its starter attached.

        Raises:
          RpcError: 409 where a start of that name is reserved here already.
        """
        from hmz.rpc import Code, RpcError

        key = (workspace, attempt)

        def reserves() -> None:
            with self._lock:
                if key in self._attempts:
                    raise RpcError(Code.CONFLICT, f"{attempt} is starting already.")
                self._attempts[key] = (sub, False)

        # Its lock first, then this registry's, as its ending takes them: so that it ends
        # either before the reservation, refusing it, or after, letting it go.
        sub.holding(reserves, lambda: self._unreserved(key, sub))

    @contextlib.contextmanager
    def handing(
        self, workspace: str, attempt: str, sub: Subscription
    ) -> Generator[None]:
        """Holds a reserved start as its subscription hands it to the host, and lets it go after.

        Raises:
          RpcError: 409 where it is not this subscription's, or its subscription has ended:
            a start asked after its starter went is not started.
        """
        from hmz.rpc import Code, RpcError

        key = (workspace, attempt)
        with self._lock:
            held = self._attempts.get(key)
            if held is None or held[0] is not sub:
                raise RpcError(
                    Code.CONFLICT, f"{attempt} is no start this frontend reserved."
                )
            self._attempts[key] = (sub, True)
        try:
            yield
        finally:
            with self._lock:
                self._attempts.pop(key, None)

    @contextlib.contextmanager
    def rewinding(self, by: Hosted, env: str) -> Generator[list[dict[str, Any]]]:
        """Holds the turns of every other host while one rewinds an environment of its own.

        The one that rewinds sees to its own turns. A host that says nothing in time, a runner
        still running that has not dialled among them, counts as one with a turn open there.

        Args:
          by: The host that is to rewind.
          env: The environment, by its id there.

        Yields:
          The sessions the other hosts have at work on that machine, each its role and where.

        Raises:
          RpcError: 409 where one cannot say what it has open, or the one that rewinds could
            not tell whether what they have open is there.
        """
        import secrets

        from hmz.rpc import Code, RpcError

        hold = secrets.token_hex(8)
        said: dict[str, Any] = {"hold": hold, "on": by.env_on(env)}
        with self._lock:
            self._rewinds[hold] = said
        try:
            working = self._working(by, said)
            if working and said["on"] is None:
                raise RpcError(
                    Code.CONFLICT,
                    f"The host (pid {by.said.get('pid')}) runs an earlier release of hmz, "
                    f"which cannot tell whether {working[0]['role']} of another host is "
                    "working here; rewind once that turn has ended.",
                )
            yield working
        finally:
            with self._lock:
                del self._rewinds[hold]
                over = {"hold": hold}
                self._over.append(over)
                told = list(self._linked.values())
            for one in told:
                one.tells("unhold", over)

    def _working(self, by: Hosted, said: dict[str, Any]) -> list[dict[str, Any]]:
        """What every host but one has open, those that dial again meanwhile among them.

        Raises:
          RpcError: 409 where one does not say in time.
        """
        from hmz.rpc import Closed

        until = time.monotonic() + _ANSWERING
        working: list[dict[str, Any]] = []
        heard = {by.record}
        while True:
            with self._lock:
                linked = [it for it in self._linked.items() if it[0] not in heard]
            for record, one in linked:
                with contextlib.suppress(Closed):
                    working.extend(one.holds(said, until - time.monotonic()))
                    heard.add(record)
            with self._lock:
                heard |= self._ending
            silent = next(
                (one for one in _records() if one not in heard and where.running(one)),
                None,
            )
            if silent is None:
                return working
            if time.monotonic() > until:
                record = where.recorded(silent)
                raise _unknown(record.get("workspace", "?"), record.get("pid", "?"))
            time.sleep(_LOOKING)

    def attempted(self, workspace: str, attempt: str) -> bool:
        """Whether a start of that name is reserved here: until asked, or its frontend gone."""
        with self._lock:
            return (workspace, attempt) in self._attempts

    def _unreserved(self, key: tuple[str, str], sub: Subscription) -> None:
        """Lets go of a start its subscription reserved and never asked, as it ends."""
        with self._lock:
            held = self._attempts.get(key)
            if held is not None and held[0] is sub and not held[1]:
                del self._attempts[key]

    def left(self) -> dict[tuple[str, str], dict[str, Any]]:
        """How each host that went since this was last asked stood as it went, asked once.

        A host goes as soon as it is idle, an `hmz run`'s right after its epic ends: how it
        stood then is what the notice of that epic is made of, which no status asked of the
        hosts still held would say.

        Returns:
          Each one's last status by workspace and slot, less those that went without saying.
        """
        with self._lock:
            left, self._left = self._left, {}
        return left

    def opened(self, workspace: str, slot: str) -> Hosted:
        """The host of a workspace and slot, started where none is.

        `slot` `chat:` or `exec:` alone is a new slot of that kind. An `ai:` slot's host is
        started as its Ai-chan conversation's, again once it
        has gone.

        Raises:
          RpcError: 409 for a chat or an `hmz run` whose host has gone, or an Ai-chan host
            that refused its start; 404 for an `ai:` slot of no conversation; and 503 where
            the host could not be started.
        """
        from hmz.rpc import Code, RpcError

        if slot in ("chat:", "exec:"):
            slot = where.chat(slot[:-1])
        key = (workspace, slot)
        with self._lock:
            held = self._held.get(key)
            if held is not None:
                return held
            if slot.startswith("ai:") and self.ai is None:
                raise RpcError(
                    Code.NOT_FOUND, f"There is no Ai-chan conversation {slot}."
                )
            if key in self._gone:
                raise RpcError(
                    Code.CONFLICT,
                    "This chat has folded away."
                    if slot.startswith("chat:")
                    else "This epic has ended.",
                )
            starting = self._starting.get(key)
            mine = starting is None
            if starting is None:
                starting = self._starting[key] = Future()
        if mine:
            self._starts_up(workspace, slot, starting)
        return starting.result()

    def _starts_up(self, workspace: str, slot: str, starting: Future[Hosted]) -> None:
        """Starts the host of a slot, and settles what those waiting on it are answered."""
        from hmz.rpc import Code, RpcError

        key = (workspace, slot)
        ai = self.ai if slot.startswith("ai:") else None
        try:
            env = ai.before(workspace, slot) if ai is not None else None
            hosted = self._starts(workspace, slot, env)
        except Exception as why:  # noqa: BLE001 -- whoever waits on it is told why
            with self._lock:
                del self._starting[key]
            if ai is not None:
                ai.went(slot)
            starting.set_exception(
                why
                if isinstance(why, RpcError)
                else RpcError(Code.UNAVAILABLE, f"The host could not be started: {why}")
            )
            return
        with self._lock:
            del self._starting[key]
            self.ever = True
            # Held only while its link is open: one that closed on its way here is
            # gone already, and its link's closing found nothing to let go of.
            if hosted.peer is not None and not hosted.peer.closed:
                self._held[key] = hosted
            up = key in self._held
        if not up:
            starting.set_exception(
                RpcError(Code.UNAVAILABLE, "The host went as it came up.")
            )
        elif ai is not None:
            try:
                # An older runner dialled back while we waited for this slot. Follow its
                # conversation as in hello, without starting another or closing this one.
                if hosted.older:
                    ai.again(hosted)
                else:
                    ai.after(hosted)
            except Exception as why:  # noqa: BLE001 -- whoever waits on it is told why
                if not hosted.older:
                    hosted.stop()
                starting.set_exception(
                    why
                    if isinstance(why, RpcError)
                    else RpcError(Code.CONFLICT, f"Ai-chan could not start: {why}")
                )
            else:
                starting.set_result(hosted)
        else:
            starting.set_result(hosted)
        self._changed()

    def _starts(
        self, workspace: str, slot: str, env: dict[str, str] | None = None
    ) -> Hosted:
        """Starts the runner of a host apart from this daemon, and waits for it to dial in.

        `env` is put beside the daemon's environment. A runner already running there -- one a
        daemon before this one started -- is waited for as it is: it dials this daemon by
        itself. One that went a moment ago is still on its way out, holding its record while
        it backs its epics up and dialling nobody: it is waited out, and one started after it.
        """
        record = where.hosted(where.at(), workspace, slot)
        ends = time.monotonic() + _PATIENCE + _BACKING
        with self._lock:
            waiting = self._waiting.setdefault(record, Future())
        started = False
        try:
            while True:
                with contextlib.suppress(TimeoutError):
                    return waiting.result(timeout=0.1)
                _foreign(record)
                if not where.running(record):
                    if started:
                        raise OSError(
                            f"the runner ended before it came up; {where.LOG} says why"
                        )
                    # Not one of ours where another held the record as it came up -- this
                    # daemon settling the runner before, say -- and that one has gone since.
                    started = _detaches(workspace, slot, env or {})
                if time.monotonic() > ends:
                    raise OSError("the runner did not come up in time")
        finally:
            with self._lock:
                if self._waiting.get(record) is waiting:
                    del self._waiting[record]

    def hello(
        self,
        peer: Peer,
        said: dict[str, Any],
        taken: Callable[[Hosted], None] | None = None,
    ) -> Hosted:
        """Takes on the runner that dialled this daemon and said `runners.hello`.

        It is handed to whoever started it, or, where nobody waits for it -- a runner a
        daemon before this one started -- held from now on, as if started here.

        Args:
          peer: The daemon's end of the runner's link, which its session came in on.
          said: Its `workspace`, `slot`, `pid`, `started`, `protocol` and optional `version`.
          taken: Told the host as it is taken on, before anybody else can reach it.

        Raises:
          RpcError: 409 where another runner holds that workspace and slot here already.
        """
        from packaging.version import InvalidVersion, Version

        from hmz.rpc import Code, RpcError

        workspace, slot = str(said["workspace"]), str(said["slot"])
        hosted = Hosted(workspace, slot)
        try:
            hosted.older = Version(said.get("version", "")) < Version(RELEASE)
        except InvalidVersion:
            # Runners before 0.4.1 said no version. An unreadable one is no better.
            hosted.older = True
        hosted.said = {
            "pid": said.get("pid"),
            "workspace": workspace,
            "started": said.get("started"),
            "slot": slot,
            "kind": "host",
            "protocol": said.get("protocol"),
        }
        hosted.peer = peer
        hosted.record = where.hosted(where.at(), workspace, slot)
        key = (workspace, slot)
        with self._lock:
            held = self._held.get(key)
            if held is not None and held.peer is not None and not held.peer.closed:
                raise RpcError(
                    Code.CONFLICT,
                    f"The runner of {workspace} {slot} is held here already.",
                )
            self._expected.discard(hosted.record)
            self._linked[hosted.record] = hosted
            self._ending.discard(hosted.record)
            for one in self._over:
                hosted.tells("unhold", one)
            for one in self._rewinds.values():
                # Before anybody can ask it to start anything.
                hosted.tells("hold", one)
            if taken is not None:
                taken(hosted)
            waiting = self._waiting.pop(hosted.record, None)
            if waiting is None:
                self._held[key] = hosted
                self._gone.discard(key)
                self.ever = True
        if waiting is not None:
            waiting.set_result(hosted)
            return hosted
        if slot.startswith("ai:") and self.ai is not None:
            with contextlib.suppress(Exception):
                self.ai.again(hosted)
        self._changed()
        return hosted

    def adopted(self) -> None:
        """Takes in hand every runner a daemon before this one left.

        Each runner still running dials this daemon by itself, and is held once it has said
        `runners.hello`: this waits a few seconds for them, so that what is asked first finds
        them held. The record of one that ended is read and removed, its runs settled where it
        did not end well or died without saying.
        """
        try:
            at = where.hosts(where.at())
        except OSError:
            return
        ended: list[Path] = []
        for record in sorted(at.glob("*.json")):
            if where.running(record):
                if "workspace" not in where.recorded(record):
                    continue
                with self._lock:
                    if not any(one.record == record for one in self._held.values()):
                        self._expected.add(record)
            else:
                ended.append(record)
        if ended:
            threading.Thread(
                target=_ends, args=(ended,), daemon=True, name="hmz-settle"
            ).start()
        until = time.monotonic() + _REDIALLING
        while time.monotonic() < until:
            with self._lock:
                expected = {one for one in self._expected if where.running(one)}
                self._expected = expected
            if not expected:
                break
            time.sleep(0.05)
        with self._lock:
            self._expected.clear()
        self._changed()

    def went(self, hosted: Hosted) -> None:
        """Lets go of a host whose link has closed, and of every subscription to it.

        A slot is gone for good only once its host was held: one that never came up may be
        started again. An Ai-chan host is started again as it is attached to, and its scoped
        link goes with it.
        """
        key = (hosted.workspace, hosted.slot)
        with self._lock:
            if hosted.let_go:
                return
            hosted.let_go = True
            if hosted.record is not None:
                if self._linked.get(hosted.record) is hosted:
                    del self._linked[hosted.record]
                if hosted.last is not None:
                    self._ending.add(hosted.record)
            mine = self._held.get(key) is hosted
            if mine:
                del self._held[key]
                if hosted.last is not None:
                    self._left[key] = hosted.last
                    # Nobody asks a private daemon: the oldest go, rather than all be kept.
                    while len(self._left) > _LEFT:
                        del self._left[next(iter(self._left))]
                if hosted.slot and not hosted.slot.startswith("ai:"):
                    self._gone.add(key)
            held = {workspace for workspace, _ in self._held}
        if mine and hosted.slot.startswith("ai:") and self.ai is not None:
            self.ai.went(hosted.slot)
        hosted.went()
        # The record of a runner that has ended is nobody's to read once it has gone from
        # here, once its runs are settled where it did not end well.
        if hosted.record is not None and not self._releasing:
            threading.Thread(
                target=self._outlasts,
                args=(hosted,),
                daemon=True,
                name="hmz-runner-end",
            ).start()
        if mine:
            # A folderless workspace nothing was started in leaves no directory behind.
            with contextlib.suppress(Exception):
                swept(hosted.workspace, held)
        self._changed()

    def outwaited(self, hosted: Hosted) -> bool:
        """Whether a host that said it has closed is gone, waited for a while.

        Its link closes a moment after it lets its frontends go; until then it is held still.
        """
        ended = time.monotonic() + _ANSWERING
        while self.get(hosted.workspace, hosted.slot) is hosted:
            if time.monotonic() > ended:
                return False
            time.sleep(0.05)
        return True

    def _outlasts(self, hosted: Hosted) -> None:
        """Waits for a runner whose link closed to end, and settles what it left.

        One that comes back -- its link closed while it still runs, and dialled again -- is
        let be.
        """
        record = hosted.record
        if record is None:
            return
        until = time.monotonic() + _ENDING
        while where.running(record):
            again = self.get(hosted.workspace, hosted.slot)
            if time.monotonic() > until or (again is not None and again is not hosted):
                return
            time.sleep(0.2)
        with self._lock:
            self._ending.discard(record)
        _ends([record])

    def release_all(self) -> None:
        """Lets go of every host, as the daemon goes, leaving each running for the next one."""
        self._releasing = True
        for hosted in self.listed():
            if hosted.peer is not None:
                hosted.peer.close()


def swept(workspace: str, held: Collection[str]) -> None:
    """Removes a folderless workspace's directory once nothing is left of it.

    Kept while an epic or a chat of it is recorded or a host stands in it; a workspace that is
    somebody's folder is never touched.

    Args:
      workspace: The workspace, by its whole path.
      held: The workspaces a host stands in.
    """
    import shutil

    from hmz.runtime.epic import chats, epics

    if (
        where.owned_folderless(workspace)
        and workspace not in held
        and not epics(workspace)
        and not chats(workspace)
    ):
        shutil.rmtree(workspace, ignore_errors=True)


def _follows(following: Any, message: dict[str, Any]) -> None:
    """Works out what one message means for the figures of its epic."""
    kind = message.get("type")
    with contextlib.suppress(Exception):
        if kind == "started":
            following.started(message)
        elif kind == "printed":
            following.printed(str(message.get("text") or ""))
        elif kind == "opened":
            following.opened(message)
        elif kind == "event":
            following.heard(message)
        elif kind == "ended":
            following.ended(message)
        elif (
            kind == "run"
            and message.get("state") == "running"
            and int(message.get("run") or 0) > following.run
        ):
            following.started(message)


def _figures(following: Any) -> dict[str, Any]:
    """What an epic has done and spent, worked out of its history records."""
    from hmz.model.figures import lasting, thousands
    from hmz.model.watching import tallied

    monitor = following.monitor
    moment = time.monotonic()
    ended = monitor.until
    elapsed = max(0.0, (ended if ended is not None else moment) - monitor.began)
    agents = monitor.shape()
    sessions = monitor.shape(sessions=True)
    lines = tallied(monitor)

    def node(name: str, shape: Any) -> dict[str, Any]:
        return {
            "name": name,
            "turns": shape.turns.get(name, 0),
            "working": name in shape.working,
            "since": round(shape.since.get(name, 0.0), 1),
            "lasting": lasting(shape.since.get(name, 0.0)),
            "used": shape.used.get(name, 0),
            "tokens": thousands(shape.used.get(name, 0)),
            "under": [
                {"whose": one.whose, "about": one.about, "working": one.working}
                for one in shape.under.get(name, ())
            ],
        }

    return {
        "run": following.run,
        "elapsed": round(elapsed, 1),
        "lasting": lasting(elapsed),
        "ended": ended is not None,
        "agents": [node(name, agents) for name in agents.turns],
        "sessions": [node(key, sessions) for key in sessions.turns],
        "handovers": [
            {"from": sender, "to": receiver, "count": count}
            for (sender, receiver), count in agents.handovers.items()
        ],
        "latest": list(agents.latest) if agents.latest else None,
        "spending": [
            {
                "model": spend.model,
                "tokens": spend.tokens,
                "rate": round(spend.rate, 1),
                "dollars": spend.dollars,
                "money": _money(spend.dollars),
                "kinds": dict(spend.kinds),
            }
            for spend in monitor.spending()
        ],
        "reckoning": [
            {"kind": one.kind, "tokens": one.tokens, "whole": one.whole}
            for one in monitor.reckoning()
        ],
        "tally": list(lines) if lines else [],
    }


def _money(dollars: float | None) -> str:
    """Dollars as the figures write them, "" for a price nobody knows."""
    if dollars is None:
        return ""
    from hmz.model.figures import money

    return money(dollars)


def _records() -> list[Path]:
    """The record of every runner in the daemon's directory; none where that has gone."""
    try:
        return sorted(where.hosts(where.found()).glob("*.json"))
    except FileNotFoundError:
        return []


def _foreign(record: Path) -> None:
    """Refuses a slot whose record an earlier build's process holds, which never dials here.

    Raises:
      RpcError: 409, naming the process, while it runs.
    """
    from hmz.rpc import Code, RpcError

    said = where.recorded(record)
    if said and "workspace" not in said and where.running(record):
        raise RpcError(
            Code.CONFLICT,
            f"these runs are held by an earlier Humanize (pid {said.get('pid', '?')}); "
            "stop it with that version",
        )


def _ends(records: Collection[Path]) -> None:
    """Removes the record of each runner that ended, settling its runs first where it died.

    One that said it ended with status 0 has nothing to settle; one that ended with another,
    or that never said it ended -- killed, or gone with the machine -- leaves its runs as they
    stood, each written down here as ended `failed`, and what it started is killed with its
    process group. A record that says nothing of a runner, left by an earlier build, is removed
    alone. Each is held locked while it is settled, so that no runner starts on it meanwhile.
    """
    import fcntl
    import signal

    from hmz.daemon.carrying import logged, settles

    for record in records:
        try:
            lock = os.open(f"{record}.lock", os.O_RDWR | os.O_CLOEXEC)
        except FileNotFoundError:
            record.unlink(missing_ok=True)
            continue
        except OSError:
            # Whether its runner still runs cannot be told: its record stays.
            continue
        try:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                # Running: one started on it again, or the one that wrote it.
                continue
            said = where.recorded(record)
            workspace, slot = said.get("workspace"), said.get("slot")
            status, pid = said.get("status"), said.get("pid")
            if said.get("state") == "ended" and status == 0:
                record.unlink(missing_ok=True)
                continue
            if isinstance(pid, int) and pid > 1 and pid != os.getpgid(0):
                # What it started outlives it in its group, which keeps its number taken.
                with contextlib.suppress(OSError):
                    os.killpg(pid, signal.SIGKILL)
            if isinstance(workspace, str) and isinstance(slot, str):
                try:
                    settles(
                        workspace, slot, status if isinstance(status, int) else None
                    )
                except Exception:  # noqa: BLE001 -- one that cannot be settled keeps no other
                    logged(
                        f"the runs of the runner of {workspace} could not be settled"
                    )
            record.unlink(missing_ok=True)
        finally:
            os.close(lock)


def _detaches(workspace: str, slot: str, env: Mapping[str, str]) -> bool:
    """Starts the runner of a host apart from this daemon, and comes back once it runs.

    A fresh interpreter in a session of its own, which forks once more so that it is nobody's
    child, and says down a pipe that it holds its record -- or why it could not. One that
    finds another holding the record already -- a runner started a moment ago -- is no
    failure: that one is the runner, until it ends.

    Returns:
      Whether the runner started here holds the record: False where another held it.

    Raises:
      OSError: If it could not be started, with why.
    """
    import selectors
    import subprocess
    import tempfile

    where.hosts(where.at())
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(Exception):
            stream.flush()
    reading, telling = os.pipe()
    try:
        log = os.open(
            where.at() / where.LOG, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600
        )
        try:
            process = subprocess.Popen(
                [
                    sys.executable,
                    "-Pm",
                    "hmz.daemon.detached",
                    "runner",
                    workspace,
                    slot,
                    str(telling),
                ],
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                pass_fds=(telling,),
                start_new_session=True,
                # The daemon's directory is in the temporary directory, which the runner has
                # to find where this one did.
                env={**os.environ, "TMPDIR": tempfile.gettempdir(), **env},
            )
        finally:
            os.close(log)
    except OSError:
        os.close(reading)
        raise
    finally:
        os.close(telling)
    said = b""
    selector = selectors.DefaultSelector()
    selector.register(reading, selectors.EVENT_READ)
    try:
        until = time.monotonic() + _PATIENCE
        while time.monotonic() < until and b"\n" not in said:
            if not selector.select(0.1):
                continue
            more = os.read(reading, 1 << 12)
            if not more:
                break
            said += more
    finally:
        selector.close()
        os.close(reading)
        # Gone already: it forked the runner and exited, so that the runner's parent is
        # whatever adopts it rather than this.
        with contextlib.suppress(subprocess.TimeoutExpired):
            process.wait(_PATIENCE)
    why = said.decode(errors="replace").strip()
    if why.startswith("running"):
        return True
    if " is held by pid " in why:
        return False
    raise OSError(why or f"it ended before it came up; {where.LOG} says why")
