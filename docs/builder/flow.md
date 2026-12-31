---
title: Anatomy of a flow
description: Write a flow function with @flow, put it where Humanize finds it, and run it by name from the app, the terminal, the command line and Python.
---

# Anatomy of a flow

A flow is an `async def` function decorated with `@flow`. Its parameters declare the agents, environments, pools and parameters the flow needs: each is read off its type annotation. Humanize checks the run configuration against that declaration and passes the validated objects to your function.

![What a run gives is checked against what @flow declares, and the function is handed the task, agents, envs, params and ctx](/diagrams/builder-flow-1.svg)

## Write a flow

Import everything from `hmz.flows` and save this file as `.hmz/flows/tidy/__init__.py` in your project:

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

Then describe the flow in `.hmz/flows/tidy/hmz.toml`, beside it. Each `[entries.<key>]` table declares one entry point, and `function` names the `@flow` function it runs as `<module>:<function>`:

```toml
format = "0"
type = "flow"
id = "tidy"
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

Place your flows in one of two folders. Humanize reads them directly without an installation step and reloads them automatically when you edit the files.

| Folder | Flowverse | Scope |
| --- | --- | --- |
| `.hmz/flows/` in the project | `local` | Runs started in this project. |
| `~/.local/share/hmz/flows/` | `user` | All your projects on this machine. |

Humanize searches each folder all the way down. Every directory holding an `hmz.toml` is a flow, and so is every `.zip`, `.tar`, `.tar.gz`, `.tgz` or `.tar.xz` archive holding one at its root or inside its one top-level directory. Nothing inside a flow is searched further, so the layout around your flows is up to you:

```text
.hmz/flows/
├── tidy/                  a flow: @local/tidy:main and @local/tidy:once
│   ├── hmz.toml           what the flow is called and its entry points
│   ├── __init__.py        the flows
│   ├── prompts.py         imported as `prompts` or `.prompts`
│   └── skills/            skills the flow brings
├── team/
│   └── review.tar.gz      an archive of a flow whose id is review: @local/review
└── _notes/                not searched: its name starts with `_`
```

Names starting with `_` or `.` are skipped, and so is a directory with no `hmz.toml` anywhere below it. A flow whose `hmz.toml` cannot be read, or whose `id` another flow in the same folder already has, is skipped with the reason, which `hmz flow list` prints after the flows. An archive is unpacked once into Humanize's cache (see [Files](../reference/files.md#the-cache-directory)) and loaded from there. Use `skills/` in the flow's directory for skills it brings (see [Skills and permissions](skills.md)).

## Declare several entry points

A flow can declare any number of entry points, in any of its modules. Append `:<key>` to the flow name, as in `@local/tidy:once`. You can omit the key when the flow declares just one entry point. Otherwise, Humanize refuses the name and lists the keys. A `name` or `description` on an entry point is shown instead of the function's own name and docstring.

## Reference a flow by name

Use `@local/<id>` or a path for flows under `.hmz/flows/`. After upgrading, update commands, SDK calls, tests and CI scripts that used the bare id. A bare name skips the project even if it contains the only match. A project flow can still call a sibling by bare name with `load`.

![A bare name searches user flows, official installs and other installs. A project flow needs @local/ or a path.](/diagrams/builder-flow-2.svg)

Qualify the name to target a specific source:

| Syntax | Target |
| --- | --- |
| `tidy` | Search your user flows, then flows installed from `official`, then flows installed from other flowverses. The first match must declare one entry point. |
| `tidy:once` | The entry point `once` of the flow `tidy`. |
| `@local/tidy:main` | The project flow in `.hmz/flows/`. |
| `@user/tidy:main` | Your user flow in `~/.local/share/hmz/flows/`. |
| `@theirs/review` | A flow installed from the `theirs` flowverse. |
| `./drafts/tidy:main` | A path starting with `.`, `/`, or `~` to a flow directory or archive. |
| `git+https://github.com/humanfia/flows@humanize1-v0.3.0#humanize1:rlcr` | A flow directory (or archive) in a git repository, run directly without installing: here RLCR, at one of its tags. |

Pickers list flows from `official` first, then other flowverses, then the project and finally your user flows. Both pickers and bare name lookup put the other flowverses in two groups. Those named by a ref come first, followed by those without a ref. Each group is sorted by flowverse name.

A name finds only your own flows and installed flows. If you name an uninstalled flow from a known flowverse, the run is refused with a message that says where to install it. See [Find and install flows](../user/flows.md) and the [catalogue of official flows](https://humanfia.ai/flows/).

## Run the flow

### In the app

1. Click **New epic**.
2. Click **Flow** under the message box and select `@local/tidy:main`.
3. Assign an agent to `coder` under **Agents**, set `rounds` under **Parameters**, set a budget, enter your task, and press <kbd>enter</kbd>.

![Humanize Desktop's New epic page: the Flow menu lists @local/tidy:main and @local/tidy:once with their descriptions, and picking @local/tidy:main shows the coder role and the rounds parameter](/shots/builder-flow-app.svg)

*The description under each flow name is the entry point's `description` in `hmz.toml`.*

### In the terminal

1. Type `/flow @local/tidy:main` in `hmz`.
2. Assign an agent to `coder`, set the parameters and budget, and select **Save**.
3. Type `/flow @local/tidy:main <task>` to start the run.

![The terminal interface after /flow @local/tidy:main: a row for the coder role, then params, budget, profiling and backup, and a Save button](/shots/builder-flow-tui.svg)

### From the command line

```sh
hmz run -f @local/tidy:main -a coder=claude/claude-haiku-4-5 -p budget.duration=10m "Add a discount code to checkout"
```

Pass `-a` for each agent role, `-e` for each environment role, and `-p` for parameters and budget limits. Every run requires a budget. You can omit `-e` for `workspace` because `LocalEnv` defaults to the current directory. See [Start an epic](../user/epics.md) for all CLI flags.

![hmz run -f @local/tidy:main in a terminal: the agent edits a file and answers, then is told to read it again, runs the tests and answers again](/shots/builder-flow-exec.svg)

### From Python

Start the flow from a program with `hmz.sdk`. Run it from the project folder:

```python
from hmz.sdk import Hmz

run = Hmz().run(
    "@local/tidy:main",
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
id = "tidy"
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
- The first time a flow with `dependencies` is shown, checked or run on a machine, and the first time one without any is run, Humanize makes a Python environment there with [uv](https://docs.astral.sh/uv/), or with `venv` and `pip` where there is no uv. That can take minutes. Later runs, and other flows with the same list, use it again.
- If a package cannot be installed, the flow does not start, and the message says why.
- On this machine, a `HMZ_PYTHON` you set is used as it is where it has `hmz-flowrt`, and nothing is installed for a flow: install what it needs there yourself.
- A flow [loads another](calling-flows.md) into its own process, so list what that one lists too, written the same.
- A private `git+https://` repository needs a [sign-in kept for its host](../reference/environment.md#repositories-somebody-else-names).

## Write a flow in another language

A flow runs in a process of its own, a *flow worker*. For a flow in Python, as on this page, that is Humanize's own worker, which imports the flow. With `format = "1"`, `hmz.toml` names a program of yours instead, in any language:

```toml
format = "1"
type = "flow"
id = "tidy"
name = "Tidy"

[exec]
command = ["./bin/tidy"]
setup = ["make", "build"]

[entries.main]
description = "Do the task, then read it over and fix it."
```

Humanize runs `setup` once, as the flow is installed, and starts `command` in the flow's directory. The program connects to the Unix socket that `HMZ_FLOW_CALLBACK=<token>:<socket>` names and speaks JSON-RPC 2.0 over it, one JSON object a line. It asks for work with `worker.take`: `flow.describe`, to say which roles and params an entry takes, and `flow.run`, to run it. While it runs, it opens sessions, runs agents and works in environments with calls such as `session.open`, `agent.run` and `env.exec`, and answers each piece of work with `worker.done`. Every call is in [`protocol/flow/openrpc.json`](https://github.com/humanfia/humanize/blob/main/protocol/flow/openrpc.json).

Everything a flow gets from Humanize -- budgets, agents, environments, the record of the run -- is the same whichever way it is written.

## Validation rules

Humanize validates a Python flow's definition before starting a run and raises `FlowDefinitionError` if any rule is broken.

![hmz run refuses @local/tidy:main because the function cannot take a positional task](/shots/builder-flow-wrong.svg)

A valid flow meets these requirements:

1. The function is defined with `async def`.
2. The function accepts the task as its first positional argument.
3. Humanize passes roles, collections, the params model and the optional context by keyword. Any other parameter after the task needs a default.
4. If you declare collections or a params model, use the corresponding types in [Declare what the flow takes](#declare-what-the-flow-takes).
5. No param of the flow is named `budget`, which is reserved for `-p budget.<limit>=`.
6. The flow's directory holds an `hmz.toml` whose every entry point names a function decorated with `@flow`.

## Good to know

- Humanize ships with no built-in flows; every flow is either written by you or installed from a flowverse.
- To customize an installed flow, copy it into your project and edit the copy (see [Publish and version a flow](publishing.md)).
- Importing `hmz.flows` is cheap: it loads pydantic and none of Humanize's runtime, which is imported when `@flow` first decorates a function.
- A flow and its role classes can be declared inside a function: the role annotations are resolved when the flow is first used.
- Listing flows reads only their `hmz.toml` files. Showing, checking, setting up or running a flow imports it, in its worker. The terminal also loads flows to read saved setups.
- Humanize puts the flow directory on `sys.path` only during package import. Afterwards, plain names work for sibling `.py` files and packages with `__init__.py` that were present at load time and have Python identifier names. For other siblings, use relative imports. Loading two flows with the same id, or the same top-level module name (two flows that each keep a `prompts.py`), in a single run raises `FlowLoadConflict`.
- Legacy name formats like `local/tidy` or paths missing a leading `./` are rejected with a message showing the updated syntax. A flow without an `hmz.toml` is not found.
