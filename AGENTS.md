# AGENTS.md

For implementation:

- MUST pass all tests and linters before merging a PR or claiming the task is done.
- MUST ensure CI is green before merging a PR or claiming the task is done.
- PREFER use popular and well-maintained libraries rather than custom implementations.

For tests:

- MUST put a Python test in one of four places, by boundary:
  - `packages/<pkg>/tests/unit/`: unit tests for that package alone; MUST test only public names (no `_private` names or modules), MUST stay within `<pkg>` and its declared `pyproject.toml` dependencies, MUST mock other `hmz` packages, MUST NOT start a subprocess or open a socket.
  - `packages/<pkg>/tests/integration/`: single-package integration tests that stay within `<pkg>` and its declared `pyproject.toml` dependencies (may start subprocesses/sockets/fakes).
  - `tests/integration/test_<topic>_*.py`: cross-package integration tests (wiring packages outside each other's declared dependencies) and workspace-level governance/contract tests; CI runs each topic alone (`core`, `agents`, `tui`, `daemon`, `anchor`, `web`, `reach`).
  - `tests/e2e/`: OPTIONAL end-to-end tests — real agents on real tasks (5–30 minutes and real tokens per test), Playwright browser tests in `tests/e2e/web/`, and docs picture scenes in `tests/e2e/docs/`; never in CI. Unit and integration tests MUST NOT drive a browser. Do NOT run it on every change; run only the file that covers an end-to-end path you changed, e.g. `uv run pytest tests/e2e/test_flows_ralph.py`.
- Shared Python test infrastructure (`homes.py`, `standing.py`, `held.py`, `fakes.py`, `unit.py`, `integration.py`, `flows/`, doubles) lives in `tests/support/`, loaded via root `conftest.py`.
- The Rust crate's own tests live in `packages/hmz-coganchor/`, in-file `#[cfg(test)]` modules and `packages/hmz-coganchor/tests/*.rs`, and run with `cargo test -p coganchor`.
- JavaScript tests live in `packages/hmz-web-ui/tests/` (`node --test 'packages/hmz-web-ui/tests/*.test.mjs'`) and `packages/hmz-sdk-javascript/tests/` (`node --test 'packages/hmz-sdk-javascript/tests/*.test.mjs'`).
- `uv run pytest` runs all package-local unit/integration suites and root cross-package integration suites (everything CI runs), leaving `tests/e2e/` out.

For `protocol/`:

ALL design, implementation, and verification tasks MUST load and strictly enforce the `protocol-coding` skill against `protocol/` (Inbound interface specs, `protocol/behavior.md`, and `protocol/effects.yaml`); validate `protocol/` before coding, write black-box failing tests from `protocol/` first, and treat any undeclared interface behavior, unwhitelisted effect, or unapproved `protocol/` edit as a hard failure.

- `protocol/` holds one directory per independently working unit (`daemon`, `coganchor`, `cli`, `web`, `connector-stdio`, `connector-tcp`, `connector-p2p`, `tui`, `desktop`, `flow`, `sdk`, `sdk-js`, `envdriver`, `harnessdriver`); each is that unit's `protocol/` in the sense of the skill, with its own Inbound specs, `behavior.md`, and `effects.yaml`.
- A path in `effects.yaml` MAY name an environment variable, as `${XDG_STATE_HOME}/hmz/**`.
- Everything a user only looks at (screens, layout, keys, menus, texts) is inside the black box: `protocol/` states none of it.

For version control:

- MUST adhere to [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/).
- MUST delete local branches or worktrees and remote branches once merged.

For releases ([Releasing](docs/maintainer/releasing.md) has the steps):

- Versions follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html): a major version for an incompatible change, a minor version for new behaviour that stays compatible (while the major version is 0, a minor version may also break compatibility), and a patch for fixes alone.
- Only beta (`X.Y.0-beta.N`) and stable (`X.Y.Z`) versions are released; its tag is the version with a `v`, and PyPI has it in PEP 440 (`0.5.0-beta.1` is `0.5.0b1`, `0.5.0` is `0.5.0`).
- A release is a run of `publish.yml` that a maintainer dispatches with the version on `release/X.Y` (including the first beta, after cutting `release/X.Y` from `main`); its tag `vX.Y.Z` is created by `publish.yml` once PyPI has the package, never pushed by hand.
- `.github/scripts/release-line.sh` owns these rules: `publish.yml` refuses through it an invalid version, a version dispatched off `release/X.Y`, or one already tagged or on PyPI.

For docs:

- MUST update docs once any impl changes to avoid misalignment between code and docs.
- MUST adhere to the minimal spec of [Standard Readme](https://raw.githubusercontent.com/RichardLitt/standard-readme/refs/heads/main/spec.md) for `README.md`.
