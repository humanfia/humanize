# Development

How to work on Humanize itself: set up a checkout, the checks a change must pass, where its
tests go, what CI runs, and how to work on the docs. How a change is raised, reviewed and
merged is the organization's
[contributing guide](https://github.com/humanfia/.github/blob/main/CONTRIBUTING.md);
[ARCHITECTURE.md](ARCHITECTURE.md) says which layer a change belongs in, and
[RELEASING.md](RELEASING.md) how a maintainer cuts a release. [AGENTS.md](AGENTS.md) is the
rules coding agents work under here, and they are the same for people.

**`prot/` is the contract.** Each unit's interfaces are stated there in the standard spec of
their kind, and its effects on the outside in `effects.yaml`, as the `prot-coding` skill in
`.claude/skills/prot-coding/` says. Change the code to match it. A pull request that changes a
file of `prot/` links the issue where a maintainer asked for that change.

## Set up a checkout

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

## The checks

Both must pass before you push. They are what CI runs:

```sh
uv run pre-commit run --all-files   # format, lint, types, workflows: seconds
uv run pytest                       # tests/unit and tests/integration: minutes
```

While you write, `uv run pytest tests/unit/<package>` is the fast loop. Then, for what you
changed:

| You changed | Also run |
| --- | --- |
| `crates/coganchor/` | in it: `cargo fmt --check`, `cargo clippy --locked --all-targets -- -D warnings`, `cargo test --locked` |
| `desktop/` | in `desktop/src-tauri`: the same three; then in `desktop/`: `pnpm install` and `pnpm tauri build --debug --bundles app,dmg` (`--bundles nsis` on Windows) |
| `src/hmz/web/static/` | `node --test 'tests/unit/web/js/*.test.mjs'`, and the files of `tests/system/web/` that cover it |
| `src/hmz/web/vendor/` | in it: `pnpm install && pnpm build`, and commit what it wrote to `src/hmz/web/static/vendor/` |
| `docs/` | in it: `pnpm check:pictures && pnpm check:words && pnpm build && pnpm check:anchors && pnpm check:phone` |
| packaging or `README.md` | `uv build --no-sources && uvx twine check --strict dist/*` |
| a path a system test covers | that one file, such as `uv run pytest tests/system/test_flows_ralph.py` |

Much of `coganchor` (the supervisor, Landlock, seccomp) runs only on Linux. From a Mac, or any
machine with Docker, `crates/coganchor/dev/linux-test.sh [pytest arguments]` runs the crate's
checks in a Linux container, then pytest against the binary it built.

To open the desktop app from a checkout, with this checkout's `hmz` named as the key `hmz` of the
app's `config.json` (on macOS; it names the `hmz` of an installed app too, until you delete it):

```sh
cd desktop && pnpm install
mkdir -p ~/Library/"Application Support"/ai.humanfia.hmz
printf '{"hmz": "%s"}\n' "$PWD/../.venv/bin/hmz" > ~/Library/"Application Support"/ai.humanfia.hmz/config.json
pnpm dev
```

## What the code is held to

- `pyright` in strict mode over `src` and `tests`. `# type: ignore` is switched off: a
  suppression names a pyright rule.
- `ruff` with every rule on, less the ones `pyproject.toml` gives a written reason for.
- Google-style docstrings, and type annotations everywhere.
- Popular, well-maintained libraries before a custom implementation.
- Each layer imports only what [ARCHITECTURE.md](ARCHITECTURE.md) gives it.
- A change to how flows run keeps the flows
  [humanfia/flowverse](https://github.com/humanfia/flowverse) lists working.
- A change to behaviour updates the docs in the same pull request.

## Where a test goes

A Python test goes in exactly one of three directories. The directory decides when it runs;
there is no marker to write.

| Directory | Holds | Rules |
| --- | --- | --- |
| `tests/unit/<package>/` | one top-level package of `src/hmz` alone, in the directory named for it | only the package's public names, never a `_private` name or module; every other `hmz` package mocked; no subprocess, no socket. Its tests finish in 3 minutes |
| `tests/integration/test_<topic>_*.py` | packages wired together against fakes this repository writes | flat; the topic is one of `core`, `agents`, `tui`, `daemon`, `anchor`, `web`, `reach`, and CI runs each alone. A topic finishes in 10 minutes. No browser |
| `tests/system/` | real agents on real tasks; in `tests/system/web/`, the web page driven in real browsers through Playwright; in `tests/system/docs/`, the scenes that make the docs' pictures | never in CI. 5 to 30 minutes and real tokens a test outside `web/` and `docs/`. Run only the file that covers a path you changed |

- `uv run pytest` runs unit and integration and leaves `tests/system` out. Name a file to run
  a system test. It skips, saying why, when this machine lacks what it needs.
- `tests/system/web/` and `tests/system/docs/` need browsers:
  `uv run playwright install chromium webkit`.
- The Rust crate's tests are in `crates/coganchor`, in-file `#[cfg(test)]` modules and
  `crates/coganchor/tests/`, and run with `cargo test`.
- A new directory under `tests/unit/` needs a `unit-<package>` filter in the `changes` job of
  `.github/workflows/ci.yml`. A new topic needs a filter there and its name in the `tests`
  job's list of topics. `tests/integration/test_core_ci_filters.py` fails when a topic's
  filter leaves out a package its tests import.
- Every test runs with its own `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_STATE_HOME`,
  `XDG_CACHE_HOME`, `HOME` and `TMPDIR`. A test that writes into your real Humanize directories
  or `~/.hmz` fails the run. A scratch script outside `tests/` sets them itself.
- **Never copy a sign-in into a test's home.** Codex's and Claude Code's logins renew
  themselves, and a renewal cancels every other copy of the token: a copy of
  `~/.codex/auth.json` or `~/.claude/.credentials.json` in a container or temporary home signs
  your machine out. Run the CLI as local, or mount its own home where it is. The run fails if
  a temporary directory holds such a token.

## Pull requests

A pull request's title is a [Conventional Commit](https://www.conventionalcommits.org/en/v1.0.0/)
whose scope is the package it changes, such as `agents`, `tui` or `flows`, or `desktop` for the
app. The `title` check fails until it is one; edit the title and it checks again. Commits follow
the same form, and a change and its tests go in one commit.

A pull request is squashed into one commit titled with it, and a release's changelog is
written from those titles, so the title is what somebody upgrading reads about your change, and
its `feat` or `!` is what puts it under Features or Breaking changes. A maintainer adds an
approved pull request to the merge queue, which merges it once CI passes again on it as `main`
will be.

## CI

`.github/workflows/ci.yml` runs on every push to a pull request and again in the merge queue.
Two checks gate a merge: **`ci-ok`**, green when every job of the run passed or was skipped,
and **`title`**.

| Job | Runs | When the change touched |
| --- | --- | --- |
| `static` | every pre-commit hook, then the wheel and sdist built and checked with `twine` | always |
| `tests (<os>)` | on Linux and macOS: `tests/unit/<package>` a package at a time, then `coganchor` built and `tests/integration/test_<topic>_*.py` a topic at a time | that package, or what that topic's tests import |
| `js` | on Linux: the page's modules, by `node --test` | `src/hmz/web/static/`, or the page's tests |
| `vendor` | `src/hmz/web/static/vendor/` is what `src/hmz/web/vendor/` builds, byte for byte | either |
| `coganchor (<os>)` | `cargo fmt`, `clippy`, `test` on Linux and macOS, and a static musl build on Linux | `crates/coganchor/` |
| `landlock (<kernel>)` | the real Landlock ABI and its path, TCP, signal and abstract Unix socket behaviour in QEMU, on Linux 5.15, 6.8, 6.10 and 6.12 | `crates/coganchor/` |
| `desktop`, `desktop-windows` | `cargo fmt`, `clippy`, `test` and an unoptimised build of the app | `desktop/` or `src/hmz/web/static/` |

The `changes` job decides what runs, from the filters written in `ci.yml`: a job runs only
where the change could alter its result. `pyproject.toml`, `uv.lock`, a file directly in
`src/hmz/` or the shared `conftest.py` files run every package and topic. A change to `ci.yml`
runs a job only where it changed that job's own definition (its `if` aside), and every job
where it changed the `env` or `permissions` all of them share; its filters and triggers run
nothing.

- CI runs each package and topic alone, so a test that leans on another's passes in a plain
  `uv run pytest` and fails there. Run the one command: `uv run pytest tests/unit/<package>`
  or `uv run pytest tests/integration/test_<topic>_*.py`.
- `static` prints the diff each hook wants: run `uv run pre-commit run --all-files`, commit
  what it changed, and push.
- `gh pr checks --watch` follows a run, and `gh run view --log-failed` prints what failed. In
  a `tests` log each package and topic is a group of its own, `unit tui` or `integration core`.
- `build-docs.yml` builds the site on a change to `docs/`, runs its `check:` scripts, and
  deploys it from `main`. `cache.yml` saves the caches `ci.yml` restores. Neither reports to
  `ci-ok`.

## Working on the docs

The site is [VitePress](https://vitepress.dev/), in `docs/`. It needs Node and pnpm.

```sh
cd docs
pnpm install
pnpm dev             # the site, reloading as you write
pnpm build           # fails on a dead internal link
pnpm check:anchors   # after a build: fails on a dead #fragment
pnpm check:pictures  # every picture is an SVG, light and dark; no video, no cast
pnpm check:words     # the home page's banner is the repository's description; its words keep to their rules
pnpm check:phone     # after a build: fails on a page that scrolls sideways on a phone
```

`check:phone` drives Chromium: `pnpm exec playwright install chromium` once.

### Pages

Each section answers one kind of question. A page that answers two is two pages.

| Directory | Section | A page there |
| --- | --- | --- |
| `docs/tutorials/` | Tutorials | one lesson taken in order, every command written out |
| `docs/user/` | User Guide | one task for the person running Humanize. No Python |
| `docs/builder/` | Builder Guide | one task for whoever writes a flow or drives Humanize from code |
| `docs/reference/` | Reference | exact, complete and scannable: every flag, key, argument and return |

- **A new page is one line** in `docs/.vitepress/sidebar.ts`, under its section.
- **A moved or removed page leaves a redirect**: an entry from its old path to its new one in
  `MOVED_NOW` in `docs/.vitepress/config.mts`. The build writes a redirect file for each.
- **Match the code.** Check every command, flag, key, path, name and error string against
  `src/hmz`.
- **Stay at the reader's altitude.** Outside Reference, show no internal module paths and
  describe no mechanism the reader does not need in order to decide something. Write no
  history: say what is.
- **Every example runs.** Run each one as the page says before you push, and paste what it
  really printed.
- Wrap prose at 95 columns. The first `#` heading is the page's title.

### Pictures

- **No video and no recorded cast.** Every picture is an SVG file, still or animated, shown
  with `![what it shows](/path.svg)`.
- **Every picture is two files**, side by side: `<name>.svg` for the light page and
  `<name>.dark.svg` for the dark one, the same size and the same frames. A page names the
  light file; the site shows the one that fits the theme the reader chose.
- **A picture of an interface is never drawn by hand.** It is captured from the real
  interface by a scene under `tests/system/docs/`, which writes both files to
  `docs/public/shots/` from one run: the page as it draws light and as it draws dark, a
  terminal in a light profile and in a dark one. Commit both with the scene that made them.
- **A concept diagram is a hand-written SVG** in `docs/public/diagrams/`, drawn light with
  the diagrams' palette. Its dark twin is written from it, colour by colour: run
  `pnpm diagrams` in `docs/` after you edit one, and commit both. A colour outside the
  palette (`docs/.vitepress/diagrams.mjs`) is an error.
- **Nothing private.** A picture shows no real account, machine, path or name: only what the
  scene's made-up world holds.

A scene is a test in `tests/system/docs/test_docs_<page>.py`, one file per docs page. It asks
for the `world` fixture, which stages a made-up person (`alex`), machine (`studio`) and project
(`shop`) with stand-in agents and flows; drives the interface as a person would; and takes its
pictures with `tests/system/docs/shots.py`:

| Call | Takes |
| --- | --- |
| `shots.web(page, name, clip=, window=)` | the web page or one part of it; `window="desktop"` draws the desktop app's window around it, `"browser"` a browser's |
| `shots.tui(app, name)` | the terminal interface's screen |
| `shots.cli(argv, name)` | a command run in a real terminal, and what it printed |
| `shots.splash(state, detail, name)` | Humanize Desktop's launch window in one of its states |
| `shots.Reel(name)`, then `.web`, `.type`, `.tui`, `.cli`, `.splash` a frame at a time, then `.save()` | an animated SVG: frames looped by CSS inside the file, still under reduced motion |

```sh
uv run playwright install chromium
uv run pytest tests/system/docs/test_docs_<page>.py
```

Name a picture `<page>-<what>`, lower case with dashes, such as `chat-new`. A still is held to
200 kB and a reel to 500 kB, the most the commit hook lets a file be, each of its two files by
itself: crop it, or take fewer frames. The docstrings of `shots.py` and of `conftest.py` beside it have the whole API and
what `world` can stage.

## Releasing

Releases are cut by maintainers from `release/X.Y` branches, never from `main`:
[RELEASING.md](RELEASING.md).
