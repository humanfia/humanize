"""What a program with only the client of hmz gets: the SDK, and nothing of the daemon's.

`SPLIT` (`test_core_layering.py`) says which distribution ships each layer. Here a fresh
interpreter finds only `core` and `client`: a finder put first on `sys.meta_path` before `hmz`
is imported refuses every module of the other distributions, as an installation without them
finds none, and writes down each it was asked for. Another fresh interpreter has every
distribution, and is where the SDK's fakes are the daemon's own objects.
"""

from __future__ import annotations

import contextlib
import json
import os
import signal
import subprocess
import sys
from importlib.metadata import version
from typing import TYPE_CHECKING, Any

import pytest

from hmz.sdk import Client
from hmz.sdk._internal import where
from hmz.sdk._internal.reach import daemon as daemon_bin
from tests.integration.test_core_layering import SPLIT
from tests.support.core.copies import copies
from tests.support.doubles_core import install, write_flow
from tests.support.doubles_daemon import hosting, project
from tests.support.doubles_ssh import Host, faked, written

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

#: The distributions a client install provides.
CLIENTS = ("hmz", "sdk")

#: Every layer of the distributions a program with only the client of hmz has none of.
ABSENT = sorted(
    root
    for distribution, roots in SPLIT.items()
    if distribution not in CLIENTS
    for root in roots
)

#: What runs first in such a program: the finder that refuses `argv[1]`'s layers, and says
#: what it refused.
REFUSING = """
import importlib.abc
import json
import sys

absent = tuple(json.loads(sys.argv[1]))
asked = []


class Absent(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path=None, target=None):
        if any(name == one or name.startswith(one + ".") for one in absent):
            asked.append(name)
            raise ModuleNotFoundError(f"No module named {name!r}", name=name)
        return None


sys.meta_path.insert(0, Absent())
"""

#: A program with only the client of hmz, in the workspace `argv[2]`: what the SDK offers it,
#: that it has no `fakes` and asks nothing of the daemon/runtime packages, and an epic of specs
#: this machine's daemon runs for it.
CLIENT_ONLY = (
    REFUSING
    + """
import types
from pathlib import Path

import hmz.sdk
from hmz.sdk import *  # noqa: F403

said = {"names": [name for name in hmz.sdk.__all__ if getattr(hmz.sdk, name) is not None]}
try:
    getattr(hmz.sdk, "fakes")
    said["has_fakes"] = True
except AttributeError:
    said["has_fakes"] = False
try:
    import hmz.sdk.fakes  # noqa: F401
    said["submodule"] = True
except ModuleNotFoundError:
    said["submodule"] = False
said["asked"] = list(asked)
program = hmz.sdk.Hmz(sys.argv[2])
try:
    program.run("@local/plain:plain", "x", agents={"a": object()}, budget={"cost": 1})
    said["driver"] = ""
except TypeError as why:
    said["driver"] = str(why)
before = len(asked)
try:
    program.run(42, "x", budget={"cost": 1})
    said["object"] = ""
except hmz.sdk.Refused as why:
    said["object"] = str(why)
said["asked_for_an_object"] = asked[before:]
module = types.ModuleType("synthetic")
module.__file__ = str(Path(sys.argv[2], ".hmz", "flows", "plain", "__init__.py"))
said["asked_after"] = list(asked)
print(json.dumps(said))
"""
)

#: `hmz` with only the client of hmz, and no program of it: each line's status, and what it said
#: on standard error; and that nothing was asked for or started.
COMMAND_LINE = (
    REFUSING
    + """
import contextlib
import importlib
import io
import subprocess

from hmz.cli import main

for finding in json.loads(sys.argv[2]):
    importlib.import_module(finding).found = lambda: None

ran = []


def starts(step, **_):
    ran.append(step)
    raise OSError("nothing is started here")


subprocess.run = subprocess.Popen = starts
said = {}
for line in json.loads(sys.argv[3]):
    out, err = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = main(line)
    except SystemExit as ended:
        status = ended.code
    said[" ".join(line)] = [status, err.getvalue()]
print(json.dumps({"said": said, "ran": ran, "asked": asked}))
"""
)

#: `hmz migrate` with only the client of hmz, at a terminal whose answers are to copy and not
#: to clean up: its status, what it said, and what it asked of the other distributions. A
#: failure is left to reach standard error, which says why.
MIGRATE = (
    REFUSING
    + """
import io


class Terminal(io.StringIO):
    def isatty(self):
        return True


import contextlib

from hmz.cli import main

sys.stdin, told = Terminal("yes\\nno\\n"), Terminal()
with contextlib.redirect_stderr(told):
    status = main(["migrate"])
print(json.dumps({"status": status, "told": told.getvalue(), "asked": asked}))
"""
)

#: No distribution of Humanize but those of `argv[2]` is found by name either.
ALONE = (
    REFUSING
    + """
import importlib.metadata

found = importlib.metadata.Distribution.from_name.__func__
there = json.loads(sys.argv[2])


def alone(cls, name):
    if name.startswith("hmz") and name not in there:
        asked.append(name)
        raise importlib.metadata.PackageNotFoundError(name)
    return found(cls, name)


importlib.metadata.Distribution.from_name = classmethod(alone)
"""
)

#: What `Client.named` reaches of `argv[3]`, which other package it asked for, by module or by
#: distribution, and what it said.
_REACHES = (
    ALONE
    + """
from hmz.sdk import Client

with Client.named(sys.argv[3]) as client:
    print(json.dumps({
        "hosts": client.call("hosts.list"),
        "version": client.version,
        "standing": client.standing,
        "asked": asked,
    }))
"""
)

#: `hmz` on the line of `argv[3]`: what it wrote, what it ended with and what it asked for.
_RUNS = (
    ALONE
    + """
import contextlib
import io

from hmz.cli import main

out = io.StringIO()
with contextlib.redirect_stdout(out):
    status = main(json.loads(sys.argv[3]))
print(json.dumps({"status": status, "out": out.getvalue(), "asked": asked}))
"""
)

#: A flow no agent or environment is needed for, which answers with its task.
PLAIN = """
from hmz.flows import AgentCollection, EnvCollection, FlowParams, flow


@flow(agents=AgentCollection, envs=EnvCollection, params=FlowParams)
async def plain(task, *, agents, envs, params, ctx):
    return "plain:" + task
"""


def _said(script: str, *argv: str, env: dict[str, str] | None = None) -> dict[str, Any]:
    """What a fresh interpreter running `script` printed, as JSON."""
    ran = subprocess.run(
        [sys.executable, "-c", script, *argv],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        env=env,
    )
    assert ran.returncode == 0, ran.stderr
    return json.loads(ran.stdout)


def test_a_program_with_only_the_client_has_the_sdk_and_is_told_what_needs_the_daemon(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = install(tmp_path, monkeypatch)
    write_flow(project / ".hmz" / "flows", "plain", PLAIN)

    said = _said(CLIENT_ONLY, json.dumps(ABSENT), str(project))

    assert said["names"] == [
        "Accounts",
        "Ask",
        "Channel",
        "Client",
        "EnvDrivers",
        "Epics",
        "Flows",
        "Flowverses",
        "HarnessDrivers",
        "Hmz",
        "Machines",
        "NousBook",
        "Programs",
        "ProvisionError",
        "Refused",
        "Remotes",
        "Route",
        "Run",
        "Runtimes",
        "Unfetched",
        "Unreachable",
        "Unsupported",
        "Untrusted",
    ]
    assert not said["has_fakes"]
    assert not said["submodule"]
    # Nothing of the daemon or runtime is ever asked for by the SDK.
    assert said["asked"] == []
    assert said["asked_after"] == []
    assert "must be a spec string" in said["driver"]
    assert said["object"] == "42 is not a flow"
    assert said["asked_for_an_object"] == []


def test_hmz_with_only_the_client_says_what_to_run_for_what_is_not_there() -> None:
    """REQ-CLI-021, REQ-CLI-023 and REQ-TUI-001, where no program of hmz's is."""
    # Whichever copy the command line looks for the programs with.
    finding = [
        f"hmz.{client}._internal.reach.{program}"
        for program in ("daemon", "connector")
        for client in copies(f"reach/{program}", "cli", "sdk", "tui")
    ]
    helped = ("", "tui --help", "run --help", "remote runners --help", "help web")
    moved = {
        "web --no-open": "hmz-web --no-open",
        "ctl run": "hmz-daemon run",
        "service install": "hmz-daemon service install",
        "connector p2p": "hmz-connector p2p",
    }
    forwards = {"serve": "hmz-daemon", "connector stdio": "hmz-connector"}
    lines = [line.split() for line in (*helped, *moved, *forwards, "tui")]
    told = _said(
        COMMAND_LINE, json.dumps(ABSENT), json.dumps(finding), json.dumps(lines)
    )
    said = told["said"]

    for line in helped[:-1]:
        assert said[line] == [0, ""]
    # What moved is no command to be helped with.
    assert said["help web"][0] == 2
    for line, now in moved.items():
        status, wrote = said[line]
        assert status == 2, (line, wrote)
        assert f"run in its place: {now}\n" in wrote
    # A checkout, as here, has none to fetch.
    for line, program in forwards.items():
        status, wrote = said[line]
        assert status == 4, (line, wrote)
        assert f"{program} is not installed" in wrote
    # The terminal interface is a part of `hmz`, whose controller is not here to be started.
    status, wrote = said["tui"]
    assert status == 3
    assert "cannot be reached" in wrote
    assert told["ran"] == []
    assert told["asked"] == []


@pytest.mark.skipif(daemon_bin.found() is None, reason="needs hmz-daemon built")
def test_hmz_and_the_sdk_are_all_that_a_running_daemon_is_asked_with(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-CLI-020 (Installed with the SDK alone)."""
    project(tmp_path, monkeypatch)
    absent = sorted(
        root
        for part, roots in SPLIT.items()
        if part not in ("hmz", "sdk")
        for root in roots
    )
    with hosting(), Client.local():
        said = _said(
            _RUNS,
            json.dumps(absent),
            json.dumps(["hmz", "hmz-sdk"]),
            json.dumps(["run", "list", "--json"]),
        )
    assert said["status"] == 0
    assert json.loads(said["out"])["total"] == 0
    assert said["asked"] == []


@pytest.fixture
def host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Host]:
    """Another machine, `box`, over `ssh`: this one, under a home of its own."""
    found = faked(tmp_path, monkeypatch)
    written({"name": "box", "routes": ["ssh://me@box.example"]})
    yield found
    # Its daemon, which outlives its client.
    pid = where.held(found.tmp / f"hmz-{os.getuid()}").get("pid")
    if isinstance(pid, int):
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGTERM)


def test_the_sdk_alone_reaches_a_daemon_over_ssh(host: Host) -> None:
    """REQ-SDK-003: with no other package of Humanize, `Client.named` answers calls."""
    absent = sorted(
        root for part, roots in SPLIT.items() if part != "sdk" for root in roots
    )
    ran = subprocess.run(
        [
            *(sys.executable, "-c", _REACHES),
            *(json.dumps(absent), json.dumps(["hmz-sdk"]), "box"),
        ],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert ran.returncode == 0, ran.stderr
    said = json.loads(ran.stdout)
    assert said == {
        "hosts": said["hosts"],
        "version": version("hmz-sdk"),
        "standing": "",
        "asked": [],
    }
    assert host.ran()[-1] == ["connect", version("hmz-sdk")]
