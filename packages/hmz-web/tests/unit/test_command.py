"""The command line of `hmz-web`: what it reads, what it serves by, and how it ends."""

from __future__ import annotations

import errno
import os
import subprocess
import sys
from typing import TYPE_CHECKING
from unittest import mock

import pytest

import hmz.web
from hmz.web.command import run

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture
def serve(monkeypatch: pytest.MonkeyPatch) -> mock.Mock:
    """What serves the page, stood in for."""
    stood = mock.Mock()
    monkeypatch.setattr(hmz.web, "serve", stood)
    return stood


def test_what_the_line_says_is_what_it_serves_by(serve: mock.Mock) -> None:
    code = run(
        [
            "--host",
            "0.0.0.0",  # noqa: S104
            "--port",
            "8080",
            "--allow-host",
            "hmz.example.com",
            "--allow-host",
            "hmz.example.com:8443",
            "--origin",
            "https://hmz.example.com",
            "--no-open",
        ]
    )

    assert code == 0
    serve.assert_called_once()
    said = serve.call_args.kwargs
    assert said["host"] == "0.0.0.0"  # noqa: S104
    assert said["port"] == 8080
    assert said["allow_hosts"] == ("hmz.example.com", "hmz.example.com:8443")
    assert said["origin"] == "https://hmz.example.com"


@pytest.mark.parametrize("bad_host", ["", "not-an-ip", "http://127.0.0.1"])
def test_it_rejects_invalid_host_as_usage_error(
    bad_host: str,
    serve: mock.Mock,
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as exited:
        run(["--host", bad_host])

    assert exited.value.code == 2
    assert "argument --host" in capsys.readouterr().err
    serve.assert_not_called()


@pytest.mark.parametrize(
    "argv",
    [
        ["--allow-host", "https://hmz.example.com"],
        ["--allow-host", "hmz.example.com", "--allow-host", "https://bad.example"],
    ],
)
def test_it_rejects_invalid_allow_host_as_usage_error(
    argv: list[str],
    serve: mock.Mock,
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as exited:
        run(argv)

    assert exited.value.code == 2
    assert "argument --allow-host" in capsys.readouterr().err
    serve.assert_not_called()


_OLDER = ConnectionError("held by an older Humanize")
_OLDER.errno = errno.EADDRINUSE


@pytest.mark.parametrize(
    ("why", "status", "said"),
    [
        (
            ConnectionError("no socket"),
            3,
            "the controller cannot be reached: no socket",
        ),
        (_OLDER, 1, "held by an older Humanize"),
        (OSError("in use"), 1, "the web interface cannot be served: in use"),
    ],
)
def test_it_tells_a_controller_not_reached_from_a_page_not_served(
    why: Exception,
    status: int,
    said: str,
    serve: mock.Mock,
    capsys: pytest.CaptureFixture[str],
) -> None:
    serve.side_effect = why

    assert run(["--no-open"]) == status
    assert capsys.readouterr().err == f"hmz-web: {said}\n"


def test_what_brings_the_controller_there_is_asked_before_anything_is_served(
    serve: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    brings = mock.Mock(side_effect=ConnectionError("nothing to fetch"))

    assert run(["--no-open", "-q"], prog="hmz web", brings=brings) == 3

    brings.assert_called_once_with(True)
    serve.assert_not_called()
    assert capsys.readouterr().err == (
        "hmz web: the controller cannot be reached: nothing to fetch\n"
    )
    # Never for a line that is refused.
    with pytest.raises(SystemExit):
        run(["--host", "nowhere"], brings=brings)
    assert run(["-t", "nosuch"], brings=brings) == 1
    brings.assert_called_once()


def test_an_address_nobody_reads_is_no_controller_that_cannot_be_reached(
    tmp_path: Path,
) -> None:
    """hmz-web(1): 3 only where the controller "could not be reached or started"."""
    # Its own process: what is still unwritten as Python ends is written again.
    serves = (
        "import sys, hmz.web\n"
        "def serve(*, shown, **_): shown('http://127.0.0.1:7777/')\n"
        "hmz.web.serve = serve\n"
        "sys.exit(hmz.web.run(['--no-open']))"
    )
    read, write = os.pipe()
    os.close(read)
    try:
        ran = subprocess.run(
            [sys.executable, "-c", serves],
            env={
                "HOME": str(tmp_path),
                "PATH": "/usr/bin:/bin",
                "PYTHONPATH": os.pathsep.join(sys.path),
            },
            stdout=write,
            stderr=subprocess.PIPE,
            text=True,
            check=False,
        )
    finally:
        os.close(write)
    assert (ran.returncode, ran.stderr) == (
        1,
        "hmz-web: the web interface cannot be served: [Errno 32] Broken pipe\n",
    )


def test_started_with_its_streams_closed_it_serves_and_ends_as_it_would(
    serve: mock.Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Python has None for a standard stream that was closed as it started."""
    monkeypatch.setattr("sys.stdout", None)
    monkeypatch.setattr("sys.stderr", None)

    assert run(["--no-open"]) == 0
    serve.call_args.kwargs["shown"]("http://127.0.0.1:7777/")
    assert run(["--no-open", "--target", "other"]) == 1
    serve.side_effect = ConnectionRefusedError("nobody is there")
    assert run(["--no-open"]) == 3
