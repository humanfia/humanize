"""The owner of a harness-driver process: the other end of `protocol/harnessdriver/openrpc.json`.

It starts the process, keeps the blobs of both sides, answers what the driver asks and holds
every line either side sends to the document. Written from the document alone, and of nothing of
the host's.
"""

from __future__ import annotations

import base64
import contextlib
import fcntl
import hashlib
import json
import os
import select
import subprocess
import sys
import termios
import threading
import time
from concurrent.futures import Future
from pathlib import Path
from typing import TYPE_CHECKING, Any, Self, cast

import jsonschema

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

ROOT = Path(__file__).resolve().parents[4]
DOCUMENT = json.loads(
    (ROOT / "protocol" / "harnessdriver" / "openrpc.json").read_text(encoding="utf-8")
)
#: The longest line either side may send, its line feed included.
LONGEST = 16_777_216
#: The packages of Humanize's own harness drivers, and of its env drivers.
BUILTIN = ROOT / "packages" / "hmz-drivers"
#: A harness that does what its prompt says, step by step.
SCRIPTED = ROOT / "tests" / "support" / "harnessdrivers" / "scripted"

_METHODS = {
    one["name"]: one for one in (*DOCUMENT["methods"], *DOCUMENT["x-notifications"])
}


def _validator(schema: Mapping[str, Any]) -> Any:
    return jsonschema.Draft202012Validator(
        {"components": DOCUMENT["components"], **schema}
    )


def _params(method: str) -> Any:
    said = _METHODS[method]["params"]
    return _validator(
        {
            "type": "object",
            "additionalProperties": False,
            "required": [one["name"] for one in said if one.get("required")],
            "properties": {one["name"]: one["schema"] for one in said},
        }
    )


PARAMS = {name: _params(name) for name in _METHODS}
RESULTS = {
    name: _validator(one["result"]["schema"])
    for name, one in _METHODS.items()
    if "result" in one
}
ERROR = _validator({"$ref": "#/components/schemas/ErrorData"})


class Refused(Exception):  # noqa: N818 -- an answer, which the test asked for
    """What a call was refused with."""

    def __init__(self, error: dict[str, Any]) -> None:
        super().__init__(f"{error['data']['kind']}: {error['message']}")
        self.message: str = error["message"]
        self.data: dict[str, Any] = error["data"]
        self.kind: str = error["data"]["kind"]


class Pending:
    """A call sent, whose answer may be waited for or given up on."""

    def __init__(self, owner: Owner, method: str, id_: int) -> None:
        self.id = id_
        self.method = method
        self._owner = owner
        self._answer: Future[dict[str, Any]] = Future()

    def answered(self, message: dict[str, Any]) -> None:
        self._answer.set_result(message)

    @property
    def done(self) -> bool:
        return self._answer.done()

    def result(self, timeout: float = 60) -> Any:
        """What it answered.

        Raises:
          Refused: What it was refused with.
        """
        said = self._answer.result(timeout)
        if "error" in said:
            raise Refused(said["error"])
        return said["result"]

    def refused(self, timeout: float = 60) -> Refused:
        """What it was refused with, which it must be."""
        try:
            said = self.result(timeout)
        except Refused as why:
            return why
        raise AssertionError(f"{self.method} answered {said}")

    def cancel(self) -> None:
        self._owner.sends({"method": "rpc.cancel", "params": {"id": self.id}})


def unchanged(moment: Mapping[str, Any]) -> dict[str, Any]:
    """The verdict that changes nothing, for a moment no hook hangs at."""
    said: dict[str, dict[str, Any]] = {
        "pre_tool_use": {"block": False, "reason": ""},
        "permission_request": {"allow": True, "reason": ""},
        "notification": {},
        "subagent_start": {"context": ""},
        "subagent_stop": {"block": False, "reason": ""},
        "ask_user": {"answer": None},
    }
    return {"hook": moment["hook"], **said[moment["hook"]]}


def runs_here(method: str, asked: dict[str, Any]) -> dict[str, Any]:
    """What a session is opened or moved with, its CLI run here where that says nothing of it.

    Of a harness that asks for no program, and has nothing of its own kept.
    """
    if method not in ("session.open", "session.move") or "runs" in asked:
        return asked
    said = {
        "where": "here",
        "cwd": str(Path(asked["placement"]["workdir"]).expanduser()),
        "home": None,
        "kept": None,
        "given": None,
        "unpacked": None,
        "skills": None,
        "answers": False,
        "fenced": False,
        "native": False,
        "tools": ["hmz-tools", "--stdio"],
        "hook": ["hmz-hook"],
    }
    return {**asked, "runs": said}


#: Has a package be one of Humanize's own.
OWN = """
import pathlib
from hmz.drivers.harnessdriving import served
served.builtin = lambda: pathlib.Path({root!r})
"""


class Owner:
    """A driver process, and the conversation with it.

    Attributes:
      heard: Everything it sent, in order: `(method, params)` for a call or a notification,
        and `("answer", message)` for an answer.
      on: What answers each method it calls, given its params: a dict, or a Fault-like dict
        under `error`.
      wrong: What of all it sent the document does not allow.
      adds: What it says besides in what it calls, given that: where a session's CLI runs.
      lets_go: Ends the CLIs it started, once their driver is gone.
    """

    def __init__(
        self,
        root: Path,
        *,
        env: Mapping[str, str] | None = None,
        hello: bool = True,
        before: str = "",
    ) -> None:
        """Starts it.

        Args:
          root: The package it is to serve.
          env: Variables of its environment, besides this test's.
          hello: Whether to say hello.
          before: Python it runs first, which shortens a wait that is not to be waited out.
        """
        import tomllib

        said = tomllib.loads((root / "hmz.toml").read_text(encoding="utf-8"))
        self.plugin = {
            "id": said["id"],
            "root": str(root),
            "format": "0",
            "object": said["driver"]["object"],
        }
        self.heard: list[tuple[str, Any]] = []
        self.wrong: list[str] = []
        self.adds: Callable[[str, dict[str, Any]], dict[str, Any]] = runs_here
        self.lets_go: Callable[[], None] = lambda: None
        self.on: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
            "hook.invoke": lambda params: unchanged(params["moment"]),
            "session.record": lambda _params: {},
        }
        self.cancelled: set[object] = set()
        self._blobs: dict[str, bytearray] = {}
        self._waiting: dict[int, Pending] = {}
        self._answered: set[int] = set()
        self._calls = 0
        self._lock = threading.Lock()
        self._news = threading.Condition()
        #: Cleared while it is to read nothing of what it is sent; what the driver logs it reads on.
        self.reading = threading.Event()
        self.reading.set()
        started = ["-EPm", "hmz.drivers"]
        if before:
            runs = "import runpy; runpy.run_module('hmz.drivers', run_name='__main__')"
            started = ["-EPc", f"{before}\n{runs}"]
        self.process = subprocess.Popen(
            [sys.executable, *started],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env={**os.environ, **(env or {})},
        )
        self.log = bytearray()
        for reads in (self._reads, self._logs):
            threading.Thread(target=reads, daemon=True).start()
        if hello:
            assert self.hello() == {"protocol": "1", "starts": "owner"}

    def __enter__(self) -> Self:
        return self

    def __exit__(self, kind: type[BaseException] | None, *_raised: object) -> None:
        status = self.ends()
        if kind is None:
            assert not self.wrong, "\n".join(self.wrong)
            assert status == 0, self.log.decode(errors="replace")[-4000:]

    def ends(self, timeout: float = 45) -> int:
        """Ends its input, and answers what it exited with."""
        self.reading.set()
        stdin = cast("Any", self.process.stdin)
        with contextlib.suppress(OSError):
            stdin.close()
        try:
            return self.process.wait(timeout)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
            return -1
        finally:
            self.lets_go()

    def goes(self) -> None:
        """Ends its input and reads no more of it, as an owner that ends does."""
        with contextlib.suppress(OSError):
            cast("Any", self.process.stdin).close()
        nowhere = os.open(os.devnull, os.O_RDONLY)
        os.dup2(nowhere, cast("Any", self.process.stdout).fileno())
        os.close(nowhere)

    # ----------------------------------------------------------------------- calls

    def hello(self, **over: Any) -> Any:
        owner = {"pid": os.getpid(), "started": "2026-12-25T00:00:00Z"}
        said = {"protocol": "1", "owner": owner, "plugin": self.plugin, **over}
        return self.call("driver.hello", **said)

    def call(self, method: str, /, **params: Any) -> Any:
        """Calls it, and answers what it answered."""
        return self.start(method, **params).result()

    def refused(self, method: str, /, **params: Any) -> Refused:
        """Calls it, and answers what it was refused with, which it must be."""
        return self.start(method, **params).refused()

    def start(self, method: str, /, **params: Any) -> Pending:
        """Sends a call, which the document allows."""
        params = self.adds(method, params)
        errors = list(PARAMS[method].iter_errors(params))
        assert not errors, errors[0].message
        return self.raw(method, params)

    def raw(self, method: str, params: dict[str, Any]) -> Pending:
        """Sends a call, whatever the document says of it."""
        with self._lock:
            self._calls += 1
            call = Pending(self, method, self._calls)
            self._waiting[call.id] = call
        self.sends({"id": call.id, "method": method, "params": params})
        return call

    def sends(self, message: dict[str, Any]) -> None:
        line = json.dumps({"jsonrpc": "2.0", **message}).encode() + b"\n"
        assert len(line) <= LONGEST
        stdin = cast("Any", self.process.stdin)
        with self._lock:
            stdin.write(line)
            stdin.flush()

    def blob(self, value: object) -> dict[str, Any]:
        """A value put aside, as a message names it."""
        data = (value if isinstance(value, str) else json.dumps(value)).encode()
        id_ = f"blob-{len(self._blobs)}-owner"
        self._blobs[id_] = bytearray(data)
        said = hashlib.sha256(data).hexdigest()
        return {"$blob": {"id": id_, "size": len(data), "sha256": said}}

    def whole(self, value: Any) -> Any:
        """A value with every blob it names back in its place, as JSON or else as text."""
        if isinstance(value, list):
            return [self.whole(one) for one in cast("list[Any]", value)]
        if not isinstance(value, dict):
            return value
        value = cast("dict[str, Any]", value)
        if list(value) == ["$blob"]:
            text = bytes(self._blobs[value["$blob"]["id"]]).decode()
            try:
                return json.loads(text)
            except ValueError:
                return text
        return {key: self.whole(one) for key, one in value.items()}

    # --------------------------------------------------------------------- reading

    def waits_for_us(self) -> bool:
        """Whether the pipe to an owner that reads nothing is full, so that the driver waits."""
        pipe = cast("Any", self.process.stdout).fileno()
        held = bytearray(4)
        fcntl.ioctl(pipe, termios.FIONREAD, held)
        # What was read already of its first page is room that nothing can be written to.
        room = fcntl.fcntl(pipe, fcntl.F_GETPIPE_SZ) - int.from_bytes(
            held, sys.byteorder
        )
        return room < select.PIPE_BUF

    def _logs(self) -> None:
        for line in cast("Any", self.process.stderr):
            self.log += line

    def _reads(self) -> None:
        for line in cast("Any", self.process.stdout):
            self.reading.wait()
            if len(line) > LONGEST:
                self.wrong.append(f"a line of {len(line)} bytes")
            message = json.loads(line)
            if "method" in message:
                self._called(message)
            else:
                self._settles(message)
            with self._news:
                self._news.notify_all()

    def _checks(self, validator: Any, value: Any, what: str) -> None:
        self.wrong += [
            f"{what}: {why.json_path}: {why.message[:300]}"
            for why in validator.iter_errors(self.whole(value))
        ]

    def _called(self, message: dict[str, Any]) -> None:
        method, params = message["method"], message.get("params", {})
        said = _METHODS.get(method)
        if said is None or said.get("x-direction") == "owner-to-driver":
            self.wrong.append(f"it called {method}")
            return
        self._checks(PARAMS[method], params, method)
        self.heard.append((method, params))
        if "id" not in message:
            if method == "rpc.cancel":
                self.cancelled.add(params["id"])
            return
        threading.Thread(target=self._answers, args=(message,), daemon=True).start()

    def _answers(self, message: dict[str, Any]) -> None:
        method, params = message["method"], message["params"]
        if method.startswith("blob."):
            result = self._blobbed(method, params)
        else:
            params = {**self.whole(params), "id": message["id"]}
            result = self.on[method](params)
        if "error" in result:
            self.sends({"id": message["id"], **result})
            return
        self._checks(RESULTS[method], result, f"this owner's {method}")
        # Given up on, a question may be answered once the conversation is over.
        with contextlib.suppress(OSError, ValueError):
            self.sends({"id": message["id"], "result": result})

    def _blobbed(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        if method == "blob.create":
            id_ = f"blob-{len(self._blobs)}"
            self._blobs[id_] = bytearray(params["size"])
            return {"id": id_}
        held = self._blobs[params["blob"]]
        if method == "blob.write":
            data = base64.b64decode(params["data"])
            held[params["offset"] : params["offset"] + len(data)] = data
            return {}
        if method == "blob.read":
            at = params["offset"]
            piece = bytes(held[at : at + params["length"]])
            return {"data": base64.b64encode(piece).decode()}
        return {}

    def _settles(self, message: dict[str, Any]) -> None:
        self.heard.append(("answer", message))
        id_ = message["id"]
        if id_ is None:
            self.wrong.append(f"it answered no call: {message}")
            return
        call = self._waiting.get(id_)
        if call is None or id_ in self._answered:
            self.wrong.append(f"it answered {id_} again: {message}")
            return
        self._answered.add(id_)
        if "error" in message:
            self._checks(ERROR, message["error"]["data"], f"the error of {call.method}")
        elif call.method in RESULTS:
            self._checks(
                RESULTS[call.method], message["result"], f"the answer of {call.method}"
            )
        call.answered(message)

    # --------------------------------------------------------------------- what was heard

    def of(self, method: str, **like: Any) -> list[dict[str, Any]]:
        """The params of everything it sent by a method, whose members are as given."""
        return [
            params
            for name, params in list(self.heard)
            if name == method
            and all(params.get(key) == value for key, value in like.items())
        ]

    def events(self, turn_id: str) -> list[tuple[str, str]]:
        """What the agent said in a turn: `(kind, text)`."""
        return [
            (one["kind"], self.whole(one["text"]))
            for one in self.of("turn.event", turn_id=turn_id)
        ]

    def waits(self, until: Callable[[], object], timeout: float = 60) -> None:
        """Waits until something is so, asked again as each message comes."""
        ends = time.monotonic() + timeout
        with self._news:
            while not until():
                left = ends - time.monotonic()
                assert left > 0, f"never so; it said {self.heard[-5:]}"
                self._news.wait(min(left, 0.2))
