"""What a litellm conversation's file says each request spent, as a run's tally reads it.

The conversation is a file of Humanize's own (:mod:`.litellm_agent`): one record per message,
and an answer carries what the request it came back on cost, under pi's names -- the cache
beside the input, not inside it -- and the provider and model that answered, which is what it
is counted against, the model already carrying the provider in front.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from hmz.harnessdrivers import Tallying

__all__ = ["TALLYING"]

#: What the file calls each kind of token: the names every kind is counted by, as written.
KINDS: tuple[tuple[str, str], ...] = (
    ("input", "input"),
    ("output", "output"),
    ("cache_read", "cache_read"),
    ("cache_write", "cache_write"),
)

#: Past this, a time a log wrote down as a number is in milliseconds rather than seconds:
#: a hundred billion seconds is three thousand years off, and as many milliseconds 1973.
_MILLISECONDS = 1e11


def _kinds(usage: dict[str, Any]) -> dict[str, float]:
    """One answer's usage by kind, holding only the kinds it reported."""
    return {
        kind: float(usage.get(named) or 0) for kind, named in KINDS if usage.get(named)
    }


def _spent(row: dict[str, Any]) -> tuple[str | None, int, dict[str, float], str | None]:
    """What one record says was spent: nothing but for an answer, whose request it was."""
    said: dict[str, Any] = row.get("message") or {}
    if said.get("role") != "assistant":
        return None, 0, {}, None
    broken = _kinds(said.get("usage") or {})
    answering = f"{said.get('provider') or ''}/{said.get('model') or ''}".strip("/")
    return answering or None, int(sum(broken.values())), broken, None


def _moment(said: object) -> float | None:
    """A time the file wrote down, in seconds since the epoch, or None where it says none.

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
        # A time nobody could have meant: the row is counted as one nobody can place.
        return None
    return None


def _written(row: dict[str, Any]) -> float | None:
    """When one record says its request came back, or None where it does not say."""
    said: dict[str, Any] = row.get("message") or {}
    return _moment(said.get("timestamp") or row.get("timestamp"))


#: How a run's spending is read off a litellm conversation's file.
TALLYING = Tallying(kinds=KINDS, spent=_spent, written=_written)
