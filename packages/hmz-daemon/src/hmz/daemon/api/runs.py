"""Every epic on this machine as it wrote itself down: `runs.*`.

What a client reads of an epic that is over, or of the one going, as far as the epic says it:
which flow, on what, with which agents, how it ended and what it spent, the tree of flows it
called and the sessions it opened -- and, read back out of the logs those sessions kept, what
each of them said and did -- of every workspace, since the daemon holds every workspace's
epics. An epic is also carried away whole as an archive (`runs.bundle`, read through
`files.read`) and read back in from one (`runs.import`), and what its sessions did is
gathered into a Chrome trace a client reads the same way (`runs.traced`). A chat is no epic,
and is read by `chat.*` (:mod:`hmz.daemon.api.chats`); one an earlier hmz recorded as an epic
is moved among the chats as the daemon starts, and is no epic here before it is.

The epics read and laid out are kept in one :class:`Runs` until they change on disk, which is
also what remembers the timeline a span's id is an id in.
"""

from __future__ import annotations

import contextlib
import datetime
import functools
import os
import re
import shutil
import subprocess
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from hmz.daemon import reach
from hmz.daemon._internal import where
from hmz.daemon._internal.rpc import Code, RpcError
from hmz.daemon.api import files, workspaces

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Mapping, Sequence

    from hmz.daemon._internal.model.epics import Called, Ran
    from hmz.daemon._internal.rpc import Call, Handler

__all__ = [
    "BUNDLE",
    "CHATS",
    "METHODS",
    "PAGE",
    "RUNS",
    "Runs",
    "attempt",
    "backup",
    "calls",
    "detail",
    "held_by",
    "labelled",
    "listed",
    "local",
    "one",
    "reason",
    "refused",
    "resolved",
    "row",
    "running",
    "usage",
    "within",
]

#: What an epic's archive is sent as.
BUNDLE = "application/vnd.hmz.epic+gzip"

#: A Windows path: a drive's, or a share's such as `\\wsl$\...`.
_WINDOWS = re.compile(r"[A-Za-z]:[\\/]|\\\\")

#: The most rows one page of the list holds.
PAGE = 200

#: The fewest and the most days `runs.usage` sums.
_DAYS = (1, 365)

#: How many runs' traces are kept read, for a client that reads one again.
_TRACES = 4

#: How far apart a run's start may be from the start of the epic it wrote, in seconds, for the
#: two to be one run: the run says when it started, and the epic is opened as it does.
_SAME = 120.0

#: How long a task is said in the list before it is cut: the first line, and as much of it.
_TOLD = 240

#: The longest file name, in bytes, an archive handed in may have.
_NAME = 255


class Runs:
    """The runs of every workspace, read off the disk and kept until they change there.

    Args:
      hmz: Humanize for a workspace, by its path -- there still or not -- or "" for the one
        an epic that says no workspace, or an archive read back in, is read by.
      every: What lists them, oldest first, or None for every epic's directory: the chats',
        for the chats `chat.*` reads.
      what: What one of them is called where there is none of a name: `epic` or `chat`.
    """

    def __init__(
        self,
        hmz: Callable[[str], Any],
        every: Callable[[], list[Path]] | None = None,
        what: str = "epic",
    ) -> None:
        self._hmz = hmz
        self._every = every
        self._what = what
        self._lock = threading.Lock()
        self._read: dict[Path, tuple[tuple[int, ...], Ran | None]] = {}
        self._traced: dict[Path, tuple[tuple[int, ...], list[dict[str, Any]]]] = {}
        # Each an Exomyth timeline as `runtime/tracing` lays one out, which this does not import.
        self._timelines: dict[Path, tuple[tuple[int, ...], Any]] = {}

    def all(self, workspace: str = "") -> list[Ran]:
        """Every run that reads as one, newest first: of every workspace, or of one.

        Args:
          workspace: Only the runs of this workspace, by its path, or "" for every one's.
        """
        wanted = resolved(workspace) if workspace else ""
        held = [
            one
            for at in reversed(self._listed())
            if (one := self._read_or_none(at))
            and (not wanted or resolved(one.workspace) == wanted)
        ]
        if not wanted:
            with self._lock:
                # What the disk no longer has is not kept either.
                for gone in set(self._read) - {one.at for one in held}:
                    del self._read[gone]
        return held

    def _listed(self) -> list[Path]:
        from hmz.runtime.epic import every

        return (self._every or every)()

    def inventory(self, workspace: str = "") -> tuple[list[Ran], list[str]]:
        """Every epic's run that reads as one, newest first, and every epic that does not.

        One listing of the epics, each read once and found readable, unreadable or no epic:
        so that nothing read between two listings reads as neither. Of one workspace -- its
        runs as their records say it, and those kept where its epics are kept whose record
        cannot be read now, whose workspace cannot be read off them, and may be this one --
        or of every one, as far as each workspace's epics can be listed. What :meth:`all`
        leaves out unsaid, for nothing that cannot be read to read as nothing there.

        Args:
          workspace: Only this workspace's, by its path, or "" for every workspace's.

        Returns:
          The runs, newest first; the names of those whose record cannot be read, oldest
          first.

        Raises:
          OSError: Where the directory the workspace's epics are kept in is there and cannot
            be listed: whatever it holds is not known.
        """
        from hmz.daemon._internal.places import data
        from hmz.runtime.epic import JOURNAL, under

        wanted = resolved(workspace) if workspace else ""
        own = under(workspace) if workspace else None
        kept: set[Path] = set()
        with contextlib.suppress(OSError):
            kept.update((data() / "epics").iterdir())
        if own is not None:
            kept.add(own)
        held: list[Ran] = []
        unreadable: list[str] = []
        for place in sorted(kept):
            try:
                entries = [one for one in place.iterdir() if one.name[:1] != "."]
            except FileNotFoundError:
                continue
            except OSError:
                if place == own:
                    raise
                continue
            for at in entries:
                try:
                    (at / JOURNAL).stat()
                    ran = self.read(at)
                except (FileNotFoundError, NotADirectoryError):
                    continue
                except OSError:
                    if own is None or place == own:
                        unreadable.append(at.name)
                    continue
                if ran is not None and (
                    not wanted or resolved(ran.workspace) == wanted
                ):
                    held.append(ran)
        held.sort(key=lambda one: one.at.name, reverse=True)
        if not wanted:
            with self._lock:
                # What the disk no longer has is not kept either.
                for gone in set(self._read) - {one.at for one in held}:
                    del self._read[gone]
        return held, sorted(unreadable)

    def read(self, epic: Path) -> Ran | None:
        """One run, read again only where its record has changed since it was last read.

        Raises:
          OSError: Where its record is there and cannot be read, which is kept for no
            reading after: a record made readable again may keep the stamp it had.
        """
        from hmz.runtime.epic import read

        stamp = _stamp(epic)
        with self._lock:
            kept = self._read.get(epic)
        if kept is not None and kept[0] == stamp:
            return kept[1]
        ran = read(epic, strict=True)
        if ran is not None and ran.chat != (self._what == "chat"):
            # A chat an earlier hmz kept as an epic, not yet moved among the chats.
            ran = None
        if stamp and (ran is None or not ran.unread):
            # One that could not read all of what it opened is read again the next time: what
            # kept it from it may have passed, and its records say nothing new of that.
            with self._lock:
                self._read[epic] = (stamp, ran)
        return ran

    def _read_or_none(self, epic: Path) -> Ran | None:
        """One run as :meth:`read` reads it, or None for one whose record cannot be read."""
        try:
            return self.read(epic)
        except OSError:
            return None

    def named(self, name: str) -> Ran:
        """One run, by the name of its epic, of whichever workspace it was run in.

        Raises:
          RpcError: 404 if no workspace has a run of that name, and 503 where one has, whose
            record cannot be read now.
        """
        from hmz.runtime.epic import looked_up

        if "/" not in name and not name.startswith(".") and name:
            listed = [one for one in self._listed() if one.name == name]
            try:
                # And where it would be, beyond what lists: one that cannot be reached now
                # is not one that is not there.
                at = listed[0] if listed else looked_up(name, chat=self._what == "chat")
                ran = self.read(at) if at is not None else None
            except OSError as why:
                raise RpcError(
                    Code.UNAVAILABLE,
                    f"The record of {self._what} {name} cannot be read: "
                    f"{why.strerror or why}.",
                    {"unreadable": True},
                ) from why
            if ran is not None:
                return ran
        raise RpcError(Code.NOT_FOUND, f"There is no {self._what} {name}.")

    def going(self, ran: Ran) -> bool:
        """Whether a run may still be going in whatever process holds it, or cannot be told.

        The host says which run it holds; a run another process holds -- `hmz run`, a
        terminal interface holding its runs itself -- says so only by holding its epic,
        whatever its record says, as one closing does, and a chat being opened again.
        """
        from hmz.runtime.epic import going

        return going(ran.at)

    def hmz(self, ran: Ran | None = None) -> Any:
        """Humanize, for the workspace a run was run in -- there still or not -- or for none."""
        return self._hmz(ran.workspace if ran is not None else "")

    def traced(self, ran: Ran) -> list[dict[str, Any]]:
        """What each session of a run said and did, read back out of the logs it kept.

        Slow -- every log the run kept is read -- so kept until the run's record changes.

        Returns:
          Each session, with what it did in the order it did it.
        """
        stamp = _stamp(ran.at)
        with self._lock:
            kept = self._traced.get(ran.at)
        if kept is not None and kept[0] == stamp:
            return kept[1]
        said = self.hmz(ran).epics.transcripts(ran.at)
        # Kept only for a run that has ended, whose logs are done being written, and only the
        # last few: what a client reads it holds itself.
        if ran.ended:
            with self._lock:
                self._traced[ran.at] = (stamp, said)
                while len(self._traced) > _TRACES:
                    del self._traced[next(iter(self._traced))]
        return said

    def timeline(self, ran: Ran) -> Any:
        """A run laid out as an Exomyth timeline, read back out of the logs it kept.

        Kept for a run that has ended until its record changes, the last few of them; laid
        out again on every reading of a run still going, whose logs are still being written.
        Either way the last one laid out is kept, which is what a span's id is an id in.
        """
        stamp = _stamp(ran.at)
        with self._lock:
            kept = self._timelines.get(ran.at)
        if kept is not None and ran.ended and kept[0] == stamp:
            return kept[1]
        laid = self.hmz(ran).epics.timeline(ran.at)
        with self._lock:
            self._timelines.pop(ran.at, None)
            self._timelines[ran.at] = (stamp, laid)
            while len(self._timelines) > _TRACES:
                del self._timelines[next(iter(self._timelines))]
        return laid

    def span(self, ran: Ran, ident: str | int, layout: str = "") -> dict[str, Any]:
        """One span of a run's timeline, whole: the last one laid out, or one laid out now.

        Args:
          ran: The run.
          ident: The span, by its id.
          layout: The `layout` of the timeline the id was read in, or "" for whichever.

        Raises:
          RpcError: 404 if that timeline has no span of that id; 409 if it is not the one
            the id was read in -- a run still going has been laid out again since, and ids
            moved.
        """
        with self._lock:
            kept = self._timelines.get(ran.at)
        laid = kept[1] if kept is not None else self.timeline(ran)
        if layout and str(laid.document["layout"]) != layout:
            raise RpcError(
                Code.CONFLICT,
                f"Epic {ran.name} has been laid out again; read it again.",
            )
        try:
            return laid.span(int(ident))
        except (KeyError, ValueError) as why:
            raise RpcError(
                Code.NOT_FOUND, f"Epic {ran.name} has no span {ident}."
            ) from why

    def bundled(
        self, ran: Ran, *, artifacts: bool = False
    ) -> tuple[Path, dict[str, Any]]:
        """One run as one archive, struck of credentials, in a directory of its own.

        Args:
          ran: The run.
          artifacts: Whether to carry the bytes of the files it registered, as well as the
            records of them.

        Returns:
          The archive, `<name>.hmzepic`, whose directory whoever asked removes once done;
          and the manifest written into it.
        """
        scratch = files.scratch()
        try:
            return self.hmz(ran).epics.bundled(
                ran.at, output=scratch, artifacts=artifacts
            )
        except Exception:
            shutil.rmtree(scratch, ignore_errors=True)
            raise

    def artifacts(self, ran: Ran) -> list[dict[str, Any]]:
        """Lists every registered artifact of one run with its verified availability."""
        return self.hmz(ran).epics.artifacts(ran.at)

    def artifact(self, ran: Ran, digest: str) -> tuple[Path, int, list[str]]:
        """Verifies and locates one artifact blob of a run, strictly inside its `artifacts/`.

        Raises:
          RpcError: 400 for a malformed digest, 404 when not registered or bytes are
            missing/omitted, 409 when the blob on disk fails size or SHA-256 verification.
        """
        from hmz.runtime.artifacts import ArtifactRefused

        try:
            return self.hmz(ran).epics.artifact(ran.at, digest)
        except ArtifactRefused as why:
            raise RpcError(Code.REFUSED, str(why)) from why
        except FileNotFoundError as why:
            raise RpcError(Code.NOT_FOUND, str(why)) from why
        except ValueError as why:
            raise RpcError(Code.CONFLICT, str(why)) from why

    def gathered(
        self, ran: Ran, *, start: str | None, end: str | None, keep: bool
    ) -> tuple[str, Path]:
        """One run's Chrome trace, gathered now, with a copy in a directory of its own.

        Args:
          ran: The run.
          start: The earliest session time to include, in any wording dateparser reads.
          end: The latest.
          keep: Whether it is also written into the run's own `traces/`, as one collected
            by hand is.

        Returns:
          Where the run keeps it, "" for one not kept; and the copy, whose directory whoever
          asked removes once done.

        Raises:
          RpcError: 400 for a time that cannot be read.
        """
        scratch = files.scratch()
        try:
            try:
                at, _ = self.hmz(ran).epics.traced(
                    ran.at,
                    output=None if keep else scratch / f"{ran.name}.trace.json",
                    start=start,
                    end=end,
                )
            except ValueError as why:
                raise RpcError(Code.REFUSED, reason(str(why))) from why
            if not keep:
                return "", at
            copy = scratch / at.name
            try:
                shutil.copyfile(at, copy)
            except BaseException:
                # Not kept where it could not be handed over: asked again, it is gathered again.
                at.unlink(missing_ok=True)
                raise
        except BaseException:
            shutil.rmtree(scratch, ignore_errors=True)
            raise
        return str(at), copy

    def imported(self, archive: Path) -> dict[str, Any]:
        """One archive read back in as an epic, and whether it can be picked up here.

        Raises:
          RpcError: If it is not an archive Humanize can read, or its epic is here already.
        """
        # Asked of no workspace's Humanize in particular, which reads the epic alone: the one
        # it ran in may be nowhere here.
        epics = self.hmz().epics
        try:
            at = epics.imported(archive)
        except ValueError as why:
            raise refused(why) from why
        # A chat an earlier hmz kept as an epic is read in as a chat.
        ran = (CHATS if at.parent.parent.name == "chats" else self).read(at)
        return {
            "name": at.name,
            "workspace": resolved(ran.workspace) if ran is not None else "",
            "resumable": epics.picks_up(at),
            "why": epics.foreign(at),
        }


#: What an import is refused with for an epic here already: its name, then where it is, which
#: ends in it.
_HERE = re.compile(r"(?P<name>[^/]+) is already here, at .*/(?P=name)")


def refused(why: ValueError) -> RpcError:
    """What a client is told of an archive that could not be imported, as the runtime said it.

    Args:
      why: What importing it raised.

    Returns:
      409 naming the epic in `data`, for one here already; otherwise 400.
    """
    said = str(why)
    # As it was said: it begins with a file's or an epic's name, which is not to be respelled.
    sentence = f"{said}."
    if found := _HERE.fullmatch(said):
        return RpcError(Code.CONFLICT, sentence, {"name": found["name"]})
    return RpcError(Code.REFUSED, sentence)


def held_by(
    runs: list[Ran], running: list[dict[str, Any]]
) -> dict[Path, dict[str, Any]]:
    """Which of the runs written down are the runs the hosts are going with now.

    A host says which epic it writes, once it writes one. Before then it says what it started
    and when -- or, asked from outside, which flow -- and the epic says what it was opened
    for, where and when: the newest run of that flow, in that workspace, on that task and
    opened within a moment of that start where those are said, and not yet ended, is it.

    Args:
      runs: The runs, newest first.
      running: What each host says runs, with its `workspace` and its `slot`.

    Returns:
      Each run going, by its epic: the slot of the host going with it, and the questions it
      waits on, as `asking`. A host going with a chat goes with no epic.
    """
    held: dict[Path, dict[str, Any]] = {}
    for standing in running:
        if standing.get("kind") == "chat":
            continue
        workspace, epic = standing["workspace"], standing.get("epic")
        started = float(standing.get("at") or 0.0)
        for ran in runs:
            if ran.ended or resolved(ran.workspace) != workspace or ran.at in held:
                continue
            if epic and ran.name != epic:
                continue
            if not epic and ran.flow != standing.get("flow"):
                continue
            if not epic and standing.get("task") and ran.task != standing.get("task"):
                continue
            if not epic and started and abs(_epoch(ran.began) - started) > _SAME:
                continue
            held[ran.at] = {
                "slot": str(standing.get("slot") or ""),
                "asking": list(standing.get("asking") or ()),
            }
            break
    return held


def running() -> list[dict[str, Any]]:
    """What each host of this machine runs, as `held_by` reads it; one running nothing is left out.

    Each its state, the run's number, its kind, flow, task and epic, of a chat its name and
    its turn, and its `workspace`, its `slot` and the questions it waits on, each
    `<run>:<question>`, as `asking`: as each host says it of itself.
    """
    said: list[dict[str, Any]] = []
    for status in workspaces.statuses().values():
        if status.get("state") not in ("running", "stopping"):
            continue
        run = status.get("run") or 0
        pending: list[dict[str, Any]] = status.get("pending") or []
        said.append(
            {
                "state": status["state"],
                "run": run,
                "kind": status.get("epic_kind") or "",
                "flow": status.get("flow") or "",
                "epic": status.get("epic") or "",
                "chat": status.get("chat") or "",
                "task": status.get("task") or "",
                "workspace": status["workspace"],
                "slot": status["slot"],
                **({"turn": status["turn"]} if "turn" in status else {}),
                "asking": [
                    f"{ask.get('run') or run}:{ask.get('question', '')}"
                    for ask in pending
                ],
            }
        )
    return said


def row(
    ran: Ran,
    *,
    held: bool,
    going: bool = False,
    slot: str = "",
    asking: Sequence[str] = (),
) -> dict[str, Any]:
    """One run as an epic row.

    Args:
      ran: The run.
      held: Whether it is the run a host is going with, which a client follows live.
      going: Whether it is going at all, held by a host or by any other process.
      slot: Of a run a host is going with, which of its workspace's hosts that is: "" for
        the workspace's own.
      asking: Of a run a host is going with, the questions it waits on, each
        `<run>:<question>`.
    """
    from hmz.runtime.epic import ending

    first = ran.task.strip().splitlines()[0] if ran.task.strip() else ""
    how = ending(ran, going=held or going)
    return {
        "name": ran.name,
        "workspace": resolved(ran.workspace),
        "folderless": where.folderless(resolved(ran.workspace)),
        # Every epic is of a flow: a chat is no epic.
        "kind": "flow",
        "flow": ran.flow,
        "task": first[:_TOLD] + ("…" if len(first) > _TOLD else ""),
        "began": ran.began,
        "ended": ran.ended,
        "how": how,
        "error": ran.error,
        "agents": [
            {"name": one.name or one.agent, "role": one.agent, "runs": one.spec}
            for one in ran.agents
        ],
        "sessions": len(ran.sessions),
        "resumable": ran.resumable,
        "spent": labelled(ran.spent),
        "held": held,
        "slot": slot,
        "asking": list(asking),
        "backup": list(ran.backup),
        "backed": ran.backed,
    }


def labelled(spent: dict[str, Any] | None) -> dict[str, Any] | None:
    """What a run spent, with each figure also said as the terminal interface says it.

    A cost not known is never said as `$0.00`: a run's with no `cost` says no money, and runs'
    whose `cost_complete` is false say what was known of it as not exact
    (:func:`hmz.model.figures.money`).
    """
    if spent is None:
        return None
    from hmz.daemon._internal.model.figures import lasting, money, thousands

    cost = spent.get("cost")
    tokens = spent.get("output_tokens")
    seconds = spent.get("seconds")
    return spent | {
        "money": money(float(cost), complete=spent.get("cost_complete") is not False)
        if isinstance(cost, (int, float))
        else "",
        "tokens": thousands(float(tokens)) if isinstance(tokens, (int, float)) else "",
        "worked": lasting(float(seconds)) if isinstance(seconds, (int, float)) else "",
    }


def detail(
    ran: Ran,
    *,
    held: bool,
    picks_up: bool,
    foreign: str = "",
    going: bool = False,
    slot: str = "",
    asking: Sequence[str] = (),
) -> dict[str, Any]:
    """One run, whole, as `runs.get` says it but for its calls.

    Args:
      ran: The run.
      held: Whether it is the run a host is going with.
      going: Whether it is going at all, held by a host or by any other process.
      picks_up: Whether it can be picked up.
      foreign: Why one imported cannot be picked up here, or "".
      slot: Of a run a host is going with, which of its workspace's hosts that is.
      asking: Of a run a host is going with, the questions it waits on.
    """
    return row(ran, held=held, going=going, slot=slot, asking=asking) | {
        "at": str(ran.at),
        "task": ran.task,
        "ref": ran.ref,
        "agents": [
            {
                "name": one.name or one.agent,
                "role": one.agent,
                "runs": one.spec,
                "backend": one.backend,
                "model": one.model,
                "effort": one.effort,
                "provider": one.provider,
            }
            for one in ran.agents
        ],
        "sessions": [
            {
                "agent": one.agent,
                "backend": one.backend,
                "provider": one.provider,
                "ident": one.ident,
                "name": one.name,
                "at": one.at,
                "flow": one.flow,
                "parent": one.parent,
                "record": one.record,
                "where": one.where,
                # Where its harness ran: `local`, `env`, another environment's machine as
                # `<driver>[@<provider>]`, or "" for work here; `self` is a run of before's `env`.
                "harness": "env" if one.harness == "self" else one.harness,
            }
            for one in ran.sessions
        ],
        "envs": list(ran.envs),
        "used": list(ran.used),
        "params": ran.params,
        "budget": ran.budget,
        "picked_up": ran.picked_up,
        "spent_before": ran.spent_before,
        "profile_flow": ran.profile_flow,
        "profile_environment": ran.profile_environment,
        "picks_up": picks_up,
        "foreign": foreign,
    }


def calls(called: tuple[Called, ...]) -> list[dict[str, Any]]:
    """The tree of flows a run called, each call with what it called under it."""
    return [
        {
            "flow": one.flow,
            "task": one.task,
            "record": one.record,
            "began": one.began,
            "ended": one.ended,
            "how": one.how,
            "calls": calls(one.calls),
        }
        for one in called
    ]


def listed(
    runs: Runs,
    going: list[dict[str, Any]],
    *,
    workspace: str = "",
    status: str = "",
    flow: str = "",
    q: str = "",
    offset: int = 0,
    limit: int = 50,
    kept: Callable[[str, str], bool] | None = None,
    hers: Collection[str] = (),
) -> dict[str, Any]:
    """One page of the runs written down, newest first, as `runs.list` answers it.

    Args:
      runs: The runs.
      going: What each host runs, as :func:`running` says it.
      workspace: Only this workspace's runs, by its path, or "" for every one's.
      status: Only those that ended so, or "" for every one.
      flow: Only those of this flow, or "" for every one.
      q: Only those whose task, flow or epic name holds this, or "" for every one.
      offset: How many of those found to pass over.
      limit: How many to answer at most.
      kept: Whether a run is there at all, by its epic name and workspace, as though no
        other were: Ai-chan's reach; None for every one.
      hers: The epic of every Ai-chan conversation, by its name, which is left out, as is
        one a host of an `ai:` slot says it holds.

    Raises:
      OSError: Where the epics of `workspace` cannot be listed.
    """
    from hmz.daemon._internal.model.epics import found

    every, unreadable = runs.inventory(workspace)
    if kept is not None:
        # Of no workspace that can be read off them: never told to a session of Ai-chan's
        # reach, which a directory that cannot be listed refuses all the same.
        unreadable = []
    if kept is not None:
        every = [ran for ran in every if kept(ran.name, ran.workspace)]
    # One her host has named and no file has yet is hers as much.
    hers = {*hers, *(one["epic"] for one in going if one["slot"].startswith("ai:"))}
    # One whose first event says so is hers as much, whatever names her conversations.
    every = [ran for ran in every if not ran.ai and ran.name not in hers]
    unreadable = [one for one in unreadable if one not in hers]
    # Her hosts hold none of those left: one that has not named its epic is none of theirs.
    held = held_by(every, [one for one in going if not one["slot"].startswith("ai:")])
    went = [
        (
            ran,
            row(
                ran, held=ran.at in held, going=runs.going(ran), **held.get(ran.at, {})
            ),
        )
        for ran in every
    ]
    counts: dict[str, int] = {}
    for _, said in went:
        counts[said["how"]] = counts.get(said["how"], 0) + 1
    shown = [
        said
        for ran, said in went
        if found(ran, said["how"], how=status, flow=flow, text=q)
    ]
    return {
        "runs": shown[offset : offset + limit],
        "total": len(shown),
        "offset": offset,
        "limit": limit,
        "counts": counts,
        "flows": sorted({ran.flow for ran in every}),
        "unreadable": unreadable,
    }


def one(
    runs: Runs,
    going: list[dict[str, Any]],
    name: str,
    *,
    kept: Callable[[str, str], bool] | None = None,
) -> dict[str, Any]:
    """One run, whole, as `runs.get` answers it.

    Args:
      runs: The runs.
      going: What each host runs, as :func:`running` says it.
      name: The run's epic.
      kept: Whether the call may be told of an epic, by name and workspace, for the epics of
        its line: Ai-chan's reach; None for every one.

    Raises:
      RpcError: 404 for a name no epic has, 503 for one whose record cannot be read now.
    """
    from hmz.daemon._internal.model.epics import Liveness
    from hmz.runtime.epic import (
        Uncarried,
        Unreadable,
        Unsaved,
        checked,
        line,
        liveness,
        picking,
    )

    ran = runs.named(name)
    held = held_by(runs.all(ran.workspace), going)
    hmz = runs.hmz(ran)

    def told(epic: str) -> bool:
        """Whether the call may be told of another epic of this one's workspace."""
        return kept is None or epic == ran.name or kept(epic, ran.workspace)

    # Whether it goes, whether it can be picked up, what stands in the way and the line it
    # is of, off one moment: read under the lock a pick-up takes, so that no epic is put in
    # place beside it, nor claims it, meanwhile; one look at whether it goes, which
    # everything answered of it is read off. Naming another epic only to a session that may
    # be told of every one. A run that saved no progress is not stood in the way of starting
    # afresh.
    with contextlib.ExitStack() as still:
        try:
            still.enter_context(picking(ran.at.parent))
        except OSError as why:
            live = liveness(ran.at)
            picks_up, barred = (
                False,
                f"{ran.name} cannot be resumed: {why.strerror or why}",
            )
        else:
            live = liveness(ran.at)
            try:
                checked(ran.at, named=kept is None, live=live)
            except Unsaved:
                picks_up, barred = False, ""
            except Unreadable as why:
                # Read whole a moment ago, and not now: not known, as any record that cannot
                # be read.
                raise RpcError(
                    Code.UNAVAILABLE, str(why), {"unreadable": True}
                ) from why
            except Uncarried as why:
                picks_up, barred = False, str(why)
            else:
                picks_up, barred = True, ""
        lined = [one.name for one in line(ran.at) if told(one.name)]
    try:
        kept_state: dict[str, Any] | None = hmz.epics.state(ran.at, strict=True)
    except OSError:
        # What it kept that cannot be told is said as such, never as nothing kept.
        kept_state = None
    return detail(
        ran._replace(picked_up=ran.picked_up if told(ran.picked_up) else ""),
        held=ran.at in held,
        picks_up=picks_up,
        foreign=hmz.epics.foreign(ran.at),
        going=live is not Liveness.STOPPED,
        **held.get(ran.at, {}),
    ) | {
        "state": kept_state,
        "unread": ran.unread,
        "calls": calls(hmz.epics.tree(ran.at)),
        "liveness": str(live),
        "line": lined,
        "barred": barred,
    }


def attempt(workspace: str, named: str) -> dict[str, Any]:
    """Where one start of an epic of a workspace is, as `runs.attempt` answers it.

    Under way first, then made, so that a start going from the one to the other between two
    lookings is found: reserved here by the frontend that is to start it, or held by a host
    of the workspace that took it and whose run has not put its epic in place, or ended, yet;
    then the epics of the workspace. Found nowhere, it is `absent` only where every host of
    the workspace that runs answered and every epic kept for it was read; else `unknown`. One
    made for another daemon is `present` where exactly one epic in place says it, else
    `unknown`: what that daemon reserved and what its hosts hold, this one cannot see.

    Args:
      workspace: The workspace, whole.
      named: What the start is called.

    Returns:
      `state` (`present`, `pending`, `absent` or `unknown`), `epic` (its name where present,
      else ""), and `why` (what could not be looked at, for unknown; else "").
    """
    from hmz.daemon import routing
    from hmz.runtime.epic import attempted

    if (other := where.named_for(named)) and other != where.daemon_id():
        # Made for another daemon, on another machine, store or directory: what it reserved and
        # what its hosts hold, this one cannot see, so never pending nor absent. The epic it
        # made, though, is kept where this daemon reads too, across that daemon's restarts.
        made, _ = attempted(named, Path(workspace))
        if len(made) == 1 and _put(*made[0], named, Path(workspace)):
            return _attempt("present", made[0][0].name)
        return _attempt("unknown", why=f"{named} names another daemon ({other})")
    hosts = routing.serving.hosts if routing.serving is not None else None
    if hosts is not None and hosts.attempted(workspace, named):
        return _attempt("pending")
    unseen = [] if hosts is not None else ["no daemon holds this machine's hosts here"]
    return _found(workspace, named, hosts, unseen)


def taken(workspace: str, named: str) -> str:
    """Why a start of that name may not be reserved or asked again, in words; "" where it may.

    Found under way at a host of the workspace, or made an epic there: one name, one start.
    """
    from hmz.daemon import routing
    from hmz.runtime.epic import attempted

    hosts = routing.serving.hosts if routing.serving is not None else None
    if (
        any(named in _starting(one) for one in _statuses(workspace, hosts, []))
        or (attempted(named, Path(workspace))[0])
    ):
        return f"{named} was started already."
    return ""


def _found(workspace: str, named: str, hosts: Any, unseen: list[str]) -> dict[str, Any]:
    """Where a start is, past this daemon's reservations: at a host, then among the epics."""
    from hmz.runtime.epic import attempted

    if any(named in _starting(one) for one in _statuses(workspace, hosts, unseen)):
        return _attempt("pending")
    made, unread = attempted(named, Path(workspace))
    if len(made) == 1 and _put(*made[0], named, Path(workspace)):
        return _attempt("present", made[0][0].name)
    if len(made) > 1:
        names = ", ".join(one.name for one, _ in made)
        unseen.append(f"more than one epic says it: {names}")
    elif made:
        unseen.append(f"{made[0][0].name} is not in place for good yet")
    unseen += unread
    if not unseen:
        return _attempt("absent")
    return _attempt("unknown", why="; ".join(unseen))


def _put(epic: Path, began: dict[str, Any], named: str, workspace: Path) -> bool:
    """Whether an epic a start made is in place for good: as made, or picked up and claimed.

    One picking another up is put in place before it claims it, and taken out of place again
    where it cannot: read again once nothing is picking an epic up there.

    Args:
      epic: The epic.
      began: Its `began`, as its record was read.
      named: What the start is called.
      workspace: Its workspace.
    """
    from hmz.runtime.epic import attempted, picking

    if not began.get("picked_up"):
        return True
    try:
        with picking(epic.parent):
            made, _ = attempted(named, workspace)
    except OSError:
        return False
    return epic in (one for one, _ in made)


def _attempt(state: str, epic: str = "", why: str = "") -> dict[str, Any]:
    return {"state": state, "epic": epic, "why": why}


def _starting(status: dict[str, Any]) -> list[str]:
    """What each start a host took and has not settled is called, as its status says.

    A host of an earlier protocol says none: it takes no start, as `epic.start` refuses it.
    """
    said: object = status.get("starting")
    return (
        [str(one) for one in cast("list[object]", said)]
        if isinstance(said, list)
        else []
    )


def _statuses(workspace: str, hosts: Any, unseen: list[str]) -> list[dict[str, Any]]:
    """How each host of a workspace whose runner runs stands, as it says; what did not, unseen.

    Every runner of the machine holds its record's lock while it runs: each lock held, or
    that cannot be asked, whose record says the workspace or cannot be read, is a host to ask
    down its link; and so is every host this daemon holds of the workspace. One this daemon
    holds no link of -- left running by a daemon before it, that has not dialled this one
    yet -- or that does not answer, is noted as unseen.
    """
    machine = where.at()
    try:
        at = where.hosts(machine)
        locks = sorted(one for one in at.iterdir() if one.name.endswith(".json.lock"))
    except OSError as why:
        unseen.append(f"the hosts' records cannot be listed ({why})")
        locks = []
    slots: set[str] = set()
    for lock in locks:
        if _held(lock) is False:
            continue
        record = lock.with_suffix("")
        said = where.recorded(record)
        theirs, slot = said.get("workspace"), said.get("slot")
        if (
            not isinstance(theirs, str)
            or not isinstance(slot, str)
            or where.hosted(machine, theirs, slot) != record
        ):
            unseen.append(
                f"the runner of {record.name} says nothing readable of itself"
            )
            continue
        if theirs != workspace:
            continue
        if not _stores_here(said):
            # Its epics are written where this daemon reads none of them.
            unseen.append(
                f"the host of {slot or 'the workspace'} keeps its epics elsewhere"
            )
            continue
        slots.add(slot)
    if hosts is not None:
        slots.update(one.slot for one in hosts.listed() if one.workspace == workspace)
    stood: list[dict[str, Any]] = []
    for slot in sorted(slots):
        held = hosts.get(workspace, slot) if hosts is not None else None
        status = held.status() if held is not None else None
        if not isinstance(status, dict) or "state" not in status:
            unseen.append(f"the host of {slot or 'the workspace'} does not answer")
            continue
        stood.append(cast("dict[str, Any]", status))
    return stood


def _stores_here(said: dict[str, Any]) -> bool:
    """Whether a runner's record says it writes its epics where this daemon keeps its own.

    The same directory however it is spelt; a record that says none does not.
    """
    from hmz.daemon._internal.places import data

    theirs = said.get("data")
    # Whole, as its record says it: one relative to the runner's own directory says nowhere.
    if not isinstance(theirs, str) or not Path(theirs).is_absolute():
        return False
    try:
        return Path(theirs).resolve() == data().resolve()
    except OSError:
        return False


def elsewhere(hosted: Any) -> str:
    """Why a start named for this daemon may not be taken by a host, in words; "" where it may.

    A host of this process writes its epics where this daemon reads them; a runner of another
    process does only where its record says this daemon's store: one adopted from a daemon
    of another store writes its epics there, where this one would never find them.
    """
    record = getattr(hosted, "record", None)
    if record is None:
        return ""
    if _stores_here(where.recorded(record)):
        return ""
    return (
        "This host's runner keeps its epics in another store, or says not where: "
        "stop the host, and start the epic again."
    )


def _held(lock: Path) -> bool | None:
    """Whether a runner holds its record's lock: True, False, or None where that cannot be told."""
    import fcntl

    try:
        held = os.open(lock, os.O_RDONLY)
    except FileNotFoundError:
        return False
    except OSError:
        return None
    try:
        fcntl.flock(held, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    except OSError:
        return None
    finally:
        os.close(held)
    return False


def backup(runs: Runs, name: str, to: list[str] | None) -> dict[str, Any]:
    """Backs a run up, queued and never waited on, as `runs.backup` answers it.

    Args:
      runs: The runs.
      name: The run's epic.
      to: The targets to back it up to, or None for those it was started with.

    Raises:
      RpcError: 404 for a name no epic has, 400 for a target there is not, 409 where there
        is no target at all.
    """
    ran = runs.named(name)
    try:
        # Queued, never waited on: how it went is read back off the epic as it is polled.
        queued = runs.hmz(ran).backups.push(ran, to)
    except ValueError as why:
        raise RpcError(Code.REFUSED, reason(str(why))) from why
    if not queued:
        raise RpcError(Code.CONFLICT, "There is no backup target: add one in Settings.")
    return {"queued": list(queued)}


def usage(runs: Runs, days: int, workspace: str = "") -> dict[str, Any]:
    """What the runs spent, day by day and flow by flow, as `runs.usage` answers it.

    Args:
      runs: The runs.
      days: How many days back, today's among them.
      workspace: Only this workspace's runs, by its path, or "" for every one's.
    """
    from hmz.runtime.epic import spending

    # And what the chats spent, each as of the flow `chat`.
    said = spending([*runs.all(workspace), *CHATS.all(workspace)], days)
    return {
        "days_back": days,
        "days": [_said(one) for one in said["days"]],
        "flows": [_said(one) for one in said["flows"]],
        "ended": said["ended"],
        "whole": _said(said["whole"]),
    }


def reason(why: str) -> str:
    """A reason as a refusal says it: a sentence."""
    return f"{why[:1].upper()}{why[1:]}."


def local(said: str) -> Path:
    """A path said on this machine, as hmz reads it: in WSL, a Windows one as WSL names it.

    Args:
      said: The path, as the user or the desktop app said it.

    Returns:
      The path; a Windows one in WSL translated by `wslpath -u`, or as said where it cannot be.
    """
    if os.environ.get("WSL_DISTRO_NAME") and _WINDOWS.match(said):
        with contextlib.suppress(OSError, subprocess.CalledProcessError):
            said = subprocess.run(
                ["wslpath", "-u", said], capture_output=True, text=True, check=True
            ).stdout.rstrip("\n")
    return Path(said)


@functools.cache
def resolved(workspace: str) -> str:
    """A workspace's path as one is compared with another: whole, with every link followed."""
    return str(Path(workspace).expanduser().resolve()) if workspace else ""


def _said(one: dict[str, Any]) -> dict[str, Any]:
    """What some runs spent, with each figure also said as the terminal interface says it."""
    return one | {
        key: value
        for key, value in (labelled(one) or {}).items()
        if key in ("money", "tokens", "worked")
    }


def _stamp(epic: Path) -> tuple[int, ...]:
    """What says a run's records have changed: its directory's times, then each record's.

    Each record's file, size, and last write or chmod: its own and each called flow's, whose
    sessions are the run's too. The directory's own times change as a record is made or goes,
    or as what may list it changes. A change of permissions is one: what can make a record
    read before unreadable now. Nothing at all where the directory cannot be looked at, which
    no reading is kept for.
    """
    from hmz.runtime.epic import RECORDS, journal

    own = journal(epic)
    try:
        held = epic.lstat()
        listed = sorted(
            one for one in epic.iterdir() if one != own and one.match(RECORDS)
        )
        stamp = [held.st_ino, held.st_mtime_ns, held.st_ctime_ns]
        for at in [own, *listed]:
            said = at.lstat()
            stamp += (said.st_ino, said.st_mtime_ns, said.st_ctime_ns, said.st_size)
    except OSError:
        return ()
    return tuple(stamp)


def _epoch(stamp: str) -> float:
    """A moment an epic wrote down, in seconds since the epoch, or 0 for one that is not one."""
    try:
        return datetime.datetime.fromisoformat(stamp).timestamp()
    except ValueError:
        return 0.0


def _hmz(workspace: str) -> Any:
    """Humanize for a workspace, or for the daemon's own directory for none."""
    from hmz.daemon import Hmz

    return Hmz(workspace or None)


#: The runs of every workspace, as the daemon reads them for every client.
RUNS = Runs(_hmz)


def _chats() -> list[Path]:
    from hmz.runtime.epic import chats

    return chats()


#: The chats of every workspace, read as the runs are: what `chat.*` reads.
CHATS = Runs(_hmz, _chats, "chat")


def _invalid(message: str) -> RpcError:
    return RpcError(Code.INVALID_PARAMS, message)


def within(
    call: Call, name: str, default: int, least: int, most: int | None = None
) -> int:
    """An integer parameter, its default where absent, refused outside its range."""
    value: int = call.params.get(name, default)
    if value < least or (most is not None and value > most):
        upto = f" to {most}" if most is not None else ""
        raise _invalid(f"{call.method} takes {name} as integer from {least}{upto}.")
    return value


def _workspace_of(call: Call) -> str:
    # A workspace since removed is still filtered by: its epics are read, not its directory.
    said: str | None = call.params.get("workspace")
    return str(workspaces.place(said, made=True)) if said is not None else ""


def _list(call: Call) -> dict[str, Any]:
    params = call.params
    offset = within(call, "offset", 0, 0)
    limit = within(call, "limit", 50, 1, PAGE)
    workspace = _workspace_of(call)
    try:
        return listed(
            RUNS,
            running(),
            workspace=workspace,
            status=params.get("status", ""),
            flow=params.get("flow", ""),
            q=params.get("q", ""),
            offset=offset,
            limit=limit,
            kept=reach.epics(),
            hers=reach.conversations().epics(),
        )
    except OSError as why:
        raise RpcError(
            Code.UNAVAILABLE,
            f"The epics of {workspace} cannot be listed: {why.strerror or why}.",
            {"unreadable": True},
        ) from why


def _get(call: Call) -> dict[str, Any]:
    return one(RUNS, running(), call.params["name"], kept=reach.epics())


def _trace(call: Call) -> dict[str, Any]:
    return {"sessions": RUNS.traced(RUNS.named(call.params["name"]))}


def _timeline(call: Call) -> dict[str, Any]:
    return RUNS.timeline(RUNS.named(call.params["name"])).document


def _span(call: Call) -> dict[str, Any]:
    params = call.params
    return RUNS.span(RUNS.named(params["name"]), params["id"], str(params["layout"]))


def _bundle(call: Call) -> dict[str, Any]:
    artifacts = bool(call.params.get("artifacts", False))
    at, manifest = RUNS.bundled(RUNS.named(call.params["name"]), artifacts=artifacts)
    try:
        handle = files.reading(call.peer, at)
    except Exception:
        shutil.rmtree(at.parent, ignore_errors=True)
        raise
    return {
        "handle": handle,
        "filename": at.name,
        "size": at.stat().st_size,
        "type": BUNDLE,
        "manifest": manifest,
    }


def _artifacts(call: Call) -> dict[str, Any]:
    return {"artifacts": RUNS.artifacts(RUNS.named(call.params["name"]))}


def _artifact(call: Call) -> dict[str, Any]:
    from hmz.runtime.artifacts import media_type

    ran = RUNS.named(call.params["name"])
    digest = str(call.params["digest"])
    path, size, names = RUNS.artifact(ran, digest)
    shown = names[0] if names else digest
    handle = files.reading(call.peer, path, owned=False)
    return {
        "handle": handle,
        "name": shown,
        "names": names,
        "size": size,
        "digest": digest,
        "type": media_type(shown),
    }


def _traced(call: Call) -> dict[str, Any]:
    params = call.params
    kept, copy = RUNS.gathered(
        RUNS.named(params["name"]),
        start=params.get("start"),
        end=params.get("end"),
        keep=params.get("keep", True),
    )
    try:
        handle = files.reading(call.peer, copy)
    except Exception:
        shutil.rmtree(copy.parent, ignore_errors=True)
        raise
    return {
        "at": kept,
        "handle": handle,
        "filename": copy.name,
        "size": copy.stat().st_size,
    }


def _backup(call: Call) -> dict[str, Any]:
    to: list[Any] | None = call.params.get("to")
    if to is not None and not all(isinstance(one, str) for one in to):
        raise _invalid("runs.backup takes to as array of strings.")
    return backup(RUNS, call.params["name"], cast("list[str] | None", to))


def _import(call: Call) -> dict[str, Any]:
    handle: str | None = call.params.get("handle")
    path: str | None = call.params.get("path")
    if (handle is None) == (path is None):
        raise _invalid("runs.import takes handle or path, one of them.")
    if handle is not None:
        name, held = files.taken(call, handle)
        try:
            return RUNS.imported(_named(held, name))
        finally:
            shutil.rmtree(held.parent, ignore_errors=True)
    archive = local(cast("str", path))
    if not archive.is_absolute():
        raise RpcError(Code.REFUSED, "Say path as a whole path on this machine.")
    return RUNS.imported(archive)


def _named(held: Path, name: str) -> Path:
    """An archive sent, under the name it was sent as: what says it is a `.hmzepic`.

    Raises:
      RpcError: 400 for a name that is no file's.
    """
    if (
        name in ("", ".", "..")
        or any(c in name for c in "/\\\0")
        or len(name.encode()) > _NAME
    ):
        raise RpcError(Code.REFUSED, "That is not a file name.")
    return held.replace(held.parent / name)


def _usage(call: Call) -> dict[str, Any]:
    return usage(RUNS, within(call, "days", 30, *_DAYS), _workspace_of(call))


def _attempted(call: Call) -> dict[str, Any]:
    from hmz.daemon._internal.model.epics import AN_ATTEMPT, ATTEMPT

    named = call.params.get("attempt")
    if not isinstance(named, str) or not ATTEMPT.fullmatch(named):
        raise RpcError(Code.REFUSED, AN_ATTEMPT)
    if not isinstance(call.params.get("workspace"), str):
        raise _invalid("runs.attempt takes workspace as a string.")
    found = attempt(_workspace_of(call), named)
    if found["why"] and reach.epics() is not None:
        # Of no workspace that can be read off them: what could not be looked at is never
        # named to a session of Ai-chan's reach, as runs.list names it no unreadable epic.
        found["why"] = "something kept for the workspace could not be looked at"
    return found


#: The methods of `runs.*`.
METHODS: Mapping[str, Handler] = {
    "runs.list": _list,
    "runs.get": _get,
    "runs.trace": _trace,
    "runs.traced": _traced,
    "runs.timeline": _timeline,
    "runs.span": _span,
    "runs.artifacts": _artifacts,
    "runs.artifact": _artifact,
    "runs.bundle": _bundle,
    "runs.backup": _backup,
    "runs.import": _import,
    "runs.usage": _usage,
    "runs.attempt": _attempted,
}
