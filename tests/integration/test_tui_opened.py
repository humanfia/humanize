"""`hmz tui` as it is typed, at a terminal of its own: on which daemon and workspace it opens."""

from __future__ import annotations

import contextlib
import os
import pty
import subprocess
import sys
import termios
import threading
from typing import TYPE_CHECKING, Any

import pytest

from hmz import where
from hmz.cli import opens
from hmz.reach import local
from hmz.reach.daemons import Daemons
from hmz.rpc import PROTOCOL, hello
from hmz.tui.shell import views
from tests.support.doubles_daemon import hosting, project, until
from tests.support.doubles_ssh import faked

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


class _App:
    """An interface that ends as soon as it is opened, keeping what each was opened with."""

    made: list[dict[str, Any]]
    return_code = 0

    def __init__(self, **given: Any) -> None:
        self.made.append(given)

    def run(self) -> None:
        pass


@pytest.fixture
def app() -> type[_App]:
    return type("App", (_App,), {"made": []})


@pytest.mark.parametrize("target", ["", "lab"], ids=["local", "of another"])
def test_a_controller_of_another_protocol_is_refused_with_1(
    app: type[_App],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    target: str,
) -> None:
    """hmz-tui(1): 1 for "an incompatible controller protocol version"."""
    Daemons().write("lab", {"routes": [f"unix:{where.at() / where.SOCKET}"]})
    newer = f"{int(PROTOCOL.split('.')[0]) + 1}.0.0"
    assert hello.__kwdefaults__ is not None
    monkeypatch.setitem(hello.__kwdefaults__, "protocol", newer)

    assert opens(app, target=target) == 1
    assert "held by an older Humanize" in capsys.readouterr().err
    assert app.made == []


def test_a_controller_being_brought_to_this_version_is_waited_for(
    app: type[_App], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-TUI-001: closing what reaches it would stop the install under way."""
    host = faked(tmp_path, monkeypatch, version="0.0.1")
    uv = host.home / ".local" / "bin" / "uv"
    uv.write_text(uv.read_text().replace("#!/bin/sh\n", "#!/bin/sh\nsleep 1\n", 1))
    monkeypatch.setattr("hmz.reach.daemons._here_version", lambda: "9.9.9")
    there = host.home / "project"
    there.mkdir()
    Daemons().write("box", {"routes": ["ssh://box.example"]})

    assert opens(app, target="box", workspace=str(there)) == 0
    assert "hmz[stdio]==9.9.9" in host.installed()
    assert [one["afar"] for one in app.made] == [("box", str(there))]
