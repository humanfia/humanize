"""`hmz tui` as it is typed, at a terminal of its own: on which daemon and workspace it opens."""

from __future__ import annotations

import contextlib
import os
import pty
import subprocess
import sys
import termios
import threading
from typing import TYPE_CHECKING

import pytest

from hmz import where
from hmz.reach import local
from hmz.reach.daemons import Daemons
from hmz.tui.shell import views
from tests.support.doubles_daemon import hosting, project, until

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence
    from pathlib import Path

pytestmark = pytest.mark.timeout(120)

#: The title of the view that opens beside the runs.
TITLE = views()["navigator"].title.upper().encode()


@pytest.fixture(autouse=True)
def typed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """The directory the line is typed in, beside a daemon that is up."""
    at = project(tmp_path, monkeypatch)
    with hosting():
        local.start()
        yield at


@pytest.mark.parametrize("target", [[], ["-t", "lab"]], ids=["local", "of another"])
def test_a_terminal_interface_opens_the_workspace_named_and_starts_nothing(
    typed: Path, tmp_path: Path, target: Sequence[str]
) -> None:
    """REQ-TUI-001."""
    asked = tmp_path / "asked"
    asked.mkdir()
    if target:
        # Another machine's as far as this one knows: a daemon it has a route to.
        routes = [f"unix:{where.at() / where.SOCKET}"]
        Daemons().write("lab", {"routes": routes})

    here, there = pty.openpty()
    termios.tcsetwinsize(there, (40, 160))
    opened = subprocess.Popen(
        [sys.executable, "-Pm", "hmz", "tui", *target, "-w", str(asked)],
        env={**os.environ, "TERM": "xterm-256color"},
        cwd=typed,
        stdin=there,
        stdout=there,
        stderr=there,
        start_new_session=True,
    )
    os.close(there)
    drawn = bytearray()

    def reads() -> None:
        # Taken for it never to wait on a terminal nobody reads.
        with contextlib.suppress(OSError):
            while part := os.read(here, 65536):
                drawn.extend(part)

    threading.Thread(target=reads, daemon=True).start()

    def attached() -> set[str]:
        assert opened.poll() is None, bytes(drawn[-4000:])
        return {one.workspace for one in local.daemons() if one.status().get("clients")}

    def left() -> bool:
        with contextlib.suppress(OSError):  # one whose other end has gone, on a Mac
            os.write(here, b"\x11")
        with contextlib.suppress(subprocess.TimeoutExpired):
            opened.wait(0.5)
        return opened.returncode is not None

    try:
        assert until(lambda: bool(attached()))
        assert attached() == {str(asked)}
        assert {one.status()["state"] for one in local.daemons()} == {"idle"}
        # Once its navigator is open: one told to end while that opens is another matter.
        assert until(lambda: TITLE in drawn)
        assert until(left)
        assert opened.returncode == 0, bytes(drawn[-4000:])
    finally:
        opened.kill()
        opened.wait()
