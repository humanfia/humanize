#!/usr/bin/env bash
# What publish.yml builds and checks, each command a step of it, run where that step runs.
#
#   release-build.sh toolchain          what builds the programs for TARGET
#   release-build.sh program PROGRAM    `coganchor`, `hmz-connector` or `hmz-daemon` of VERSION for TARGET,
#                                       kept for PLATFORM under $RUNNER_TEMP
#   release-build.sh wheels             every wheel and sdist of VERSION, PEP440 to Python, in dist/
#   release-build.sh coganchor-wheel    that wheel has every coganchor, and no other has one
#   release-build.sh web-wheel          that wheel has the page, and no other has it
#   release-build.sh macos-app          from packages/hmz-desktop: the disk image and the update of TAG
#   release-build.sh windows-app        from there too: the installer and the update of TAG
#   release-build.sh files              dist/ and release/ hold what VERSION is, and nothing else; lists them
#                                       by sha256, with the Windows update in `latest.json`
set -euo pipefail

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

# With its version, in the crate's manifest and in the workspace's lock `--locked` holds it to. The
# wheel takes `coganchor` as it is, and a release the others as tarballs.
program() {
  local program="$1" kept
  local manifest="packages/hmz-${program#hmz-}/Cargo.toml"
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
  kept="$RUNNER_TEMP/${program#hmz-}-dist"
  mkdir -p "$kept"
  tar -C "target/$TARGET/release" -czf \
    "$kept/$program-$version-$PLATFORM.tar.gz" \
    "$program"
}

# hmz-daemon is a wheel for each platform, of the program its tarball in daemons/ holds.
wheels() {
  .github/scripts/release-stamp.py
  for pkg in hmz hmz-flowrt hmz-coganchor hmz-drivers hmz-cli hmz-tui hmz-sdk hmz-web; do
    uv build --package "$pkg" --no-sources --out-dir dist
  done
  for platform in linux-x86_64 linux-aarch64 darwin-x86_64 darwin-aarch64; do
    mkdir "daemons/$platform"
    tar -C "daemons/$platform" -xzf "daemons/hmz-daemon-$VERSION-$platform.tar.gz"
    python3 packages/hmz-daemon/scripts/daemon_wheel.py --out-dir dist \
      "daemons/$platform/hmz-daemon"
  done
}

# The one that a target is shipped its coganchor from.
coganchor_wheel() {
  listed="$(unzip -Z1 dist/hmz_coganchor-*.whl)"
  for platform in linux-x86_64 linux-aarch64 darwin-x86_64 darwin-aarch64; do
    grep -qx "hmz/coganchor/bin/$platform/coganchor" <<< "$listed"
  done
  for whl in dist/*.whl; do
    [[ "$whl" == dist/hmz_coganchor-*.whl ]] && continue
    if grep -q '^hmz/coganchor/bin/' < <(unzip -Z1 "$whl"); then exit 1; fi
  done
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

# The updates are all there or none, and `latest.json` offers this release's own files alone.
files() {
  tag="v$VERSION" setup="humanize-$VERSION-windows-x64-setup.exe"
  rust_bins=""
  for bin in hmz-connector hmz-daemon; do
    for platform in linux-x86_64 linux-aarch64 darwin-x86_64 darwin-aarch64; do
      rust_bins="$rust_bins $bin-$VERSION-$platform.tar.gz"
    done
  done
  files="humanize-$VERSION-macos-universal.dmg $setup $rust_bins"
  updates="humanize-$VERSION-macos-universal.app.tar.gz $setup.sig latest.json"
  names() { find "$1" -mindepth 1 -maxdepth 1 -printf '%f\n' | sort | xargs; }
  held="$(names release)" built="$(names dist)"
  expected="$(
    {
      for pkg in hmz hmz_flowrt hmz_coganchor hmz_drivers hmz_cli hmz_tui hmz_sdk hmz_web; do
        printf '%s\n' "$pkg-$PEP440-py3-none-any.whl" "$pkg-$PEP440.tar.gz"
      done
      for arch in x86_64 aarch64; do
        linux="manylinux_2_17_$arch.manylinux2014_$arch.musllinux_1_1_$arch"
        echo "hmz_daemon-$PEP440-py3-none-$linux.whl"
      done
      for arch in x86_64 arm64; do
        echo "hmz_daemon-$PEP440-py3-none-macosx_11_0_$arch.whl"
      done
    } | sort | xargs
  )"
  if [[ "$built" != "$expected" ]]; then
    echo "::error::The Python distributions are not exactly the 9 packages at $PEP440: $built"
    exit 1
  fi
  if [[ "$held" != "$(tr ' ' '\n' <<< "$files" | sort | xargs)" \
    && "$held" != "$(tr ' ' '\n' <<< "$files $updates" | sort | xargs)" ]]; then
    echo "::error::The apps are not exactly $files, with all of $updates or none: $held"
    exit 1
  fi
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
  coganchor-wheel) coganchor_wheel ;;
  web-wheel) web_wheel ;;
  macos-app) macos_app ;;
  windows-app) windows_app ;;
  files) files ;;
  *)
    echo "usage: release-build.sh toolchain | program PROGRAM | wheels | coganchor-wheel | web-wheel | macos-app | windows-app | files" >&2
    exit 2
    ;;
esac
