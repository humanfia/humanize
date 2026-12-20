"""What a resumable run's journal holds, read back: one reading, wherever it is read.

The engine writes the journal (:mod:`hmz.runtime.flowing.journaling`) and replays it to pick a
run up; whatever asks whether a run can be picked up reads it the same way, strictly, as the
engine goes on from it -- never a journal it would pass over and start afresh from. Its
records are described there, and stated in `protocol/daemon/schemas/resume-journal.schema.json`.

And how any file of JSON lines Humanize appends to is read, the epic's own record among them
(:func:`framed`): a line ends in a newline, and a last line without one is what a process was
writing as it went, which is no line; nor is an empty line.
"""

from __future__ import annotations

import json
import reprlib
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from collections.abc import Iterable

__all__ = [
    "HEADER",
    "LOST",
    "VERSION",
    "Kept",
    "Past",
    "framed",
    "replayable",
    "replayed",
]

#: The journal format, written as its first line.
VERSION = 1

#: The journal's first line, which says its format.
HEADER = {"t": "journal", "v": VERSION}

#: What a journal is put aside as, beside it, once a run could not write all it had to into
#: it: what is left of it is no progress anything goes on from.
LOST = "resume.lost"


def framed(data: bytes) -> tuple[list[dict[str, Any]], bool]:
    """The lines of a file of JSON lines, each read as an object, and whether all of them were.

    A last line without its newline is what a process was writing as it went, and no line;
    nor is an empty line, which says nothing -- an append that found a line being written
    as it began may leave one, and so did an earlier Humanize's migration. Every other line
    is a JSON object, or the file is not whole: what that line said is not known.

    Args:
      data: The file's bytes.

    Returns:
      Each line read as an object, in order, and whether every complete line was one.
    """
    complete, _, _ = data.rpartition(b"\n")
    held: list[dict[str, Any]] = []
    whole = True
    for line in complete.split(b"\n") if complete else ():
        if not line:
            continue
        try:
            said: object = json.loads(line)
        except ValueError:
            whole = False
            continue
        if isinstance(said, dict):
            held.append(cast("dict[str, Any]", said))
        else:
            whole = False
    return held, whole


@dataclass(slots=True)
class Kept:
    """One call as a journal left it."""

    id: int
    parent: int
    digest: str
    seq: int
    ref: str
    state: dict[str, Any] = field(default_factory=dict[str, Any])
    ended: bool | None = None
    extra: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])


@dataclass(slots=True)
class Past:
    """What an earlier run left in its journal, as a resumed run matches calls against it.

    Attributes:
      root: The id of the call at the top, or None for a journal with none.
      calls: Every call, by id.
      under: The calls under each parent with each digest, by `seq`.
    """

    root: int | None = None
    calls: dict[int, Kept] = field(default_factory=dict[int, Kept])
    under: dict[tuple[int, str], dict[int, int]] = field(
        default_factory=dict[tuple[int, str], dict[int, int]]
    )

    @property
    def next_id(self) -> int:
        """The first id no call of the earlier run had."""
        return max(self.calls, default=0) + 1

    def claim(self, parent: int, said: str, seq: int) -> Kept | None:
        """The earlier call under `parent` with this digest and `seq`, if there was one."""
        found = self.under.get((parent, said))
        if found is None:
            return None
        kept = found.get(seq)
        return None if kept is None else self.calls[kept]


def replayed(records: Iterable[dict[str, Any]], *, strict: bool = False) -> Past:
    """What a journal's records hold, replayed.

    Args:
      records: The records, in the order they were written.
      strict: Whether a record replay cannot take raises, rather than being passed over:
        one of no kind this writes, one short of what its kind says, a call that is not
        one a run makes, or a record of a call nothing wrote down.

    Raises:
      ValueError: Where `strict`, for such a record.
    """
    past = Past()
    for at, said in enumerate(records, 1):
        try:
            _replays(past, said, strict=strict)
        except (KeyError, TypeError, ValueError) as why:
            if strict:
                # Named by where it is and what kind it is: what a flow kept is never said.
                raise ValueError(
                    f"record {at} ({reprlib.repr(said.get('t'))}) is no record replay "
                    f"takes ({why})"
                ) from None
    return past


def _replays(past: Past, said: dict[str, Any], *, strict: bool) -> None:
    """Replays one record onto what the records before it held.

    Strictly, as the schema states a record and as a run writes one: a call's id one no call
    had, its parent the top (0) or a call before it, at most one call at the top, and its
    `seq` how many calls under its parent with its digest came before it; every field of the
    type it is written as.

    Raises:
      KeyError, TypeError, ValueError: For a record replay cannot take.
    """
    kind = said.get("t")
    if kind == "call":
        kept = Kept(
            _number(said["id"], least=1),
            _number(said["parent"]),
            _text(said["digest"]),
            _number(said["seq"]),
            _text(said.get("ref", "")),
        )
        if strict and (
            kept.id in past.calls
            or (kept.parent != 0 and kept.parent not in past.calls)
            or (kept.parent == 0 and past.root is not None)
            or kept.seq != len(past.under.get((kept.parent, kept.digest), {}))
        ):
            raise ValueError("a call no run makes")
        past.calls[kept.id] = kept
        past.under.setdefault((kept.parent, kept.digest), {})[kept.seq] = kept.id
        if kept.parent == 0 and past.root is None:
            past.root = kept.id
        return
    if kind not in _AFTER:
        raise ValueError("a record of no kind a run writes down")
    kept = past.calls.get(_number(said["id"], least=1))
    if kept is None:
        if strict:
            raise ValueError("a record of a call never made")
        return
    if kind == "set":
        kept.state[_text(said["key"])] = said["value"]
    elif kind == "del":
        kept.state.pop(_text(said["key"]), None)
    elif kind == "end":
        ok = said.get("ok", True)
        if type(ok) is not bool:
            raise TypeError(f"{reprlib.repr(ok)} is no truth value")
        kept.ended = ok
    else:
        for name in _NOTED[kind]:
            if name in said and said[name] is not None:
                _text(said[name])
        kept.extra.append(said)


#: The kinds of record that follow a call's, of a call written down before them.
_AFTER = ("set", "del", "end", "session", "tmp")

#: What a session's and a temporary directory's records say, each text, or null where a run
#: had none to say: kept as they are, for what picks the run up to read.
_NOTED = {
    "session": ("role", "harness", "model", "session"),
    "tmp": ("env", "kind", "name", "chain", "workdir"),
}


def _number(said: object, *, least: int = 0) -> int:
    """An id or a count as a record writes one: an integer, never a boolean, nor below `least`.

    Raises:
      TypeError: For anything but an integer.
      ValueError: For one below `least`.
    """
    if isinstance(said, bool) or not isinstance(said, int):
        raise TypeError(f"{reprlib.repr(said)} is no integer")
    if said < least:
        raise ValueError(f"{said} is below {least}")
    return said


def _text(said: object) -> str:
    """A digest, a ref or a key as a record writes one.

    Raises:
      TypeError: For anything but a string.
    """
    if not isinstance(said, str):
        raise TypeError(f"{reprlib.repr(said)} is no string")
    return said


def replayable(journal: bytes) -> Past:
    """A journal a run picking it up goes on from, replayed as the engine replays it, strictly.

    Every line but a last one a killed run cut short is a record replay takes, the first of
    them the header of a version this reads: what a run going on from it compacts and
    replays, never one it would pass over and start afresh from. One with no line at all saved
    nothing, as one with no flow call in it did.

    Args:
      journal: The journal, as read.

    Returns:
      What it holds: no call at the top (`root` None) for a run that saved no progress.

    Raises:
      ValueError: Saying what is wrong with it.
    """
    records, whole = framed(journal)
    if not whole:
        raise ValueError("a line is not a record")
    if not records:
        return Past()
    first = records[0]
    if first != HEADER or type(first["v"]) is not int:
        raise ValueError(f"it does not begin as a journal of version {VERSION} does")
    return replayed(records[1:], strict=True)
