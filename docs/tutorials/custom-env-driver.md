---
title: Plug in your own env driver
description: Write a small env driver that gives each environment a fresh directory of its own, install it, check it, and run a flow in it.
---

# Plug in your own env driver

Write an env driver of your own, the kind of machine an environment is brought up on, and
run a flow in it. Yours gives each environment a fresh directory of its own on this machine
and removes it when the environment closes, so it needs no Docker, no server and no account.
By the end you will have seen Humanize find your driver, check a runtime of it, and run a
command and write a file in the directory it brought up.

## What you need

- `hmz` installed. See
  [Finish your first task in the terminal](/tutorials/first-task-terminal). No coding agent
  is needed: nothing here runs one.
- A project folder, such as `~/shop`. An empty folder works too.
- Enough Python to read an `async` method.

## 1. Create the driver package

A driver is a directory with an `hmz.toml` at its root and a Python module beside it. Put it
under `.hmz/envdrivers/` of your project. You will install it after writing the module.

```sh
cd ~/shop
mkdir -p .hmz/envdrivers/scratch
```

Describe the driver in `.hmz/envdrivers/scratch/hmz.toml`:

```toml [hmz.toml]
format = "0"
type = "env-driver"
id = "scratch"
name = "Scratch directory"
description = "A fresh directory of this machine for each environment, removed when it closes."

[driver]
object = "scratch_driver:ScratchDriver"
here-default = true
```

| Key | Meaning |
| --- | --- |
| `type = "env-driver"` | This package is an env driver, not a flow. |
| `id` | What `-e` names it by: `-e box=scratch/...`. |
| `driver.object` | The class that implements it, as `<module>:<attr>`. |
| `driver.here-default` | `-e` may name no runtime, and the driver then uses its settings' defaults. |

## 2. Write the driver

Create `.hmz/envdrivers/scratch/scratch_driver.py`:

```python [scratch_driver.py]
import hashlib
import shutil
from pathlib import Path

from pydantic import Field

from hmz.envdrivers import Check, Config, EnvUnavailable, OpenRequest, Sandbox, hints


class ScratchConfig(Config):
    root: str = Field(default="~/scratch", json_schema_extra=hints(label="Root"))


class ScratchDriver:
    config = ScratchConfig

    async def open(self, config: ScratchConfig, req: OpenRequest) -> Sandbox:
        if req.workdir.split("/")[0] != "~":
            raise EnvUnavailable(f"scratch: {req.workdir!r} does not start with ~/")
        # One directory per name: asked again under the same name, the same one.
        name = hashlib.sha256(req.name.encode()).hexdigest()[:12]
        home = Path(config.root).expanduser() / name
        workdir = home / req.workdir.removeprefix("~").lstrip("/")
        workdir.mkdir(parents=True, exist_ok=True)
        return Sandbox(handle=str(home), target="local", workdir=str(workdir))

    async def close(self, sandbox: Sandbox) -> None:
        shutil.rmtree(sandbox.handle, ignore_errors=True)

    async def check(self, config: ScratchConfig) -> Check:
        root = Path(config.root).expanduser()
        if not root.is_dir():
            return Check(ok=False, message=f"{root} is not a directory")
        return Check(ok=True, message=f"new directories under {root}")
```

| Part | What it does |
| --- | --- |
| `config` | The settings a runtime of the driver takes. Here one, `root`: where the directories go. |
| `open(config, req)` | Brings a machine up for one environment and says how to reach it. `req.name` is unique to the environment; `req.workdir` is the directory it asks to work in. |
| `Sandbox` | What `open` answers. `target="local"` means this machine, reached directly. `workdir` is where the `~/…` it was asked for really is. `handle` is all `close` is given. |
| `close(sandbox)` | Takes it down again: removes the directory. Closing one already gone is not an error. |
| `check(config)` | Says whether a runtime is usable, without bringing anything up. |
| `EnvUnavailable` | The error a driver raises when no machine can be had. A flow catches it as it catches any environment's failure. |

## 3. Install and check the driver

Review the driver and install it from the project folder. The active drivers are shown below.

```sh
hmz env-drivers install ./.hmz/envdrivers/scratch
hmz env-drivers list
```

```text
Env drivers
  apple-container  builtin
  docker           builtin
  local            builtin
  scratch          user     current
  slurm            builtin
  ssh              builtin
  swarm            builtin
```

The installed copy of `scratch` has origin `user`. The project source appears separately
under skipped entries. Reinstall after editing it, then restart the daemon if it already
loaded the old copy.

## 4. Save and check a runtime

A runtime is one set of a driver's settings saved under a name. Save one called `mine` with
the default `root`, then check it:

```sh
hmz runtimes add scratch mine
hmz runtimes check scratch mine
```

```text
Saved
reached     false
said        /Users/alex/scratch is not a directory
home
cpus        0.0
memory      0
gpus        []
usable      null
gpu_memory  0
runtimes    []
version
short       []
nodes       []
```

`said` is the message your `check` returned. Make the directory and check again:

```sh
mkdir ~/scratch
hmz runtimes check scratch mine
```

```text
reached     true
said        new directories under /Users/alex/scratch
home
cpus        0.0
memory      0
gpus        []
usable      null
gpu_memory  0
runtimes    []
version
short       []
nodes       []
```

## 5. Run a flow in it

Write a small flow with one environment role, `box`, in `.hmz/flows/probe/` of the project.
It asks where it is and writes a file there:

```python [.hmz/flows/probe/__init__.py]
from hmz.flows import Env, FilesEnvMixin, ShellEnvMixin, flow


class Box(Env, ShellEnvMixin, FilesEnvMixin):
    """Wherever `-e box=` says."""


@flow
async def probe(task: str, box: Box) -> None:
    """Say where the box is, and write a file there."""
    _, where, _ = await box.exec(["pwd"], check=True)
    await box.write("note.txt", b"written there")
    print(where.strip(), "-", (await box.read("note.txt")).decode())
```

```toml [.hmz/flows/probe/hmz.toml]
format = "0"
type = "flow"
id = "probe"
name = "Probe"

[entries.probe]
function = "__init__:probe"
```

Run it with `box` on your runtime, working in `~/work`:

```sh
hmz exec -f @local/probe -e box=scratch@mine/~/work -p budget.duration=10m "probe"
```

```text
/Users/alex/scratch/57db4b37b2a3/work - written there
```

The command ran and the file was written in the directory your `open` made. When the run
ended, Humanize called `close`, so the directory is gone again:

```sh
ls ~/scratch
```

The command prints nothing. Since the driver says `here-default = true`,
`-e box=scratch/~/work`, naming no runtime, works too, with the default `root`.

## 6. See a refusal

Ask for a directory your driver does not take:

```sh
hmz exec -f @local/probe -e box=scratch@mine/srv/work -p budget.duration=10m "probe"
```

```text
hmz exec: error: scratch: '/srv/work' does not start with ~/
```

The `EnvUnavailable` your `open` raised reached you in its own words, and the run stopped.

## What you did

- Wrote an env driver package: an `hmz.toml` with `type = "env-driver"`, and a class with a
  `config`, `open`, `close` and `check`.
- Installed a copy from the project with `hmz env-drivers install`.
- Saved a runtime of it and checked it with `hmz runtimes check`.
- Ran a flow in an environment your driver brought up and took down.

## Next

- [Env drivers](/builder/env-drivers): the whole interface, sharing a runtime between runs,
  and two worked drivers, one for containers entered by a command line and one for sandboxes
  only an SDK reaches.
- [`hmz.toml`](/reference/hmz-toml#env-driver): every key of a driver's `hmz.toml`.
- [Environments and runtimes](/reference/environments): the `-e` grammar.
- [Run the work on a server or in a container](/tutorials/work-on-a-server): the drivers
  Humanize ships, used from the app.
