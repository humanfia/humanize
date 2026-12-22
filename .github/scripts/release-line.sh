#!/usr/bin/env bash
# The release rules, in one place: which versions there are, the branch each is released from,
# what a release line takes once X.Y's first beta is out, pull request title checks, and automatic
# release note generation from Conventional Commits.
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
#                                        goes on; neither the tag nor PyPI has VERSION yet; and on
#                                        `release/X.Y`, every commit since the line's previous release is one it
#                                        takes. Writes `version`, `branch`, `sha`, and `pep440` to $GITHUB_OUTPUT.
#   release-line.sh notes VERSION [SHA]  generates user-facing Markdown release notes for VERSION at SHA
#                                        (default: $GITHUB_SHA or HEAD) from Conventional Commits since the
#                                        previous published release.
#   release-line.sh branch VERSION       the branch VERSION goes on, as GitHub's branches stand now.
#   release-line.sh pypi VERSION [PKG]   the files PyPI holds of PKG (default: hmz) at VERSION, as `sha256  name` lines, sorted.
#   release-line.sh pr-title TITLE       a pull request into main (or any non-release branch): its title must
#                                        be a valid Conventional Commit.
#   release-line.sh pr BASE HEAD TITLE   a pull request into release/X.Y: its title, and every commit in
#                                        BASE..HEAD, each also picked with `git cherry-pick -x` from a commit on
#                                        main (origin/main) that is itself of those types.
#
# Runs in a clone that holds those commits, the release tags and origin/main. `plan`, `notes`, and `branch`
# need GH_TOKEN and GITHUB_REPOSITORY, `contents: read`; `plan` asks pypi.org too. A lookup that fails, or
# does not say, ends it.
set -euo pipefail

conventional='^(feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert)(\(([^()]+)\))?(!)?: (.+)$'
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

# Finds the nearest published GitHub release tag reachable from $1, excluding $2; if $3 is given,
# only tags matching regex $3 are eligible. Prints the tag or nothing.
previous_release() {
  local sha="$1" exclude="$2" eligible="${3:-}" published name
  local -a matches=()
  published="$(gh api --paginate "repos/$GITHUB_REPOSITORY/releases?per_page=100" \
    --jq '.[] | select(.draft == false) | .tag_name')"
  while read -r name; do
    [[ -n "$name" && "$name" != "$exclude" ]] || continue
    if [[ -n "$eligible" && ! "$name" =~ $eligible ]]; then
      continue
    fi
    matches+=("--match=$name")
  done <<< "$published"
  if ((${#matches[@]} == 0)); then
    return 0
  fi
  git describe --tags --abbrev=0 "${matches[@]}" "$sha" 2> /dev/null || true
}

# Generates Markdown release notes for version $1 at commit $2 from Conventional Commits.
generate_notes() {
  local version="$1" sha="$2" tag="v$1" prev="" range commits commit short message subject
  local ctype scope bang desc entry has_any=0
  local -a breaking=() features=() fixes=() perf=() reverts=()
  parse "$version"
  if [[ "$pre" != alpha && ("$patch" != 0 || "$pre" == rc || -z "$pre") ]]; then
    local eligible="^v${line//./\\.}\\.(0(-(beta|rc)\\.[1-9][0-9]*)?|[1-9][0-9]*(-rc\\.[1-9][0-9]*)?)$"
    prev="$(previous_release "$sha" "$tag" "$eligible")"
  fi
  if [[ -z "$prev" ]]; then
    prev="$(previous_release "$sha" "$tag")"
  fi
  if [[ -n "$prev" ]]; then
    range="$prev..$sha"
  else
    range="$sha"
  fi
  commits="$(git rev-list --no-merges --reverse "$range")"
  for commit in $commits; do
    message="$(git log -1 --format=%B "$commit")"
    subject="${message%%$'\n'*}"
    [[ "$subject" =~ $conventional ]] || continue
    ctype="${BASH_REMATCH[1]}"
    scope="${BASH_REMATCH[3]}"
    bang="${BASH_REMATCH[4]}"
    desc="${BASH_REMATCH[5]}"
    short="$(git rev-parse --short "$commit")"
    if [[ -n "$scope" ]]; then
      entry="- **$scope**: $desc ($short)"
    else
      entry="- $desc ($short)"
    fi
    if [[ -n "$bang" ]] || grep -qE '^BREAKING[ -]CHANGE: ' <<< "$message"; then
      breaking+=("$entry")
      continue
    fi
    case "$ctype" in
      feat) features+=("$entry") ;;
      fix) fixes+=("$entry") ;;
      perf) perf+=("$entry") ;;
      revert) reverts+=("$entry") ;;
    esac
  done

  print_section() {
    local heading="$1"
    shift
    (($# > 0)) || return 0
    if ((has_any)); then
      echo ""
    fi
    has_any=1
    echo "### $heading"
    echo ""
    local item
    for item in "$@"; do
      echo "$item"
    done
  }

  print_section "Breaking Changes" ${breaking[@]+"${breaking[@]}"}
  print_section "Features" ${features[@]+"${features[@]}"}
  print_section "Bug Fixes" ${fixes[@]+"${fixes[@]}"}
  print_section "Performance" ${perf[@]+"${perf[@]}"}
  print_section "Reverts" ${reverts[@]+"${reverts[@]}"}

  if ((has_any == 0)); then
    echo "No user-facing changes."
  fi
  if [[ -n "$prev" && -n "${GITHUB_REPOSITORY:-}" ]]; then
    echo ""
    echo "**Full Changelog**: https://github.com/$GITHUB_REPOSITORY/compare/$prev...$tag"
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
    if [[ "$target" == release/* ]]; then
      # The releases of X.Y the gate admits but alphas, as GitHub has published them.
      eligible="^v${line//./\\.}\\.(0(-(beta|rc)\\.[1-9][0-9]*)?|[1-9][0-9]*(-rc\\.[1-9][0-9]*)?)$"
      previous="$(previous_release "$GITHUB_SHA" "$tag" "$eligible")"
      if [[ -z "$previous" ]]; then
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
  notes)
    [[ $# == 2 || $# == 3 ]] || { echo "usage: release-line.sh notes VERSION [SHA]" >&2; exit 2; }
    sha="${3:-${GITHUB_SHA:-HEAD}}"
    sha="$(git rev-parse --verify "${sha}^{commit}")"
    generate_notes "$2" "$sha"
    exit 0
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
  pr-title)
    [[ $# == 2 ]] || { echo "usage: release-line.sh pr-title TITLE" >&2; exit 2; }
    if [[ ! "$2" =~ $conventional ]]; then
      echo "::error::The pull request title must follow Conventional Commits (type(scope)?: description): $2"
      exit 1
    fi
    echo "The pull request title follows Conventional Commits."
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
    echo "usage: release-line.sh plan VERSION | notes VERSION [SHA] | branch VERSION | pypi VERSION | pr-title TITLE | pr BASE HEAD TITLE" >&2
    exit 2
    ;;
esac
if ((refused)); then
  echo "::error::$what: a release line takes only fix, docs, test, ci and revert commits, each picked from main with" \
    "git cherry-pick -x (docs/maintainer/releasing.md)."
  exit 1
fi
echo "Every rule of a release holds."
