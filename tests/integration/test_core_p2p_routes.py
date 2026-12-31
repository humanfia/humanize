"""A daemon reached by `p2p` alone: each client has hmz-connector find it, and dials nothing.

The daemon is on one machine and the client on another, with one wire between them and no
internet (`tests/support/apart.py`). What leads off the client's machine is looked at from
outside: which program holds each socket, and what the client's own were told to reach.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import pty
import struct
import sys
import termios
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from hmz.sdk._internal.reach import connector as connector_bin
from hmz.sdk._internal.reach import daemon as daemon_bin
from tests.support.apart import Between, Watch, near, until, why_not

if TYPE_CHECKING:
    from collections.abc import Iterator

ROOT = Path(__file__).resolve().parents[2]

pytestmark = [
    pytest.mark.skipif(
        daemon_bin.found() is None or connector_bin.found() is None,
        reason="needs hmz-daemon and hmz-connector built",
    ),
    pytest.mark.skipif(
        sys.platform != "linux", reason="networks of their own are Linux's"
    ),
]


@pytest.fixture
def between(tmp_path: Path) -> Iterator[tuple[Between, str]]:
    """Two machines, the first's daemon reachable by `p2p` and named `far` on the second."""
    if why := why_not():
        # Where every change is checked there are networks, and nothing passes for want of them.
        (pytest.fail if os.environ.get("CI") else pytest.skip)(why)
    made = Between(tmp_path, Path(os.environ["XDG_RUNTIME_DIR"]))
    try:
        there = tmp_path / "of-the-far-one"
        there.mkdir()
        made.first.hmz("workspace", "add", str(there))
        secret = json.loads(made.first.hmz("secret", "create", "one", "--json"))
        # The one that a command starts goes once nobody needs it: `serve` starts its own.
        daemon = str(daemon_bin.found())
        made.first.runs(daemon, "stop")
        served = [daemon, "serve", "--listen", "p2p"]
        made.runs(made.first, *served)
        until(lambda: made.recorded(made.first), "the daemon of `serve`")
        made.second.hmz("remote", "add", "far", "p2p", given=secret["secret"] + "\n")
        yield made, str(there)
    finally:
        made.ends()


def _holds(made: Between, watch: Watch) -> None:
    """Every connection off the client's machine is hmz-connector's, and there was one."""
    programs = {one.program for one in watch.held.values()}
    assert programs == {"hmz-connector"}, f"these lead off it:\n{watch.told()}"
    asked = [one for one in made.second.reached() if not near(one[2])]
    assert not asked, "a client's own sockets were told to reach these"


def test_a_command_leaves_a_p2p_route_to_the_connector(
    between: tuple[Between, str],
) -> None:
    """REQ-CLI-013."""
    made, workspace = between
    with Watch(made.second, made.asked) as watch:
        said = made.second.hmz("workspace", "list", "-t", "far", "--json")
    assert workspace in said
    _holds(made, watch)


def test_a_program_leaves_a_p2p_route_to_the_connector(
    between: tuple[Between, str],
) -> None:
    """REQ-SDK-008."""
    made, workspace = between
    program = """
from hmz.sdk.client import Client
with Client.named("far") as client:
    print(client.call("workspaces.list"))
"""
    with Watch(made.second, made.asked) as watch:
        said = made.second.runs(sys.executable, "-c", program)
    assert workspace in said
    _holds(made, watch)


def test_the_terminal_interface_leaves_a_p2p_route_to_the_connector(
    between: tuple[Between, str],
) -> None:
    """REQ-TUI-004."""
    made, workspace = between
    here, there = pty.openpty()
    fcntl.ioctl(there, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 120, 0, 0))

    def attached() -> bool | None:
        said = made.first.hmz("remote", "runners", "--json")
        return True if workspace in said else None

    def reads() -> None:
        # Taken for it never to wait on a terminal nobody reads.
        with contextlib.suppress(OSError):
            while os.read(here, 65536):
                pass

    with Watch(made.second, made.asked) as watch:
        line = [sys.executable, "-m", "hmz", "tui", "-t", "far", "-w", workspace]
        made.draws(made.second, there, *line)
        os.close(there)
        threading.Thread(target=reads, daemon=True).start()
        until(attached, "the interface to attach to the far daemon")
    _holds(made, watch)


def test_the_web_interface_leaves_a_p2p_route_to_the_connector(
    between: tuple[Between, str],
) -> None:
    """REQ-WEB-006."""
    made, workspace = between
    page = """
import json, sys
from types import SimpleNamespace
from urllib.parse import urlsplit
from tests.support.doubles_web import Browser
address, secret = sys.argv[1], sys.stdin.readline().strip()
browser = Browser(SimpleNamespace(address=address, port=urlsplit(address).port))
browser.signs_in()
with browser.session("/dial?route=p2p", secret) as session:
    print(json.dumps(session.call("workspaces.list")))
"""
    settings = made.second.home / "config" / "hmz" / "settings.toml"
    secret = _secret(settings)
    log = made.second.home / f"{Path(sys.executable).name}.log"

    def address() -> str | None:
        said = log.read_text() if log.exists() else ""
        _, found, rest = said.partition("hmz-web: ")
        return rest.split()[0] if found and "\n" in rest else None

    with Watch(made.second, made.asked) as watch:
        served = [sys.executable, "-m", "hmz.web", "--no-open", "--port", "0"]
        made.runs(made.second, *served)
        at = until(address, "the address it is served at")
        made.second.env["PYTHONPATH"] += os.pathsep + str(ROOT)
        said = made.second.runs(sys.executable, "-c", page, at, given=secret + "\n")
    assert workspace in said
    _holds(made, watch)


def _secret(settings: Path) -> str:
    import tomllib

    written: dict[str, Any] = tomllib.loads(settings.read_text())
    return next(one["secret"] for one in written["daemons"] if one["name"] == "far")
