#!/usr/bin/env bash
# Holds what the locks name to deny.toml, and to what is known of it today. CI's `static` runs this.
#
# The licences and the sources of the crates are the change's own to answer for: they fail whatever asks.
# An advisory, or a crate withdrawn, comes overnight and is no fault of a pull request that is open:
# there it only warns, and it fails everywhere else, which is every night and before each release. The
# way out is a new version, or a line that says why not: `ignore` in deny.toml, and for a Python
# package that of [tool.uv.audit] in pyproject.toml.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."

version=0.22.3
digest=f035cdae94653ba549241b4ef9e442b35649e9f7f5c1ee462381571763a9ff8c

if [[ "$(cargo-deny --version 2>/dev/null)" == "cargo-deny $version" ]]; then
  deny=cargo-deny
elif [[ "$(uname -sm)" == "Linux x86_64" ]]; then
  work="$(mktemp -d "${RUNNER_TEMP:-/tmp}/cargo-deny.XXXXXX")"
  trap 'rm -rf "$work"' EXIT
  name="cargo-deny-$version-x86_64-unknown-linux-musl"
  curl --fail --silent --show-error --location --retry 3 --max-time 300 --proto '=https' --tlsv1.2 \
    --output "$work/$name.tar.gz" \
    "https://github.com/EmbarkStudios/cargo-deny/releases/download/$version/$name.tar.gz"
  echo "$digest  $work/$name.tar.gz" | sha256sum --check --status \
    || { echo "::error::$name.tar.gz failed its checksum" >&2; exit 1; }
  tar -C "$work" -xzf "$work/$name.tar.gz" "$name/cargo-deny"
  deny="$work/$name/cargo-deny"
else
  echo "no cargo-deny $version: cargo install --locked cargo-deny@$version" >&2
  exit 1
fi

"$deny" --locked check bans licenses sources

# All of them, whatever the first finds.
known=0
"$deny" --locked check advisories || known=1
uv audit --frozen --preview-features audit-command || known=1
uv audit --frozen --preview-features audit-command \
  --script packages/hmz-desktop/scripts/build-dmg.py || known=1
if ((known)); then
  if [[ "${GITHUB_EVENT_NAME:-}" == pull_request ]]; then
    echo "::warning::A dependency has a new advisory or was withdrawn, or nobody could say: see above. It fails the nightly run and a release."
  else
    echo "::error::A dependency has a new advisory or was withdrawn, or nobody could say: see above. Take a version without it, or say why not where .github/scripts/dependencies.sh names."
    exit 1
  fi
fi
