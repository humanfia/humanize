"""The owner's end of an env driver process, every line of it held to `protocol/envdriver/`.

An :class:`Owner` starts `python -EPm hmz.drivers` as hmz does -- in a session of its own, over a
pipe each way -- and reads what it says on a thread. A line that is no message of the contract, a
second answer to a call, and progress of a call already answered are each kept as a fault, which
:meth:`Owner.ended` raises.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import threading
import time
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING, Any, Self

from jsonschema import Draft202012Validator

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping

__all__ = [
    "PATIENCE",
    "Asked",
    "Owner",
    "RefusedError",
    "lives",
    "package",
    "request",
    "until",
]

#: How long anything here may take before it is a hang.
PATIENCE = 60.0

_CONTRACT = Path(__file__).parents[4] / "protocol" / "envdriver" / "openrpc.json"


@cache
def _contract() -> dict[str, Any]:
    return json.loads(_CONTRACT.read_text(encoding="utf-8"))


@cache
def _schema(method: str, which: str) -> Any:
    """What the contract says of the `params` or the `result` of a method, or of an error."""
    said = _contract()
    if which == "error":
        schema: dict[str, Any] = {"$ref": "#/components/schemas/ErrorData"}
    else:
        methods = [*said["methods"], *said["x-notifications"]]
        (one,) = [one for one in methods if one["name"] == method]
        if which == "result":
            schema = one["result"]["schema"]
        else:
            schema = {
                "type": "object",
                "additionalProperties": False,
                "properties": {each["name"]: each["schema"] for each in one["params"]},
                "required": [
                    each["name"] for each in one["params"] if each["required"]
                ],
            }
    return Draft202012Validator({**schema, "components": said["components"]})


@cache
def _codes() -> dict[str, int]:
    errors: dict[str, Any] = _contract()["components"]["errors"]
    return {kind: said["code"] for kind, said in errors.items()}


def _errors(method: str) -> set[str]:
    (said,) = [one for one in _contract()["methods"] if one["name"] == method]
    return {one["$ref"].rpartition("/")[2] for one in said["errors"]}


class RefusedError(Exception):
    """An error a call was answered with."""

    def __init__(self, error: Mapping[str, Any]) -> None:
        super().__init__(f"{error['data']['kind']}: {error['message']}")
        self.code: int = error["code"]
        self.kind: str = error["data"]["kind"]
        self.message: str = error["message"]


class Asked:
    """One call, answered or not yet."""

    def __init__(self, owner: Owner, id_: int | str, method: str) -> None:
        self.id = id_
        self.method = method
        self.progress: list[str] = []
        self.cancelled = False
        self.answered = threading.Event()
        self.said: dict[str, Any] = {}
        self._owner = owner

    def answer(self, timeout: float = PATIENCE) -> dict[str, Any]:
        """What it answered with.

        Raises:
          RefusedError: It was refused.
        """
        assert self.answered.wait(timeout), (
            f"{self.method} is unanswered; the process said: {self._owner.log()}"
        )
        if "error" in self.said:
            raise RefusedError(self.said["error"])
        return self.said["result"]

    def refusal(self, timeout: float = PATIENCE) -> RefusedError:
        """The error it was answered with."""
        try:
            said = self.answer(timeout)
        except RefusedError as refused:
            return refused
        raise AssertionError(f"{self.method} was answered {said}")

    def cancel(self) -> None:
        self.cancelled = True
        self._owner.tells("rpc.cancel", id=self.id)


class Owner:
    """Whoever started an env driver process."""

    def __init__(
        self,
        log: Path,
        *,
        pid: int | None = None,
        env: Mapping[str, str] | None = None,
        prints_to: int | None = None,
        before: str = "",
    ) -> None:
        """Starts it.

        Args:
          log: What its standard error goes to.
          pid: Whom it is told it is owned by, or this process.
          env: Variables of its environment, besides this test's.
          prints_to: The descriptor its standard error goes to instead.
          before: Python it runs first.
        """
        self.pid = os.getpid() if pid is None else pid
        self.faults: list[str] = []
        self._over = False
        self.lines = 0
        self._log = log
        self._calls = 0
        self._lock = threading.Lock()
        self._waiting: dict[int | str, Asked] = {}
        self._unnamed: list[dict[str, Any]] = []
        started = ["-EPm", "hmz.drivers"]
        if before:
            runs = "import runpy; runpy.run_module('hmz.drivers', run_name='__main__')"
            started = ["-EPc", f"{before}\n{runs}"]
        with log.open("ab") as errors:
            self.process = subprocess.Popen(
                [sys.executable, *started],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=errors if prints_to is None else prints_to,
                env={**os.environ, **(env or {})},
                start_new_session=True,
            )
        self._reading = threading.Thread(target=self._reads, daemon=True)
        self._reading.start()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *raised: object) -> None:
        if raised[0] is None:
            self.ended()
        self.kill()

    def log(self) -> str:
        """What the process wrote on its standard error."""
        return self._log.read_text(encoding="utf-8", errors="replace")

    # --- saying

    def says(self, line: bytes) -> None:
        """Writes a line as it is."""
        assert self.process.stdin is not None
        with self._lock:
            self.process.stdin.write(line + b"\n")
            self.process.stdin.flush()

    def tells(self, method: str, **params: Any) -> None:
        _schema(method, "params").validate(params)
        said = {"jsonrpc": "2.0", "method": method, "params": params}
        self.says(json.dumps(said).encode())

    def asks(self, method: str, /, **params: Any) -> Asked:
        """Calls, with parameters the contract takes."""
        _schema(method, "params").validate(params)
        return self.asks_anyhow(method, params)

    def asks_anyhow(self, method: str, params: Any) -> Asked:
        """Calls, whatever with."""
        with self._lock:
            self._calls += 1
            # An id is a number or a text, and comes back as it was.
            id_ = self._calls if self._calls % 2 else f"call-{self._calls}"
            asked = self._waiting[id_] = Asked(self, id_, method)
        said = {"jsonrpc": "2.0", "id": id_, "method": method, "params": params}
        self.says(json.dumps(said).encode())
        return asked

    def call(self, method: str, /, **params: Any) -> dict[str, Any]:
        return self.asks(method, **params).answer()

    def refused(self, method: str, /, **params: Any) -> RefusedError:
        return self.asks(method, **params).refusal()

    def hello(self, root: Path, id_: str, object_: str) -> None:
        """Opens the conversation, for the format 0 package at `root`."""
        said = self.call(
            "driver.hello",
            protocol="1",
            owner={"pid": self.pid, "started": "2026-01-01T00:00:00Z"},
            plugin={"id": id_, "root": str(root), "format": "0", "object": object_},
        )
        assert said == {"protocol": "1"}

    # --- hearing

    def unnamed(self) -> dict[str, Any]:
        """The next answer whose id is null."""
        until(lambda: bool(self._unnamed))
        return self._unnamed.pop(0)

    def _reads(self) -> None:
        assert self.process.stdout is not None
        for line in self.process.stdout:
            self.lines += 1
            try:
                self._hears(json.loads(line))
            except Exception as why:  # noqa: BLE001 -- kept, for the test to raise
                self.faults.append(f"{line[:500]!r}: {type(why).__name__}: {why}")

    def _hears(self, said: dict[str, Any]) -> None:
        assert said.pop("jsonrpc") == "2.0"
        if "method" in said:
            assert said.keys() == {"method", "params"}
            assert said["method"] == "env.progress"
            _schema("env.progress", "params").validate(said["params"])
            asked = self._waiting[said["params"]["request_id"]]
            assert asked.method == "env.open"
            assert not asked.answered.is_set(), "progress of a call already answered"
            asked.progress.append(said["params"]["line"])
            return
        assert said.keys() in ({"id", "result"}, {"id", "error"})
        error = said.get("error")
        if error is not None:
            assert error.keys() == {"code", "message", "data"}
            _schema("", "error").validate(error["data"])
            assert error["code"] == _codes()[error["data"]["kind"]]
        if said["id"] is None:
            self._unnamed.append(said)
            return
        asked = self._waiting[said["id"]]
        assert not asked.answered.is_set(), "a second answer"
        try:
            if error is None:
                _schema(asked.method, "result").validate(said["result"])
            elif error["data"]["kind"] != "MethodNotFound":
                assert error["data"]["kind"] in _errors(asked.method)
                given_up = asked.cancelled or self._over
                assert given_up or error["data"]["kind"] != "Cancelled"
        finally:
            asked.said = said
            asked.answered.set()

    # --- ending

    def ends_input(self) -> None:
        assert self.process.stdin is not None
        self._over = True  # Which gives up every call there is.
        self.process.stdin.close()

    def ended(self) -> None:
        """Ends its input, where it did not end yet, and holds it to how it is to end."""
        if self.process.poll() is None:
            self.ends_input()
        status = self.process.wait(PATIENCE)
        self._reading.join(PATIENCE)
        assert self.faults == []
        assert status == 0, self.log()

    def kill(self) -> None:
        """Ends it and what it started, at once."""
        if self.process.poll() is None:
            os.killpg(self.process.pid, signal.SIGKILL)
            self.process.wait()
        self._reading.join(PATIENCE)


def lives(pid: int) -> bool:
    """Whether a process is there and has not ended, reaped or not."""
    asked = ["ps", "-o", "stat=", "-p", str(pid)]
    said = subprocess.run(asked, capture_output=True, text=True, check=False).stdout
    return said.strip()[:1] not in ("", "Z")


def until(holds: Callable[[], bool], within: float = PATIENCE) -> None:
    """Waits for something to hold."""
    give_up = time.monotonic() + within
    while not holds():
        assert time.monotonic() < give_up, "that never came"
        time.sleep(0.005)


def request(name: str = "run-1-box", **said: Any) -> dict[str, Any]:
    """An `OpenRequest`."""
    return {"name": name, "machine": "m", "role": "box", "workdir": "/w", **said}


def package(
    root: Path, id_: str, module: str, *, dependencies: Iterable[str] = ()
) -> Path:
    """Writes a format 0 package, whose driver is `Driver` of a module named after it."""
    root.mkdir(parents=True, exist_ok=True)
    named = f"{id_.replace('-', '_')}_driver"
    (root / "hmz.toml").write_text(
        f'format = "0"\ntype = "env-driver"\nid = "{id_}"\nname = "{id_}"\n'
        f"dependencies = {json.dumps(list(dependencies))}\n"
        f'[driver]\nobject = "{named}:Driver"\n'
    )
    (root / f"{named}.py").write_text(module)
    return root
