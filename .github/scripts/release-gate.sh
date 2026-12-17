#!/usr/bin/env bash
# What a release waits for: a `check.yml` run, the full matrix, that passed. A commit's newest run
# on the branches it may come from decides, at its newest attempt: a run being rerun is not done,
# and a rerun that fails is red, whatever an earlier attempt said. A first attempt still
# requested, pending or queued is passed over if none of its jobs has started.
#
#   release-gate.sh main            `main`'s current commit has one on `main`. That commit is the
#                                   release's baseline, written to $GITHUB_OUTPUT as `baseline`.
#   release-gate.sh baseline SHA    the baseline's newest run on `main` still passed: asked again
#                                   right before each upload, of the same commit, so merges meanwhile
#                                   do not hold a release up and a red rerun of that commit stops it.
#   release-gate.sh tag             the tagged commit ($GITHUB_SHA) has one, on `main` or on the
#                                   `release/X.Y` branch of the tag's `vX.Y.*`.
#
# `check.yml` runs nightly and by hand, so `main`'s current commit may have none yet: start one with
# `gh workflow run check.yml --ref main`. Needs GH_TOKEN, GITHUB_REPOSITORY and `actions: read`.
set -euo pipefail

# Whether commit $1's newest run on one of the branches $2 (a JSON list) passed; $3 says what it is, and $4 what
# to do when it has none. A first attempt still requested, pending or queued with no job started -- a run waiting
# its turn, such as a nightly one queued behind this very release -- says nothing yet and is passed over; a run
# being rerun, cancelled or waiting for an approval is not. Its jobs decide, as GitHub calls a run `queued` while
# any job of it waits for a runner, even once others ran.
passed() {
  local runs id attempt status conclusion
  runs="$(gh api --paginate "repos/$GITHUB_REPOSITORY/actions/workflows/check.yml/runs?head_sha=$1&per_page=100" \
    --jq ".workflow_runs[] | select(.head_branch | IN($2[]))
      | [.run_number, .id, .run_attempt, .status, .conclusion // \"none\"] | @tsv" \
    | sort -rn)"
  while IFS=$'\t' read -r _ id attempt status conclusion; do
    [[ -n "$id" ]] || continue
    if [[ "$attempt" == 1 && "$status" =~ ^(requested|pending|queued)$ ]] && ! started "$id"; then
      continue
    fi
    if [[ "$status" != completed || "$conclusion" != success ]]; then
      echo "::error::check.yml run $id for $3 is $status, $conclusion: a release waits for one that passed."
      return 1
    fi
    echo "check.yml run $id for $3 passed."
    return 0
  done <<< "$runs"
  echo "::error::No check.yml run has started for $3: a release waits for one that passed. $4"
  return 1
}

# Whether a job of run $1's first attempt has started. When GitHub cannot say, it has: the run is not passed over.
started() {
  local jobs
  jobs="$(gh api --paginate "repos/$GITHUB_REPOSITORY/actions/runs/$1/attempts/1/jobs?per_page=100" \
    --jq '.jobs[] | select(.status == "in_progress" or .status == "completed") | .id' < /dev/null)" || return 0
  [[ -n "$jobs" ]]
}

case "${1:-}" in
  main)
    sha="$(gh api "repos/$GITHUB_REPOSITORY/git/ref/heads/main" --jq .object.sha)"
    passed "$sha" '["main"]' "main's current commit ($sha)" \
      "Start one with gh workflow run check.yml --ref main if none is waiting, and rerun this job once it passed."
    echo "baseline=$sha" >> "$GITHUB_OUTPUT"
    ;;
  baseline)
    [[ "${2:-}" =~ ^[0-9a-f]{40}$ ]] || { echo "::error::No baseline commit given."; exit 1; }
    passed "$2" '["main"]' "the release's baseline, main at $2" \
      "docs/maintainer/releasing.md says what to do, by whether PyPI has the version yet."
    ;;
  tag)
    branches='["main"]'
    if [[ "$GITHUB_REF_NAME" =~ ^v([0-9]+\.[0-9]+)\. ]]; then
      branches="[\"main\", \"release/${BASH_REMATCH[1]}\"]"
    fi
    passed "$GITHUB_SHA" "$branches" "the tagged commit ($GITHUB_SHA)" \
      "Tag a commit whose run passed: the one a run of check.yml on main or on the release branch ran on."
    ;;
  *)
    echo "usage: release-gate.sh main | baseline SHA | tag" >&2
    exit 2
    ;;
esac
