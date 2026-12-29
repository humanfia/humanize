"""Runners outliving the daemon that started them, and a runner dying under its runs.

Each host is a flow runner of its own, apart from the daemon: a daemon killed outright leaves
every run going, and the runner dials the next daemon, which takes it on, wherever that one's
directory is; a runner killed outright is settled by the daemon, which writes down that its epic
failed -- the daemon of the moment, or the next one where none was there.
"""

from __future__ import annotations

import contextlib
import os
import shlex
import shutil
import signal
import socket
import time
from contextlib import closing
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from hmz import where
from hmz.daemon import carrying, linked
from hmz.daemon.routing import Router
from hmz.model import Refused
from hmz.places import machine_path
from hmz.reach import local
from hmz.reach.pipes import StreamPipe
from hmz.rpc import PROTOCOL, Peer, hello
from hmz.runtime import Holding, Host, epic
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
from tests.support.homes import setting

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
    stop = f"hmz run quit -w {shlex.quote(link.workspace)}"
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


@pytest.fixture
def sooner(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Has what is done hourly or daily done at each tick, by daemons and runners started here.

    A runner marks its record as used, and a daemon asks which release is the newest. Told as
    `folds` tells a host process, through a `sitecustomize` of its own.
    """
    at = tmp_path / "sooner"
    at.mkdir()
    (at / "sitecustomize.py").write_text(
        "import sys\n"
        "if 'hmz.daemon.detached' in sys.orig_argv:\n"
        "    from hmz.daemon import carrying, routing\n"
        "    carrying._RETOUCH = routing._REFETCH = 0.0\n"
    )
    monkeypatch.setenv("PYTHONPATH", str(at))


def _ended(pid: int) -> None:
    """Ends a process as a machine going down does, and waits for it."""
    with contextlib.suppress(ProcessLookupError):  # gone by itself, idle
        os.kill(pid, signal.SIGTERM)
    assert until(lambda: not where.alive(pid))


def _taken_on(runner: int) -> int:
    """Starts the next daemon, and answers its pid once it holds a runner left running."""
    local.start()
    assert until(lambda: [one.pid for one in local.daemons()] == [runner])
    return where.held(where.at())["pid"]


@pytest.mark.parametrize("daemon", ["there", "gone"])
@pytest.mark.usefixtures("sooner")
def test_a_runner_makes_no_directory_where_its_own_is_gone_and_is_found_again(
    workspace: Path, daemon: str
) -> None:
    held = local.host()
    _going(held)
    first = where.held(where.at())["pid"]
    runtime = where.at().parent

    # As the user logs out. Without it a machine's directory is in the temporary one.
    shutil.rmtree(runtime)
    temporary = machine_path()
    assert temporary.name == f"hmz-{os.getuid()}"
    if daemon == "gone":
        os.kill(first, signal.SIGKILL)
        assert until(lambda: not where.alive(first))
    # It marks its record twice a second, and dials once a second at least.
    ends = time.monotonic() + 3
    while time.monotonic() < ends:
        assert not temporary.exists()
        time.sleep(0.05)
    if daemon == "there":
        _ended(first)
    assert held.alive

    second = _taken_on(held.pid)
    assert temporary.exists(), "the next daemon keeps its socket there"
    _ended(second)
    shutil.rmtree(temporary)

    # As they log in again.
    runtime.mkdir(mode=0o700)
    third = _taken_on(held.pid)
    (workspace / "go").touch()
    (ran,) = epic.epics(workspace)
    assert until(lambda: not epic.going(ran))

    shutil.rmtree(runtime)
    _ended(held.pid)
    _ended(third)
    assert not temporary.exists()


@pytest.mark.usefixtures("sooner")
def test_a_daemon_makes_no_directory_where_its_own_is_gone(
    workspace: Path, tmp_path: Path
) -> None:
    newest = tmp_path / "newest.json"
    newest.write_text('{"info": {"version": "1.0.0"}}')
    setting("releases", value=str(newest))
    held = local.host()
    _going(held)
    kept = where.at() / "releases.json"
    for _ in range(2):
        assert until(kept.exists), (
            "it asks again and again while its directory is there"
        )
        kept.unlink()
    assert until(kept.exists)
    daemon = where.held(where.at())["pid"]

    # All at once, so that nothing is asked while half of it is there.
    runtime = where.at().parent
    runtime.rename(runtime.with_name("gone"))
    temporary = machine_path()
    try:
        ends = time.monotonic() + 3
        while time.monotonic() < ends:
            assert not temporary.exists()
            time.sleep(0.05)
        assert where.alive(daemon)
    finally:
        # Which nothing else finds now that their directory is gone.
        _ended(daemon)
        _ended(held.pid)
    assert not temporary.exists()
