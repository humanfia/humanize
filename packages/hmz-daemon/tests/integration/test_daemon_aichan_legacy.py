"""A conversation from an earlier release stays where that release wrote it."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any
from unittest import mock

import pytest

from hmz.daemon._internal.rpc import Code, RpcError
from hmz.daemon.reach import Conversations, Links, epic_at, ran_in
from hmz.runtime import epic

if TYPE_CHECKING:
    from pathlib import Path


def test_a_conversation_left_as_an_epic_is_not_carried_on(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "project"
    workspace.mkdir()
    at = epic.under(workspace) / "20260101T000000.000Z-0ldc4a"
    at.mkdir(parents=True)
    began: dict[str, Any] = {
        "event": "began",
        "kind": "chat",
        "task": "hi",
        "workspace": str(workspace.resolve()),
        "agents": [],
    }
    (at / epic.JOURNAL).write_text(
        json.dumps(began)
        + "\n"
        + json.dumps({"event": "ended", "how": "stopped"})
        + "\n"
    )
    kept = Conversations()
    made = kept.made(
        {
            "slot": "ai:1",
            "scope": "daemon",
            "workspace": str(workspace),
            "epic": "",
            "nous": "claude/opus",
            "preset": "read-only",
            "network": False,
        }
    )
    kept.changed(made["id"], record=at.name)
    links = Links(mock.Mock(), mock.Mock())
    links.kept = kept
    hosted = mock.Mock(slot="ai:1")

    assert epic_at(at.name) is None
    assert ran_in(at.name) == ""
    with pytest.raises(RpcError, match=f"There is no chat {at.name}") as refused:
        links.after(hosted)
    assert refused.value.code == Code.NOT_FOUND
    hosted.chat.assert_not_called()
    assert [one.name for one in at.iterdir()] == [epic.JOURNAL]
