---
title: Write your first flow
description: Write a flow in one Python file and its hmz.toml, run it from the command line and from the app, give it a loop and a param, and read back what it did.
---

# Write your first flow

Write a flow in one Python file, describe it in an `hmz.toml`, and run it from the command line and the app. A flow is a Python function that tells agents what to do and in what order. Your flow runs an agent on a task, then sends it back to review and fix its work for as many rounds as you ask.

![A terminal runs hmz run with the new flow: the agent works, edits a file, runs the tests and answers](/shots/tutorials-first-flow-exec.svg)

## What you need

- `hmz` installed and one coding agent signed in. If you need to set this up, do [Finish your first task in the terminal](first-task-terminal.md) first.
- A project folder, such as `~/shop`. An empty folder works too.
- Enough Python to read an `async` function.

## 1. Create the flow files

Create a directory for the flow under `.hmz/flows/` in your project folder, where your own flows live:

```sh
cd ~/shop
mkdir -p .hmz/flows/polish
```

Create `.hmz/flows/polish/__init__.py` with this code:

```python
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
async def polish(
    task: str, *, agents: Agents, envs: Envs, params: FlowParams, ctx: FlowContext
) -> None:
    """Do the task, then read it over and fix it."""
    coder = agents["coder"]
    session = await coder.spawn()
    await coder.run(task, session=session)
```

| Part | Meaning |
| --- | --- |
| `Agents` | Agent roles the flow needs. This flow has one role, `coder`. You choose which coding agent fills it when you run the flow. |
| `Envs` | Where the agents work. `LocalEnv` is the folder you run the flow in. |
| `@flow` | Marks the function as a flow. The first line of the docstring is its description. |
| `coder.spawn()` | Opens a session, which is one conversation with the agent. |
| `coder.run()` | Takes one turn in the session: sends the text and waits for the agent to finish. The agent works in the folder you run the flow in. |

Then describe the flow beside it, in `.hmz/flows/polish/hmz.toml`. Use the `id` after `@local/` when you run a project flow. The `[entries.polish]` table names the function to run.

```toml
format = "0"
type = "flow"
id = "polish"
name = "Polish"
description = "Do the task, then read it over and fix it."

[entries.polish]
function = "__init__:polish"
```

Humanize finds every directory under `.hmz/flows/` that holds an `hmz.toml`. Check that it finds yours:

```sh
hmz flow list
hmz flow show @local/polish
```

`hmz flow list` prints `@local/polish` among the flows on offer. `hmz flow show @local/polish` prints the role `coder` the flow needs and the line to start it. If the flow is missing, `hmz flow list` prints the reason after the flows. Every key of the file is in [hmz.toml](../reference/hmz-toml.md).

## 2. Run it from the command line

Run the flow on a task. Pass `-f` to name the flow, `-a` to assign a coding agent to the `coder` role, and `-p budget.duration` to cap the run time. Every run needs a budget.

```sh
hmz run -f @local/polish -a coder=claude/claude-haiku-4-5 -p budget.duration=10m \
    "Add a discount code to checkout"
```

The agent takes one turn, as in the picture at the top of this page. The terminal prints each tool call, the agent's answer, and the token count, then exits.

To use another coding agent or model, change the value after `coder=`. See [Coding agents](../user/agents.md) for the full list.

## 3. Add a loop

Add `AGAIN` above the function and a `for` loop at the end so the agent reviews its own work twice in the same session:

```python
AGAIN = "Read your change again. Fix anything wrong or missing."


@flow(agents=Agents, envs=Envs, params=FlowParams)
async def polish(
    task: str, *, agents: Agents, envs: Envs, params: FlowParams, ctx: FlowContext
) -> None:
    """Do the task, then read it over and fix it."""
    coder = agents["coder"]
    session = await coder.spawn()
    await coder.run(task, session=session)
    for _ in range(2):
        await coder.run(AGAIN, session=session)
```

Save the file and run the same command again. There is nothing to rebuild or restart: the next run uses the saved file and takes three turns.

## 4. Add a param

Turn the loop count into a param so the caller can set it at run time. Subclass `FlowParams`, pass the class to `@flow` and the function signature, and use `params.rounds` in the loop:

```python
class Params(FlowParams):
    rounds: int = 2


@flow(agents=Agents, envs=Envs, params=Params)
async def polish(
    task: str, *, agents: Agents, envs: Envs, params: Params, ctx: FlowContext
) -> None:
    """Do the task, then read it over and fix it."""
    coder = agents["coder"]
    session = await coder.spawn()
    await coder.run(task, session=session)
    for _ in range(params.rounds):
        await coder.run(AGAIN, session=session)
```

Set the param with `-p`. If you omit it, `rounds` defaults to 2.

```sh
hmz run -f @local/polish -a coder=claude/claude-haiku-4-5 -p rounds=3 \
    -p budget.duration=10m "Add a discount code to checkout"
```

![The run with rounds=3: the agent does the task, then is sent over its change three more times](/shots/tutorials-first-flow-rounds.svg)

`hmz run` rejects unknown params before the flow starts. Here `round` is typed instead of `rounds`:

![hmz run refuses the param round: extra inputs are not permitted](/shots/tutorials-first-flow-refused.svg)

Each name in the file maps to a flag on the command line:

![The project flow name @local/polish follows -f, the agent role what follows -a, the param what follows -p, and the workspace is the folder you run in](/diagrams/tutorials-first-flow-1.svg)

## 5. Run it from the app

Open Humanize Desktop, or run `hmz web` in your project folder to open the same interface in a browser.

1. Click **New epic** in the sidebar.
2. Under the message box, check that **Folder** is your project.
3. Open the **Flow** menu beside it and pick `@local/polish` under `local`. The **Flow setup** panel opens beside the form.
4. In the panel, under **Agents**, check the coding agent chosen for `coder`, or open its menu to pick another. Under **Parameters**, set `rounds` to 3.
5. Under **Budget**, type 10 in **Time, min**.
6. Type the task in the box at the bottom and press <kbd>enter</kbd>.

![In the app: New epic, the Flow menu, @local/polish, rounds set to 3, ten minutes, the task, and the epic running to done](/shots/tutorials-first-flow-app.svg)

The app and the command line both use `@local/polish` for the project flow.

## 6. Read the epic

Click the session under the agent in the sidebar. Each run is recorded as an epic, now marked **Done**, and its graph shows one agent and one session. The session view shows the initial task followed by `rounds` review turns, with every tool call and answer.

![The session in the app: the task and three more turns, each with its tool calls and the agent's answer](/shots/tutorials-first-flow-session.svg)

## What you did

- Wrote a flow in `.hmz/flows/polish/` with one agent role and one environment, described it in its `hmz.toml`, and checked that Humanize finds it.
- Ran it with `hmz run` and from **New epic** in the app.
- Turned a single turn into a multi-turn loop in one session.
- Added a param and set it with `-p` and in the form.
- Inspected the completed epic turn by turn.

## Next

- [Build an actor–reviewer loop under test](review-loop.md): use two agents and test the flow without a real agent.
- [Anatomy of a flow](../builder/flow.md): see all `@flow` options and where flow files live.
- [Loops](../builder/loops.md) and [Params](../builder/params.md): learn more ways to stop a loop and define params.
- [Watch a run](../user/watch-a-run.md): read the graph and panels of an epic.
