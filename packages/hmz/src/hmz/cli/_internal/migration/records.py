"""The records of an earlier release's runs and chats, as a migration reads and ends them."""

from __future__ import annotations

import json
import os
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping
    from pathlib import Path

__all__ = [
    "CHAT",
    "CHATTED",
    "FLOW",
    "JOURNAL",
    "MIGRATED",
    "appended",
    "began_record",
    "kind_of",
    "synced",
]

#: The kind of an epic a flow runs, and of every epic whose record says no kind.
FLOW = "flow"

#: The kind of every chat's record, and of the epic an earlier Humanize wrote for a chat, which
#: `hmz migrate` copies among the chats.
CHAT = "chat"

#: The file an epic's own record is written to, inside the epic's directory.
JOURNAL = "epic.jsonl"

#: The file a chat's record is written to, inside the chat's directory.
CHATTED = "chat.jsonl"

#: The event `hmz migrate` writes at the end of a run it copied as history, which is never
#: picked up again.
MIGRATED = "migrated"


def began_record(lines: Iterable[str]) -> dict[str, Any] | None:
    """Read the first beginning in a run journal."""
    for line in lines:
        try:
            said: object = json.loads(line)
        except ValueError:
            continue
        if isinstance(said, dict):
            began = cast("dict[str, Any]", said)
            if began.get("event") == "began":
                return began
    return None


def kind_of(began: Mapping[str, Any]) -> str:
    """The kind of an epic, off its `began`: as it says, or as one that says none is read.

    One that says none was written before an epic had a kind, when a chat was the flow `chat`.
    """
    kind = began.get("kind")
    if kind in (FLOW, CHAT):
        return str(kind)
    return CHAT if kind is None and began.get("flow") == CHAT else FLOW


def appended(at: Path, said: Mapping[str, Any]) -> None:
    """Appends one line to a record, whole, after a line of its own.

    Where the record ends partway through a line -- what a process killed while writing it
    left -- that is cut off, as nothing else writes the record.

    Args:
      at: The record, which is there already: one gone is not made anew of that one line.
      said: What the line says.

    Raises:
      OSError: If there is no such record, or it cannot be written.
    """
    line = (json.dumps(said) + "\n").encode()
    held = os.open(at, os.O_RDWR | os.O_APPEND)
    try:
        end = os.lseek(held, 0, os.SEEK_END)
        if end and os.pread(held, 1, end - 1) != b"\n":
            os.ftruncate(held, at.read_bytes().rfind(b"\n") + 1)
        while line:
            line = line[os.write(held, line) :]
    finally:
        os.close(held)


def synced(at: Path) -> None:
    """Makes what a file holds last a crash.

    Raises:
      OSError: Where it cannot be synced.
    """
    held = os.open(at, os.O_RDONLY)
    try:
        os.fsync(held)
    finally:
        os.close(held)
