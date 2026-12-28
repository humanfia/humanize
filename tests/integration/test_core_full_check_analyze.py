"""Tests for `.github/scripts/full-check-analyze.py` and `.github/scripts/ci-run-task.sh report`.

Exercises `full-check.yml`'s `analyze` stage against synthetic runtime JSON artifacts and a stand-in
`gh` CLI:
- All-green runs exit 0, render the runtime table to `$GITHUB_STEP_SUMMARY`, and close any open
  bot `main is red` issue once.
- Red runs (failed tasks, missing/cancelled runtime artifacts, corrupt artifacts, or missing tasks)
  exit 1, include sanitized bounded log tails, and open or comment on the single bot issue once per
  `(run <id> attempt <attempt>)`.
- `--post-issue false` never invokes `gh` while still writing the summary and setting exit status.
- End-to-end integration with `.github/scripts/ci-run-task.sh report` confirms non-early-stop
  execution produces valid artifacts consumed cleanly by `full-check-analyze.py`.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
ANALYZE = ROOT / ".github/scripts/full-check-analyze.py"
RUN_TASK = ROOT / ".github/scripts/ci-run-task.sh"

REPOSITORY = "humanfia/humanize"
TITLE = "main is red: full-check.yml did not pass"
BOT = "github-actions[bot]"
RUN_ID = 9876543210
SHA = "0123456789abcdef0123456789abcdef01234567"

EXPECTED_SAMPLE: list[dict[str, Any]] = [
    {"id": "ubuntu-0", "os": "ubuntu-latest", "tasks": ["static", "integration/core"]},
    {"id": "macos-0", "os": "macos-latest", "tasks": ["runtime/macos-rust"]},
]

#: Minimal `gh api` stand-in supporting `--paginate --slurp`, `-X METHOD`, `-f key=value`.
_GH_STAND_IN = """
import json, os, re, sys

world = json.load(open(os.environ["WORLD"]))
args = sys.argv[1:]
if args[:1] != ["api"]:
    sys.exit("stand-in handles gh api only")
args = args[1:]
method, path, fields, paginate, slurp = "", "", {}, False, False
while args:
    arg = args.pop(0)
    if arg == "-X":
        method = args.pop(0)
    elif arg == "-f":
        k, _, v = args.pop(0).partition("=")
        fields[k] = v
    elif arg == "--paginate":
        paginate = True
    elif arg == "--slurp":
        slurp = True
    elif arg == "--silent":
        pass
    else:
        path = arg
method = method or ("POST" if fields else "GET")
if any(re.search(pat, method + " " + path) for pat in world["fails"]):
    sys.exit("gh: Server Error (HTTP 502)")
route, _, query = path.removeprefix("repos/" + os.environ["GITHUB_REPOSITORY"] + "/").partition("?")
asks = dict(p.split("=", 1) for p in query.split("&") if p)
issues = {str(i["number"]): i for i in world["issues"]}
parts = route.split("/")
bot = {"login": "github-actions[bot]"}
shown = lambda i: {k: v for k, v in i.items() if k != "comments"}

if (method, route) == ("GET", "issues"):
    body = [shown(i) for i in world["issues"] if i["state"] == asks.get("state", "open")]
    if slurp:
        body = [body]
elif method == "GET" and parts[0] == "issues" and parts[1:] == [parts[1]] and parts[1] in issues:
    body = shown(issues[parts[1]])
elif (
    method == "GET"
    and parts[0] == "issues"
    and len(parts) == 3
    and parts[2] == "comments"
    and parts[1] in issues
):
    body = issues[parts[1]]["comments"]
    if slurp:
        body = [body]
elif (method, route) == ("POST", "issues"):
    num = 1 + max((i["number"] for i in world["issues"]), default=0)
    world["issues"].append({"number": num, "title": fields["title"], "body": fields["body"],
                            "user": bot, "state": "open", "comments": []})
    body = {}
elif (
    method == "POST"
    and parts[0] == "issues"
    and len(parts) == 3
    and parts[2] == "comments"
    and parts[1] in issues
):
    issues[parts[1]]["comments"].append({"user": bot, "body": fields["body"]})
    body = {}
elif method == "PATCH" and parts[0] == "issues" and len(parts) == 2 and parts[1] in issues:
    issues[parts[1]].update(fields)
    body = {}
else:
    sys.exit("gh: Not Found (HTTP 404): " + method + " " + path)

if method != "GET":
    with open(os.environ["POSTED"], "a") as fh:
        fh.write(json.dumps([method, route, fields]) + "\\n")
    json.dump(world, open(os.environ["WORLD"], "w"))
    sys.exit(0)
sys.stdout.write(json.dumps(body))
"""


@dataclass(frozen=True)
class AnalyzeResult:
    returncode: int
    stdout: str
    stderr: str
    summary: str
    posted: list[tuple[str, str, dict[str, str]]]


@dataclass
class AnalyzeHarness:
    home: Path
    issues: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    fails: list[str] = field(default_factory=list[str])

    def write_result(
        self,
        runtime_id: str,
        os_name: str,
        tasks: list[dict[str, Any]],
        *,
        duration_s: int = 30,
    ) -> None:
        results_dir = self.home / "results"
        results_dir.mkdir(exist_ok=True)
        status = "passed" if all(t["status"] == "passed" for t in tasks) else "failed"
        (results_dir / f"{runtime_id}.json").write_text(
            json.dumps(
                {
                    "runtime": runtime_id,
                    "os": os_name,
                    "status": status,
                    "duration_s": duration_s,
                    "tasks": tasks,
                }
            ),
            encoding="utf-8",
        )

    def run(
        self,
        expected: list[dict[str, Any]] = EXPECTED_SAMPLE,
        *,
        post_issue: bool = True,
        run_id: str = str(RUN_ID),
        run_attempt: str = "1",
        sha: str = SHA,
        event: str = "schedule",
        subject: str = "fix(ci): stabilize full check",
    ) -> AnalyzeResult:
        binaries = self.home / "bin"
        if not binaries.is_dir():
            binaries.mkdir()
            gh = binaries / "gh"
            gh.write_text(f"#!{sys.executable} -I\n{_GH_STAND_IN}", encoding="utf-8")
            gh.chmod(0o755)

        results_dir = self.home / "results"
        results_dir.mkdir(exist_ok=True)
        expected_path = self.home / "expected.json"
        expected_path.write_text(json.dumps(expected), encoding="utf-8")
        world_path = self.home / "world.json"
        world_path.write_text(
            json.dumps({"issues": self.issues, "fails": self.fails}),
            encoding="utf-8",
        )
        posted_path = self.home / "posted.jsonl"
        posted_path.write_text("", encoding="utf-8")
        summary_path = self.home / "summary.md"
        summary_path.write_text("", encoding="utf-8")

        proc = subprocess.run(
            [
                sys.executable,
                str(ANALYZE),
                "--expected-json",
                str(expected_path),
                "--results-dir",
                str(results_dir),
                "--summary-file",
                str(summary_path),
                "--post-issue",
                "true" if post_issue else "false",
            ],
            env={
                **os.environ,
                "PATH": f"{binaries}{os.pathsep}{os.environ['PATH']}",
                "GH_TOKEN": "stand-in",
                "GITHUB_REPOSITORY": REPOSITORY,
                "GITHUB_SERVER_URL": "https://github.com",
                "GITHUB_RUN_ID": run_id,
                "GITHUB_RUN_ATTEMPT": run_attempt,
                "GITHUB_SHA": sha,
                "GITHUB_EVENT_NAME": event,
                "COMMIT_SUBJECT": subject,
                "WORLD": str(world_path),
                "POSTED": str(posted_path),
            },
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
        after = json.loads(world_path.read_text(encoding="utf-8"))
        self.issues = after["issues"]
        posted: list[tuple[str, str, dict[str, str]]] = []
        for line in posted_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            item = json.loads(line)
            posted.append(
                (
                    str(item[0]),
                    str(item[1]),
                    {str(k): str(v) for k, v in item[2].items()},
                )
            )
        return AnalyzeResult(
            returncode=proc.returncode,
            stdout=proc.stdout,
            stderr=proc.stderr,
            summary=summary_path.read_text(encoding="utf-8"),
            posted=posted,
        )


def _ok(task_id: str, duration_s: int = 5) -> dict[str, Any]:
    return {
        "id": task_id,
        "status": "passed",
        "exit_code": 0,
        "duration_s": duration_s,
        "log_tail": "",
    }


def _fail(
    task_id: str, *, exit_code: int = 1, log_tail: str = "boom"
) -> dict[str, Any]:
    return {
        "id": task_id,
        "status": "failed",
        "exit_code": exit_code,
        "duration_s": 12,
        "log_tail": log_tail,
    }


def _issue(
    number: int, body: str, *, by: str = BOT, state: str = "open"
) -> dict[str, Any]:
    return {
        "number": number,
        "title": TITLE,
        "body": body,
        "user": {"login": by},
        "state": state,
        "comments": [],
    }


@pytest.fixture
def harness(tmp_path: Path) -> AnalyzeHarness:
    return AnalyzeHarness(tmp_path)


def test_all_green_exits_zero_writes_summary_and_closes_bot_issue(
    harness: AnalyzeHarness,
) -> None:
    harness.issues = [
        _issue(1, "human issue", by="someone"),
        _issue(2, "previous red (run 111 attempt 1)"),
    ]
    harness.write_result(
        "ubuntu-0", "ubuntu-latest", [_ok("static"), _ok("integration/core")]
    )
    harness.write_result("macos-0", "macos-latest", [_ok("runtime/macos-rust")])

    res = harness.run()
    again = harness.run()

    assert res.returncode == 0, res.stderr
    assert "## full-check: PASSED" in res.summary
    assert "3/3 passed, 0 failed, 0 missing" in res.summary
    assert len(res.posted) == 2
    assert res.posted[0][0] == "POST"
    assert res.posted[0][1] == "issues/2/comments"
    assert f"(run {RUN_ID} attempt 1)" in res.posted[0][2]["body"]
    assert res.posted[1] == ("PATCH", "issues/2", {"state": "closed"})
    assert (again.returncode, again.posted) == (0, [])


def test_close_retry_after_patch_failure_does_not_double_comment(
    harness: AnalyzeHarness,
) -> None:
    harness.issues = [_issue(1, "previous red")]
    harness.write_result(
        "ubuntu-0", "ubuntu-latest", [_ok("static"), _ok("integration/core")]
    )
    harness.write_result("macos-0", "macos-latest", [_ok("runtime/macos-rust")])
    harness.fails = [r"^PATCH "]

    first = harness.run()
    harness.fails = []
    second = harness.run()

    assert first.returncode == 1
    assert first.posted[0][0] == "POST"
    assert second.returncode == 0
    assert second.posted == [("PATCH", "issues/1", {"state": "closed"})]


def test_red_run_opens_issue_comments_on_new_attempt_and_deduplicates(
    harness: AnalyzeHarness,
) -> None:
    harness.write_result(
        "ubuntu-0",
        "ubuntu-latest",
        [
            _ok("static"),
            _fail("integration/core", exit_code=1, log_tail="FAILED test_x"),
        ],
    )
    harness.write_result("macos-0", "macos-latest", [_ok("runtime/macos-rust")])

    opened = harness.run(run_attempt="1")
    dedup = harness.run(run_attempt="1")
    attempt2 = harness.run(run_attempt="2")

    assert opened.returncode == 1
    assert dedup.returncode == 1
    assert attempt2.returncode == 1
    assert len(opened.posted) == 1
    assert opened.posted[0][0] == "POST"
    assert opened.posted[0][1] == "issues"
    assert opened.posted[0][2]["title"] == TITLE
    body = opened.posted[0][2]["body"]
    assert f"(run {RUN_ID} attempt 1)" in body
    assert "`ubuntu-0` / `integration/core` (`exit 1`, 12s)" in body
    assert "FAILED test_x" in body
    assert dedup.posted == []
    assert len(attempt2.posted) == 1
    assert attempt2.posted[0][1] == "issues/1/comments"
    assert f"(run {RUN_ID} attempt 2)" in attempt2.posted[0][2]["body"]


def test_missing_or_corrupt_runtime_artifact_is_reported_and_fails(
    harness: AnalyzeHarness,
) -> None:
    harness.write_result("ubuntu-0", "ubuntu-latest", [_ok("static")])
    # macos-0 artifact intentionally missing (e.g. runner not acquired / timed out).

    res = harness.run(post_issue=False)

    assert res.returncode == 1
    assert res.posted == []
    assert "| `macos-0` | `macos-latest` | `missing` | 0/1 passed |" in res.summary
    assert (
        "`ubuntu-0` / `integration/core` (`missing` — not reported in artifact)"
        in res.summary
    )
    assert "1/3 passed, 0 failed, 2 missing" in res.summary


def test_sanitizes_mentions_ansi_backticks_and_code_fences(
    harness: AnalyzeHarness,
) -> None:
    evil_log = "\x1b[31mERROR\x1b[0m ping @alice\n````\ninjected @bob\n````"
    harness.write_result(
        "ubuntu-0",
        "ubuntu-latest",
        [_ok("static"), _fail("integration/core", log_tail=evil_log)],
    )
    harness.write_result("macos-0", "macos-latest", [_ok("runtime/macos-rust")])

    res = harness.run(subject="fix: ping @charlie and `rm -rf`")

    assert res.returncode == 1
    body = res.posted[0][2]["body"]
    assert "@alice" not in body
    assert "@bob" not in body
    assert "@charlie" not in body
    assert "\x1b[" not in body
    assert "`fix: ping @ charlie and 'rm -rf'`" in body
    assert "` ` ` `" in body


@pytest.mark.parametrize(
    ("run_id", "run_attempt", "sha"),
    [
        ("not-a-number", "1", SHA),
        (str(RUN_ID), "0", SHA),
        (str(RUN_ID), "1", SHA[:12]),
    ],
)
def test_invalid_core_fields_refuse_to_post_and_fail(
    harness: AnalyzeHarness, run_id: str, run_attempt: str, sha: str
) -> None:
    harness.write_result(
        "ubuntu-0", "ubuntu-latest", [_ok("static"), _ok("integration/core")]
    )
    harness.write_result("macos-0", "macos-latest", [_ok("runtime/macos-rust")])

    res = harness.run(run_id=run_id, run_attempt=run_attempt, sha=sha)

    assert res.returncode == 1
    assert res.posted == []
    assert "Issue management failed" in res.stderr


def test_post_issue_false_never_calls_gh_even_when_red(
    harness: AnalyzeHarness,
) -> None:
    harness.fails = [".*"]
    harness.write_result(
        "ubuntu-0", "ubuntu-latest", [_ok("static"), _fail("integration/core")]
    )
    harness.write_result("macos-0", "macos-latest", [_ok("runtime/macos-rust")])

    res = harness.run(post_issue=False)

    assert res.returncode == 1
    assert res.posted == []
    assert "## full-check: FAILED" in res.summary


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
def test_ci_run_task_report_mode_runs_all_tasks_and_feeds_analyze(
    harness: AnalyzeHarness,
) -> None:
    out_json = harness.home / "results" / "ubuntu-0.json"
    proc = subprocess.run(
        [
            "bash",
            str(RUN_TASK),
            "report",
            "--runtime",
            "ubuntu-0",
            "--os",
            "ubuntu-latest",
            "--out",
            str(out_json),
            "__test/pass",
            "__test/fail",
            "__test/pass",
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert proc.returncode == 1
    payload = json.loads(out_json.read_text(encoding="utf-8"))
    assert payload["status"] == "failed"
    assert [t["status"] for t in payload["tasks"]] == ["passed", "failed", "passed"]
    assert payload["tasks"][1]["exit_code"] == 42
    assert "simulated failure output" in payload["tasks"][1]["log_tail"]

    expected: list[dict[str, Any]] = [
        {
            "id": "ubuntu-0",
            "os": "ubuntu-latest",
            "tasks": ["__test/pass", "__test/fail"],
        }
    ]
    res = harness.run(expected=expected, post_issue=False)
    assert res.returncode == 1
    assert "simulated failure output" in res.summary


def test_a_failed_task_that_printed_no_text_is_still_analyzed(
    harness: AnalyzeHarness,
) -> None:
    """Its log may hold any bytes, and what is kept of it begins at any of them."""
    out = harness.home / "results" / "one.json"
    said = ("--runtime", "one", "--os", "ubuntu-latest", "--out", str(out))
    proc = subprocess.run(
        ["bash", str(RUN_TASK), "report", *said, "__test/garbled"],
        capture_output=True,
        check=False,
        timeout=30,
    )
    assert proc.returncode == 1

    expected = [{"id": "one", "os": "ubuntu-latest", "tasks": ["__test/garbled"]}]
    res = harness.run(expected=expected, post_issue=False)
    assert res.returncode == 1
    assert "no text: \N{REPLACEMENT CHARACTER}" in res.summary, res.stderr


def _reports(at: Path, *asked: str) -> subprocess.Popen[str]:
    """Starts a report into `out.json` of a directory, for tasks that meet in it."""
    said = ("--runtime", "one", "--os", "macos-latest", "--out", str(at / "out.json"))
    return subprocess.Popen(
        ["bash", str(RUN_TASK), "report", *said, *asked],
        env={
            **os.environ,
            "HOME": str(at),
            "RUNNER_TEMP": str(at),
            "CI_TEST_MEETS": str(at),
        },
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
def test_tasks_run_at_once_are_each_reported_by_itself(tmp_path: Path) -> None:
    """The first is what the others need, and nothing runs beside it."""
    tasks = ["alone", "meets/a/b", "fail", "meets/b/a", "pass"]
    ran = _reports(
        tmp_path, "--at-once", "2", "--alone", "1", *(f"__test/{one}" for one in tasks)
    )
    printed, _ = ran.communicate(timeout=60)
    assert ran.returncode == 1, printed
    said = json.loads((tmp_path / "out.json").read_text())
    assert said["status"] == "failed"
    assert [one["id"] for one in said["tasks"]] == [f"__test/{one}" for one in tasks]
    assert [one["exit_code"] for one in said["tasks"]] == [0, 0, 42, 0, 0], printed
    assert "simulated failure output" in said["tasks"][2]["log_tail"]
    # Each is printed whole, whatever ran beside it.
    assert "::group::__test/meets/a/b\na is here\na met b\n::endgroup::\n" in printed
    assert "::group::__test/meets/b/a\nb is here\nb met a\n::endgroup::\n" in printed


def _lanes(of: int) -> list[int]:
    """The shells of a report that run its tasks, those that have not ended."""
    said = subprocess.run(
        ["ps", "-A", "-ww", "-o", "pid=,ppid=,stat=,args="],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    rows = [line.split(None, 3) for line in said.splitlines()]
    return [
        int(pid)
        for pid, parent, state, args in rows
        if int(parent) == of and str(RUN_TASK) in args and state[0] != "Z"
    ]


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
def test_a_task_whose_lane_is_killed_is_reported_as_failed(tmp_path: Path) -> None:
    """What nobody could tell of has not passed, and keeps no other from being told of."""
    tasks = ("__test/alone", "__test/meets/a/nobody", "__test/pass", "__test/pass")
    ran = _reports(tmp_path, "--at-once", "2", "--alone", "1", *tasks)
    try:
        until = time.monotonic() + 15
        # The other has nothing left to run, and ends.
        while not (tmp_path / "is.a").exists() or len(lanes := _lanes(ran.pid)) != 1:
            assert time.monotonic() < until, "there was never one lane left"
            time.sleep(0.1)
        os.kill(lanes[0], signal.SIGKILL)
        # Ended before what it ran has, or could have been told of.
        printed, _ = ran.communicate(timeout=10)
    finally:
        (tmp_path / "is.nobody").touch()
        ran.kill()
    assert ran.returncode == 1, printed
    said = json.loads((tmp_path / "out.json").read_text())
    assert said["status"] == "failed"
    assert [one["id"] for one in said["tasks"]] == list(tasks)
    assert [one["status"] for one in said["tasks"]] == [
        "passed",
        "failed",
        "passed",
        "passed",
    ]
    assert "nobody was left to say" in said["tasks"][1]["log_tail"]
    assert "::error::Task __test/meets/a/nobody failed on one" in printed


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
@pytest.mark.parametrize("at_once", ["1", "2"])
def test_a_report_cut_off_holds_what_had_ended(tmp_path: Path, at_once: str) -> None:
    """A job whose time is over is ended as it stands, and its report is still sent."""
    tasks = ("__test/alone", "__test/pass", "__test/meets/a/nobody")
    ran = _reports(tmp_path, "--at-once", at_once, "--alone", "1", *tasks)
    out = tmp_path / "out.json"
    try:
        said: list[dict[str, Any]] = []
        until = time.monotonic() + 30
        while len(said) < 2:
            assert time.monotonic() < until, f"{said} was reported"
            time.sleep(0.05)
            said = json.loads(out.read_text())["tasks"] if out.exists() else said
    finally:
        ran.kill()
        (tmp_path / "is.nobody").touch()
        ran.communicate(timeout=30)
    assert [one["id"] for one in said] == list(tasks[:2])


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
@pytest.mark.parametrize("at_once", ["1", "2"])
def test_what_hangs_is_reported_before_the_job_s_time_is_over(
    tmp_path: Path, at_once: str
) -> None:
    """With what it said, and so is each task there was no time left for."""
    tasks = ("__test/pass", "__test/meets/a/nobody", "__test/meets/b/nobody")
    tasks += ("__test/pass",)
    asked = ("--within", "4", "--at-once", at_once, "--alone", "1", *tasks)
    began = time.monotonic()
    printed, _ = (ran := _reports(tmp_path, *asked)).communicate(timeout=60)
    assert time.monotonic() - began < 15
    assert ran.returncode == 1, printed
    said = json.loads((tmp_path / "out.json").read_text())["tasks"]
    assert [one["id"] for one in said] == list(tasks)
    assert said[0]["exit_code"] == 0
    assert said[1]["exit_code"] == 124
    assert "a is here" in said[1]["log_tail"]
    assert "did not end within" in said[1]["log_tail"]
    assert ("b is here" in said[2]["log_tail"]) == (at_once == "2")
    for one in said[2 if at_once == "1" else 3 :]:
        assert one["exit_code"] == 124
        assert "never ran: no time was left" in one["log_tail"]


@pytest.mark.skipif(sys.platform != "linux", reason="only Linux has them stashed")
@pytest.mark.parametrize(
    ("task", "status"),
    [
        ("hmz-connector", 101),
        ("hmz-coganchor", 101),
        ("hmz-daemon", 101),
        ("hmz-daemon/alone", 1),
    ],
)
def test_a_task_that_fails_leaves_no_native_build_to_those_after_it(
    tmp_path: Path, task: str, status: int
) -> None:
    programs = ("coganchor", "hmz-connector", "hmz-daemon")
    workspace, stash = tmp_path / "workspace", tmp_path / "temp/musl-debug-bins"
    built = workspace / "target/debug"
    beside = tmp_path / "bin"
    for made in (built, stash, beside):
        made.mkdir(parents=True)
    (workspace / ".github").symlink_to(RUN_TASK.parents[1])
    for program in programs:
        (stash / program).write_text("static")
        (stash / program).chmod(0o755)
    # A test build puts its own there, and its tests fail. Nothing here is to change this machine.
    builds = " ".join(f"target/debug/{program}" for program in programs)
    cargo = f'case "$1" in test) echo native | tee {builds}; exit 101 ;; esac'
    for name, script in (("cargo", cargo), ("sudo", ":")):
        (beside / name).write_text(f"#!/bin/sh\n{script}\n")
        (beside / name).chmod(0o755)
    out = tmp_path / "out.json"
    asked = ["report", "--runtime", "one", "--os", "ubuntu-latest", "--out", str(out)]
    proc = subprocess.run(
        ["bash", str(RUN_TASK), *asked, task, "__test/pass"],
        cwd=workspace,
        env={
            **os.environ,
            "PATH": f"{beside}:{os.environ['PATH']}",
            "HOME": str(tmp_path),
            "RUNNER_TEMP": str(tmp_path / "temp"),
            "CI_SHARED_DIRECTORY": str(tmp_path / "shared"),
            "GITHUB_ACTIONS": "",
        },
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert proc.returncode == 1, proc.stderr
    said = json.loads(out.read_text())["tasks"]
    assert [one["exit_code"] for one in said] == [status, 0], proc.stdout
    assert [(built / one).read_text() for one in programs] == ["static"] * 3


@pytest.mark.skipif(
    sys.platform != "linux" or shutil.which("bash") is None,
    reason="Linux ETXTBSY test needs bash",
)
def test_restore_musl_debug_bins_replaces_executing_binary(tmp_path: Path) -> None:
    """Restoring stashed binaries must not fail with ETXTBSY if a test binary is still running."""
    bash_bin = Path(shutil.which("bash") or "/bin/bash").resolve()
    workspace = tmp_path / "workspace"
    target_debug = workspace / "target" / "debug"
    target_debug.mkdir(parents=True)
    runner_temp = tmp_path / "runner-temp"
    stash = runner_temp / "musl-debug-bins"
    stash.mkdir(parents=True)

    for name in ("coganchor", "hmz-connector", "hmz-daemon"):
        shutil.copy2(bash_bin, target_debug / name)
        shutil.copy2(bash_bin, stash / name)
        (target_debug / name).chmod(0o700)
        (stash / name).chmod(0o700)

    # Keep an active process executing target/debug/coganchor so in-place `cp` hits ETXTBSY.
    running = subprocess.Popen(
        [str(target_debug / "coganchor"), "-c", "echo ready; read -r _"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert running.stdout is not None
        assert running.stdout.readline().strip() == "ready"
        assert running.poll() is None
        old_inode = (target_debug / "coganchor").stat().st_ino
        proc = subprocess.run(
            [
                "bash",
                "-euo",
                "pipefail",
                "-c",
                "source <(sed '$d' \"$1\"); restore_musl_debug_bins",
                "_",
                str(RUN_TASK),
            ],
            cwd=workspace,
            env={**os.environ, "RUNNER_TEMP": str(runner_temp)},
            capture_output=True,
            text=True,
            check=False,
            timeout=15,
        )
        assert proc.returncode == 0, proc.stderr
        for name in ("coganchor", "hmz-connector", "hmz-daemon"):
            dst = target_debug / name
            assert os.access(dst, os.X_OK)
        assert (target_debug / "coganchor").stat().st_ino != old_inode
        assert sorted(p.name for p in target_debug.iterdir()) == [
            "coganchor",
            "hmz-connector",
            "hmz-daemon",
        ]
    finally:
        if running.stdin is not None:
            running.stdin.close()
        running.terminate()
        running.wait(timeout=5)
