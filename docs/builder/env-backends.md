---
title: Env backends
description: Write the kind of machine environments are brought up on, as a package hmz calls through one interface.
---

# Env backends

An env backend is the kind of machine an environment is brought up on: what `-e <backend>@<runtime>/<path>` names before the `@`. This machine, an ssh host, a container on a docker daemon and a job on a Slurm cluster are each one, and a sandbox platform of your own can be one too. A backend is shipped the way a flow is, as a directory or an archive with an `hmz.toml` at its root, and is written against `hmz.envbackends`.

::: warning In progress
The interface below is in place, and hmz's own backends are moving onto it. Until that is done, hmz does not yet find or run backend packages, and `-e` names only its built-in backends.
:::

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
```

`object` is `<module>:<attr>`, the module a dotted path from the package's root. It names a class whose instance made with no arguments is an `EnvBackend`, or such an instance. `env-mixins` says which machine mixins of `hmz.flows` an environment role on this backend may declare, and `pool` which pool roles it can fill. The whole format is `prot/envbackend/schemas/env-backend.schema.json`.

hmz never imports a backend into its daemon. Each backend runs in a process of its own, on hmz's interpreter, with what `dependencies` lists installed into a site of its own.

## The interface

A backend has three methods, each `async`:

- `open(config, req) -> Sandbox` brings a machine up for a role, or answers the one already up under `req.name`. It may wait as long as the machine takes, and report how it goes through `req.progress`. It raises `ResourceUnmet` when the runtime has not got what the role asks, `EnvUnavailable` when no machine can be had, and `EnvConnectionError` when what the runtime names cannot be reached.
- `close(sandbox)` takes the machine down. Closing one already gone is not an error.
- `check(config) -> Check` says whether a runtime is usable, as the settings page's check does.

A `Sandbox` says how hmz reaches the machine. Its `target` is any target coganchor reads: `local`, `ssh://…`, `docker://…`, `apple-container://…`, `slurm://…`, or `exec://…`. Files, commands and terminals there are then coganchor's, the same on every backend.

A backend may also have:

- `sweep(config)`, which takes down machines that runs which died left behind.
- `discover() -> list[Config]`, which finds runtimes already set up on this machine, such as the hosts of an ssh config.
- `exec(handle, argv, stdin, stdout, stderr) -> int`, which runs a command on a machine no command line reaches. Its sandboxes' target is `exec://`.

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

## Runtimes

A runtime is one set of settings of a backend, kept under `runtimes.<backend>.<runtime>` and read as the backend's `Config` subclass. A key the model does not declare is refused. The model's JSON Schema is the form the terminal interface and the page draw, and `hints(...)` as a field's `json_schema_extra` says how to draw it: `label`, `order`, `secret`, `file` and `textarea`.

## Sharing a runtime between runs

A runtime that hands out a pool of machines, such as a docker daemon or a cluster, is shared between every run on this machine that asks it. `hmz.envbackends.sharing` does that accounting for any backend:

1. `held(backend, runtime)` holds a lock on the runtime against every other run here.
2. `allocation(name, labels)` reads what each running machine holds off its labels, and `stale(...)` says which of them a run that died left behind.
3. `shared(asked, has, held, where=..., role=...)` works out the share this machine gets, or raises `ResourceUnmet` naming everything that is short and who holds it.
4. `labels(provider, role, share)` is what to label the machine with, so that the next run counts it.

## Next

- [Environment roles](/builder/environments): declare the environments a flow works in.
- [Pools](/builder/pools): acquire environments as the flow goes.
- [Publish and version a flow](/builder/publishing): the `hmz.toml` format a backend shares with flows.
