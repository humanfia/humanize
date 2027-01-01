"""The sessions a person had of a harness in a workspace, read off its own home.

Each is found by where its CLI lays it out and read only at its head and its tail, so that
listing a workspace's costs a bounded read a session and never a transcript. Those a harness
keeps as the rows of a database, or in files its driver reads with them, are listed as its
driver reads them. Nothing here writes.
"""

from __future__ import annotations

import datetime
import json
import logging
import os
import re
import sqlite3
import urllib.parse
from typing import TYPE_CHECKING, Any, cast

from hmz.drivers._internal.model.agents import Found
from hmz.drivers.tracing.session import mapping

if TYPE_CHECKING:
    from collections.abc import Collection, Iterator
    from pathlib import Path

    from hmz.harnessdrivers._engine.harnessed import Adoption

__all__ = ["listed"]

_log = logging.getLogger(__name__)

#: How much of a log is read at its head, and at its tail.
_READ = 128 * 1024
#: How long a title is, at most.
_TITLE = 240

_CWD = re.compile(r'"cwd"\s*:\s*("(?:[^"\\]|\\.)*")')
_AT = re.compile(r'"timestamp"\s*:\s*"([^"]+)"')
_MODEL = re.compile(r'"model(?:Id|Alias)?"\s*:\s*"([^"<][^"]*)"')
#: A thread another one started or was cut from, as Codex and dsh say it on its first line.
_CHILD = re.compile(r'"(?:parent_thread_id|forked_from_id|parentSession)"\s*:\s*"')


def listed(
    harness: str, kept: Adoption, home: Path, workspace: Path
) -> list[dict[str, Any]]:
    """The sessions of one workspace, as `sessions.adopt.list` answers them.

    Args:
      harness: The harness, by its id.
      kept: Where its driver says it keeps them.
      home: The CLI's home.
      workspace: The workspace: a session of it says it as named, or as its links resolve.
    """
    # As it was named and as it resolves: a harness writes down whichever it was run under.
    spelled = {os.path.abspath(workspace), str(workspace.resolve())}  # noqa: PTH100
    try:
        found = list(_of(harness, kept, home, spelled))
    except (OSError, ValueError, sqlite3.Error) as why:
        # What cannot be read lists nothing, as a home nothing is in does.
        _log.warning("the sessions under %s could not be read: %s", home, why)
        return []
    return [_said(one) for one in found]


def _said(one: Found) -> dict[str, Any]:
    updated = _seconds(one.updated)
    began = _seconds(one.began)
    return {
        "ident": one.ident,
        "title": one.title,
        "began": began if began is not None else updated or 0.0,
        "updated": updated or 0.0,
        "cwd": one.cwd,
        "model": one.model,
        "log": os.path.abspath(one.log),  # noqa: PTH100
    }


def _seconds(moment: str) -> float | None:
    """A moment a harness wrote down, in epoch seconds; one with no zone is in UTC."""
    try:
        read = datetime.datetime.fromisoformat(moment)
    except ValueError:
        return None
    if read.tzinfo is None:
        read = read.replace(tzinfo=datetime.UTC)
    return read.timestamp()


def _plain(at: str) -> str:
    """A directory as Claude Code and Qwen Code name the one they keep its sessions in."""
    return re.sub(r"[^a-zA-Z0-9]", "-", at)


def _of(
    harness: str, kept: Adoption, home: Path, spelled: Collection[str]
) -> Iterator[Found]:
    if kept.stored is not None:
        database, rows = kept.stored
        store = home / database
        # A harness may keep its sessions in files beside the database or in place of it, and
        # one that keeps nothing here is not asked: opening a database could make it.
        beside = (path for glob in kept.logs for path in home.glob(glob))
        if not store.exists() and next(beside, None) is None:
            return
        held = cast("list[Found]", rows(harness, store) or [])
        # Once each, where a session says both spellings of the workspace.
        yield from {one.ident: one for one in held if one.cwd in spelled}.values()
        return
    ident, placed = kept.ident, kept.placed
    if ident is None:
        return
    logs = {
        path
        for glob in kept.logs
        for at in spelled
        for path in home.glob(
            glob.format(plain=_plain(at), quoted=urllib.parse.quote(at, safe=""))
        )
    }
    # A session logged more than once is its last log: dsh keeps one per format generation.
    for named, path in {ident(path): path for path in sorted(logs)}.items():
        worked = placed(home, named, path) if placed else ""
        if placed and worked not in spelled:
            continue
        one = _read(harness, named, path, worked)
        if one is not None and one.cwd in spelled:
            yield one


def _moment(seconds: float) -> str:
    return datetime.datetime.fromtimestamp(seconds, datetime.UTC).isoformat()


def _read(harness: str, ident: str, path: Path, worked: str) -> Found | None:
    """One session, read off the head and the tail of its log, or None for what is none."""
    try:
        stat = path.stat()
        with path.open("rb") as log:
            head = log.read(_READ).decode("utf-8", errors="replace")
            log.seek(max(stat.st_size - _READ, 0))
            tail = log.read(_READ).decode("utf-8", errors="replace")
    except OSError:
        return None
    cwd = _CWD.search(head)
    try:
        worked = worked or (str(json.loads(cwd[1])) if cwd else "")
    except ValueError:
        return None
    if not ident or not worked or _CHILD.search(head.partition("\n")[0]):
        return None
    written = _moment(stat.st_mtime)
    began = _AT.search(head)
    models = _MODEL.findall(tail) or _MODEL.findall(head)
    return Found(
        harness=harness,
        ident=ident,
        title=_title(head),
        began=began[1] if began else written,
        updated=written,
        cwd=worked,
        model=models[-1] if models else "",
        log=path,
    )


def _title(head: str) -> str:
    """The first line a session was told, off the head of its log, or ""."""
    for line in head.splitlines():
        try:
            record: object = json.loads(line)
        except ValueError:
            continue
        told = _told(mapping(record))
        first = next((one.strip() for one in told.splitlines() if one.strip()), "")
        # What a harness tells its own model ahead of the person -- the environment, a
        # command's output -- is written as a tag, and is nothing the person said.
        if first and not first.startswith("<"):
            return first[:_TITLE]
    return ""


def _told(record: dict[str, Any]) -> str:
    """What one record of a log says the person said, or "" for any other record."""
    if record.get("isMeta") or record.get("isSidechain"):
        return ""
    message = mapping(record.get("message"))
    payload = mapping(record.get("payload"))
    update = mapping(mapping(record.get("params")).get("update"))
    data = mapping(record.get("data"))
    content: object = None
    if record.get("type") == "user" or message.get("role") == "user":
        # Claude Code and pi under `content`, Qwen Code under `parts`.
        content = message.get("content", message.get("parts"))
        # MiniMax Code sends what was typed inside reminders of its own, and says where.
        span = mapping(message.get("canonicalTextRange"))
        if isinstance(content, str) and span:
            content = content[span.get("startOffset") : span.get("endOffset")]
    elif record.get("type") == "turn.prompt" and record.get("origin") == "user":
        content = record.get("input")  # Kimi Code
    elif record.get("type") == "user/message":  # dsh
        if mapping(data.get("source")).get("kind") == "user":
            content = data.get("content")
    elif payload.get("type") == "user_message":
        content = payload.get("message")
    elif mapping(payload.get("item")).get("type") == "UserMessage":
        content = mapping(payload.get("item")).get("content")
    elif update.get("sessionUpdate") == "user_message_chunk":
        content = update.get("content")
    if isinstance(content, str):
        return content
    blocks = cast("list[Any]", content if isinstance(content, list) else [content])
    return "\n".join(
        text for block in blocks if isinstance(text := mapping(block).get("text"), str)
    )
