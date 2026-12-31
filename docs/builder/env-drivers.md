---
title: Env drivers
description: Write the kind of machine environments are brought up on, as a package hmz calls through one interface.
---

# Env drivers

An env driver is the kind of `Machine` an environment (`Env`) is brought up on: what
`-e <role>=<driver>[@<machine>][/<workdir>]` or `--flow-env <driver>[@<machine>][/<workdir>]`
(and ad-hoc `<driver>@[<address>][/<workdir>]`) names before the `@`. This machine, an ssh host, a
container on a docker daemon and a job on a Slurm cluster are each one, and so is a sandbox
platform of your own. A driver is shipped the way a flow is, as a directory or an archive with
an `hmz.toml` at its root. This guide writes one in Python against `hmz.envdrivers`;
[a driver that is a program](#a-driver-that-is-a-program) may be written in any language.

A driver does one thing: it brings a machine up for a role of a run, says how to reach it, and
takes it down again. Everything done on the machine afterwards -- commands, files, terminals, an
agent working there -- is hmz's, the same on every driver.

hmz's own drivers (`local`, `ssh`, `docker`, `swarm`, `apple-container`, `slurm`) are packages
of exactly this kind, shipped inside hmz. A package you install under one of their ids opens
that id's environments in their place.

## The package

```toml [hmz.toml]
format = "0"
type = "env-driver"
id = "sandbox"                         # -e box=sandbox@<runtime>/<path>
name = "My sandbox"
description = "Sandboxes on my platform."
url = "git+https://github.com/alex/sandbox-driver"
dependencies = ["my-sandbox-sdk>=1.5"]
requires-python = ">=3.12"

[driver]
object = "sandbox_driver:SandboxDriver"
env-mixins = ["cpu", "memory"]
pool = "compute"
here-default = false
address = '[a-z0-9-]+'                 # -e box=sandbox@[<address>]/<path>
```

| Key | Required | Meaning |
| --- | --- | --- |
| `format` | yes | `"0"`, as a string, for a driver in Python. |
| `type` | yes | `"env-driver"`. |
| `id` | yes | What `-e` and `machines.<id>` name it by. Matches `[a-z][a-z0-9-]*`. |
| `name` | yes | What it is shown as. |
| `description` | no | One line about it. |
| `url` | no | Where it is published: `git+<scheme>://<repository>[@<ref>][#<dir>]`, or an `https://` URL of an archive. |
| `dependencies` | no | [PEP 508](https://peps.python.org/pep-0508/) requirements its module imports beyond the standard library, pydantic and hmz. One at a private `git+` URL needs a [sign-in kept for its host](../reference/environment.md#repositories-somebody-else-names). |
| `requires-python` | no | The Python versions it runs on. A driver that excludes the Python hmz runs drivers on is skipped, and refused when installed. |
| `driver.object` | yes | `<module>:<attr>`, the module a dotted path from the package's root: an `EnvDriver`, or a class whose instance made with no arguments is one. |
| `driver.env-mixins` | no | The machine mixins of `hmz.flows` a role on it may declare: `cpu` (`CPUEnvMixin`), `memory` (`MemoryEnvMixin`), `gpu` (`GPUEnvMixin`), `image` (`ImageEnvMixin`). `ComputeEnvMixin` needs `cpu` and `memory`, `AcceleratedEnvMixin` those and `gpu`. A role that declares one the list leaves out is refused on this driver before the run starts, and never falls back onto it; so is one of a flow that is called. Default none: with no list at all, the driver serves none. A `format = "0"` package with no list may still be given, with `-e`, as a `fallback` or as the flow's own default, for a role that declares one, but is never chosen by itself for it. |
| `driver.pool` | no | The pool roles it fills: `accelerated` for those of `AcceleratedEnvPoolMixin` and below, `compute` for those of `ComputeEnvPoolMixin` and below, `none` for none. Default `none`. |
| `driver.here-default` | no | Whether `-e box=<id>/<path>`, naming no runtime, means this machine with the `Config`'s defaults. Default `false`: every `-e` names a saved runtime. |
| `driver.address` | no | A regular expression the whole of `<address>` in `-e box=<id>@[<address>]/<path>` must match, for a machine nobody saved a runtime for. The driver must then be a `CanAddress`. Absent, brackets after its id are refused. |

What a role does on the machine -- a shell, files, git, temporary copies, scratch directories --
needs no mixin listed: every driver meets those through coganchor. The whole format is
[`hmz.toml`](../reference/hmz-toml.md#env-driver).

## The interface

The object `driver.object` names has a `config` class and three `async` methods:

| Member | What it does |
| --- | --- |
| `config` | The `Config` subclass a runtime of this driver is read as. |
| `open(config, req) -> Sandbox` | Brings a machine up for a role, or answers the one already up under `req.name`. |
| `close(sandbox) -> None` | Takes it down. Closing one already gone is not an error. |
| `check(config) -> Check` | Says whether a runtime is usable, as the settings page's **Check** does. Brings nothing up and raises nothing for a runtime that is not usable. |

A driver may also be any of these, each a method more, which hmz finds by looking:

| Protocol | Method | What it does |
| --- | --- | --- |
| `CanSweep` | `sweep(config) -> None` | Takes down every machine of this user's that a run which died left on a runtime. hmz calls it before each `open`. |
| `CanDiscover` | `discover(source="") -> list[Config]` | Finds runtimes already set up on this machine, such as the hosts of an ssh config, to offer as new ones. `source` is passed only when somebody names a place to look, so a driver that looks in one place may take no argument. |
| `CanAddress` | `address(address) -> Config` | Reads a machine nobody saved, written in brackets, as the runtime it would be. |
| `CanExec` | `exec(handle, argv, stdin, stdout, stderr) -> int` | Runs a command on a machine no command line reaches. See [A machine only an SDK reaches](#a-machine-only-an-sdk-reaches). |
| `CanDeclareUnfenced` | `unfenced(config) -> bool \| None` | Says whether no machine of a runtime can fence what an agent runs there: `True`, none can; `False`, every one can; `None`, not known. See [Say a runtime cannot fence](#say-a-runtime-cannot-fence). |

Every method may be called while another is running, for another name, and must be
cancellable. `unfenced` is the exception to the rest: a plain method, not `async`.

### Say a runtime cannot fence

A restricted agent on another machine is held there by a fence that machine puts up: around
its coding agent where the agent runs there, and around the commands it runs where it is
supervised from this machine. A platform that gives no process what a fence is made of can
never do that. A driver of such a platform says so with `unfenced(config)`, and hmz then
refuses an agent held to a restricted permission on that runtime: a chat in such an
environment before its machine is brought up, or as it is placed there where that cannot be
told before (a machine named in brackets, a workdir that may be `/`); a session as it is
placed there, before that machine is asked anything (an epic's environments are brought up as
it starts, and a pool's as it acquires); and an epic as it starts where every place its role
could work elsewhere says so and this machine cannot hold it either. `hmz flow check` then
predicts `start` for that role.

- Answer only from `config`. `unfenced` does no I/O, does not block, and is called on
  whichever thread asks, not on the driver's loop. hmz asks it before any machine of the
  runtime is up, where the runtime is written down, and again as each session is placed on
  one; for a machine named in brackets only then, of the config `address` read it as.
- hmz may start and make the driver only to ask it, so a check of an epic naming it may load
  your package: keep making it cheap. It never waits to ask: a driver whose
  `dependencies` are not installed yet, or that is being made meanwhile, declares nothing.
  So on the first run, whose start installs them, its sessions are refused only as they are
  placed.
- Answering `True` or `False` promises that no sandbox of the runtime answers `local`.
  A driver whose sandboxes may be this machine answers `None`.
- An exception, or any value other than `True`, `False` or `None`, is read as `None`.

### Config

A saved `Machine` is one set of settings of a driver, kept under `machines.<driver>.<machine>`
in `settings.toml` and read as the driver's `Config` subclass. Give each field a default where a machine may leave it out. A key
the model does not declare is refused, so a misspelt setting is said rather than ignored.
`Config.name` is the machine's name, filled in by hmz.

The model's JSON Schema is the form the terminal interface and the web page draw for a machine:
the daemon's `machines.drivers` (`hmz machine drivers`, with `hmz runtime drivers` as a
deprecated alias) hands it out for every driver.
`hmz machine add <id> <name> FIELD=VALUE...` and `machines.set` write a machine once the
`Config` has read it, refusing it in the `Config`'s own words otherwise. Saved machines also
support hmz-managed `auto = true|false` (default `false`) to opt into automatic selection,
alongside `fallback` and `workdir`.
`hints(...)`, as a field's `json_schema_extra`, says how to draw it:

| Hint | Draws the field |
| --- | --- |
| `label="API key"` | Under that label, over its name. |
| `order=1` | In that place: lower first, fields with none after, in the order declared. |
| `secret=True` | Masked, and never shown back. |
| `file=True` | With a way to pick a file of this machine. |
| `textarea=True` | As a box of many lines. |
| `advanced=True` | Folded away under **Advanced** in the terminal interface until it is opened, or until the field holds a value other than its default: for a field few runtimes set. |

```python
class SandboxConfig(Config):
    endpoint: str = Field(json_schema_extra=hints(label="Endpoint", order=0))
    api_key: str = Field(default="", json_schema_extra=hints(label="API key", order=1, secret=True))
```

Two keys of a runtime are hmz's and never reach the driver: `fallback`, the runtimes an
environment moves to in order when this one cannot hold it, each `<driver>:<runtime>`; and
`workdir`, the directory an `-e` naming the runtime with no path works in.

```toml [settings.toml]
[machines.sandbox.small]
endpoint = "https://small.sandbox.example.com"
api_key = "sk-..."
fallback = ["sandbox:big"]

[machines.sandbox.big]
endpoint = "https://big.sandbox.example.com"
api_key = "sk-..."
```

### OpenRequest

What a role asks of the machine `open` brings up:

| Field | Meaning |
| --- | --- |
| `name` | The machine's own name, unique to this role of this run. `open` is idempotent by it: asked again under one name, it answers the same machine, even from another process. |
| `machine` | The runtime's name, as `config.name` says it. |
| `role` | The flow's role it is for, or `""` for the run's own workspace. |
| `workdir` | The directory on the machine the environment works in: absolute, or `~/…` for under the home of whoever the machine runs commands as. It must exist once `open` answers. |
| `cpu_count`, `memory`, `gpu_count`, `gpu_memory` | What the role asks for; `0` asks for none, which is no limit, not a limit of 0. Memory in bytes. |
| `image` | The image the role declares, or `""` for the runtime's own. |
| `needs` | What the machine must allow besides amounts: `ptrace`, for a harness supervised there. |
| `labels` | What to mark the machine with, besides what the driver marks it with itself. |
| `progress` | `None`, or a function to call with a line at a time about how bringing the machine up goes -- an image pulled, a place in a queue. Shown to whoever waits. |

### Sandbox

What `open` answers: the machine, and how to reach it.

| Field | Meaning |
| --- | --- |
| `handle` | What the driver knows the machine by. `close` and `exec` are given this alone, possibly in another process than the one that opened it, so it must say everything they need: a container's name and its daemon, a job and its cluster. |
| `target` | How coganchor reaches the machine, below. |
| `workdir` | The directory the environment works in, absolute or `~/…`. |
| `resources` | What the machine was given, as a flow's resource mixins read it. |
| `managed` | Whether hmz brought the machine up and so takes it down on close. Default `True`; `False` for a machine the runtime names, such as an ssh host, which close leaves running. |
| `mirrored` | Whether an agent anchored to a machine hmz did not bring up still works in a mirror of its own, as on a machine it brought up. Set it for a machine whose files may be this machine's at the same paths. Without it, hmz compares the two directories before a turn and mirrors apart where they are, or may be, the same one. |
| `path` | Directories put ahead of the machine's own `PATH` for an agent's CLI installed there, each absolute or `~/…`. Default none. |

`target` is any target coganchor reads. Once the machine is reached, files, commands and
terminals there go over an anchor coganchor ships through that target: the machine needs
`/bin/sh` and Linux or macOS, nothing else.

| Target | Reaches |
| --- | --- |
| `local` | This machine, with no anchor: hmz runs commands and touches files here directly. |
| `ssh://[user@]host[:port][?KEYWORD=VALUE&…]` | A host over the system `ssh`. |
| `docker://<container>[@<endpoint>]` | A container on a docker daemon. |
| `apple-container://<name>`, `slurm://<job>` | An Apple container, a Slurm job. |
| `exec://<name>?argv=<word>&argv=<word>…` | Any machine a command line enters: the `argv` words, URL-quoted, are put in front of every command run there. See [A machine a command line enters](#a-machine-a-command-line-enters). |
| `exec` | For a `CanExec` driver: hmz spells it as an `exec://` target whose prefix is its bridge. See [A machine only an SDK reaches](#a-machine-only-an-sdk-reaches). |

The full spelling of each is in [Target spellings](../reference/environments.md#target-spellings).

Answer the sandbox once its platform says it is up: hmz reaches it and its `workdir` through
coganchor itself, before anything of the run starts there. A machine it cannot reach, or one
without that directory, counts as one that refused: hmz closes the sandbox where it is `managed`,
and moves the role down the runtime's `fallback` list.

A field of `resources` the driver leaves unset is read off the machine once it is reached.
Set what you limited and leave the rest: a container given `--memory` and no `--cpus` says
`memory` alone, and its CPU count is what the machine has. Leave `resources` out altogether
and everything is measured.

### Check

What `check` answers:

| Field | Meaning |
| --- | --- |
| `ok` | Whether a machine can be brought up from the runtime now. |
| `message` | One line: what was found, or why it is not usable. |
| `resources` | What the runtime may hand out all told, or `None` where that cannot be asked. |
| `details` | What else was found, for the settings page: `version` (the platform's, a string), `short` (lines saying what the runtime is to hand out and has not got), `gpus` (every GPU listed, by id), `usable` (those that answer, or `null`), `runtimes` (what a machine may run under, the default first), `home` (the login's home) and `nodes` (the hosts that may take a machine). Anything else is passed over. |

### Errors

A driver raises the errors of `hmz.envdrivers`. What a flow then catches is the error of
`hmz.flows` of the same name, as for every other environment's failure. An error of `hmz.flows`
itself is none of a driver's: raised by one, it reaches the flow as an `EnvError`.

| Error | When |
| --- | --- |
| `ResourceUnmet` | The runtime has not got what the role asks, or not left: name what is short and who holds it. hmz moves the role down the runtime's `fallback` list. |
| `EnvUnavailable` | No machine can be had: the platform is not there, the image will not start, the machine is gone. |
| `EnvConnectionError` | What the runtime names cannot be reached, or will not take the credentials. |

Anything else a driver raises reaches the flow as an `EnvError` naming the exception.

### Cancelling and waiting

`open` may take as long as the machine takes -- a job queued for an hour -- and is cancelled
when the run is stopped. A cancelled `open` must leave nothing running that a later `close` or
`sweep` would not find: label the machine before it starts, or take it down in an
`except asyncio.CancelledError` before raising again. Call `req.progress` with each step a
person waiting would want to see. A cancelled `exec` kills the command on the machine before it
returns.

## How hmz runs a driver

A driver runs in a process of its own, never inside the daemon: hmz starts it the first time a
workspace, a chat or a command asks something of the driver, speaks JSON-RPC 2.0 with it over
its standard input and output, and ends it with whatever asked. What the driver prints goes to
that process's log, so report how opening goes with `req.progress`, and anything else with
`logging`, never `print`. A process that dies fails the calls it had not answered, and the next
call starts another.

A package of format `"0"`, as in this guide, is imported by hmz's own Python driver host. One of
format `"1"` names a program instead, in any language, that speaks the same calls:
see [A driver that is a program](#a-driver-that-is-a-program).

- Its top-level module is imported from its own directory, and that directory and the site its
  `dependencies` are installed into go last on the module path, after hmz's own: nothing a
  driver ships hides a module hmz imports. Name your modules after the driver
  (`sandbox_driver`, not `driver`).
- What else it imports comes by `dependencies` alone. That process and the bridge heed no variable
  that Python reads, `PYTHONPATH` among them; the programs they start are given each as it is.
- `dependencies` are installed with `uv pip install --target` into a site of the driver's own
  under `~/.cache/hmz/envdrivers/<id>/`, once per set of requirements and Python. Where the
  daemon's `PATH` has no `uv`, the `pip` of the Python that hosts drivers installs them. `hmz driver env install` prepares them. If missing, they are
  installed when the active package is first loaded.
- One instance of your class lives in each such process, and every one of its methods is
  called on one event loop of hmz's, on a thread of its own: a lock or a subprocess your
  driver makes in one call is the same loop's in the next. It may remember what it brought
  up, but must not rely on it: `close` may be called on a machine another process opened.
- A driver that loaded is kept for as long as its process runs. Edit it, or install it again,
  and a run under way goes on with the driver as it was.
- A `CanExec` driver's machines are reached through its *bridge*: a process coganchor runs
  for every command there, which loads the driver again and calls `exec`. The host passes
  the selected package and its dependency site, the runtime name and the handle. Python
  starts with `-P`, so that it does not prepend the working directory to the module search path,
  and with `-E`.

### A driver that is a program

With `format = "1"`, `[exec] command` names the program that is the driver. hmz starts it in the
package's directory and writes to its standard input, one JSON object a line, the calls that
[`protocol/envdriver/openrpc.json`](https://github.com/humanfia/humanize/blob/main/protocol/envdriver/openrpc.json)
states: `driver.hello` first, then `env.open`, `env.close`, `env.check` and the rest. It
answers on its standard output, and logs on its standard error.

```toml [hmz.toml]
format = "1"
type = "env-driver"
id = "sandbox"
name = "My sandbox"

[exec]
command = ["./bin/sandbox-driver"]
setup = ["make", "build"]              # run once, as it is installed

[driver]
env-mixins = ["cpu", "memory"]
pool = "compute"
```

It has no `object`, `dependencies` or `requires-python`. A driver whose machine no command line
reaches also gives `[exec] exec-command`, which hmz starts as
`<exec-command...> <handle> -- <argv...>` for each command there. Everything else in this guide
holds for it as well, method for method.

Where `command` is a script that starts the real driver, end it with `exec`. `hmz run
--profile-environment` may otherwise record the driver itself as a program of the run.

## Sharing a runtime between runs

A runtime that hands out a pool of machines -- a docker daemon, a cluster -- is shared between
every run on this machine that asks it. `hmz.envdrivers.sharing` does that accounting for any
driver:

| Helper | Use |
| --- | --- |
| `held_async(driver, runtime)` | Holds a lock on the runtime against every other run here, for as long as the block runs (`held` for a thread). |
| `allocation(name, labels)` | Reads what a running machine holds off its labels. |
| `stale(allocation)` | Whether a run which died left it: brought up on this host, by this user, by a process of hmz's now gone. |
| `shared(asked, has, held, where=..., role=...)` | The share this role gets of what is left, as a `Share`; or `ResourceUnmet` naming everything short and who holds it. |
| `labels(provider, role, share, extra)` | What to label the machine with, so that the next run counts it and `stale` can tell. |

The pattern: hold the runtime, list its machines, take `stale` ones out, work out the share,
bring the machine up labelled with it, let go. `sweep` lists the runtime's machines and takes
down the `stale` ones.

## A machine a command line enters

The first worked example, `dexec`, brings up a container of its own per environment and reaches
it through `docker exec -i`. The same shape fits any platform with a command that runs a
command inside a machine: `podman exec -i`, `kubectl exec -i`, `incus exec`. `open` answers an
`exec://` target whose `argv` words are that command line, and coganchor ships its anchor
through it like any other command.

```toml [hmz.toml]
format = "0"
type = "env-driver"
id = "dexec"
name = "Docker exec"
description = "A container of its own per environment, reached through `docker exec -i`."

[driver]
object = "dexec_driver:DexecDriver"
env-mixins = ["cpu", "memory", "image"]
pool = "compute"
here-default = true
```

```python [dexec_driver.py]
"""A container of its own per environment, reached through `docker exec -i`: an `exec://` driver.

The first worked example of `docs/builder/env-drivers.md`, written the way a driver reached
through any command-line prefix is -- `podman exec -i`, `kubectl exec -i`, `incus exec`: what
it brings up is a machine some command line enters, so its sandbox's target is an `exec://`
target whose `argv` words are that command line, and coganchor puts them in front of every
command it runs there. Nothing of hmz is in the container but what coganchor ships through the
prefix itself.

`open` pulls the role's image (else the runtime's) where the daemon has not got it, then holds
the runtime against every other run on this machine while it works out what is left of the
daemon's CPUs and memory, and starts a container sized to what the role asks, labelled by
:func:`hmz.envdrivers.sharing.labels` with what it took and whose it is; asked again under one
name, it answers the container already running under it. `close` removes it, by its handle
alone; `sweep` removes those a run that died left; `check` asks the daemon its version.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
from typing import cast
from urllib.parse import quote

from pydantic import Field

from hmz.envdrivers import (
    Check,
    Config,
    EnvConnectionError,
    EnvUnavailable,
    OpenRequest,
    Resources,
    ResourceUnmet,
    Sandbox,
    hints,
    sharing,
)

#: The driver, as `-e` names it and its lock is kept under.
ID = "dexec"

#: What every container of this driver is called first: what `sweep` looks for.
PREFIX = "dexec-"

#: How long one `docker` command is given, but a pull, which takes as long as it takes.
PATIENCE = 120.0


class DexecConfig(Config):
    """One runtime: the image a container starts from, and the `docker` that starts it."""

    image: str = Field(
        default="python:3.12-slim",
        json_schema_extra=hints(label="Image", order=0),
    )
    docker: str = Field(
        default="docker",
        json_schema_extra=hints(label="docker program", order=1, file=True),
    )


async def _docker(
    docker: str, *argv: str, patience: float | None = PATIENCE
) -> tuple[int, str, str]:
    """Runs `docker` once: its status, output and error. Cancelled, it kills it.

    Raises:
      EnvConnectionError: If `docker` cannot be run, or does not answer in time.
    """
    try:
        process = await asyncio.create_subprocess_exec(
            docker,
            *argv,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except OSError as error:
        raise EnvConnectionError(f"cannot run {docker}: {error}") from error
    try:
        out, err = await asyncio.wait_for(process.communicate(), patience)
    except TimeoutError:
        raise EnvConnectionError(f"{docker} {argv[0]} did not answer") from None
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
    return process.returncode or 0, out.decode().strip(), err.decode().strip()


def _named(name: str) -> str:
    """The container of the machine `open` is asked for under `name`: one name, one container."""
    return PREFIX + hashlib.blake2b(name.encode(), digest_size=6).hexdigest()


def _provider(config: DexecConfig) -> str:
    """The runtime, as its containers' labels and its lock name it."""
    return config.name or "default"


async def _ours(config: DexecConfig) -> list[sharing.Allocation]:
    """What each container of this driver on the runtime holds, read off its labels."""
    status, out, _ = await _docker(
        config.docker,
        "ps",
        "--all",
        "--quiet",
        f"--filter=name={PREFIX}",
        f"--filter=label={sharing.PROVIDER}={_provider(config)}",
    )
    if status or not out:
        return []
    status, out, _ = await _docker(
        config.docker,
        "inspect",
        "--format={{.Name}}\t{{json .Config.Labels}}",
        *out.split(),
    )
    held: list[sharing.Allocation] = []
    for line in out.splitlines() if not status else []:
        name, _, labels = line.partition("\t")
        marks = cast("dict[str, str]", json.loads(labels) or {})
        held.append(sharing.allocation(name.lstrip("/"), marks))
    return held


class DexecDriver:
    """Containers on a docker daemon, each entered through `docker exec -i`."""

    config = DexecConfig

    async def open(self, config: DexecConfig, req: OpenRequest) -> Sandbox:
        """Starts the role's container, or answers the one already running under its name."""
        if not req.workdir.startswith(("/", "~")):
            raise EnvUnavailable(f"dexec: {req.workdir!r} is neither absolute nor ~/…")
        name = _named(req.name)
        status, running, _ = await _docker(
            config.docker, "container", "inspect", "--format={{.State.Running}}", name
        )
        if status or running != "true":
            await _docker(config.docker, "rm", "--force", name)
            await self._started(config, req, name)
        try:
            await self._made(config, req, name)
        except BaseException:
            # Never left running for nobody: no sandbox is answered, so no close comes.
            with contextlib.suppress(EnvConnectionError):
                await asyncio.shield(_docker(config.docker, "rm", "--force", name))
            raise
        prefix = (config.docker, "exec", "-i", name)
        # What the container was limited to is said; what it was not -- its CPUs, with no
        # `--cpus` -- is left unset, and read off the machine once it is reached.
        given = {
            key: value
            for key, value in (("cpu_count", req.cpu_count), ("memory", req.memory))
            if value
        }
        return Sandbox.model_validate(
            {
                "handle": f"{name}@{config.docker}",
                "target": f"exec://{name}?"
                + "&".join(f"argv={quote(word, safe='')}" for word in prefix),
                "workdir": req.workdir,
                **({"resources": given} if given else {}),
            }
        )

    async def _started(self, config: DexecConfig, req: OpenRequest, name: str) -> None:
        """Starts the container with its share of the runtime, holding the runtime meanwhile."""
        role = req.role or "the environment"
        if req.gpu_count:
            raise ResourceUnmet(
                f"dexec hands out no GPU, and {role!r} asks for {req.gpu_count}"
            )
        image = req.image or config.image
        status, _, _ = await _docker(config.docker, "image", "inspect", image)
        if status:
            # Pulled before the runtime is held, for as long as it takes: nobody waits on it.
            if req.progress is not None:
                req.progress(f"pulling {image}")
            status, _, err = await _docker(
                config.docker, "pull", "--quiet", image, patience=None
            )
            if status:
                raise EnvUnavailable(f"dexec cannot pull {image}: {err}")
        async with sharing.held_async(ID, _provider(config)):
            has = await self.check(config)
            if not has.ok or has.resources is None:
                raise EnvConnectionError(f"dexec@{_provider(config)}: {has.message}")
            live: list[sharing.Allocation] = []
            for one in await _ours(config):
                if sharing.stale(one):
                    await _docker(config.docker, "rm", "--force", one.name)
                else:
                    live.append(one)
            share = sharing.shared(
                sharing.Asked(req.cpu_count, req.memory),
                sharing.Has(has.resources.cpu_count, has.resources.memory),
                live,
                where=f"{ID}@{_provider(config)}",
                role=role,
            )
            labels = sharing.labels(_provider(config), req.role, share, req.labels)
            argv = ["run", "--detach", "--init", "--name", name]
            argv += [f"--label={key}={value}" for key, value in labels.items()]
            if share.cpus:
                argv += ["--cpus", f"{share.cpus:g}"]
            if share.memory:
                argv += ["--memory", str(share.memory)]
            if "ptrace" in req.needs:
                argv += ["--cap-add", "SYS_PTRACE"]
            if req.progress is not None:
                req.progress(f"starting {name} from {image}")
            try:
                status, _, err = await _docker(
                    config.docker, *argv, image, "sleep", "infinity"
                )
            except BaseException:
                # Given up on, or no answer, while it starts: whatever the daemon made of
                # it is taken down, never left running for nobody.
                with contextlib.suppress(EnvConnectionError):
                    await asyncio.shield(_docker(config.docker, "rm", "--force", name))
                raise
        if status:
            raise EnvUnavailable(f"dexec cannot start {image}: {err}")

    async def _made(self, config: DexecConfig, req: OpenRequest, name: str) -> None:
        """Makes the workdir in the container: it is there once `open` answers.

        `~` there is the home of whoever `docker exec` runs commands as, which is how hmz
        reads it too.
        """
        home = not req.workdir.startswith("/")
        status, _, err = await _docker(
            config.docker,
            "exec",
            name,
            "sh",
            "-c",
            'mkdir -p -- "$HOME/$1"' if home else 'mkdir -p -- "$1"',
            "sh",
            req.workdir[1:].lstrip("/") if home else req.workdir,
        )
        if status:
            raise EnvUnavailable(f"dexec: cannot make {req.workdir} in {name}: {err}")

    async def close(self, sandbox: Sandbox) -> None:
        """Removes the container; one already gone is closed."""
        name, _, docker = sandbox.handle.partition("@")
        await _docker(docker or "docker", "rm", "--force", name)

    async def sweep(self, config: DexecConfig) -> None:
        """Removes every container of this driver a run that died left on the runtime."""
        async with sharing.held_async(ID, _provider(config)):
            for one in await _ours(config):
                if sharing.stale(one):
                    await _docker(config.docker, "rm", "--force", one.name)

    async def check(self, config: DexecConfig) -> Check:
        """Asks the docker daemon its version, and the CPUs and memory it has."""
        try:
            status, out, err = await _docker(
                config.docker,
                "info",
                "--format={{.ServerVersion}}\t{{.NCPU}}\t{{.MemTotal}}",
            )
        except EnvConnectionError as error:
            return Check(ok=False, message=str(error))
        version, _, rest = out.partition("\t")
        cpus, _, memory = rest.partition("\t")
        if status or not (cpus.isdecimal() and memory.isdecimal()):
            return Check(ok=False, message=err or "docker did not answer")
        return Check(
            ok=True,
            message=f"Docker {version}",
            resources=Resources(cpu_count=int(cpus), memory=int(memory)),
            details={"version": version},
        )
```

It pulls the image before it holds the runtime, for as long as that takes, reporting it through
`req.progress`. Holding the runtime, it takes down what dead runs left, works out the role's
share of what the daemon has with `sharing.shared`, and starts the container labelled with it,
so that the next run counts it. It sets `resources` only for what it limited, and takes the
container down again wherever `open` fails or is cancelled once it is started.

## A machine only an SDK reaches

The second worked example, `skybox`, is a driver for an E2B-style platform: sandboxes in
somebody's cloud that only their SDK talks to. No command line enters them, so `open` answers
`target="exec"` and the driver is a `CanExec`: hmz reaches each sandbox through its bridge,
which calls `exec` for every command coganchor runs there -- the anchor itself among them, which
reads and writes for as long as the environment is open. `exec` streams both ways: it feeds
`stdin` to the command as it comes and awaits `stdout` and `stderr` with each chunk.

The bridge is handed the handle and not the runtime's settings, so `open` keeps what `exec`
needs -- the endpoint and the API key -- in a file of this user's alone, and the handle is that
file's path. The key never shows in a list of processes.

```toml [hmz.toml]
format = "0"
type = "env-driver"
id = "skybox"
name = "Skybox"
description = "Sandboxes of a platform only its SDK talks to, each command run through the SDK."
# A real driver names its platform's SDK here, installed into a site of its own:
# dependencies = ["e2b>=1.5"]

[driver]
object = "skybox_driver:SkyboxDriver"
env-mixins = []
pool = "none"
```

```python [skybox_driver.py]
"""Sandboxes of a platform only its SDK reaches, each command run through it: a `CanExec` driver.

The second worked example of `docs/builder/env-drivers.md`, written the way a driver for an
E2B-style platform is: no command line enters its sandboxes, so `open` answers the target
`exec`, and hmz reaches the sandbox through its bridge -- a process that loads this module and
calls :meth:`SkyboxDriver.exec` for each command coganchor runs there. The SDK here is
`skysdk`, a stand-in beside this module that runs offline; a real driver imports its
platform's and names it under `dependencies` in its `hmz.toml`.

The bridge is a process of its own, started by coganchor, handed the package, the runtime's
name and the sandbox's handle and nothing else: not the runtime's settings. So `open` keeps what
`exec` and `close` need -- the endpoint, the API key, the sandbox's id -- in a file of this
user's alone, and the handle is that file's path: the key never shows in a list of processes.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import shlex
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import Field
from skysdk import AsyncSandbox, AuthenticationError, NotFoundError

from hmz.envdrivers import (
    Check,
    Config,
    EnvConnectionError,
    EnvUnavailable,
    OpenRequest,
    Sandbox,
    Sink,
    hints,
    sharing,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterable, AsyncIterator, Sequence

#: The label a sandbox carries the name `open` was asked under in: what makes `open` idempotent.
NAME = "skybox.name"


class SkyboxConfig(Config):
    """One account of the platform: where it is, the key it takes, what sandboxes start from."""

    endpoint: str = Field(json_schema_extra=hints(label="Endpoint", order=0))
    api_key: str = Field(
        default="", json_schema_extra=hints(label="API key", order=1, secret=True)
    )
    template: str = Field(
        default="base", json_schema_extra=hints(label="Template", order=2)
    )


def _records() -> Path:
    """Where what a sandbox is reached by is kept: this user's alone."""
    state = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    at = Path(state) / "skybox"
    at.mkdir(mode=0o700, parents=True, exist_ok=True)
    return at


def _kept(config: SkyboxConfig, sandbox_id: str) -> str:
    """Keeps what a sandbox is reached by; the path it is kept at, which is the handle."""
    record = _records() / f"{sandbox_id}.json"
    said = {"endpoint": config.endpoint, "api_key": config.api_key, "id": sandbox_id}
    descriptor = os.open(record, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w") as held:
        json.dump(said, held)
    return str(record)


def _read(handle: str) -> dict[str, str]:
    """What a sandbox is reached by, as :func:`_kept` kept it."""
    return json.loads(Path(handle).read_text())


def _there(endpoint: str) -> bool:
    """Whether the stand-in's platform is there: a directory. A real SDK pings its API."""
    return Path(endpoint).is_dir()


def _forget(handle: str) -> None:
    """Throws away what a sandbox gone was reached by."""
    Path(handle).unlink(missing_ok=True)


async def _connected(handle: str) -> AsyncSandbox:
    """The sandbox a handle names.

    Raises:
      EnvUnavailable: If it is gone.
      EnvConnectionError: If the platform will not have the key.
    """
    try:
        said = _read(handle)
        return await AsyncSandbox.connect(
            said["id"], endpoint=said["endpoint"], api_key=said["api_key"]
        )
    except (OSError, ValueError, KeyError, NotFoundError) as error:
        raise EnvUnavailable(f"skybox: the sandbox of {handle} is gone") from error
    except AuthenticationError as error:
        raise EnvConnectionError(f"skybox: {error}") from error


def _under_home(workdir: str) -> str:
    """A workdir as `mkdir` in the home takes it: `~/a` is `a`, and an absolute one itself."""
    return workdir if workdir.startswith("/") else workdir[1:].lstrip("/") or "."


async def _nothing() -> AsyncIterator[bytes]:
    """No input at all."""
    return
    yield b""


async def _dropped(data: bytes) -> None:
    """Output nobody reads."""
    del data


class SkyboxDriver:
    """Sandboxes of the platform, one per environment."""

    config = SkyboxConfig

    async def open(self, config: SkyboxConfig, req: OpenRequest) -> Sandbox:
        """Creates the role's sandbox, or answers the one already created under its name."""
        try:
            running = await AsyncSandbox.list(
                endpoint=config.endpoint, api_key=config.api_key
            )
            found = next(
                (one for one in running if one.metadata.get(NAME) == req.name), None
            )
            if found is not None:
                sandbox = await AsyncSandbox.connect(
                    found.sandbox_id, endpoint=config.endpoint, api_key=config.api_key
                )
            else:
                if req.progress is not None:
                    req.progress(f"creating a sandbox from {config.template}")
                share = sharing.Share(cpus=None, memory=None)
                labels = sharing.labels(config.name, req.role, share, req.labels)
                sandbox = await AsyncSandbox.create(
                    endpoint=config.endpoint,
                    api_key=config.api_key,
                    template=config.template,
                    metadata={**labels, NAME: req.name},
                )
            handle = _kept(config, sandbox.sandbox_id)
            # The workdir is there once `open` answers: a sandbox starts empty, so it is made,
            # `~` the sandbox's own home -- which is how hmz reads it there too.
            status = await self.exec(
                handle,
                ["sh", "-c", 'cd && mkdir -p -- "$1"', "sh", _under_home(req.workdir)],
                _nothing(),
                _dropped,
                _dropped,
            )
        except AuthenticationError as error:
            raise EnvConnectionError(f"skybox@{config.name}: {error}") from error
        except (OSError, NotFoundError) as error:
            raise EnvUnavailable(f"skybox@{config.name}: {error}") from error
        if status:
            # Never left running for nobody: no sandbox is answered, so no close comes.
            await sandbox.kill()
            _forget(handle)
            raise EnvUnavailable(f"skybox@{config.name}: cannot make {req.workdir}")
        return Sandbox(handle=handle, target="exec", workdir=req.workdir)

    async def exec(
        self,
        handle: str,
        argv: Sequence[str],
        stdin: AsyncIterable[bytes],
        stdout: Sink,
        stderr: Sink,
    ) -> int:
        """Runs a command in the sandbox through the SDK, streaming both ways."""
        sandbox = await _connected(handle)
        command = await sandbox.commands.run(
            shlex.join(argv), on_stdout=stdout, on_stderr=stderr
        )

        async def feed() -> None:
            with contextlib.suppress(OSError):
                async for chunk in stdin:
                    await sandbox.commands.send_stdin(command.pid, chunk)
                await sandbox.commands.close_stdin(command.pid)

        feeding = asyncio.ensure_future(feed())
        try:
            return (await command.wait()).exit_code
        finally:
            # Cancelled -- whoever ran the bridge is gone -- it is killed in the sandbox.
            feeding.cancel()
            await command.kill()

    async def close(self, sandbox: Sandbox) -> None:
        """Kills the sandbox; one already gone is closed."""
        with contextlib.suppress(EnvUnavailable, EnvConnectionError):
            await (await _connected(sandbox.handle)).kill()
        _forget(sandbox.handle)

    async def sweep(self, config: SkyboxConfig) -> None:
        """Kills every sandbox of this user's whose run died, as their labels tell."""
        try:
            running = await AsyncSandbox.list(
                endpoint=config.endpoint, api_key=config.api_key
            )
        except (AuthenticationError, OSError):
            return  # opening says why
        for one in running:
            if sharing.stale(sharing.allocation(one.sandbox_id, one.metadata)):
                with contextlib.suppress(NotFoundError, OSError):
                    left = await AsyncSandbox.connect(
                        one.sandbox_id, endpoint=config.endpoint, api_key=config.api_key
                    )
                    await left.kill()
                _forget(str(_records() / f"{one.sandbox_id}.json"))

    async def check(self, config: SkyboxConfig) -> Check:
        """Asks the platform for its sandboxes, which takes the key."""
        if not _there(config.endpoint):
            return Check(ok=False, message=f"there is no platform at {config.endpoint}")
        try:
            running = await AsyncSandbox.list(
                endpoint=config.endpoint, api_key=config.api_key
            )
        except (AuthenticationError, OSError) as error:
            return Check(ok=False, message=str(error))
        return Check(ok=True, message=f"{len(running)} sandboxes running")
```

`skysdk` here is a stand-in shaped after E2B's `AsyncSandbox` (`create`, `connect`, `list`,
`kill`, and `commands.run` with `send_stdin`), whose sandboxes are directories on this machine,
so that the example runs with no account. A real driver imports its platform's SDK and names it
under `dependencies`. The stand-in streams bytes; an SDK whose streams are text must carry
bytes some other way, such as base64, since what coganchor sends is binary.

Both examples, with the stand-in SDK, are in
[`tests/e2e/envdrivers/`](https://github.com/humanfia/humanize/tree/main/tests/e2e/envdrivers), and
`tests/e2e/test_env_drivers.py` installs and runs them.

## Try a driver

Install it, then name it on `-e`. A path to a directory or archive starts with `./`, `../` or
`/`:

```sh
hmz driver env install ./drivers/dexec
hmz driver env install ./drivers/skybox
hmz driver env list
```

```text
installed dexec current
installed skybox current
Env drivers
  apple-container  builtin
  dexec            user     current
  docker           builtin
  local            builtin
  skybox           user     current
  slurm            builtin
  ssh              builtin
  swarm            builtin
```

A flow of one environment role, in `.hmz/flows/probe/` of a workspace:

```python [.hmz/flows/probe/__init__.py]
from hmz.flows import Env, FilesEnvMixin, ShellEnvMixin, flow


class Box(Env, ShellEnvMixin, FilesEnvMixin):
    """Wherever `-e box=` says."""


@flow
async def probe(task: str, box: Box) -> None:
    """Say what the box is, and write a file there."""
    _, system, _ = await box.exec(["uname", "-sm"], check=True)
    await box.write("note.txt", b"written there")
    print(system.strip(), "-", (await box.read("note.txt")).decode())
```

```toml [.hmz/flows/probe/hmz.toml]
format = "0"
type = "flow"
id = "probe"
name = "Probe"

[entries.probe]
function = "__init__:probe"
```

`dexec` says `here-default = true`, so it needs no runtime saved. `skybox` does not, so save one
first. The stand-in's platform is a directory, here `/srv/skybox`, holding its key in `api-key`:

```toml [settings.toml]
[machines.skybox.lab]
endpoint = "/srv/skybox"
api_key = "sky-test-key"
```

```sh
hmz run -f @local/probe -e box=dexec/work -p budget.duration=10m "probe"
hmz run -f @local/probe -e box=skybox@lab/~/work -p budget.duration=10m "probe"
```

```text
Linux aarch64 - written there
Darwin arm64 - written there
```

The first ran in a Linux container on Docker Desktop; the second on the Mac itself, under the
sandbox's own home, through the bridge.

## Type a role to one driver

A role that only makes sense on your driver is typed as a `DriverEnv` subclass setting
`driver` to its id, and a pool of them as a `DriverEnvPool[E]`:

```python
from hmz.flows import DriverEnv, DriverEnvPool, ComputeEnvPoolMixin, CPUEnvMixin


class Cell(DriverEnv, CPUEnvMixin):
    driver = "dexec"
    cpu_count = 1


class Cells(DriverEnvPool[Cell], ComputeEnvPoolMixin):
    max_cpu_count = 1
    total_cpu_count = 2
```

`-e cells=dexec/pool` fills it, and `-e` naming another driver is refused before the run starts.
A `DriverEnv` already has a shell, files, temporary copies and scratch directories. It may
declare only the mixins the driver's `env-mixins` lists, and a pool only the caps its `pool`
allows: `compute` takes `ComputeEnvPoolMixin` and below, not `GPUEnvPoolMixin`. A flow naming a
driver nobody has installed, or a mixin its driver does not serve, is refused with
`FlowDefinitionError` when it is read. See
[Driver-typed roles](../reference/environments.md#driver-typed-roles).

## Publish and install

A project can keep sources in `.hmz/envdrivers/`. Listing reads their manifests and
shows them as skipped. Review the code before running
`hmz driver env install ./.hmz/envdrivers/ID`. This installs an independent copy
for all projects. It must contain no symbolic links or local dependency references.
Reinstall after edits: what is running already goes on with the previous copy.

Active drivers are found in three places. Of two drivers of one id, the nearer wins:

| Place | Where | How it gets there |
| --- | --- | --- |
| `user` | `~/.local/share/hmz/envdrivers/` | `hmz driver env install` of a path or URL. |
| `flowverse` | `~/.local/share/hmz/flowverses/<verse>/envdrivers/` | `hmz driver env install @<verse>/<id>`. |
| `builtin` | Inside hmz | Shipped with it. |

`hmz driver env install` takes:

| Source | Example |
| --- | --- |
| A directory | `hmz driver env install ./sandbox-driver` |
| An archive (`.zip`, `.tar`, `.tar.gz`, `.tgz`, `.tar.xz`) | `hmz driver env install ./sandbox-driver.tar.gz` |
| A git repository | `hmz driver env install git+https://github.com/alex/sandbox-driver@v1.0.0` |
| An archive's URL | `hmz driver env install https://example.com/sandbox-driver.tar.gz` |
| A flowverse's entry | `hmz driver env install @team/sandbox --version v1.0.0` |

Installing copies the driver in place of one installed under the same id, with
its dependencies; `hmz driver env rm <id>` takes it away. Neither runs while an epic is going.

To publish one in a flowverse, put the driver's directory, or a ref to it naming its
repository, in the flowverse's `flows` directory beside its flows:

```toml [flows/sandbox/hmz.toml]
format = "0"
type = "ref"

[ref]
of = "env-driver"
url = "git+https://github.com/alex/sandbox-driver"
```

A ref's versions are its repository's `v<semver>` tags, as a ref to a flow has them. See
[Publish and version a flow](publishing.md).

## Read hmz's own

hmz's own drivers are short reads, in
[`packages/hmz-drivers/`](https://github.com/humanfia/humanize/tree/main/packages/hmz-drivers), a directory each:

| Driver | Read it for |
| --- | --- |
| `local` | The smallest there is: `target="local"`, `managed=False`, nothing brought up, everything measured. |
| `ssh` | A machine the runtime names (`managed=False`), `discover` reading an ssh config, `address` reading `[user@]host[:port]`, and a `check` that runs a probe down the same road. |
| `docker` | Sharing a daemon between runs with `sharing`, GPUs, `sweep`, and a `check` that fills `details`. |
| `swarm` | Waiting for a scheduler to place a task, reporting each step through `req.progress`. |
| `apple-container` | A compute-only pool: no GPUs, and a role asking for one refused. |
| `slurm` | An `open` that waits in a queue for as long as it takes, and is cancelled cleanly. |

## Next

- [Environment roles](environments.md): declare the environments a flow works in.
- [Pools](pools.md): acquire environments as the flow goes.
- [`hmz.toml`](../reference/hmz-toml.md#env-driver): every key of a driver's `hmz.toml`.
- [Environments and runtimes](../reference/environments.md): the `-e` grammar and target spellings.
