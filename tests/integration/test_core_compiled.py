"""Each client out of an installation nobody may write to, and out of one that may be.

What Python compiles it leaves beside the modules of the second, for the next process. Of the
first it can leave nothing, and that is all that differs.
"""

from __future__ import annotations

import contextlib
import fcntl
import os
import pty
import re
import signal
import struct
import subprocess
import termios
import threading
import urllib.request
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from hmz.sdk._internal.reach import daemon as daemon_bin
from hmz.sdk.client import Client
from tests.support.core.machine import PATIENCE, Machine, until
from tests.support.doubles_core import write_flow
from tests.support.installed import Installation

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

pytestmark = pytest.mark.skipif(
    daemon_bin.found() is None, reason="needs hmz-daemon built"
)

FLOW = """
from hmz.flows import *


@flow
async def one(task, *, agents: AgentCollection, envs: EnvCollection, params: FlowParams):
    return f"did {task}"
"""

#: How long what compiles all it imports is waited for.
SLOWLY = 4 * PATIENCE


class Here(Machine):
    """A machine whose clients and whose daemon are of one installation."""

    def __init__(self, at: Path, installation: Installation) -> None:
        super().__init__(at / "home")
        self.installation = installation
        self.env.update(installation.env)
        self.workspace = at / "project"
        self.workspace.mkdir()
        self.flow = write_flow(at, "one", FLOW)
        settings = Path(self.env["XDG_CONFIG_HOME"], "hmz/settings.toml")
        settings.parent.mkdir(parents=True)
        settings.write_text("enable_sentry = false\n")

    def said(self, *argv: str) -> tuple[int, str, str]:
        """How a Python of it ends, and what it writes."""
        ended = subprocess.run(
            [self.installation.python, *argv],
            env=self.env,
            cwd=self.workspace,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
            timeout=SLOWLY,
        )
        return ended.returncode, ended.stdout, ended.stderr

    def opens(
        self, *argv: str, on: int, module: str = "hmz"
    ) -> subprocess.Popen[bytes]:
        opened = subprocess.Popen(
            [self.installation.python, "-m", module, *argv],
            env={**self.env, "TERM": "xterm-256color"},
            cwd=self.workspace,
            stdin=on,
            stdout=on,
            stderr=on,
            start_new_session=True,
        )
        self.started.append(opened)
        return opened


@pytest.fixture
def here(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Here]:
    made = Here(tmp_path, Installation(tmp_path / "installed"))
    for name, value in made.env.items():
        if not name.startswith("PYTHON"):
            monkeypatch.setenv(name, value)
    made.env["HMZ_PYTHON"] = str(made.installation.hosts)
    try:
        yield made
    finally:
        made.ends()


def holds[T](here: Here, at: Path, does: Callable[[], T]) -> None:
    """Does it where nobody may write, and then where one may: it is the same."""
    with here.installation.kept_from_writing():
        if os.access(here.installation.library, os.W_OK):
            pytest.skip("whoever runs this may write anywhere")
        # Not before: as it starts, the daemon starts Pythons of the installation by itself.
        here.controls()
        here.daemon()
        said = does()
        # Answered once each driver of a harness has said what it is, in a Python of its own.
        with Client.local() as client:
            assert client.harnesses.skills()
        # Nor anywhere else, however that is laid out.
        assert list(at.rglob("*.pyc")) == []
    assert does() == said
    assert here.installation.compiled() != set()


@pytest.mark.parametrize(
    "line", [["version"], ["run", "--help"], ["run", "list"], ["run"]], ids=" ".join
)
def test_a_command_runs_where_nobody_may_write(
    here: Here, tmp_path: Path, line: list[str]
) -> None:
    """INV-CLI-006."""
    if line == ["run"]:
        line = ["run", "-f", here.flow, "-p", "budget.duration=60", "it"]

    def does() -> tuple[int, str, str]:
        status, out, err = here.said("-m", "hmz", *line)
        assert status == 0, err
        return status, out, err

    holds(here, tmp_path, does)


def test_a_program_runs_where_nobody_may_write(here: Here, tmp_path: Path) -> None:
    """INV-SDK-003."""
    program = f"""
from hmz.sdk import Hmz
print(Hmz({str(here.workspace)!r}).run({here.flow!r}, "it", budget={{"duration": 60}}).run())
"""

    def does() -> tuple[int, str, str]:
        said = here.said("-c", program)
        assert said == (0, "did it\n", "")
        return said

    holds(here, tmp_path, does)


def test_the_terminal_interface_runs_where_nobody_may_write(
    here: Here, tmp_path: Path
) -> None:
    """INV-TUI-003."""

    def does() -> int:
        terminal, there = pty.openpty()
        fcntl.ioctl(there, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 120, 0, 0))
        opened = here.opens("tui", "-w", str(here.workspace), on=there)
        os.close(there)
        drawn = bytearray()

        def reads() -> None:
            # Taken for it never to wait on a terminal nobody reads.
            with contextlib.suppress(OSError):
                while part := os.read(terminal, 65536):
                    drawn.extend(part)

        reading = threading.Thread(target=reads, daemon=True)
        reading.start()

        def attached() -> bool | None:
            assert opened.poll() is None, bytes(drawn[-4000:])
            with Client.local() as client:
                every = client.hosts.list()
                return (
                    any(
                        client.hosts.status(one.workspace, one.slot)["clients"]
                        for one in every
                    )
                    or None
                )

        # Pressed until it is taken: a terminal is not read yet as its interface attaches.
        def left() -> int | None:
            with contextlib.suppress(OSError):
                os.write(terminal, b"\x11")
            with contextlib.suppress(subprocess.TimeoutExpired):
                return opened.wait(0.5)
            return None

        until(attached, "the interface to attach")
        status = until(left, "the interface to end")
        reading.join(PATIENCE)
        os.close(terminal)
        assert status == 0, bytes(drawn[-4000:])
        assert not re.search(rb"pycache|\.pyc|[Pp]ermission|[Rr]ead-only", drawn)
        return status

    holds(here, tmp_path, does)


def test_the_web_interface_runs_where_nobody_may_write(
    here: Here, tmp_path: Path
) -> None:
    """INV-WEB-004."""
    log = tmp_path / "log"

    def does() -> tuple[int, str]:
        with log.open("wb") as on:
            opened = here.opens(
                *("--no-open", "--port", "0"), on=on.fileno(), module="hmz.web"
            )

        def address() -> str | None:
            assert opened.poll() is None, log.read_text()
            found = re.search(r"hmz-web: (\S+)\n", log.read_text())
            return found[1] if found else None

        at = until(address, "the address it is served at")
        with urllib.request.urlopen(at, timeout=PATIENCE) as page:  # noqa: S310 -- its own
            assert b"<html" in page.read()
            status = page.status
        os.killpg(opened.pid, signal.SIGTERM)
        opened.wait(PATIENCE)
        return status, log.read_text().replace(at, "")

    holds(here, tmp_path, does)
