#!/usr/bin/env bash
# What a release waits for: a tag an administrator made, and a `full-check.yml` run, the full matrix, that
# passed on the commit the release rests on, its baseline.
#
# The tag `vX.Y.Z` must be annotated; signed, with a signature GitHub verifies; its message exactly
# `vX.Y.Z` and that signature; and tagged by an account, as GitHub names the tagger, with the admin
# permission on the repository. The tagged commit must hold the release's notes,
# `.github/release-notes/X.Y.Z.md`, a regular file of at most 125,000 bytes (GitHub's limit on a
# release's notes), which the release is created with: a tag carries no text of its own.
#
# A release tag is `vX.Y.Z`, `vX.Y.Z-rc.N`, `vX.Y.0-alpha.N` or `vX.Y.0-beta.N`, and its version says
# the branch it goes on: an alpha of X.Y.0, or its first beta (`-beta.1`), on `main`; every other
# version of X.Y on `release/X.Y`, which starts at that first beta.
#
# The tagged commit's newest run on that branch decides, at its newest attempt: a run being rerun is
# not done, and a rerun that fails is red, whatever an earlier attempt said. A first attempt still
# requested, pending or queued is passed over if none of its jobs has started. On `main` any run
# counts, nightly or by hand; on `release/X.Y` only a run that a push to it started, rerun or not.
#
#   release-gate.sh admit                 the gate. The tag first. A tag on a commit of its branch, the
#                                         tip or behind it, rests on that commit's own run there. Any
#                                         other tag is refused: one that is no release tag, whose
#                                         branch does not exist, or whose commit is not on its branch.
#                                         Writes the baseline to $GITHUB_OUTPUT, as `branch` and
#                                         `baseline` (its commit), and the tag object's id as `tag`.
#   release-gate.sh baseline BRANCH SHA   the baseline's newest run still passed: asked again right
#                                         before each upload, of the same commit, so pushes to the
#                                         branch meanwhile do not hold a release up, and a red rerun
#                                         of that commit stops it.
#   release-gate.sh tag OBJECT            the tag still passes, and is still the tag object OBJECT the
#                                         gate admitted: asked again right before each upload.
#
# Runs in a checkout of the tagged commit. Needs GH_TOKEN, GITHUB_REPOSITORY, GITHUB_REF_NAME,
# GITHUB_SHA, `contents: read` and `actions: read`, and jq.
set -euo pipefail

# Whether commit $1's newest run on the branch $2 passed; $3 says what it is, and $4 what to do when it has none.
# A first attempt still requested, pending or queued with no job started -- a run waiting its turn, such as one
# queued behind this very release -- says nothing yet and is passed over; a run being rerun, cancelled or waiting
# for an approval is not. Its jobs decide, as GitHub calls a run `queued` while any job of it waits for a runner,
# even once others ran. A run on a release branch that a push did not start is passed over too. While it looks for
# the run that decides, a run whose branch GitHub does not name stops the release, and so does a run on the branch
# whose trigger GitHub does not name.
passed() {
  local runs id attempt status conclusion counts
  runs="$(gh api --paginate "repos/$GITHUB_REPOSITORY/actions/workflows/full-check.yml/runs?head_sha=$1&per_page=100" \
    --jq ".workflow_runs[] | ((.head_branch | type) != \"string\" or .head_branch == \"\") as \$nameless
      | select(\$nameless or .head_branch == \"$2\")
      | [.run_number, .id, .run_attempt, .status, .conclusion // \"none\",
        if \$nameless or (.event | type) != \"string\" or .event == \"\" then \"unknown\"
        elif .head_branch == \"main\" or .event == \"push\" then \"counts\" else \"other\" end]
      | @tsv" \
    | sort -rn)"
  while IFS=$'\t' read -r _ id attempt status conclusion counts; do
    [[ -n "$id" && "$counts" != other ]] || continue
    if [[ "$counts" != counts ]]; then
      echo "::error::GitHub does not say which branch or trigger full-check.yml run $id for $3 has."
      return 1
    fi
    if [[ "$attempt" == 1 && "$status" =~ ^(requested|pending|queued)$ ]] && ! started "$id"; then
      continue
    fi
    if [[ "$status" != completed || "$conclusion" != success ]]; then
      echo "::error::full-check.yml run $id for $3 is $status, $conclusion: a release waits for one that passed."
      return 1
    fi
    echo "full-check.yml run $id for $3 passed."
    return 0
  done <<< "$runs"
  echo "::error::No full-check.yml run has started for $3: a release waits for one that passed. $4"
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

# Whether the pushed tag is one an administrator made, on the commit this run builds, which holds the release's
# notes; given a tag object's id, the tag must still be that object. Sets `object`, the tag object's id.
released() {
  local notes size=none found said login permission
  notes=".github/release-notes/${GITHUB_REF_NAME#v}.md"
  # A file, neither a directory nor a link, here or above it: the release's text is the commit's own.
  if [[ -f "$notes" && ! -L "$notes" && ! -L .github/release-notes && ! -L .github && -r "$notes" ]]; then
    size="$(wc -c < "$notes")"
  fi
  if [[ ! "$size" =~ ^[[:space:]]*[0-9]+$ ]] || ((size < 1 || size > 125000)); then
    echo "::error::The tagged commit holds no $notes, a regular file of 1 to 125,000 bytes, the release's notes."
    return 1
  fi
  found="$(gh api "repos/$GITHUB_REPOSITORY/git/ref/tags/$GITHUB_REF_NAME" --jq '"\(.object.type) \(.object.sha)"')"
  object="${found#tag }"
  if [[ "$found" != "tag $object" || ! "$object" =~ ^[0-9a-f]{40}$ ]]; then
    echo "::error::$GITHUB_REF_NAME is not an annotated tag (\"$found\"): git tag -s -m vX.Y.Z vX.Y.Z makes one."
    return 1
  fi
  if [[ -n "${1:-}" && "$object" != "$1" ]]; then
    echo "::error::$GITHUB_REF_NAME is now the tag object $object, not $1, the one the gate admitted."
    return 1
  fi
  said="$(gh api "repos/$GITHUB_REPOSITORY/git/tags/$object")"
  # One answer, not none: jq 1.6 takes no input for a true one.
  if ! jq -se --arg tag "$GITHUB_REF_NAME" --arg commit "$GITHUB_SHA" \
    'length == 1 and (.[0] | .tag == $tag and .object.type == "commit" and .object.sha == $commit)' \
    <<< "$said" > /dev/null; then
    echo "::error::The tag object $object is not $GITHUB_REF_NAME on $GITHUB_SHA."
    return 1
  fi
  if ! jq -e '.verification.verified == true' <<< "$said" > /dev/null; then
    echo "::error::GitHub does not verify $GITHUB_REF_NAME's signature ($(jq -r .verification.reason <<< "$said"))."
    return 1
  fi
  # GitHub gives the signature with the message, and on its own: what is left is the whole annotation.
  if ! jq -e --arg tag "$GITHUB_REF_NAME" '.message == ($tag + "\n" + .verification.signature)' <<< "$said" \
    > /dev/null; then
    echo "::error::$GITHUB_REF_NAME's message is not exactly \"$GITHUB_REF_NAME\": the release's text is its notes."
    return 1
  fi
  # shellcheck disable=SC2016 # the query's variables are GraphQL's, not the shell's
  login="$(gh api graphql -f owner="${GITHUB_REPOSITORY%/*}" -f name="${GITHUB_REPOSITORY#*/}" -f oid="$object" \
    -f query='query($owner: String!, $name: String!, $oid: GitObjectID!) { repository(owner: $owner, name: $name) {
      object(oid: $oid) { ... on Tag { tagger { user { login } } } } } }' \
    --jq '.data.repository.object.tagger.user.login // ""')"
  if [[ ! "$login" =~ ^[A-Za-z0-9-]+$ ]]; then
    echo "::error::GitHub names no account for $GITHUB_REF_NAME's tagger (\"$login\")."
    return 1
  fi
  permission="$(gh api "repos/$GITHUB_REPOSITORY/collaborators/$login/permission" --jq .permission)"
  if [[ "$permission" != admin ]]; then
    echo "::error::$GITHUB_REF_NAME's tagger, $login, has the $permission permission, not admin."
    return 1
  fi
  echo "$GITHUB_REF_NAME is the tag object $object, signed by $login, an administrator, with its notes in $notes."
}

case "${1:-}" in
  admit)
    released
    # The branch the tag goes on, by its version. Then whether the tagged commit is on it: the branch exists (GitHub
    # lists every branch whose name starts with the one asked for, so only that very name counts), and the commit is
    # its tip or behind it. A tag anywhere else is refused, and a lookup that fails, or does not say, ends the gate.
    version='^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-(alpha|beta|rc)\.([1-9][0-9]*))?$'
    line="" patch="" pre="" number=""
    if [[ "$GITHUB_REF_NAME" =~ $version ]]; then
      line="${BASH_REMATCH[1]}.${BASH_REMATCH[2]}" patch="${BASH_REMATCH[3]}"
      pre="${BASH_REMATCH[5]}" number="${BASH_REMATCH[6]}"
    fi
    # An alpha or a beta is of X.Y.0: a patch has release candidates at most.
    if [[ -z "$patch" || ("$patch" != 0 && ("$pre" == alpha || "$pre" == beta)) ]]; then
      echo "::error::$GITHUB_REF_NAME is no release tag: vX.Y.Z, vX.Y.Z-rc.N, vX.Y.0-alpha.N or vX.Y.0-beta.N."
      exit 1
    fi
    if [[ "$pre" == alpha || ("$pre" == beta && "$number" == 1) ]]; then
      branch=main hint="Tag a commit of main whose full-check.yml run passed, nightly or by hand."
    else
      branch="release/$line"
      hint="Tag the commit a push to $branch ran full-check.yml on, once that run passed."
    fi
    ref="$(gh api "repos/$GITHUB_REPOSITORY/git/matching-refs/heads/$branch" --jq "if type != \"array\" then \"unknown\"
      elif (all(.[]; type == \"object\" and (.ref | type) == \"string\"
        and (.ref | tostring | startswith(\"refs/heads/$branch\"))) | not) then \"unknown\"
      elif any(.[]; .ref == \"refs/heads/$branch\") then \"exists\" else \"absent\" end")"
    if [[ "$ref" == absent ]]; then
      echo "::error::$branch does not exist: $GITHUB_REF_NAME goes on a commit of it."
      exit 1
    fi
    [[ "$ref" == exists ]] || { echo "::error::GitHub did not say whether $branch exists (\"$ref\")."; exit 1; }
    compared="$(gh api "repos/$GITHUB_REPOSITORY/compare/$GITHUB_SHA...$branch?per_page=1" --jq .status)"
    if [[ "$compared" == behind || "$compared" == diverged ]]; then
      echo "::error::$GITHUB_SHA is not on $branch (its tip or behind it): $GITHUB_REF_NAME goes on a commit of it."
      exit 1
    fi
    [[ "$compared" == identical || "$compared" == ahead ]] \
      || { echo "::error::GitHub did not say where $GITHUB_SHA stands against $branch (\"$compared\")."; exit 1; }
    echo "$GITHUB_SHA is on $branch: its own run there decides."
    passed "$GITHUB_SHA" "$branch" "the tagged commit ($GITHUB_SHA) on $branch" "$hint"
    { echo "branch=$branch"; echo "baseline=$GITHUB_SHA"; echo "tag=$object"; } >> "$GITHUB_OUTPUT"
    ;;
  baseline)
    [[ "${2:-}" =~ ^(main|release/[0-9]+\.[0-9]+)$ && "${3:-}" =~ ^[0-9a-f]{40}$ ]] \
      || { echo "::error::No baseline given: its branch and its commit."; exit 1; }
    passed "$3" "$2" "the release's baseline, $2 at $3" \
      "docs/maintainer/releasing.md says what to do, by whether PyPI has the version yet."
    ;;
  tag)
    [[ "${2:-}" =~ ^[0-9a-f]{40}$ ]] || { echo "::error::No tag object given."; exit 1; }
    released "$2"
    ;;
  *)
    echo "usage: release-gate.sh admit | baseline BRANCH SHA | tag OBJECT" >&2
    exit 2
    ;;
esac
