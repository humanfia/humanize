"""Calling an env backend: the host process it runs in, started by this process for it.

A backend is never imported here. The first time this process asks something of one, it
starts the backend's host (:mod:`hmz.envbackends.host`) as a child of its own --
`python -m hmz.envbackends.host [--site DIR] PACKAGE`, on this process's interpreter, with what
the backend depends on installed first (:func:`.installing.prepared`) -- and every later ask
of that backend by this process goes to that one child, as JSON-RPC 2.0 over its standard
input and output (:mod:`hmz.rpc`). So there is one host per backend per process that opens
its environments: the daemon's, a run's, a worker's. A host started before a fork is not the
child's: the child starts its own.

The host lives exactly as long as this process: it reads its standard input to its end, which
comes when this process closes it or dies, and exits then. It is put in a session of its own,
so that an interrupt typed at a terminal this process runs in reaches this process alone, which
may still have machines to close through it. A host that dies before this process does is
started again by the next ask; what the backend said on its error is logged, and its last
lines are what an ask that found it gone says.

Every ask is a coroutine. Cancelling one cancels the call in the host -- the backend's own
coroutine -- by a `cancel` notification naming the token the call carries. A line of progress
the backend reports while it opens a machine is handed to the callback the ask gave. An error
the backend raised is raised here as the flow API's error it was; a host that cannot be started,
or ended under an ask, as :class:`~hmz.flows.EnvUnavailable`.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import subprocess
import sys
import threading
import uuid
from collections import deque
from typing import TYPE_CHECKING, Any, cast

from hmz.envbackends import Check, OpenRequest, Sandbox
from hmz.flows import EnvError, EnvUnavailable, ResourceUnmet
from hmz.rpc import Closed, Code, Peer, RpcError

from .sites import prepared

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from concurrent.futures import Future

    from hmz.rpc import Call

    from .finding import Backend

__all__ = ["Host", "hosted"]

_log = logging.getLogger(__name__)

#: How many of the last lines a host wrote on its error are kept, to say why it ended.
_KEPT = 20

#: How long a host told to end is given before it is killed.
_ENDING = 5.0


class _Child:
    """A host's standard input and output, as one pipe."""

    def forget(self) -> None:
        """Closes this process's ends of the pipes, leaving the host to whoever forked this.

        Only while they are still the host's: once closed here, their numbers may be another
        descriptor's -- a terminal's, the pipe a forked program reports its exec on -- which
        is not to be touched. Takes no lock, since it runs in a child just forked, where a
        lock another thread held at the fork is held for good.
        """
        if self._closed:
            return
        for one in (self._in, self._out):
            with contextlib.suppress(OSError):
                os.close(one)

    def __init__(self, process: subprocess.Popen[bytes]) -> None:
        assert process.stdin is not None  # noqa: S101
        assert process.stdout is not None  # noqa: S101
        self._in = process.stdin.fileno()
        self._out = process.stdout.fileno()
        self._process = process
        self._closing = threading.Lock()
        self._closed = False

    def recv(self, size: int) -> bytes:
        try:
            return os.read(self._out, size)
        except OSError:
            return b""

    def sendall(self, data: bytes) -> None:
        view = memoryview(data)
        while view:
            view = view[os.write(self._in, view) :]

    def close(self) -> None:
        """Ends the host's input, which ends the host, and its output with it."""
        with self._closing:
            if self._closed:
                return
            self._closed = True
        with contextlib.suppress(OSError):
            self._process.stdin.close()  # pyright: ignore[reportOptionalMemberAccess]
        # Reaped on a thread of its own, so that nothing waits on a host that will not end.
        threading.Thread(
            target=_reaped, args=(self._process,), name="hmz-host-reap", daemon=True
        ).start()


def _reaped(process: subprocess.Popen[bytes]) -> None:
    """Waits for a host to end, killing one that does not once its input has."""
    try:
        process.wait(_ENDING)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def _raised(error: RpcError) -> Exception:
    """The flow API's error a call was answered with."""
    import hmz.flows

    kind = (error.data or {}).get("error")
    found = getattr(hmz.flows, kind, None) if isinstance(kind, str) else None
    if isinstance(found, type) and issubclass(found, (EnvError, ResourceUnmet)):
        return found(error.message)
    if error.code == Code.CANCELLED:
        return EnvError(f"the env backend gave the call up: {error.message}")
    return EnvError(error.message)


class Host:
    """One backend's host process, as this process calls it.

    Attributes:
      backend: The backend it runs.
    """

    def __init__(self, backend: Backend) -> None:
        """Initializes a host that has not been started."""
        self.backend = backend
        self._lock = threading.Lock()
        self._peer: Peer | None = None
        self._pipe: _Child | None = None
        self._said: deque[str] = deque(maxlen=_KEPT)
        #: Who is told each line of progress, by the token of the call it is about.
        self._told: dict[str, Callable[[str], None]] = {}
        self._can: frozenset[str] | None = None
        #: Whether a host of this process's ended and another was started in its place.
        self.replaced = False

    # --- the process

    def _session(self) -> Peer:
        """The session with the host, starting the host where none is running.

        Raises:
          EnvUnavailable: If what it depends on cannot be installed, or it cannot be started.
        """
        with self._lock:
            peer = self._peer
            if peer is not None and not peer.closed:
                return peer
            if peer is not None:
                self.replaced = True
            backend = self.backend
            try:
                site = prepared(backend)
            except OSError as why:
                raise EnvUnavailable(
                    f"the env backend {backend.id} cannot be set up: {why}"
                ) from why
            argv = [sys.executable, "-m", "hmz.envbackends.host"]
            if site is not None:
                argv += ["--site", str(site)]
            argv.append(str(backend.root))
            try:
                process = subprocess.Popen(
                    argv,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    start_new_session=True,
                )
            except OSError as why:
                raise EnvUnavailable(
                    f"the env backend {backend.id} cannot be started: {why}"
                ) from why
            self._said.clear()
            threading.Thread(
                target=self._heard,
                args=(process,),
                name=f"hmz-host-{backend.id}-stderr",
                daemon=True,
            ).start()
            pipe = _Child(process)
            peer = Peer(pipe, self._serve, name=f"hmz-host-{backend.id}")
            self._peer, self._pipe = peer, pipe
            return peer

    def _heard(self, process: subprocess.Popen[bytes]) -> None:
        """Logs what the host writes on its error, keeping its last lines."""
        assert process.stderr is not None  # noqa: S101
        with process.stderr:
            for raw in process.stderr:
                line = raw.decode("utf-8", "replace").rstrip()
                self._said.append(line)
                _log.info("env backend %s: %s", self.backend.id, line)

    def _serve(self, call: Call) -> None:
        """Takes a notification from the host: a line of progress."""
        if call.method != "progress":
            return
        told = self._told.get(str(call.params.get("token")))
        if told is not None:
            told(str(call.params.get("line", "")))

    def _gone(self, why: BaseException | None = None) -> EnvUnavailable:
        """What an ask that found the host gone raises."""
        said = " ".join(line for line in self._said if line.strip())[-500:]
        tail = f": {said}" if said else (f": {why}" if why else "")
        return EnvUnavailable(f"the env backend {self.backend.id} ended{tail}")

    def _closed_late(self, answered: Future[Any]) -> None:
        """Closes a machine whose `open` answered after it was given up."""
        if answered.cancelled() or answered.exception() is not None:
            return
        said: Any = answered.result()
        if not isinstance(said, dict) or not cast("dict[str, Any]", said).get(
            "managed", True
        ):
            return
        peer = self._peer
        if peer is not None:
            with contextlib.suppress(Closed, RpcError):
                peer.request("close", {"sandbox": said, "token": uuid.uuid4().hex})

    def forgotten(self) -> None:
        """Lets go of this process's ends of the host's pipes, in a child forked from it.

        The child's host is its own, started when it asks; the parent's host must see its
        input end when the parent's does, which it would not while the child held it.
        """
        # No lock: see `_Child.forget`.
        pipe, self._pipe, self._peer = self._pipe, None, None
        if pipe is not None:
            pipe.forget()

    def stop(self) -> None:
        """Ends the host, if one is running; the next ask starts another."""
        with self._lock:
            peer, self._peer, self._pipe = self._peer, None, None
        if peer is not None:
            peer.close()

    # --- asking

    async def call(
        self,
        method: str,
        params: Mapping[str, Any] | None = None,
        *,
        progress: Callable[[str], None] | None = None,
    ) -> Any:
        """Calls one of the host's methods, and answers its result.

        Args:
          method: The method, one of `prot/envbackend/host.openrpc.json`'s.
          params: Its parameters, but the token, which is this call's own.
          progress: Told each line of progress the host sends about this call.

        Raises:
          EnvError: The flow API's error the backend raised, or `EnvUnavailable` for a host
            that could not be started or ended under the call.
          ResourceUnmet: Likewise.
        """
        peer = await asyncio.to_thread(self._session)
        token = uuid.uuid4().hex
        if progress is not None:
            self._told[token] = progress
        try:
            try:
                pending = peer.request(method, {**(params or {}), "token": token})
            except Closed as why:
                raise self._gone(why) from None
            except RpcError as why:
                raise _raised(why) from None
            try:
                # Shielded: the call's own future is settled by the session, never cancelled.
                return await asyncio.shield(asyncio.wrap_future(pending.future))
            except asyncio.CancelledError:
                with contextlib.suppress(Closed):
                    peer.notify("cancel", {"token": token})
                if method == "open":
                    pending.future.add_done_callback(self._closed_late)
                raise
            except RpcError as why:
                raise _raised(why) from None
            except Closed as why:
                raise self._gone(why) from None
        finally:
            self._told.pop(token, None)

    async def can(self) -> frozenset[str]:
        """What the backend does besides opening, closing and checking.

        Each of `sweep`, `discover`, `exec` and `address` that it does.
        """
        if self._can is None:
            said: dict[str, Any] = await self.call("describe") or {}
            listed: list[Any] = said.get("can") or []
            self._can = frozenset(str(one) for one in listed)
        return self._can

    async def schema(self) -> dict[str, Any]:
        """The JSON Schema of the backend's `Config`: the form a runtime is edited in."""
        return dict(await self.call("config-schema"))

    async def validate(self, config: Mapping[str, Any]) -> dict[str, Any]:
        """A runtime's settings as the backend's `Config` reads them, reaching nothing.

        Args:
          config: The runtime's settings, its name under `name`.

        Returns:
          Every field of the `Config`, as JSON holds it, defaults filled in.

        Raises:
          EnvUnavailable: If they are not what the `Config` takes, saying why in its words.
        """
        return dict(await self.call("config-validate", {"config": dict(config)}))

    async def open(
        self,
        config: Mapping[str, Any],
        req: OpenRequest,
    ) -> Sandbox:
        """Brings a machine up for a role, as :meth:`hmz.envbackends.EnvBackend.open` does.

        Args:
          config: The runtime's settings, its name under `name`.
          req: What the role asks; its `progress` is told each line the backend reports.
        """
        said = await self.call(
            "open",
            {"config": dict(config), "request": req.model_dump(mode="json")},
            progress=req.progress,
        )
        return Sandbox.model_validate(said)

    async def close(self, box: Sandbox) -> None:
        """Takes a machine `open` brought up down."""
        await self.call("close", {"sandbox": box.model_dump(mode="json")})

    async def check(self, config: Mapping[str, Any]) -> Check:
        """Says whether a runtime is usable."""
        return Check.model_validate(await self.call("check", {"config": dict(config)}))

    async def sweep(self, config: Mapping[str, Any]) -> None:
        """Takes down what runs that died left on a runtime, where the backend can."""
        await self.call("sweep", {"config": dict(config)})

    async def discover(self, source: str = "") -> list[dict[str, Any]]:
        """The runtimes the backend finds set up on this machine, each its settings.

        Args:
          source: Where it is to look, as it reads it, or "" for where it looks by default.
        """
        params = {"source": source} if source else {}
        return [dict(one) for one in await self.call("discover", params) or ()]

    async def address(self, address: str) -> dict[str, Any]:
        """The runtime a machine nobody saved is, its settings, as the backend reads it.

        Args:
          address: What `-e` wrote in brackets.

        Raises:
          EnvUnavailable: If the backend takes no such address.
        """
        return dict(await self.call("address", {"address": address}))


#: Every host this process started, by the process, the backend and where it is.
_HOSTS: dict[tuple[int, str, str], Host] = {}
_GUARD = threading.Lock()


def _forked() -> None:
    """In a child forked from a process with hosts: lets go of them all.

    Takes no lock, as `_Child.forget` says why: the child runs one thread, this one.
    """
    hosts = list(_HOSTS.values())
    _HOSTS.clear()
    for host in hosts:
        host.forgotten()


os.register_at_fork(after_in_child=_forked)


def hosted(backend: Backend) -> Host:
    """This process's host of a backend: the one it asks everything of that backend.

    Started the first time it is asked something, not here.
    """
    key = (os.getpid(), backend.id, str(backend.root))
    with _GUARD:
        host = _HOSTS.get(key)
        if host is None:
            host = _HOSTS[key] = Host(backend)
        return host
