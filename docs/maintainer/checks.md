---
title: The checks
description: Run the checks a change must pass before you push, and the extra ones for what you changed.
---

# The checks

Both must pass before you push. They are what CI runs:

```sh
uv run pre-commit run --all-files   # format, lint, types, workflows: seconds
uv run pytest                       # packages/*/tests and tests/integration: minutes
```

While you write, `uv run pytest packages/<pkg>/tests/unit` is the fast loop. Then, for what you
changed:

| You changed | Also run |
| --- | --- |
| `packages/coganchor/` | `cargo fmt --check -p coganchor`, `cargo clippy --locked -p coganchor --all-targets -- -D warnings`, `cargo test --locked -p coganchor` |
| `packages/hmz-daemon/` | the same three with `-p hmz-daemon` |
| `packages/hmz-connector/` | the same three with `-p hmz-connector` |
| `packages/hmz-desktop/` | the first two with `-p hmz-desktop`, which has no unit tests; then in `packages/hmz-desktop/`: `pnpm install` and `pnpm tauri build --debug --bundles app` and, for its disk image, `uv run --locked scripts/build-dmg.py --app <Humanize Desktop.app> --output <file>.dmg` (`--bundles nsis` alone on Windows) |
| `packages/hmz-sdk-javascript/` | `node --test 'packages/hmz-sdk-javascript/tests/*.test.mjs'`; after a change of `src/`, `node vendor/sdk.mjs` in `packages/hmz-web/`, and commit what it wrote to `packages/hmz-web/src/hmz/web/static/hmz-sdk/` |
| `packages/hmz-web/` | `node --test 'packages/hmz-web/tests/*.test.mjs'`, and the files of `tests/e2e/web/` that cover it |
| `packages/hmz-web/vendor/` or `packages/hmz-web/package.json` | in `packages/hmz-web/`: `pnpm install && pnpm build`, and commit what it wrote to `packages/hmz-web/src/hmz/web/static/vendor/` |
| `docs/` | in it: `pnpm check:pictures && pnpm check:words && pnpm build && pnpm check:anchors && pnpm check:phone` |
| `Cargo.lock`, `uv.lock`, `build-dmg.py.lock` or `deny.toml` | `.github/scripts/dependencies.sh`, which fetches [cargo-deny](ci.md#dependencies) on Linux and wants it installed elsewhere |
| packaging or `README.md` | `uv build --package <name> --no-sources` for the package, then `uvx twine check --strict dist/*`; for `hmz-daemon`, [its archive](releasing.md#programs) |
| a path an end-to-end test covers | that one file, such as `uv run pytest tests/e2e/test_flows_ralph.py` |

`cargo test` reaches no Humanize that runs on your machine: the tests of each crate start what they
drive in [directories of their own](tests.md).

Much of `coganchor` (the supervisor, Landlock, seccomp) runs only on Linux. CI runs its tests on clean
machines: `packages/coganchor/ci/in-container.sh` runs a command in a new Docker container, which is
gone when the command has ended. On a Linux machine with Docker, run them as CI does, each Rust test
executable in a container of its own, and a run of pytest in one. A container has the kernel of your
machine, and some tests want of it what the first line says, which is there on Ubuntu alone:

```sh
sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0  # until you restart it
uv sync --all-extras --managed-python
cargo build --locked -p coganchor -p hmz-connector -p hmz-daemon
clean=packages/coganchor/ci/in-container.sh
cargo test --locked -p coganchor --config "target.'cfg(unix)'.runner = '$clean'"
"$clean" uv run pytest packages/hmz-drivers/tests/unit/coganchor packages/hmz-drivers/tests/integration/coganchor
```

What is built outside has to start inside, so your glibc may be no newer than that of the image, which
is Ubuntu's of `packages/coganchor/ci/Dockerfile`; building the image says so. A container is
refused where a test would be skipped in it, with what is missing.

On a Mac this does not work: what cargo builds there does not run in a Linux container. A Mac runs the
tests that it can by `cargo test` alone, and those of Linux are run by CI, or in a Linux virtual machine
with Docker, by the commands above.

To open the desktop app from a checkout, with this checkout's `hmz` named as the key `hmz` of the
app's `config.json` (on macOS; it names the `hmz` of an installed app too, until you delete it):

```sh
cd packages/hmz-desktop && pnpm install
mkdir -p ~/Library/"Application Support"/ai.humanfia.hmz
printf '{"hmz": "%s"}\n' "$PWD/../../.venv/bin/hmz" > ~/Library/"Application Support"/ai.humanfia.hmz/config.json
pnpm dev
```
