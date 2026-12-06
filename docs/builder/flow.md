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

## Declare what the flow takes

Every parameter after the task declares one thing, by its annotation:

| Annotation | Declares | Passed as |
| --- | --- | --- |
| An `Agent` type, such as `Agent` or a role type of yours | An agent role named as the parameter | The agent |
| An `Env` type, such as `LocalEnv` or a role type of yours | An environment role named as the parameter | The environment |
| An `EnvPool[E]` type | A pool role named as the parameter. See [Pools](/builder/pools) | The pool |
| Any of the three, `\| None`, with the default `None` | A role that may be left out | The role, or `None` |
| An `AgentCollection`, `EnvCollection` or `EnvPoolCollection` subclass | Every role of that kind at once | An instance of the collection |
| A `FlowParams` subclass | The settings. See [Params](/builder/params) | The validated params |
| `FlowContext` | Nothing: the call's context | `ctx`. See [Context, errors and cleanup](/builder/context) |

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
| `name` | The flow name inside its module. Defaults to the function name. Allows letters, digits, `_`, `.`, and `-`, and cannot start with `.` or `-`. |
| `description` | The summary shown in flow pickers. Defaults to the first line of the function docstring. If the flow named after its module has neither, pickers show the first line of the module docstring. |
| `hidden` | `True` hides the flow from pickers while keeping it runnable by name. Defaults to `False`. |
| `resumable` | `True` allows resuming a stopped run and gives the flow persistent state. Defaults to `False`. See [Resumable flows](/builder/resumable). |

The decorator returns a `Flow` object exposing `description`, `expected_agents`, `expected_envs`, `expected_params`, `expected_pools`, and `resumable`. Other flows can call this object directly; see [Call another flow](/builder/calling-flows).

## Put the flow where Humanize finds it

Place your flows in one of two folders. Humanize reads them directly without an installation step and reloads them automatically when you edit the files.

| Folder | Flowverse | Scope |
| --- | --- | --- |
| `.hmz/flows/` in the project | `local` | Runs started in this project. |
| `~/.local/share/hmz/flows/` | `user` | All your projects on this machine. |

A flow module can be a directory or a single file:

```text
.hmz/flows/
├── tidy/              a directory: @local/tidy
│   ├── __init__.py    the flows
│   ├── prompts.py     imported by the flow as `prompts`
│   └── skills/        skills the flow brings
├── quick.py           a single file: @local/quick
└── _notes.py          not a flow: its name starts with `_`
```

Use a directory when the flow imports sibling files or includes a `skills/` folder (see [Skills and permissions](/builder/skills)). Use a single `.py` file for self-contained flows without skills. If both `tidy/` and `tidy.py` exist, Humanize uses the directory. Names starting with `_` or `.`, and directories without `__init__.py`, are ignored.

## Put multiple flows in one module

A single module can define multiple flows. The bare module name (`tidy`) resolves to the flow whose name matches the directory or file. Address any other flow in the module as `<module>:<name>`, such as `tidy:once`. If no flow matches the module name and only one flow is not hidden, the bare name resolves to that flow.

## Reference a flow by name

Run flows by name rather than by file path. Humanize resolves bare names from nearest to farthest, so a project flow overrides an official flow of the same name.

![A bare flow name is looked up nearest first: the project's flows, then yours, then official, then the other flowverses](/diagrams/builder-flow-2.svg)

Qualify the name to target a specific source:

| Syntax | Target |
| --- | --- |
| `tidy` | The nearest matching flow: project, user, official, then other flowverses alphabetically. |
| `tidy:once` | The `once` flow inside the `tidy` module. |
| `@local/tidy` | The project flow in `.hmz/flows/`. |
| `@user/tidy` | Your user flow in `~/.local/share/hmz/flows/`. |
| `@theirs/review` | A flow installed from the `theirs` flowverse. One that flowverse lists under a user is `@theirs/alice/kernel`. |
| `alice/kernel` | A flow under user `alice` in the official flowverse. |
| `./drafts/tidy` | A file path starting with `.`, `/`, or `~` pointing to a flow directory or `.py` file (with or without the extension). |
| `git+https://github.com/humanfia/flows@humanize1-v0.1.0#humanize1:rlcr` | A flow in a git repository, run directly without installing. |

Pickers list flows in a different order: official, other flowverses alphabetically, project, then user. A name finds only your own flows and installed flows. If you name an uninstalled flow from a known flowverse, the run is refused with a message that says where to install it. See [Find and install flows](/user/flows) and the [catalogue of official flows](https://humanfia.ai/flows/).

## Run the flow

### In the app

1. Click **New epic**.
2. Click **Flow** under the message box and select `@local/tidy`.
3. Assign an agent to `coder` under **Agents**, set `rounds` under **Parameters**, set a budget, enter your task, and press <kbd>enter</kbd>.

![Humanize Desktop's New epic page: the Flow menu lists @local/tidy and @local/tidy:once with their descriptions, and picking @local/tidy shows the coder role and the rounds parameter](/shots/builder-flow-app.svg)

*The description under each flow name is the first line of the function's docstring.*

### In the terminal

1. Type `/flow tidy` in `hmz`.
2. Assign an agent to `coder`, set the parameters and budget, and select **Save**.
3. Type `/flow tidy <task>` to start the run.

![The terminal interface after /flow tidy: a row for the coder role, then params, budget, profiling and backup, and a Save button](/shots/builder-flow-tui.svg)

### From the command line

```sh
hmz exec -f tidy -a coder=claude/claude-haiku-4-5 -p budget.duration=10m "Add a discount code to checkout"
```

Pass `-a` for each agent role, `-e` for each environment role, and `-p` for parameters and budget limits. Every run requires a budget. You can omit `-e` for `workspace` because `LocalEnv` defaults to the current directory. See [Start an epic](/user/epics) for all CLI flags.

![hmz exec -f tidy in a terminal: the agent edits a file and answers, then is told to read it again, runs the tests and answers again](/shots/builder-flow-exec.svg)

### From Python

Test your flow against scripted responses without running a real agent or spending tokens. Run the test from the project folder:

```python
from hmz.sdk import fakes


async def test_tidy_reads_it_over() -> None:
    coder = fakes.FakeAgentDriver(reply=["did it", "fixed one thing"])
    said = await fakes.run_fake(
        "./.hmz/flows/tidy", "add a coupon", agents={"coder": coder}
    )
    assert said == "fixed one thing"
    assert len(coder.prompts) == 2
```

See [Test a flow](/builder/testing) for testing details, or [The Python SDK](/builder/sdk) to start real runs from Python.

## Validation rules

Humanize validates the flow definition before starting a run and raises `FlowDefinitionError` if any rule is broken.

![hmz exec refuses a flow whose function does not take ctx: "tidy: a flow takes `ctx` as a keyword argument"](/shots/builder-flow-wrong.svg)

A valid flow meets these requirements:

1. The function is defined with `async def`.
2. The first parameter is the task, followed by keyword arguments `agents`, `envs`, `params`, and `ctx`.
3. Any additional parameters have default values.
4. `agents` subclasses `AgentCollection`, `envs` subclasses `EnvCollection`, and `params` subclasses `FlowParams`.
5. No param of the flow is named `budget`, which is reserved for `-p budget.<limit>=`.
6. Every flow in a module has a unique name.

## Good to know

- Humanize ships with no built-in flows; every flow is either written by you or installed from a flowverse.
- To customize an installed flow, copy it into your project and edit the copy (see [Publish and version a flow](/builder/publishing)).
- Importing `hmz.flows` is cheap: it loads pydantic and none of Humanize's runtime, which is imported when `@flow` first decorates a function.
- A flow and its role classes can be declared inside a function: the role annotations are resolved when the flow is first used.
- Keep top-level module code fast because listing flows imports every flow entry point in your flow folders.
- If a module fails to import, it still appears in flow lists by name without a description.
- Files beside `__init__.py` are imported by their plain names, so those names are shared. Loading two flow directories with the same directory name, or the same sibling module name (two flows that each keep a `prompts.py`), in a single run raises `FlowLoadConflict`.
- Legacy name formats like `local/tidy` or paths missing a leading `./` are rejected with a message showing the updated syntax.
