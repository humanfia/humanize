"""The flow's own sockets, carried by a real controller to where an agent's CLI would run.

A `local` target stands in for the other machine: the anchor the controller opens there listens
on a socket of its own, and what connects to it is spliced to the flow's socket in this process.
What connects is what a CLI there would start -- `coganchor internal tools` for the tools, a
script running `coganchor internal cli` for a command line -- so what is checked is the whole
road back: the program, the anchor's socket, the controller, the flow's socket, the flow's own
function, and what it answered carried out again.
"""

from __future__ import annotations

import json
import subprocess
import time
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from pydantic import BaseModel

from hmz.coganchor import AnchorConfig, launch
from hmz.coganchor.agents.carried import Carried
from hmz.coganchor.agents.clis import SOCKET as CLI_SOCKET
from hmz.coganchor.agents.clis import Shelf
from hmz.coganchor.agents.tools import Toolbox
from hmz.coganchor.faking import ReflectiveCommand, ReflectiveTool

if TYPE_CHECKING:
    from collections.abc import Iterator

#: Long enough for a pipe, a handshake and a shell; short enough that a hang fails.
PATIENCE = 60


@pytest.fixture
def carried() -> Iterator[Carried]:
    """The flow's sockets carried to a `local` target, through this machine's controller."""
    held = Carried("local")
    yield held
    held.close()


class Ticket(BaseModel):
    """Which ticket."""

    ticket: str


@pytest.fixture
def shelf() -> Iterator[Shelf]:
    """A shelf holding `tix`, whose `go` says what it was asked."""

    def go(asked: Ticket) -> str:
        return f"went to {asked.ticket}\n"

    held = Shelf()
    held.shelves(
        1,
        [
            ReflectiveTool(
                "tix",
                "Tickets.",
                mode="cli",
                commands=(ReflectiveCommand("go", "Go.", go, Ticket),),
            )
        ],
    )
    yield held
    held.close()


def test_a_tool_is_called_through_the_coganchor_where_the_cli_runs(
    carried: Carried,
) -> None:
    called: list[str] = []

    def shout() -> str:
        called.append("shout")
        return "HI"

    toolbox = Toolbox()
    toolbox.offers(1, [ReflectiveTool("shout", "Says a word louder.", shout)])
    toolbox.carried(lambda: carried)
    try:
        argv = toolbox.command()
        asked: list[dict[str, Any]] = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "shout", "arguments": {}},
            },
        ]
        done = subprocess.run(
            argv,
            input="".join(json.dumps(one) + "\n" for one in asked),
            capture_output=True,
            text=True,
            timeout=PATIENCE,
            check=False,
        )
    finally:
        toolbox.close()

    assert argv[1:4] == ["internal", "tools", "--at"]
    assert done.returncode == 0, done.stderr
    answers = [json.loads(line) for line in done.stdout.splitlines()]
    assert [one["id"] for one in answers] == [1, 2]
    assert answers[1]["result"]["content"][0]["text"] == "HI"
    assert called == ["shout"]


def test_a_command_line_is_run_from_the_directory_carried_there(
    carried: Carried, shelf: Shelf
) -> None:
    exe, at = carried.socket(CLI_SOCKET, shelf.address())
    there = carried.stock(shelf.programs(exe, at))

    done = subprocess.run(
        [f"{there}/tix", "go", "--ticket", "T-1"],
        capture_output=True,
        text=True,
        timeout=PATIENCE,
        check=False,
    )
    usage = subprocess.run(
        [f"{there}/tix", "go"],
        capture_output=True,
        text=True,
        timeout=PATIENCE,
        check=False,
    )

    assert (done.returncode, done.stdout) == (0, "went to T-1\n"), done.stderr
    assert usage.returncode == 2
    assert "--ticket" in usage.stderr


def test_a_native_turn_finds_the_flows_command_lines_on_its_path(
    tmp_path: Path, carried: Carried, shelf: Shelf
) -> None:
    exe, at = carried.socket(CLI_SOCKET, shelf.address())
    there = carried.stock(shelf.programs(exe, at))
    target = tmp_path / "target"
    target.mkdir()
    settings = AnchorConfig(
        target=f"local:{target}", workspace="/coganchor-native", native=True
    )

    line = replace(settings, paths=(there,)).command(
        ["sh", "-c", "tix go --ticket T-2"]
    )
    done = launch.run(line, capture_output=True, timeout=PATIENCE, check=False)

    assert done.returncode == 0, done.stderr
    assert done.stdout.decode() == "went to T-2\n"


def test_an_anchor_closed_takes_its_directory_with_it(
    carried: Carried, shelf: Shelf
) -> None:
    exe, at = carried.socket(CLI_SOCKET, shelf.address())
    there = Path(carried.stock(shelf.programs(exe, at)))
    assert (there / "tix").is_file()

    carried.close()

    until = time.monotonic() + PATIENCE
    while there.exists() and time.monotonic() < until:
        time.sleep(0.05)
    assert not there.exists()
