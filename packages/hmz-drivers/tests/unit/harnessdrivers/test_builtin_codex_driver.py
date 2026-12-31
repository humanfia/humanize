"""Codex's harness driver: its records, each what one of Humanize's tables said of Codex.

Asked of the driver itself, as the modules reading those records ask it: which models it
runs, what a run spent off its rollout, which sessions it keeps, what stays on this machine
when its work is elsewhere, and what a flow's hooks start it with.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from hmz.drivers._internal.model.accounts import Model
from hmz.harnessdrivers import (
    CanAdopt,
    CanHarnessFlows,
    CanListModels,
    CanMirror,
    CanReadTraces,
    CanTally,
    HarnessDriver,
)
from hmz.harnessdrivers.builtin.codex.codex_driver import (
    ASKING_FEATURE,
    UNTRUSTED,
    CodexDriver,
)
from hmz.harnessdrivers.builtin.codex.codex_driver.agent import CodexAgent
from hmz.harnessdrivers.builtin.codex.codex_driver.config import CodexAgentConfig
from hmz.harnessdrivers.builtin.codex.codex_driver.profile import PROFILE

DRIVER = CodexDriver()


def test_it_is_a_driver_of_codex_with_every_capability_it_had() -> None:
    assert isinstance(DRIVER, HarnessDriver)
    assert (DRIVER.profile, DRIVER.agent, DRIVER.config) == (
        PROFILE,
        CodexAgent,
        CodexAgentConfig,
    )
    assert PROFILE.name == "codex"
    assert PROFILE.aliases == ("codex",)
    for capability in (
        CanListModels,
        CanReadTraces,
        CanAdopt,
        CanTally,
        CanMirror,
        CanHarnessFlows,
    ):
        assert isinstance(DRIVER, capability), capability


# ---------------------------------------------------------------------------- its models


class _Ran:
    """What `codex` was asked, and what it answers."""

    def __init__(self, stdout: str) -> None:
        self.stdout = stdout
        self.argv: list[str] = []

    def __call__(self, argv: list[str]) -> str:
        self.argv = argv
        return self.stdout


def test_ask_codex_reads_the_listed_models() -> None:
    ran = _Ran(
        json.dumps(
            {
                "models": [
                    {
                        "slug": "gpt-5.6-sol",
                        "visibility": "list",
                        "supported_reasoning_levels": [
                            {"effort": "high"},
                            {"effort": "low"},
                        ],
                    },
                    {"slug": "review-only", "visibility": "hide"},
                    {"slug": "gpt-5", "visibility": "list"},
                ]
            }
        )
    )
    assert DRIVER.listing().read(PROFILE, ran) == [
        Model("gpt-5.6-sol", ("high", "low")),
        Model("gpt-5", PROFILE.efforts),
    ]
    assert ran.argv == ["debug", "models"]


@pytest.mark.parametrize(
    ("said", "error"), [("not json", ValueError), ("[1]", TypeError)]
)
def test_ask_codex_that_says_something_else(said: str, error: type[Exception]) -> None:
    with pytest.raises(error):
        DRIVER.listing().read(PROFILE, _Ran(said))


# ------------------------------------------------------------------------ what it spends


def _usage(cached: int, inputs: int, out: int, written: int = 0) -> dict[str, int]:
    return {
        "total_tokens": inputs + out,
        "input_tokens": inputs,
        "cached_input_tokens": cached,
        "cache_write_input_tokens": written,
        "output_tokens": out,
    }


def _record(response: str, usage: dict[str, int]) -> dict[str, Any]:
    """One `token_usage_record` row of a rollout, as codex-cli 0.177.4 writes it.

    Its turn's and its thread's running totals beside the response's own usage, each larger:
    what the response cost is its own usage alone.
    """
    return {
        "type": "token_usage_record",
        "payload": {
            "response_id": response,
            "turn_id": "t1",
            "model": "gpt-x",
            "usage": usage,
            "turn_token_usage": {kind: 2 * n for kind, n in usage.items()},
            "thread_token_usage": {kind: 3 * n for kind, n in usage.items()},
        },
    }


def test_reported_says_the_kinds_its_log_holds() -> None:
    kinds = {kind for kind, _ in DRIVER.tallying().kinds}
    assert kinds == {"input", "output", "cache_read", "cache_write"}


def test_codex_takes_cached_reads_and_writes_out_of_its_input() -> None:
    spent = DRIVER.tallying().spent
    first = spent(_record("r1", _usage(60, 100, 10)))
    cached = spent(_record("r2", _usage(30, 30, 10)))  # wholly cached: no plain input
    written = spent(_record("r3", _usage(40, 100, 10, written=60)))  # none left
    assert first == (
        "gpt-x",
        110,
        {"input": 40.0, "cache_read": 60.0, "output": 10.0},
        "r1",
    )
    assert cached[:3] == ("gpt-x", 40, {"cache_read": 30.0, "output": 10.0})
    assert written[:3] == (
        "gpt-x",
        110,
        {"cache_read": 40.0, "cache_write": 60.0, "output": 10.0},
    )


def test_codex_spends_what_its_records_and_reviews_say_and_nothing_else() -> None:
    tallying = DRIVER.tallying()
    review = {
        "type": "event_msg",
        "payload": {
            "type": "raw_response_completed",
            "response_id": "g1",
            "guardian": {"model": "codex-auto-review", "parent_turn_id": "t1"},
            "token_usage": _usage(0, 50, 5),
        },
    }
    running = {
        "type": "event_msg",
        "payload": {
            "type": "token_count",
            "info": {"last_token_usage": _usage(0, 9, 1)},
        },
    }

    # A review at the reviewer's own model, priced as that or not at all: never the thread's.
    assert tallying.spent(review) == (
        "codex-auto-review",
        55,
        {"input": 50.0, "output": 5.0},
        "g1",
    )
    # A running total is no source at all; a response is named alike in every rollout.
    assert tallying.spent(running) == (None, 0, {}, None)
    assert tallying.everywhere


def test_a_total_the_kinds_do_not_account_for_is_spent_under_no_kind() -> None:
    row = {"type": "token_usage_record", "payload": {"usage": {"total_tokens": 50}}}
    assert DRIVER.tallying().spent(row) == (None, 50, {}, None)


@pytest.mark.parametrize(
    ("row", "when"),
    [
        ({"timestamp": "1970-01-01T00:00:10Z"}, 10.0),
        ({"envelope": {"timestamp": "1970-01-01T00:00:10"}}, 10.0),
        ({"timestamp": 1_900_000_000_000}, 1_900_000_000.0),
        ({"timestamp": "never"}, None),
        ({}, None),
    ],
)
def test_a_row_says_when_its_request_came_back(
    row: dict[str, Any], when: float | None
) -> None:
    assert DRIVER.tallying().written(row) == when


# -------------------------------------------------------------------------- its sessions


def test_its_rollouts_are_listed_and_carried_on() -> None:
    kept = DRIVER.adoption()
    assert kept.logs == (
        "sessions/**/rollout-*.jsonl",
        "archived_sessions/**/rollout-*.jsonl",
    )
    assert kept.carried
    assert kept.ident is not None
    assert kept.ident(Path("rollout-2026-01-02T03-04-05-x-1.jsonl")) == "x-1"
    assert kept.ident(Path("elsewhere.jsonl")) == ""


# ---------------------------------------------------------------------- what stays here


def _program(at: Path, first: str = "#!/bin/sh\n") -> Path:
    at.parent.mkdir(parents=True, exist_ok=True)
    at.write_text(first + "exit 0\n", encoding="utf-8")
    at.chmod(0o755)
    return at


def test_codex_keeps_its_native_runtime_here(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path.resolve()
    package = root / "codex"
    program = _program(package / "bin" / "codex", "#!/usr/bin/env node\n")
    vendor = package / "vendor" / "x86_64-unknown-linux-musl" / "bin"
    native = _program(vendor / "codex")
    host = _program(vendor / "codex-code-mode-host")
    node = _program(root / "tools" / "node")
    monkeypatch.setenv(
        "PATH", os.pathsep.join([str(package / "bin"), str(root / "tools")])
    )

    kept = DRIVER.mirroring()
    assert kept.state_paths == ("~/.codex",)
    assert kept.programs is not None
    found = kept.programs(str(program), ("/usr/bin/env", "node"))

    assert {str(native), str(host), str(node)} <= set(found)


@pytest.mark.parametrize("under", ["", "codex/node_modules/@openai"])
@pytest.mark.parametrize(
    ("package", "triple"),
    [
        ("codex-linux-x64", "x86_64-unknown-linux-musl"),
        ("codex-linux-arm64", "aarch64-unknown-linux-musl"),
    ],
)
def test_codex_keeps_its_native_runtime_here_on_either_architecture(
    package: str, triple: str, under: str, tmp_path: Path
) -> None:
    # As npm installs it: the native program is in a package of the machine's own kind.
    scope = tmp_path.resolve() / "lib" / "node_modules" / "@openai"
    launcher = _program(scope / "codex" / "bin" / "codex.js", "#!/usr/bin/env node\n")
    vendor = scope / under / package / "vendor" / triple / "bin"
    native = _program(vendor / "codex")
    host = _program(vendor / "codex-code-mode-host")

    programs = DRIVER.mirroring().programs
    assert programs is not None
    assert {str(native), str(host)} <= set(programs(str(launcher), ()))


# ------------------------------------------------------------------ a flow's session


@pytest.mark.parametrize(
    ("hung", "approvals", "features"),
    [
        (frozenset({"permission_request"}), UNTRUSTED, (("other", False),)),
        (
            frozenset({"ask_user"}),
            "",
            (("other", False), (ASKING_FEATURE, True)),
        ),
        (frozenset[str](), "", (("other", False),)),
    ],
)
def test_codex_asks_about_everything_while_a_permission_hook_is_hung(
    hung: frozenset[str], approvals: str, features: tuple[tuple[str, bool], ...]
) -> None:
    flowing = DRIVER.flowing()
    assert flowing.reasonless
    assert flowing.configure is not None
    config = CodexAgentConfig(
        model="m",
        effort="",
        approvals="never",
        features=(("other", False), (ASKING_FEATURE, False)),
    )
    assert flowing.configure(config, hung) == {
        "features": features,
        "approvals": approvals,
    }


def test_a_secret_codex_signs_in_with_is_read_off_stdin_and_kept_nowhere_else() -> None:
    asking = {way.name: way for way in PROFILE.ways if way.argv and way.asks}

    assert {name: way.stdin for name, way in asking.items()} == {
        "key": "OPENAI_API_KEY",
        "token": "CODEX_ACCESS_TOKEN",
    }
    for way in asking.values():
        assert [(one.env, one.secret, one.keep) for one in way.asks] == [
            (way.stdin, True, False)
        ]
        assert not any(way.stdin in word for word in way.argv)


def test_codex_is_asked_for_its_users_questions_by_a_feature() -> None:
    assert ASKING_FEATURE == "default_mode_request_user_input"
