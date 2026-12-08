"""The epics of a workspace, and their backups, as this machine's daemon holds them.

An epic is the daemon's: it wrote it down, it keeps it, and it is the one asked about it --
by its name, which is what the daemon knows it by, never by a directory this process would
have to read. Every question is one session with the daemon, started where none runs, over
the typed calls of :mod:`hmz.sdk.families` (`runs.*`, `backups.*`, `files.*`); whatever crosses
to this machine as a file -- an archive, a trace -- is read through a file handle and written
only where the caller said.

What is read back is a record of its own (:class:`Ran`, :class:`Session`, :class:`Called`,
:class:`Drove`), built out of what `runs.get` answers.
"""

from __future__ import annotations

import contextlib
import json
import os
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple

from hmz.model import Refused

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Iterable

    from hmz.sdk.client import Client
    from hmz.sdk.families.backups import Stored, Target

__all__ = ["Backups", "Called", "Drove", "Epics", "Ran", "Session", "Timeline"]

#: How many epics one page of `runs.list` is asked for: as many as it holds.
_PAGE = 200

#: The code a name no epic has is refused with.
_MISSING = 404

#: The code `runs.backup` refuses with where there is no target at all.
_NO_TARGET = 409

#: The code a backup target that cannot be reached is refused with.
_UNREACHED = 502

#: How often an epic is read again while its backups are waited for.
_LOOKING = 0.5

#: The endings an epic that has not ended is listed by.
_UNENDED = ("running", "unfinished")


class Session(NamedTuple):
    """One session an epic opened, as the epic wrote it down.

    Attributes:
      agent: Whose it was, by the name the flow calls that agent.
      backend: The coding agent CLI that took its turns.
      provider: The account those turns ran as, `local` for the machine's own.
      ident: The id the backend gave it.
      name: What the epic calls it.
      at: When it was opened.
      flow: The flow it was opened inside, as that flow was asked for.
      parent: The id of the conversation it was forked from, or "".
      record: The record of the epic it was written into: which call of its flow opened it.
      where: Where it is kept, as the epic says it.
      harness: Where its harness ran: `local`, `env`, `<backend>[@<provider>]`, or "" for
        the daemon's machine.
    """

    agent: str
    backend: str
    provider: str
    ident: str
    name: str
    at: str = ""
    flow: str = ""
    parent: str = ""
    record: str = ""
    where: str = ""
    harness: str = ""


class Drove(NamedTuple):
    """One agent an epic was given.

    Attributes:
      agent: The role the flow calls it by.
      backend: The CLI it drives.
      model: What that CLI was asked to run.
      effort: How hard it was asked to think, "" for the CLI's own default.
      provider: The account it ran as, or "" for the machine's own.
      name: What the agent is called; "" in old epics.
    """

    agent: str
    backend: str
    model: str
    effort: str
    provider: str = ""
    name: str = ""

    @property
    def spec(self) -> str:
        """What it runs, spelled the way `-a` spells one after the role."""
        cli = f"{self.backend}@{self.provider}" if self.provider else self.backend
        return f"{cli}/{self.model}:{self.effort or 'auto'}"


class Called(NamedTuple):
    """One flow an epic called, with what that call called in turn.

    Attributes:
      flow: The flow, as it was asked for.
      task: What it was called with.
      record: The record of the epic it was written to.
      began: When it was called.
      ended: When it returned, or "" for a call that never did.
      how: How the call ended, or "".
      calls: What it called in turn.
    """

    flow: str
    task: str
    record: str
    began: str = ""
    ended: str = ""
    how: str = ""
    calls: tuple[Called, ...] = ()


class Ran(NamedTuple):
    """One epic as the daemon read it back.

    Attributes:
      at: Its directory on the daemon's machine.
      flow: The flow, as it was named.
      task: Its whole task.
      workspace: The workspace it ran in.
      began: When it began.
      ended: When it ended, "" while it is going or where it was abandoned.
      how: How it ended -- `done`, `failed`, `stopped` -- "" where it has not.
      agents: The agents it was given.
      sessions: Every session it opened, oldest first.
      called: Every flow it called, as a tree.
      resumable: Whether it was run as one that can be picked up.
      ref: The flow's canonical ref.
      envs: Each environment it was given, as `-e` spells one.
      params: The flow's params.
      budget: What it was allowed to spend, or None.
      picked_up: The epic it picked up, or "".
      profile_flow: Whether it sampled the flow's own Python.
      profile_environment: Whether it profiled the programs its agents started.
      spent: What it spent -- `cost`, `output_tokens`, `seconds` -- or None for nothing said.
      backup: The backup targets it was started with.
      backed: How its last backup to each target went: `at`, `ok`, `error`, `why`.
    """

    at: Path
    flow: str
    task: str
    workspace: str
    began: str
    ended: str
    how: str
    agents: tuple[Drove, ...]
    sessions: tuple[Session, ...]
    called: tuple[Called, ...]
    resumable: bool
    ref: str
    envs: tuple[str, ...]
    params: dict[str, Any]
    budget: dict[str, Any] | None
    picked_up: str
    profile_flow: bool
    profile_environment: bool
    spent: dict[str, Any] | None
    backup: tuple[str, ...]
    backed: dict[str, dict[str, Any]]

    @property
    def name(self) -> str:
        """The epic's name, which everything here asks for it by."""
        return self.at.name


class Timeline:
    """One epic laid out as an Exomyth timeline, as the daemon's `runs.timeline` answers it."""

    def __init__(
        self, opens: Callable[[], Client], epic: str, document: dict[str, Any]
    ) -> None:
        """Holds the document. Made by :meth:`Epics.timeline`.

        Args:
          opens: What opens a session with the daemon a span is asked of.
          epic: The epic's name.
          document: The timeline, as the daemon answered it.
        """
        self._opens = opens
        self._epic = epic
        self.document = document
        """The document a viewer draws: its tracks, slices and strings, without payloads."""

    def span(self, ident: int | str) -> dict[str, Any]:
        """One span of this timeline, whole, with everything it carried.

        Raises:
          Refused: 404 for a span there is not; 409 where the epic, still going, has been
            laid out again since.
        """
        with self._opens() as client:
            return client.runs.span(
                self._epic, ident, layout=str(self.document["layout"])
            )


def _session(said: dict[str, Any]) -> Session:
    return Session(
        agent=str(said.get("agent") or ""),
        backend=str(said.get("backend") or ""),
        provider=str(said.get("provider") or ""),
        ident=str(said.get("ident") or ""),
        name=str(said.get("name") or ""),
        at=str(said.get("at") or ""),
        flow=str(said.get("flow") or ""),
        parent=str(said.get("parent") or ""),
        record=str(said.get("record") or ""),
        where=str(said.get("where") or ""),
        harness=str(said.get("harness") or ""),
    )


def _called(said: dict[str, Any]) -> Called:
    return Called(
        flow=str(said.get("flow") or ""),
        task=str(said.get("task") or ""),
        record=str(said.get("record") or ""),
        began=str(said.get("began") or ""),
        ended=str(said.get("ended") or ""),
        how=str(said.get("how") or ""),
        calls=tuple(_called(one) for one in said.get("calls") or ()),
    )


def _ran(said: dict[str, Any]) -> Ran:
    """An epic as `runs.get` answered it, as a record."""
    how = str(said.get("how") or "")
    return Ran(
        at=Path(str(said["at"])),
        flow=str(said.get("flow") or ""),
        task=str(said.get("task") or ""),
        workspace=str(said.get("workspace") or ""),
        began=str(said.get("began") or ""),
        ended=str(said.get("ended") or ""),
        # The list's `running` and `unfinished` are of one that has not ended.
        how="" if how in _UNENDED else how,
        agents=tuple(
            Drove(
                agent=str(one.get("role") or ""),
                backend=str(one.get("backend") or ""),
                model=str(one.get("model") or ""),
                effort=str(one.get("effort") or ""),
                provider=str(one.get("provider") or ""),
                name=str(one.get("name") or ""),
            )
            for one in said.get("agents") or ()
        ),
        sessions=tuple(_session(one) for one in said.get("sessions") or ()),
        called=tuple(_called(one) for one in said.get("calls") or ()),
        resumable=bool(said.get("resumable")),
        ref=str(said.get("ref") or ""),
        envs=tuple(str(one) for one in said.get("envs") or ()),
        params=dict(said.get("params") or {}),
        budget=dict(said["budget"]) if said.get("budget") is not None else None,
        picked_up=str(said.get("picked_up") or ""),
        profile_flow=bool(said.get("profile_flow")),
        profile_environment=bool(said.get("profile_environment")),
        spent=_spent(said.get("spent")),
        backup=tuple(str(one) for one in said.get("backup") or ()),
        backed=_backed(said.get("backed")),
    )


def _backed(said: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """How an epic's last backup to each target went, as `backed` says it."""
    held: dict[str, Any] = said or {}
    return {str(target): dict(went) for target, went in held.items()}


def _spent(said: dict[str, Any] | None) -> dict[str, Any] | None:
    """What an epic spent, as figures: the row's words for them are the daemon's own."""
    if said is None:
        return None
    return {
        key: value
        for key, value in said.items()
        if key in ("cost", "output_tokens", "seconds")
    }


class Epics:
    """The epics of one workspace, by name, as this machine's daemon holds them.

    Every method but :meth:`read` raises :class:`hmz.model.Refused` with code 404 for a name
    no epic has, and every one raises `OSError` where the daemon cannot be reached or started.
    """

    def __init__(self, workspace: str | os.PathLike[str] | None = None) -> None:
        """Holds the workspace whose epics these are, and nothing else.

        Args:
          workspace: The project directory, or None for wherever this is asked from, as it
            is when each question is asked.
        """
        self._workspace = workspace

    def _client(self) -> Client:
        """A session of its own with this machine's daemon, started where none runs."""
        from hmz.sdk.client import Client

        return Client.local(kind="sdk")

    def _rows(self, client: Client, workspace: str | None) -> list[dict[str, Any]]:
        """Every epic row `runs.list` answers, newest first, asked a page at a time.

        Each name once: an epic begun between two pages moves every later one down a place.
        """
        rows: dict[str, dict[str, Any]] = {}
        offset = 0
        while True:
            page = client.runs.list(workspace=workspace, offset=offset, limit=_PAGE)
            for row in page.runs:
                rows.setdefault(str(row["name"]), row)
            offset += len(page.runs)
            if not page.runs or offset >= page.total:
                return list(rows.values())

    def _names(self, workspace: str | None) -> list[str]:
        """The name of every epic `runs.list` answers, oldest first."""
        with self._client() as client:
            return [str(row["name"]) for row in reversed(self._rows(client, workspace))]

    def _here(self) -> str:
        from hmz import where

        return where.workspace(self._workspace)

    def _get(self, epic: str) -> dict[str, Any]:
        with self._client() as client:
            return client.runs.get(epic)

    def all(self) -> list[str]:
        """The name of every epic of this workspace, oldest first."""
        return self._names(self._here())

    def every(self) -> list[str]:
        """The name of every epic the daemon holds, of every workspace, oldest first."""
        return self._names(None)

    def read(self, epic: str) -> Ran | None:
        """What one epic was, or None for a name no epic has."""
        try:
            return _ran(self._get(epic))
        except Refused as why:
            if why.code == _MISSING:
                return None
            raise

    def tree(self, epic: str) -> tuple[Called, ...]:
        """Every flow one epic called, as the tree of calls it was."""
        return tuple(_called(one) for one in self._get(epic).get("calls") or ())

    def sessions(self, epic: str) -> list[Session]:
        """Every session one epic opened, oldest first, across each of its records."""
        return [_session(one) for one in self._get(epic).get("sessions") or ()]

    def opened(self, epic: str) -> dict[str, list[str]]:
        """The ids of the sessions each agent of one epic opened, by the agent's name."""
        held: dict[str, list[str]] = {}
        for one in self.sessions(epic):
            held.setdefault(one.agent, []).append(one.ident)
        return held

    def resumed(self, flow: str) -> str | None:
        """The newest epic of a flow here that can be picked up, which `resume=True` picks up.

        Args:
          flow: The flow, by its canonical ref or as it was named when it was run.
        """
        with self._client() as client:
            for row in self._rows(client, self._here()):
                if not row.get("resumable"):
                    continue
                said = client.runs.get(str(row["name"]))
                if flow in (said.get("ref"), said.get("flow")) and said.get("picks_up"):
                    return str(row["name"])
        return None

    def picks_up(self, epic: str) -> bool:
        """Whether an epic can be picked up: it kept a journal, is not going, and is not foreign."""
        return bool(self._get(epic).get("picks_up"))

    def foreign(self, epic: str) -> str:
        """Why an epic imported from another machine cannot be picked up here, or ""."""
        return str(self._get(epic).get("foreign") or "")

    def going(self, epic: str) -> bool:
        """Whether one epic is still going, in whatever process holds it."""
        return self.ending(epic) == "running"

    def ending(self, epic: str) -> str:
        """How one epic went: `done`, `failed`, `stopped`, `running` or `unfinished`."""
        return str(self._get(epic)["how"])

    def state(self, epic: str) -> dict[str, Any]:
        """What the epic's own flow kept as `ctx.state`, as the epic left it."""
        return dict(self._get(epic).get("state") or {})

    def traced(
        self,
        epic: str,
        *,
        output: str | os.PathLike[str] | None = None,
        start: str | None = None,
        end: str | None = None,
    ) -> tuple[Path, dict[str, Any]]:
        """Has the daemon gather one epic's sessions, and its profiles, into a Chrome trace.

        Args:
          epic: The epic.
          output: The file to write it to, its directories made, which alone it is
            written to; or None to have the daemon write it into the epic's own `traces/`,
            named after the moment it was gathered so that gathering twice keeps both.
          start: The earliest session time to include, in any wording dateparser reads.
          end: The latest.

        Returns:
          Where it was written -- on the daemon's machine, for None -- and the trace.

        Raises:
          Refused: 400 for a time that cannot be read.
          OSError: If `output` cannot be written.
        """
        with self._client() as client:
            got = client.runs.traced(epic, start=start, end=end, keep=output is None)
            if output is None:
                return Path(got.at), json.loads(_read(client, got.handle))
            to = Path(output)
            try:
                to.parent.mkdir(parents=True, exist_ok=True)
            except BaseException:
                _ends(client, got.handle)
                raise
            client.files.download(got.handle, to)
        return to, json.loads(to.read_bytes())

    def transcripts(self, epic: str) -> list[dict[str, Any]]:
        """What each session of one epic said and did, read out of its logs; writes nothing.

        Returns:
          Each session that did anything, in the order it first did: its `key`
          (`<cli>:<id>`), its `agent`, and its `actions`, each with `category`, `name`, `at`,
          `start`, `seconds` and `args`.
        """
        with self._client() as client:
            return client.runs.trace(epic)

    def timeline(self, epic: str) -> Timeline:
        """One epic laid out as an Exomyth timeline; writes nothing."""
        with self._client() as client:
            return Timeline(self._client, epic, client.runs.timeline(epic))

    def bundled(
        self, epic: str, *, output: str | os.PathLike[str]
    ) -> tuple[Path, dict[str, Any]]:
        """Writes one whole epic, credentials struck out, as one `.hmzepic` of this machine.

        Args:
          epic: The epic.
          output: The file to write, or a directory to write `<name>.hmzepic` into -- one
            there is, or a path ending in a separator. Its directories are made; a file
            already there is replaced.

        Returns:
          Where it was written, and its manifest as it was written into it.

        Raises:
          OSError: If the file cannot be written.
        """
        with self._client() as client:
            packed = client.runs.bundle(epic)
            said = os.fspath(output)
            to = Path(said)
            if to.is_dir() or said.endswith(("/", os.sep)):
                to /= packed.filename
            try:
                to.parent.mkdir(parents=True, exist_ok=True)
            except BaseException:
                _ends(client, packed.handle)
                raise
            client.files.download(packed.handle, to)
        return to, packed.manifest

    def imported(self, archive: str | os.PathLike[str]) -> str:
        """Sends one `.hmzepic` to the daemon, which reads it in as an epic of where it ran.

        Returns:
          The epic's name.

        Raises:
          Refused: 400 for a file that is not an archive or holds anything outside its one
            epic; 409 for an epic already there.
          OSError: If the file cannot be read.
        """
        with self._client() as client:
            return client.runs.import_(archive).name


def _read(client: Client, handle: str) -> bytes:
    """The whole file of a read handle, which is ended once read."""
    held = bytearray()
    try:
        while True:
            chunk = client.files.read(handle, len(held))
            held += chunk.data
            if chunk.eof:
                return bytes(held)
            if not chunk.data:
                raise OSError("the daemon sent nothing more of the trace")
    finally:
        _ends(client, handle)


def _ends(client: Client, handle: str) -> None:
    """Ends a read handle that may have ended already."""
    with contextlib.suppress(OSError, ValueError, TimeoutError):
        client.files.close(handle)


class Backups:
    """The backup targets of this machine's daemon, and the backups of its epics to them.

    Every method raises `OSError` where the daemon cannot be reached or started.
    """

    def __init__(self) -> None:
        """Holds nothing yet: what is backed up by hand here is remembered, to be waited on."""
        self._lock = threading.Lock()
        # Each backup queued here and not yet seen done: the epic, the targets, and how its
        # last backup to each had gone before.
        self._queued: list[tuple[str, tuple[str, ...], dict[str, Any]]] = []

    def _client(self) -> Client:
        from hmz.sdk.client import Client

        return Client.local(kind="sdk")

    def targets(self) -> tuple[Target, ...]:
        """Every backup target of the settings, in the order written."""
        with self._client() as client:
            return tuple(client.backups.targets())

    def defaults(self) -> tuple[str, ...]:
        """The targets a new epic is backed up to unless it is told otherwise, by name."""
        with self._client() as client:
            said = client.call("settings.get", {})["backup"]
        return tuple(str(one) for one in said["defaults"])

    def push(self, epic: str, names: Iterable[str] | None = None) -> tuple[str, ...]:
        """Has the daemon back one epic up, and returns once it is queued.

        Args:
          epic: The epic.
          names: The targets, by name, or None for those the epic was started with -- or,
            where it was started with none, the defaults.

        Returns:
          The targets it was queued for: nothing where there are none to name.

        Raises:
          Refused: 400 for a name no target has; 404 for a name no epic has.
        """
        with self._client() as client:
            before = dict(client.runs.get(epic)["backed"])
            try:
                went = client.runs.backup(
                    epic, to=None if names is None else list(names), wait=0
                )
            except Refused as why:
                if why.code == _NO_TARGET:
                    return ()
                raise
        queued = tuple(went)
        with self._lock:
            self._queued.append((epic, queued, before))
        return queued

    def state(self, epic: str) -> dict[str, dict[str, Any]]:
        """How the last backup of one epic to each target went: `at`, `ok`, `error`, `why`.

        Raises:
          Refused: 404 for a name no epic has.
        """
        with self._client() as client:
            backed: dict[str, Any] = client.runs.get(epic)["backed"]
        return {str(target): dict(went) for target, went in backed.items()}

    def wait(self, seconds: float | None = None) -> bool:
        """Waits for every backup :meth:`push` queued here to be done, for so long at most.

        Args:
          seconds: How long, or None for as long as they take.

        Returns:
          Whether none is left.
        """
        until = None if seconds is None else time.monotonic() + seconds
        while True:
            with self._lock:
                queued = list(self._queued)
            done = [one for one in queued if self._done(*one)]
            with self._lock:
                # Pushed meanwhile is waited for too: only what was seen done goes.
                self._queued = [
                    one for one in self._queued if all(one is not it for it in done)
                ]
                if not self._queued:
                    return True
            if until is not None and time.monotonic() >= until:
                return False
            time.sleep(_LOOKING)

    def _done(self, epic: str, queued: tuple[str, ...], before: dict[str, Any]) -> bool:
        """Whether a backup queued here is done: the epic says of each target what it did not.

        Whatever it says was the reason: one a policy queued meanwhile is made as the same
        backup, under that policy's reason. An epic no longer there is waited on no longer.
        """
        try:
            backed = self.state(epic)
        except Refused as why:
            if why.code == _MISSING:
                return True
            raise
        return all(
            (went := backed.get(one)) and went != before.get(one) for one in queued
        )

    def listed(self, name: str) -> list[Stored]:
        """Every epic and chat one target holds, of every machine, fetched afresh, oldest first.

        Raises:
          Refused: 400 for a name no target has.
          OSError: What git said, where the target could not be reached.
        """
        with self._client() as client, _unreached():
            return list(reversed(client.backups.epics(name)))

    def pulled(self, name: str, key: str) -> str:
        """Downloads one epic (or chat) a target holds onto the daemon's machine, as an import does.

        Args:
          name: The target, by name.
          key: Where it is in the target, as :meth:`listed` gave it.

        Returns:
          Its name there.

        Raises:
          Refused: 400 for a name no target has, a key naming nothing, and one already
            there.
          OSError: What git said, where the target could not be reached.
        """
        with self._client() as client, _unreached():
            return client.backups.pull(name, key)


@contextlib.contextmanager
def _unreached() -> Generator[None]:
    """Says a target the daemon could not reach as the `OSError` it was there."""
    try:
        yield
    except Refused as why:
        if why.code == _UNREACHED:
            raise OSError(str(why)) from why
        raise
