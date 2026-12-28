#!/usr/bin/env bash
# The release rules, in one place: which versions there are, the branch each is released from,
# pull request title checks, and automatic release note generation from Conventional Commits.
#
# A version is X.Y.Z or X.Y.0-beta.N: a patch has no beta. Its tag is the version with a `v`,
# and PyPI has it in PEP 440 (X.Y.0bN, X.Y.Z). Every version of X.Y -- including its first beta --
# is released from `release/X.Y`, which a maintainer cuts from `main`.
#
#   release-line.sh plan VERSION         publish.yml's first step, in a run dispatched on $GITHUB_REF at
#                                        $GITHUB_SHA: VERSION is a version; the run's ref is `release/X.Y`;
#                                        and neither the tag nor PyPI has VERSION yet, of any package. Writes `version`,
#                                        `branch`, `sha`, and `pep440` to $GITHUB_OUTPUT.
#   release-line.sh notes VERSION [SHA]  generates user-facing Markdown release notes for VERSION at SHA
#                                        (default: $GITHUB_SHA or HEAD) from Conventional Commits since the
#                                        previous published release.
#   release-line.sh branch VERSION       the branch VERSION goes on (`release/X.Y`).
#   release-line.sh pypi VERSION [PKG]   the files PyPI holds of PKG (default: hmz) at VERSION, as `sha256  name` lines, sorted.
#   release-line.sh packages             the packages a release is on PyPI, one a line.
#   release-line.sh pr-title TITLE       a pull request's title must be a valid Conventional Commit.
#
# Runs in a clone that holds the release commits and tags. `plan` and `notes` need GH_TOKEN and
# GITHUB_REPOSITORY, `contents: read`; `plan` asks pypi.org too. A lookup that fails, or does not
# say, ends it.
set -euo pipefail

packages=(hmz hmz-flowrt hmz-coganchor hmz-drivers hmz-daemon hmz-cli hmz-tui hmz-sdk hmz-web)

conventional='^(feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert)(\(([^()]+)\))?(!)?: (.+)$'

# Sets `line` (X.Y), `patch` and `pre` (beta or nothing) from the version $1, or refuses it.
parse() {
  local version='^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-(beta)\.[1-9][0-9]*)?$'
  line="" patch="" pre=""
  if [[ "$1" =~ $version ]]; then
    line="${BASH_REMATCH[1]}.${BASH_REMATCH[2]}" patch="${BASH_REMATCH[3]}" pre="${BASH_REMATCH[5]}"
  fi
  if [[ -z "$patch" || ("$patch" != 0 && -n "$pre") ]]; then
    echo "::error::$1 is no release version: X.Y.Z or X.Y.0-beta.N."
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
  pep440="${1/-beta./b}"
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

# Sets `target`, the branch the version $1 goes on: always `release/X.Y`.
decide() {
  parse "$1"
  target="release/$line"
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
  if [[ "$patch" != 0 || -z "$pre" ]]; then
    local eligible="^v${line//./\\.}\\.(0(-beta\\.[1-9][0-9]*)?|[1-9][0-9]*)$"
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
    # Every one: a release that failed half-way has left some there, and `hmz` is the last.
    for pkg in "${packages[@]}"; do
      pypi "$version" "$pkg"
      if $listed; then
        echo "::error::PyPI has $pkg $pep440 already: a version is released once."
        exit 1
      fi
    done
    { echo "version=$version"; echo "branch=$target"; echo "sha=$GITHUB_SHA"; echo "pep440=$pep440"; } \
      >> "$GITHUB_OUTPUT"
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
  packages)
    [[ $# == 1 ]] || { echo "usage: release-line.sh packages" >&2; exit 2; }
    printf '%s\n' "${packages[@]}"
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
  *)
    echo "usage: release-line.sh plan VERSION | notes VERSION [SHA] | branch VERSION | pypi VERSION [PKG] | packages | pr-title TITLE" >&2
    exit 2
    ;;
esac
echo "Every rule of a release holds."
