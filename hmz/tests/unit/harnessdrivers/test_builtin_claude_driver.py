"""Claude Code's driver: what it says of the CLI beyond the agent, one capability at a time.

Each capability holds what one of Humanize's own tables held for `claude` before Claude Code
became a harness driver of its own; these read each record as the tables were read.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from hmz.harnessdrivers import (
    CanAccount,
    CanAdopt,
    CanHarnessFlows,
    CanInstall,
    CanListModels,
    CanMirror,
    CanReadTraces,
    CanTally,
    HarnessDriver,
    engine,
)
from hmz.harnessdrivers.builtin.claude.claude_agent import (
    ClaudeCodeAgent,
    ClaudeCodeAgentConfig,
)
from hmz.harnessdrivers.builtin.claude.claude_driver import ClaudeDriver

#: A config to hand what changes one, as a flow's session hands its own.
CONFIG = ClaudeCodeAgentConfig(model="claude-x", effort="")


def test_it_is_a_driver_of_claude_code_with_its_capabilities() -> None:
    driver = ClaudeDriver()

    assert isinstance(driver, HarnessDriver)
    assert driver.agent is ClaudeCodeAgent
    assert driver.config is ClaudeCodeAgentConfig
    for capability in (
        CanListModels,
        CanReadTraces,
        CanAdopt,
        CanTally,
        CanMirror,
        CanHarnessFlows,
    ):
        assert isinstance(driver, capability), capability
    # A program on PATH, made accounts of the way every CLI's are.
    assert not isinstance(driver, CanInstall)
    assert not isinstance(driver, CanAccount)


def test_its_profile_is_well_formed() -> None:
    profile = ClaudeDriver().profile

    assert profile.name == "claude"
    assert profile.aliases == ("claude", "claude-code")
    assert profile.home_dir == ".claude"
    assert profile.efforts == ("ultracode", "max", "xhigh", "high", "medium", "low")
    assert set(profile.beyond) <= set(profile.efforts)
    assert all("{ident}" in one for one in profile.logs)
    assert profile.endpoint in profile.accounts()
    assert all(one.fault in engine.backends.FAULTS for one in profile.signs)
    for way in profile.ways:
        assert way.name
        assert way.about
        assert not way.stdin or way.stdin in {one.env for one in way.asks}
    for host in profile.hosts:
        assert host == host.lower()
        assert "/" not in host
    assert profile.routes in {one.name for one in profile.ways}


@pytest.mark.parametrize(
    ("hung", "asks"),
    [
        (frozenset({"permission_request"}), True),
        (frozenset({"ask_user"}), False),
        (frozenset({"pre_tool_use"}), False),
        (frozenset[str](), False),
    ],
)
def test_it_asks_only_while_a_permission_request_hook_is_hung(
    hung: frozenset[str], asks: bool
) -> None:
    flowing = ClaudeDriver().flowing()

    assert flowing.configure is not None
    assert dict(flowing.configure(CONFIG, hung)) == {"asks": asks}
    assert not flowing.reasonless
    assert flowing.unoffered is None


def test_a_config_of_another_class_is_left_as_it_is() -> None:
    flowing = ClaudeDriver().flowing()

    assert flowing.configure is not None
    stand_in = engine.AgentConfig(model="m", effort="")
    assert dict(flowing.configure(stand_in, frozenset({"permission_request"}))) == {}


def test_its_sessions_are_transcripts_named_by_their_ids_and_carried() -> None:
    adoption = ClaudeDriver().adoption()

    assert adoption.logs == ("projects/{plain}/*.jsonl",)
    assert adoption.ident is not None
    assert adoption.ident(Path("/h/projects/-w/abc-123.jsonl")) == "abc-123"
    assert adoption.carried
    assert adoption.stored is None
    assert adoption.package == ""


def test_a_row_says_its_message_model_kinds_and_moment() -> None:
    tallying = ClaudeDriver().tallying()
    row = {
        "timestamp": "2026-01-01T00:00:00Z",
        "requestId": "req",
        "message": {
            "id": "msg",
            "model": "claude-x",
            "usage": {
                "input_tokens": 3,
                "output_tokens": 5,
                "cache_read_input_tokens": 0,
                "cache_creation_input_tokens": 7,
                "cache_creation": {"ephemeral_1h_input_tokens": 4},
            },
        },
    }

    assert tallying.everywhere
    assert dict(tallying.kinds)["cache_write"] == "cache_creation_input_tokens"
    assert tallying.spent(row) == (
        "claude-x",
        15,
        {"input": 3.0, "output": 5.0, "cache_write": 7.0},
        "msg",
    )
    assert tallying.written(row) == 1_767_225_600.0
    assert tallying.hour is not None
    assert tallying.hour(row) == 4


def test_a_row_naming_no_message_is_its_request_and_one_naming_nothing_is_none() -> (
    None
):
    tallying = ClaudeDriver().tallying()

    assert tallying.spent({"requestId": "req"}) == (None, 0, {}, "req")
    assert tallying.spent({}) == (None, 0, {}, None)
    assert tallying.written({"envelope": {"timestamp": 1_767_225_600_000}}) == (
        1_767_225_600.0
    )
    assert tallying.written({"timestamp": "never"}) is None
    assert tallying.hour is not None
    assert tallying.hour({"message": {"usage": {"cache_creation": 3}}}) == 0


def test_its_state_stays_on_this_machine() -> None:
    mirroring = ClaudeDriver().mirroring()

    assert mirroring.state_paths == (
        "~/.claude",
        "~/.claude.json",
        "~/.local/share/claude",
        "~/.cache/claude-cli-nodejs",
    )
    assert mirroring.programs is None
    assert mirroring.launched == ()


def test_it_lists_models_and_reads_traces_with_its_own_modules() -> None:
    listing = ClaudeDriver().listing()

    assert listing.advisory == ()
    assert not listing.unladdered
    assert ClaudeDriver().collect(Path("/nowhere"), None, None, (0.0, 1.0)) == []
