"""Runs racing to pick one epic up, each in a process of its own: one picks it up.

Each contender reads the epic as picking it up does (`taking`), and once every one of them has,
makes its own epic going on from it, which claims the one it picks up before it is put in place.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from typing import TYPE_CHECKING

from hmz.runtime import epic
from hmz.runtime.epic import Epic

if TYPE_CHECKING:
    from pathlib import Path

#: How many runs race.
RUNS = 4

#: One contender: checks the epic as picking it up does, says it is ready, waits for `go`, and
#: then makes its epic, claiming the one it picks up; says what came of it.
CONTENDER = """
import os
import sys
import time
from pathlib import Path

from hmz.runtime.epic import Epic, Uncarried, taking

source, workspace, ready, go = (Path(one) for one in sys.argv[1:])
try:
    took = taking(source, workspace)
except Uncarried as why:
    took, refused = None, why
(ready / str(os.getpid())).touch()
while not go.exists():
    time.sleep(0.005)
try:
    if took is None:
        raise refused
    with Epic("f", "t", workspace, resumable=True, taken=took) as made:
        print("made", made.path.name)
except Uncarried as why:
    print("refused", why)
"""


def test_of_runs_racing_to_pick_one_epic_up_one_does(tmp_path: Path) -> None:
    workspace = tmp_path / "project"
    workspace.mkdir()
    with Epic("f", "t", workspace, resumable=True) as first:
        first.resume.write_text(
            json.dumps({"t": "journal", "v": 1})
            + "\n"
            + json.dumps({"t": "call", "id": 1, "parent": 0, "digest": "d", "seq": 0})
            + "\n"
        )
    ready, go = tmp_path / "ready", tmp_path / "go"
    ready.mkdir()
    racing = [
        subprocess.Popen(
            [
                sys.executable,
                "-c",
                CONTENDER,
                *(str(one) for one in (first.path, workspace, ready, go)),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for _ in range(RUNS)
    ]
    # Every one of them past its checks before any makes its epic: what decides is the claim.
    deadline = time.monotonic() + 60
    while len(list(ready.iterdir())) < RUNS and time.monotonic() < deadline:
        time.sleep(0.01)
    go.touch()
    said = [one.communicate(timeout=60) for one in racing]
    assert all(one.returncode == 0 for one in racing), said

    made = [out.split()[1] for out, _ in said if out.startswith("made ")]
    refused = [out for out, _ in said if out.startswith("refused ")]
    assert len(made) == 1, said
    assert len(refused) == RUNS - 1, said
    # Each refused by the claim made first, all of them having found nothing in the way.
    assert all("picked up already, as this was" in one for one in refused), refused
    (winner,) = made
    # Claimed by the one that picked it up, and nothing else made beside them.
    assert (first.path / epic.lines.TAKEN).read_text() == f"{winner}\n"
    assert sorted(one.name for one in epic.under(workspace).iterdir()) == sorted(
        [first.path.name, winner]
    )
