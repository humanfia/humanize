"""A run that reaches nothing outside its own process: what every unit test starts from.

Each of these replaces what would reach out of the process -- a build of `coganchor`, asking it
whether this machine can fence, a controller holding a turn, an env driver imported and made
-- with a stand-in. `hmz/tests/unit/conftest.py` applies every one to every unit test; an
integration test of a harness driver's agent run against stand-in processes applies them itself
(:func:`offline`), so that it reads the same command lines and drives the same fakes.
"""

from __future__ import annotations

import io
import subprocess
from typing import TYPE_CHECKING, Any

from hmz.cli._internal.reach import ssh as cli_ssh
from hmz.coganchor import binary, controller, fence
from hmz.coganchor._internal.reach import ssh
from tests.support.homes import setting

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    import pytest

__all__ = [
    "coganchor",
    "coganchor_stand_in",
    "drivers_are_not_loaded",
    "fences_hold",
    "offline",
    "turns_are_processes",
]


def coganchor_stand_in(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """An empty file standing in for a build of `coganchor`."""
    stand_in = tmp_path_factory.mktemp("coganchor") / "coganchor"
    stand_in.write_text("")
    return stand_in


def coganchor(stand_in: Path) -> None:
    """`HUMANIZE_COGANCHOR` naming the stand-in, whatever is built or not.

    The command lines a unit test reads name `coganchor` by its path, and a unit test runs
    nothing: it must not depend on whether this checkout has a build of the crate, or where
    one is. A test about finding the build says for itself what the variable names.
    """
    setting(binary.VARIABLE, value=str(stand_in))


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


def drivers_are_not_loaded(monkeypatch: pytest.MonkeyPatch) -> None:
    """An env driver that is never loaded, opening every machine as this one.

    Opening is asking the driver, imported into this process from a package of its own,
    which a unit test of another package does not load; and every run opens its own
    workspace, a machine of the `local` driver. So the host a test is handed answers as that
    driver does -- this machine, in the directory asked, nothing brought up -- and a test
    about another driver says for itself what its host answers.
    """
    from hmz.drivers.envdriving import hosting
    from hmz.envdrivers import Check, Sandbox

    class Here:
        def __init__(self, driver: Any) -> None:
            self.driver = driver

        async def can(self) -> frozenset[str]:
            return frozenset()

        async def open(self, config: Any, req: Any) -> Sandbox:
            del config
            return Sandbox(
                handle=req.name, target="local", workdir=req.workdir, managed=False
            )

        async def close(self, box: Any) -> None:
            del box

        async def check(self, config: Any) -> Check:
            del config
            return Check(ok=True)

        def stop(self) -> None:
            pass

    monkeypatch.setattr(hosting, "hosted", Here)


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


def offline(stand_in: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Every stand-in above at once, as every unit test runs under them."""

    def ssh_config(argv: list[str], **_: object) -> bytes:
        return f"hostname {argv[-1]}\ncontrolmaster false\n".encode()

    monkeypatch.setattr(ssh, "check_output", ssh_config)
    monkeypatch.setattr(cli_ssh, "check_output", ssh_config)
    coganchor(stand_in)
    fences_hold(monkeypatch)
    turns_are_processes(monkeypatch)
    drivers_are_not_loaded(monkeypatch)
