"""`hmz.sdk` against what it speaks and touches: `protocol/daemon` and `protocol/sdk`."""

from __future__ import annotations

import base64
import contextlib
import importlib
import inspect
import json
import os
import pkgutil
import re
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast

import pytest
import yaml

from hmz.cli._internal.reach import daemon as daemon_bin
from hmz.sdk import families
from hmz.sdk.families import Family, envs
from tests.support.core.machine import PATIENCE, Machine

if TYPE_CHECKING:
    from collections.abc import Iterator

PROTOCOL = Path(__file__).resolve().parents[2] / "protocol"

#: What no program calls by itself: what a session is opened and a call of it canceled with,
#: which every client does; what a runner of the daemon's own opens its with; and what JSON-RPC
#: 2.0 keeps for the protocol itself (`rpc.`).
INTERNAL = {"session.hello", "session.cancel", "runners.hello", "rpc.discover"}


class _Asked(Exception):  # noqa: N818 -- what happened, and no error
    """A call was made, which nothing answers."""


class _Client:
    """A client that keeps each call made of it, and answers none."""

    def __init__(self) -> None:
        self.made: list[tuple[str, dict[str, Any], str | None]] = []

    def call(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        idem: str | None = None,
        seconds: float | None = None,
    ) -> Any:
        del seconds
        self.made.append((method, dict(params or {}), idem))
        raise _Asked

    def heard(self, listener: object) -> None:
        """Hears nothing."""

    def wait(self, seconds: float | None = None) -> bool:
        del seconds
        return False


def _value(one: inspect.Parameter) -> Any:
    """Something of the type a parameter is stated as."""
    if one.name in ("graph", "then"):
        return {"agent": "claude/m"}
    if one.name == "backup":
        return {}
    said = str(one.annotation)
    for kind, value in (
        ("Mapping", {"a": "b"}),
        ("Sequence[str]", ["a"]),
        ("bytes", b"x"),
        ("bool", True),
        ("float", 2.0),
        ("int", 3),
        ("str", "x"),
    ):
        if kind in said:
            return value
    return None


def _holders(client: Any) -> Iterator[Any]:
    """Everything the SDK makes a daemon's calls by, over one client."""

    def hosts(
        method: str, /, *, idem: Any = None, wait: Any = None, **said: Any
    ) -> Any:
        return client.call(method, {"sub": "s", **said}, idem=idem, seconds=wait)

    for module in pkgutil.iter_modules(families.__path__):
        there = importlib.import_module(f"{families.__name__}.{module.name}")
        for one in vars(there).values():
            if not isinstance(one, type) or one.__module__ != there.__name__:
                continue
            if issubclass(one, Family) and one.__name__ != "Turn":
                yield one(client)
    epics = importlib.import_module("hmz.sdk.families.epics")
    yield epics.Frontend(epics.Epics(client), "s")
    terms = vars(envs)["_Terms"](hosts)  # what the environments of a host share
    environment = envs.Environment(cast("Any", SimpleNamespace(id="e")), hosts, terms)
    yield environment.files
    yield environment.git
    yield environment.terminals
    # Enough printed that reading it is acknowledged.
    printed = base64.b64encode(bytes(envs.ACK_EVERY)).decode()
    terms.told({"type": "term", "term": "t", "data": printed})
    yield envs.Terminal(hosts, {"term": "t"}, terms)


def _calls() -> dict[str, list[tuple[str, dict[str, Any], str | None]]]:
    """Every call each method of the SDK makes first, given the least and given all it takes."""
    found: dict[str, list[tuple[str, dict[str, Any], str | None]]] = {}
    client = _Client()
    for holder in _holders(client):
        for name, method in inspect.getmembers(holder, inspect.ismethod):
            if name.startswith("_"):
                continue
            stated = list(inspect.signature(method).parameters.values())
            needed = [one for one in stated if one.default is one.empty]
            for given in (needed, stated):
                client.made.clear()
                args = [_value(one) for one in given if one.kind != one.KEYWORD_ONLY]
                kwargs = {
                    one.name: _value(one)
                    for one in given
                    if one.kind == one.KEYWORD_ONLY
                }

                def makes(
                    method: Any = method, args: Any = args, kwargs: Any = kwargs
                ) -> None:
                    # What a method refuses by itself, it asks nobody.
                    with contextlib.suppress(Exception):
                        said = method(*args, **kwargs)
                        if inspect.isgenerator(said):
                            next(said)

                # One that listens for what a daemon says of itself would wait here for ever.
                asking = threading.Thread(target=makes, daemon=True)
                asking.start()
                asking.join(1.0)
                by = f"{type(holder).__name__}.{name}"
                for asked, params, idem in client.made:
                    found.setdefault(asked, []).append((by, params, idem))
    return found


def test_every_method_of_the_daemon_has_one_of_the_sdk_that_makes_it_as_declared() -> (
    None
):
    """REQ-SDK-002."""
    declared = {
        one["name"]: one
        for one in json.loads((PROTOCOL / "daemon" / "openrpc.json").read_text())[
            "methods"
        ]
    }
    made = _calls()
    assert set(made) == set(declared) - INTERNAL

    for method, asked in made.items():
        params = {one["name"]: one for one in declared[method]["params"]}
        required = {name for name, one in params.items() if one.get("required")}
        for by, said, idem in asked:
            assert set(said) <= set(params), (method, by, said)
            if (method, by) != ("hosts.status", "Envs.attached"):
                assert required <= set(said), (method, by, said)
            # A key is what a write takes, and nothing else does.
            assert idem is None or "idem" in params, (method, by)


#: A program of the SDK's: this machine's daemon started and asked, the registry of others
#: written, one of them looked for that is not there, and a file given.
#: What it touches is told as it does, by the interpreter's own audit events.
PROGRAM = """
import json, os, sys

told, environ = [], type(os.environ)
def tells(event, args):
    if event == "open" and isinstance(args[0], str):
        kind = "write" if args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT) else "read"
        told.append((kind, os.path.abspath(args[0])))
    elif event in ("os.mkdir", "os.symlink", "os.remove", "os.rmdir", "os.rename", "os.chmod"):
        at = args[1] if event in ("os.symlink", "os.rename") else args[0]
        if isinstance(at, int):  # A file open already, which was told as it was opened.
            return
        kind = "delete" if event in ("os.remove", "os.rmdir") else "create"
        told.append((kind, os.path.abspath(os.fsdecode(at))))
    elif event == "subprocess.Popen":
        told.append(("exec", os.path.basename(os.fsdecode(args[0]))))
    elif event == "socket.connect":
        told.append(("connect", repr(args[1])))
    elif event == "socket.bind":
        told.append(("listen", repr(args[1])))

asked = environ.__getitem__
def reads(self, name):
    frame = sys._getframe(1)
    while frame.f_code.co_filename in ("<frozen _collections_abc>", "<frozen os>"):
        frame = frame.f_back
        by_name = True
    else:
        by_name = name in frame.f_code.co_consts or frame is not sys._getframe(1)
    # A copy of the whole environment, for what is started, names nothing.
    if by_name and "/hmz/sdk/" in frame.f_code.co_filename:
        told.append(("env", name))
    return asked(self, name)
environ.__getitem__ = reads
sys.addaudithook(tells)

from hmz.sdk import Hmz, Refused
from hmz.sdk.client import Client

here = sys.argv[1]
with Client.local() as client:
    client.settings.get()
    client.workspaces.add(here)
    client.runs.list()
    client.files.upload(here + "/given")
hmz = Hmz()
hmz.reports()
hmz.daemons.write("gone", {"routes": [f"unix:{here}/none.sock"]})
try:
    Client.named("gone")
except (OSError, RuntimeError, Refused):
    pass
hmz.daemons.remove("gone")
print(json.dumps(told))
"""


def _declared(entries: list[Any], env: dict[str, str], given: Path) -> re.Pattern[str]:
    """What matches exactly what a list of the manifest names, for one environment."""
    patterns: list[str] = []
    for entry in entries:
        # What the program passes is what is under the directory it is given.
        said = str(entry).replace("{route:path}", f"{given}/none.sock")
        said = said.replace("{arg:destination}", f"{given}/taken")
        said = said.replace("{arg:archive}", f"{given}/given").replace(
            "{uid}", str(os.getuid())
        )
        said = re.sub(r"\$\{(\w+)\}", lambda one: env.get(one[1], "/none"), said)
        said = re.escape(said.rstrip("/"))
        said = said.replace(r"\*\*", ".*").replace(r"\*", "[^/]*")
        patterns.append(re.sub(r"\\\{[^}]*\\\}", "[^/]*", said))
    return re.compile("|".join(patterns) or "(?!)")


@pytest.mark.skipif(daemon_bin.found() is None, reason="needs hmz-daemon built")
def test_a_program_touches_what_the_manifest_declares_and_nothing_else(
    tmp_path: Path,
) -> None:
    """INV-SDK-001."""
    machine = Machine(tmp_path / "home")
    given = tmp_path / "given-to-it"
    given.mkdir()
    (given / "given").write_text("something")
    try:
        ran = subprocess.run(
            [sys.executable, "-B", "-c", PROGRAM, str(given)],
            env=machine.env,
            cwd=given,
            capture_output=True,
            text=True,
            timeout=PATIENCE * 2,
            check=False,
        )
        assert ran.returncode == 0, ran.stderr
    finally:
        machine.ends()
    told = [
        (str(kind), str(what).strip("'"))
        for kind, what in json.loads(ran.stdout.splitlines()[-1])
    ]

    manifest = yaml.safe_load((PROTOCOL / "sdk" / "effects.yaml").read_text())
    files = manifest["filesystem"]
    # A file that is written is read and made as well, as one appended to is.
    written = files["write"] + files["create"]
    allowed = {
        "read": files["read"] + written,
        "write": written + files["read"],
        "create": written,
        "delete": files["delete"] + written,
        "env": manifest["env"]["read"],
        "exec": manifest["subprocess"]["exec"],
        "connect": [
            str(one).removeprefix("unix://")
            for one in manifest["subprocess"]["ipc"]
            if str(one).startswith("unix://")
        ],
        "listen": manifest["network"]["listen"],
    }
    # The interpreter's own, and what is imported. `sysconfig` on a Mac works out where the
    # interpreter keeps its programs by the version of macOS.
    python = (sys.prefix, sys.base_prefix, str(PROTOCOL.parent / "packages"))
    if sys.platform == "darwin":
        python += ("/System/Library/CoreServices/SystemVersion.plist",)
    temporary = machine.env["TMPDIR"] + "/"
    held = {
        kind: _declared(entries, machine.env, given)
        for kind, entries in allowed.items()
    }
    # The settings are written aside and renamed over, which is how that file is written.
    aside = re.compile(r"(.*/)\.(settings\.toml)\.[0-9a-f]+\.new")
    undeclared = {
        (kind, what)
        for kind, what in ((kind, aside.sub(r"\1\2", what)) for kind, what in told)
        if what != os.devnull
        and not (kind == "read" and what.startswith(python))
        and not (files["tmpdir"] and what.startswith(temporary))
        and not held[kind].fullmatch(what)
    }
    assert undeclared == set()
    # It did what it is held to.
    assert {kind for kind, _ in told} >= {
        "read",
        "write",
        "create",
        "env",
        "exec",
        "connect",
    }
