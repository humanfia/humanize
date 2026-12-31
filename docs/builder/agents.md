---
title: Agent roles
description: Declare the agents a flow drives, ask for what each must be able to do, pin a role to one harness or a bare model, and narrow an agent for one job.
---

# Agent roles

A flow declares roles instead of naming coding agents or models. The person who runs the flow assigns an agent to each role. A role's type defines what the flow can do with that agent and which harnesses can fill it.

![A role type is checked against the agent given for it; the flow is handed an agent granted what the type declares, and derive narrows it](/diagrams/builder-agents-1.svg)

## Declare the roles

Declare each role as a parameter of the flow function, or group them in an `AgentCollection` subclass with one annotated attribute per role. Type each role as `Agent` or a subclass that requests extra capabilities.

::: code-group

```python [.hmz/flows/careful/__init__.py]
from hmz.flows import (
    Agent,
    AgentCollection,
    GoalCommandAgentMixin,
    Permission,
    flow,
)


class Coder(Agent, GoalCommandAgentMixin):
    """Pursues the task as a goal of its harness."""


class Agents(AgentCollection):
    coder: Coder
    reviewer: Agent | None = None


@flow
async def careful(task: str, agents: Agents) -> str:
    """A coder pursues the task; a reviewer, if given, reads the change."""
    coder = agents.coder
    said = await coder.run(f"/goal {task}", session=await coder.spawn())
    reviewer = agents.reviewer
    if reviewer is None:
        return said
    reader = reviewer.derive(permission=Permission(preset="read-only"))
    return await reader.run(
        "Review the change in this repository.",
        session=await reader.spawn(),
    )
```

```toml [.hmz/flows/careful/hmz.toml]
format = "0"
type = "flow"
id = "careful"
name = "Careful"

[entries.careful]
function = "__init__:careful"
```

:::

`coder` is required; a run without an agent for it is refused before starting. `reviewer` is typed `Agent | None` with the default `None`, so you can omit it; then `agents.reviewer` is `None`. (`NotRequired[Agent]`, as collections declared it before, still works.) A role typed `Outworlder` represents the person; Humanize fills it automatically, and nobody can assign an agent to it (see [The person as an agent](outworlder.md)).

Run the flow with one `-a` flag per role:

```sh
hmz run -f @local/careful -a coder=claude/claude-haiku-4-5 \
    -a reviewer=claude/claude-opus-4-1 -p budget.output_tokens=20000 \
    "Add a discount code to checkout"
```

![The command's output: the coder edits and tests and says the goal is met, then the reviewer reads the diff and answers](/shots/builder-agents-exec.svg)

*Each role takes its turn as the agent given for it.*

## Sequence roles (multiple agents per role)

A role can accept a variable number of agents by annotating it as `list[X]`, `tuple[X, ...]`, or `Sequence[X]` where `X` is `Agent` or a subclass carrying mixins (not `Outworlder`):

```python
from collections.abc import Sequence

from hmz.flows import Agent, AgentCollection, GoalCommandAgentMixin, flow


class Chaser(Agent, GoalCommandAgentMixin): ...


class Agents(AgentCollection):
    lead: Agent
    chasers: list[Chaser]
    reviewers: tuple[Agent, ...] = ()
    backups: list[Agent] | None = None
    watchers: Sequence[Agent] = ()


@flow
async def chase(task: str, agents: Agents) -> list[str]:
    results = []
    for chaser in agents.chasers:
        results.append(await chaser.run(f"/goal {task}", session=await chaser.spawn()))
    return results
```

- The flow receives the container type it annotated: `list` for `list[X]`, and `tuple` for `tuple[X, ...]` or `Sequence[X]`.
- Every agent in the sequence is validated against the role's declared harness, mixins, permission, skills, and tools, and gets a distinct trace identity (`chasers[0]`, `chasers[1]`, ...).
- Optional sequence roles can be written with `list[X] | None = None`, `tuple[X, ...] = ()`, `list[X] = []`, or `NotRequired[list[X]]`.
- From the command line, repeat `-a` (or comma-separate entries with the same role name) to supply multiple agents in order; scalar roles still refuse duplicate bindings:

```sh
hmz run -f @local/chase -a lead=claude/claude-opus-4-1 \
    -a chasers=claude/claude-sonnet-4-5 -a chasers=codex/gpt-5 \
    -p budget.cost=5 "Find and fix regressions"
```

- Bare `list`/`tuple`, fixed-length or heterogeneous tuples (`tuple[Agent, Agent]`), and `list[Outworlder]` are rejected with `FlowDefinitionError`.
- From Python, give the role a list of specs: `Hmz().run(..., agents={"chasers": ["claude/claude-sonnet-4-5", "codex/gpt-5"]})`.

## Ask for a capability

Add a mixin to a role type for anything the flow does beyond `spawn`, `run`, `fork`, `derive` and the universal hooks.

| Mixin | Lets the flow |
| --- | --- |
| `GoalCommandAgentMixin` | `run` a prompt that starts with `/goal`. See [Goals](goals.md) |
| `LoopCommandAgentMixin` | `run` a prompt that starts with `/loop`. See [Goals](goals.md) |
| `SteeringAgentMixin` | call `steer` to say something into a running turn. See [Sessions and turns](turns.md) |
| `PermissionRequestHookAgentMixin` | call `on_permission_request`. See [Hooks](hooks.md) |
| `SubagentStartHookAgentMixin` | call `on_subagent_start` |
| `SubagentStopHookAgentMixin` | call `on_subagent_stop` |
| `AskUserHookAgentMixin` | call `on_ask_user` |
| `ForkInPlaceAgentMixin` | call `fork`, the fork working where the session last did. See [Branch a conversation](branching.md) |
| `ForkAgentMixin` | also fork, or move a session's later turn, into another directory |
| `MemoryAgentMixin` | let the agent use its harness's own memory, kept for this role in this run: `claude`, `codex`, `grok` and `qwen` |
| `BlockingPreToolUseHookAgentMixin` | rely on `on_pre_tool_use` refusing a tool: only harnesses where it can fill the role. See [Hooks](hooks.md) |

Three mixins bundle ones often needed together: `SubagentHookAgentMixin` (both subagent hooks), `InteractiveAgentMixin` (steering and `on_ask_user`), and `SupervisedAgentMixin` (interactive, `/goal`, and `on_permission_request`). Declaring one declares its parts.

Mixins enforce a contract on both sides. Only a harness that supports every mixin on a role can fill it; any other is refused before the run starts:

![The command refused: coder needs GoalCommandAgentMixin, which cursor-agent does not support](/shots/builder-agents-refused.svg)

The flow receives only the capabilities its role declares. Calling an undeclared capability raises `CapabilityNotGranted`, even if the underlying harness supports it. Here `Coder` is declared as `class Coder(Agent)` and still runs `/goal`:

![The command's output: CapabilityNotGranted, coder: /goal needs GoalCommandAgentMixin on the role](/shots/builder-agents-not-granted.svg)

## Check harness support

Each harness has its own role type and supports specific mixins. The first column shows the harness name passed to `-a`.

| Harness | Role type | Goal | Loop | Steering | Permission request | Subagent start and stop | Ask user | `mcp`-mode tools |
| --- | --- | :-: | :-: | :-: | :-: | :-: | :-: | :-: |
| `claude` | `ClaudeCodeAgent` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `codex` | `CodexAgent` | ✓ | | ✓ | ✓ | ✓ | ✓ | ✓ |
| `kimi` | `KimiCodeAgent` | ✓ | | ✓ | ✓ | | ✓ | ✓ |
| `pi` | `PiAgent` | | | ✓ | | | ✓ | ✓ |
| `omp` | `OhMyPiAgent` | | | ✓ | | | ✓ | ✓ |
| `dsh` | `DeepSeekHarnessAgent` | ✓ | | | | | | ✓ |
| `opencode` | `OpenCodeAgent` | | | | | | | ✓ |
| `mimo` | `MiMoCodeAgent` | | | | | | | ✓ |
| `qwen` | `QwenCodeAgent` | | | | | | | ✓ |
| `grok` | `GrokBuildAgent` | | | | | | | ✓ |
| `agy` | `AntigravityAgent` | | | | | | | ✓ |
| `cursor-agent` | `CursorAgent` | | | | | ✓ | | ✓ |
| `mcode` | `MiniMaxCodeAgent` | | | | | ✓ | | ✓ |
| `devin` | `DevinAgent` | | | | | | | ✓ |
| `litellm` | `LiteLLMAgent` | | | | | | | ✓ |
| `acp` | `AcpAgent` | | | | | | | ✓ |

`acp` represents any custom CLI added by a user; give it to `-a` by the name it was added under, not as `acp`. It supports forking in place and nothing else, and takes `mcp`-mode tools.

The last column is not a mixin: it is what `REFLECTIVE_MODES` lists for each harness. Every harness but `litellm` also takes `cli`-mode tools. See [Tools the agent can call](tools.md#check-which-harnesses-work). See [Coding agents](../user/agents.md) for the products behind these names, and [Agents and harnesses](../reference/agents.md) for the full matrix.

## Pin a role to one harness

Type a role with a specific harness class to require that harness and grant all its mixins:

```python
from hmz.flows import ClaudeCodeAgent, Permission


class Coder(ClaudeCodeAgent):
    permission = Permission(network=False)
```

Passing any other harness for this role is refused before the run starts. In a subflow, a mismatch raises `HarnessMismatch` (see [Call another flow](calling-flows.md)).

Prefer `Agent` with mixins so any compatible harness can fill the role. `HARNESS_AGENTS` maps each `HarnessKind` to its role type.

## Configure role defaults

Set class variables on a role type to configure it.

| Class variable | Default | Sets |
| --- | --- | --- |
| `permission` | `Permission()`: change the working directory, read the rest of the machine, use the network | What the agent may touch. See [Skills and permissions](skills.md) |
| `skills` | `()` | The skills its sessions are given. See [Skills and permissions](skills.md) |
| `tools` | `()` | Functions of the flow the agent reaches, each a `ReflectiveTool`: an `mcp`-mode one offered as a tool, a `cli`-mode one put on its `PATH`. See [Tools the agent can call](tools.md) |
| `default_agent` | `None` | The agent you suggest, written as `-a` takes it (`claude/claude-haiku-4-5:low`). A run that gives no agent for the role is still refused, and is told this one |

## Inspect the assigned agent

Read these properties on an agent to see what fills its role:

| Property | Value |
| --- | --- |
| `role` | The role's key in the `AgentCollection` |
| `harness` | A `HarnessKind`, such as `HarnessKind.CLAUDE`. Its value is the `-a` name, or `acp` for a custom CLI |
| `model` | The model, as it was given |
| `effort` | The effort in the harness's own words. `""` when none was given or it was `auto` |
| `provider` | The account its turns run as. `""` for the sign-in the CLI already has |

## Use a bare model

Type a role as `LiteLLMAgent`, or pass `-a judge=litellm/MODEL` to a plain `Agent` role, to call a model directly. Each turn runs a chat completion over the session history without a CLI, shell, or files. Use this for roles that only judge text. Its only tools are the role's `mcp`-mode `tools`, which the model calls as functions; see [Tools the agent can call](tools.md).

```python
class Agents(AgentCollection):
    coder: Agent
    judge: LiteLLMAgent


# In the flow function:
judge = agents["judge"]
verdict = await judge.run(
    f"Does this summary say the task is done?\n\n{said}",
    session=await judge.spawn(),
)
```

It ignores the default environment; giving one of its turns an environment raises `UnsupportedOperation`. The person running the flow must install the LiteLLM extra (see [Gateways, LiteLLM and custom CLIs](../user/gateways.md)).

## Narrow an agent

Call `derive` to return a copy of the agent with narrower permissions, fewer skills, or both. The original agent is unchanged.

```python
reader = coder.derive(permission=Permission(preset="read-only"), skills=())
```

Pass `permission=None` to keep the current permission, and `skills=None` to keep all current skills. Requesting more than the agent was granted raises `CapabilityNotGranted`, because `derive` never widens access. Passing a `permission` that is not a `Permission` instance raises `TypeError`.

The derived agent shares sessions and hooks with the original, and retains the role's tools and command lines. A session spawned by one can take turns with the other.

## Assign roles when running a flow

### In the app

Open **New epic** and pick the flow in the **Flow** menu under the message box to see one row per role under **Agents**, in the **Flow setup** panel. Optional roles are marked **Optional**. Each row lists only the harnesses that can fill the role. See [Start an epic](../user/epics.md).

![Humanize Desktop's New epic page for @local/careful: under Agents, a row for coder and a row for reviewer marked Optional](/shots/builder-agents-app.svg)

### In the terminal

Run `/flow @local/careful` to open the flow setup with one row per role.

![The terminal interface's setup of careful: rows for coder and reviewer, each an agent, then budget and the rest](/shots/builder-agents-tui.svg)

### From the command line

Pass one `-a ROLE=CLI/MODEL:EFFORT` flag per role. Omitting a required role refuses the run: `@local/careful needs an agent for 'coder'`. If the role has a `default_agent`, the refusal ends with the `-a` that takes it; nothing takes it for you.

## Good to know

- A role type cannot inherit from two harnesses, and `Outworlder` accepts no harness, mixin or tool. Violating either raises `FlowDefinitionError` when Humanize loads the flow. So does a class variable of the wrong type, a tool named twice, an environment's mixin on an agent role, a tool whose mode the role's harness type does not take (such as `cli` mode on `LiteLLMAgent`), or `_permission`, `_skills`, `clis`, `_clis` or `_tools`, names no longer read: the message says what to write instead.
- A `grok` agent on a role with `mcp`-mode tools raises `HarnessUnrecoverable` on the first turn of a fork, when `network=False`, and when it is set up with web search off or another setting only `grok -p` takes. Turns with `output_schema` or a read-only permission run with the tools.
- An agent is refused for a role with a tool whose mode its harness does not take: `litellm` takes none.
