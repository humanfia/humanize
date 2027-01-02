---
title: Architecture
description: Find the part of the repository, the package under packages/, and the layer of hmz a change belongs in.
---

# Architecture

Where a change goes: the parts of the repository, the 12 packages flat under `packages/`, the
layers of the Python ones and what each may import, and the files to visit for the two changes that cross
many layers, a backend and a command. [Set up a checkout](setup.md) and [the checks](checks.md)
have the rest.

## The parts

| Path | Holds |
| --- | --- |
| `protocol/` | The contract: every interface Humanize offers, each in the standard spec of its kind, and every effect each unit has on the outside, in `effects.yaml`; nothing about how it is built. Code follows it; a file of `protocol/` changes only when a maintainer asked for it |
| `packages/` | All 10 packages, flat under `packages/`. Python, sharing the PEP 420 namespace `hmz`: `hmz`, `hmz-web`, `hmz-sdk-python` (PyPI `hmz-sdk`), `hmz-flowrt` and `hmz-drivers`. Rust: `coganchor`, `hmz-daemon` and `hmz-connector`. And `hmz-sdk-javascript` (`@humanfia/hmz-sdk`) and `hmz-desktop` |
| `packages/hmz-daemon/` | The daemon and its runner, as the one program `hmz-daemon` (`run`, `daemon`, `runner`). It serves every method of `protocol/daemon/openrpc.json`, which it embeds as it is built, on Unix sockets alone, and runs each flow and driver in a process of its own. The lines it speaks with its clients, its runners, flows and drivers are in `src/wire/`: JSON-RPC over NDJSON, and the messages of `protocol/{flow,envdriver,harnessdriver}`. A release has it on GitHub alone |
| `packages/hmz-flowrt/` | What a Python flow imports, `hmz.flows`, and the worker that runs one, `python -m hmz.flows.worker` |
| `packages/hmz-drivers/` | What a Python driver imports, `hmz.envdrivers` and `hmz.harnessdrivers`; every driver Humanize ships; the process that runs one, apart from the daemon, `python -EPm hmz.drivers`. What a driver imports and what runs one are in `_kit/`, with the lock file of the Python they run on |
| `packages/hmz-connector/` | The program `hmz-connector` (`stdio`, `tcp`, `p2p`), which carries clients to the daemon from outside its machine |
| `packages/coganchor/` | The program `coganchor` (`controller`, `node`, `attach node`), which `hmz-daemon` reaches over `coganchor.sock` |
| `packages/hmz-web/` | The web interface, the program `hmz-web` (`command.py`): Python HTTP/WS bridge (`site.py`, `bridge.py`), its static frontend in `packages/hmz-web/src/hmz/web/static/` (also embedded by the desktop app), its JS tests in `packages/hmz-web/tests/`, and its third-party bundle build in `packages/hmz-web/vendor/` |
| `packages/hmz-sdk-javascript/` | The standalone JavaScript/TypeScript RPC client, on npm as [`@humanfia/hmz-sdk`](releasing.md#npm) and nowhere else, with unit tests in `packages/hmz-sdk-javascript/tests/`. The web page carries a copy of it |
| `packages/hmz-desktop/` | Humanize Desktop, for macOS and Windows, in Rust with [Tauri](https://tauri.app/): a window on `packages/hmz-web/src/hmz/web/static/` beside the splash of `packages/hmz-desktop/ui/app`, and the pipes (`packages/hmz-desktop/src-tauri/`) that reach daemons by spawning `hmz-connector stdio`. `packages/hmz-sdk-python/src/hmz/sdk/programs.sh`, which finds and puts the programs on a machine reached by a command, is built into it and into `hmz-connector`, byte for byte as the SDK runs it |
| `tests/` | The single root test directory ([where a test goes](tests.md)): `tests/support/` holds shared test infrastructure (`suite.py`, `daemons.py`, `homes.py`, `cogs.py`, `standing.py`, `held.py`, `unit.py`, `integration.py`, `flows/`, doubles); `tests/integration/` holds cross-package integration tests and workspace-level governance tests; `tests/e2e/` holds end-to-end tests (real agents on real tasks, Playwright web tests in `tests/e2e/web/`, docs picture scenes in `tests/e2e/docs/`, example drivers in `tests/e2e/envdrivers/` and `tests/e2e/harnessdrivers/`), some of which run in `full-check.yml` ([which](tests.md)) and none on a pull request. Single-package unit and integration tests live inside each `packages/<pkg>/tests/`, with the doubles that only they use |
| `Cargo.toml` | The Cargo workspace of `packages/coganchor`, `packages/hmz-connector`, `packages/hmz-daemon` and `packages/hmz-desktop/src-tauri`: one `Cargo.lock`, one `target/`, and the profiles each is released with |
| `docs/` | The documentation site. pnpm installs what it, `packages/hmz-web/` and `packages/hmz-desktop/` need, each from a `pnpm-lock.yaml` of its own; the `package.json` of each names the pnpm, the same in all three |
| `packages/*/scripts/` | What is run by hand or by a release for the package it is in, which does not ship it: `cli_reference.py` of `hmz`, the CLI reference's writer; `wire_shapes.py` of `hmz-flowrt`, which writes what stands where in a contract's messages into the Python that speaks it, and the codec of `hmz.flows` into `hmz-drivers`; and those that build the installers of `hmz-desktop` |
| `.github/scripts/` | What CI and a release run, and `protocol_versions.py`, protocol version sync, whose protocols are of no one package |
| `pyproject.toml`, `uv.lock` | The uv workspace of the 5 PyPI packages under `packages/`, which is not a package itself: the development tools, one lock, and how ruff, pyright and pytest read the tree. Its `addopts` load `tests/support/suite.py`, and so `tests/support/{daemons,homes,unit,integration}.py`, for `packages/*/tests/` and `tests/` |

Humanize ships no flow. Every flow lives in a repository of its own, named by its id and listed in
[humanfia/flowverse](https://github.com/humanfia/flowverse); the stand-ins the integration
tests run are in `tests/support/flows/`.

### The protocol

`protocol/` is written by Protocol Coding, as the `protocol-coding` skill in
`.agents/skills/protocol-coding/` (symlinked into `.claude/skills/`) states it. It has one directory a unit, each holding that unit's
inbound interfaces, including what the other units of hmz call, in the standard spec of their
kind, and its outbound effects in `effects.yaml`: the files it reads and writes, the network it
reaches and listens on, the environment variables it reads, and the programs it starts. The
manifests of `cli`, `tui` and `web` say in their header which entries of `sdk` they take. A clause of
`behavior.md` is written only for a promise that the other side of an interface relies on and that
none of those files can say: one sentence and a scenario, with a test that names its id. An id that
was given up is never given again. What
happens inside a unit, and everything a user only looks at (screens, layout, keys, menus,
texts), is not in it.

| Path | States |
| --- | --- |
| `protocol/daemon/` | the Unix-socket-only Rust daemon (`hmz-daemon`): its CLI man page (`hmz-daemon.1.scd`), every method (`openrpc.json`), every notification and the local `ingress.sock` identity-downgrade preamble (`asyncapi.yaml`), `settings.toml` and the other files it keeps (`schemas/*.schema.json`) |
| `protocol/coganchor/` | the `coganchor` program: its command lines (`coganchor.1.scd`), its controller's methods (`openrpc.json`), what its nodes say to each other (`node.proto`) |
| `protocol/cli/` | one man page per command (`hmz.1.scd`, `hmz-<command>.1.scd`) and JSON schemas (`schemas/`) |
| `protocol/web/` | the man page of `hmz-web` (`hmz-web.1.scd`) and every path it serves (`openapi.yaml`) |
| `protocol/connector/` | the unified standalone Rust transport connector (`hmz-connector`: `stdio`, `tcp`, `p2p`), bridging stdio to `daemon.sock` or dialing remote routes, terminating TLS 1.3 PSK over TCP and WebRTC + 5-media signaling against read-only `secrets.json`, and forwarding with the downgrade preamble to `ingress.sock` (`hmz-connector.1.scd`, `asyncapi.yaml`, `behavior.md`, `effects.yaml`) |
| `protocol/tui/`, `protocol/desktop/` | the terminal interface and Humanize Desktop: their launch man pages (`hmz-tui.1.scd`, `hmz-desktop.1.scd`), what the page of the desktop app may call (`sdk/page.d.ts`), behavioral contracts (`behavior.md`), and effects (`effects.yaml`); visual UI stays inside the black box |
| `protocol/flow/` | the language-agnostic `format = "1"` Flow Worker protocol (`openrpc.json`, `asyncapi.yaml`, `schemas/flow.schema.json`, `schemas/ref.schema.json`) plus the optional Python authoring API `hmz.flows` (`sdk/hmz/**/*.pyi`) implemented by `hmz-flowrt` |
| `protocol/sdk/` | the pure thin RPC Python SDK `hmz.sdk`, a client of the daemon that runs flows, every public signature in `sdk/hmz/**/*.pyi` (no `fakes` and no in-process `Private` daemon) |
| `protocol/sdk-js/` | the JavaScript/TypeScript RPC client `@humanfia/hmz-sdk` (`sdk/index.d.ts`, `behavior.md`, `effects.yaml`) |
| `protocol/envdriver/` | the language-agnostic `format = "1"` standalone env-driver protocol (`openrpc.json`, `asyncapi.yaml`, `schemas/env-driver.schema.json`) over stdio NDJSON JSON-RPC 2.0 |
| `protocol/harnessdriver/` | the language-agnostic `format = "1"` standalone bidirectional harness-driver protocol (`openrpc.json`, `asyncapi.yaml`, `schemas/harness-driver.schema.json`) over stdio NDJSON JSON-RPC 2.0 |

Each directory also holds its unit's `behavior.md` and `effects.yaml`.

`protocol/daemon/openrpc.json` is the daemon's methods as the protocol states them, and the only
copy in the repository: `hmz-daemon` embeds it at compile time via `include_str!` so that
`rpc.discover` and strict parameter validation work identically in checkouts and release binaries.
`packages/coganchor/proto/node.proto` is `protocol/coganchor/node.proto`, copied where the crate's
build reads it.

Each protocol's version is said once, by what answers to it: the daemon's in
`packages/hmz-daemon/src/rpc/mod.rs`, the controller's in
`packages/coganchor/src/controller/mod.rs`, the node channel's in
`packages/coganchor/src/node/control.rs`.
`.github/scripts/protocol_versions.py` writes it wherever else it is stated: the protocol
documents, `@humanfia/hmz-sdk`, the Python packages, and the docs. Change the owner's line, run
the script, and `tests/integration/test_core_protocol_versions.py` holds every copy to it.

### coganchor

The daemon side (the daemon, its flow runners, a flow's runtime) reaches nodes
through one program only: `coganchor controller`, which `packages/hmz-daemon/src/coganchor/`
starts on demand and finds again by the record beside its socket. It is held apart from whatever started
it, as each flow runner is, so that it outlives a daemon its flow runners outlive, and it ends
once no client and no node has needed it for ten minutes.

A node is `coganchor node --cap CAPABILITY`, a process that serves one capability of a machine and
nothing else of it:
- `work`, an **anchor**: workspace operations (files, commands, terminals, git, fenced execution).
- `harness`, a **cog**: running coding agent CLI turns (supervised mirrors, fences, credentials,
  callbacks).
- `flow`: running the worker of a flow: of every epic, on this machine or on that of its
  `flow_env`, and, on this machine, one that is asked what its flow declares or is started ahead.
- `relay`: nothing but the edges of other nodes that pass through it.

What a node serves is said once, as it is started, and never on its control channel: a call outside
it is an unknown method there. So the three that a machine shares live and die apart. Killing one
ends nothing another runs, and what one of them may be asked is no more than its own.

| Link | Between | Carried over | Speaks |
| --- | --- | --- | --- |
| client | the daemon side and the controller | a Unix-domain socket on this machine, and nothing else: the controller is never reached from another machine | JSON-RPC 2.0, one message a line (`session.hello`, `targets.check`, `fence.able`, `procs.run`, `callbacks.*`, `turns.*`, `homes.*`, `anchors.*`, `fs.*`, `exec.*`, `tunnel.*`, `sessions.migrate`, `flows.*`); the controller calls `callbacks.call` of a client back |
| control (bounded) | the controller and each node it reaches | the standard input and output of `coganchor attach` spliced to the shared node socket, down the road to its machine: local, `ssh`, `docker exec`, `container exec`, `srun` | Bounded JSON-RPC 2.0 control channel only, one message a line (`node.*`, `link.*`, `scope.*`, `turn.*`, `home.*`, `state.*`, `flow.*`) — strictly small control-plane messages, never bulk file payloads |
| data edge | two nodes (any pair of `work`, `harness`, `flow` nodes) | direct TCP under TLS 1.3 with a pre-shared key, else a WebRTC data channel whose offer and answer the controller relays, else a relay node splicing two carriers, the TLS still end to end | HTTP/2: gRPC (`coganchor.v1`) for metadata, commands and tunnels; S3 for bulk file content and artifact transfer |

A node is shipped to its machine once per build (named by its digest under `~/.cache/hmz`, or a
container's `/tmp/hmz`) and reached by the controller, which tells it, per control channel, the
secret of every edge it is to open, and, per scope on that channel, the exports a turn or session is
served from. The controller schedules them: a cog on each harness machine, an anchor beside each
environment, a node of `flow` on each machine flows run on. All are shared and persistent: one per
capability, machine and user, listening on `harness.sock`, `work.sock` and `flow.sock` in that
machine's machine directory, held apart from whatever started them and ending once no control channel
has been open to them for ten minutes (`coganchor::node::daemon`). The controller keeps one control
channel to each node it reaches, in a pool of its own by capability, machine and user
(`coganchor::controller::nodes`): it runs `coganchor attach node --cap CAPABILITY` down the road
once, when the first turn, session or flow needs
the node, which starts the node where none of the same build runs (one of another build is told
to drain: it serves the channels it has to their end and gives up the socket) and splices its
standard input and output to the socket; every later turn, `anchors.open` and `targets.check` is
lent the same channel, and the channel ends once none has held it for the controller's idle time.
One channel carries all of them at once: every call names the turn, scope, command, tunnel or
edge it is of. On an anchor's channel each turn, `anchors.open` and `targets.check` is a scope of
its own (`scope.open`): its exports, and the commands, tunnels and writes started in it, which
`scope.close` ends without touching the rest of the channel. On a cog's channel a turn ends with
its own `turn.stop`. A channel lost under its turns ends each of them (status 255) and fails each
session's calls on it, and the next turn or session to need the node opens another.

Every turn is a turn of its harness machine's cog, on the channel the controller keeps to it: `turn.start` hands
the cog the turn's options (those of `coganchor(1)`, as JSON) and its program, and the cog runs
it on a thread of its own beside every other turn it runs. A turn with no target is a plain one
on the controller's own machine: the cog forks its program in a process group of its own, puts
the fence up around it (Landlock and the socket filter, or bubblewrap, on Linux; Seatbelt on a
Mac) and, on Linux, answers its credentials with a ptrace supervisor. A turn with a target walls
its agent in the same way, its supervisor answering the paths in its workspace from the target,
and its anchor fences each command run there with `coganchor internal fence`. Each supervised
turn is traced by its own thread, which forks the agent and waits for its own tracees alone
(`__WNOTHREAD`); one `SIGCHLD` handler wakes every supervisor, and the cog, the subreaper of its
turns, collects what they leave behind on its main thread. Mirrored and credential-answering
turns need Linux; on a Mac the cog runs plain and Seatbelt turns. `procs.run` and the
supervision inside a bubblewrap wall still run under a plain cog of their own, `coganchor
internal plain`, a process that stands for its program. A `slurm://` job, whose steps' processes end
with the step, gets an anchor of its own per turn or `anchors.open` instead (`coganchor node --cap work
--control stdio`), and a `tcp://` target
is an anchor already listening there, one channel of the pool per target and secret. A turn's
target edge is shared: one edge between a cog's channel and an anchor's carries every turn
between them (`coganchor::controller::edges::Shared`), brought up by the first, kept while any
holds it and closed once none has for the controller's idle time. Each turn rides it in its own
scope: every request names the turn's scope as its HTTP/2 authority, and the anchor serves it
from that scope's exports alone, so no turn reaches another's workspace. Before dialing a carrier,
the controller subscribes to edge status on both nodes, and the recovery task inherits those
subscriptions, so a close reported after the carrier came up wakes it even when it arrives before
the task first runs. An edge that closes while turns ride it is brought up again by the next way in
that order, never an earlier one; when a minute has passed since the edge came up, cleanup after the
close included, recovery starts again from the first. Every turn on it ends once no way is left.
`sessions.migrate` copies a turn's state over the edge between the two cogs' channels the same way,
in a scope of its own (`state.offer`); where the two are one cog it opens a channel of its own to it
for the copy.

A turn reaches back to the flow that started it through its cog, wherever the cog runs it. A
flow runner opens a callbacks handle per agent (`callbacks.open`) and starts each turn of the
agent that offers tools, command lines or hooks with it (`turns.start` `callbacks`); the cog then
gives the turn a token of its own and puts a directory of the turn's, in `tmp/` of the machine
directory, first on its `PATH`: `coganchor`, a script per command line shelved, the preload a
Node CLI loads, and the socket `s`, on which the cog serves that turn's callbacks and nothing
else; the program gets `HMZ_CALLBACK=<token>:<that socket>`. `coganchor internal tools`, `hook` and `cli`, and the
preload, connect to it and say `callback.hello` with the token and their kind; the cog relays each
line as `turn.callback`, naming the turn, on its cog's control channel, the controller as `callbacks.call` to the
session holding the handle, and the runner answers it with the agent's toolbox, shelf, hooks or
watch. A token dies with its turn, and any other token closes
its connection unanswered. `harness.sock` takes no callbacks, so a turn's fence is widened for them
by the turn's own directory alone, never by `harness.sock`. A turn of the target's own CLI (`--native`) runs
where the cog is not, so the cog runs `coganchor internal relay` on the target beside it: it makes
the turn's directory there with a socket in it, and carries each connection to that socket over
its own streams to the cog, which serves it as one made to a turn's socket here.

A turn's virtual home (`--home`) is built, written back and taken away by its cog, outside the
fence the turn's program is held to, and by what that fence lets the program reach: each path is
judged where its links lead and then acted on in the directory it is in, held open, through no
link (`src/cog/homes/reach.rs`). The home itself is let through that fence and no other. One home
serves several turns where a session opens a directory for it (`homes.open`): one turn at a time,
each held to the same fence, until `homes.close` or the end of the session.

## The layers of `hmz`

The Python distributions share the implicit PEP 420 namespace package `hmz`: there is no
`hmz/__init__.py`. Each package under `packages/hmz*/src/hmz/` is a layer, and some packages
inside them are layers of their own. A module may import its own layer and only the layers this
table gives it, plus the hand-offs `HANDOFFS` lists. `tests/integration/test_core_layering.py`
holds the same table as `ALLOWED` and fails the run on an import outside it: to add a layer,
edit `ALLOWED` and this table together.

| Layer | Holds | May import |
| --- | --- | --- |
| `flows` | the flow API: the types, mixins, hooks and errors a flow imports, and the worker that runs a flow in a process of its own | nothing |
| `drivers` | the process a Python driver runs in: finding a driver by its `hmz.toml`, loading it, and answering `protocol/envdriver` or `protocol/harnessdriver` with it | `envdrivers`, `harnessdrivers._engine`, `harnessdrivers.profile` |
| `drivers._internal` | the process's helpers: places, settings, and its end of the conversation with the daemon; what an account, a model and a budget are; an agent's fence, as the daemon is told it | nothing |
| `drivers.tracing` | the readers of what a CLI logged, which a trace is made of | `drivers._internal` |
| `envdrivers` | the env driver API: the interface a driver implements, sharing a runtime's machines between runs, and the bridge an `exec://` target runs commands through | `drivers._internal` |
| env drivers | hmz's own, each a package under `packages/hmz-drivers/<module>/` found and run as any other is: `apple_container`, `docker`, `local`, `slurm`, `ssh`, `swarm` | `envdrivers` |
| `harnessdrivers.profile` | what is true of one coding agent CLI: `Profile` and the shapes of its fields | `drivers._internal` |
| `harnessdrivers._engine` | what a harness driver drives its CLI with: agents and sessions, what each CLI's owner answers for it, accounts and models as the owner says them; the harness driver interface, and the seam its registry registers with (`harnessdrivers._engine.harnessed`) | `drivers._internal`, `harnessdrivers.profile` |
| `harnessdrivers` | the harness driver API: the interface a driver implements, and `harnessdrivers.engine`, what a driver is written with and the session readers a trace is made of | `drivers._internal`, `drivers.tracing` |
| harness drivers | hmz's own, each a package under `packages/hmz-drivers/<module>/` found and loaded as any other is: `acp`, `agy`, `claude`, `codex`, `cursor_agent`, `devin`, `dsh`, `grok`, `kimi`, `litellm`, `mcode`, `mimo`, `omp`, `opencode`, `pi`, `qwen` | `harnessdrivers` |
| `sdk` | the Python SDK: a client of a daemon over JSON-RPC | nothing |
| `cli` | every command, each parsing its line and handing it on | `sdk`, `tui` |
| `tui` | the terminal interface (`hmz tui`) | `sdk` |
| `web` | the page server (`hmz-web`): serves `src/hmz/web/static/` (`site.py`) and bridges `/rpc` and `/dial` to daemons (`bridge.py`) | `sdk` |

Naming a layer covers every module inside it, and a module's layer is the longest one it is
under. A distribution keeps its private helpers in `hmz.<package>._internal`, which no other
distribution imports: where two need the same helper, each has its own copy. What reaches a
daemon, or finds one, is `sdk`'s alone: `cli`, `tui` and `web` take it from `hmz.sdk` and
`hmz.sdk.frontend`. The test also holds that:

- **No two layers name each other**, and no import, however lazy, closes a cycle across
  layers. Harness drivers are why there are seams: `harnessdrivers._engine.harnessed` declares the
  `HarnessDriver` interface, its `Can*` capabilities and a `Registry`, and
  `drivers.harnessdriving`, which finds drivers by reading `hmz.toml` files, registers itself
  there when it is imported. The first ask before anything imported it imports it by name,
  `DEFAULT` in `harnessdrivers/_engine/harnessed.py`.
- **Importing `hmz.flows` loads nothing else of Humanize.**
- **Nothing under the daemon knows of what is above it**: no source of `hmz-daemon`, `coganchor`,
  `hmz-flowrt` or the drivers names `hmz.sdk`, and none of the drivers names `hmz.flows`, which the
  Python of a driver need not have, or `hmz.coganchor`. The one place that looks for `hmz.sdk` is
  listed in `TELLS`: a flow may refuse its run by an `hmz.sdk.Refused`, and its worker says so.
- **A client takes public names of the SDK alone**: those that the stubs of `hmz.sdk` and
  `hmz.sdk.frontend` state, and the classes of `hmz.sdk.families`.
- **A layer's front door loads no other layer.**
- **Every top-level package is in the table**, and every layer ships in one distribution; under
  no layer is `hmz/__main__.py`, which imports the command line alone.
- **Every layer keeps to the split**: what its row names, and its own subtree, ships in its own
  distribution or in one `DEPENDS` gives it. An import by name counts too, wherever the name is
  written out. A lookup in a name the reader cannot follow is refused.
- **A hand-off reaches a distribution that may not be installed, and only where `HANDOFFS`
  lists it**: it is reached the first time it is needed, through `import_module` of a name
  written out, and where it is not installed the error says what to install. None is made.
- **`EDGES` stays empty**: it names what a layer imports beyond its row, so an import a layer
  may not make is taken out where it is written.
- **What a package's import imports is imported through the package** from outside it. A module
  imported by its own name takes its own import lock first and then imports its package holding
  it, waiting so for a package another thread is importing, whose own import of that module
  waits for the lock in turn, and one of the two imports fails as a deadlock. Inside the
  package, and under `TYPE_CHECKING`, a module may be named directly; and so may a module of a
  package whose import imports none, as a lazy front door's does.

One rule no test checks: import another layer inside the function that needs it, not at the
top of the module, so that `hmz run` pays only for what it uses. Ruff's `PLC0415` is off for
this.

### The split

Humanize ships as four PyPI packages, the programs `hmz-daemon`, `coganchor` and
`hmz-connector`, `@humanfia/hmz-sdk` and Humanize Desktop. Each goes out by one channel: the
Python packages by PyPI, the JavaScript SDK by npm, the programs and the desktop app by the
GitHub release, and the drivers by the repository itself, at the release's tag: `hmz-drivers` is a
package of a checkout alone. No wheel carries a program. `hmz` is the command line and the terminal
interface, and installing it installs `hmz-sdk` and `hmz-flowrt`, which flows are written against. Its
extras are `tui`, `web` and `all`; `tui` is the grammars that the interface highlights files with.
`SPLIT` and `DEPENDS` in
`tests/integration/test_core_layering.py` hold which distribution may import which:
`hmz` and `hmz-web` import `hmz-sdk`, and no other imports any. What a flow
worker and a driver's process both speak, `hmz-drivers` ships its own copy of: `wire_shapes.py`
writes it, and `tests/integration/test_core_wire_shapes.py` holds it to the original.

A command of `hmz` is one that `packages/hmz/src/hmz/cli` has: `COMMANDS` of `cli/__init__.py` holds
those that read their own line, and `cli/commands/` those that are declared. No other package adds
one. What 0.5 had and is a program's now is no command: it is refused as any unknown one is.

| Distribution | Package directory | Ships |
| --- | --- | --- |
| `hmz` | `packages/hmz/` | the `hmz` command: `cli` and `tui`; and what the default install and the extras depend on |
| `hmz-web` | `packages/hmz-web/` | `web` and the page |
| `hmz-sdk` | `packages/hmz-sdk-python/` | `sdk` |
| `hmz-flowrt` | `packages/hmz-flowrt/` | `flows` |
| `hmz-drivers` | `packages/hmz-drivers/` | nothing: it is on no package index. It holds `drivers`, `envdrivers` and `harnessdrivers` in `_kit/`, which the daemon fetches with the drivers, and its `dependencies` are what the lock file is of; `dateparser` is among them, which the daemon reads times with on the Python of the drivers |
| `hmz-daemon` | `packages/hmz-daemon/` | the `hmz-daemon` program, on GitHub Releases alone: an archive for each platform, with the `hmz-connector` of that platform and the `coganchor` program of every platform in it, as the daemon ships one to each machine it reaches |
| `hmz-connector` | `packages/hmz-connector/` | the `hmz-connector` program, on GitHub Releases alone: a tarball of its own for each platform, and in the archive of `hmz-daemon` |

The programs of a release are in `${XDG_DATA_HOME}/hmz/programs/<version>/`, its archive of
`hmz-daemon` unpacked. `hmz.sdk.Programs` puts them there, and is the one implementation of it: it
holds an archive to the sha256 that `hmz-sdk` was released with before anything of it is unpacked,
and keeps those that a daemon, a flow runner or the login service uses. `hmz.cli.programs` has it do
so as a command needs them. A client starts the daemon of its own version: the one there, then the
one in the checkout's `target/`, then the one on `PATH`; `_internal/reach/daemon.py` in `sdk`, whose
answer `cli`, `tui` and `web` take.

The drivers of a release come by no package index: `hmz-daemon` fetches `packages/hmz-drivers/`, but
for its tests and its `pyproject.toml`, at the tag of its release into
`${XDG_DATA_HOME}/hmz/drivers/<version>/`. `packages/hmz-daemon/build.rs` puts two
things of them into the program: the SHA-256 of the tree, which what is fetched is held to before any
of it is in place, and the `hmz.toml` of each, by which the daemon knows them all while there is
none. So a tag must be of the very commit its programs were built from. It hosts drivers in an
environment of its own under `${XDG_DATA_HOME}/hmz/python/`, with what
`packages/hmz-drivers/_kit/requirements.lock` names. A build of a checkout,
`0.0.0`, fetches none: it uses `packages/hmz-drivers/` of the checkout its program
lies in the `target` of, unless another user than its own and root may write in that checkout, its
`packages/`, `hmz-drivers/` or `_kit/`, or, where there is none, of the checkout it was built in. It
runs the drivers on the Python that `HMZ_PYTHON` names where that has all of the lock file.

pip upgrades a release's distributions one by one, what is depended on first, and takes the old
one's files away as it comes to it. So a distribution that takes a file over from another must
depend on it, or the file is put there and then taken away with its old owner:
`tests/integration/test_core_upgrade.py`. No order helps who comes from 0.4.5, which was one
distribution: `hmz` is upgraded last and puts the command line there, but takes `hmz.sdk` away
after `hmz-sdk` has put it there. `hmz.__main__`, in `hmz` itself, says what puts the files back,
wherever a command fails for want of one.

A distribution that nothing depends on any more pip and uv leave where it is, as they do the
`hmz-cli` and `hmz-tui` of 0.5.0-beta.1, whose files `hmz` has now, and its `hmz-daemon`, which had
drivers of its own. That loses nothing. Uninstalling one later does: it takes
those files along, and `hmz` or `hmz-flowrt` is to be installed again, which `hmz` says where the
command line is what is gone.

The daemon listens on Unix sockets alone. TCP and P2P listeners are processes of `hmz-connector`
that terminate TLS 1.3 themselves against `secrets.json`, carry each client to `ingress.sock`
after a line that says whose secret it holds, and survive a restart of the daemon. `hmz-daemon serve`
and the login service run the daemon together with the configured connectors.

## Where a change goes

| You are changing | Put it in |
| --- | --- |
| a method the daemon serves | `packages/hmz-daemon/src/api/`, one file a family |
| how a flow runs: its calls, budgets, resuming | `packages/hmz-daemon/src/flow/`, then check the flows the public catalogue lists still work |
| a type, mixin, hook or error a flow imports, or the worker a Python flow runs in | `packages/hmz-flowrt/`, then check those flows too |
| how a packaged flow or driver is found and started | `packages/hmz-daemon/src/plugins/`; installing one, `catalog/` |
| the messages between the daemon and a flow or a driver | `packages/hmz-daemon/src/wire/`, as `protocol/{flow,envdriver,harnessdriver}` states them |
| a chat: what a typed line means, how its turns go | `packages/hmz-daemon/src/chat/`; what a CLI takes natively is its driver's `natives()` |
| an environment a run works in, its files, terminals and git | `packages/hmz-daemon/src/envs/` and `desk/`; where it lands, `placement.rs` |
| what a run writes down, and reading it back | `packages/hmz-daemon/src/epic/`; its trace, `trace/`; its cost and notices, `watch/` |
| who is outside a run: claims, away, questions, lines said to agents, asides | `packages/hmz-daemon/src/host/` |
| when the daemon and its hosts start, stop and take over | `packages/hmz-daemon/src/{lifecycle,hosts,runner_link}/`, `server.rs`, `runner.rs` |
| virtual nous; models, prices and releases; accounts | `packages/hmz-daemon/src/{nous,catalogue,accounts}/` |
| one coding agent CLI of Humanize's own: its profile, agent, sessions, logs, models | its harness driver, `packages/hmz-drivers/<harness>/` |
| what every harness driver is written against | `harnessdrivers/` of `hmz-drivers`: what it offers in `engine.py`, how it works in `_engine/` |
| one kind of machine an environment is on | its env driver, `packages/hmz-drivers/<driver>/` |
| the process a Python driver runs in | `packages/hmz-drivers/_kit/hmz/drivers/` |
| what runs beside the agent or on its target: the controller, mirrors, the supervisor, the fence, the anchor, the links between nodes | the crate `packages/coganchor/` |
| a slash command, a key, a menu of the terminal interface | `packages/hmz/src/hmz/tui/` |
| a view of the web page, or what its server answers | `packages/hmz-web/` |
| a carrier between a client and a daemon | `packages/hmz-connector/`, and `_internal/reach/` of `sdk` |
| a command | `packages/hmz/src/hmz/cli/` |
| the desktop app's window, pipes, installer or updater | `packages/hmz-desktop/src-tauri/` |

## Adding a backend

A backend is one coding agent CLI Humanize drives, and every one is a harness driver
([Harness drivers](../builder/harness-drivers.md)). A CLI that speaks the Agent Client Protocol
needs no code: it is added from the Accounts page of the settings. A driver of somebody else's
needs no change to hmz: it is installed with `hmz driver harness install`. One shipped with hmz
is such a package under
`packages/hmz-drivers/<pkg>/`, `<pkg>` its id with `-` written `_`,
found as `builtin`:

1. **The package.** Its `hmz.toml` -- id, product name, aliases, `agent-mixins`, `reflective`,
   `environment`, and an `order` in tens among the others -- and one package, `<pkg>_driver/`,
   whose modules import one another relatively and whose
   object has a `Profile`, an agent subclassing `CommandSessionBase` when a turn is one run of
   a command or `StreamSessionBase` when it is one long-lived process, and its config. Then
   each capability it has, each one method answering a record: `CanListModels` to ask which
   models it runs, `CanReadTraces` to read its logs into a trace, `CanTally` to count what a
   run spends as it goes, `CanAdopt`, `CanMirror`, `CanHarnessFlows`, `CanInstall`,
   `CanAccount`, `CanListSkills`. It imports `hmz.harnessdrivers`, `hmz.harnessdrivers.profile`
   and `hmz.harnessdrivers.engine`, as any harness driver may, and nothing else of hmz's but
   `hmz.harnessdrivers._shared`: no driver imports another, so what two of them need goes
   there or in the engine. The Python packages it needs
   are its `dependencies`, imported only as they are needed, and the same in the extra of its id,
   `hmz-drivers[<id>]`, for the tests.
2. **Offer it to flows.** A constant of `HarnessKind` in `flows/_internal/kinds.py`, and a protocol
   carrying exactly the mixins its `agent-mixins` names and a row of `HARNESS_AGENTS`, in
   `flows/agents.py`; export the protocol from `flows/__init__.py` and state both in
   `protocol/flow/`. `packages/hmz-drivers/tests/integration/test_agents_harness_driver.py` holds the two to the
   driver.
3. **Declare what it does.** Every file, variable, program and host it touches, in
   `protocol/harnessdriver/effects.yaml`, each line or group of lines naming the driver by its
   id.
4. **Test it.** Unit tests of what it does alone in `packages/hmz-drivers/tests/unit/harnessdrivers/`, other
   hmz packages mocked. A fake of the CLI, its flags read off the real `--help`, and
   `packages/hmz-drivers/tests/integration/test_agents_<name>.py` driving it.
5. **Say so** in the docs pages that list the backends.

```sh
uv run pytest packages/hmz-drivers/tests/unit/harnessdrivers \
    packages/hmz-drivers/tests/integration/test_agents_harness_driver.py \
    packages/hmz-drivers/tests/integration/test_agents_<name>.py \
    tests/integration/test_core_layering.py
```

## Adding an env driver

An env driver is a kind of machine an environment is brought up on, and needs no change to hmz
at all: it is a package written against `hmz.envdrivers` and installed with
`hmz driver env install` ([Env drivers](../builder/env-drivers.md)). One shipped with hmz is such a
package under `packages/hmz-drivers/<module>/`, found as `builtin`:

1. **The package.** Its `hmz.toml` and one package, `<module>_driver/`, which
   its `[driver] object` names its class in, as a harness driver shipped with hmz does. Its modules import
   one another relatively and no other driver: what two of them need is in
   `hmz.envdrivers.sharing` or `hmz.envdrivers._shared`.
2. **A typed role**, where flows should be able to ask for it alone: a `DriverEnv` subclass
   setting `driver` to its id and a `DriverEnvPool[E]` for its pool in `flows/envs.py`,
   exported from `flows/__init__.py` and stated in `protocol/flow/`.
3. **Test it.** Unit tests in `packages/hmz-drivers/tests/unit/envdrivers/` with its platform's commands
   mocked, and `packages/hmz-drivers/tests/integration/test_anchor_*.py` against a fake of the
   platform.
4. **Say so** in the docs pages that list the drivers: [Environments and
   runtimes](../reference/environments.md#drivers) and the user guide's
   [Environments](../user/environments.md).

## Adding a command

1. A module under `packages/hmz/src/hmz/cli/` if it takes a parser of its own, and a thin
   wrapper in `cli/__init__.py` (or a `hmz.commands` entry point in an optional package).
2. An entry in `COMMANDS` there.
3. Its output through `cli/output.py` where it has a `--json`.
4. A terse help: every flag's help, summary, description and epilog is thirty words or fewer.
   A unit test in `packages/hmz/tests/unit/cli/` fails on anything longer.

## The web page

The page under `packages/hmz-web/src/hmz/web/static/` (`@humanfia/hmz-web`) is plain ES modules and hand-written
stylesheets, served as they are, speaking JSON-RPC to daemons over WebSocket or Tauri pipes.

- **Look.** The head of `style.css` states the look once, as tokens on `:root` (spacing,
  radii, borders, sizes, type, states, `z-index`, motion). A rule takes its values from them,
  never from a literal. No rule sets a `box-shadow`. A state is a fill, the same everywhere.
  The colours a theme may set are the ones `themes.js` lists.
- **What floats.** A menu, popup or panel is registered with `layers.js`, which holds the
  page's only listeners that close them. A module calls `opened(layer)` and `closed(layer)`
  and adds no listener of its own for an outside press, Escape, scroll, resize or blur; it
  shows a `<dialog>` with `modal(dialog)`. `menu()` and `submenu()` of `shell.js`, `menuOn()`
  and `menuButton()` of `ui.js` and `confirming()` of `dom.js` already do all of it.
- **Names.** A harness, a model and an effort are named by `names.js` alone.
- **Languages.** English, Simplified Chinese (`zh-Hans`) and Traditional Chinese (`zh-Hant`).
  The English text is the key: `t('Cancel')`, `t('New chat in {name}', { name })`, always one
  single-quoted literal, wrapped where it is written. The catalogs are JSON, one a language:
  `i18n/en.json` holds every text the page says, as itself or as its plural forms
  `{ "one": …, "other": … }`, and `i18n/zh-Hans.json` and `i18n/zh-Hant.json` what each is in
  them. A key that begins with `//` is a note to whoever edits the file, which nothing looks up.
  `i18n.js` fetches English and the page's language as it loads; the command line and the
  terminal interface each carry JSON catalogs of their own (`_internal/words/`).
  `tests/integration/test_core_words.py` holds every catalog to what is said. Names stay
  in Latin script: Humanize, Ai-chan, Nous, Epic, Flow, Flowverse, Harness, Daemon, Exomyth,
  Agent, Worktree, and every harness and model. `packages/hmz-web/tests/i18n.test.mjs` holds
  the catalogs to the source.
- **Third-party code.** `packages/hmz-web/package.json` pins it, with the
  `pnpm-lock.yaml` beside it, and `packages/hmz-web/vendor/` bundles it with esbuild into
  `packages/hmz-web/src/hmz/web/static/vendor/`, which is committed; the page imports it from `/vendor/`
  only. After changing a version, run `pnpm install && pnpm build` in `packages/hmz-web/` and
  commit what it wrote.
  CI's `hmz-web` task fails when the committed files differ. So Dependabot proposes no version
  update for these packages, only security updates, which need that rebuild on their branch.
- **Daemons.** The page speaks to daemons through `@humanfia/hmz-sdk` alone, by way of `api.js`.
  `static/hmz-sdk/` is the package's `src/` as it is, committed: change the package, then run
  `node vendor/sdk.mjs` in `packages/hmz-web/`. A test fails while the two differ. The server does
  not let the frame of a flow's face import it, as it does `/vendor/`. What the package itself
  says is in the page's catalogs: `i18n.js` gives `t` to its `translated`.
- **Tests.** `node --test 'packages/hmz-web/tests/*.test.mjs'` for the page modules,
  `node --test 'packages/hmz-sdk-javascript/tests/*.test.mjs'` for `@humanfia/hmz-sdk`. A test imports `./files.mjs` before anything else, so that
  `fetch` reads the page's own files from disk as `i18n.js` fetches its catalogs.
