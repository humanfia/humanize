---
title: Call another flow
description: Load a flow by its ref and run it inside your own flow, with the agents, environments, params and budget you choose.
---

# Call another flow

Use `load(ref)` to find another flow, then await it to run it as a step inside your epic and get its return value.

![Your flow loads a flow and awaits it; what you pass is checked first, the called flow runs with its own ctx, sessions and hooks, and its return value or exception comes back](/diagrams/builder-calling-flows-1.svg)

## Load a flow and call it

Save this flow as `.hmz/flows/shipped/__init__.py`. It calls `goal` from the official flowverse (see [Find and install flows](../user/flows.md)) and `review`, another entry point of the same flow:

```python
from hmz.flows import (
    Agent,
    AgentCollection,
    Budget,
    EnvCollection,
    FlowContext,
    FlowParams,
    GoalCommandAgentMixin,
    LocalEnv,
    flow,
    load,
)


class Coder(Agent, GoalCommandAgentMixin): ...


class Agents(AgentCollection):
    coder: Coder


class Reviewers(AgentCollection):
    reviewer: Agent


class Envs(EnvCollection):
    workspace: LocalEnv


class Focus(FlowParams):
    focus: str = "bugs"


@flow(agents=Reviewers, envs=Envs, params=Focus)
async def review(
    task: str, *, agents: Reviewers, envs: Envs, params: Focus, ctx: FlowContext
) -> str:
    """Read the change and say what is wrong with it."""
    reviewer = agents["reviewer"]
    session = await reviewer.spawn()
    return await reviewer.run(
        f"Review the change for {params.focus}: {task}",
        session=session,
    )


@flow(agents=Agents, envs=Envs, params=FlowParams)
async def shipped(
    task: str, *, agents: Agents, envs: Envs, params: FlowParams, ctx: FlowContext
) -> str:
    """The task as a goal, then a review of the change."""
    goal = load("goal")
    await goal(
        task,
        agents={"worker": agents["coder"]},
        envs={},
        params=goal.expected_params(),
    )
    review = load(":review")
    return await review(
        task,
        agents={"reviewer": agents["coder"]},
        envs=envs,
        params=review.expected_params(focus="security"),
        budget=Budget(output_tokens=2000),
    )
```

Declare both entry points in `.hmz/flows/shipped/hmz.toml`:

```toml
format = "0"
type = "flow"
id = "shipped"
name = "Shipped"

[entries.shipped]
function = "__init__:shipped"

[entries.review]
function = "__init__:review"
```

Run it from the command line:

```sh
hmz run -f @local/shipped:shipped -a coder=claude/claude-haiku-4-5 -p budget.output_tokens=20000 "Add a discount code to checkout"
```

![The output of hmz run for the shipped flow: one turn taken inside goal, then a second conversation taken inside review](/shots/builder-calling-flows-exec.svg)

*The first turn runs inside `goal`, the second inside `review`.*

Pass these arguments when calling a flow:

| Argument | What to pass |
| --- | --- |
| `task` | The task text for the called flow. |
| `agents` | A mapping from the called flow's role names to your agents. |
| `envs` | A mapping from the called flow's role names to your environments. |
| `params` | An instance of the called flow's params class, or a mapping of values. |
| `budget` | Optional. A `Budget` for this call alone. |

The called flow runs with its own `ctx`, sessions, and hooks, and cannot use a session you opened. If it raises an exception, you receive that exception unwrapped with its original class.

Read a flow object's attributes to inspect its declaration: `description`, `expected_agents`, `expected_envs`, `expected_params`, `expected_pools`, `expected_flow_env`, and `resumable`.

If a flow is defined in the same file, it is already a flow object. You can await `review(...)` directly without calling `load`.

## Name the flow

Pass a flow ref to `load`. `hmz run -f` accepts the same forms, except `:review`.

| Ref | What it names |
| --- | --- |
| `:review` | The entry point `review` of the flow calling `load`, as its `hmz.toml` declares it. |
| `goal` | A flow by its `id`. It must declare one entry point. |
| `humanize1:gen-plan` | The entry point `gen-plan` of the flow `humanize1`, RLCR. |
| `@local/shipped:shipped` | A flow of one flowverse only: `@local`, `@user` or `@<flowverse>`. |
| `./flows/mine`, `/abs/path`, `~/flows/mine.tar.gz` | A path to a flow directory, or to a `.zip`, `.tar`, `.tar.gz`, `.tgz` or `.tar.xz` archive of one. A relative path starts from the workspace directory. |
| `git+https://github.com/humanfia/flows@humanize1-v0.3.0#humanize1:rlcr` | A repository, at the revision after `@`, in the directory (or archive) after `#`. `:<key>` picks an entry point there, with or without `#<subdir>`. |

For a bare name, `load` first checks the calling flow's own location. A project flow can find its siblings there. If that fails, `load` checks user flows, then flows installed from `official`, then flows installed from other flowverses. An installed flow must use `@local/<id>` or a path to load a project flow.

A ref without `:<key>` selects the one entry point its flow declares; naming a flow that declares several without a key raises `FlowNotFound`, listing the keys.

Use a `git+` ref to run a flow without installing it. Supported URL schemes are `https`, `ssh`, and `file`; `http` and `git` are refused, since nothing protects what is fetched over them. `@<rev>` is [a branch, a tag or a commit](../reference/hmz-toml.md#urls). Omitting it uses the default branch, and omitting `#<subdir>` uses the repository's root. The directory after `#` must hold an `hmz.toml`, or name an archive holding one. `load` does not fetch the repository; Humanize clones it when you first call the flow or read a property like `expected_params`. A private repository needs a sign-in kept for its host on the machine the flow runs on: a git credential helper, such as `gh auth setup-git` sets up, or an `ssh` URL and a key. `git` is not given `GIT_ASKPASS` for a repository a flow names, and `GH_TOKEN` or `GITHUB_TOKEN` only where GitHub has it; see [Repositories somebody else names](../reference/environment.md#repositories-somebody-else-names).

`load` raises these exceptions:

| Exception | When |
| --- | --- |
| `FlowRefError` | The text is not a ref, or `:<key>` is used where no flow is asking. |
| `FlowNotFound` | The ref names no flow. For a `git+` ref, this is raised when the repository is first fetched, if it cannot be. |
| `FlowLoadConflict` | Two flows with the same id, or that import the same top-level module name, are loaded in one epic. |
| `FlowDefinitionError` | The named flow is written wrong, its `hmz.toml` is missing or invalid, an entry point names no `@flow` function, importing it fails, or it lists a package under [`dependencies`](flow.md#use-other-python-packages) that the flow your run started with does not list the same way. |

## Pass agents and environments

Map the called flow's role names to your agents and environments. In the example above, your `coder` fills the `worker` role in `goal` and the `reviewer` role in `review`.

Every agent or environment you pass must meet the called role's declarations. Humanize checks requirements before the called flow starts, so a failed check runs and spends nothing.

| The called role declares | Raised if what you pass falls short |
| --- | --- |
| A required role | `MissingRole` |
| A mixin, such as `GoalCommandAgentMixin` | `CapabilityMissing` |
| A permission | `PermissionTooNarrow` |
| One harness, such as `ClaudeCodeAgent` | `HarnessMismatch` |
| CPUs, memory or GPUs | `ResourceUnmet` |
| A `LocalEnv` | `CapabilityMissing`, if your role lacks `ShellEnvMixin`, `FilesEnvMixin`, `TemporaryClonedDirEnvMixin` or `ScratchDirEnvMixin` |

All of these exceptions inherit from `RequirementError`. Passing an object that is not an agent or environment of the current epic raises `RequirementError` directly.

Your agent can only pass on capabilities that your own role declares. Because `goal` requires `GoalCommandAgentMixin`, `Coder` must declare it too. If `coder` is a plain `Agent`, Humanize refuses the call:

![The output of hmz run when the coder role is a plain Agent: CapabilityMissing, goal's worker needs GoalCommandAgentMixin](/shots/builder-calling-flows-refused.svg)

The called flow receives only what its own role declares: its mixins, permission, skills, tools, and command lines. It never receives extra capabilities held by your flow.

Names in a mapping that the called flow does not declare are ignored. You can omit roles that the run provides automatically. An omitted `LocalEnv` role receives the epic's directory, or the environment the flow runs in where `--flow-env` moved it, which lets `envs={}` work for `goal`. A called flow's turns work in your default environment at the moment of the call, granted no mixins: to run commands there, the called flow declares a role and you pass it. See [The default environment](environments.md#the-default-environment). An omitted `Outworlder` role receives the epic's person. To answer for the person from your flow instead, see [The person as an agent](outworlder.md).

## Pass params

Call `expected_params` on the loaded flow to build its params instance:

```python
params=review.expected_params(focus="security")
```

Calling `review.expected_params()` with no arguments uses the defaults. You can also pass a plain mapping like `{"focus": "security"}`, which Humanize validates against the params class. Invalid values raise `ParamsError` before the called flow starts. See [Params](params.md).

## Give the call a budget

Pass `budget=Budget(...)` to cap what a single call can spend. Without `budget=`, the called flow uses your remaining budget. With `budget=`, both limits apply, and everything the called flow spends counts against your flow and the epic.

If the call exhausts its own budget, it raises `BudgetExceeded`, which you can catch to continue your flow. The `budget` argument must be a `Budget` or `None`, or the call raises `TypeError`. See [Budgets in a flow](budgets.md).

## In the app

Open the epic and look under **Called flows** in the **Epic** panel to see each call's task and state. On the graph, each agent is drawn in the flow that opened its first session: a called flow's box is labelled **Called** with the flow's ref.

![The epic page in Humanize Desktop: the graph shows a box for the flow and one for the called goal flow, and the panel lists goal:goal and shipped:review under Called flows](/shots/builder-calling-flows-called.svg)

## Good to know

- Run several flow calls at once with `asyncio.gather` (see [Concurrent turns](async.md)).
- A flow can call itself. Calls nest at most 64 flows deep, counting the flow the epic started with; one level deeper raises `FlowDepthExceeded`, which is a subclass of `RecursionError`.
- Awaiting a flow outside an epic raises `FlowRuntimeError`. Calling a flow after your own call or the epic has finished raises `FlowCancelled`.
- Within one epic, loading the same ref from the same module returns the same flow object, and a `git+` URL at a given revision is fetched at most once.
- When you resume an epic, a called flow resumes if called with the same task, agents, environments, and params (see [Resumable flows](resumable.md)).
- `load` and calling a flow work only inside an epic, so pytest cannot import a module that calls `load` at its top. Test a flow that calls others by running the whole of it (see [Test a flow](testing.md)).
