---
title: Where a test goes
description: Put a Python test in the directory that matches its package boundary and decides when it runs.
---

# Where a test goes

Tests follow a two-tier monorepo layout: package-local tests live inside `packages/<pkg>/tests/`,
and workspace-level cross-package and end-to-end tests live under the single root `tests/`
directory. The directory decides when a test runs; there is no marker to write.

| Directory | Holds | Rules |
| --- | --- | --- |
| `packages/<pkg>/tests/unit/` | unit tests for one package alone (multi-module packages like `hmz-drivers` group by subpackage underneath) | only public names, never a `_private` name or module; only `<pkg>` and its declared `pyproject.toml` dependencies; other `hmz` packages mocked; no subprocess, no socket. Its tests finish in 3 minutes |
| `packages/<pkg>/tests/integration/` | single-package integration tests against fakes or binaries within `<pkg>`'s declared dependencies | may start subprocesses or sockets; MUST stay within `<pkg>` and its declared `pyproject.toml` dependencies (enforced by `test_core_ci_filters.py`). No browser |
| `tests/integration/test_<topic>_*.py` | cross-package integration tests (wiring sibling packages outside each other's declared deps) and workspace-level governance/contract tests | flat; the topic is one of `core`, `anchor` and `web`, and CI runs each alone. A topic finishes in 10 minutes. No browser |
| `tests/e2e/` | real agents on real tasks, and what they run with: example drivers and a sample project | never in CI. Run only the file that covers a path you changed |

- `uv run pytest` runs all `packages/*/tests/{unit,integration}` and `tests/integration` suites and
  leaves `tests/e2e` out. Name a file to run an end-to-end test. It skips, saying why, when this
  machine lacks what it needs.
- A Rust crate's tests are its in-file `#[cfg(test)]` modules and `packages/<crate>/tests/*.rs`,
  and run with `cargo test -p <crate>`. Cargo ignores the `unit/` and `integration/` Python
  subdirectories of `packages/hmz-coganchor/tests/` because they contain no `main.rs`. The
  daemon's tests drive the built `hmz-daemon` over its socket.
- JavaScript tests live in `packages/hmz-web/tests/` (`node --test 'packages/hmz-web/tests/*.test.mjs'`)
  and `packages/hmz-sdk-javascript/tests/` (`node --test 'packages/hmz-sdk-javascript/tests/*.test.mjs'`).
- Shared Python test infrastructure (`homes.py`, `standing.py`, `held.py`, `fakes.py`, `unit.py`,
  `integration.py`, `flows/`, doubles) lives in `tests/support/`.
- A new package unit directory under `packages/<pkg>/tests/unit/` needs a `unit-<pkg>` filter in
  the `dispatch` job of `.github/workflows/pr-check.yml` and an entry in `full-check.yml`'s
  `RUNTIMES` map. A new package integration directory under `packages/<pkg>/tests/integration/`
  needs a `pkg-<pkg>` filter in `pr-check.yml`. A new root topic needs an `integration-<topic>`
  filter in `pr-check.yml` and an `integration/<topic>` task in `full-check.yml`.
  `tests/integration/test_core_ci_filters.py` fails when any filter, inventory entry, `protocol/`
  read, or package dependency boundary is violated.
- Every test runs with its own `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_STATE_HOME`,
  `XDG_CACHE_HOME`, `HOME` and `TMPDIR`. A test that writes into your real Humanize directories
  or `~/.hmz` fails the run: `tests/support/homes.py`, which the root `conftest.py` loads for
  every test tree, sees to it. A scratch script outside `tests/` and `packages/*/tests/` sets
  them itself.
- The simulated SSH host's default account shell resets `PATH` at login. Agent doubles it
  needs go in that host's `~/.local/bin`. Shell-compatibility cases can select an installed
  account shell to parse the SSH command and run its login profile.
- Use `wrapped` to wait for TUI text that can fold around a fixture path. Use
  `contains_wrapped` to check presence or absence in captured screen text. Both handle breaks
  within a word or file name.
- **Never copy a sign-in into a test's home.** Codex's and Claude Code's logins renew
  themselves, and a renewal cancels every other copy of the token: a copy of
  `~/.codex/auth.json` or `~/.claude/.credentials.json` in a container or temporary home signs
  your machine out. Run the CLI as local, or mount its own home where it is. The run fails if
  a temporary directory holds such a token.
