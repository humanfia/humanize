#!/usr/bin/env bash
# What publish.yml uploads and publishes, each command a step of it, beside the files of `assemble` in
# assembled/. All of them look first at what an attempt that failed left there.
#
#   release-publish.sh ready      dist/ is what was assembled, and PyPI holds no file of VERSION but these
#   release-publish.sh after      what goes before this upload is there: PyPI holds all of each package in
#                                 AFTER, and, where `release` is in it, GitHub has published the release
#   release-publish.sh uploaded   PyPI holds the files of PACKAGE, once its index has caught up
#   release-publish.sh draft      the draft release of VERSION on SHA holds this run's files and no others;
#                                 writes `done` to $GITHUB_OUTPUT where it is published already
#   release-publish.sh tag        the annotated tag of VERSION is on SHA
#   release-publish.sh release    the release is out of draft
#
# The last three need GH_TOKEN and GITHUB_REPOSITORY, and so does `after` for `release`.
#
# No `pipefail`: what PyPI does not say, release-line.sh says in the place of a file's name, which is
# then no file of this run's: it is shown, and `uploaded` looks again.
set -eu

# Before anything is uploaded.
ready() {
  (cd dist && sha256sum --check --strict ../assembled/dist.sha256)
  packages="$(.github/scripts/release-line.sh packages)"
  held="$(
    for pkg in $packages; do
      .github/scripts/release-line.sh pypi "$VERSION" "$pkg"
    done | sed '/^$/d' | sort
  )"
  foreign="$(comm -23 <(sed '/^$/d' <<< "$held") <(sort assembled/dist.sha256))"
  if [[ -n "$foreign" ]]; then
    echo "::error::PyPI holds files of $VERSION that this run did not build:"
    echo "$foreign"
    exit 1
  fi
}

# The uploads run in the order they are listed in; this is what holds them to it.
after() {
  for pkg in $AFTER; do
    if [[ "$pkg" == release ]]; then
      published
      continue
    fi
    want="$(grep -E "^[0-9a-f]+  ${pkg//-/_}-" assembled/dist.sha256 | sort)"
    held="$(.github/scripts/release-line.sh pypi "$VERSION" "$pkg" | sort)"
    if [[ "$held" != "$want" ]]; then
      echo "::error::PyPI does not hold all of $pkg $VERSION yet, which goes before this upload."
      exit 1
    fi
  done
}

# The release of VERSION is out of draft, with this run's files: `hmz-sdk` fetches its programs from it.
published() {
  # Of a draft, or of none, GitHub says there is no release by that tag, which is shown.
  held="$(gh api "repos/$GITHUB_REPOSITORY/releases/tags/v$VERSION" \
    --jq '.assets[] | select(.state == "uploaded") | "\(.digest // "" | sub("^sha256:"; ""))  \(.name)"' | sort)"
  if [[ "$held" != "$(sort assembled/release.sha256)" ]]; then
    echo "::error::The release of v$VERSION is not published with this run's files, and goes before this upload."
    exit 1
  fi
}

# For five minutes at most.
uploaded() {
  want="$(grep -E "^[0-9a-f]+  ${PACKAGE//-/_}-" assembled/dist.sha256 | sort)"
  for attempt in 1 2 3 4 5 6 7 8 9 10; do
    held="$(.github/scripts/release-line.sh pypi "$VERSION" "$PACKAGE" | sed '/^$/d' | sort)"
    if [[ "$held" == "$want" ]]; then
      echo "PyPI holds exactly this run's files of $PACKAGE $VERSION."
      exit 0
    fi
    echo "Attempt $attempt: PyPI lists other files of $VERSION than this run's; looking again in 30 s."
    sleep 30
  done
  echo "::error::PyPI's files of $VERSION are not this run's:"
  diff <(echo "$want") <(echo "$held") || true
  exit 1
}

# A release already published is checked, and nothing is done again.
draft() {
  tag="v$VERSION" repo="$GITHUB_REPOSITORY"
  .github/scripts/release-line.sh notes "$VERSION" "$SHA" > "$RUNNER_TEMP/notes.md"
  (cd assembled/release && sha256sum --check --strict ../release.sha256)
  want="$(sort assembled/release.sha256)"
  assets() {
    gh api --paginate "repos/$repo/releases/$1/assets?per_page=100" \
      --jq '.[] | [.id, .name, .state, (.digest // "")] | @tsv'
  }
  held() { assets "$1" | awk -F'\t' '$3 == "uploaded" { sub("^sha256:", "", $4); print $4 "  " $2 }' | sort; }
  found="$(gh api --paginate "repos/$repo/releases?per_page=100" \
    --jq ".[] | select(.tag_name == \"$tag\") | \"\(.id) \(.draft)\"")"
  if [[ "$(wc -l <<< "$found")" -gt 1 ]]; then
    echo "::error::GitHub has more than one release of $tag: $found"
    exit 1
  fi
  id="${found%% *}"
  if [[ "$found" == *" false" ]]; then
    target="$(gh api "repos/$repo/git/ref/tags/$tag" --jq .object.sha)"
    target="$(gh api "repos/$repo/git/tags/$target" --jq '.object.sha')"
    if [[ "$target" != "$SHA" || "$(held "$id")" != "$want" ]]; then
      echo "::error::The published release of $tag is not this run's: its commit or its files differ."
      exit 1
    fi
    echo "The release of $tag is published, with this run's files on $SHA."
    echo "done=true" >> "$GITHUB_OUTPUT"
    exit 0
  fi
  if [[ -z "$id" ]]; then
    id="$(gh api "repos/$repo/releases" -f tag_name="$tag" -f target_commitish="$SHA" -f name="$tag" \
      -F draft=true -F "body=@$RUNNER_TEMP/notes.md" --jq .id)"
  fi
  # A draft this run did not make is never changed: it must still be a draft of this tag, and
  # its commit, title and notes this release's.
  gh api "repos/$repo/releases/$id" > "$RUNNER_TEMP/draft.json"
  if ! jq -e --arg sha "$SHA" --arg tag "$tag" --rawfile notes "$RUNNER_TEMP/notes.md" \
    '.draft and .tag_name == $tag and .target_commitish == $sha and .name == $tag
      and (.body | rtrimstr("\n")) == ($notes | rtrimstr("\n"))' \
    "$RUNNER_TEMP/draft.json" > /dev/null; then
    echo "::error::A draft release of $tag that is not this run's exists: its commit, title or notes differ."
    exit 1
  fi
  while IFS=$'\t' read -r asset name state digest; do
    if [[ -n "$asset" && ("$state" != uploaded || ! "$want" =~ (^|$'\n')"${digest#sha256:}  $name"($'\n'|$)) ]]
    then
      gh api -X DELETE "repos/$repo/releases/assets/$asset"
    fi
  done < <(assets "$id")
  for name in $(comm -13 <(held "$id") <(echo "$want") | sed 's/^[0-9a-f]*  //'); do
    gh release upload "$tag" "assembled/release/$name" --repo "$repo"
  done
  if [[ "$(held "$id")" != "$want" ]]; then
    echo "::error::The draft of $tag does not hold exactly this run's files."
    exit 1
  fi
  echo "The draft of $tag holds exactly this run's files."
}

# Unsigned, its message its name.
tag() {
  tag="v$VERSION" repo="$GITHUB_REPOSITORY"
  found="$(gh api "repos/$repo/git/matching-refs/tags/$tag" \
    --jq "map(select(.ref == \"refs/tags/$tag\")) | .[0] // empty | \"\(.object.type) \(.object.sha)\"")"
  if [[ -z "$found" ]]; then
    object="$(gh api "repos/$repo/git/tags" -f tag="$tag" -f message="$tag" -f object="$SHA" -f type=commit \
      --jq .sha)"
    gh api "repos/$repo/git/refs" -f ref="refs/tags/$tag" -f sha="$object" > /dev/null
    found="tag $object"
  fi
  object="${found#tag }" ours=false
  if [[ "$found" == "tag $object" ]]; then
    ours="$(gh api "repos/$repo/git/tags/$object" \
      --jq ".tag == \"$tag\" and .object.type == \"commit\" and .object.sha == \"$SHA\"
        and (.message | rtrimstr(\"\n\")) == \"$tag\"")"
  fi
  if [[ "$ours" != true ]]; then
    echo "::error::$tag is not this release's annotated tag on $SHA (\"$found\")."
    exit 1
  fi
  echo "$tag is the annotated tag $object on $SHA."
}

# A stable version is the latest where no published stable release is newer.
release() {
  tag="v$VERSION" prerelease=false latest=false
  if [[ "$tag" == *-* ]]; then
    prerelease=true
  else
    stable="$(gh api --paginate "repos/$GITHUB_REPOSITORY/releases?per_page=100" \
      --jq '.[] | select(.draft == false and .prerelease == false) | .tag_name')"
    newest="$(printf '%s\n%s\n' "$stable" "$tag" | sed '/^$/d' | sort -V | tail -n 1)"
    [[ "$newest" != "$tag" ]] || latest=true
  fi
  gh release edit "$tag" --tag "$tag" --verify-tag --draft=false --prerelease="$prerelease" \
    --latest="$latest" --repo "$GITHUB_REPOSITORY"
}

case "${1:-}" in
  ready | after | uploaded | draft | tag | release) "$1" ;;
  *)
    echo "usage: release-publish.sh ready | after | uploaded | draft | tag | release" >&2
    exit 2
    ;;
esac
