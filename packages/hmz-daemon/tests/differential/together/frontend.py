"""A frontend that asks several things at once, and keeps what it is told in the order it came."""

from __future__ import annotations

import contextlib
import itertools
import json
import socket
import threading
import time
from typing import TYPE_CHECKING, Any

import sides

if TYPE_CHECKING:
    from pathlib import Path

#: How long an answer, or anything else that is to come, is waited for.
BOUND = 45.0


class Frontend:
    """One connection, read by a thread of its own."""

    def __init__(self, at: Path, name: str) -> None:
        self.name = name
        self._socket = socket.socket(socket.AF_UNIX)
        self._socket.connect(str(at))
        self._numbers = itertools.count(1)
        self._came = threading.Condition()
        self._sends = threading.Lock()
        #: What was told, as `(sub, message)`, and answered, as `(None, number)`, in order.
        self.log: list[tuple[str | None, Any]] = []
        self._answers: dict[int, dict[str, Any]] = {}
        self._over = False
        self._reads = threading.Thread(target=self._takes, daemon=True)
        self._reads.start()
        client = {"name": name, "kind": "cli"}
        self.call("session.hello", protocol=sides.protocol(), client=client)

    def _takes(self) -> None:
        with contextlib.suppress(OSError, ValueError):
            for line in self._socket.makefile("rb"):
                said = json.loads(line)
                with self._came:
                    if "id" in said:
                        self._answers[said["id"]] = said
                        self.log.append((None, said["id"]))
                    else:
                        params = said["params"]
                        self.log.append((params.get("sub", ""), params.get("message")))
                    self._came.notify_all()
        with self._came:
            self._over = True
            self._came.notify_all()

    def asks(self, method: str, /, **params: Any) -> int:
        """Sends a call, and gives its number."""
        number = next(self._numbers)
        said = {"jsonrpc": "2.0", "id": number, "method": method, "params": params}
        with self._sends:
            self._socket.sendall(json.dumps(said).encode() + b"\n")
        return number

    def answer(self, number: int) -> dict[str, Any]:
        """What a call was answered with: its result, or `{"error": ...}`."""
        until = time.monotonic() + BOUND
        with self._came:
            while number not in self._answers:
                left = until - time.monotonic()
                assert left > 0, f"{self.name}: call {number} was not answered"
                assert not self._over, f"{self.name}: the daemon hung up"
                self._came.wait(left)
            said = self._answers.pop(number)
        return said.get("result", {"error": said.get("error")})

    def call(self, method: str, /, **params: Any) -> dict[str, Any]:
        return self.answer(self.asks(method, **params))

    def does(self, method: str, /, **params: Any) -> dict[str, Any]:
        said = self.call(method, **params)
        assert "error" not in said, (method, params, said)
        return said

    def told(self, sub: str, kind: str) -> dict[str, Any]:
        """The first message of a kind a subscription was told, waited for."""
        until = time.monotonic() + BOUND
        with self._came:
            while True:
                for of, message in self.log:
                    if of == sub and message["type"] == kind:
                        return message
                left = until - time.monotonic()
                assert left > 0, f"{self.name}: no {kind} was told"
                assert not self._over, f"{self.name}: the daemon hung up"
                self._came.wait(left)

    def rests(self, seconds: float) -> None:
        """Waits until something comes, or for so long."""
        with self._came:
            self._came.wait(seconds)

    def close(self) -> None:
        """Goes as one that is killed does, whatever it has not read."""
        with contextlib.suppress(OSError):
            self._socket.shutdown(socket.SHUT_RDWR)
        self._reads.join(BOUND)
        self._socket.close()
