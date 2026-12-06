---
title: Set up a checkout
description: Clone Humanize, build coganchor, and open the desktop app from a checkout.
---

# Set up a checkout

You need `git`, [`uv`](https://docs.astral.sh/uv/) and [Rust](https://rustup.rs/).

```sh
git clone https://github.com/humanfia/humanize.git
cd humanize
uv sync --all-extras
cargo build --manifest-path crates/coganchor/Cargo.toml
uv run pre-commit install
```

- `uv sync --all-extras` makes `.venv` as `uv.lock` pins it, Python included. The tests import
  the extras; a plain `uv sync` removes them.
- `cargo build` builds `coganchor`, which every agent's turn runs through: the daemon side
  reaches it only through `coganchor controller`, on a Unix-domain socket. It builds OpenSSL
  from source, so it needs a C compiler, `perl` and `make`, and compiles its gRPC definitions
  with no `protoc`. The tests find it
  in `crates/coganchor/target/{release,debug}` and fail without it; outside the tests, the
  setting `coganchor` of `settings.toml` names a build elsewhere. Build it again after changing
  the crate. A new `git worktree` has no build of its own: build one there. `pytest` says so over
  its run where it finds none.
- `pre-commit install` runs the hooks on each commit.

Run tools through `uv run`, not `uvx`, so that you get the versions `uv.lock` pins. Check the
setup with `uv run pytest tests/unit/flows`.
