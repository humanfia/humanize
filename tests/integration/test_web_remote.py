"""Another machine's daemon, reached by the page through `/dial`.

Over `ssh`, the other machine is this one under a home of its own, reached by the stand-in
`ssh` of `doubles_ssh`. Over `tcp`, it is a daemon of another home serving a listener, reached
with a secret it made: the page sends it first over `/dial`, which opens TLS with it.
"""

from __future__ import annotations

import base64
import contextlib
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from websockets.exceptions import ConnectionClosed

from hmz.sdk._internal import where
from hmz.sdk._internal.rpc import Peer, hello
from tests.support.doubles_daemon import serve_tcp
from tests.support.doubles_ssh import Host, faked
from tests.support.doubles_web import PATIENCE, Browser, PagePipe, served, states
from tests.support.homes import places

if TYPE_CHECKING:
    from collections.abc import Generator, Iterator

    from websockets.sync.client import ClientConnection

pytestmark = [
    pytest.mark.timeout(180),
    pytest.mark.usefixtures("daemon"),
    pytest.mark.filterwarnings("ignore:.*use of fork.*:DeprecationWarning"),
]

#: The other machine, as an `ssh` route names it.
BOX = "ssh://me@box.example?option=Compression=yes"


@pytest.fixture
def host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Host]:
    """The other machine, with this version of `hmz`."""
    found = faked(tmp_path, monkeypatch)
    yield found
    # The daemon `hmz daemon connect --stdio` started there, which outlives its client.
    pid = where.held(found.tmp / f"hmz-{os.getuid()}").get("pid")
    if isinstance(pid, int):
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGTERM)


def _dial(route: str, **more: str) -> str:
    from urllib.parse import urlencode

    return f"/dial?{urlencode({'route': route} | more)}"


def _closed(socket_: ClientConnection) -> tuple[int, str]:
    """How the server closed a WebSocket: its code and its reason."""
    with contextlib.suppress(ConnectionClosed):
        while True:
            socket_.recv(timeout=PATIENCE)
    assert socket_.close_code is not None
    return socket_.close_code, socket_.close_reason or ""


def _gone(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


def test_what_dial_does_not_open_is_refused_saying_why(tmp_path: Path) -> None:
    del tmp_path
    with served() as site:
        browser = Browser(site)
        browser.signs_in()
        for route, why in (
            ("unix:", "unix: is not dialed here."),
            ("stdio:local", "stdio:local is not a route."),
            (
                "webrtc:wss://relay.example",
                "webrtc:wss://relay.example is not a route.",
            ),
            ("nothing", "nothing is not a route."),
        ):
            assert _closed(browser.opens(_dial(route))) == (1008, why)
        # An untrusted route's first message names its secret, which the address never does.
        for route in ("tcp://127.0.0.1:9", "p2p"):
            for first in ("{}", '{"install": true}', '{"secret": 7}', '{"secret": ""}'):
                socket_ = browser.opens(_dial(route, secret=_secret()))
                socket_.send(first)
                assert _closed(socket_) == (
                    1008,
                    f"{route} needs the secret of the daemon it reaches.",
                )


def test_a_daemon_over_ssh_is_dialed_and_spoken_to(host: Host) -> None:
    project = host.home / "project"
    project.mkdir()
    with served() as site:
        browser = Browser(site)
        browser.signs_in()
        with browser.session(_dial(BOX)) as there:
            assert there.said["device"] == "local"
            assert "daemon_id" not in there.said
            assert there.call("hosts.list") == {"held": []}
            listed = there.call("workspaces.list", here=str(project))
            assert str(project) in str(listed)
            pids = host.pids()
            told = host.told()
            assert any("Compression=yes" in one for one in told[-1])
            assert "hmz connector stdio" in told[-1][-1]
        # The ssh started for it stops once the page lets it go.
        ending = time.monotonic() + PATIENCE
        while not all(_gone(pid) for pid in pids):
            assert time.monotonic() < ending, "the ssh dialed was never stopped"
            time.sleep(0.05)


def test_another_version_there_is_installed_and_said_as_it_is(
    host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    import importlib.metadata

    real = importlib.metadata.version

    def released(name: str) -> str:
        # A release of this hmz, which a development build is not.
        return "1.2.3" if name == "hmz-sdk" else real(name)

    host.installs("1.0.0")
    with served() as site:
        # Once this machine's daemon is up, which a release would look for as its own.
        monkeypatch.setattr(importlib.metadata, "version", released)
        browser = Browser(site)
        browser.signs_in()
        socket_ = browser.opens(_dial(BOX))
        said = states(socket_)
        socket_.close()
    assert said[0] == {"state": "connecting", "detail": ""}
    assert {"state": "installing", "detail": "hmz 1.2.3"} in said
    assert said[-1] == {"state": "up", "detail": ""}
    assert "hmz==1.2.3" in host.installed()


#: What `/dial` says of a host with no `hmz`: by the route's host, as it is told no name.
MISSING = "hmz is not installed on box.example."


def _asked(socket_: ClientConnection) -> list[dict[str, str]]:
    """Every state `/dial` says until it asks."""
    said: list[dict[str, str]] = []
    while not said or said[-1]["state"] != "asking":
        message = socket_.recv(timeout=PATIENCE)
        assert isinstance(message, str)
        said.append(json.loads(message))
    return said


def test_none_there_is_asked_about_and_installed_once_the_page_says_to(
    host: Host,
) -> None:
    host.installs(None)
    with served() as site:
        browser = Browser(site)
        browser.signs_in()
        socket_ = browser.opens(_dial(BOX))
        # An answer to no question does nothing.
        socket_.send(json.dumps({"install": True}))
        said = _asked(socket_)
        assert said[0] == {"state": "connecting", "detail": ""}
        assert said[-1] == {"state": "asking", "detail": MISSING}
        assert not host.installed()

        socket_.send(json.dumps({"install": True}))
        said = states(socket_)
        assert "installing" in [one["state"] for one in said]
        assert said[-1] == {"state": "up", "detail": ""}
        assert host.installed().split()[-1].startswith("hmz")
        peer = Peer(PagePipe(socket_), lambda _: None, name="page")
        try:
            assert hello(peer, "page", "web", timeout=PATIENCE)["device"] == "local"
        finally:
            peer.close()
            socket_.close()


def test_a_no_fails_the_dial(host: Host) -> None:
    host.installs(None)
    with served() as site:
        browser = Browser(site)
        browser.signs_in()
        socket_ = browser.opens(_dial(BOX))
        _asked(socket_)
        socket_.send(json.dumps({"install": False}))
        assert states(socket_)[-1] == {"state": "failed", "detail": MISSING}
        assert _closed(socket_) == (1011, MISSING)
        assert not host.installed()


@pytest.mark.parametrize("text", ["hello", "{}", '{"install": 1}', "[true]"])
def test_other_text_before_it_is_up_closes_the_dial(host: Host, text: str) -> None:
    host.installs(None)
    with served() as site:
        browser = Browser(site)
        browser.signs_in()
        socket_ = browser.opens(_dial(BOX))
        _asked(socket_)
        socket_.send(text)
        # Closed by the server, whichever of its two threads says so first.
        assert _closed(socket_)[0] in (1000, 1011)
        assert not host.installed()


def test_a_p2p_route_is_not_up_before_its_daemon_is_found(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """INV-WEB-001: `/dial` closes with 1011 and the reason where it could not open."""
    programs = tmp_path / "programs"
    programs.mkdir()
    connector = programs / "hmz-connector"
    connector.write_text(
        "#!/bin/sh\nread -r secret\necho 'nobody answered' >&2\nexit 1\n"
    )
    connector.chmod(0o755)
    # REQ-SDK-011: it says no version, and one that is named is not asked for it.
    settings = tmp_path / "config" / "hmz" / "settings.toml"
    settings.parent.mkdir(parents=True)
    settings.write_text(f"connector = {json.dumps(str(connector))}\n")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    with served() as site:
        browser = Browser(site)
        browser.signs_in()
        socket_ = browser.opens(_dial("p2p"))
        socket_.send(json.dumps({"secret": _secret()}))
        assert states(socket_) == [
            {"state": "connecting", "detail": ""},
            {"state": "failed", "detail": "nobody answered"},
        ]
        assert _closed(socket_) == (1011, "nobody answered")


def test_a_daemon_that_cannot_be_reached_says_why(host: Host) -> None:
    del host
    with served() as site:
        browser = Browser(site)
        browser.signs_in()
        socket_ = browser.opens(_dial("ssh://unreachable.example"))
        said = states(socket_)
        assert said[-1]["state"] == "failed"
        assert "Could not resolve hostname" in said[-1]["detail"]
        code, why = _closed(socket_)
        assert code == 1011
        assert "Could not resolve hostname" in why


def test_a_daemon_that_cannot_be_started_there_says_why(host: Host) -> None:
    host.cannot_connect("No space left on device")
    with served() as site:
        browser = Browser(site)
        browser.signs_in()
        socket_ = browser.opens(_dial(BOX))
        assert states(socket_)[-1] == {"state": "up", "detail": ""}
        assert _closed(socket_) == (
            1000,
            "hmz: the daemon cannot be reached: No space left on device",
        )


def _secret() -> str:
    """A secret as a daemon writes one: 20 random bytes, 8 groups of 4 of lowercase base32."""
    text = base64.b32encode(os.urandom(20)).decode().lower()
    return "-".join(text[at : at + 4] for at in range(0, len(text), 4))


#: A secret, as `hmz secret create` says it.
_SECRET = re.compile(r"[a-z2-7]{4}(?:-[a-z2-7]{4}){7}")


@contextlib.contextmanager
def _another(tmp_path: Path) -> Generator[tuple[str, str]]:
    """A daemon of another home serving a TCP listener, its route, and a secret it made."""
    there = dict(os.environ)
    there |= places(tmp_path / "there-home")
    # Short, as a socket's path under it must be; and its daemon's own.
    there["TMPDIR"] = there["XDG_RUNTIME_DIR"] = tempfile.mkdtemp(
        prefix="a", dir=os.environ.get("TMPDIR")
    )
    serving = serve_tcp(there, tmp_path, stderr=subprocess.PIPE)
    try:
        # Asked once it holds its directory: a secret asked before then starts a daemon of its
        # own, which this one then finds already running.
        ending = time.monotonic() + PATIENCE
        machine = Path(there["XDG_RUNTIME_DIR"]) / "hmz"
        while where.held(machine).get("pid") is None:
            assert serving.poll() is None, serving.communicate()[1]
            assert time.monotonic() < ending, "the daemon there never started"
            time.sleep(0.1)
        made = subprocess.run(
            [sys.executable, "-m", "hmz", "secret", "create", "web"],
            env=there,
            capture_output=True,
            text=True,
            check=False,
        )
        secret = _SECRET.search(made.stdout)
        assert secret is not None, made.stdout + made.stderr
        # Its TCP listener opens once it has a secret.
        assert serving.stdout is not None
        said = ""
        while "listening on tcp://" not in said:
            said = serving.stdout.readline()
            assert said, serving.communicate()[1]
        yield said.split("listening on ", 1)[1].strip(), secret.group()
    finally:
        serving.terminate()
        serving.communicate(timeout=PATIENCE)


def test_a_daemon_over_tcp_is_dialed_with_its_secret(tmp_path: Path) -> None:
    with _another(tmp_path) as (route, secret), served() as site:
        browser = Browser(site)
        browser.signs_in()
        with browser.session(_dial(route), secret) as there:
            assert there.said["device"] == "web"
            assert there.call("hosts.list") == {"held": []}

        # Another secret is refused, saying so.
        socket_ = browser.opens(_dial(route))
        socket_.send(json.dumps({"secret": _secret()}))
        said = states(socket_)
        refused = f"{route} did not accept this secret."
        assert said[-1] == {"state": "failed", "detail": refused}
        assert _closed(socket_) == (1008, refused)
