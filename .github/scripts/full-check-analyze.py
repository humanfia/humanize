#!/usr/bin/env python3
"""Aggregate `full-check.yml` runtime artifacts, write step summary, and manage `main` alerts.

Stage 3 (`analyze`) of `.github/workflows/full-check.yml`:
- Reconciles downloaded `<runtime_id>.json` result artifacts against `dispatch`'s expected runtime
  and task inventory so timed-out, cancelled, or runner-less runtimes are surfaced explicitly.
- Writes a Markdown summary table and sanitized failure log tails to `$GITHUB_STEP_SUMMARY`.
- When `--post-issue true` (runs on `main`, excluding `workflow_call`), manages the single
  `main is red: full-check.yml did not pass` issue opened by `github-actions[bot]`:
  - On red: opens the issue or comments on the open issue once per `(run <id> attempt <attempt>)`.
  - On green: comments once and closes any open bot issue.
- Exits `0` only if every expected runtime uploaded a passing result with zero failed/missing tasks.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

TITLE = "main is red: full-check.yml did not pass"
AUTHOR = "github-actions[bot]"
MAX_SUBJECT_LEN = 120
MAX_TAIL_CHARS = 3000
MAX_TAIL_TASKS = 10
MAX_BODY_LEN = 60000

_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
_POS_INT_RE = re.compile(r"^[1-9][0-9]*$")
_EVENT_RE = re.compile(r"^[a-z0-9_]+$")
_MENTION_RE = re.compile(r"@(?=[A-Za-z0-9_-])")
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_CNTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


@dataclass(frozen=True)
class TaskOutcome:
    """Reconciled outcome for a single task inside a runtime."""

    task_id: str
    status: str  # "passed" | "failed" | "missing"
    exit_code: int | None
    duration_s: int | None
    log_tail: str


@dataclass(frozen=True)
class RuntimeOutcome:
    """Reconciled outcome for one expected runtime."""

    runtime_id: str
    os_name: str
    status: str  # "passed" | "failed" | "missing"
    duration_s: int | None
    tasks: tuple[TaskOutcome, ...]
    note: str = ""

    @property
    def passed_count(self) -> int:
        return sum(1 for t in self.tasks if t.status == "passed")

    @property
    def failed_count(self) -> int:
        return sum(1 for t in self.tasks if t.status == "failed")

    @property
    def missing_count(self) -> int:
        return sum(1 for t in self.tasks if t.status == "missing")


def sanitize_inline(raw: str, limit: int = 120) -> str:
    """Sanitize untrusted text for inline-code Markdown output."""
    cleaned = _ANSI_RE.sub("", raw)
    cleaned = re.sub(r"[\r\n\t]+", " ", cleaned)
    cleaned = _CNTRL_RE.sub("", cleaned)
    cleaned = cleaned.replace("`", "'")
    cleaned = _MENTION_RE.sub("@ ", cleaned)
    cleaned = re.sub(r"  +", " ", cleaned).strip()
    if len(cleaned) > limit:
        return cleaned[:limit] + "..."
    return cleaned


def sanitize_block(raw: str, limit: int = MAX_TAIL_CHARS) -> str:
    """Sanitize untrusted log output for a fenced Markdown code block."""
    cleaned = _ANSI_RE.sub("", raw)
    cleaned = cleaned.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = _CNTRL_RE.sub("", cleaned)
    cleaned = _MENTION_RE.sub("@ ", cleaned)
    # Prevent untrusted output from breaking out of a 4-backtick fence.
    cleaned = cleaned.replace("````", "` ` ` `")
    cleaned = cleaned.strip("\n")
    if len(cleaned) > limit:
        cleaned = "... (truncated)\n" + cleaned[-limit:]
    return cleaned


SECONDS_PER_MINUTE = 60


def format_duration(seconds: int | None) -> str:
    """Render a duration in seconds as a compact human string."""
    if seconds is None:
        return "—"
    if seconds < SECONDS_PER_MINUTE:
        return f"{seconds}s"
    mins, secs = divmod(seconds, SECONDS_PER_MINUTE)
    return f"{mins}m {secs}s"


def _load_runtime_artifact(artifact_path: Path) -> tuple[dict[str, Any], list[Any]]:
    """Read and minimally validate a `<runtime_id>.json` artifact."""
    payload = json.loads(artifact_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise TypeError("top-level JSON must be an object")
    raw_tasks = payload.get("tasks")
    if not isinstance(raw_tasks, list):
        raise TypeError("'tasks' must be a list")
    return payload, raw_tasks


def reconcile_results(
    expected: list[dict[str, Any]],
    results_dir: Path,
) -> list[RuntimeOutcome]:
    """Reconcile downloaded runtime JSON artifacts against `dispatch`'s expected inventory."""
    outcomes: list[RuntimeOutcome] = []
    for entry in expected:
        runtime_id = str(entry["id"])
        os_name = str(entry["os"])
        expected_tasks = [str(t) for t in entry.get("tasks", [])]
        artifact_path = results_dir / f"{runtime_id}.json"

        if not artifact_path.is_file():
            tasks = tuple(
                TaskOutcome(
                    task_id=task_id,
                    status="missing",
                    exit_code=None,
                    duration_s=None,
                    log_tail="",
                )
                for task_id in expected_tasks
            )
            outcomes.append(
                RuntimeOutcome(
                    runtime_id=runtime_id,
                    os_name=os_name,
                    status="missing",
                    duration_s=None,
                    tasks=tasks,
                    note="Result artifact missing (runner not acquired, timed out, or cancelled).",
                )
            )
            continue

        try:
            payload, raw_tasks = _load_runtime_artifact(artifact_path)
        except (OSError, ValueError, TypeError) as exc:
            tasks = tuple(
                TaskOutcome(
                    task_id=task_id,
                    status="missing",
                    exit_code=None,
                    duration_s=None,
                    log_tail="",
                )
                for task_id in expected_tasks
            )
            outcomes.append(
                RuntimeOutcome(
                    runtime_id=runtime_id,
                    os_name=os_name,
                    status="missing",
                    duration_s=None,
                    tasks=tasks,
                    note=f"Result artifact unreadable: {sanitize_inline(str(exc), 160)}",
                )
            )
            continue

        reported_by_id: dict[str, dict[str, Any]] = {}
        extra_ids: list[str] = []
        for item in raw_tasks:
            if not isinstance(item, dict) or "id" not in item:
                continue
            tid = str(item["id"])
            reported_by_id[tid] = item
            if tid not in expected_tasks:
                extra_ids.append(tid)

        reconciled_tasks: list[TaskOutcome] = []
        for task_id in [*expected_tasks, *extra_ids]:
            raw = reported_by_id.get(task_id)
            if raw is None:
                reconciled_tasks.append(
                    TaskOutcome(
                        task_id=task_id,
                        status="missing",
                        exit_code=None,
                        duration_s=None,
                        log_tail="",
                    )
                )
                continue
            raw_status = str(raw.get("status", "failed"))
            raw_exit = raw.get("exit_code")
            exit_code = int(raw_exit) if isinstance(raw_exit, int) else None
            raw_dur = raw.get("duration_s")
            duration_s = int(raw_dur) if isinstance(raw_dur, int) else None
            status = "passed" if raw_status == "passed" and exit_code == 0 else "failed"
            reconciled_tasks.append(
                TaskOutcome(
                    task_id=task_id,
                    status=status,
                    exit_code=exit_code,
                    duration_s=duration_s,
                    log_tail=str(raw.get("log_tail") or ""),
                )
            )

        raw_total_dur = payload.get("duration_s")
        total_dur = int(raw_total_dur) if isinstance(raw_total_dur, int) else None
        all_passed = bool(reconciled_tasks) and all(
            t.status == "passed" for t in reconciled_tasks
        )
        outcomes.append(
            RuntimeOutcome(
                runtime_id=runtime_id,
                os_name=os_name,
                status="passed" if all_passed else "failed",
                duration_s=total_dur,
                tasks=tuple(reconciled_tasks),
            )
        )

    return outcomes


def build_report_markdown(
    *,
    outcomes: list[RuntimeOutcome],
    repo: str,
    server_url: str,
    run_id: str,
    run_attempt: str,
    sha: str,
    event: str,
    subject: str,
    for_issue: bool,
) -> str:
    """Render the full Markdown report for either `$GITHUB_STEP_SUMMARY` or a GitHub issue."""
    all_passed = all(r.status == "passed" for r in outcomes)
    run_url = f"{server_url}/{repo}/actions/runs/{run_id}"
    commit_url = f"{server_url}/{repo}/commit/{sha}"
    short_sha = sha[:7]
    safe_subject = sanitize_inline(subject, MAX_SUBJECT_LEN) if subject else ""
    safe_event = event if _EVENT_RE.fullmatch(event) else ""

    lines: list[str] = []
    if for_issue:
        lines.append(
            f"The newest `full-check.yml` run on `main` ended with **failure** "
            f"(run {run_id} attempt {run_attempt})."
        )
    else:
        badge = "PASSED" if all_passed else "FAILED"
        lines.append(f"## full-check: {badge}")
    lines.append("")
    lines.append(f"- **Run**: {run_url}")
    if safe_subject:
        lines.append(f"- **Commit**: [`{short_sha}`]({commit_url}) — `{safe_subject}`")
    else:
        lines.append(f"- **Commit**: [`{short_sha}`]({commit_url})")
    if safe_event:
        lines.append(f"- **Trigger**: `{safe_event}`")

    total_tasks = sum(len(r.tasks) for r in outcomes)
    passed_tasks = sum(r.passed_count for r in outcomes)
    failed_tasks = sum(r.failed_count for r in outcomes)
    missing_tasks = sum(r.missing_count for r in outcomes)
    lines.append(
        f"- **Tasks**: {passed_tasks}/{total_tasks} passed, "
        f"{failed_tasks} failed, {missing_tasks} missing"
    )
    lines.append("")
    lines.append("| Runtime | OS | Status | Tasks | Duration |")
    lines.append("| --- | --- | --- | --- | --- |")
    lines.extend(
        f"| `{sanitize_inline(runtime.runtime_id, 60)}` "
        f"| `{sanitize_inline(runtime.os_name, 60)}` "
        f"| `{runtime.status}` "
        f"| {runtime.passed_count}/{len(runtime.tasks)} passed "
        f"| {format_duration(runtime.duration_s)} |"
        for runtime in outcomes
    )

    unsuccessful_runtimes = [r for r in outcomes if r.status != "passed"]
    if unsuccessful_runtimes:
        lines.append("")
        lines.append("### Unsuccessful tasks")
        lines.append("")
        shown_logs = 0
        for runtime in unsuccessful_runtimes:
            safe_rt = sanitize_inline(runtime.runtime_id, 60)
            if runtime.status == "missing":
                lines.append(f"- `{safe_rt}` (`missing`): {runtime.note}")
                continue
            for task in runtime.tasks:
                if task.status == "passed":
                    continue
                safe_task = sanitize_inline(task.task_id, 100)
                if task.status == "missing":
                    lines.append(
                        f"- `{safe_rt}` / `{safe_task}` (`missing` — not reported in artifact)"
                    )
                    continue
                rc_note = (
                    f"exit {task.exit_code}" if task.exit_code is not None else "failed"
                )
                dur = format_duration(task.duration_s)
                lines.append(f"- `{safe_rt}` / `{safe_task}` (`{rc_note}`, {dur})")
                if task.log_tail and shown_logs < MAX_TAIL_TASKS:
                    shown_logs += 1
                    safe_tail = sanitize_block(task.log_tail)
                    summary_tag = (
                        f"<details><summary>Log tail: "
                        f"<code>{safe_rt} / {safe_task}</code></summary>"
                    )
                    lines.extend(
                        [
                            "",
                            summary_tag,
                            "",
                            "````text",
                            safe_tail,
                            "````",
                            "",
                            "</details>",
                            "",
                        ]
                    )

    if for_issue:
        lines.append("")
        lines.append(
            "This issue is closed once the newest `full-check.yml` run on `main` passes."
        )

    body = "\n".join(lines).strip() + "\n"
    if len(body) > MAX_BODY_LEN:
        body = body[:MAX_BODY_LEN].rstrip() + "\n\n_(truncated)_\n"
    return body


def _gh_api(args: list[str]) -> str:
    """Invoke `gh api` and return stdout, raising on non-zero exit."""
    proc = subprocess.run(
        ["gh", "api", *args],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"gh api {' '.join(args)} failed (exit {proc.returncode}): {proc.stderr.strip()}"
        )
    return proc.stdout


def _gh_api_paginated_list(path: str) -> list[dict[str, Any]]:
    """Fetch a paginated JSON array from `gh api --paginate --slurp`."""
    raw = _gh_api(["--paginate", "--slurp", path])
    pages = json.loads(raw) if raw.strip() else []
    items: list[dict[str, Any]] = []
    for page in pages:
        if isinstance(page, list):
            items.extend(x for x in page if isinstance(x, dict))
    return items


def validate_core_fields(*, run_id: str, run_attempt: str, sha: str) -> None:
    """Validate GitHub run identifiers before posting anything to an issue."""
    if not _POS_INT_RE.fullmatch(run_id):
        raise ValueError(f"invalid run id: {run_id!r}")
    if not _POS_INT_RE.fullmatch(run_attempt):
        raise ValueError(f"invalid run attempt: {run_attempt!r}")
    if not _SHA_RE.fullmatch(sha):
        raise ValueError(f"invalid commit sha: {sha!r}")


def manage_main_issue(
    *,
    all_passed: bool,
    red_body: str,
    repo: str,
    server_url: str,
    run_id: str,
    run_attempt: str,
    sha: str,
) -> None:
    """Open/comment on `main is red` on failure, or comment and close on pass."""
    validate_core_fields(run_id=run_id, run_attempt=run_attempt, sha=sha)
    told = f"(run {run_id} attempt {run_attempt})"
    run_url = f"{server_url}/{repo}/actions/runs/{run_id}"
    commit_url = f"{server_url}/{repo}/commit/{sha}"
    short_sha = sha[:7]

    open_issues = _gh_api_paginated_list(f"repos/{repo}/issues?state=open&per_page=100")
    bot_issue: dict[str, Any] | None = None
    for item in open_issues:
        if (
            item.get("pull_request") is None
            and isinstance(item.get("user"), dict)
            and item["user"].get("login") == AUTHOR
            and item.get("title") == TITLE
        ):
            bot_issue = item
            break

    said = ""
    issue_num: int | None = None
    if bot_issue is not None:
        issue_num = int(bot_issue["number"])
        issue_data = json.loads(_gh_api([f"repos/{repo}/issues/{issue_num}"]))
        comments = _gh_api_paginated_list(
            f"repos/{repo}/issues/{issue_num}/comments?per_page=100"
        )
        bot_comments = [
            str(c.get("body") or "")
            for c in comments
            if isinstance(c.get("user"), dict) and c["user"].get("login") == AUTHOR
        ]
        said = "\n".join([str(issue_data.get("body") or ""), *bot_comments])

    if all_passed:
        if issue_num is None:
            return
        if told not in said:
            pass_comment = (
                f"The newest `full-check.yml` run on `main`, on commit "
                f"[`{short_sha}`]({commit_url}), passed {told}: {run_url}"
            )
            _gh_api(
                [
                    "-X",
                    "POST",
                    f"repos/{repo}/issues/{issue_num}/comments",
                    "--silent",
                    "-f",
                    f"body={pass_comment}",
                ]
            )
        _gh_api(
            [
                "-X",
                "PATCH",
                f"repos/{repo}/issues/{issue_num}",
                "--silent",
                "-f",
                "state=closed",
            ]
        )
        return

    if told in said:
        return

    if issue_num is not None:
        _gh_api(
            [
                "-X",
                "POST",
                f"repos/{repo}/issues/{issue_num}/comments",
                "--silent",
                "-f",
                f"body={red_body}",
            ]
        )
    else:
        _gh_api(
            [
                "-X",
                "POST",
                f"repos/{repo}/issues",
                "--silent",
                "-f",
                f"title={TITLE}",
                "-f",
                f"body={red_body}",
            ]
        )


def parse_args(argv: list[str]) -> argparse.Namespace:
    """Parse CLI arguments for the analyze script."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--expected-json",
        required=True,
        help="Path to JSON file containing dispatch.outputs.expected array.",
    )
    parser.add_argument(
        "--results-dir",
        required=True,
        help="Directory containing downloaded <runtime_id>.json result files.",
    )
    parser.add_argument(
        "--summary-file",
        default=os.environ.get("GITHUB_STEP_SUMMARY", ""),
        help="Optional path to append Markdown summary (defaults to $GITHUB_STEP_SUMMARY).",
    )
    parser.add_argument(
        "--post-issue",
        choices=("true", "false"),
        default="false",
        help="Whether to manage the `main is red` GitHub issue.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Entrypoint for `full-check.yml`'s `analyze` stage."""
    args = parse_args(sys.argv[1:] if argv is None else argv)
    expected = json.loads(Path(args.expected_json).read_text(encoding="utf-8"))
    if not isinstance(expected, list) or not expected:
        sys.stderr.write("::error::Expected runtime list is empty or malformed.\n")
        return 1

    results_dir = Path(args.results_dir)
    outcomes = reconcile_results(expected, results_dir)
    all_passed = all(r.status == "passed" for r in outcomes)

    repo = os.environ.get("GITHUB_REPOSITORY", "humanfia/humanize")
    server_url = os.environ.get("GITHUB_SERVER_URL", "https://github.com").rstrip("/")
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    run_attempt = os.environ.get("GITHUB_RUN_ATTEMPT", "1")
    sha = os.environ.get("GITHUB_SHA", "")
    event = os.environ.get("GITHUB_EVENT_NAME", "")
    subject = os.environ.get("COMMIT_SUBJECT", "")

    summary_md = build_report_markdown(
        outcomes=outcomes,
        repo=repo,
        server_url=server_url,
        run_id=run_id or "0",
        run_attempt=run_attempt or "1",
        sha=sha or ("0" * 40),
        event=event,
        subject=subject,
        for_issue=False,
    )
    sys.stdout.write(summary_md)
    if args.summary_file:
        with Path(args.summary_file).open("a", encoding="utf-8") as fh:
            fh.write(summary_md)

    if args.post_issue == "true":
        red_md = build_report_markdown(
            outcomes=outcomes,
            repo=repo,
            server_url=server_url,
            run_id=run_id,
            run_attempt=run_attempt,
            sha=sha,
            event=event,
            subject=subject,
            for_issue=True,
        )
        try:
            manage_main_issue(
                all_passed=all_passed,
                red_body=red_md,
                repo=repo,
                server_url=server_url,
                run_id=run_id,
                run_attempt=run_attempt,
                sha=sha,
            )
        except (ValueError, RuntimeError) as exc:
            sys.stderr.write(f"::error::Issue management failed: {exc}\n")
            return 1

    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
