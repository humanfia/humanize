"""Unit tests for Codex background-work item tracking (``CodexBackground``)."""

from __future__ import annotations

from hmz.harnessdrivers.builtin.codex.codex_driver.background import CodexBackground


def test_normal_foreground_command_clears_on_completion() -> None:
    bg = CodexBackground()
    bg.observe_item(
        "item/started",
        {"type": "commandExecution", "id": "cmd-1", "status": "inProgress"},
    )
    assert bg.outstanding is True
    assert bg.waiting is True

    bg.observe_item(
        "item/completed",
        {"type": "commandExecution", "id": "cmd-1", "status": "completed"},
    )
    assert bg.outstanding is False
    assert bg.waiting is False


def test_yielded_command_remains_outstanding_until_terminal_completion() -> None:
    bg = CodexBackground()
    bg.observe_item(
        "item/started",
        {"type": "commandExecution", "id": "cmd-bg", "status": "inProgress"},
    )
    # Yielded exec_command may emit an interim completed with status=inProgress or yielded=True.
    bg.observe_item(
        "item/completed",
        {
            "type": "commandExecution",
            "id": "cmd-bg",
            "status": "inProgress",
            "yielded": True,
        },
    )
    assert bg.outstanding is True
    assert "cmd-bg" in bg.summary()

    bg.observe_item(
        "item/completed",
        {"type": "commandExecution", "id": "cmd-bg", "status": "completed"},
    )
    assert bg.outstanding is False


def test_spawn_agent_and_subagent_activity_lifecycle() -> None:
    bg = CodexBackground()
    bg.observe_item(
        "item/started",
        {
            "type": "collabAgentToolCall",
            "id": "call-1",
            "tool": "spawn_agent",
            "status": "inProgress",
        },
    )
    assert bg.outstanding is True

    # Tool call returns while spawned agent state is still running.
    bg.observe_item(
        "item/completed",
        {
            "type": "collabAgentToolCall",
            "id": "call-1",
            "tool": "spawn_agent",
            "status": "completed",
            "agentsStates": {"agent-alpha": {"status": "running"}},
        },
    )
    assert bg.outstanding is True
    assert "agent-alpha" in bg.summary()

    # Sub-agent emits activity updates while working.
    bg.observe_item(
        "item/started",
        {
            "type": "subAgentActivity",
            "agentPath": "agent-alpha",
            "status": "running",
        },
    )
    assert bg.outstanding is True

    # Sub-agent finishes.
    bg.observe_item(
        "item/completed",
        {
            "type": "subAgentActivity",
            "agentPath": "agent-alpha",
            "status": "completed",
        },
    )
    assert bg.outstanding is False


def test_followup_turn_clears_waiting_while_streaming_and_completes_cleanly() -> None:
    bg = CodexBackground()
    bg.observe_item(
        "item/started",
        {"type": "commandExecution", "id": "cmd-2", "status": "inProgress"},
    )
    assert bg.waiting is True

    bg.turn_started("turn-followup-1")
    assert bg.waiting is False
    assert bg.active_turn() == "turn-followup-1"
    assert "turn-followup-1" in bg.summary()

    bg.observe_item(
        "item/completed",
        {"type": "commandExecution", "id": "cmd-2", "status": "completed"},
    )
    # Still outstanding while the follow-up turn is streaming.
    assert bg.outstanding is True

    bg.turn_completed("turn-followup-1")
    assert bg.outstanding is False
    assert bg.active_turn() is None
