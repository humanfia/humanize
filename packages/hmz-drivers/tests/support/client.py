"""The Python client of `coganchor` (`hmz.coganchor`), kept from what is outside a test.

A plugin of every pytest run, as `tests/support/suite.py` loads it: every package that starts an
agent does so through this client. `tests/support` itself knows `coganchor` as a program alone, so
that this file goes with the client.
"""

from __future__ import annotations

import io
import subprocess
import sys
from typing import TYPE_CHECKING, Any

import pytest

import hmz.coganchor.backends
import hmz.coganchor.models
from hmz.coganchor import controller, fence
from hmz.coganchor._internal.reach import ssh
from tests.support import homes, standing
from tests.support.unit import is_unit_test

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from hmz.coganchor._internal.model.accounts import Model

__all__ = ["fences_hold", "offline", "stands_in", "turns_are_processes"]

#: Asking a backend what it runs, kept so that `asking` can give it back.
_ASKS = hmz.coganchor.models.ask


@pytest.fixture(autouse=True)
def _finds_no_installed_agent(
    _no_real_agents: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Hides every coding agent installed here, where the test is one they are hidden from.

    The client looks for a CLI on `PATH`, which :func:`tests.support.homes.hide_agents` narrows,
    then where an installer puts one: here to those places under the home, the test's own.
    """
    if not homes.hides_agents():
        return
    installed = hmz.coganchor.backends._INSTALLED_AT  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
    monkeypatch.setattr(
        hmz.coganchor.backends,
        "_INSTALLED_AT",
        tuple(one for one in installed if one.startswith("~")),
    )


@pytest.fixture(autouse=True)
def _asks_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    """Never starts a real coding agent to ask what models it runs."""

    def refuse(cli: str, provider: str = "", seconds: float = 0.0) -> tuple[Model, ...]:
        raise AssertionError(f"the suite does not start {cli} to ask what it runs")

    monkeypatch.setattr(hmz.coganchor.models, "ask", refuse)


@pytest.fixture
def asking(_asks_nothing: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """Gives a test about the asking the real `hmz.coganchor.models.ask` back."""
    monkeypatch.setattr(hmz.coganchor.models, "ask", _ASKS)


@pytest.fixture(autouse=True)
def _each_test_asks_whether_it_can_supervise() -> Iterator[None]:
    """Leaves no test the no of the one before: it would skip, or hold its agents otherwise.

    A yes is kept for good, and is as good for the next test. A no is kept for a minute, or for
    good where there is no `coganchor`: that is what the test found that stood in for one, or for
    whatever starts it.
    """
    yield
    if redirect := sys.modules.get("hmz.coganchor.providers.redirect"):
        said = vars(redirect)["_SUPERVISES"]
        said[:] = [one for one in said if one[0]]


@pytest.fixture(autouse=True)
def _client_offline(
    request: pytest.FixtureRequest, _offline: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A unit test's client reaches nothing outside its own process (:func:`stands_in`)."""
    if is_unit_test(request.path):
        stands_in(monkeypatch)


def offline(stand_in: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Every stand-in that a unit test runs under, the client's and all the others."""
    standing.offline(stand_in, monkeypatch)
    stands_in(monkeypatch)


def stands_in(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every stand-in of the client's below at once."""

    def ssh_config(argv: list[str], **_: object) -> bytes:
        return f"hostname {argv[-1]}\ncontrolmaster false\n".encode()

    monkeypatch.setattr(ssh, "check_output", ssh_config)
    fences_hold(monkeypatch)
    turns_are_processes(monkeypatch)


def fences_hold(monkeypatch: pytest.MonkeyPatch) -> None:
    """This machine able to fence the filesystem and the network, carve-outs and all.

    Asking is running `coganchor internal able`, which a unit test does not do; a test about a
    machine that cannot fence says so itself.
    """

    def able(sandbox: str = "auto") -> fence.Able:
        del sandbox
        return fence.Able(fs=True, net=True)

    monkeypatch.setattr(fence, "able", able)

    def held(_: fence.Fence) -> str | None:
        return None

    monkeypatch.setattr(fence, "unheld", held)

    def forecast(
        policy: fence.Fence, *, supervised: bool = False, sandbox: str = ""
    ) -> tuple[fence.Fence, dict[str, str], bool, dict[str, str]]:
        del supervised, sandbox
        return policy, {}, False, {}

    monkeypatch.setattr(fence, "forecast", forecast)


def turns_are_processes(monkeypatch: pytest.MonkeyPatch) -> None:
    """A coganchor controller that is never reached, its turns started as `subprocess.Popen`.

    A unit test reaches no controller: `controller.shared()` is one stand-in for the test, a
    session every call on which but `session.hello` fails, whose methods a test replaces for
    itself. A turn it was asked for is spawned through whatever is where `subprocess.Popen` was
    by then -- with `launch` naming what the controller was to hold it under -- and read back
    in bytes, as the controller hands a turn back.
    """
    standing = controller.Controller(lambda _told: _Nowhere(), kind="cli")

    def turn(cog: dict[str, Any] | None, argv: list[str], **asked: Any) -> _Turned:
        launch = {
            "cog": cog or None,
            "cred": asked.get("cred"),
            "fence": asked.get("fence"),
            "callbacks": asked.get("callbacks"),
        }
        popen: Any = subprocess.Popen
        return _Turned(
            popen(
                argv,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=asked.get("env"),
                cwd=asked.get("cwd"),
                launch=launch,
            )
        )

    monkeypatch.setattr(standing, "start_turn", turn)
    monkeypatch.setattr(controller, "shared", lambda: standing)


class _Nowhere:
    """A session to a controller that says hello and answers nothing else."""

    closed = False

    def call(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: float | None = None,
    ) -> Any:
        del params, timeout
        if method == "session.hello":
            return {"version": "coganchor 0", "protocol": controller.PROTOCOL, "pid": 0}
        if method == "callbacks.open":
            # A handle, for a turn whose callbacks nothing will ever make.
            return {"callbacks": "callbacks-0"}
        if method == "callbacks.close":
            return {}
        raise ConnectionRefusedError(f"a unit test reaches no controller ({method})")

    def closing(self, told: Any) -> None:
        del told

    def close(self) -> None:
        return


class _Out(io.RawIOBase):
    """A stand-in's stream of text lines, read as bytes."""

    def __init__(self, stream: Any) -> None:
        self._stream = stream
        self._lines: Iterator[str] | None = None
        self._held = b""

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: Any) -> int:
        if not self._held and self._stream is not None:
            if self._lines is None:
                self._lines = iter(self._stream)
            self._held = next(self._lines, "").encode()
        taken, self._held = self._held[: len(buffer)], self._held[len(buffer) :]
        buffer[: len(taken)] = taken
        return len(taken)

    def close(self) -> None:
        if not self.closed and self._stream is not None:
            self._stream.close()
        super().close()


class _In(io.RawIOBase):
    """A stand-in's stdin of text, written as bytes."""

    def __init__(self, stream: Any) -> None:
        self._stream = stream

    def writable(self) -> bool:
        return True

    def write(self, data: Any) -> int:
        self._stream.write(bytes(data).decode())
        return len(data)

    def close(self) -> None:
        if not self.closed:
            self._stream.close()
        super().close()


class _Turned:
    """A stand-in process, as the controller hands a turn back: in bytes, as `Popen` is."""

    def __init__(self, proc: Any) -> None:
        self.proc = proc
        self.pid: int | None = getattr(proc, "pid", None)
        # Fenced nowhere: the controller says no backend for it, here or anywhere else.
        self.backend = ""
        self.fenced: tuple[tuple[str, bool], ...] = ()
        self.stdout: Any = io.BufferedReader(_Out(proc.stdout))
        self.stderr: Any = io.BufferedReader(_Out(getattr(proc, "stderr", None)))
        self.stdin: Any = (
            io.BufferedWriter(_In(proc.stdin)) if proc.stdin is not None else None
        )

    @property
    def returncode(self) -> int | None:
        return self.proc.returncode

    def poll(self) -> int | None:
        return self.proc.poll()

    def wait(self, timeout: float | None = None) -> int:
        return self.proc.wait(timeout)

    def send_signal(self, sig: int) -> None:
        sending = getattr(self.proc, "send_signal", None)
        if sending is not None:
            sending(sig)
        else:
            self.proc.kill()

    def terminate(self) -> None:
        self.proc.terminate()

    def kill(self) -> None:
        self.proc.kill()
