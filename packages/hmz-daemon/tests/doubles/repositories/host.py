"""A host of git repositories, over https, over http and over git's own protocol.

    host.py <directory of the repositories> <certificate> <key> <what it is sent>

The ports it serves https, http and git on are said on one line. Each sign-in it is sent is kept
on a line of the last file, and whatever it is asked for as `asked <scheme> <path>`. What is asked
of it under `/moved/` is sent on to where the same is over http, and under `/sent/` to where it is
over https. Over the first two it lets in the password `token` alone.
"""

import os
import ssl
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from socketserver import BaseRequestHandler, TCPServer, ThreadingTCPServer
from typing import Any

#: Whoever signs in as `x` or as `token`.
LET_IN = ("Basic eDp0b2tlbg==", "Basic dG9rZW46dG9rZW4=")

#: What a git here is told: nothing of whoever runs the test.
OWN = {
    "PATH": os.environ["PATH"],
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_CONFIG_SYSTEM": "/dev/null",
}


def keeps(said: str) -> None:
    with Path(sys.argv[4]).open("a") as kept:
        kept.write(f"{said}\n")


class Asked(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        pass

    def answers(self, status: int, headers: dict[str, str], body: bytes = b"") -> None:
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        keeps(f"asked {'http' if self.server is plain else 'https'} {self.path}")
        if self.path.startswith("/moved/"):
            to = f"http://127.0.0.1:{plain.server_port}{self.path[len('/moved') :]}"
            return self.answers(302, {"Location": to})
        if self.path.startswith("/sent/"):
            to = f"https://127.0.0.1:{secure.server_port}{self.path[len('/sent') :]}"
            return self.answers(302, {"Location": to})
        for name in ("Authorization", "X-Token"):
            if said := self.headers.get(name):
                keeps(said)
        if self.headers.get("Authorization") not in LET_IN:
            return self.answers(401, {"WWW-Authenticate": 'Basic realm="x"'})
        path, _, query = self.path.partition("?")
        told = OWN | {
            "GIT_PROJECT_ROOT": sys.argv[1],
            "GIT_HTTP_EXPORT_ALL": "1",
            "REQUEST_METHOD": self.command,
            "PATH_INFO": path,
            "QUERY_STRING": query,
            "CONTENT_TYPE": self.headers.get("Content-Type", ""),
            "CONTENT_LENGTH": str(len(body)),
            "HTTP_CONTENT_ENCODING": self.headers.get("Content-Encoding", ""),
            "HTTP_GIT_PROTOCOL": self.headers.get("Git-Protocol", ""),
        }
        served = subprocess.run(
            ["git", "http-backend"],
            input=body,
            env=told,
            stdout=subprocess.PIPE,
            check=True,
        ).stdout
        head, _, body = served.partition(b"\r\n\r\n")
        lines = [line.partition(": ") for line in head.decode().split("\r\n")]
        headers = {name: value for name, _, value in lines}
        status = int(headers.pop("Status", "200").split()[0])
        return self.answers(status, headers, body)

    def do_POST(self) -> None:
        self.do_GET()

    def do_HEAD(self) -> None:
        self.do_GET()


class Bound(ThreadingHTTPServer):
    """Does not ask DNS what the loopback is called, which takes 35 seconds on a CI runner's Mac."""

    def server_bind(self) -> None:
        TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name, self.server_port = str(host), int(port)


class Protected(Bound):
    def finish_request(self, request: Any, client_address: Any) -> None:
        # Shaken hands with here, in the thread of this one alone.
        with trusts.wrap_socket(request, server_side=True) as shaken:
            super().finish_request(shaken, client_address)

    def handle_error(self, request: Any, client_address: Any) -> None:
        pass


class Own(BaseRequestHandler):
    """Git's own protocol, which lets in whoever comes."""

    def handle(self) -> None:
        keeps("asked git")
        subprocess.run(
            ["git", "daemon", "--inetd", "--export-all", f"--base-path={sys.argv[1]}"],
            stdin=self.request,
            stdout=self.request,
            env=OWN,
            check=False,
        )


def shown(certificate: str, key: str) -> ssl.SSLContext:
    """What the protected one speaks: TLS 1.2 or later, as whoever the certificate names."""
    speaks = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    speaks.minimum_version = ssl.TLSVersion.TLSv1_2
    speaks.load_cert_chain(certificate, key)
    return speaks


trusts = shown(sys.argv[2], sys.argv[3])
plain = Bound(("127.0.0.1", 0), Asked)
secure = Protected(("127.0.0.1", 0), Asked)
own = ThreadingTCPServer(("127.0.0.1", 0), Own)
for one in (plain, own):
    threading.Thread(target=one.serve_forever, daemon=True).start()
sys.stdout.write(f"{secure.server_port} {plain.server_port} {own.server_address[1]}\n")
sys.stdout.flush()
secure.serve_forever()
