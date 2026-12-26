"""`chat.*`: chats had with a stand-in `claude`."""

from __future__ import annotations

import ast
import sys
from typing import TYPE_CHECKING, Any

from sides import REPO

from . import case

if TYPE_CHECKING:
    from sides import Side

AGENT = "claude/claude-haiku-4-5"


def standin() -> str:
    """The stand-in's source, out of the integration tests' own: its constants, and no more."""
    said = ast.parse((REPO / "tests/support/doubles_core.py").read_text())
    said.body = [one for one in said.body if isinstance(one, ast.Assign)]
    held: dict[str, Any] = {"sys": sys}
    # The repo's own test source.
    exec(compile(said, "doubles_core", "exec"), held)  # noqa: S102
    return held["CLAUDE"]


def listens(one: dict[str, Any]) -> bool:
    return one["type"] == "asked" and one["mode"] == "listen"


@case(drives=True, due="`chat.list`, the environments told and how a failed turn ends")
def two_turns(on: Side) -> None:
    on.program("claude", standin())
    client = on.start()
    where = str(on.project)
    client.call("chat.start", workspace=where, agent=AGENT, task="")
    client.call("chat.start", workspace=where, agent="nope/x", task="hi")
    started = client.call("chat.start", workspace=where, agent=AGENT, task="one")
    slot = started["slot"]
    client.call("epic.attach", workspace=where, slot=slot)
    client.until(listens)
    client.call("chat.say", workspace=where, slot=slot, text="fail: no more")
    client.until(listens)
    client.call("chat.stop", workspace=where, slot=slot)
    client.call("chat.say", workspace=where, slot=slot, text="")
    client.until(lambda one: one["type"] == "ended")
    client.call("chat.list", workspace=where)
