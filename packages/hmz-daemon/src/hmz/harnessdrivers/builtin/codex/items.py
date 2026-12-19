"""What the items of a Codex turn show, as events.

An `item/started` or `item/completed` of the app server is the agent talking, thinking aloud,
or reaching for something -- a command, an edit, a search, an agent of Codex's own -- and is
shown as every other backend shows the same: under the same names, once apiece. Read by
:mod:`hmz.harnessdrivers.builtin.codex.server` for a turn, a goal and an operation alike.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from hmz.harnessdrivers.engine import Event

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping

__all__ = ["shown"]

#: The items that are the agent talking rather than the agent doing something. They are shown
#: as they complete, there being no words in one before that; everything else is shown as it
#: starts, since watching a thing run is the point of showing it at all.
_TALKING = ("agentMessage", "reasoning")

#: The items that are not the agent working at all: what it was told, and what a hook dressed
#: that up with. Showing one would be showing the prompt back.
_OURS = ("userMessage", "hookPrompt")

#: What an item says about itself that says nothing about what the agent did: an id names it,
#: a status says how far along it is, and neither is worth a row of a transcript.
_NAMING = ("id", "itemId", "status", "threadId", "turnId", "type")

#: Where the words are in each kind of item, read off the schema the server generates for its
#: own protocol -- the field that says what the agent reached for, rather than the first one it
#: happens to serialise. An item of a kind that is not here is shown under whatever it does
#: name itself with: the server grows kinds, and a new one is still work being done.
_ABOUT = {
    "collabAgentToolCall": "tool",
    "commandExecution": "command",
    "dynamicToolCall": "tool",
    "fileChange": "changes",
    "imageGeneration": "revisedPrompt",
    "imageView": "path",
    "mcpToolCall": "tool",
    "plan": "text",
    "subAgentActivity": "agentPath",
    "webSearch": "query",
}

#: The item that is an agent of codex's own rather than a tool it ran. Read off the item's own
#: kind rather than off what it is shown as: `dynamicToolCall` and `mcpToolCall` are shown as
#: `Task` too, and neither of them has agents under it. `subAgentActivity` is not here either
#: -- it is what one of these says while it works rather than one of them starting, and a row
#: per activity would be a fleet of one agent drawn as ten.
_FLEET = ("collabAgentToolCall",)

#: What the items every other backend also has are called there, so that one flow's transcript
#: reads as one transcript -- and so an interface picks the icon it picks for that tool anywhere
#: else. An item that is not here is shown under the name the server gave it.
_CALLED = {
    "collabAgentToolCall": "Task",
    "commandExecution": "Bash",
    "dynamicToolCall": "Task",
    "fileChange": "Edit",
    "imageView": "Read",
    "mcpToolCall": "Task",
    "webSearch": "WebSearch",
}


def shown(
    method: str,
    told: Mapping[str, Any],
    started: set[Any],
    took: Callable[[str], str | None] | None,
) -> Iterator[Event]:
    """What one `item/started` or `item/completed` says the agent did, as events.

    Read the same way for a turn and for a goal, which is turns of the model the server
    starts itself: what the agent reaches for is shown either way.

    Args:
      method: Which of the two it is.
      told: Its params.
      started: The items already shown, by id, which this adds to.
      took: The session's book of words put into the turn, or None for none.

    Yields:
      What it said: the agent's message as `text`, and the rest as a turn shows them.
    """
    item: dict[str, Any] = told.get("item") or {}
    kind = str(item.get("type") or "")
    done = method == "item/completed"
    # Shown once apiece: as it starts, a thing worth showing being a thing
    # worth watching run, and otherwise as it completes -- the server need not
    # have started everything it finishes. An item that names itself with
    # nothing is not the item shown before it, so it is shown rather than
    # taken for one already seen.
    marked = item.get("id")
    twice = done and marked is not None and marked in started
    if marked is not None:
        started.add(marked)
    if kind == "userMessage" and not done and took:
        # A word put into this turn, come back around: the server says so
        # once the model has it, under the name it was sent with.
        # Everything else on a `userMessage` is the turn's own prompt,
        # which nobody is waiting to hear about.
        words = took(str(item.get("clientId") or ""))
        if words is not None:
            yield Event(kind="took", text=words)
    elif kind == "agentMessage" and done:
        yield Event(kind="text", text=str(item.get("text") or ""))
    elif kind == "reasoning" and done:
        # Reasoning is a list of parts rather than one text.
        parts: list[Any] = item.get("content") or item.get("summary") or []
        thought = " ".join(str(part) for part in parts)
        if thought.strip():
            yield Event(kind="reasoning", text=thought)
    elif kind in _FLEET:
        # An agent of its own rather than a tool it ran: both ends of it
        # are said, since what is under this turn is a fleet and a fleet
        # that never finished would read as one still working.
        about = str(item.get(_ABOUT.get(kind, "")) or "")
        yield Event(
            kind="subagent-ends" if done else "subagent",
            text=f"{_CALLED.get(kind, kind)} {about}".strip()[:120],
            whose=str(marked or ""),
        )
    elif kind not in (*_TALKING, *_OURS) and not twice:
        # Every other item is the agent reaching for something, and every
        # one of them is shown: a turn spends its minutes here, and an
        # item this has never heard of is still work being done rather
        # than a silence to sit through.
        named = item.get(_ABOUT.get(kind, ""))
        if isinstance(named, list):
            # One entry per file changed: the paths are the words.
            listed = cast("list[Any]", named)
            named = " ".join(
                str(cast("dict[str, Any]", part).get("path", part))
                if isinstance(part, dict)
                else str(part)
                for part in listed
            )
        about = str(named or "") or next(
            (
                value
                for name, value in item.items()
                if name not in _NAMING and isinstance(value, str) and value.strip()
            ),
            "",
        )
        yield Event(
            kind="tool",
            text=f"{_CALLED.get(kind, kind)} {about}".strip()[:120],
        )
