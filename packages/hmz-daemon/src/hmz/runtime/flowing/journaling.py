"""What a resumable run writes down as it goes, and how a resumed one picks it back up.

A run whose flow is resumable keeps one journal: a file of JSON lines, appended to and never
rewritten while the run goes. Each line is one record::

    {"t": "journal", "v": 1}
    {"t": "call", "id": 7, "parent": 3, "digest": "…", "seq": 0, "ref": "humanize1:rlcr"}
    {"t": "set", "id": 7, "key": "round", "value": 2}
    {"t": "del", "id": 7, "key": "draft"}
    {"t": "session", "id": 7, "role": "builder", "harness": "claude", "model": "opus",
     "session": "…"}
    {"t": "tmp", "id": 7, "env": "workspace", "kind": "temp_clone", "name": "try-1",
     "chain": "local@/repo#temp_clone(try-1)"}
    {"t": "end", "id": 7, "ok": true}

A `call` is one flow call: its parent's id (0 for the flow at the top), the digest of what it
was called with, and `seq` -- how many calls under the same parent with the same digest came
before it. That pair is what a resumed run matches a call against: the flow at the top picks
up unconditionally, and a call under a flow that picked up picks up the earlier call with its
digest and the lowest `seq` nobody has claimed yet, so a loop calling the same subflow the
same way three times picks up the three of them in order, and a gather of identical calls
picks up one apiece.

A `session` is one session a call opened, written once its CLI has named it -- as it opens
for a harness that names a session up front, as its first turn goes for one that names it
then -- so that `session` is the id the CLI logs it under, beside the harness and the model
the role's agent was driving it with. A session never named, one whose CLI never started, is
not written down.

A state write is flushed as it is made: it is what the flow will read back, and a run killed
the moment after it must still have it. Everything else is batched -- written within a tenth
of a second, or with the next state write, whichever comes first -- which is what keeps a run
of ten thousand calls from being ten thousand writes. The file is synced when the run ends.

Resuming rewrites the journal once, compacted: every call, the state it ended with, its end,
its sessions and its temporary directories, and nothing of how the state got there.

A session written into a flow's state is kept as its conversation stood then: copied, by its
driver, into a directory of its own beside its CLI's sessions in `sessions/` beside the
journal, and written
down as an object of one key, :data:`SESSION`, saying which harness had it, what it called it,
where the copy is and which of the call's agents it was a session of. That is what a read
of it -- in this run, or one picking it up -- makes a new session carrying the copy on from.
"""

from __future__ import annotations

import contextlib
import copy
import hashlib
import itertools
import json
import logging
import os
from typing import TYPE_CHECKING, Any, Protocol

import pydantic_core

from hmz.flows import FlowCancelled, FlowRuntimeError, StateNotSerializable
from hmz.runtime.epic import LOST, VERSION, Past, replayable, synced

if TYPE_CHECKING:
    import asyncio
    from collections.abc import Iterator
    from pathlib import Path

__all__ = [
    "SESSION",
    "SESSIONS",
    "Conversations",
    "FlowStateImpl",
    "Journal",
    "Past",
    "digest",
]

log = logging.getLogger(__name__)

#: How long a record other than a state write may wait to be written, in seconds.
BATCH = 0.1

#: Where the run keeps its sessions, beside the journal: what a session a flow's state keeps
#: is copied beside, under its CLI's.
SESSIONS = "sessions"

#: The one key of what a session in a flow's state is written down as: a key no JSON a flow
#: writes down has, since no flow names a key with a NUL in it.
SESSION = "\x00session"

#: :data:`SESSION` as it reads in a value written down, which is how a write is told to hold
#: one without looking through the value.
_SAID = json.dumps(SESSION).encode()[1:-1]


class Conversations(Protocol):
    """What turns the sessions in one flow call's state into what it writes down, and back."""

    def kept(self, value: object) -> dict[str, Any]:
        """A session of the call's, as it is written down: its conversation kept as it stands.

        Raises:
          TypeError: If `value` is no session, which JSON has no shape for either.
          StateNotSerializable: If it is a session that cannot be kept.
        """
        ...

    def carried(self, said: dict[str, Any]) -> Any:
        """A new session carrying on what one written down as `said` kept."""
        ...


def digest(ref: str, task: str, roles: list[str], params: bytes) -> str:
    """What one flow call was called with, as a key a resumed run matches it by.

    Args:
      ref: The callee's canonical ref.
      task: The task.
      roles: One `role=spec` apiece, agents then environments, each sorted by role: an
        agent by its harness, account, model, effort, permission and skills; an environment
        by how it was derived from the one a command line named, never by a path a temporary
        copy happened to land at.
      params: The params, serialized.

    Returns:
      A hex digest.
    """
    said = "\0".join((ref, task, *roles)).encode(errors="surrogatepass")
    return hashlib.blake2b(said + b"\0" + params, digest_size=16).hexdigest()


def _read(path: Path) -> Past:
    """What a journal holds, replayed as whatever checked it before it was picked up did.

    Raises:
      ValueError: For a journal that is not one a run goes on from, which nothing picks up.
    """
    return replayable(path.read_bytes())


def _dumped(value: Any, conversations: Conversations | None = None) -> bytes:
    """A value as JSON, the way a state write is written, sessions kept by `conversations`.

    Raises:
      StateNotSerializable: For anything JSON has no shape for, and a session that cannot
        be kept.
    """
    try:
        return json.dumps(
            value,
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=True,
            default=None if conversations is None else conversations.kept,
        ).encode()
    except (TypeError, ValueError, RecursionError) as error:
        raise StateNotSerializable(
            f"{type(value).__name__} cannot be kept in a flow's state: {error}"
        ) from error


class Journal:
    """One run's journal, open for appending.

    Everything is called on the engine's loop.

    Attributes:
      path: Where it is.
      records: How many records have been appended, which a test counts.
      writes: How many times the file has been written to.
      lost: Why the run's progress is kept no more, or "": every record asked for since
        is refused (:meth:`stop`).
    """

    __slots__ = (
        "_buffer",
        "_fd",
        "_loop",
        "_timer",
        "lost",
        "path",
        "records",
        "writes",
    )

    def __init__(self, path: Path, loop: asyncio.AbstractEventLoop, fd: int) -> None:
        """Takes a journal opened by :meth:`opened`."""
        self.path = path
        self._loop = loop
        self._fd = fd
        self._buffer: list[bytes] = []
        self._timer: asyncio.TimerHandle | None = None
        self.records = 0
        self.writes = 0
        self.lost = ""

    @classmethod
    def opened(
        cls, path: Path, loop: asyncio.AbstractEventLoop, *, resume: bool
    ) -> tuple[Journal, Past | None]:
        """Opens a run's journal: afresh, or compacted to pick up the run it holds.

        Args:
          path: Where it is, or is to be.
          loop: The engine's loop, which batched records are written from.
          resume: Whether to pick up what is there rather than start over.

        Returns:
          The journal, and what the earlier run left in it, or None where it is not
          resumed.

        Raises:
          OSError: Where it is resumed and there is no journal to read.
          ValueError: Where it is resumed and the journal holds nothing to go on from, or
            is not one a run goes on from.
        """
        past = _read(path) if resume else None
        if past is not None and past.root is None:
            # Asked to go on from what is not there: refused, never started afresh.
            raise ValueError(f"{path} holds no call to go on from")
        from hmz import atomic

        path.parent.mkdir(parents=True, exist_ok=True)
        atomic.writes(
            path,
            itertools.chain((_header(),), _compacted(past) if past is not None else ()),
            # A new one is its user's alone, as the record beside it is.
            mode=None if path.exists() else 0o600,
        )
        # Named on disk too, before anything kept in it is said to be kept.
        synced(path.parent)
        fd = os.open(path, os.O_WRONLY | os.O_APPEND)
        return cls(path, loop, fd), past

    # ------------------------------------------------------------------- the records

    def call(self, jid: int, parent: int, said: str, seq: int, ref: bytes) -> None:
        """Writes down a call, batched: nothing, once stopped. `ref` is already JSON.

        Never in the way of the call: what it keeps is refused as it is written.
        """
        if self.lost:
            return
        self._batched(
            b'{"t":"call","id":%d,"parent":%d,"digest":"%s","seq":%d,"ref":%s}\n'
            % (jid, parent, said.encode(), seq, ref)
        )

    def end(self, jid: int, *, ok: bool) -> None:
        """Writes down that a call ended, batched: nothing, once the journal is stopped.

        Never in the way of what ended the call being raised.
        """
        if self.lost:
            return
        self._batched(
            b'{"t":"end","id":%d,"ok":%s}\n' % (jid, b"true" if ok else b"false")
        )

    def set(self, jid: int, key: str, value: bytes) -> None:
        """Writes down a state write, now. `value` is already JSON.

        Raises:
          FlowRuntimeError: Where it was not written down, nor will anything be.
        """
        self._kept(
            b'{"t":"set","id":%d,"key":%s,"value":%s}\n'
            % (jid, pydantic_core.to_json(key), value)
        )
        self._flushed()

    def delete(self, jid: int, key: str) -> None:
        """Writes down a state key forgotten, now.

        Raises:
          FlowRuntimeError: Where it was not written down, nor will anything be.
        """
        self._kept(
            b'{"t":"del","id":%d,"key":%s}\n' % (jid, pydantic_core.to_json(key))
        )
        self._flushed()

    def stop(self, why: str) -> None:
        """Keeps no more of the run's progress: every state write from now on is refused.

        What a run whose spending could not be written down goes on with: none of what it
        did since can be what a run picking it up goes on from. Calls, their ends and what
        they opened are written down no more, and are never in the way.

        Args:
          why: Why, which each refusal says.
        """
        self.lost = self.lost or why

    def note(self, record: dict[str, Any]) -> None:
        """Writes down a session or a temporary directory, batched: nothing, once stopped."""
        if self.lost:
            return
        self._batched(pydantic_core.to_json(record) + b"\n")

    def _batched(self, line: bytes) -> None:
        self._kept(line)
        if self._timer is None:
            self._timer = self._loop.call_later(BATCH, self.flush)

    def _kept(self, line: bytes) -> None:
        """Takes one record to write -- once the journal is closed, none.

        Raises:
          FlowCancelled: If it is closed: the run is over, and a record taken now would be
            lost without anybody hearing of it.
        """
        if self._fd < 0:
            raise FlowCancelled(
                f"the run has ended, and its journal {self.path} with it"
            )
        if self.lost:
            raise FlowRuntimeError(self.lost)
        self._buffer.append(line)
        self.records += 1

    def _flushed(self) -> None:
        """Writes whatever is waiting, now and on disk, and says where it could not be.

        What a state write is, which lasts a crash of the machine before it returns.

        Raises:
          FlowRuntimeError: Where it was not.
        """
        self.flush()
        if not self.lost:
            try:
                os.fsync(self._fd)
            except OSError as why:
                self._loses(f"its journal could not be synced ({why.strerror or why})")
        if self.lost:
            raise FlowRuntimeError(self.lost)

    def flush(self) -> None:
        """Writes whatever is waiting, in the order it was written down."""
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        if not self._buffer:
            return
        data = memoryview(b"".join(self._buffer))
        self._buffer.clear()
        try:
            while data:
                data = data[os.write(self._fd, data) :]
                self.writes += 1
        except OSError as why:
            log.exception("the journal at %s could not be written", self.path)
            self._loses(f"its journal could not be written ({why.strerror or why})")

    def _loses(self, why: str) -> None:
        """Gives up keeping the run's progress, which nothing then picks the run up from.

        The journal is put aside (:data:`hmz.runtime.epic.replay.LOST`): what made it to disk
        is not all the run kept, and a run going on from it would go on from less than the
        flow was told it kept. One that cannot be put aside is emptied, which reads as no
        progress at all; one that can be neither is left as it is, every write after it
        refused -- and may hold the one that failed, as the flow API says.
        """
        self.stop(f"the run's progress is kept no more: {why}")
        try:
            self.path.rename(self.path.with_name(LOST))
            synced(self.path.parent)
        except OSError:
            # Not put aside: emptied, which reads as no progress at all, rather than as
            # the progress it got to.
            with contextlib.suppress(OSError):
                os.ftruncate(self._fd, 0)
                os.fsync(self._fd)

    def close(self) -> None:
        """Writes what is waiting, syncs the file, and closes it. Idempotent.

        Every record asked for afterwards is refused, raising rather than being lost.
        """
        self.flush()
        if self._fd < 0:
            return
        try:
            os.fsync(self._fd)
        except OSError as why:
            # Before it is closed: what empties it, where it cannot be put aside, writes it.
            self._loses(f"its journal could not be synced ({why.strerror or why})")
        finally:
            fd, self._fd = self._fd, -1
            os.close(fd)


def _header() -> bytes:
    return b'{"t":"journal","v":%d}\n' % VERSION


def _compacted(past: Past) -> Iterator[bytes]:
    """An earlier run's journal, as the fewest records that say the same."""
    # In the order they were written, a call's parent before it, which replay holds them to.
    for kept in past.calls.values():
        yield (
            b'{"t":"call","id":%d,"parent":%d,"digest":%s,"seq":%d,"ref":%s}\n'
            % (
                kept.id,
                kept.parent,
                pydantic_core.to_json(kept.digest),
                kept.seq,
                pydantic_core.to_json(kept.ref),
            )
        )
        for key, value in kept.state.items():
            yield (
                b'{"t":"set","id":%d,"key":%s,"value":%s}\n'
                % (kept.id, pydantic_core.to_json(key), _dumped(value))
            )
        for record in kept.extra:
            yield pydantic_core.to_json(record) + b"\n"
        if kept.ended is not None:
            yield b'{"t":"end","id":%d,"ok":%s}\n' % (
                kept.id,
                b"true" if kept.ended else b"false",
            )


class FlowStateImpl:
    """A resumable flow's `FlowState`: a mapping of JSON values, each write kept as made.

    A value is kept as JSON would give it back -- a tuple as a list, a key of a dict as a
    string -- so a flow reads the same thing from a fresh run as from a resumed one; and
    what is kept is a copy, as is what is read, so changing the value written or read
    afterwards changes nothing kept.
    Without a journal -- a resumable flow in a run that is not -- it is kept in memory only.

    A session in a value is kept the same way, by `conversations`: its conversation as it
    stood when written, which every read -- in this run, or one picking it up -- answers
    with a new session carrying on from there.
    """

    __slots__ = ("_carrying", "_conversations", "_held", "_jid", "_journal")

    def __init__(
        self,
        held: dict[str, Any],
        journal: Journal | None,
        jid: int,
        conversations: Conversations | None = None,
    ) -> None:
        """Holds a flow's state, written down against its call in a journal, if any."""
        self._held = held
        self._journal = journal
        self._jid = jid
        self._conversations = conversations
        #: The keys whose values hold a session, which are the only ones a read looks
        #: through.
        self._carrying = {key for key, value in held.items() if _holds(value)}

    def __getitem__(self, key: str) -> Any:
        value = self._held[key]
        conversations = self._conversations
        if key not in self._carrying or conversations is None:
            return copy.deepcopy(value)
        return _carried(value, conversations)

    def __setitem__(self, key: str, value: Any) -> None:
        if not isinstance(key, str):  # pyright: ignore[reportUnnecessaryIsInstance]
            raise StateNotSerializable(f"a state key is a string, not {key!r}")
        said = _dumped(value, self._conversations)
        # Written down before it is held: a write the journal refuses changes nothing.
        if self._journal is not None:
            self._journal.set(self._jid, key, said)
        self._held[key] = json.loads(said)
        if _SAID in said:
            self._carrying.add(key)
        else:
            self._carrying.discard(key)

    def __delitem__(self, key: str) -> None:
        if key not in self._held:
            raise KeyError(key)
        if self._journal is not None:
            self._journal.delete(self._jid, key)
        del self._held[key]
        self._carrying.discard(key)

    def __contains__(self, key: object) -> bool:
        return key in self._held

    def __iter__(self) -> Iterator[str]:
        return iter(self._held)

    def __len__(self) -> int:
        return len(self._held)

    def get(self, key: str, default: Any = None) -> Any:
        """The value kept under `key`, or `default`."""
        return self[key] if key in self._held else default

    def __repr__(self) -> str:
        return f"FlowState({self._held!r})"


def _holds(value: Any) -> bool:
    """Whether a value read back from JSON holds a session written down."""
    if isinstance(value, dict):
        said: dict[str, Any] = value  # pyright: ignore[reportUnknownVariableType]
        return (len(said) == 1 and SESSION in said) or any(map(_holds, said.values()))
    if isinstance(value, list):
        return any(map(_holds, value))  # pyright: ignore[reportUnknownArgumentType]
    return False


def _carried(value: Any, conversations: Conversations) -> Any:
    """A value read back from JSON, every session written down in it a new one."""
    if isinstance(value, dict):
        said: dict[str, Any] = value  # pyright: ignore[reportUnknownVariableType]
        if len(said) == 1 and SESSION in said:
            return conversations.carried(said[SESSION])
        return {key: _carried(one, conversations) for key, one in said.items()}
    if isinstance(value, list):
        return [_carried(one, conversations) for one in value]  # pyright: ignore[reportUnknownVariableType]
    return value
