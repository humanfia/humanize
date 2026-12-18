"""What a program with only the client of hmz gets: the SDK, and nothing of the daemon's.

`SPLIT` (`test_core_layering.py`) says which distribution ships each layer. Here a fresh
interpreter finds only `core` and `client`: a finder put first on `sys.meta_path` before `hmz`
is imported refuses every module of the other distributions, as an installation without them
finds none, and writes down each it was asked for. Another fresh interpreter has every
distribution, and is where the SDK's fakes are the daemon's own objects.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest

from hmz.model.machines import SPELLING
from tests.integration.doubles_core import install, write_flow
from tests.integration.test_core_layering import CORE, SPLIT

#: The distribution a program of the SDK installs, besides `CORE`.
CLIENT = "client"

#: Every layer of the distributions a program with only the client of hmz has none of.
ABSENT = sorted(
    root
    for distribution, roots in SPLIT.items()
    if distribution not in (CORE, CLIENT)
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
#: what asks for the daemon of hmz, and an epic of specs this machine's daemon runs for it.
CLIENT_ONLY = (
    REFUSING
    + """
import types
from pathlib import Path

import hmz.sdk
from hmz.sdk import *  # noqa: F403

said = {"names": [name for name in hmz.sdk.__all__ if getattr(hmz.sdk, name) is not None]}
from hmz.sdk import fakes

said["same"] = fakes is hmz.sdk.fakes
try:
    import hmz.sdk.fakes  # noqa: F401
    said["submodule"] = True
except ModuleNotFoundError:
    said["submodule"] = False
said["asked"] = list(asked)
said["fakes"] = {}
for name in fakes.__all__:
    try:
        getattr(fakes, name)
        said["fakes"][name] = ""
    except RuntimeError as why:
        said["fakes"][name] = str(why)
program = hmz.sdk.Hmz(sys.argv[2])
try:
    program.run("@local/plain:plain", "x", agents={"a": object()}, budget={"cost": 1})
    said["driver"] = ""
except RuntimeError as why:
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
said["module"] = program.runner(module, budget={"cost": 1}).started["flow"]
said["ran"] = program.run("@local/plain:plain", "go", budget={"cost": 1}).run()
print(json.dumps(said))
"""
)

#: `hmz` with only the client of hmz: each line's status, and what it said on standard error;
#: and what it asked of the service manager, which here is one that cannot be reached.
COMMAND_LINE = (
    REFUSING
    + """
import contextlib
import io
import subprocess

from hmz.cli import main

ran = []


def manager(step, **_):
    ran.append(step)
    return subprocess.CompletedProcess(step, 1, "", "no service manager here\\n")


subprocess.run = manager
said = {}
for line in (
    ["web", "--help"],
    ["daemon", "--help"],
    ["daemon", "serve", "--help"],
    [],
    ["web", "--no-open"],
    ["daemon", "serve"],
    ["daemon", "install"],
    ["daemon", "uninstall"],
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

#: A program with every distribution: the kit's names are the daemon's own objects, but where
#: a module the kit needs is missing, which is said as it is.
EVERYTHING = """
import inspect
import json
import sys

from hmz.sdk import fakes

sys.modules["hmz.runtime.flowing.fakes"] = None
try:
    fakes.FakeAgentDriver
    broken = ""
except ModuleNotFoundError as why:
    broken = why.name
del sys.modules["hmz.runtime.flowing.fakes"]

import hmz.runtime.flowing.fakes as kit

print(json.dumps({
    "broken": broken,
    "same": {name: getattr(fakes, name) is getattr(kit, name) for name in fakes.__all__
             if name != "run_fake"},
    "coroutine": inspect.iscoroutinefunction(fakes.run_fake),
}))
"""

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


@pytest.mark.usefixtures("daemon")
def test_a_program_with_only_the_client_has_the_sdk_and_is_told_what_needs_the_daemon(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = install(tmp_path, monkeypatch)
    where = write_flow(project / ".hmz" / "flows", "plain", PLAIN)

    said = _said(CLIENT_ONLY, json.dumps(ABSENT), str(project))

    assert said["names"] == [
        "Accounts",
        "Ask",
        "EnvDrivers",
        "Epics",
        "Flows",
        "Flowverses",
        "HarnessDrivers",
        "Hmz",
        "NousBook",
        "Refused",
        "Run",
        "Runtimes",
        "fakes",
    ]
    assert said["same"]
    assert not said["submodule"]
    # Nothing of the daemon's was even asked for until a feature needed it.
    assert said["asked"] == []
    assert sorted(said["fakes"]) == [
        "Answer",
        "Command",
        "FakeAgentDriver",
        "FakeEnvDriver",
        "FakeOutworlder",
        "FakeSession",
        "Handler",
        "Reply",
        "run_fake",
    ]
    for why in [*said["fakes"].values(), said["driver"]]:
        assert "install the daemon of hmz" in why
    assert said["object"] == "42 is not a flow"
    assert said["asked_for_an_object"] == []
    assert said["module"] == str(Path(where).resolve())
    assert said["ran"] == "plain:go"


def test_hmz_with_only_the_client_says_what_each_missing_part_is() -> None:
    if sys.platform == "darwin":
        service = Path.home() / "Library/LaunchAgents/ai.humanfia.hmz.daemon.plist"
        asked_the_manager: list[list[str]] = []
    else:
        service = Path.home() / ".config/systemd/user/hmz-daemon.service"
        asked_the_manager = [["systemctl", "--user", "show-environment"]]
    said = _said(COMMAND_LINE, json.dumps(ABSENT))

    # Each line's own help asks for nothing missing.
    for line in ("web --help", "daemon --help", "daemon serve --help"):
        assert said[line] == [0, "", []]
    # Each line asks for its own part alone, and says what to install.
    for line, what, which, asked in (
        ("", "hmz.tui", "the terminal interface", "hmz.tui"),
        ("web --no-open", "hmz.web", "the web interface", "hmz.web"),
        ("daemon serve", "hmz.daemon.serving", "the daemon", "hmz.daemon"),
        ("daemon install", "hmz.daemon.serving", "the daemon", "hmz.daemon"),
    ):
        assert said[line] == [
            1,
            f"hmz: {what} is not installed: install {which} of hmz, which ships it\n",
            [asked],
        ]
    # No service was written that the daemon is not here to run; removing one asks nothing of
    # the daemon of hmz, only the service manager where the unit is.
    assert not service.exists()
    assert said["daemon uninstall"] == [
        1,
        f"hmz: no service is installed at {service}\n",
        [],
    ]
    assert said["ran"] == asked_the_manager


def test_hmz_migrate_with_only_the_client_moves_an_earlier_release_s_storage(
    tmp_path: Path,
) -> None:
    home = tmp_path / "home"
    old = home / ".hmz"
    old.mkdir(parents=True)
    (old / "settings.yaml").write_text("a: 1\n")
    runs = old / "epics/project"
    # A chat an earlier Humanize wrote before an epic had a kind, and a flow called chat.
    for name, began in (
        ("20260101T000000.000Z-123abc", {"flow": "chat"}),
        ("20260101T000001.000Z-456def", {"kind": "flow", "flow": "chat"}),
    ):
        (runs / name).mkdir(parents=True)
        (runs / name / "epic.jsonl").write_text(
            json.dumps({"event": "began", "task": "t", **began}) + "\n"
        )
    # A home of its own, which nothing has written to yet, and nobody's CI.
    env = {
        name: value
        for name, value in os.environ.items()
        if name not in {"CI", "HUMANIZE_HOME"} and not name.startswith("XDG_")
    }
    env["HOME"] = str(home)

    said = _said(MIGRATE, json.dumps(ABSENT), env=env)

    assert said["status"] == 0, said["told"]
    assert "Migrate now?" in said["told"]
    # Nothing of the daemon's was even asked for.
    assert said["asked"] == []
    assert tomllib.loads((home / ".config/hmz/settings.toml").read_text()) == {
        "a": 1,
        "spelling": SPELLING,
    }
    stored = home / ".local/share/hmz"
    # The chat is a chat's record now, as it was written.
    chat = stored / "chats/project/20260101T000000.000Z-123abc/chat.jsonl"
    assert (
        chat.read_text()
        == (runs / "20260101T000000.000Z-123abc/epic.jsonl").read_text()
    )
    # The flow called chat is a run, copied as history: as it began, and then marked so.
    run = stored / "epics/project/20260101T000001.000Z-456def/epic.jsonl"
    events = [json.loads(line) for line in run.read_text().splitlines() if line]
    assert events[0] == {"event": "began", "task": "t", "kind": "flow", "flow": "chat"}
    assert events[-1] == {"event": "migrated"}
    # Copied, and left in place until a cleanup is agreed to.
    assert (old / "settings.yaml").is_file()


def test_a_program_with_every_distribution_has_the_daemons_own_fakes() -> None:
    said = _said(EVERYTHING)

    # A module the kit needs that is missing is said as itself, not as the daemon of hmz.
    assert said["broken"] == "hmz.runtime.flowing.fakes"
    assert said["same"] == dict.fromkeys(
        [
            "Answer",
            "Command",
            "FakeAgentDriver",
            "FakeEnvDriver",
            "FakeOutworlder",
            "FakeSession",
            "Handler",
            "Reply",
        ],
        True,
    )
    assert said["coroutine"]
