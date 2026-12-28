"""`hmz doctor` against a controller that does not answer, and one on a machine of an older hmz.

The first is a socket that says hello and nothing after it. The second is reached over the
stand-in `ssh` of `doubles_ssh`, whose `uv` writes down whatever it is asked to install.
"""

from __future__ import annotations

import contextlib
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from hmz.cli import main
from hmz.sdk._internal import where
from hmz.sdk._internal.reach import daemons
from hmz.sdk._internal.rpc import PROTOCOL
from tests.support.doubles_ssh import Host, faked, written

if TYPE_CHECKING:
    from collections.abc import Iterator

pytestmark = [
    pytest.mark.timeout(180),
]

#: How long a test waits for something another process or thread is doing.
PATIENCE = 60.0


class Mute:
    """A daemon that says hello, and then hears every call and answers none."""

    def __init__(self, at: Path) -> None:
        self.at = at
        self.heard: list[str] = []
        self._listening = socket.socket(socket.AF_UNIX)
        self._listening.bind(str(at))
        self._listening.listen()
        self._held: list[socket.socket] = []
        threading.Thread(target=self._serves, daemon=True).start()

    def _serves(self) -> None:
        while True:
            try:
                one, _ = self._listening.accept()
            except OSError:
                return
            self._held.append(one)
            threading.Thread(target=self._hears, args=(one,), daemon=True).start()

    def _hears(self, one: socket.socket) -> None:
        with contextlib.suppress(OSError, ValueError), one.makefile("rb") as lines:
            for line in lines:
                call = json.loads(line)
                self.heard.append(call["method"])
                if call["method"] == "session.hello":
                    said = {
                        "daemon": "mute",
                        "device": "local",
                        "machine": "mute",
                        "newer": "",
                        "protocol": PROTOCOL,
                        "version": "0.0.0",
                        "wsl": None,
                    }
                    answer = {"jsonrpc": "2.0", "id": call["id"], "result": said}
                    one.sendall(json.dumps(answer).encode() + b"\n")

    def asked(self) -> list[str]:
        """What it was asked, but for what the session itself says: its hello, its cancels."""
        return [one for one in self.heard if not one.startswith("session.")]

    def close(self) -> None:
        for one in (self._listening, *self._held):
            # Woken first: closing alone leaves an `accept` or a read under way.
            with contextlib.suppress(OSError):
                one.shutdown(socket.SHUT_RDWR)
            one.close()


@pytest.fixture
def mute() -> Iterator[Mute]:
    """Such a daemon, written down as `mute`."""
    made = Mute(Path(tempfile.mkdtemp(prefix="m")) / "sock")
    written({"name": "mute", "routes": [f"unix:{made.at}"]})
    yield made
    made.close()


def _checks(said: str) -> dict[str, dict[str, str]]:
    return {one["name"]: one for one in json.loads(said)["checks"]}


def test_a_controller_that_answers_nothing_is_reported_with_the_rest(
    mute: Mute, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("hmz.cli.doctor._PATIENCE", 1.0, raising=False)
    ended: list[int] = []
    running = threading.Thread(
        target=lambda: ended.append(main(["doctor", "-t", "mute", "--json"])),
        daemon=True,
    )
    running.start()
    running.join(PATIENCE / 3)
    assert ended == [0], mute.heard

    said = _checks(capsys.readouterr().out)
    assert said["controller"]["status"] == "ok"
    assert "storage" in said
    assert "settings" in said
    for name in ("harnesses", "env-drivers"):
        assert said[name]["status"] == "warn"
        assert "did not say" in said[name]["summary"]
    # The second question is not waited out as well. The first is the one no driver is asked for.
    assert mute.asked() == ["envdrivers.list"]


@pytest.mark.parametrize("options", [[], ["--json"]], ids=["text", "json"])
def test_an_interrupt_ends_it_with_130_and_not_a_word(
    options: list[str], mute: Mute
) -> None:
    """hmz(1): interrupted by SIGINT, a command exits 130 and writes nothing more."""
    running = subprocess.Popen(
        [sys.executable, "-m", "hmz", "doctor", "-t", "mute", *options],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        ending = time.monotonic() + PATIENCE
        while not mute.asked():
            assert running.poll() is None, running.communicate()
            assert time.monotonic() < ending, mute.heard
            time.sleep(0.05)
        running.send_signal(signal.SIGINT)
        out, err = running.communicate(timeout=PATIENCE)
    finally:
        running.kill()
        running.wait()
    assert (running.returncode, out, err) == (130, "", "")


@pytest.fixture
def host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Host]:
    """The other machine, written down as `box`, whose hmz is older than this one."""
    found = faked(tmp_path, monkeypatch, "1.0.0")
    written({"name": "box", "routes": ["ssh://me@box.example"]})
    monkeypatch.setattr(daemons, "_here_version", lambda: "1.2.3")
    yield found
    # The daemon started there to be asked, which outlives its client.
    pid = where.held(found.tmp / f"hmz-{os.getuid()}").get("pid")
    if isinstance(pid, int):
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGTERM)


def _of_box(
    capsys: pytest.CaptureFixture[str], *, status: int
) -> dict[str, dict[str, str]]:
    ended: Any = main(["doctor", "-t", "box", "--json"])
    out = capsys.readouterr().out
    assert ended == status, out
    return _checks(out)


def test_a_look_at_another_machine_replaces_nothing_there(
    host: Host, capsys: pytest.CaptureFixture[str]
) -> None:
    """hmz-doctor(1): its checks are read-only, and it modifies no files."""
    controller = _of_box(capsys, status=0)["controller"]
    assert host.installed() == ""
    # What it did not mend it says.
    assert controller["status"] == "warn"
    assert "hmz 1.0.0" in controller["summary"]
    assert "hmz 1.2.3" in controller["summary"]


def test_one_too_old_to_be_reached_there_is_left_as_well(
    host: Host, capsys: pytest.CaptureFixture[str]
) -> None:
    host.predates_daemons()
    controller = _of_box(capsys, status=3)["controller"]
    assert host.installed() == ""
    assert controller["status"] == "fail"
    assert "hmz 1.0.0 on box is too old to be reached" in controller["summary"]
