---
title: CI
description: Read what CI runs on a pull request, every night and before a release, when each job runs, and how to follow a failure.
---

# CI

Every check lives in `.github/workflows/_suite.yml` (non-entrypoint workflows carry a leading `_`).
Three entrypoint workflows call it with a `mode` (`pr`, `main`, or `release`):

| Workflow | Runs on | Mode & scope of `_suite.yml` |
| --- | --- | --- |
| `pr-check.yml` | pull request `opened`, `synchronize`, `reopened`, `edited` | `pr`: on Linux alone, only the package and topic jobs the change could alter, plus PR title Conventional Commit validation inside `plan`. **`merge-ready`** is the one check that gates a merge |
| `full-check.yml` | every night on `main`; on every push to `release/*`; by hand on any branch | `main`: everything, across all layers and runtimes (`linux-landlock`, `macos`, `windows`), whatever changed |
| `publish.yml` | a maintainer's dispatch of a release, with its version, on `release/X.Y` | `release`: everything, as `full-check.yml`, on the commit released, once `release-line.sh` has planned it, and before anything is built to be published ([Releasing](releasing.md)) |

Jobs in `_suite.yml` are organized in four layers (`repo gate` → `module/package` → `topic` → `runtime`):

| Job | Layer | Runs | In `pr-check.yml` when the change touched |
| --- | --- | --- | --- |
| `plan` | Repo gate | validates `mode`, checks PR title Conventional Commits in `pr` mode, and plans every downstream job | always |
| `static` | Repo gate | every pre-commit hook, the specs of `protocol/` through their validators, and the 8 Python wheels and sdists checked with `twine` | always |
| `docs` | Repo gate | the site's `check:pictures`, `check:words`, `build`, `check:anchors` and `check:phone` | `docs/`, `packages/hmz/pyproject.toml`, or workspace pnpm files |
| `debug-bins` | Repo gate | builds the shared static musl debug `coganchor` and `hmz-connector` once on Linux and writes their cache before integration consumers start | whenever `pkg / hmz-coganchor` (integration), `pkg / hmz-daemon` (integration), or any `topic / *` runs |
| `pkg / <package>` (`hmz-flowrt`, `hmz-sdk-python`, `hmz-cli`, `hmz-tui`) | Module / Package | each pure/lightweight Python package's unit (and package-integration, for `hmz-cli`) tests 1-to-1 | that package or what its tests import |
| `pkg / hmz-web` | Module / Package | `hmz-web` Python unit tests, 62 browser ES module tests (`node --test`), and vendored bundle verification (`pnpm build`) | `packages/hmz-web/`, `packages/hmz-sdk-javascript/`, `protocol/daemon/openrpc.json`, or workspace pnpm files |
| `pkg / hmz-sdk-javascript` | Module / Package | `hmz-sdk-javascript` ES module tests (`node --test`) | `packages/hmz-sdk-javascript/` or `protocol/daemon/openrpc.json` |
| `pkg / hmz-connector` | Module / Package | `cargo fmt`, `clippy`, and `cargo test` for `hmz-connector` | `packages/hmz-connector/`, `Cargo.toml`/`Cargo.lock`, or `protocol/connector/**` |
| `pkg / hmz-coganchor` | Module / Package | `coganchor` Rust `fmt`/`clippy`/`test` (withheld + own Landlock terminals; static musl release in full mode), Python unit tests, and Python integration tests (Landlock without userns + AppArmor bubblewrap) | `packages/hmz-coganchor/`, `Cargo.toml`/`Cargo.lock`, `protocol/coganchor/**`, or `.github/scripts/build-coganchor-debug.sh` |
| `pkg / hmz-daemon` | Module / Package | `hmz-daemon` Python unit and package-integration tests | `packages/hmz-daemon/`, its runtime dependencies, or `.github/scripts/build-coganchor-debug.sh` |
| `topic / core`, `topic / backend`, `topic / surfaces` | Topic | cross-package integration tests under `tests/integration/test_<topic>_*.py` (`core`; `daemon`/`anchor`/`agents`/`reach`; `tui`/`web`) | what those topics' tests import, or `.github/scripts/build-coganchor-debug.sh` |
| `runtime / linux-landlock` | Runtime | all 5 Linux Landlock kernels in QEMU (`5.15`/ABI 1, `6.8`/ABI 4, `6.10`/ABI 5, `6.12`/ABI 6, `7.1`/ABI 9) in one consolidated job | never: `main` and `release` modes only |
| `runtime / macos` | Runtime | single `macos-15` job running `coganchor` + `hmz-connector` Rust tests (Seatbelt, signals), `hmz-desktop` app + headless DMG build, and all Python package and topic suites | never: `main` and `release` modes only |
| `runtime / windows` | Runtime | `hmz-desktop` Rust checks and unoptimised NSIS installer on `windows-latest` | never: `main` and `release` modes only |

In `pr-check.yml`, `plan` reads the filters written in `_suite.yml`: a job runs only where the
change could alter its result. `pyproject.toml`, any `packages/hmz*/pyproject.toml`, `uv.lock`,
`tests/support/homes.py`, `tests/support/integration.py`,
or root `conftest.py` run every package and topic. A change to `_suite.yml` runs a job only where it changed that
job's own definition (its `if` aside), and every job where it changed the `env`, `permissions`
or inputs all of them share; its filters run nothing but the `core` topic, whose
`tests/integration/test_core_ci_filters.py` holds them to the tests. A pull request that changes 3,000 files or more reaches the most the API `plan` reads the
changed files from lists, so it may be cut short: it runs every fast-path Linux job, and none of
the Landlock, desktop or macOS ones. `plan` itself fails, in every run, on a topic or unit
package of tests with no filter, or a filter with none.

## What merges without macOS

macOS, the Landlock kernels and the desktop apps are not in `pr-check.yml`, so a pull request
merges after Linux alone passes. `full-check.yml` runs them every night on `main` (at 10:17 UTC)
and on every push to `release/*`, and `publish.yml` runs them on the commit it releases before it
publishes anything, so no release skips them. Where a
change is likely to break macOS, Windows or a Landlock kernel, run `full-check.yml` on its branch
before merging:

```sh
gh workflow run full-check.yml --ref <branch>
```

`full-check.yml` uses per-branch concurrency (`cancel-in-progress: true`), so a newer push or
dispatch on the same branch replaces an earlier run. `publish.yml` runs in its own concurrency
group: one release at a time, up to 100 waiting their turn, and none cancelled half-way through an
upload. A full run asks for just 1 macOS job (`runtime / macos` on GitHub-hosted `macos-15`), avoiding concurrent MacCloud acquisition contention. If GitHub still fails to acquire a hosted runner ("The job was not acquired by Runner of type hosted even after multiple attempts"), rerun the failed jobs; for the newest run on `main`, `_alert.yml` does that once by itself, as below.

All macOS CI and release jobs in `_suite.yml` and `publish.yml` run on GitHub-hosted `macos-15`
runners.

A red nightly is fixed forward, by a pull request of its own on `main`. A release needs no
earlier full run: its own run is the full matrix of the commit it releases on `release/X.Y`
([Releasing](releasing.md)). To see how the latest full runs on `main` ended:
`gh run list --workflow full-check.yml --branch main`.

`_alert.yml` opens an issue when the newest `full-check.yml` run on `main` fails, is cancelled
(such as by a job's time limit), times out or fails to start, or comments on the issue that is
open, once for each attempt; when the newest run passes, it closes the issue. Only the newest run
on `main` speaks. When its first attempt ended so only because no runner took its jobs, as
GitHub's own annotation on each of them says, `_alert.yml` reruns the failed jobs once instead,
notes the rerun in its job summary and posts nothing; a rerun it cannot make or confirm, and a
second attempt that fails too, are told in the issue. Core fields (run id, attempt, commit sha,
conclusion, URL) are validated against their exact form before posting; the issue also includes a
sanitized, bounded summary of the trigger, commit subject, job pass/fail/cancel/skip counts,
unsuccessful jobs (with direct links and failed step names), and up to three failure annotations
per job (degrading gracefully if optional API lookups fail).

## Caches

GitHub lets a run read the caches of its own branch and of `main`. `full-check.yml`'s runs on
`main` write them, nightly, and pull requests and releases read them. Each is keyed by what it is
built from, and a run that hits a cache writes nothing:

| Cache | Keyed by |
| --- | --- |
| uv's (`setup-uv`) | `uv.lock` and the system |
| pre-commit's hooks | `.pre-commit-config.yaml` |
| the npm package pyright fetches | `uv.lock` |
| the npm packages that validate `protocol/` | their versions, in `static`'s `env` |
| the debug `coganchor` and `hmz-connector` the Linux integration tests run | the system, the workspace's Cargo files and the crates' sources; `_suite.yml`'s `debug-bins` job builds them once on Linux before integration consumers restore them |
| Rust's `target/` (`rust-cache`) | the workspace's lockfile and the toolchain |
| all 5 Landlock kernels | the kernel versions, `ci/kernel.config` and `ci/landlock-kernel-matrix.sh` |
| pnpm's store | the workspace's `pnpm-lock.yaml` |
| the docs' Chromium (`_suite.yml`'s `docs` job) | `pnpm-lock.yaml` |

## Following a failure

- CI runs each package and topic alone, so a test that leans on another's passes in a plain
  `uv run pytest` and fails there. Run the one command: `uv run pytest packages/<pkg>/tests/unit`,
  `uv run pytest packages/<pkg>/tests/integration`, or `uv run pytest tests/integration/test_<topic>_*.py`.
- `static` prints the diff each hook wants: run `uv run pre-commit run --all-files`, commit
  what it changed, and push.
- `gh pr checks --watch` follows a run, and `gh run view --log-failed` prints what failed. In
  a `tests` log each package and topic is a group of its own, `unit tui` or `integration core`.
- `docs.yml` builds and deploys the documentation site from `main` on a docs change or by hand;
  every check of the site runs in `_suite.yml`'s `docs` job and gates `merge-ready`.
