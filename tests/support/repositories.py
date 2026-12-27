"""A host of git repositories over https that asks whoever comes for a password.

It lets in the password `token` alone, and keeps what it was asked for and each sign-in it was
sent. It is on 127.0.0.1: a git is led to it, whichever host it is asked to reach, by an
`insteadOf` of its own configuration (:meth:`Host.stands_for`).
"""

from __future__ import annotations

import os
import shutil
import ssl
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING, Any, Self, cast

if TYPE_CHECKING:
    from pathlib import Path

#: What a git here is told: nothing of whoever runs the test.
OWN = {
    "PATH": os.environ.get("PATH", os.defpath),
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_SYSTEM": os.devnull,
}

#: Whoever signs in as `x`, as a helper here says, or as `token`, as a program asked twice does.
LET_IN = ("Basic eDp0b2tlbg==", "Basic dG9rZW46dG9rZW4=")


def git(at: Path, *said: str) -> None:
    """Runs a git of the test's own in a repository."""
    who = ("-c", "user.name=t", "-c", "user.email=t@t.test")
    done = subprocess.run(
        ["git", *who, "-c", "commit.gpgsign=false", *said],
        cwd=at,
        env=OWN,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr


def committed(at: Path, *tags: str) -> Path:
    """Makes a directory a repository, with all there is in it committed."""
    git(at, "init", "--quiet", "--initial-branch=main")
    git(at, "add", "--all")
    git(at, "commit", "--quiet", "-m", "x")
    for tag in tags:
        git(at, "tag", tag)
    return at


def certificate(under: Path) -> tuple[Path, Path]:
    """What a host at 127.0.0.1 proves itself by, and its key."""
    made, key = under / "cert.pem", under / "key.pem"
    subprocess.run(
        [
            *("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes"),
            *("-days", "2", "-subj", "/CN=127.0.0.1"),
            *("-addext", "subjectAltName=IP:127.0.0.1"),
            *("-out", str(made), "-keyout", str(key)),
        ],
        check=True,
        capture_output=True,
    )
    return made, key


class _Asked(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        pass

    def _answers(self, status: int, headers: dict[str, str], body: bytes = b"") -> None:
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        host = cast("Host", self.server)
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        host.asked.append(self.path)
        for name in ("Authorization", "X-Token"):
            if said := self.headers.get(name):
                host.signs.append(said)
        if self.headers.get("Authorization") not in LET_IN:
            self._answers(401, {"WWW-Authenticate": 'Basic realm="x"'})
            return
        path, _, query = self.path.partition("?")
        told = OWN | {
            "GIT_PROJECT_ROOT": str(host.root),
            "GIT_HTTP_EXPORT_ALL": "1",
            "REMOTE_USER": "x",
            "REQUEST_METHOD": self.command,
            "PATH_INFO": path,
            "QUERY_STRING": query,
            "CONTENT_TYPE": self.headers.get("Content-Type", ""),
            "CONTENT_LENGTH": str(len(body)),
            "HTTP_CONTENT_ENCODING": self.headers.get("Content-Encoding", ""),
            "HTTP_GIT_PROTOCOL": self.headers.get("Git-Protocol", ""),
        }
        served = subprocess.run(
            [shutil.which("git", path=OWN["PATH"]) or "git", "http-backend"],
            input=body,
            env=told,
            stdout=subprocess.PIPE,
            check=True,
        ).stdout
        head, _, body = served.partition(b"\r\n\r\n")
        lines = [line.partition(": ") for line in head.decode().split("\r\n")]
        headers = {name: value for name, _, value in lines}
        status = int(headers.pop("Status", "200").split()[0])
        self._answers(status, headers, body)

    do_POST = do_GET  # noqa: N815 -- as the base class names it


class Host(ThreadingHTTPServer):
    """One host, serving every repository of a directory for as long as it is entered.

    Attributes:
      root: The directory of its repositories.
      asked: Every path it was asked for.
      signs: Every sign-in it was sent.
    """

    def __init__(self, root: Path, proof: tuple[Path, Path]) -> None:
        super().__init__(("127.0.0.1", 0), _Asked)
        root.mkdir(parents=True, exist_ok=True)
        self.root = root
        self.asked: list[str] = []
        self.signs: list[str] = []
        self._trusts = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self._trusts.load_cert_chain(*proof)

    def finish_request(self, request: Any, client_address: Any) -> None:
        # Shaken hands with here, in the thread of this one alone.
        with self._trusts.wrap_socket(request, server_side=True) as shaken:
            super().finish_request(shaken, client_address)

    def handle_error(self, request: Any, client_address: Any) -> None:
        pass

    def __enter__(self) -> Self:
        threading.Thread(target=self.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_: object) -> None:
        self.shutdown()
        self.server_close()

    def stands_for(self, host: str) -> str:
        """The configuration that has git ask here what it is to ask a host over https."""
        at = f"https://127.0.0.1:{self.server_port}/"
        return f'[url "{at}"]\n\tinsteadOf = https://{host}/\n'

    def heard(self) -> tuple[list[str], list[str]]:
        """The sign-ins it was sent and the paths it was asked for since this was last asked."""
        signs, self.signs = self.signs, []
        asked, self.asked = self.asked, []
        return signs, asked
