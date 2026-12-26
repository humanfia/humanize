"""One chat had from a script: its first message, each line said after, and what was answered."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from hmz.sdk import Refused
from hmz.sdk._internal import where
from hmz.sdk._internal.reach import local
from tests.support.doubles_core import AGENT
from tests.support.doubles_daemon import Heard, until
from tests.support.records import chats

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from hmz.sdk._internal.reach.link import Link

#: How long a turn of the stand-in is given.
_TURN = 60.0


@dataclass
class Had:
    """What became of a chat: where it is kept, what each turn was answered, how it ended."""

    at: Path
    shown: list[str]
    how: str
    why: str
    heard: Heard = field(repr=False)


def had(
    workspace: Path,
    task: str,
    *says: str,
    agent: str = AGENT,
    resume: Path | None = None,
    between: Callable[[Link], object] | None = None,
    **given: Any,
) -> Had:
    """Has a chat to its end: `task`, each of `says` as it is waited on, then an empty line.

    Args:
      workspace: The project it is of.
      task: Its first message, "" where one carried on stands by.
      says: What is said each time it waits.
      agent: The assistant, "" for the one a chat carried on has.
      resume: The chat to carry on, by its directory.
      between: Called with the link once the first turn is answered.
      given: What else it is started with.

    Raises:
      Refused: If the daemon refuses it, or a line of it.
    """
    before = set(chats(workspace))
    heard = Heard()
    with local.attach("sdk", workspace=workspace, slot=where.chat()) as link:
        link.heard(heard)
        name = link.chat(
            agent, task, resume=None if resume is None else resume.name, **given
        )["chat"]
        for turn, line in enumerate((*says, ""), 1):
            assert until(lambda turn=turn: _over(heard, turn), _TURN)
            if heard.of("ended"):
                break
            if turn == 1 and between is not None:
                between(link)
            try:
                link.chat_say(line)
            except Refused:
                # A chat standing by goes on doing so where a line of it is refused.
                link.chat_say("")
                assert until(lambda: heard.of("ended"), _TURN)
                raise
        assert until(lambda: heard.of("ended"), _TURN)
    ended = heard.of("ended")[-1]
    (at,) = [one for one in {*before, *chats(workspace)} if one.name == name]
    return Had(
        at, _listened(heard), str(ended.get("how")), str(ended.get("why") or ""), heard
    )


def _listened(heard: Heard) -> list[str]:
    """What the chat said each time it waited on what to say next."""
    return [one["text"] for one in heard.of("asked") if one.get("mode") == "listen"]


def _over(heard: Heard, turns: int) -> bool:
    return len(_listened(heard)) >= turns or bool(heard.of("ended"))
