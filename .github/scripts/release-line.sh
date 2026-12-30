#!/usr/bin/env bash
# The release rules, in one place: which version comes next, the branch each is released from,
# pull request title checks, and automatic release note generation from Conventional Commits.
#
# A release is asked for by its line, X.Y, and its stage, `alpha`, `beta` or `release`; the rest of the
# version follows. It is X.Y.0-alpha.N, X.Y.0-beta.N or X.Y.Z: a patch has no pre-release. Its tag is
# the version with a `v`, and PyPI has it in PEP 440 (X.Y.0aN, X.Y.0bN, X.Y.Z). Several lines go on side
# by side. What a line has had is what has a tag or is on PyPI, where a release that failed half-way
# may have left some of its packages: either way the number is taken.
#
# An alpha goes from `main`, and a beta or a stable release from `release/X.Y`. Whoever releases picks no
# branch: the run on `main` sends what goes from another there, and cuts it for the line's first beta.
#
#   release-line.sh plan X.Y STAGE       publish.yml's first step, in a run dispatched on $GITHUB_REF at
#                                        $GITHUB_SHA. It refuses a new line that is not the minor after one
#                                        there is, nor the X.0 after a major there is; a stage before the one
#                                        the line is at; and a stable release of a line that has had no beta.
#                                        On the branch STAGE goes from, it tells the version, the next of
#                                        STAGE in the line, and writes `version`, `sha` and `pep440` to
#                                        $GITHUB_OUTPUT, unless the commit has been released at STAGE of the
#                                        line or the version is taken after all. On `main`, for another
#                                        branch, it writes that `branch`, and `cut`: whether to cut it.
#   release-line.sh send X.Y STAGE BRANCH CUT
#                                        dispatches publish.yml with X.Y and STAGE on BRANCH, first cut at
#                                        $GITHUB_SHA where CUT is `true` and it is not there. Needs
#                                        `contents: write` and `actions: write`.
#   release-line.sh notes VERSION [SHA]  generates user-facing Markdown release notes for VERSION at SHA
#                                        (default: $GITHUB_SHA or HEAD) from Conventional Commits since the
#                                        previous published release.
#   release-line.sh pypi VERSION [PKG]   the files PyPI holds of PKG (default: hmz) at VERSION, as `sha256  name` lines, sorted.
#   release-line.sh packages             the packages a release is on PyPI, one a line.
#   release-line.sh pr-title TITLE       a pull request's title must be a valid Conventional Commit.
#
# Runs in a clone that holds the release commits and tags. `plan` and `notes` need GH_TOKEN and
# GITHUB_REPOSITORY, `contents: read`; `plan` asks pypi.org too. A lookup that fails, or does not
# say, ends it.
set -euo pipefail

packages=(hmz hmz-core hmz-coganchor hmz-daemon hmz-connector-stdio hmz-connector-tcp hmz-connector-p2p hmz-cli
  hmz-tui hmz-sdk hmz-web)

conventional='^(feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert)(\(([^()]+)\))?(!)?: (.+)$'

# Sets `line` (X.Y), `patch`, `pre` (alpha, beta or nothing) and `number`, that of the pre-release, from the
# version $1; or is false, where it is none.
split() {
  local version='^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-(alpha|beta)\.([1-9][0-9]*))?$'
  line="" patch="" pre="" number=""
  [[ "$1" =~ $version ]] || return 1
  line="${BASH_REMATCH[1]}.${BASH_REMATCH[2]}" patch="${BASH_REMATCH[3]}"
  pre="${BASH_REMATCH[5]}" number="${BASH_REMATCH[6]}"
  [[ "$patch" == 0 || -z "$pre" ]]
}

# Sets what `split` does, or refuses the version $1.
parse() {
  if ! split "$1"; then
    echo "::error::$1 is no release version: X.Y.Z, X.Y.0-alpha.N or X.Y.0-beta.N."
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

# Asks PyPI for $1, in the form $2 where one is given: sets `status`, the HTTP status or `none`, and `body`.
ask() {
  local answer
  status=none body=""
  if answer="$(curl -s -w '\n%{http_code}' ${2:+-H "Accept: $2"} "https://pypi.org/$1")"; then
    status="${answer##*$'\n'}" body="${answer%$'\n'*}"
  fi
}

# Sets `held`, the files PyPI holds of package $2 (default `hmz`) at version $1 as `sha256  name` lines, sorted;
# `listed`, whether PyPI has a release of it at all, files or none; and `pep440`, the version as PyPI writes it.
pypi() {
  local status body pkg="${2:-hmz}"
  parse "$1"
  pep440="${1/-alpha./a}" pep440="${pep440/-beta./b}"
  ask "pypi/$pkg/$pep440/json"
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

# Sets `taken`, every version there has been, one a line and some twice: those with a tag, and those
# PyPI lists of any package, which has none of one that was never released.
had() {
  local status body pkg
  taken="$(git tag --list 'v*' | sed 's/^v//')"
  for pkg in "${packages[@]}"; do
    ask "simple/$pkg/" application/vnd.pypi.simple.v1+json
    if [[ "$status" == 200 ]] && jq -se 'length == 1 and (.[0] | type == "object"
      and (.versions | type) == "array" and all(.versions[]; type == "string"))' <<< "$body" > /dev/null; then
      taken+=$'\n'"$(jq -r '.versions[] | sub("(?<=[0-9])a(?=[0-9]+$)"; "-alpha.")
        | sub("(?<=[0-9])b(?=[0-9]+$)"; "-beta.")' <<< "$body")"
    elif [[ "$status" != 404 ]]; then
      echo "::error::PyPI did not say which versions of $pkg it has (HTTP $status, or not its JSON)."
      exit 1
    fi
  done
}

# Sets `version`, the next of the stage $2 in the line $1, and `first`, whether it is the first beta; or
# refuses them.
derive() {
  local asked="$1" stage="$2" one at=-1 follows=false
  local -a stages=(alpha beta release) last=(0 0 -1)
  local wanted
  if [[ ! "$asked" =~ ^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$ ]]; then
    echo "::error::$asked is no line: X.Y, such as 0.6."
    exit 1
  fi
  local major="${BASH_REMATCH[1]}" minor="${BASH_REMATCH[2]}"
  case "$stage" in
    alpha) wanted=0 ;;
    beta) wanted=1 ;;
    release) wanted=2 ;;
    *)
      echo "::error::$stage is no stage: alpha, beta or release."
      exit 1
      ;;
  esac
  had
  while read -r one; do
    split "$one" || continue
    if [[ "$line" == "$asked" ]]; then
      local is=2 its="$patch"
      case "$pre" in
        alpha) is=0 its="$number" ;;
        beta) is=1 its="$number" ;;
      esac
      ((is <= at)) || at="$is"
      ((its <= last[is])) || last[is]="$its"
    elif ((minor > 0)); then
      [[ "$line" != "$major.$((minor - 1))" ]] || follows=true
    elif ((${line%.*} == major - 1)); then
      follows=true
    fi
  done <<< "$taken"
  if ((at < 0)) && ! $follows; then
    one="$major.$((minor - 1))"
    ((minor > 0)) || one="a line of the major before it"
    echo "::error::$asked follows no line there is: release $one first."
    exit 1
  fi
  if ((at > wanted)); then
    echo "::error::$asked is at ${stages[at]} already, and does not go back to $stage."
    exit 1
  fi
  if ((wanted == 2 && at < 1)); then
    echo "::error::$asked has had no beta: a line is stable only after one."
    exit 1
  fi
  first=false
  ((wanted != 1 || last[1] > 0)) || first=true
  version="$asked.$((last[2] + 1))"
  ((wanted == 2)) || version="$asked.0-$stage.$((last[wanted] + 1))"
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
  # Of its own line, else, as for a line's first, of any.
  local eligible="^v${line//./\\.}\\.(0(-(alpha|beta)\\.[1-9][0-9]*)?|[1-9][0-9]*)$"
  prev="$(previous_release "$sha" "$tag" "$eligible")"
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
    [[ $# == 3 ]] || { echo "usage: release-line.sh plan X.Y STAGE" >&2; exit 2; }
    derive "$2" "$3"
    tag="v$version"
    from="release/$2"
    [[ "$3" != alpha ]] || from=main
    if [[ "$GITHUB_REF" != "refs/heads/$from" ]]; then
      if [[ "$GITHUB_REF" != refs/heads/main ]]; then
        echo "::error::$version is not released from $GITHUB_REF: dispatch it on main, which finds its branch."
        exit 1
      fi
      cut=false
      found="$(exists "heads/$from")"
      if [[ "$found" == absent ]]; then
        if ! $first; then
          echo "::error::$version is released from $from, and there is no $from: only a line's first beta cuts it."
          exit 1
        fi
        cut=true
      fi
      runs="$GITHUB_SERVER_URL/$GITHUB_REPOSITORY/actions/workflows/publish.yml?query=branch%3A${from/\//%2F}"
      echo "$3 of $2 goes from $from: [its run is there]($runs), and not this one." \
        | tee -a "${GITHUB_STEP_SUMMARY:-/dev/null}"
      { echo "branch=$from"; echo "cut=$cut"; } >> "$GITHUB_OUTPUT"
      exit 0
    fi
    # What a second dispatch, or a run that is rerun whole, would release once more.
    parse "$version"
    asked="$line $pre"
    for one in $(git tag --points-at "$GITHUB_SHA"); do
      if split "${one#v}" && [[ "$line $pre" == "$asked" ]]; then
        echo "::error::$GITHUB_SHA is $one already: a commit is released once at a stage of a line."
        exit 1
      fi
    done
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
    echo "$3 of $2 on ${GITHUB_REF#refs/heads/} is $version, at $GITHUB_SHA." \
      | tee -a "${GITHUB_STEP_SUMMARY:-/dev/null}"
    { echo "version=$version"; echo "sha=$GITHUB_SHA"; echo "pep440=$pep440"; } \
      >> "$GITHUB_OUTPUT"
    ;;
  send)
    [[ $# == 5 ]] || { echo "usage: release-line.sh send X.Y STAGE BRANCH CUT" >&2; exit 2; }
    found="$(exists "heads/$4")"
    if [[ "$found" == absent && "$5" == true ]]; then
      gh api "repos/$GITHUB_REPOSITORY/git/refs" -f ref="refs/heads/$4" -f sha="$GITHUB_SHA" > /dev/null
      echo "$4 is cut from main at $GITHUB_SHA."
    fi
    gh workflow run publish.yml --repo "$GITHUB_REPOSITORY" --ref "$4" -f version="$2" -f stage="$3"
    echo "$3 of $2 is dispatched on $4."
    exit 0
    ;;
  notes)
    [[ $# == 2 || $# == 3 ]] || { echo "usage: release-line.sh notes VERSION [SHA]" >&2; exit 2; }
    sha="${3:-${GITHUB_SHA:-HEAD}}"
    sha="$(git rev-parse --verify "${sha}^{commit}")"
    generate_notes "$2" "$sha"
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
    echo "usage: release-line.sh plan X.Y STAGE | send X.Y STAGE BRANCH CUT | notes VERSION [SHA] | pypi VERSION [PKG] | packages | pr-title TITLE" >&2
    exit 2
    ;;
esac
echo "Every rule of a release holds."
