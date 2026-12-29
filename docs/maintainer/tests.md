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
| `tests/integration/test_<topic>_*.py` | cross-package integration tests (wiring sibling packages outside each other's declared deps) and workspace-level governance/contract tests | flat; the topic is one of `core`, `agents`, `tui`, `daemon`, `anchor`, `web`, `reach`, and CI runs each alone. A topic finishes in 10 minutes. No browser |
| `tests/e2e/` | real agents on real tasks; in `tests/e2e/machines/`, a stand-in agent on a real container, swarm task and ssh host; in `tests/e2e/web/`, the web page driven in real browsers through Playwright; in `tests/e2e/docs/`, the scenes that make the docs' pictures | `machines/`, `test_env_drivers.py`, `web/` and `docs/`, whose pictures are thrown away, run in `full-check.yml`: every night, on a push to `release/*` and before a release. The others are never in CI. 5 to 30 minutes and real tokens a test outside `machines/`, `web/` and `docs/`. Run only the file that covers a path you changed |

- `uv run pytest` runs all `packages/*/tests/{unit,integration}` and `tests/integration` suites and
  leaves `tests/e2e` out. Name a file to run an end-to-end test. It skips, saying why, when this
  machine lacks what it needs.
- `tests/e2e/web/` and `tests/e2e/docs/` need browsers:
  `uv run playwright install chromium webkit`.
- A Rust crate's tests are its in-file `#[cfg(test)]` modules and `packages/<crate>/tests/*.rs`,
  and run with `cargo test -p <crate>`. Cargo ignores the `unit/` and `integration/` Python
  subdirectories of `packages/hmz-coganchor/tests/` because they contain no `main.rs`. The
  daemon's tests drive the built `hmz-daemon` over its socket.
- Every test executable of `coganchor` takes in `packages/hmz-coganchor/tests/common/alone.rs`,
  which gives it an `XDG_RUNTIME_DIR` and a `TMPDIR` of its own before its `main`, and ends what is
  left of it after. A new `tests/*.rs` there needs its two lines, or `keeping_alone.rs` fails:

  ```rust
  #[path = "common/alone.rs"]
  mod alone;
  ```

  A debugger has to follow it into the process that it starts, which runs the tests. With
  `HMZ_TESTS_ALONE` set to anything it starts none, and the tests run in your own directories.
- JavaScript tests live in `packages/hmz-web/tests/` (`node --test 'packages/hmz-web/tests/*.test.mjs'`)
  and `packages/hmz-sdk-javascript/tests/` (`node --test 'packages/hmz-sdk-javascript/tests/*.test.mjs'`).
- Shared Python test infrastructure (`suite.py`, `daemons.py`, `homes.py`, `standing.py`,
  `held.py`, `unit.py`, `integration.py`, `flows/`, doubles) lives in `tests/support/`.
- What the tests of one package alone use lives in that package: beside the tests that import it,
  or in `packages/<pkg>/tests/support/` where both its unit and its integration tests do, as in
  `hmz-drivers`. Import it relatively (`from .logs import jsonl`): the package's directory has a
  hyphen in its name, which an absolute import cannot spell.
- The tests of `tests/` reach the daemon through its clients, its socket and its files, and run
  this checkout's Rust one. Pass `--daemon=python` to run the Python one of `target/oracle`,
  which says what the Rust one is to do. `tests/support/due.tsv` names the tests the Rust daemon
  does not pass yet, each expected to fail: one that passes fails the run until its row is taken
  out, which `--settle` does.
- What the daemon costs is measured by hand, on Linux, and by no check: in
  `packages/hmz-daemon/tests/differential/`, `soak.py` says what grows over many rounds, `load.py`
  what many epics, chats and clients take and hold, and `short.py` how long a short flow takes on
  two daemons, such as two builds or the Python one and this checkout's. Each says at its top how
  it is run. Compare memory by PSS, which counts a page that processes share once, and not by RSS.
- A new package unit directory under `packages/<pkg>/tests/unit/` needs a `unit-<pkg>` filter in
  the `dispatch` job of `.github/workflows/pr-check.yml` and an entry in `full-check.yml`'s
  `RUNTIMES` map. A new package integration directory under `packages/<pkg>/tests/integration/`
  needs a `pkg-<pkg>` filter in `pr-check.yml`. A new root topic needs an `integration-<topic>`
  filter in `pr-check.yml` and an `integration/<topic>` task in `full-check.yml`.
  `tests/integration/test_core_ci_filters.py` fails when any filter, inventory entry, `protocol/`
  read, or package dependency boundary is violated.
- Every test runs with its own `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_STATE_HOME`,
  `XDG_CACHE_HOME`, `HOME` and `TMPDIR`. A test that writes into your real Humanize directories
  or `~/.hmz` fails the run: `tests/support/homes.py`, which `tests/support/suite.py` loads
  for every test tree, sees to it. A scratch script outside `tests/` and `packages/*/tests/` sets
  them itself.
- `addopts` of the root `pyproject.toml` is all that loads `tests/support/suite.py`
  (`-p tests.support.suite`), so never run pytest with `-o addopts=` or with `-c` and another
  file: either takes the guard away, and the tests can reach your real home, runtime directory and
  daemon. For the same reason no package or subdirectory has a pytest configuration of its own
  (`[tool.pytest]`, `pytest.ini`, `pytest.toml`, `tox.ini`, `setup.cfg`), which
  `tests/integration/test_core_suite.py` holds.
- The TCP fixtures use `doubles_daemon.serve_tcp` to run `hmz ctl run` with a standalone TCP
  connector (`hmz-connector tcp`) without a controlling terminal and with a stand-in login shell.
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

## The port ledger

The daemon was a Python program before it was a Rust one.
`packages/hmz-daemon/tests/port-ledger.tsv` says what became of each test there was at commit
`3c92922b0`: a row a file, with these columns.

| Column | Says |
| --- | --- |
| `file at 3c92922b0` | the file of tests, by its path then |
| `tests` | how many test functions it had |
| `state` | one of the three below |
| `now in` | the files that hold its tests now, some with the one test in them that does (`file::test`) |
| `gone` | how many of its tests have a subject that is no more, so that nothing is left to hold |
| `not ported` | how many have a subject that is still there and that nothing holds: a loss |
| `which` | which tests those are, and what holds some of the others |

| State | Means |
| --- | --- |
| `restored` | each test that is not gone is there under its old name, in a file of `now in` |
| `ported` | what the tests held is held, but some of it by tests of other names, or in Rust |
| `gone` | every test of the file is gone |

`which` holds up to three kinds of part, with `; ` between two:

- `gone, for <why>: <test> <test>`, and `not ported: <test> <test>`. The columns count these names.
  A test with words in brackets behind it is not counted: only the part the brackets name is
  gone, or the rest is held as they say.
- `held: <test> by <what>, <test> by <what> and <what>`, where what holds it is `<file>::<test>`,
  the file by the end of its path, a recorded scene (`<scene>.json`), or a test of one of the files
  of `now in`. A row need not name
  every test that has another name now: `now in` has the files to look in.

`tests/integration/test_core_port_ledger.py` fails when a file or a test that a row names is not
there, or a count is not that of the names. So a test that is renamed or moved takes its row along.
It does not read the old commit: whether a row counts and names what its file had is for whoever
changes the row to see.
