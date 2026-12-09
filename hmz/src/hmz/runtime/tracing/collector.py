"""Aggregation of the agent trajectories a trace was asked for."""

from __future__ import annotations

import json
import math
import os
import pathlib
from typing import TYPE_CHECKING, Any

import dateparser

from hmz.coganchor import backends

from . import chrome
from .readers import (
    agy,
    claude,
    codex,
    dsh,
    grok,
    kimi,
    litellm,
    mcode,
    mimo,
    omp,
    opencode,
    pi,
    qwen,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping

    from .profile import Process, Sample
    from .session import Session

#: Which reader reads which backend's logs. Where those logs are, and in what order the
#: backends are gone through, is :mod:`hmz.coganchor.backends`.
_READERS = {
    "agy": agy.collect,
    "claude": claude.collect,
    "codex": codex.collect,
    "dsh": dsh.collect,
    "grok": grok.collect,
    "kimi": kimi.collect,
    "litellm": litellm.collect,
    "mcode": mcode.collect,
    "mimo": mimo.collect,
    "omp": omp.collect,
    "opencode": opencode.collect,
    "pi": pi.collect,
    "qwen": qwen.collect,
}


def _reader(
    harness: str,
) -> (
    Callable[
        [
            pathlib.Path,
            pathlib.Path | None,
            tuple[str, ...] | None,
            tuple[float, float],
        ],
        list[Session],
    ]
    | None
):
    """What reads one harness's sessions: its driver's, where it can, else :data:`_READERS`."""
    from hmz.coganchor import harnessed

    packaged = harnessed.capable(harness, harnessed.CanReadTraces)
    if packaged is not None:
        return packaged.collect
    return _READERS.get(harness)


def _profiled(
    said: str | os.PathLike[str] | Iterable[Process] | None,
    window: tuple[float, float],
) -> list[Process]:
    """The programs a run started, read back and cut down to the window asked for.

    Args:
        said: The profile an epic holds, by path, or the records themselves,
            or None for a trace of the sessions alone.
        window: The times the trace was narrowed to.

    Returns:
        One per program that was running inside the window, and nothing at all
        for a run that was not profiled.
    """
    if said is None:
        return []
    if isinstance(said, (str, os.PathLike)):
        from .profile import read

        held = read(said)
    else:
        held = list(said)
    return [one for one in held if one.ended >= window[0] and one.began <= window[1]]


def _sampled(
    said: str | os.PathLike[str] | Iterable[Sample] | None,
    window: tuple[float, float],
) -> list[Sample]:
    """Where a run's flow was, read back and cut down to the window asked for.

    Args:
        said: The profile of the flow an epic holds, by path, or the samples
            themselves, or None for a trace without it.
        window: The times the trace was narrowed to.

    Returns:
        Every sample inside the window, and nothing at all for a run whose
        flow was not profiled.
    """
    if said is None:
        return []
    if isinstance(said, (str, os.PathLike)):
        from .profile import samples

        held = samples(said)
    else:
        held = list(said)
    return [one for one in held if one.t + one.dt >= window[0] and one.t <= window[1]]


def collect(
    workspace: str | os.PathLike[str] | None = None,
    *,
    sessions: str | Iterable[str] | None = None,
    agents: Mapping[str, Iterable[str]] | None = None,
    output: str | os.PathLike[str] | None = None,
    start: str | None = None,
    end: str | None = None,
    profile: str | os.PathLike[str] | Iterable[Process] | None = None,
    flow_profile: str | os.PathLike[str] | Iterable[Sample] | None = None,
    kept: Iterable[str | os.PathLike[str]] | None = None,
) -> dict[str, Any]:
    """Aggregates agent trajectories into a Chrome trace.

    A workspace and a set of sessions narrow the trace together: naming
    sessions alone collects them wherever they were recorded, adding a
    workspace keeps only the named sessions recorded there, and naming neither
    collects the current working directory.

    What is collected is gathered by the agent that ran it: one backend at one
    model at one effort, and every sub-agent under it, so that a loop of
    one-shot sessions reads as one agent rather than a hundred. A flow that
    drove the sessions itself knows better, and says so through agents.

    Args:
        workspace: Workspace directory to collect trajectories for, defaults to
            the current working directory unless sessions are named.
        sessions: Sessions to collect, as a comma separated string or an
            iterable of ids, defaults to every session. An id can be given
            whole or shortened the way its session slice shows it, and the
            sub-agents a session started are collected with it. An empty
            iterable is no sessions rather than every session, which is what
            a trace of a run that opened none holds.
        agents: What each agent of a flow opened, as the ids the backends gave
            those sessions, which is what an agent reports as its own name
            and its opened. Sessions nobody claims are read as the configuration
            they ran at, so this is only needed to tell apart two agents that
            ran at the same one.
        output: Trace file to write, nothing is written when omitted. Its
            directory is created if it does not exist.
        start: Earliest session time to include, in any wording dateparser
            understands, defaults to the earliest record.
        end: Latest session time to include, defaults to the latest record.
        profile: The programs the run started while it ran, as the profile an
            epic holds or the records themselves. Each becomes a process of
            the trace with a track per thread, beside the agents' own: a turn
            is mostly other programs, and one timeline is what makes that
            visible.
        flow_profile: Where the flow's own Python was while the run ran, as
            the profile of it an epic holds or the samples themselves, drawn
            as one more process: a track of nested frames, the way a sampling
            profiler draws its samples.
        kept: Where Humanize kept the sessions it ran, each holding a
            directory per CLI laid out as that CLI's home is -- an epic's
            `sessions/` -- read beside every CLI's own home, which holds the
            sessions nobody ran through Humanize. None for those homes alone.

    Returns:
        The Chrome trace document, also written to output when one is given.

    Raises:
        ValueError: If start or end cannot be read as a time, or a named
            session is empty.
    """
    collected, root, names, window = _gathered(
        workspace, sessions=sessions, agents=agents, start=start, end=end, kept=kept
    )
    ran = list(_profiled(profile, window))
    document = chrome.build(collected, root, names, ran, _sampled(flow_profile, window))
    if output is not None:
        destination = pathlib.Path(output)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(
            json.dumps(document, ensure_ascii=False), encoding="utf-8"
        )
    return document


def gather(
    workspace: str | os.PathLike[str] | None = None,
    *,
    sessions: str | Iterable[str] | None = None,
    agents: Mapping[str, Iterable[str]] | None = None,
    start: str | None = None,
    end: str | None = None,
    kept: Iterable[str | os.PathLike[str]] | None = None,
) -> list[Session]:
    """Reads the sessions a trace would be drawn from, without drawing it.

    Selected and named exactly as :func:`collect` selects and names them, which is what a
    document drawn some other way -- an Exomyth timeline -- is drawn from.

    Args:
        workspace: As :func:`collect` takes it.
        sessions: As :func:`collect` takes them.
        agents: As :func:`collect` takes them.
        start: As :func:`collect` takes it.
        end: As :func:`collect` takes it.
        kept: As :func:`collect` takes them.

    Returns:
        Every session read, each named after the agent it ran on.

    Raises:
        ValueError: If start or end cannot be read as a time, or a named
            session is empty.
    """
    return _gathered(
        workspace, sessions=sessions, agents=agents, start=start, end=end, kept=kept
    )[0]


def _gathered(
    workspace: str | os.PathLike[str] | None,
    *,
    sessions: str | Iterable[str] | None,
    agents: Mapping[str, Iterable[str]] | None,
    start: str | None,
    end: str | None,
    kept: Iterable[str | os.PathLike[str]] | None,
) -> tuple[
    list[Session], pathlib.Path | None, tuple[str, ...] | None, tuple[float, float]
]:
    """The sessions asked for, the workspace and ids they were narrowed to, and the window."""
    bounds: list[float] = []
    for text, default in ((start, -math.inf), (end, math.inf)):
        if not text:
            bounds.append(default)
            continue
        moment = dateparser.parse(text, settings={"RETURN_AS_TIMEZONE_AWARE": True})
        if moment is None:
            raise ValueError(f"cannot parse time: {text}")
        bounds.append(moment.timestamp())

    if isinstance(sessions, str):
        sessions = (sessions,)
    # Sessions named at all is a filter, and no sessions named at all is a filter that keeps
    # nothing -- which is what a trace of a run that opened none is. Only `None`, nothing
    # said about sessions, is every session there is.
    listed = (
        None
        if sessions is None
        else [name.strip() for value in sessions for name in value.split(",")]
    )
    if listed is not None and not all(listed):
        raise ValueError("session id cannot be empty")
    names = None if listed is None else tuple(listed)
    root = (
        None
        if workspace is None and names is not None
        # `abspath` rather than `Path.resolve`: sessions are matched against the path a
        # flow was run under, which is the name it was given rather than what it links to.
        else pathlib.Path(os.path.abspath(workspace or "."))  # noqa: PTH100
    )

    window = (bounds[0], bounds[1])
    places = [pathlib.Path(one) for one in kept or ()]
    collected: list[Session] = []
    for each in backends.harnesses():
        reader = _reader(each.name)
        # Only the backends somebody has written a reader for: the rest keep their sessions
        # in a format nobody has taken apart yet, and a home directory being there is not a
        # reason to fail the whole trace. Being a database is no longer one of the reasons --
        # opencode and mimocode keep theirs in SQLite and are read with a query.
        if reader is None:
            continue
        # The CLI's own home, and every place Humanize kept a session of it: a directory
        # laid out as that home is, so the one reader reads both.
        for home in (each.directory(), *(one / each.name for one in places)):
            if home.is_dir():
                collected += reader(home, root, names, window)

    named = {ident: name for name, opened in (agents or {}).items() for ident in opened}
    # A session kept by Humanize as a copy of one its CLI still has -- a harness session
    # continued as a chat -- is read in both places and is one session: the fuller reading.
    known: dict[str, Session] = {}
    for item in collected:
        held = known.get(item.key)
        if held is None or len(item.actions) > len(held.actions):
            known[item.key] = item
    collected = list(known.values())
    for item in collected:
        # Whatever ran a session ran every sub-agent under it, whatever those were
        # configured with themselves, so each is named after the root it hangs from.
        root_of, seen = item, {item.key}
        while root_of.parent in known and root_of.parent not in seen:
            root_of = known[root_of.parent]
            seen.add(root_of.key)
        parts = (
            named.get(root_of.ident, root_of.backend),
            root_of.args.get("model"),
            root_of.args.get("effort"),
        )
        item.agent = " · ".join(str(part) for part in parts if part)

    return collected, root, names, window
