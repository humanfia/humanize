"""Where a report of Humanize's own failures goes: to its Sentry project and nowhere else.

INV-SDK-001: `observability.endpoints` of the `effects.yaml` of `protocol/sdk`, `protocol/tui`,
`protocol/cli` and `protocol/daemon` names that project alone, and `docs/user/reporting.md` says
so to whoever answers the question.
"""

from __future__ import annotations

import gzip
import json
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

#: A process that reports one failure, has reporting turned off and then on again, and reports
#: another.
_AGAIN = """
import sys
import sentry_sdk
from hmz import telemetry
telemetry.DSN = sys.argv[1]
telemetry.answered(enable_sentry=True)
telemetry.crash(RuntimeError("before it was off"))
telemetry.answered(enable_sentry=False)
telemetry.crash(ValueError("while it is off"))
telemetry.answered(enable_sentry=True)
telemetry.crash(KeyError("once it is on again"))
sentry_sdk.flush(10)
"""

#: A process that reports one failure and has reporting turned off, where another thread ends on
#: an error of its own while the last reports are still being let go.
_LATE = """
import sys, threading
import sentry_sdk
from hmz import telemetry
telemetry.DSN = sys.argv[1]
telemetry.answered(enable_sentry=True)
telemetry.crash(RuntimeError("while it is on"))
client = sentry_sdk.get_client()
close = client.close
def fails():
    raise ValueError("once it is off")
def closes(*given, **named):
    late = threading.Thread(target=fails)
    late.start()
    late.join()
    close(*given, **named)
client.close = closes
telemetry.answered(enable_sentry=False)
"""

#: A process as `_REPORTS` is, that prints which variables sentry-sdk asked the environment for by
#: name: while reporting was on, and from when it was turned off. It fails while reporting is on
#: only where it is told to.
_NOTED = """
import json, os, sys
import sentry_sdk
from hmz import telemetry
asked, get = set(), type(os.environ).__getitem__
def notes(environ, name):
    by = sys._getframe(1)
    while by.f_globals.get("__name__") in ("_collections_abc", "collections.abc"):
        by = by.f_back
    if by.f_globals.get("__name__", "").startswith("sentry_sdk"):
        asked.add(name)
    return get(environ, name)
type(os.environ).__getitem__ = notes
telemetry.DSN = sys.argv[1]
telemetry.answered(enable_sentry=True)
if sys.argv[2] == "failed":
    telemetry.crash(RuntimeError("while it is on"))
    sentry_sdk.flush(10)
on = sorted(asked)
asked.clear()
telemetry.answered(enable_sentry=False)
telemetry.crash(RuntimeError("once it is off"))
sentry_sdk.capture_exception(RuntimeError("caught by the program itself"))
print(json.dumps([on, sorted(asked)]))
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


def _done(home: Path, said: dict[str, str], program: str, *given: str) -> str:
    """Runs a Python program with the variables `said` set, and gives back what it prints."""
    done = subprocess.run(
        [sys.executable, "-c", program, *given],
        env={"PATH": os.environ["PATH"], "HOME": str(home), **said},
        cwd=home,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout


def _reports(project: _Listener, home: Path, said: dict[str, str]) -> None:
    """Has a process report to `project`, with the variables `said` set in it."""
    _done(home, said, _REPORTS, f"http://key@{project.at}/1")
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
    to, asked = f"http://key@{listener.at}/1", f"http://{listener.at}/asked"
    given = _done(tmp_path, said, _ASKS, to, asked, reporting)
    assert listener.heard == ["/asked"]
    assert not listener.headers[0] & {"sentry-trace", "baggage", "traceparent"}
    assert given.strip() == "[]"


@pytest.mark.parametrize("so_far", ["failed", "nothing failed"])
def test_nothing_is_asked_of_the_environment_once_reporting_is_off(
    project: _Listener, tmp_path: Path, so_far: str
) -> None:
    """INV-SDK-001: sentry-sdk asks for no variable from when it is turned off."""
    to = f"http://key@{project.at}/1"
    on, off = json.loads(_done(tmp_path, {}, _NOTED, to, so_far))
    assert "SENTRY_SPOTLIGHT" in on, "what it asks for is not noted"
    assert off == []


def test_no_git_is_run_by_reporting_or_by_turning_it_off(
    project: _Listener, tmp_path: Path
) -> None:
    """INV-SDK-001: the working directory is the user's, and no release is looked up in it."""
    ran = tmp_path / "ran"
    git = tmp_path / "bin" / "git"
    git.parent.mkdir()
    git.write_text(f'#!/bin/sh\necho "$@" >> "{ran}"\n', encoding="utf-8")
    git.chmod(0o755)
    said = {"PATH": f"{git.parent}{os.pathsep}{os.environ['PATH']}"}
    _reports(project, tmp_path, said)
    assert not ran.exists(), ran.read_text(encoding="utf-8")


def test_an_error_on_another_thread_is_not_reported_while_reporting_is_being_turned_off(
    project: _Listener, tmp_path: Path
) -> None:
    """INV-SDK-001: what was reported before still goes, and nothing that comes after."""
    _done(tmp_path, {}, _LATE, f"http://key@{project.at}/1")
    (body,) = project.bodies
    assert "while it is on" in body


def test_reporting_turned_on_again_reports(project: _Listener, tmp_path: Path) -> None:
    """INV-SDK-001: what happened while it was off stays unsaid."""
    _done(tmp_path, {}, _AGAIN, f"http://key@{project.at}/1")
    first, second = project.bodies
    assert "before it was off" in first
    assert "once it is on again" in second
