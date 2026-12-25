"""`settings.toml` against `protocol/daemon/schemas/settings.schema.json`, which is normative.

The schema is checked as a schema; the file every writer of the settings writes, into a home
of the test's own, is checked against it; and the keys the schema names are checked against the
keys the code reads and writes, in both directions: a key one side has and the other has not is
a defect of the schema.
"""

from __future__ import annotations

import dataclasses
import importlib
import inspect
import json
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import pytest
from jsonschema import Draft202012Validator

from hmz.coganchor import backends, nous
from hmz.coganchor.machines import store
from hmz.daemon._internal import settings as kept
from hmz.daemon._internal.model import machines
from hmz.daemon._internal.model.look import APPEARANCES
from hmz.daemon._internal.model.notices import KINDS
from hmz.daemon._internal.model.nous import POLICIES as WAITS
from hmz.daemon._internal.model.nous import Graph, Node, Nous, chain
from hmz.daemon._internal.places import config
from hmz.daemon._internal.reach.daemons import Daemons
from hmz.daemon._internal.words import LANGUAGES
from hmz.daemon.api import settings as written
from hmz.runtime import Hmz
from hmz.runtime.kept import Runs
from hmz.runtime.settings import POLICIES, Settings, Target
from hmz.tui import own

if TYPE_CHECKING:
    from collections.abc import Mapping

#: The schema, as prot publishes it.
SCHEMA = (
    Path(__file__).resolve().parents[2] / "protocol/daemon/schemas/settings.schema.json"
)

#: The top-level keys hmz reads and never writes -- `sandbox` and `envs`, and `fallbacks`, which
#: an earlier release wrote -- each with the module that reads it.
UNWRITTEN = {
    "sandbox": "hmz.coganchor.fence",
    "envs": "hmz.daemon.methods",
    "fallbacks": "hmz.coganchor.nous",
    "releases": "hmz.coganchor.releases",
    "prices": "hmz.coganchor.prices",
    "strict_cost_caps": "hmz.runtime.runner",
    "scan_harnesses": "hmz.daemon.api.nous",
    "sessions_in_epic": "hmz.coganchor.agents.base",
    "watchdog": "hmz.coganchor.agents.watchdog",
    "name": "hmz.daemon._internal.reach.link",
    "ssh_reuse": "hmz.daemon._internal.reach.ssh",
    "coganchor": "hmz.coganchor.binary",
    "runtimes": "hmz.daemon._internal.settings",
}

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


def _written(workspace: Path) -> dict[str, Any]:
    """The file once every writer of the settings has written what it writes."""
    here = Settings(workspace)
    here.detailing(on=True)
    here.answers(enable_sentry=False)
    here.ai_chan = "claude/opus"
    here.every_epic = True
    here.harness_sessions = True
    here.chat_prefer = "flow"
    here.chat_agent = Runs("claude/opus:high", "work")
    here.back_up_to(
        [Target("main", "git@example.com:me/epics.git", policies=("session", "end"))],
        ["main"],
    )
    here.remember(
        "goal",
        {"builder": Runs("codex/gpt-5:auto")},
        {"work": "local/x"},
        {"rounds": 3},
        {"duration": "PT1H", "cost": 5.0, "output_tokens": 1000, "graceful": True},
        profile_flow=True,
        profile_environment=True,
        backup=["main"],
    )
    other = workspace.parent / "other"
    other.mkdir()
    Settings(other).keeps()
    nous.put(Nous("claude/opus", tries=2, then=chain(["codex/gpt-5"])))
    nous.put(
        Nous(
            "pool",
            graph=Graph(
                "a",
                (
                    Node(
                        "a",
                        balance="shuffle",
                        among=(("claude/opus", 2), ("codex/gpt-5", 1)),
                        on=(("*", "b"),),
                    ),
                    Node("b", use="claude/sonnet"),
                ),
            ),
        )
    )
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
    backends.remember("", ["my-agent", "--acp"])
    for driver, fields in (
        (machines.SSH, {"host": "gpu.example", "user": "me", "port": 22}),
        (machines.DOCKER, {"image": "python:3.12", "gpus": ["0"]}),
        (
            machines.SWARM,
            {"image": "python:3.12", "constraints": ["node.role==worker"]},
        ),
        (machines.APPLE_CONTAINER, {"image": "python:3.12"}),
        (machines.SLURM, {"partition": "gpu", "time": "1:00:00"}),
    ):
        store.add(machines.new(driver, "r1", **fields))
    Daemons().write(
        "box",
        {
            "routes": ["ssh://box", "tcp://box:7000"],
            "secret": "abcd-efgh-ijkl-mnop-qrst-uvwx-yz23-4567",
        },
    )
    # What a frontend keeps of its own, through the daemon: its notices and its look; and
    # how a flow given by its path is set up, which only the daemon writes for it.
    written.write(
        Hmz(workspace),
        {
            "notifications": {"kinds": {"done": False}, "system": True},
            "look": {"theme": "humanize", "appearance": "dark", "language": "en"},
            "flow": "./flows/review.py:main",
            "remembered": {
                "agents": {"coder": "claude@work/opus:high"},
                "envs": {"box": "local/srv"},
                "params": {"rounds": 2},
                "budget": {"duration": "PT30M", "cost": "Infinity"},
                "profile_environment": True,
                "backup": [],
            },
        },
    )
    kept.changes(
        lambda held: held.update(
            listen=["tcp://127.0.0.1:0", "p2p"],
            ice_servers=[
                {"urls": "stun:stun.example.com:3478"},
                {"urls": ["turn:turn.example.com"], "username": "u", "credential": "c"},
            ],
        )
    )
    with (config() / "settings.toml").open("rb") as file:
        return tomllib.load(file)


def test_the_schema_is_a_2020_12_schema() -> None:
    schema = _schema()

    Draft202012Validator.check_schema(schema)

    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"


def test_what_every_writer_writes_is_valid(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()

    assert _errors(_written(workspace)) == []


@pytest.mark.parametrize("fixture", FIXTURES)
def test_what_the_suite_writes_by_hand_is_valid(fixture: str) -> None:
    assert _errors(tomllib.loads(fixture)) == []


def test_the_schema_names_the_top_level_keys_the_code_has(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    read = {
        key
        for key, module in UNWRITTEN.items()
        if f'"{key}"' in inspect.getsource(importlib.import_module(module))
    }

    assert read == set(UNWRITTEN)
    assert _props(_schema()) == set(_written(workspace)) | read


#: A settings file an earlier release wrote, each runtime as its driver's own record held it.
_KEPT_BEFORE = """\
[runtimes.ssh.gpu]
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

[runtimes.docker.box]
endpoint = "local"
tls_dir = ""
gpus = ["0", "1"]
cpus = 4.0
memory = 0
workdir = ""
fallback = []
made = "typed"

[runtimes.toy.t]
key = "value"
"""


def test_a_runtime_of_any_driver_is_its_config_beside_humanizes_own() -> None:
    runtimes = _schema()["properties"]["runtimes"]
    (entry,) = runtimes["patternProperties"].values()

    assert runtimes["additionalProperties"] is False
    assert entry == {"$ref": "#/$defs/driverRuntimes"}
    assert _errors(tomllib.loads(_KEPT_BEFORE)) == []
    assert _errors({"runtimes": {"local": {"x": {}}}}) != []
    assert _errors({"runtimes": {"toy": {"t": {"workdir": "relative"}}}}) != []


def test_the_nested_keys_are_the_codes(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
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
    assert set(defs["target"]["properties"]["policies"]["items"]["enum"]) == set(
        POLICIES
    )
    assert _props(defs["target"]) == set(Target._fields)
    assert "machines.drivers" in top["machines"]["description"]
