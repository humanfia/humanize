"""The sessions opencode and mimocode keep, listed for a chat to carry one on.

Both keep every session as a row of one database under their home rather than as a log of its
own, so a workspace's sessions are rows of `session` or `session_v2`, opened read-only,
each row a :class:`~hmz.model.agents.Found`. What a chat lists of them is the ones no
other session started -- a sub-agent's is its parent's -- and what each is called, when it
began and was last written, where it worked and the model it last ran on. Reading one whole,
to be shown, is the trace's reader's (:mod:`.opencode_rows`).
"""

from __future__ import annotations

import datetime
import json
from contextlib import closing
from typing import TYPE_CHECKING

from hmz.harnessdrivers.builtin.opencode.opencode_rows import (
    open_readonly,
    session_rows,
)
from hmz.harnessdrivers.engine import mapping, reached
from hmz.model.agents import Found

if TYPE_CHECKING:
    from pathlib import Path

#: How long a title is, at most.
_TITLE = 240


def _moment(seconds: float) -> str:
    return datetime.datetime.fromtimestamp(seconds, datetime.UTC).isoformat()


def listed(harness: str, store: Path) -> list[Found]:
    """Every session opencode or mimocode keeps in its database that no other one started."""
    found: list[Found] = []
    # Unlike collect, adoption receives the home as configured, links and all.
    path = store.parent.resolve() / store.name
    if not reached(path):
        return []
    # What fails past here is raised: the caller keeps what this returns until the store is
    # next written, and a store that was busy once is not an empty one.
    with closing(open_readonly(path)) as connection:
        v2, rows = session_rows(connection)
    for row in rows:
        # By name, each where it is there: the fork dropped columns the original keeps.
        held = {name: row[name] for name in row.keys()}  # noqa: SIM118 -- a Row is no mapping
        try:
            began, updated = (
                _moment(float(held[name]) / 1000)
                for name in ("time_created", "time_updated")
            )
            model = mapping(json.loads(held.get("model") or "null")).get(
                "id" if v2 else "modelID"
            )
        except (KeyError, TypeError, ValueError):
            continue
        if held.get("parent_id") or not isinstance(held.get("directory"), str):
            continue
        found.append(
            Found(
                harness=harness,
                ident=str(held["id"]),
                title=str(held.get("title") or "").strip().partition("\n")[0][:_TITLE],
                began=began,
                updated=updated,
                cwd=held["directory"],
                model=model if isinstance(model, str) else "",
                log=store,
            )
        )
    return found
