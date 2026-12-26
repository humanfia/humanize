---
title: Environment roles
description: Declare where a flow's agents work, run commands and read or write files there from the flow, and know what is checked before a run starts.
---

# Environment roles

An environment is a working directory on a machine. A flow declares one role for each directory it needs, and uses mixins to declare what the flow itself will do there.

![Each environment role is declared with mixins, filled by Humanize or by whoever runs the flow, and handed to the flow with only the methods its mixins grant](/diagrams/builder-environments-1.svg)

## Declare the roles

Subclass `EnvCollection` with one key per role. Type each role as `Env` or `LocalEnv`, and add mixins for the methods the flow calls on it.

::: code-group

```python [.hmz/flows/tested/__init__.py]
from hmz.flows import (
    Agent,
    AgentCollection,
    BashEnvMixin,
    Env,
    EnvCollection,
    FilesEnvMixin,
    FlowContext,
    FlowParams,
    LocalEnv,
    flow,
)


class Workspace(LocalEnv, BashEnvMixin):
    """The folder the run started in. The flow runs commands in it."""


class Reports(Env, FilesEnvMixin):
    """Where the test report is kept. The flow writes files in it."""


class Agents(AgentCollection):
    coder: Agent


class Envs(EnvCollection):
    workspace: Workspace  # filled by Humanize
    reports: Reports  # filled by whoever runs the flow


@flow(agents=Agents, envs=Envs, params=FlowParams)
async def tested(
    task: str, *, agents: Agents, envs: Envs, params: FlowParams, ctx: FlowContext
) -> str:
    """A coder does the task in the package; the flow runs the tests and files the report."""
    coder, workspace, reports = agents["coder"], envs["workspace"], envs["reports"]
    package = await workspace.derive_subdir(subdir="shop")
    session = await coder.spawn()
    with package:
        await coder.run(task, session=session)
    code, out, err = await workspace.exec(["python3", "-m", "pytest", "-q"], timeout=600)
    await reports.write("tests/latest.txt", (out + err).encode())
    return "tests pass" if code == 0 else "tests fail"
```

```toml [.hmz/flows/tested/hmz.toml]
format = "0"
type = "flow"
id = "tested"
name = "Tested"

[entries.tested]
function = "__init__:tested"
```

:::

| Role type | Who fills it |
| --- | --- |
| `LocalEnv` | Humanize, with the environment the flow itself runs in: the workspace the run started in, or the one `--flow-env` names. The user running the flow can put the role somewhere else with `-e`. |
| `Env` | The user running the flow. It can be on this machine, an ssh host, a container or a Slurm job. |
| `SshEnv`, `DockerEnv`, `SwarmEnv`, `AppleContainerEnv`, `SlurmEnv` | The user running the flow, on that driver only. See [Environments](../reference/environments.md#driver-typed-roles). |
| A `DriverEnv` subclass setting `driver = "<id>"` | The user running the flow, on the env driver installed under that id only. |
| `Env \| None = None` (or `NotRequired[...]`) | The user running the flow, or nobody. Reads as `None` when omitted. |

`with package:` makes the agents' turns work in `package`. Mixins apply only to methods the flow calls directly. An agent does not need mixins to work in an environment.

## The default environment

A turn works in the default environment. At the top of an epic, the default is the epic's workspace: the directory the epic was started in, or a new folderless one with `hmz run start --scratch`.

Use any environment handed to the flow as a context manager to make it the default until the block ends. `with` returns the environment:

```python
with envs["reports"] as reports:
    await coder.run("Summarise the last test report.", session=session)
    data = await reports.read("tests/latest.txt")
```

| Rule | What it means |
| --- | --- |
| Blocks nest. | Leaving a block restores the default that held where it was entered. |
| Tasks inherit. | A task started inside a block, such as with `asyncio.gather` or a `TaskGroup`, sees it. A block entered in one task does not change another task's default. Enter the block inside each branch to give branches different defaults. |
| `current_env()` | Returns the default environment. Raises `FlowRuntimeError` outside a flow call. |
| Called flows inherit. | A flow you call starts in your default environment at the moment of the call. |
| The inherited default grants nothing. | A called flow gets the environment with role `""` and no mixins, whatever you declared on it. Its agents can work there, but `current_env().exec(...)` raises `CapabilityNotGranted`. To run commands, the called flow declares a role. An environment entered with `with` keeps its own role and mixins. |
| `litellm` ignores it. | A `litellm` agent has no directory and works nowhere. |

## Properties on every environment

Every environment provides these without a mixin. Where it runs is the person's choice, made with `-e`; a flow never reads it.

| Name | What it is |
| --- | --- |
| `env.workdir` | The working directory for commands and relative paths, as a `PurePosixPath`: absolute, or `~/...` where the environment was given so. |
| `env.available` | Whether the machine was reachable and the workdir existed when last checked. |
| `await env.release()` | Lets go of an environment the flow derived or acquired. |

`LocalEnv` and the role types of one driver already include `ShellEnvMixin`, `FilesEnvMixin`,
`TemporaryClonedDirEnvMixin`, `ScratchDirEnvMixin` and `SubdirEnvMixin`. An `Env` role declares
the ones it uses.

## Work in a subdirectory

`derive_subdir` needs `SubdirEnvMixin`, which `ScratchDirEnvMixin`,
`TemporaryClonedDirEnvMixin` and `GitWorktreeEnvMixin` include.

Call `derive_subdir` to get an environment rooted in a subdirectory of the parent. Humanize creates the directory if it is missing. The new environment keeps its parent's role and mixins.

```python
package = await workspace.derive_subdir(subdir="shop")
with package:
    await coder.run(task, session=session)
```

`subdir` must be a relative path inside the workdir. An absolute path, or one that climbs out of the workdir with `..`, raises `ValueError`. Humanize creates the directory, and any missing above it, inside the environment's workspace (see [Read and write files](#read-and-write-files)): a symbolic link on the way that leads out of it raises `EnvPermissionDenied`, and a link at `subdir` itself must lead to a directory that exists. The new environment shares that workspace. A directory that cannot be created raises `EnvError`.

## Run a command

Add `ShellEnvMixin` to get `exec`. It runs a program in the workdir, waits for it to finish, and returns its exit status, stdout and stderr.

```python
code, out, err = await workspace.exec(["python3", "-m", "pytest", "-q"], timeout=600)
```

Pass the program and its arguments as a list to run without a shell. `timeout` is in seconds; `0` (the default) means no limit. If a command exceeds its timeout, Humanize kills it and raises `EnvCommandTimeout`. A command that cannot start raises `EnvError`. A non-zero exit status does not raise an error; check `code` instead.

Add `BashEnvMixin` (which includes `ShellEnvMixin`) to pass a shell string to `exec`, which runs as `bash -c`:

```python
code, out, err = await workspace.exec("python3 -m pytest -q 2>&1 | tail -1")
```

Passing a string to a role that only declares `ShellEnvMixin` raises `CapabilityNotGranted`.

### Set environment variables

`ShellEnvMixin` also reads and sets the environment variables its commands run with. `setenv` sets one for every later `exec` and `shell` on that environment. A value of `None` unsets the variable, even one the machine sets itself:

```python
await workspace.setenv("PYTHONHASHSEED", "0")
await workspace.setenv("http_proxy", None)
code, out, err = await workspace.exec(["python3", "-m", "pytest", "-q"])
```

`getenv` returns the value a command would get, or `None` if it would be unset. `environ` returns every variable as a `dict`. Both ask the machine, so they include its own variables as well as the ones you set:

```python
home = await workspace.getenv("HOME")
variables = await workspace.environ()
```

Variables you set belong to the environment, not to one flow call. A flow you hand the environment to runs its commands with them too. An environment derived from it, such as a subdirectory or a temporary copy, starts with a copy of them, and after that changes to one do not reach the other. They are not saved: a resumed run starts without them, and an agent's own commands in the environment do not get them.

## Read and write files

Add `FilesEnvMixin` to get `read` and `write`. A path is relative to the workdir, absolute, or under `~/` on the environment's machine.

```python
await reports.write("tests/latest.txt", (out + err).encode())
data = await reports.read("tests/latest.txt")
```

`read` returns the file's bytes. `write` replaces the file and creates any missing parent directories. A missing file raises `EnvFileNotFound`. Insufficient permissions raise `EnvPermissionDenied`.

A relative path stays inside the environment's workspace: its workdir, or for an environment from `derive_subdir`, the workspace of the environment it came from. Humanize follows a symbolic link on the way only while it stays inside, so a link that an agent working there planted cannot send the flow's reads and writes elsewhere. A `..` or a link that would lead outside raises `EnvPermissionDenied`, and nothing outside is read or written. A link with an absolute target counts as inside only when it names the workspace by the path the environment was given for it.

On this machine, Humanize finds the workspace at its path on every call. On a runtime, it holds open the directory it found at the first such call until the environment it is the workspace of (never one from `derive_subdir`, which shares it) is released or destroyed and the calls in flight through it have ended, or until that environment is closed or the connection is made again; the next such call finds it again. A directory put in the workspace's place while it is held is not seen there. Where Python cannot open a directory only to search it (it can on Linux), Humanize opens each directory on the way to read it, so a relative path through a directory you may search but not read raises `EnvPermissionDenied` there.

An absolute or `~/` path is the flow's own choice: Humanize reads or writes it as given, following every link. To use data that the workspace links to on purpose, name it by its absolute path.

## Other mixins

| Mixin | What it adds | Page |
| --- | --- | --- |
| `GitWorktreeEnvMixin` | `derive_worktree`: another worktree of the repository. | [Worktrees, clones and scratch](worktrees.md) |
| `TemporaryClonedDirEnvMixin` | A throwaway copy of the workdir. | [Worktrees, clones and scratch](worktrees.md) |
| `ScratchDirEnvMixin` | An empty directory beside the workdir. | [Worktrees, clones and scratch](worktrees.md) |
| `GitEnvMixin` | Snapshots, and rewinding to one. | [Worktrees, clones and scratch](worktrees.md) |
| `CPUEnvMixin`, `MemoryEnvMixin`, `GPUEnvMixin`, `ImageEnvMixin` | Hardware and image requirements for the machine. | [Machines and moving sessions](machines.md) |

## Fill roles when running a flow

The person running the flow sets the location for each `Env` role. A `LocalEnv` role is where the flow runs unless `-e` names it; the flow and its other `LocalEnv` roles then stay where they are. For the user guide, see [Environments](../user/environments.md).

### In the app

On the **New epic** page, find **Environment** in the **Flow setup** panel and set the **Driver** and **Directory** for each `Env` role. A driver other than this machine also has a **Runtime** to pick.

![The Environment section of the New epic page for the tested flow: the folder shop, then a row for the reports role with Driver set to This machine and Directory ~/reports](/shots/builder-environments-form.svg)

While the epic runs, open the **Epic** panel and click **Open its 3 environments** under **Environments** (the number is how many the epic holds). The Environments view lists each environment by role. Directories created with `derive_subdir` appear nested under their parent environment.

![Humanize Desktop on the Environments view of a running epic: reports, workspace, and under workspace the derived workspace#subdir(shop), selected, with the package's files in the explorer](/shots/builder-environments-view.svg)

*`workspace#subdir(shop)` is the directory the flow derived from `workspace`.*

### In the terminal

In `hmz`, run `/flow @local/tested`. The configuration sheet shows one row per agent role and per `Env` role; open **reports** to set its location.

![The terminal's sheet for the tested flow: a coder row with its agent, and a reports row marked environment and not set](/shots/builder-environments-terminal.svg)

### From the command line

Pass `-e ROLE=DRIVER[@PROVIDER][/WORKDIR]` to `hmz run` for each `Env` role. If you omit a required role, the run fails before starting.

```sh
hmz run -f @local/tested -a coder=claude/claude-haiku-4-5 \
    -p budget.output_tokens=20000 "Add a discount code to checkout"
```

![hmz run refuses the run: tested needs an environment for 'reports'; specify each with -e ROLE=DRIVER[@PROVIDER]/WORKDIR](/shots/builder-environments-refused.svg)

Provide the `reports` directory to run the flow. Add `-e workspace=…` to put the `LocalEnv` role `workspace` somewhere else, such as `-e workspace=ssh@gpu-box/srv/shop`:

```sh
hmz run -f @local/tested -a coder=claude/claude-haiku-4-5 -e reports=local/~/reports \
    -p budget.output_tokens=20000 "Add a discount code to checkout"
```

![hmz run running the flow with -e reports=local/~/reports: the agent edits checkout.py and answers](/shots/builder-environments-exec.svg)

The flow runs the tests in the workspace and writes the output to `reports`:

![cat of ~/reports/tests/latest.txt prints 1 passed](/shots/builder-environments-report.svg)

### From Python

Pass the same role strings to `Hmz().run(...)`: `envs={"reports": "local/~/reports"}`. See [The Python SDK](sdk.md). To test what a flow does with an environment, put it in a function of its own, and call it with a small stand-in. See [Test a flow](testing.md).

## Pre-run checks

Humanize connects to every environment and verifies it before calling the flow function. The first failed check stops the run.

1. Every required `Env` role is filled, every role typed as one driver's own is given that driver, and no role is given a driver whose list of [machine mixins](env-drivers.md) leaves out one of its own.
2. Each machine is reachable and its workdir exists. Otherwise, Humanize raises `EnvConnectionError` or `EnvUnavailable`.
3. Each machine supports every mixin its role declares, a `LocalEnv` role's too, wherever it was put. `BashEnvMixin` requires `bash` on the machine's PATH. `GitEnvMixin` and `GitWorktreeEnvMixin` require `git`. The other mixins on this page are always supported; hardware mixins are checked against the machine too, see [Machines and moving sessions](machines.md).

If a machine lacks support for a mixin, the run fails with `CapabilityMissing`. Here is the same command on a machine without `bash`:

![hmz run refuses the run: 'workspace' needs BashEnvMixin, which the workspace's directory on this machine does not support: BashEnvMixin needs bash on the machine's PATH, and it has none](/shots/builder-environments-missing.svg)

## Good to know

- A flow can only call methods from mixins the role declares. Calling a method from an undeclared mixin raises `CapabilityNotGranted`, even if the machine supports it.
- Humanize never deletes directories created by `derive_subdir`.
- `exec` runs commands with an empty stdin and decodes output as UTF-8.
- Each command runs in its own process group. A timeout, a cancelled flow or the environment closing kills the whole group.
- `EnvCommandTimeout` includes `stdout` and `stderr` with the output written before the command was killed.
- Every environment error subclasses `EnvError`. See [Context, errors and cleanup](context.md).
- A turn outside every `with` block runs in the epic's workspace, or in the caller's default environment for a called flow.
