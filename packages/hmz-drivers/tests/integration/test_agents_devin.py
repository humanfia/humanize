"""Devin CLI driven through `DevinAgent` against a stand-in `devin` executable on PATH."""

from __future__ import annotations

import json
import subprocess
import threading
import time
from pathlib import Path

import pytest
from pydantic import BaseModel

from devin_driver.devin_agent import (
    DevinAgent,
    DevinAgentConfig,
)
from hmz.coganchor import backends, harnessed, providers
from hmz.coganchor.agents import ReflectiveTool
from hmz.coganchor.fence import Fence
from hmz.drivers._internal.model.accounts import Provider
from tests.support.doubles_agents import Standins, kinds, standins

from ..support.owner_here import Here, owning

#: An open fence so the stand-in runs directly while exercising fenced mode & isolated config.
OPEN = Fence(write=("/",), online=True)

#: What it still reads of what is not its own: the instructions of the project.
AGENTS = "agents_standard"


class Word(BaseModel):
    """What the flow's tool takes."""

    word: str


def _shouting(given: Word) -> str:
    return given.word.upper()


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
    servers = []
    while raw := sys.stdin.readline():
        asked = json.loads(raw)
        at, method = asked.get("id"), asked.get("method")
        if method == "initialize":
            out({"jsonrpc": "2.0", "id": at, "result": {"protocolVersion": 1}})
        elif method == "session/new":
            servers = asked["params"]["mcpServers"]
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
            servers = asked["params"]["mcpServers"]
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
            if text == "servers":
                text = ",".join(" ".join([one["name"], one["command"]]) for one in servers)
            if text == "asks":
                out({
                    "jsonrpc": "2.0",
                    "id": "asks-1",
                    "method": "session/request_permission",
                    "params": {"options": [
                        {"optionId": "yes", "kind": "allow_once"},
                        {"optionId": "no", "kind": "reject_once"},
                    ]},
                })
                text = json.loads(sys.stdin.readline())["result"]["outcome"]["optionId"]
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
def standin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Standins:
    held = standins(tmp_path, monkeypatch)
    held.install("devin", DEVIN)
    return held


@pytest.fixture(params=["its owner", "itself"])
def devin(
    request: pytest.FixtureRequest,
    standin: Standins,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Standins:
    """The CLI, started by the owner, or as in a copy of the driver's package by the engine."""
    if request.param == "its owner":
        owning(DevinAgent, "devin", tmp_path, monkeypatch)
    return standin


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


def _isolated(argv: list[str]) -> dict[str, bool]:
    """Where the configuration that a `devin` was started with has it import rules from."""
    named = Path(argv[argv.index("--config") + 1])
    return json.loads(named.read_text(encoding="utf-8"))["read_config_from"]


@pytest.mark.usefixtures("standin")
def test_sessions_kept_under_no_directory_that_is_named_keep_no_turn_from_starting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its owner takes no such path, and no fence could let one through."""
    monkeypatch.setenv("DEVIN_SESSIONS_DIR", "sessions")
    here = Here(tmp_path, "devin")
    agent = DevinAgent(DevinAgentConfig(model="swe-2-1", effort="high"))
    agent.owned = here.session(rules=[("/", "read"), (str(here.at / "work"), "write")])

    assert agent.new()("one") == "bypass:high:one"

    (started,) = here.of("process.start")
    assert all(one.startswith("/") for one in started["needs"]["write"])


@pytest.mark.usefixtures("standin")
def test_an_owner_starts_another_where_one_ended_between_two_turns(
    tmp_path: Path,
) -> None:
    here = Here(tmp_path, "devin")
    agent = DevinAgent(DevinAgentConfig(model="swe-2-1", effort="high"))
    agent.owned = here.session()
    session = agent.new()

    assert session("one") == "bypass:high:one"
    here.loses()
    assert session("two") == "bypass:high:two"

    first, second = (one["argv"] for one in here.of("process.start"))
    assert first == second


@pytest.mark.usefixtures("standin")
def test_an_owner_is_told_what_devin_reaches_beyond_its_permission(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "configs"))
    monkeypatch.setenv("DEVIN_SESSIONS_DIR", str(tmp_path / "sessions"))
    policy = tmp_path / "system.json"
    policy.write_text('{"enterprise_host": "corp.example:9443"}', encoding="utf-8")
    monkeypatch.setattr("devin_driver.devin_agent._SYSTEM_POLICY", policy)
    signed = tmp_path / "data/devin/credentials.toml"
    signed.parent.mkdir(parents=True)
    signed.write_text('devin_api_url = "https://api.example"', encoding="utf-8")
    here = Here(tmp_path, "devin")
    agent = DevinAgent(DevinAgentConfig(model="swe-2-1", effort="high"))
    agent.owned = here.session(rules=[("/", "read"), (str(here.at / "work"), "write")])
    session = agent.new()

    assert session("one") == "bypass:high:one"

    (started,) = here.of("process.start")
    assert started["needs"] == {
        "read": [str(policy)],
        "write": [
            *(str(tmp_path / one) for one in ("data/devin", "configs/devin")),
            str(Path.home() / ".cache/devin"),
            str(tmp_path / "sessions"),
        ],
        "hosts": ["corp.example:9443", "api.example"],
    }
    assert not started.get("native")
    # Its configuration is among what is given the CLI, which no program of it writes.
    assert str(tmp_path / "s1/given") in started["argv"][2]
    assert not any(
        said for name, said in _isolated(started["argv"]).items() if name != AGENTS
    )
    assert not here.of("home.open")


@pytest.mark.usefixtures("standin")
@pytest.mark.parametrize(
    ("moved", "named", "reached"),
    [
        (False, "flows", ["work.example"]),
        (True, "flows", None),
        (True, "work", ["work.example"]),
    ],
)
def test_an_owner_reaches_the_hosts_of_the_account_and_none_that_a_flow_names(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    moved: bool,
    named: str,
    reached: list[str] | None,
) -> None:
    """Nor one of the account's that Devin, moved to another sign-in, does not use.

    The user's own sign-in names one that no turn of an account's is to reach.
    """
    mine = tmp_path / "home/.local/share/devin/credentials.toml"
    mine.parent.mkdir(parents=True)
    mine.write_text('devin_api_url = "https://mine.example"', encoding="utf-8")
    flows = tmp_path / "flows/devin/credentials.toml"
    flows.parent.mkdir(parents=True)
    flows.write_text(
        f'devin_api_url = "https://{named}.example"\nwebapp_host = "flows.example"',
        encoding="utf-8",
    )
    account = Provider("devin", "work", way="login")

    def finds(_cli: str, _name: str) -> Provider:
        return account

    monkeypatch.setattr(providers, "find", finds)
    signed = providers.at(account) / "home/credentials.toml"
    signed.parent.mkdir(parents=True)
    signed.write_text('devin_api_url = "https://work.example"', encoding="utf-8")
    here = Here(tmp_path, "devin")
    agent = DevinAgent(
        DevinAgentConfig(model="swe-2-1", effort="high", provider="work")
    )
    agent.owned = here.session(rules=[("/", "read")])
    if moved:
        agent.env_vars = {"XDG_DATA_HOME": str(tmp_path / "flows")}

    assert agent.new()("one") == "bypass:high:one"

    (started,) = here.of("process.start")
    assert started["needs"].get("hosts") == reached
    assert str(flows.parent) not in started["needs"]["write"]


@pytest.mark.usefixtures("standin")
def test_an_owner_has_it_write_where_its_account_says_and_not_where_a_flow_does(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    account = Provider(
        "devin", "work", way="login", env={"XDG_CONFIG_HOME": str(tmp_path / "theirs")}
    )

    def finds(_cli: str, _name: str) -> Provider:
        return account

    monkeypatch.setattr(providers, "find", finds)
    here = Here(tmp_path, "devin")
    agent = DevinAgent(
        DevinAgentConfig(model="swe-2-1", effort="high", provider="work")
    )
    agent.owned = here.session(rules=[("/", "read")])
    for flows in ({}, {"XDG_CONFIG_HOME": str(tmp_path / "flows")}):
        agent.env_vars = flows
        assert agent.new()("one") == "bypass:high:one"
        written = here.of("process.start")[-1]["needs"]["write"]
        assert str(tmp_path / "theirs/devin") in written
        assert not any(one.startswith(str(tmp_path / "flows")) for one in written)


@pytest.mark.usefixtures("standin")
def test_a_sign_in_that_lies_in_the_project_opens_no_host(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    here = Here(tmp_path, "devin")
    agent = DevinAgent(DevinAgentConfig(model="swe-2-1", effort="high"))
    agent.owned = here.session(rules=[("/", "read")])
    within = Path(agent.runs.cwd if agent.runs else "") / "kept"
    theirs = within / "devin/credentials.toml"
    theirs.parent.mkdir(parents=True)
    theirs.write_text('devin_api_url = "https://theirs.example"', encoding="utf-8")
    monkeypatch.setenv("XDG_DATA_HOME", str(within))

    assert agent.new()("one") == "bypass:high:one"

    (started,) = here.of("process.start")
    assert "hosts" not in started["needs"]


@pytest.mark.usefixtures("standin")
def test_an_owner_that_holds_it_to_nothing_has_every_tool_run_unasked(
    tmp_path: Path,
) -> None:
    here = Here(tmp_path, "devin")
    agent = DevinAgent(DevinAgentConfig(model="swe-2-1", effort="high"))
    agent.owned = here.session()
    session = agent.new()

    assert session("asks") == "bypass:high:yes"
    assert "--config" in here.of("process.start")[0]["argv"]


@pytest.mark.usefixtures("standin")
def test_an_owner_serves_it_the_flows_tools(tmp_path: Path) -> None:
    here = Here(tmp_path, "devin")
    agent = DevinAgent(DevinAgentConfig(model="swe-2-1", effort="high"))
    agent.owned = here.session()
    session = agent.new()
    session.offers([ReflectiveTool("shout", "Shouts a word.", _shouting, Word)])

    assert session("servers") == "bypass:high:humanize tools"


@pytest.mark.usefixtures("standin")
def test_an_owner_that_runs_it_elsewhere_is_given_no_file_of_this_machine(
    tmp_path: Path,
) -> None:
    here = Here(tmp_path, "devin")
    agent = DevinAgent(DevinAgentConfig(model="swe-2-1", effort="high"))
    agent.owned = here.session(where="there", given=None, unpacked=None)

    assert agent.new()("one") == "bypass:high:one"
    assert "--config" not in here.of("process.start")[0]["argv"]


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
