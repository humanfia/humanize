"""The settings a person alone writes that nothing else here holds, each read as documented.

`test_core_settings_schema` names, for each key Humanize reads and never writes, the test that
holds it: these are the ones held here, by what a daemon and a client do under the setting.
"""

from __future__ import annotations

import getpass
import time
from typing import TYPE_CHECKING

import pytest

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


def test_a_runtime_written_under_the_old_name_of_the_table_is_read() -> None:
    setting("runtimes", "ssh", "gpu", "host", value="gpu.lab")
    setting("runtimes", "ssh", "gpu", "workdir", value="/srv/x")

    with Client.local() as client:
        (one,) = client.runtimes.list().runtimes
        assert (one.driver, one.name, one.workdir) == ("ssh", "gpu", "/srv/x")
        assert one.config["host"] == "gpu.lab"


def _attached(peer: Peer, workspace: Path) -> str:
    """The subscription of a session attached to the host held in `workspace`."""
    said = peer.call(
        "epic.attach", {"workspace": str(workspace), "replay": False}, timeout=30
    )
    return str(said["sub"])


def test_a_session_admitted_by_a_secret_has_a_terminal_only_where_the_setting_is_true(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-DAEMON-033: a paired device is refused with 409, and nothing is started."""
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
