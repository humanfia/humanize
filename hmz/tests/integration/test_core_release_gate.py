"""publish.yml's gate, `.github/scripts/release-gate.sh`, against made-up runs of `check.yml`.

The gate asks GitHub through `gh api`. A stand-in for `gh` answers from a world each test makes up
and may change between two runs of the gate: each branch's commits, the runs of `check.yml`, and
the jobs of each run's first attempt. It passes each answer through the gate's own `--jq`, which
`jq` evaluates as `gh` would, and notes every path it is asked for. A path that holds one of the
world's `fails` gets an HTTP error, and one that holds a key of its `answers` that answer instead.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.skipif(
    shutil.which("bash") is None or shutil.which("jq") is None,
    reason="needs bash and jq",
)

#: The gate, in the repository `hmz/tests/` is in.
GATE = Path(__file__).resolve().parents[3] / ".github/scripts/release-gate.sh"

#: The tag, its line's branch, the commit the tag names, `main`'s current commit, a commit either
#: branch moves on to, and one below the tagged commit.
TAG = "v0.4.2"
LINE = "release/0.4"
TAGGED = "1" * 40
MAIN = "2" * 40
NEWER = "3" * 40
OLDER = "4" * 40

#: `gh api [--paginate] PATH --jq PROGRAM`, answered from the world in $WORLD.
_STAND_IN = """
import json, os, re, subprocess, sys

world = json.load(open(os.environ["WORLD"]))
args, path, program = sys.argv[2:], "", "."
while args:
    arg = args.pop(0)
    if arg == "--jq":
        program = args.pop(0)
    elif arg != "--paginate":
        path = arg
with open(os.environ["ASKED"], "a") as asked:
    asked.write(path + "\\n")
if any(failing in path for failing in world["fails"]):
    sys.exit("gh: Server Error (HTTP 502)")
route, _, query = path.removeprefix("repos/" + os.environ["GITHUB_REPOSITORY"] + "/").partition("?")
asks = dict(pair.split("=", 1) for pair in query.split("&") if pair)
branches = world["branches"]
compare = re.fullmatch(r"compare/([0-9a-f]+)[.][.][.](.+)", route)
jobs = re.fullmatch(r"actions/runs/([0-9]+)/attempts/1/jobs", route)
answered = [body for part, body in world["answers"].items() if part in path]
if answered:
    body = answered[0]
elif route == "git/ref/heads/main":
    body = {"ref": "refs/heads/main", "object": {"sha": branches["main"][0]}}
elif route.startswith("git/matching-refs/heads/"):
    name = route.removeprefix("git/matching-refs/heads/")
    body = [{"ref": "refs/heads/" + branch} for branch in branches if branch.startswith(name)]
elif compare and compare[2] in branches:
    commits = branches[compare[2]]
    below = next((c[c.index(compare[1]) + 1:] for c in branches.values() if compare[1] in c), [])
    body = {"status": "identical" if compare[1] == commits[0] else
            "ahead" if compare[1] in commits else
            "behind" if commits[0] in below else "diverged"}
elif route == "actions/workflows/check.yml/runs":
    runs = [run for run in world["runs"] if run["head_sha"] == asks["head_sha"]]
    body = {"total_count": len(runs), "workflow_runs": runs}
elif jobs:
    listed = [{"id": n, "status": s} for n, s in enumerate(world["jobs"].get(jobs[1], []))]
    body = {"total_count": len(listed), "jobs": listed}
else:
    sys.exit("gh: Not Found (HTTP 404): the stand-in has no answer for " + path)
said = subprocess.run(["jq", "-r", program], input=json.dumps(body), text=True, capture_output=True)
sys.stdout.write(said.stdout)
sys.stderr.write(said.stderr)
sys.exit(said.returncode)
"""


def run(
    number: int,
    branch: str | None = LINE,
    sha: str = TAGGED,
    *,
    event: str | None = "push",
    attempt: int = 1,
    status: str = "completed",
    conclusion: str | None = "success",
) -> dict[str, Any]:
    """A run of `check.yml` as GitHub lists it, at its newest attempt; its id is 100 + `number`."""
    return {
        "id": 100 + number,
        "run_number": number,
        "head_branch": branch,
        "head_sha": sha,
        "event": event,
        "run_attempt": attempt,
        "status": status,
        "conclusion": conclusion,
    }


@dataclass(frozen=True)
class Said:
    """What the gate did: its exit status, what it printed, what it wrote out, what it asked."""

    status: int
    printed: str
    outputs: dict[str, str]
    asked: list[str]

    def asked_main(self) -> bool:
        """Whether it asked anything of `main`: its commit, or a run of `main`'s commit."""
        return any(p.endswith("git/ref/heads/main") or MAIN in p for p in self.asked)


@dataclass
class GitHub:
    """The world the stand-in answers from: each branch's commits, its tip first, and the runs."""

    home: Path
    branches: dict[str, list[str]] = field(
        default_factory=lambda: {"main": [MAIN, TAGGED], LINE: [TAGGED]}
    )
    runs: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    jobs: dict[int, list[str | None]] = field(
        default_factory=dict[int, list[str | None]]
    )
    fails: list[str] = field(default_factory=list[str])
    answers: dict[str, Any] = field(default_factory=dict[str, Any])

    def gate(self, *args: str, tag: str = TAG) -> Said:
        """Runs the gate with `args`, for `tag` on :data:`TAGGED`, in the world as it is now."""
        binaries = self.home / "bin"
        if not binaries.is_dir():
            binaries.mkdir()
            (binaries / "gh").write_text(f"#!{sys.executable} -I\n{_STAND_IN}")
            (binaries / "gh").chmod(0o755)
        world, outputs, asked = (
            self.home / name for name in ("world", "outputs", "asked")
        )
        world.write_text(
            json.dumps(
                {
                    "branches": self.branches,
                    "runs": self.runs,
                    "jobs": {str(n): states for n, states in self.jobs.items()},
                    "fails": self.fails,
                    "answers": self.answers,
                }
            )
        )
        outputs.write_text("")
        asked.write_text("")
        done = subprocess.run(
            ["bash", str(GATE), *args],
            env={
                **os.environ,
                "PATH": f"{binaries}{os.pathsep}{os.environ['PATH']}",
                "GH_TOKEN": "stand-in",
                "GITHUB_REPOSITORY": "humanfia/humanize",
                "GITHUB_REF_NAME": tag,
                "GITHUB_SHA": TAGGED,
                "GITHUB_OUTPUT": str(outputs),
                "WORLD": str(world),
                "ASKED": str(asked),
            },
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
        return Said(
            done.returncode,
            done.stdout + done.stderr,
            dict(line.split("=", 1) for line in outputs.read_text().splitlines()),
            asked.read_text().splitlines(),
        )


@pytest.fixture
def github(tmp_path: Path) -> GitHub:
    """`main` at :data:`MAIN`, with the tagged commit behind it, which `release/0.4` was cut at."""
    return GitHub(tmp_path)


@pytest.mark.parametrize(
    ("runs", "jobs"),
    [
        pytest.param([run(1)], {}, id="its push run passed"),
        pytest.param([run(1, attempt=2)], {}, id="its push run passed when rerun"),
        pytest.param(
            [run(1), run(2, status="queued", conclusion=None)],
            {},
            id="a newer first attempt waits its turn, no job started",
        ),
        pytest.param(
            [run(1), run(2, status="queued", conclusion=None)],
            {102: ["queued", "queued"]},
            id="a newer first attempt's every job waits for a runner",
        ),
        pytest.param(
            [run(1), run(2, status="pending", conclusion=None)],
            {},
            id="a newer first attempt pending",
        ),
        pytest.param(
            [run(1), run(2, event="workflow_dispatch", conclusion="failure")],
            {},
            id="a newer run by hand failed",
        ),
        pytest.param(
            [run(1), run(2, "main", MAIN, event="schedule", conclusion="failure")],
            {},
            id="main red",
        ),
    ],
)
@pytest.mark.parametrize(
    "line",
    [
        pytest.param([TAGGED], id="the line's tip"),
        pytest.param([NEWER, TAGGED], id="behind the line's tip"),
    ],
)
def test_a_tag_on_its_release_branch_rests_on_its_push_run_there(
    github: GitHub,
    runs: list[dict[str, Any]],
    jobs: dict[int, list[str | None]],
    line: list[str],
) -> None:
    github.branches[LINE] = line
    github.runs, github.jobs = runs, jobs

    said = github.gate("admit")

    assert said.status == 0, said.printed
    assert "check.yml run 101 for the tagged commit" in said.printed
    assert said.outputs == {"branch": LINE, "baseline": TAGGED}
    assert not said.asked_main(), said.asked


@pytest.mark.parametrize(
    ("runs", "jobs", "fails", "names"),
    [
        pytest.param([], {}, [], "No check.yml run has started", id="no run"),
        pytest.param(
            [run(1, event="workflow_dispatch")],
            {},
            [],
            "No check.yml run has started",
            id="only a run by hand passed",
        ),
        pytest.param(
            [run(1, conclusion="failure"), run(2, event="workflow_dispatch")],
            {},
            [],
            "run 101",
            id="a newer run by hand passed over its failed push run",
        ),
        pytest.param(
            [run(1, "main", event="schedule")],
            {},
            [],
            "No check.yml run has started",
            id="green only on main",
        ),
        pytest.param(
            [run(1, "release/0.3")],
            {},
            [],
            "No check.yml run has started",
            id="green on another line",
        ),
        pytest.param(
            [run(1), run(2, conclusion="failure")],
            {},
            [],
            "run 102",
            id="a newer run failed",
        ),
        pytest.param(
            [run(1), run(2, status="in_progress", conclusion=None)],
            {},
            [],
            "run 102",
            id="a newer run in progress",
        ),
        pytest.param(
            [run(1), run(2, attempt=2, status="queued", conclusion=None)],
            {},
            [],
            "run 102",
            id="a rerun queued",
        ),
        pytest.param(
            [run(1), run(2, attempt=2, status="in_progress", conclusion=None)],
            {},
            [],
            "run 102",
            id="a rerun in progress",
        ),
        pytest.param(
            [run(1, attempt=2, conclusion="failure")],
            {},
            [],
            "run 101",
            id="a rerun failed",
        ),
        pytest.param(
            [run(1), run(2, status="queued", conclusion=None)],
            {102: ["completed", "queued"]},
            [],
            "run 102",
            id="a newer first attempt queued once a job ran",
        ),
        pytest.param(
            [run(1), run(2, status="queued", conclusion=None)],
            {},
            ["/jobs"],
            "run 102",
            id="a newer first attempt whose jobs cannot be read",
        ),
        pytest.param(
            [run(1), run(2, status="waiting", conclusion=None)],
            {},
            [],
            "run 102",
            id="a newer run waits for an approval",
        ),
        pytest.param(
            [run(1), run(2, event=None)],
            {},
            [],
            "run 102",
            id="a newer run whose trigger GitHub does not name",
        ),
        pytest.param(
            [run(1), run(2, None)],
            {},
            [],
            "run 102",
            id="a newer run whose branch GitHub does not name",
        ),
        pytest.param(
            [run(1), run(2, "")],
            {},
            [],
            "run 102",
            id="a newer run whose branch GitHub names empty",
        ),
        pytest.param(
            [run(1), run(2, status="queued", conclusion=None)],
            {102: [None]},
            [],
            "run 102",
            id="a newer first attempt with a job of no status",
        ),
    ],
)
def test_a_tag_on_its_release_branch_waits_for_its_newest_push_run_there(
    github: GitHub,
    runs: list[dict[str, Any]],
    jobs: dict[int, list[str | None]],
    fails: list[str],
    names: str,
) -> None:
    github.runs, github.jobs, github.fails = runs, jobs, fails
    # `main`'s commit and the tagged one pass on `main`: none of it may stand in.
    github.runs += [
        run(90, "main", MAIN, event="schedule"),
        run(91, "main", event="schedule"),
    ]

    said = github.gate("admit")

    assert said.status != 0
    assert names in said.printed, said.printed
    assert said.outputs == {}
    assert not said.asked_main(), said.asked


@pytest.mark.parametrize(
    ("fails", "answers"),
    [
        pytest.param(["matching-refs"], {}, id="the branch's lookup fails"),
        pytest.param([], {"matching-refs": {}}, id="the branch's lookup says nothing"),
        pytest.param(
            [],
            {"matching-refs": [dict[str, Any]()]},
            id="the branch's lookup lists no ref",
        ),
        pytest.param(
            [],
            {"matching-refs": [{"ref": None}]},
            id="the branch's lookup lists a null",
        ),
        pytest.param(["compare"], {}, id="the comparison fails"),
        pytest.param([], {"compare": {}}, id="the comparison says nothing"),
        pytest.param([], {"/jobs": {"jobs": {}}}, id="the jobs are no list"),
    ],
)
def test_a_tag_whose_place_cannot_be_looked_up_is_refused_not_taken_for_one_on_main(
    github: GitHub, fails: list[str], answers: dict[str, Any]
) -> None:
    # A green push run on the line under a newer first attempt queued there, and `main` green:
    # taken for a tag on main, or the queued run passed over, it would pass.
    github.runs = [
        run(1),
        run(2, status="queued", conclusion=None),
        run(90, "main", MAIN, event="schedule"),
        run(91, "main", event="schedule"),
    ]
    github.fails, github.answers = fails, answers

    said = github.gate("admit")

    assert said.status != 0
    assert said.outputs == {}
    assert not said.asked_main(), said.asked


@pytest.mark.parametrize(
    ("tag", "branches"),
    [
        pytest.param(TAG, {"main": [MAIN, TAGGED]}, id="its line has no branch"),
        pytest.param(
            TAG,
            {"main": [MAIN, TAGGED], LINE: [NEWER]},
            id="its commit is not on its line's branch",
        ),
        pytest.param(
            TAG,
            {"main": [MAIN, TAGGED, OLDER], LINE: [OLDER]},
            id="its line was cut below it",
        ),
        pytest.param(
            TAG,
            {"main": [MAIN, TAGGED], "release/0.40": [TAGGED]},
            id="a branch only starts with its line's name",
        ),
        pytest.param(
            "vnext", {"main": [MAIN, TAGGED], LINE: [TAGGED]}, id="it names no line"
        ),
    ],
)
def test_any_other_tag_is_one_on_main_and_rests_on_mains_current_commit(
    github: GitHub, tag: str, branches: dict[str, list[str]]
) -> None:
    github.branches = branches
    github.runs = [
        run(1, "main", MAIN, event="schedule"),
        run(2, "main", event="workflow_dispatch"),
    ]

    said = github.gate("admit", tag=tag)

    assert said.status == 0, said.printed
    assert "check.yml run 101 for main's current commit" in said.printed
    assert "check.yml run 102 for the tagged commit" in said.printed
    assert said.outputs == {"branch": "main", "baseline": MAIN}


def test_a_tag_on_main_rests_on_its_newest_run_on_main_or_pushed_to_its_line(
    github: GitHub,
) -> None:
    # Pushed to the line before it moved on, after its run on main failed.
    github.branches = {"main": [MAIN, TAGGED], LINE: [NEWER]}
    github.runs = [
        run(1, "main", MAIN, event="schedule"),
        run(2, "main", event="schedule", conclusion="failure"),
        run(3, LINE),
    ]

    said = github.gate("admit")

    assert said.status == 0, said.printed
    assert "check.yml run 103 for the tagged commit" in said.printed
    assert said.outputs == {"branch": "main", "baseline": MAIN}


@pytest.mark.parametrize(
    "runs",
    [
        pytest.param(
            [
                run(1, "main", MAIN, event="schedule", conclusion="failure"),
                run(2, "main"),
            ],
            id="main red",
        ),
        pytest.param(
            [run(1, "main", MAIN, event="schedule")], id="the tagged commit has no run"
        ),
        pytest.param(
            [
                run(1, "main", MAIN, event="schedule"),
                run(2, "main"),
                run(3, conclusion="failure"),
            ],
            id="the tagged commit's newer push run on its line failed",
        ),
    ],
)
def test_a_tag_on_main_waits_for_main_and_for_itself(
    github: GitHub, runs: list[dict[str, Any]]
) -> None:
    github.branches = {"main": [MAIN, TAGGED], LINE: [NEWER]}
    github.runs = runs

    said = github.gate("admit")

    assert said.status != 0
    assert said.outputs == {}


def test_the_jobs_that_publish_ask_again_about_the_tagged_commit_on_its_line(
    github: GitHub,
) -> None:
    github.runs = [run(1)]
    admitted = github.gate("admit")
    baseline = (admitted.outputs["branch"], admitted.outputs["baseline"])
    # Both branches move on, the line's new tip still running, main's red.
    github.branches = {"main": [NEWER, MAIN, TAGGED], LINE: [NEWER, TAGGED]}
    github.runs += [
        run(2, LINE, NEWER, status="in_progress", conclusion=None),
        run(3, "main", NEWER, event="schedule", conclusion="failure"),
    ]

    still = github.gate("baseline", *baseline)
    github.runs[0] = run(1, attempt=2, status="queued", conclusion=None)
    rerun = github.gate("baseline", *baseline)

    assert (admitted.status, still.status) == (0, 0), still.printed
    assert rerun.status != 0
    assert "run 101" in rerun.printed
    assert not any("refs" in p or "compare" in p for p in still.asked + rerun.asked)


def test_the_jobs_that_publish_ask_again_about_main_at_admission(
    github: GitHub,
) -> None:
    github.branches = {"main": [MAIN, TAGGED]}
    github.runs = [
        run(1, "main", MAIN, event="schedule"),
        run(2, "main", event="schedule"),
    ]
    admitted = github.gate("admit")
    baseline = (admitted.outputs["branch"], admitted.outputs["baseline"])
    # A merge moves `main` on to a commit whose run fails.
    github.branches = {"main": [NEWER, MAIN, TAGGED]}
    github.runs.append(run(3, "main", NEWER, event="schedule", conclusion="failure"))

    still = github.gate("baseline", *baseline)
    github.runs[0] = run(
        1, "main", MAIN, event="schedule", attempt=2, conclusion="failure"
    )
    rerun = github.gate("baseline", *baseline)

    assert baseline == ("main", MAIN)
    assert still.status == 0, still.printed
    assert rerun.status != 0
    assert "run 101" in rerun.printed


@pytest.mark.parametrize(
    "args",
    [
        pytest.param((), id="none"),
        pytest.param((LINE,), id="no commit"),
        pytest.param((LINE, "HEAD"), id="no commit's name"),
        pytest.param(("release/next", TAGGED), id="no line"),
        pytest.param(("feature", TAGGED), id="another branch"),
    ],
)
def test_a_baseline_not_given_in_full_is_refused(
    github: GitHub, args: tuple[str, ...]
) -> None:
    github.runs = [run(1), run(2, "main", MAIN, event="schedule")]

    said = github.gate("baseline", *args)

    assert said.status != 0
    assert "No baseline given" in said.printed
    assert said.asked == []
