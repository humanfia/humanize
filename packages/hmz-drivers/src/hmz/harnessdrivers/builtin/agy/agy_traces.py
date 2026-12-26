"""Antigravity's driver's reader of its conversations, which are protobuf in a database apiece.

A directory of `conversations/<id>.db`, one SQLite file per conversation, whose
`steps` table holds a row per step with its `metadata` as a protobuf message --
and no schema anywhere on this machine to read that message against. So it is
read by field number, which is the half of the wire format that describes itself;
:data:`hmz.harnessdrivers.engine.wire` is that reading, and what the numbers
mean is worked out here. Checked against `agy` built on go1.28, over the 21
conversations on the machine this was written against.

Which workspace a conversation belongs to is not in the conversation. It is in
`cache/last_conversations.json`, a map of workspace path to the last conversation
opened there, and `conversation_summaries.db` beside it carries the title, the
step count and which conversation a nested one hangs from.

What a step cost is field 9 of its metadata, and the numbers under it were read
off the corpus rather than off a schema:

* `2` is the prompt and `5` the part of it that was cached -- a step with a cache
  hit has `2` down by what `5` is up, so the cached read sits *beside* what was
  read rather than inside it, and both are counted.
* `3` is what was written, and is exactly `9 + 10` on every step here that has
  both -- the thinking and the answer -- so it is the whole of the output and
  needs nothing added to it.
* `1` is a stable 1300-1320 whatever the conversation, which is the tool schemas
  the model is handed every step. Counted as input, since that is what it is.

They are given names here and handed on under those, because a caller pricing a
turn cannot be asked to know that field 3 of an unnamed message is the output.

Field 11 of that message is the id of the response, and field 7 is no model --
agy 1.5 writes an opaque `bot-<uuid>` there. The model is in the `gen_metadata`
table, a row per model call, whose `data` keeps a copy of the call's usage
message at 1.4 and the model at 1.19; a step finds its model by joining its
response id on 1.4.11, and is left without one where nothing joins.
"""

from __future__ import annotations

import json
import os
import sqlite3
from typing import TYPE_CHECKING, Any, cast

from hmz.harnessdrivers.engine import (
    Action,
    Session,
    opened,
    reached,
    summarize,
    title_of,
    truncate,
    wanted,
)
from hmz.harnessdrivers.engine import wire as _wire

if TYPE_CHECKING:
    import pathlib

#: Where the conversations are, under Antigravity's home.
CONVERSATIONS = "conversations"

#: What says which workspace a conversation was opened in, and what says the rest.
_OPENED = "cache/last_conversations.json"
SUMMARIES = "conversation_summaries.db"

#: Field 9 of a step's metadata, by the names the corpus says they hold.
_COUNTS = {
    1: "toolPromptTokens",
    2: "promptTokens",
    3: "outputTokens",
    5: "cachedTokens",
    9: "thoughtsTokens",
    10: "answerTokens",
}

#: Where that message keeps the id of the answer.
_RESPONSE = 11

#: Where a `gen_metadata` row keeps its call (field 1), the call's usage message
#: (field 4 of that) and the model that answered it (field 19 of that).
_CALL, _CALL_USAGE, _CALL_MODEL = 1, 4, 19

#: Where a step keeps when it began and when it was last written to.
_BEGAN, _ENDED = 1, 6

#: Where a step's payload keeps what the person said (a step of the person's turn), and what
#: the model said back (a step of the model's), as message and field.
_SAID, _ANSWERED = (19, 2), (20, 1)

#: The columns of a step read by every build of agy.
_STEP = ("idx", "step_type", "status", "metadata")


def collect(
    home: pathlib.Path,
    workspace: pathlib.Path | None,
    sessions: tuple[str, ...] | None,
    window: tuple[float, float],
) -> list[Session]:
    """Collects the Antigravity conversations asked for.

    Args:
        home: Antigravity's own directory, which holds the conversations.
        workspace: Absolute path of the workspace to collect trajectories for,
            or None to search every workspace.
        sessions: Session ids to keep, or None to keep every session.
        window: Inclusive epoch second bounds used to cut off records.

    Returns:
        One session per conversation, with a nested one hung off its parent.
    """
    folder = home / CONVERSATIONS
    if not folder.is_dir():
        return []
    last = _opened(home)
    summaries = _summaries(home)
    kept = None if workspace is None else last.get(str(workspace))
    collected: list[Session] = []
    for path in sorted(folder.glob("*.db")):
        ident = path.stem
        if not wanted(sessions, f"agy:{ident}"):
            continue
        # The map says which conversation a workspace last opened, so a
        # workspace asked for keeps that one and nothing else. A conversation
        # no workspace claims is nobody's, and is left out of a narrowed trace
        # rather than handed to whichever workspace asked.
        if workspace is not None and ident != kept:
            continue
        actions = _actions(path, window)
        held = summaries.get(ident, {})
        title = str(held.get("title") or "")
        parent = str(held.get("parent_conversation_id") or "")
        collected.append(
            Session(
                key=f"agy:{ident}",
                backend="agy",
                ident=ident,
                label="main" if not parent else "subagent",
                title=f"{ident[:8]} · {summarize(title, 60)}"
                if title
                else title_of(ident[:8], actions),
                parent=f"agy:{parent}" if parent else None,
                args=_args(path, held, actions),
                actions=actions,
            )
        )
    held = {one.key for one in collected}
    for one in collected:
        if one.parent not in held:
            one.parent = None
    return collected


def _args(
    path: pathlib.Path, summary: dict[str, Any], actions: list[Action]
) -> dict[str, Any]:
    """What the conversation says about itself, as a session banner shows it."""
    args: dict[str, Any] = {"log": str(path)}
    for name in ("project_id", "agent_name", "preview"):
        if summary.get(name):
            args[name] = summary[name]
    model = next(
        (
            action.args["model"]
            for action in actions
            if action.category == "llm" and action.args.get("model")
        ),
        None,
    )
    if model:
        args["model"] = model
    return args


def _opened(home: pathlib.Path) -> dict[str, str]:
    """Which conversation each workspace last opened, as the cache writes it."""
    try:
        with os.fdopen(opened(home / _OPENED), encoding="utf-8") as said:
            held = json.loads(said.read())
    except (OSError, ValueError):
        return {}
    if not isinstance(held, dict):
        return {}
    table = cast("dict[Any, Any]", held)
    return {str(where): str(which) for where, which in table.items()}


def _summaries(home: pathlib.Path) -> dict[str, dict[str, Any]]:
    """What the summaries database says about each conversation, or nothing at all."""
    path = home / SUMMARIES
    if not reached(path):
        return {}
    try:
        connection = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
    except sqlite3.Error:
        return {}
    connection.row_factory = sqlite3.Row
    try:
        return {
            str(row["conversation_id"]): dict(row)
            for row in connection.execute("select * from conversation_summaries")
        }
    except sqlite3.Error:
        return {}
    finally:
        connection.close()


def _actions(path: pathlib.Path, window: tuple[float, float]) -> list[Action]:
    """One slice per step of a conversation, in the order the steps were taken."""
    if not reached(path):
        return []  # no conversation of this home's: a link left among them
    try:
        connection = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
    except sqlite3.Error:
        return []
    # By name: a build of agy that keeps no payload has steps that say no words.
    connection.row_factory = sqlite3.Row
    try:
        rows = list(connection.execute("select * from steps order by idx"))
        models = _models(connection)
    except sqlite3.Error:
        return []
    finally:
        connection.close()

    actions: list[Action] = []
    for row in rows:
        idx, kind, status, held = (row[name] for name in _STEP)
        payload = row["step_payload"] if "step_payload" in row.keys() else None  # noqa: SIM118 -- a Row is no mapping
        if not isinstance(held, (bytes, bytearray)):
            continue
        metadata = bytes(held)
        began = _wire.moment(metadata, _BEGAN)
        if began is None or not window[0] <= began <= window[1]:
            continue
        ended = _wire.moment(metadata, _ENDED) or began
        usage = _wire.message(metadata, 9)
        said, answered = (
            _wire.text(_wire.message(bytes(payload), message) or b"", field)
            if isinstance(payload, (bytes, bytearray))
            else ""
            for message, field in (_SAID, _ANSWERED)
        )
        if said:
            actions.append(
                Action(
                    f"turn: {summarize(said)}",
                    "turn",
                    began,
                    max(began, ended),
                    {"prompt": truncate(said)},
                )
            )
            continue
        if usage is None:
            # A step that ran no model -- the person's own turn, a tool coming
            # back -- is an event rather than a call, and is not billed.
            actions.append(
                Action(
                    f"step {idx}",
                    "event",
                    began,
                    max(began, ended),
                    {"step_type": kind, "status": status},
                )
            )
            continue
        counted = _wire.numbers(usage)
        response = _wire.text(usage, _RESPONSE)
        actions.append(
            Action(
                "think",
                "llm",
                began,
                max(began, ended),
                truncate(
                    {
                        "model": models.get(response, ""),
                        "response": response,
                        "usage": {
                            name: counted[number]
                            for number, name in _COUNTS.items()
                            if number in counted
                        },
                        "step_type": kind,
                    }
                ),
            )
        )
        if answered:
            actions.append(
                Action(
                    f"say: {summarize(answered)}",
                    "message",
                    max(began, ended),
                    max(began, ended),
                    {"text": truncate(answered)},
                )
            )
    return actions


def _models(connection: sqlite3.Connection) -> dict[str, str]:
    """The model of each response id, as the conversation's `gen_metadata` names it."""
    try:
        rows = connection.execute("select data from gen_metadata")
    except sqlite3.Error:
        # A build of agy that keeps no such table names no model.
        return {}
    models: dict[str, str] = {}
    for (data,) in rows:
        if not isinstance(data, (bytes, bytearray)):
            continue
        call = _wire.message(bytes(data), _CALL) or b""
        response = _wire.text(_wire.message(call, _CALL_USAGE) or b"", _RESPONSE)
        model = _wire.text(call, _CALL_MODEL)
        if response and model:
            models[response] = model
    return models
