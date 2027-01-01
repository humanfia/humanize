---
title: Sessions and turns
description: Open a session, take turns in it, read what it spent, cap or steer one turn, and handle the errors a turn raises.
---

# Sessions and turns

Open a session with `spawn` and take a turn in it with `run`. A session is one conversation with one agent, and a turn is one prompt and the agent's work until it answers.

![One session takes several turns: spawn opens it, each run is one turn that names its environment, and the session is closed when the flow call ends](/diagrams/builder-turns-1.svg)

## Open a session and take turns

Call `spawn()` on an agent, then pass that session to `run`. The agent remembers earlier turns in the same session, so your second prompt needs no repeated context.

::: code-group

```python [.hmz/flows/finish/__init__.py]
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


@flow(agents=Agents, envs=Envs, params=FlowParams)
async def finish(
    task: str, *, agents: Agents, envs: Envs, params: FlowParams, ctx: FlowContext
) -> str:
    """A coder does the task, then says what it changed in one line."""
    coder = agents["coder"]
    session = await coder.spawn()
    await coder.run(task, session=session)
    line = await coder.run("Say what you changed in one line.", session=session)
    return f"{line} ({session.usage.output_tokens} tokens written)"
```

```toml [.hmz/flows/finish/hmz.toml]
format = "0"
type = "flow"
id = "finish"
name = "Finish"

[entries.finish]
function = "__init__:finish"
```

:::

`spawn()` takes no arguments and starts nothing; the agent's CLI starts on the session's first turn. `run` takes:

| Argument | Meaning |
| --- | --- |
| `prompt` | What to tell the agent. |
| `session=` | The session the turn is taken in. Required. |
| `env=` | Where this turn alone works, instead of the default environment. Still accepted; prefer `with`. |
| `harness_env=` | Where the agent's CLI runs (`Env \| None`): `None` for Auto, the turn's target `Env` to force running on the target, or another `Env` to force running there. See [Where the harness runs](#where-the-harness-runs). |
| `output_schema=` | A pydantic model to get back instead of text. See [Typed answers](shapes.md). |
| `budget=` | A `Budget` for this turn alone. |
| `effort=` | [Switch effort for one turn](#switch-effort-for-one-turn) without changing the agent's default. |

Run the flow from the CLI:

```sh
hmz run -f @local/finish -a coder=claude/claude-haiku-4-5 \
    -p budget.output_tokens=20000 "Add a coupon code to checkout"
```

![The command's output: one agent works twice, first editing and testing, then answering the second prompt in one line](/shots/builder-turns-exec.svg)

*Two turns, one agent name: both went to the same session.*

Open the epic in Humanize Desktop and select its session in the sidebar to see it as one thread: each prompt from the flow, followed by what the agent did and said.

![Humanize Desktop with the epic open on the coder's session: the task and its answer, then the second prompt and its one-line answer; the side panel counts 2 turns and 1 session](/shots/builder-turns-thread.svg)

*One session, two turns.*

## Choose where turns work

A turn works in the flow's default environment. At the top of an epic that is the epic's workspace: the directory the epic was started in. Make another environment the default with `with`:

```python
package = await workspace.derive_subdir(subdir="shop")
with package:
    await coder.run(task, session=session)  # works in shop/
await coder.run("Say what you changed.", session=session)  # back in the workspace
```

`current_env()` returns the default environment. A flow you call starts in yours; see [Environment roles](environments.md#the-default-environment).

## Where the harness runs

The harness is the agent's CLI process. When a turn works in an environment on this machine, the harness is on this machine too. When the environment is on another machine, such as an SSH host or a container, pass `harness_env: Env | None` (`harness_env=`) to `run` to choose where the harness runs:

| `harness_env=` | Mode | The harness | Limits |
| --- | --- | --- | --- |
| `None`, the default | **Auto** | The CLI installed in the turn's target `Env`, where it is installed and the turn can be held there; otherwise Humanize's own, on this machine (or an eligible harness environment). | A missing CLI does not fail the turn. Humanize's own harness on this machine works in a mirror, which needs Linux here: on a Mac, such a turn fails. |
| The turn's target `Env` (e.g. `env=box, harness_env=box`) | **Forced target** | The CLI installed in that `Env`, running directly there, with no mirror. | Needs the CLI installed and signed in there. Raises `HarnessNotInstalled` where it is not installed, `HarnessSandboxed` where that machine cannot fence the role's permission, `HarnessUnrecoverable` where the machine cannot be asked or does not answer within five minutes, and `UnsupportedOperation` with an `on_pre_tool_use` or `on_permission_request` hook attached, for a session carried on from a [resumable epic](resumable.md), and for `dsh`, `kimi`, `mcode` and `qwen`, which run only on this machine. |
| Another `Env` (e.g. `env=box, harness_env=envs["workspace"]`) | **Forced other** | Humanize runs the harness in the chosen `Env`, reaching the turn's target `Env` over the node edge (in a mirror when the two are on different machines). | On a machine other than this one: that machine's own sign-in, and no fence, so `HarnessSandboxed` if the role's permission fences anything. Raises `HarnessNotInstalled` where the CLI is not installed there, and `HarnessUnrecoverable` where that machine cannot be asked or does not answer within five minutes. `dsh`, `kimi`, `mcode` and `qwen` run only on this machine: one that is installed there raises `UnsupportedOperation`, and one that is not raises `HarnessNotInstalled` first, but for a `qwen` role with `MemoryAgentMixin` (which `QwenCodeAgent` includes): that raises `UnsupportedOperation` whether or not it is installed. |

A turn can be held in its target `Env` when that machine can fence the role's permission, no `on_pre_tool_use` or `on_permission_request` hook is attached, and the session is not carried on from a resumable epic. Reflective tools of both modes work wherever the harness runs, but for the `mcp`-mode tools of `agy` and `cursor-agent`; see [Tools the agent can call](tools.md).

Passing `envs["workspace"]` (a `LocalEnv` on this machine) gives the harness every local feature: the fence, hooks and resumable sessions. One hook is the exception: on `claude` and `qwen`, `on_pre_tool_use` needs an environment with no anchor, whose driver's [target](env-drivers.md#sandbox) is `local`, such as a `LocalEnv` or a `local/PATH` environment. In an anchored environment, a turn with that hook attached fails wherever its harness runs: `UnsupportedOperation` for the CLI installed there, and `HarnessUnrecoverable` before the CLI starts for Humanize's own.

::: code-group

```python [.hmz/flows/review/__init__.py]
from hmz.flows import (
    Agent,
    AgentCollection,
    Env,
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
    box: Env


@flow(agents=Agents, envs=Envs, params=FlowParams)
async def review(
    task: str, *, agents: Agents, envs: Envs, params: FlowParams, ctx: FlowContext
) -> str:
    """A coder works in the box, with Humanize's harness forced onto the local workspace Env."""
    coder, box = agents["coder"], envs["box"]
    session = await coder.spawn()
    # Force the harness onto envs["workspace"], working in a mirror of box
    return await coder.run(
        task, session=session, env=box, harness_env=envs["workspace"]
    )
```

```toml [.hmz/flows/review/hmz.toml]
format = "0"
type = "flow"
id = "review"
name = "Review"

[entries.review]
function = "__init__:review"
```

:::

- A session's first turn decides where its harness runs. A later turn that asks for another place raises `UnsupportedOperation`.
- What fails, such as `HarnessNotInstalled` or `HarnessSandboxed`, fails at the turn, not before the epic starts. Catch it like any other [turn error](#handle-turn-errors).
- A mirror needs Linux on the harness's machine.
- A `litellm` agent takes no `harness_env`: leave it `None`; any other value raises `UnsupportedOperation`. The person (`Outworlder`) has none, and raises `UnsupportedOperation` for one too.
- Qwen Code, MiniMax Code, Oh My Pi, Grok Build and MiMo Code keep their own memory out of a turn only when the harness runs on this machine, so with `None` they run here, and an `Env` elsewhere raises `UnsupportedOperation`. See [Memory across sessions](../user/security.md#memory-across-sessions).
- Chats always use the default (`None`, Auto).

## Read the turn's answer

`run` returns the text of the agent's last message as a `str`. Pass `output_schema` to get an instance of that model instead, or `OutputSchemaError` if the answer does not fit.

Tool calls and file edits stay in the environment and the epic's record, not in the return value.

## Read session usage and follow session rules

Read `session.agent` and `session.usage` to inspect a session.

| Property | Value |
| --- | --- |
| `session.agent` | The agent whose conversation this is. |
| `session.usage` | A `Usage`: what the session's turns have spent so far. |

`Usage` has four live fields: `duration` (a `timedelta` of time spent in turns), `cost` (USD), `output_tokens`, and `cost_complete` (whether `cost` is everything the turns cost). Read `ctx.usage` for the whole flow call's spend; see [Budgets in a flow](budgets.md).

Sessions follow these rules:

- Run one turn at a time per session. A second `run` on a busy session raises `SessionError`.
- Run concurrent turns by opening two sessions on the same agent. See [Concurrent turns](async.md).
- Hold the session in a variable while you have turns left. You never close a session yourself; it closes when the flow call ends or nothing references it.
- Open a fresh session inline with `session=await coder.spawn()` when a turn needs no memory of earlier ones.
- A session has no environment of its own; each turn works in the default environment of the moment it is taken. Moving a session to another directory on a later turn works only on some harnesses; see [Machines and moving sessions](machines.md).
- Continue from one point in two directions by branching; see [Branch a conversation](branching.md).

## Cap one turn

Pass `budget=` to `run` to limit a single turn. The turn obeys whichever leaves less between its own budget and the flow's budget.

```python
import datetime

from hmz.flows import Budget, BudgetExceeded

try:
    notes = await coder.run(
        "Write the release notes.",
        session=session,
        budget=Budget(duration=datetime.timedelta(minutes=5), graceful=False),
    )
except BudgetExceeded as spent:
    if not spent.own:
        raise  # the flow's budget is spent: every later turn would raise too
    notes = ""
```

Set at least one of `duration`, `cost`, or `output_tokens` on `Budget`:

- Set `graceful=False` to stop the agent at the limit and raise `DurationExceeded`, `CostExceeded`, or `OutputTokensExceeded` (all subclasses of `BudgetExceeded`).
- Leave `graceful=True` (the default) to let a turn finish and return normally when it hits its own limit.
- Check `spent.own` when catching `BudgetExceeded`. `True` means only this turn's budget ran out, so the flow can take another turn in the session; `False` means the flow's or caller's budget is spent.

## Switch effort for one turn

Choose a rung from the [harness's ladder](../reference/agents.md#effort-ladders) for one call to `run`. The choice covers the whole call, including a [goal](goals.md), steers and any continuation requested by a `STOP` hook.

```python
await coder.run(f"Plan how to {task}", session=session, effort="high")
await coder.run("Implement the plan.", session=session, effort="low")
await coder.run("Summarize the changes.", session=session)
```

The last turn inherits the conversation's setting. Passing `None` or `""` does the same. Pass `"auto"` for the harness default. A generic `acp` role or `Outworlder` ignores `"auto"` and rejects named rungs.

A fixed-rung model ID takes precedence, followed by a [nous](../user/nous.md) node pin and then an explicit role setting. A virtual role's entry pin applies only to that node. Unpinned fallbacks translate the effort to their harness's ladder.

For a named request, Humanize checks the ladder and looks for an eligible model before placement, session opening or hooks. It skips candidates whose cached model list rules out the effective rung. If none can serve it, `HarnessMissing` leaves the session and pending forks unchanged. Use **Refresh models** under the account's models to refresh a stale list. Later turns, forks and saved flow state keep their own settings.

## Steer a running turn

Call `steer` on an agent with `SteeringAgentMixin` to send words into a running turn.

![Steering a turn under way: queued, the agent finishes its step and then takes the words; not queued, the step is cut and the turn goes on from the words](/diagrams/builder-turns-2.svg)

Start the turn as a task, then call `steer`:

```python
import asyncio

from hmz.flows import Agent, AgentCollection, SteeringAgentMixin


class Coder(Agent, SteeringAgentMixin):
    """A coder the flow can steer."""


class Agents(AgentCollection):
    coder: Coder


# in the flow function
turn = asyncio.create_task(coder.run(task, session=session))
done, _ = await asyncio.wait({turn}, timeout=600)
if not done:
    await coder.steer("Wrap up: keep what works and stop.", session=session)
answer = await turn
```

| Argument | Meaning |
| --- | --- |
| `prompt` | What to say. |
| `session=` | The session whose turn it is. Required. |
| `queued=` | `True`, the default: the agent takes the words when it next looks, and carries on. `False`: the current step is interrupted and the turn goes on from the words. |

`steer` returns `None` immediately, while `run` still returns the turn's final answer. `steer` raises `SessionError` if the session is another agent's, is closed, or has no turn running, and `CapabilityNotGranted` if the role lacks `SteeringAgentMixin`.

Use one of the harnesses that support steering: `claude`, `codex`, `kimi`, `pi`, or `omp`. Assigning any other harness to a role with `SteeringAgentMixin` fails before the flow starts with `CapabilityMissing`.

Steer a running turn manually from the app or terminal; see [Talk to a running flow](../user/steering.md).

## Handle turn errors

Import turn exceptions from `hmz.flows`.

| `run` raises | When |
| --- | --- |
| `SessionError` | The session is another agent's, is closed, or is already taking a turn. Also when the turn was interrupted, a hook blocked the prompt, or the `env`'s directory does not exist. |
| `CapabilityNotGranted` | The prompt starts with `/goal` or `/loop` and the role lacks the mixin. See [Goals](goals.md). |
| `BudgetExceeded` | A budget over the turn is spent, before or during the turn. A flow's budget, once spent, stays spent. |
| `FlowCancelled` | The epic, or the flow that called this one, has already ended. `spawn` and `steer` raise it too. |
| `UnsupportedOperation` | The harness cannot do this, such as carry the session to another machine, run where `harness_env` asks, or take a named `effort` (other than `""` or `"auto"`) on an `Outworlder` or generic `acp` role. |
| `ValueError`, `TypeError` | `effort` is not on the harness's ladder (`ValueError`), or `effort` is neither `None` nor a `str` (`TypeError`). |
| `OutputSchemaError` | The answer does not fit `output_schema`. |
| `HarnessNotInstalled`, `HarnessMissing`, `HarnessSandboxed` | The CLI is missing, cannot start or cannot enforce the role's permission. `HarnessMissing` also covers a nous with no model that can serve the requested effort. |
| `HarnessRefused`, `HarnessThrottled`, `ModelUnavailable` | The provider refused the credential, the rate or quota, or the model. |
| `HarnessContended`, `HarnessKilled`, `HarnessDropped` | Another turn held the CLI's local store, the CLI died, or the connection broke. |
| `HarnessUnrecoverable` | The turn failed for a reason no retry would change. |

Catch `HarnessError` to handle any failed turn. Every exception in the table except `CapabilityNotGranted`, `BudgetExceeded`, `FlowCancelled`, `ValueError`, and `TypeError` inherits from `HarnessError`. This example falls back to a `backup` role when throttled:

```python
from hmz.flows import HarnessError, HarnessThrottled

try:
    answer = await coder.run(task, session=session)
except HarnessThrottled:
    answer = await backup.run(task, session=await backup.spawn())
except HarnessError as failed:
    answer = f"The coder could not answer: {failed}"
```

Cancel the task awaiting `run` to interrupt the agent and raise `asyncio.CancelledError`. See [Context, errors and cleanup](context.md) for the full exception tree.

## Test a session

Run the flow under a tight budget, and count the sessions that opened and what they were told. See [Test a flow](testing.md).

```python
# tests/test_finish.py
from hmz.sdk import Hmz


def test_both_turns_go_to_one_session() -> None:
    run = Hmz().run(
        "@local/finish",
        "Add a coupon code to checkout",
        agents={"coder": "claude/claude-haiku-4-5"},
        budget={"output_tokens": 20000, "duration": 600},
    )
    opened: list[str] = []
    run.opened(lambda role, session: opened.append(role))

    assert run.run().endswith(" tokens written)")
    assert opened == ["coder"]
```

This starts a real agent. To test what a flow says in each turn without one, put its turns in a function that takes the agent, and call it with a stand-in that keeps the prompts.

## Good to know

- Agents never pause for approval. Limit what a turn can do with role permissions and hooks; see [Skills and permissions](skills.md) and [Hooks](hooks.md).
- Calling `steer` before the turn starts raises `SessionError`. Wait before steering, as shown in the example.
- A `litellm` agent has no workspace: it ignores the default environment, and raises `UnsupportedOperation` if given one with `env=`.
- Passing an `env` that the epic did not provide to the flow raises `TypeError`.
- Humanize calculates cost from its price table. A model missing from the table reports a cost of 0, so cap it with `duration` or `output_tokens`.
- Repeat turns until a condition holds with [Loops](loops.md).
