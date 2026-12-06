---
title: CI
description: Read what CI runs on a pull request, when each job runs, and how to follow a failure.
---

# CI

`.github/workflows/ci.yml` runs on every push to a pull request and again in the merge queue.
One check gates a merge: **`ci-ok`**, green when every job of the run passed or was skipped.

| Job | Runs | When the change touched |
| --- | --- | --- |
| `static` | every pre-commit hook, then the wheel and sdist built and checked with `twine` | always |
| `tests (<os>)` | on Linux and macOS: `tests/unit/<package>` a package at a time, then `coganchor` built and `tests/integration/test_<topic>_*.py` a topic at a time | that package, or what that topic's tests import |
| `js` | on Linux: the page's modules, by `node --test` | `src/hmz/web/static/`, or the page's tests |
| `vendor` | `src/hmz/web/static/vendor/` is what `src/hmz/web/vendor/` builds, byte for byte | either |
| `coganchor (<os>)` | `cargo fmt`, `clippy`, `test` on Linux and macOS, and a static musl build on Linux | `crates/coganchor/` |
| `landlock (<kernel>)` | the real Landlock ABI and its path, TCP, signal and abstract Unix socket behaviour in QEMU, on Linux 5.15, 6.8, 6.10 and 6.12 | `crates/coganchor/` |
| `desktop`, `desktop-windows` | `cargo fmt`, `clippy`, `test` and an unoptimised build of the app | `desktop/` or `src/hmz/web/static/` |

The `changes` job decides what runs, from the filters written in `ci.yml`: a job runs only
where the change could alter its result. `pyproject.toml`, `uv.lock`, a file directly in
`src/hmz/` or the shared `conftest.py` files run every package and topic. A change to `ci.yml`
runs a job only where it changed that job's own definition (its `if` aside), and every job
where it changed the `env` or `permissions` all of them share; its filters and triggers run
nothing.

- CI runs each package and topic alone, so a test that leans on another's passes in a plain
  `uv run pytest` and fails there. Run the one command: `uv run pytest tests/unit/<package>`
  or `uv run pytest tests/integration/test_<topic>_*.py`.
- `static` prints the diff each hook wants: run `uv run pre-commit run --all-files`, commit
  what it changed, and push.
- `gh pr checks --watch` follows a run, and `gh run view --log-failed` prints what failed. In
  a `tests` log each package and topic is a group of its own, `unit tui` or `integration core`.
- `build-docs.yml` builds the site on a change to `docs/`, runs its `check:` scripts, and
  deploys it from `main`. It does not report to `ci-ok`.
