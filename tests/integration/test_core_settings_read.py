"""The settings a person alone writes that nothing else here holds, each read as documented.

`test_core_settings_schema` names, for each key Humanize reads and never writes, the test that
holds it: these are the ones held here, by what a daemon and a client do under the setting.
"""

from __future__ import annotations

import getpass
import time
import tomllib
from typing import TYPE_CHECKING

import pytest

from hmz.sdk._internal.places import config
from hmz.sdk._internal.reach import local
from hmz.sdk._internal.rpc import RpcError
from hmz.sdk.client import Client
from tests.support import doubles_core
from tests.support.doubles_daemon import (
    dialed,
    hosting,
    paired,
    project,
    until,
    written,
)
from tests.support.homes import setting

if TYPE_CHECKING:
    from pathlib import Path

    from hmz.sdk._internal.rpc import Peer

pytestmark = [pytest.mark.timeout(120), pytest.mark.usefixtures("daemon")]

#: How long a daemon told to ask no harness is watched for asking one.
_WATCHED = 3.0

#: What a paired device that asks for a terminal is told.
_PAIRED = (
    "Terminals are off for sessions authenticated by a secret; "
    "turn on envs.paired_terminals."
)

#: Holds the workspace as an environment until it is stopped.
HOLDS = """
import asyncio

from hmz.flows import AgentCollection, EnvCollection, FlowParams, LocalEnv, flow


class Envs(EnvCollection):
    code: LocalEnv


@flow(agents=AgentCollection, envs=Envs, params=FlowParams, name="holds")
async def holds(task, *, agents, envs, params, ctx):
    while True:
        await asyncio.sleep(0.05)
"""


@pytest.mark.parametrize("scans", [True, False])
def test_a_daemon_asks_each_harness_what_it_runs_as_it_starts_unless_told_not_to(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    scans: bool,
) -> None:
    doubles_core.install(tmp_path, monkeypatch)
    asked = tmp_path / "bin" / "models-asked"
    setting("scan_harnesses", value=scans)

    with Client.local() as client:
        if scans:
            assert until(asked.exists)
            assert until(
                lambda: "claude/claude-opus-4-1" in client.nous.list().concrete
            )
            return
        time.sleep(_WATCHED)
        assert not asked.exists()
        # It is only as it starts: whoever asks for a scan is given one.
        assert "claude/claude-opus-4-1" in client.nous.scan().concrete
        assert asked.exists()


@pytest.mark.parametrize("said", ["Ada", ""])
def test_a_client_that_gives_no_name_goes_by_the_one_set_or_the_login_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, said: str
) -> None:
    project(tmp_path, monkeypatch)
    setting("name", value=said)

    with hosting():
        held = local.host()
        with held.link(kind="cli"), held.link(name="Grace", kind="tui"):
            assert [one["name"] for one in held.status()["clients"]] == [
                f"{said or getpass.getuser()}@cli",
                "Grace",
            ]


#: One machine of each kind as 0.4.5 and 0.5 wrote it, every field of its driver's with it, and as
#: earlier ones did, with where a harness ran.
_EARLIER = """\
[runtimes.ssh.gpu]
host = "gpu.lab"
user = "me"
port = 2222
identity_file = "~/.ssh/id"
proxy_jump = "jump.lab"
options = {ConnectTimeout = "5"}
alias = ""
config = ""
path = []
made = "typed"
workdir = "/srv/x"
fallback = ["docker:box"]

[runtimes.ssh.older]  # from before a flow said so
host = "older.lab"
harness = "local"
affinity = ["self", "local"]

[runtimes.docker.box]
endpoint = "ssh:gpu"
tls_dir = ""
container = ""
exec_user = ""
exec_env = []
exec_wrapper = []
image = "python:3.12"
runtime = ""
run_args = ["--init"]
name_prefix = ""
cpus = 4.0
memory = 1073741824
gpus = ["0"]
gpu_memory = 0
max_containers = 2
made = "typed"
fallback = []

[runtimes.swarm.hive]
endpoint = "local"
tls_dir = ""
image = "python:3.12"
run_args = []
name_prefix = ""
cpus = 0.0
memory = 0
gpu_resource = ""
constraints = ["node.role==worker"]
max_tasks = 0
made = "typed"
fallback = []

[runtimes.swarm.hive.nodes]
one = "gpu"

[runtimes.apple-container.mac]
image = "python:3.12"
run_args = []
cpus = 0.0
memory = 0
max_containers = 0
made = "typed"
fallback = []

[runtimes.slurm.hpc]
partition = "gpu"
account = ""
qos = ""
time = "1:00:00"
constraint = ""
cpus = 0.0
memory = 0
max_jobs = 0
max_wait = 0
python = "/usr/bin/python3"
run_args = []
via = "tcp"
made = "typed"
fallback = ["ssh:gpu"]
"""


def test_machines_under_the_table_of_earlier_releases_are_there_once_it_is_renamed() -> (
    None
):
    """settings.schema.json: `machines` is the one table read.

    `runtimes` is kept as every key the schema does not name; renamed by hand, each entry in it
    is good as it is.
    """
    at = config() / "settings.toml"
    before = at.read_text() + "\n"
    at.write_text(before + _EARLIER)

    with Client.local() as client:
        assert client.machines.list().machines == ()
        client.machines.set("ssh", "new", {"host": "new.lab"})
        assert [one.name for one in client.machines.list().machines] == ["new"]
        client.machines.remove("ssh", "new")
        assert _EARLIER in at.read_text()

        at.write_text(at.read_text().replace("[runtimes.", "[machines."))
        found = client.machines.list().machines
        assert [(one.driver, one.name) for one in found] == [
            ("apple-container", "mac"),
            ("docker", "box"),
            ("slurm", "hpc"),
            ("ssh", "gpu"),
            ("ssh", "older"),
            ("swarm", "hive"),
        ]
        (hpc,) = (one for one in found if one.driver == "slurm")
        assert not {"python", "via"} & dict(hpc.config).keys()
        # Its driver reads it as it is in the file. There is no Slurm here, which is as far as it
        # gets: that a setting is no longer one is not what stops it.
        checked = client.machines.check("slurm", "hpc")
        assert "python" not in checked.said
        assert "via" not in checked.said
        for one in found:
            # Whose driver takes each as it is: a machine is held to its `Config` as it is saved.
            client.machines.set(
                one.driver,
                one.name,
                dict(one.config),
                workdir=one.workdir,
                fallback=list(one.fallback),
                replace=True,
            )
        assert client.machines.list().machines == found
    held = tomllib.loads(at.read_text())["machines"]
    hpc = held["slurm"]["hpc"]
    assert not {"python", "via"} & hpc.keys()
    assert (hpc["partition"], hpc["time"], hpc["fallback"]) == (
        "gpu",
        "1:00:00",
        ["ssh:gpu"],
    )
    assert held["ssh"]["older"] == {"host": "older.lab", "fallback": []}


def _attached(peer: Peer, workspace: Path) -> str:
    """The subscription of a session attached to the host held in `workspace`."""
    said = peer.call(
        "epic.attach", {"workspace": str(workspace), "replay": False}, timeout=30
    )
    return str(said["sub"])


def test_a_session_admitted_by_a_secret_has_a_terminal_only_where_the_setting_is_true(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A paired device is refused with 409, and nothing is started."""
    at = project(tmp_path, monkeypatch)
    written(at, "holds", HOLDS)
    size = {"cols": 80, "rows": 24}
    with hosting():
        with local.host().link(name="starter") as link:
            link.start("./holds", "forever", budget={"cost": 1})
        with Client.local() as near, near.envs.attached(str(at)) as host:
            # Its workspace may be listed before what the flow calls its environments.
            assert until(lambda: [one.role for one in host.envs()] == ["code"])
            (env,) = host.envs()
            terminals = host.env("code").terminals
            near.secrets.generate("laptop")
            afar, here = paired("laptop"), dialed()
            theirs = {"sub": _attached(afar, at)}
            ours = {"sub": _attached(here, at)}
            term = here.call(
                "env.term.open", {**ours, "env": env.id, **size}, timeout=30
            )["term"]

            for held in (None, "yes", False):
                if held is not None:
                    setting("envs", "paired_terminals", value=held)
                for method, said in (
                    ("env.term.open", {"env": env.id, **size}),
                    ("env.term.open", {"env": env.id, **size, "term": term}),
                    ("env.term.input", {"term": term, "data": "ZXhpdAo="}),
                ):
                    with pytest.raises(RpcError) as refused:
                        afar.call(method, {**theirs, **said}, timeout=30)
                    assert (refused.value.code, refused.value.message) == (
                        409,
                        _PAIRED,
                    )
                assert [(one.term, one.alive) for one in terminals.list()] == [
                    (term, True)
                ]

            setting("envs", "paired_terminals", value=True)
            opened = afar.call(
                "env.term.open", {**theirs, "env": env.id, **size}, timeout=30
            )["term"]
            assert {one.term for one in terminals.list()} == {term, opened}
            # What it types is run: this ends the shell.
            afar.call(
                "env.term.input",
                {**theirs, "term": opened, "data": "ZXhpdAo="},
                timeout=30,
            )
            assert until(
                lambda: (
                    opened not in {one.term for one in terminals.list() if one.alive}
                )
            )
