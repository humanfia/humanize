"""The pictures of `docs/reference/events.md`: one event of the stream, and an epic's record.

A flow is run once with `hmz run --json`; the pictures are what `jq` prints of the stream it
wrote and of the record the epic left in the home. Run it by naming it:
`uv run pytest e2e/docs/test_docs_reference_events.py`.

The record is read from inside its own directory, so the picture shows no path. What differs
from run to run in how many letters it takes -- a time, a process, an agent nobody named -- is
one figure in the picture's copy of it, so that its lines wrap at the same place every time.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING, Any

from tests.e2e.docs import shots
from tests.e2e.docs.conftest import AGENT

if TYPE_CHECKING:
    from tests.e2e.docs.conftest import World

#: What every picture of the page is named after.
_PAGE = "reference-events"

_TASK = "Add a discount code to checkout"

_ANSWER = "Checkout takes a discount code now: WELCOME10 is 10% off. All 6 tests pass."

#: The line the page runs, without its task.
_EXEC = (
    "hmz run -f github.com/humanfia/basic-flows/goal"
    f" -a worker={AGENT} -p budget.output_tokens=20000 --json"
)

#: What stands in the picture for what the run measured or was given: every one a value such
#: as the daemon writes, and as long each time.
_TOOK = 2.245
_PID = 48213
_INODE = 9785597
_HANDLE = "1:fd509500d2e76df2"
_NAMED = "NeiKos496"


def _ran(world: World) -> None:
    """Runs the flow once, its events written to `events.ndjson` in the project."""
    world.says(
        {
            "discount": {
                "text": _ANSWER,
                "tools": [
                    {
                        "name": "Bash",
                        "input": {"command": "pytest -q"},
                        "result": "6 passed in 0.21s",
                        "takes": 0.4,
                    }
                ],
                "after": 0.4,
            }
        }
    )
    with (world.workspace / "events.ndjson").open("wb") as events:
        ran = subprocess.run(
            [*_EXEC.split(), _TASK],
            cwd=world.workspace,
            stdout=events,
            stderr=subprocess.PIPE,
            text=True,
            check=False,
            timeout=300,
        )
    assert ran.returncode == 0, ran.stderr
    if kept := os.environ.get("HMZ_EVENTS_KEEP"):
        # For whoever writes the page: the stream and the record, to read whole.
        shutil.copy(world.workspace / "events.ndjson", kept)
        for record in (world.data / "epics").glob("*/*/epic*.jsonl"):
            shutil.copy(record, Path(kept) / record.name)


def _steadied(record: Path, into: Path) -> Path:
    """Copies an epic's record, with what varies in length from run to run made one figure.

    Nothing is added to an event or left out of it: a key that is not there fails.

    Returns:
      The directory the copy is in, under the record's own name.
    """
    events: list[dict[str, Any]] = [
        json.loads(line) for line in record.read_text(encoding="utf-8").splitlines()
    ]
    (named,) = {event["agent"] for event in events if event["event"] == "opened"}
    for event in events:
        if event["event"] == "began":
            event["pid"] = _PID
            event["held"] |= {"ino": _INODE, "handle": _HANDLE}
        if event.get("seconds"):
            event["seconds"] = _TOOK
    into.mkdir()
    (into / record.name).write_text(
        "".join(json.dumps(event).replace(named, _NAMED) + "\n" for event in events),
        encoding="utf-8",
    )
    return into


def test_the_stream_and_the_record(world: World, tmp_path: Path) -> None:
    _ran(world)
    shots.cli(
        ["jq", "-c", "[.kind, .agent, .text[:48]]", "events.ndjson"],
        f"{_PAGE}-kinds",
        columns=92,
    )
    shots.cli(
        ["jq", 'select(.kind == "result")', "events.ndjson"],
        f"{_PAGE}-result",
        columns=92,
    )
    (record,) = (world.data / "epics").glob("*/*/epic.jsonl")
    shots.cli(
        ["jq", "-c", "del(.workspace, .agents, .budget, .name)", "epic.jsonl"],
        f"{_PAGE}-record",
        cwd=_steadied(record, tmp_path / "record"),
        columns=100,
    )
