"""`settings.toml` against `protocol/daemon/schemas/settings.schema.json`, which is normative.

The schema is checked as a schema; the file the daemon and each program beside it writes, into
a home of the test's own, is checked against it; and the keys the schema names are checked
against the keys written and the ones a person alone writes, in both directions: a key one side
has and the other has not is a defect of the schema.
"""

from __future__ import annotations

import ast
import dataclasses
import json
import re
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import pytest
from jsonschema import Draft202012Validator

from hmz.sdk._internal import settings as kept
from hmz.sdk._internal.model.notices import KINDS
from hmz.sdk._internal.model.nous import POLICIES as WAITS
from hmz.sdk._internal.places import config
from hmz.sdk._internal.reach.daemons import Daemons
from hmz.sdk.client import Client
from hmz.sdk.families.settings import Target
from hmz.tui import own
from hmz.tui.model.look import APPEARANCES
from hmz.tui.words import LANGUAGES
from tests.support.doubles_core import AGENT, install, write_flow
from tests.support.homes import QUIET

if TYPE_CHECKING:
    from collections.abc import Mapping

pytestmark = pytest.mark.usefixtures("daemon")

#: The checkout this is in.
ROOT = Path(__file__).resolve().parents[2]

#: The schema, as prot publishes it.
SCHEMA = ROOT / "protocol/daemon/schemas/settings.schema.json"

#: The top-level keys Humanize reads and never writes, each with the file and the test that hold
#: what is read of it.
UNWRITTEN = {
    "sandbox": (
        "tests/integration/test_daemon_cli_notices.py",
        "test_ai_chan_is_talked_to_renamed_and_forgotten",
    ),
    "envs": (
        "tests/integration/test_core_settings_read.py",
        "test_a_session_admitted_by_a_secret_has_a_terminal_only_where_the_setting_is_true",
    ),
    "releases": (
        "tests/integration/test_daemon_cli.py",
        "test_a_daemon_asked_for_the_newest_release_learns_it_before_it_says_hello",
    ),
    "prices": (
        "tests/integration/test_core_exec.py",
        "test_a_price_that_is_not_a_number_refuses_the_run_before_its_first_turn",
    ),
    "strict_cost_caps": (
        "tests/integration/test_core_exec.py",
        "test_strict_cost_caps_refuse_a_route_nobody_prices_before_any_agent_starts",
    ),
    "scan_harnesses": (
        "tests/integration/test_core_settings_read.py",
        "test_a_daemon_asks_each_harness_what_it_runs_as_it_starts_unless_told_not_to",
    ),
    "sessions_in_epic": (
        "tests/integration/test_core_conversations.py",
        "test_a_kept_session_the_clis_home_went_on_with_is_not_put_back",
    ),
    "watchdog": (
        "packages/hmz-drivers/tests/integration/test_agents_codex.py",
        "test_a_turn_that_has_gone_silent_is_ended_by_the_watchdog",
    ),
    "name": (
        "tests/integration/test_core_settings_read.py",
        "test_a_client_that_gives_no_name_goes_by_the_one_set_or_the_login_name",
    ),
    "ssh_reuse": (
        "tests/integration/test_reach_carriers.py",
        "test_ssh_reaches_connect_stdio_spliced_to_the_daemon_there",
    ),
    "connector": (
        "packages/hmz/tests/unit/cli/test_meta_and_control.py",
        "test_the_setting_connector_names_the_program_before_the_path_does",
    ),
    "coganchor": (
        "packages/hmz/tests/unit/cli/test_meta_and_control.py",
        "test_doctor_finds_the_coganchor_that_agents_are_run_with",
    ),
}

#: When an epic may go to a backup target unasked.
WHEN = {"session", "interval", "end"}

#: A flow of one agent and a parameter, for the workspace to be set up with.
GOES = """
from hmz.flows import Agent, AgentCollection, Env, EnvCollection, FlowParams, flow


class Agents(AgentCollection):
    builder: Agent


class Envs(EnvCollection):
    work: Env


class Params(FlowParams):
    rounds: int = 1


@flow(agents=Agents, envs=Envs, params=Params)
async def goes(task, *, agents, envs, params, ctx):
    return task
"""

#: The documents the suite writes by hand as fixtures, beside what the writers write.
FIXTURES = (
    'sandbox = {backend = "bwrap"}\n',
    "details = true\n",
    "listen = []\n",
    '[backup]\ndefaults = ["t"]\n[[backup.targets]]\nname = "t"\nurl = "/tmp/t.git"\n',
)


def _errors(document: Mapping[str, Any]) -> list[str]:
    """Every way `document` is not valid under the schema, each with where."""
    validator: Any = Draft202012Validator(_schema())
    return [
        f"{'/'.join(map(str, one.absolute_path))}: {one.message}"
        for one in validator.iter_errors(document)
    ]


def _schema() -> dict[str, Any]:
    return cast("dict[str, Any]", json.loads(SCHEMA.read_text(encoding="utf-8")))


def _props(node: Mapping[str, Any]) -> set[str]:
    return set(cast("dict[str, Any]", node["properties"]))


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    return install(tmp_path, monkeypatch)


def _written(workspace: Path) -> dict[str, Any]:
    """The file once every writer of the settings has written what it writes."""
    write_flow(workspace / ".hmz" / "flows", "goes", GOES)
    at = str(workspace.resolve())
    with Client.local() as hmz:
        hmz.settings.set(
            workspace=at,
            chat=f"{AGENT}:high",
            prefer="flow",
            details=True,
            harness_sessions=True,
            reports=False,
            backup={
                "targets": [
                    Target(
                        "main",
                        "git@example.com:me/epics.git",
                        "main",
                        ("session", "end"),
                        30,
                    ).sent()
                ],
                "defaults": ["main"],
            },
            listen=["tcp://127.0.0.1:0", "p2p"],
            ice_servers=[
                {"urls": ["stun:stun.example.com:3478"]},
                {
                    "urls": ["turn:turn.example.com"],
                    "username": "u",
                    "credential": "c",
                },
            ],
        )
        # What a frontend keeps of its own, through the daemon: its notices and its look; and
        # how a flow given by its path is set up, which only the daemon writes for it.
        hmz.call(
            "settings.set",
            {
                "workspace": at,
                "every_epic": True,
                "ai_chan": AGENT,
                "notifications": {"kinds": {"done": False}, "system": True},
                "look": {"theme": "humanize", "appearance": "dark", "language": "en"},
                "flow": "./flows/review.py:main",
                "remembered": {
                    "agents": {"coder": f"{AGENT}:high"},
                    "envs": {"box": "local/srv"},
                    "params": {"rounds": 2},
                    "budget": {"duration": "PT30M", "cost": "Infinity"},
                    "profile_environment": True,
                    "backup": [],
                },
            },
        )
        # And how a flow on offer is.
        hmz.call(
            "flows.setup",
            {
                "workspace": at,
                "flow": "@local/goes",
                "agents": {"builder": "codex/gpt-5:auto"},
                "envs": {"work": "local/x"},
                "params": {"rounds": 3},
                "budget": {"cost": 5, "duration": 3600},
                "profile_flow": True,
                "backup": ["main"],
            },
        )
        hmz.nous.set("claude/opus", tries=2, then=["codex/gpt-5"])
        hmz.nous.set(
            "pool",
            graph={
                "start": "a",
                "nodes": [
                    {
                        "id": "a",
                        "balance": "shuffle",
                        "among": [
                            {"nous": "claude/opus", "weight": 2},
                            {"nous": "codex/gpt-5", "weight": 1},
                        ],
                        "on": {"*": "b"},
                    },
                    {"id": "b", "use": "claude/sonnet"},
                ],
            },
        )
        for driver, fields in (
            ("ssh", {"host": "gpu.example", "user": "me", "port": 22}),
            ("docker", {"image": "python:3.12", "gpus": ["0"]}),
            ("swarm", {"image": "python:3.12", "constraints": ["node.role==worker"]}),
            ("slurm", {"partition": "gpu", "time": "1:00:00"}),
            ("apple-container", {"image": "python:3.12"}),
        ):
            hmz.machines.set(driver, "r1", fields)
        # And the project settings of a folder, trusted as they are now.
        hooks = {"Stop": [{"hooks": [{"type": "command", "command": "true"}]}]}
        (workspace / ".claude").mkdir(exist_ok=True)
        (workspace / ".claude" / "settings.json").write_text(
            json.dumps({"hooks": hooks})
        )
        hmz.folders.trust(at)
    # An added harness that declared what it needs is kept as a mapping by the next write.
    kept.changes(
        lambda held: held.update(
            clis={
                "my-agent": {
                    "command": ["x"],
                    "hosts": ["api.example.com"],
                    "state": [],
                }
            }
        )
    )
    kept.changes(
        lambda held: held["clis"]["my-agent"].update(command=["my-agent", "--acp"])
    )
    Daemons().write(
        "box",
        {
            "routes": ["ssh://box", "tcp://box:7000"],
            "secret": "abcd-efgh-ijkl-mnop-qrst-uvwx-yz23-4567",
        },
    )
    with (config() / "settings.toml").open("rb") as file:
        return tomllib.load(file)


def test_the_schema_is_a_2020_12_schema() -> None:
    schema = _schema()

    Draft202012Validator.check_schema(schema)

    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"


def test_what_every_writer_writes_is_valid(workspace: Path) -> None:
    assert _errors(_written(workspace)) == []


@pytest.mark.parametrize("fixture", FIXTURES)
def test_what_the_suite_writes_by_hand_is_valid(fixture: str) -> None:
    assert _errors(tomllib.loads(fixture)) == []


def test_the_schema_names_the_top_level_keys_there_are(workspace: Path) -> None:
    written = set(_written(workspace))

    assert _props(_schema()) == written | set(UNWRITTEN)
    # But for what the suite itself writes, so that the daemon fetches nothing.
    assert written & set(UNWRITTEN) <= {*tomllib.loads(QUIET)}


@pytest.mark.parametrize("key", UNWRITTEN)
def test_a_key_nothing_writes_is_held_by_the_test_named_beside_it(key: str) -> None:
    file, name = UNWRITTEN[key]
    source = (ROOT / file).read_text(encoding="utf-8")
    (held,) = (
        one
        for one in ast.parse(source).body
        if isinstance(one, ast.FunctionDef) and one.name == name
    )

    assert re.search(rf"\b{key}\b", ast.get_source_segment(source, held) or "")


#: The machines as an earlier release wrote them, each as its driver's own record held it, under
#: the one name the table has now.
_KEPT_BEFORE = """\
[machines.ssh.gpu]
host = "gpu.lab"
user = "me"
port = 2222
identity_file = ""
proxy_jump = ""
options = {}
alias = ""
config = ""
workdir = "/srv/x"
fallback = ["docker:box"]
made = "typed"
harness = "local"

[machines.docker.box]
endpoint = "local"
tls_dir = ""
gpus = ["0", "1"]
cpus = 4.0
memory = 0
workdir = ""
fallback = []
made = "typed"

[machines.toy.t]
key = "value"
"""


def test_a_machine_of_any_driver_is_its_config_beside_humanizes_own() -> None:
    machines = _schema()["properties"]["machines"]
    (entry,) = machines["patternProperties"].values()

    assert machines["additionalProperties"] is False
    assert entry == {"$ref": "#/$defs/driverMachines"}
    assert _errors(tomllib.loads(_KEPT_BEFORE)) == []
    assert _errors({"machines": {"local": {"x": {}}}}) != []
    assert _errors({"machines": {"toy": {"t": {"workdir": "relative"}}}}) != []


def test_the_nested_keys_are_the_codes(workspace: Path) -> None:
    written = _written(workspace)
    schema = _schema()
    top, defs = schema["properties"], schema["$defs"]
    cli = next(one for one in defs["cli"]["anyOf"] if one.get("type") == "object")

    assert _props(defs["daemon"]) == set(written["daemons"][0])
    assert _props(cli) == set(written["clis"]["my-agent"])
    assert _props(top["notifications"]["properties"]["kinds"]) == set(KINDS)
    assert _props(top["tui"]) == {one.name for one in dataclasses.fields(own.Kept)}
    assert set(top["tui"]["properties"]["appearance"]["enum"]) == set(APPEARANCES)
    assert set(top["tui"]["properties"]["language"]["enum"]) == {"", *LANGUAGES}
    assert set(defs["policy"]["enum"]) == {one.name for one in WAITS}
    assert set(defs["target"]["properties"]["policies"]["items"]["enum"]) == WHEN
    assert _props(defs["target"]) == {one.name for one in dataclasses.fields(Target)}
    assert "machines.drivers" in top["machines"]["description"]
