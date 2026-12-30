#!/usr/bin/env bash
# The JavaScript SDK on npm, each command a step of publish.yml's `npm` job.
#
#   release-npm.sh pack      packs the package as VERSION, once, in $RUNNER_TEMP/npm/
#   release-npm.sh publish   npm holds that file as VERSION: published, or there already
#
# `publish` authenticates by the run's own identity, which npm asks GitHub for. The registry is
# npm's own setting for it, so what is asked here is where npm publishes.
set -euo pipefail

package="@humanfia/hmz-sdk"

# The version is written in this checkout alone: the branch says 0.0.0.
pack() {
  mkdir "$RUNNER_TEMP/npm"
  cd packages/hmz-sdk-javascript
  npm version "$VERSION" --no-git-tag-version --ignore-scripts
  npm pack --ignore-scripts --pack-destination "$RUNNER_TEMP/npm"
}

# Whether npm, whose answer is `body`, holds no version matching $1 that is newer than VERSION.
newest() {
  local versions
  versions="$(jq -r --arg like "$1" '.versions | keys[] | select(test($like))' <<< "$body")"
  [[ "$(printf '%s\n' "$versions" "$VERSION" | sort -V | tail -n 1)" == "$VERSION" ]]
}

# npm takes a version once: what it holds of this one must be this file, as after an attempt that
# failed once it was published.
publish() {
  local file integrity registry answer status=none body="" held line stage tag=superseded
  file="$RUNNER_TEMP/npm/humanfia-hmz-sdk-$VERSION.tgz"
  integrity="sha512-$(openssl dgst -sha512 -binary "$file" | openssl base64 -A)"
  registry="${NPM_CONFIG_REGISTRY:-https://registry.npmjs.org}"
  if answer="$(curl -s -w '\n%{http_code}' "${registry%/}/${package/\//%2f}")"; then
    status="${answer##*$'\n'}" body="${answer%$'\n'*}"
  fi
  if [[ "$status" == 404 ]]; then
    echo "::error::npm has no $package, and a run cannot publish the first version of a package: docs/maintainer/releasing.md#npm says how."
    exit 1
  fi
  if [[ "$status" != 200 ]] || ! jq -se 'length == 1 and (.[0] | type == "object" and (.versions | type) == "object")' \
    <<< "$body" > /dev/null; then
    echo "::error::npm did not say which versions of $package it holds (HTTP $status, or not its JSON)."
    exit 1
  fi
  held="$(jq -r --arg version "$VERSION" '.versions[$version] | if . then .dist.integrity // "no integrity" else empty end' \
    <<< "$body")"
  if [[ "$held" == "$integrity" ]]; then
    echo "npm holds this run's file of $package $VERSION already."
    exit 0
  elif [[ -n "$held" ]]; then
    echo "::error::npm holds another $package $VERSION than this run's: $held, not $integrity."
    exit 1
  fi
  # What `npm install` takes is the newest stable version: never an alpha or a beta, nor a patch of an older line.
  # No tag goes back to an older version, as where a job is rerun once the next version is out.
  line="${VERSION%%-*}" line="${line%.*}"
  if [[ "$VERSION" == *-* ]]; then
    stage="${VERSION#*-}" stage="${stage%%.*}"
    ! newest "-${stage}[.]" || tag="$stage"
  elif newest '^[0-9.]+$'; then
    tag=latest
  elif newest "^${line//./[.]}[.][0-9]+$"; then
    tag="release-$line"
  fi
  npm publish "$file" --tag "$tag" --ignore-scripts
}

case "${1:-}" in
  pack | publish) "$1" ;;
  *)
    echo "usage: release-npm.sh pack | publish" >&2
    exit 2
    ;;
esac
