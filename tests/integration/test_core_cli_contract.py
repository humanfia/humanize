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
import socket
import subprocess
import sys
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple

import pytest
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from hmz.cli import main
from hmz.cli._internal.rpc import PROTOCOL
from hmz.sdk._internal.reach import daemon as daemon_bin
from hmz.sdk.client import Client
from tests.support.core.copies import copies, finds_no_daemon
from tests.support.core.machine import PATIENCE, Machine, until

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
    "serve": [],
    "service": [["status"], ["status", "--json"]],
    "tui": [["-t", "gone"]],
    "web": [],
    "ctl": [["status"], ["status", "--json"]],
    "connector": [["list"], ["list", "--json"]],
}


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
    for line in ("version", "doctor", "connector list", "ctl status", "service status"):
        said = runs(*line.split(), "--json")
        assert isinstance(json.loads(said.out), dict), (line, said)
        assert (said.out.count("\n"), said.err) == (1, ""), (line, said)
    # `doctor` may have started a controller to probe it, which the first of these ends.
    runs("ctl", "stop", "--json")
    said = runs("ctl", "stop", "--json")
    conforms(json.loads(said.out), "error")
    assert (said.status > 0, said.err) == (True, ""), said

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
        ["web", "--help"],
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


def _documented(command: str) -> set[int]:
    """The statuses the page of a command says it ends with."""
    page = (CLI / f"hmz-{command}.1.scd").read_text()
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


def test_a_plugin_not_installed_ends_with_4_before_any_controller(
    monkeypatch: pytest.MonkeyPatch, runs: Runs
) -> None:
    """REQ-TUI-001, where `hmz-tui` is not installed."""
    monkeypatch.setitem(sys.modules, "hmz.tui", None)
    said = runs("tui", "-t", "gone")
    assert (said.status, said.out) == (4, "")
    assert "hmz[tui]" in said.err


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


def test_a_run_and_a_page_whose_controller_is_not_reached_end_with_3(
    runs: Runs, monkeypatch: pytest.MonkeyPatch
) -> None:
    """INV-CLI-002, for hmz-run(1) and hmz-web(1)."""
    for package in ("sdk", "web"):
        found = f"hmz.{package}._internal.reach.daemon.found"
        monkeypatch.setattr(found, lambda: None)
    for line in (["run", "-f", "x", "-p", "budget.cost=1", "do"], ["web", "--no-open"]):
        said = runs(*line)
        assert said.status == 3, (line, said)
        assert "cannot be reached: " in said.err, (line, said)
        assert said.out == ""


def test_a_page_is_offered_the_workspace_named_and_no_other_controller(
    tmp_path: Path, runs: Runs, monkeypatch: pytest.MonkeyPatch
) -> None:
    """hmz-web(1): `-w` is offered first, and no controller stands in for another."""
    here: list[Path] = []

    def serves(**_: object) -> None:
        here.append(Path.cwd())

    monkeypatch.setattr("hmz.web.serve", serves)
    asked = tmp_path / "asked"
    asked.mkdir()
    assert runs("web", "--no-open", "-w", "asked", "-t", "local").status == 0
    assert here == [asked]

    said = runs("web", "--no-open", "-w", str(tmp_path / "nosuch"))
    assert (said.status, said.out) == (1, "")
    assert "nosuch" in said.err
    for name in ("gone", "nosuch"):
        said = runs("web", "--no-open", "-t", name)
        assert (said.status, said.out) == (1, ""), said
        assert name in said.err
    assert here == [asked]


def test_a_controller_that_does_not_stop_is_not_said_to_have(
    machine: Machine, monkeypatch: pytest.MonkeyPatch, runs: Runs
) -> None:
    """hmz-ctl(1), EXIT STATUS: 3 for `stop`, where the controller does not answer in time."""
    at = machine.run / "hmz"
    at.mkdir(mode=0o700, parents=True, exist_ok=True)
    stubborn = subprocess.Popen(
        [
            sys.executable,
            "-c",
            (
                "import signal, socket, sys, time\n"
                "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
                "held = socket.socket(socket.AF_UNIX)\n"
                "held.bind(sys.argv[1])\n"
                "held.listen(64)\n"
                "print(flush=True)\n"
                "time.sleep(600)\n"
            ),
            str(at / "daemon.sock"),
        ],
        stdout=subprocess.PIPE,
        start_new_session=True,
    )
    machine.started.append(stubborn)
    assert stubborn.stdout is not None
    stubborn.stdout.readline()
    (at / "daemon.json").write_text(json.dumps({"pid": stubborn.pid}))

    said = runs("ctl", "stop", "--json")
    assert said.status == 3, said
    assert json.loads(said.out)["error"]["code"] == 504
    assert stubborn.poll() is None


def _controls(at: Path, answers: Callable[[str], dict[str, Any]]) -> socket.socket:
    """A controller at a socket, which answers each call as `answers` says."""
    listening = socket.socket(socket.AF_UNIX)
    listening.bind(str(at))
    listening.listen()

    def speaks(client: socket.socket) -> None:
        with contextlib.suppress(OSError), client, client.makefile("rwb") as lines:
            for line in lines:
                call = json.loads(line)
                if "id" not in call:
                    continue
                said = {"jsonrpc": "2.0", "id": call["id"], **answers(call["method"])}
                lines.write(json.dumps(said).encode() + b"\n")
                lines.flush()

    def takes() -> None:
        with contextlib.suppress(OSError):
            while True:
                client, _ = listening.accept()
                threading.Thread(target=speaks, args=(client,), daemon=True).start()

    threading.Thread(target=takes, daemon=True).start()
    return listening


def test_a_page_whose_controller_speaks_another_protocol_ends_with_1(
    machine: Machine, runs: Runs
) -> None:
    """hmz-web(1), EXIT STATUS: 1 for an incompatible controller protocol version."""

    def answers(_called: str) -> dict[str, Any]:
        return {"error": {"code": 426, "message": "This daemon speaks protocol 9.9.9."}}

    at = machine.run / "hmz"
    at.mkdir(mode=0o700, parents=True, exist_ok=True)
    (at / "daemon.json").write_text(json.dumps({"pid": os.getpid()}))
    with _controls(at / "daemon.sock", answers):
        said = runs("web", "--no-open")
    (at / "daemon.json").unlink()
    assert (said.status, said.out) == (1, ""), said
    assert said.err.startswith("hmz web: "), said
    assert said.err.count("\n") == 1, said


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
    with _controls(at, answers):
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


#: What Python runs as it starts: every way to a daemon of the clients named raises, and each
#: connection made and program started all the same is written down.
_REACHES_NOTHING = """
import importlib, sys

def refuses(*_, **__):
    raise OSError("no way to a daemon")

for client in {clients!r}:
    reach = f"hmz.{{client}}._internal.reach"
    importlib.import_module(f"{{reach}}.local").attach = refuses
    importlib.import_module(f"{{reach}}.local").start = refuses
    importlib.import_module(f"{{reach}}.link").remote = refuses

import hmz.sdk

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
    # Whichever client opens the interface, by its own copy where it still has one.
    clients = copies("reach/local", "cli", "tui", "sdk")
    (patched / "sitecustomize.py").write_text(
        _REACHES_NOTHING.format(clients=clients, opened=str(opened))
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
