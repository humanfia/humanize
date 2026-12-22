---
title: CI
description: Read what CI runs on a pull request, every night and before a release, when each job runs, and how to follow a failure.
---

# CI

Every check lives in `.github/workflows/_suite.yml` (non-entrypoint workflows carry a leading `_`).
Three entrypoint workflows call it with a `mode` (`pr`, `pr-release`, `main`, or `release`):

| Workflow | Runs on | Mode & scope of `_suite.yml` |
| --- | --- | --- |
| `pr-check.yml` | pull request `opened`, `synchronize`, `reopened`, `edited` | `pr` (non-release base) or `pr-release` (`release/**` base): on Linux alone, only the jobs the change could alter, plus `pr-policy` (Conventional Commit PR title check in `pr`, release-line cherry-pick check in `pr-release`). **`merge-ready`** is the one check that gates a merge |
| `full-check.yml` | every night on `main`; on every push to `release/*`; by hand on any branch | `main`: everything, on Linux, macOS and Windows, whatever changed, plus `release-app` on `main` and `release/X.Y` |
| `publish.yml` | a maintainer's dispatch of a release, with its version, on the branch the version goes on | `release`: everything, as `full-check.yml`, on the commit released, once `release-line.sh` has planned it, and before anything is built to be published ([Releasing](releasing.md)) |

| Job | Runs | In `pr-check.yml` when the change touched |
| --- | --- | --- |
| `plan` | validates `mode` and decides what the rest runs | always |
| `pr-policy` | in `pr` mode, checks that the PR title follows Conventional Commits; in `pr-release` mode, checks that the title and every commit are fixes cherry-picked from `main` | always (on PRs) |
| `release-app` | verifies the Release App token can create and delete an annotated tag and branch at the tip of `main` or `release/X.Y` | never: `main` and `release` modes on `main`/`release/X.Y` only |
| `static` | every pre-commit hook, the specs of `protocol/` through their validators, then the 11 Python wheels and sdists built as a release builds them and checked with `twine`, plus isolated-install verification (`hmz-sdk` without `hmz-daemon`/`hmz-coganchor`, default `hmz` without optional extras) | always |
| `coganchor-debug (<os>)` | builds the debug `coganchor` once per system and writes its cache before any non-unit test shard starts | whenever a non-unit shard of `tests` runs |
| `tests (<os>, <suites>)` | a shard: its suites one by one, `unit` a package at a time (`packages/<pkg>/tests/unit`), `pkg-<pkg>` (`packages/<pkg>/tests/integration`), and cross-package topics (`tests/integration/test_<topic>_*.py`). Four shards on Linux and two on macOS, which `.github/test-shards.yml` lays out by the time of each suite | that package, or what that suite's tests import; or, for every shard, `.github/actions/coganchor-debug/` |
| `js` | the web page and JS SDK modules, by `node --test` | `packages/hmz-web-ui/`, `packages/hmz-sdk-javascript/`, or `protocol/daemon/openrpc.json` |
| `vendor` | `packages/hmz-web-ui/static/vendor/` is what `packages/hmz-web-ui/vendor/` builds, byte for byte | either, `packages/hmz-web-ui/package.json`, or the workspace's `package.json`, `pnpm-workspace.yaml` or `pnpm-lock.yaml` |
| `docs` | the site's `check:pictures -- --skip-shots`, `check:words`, `build`, `check:anchors` and `check:phone` (full `/shots/` capture and validation run in `docs.yml`) | `docs/`, `packages/hmz/pyproject.toml`, or the workspace's `package.json`, `pnpm-workspace.yaml` or `pnpm-lock.yaml` |
| `coganchor (<os>)` | `cargo fmt`, `clippy`, `test`; in a full run also on macOS, and a static musl build on Linux | `packages/hmz-coganchor/`, the workspace's `Cargo.toml` or `Cargo.lock`, or `protocol/coganchor/node.proto` |
| `landlock (<kernel>)` | the real Landlock ABI in QEMU: on Linux 5.15 that a fence on paths is refused; on 6.8, 6.10, 6.12 and 7.1 its path (truncation included), TCP, signal and abstract Unix socket behaviour | never: `main` and `release` modes only |
| `desktop`, `desktop-windows` | `cargo fmt`, `clippy`, `test` and an unoptimised build of the app (`packages/hmz-desktop/`) | never: `main` and `release` modes only |

In `pr-check.yml`, `plan` reads the filters written in `_suite.yml`: a job runs only where the
change could alter its result. `pyproject.toml`, any `packages/hmz*/pyproject.toml`, `uv.lock`,
a file directly in `packages/hmz-core/src/hmz/`, `tests/support/homes.py`, `tests/support/integration.py`,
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
upload. A full run asks for up
to 4 macOS jobs, and the organisation runs at most 5. A job GitHub could not give a runner ends
with "The job was not acquired by Runner of
type hosted even after multiple attempts" (in our runs, after 15 minutes or more): rerun the failed
jobs. For the newest run on `main`, `_alert.yml` does that once by itself, as below.

A red nightly is fixed forward, by a pull request of its own on `main`. A release needs no
earlier full run: its own run is the full matrix of the commit it releases, on `main` for an
alpha or a beta that starts its line, on `release/X.Y` for every later version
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
| the debug `coganchor` the integration tests run | the system, the workspace's Cargo files and the crate's sources; `_suite.yml`'s `coganchor-debug` job builds it once per system before the test shards restore it |
| Rust's `target/` (`rust-cache`) | the workspace's lockfile and the toolchain |
| each Landlock kernel | its version, `ci/kernel.config` and the script that builds it |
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
- `docs.yml` captures interface screenshots, builds and deploys the documentation site from `main` on a docs or UI change or by hand;
  its fast checks run in `_suite.yml`'s `docs` job and gate `merge-ready`.
