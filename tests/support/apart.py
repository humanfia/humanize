"""Two machines with nothing between them but one wire, and a place on the first to meet.

Each is a network of its own (network namespaces, Linux): what a program of the second connects
to outside itself is on that wire, and nothing is asked of the internet. The place to meet is one
of the trackers a `p2p` route goes by, reached as its environment says: through an HTTP proxy,
with a certificate of an authority this makes.
"""

from __future__ import annotations

import contextlib
import datetime
import json
import os
import select
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, TYPE_CHECKING, Self, cast

if TYPE_CHECKING:
    from collections.abc import Callable

PATIENCE = 60.0

FIRST, SECOND = "10.71.0.1", "10.71.0.2"
_PROXY = 8118
#: The one tracker that is there of those a connector knows.
TRACKER = "tracker.openwebtorrent.com"

#: Has each Python program write down what its sockets are told to reach.
_WATCHED = """\
import json, os, sys

def tells(event, args):
    if event in ("socket.connect", "socket.bind", "socket.sendto", "socket.getaddrinfo"):
        at = args[1] if event != "socket.getaddrinfo" else args[:2]
        if isinstance(at, tuple):
            said = json.dumps([os.getpid(), event, str(at[0])]) + "\\n"
            to = os.open(os.environ["HMZ_TEST_REACHED"], os.O_WRONLY | os.O_APPEND | os.O_CREAT)
            os.write(to, said.encode())
            os.close(to)

sys.addaudithook(tells)
"""


def until[T](said: Callable[[], T | None], what: str) -> T:
    """What `said` says once it says something."""
    deadline = time.monotonic() + PATIENCE
    while (found := said()) is None:
        assert time.monotonic() < deadline, f"waited for {what}"
        time.sleep(0.05)
    return found


def _reads(at: Path) -> str:
    try:
        return at.read_text()
    except OSError:
        return ""


def _address(said: str) -> str:
    """An address of `/proc/net`, as it is written elsewhere."""
    words = [bytes.fromhex(said[at : at + 8])[::-1] for at in range(0, len(said), 8)]
    kind = socket.AF_INET if len(words) == 1 else socket.AF_INET6
    return socket.inet_ntop(kind, b"".join(words)).removeprefix("::ffff:")


def near(address: str) -> bool:
    """Whether an address is of the machine itself."""
    return address.startswith("127.") or address in ("::1", "localhost")


@dataclass
class Apart:
    """One of the two: its network, and a home of its own."""

    home: Path
    holder: subprocess.Popen[bytes]
    env: dict[str, str] = field(default_factory=dict[str, str])

    def within(self, *argv: str) -> list[str]:
        """A command as it is run on this machine."""
        there = ["nsenter", "-t", str(self.holder.pid), "-U", "-n"]
        return [*there, "--preserve-credentials", *argv]

    def runs(self, *argv: str, given: str = "") -> str:
        """What a program of this machine says, which has to end well."""
        ran = subprocess.run(
            self.within(*argv),
            env=self.env,
            input=given,
            capture_output=True,
            text=True,
            timeout=PATIENCE * 2,
            check=False,
            cwd=self.home,
        )
        assert ran.returncode == 0, (argv, ran.stdout, ran.stderr)
        return ran.stdout

    def hmz(self, *argv: str, given: str = "") -> str:
        return self.runs(sys.executable, "-m", "hmz", *argv, given=given)

    def reached(self) -> list[tuple[int, str, str]]:
        """What the sockets of its Python programs were told to reach: pid, how and where."""
        lines = _reads(Path(self.env["HMZ_TEST_REACHED"])).splitlines()
        return [cast("tuple[int, str, str]", tuple(json.loads(one))) for one in lines]


@dataclass(frozen=True)
class Held:
    """A socket that leads off a machine: which program holds it, how it was run, and where to."""

    program: str
    command: str
    #: Its two ends, each an address and a port.
    here: str
    to: str


class Watch:
    """The sockets of a machine that lead off it, and the programs that hold them, as they come."""

    def __init__(self, machine: Apart, asked: Path) -> None:
        self._machine = machine
        self._asked = asked
        self._over = threading.Event()
        self._thread = threading.Thread(target=self._looks, daemon=True)
        #: Each, by the socket's own number.
        self.held: dict[str, Held] = {}

    def __enter__(self) -> Self:
        self._thread.start()
        return self

    def __exit__(self, *_raised: object) -> None:
        self._over.set()
        self._thread.join()

    def told(self) -> str:
        """All that were found, a line for each, and what each asked the proxy for."""
        asked = dict(one.split(" ", 1) for one in _reads(self._asked).splitlines())
        return "\n".join(
            f"{one.program} to {one.to}, asking {asked.get(one.here, 'no proxy')}: "
            f"{one.command}"
            for one in self.held.values()
        )

    def _looks(self) -> None:
        while not self._over.wait(0.01):
            leading = self._leading()
            new = {one: at for one, at in leading.items() if one not in self.held}
            if new:
                self.held.update(self._holders(new))

    def _leading(self) -> dict[str, tuple[str, str]]:
        """The two ends of each, by the socket's own number."""
        found: dict[str, tuple[str, str]] = {}
        at = Path(f"/proc/{self._machine.holder.pid}/net")
        for kind in ("tcp", "tcp6", "udp", "udp6"):
            for line in _reads(at / kind).splitlines()[1:]:
                parts = line.split()
                here, there = (_address(one.partition(":")[0]) for one in parts[1:3])
                # One of no address yet is bound to every one, and is none that only listens here.
                if parts[9] != "0" and not (near(here) or near(there)):
                    ports = (int(one.partition(":")[2], 16) for one in parts[1:3])
                    ends = zip((here, there), ports, strict=True)
                    own, other = (f"{at}:{port}" for at, port in ends)
                    found[parts[9]] = own, f"{kind} {other}"
        return found

    @staticmethod
    def _holders(sockets: dict[str, tuple[str, str]]) -> dict[str, Held]:
        found: dict[str, Held] = {}
        for one in Path("/proc").glob("[0-9]*"):
            with contextlib.suppress(OSError):
                for held in (one / "fd").iterdir():
                    said = held.readlink().name
                    if said[8:-1] in sockets and said.startswith("socket:["):
                        run = _reads(one / "cmdline").replace("\0", " ").strip()
                        program = (one / "exe").readlink().name
                        found[said[8:-1]] = Held(program, run, *sockets[said[8:-1]])
        return found


class Between:
    """The two machines, and what runs on them until they are left."""

    def __init__(self, at: Path, run: Path) -> None:
        from tests.support.homes import quieted

        self._started: list[subprocess.Popen[bytes]] = []
        #: What was asked of the proxy: who by, an address and a port, and its first line.
        self.asked = at / "asked"
        alone = ["unshare", "--user", "--map-root-user", "--net", "sleep", "infinity"]
        self.first = Apart(at / "first", self._starts(alone))
        self._waits(self.first)
        inner = self.first.within("unshare", "--net", "sleep", "infinity")
        self.second = Apart(at / "second", self._starts(inner))
        self._waits(self.second)
        wire = (
            f"ip link add wire type veth peer name wire netns {self.second.holder.pid}"
        )
        subprocess.run(self.first.within(*wire.split()), check=True)
        site = at / "watched"
        site.mkdir()
        (site / "sitecustomize.py").write_text(_WATCHED)
        for machine, address in ((self.first, FIRST), (self.second, SECOND)):
            for line in (
                "ip link set lo up",
                f"ip addr add {address}/24 dev wire",
                "ip link set wire up",
            ):
                subprocess.run(machine.within(*line.split()), check=True)
            name = machine.home.name
            kinds = ("CONFIG", "DATA", "STATE", "CACHE")
            machine.env = {
                "HOME": str(machine.home),
                "PATH": os.environ["PATH"],
                "TMPDIR": os.environ["TMPDIR"],
                "XDG_RUNTIME_DIR": str(run / name[0]),
                **{
                    f"XDG_{kind}_HOME": str(machine.home / kind.lower())
                    for kind in kinds
                },
                "HTTPS_PROXY": f"http://{FIRST}:{_PROXY}",
                "HTTP_PROXY": f"http://{FIRST}:{_PROXY}",
                "NO_PROXY": "127.0.0.1",
                "SSL_CERT_FILE": str(at / "authority.pem"),
                "PYTHONPATH": str(site),
                "HMZ_TEST_REACHED": str(at / f"{name}.reached"),
            }
            (run / name[0]).mkdir(mode=0o700)
            # A daemon looks for a newer release and newer flows as it starts, which it may, and
            # which would lead off the machine beside the route.
            quieted(machine.home)
        _certified(at)
        meets = [sys.executable, "-P", __file__, str(at)]
        self.runs(self.first, *meets)

    def _starts(
        self,
        argv: list[str],
        env: dict[str, str] | None = None,
        cwd: Path | None = None,
        reads: int = subprocess.DEVNULL,
        writes: IO[bytes] | int | None = None,
    ) -> subprocess.Popen[bytes]:
        started = subprocess.Popen(
            argv,
            env=env,
            cwd=cwd,
            stdin=reads,
            stdout=writes,
            stderr=writes,
            start_new_session=True,
        )
        self._started.append(started)
        return started

    @staticmethod
    def _waits(machine: Apart) -> None:
        """Until what holds a network is all there is in it: its networks are made before."""
        told = Path(f"/proc/{machine.holder.pid}/comm")

        def apart() -> bool | None:
            assert machine.holder.poll() is None, "no network of its own is to be had"
            return _reads(told) == "sleep\n" or None

        until(apart, "a network of its own")

    def runs(self, machine: Apart, *argv: str) -> subprocess.Popen[bytes]:
        """A program of a machine that goes on, its output in `<program>.log` of its home."""
        with (machine.home / f"{Path(argv[0]).name}.log").open("ab") as log:
            return self._starts(
                machine.within(*argv),
                env=machine.env,
                writes=log,
                cwd=machine.home,
            )

    def draws(
        self, machine: Apart, terminal: int, *argv: str
    ) -> subprocess.Popen[bytes]:
        """A program of a machine that goes on, at a terminal."""
        return self._starts(
            machine.within(*argv),
            env={**machine.env, "TERM": "xterm-256color"},
            reads=terminal,
            writes=terminal,
            cwd=machine.home,
        )

    @staticmethod
    def recorded(machine: Apart) -> int | None:
        """The pid of the daemon that a machine has, or None where it has none."""
        try:
            at = Path(machine.env["XDG_RUNTIME_DIR"], "hmz", "daemon.json")
            return json.loads(at.read_text())["pid"]
        except (KeyError, OSError, ValueError):
            return None

    def ends(self) -> None:
        for one in reversed(self._started):
            with contextlib.suppress(ProcessLookupError):
                os.killpg(one.pid, signal.SIGKILL)
            one.wait()
        # One that a command started is of no group of these.
        for machine in (self.first, self.second):
            if (daemon := self.recorded(machine)) is not None:
                with contextlib.suppress(ProcessLookupError):
                    os.kill(daemon, signal.SIGKILL)


def why_not() -> str:
    """Why there can be no two machines here, or "" where there can."""
    if missing := [
        one for one in ("unshare", "nsenter", "ip") if not shutil.which(one)
    ]:
        return f"there is no {' nor '.join(missing)}"
    alone = ["unshare", "--user", "--map-root-user", "--net", "true"]
    tried = subprocess.run(alone, capture_output=True, text=True, check=False)
    return tried.stderr.strip() if tried.returncode else ""


def _certified(at: Path) -> None:
    """Writes the authority, and the tracker's certificate with its key."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    began = datetime.datetime.now(datetime.UTC) - datetime.timedelta(days=1)
    keys = [ec.generate_private_key(ec.SECP256R1()) for _ in range(2)]
    names = [
        x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, one)])
        for one in ("authority", TRACKER)
    ]
    made: list[bytes] = []
    for is_authority, name, key in zip((True, False), names, keys, strict=True):
        one = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(names[0])
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(began)
            .not_valid_after(began + datetime.timedelta(days=3))
            .add_extension(x509.BasicConstraints(is_authority, None), critical=True)
        )
        if not is_authority:
            called = x509.SubjectAlternativeName([x509.DNSName(TRACKER)])
            one = one.add_extension(called, critical=False)
        signed = one.sign(keys[0], hashes.SHA256())
        made.append(signed.public_bytes(serialization.Encoding.PEM))
    kept = keys[1].private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    (at / "authority.pem").write_bytes(made[0])
    (at / "tracker.pem").write_bytes(made[1] + kept)


# --- the place to meet, a program of the first machine


def _tracks(port_of: list[int], at: Path) -> None:
    """A tracker: tells an offer to who else asked of its hash, and an answer to who offered."""
    from websockets.sync.server import ServerConnection, serve

    lock = threading.Lock()
    rooms: dict[str, dict[str, ServerConnection]] = {}

    def heard(connection: ServerConnection) -> None:
        for line in connection:
            said = json.loads(line)
            me, room = said["peer_id"], said["info_hash"]
            with lock:
                there = rooms.setdefault(room, {})
                there[me] = connection
                others = {name: one for name, one in there.items() if name != me}
            if "answer" in said:
                if (to := others.get(said["to_peer_id"])) is not None:
                    to.send(json.dumps(said))
                continue
            for offer in said.get("offers", []):
                told = {"action": "announce", "info_hash": room, "peer_id": me, **offer}
                for one in others.values():
                    with contextlib.suppress(Exception):
                        one.send(json.dumps(told))

    secured = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    secured.load_cert_chain(at / "tracker.pem")
    with serve(heard, "127.0.0.1", 0, ssl=secured) as serving:
        port_of.append(serving.socket.getsockname()[1])
        serving.serve_forever()


def _splices(one: socket.socket, other: socket.socket) -> None:
    while True:
        for ready in select.select([one, other], [], [])[0]:
            data = ready.recv(65536)
            if not data:
                return
            (other if ready is one else one).sendall(data)


def _meets(at: Path) -> None:
    ports: list[int] = []
    threading.Thread(target=_tracks, args=(ports, at), daemon=True).start()

    def carries(asks: socket.socket, by: str) -> None:
        with asks, contextlib.suppress(OSError):
            head = b""
            while not head.endswith(b"\r\n\r\n"):
                if not (more := asks.recv(1)):
                    return
                head += more
            with (at / "asked").open("a") as asked:
                asked.write(f"{by} {head.splitlines()[0].decode()}\n")
            if not head.startswith(f"CONNECT {TRACKER}:443 ".encode()):
                asks.sendall(b"HTTP/1.1 502 There is nobody\r\n\r\n")
                return
            while not ports:
                time.sleep(0.01)
            with socket.create_connection(("127.0.0.1", ports[0])) as there:
                asks.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
                _splices(asks, there)

    with socket.create_server((FIRST, _PROXY)) as listens:
        while True:
            asks, by = listens.accept()
            told = (asks, f"{by[0]}:{by[1]}")
            threading.Thread(target=carries, args=told, daemon=True).start()


if __name__ == "__main__":
    _meets(Path(sys.argv[1]))
