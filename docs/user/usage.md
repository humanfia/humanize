---
title: Cost and usage
description: Read what a chat or an epic costs as it runs, and what your work spent by day and by flow.
---

# Cost and usage

Humanize counts the tokens every agent uses and prices them in US dollars. Watch these figures while a chat or an epic runs, or add them up afterward by day and by flow.

![In Humanize Desktop, the Usage ring under a chat's box is clicked, a popup shows what the chat and the folder spent, and Usage settings opens the folder's Usage page](/shots/user-usage-chip.svg)

## What is counted

Humanize reads spending from the coding agent's log during each turn and updates the figures at least every five seconds. For Codex, Humanize counts the responses its log records with their usage: each one a turn got back, a remote compaction the turn waited for and each Guardian review it asked for included. A review counts at the reviewer's own model, which the price list may not price.

| Figure | What it is |
| --- | --- |
| Tokens | Counted per kind: input, output, cache read, cache write and reasoning. |
| Cost | US dollars at list price, per model. See [Prices](#prices). |
| Rate | Output tokens per second, per model, over the last five minutes. |
| Time | How long agents worked. |

Minimum figures show `+` after them in the terminal and Usage popup, and `≥` before them in the app's **Spending** table. A token count is a minimum when a coding agent does not report that kind. A cost is a minimum when some models have a price and others have none.

## In the app

### Open the Usage ring

Click the ring at the end of the row under a chat's box. The popup shows:

- **This chat**: **Spent**, **Tokens**, **Time**, and each token kind with its share while the chat runs. Once the chat rests, it shows **Spent**, **Output tokens**, and **Time working**.
- The folder: what all chats and epics in it spent **Today (UTC)** and over the **Last 7 days**.
- **Usage settings**, which opens that folder's [Usage page](#view-the-usage-pages), in its Workspace settings.

![The Usage popup: what this chat spent, then what the folder shop spent today and over the last 7 days, and the Usage settings link](/shots/user-usage-popup.svg)

On the **New chat** page, the ring shows only the folder's figures. With no folder picked, and in a chat that has no folder, the folder part reads **Every folder** and **Usage settings** opens the daemon's Usage page.

### Watch a run

Open an epic and check its **Details** pane. **Figures** shows time, spent, tokens, and the budget. **Spending** lists one row per model with tokens of each kind, **Cost**, and **Out/s**, followed by an **All** row. Once the epic ends, **Figures** shows what it spent, its output tokens, and how long it took. In a chat, the **Details** pane shows the same under **Usage**. See [Budgets](budgets.md) for budget meters and [Watch a run](watch-a-run.md) for the rest of the panel.

![The Spending table of a running epic: Opus 4.1 has tokens and a rate but a dash for cost, Haiku 4.5 has a cost](/shots/user-usage-spending.svg)

*A model with no price shows a dash, not $0.*

### View the Usage pages

There are two **Usage** pages with the same layout.

| Page | What it counts | Opens from |
| --- | --- | --- |
| **Usage** in Settings, under **Daemon** | Every chat and epic the daemon shown ran, across all folders or none. | **Usage** in the daemon bar menu at the foot of the sidebar, or **Usage settings** in the Usage popup when no folder is selected. |
| **Usage** in a folder's [Workspace settings](settings.md#workspace-settings) | That one folder, named at the top of the dialog. | **Usage** in a folder's menu, **Workspace settings** in its **Group and sort** menu, or **Usage settings** in the Usage popup of a chat in a folder. |

![The Usage page in the Workspace settings of the folder shop in Humanize Desktop: the folder named at the top, the Range buttons, tiles for spent, output tokens, agent time and ended, and a bar chart of cost by day](/shots/user-usage-page.svg)

| Part | What it shows |
| --- | --- |
| **Range** | The lookback window: `7d`, `30d`, `90d` or `365d` (default 30 days). This is the only control on the page. |
| Tiles | **Spent** and epic count, **Output tokens**, **Agent time**, and **Ended** (runs grouped by outcome). |
| **Cost by day** | One bar per UTC day. Open **Table** below the chart to see epics, spend and output per day. |
| **By flow** | One row per flow, ordered by cost: epics, spend, share, output and time. Chats appear under the flow `chat`. Click a flow name to open Search on its epics, or click `chat` to open the **Chats** tab in Search. From the Workspace page, Search is filtered to that folder. |

![The By flow table: ralph_loop, rlar, chat and goal, each with epics, spent, a share bar, output and time](/shots/user-usage-by-flow.svg)

Both pages read chat and epic records directly from the daemon and refresh every 30 seconds. When a range has no runs, the page shows **Nothing ran in this range.** with a **New chat** button.

## In the terminal

### Watch a run

Once an agent spends tokens, two lines appear above the editor and under the agent lines: tokens by kind, then cost and rate.

![The terminal interface during an epic: above the editor, a line of tokens per kind and a line with the cost and the output rate](/shots/user-usage-readout.svg)

Press <kbd>left</kbd> to open the monitor. Under the graph, `Tokens` lists each model with its tokens, cost, and rate. `Kinds` lists the tokens of each kind for the whole epic.

![The monitor of a running epic: under the two agents, Tokens lists two models with tokens, dollars and out/s, and Kinds lists input, output, cache_read and cache_write](/shots/user-usage-monitor.svg)

### View the usage page

Type `/settings usage`.

![The terminal's usage page: Range and Folder rows, the total spent, one bar per day and one row per flow](/shots/user-usage-terminal-page.svg)

| Row | Choices |
| --- | --- |
| `Range` | `7d`, `30d`, `90d` or `365d`. Opens on `30d`. |
| `Folder` | `This folder` or `Every folder`. Opens on `This folder`. |

Below the options, you see the total (cost, epics, output tokens, time worked, and how they ended), each UTC day with an epic (newest first), and each flow with its share (costliest first). Chats count under the flow `chat`. The page has no save button because it stores no settings.

## From the command line

Run `hmz run` or `hmz chat` to see a summary line under each turn: tokens by kind, cost (when priced), model, and agent.

![hmz run running the rlar flow: under each turn a line reads input, output, a dollar cost, the model and the agent](/shots/user-usage-exec.svg)

Pass `--json` to `hmz run` to get token counts in the `result` event of each turn: `tokens` (by model) and `spent` (by kind), with no dollar figure. See [Events and records](../reference/events.md).

Run `hmz epic usage` to total what chats and epics spent: a table of flows (costliest first), a table of the days something ran, then the total. Each line has the number of epics, cost, output tokens and time working. Chats count under the flow `chat`.

```console
$ hmz epic usage --days 7 --workspace .
```

`--days N` sets how many days back to count (1 to 365, default 30), and `--workspace PATH` counts one folder only. Add `--json` for the figures as numbers. See [The hmz command](../reference/cli.md#hmz-epic).

## Prices {#prices}

Humanize calculates cost at list price from the OpenLLMPrices list (`openllmprices.com`). It fetches the price list in the background, caches it locally, and refreshes it after 24 hours.

The setting `prices` in [settings.toml](../reference/settings.md) chooses the source:

| `prices` | Effect |
| --- | --- |
| not set | Fetch the list from OpenLLMPrices. |
| a URL or a file path | Read that list instead. |
| `false` or `""` | Fetch nothing. |

An unpriced model shows tokens and no money, never `$0.00`. A cost limit cannot stop it; see [Budgets](budgets.md) for how Humanize reports this.

The list prices each model at its provider's standard service tier only. A request served at a faster tier costs more: Claude's fast mode costs twice each standard rate on Claude Opus 5.5, Fable 5.2, Mythos 5.2 and Opus 5, as Anthropic publishes. Humanize keeps those published multiples itself and prices a fast request at them. A request at a tier Humanize has no price for counts no money and leaves the cost not known.

Each epic is priced at the list as it stood when the epic started: a refresh of the list while the epic runs changes nothing in it.

### Costs that are not known {#unknown}

Each try of a turn counts at the model that served it: a try that failed, a retry, and a turn carried to a fallback are priced at their own models. Humanize records an epic's cost only when it can price everything the epic spent. It cannot when:

- a model has no listed price,
- the list has no price of its own for a kind of token the model spent, such as a cache read, or a write to a one-hour cache,
- the coding agent reports tokens it cannot tie to a request, on a model the list prices higher past a long-context line, so that the tier they are priced at cannot be told,
- a request was served at a service tier Humanize has no price for at that model, such as fast mode on a model with no published fast price, or fast mode past a long-context line,
- the coding agent searched the web, which the list does not price,
- the coding agent's spending is not reported model by model. Of the built-in coding agents, Humanize reads only Claude Code's that way: Codex runs agents of its own whose spending it does not report, and every other one is counted at the agent's own model,
- the coding agent's reports cannot say exactly what a turn spent, as where a try of it ended, failed or cut off, after the coding agent reported some of what it spent and before it said its totals (a try that failed having said them is counted as they say),
- a turn was stopped and its coding agent could still be spending when Humanize stopped waiting for it, or
- the epic was stopped while a turn was running.

The epic's cost is then not known, never $0: its row shows no money. A total over epics, such as a day's on the usage page or `hmz epic usage`, counts the epics whose cost is known and is marked as not exact, neither a minimum nor a maximum: `$1.25+`, or `$?` when nothing in it could be counted. Under `--json`, `cost_complete` is `false` for such a total.

A cost that is *accounted*, counted from the backend's own record of each response rather than from every token reported at the model that served it, is not exact either: a running epic shows it marked not exact, with `cost_accounted` true beside `cost_complete` false in `hmz epic status --json` and the SDK's `Run.usage`. The epic keeps it apart, as accounted, which [strict cost caps](budgets.md#strict) set to `"accounted"` count when the epic is resumed; its row in the epic list shows no money, as for a cost not known.

## Good to know

- Cost is a list-price estimate per token, even on subscription plans, not your provider's bill. Where Humanize confirms a session runs under a subscription sign-in, as for a ChatGPT sign-in under [accounted strict cost caps](budgets.md#accounted-codex), what it spends is shown as API-equivalent beside the cost, as in `$1.25 (API-equivalent $0.80)`.
- Reasoning tokens are priced as output. A cache write with no price of its own counts as input in what is shown, and leaves the cost not known.
- Cost follows the list's dearer rates where they apply. A write to a one-hour cache is priced at the list's one-hour price, and a request whose prompt (input, cached or not) is past a model's long-context line, such as more than 272k tokens, is priced at that tier's rates. A request served in fast mode is priced at the published multiple of every rate, its cache reads and writes included.
- Unpriced cache reads are excluded, and leave the cost not known.
- A model is matched to the price list by name, ignoring a release date, `-latest`, and a cloud prefix such as `bedrock-`.
- Money formats as `$0.0042` under a cent, `$1.56` from a cent, and `$1,234` from $100. Tokens format as `999`, `12.3k`, and `1.25M`. Durations format as `42s`, `3m07s`, and `2h05m`.
- Every day is a UTC day.
- An epic killed while a turn was running counts as one whose cost is not known.
