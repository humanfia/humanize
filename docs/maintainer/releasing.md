---
title: Releasing
description: Tag a Humanize release on main up to a line's first beta and on its release branch after, check what was published, and yank a broken one.
---

# Releasing

For maintainers of [humanfia/humanize](https://github.com/humanfia/humanize). You push a tag
that starts with `v`, on `main` for an alpha or the first beta of a line and on its branch
`release/X.Y` for every later version, and check what was published. A release is never
replaced: a broken one is yanked, and the next one fixes it. The rules are in
[AGENTS.md](https://github.com/humanfia/humanize/blob/main/AGENTS.md), under "For releases".

## How it works

`main`'s `hmz/pyproject.toml`, `desktop/src-tauri/tauri.conf.json` and
`coganchor/Cargo.toml` say `0.0.0`. A pushed release tag releases the commit it names as its
version, and the version says the branch that commit must be on. Nothing checks that the
version comes after the last release.

| Tag | On PyPI | Tagged on |
| --- | --- | --- |
| `vX.Y.0-alpha.N`, an alpha | `X.Y.0aN` | `main` |
| `vX.Y.0-beta.1`, the first beta | `X.Y.0b1` | `main` |
| any other: a later beta `vX.Y.0-beta.N`, a release candidate `vX.Y.Z-rc.N`, `vX.Y.0` or a patch `vX.Y.Z` | `X.Y.0bN`, `X.Y.ZrcN`, `X.Y.Z` | `release/X.Y` |

The first beta freezes the line: `release/X.Y` starts at its commit, `main` keeps merging, and
the branch takes only fixes that `main` already has, cherry-picked with `-x`, in pull requests
against it. There the check `release-line` (`release-line.yml`, run on every push and on an edit
of the title or the base) asks that the title and each commit be a `fix`, `docs`, `test`, `ci`
or `revert` commit, never marked `!` or with a `BREAKING CHANGE` footer, and that each commit's
last `(cherry picked from commit ...)` line name a commit on `main` of those types too. Only
administrators can push to the branch: they land a pull request whose `merge-ready` and
`release-line` passed as a fast-forward. A release tag goes on a commit once its `full-check.yml` run
has passed, and the commit must contain the gate below. Only administrators can create, move or
delete a `v*` tag, and `release/0.1`, `0.2` and `0.3`, which publish from their own old
workflows, take no pushes.

A release's text is a file, `.github/release-notes/X.Y.Z.md` for `vX.Y.Z` (the tag's name less
its `v`), which a pull request adds to `main` and the release branch takes with the fixes. The
GitHub release is created with it as its notes and the tag's name as its title; nothing is
generated. The tag carries no text of its own: it is annotated, its message is exactly its name,
and it is signed.

**`publish.yml`**, on the tag's push, starts with its **gate**. The tag must be annotated, its
message, less its signature, exactly the tag's name; GitHub must verify its signature; the
account GitHub names as its tagger must have the admin permission on the repository; and the
tagged commit must hold `.github/release-notes/X.Y.Z.md`, a regular file of 1 to 125,000 bytes
(GitHub's limit on a release's notes is 125,000 characters). Then the tagged commit must be on
the branch its version goes on, its tip or behind it, and `full-check.yml` (the full matrix) must have
passed on it there, which the gate keeps as the release's **baseline**: on `main`, the commit's
newest run, nightly or by hand; on `release/X.Y`, the newest run a push to the branch started on
it (a run by hand there does not count, and a rerun of the push's run stays one). Any other tag
is refused: one that is no release tag, whose branch does not exist, or whose commit is not on
it. A version tagged on `release/X.Y` must also carry only `fix`, `docs`, `test`, `ci` and
`revert` commits since the line's previous release: the nearest release of `X.Y`, but an alpha,
that GitHub has published and its commit holds, which there must be (a tag the gate refused has no
release). The gate names every commit it refuses. A commit's newest run decides, at its
newest attempt, passing over a first attempt still requested, pending or queued with no job
started, such as one waiting behind the release: a run that is missing, still running, being
rerun, cancelled or failed stops the release. Once the gate has admitted the tag, the workflow
runs every
check of `suite.yml` on every system, as `full-check.yml` does, and stops there if one fails. Then it writes the tag's version where it
builds; builds `coganchor` for Linux and macOS on x86-64 and arm64, a wheel carrying all four,
and an sdist; runs `twine check --strict`; publishes to [PyPI](https://pypi.org/project/hmz/)
by trusted publishing, from the `pypi` environment, with attestations; builds and attests
`humanize-X.Y.Z-macos-universal.dmg` and `humanize-X.Y.Z-windows-x64-setup.exe` alongside the
package; and only then creates the GitHub release with the apps' files, titled with the tag's
name, its notes the tagged commit's `.github/release-notes/X.Y.Z.md`.

`publish to PyPI` and `publish the release` ask again right before they act, after the
environment's approval: the tag must still pass and still be the tag object the gate admitted,
so a tag gone, or pushed again as another object, stops the upload; and the same baseline's
newest run must still have passed, so a push to the branch meanwhile does not hold the release up,
and a rerun of the baseline's run that fails stops the upload.

A tag with a `-` is a pre-release on GitHub and never the latest release; the newest tag
without one is.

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

## Cut a release

1. **Choose the commit you mean to release.** An alpha, or the first beta, is a commit of
   `main` whose `full-check.yml` run passed, nightly or by hand: the newest one, or the command says
   there is none; then start one (`gh workflow run full-check.yml --ref main`) and take its commit
   once it passes. Go on with step 3:

   ```sh
   git fetch origin &&
     sha="$(gh run list --workflow full-check.yml --branch main --status success --json event,headSha \
       --jq 'map(select(.event == "schedule" or .event == "workflow_dispatch"))[0].headSha
         // error("no nightly or by-hand full-check.yml run passed on main")')"
   ```

   Once PyPI has the first beta, cut its line at the same commit. The push never moves a branch
   that already exists:

   ```sh
   git push --force-with-lease=refs/heads/release/0.5: origin "$sha:refs/heads/release/0.5"
   ```

   Every later version takes fixes that have merged on `main`, cherry-picked in `main`'s order,
   `-x` noting where each came from; a fix `main` does not have yet merges there first. The
   release's notes, `.github/release-notes/X.Y.Z.md`, merge on `main` the same way, by a pull
   request of their own, and are cherry-picked with the fixes. The picks go to the line in a pull
   request against it, titled as a fix, whose `merge-ready` and `release-line` check them. The
   commands stop at the first that fails, such as a cherry-pick that does not apply:

   ```sh
   git fetch origin &&
     git switch -c pick/0.5.1 origin/release/0.5 &&
     git cherry-pick -x <commit-on-main>... &&
     git push origin pick/0.5.1 &&
     gh pr create --base release/0.5 --head pick/0.5.1 --title "fix: <what the picks fix>" --body ""
   ```

   Once its `merge-ready` and `release-line` passed, an administrator lands it as a fast-forward
   and takes its commit as `sha`. The push forces nothing, so it is refused if the branch has moved
   on since the picks were made: then rebase the picks onto the new tip and let the pull request
   check them again:

   ```sh
   sha="$(git rev-parse pick/0.5.1)" && git push origin "$sha:refs/heads/release/0.5"
   ```

2. **Wait for that push's full matrix.** The push to `release/X.Y` runs `full-check.yml` on that
   commit, and the gate asks for that run. It shows up a few seconds after the push. A job that
   never got a runner: `gh run rerun "$run" --failed`, which keeps it the push's run. A failure:
   fix it on `main`, cherry-pick the fix, and wait for the new tip's run.

   ```sh
   run="$(gh run list --workflow full-check.yml --branch release/0.5 --commit "$sha" --event push \
     --limit 1 --json databaseId --jq '.[0].databaseId // error("no run yet: try again")')" &&
     gh run watch "$run" --exit-status
   ```

3. **Run the end-to-end tests that cover what changed** since the last release, on that commit
   (`git switch --detach "$sha"`), a file at a time: `uv run pytest e2e/test_flows_ralph.py`. CI
   never runs them.
4. **Tag that commit, signed, and push the tag.** A commit of `main` stays on it. On
   `release/X.Y` the commit must still be the branch's tip: the command tags nothing if the branch
   has moved since; then set `sha` to its new tip and take steps 2 and 3 again. The tag's message
   is exactly its name. GitHub verifies the signature when the key is one of your account's and
   the tag's email one of the account's verified addresses.

   ```sh
   # An alpha or the first beta, on main:
   git fetch origin && git merge-base --is-ancestor "$sha" origin/main &&
     git tag -s v0.5.0-beta.1 -m v0.5.0-beta.1 "$sha" && git push origin v0.5.0-beta.1
   # Any later version, on release/0.5:
   git fetch origin && test "$(git rev-parse origin/release/0.5)" = "$sha" &&
     git tag -s v0.5.0 -m v0.5.0 "$sha" && git push origin v0.5.0
   ```

5. **Check it worked.** The tag's `publish.yml` run shows up a few seconds after the push.

   ```sh
   run="$(gh run list --workflow publish.yml --branch v0.5.0 --commit "$sha" --limit 1 \
     --json databaseId --jq '.[0].databaseId // error("no run yet: try again")')" &&
     gh run watch "$run" --exit-status
   uvx hmz@0.5.0 --version
   uvx pypi-attestations verify pypi --repository https://github.com/humanfia/humanize \
     pypi:hmz-0.5.0-py3-none-any.whl
   gh release download v0.5.0 --repo humanfia/humanize --pattern '*.dmg'
   gh attestation verify humanize-0.5.0-macos-universal.dmg --repo humanfia/humanize
   ```

A tag runs the `publish.yml` and `.github/scripts/` of its own commit, so a line cut before a
change to either takes the commits that made it on `main` before its next tag:
cherry-picked in order with `-x` onto the line's tip, in a pull request against `release/X.Y`
whose `merge-ready` passed, landed as a fast-forward. Without them a tag on the line runs the
workflow and the gate it has, which check less than this page says.

**Checking the package without releasing**: copy in what `publish.yml` copies (`rm -rf hmz/src/hmz/web/static && cp -R web/static hmz/src/hmz/web/static` and
`cp prot/daemon/openrpc.json hmz/src/hmz/rpc/`), `uv build --package hmz --no-sources`, then
`uvx --from dist/hmz-*.whl hmz --version`, and remove both copies again.

## Yanking

Yank a broken release on PyPI (**Manage project**, the version, **Options**, **Yank**) with a
reason naming the version to use instead, say so at the top of the GitHub release's notes, and
release the next patch. Never delete a release from PyPI, or move or delete its tag: PyPI never
takes the same file name twice.

## When a run fails

Let the run end first; to end it sooner, cancel it (`gh run cancel <run-id>`) and wait until it
has ended (`gh run watch <run-id>`), as a job may go on for a while after the request.
`desktop` and `desktop-windows` build beside the package and its upload, so PyPI can still take
the version after one of them fails. A failure that needs no change, such as a job no runner
took, is rerun on the same commit: `gh run rerun <run-id> --failed`. One that needs a fix turns
on whether [PyPI](https://pypi.org/project/hmz/) has the version yet. Until it has, nothing is
published, even where the upload failed: delete the tag
(`git push origin :refs/tags/vX.Y.Z && git tag -d vX.Y.Z`), fix it on `main`, and tag again: an
alpha or a first beta on a commit of `main` that has the fix, any later version once the fix is on
`release/X.Y` (steps 1 and 2). Once it has, never move or delete the tag: the fix ships in the
next version.

| The run fails with | Do |
| --- | --- |
| `gate` | nothing was published, and the log says why. Where the tag does not pass (a lightweight tag, a message other than its name, a signature GitHub does not verify, a tagger without the admin permission) or its commit's notes file is missing or not a regular file of 1 to 125,000 bytes, delete the tag (`git push origin :refs/tags/vX.Y.Z && git tag -d vX.Y.Z`), take the fixed notes onto the branch if they were the cause (steps 1 and 2), and tag again as step 4 says. Where the tag is no release tag, its branch does not exist, or its commit is not on its branch (`main` for an alpha or the first beta, `release/X.Y` for every other version; the tip or behind it), delete the tag the same way and tag a commit of that branch (steps 1 to 4). Where the version follows no published release of its line, release the line's first beta from `main` first; where that beta is on PyPI but GitHub has no release of it (a desktop build failed after the upload), create its release from its tag and notes (`gh release create vX.Y.0-beta.1 --verify-tag --prerelease --title vX.Y.0-beta.1 --notes-file .github/release-notes/X.Y.0-beta.1.md`) and rerun the gate. Where a commit since the line's previous release is not a fix (the log names each), delete the tag: the line must not hold that commit, and what is not a fix ships in the next minor version, from `main`. Where GitHub did not answer, or left out what the gate needs (a lookup of the tag's branch, a comparison, the list of runs or their jobs, or a run's branch or trigger), rerun the gate once it does: `gh run rerun <run-id> --failed`. Where the newest run that counts is still running or red, wait for it, or rerun it, then rerun the gate the same way. Where none has started: a tag on a commit of `release/X.Y` that no push to it ran `full-check.yml` on, such as one below the tip of a push of several, has none, so delete the tag (`git push origin :refs/tags/vX.Y.Z && git tag -d vX.Y.Z`) and take steps 2 to 4 again with the commit a push ran on. If the commit must not be released, delete the tag |
| the check in `publish to PyPI` or `publish the release` | the tag is no longer the tag object the gate admitted, or no longer passes; or the baseline's newest run is no longer one that passed: a rerun or a newer run of that commit is running or red. For the baseline, wait for it, or rerun it, then `gh run rerun <run-id> --failed`: it reruns only what did not finish. Before PyPI has the version you may instead delete the tag and release again; once PyPI has it, never delete or move the tag, and where it no longer names the tag object the gate admitted, stop and find out who changed it and why before anything else |
| `invalid-publisher` in `publish to PyPI` | PyPI's trusted publisher must name owner `humanfia`, repository `humanize`, workflow `publish.yml`, environment `pypi`; then `gh run rerun <run-id> --failed` |
| `File already exists` | PyPI has this version: tag the next one |
| a failed `publish the release`, `desktop` or `desktop-windows` | GitHub has no release yet: where the log names a cause outside the commit, such as a secret, fix it and `gh run rerun <run-id> --failed`; a fix that needs a commit goes by whether PyPI has the version yet, as above |

Admins: in **Settings → Environments → pypi**, require a second maintainer as reviewer.
