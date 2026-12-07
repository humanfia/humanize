---
title: The checks
description: Run the checks a change must pass before you push, and the extra ones for what you changed.
---

# The checks

Both must pass before you push. They are what CI runs:

```sh
uv run pre-commit run --all-files   # format, lint, types, workflows: seconds
uv run pytest                       # tests/unit and tests/integration: minutes
```

While you write, `uv run pytest tests/unit/<package>` is the fast loop. Then, for what you
changed:

| You changed | Also run |
| --- | --- |
| `coganchor/` | `cargo fmt --check -p coganchor`, `cargo clippy --locked -p coganchor --all-targets -- -D warnings`, `cargo test --locked -p coganchor` |
| `desktop/` | the same three with `-p humanize`; then in `desktop/`: `pnpm install` and `pnpm tauri build --debug --bundles app,dmg` (`--bundles nsis` on Windows) |
| `src/hmz/web/static/` | `node --test 'tests/unit/web/js/*.test.mjs'`, and the files of `tests/system/web/` that cover it |
| `src/hmz/web/vendor/` | in it: `pnpm install && pnpm build`, and commit what it wrote to `src/hmz/web/static/vendor/` |
| `docs/` | in it: `pnpm check:pictures && pnpm check:words && pnpm build && pnpm check:anchors && pnpm check:phone` |
| packaging or `README.md` | `cp prot/daemon/openrpc.json src/hmz/rpc/ && uv build --no-sources && uvx twine check --strict dist/*`, as a release stages the daemon's methods into the wheel |
| a path a system test covers | that one file, such as `uv run pytest tests/system/test_flows_ralph.py` |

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
