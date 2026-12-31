"""Where a report of Humanize's own failures goes: to its Sentry project and nowhere else.

INV-SDK-001: `observability.endpoints` of `protocol/sdk/effects.yaml` and of
`protocol/tui/effects.yaml` name that project alone, and `docs/user/reporting.md` says so to
whoever answers the question, and what a report holds. The two manifests name as well each
variable that reporting reads, and none that it sets on a child.
"""

from __future__ import annotations

import gzip
import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest
import yaml

from tests.support.core.copies import copies
from tests.support.loopback import Bound

if TYPE_CHECKING:
    from collections.abc import Iterator

PROTOCOL = Path(__file__).resolve().parents[2] / "protocol"

#: Each copy of the module that reports, by the client whose it is.
COPIES = {
    one: f"hmz.{one}._internal.telemetry" for one in copies("telemetry", "sdk", "tui")
}

#: Each unit whose programs report, with what they do it by: the SDK's where they have no copy.
REPORTING = [(COPIES.get(unit, COPIES["sdk"]), unit) for unit in ("sdk", "tui")]

#: What a program of the user's own, traced by a Sentry of its own, has in its environment.
_THEIRS = {
    "SENTRY_TRACE": "0123456789abcdef0123456789abcdef-0123456789abcdef-1",
    "SENTRY_BAGGAGE": "sentry-trace_id=0123456789abcdef0123456789abcdef,sentry-environment=theirs",
}

#: A process that reports one failure while reporting is on, and meets another once it is off.
#: The project it reports to is one of the test's own, so that nothing leaves this machine.
_REPORTS = """
import importlib, sys
import sentry_sdk
telemetry = importlib.import_module(sys.argv[1])
telemetry.DSN = sys.argv[2]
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
import importlib, subprocess, sys, urllib.request
telemetry = importlib.import_module(sys.argv[1])
telemetry.DSN = sys.argv[2]
telemetry.answered(enable_sentry=True)
if sys.argv[4] == "off":
    telemetry.answered(enable_sentry=False)
urllib.request.urlopen(sys.argv[3]).read()
child = "import os; print([one for one in os.environ if one.startswith('SUBPROCESS_')])"
subprocess.run([sys.executable, "-c", child], check=True)
"""

#: What notes each variable that sentry-sdk asks the environment for by its name, ahead of a
#: process that prints them as it ends.
_NOTED = """
import atexit, json, os, sys
asked, get = set(), type(os.environ).__getitem__
def notes(environ, name):
    by = sys._getframe(1)
    while by.f_globals.get("__name__") in ("_collections_abc", "collections.abc"):
        by = by.f_back
    if by.f_globals.get("__name__", "").startswith("sentry_sdk"):
        asked.add(name)
    return get(environ, name)
type(os.environ).__getitem__ = notes
atexit.register(lambda: print(json.dumps(sorted(asked))))
"""

#: A process after `_NOTED` that turns reporting on and off again, and prints what was asked for
#: until then; what was asked for from then on is printed as it ends. Something failed while
#: reporting was on (`failed`), or nothing did.
_TURNED_OFF = """
import importlib
import sentry_sdk
telemetry = importlib.import_module(sys.argv[1])
telemetry.DSN = sys.argv[2]
telemetry.answered(enable_sentry=True)
if sys.argv[3] == "failed":
    telemetry.crash(RuntimeError("while it is on"))
    sentry_sdk.flush(10)
print(json.dumps(sorted(asked)))
asked.clear()
telemetry.answered(enable_sentry=False)
telemetry.crash(RuntimeError("once it is off"))
sentry_sdk.flush(10)
"""

#: A process that reports one failure and has reporting turned off, where another thread ends on
#: an error of its own while the last reports are still being let go.
_LATE = """
import importlib, sys, threading
import sentry_sdk
telemetry = importlib.import_module(sys.argv[1])
telemetry.DSN = sys.argv[2]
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
    print("failed while closing")
    close(*given, **named)
client.close = closes
telemetry.answered(enable_sentry=False)
"""


class _Listener(Bound):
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


@pytest.mark.parametrize("module", COPIES.values())
def test_a_report_goes_nowhere_a_variable_names(
    module: str, listener: _Listener, project: _Listener, tmp_path: Path
) -> None:
    """INV-SDK-001: with `SENTRY_SPOTLIGHT` and `SENTRY_DSN` set, on and then off."""
    said = {
        "SENTRY_SPOTLIGHT": f"http://{listener.at}/stream",
        "SENTRY_DSN": f"http://key@{listener.at}/2",
    }
    _done(tmp_path, said, _REPORTS, module, f"http://key@{project.at}/1")
    assert project.heard, "the report made while reporting was on never went"
    assert len(project.heard) == 1
    assert listener.heard == []


@pytest.mark.parametrize("module", COPIES.values())
def test_an_error_on_another_thread_is_not_reported_while_reporting_is_being_turned_off(
    module: str, project: _Listener, tmp_path: Path
) -> None:
    """INV-SDK-001: what was reported before still goes, and nothing that comes after."""
    said = _done(tmp_path, {}, _LATE, module, f"http://key@{project.at}/1")
    assert said.strip() == "failed while closing"
    (sent,) = project.bodies
    assert "while it is on" in sent


@pytest.mark.parametrize("module", COPIES.values())
def test_a_report_carries_no_trace_and_no_release_of_another_program(
    module: str, project: _Listener, tmp_path: Path
) -> None:
    """INV-SDK-001: what somebody set for a program of their own is no part of a report."""
    said = {**_THEIRS, "SENTRY_RELEASE": "theirs"}
    _done(tmp_path, said, _REPORTS, module, f"http://key@{project.at}/1")
    (sent,) = project.bodies
    assert "while it is on" in sent
    assert "0123456789abcdef" not in sent
    assert "theirs" not in sent


@pytest.mark.parametrize("module", COPIES.values())
@pytest.mark.parametrize("reporting", ["on", "off"])
@pytest.mark.parametrize("said", [{}, _THEIRS], ids=["none", "theirs"])
def test_no_request_and_no_child_is_given_a_trace(
    module: str,
    listener: _Listener,
    tmp_path: Path,
    said: dict[str, str],
    reporting: str,
) -> None:
    """INV-SDK-001: neither while reporting is on nor once it was turned off."""
    to, asked = f"http://key@{listener.at}/1", f"http://{listener.at}/asked"
    given = _done(tmp_path, said, _ASKS, module, to, asked, reporting)
    assert listener.heard == ["/asked"]
    traced = listener.headers[0] & {"sentry-trace", "baggage", "traceparent"}
    assert (traced, given.strip()) == (set(), "[]")


@pytest.mark.parametrize(("module", "unit"), REPORTING)
def test_every_variable_reporting_asks_for_is_declared(
    module: str, unit: str, project: _Listener, tmp_path: Path
) -> None:
    """INV-SDK-001: by sentry-sdk, on and then off, in a directory of no repository."""
    said = _done(tmp_path, {}, _NOTED + _REPORTS, module, f"http://key@{project.at}/1")
    asked = set(json.loads(said))
    declared = yaml.safe_load((PROTOCOL / unit / "effects.yaml").read_text())
    assert "SENTRY_SPOTLIGHT" in asked, "what it asks for is not noted"
    assert asked <= set(declared["env"]["read"])


@pytest.mark.parametrize("module", COPIES.values())
@pytest.mark.parametrize("so_far", ["failed", "nothing failed"])
def test_nothing_is_asked_of_the_environment_once_reporting_is_off(
    module: str, project: _Listener, tmp_path: Path, so_far: str
) -> None:
    """INV-SDK-001: sentry-sdk asks for no variable from when it is turned off."""
    to = f"http://key@{project.at}/1"
    said = _done(tmp_path, {}, _NOTED + _TURNED_OFF, module, to, so_far)
    on, off = (json.loads(line) for line in said.splitlines())
    assert "SENTRY_SPOTLIGHT" in on, "what it asks for is not noted"
    assert off == []
