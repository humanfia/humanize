---
title: CI
description: Read what CI runs on a pull request, every night and before a release, when each job runs, and how to follow a failure.
---

# CI

Two standalone workflows run the repository's checks, sharing one atomic task executor
(`.github/scripts/ci-run-task.sh`) so PR and full verification execute identical commands:

| Workflow | Runs on | Topology & scope |
| --- | --- | --- |
| `pr-check.yml` | pull request `opened`, `synchronize`, `reopened`, `edited` | 3 stages on `ubuntu-latest` alone: `dispatch` (Conventional Commit PR title check + path filters) → every matched check 1-to-1 (`static`, `docs`, matched `hmz-*`, matched `integration/*`), in `run` or, after `debug-bins` has warmed the musl debug-bin cache, in `run-built` → **`merge-ready`** (the one check that gates a merge) |
| `full-check.yml` | every night on `main`; on every push to `release/*`; by hand on any branch; via `workflow_call` from `publish.yml` | 3 stages across all platforms: `dispatch` → `run` across 11 runtimes (`ubuntu-0` to `ubuntu-8` on `ubuntu-latest`, `macos-0` on `macos-latest`, `windows-0` on `windows-latest`) without early-stop → `analyze` (aggregates JSON artifacts, writes step summary, manages `main is red` issue on `main`, and sets the final status) |
| `publish.yml` | a maintainer's dispatch of a release, with its line and stage, on `main`, which sends all but an alpha on to `release/X.Y` | plans the release, calls `full-check.yml` (`post_issue: false`) on the commit released, and only then builds and publishes ([Releasing](releasing.md)) |

## `pr-check.yml` (pull requests, `ubuntu-latest` only)

`pr-check.yml` is completely self-contained and never merges packages or topics. `dispatch` emits
every matched item 1-to-1, each a check of the name below:

| Task | Runs | Selected when the change touched |
| --- | --- | --- |
| `static` | every pre-commit hook, the specs of `protocol/` through their validators, the wheel and sdist of every PyPI package checked with `twine`, and [what the locks name](#dependencies) | always |
| `docs` | the site's `check:pictures`, `check:words`, `build`, `check:anchors` and `check:phone` | `docs/` or `packages/hmz/pyproject.toml` |
| `hmz-flowrt`, `hmz-sdk-python`, `hmz-cli`, `hmz-tui` | each pure/lightweight Python package's unit (and package-integration, for `hmz-cli`) tests | that package or what its tests import |
| `hmz-web` | `hmz-web` Python unit tests, browser ES module tests (`node --test`), and vendored bundle verification (`pnpm build`) | `packages/hmz-web/`, `packages/hmz-sdk-javascript/`, or `protocol/daemon/openrpc.json` |
| `hmz-sdk-javascript` | `hmz-sdk-javascript` ES module tests (`node --test`) | `packages/hmz-sdk-javascript/`, `protocol/sdk-js/**` or `protocol/daemon/openrpc.json` |
| `hmz-connector` | `cargo fmt`, `clippy`, and `cargo test` for `hmz-connector` | `packages/hmz-connector/`, `Cargo.toml`/`Cargo.lock`, or `protocol/connector/**` |
| `coganchor` | `coganchor` Rust `fmt`/`clippy`/`test` (withheld + own Landlock terminals, bubblewrap required), and the unit and integration tests of the Python package `hmz.coganchor` (Landlock without userns + AppArmor bubblewrap), every test in a clean container | `packages/coganchor/`, `packages/hmz-drivers/`, `Cargo.toml`/`Cargo.lock`, `protocol/coganchor/**`, or `.github/scripts/build-coganchor-debug.sh` |
| `hmz-daemon` | the tests of `hmz-daemon` but for those next, several test executables at once | `packages/hmz-daemon/`, `packages/hmz-flowrt/src/`, `Cargo.toml`/`Cargo.lock`, `protocol/{daemon,envdriver,flow,harnessdriver}/**`, or a double of `tests/support/` that the differential reads |
| `hmz-daemon/differential` | the golden records and the requests by chance of `packages/hmz-daemon/tests/differential`, asked of the static musl debug `hmz-daemon` | the same as `hmz-daemon` |
| `hmz-daemon/alone` | `cargo fmt` and `clippy` for `hmz-daemon`, and then the test executables of the daemon that are run with nothing beside them; on a runner also the golden records that want the machine changed for them, without ripgrep and on a full disk | the same as `hmz-daemon` |
| `hmz-drivers` | `hmz-drivers` unit and package-integration tests, but for those of `hmz.coganchor` | `packages/hmz-drivers/`, its runtime dependencies, or the daemon's crates |
| `integration/core`, `integration/daemon`, `integration/tui`, `integration/web`, `integration/anchor`, `integration/agents`, `integration/reach` | cross-package integration tests under `tests/integration/test_<topic>_*.py` (1 job per topic) | what that topic's tests import, or `.github/scripts/build-coganchor-debug.sh` |

`coganchor` lints and builds on the runner, and tests in Docker containers alone, by
`packages/coganchor/ci/in-container.sh`: each Rust test executable, which cargo hands it as its
runner, and each run of pytest has a new one, of the image that `packages/coganchor/ci/Dockerfile`
makes. Each begins with `preflight.py`, which fails where a program or a feature of the kernel is missing
that a test would be skipped for, or pass without. The image is built once in a run, in about 40 seconds. What AppArmor lets an ordinary user do is said to
the kernel, which the containers share with the runner: the task sets it on the runner, and puts it back.
Everything else that runs `coganchor` (`integration/*`, `hmz-drivers`, `hmz-daemon`) does so on the
runner itself, `runtime/linux-landlock` in QEMU, and `macos-0` on the Mac.

Those that run the static musl debug `coganchor`, `hmz-connector` and `hmz-daemon` (every
`integration/*`, `hmz-daemon/differential`, and the integration tests of `coganchor` and
`hmz-drivers`) are in the matrix of `run-built`, which waits for the job `debug-bins`: Python/JS/docs
PRs hit `main`'s cache in seconds, while Rust-touching PRs build the binaries there once, and the
checks restore them without compiling Rust in parallel. Every other check is in the matrix of `run`
and starts as soon as `dispatch` has ended, `hmz-daemon` and `hmz-daemon/alone` among them: their
tests run a `coganchor` they build themselves, and keep in a cache for as long as its sources stay. Both jobs are one definition of
steps. Where no check needs the binaries, `debug-bins` and `run-built` are skipped, and `merge-ready`
passes; it fails where they are skipped for any other reason.

`pyproject.toml`, any `packages/hmz*/pyproject.toml`, `uv.lock`, `tests/support/homes.py`,
`tests/support/{cogs,integration,suite}.py`, or `packages/hmz-drivers/tests/support/client.py` run every package and topic. A change to
`pr-check.yml` runs every check only if `.env`, `.permissions`, `.on`, or a job between `dispatch`
and `merge-ready` changed;
editing filters runs only `integration/core` (where `tests/integration/test_core_ci_filters.py` verifies
every filter against test imports). A change to `.github/scripts/ci-run-task.sh` or a pull request
touching 3,000+ files runs all PR checks. Every other file of `.github/scripts` is named in the filter
of what it runs or of its tests, which the same test holds. `dispatch` fails if any suite lacks a filter or any
filter lacks a suite.

## Dependencies

`static` runs `.github/scripts/dependencies.sh` in both workflows, which reads the locks, builds nothing,
and holds them to `deny.toml` with [cargo-deny](https://embarkstudios.github.io/cargo-deny/):

| What it looks at | On a pull request | Every night, on `release/*` and before a release |
| --- | --- | --- |
| the licence of each crate of `Cargo.lock`, that each is from crates.io, and that no version is `*` | fails | fails |
| advisories on the crates, unmaintained ones among them, and versions that were yanked | warns | fails |
| advisories on the packages of `uv.lock` and of `packages/hmz-desktop/scripts/build-dmg.py.lock`, by `uv audit` | warns | fails |

An advisory is published when it is, and is no fault of a pull request that was open that day: `main` turns
red the night after, and a release waits. Then, by a pull request on `main`:

- take a version without it: `cargo update -p <crate>`, or `uv lock --upgrade-package <package>`,
  with `--script packages/hmz-desktop/scripts/build-dmg.py` for what builds the disk image, which has a
  lock of its own;
- or, where there is none yet, or it does not reach this code, or the update has to wait, add a line to
  `ignore` in `deny.toml`, with its id, a reason that somebody else can check, and what the line goes with.
  For a Python package, that is `ignore` of `[tool.uv.audit]` in `pyproject.toml`, with the reason in a
  comment.

A line of `deny.toml` that nothing meets any more is warned of: delete it. The pnpm locks are left to
Dependabot, whose alerts cover them.

What a release is built with is held by hash as well: `release-build.sh toolchain` takes Zig and
`cargo-zigbuild` from PyPI by `sha256`, so raise a version there together with its hashes, from
`https://pypi.org/pypi/<name>/<version>/json`. The image of the container of `e2e/machines` is
pulled by the digest in `tests/e2e/machines/Dockerfile`, which Dependabot raises. A swarm asks the registry
for the tag itself, so its task may be of a newer one.

## `full-check.yml` (`dispatch` → `run` → `analyze`)

macOS, Windows, and the 5-kernel QEMU Landlock matrix are not in `pr-check.yml`, so a pull request
merges after Linux alone passes. `full-check.yml` runs everything every night on `main` (at 10:17
UTC), on every push to `release/*`, and from `publish.yml` before a release is built. Where a
change is likely to break macOS, Windows, or a Landlock kernel, run `full-check.yml` on its branch
before merging:

```sh
gh workflow run full-check.yml --ref <branch>
gh workflow run full-check.yml --ref <branch> -f runtimes='macos-0 windows-0'  # those alone
```

The documentation's scenes and the web page's tests gate a release with the rest, so one that fails
now and then holds one up and is to be mended.

A run of some runtimes alone passes on those alone, and neither opens nor closes the issue below.

`dispatch` holds a single declarative `RUNTIMES` YAML map assigning atomic tasks to generic
runtimes (`ubuntu-latest`, `macos-latest`, and `windows-latest`):

| Runtime | Runner | Assigned tasks |
| --- | --- | --- |
| `ubuntu-0` | `ubuntu-latest` | alone: `hmz-connector`, `coganchor` (incl. musl release), `hmz-web`; at once: `hmz-drivers`, `integration/core`, `static`, `hmz-flowrt`, `docs`, `hmz-cli`, `integration/reach`, `integration/anchor`, `hmz-tui`, `hmz-sdk-python`, `integration/web`, `integration/agents`, `hmz-sdk-javascript` |
| `ubuntu-1` | `ubuntu-latest` | alone: `hmz-daemon/alone`, `hmz-daemon`; at once: `hmz-daemon/differential`, `integration/daemon`, `runtime/linux-landlock` (5 QEMU kernels: `5.15`/ABI 1, `6.8`/ABI 4, `6.10`/ABI 5, `6.12`/ABI 6, `7.1`/ABI 9) |
| `ubuntu-2` | `ubuntu-latest` | at once: `e2e/machines`: a stand-in agent's coding task on a docker container, a swarm task and a host over ssh, and the two example environment drivers; none of them may be skipped. `runtime/macos-lint`: `cargo fmt` of every crate and `clippy` of what each is on a Mac (`--target aarch64-apple-darwin`), which needs no Mac. `integration/tui` |
| `ubuntu-3`, `ubuntu-4`, `ubuntu-5` | `ubuntu-latest` | `e2e/docs-1-of-3`, `e2e/docs-2-of-3` and `e2e/docs-3-of-3`: the scenes of `tests/e2e/docs/` on the built daemon, a third of the pages each, their pictures drawn and thrown away |
| `ubuntu-6`, `ubuntu-7`, `ubuntu-8` | `ubuntu-latest` | `e2e/web-chromium`, and `e2e/web-webkit-1-of-2` and `e2e/web-webkit-2-of-2`: the web page over the built daemon, `tests/e2e/web/`, in Chromium, and in WebKit half of the files each; none may be skipped but what WebKit itself does not do |
| `macos-0` | `macos-latest` | alone: `runtime/macos-build` (the programs and tests that the others run); at once: `e2e/macos` (the scenes of `tests/e2e/docs/` named in `MAC_SCENES`: a stand-in agent's work is run, stopped, put back and shared between worktrees), `runtime/macos-desktop` (the app and its headless DMG), `runtime/macos-tests` (what a Mac alone has: Seatbelt, how its processes end, a second launch of the app) |
| `windows-0` | `windows-latest` | at once: `runtime/windows-desktop` (the NSIS installer; what it installs is started, opens its window and is uninstalled) and `runtime/windows-lint` (`clippy` of `hmz-desktop`) |

macOS and Windows run what is theirs alone, and some tests from end to end. **What Linux runs too, unit
and integration tests above all, is not run there.** `.github/scripts/mac_tests.py` finds a Mac's own tests in
the source: Rust ones that a `cfg` leaves out everywhere else, and Python ones that are skipped
everywhere else. Write one like that and it is run. `hmz-desktop` has no unit tests.

To rebalance runtime durations or add an Ubuntu runtime (for example `ubuntu-9`), edit only the
`RUNTIMES` map in `full-check.yml`'s `dispatch` job; `run` and `analyze` pick up the change
automatically and `test_core_ci_filters.py` verifies complete coverage by Ubuntu.
macOS and Windows keep one runtime each, which the same test holds.

Inside each `run (<id>)` job, `.github/scripts/ci-run-task.sh report` runs every assigned task to
completion without early-stop (`set +e`), writes `results/<id>.json` (per-task status, exit code,
duration, and bounded failure log tail), and uploads it (`if: always()`). The JSON is written anew after
each task, so that a job cut off by its limit still reports what had ended.

Every runtime with several tasks runs `at_once` of them at a time, in the order they are listed: put the
longest first. The first `alone` of them run before that, one after another: name one there only where it
changes the machine, the checkout or the programs that others run. Each of the others is printed whole
once it has ended, after a line `Running <task>` as it begins, and every one is reported by itself.

What hangs on `macos-0` is named, with what it had printed, once `within` seconds are over, 5 minutes
before the job's `timeout`. A task there is no time left for fails with `never ran`.

The scripts of the workflows are in `.github/scripts/`, and no step of a workflow holds one.

`runtime/macos-lint` runs its `clippy` through `.github/scripts/for_a_mac.py`, on Linux. `rustc` reads
the same code for the same target as on a Mac, `cfg` by `cfg`; the C that some build scripts compile is
stood in for by empty objects, as a check links nothing. Of what a Mac's own lint would check, it leaves
out `swift-rs` alone, which is no code of ours: a build script uses it where the host is a Mac. That it builds and works `macos-0` tells.

Every task gets an `XDG_RUNTIME_DIR` of its own, and fails if it leaves `/tmp/hmz-<uid>`, the machine
directory of a Humanize that has none: while it is there, Landlock refuses each fence that writes
`/tmp`, and other tests fail by chance. The task's output then says which programs ran when it was made.

`analyze` (`if: always()`) downloads every runtime artifact, reconciles against `dispatch`'s
expected runtime and task inventory (flagging missing, timed-out, or cancelled runtimes), writes a
complete Markdown report to `$GITHUB_STEP_SUMMARY`, and exits with the authoritative pass/fail
status. On `main` (non-`workflow_call`), `analyze` also directly manages the single
`main is red: full-check.yml did not pass` issue: opening or commenting once per
`(run <id> attempt <attempt>)` with sanitized failure details when red, and commenting and closing
the issue once `main` passes again.

`full-check.yml` uses per-branch concurrency (`cancel-in-progress: true`), so a newer push or
dispatch on the same branch replaces an earlier run. The checks of a release are in a group apart, so
they and those of the branch replace neither. `publish.yml` runs in its own concurrency
group (`queue: max`). All macOS jobs in `full-check.yml` and `publish.yml` run on GitHub's
`macos-latest` runners.

A red nightly is fixed forward by a pull request on `main`. To see how the latest full runs on
`main` ended: `gh run list --workflow full-check.yml --branch main`.

## Caches

GitHub lets a run read the caches of its own branch and of `main`. `full-check.yml`'s runs on
`main` write them, nightly, and pull requests and releases read them. Each is keyed by what it is
built from, and a run that hits a cache writes nothing:

| Cache | Keyed by |
| --- | --- |
| uv's (`setup-uv`) | `uv.lock` and the system |
| pre-commit's hooks | `.pre-commit-config.yaml` |
| the npm package pyright fetches | `uv.lock` |
| the npm packages that validate `protocol/` | their versions, in `env` (`REDOCLY`, `ASYNCAPI`) |
| the debug `coganchor`, `hmz-connector` and `hmz-daemon` the Linux integration tests run | the system, the workspace's Cargo files and the crates' sources; `debug-bins` (in `full-check.yml`, `dispatch`) warms them once on miss before matrix jobs restore them |
| Rust's `target/` (`rust-cache`) | the machine of `full-check.yml` that compiled it (`rust_cache_key`), the workspace's lockfile and the toolchain |
| all 5 Landlock kernels | the kernel versions, `ci/kernel.config` and `ci/landlock-kernel-matrix.sh`; and, of a run that ended before all were built, how many there are: the next goes on from those |
| pnpm's store | the `pnpm-lock.yaml` of `docs/`, `packages/hmz-desktop/` and `packages/hmz-web/` together; in `docs.yml`, that of `docs/` alone |
| the docs' Chromium (`docs` task) | `docs/pnpm-lock.yaml` |

All of them have 10 GB together, and past that GitHub drops what was read longest ago. Rust's `target/`
is up to a gigabyte for each machine and uv's a quarter of one, so only runs on `main` write those: a
pull request's check, or a run on another branch, reads what the machine that runs the same tasks
compiled there, and compiles the workspace's own crates and what its lockfile changed.

## Following a failure

- CI runs each package and topic alone, so a test that leans on another's passes in a plain
  `uv run pytest` and fails there. Run the one command: `uv run pytest packages/<pkg>/tests/unit`,
  `uv run pytest packages/<pkg>/tests/integration`, or `uv run pytest tests/integration/test_<topic>_*.py`,
  or reproduce the exact CI command with `.github/scripts/ci-run-task.sh run <task>`.
- `static` prints the diff each hook wants: run `uv run pre-commit run --all-files`, commit
  what it changed, and push. For the dependencies run `.github/scripts/dependencies.sh`.
- `hmz-daemon`, `hmz-daemon/alone` and `hmz-daemon/differential` run between them what
  `cargo test -p hmz-daemon` runs. The first goes through `.github/scripts/side_by_side.py`:
  most of its test executables wait for processes, so several run at once, and each is printed whole
  once it has ended, after a line `Ran hmz-daemon/<target>`. One that hangs is ended after
  `EACH_WITHIN` seconds, and `did not end within` stands before what it had printed. What failed is
  named in the last lines. Run one alone with `cargo test -p hmz-daemon --test <target>`. The second
  runs those named in `ALONE` of `ci-run-task.sh` one after another, once its lint is done: name a
  target there that holds a clock or a load to a bound, or that takes much longer than any other. The
  third says first what of `protocol/daemon` no record holds (`covered.py` there: record a case of it,
  or say in its `NEVER` why none can be had), and prints `DIFFERS` before each record that is not
  met; go through one alone with
  `python3 packages/hmz-daemon/tests/differential --left golden <case>`. A process that a test
  leaves running fails any of them.
- `gh pr checks --watch` follows a PR run, and `gh run view --log-failed` prints what failed. In
  `full-check.yml`, `analyze`'s step summary lists every failed or missing task across all
  runtimes along with failure log tails.
- `docs.yml` builds and deploys the documentation site from `main` on a docs change or by hand;
  every check of the site runs in the `docs` task and gates `merge-ready`.
