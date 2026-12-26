---
title: Build an actor–reviewer loop under test
description: Write a flow in which one agent works on a goal until a second agent approves it, test the loop with no agent, then run it on real ones.
---

# Build an actor–reviewer loop under test

Write a flow with two roles: an actor that works on a goal, and a reviewer that answers with a typed verdict. The flow loops until the reviewer approves. You write the test first, with stand-ins for both agents, then run the flow on real ones.

![The loop: the actor works on the goal, a fresh reviewer returns a verdict, notes go back to the actor until the verdict is approved or the rounds run out](/diagrams/tutorials-review-loop-1.svg)

## What you need

- `hmz` installed, and one coding agent signed in. This page uses Claude Code. See [Coding agents](../user/agents.md).
- [uv](https://github.com/astral-sh/uv), to run the tests.
- A project in git. This page uses `~/shop`.

## 1. Make a place for the flow

Create a directory for the flow under `.hmz/flows/` and one for its tests:

```sh
cd ~/shop
mkdir -p .hmz/flows/review_loop .hmz/tests
```

The `id` in the flow's `hmz.toml`, which you write in the next step, sets its name. You run it as `@local/review_loop`.

## 2. Declare the roles and the verdict

Save this stub flow as `.hmz/flows/review_loop/__init__.py`. It declares the loop's types, and `reviewed`, the function the loop goes in, which takes a single turn for now.

::: code-group

```python [.hmz/flows/review_loop/__init__.py]
import pydantic

from hmz.flows import (
    Agent,
    AgentCollection,
    EnvCollection,
    FlowContext,
    FlowParams,
    GoalCommandAgentMixin,
    LocalEnv,
    Permission,
    flow,
)


class Verdict(pydantic.BaseModel):
    """What the reviewer decides."""

    approved: bool = pydantic.Field(description="True only if the goal is met.")
    notes: str = pydantic.Field(description="What to fix, said to the actor as it is.")


class Actor(Agent, GoalCommandAgentMixin):
    """Does the work."""


class Reviewer(Agent):
    """Reads the work and changes nothing."""

    permission = Permission("read-only")


class Agents(AgentCollection):
    actor: Actor
    reviewer: Reviewer


class Envs(EnvCollection):
    workspace: LocalEnv


class Params(FlowParams):
    rounds: int = 3


async def reviewed(task: str, actor: Actor, reviewer: Reviewer, rounds: int) -> bool:
    """Has the actor work until the reviewer approves, and says whether it did."""
    await actor.run(f"/goal {task}", session=await actor.spawn())
    return False


@flow(agents=Agents, envs=Envs, params=Params)
async def review_loop(
    task: str, *, agents: Agents, envs: Envs, params: Params, ctx: FlowContext
) -> bool:
    """An actor works on a goal until a reviewer approves it."""
    return await reviewed(task, agents["actor"], agents["reviewer"], params.rounds)
```

```toml [.hmz/flows/review_loop/hmz.toml]
format = "0"
type = "flow"
id = "review_loop"
name = "Review loop"

[entries.review_loop]
function = "__init__:review_loop"
```

:::

| Class | Role in the flow |
| --- | --- |
| `Verdict` | Defines the reviewer's response. Each field's `description` goes to the agent with the schema, as the instruction for that field. |
| `Actor` | Includes `GoalCommandAgentMixin` so the flow can send `/goal`. The agent works until it judges the goal met. |
| `Reviewer` | Uses the `read-only` permission to read the project without changing it. |
| `Params` | Defines the `rounds` setting with a default of 3. |

## 3. Write the test first

Save this test file as `.hmz/tests/test_review_loop.py`:

```python
# .hmz/tests/test_review_loop.py
import asyncio

from review_loop import Verdict, reviewed


class Scripted:
    """Stands in for an agent: gives its answers in turn, the last one again and again."""

    def __init__(self, *answers: object) -> None:
        self.answers = list(answers)
        self.prompts: list[str] = []
        self.sessions = 0

    async def spawn(self) -> object:
        self.sessions += 1
        return object()

    async def run(
        self, prompt: str, *, session: object, output_schema: type | None = None
    ) -> object:
        self.prompts.append(prompt)
        return self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]


def test_notes_go_back_until_approved() -> None:
    actor = Scripted("done")
    reviewer = Scripted(
        Verdict(approved=False, notes="cover the empty cart"),
        Verdict(approved=True, notes=""),
    )

    approved = asyncio.run(reviewed("add a coupon", actor, reviewer, 3))

    assert approved is True
    assert actor.prompts == ["/goal add a coupon", "cover the empty cart"]
    assert reviewer.sessions == 2


def test_it_gives_up_after_its_rounds() -> None:
    reviewer = Scripted(Verdict(approved=False, notes="not yet"))

    approved = asyncio.run(reviewed("add a coupon", Scripted("done"), reviewer, 2))

    assert approved is False
    assert len(reviewer.prompts) == 2
```

`reviewed` calls `spawn` and `run` on its agents and nothing else, so any object with those two methods can take an agent's place. `Scripted` answers from a list, and keeps what it was told. No agent starts and no token is spent.

The first test checks that reviewer notes become the actor's next prompt and that each review opens a new session. The second test checks that the flow stops after `rounds` rounds.

## 4. Watch the test fail

Run the tests from the project root:

```sh
uvx --with hmz pytest -q -o pythonpath=.hmz/flows .hmz/tests
```

`uvx` runs pytest with `hmz` without installing them in your project, and `pythonpath` lets the test import the flow by its directory's name. Both tests fail because the stub never calls the reviewer. The run ends with:

```text
===================================== short test summary info ======================================
FAILED .hmz/tests/test_review_loop.py::test_notes_go_back_until_approved - assert False is True
FAILED .hmz/tests/test_review_loop.py::test_it_gives_up_after_its_rounds - assert 0 == 2
2 failed in 0.98s
```

## 5. Write the loop

Replace `reviewed` in `.hmz/flows/review_loop/__init__.py` with the full loop:

```python
async def reviewed(task: str, actor: Actor, reviewer: Reviewer, rounds: int) -> bool:
    """Has the actor work until the reviewer approves, and says whether it did."""
    work = await actor.spawn()
    prompt = f"/goal {task}"
    for _ in range(rounds):
        await actor.run(prompt, session=work)
        verdict = await reviewer.run(
            f"Review the change in this repository. The goal: {task}",
            session=await reviewer.spawn(),
            output_schema=Verdict,
        )
        if verdict.approved:
            return True
        prompt = verdict.notes
    return False
```

The actor's `spawn` stays outside the loop so it keeps one session and remembers every round. The reviewer's `spawn` sits inside the loop so each review starts fresh. Passing `output_schema=Verdict` makes `run` return a `Verdict` instance. If `verdict.approved` is false, `verdict.notes` becomes the actor's next prompt. If the loop finishes `rounds` rounds without approval, it returns `False`.

## 6. Run the tests again

Run the pytest command again. Both tests pass, without starting an agent:

```text
..                                                                                           [100%]
2 passed in 0.83s
```

## 7. Run it on real agents

Run the flow with `-a` to assign each role an agent and `-p` to set the required budget:

```sh
hmz run -f @local/review_loop \
    -a actor=claude/claude-haiku-4-5 -a reviewer=claude/claude-haiku-4-5 \
    -p budget.output_tokens=20000 "Add a coupon code to checkout"
```

The actor edits the project, and the reviewer responds with JSON that `run` parses as a `Verdict`. When a verdict is not approved, the actor receives the notes and tries again.

![The command's output: the actor edits and tests, the reviewer answers approved false with notes, the actor adds a test, and a second reviewer answers approved true](/shots/tutorials-review-loop-exec.svg)

*Two rounds: the first verdict sends notes back, the second approves.*

Your output will vary and may take one to three rounds. Pass `-p rounds=5` to allow more rounds.

## 8. Read the run in the app

Open Humanize Desktop or run `hmz web`, then select the recorded epic under your project in the sidebar. The graph shows both roles and the handovers between them.

![Humanize Desktop on the finished epic: the actor with one session of two turns, the reviewer with two sessions, and arrows counting the handovers between them](/shots/tutorials-review-loop-epic.svg)

*One session for the actor, a new one for each review.*

Click the **Exomyth** icon (the chart) at the top right of the epic to inspect every turn and tool call on a timeline.

![The epic's trace in Humanize Desktop: the actor's two turns with their tool calls on one row, and each review on a row of its own](/shots/tutorials-review-loop-trace.svg)

## What you did

- Declared an actor, a read-only reviewer, and a typed verdict.
- Tested the loop with stand-ins for both agents.
- Wrote a loop that stops on approval or after `rounds` rounds.
- Ran the flow on real agents under a budget and inspected the epic.

## Next

- [Test a flow](../builder/testing.md): stand-ins for environments, and running the whole flow in a test.
- [Typed answers](../builder/shapes.md): what happens when an answer does not fit the model.
- [Goals](../builder/goals.md): what `/goal` does, and which coding agents serve it.
- [Loops](../builder/loops.md): what a session remembers, and what ends a loop.
