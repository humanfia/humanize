#!/usr/bin/env bash
# What a release waits for: a `check.yml` run, the full matrix, that passed on the commit the release
# rests on, its baseline. A commit's newest run on the branches it may come from decides, at its
# newest attempt: a run being rerun is not done, and a rerun that fails is red, whatever an earlier
# attempt said. A first attempt still requested, pending or queued is passed over if none of its
# jobs has started. On `main` any run counts, nightly or by hand; on a release branch, only the run
# a push started, rerun or not.
#
#   release-gate.sh admit                 the gate. A tag `vX.Y.*` on a commit of its line's branch
#                                         `release/X.Y` rests on that commit's own run there, and
#                                         `main` is not asked. Any other tag is a tag on `main`: it
#                                         rests on `main`'s current commit, whose run on `main` must
#                                         have passed, and the tagged commit's run, on `main` or on
#                                         `release/X.Y`, must have passed too. Writes the baseline to
#                                         $GITHUB_OUTPUT, as `branch` and `baseline` (its commit).
#   release-gate.sh baseline BRANCH SHA   the baseline's newest run still passed: asked again right
#                                         before each upload, of the same commit, so pushes and merges
#                                         meanwhile do not hold a release up, and a red rerun of that
#                                         commit stops it.
#
# `main`'s current commit may have no run yet: start one with `gh workflow run check.yml --ref main`.
# Needs GH_TOKEN, GITHUB_REPOSITORY, `contents: read` and `actions: read`.
set -euo pipefail

# Whether commit $1's newest run on one of the branches $2 (a JSON list) passed; $3 says what it is, and $4 what
# to do when it has none. A first attempt still requested, pending or queued with no job started -- a run waiting
# its turn, such as one queued behind this very release -- says nothing yet and is passed over; a run being
# rerun, cancelled or waiting for an approval is not. Its jobs decide, as GitHub calls a run `queued` while any
# job of it waits for a runner, even once others ran. A run on a release branch that a push did not start is
# passed over too. While it looks for the run that decides, a run whose branch GitHub does not name stops the
# release, and so does a run on the release branch it asks about whose trigger GitHub does not name.
passed() {
  local runs id attempt status conclusion counts
  runs="$(gh api --paginate "repos/$GITHUB_REPOSITORY/actions/workflows/check.yml/runs?head_sha=$1&per_page=100" \
    --jq ".workflow_runs[] | ((.head_branch | type) != \"string\" or .head_branch == \"\") as \$nameless
      | select(\$nameless or (.head_branch | IN($2[])))
      | [.run_number, .id, .run_attempt, .status, .conclusion // \"none\",
        if \$nameless then \"unknown\" elif .head_branch == \"main\" or .event == \"push\" then \"counts\"
        elif (.event | type) == \"string\" and .event != \"\" then \"other\" else \"unknown\" end]
      | @tsv" \
    | sort -rn)"
  while IFS=$'\t' read -r _ id attempt status conclusion counts; do
    [[ -n "$id" && "$counts" != other ]] || continue
    if [[ "$counts" != counts ]]; then
      echo "::error::GitHub does not say which branch or trigger check.yml run $id for $3 has."
      return 1
    fi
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

# Whether a job of run $1's first attempt has started: one that is not requested, pending, waiting or queued. When
# GitHub cannot say, it has: the run is not passed over.
started() {
  local jobs
  jobs="$(gh api --paginate "repos/$GITHUB_REPOSITORY/actions/runs/$1/attempts/1/jobs?per_page=100" \
    --jq 'if (.jobs | type) != "array" then "unknown"
      else .jobs[] | if .status | IN("requested", "pending", "waiting", "queued") then "waiting" else "started" end
      end' < /dev/null)" || return 0
  [[ -n "$jobs" ]] && grep -qvx waiting <<< "$jobs"
}

case "${1:-}" in
  admit)
    # Whether the tagged commit is on its line's branch: the branch exists (GitHub lists every branch whose name
    # starts with the one asked for, so only that very name counts), and the commit is its tip or behind it. A
    # lookup that fails, or does not say, ends the gate: it never takes a tag for one on main without knowing.
    line="" ref="" compared=""
    if [[ "$GITHUB_REF_NAME" =~ ^v([0-9]+\.[0-9]+)\. ]]; then
      line="release/${BASH_REMATCH[1]}"
      ref="$(gh api "repos/$GITHUB_REPOSITORY/git/matching-refs/heads/$line" --jq "if type != \"array\" then \"unknown\"
        elif (all(.[]; type == \"object\" and (.ref | type) == \"string\"
          and (.ref | tostring | startswith(\"refs/heads/$line\"))) | not) then \"unknown\"
        elif any(.[]; .ref == \"refs/heads/$line\") then \"exists\" else \"absent\" end")"
      [[ "$ref" == exists || "$ref" == absent ]] \
        || { echo "::error::GitHub did not say whether $line exists (\"$ref\")."; exit 1; }
    fi
    if [[ "$ref" == exists ]]; then
      compared="$(gh api "repos/$GITHUB_REPOSITORY/compare/$GITHUB_SHA...$line?per_page=1" --jq .status)"
      [[ "$compared" =~ ^(identical|ahead|behind|diverged)$ ]] \
        || { echo "::error::GitHub did not say where $GITHUB_SHA stands against $line (\"$compared\")."; exit 1; }
    fi
    if [[ "$compared" == identical || "$compared" == ahead ]]; then
      echo "$GITHUB_SHA is on $line: its own run there decides, and main is not asked."
      branch="$line" baseline="$GITHUB_SHA"
      passed "$baseline" "[\"$branch\"]" "the tagged commit ($baseline) on $branch" \
        "Tag the commit a push to $branch ran check.yml on, once that run passed."
    else
      echo "$GITHUB_SHA is on no release branch of $GITHUB_REF_NAME: a tag on main rests on main's current commit."
      branches='["main"]'
      [[ -z "$line" ]] || branches="[\"main\", \"$line\"]"
      branch=main
      baseline="$(gh api "repos/$GITHUB_REPOSITORY/git/ref/heads/main" --jq .object.sha)"
      passed "$baseline" '["main"]' "main's current commit ($baseline)" \
        "Start one with gh workflow run check.yml --ref main if none is waiting, and rerun this job once it passed."
      passed "$GITHUB_SHA" "$branches" "the tagged commit ($GITHUB_SHA)" \
        "Tag a commit whose run passed: one that a run of check.yml on main, or a push to its release branch, ran on."
    fi
    { echo "branch=$branch"; echo "baseline=$baseline"; } >> "$GITHUB_OUTPUT"
    ;;
  baseline)
    [[ "${2:-}" =~ ^(main|release/[0-9]+\.[0-9]+)$ && "${3:-}" =~ ^[0-9a-f]{40}$ ]] \
      || { echo "::error::No baseline given: its branch and its commit."; exit 1; }
    passed "$3" "[\"$2\"]" "the release's baseline, $2 at $3" \
      "docs/maintainer/releasing.md says what to do, by whether PyPI has the version yet."
    ;;
  *)
    echo "usage: release-gate.sh admit | baseline BRANCH SHA" >&2
    exit 2
    ;;
esac
