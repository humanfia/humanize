"""A daemon a flow worker is tested against, which holds every message to the contract.

It is written from `protocol/flow` alone. What a worker says wrong is kept in :attr:`Daemon.wrong`
and raised as the daemon closes; what the worker asks for is answered by a small model of a daemon,
any method of which a test replaces through :attr:`Daemon.on`.
"""

from __future__ import annotations

import base64
import contextlib
import copy
import hashlib
import itertools
import json
import os
import random
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING, Any, Self, cast

import jsonschema

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping, Sequence

ROOT = Path(__file__).parents[3]
CONTRACT = ROOT / "protocol" / "flow" / "openrpc.json"

LONGEST = 65_536
PIECE = 45_056

#: Every mixin a harness of the model serves, as `driver.get` names them.
AGENT_MIXINS = [
    "fork",
    "fork-in-place",
    "steering",
    "goal-command",
    "loop-command",
    "permission-request-hook",
    "subagent-start-hook",
    "subagent-stop-hook",
    "ask-user-hook",
    "blocking-pre-tool-use-hook",
]


#: What the machine of every environment here has.
MACHINE = {
    "cpu_count": 64,
    "memory": 137438953472,
    "gpu_count": 2,
    "gpu_memory": 25769803776,
}


class Refused(Exception):  # noqa: N818 -- an answer, not a fault of the test
    """What a method of the model refuses a call with."""

    def __init__(self, kind: str, message: str = "", **data: Any) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.data = data


class Failed(Exception):  # noqa: N818 -- likewise
    """An error the worker answered one of the daemon's calls with."""

    def __init__(self, error: dict[str, Any]) -> None:
        super().__init__(error["message"])
        self.code: int = error["code"]
        self.data: dict[str, Any] = error["data"]
        self.kind: str = error["data"]["kind"]
        self.message: str = error["message"]


# --------------------------------------------------------------------------- the contract


@cache
def contract() -> dict[str, Any]:
    """The whole of `openrpc.json`."""
    return json.loads(CONTRACT.read_text("utf-8"))


@cache
def _methods(where: str) -> dict[str, dict[str, Any]]:
    return {one["name"]: one for one in contract()[where]}


def params_schema(method: Mapping[str, Any]) -> dict[str, Any]:
    """The schema of a method's parameters, by name."""
    return {
        "type": "object",
        "additionalProperties": False,
        "required": [one["name"] for one in method["params"] if one["required"]],
        "properties": {one["name"]: one["schema"] for one in method["params"]},
    }


_VALIDATORS: dict[int, Any] = {}
_HELD: list[Any] = []


def _violations(value: object, schema: Mapping[str, Any], where: str) -> list[str]:
    key = id(schema)
    if key not in _VALIDATORS:
        _HELD.append(schema)
        whole = {**schema, "components": contract()["components"]}
        _VALIDATORS[key] = jsonschema.Draft202012Validator(whole)
    return [
        f"{where}: {'/'.join(map(str, one.absolute_path))}: {one.message[:400]}"
        for one in _VALIDATORS[key].iter_errors(value)
    ]


_SCHEMAS: dict[tuple[str, str, str], dict[str, Any]] = {}


def schema_of(side: str, method: str, which: str) -> dict[str, Any]:
    """The schema of what a method is given, or of what it answers.

    Args:
      side: `methods`, `x-notifications`, `x-calls` or `x-call-notifications`.
      method: Its name.
      which: `params` or `result`.
    """
    key = side, method, which
    if key not in _SCHEMAS:
        said = _methods(side)[method]
        _SCHEMAS[key] = (
            params_schema(said) if which == "params" else said["result"]["schema"]
        )
    return _SCHEMAS[key]


ERROR_DATA: dict[str, Any] = {"$ref": "#/components/schemas/ErrorData"}


def _alternatives(schema: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """Every schema a value may be told by, its references followed."""
    if "$ref" in schema:
        name = schema["$ref"].rpartition("/")[2]
        return _alternatives(contract()["components"]["schemas"][name])
    found: list[Mapping[str, Any]] = [schema]
    for word in ("oneOf", "anyOf", "allOf"):
        for one in schema.get(word, ()):
            found += _alternatives(one)
    return found


def _part(schema: Mapping[str, Any], key: str | int) -> Mapping[str, Any]:
    held: list[Mapping[str, Any]] = []
    for one in _alternatives(schema):
        if isinstance(key, int):
            if isinstance(one.get("items"), dict):
                held.append(one["items"])
        elif key in one.get("properties", {}):
            held.append(one["properties"][key])
        elif isinstance(one.get("additionalProperties"), dict):
            held.append(one["additionalProperties"])
    return {"anyOf": held} if held else {}


def _kind(schema: Mapping[str, Any]) -> str:
    """What a blob in a place holds: `bytes`, `text` or `json`."""
    for one in _alternatives(schema):
        if one.get("contentEncoding") == "base64":
            return "bytes"
        if one.get("type") == "string" or "string" in one.get("type", ()):
            return "text"
    return "json"


def _walk(
    value: Any, schema: Mapping[str, Any]
) -> Iterator[tuple[Any, Any, Any, Mapping[str, Any]]]:
    """Each part of a value: what holds it, by what, itself, and the schema of its place."""
    items: list[tuple[Any, Any]] = []
    if isinstance(value, dict):
        items = list(cast("dict[str, Any]", value).items())
    elif isinstance(value, list):
        items = list(enumerate(cast("list[Any]", value)))
    for key, one in items:
        within = _part(schema, key)
        yield value, key, one, within
        # Within a place no schema tells of there is no reference to a blob, but a likeness.
        if within and not _blob(one):
            yield from _walk(one, within)


def _moves(value: object, within: Mapping[str, Any]) -> bool:
    """Whether a value may go in a blob; an object told of by its members goes one by one."""
    if isinstance(value, dict):
        return not within.get("properties")
    return not within or isinstance(value, (str, list))


def _blob(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    said = cast("dict[str, Any]", value)
    return said["$blob"] if len(said) == 1 and "$blob" in said else None


# ----------------------------------------------------------------------------- the daemon


@dataclass
class Ask:
    """One call of the worker's."""

    id: Any
    method: str
    params: dict[str, Any]
    cancelled: threading.Event = field(default_factory=threading.Event)

    def held(self, seconds: float = 30) -> None:
        """Waits to be given up, and is refused as a call given up is."""
        if not self.cancelled.wait(seconds):
            raise Refused("Conflict", f"{self.method} was never given up")
        raise Refused("Cancelled", "given up")


type Answers = Callable[[Ask], Any]


class Waited:
    """One call of the daemon's, answered by a `worker.done`."""

    def __init__(self, id_: str | int, method: str) -> None:
        self.id = id_
        self.method = method
        self._done = threading.Event()
        self._said: dict[str, Any] = {}

    def settles(self, said: dict[str, Any]) -> None:
        self._said = said
        self._done.set()

    @property
    def done(self) -> bool:
        return self._done.is_set()

    def result(self, seconds: float = 60) -> Any:
        """Its result.

        Raises:
          Failed: It was answered with an error.
        """
        if not self._done.wait(seconds):
            raise TimeoutError(f"{self.method} was not answered in {seconds} s")
        if "error" in self._said:
            raise Failed(self._said["error"])
        return self._said["result"]


class Daemon:
    """The daemon of one flow worker."""

    def __init__(self) -> None:
        self.wrong: list[str] = []
        self.asks: list[Ask] = []
        self.on: dict[str, Answers] = {}
        #: The state each call kept, by its digest: what a resumed run finds.
        self.kept: dict[str | None, dict[str, str]] = {}
        self.resumes = False
        #: The package each id is fetched as: its directory, and its checkout.
        self.found: dict[str, tuple[str, str]] = {}
        self.blobs: dict[str, dict[str, Any]] = {}
        self.token = "token"
        self.closing: list[str] = []
        self._at = tempfile.mkdtemp(prefix="hf")
        self._path = str(Path(self._at, "s"))
        self._ids = itertools.count(1)
        self.lock = threading.RLock()
        self._news = threading.Condition(self.lock)
        self._items: list[dict[str, Any]] = []
        self._stopping = False
        self._waited: dict[Any, Waited] = {}
        self._open: dict[Any, Ask] = {}
        self._early: set[Any] = set()
        self._seen: set[Any] = set()
        self._taking = 0
        self.connections: set[socket.socket] = set()
        self.taker: socket.socket | None = None
        #: What is done with each connection made.
        self.serving: Callable[[socket.socket], None] = self._serves
        self.model = Model(self)
        self._server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._server.bind(self._path)
        self._server.listen(256)
        threading.Thread(target=self._accepts, daemon=True).start()

    @property
    def callback(self) -> str:
        """What `HMZ_FLOW_CALLBACK` says."""
        return f"{self.token}:{self._path}"

    def __enter__(self) -> Self:
        return self

    def __exit__(self, kind: object, error: object, tb: object) -> None:
        self.close()
        if kind is None:
            assert not self.wrong, "\n".join(self.wrong)

    def close(self) -> None:
        """Ends every connection."""
        with contextlib.suppress(OSError):
            self._server.shutdown(socket.SHUT_RDWR)
        self._server.close()
        for one in list(self.connections):
            with contextlib.suppress(OSError):
                one.shutdown(socket.SHUT_RDWR)
        shutil.rmtree(self._at, ignore_errors=True)

    # ----------------------------------------------------------- what the daemon asks for

    def call(self, method: str, **params: Any) -> Waited:
        """Hands the worker a call."""
        with self._news:
            id_ = f"d{next(self._ids)}"
            waited = self._waited[id_] = Waited(id_, method)
            self._hands({"id": id_, "method": method}, "x-calls", method, params)
        return waited

    def tells(self, method: str, **params: Any) -> None:
        """Hands the worker a notification."""
        with self._news:
            self._hands({"method": method}, "x-call-notifications", method, params)

    def _hands(
        self, head: dict[str, Any], side: str, method: str, params: dict[str, Any]
    ) -> None:
        schema = schema_of(side, method, "params")
        assert not (bad := _violations(params, schema, method)), bad
        item = {"jsonrpc": "2.0", **head, "params": self._fits(params, schema, 1000)}
        self._items.append(item)
        self._news.notify_all()

    def stop(self) -> None:
        """Has the worker end once everything it was asked is answered."""
        with self._news:
            self._stopping = True
            self._news.notify_all()

    def drops(self) -> None:
        """Ends the connection `worker.take` is on, as a daemon that died would."""
        with self._news:
            self._news.wait_for(lambda: self.taker is not None, 30)
            assert self.taker is not None
            self.taker.shutdown(socket.SHUT_RDWR)

    @property
    def taken(self) -> bool:
        """Whether the worker has taken every call made of it so far."""
        with self.lock:
            return not self._items

    def seen(self, *methods: str) -> list[dict[str, Any]]:
        """The parameters of each call of these methods, in the order they came."""
        with self.lock:
            return [one.params for one in self.asks if one.method in methods]

    def order(self, *methods: str) -> list[str]:
        """Each call of these methods, in the order they came."""
        with self.lock:
            return [one.method for one in self.asks if one.method in methods]

    def until(self, method: str, count: int = 1, seconds: float = 30) -> dict[str, Any]:
        """Waits for the so-manieth call of a method, and answers with its parameters."""
        with self._news:
            ready = self._news.wait_for(
                lambda: len(self.seen(method)) >= count, seconds
            )
            assert ready, f"{method} was not called {count} times; {self.wrong}"
            return self.seen(method)[count - 1]

    # --------------------------------------------------------------------- the connections

    def _bad(self, said: str) -> None:
        with self.lock:
            self.wrong.append(said)

    def _accepts(self) -> None:
        while True:
            try:
                one, _ = self._server.accept()
            except OSError:
                return
            with self.lock:
                self.connections.add(one)
            threading.Thread(target=self.serving, args=(one,), daemon=True).start()

    def _serves(self, one: socket.socket) -> None:
        try:
            with contextlib.suppress(OSError):
                self._reads(one)
        except Exception as error:
            # A mistake of a test's own, which would otherwise look like a worker's.
            self._bad(f"the double failed: {error!r}")
            raise
        finally:
            with self._news:
                self.connections.discard(one)
                if self.taker is one:
                    self.taker = None
                self._news.notify_all()
            one.close()

    def _reads(self, one: socket.socket) -> None:
        file = one.makefile("rb")
        greeted = False
        while line := file.readline(LONGEST + 1):
            if len(line) > LONGEST or not line.endswith(b"\n"):
                self._bad(
                    f"a line of over {LONGEST} bytes, or cut short: {line[:80]!r}"
                )
                return
            said = json.loads(line)
            compact = json.dumps(said, ensure_ascii=False, separators=(",", ":"))
            if line[:-1].decode() != compact and "e" not in compact:
                self._bad(f"not compact: {line[:200]!r}")
            if said.get("jsonrpc") != "2.0":
                self._bad(f"no jsonrpc: {line[:200]!r}")
            if not greeted:
                greeted = True
                if said != {
                    "jsonrpc": "2.0",
                    "method": "callback.hello",
                    "params": {"token": self.token},
                }:
                    self._bad(f"a connection began with {line[:200]!r}")
                    return
                continue
            if "id" not in said:
                self._notified(said)
                continue
            answer = self._answered(said, one)
            one.settimeout(0)
            with contextlib.suppress(BlockingIOError):
                if one.recv(1, socket.MSG_PEEK):
                    self._bad(f"a second call under way beside {said['method']}")
            one.settimeout(None)
            whole = {"jsonrpc": "2.0", "id": said["id"], **answer}
            text = json.dumps(whole, ensure_ascii=False, separators=(",", ":"))
            data = text.encode() + b"\n"
            assert len(data) <= LONGEST, (said["method"], len(data))
            one.sendall(data)

    def _notified(self, said: dict[str, Any]) -> None:
        if said.get("method") != "rpc.cancel":
            self._bad(f"notified of {said}")
            return
        schema = schema_of("x-notifications", "rpc.cancel", "params")
        self.wrong += _violations(said["params"], schema, "rpc.cancel")
        id_ = said["params"]["id"]
        with self._news:
            self.asks.append(Ask(None, "rpc.cancel", said["params"]))
            ask = self._open.get(id_)
            if ask is not None:
                ask.cancelled.set()
            elif id_ not in self._seen:
                self._early.add(id_)
            self._news.notify_all()

    def _answered(self, said: dict[str, Any], one: socket.socket) -> dict[str, Any]:
        method, id_ = said.get("method", ""), said["id"]
        extra = set(said) - {"jsonrpc", "id", "method", "params"}
        with self._news:
            if id_ in self._seen or extra:
                self._bad(f"id {id_!r} used again, or members {extra}: {method}")
            self._seen.add(id_)
            if method not in _methods("methods"):
                self._bad(f"no method {method!r}")
                return _error("MethodNotFound", method)
            early = id_ in self._early
        try:
            params = said["params"]
            if not method.startswith("blob."):
                schema = schema_of("methods", method, "params")
                if method == "worker.done":
                    schema = self._done_schema(params)
                self._restores(params, schema)
            schema = schema_of("methods", method, "params")
            if bad := _violations(params, schema, method):
                self.wrong += bad
                raise Refused("InvalidParams", bad[0])  # noqa: TRY301
            ask = Ask(id_, method, params)
            with self._news:
                if early:
                    ask.cancelled.set()
                self._open[id_] = ask
                if not method.startswith("blob.") and method != "worker.take":
                    self.asks.append(ask)
                self._news.notify_all()
            try:
                result = self._does(ask, one, early=early)
            finally:
                with self.lock:
                    del self._open[id_]
        except Refused as refused:
            error = _error(refused.kind, refused.message, **refused.data)
            bad = _violations(error["error"]["data"], ERROR_DATA, method)
            assert not bad, bad
            error["error"]["data"] = self._fits(
                error["error"]["data"], ERROR_DATA, 12_000
            )
            return error
        except Exception as failed:  # noqa: BLE001 -- a test's own mistake, which it is told of
            self._bad(f"{method} failed in the test: {failed!r}")
            return _error("InternalError", repr(failed))
        result = cast("Any", {} if result is None else result)
        schema = schema_of("methods", method, "result")
        # A key no contract knows is a test's own mistake, and ends the worker's call.
        bad = _violations(result, schema, f"the answer of {method}")
        if bad and method != "worker.take":
            self.wrong += bad
        if method.startswith("blob.") or method == "worker.take":
            return {"result": result}
        return {"result": self._fits(result, schema, 1000)}

    def _done_schema(self, params: dict[str, Any]) -> dict[str, Any]:
        waited = self._waited.get(params.get("id"))
        if waited is None:
            self._bad(f"worker.done of {params.get('id')!r}, which was never asked")
            return schema_of("methods", "worker.done", "params")
        result = schema_of("x-calls", waited.method, "result")
        data: Mapping[str, Any] = {
            "properties": {"data": ERROR_DATA},
        }
        return {"type": "object", "properties": {"result": result, "error": data}}

    def _does(self, ask: Ask, one: socket.socket, *, early: bool) -> Any:
        method, params = ask.method, ask.params
        match method:
            case "blob.create" | "blob.write" | "blob.read" | "blob.close":
                refuses = self.on.get(method)
                return self.on_blob(method, params) if refuses is None else refuses(ask)
            case "worker.take":
                return self._takes(params, one)
            case "worker.done":
                return self._done(params)
            case _:
                if early:
                    raise Refused("Cancelled", "given up before it came")
                held = self.on.get(method)
                return (held or self.model.answers)(ask)

    def _takes(self, params: dict[str, Any], one: socket.socket) -> dict[str, Any]:
        with self._news:
            if self._taking:
                self._bad("a second worker.take under way")
            if self.taker is not None and self.taker is not one:
                self._bad("worker.take went to another connection")
            self._taking += 1
            self.taker = one
            self._news.notify_all()
            try:
                self._news.wait_for(
                    lambda: self._items or self._ends(), params.get("wait", 25)
                )
                calls: list[dict[str, Any]] = []
                size = 200
                while self._items:
                    size += len(json.dumps(self._items[0], ensure_ascii=False).encode())
                    if calls and size > LONGEST:
                        break
                    calls.append(self._items.pop(0))
                return {"calls": calls, "stop": not calls and self._ends()}
            finally:
                self._taking -= 1

    def _ends(self) -> bool:
        return (
            self._stopping
            and not self._items
            and all(one.done for one in self._waited.values())
        )

    def _done(self, params: dict[str, Any]) -> None:
        with self._news:
            waited = self._waited.get(params["id"])
            if waited is None:
                return
            if waited.done:
                self._bad(f"{waited.method} was answered twice")
            if ("result" in params) == ("error" in params):
                self._bad(f"{waited.method} was answered {params}")
            elif "result" in params:
                schema = schema_of("x-calls", waited.method, "result")
                self.wrong += _violations(params["result"], schema, waited.method)
            else:
                error = params["error"]
                kind = error["data"]["kind"]
                if error["code"] != contract()["x-codes"][kind]:
                    self._bad(f"{kind} was said with code {error['code']}")
                if len(error["message"]) > 8192:
                    self._bad(f"a message of {len(error['message'])} characters")
            waited.settles(params)
            self._news.notify_all()

    # ------------------------------------------------------------------------------- blobs

    def on_blob(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            if method == "blob.create":
                id_ = f"b{next(self._ids)}"
                self.blobs[id_] = {
                    "size": params["size"],
                    "sha256": params["sha256"],
                    "data": bytearray(params["size"]),
                    "written": 0,
                    "by": "worker",
                }
                return {"id": id_}
            blob = self.blobs.get(params["blob"])
            if blob is None:
                self._bad(f"{method} of {params['blob']!r}, which is no blob")
                raise Refused("NotFound", "no such blob")
            if method == "blob.close":
                blob["closed"] = True
                return {}
            at = params["offset"]
            if method == "blob.read":
                if params["length"] > PIECE:
                    self._bad(f"blob.read of {params['length']} bytes")
                data = bytes(blob["data"][at : at + params["length"]])
                return {"data": base64.b64encode(data).decode()}
            data = base64.b64decode(params["data"])
            if len(data) > PIECE:
                self._bad(f"blob.write of {len(data)} bytes")
            blob["data"][at : at + len(data)] = data
            blob["written"] += len(data)
            return {}

    def _restores(self, value: Any, schema: Mapping[str, Any]) -> None:
        """Puts what the worker kept as blobs back in its place."""
        for holder, key, one, within in list(_walk(value, schema)):
            name = _blob(one)
            if name is None or not within:
                continue
            blob = self.blobs.get(name["id"])
            if blob is None:
                self._bad(f"a message names {name['id']!r}, which is no blob")
                continue
            data = bytes(blob["data"])
            whole = blob["written"] == len(data) == name["size"]
            digest = hashlib.sha256(data).hexdigest()
            if not whole or digest != name["sha256"] or digest != blob["sha256"]:
                self._bad(f"a blob for {key!r} is not what its name says")
            kind = _kind(within)
            holder[key] = (
                base64.b64encode(data).decode()
                if kind == "bytes"
                else data.decode()
                if kind == "text"
                else json.loads(data)
            )

    def _fits(self, value: Any, schema: Mapping[str, Any], over: int) -> Any:
        """The value with its longest strings and lists as blobs, until a line carries it."""
        value = copy.deepcopy(value)
        while len(json.dumps(value, ensure_ascii=False).encode()) > LONGEST - over:
            most = 0
            place: tuple[Any, Any, Any, str] | None = None
            for holder, key, said, within in _walk(value, schema):
                size = len(json.dumps(said, ensure_ascii=False).encode())
                if (
                    size > max(most, 400)
                    and _blob(said) is None
                    and _moves(said, within)
                ):
                    most, place = size, (holder, key, said, _kind(within))
            assert place is not None, "nothing in the answer can be moved into a blob"
            holder, key, one, kind = place
            data = (
                base64.b64decode(one)
                if kind == "bytes"
                else one.encode()
                if kind == "text"
                else json.dumps(one).encode()
            )
            holder[key] = {"$blob": self.keeps(data)}
        return value

    def keeps(self, data: bytes) -> dict[str, Any]:
        """Keeps bytes as a blob of the daemon's, and answers with what names it."""
        with self.lock:
            id_ = f"b{next(self._ids)}"
            digest = hashlib.sha256(data).hexdigest()
            self.blobs[id_] = {
                "size": len(data),
                "sha256": digest,
                "data": bytearray(data),
                "written": len(data),
                "by": "daemon",
            }
        return {"id": id_, "size": len(data), "sha256": digest}


def _error(kind: str, message: str = "", /, **data: Any) -> dict[str, Any]:
    code = contract()["x-codes"][kind]
    return {"error": {"code": code, "message": message, "data": {"kind": kind, **data}}}


# ------------------------------------------------------------------------------ the model


def handle(
    env: str = "e0", role: str = "", chain: str = "local:/work"
) -> dict[str, Any]:
    """An environment as the daemon hands it over."""
    return {
        "env": env,
        "role": role,
        "workdir": "/work",
        "machine": "m1",
        "chain": chain,
        "capabilities": [],
    }


class Model:
    """What a daemon answers a flow that asks for nothing out of the ordinary."""

    def __init__(self, daemon: Daemon) -> None:
        self._daemon = daemon
        self._ids = itertools.count(1)
        self.agents: dict[str, dict[str, Any]] = {}
        self.envs: dict[str, dict[str, Any]] = {"e0": handle()}
        self.calls: dict[str, dict[str, Any]] = {}
        self.sessions: dict[str, str] = {}
        self.pools: dict[str, list[str]] = {}
        self.files: dict[str, Any] = {}

    def _new(self, stem: str) -> str:
        return f"{stem}{next(self._ids)}"

    def answers(self, ask: Ask) -> Any:
        """The answer of one call."""
        found = getattr(self, ask.method.replace(".", "_"), None)
        if found is None:
            raise Refused("UnsupportedOperation", f"the model has no {ask.method}")
        with self._daemon.lock:
            return found(ask.params)

    def flow_fetch(self, said: dict[str, Any]) -> Any:
        found = self._daemon.found.get(said["id"])
        if found is None:
            raise Refused("FlowNotFound", f"{said['id']}: there is no repository of it")
        return {"at": found[0], "root": found[1], "commit": "c" * 40}

    def driver_get(self, said: dict[str, Any]) -> Any:
        if said["type"] == "env":
            return {
                "env_mixins": ["cpu", "memory", "gpu", "image"],
                "pool": "accelerated",
            }
        return {
            "agent_mixins": AGENT_MIXINS,
            "reflective": ["mcp", "cli"],
            "environment": True,
        }

    def _agent(self, role: dict[str, Any], given: Any, name: str) -> dict[str, Any]:
        if role["outworlder"] or isinstance(given, dict):
            made = isinstance(given, dict)
            id_ = None if made else (given or self._new("o"))
            return {"outworlder": id_, "role": name, "made": made}
        before = self.agents.get(given, {})
        agent = {
            "agent": self._new("a"),
            "role": name,
            "harness": before.get("harness", "claude"),
            "provider": before.get("provider", "acct"),
            "model": before.get("model", "opus"),
            "effort": before.get("effort", "high"),
            "capabilities": role["capabilities"],
            "permission": role["permission"],
            "skills": role["skills"],
        }
        self.agents[agent["agent"]] = agent
        return agent

    def _env(self, role: dict[str, Any], given: str | None) -> dict[str, Any]:
        before = self.envs.get(given or "", self.envs["e0"])
        env = {
            **before,
            "env": self._new("e"),
            "role": role["name"],
            "capabilities": role["capabilities"],
        }
        self.envs[env["env"]] = env
        return env

    def call_begin(self, said: dict[str, Any]) -> Any:
        spec, id_ = said["flow"], self._new("c")
        agents: dict[str, Any] = {}
        for role in spec["agents"]:
            name, given = role["name"], said["agents"].get(role["name"])
            if role["multiple"] and given is not None:
                agents[name] = [
                    self._agent(role, one, f"{name}[{at}]")
                    for at, one in enumerate(given)
                ]
            elif given is not None or role["outworlder"]:
                agents[name] = self._agent(role, given, name)
        envs = {
            role["name"]: self._env(role, said["envs"].get(role["name"]))
            for role in spec["envs"]
            if role["name"] in said["envs"] or role["local"]
        }
        pools = {
            role["name"]: {
                "pool": self._new("p"),
                "role": role["name"],
                "capabilities": role["env"]["capabilities"],
                "max": role.get("max", {}),
                "total": role.get("total", {}),
            }
            for role in spec["pools"]
            if role["name"] in said["pools"]
        }
        for role in spec["pools"]:
            if role["name"] in pools:
                capabilities = role["env"]["capabilities"]
                self.pools[pools[role["name"]]["pool"]] = capabilities
        state = None
        if spec["resumable"]:
            kept = self._daemon.kept.setdefault(said.get("digest"), {})
            if not self._daemon.resumes:
                kept.clear()
            state = dict(kept)
        self.calls[id_] = said
        given = said.get("flow_env") or said["default_env"]
        default = {**self.envs.get(given, self.envs["e0"]), "env": self._new("e")}
        default["capabilities"] = []
        self.envs[default["env"]] = default
        return {
            "call": id_,
            "resumed": self._daemon.resumes,
            "state": state,
            "agents": agents,
            "envs": envs,
            "pools": pools,
            "default_env": default,
        }

    def call_end(self, said: dict[str, Any]) -> Any:
        del said

    call_check = call_progress = artifact_add = agent_hook = agent_steer = call_end
    env_setenv = env_destroy = env_release = env_rewind = call_end
    outworlder_show = profile_write = call_end

    def call_status(self, said: dict[str, Any]) -> Any:
        del said
        return {"budget": {"output_tokens": 100}, "usage": usage(output_tokens=7)}

    def state_set(self, said: dict[str, Any]) -> None:
        digest = self.calls[said["call"]].get("digest")
        self._daemon.kept[digest][said["key"]] = said["value"]

    def state_delete(self, said: dict[str, Any]) -> None:
        digest = self.calls[said["call"]].get("digest")
        self._daemon.kept[digest].pop(said["key"], None)

    def agent_derive(self, said: dict[str, Any]) -> Any:
        agent = {**self.agents[said["agent"]], "agent": self._new("a")}
        for name in ("permission", "skills"):
            if said[name] is not None:
                agent[name] = said[name]
        self.agents[agent["agent"]] = agent
        return agent

    def session_open(self, said: dict[str, Any]) -> Any:
        id_ = self._new("s")
        self.sessions[id_] = said["agent"]
        return {"session": id_}

    def session_close(self, said: dict[str, Any]) -> None:
        self._daemon.closing.append(said["session"])

    def session_status(self, said: dict[str, Any]) -> Any:
        del said
        return {"usage": usage(output_tokens=3)}

    def session_keep(self, said: dict[str, Any]) -> Any:
        agent = self.agents[self.sessions[said["session"]]]
        return {
            "harness": agent["harness"],
            "id": "native",
            "at": "",
            "role": agent["role"],
        }

    def agent_run(self, said: dict[str, Any]) -> Any:
        return {"text": f"said {said['prompt']}"}

    def env_status(self, said: dict[str, Any]) -> Any:
        del said
        return {"available": True}

    def env_amount(self, said: dict[str, Any]) -> Any:
        return {"amount": MACHINE[said["of"]]}

    def env_exec(self, said: dict[str, Any]) -> Any:
        return {"returncode": 0, "stdout": json.dumps(said.get("argv")), "stderr": ""}

    def env_write(self, said: dict[str, Any]) -> None:
        self.files[said["path"]] = said["data"]

    def env_read(self, said: dict[str, Any]) -> Any:
        if said["path"] not in self.files:
            raise Refused("EnvFileNotFound", said["path"])
        return {"data": self.files[said["path"]]}

    def env_derive(self, said: dict[str, Any]) -> Any:
        base, how = self.envs[said["env"]], said["how"]
        env = {
            **base,
            "env": self._new("e"),
            "chain": f"{base['chain']}/{how['kind']}",
            "capabilities": how.get("capabilities", base["capabilities"]),
        }
        self.envs[env["env"]] = env
        return env

    def env_snapshot(self, said: dict[str, Any]) -> Any:
        return {"ref": f"refs/hmz/{said.get('name', 'x')}"}

    def env_snapshots(self, said: dict[str, Any]) -> Any:
        del said
        return {"refs": ["refs/hmz/x"]}

    def pool_acquire(self, said: dict[str, Any]) -> Any:
        env = {**handle(self._new("e"), "pool"), "machine": self._new("m")}
        env["capabilities"] = self.pools[said["pool"]]
        self.envs[env["env"]] = env
        return env

    def outworlder_open(self, said: dict[str, Any]) -> Any:
        del said
        return {"session": self._new("s")}

    def outworlder_status(self, said: dict[str, Any]) -> Any:
        del said
        return {"away": False}

    def outworlder_run(self, said: dict[str, Any]) -> Any:
        return {"text": f"heard {said['prompt']}"}


def usage(**said: Any) -> dict[str, Any]:
    """A `Usage`."""
    return {
        "duration": 1.5,
        "cost": 0.25,
        "output_tokens": 0,
        "cost_complete": True,
        "cost_accounted": True,
        "api_equivalent": 0.5,
        **said,
    }


# ----------------------------------------------------------------------------- the worker


class Worker:
    """A worker process of a scripted daemon's, started as the daemon starts one."""

    def __init__(self, daemon: Daemon, home: Path, *argv: str) -> None:
        home.mkdir(parents=True, exist_ok=True)
        self.daemon = daemon
        self._printed, self._raw = home / "printed", home / "raw"
        env = {
            "HMZ_FLOW_CALLBACK": daemon.callback,
            "HOME": str(home),
            "PATH": "/usr/bin:/bin",
            "LANG": "C.UTF-8",
            # As it was for the daemon, which starts this elsewhere.
            "PWD": "/",
        }
        with self._printed.open("wb") as printed, self._raw.open("wb") as raw:
            self.process = subprocess.Popen(
                [sys.executable, "-Pm", "hmz.flows.worker", *argv],
                cwd=home,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=printed,
                stderr=raw,
            )

    def __enter__(self) -> Self:
        return self

    def __exit__(self, kind: object, error: object, tb: object) -> None:
        if self.process.poll() is None:
            if kind is None:
                self.daemon.stop()
                assert self.ends() == 0, self.log
            else:
                self.process.kill()
                self.process.wait()

    def ends(self, seconds: float = 30) -> int:
        """Waits for it to exit, and answers with what it exits with."""
        try:
            return self.process.wait(seconds)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
            raise

    @property
    def printed(self) -> str:
        """What it printed, which is its standard output."""
        return self._printed.read_text("utf-8", errors="replace")

    @property
    def raw(self) -> str:
        """What was written straight to a descriptor, which is its standard error."""
        return self._raw.read_text("utf-8", errors="replace")

    @property
    def log(self) -> str:
        """All that it wrote."""
        return self.printed + self.raw


#: What a flow's file starts with, so that one need not say it again.
HEAD = """
import asyncio, json
from pathlib import PurePosixPath
from typing import Annotated, NotRequired
import pydantic
import hmz.flows as f
from hmz.flows import *
"""


def package(
    at: Path,
    source: str = "",
    *,
    files: Mapping[str, str] | None = None,
    **entries: str | None,
) -> Path:
    """Writes a flow's directory.

    Args:
      at: Where, whose last part is what the flow is called.
      source: What its `__init__.py` holds, after :data:`HEAD`.
      files: Whatever else it holds, by its path.
      entries: The function of each entry point; `main` alone where none is given.
    """
    at.mkdir(parents=True, exist_ok=True)
    lines = [
        'format = "1"',
        'type = "flow"',
        f'id = "{at.name}"',
        f'name = "{at.name}"',
    ]
    for key, function in (entries or {"main": "__init__:main"}).items():
        lines.append(f"[entries.{key}]")
        if function is not None:
            lines.append(f'function = "{function}"')
    (at / "hmz.toml").write_text("\n".join(lines) + "\n", "utf-8")
    (at / "__init__.py").write_text(HEAD + source, "utf-8")
    for name, text in (files or {}).items():
        (at / name).parent.mkdir(parents=True, exist_ok=True)
        (at / name).write_text(text, "utf-8")
    return at


def started(daemon: Daemon, at: Path, **said: Any) -> Waited:
    """Asks for a run of a flow, given whatever is said of it."""
    params: dict[str, Any] = {
        "at": str(at),
        "entry": "main",
        "call": "epic",
        "attempt": "try-1",
        "task": "the task",
        "params": {},
        "agents": {},
        "envs": {},
        "pools": {},
        "default_env": "e0",
        "profile": False,
    }
    return daemon.call("flow.run", **{**params, **said})


def value(at: Path, home: Path, **said: Any) -> Any:
    """What one run of a flow answers, of a daemon that does nothing out of the ordinary."""
    with Daemon() as daemon, Worker(daemon, home):
        return started(daemon, at, **said).result()["value"]


def seeded() -> tuple[int, random.Random]:
    """A generator for a property's cases, and its seed, for the failure to name."""
    seed = random.randrange(1 << 32)  # noqa: S311 -- cases of a test
    return seed, random.Random(seed)  # noqa: S311


def waited(ready: Callable[[], bool], seconds: float = 30) -> None:
    """Waits for something to be so."""
    until = time.monotonic() + seconds
    while not ready():
        assert time.monotonic() < until, "it never came to be so"
        time.sleep(0.01)


__all__: Sequence[str] = [
    "HEAD",
    "Ask",
    "Daemon",
    "Failed",
    "Refused",
    "Waited",
    "Worker",
    "contract",
    "handle",
    "package",
    "seeded",
    "started",
    "usage",
    "value",
    "waited",
]

assert os.name == "posix"
