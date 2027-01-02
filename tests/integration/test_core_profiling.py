"""A run profiled: the flow's own Python, the programs its agents start, or both.

Each run is a real `python -m hmz run` of `ralph_loop`, for one round, driving the stand-in
`claude`; what it wrote down is read back, and laid out, through `hmz.sdk.Hmz.epics`.
"""

from __future__ import annotations

import datetime
import json
import subprocess
from textwrap import shorten
from typing import TYPE_CHECKING, Any

import pytest

from hmz.sdk import Hmz
from tests.support.doubles_core import AGENT, TOKENS, hmz_run, install
from tests.support.integration import loop

#: What a run's profiles are written to, in its epic.
PROFILE = "profile.jsonl"
FLOW_PROFILE = "flow-profile.jsonl"

if TYPE_CHECKING:
    from pathlib import Path

#: Every epic here is held by a daemon of the test's own.
pytestmark = pytest.mark.usefixtures("daemon", "loops")


@pytest.fixture(autouse=True)
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    return install(tmp_path, monkeypatch)


def _earliest(document: dict[str, Any], began: str, at: Path) -> str:
    """What a timeline starts with, for a failure that says something is older than its epic.

    The three earliest processes, each with its kind, name, pid, start and role; for a program,
    also what the sampler wrote down of it, against the epic's own start.
    The origin is the earliest start or end of any slice: where no process starts at it, a slice
    ends before it starts, and that is said instead.

    Args:
      document: The timeline.
      began: When the epic began, as it says.
      at: The epic's directory, where the sampler's record is.
    """
    strings = document["strings"]
    epoch = datetime.datetime.fromisoformat(began).timestamp()
    # By the pid of each, as the profile's lines say them.
    kept = at / PROFILE
    lines = kept.read_text().splitlines() if kept.is_file() else []
    programs = {one["pid"]: one for line in lines if "pid" in (one := json.loads(line))}
    processes = sorted(document["processes"], key=lambda one: one["start"])
    said = [
        (
            f"the epic began at {began}, {document['processes'][0]['start']} us after "
            f"the timeline's origin at {document['origin']}; the earliest processes:"
        )
    ]
    if processes[0]["start"] > 0:
        said.append("none starts at the origin: a slice ends there, before it starts")
    for one in processes[:3]:
        line = f"{one['kind']} {strings[one['name']]!r}, pid {one['pid']}, from {one['start']} us"
        if role := strings[one["role"]]:
            line += f", role {role!r}"
        program = programs.get(one["pid"]) if one["kind"] == "os" else None
        if program is not None:
            line += f"; written down as {shorten(json.dumps(program), 300)}, against {epoch}"
        said.append(line)
    return "\n".join(said)


@pytest.mark.parametrize(
    ("flags", "flow", "environment"),
    [
        (("--profile-flow", "--profile-environment"), True, True),
        (("--profile-flow",), True, False),
        (("--profile-environment",), False, True),
    ],
)
def test_what_a_run_was_asked_to_profile_is_written_and_laid_out(
    project: Path, flags: tuple[str, ...], flow: bool, environment: bool
) -> None:
    # A program the agent runs for longer than the environment's sampler takes to see it,
    # with room for a machine busy running the rest of the suite beside it.
    task = 'run: [["sleep", "2"]]'
    # A program of this process's own, running before the run begins and all through it:
    # under the process the run is held in, and not one the run's agents started.
    bystander = subprocess.Popen(["sleep", "60"])
    try:
        # One round: the first turn spends every token the run may.
        ran = hmz_run(
            "-f",
            loop("ralph_loop"),
            "-a",
            f"agent={AGENT}",
            "-p",
            f"budget.output_tokens={TOKENS}",
            *flags,
            task,
        )
    finally:
        bystander.kill()
        bystander.wait()
    assert ran.returncode == 0, ran.stderr

    epics = Hmz(project).epics
    (epic,) = epics.all()
    said = epics.read(epic)
    assert said is not None
    assert (said.profile_flow, said.profile_environment) == (flow, environment)
    assert (said.at / FLOW_PROFILE).is_file() is flow
    assert (said.at / PROFILE).is_file() is environment

    document = epics.timeline(epic).document
    strings = document["strings"]
    kinds = [one["kind"] for one in document["processes"]]
    python = [
        one
        for one in document["processes"]
        if one["kind"] == "flow" and strings[one["name"]] == "python"
    ]
    if flow:
        # Under the epic, a lane of frames nested in what called them: the loop's own
        # code, among them, inside whatever ran it.
        (lane,) = python
        assert lane["parent"] == 0
        (track,) = lane["tracks"]
        held = document["tracks"][track]
        assert strings[held["name"]] == "flow"
        assert held["depths"] > 1
        names = {strings[one] for one in held["spans"]["name"]}
        assert any("ralph_loop" in one for one in names)
    else:
        assert python == []
    assert ("os" in kinds) is environment
    assert bystander.pid not in {one["pid"] for one in document["processes"]}
    # Nothing in it is older than the epic, which is where its time starts.
    assert document["processes"][0]["start"] == 0, _earliest(
        document, said.began, said.at
    )
