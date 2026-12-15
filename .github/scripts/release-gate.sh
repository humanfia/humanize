#!/usr/bin/env bash
# What a release waits for: the newest `check.yml` run for a push, whose every system passed.
#
#   release-gate.sh main   `main`'s current commit has one, on `main`, completed and successful.
#   release-gate.sh tag    the tagged commit ($GITHUB_SHA) has one, on `main` or on the
#                          `release/X.Y` branch of the tag's `vX.Y.*`.
#
# Asked again for `main` right before each upload, because a push to `main` meanwhile starts a run
# that is not done yet, and a rerun of the same commit is failed or pending until it ends. Nothing
# here compares commits: it asks for the newest run each time. A missing, running, cancelled or
# failed run stops the release. Needs GH_TOKEN, GITHUB_REPOSITORY and `actions: read`.
set -euo pipefail

if [[ "$1" == main ]]; then
  sha="$(gh api "repos/$GITHUB_REPOSITORY/git/ref/heads/main" --jq .object.sha)"
  branches='["main"]'
  what="main ($sha)"
else
  sha="$GITHUB_SHA"
  branches='["main"]'
  if [[ "$GITHUB_REF_NAME" =~ ^v([0-9]+\.[0-9]+)\. ]]; then
    branches="[\"main\", \"release/${BASH_REMATCH[1]}\"]"
  fi
  what="the tagged commit ($sha)"
fi

# The newest run of the commit by its number: a rerun keeps the number and shows its last attempt.
run="$(gh api --paginate "repos/$GITHUB_REPOSITORY/actions/workflows/check.yml/runs?event=push&head_sha=$sha&per_page=100" \
  --jq ".workflow_runs[] | select(.head_branch | IN($branches[])) | [.run_number, .id, .status, .conclusion // \"none\"] | @tsv" \
  | sort -n | tail -n 1)"
if [[ -z "$run" ]]; then
  echo "::error::No check.yml run for a push of $what: a release waits for one that passed."
  exit 1
fi
IFS=$'\t' read -r _ id status conclusion <<< "$run"
if [[ "$status" != completed || "$conclusion" != success ]]; then
  echo "::error::check.yml run $id for $what is $status, $conclusion: a release waits for one that passed."
  exit 1
fi
echo "check.yml run $id for $what passed."
