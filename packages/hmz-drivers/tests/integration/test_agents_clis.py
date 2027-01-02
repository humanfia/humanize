"""A flow's own command lines: what the process of an agent that has them is started with.

What a shell finds on its PATH is put there by what starts the agent's CLI.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from claude_driver.claude_agent import (
    ClaudeCodeAgent,
    ClaudeCodeAgentConfig,
)
from cursor_agent_driver.agent import (
    CursorAgent,
    CursorAgentConfig,
)
from hmz.drivers._internal.model.reflective import ReflectiveCommand, ReflectiveTool
from tests.support.doubles_agents import standins

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

CLAUDE = r"""
note()
session = flags.get("--session-id") or flags.get("--resume") or "s-none"
out({"type": "system", "subtype": "init", "served_by_anthropic": True,
     "apiKeySource": "none", "session_id": session, "model": "m"})
for line in sys.stdin:
    said = json.loads(line)["message"]["content"][0]["text"]
    note(said)
    out({"type": "result", "subtype": "success", "is_error": False, "session_id": session,
         "result": said, "usage": {"input_tokens": 1, "output_tokens": 1}})
"""

CLAUDED = ClaudeCodeAgentConfig(model="m", effort="high")
CURSORED = CursorAgentConfig(model="m", effort="high")


def _tickets() -> ReflectiveTool:
    return ReflectiveTool(
        "tix",
        "Track the tickets of this flow.",
        mode="cli",
        commands=(ReflectiveCommand("list", "List them.", lambda: None),),
    )


def test_a_held_process_started_before_anything_was_shelved_is_started_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    held = standins(tmp_path, monkeypatch)
    held.install("claude", CLAUDE)
    session = ClaudeCodeAgent(CLAUDED).new()

    assert session("one") == "one"
    session.shelves([_tickets()])
    assert session("two") == "two"
    assert session("three") == "three"

    launches = [one.pid for one in held.calls("claude") if not one.stdin]
    assert len(set(launches)) == 2


def test_an_agent_stopped_takes_its_shelf_and_its_toolbox_away(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    standins(tmp_path, monkeypatch)
    agent = CursorAgent(CURSORED)
    agent.shelf.shelves(1, [_tickets()])
    agent.toolbox.offers(
        1, [ReflectiveTool("shout", "Says a word louder.", lambda: "HI")]
    )
    assert agent.shelf.names() == ("tix",)
    assert agent.toolbox.names() == ("shout",)

    agent.stop()

    assert agent.shelf.empty()
    assert agent.toolbox.empty()
