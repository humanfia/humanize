---
title: Where a test goes
description: Put a Python test in the one directory that decides when it runs.
---

# Where a test goes

A Python test goes in exactly one of three directories. The directory decides when it runs;
there is no marker to write.

| Directory | Holds | Rules |
| --- | --- | --- |
| `tests/unit/<package>/` | one top-level `hmz` package alone, in the directory named for it; the modules at the top of `packages/hmz-core/src/hmz/`, `atomic`, `places`, `settings`, `telemetry`, `where`, `memory`, `page` and `model`, in `tests/unit/hmz/` | only the package's public names, never a `_private` name or module; every other `hmz` package mocked; no subprocess, no socket. Its tests finish in 3 minutes |
| `tests/integration/test_<topic>_*.py` | packages wired together against fakes this repository writes | flat; the topic is one of `core`, `agents`, `tui`, `daemon`, `anchor`, `web`, `reach`, and CI runs each alone. A topic finishes in 10 minutes. No browser |
| `e2e/` | real agents on real tasks; in `e2e/web/`, the web page driven in real browsers through Playwright; in `e2e/docs/`, the scenes that make the docs' pictures | never in CI. 5 to 30 minutes and real tokens a test outside `web/` and `docs/`. Run only the file that covers a path you changed |

- `uv run pytest` runs unit and integration and leaves `e2e` out. Name a file to run
  an end-to-end test. It skips, saying why, when this machine lacks what it needs.
- `e2e/web/` and `e2e/docs/` need browsers:
  `uv run playwright install chromium webkit`.
- The Rust crate's tests are in `packages/hmz-coganchor/`, in-file `#[cfg(test)]` modules and
  `packages/hmz-coganchor/tests/`, and run with `cargo test -p coganchor`.
- The web page's JavaScript tests are in `packages/hmz-web-ui/tests/` and run with
  `node --test 'packages/hmz-web-ui/tests/*.test.mjs'`.
- A new directory under `tests/unit/` needs a `unit-<package>` filter in the `plan` job of
  `.github/workflows/suite.yml`. A new topic needs an `integration-<topic>` filter there and a
  place in one of the shards of each layout of `.github/test-shards.yml`, Linux's and macOS's.
  `tests/integration/test_core_ci_filters.py` fails when either is missing, or when a
  topic's filter leaves out a package its tests import.
- Every test runs with its own `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_STATE_HOME`,
  `XDG_CACHE_HOME`, `HOME` and `TMPDIR`. A test that writes into your real Humanize directories
  or `~/.hmz` fails the run: `tests/homes.py`, which the root `conftest.py` loads for both
  trees, sees to it. A scratch script outside `tests/` and `e2e/` sets them itself.
- The TCP fixtures use `doubles_daemon.serve_tcp` to run `hmz ctl run` with a standalone TCP
  connector (`hmz-connector-tcp`) without a controlling terminal and with a stand-in login shell.
  The daemon environment test supplies a profile of its own and checks its exports.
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
