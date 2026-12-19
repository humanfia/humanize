---
title: Context, errors and cleanup
description: Read what a flow call knows about itself from ctx, catch the errors a turn or an environment raises, and clean up when a run is stopped.
---

# Context, errors and cleanup

Each flow receives `ctx`, which tracks what the call can spend and has spent. Failures arrive as standard Python exceptions and stops arrive as cancellations, so `try`, `except`, and `finally` work as they do in any coroutine.

![hmz run running the flow: the first conversation fails, the flow catches the error, and a second conversation edits the file and passes the tests](/shots/builder-context-caught.svg)

*A turn fails, the flow catches the error, and a second conversation finishes the task.*

## Read the flow context

Read `ctx` to inspect the current `FlowContext`. Each flow call gets its own context, and its fields update live each time you read them.

| Name | Type | What it is |
| --- | --- | --- |
| `ctx.budget` | `Budget` | The limits for this call, taking the tighter of its own limits and its caller's: `duration`, `cost`, `output_tokens`, and `graceful`. Unset limits are `None`; with no budget at all, `cost` is `inf`. |
| `ctx.usage` | `Usage` | Total usage for this call and its child calls so far: `duration` (a `timedelta`, the time agents spent in turns), `cost` (USD), `output_tokens`, and `cost_complete` (whether `cost` is everything spent, see [Budgets in a flow](budgets.md)). |
| `ctx.flow` | `Flow` | Metadata for the running flow: `description`, `resumable`, `expected_agents`, `expected_envs`, and `expected_params`. |
| `ctx.resumed` | `bool` | `True` if this call resumes an earlier run. |
| `ctx.attempt` | `str` | What the start of this epic is called, the same in every call of it: the starter's `Run.attempt`, or one Humanize made. A resumed epic has an attempt of its own. |
| `ctx.state` | `FlowState` or `None` | State kept across runs for a resumable flow, or `None` if the flow is not resumable. |
| `ctx.progress` | method | A method to report how far along this call is, shown beside it while it runs: `done` of `total`, in units the flow picks. |

`ctx.budget` holds the total limits, not the remaining budget. Subtract `ctx.usage` to find the cost or tokens that remain:

```python
left = ctx.budget.cost - ctx.usage.cost if ctx.budget.cost is not None else None
```

Hooks receive the same context at `params.ctx`. See [Budgets in a flow](budgets.md) for budgets and [Resumable flows](resumable.md) for `ctx.state`.

## Report progress

Report how far along this call is with `ctx.progress(done, total)`. It is live state of the
running call, shown beside it in the monitor and on the web page while it runs, in units the
flow picks. Omitting `total` keeps the total last reported. Nothing is kept, so a resumed call
reports afresh, and progress says nothing about cost or when the call ends.

This flow reports each round once it is done:

::: code-group

```python [.hmz/flows/reported_rounds/__init__.py]
from hmz.flows import (
    Agent,
    AgentCollection,
    EnvCollection,
    FlowContext,
    FlowParams,
    LocalEnv,
    flow,
)


class Agents(AgentCollection):
    coder: Agent


class Envs(EnvCollection):
    workspace: LocalEnv


class Params(FlowParams):
    rounds: int = 4


@flow(agents=Agents, envs=Envs, params=Params)
async def reported_rounds(
    task: str, *, agents: Agents, envs: Envs, params: Params, ctx: FlowContext
) -> int:
    """Work on the task in rounds, reporting each one once it is done."""
    coder = agents["coder"]
    session = await coder.spawn()
    ctx.progress(0, params.rounds)
    for n in range(1, params.rounds + 1):
        await coder.run(
            f"{task}\n\nThis is round {n} of {params.rounds}.", session=session
        )
        ctx.progress(n, params.rounds)
    return params.rounds
```

```toml [.hmz/flows/reported_rounds/hmz.toml]
format = "0"
type = "flow"
id = "reported_rounds"
name = "Reported rounds"

[entries.reported_rounds]
function = "__init__:reported_rounds"
```

:::

## Catch an error

Catch `FlowException` or one of its subclasses to handle errors from the flow API. The hierarchy splits into three branches based on where the failure happened.

![FlowException has three branches: FlowRuntimeError for what Humanize refused or ran out of, HarnessError for a coding agent that could not take a turn, and EnvError for an environment that could not do what it was asked](/diagrams/builder-context-1.svg)

Catch a leaf class for a specific failure, a branch for a category, or `FlowException` for everything. This flow gives the coder a second try in a new session when the harness fails:

::: code-group

```python [.hmz/flows/second_try/__init__.py]
from hmz.flows import (
    Agent,
    AgentCollection,
    EnvCollection,
    FlowContext,
    FlowParams,
    HarnessError,
    LocalEnv,
    flow,
)


class Agents(AgentCollection):
    coder: Agent


class Envs(EnvCollection):
    workspace: LocalEnv


@flow(agents=Agents, envs=Envs, params=FlowParams)
async def second_try(
    task: str, *, agents: Agents, envs: Envs, params: FlowParams, ctx: FlowContext
) -> str:
    """A coder does the task, and tries once more if its harness fails."""
    coder = agents["coder"]
    try:
        answer = await coder.run(task, session=await coder.spawn())
    except HarnessError as error:
        again = f"The last try failed: {error}. Try again. {task}"
        answer = await coder.run(again, session=await coder.spawn())
    return f"{answer} ({ctx.usage.output_tokens} output tokens)"
```

```toml [.hmz/flows/second_try/hmz.toml]
format = "0"
type = "flow"
id = "second_try"
name = "Second try"

[entries.second_try]
function = "__init__:second_try"
```

:::

Here is the full exception tree, including the Python builtins that leaf classes inherit from:

```text
FlowException
├── FlowRuntimeError
│   ├── FlowNotFound
│   ├── FlowRefError (ValueError)
│   ├── FlowDefinitionError
│   ├── FlowLoadConflict
│   ├── RequirementError
│   │   ├── MissingRole
│   │   ├── CapabilityMissing
│   │   ├── PermissionTooNarrow
│   │   ├── ResourceUnmet
│   │   └── HarnessMismatch
│   ├── CapabilityNotGranted
│   ├── ParamsError (ValueError)
│   ├── FlowDepthExceeded (RecursionError)
│   ├── BudgetExceeded
│   │   ├── DurationExceeded (TimeoutError)
│   │   ├── CostExceeded
│   │   └── OutputTokensExceeded
│   ├── FlowCancelled
│   ├── StateNotSerializable (TypeError)
│   └── OutworlderAway
├── HarnessError
│   ├── HarnessNotInstalled
│   ├── HarnessContended
│   ├── HarnessThrottled
│   ├── HarnessRefused
│   ├── ModelUnavailable
│   ├── HarnessMissing
│   ├── HarnessSandboxed
│   ├── HarnessKilled
│   ├── HarnessDropped
│   ├── HarnessUnrecoverable
│   ├── OutputSchemaError (ValueError)
│   ├── SessionError
│   └── UnsupportedOperation
└── EnvError
    ├── EnvUnavailable
    ├── EnvConnectionError (ConnectionError)
    ├── EnvCommandTimeout (TimeoutError)
    ├── EnvFileNotFound (FileNotFoundError)
    ├── EnvPermissionDenied (PermissionError)
    ├── WorktreeError
    ├── TempCloneBusy
    ├── ScratchError
    └── RewindError
```

Python builtins catch matching leaf classes: `except TimeoutError` catches both `EnvCommandTimeout` and `DurationExceeded`. Child flows raise their exceptions directly into the calling flow without wrapping. Bugs in your own code keep their normal Python types, so a `KeyError` stays a `KeyError` rather than becoming a `FlowException`.

`BudgetExceeded` is sticky. Once a flow spends its budget, every later turn raises `BudgetExceeded` again. The flow can continue only when a single turn exceeds its own budget (`error.own` is `True`).

See the [Flow API](../reference/flows.md) reference for a description of each class.

## See how a flow ends

How the flow function exits determines the epic's final state and the exit code of `hmz run`.

| The flow | The epic ends | `hmz run` |
| --- | --- | --- |
| returns | **Done** | exits `0` |
| raises `BudgetExceeded` | **Budget spent** | writes `hmz run: stopped -- <reason>`, exits `0` |
| is stopped from outside | **Stopped** | after <kbd>ctrl+c</kbd>, exits `128` plus the signal number |
| raises another `FlowException` | **Failed** | writes the exception, exits `1` |
| raises anything else | **Crashed** | writes the traceback, exits `1` |
| is refused before it starts | **Refused** | writes `hmz run: error: <reason>`, exits `2` |

![hmz run running the same flow when both tries fail: it ends with the line HarnessUnrecoverable and what the harness said](/shots/builder-context-failed.svg)

*Both tries fail, so the second error leaves the flow and fails the epic.*

![The app's sidebar lists three epics of @local/second_try, marked Stopped, Failed and Done](/shots/builder-context-endings.svg)

*Three of these endings in the app.*

## Clean up when a run stops

Use a `try`/`finally` block to run cleanup code when someone stops an epic via **Stop** in the app, `/stop` in the terminal, <kbd>ctrl+c</kbd> in `hmz run`, or `run.stop()` in the SDK.

![When an epic is stopped: turns are interrupted, the flow gets CancelledError at its await, its finally blocks run, and then Humanize closes sessions and removes temporary copies](/diagrams/builder-context-2.svg)

1. Humanize interrupts every active turn.
2. The flow receives `asyncio.CancelledError` at its current `await`.
3. Your `finally` blocks run while environments remain available.
4. Humanize closes all sessions and removes temporary clones and scratch directories created by the flow.

This flow writes a status file in the workspace and updates it on exit:

::: code-group

```python [.hmz/flows/tidy/__init__.py]
import asyncio

from hmz.flows import (
    Agent,
    AgentCollection,
    EnvCollection,
    FilesEnvMixin,
    FlowContext,
    FlowParams,
    LocalEnv,
    flow,
)


class Agents(AgentCollection):
    coder: Agent


class Workspace(LocalEnv, FilesEnvMixin):
    pass


class Envs(EnvCollection):
    workspace: Workspace


@flow(agents=Agents, envs=Envs, params=FlowParams)
async def tidy(
    task: str, *, agents: Agents, envs: Envs, params: FlowParams, ctx: FlowContext
) -> str:
    """A coder works while a note says so; the note says how it ended."""
    coder, workspace = agents["coder"], envs["workspace"]
    await workspace.write("STATUS", b"working\n")
    status = b"failed\n"
    try:
        answer = await coder.run(task, session=await coder.spawn())
        status = b"done\n"
        return answer
    except asyncio.CancelledError:
        status = b"stopped\n"
        raise
    finally:
        await workspace.write("STATUS", status)
```

```toml [.hmz/flows/tidy/hmz.toml]
format = "0"
type = "flow"
id = "tidy"
name = "Tidy"

[entries.tidy]
function = "__init__:tidy"
```

:::

Re-raise `CancelledError` if you catch it, or the flow will not stop. Keep cleanup fast because the user is waiting; Humanize gives its own session and directory cleanup 30 seconds before moving on. A resumable flow keeps its temporary clones and scratch directories for the next run (see [Worktrees, clones and scratch](worktrees.md)). Any file an agent was editing when interrupted stays as it was at that moment.

When a flow ends, Humanize cancels any background tasks the flow started and never awaited. Any later calls those tasks make to an agent, environment, or flow raise `FlowCancelled`. A non-graceful `duration` limit cancels the flow the same way when time runs out: the flow receives `CancelledError`, and its caller receives `DurationExceeded`.

See [Stop a run](../user/stopping.md) for how users stop and force-stop runs.

## Replace the board in flows

The board (covered in [Talk to a running flow](../user/steering.md)) is not part of `hmz.flows`, and flow epics do not display one. To show information to the user, pass context blocks to an `Outworlder` (see [The person as an agent](outworlder.md)). To persist values across runs, store them in `ctx.state` (see [Resumable flows](resumable.md)).

## Find Humanize directories

Call the path helpers on `hmz` to get a `pathlib.Path` for Humanize's directories, even outside a running flow.

| Call | Answers | Holds |
| --- | --- | --- |
| `hmz.config()` | `hmz` in `$XDG_CONFIG_HOME`, else `~/.config/hmz` | Settings. |
| `hmz.data()` | `hmz` in `$XDG_DATA_HOME`, else `~/.local/share/hmz` | Persistent data: accounts, flowverses, your own flows, epics, and chats. |
| `hmz.state()` | `hmz` in `$XDG_STATE_HOME`, else `~/.local/state/hmz` | Prompt history, the directories environments derive, and folderless workspaces. |
| `hmz.cache()` | `hmz` in `$XDG_CACHE_HOME`, else `~/.cache/hmz` | Downloads Humanize can fetch again. |
| `hmz.here()` | `.hmz`, relative to the current directory | Project data: its `flows/` directory and runs exported here. |
| `hmz.machine()` | `hmz` in `$XDG_RUNTIME_DIR` where that is a directory of yours, else `hmz-<uid>` in the system's temporary directory | Local runtime state, such as running processes. |

```python
import hmz

flows = hmz.here() / "flows"  # this project's own flows, the @local source
```

`hmz.config()`, `hmz.data()`, `hmz.state()`, `hmz.cache()` and `hmz.here()` do not create the directory on disk. An `XDG_*` variable that is empty or not an absolute path counts as unset. Directory lookup leaves earlier homes untouched. See [Files on disk](../reference/files.md#moving-from-hmz) for the prompted migration. `hmz.machine()` creates its directory with user-only permissions, and raises `PermissionError` if what already exists at that path is not a directory of yours that nobody else can write. Inside a `with hmz.working_in(workspace):` block, `hmz.here()` returns `<workspace>/.hmz` for the current thread. While private daemons of your process are up (see [The Python SDK](sdk.md)), `hmz.config()`, `hmz.data()`, `hmz.state()` and `hmz.cache()` answer the directories of their temporary home, and `hmz.machine()` their machine directory, all removed when the last of them closes; `hmz.state(lasting=True)` answers your own state directory even then, for what must outlive the process. `hmz.scratch()` makes a directory of your process's alone (`hmz.<random>`, mode `0700`) in the temporary directory, or in the directory you pass (made, mode `0700`, where it is not there), and leaves removing it to you. `hmz.former_homes()` names the earlier home (the one `HUMANIZE_HOME` names, and `~/.hmz`). `hmz.location_environment()` maps `HUMANIZE_HOME`, `XDG_RUNTIME_DIR` and the four `XDG_*_HOME` variables to their values in your process, `None` for each it leaves unset, and adds `TMPDIR`, the temporary directory in effect, where `XDG_RUNTIME_DIR` names no absolute directory of yours.

These paths always point to the machine running the flow. An agent's working directory lives in its environment, which may be on another machine; access agent files through the environment instead. See [Files on disk](../reference/files.md) for the directory layout.

## Good to know

- `hmz run` prints agent output, not the flow's return value.
- Humanize raises `RequirementError` and `ParamsError` for the top-level flow before the flow starts, so the flow cannot catch them itself and the epic ends **Refused**. A parent flow can catch them when calling a child flow.
- Humanize closes a session as soon as no variable references it, so keep the session in a variable while turns remain.
- To test error handling without a real agent, give a fake agent a `reply` function that raises one of these exceptions. See [Test a flow](testing.md).
