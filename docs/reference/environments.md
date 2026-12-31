---
title: Environments and runtimes
description: Look up how to spell an environment for -e, every field of a saved runtime, the target spellings, and the environment mixins a flow can declare.
---

# Environments and runtimes

An environment is a working directory on a machine. Use this page to look up environment specs, saved runtime fields, target spellings, and flow mixins. For guides, see [Environments](../user/environments.md), [Runtimes](../user/runtimes.md), and [Environment roles](../builder/environments.md).

## Environment spec

Pass one spec per environment role to `hmz run -e`. Repeat the flag or separate specs with commas.

```text
ROLE=DRIVER[@PROVIDER][/WORKDIR]
```

![The parts of an environment spec: role, driver, optional provider, optional workdir](/diagrams/reference-environments-1.svg)

| Part | Rule |
| --- | --- |
| `ROLE` | A Python identifier. The name of a role in the flow's `EnvCollection`. Once per run. |
| `DRIVER` | One of `local`, `ssh`, `docker`, `swarm`, `apple-container`, `slurm`. |
| `@PROVIDER` | The name of a saved runtime of that driver. Or, for a driver whose package says what it takes (`[driver] address` in its `hmz.toml`), a machine that is not saved, in brackets: for `ssh`, `[USER@]HOST[:PORT]` or an ssh config alias. Left off, it is this machine. `local` takes none. `ssh` always needs one. |
| `/WORKDIR` | Starts at the first `/` after the provider. Absolute, or `/~/...` for a directory under the home. May be left off only for a runtime saved with a `workdir`. |

Pass the same spec without `ROLE=` to `hmz chat start -e` and `hmz chat move`, to `env` in `chat.start` and `chat.move`, and to each value of the `envs` map when an epic starts.

```sh
hmz run -f FLOW -e repo=ssh@build-box/home/alex/shop "add a discount code to checkout"
hmz run -f FLOW -e repo=ssh@build-box -e scratch=local/tmp/scratch "add a discount code to checkout"
hmz run -f FLOW -e repo=docker/srv/shop,far=ssh@[alex@far.host:2222]/srv/shop "add a discount code to checkout"
hmz chat start -e ssh@build-box/~/shop "what does checkout do?"
```

| Spec | Where the role works |
| --- | --- |
| `local/srv/shop` | `/srv/shop` on this machine. |
| `local/~/shop` | `shop` under your home on this machine. |
| `ssh@build-box/home/alex/shop` | That directory on the ssh host saved as `build-box`. |
| `ssh@build-box/~/shop` | `shop` under the login's home on that host. |
| `ssh@build-box` | The workdir `build-box` was saved with. |
| `ssh@[alex@far.host:2222]/srv/shop` | A host that is not saved. |
| `docker/srv/shop` | A container on docker's default here, with `/srv/shop` of this machine mounted. |
| `docker@box/srv/shop` | A container on the docker runtime saved as `box`. |
| `swarm/srv/shop` | A service on the swarm this machine manages. |
| `swarm@cluster/srv/shop` | A service on the swarm saved as `cluster`. |
| `apple-container/Users/alex/shop` | An Apple container on this Mac. |
| `apple-container@mac/Users/alex/shop` | One out of what the runtime saved as `mac` may hand out. |
| `slurm/lustre/alex/shop` | A job on the cluster this machine submits to, with the cluster's defaults. |
| `slurm@hpc/lustre/alex/shop` | A job asked for as the runtime saved as `hpc` says. |

The driver is any there is: the six above, and any other one installed as a package (see `hmz driver env`), named by its `id`. One there is none of is refused, listing those there are. Without `@<runtime>`, a driver means this machine only where its package says `here-default = true` (`local`, `docker`, `swarm`, `apple-container` and `slurm` do); any other one needs a runtime saved for it. `local` takes no runtime at all.

Invalid specs stop `hmz run` with exit status 2 and a message that says what is wrong. Deprecated spellings fail the same way, with the current spelling in the message: `local@/x`, `docker@local/x`, and an unsaved ssh host written without brackets.

A `LocalEnv` role given no `-e` works where the flow runs: the directory where the run started, or the environment `--flow-env` names. Given one, it works there, held to what it declares as any other role is, and nothing else of the flow moves. A run picked up with `--resume` takes the `-e` of its own line, not those of the run it goes on from. A role declared `X | None = None` (or `NotRequired`) may be left without one.

### Driver-typed roles

A role typed as one driver's own environment type -- a `DriverEnv` subclass whose `driver` names it -- takes only that driver: another driver on `-e` is refused before the run starts, a saved runtime's `fallback` list skips runtimes of other drivers, and a calling flow passing another driver's environment raises `CapabilityMissing`. Each type already includes what every machine provides: `ShellEnvMixin`, `FilesEnvMixin`, `TemporaryClonedDirEnvMixin` and `ScratchDirEnvMixin` (with `SubdirEnvMixin`). The container types also include `ImageEnvMixin`.

| Type | Driver | Pool type |
| --- | --- | --- |
| `LocalEnv` | Any: where the flow runs, or what `-e` names | — |
| `SshEnv` | `ssh` | `SshEnvPool[E]` |
| `DockerEnv` | `docker` | `DockerEnvPool[E]` |
| `SwarmEnv` | `swarm` | `SwarmEnvPool[E]` |
| `AppleContainerEnv` | `apple-container` | `AppleContainerEnvPool[E]` |
| `SlurmEnv` | `slurm` | `SlurmEnvPool[E]` |

A role may be declared only with the machine mixins its driver serves, as its package's `env-mixins` lists them (`cpu`, `memory`, `gpu`, `image`): `AppleContainerEnv` cannot declare `GPUEnvMixin`. Humanize's own other drivers serve all four; an image on a machine that is no container is ignored. A pool type binds its pool, and its `E`, to its driver; each includes the CPU, memory and (except `AppleContainerEnvPool`) GPU pool caps. A driver whose package says `pool = "none"`, as `local`, fills no pool, and one saying `compute`, as `apple-container`, none deriving from `GPUEnvPoolMixin`.

Any other driver installed is typed the same way, by subclassing `DriverEnv` or `DriverEnvPool[E]` and setting `driver` to its id:

```python
class Sandbox(DriverEnv, CPUEnvMixin):
    driver = "e2b"
    cpu_count = 4


class Sandboxes(DriverEnvPool[Sandbox], ComputeEnvPoolMixin):
    max_cpu_count = 8
```

A flow naming a driver nobody installed, or two drivers at once, or a mixin or pool cap its driver does not serve, is refused with `FlowDefinitionError` when it is read.

## Drivers

| Driver | What a role gets | Created | Removed |
| --- | --- | --- | --- |
| `local` | A directory on the machine the daemon runs on, worked in directly. The directory must exist. The run's own workspace, which fills every `LocalEnv` role `-e` does not name unless `--flow-env` moves the flow, is one too. | — | — |
| `ssh` | A directory on a host reached with the system `ssh`. Opened by the built-in `ssh` env driver package. | — | — |
| `docker` | A container of its own on a docker daemon. The workdir is a directory of the daemon's host, mounted at the same path. | When the run opens its environments | When the run closes it |
| `swarm` | A service of one task on a docker swarm, placed by the swarm's scheduler. The workdir must exist at the same path on every node. | When the run opens its environments | When the run closes it |
| `apple-container` | A container of Apple's `container` tool on this Mac: a small Linux virtual machine. No GPUs. | When the run opens its environments | When the run closes it |
| `slurm` | A job of one task on one node, submitted with `sbatch`. The workdir must be on a filesystem shared by this machine and every node. | When the run opens its environments | Cancelled with `scancel` when the run closes it |

Any other driver installed (`hmz driver env list`) is listed by its id, and creates and removes
what its package says. One shipped as a package replaces Humanize's own of the same id. See
[Env drivers](../builder/env-drivers.md).

Machines reached over `ssh` require Linux or macOS on x86-64 or aarch64, `/bin/sh`, and passwordless login. Containers and Slurm nodes require Linux and `/bin/sh`. You do not need to install anything else on the target.

## Saved runtimes

Save machines under `machines.<driver>.<name>` in `~/.config/hmz/settings.toml`. Start each name with a letter or digit, followed by letters, digits, `.`, `_`, or `-`. Omitted fields take their defaults.

```toml
[machines.ssh.build-box]
host = "10.0.0.2"
user = "alex"
workdir = "~/shop"
fallback = ["docker:box"]

[machines.docker.box]
image = "python:3.12"
cpus = 8
memory = 17179869184

[machines.slurm.hpc]
partition = "gpu"
max_wait = 600
```

### Common fields

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `workdir` | string | `""` | Default working directory when the spec omits one. Absolute, or under `~/`. |
| `fallback` | list | `[]` | Runtimes to try in order when this one cannot hold a role, each `<driver>:<name>`, `<driver>` any env driver's id. Cannot contain itself or duplicates. An entry of a driver that is not installed is skipped. A fallback runtime does not follow its own fallback list. `docker:local`, `swarm:local`, `apple-container:local` and `slurm:local` name the default on this machine, unless a runtime is saved as `local`. |
| `auto` | boolean | `false` | Whether the machine may be picked where a flow's role or `--flow-env` names none. |
| `made` | string | `typed` | Origin: `typed`, or `imported` for an ssh host read from an ssh config. |

### `ssh`

Set `host` or `alias`. Configured fields override your ssh config.

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `host` | string | `""` | Host name or address. |
| `user` | string | `""` | Login user. Defaults to the ssh config or local user. |
| `port` | integer | `0` | Port, 0 to 65535. `0` uses the config's port or 22. |
| `identity_file` | string | `""` | Path to the private key. |
| `proxy_jump` | string | `""` | Jump host or hosts. |
| `options` | map | `{}` | Extra ssh options passed as `-o KEYWORD=VALUE`. Cannot include `F`, `HostName`, `User`, `Port`, `IdentityFile`, or `ProxyJump`: use the fields. In an option that takes several words, such as `UserKnownHostsFile`, a word that holds a space goes in single quotes. |
| `alias` | string | `""` | The `Host` entry imported from an ssh config. `ssh` resolves it through that config. |
| `config` | string | `""` | Path to the source ssh config file, if not the default. |
| `path` | list | `[]` | Extra directories put ahead of the host's resolved `PATH` when locating and running native CLIs, each absolute or under `~/`, without `:`. |

### `docker`

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `endpoint` | string | `local` | Daemon address. See [Docker endpoints](#docker-endpoints). |
| `tls_dir` | string | `""` | Directory containing `ca.pem`, `cert.pem`, and `key.pem` for a `tcp://` endpoint. |
| `image` | string | `""` | Default container image when the flow declares none. Falls back to `python:3.12-slim`. |
| `runtime` | string | `""` | OCI runtime, such as `nvidia`. Empty uses the daemon's default. |
| `run_args` | list | `[]` | Extra arguments for `docker run`. |
| `name_prefix` | string | `""` | Container name prefix before the role and 8 hex digits. Defaults to `humanize-<name>`. Max 54 characters. |
| `cpus` | number | `0` | CPUs available to allocate. `0` means all available. |
| `memory` | integer | `0` | Bytes of memory available to allocate. `0` means all available. |
| `gpus` | list | `[]` | GPU device IDs available to allocate. |
| `gpu_memory` | integer | `0` | Bytes of memory per GPU. `0` leaves it unspecified. |
| `max_containers` | integer | `0` | Maximum concurrent containers. `0` means no limit. |
| `container` | string | `""` | Name or ID of an existing running container. All roles assigned here share it. Humanize does not start, count, or stop it. |
| `exec_user` | string | `""` | Numeric `UID[:GID]` for commands inside the container. |
| `exec_env` | list | `[]` | `NAME=VALUE` environment variables for commands inside the container. |
| `exec_wrapper` | list | `[]` | Command prefix run before every command in the container. |

If you set `container`, do not set `image`, `runtime`, `run_args`, `name_prefix`, `cpus`, `memory`, `gpus`, `gpu_memory`, or `max_containers`.

These fields are the `Config` of the `docker` env driver package Humanize ships, which `hmz driver env list` shows as `builtin`.

Run `docker inspect` to view the resource labels on a container Humanize starts. Each is set only when the environment was given that resource. Humanize reads these labels to total the resources a runtime has allocated:

| Label | Value |
| --- | --- |
| `humanize.cpus` | CPUs given to the environment. |
| `humanize.memory` | Memory in bytes. |
| `humanize.gpus` | Device IDs joined by commas, or `all`. |

### `swarm`

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `endpoint` | string | `local` | Swarm manager address, written as a docker endpoint. |
| `tls_dir` | string | `""` | Directory containing `ca.pem`, `cert.pem`, and `key.pem` for a `tcp://` endpoint. |
| `image` | string | `""` | Default task image when the flow declares none. Every node must be able to pull it. |
| `run_args` | list | `[]` | Extra arguments for `docker service create`. |
| `name_prefix` | string | `""` | Service name prefix. Defaults to `humanize-<name>`. Max 54 characters. |
| `cpus` | number | `0` | Total CPUs tasks may reserve. `0` means all node capacity. |
| `memory` | integer | `0` | Total bytes of memory tasks may reserve. `0` means all node capacity. |
| `gpu_resource` | string | `""` | Generic resource name nodes use to advertise GPUs, such as `NVIDIA-GPU`. Empty allocates no GPUs. |
| `constraints` | list | `[]` | Placement constraints, each `<attribute>==<value>` or `<attribute>!=<value>`. |
| `max_tasks` | integer | `0` | Maximum concurrent tasks. `0` means no limit. |
| `nodes` | map | `{}` | Map of node hostnames to a saved ssh runtime name or `[USER@]HOST[:PORT]`. Unlisted nodes connect over ssh at their own address. |

### `apple-container`

Read by hmz's own `apple-container` env driver package, as its `ContainerConfig` (see [Env drivers](../builder/env-drivers.md#read-hmz-s-own)).

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `image` | string | `""` | Default container image when the flow declares none. |
| `run_args` | list | `[]` | Extra arguments for `container run`. |
| `cpus` | number | `0` | Total CPUs across containers. `0` means all Mac CPUs. |
| `memory` | integer | `0` | Total bytes of memory across containers. `0` means all Mac memory. |
| `max_containers` | integer | `0` | Maximum concurrent containers. `0` means no limit. |

### `slurm`

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `partition` | string | `""` | Target partition. Empty uses the cluster default. |
| `account` | string | `""` | Billing account. Empty uses your default. |
| `qos` | string | `""` | Quality of service. Empty uses the default. |
| `time` | string | `""` | Time limit passed to `--time`: minutes, `MM:SS`, `HH:MM:SS`, `D-HH[:MM[:SS]]`, `UNLIMITED`, or `INFINITE`. Empty uses the partition default. |
| `constraint` | string | `""` | Required node features passed to `--constraint`. |
| `via` | string | `srun` | `srun` or `tcp`; accepted and not used, since the coganchor controller picks how it reaches the job node. |
| `run_args` | list | `[]` | Extra arguments for `sbatch`. |
| `cpus` | number | `0` | Total CPUs across jobs. `0` means cluster capacity. |
| `memory` | integer | `0` | Total bytes of memory across jobs. `0` means cluster capacity. |
| `max_jobs` | integer | `0` | Maximum queued and running jobs. `0` means no limit. |
| `max_wait` | integer | `0` | Seconds a job waits for a node before failing. `0` waits indefinitely. |
| `python` | string | `""` | Accepted and ignored. Nodes do not require Python. If set, must be absolute or under `~/`. |

The `slurm` driver is the package shipped with hmz in [`packages/hmz-drivers/slurm/`](https://github.com/humanfia/humanize/tree/main/packages/hmz-drivers/slurm). While a job waits in the queue, its state and Slurm's reason are logged as the environment's progress. A run given up on while its job waits cancels the job. `hmz machine check` asks `sinfo` which nodes of the partition may take a job.

### Docker endpoints

Set `endpoint` on a `docker` or `swarm` runtime to one of these values:

| Spelling | Daemon |
| --- | --- |
| `local` | Default local `docker` daemon. |
| `unix:///PATH` | Local Unix socket. |
| `tcp://HOST:PORT` | Remote daemon over TCP. Set `tls_dir` for TLS. |
| `ssh://[USER@]HOST[:PORT]` | Daemon on an ssh host. |
| `ssh:<name>` | Daemon on the named ssh runtime. |
| `context:<name>` | Named docker context. |

## Target spellings

A target identifies a destination machine for `coganchor cog --target` and `--harness`. See [CLI](cli.md).

| Spelling | Machine |
| --- | --- |
| `local` | This machine. |
| `local:DIR` | This machine, using `DIR` as the workspace. |
| `ssh://[USER@]HOST[:PORT][?KEYWORD=VALUE&...]` | Host over ssh. Options pass as `-o KEYWORD=VALUE`; `F` sets the config file. |
| `docker://CONTAINER[?user=UID[:GID]&env=NAME=VALUE&exec=WORD][@ENDPOINT]` | Running container. `ENDPOINT` is `local`, `unix:///PATH`, `tcp://HOST:PORT[?tls=DIR]`, `ssh://[USER@]HOST[:PORT][?KEYWORD=VALUE&...]`, or `context:NAME`. |
| `apple-container://CONTAINER` | Running Apple container on this Mac. |
| `slurm://JOBID[?python=PATH]` | Node of a running Slurm job. `python` is accepted and ignored. |
| `exec://NAME[?argv=WORD&...][&cache=DIR][&mirrors=DIR][&quote=1][&owned=1]` | Machine reached by running the `argv` words on this machine ahead of each command. `NAME` identifies the machine. `quote=1` passes the command as one shell-quoted `exec` string, for a prefix that hands it to a shell. `cache` and `mirrors` are absolute directories on that machine; they default to `${XDG_CACHE_HOME:-$HOME/.cache}/hmz` and `hmz-mirrors`. They may not contain `$`, a backquote, `"` or `\`. `owned=1` checks they belong to the far user alone. Use a `cache` directory that only Humanize uses. Fences on the target exclude a separate `cache` from broader grants only if the far user owns it, nobody else can write it and it is neither `/` nor that user's home. With no `argv`, each command runs on this machine as it is. Values are URL-quoted. |
| `tcp://HOST:PORT` | Running anchor listening at this address. |

Every target is reached through `coganchor controller`, a program Humanize starts on this machine and talks to over a Unix-domain socket only. The controller copies `coganchor` to a `local`, `ssh`, `docker`, `apple-container`, `slurm` or `exec` target and reaches the anchor there on that road's own standard input and output: one anchor per machine and user, shared by every session and controller that reaches it and ending once none has for ten minutes (a `slurm` job gets one per session, since a job step's processes end with it). A `tcp` target must already be running. Update its `coganchor` whenever you update Humanize: Humanize refuses an anchor that speaks an older node protocol, saying `the target speaks protocol ..., this Humanize speaks ...`.

Two parts of `coganchor` on different machines (the cog beside an agent and the anchor where its work lands, or two anchors) talk HTTP/2 to each other: gRPC for file metadata, commands and tunnels, S3 for file content. The controller links them by the first way that works: a direct TCP connection under TLS 1.3 with a pre-shared key the controller handed both ends; a WebRTC data channel, its offer and answer relayed by the controller, with ICE over the built-in public STUN servers and those of the `ice_servers` setting; or a third part of `coganchor` splicing the two, the TLS still end to end. A `tcp://` target is a `coganchor anchor --control tcp:PORT` already listening there, reached under TLS 1.3 with a pre-shared key derived from its secret (the target's `token`); no certificate is made or checked, and the secret itself is never sent.

::: warning
An `env` option on a `docker://` target appears in command lines and logs. Do not pass secrets in it.
:::

## Environment mixins

Type each role in a flow as `Env` combined with mixins from `hmz.flows`. Calling a method from an undeclared mixin raises `CapabilityNotGranted`. See [Flow API](flows.md) for full signatures.

Base `Env` members:

| Member | Meaning |
| --- | --- |
| `available` | Whether the machine was reached and the workdir existed on last check. |
| `workdir` | Working directory for commands. |
| `await env.release()` | Lets go of an environment the flow derived or acquired. |

### Capability mixins

| Mixin | Adds | The machine needs |
| --- | --- | --- |
| `ShellEnvMixin` | `await env.exec(argv, timeout=0, check=False)` returns an `ExecResult` (`returncode`, `stdout`, `stderr`; it unpacks as a tuple). Runs directly without a shell. `timeout=0` disables the timeout; `check=True` raises `EnvCommandFailed` on a non-zero status. | — |
| `BashEnvMixin` | `await env.shell(script)`, and `exec` also accepts a string, to run via `bash -c`. | `bash` |
| `SubdirEnvMixin` | `env.derive_subdir(subdir=...)`: an environment in a subdirectory, created if needed. | — |
| `FilesEnvMixin` | `await env.read(path)` returns bytes. `await env.write(path, data)` writes a full file. A relative path stays inside the environment's workspace: a `..` or symbolic link leading out raises `EnvPermissionDenied`. | — |
| `GitWorktreeEnvMixin` | `env.derive_worktree(ref=None, dir=None)`: an environment in a new detached worktree. Includes `GitEnvMixin` and `SubdirEnvMixin`. | `git` |
| `GitEnvMixin` | `await env.snapshot(name=None)`, `await env.rewind(ref)`, `await env.snapshots()`. | `git` |
| `RewindableEnvMixin` | Interface implemented by `GitEnvMixin`. Declare `GitEnvMixin` instead. | — |
| `TemporaryClonedDirEnvMixin` | `env.derive_temp_clone(id)`, `await env.destroy_temp_clone(id)`: creates and removes a throwaway copy of the workdir. Includes `SubdirEnvMixin`. | — |
| `ScratchDirEnvMixin` | `env.derive_scratch(id, as_=None)`, `await env.destroy_scratch(id)`: creates and removes an empty directory on the same machine; `as_` types it as an `Env` subclass without git. Includes `SubdirEnvMixin`. | — |

Two mixins bundle common sets: `WorkspaceEnvMixin` is `ShellEnvMixin` and `FilesEnvMixin`; `RepoEnvMixin` adds `GitEnvMixin` to it.

Each `derive_*` returns a `Deriving`: `await` it for the environment, or use `async with env.derive_scratch("s") as scratch:` to release it when the block ends.

If a machine lacks a required tool for a mixin, the run fails before starting with `CapabilityMissing`.

### Resource mixins

Set these class attributes on the role class to request hardware or images.

| Mixin | Attribute | Default | Meaning |
| --- | --- | --- | --- |
| `CPUEnvMixin` | `cpu_count` | `1` | CPUs. |
| `MemoryEnvMixin` | `memory` | `0` | Bytes of memory. |
| `GPUEnvMixin` | `gpu_count` | `1` | GPUs. |
| `GPUEnvMixin` | `gpu_memory` | `0` | Bytes of memory per GPU. |
| `ImageEnvMixin` | `image` | `""` | Container image for `docker`, `swarm`, and `apple-container`. Empty uses the runtime's `image`, then `python:3.12-slim`. |

`ComputeEnvMixin` is `CPUEnvMixin` and `MemoryEnvMixin`; `AcceleratedEnvMixin` adds `GPUEnvMixin`. For pools, `ComputeEnvPoolMixin` and `AcceleratedEnvPoolMixin` bundle the pool caps the same way.

| Driver | How resources apply |
| --- | --- |
| `local`, `ssh` | Verified as minimums before the run starts. |
| `docker` | Enforced as hard container limits (`--cpus`, `--memory`) and allocated GPU IDs. |
| `swarm` | Set as service reservations and limits (`--reserve-cpu`, `--limit-cpu`, `--reserve-memory`, `--limit-memory`, `--generic-resource`). |
| `apple-container` | Sets the VM size. Refuses roles that declare `GPUEnvMixin`. |
| `slurm` | Passed as job requests (`--cpus-per-task`, `--mem`, `--gpus`). |

If a runtime cannot meet these amounts, it moves the role to its `fallback` or fails with `ResourceUnmet`. A role that declares a mixin its driver's `env-mixins` leaves out is refused before the run starts, and moves to no `fallback`; a `LocalEnv` role nobody gives an environment is held to `--flow-env` the same way. A driver whose package has no `env-mixins` serves none. One of `format = "0"` is still taken where `-e`, `--flow-env`, a `fallback` or the flow's own default names it, but a runtime of it with `auto = true` is never chosen by itself for such a role.
