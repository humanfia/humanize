---
title: Env backends
description: Write the kind of machine environments are brought up on, as a package hmz calls through one interface.
---

# Env backends

An env backend is the kind of machine an environment is brought up on: what `-e <backend>@<runtime>/<path>` names before the `@`. This machine, an ssh host, a container on a docker daemon and a job on a Slurm cluster are each one, and a sandbox platform of your own can be one too. A backend is shipped the way a flow is, as a directory or an archive with an `hmz.toml` at its root, and is written against `hmz.envbackends`.

::: warning In progress
hmz finds backend packages and opens environments through them, and `-e` takes the id of any backend found. hmz's own backends (`local`, `ssh`, `docker`, `swarm`, `apple-container`, `slurm`) are each a package shipped inside hmz, in `hmz/src/hmz/envbackends/builtin/`, found as `builtin`; a package of the same id in your workspace or user directory opens its environments in its place. [`hmz/src/hmz/envbackends/builtin/docker/`](https://github.com/humanfia/humanize/tree/main/hmz/src/hmz/envbackends/builtin/docker) is a worked example of a backend that shares a runtime between runs, sweeps what dead runs left and checks a runtime for the settings page.
:::

## A worked example: `swarm`

hmz's own `swarm` backend is a package like any other, shipped inside hmz at `hmz/src/hmz/envbackends/builtin/swarm/` and found as `builtin`, so a package of id `swarm` in your workspace or your user directory stands in for it. Its `hmz.toml` says `pool = "accelerated"`, `env-mixins = ["cpu", "memory", "gpu", "image"]` and `here-default = true`, so `-e swarm/<path>` is the swarm this machine manages. Its `open` holds the runtime with `sharing.held_async`, counts what its running services hold off their labels, creates one service of one task, lets go of the runtime, and waits for a node to take the task, reporting each step through `req.progress`. It answers a sandbox whose `target` is `docker://<container>@<daemon of that node>`, so coganchor reaches the task as it reaches any container; `sweep` removes the services of runs that died, and `check` asks the manager which of its nodes may take a task.

## The package

```toml [hmz.toml]
format = "0"
type = "env-backend"
id = "sandbox"                         # -e sandbox@<runtime>/<path>
name = "My sandbox"
dependencies = ["my-sandbox-sdk>=1.5"] # optional
[backend]
object = "sandbox_backend:SandboxBackend"
env-mixins = ["cpu", "memory"]         # cpu, memory, gpu, image
pool = "compute"                       # accelerated | compute | none
here-default = false
address = '[a-z0-9-]+'                 # optional: -e sandbox@[<address>]/<path>
```

`object` is `<module>:<attr>`, the module a dotted path from the package's root. It names a class whose instance made with no arguments is an `EnvBackend`, or such an instance. `env-mixins` says which machine mixins of `hmz.flows` an environment role on this backend may declare, and `pool` which pool roles it can fill. The whole format is `prot/envbackend/schemas/env-backend.schema.json`.

hmz never imports a backend into its daemon. Each backend runs in a process of its own, its host, on hmz's interpreter, with what `dependencies` lists installed into a site of its own. Every hmz process that opens environments of a backend (the daemon, a run, a worker) starts one host of that backend as its child, and calls it over the host's standard input and output. The host lives exactly as long as that process, so a machine labelled with the host's process id by `sharing.labels` is stale once the run that brought it up is gone. Anything the backend prints goes to the host's standard error, which hmz logs.

## The interface

A backend has three methods, each `async`:

- `open(config, req) -> Sandbox` brings a machine up for a role, or answers the one already up under `req.name`. It may wait as long as the machine takes, and report how it goes through `req.progress`. It raises `ResourceUnmet` when the runtime has not got what the role asks, `EnvUnavailable` when no machine can be had, and `EnvConnectionError` when what the runtime names cannot be reached.
- `close(sandbox)` takes the machine down. Closing one already gone is not an error.
- `check(config) -> Check` says whether a runtime is usable, as the settings page's check does. Its `details` may carry what else it found for the page to show: `version`, `short` (what the runtime is set to hand out and has not got), `gpus`, `usable`, `runtimes`, `home` and `nodes`.

A `Sandbox` says how hmz reaches the machine. Its `target` is any target coganchor reads: `local`, `ssh://…`, `docker://…`, `apple-container://…`, `slurm://…`, or `exec://…`. Files, commands and terminals there are then coganchor's, the same on every backend.

A backend may also have:

- `sweep(config)`, which takes down machines that runs which died left behind.
- `discover(source="") -> list[Config]`, which finds runtimes already set up on this machine, such as the hosts of an ssh config. `source` is where to look, such as another ssh config file; hmz passes it only when somebody names one, so a backend that looks in one place may take no argument.
- `address(address) -> Config`, which reads a machine nobody saved a runtime for as the runtime it would be. Say what such an address may be as `address` under `[backend]`, a regular expression the whole of it must match: `-e <backend>@[<address>]/<path>` then names that machine, and brackets after a backend that says none are refused.
- `exec(handle, argv, stdin, stdout, stderr) -> int`, which runs a command on a machine no command line reaches. Its sandboxes' target is `exec`: hmz reaches such a machine through a bridge, a process that loads the backend and calls `exec` for each command coganchor runs there.

```python [sandbox_backend.py]
from pydantic import Field

from hmz.envbackends import Check, Config, OpenRequest, Resources, Sandbox, hints


class SandboxConfig(Config):
    host: str = Field(json_schema_extra=hints(label="Host", order=0))
    token: str = Field(default="", json_schema_extra=hints(label="Token", secret=True))


class SandboxBackend:
    config = SandboxConfig

    async def open(self, config: SandboxConfig, req: OpenRequest) -> Sandbox:
        ...  # bring the machine up, idempotent by req.name
        return Sandbox(
            handle=f"{config.host}/{req.name}",
            target=f"ssh://{config.host}",
            workdir=req.workdir,
            resources=Resources(cpu_count=req.cpu_count or 1, memory=req.memory),
        )

    async def close(self, sandbox: Sandbox) -> None:
        ...  # take it down, by sandbox.handle alone

    async def check(self, config: SandboxConfig) -> Check:
        return Check(ok=True, message=f"{config.host} answers")
```

## How hmz uses a sandbox

hmz opens a machine the first time a role's environment is used, after asking `sweep` (where the backend has it) to take down what dead runs left on the runtime. It closes it when the run lets go of the environment, where `managed` is true.

- A `target` of `local` is this machine. hmz runs commands and reads and writes files here directly, and an agent working there runs here too.
- Any other `target` is reached through coganchor, which ships its `coganchor` program there and runs an anchor. Files, commands and terminals go over the anchor, and an agent working there is put on it.
- `resources`, where the sandbox gives it, is what a flow's resource mixins see. Otherwise hmz reads what the machine has. A field of `Resources` the backend leaves unset is also read off the machine: a container given a memory limit and no CPU limit sets `memory` alone, and has every CPU its host has.
- A `~/...` workdir the backend answers absolute, as `workdir`, says where `~` is: hmz reads `~` as that home there, not the home of whoever commands run as on the machine. A container whose directories are this machine's does this.
- A machine hmz brought up (`managed`) is reached with the agent's mirror of each workdir kept on this machine with the environment, and removed when it closes. A backend sets `mirrored` to have that for a machine it did not bring up too: one whose files may be this machine's own at the same paths, such as a running container holding a directory of this machine, where a mirror at that path would be the directory itself.

A backend that runs commands itself answers `target="exec"`:

```python [sandbox_backend.py]
import asyncio

from hmz.envbackends import Sandbox


class SandboxBackend:
    ...

    async def open(self, config, req):
        box = await my_sdk.create(name=req.name)
        return Sandbox(handle=box.id, target="exec", workdir=req.workdir)

    async def exec(self, handle, argv, stdin, stdout, stderr):
        run = await my_sdk.run(handle, argv)
        feeding = asyncio.ensure_future(run.feed(stdin))
        async for stream, chunk in run.output():
            await (stdout if stream == "out" else stderr)(chunk)
        feeding.cancel()
        return await run.status()
```

## A worked example: `local`

hmz's own `local` backend, `hmz/src/hmz/envbackends/builtin/local/`, is the smallest backend there is, and the one every run opens: `-e <role>=local/<path>` and the run's own workspace, which fills every `LocalEnv` role, are both machines of it. Its `hmz.toml` says it serves every machine mixin, fills no pool, and means this machine when no runtime is named:

```toml [hmz.toml]
format = "0"
type = "env-backend"
id = "local"
name = "This machine"
[backend]
object = "local_backend:LocalBackend"
env-mixins = ["cpu", "memory", "gpu", "image"]
pool = "none"
here-default = true
```

Its `Config` declares no field, since this machine has no settings. `open` brings nothing up: it answers `target="local"`, the workdir as it was asked, and `managed=False`, and leaves `resources` unset, so hmz reads what this machine has where a flow asks (the CPUs the process may run on and its memory, and only once GPUs are asked about, what `nvidia-smi` lists, narrowed by `CUDA_VISIBLE_DEVICES`). `close` does nothing, and `check` is always ok. Everything else is hmz's: commands inherit hmz's environment, temporary copies are held with `flock`, and an agent working there runs on this machine, through no anchor. hmz opens the workspace as soon as a run starts, so that what it has is known before the flow asks; a process of hmz's starts the `local` host once, and nothing done in the workspace goes through it.

## Runtimes

A runtime is one set of settings of a backend, kept under `runtimes.<backend>.<runtime>` and read as the backend's `Config` subclass. A key the model does not declare is refused. The model's JSON Schema is the form the terminal interface and the page draw, and `hints(...)` as a field's `json_schema_extra` says how to draw it: `label`, `order`, `secret`, `file` and `textarea`.

Two keys of a runtime are hmz's, and are not handed to the backend: `fallback`, the runtimes an environment moves to in order when this one cannot hold it, each `<backend>:<runtime>`; and `workdir`, the directory an `-e` naming the runtime with no path works in.

```toml [settings.toml]
[runtimes.sandbox.small]
host = "sandbox.example.com"
fallback = ["sandbox:big"]

[runtimes.sandbox.big]
host = "big.sandbox.example.com"
```

An `-e` naming no runtime, `sandbox/<path>`, opens with the `Config`'s defaults.

## A worked example: ssh

hmz's own ssh backend is a package like any other, shipped inside hmz at `hmz/src/hmz/envbackends/builtin/ssh/`, and found and run exactly as a backend you install is. It is a short read:

- Its `Config` is an ssh host and everything `ssh` is told to reach it: `host`, `user`, `port`, `identity_file`, `proxy_jump`, `options`, or an ssh config `alias` and the `config` file it came from.
- `open` brings nothing up. It answers the coganchor target that reaches the host, `ssh://[user@]host[:port][?KEYWORD=VALUE&...]`, with `managed=False`, so hmz never takes the host down.
- `check` runs one short script down that same road, with nobody to type a password, and answers where home is and the CPUs, memory and GPUs found.
- `discover` offers each `Host` of an ssh config by its alias, which is what `hmz runtimes discover ssh` and `hmz runtimes import ssh` list and save.
- `address` reads `[user@]host[:port]`, which its `hmz.toml` allows in brackets as `address = '...'`: `-e box=ssh@[me@gpu-box:2222]/srv/x` reaches a host nobody saved.

## Sharing a runtime between runs

A runtime that hands out a pool of machines, such as a docker daemon or a cluster, is shared between every run on this machine that asks it. `hmz.envbackends.sharing` does that accounting for any backend:

1. `held(backend, runtime)` holds a lock on the runtime against every other run here.
2. `allocation(name, labels)` reads what each running machine holds off its labels, and `stale(...)` says which of them a run that died left behind.
3. `shared(asked, has, held, where=..., role=...)` works out the share this machine gets, or raises `ResourceUnmet` naming everything that is short and who holds it.
4. `labels(provider, role, share)` is what to label the machine with, so that the next run counts it.

## A worked example: `apple-container`

hmz's own backends are packages like any other, under `hmz/src/hmz/envbackends/builtin/<module>/` in hmz's source, found as `builtin` and shadowed by a package of the same id in any other place. `apple-container` is a short one to read: its `hmz.toml` says `env-mixins = ["cpu", "memory", "image"]`, `pool = "compute"` and `here-default = true`, and its module is `hmz.envbackends.builtin.apple_container`.

- `ContainerConfig` is the settings `runtimes.apple-container.<name>` has always held (`image`, `run_args`, `cpus`, `memory`, `max_containers`), so settings files written before it was a package read the same.
- `open` refuses a role asking for a GPU, holds the runtime with `held_async`, lists the running containers, works out the share with `shared`, and starts a container labelled with `labels(...)`, sized to that share. Its sandbox's target is `apple-container://<name>`, and its `workdir` is the one asked for with `~` read as this Mac's home, which the container holds at the same path.
- `close` deletes the container, by its name alone where another process's host started it; `sweep`, which hmz calls before `open`, takes down the containers `stale` says dead runs left; `check` asks `container system status` and holds the runtime up against what the Mac has.
## Another worked example: `slurm`

hmz's own `slurm` backend is a package of this kind, in `hmz/src/hmz/envbackends/builtin/slurm/`. Its `hmz.toml` says `env-mixins = ["cpu", "memory", "gpu", "image"]` (a job is no container, so a declared image is read past, as it always was), `pool = "accelerated"` and `here-default = true`, so `slurm/<path>` is a job asked for with the cluster's defaults. Its `Config` is the runtime's fields (`partition`, `account`, `max_jobs`, `max_wait`, …). `open` holds the runtime with `sharing.held_async`, counts the jobs it already has from the labels in their comments, works out the share with `sharing.shared`, and submits a job labelled with `sharing.labels`, then lets go of the lock and waits in the queue, telling `req.progress` each state the job is seen in. Cancelled, or waiting longer than `max_wait`, it cancels the job. Once the job runs it answers the target `slurm://<job>`, the resources it asked for; hmz keeps the agent's mirror of the workdir apart, as for every machine it brought up, since the job's node shares this machine's filesystem. `sweep` cancels the jobs whose run is gone.

## Next

- [Environment roles](/builder/environments): declare the environments a flow works in.
- [Pools](/builder/pools): acquire environments as the flow goes.
- [Publish and version a flow](/builder/publishing): the `hmz.toml` format a backend shares with flows.
