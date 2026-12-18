#!/usr/bin/env bash
# What a release line takes once X.Y's first beta is out: fixes, and the docs, tests and CI that go with them.
# Each commit is a Conventional Commit of type fix, docs, test, ci or revert, neither marked `!` nor carrying a
# `BREAKING CHANGE` footer: a breaking change waits for the next minor or major version. `feat`, `refactor`,
# `perf` and `style` are no fixes, and `build` and `chore` are where dependency upgrades go (`build(deps)`,
# `chore(deps)`): an upgrade that fixes a vulnerability is a `fix(deps)` commit.
#
#   release-line.sh tag                  publish.yml's gate, for $GITHUB_REF_NAME on $GITHUB_SHA, a version that
#                                        goes on release/X.Y: every commit since the line's previous release,
#                                        the nearest tag of a release of X.Y, but an alpha, that GitHub has
#                                        published and the tagged commit holds; never the tag itself, which
#                                        GitHub may have published already when its gate runs again. A tag that
#                                        was refused, or whose run failed, has no release, so what it held is
#                                        checked again; an alpha is before the freeze, so the first beta's
#                                        release is the first a later version can follow.
#   release-line.sh pr BASE HEAD TITLE   a pull request into release/X.Y: its title, and every commit in
#                                        BASE..HEAD, each also picked with `git cherry-pick -x` from a commit on
#                                        main (origin/main) that is itself of those types: the last
#                                        `(cherry picked from commit ...)` line names it. A commit comes into the
#                                        line through its pull request, so only that asks where it came from.
#
# Runs in a clone that holds those commits, the release tags and origin/main. `tag` needs GH_TOKEN and
# GITHUB_REPOSITORY, `contents: read`, to list the releases.
set -euo pipefail

allowed='^(fix|docs|test|ci|revert)(\([^()]+\))?: '
refused=0

# Whether the commit message $1 is of a type a release line takes.
fix() { [[ "$1" =~ $allowed ]] && ! grep -qE '^BREAKING[ -]CHANGE: ' <<< "$1"; }

# Whether each commit in the range $1 is one a release line takes; given $2, each must also be picked from such a
# commit on main. A range git cannot read ends the check: it never passes for want of commits.
check() {
  local commits commit message subject source origin
  commits="$(git rev-list --reverse "$1")"
  for commit in $commits; do
    message="$(git log -1 --format=%B "$commit")"
    subject="${message%%$'\n'*}"
    if ! fix "$message"; then
      echo "$commit is not a fix, docs, test, ci or revert commit: $subject"
      refused=1
    fi
    [[ -n "${2:-}" ]] || continue
    source="$(sed -nE 's/^\(cherry picked from commit ([0-9a-f]{40})\)$/\1/p' <<< "$message" | tail -n 1)"
    if [[ -z "$source" ]] || ! git merge-base --is-ancestor "$source" origin/main 2> /dev/null; then
      echo "$commit is not picked from a commit on main with git cherry-pick -x: $subject"
      refused=1
      continue
    fi
    origin="$(git log -1 --format=%B "$source")"
    if ! fix "$origin"; then
      echo "$commit is picked from $source, which is not a fix, docs, test, ci or revert commit: $subject"
      refused=1
    fi
  done
}

case "${1:-}" in
  tag)
    [[ "$GITHUB_REF_NAME" =~ ^v([0-9]+\.[0-9]+)\. ]] || { echo "::error::$GITHUB_REF_NAME names no line."; exit 1; }
    line="${BASH_REMATCH[1]}"
    # The tags the gate admits for X.Y, but alphas.
    eligible="^v${line//./\\.}\\.(0|[1-9][0-9]*)(-(beta|rc)\\.[1-9][0-9]*)?$"
    published="$(gh api --paginate "repos/$GITHUB_REPOSITORY/releases?per_page=100" \
      --jq '.[] | select(.draft == false) | .tag_name')"
    matches=()
    while read -r name; do
      [[ ! "$name" =~ $eligible || "$name" == "$GITHUB_REF_NAME" ]] || matches+=("--match=$name")
    done <<< "$published"
    if ((${#matches[@]} == 0)) \
      || ! previous="$(git describe --tags --abbrev=0 "${matches[@]}" "$GITHUB_SHA" 2> /dev/null)"; then
      echo "::error::$GITHUB_REF_NAME follows no published release of $line:" \
        "release/$line starts at $line's first beta."
      exit 1
    fi
    echo "$GITHUB_REF_NAME follows $previous, the line's previous release."
    check "$previous..$GITHUB_SHA"
    what="$GITHUB_REF_NAME carries more than fixes since $previous"
    ;;
  pr)
    [[ $# == 4 && "$2" =~ ^[0-9a-f]{40}$ && "$3" =~ ^[0-9a-f]{40}$ ]] \
      || { echo "usage: release-line.sh pr BASE HEAD TITLE, BASE and HEAD full commit ids" >&2; exit 2; }
    if [[ ! "$4" =~ $allowed ]]; then
      echo "The title is not a fix, docs, test, ci or revert commit's: $4"
      refused=1
    fi
    check "$2..$3" picked
    what="This pull request brings a release line more than fixes picked from main"
    ;;
  *)
    echo "usage: release-line.sh tag | pr BASE HEAD TITLE" >&2
    exit 2
    ;;
esac
if ((refused)); then
  echo "::error::$what: a release line takes only fix, docs, test, ci and revert commits, each picked from main with" \
    "git cherry-pick -x (docs/maintainer/releasing.md)."
  exit 1
fi
echo "Every commit is one a release line takes."
