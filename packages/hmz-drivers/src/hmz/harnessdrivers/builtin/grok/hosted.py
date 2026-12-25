"""Grok Build's sessions on its daemon route, read into a trace.

Grok Build 2.0 (the `unified` channel) runs its turns in a background service -- the daemon
route -- and keeps what that service did somewhere else than the shell route's
`sessions/<workspace>/<id>/updates.jsonl` (:mod:`.reader`): a directory per session under
`agent-host/sessions/<id>/`, named by the id alone, holding

- `meta.json`, which says which workspace it worked in (`workspacePaths`), when it opened and
  last changed, its title, and `latestRootBlobIdHex` -- the conversation as it now stands;
- `session.sqlite`, a key-value store whose `cursorDiskKV` table holds every piece of the
  conversation as a content-addressed blob, `agentKv:blob:<sha256>`;
- `usage.json`, what each turn cost, by the id of the turn.

The blobs are of two kinds. The messages the model was sent are JSON, one a blob, in the
shape the AI SDK speaks -- `role` and a `content` of `text`, `reasoning`, `tool-call` and
`tool-result` parts -- and the person's own words in a user message wrapped in a
`<user_query>` tag, beside the reminders and the environment the service adds. Everything
else is protocol buffers with no schema to hand: the root blob lists the messages in order
(field 1) and the turns (field 8), and a turn's blob lists its prompt and its steps, each step
saying when it started and ended in epoch milliseconds. Only those fields are read, by their
numbers, and the wire format is walked by hand (:func:`_fields`); a blob that is not what they
say is a turn timed by the session's own moments rather than a session lost.

Checked against `grok 2.0.13 (c886b8920efa, public 1.0.104) [unified]`, on a turn and a
resumed one of the same session, over `grok -p` and `grok agent stdio` alike.
"""

from __future__ import annotations

import contextlib
import json
import os
import pathlib
import re
import sqlite3
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, cast

from hmz.harnessdrivers.engine import (
    Action,
    Session,
    label,
    mapping,
    opened,
    reached,
    summarize,
    text_of,
    title_of,
    truncate,
    wanted,
)

if TYPE_CHECKING:
    from collections.abc import Collection

__all__ = ["SESSIONS", "collect", "worked"]

#: Where under Grok Build's home the daemon route keeps a directory per session.
SESSIONS = "agent-host/sessions"

#: The tag the person's own words are wrapped in, inside a user message.
_QUERY = ("<user_query>", "</user_query>")

#: How much of a session id names it, as :mod:`.reader` shortens one.
_SHORT = 18


@dataclass
class _Turn:
    """What a turn's own blob says of it, as far as it is read."""

    start: float | None = None
    end: float | None = None
    prompt: str = ""
    #: When each tool call ran, by its id.
    tools: dict[str, tuple[float, float]] = field(
        default_factory=dict[str, tuple[float, float]]
    )
    #: When each answer in words was given, in order.
    texts: list[tuple[float, float]] = field(default_factory=list[tuple[float, float]])
    #: The ids each tool call's record names, by the call: a sub-agent's session among them.
    named: dict[str, set[str]] = field(default_factory=dict[str, set[str]])


#: An id as Grok Build mints a session's, inside whatever bytes it is written into.
_ID = re.compile(rb"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")

#: The bit a varint's byte has set while more bytes of it follow.
_MORE = 0x80

#: The protocol-buffer wire types: a varint, 64-bit, length-delimited and 32-bit.
_VARINT, _I64, _LEN, _I32 = 0, 1, 2, 5

#: How long a blob's key is: a SHA-256 digest, which names a blob in the session's store.
_DIGEST = 32

#: The field of a turn record that holds one step's blob key.
_STEP = 2


def collect(
    home: pathlib.Path,
    workspace: pathlib.Path | None,
    sessions: tuple[str, ...] | None,
    window: tuple[float, float],
) -> list[Session]:
    """Collects the sessions the daemon route kept under one Grok Build home.

    Args:
        home: Grok Build home directory.
        workspace: Absolute path of the workspace to collect trajectories for,
            or None to search every workspace.
        sessions: Session ids to keep, or None to keep every session. A kept
            session pulls in the sub-agents it spawned.
        window: Inclusive epoch second bounds used to cut off records.

    Returns:
        One session per session directory, each sub-agent's spawn naming it.
    """
    metas = {meta.parent.name: meta for meta in (home / SESSIONS).glob("*/meta.json")}
    read: dict[str, tuple[dict[str, Any], list[Action], dict[str, Any]]] = {}
    frontier: set[str] = set()
    for ident, meta in metas.items():
        if not wanted(sessions, f"grok:{ident}"):
            continue
        said = _json(meta)
        if workspace is not None and pathlib.Path(worked(said)) != workspace:
            continue
        frontier.add(ident)
    # A sub-agent is a session of its own, and only its parent's record says it is one: the
    # sub-agents of a kept session are reached by parsing outwards from it.
    while frontier:
        for ident in sorted(frontier):
            said = _json(metas[ident])
            read[ident] = (said, *_parse(metas[ident].parent, said, window, metas))
        frontier = {
            str(action.spawn).removeprefix("grok:")
            for ident in frontier
            for action in read[ident][1]
            if action.spawn
        } & (metas.keys() - read.keys())
    return [
        Session(
            key=f"grok:{ident}",
            backend="grok",
            ident=ident,
            label="main",
            title=title_of(ident[:_SHORT], actions),
            args={
                "log": str(metas[ident].parent / "session.sqlite"),
                "cwd": worked(said),
                **info,
            },
            actions=actions,
        )
        for ident, (said, actions, info) in sorted(read.items())
    ]


def worked(meta: dict[str, Any]) -> str:
    """Where a session worked, as its `meta.json` says, or "" where it says nowhere.

    Args:
        meta: The `meta.json`, as read.

    Returns:
        The first of its workspace paths, which is the one it was opened in.
    """
    paths = meta.get("workspacePaths")
    if isinstance(paths, list) and paths:
        first = cast("list[Any]", paths)[0]
        if isinstance(first, str):
            return first
    return ""


def _json(path: pathlib.Path) -> dict[str, Any]:
    """A JSON object read off a file, or an empty one for a file that holds none.

    Read through no link: a link left among a session's files is none of them.
    """
    try:
        with os.fdopen(opened(path), encoding="utf-8") as said:
            loaded: object = json.loads(said.read())
    except (OSError, ValueError):
        return {}
    return mapping(loaded)


def _blobs(path: pathlib.Path) -> dict[str, bytes]:
    """Every blob of a session's store, by its id, read without writing anything.

    A store the daemon holds open has its write-ahead log beside it, and is opened read-only
    so that what is in that log is read too. One with none has nothing to wait for -- the
    daemon checkpoints it as it lets go -- and is opened as immutable, which reads it without
    making the files a read-only open of a write-ahead store would make beside it. Nothing at
    all from one that is no regular file reached through no link: a link left there is no
    session's store.
    """
    if not reached(path):
        return {}
    held = path.with_name(f"{path.name}-wal").exists()
    for query in ("mode=ro", "immutable=1") if held else ("immutable=1",):
        try:
            with contextlib.closing(
                sqlite3.connect(f"{path.as_uri()}?{query}", uri=True)
            ) as store:
                rows = store.execute(
                    "SELECT key, value FROM cursorDiskKV WHERE key LIKE 'agentKv:blob:%'"
                ).fetchall()
        except (sqlite3.Error, ValueError):
            continue
        return {
            str(key).rpartition(":")[2]: (
                value.encode() if isinstance(value, str) else bytes(value)
            )
            for key, value in rows
            if isinstance(value, (bytes, str))
        }
    return {}


def _varint(data: bytes, at: int) -> tuple[int, int]:
    """One base-128 varint, and where the next field starts."""
    value = shift = 0
    while True:
        if at >= len(data):
            raise ValueError("a varint runs past the end")
        byte = data[at]
        at += 1
        value |= (byte & 0x7F) << shift
        shift += 7
        if byte < _MORE:
            return value, at


def _fields(data: bytes) -> list[tuple[int, int | bytes]]:
    """The fields of one protocol-buffer message, as `(number, value)`, in order.

    A varint is an int, and a length-delimited field its bytes; the fixed-width ones are
    skipped, nothing read here being one of them.

    Raises:
        ValueError: For bytes that are not a message.
    """
    held: list[tuple[int, int | bytes]] = []
    at = 0
    while at < len(data):
        tag, at = _varint(data, at)
        number, wire = tag >> 3, tag & 7
        if wire == _VARINT:
            value, at = _varint(data, at)
            held.append((number, value))
        elif wire == _LEN:
            size, at = _varint(data, at)
            if at + size > len(data):
                raise ValueError("a field runs past the end")
            held.append((number, data[at : at + size]))
            at += size
        elif wire == _I64:
            at += 8
        elif wire == _I32:
            at += 4
        else:
            raise ValueError(f"wire type {wire}")
    if at != len(data):
        raise ValueError("a field runs past the end")
    return held


def _message(data: bytes) -> list[tuple[int, int | bytes]]:
    """:func:`_fields`, or nothing for bytes that are not a message."""
    try:
        return _fields(data)
    except ValueError:
        return []


def _refs(data: bytes, number: int) -> list[str]:
    """The blob ids a message's field holds, in order."""
    return [
        value.hex()
        for at, value in _message(data)
        if at == number and isinstance(value, bytes) and len(value) == _DIGEST
    ]


def _first(held: list[tuple[int, int | bytes]], number: int) -> int | bytes | None:
    return next((value for at, value in held if at == number), None)


def _ms(value: int | bytes | None) -> float | None:
    """A moment in epoch milliseconds, as epoch seconds; None for anything else."""
    return value / 1000.0 if isinstance(value, int) and value > 0 else None


def _turn(blobs: dict[str, bytes], ref: str) -> tuple[str, _Turn]:
    """One turn's blob, read as its id and what it says of itself.

    Returns:
        The turn's id -- the `requestId` its user message carries -- or "" where it says
        none, and its moments.
    """
    turn = _Turn()
    body = _first(_message(blobs.get(ref, b"")), 1)
    held = _message(body) if isinstance(body, bytes) else []
    ident = _first(held, 3)
    timed = _first(held, 17)
    if isinstance(timed, bytes):
        span = _message(timed)
        turn.start, turn.end = _ms(_first(span, 3)), _ms(_first(span, 4))
    prompt = _first(held, 1)
    if isinstance(prompt, bytes) and len(prompt) == _DIGEST:
        asked = _message(blobs.get(prompt.hex(), b""))
        words = _first(asked, 1)
        if isinstance(words, bytes):
            turn.prompt = words.decode("utf-8", "replace")
        turn.start = turn.start or _ms(_first(asked, 25))
    for at, step in held:
        if at != _STEP or not isinstance(step, bytes) or len(step) != _DIGEST:
            continue
        said = _message(blobs.get(step.hex(), b""))
        # A tool call: its id, and when it started and ended.
        called = _first(said, 2)
        if isinstance(called, bytes):
            inner = _message(called)
            marked = _first(inner, 57)
            began, ended = _ms(_first(inner, 59)), _ms(_first(inner, 60))
            if isinstance(marked, bytes):
                call = marked.decode("utf-8", "replace")
                if began is not None:
                    turn.tools[call] = (began, ended or began)
                turn.named[call] = {one.decode() for one in _ID.findall(called)}
            continue
        # An answer in words: its text, and when it started and ended.
        spoke = _first(said, 1)
        if isinstance(spoke, bytes):
            inner = _message(spoke)
            began, ended = _ms(_first(inner, 2)), _ms(_first(inner, 3))
            if began is not None:
                turn.texts.append((began, ended or began))
    return (ident.decode("utf-8", "replace") if isinstance(ident, bytes) else ""), turn


def _query(content: Any) -> str | None:
    """The person's own words in a user message, or None for one the service wrote."""
    text = text_of(content)
    opened, closed = _QUERY
    start = text.find(opened)
    if start < 0:
        return None
    body = text[start + len(opened) :]
    return body.split(closed, 1)[0].strip()


def _parse(
    folder: pathlib.Path,
    meta: dict[str, Any],
    window: tuple[float, float],
    known: Collection[str] = (),
) -> tuple[list[Action], dict[str, Any]]:
    """Turns one session directory into turn, reasoning, tool and message slices.

    Args:
        folder: The session's directory.
        meta: Its `meta.json`, as read.
        window: Inclusive epoch second bounds used to cut off records.
        known: The ids of every session beside it, which is how the record of a tool call
            that started a sub-agent is told from one that merely mentions an id.

    Returns:
        The slices, and what the session says about itself as a whole.
    """
    blobs = _blobs(folder / "session.sqlite")
    root = blobs.get(str(meta.get("latestRootBlobIdHex") or ""), b"")
    # A turn that names no id of its own is one no message can be matched to.
    turns = {
        ident: turn
        for ident, turn in (_turn(blobs, ref) for ref in _refs(root, 8))
        if ident
    }
    # What each turn cost, by the turn's id, as the service added it up.
    listed = _json(folder / "usage.json").get("turns")
    spent: dict[str, dict[str, Any]] = {}
    for one in cast("list[Any]", listed) if isinstance(listed, list) else []:
        counted = mapping(one)
        if counted.get("turnId"):
            spent[str(counted["turnId"])] = counted
    opened = _ms(meta.get("createdAtMs")) or 0.0
    closed = _ms(meta.get("updatedAtMs")) or opened

    actions: list[Action] = []
    info: dict[str, Any] = {}
    pending: dict[str, Action] = {}
    turn: Action | None = None
    timed = _Turn()
    cursor = opened

    def close() -> None:
        if turn is not None:
            turn.end = max(turn.end, cursor)
            if window[0] <= turn.start <= window[1]:
                actions.append(turn)

    def keep(action: Action) -> None:
        if window[0] <= action.start <= window[1]:
            actions.append(action)

    for ref in _refs(root, 1):
        try:
            loaded: object = json.loads(blobs.get(ref, b""))
        except ValueError:
            continue
        message = mapping(loaded)
        role = message.get("role")
        content = message.get("content")
        if role == "user":
            asked = _query(content)
            if asked is None:
                continue  # the environment, a reminder: nothing the person said
            close()
            ident = str(
                mapping(mapping(message.get("providerOptions")).get("cursor")).get(
                    "requestId"
                )
                or ""
            )
            timed = turns.get(ident) if ident else None
            timed = timed or _Turn()
            began = timed.start or cursor
            cursor = max(cursor, began)
            counted = spent.get(ident, {})
            model = counted.get("primaryModelId")
            if info.get("model") is None and isinstance(model, str):
                info["model"] = model
            turn = Action(
                f"turn: {summarize(timed.prompt or asked)}",
                "turn",
                began,
                timed.end or began,
                {"prompt": truncate(timed.prompt or asked)},
            )
            if ident:
                turn.args["turn_id"] = ident
            if counted:
                turn.args["usage"] = truncate(counted)
            continue
        parts = (
            cast("list[Any]", content)
            if isinstance(content, list)
            else [{"type": "text", "text": content}]
        )
        for part in parts:
            said = mapping(part)
            kind = said.get("type")
            if role == "assistant" and kind == "text":
                body = text_of(said.get("text"))
                if not body:
                    continue
                began, ended = timed.texts.pop(0) if timed.texts else (cursor, cursor)
                keep(
                    Action(
                        f"say: {summarize(body)}",
                        "message",
                        began,
                        ended,
                        {"text": truncate(body)},
                    )
                )
                cursor = max(cursor, ended)
            elif role == "assistant" and kind == "reasoning":
                body = text_of(said.get("text"))
                if body:
                    keep(
                        Action(
                            f"think: {summarize(body)}",
                            "llm",
                            cursor,
                            cursor,
                            {"thinking": truncate(body)},
                        )
                    )
            elif role == "assistant" and kind == "tool-call":
                marked = str(said.get("toolCallId") or "")
                name = str(said.get("toolName") or "tool")
                began, ended = timed.tools.get(marked, (cursor, cursor))
                given = mapping(said.get("args"))
                # The session a call started, where it started one: the only id its record
                # names that is a session of this home other than this one.
                child = next(
                    (
                        one
                        for one in sorted(timed.named.get(marked, ()))
                        if one in known and one != folder.name
                    ),
                    None,
                )
                call = Action(
                    label(name, said.get("args")),
                    "tool",
                    began,
                    ended,
                    {"tool": name, "input": truncate(said.get("args"))},
                    f"grok:{child}" if child else None,
                )
                # What a sub-agent is labelled by, as the shell route's spawn says it.
                for key in ("subagent_type", "description"):
                    if isinstance(given.get(key), str):
                        call.args[key] = given[key]
                if marked:
                    pending[marked] = call
                keep(call)
                cursor = max(cursor, ended)
            elif role == "tool" and kind == "tool-result":
                call = pending.get(str(said.get("toolCallId") or ""))
                if call is None:
                    continue
                result = mapping(
                    mapping(mapping(message.get("providerOptions")).get("cursor")).get(
                        "highLevelToolCallResult"
                    )
                )
                call.args["output"] = truncate(text_of(said.get("result")))
                call.args["error"] = bool(result.get("isError"))
    if turn is not None:
        cursor = max(cursor, closed if turn.end <= turn.start else turn.end)
    close()
    actions.sort(key=lambda action: action.start)
    title = meta.get("title")
    if isinstance(title, str) and title:
        info["summary"] = title
    return actions, {key: value for key, value in info.items() if value is not None}
