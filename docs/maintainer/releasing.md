---
title: Releasing
description: Cut a Humanize release by pushing a v tag, check what was published, and yank a broken one.
---

# Releasing

For maintainers of [humanfia/humanize](https://github.com/humanfia/humanize). You push a tag
that starts with `v`, and check what was published. A release is never replaced: a broken one
is yanked, and the next one fixes it.

## How it works

`main`'s `pyproject.toml`, `desktop/src-tauri/tauri.conf.json` and
`crates/coganchor/Cargo.toml` say `0.0.0`. Any pushed tag `vX.Y.Z`, or `vX.Y.Z-beta.1` and the
like, releases the commit it names as that version: nothing checks the branch or the version.

**`publish.yml`**, on the tag's push, first runs every check of `suite.yml` on every system, as
`check.yml` does, and stops there if one fails. Then it writes the tag's version where it
builds; builds `coganchor` for Linux and macOS on x86-64 and arm64, a wheel carrying all four,
and an sdist; runs `twine check --strict`; publishes to [PyPI](https://pypi.org/project/hmz/)
by trusted publishing, from the `pypi` environment, with attestations; builds and attests
`humanize-X.Y.Z-macos-universal.dmg` and `humanize-X.Y.Z-windows-x64-setup.exe`; and only then
creates the GitHub release with the apps' files, its notes generated from the pull requests
merged since the release before it.

On PyPI a version is in PEP 440: `0.2.0-beta.1` is `0.2.0b1`. A tag with a `-` is a
pre-release on GitHub and never the latest release; the newest tag without one is.

### The apps' signing and updates

- The disk image is signed ad hoc unless the repository holds an Apple Developer ID in the
  secrets `APPLE_CERTIFICATE` (the `.p12`, in base64), `APPLE_CERTIFICATE_PASSWORD` and
  `APPLE_SIGNING_IDENTITY`; with `APPLE_ID`, `APPLE_PASSWORD` and `APPLE_TEAM_ID` as well it is
  notarized.
- An installed app updates itself from the `latest.json` of the newest release that is not a
  pre-release. `publish.yml` builds the update (`humanize-X.Y.Z-macos-universal.app.tar.gz`;
  on Windows the installer itself, with a `.sig` beside it), signs it with the updater's key
  in the secrets `TAURI_SIGNING_PRIVATE_KEY` and `TAURI_SIGNING_PRIVATE_KEY_PASSWORD`, and
  writes `latest.json`. Without those secrets the release has no update, with a warning.
- **Back up the updater's key**, and its password, in the maintainers' password manager. Its
  public half is `plugins.updater.pubkey` in `tauri.conf.json`, and an app takes no update
  signed with another: if the key is lost, every installed app must be downloaded again by
  hand.

## Cut a release

1. **Run the system tests that cover what changed** since the last release, on the commit you
   are about to release, a file at a time: `uv run pytest tests/system/test_flows_ralph.py`.
   CI never runs them.
2. **Tag the commit and push the tag.**

   ```sh
   git tag v0.2.0-beta.1 origin/main
   git push origin v0.2.0-beta.1
   ```

3. **Check it worked.**

   ```sh
   gh run watch "$(gh run list --workflow publish.yml --limit 1 --json databaseId --jq '.[0].databaseId')"
   uvx hmz@0.2.0b1 --version
   uvx pypi-attestations verify pypi --repository https://github.com/humanfia/humanize \
     pypi:hmz-0.2.0b1-py3-none-any.whl
   gh release download v0.2.0-beta.1 --repo humanfia/humanize --pattern '*.dmg'
   gh attestation verify humanize-0.2.0-beta.1-macos-universal.dmg --repo humanfia/humanize
   ```

A patch to an older release: branch `release/X.Y` from its tag, cherry-pick the fix, push the
branch, which runs `check.yml` on it, and tag its tip. **Checking the package without releasing**: copy the page in as `publish.yml` does
(`rm -rf src/hmz/web/static && cp -R web/static src/hmz/web/static`), `uv build --no-sources`,
then `uvx --from dist/hmz-*.whl hmz --version`, and remove `src/hmz/web/static` again: a
checkout serves that copy before `web/static` while it is there.

## Yanking

Yank a broken release on PyPI (**Manage project**, the version, **Options**, **Yank**) with a
reason naming the version to use instead, say so at the top of the GitHub release's notes, and
release the next patch. Never delete a release from PyPI or move its tag: PyPI never takes the
same file name twice.

## When a run fails

| The run fails with | Do |
| --- | --- |
| a failure before `publish to PyPI` | nothing was published: delete the tag (`git push origin :refs/tags/vX.Y.Z`), fix it on `main`, tag again |
| `invalid-publisher` in `publish to PyPI` | PyPI's trusted publisher must name owner `humanfia`, repository `humanize`, workflow `publish.yml`, environment `pypi`; then `gh run rerun <run-id> --failed` |
| `File already exists` | PyPI has this version: tag the next one |
| a failed `publish the release`, `desktop` or `desktop-windows` | PyPI may have the release but GitHub has none yet: fix what the log says and `gh run rerun <run-id> --failed`; a fix that needs a commit goes to `main`, then the next version |

Admins: in **Settings → Environments → pypi**, require a second maintainer as reviewer.
