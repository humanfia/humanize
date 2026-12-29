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
| `packages/hmz-coganchor/` | `cargo fmt --check -p coganchor`, `cargo clippy --locked -p coganchor --all-targets -- -D warnings`, `cargo test --locked -p coganchor` |
| `packages/hmz-desktop/` | the same three with `-p humanize`; then in `packages/hmz-desktop/`: `pnpm install` and `pnpm tauri build --debug --bundles app` and, for its disk image, `uv run --locked scripts/build-dmg.py --app <Humanize Desktop.app> --output <file>.dmg` (`--bundles nsis` alone on Windows) |
| `packages/hmz-sdk-javascript/` | `node --test 'packages/hmz-sdk-javascript/tests/*.test.mjs'` |
| `packages/hmz-web-ui/` | `node --test 'packages/hmz-web-ui/tests/*.test.mjs'`, and the files of `tests/e2e/web/` that cover it |
| `packages/hmz-web-ui/vendor/` or `packages/hmz-web-ui/package.json` | in `packages/hmz-web-ui/`: `pnpm install && pnpm build`, and commit what it wrote to `packages/hmz-web-ui/static/vendor/` |
| `docs/` | in it: `pnpm check:pictures && pnpm check:words && pnpm build && pnpm check:anchors && pnpm check:phone` |
| packaging or `README.md` | `cp protocol/daemon/openrpc.json packages/hmz-core/src/hmz/rpc/ && uv build --all-packages --no-sources && uvx twine check --strict dist/*`, as a release stages the daemon's methods into `hmz-core` |
| a path an end-to-end test covers | that one file, such as `uv run pytest tests/e2e/test_flows_ralph.py` |

Much of `coganchor` (the supervisor, Landlock, seccomp) runs only on Linux. From a Mac, or any
machine with Docker, `packages/hmz-coganchor/dev/linux-test.sh [pytest arguments]` runs the crate's
checks in a Linux container, then pytest against the binary it built.

To open the desktop app from a checkout, with this checkout's `hmz` named as the key `hmz` of the
app's `config.json` (on macOS; it names the `hmz` of an installed app too, until you delete it):

```sh
cd packages/hmz-desktop && pnpm install
mkdir -p ~/Library/"Application Support"/ai.humanfia.hmz
printf '{"hmz": "%s"}\n' "$PWD/../../.venv/bin/hmz" > ~/Library/"Application Support"/ai.humanfia.hmz/config.json
pnpm dev
```
