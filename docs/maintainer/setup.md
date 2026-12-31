---
title: Set up a checkout
description: Clone Humanize, build its daemon and coganchor, and open the desktop app from a checkout.
---

# Set up a checkout

You need `git`, [`uv`](https://docs.astral.sh/uv/) and [Rust](https://rustup.rs/).

```sh
git clone https://github.com/humanfia/humanize.git
cd humanize
uv sync --all-extras
cargo build -p coganchor -p hmz-daemon -p hmz-connector
uv run pre-commit install
```

- `uv sync --all-extras` makes `.venv` as `uv.lock` pins it, Python included. The tests import
  the extras; a plain `uv sync` removes them.
- `cargo build` builds the three programs into the workspace's `target/debug`, where the tests
  and a checkout's `hmz` find them: `hmz-daemon`, the daemon; `coganchor`, which every agent's
  turn runs through; and `hmz-connector`, which carries clients from outside the machine. They
  build OpenSSL from source, so they need a C compiler, `perl` and `make`. Build a program again
  after changing its crate. A new `git worktree` has no build of its own: build one there.
  `pytest` says so over its run where it finds no `coganchor`.
- To run Python flows with what you built, `export HMZ_PYTHON="$PWD/.venv/bin/python"`. Without
  it, the daemon makes an environment for each flow with the `hmz-flowrt` of its own version, and
  no package index has that of a checkout, `0.0.0`. The tests set it themselves. A daemon built
  here runs the drivers in `packages/hmz-drivers/` as they stand, and fetches none; it hosts them
  on that Python too, which has all they need.
- `packages/hmz-drivers/_kit/requirements.lock` is what the Python of the drivers is made from, out
  of `uv.lock`. Write it again whenever `uv.lock` changes, by the command at its head.
- `pre-commit install` runs the hooks on each commit.

Run tools through `uv run`, not `uvx`, so that you get the versions `uv.lock` pins. Check the
setup with `uv run pytest packages/hmz-flowrt/tests/unit`.
