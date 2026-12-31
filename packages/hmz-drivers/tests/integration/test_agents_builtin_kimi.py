"""The `kimi` harness driver Humanize ships: Kimi Code, and what each table said of it."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path
from typing import Any

import pytest

import hmz.harnessdrivers
from hmz.drivers._internal.model.accounts import Model
from hmz.flows import HookKind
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
)
from hmz.harnessdrivers.builtin.kimi.kimi_agent import (
    KimiCodeCLIAgent,
    KimiCodeCLIAgentConfig,
)
from hmz.harnessdrivers.builtin.kimi.kimi_driver import PROFILE, KimiDriver
from tests.support import standing

from ..support import client


@pytest.fixture(autouse=True)
def _alone(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Driven against stand-in processes alone, as a unit test is (`tests.standing`).

    Named to come before this module's other autouse fixtures, which pytest runs in the
    order of their names: they set up on top of it, as they did under the unit conftest.
    """
    client.offline(standing.coganchor_stand_in(tmp_path_factory), monkeypatch)


#: Where the package is, as Humanize ships it.
assert hmz.harnessdrivers.__file__ is not None
PACKAGE = Path(hmz.harnessdrivers.__file__).parent / "builtin" / "kimi"


def test_its_manifest_says_what_kimi_code_always_could_do() -> None:
    said = tomllib.loads((PACKAGE / "hmz.toml").read_text())

    assert (said["type"], said["id"], said["name"]) == (
        "harness-driver",
        "kimi",
        "Kimi Code",
    )
    assert said["driver"] == {
        "object": "hmz.harnessdrivers.builtin.kimi.kimi_driver:KimiDriver",
        "aliases": ["kimi-code"],
        "agent-mixins": [
            "fork",
            "goal-command",
            "steering",
            "permission-request-hook",
            "ask-user-hook",
        ],
        "reflective": ["cli", "mcp"],
        "environment": True,
        "order": 60,
    }


def test_it_is_a_driver_of_every_capability_but_accounting() -> None:
    driver = KimiDriver()

    assert isinstance(driver, HarnessDriver)
    for capability in (
        CanListModels,
        CanReadTraces,
        CanAdopt,
        CanTally,
        CanMirror,
        CanHarnessFlows,
        CanInstall,
    ):
        assert isinstance(driver, capability), capability
    assert not isinstance(driver, CanAccount)
    assert (driver.profile, driver.agent, driver.config) == (
        PROFILE,
        KimiCodeCLIAgent,
        KimiCodeCLIAgentConfig,
    )
    assert PROFILE.name == "kimi"
    assert PROFILE.aliases == ("kimi", "kimi-code")
    assert PROFILE.efforts == ("max", "high", "medium", "low")
    assert (PROFILE.home_var, PROFILE.home_dir) == ("KIMI_CODE_HOME", ".kimi-code")
    assert PROFILE.swarms
    assert PROFILE.forks


def test_its_models_are_what_its_providers_say_they_take() -> None:
    asked: list[Any] = []

    def run(*argv: Any, **_: Any) -> str:
        asked.append(argv)
        return json.dumps(
            {
                "models": {
                    "kimi-k3": {"supportEfforts": ["max", "low"]},
                    "kimi-k2": {},
                }
            }
        )

    listing = KimiDriver().listing()

    assert listing.read(PROFILE, run) == [
        Model("kimi-k3", ("max", "low"), swarms=True),
        Model("kimi-k2", PROFILE.efforts, swarms=True),
    ]
    assert asked == [(["provider", "list", "--json"],)]
    assert listing.advisory == ()


@pytest.mark.parametrize(
    ("hung", "said"),
    [
        (frozenset({HookKind.PERMISSION_REQUEST}), True),
        (frozenset({HookKind.ASK_USER}), True),
        (frozenset({HookKind.STOP}), False),
        (frozenset[HookKind](), False),
    ],
)
def test_it_asks_only_while_a_hook_it_reaches_is_hung(
    hung: frozenset[str], said: bool
) -> None:
    flowing = KimiDriver().flowing()
    assert flowing.configure is not None

    assert flowing.configure(
        KimiCodeCLIAgentConfig(model="k2", effort="high"), hung
    ) == {"asks": said}
    assert not flowing.reasonless
    assert flowing.unoffered is None


def test_a_config_not_its_own_is_left_as_it_was() -> None:
    from hmz.harnessdrivers.engine import AgentConfig

    flowing = KimiDriver().flowing()
    assert flowing.configure is not None

    assert (
        flowing.configure(
            AgentConfig(model="k2", effort="high"), frozenset({"ask_user"})
        )
        == {}
    )


def test_it_needs_the_websocket_client_beside_its_program() -> None:
    said = KimiDriver().installing()

    assert said.modules == ("websockets",)
    assert said.missing == "Kimi Code is installed, but the websockets package is not"
    assert said.requirement == "'websockets>=17.4,<18'"
    assert not said.programless
    assert said.ready is None


def test_its_state_stays_here() -> None:
    said = KimiDriver().mirroring()

    assert said.state_paths == ("~/.kimi-code", "~/.kimi")
    assert said.launched == ()


def test_its_sessions_are_listed_where_their_state_says_they_worked(
    tmp_path: Path,
) -> None:
    said = KimiDriver().adoption()
    wire = (
        tmp_path / "sessions" / "proj" / "session_k1" / "agents" / "main" / "wire.jsonl"
    )
    wire.parent.mkdir(parents=True)
    wire.write_text("")
    (wire.parents[2] / "state.json").write_text(json.dumps({"cwd": "/w"}))

    assert said.logs == ("sessions/*/session_*/agents/main/wire.jsonl",)
    assert said.ident is not None
    assert said.ident(wire) == "session_k1"
    assert said.placed is not None
    assert said.placed(tmp_path, "session_k1", wire) == "/w"
    assert (
        said.placed(tmp_path, "gone", tmp_path / "a" / "b" / "c" / "wire.jsonl") == ""
    )
    assert (said.stored, said.carried, said.package) == (None, False, "")


def test_a_requests_usage_is_what_a_row_of_its_wire_spent() -> None:
    said = KimiDriver().tallying()
    row = {
        "type": "usage.record",
        "time": 1_893_456_000_000,
        "usage": {"inputOther": 6, "output": 2},
    }
    stepped = {
        "type": "context.append_loop_event",
        "time": 1_893_456_000_000,
        "event": {"type": "step.end", "usage": {"inputOther": 6, "output": 2}},
    }

    assert PROFILE.logs == ("sessions/*/{ident}/agents/*/wire.jsonl",)
    assert said.spent(row) == (None, 8, {"input": 6.0, "output": 2.0}, None)
    assert said.spent(stepped) == (None, 0, {}, None)
    assert said.spent({"usage": {"output": 2}}) == (None, 0, {}, None)
    assert said.written(row) == 1893456000.0
    assert said.written({}) is None
    assert {kind for kind, _ in said.kinds} == {
        "input",
        "output",
        "cache_read",
        "cache_write",
    }
    assert not said.everywhere
    assert said.hour is None
