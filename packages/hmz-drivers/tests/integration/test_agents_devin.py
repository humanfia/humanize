"""Devin CLI driven through `DevinAgent` against a stand-in `devin` executable on PATH."""

from __future__ import annotations

import json
import subprocess
import threading
import time
from typing import TYPE_CHECKING

import pytest

from hmz.coganchor import backends, harnessed
from hmz.coganchor.fence import Fence
from hmz.harnessdrivers.builtin.devin.devin_driver.devin_agent import (
    DevinAgent,
    DevinAgentConfig,
)
from tests.support.doubles_agents import Standins, kinds, standins

if TYPE_CHECKING:
    from pathlib import Path

#: An open fence so the stand-in runs directly while exercising fenced mode & isolated config.
OPEN = Fence(write=("/",), online=True)

DEVIN = r"""
import time

if argv[:3] == ["models", "list", "--format"] and argv[3:4] == ["json"]:
    note()
    out({
        "families": [
            {
                "family_uid": "swe-2-1",
                "slug": "swe-2.1",
                "variants": [
                    {"model_uid": "swe-2-1-low"},
                    {"model_uid": "swe-2-1-high"},
                ],
            }
        ]
    })
    sys.exit(0)

if "acp" in argv:
    note()
    session = "mango-standin"
    mode = "accept-edits"
    thought = "medium"
    while raw := sys.stdin.readline():
        asked = json.loads(raw)
        at, method = asked.get("id"), asked.get("method")
        if method == "initialize":
            out({"jsonrpc": "2.0", "id": at, "result": {"protocolVersion": 1}})
        elif method == "session/new":
            out({
                "jsonrpc": "2.0",
                "id": at,
                "result": {
                    "sessionId": session,
                    "modes": {
                        "currentModeId": mode,
                        "availableModes": [
                            {"id": "accept-edits", "name": "Code"},
                            {"id": "bypass", "name": "Bypass Permissions"},
                        ],
                    },
                    "configOptions": [
                        {
                            "id": "thought_level",
                            "currentValue": thought,
                            "options": [
                                {"value": "low"},
                                {"value": "medium"},
                                {"value": "high"},
                            ],
                        }
                    ],
                },
            })
        elif method == "session/load":
            session = asked["params"]["sessionId"]
            out({
                "jsonrpc": "2.0",
                "id": at,
                "result": {
                    "modes": {
                        "currentModeId": mode,
                        "availableModes": [{"id": "bypass", "name": "Bypass"}],
                    },
                    "configOptions": [
                        {
                            "id": "thought_level",
                            "currentValue": thought,
                            "options": [{"value": "low"}, {"value": "high"}],
                        }
                    ],
                },
            })
        elif method == "session/set_mode":
            mode = asked["params"]["modeId"]
            out({"jsonrpc": "2.0", "id": at, "result": {}})
        elif method == "session/set_config_option":
            thought = asked["params"]["value"]
            out({"jsonrpc": "2.0", "id": at, "result": {}})
        elif method == "session/prompt":
            text = asked["params"]["prompt"][0]["text"]
            if text == "hang":
                out({
                    "jsonrpc": "2.0",
                    "method": "session/update",
                    "params": {
                        "sessionId": session,
                        "update": {
                            "sessionUpdate": "tool_call",
                            "toolCallId": "hang-1",
                            "toolName": "exec",
                            "title": "Running wedged command",
                        },
                    },
                })
                time.sleep(30)
            out({
                "jsonrpc": "2.0",
                "method": "session/update",
                "params": {
                    "sessionId": session,
                    "update": {
                        "sessionUpdate": "agent_message_chunk",
                        "content": {"type": "text", "text": f"{mode}:{thought}:{text}"},
                    },
                },
            })
            out({
                "jsonrpc": "2.0",
                "id": at,
                "result": {
                    "stopReason": "end_turn",
                    "usage": {
                        "totalTokens": 30,
                        "inputTokens": 25,
                        "outputTokens": 5,
                        "cachedReadTokens": 10,
                    },
                },
            })
    sys.exit(0)
"""


@pytest.fixture
def devin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Standins:
    held = standins(tmp_path, monkeypatch)
    held.install("devin", DEVIN)
    return held


def test_real_subprocess_keeps_session_warm_and_resumes_after_restart(
    devin: Standins, tmp_path: Path
) -> None:
    agent = DevinAgent(DevinAgentConfig(model="swe-2-1", effort="high", fence=OPEN))
    session = agent.new(tmp_path)
    try:
        first = list(session.stream("one"))
        assert kinds(first) == ["text", "result"]
        assert first[-1].text == "bypass:high:one"
        assert dict(first[-1].spent) == {
            "input": 15.0,
            "output": 5.0,
            "cache_read": 10.0,
        }
        assert session.id == "mango-standin"

        # Second turn reuses the same process.
        second = session("two")
        assert second == "bypass:high:two"
        assert len(devin.calls("devin")) == 1

        # Changing effort restarts the process and resumes the session via session/load.
        session.effort = "low"
        third = session("three")
        assert third == "bypass:low:three"
        assert len(devin.calls("devin")) == 2
    finally:
        session.close()


def test_hard_cutoff_terminates_wedged_turn(devin: Standins, tmp_path: Path) -> None:
    agent = DevinAgent(DevinAgentConfig(model="swe-2-1", effort="low", fence=OPEN))
    session = agent.new(tmp_path)
    wedged = threading.Event()
    agent.watch(
        lambda _agent, _session, event: wedged.set() if event.kind == "tool" else None
    )

    def cut_when_wedged() -> None:
        if wedged.wait(timeout=10):
            session.cut(why="budget spent")

    cutter = threading.Thread(target=cut_when_wedged, daemon=True)
    cutter.start()
    started = time.monotonic()
    try:
        events = list(session.stream("hang"))
        assert wedged.is_set()
        assert time.monotonic() - started < 5.0
        assert events[-1].kind == "result"
        assert events[-1].text == ""
        # The next turn starts a fresh subprocess and resumes the session cleanly.
        recovered = session("after-cut")
        assert recovered == "bypass:low:after-cut"
        assert len(devin.calls("devin")) == 2
    finally:
        cutter.join(timeout=5)
        session.close()


def test_models_listing_runs_devin_models_list_json(devin: Standins) -> None:
    lister = harnessed.capable("devin", harnessed.CanListModels)
    profile = backends.named("devin")
    assert lister is not None
    assert profile is not None

    def run(argv: list[str]) -> str:
        ran = subprocess.run(
            ["devin", *argv], capture_output=True, text=True, check=True
        )
        return ran.stdout

    models = lister.listing().read(profile, run)
    assert [(one.name, one.efforts) for one in models] == [("swe-2.1", ("high", "low"))]
    assert len(devin.calls("devin")) == 1
    payload = json.loads(run(["models", "list", "--format", "json"]))
    assert payload["families"][0]["slug"] == "swe-2.1"
