---
title: Releasing
description: Release a Humanize version by dispatching publish.yml with its line and stage, check what was published, and yank a broken one.
---

# Releasing

For maintainers of [humanfia/humanize](https://github.com/humanfia/humanize). Every release is
a dispatch of `publish.yml` with two things: the line, `X.Y`, and the stage, `alpha`, `beta` or
`release`. The rest of the version follows from what the line has had, and the branch from the stage.
The tag `vX.Y.Z` is what a release that passed leaves behind, never what starts one. A release is
never replaced: a broken one is yanked, and the next one fixes it.
`.github/scripts/release-line.sh` is the single owner of the release rules.

## How it works

`main`'s 11 Python workspace `packages/hmz*/pyproject.toml`,
`packages/hmz-desktop/src-tauri/tauri.conf.json`, `packages/hmz-coganchor/Cargo.toml`, and the
JS workspace `package.json` files say `0.0.0`. A release run releases the commit its branch is
at when it is dispatched, as one version in lockstep; every job stamps that version where
it builds and pins `hmz`'s first-party subpackage dependencies to `==X.Y.Z`.

| Stage | Version | On PyPI | Released from |
| --- | --- | --- | --- |
| `alpha` | `X.Y.0-alpha.N`, `N` one more than the line's last alpha | `X.Y.0aN` | `main` |
| `beta` | `X.Y.0-beta.N`, `N` one more than the line's last beta | `X.Y.0bN` | `release/X.Y` |
| `release` | `X.Y.0`, and after it each patch, `X.Y.Z` | `X.Y.Z` | `release/X.Y` |

- **Several lines go on at once**, each by numbers of its own: patches of 0.5, betas of 0.6 and
  alphas of 0.7.
- **A new line follows one there is**: `X.Y` once `X.(Y-1)` has had a version, and `X.0` once any
  line of the major before it has. A branch nothing was released from is no line yet.
- **A line never goes back a stage**: no alpha once it has a beta, and neither once it is stable.
- **Nothing is stable that was no beta.** An alpha may be left out.
- **A number is taken** once it has a tag or PyPI has any package of it, so what a release that
  failed half-way left is passed over.
- **A commit is released once at a stage of a line**, so that a second dispatch, or a run rerun
  whole, releases nothing twice. It may go on to a later stage.

Nobody picks a branch: every release is dispatched on `main`, the default. An alpha is released right
there. Of a beta or a stable release, that run only finds `release/X.Y`, dispatches `publish.yml` on it
and ends, and the run there releases the branch's tip. For a line's first beta, `X.Y.0-beta.1`, it
first cuts `release/X.Y` from the commit of `main` it was dispatched at, unless the branch is there
already. Later changes to `release/X.Y` land through pull requests against it, gated by
`merge-ready` (`pr-check.yml`, which also checks that the PR title follows Conventional Commits).
Fixes normally land on `main` first and are cherry-picked onto `release/X.Y`; maintainers decide
what belongs on the branch.

Release notes are generated automatically from Conventional Commits since the previous published
release (`release-line.sh notes`), grouped into user-facing sections (Breaking Changes, Features,
Bug Fixes, Performance, Reverts) with a full changelog link.

**`publish.yml`**, on the branch the release goes from:

1. **plan** (`release-line.sh plan`): tells the version, by the rules above, and says it in the
   run's summary. What it refuses it names, and nothing is built.
2. **suite**: every check of `_suite.yml` in `release` mode on every system, on that commit. One
   release runs at a time, queued in its own concurrency group rather than waiting on
   `full-check.yml`.
3. **builds**: `coganchor` for Linux and macOS on x86-64 and arm64; wheels and sdists for all
   11 Python packages under `packages/` (embedding the four `coganchor` binaries only in
   `hmz-coganchor`, `@humanfia/hmz-web-ui` only in `hmz-web`, and `protocol/daemon/openrpc.json` in
   `hmz-core`, all checked with `twine check --strict`); and the attested apps,
   `humanize-X.Y.Z-macos-universal.dmg` and `humanize-X.Y.Z-windows-x64-setup.exe`, with their
   updates.
4. **assemble**: every file of the GitHub release, `latest.json` checked against the version,
   and the sha256 of these and of the wheel and the sdist. Nothing is uploaded anywhere before
   all of it exists.
5. **publish to PyPI** (environment `pypi`): every file PyPI already holds of the version must be
   one of this run's, byte for byte; then the missing ones are uploaded by trusted publishing, with
   attestations, and the run checks that PyPI holds exactly this run's files. From here on the
   version is out.
6. **publish the release** (environment `release`, authenticated as the `humanfia-release` GitHub App): a draft release holding exactly this run's files, each checked by its
   sha256; the annotated tag `vX.Y.Z` on the commit, its message its name; and, last, the release
   out of draft. A version with a `-` is a pre-release and never the latest release; a stable
   version is the latest when no published stable release is newer.

The `Release Tag Creation` ruleset blocks creating `v*` tags for everyone except the
`humanfia-release` GitHub App, and the `Release Tags` ruleset blocks updating or deleting any `v*`
tag for everyone, so published tags are created exclusively by `publish.yml` and remain immutable.
The tag is not signed: GitHub's attestations of the package and the apps tie each file to this
workflow and commit.

### The apps' signing and updates

- The disk image is signed ad hoc unless the repository holds an Apple Developer ID in the
  secrets `APPLE_CERTIFICATE` (the `.p12`, in base64), `APPLE_CERTIFICATE_PASSWORD` and
  `APPLE_SIGNING_IDENTITY`; with `APPLE_ID`, `APPLE_PASSWORD` and `APPLE_TEAM_ID` as well it is
  notarized.
- An installed app updates itself from the `latest.json` of the newest release that carries one,
  a pre-release only for an app that is one, and an alpha only for an alpha.
  `publish.yml` builds the update
  (`humanize-X.Y.Z-macos-universal.app.tar.gz`; on Windows the installer itself, with a `.sig`
  beside it), signs it with the updater's key
  in the secrets `TAURI_SIGNING_PRIVATE_KEY` and `TAURI_SIGNING_PRIVATE_KEY_PASSWORD`, and
  writes `latest.json`. Without those secrets the release has no update, with a warning.
- **Back up the updater's key**, and its password, in the maintainers' password manager. Its
  public half is `plugins.updater.pubkey` in `tauri.conf.json`, and an app takes no update
  signed with another: if the key is lost, every installed app must be downloaded again by
  hand.

## Release a version

1. **Prepare the branch.**
   - An alpha, and the first beta of a line, go from `main` as it is.
   - For later releases on an existing line, cherry-pick the fixes from `main` in a pull request
     against `release/X.Y` and merge once `merge-ready` passes:

     ```sh
     git fetch origin &&
       git switch -c pick/0.5.1 origin/release/0.5 &&
       git cherry-pick -x <commit-on-main>... &&
       git push origin pick/0.5.1 &&
       gh pr create --base release/0.5 --head pick/0.5.1 --title "fix: <what the picks fix>" --body ""
     ```

   Each push to `release/X.Y` triggers `full-check.yml` on that branch (cancelling any earlier
   in-progress run on the same branch).

2. **Run the end-to-end tests that cover what changed** since the last release, on the branch's
   tip, a file at a time: `uv run pytest tests/e2e/test_flows_ralph.py`. CI never runs them.
3. **Dispatch the release**, here the next patch of 0.5, with no branch named:

   ```sh
   gh workflow run publish.yml --repo humanfia/humanize -f version=0.5 -f stage=release
   ```

   Then watch its run, on `release/0.5` once the one on `main` has sent it there, or on `main` for an
   alpha:

   ```sh
   run="$(gh run list --repo humanfia/humanize --workflow publish.yml --branch release/0.5 \
     --limit 1 --json databaseId --jq '.[0].databaseId')" &&
     gh run watch "$run" --repo humanfia/humanize
   ```

   The run's summary says which version it is.

   Once `plan`, `suite`, the builds and `assemble` pass, `publish.yml` uploads to PyPI, creates
   the tag `vX.Y.Z`, and publishes the GitHub release without requiring manual approval.
4. **Check it worked:**

   ```sh
   uvx hmz@0.5.1 --version
   uvx pypi-attestations verify pypi --repository https://github.com/humanfia/humanize \
     pypi:hmz-0.5.1-py3-none-any.whl
   gh release download v0.5.1 --repo humanfia/humanize --pattern '*.dmg'
   gh attestation verify humanize-0.5.1-macos-universal.dmg --repo humanfia/humanize
   ```

A run uses the `publish.yml` and `.github/scripts/` of the commit it releases, and
takes the inputs that one declares, so a line cut before a change to either needs those commits
backported in a pull request against `release/X.Y`.

**Checking the package without releasing**: copy in what `publish.yml` copies
(`rm -rf packages/hmz-web/src/hmz/web/static && cp -R packages/hmz-web-ui/static packages/hmz-web/src/hmz/web/static`
and `cp protocol/daemon/openrpc.json packages/hmz-core/src/hmz/rpc/`), build the workspace packages
with `uv build --all-packages --no-sources`, then check with
`uvx --find-links dist --from hmz hmz version`, and remove both copies again.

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
left, so a rerun goes on from there. Rerun only what failed: once PyPI has a package of the
version, a new dispatch or a rerun of the whole run releases the next number, and leaves this one
unfinished.

| The run fails in | Do |
| --- | --- |
| `plan` | nothing was built, and the log says why. A line that follows none, a stage the line is past, a stable release before any beta, or a branch other than `main` that it does not go from: dispatch it right. No `release/X.Y` of a line that is past its first beta: push the branch again from the line's last tag. A commit released at that stage already: there is nothing new to release. A version that exists already, which the clone or PyPI's list did not have yet: dispatch it again in a few minutes |
| `send` | nothing was released: rerun it, and it goes on from a branch it cut. `Unexpected inputs`: the `publish.yml` of that branch is an older one, and needs [the newer backported](#release-a-version) |
| `suite` or a build | nothing is out: fix it on `main`, bring the fix onto `release/X.Y`, and dispatch again |
| `publish to PyPI` | PyPI holds files of the version this run did not build: find out why before anything else. Otherwise rerun it; it uploads only what is missing. `invalid-publisher`: PyPI's trusted publisher must name owner `humanfia`, repository `humanize`, workflow `publish.yml`, environment `pypi` |
| `publish the release` | PyPI has the version: rerun it, as a new dispatch is another version. A draft or a tag that is not this run's, or a published release that differs stops it: find out who made it before anything else |

GitHub reruns a run for 30 days. A version that reached PyPI but whose run could not be finished
in that time is abandoned: yank it on PyPI with a reason naming the next version, and release
that one.
