# AGENTS.md

For implementation:

- MUST pass all tests and linters before merging a PR or claiming the task is done.
- MUST ensure CI is green before merging a PR or claiming the task is done.
- PREFER use popular and well-maintained libraries rather than custom implementations.

For tests:

- MUST put a Python test in exactly one of `tests/unit/`, `tests/integration/`, `tests/system/`.
- The Rust crate's own tests live in `crates/coganchor`, in-file `#[cfg(test)]` modules and `crates/coganchor/tests/`, and run with `cargo test`; the three directories above are for Python tests.
- `tests/unit/<package>/`, one directory per `src/hmz` top-level package: MUST test only that package's public names (no `_private` names or modules), MUST mock other `hmz` packages, MUST NOT start a subprocess or open a socket.
- `tests/integration/test_<topic>_*.py`, flat: packages wired together against fakes this repo writes; CI runs each topic alone (`core`, `agents`, `tui`, `daemon`, `anchor`, `web`, `reach`, `relay`).
- `uv run pytest` runs unit and integration, which is what CI runs.
- `tests/system/` is OPTIONAL: real agents on real tasks, 5–30 minutes and real tokens per test, and in `tests/system/web/` the web page driven in real browsers (Playwright), never in CI. Unit and integration tests MUST NOT drive a browser. Do NOT run it on every change; run only the file that covers an end-to-end path you changed, e.g. `uv run pytest tests/system/test_flows_ralph.py`.

For `protocol/`:

- MUST strictly adhere to the protocol at `protocol/`.
- MUST NOT modify any protocol document UNLESS explicitly instructed to do so.
- MUST keep code minimal: any further simplification would leave some protocol requirement unmet.
- MUST keep `uv run vale` at 0 errors on every protocol document.
- `protocol/` defines only external interfaces (CLI, TUI, web page, desktop app, `hmz.flows`, `hmz.sdk`) and runtime behaviour (environment variables, files, network, child processes); interaction between hmz's own components MUST NOT be in it.

For version control:

- MUST adhere to [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/).
- MUST delete local branches or worktrees and remote branches once merged.

For docs:

- MUST update docs once any impl changes to avoid misalignment between code and docs.
- MUST adhere to the minimal spec of [Standard Readme](https://raw.githubusercontent.com/RichardLitt/standard-readme/refs/heads/main/spec.md) for `README.md`.
