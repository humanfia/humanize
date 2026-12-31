"""`hmz` as `protocol/cli` and `protocol/tui` state it, by what it writes and how it ends."""

from __future__ import annotations

import contextlib
import io
import itertools
import json
import os
import pty
import random
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple

import pytest
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from hmz.cli import main
from hmz.sdk._internal.reach import connector as connector_bin
from hmz.sdk._internal.reach import daemon as daemon_bin
from hmz.sdk._internal.rpc import PROTOCOL
from hmz.sdk.client import Client
from tests.support.core.copies import finds_no_daemon
from tests.support.core.machine import PATIENCE, Machine, answering, until

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Sequence

CLI = Path(__file__).resolve().parents[2] / "protocol" / "cli"

_SCHEMAS = {
    path.name: json.loads(path.read_text())
    for path in sorted((CLI / "schemas").glob("*.schema.json"))
}

_NONE: Registry[Any] = Registry()
_REGISTRY = _NONE.with_resources(
    (name, Resource.from_contents(schema))
    for schema in _SCHEMAS.values()
    for name in ([schema["$id"]] if "$id" in schema else [])
)

#: The commands that read a line of their own, which `hmz help --json` lists no arguments of.
#: Several of them change this machine, so that none is ever given a line it takes but these.
OWN: dict[str, list[list[str]]] = {
    "version": [[], ["--json"]],
    "doctor": [[], ["--json"]],
    "update": [],
    "migrate": [[]],
    "tui": [["-t", "gone"]],
}

#: What was a command of `hmz`, and is now another line's: none of them starts anything.
MOVED = [
    *(["web"], ["web", "--port", "8080"], ["ctl"], ["ctl", "run"], ["ctl", "status"]),
    *(["ctl", "stop"], ["ctl", "runners", "-t", "gone"], ["service"]),
    *(["service", "install"], ["service", "status"], ["service", "uninstall"]),
    *(["connector"], ["connector", "list"], ["connector", "tcp", "127.0.0.1:1"]),
    ["connector", "p2p"],
]


class Said(NamedTuple):
    """How one command line ended, and what it wrote."""

    status: int
    out: str
    err: str


type Runs = Callable[..., Said]


def conforms(document: Any, name: str) -> None:
    schema = _SCHEMAS[f"{name}.schema.json"]
    held: Any = Draft202012Validator(schema, registry=_REGISTRY)
    held.validate(document)


@pytest.fixture
def runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> Runs:
    """Runs one line, on a machine without a controller that knows one gone, `gone`."""
    finds_no_daemon(monkeypatch)
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO()))
    monkeypatch.chdir(tmp_path)
    for name in ("FORCE_COLOR", "NO_COLOR"):
        monkeypatch.delenv(name, raising=False)

    def ran(*argv: str) -> Said:
        capsys.readouterr()
        try:
            status = main(list(argv))
        except SystemExit as ended:
            status = ended.code if isinstance(ended.code, int) else 1
        said = capsys.readouterr()
        return Said(status or 0, said.out, said.err)

    for name in ("gone", "lost"):
        assert ran("remote", "add", name, f"unix:{tmp_path}/{name}.sock").status == 0
    return ran


@pytest.fixture(scope="module")
def commands() -> dict[tuple[str, ...], list[dict[str, Any]]]:
    """Every command there is, by its words, with the arguments it says it takes."""
    said = subprocess.run(
        [sys.executable, "-m", "hmz", "help", "--json"],
        capture_output=True,
        check=True,
    )
    found: dict[tuple[str, ...], list[dict[str, Any]]] = {}

    def finds(command: dict[str, Any]) -> None:
        found[tuple(command["command"].split()[1:])] = command.get("arguments", [])
        for one in command.get("commands", []):
            finds(one)

    for one in json.loads(said.stdout)["commands"]:
        finds(one)
    return found


def _leaves(
    commands: dict[tuple[str, ...], list[dict[str, Any]]],
) -> list[tuple[str, ...]]:
    """The commands that are no group of others."""
    return [
        words
        for words in commands
        if not any(other[: len(words)] == words for other in commands if other != words)
    ]


def test_help_goes_to_standard_output_and_ends_with_0(
    runs: Runs, commands: dict[tuple[str, ...], list[dict[str, Any]]]
) -> None:
    """REQ-CLI-001."""
    pages = {path.name.split(".")[0] for path in CLI.glob("hmz-*.1.scd")}
    assert {f"hmz-{words[0]}" for words in commands} == pages
    for words, flag in itertools.product([(), *commands], ("-h", "--help")):
        said = runs(*words, flag)
        assert (said.status, said.err) == (0, ""), (words, flag, said)
        assert said.out.casefold().startswith("usage: hmz"), (words, flag, said)


def test_a_line_that_cannot_be_read_ends_with_2_and_says_why(
    runs: Runs, commands: dict[tuple[str, ...], list[dict[str, Any]]]
) -> None:
    """REQ-CLI-002."""
    wrong: list[tuple[str, ...]] = [("--unknown-flag",), ("nosuch",)]
    for words in commands:
        wrong.append((*words, "--unknown-flag"))
        if words not in _leaves(commands):
            wrong.append((*words, "nosuch"))
    for words, arguments in commands.items():
        wrong.extend(
            (*words, one["flags"][-1], "nosuch")
            for one in arguments
            if one["choices"] and not one["positional"]
        )
    wrong += [("chat", "list", "--limit", "many"), ("run", "list", "--offset=x")]
    for line in wrong:
        said = runs(*line)
        assert (said.status, said.out) == (2, ""), (line, said)
        assert said.err.strip(), line


def test_what_json_asks_for_is_one_document_as_its_schema_states(
    runs: Runs, commands: dict[tuple[str, ...], list[dict[str, Any]]]
) -> None:
    """REQ-CLI-003 and INV-CLI-001, wherever a command fails and for what needs no controller."""
    conforms(json.loads(runs("help", "--json").out), "help")
    conforms(json.loads(runs("help", "completions", "bash", "--json").out), "help")

    refused: set[int] = set()
    for words in _leaves(commands):
        flags = {one["flags"][-1] for one in commands[words]}
        if words[0] in OWN or not {"--json", "--target"} <= flags:
            continue
        # A value it takes for whatever has to have one, and nobody there to be asked it.
        given = [
            (one, (one["choices"] or ["1"])[0])
            for one in commands[words]
            if one["required"]
        ]
        needed = [
            value if one["positional"] else f"{one['flags'][-1]}={value}"
            for one, value in given
        ]
        yes = ["--yes"] if "--yes" in flags else []
        said = runs(*words, *needed, *yes, "-t", "gone", "--json")
        if said.status == 0:
            # Of this machine alone, whichever controller is named.
            json.loads(said.out)
            continue
        # hmz-runtime(1) has a line of its own there, which names what it stands for.
        renamed = said.err.count("\n") == 1 and "hmz machine" in said.err
        assert renamed if words[0] == "runtime" else not said.err, (words, said)
        document = json.loads(said.out)
        conforms(document, "error")
        refused.add(document["error"]["code"])
        assert (document["error"]["code"] == 503) == (said.status == 3), (words, said)
        assert said.status != 2 or document["error"]["code"] == 400, (words, said)
    assert 503 in refused

    # Those a frontend or this machine answers by itself, one of them with a refusal.
    for line in ("version", "doctor"):
        said = runs(line, "--json")
        assert isinstance(json.loads(said.out), dict), (line, said)
        assert (said.out.count("\n"), said.err) == (1, ""), (line, said)
    for line in MOVED:
        said = runs(*line, "--json")
        conforms(json.loads(said.out), "error")
        assert (said.out.count("\n"), said.err) == (1, ""), (line, said)
        assert (said.status, json.loads(said.out)["error"]["code"]) == (2, 400), said

    # A write to several is a document of each, and ends as the worst of them.
    said = runs("config", "set", "details", "on", "-t", "gone", "-t", "lost", "--json")
    document = json.loads(said.out)
    conforms(document, "targets")
    assert [one["target"] for one in document["targets"]] == ["gone", "lost"]
    assert (said.status, said.err) == (3, "")


def _at_a_terminal(*argv: str, **given: str) -> str:
    """What one line writes to a terminal, both of its streams there."""
    here, there = pty.openpty()
    env = {
        name: value
        for name, value in os.environ.items()
        if name not in ("NO_COLOR", "FORCE_COLOR")
    }
    said = subprocess.Popen(
        [sys.executable, "-m", "hmz", *argv],
        env={**env, "TERM": "xterm-256color", **given},
        stdin=subprocess.DEVNULL,
        stdout=there,
        stderr=there,
    )
    os.close(there)
    wrote = bytearray()
    # A terminal whose other end closed is an error to read, on Linux.
    with contextlib.suppress(OSError):
        while part := os.read(here, 65536):
            wrote += part
    os.close(here)
    said.wait(PATIENCE)
    return wrote.decode()


@pytest.mark.parametrize(
    "line",
    [
        ["--help"],
        ["run", "--help"],
        ["run"],
        ["nosuch"],
        ["web", "--port", "8080"],
        ["chat", "list", "-x"],
    ],
    ids=" ".join,
)
def test_no_escape_is_written_where_no_color_is_asked_for(line: list[str]) -> None:
    """REQ-CLI-004."""
    # The terminal is one colour is written to, so that writing none of it is a choice.
    assert "\x1b[" in _at_a_terminal("--help")

    assert "\x1b" not in _at_a_terminal(*line, NO_COLOR="1")
    assert "\x1b" not in _at_a_terminal(*line, NO_COLOR="1", FORCE_COLOR="1")
    assert "\x1b" not in _at_a_terminal(*line, "--no-color", FORCE_COLOR="1")
    # Set and empty, it asks for nothing.
    assert "\x1b[" in _at_a_terminal("--help", NO_COLOR="")


def _documented(command: str = "") -> set[int]:
    """The statuses the page of a command, or of `hmz` itself, says it ends with."""
    page = (CLI / f"hmz{command and '-'}{command}.1.scd").read_text()
    stated = page.split("# EXIT STATUS\n", 1)[1].split("\n# ", 1)[0]
    return {
        int(one)
        for line in re.findall(r"^\*\d.*$", stated, re.MULTILINE)
        for one in re.findall(r"\*(\d+)\*", line)
    }


def test_every_line_ends_as_its_page_says_it_may(
    runs: Runs, commands: dict[tuple[str, ...], list[dict[str, Any]]]
) -> None:
    """INV-CLI-002 and INV-TUI-001: 400 lines, of words, options and values drawn."""
    draw = random.Random(20261590)  # noqa: S311 -- the same lines each time
    values = ["", "1", "-1", "x", "a=b", "gone", "lost", "nosuch", "~", "/", "..", "{}"]
    values += ["claude/m", "agent=claude/m", "ssh@h", "\N{SNOWMAN}", "a b", "--", "-"]
    leaves = _leaves(commands)

    def drawn() -> list[str]:
        words = draw.choice(leaves)
        if words[0] in OWN:
            taken = OWN[words[0]]
            if taken and draw.random() < 0.5:
                return [*words, *draw.choice(taken)]
            return [*words, "--unknown-flag", *draw.sample(values, draw.randrange(3))]
        line = list(words)
        targeted = False
        for one in commands[words]:
            flag = one["flags"][-1]
            targeted |= flag == "--target"
            if flag == "--target" or draw.random() < (
                0.2 if not one["required"] else 0.9
            ):
                chosen = draw.choice(one["choices"] or values)
                if flag == "--target":
                    line += ["-t", draw.choice(["gone", "gone", "lost", "nosuch"])]
                elif one["positional"]:
                    line.append(chosen)
                elif one["takes_value"]:
                    line += [flag, chosen]
                elif flag not in ("--no-color", "--help"):
                    line.append(flag)
        if draw.random() < 0.1:
            line.append(draw.choice(values))
        return line

    ended: set[int] = set()
    for _ in range(400):
        line = drawn()
        status = runs(*line).status
        assert status in _documented(line[0]), (line, status)
        ended.add(status)
    # The lines drawn end in every way there is without a controller.
    assert {0, 1, 2, 3} <= ended


def test_a_command_that_moved_says_so_on_standard_error_and_starts_nothing(
    runs: Runs, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-CLI-023, INV-CLI-002 and INV-CLI-003: 100 lines, of options and values drawn."""

    def starts(*_: object, **__: object) -> None:
        raise AssertionError

    monkeypatch.setattr("subprocess.Popen", starts)
    monkeypatch.setattr("os.execve", starts)
    draw = random.Random(20261590)  # noqa: S311 -- the same lines each time
    more = ["-q", "-v", "--no-color", "--help", "-t", "gone", "-w", "x", "--", "nosuch"]
    lines = [*MOVED]
    while len(lines) < 100:
        drawn = draw.sample(more, draw.randrange(4))
        lines.append([*draw.choice(MOVED), *drawn])
    assert 2 in _documented()
    for line in lines:
        said = runs(*line)
        assert (said.status, said.out) == (2, ""), (line, said)
        first, *_ = said.err.splitlines()
        assert first.startswith(f"hmz {line[0]}"), (line, said)
        assert re.search(r": (\S*/)?(hmz|hmz-web|hmz-daemon|hmz-connector)( |$)", first)


@pytest.mark.skipif(connector_bin.found() is None, reason="needs hmz-connector built")
@pytest.mark.parametrize(
    "line",
    [
        ["connector", "stdio"],
        ["connector", "stdio", "--route", "unix:"],
        ["connector", "stdio", "--no-color", "-q", "--route", "unix:"],
    ],
    ids=" ".join,
)
def test_the_connector_of_earlier_clients_is_passed_on(
    machine: Machine, line: list[str]
) -> None:
    """REQ-CLI-021, REQ-CLI-022 and INV-CLI-003: a client of an earlier release over ssh."""
    machine.controls()
    machine.daemon()
    bridge = subprocess.Popen(
        [sys.executable, "-m", "hmz", *line],
        env=machine.env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    machine.started.append(bridge)
    assert bridge.stdin is not None
    assert bridge.stdout is not None
    assert bridge.stderr is not None

    assert bridge.stdout.readline() == b'{"hmz":"stdio/1"}\n'
    told = bridge.stderr.readline().decode()
    assert "`hmz-connector stdio`" in told
    assert "next minor release" in told
    # The session goes on after it.
    hello = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "session.hello",
        "params": {"protocol": PROTOCOL, "client": {"name": "old", "kind": "cli"}},
    }
    bridge.stdin.write(json.dumps(hello).encode() + b"\n")
    bridge.stdin.flush()
    answered = json.loads(bridge.stdout.readline())
    assert answered["id"] == 1
    assert "result" in answered, answered


@pytest.mark.skipif(daemon_bin.found() is None, reason="needs hmz-daemon built")
def test_the_login_service_of_an_earlier_release_is_passed_on(
    machine: Machine, tmp_path: Path
) -> None:
    """REQ-CLI-021 and REQ-CLI-022: `hmz-daemon serve` has the process that `hmz serve` had."""
    wrote = tmp_path / "stderr"
    with wrote.open("wb") as err:
        served = subprocess.Popen(
            [sys.executable, "-m", "hmz", "serve"],
            env=machine.env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=err,
            start_new_session=True,
        )
    machine.started.append(served)

    # It keeps a controller going, from the process whose ID a login service holds.
    machine.daemon()
    assert served.poll() is None
    named = ["ps", "-o", "args=", "-p", str(served.pid)]
    runs = subprocess.run(named, capture_output=True, text=True, check=True).stdout
    assert runs.split() == [str(daemon_bin.found()), "serve"]
    first = wrote.read_text().splitlines()[0]
    assert "`hmz-daemon serve`" in first
    assert "next minor release" in first


def test_a_terminal_interface_whose_controller_is_not_reached_ends_with_3(
    runs: Runs,
) -> None:
    """REQ-TUI-002, for another machine's controller and for this one's."""
    for line in (["-t", "gone"], ["-t", "nosuch"], []):
        said = runs("tui", *line)
        assert said.status == 3, (line, said)
        assert said.err.startswith("hmz tui: "), (line, said)
        assert said.out == ""
    # A line that cannot be read is another matter.
    assert runs("tui", "--unknown-flag").status == 2


def test_a_run_whose_controller_is_not_reached_ends_with_3(
    runs: Runs, monkeypatch: pytest.MonkeyPatch
) -> None:
    """INV-CLI-002, for hmz-run(1)."""
    monkeypatch.setattr("hmz.sdk._internal.reach.daemon.found", lambda: None)
    said = runs("run", "-f", "x", "-p", "budget.cost=1", "do")
    assert (said.status, said.out) == (3, ""), said
    assert "cannot be reached: " in said.err, said


@pytest.mark.parametrize(
    ("method", "code", "message", "status"),
    [
        ("session.hello", 426, "This daemon speaks protocol 9.9.9.", 1),
        ("epic.attach", 404, "There is no directory /nosuch.", 1),
        ("epic.attach", 503, "The host could not be started.", 3),
    ],
    ids=["another protocol", "refused", "not reached"],
)
def test_a_terminal_interface_tells_a_refusal_from_a_controller_not_reached(
    machine: Machine, runs: Runs, method: str, code: int, message: str, status: int
) -> None:
    """hmz-tui(1), EXIT STATUS: 1 for a refusal, and for another protocol's controller."""

    def answers(called: str) -> dict[str, Any]:
        if called == method:
            return {"error": {"code": code, "message": message}}
        return {"result": {"protocol": PROTOCOL, "version": "0.0.0", "id": "d"}}

    # Where a socket's path is short enough on any machine.
    at = machine.run / "far.sock"
    assert runs("remote", "add", "far", f"unix:{at}").status == 0
    with answering(at, answers):
        said = runs("tui", "-t", "far", "-w", "/nosuch")
    reached = "" if status == 1 else "the controller cannot be reached: "
    assert (said.status, said.err) == (status, f"hmz tui: {reached}{message}\n")
    assert said.out == ""


@pytest.fixture
def machine(tmp_path: Path) -> Iterator[Machine]:
    made = Machine(tmp_path / "home")
    try:
        yield made
    finally:
        made.ends()


#: How long an interface told to end may take over it, in seconds, on a machine at its limit.
_AT_ONCE = 10.0


def _opened(
    machine: Machine, *argv: str, cwd: Path
) -> tuple[subprocess.Popen[bytes], int, bytearray]:
    """`hmz tui` at a terminal of its own: its other end, and what is drawn there."""
    here, there = pty.openpty()
    opened = subprocess.Popen(
        [sys.executable, "-m", "hmz", "tui", *argv],
        env={**machine.env, "TERM": "xterm-256color"},
        cwd=cwd,
        stdin=there,
        stdout=there,
        stderr=there,
        start_new_session=True,
    )
    os.close(there)
    machine.started.append(opened)

    drawn = bytearray()

    def reads() -> None:
        # Taken for it never to wait on a terminal nobody reads.
        with contextlib.suppress(OSError):
            while part := os.read(here, 65536):
                drawn.extend(part)

    threading.Thread(target=reads, daemon=True).start()
    return opened, here, drawn


#: What Python runs as it starts: every way to a daemon there is of the SDK's raises, and each
#: connection made and program started all the same is written down.
_REACHES_NOTHING = """
import sys

def refuses(*_, **__):
    raise OSError("no way to a daemon")

import hmz.sdk
from hmz.sdk._internal.reach import link, local

local.attach = local.start = link.remote = refuses
hmz.sdk.Client.local = hmz.sdk.Client.named = refuses
hmz.sdk.Remotes.client = refuses

def hears(event, args):
    if event == "socket.connect" or event == "subprocess.Popen":
        with open({opened!r}, "a") as file:
            file.write(f"{{event}} {{args[1]}}\\n")

sys.addaudithook(hears)
"""


@pytest.mark.skipif(daemon_bin.found() is None, reason="needs hmz-daemon built")
def test_a_terminal_interface_reaches_a_daemon_by_the_sdk_alone(
    machine: Machine, tmp_path: Path
) -> None:
    """REQ-TUI-007, the controller up all the while."""
    machine.controls()
    machine.daemon()
    settings = Path(machine.env["XDG_CONFIG_HOME"], "hmz/settings.toml")
    settings.parent.mkdir(parents=True)
    settings.write_text("enable_sentry = false\n")
    opened, patched = tmp_path / "opened", tmp_path / "patched"
    patched.mkdir()
    (patched / "sitecustomize.py").write_text(
        _REACHES_NOTHING.format(opened=str(opened))
    )

    said = subprocess.run(
        [sys.executable, "-m", "hmz", "tui"],
        env={**machine.env, "PYTHONPATH": str(patched)},
        cwd=tmp_path,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=PATIENCE,
        check=False,
    )

    assert (said.returncode, said.stdout) == (3, ""), said
    assert "no way to a daemon" in said.stderr
    assert not opened.exists(), opened.read_text()


@pytest.mark.skipif(daemon_bin.found() is None, reason="needs hmz-daemon built")
@pytest.mark.parametrize("target", [[], ["-t", "lab"]], ids=["local", "of another"])
def test_a_terminal_interface_opens_the_workspace_named_and_starts_nothing(
    machine: Machine,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    target: Sequence[str],
) -> None:
    """REQ-TUI-001."""
    asked, typed = tmp_path / "asked", tmp_path / "typed"
    asked.mkdir()
    typed.mkdir()
    for name, value in machine.env.items():
        monkeypatch.setenv(name, value)
    # Which it would ask of whoever has not said.
    settings = Path(machine.env["XDG_CONFIG_HOME"], "hmz/settings.toml")
    settings.parent.mkdir(parents=True)
    settings.write_text("enable_sentry = false\n")
    if target:
        # Another controller, which this machine knows by its socket.
        machine.controls()
        machine.daemon()
        socket = f"unix:{machine.run}/hmz/daemon.sock"
        assert machine.starts("remote", "add", "lab", socket).wait(PATIENCE) == 0

    opened, terminal, drawn = _opened(machine, *target, "-w", str(asked), cwd=typed)
    machine.daemon()

    def workspaces() -> set[str] | None:
        assert opened.poll() is None, "it ended by itself"
        with Client.local() as client:
            attached = {
                one.workspace
                for one in client.hosts.list()
                if client.hosts.status(one.workspace, one.slot)["clients"]
            }
        return attached or None

    assert until(workspaces, "the interface to attach") == {str(asked)}
    with Client.local() as client:
        assert client.hosts.running() == []
        assert client.runs.list().total == 0

    # Pressed until it is taken: a terminal is not read yet as its interface attaches.
    def left() -> int | None:
        with contextlib.suppress(OSError):  # one whose other end has gone, on a Mac
            os.write(terminal, b"\x11")
        with contextlib.suppress(subprocess.TimeoutExpired):
            return opened.wait(0.5)
        return None

    assert until(left, "the interface to end") == 0, bytes(drawn[-4000:])
    with Client.local() as client:
        assert client.runs.list().total == 0


@pytest.mark.skipif(daemon_bin.found() is None, reason="needs hmz-daemon built")
@pytest.mark.parametrize("under", [b"", b"\x1bOQ"], ids=["the log", "the settings"])
def test_a_terminal_interface_ends_while_what_it_asked_is_unanswered(
    machine: Machine, tmp_path: Path, under: bytes
) -> None:
    """Left while the daemon still brings the packages of the drivers, which may take minutes."""
    brings, asked = tmp_path / "brings", tmp_path / "asked"
    brings.mkdir()
    uv = brings / "uv"
    uv.write_text(f"#!/bin/sh\n: > '{asked}'\nexec sleep 60\n")
    uv.chmod(0o755)
    # With no Python named, the daemon makes an environment, by the `uv` of its path.
    machine.env.pop("HMZ_PYTHON", None)
    machine.env["PATH"] = f"{brings}:{machine.env['PATH']}"
    settings = Path(machine.env["XDG_CONFIG_HOME"], "hmz/settings.toml")
    settings.parent.mkdir(parents=True)
    settings.write_text("enable_sentry = false\n")

    opened, terminal, drawn = _opened(machine, cwd=tmp_path)
    until(lambda: asked.exists() or None, "the packages to be asked for")
    until(lambda: b"F2" in drawn or None, "the interface to be drawn")
    os.write(terminal, under)
    pressed = time.monotonic()

    def left() -> int | None:
        with contextlib.suppress(OSError):
            os.write(terminal, b"\x11")
        with contextlib.suppress(subprocess.TimeoutExpired):
            return opened.wait(0.5)
        return None

    assert until(left, "the interface to end") == 0, bytes(drawn[-4000:])
    assert time.monotonic() - pressed < _AT_ONCE
