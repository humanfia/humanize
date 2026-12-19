#!/usr/bin/env bash
# The release rules, in one place: which versions there are, the branch each is released from, and what a release
# line takes once X.Y's first beta is out.
#
# A version is X.Y.Z, X.Y.Z-rc.N, X.Y.0-alpha.N or X.Y.0-beta.N: a patch has no alpha or beta. Its tag is the
# version with a `v`, and PyPI has it in PEP 440 (X.Y.0aN, X.Y.0bN, X.Y.ZrcN, X.Y.Z). An alpha is released from
# `main`, and so is a beta while `release/X.Y` does not exist: the first beta that is released starts the line, at
# its commit. Every later version of X.Y is released from `release/X.Y`.
#
# A release line takes fixes, and the docs, tests and CI that go with them. Each commit is a Conventional Commit of
# type fix, docs, test, ci or revert, neither marked `!` nor carrying a `BREAKING CHANGE` footer: a breaking change
# waits for the next minor or major version. `feat`, `refactor`, `perf` and `style` are no fixes, and `build` and
# `chore` are where dependency upgrades go (`build(deps)`, `chore(deps)`): an upgrade that fixes a vulnerability is
# a `fix(deps)` commit.
#
#   release-line.sh plan VERSION         publish.yml's first step, in a run dispatched on $GITHUB_REF at
#                                        $GITHUB_SHA: VERSION is a version; the run's ref is the branch VERSION
#                                        goes on; neither the tag nor PyPI has VERSION yet; the commit holds the
#                                        release's notes, `.github/release-notes/VERSION.md`, a regular file of 1
#                                        to 125,000 bytes (GitHub's limit on a release's notes); and on
#                                        `release/X.Y`, every commit since the line's previous release is one it
#                                        takes. The previous release is the nearest release of X.Y, but an alpha,
#                                        that GitHub has published and the commit holds, tagged with or without a
#                                        message (releases up to 0.4.0 had none): a tag whose run failed has no
#                                        release, so what it held is checked again. Writes `version`, `branch` and
#                                        `sha`, and `pep440` (the version as PyPI writes it), to $GITHUB_OUTPUT.
#   release-line.sh branch VERSION       the branch VERSION goes on, as GitHub's branches stand now.
#   release-line.sh pypi VERSION [PKG]   the files PyPI holds of PKG (default: hmz) at VERSION, as `sha256  name` lines, sorted.
#   release-line.sh pr BASE HEAD TITLE   a pull request into release/X.Y: its title, and every commit in
#                                        BASE..HEAD, each also picked with `git cherry-pick -x` from a commit on
#                                        main (origin/main) that is itself of those types: the last
#                                        `(cherry picked from commit ...)` line names it. A commit comes into the
#                                        line through its pull request, so only that asks where it came from.
#
# Runs in a clone that holds those commits, the release tags and origin/main. `plan` and `branch` need GH_TOKEN and
# GITHUB_REPOSITORY, `contents: read`; `plan` asks pypi.org too. A lookup that fails, or does not say, ends it.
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

# Sets `line` (X.Y), `patch` and `pre` (alpha, beta, rc or nothing) from the version $1, or refuses it.
parse() {
  local version='^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-(alpha|beta|rc)\.[1-9][0-9]*)?$'
  line="" patch="" pre=""
  if [[ "$1" =~ $version ]]; then
    line="${BASH_REMATCH[1]}.${BASH_REMATCH[2]}" patch="${BASH_REMATCH[3]}" pre="${BASH_REMATCH[5]}"
  fi
  if [[ -z "$patch" || ("$patch" != 0 && ("$pre" == alpha || "$pre" == beta)) ]]; then
    echo "::error::$1 is no release version: X.Y.Z, X.Y.Z-rc.N, X.Y.0-alpha.N or X.Y.0-beta.N."
    exit 1
  fi
}

# Whether the ref $1 (`heads/<branch>` or `tags/<tag>`) exists on GitHub: `exists` or `absent`, or the run ends.
# GitHub lists every ref whose name starts with the one asked for, so only that very name counts.
exists() {
  local said
  said="$(gh api "repos/$GITHUB_REPOSITORY/git/matching-refs/$1" --jq "if type != \"array\" then \"unknown\"
    elif (all(.[]; type == \"object\" and (.ref | type) == \"string\"
      and (.ref | tostring | startswith(\"refs/$1\"))) | not) then \"unknown\"
    elif any(.[]; .ref == \"refs/$1\") then \"exists\" else \"absent\" end")"
  if [[ "$said" != exists && "$said" != absent ]]; then
    echo "::error::GitHub did not say whether $1 exists." >&2
    exit 1
  fi
  echo "$said"
}

# Sets `held`, the files PyPI holds of package $2 (default `hmz`) at version $1 as `sha256  name` lines, sorted;
# `listed`, whether PyPI has a release of it at all, files or none; and `pep440`, the version as PyPI writes it.
pypi() {
  local answer status body pkg="${2:-hmz}"
  parse "$1"
  pep440="${1/-alpha./a}" && pep440="${pep440/-beta./b}" && pep440="${pep440/-rc./rc}"
  status=none
  if answer="$(curl -s -w '\n%{http_code}' "https://pypi.org/pypi/$pkg/$pep440/json")"; then
    status="${answer##*$'\n'}" body="${answer%$'\n'*}"
  fi
  held="" listed=false
  if [[ "$status" == 200 ]] && jq -se 'length == 1 and (.[0] | type == "object" and (.urls | type) == "array"
    and all(.urls[]; (.filename | type) == "string" and (.digests.sha256 | type) == "string"))' <<< "$body" \
    > /dev/null; then
    held="$(jq -r '.urls[] | "\(.digests.sha256)  \(.filename)"' <<< "$body" | sort)" listed=true
  elif [[ "$status" != 404 ]]; then
    echo "::error::PyPI did not say which files of $pkg $pep440 it holds (HTTP $status, or not its JSON)."
    exit 1
  fi
}

# Sets `target`, the branch the version $1 goes on, as GitHub's branches stand now.
decide() {
  local cut
  parse "$1"
  target="release/$line"
  if [[ "$pre" == alpha ]]; then
    target=main
  elif [[ "$pre" == beta ]]; then
    cut="$(exists "heads/release/$line")"
    [[ "$cut" == exists ]] || target=main
  fi
}

case "${1:-}" in
  plan)
    [[ $# == 2 ]] || { echo "usage: release-line.sh plan VERSION" >&2; exit 2; }
    version="$2" tag="v$2"
    decide "$version"
    if [[ "$GITHUB_REF" != "refs/heads/$target" ]]; then
      echo "::error::$version is released from $target: dispatch the run there (--ref $target), not on $GITHUB_REF."
      exit 1
    fi
    found="$(exists "tags/$tag")"
    if [[ "$found" != absent ]]; then
      echo "::error::$tag exists already: a version is released once."
      exit 1
    fi
    pypi "$version"
    if $listed; then
      echo "::error::PyPI has hmz $pep440 already: a version is released once."
      exit 1
    fi
    # A file, neither a directory nor a link, here or above it: the release's text is the commit's own.
    notes=".github/release-notes/$version.md" size=none
    if [[ -f "$notes" && ! -L "$notes" && ! -L .github/release-notes && ! -L .github && -r "$notes" ]]; then
      size="$(wc -c < "$notes")"
    fi
    if [[ ! "$size" =~ ^[[:space:]]*[0-9]+$ ]] || ((size < 1 || size > 125000)); then
      echo "::error::The commit holds no $notes, a regular file of 1 to 125,000 bytes, the release's notes."
      exit 1
    fi
    if [[ "$target" == release/* ]]; then
      # The releases of X.Y the gate admits but alphas, as GitHub has published them.
      eligible="^v${line//./\\.}\\.(0(-(beta|rc)\\.[1-9][0-9]*)?|[1-9][0-9]*(-rc\\.[1-9][0-9]*)?)$"
      published="$(gh api --paginate "repos/$GITHUB_REPOSITORY/releases?per_page=100" \
        --jq '.[] | select(.draft == false) | .tag_name')"
      matches=()
      while read -r name; do
        [[ ! "$name" =~ $eligible || "$name" == "$tag" ]] || matches+=("--match=$name")
      done <<< "$published"
      if ((${#matches[@]} == 0)) \
        || ! previous="$(git describe --tags --abbrev=0 "${matches[@]}" "$GITHUB_SHA" 2> /dev/null)"; then
        echo "::error::$version follows no published release of $line on $target, which its first beta starts."
        exit 1
      fi
      echo "$version follows $previous, the line's previous release."
      check "$previous..$GITHUB_SHA"
      what="$version carries more than fixes since $previous"
    fi
    if ((refused == 0)); then
      { echo "version=$version"; echo "branch=$target"; echo "sha=$GITHUB_SHA"; echo "pep440=$pep440"; } \
        >> "$GITHUB_OUTPUT"
    fi
    ;;
  branch)
    [[ $# == 2 ]] || { echo "usage: release-line.sh branch VERSION" >&2; exit 2; }
    decide "$2"
    echo "$target"
    exit 0
    ;;
  pypi)
    [[ $# == 2 || $# == 3 ]] || { echo "usage: release-line.sh pypi VERSION [PACKAGE]" >&2; exit 2; }
    pypi "$2" "${3:-hmz}"
    [[ -z "$held" ]] || echo "$held"
    exit 0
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
    echo "usage: release-line.sh plan VERSION | branch VERSION | pypi VERSION | pr BASE HEAD TITLE" >&2
    exit 2
    ;;
esac
if ((refused)); then
  echo "::error::$what: a release line takes only fix, docs, test, ci and revert commits, each picked from main with" \
    "git cherry-pick -x (docs/maintainer/releasing.md)."
  exit 1
fi
echo "Every rule of a release holds."
