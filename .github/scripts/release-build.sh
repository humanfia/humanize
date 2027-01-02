#!/usr/bin/env bash
# What publish.yml builds and checks, each command a step of it, run where that step runs.
#
#   release-build.sh toolchain          what builds the programs for TARGET
#   release-build.sh program PROGRAM    `coganchor`, `hmz-connector` or `hmz-daemon` of VERSION for TARGET,
#                                       kept for PLATFORM under $RUNNER_TEMP; `hmz-daemon` with each
#                                       coganchor of coganchors/, and the `hmz-connector` packed for
#                                       PLATFORM in connectors/
#   release-build.sh wheels             every wheel and sdist of VERSION, PEP440 to Python, in dist/, that of
#                                       `hmz-sdk` stating the archives of `hmz-daemon` in daemons/
#   release-build.sh programs-wheel     that wheel states them, no other does, and none has a program in it
#   release-build.sh installed          `hmz` installs from dist/, and runs the daemon of daemons/ unpacked
#                                       where the programs of VERSION go, in a home of its own
#   release-build.sh web-wheel          that wheel has the page, and no other has it
#   release-build.sh macos-app          from packages/hmz-desktop: the disk image and the update of TAG,
#                                       whose app knows the archives of `hmz-daemon` by what `hmz-sdk` states
#   release-build.sh windows-app        from there too: the installer and the update of TAG
#   release-build.sh files              dist/ and release/ hold what VERSION is, and nothing else; lists them
#                                       by sha256, with the Windows update in `latest.json`
set -euo pipefail

# What the programs are built for, as `uname` names each.
platforms=(linux-x86_64 linux-aarch64 darwin-x86_64 darwin-aarch64)

# Where `hmz-sdk` states the programs of its release, beside its modules.
stated=hmz/sdk/programs.json

# On Linux Zig too, from PyPI, by which what is built there is for any distribution. By hash, of the
# wheels for x86_64 and then aarch64, as PyPI lists them: another version has others.
toolchain() {
  rustup target add "$TARGET"
  if [[ "$RUNNER_OS" == Linux ]]; then
    sudo apt-get update -qq
    sudo apt-get install -y -qq --no-install-recommends perl make
    uv venv "$RUNNER_TEMP/zig"
    uv pip install --python "$RUNNER_TEMP/zig" --only-binary :all: --require-hashes -r - <<'EOF'
cargo-zigbuild==0.25.1 \
  --hash=sha256:629980ec64a07528b21e0493efe88780fe7faec40a473e25fcbfcff65261b76d \
  --hash=sha256:1d6647f41e8557538f15504031eb1029ca61b7e6d892dcadb01bb03a15a3abd2
ziglang==0.15.2 \
  --hash=sha256:806316453d1ede7174ed3fefb8e5348154629089c3bb5fe812dfd0e172fac130 \
  --hash=sha256:edc0aa60ec964a4cf462d40f68d7de242ddf37fd9a80f2afaee6397059463230
EOF
    echo "$RUNNER_TEMP/zig/bin" >> "$GITHUB_PATH"
  fi
}

# With its version, in the crate's manifest and in the workspace's lock `--locked` holds it to. A
# release has `hmz-connector` and `hmz-daemon` as tarballs, and `coganchor` in the latter's: that of
# every platform, as `bin/<platform>/coganchor`, since the daemon puts one on each machine it reaches.
# None is beside `hmz-daemon` itself, where it would find it first, and look no further for the others.
# Beside it is `hmz-connector`, the very one its own tarball has: each starts the other there.
program() {
  local program="$1" kept built platform
  local manifest="packages/$program/Cargo.toml"
  local version="$VERSION"
  perl -0pi -e 's/^version = "0\.0\.0"$/version = "'"$version"'"/m' "$manifest"
  perl -0pi -e 's/(\nname = "'"$program"'"\nversion = )"0\.0\.0"/$1"'"$version"'"/' Cargo.lock
  grep -qx "version = \"$version\"" "$manifest"
  if [[ "$RUNNER_OS" == Linux ]]; then
    CARGO_PROFILE_RELEASE_STRIP=none cargo zigbuild --locked --release -p "$program" --target "$TARGET"
    .github/scripts/static-program.sh "target/$TARGET/release/$program"
  else
    cargo build --locked --release -p "$program" --target "$TARGET"
  fi
  if [[ "$program" == coganchor ]]; then
    mkdir -p "$RUNNER_TEMP/coganchor/$PLATFORM"
    cp "target/$TARGET/release/coganchor" "$RUNNER_TEMP/coganchor/$PLATFORM/coganchor"
    return
  fi
  built="target/$TARGET/release"
  local -a packed=("$program")
  if [[ "$program" == hmz-daemon ]]; then
    tar -C "$built" -xzf "connectors/hmz-connector-$version-$PLATFORM.tar.gz" hmz-connector
    packed+=(hmz-connector)
    for platform in "${platforms[@]}"; do
      mkdir -p "$built/bin/$platform"
      cp "coganchors/$platform/coganchor" "$built/bin/$platform/coganchor"
      packed+=("bin/$platform/coganchor")
    done
  fi
  # An artifact keeps no file's mode.
  (cd "$built" && chmod 755 "${packed[@]}")
  kept="$RUNNER_TEMP/${program#hmz-}-dist"
  mkdir -p "$kept"
  # Without the files macOS's tar would add of what only macOS keeps of a file.
  COPYFILE_DISABLE=1 tar -C "$built" -czf "$kept/$program-$version-$PLATFORM.tar.gz" "${packed[@]}"
}

# What `hmz-sdk` states of its release's programs, given the directory their archives are in: by it an
# `hmz` knows the archive it fetches from the GitHub release for the one built with it.
programs() {
  local platform sum
  local -a sums=()
  for platform in "${platforms[@]}"; do
    sum="$(sha256sum "$1/hmz-daemon-$VERSION-$platform.tar.gz")"
    sums+=(--arg "$platform" "${sum%% *}")
  done
  jq -n '{version: $ENV.VERSION, sha256: $ARGS.named}' "${sums[@]}"
}

# Whether the wheel of `hmz-sdk` states the archives in the directory $1, and nothing else.
states() {
  local said held
  said="$(unzip -p dist/hmz_sdk-*.whl "$stated" | jq -cS .)" || said=""
  held="$(programs "$1" | jq -cS .)"
  if [[ -z "$said" || "$said" != "$held" ]]; then
    echo "::error::hmz-sdk does not state the archives of hmz-daemon: ${said:-nothing}, not $held"
    exit 1
  fi
}

wheels() {
  .github/scripts/release-stamp.py
  programs daemons > "packages/hmz-sdk-python/src/$stated"
  for pkg in hmz hmz-flowrt hmz-sdk hmz-web; do
    uv build --package "$pkg" --no-sources --out-dir dist
  done
}

# PyPI gets Python alone. The programs are in the GitHub release, which `hmz-sdk` tells `hmz` how to
# know: in its sdist too, as what is installed from one is an `hmz` of the release all the same.
programs_wheel() {
  local one listed
  states daemons
  for one in dist/*; do
    case "$one" in
      *.whl) listed="$(unzip -Z1 "$one")" ;;
      # By what each is too: a directory may have a name of theirs.
      *) listed="$(tar -tvzf "$one" | sed '/^d/d')" ;;
    esac
    if grep -E '(^|/)(coganchor|hmz-connector|hmz-daemon)$' <<< "$listed"; then
      echo "::error::$one has a program in it."
      exit 1
    fi
    if [[ "$one" != dist/hmz_sdk-* ]] && grep "$stated\$" <<< "$listed"; then
      echo "::error::$one states programs, as hmz-sdk alone does."
      exit 1
    fi
  done
}

# On Linux x86-64, which this runs on, in `$RUNNER_TEMP/installed`.
installed() {
  local env="$RUNNER_TEMP/installed" programs repository drivers platform status
  uv venv --python 3.13 "$env"
  uv pip install --python "$env" --find-links dist "hmz==$PEP440"
  export HOME="$RUNNER_TEMP/home"
  export XDG_DATA_HOME="$HOME/.local/share" XDG_RUNTIME_DIR="$HOME/run"
  unset XDG_CONFIG_HOME XDG_STATE_HOME XDG_CACHE_HOME
  mkdir -p "$XDG_DATA_HOME" && mkdir -m 700 "$XDG_RUNTIME_DIR"
  [[ "$("$env/bin/hmz" version)" == "hmz $PEP440" ]]
  "$env/bin/python3" -c 'import hmz.flows'
  # The drivers are in no package: the daemon fetches them, as below.
  if "$env/bin/python3" -c 'import hmz.drivers' 2> /dev/null; then
    echo "::error::A package of hmz $PEP440 has the drivers."
    exit 1
  fi
  programs="$XDG_DATA_HOME/hmz/programs/$VERSION"
  mkdir -p "$programs"
  tar -C "$programs" -xzf "daemons/hmz-daemon-$VERSION-linux-x86_64.tar.gz"
  [[ "$("$programs/hmz-daemon" --version)" == "hmz-daemon $VERSION "* ]]
  [[ "$("$programs/hmz-connector" --version)" == "hmz-connector $VERSION" ]]
  for platform in "${platforms[@]}"; do
    [[ -x "$programs/bin/$platform/coganchor" ]]
  done
  # There is no tag yet for the daemon to fetch the drivers at, and no `hmz-flowrt` of VERSION on
  # PyPI for a flow: this commit stands in for it, and what is in dist/. So what the tag will have is
  # held to the SHA-256 the daemon was built with before there is one.
  repository="$RUNNER_TEMP/repository"
  drivers="$XDG_DATA_HOME/hmz/drivers/$VERSION"
  git config --global "url.file://$repository.insteadOf" https://github.com/humanfia/humanize
  # Before it is there, and with no way to the archive, the daemon serves, and says of whatever
  # needs a driver that there is none.
  https_proxy=http://127.0.0.1:9 "$env/bin/python3" - <<'EOF'
from hmz.sdk import Client, Refused

with Client.local() as client:
    said = client.call("machines.drivers")["env_drivers"]
    assert said and all(one["schema"] is None for one in said), said
    assert all("own drivers" in one["error"] for one in said), said
    try:
        raise SystemExit(client.call("machines.discover", {"driver": "ssh"}))
    except Refused as refused:
        assert refused.code == 503, refused
EOF
  "$programs/hmz-daemon" stop
  [[ ! -e "$drivers" ]]
  git init --quiet --bare "$repository"
  git -C "$repository" config receive.shallowUpdate true
  git push --quiet "$repository" "HEAD:refs/tags/v$VERSION"
  # Once it is, a daemon that starts fetches them, though nobody asks it for any.
  "$env/bin/python3" - "$drivers" <<'EOF'
import sys
import time
from pathlib import Path

from hmz.sdk import Client

with Client.local():
    until = time.monotonic() + 300
    while not Path(sys.argv[1]).is_dir():
        assert time.monotonic() < until, "the daemon did not fetch its drivers"
        time.sleep(0.1)
EOF
  "$programs/hmz-daemon" stop
  [[ "$(UV_FIND_LINKS="$PWD/dist" "$programs/hmz-daemon" fetch)" == "$drivers" ]]
  # What needs the daemon starts it, detached: this one, which says its version.
  "$env/bin/hmz" doctor
  status="$("$programs/hmz-daemon" status --json)"
  "$programs/hmz-daemon" stop
  jq -e '.running and .version == $ENV.VERSION' <<< "$status"
}

# The page, which the web server is nothing without.
web_wheel() {
  listed="$(unzip -Z1 dist/hmz_web-*.whl)"
  for file in index.html vendor/codemirror.js i18n/en.json; do
    grep -qx "hmz/web/static/$file" <<< "$listed"
  done
  for whl in dist/*.whl; do
    [[ "$whl" == dist/hmz_web-*.whl ]] && continue
    if grep -q '^hmz/web/static/' < <(unzip -Z1 "$whl"); then exit 1; fi
  done
}

# The app of $1 is built with what `hmz-sdk` states of that release's programs, or it would put none
# anywhere, as one built from a checkout does.
stated_for_the_app() {
  local at="../hmz-sdk-python/src/$stated"
  if [[ ! -f "$at" ]] || ! jq -e --arg v "$1" --argjson n "${#platforms[@]}" \
    '.version == $v and (.sha256 | length) == $n' "$at" > /dev/null; then
    echo "::error::$at does not state the programs of $1, which the app is built with."
    exit 1
  fi
}

# Signed and notarized where the SECRET_APPLE_* are given.
macos_app() {
  # Only the ones set: the bundler reads an empty one as one given.
  for name in APPLE_CERTIFICATE APPLE_CERTIFICATE_PASSWORD APPLE_SIGNING_IDENTITY \
    APPLE_ID APPLE_PASSWORD APPLE_TEAM_ID \
    TAURI_SIGNING_PRIVATE_KEY TAURI_SIGNING_PRIVATE_KEY_PASSWORD; do
    secret="SECRET_$name"
    if [[ -n "${!secret}" ]]; then export "$name=${!secret}"; fi
    unset "$secret"
  done
  version="${TAG#v}"
  stated_for_the_app "$version"
  # The update only where its key is held: the bundler refuses to make it unsigned.
  updater="$([[ -n "${TAURI_SIGNING_PRIVATE_KEY:-}" ]] && echo true || echo false)"
  config="$(jq -nc --arg v "$version" --arg b "${version%%-*}" --argjson u "$updater" \
    '{version: $v, bundle: {createUpdaterArtifacts: $u, macOS: {bundleVersion: $b}}}')"
  pnpm tauri build --target universal-apple-darwin --bundles app --config "$config" -- --profile desktop
  bundle=../../target/universal-apple-darwin/desktop/bundle
  mkdir -p ../../dist
  dmg_out="../../dist/humanize-$version-macos-universal.dmg"
  dmg_args=(
    --app "$bundle/macos/Humanize Desktop.app"
    --output "$dmg_out"
  )
  # Signed with a Developer ID, the disk image says nothing on how to open it unsigned.
  # The window is its background and Finder's 28-point title bar.
  if [[ -n "${APPLE_SIGNING_IDENTITY:-}" ]]; then
    dmg_args+=(
      --background src-tauri/dmg/background-signed.tiff
      --window-width 720
      --window-height 484
      --sign-identity "$APPLE_SIGNING_IDENTITY"
    )
    if [[ -n "${APPLE_ID:-}" && -n "${APPLE_PASSWORD:-}" && -n "${APPLE_TEAM_ID:-}" ]]; then
      dmg_args+=(--notarize)
    fi
  fi
  # The key of the updates is none of its business.
  env -u TAURI_SIGNING_PRIVATE_KEY -u TAURI_SIGNING_PRIVATE_KEY_PASSWORD \
    uv run --locked scripts/build-dmg.py "${dmg_args[@]}"
  trap 'hdiutil detach "$RUNNER_TEMP/dmg" -force >/dev/null 2>&1 || true' EXIT
  hdiutil attach -nobrowse -readonly -mountpoint "$RUNNER_TEMP/dmg" "$dmg_out"
  test -f "$RUNNER_TEMP/dmg/.DS_Store" || { echo "::error::The disk image was not laid out."; exit 1; }
  test -f "$RUNNER_TEMP/dmg/.background.tiff" || { echo "::error::The disk image has no background."; exit 1; }
  test -d "$RUNNER_TEMP/dmg/Humanize Desktop.app" || { echo "::error::The disk image is missing the app."; exit 1; }
  # dmgbuild goes on where `ditto` has left something of the app out.
  codesign --verify --deep --strict "$RUNNER_TEMP/dmg/Humanize Desktop.app" || { echo "::error::The app on the disk image is not the one that was signed."; exit 1; }
  test -L "$RUNNER_TEMP/dmg/Applications" || { echo "::error::The disk image is missing the Applications symlink."; exit 1; }
  hdiutil detach "$RUNNER_TEMP/dmg"
  if [[ "$updater" == false ]]; then
    echo "::warning::No TAURI_SIGNING_PRIVATE_KEY: no update for the installed apps."
    exit 0
  fi
  update="humanize-$version-macos-universal.app.tar.gz"
  mv "$bundle/macos/Humanize Desktop.app.tar.gz" "../../dist/$update"
  # What the installed apps read: the newest release that carries one, a pre-release
  # only for an app that is one, offers its update to both architectures, signed. The
  # signature is the .sig's text, which the app checks against its pubkey.
  release="$GITHUB_SERVER_URL/$GITHUB_REPOSITORY/releases"
  jq -n --arg version "$version" --arg notes "$release/tag/$TAG" \
    --arg date "$(date -u +%Y-%m-%dT%H:%M:%SZ)" --arg url "$release/download/$TAG/$update" \
    --rawfile signature "$bundle/macos/Humanize Desktop.app.tar.gz.sig" \
    '{version: $version, notes: $notes, pub_date: $date,
      platforms: ({url: $url, signature: ($signature | rtrimstr("\n"))} as $at
        | {"darwin-aarch64": $at, "darwin-x86_64": $at})}' > ../../dist/latest.json
}

# The installer is the update as well, where its key is given.
windows_app() {
  # Only the ones set: the bundler reads an empty one as one given.
  for name in TAURI_SIGNING_PRIVATE_KEY TAURI_SIGNING_PRIVATE_KEY_PASSWORD; do
    secret="SECRET_$name"
    if [[ -n "${!secret}" ]]; then export "$name=${!secret}"; fi
    unset "$secret"
  done
  version="${TAG#v}"
  stated_for_the_app "$version"
  # The update only where its key is held: the bundler refuses to make it unsigned.
  updater="$([[ -n "${TAURI_SIGNING_PRIVATE_KEY:-}" ]] && echo true || echo false)"
  # A file, not an argument: pnpm on Windows can lose an argument's quotes.
  config="$(cygpath -m "$RUNNER_TEMP")/release.json"
  jq -nc --arg v "$version" --argjson u "$updater" \
    '{version: $v, bundle: {createUpdaterArtifacts: $u}}' > "$config"
  pnpm tauri build --bundles nsis --config "$config" -- --profile desktop
  nsis=../../target/desktop/bundle/nsis
  setup="humanize-$version-windows-x64-setup.exe"
  mkdir -p ../../dist
  mv "$nsis"/*-setup.exe "../../dist/$setup"
  if [[ "$updater" == false ]]; then
    echo "::warning::No TAURI_SIGNING_PRIVATE_KEY: no update for the installed apps."
    exit 0
  fi
  mv "$nsis"/*-setup.exe.sig "../../dist/$setup.sig"
}

# The updates are all there or none, and `latest.json` offers this release's own files alone. The
# archives of `hmz-daemon` are the ones an `hmz` of this release will take.
files() {
  tag="v$VERSION" setup="humanize-$VERSION-windows-x64-setup.exe"
  rust_bins=""
  for bin in hmz-connector hmz-daemon; do
    for platform in "${platforms[@]}"; do
      rust_bins="$rust_bins $bin-$VERSION-$platform.tar.gz"
    done
  done
  files="humanize-$VERSION-macos-universal.dmg $setup $rust_bins"
  updates="humanize-$VERSION-macos-universal.app.tar.gz $setup.sig latest.json"
  names() { find "$1" -mindepth 1 -maxdepth 1 -printf '%f\n' | sort | xargs; }
  held="$(names release)" built="$(names dist)"
  expected="$(
    for pkg in hmz hmz_flowrt hmz_sdk hmz_web; do
      printf '%s\n' "$pkg-$PEP440-py3-none-any.whl" "$pkg-$PEP440.tar.gz"
    done | sort | xargs
  )"
  if [[ "$built" != "$expected" ]]; then
    echo "::error::The Python distributions are not exactly the 4 packages at $PEP440: $built"
    exit 1
  fi
  if [[ "$held" != "$(tr ' ' '\n' <<< "$files" | sort | xargs)" \
    && "$held" != "$(tr ' ' '\n' <<< "$files $updates" | sort | xargs)" ]]; then
    echo "::error::The apps are not exactly $files, with all of $updates or none: $held"
    exit 1
  fi
  states release
  if [[ -f release/latest.json ]]; then
    download="$GITHUB_SERVER_URL/$GITHUB_REPOSITORY/releases/download/$tag/"
    jq --arg url "$download$setup" --rawfile signature "release/$setup.sig" \
      '.platforms["windows-x86_64"] = {url: $url, signature: ($signature | rtrimstr("\n"))}' \
      release/latest.json > "$RUNNER_TEMP/latest.json"
    mv "$RUNNER_TEMP/latest.json" release/latest.json
    jq -e --arg v "$VERSION" --arg download "$download" \
      '.version == $v and (.platforms | keys) == ["darwin-aarch64", "darwin-x86_64", "windows-x86_64"]
        and all(.platforms[]; (.url | startswith($download)) and (.signature | length) > 0)' \
      release/latest.json > /dev/null
    for name in $(jq -r '.platforms[].url | sub(".*/"; "")' release/latest.json | sort -u); do
      test -f "release/$name"
    done
  fi
  (cd dist && sha256sum -- *) > dist.sha256
  (cd release && sha256sum -- *) > release.sha256
}

case "${1:-}" in
  toolchain) toolchain ;;
  program) program "$2" ;;
  wheels) wheels ;;
  programs-wheel) programs_wheel ;;
  installed) installed ;;
  web-wheel) web_wheel ;;
  macos-app) macos_app ;;
  windows-app) windows_app ;;
  files) files ;;
  *)
    echo "usage: release-build.sh toolchain | program PROGRAM | wheels | programs-wheel | installed | web-wheel | macos-app | windows-app | files" >&2
    exit 2
    ;;
esac
