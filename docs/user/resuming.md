---
title: Resume a run
description: Pick up an epic that stopped, from the app, the terminal or the command line, and know what carries over.
---

# Resume a run

When an epic stops before the work is done—because you stopped it, its budget ran out, or the machine went down—you can resume it. Resuming starts a new epic that continues from the saved state of the earlier one.

![Resuming copies the saved state of the earlier epic into a new epic](/diagrams/user-resuming-1.svg)

## Check if you can resume

You can resume an epic if it uses a resumable flow, saved state, is not currently running, and no epic resumed it yet. An epic is resumed once: the epics resumed one after another make a line, and you resume its newest. A resumable flow saves progress as it runs, so you can pick up even a killed run. In the public [catalogue](https://humanfia.ai/flows/), `github.com/humanfia/basic-flows/stateful_ralph` and `.../rlar` are resumable, for example; the one-turn `.../goal` is not. On the [Flows](flows.md) page, open the flow and load it: its **Resumable** row says yes or no. If a flow is not resumable, [start it again](epics.md).

## In the app

1. Open the ended epic and click **Resume** in the top bar, or click **Resume** in the `Ended · Resume` note at the bottom of the page.

![An ended epic in Humanize Desktop with the Resume button in its bar](/shots/user-resuming-app-ended.svg)

2. The **Resume epic** page opens with the earlier epic's flow, folder, agents, budget, profiling switches, and task filled in, alongside the note `Picks up <name>, carrying on from where it stopped.`
3. Adjust any settings, such as a larger budget, and press <kbd>enter</kbd> in the task box.

![The Resume epic page, filled in from the earlier epic](/shots/user-resuming-app-form.svg)

You can also resume from the sidebar. Click **More options** on the epic's row (or right-click it) and select **Resume**. Right-clicking the epic's title in the top bar opens the same menu. This option appears for resumable epics that did not finish as done.

![The row menu of a stopped epic, with Resume](/shots/user-resuming-app-menu.svg)

In the new epic's **Details** pane, the **Resumed from** row links to the earlier epic.

![The Epic tab of the new epic, with a Resumed from link](/shots/user-resuming-app-origin.svg)

## In the terminal

To choose an epic from the current directory:

1. Type `/epics`.
2. Press <kbd>enter</kbd> on a row ending with `resumable`.
3. Choose `Resume epic`.

![Opening /epics, choosing an epic and then Resume epic](/shots/user-resuming-terminal-epics.svg)

To resume the newest epic immediately, type `/resume` while a flow is on the screen, such as right after it stops. `/resume` takes no argument.

![A new epic running after /resume](/shots/user-resuming-terminal-resume.svg)

Both commands run the epic's recorded flow, agents, environments, params, budget, profiling switches, and task, ignoring the terminal's current settings.

When the screen shows a chat, as it does when `hmz` opens with no flow on it, `/resume` lists earlier chats instead: use `/epics` to resume an epic. See [Organise chats](manage-chats.md).

## From the command line

Add `--resume` to `hmz run` in the directory where the earlier epic ran:

```sh
hmz run -f github.com/humanfia/basic-flows/stateful_ralph -a agent=claude/claude-haiku-4-5 -p budget.output_tokens=300 --resume "Add a discount code to checkout"
```

![hmz run --resume carrying on until its new budget is spent](/shots/user-resuming-exec.svg)

`--resume` takes no value. It resumes the newest epic of the `-f` flow in this directory that no epic resumed yet, saved state, and is not running. The new epic uses the agents, environments, params, and budget from your new command line, not the earlier ones. Without `--resume`, `hmz run` starts from the beginning.

If the flow is not resumable, or the epic cannot be picked up, `hmz run` exits with status 2 before starting any agent.

![hmz run refusing --resume for a flow that is not resumable](/shots/user-resuming-refused.svg)

## What carries over

| Item | Carried over? |
| --- | --- |
| Flow state | Yes. |
| Conversations saved in flow state | Yes, the agent remembers them. Every other session starts fresh. |
| Temporary clones and scratch directories | Yes. |
| Files changed in your folder | Left as the earlier epic modified them. |
| Earlier budget spent | Cost, under a finite `budget.cost`: what the earlier epics of the line spent counts against it, so the line is held to it as one run. Duration and output tokens count from zero. |
| The earlier epic | Unchanged, but for a `.taken` file naming the new epic, so that it is not resumed twice. The new epic gets its own name, sessions, and trace. |

## Troubleshoot resume errors

When `/resume` or `Resume epic` cannot run, it shows one of these messages:

| Message | Meaning |
| --- | --- |
| `No flow has run here, so there is nothing to resume.` | No epic in this directory. |
| `No epic here was of a flow that can be resumed, so there is nothing to resume.` | Every epic here is of a flow that is not resumable. |
| `<flow> does not support resuming, so <epic> cannot be resumed.` | The flow is not currently resumable. |
| `<epic> cannot be resumed: <why>` | The flow can no longer be loaded. |
| `<epic> cannot be read, so there is nothing to resume.` | The epic's record is unreadable. |
| `<epic> has no saved state to resume; enter a task to start the flow from the beginning.` | The run ended before saving state. |
| `<epic> cannot be resumed here: <why>` | An imported epic whose folder or commit is not on this machine. |
| `<epic> cannot be resumed: it was picked up already by <epic>; the newest epic of its line is <epic>` | An epic resumed it already. Resume the newest epic of its line. |
| `<epic> cannot be resumed: it was picked up already by <epic>, which is not here: take away <path> to pick it up again` | The epic that resumed it was deleted. Delete the `.taken` file the message names to resume it again. |
| `<epic> cannot be resumed: it was picked up already by <epic>, <epic>: its line forks there` | More than one epic goes on from it, as when an epic resumed elsewhere was imported. Resume the newest epic of one of those lines instead. |
| `<epic> cannot be resumed: it is still going` | Its run is still going, here or in another process. |
| `<epic> cannot be resumed: nothing can tell whether it is still going` | Its lock cannot be read, as on a file system that does not carry locks, and its record does not say it ended. |
| `<epic> cannot be resumed: whether another epic picked it up cannot be told: <path> cannot be read; repair it, or remove it where it is no epic` | An entry among the epics of this folder cannot be read, and it may be the epic that resumed this one. |
| `<epic> cannot be resumed: whether it was picked up cannot be told: its claim, <path>, cannot be read (<why>)` | The file that names the epic that resumed it cannot be read. |
| `<epic> cannot be resumed: its saved progress cannot be read whole (<why>)` | Its journal is damaged. |
| `<epic> cannot be resumed: its saved progress cannot be read: resume.jsonl is not there` | Its journal is missing, so what it saved is not known. |
| `<epic> cannot be resumed: what it saved of its progress could not all be written down` | Its run could not write its journal, as on a full disk. |
| `<epic> cannot be resumed: its line is not one: <why>` | Its record says it goes on from itself, from an epic of another folder, or from no epic it could. |
| `<epic> cannot be resumed: its line has spent <money> of cost=<cost> already; raise budget.cost to go on` | The epics of its line spent the whole cost limit. |
| `<epic> cannot be resumed: what its line spent cannot be counted, so cost=<cost> cannot hold what it goes on to spend; resume it with budget.cost=inf` | What an earlier epic of its line spent is not known: it says no cost, as an epic that spent what could not be priced, or was stopped while a turn was running, does. |
| `<epic> cannot be resumed: its line was counted under an older rule than Humanize counts spend by now, so cost=<cost> cannot hold it; resume it with budget.cost=inf` | With [strict cost caps](budgets.md#strict) on, an epic of its line was written by an earlier Humanize, which counted what it could not price as $0, priced a fast request at standard rates, or kept no mark on an accounted cost, so what the line spent cannot be trusted. Without strict cost caps, such a line resumes and its recorded cost counts. |
| `<epic> cannot be resumed: some of what its line spent is accounted rather than exact, which strict cost caps that take only what is exact cannot hold under cost=<cost>; resume it with budget.cost=inf, or with strict_cost_caps = "accounted"` | With `strict_cost_caps = true`, an epic of its line kept an accounted cost (see [Strict cost caps](budgets.md#strict)). Under `"accounted"`, or without strict cost caps, such a line resumes and its recorded cost counts. |
| `An epic cannot be resumed while a flow is running; press ctrl+c twice to stop it first.` | An epic is running. See [Stop a run](stopping.md). In `/epics` the message is `a flow is running; press ctrl+c twice to stop it before resuming another`. |
| `` `/resume` takes no arguments; it resumes the last epic here, and `/epics` chooses another. `` | You passed an argument to `/resume`. |

On the command line, `hmz run --resume` prints `hmz run: error: <flow> does not support resuming, so there is no run to resume`, `hmz run: error: <flow> has no run to resume here: none saved any progress`, or, where the newest epic of a line is still running, `hmz run: error: <flow> has no run to resume here: <epic>, the newest epic of its line, is still going`.

## Good to know

`/resume` checks only the newest epic of a resumable flow. If that epic cannot be resumed, it tells you why and does not fall back to an older epic. Use `/epics` to pick an older one. Outside a chat, `/resume` is hidden from the `/` menu when there is nothing to resume in the current directory.

`Resume epic` refuses to run an epic from another directory, saying `this epic ran in the folder <dir>; resume it from hmz there`. Open `hmz` in that directory first.

An [imported](export.md) epic resumes only if its folder exists on this machine at the same path and, for a git repository, contains the recorded commit. Otherwise, its page shows `Imported · not resumable here: <why>`.

You do not resume chats this way. Type in the chat to continue it: see [Chat with an agent](chat.md).

To make your own flow resumable, see [Resumable flows](../builder/resumable.md). To resume from Python, see [The Python SDK](../builder/sdk.md).
