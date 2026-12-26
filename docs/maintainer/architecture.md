---
title: Architecture
description: Find the part of the repository, the package under packages/, and the layer of hmz a change belongs in.
---

# Architecture

Where a change goes: the parts of the repository, the 11 packages flat under `packages/`, the
layers of `hmz` and what each may import, and the files to visit for the two changes that cross
many layers, a backend and a command. [Set up a checkout](setup.md) and [the checks](checks.md)
have the rest.

## The parts

| Path | Holds |
| --- | --- |
| `protocol/` | The contract: every interface Humanize offers, each in the standard spec of its kind, and every effect each unit has on the outside, in `effects.yaml`; nothing about how it is built. Code follows it; a file of `protocol/` changes only when a maintainer asked for it |
| `packages/` | All 13 packages of the multi-language monorepo, flat under `packages/hmz-*`: 6 Python packages sharing the PEP 420 namespace `hmz` (`hmz`, `hmz-flowrt`, `hmz-cli`, `hmz-tui`, `hmz-sdk-python` [PyPI `hmz-sdk`], `hmz-web` [which also holds the Web UI frontend and `@humanfia/hmz-web` vendor build]), 5 standalone Rust crates (`hmz-daemon` [single static `hmz-daemon` binary], `hmz-coganchor` [`coganchor`], `hmz-connector` [`hmz-connector`], `hmz-envdrivers` [`hmz-envdriver-builtin`], `hmz-harnessdrivers` [`hmz-harnessdriver-builtin`]), the JS SDK (`hmz-sdk-javascript` [`@humanfia/hmz-sdk`]), and the desktop app (`hmz-desktop`) |
| `packages/hmz-daemon/` | Pure Rust single-executable daemon (`hmz-daemon run | daemon | runner`): embeds `protocol/daemon/openrpc.json` at compile time, serves all 165 JSON-RPC methods over `daemon.sock`, `ingress.sock`, and `ai-<id>.sock`, supervises pure-protocol `format = "1"` plugins, and communicates with `coganchor controller` natively over Unix JSON-RPC 2.0 |
| `packages/hmz-envdrivers/`, `packages/hmz-harnessdrivers/` | Standalone Rust pure-protocol built-in driver crates (`hmz-envdriver-builtin` for 6 env drivers; `hmz-harnessdriver-builtin` for 16 harness drivers), each shipping `format = "1"` `hmz.toml` manifests under `manifests/` and communicating over stdio NDJSON JSON-RPC 2.0 |
| `packages/hmz-coganchor/` | Pure Rust `coganchor` binary (`coganchor controller`, `coganchor node`, `coganchor cog`, `coganchor anchor`), reached directly by `hmz-daemon` over `coganchor.sock` |
| `packages/hmz-web/` | The web interface (`hmz web`): Python HTTP/WS bridge (`site.py`, `bridge.py`), its static frontend in `packages/hmz-web/src/hmz/web/static/` (also embedded by the desktop app), its JS tests in `packages/hmz-web/tests/`, and its third-party bundle build in `packages/hmz-web/vendor/` |
| `packages/hmz-sdk-javascript/` | The standalone JavaScript/TypeScript RPC client `@humanfia/hmz-sdk`, with unit tests in `packages/hmz-sdk-javascript/tests/` |
| `packages/hmz-desktop/` | Humanize Desktop, for macOS and Windows, in Rust with [Tauri](https://tauri.app/): a window on `packages/hmz-web/src/hmz/web/static/` beside the splash of `packages/hmz-desktop/ui/app`, and the pipes (`packages/hmz-desktop/src-tauri/`) that reach daemons by spawning `hmz connector stdio` |
| `tests/` | The single root test directory ([where a test goes](tests.md)): `tests/support/` holds shared test infrastructure (`daemons.py`, `homes.py`, `standing.py`, `held.py`, `unit.py`, `integration.py`, `flows/`, doubles); `tests/integration/` holds cross-package integration tests and workspace-level governance tests; `tests/e2e/` holds end-to-end tests (real agents on real tasks, Playwright web tests in `tests/e2e/web/`, docs picture scenes in `tests/e2e/docs/`, example drivers in `tests/e2e/envdrivers/` and `tests/e2e/harnessdrivers/`), never run in CI. Single-package unit and integration tests live inside each `packages/<pkg>/tests/` |
| `Cargo.toml` | The Cargo workspace of `packages/hmz-daemon`, `packages/hmz-envdrivers`, `packages/hmz-harnessdrivers`, `packages/hmz-coganchor`, `packages/hmz-connector`, and `packages/hmz-desktop/src-tauri`: one `Cargo.lock`, one `target/`, and the profiles each is released with |
| `docs/` | The documentation site |
| `tools/` | The scripts maintainers run by hand: the CLI reference's writer and protocol version sync |
| `pyproject.toml`, `uv.lock`, `conftest.py` | The uv workspace of the 6 Python packages under `packages/`, which is not a package itself: the development tools, one lock, and how ruff, pyright and pytest read the tree; and `conftest.py`, which loads `tests/support/{daemons,homes,unit,integration}.py` for `packages/*/tests/` and `tests/` |
| `package.json`, `pnpm-workspace.yaml` | The pnpm workspace of `packages/hmz-sdk-javascript`, `packages/hmz-web`, `packages/hmz-desktop` and `docs/`, on one `pnpm-lock.yaml` |

Humanize ships no flow. Every flow lives in a repository of its own, listed in
[humanfia/flowverse](https://github.com/humanfia/flowverse); the stand-ins the integration
tests run are in `tests/support/flows/`.

### The protocol

`protocol/` is written by Protocol Coding, as the `protocol-coding` skill in
`.agents/skills/protocol-coding/` (symlinked into `.claude/skills/`) states it. It has one directory a unit, each holding that unit's
inbound interfaces, including what the other units of hmz call, in the standard spec of their
kind, and its outbound effects in `effects.yaml`: the files it reads and writes, the network it
reaches and listens on, the environment variables it reads, and the programs it starts. What
happens inside a unit, and everything a user only looks at (screens, layout, keys, menus,
texts), is not in it.

| Path | States |
| --- | --- |
| `protocol/daemon/` | the Unix-socket-only Rust daemon (`hmz-daemon`): its CLI man page (`hmz-daemon.1.scd`), every method (`openrpc.json`), every notification and the local `ingress.sock` identity-downgrade preamble (`asyncapi.yaml`), `settings.toml` and the other files it keeps (`schemas/*.schema.json`) |
| `protocol/coganchor/` | the `coganchor` program: its command lines (`coganchor.1.scd`), its controller's methods (`openrpc.json`), what its nodes say to each other (`node.proto`) |
| `protocol/cli/` | one man page per command (`hmz.1.scd`, `hmz-<command>.1.scd`) and JSON schemas (`schemas/`) |
| `protocol/web/` | every path `hmz web` serves (`openapi.yaml`) |
| `protocol/connector/` | the unified standalone Rust transport connector (`hmz-connector`: `stdio`, `tcp`, `p2p`), bridging stdio to `daemon.sock` or dialing remote routes, terminating TLS 1.3 PSK over TCP and WebRTC + 5-media signaling against read-only `secrets.json`, and forwarding with the downgrade preamble to `ingress.sock` (`hmz-connector.1.scd`, `asyncapi.yaml`, `behavior.md`, `effects.yaml`) |
| `protocol/tui/`, `protocol/desktop/` | the terminal interface and Humanize Desktop: their launch man pages (`hmz-tui.1.scd`, `hmz-desktop.1.scd`), behavioral contracts (`behavior.md`), and effects (`effects.yaml`); visual UI stays inside the black box |
| `protocol/flow/` | the language-agnostic `format = "1"` Flow Worker protocol (`openrpc.json`, `asyncapi.yaml`, `schemas/flow.schema.json`, `schemas/ref.schema.json`) plus the optional Python authoring API `hmz.flows` (`sdk/hmz/**/*.pyi`) implemented by `hmz-flowrt` |
| `protocol/sdk/` | the pure thin RPC Python SDK `hmz.sdk`, a client of the daemon that runs flows, every public signature in `sdk/hmz/**/*.pyi` (no `fakes` and no in-process `Private` daemon) |
| `protocol/sdk-js/` | the JavaScript/TypeScript RPC client `@humanfia/hmz-sdk` (`sdk/index.d.ts`, `behavior.md`, `effects.yaml`) |
| `protocol/envdriver/` | the language-agnostic `format = "1"` standalone env-driver protocol (`openrpc.json`, `asyncapi.yaml`, `schemas/env-driver.schema.json`) over stdio NDJSON JSON-RPC 2.0 |
| `protocol/harnessdriver/` | the language-agnostic `format = "1"` standalone bidirectional harness-driver protocol (`openrpc.json`, `asyncapi.yaml`, `schemas/harness-driver.schema.json`) over stdio NDJSON JSON-RPC 2.0 |

Each directory also holds its unit's `behavior.md` and `effects.yaml`.

`protocol/daemon/openrpc.json` is the daemon's methods as the protocol states them, and the only
copy in the repository: `hmz-daemon` embeds it at compile time via `include_str!` so that
`rpc.discover` and strict parameter validation work identically in checkouts and release binaries.
`packages/hmz-coganchor/proto/node.proto` is `protocol/coganchor/node.proto`, copied where the crate's
build reads it.

Each protocol's version is said once, by what answers to it: the daemon's in
`packages/hmz-daemon/src/rpc/mod.rs`, the controller's in
`packages/hmz-coganchor/src/controller/mod.rs`, the node channel's in
`packages/hmz-coganchor/src/node/control.rs`. `tools/protocol_versions.py` writes it wherever
else it is stated: the protocol documents, `@humanfia/hmz-sdk`, the standalone Python packages,
and the docs. Change the owner's line, run the tool, and
`tests/integration/test_core_protocol_versions.py` holds every copy to it.

### coganchor

The daemon side (the daemon, its flow runners, a flow's runtime) reaches unified nodes
through one program only: `coganchor controller`, which `hmz.coganchor.controller` starts on
demand and finds again by the record beside its socket. It is held apart from whatever started
it, as each flow runner is, so that it outlives a daemon its flow runners outlive, and it ends
once no client and no node has needed it for ten minutes.

A unified node runs as `coganchor node --cap work,harness,flow`, advertising any combination of
three capabilities on a single persistent per-machine, per-user daemon:
- `work`: workspace / anchor operations (files, commands, terminals, git, fenced execution).
- `harness`: running coding agent CLI turns (supervised mirrors, fences, credentials, callbacks).
- `flow`: remote flow execution (`flow_env` / `--flow-env`), running flow Python code on that node.

| Link | Between | Carried over | Speaks |
| --- | --- | --- | --- |
| client | the daemon side and the controller | a Unix-domain socket on this machine, and nothing else: the controller is never reached from another machine | JSON-RPC 2.0, one message a line (`session.hello`, `targets.check`, `fence.able`, `procs.run`, `callbacks.*`, `turns.*`, `anchors.*`, `fs.*`, `exec.*`, `tunnel.*`, `sessions.migrate`, `flows.*`); the controller calls `callbacks.call` of a client back |
| control (bounded) | the controller and each node it reaches | the standard input and output of `coganchor attach` spliced to the shared node socket, down the road to its machine: local, `ssh`, `docker exec`, `container exec`, `srun` | Bounded JSON-RPC 2.0 control channel only, one message a line (`node.*`, `link.*`, `scope.*`, `turn.*`, `state.*`, `flow.*`) — strictly small control-plane messages, never bulk file payloads |
| data edge | two nodes (any pair of `work`, `harness`, `flow` nodes) | direct TCP under TLS 1.3 with a pre-shared key, else a WebRTC data channel whose offer and answer the controller relays, else a relay node splicing two carriers, the TLS still end to end | HTTP/2: gRPC (`coganchor.v1`) for metadata, commands and tunnels; S3 for bulk file content and artifact transfer |

A node is `coganchor cog` or `coganchor anchor`, shipped to its machine once per build (named by
its digest under `~/.cache/hmz`, or a container's `/tmp/hmz`) and reached by the controller,
which tells it, per control channel, its role and the secret of every edge it is to open, and,
per scope on that channel, the exports a turn or session is served from. The controller schedules them: a cog on each harness machine, an anchor beside each
environment. Both are shared and persistent: one per machine and user, listening on `cog.sock`
and `anchor.sock` in that machine's machine directory, held apart from whatever started them and
ending once no control channel has been open to them for ten minutes (`coganchor::node::daemon`,
which the two share). The controller keeps one control channel to each node it reaches, in a
pool of its own by node, machine and user (`coganchor::controller::nodes`): it runs `coganchor
attach cog` or `coganchor attach anchor` down the road once, when the first turn or session needs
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
the cog the turn's options (those of `coganchor cog`, as JSON) and its program, and the cog runs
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
supervision inside a bubblewrap wall still run under a plain cog of their own, `coganchor cog
--plain`, a process that stands for its program. A `slurm://` job, whose steps' processes end
with the step, gets an anchor of its own per turn or `anchors.open` instead, and a `tcp://` target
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
watch (`hmz.coganchor.agents.callbacks`). A token dies with its turn, and any other token closes
its connection unanswered. `cog.sock` takes no callbacks, so a turn's fence is widened for them
by the turn's own directory alone, never by `cog.sock`. A turn of the target's own CLI (`--native`) runs
where the cog is not, so the cog runs `coganchor internal relay` on the target beside it: it makes
the turn's directory there with a socket in it, and carries each connection to that socket over
its own streams to the cog, which serves it as one made to a turn's socket here.

## The layers of `hmz`

The Python distributions share the implicit PEP 420 namespace package `hmz` (there is no
`hmz/__init__.py`). Each top-level package under `packages/hmz*/src/hmz/` is a layer, and some
packages of `runtime` are layers of their own. A module may import its own layer and only the
layers this table gives it, plus the hand-offs to an optional distribution above (`HANDOFFS`);
`EDGES` is empty. `tests/integration/test_core_layering.py` holds the same table as `ALLOWED`
and fails the run on an import outside it: to add a layer or an edge, edit `ALLOWED` and this
table together.

| Layer | Holds | May import |
| --- | --- | --- |
| `atomic` | a file written whole, beside itself and then moved over itself; a line appended whole to a record kept a line at a time, as an epic's is; and what a file holds made to last a crash | nothing |
| `places` | where Humanize keeps its files: the config, data, state and cache directories, a project's own, the machine directory, and a scratch directory; and where a flow's files are, its `hmz.toml` and its package's entry file | nothing |
| `settings` | the one settings file, `settings.toml` in the config directory: read forgivingly and fixed, written whole and fixed under a lock, never written by a read | `atomic`, `model.machines`, `places` |
| `telemetry` | what Humanize reports about itself, once somebody said yes: a crash, and a run that stopped moving; never what anybody typed, an agent said or a file holds | `settings` |
| `where` | where this machine's daemon is, and what is written down beside it; and the systemd user unit that keeps it running at login, under the configuration directory the user's manager looks in | `places` |
| `memory` | what a program of Humanize's own keeps out of core files, which each of its entry points does first | nothing |
| `page` | where the page's files are: the checkout's `web/static`, else the wheel's copy; `web` serves them and `words` reads their catalogs | nothing |
| `model` | what every layer says to every other: `Refused`, the `-a`/`-e`/`-p` errors and how one flag's items are split, `parse_duration`; `model.agents`, an agent written down, what a chat may type at its prompt, and a session a harness had of its own (`Found`); `model.figures`, how tokens, time, money and bytes are said; `model.budget`, what a run may spend and has spent, the errors a spent budget raises, and `-p` read into params and a budget; `model.kinds`, which harness an agent is and which driver an environment, where an environment is as `-e` spells it, and an `-a` and an `-e` read (`AgentSpec`, `EnvSpec`); `model.asks`, what a role answered by the program or a person is asked (`Ask`); `model.verses`, what a flow and a flowverse are called, where a flowverse is kept, and what an archive downloaded for one is kept as; `model.chat`, what a line typed in a chat is; `model.epics`, an epic as its record reads back and how a list of them is found, the files a run and a chat are written to, the record's beginning and the kind it says, and the event a run copied as history ends with; `model.watching`, a run's graph and bill, and a run read off the figures the daemon tells (`Figures`); `model.flows`, what a flow declares as `flows.get` answers it, its params schema read back into a model; `model.btw`, the snapshot a side question is asked with, and `Btw`, which asks it through the calls it is handed; `model.nous`, a nous, its envelope and its graphs, and how they are carried; `model.machines`, a runtime written down field by field and an ssh config's host; `model.accounts`, an account, the ways into a CLI and what each still asks, a model and its efforts, and when what an account said it runs is too old to offer unasked; `model.board`, whose a board line is; `model.reflective`, the reflective tools a flow hands an agent of its own, `ReflectiveTool` and `ReflectiveCommand` -- types and pure functions, and objects that hold only what they are told and touch nothing else | nothing |
| `rpc` | NDJSON, and JSON-RPC over any pipe, a socket's among them | nothing |
| `trust` | named secrets, and TLS 1.3 with a PSK one of them derives | `rpc.pipe` |
| `p2p` | the p2p carrier: a WebRTC data channel signalled over public media | `rpc`, `trust` |
| `connector_stdio` | the standalone stdio connector (`hmz connector stdio`): bridges stdio to `daemon.sock` (and `--route` client dialing) | `reach`, `rpc` |
| `connector_tcp` | the standalone TCP + TLS 1.3 PSK connector (`hmz connector tcp`): terminates TLS-PSK against `secrets.json` and forwards with the identity-downgrade preamble to `ingress.sock` | `reach`, `rpc`, `trust` |
| `connector_p2p` | the standalone WebRTC + TLS 1.3 PSK connector (`hmz connector p2p`): terminates WebRTC and TLS-PSK against `secrets.json` and forwards with the identity-downgrade preamble to `ingress.sock` | `p2p`, `reach`, `rpc`, `trust` |
| `coganchor` | how each coding agent CLI is driven, its accounts, models, nous and prices; machines; finding the `coganchor` program and starting and calling its controller; the harness driver interface and the seam its registry registers with (`coganchor.harnessed`) | `harnessdrivers.profile`, `reach.ssh`, `reach.unix`, `rpc` |
| `harnessdrivers.profile` | what is true of one coding agent CLI, `Profile` and the shapes of its fields: facts, under every layer that reads one | nothing |
| `harnessdrivers` | the harness driver API: the interface a driver implements, declared in `coganchor.harnessed` and handed out here, and `harnessdrivers.engine`, the engine objects a driver is written with and the session readers a trace is made of | `coganchor`, `runtime.tracing` |
| `harnessdrivers.builtin` | hmz's own harness drivers, each a package under `harnessdrivers/builtin/<module>/` found and loaded as any other is: `acp`, `agy`, `claude`, `codex`, `cursor_agent`, `devin`, `dsh`, `grok`, `kimi`, `litellm`, `mcode`, `mimo`, `omp`, `opencode`, `pi`, `qwen` | `harnessdrivers` |
| `reach` | the carriers between a client and a daemon: routes (`unix`, `tcp`, `ssh`, `wsl`, `p2p`), dialing, racing; the ssh line a route's host and the anchor's `ssh://` targets are reached by, with the connections it shares (`reach.ssh`); where a Unix socket goes so that its path fits (`reach.unix`); and the hosts an ssh config names (`reach.sshconfig`) | `rpc.pipe` |
| `reach.daemons` | the daemons a frontend may switch between, and the client each is reached as over its routes | `reach`, `rpc`, `trust` |
| `reach.link` | a frontend's end of a workspace's runs, `Link`: through this machine's daemon over its socket, or another machine's over the session it is reached by | `rpc` |
| `reach.local` | this machine's daemon as a client reaches it: started where none runs, and the hosts it holds asked about and attached to | `reach.link`, `rpc` |
| `flows` | the flow API: the types, mixins, hooks and errors a flow imports, `model.budget`'s, `model.kinds`' and `model.reflective`'s among them | nothing |
| `migration` | the plan, verified copies, and receipt for an earlier installation's storage, moved where this one keeps it, which every installation keeps | nothing |
| `envdrivers` | the env driver API: the interface a driver implements, and sharing a runtime's machines between runs; and the bridge an `exec://` target runs commands through | `flows` |
| `envdrivers.builtin` | hmz's own env drivers, each a package under `envdrivers/builtin/<module>/` found and run as any other is: `apple_container`, `docker`, `local`, `slurm`, `ssh`, `swarm` | `coganchor`, `envdrivers`, `flows`, `reach.sshconfig`, `rpc` |
| `runtime` | the rest of `runtime/` not named below, `runtime.envdriving` among it: env driver packages found, installed, and called through the host each runs in | `envdrivers`, `flows`, `rpc` |
| `runtime.harnessdriving` | harness drivers found, installed, and loaded into this process: registered with `coganchor.harnessed` when imported, their dependencies installed as an env driver's are | `coganchor`, `runtime.envdriving`, `runtime.flowing.manifest` |
| `runtime.kept` | an agent read back off this machine's settings, where a harness's name is no virtual nous | `coganchor.backends` |
| `runtime.settings` | what each workspace was set up to run, and the settings true everywhere, in `settings.toml` through `settings` | `runtime.kept` |
| `runtime.tracing` | a backend's logs read back as a trace | `coganchor` |
| `runtime.watching` | a run as it happens, worked out where the daemon holds it -- who is working, what it has cost -- and told every interface as figures | `coganchor` |
| `runtime.epic` | what a run writes down | `coganchor`, `runtime.tracing` |
| `runtime.artifacts` | the files a flow produced: the bytes kept under the epic's `artifacts/`, and the record of each | `coganchor`, `runtime.epic` |
| `runtime.exporting` | | `coganchor`, `runtime.artifacts`, `runtime.epic`, `runtime.tracing` |
| `runtime.backing` | an epic backed up to git repositories | `runtime.epic`, `runtime.exporting`, `runtime.settings` |
| `runtime.flowing` | how a flow runs: the engine, budgets, resuming, the harness and environment drivers; and where flows come from: the `hmz.toml` of flows and flowverses, finding, loading and installing them | `coganchor`, `envdrivers`, `flows`, `runtime.artifacts`, `runtime.envdriving` (which env drivers there are, and the host each runs in), `runtime.epic`, `migration` (whether a workspace's `.hmz` is an earlier installation's home) |
| `runtime.runner` | a run: the flow loaded and handed its drivers, and written down | `coganchor`, `flows`, `runtime.backing`, `.epic`, `.flowing`, `.kept`, `.settings` |
| `runtime.chatting` | a chat: one agent, one conversation | what `runtime.runner` may, and `runtime.runner` |
| `runtime.doing` | anything two of `cli`, `tui`, `web` and `daemon` would each need, written once | `coganchor`, `envdrivers`, `reach.daemons`, `reach.unix`, `rpc`, `flows`, and `runtime.artifacts`, `.backing`, `.envdriving` (a runtime of a driver that is a package, checked and discovered by the driver imported into this process), `.chatting`, `.epic`, `.exporting`, `.flowing`, `.kept`, `.runner`, `.settings`, `.tracing` |
| `daemon` | runs kept going after the terminal closes, and the one JSON-RPC endpoint every client reaches them through | `coganchor`, `migration` (the notice a daemon logs as it starts), `reach`, `rpc`, `runtime`, `trust` |
| `daemon.api` | the methods a daemon serves beyond epics and sessions, a module per family naming its own in `METHODS` | `coganchor`, `daemon`, `reach.local`, `reach.routes`, `rpc`, `runtime`, `words` (the languages the terminal interface may be set to) |
| `sdk` | the pure thin RPC Python SDK: a client of a daemon over JSON-RPC, and the `hmz run` line it reads (standalone, zero internal `hmz-*` package dependencies) | its own `hmz.sdk._internal.*` |
| `tui` | the terminal interface (`hmz tui`) | its own `hmz.tui._internal.*` |
| `web` | the page server (`hmz web`): serves `src/hmz/web/static/` (`site.py`) and bridges `/rpc` and `/dial` to daemons (`bridge.py`) | its own `hmz.web._internal.*` |
| `cli` | every command, each parsing its line and handing it on via PEP 420 entry points (`hmz.commands`, `hmz.connectors`); missing plugin commands exit with status `4` | `sdk` and its own `hmz.cli._internal.*` |

Naming a layer covers every module inside it, and a module's layer is the longest one it is
under. `atomic`, `places`, `settings`, `telemetry`, `where`, `memory`, `page` and `model`, the modules at the top of
`hmz/src/hmz/`, are under every layer: any layer may import them, and they import nothing of Humanize's but one
another, as their rows say. Nothing imports `hmz` itself, which hands `places` through for
flows, as `hmz.data()` and the rest. A type or a pure
function two layers would each name goes in `model` rather than in the higher of them, and so
does an object that holds only what it is told; anything that keeps state of its own or reaches a
file beyond its own stays in its layer. The test also holds that:

- **No two layers name each other**, and no import, however lazy, closes a cycle across
  layers. `flows` hands `flow`, `load`, `current_env` and `Outworlder.new` to an engine it
  only declares, the `Engine` protocol of `flows/engine.py`; `runtime.flowing.engine`
  registers itself there when it is imported. `flows` imports nothing of `runtime`, not even
  inside a function; a program that defines a flow before anything imported the engine has
  it imported by name, `DEFAULT` in `flows/engine.py`, the one place `flows` reaches above
  itself. Harness drivers are the same shape: `coganchor.harnessed` declares the
  `HarnessDriver` interface and its `Can*` capabilities, and a `Registry` it only declares;
  `runtime.harnessdriving`, which finds drivers by reading `hmz.toml` files, registers itself
  there when it is imported, and the first ask before anything imported it imports it by name,
  `DEFAULT` in `coganchor/harnessed.py`. Everything `coganchor` and `runtime` need of a
  harness they ask that seam; nothing in them names a harness of Humanize's own.
  `harnessdrivers` hands the interface to a driver's author with the engine, and nothing below
  it names `harnessdrivers` but its `profile`.
- **Importing `hmz.flows` loads nothing else of Humanize** but `places`, which `hmz` hands
  through, and `model`, whose budget, errors, kinds and reflective tools the flow API hands a
  flow as its own.
- **A layer's front door loads no other layer** but `atomic`, `places`, `settings`, `telemetry`, `where`, `memory`, `page` and `model`, and reading an `hmz run` line loads neither
  the interface, nor the daemon, nor the migration of earlier storage.
- **Every top-level package is in the table**, and every layer ships in one distribution; under
  no layer are `hmz` itself, which imports `places` alone, and `hmz/__main__.py`, which imports
  the command line alone.
- **Every layer keeps to the split**: what its row names, and its own subtree, ships in its own
  distribution or in `core`. An import by name counts where it leaves its own distribution:
  `import_module` or `__import__` of a name the module writes out, as a string, a name whose every
  binding is the same string, or an f-string of those; or, given the name alone, a key looked up
  (`[key]`, or a dict's `.get(key)`) in a table -- a name given a dict, list or tuple of whole names
  by one plain assignment to it alone, and otherwise only looked up, asked whether it holds a key,
  or handed to a loader, as a lazy front door's `_WRITTEN` is -- which counts as each of them. Any
  other lookup in a name, a name that shows it is Humanize's but is computed past what is written, a
  relative import it cannot read, a call whose arguments are unpacked, and either function taken
  anywhere but into a call, are refused.
- **A hand-off reaches an optional distribution above, and only where `HANDOFFS` lists it**: a
  feature a distribution above ships, which a program that never needs it may not have, is
  reached the first time it is needed through `import_module` of a name written out, and where
  it is not installed the error says what to install. `HANDOFFS` lists each by the exact module
  that makes it and the module it reaches. Another module of the same layer, `__import__`, and
  an import statement of the same module, even a type-only one, get nothing from it; one no
  longer made comes off.
- **`EDGES` only shrinks**: what a layer imports beyond its row is exactly what `EDGES` names for
  it, so an edge taken away, or one its row allows, comes off it. Nothing is added to it: an
  import a layer may not make is taken out where it is written, which review holds to.
  `EDGES` records dependencies still to remove; `HANDOFFS` records the design.
- **What a package's import imports is imported through the package** from outside it: `from
  hmz.runtime.epic import synced`, never `from hmz.runtime.epic.lines import synced`. A module
  imported by its own name takes its own import lock first and then imports its package holding
  it, waiting so for a package another thread is importing -- on CPython 3.13 for as long as the
  package's `__init__` runs, and before it for a moment only -- whose own import of that module
  waits for the lock in turn, and one of the two imports fails as a deadlock. Inside the package,
  and under `TYPE_CHECKING`, a module may be named directly; and so may a module of a package
  whose import imports none, as a lazy front door's does.

One rule no test checks: import another layer inside the function that needs it, not at the
top of the module, so that `hmz run` pays only for what it uses. Ruff's `PLC0415` is off for
this.

Nothing sits at the top of `hmz/src/hmz/` but `__init__.py`, `__main__.py` and the eight modules
under every layer, `atomic.py`, `places.py`, `settings.py`, `telemetry.py`, `where.py`, `memory.py`, `page.py` and the `model/` package. Name a module for what it holds, in
the words `hmz` and the docs use.

### The split

Humanize ships as 8 Python distributions under `packages/` (all sharing the PEP 420 `hmz`
namespace with disjoint module paths — every package holds its own private helpers under
`hmz.<pkg>._internal.*`), plus the standalone Rust `hmz-connector` binary, `@humanfia/hmz-sdk`,
and `hmz-desktop`. The meta-package `hmz` has default dependencies `hmz-daemon`, `hmz-coganchor`,
and `hmz-cli` (optional extras: `tui`, `web`, `dsh`, `kimi`, `litellm`, `all`). `SPLIT` and
`DEPENDS` in `tests/integration/test_core_layering.py` enforce the boundaries: each package
imports only its own layers and its declared `DEPENDS` (`daemon -> {flowrt, coganchor}`,
`cli -> {sdk}`), with zero cross-package `_internal` imports and `EDGES == {}`. Optional
distributions above are reached lazily via `HANDOFFS`
(`hmz.flows.engine -> hmz.runtime.flowing.engine`,
`hmz.coganchor.harnessed -> hmz.runtime.harnessdriving`,
`hmz.cli.tui -> hmz.tui`, `hmz.cli.web -> hmz.web`, `hmz.cli.ctl -> hmz.daemon.serving`,
`hmz.cli.service -> hmz.daemon.serving`), CLI entry points (`hmz.commands`) fail fast with exit
code `4` and an install hint when an extra is absent, and `hmz connector` delegates to the
standalone Rust `hmz-connector` binary (exiting `4` with a GitHub Release download hint if absent).

| Distribution | Package directory | Ships |
| --- | --- | --- |
| `hmz` (meta) | `packages/hmz/` | CLI entry point, default install (`hmz-daemon`, `hmz-coganchor`, `hmz-cli`), and optional extras |
| `hmz-flowrt` (`flowrt`) | `packages/hmz-flowrt/` | `flows` (`hmz.flows` public Flow API + `hmz.flows.worker` remote flow worker; zero internal `hmz-*` deps) |
| `hmz-coganchor` (`coganchor`) | `packages/hmz-coganchor/` | `coganchor`, `harnessdrivers.profile`, its private `_internal` helpers, and the 4 static `coganchor` binaries |
| `hmz-daemon` (`daemon`) | `packages/hmz-daemon/` | `daemon` (Unix-socket-only `hmz ctl`: `daemon.sock` + `ingress.sock` downgrade preamble), `runtime`, `envdrivers`, `harnessdrivers`, and its private `_internal` helpers (including staged `openrpc.json`) |
| `hmz-connector` (Rust binary) | `packages/hmz-connector/` | Standalone `hmz-connector` binary (`stdio`, `tcp`, `p2p`), published to GitHub Releases for 4 Unix targets |
| `hmz-sdk` (`sdk`) | `packages/hmz-sdk-python/` | `sdk` (standalone pure thin RPC client with zero internal `hmz-*` dependencies) |
| `hmz-cli` (`cli`) | `packages/hmz-cli/` | `cli` (`hmz`, `serve`, `service`, `ctl`, `connector`, `version`, `doctor`, `run`, `chat`, ...) and its private `_internal` helpers |
| `hmz-tui` (`tui`) | `packages/hmz-tui/` | `tui` (`hmz tui`) and its private `_internal` helpers |
| `hmz-web` (`web`) | `packages/hmz-web/` | `web` (`hmz web`, HTTP/WS bridge, private `_internal` helpers, and bundled static frontend) |

The daemon (`hmz ctl`) listens exclusively on local Unix-domain sockets (`daemon.sock`,
`ai-*.sock`, and `0600` `ingress.sock`) and never opens a public network socket. Remote TCP and
P2P listeners run as independent connector processes (`hmz connector tcp`, `hmz connector p2p`)
that terminate TLS 1.3 PSK themselves against read-only `secrets.json`, send the local
identity-downgrade preamble (`{"trusted": false, "device": "<secret_name>"}`) to `ingress.sock`,
and survive `hmz ctl` restarts. `hmz serve` and `hmz service` supervise `hmz ctl` together with
any configured connectors.

## Where a change goes

| You are changing | Put it in |
| --- | --- |
| how a coding agent CLI is driven, or its accounts, models, nous or prices | `coganchor/` |
| the machine an agent's turns land on | `coganchor/machines/` |
| what runs beside the agent or on its target: the controller, mirrors, the supervisor, the fence, the anchor, the links between nodes | the crate `packages/hmz-coganchor/` |
| how the daemon side starts and reaches the controller | `coganchor/controller.py` |
| a type, mixin, hook or error a flow imports | `flows/`, then check the flows flowverse lists still work |
| how a flow runs | `runtime/flowing/`, then check those flows too |
| how an environment's machine is reached: directly here, or over an anchor | `runtime/flowing/here.py`, `runtime/flowing/environing_ssh.py` (the anchor transport, whichever driver opened the machine); an ssh host as a runtime names it, `envdrivers/builtin/ssh/`; an env driver's lifecycle, `runtime/flowing/environing_driver.py`; this machine as a driver, `envdrivers/builtin/local/` |
| how an env driver is loaded and called | `runtime/envdriving/loaded.py` and `importing.py` (shared with harness drivers) import it into the process that opens its environments, `runtime/envdriving/hosting.py` calls it on a loop of its own there, and `envdrivers/bridge.py` runs an `exec://` target's commands through it |
| the `hmz run` line: a flag, a refusal | its options, `sdk/lines.py`; what `-a` and `-e` take, `runtime/flowing/specs.py`, which the daemon reads them with; a refusal once the flow is checked, `runtime/runner.py` |
| a chat: what a typed line means, how its turns go | `runtime/chatting/`; what a CLI takes natively is its driver's `natives()`, in its package under `harnessdrivers/builtin/` |
| one coding agent CLI of Humanize's own: its profile, agent, sessions, logs, models, accounts | its harness driver, `harnessdrivers/builtin/<harness>/` |
| what every harness driver is written against | `harnessdrivers/` and `coganchor/harnessed.py`; finding and loading drivers, `runtime/harnessdriving/` |
| what a run writes down | `runtime/epic.py`; what an epic reads back as, `model/epics.py` |
| who is outside a run: claims, away, questions, lines said to agents, asides | `runtime/doing/hosting.py` |
| what a frontend does in a run's environments: files, terminals, git | `runtime/doing/desk.py`, `runtime/doing/gitdesk.py` |
| a slash command, a key, a menu of the terminal interface | `tui/` |
| a view of the web page, or what its server answers | `web/` |
| a method the daemon serves | `daemon/api/` |
| a carrier between a client and a daemon | `reach/` |
| the daemons a frontend may switch between, and reaching one | `reach/daemons.py` |
| a command | `cli/` |
| the desktop app's window, pipes, installer or updater | `packages/hmz-desktop/src-tauri/` |

## Adding a backend

A backend is one coding agent CLI Humanize drives, and every one is a harness driver
([Harness drivers](../builder/harness-drivers.md)). A CLI that speaks the Agent Client Protocol
needs no code: it is added from the Accounts page of the settings. A driver of somebody else's
needs no change to hmz: it is installed with `hmz driver harness install`. One shipped with hmz
is such a package under `harnessdrivers/builtin/<pkg>/`, `<pkg>` its id with `-` written `_`,
found as `builtin`:

1. **The package.** Its `hmz.toml` -- id, product name, aliases, `agent-mixins`, `reflective`,
   `environment`, and an `order` in tens among the others -- and `<pkg>_driver.py`, whose
   object has a `Profile`, an agent subclassing `CommandSessionBase` when a turn is one run of
   a command or `StreamSessionBase` when it is one long-lived process, and its config. Then
   each capability it has, each one method answering a record: `CanListModels` to ask which
   models it runs, `CanReadTraces` to read its logs into a trace, `CanTally` to count what a
   run spends as it goes, `CanAdopt`, `CanMirror`, `CanHarnessFlows`, `CanInstall`,
   `CanAccount`, `CanListSkills`. It imports `hmz.harnessdrivers`, `hmz.harnessdrivers.engine`
   `hmz.places` and the rest), and nothing else of hmz's. What it needs of this Python is
   hmz's extra of its id, `hmz[<id>]` in `packages/hmz/pyproject.toml` and `packages/hmz-daemon/pyproject.toml`.
2. **Offer it to flows.** A constant of `HarnessKind` in `model/kinds.py`, and a protocol
   carrying exactly the mixins its `agent-mixins` names and a row of `HARNESS_AGENTS`, in
   `flows/agents.py`; export the protocol from `flows/__init__.py` and state both in
   `protocol/flow/`. `tests/integration/test_agents_harness_driver.py` holds the two to the
   driver.
3. **Declare what it does.** Every file, variable, program and host it touches, in
   `protocol/harnessdriver/effects.yaml`, each line saying it is used by hmz's built-in `<id>`
   driver.
4. **Test it.** Unit tests of what it does alone in `packages/hmz-daemon/tests/unit/harnessdrivers/`, other
   hmz packages mocked. A fake of the CLI, its flags read off the real `--help`, and
   `packages/hmz-daemon/tests/integration/test_agents_<name>.py` driving it. Its cheapest model in `CHEAPEST`
   in `tests/e2e/test_harness_task.py`.
5. **Say so** in the docs pages that list the backends.

```sh
uv run pytest packages/hmz-daemon/tests/unit/harnessdrivers tests/integration/test_agents_harness_driver.py \
    packages/hmz-daemon/tests/integration/test_agents_<name>.py tests/integration/test_core_layering.py
uv run pytest -n0 tests/e2e/test_harness_task.py -k <name>   # real tokens
```

## Adding an env driver

An env driver is a kind of machine an environment is brought up on, and needs no change to hmz
at all: it is a package written against `hmz.envdrivers` and installed with
`hmz driver env install` ([Env drivers](../builder/env-drivers.md)). One shipped with hmz is such a
package under `envdrivers/builtin/<module>/`, found as `builtin`:

1. **The package.** Its `hmz.toml` and module in `envdrivers/builtin/<module>/`, its
   `[driver] object` naming the module whole, as one of `hmz.envdrivers.builtin`'s, as a
   harness driver shipped with hmz does.
2. **A typed role**, where flows should be able to ask for it alone: a `DriverEnv` subclass
   setting `driver` to its id and a `DriverEnvPool[E]` for its pool in `flows/envs.py`,
   exported from `flows/__init__.py` and stated in `protocol/flow/`.
3. **Test it.** Unit tests in `packages/hmz-daemon/tests/unit/envdrivers/` with its platform's commands
   mocked; `packages/hmz-daemon/tests/integration/test_anchor_*.py` against a fake of the platform; an
   `tests/e2e/test_machines_<id>.py` on the real one.
4. **Say so** in the docs pages that list the drivers: [Environments and
   runtimes](../reference/environments.md#drivers) and the user guide's
   [Environments](../user/environments.md).

## Adding a command

1. A module under `packages/hmz-cli/src/hmz/cli/` if it takes a parser of its own, and a thin
   wrapper in `cli/__init__.py` (or a `hmz.commands` entry point in an optional package).
2. An entry in `COMMANDS` there.
3. Its output through `cli/output.py` where it has a `--json`.
4. A terse help: every flag's help, summary, description and epilog is thirty words or fewer.
   A unit test in `packages/hmz-cli/tests/unit/` fails on anything longer.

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
  `i18n.js` fetches English and the page's language as it loads; the command line, daemon, and
  terminal interface each carry their own private i18n JSON catalogs (`_internal/words`), and
  `tests/integration/test_core_words.py` holds them to the page's calls. Names stay
  in Latin script: Humanize, Ai-chan, Nous, Epic, Flow, Flowverse, Harness, Daemon, Exomyth,
  Agent, Worktree, and every harness and model. `packages/hmz-web/tests/i18n.test.mjs` holds
  the catalogs to the source.
- **Third-party code.** `packages/hmz-web/package.json` pins it, in the workspace's one
  `pnpm-lock.yaml`, and `packages/hmz-web/vendor/` bundles it with esbuild into
  `packages/hmz-web/src/hmz/web/static/vendor/`, which is committed; the page imports it from `/vendor/`
  only. After changing a version, run `pnpm install && pnpm build` in `packages/hmz-web/` and
  commit what it wrote.
  CI's `vendor` job fails when the committed files differ. So Dependabot proposes no version
  update for these packages, only security updates, which need that rebuild on their branch.
- **Tests.** `node --test 'packages/hmz-web/tests/*.test.mjs'` for the page modules,
  `node --test 'packages/hmz-sdk-javascript/tests/*.test.mjs'` for `@humanfia/hmz-sdk`, and `tests/e2e/web/`
  for the page in real browsers. A test imports `./files.mjs` before anything else, so that
  `fetch` reads the page's own files from disk as `i18n.js` fetches its catalogs.
