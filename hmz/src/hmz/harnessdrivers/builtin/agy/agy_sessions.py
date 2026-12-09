"""The conversations a person had of Antigravity, as a chat lists them: its driver's `stored`.

Every conversation is a row of the summaries database Antigravity keeps under its home, beside
its own database under `conversations/`; listing a workspace's is one query of the first,
opened read-only. Moved here from :mod:`hmz.runtime.doing.adopting`, whose `_STORED` entry it
was, which still caches what this reads and asks it only once the database has been written.
"""

from __future__ import annotations

import datetime
import json
import sqlite3
import urllib.parse
from typing import TYPE_CHECKING, Any, NamedTuple, cast

from .agy_traces import CONVERSATIONS, SUMMARIES

if TYPE_CHECKING:
    from pathlib import Path

__all__ = ["SUMMARIES", "Summarised", "summarised"]

#: How long a title is, at most: as long as any other harness's session's.
_TITLE = 240


class Summarised(NamedTuple):
    """One conversation, with every field `hmz.runtime.doing.adopting.Found` is made of.

    Attributes:
      harness: The CLI that had it.
      ident: What that CLI calls it.
      title: The first line it was told, or "" where nothing says one.
      began: When its database was last written: nothing says when it began.
      updated: The same.
      cwd: Where it worked: one workspace of those it names.
      model: Nothing: the summary names none.
      log: Its database.
    """

    harness: str
    ident: str
    title: str
    began: str
    updated: str
    cwd: str
    model: str
    log: Path


def _moment(seconds: float) -> str:
    return datetime.datetime.fromtimestamp(seconds, datetime.UTC).isoformat()


def _queried(store: Path, query: str) -> list[sqlite3.Row]:
    """What one query answers of a database that is its harness's own: only ever read."""
    connection = sqlite3.connect(f"{store.as_uri()}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        return list(connection.execute(query))
    finally:
        connection.close()


def summarised(harness: str, store: Path) -> list[Summarised]:
    """Every conversation Antigravity summarises that no other one started, per workspace."""
    found: list[Summarised] = []
    for row in _queried(
        store,
        "select * from conversation_summaries where parent_conversation_id = ''",
    ):
        log = store.parent / CONVERSATIONS / f"{row['conversation_id']}.db"
        # Titled by what it was first told, where the CLI gave it no title of its own.
        told = str(row["title"] or ("preview" in row.keys() and row["preview"]) or "")  # noqa: SIM118 -- a Row is no mapping
        try:
            written = _moment(log.stat().st_mtime)
            uris: object = json.loads(row["workspace_uris"])
        except (OSError, TypeError, ValueError):
            continue
        found += [
            Summarised(
                harness=harness,
                ident=str(row["conversation_id"]),
                title=told.strip().partition("\n")[0][:_TITLE],
                began=written,
                updated=written,
                cwd=urllib.parse.unquote(urllib.parse.urlsplit(str(uri)).path),
                model="",
                log=log,
            )
            for uri in cast("list[Any]", uris if isinstance(uris, list) else [])
        ]
    return found
