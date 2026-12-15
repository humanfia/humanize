---
title: Releasing
description: Cut a Humanize release by pushing a v tag, check what was published, and yank a broken one.
---

# Releasing

For maintainers of [humanfia/humanize](https://github.com/humanfia/humanize). You push a tag
that starts with `v`, and check what was published. A release is never replaced: a broken one
is yanked, and the next one fixes it.

## How it works

`main`'s `hmz/pyproject.toml`, `desktop/src-tauri/tauri.conf.json` and
`coganchor/Cargo.toml` say `0.0.0`. Any pushed tag `vX.Y.Z`, or `vX.Y.Z-beta.1` and the
like, releases the commit it names as that version: nothing checks the version.

A release tag goes only on a commit of `main` whose `check.yml` run passed, or of a `release/X.Y`
branch the same way, and on a commit that contains the gate below. Only administrators can create,
move or delete a `v*` tag, and `release/0.1`, `0.2` and `0.3`, which publish from their own old
workflows, take no pushes.

**`publish.yml`**, on the tag's push, starts with its **gate**, which needs two runs of `check.yml`
(the full matrix, for a push) to have ended `success`: the newest for `main`'s current commit, and
the newest for the tagged commit, on `main` or on its `release/X.Y` branch. A run that is missing,
still running, cancelled or failed stops the release, so a release waits for `main`'s newest
post-merge run, even when the tagged commit is an older one. `publish to PyPI` and
`publish the release` ask for the first again right before they act, after the environment's
approval, and not by comparing commits: a push to `main` meanwhile starts a run that must pass, and
a rerun of the same commit is failed or pending until it ends. Then the workflow runs every check of
`suite.yml` on every system, as `check.yml` does, and stops there if one fails. Then it writes the tag's version where it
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

1. **Run the end-to-end tests that cover what changed** since the last release, on the commit you
   are about to release, a file at a time: `uv run pytest e2e/test_flows_ralph.py`.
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
branch, which runs `check.yml` on it, and tag its tip. A tag runs the `publish.yml` of its own
commit, so a line cut from a release before the gate first needs the current `publish.yml` and
`.github/scripts/release-gate.sh` in a commit of its own: without them the tag publishes with no
gate, and the gate takes only runs on `main` and on that line's `release/X.Y`. **Checking the package without releasing**: copy in what
`publish.yml` copies (`rm -rf hmz/src/hmz/web/static && cp -R web/static hmz/src/hmz/web/static` and
`cp prot/daemon/openrpc.json hmz/src/hmz/rpc/`), `uv build --package hmz --no-sources`, then
`uvx --from dist/hmz-*.whl hmz --version`, and remove both copies again.

## Yanking

Yank a broken release on PyPI (**Manage project**, the version, **Options**, **Yank**) with a
reason naming the version to use instead, say so at the top of the GitHub release's notes, and
release the next patch. Never delete a release from PyPI or move its tag: PyPI never takes the
same file name twice.

## When a run fails

| The run fails with | Do |
| --- | --- |
| `gate` | nothing was published: `main`'s newest `check.yml` run, or the tagged commit's own push run, is missing, running or red. Rerun that run, or wait for or fix `main`, then `gh run rerun <run-id> --failed`; if the commit must not be released, delete the tag instead |
| the `main` check in `publish to PyPI` or `publish the release` | the same wait, then `gh run rerun <run-id> --failed`: it reruns only what did not finish. Never delete the tag once PyPI has the version |
| a failure before `publish to PyPI` | nothing was published: delete the tag (`git push origin :refs/tags/vX.Y.Z`), fix it on `main`, tag again |
| `invalid-publisher` in `publish to PyPI` | PyPI's trusted publisher must name owner `humanfia`, repository `humanize`, workflow `publish.yml`, environment `pypi`; then `gh run rerun <run-id> --failed` |
| `File already exists` | PyPI has this version: tag the next one |
| a failed `publish the release`, `desktop` or `desktop-windows` | PyPI may have the release but GitHub has none yet: fix what the log says and `gh run rerun <run-id> --failed`; a fix that needs a commit goes to `main`, then the next version |

Admins: in **Settings → Environments → pypi**, require a second maintainer as reviewer.
