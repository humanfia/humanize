"""What one line typed in a chat is: words to the assistant, a command, a flow, or the harness's.

A chat takes the input its harness takes natively: what a line means is :func:`resolve`'s
answer, from the harness's catalog (:class:`hmz.model.agents.NativeCommand`), the names hmz
keeps for itself (:data:`RESERVED`), the flows installed here, and the chat's preference for a
`$` name that is both a native skill and a flow.

Here, at the bottom, because both ends read a line the same way: the interface decides what a
line it is about to send is, and the runtime decides what a line it was sent is, and neither
should hold the other's copy of the rules.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence

    from hmz.daemon._internal.model.agents import NativeCommand

__all__ = ["RESERVED", "Prefer", "Resolved", "resolve"]

#: What `$<name>` means where it names both a native skill and a flow.
Prefer = Literal["native", "flow"]

#: The `/` commands every frontend keeps for hmz in a chat. Those
#: the harnesses also have -- `clear`, `resume`, `exit`, `quit`, `btw` -- do in a chat what the
#: harness's own command of that name does.
RESERVED: frozenset[str] = frozenset(
    {
        "btw",
        "chat",
        "clear",
        "epics",
        "exit",
        "flow",
        "prefer",
        "quit",
        "resume",
        "settings",
    }
)


@dataclass(frozen=True, slots=True)
class Resolved:
    """What one line typed in a chat is.

    Attributes:
      kind: `reserved`, an hmz command (`name` is which); `flow`, a flow to start (`name`
        is which, `rest` its task); `native`, the harness's own input, served as `entry`
        says; `refused`, input the chat cannot take, `why` saying why; `prose`, words said
        to the assistant.
      name: The command, flow or native name, where there is one.
      rest: What follows the name.
      entry: The catalog entry a `native` line is served by.
      why: Why a `refused` line was refused.
    """

    kind: Literal["reserved", "flow", "native", "refused", "prose"]
    name: str = ""
    rest: str = ""
    entry: NativeCommand | None = None
    why: str = ""


def resolve(
    line: str,
    *,
    catalog: Sequence[NativeCommand],
    flows: Collection[str],
    prefer: Prefer,
    listed: bool = True,
) -> Resolved:
    """Reads one line typed in a chat.

    Args:
      line: The line, stripped.
      catalog: The harness's native catalog for the conversation, empty for none.
      flows: The names a flow can be named by here, as a `$` line names one.
      prefer: The chat's preference, which decides a `$` name that is both.
      listed: Whether the catalog is all the harness lists, which it is once its conversation
        has taken a turn. Until then a `/` name it does not hold yet is said to the harness,
        which may list it later, rather than refused.

    Returns:
      What the line is.
    """
    if not line or line[0] not in "/$!@":
        return Resolved("prose")
    sigil, body = line[0], line[1:]
    name, _, rest = body.partition(" ")
    rest = rest.strip()
    if sigil == "/" and name in RESERVED:
        return Resolved("reserved", name, rest)
    if sigil in "!@":
        entry = next((e for e in catalog if e.sigil == sigil), None)
        if entry is None:
            return Resolved("prose")
        if entry.how == "refuse":
            return Resolved("refused", "", body, entry, entry.about)
        return Resolved("native", "", body, entry)
    entry = next((e for e in catalog if e.sigil == sigil and e.name == name), None)
    if sigil == "$":
        flow = name in flows
        if entry is not None and (not flow or prefer == "native"):
            return Resolved("native", name, rest, entry)
        if flow:
            return Resolved("flow", name, rest)
        return Resolved("prose")
    if entry is not None:
        if entry.how == "refuse":
            return Resolved(
                "refused",
                name,
                rest,
                entry,
                f"/{name} is served only by the harness's own interactive interface",
            )
        return Resolved("native", name, rest, entry)
    if listed and any(e.sigil == "/" for e in catalog):
        return Resolved("refused", name, rest, None, f"no such command: /{name}")
    return Resolved("prose")
