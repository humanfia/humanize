"""alert.yml's step, `.github/scripts/alert.sh`, against made-up runs of `check.yml` on `main`.

The step asks GitHub through `gh api`. A stand-in for `gh` answers from a world each test makes
up: the runs of `check.yml` on `main`, newest first, and the repository's issues with their
comments. It passes each answer through the step's own `--jq`, which `jq` evaluates as `gh`
would, makes each post the step makes on the world, and notes it. A list holds only its first
page unless asked for with `--paginate`. A request whose method and path one of the world's
`fails` finds, a regular expression, gets an HTTP error.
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
STEP = Path(__file__).resolve().parents[3] / ".github/scripts/alert.sh"

#: The repository, the issue's title, and who opens the issue: the workflow's own token.
REPOSITORY = "humanfia/humanize"
TITLE = "main is red: check.yml did not pass"
BOT = "github-actions[bot]"

#: The newest run on `main`, and the commit it ran on.
RUN = 12345678901
SHA = "0123456789abcdef0123456789abcdef01234567"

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
parts = route.split("/")
listed = parts[0] == "issues" and len(parts) > 1 and parts[1] in issues
shown = lambda issue: {k: v for k, v in issue.items() if k != "comments"}
bot = {"login": "github-actions[bot]"}
if (method, route) == ("GET", "actions/workflows/check.yml/runs"):
    runs = world["runs"] if asks.get("branch") == "main" else []
    body = {"total_count": len(runs), "workflow_runs": runs[: int(asks.get("per_page", 30))]}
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
    """The newest run of `check.yml` on `main` as GitHub lists it, at its newest attempt."""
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


def red(conclusion: str, *, attempt: int = 1, number: int = RUN) -> str:
    """What the issue says first, and each comment after, of run `number` ended so."""
    return (
        f"The newest check.yml run on main, on commit {SHA}, ended with the conclusion"
        f" {conclusion} (run {number} attempt {attempt}):"
        f" https://github.com/{REPOSITORY}/actions/runs/{number}\n\n"
        "Which jobs did not pass, and why, is on the run's page, where a job that no"
        " runner took can be rerun. This issue is closed once the newest check.yml run"
        " on main passes."
    )


def passed(attempt: int) -> str:
    """What the step says on the open issue as it closes it, for run :data:`RUN` passing."""
    return (
        f"The newest check.yml run on main, on commit {SHA}, passed (run {RUN} attempt"
        f" {attempt}): https://github.com/{REPOSITORY}/actions/runs/{RUN}"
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
    """What the step did: its exit status, what it printed, and what it posted, in order."""

    status: int
    printed: str
    posted: list[Post]


@dataclass
class GitHub:
    """The world the stand-in answers from, which the step's posts change."""

    home: Path
    runs: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    issues: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    fails: list[str] = field(default_factory=list[str])

    def alert(self) -> Said:
        """Runs the step once, as a run of `check.yml` on `main` ending would."""
        binaries = self.home / "bin"
        if not binaries.is_dir():
            binaries.mkdir()
            (binaries / "gh").write_text(f"#!{sys.executable} -I\n{_STAND_IN}")
            (binaries / "gh").chmod(0o755)
        world, posted = self.home / "world", self.home / "posted"
        world.write_text(
            json.dumps({"runs": self.runs, "issues": self.issues, "fails": self.fails})
        )
        posted.write_text("")
        done = subprocess.run(
            ["bash", str(STEP)],
            env={
                **os.environ,
                "PATH": f"{binaries}{os.pathsep}{os.environ['PATH']}",
                "GH_TOKEN": "stand-in",
                "GITHUB_REPOSITORY": REPOSITORY,
                "WORLD": str(world),
                "POSTED": str(posted),
            },
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
        self.issues = json.loads(world.read_text())["issues"]
        return Said(
            done.returncode,
            done.stdout + done.stderr,
            [tuple(json.loads(line)) for line in posted.read_text().splitlines()],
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
