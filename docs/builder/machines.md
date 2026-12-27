---
title: Machines and moving sessions
description: Declare the CPUs, memory, GPUs and image a role's machine needs, move a session to another environment between turns, and reach another machine from your own Python.
---

# Machines and moving sessions

Declare the resources an environment role needs, or move a session between environments across turns. You can also use the underlying Python API to send an agent's work to another machine without a flow.

![One session takes its first turn in the project and its second in a worktree on the same machine, where the conversation follows it; a turn on another machine is refused](/diagrams/builder-machines-1.svg)

## Declare what a machine needs

Add resource mixins to an environment role and set their class attributes. The person running the flow picks the machine; the role defines what that machine must provide.

::: code-group

```python [.hmz/flows/train/__init__.py]
from hmz.flows import (
    Agent,
    AgentCollection,
    CPUEnvMixin,
    Env,
    EnvCollection,
    FlowContext,
    FlowParams,
    GPUEnvMixin,
    ImageEnvMixin,
    MemoryEnvMixin,
    ShellEnvMixin,
    flow,
)


class Agents(AgentCollection):
    coder: Agent


class Box(Env, ShellEnvMixin, CPUEnvMixin, MemoryEnvMixin, GPUEnvMixin, ImageEnvMixin):
    """Where the training runs."""

    cpu_count = 4
    memory = 8 << 30  # bytes: 8 GiB
    gpu_count = 1
    gpu_memory = 24 << 30  # bytes per GPU
    image = "pytorch/pytorch:latest"


class Envs(EnvCollection):
    box: Box


@flow(agents=Agents, envs=Envs, params=FlowParams)
async def train(
    task: str, *, agents: Agents, envs: Envs, params: FlowParams, ctx: FlowContext
) -> str:
    """Do the task on a machine with a GPU."""
    coder, box = agents["coder"], envs["box"]
    session = await coder.spawn()
    with box:
        return await coder.run(task, session=session)
```

```toml [.hmz/flows/train/hmz.toml]
format = "0"
type = "flow"
id = "train"
name = "Train"

[entries.train]
function = "__init__:train"
```

:::

| Mixin | Attribute | Meaning | Default once the mixin is declared |
| --- | --- | --- | --- |
| `CPUEnvMixin` | `cpu_count` | Fewest logical CPUs | `1` |
| `MemoryEnvMixin` | `memory` | Fewest bytes of memory | `0` |
| `GPUEnvMixin` | `gpu_count` | Fewest GPUs | `1` |
| `GPUEnvMixin` | `gpu_memory` | Fewest bytes of memory per GPU | `0` |
| `ImageEnvMixin` | `image` | The image a container for the role starts from, as `docker run` takes it | `""` |

A role without a mixin makes no requirement of that kind.

On the environment a flow is given, `cpu_count`, `memory`, `gpu_count` and `gpu_memory` are what its machine has, not what the role asked for, and they are there whether or not the role declares the mixin. A flow can size its work by them, such as `await repo.exec(f"make -j{repo.cpu_count}")`. For a container, they are the limits its driver reports, and the host's own amounts where it reports none. `gpu_memory` is that of the smallest GPU. An amount that is not known reads as `1` for `cpu_count` and `0` for the others.

### How each environment handles resources

Pass the environment with `-e`, such as `-e box=local/~/shop` or `-e 'box=ssh@[alex@gpu-box]/srv/shop'`. Each environment type handles these attributes differently:

| Environment | CPUs, memory, GPUs | `image` |
| --- | --- | --- |
| `local`, `ssh` | Minimums. Humanize measures the machine before the run and refuses it if too small. GPUs come from `nvidia-smi`, narrowed by `CUDA_VISIBLE_DEVICES`. | Ignored |
| `docker` | Exact limits: `--cpus`, `--memory`, and GPUs assigned by ID. A role without `GPUEnvMixin` gets no GPU. | Used |
| `swarm` | Service reservation and limit. | Used |
| `apple-container` | The container's CPUs and memory. Any GPU request is refused because Apple containers have none. | Used |
| `slurm` | Submitted as `--cpus-per-task`, `--mem` and `--gpus`. | Ignored |

If `image` is `""`, the container uses the saved runtime's image, or `python:3.12-slim` if the runtime sets none. The image needs only `/bin/sh`, the core utilities (`mktemp` among them) and `find`, and no Humanize installation.

See [Runtimes](../user/runtimes.md) for saved runtimes and fallbacks, and [Environments and runtimes](../reference/environments.md) for the `-e` syntax.

### Handle machines that are too small

Humanize refuses an undersized environment with `ResourceUnmet` before starting any agent. On the command line, you see a one-line error:

![The command hmz run with -e box=local/~/shop is refused in one line: 'box' needs 1 GPUs, and the environment given has 0](/shots/builder-machines-refused.svg)

If your flow calls another flow with an undersized environment, the call raises `ResourceUnmet`, which you can catch.

To get machines while the flow runs, each with the resources one job needs, declare a [pool](pools.md) instead of a fixed environment role.

## Move a session between environments

Take the next turn of the same session inside `with` another environment. A session has no environment of its own: each turn works in the default environment of its moment, so the conversation moves with it. Moving a session into another directory needs `ForkAgentMixin` on the agent's role; without it the turn fails with `CapabilityNotGranted`. See [Branching](branching.md) for which harnesses support it.

::: code-group

```python [.hmz/flows/plan_then_build/__init__.py]
from hmz.flows import (
    Agent,
    AgentCollection,
    EnvCollection,
    FlowContext,
    FlowParams,
    ForkAgentMixin,
    GitWorktreeEnvMixin,
    LocalEnv,
    flow,
)


class Coder(Agent, ForkAgentMixin):
    """Its session is carried into a worktree for a later turn."""


class Agents(AgentCollection):
    coder: Coder


class Workspace(LocalEnv, GitWorktreeEnvMixin):
    """The project. The flow may add worktrees of it."""


class Envs(EnvCollection):
    workspace: Workspace


@flow(agents=Agents, envs=Envs, params=FlowParams)
async def plan_then_build(
    task: str, *, agents: Agents, envs: Envs, params: FlowParams, ctx: FlowContext
) -> str:
    """Plan in the project, then build in a worktree, in one conversation."""
    coder, workspace = agents["coder"], envs["workspace"]
    session = await coder.spawn()
    await coder.run(f"Plan this. Change nothing yet.\n\n{task}", session=session)
    with await workspace.derive_worktree():
        return await coder.run("Now build it here.", session=session)
```

```toml [.hmz/flows/plan_then_build/hmz.toml]
format = "0"
type = "flow"
id = "plan_then_build"
name = "Plan then build"

[entries.plan_then_build]
function = "__init__:plan_then_build"
```

:::

The second turn retains the plan and writes its edits in the worktree. The harness forks the conversation into the new directory, so the run records a second conversation starting with the full history of the first.

### In the app

Run the flow and open its epic. You see two sessions under the single agent, and the second session shows both the plan and the build turns.

![Humanize Desktop with the epic open on its second session: the planning prompt and the plan, then "Now build it here", the edit, the test run and the answer; the sidebar lists two sessions under one agent](/shots/builder-machines-epic.svg)

### From the command line

Run the flow with `hmz run` to see the move printed as a second conversation:

```sh
hmz run -f @local/plan_then_build -a coder=claude/claude-haiku-4-5 -p budget.output_tokens=20000 'Add a discount code to checkout'
```

![The command's output: the agent reads a file and gives its plan, then the line "conversation 2 of 2", an edit, a test run and the final answer](/shots/builder-machines-exec.svg)

### Where a session can move

| The next turn's environment is | What happens |
| --- | --- |
| The same environment | The session continues. |
| Another workdir on the same machine | `claude`, `codex` and `kimi` move the conversation there. Other harnesses raise `UnsupportedOperation`. |
| On another machine | Every harness raises `UnsupportedOperation`. |

Where the session's harness runs does not move: a turn whose `harness_env` asks for another place than the session's first turn raises `UnsupportedOperation` too. See [Where the harness runs](turns.md#where-the-harness-runs).

A refused turn leaves the session in its previous environment. Catch `UnsupportedOperation` to run the turn in the old environment, or call `spawn()` for a new session and run that in the new one. See [Branch a conversation](branching.md) to explore multiple paths, and [Worktrees, clones and scratch](worktrees.md) for worktrees.

## Reach another machine from Python

Use `hmz.coganchor` to run an agent's work on another machine from your own Python code without a flow.

::: tip
Do not use it inside a flow. A flow never chooses a machine: its environments do, and Humanize anchors each turn there for you.
:::

![Two ways to anchor: connect keeps the agent on this machine and sends its file operations and commands to the target; drive runs the agent installed on the target and carries only its streams](/diagrams/builder-machines-2.svg)

```python
from hmz.coganchor import AnchorConfig, check, connect, drive
from hmz.coganchor.machines import Mapped

box = AnchorConfig(target="ssh://gpu-box", workspace="/srv/shop")

print(check(box)["entries"])  # connects, runs nothing: how many entries the workspace holds

with Mapped(box) as there:  # the workspace, from this process
    there.write_text("notes.txt", "start here")
    ran = there.run(["pytest", "-q"])
    print(ran.ok, ran.status, ran.output)

connect(["claude", "--print", "fix the failing test"], box)  # the agent runs here
drive(["claude", "--print", "fix the failing test"], box)  # the agent runs there
```

| Call | What it does | Returns |
| --- | --- | --- |
| `check(config)` | Queries the target without running commands. Raises `OSError` if the target cannot be reached or the workspace is not there. | A dict with `hostname`, `platform`, `version`, `exports`, `target`, `workspace`, `entries` and more |
| `connect(command, config)` | Supervises the agent locally (Linux required) while executing its file operations and commands on the target. Credentials stay local. | The agent's exit status |
| `drive(command, config)` | Runs the CLI installed on the target and forwards its three streams. Raises `hmz.coganchor.anchor.NotInstalled` if missing. | The CLI's exit status |
| `Mapped(config)` | Exposes the target's workspace via `read_text`, `read_bytes`, `write_text`, `write_bytes`, `listdir`, `exists`, `mkdir`, `remove`, and `run` (returns a `Ran` with `argv`, `status`, `output` and `ok`). | |

Format a target as `ssh://[USER@]HOST[:PORT]`, `docker://CONTAINER`, `apple-container://CONTAINER`, `slurm://JOBID`, `exec://NAME?argv=WORD&...`, `tcp://HOST:PORT` or `local[:DIR]` (see [Target spellings](../reference/environments.md#target-spellings)). An invalid format raises `ValueError` when creating `AnchorConfig`. `check`, `connect` and `Mapped` require no pre-installed software on the target because Humanize copies its own helper binary over. Each of them goes through `coganchor controller`, which Humanize starts on this machine the first time anything needs it and reaches over a Unix-domain socket only; the controller starts the helper on the target and carries every file operation and command to it. On each target machine one helper serves you, shared by every session and controller that reaches it, and ends by itself once nothing has used it for ten minutes; a Slurm job gets one per session instead.

### Configure AnchorConfig

Pass keyword arguments to construct a frozen `AnchorConfig`. These match the options of `coganchor cog` in the [CLI reference](../reference/cli.md).

| Field | Default | Meaning |
| --- | --- | --- |
| `target` | `"local"` | The machine where work executes. |
| `workspace` | this directory | The project directory path on the target. |
| `remote_path` | `None` | Actual workspace path on the target, if different from `workspace`. |
| `chdir` | `None` | Starting subdirectory inside the workspace. |
| `harness` | `"local"` | Where the agent process runs: `local`, `same` (the target), or another target string. The coganchor controller puts it there and joins it to the target. |
| `native` | `False` | Run the CLI installed on the target, like `drive`. Incompatible with a non-`local` `harness`. |
| `shadow` | `None` | Mirror directory on the harness machine. Defaults to the workspace path. |
| `force` | `False` | Allow a mirror directory that already contains unrelated files. |
| `local_paths` | `()` | Workspace paths kept on the local machine. |
| `local_execs` | `()` | Paths to programs that execute locally instead of on the target. |
| `redirects` | `()` | Pairs `(path the agent names, path it gets)`. |
| `private` | `()` | Agent environment variables hidden from commands on the target. |
| `net` | `"local"` | Network used for the agent's own connections: `local` or `remote`. Subprocesses always use the target's network. |
| `net_allow` | `()` | `HOST[:PORT]` entries kept local when `net` is `remote`. |
| `token` | `None` | Shared secret for a `tcp://` target. |
| `fence` | `None` | Sandbox limits enforced on both machines. See [The sandbox](../user/sandbox.md). |
| `hushes` | `()` | Native: environment variables unset on the target during the turn. |
| `projects` | `()` | Native: `(variable, local directory)` credentials copied to the target for the turn and deleted afterward. |
| `brings` | `()` | Native: `(VARIABLE/PATH, local directory)` files retrieved from a projected directory after the turn. |
| `tells` | `""` | Native: local directory written with the target paths of projected variables. |
| `home` | `None` | Virtual home directory for the CLI. |
| `paths` | `()` | Directories put first on the CLI's `PATH`, on the machine it runs on. |
| `target_paths` | `()` | Native: directories put ahead of the target's own `PATH`, each absolute or `~/...`. |
| `installs` | `""` | Installation command shown in the `NotInstalled` error. |

Read `config.capabilities` to inspect the connection mode without connecting: `anchor:supervised`, `anchor:native-cli`, and `anchor:afar` when the harness runs remotely.

### Start a managed machine for an agent

Set `machine` on an `AgentConfig` (from `hmz.coganchor.agents`) below the flow API to control where an agent's turns run (`None` uses the local machine). Humanize starts a managed machine on the agent's first turn and stops it when the agent object is gone, leaving the workspace intact.

| Config, from `hmz.coganchor.machines` | The machine |
| --- | --- |
| `AnchoredConfig(anchor=...)` | An existing machine. Call `hmz.coganchor.agents.anchored("ssh://box")` to build one from a target string. |
| `DockerConfig` | A new container configured with `image`, `cpus`, `memory`, `gpus`, `endpoint` and more. |
| `AppleContainerConfig` | A new Apple container on this Mac. |
| `SwarmConfig` | A new swarm service. |
| `SlurmConfig` | A new Slurm job. |

Each kind of machine has a module of its own under `hmz.coganchor.machines`: `docker`, `swarm`, `apple_container` and `slurm`. Call `docker.allocations(endpoint="local")` to list running Humanize Docker containers as `Allocation` objects (`name`, `cpus`, `memory`, `gpus`, `labels`). Inspect other drivers with `services()` and `nodes()` on `swarm`, `allocations()` on `apple_container`, and `jobs()` on `slurm`. For Docker, `info(endpoint)` returns what the daemon reports, and `gpus_listed()` and `gpus_usable()` read its GPUs; `apple_container.status()` reports this Mac's container system, and `apple_container.capacity(status)` reads the CPUs and memory it can hand out from that. Read `capabilities` on a machine config to see what it promises before anything starts: `remote`, `isolated`, `managed`, and `linux` or `darwin`, plus the anchor's own words. To support a custom machine type, subclass `MachineConfig` (implement `create()`) and `MachineBase` (implement `start()` to return an `AnchorConfig`, and `stop()`).

## Good to know

- Containers and jobs also start before the flow's first line, so a refusal uses zero tokens.
- Setting `CUDA_VISIBLE_DEVICES` to an empty string on `local` or `ssh` reports 0 GPUs.
- A `docker` runtime attached to an already-running container ignores `image`.
- A `LocalEnv` role is where the flow runs: this machine, unless `--flow-env` puts the flow on another or `-e` the role. A callee's `LocalEnv` role takes an environment on any machine, if the role you pass has `ShellEnvMixin`, `FilesEnvMixin`, `TemporaryClonedDirEnvMixin` and `ScratchDirEnvMixin`.
- A `litellm` agent ignores the default environment, and raises `UnsupportedOperation` for an environment given to its turn.
- Running an agent's CLI on a different machine from its workspace raises `UnsupportedOperation` if [project settings](../user/sandbox.md#project-settings-on-a-different-machine) such as Claude Code's hooks or `env` would act on the CLI's machine.
