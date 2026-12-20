---
title: Releasing
description: Release a Humanize version by dispatching publish.yml on the branch the version goes on, approve its two steps, check what was published, and yank a broken one.
---

# Releasing

For maintainers of [humanfia/humanize](https://github.com/humanfia/humanize). You dispatch
`publish.yml` with the version, on `main` for an alpha or a beta that starts its line and on the
line's branch `release/X.Y` for every later version, approve its two protected steps, and check
what was published. The tag `vX.Y.Z` is what a release that passed leaves behind, never what
starts one. A release is never replaced: a broken one is yanked, and the next one fixes it. The
rules are in [AGENTS.md](https://github.com/humanfia/humanize/blob/main/AGENTS.md), under "For
releases", and `.github/scripts/release-line.sh` is their one owner.

## How it works

`main`'s 11 Python workspace `packages/hmz*/pyproject.toml`,
`packages/hmz-desktop/src-tauri/tauri.conf.json`, `packages/hmz-coganchor/Cargo.toml`, and the
JS workspace `package.json` files say `0.0.0`. A release run releases the commit its branch is
at when it is dispatched, as the version given in lockstep; every job stamps that version where
it builds and pins `hmz`'s first-party subpackage dependencies to `==X.Y.Z`.

| Version | On PyPI | Released from |
| --- | --- | --- |
| `X.Y.0-alpha.N`, an alpha | `X.Y.0aN` | `main` |
| `X.Y.0-beta.N`, a beta, while `release/X.Y` does not exist | `X.Y.0bN` | `main` |
| any other: a later beta `X.Y.0-beta.N`, a release candidate `X.Y.Z-rc.N`, `X.Y.0` or a patch `X.Y.Z` | `X.Y.0bN`, `X.Y.ZrcN`, `X.Y.Z` | `release/X.Y` |

The first beta that is released freezes its line: the release run starts `release/X.Y` at its
commit, `main` keeps merging, and the branch takes only fixes that `main` already has,
cherry-picked with `-x`, in pull requests against it. There the check `release-line`
(`release-line.yml`, run on every push and on an edit of the title or the base) asks that the
title and each commit be a `fix`, `docs`, `test`, `ci` or `revert` commit, never marked `!` or
with a `BREAKING CHANGE` footer, and that each commit's last `(cherry picked from commit ...)`
line name a commit on `main` of those types too. CI does not prove that a pick changes what its
source changed: reviewers read the change of a pick that had to be adapted. Only administrators
push to the branch: they land a pull request whose `merge-ready` and `release-line` passed as a
fast-forward.

A release's text is a file, `.github/release-notes/X.Y.Z.md` for version `X.Y.Z`, which a pull
request adds to `main` and the release branch takes with the fixes. The GitHub release has it as
its notes and the tag's name as its title; nothing is generated.

**`publish.yml`**, dispatched with the version:

1. **plan** (`release-line.sh plan`): the version is one of the forms above; the run is on the
   branch it goes on; neither the tag nor PyPI has the version yet; the commit holds its notes,
   a regular file of 1 to 125,000 bytes (GitHub's limit on a release's notes); and on
   `release/X.Y`, every commit since the line's previous release is a `fix`, `docs`, `test`, `ci`
   or `revert` commit. The previous release is the nearest release of `X.Y`, but an alpha, that
   GitHub has published and the commit holds: a version whose run failed has no GitHub release,
   so its commits are checked again. What it refuses it names, and nothing is built.
2. **suite**: every check of `suite.yml` on every system, the full matrix, on that commit. One
   full run at a time with `full-check.yml`: a release waits for a nightly in progress, and the
   other way round.
3. **builds**: `coganchor` for Linux and macOS on x86-64 and arm64; wheels and sdists for all
   11 Python packages under `packages/` (embedding the four `coganchor` binaries only in
   `hmz-coganchor`, `@humanfia/hmz-web-ui` only in `hmz-web`, and `protocol/daemon/openrpc.json` in
   `hmz-core`, all checked with `twine check --strict`); and the attested apps,
   `humanize-X.Y.Z-macos-universal.dmg` and `humanize-X.Y.Z-windows-x64-setup.exe`, with their
   updates.
4. **assemble**: every file of the GitHub release, `latest.json` checked against the version,
   and the sha256 of these and of the wheel and the sdist. Nothing is uploaded anywhere before
   all of it exists.
5. **publish to PyPI** (environment `pypi`, after a maintainer approves): the branch is decided
   again, as another beta may have started the line since; every file PyPI already holds of the
   version must be one of this run's, byte for byte; then the missing ones are uploaded by
   trusted publishing, with attestations, and the run checks that PyPI holds exactly this run's
   files. From here on the version is out.
6. **publish the release** (environment `release`, after a maintainer approves; it holds the
   release App's key): a draft release holding exactly this run's files, each checked by its
   sha256; the annotated tag `vX.Y.Z` on the commit, made by the release App, its message its
   name; for a beta that starts its line, `release/X.Y` at the commit; and, last, the release
   out of draft. A version with a `-` is a pre-release and never the latest release; a stable
   version is the latest when no published stable release is newer.

Only the release App can create `v*` tags and `release/*` branches, so a tag is never pushed by
hand and a line starts only where a released beta starts it. The App's tag is not signed:
GitHub's attestations of the package and the apps tie each file to this workflow and commit.

### The apps' signing and updates

- The disk image is signed ad hoc unless the repository holds an Apple Developer ID in the
  secrets `APPLE_CERTIFICATE` (the `.p12`, in base64), `APPLE_CERTIFICATE_PASSWORD` and
  `APPLE_SIGNING_IDENTITY`; with `APPLE_ID`, `APPLE_PASSWORD` and `APPLE_TEAM_ID` as well it is
  notarized.
- An installed app updates itself from the `latest.json` of the newest release that carries one,
  a pre-release only for an app that is one. `publish.yml` builds the update
  (`humanize-X.Y.Z-macos-universal.app.tar.gz`; on Windows the installer itself, with a `.sig`
  beside it), signs it with the updater's key
  in the secrets `TAURI_SIGNING_PRIVATE_KEY` and `TAURI_SIGNING_PRIVATE_KEY_PASSWORD`, and
  writes `latest.json`. Without those secrets the release has no update, with a warning.
- **Back up the updater's key**, and its password, in the maintainers' password manager. Its
  public half is `plugins.updater.pubkey` in `tauri.conf.json`, and an app takes no update
  signed with another: if the key is lost, every installed app must be downloaded again by
  hand.

## Release a version

1. **Bring the commit to its branch.** For an alpha, or a beta that starts its line, that is
   `main` as it is. For every later version, the fixes `main` already has go to `release/X.Y`,
   cherry-picked in `main`'s order, `-x` noting where each came from; a fix `main` does not have
   yet merges there first. The release's notes merge on `main` by a pull request of their own,
   and are cherry-picked with the fixes. The picks go to the line in a pull request against it,
   titled as a fix, whose `merge-ready` and `release-line` check them:

   ```sh
   git fetch origin &&
     git switch -c pick/0.5.1 origin/release/0.5 &&
     git cherry-pick -x <commit-on-main>... &&
     git push origin pick/0.5.1 &&
     gh pr create --base release/0.5 --head pick/0.5.1 --title "fix: <what the picks fix>" --body ""
   ```

   Once both passed, an administrator lands it as a fast-forward. The push forces nothing, so
   it is refused if the branch has moved on since the picks were made: then rebase the picks onto
   the new tip and let the pull request check them again:

   ```sh
   git push origin "$(git rev-parse pick/0.5.1):refs/heads/release/0.5"
   ```

2. **Run the end-to-end tests that cover what changed** since the last release, on the branch's
   tip, a file at a time: `uv run pytest tests/e2e/test_flows_ralph.py`. CI never runs them.
3. **Dispatch the release** on the branch the version goes on:

   ```sh
   gh workflow run publish.yml --repo humanfia/humanize --ref release/0.5 -f version=0.5.1
   run="$(gh run list --repo humanfia/humanize --workflow publish.yml --event workflow_dispatch \
     --user "$(gh api user --jq .login)" --limit 1 --json databaseId --jq '.[0].databaseId')" &&
     gh run watch "$run" --repo humanfia/humanize
   ```

4. **Approve its two steps** when the run asks, under **Review deployments** on its page: `pypi`
   once the matrix and the builds passed, then `release`. Any maintainer may approve, the one who
   dispatched included.
5. **Check it worked:**

   ```sh
   uvx hmz@0.5.1 --version
   uvx pypi-attestations verify pypi --repository https://github.com/humanfia/humanize \
     pypi:hmz-0.5.1-py3-none-any.whl
   gh release download v0.5.1 --repo humanfia/humanize --pattern '*.dmg'
   gh attestation verify humanize-0.5.1-macos-universal.dmg --repo humanfia/humanize
   ```

A run uses the `publish.yml` and `.github/scripts/` of the commit it releases, so a line cut
before a change to either takes the commits that made it on `main` before its next release,
cherry-picked in order with `-x`, in a pull request against `release/X.Y`.

**Checking the package without releasing**: copy in what `publish.yml` copies
(`rm -rf packages/hmz-web/src/hmz/web/static && cp -R packages/hmz-web-ui/static packages/hmz-web/src/hmz/web/static`
and `cp protocol/daemon/openrpc.json packages/hmz-core/src/hmz/rpc/`), build the workspace packages
with `uv build --all-packages --no-sources`, then check with
`uvx --find-links dist --from hmz hmz version`, and remove both copies again.

**Checking the release App without releasing**:
`gh workflow run release-app.yml --repo humanfia/humanize -f branch=release/0.4` (or `main`), and
approve `release` when the run asks. With the token a release job takes, the App makes an
annotated tag and a branch named `app-check/<run id>-<attempt>` at that branch's tip, checks
them, and deletes the ones it made; the run fails if one cannot be deleted. A release branch's tip
shows it can make refs where the workflow files differ from `main`'s.

## Yanking

Yank a broken release on PyPI (**Manage project**, the version, **Options**, **Yank**) with a
reason naming the version to use instead, say so at the top of the GitHub release's notes, and
release the next patch. Never delete a release from PyPI, or move or delete its tag: PyPI never
takes the same file name twice.

## When a run fails

Let the run end first; to end it sooner, cancel it (`gh run cancel <run-id>`) and wait until it
has ended (`gh run watch <run-id>`). A failure that needs no change, such as a job no runner
took or a lookup GitHub or PyPI did not answer, is rerun in the same run:
`gh run rerun <run-id> --failed`. Each step that publishes first looks at what a failed attempt
left, so a rerun goes on from there; never dispatch the version again once PyPI has it.

| The run fails in | Do |
| --- | --- |
| `plan` | nothing was built, and the log says why. A version of another form, or dispatched on another branch than the one it goes on: dispatch it right. A version already tagged or on PyPI is out: release the next one. No notes, or notes that are not a regular file of 1 to 125,000 bytes: merge them, take them onto the branch, and dispatch again. A version that follows no published release of its line: release the line's first beta from `main` first. A commit since the line's previous release that is not a fix (the log names each): the line must not hold it, and what is not a fix ships in the next minor version, from `main` |
| `suite` or a build | nothing is out: fix it on `main`, take the fix onto the branch where the version goes on one, and dispatch again |
| `publish to PyPI` | the branch moved, or PyPI holds files of the version this run did not build: find out why before anything else. Otherwise rerun it; it uploads only what is missing. `invalid-publisher`: PyPI's trusted publisher must name owner `humanfia`, repository `humanize`, workflow `publish.yml`, environment `pypi` |
| `publish the release` | PyPI has the version: rerun it, never dispatch again. A draft or a tag that is not this run's, a branch elsewhere than this first beta's commit, or a published release that differs stops it: find out who made it before anything else |

GitHub reruns a run for 30 days. A version that reached PyPI but whose run could not be finished
in that time is abandoned: yank it on PyPI with a reason naming the next version, and release
that one; the abandoned version's commits are checked again as part of the next one's, as it has
no GitHub release. Where the abandoned version was a beta that had started its line, the line
has a branch but no published release, which no later version can follow: an administrator
deletes `release/X.Y`, after checking that GitHub has no published non-alpha release of `X.Y` and
that the branch is still at the abandoned beta's commit, with a lease on that commit
(`git push --force-with-lease=refs/heads/release/X.Y:<commit> origin :refs/heads/release/X.Y`);
its tag stays, and the next beta starts the line from `main`.
