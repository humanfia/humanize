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
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from hmz.sdk._internal import where
from tests.integration.test_core_layering import SPLIT
from tests.support.core.copies import copies
from tests.support.doubles_core import install, write_flow
from tests.support.doubles_ssh import Host, faked, written

if TYPE_CHECKING:
    from collections.abc import Iterator

#: The distributions a client install provides.
CLIENTS = ("cli", "sdk")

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

#: `hmz` with only the client of hmz: each line's status, and what it said on standard error;
#: and what it asked of the service manager, which here is one that cannot be reached.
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


def manager(step, **_):
    ran.append(step)
    return subprocess.CompletedProcess(step, 1, "", "no service manager here\\n")


subprocess.run = manager
said = {}
for line in (
    [],
    ["tui", "--help"],
    ["web", "--help"],
    ["ctl", "--help"],
    ["ctl", "run", "--help"],
    ["service", "--help"],
    ["tui"],
    ["web", "--no-open"],
    ["--json", "tui"],
    ["web", "--no-open", "--json"],
    ["ctl", "run"],
    ["service", "install"],
    ["service", "uninstall"],
):
    out, err = io.StringIO(), io.StringIO()
    before = len(asked)
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = main(line)
    except SystemExit as ended:
        status = ended.code
    said[" ".join(line)] = [status, err.getvalue(), asked[before:]]
said["ran"] = ran
print(json.dumps(said))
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

#: A program with `hmz-sdk` and no other package of Humanize: what `Client.named` reaches of
#: `argv[2]`, which other package it asked for, by module or by distribution, and what it said.
_ALONE = (
    REFUSING
    + """
import importlib.metadata

found = importlib.metadata.Distribution.from_name.__func__


def alone(cls, name):
    if name.startswith("hmz") and name != "hmz-sdk":
        asked.append(name)
        raise importlib.metadata.PackageNotFoundError(name)
    return found(cls, name)


importlib.metadata.Distribution.from_name = classmethod(alone)

from hmz.sdk import Client

with Client.named(sys.argv[2]) as client:
    print(json.dumps({
        "hosts": client.call("hosts.list"),
        "version": client.version,
        "standing": client.standing,
        "asked": asked,
    }))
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


def test_hmz_with_only_the_client_says_what_each_missing_part_is() -> None:
    if sys.platform == "darwin":
        service = Path.home() / "Library/LaunchAgents/ai.humanfia.hmz.daemon.plist"
        asked_the_manager: list[list[str]] = []
    else:
        service = Path.home() / ".config/systemd/user/hmz-daemon.service"
        asked_the_manager = [["systemctl", "--user", "show-environment"]]
    # Whichever copy the command line looks for the daemon with.
    finding = [
        f"hmz.{client}._internal.reach.daemon"
        for client in copies("reach/daemon", *CLIENTS)
    ]
    said = _said(COMMAND_LINE, json.dumps(ABSENT), json.dumps(finding))

    # Bare `hmz` and each command's `--help` ask for nothing missing.
    for line in (
        "",
        "tui --help",
        "ctl --help",
        "ctl run --help",
        "service --help",
    ):
        assert said[line] == [0, "", []]
    # That of `hmz web` is `hmz-web`'s own, which is looked for to say it.
    assert said["web --help"] == [0, "", ["hmz.web"]]
    # Each optional Python extra asks for its own part alone, exits 4, and says what to install.
    for line, prefix, pkg, extra, asked in (
        ("tui", "hmz tui", "hmz-tui", "tui", "hmz.tui"),
        ("web --no-open", "hmz web", "hmz-web", "web", "hmz.web"),
    ):
        assert said[line] == [
            4,
            f"{prefix}: {pkg} is not installed; install with: uv tool install 'hmz[{extra}]'\n",
            [asked],
        ]
    # With `--json` that is a document on standard output.
    assert said["--json tui"] == [4, "", ["hmz.tui"]]
    assert said["web --no-open --json"] == [4, "", ["hmz.web"]]
    # Standalone Rust `hmz-daemon` commands exit 4 with a binary-missing message when absent.
    for line in ("ctl run", "service install"):
        code, stderr, asked_mods = said[line]
        assert code == 4
        assert "hmz-daemon" in stderr
        assert asked_mods == []
    # No service was written that the daemon is not here to run; removing one asks nothing of
    # the daemon of hmz, only the service manager where the unit is.
    assert not service.exists()
    assert said["service uninstall"] == [
        1,
        f"hmz service: no service is installed at {service}\n",
        [],
    ]
    assert said["ran"] == asked_the_manager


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
        [sys.executable, "-c", _ALONE, json.dumps(absent), "box"],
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
    assert "hmz connector stdio" in host.told()[-1][-1]
