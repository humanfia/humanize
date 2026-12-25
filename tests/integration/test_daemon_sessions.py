"""The daemon as one JSON-RPC endpoint: on its sockets, via standalone TCP connector, and over ssh.

A real daemon, started as the first client starts one, and clients of this test's own: lines
and JSON-RPC of `hmz.rpc` over a socket, the downgrade preamble carried to `ingress.sock` as a
standalone connector carries it, over a standalone `hmz.connector_tcp` process completing
TLS 1.3 External PSK, and `hmz daemon connect --stdio` run through the stand-in `ssh`.
"""

from __future__ import annotations

import contextlib
import json
import os
import queue
import signal
import socket
import stat
import subprocess
import sys
from typing import TYPE_CHECKING, Any

import pytest

from hmz.daemon._internal import where
from hmz.daemon._internal.reach import SocketPipe, dial
from hmz.daemon._internal.reach.local import running, start
from hmz.daemon._internal.rpc import PROTOCOL, Closed, Code, Peer, RpcError, hello
from hmz.daemon._internal.trust import psk
from hmz.daemon._internal.trust.secrets import Secret, Secrets
from tests.support import doubles_ssh
from tests.support.doubles_daemon import (
    WAITS,
    hosting,
    login_shell,
    project,
    until,
    written,
)

if TYPE_CHECKING:
    from collections.abc import Generator, Iterator
    from pathlib import Path

    from hmz.daemon._internal.rpc import Call
    from hmz.daemon.private import Private

pytestmark = [
    pytest.mark.timeout(120),
]


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    at = project(tmp_path, monkeypatch)
    written(at, "waits", WAITS)
    with hosting():
        yield at


def listens(*specs: str) -> None:
    """Writes the setting `listen`."""
    from hmz.daemon._internal import settings

    settings.changes(lambda held: held.__setitem__("listen", list(specs)))


def free() -> int:
    """A TCP port of loopback nothing listens on now."""
    with socket.create_server(("127.0.0.1", 0)) as taken:
        return taken.getsockname()[1]


def opens(port: int) -> bool:
    """Whether something listens on a TCP port of loopback."""
    try:
        socket.create_connection(("127.0.0.1", port), timeout=5).close()
    except OSError:
        return False
    return True


@contextlib.contextmanager
def served(under: Path) -> Generator[subprocess.Popen[str]]:
    """`hmz daemon serve` (foreground Unix-only controller), until stopped by `SIGTERM`."""
    argv = [sys.executable, "-m", "hmz", "ctl", "run"]
    serving = subprocess.Popen(
        argv,
        env={**os.environ, "SHELL": login_shell(under / "login")},
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    try:
        assert until(
            lambda: where.held(where.at()).get("pid") == serving.pid, seconds=30
        )
        yield serving
    finally:
        if serving.poll() is None:
            serving.send_signal(signal.SIGTERM)
        try:
            serving.communicate(timeout=30)
        finally:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(serving.pid, signal.SIGKILL)


@contextlib.contextmanager
def tcp_connector(port: int) -> Generator[subprocess.Popen[str]]:
    """Standalone `hmz-connector tcp 127.0.0.1:<port>`, stopped by `SIGTERM`."""
    from hmz.daemon._internal.reach import connector as connector_bin

    proc = subprocess.Popen(
        [str(connector_bin.here()), "tcp", f"127.0.0.1:{port}"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    try:
        yield proc
    finally:
        if proc.poll() is None:
            proc.send_signal(signal.SIGTERM)
        try:
            proc.communicate(timeout=30)
        finally:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGKILL)


class Client:
    """A session of this test's, and every `epic.event` it was sent."""

    def __init__(self, pipe: Any) -> None:
        self.events: queue.SimpleQueue[dict[str, Any]] = queue.SimpleQueue()
        self.peer = Peer(pipe, self._heard)

    def _heard(self, call: Call) -> None:
        if call.method == "epic.event":
            self.events.put(call.params)

    def call(self, method: str, **params: Any) -> Any:
        return self.peer.call(method, params, timeout=30)

    def until(self, kind: str, **fields: Any) -> dict[str, Any]:
        while True:
            said = self.events.get(timeout=30)["message"]
            if said["type"] == kind and all(
                said.get(k) == v for k, v in fields.items()
            ):
                return said


def local() -> Client:
    """A session over the socket, hello said."""
    client = Client(dial("unix:"))
    hello(client.peer, "test", "cli", timeout=10)
    return client


def secured(port: int, secret: str) -> Client:
    """A session over a standalone TCP connector of loopback, inside TLS-PSK, hello said."""
    carrier = socket.create_connection(("127.0.0.1", port), timeout=10)
    carrier.settimeout(None)
    pipe = psk.dial(SocketPipe(carrier, trusted=False), Secret.read(secret), "there")
    client = Client(pipe)
    said = hello(client.peer, "afar", "cli", timeout=10)
    assert said["device"] == "laptop"
    return client


def preamble(**instead: object) -> bytes:
    """The downgrade preamble a connector writes first on `ingress.sock`."""
    said: dict[str, object] = {"trusted": False, "device": "laptop"}
    said.update(instead)
    return json.dumps(said, separators=(",", ":")).encode() + b"\n"


def ingress() -> socket.socket:
    """A connection to the daemon's ingress socket, as a connector makes one."""
    one = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    one.settimeout(10)
    with where.reached(where.at(), where.INGRESS) as reaching:
        one.connect(reaching)
    return one


def carried(device: str = "laptop") -> SocketPipe:
    """A downgraded connection to `ingress.sock` after sending the preamble."""
    one = ingress()
    one.settimeout(None)
    one.sendall(preamble(device=device))
    return SocketPipe(one, trusted=False)


def handed(device: str = "laptop") -> Client:
    """A session carried to `ingress.sock` under a device, hello said."""
    client = Client(carried(device))
    said = hello(client.peer, "afar", "cli", timeout=10)
    assert said["device"] == device
    return client


def refused(line: bytes) -> bool:
    """Whether the daemon closes an ingress connection opening with a line, answering nothing."""
    one = ingress()
    try:
        one.sendall(line)
        return one.recv(1) == b""
    except ConnectionResetError:
        return True
    except TimeoutError:
        return False
    finally:
        one.close()


def test_a_session_says_hello_first_and_is_local_on_the_socket(
    workspace: Path,
) -> None:
    start()
    pipe = dial("unix:")
    peer = Peer(pipe)
    with pytest.raises(RpcError) as first:
        peer.call("hosts.list", timeout=10)
    assert first.value.message == "A client says session.hello first."
    said = hello(peer, "test", "cli", timeout=10)
    assert set(said) == {
        "version",
        "protocol",
        "machine",
        "wsl",
        "newer",
        "device",
        "daemon",
    }
    assert (said["protocol"], said["device"]) == (PROTOCOL, "local")
    assert peer.call("rpc.discover", timeout=10)["info"]["version"] == PROTOCOL
    with pytest.raises(RpcError) as missing:
        peer.call("runs.nothing", timeout=10)
    assert missing.value.code == Code.METHOD_NOT_FOUND
    peer.close()


def test_a_connection_from_another_user_is_closed_unanswered(
    daemon: Private, monkeypatch: pytest.MonkeyPatch
) -> None:
    def another(_: socket.socket) -> int:
        return os.getuid() + 1

    # Whoever connects is told to be another user, as the system would say of one: closed
    # before a byte of theirs is read, rather than waited on for its hello.
    monkeypatch.setattr(where, "peer", another)
    with (
        socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as one,
        where.reached(where.at()) as reaching,
    ):
        one.settimeout(10)
        one.connect(reaching)
        assert one.recv(1) == b""


def test_a_newer_client_is_refused_with_the_daemons_protocol(workspace: Path) -> None:
    start()
    peer = Peer(dial("unix:"))
    newer = f"{int(PROTOCOL.split('.')[0]) + 1}.0.0"
    with pytest.raises(RpcError) as refused_err:
        hello(peer, "test", "cli", protocol=newer, timeout=10)
    assert refused_err.value.code == Code.PROTOCOL_MISMATCH
    assert refused_err.value.data == {"protocol": PROTOCOL}
    peer.close()


def test_a_family_of_methods_is_served_beside_the_daemons_own(workspace: Path) -> None:
    start()
    client = local()
    listens("tcp://127.0.0.1:0")
    # `settings.get` of the settings family, as the real daemon serves it.
    assert "tcp://127.0.0.1:0" in str(client.call("settings.get"))


def test_a_host_is_still_reached_once_its_directory_is_removed(
    workspace: Path, tmp_path: Path
) -> None:
    # A host is looked up, not a directory.
    import shutil

    del workspace
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    start()
    near = local()
    near.call("hosts.open", workspace=str(scratch))
    shutil.rmtree(scratch)

    assert near.call("hosts.status", workspace=str(scratch))["state"] == "idle"
    assert near.call("btw.list", workspace=str(scratch), epic="") == {"asides": []}
    with pytest.raises(RpcError) as env:
        near.call("hosts.env.list", workspace=str(scratch))
    assert env.value.message == "no flow is running, so no env is open"
    assert near.call("hosts.stop", workspace=str(scratch)) == {}
    assert until(lambda: running(scratch) is None)
    with pytest.raises(RpcError) as nobody:
        near.call("hosts.status", workspace=str(scratch))
    assert (nobody.value.code, nobody.value.message) == (
        404,
        f"no runs are held in {where.workspace(scratch)}",
    )
    # One to start a host in must be there.
    with pytest.raises(RpcError) as missing:
        near.call("hosts.open", workspace=str(scratch))
    assert missing.value.message == f"There is no directory {scratch}."


def test_a_standalone_tcp_connector_opens_on_secret_and_admits_under_its_name(
    workspace: Path,
) -> None:
    port = free()
    with served(workspace.parent), tcp_connector(port):
        near = local()
        # No secret yet, so nothing listens.
        assert not until(lambda: opens(port), seconds=1)
        made = near.call("secrets.generate", name="laptop")
        assert set(made) == {"name", "secret"}
        assert until(lambda: opens(port))
        _admits_under_its_name(workspace, near, port, made)


def _admits_under_its_name(
    workspace: Path, near: Client, port: int, made: dict[str, str]
) -> None:
    """Over the standalone TCP connector: a session as the secret's device, until secret changes."""
    afar = secured(port, made["secret"])
    sub = afar.call("epic.attach", workspace=str(workspace))["sub"]
    afar.until("live")
    started = {"sub": sub, "flow": "./waits", "task": "t", "budget": {"cost": 1}}
    assert afar.call("epic.start", **started, idem="a")["run"] == 1
    afar.until("started", run=1)
    (listed,) = near.call("secrets.list")
    assert (listed["name"], set(listed)) == ("laptop", {"name", "created", "used"})
    with pytest.raises(RpcError) as untrusted:
        afar.call("secrets.list")
    assert (untrusted.value.code, untrusted.value.message) == (
        Code.FORBIDDEN,
        "Secrets are managed over a trusted route.",
    )

    # Rotated, its sessions are closed, and the secret it was is refused.
    rotated = near.call("secrets.rotate", name="laptop")
    assert afar.peer.wait(10)
    with pytest.raises(OSError, match="did not accept this secret"):
        secured(port, made["secret"])
    again = secured(port, rotated["secret"])

    # Revoked, so are they, and with no secret left nothing listens.
    assert near.call("secrets.revoke", name="laptop") == {}
    assert again.peer.wait(10)
    assert until(lambda: not opens(port))
    near.call("hosts.stop", workspace=str(workspace))


def test_standalone_tcp_connector_survives_daemon_restart(
    workspace: Path,
) -> None:
    port = free()
    made = Secrets().generate("laptop")
    with tcp_connector(port) as conn:
        assert until(lambda: opens(port))
        # First daemon comes up and serves a client over the connector.
        with served(workspace.parent):
            first = secured(port, made.text)
            assert first.call("rpc.discover")["info"]["version"] == PROTOCOL
            first.peer.close()
        # While no daemon runs, connector stays alive and closes incoming clients cleanly.
        assert conn.poll() is None
        with pytest.raises(Closed):
            secured(port, made.text)
        assert conn.poll() is None
        # Second daemon comes up: connector forwards to it without restarting.
        with served(workspace.parent):
            second = secured(port, made.text)
            assert second.call("rpc.discover")["info"]["version"] == PROTOCOL
            second.peer.close()


def test_the_daemon_admits_downgraded_ingress_session_as_its_secrets_device(
    workspace: Path,
) -> None:
    del workspace
    start()
    near = local()
    near.call("secrets.generate", name="laptop")
    taken = where.at() / where.INGRESS
    assert stat.S_IMODE(taken.stat().st_mode) == 0o600

    afar = handed("laptop")

    with pytest.raises(RpcError) as untrusted:
        afar.call("secrets.list")
    assert (untrusted.value.code, untrusted.value.message) == (
        Code.FORBIDDEN,
        "Secrets are managed over a trusted route.",
    )
    with pytest.raises(RpcError) as not_own:
        hello(Peer(carried("laptop")), "r", "runner", timeout=10)
    assert not_own.value.code == Code.FORBIDDEN
    # The daemon writes down the secret's use as it takes the session on.
    assert near.call("secrets.list")[0]["used"] is not None


def test_the_ingress_socket_takes_on_nothing_but_a_valid_downgrade_preamble(
    workspace: Path,
) -> None:
    del workspace
    start()
    local().call("secrets.generate", name="laptop")

    for line in [
        preamble(trusted=True),
        preamble(trusted=0),
        preamble(device="local"),
        preamble(device=""),
        preamble(device="Not-Valid"),
        preamble(device="unknown-secret"),
        preamble(extra=1),
        b'{"trusted":false}\n',
        b'{"trusted": false, "device": "laptop"}\n',
        b'{"trusted":false,"device":"laptop","device":"laptop"}\n',
        b'{"hmz":"ingress/1","carrier":"tcp"}\n',
        b'{"jsonrpc":"2.0","id":0,"method":"session.hello"}\n',
        b"not json\n",
    ]:
        assert refused(line), line
    handed("laptop")


def test_rotating_or_revoking_a_secret_closes_its_sessions_before_it_answers(
    workspace: Path,
) -> None:
    del workspace
    start()
    near = local()
    near.call("secrets.generate", name="laptop")
    afar = handed("laptop")

    near.call("secrets.rotate", name="laptop")

    # Closed before the rotation answered: nothing it says is served any more.
    with pytest.raises(Closed):
        afar.call("rpc.discover")
    again = handed("laptop")

    assert near.call("secrets.revoke", name="laptop") == {}

    with pytest.raises(Closed):
        again.call("rpc.discover")
    assert refused(preamble(device="laptop"))


def test_a_secret_call_is_refused_with_why(workspace: Path) -> None:
    del workspace
    start()
    near = local()
    near.call("secrets.generate", name="laptop")
    for method, name, code, message in [
        (
            "secrets.generate",
            "laptop",
            409,
            "There is already a secret laptop; rotate it instead.",
        ),
        ("secrets.rotate", "phone", 404, "There is no secret phone."),
        ("secrets.revoke", "phone", 404, "There is no secret phone."),
        ("secrets.generate", "Not-one", 400, "Not-one is not a secret name."),
    ]:
        with pytest.raises(RpcError) as refused_err:
            near.call(method, name=name)
        assert (refused_err.value.code, refused_err.value.message) == (code, message)


def test_a_daemon_started_on_demand_listens_on_no_network(workspace: Path) -> None:
    del workspace
    port = free()
    listens(f"tcp://127.0.0.1:{port}")
    Secrets().generate("laptop")
    start()
    local().call("secrets.generate", name="phone")
    assert not until(lambda: opens(port), seconds=3)


@pytest.mark.parametrize("signum", [signal.SIGTERM, signal.SIGINT])
def test_serve_stops_on_a_terminate_or_an_interrupt_and_lets_go_of_its_daemon(
    workspace: Path, signum: signal.Signals
) -> None:
    with served(workspace.parent) as serving:
        serving.send_signal(signum)
        _, err = serving.communicate(timeout=30)
        assert serving.returncode == 0
        assert "Traceback" not in err
        assert not {where.SOCKET, where.INGRESS, where.RECORD} & {
            one.name for one in where.at().iterdir()
        }


def test_a_client_reaches_the_daemon_of_another_machine_over_ssh(
    workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = doubles_ssh.faked(tmp_path, monkeypatch)
    client = Client(dial("ssh://there"))
    try:
        said = hello(client.peer, "test", "cli", timeout=30)
        assert said["device"] == "local"
        assert client.call("hosts.list") == {"held": []}
    finally:
        client.peer.close()
        pid = where.held(host.tmp / f"hmz-{os.getuid()}").get("pid")
        if isinstance(pid, int):
            with contextlib.suppress(OSError):
                os.kill(pid, 15)


def test_a_client_that_connects_as_the_daemon_goes_idle_is_served_by_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import tempfile
    import threading
    from contextlib import closing
    from pathlib import Path

    from hmz.daemon import routing
    from hmz.daemon.api import notices
    from hmz.daemon.routing import Router

    monkeypatch.setattr(routing, "_GRACE", 0.0)
    monkeypatch.setattr(routing, "_LINGER", 0.0)
    # Nothing watched for it: this process is not the daemon, and the watcher, kept by the
    # process for good, would ask whichever daemon a later test of it starts every few seconds.
    monkeypatch.setattr(notices, "watched", lambda: None)
    looking, queued = threading.Event(), threading.Event()
    # Its own judgement, looked at once the client is there.
    idle = vars(Router)["_idle"]

    def looks(self: Router) -> bool:
        # The client connects as the daemon looks at whether it is idle, not in its accept.
        if not queued.is_set():
            looking.set()
            assert queued.wait(10)
        return idle(self)

    monkeypatch.setattr(Router, "_idle", looks)
    at = Path(tempfile.mkdtemp())
    listening = socket.socket(socket.AF_UNIX)
    listening.bind(str(at / where.SOCKET))
    listening.listen()
    with closing(Router(at, listening)) as daemon:
        daemon.start()
        # Closed once it is done, as `serves` closes it.
        threading.Thread(
            target=lambda: daemon.wait() and daemon.close(), daemon=True
        ).start()
        assert looking.wait(10)
        one = socket.socket(socket.AF_UNIX)
        one.connect(str(at / where.SOCKET))
        queued.set()
        peer = Peer(SocketPipe(one, trusted=True))
        try:
            # Taken on rather than dropped as the socket closed: and so not idle after all.
            assert hello(peer, "late", "sdk", timeout=10)["protocol"] == PROTOCOL
        finally:
            peer.close()
