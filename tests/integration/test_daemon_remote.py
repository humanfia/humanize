"""The daemon of another machine, reached over its routes as `Remotes` reaches it.

Over `ssh`, the other machine is this one under a home of its own, reached by the
stand-in `ssh` of `doubles_ssh`, whose `hmz-connector stdio` starts that home's daemon
as the real one would start the one installed there. Over `tcp`, it is `hmz daemon serve`
under a home of its own, listening on loopback, reached with a secret made in that home.
"""

from __future__ import annotations

import contextlib
import dataclasses
import os
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
from importlib.metadata import version
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from hmz.sdk._internal import where
from hmz.sdk._internal.places import config
from hmz.sdk._internal.reach import SocketPipe, link
from hmz.sdk._internal.reach import connector as connector_bin
from hmz.sdk._internal.reach.daemons import Daemons, Remotes, Unreached
from hmz.sdk._internal.trust import psk
from hmz.sdk._internal.trust.secrets import Secret
from hmz.sdk.client import Client
from tests.support.doubles_daemon import secret, serve_tcp
from tests.support.doubles_ssh import Host, faked, written
from tests.support.homes import places

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

pytestmark = [
    pytest.mark.timeout(180),
]

#: How long a test waits for something another process is doing.
PATIENCE = 60.0

#: A secret no daemon of these tests made.
_OTHER = "abcd-efgh-ijkl-mnop-qrst-uvwx-yz23-4567"


@pytest.fixture
def host(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> Iterator[Host]:
    """The other machine, written down as `box`, with this version's programs."""
    found = faked(tmp_path, monkeypatch, shell=getattr(request, "param", None))
    written(
        {
            "name": "box",
            "routes": ["ssh://me@box.example?option=Compression=yes"],
        }
    )
    yield found
    # The daemon `hmz-connector stdio` started there, which outlives its client.
    pid = where.held(found.tmp / f"hmz-{os.getuid()}").get("pid")
    if isinstance(pid, int):
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGTERM)


def _stands(remotes: Remotes, name: str, *states: str) -> dict[str, str]:
    """How a daemon stands, once it stands as one of `states`."""
    ending = time.monotonic() + PATIENCE
    while (said := remotes.state(name))["state"] not in states:
        assert time.monotonic() < ending, f"{name} never came to {states}: {said}"
        time.sleep(0.05)
    return said


def _gone(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


def _daemons() -> list[dict[str, object]]:
    return tomllib.loads((config() / "settings.toml").read_text())["daemons"]


def test_a_daemon_over_ssh_is_reached_and_attached(host: Host) -> None:
    project = host.home / "project"
    project.mkdir()
    remotes = Remotes()
    try:
        client = remotes.client("box")
        assert remotes.state("box") == {
            "state": "up",
            "detail": "",
            "version": version("hmz"),
        }
        assert client.device == "local"

        with link.remote(remotes, "box", str(project)) as attached:
            assert attached.client
            assert next(iter(attached))["type"]
        client.call("hosts.stop", {"workspace": str(project)})
        told = host.told()
        assert any("Compression=yes" in one for one in told[-1])
        assert host.ran()[-1] == ["connect", version("hmz-sdk")]
        pids = host.pids()
    finally:
        remotes.close()
    assert remotes.state("box")["state"] == "idle"
    assert all(_gone(pid) for pid in pids)


def test_a_daemon_that_cannot_be_reached_says_why(host: Host) -> None:
    del host
    written({"name": "gone", "routes": ["ssh://unreachable.example"]})
    remotes = Remotes()
    try:
        remotes.connect("gone")
        said = _stands(remotes, "gone", "failed")
        assert "Could not resolve hostname" in said["detail"]
        with pytest.raises(Unreached) as unreached:
            remotes.client("gone")
        assert unreached.value.seen["state"] == "failed"
    finally:
        remotes.close()


def test_a_daemon_that_cannot_be_started_there_says_why(host: Host) -> None:
    host.cannot_connect("No space left on device")
    remotes = Remotes()
    try:
        with pytest.raises(Unreached) as unreached:
            remotes.client("box")
        assert unreached.value.seen == {
            "state": "failed",
            "detail": "hmz: the daemon cannot be reached: No space left on device",
            "version": "",
        }
    finally:
        remotes.close()


@pytest.mark.parametrize("host", [None, "tcsh"], ids=["sh", "tcsh"], indirect=True)
def test_programs_of_another_release_there_are_joined_by_this_one_s(
    host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-SDK-015: beside them, and unasked."""
    host.installs("1.0.0")
    host.releases(monkeypatch, "1.2.3")
    remotes = Remotes(install=None)
    seen: set[str] = set()
    try:
        remotes.connect("box")
        while (said := remotes.state("box"))["state"] not in ("up", "failed"):
            seen.add(said["state"])
            time.sleep(0.01)
        assert (said["state"], said["detail"]) == ("up", "")
        assert "asking" not in seen
        assert host.held() == ["1.0.0", "1.2.3"]
        (fetched,) = host.fetched()
        assert "/v1.2.3/hmz-daemon-1.2.3-" in fetched
        assert host.ran()[-1] == ["connect", "1.2.3"]
    finally:
        remotes.close()


def test_a_newer_release_there_is_not_taken_back(
    host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-SDK-015: it stays, beside this one's."""
    host.installs("2.0.0")
    host.releases(monkeypatch, "1.2.3")
    remotes = Remotes()
    try:
        remotes.connect("box")
        assert _stands(remotes, "box", "up", "failed")["state"] == "up"
        assert host.held() == ["1.2.3", "2.0.0"]
    finally:
        remotes.close()


@pytest.mark.parametrize("host", [None, "tcsh"], ids=["sh", "tcsh"], indirect=True)
@pytest.mark.parametrize("there", ["0.5.1", "1.2.3", "2.0.0"])
def test_a_machine_with_an_hmz_alone_is_given_the_programs(
    host: Host, monkeypatch: pytest.MonkeyPatch, there: str
) -> None:
    """REQ-SDK-015 (Its own release's hmz alone): of any release, and nobody is asked."""
    host.has_hmz(there)
    host.releases(monkeypatch, "1.2.3")
    remotes = Remotes(install=None)
    seen: set[str] = set()
    try:
        remotes.connect("box")
        while (said := remotes.state("box"))["state"] not in ("up", "failed"):
            seen.add(said["state"])
            time.sleep(0.01)
        assert (said["state"], said["detail"]) == ("up", "")
        assert "asking" not in seen
        assert host.held() == ["1.2.3"]
        assert host.asked_of_hmz() == {"--version"}
    finally:
        remotes.close()


@pytest.mark.parametrize("there", ["0.5.1", "1.2.3"])
def test_a_machine_with_an_hmz_alone_is_not_reached_where_nothing_is_put_there(
    host: Host, monkeypatch: pytest.MonkeyPatch, there: str
) -> None:
    """REQ-SDK-013 (Only an hmz), INV-TUI-002, INV-WEB-003: it is asked its version alone."""
    host.has_hmz(there)
    host.releases(monkeypatch, "1.2.3")
    with pytest.raises(OSError, match="hmz-connector") as failed:
        Client.named("box", update=False)
    why = f"hmz {there} on box has no hmz-connector, which a connection needs."
    assert str(failed.value) == why
    assert (host.held(), host.fetched()) == ([], [])
    assert host.asked_of_hmz() == {"--version"}


def test_a_machine_with_an_hmz_alone_that_cannot_be_given_them_says_why(
    host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-SDK-013: there is nothing earlier there to carry it."""
    host.has_hmz("0.5.1")
    host.releases(monkeypatch, "1.2.3")
    host.cannot_fetch(monkeypatch)
    remotes = Remotes()
    try:
        remotes.connect("box")
        said = _stands(remotes, "box", "up", "failed")
        assert said["state"] == "failed", said
        assert "hmz-daemon-1.2.3-" in said["detail"]
        assert host.held() == []
        assert host.asked_of_hmz() == {"--version"}
    finally:
        remotes.close()


def test_a_daemon_that_runs_there_is_let_be(
    host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-SDK-015: with the programs it was started from, whatever comes beside them."""
    host.installs("1.0.0")
    host.runs_epics()
    host.releases(monkeypatch, "1.2.3")
    remotes = Remotes()
    try:
        remotes.connect("box")
        assert _stands(remotes, "box", "up", "failed")["state"] == "up"
        assert host.held() == ["1.0.0", "1.2.3"]
    finally:
        remotes.close()


def test_an_update_that_fails_leaves_the_earlier_one_to_carry(
    host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-SDK-013: and `standing` says why."""
    host.installs("1.0.0")
    host.releases(monkeypatch, "1.2.3")
    host.cannot_fetch(monkeypatch)
    remotes = Remotes()
    try:
        remotes.connect("box")
        said = _stands(remotes, "box", "up", "failed")
        assert said["state"] == "up", said
        assert said["detail"].startswith(
            "hmz 1.0.0 is there: hmz 1.2.3 could not be put there: "
        )
        assert host.held() == ["1.0.0"]
    finally:
        remotes.close()


#: What a host with no `hmz` is said to be, and how long none is tried again is watched for:
#: longer than the first two waits of a daemon that is.
MISSING = "hmz is not installed on box."
QUIET = 3.5


def test_none_there_is_not_installed_with_nobody_to_ask(
    host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-SDK-014."""
    host.installs(None)
    host.releases(monkeypatch, "1.2.3")
    remotes = Remotes()
    try:
        remotes.connect("box")
        said = _stands(remotes, "box", "failed")
        assert said["detail"] == MISSING
        probed = len(host.pids())
        time.sleep(QUIET)
        assert len(host.pids()) == probed
        assert remotes.state("box") == said
        assert (host.held(), host.fetched()) == ([], [])

        remotes.connect("box")
        ending = time.monotonic() + PATIENCE
        while len(host.pids()) == probed:
            assert time.monotonic() < ending
            time.sleep(0.05)
        assert _stands(remotes, "box", "failed")["detail"] == MISSING
    finally:
        remotes.close()


def test_none_there_is_installed_unasked_where_that_was_said(
    host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    host.installs(None)
    host.releases(monkeypatch, "1.2.3")
    remotes = Remotes(install=True)
    seen: set[str] = set()
    try:
        remotes.connect("box")
        while (said := remotes.state("box"))["state"] not in ("up", "failed"):
            seen.add(said["state"])
            time.sleep(0.01)
        assert said["state"] == "up", said
        assert "asking" not in seen
        assert host.held() == ["1.2.3"]
    finally:
        remotes.close()


def test_none_there_is_asked_about_and_installed_on_yes(
    host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-SDK-014."""
    host.installs(None)
    host.releases(monkeypatch, "1.2.3")
    remotes = Remotes(install=None)
    try:
        remotes.connect("box")
        said = _stands(remotes, "box", "asking", "up", "failed")
        assert said == {"state": "asking", "detail": MISSING, "version": ""}
        assert (host.held(), host.fetched()) == ([], [])
        began = time.monotonic()
        with pytest.raises(Unreached, match="hmz is not installed on box") as unreached:
            remotes.client("box")
        assert time.monotonic() - began < 5
        assert unreached.value.seen["state"] == "asking"
        # The probe has ended: no ssh is left running while the user is asked.
        assert all(_gone(pid) for pid in host.pids())

        assert remotes.answer("box", True)["state"] != "asking"
        assert _stands(remotes, "box", "up", "failed")["state"] == "up"
        assert host.held() == ["1.2.3"]

        # None there again: the yes is remembered, and it is installed unasked.
        host.installs(None)
        os.kill(host.pids()[-1], signal.SIGTERM)
        seen: set[str] = set()
        ending = time.monotonic() + PATIENCE
        while len(host.fetched()) < 2:
            seen.add(remotes.state("box")["state"])
            assert time.monotonic() < ending, (
                f"timed out waiting for reinstall: state={remotes.state('box')}, "
                f"seen={seen}, pids={host.pids()}, fetched={host.fetched()!r}"
            )
            time.sleep(0.01)
        assert "asking" not in seen
        assert _stands(remotes, "box", "up", "failed")["state"] == "up"
    finally:
        remotes.close()


def test_a_no_fails_it_until_it_is_connected_again(
    host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    host.installs(None)
    host.releases(monkeypatch, "1.2.3")
    remotes = Remotes(install=None)
    try:
        remotes.connect("box")
        _stands(remotes, "box", "asking")
        # Nothing to one that is not asking, nor to one nobody holds.
        assert remotes.answer("nobody", True)["state"] == "idle"
        assert remotes.answer("box", False)["state"] in ("connecting", "failed")
        said = _stands(remotes, "box", "failed")
        assert said["detail"] == MISSING
        assert remotes.answer("box", True) == said
        probed = len(host.pids())
        time.sleep(QUIET)
        assert len(host.pids()) == probed
        assert remotes.state("box") == said
        assert (host.held(), host.fetched()) == ([], [])

        # A no is not remembered.
        assert remotes.connect("box")["state"] in ("failed", "connecting", "asking")
        assert _stands(remotes, "box", "asking")["detail"] == MISSING
    finally:
        remotes.close()


def test_a_yes_is_not_kept_once_the_routes_it_was_said_of_change(
    host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    host.installs(None)
    host.releases(monkeypatch, "1.2.3")
    remotes = Remotes(install=None)
    try:
        remotes.connect("box")
        _stands(remotes, "box", "asking")
        remotes.answer("box", True)
        assert _stands(remotes, "box", "up", "failed")["state"] == "up"

        # Removed, and its name written again for another machine, which has none either.
        Daemons().remove("box")
        host.installs(None)
        written({"name": "box", "routes": ["ssh://other@box.example"]})
        remotes.connect("box")
        assert _stands(remotes, "box", "asking", "failed")["state"] == "asking"
        assert len(host.fetched()) == 1
        remotes.answer("box", False)
        assert _stands(remotes, "box", "failed")["detail"] == MISSING
        assert len(host.fetched()) == 1
    finally:
        remotes.close()


def test_a_checkout_has_nothing_to_put_there(host: Host) -> None:
    """REQ-SDK-015: it is of no release, and says so to whoever asked it to."""
    host.installs(None)
    remotes = Remotes(install=True)
    try:
        remotes.connect("box")
        said = _stands(remotes, "box", "up", "failed")
        assert said["state"] == "failed"
        assert "hmz-sdk is run from its source" in said["detail"]
        assert (host.held(), host.fetched()) == ([], [])
    finally:
        remotes.close()


def test_programs_that_cannot_be_had_say_why(
    host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    host.installs(None)
    host.releases(monkeypatch, "1.2.3")
    host.cannot_fetch(monkeypatch)
    remotes = Remotes(install=True)
    try:
        remotes.connect("box")
        said = _stands(remotes, "box", "up", "failed")
        assert said["state"] == "failed"
        assert "hmz-daemon-1.2.3-" in said["detail"]
        assert host.held() == []
    finally:
        remotes.close()


def test_a_checkout_cannot_reach_a_machine_with_an_hmz_alone(host: Host) -> None:
    """REQ-SDK-013: it has nothing to put there, whatever it was told, and says what is there."""
    host.has_hmz("0.5.1")
    remotes = Remotes(install=True)
    try:
        remotes.connect("box")
        said = _stands(remotes, "box", "failed")
        assert said["detail"] == (
            "hmz 0.5.1 on box has no hmz-connector, which a connection needs."
        )
        assert (host.held(), host.fetched()) == ([], [])
    finally:
        remotes.close()


def test_a_checkout_uses_another_release_there(host: Host) -> None:
    """REQ-SDK-015: nothing is put there, and nobody is asked."""
    host.installs("1.0.0")
    remotes = Remotes(install=None)
    seen: set[str] = set()
    try:
        remotes.connect("box")
        while (said := remotes.state("box"))["state"] not in ("up", "failed"):
            seen.add(said["state"])
            time.sleep(0.01)
        assert said["state"] == "up", said
        assert "asking" not in seen
        assert (host.held(), host.fetched()) == (["1.0.0"], [])
    finally:
        remotes.close()


def test_closing_ends_a_question(host: Host, monkeypatch: pytest.MonkeyPatch) -> None:
    host.installs(None)
    host.releases(monkeypatch, "1.2.3")
    remotes = Remotes(install=None)
    remotes.connect("box")
    _stands(remotes, "box", "asking")
    began = time.monotonic()
    remotes.close()
    assert time.monotonic() - began < 5
    assert remotes.state("box")["state"] == "idle"
    assert (host.held(), host.fetched()) == ([], [])


def test_the_time_a_question_stands_counts_toward_no_timeout(
    host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    host.installs(None)
    host.releases(monkeypatch, "1.2.3")
    monkeypatch.setattr("hmz.sdk._internal.reach.OPENING", 8.0)
    remotes = Remotes(install=None)
    try:
        remotes.connect("box")
        _stands(remotes, "box", "asking")
        time.sleep(9.0)
        assert remotes.state("box")["state"] == "asking"
        remotes.answer("box", True)
        said = _stands(remotes, "box", "up", "failed")
        assert said["state"] == "up", said
    finally:
        remotes.close()


def test_a_daemon_no_longer_written_down_is_let_go(host: Host) -> None:
    remotes = Remotes()
    try:
        remotes.connect("box")
        _stands(remotes, "box", "up")
        pids = host.pids()
        written({"name": "other", "routes": ["ssh://other.example"]})
        with pytest.raises(LookupError):
            remotes.client("box")
        ending = time.monotonic() + PATIENCE
        while not all(_gone(pid) for pid in pids):
            assert time.monotonic() < ending, "what reached it was never stopped"
            time.sleep(0.05)
    finally:
        remotes.close()


@dataclasses.dataclass(frozen=True)
class _Served:
    """`hmz daemon serve` under a home of its own: its environment, its TCP port, its secret."""

    env: dict[str, str]
    port: int
    secret: str


@pytest.fixture
def served(tmp_path: Path) -> Iterator[_Served]:
    """`hmz daemon serve` under a home of its own, its secret `laptop` made, on loopback TCP."""
    there = dict(
        os.environ,
        **places(tmp_path / "served"),
        # Short, as a socket's path under it must be.
        TMPDIR=tempfile.mkdtemp(prefix="s", dir=os.environ["TMPDIR"]),
    )
    # Its machine directory in that `TMPDIR`, as another daemon's, never in this one's.
    there.pop("XDG_RUNTIME_DIR", None)
    made = secret(Path(there["XDG_DATA_HOME"]) / "hmz")
    serving = serve_tcp(there, tmp_path)
    try:
        assert serving.stdout is not None
        said = serving.stdout.readline()
        assert "listening on tcp://" in said
        mine = subprocess.run(
            [
                sys.executable,
                "-c",
                "from hmz.sdk._internal.places import machine; print(machine())",
            ],
            env=there,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        ingress = Path(mine) / "ingress.sock"
        deadline = time.monotonic() + 15.0
        while not ingress.exists():
            assert serving.poll() is None, (
                "hmz-daemon serve exited before ingress.sock was ready"
            )
            assert time.monotonic() < deadline, "ingress.sock was never created"
            time.sleep(0.05)
        yield _Served(there, int(said.strip().rsplit(":", 1)[1]), made)
    finally:
        serving.terminate()
        serving.wait(10)


def test_a_daemon_over_tcp_is_reached_with_its_secret(served: _Served) -> None:
    route = f"tcp://127.0.0.1:{served.port}"
    written({"name": "lab", "routes": [route], "secret": served.secret})
    remotes = Remotes()
    try:
        client = remotes.client("lab")
        assert remotes.state("lab")["state"] == "up"
        assert client.device == "laptop"
        assert client.call("hosts.list") == {"held": []}
    finally:
        remotes.close()


def test_a_daemon_over_tcp_refuses_another_secret(served: _Served) -> None:
    route = f"tcp://127.0.0.1:{served.port}"
    written({"name": "lab", "routes": [route], "secret": _OTHER})
    remotes = Remotes()
    try:
        remotes.connect("lab")
        said = _stands(remotes, "lab", "failed")
        assert "lab did not accept this secret." in said["detail"]
    finally:
        remotes.close()


def _slow(
    monkeypatch: pytest.MonkeyPatch,
    opening: float,
    serves: Callable[[socket.socket], None],
) -> tuple[str, float, str]:
    """How reaching a daemon over TCP fails, each carrier accepted being given to `serves`.

    Returns:
      The route, how many seconds after it was started it was given up on, and what was said.
    """
    monkeypatch.setattr("hmz.sdk._internal.reach.OPENING", opening)
    listening = socket.create_server(("127.0.0.1", 0))
    held: list[socket.socket] = []

    def accepts() -> None:
        with contextlib.suppress(OSError):
            while True:
                held.append(listening.accept()[0])
                serves(held[-1])

    threading.Thread(target=accepts, daemon=True).start()
    route = f"tcp://127.0.0.1:{listening.getsockname()[1]}"
    written({"name": "slow", "routes": [route], "secret": _OTHER})
    remotes = Remotes()
    try:
        started = time.monotonic()
        remotes.connect("slow")
        said = _stands(remotes, "slow", "failed")
        return route, time.monotonic() - started, said["detail"]
    finally:
        remotes.close()
        listening.close()
        for one in held:
            one.close()


def test_a_daemon_that_never_speaks_tls_did_not_open_in_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    route, _, detail = _slow(monkeypatch, 1.0, lambda _: None)
    assert detail == f"{route} did not open within 1 seconds."


def test_tls_and_hello_share_the_time_a_route_has_to_open(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def serves(carrier: socket.socket) -> None:
        # Secured only once most of the time is gone, and hello never answered.
        time.sleep(3.0)
        psk.answer(
            SocketPipe(carrier, trusted=False), lambda _: ("slow", Secret.read(_OTHER))
        )

    route, took, detail = _slow(monkeypatch, 4.0, serves)
    assert detail == f"{route} did not open within 4 seconds."
    assert took < 6.0


def test_a_connect_over_stdio_that_is_interrupted_exits_without_a_traceback(
    served: _Served,
) -> None:
    connected = subprocess.Popen(
        [str(connector_bin.found()), "stdio"],
        env=served.env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        assert connected.stdout is not None
        assert connected.stdout.readline() == b'{"hmz":"stdio/1"}\n'
        # As the desktop app stops the process of every pipe it closes.
        connected.send_signal(signal.SIGINT)
        _, said = connected.communicate(timeout=PATIENCE)
    finally:
        connected.kill()
        connected.wait(10)
    assert (connected.returncode, said) == (128 + signal.SIGINT, b"")
