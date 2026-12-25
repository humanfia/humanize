"""Runners outliving the daemon that started them, and a runner dying under its runs.

Each host is a flow runner of its own, apart from the daemon: a daemon killed outright leaves
every run going, and the runner dials the next daemon, which takes it on; a runner killed
outright is settled by the daemon, which writes down that its epic failed -- the daemon of the
moment, or the next one where none was there.
"""

from __future__ import annotations

import os
import shlex
import signal
import socket
from contextlib import closing
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from hmz.daemon import carrying, linked
from hmz.daemon._internal import where
from hmz.daemon._internal.reach import local
from hmz.daemon._internal.reach.pipes import StreamPipe
from hmz.daemon._internal.rpc import PROTOCOL, Peer, hello
from hmz.daemon.routing import Router
from hmz.runtime import Holding, Host, epic
from hmz.sdk import Refused
from hmz.sdk.client import Client
from tests.support.doubles_core import AGENT
from tests.support.doubles_daemon import (
    SAYS,
    Heard,
    hosting,
    project,
    until,
    written,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

    from hmz.sdk.families.epics import Attached

pytestmark = [
    pytest.mark.timeout(120),
]


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    at = project(tmp_path, monkeypatch)
    written(at, "says", SAYS)
    with hosting():
        yield at


def _record(workspace: Path) -> Path:
    return where.hosted(where.at(), where.workspace(workspace), "")


def _going(held: local.Daemon) -> Heard:
    """Starts `says`, which waits for a file `go`, and comes back once it is going."""
    heard = Heard()
    link = held.link(name="starter")
    link.heard(heard)
    assert link.start("./says", "the parser", budget={"cost": 1})["run"] == 1
    assert until(lambda: heard.of("started"))
    assert until(lambda: epic.epics(Path.cwd()))
    return heard


def test_a_daemon_killed_outright_leaves_the_run_going_for_the_next_one(
    workspace: Path,
) -> None:
    held = local.host()
    _going(held)
    first = where.held(where.at())["pid"]

    os.kill(first, signal.SIGKILL)
    assert until(lambda: not where.alive(first))

    assert held.alive, "the host went with its daemon"
    (going,) = epic.epics(workspace)
    assert epic.going(going)
    again = local.host()
    assert where.held(where.at())["pid"] != first
    assert again.pid == held.pid, "the next daemon started another host"

    heard = Heard()
    with again.link(name="back") as link:
        link.heard(heard)
        (workspace / "go").write_text("")
        assert until(lambda: heard.of("ended"))
    assert heard.of("ended")[0]["how"] == "done"
    assert "the parser printed" in [one.get("text") for one in heard.of("printed")]


def _session(daemon: Router) -> StreamPipe:
    """A local connection to the daemon, one pipe each way."""
    incoming, writing = os.pipe()
    reading, outgoing = os.pipe()
    daemon.admit(StreamPipe(incoming, outgoing, trusted=True))
    return StreamPipe(reading, writing, trusted=True)


def _refused_start(link: Attached, machine: str) -> None:
    with pytest.raises(Refused) as error:
        link.start("./says", "second", budget={"cost": 1})
    assert error.value.code == 409
    message = str(error.value)
    assert "earlier release" in message
    assert f"pid {os.getpid()}" in message
    assert "once its runs end" in message.lower()
    stop = f"hmz host stop -w {shlex.quote(link.workspace)}"
    if link.slot:
        stop += f" --slot {link.slot}"
    assert f"`{stop}` on the daemon's machine ({machine})" in message
    with pytest.raises(Refused) as aside:
        link.aside(runs=AGENT)
    assert (aside.value.code, str(aside.value)) == (409, message)


@pytest.mark.parametrize(
    ("version", "slot"),
    [(None, ""), ("0.0.0.dev0", "exec:ab"), (carrying.RELEASE, "")],
)
def test_an_adopted_runner_keeps_its_epic_but_needs_this_release_to_start_another(
    workspace: Path, version: str | None, slot: str
) -> None:
    # Even a checkout (0.0.0) is newer than 0.0.0.dev0. Speak the runner's hello
    # ourselves so we can also leave the version out as older runners did.
    named = where.workspace(workspace)
    said = {
        "workspace": named,
        "slot": slot,
        "pid": os.getpid(),
        "started": where.now(),
        "protocol": PROTOCOL,
    }
    if version is not None:
        said["version"] = version
    with (
        closing(Host(Holding(), slot)) as host,
        closing(Router(where.at(), socket.socket(socket.AF_UNIX))) as daemon,
        closing(Peer(_session(daemon), carrying.Carrier(host, said).serve)) as runner,
        Client.over(_session(daemon)) as client,
    ):
        with linked(host) as original:
            original.start("./says", "first", budget={"cost": 1})
        machine = hello(runner, "runner", "runner", timeout=10)["machine"]
        runner.call("runners.hello", said, timeout=10)
        with client.epics.attach(named, slot=slot) as link:
            assert link.status()["state"] == "running"
            if version != client.version:
                _refused_start(link, machine)
            (workspace / "go").touch()
            assert until(lambda: link.status()["state"] == "idle")
            assert link.status()["ended"]["how"] == "done"
            if version == client.version:
                assert link.start("./says", "second", budget={"cost": 1}).run == 2
            else:
                _refused_start(link, machine)


def _settled(workspace: Path, record: Path) -> None:
    """Checks that the runner's record is gone and its epic written down as failed."""
    assert until(lambda: not record.exists())
    (failed,) = epic.epics(workspace)
    assert until(lambda: not epic.going(failed))
    ran = epic.read(failed)
    assert ran is not None
    assert ran.how == "failed"
    assert "the runner running this died" in (failed / "host.log").read_text()


def test_a_runner_killed_outright_is_settled_and_its_epic_failed(
    workspace: Path,
) -> None:
    held = local.host()
    _going(held)
    record = _record(workspace)
    assert where.recorded(record)["pid"] == held.pid

    os.kill(held.pid, signal.SIGKILL)

    _settled(workspace, record)
    assert until(lambda: not held.alive)


def test_a_runner_that_died_with_no_daemon_is_settled_by_the_next_one(
    workspace: Path,
) -> None:
    held = local.host()
    _going(held)
    record = _record(workspace)
    first = where.held(where.at())["pid"]
    os.kill(first, signal.SIGKILL)
    assert until(lambda: not where.alive(first))

    os.kill(held.pid, signal.SIGKILL)
    assert until(lambda: not where.running(record))
    assert record.exists()
    local.start()
    assert local.daemons() == []

    _settled(workspace, record)
