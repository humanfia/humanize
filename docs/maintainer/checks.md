---
title: The checks
description: Run the checks a change must pass before you push, and the extra ones for what you changed.
---

# The checks

Both must pass before you push. They are what CI runs:

```sh
uv run pre-commit run --all-files   # format, lint, types, workflows: seconds
uv run pytest                       # hmz/tests/unit and hmz/tests/integration: minutes
```

While you write, `uv run pytest hmz/tests/unit/<package>` is the fast loop. Then, for what you
changed:

| You changed | Also run |
| --- | --- |
| `coganchor/` | `cargo fmt --check -p coganchor`, `cargo clippy --locked -p coganchor --all-targets -- -D warnings`, `cargo test --locked -p coganchor` |
| `desktop/` | the same three with `-p humanize`; then in `desktop/`: `pnpm install` and `pnpm tauri build --debug --bundles app,dmg` (`--bundles nsis` on Windows) |
| `web/static/` | `node --test 'web/tests/*.test.mjs'`, and the files of `e2e/web/` that cover it |
| `web/vendor/` or `web/package.json` | in `web/`: `pnpm install && pnpm build`, and commit what it wrote to `web/static/vendor/` |
| `docs/` | in it: `pnpm check:pictures && pnpm check:words && pnpm build && pnpm check:anchors && pnpm check:phone` |
| packaging or `README.md` | `cp prot/daemon/openrpc.json hmz/src/hmz/rpc/ && uv build --package hmz --no-sources && uvx twine check --strict dist/*`, as a release stages the daemon's methods into the wheel |
| a path an end-to-end test covers | that one file, such as `uv run pytest e2e/test_flows_ralph.py` |

Much of `coganchor` (the supervisor, Landlock, seccomp) runs only on Linux. From a Mac, or any
machine with Docker, `coganchor/dev/linux-test.sh [pytest arguments]` runs the crate's
checks in a Linux container, then pytest against the binary it built.

To open the desktop app from a checkout, with this checkout's `hmz` named as the key `hmz` of the
app's `config.json` (on macOS; it names the `hmz` of an installed app too, until you delete it):

```sh
cd desktop && pnpm install
mkdir -p ~/Library/"Application Support"/ai.humanfia.hmz
printf '{"hmz": "%s"}\n' "$PWD/../.venv/bin/hmz" > ~/Library/"Application Support"/ai.humanfia.hmz/config.json
pnpm dev
```
