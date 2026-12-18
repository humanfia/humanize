"""publish.yml's gate, `.github/scripts/release-gate.sh`, against a made-up tag and runs.

The gate asks GitHub through `gh api`. A stand-in for `gh` answers from a world each test makes up
and may change between two runs of the gate: the pushed tag, its object and its tagger's account,
each branch's commits, the runs of `full-check.yml`, and the jobs of each run's first attempt. It
passes each answer through the gate's own `--jq`, which `jq` evaluates as `gh` would, and notes
every path it is asked for. A path that holds one of the world's `fails` gets an HTTP error, and one
that holds a key of its `answers` that answer instead. The gate runs in a tree that holds the tagged
commit's release notes, or not.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from enum import Enum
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

#: The tag's object, and the one a tag deleted and pushed again names.
TAG_OBJECT = "5" * 40
RETAGGED = "6" * 40

#: A signature as GitHub's API gives it: at the end of a signed tag's message, and on its own.
SIGNATURE = "-----BEGIN PGP SIGNATURE-----\n\niQIz\n-----END PGP SIGNATURE-----\n"

#: `gh api [--paginate] PATH --jq PROGRAM`, answered from the world in $WORLD.
_STAND_IN = """
import json, os, re, subprocess, sys

world = json.load(open(os.environ["WORLD"]))
args, path, program, fields = sys.argv[2:], "", ".", {}
while args:
    arg = args.pop(0)
    if arg == "--jq":
        program = args.pop(0)
    elif arg in ("-f", "-F"):
        key, _, value = args.pop(0).partition("=")
        fields[key] = value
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
permission = re.fullmatch(r"collaborators/(.+)/permission", route)
tag = world["tag"]
answered = [body for part, body in world["answers"].items() if part in path]
if answered:
    body = answered[0]
elif route == "git/ref/tags/" + tag["pushed"]:
    body = {"ref": "refs/tags/" + tag["pushed"], "object": {"type": tag["kind"], "sha": tag["id"]}}
elif route == "git/tags/" + tag["id"]:
    body = {"tag": tag["tag"], "object": {"type": "commit", "sha": tag["commit"]},
            "message": tag["text"] + (tag["signature"] or ""),
            "verification": {"verified": tag["verified"], "signature": tag["signature"],
                             "reason": "valid" if tag["verified"] else "unsigned"}}
elif path == "graphql" and fields.get("oid") == tag["id"]:
    user = {"login": tag["login"]} if tag["login"] else None
    body = {"data": {"repository": {"object": {"tagger": {"user": user}}}}}
elif permission:
    body = {"permission": tag["permission"] if permission[1] == tag["login"] else "read"}
elif route.startswith("git/matching-refs/heads/"):
    name = route.removeprefix("git/matching-refs/heads/")
    body = [{"ref": "refs/heads/" + branch} for branch in branches if branch.startswith(name)]
elif compare and compare[2] in branches:
    commits = branches[compare[2]]
    below = next((c[c.index(compare[1]) + 1:] for c in branches.values() if compare[1] in c), [])
    body = {"status": "identical" if compare[1] == commits[0] else
            "ahead" if compare[1] in commits else
            "behind" if commits[0] in below else "diverged"}
elif route == "actions/workflows/full-check.yml/runs":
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
    """A run of `full-check.yml` as GitHub lists it, at its newest attempt.

    Its id is 100 + `number`.
    """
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


class NotesAs(Enum):
    """How the tagged commit holds its release notes' path."""

    FILE = "a file"
    DIRECTORY = "a directory"
    LINK = "a link to a file outside the commit"
    LINKED_PARENT = "a file in a directory linked from outside the commit"


@dataclass
class Tag:
    """The pushed tag as GitHub has it, and the release notes its commit holds."""

    #: What its ref names: `tag`, an annotated tag's object, or `commit`, as a lightweight one does.
    kind: str = "tag"
    #: The id of the object its ref names.
    object: str = TAG_OBJECT
    #: The name its object gives; None: the pushed tag's own.
    name: str | None = None
    #: The commit its object names.
    commit: str = TAGGED
    #: Its message before its signature; None: the pushed tag's name and a newline.
    text: str | None = None
    #: Its signature; None: unsigned.
    signature: str | None = SIGNATURE
    verified: bool = True
    #: The account GitHub names as its tagger, and that account's permission on the repository.
    login: str | None = "maintainer"
    permission: str = "admin"
    #: The release notes in the tagged commit; None: none.
    notes: str | None = "Fixes since 0.4.1.\n"
    notes_as: NotesAs = NotesAs.FILE

    def world(self, pushed: str) -> dict[str, Any]:
        """What the stand-in answers about the tag `pushed`."""
        return {
            "pushed": pushed,
            "kind": self.kind,
            "id": self.object,
            "tag": self.name or pushed,
            "commit": self.commit,
            "text": f"{pushed}\n" if self.text is None else self.text,
            "signature": self.signature,
            "verified": self.verified,
            "login": self.login,
            "permission": self.permission,
        }

    def lay_out(self, tree: Path, outside: Path, pushed: str) -> None:
        """Writes the tagged commit's release notes for `pushed` into `tree`, as it holds them."""
        for made in (tree, outside):
            shutil.rmtree(made, ignore_errors=True)
            made.mkdir()
        name = f"{pushed.removeprefix('v')}.md"
        notes, text = tree / ".github/release-notes" / name, self.notes or ""
        match self.notes_as:
            case NotesAs.FILE:
                notes.parent.mkdir(parents=True)
                if self.notes is not None:
                    notes.write_text(text)
            case NotesAs.DIRECTORY:
                notes.mkdir(parents=True)
                (notes / "notes.md").write_text(text)
            case NotesAs.LINK:
                notes.parent.mkdir(parents=True)
                (outside / name).write_text(text)
                notes.symlink_to(outside / name)
            case NotesAs.LINKED_PARENT:
                notes.parent.parent.mkdir()
                (outside / name).write_text(text)
                notes.parent.symlink_to(outside)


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
    tag: Tag = field(default_factory=Tag)

    def gate(self, *args: str, tag: str = TAG) -> Said:
        """Runs the gate with `args`, for `tag` on :data:`TAGGED`, in the world as it is now."""
        binaries = self.home / "bin"
        if not binaries.is_dir():
            binaries.mkdir()
            (binaries / "gh").write_text(f"#!{sys.executable} -I\n{_STAND_IN}")
            (binaries / "gh").chmod(0o755)
        world, outputs, asked, tree, outside = (
            self.home / name
            for name in ("world", "outputs", "asked", "tree", "outside")
        )
        world.write_text(
            json.dumps(
                {
                    "branches": self.branches,
                    "runs": self.runs,
                    "jobs": {str(n): states for n, states in self.jobs.items()},
                    "fails": self.fails,
                    "answers": self.answers,
                    "tag": self.tag.world(tag),
                }
            )
        )
        outputs.write_text("")
        asked.write_text("")
        self.tag.lay_out(tree, outside, tag)
        done = subprocess.run(
            ["bash", str(GATE), *args],
            cwd=tree,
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
    assert "full-check.yml run 101 for the tagged commit" in said.printed
    assert said.outputs == {"branch": LINE, "baseline": TAGGED, "tag": TAG_OBJECT}
    assert not said.asked_main(), said.asked


@pytest.mark.parametrize(
    ("runs", "jobs", "fails", "names"),
    [
        pytest.param([], {}, [], "No full-check.yml run has started", id="no run"),
        pytest.param(
            [run(1, event="workflow_dispatch")],
            {},
            [],
            "No full-check.yml run has started",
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
            "No full-check.yml run has started",
            id="green only on main",
        ),
        pytest.param(
            [run(1, "release/0.3")],
            {},
            [],
            "No full-check.yml run has started",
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
    ("fails", "answers", "names"),
    [
        pytest.param(["matching-refs"], {}, "HTTP 502", id="the branch's lookup fails"),
        pytest.param(
            [],
            {"matching-refs": {}},
            "did not say whether",
            id="the branch's lookup says nothing",
        ),
        pytest.param(
            [],
            {"matching-refs": [dict[str, Any]()]},
            "did not say whether",
            id="the branch's lookup lists no ref",
        ),
        pytest.param(
            [],
            {"matching-refs": [{"ref": None}]},
            "did not say whether",
            id="the branch's lookup lists a null",
        ),
        pytest.param(["compare"], {}, "HTTP 502", id="the comparison fails"),
        pytest.param(
            [], {"compare": {}}, "did not say where", id="the comparison says nothing"
        ),
        pytest.param([], {"/jobs": {"jobs": {}}}, "run 102", id="the jobs are no list"),
    ],
)
def test_a_lookup_that_fails_or_says_nothing_refuses_the_tag(
    github: GitHub, fails: list[str], answers: dict[str, Any], names: str
) -> None:
    # A green push run on the line under a newer first attempt queued there, and `main` green:
    # with the queued run passed over, or `main` standing in, it would pass.
    github.runs = [
        run(1),
        run(2, status="queued", conclusion=None),
        run(90, "main", MAIN, event="schedule"),
        run(91, "main", event="schedule"),
    ]
    github.fails, github.answers = fails, answers

    said = github.gate("admit")

    assert said.status != 0
    assert names in said.printed, said.printed
    # Not taken for a tag off its line either: that tag is deleted, while this gate is rerun.
    assert "does not exist" not in said.printed, said.printed
    assert f"is not on {LINE}" not in said.printed, said.printed
    assert said.outputs == {}
    assert not said.asked_main(), said.asked


@pytest.mark.parametrize(
    ("tag", "branches", "names"),
    [
        pytest.param(
            TAG,
            {"main": [MAIN, TAGGED]},
            f"{LINE} does not exist",
            id="its line has no branch",
        ),
        pytest.param(
            TAG,
            {"main": [MAIN, TAGGED], LINE: [NEWER]},
            f"{TAGGED} is not on {LINE}",
            id="its commit is not on its line's branch",
        ),
        pytest.param(
            TAG,
            {"main": [MAIN, TAGGED, OLDER], LINE: [OLDER]},
            f"{TAGGED} is not on {LINE}",
            id="its line was cut below it",
        ),
        pytest.param(
            TAG,
            {"main": [MAIN, TAGGED], "release/0.40": [TAGGED]},
            f"{LINE} does not exist",
            id="a branch only starts with its line's name",
        ),
        *(
            pytest.param(
                tag,
                {"main": [MAIN, TAGGED], LINE: [TAGGED]},
                f"{tag} is no release tag",
                id=f"it is no release tag: {tag}",
            )
            for tag in (
                *("vnext", "v0.4", "v0.04.2", "v0.4.0-dev.1", "v0.4.0-beta.0"),
                *("v0.4.2-alpha.1", "v0.4.2-beta.1"),
            )
        ),
    ],
)
def test_a_tag_not_on_its_release_branch_is_refused_with_the_reason(
    github: GitHub, tag: str, branches: dict[str, list[str]], names: str
) -> None:
    github.branches = branches
    # The tagged commit passed on `main`, and pushed to the line before it moved on, and so did
    # `main`'s commit: none of it may stand in for a place on the line.
    github.runs = [
        run(1, "main", MAIN, event="schedule"),
        run(2, "main", event="workflow_dispatch"),
        run(3, LINE),
    ]

    said = github.gate("admit", tag=tag)

    assert said.status != 0
    assert names in said.printed, said.printed
    assert said.outputs == {}
    assert not any("actions/" in p for p in said.asked), said.asked
    assert not said.asked_main(), said.asked


@pytest.mark.parametrize(
    ("tag", "branch"),
    [
        pytest.param("v0.4.0-alpha.1", "main", id="an alpha"),
        pytest.param("v0.4.0-alpha.12", "main", id="a later alpha"),
        pytest.param("v0.4.0-beta.1", "main", id="the first beta"),
        pytest.param("v0.4.0-beta.2", LINE, id="a later beta"),
        pytest.param("v0.4.0-rc.1", LINE, id="a release candidate"),
        pytest.param("v0.4.0", LINE, id="X.Y.0"),
        pytest.param("v0.4.2", LINE, id="a patch"),
        pytest.param("v0.4.2-rc.1", LINE, id="a release candidate of a patch"),
    ],
)
def test_a_version_goes_on_main_until_its_first_beta_and_on_its_line_after(
    github: GitHub, tag: str, branch: str
) -> None:
    # The tagged commit passed on both: the branch its version goes on decides.
    github.runs = [run(1, "main", event="schedule"), run(2)]

    said = github.gate("admit", tag=tag)

    assert said.status == 0, said.printed
    assert said.outputs == {"branch": branch, "baseline": TAGGED, "tag": TAG_OBJECT}


@pytest.mark.parametrize(
    ("branches", "runs", "admitted", "names"),
    [
        pytest.param(
            {"main": [MAIN, TAGGED]},
            [run(1, "main", event="schedule")],
            True,
            "run 101",
            id="its nightly run passed",
        ),
        pytest.param(
            {"main": [TAGGED]},
            [run(1, "main", event="workflow_dispatch")],
            True,
            "run 101",
            id="its run by hand passed, on main's tip",
        ),
        pytest.param(
            {"main": [MAIN, TAGGED]},
            [run(1, "main", event="schedule"), run(2, "main", conclusion="failure")],
            False,
            "run 102",
            id="its newest run failed",
        ),
        pytest.param(
            {"main": [MAIN, TAGGED]},
            [run(1, "main", event=None)],
            False,
            "does not say which branch or trigger",
            id="GitHub does not say its run's trigger",
        ),
        pytest.param(
            {"main": [MAIN, TAGGED], LINE: [TAGGED]},
            [run(1)],
            False,
            "No full-check.yml run has started",
            id="it passed only on a release branch",
        ),
        pytest.param(
            {"main": [MAIN], LINE: [TAGGED]},
            [run(1), run(2, "main", event="schedule")],
            False,
            f"{TAGGED} is not on main",
            id="its commit is not on main",
        ),
    ],
)
def test_an_alpha_or_first_beta_rests_on_its_newest_run_on_main(
    github: GitHub,
    branches: dict[str, list[str]],
    runs: list[dict[str, Any]],
    admitted: bool,
    names: str,
) -> None:
    github.branches, github.runs = branches, runs

    said = github.gate("admit", tag="v0.5.0-beta.1")

    assert names in said.printed, said.printed
    assert (said.status == 0) == admitted, said.printed
    if admitted:
        assert said.outputs == {"branch": "main", "baseline": TAGGED, "tag": TAG_OBJECT}
        assert github.gate("baseline", "main", TAGGED).status == 0
    else:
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


@pytest.mark.parametrize(
    "tag",
    [
        pytest.param(Tag(), id="signed with PGP"),
        pytest.param(
            Tag(
                signature="-----BEGIN SSH SIGNATURE-----\nU1NI\n-----END SSH SIGNATURE-----\n"
            ),
            id="signed with SSH",
        ),
        pytest.param(
            Tag(
                signature="-----BEGIN SIGNED MESSAGE-----\nMIAG\n-----END SIGNED MESSAGE-----\n"
            ),
            id="signed with X.509",
        ),
    ],
)
def test_an_administrators_signed_tag_with_notes_is_admitted(
    github: GitHub, tag: Tag
) -> None:
    github.runs, github.tag = [run(1)], tag

    said = github.gate("admit")

    assert said.status == 0, said.printed
    assert said.outputs == {"branch": LINE, "baseline": TAGGED, "tag": TAG_OBJECT}


@pytest.mark.parametrize(
    ("tag", "fails", "names"),
    [
        pytest.param(Tag(kind="commit"), [], "not an annotated tag", id="lightweight"),
        pytest.param(
            Tag(text=f"{TAG}\n\nWhat changed.\n"),
            [],
            "message is not exactly",
            id="a message beyond its name",
        ),
        pytest.param(
            Tag(text=f"{TAG}\n-----BEGIN NOTES-----\nWhat changed.\n"),
            [],
            "message is not exactly",
            id="more of a message behind a signature's marker",
        ),
        pytest.param(
            Tag(text="v0.4.1\n"),
            [],
            "message is not exactly",
            id="another version's message",
        ),
        pytest.param(
            Tag(signature=None, verified=False), [], "does not verify", id="unsigned"
        ),
        pytest.param(
            Tag(verified=False), [], "does not verify", id="a signature not verified"
        ),
        pytest.param(Tag(login=None), [], "names no account", id="a tagger unknown"),
        pytest.param(
            Tag(permission="write"), [], "not admin", id="a tagger not an administrator"
        ),
        pytest.param(
            Tag(commit=OLDER),
            [],
            f"is not {TAG} on",
            id="its object names another commit",
        ),
        pytest.param(
            Tag(name="v0.4.1"), [], f"is not {TAG} on", id="its object is another tag's"
        ),
        pytest.param(Tag(notes=None), [], "holds no", id="no notes"),
        pytest.param(Tag(notes=""), [], "holds no", id="empty notes"),
        pytest.param(
            Tag(notes="x" * 125_001), [], "holds no", id="notes past GitHub's limit"
        ),
        *(
            pytest.param(
                Tag(notes_as=layout), [], "holds no", id=f"notes {layout.value}"
            )
            for layout in NotesAs
            if layout is not NotesAs.FILE
        ),
        pytest.param(Tag(), ["git/ref/tags"], "", id="the tag's lookup fails"),
        pytest.param(Tag(), ["git/tags"], "", id="its object's lookup fails"),
        pytest.param(Tag(), ["graphql"], "", id="its tagger's lookup fails"),
        pytest.param(Tag(), ["/permission"], "", id="the permission's lookup fails"),
    ],
)
def test_a_tag_no_administrator_made_is_refused_before_its_place_or_a_run_is_asked_about(
    github: GitHub, tag: Tag, fails: list[str], names: str
) -> None:
    github.runs, github.tag, github.fails = [run(1)], tag, fails

    said = github.gate("admit")

    assert said.status != 0
    assert names in said.printed, said.printed
    assert said.outputs == {}
    asked = ("matching-refs/", "compare/", "actions/")
    assert not any(part in p for p in said.asked for part in asked), said.asked


def test_the_jobs_that_publish_ask_again_about_the_tag_the_gate_admitted(
    github: GitHub,
) -> None:
    github.runs = [run(1)]
    admitted = github.gate("admit")
    still = github.gate("tag", admitted.outputs["tag"])
    # Deleted and pushed again on the same commit: a tag as good, but not the one admitted.
    github.tag = Tag(object=RETAGGED)
    retagged = github.gate("tag", admitted.outputs["tag"])
    github.tag = Tag(permission="write")
    demoted = github.gate("tag", admitted.outputs["tag"])

    assert (admitted.status, still.status) == (0, 0), still.printed
    assert retagged.status != 0
    assert "the one the gate admitted" in retagged.printed, retagged.printed
    assert demoted.status != 0
    assert not any("actions/" in p for p in still.asked + retagged.asked)


@pytest.mark.parametrize(
    "args",
    [pytest.param((), id="none"), pytest.param(("",), id="empty")],
)
def test_a_tag_object_not_given_in_full_is_refused(
    github: GitHub, args: tuple[str, ...]
) -> None:
    said = github.gate("tag", *args)

    assert said.status != 0
    assert "No tag object given" in said.printed
    assert said.asked == []
