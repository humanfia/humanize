---
title: Releasing
description: Cut a Humanize release from its release branch by pushing a v tag, check what was published, and yank a broken one.
---

# Releasing

For maintainers of [humanfia/humanize](https://github.com/humanfia/humanize). You cut a release
from its branch, `release/X.Y`, push a tag that starts with `v`, and check what was published. A
release is never replaced: a broken one is yanked, and the next one fixes it.

## How it works

`main`'s `hmz/pyproject.toml`, `desktop/src-tauri/tauri.conf.json` and
`coganchor/Cargo.toml` say `0.0.0`. A pushed tag `vX.Y.Z`, or `vX.Y.Z-beta.1` and the like,
on a commit of `release/X.Y` releases that commit as that version. The gate takes the branch
from its `X.Y`, and nothing checks that the version comes after the last release.

A release of `X.Y` is cut from the branch `release/X.Y`, never from `main`, so `main` keeps
merging while a release is made. The branch starts at a commit of `main` and takes only fixes
that `main` already has, cherry-picked. A release tag goes on the branch's tip once its
`full-check.yml` run has passed, and the tip must contain the gate below. Only administrators can
create, move or delete a `v*` tag, and `release/0.1`, `0.2` and `0.3`, which publish from their
own old workflows, take no pushes.

A release's text is a file, `.github/release-notes/X.Y.Z.md` for `vX.Y.Z` (the tag's name less
its `v`), which a pull request adds to `main` and the release branch takes with the fixes. The
GitHub release is created with it as its notes and the tag's name as its title; nothing is
generated. The tag carries no text of its own: it is annotated, its message is exactly its name,
and it is signed.

**`publish.yml`**, on the tag's push, starts with its **gate**. The tag must be annotated, its
message, less its signature, exactly the tag's name; GitHub must verify its signature; the
account GitHub names as its tagger must have the admin permission on the repository; and the
tagged commit must hold `.github/release-notes/X.Y.Z.md`, a regular file of 1 to 125,000 bytes
(GitHub's limit on a release's notes is 125,000 characters). Then `full-check.yml` (the full matrix)
must have passed on the commit the release rests on, which it keeps as its **baseline**. For a tag
`vX.Y.*` on a commit of `release/X.Y`, the baseline is the tagged commit, on that branch: the
newest run a push to `release/X.Y` started on it must have passed (a run by hand there does not
count, and a rerun of the push's run stays one), and `main` is not asked. Any other tag is
refused: one that names no release line, whose line has no branch, or whose commit is neither that
branch's tip nor behind it. A commit's newest run decides, at its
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

On PyPI a version is in PEP 440: `0.2.0-beta.1` is `0.2.0b1`. A tag with a `-` is a
pre-release on GitHub and never the latest release; the newest tag without one is.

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

1. **Cut the branch, or take the fixes into it, and push the commit you mean to release.** A new
   line starts at the newest commit of `main` whose `full-check.yml` run passed, nightly or by hand;
   where none has, the command says so: start one (`gh workflow run full-check.yml --ref main`) and
   cut once it passes. The push never moves a branch that already exists; if it reports
   everything up to date, the branch was already at that commit, and step 2 finds the run its
   push started:

   ```sh
   git fetch origin &&
     sha="$(gh run list --workflow full-check.yml --branch main --status success --json event,headSha \
       --jq 'map(select(.event == "schedule" or .event == "workflow_dispatch"))[0].headSha
         // error("no nightly or by-hand full-check.yml run passed on main")')" &&
     git push --force-with-lease=refs/heads/release/0.5: origin "$sha:refs/heads/release/0.5"
   ```

   A patch takes fixes that have merged on `main`, cherry-picked in `main`'s order, `-x` noting
   where each came from; a fix `main` does not have yet merges there first. The release's
   notes, `.github/release-notes/X.Y.Z.md`, merge on `main` the same way, by a pull request of
   their own, and are cherry-picked with the fixes; a new line that starts at a commit of `main`
   holding them has them already. The commands stop at the first that fails, such as a cherry-pick
   that does not apply, and the push is refused if the branch moved since you fetched it:

   ```sh
   git fetch origin &&
     tip="$(git rev-parse origin/release/0.5)" &&
     git switch --detach "$tip" &&
     git cherry-pick -x <commit-on-main>... &&
     sha="$(git rev-parse HEAD)" &&
     git push --force-with-lease="refs/heads/release/0.5:$tip" origin "$sha:refs/heads/release/0.5"
   ```

2. **Wait for that push's full matrix.** The push runs `full-check.yml` on that commit, and the gate
   asks for that run. It shows up a few seconds after the push. A job that never got a runner:
   `gh run rerun "$run" --failed`, which keeps it the push's run. A failure: fix it on `main`,
   cherry-pick the fix, and wait for the new tip's run.

   ```sh
   run="$(gh run list --workflow full-check.yml --branch release/0.5 --commit "$sha" --event push \
     --limit 1 --json databaseId --jq '.[0].databaseId // error("no run yet: try again")')" &&
     gh run watch "$run" --exit-status
   ```

3. **Run the end-to-end tests that cover what changed** since the last release, on that commit
   (`git switch --detach "$sha"`), a file at a time: `uv run pytest e2e/test_flows_ralph.py`. CI
   never runs them.
4. **Tag that commit, signed, and push the tag.** It must still be the branch's tip: the
   command tags nothing if the branch has moved since; then set `sha` to its new tip and take
   steps 2 and 3 again. The tag's message is exactly its name. GitHub verifies the signature when
   the key is one of your account's and the tag's email one of the account's verified addresses.

   ```sh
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

A tag runs the `publish.yml` and `.github/scripts/release-gate.sh` of its own commit, so a line
cut before a change to either takes the commits that made it on `main` before its next tag:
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
(`git push origin :refs/tags/vX.Y.Z && git tag -d vX.Y.Z`), fix it on `main`, take the fix onto
`release/X.Y` (steps 1 and 2), and tag again. Once it has, never move or delete the tag: the fix
ships in the next version.

| The run fails with | Do |
| --- | --- |
| `gate` | nothing was published, and the log says why. Where the tag does not pass (a lightweight tag, a message other than its name, a signature GitHub does not verify, a tagger without the admin permission) or its commit's notes file is missing or not a regular file of 1 to 125,000 bytes, delete the tag (`git push origin :refs/tags/vX.Y.Z && git tag -d vX.Y.Z`), take the fixed notes onto the branch if they were the cause (steps 1 and 2), and tag again as step 4 says. Where the tag names no release line, its line's branch `release/X.Y` does not exist, or its commit is not on that branch (its tip or behind it), delete the tag the same way and tag a commit of the branch (steps 1 to 4). Where GitHub did not answer, or left out what the gate needs (a lookup of the tag's branch, a comparison, the list of runs or their jobs, or a run's branch or trigger), rerun the gate once it does: `gh run rerun <run-id> --failed`. Where the newest run that counts is still running or red, wait for it, or rerun it, then rerun the gate the same way. Where none has started: a tag on a commit of `release/X.Y` that no push to it ran `full-check.yml` on, such as one below the tip of a push of several, has none, so delete the tag (`git push origin :refs/tags/vX.Y.Z && git tag -d vX.Y.Z`) and take steps 2 to 4 again with the commit a push ran on. If the commit must not be released, delete the tag |
| the check in `publish to PyPI` or `publish the release` | the tag is no longer the tag object the gate admitted, or no longer passes; or the baseline's newest run is no longer one that passed: a rerun or a newer run of that commit is running or red. For the baseline, wait for it, or rerun it, then `gh run rerun <run-id> --failed`: it reruns only what did not finish. Before PyPI has the version you may instead delete the tag and release again; once PyPI has it, never delete or move the tag, and where it no longer names the tag object the gate admitted, stop and find out who changed it and why before anything else |
| `invalid-publisher` in `publish to PyPI` | PyPI's trusted publisher must name owner `humanfia`, repository `humanize`, workflow `publish.yml`, environment `pypi`; then `gh run rerun <run-id> --failed` |
| `File already exists` | PyPI has this version: tag the next one |
| a failed `publish the release`, `desktop` or `desktop-windows` | GitHub has no release yet: where the log names a cause outside the commit, such as a secret, fix it and `gh run rerun <run-id> --failed`; a fix that needs a commit goes by whether PyPI has the version yet, as above |

Admins: in **Settings → Environments → pypi**, require a second maintainer as reviewer.
