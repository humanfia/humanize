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

from hmz.cli._internal.reach import ssh
from tests.support.homes import setting

_COGANCHOR_ENV = "HUMANIZE_COGANCHOR"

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
    """`HUMANIZE_COGANCHOR` naming the stand-in, whatever is built or not."""
    setting(_COGANCHOR_ENV, value=str(stand_in))


def fences_hold(monkeypatch: pytest.MonkeyPatch) -> None:
    """No-op stand-in (fencing is owned by the standalone Rust coganchor binary)."""
    del monkeypatch


def turns_are_processes(monkeypatch: pytest.MonkeyPatch) -> None:
    """No-op stand-in (turns are owned by the standalone Rust daemon and coganchor binary)."""
    del monkeypatch


def drivers_are_not_loaded(monkeypatch: pytest.MonkeyPatch) -> None:
    """Env drivers run as external format-1 protocol processes, so unit tests load none."""
    del monkeypatch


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
    coganchor(stand_in)
    fences_hold(monkeypatch)
    turns_are_processes(monkeypatch)
    drivers_are_not_loaded(monkeypatch)
