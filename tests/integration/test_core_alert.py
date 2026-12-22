"""_alert.yml's step, `.github/scripts/alert.sh`, against made-up `full-check.yml` runs on `main`.

The step asks GitHub through `gh api`. A stand-in for `gh` answers from a world each test makes
up: the runs of `full-check.yml` on `main`, newest first, the jobs of each run's first attempt and
the annotations of each job, and the repository's issues with their comments. It passes each answer
through the step's own `--jq`, which `jq` evaluates as `gh` would, makes each post the step makes
on the world, and notes it. Once its failed jobs are rerun, a run reads as before as many times
as the world's `confirms` says, then shows its next attempt; never if that is None. A `rerun`
someone else asked for, of a run by its id, does the same. A list holds only its first page
unless asked for with `--paginate`. A request whose method and path one of the world's `fails`
finds, a regular expression, gets an HTTP error. A stand-in for `sleep` notes each wait and
returns at once.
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

#: The step, in the repository `hmz/tests/` is in.
STEP = Path(__file__).resolve().parents[2] / ".github/scripts/alert.sh"

#: The repository, the issue's title, and who opens the issue: the workflow's own token.
REPOSITORY = "humanfia/humanize"
TITLE = "main is red: full-check.yml did not pass"
BOT = "github-actions[bot]"

#: The newest run on `main`, and the commit it ran on.
RUN = 12345678901
SHA = "0123456789abcdef0123456789abcdef01234567"

#: What GitHub says of a job no runner took, and of one cancelled by hand or by a newer run.
NO_RUNNER = (
    "The job was not acquired by Runner of type hosted even after multiple attempts"
)
BY_HAND = "The run was canceled by @someone."
BY_NEWER = "Canceling since a higher priority waiting request for full-check-refs/heads/main exists"

#: Full run 49885961088 on `main`, whose first attempt failed as two macOS jobs that no runner took
#: were cancelled: its jobs, and what GitHub annotated those two with.
ACCEPTANCE = 49885961088
ACCEPTANCE_SHA = "4dcb6bbfb970600124cc1a9b8ed7b1b312cdd5c9"
ACCEPTANCE_JOBS = [
    {
        "id": number,
        "name": name,
        "status": "completed",
        "conclusion": conclusion,
        "runner_id": runner,
        "runner_name": f"GitHub Actions {runner}" if runner else "",
    }
    for number, name, conclusion, runner in [
        (153733876619, "suite / plan", "success", 1000067708),
        (153734070676, "suite / js", "success", 1000067713),
        (153734070818, "suite / static", "success", 1000067714),
        (153734070839, "suite / vendor", "success", 1000067715),
        (153734070852, "suite / coganchor (ubuntu-latest)", "success", 1000067717),
        (153734070907, "suite / coganchor (macos-latest)", "success", 1000067718),
        (153734071063, "suite / desktop", "cancelled", 0),
        (153734071078, "suite / landlock (5.15, ABI 1)", "success", 1000067719),
        (153734071161, "suite / landlock (6.10, ABI 5)", "success", 1000067720),
        (153734071185, "suite / desktop-windows", "success", 1000067721),
        (153734071208, "suite / landlock (6.8, ABI 4)", "success", 1000067723),
        (153734071238, "suite / landlock (6.12, ABI 6)", "success", 1000067722),
        (153734071376, "suite / tests (macos-latest, agents)", "cancelled", 0),
        (
            153734071430,
            "suite / tests (ubuntu-latest, anchor daemon)",
            "success",
            1000067724,
        ),
        (153734071434, "suite / tests (macos-latest, tui)", "success", 1000067731),
        (153734071458, "suite / tests (ubuntu-latest, tui)", "success", 1000067730),
        (153734071489, "suite / tests (ubuntu-latest, agents)", "success", 1000067729),
        (
            153734071517,
            "suite / tests (macos-latest, unit core reach web)",
            "success",
            1000067766,
        ),
        (
            153734071581,
            "suite / tests (macos-latest, anchor daemon)",
            "success",
            1000067757,
        ),
        (
            153734071611,
            "suite / tests (ubuntu-latest, unit core reach web)",
            "success",
            1000067726,
        ),
    ]
]
ACCEPTANCE_ANNOTATIONS = {
    job: [
        {"annotation_level": "failure", "message": NO_RUNNER},
        {
            "annotation_level": "notice",
            "message": "Due to capacity constraints, jobs targeting macOS arm64 runners"
            " may experience longer queue times.",
        },
    ]
    for job in (153734071063, 153734071376)
}

#: `gh api [--paginate] [--silent] [-X METHOD] PATH [-f NAME=VALUE]... [--jq PROGRAM]`, answered
#: from the world in $WORLD, which a post changes. Each post is noted in $POSTED.
_STAND_IN = """
import json, os, re, subprocess, sys

world = json.load(open(os.environ["WORLD"]))
args = sys.argv[1:]
if args[:1] != ["api"]:
    sys.exit("the stand-in answers gh api alone, not gh " + " ".join(args))
args, method, path, program, fields, paginate = args[1:], "", "", ".", {}, False
while args:
    arg = args.pop(0)
    if arg == "--jq":
        program = args.pop(0)
    elif arg == "-X":
        method = args.pop(0)
    elif arg == "-f":
        name, _, value = args.pop(0).partition("=")
        fields[name] = value
    elif arg == "--paginate":
        paginate = True
    elif arg != "--silent":
        path = arg
method = method or ("POST" if fields else "GET")
if any(re.search(failing, method + " " + path) for failing in world["fails"]):
    sys.exit("gh: Server Error (HTTP 502)")
route, _, query = path.removeprefix("repos/" + os.environ["GITHUB_REPOSITORY"] + "/").partition("?")
asks = dict(pair.split("=", 1) for pair in query.split("&") if pair)
issues = {str(issue["number"]): issue for issue in world["issues"]}
runs = {str(run["id"]): run for run in world["runs"]}
parts = route.split("/")
ran = parts[:2] == ["actions", "runs"] and len(parts) > 2 and parts[2] in runs
listed = parts[0] == "issues" and len(parts) > 1 and parts[1] in issues
shown = lambda issue: {k: v for k, v in issue.items() if k != "comments"}
bot = {"login": "github-actions[bot]"}
if (method, route) == ("GET", "actions/workflows/full-check.yml/runs"):
    runs = world["runs"] if asks.get("branch") == "main" else []
    body = {"total_count": len(runs), "workflow_runs": runs[: int(asks.get("per_page", 30))]}
elif method == "GET" and ran and len(parts) == 3:
    if (world["rerun"] or {}).get("id") == parts[2]:
        if world["rerun"]["after"]:
            world["rerun"]["after"] -= 1
        else:
            world["rerun"] = None
            shown_run = runs[parts[2]]
            shown_run.update(run_attempt=shown_run["run_attempt"] + 1, status="queued",
                             conclusion=None)
        json.dump(world, open(os.environ["WORLD"], "w"))
    body = runs[parts[2]]
elif method == "GET" and ran and len(parts) == 6 and parts[3] == "attempts" and parts[5] == "jobs":
    jobs = world["jobs"].get(parts[2], [])
    page = jobs if paginate else jobs[: int(asks.get("per_page", 30))]
    body = {"total_count": len(jobs), "jobs": page}
elif method == "GET" and parts[0] == "check-runs" and parts[2:] == ["annotations"]:
    body = world["annotations"].get(parts[1], [])
elif method == "POST" and ran and parts[3:] == ["rerun-failed-jobs"]:
    if world["confirms"] is not None:
        world["rerun"] = {"id": parts[2], "after": world["confirms"]}
elif (method, route) == ("GET", "issues"):
    body = [shown(i) for i in world["issues"] if i["state"] == asks.get("state", "open")]
elif method == "GET" and listed and len(parts) == 2:
    body = shown(issues[parts[1]])
elif method == "GET" and listed and parts[2:] == ["comments"]:
    body = issues[parts[1]]["comments"]
elif (method, route) == ("POST", "issues"):
    number = 1 + max((issue["number"] for issue in world["issues"]), default=0)
    world["issues"].append({"number": number, "title": fields["title"], "body": fields["body"],
                            "user": bot, "state": "open", "comments": []})
elif method == "POST" and listed and parts[2:] == ["comments"]:
    issues[parts[1]]["comments"].append({"user": bot, "body": fields["body"]})
elif method == "PATCH" and listed and len(parts) == 2:
    issues[parts[1]].update(fields)
else:
    sys.exit("gh: Not Found (HTTP 404): the stand-in has no answer for " + method + " " + path)
if method != "GET":
    with open(os.environ["POSTED"], "a") as posted:
        posted.write(json.dumps([method, route, fields]) + "\\n")
    json.dump(world, open(os.environ["WORLD"], "w"))
    sys.exit(0)
if isinstance(body, list) and not paginate:
    body = body[: int(asks.get("per_page", 30))]
said = subprocess.run(["jq", "-r", program], input=json.dumps(body), text=True, capture_output=True)
sys.stdout.write(said.stdout)
sys.stderr.write(said.stderr)
sys.exit(said.returncode)
"""


def run(
    conclusion: str | None, *, status: str = "completed", **fields: Any
) -> dict[str, Any]:
    """The newest run of `full-check.yml` on `main` as GitHub lists it, at its newest attempt."""
    return {
        "id": RUN,
        "run_attempt": 1,
        "head_branch": "main",
        "head_sha": SHA,
        "event": "schedule",
        "status": status,
        "conclusion": conclusion,
        **fields,
    }


def red(
    conclusion: str,
    *,
    attempt: int = 1,
    number: int = RUN,
    sha: str = SHA,
    event: str = "schedule",
    subject: str = "",
    jobs_summary: str = "0 passed, 0 failed, 0 cancelled, 0 skipped",
    unsuccessful: str = "",
) -> str:
    """What the issue says first, and each comment after, of run `number` ended so."""
    commit_line = (
        f"- **Commit**: [`{sha[:7]}`](https://github.com/{REPOSITORY}/commit/{sha})"
    )
    if subject:
        commit_line += f" — `{subject}`"
    lines = [
        (
            f"The newest `full-check.yml` run on `main` ended with **{conclusion}**"
            f" (run {number} attempt {attempt})."
        ),
        "",
        f"- **Run**: https://github.com/{REPOSITORY}/actions/runs/{number}",
        commit_line,
    ]
    if event:
        lines.append(f"- **Trigger**: `{event}`")
    lines.append(f"- **Jobs**: {jobs_summary}")
    if unsuccessful:
        lines.extend(["", "### Unsuccessful jobs", "", unsuccessful])
    lines.extend(
        [
            "",
            "This issue is closed once the newest `full-check.yml` run on `main` passes.",
        ]
    )
    return "\n".join(lines)


def passed(attempt: int) -> str:
    """What the step says on the open issue as it closes it, for run :data:`RUN` passing."""
    return (
        f"The newest `full-check.yml` run on `main`, on commit"
        f" [`{SHA[:7]}`](https://github.com/{REPOSITORY}/commit/{SHA}), passed"
        f" (run {RUN} attempt {attempt}): https://github.com/{REPOSITORY}/actions/runs/{RUN}"
    )


def issue(
    number: int, body: str, *, by: str = BOT, state: str = "open"
) -> dict[str, Any]:
    """An issue under the step's title, with no comment yet."""
    return {
        "number": number,
        "title": TITLE,
        "body": body,
        "user": {"login": by},
        "state": state,
        "comments": [],
    }


#: What the step posts: the method, the path under the repository, and the fields.
Post = tuple[str, str, dict[str, str]]


@dataclass(frozen=True)
class Said:
    """What the step did: its status, what it printed and posted, its summary, and its waits."""

    status: int
    printed: str
    posted: list[Post]
    summary: str
    slept: list[str]


@dataclass
class GitHub:
    """The world the stand-in answers from, which the step's posts change."""

    home: Path
    runs: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    issues: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    jobs: dict[int, list[dict[str, Any]]] = field(
        default_factory=dict[int, list[dict[str, Any]]]
    )
    annotations: dict[int, list[dict[str, Any]]] = field(
        default_factory=dict[int, list[dict[str, Any]]]
    )
    confirms: int | None = 0
    rerun: tuple[int, int] | None = None
    fails: list[str] = field(default_factory=list[str])

    def alert(self) -> Said:
        """Runs the step once, as a run of `full-check.yml` on `main` ending would."""
        binaries = self.home / "bin"
        if not binaries.is_dir():
            binaries.mkdir()
            (binaries / "gh").write_text(f"#!{sys.executable} -I\n{_STAND_IN}")
            (binaries / "sleep").write_text('#!/bin/sh\necho "$@" >> "$SLEPT"\n')
            for stand_in in ("gh", "sleep"):
                (binaries / stand_in).chmod(0o755)
        world, posted, summary, slept = (
            self.home / name for name in ("world", "posted", "summary", "slept")
        )
        world.write_text(
            json.dumps(
                {
                    "runs": self.runs,
                    "issues": self.issues,
                    "jobs": {str(n): jobs for n, jobs in self.jobs.items()},
                    "annotations": {str(n): a for n, a in self.annotations.items()},
                    "confirms": self.confirms,
                    "rerun": self.rerun
                    and {"id": str(self.rerun[0]), "after": self.rerun[1]},
                    "fails": self.fails,
                }
            )
        )
        posted.write_text("")
        summary.write_text("")
        slept.write_text("")
        done = subprocess.run(
            ["bash", str(STEP)],
            env={
                **os.environ,
                "PATH": f"{binaries}{os.pathsep}{os.environ['PATH']}",
                "GH_TOKEN": "stand-in",
                "GITHUB_REPOSITORY": REPOSITORY,
                "GITHUB_STEP_SUMMARY": str(summary),
                "WORLD": str(world),
                "POSTED": str(posted),
                "SLEPT": str(slept),
            },
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
        after = json.loads(world.read_text())
        self.runs, self.issues = after["runs"], after["issues"]
        return Said(
            done.returncode,
            done.stdout + done.stderr,
            [tuple(json.loads(line)) for line in posted.read_text().splitlines()],
            summary.read_text(),
            slept.read_text().split(),
        )


@pytest.fixture
def github(tmp_path: Path) -> GitHub:
    """No run yet, and no issue."""
    return GitHub(tmp_path)


@pytest.mark.parametrize(
    "runs",
    [
        pytest.param([], id="no run on main yet"),
        pytest.param(
            [run(None, status="queued"), run("failure", id=RUN - 1)],
            id="the newest waits its turn, an older one failed",
        ),
        pytest.param([run(None, status="in_progress")], id="the newest is running"),
        pytest.param(
            [run(None, status="queued", run_attempt=2)], id="the newest is rerun"
        ),
        *(
            pytest.param([run(conclusion)], id=f"the newest ended {conclusion}")
            for conclusion in ("skipped", "neutral", "action_required", "stale")
        ),
    ],
)
def test_nothing_is_posted_until_the_newest_run_on_main_ends_red_or_passes(
    github: GitHub, runs: list[dict[str, Any]]
) -> None:
    # A red end would comment on the open issue, and a pass close it.
    github.issues = [issue(1, red("failure", number=RUN - 2))]
    github.runs = runs

    said = github.alert()

    assert said.status == 0, said.printed
    assert said.posted == []


@pytest.mark.parametrize(
    "conclusion", ["failure", "cancelled", "timed_out", "startup_failure"]
)
def test_a_red_end_opens_the_issue_with_exactly_the_template(
    github: GitHub, conclusion: str
) -> None:
    # Neither an issue a person opened under the title nor a closed one is the open issue.
    github.issues = [
        issue(1, "Seen on my fork too.", by="someone"),
        issue(2, red("failure", number=RUN - 2), state="closed"),
    ]
    github.runs = [run(conclusion), run("success", id=RUN - 1)]

    said = github.alert()

    assert said.status == 0, said.printed
    assert said.posted == [
        ("POST", "issues", {"title": TITLE, "body": red(conclusion)})
    ]


def test_a_pass_closes_the_open_issue_with_exactly_the_template(github: GitHub) -> None:
    github.issues = [
        issue(1, "Seen on my fork too.", by="someone"),
        issue(2, red("failure")),
    ]
    github.runs = [run("success", run_attempt=2)]

    said = github.alert()
    again = github.alert()

    assert said.status == 0, said.printed
    assert said.posted == [
        ("POST", "issues/2/comments", {"body": passed(2)}),
        ("PATCH", "issues/2", {"state": "closed"}),
    ]
    assert (again.status, again.posted) == (0, [])


def test_an_attempt_is_told_once_however_many_alerts_look_at_it(github: GitHub) -> None:
    github.runs = [run("failure")]
    opened = github.alert()
    again = github.alert()
    # Its rerun fails too. Someone names that attempt on the issue first: only what the
    # workflow posted counts.
    github.runs = [run("failure", run_attempt=2)]
    github.issues[0]["comments"].append(
        {"user": {"login": "someone"}, "body": f"Rerun: (run {RUN} attempt 2)"}
    )
    rerun = github.alert()
    rerun_again = github.alert()
    # The next run fails at its first attempt, an attempt of its own.
    github.runs = [run("failure", id=RUN + 1)]
    newer = github.alert()
    newer_again = github.alert()

    assert opened.posted == [
        ("POST", "issues", {"title": TITLE, "body": red("failure")})
    ]
    assert again.posted == []
    assert rerun.posted == [
        ("POST", "issues/1/comments", {"body": red("failure", attempt=2)})
    ]
    assert rerun_again.posted == []
    assert newer.posted == [
        ("POST", "issues/1/comments", {"body": red("failure", number=RUN + 1)})
    ]
    assert newer_again.posted == []
    saids = (opened, again, rerun, rerun_again, newer, newer_again)
    assert {said.status for said in saids} == {0}


def test_the_open_issue_and_its_posts_are_read_past_their_first_page(
    github: GitHub,
) -> None:
    # A hundred issues come before the workflow's own, which told this attempt in its hundred
    # and first comment.
    own = issue(101, red("failure", number=RUN - 101))
    own["comments"] = [
        {"user": {"login": BOT}, "body": red("failure", number=RUN - 100 + n)}
        for n in range(100)
    ] + [{"user": {"login": BOT}, "body": red("failure")}]
    github.issues = [
        issue(n, "Seen on my fork too.", by="someone") for n in range(1, 101)
    ] + [own]
    github.runs = [run("failure")]

    said = github.alert()

    assert (said.status, said.posted) == (0, []), said.printed


def test_a_pass_whose_close_failed_closes_without_telling_it_again(
    github: GitHub,
) -> None:
    github.issues = [issue(1, red("failure"))]
    github.runs = [run("success", run_attempt=2)]
    github.fails = [r"^PATCH "]
    failed = github.alert()
    github.fails = []
    retried = github.alert()

    assert failed.status != 0
    assert failed.posted == [("POST", "issues/1/comments", {"body": passed(2)})]
    assert retried.status == 0, retried.printed
    assert retried.posted == [("PATCH", "issues/1", {"state": "closed"})]


@pytest.mark.parametrize(
    "fields",
    [
        pytest.param({"id": f"{RUN}x"}, id="an id with more than digits"),
        pytest.param({"id": None}, id="no id"),
        pytest.param({"run_attempt": 0}, id="attempt 0"),
        pytest.param({"head_sha": SHA[:12]}, id="a short sha"),
        pytest.param({"head_sha": f"{SHA}\n"}, id="a sha and a newline"),
        pytest.param({"head_sha": f"{SHA[:20]}\0{SHA[20:]}"}, id="a sha with a NUL"),
    ],
)
@pytest.mark.parametrize("conclusion", ["failure", "success"])
def test_a_field_not_of_its_form_posts_nothing_and_fails(
    github: GitHub, fields: dict[str, Any], conclusion: str
) -> None:
    # A red end would comment on the open issue, and a pass close it.
    github.issues = [issue(1, red("failure", number=RUN - 2))]
    github.runs = [run(conclusion, **fields)]

    said = github.alert()

    assert said.status != 0
    assert "nothing is posted" in said.printed, said.printed
    assert said.posted == []


@pytest.mark.parametrize(
    "conclusion", ["failed", "Failure", "failure\n", "success\n", None]
)
def test_a_conclusion_outside_githubs_set_posts_nothing_and_fails(
    github: GitHub, conclusion: str | None
) -> None:
    github.issues = [issue(1, red("failure", number=RUN - 2))]
    github.runs = [run(conclusion)]

    said = github.alert()

    assert said.status != 0
    assert "nothing is posted" in said.printed, said.printed
    assert said.posted == []


@pytest.mark.parametrize(
    "fails",
    [
        pytest.param([r"^GET .*/runs\?"], id="the runs"),
        pytest.param([r"^GET .*/issues\?"], id="the open issues"),
        pytest.param([r"^GET .*/issues/1$"], id="the issue's first post"),
        pytest.param([r"^GET .*/comments\?"], id="the issue's comments"),
    ],
)
def test_a_lookup_that_fails_posts_nothing_and_fails(
    github: GitHub, fails: list[str]
) -> None:
    # Read, the open issue gets a comment; unread, a second issue or a second comment could.
    github.issues = [issue(1, red("failure", number=RUN - 2))]
    github.runs = [run("failure")]
    github.fails = fails

    said = github.alert()

    assert said.status != 0
    assert said.posted == []


def job(
    number: int, *, conclusion: str = "cancelled", runner: int = 0, **fields: Any
) -> dict[str, Any]:
    """A job of a run's first attempt as GitHub lists it; no runner took it if `runner` is 0."""
    return {
        "id": number,
        "name": f"suite / job {number}",
        "status": "completed",
        "conclusion": conclusion,
        "runner_id": runner,
        "runner_name": f"GitHub Actions {runner}" if runner else "",
        **fields,
    }


def rerun_note(*, number: int = RUN, sha: str = SHA) -> str:
    """What the step notes in its job's summary as it reruns run `number`, which failed."""
    return (
        "No runner took the jobs that did not pass in the first attempt of the newest"
        f" full-check.yml run on main, on commit {sha}, which ended with the conclusion"
        f" failure (run {number} attempt 1): they are rerun, as attempt 2:"
        f" https://github.com/{REPOSITORY}/actions/runs/{number}\n"
    )


def failure(*messages: str) -> list[dict[str, Any]]:
    """A job's annotations, each a failure."""
    return [{"annotation_level": "failure", "message": m} for m in messages]


def test_a_first_attempt_no_runner_took_is_rerun_once_with_nothing_posted(
    github: GitHub,
) -> None:
    # An open issue for an earlier run, which the rerun leaves alone.
    github.issues = [issue(1, red("failure", number=RUN - 2))]
    github.runs = [run("failure", id=ACCEPTANCE, head_sha=ACCEPTANCE_SHA, event="push")]
    github.jobs = {ACCEPTANCE: ACCEPTANCE_JOBS}
    github.annotations = ACCEPTANCE_ANNOTATIONS

    rerun = github.alert()
    waiting = github.alert()
    # Its second attempt fails too: told, not rerun.
    github.runs[0].update(status="completed", conclusion="failure")
    told = github.alert()

    assert rerun.status == 0, rerun.printed
    assert rerun.posted == [
        ("POST", f"actions/runs/{ACCEPTANCE}/rerun-failed-jobs", {})
    ]
    assert rerun.summary == rerun_note(number=ACCEPTANCE, sha=ACCEPTANCE_SHA)
    assert (waiting.status, waiting.posted, waiting.summary) == (0, [], "")
    assert told.posted[0][0] == "POST"
    assert told.posted[0][1] == "issues/1/comments"
    told_body = told.posted[0][2]["body"]
    assert f"(run {ACCEPTANCE} attempt 2)" in told_body
    assert "18 passed, 0 failed, 2 cancelled, 0 skipped" in told_body
    assert "suite / desktop" in told_body
    assert "suite / tests (macos-latest, agents)" in told_body
    assert "no runner acquired" in told_body
    assert (told.status, told.summary) == (0, "")


@pytest.mark.parametrize(
    ("jobs", "annotations", "fails", "attempt"),
    [
        pytest.param(
            [job(1), job(2, conclusion="failure", runner=7)],
            {1: failure(NO_RUNNER), 2: failure("Process completed with exit code 1.")},
            [],
            1,
            id="one no runner took, one that failed",
        ),
        pytest.param([job(1)], {1: failure(BY_HAND)}, [], 1, id="cancelled by hand"),
        pytest.param(
            [job(1)], {1: failure(BY_NEWER)}, [], 1, id="cancelled by a newer run"
        ),
        pytest.param(
            [job(1), job(2)],
            {1: failure(NO_RUNNER), 2: failure(BY_HAND)},
            [],
            1,
            id="one no runner took, one cancelled by hand",
        ),
        pytest.param([job(1)], {}, [], 1, id="no runner, and no word why"),
        pytest.param(
            [job(1)],
            {1: failure(NO_RUNNER, BY_HAND)},
            [],
            1,
            id="no runner, and cancelled by hand besides",
        ),
        pytest.param(
            [job(1, runner=7)],
            {1: failure(NO_RUNNER)},
            [],
            1,
            id="said not acquired, though a runner took it",
        ),
        pytest.param(
            [job(1, runner_id=7)],
            {1: failure(NO_RUNNER)},
            [],
            1,
            id="a runner's id without its name",
        ),
        pytest.param(
            [job(1, runner_name="GitHub Actions 7")],
            {1: failure(NO_RUNNER)},
            [],
            1,
            id="a runner's name without its id",
        ),
        pytest.param(
            [
                job(1),
                *(job(n, conclusion="success", runner=n) for n in range(2, 101)),
                job(101, conclusion="failure", runner=7),
            ],
            {
                1: failure(NO_RUNNER),
                101: failure("Process completed with exit code 1."),
            },
            [],
            1,
            id="a job that failed, past the first page",
        ),
        pytest.param(
            [job(1)],
            {
                1: [
                    *failure(NO_RUNNER),
                    *({"annotation_level": "notice", "message": "A notice."},) * 99,
                    *failure("Process completed with exit code 1."),
                ]
            },
            [],
            1,
            id="another failure, past the first page of annotations",
        ),
        pytest.param([], {}, [], 1, id="no job"),
        pytest.param(
            [job(1)], {1: failure(NO_RUNNER)}, [r"^GET .*/jobs\?"], 1, id="jobs unread"
        ),
        pytest.param(
            [job(1)],
            {1: failure(NO_RUNNER)},
            [r"^GET .*/annotations\?"],
            1,
            id="annotations unread",
        ),
        pytest.param([job(1)], {1: failure(NO_RUNNER)}, [], 2, id="a second attempt"),
    ],
)
def test_only_a_first_attempt_no_runner_took_is_rerun(
    github: GitHub,
    jobs: list[dict[str, Any]],
    annotations: dict[int, list[dict[str, Any]]],
    fails: list[str],
    attempt: int,
) -> None:
    github.runs = [run("failure", run_attempt=attempt)]
    github.jobs, github.annotations, github.fails = {RUN: jobs}, annotations, fails

    said = github.alert()

    assert said.status == 0, said.printed
    assert len(said.posted) == 1
    assert said.posted[0][0] == "POST"
    assert said.posted[0][1] == "issues"
    assert said.posted[0][2]["title"] == TITLE
    assert f"(run {RUN} attempt {attempt})" in said.posted[0][2]["body"]
    assert said.summary == ""


@pytest.mark.parametrize(
    ("confirms", "rerun", "fails", "reran", "slept"),
    [
        pytest.param(
            0,
            (RUN, 0),
            [r"^POST .*/rerun-failed-jobs$"],
            [],
            [],
            id="refused, as someone reruns it by hand",
        ),
        pytest.param(
            None,
            None,
            [],
            [("POST", f"actions/runs/{RUN}/rerun-failed-jobs", dict[str, str]())],
            ["2"] * 4,
            id="no second attempt",
        ),
    ],
)
def test_a_rerun_not_made_or_not_confirmed_is_told_in_the_issue(
    github: GitHub,
    confirms: int | None,
    rerun: tuple[int, int] | None,
    fails: list[str],
    reran: list[Post],
    slept: list[str],
) -> None:
    github.runs = [run("failure")]
    github.jobs, github.annotations = {RUN: [job(1)]}, {1: failure(NO_RUNNER)}
    github.confirms, github.rerun, github.fails = confirms, rerun, fails

    said = github.alert()

    assert said.status == 0, said.printed
    assert said.posted[:-1] == reran
    assert said.posted[-1][0] == "POST"
    assert said.posted[-1][1] == "issues"
    assert said.posted[-1][2]["title"] == TITLE
    assert f"(run {RUN} attempt 1)" in said.posted[-1][2]["body"]
    assert "no runner acquired" in said.posted[-1][2]["body"]
    assert (said.summary, said.slept) == ("", slept)


@pytest.mark.parametrize(
    ("jobs", "confirms", "slept"),
    [
        pytest.param([job(1, conclusion="failure")], 0, [], id="a job that failed"),
        pytest.param(
            [job(1)], 2, ["2", "2"], id="its second attempt shown on the third look"
        ),
    ],
)
def test_a_first_attempt_no_runner_took_is_rerun(
    github: GitHub, jobs: list[dict[str, Any]], confirms: int, slept: list[str]
) -> None:
    github.runs = [run("failure")]
    github.jobs, github.annotations = {RUN: jobs}, {1: failure(NO_RUNNER)}
    github.confirms = confirms

    said = github.alert()

    assert said.status == 0, said.printed
    assert said.posted == [("POST", f"actions/runs/{RUN}/rerun-failed-jobs", {})]
    assert (said.summary, said.slept) == (rerun_note(), slept)


def test_an_attempt_told_already_is_not_rerun(github: GitHub) -> None:
    github.issues = [issue(1, red("failure"))]
    github.runs = [run("failure")]
    github.jobs, github.annotations = {RUN: [job(1)]}, {1: failure(NO_RUNNER)}

    said = github.alert()

    assert (said.status, said.posted, said.summary) == (0, [], ""), said.printed


def test_red_issue_lists_unsuccessful_jobs_steps_and_failure_annotations(
    github: GitHub,
) -> None:
    github.runs = [
        run(
            "failure",
            event="workflow_dispatch",
            head_commit={"message": "fix(core): tighten rpc timeout\n\nLonger body."},
        )
    ]
    github.jobs = {
        RUN: [
            job(10, conclusion="success", runner=1, name="suite / static"),
            job(11, conclusion="skipped", runner=0, name="suite / desktop"),
            job(
                12,
                conclusion="failure",
                runner=2,
                name="suite / tests (macos-latest, tui)",
                steps=[
                    {"name": "uv sync", "conclusion": "success"},
                    {
                        "name": "pytest, a package or a topic at a time",
                        "conclusion": "failure",
                    },
                ],
            ),
            job(
                13,
                conclusion="cancelled",
                runner=0,
                name="suite / coganchor (macos-latest)",
            ),
        ]
    }
    github.annotations = {
        12: [
            {
                "annotation_level": "failure",
                "message": "Process completed with exit code 1.",
            },
            {
                "annotation_level": "failure",
                "path": "tests/integration/test_tui_themes.py",
                "start_line": 42,
                "message": "AssertionError: theme preset mismatch",
            },
            {
                "annotation_level": "failure",
                "path": ".github",
                "start_line": 1,
                "message": "second failure",
            },
            {"annotation_level": "failure", "message": "third failure"},
            {"annotation_level": "failure", "message": "fourth failure (capped)"},
            {"annotation_level": "warning", "message": "ignored warning"},
        ],
        13: failure(NO_RUNNER),
    }

    said = github.alert()

    assert said.status == 0, said.printed
    assert len(said.posted) == 1
    body = said.posted[0][2]["body"]
    assert f"- **Run**: https://github.com/{REPOSITORY}/actions/runs/{RUN}" in body
    assert (
        f"- **Commit**: [`{SHA[:7]}`](https://github.com/{REPOSITORY}/commit/{SHA})"
        " — `fix(core): tighten rpc timeout`"
    ) in body
    assert "- **Trigger**: `workflow_dispatch`" in body
    assert "- **Jobs**: 1 passed, 1 failed, 1 cancelled, 1 skipped" in body
    assert (
        f"- [`suite / tests (macos-latest, tui)`]"
        f"(https://github.com/{REPOSITORY}/actions/runs/{RUN}/job/12)"
        " (`failure`) — failed step: `pytest, a package or a topic at a time`"
    ) in body
    assert (
        "  - `tests/integration/test_tui_themes.py:42`: `AssertionError: theme preset mismatch`"
        in body
    )
    assert "  - `second failure`" in body
    assert "  - `third failure`" in body
    assert "fourth failure" not in body
    assert "Process completed with exit code 1." not in body
    assert "ignored warning" not in body
    assert (
        f"- [`suite / coganchor (macos-latest)`]"
        f"(https://github.com/{REPOSITORY}/actions/runs/{RUN}/job/13)"
        " (`cancelled`, no runner acquired)"
    ) in body


def test_red_issue_sanitizes_untrusted_text_and_caps_jobs(github: GitHub) -> None:
    github.runs = [
        run(
            "failure",
            head_commit={"message": "fix: ping @alice and `rm -rf`"},
        )
    ]
    github.jobs = {
        RUN: [
            job(
                100 + idx,
                conclusion="failure",
                runner=idx + 1,
                name=f"job [#{idx}] @bob `cmd`",
            )
            for idx in range(12)
        ]
    }
    long_msg = "line1\nline2\t@charlie `evil` " + ("x" * 250)
    github.annotations = {100: failure(long_msg)}

    said = github.alert()

    assert said.status == 0, said.printed
    body = said.posted[0][2]["body"]
    assert "@alice" not in body
    assert "@bob" not in body
    assert "@charlie" not in body
    assert "`fix: ping @ alice and 'rm -rf'`" in body
    assert "[`job (#0) @ bob 'cmd'`]" in body
    assert "line1 line2 @ charlie 'evil' " in body
    assert "..." in body
    assert "- _...and 2 more unsuccessful jobs._" in body


def test_red_issue_degrades_gracefully_when_job_or_annotation_lookup_fails(
    github: GitHub,
) -> None:
    github.runs = [run("failure")]
    github.fails = [r"^GET .*/jobs\?"]

    said = github.alert()

    assert said.status == 0, said.printed
    assert len(said.posted) == 1
    body = said.posted[0][2]["body"]
    assert "- **Jobs**: _Could not fetch job details from GitHub API._" in body
    assert f"(run {RUN} attempt 1)" in body
