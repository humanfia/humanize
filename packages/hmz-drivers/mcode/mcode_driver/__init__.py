"""MiniMax Code's harness driver: its profile, its agent, and what else hmz does with it.

Its profile is :mod:`.mcode_profile`, and the agent and its sessions :mod:`.mcode_agent`, one
run of `mcode exec` per turn. Beside them it can be asked which models it runs
(:mod:`.mcode_listing`), has its session logs read into a trace (:mod:`.mcode_traces`), has the
sessions a person had of it listed (though not carried on: it cannot cut a conversation from a
copy of one), has what a run spent read off its log as it is written, and keeps state of its
own on this machine when its work is on another.

Only the profile is imported with this module: asking what the harness is -- which every
lookup of any harness by name does -- costs no import of the engine, which the agent and the
trace reader are written with and which they import when first asked for.
"""

from __future__ import annotations

import contextlib
import functools
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from hmz.harnessdrivers import Adoption, Listing, Mirroring, Tallying

from .mcode_profile import PROFILE

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from hmz.harnessdrivers.engine import Session

    from .mcode_agent import MiniMaxCodeAgent, MiniMaxCodeAgentConfig

__all__ = ["McodeDriver"]

#: Where a session's log is under its home: a directory per session, under the day it was
#: opened, named for the moment it opened and the session's id in URL-safe base64.
_LOGS = ("v2/sessions/*/*/*/*-session_*/messages.jsonl",)

#: What its log calls each kind of token, under pi's names: the cache beside the input, not
#: inside it.
_KINDS = (
    ("input", "input"),
    ("output", "output"),
    ("cache_read", "cacheRead"),
    ("cache_write", "cacheWrite"),
)

#: Past this, a time a log wrote down as a number is in milliseconds rather than seconds:
#: a hundred billion seconds is three thousand years off, and as many milliseconds 1973.
_MILLISECONDS = 1e11

#: The database a session is resumed out of, as it was last read, by its path: when it and its
#: write-ahead log were written and their sizes, and which workspace each session was opened
#: in. One per home of MiniMax Code's, forgotten whole past :data:`_KEPT` of them.
_seen: dict[Path, tuple[tuple[int, ...], dict[str, str]]] = {}

#: How many of those are remembered.
_KEPT = 64


def _encoded(path: Path) -> str:
    """The id of a MiniMax Code session, which its directory names in URL-safe base64."""
    from .mcode_traces import decoded

    return decoded(path.parent.name)


def _cached(path: Path, read: Callable[[], dict[str, str]]) -> dict[str, str] | None:
    """What one file was last read as, read again only once it has been written again."""
    stamp: tuple[int, ...] = ()
    for at in (path, path.with_name(f"{path.name}-wal")):
        with contextlib.suppress(OSError):
            stat = at.stat()
            stamp += (stat.st_mtime_ns, stat.st_size)
    if not stamp:
        return None
    kept = _seen.get(path)
    if kept is None or kept[0] != stamp:
        if len(_seen) >= _KEPT:
            _seen.clear()
        kept = _seen[path] = (stamp, read())
    return kept[1]


def _placed(under: Path, ident: str, log: Path) -> str:
    """Where a session worked, which its log does not say, or "" where nothing does."""
    del log
    # In the database a session is resumed out of, which is read once for all of them.
    from .mcode_traces import DATABASE, workspaces

    places = _cached(under / DATABASE, functools.partial(workspaces, under))
    return (places or {}).get(ident, "")


def _kinds(usage: dict[str, Any]) -> dict[str, float]:
    """One row's usage, under the names every kind is counted by, only those it reported."""
    return {
        kind: float(usage.get(named) or 0) for kind, named in _KINDS if usage.get(named)
    }


def _spent(
    row: dict[str, Any],
) -> tuple[str | None, int, dict[str, float], str | None]:
    """What one record of its log says was spent: nothing but an answer's, per request.

    One record per message of the conversation, and an answer carries what the request it
    came back on cost, under pi's names -- the cache beside the input, not inside it -- and
    the provider and model that answered, which is what it is counted against.
    """
    said: dict[str, Any] = row.get("message") or {}
    if said.get("role") != "assistant":
        return None, 0, {}, None
    broken = _kinds(said.get("usage") or {})
    answering = f"{said.get('provider') or ''}/{said.get('model') or ''}".strip("/")
    return answering or None, int(sum(broken.values())), broken, None


def _moment(said: object) -> float | None:
    """A time a log wrote down, in seconds since the epoch, or None where it says none.

    An ISO 8601 string, or a count of milliseconds -- or of seconds, for a count too small to
    be milliseconds of any year a log was written in. A time that names no zone is UTC.
    """
    try:
        if isinstance(said, bool):
            return None
        if isinstance(said, int | float):
            return said / 1000 if said > _MILLISECONDS else float(said)
        if isinstance(said, str) and said:
            moment = datetime.fromisoformat(said)
            if moment.tzinfo is None:
                moment = moment.replace(tzinfo=UTC)
            return moment.timestamp()
    except (ValueError, OverflowError, OSError):
        return None
    return None


def _written(row: dict[str, Any]) -> float | None:
    """When one record of its log says its request came back, in epoch seconds, or None."""
    said: dict[str, Any] = row.get("message") or {}
    return _moment(said.get("timestamp") or row.get("timestamp"))


class McodeDriver:
    """The harness driver its `hmz.toml` names: MiniMax Code, and what hmz does with it."""

    #: Its CLI is started by whoever started this process, held and placed there.
    starts = "owner"

    profile = PROFILE

    @property
    def agent(self) -> type[MiniMaxCodeAgent]:
        """The class driving it, :class:`.mcode_agent.MiniMaxCodeAgent`."""
        from .mcode_agent import MiniMaxCodeAgent

        return MiniMaxCodeAgent

    @property
    def config(self) -> type[MiniMaxCodeAgentConfig]:
        """What that is built from, :class:`.mcode_agent.MiniMaxCodeAgentConfig`."""
        from .mcode_agent import MiniMaxCodeAgentConfig

        return MiniMaxCodeAgentConfig

    def listing(self) -> Listing:
        """How it is asked which models it runs: `mcode provider list`, then MiniMax's own."""
        from .mcode_listing import read

        return Listing(read=read)

    def collect(
        self,
        home: Path,
        workspace: Path | None,
        sessions: tuple[str, ...] | None,
        window: tuple[float, float],
    ) -> list[Session]:
        """Its session logs, read into a trace: :func:`.mcode_traces.collect`."""
        from .mcode_traces import collect

        return collect(home, workspace, sessions, window)

    def adoption(self) -> Adoption:
        """Where it keeps its sessions: a log each, the workspace in the database beside them.

        Listed, and never carried on in a chat: a conversation is resumed under its own id,
        and nothing on its command line cuts a second one from a copy of it.
        """
        return Adoption(logs=_LOGS, ident=_encoded, placed=_placed)

    def tallying(self) -> Tallying:
        """How a run's spending is read off its log: each answer, with what it cost."""
        return Tallying(kinds=_KINDS, spent=_spent, written=_written)

    def mirroring(self) -> Mirroring:
        """What of it stays here: one directory, and the one it used to be called before.

        MiniMax Code keeps its settings, its sign-in, its sessions and the runtime it serves
        them from under one directory, and reads the one it used to be called before that.
        """
        return Mirroring(state_paths=("~/.minimax", "~/.mavis"))
