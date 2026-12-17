"""Picking one epic up, in processes of their own: racing, and going in the middle of it.

Each contender picks the epic up as a run does: it checks it and makes its own epic going on
from it while it holds the epics beside it still (`taking`), and the new epic, once in place,
claims the one it picks up.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from typing import TYPE_CHECKING

import pytest

from hmz.runtime import epic
from hmz.runtime.epic import Epic

if TYPE_CHECKING:
    from pathlib import Path

    from hmz.model.epics import Liveness

#: How many runs race.
RUNS = 4

#: One contender: says it is ready, waits for `go`, then picks the epic up, making its epic
#: while it holds the epics beside it; says what came of it.
CONTENDER = """
import os
import sys
import time
from pathlib import Path

from hmz.runtime.epic import Epic, Uncarried, taking

source, workspace, ready, go = (Path(one) for one in sys.argv[1:])
(ready / str(os.getpid())).touch()
while not go.exists():
    time.sleep(0.005)
try:
    with taking(source, workspace) as took, Epic(
        "f", "t", workspace, resumable=True, taken=took
    ) as made:
        print("made", made.path.name)
except Uncarried as why:
    print("refused", why)
"""

#: A pick-up whose process goes at once at one point of it: just before its epic is put in
#: place, or just after, before the epic it picks up is claimed.
GOING = """
import os
import sys
from pathlib import Path

from hmz.runtime.epic import Epic, lines, taking

source, workspace, when = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
if when == "before":
    renamed = Path.rename

    def rename(self, target):
        if self.parent.name.startswith("."):
            os._exit(9)
        return renamed(self, target)

    Path.rename = rename
else:
    def claims(epic, name):
        print(name, flush=True)
        os._exit(9)

    lines.claims = claims
with taking(source, workspace) as took, Epic(
    "f", "t", workspace, resumable=True, taken=took
):
    pass
"""


def _saved(workspace: Path) -> Epic:
    """An epic of a resumable flow that saved progress, over and done."""
    with Epic("f", "t", workspace, resumable=True) as first:
        first.resume.write_text(
            json.dumps({"t": "journal", "v": 1})
            + "\n"
            + json.dumps({"t": "call", "id": 1, "parent": 0, "digest": "d", "seq": 0})
            + "\n"
        )
    return first


def test_of_runs_racing_to_pick_one_epic_up_one_does(tmp_path: Path) -> None:
    workspace = tmp_path / "project"
    workspace.mkdir()
    first = _saved(workspace)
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
    (winner,) = made
    # Each refused by the epic made first, found in place as it checked.
    assert all(f"picked up already by {winner}" in one for one in refused), refused
    # Claimed by the one that picked it up, and nothing else made beside them.
    assert (first.path / epic.lines.TAKEN).read_text() == f"{winner}\n"
    assert sorted(
        one.name for one in epic.under(workspace).iterdir() if one.is_dir()
    ) == sorted([first.path.name, winner])


@pytest.mark.parametrize("when", ["before", "after"])
def test_a_pick_up_whose_process_goes_leaves_its_epic_in_place_or_none(
    tmp_path: Path, when: str
) -> None:
    workspace = tmp_path / "project"
    workspace.mkdir()
    first = _saved(workspace)

    went = subprocess.run(
        [sys.executable, "-c", GOING, str(first.path), str(workspace), when],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert went.returncode == 9, went
    assert not (first.path / epic.lines.TAKEN).exists()

    # What it was made in, named with a dot, is no epic, whatever is left in it.
    kept = [one for one in epic.under(workspace).iterdir() if one.name[0] != "."]
    if when == "before":
        # Nothing of its epic in place, and no claim: the first is there to pick up.
        assert [one.name for one in kept] == [first.path.name]
        assert epic.picks_up(first.path)
        return
    # Its epic in place says it picks the first up, which nothing picks up again: the line
    # goes on from that one.
    successor = went.stdout.strip()
    assert sorted(one.name for one in kept) == sorted([first.path.name, successor])
    with pytest.raises(epic.Uncarried, match=f"picked up already by {successor}"):
        epic.lines.checked(first.path, workspace)
    assert [one.name for one in epic.lines.line(first.path)] == [
        first.path.name,
        successor,
    ]
    assert epic.picks_up(epic.under(workspace) / successor)


def test_an_epic_is_read_still_while_another_would_pick_it_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Whether it goes, whether it can be picked up and its line are of one moment."""
    import threading
    from pathlib import Path

    from hmz.daemon.api import runs
    from hmz.runtime import Hmz
    from hmz.runtime.epic import lines

    workspace = tmp_path / "w"
    workspace.mkdir()
    first = _saved(workspace)
    picked = threading.Event()

    def picks_it_up() -> None:
        with (
            epic.taking(first.path, workspace) as took,
            Epic("f", "t", workspace, resumable=True, taken=took),
        ):
            pass
        picked.set()

    read_liveness = lines.liveness
    tried = threading.Event()

    def liveness_once_another_tried(at: Path) -> Liveness:
        # Another run picks it up as the reading begins: held off until the reading is
        # done, it changes nothing of what is read. Its own looks are looks alone.
        if not tried.is_set():
            tried.set()
            threading.Thread(target=picks_it_up, daemon=True).start()
            picked.wait(1.0)
        return read_liveness(at)

    monkeypatch.setattr(lines, "liveness", liveness_once_another_tried)
    epics = runs.Runs(
        lambda workspace: Hmz(Path(workspace)),
        lambda: [one for one in epic.under(workspace).iterdir() if one.is_dir()],
    )

    said = runs.one(epics, [], first.path.name)

    assert (said["liveness"], said["picks_up"], said["barred"], said["line"]) == (
        "stopped",
        True,
        "",
        [first.path.name],
    )
    # And then it was picked up, as the next reading says.
    assert picked.wait(5.0)
