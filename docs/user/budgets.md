---
title: Budgets
description: Limit the time, cost and output tokens of an epic, read how much is left, and know what happens when a limit is reached.
---

# Budgets

A budget caps what one epic can spend in time, money, output tokens, or any mix of the three. Every epic requires at least one limit and stops at the first limit it reaches. A chat has no budget.

![The Budget tile of a running epic in Humanize Desktop, with a meter for cost, output tokens and time](/shots/user-budgets-meters.svg)

## Limits

| Limit | What it counts |
| --- | --- |
| Time | Wall-clock time since the epic started. This is a deadline, not the sum of agent working time. |
| Cost | US dollars for every turn of every agent in the epic, at list prices. A turn costs what each of its attempts spent, a failed try and a fallback's included, each model at its own price. |
| Output tokens | Tokens written by every agent in the epic. |

Each limit is graceful by default: the turn under way when it is reached finishes before the epic stops.

![Two timelines: with a graceful limit the turn under way finishes before the epic stops, with a limit that is not graceful the turn is cut off at once](/diagrams/user-budgets-1.svg)

An epic stopped by its budget is recorded as stopped, not failed. All work done so far stays in the folder.

## In the app

On the **New epic** page, fill in the **Budget** section. Enter **Cost, $** in dollars, **Time, min** in minutes, and **Output tokens** as a count. Leave a field empty for no limit of that kind. Untick **Cost graceful**, **Time graceful**, or **Tokens graceful** to cut a turn off at once when that limit is reached.

![The Budget section of the New epic page: Cost, Time and Output tokens fields, and a graceful checkbox for each](/shots/user-budgets-form.svg)

If you leave all three fields empty, the page displays `Set at least one limit of the budget.` and does not start the epic. The page remembers the last budget you gave the flow in this folder.

While the epic runs, open the **Details** pane beside it. Under **Figures**, the **Budget** tile shows a meter for each limit you set, reading what is spent out of what is allowed.

![The Figures tiles of a running epic: Time, Spent, Tokens, and Budget with three meters](/shots/user-budgets-meters-tiles.svg)

Under **Setup**, the **Budget** line states the limits and what happens at each: `letting the last turn finish` or `cut off at once`. When the budget ends an epic, the sidebar reads **Stopped**. The badge under the epic's title reads `budget` if you were watching, and `stopped` once you reopen the epic.

![An epic that its cost limit ended, in Humanize Desktop: Stopped in the sidebar, and the budget in words under Setup](/shots/user-budgets-spent.svg)

## In the terminal

1. Type `/flow` followed by the flow's name, and press <kbd>enter</kbd>.
2. Select the `Budget` row and press <kbd>enter</kbd>.
3. Fill in the rows, then choose **Set**.
4. Choose **Save**.

![The budget sheet in the terminal: a duration, a cost and output tokens are typed, then Set, and the Budget row reads what the epic stops at](/shots/user-budgets-sheet.svg)

| Row | Value |
| --- | --- |
| `duration` | `1h30m`, `90s`, `PT2H`; empty for no limit |
| `cost` | US dollars; `0` for no limit |
| `output_tokens` | a count; `0` for no limit |
| `graceful_duration`, `graceful_cost`, `graceful_output_tokens` | `On` lets the turn under way finish; `Off` cuts it off at once |

The `Budget` row then shows the stop conditions, such as `stops at 30m, 2.0k out, $20.00`. A flow with no budget reads `none set; an epic needs one`, and choosing **Save** fails with `This flow needs a budget; set the budget first.` Humanize remembers the budget for the flow in this folder.

While the epic runs, the first row of the monitor shows each limit as spent out of allowed. Press <kbd>enter</kbd> on that row to open the epic's page. The `Budget` section shows a meter for each limit, and `when spent` states whether the last turn finishes or is cut off. See [Watch a run](watch-a-run.md) for details on the monitor. When the budget ends the epic, the transcript reads `hmz: stopped --` and the limit name.

![The epic's page in the terminal: meters for cost, output and time, and "when spent: the last turn finishes"](/shots/user-budgets-epic-page.svg)

## From the command line

Pass a budget to `hmz run` with `-p`. The command refuses to start if you omit a budget, and exits with status `2`.

```sh
hmz run -f ralph_loop -a agent=claude/claude-haiku-4-5 \
  -p budget.duration=1h30m -p budget.cost=5 -p budget.output_tokens=200k \
  "Add a discount code to checkout"
```

| Param | Value |
| --- | --- |
| `budget.duration` | seconds (`90`), units `w` `d` `h` `m` `s` (`1h30m`), ISO 8601 (`PT2H`), or `HH:MM:SS` |
| `budget.cost` | US dollars, with or without a leading `$`; `inf` for no cost limit |
| `budget.output_tokens` | a whole number (`200000`, `200_000`), or with `k` or `m` (`200k`, `1.5m`) |
| `budget.graceful` | `true` or `false` for every limit; also `1`, `yes`, `on`, `0`, `no`, `off` |
| `budget.graceful.duration`, `budget.graceful.cost`, `budget.graceful.output_tokens` | the same, for one limit; it overrides `budget.graceful` |

When the budget ends the epic, `hmz run` writes a line starting with `hmz run: stopped --` and the limit name to standard error, then exits with status `0`.

![hmz run with an output-token limit: four rounds, then "stopped" naming the limit, and exit status 0](/shots/user-budgets-exec.svg)

## Models with no listed price

Add a time or output-token limit when running a model with no listed price. A cost limit only counts what the price list prices. A turn by an unpriced model is never counted as $0: its cost is not known, so a cost limit cannot stop it. Humanize warns you before the first turn and runs the epic anyway, and the epic's cost is recorded as not known. See [Costs that are not known](usage.md#unknown).

![hmz run warns that nobody lists a price for the model, so the cost limit cannot stop what it spends, then runs](/shots/user-budgets-unpriced.svg)

*This picture was taken with no price list on the machine, so even a known model has no price.*

When an epic has a cost limit and the price list is missing or out of date, Humanize fetches it before the first turn. See [Cost and usage](usage.md) for details on prices.

## Strict cost caps {#strict}

By default a cost limit Humanize cannot hold only earns a warning. Set `strict_cost_caps = true` in [settings.toml](../reference/settings.md) to have Humanize refuse such an epic instead. Strict cost caps apply to cost limits that are numbers.

`strict_cost_caps = "accounted"` is strict in the same way, and also holds spending that is *accounted* rather than exact: counted from the backend's own record of each response, under controls Humanize checks as each session opens, rather than from every token reported at the model that served it. An accounted cost is a count, not a bound: what the backend's records cannot see is a stated gap, never a margin. Any other value is held as `true`, with a warning that names it, so a misspelt setting never turns strict cost caps off. An epic with only time or output-token limits, or with `budget.cost=inf`, starts as before; a cost limit its flow sets on a subflow or a turn is still held strictly as it runs (see [Budgets in a flow](../builder/budgets.md)).

With strict cost caps on, an epic with a cost limit:

- Does not start when a turn of one of its agents could be taken where the price list has no input and output price, counting every fallback and every member of a [virtual nous](nous.md) it could move to, or by a harness that cannot say what each model it runs spends: exactly, or under `"accounted"`, exactly or as accounted. `hmz run` prints a line such as `hmz run: error: nobody lists a price for claude/claude-haiku-4-5 (via worker), so cost=5 cannot stop what it spends` and exits with status `2`. The app and the terminal show the same sentence and do not start the epic.
- Stops a turn at once, whatever the limit's grace, when it spends something that cannot be counted under a cost limit, such as tokens of a kind the price list gives that model no price for, a turn let go of while its harness may still be spending, or, unless the setting is `"accounted"`, spending that is accounted rather than exact, and stops every other turn running under the same limit. No turn under that limit starts again. When the limit is the epic's own, the epic ends refused, and `hmz run` exits with status `2`; under a tighter limit a flow sets, the flow may carry on with work no cost limit covers.

A check before the start, such as `hmz flow check` or the **New epic** page, reads the price list as it is kept and fetches nothing. When that list is missing or out of date, the check says `the price list needs refreshing before cost=5 can be checked` instead of answering of it, and the start fetches the list first and then decides. A harness that cannot say what each model it runs spends is refused all the same, whatever the list.

To learn whether strict cost caps are on for an epic before you start it, and whether they hold accounted spending, read `strict_cost_caps` (`on` and `accounted`) in the output of `hmz flow check --json`, or `Run.strict_cost_caps` in the [SDK](../reference/sdk.md). A run reads the setting once, as it is checked or starts, and keeps what it read until it ends.

## Limits set by a flow

A flow can add tighter limits of its own: a budget for a subflow it calls, or a time and output-token limit for a single turn. These limits are built into the flow. The tighter limit always wins, so a flow can never spend more than the epic's budget.

A turn cut off by its own limit keeps its changes and does not run again. The epic continues if the flow chooses to. Flow authors can see [Budgets in a flow](../builder/budgets.md).

A Claude turn whose response reaches the model's own output-token maximum ends the same way: it keeps its changes, answers with what the agent had said by then, and does not run again.

## Good to know

- Set at least one of time, cost, or output tokens; the graceful switches alone do not make a budget.
- On the command line, `0` is a limit of zero, not "no limit" as in the terminal sheet. To leave a limit off, omit its param.
- Once a limit is reached, no new turn starts, whether graceful or not.
- A graceful limit can be overshot by whatever the last turn spends.
- Resuming an epic counts what the earlier epics of its line spent against a finite cost limit; duration and output tokens start from zero. A line whose cost is not known cannot be resumed under a finite cost limit. See [Resume a run](resuming.md).
- To stop an epic before its budget runs out, see [Stop a run](stopping.md).
- On `agy`, `grok`, and `qwen`, tokens are reported only when a turn ends. A flow's per-turn output-token limit cannot cut that turn short, though a time limit can.
- A harness driven over ACP reports no tokens at all, so cost and output-token limits count nothing for it. Give its epics a time limit.
- Codex can run agents and models of its own beside a turn, and it reports what a turn spends as a running total rather than request by request at the model that served it, so what a Codex agent's turns cost is not known to be complete.
