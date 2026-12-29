---
title: Budgets in a flow
description: Read the epic's budget from a flow, give one turn or one called flow a tighter budget, and end cleanly when a budget is spent.
---

# Budgets in a flow

Every epic runs under a budget set by the person who starts it. A flow can read that budget, read what has been spent, and put a tighter budget around one turn or one called flow. A flow can never raise a limit.

![Three budgets, one inside the other: the epic's, a called flow's and one turn's. A turn is held to the tightest limit of the three, and what it spends counts against all of them](/diagrams/builder-budgets-1.svg)

## Read the budget and the spending

Read `ctx` at any time to see the current budget and spending.

| Name | What it is |
| --- | --- |
| `ctx.budget` | A `Budget`: the most this flow call may spend in all, the tightest of every budget around it. |
| `ctx.usage` | A `Usage`: what this flow call and every flow it called have spent so far. |
| `session.usage` | A `Usage`: what the turns of one session have spent so far. |

`Budget` and `Usage` share three fields, and `Usage` has one more.

| Field | In a `Budget` | In a `Usage` |
| --- | --- | --- |
| `duration` | A `datetime.timedelta`: time on the clock from the start of the call to its deadline. | The time agents spent in turns, added up. Two turns at once count twice. |
| `cost` | US dollars. | US dollars spent, priced at the price list the epic read when it started. |
| `output_tokens` | Tokens the agents may write. | Tokens the agents wrote. |
| `cost_complete` | | Whether `cost` is everything spent. |

An unset limit is `None`. An unlimited budget has a `cost` of `math.inf`.

`cost_complete` turns `False`, and stays `False`, once something was spent that the price list cannot price (a model with no listed price, or none named, a kind of token the list has no price of its own for, tokens whose long-context tier the harness leaves unknown, tokens served at a service tier Humanize has no price for at that model, a web search), by a harness that does not report every token at the model that served it, in a turn whose harness cannot say exactly what it spent (such as a try left, gone or cut off, with some of what it reported settled by no answer or totals), or in a turn given up on while its harness could still be spending. A try that failed having said its totals spent what they say. `cost` then counts only what could be counted, and what was spent is not known. A cost limit cannot stop what it cannot count.

`ctx.budget` is the total allowance, not what remains. Subtract `ctx.usage` to find the remaining cost or tokens. Track elapsed wall time yourself, because `Usage.duration` only sums agent turn time.

In an epic that [resumes another](resumable.md), a finite `cost` is the one the epic was given less what the epics it goes on from spent: a line of epics is held to its cost as one run. `ctx.usage` counts this epic alone.

## Limit one turn

Pass a `Budget` to `run` to cap that turn alone on top of any outer budgets. The next turn starts fresh. Set at least one of `duration`, `cost`, or `output_tokens`.

Set `graceful=False` on a turn's budget. A graceful limit lets the current turn finish, which does nothing on a single turn.

This flow sets a time limit on each turn and stops early when few tokens remain:

::: code-group

```python [.hmz/flows/capped/__init__.py]
import datetime

from hmz.flows import (
    Agent,
    AgentCollection,
    Budget,
    BudgetExceeded,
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
    seconds: float = 600
    """The most one turn may take."""


@flow(agents=Agents, envs=Envs, params=Params)
async def capped(
    task: str, *, agents: Agents, envs: Envs, params: Params, ctx: FlowContext
) -> str:
    """Up to four rounds on a task, each turn held to a time limit of its own."""
    coder = agents["coder"]
    session = await coder.spawn()
    turn = Budget(duration=datetime.timedelta(seconds=params.seconds), graceful=False)
    cut = 0
    for round in range(4):
        allowed = ctx.budget.output_tokens  # None when no token limit is set
        if allowed is not None and allowed - ctx.usage.output_tokens < 500:
            break  # too little left for a useful round: end normally
        try:
            await coder.run(
                task if round == 0 else "Carry on.",
                session=session,
                budget=turn,
            )
        except BudgetExceeded as spent:
            if not spent.own:
                raise  # the epic's budget is spent: let it end the epic
            cut += 1  # only this turn's limit: the flow goes on
    return f"{cut} turns cut off, {ctx.usage.output_tokens} output tokens written"
```

```toml [.hmz/flows/capped/hmz.toml]
format = "0"
type = "flow"
id = "capped"
name = "Capped"

[entries.capped]
function = "__init__:capped"
```

:::

When a turn passes its own limit, it stops at once and `run` raises `BudgetExceeded` with `own` set to `True`. File changes remain in place, and the session can take another turn. When `own` is `False`, an outer flow or epic budget is spent, and any later turn will raise too.

Run the flow with a two-second turn limit to see a turn cut off:

```sh
hmz run -f @local/capped -a coder=claude/claude-haiku-4-5 \
    -p budget.output_tokens=20000 -p seconds=2 "Add a discount code to checkout"
```

![The command's output: the first turn is cut off after two seconds because its budget is spent, then the same agent takes three more turns](/shots/builder-budgets-exec.svg)

*The first turn is cut off. The flow goes on in the same session.*

## Limit a called flow

Pass `budget=` when you call a flow. The called flow runs under the tighter of that budget and your remaining budget. Its `duration` is a deadline counted from the start of the call. Its cost and token spending also count against your flow and the epic.

::: code-group

```python [.hmz/flows/drafted/__init__.py]
@flow(agents=Agents, envs=Envs, params=FlowParams)
async def polish(
    task: str, *, agents: Agents, envs: Envs, params: FlowParams, ctx: FlowContext
) -> None:
    """Round after round on one task, until its budget ends it."""
    coder = agents["coder"]
    session = await coder.spawn()
    while True:
        await coder.run(f"Polish: {task}", session=session)


@flow(agents=Agents, envs=Envs, params=FlowParams)
async def drafted(
    task: str, *, agents: Agents, envs: Envs, params: FlowParams, ctx: FlowContext
) -> str:
    """A draft, some polish under a budget of its own, then a summary."""
    coder = agents["coder"]
    session = await coder.spawn()
    await coder.run(task, session=session)
    try:
        await polish(
            task,
            agents=agents,
            envs=envs,
            params=params,
            budget=Budget(output_tokens=300),
        )
    except BudgetExceeded:
        pass  # the polish spent its share; the next turn raises if the epic's is spent too
    return await coder.run("Summarise the change.", session=session)
```

```toml [.hmz/flows/drafted/hmz.toml]
format = "0"
type = "flow"
id = "drafted"
name = "Drafted"

[entries.drafted]
function = "__init__:drafted"
```

:::

`drafted` uses the same imports, `Agents`, and `Envs` as `capped`. `polish` loops until it spends its 300 tokens. Its next turn raises `OutputTokensExceeded`, which exits `polish` and reaches `drafted` at the `await`. `drafted` catches it and continues. An exception raised for a called flow's budget always has `own` set to `False`.

In the app, the epic's **Details** pane lists the call under **Called flows** as `stopped`, while the epic itself finishes as done.

![Humanize Desktop with the finished epic: the Epic tab lists the called flow drafted:polish as stopped, and the epic is done](/shots/builder-budgets-called.svg)

*The call was ended by its own budget. The epic went on and finished.*

See [Call another flow](calling-flows.md) for more on calling flows.

## Choose what happens at a limit

Set `graceful` to control what happens to a running turn when it hits a limit.

| `graceful` | At the limit |
| --- | --- |
| `True` (the default) | The turn under way finishes and returns. The next turn raises. |
| `False` | The turn under way is stopped at once and `run` raises. |
| `Graceful(duration=False)` | One answer for each limit. A field you leave out is `True`. |

```python
import datetime

from hmz.flows import Budget, Graceful

budget = Budget(
    duration=datetime.timedelta(minutes=30),
    cost=2,
    graceful=Graceful(duration=False),  # time cuts the turn off; cost lets it finish
)
```

When budgets around a turn disagree, each limit follows the budget with the least remaining allowance. On a tie, the budget that is not graceful wins. `ctx.budget.graceful` reports a limit as not graceful when any budget around the call sets it that way. `budget.graces` is always a `Graceful` instance, regardless of how you pass `graceful`.

## End when a budget is spent

A spent budget raises one of three `BudgetExceeded` subclasses.

| Exception | The spent limit |
| --- | --- |
| `DurationExceeded` | `duration`. It is also a `TimeoutError`. |
| `CostExceeded` | `cost` |
| `OutputTokensExceeded` | `output_tokens` |

A spent budget stays spent. Every later turn under it raises immediately before contacting the agent. This holds even when the agent's CLI later says some of what it spent was a cheaper model's: `ctx.usage` then shows the lower cost, and `ctx.budget` a cost limit lower by as much, so what remains between them does not grow.

Let the exception leave your flow to end the epic. Humanize records the epic as stopped rather than failed, and `hmz run` prints a line starting with `hmz run: stopped --` and exits with status `0`. To finish as done instead, check `ctx.budget` and `ctx.usage` before a turn and return early, as `capped` does.

Deadlines behave differently inside the timed flow. When a flow call's `duration` expires, Humanize cancels the call (after any running turns finish, if graceful). Inside that flow, you receive `asyncio.CancelledError`; its caller receives `DurationExceeded`. Put cleanup in `finally`, not only in `except BudgetExceeded`. See [Context, errors and cleanup](context.md).

## When spending cannot be counted

On a machine with [strict cost caps](../user/budgets.md#strict), a finite `cost` limit also has to be able to count what is spent against it. A turn under one that spends what cannot be counted, such as tokens of a kind the price list gives that model no price for, is stopped at once, whatever the limit's grace, and raises `CostUnknown`. So is one that spends what is accounted rather than exact (`Usage.cost_accounted`), unless the machine's `strict_cost_caps` is `"accounted"`. Every later turn under the same limit raises `CostUnknown` before contacting the agent, because the limit can no longer hold anything.

`CostUnknown` is a `FlowRuntimeError`, not a `BudgetExceeded`. When the epic's own budget has a finite `cost`, the epic ends refused once `CostUnknown` is raised in it, even if your flow catches it. When only a tighter limit was involved, such as the `budget=` of one turn or of a called flow, your flow may catch it and go on with work that no finite cost limit covers.

## Test budgets

Run the flow under a budget it is sure to spend. `run.run()` raises the exception of the limit that ended the epic.

```python
# .hmz/tests/test_capped.py
import pytest

from hmz.flows import DurationExceeded
from hmz.sdk import Hmz

CODER = {"coder": "claude/claude-haiku-4-5"}


def test_it_stops_before_the_tokens_run_out() -> None:
    run = Hmz().run("@local/capped", "add a coupon", agents=CODER, budget={"output_tokens": 400})

    # Under 500 tokens are left from the start, so no turn is taken.
    assert run.run() == "0 turns cut off, 0 output tokens written"


def test_a_spent_epic_budget_ends_the_flow() -> None:
    run = Hmz().run(
        "@local/capped",
        "add a coupon",
        agents=CODER,
        budget={"duration": 1, "graceful": False},
    )

    with pytest.raises(DurationExceeded):
        run.run()
```

The first test takes no turn. The second starts a real agent, and cuts it off after a second. Keep them under `.hmz/tests/` and run them by their path, so that an agent running the project's tests does not start the flow again. See [Test a flow](testing.md#run-the-flow).

## Good to know

- The person starting the epic sets its budget, not the flow. See [Budgets](../user/budgets.md). A flow cannot declare a param named `budget`.
- A `Budget` with no limits or with a negative limit raises `pydantic.ValidationError`. `Budget(cost=math.inf)` creates an unlimited budget.
- `budget=` on a flow call must be a `Budget` or `None`. Any other type raises `TypeError`.
- A model with no listed price is never counted as $0: its cost is not known, and a cost limit cannot stop it. Pair cost with time or tokens.
- The final turn under a graceful limit can spend past the limit before finishing.
- Concurrent turns spend from the same budgets. See [Concurrent turns](async.md).
- `except Exception` around a turn catches spent budgets too. Catch `HarnessError` for failed turns, and let `BudgetExceeded` pass through.
- A resumed epic counts its duration and output tokens from zero; a finite cost limit is less what the earlier epics of its line spent. See [Resumable flows](resumable.md).
