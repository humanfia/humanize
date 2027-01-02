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

Each thing goes out by one channel: the Python packages `hmz`, `hmz-web`, `hmz-sdk` and `hmz-flowrt`
by PyPI, the JavaScript SDK [by npm](#npm), the programs, `hmz-daemon`, `coganchor` and
`hmz-connector`, and the desktop app by the GitHub release. The drivers, `packages/hmz-drivers/`, are
published nowhere: `hmz-daemon` fetches them from the repository, at the tag of its release.

`main`'s `packages/hmz*/pyproject.toml`, `packages/hmz-desktop/src-tauri/tauri.conf.json`, the
`Cargo.toml` of `packages/coganchor`, `packages/hmz-connector` and `packages/hmz-daemon`, and
the `package.json` of `packages/hmz-web` and `packages/hmz-sdk-javascript` say `0.0.0`. A release run releases the commit its branch is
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
2. **suite**: every check of `full-check.yml` (`dispatch` → 4-runtime `run` → `analyze`, with
   `post_issue: false`) on every system, on that commit. One release runs at a time, queued in its
   own concurrency group rather than waiting on `full-check.yml`.
3. **builds**: `coganchor`, `hmz-connector` and `hmz-daemon`, each for Linux and macOS on x86-64
   and arm64, with `hmz-connector` and `hmz-daemon` attested; every `coganchor`, and the
   `hmz-connector` of its platform, is [in the archive](#programs) of each `hmz-daemon`. A wheel and an sdist of each PyPI package, that of
   `hmz-sdk` stating the sha256 of the four archives of `hmz-daemon`, and none with a program in
   it; all of them checked with `twine check --strict`, and `hmz` installed from them on Linux
   x86-64 and run, as is the daemon of the archive. And the attested apps,
   `humanize-X.Y.Z-macos-universal.dmg` and `humanize-X.Y.Z-windows-x64-setup.exe`, with their
   updates.
4. **assemble**: every file of the GitHub release, `latest.json` checked against the version, the
   archives of `hmz-daemon` against what `hmz-sdk` states of them, and the sha256 of these and of
   every wheel and sdist. Nothing is uploaded anywhere before all of it exists.
5. **publish to PyPI (hmz-flowrt)** (environment `pypi`): every file PyPI already
   holds of the version must be one of this run's, byte for byte; then the missing ones are
   uploaded by trusted publishing, with attestations, and the run checks that PyPI holds exactly
   this run's files. It goes before the release, whose daemon installs it for a flow. From here on
   the version is taken.
6. **publish the release** (environment `release`, authenticated as the `humanfia-release` GitHub
   App): a draft release holding exactly this run's files, each checked by its sha256; the
   annotated tag `vX.Y.Z` on the commit, its message its name; and, last, the release out of
   draft. A version with a `-` is a pre-release and never the latest release; a stable version is
   the latest when no published stable release is newer.
7. **publish to PyPI** (environment `pypi`), the rest by the same steps, one job after another, each
   package after all it depends on: `hmz-sdk`, `hmz-web` and `hmz`. None starts before GitHub has the
   release out of draft with this run's files, as `hmz-sdk` fetches its programs from there.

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
  a pre-release only for an app that is one. `publish.yml` builds the update
  (`humanize-X.Y.Z-macos-universal.app.tar.gz`; on Windows the installer itself, with a `.sig`
  beside it), signs it with the updater's key
  in the secrets `TAURI_SIGNING_PRIVATE_KEY` and `TAURI_SIGNING_PRIVATE_KEY_PASSWORD`, and
  writes `latest.json`. Without those secrets the release has no update, with a warning.
- **Back up the updater's key**, and its password, in the maintainers' password manager. Its
  public half is `plugins.updater.pubkey` in `tauri.conf.json`, and an app takes no update
  signed with another: if the key is lost, every installed app must be downloaded again by
  hand.

### The JavaScript SDK on npm {#npm}

Once the GitHub release is public, the job `publish to npm` stamps the version into
`packages/hmz-sdk-javascript`, packs it once, and publishes that file as `@humanfia/hmz-sdk`, by
[trusted publishing](https://docs.npmjs.com/trusted-publishers) and with provenance: no token is
stored. Nothing waits for the job, so whatever happens in it the release itself is out.

| Version | dist-tag |
| --- | --- |
| `X.Y.0-alpha.N`, where npm has no newer alpha | `alpha` |
| `X.Y.0-beta.N`, where npm has no newer beta | `beta` |
| `X.Y.Z`, where npm has no newer stable version | `latest` |
| `X.Y.Z`, a patch of an older line, where npm has no newer one of that line | `release-X.Y` |
| any other, such as one a rerun publishes once the next version is out | `superseded` |

The job publishes only where the repository variable `NPM_PUBLISH` is `true`. Until then it passes
with a warning that the JavaScript SDK was not published. A maintainer sets it up once:

1. Own the npm organization `humanfia`, which is the scope `@humanfia`, with two-factor
   authentication on for your account.
2. Publish a first version by hand, from a checkout of `main`, as npm takes a trusted publisher
   only for a package that exists. It is `0.0.0`, which no release is, and `latest` is on it until
   the first stable release:

   ```sh
   cd packages/hmz-sdk-javascript
   npm login
   npm publish
   ```

3. Create the GitHub environment `npm`, and let only `release/*` and `main` deploy to it, as for `pypi`
   and `release`: an alpha goes from `main`.
4. Set the variable:

   ```sh
   gh variable set NPM_PUBLISH --repo humanfia/humanize --body true
   ```

5. Right before the next release, add the trusted publisher on npmjs.com, in the package's
   **Settings**: GitHub Actions, organization `humanfia`, repository `humanize`, workflow
   `publish.yml`, environment `npm`, with `npm publish` among the allowed actions. npm drops one
   that has published nothing within 2 days, and does not check what you type until a run
   publishes. One that expired or is wrong cannot be edited: delete it and add another.
6. After that release, choose **Require two-factor authentication and disallow tokens** under
   **Publishing access** in the same settings. Trusted publishing goes on working.

Check what it published with `npm view @humanfia/hmz-sdk dist-tags`, and its provenance with
`npm audit signatures` in a project that has it installed.

A job that failed is rerun in the same run, as any other. It passes where npm already has this very
file. Otherwise:

| It says | Do |
| --- | --- |
| `npm holds another @humanfia/hmz-sdk X.Y.Z` | somebody published that version by other means: find out who before anything else. npm takes a version once, so the next release is the first that can be right |
| `npm has no @humanfia/hmz-sdk` | do step 2 |
| `ENEEDAUTH` | the trusted publisher is missing, expired, or names something else: do step 5 again |
| `You cannot publish over the previously published versions` | an earlier attempt did publish it, and npm's cache did not say so yet: rerun it after five minutes |

A version that is broken is deprecated on npm, beside being yanked on PyPI:
`npm deprecate @humanfia/hmz-sdk@X.Y.Z "<the version to use instead>"`.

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

2. **Run a real agent on the branch's tip**, over what changed since the last release. CI never
   does.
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

   Once `plan`, `suite`, the builds and `assemble` pass, `publish.yml` uploads `hmz-flowrt`, creates
   the tag `vX.Y.Z`, publishes the GitHub release, and uploads `hmz-sdk`, `hmz-web` and `hmz`, without
   requiring manual approval.
4. **Check it worked:**

   ```sh
   uvx hmz@0.5.1 --version
   uvx pypi-attestations verify pypi --repository https://github.com/humanfia/humanize \
     pypi:hmz-0.5.1-py3-none-any.whl
   gh release download v0.5.1 --repo humanfia/humanize --pattern '*.dmg' --pattern 'hmz-daemon-*'
   gh attestation verify humanize-0.5.1-macos-universal.dmg --repo humanfia/humanize
   gh attestation verify hmz-daemon-0.5.1-linux-x86_64.tar.gz --repo humanfia/humanize
   ```

A run uses the `publish.yml` and `.github/scripts/` of the commit it releases, and
takes the inputs that one declares, so a line cut before a change to either needs those commits backported in a pull request against `release/X.Y`.

### The programs {#programs}

`release-build.sh program hmz-daemon` packs `hmz-daemon-X.Y.Z-<platform>.tar.gz` for each of
`linux-x86_64`, `linux-aarch64`, `darwin-x86_64` and `darwin-aarch64`, each with:

- `hmz-daemon`, built for that platform;
- `hmz-connector` for that platform, the one its own tarball `hmz-connector-X.Y.Z-<platform>.tar.gz`
  has: each of the two starts the other from beside it;
- `bin/<platform>/coganchor` for all four, as the daemon ships one to each machine it reaches. None
  is beside `hmz-daemon` itself: the daemon would run that one, and have none for another platform.

Unpacked into `${XDG_DATA_HOME}/hmz/programs/X.Y.Z/`, it is what an installed `hmz` runs, and
`release-build.sh wheels` writes the sha256 of each into the `hmz/sdk/programs.json` of `hmz-sdk`:

```json
{ "version": "0.6.0-beta.1", "sha256": { "linux-x86_64": "<hex>", "linux-aarch64": "<hex>", "darwin-x86_64": "<hex>", "darwin-aarch64": "<hex>" } }
```

What `hmz` holds an archive to so comes from PyPI, and not from where the archive does. The desktop app
is built with the same file, once the archives are, and holds them to it wherever it puts them. A
checkout has no such file.

A Linux program is static, so that one archive runs on every distribution. It is linked with the Zig
`publish.yml` pins: from 0.16 on, Zig puts an allocator of its own in the place of musl's, which gives
no memory back, and `.github/scripts/static-program.sh` refuses a program that has it.

**Checking the packages without releasing**, on Linux, in a copy of the repository, as this writes the
version into it. `daemons/` is to hold an archive for each platform: stand-ins do for those you cannot
build.

```sh
export VERSION=0.6.0-beta.1 PEP440=0.6.0b1 RUNNER_OS=Linux RUNNER_TEMP="$(mktemp -d)"
export TARGET=x86_64-unknown-linux-musl PLATFORM=linux-x86_64
rustup target add "$TARGET"
.github/scripts/release-build.sh program coganchor
for platform in linux-x86_64 linux-aarch64 darwin-x86_64 darwin-aarch64; do
  mkdir -p "coganchors/$platform"
  cp "$RUNNER_TEMP/coganchor/$PLATFORM/coganchor" "coganchors/$platform/"
done
.github/scripts/release-build.sh program hmz-daemon
mkdir daemons
for platform in linux-x86_64 linux-aarch64 darwin-x86_64 darwin-aarch64; do
  cp "$RUNNER_TEMP/daemon-dist/hmz-daemon-$VERSION-$PLATFORM.tar.gz" \
    "daemons/hmz-daemon-$VERSION-$platform.tar.gz"
done
.github/scripts/release-build.sh wheels
.github/scripts/release-build.sh programs-wheel
.github/scripts/release-build.sh web-wheel
uvx twine check --strict dist/*
.github/scripts/release-build.sh installed
```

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
| `publish to PyPI`, of any package | PyPI holds files of the version this run did not build: find out why before anything else. Otherwise rerun it; it uploads only what is missing. Where the GitHub release is out and a package is missing, the version is on GitHub and cannot be installed yet: rerun it soon. `The release of vX.Y.Z is not published with this run's files`: GitHub did not have the release yet, or somebody changed it since: look at it, and rerun. `invalid-publisher`: PyPI's trusted publisher must name owner `humanfia`, repository `humanize`, workflow `publish.yml`, environment `pypi`. Each of the four packages has a publisher of its own there; a package new to PyPI needs a pending one before its first release |
| `publish the release` | PyPI has the version of `hmz-flowrt` alone: rerun it, as a new dispatch is another version; the other packages are uploaded after it, in the same rerun. A draft or a tag that is not this run's, or a published release that differs stops it: find out who made it before anything else |

GitHub reruns a run for 30 days. A version that reached PyPI but whose run could not be finished
in that time is abandoned: yank it on PyPI with a reason naming the next version, say so at the top
of the GitHub release's notes where there is one, and release that next version.
