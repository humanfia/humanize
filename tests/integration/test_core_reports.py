"""Where a report of Humanize's own failures goes: to its Sentry project and nowhere else.

INV-SDK-001: `observability.endpoints` of `protocol/sdk/effects.yaml` and of
`protocol/tui/effects.yaml` name that project alone, and `docs/user/reporting.md` says so to
whoever answers the question.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler
from typing import TYPE_CHECKING, cast

import pytest

from tests.support.loopback import Bound

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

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


class _Listener(Bound):
    """A server on this machine that notes the path of each request it is sent."""

    def __init__(self) -> None:
        self.heard: list[str] = []
        super().__init__(("127.0.0.1", 0), _Notes)

    @property
    def at(self) -> str:
        return f"127.0.0.1:{self.server_address[1]}"


class _Notes(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        self.rfile.read(int(self.headers.get("content-length") or 0))
        cast("_Listener", self.server).heard.append(self.path)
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


@pytest.mark.parametrize(
    "module", ["hmz.sdk._internal.telemetry", "hmz.tui._internal.telemetry"]
)
def test_a_report_goes_nowhere_a_variable_names(
    module: str, listener: _Listener, project: _Listener, tmp_path: Path
) -> None:
    """INV-SDK-001: with `SENTRY_SPOTLIGHT` set, on and then off."""
    done = subprocess.run(
        [sys.executable, "-c", _REPORTS, module, f"http://key@{project.at}/1"],
        env={
            "PATH": os.environ["PATH"],
            "HOME": str(tmp_path),
            "SENTRY_SPOTLIGHT": f"http://{listener.at}/stream",
        },
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    assert project.heard, "the report made while reporting was on never went"
    assert len(project.heard) == 1
    assert listener.heard == []
