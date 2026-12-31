---
title: settings.toml
description: Look up every key of settings.toml, with its type, its default and what it does.
---

# settings.toml

Humanize stores its settings in `~/.config/hmz/settings.toml`: `settings.toml` under `$XDG_CONFIG_HOME/hmz`, or `~/.config/hmz` if `XDG_CONFIG_HOME` is unset. The interfaces write most keys for you; see [Settings](../user/settings.md).

## File rules

| Rule | What happens |
| --- | --- |
| Created | Created on the first write with mode `0600`. Existing files keep their mode. |
| Missing, unreadable, or invalid TOML | Read as empty. It never stops `hmz` from starting. |
| Wrong value type | Read as absent, so the default applies. |
| No null | TOML has no null: a key with no value is left out. A change that clears a key removes it. |
| Unlisted keys | Preserved at the top level and inside workspace entries. |
| Writing | One change per write. The writer locks `.settings.toml.lock`, re-reads the file, applies its change, writes a new file, and renames it into place. Concurrent changes are preserved, and so are comments beside keys the change leaves alone. |
| Exists but unreadable or invalid TOML | Never overwritten. A change is refused with `<path> cannot be read: correct or remove it` until you do. |
| `settings.yaml` from an earlier release | `hmz migrate` can convert it to `settings.toml` with mode `0600` and drop YAML nulls. The YAML file stays until you separately approve cleanup. An existing TOML file takes precedence. |
| Failed write | The change is refused with an error naming the file, and does not take effect. |
| Secrets | Account credentials are never stored here: accounts appear only as names after `@` and live elsewhere in the home; see [Files on disk](files.md). The file does hold the `secret` of each entry in `daemons` and each TURN `credential` in `ice_servers`. The secrets this machine's daemon accepts are not here: they are in `secrets.json`. |

A writer waits up to 30 seconds for the lock, then writes without it.

## Example

```toml
enable_sentry = false
details = true
harness_sessions = true
listen = ["tcp://0.0.0.0:41817", "p2p"]
spelling = 2

[workspaces."/home/alex/shop"]
flow = "rlar"
chat = { agent = "claude/claude-opus-5:high" }

[workspaces."/home/alex/shop".flows.rlar]
agents = { actor = "claude/claude-opus-5:high", reviewer = "codex@work/gpt-5.6-sol:high" }
envs = { box = "ssh@gpu-box/home/alex/shop" }
params = { rounds = 5 }
budget = { duration = "PT6H", cost = 20.0, graceful = true }
profile_flow = true
backup = ["lab"]

[chat]
prefer = "native"

[notifications]
kinds = { done = true, failed = true, stopped = true, asked = true, listening = false }
system = true

[[daemons]]
name = "lab"
routes = ["ssh://lab"]

[[daemons]]
name = "studio"
routes = ["tcp://studio.example.com:41817", "p2p"]
secret = "abcd-efgh-ijkl-mnop-qrst-uvwx-yz23-4567"

[[ice_servers]]
urls = "stun:stun.example.org:3478"

[sandbox]
backend = "auto"
native = ["codex"]

[envs]
paired_terminals = false

[nous."claude@work/claude-opus-5"]
tries = 3
policy = "exponential"
timeout = 600.0
then = ["codex/gpt-5.6-sol"]

[nous.smart.graph]
start = "pool"

[nous.smart.graph.nodes.pool]
balance = "least-busy"
among = { "claude@work/claude-opus-5" = 1, "claude@team/claude-opus-5" = 2 }
next = "cheap"

[nous.smart.graph.nodes.cheap]
use = "codex/gpt-5.6-sol"

[clis]
my-agent = ["my-agent", "--acp"]

[machines.ssh]
gpu-box = { host = "10.0.0.2", user = "alex" }

[machines.slurm]
hpc = { partition = "batch", time = "04:00:00", max_jobs = 8 }

[backup]
defaults = ["lab"]

[[backup.targets]]
name = "lab"
url = "git@github.com:alex/epics.git"
branch = "main"
policies = ["session", "end"]
every = 30
```

## Machine keys

Every top-level key except `workspaces` applies to the whole machine.

| Key | Type | Default | Meaning |
| --- | --- | --- | --- |
| `enable_sentry` | boolean | absent (unasked) | Send error reports. The terminal interface asks on first start. No environment variable overrides it. See [Report a problem](../user/reporting.md). |
| `details` | boolean | `false` | Show every tool call and thinking step of a turn, not only responses. Only `true` enables it. |
| `harness_sessions` | boolean | `false` | Include standalone coding CLI sessions in a folder's chat list. Only `true` enables it. See [Continue sessions from other CLIs](../user/harness-sessions.md). |
| `every_epic` | boolean | `false` | Make `/epics` in the terminal list epics from the whole machine, not only the current folder. Only `true` enables it. |
| `ai_chan` | string | `""` | Nous used for the last Ai-chan conversation: a nous name or `<harness>[@<account>]/<model>[:<effort>]`. Written by the daemon; new conversations start with it. See [Ai-chan](../user/ai-chan.md). |
| `chat.prefer` | `native` or `flow` | `native` | Meaning of `$<name>` in a chat when it matches both a harness skill and a flow. Other values read as `native`. A chat's own choice overrides this. See [Commands, skills and files in a chat](../user/chat-input.md). |
| `chat.titles` | boolean | `true` | `false`: a new chat keeps the first line of its first message as its title, and its agent is not asked for a short one. Edited by hand only. |
| `notifications` | mapping | all enabled | Notices shown by the terminal interface. See [`notifications`](#notifications). |
| `tui` | mapping | defaults | Theme, appearance and language of the terminal interface. See [`tui`](#tui). |
| `daemons` | list | `[]` | Remote daemons reachable by the terminal interface, `hmz run`, and the SDK. See [`daemons`](#daemons). |
| `listen` | list of strings | `[]` | Listeners `hmz-daemon serve` opens for this machine's daemon. See [`listen`](#listen). |
| `ice_servers` | list | `[]` | STUN and TURN servers both ends of a `p2p` route use, on top of a built-in STUN list. See [`ice_servers`](#ice-servers). |
| `sandbox` | mapping | see below | How this machine enforces agent permissions. Edited by hand only. See [`sandbox`](#sandbox). |
| `envs.paired_terminals` | boolean | `false` | When `true`, lets a session authenticated by a secret (over `tcp` or `p2p`) open and type into an environment terminal. Local, SSH and WSL sessions always may. Edited by hand only. See [Files, changes and terminal](../user/environment-panels.md). |
| `nous` | mapping | `{}` | Retries, fallback, and virtual nous. See [`nous`](#nous). |
| `clis` | mapping | `{}` | Custom coding CLIs. See [`clis`](#clis). |
| `machines` | mapping | `{}` | Saved machines where environments run. See [`machines`](#machines). |
| `runtimes` | mapping | `{}` | What `machines` was called before. Its entries are read where `machines` has none of the name, and move there with the next change of a machine. |
| `backup` | mapping | no targets | Git repositories where epics are backed up. See [`backup`](#backup). |
| `releases` | string or `false` | `"https://pypi.org/pypi/hmz/json"` | Where Humanize checks for its newest release, at most once every 24 hours: a URL (holding `://`) or a file path. `false` or `""` stops the check. Edited by hand only. |
| `prices` | string or `false` | `"https://openllmprices.com/data/prices.json"` | Where the price list behind [cost](../user/usage.md) and money [budgets](../user/budgets.md) comes from, fetched at most once every 24 hours: a URL or a file path. `false` or `""` stops fetching. Edited by hand only. |
| `strict_cost_caps` | boolean or `"accounted"` | `false` | `true`: a cost limit Humanize cannot hold refuses the epic instead of being warned of. `"accounted"`: the same, and a cost limit also holds spending that is accounted rather than exact, such as a Codex agent's through a custom provider ([Accounted Codex turns](../user/budgets.md#accounted-codex)). Any other value is held as `true`, with a warning. Each run reads it once, as it is checked or starts. See [Strict cost caps](../user/budgets.md#strict). Edited by hand only. |
| `scan_harnesses` | boolean | `true` | `false`: the daemon does not ask installed harnesses for their models as it starts; models appear only when you scan. Edited by hand only. |
| `sessions_in_epic` | boolean | `true` | `false`: each harness keeps its sessions in its own home, and Humanize keeps none inside the epic. Edited by hand only. |
| `watchdog` | number of seconds | absent: `900`; `360` for `dsh` | How long a turn may stay silent before the watchdog acts, for every harness. `0` or less turns the watchdog off. A value that is not a number is ignored. Edited by hand only. |
| `name` | string | your login name, else `somebody` | The name an interface attaches to a daemon under, as `<name>@<kind>`. Edited by hand only. |
| `ssh_reuse` | boolean | `true` | With `false`, each SSH command opens its own connection, even if the target or SSH config specifies a control socket. With `true`, Humanize honors the host’s configured `ControlPath` and otherwise supplies a private socket with `ControlMaster=auto` and `ControlPersist=120`. Target options take precedence. An explicit target `ControlPath` (including `none`) or `ControlMaster=no` or `false` suppresses the private socket. Edited by hand only. |
| `coganchor` | string | the one of this release | Path of a `coganchor` to run on this machine in place of the one of this release. Other machines still get the builds of this release. Ignored when it names no file. Edited by hand only. |
| `connector` | string | the one of its own version, among [the programs](../user/install.md#programs) or on `PATH` | Path of the `hmz-connector` program to run. Ignored when it names no file. Edited by hand only. See [Install the connector](../user/install.md#install-the-connector). |
| `spelling` | integer | absent | Format version for environment specs in this file. A file without it, or with any other value, has its environment specs read in the current spelling, and the next write writes them so and sets it to `2`. Do not edit. |

Set **Details**, **Harness sessions**, and **Error reports** in **Settings > General** in the app, or with `/settings general` in the terminal.

Two legacy keys are still recognized: `fallbacks` is read as `nous` entries and removed on the next `nous` write, and `btw` is ignored.

### `notifications` {#notifications}

Set terminal notifications with `/settings notifications`. Only the terminal interface reads this key; the app and browser page store their own choices in the browser.

| Key | Type | Default | Meaning |
| --- | --- | --- | --- |
| `kinds.done` | boolean | `true` | Notify when an epic finishes, or a chat turn does. |
| `kinds.failed` | boolean | `true` | Notify when an epic fails, runs out of budget, or is refused at start. |
| `kinds.stopped` | boolean | `true` | Notify when an epic is stopped. |
| `kinds.asked` | boolean | `true` | Notify when a flow asks a question. |
| `kinds.listening` | boolean | `true` | Notify when a flow waits for what you say next. |
| `system` | boolean | `true` | Also show operating system notifications. |

Only `false` disables a notice. See [Notifications](../user/notifications.md).

### `tui` {#tui}

Set these with `/settings themes` and `/settings language`. Only the terminal interface reads this key; the app and browser page store their own choices in the browser.

| Key | Type | Default | Meaning |
| --- | --- | --- | --- |
| `theme` | string | `humanize` | The preset in use, by its key: `humanize`, `temperate-gold`, `concordant-scarlet`, `restrained-crimson`, `critical-teal`, `desirous-indigo`, `peaceful-lilac`, `hateful-silver`, `devoted-pink`, `self-negating-plum`, `dominant-azure`, `surviving-jade` or `lamenting-orchid`. |
| `appearance` | string | `auto` | Which side is drawn: `auto`, `light`, `dark`, or `terminal` for the terminal's own colours. |
| `language` | string | `""` | `en`, `zh-Hans` or `zh-Hant`; empty follows `LC_ALL`, `LC_MESSAGES` or `LANG`. |

Any other value reads as the default. `TEXTUAL_THEME` and `NO_COLOR` override `theme` and `appearance`. See [Themes and language](../user/themes.md).

### `daemons` {#daemons}

Add remote daemons with `/settings daemons` or `hmz remote add`. The app and browser page keep their own lists. See [Connect to other machines](../user/daemons.md).

| Key | Type | Meaning |
| --- | --- | --- |
| `name` | string | Daemon name. Starts with a letter or digit, followed by letters, digits, `.`, `_`, or `-`. Cannot be `local`. Must be unique. |
| `routes` | list of strings | Routes tried in order (at least one). See [Daemon and wire](daemon.md). |
| `secret` | string | The [named secret](daemon.md#named-secrets) that daemon made for this machine. Needed for `tcp` and `p2p` routes; absent when every route is trusted. |

Entries with unknown keys, invalid values, or duplicate names are ignored and removed on the next write. The local daemon is never listed. Entries an earlier release wrote in its ssh form (with the keys `host`, `user`, `port`, `identity_file`, `proxy_jump`, `options`, `alias` and `config`) are still read, and rewritten in this form on the next write. Entries v0.3.0 wrote are read as follows, and rewritten on the next write: `stdio:ssh://…` becomes `ssh://…`, `stdio:wsl…` becomes `wsl…`, `stdio:local` becomes `unix:`, `tcp` routes are kept but need a `secret`, `ws`, `wss`, `easytier`, `relay` and `webrtc` routes are dropped, and so is `id`. An entry left with no route is dropped.

### `listen` {#listen}

Each item is a listener spec, which the network connector of `hmz-daemon serve`, or of the service `hmz-daemon service install` writes, opens for this machine's daemon, beside those its `--listen` flags name. A daemon started on demand opens none. With the setting empty and no `--listen`, the daemon is reached only on its local socket.

| Spec | Listener |
| --- | --- |
| `tcp://<address>:<port>` | TCP, under TLS with a secret |
| `p2p` | The signalling rooms of every secret |

Port `0` selects any free port. A listener needs the [`hmz-connector`](../user/install.md#install-the-connector) program, and invalid specs are skipped. `hmz-daemon serve` reads the setting as it starts. A listener opens only while the daemon has at least one secret; make one with `hmz secret create <name>`. Of a `listen` v0.3.0 wrote, only the `tcp` items are kept. See [The daemon](../user/daemon.md).

### `ice_servers` {#ice-servers}

A list of ICE server entries for `p2p` routes, used on top of a built-in list of public STUN servers. See [Daemon and wire](daemon.md#p2p).

| Key | Type | Meaning |
| --- | --- | --- |
| `urls` | string or list of strings | One or more `stun:`, `turn:`, or `turns:` URLs. |
| `username` | string | TURN server username. |
| `credential` | string | TURN server credential. |

### `sandbox` {#sandbox}

Humanize never writes this key. See [The sandbox](../user/sandbox.md).

| Key | Type | Default | Meaning |
| --- | --- | --- | --- |
| `backend` | `auto`, `landlock` or `bwrap` | `auto` | Linux sandbox backend: Landlock or bubblewrap. Other values read as `auto`. |
| `native` | list of strings | `[]` | Harnesses that use their own sandbox instead. Only `codex` is honored. |

## `workspaces`

Maps a folder's resolved absolute path (symlinks resolved) to its saved setup.

| Key | Type | Default | Meaning |
| --- | --- | --- | --- |
| `flow` | string | absent | Last flow set up in this folder. |
| `chat.agent` | string | absent | Default agent for new chats here, as `<harness>[@<account>]/<model>[:<effort>]`. Updated when you start a chat in the app or terminal, or change a chat's agent. `hmz chat start` uses it when `-a` is omitted, and updates it only with `--remember`. |
| `flows` | mapping | absent | Per-flow setups, keyed by flow name (such as `rlar` or `@local/twice`). |

An entry may be empty: the browser page writes an empty entry when you open a folder by path, and lists every folder present here. Use **Forget** on the **Setup** page of the folder's **Workspace settings** or `/settings workspace` to remove the entry.

### Flow setup entry

Located under `workspaces.<path>.flows.<flow>`.

| Key | Type | Meaning | If invalid |
| --- | --- | --- | --- |
| `agents` | mapping of role to string | Agent per role, formatted like `-a` after `<role>=`. | One invalid value makes all of `agents` absent. |
| `envs` | mapping of role to string | Environment per role, formatted like `-e` after `<role>=`. | One non-string value makes all of `envs` absent. |
| `params` | mapping | Flow parameters. | Validated against the flow's parameters. Validation failure marks the flow as not set up. |
| `budget` | mapping | `duration` (ISO 8601), `cost` (number or `"Infinity"`), `output_tokens` (integer), each left out for no limit, and `graceful` (boolean, or a boolean per limit). | Absent. |
| `profile_flow` | boolean | Profile the flow's own Python code. Written only as `true`. | Off. |
| `profile_environment` | boolean | Profile programs started by agents. Written only as `true`. | Off. |
| `backup` | list of strings | Backup target names for epics of this flow. `[]` means no target. | Absent or non-list uses the default targets. |

Saving a flow setup updates `flow` and replaces that flow's entry, carrying over any omitted keys from the existing file.

A client of the daemon reads one entry with `settings.get`, given the workspace and the flow by the exact key it is kept under, which answers it as `remembered` without finding or loading the flow. A flow on offer is set up with `flows.setup`, which checks it against what it declares; a flow given by its path or a repository ref, which nothing offers, is set up with `settings.set`, given the workspace, the flow and `remembered`, which checks each agent, the budget and each backup target's name.

The app and terminal interface read these entries to configure epics. In the terminal, a flow starts without prompting only when its entry is complete: agent roles match the flow, all required environment roles are set, parameters validate, and a budget is present. `hmz run` and the SDK ignore `workspaces`.

See [Start an epic](../user/epics.md), [Budgets](../user/budgets.md), and [Trace a run with Exomyth](../user/tracing.md).

## `nous`

Maps a nous name to retry and fallback rules. A name is either a concrete nous (`<harness>[@<account>]/<model>[:<effort>]`) or a virtual nous matching `[A-Za-z][A-Za-z0-9_.-]*` that is not a harness name. See [Nous: models, retries and fallback](../user/nous.md).

| Key | Type | Default | Meaning |
| --- | --- | --- | --- |
| `tries` | integer, 0 or more | `0` | Retries at this nous before falling back to `then`. |
| `policy` | string | `exponential-jitter` | Wait policy between tries: `none`, `constant`, `linear`, `exponential`, `exponential-jitter`, or `fibonacci`. |
| `timeout` | number of seconds | `0` | Maximum retry duration. `0` means no limit. |
| `graph` | graph | absent | Target graph for a virtual nous. Required for virtual nous; forbidden on concrete nous. |
| `then` | graph | absent | Fallback graph after all tries fail. |

A graph takes one of three forms:

| Form | Meaning |
| --- | --- |
| a string | A single nous. |
| a list of strings | Nous tried in order as each previous one fails. |
| a mapping with `start` and `nodes` | `nodes` maps node IDs to nodes; `start` is the initial node ID. |

Each node is either a use node or a balance node, plus routing edges:

| Key | Type | Meaning |
| --- | --- | --- |
| `use` | string | Use node: routes the turn to this nous. |
| `balance` | string | Balance node strategy: `shuffle`, `round-robin`, `least-busy`, `latency`, `usage`, or `cost`. |
| `among` | mapping of nous to integer | Candidate nous for a balance node, mapped to weights of 1 or more. |
| `spread` | integer, 0 or more | How many candidates a balance node tries before it fails. Default `0`: all of them. Candidates skipped before running (for example, an unavailable harness or setting) do not count against `spread`. |
| `on` | mapping | Edges mapping a fault class (or `*` for any other failure) to the next node ID. |
| `next` | string | Shorthand for `on` with only `*`. |

See [Agents and harnesses](agents.md) for fault classes.

A virtual nous may name other virtual nous at most 32 levels deep. A walk that goes deeper, re-enters a name, or reaches a virtual nous with no entry fails at that point with the fault `missing`, which follows the node's `missing` or `*` edge.

A flow run reads `nous` once, as it starts, and walks every turn of every agent through that reading, retries included, until it ends. A change saved while it runs applies to the next run, a resumed run included. A chat reads `nous` again at each turn.

An entry is ignored if its name is invalid, its graph is invalid, a concrete nous defines `graph`, a virtual nous omits `graph`, or a concrete nous has `tries` set to `0` and no `then`. Negative or non-numeric `tries` and `timeout` values read as `0`. Unknown `policy` values read as `exponential-jitter`.

## `clis`

Maps a custom coding CLI name to the command that starts it. The CLI must speak the Agent Client Protocol. See [Gateways, LiteLLM and custom CLIs](../user/gateways.md).

A value is either a command (list of strings) or a mapping:

| Key | Type | Meaning |
| --- | --- | --- |
| `command` | list of strings | Non-empty command that starts the CLI. |
| `hosts` | list of strings | Hosts the CLI may reach when a flow blocks network access: hostname, `name:port`, `*.suffix`, IP address, or URL (host part kept). Edited by hand. |
| `state` | list of strings | Extra writable paths for the CLI. Edited by hand. |

Editing a CLI in the interfaces preserves `hosts` and `state`.

Humanize fixes two kinds of mistakes in it: a key one typo away from `command`, `hosts` or `state` (such as `host`) is renamed, and a `hosts` or `state` written as one string becomes a list of that string. Reading the file never changes it: an entry is read fixed, and the next write of the file, of any setting, writes it fixed and logs each fix. Any other mistake is not fixed: a command that is not a non-empty list (a command written as one string included), an unknown key, or a `hosts` or `state` that is not a list. That entry is ignored and logged as an error, and naming that CLI, as in `-a my-agent/MODEL`, fails with an error that names the file and the mistake.

## `machines`

Saved machines under `machines.<driver>.<name>`, which earlier releases kept under `runtimes`. An earlier release reads only `runtimes`, so it does not see the machines once they have moved. `<driver>` is the id of any env driver but `local`: Humanize's own `ssh`, `docker`, `swarm`, `apple-container` and `slurm`, or one installed as a package. Every driver's runtimes are the same table: the fields of the driver's own `Config`, plus Humanize's `workdir`, `fallback` and `auto`. The driver's `Config` checks its fields, through the host the driver runs in, when a runtime is written, checked or used. `hmz machine drivers` and the daemon's `machines.drivers` give each driver's fields as a JSON Schema. A driver's runtimes are kept, never used, while it is not installed. `<name>` starts with a letter or digit, followed by letters, digits, `.`, `_`, or `-`. An entry that is not a table, or whose `workdir` or `fallback` is invalid, is ignored. The fields `harness` and `affinity`, which earlier releases saved, are ignored if present and dropped on the next write. See [Runtimes: servers, containers and clusters](../user/runtimes.md) and [Environments and runtimes](environments.md).

Every runtime has these fields:

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `workdir` | string | `""` | Default working directory when the environment spec omits one: empty, `~`, absolute path, or starting with `~/`. |
| `fallback` | list of strings | `[]` | Runtimes tried in order if this runtime cannot host an environment, each as `<driver>:<name>`, `<driver>` any env driver's id; one of a driver not installed is skipped. |
| `auto` | boolean | `false` | Whether the machine may be picked where a flow's role or `--flow-env` names none. |

The rest are the driver's. Humanize's own drivers take the fields below, and also keep `made`: `typed`, or `imported` for SSH runtimes read from an SSH config. Limit fields (`cpus`, `memory`, and every `max_` field) default to `0` (no limit). `memory` and `gpu_memory` are in bytes.

### `ssh`

Requires `host` or `alias`.

| Field | Type | Default |
| --- | --- | --- |
| `host`, `user`, `alias` | string | `""` |
| `port` | integer, 0 to 65535 | `0` (uses SSH config port) |
| `identity_file`, `proxy_jump` | string | `""` |
| `config` | string | `""` (custom SSH config file) |
| `options` | mapping of string to string | `{}` (SSH keywords except `HostName`, `User`, `Port`, `IdentityFile`, and `ProxyJump`) |
| `path` | list of strings | `[]` (extra `PATH` directories for native CLIs, each absolute or `~`/`~/...` without `:`) |

### `docker`

| Field | Type | Default |
| --- | --- | --- |
| `endpoint` | string | `local`. Also accepts `unix://<path>`, `tcp://<host>:<port>`, `ssh://[<user>@]<host>[:<port>]`, `ssh:<name>`, or `context:<name>`. |
| `tls_dir` | string | `""`. For `tcp://` endpoints: directory containing `ca.pem`, `cert.pem`, and `key.pem`. |
| `container` | string | `""`. A running container that every environment works in. With it, the image and limit fields must stay empty. |
| `exec_user` | string | `""`. Format: `<uid>[:<gid>]`. |
| `exec_env` | list of strings | `[]`. Format: `<NAME>=<value>`. |
| `exec_wrapper` | list of strings | `[]`. Wrapper command prefix for all executed commands. |
| `image`, `runtime`, `name_prefix` | string | `""` |
| `run_args`, `gpus` | list of strings | `[]` |
| `cpus` | number | `0` |
| `memory`, `gpu_memory`, `max_containers` | integer | `0` |

### `swarm`

| Field | Type | Default |
| --- | --- | --- |
| `endpoint` | string | `local`. Swarm manager endpoint, formatted like `docker`. |
| `tls_dir`, `image`, `name_prefix`, `gpu_resource` | string | `""` |
| `run_args` | list of strings | `[]` |
| `constraints` | list of strings | `[]`. Format: `<attribute>==<value>` or `<attribute>!=<value>`. |
| `nodes` | mapping of string to string | `{}`. Maps node hostnames to a saved SSH runtime name or `[<user>@]<host>[:<port>]`. |
| `cpus` | number | `0` |
| `memory`, `max_tasks` | integer | `0` |

### `apple-container`

| Field | Type | Default |
| --- | --- | --- |
| `image` | string | `""` |
| `run_args` | list of strings | `[]` |
| `cpus` | number | `0` |
| `memory`, `max_containers` | integer | `0` |

### `slurm`

| Field | Type | Default |
| --- | --- | --- |
| `partition`, `account`, `qos`, `constraint` | string | `""` |
| `time` | string | `""`. Minutes, `MM:SS`, `HH:MM:SS`, `D-HH[:MM[:SS]]`, `UNLIMITED`, or `INFINITE`. |
| `via` | `srun` or `tcp` | `srun`. Accepted and ignored. |
| `python` | string | `""`. Accepted and ignored. |
| `run_args` | list of strings | `[]` |
| `cpus` | number | `0` |
| `memory`, `max_jobs` | integer | `0` |
| `max_wait` | integer, seconds | `0` |

## `backup`

Git repositories for epic backups, read whenever an epic starts. See [Back up to git](../user/backups.md).

| Key | Type | Default | Meaning |
| --- | --- | --- | --- |
| `targets[].name` | string | required | Target name referenced by `defaults` and flow `backup` lists. Starts with a letter or digit, then letters, digits, `-`, or `_` (max 32 characters, unique). |
| `targets[].url` | string | required | Git push URL, using this machine's SSH key or credential helper: an `https://`, `ssh://` or `file://` URL, `<user>@<host>:<path>`, or a path. A backup to a URL of any other scheme fails. |
| `targets[].branch` | string | `main` | Target branch for epic commits. |
| `targets[].policies` | list of `session`, `interval`, `end` | `[]` | Automatic backup triggers: on session close, at regular intervals, or when the epic ends. `[]` means manual backup only. |
| `targets[].every` | integer, 1 or more | `30` | Minutes between `interval` backups. |
| `defaults` | list of strings | `[]` | Default targets used when an epic starts without an explicit backup list. |

Invalid targets and duplicate target names are skipped. Default entries that do not match a valid target are dropped.

## Related

- [Environment variables](environment.md): environment variables read by `hmz`.
- [Files on disk](files.md): all other files in the Humanize home directory.
