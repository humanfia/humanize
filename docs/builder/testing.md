---
title: Test a flow
description: Test what a flow decides in pytest without an agent, then run the whole flow through the SDK under a tight budget and assert on what it did.
---

# Test a flow

A flow runs in the daemon, with real agents on a real machine. Humanize ships no scripted agents, environments or people to put in their place: `hmz.sdk` has no `fakes`. Test a flow in two steps:

1. Keep what the flow decides in functions of your own, and call them from pytest with small stand-ins you write. Nothing starts and no token is spent.
2. Run the whole flow with `hmz.sdk`, on a cheap model or a [stand-in agent CLI](#run-it-without-spending-tokens), under a tight budget, and assert on what it returned.

## Keep the decisions in a function

Here is a flow where a coder works until the tests pass (at most `rounds` times), then asks a person whether to ship. The rounds are in a function, `passes`, which takes the agent and the environment it works with.

::: code-group

```python [.hmz/flows/fix/__init__.py]
from pydantic import BaseModel

from hmz.flows import (
    Agent,
    AgentCollection,
    EnvCollection,
    FilesEnvMixin,
    FlowContext,
    FlowParams,
    LocalEnv,
    Outworlder,
    ShellEnvMixin,
    flow,
)


class Verdict(BaseModel):
    ship: bool = False


class Agents(AgentCollection):
    coder: Agent
    human: Outworlder


class Workspace(LocalEnv, ShellEnvMixin, FilesEnvMixin): ...


class Envs(EnvCollection):
    workspace: Workspace


class Params(FlowParams):
    rounds: int = 3


async def passes(task: str, coder: Agent, workspace: Workspace, rounds: int) -> bool:
    """Has the coder work until the tests pass, and says whether they do."""
    session = await coder.spawn()
    prompt = task
    for _ in range(rounds):
        await coder.run(prompt, session=session)
        status, out, _ = await workspace.exec(["pytest", "-q"])
        if status == 0:
            return True
        prompt = f"The tests fail: {out}"
    return False


@flow(agents=Agents, envs=Envs, params=Params)
async def fix(
    task: str, *, agents: Agents, envs: Envs, params: Params, ctx: FlowContext
) -> str:
    """A coder works until the tests pass, then a person decides whether to ship."""
    coder, human, workspace = agents["coder"], agents["human"], envs["workspace"]
    if not await passes(task, coder, workspace, params.rounds):
        return "gave up"
    await workspace.write("NOTES.md", f"{task}: tests pass\n".encode())
    verdict = await human.run(
        "Ship it?", session=await human.spawn(), output_schema=Verdict
    )
    return "shipped" if verdict.ship else "held"
```

```toml [.hmz/flows/fix/hmz.toml]
format = "0"
type = "flow"
id = "fix"
name = "Fix"

[entries.fix]
function = "__init__:fix"
```

:::

## Test the function

A role of a flow is a protocol: any object with the methods your function calls can stand in for it. Write the ones the function needs, and keep what you want to assert on.

```python
# tests/test_fix.py
import asyncio

from fix import passes


class Coder:
    """Stands in for the agent, and keeps every prompt."""

    def __init__(self) -> None:
        self.prompts: list[str] = []

    async def spawn(self) -> object:
        return object()

    async def run(self, prompt: str, *, session: object) -> str:
        self.prompts.append(prompt)
        return "done"


class Workspace:
    """Stands in for the environment, and answers each command with the next result."""

    def __init__(self, *results: tuple[int, str, str]) -> None:
        self.results = list(results)

    async def exec(self, argv: list[str]) -> tuple[int, str, str]:
        return self.results.pop(0)


def test_the_coder_is_told_what_failed() -> None:
    coder, workspace = Coder(), Workspace((1, "1 failed", ""), (0, "5 passed", ""))

    assert asyncio.run(passes("add a discount code", coder, workspace, 3))
    assert coder.prompts == ["add a discount code", "The tests fail: 1 failed"]


def test_it_gives_up_after_its_rounds() -> None:
    coder, workspace = Coder(), Workspace(*[(1, "1 failed", "")] * 2)

    assert not asyncio.run(passes("add a discount code", coder, workspace, 2))
    assert len(coder.prompts) == 2
```

Have pytest find the project's flows by their directory's name:

```toml
# pyproject.toml
[tool.pytest.ini_options]
pythonpath = [".hmz/flows"]
```

```sh
pytest tests/test_fix.py
```

The Python that runs pytest needs `hmz.flows`, which comes with the `hmz` package.

Params and answer models are pydantic models, so test what they accept the same way: `Params(rounds="many")` raises `pydantic.ValidationError`.

A stand-in checks nothing that Humanize does: not the roles, permissions, hooks, budgets or errors of a real run. What calls the flow itself, another flow, or `current_env()` works only inside an epic, and raises `FlowRuntimeError` anywhere else. Run the flow to test those.

## Run the flow

`Hmz().run(...)` runs the flow as `hmz run` does: this machine's daemon holds the epic, with the agents, accounts and settings you have. Give it a cheap model and a tight budget, and pass an `outworlder` of your own to answer the person's questions.

```python
# .hmz/tests/test_fix_runs.py
import pytest

from hmz.sdk import Ask, Hmz, Refused

CODER = {"coder": "claude/claude-haiku-4-5"}
BUDGET = {"output_tokens": 20000, "duration": 600}


class Ships:
    """Answers the person's questions."""

    def away_for(self, role: str) -> bool:
        return False

    async def run(self, ask: Ask, role: str) -> dict[str, bool]:
        return {"ship": True}


def test_it_ships() -> None:
    run = Hmz().run(
        "@local/fix",
        "Add a discount code to checkout",
        agents=CODER,
        budget=BUDGET,
        outworlder=Ships(),
    )

    assert run.run() == "shipped"


def test_nobody_there_means_held() -> None:
    run = Hmz().run(
        "@local/fix", "Add a discount code to checkout", agents=CODER, budget=BUDGET
    )

    assert run.run() == "held"


def test_wrong_params_are_refused_before_anything_runs() -> None:
    with pytest.raises(Refused):
        Hmz().run("@local/fix", "x", agents=CODER, budget=BUDGET, params={"rounds": "many"})
```

```sh
pytest .hmz/tests/test_fix_runs.py
```

Keep them under `.hmz/tests/` and run them by their path. The flow runs `pytest -q` itself, which would find them in `tests/` and start the flow again inside its own epic. A bare `pytest` does not look in directories whose name starts with a dot.

Run them from the workspace root, in a copy of the project you can throw away: the agents edit files and run commands in it. Each run is an epic like any other, kept in [the history](../user/history.md).

When upgrading, change project flow names in tests to `@local/<id>` or a path. This also applies to tests under `.hmz/tests/`. A bare `fix` now searches user and installed flows, even when `.hmz/flows/fix/` exists.

`Hmz().run(...)` has the daemon check the flow, its roles, its params and the budget, and raises `Refused` without starting anything. `run.run()` returns what the flow returned, or raises what it ended with: see [how an epic ends](sdk.md#follow-and-control-a-run).

A model does not answer the same way twice. Assert on what the flow promises whatever the agent says, such as its return value and the files it leaves, not on the words of an answer.

### Assert on what happened

| Read | It holds |
| --- | --- |
| `run.usage` | What the epic spent |
| `run.raised` | What it ended with, or `None` |
| `run.watch(fn)`, called before the run starts | Every event of every session, as it happens |
| `Hmz().epics.transcripts(name)` | Everything each session of an epic said and did. `Hmz().epics.all()[-1]` names the newest epic here |

See [The Python SDK](sdk.md) for all of them.

### Run it without spending tokens

Give the role an agent CLI of your own that answers by a script. Humanize drives it through a [harness driver](harness-drivers.md), as it does every other CLI. The guide's [worked example](harness-drivers.md#try-a-driver) is one that answers a prompt with the prompt. Install it, and name it where a model would go:

```python
CODER = {"coder": "echo-cli/echo-small"}
```

Everything around the CLI is then real: the daemon, the roles, the environment, the hooks and the budget. The CLI writes no code, so a flow that waits for its tests to pass gives up unless they pass already or your CLI makes them.

A stand-in serves only the mixins its driver lists. A role that declares another is refused with it.

## Good to know

- Flow names resolve from the workspace, the current directory by default. Run pytest from the workspace root, or pass `Hmz("/path/to/project")`.
- Every epic needs a budget. Give a test a `duration` as well, so that one that hangs ends.
- A test that runs the flow needs the machine's daemon and starts it if none runs. Keep such tests apart from those of your functions, which need neither.
