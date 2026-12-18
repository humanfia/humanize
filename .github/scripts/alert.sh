#!/usr/bin/env bash
# alert.yml's step: whether `main` is red, said in an issue. Whichever `full-check.yml` run on `main`
# ended, this looks at the newest one, nightly or by hand, at its newest attempt, and does nothing
# while that one is still running or waiting its turn. Once it has ended in failure, cancellation,
# timeout or startup failure, it opens the issue, or comments on the one that is open, once for that
# attempt; once it has passed, it closes the issue. Any other conclusion says nothing either way.
# A first attempt that ended so only because no runner took its jobs, as GitHub's own annotation on
# each of them says, has its failed jobs rerun once instead, and nothing is posted: the rerun is
# noted in this job's summary. A rerun that cannot be made, or confirmed, is told as any other end.
#
# What it posts is the fixed text below, and each field it fills in is checked against its form
# before anything is posted: the run's id and attempt (numbers), its commit (a full sha), its
# conclusion (one of GitHub's) and its URL (built from the id, in this repository). Which jobs
# failed, and why, is read on the run's page: none of it is posted. A field not of its form posts
# nothing and fails the job.
#
# Needs GH_TOKEN, GITHUB_REPOSITORY, GITHUB_STEP_SUMMARY, `actions: write`, `checks: read` and
# `issues: write`.
set -euo pipefail
# Byte for byte: a range such as [0-9a-f] below holds those characters alone, whatever the locale.
LC_ALL=C

# The issue: the one open under this title that this workflow's token opened.
TITLE="main is red: full-check.yml did not pass"
AUTHOR="github-actions[bot]"
# GitHub's conclusions of a run.
CONCLUSIONS="success|failure|cancelled|timed_out|startup_failure|action_required|neutral|skipped|stale"

# Ends the job before anything is posted: the newest run gives its $1 as something other than $2.
refuse() {
  echo "::error::The newest full-check.yml run on main gives its $1 as something other than $2: nothing is posted."
  exit 1
}

# Whether no runner took any job of run $1's first attempt that failed or was cancelled, and there
# is one at least: each has no runner, and the one failure GitHub annotated it with is that none was
# acquired. A job a runner took, one cancelled by hand or by a newer run (each a failure annotated
# so), one that failed for any other reason, or one whose annotations cannot be read says no, and so
# does a run with no such job.
runnerless() {
  local jobs job said
  jobs="$(gh api --paginate "repos/$GITHUB_REPOSITORY/actions/runs/$1/attempts/1/jobs?per_page=100" \
    --jq '.jobs[] | select(.conclusion == "failure" or .conclusion == "cancelled")
      | if (.runner_id // 0) == 0 and (.runner_name // "") == "" then .id else "taken" end')" || return 1
  [[ -n "$jobs" ]] || return 1
  while read -r job; do
    [[ "$job" =~ ^[1-9][0-9]*$ ]] || return 1
    said="$(gh api --paginate "repos/$GITHUB_REPOSITORY/check-runs/$job/annotations?per_page=100" \
      --jq '.[] | select(.annotation_level == "failure")
        | if .message == "The job was not acquired by Runner of type hosted even after multiple attempts"
          then "runnerless" else "failed" end')" || return 1
    [[ "$said" == *runnerless* && "$said" != *failed* ]] || return 1
  done <<< "$jobs"
}

# Reruns the failed jobs of run $1, and whether GitHub took the request and shows the run's second
# attempt within a few seconds.
rerun() {
  local tries shown
  gh api -X POST "repos/$GITHUB_REPOSITORY/actions/runs/$1/rerun-failed-jobs" --silent || return 1
  for tries in 1 2 3 4 5; do
    shown="$(gh api "repos/$GITHUB_REPOSITORY/actions/runs/$1" \
      --jq 'if .run_attempt == 2 then "rerun" elif .run_attempt == 1 then "waiting" else "" end')" \
      || return 1
    case "$shown" in
      rerun) return 0 ;;
      waiting) [[ "$tries" == 5 ]] || sleep 2 ;;
      *) return 1 ;;
    esac
  done
  return 1
}

# The newest run on main, nightly or by hand, at its newest attempt.
run="$(gh api "repos/$GITHUB_REPOSITORY/actions/workflows/full-check.yml/runs?branch=main&per_page=1" \
  --jq '.workflow_runs[0] // empty')"
[[ -n "$run" ]] || exit 0
# The run's field $1 as JSON, which keeps a string's quotes and spells out every character in it,
# so that a check of it sees the field whole.
field() {
  jq -c --arg name "$1" '.[$name]' <<< "$run"
}
status="$(field status)"
[[ "$status" == '"completed"' ]] || exit 0

id="$(field id)"
attempt="$(field run_attempt)"
sha="$(field head_sha)"
conclusion="$(field conclusion)"
[[ "$id" =~ ^[1-9][0-9]*$ ]] || refuse id "a number"
[[ "$attempt" =~ ^[1-9][0-9]*$ ]] || refuse attempt "a number"
[[ "$sha" =~ ^\"[0-9a-f]{40}\"$ ]] || refuse commit "a full sha"
[[ "$conclusion" =~ ^\"($CONCLUSIONS)\"$ ]] || refuse conclusion "one of GitHub's"
# Of its form, each string holds no quote but its own two.
sha="${sha//\"/}"
conclusion="${conclusion//\"/}"
case "$conclusion" in
  success | failure | cancelled | timed_out | startup_failure) ;;
  *) exit 0 ;;
esac
url="https://github.com/$GITHUB_REPOSITORY/actions/runs/$id"
# Every post names its attempt so: an attempt is told once, however many alerts look at it.
told="(run $id attempt $attempt)"

issue="$(gh api --paginate "repos/$GITHUB_REPOSITORY/issues?state=open&per_page=100" \
  --jq ".[] | select(.pull_request == null and .user.login == \"$AUTHOR\" and .title == \"$TITLE\")
    | .number")"
issue="${issue%%$'\n'*}"
# What this workflow posted on the issue already: its body and the workflow's own comments.
said=""
if [[ -n "$issue" ]]; then
  body="$(gh api "repos/$GITHUB_REPOSITORY/issues/$issue" --jq .body)"
  comments="$(gh api --paginate "repos/$GITHUB_REPOSITORY/issues/$issue/comments?per_page=100" \
    --jq ".[] | select(.user.login == \"$AUTHOR\") | .body")"
  said="$body"$'\n'"$comments"
fi

if [[ "$conclusion" == success ]]; then
  [[ -n "$issue" ]] || exit 0
  # A close that failed after its comment is tried again, without the comment.
  if [[ "$said" != *"$told"* ]]; then
    gh api -X POST "repos/$GITHUB_REPOSITORY/issues/$issue/comments" --silent \
      -f body="The newest full-check.yml run on main, on commit $sha, passed $told: $url"
  fi
  gh api -X PATCH "repos/$GITHUB_REPOSITORY/issues/$issue" --silent -f state=closed
  exit 0
fi

[[ "$said" != *"$told"* ]] || exit 0
# A first attempt not told yet, whose every unsuccessful job no runner took, is rerun instead.
if [[ "$attempt" == 1 ]] && runnerless "$id" && rerun "$id"; then
  note="No runner took the jobs that did not pass in the first attempt of the newest full-check.yml run on"
  note+=" main, on commit $sha, which ended with the conclusion $conclusion (run $id attempt 1):"
  note+=" they are rerun, as attempt 2: $url"
  echo "$note"
  echo "$note" >> "$GITHUB_STEP_SUMMARY"
  exit 0
fi
text="The newest full-check.yml run on main, on commit $sha, ended with the conclusion $conclusion $told: $url"
text+=$'\n\n'"Which jobs did not pass, and why, is on the run's page, where a job that no runner took can be rerun."
text+=" This issue is closed once the newest full-check.yml run on main passes."
if [[ -n "$issue" ]]; then
  gh api -X POST "repos/$GITHUB_REPOSITORY/issues/$issue/comments" --silent -f body="$text"
else
  gh api -X POST "repos/$GITHUB_REPOSITORY/issues" --silent -f title="$TITLE" -f body="$text"
fi
