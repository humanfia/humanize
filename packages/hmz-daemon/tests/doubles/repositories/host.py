"""A host of git repositories, over https and over http, that lets in the password `token` alone.

    host.py <directory of the repositories> <certificate> <key> <what it is sent>

The port it serves https on is said on a line of its own. Each sign-in it is sent is kept on a
line of the last file, and so is `http` for whatever is asked over http. What is asked of it under
`/moved/` over https is sent on to where the same is over http.
"""

import os
import ssl
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

#: Whoever signs in as `x` or as `token`.
LET_IN = ("Basic eDp0b2tlbg==", "Basic dG9rZW46dG9rZW4=")


class Asked(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        pass

    def keeps(self, said: str) -> None:
        with Path(sys.argv[4]).open("a") as kept:
            kept.write(f"{said}\n")

    def answers(self, status: int, headers: dict[str, str], body: bytes = b"") -> None:
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if self.server is plain:
            self.keeps("http")
        elif self.path.startswith("/moved/"):
            to = f"http://127.0.0.1:{plain.server_port}{self.path[len('/moved') :]}"
            return self.answers(302, {"Location": to})
        for name in ("Authorization", "X-Token"):
            if said := self.headers.get(name):
                self.keeps(said)
        if self.headers.get("Authorization") not in LET_IN:
            return self.answers(401, {"WWW-Authenticate": 'Basic realm="x"'})
        path, _, query = self.path.partition("?")
        told = {
            "PATH": os.environ["PATH"],
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_CONFIG_SYSTEM": "/dev/null",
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


class Protected(ThreadingHTTPServer):
    def finish_request(self, request: Any, client_address: Any) -> None:
        # Shaken hands with here, in the thread of this one alone.
        with trusts.wrap_socket(request, server_side=True) as shaken:
            super().finish_request(shaken, client_address)

    def handle_error(self, request: Any, client_address: Any) -> None:
        pass


trusts = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
trusts.load_cert_chain(sys.argv[2], sys.argv[3])
plain = ThreadingHTTPServer(("127.0.0.1", 0), Asked)
secure = Protected(("127.0.0.1", 0), Asked)
threading.Thread(target=plain.serve_forever, daemon=True).start()
sys.stdout.write(f"{secure.server_port}\n")
sys.stdout.flush()
secure.serve_forever()
