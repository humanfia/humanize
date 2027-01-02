---
title: Anatomy of a flow
description: Write a flow function with @flow, put it where Humanize finds it, and run it by name from the app, the terminal, the command line and Python.
---

# Anatomy of a flow

A flow is an `async def` function decorated with `@flow`. Its parameters declare the agents, environments, pools and parameters the flow needs: each is read off its type annotation. Humanize checks the run configuration against that declaration and passes the validated objects to your function.

![What a run gives is checked against what @flow declares, and the function is handed the task, agents, envs, params and ctx](/diagrams/builder-flow-1.svg)

## Write a flow

Import everything from `hmz.flows` and save this file as `flows/tidy/__init__.py` in your project:

```python
from hmz.flows import Agent, FlowContext, FlowParams, LocalEnv, flow

AGAIN = "Read your change again. Fix anything wrong or missing."


class Params(FlowParams):
    rounds: int = 1


@flow
async def tidy(
    task: str, coder: Agent, workspace: LocalEnv, params: Params, ctx: FlowContext
) -> str:
    """Do the task, then read it over and fix it."""
    session = await coder.spawn()
    said = await coder.run(task, session=session)
    for _ in range(params.rounds):
        said = await coder.run(AGAIN, session=session)
    return said


@flow(name="once")
async def tidy_once(task: str, coder: Agent) -> str:
    """Do the task in one turn."""
    return await coder.run(task, session=await coder.spawn())
```

`coder: Agent` declares an agent role named `coder`, `workspace: LocalEnv` an environment role named `workspace`, and `params: Params` a parameter named `rounds`. The rest is standard Python.

Then describe the flow in `flows/tidy/hmz.toml`, beside it. Each `[entries.<key>]` table declares one entry point, and `function` names the `@flow` function it runs as `<module>:<function>`:

```toml
format = "0"
type = "flow"
name = "Tidy"
description = "Do the task, then read it over and fix it."

[entries.main]
function = "__init__:tidy"

[entries.once]
function = "__init__:tidy_once"
description = "Do the task in one turn."
```

`id` is what the flow is called (`[a-z][a-z0-9_-]*`). `<module>` is a dotted path from the flow's directory, and `__init__` means its own `__init__.py`. Humanize never guesses an entry point: a function the file does not declare is not one, and one that is not decorated with `@flow` is refused. Every key of the file, and how it is checked, is in [The hmz.toml file](../reference/hmz-toml.md).

## Declare what the flow takes

Every parameter after the task declares one thing, by its annotation:

| Annotation | Declares | Passed as |
| --- | --- | --- |
| An `Agent` type, such as `Agent` or a role type of yours | An agent role named as the parameter | The agent |
| An `Env` type, such as `LocalEnv` or a role type of yours | An environment role named as the parameter | The environment |
| An `EnvPool[E]` type | A pool role named as the parameter. See [Pools](pools.md) | The pool |
| Any of the three, `\| None`, with the default `None` | A role that may be left out | The role, or `None` |
| An `AgentCollection`, `EnvCollection` or `EnvPoolCollection` subclass | Every role of that kind at once | An instance of the collection |
| A `FlowParams` subclass | The settings. See [Params](params.md) | The validated params |
| `FlowContext` | Nothing: the call's context | `ctx`. See [Context, errors and cleanup](context.md) |

A flow that takes no parameters model gets `FlowParams`. A collection groups roles that several flows share, and is read by attribute, typed as each role is:

```python
from hmz.flows import AgentCollection, EnvCollection


class Agents(AgentCollection):
    coder: Agent
    reviewer: Agent | None = None


class Envs(EnvCollection):
    workspace: LocalEnv


@flow
async def tidy(task: str, agents: Agents, envs: Envs, params: Params) -> str:
    session = await agents.coder.spawn()
    return await agents.coder.run(task, session=session)
```

Collections can also be given to `@flow` as `agents=`, `envs=`, `params=` and `pools=`, each on its own: given there only, given only as the annotation, or both, and then they must be the same class. A flow written as `@flow(agents=Agents, envs=Envs, params=Params)` with `async def tidy(task, *, agents, envs, params, ctx)` and reading `agents["coder"]` still works unchanged: a parameter named `agents`, `envs`, `pools`, `params` or `ctx` whose annotation declares nothing is read by its name.

Any other parameter must have a default value. The function's return value becomes the result of the run, and is returned to any parent flow that calls it.

## `@flow` arguments

`@flow` is used bare, or with any of these keyword arguments:

| Argument | Description |
| --- | --- |
| `agents`, `envs`, `params`, `pools` | Optional. The collections and params model, as described above. |
| `name` | The name the flow is shown under when its entry point in `hmz.toml` gives none. Defaults to the function name. Allows letters, digits, `_`, `.`, and `-`, and cannot start with `.` or `-`. |
| `description` | The summary shown in flow pickers when the entry point in `hmz.toml` gives none. Defaults to the first line of the function docstring. |
| `env` | A `LocalEnv` subclass naming the mixins and hardware needed where the flow itself runs. An epic whose `--flow-env` lacks one of them is refused before the flow starts. |
| `hidden` | `True` marks a helper flow: a module you import yourself, outside any flow's directory, never stands for it. Pickers list only the entry points `hmz.toml` declares, whatever this says. Defaults to `False`. |
| `resumable` | `True` allows resuming a stopped run and gives the flow persistent state. Defaults to `False`. See [Resumable flows](resumable.md). |

The decorator returns a `Flow` object exposing `description`, `expected_agents`, `expected_envs`, `expected_params`, `expected_pools`, `expected_flow_env`, and `resumable`. Other flows can call this object directly; see [Call another flow](calling-flows.md).

## Put the flow where Humanize finds it

A flow is a directory holding an `hmz.toml`. Keep it where you like; a common place is `flows/` in the project. There is no installation step: name the flow by its path, starting with `./`, `../`, `/` or `~/`, and Humanize reads it where it is, afresh each time an epic of it starts.

```text
flows/
└── tidy/                  a flow: ./flows/tidy and ./flows/tidy:once
    ├── hmz.toml           what the flow is called and its entry points
    ├── __init__.py        the flows
    ├── prompts.py         imported as `prompts` or `.prompts`
    └── skills/            skills the flow brings
```

A relative path is taken on the machine of the flow env, from its directory. Use `skills/` in the flow's directory for skills it brings (see [Skills and permissions](skills.md)). To share the flow, put it in a repository and name it by its id; see [Publish a flow](publishing.md).

## Declare several entry points

A flow can declare any number of entry points, in any of its modules. Append `:<key>` to the flow's path or id, as in `./flows/tidy:once`. A name without a key runs the entry point `main`; a flow with no `main` must be named with a key. A `name` or `description` on an entry point is shown instead of the function's own name and docstring.

## Name a flow

A flow is named by its path or by its id, never by a short name:

| Syntax | Target |
| --- | --- |
| `./flows/tidy` | The entry point `main` of the flow in `flows/tidy/`. |
| `./flows/tidy:once` | The entry point `once` of that flow. |
| `~/flows/tidy` | A path from your home directory on the machine of the flow env. |
| `github.com/alex/review-flow` | The flow at the root of that GitHub repository, on its default branch. |
| `github.com/humanfia/basic-flows/goal@goal-v0.3.0` | The flow in the directory `goal` of that repository, at that tag. |

An id is fetched by git, over https, on the machine of the flow env; a version is a whole commit id, a tag or a branch. A short name such as `tidy` is refused before the daemon is called, with a message that gives the forms above. The whole grammar is in [the command line reference](../reference/cli.md#flow-references); [Find and name flows](../user/flows.md) shows the catalogue that lists published ones.

## Run the flow

### In the app

1. Click **New epic**.
2. Click **Flow** under the message box and select `./flows/tidy:main`.
3. Assign an agent to `coder` under **Agents**, set `rounds` under **Parameters**, set a budget, enter your task, and press <kbd>enter</kbd>.

![Humanize Desktop's New epic page: the Flow menu lists ./flows/tidy:main and ./flows/tidy:once with their descriptions, and picking ./flows/tidy:main shows the coder role and the rounds parameter](/shots/builder-flow-app.svg)

*The description under each flow name is the entry point's `description` in `hmz.toml`.*

### In the terminal

1. Type `/flow ./flows/tidy:main` in `hmz`.
2. Assign an agent to `coder`, set the parameters and budget, and select **Save**.
3. Type `/flow ./flows/tidy:main <task>` to start the run.

![The terminal interface after /flow ./flows/tidy:main: a row for the coder role, then params, budget, profiling and backup, and a Save button](/shots/builder-flow-tui.svg)

### From the command line

```sh
hmz run -f ./flows/tidy:main -a coder=claude/claude-haiku-4-5 -p budget.duration=10m "Add a discount code to checkout"
```

Pass `-a` for each agent role, `-e` for each environment role, and `-p` for parameters and budget limits. Every run requires a budget. You can omit `-e` for `workspace` because `LocalEnv` defaults to the current directory. See [Start an epic](../user/epics.md) for all CLI flags.

![hmz run -f ./flows/tidy:main in a terminal: the agent edits a file and answers, then is told to read it again, runs the tests and answers again](/shots/builder-flow-exec.svg)

### From Python

Start the flow from a program with `hmz.sdk`. Run it from the project folder:

```python
from hmz.sdk import Hmz

run = Hmz().run(
    "./flows/tidy:main",
    "Add a discount code to checkout",
    agents={"coder": "claude/claude-haiku-4-5"},
    budget={"duration": 600},
)
print(run.run())
```

`run.run()` returns what the flow returned. See [The Python SDK](sdk.md) for the rest, and [Test a flow](testing.md) to test one from pytest.

## Use other Python packages

A flow imports the standard library, `hmz.flows` and what that depends on, such as pydantic. List any other package it imports under `dependencies` in its `hmz.toml`, above the first `[entries.<key>]` table, as [PEP 508](https://peps.python.org/pep-0508/) requirements:

```toml
format = "0"
type = "flow"
name = "Tidy"
dependencies = [
  "httpx>=0.28",
  "hmz-sdk",
  "house-style @ git+https://github.com/alex/house-style@v2",
]

[entries.main]
function = "__init__:tidy"
```

- `hmz.sdk` is a package like any other here: a flow that imports it, for example to raise `hmz.sdk.Refused`, lists `hmz-sdk`.
- A requirement names a package of an index, or an `https://` or `git+https://` URL without a `$`. Humanize refuses a flow that lists anything else, such as a path or an option of pip, before it installs anything.
- The first time a flow is shown, checked or run on a machine, Humanize makes a Python environment there with [uv](https://docs.astral.sh/uv/), or with `venv` and `pip` where there is no uv. That can take minutes. Later runs, and other flows with the same list, use it again.
- If a package cannot be installed, the flow does not start, and the message says why.
- On this machine, a `HMZ_PYTHON` you set is used as it is where it has `hmz-flowrt`, and nothing is installed for a flow: install what it needs there yourself.
- A flow [loads another](calling-flows.md) into its own process, so list what that one lists too, written the same.
- A private `git+https://` repository needs a [sign-in kept for its host](../reference/environment.md#repositories-somebody-else-names).

## Write a flow in another language

A flow runs in a process of its own, a *flow worker*. For a flow in Python, as on this page, that is Humanize's own worker, which imports the flow. With `format = "1"`, `hmz.toml` names a program of yours instead, in any language:

```toml
format = "1"
type = "flow"
name = "Tidy"

[exec]
command = ["./bin/tidy"]
setup = ["make", "build"]

[entries.main]
description = "Do the task, then read it over and fix it."
```

For a flow named by its id, Humanize runs `setup` once per commit on each machine, in its own copy of the fetched directory, and starts `command` there. A flow named by its path runs no `setup`: build it yourself, and Humanize starts `command` in the flow's directory. The program connects to the Unix socket that `HMZ_FLOW_CALLBACK=<token>:<socket>` names and speaks JSON-RPC 2.0 over it, one JSON object a line. It asks for work with `worker.take`: `flow.describe`, to say which roles and params an entry takes, and `flow.run`, to run it. While it runs, it opens sessions, runs agents and works in environments with calls such as `session.open`, `agent.run` and `env.exec`, and answers each piece of work with `worker.done`. Every call is in [`protocol/flow/openrpc.json`](https://github.com/humanfia/humanize/blob/main/protocol/flow/openrpc.json).

Everything a flow gets from Humanize -- budgets, agents, environments, the record of the run -- is the same whichever way it is written.

## Validation rules

Humanize validates a Python flow's definition before starting a run and raises `FlowDefinitionError` if any rule is broken.

![hmz run refuses ./flows/tidy:main because the function cannot take a positional task](/shots/builder-flow-wrong.svg)

A valid flow meets these requirements:

1. The function is defined with `async def`.
2. The function accepts the task as its first positional argument.
3. Humanize passes roles, collections, the params model and the optional context by keyword. Any other parameter after the task needs a default.
4. If you declare collections or a params model, use the corresponding types in [Declare what the flow takes](#declare-what-the-flow-takes).
5. No param of the flow is named `budget`, which is reserved for `-p budget.<limit>=`.
6. The flow's directory holds an `hmz.toml` whose every entry point names a function decorated with `@flow`.

## Good to know

- Humanize ships with no built-in flows; every flow is either written by you or named by the id of a published one.
- To customize a published flow, copy its directory into your project, edit the copy, and name it by its path.
- Importing `hmz.flows` is cheap: it loads pydantic and none of Humanize's runtime, which is imported when `@flow` first decorates a function.
- A flow and its role classes can be declared inside a function: the role annotations are resolved when the flow is first used.
- Looking at a flow in a picker reads only its `hmz.toml`. Showing, checking, setting up or running a flow imports it, in its worker. The terminal also loads flows to read saved setups.
- Each flow is imported under a module name of its own, and its directory is never put on `sys.path`. A module that imports a module at the top of its own flow by a plain name (`import prompts`) gets its own flow's, as `from . import prompts` does, so two flows that each keep a `prompts.py` can be loaded in one run; `importlib.import_module("prompts")` finds nothing by that name.
- Legacy name formats like `local/tidy` or paths missing a leading `./` are rejected with a message showing the updated syntax. A flow without an `hmz.toml` is not found.
