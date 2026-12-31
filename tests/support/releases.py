"""A release of Humanize on GitHub, and a machine to put its programs on.

GitHub is a server of the test's own, met through the proxy the environment names and trusted by
the authority `SSL_CERT_FILE` names, so that what is fetched goes the whole way it goes for a
user. `programs.json`, which a release alone is given, is written here.
"""

from __future__ import annotations

import contextlib
import datetime
import hashlib
import http.server
import io
import json
import os
import platform
import ssl
import tarfile
import threading
import time
from typing import TYPE_CHECKING, Any

from tests.support.core.copies import copies

if TYPE_CHECKING:
    from collections.abc import Generator
    from pathlib import Path

    import pytest

__all__ = [
    "BUILDS",
    "CLIENTS",
    "KEPT",
    "MACHINE",
    "PLATFORM",
    "PROGRAMS",
    "VERSION",
    "GitHub",
    "Released",
    "certified",
    "nowhere",
    "packed",
    "serving",
]

VERSION = "0.6.0-beta.1"

#: Where GitHub keeps what a release holds: the host its answer leads to.
KEPT = "release-assets.githubusercontent.com"

BUILDS = [
    f"bin/{system}-{machine}/coganchor"
    for system in ("linux", "darwin")
    for machine in ("x86_64", "aarch64")
]
PROGRAMS = ["hmz-daemon", "hmz-connector", *BUILDS]

#: What finds the daemon for each client that has its own: not every one uses the SDK's.
CLIENTS = [f"hmz.{one}._internal.reach.daemon" for one in copies("reach/daemon")]

MACHINE = {"amd64": "x86_64", "arm64": "aarch64"}.get(
    platform.machine().lower(), platform.machine().lower()
)
PLATFORM = f"{platform.system().lower()}-{MACHINE}"


def packed(*members: str | tarfile.TarInfo, **scripts: str) -> bytes:
    """An archive of the members: each a script that says its own name, or an entry as given.

    Args:
      members: Them.
      scripts: More of them, each by its name in the archive, with what it holds.
    """
    held = io.BytesIO()
    named = {one: f"#!/bin/sh\necho {one}\n" for one in members if isinstance(one, str)}
    with tarfile.open(fileobj=held, mode="w:gz") as tar:
        for one in (*members, *scripts):
            if isinstance(one, tarfile.TarInfo):
                tar.addfile(one)
                continue
            said = (named | scripts)[one].encode()
            entry = tarfile.TarInfo(one)
            entry.size, entry.mode = len(said), 0o600
            tar.addfile(entry, io.BytesIO(said))
    return held.getvalue()


def certified(at: Path) -> tuple[Path, Path]:
    """Writes an authority, and a certificate it signed for GitHub's two hosts with its key."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    began = datetime.datetime.now(datetime.UTC) - datetime.timedelta(days=1)
    keys = [ec.generate_private_key(ec.SECP256R1()) for _ in range(2)]
    names = [
        x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, one)])
        for one in ("authority", "github.com")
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
            called = [x509.DNSName("github.com"), x509.DNSName(KEPT)]
            one = one.add_extension(x509.SubjectAlternativeName(called), critical=False)
        signed = one.sign(keys[0], hashes.SHA256())
        made.append(signed.public_bytes(serialization.Encoding.PEM))
    kept = keys[1].private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    authority, server = at / "authority.pem", at / "server.pem"
    authority.write_bytes(made[0])
    server.write_bytes(made[1] + kept)
    return authority, server


class GitHub:
    """What a release holds, and who asked for it."""

    def __init__(self, authority: Path) -> None:
        self.authority = authority
        self.port = 0
        self.asked: list[str] = []
        self.body = packed(*PROGRAMS)
        self.status = 200
        self.leads = f"https://{KEPT}/one?signed=yes"
        self.length: int | None = None
        """What is said of the length of the archive, where that is not its length."""
        self.halts = threading.Event()
        """Held back half-way through the archive, until this is set."""
        self.halts.set()
        self.halfway = threading.Event()
        self.ends = threading.Event()
        """What leads to the archive is held back part of the way too, until this is set."""
        self.ends.set()
        self.direct = 0
        """The port the same is met at without a proxy."""
        self.told: list[tuple[str, dict[str, str]]] = []
        """The headers of each request: `proxy`, or the host it was for."""


@contextlib.contextmanager
def serving(certificates: tuple[Path, Path]) -> Generator[GitHub]:
    """GitHub, behind a proxy that takes whoever asks for any of its hosts there."""
    held = GitHub(certificates[0])
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(certificates[1])

    class Answers(http.server.BaseHTTPRequestHandler):
        host = ""

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 -- as it is called
            """Says nothing of who asked."""

        def do_CONNECT(self) -> None:
            held.told.append(("proxy", dict(self.headers)))
            self.send_response(200)
            self.end_headers()
            self.host = self.path.partition(":")[0]
            self.connection = context.wrap_socket(self.connection, server_side=True)
            self.rfile = self.connection.makefile("rb")
            self.wfile = self.connection.makefile("wb", buffering=0)
            self.handle_one_request()

        def do_GET(self) -> None:
            host = self.host or self.headers["Host"].partition(":")[0]
            held.told.append((host, dict(self.headers)))
            held.asked.append(f"https://{host}{self.path}")
            if host == "github.com" and held.status == 200:
                whole = held.ends.is_set()
                self.send_response(302)
                self.send_header("Strict-Transport-Security", "max-age=31536000")
                self.send_header("Location", held.leads)
                self.send_header("Content-Length", "0" if whole else str(1 << 40))
                self.end_headers()
                if not whole:
                    self.wfile.write(b"it is elsewhere")
                    held.ends.wait(30)
                return
            self.send_response(held.status)
            self.send_header("Strict-Transport-Security", "max-age=31536000")
            body = held.body if held.status == 200 else b""
            length = len(body) if held.length is None else held.length
            self.send_header("Content-Length", str(length))
            self.end_headers()
            half = len(body) // 2
            self.wfile.write(body[:half])
            held.halfway.set()
            held.halts.wait(30)
            self.wfile.write(body[half:])

    class Serving(http.server.ThreadingHTTPServer):
        daemon_threads = True

        def handle_error(self, request: Any, client_address: Any) -> None:
            """A client that let go half-way is no news."""

    with (
        Serving(("127.0.0.1", 0), Answers) as server,
        Serving(("127.0.0.1", 0), Answers) as direct,
    ):
        direct.socket = context.wrap_socket(direct.socket, server_side=True)
        held.port, held.direct = server.server_port, direct.server_port
        for one in (server, direct):
            threading.Thread(target=one.serve_forever, daemon=True).start()
        try:
            yield held
        finally:
            held.halts.set()
            held.ends.set()
            for one in (server, direct):
                one.shutdown()


def nowhere(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Directories of its own, and a checkout that has built none of the programs."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    for name in ("CONFIG", "DATA", "STATE", "CACHE"):
        monkeypatch.setenv(f"XDG_{name}_HOME", str(tmp_path / name.lower()))
    (tmp_path / "run").mkdir(mode=0o700)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "run"))
    for one in CLIENTS:
        monkeypatch.setattr(f"{one}._target", lambda: None)
    monkeypatch.setattr("hmz.sdk._internal.reach.connector._target", lambda: None)


class Released:
    """A client of a release, on a machine of its own, which reaches the GitHub given."""

    def __init__(self, at: Path, github: GitHub, patch: pytest.MonkeyPatch) -> None:
        self.programs = at / "data" / "hmz" / "programs"
        self.manifest = at / "programs.json"
        self.github = github
        self._patch = patch
        for name in [one for one in os.environ if one.lower().endswith("_proxy")]:
            patch.delenv(name)
        patch.setenv("HTTPS_PROXY", f"http://127.0.0.1:{github.port}")
        patch.setenv("SSL_CERT_FILE", str(github.authority))
        patch.delenv("REQUESTS_CA_BUNDLE", raising=False)
        patch.setattr("hmz.sdk.programs.MANIFEST", self.manifest)
        self.becomes(VERSION)

    def becomes(self, version: str, *, builds: str = PLATFORM) -> None:
        """It is of a version now, whose archive is the one GitHub holds."""
        self.version = version
        digest = hashlib.sha256(self.github.body).hexdigest()
        said = {"version": version, "sha256": {builds: digest}}
        self.manifest.write_text(json.dumps(said))
        # As each package's metadata has it, which is this checkout's here.
        for one in CLIENTS:
            self._patch.setattr(f"{one}.version", lambda: version)

    @property
    def at(self) -> Path:
        return self.programs / self.version

    @property
    def url(self) -> str:
        return (
            "https://github.com/humanfia/humanize/releases/download/"
            f"v{self.version}/hmz-daemon-{self.version}-{PLATFORM}.tar.gz"
        )

    def left(self) -> list[str]:
        """Everything in the programs directory, whatever it is called."""
        if not self.programs.is_dir():
            return []
        return sorted(one.name for one in self.programs.iterdir())

    def unpacked(self, version: str, days: float = 0) -> Path:
        """The programs of a release, put there so many days ago."""
        at = self.programs / version
        for name in PROGRAMS:
            one = at / name
            one.parent.mkdir(parents=True, exist_ok=True)
            one.write_text("#!/bin/sh\n")
            one.chmod(0o755)
        then = time.time() - days * 86400
        os.utime(at, (then, then))
        return at
