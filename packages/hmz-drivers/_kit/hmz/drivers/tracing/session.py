"""In-memory model shared by every trajectory collector."""

from __future__ import annotations

import dataclasses
import datetime
import json
import os
from typing import TYPE_CHECKING, Any, cast

from hmz.drivers._internal.beneath import opened

if TYPE_CHECKING:
    import pathlib
    from collections.abc import Iterator

#: How many of a list a trace keeps before saying how many it dropped.
_ITEMS = 32

_LABEL_KEYS = (
    "description",
    "command",
    "cmd",
    "file_path",
    "path",
    "pattern",
    "query",
    "url",
    "task_name",
    "target",
    "objective",
    "prompt",
    "message",
    "input",
)


@dataclasses.dataclass
class Action:
    """A single slice on a session track.

    Attributes:
        name: Human readable summary shown on the slice.
        category: Slice kind, one of turn, llm, tool, message or event, next to
            the session banner the trace adds.
        start: Wall clock start in epoch seconds.
        end: Wall clock end in epoch seconds.
        args: Detailed payload shown when the slice is selected.
        spawn: Key of the session this action started, if any.
    """

    name: str
    category: str
    start: float
    end: float
    args: dict[str, Any] = dataclasses.field(default_factory=dict[str, Any])
    spawn: str | None = None


@dataclasses.dataclass
class Session:
    """One agent or sub-agent conversation, rendered as its own track.

    Attributes:
        key: Globally unique session identifier.
        backend: Name of the coding agent CLI that produced the log.
        ident: The id the backend itself knows this session by, which is what a
            flow driving it writes down. A sub-agent has one of its own only
            where its backend gives it one: a Codex sub-agent is a thread like
            any other, while a Claude sub-agent and every Kimi agent answer to
            the session they were started under.
        label: Role of this session, such as main or the sub-agent type.
        title: Human readable title, usually an id and the first prompt.
        parent: Key of the session that spawned this one, if any.
        agent: The agent this session ran on, which sessions are gathered by and
            which names their process: a configuration -- a backend at a model at
            an effort -- unless a flow wrote down an agent of its own to run it
            on. Named once every log is collected.
        args: Session wide details such as model, cwd and version.
        actions: Slices recorded for this session.
    """

    key: str
    backend: str
    ident: str
    label: str
    title: str
    parent: str | None = None
    agent: str = ""
    args: dict[str, Any] = dataclasses.field(default_factory=dict[str, Any])
    actions: list[Action] = dataclasses.field(default_factory=list[Action])


def records(path: pathlib.Path) -> Iterator[dict[str, Any]]:
    """Reads a JSON Lines log as the records it holds.

    Every log here is read while whatever writes it may still be appending, and none of them is
    worth failing a whole trace over, so a line that is not a whole record is skipped rather
    than fatal -- a torn last line as much as one that holds something other than a record.
    And a log lies in a CLI's home, which an agent's fence may write: it is read only as a
    regular file reached through no link (:func:`hmz.drivers._internal.beneath.opened`), and one it
    cannot so open or read -- a link, or one gone or unreadable -- holds no records.

    Args:
        path: The log to read, under a home given with its own links followed.

    Yields:
        Each record of the log, in the order they were written.
    """
    try:
        with os.fdopen(opened(path), encoding="utf-8", errors="replace") as reading:
            said = reading.read()
    except OSError:
        return
    for line in said.splitlines():
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(record, dict):
            yield record


def stamp(at: float) -> str:
    """Formats an epoch second value as an ISO 8601 UTC timestamp."""
    return datetime.datetime.fromtimestamp(at, datetime.UTC).isoformat()


def summarize(text: str, limit: int = 96) -> str:
    """Collapses text into a single short line usable as a slice name."""
    line = " ".join(text.split())
    return line if len(line) <= limit else line[: limit - 1] + "…"


def truncate(value: Any, limit: int = 4096) -> Any:
    """Clips long strings and wide containers so the trace stays loadable."""
    if isinstance(value, str):
        if len(value) <= limit:
            return value
        return f"{value[:limit]}… (+{len(value) - limit} chars)"
    if isinstance(value, dict):
        held = cast("dict[Any, Any]", value)
        return {str(key): truncate(item, limit) for key, item in held.items()}
    if isinstance(value, list):
        listed = cast("list[Any]", value)
        clipped = [truncate(item, limit) for item in listed[:_ITEMS]]
        if len(listed) > _ITEMS:
            clipped.append(f"… (+{len(listed) - _ITEMS} items)")
        return clipped
    return value


def mapping(value: Any) -> dict[str, Any]:
    """Reads a log field as a mapping, treating anything else as an absent one."""
    return cast("dict[str, Any]", value) if isinstance(value, dict) else {}


def text_of(content: Any) -> str:
    """Extracts the readable text carried by a message or content block."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in cast("list[Any]", content):
            if isinstance(block, str):
                parts.append(block)
                continue
            if not isinstance(block, dict):
                continue
            named = cast("dict[str, Any]", block)
            for key in ("text", "think", "thinking", "output", "content"):
                value = named.get(key)
                if isinstance(value, str):
                    parts.append(value)
                    break
        return "\n".join(part for part in parts if part)
    if isinstance(content, dict):
        held_content = cast("dict[str, Any]", content)
        return text_of(held_content.get("text") or held_content.get("content"))
    return json.dumps(content, ensure_ascii=False)


def label(tool: str, tool_input: Any) -> str:
    """Names a tool slice after the most descriptive field of its input."""
    if isinstance(tool_input, str) and tool_input.strip():
        return f"{tool}: {summarize(tool_input)}"
    if isinstance(tool_input, dict):
        named_input = cast("dict[str, Any]", tool_input)
        for key in _LABEL_KEYS:
            value = named_input.get(key)
            if isinstance(value, str) and value.strip():
                return f"{tool}: {summarize(value)}"
    return tool


def wanted(sessions: tuple[str, ...] | None, key: str, *extra: str) -> bool:
    """Reports whether a log known by this key was asked for.

    Args:
        sessions: Session ids asked for, or None to ask for every session.
        key: Key the log is given in the trace, such as claude:<id>.
        extra: Further ids the log answers to, such as the shortened id its
            session slice is named after.

    Returns:
        True when no session was named or one of the ids starts with a named
        one, so that the whole key, the key without its agent prefix and a
        shortened id all select the same log.
    """
    if sessions is None:
        return True
    idents = (key, key.split(":", 1)[-1], *extra)
    return any(ident.startswith(sessions) for ident in idents)


def title_of(ident: str, actions: list[Action]) -> str:
    """Titles a session after the first prompt it was given."""
    for action in actions:
        if action.category != "turn":
            continue
        prompt = action.args.get("prompt")
        if isinstance(prompt, str) and prompt.strip():
            return f"{ident} · {summarize(prompt, 60)}"
    return ident
