# AGENTS.md

For implementation:

- MUST pass all tests and linters before merging a PR or claiming the task is done.
- MUST ensure CI is green before merging a PR or claiming the task is done.
- PREFER use popular and well-maintained libraries rather than custom implementations.

For tests:

- MUST put a Python test in exactly one of `hmz/tests/unit/`, `hmz/tests/integration/`, `e2e/`.
- The Rust crate's own tests live in `coganchor/`, in-file `#[cfg(test)]` modules and `coganchor/tests/`, and run with `cargo test -p coganchor`; the three directories above are for Python tests.
- The web page's JavaScript tests live in `web/tests/` and run with `node --test 'web/tests/*.test.mjs'`.
- `hmz/tests/unit/<package>/`, one directory per `hmz/src/hmz` top-level package (`hmz/tests/unit/hmz/` for the modules at the top of `hmz/src/hmz/`): MUST test only that package's public names (no `_private` names or modules), MUST mock other `hmz` packages, MUST NOT start a subprocess or open a socket.
- `hmz/tests/integration/test_<topic>_*.py`, flat: packages wired together against fakes this repo writes; CI runs each topic alone (`core`, `agents`, `tui`, `daemon`, `anchor`, `web`, `reach`).
- `uv run pytest` runs unit and integration, which is what CI runs.
- `e2e/` is OPTIONAL: real agents on real tasks, 5–30 minutes and real tokens per test, and in `e2e/web/` the web page driven in real browsers (Playwright), never in CI. Unit and integration tests MUST NOT drive a browser. Do NOT run it on every change; run only the file that covers an end-to-end path you changed, e.g. `uv run pytest e2e/test_flows_ralph.py`.

For `prot/`:

ALL design, implementation, and verification tasks MUST load and strictly enforce the `prot-coding` skill against `prot/`; any undeclared interface behavior or unwhitelisted effect is a hard failure.

- `prot/` holds one directory per independently working unit (`daemon`, `connector`, `coganchor`, `cli`, `tui`, `web`, `desktop`, `flow`, `sdk`, `envdriver`, `harnessdriver`); each is that unit's `prot/` in the sense of the skill, with its own `effects.yaml`.
- A path in `effects.yaml` MAY name an environment variable, as `${XDG_STATE_HOME}/hmz/**`.
- Everything a user only looks at (screens, layout, keys, menus, texts) is inside the black box: `prot/` states none of it.

For version control:

- MUST adhere to [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/).
- MUST delete local branches or worktrees and remote branches once merged.

For docs:

- MUST update docs once any impl changes to avoid misalignment between code and docs.
- MUST adhere to the minimal spec of [Standard Readme](https://raw.githubusercontent.com/RichardLitt/standard-readme/refs/heads/main/spec.md) for `README.md`.
