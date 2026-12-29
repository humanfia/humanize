"""Where a report of Humanize's own failures goes: to its Sentry project and nowhere else.

INV-SDK-001: `observability.endpoints` of the `effects.yaml` of `protocol/sdk`, `protocol/tui`,
`protocol/cli` and `protocol/daemon` names that project alone, and `docs/user/reporting.md` says
so to whoever answers the question.
"""

from __future__ import annotations

import gzip
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING, cast

import pytest

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

#: A process that reports one failure while reporting is on, and meets another once it is off.
#: The project it reports to is one of the test's own, so that nothing leaves this machine.
_REPORTS = """
import sys
import sentry_sdk
from hmz import telemetry
telemetry.DSN = sys.argv[1]
telemetry.answered(enable_sentry=True)
telemetry.crash(RuntimeError("while it is on"))
sentry_sdk.flush(10)
telemetry.answered(enable_sentry=False)
telemetry.crash(RuntimeError("once it is off"))
try:
    raise RuntimeError("caught by the program itself")
except RuntimeError as why:
    sentry_sdk.capture_exception(why)
sentry_sdk.flush(10)
"""

#: A process that asks an address for something and starts a child, with reporting on (`on`) or
#: turned off again (`off`), and prints what of a trace the child is given.
_ASKS = """
import subprocess, sys, urllib.request
from hmz import telemetry
telemetry.DSN = sys.argv[1]
telemetry.answered(enable_sentry=True)
if sys.argv[3] == "off":
    telemetry.answered(enable_sentry=False)
urllib.request.urlopen(sys.argv[2]).read()
child = "import os; print([one for one in os.environ if one.startswith('SUBPROCESS_')])"
subprocess.run([sys.executable, "-c", child], check=True)
"""


class _Listener(ThreadingHTTPServer):
    """A server on this machine that notes each request: its path, headers and body."""

    def __init__(self) -> None:
        self.heard: list[str] = []
        self.headers: list[set[str]] = []
        self.bodies: list[str] = []
        super().__init__(("127.0.0.1", 0), _Notes)

    @property
    def at(self) -> str:
        return f"127.0.0.1:{self.server_address[1]}"


class _Notes(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.do_POST()

    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers.get("content-length") or 0))
        if self.headers.get("content-encoding") == "gzip":
            body = gzip.decompress(body)
        listener = cast("_Listener", self.server)
        listener.heard.append(self.path)
        listener.headers.append({name.lower() for name in self.headers})
        listener.bodies.append(body.decode())
        self.send_response(200)
        self.send_header("content-length", "2")
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002 -- its name there
        pass


@pytest.fixture
def listener() -> Iterator[_Listener]:
    with _Listener() as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        yield server
        server.shutdown()


@pytest.fixture
def project() -> Iterator[_Listener]:
    with _Listener() as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        yield server
        server.shutdown()


def _reports(project: _Listener, home: Path, said: dict[str, str]) -> None:
    """Has a process report to `project`, with the variables `said` set in it."""
    done = subprocess.run(
        [sys.executable, "-c", _REPORTS, f"http://key@{project.at}/1"],
        env={"PATH": os.environ["PATH"], "HOME": str(home), **said},
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    assert project.heard, "the report made while reporting was on never went"
    assert len(project.heard) == 1


def test_a_report_goes_nowhere_a_variable_names(
    listener: _Listener, project: _Listener, tmp_path: Path
) -> None:
    """INV-SDK-001: with `SENTRY_SPOTLIGHT` and `SENTRY_DSN` set, on and then off."""
    _reports(
        project,
        tmp_path,
        {
            "SENTRY_SPOTLIGHT": f"http://{listener.at}/stream",
            "SENTRY_DSN": f"http://key@{listener.at}/2",
        },
    )
    assert listener.heard == []


def test_a_report_carries_nothing_a_variable_of_another_program_says(
    project: _Listener, tmp_path: Path
) -> None:
    """INV-SDK-001: what somebody set for a program of their own is no part of a report."""
    trace = "0123456789abcdef0123456789abcdef"
    _reports(
        project,
        tmp_path,
        {
            "SENTRY_ENVIRONMENT": "their-stage",
            "SENTRY_RELEASE": "their-release",
            "SENTRY_TRACE": f"{trace}-0123456789abcdef-1",
            "SENTRY_BAGGAGE": f"sentry-trace_id={trace},sentry-environment=their-baggage",
        },
    )
    (sent,) = project.bodies
    assert "while it is on" in sent
    assert "their-" not in sent
    assert trace not in sent


@pytest.mark.parametrize("reporting", ["on", "off"])
@pytest.mark.parametrize(
    "said",
    [
        {},
        {
            "SENTRY_TRACE": "0123456789abcdef0123456789abcdef-0123456789abcdef-1",
            "SENTRY_BAGGAGE": "sentry-environment=their-baggage",
        },
    ],
    ids=["none", "theirs"],
)
def test_no_request_and_no_child_is_given_a_trace(
    listener: _Listener, tmp_path: Path, said: dict[str, str], reporting: str
) -> None:
    """INV-SDK-001: neither while reporting is on nor once it was turned off."""
    done = subprocess.run(
        [
            sys.executable,
            "-c",
            _ASKS,
            f"http://key@{listener.at}/1",
            f"http://{listener.at}/asked",
            reporting,
        ],
        env={"PATH": os.environ["PATH"], "HOME": str(tmp_path), **said},
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    assert listener.heard == ["/asked"]
    assert not listener.headers[0] & {"sentry-trace", "baggage", "traceparent"}
    assert done.stdout.strip() == "[]"
