"""`grok_driver`: Grok Build's profile and capabilities."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

from grok_driver import PROFILE, GrokDriver
from grok_driver.agent import (
    GrokBuildAgent,
    GrokBuildAgentConfig,
)
from hmz.harnessdrivers import (
    CanAdopt,
    CanHarnessFlows,
    CanListModels,
    CanMirror,
    CanReadTraces,
    HarnessDriver,
)
from hmz.harnessdrivers.engine import Permit


def test_it_is_a_harness_driver_with_every_capability_grok_had() -> None:
    driver = GrokDriver()
    assert isinstance(driver, HarnessDriver)
    assert (driver.profile, driver.agent, driver.config) == (
        PROFILE,
        GrokBuildAgent,
        GrokBuildAgentConfig,
    )
    assert PROFILE.name == "grok"
    assert PROFILE.aliases == ("grok", "grok-build", "grokbuild")
    for capability in (
        CanListModels,
        CanReadTraces,
        CanAdopt,
        CanMirror,
        CanHarnessFlows,
    ):
        assert isinstance(driver, capability), capability.__name__


def test_ask_grok_reads_the_marked_lines() -> None:
    asked: list[object] = []

    def run(*argv: object) -> str:
        asked.append(argv)
        return (
            "Signed in with an API key.\n"
            "Default model: grok-5\n"
            "* grok-5 (default)\n"
            "- grok-5-mini\n"
            "- \n"
        )

    found = GrokDriver().listing().read(PROFILE, run)
    assert [one.name for one in found] == ["grok-5", "grok-5-mini"]
    assert asked == [(["models"],)]


def test_a_session_is_placed_by_the_directory_its_log_is_in() -> None:
    kept = GrokDriver().adoption()
    log = Path("/home/me/.grok/sessions/%2Fwork%2Frepo/g-1/updates.jsonl")
    assert kept.logs == (
        "sessions/{quoted}/*/updates.jsonl",
        "agent-host/sessions/*/meta.json",
    )
    assert kept.carried
    assert kept.ident is not None
    assert kept.ident(log) == "g-1"
    assert kept.placed is not None
    assert kept.placed(Path("/home/me/.grok"), "g-1", log) == "/work/repo"


def test_a_daemon_session_is_placed_by_what_its_meta_says(tmp_path: Path) -> None:
    kept = GrokDriver().adoption()
    meta = tmp_path / "agent-host" / "sessions" / "d-1" / "meta.json"
    meta.parent.mkdir(parents=True)
    meta.write_text(json.dumps({"workspacePaths": ["/work/repo"]}), encoding="utf-8")
    assert kept.ident is not None
    assert kept.placed is not None
    assert kept.ident(meta) == "d-1"
    assert kept.placed(tmp_path, "d-1", meta) == "/work/repo"
    meta.write_text("not json", encoding="utf-8")
    assert kept.placed(tmp_path, "d-1", meta) == ""


def test_both_routes_logs_and_sessions_are_named() -> None:
    assert PROFILE.logged("d-1") == (
        "sessions/*/d-1/updates.jsonl",
        "agent-host/sessions/d-1/meta.json",
        "agent-host/sessions/d-1/session.sqlite",
        "agent-host/sessions/d-1/session.sqlite-wal",
        "agent-host/sessions/d-1/usage.json",
    )
    assert "agent-host" in PROFILE.sessions


def test_its_home_stays_on_this_machine() -> None:
    assert GrokDriver().mirroring().state_paths == ("~/.grok",)


def test_a_fence_writing_nothing_is_offered_no_flow_tools() -> None:
    unoffered = GrokDriver().flowing().unoffered
    assert unoffered is not None
    reads = Permit(rules=(("/", "read"),), cwd="/w", online=True, fenced=True)
    assert "writes nothing" in (unoffered(reads) or "")
    writes = (("/", "read"), ("/somewhere", "write"))
    assert unoffered(replace(reads, rules=writes)) is None
    assert unoffered(None) is None
