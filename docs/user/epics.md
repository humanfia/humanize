---
title: Start an epic
description: Set a flow up with a task, agents, places and a budget, and start it from the app, the terminal or the command line.
---

# Start an epic

An epic is one run of a flow on one task. Before it starts, you set the agent for each role, where it works, and its budget.

![The New epic page of Humanize Desktop, filled in and ready to start](/shots/user-epics-new.svg)

## What you set

| Part | What it is | Needed |
| --- | --- | --- |
| Flow | The flow to run: installed or local. See [Find and install flows](/user/flows). | Yes |
| Task | What the flow is to do, in your own words. | Yes |
| Agents | A [nous](/user/nous) for each agent role: harness, account, model and [effort](/user/efforts). | For each required role |
| Environments | A place for each environment role: a driver, a [runtime](/user/runtimes) and a directory. | For each required role |
| Params | Settings the flow declares. | Only those without a default |
| Budget | A limit on cost, time or output tokens. See [Budgets](/user/budgets). | At least one limit |
| Backup | [Backup targets](/user/backups) that receive the epic. | No |
| Profiling | Sample the flow's Python, the programs the agents start, or both, for the [trace](/user/tracing). | No |

The examples on this page use `review_loop`, a local flow with two agent roles (`actor` and `reviewer`), one environment role (`repo`), and one param (`rounds`).

An environment role tied to the folder has no row or option. It always works in the starting folder.

## In the app {#in-the-app}

1. Click **New epic** in the sidebar (or **+** beside a folder, then **New epic**), or press <kbd>⇧⌘E</kbd> (<kbd>ctrl+shift+E</kbd> on Windows and Linux). Point at the question mark beside it to see what an epic is.
2. Under the message box, click **Folder** to pick the starting folder, then click **Flow** and pick a flow. It starts at `Flow: None`, and starting with no flow is refused: `Pick a flow to run first: open Flow under the box and choose one.`
3. Fill the rows of the **Flow setup** panel beside the form. Click **Setup** under the box to close or reopen it.
4. Type the task in the message box and press <kbd>enter</kbd>.

The epic starts and its page opens.

![Picking a flow, then a model and an effort for the reviewer role](/shots/user-epics-app.svg)

*Pick the flow, then open a role's chip to change its model and effort.*

The epic runs on the [daemon](/user/daemons) the app shows, named at the foot of the sidebar. The form does not offer another: switch daemons there, or in **Settings > Daemons**, before you start.

| Section | What to do |
| --- | --- |
| **Environment** | Shown only when the flow has environment roles. For each environment role, set a **Driver**, a **Runtime** (when the driver is not this machine: a saved one, **Add runtime…**, or **Other host…** for SSH), and a **Directory** (on this machine, leave empty to use the starting folder). |
| **Agents** | Click a role's chip to pick a virtual nous by name, or select **Harness**, **Account**, **Model** and **Effort**. Roles that can stay empty are marked **Optional**. Hover over a role's name to see its required harness, permissions and skills. |
| **Parameters** | Fill one field per param. Shown only when the flow has params. |
| **Budget** | Set at least one of **Cost, $**, **Time, min** or **Output tokens**. Each limit has its own box (**Cost graceful**, **Time graceful**, **Tokens graceful**), ticked at first: ticked, the active turn may finish when the limit is reached. |
| **Backup** | Tick the backup targets to use; the default targets start ticked. Shown only when targets exist in settings. |
| **Profile flow**, **Profile environment** | Tick to sample the flow or the agents' programs. |

The starting **Folder** is picked from the **Folder** chip under the message box: a folder, **Open folder…**, or **No folder** for a fresh directory.

If a required role is empty (`Pick an agent for reviewer.`) or no limit is set (`Set at least one limit of the budget.`), the page refuses to start, opens the panel and jumps to the missing field.

As you fill the form, the daemon checks the setup, as `hmz flows check` does. Its reason for refusing, or a budget limit nothing can enforce, shows above the message box. The check never stops you from starting.

Click **Save setup** at the foot of the **Flow setup** panel to save the form for that flow in that folder without starting an epic, as `hmz flows setup` does. The page shows `Setup saved.`, and the next new epic of that flow there opens with the same setup. **Save setup** is hidden when **No folder** is picked.

If no flow is installed, the page shows `No flow installed yet.` and a button for **Open Flows**.

## In the terminal {#in-the-terminal}

Type `/flow @local/review_loop` in `hmz` and press <kbd>enter</kbd> to open the flow's setup page. Type plain `/flow` to list installed flows first.

![The page of a flow in the terminal interface: a row for each role, Parameters, Budget, profiling and Backup](/shots/user-epics-roles.svg)

Select a row with the arrow keys and press <kbd>enter</kbd> to open it.

| Row | What opens |
| --- | --- |
| An agent role | A sheet with `CLI`, `Account`, `Model`, `Effort`, and `Swarm` (if the model supports it). |
| An environment role | A form with `Driver`, the machine when the driver is not `local` (`Host`, `Daemon`, `Docker swarm` or `Slurm cluster`), `Workdir`, and `As -e` (where you can type the spec in `hmz exec` format). |
| `Parameters` | A form with one row per param. The main row shows only modified values. |
| `Budget` | `duration`, `cost`, `output_tokens`, and a `graceful_` switch for each. Type durations as `30m`, `1h30m` or `PT2H`. |
| `Profile flow`, `Profile environment` | `On` or `Off`. |
| `Backup` | A switch per backup target. |

![The sheet of one agent role: CLI, Account, Model and Effort](/shots/user-epics-agent-sheet.svg)

![The budget sheet with thirty minutes and five dollars typed in](/shots/user-epics-budget-sheet.svg)

Changes apply only when you save. Press <kbd>tab</kbd> to reach **Save**, or press <kbd>esc</kbd> and confirm **Save**. Save is refused if a role lacks a model or a required environment lacks a place (`reviewer not set up yet.`), or if no budget is set (`This flow needs a budget; set the budget first.`).

Start the flow on a task:

```text
/flow @local/review_loop Add a discount code to checkout
```

![Setting a flow up in the terminal, saving it and starting it on a task](/shots/user-epics-terminal.svg)

*Set the rows, save, then give the flow its task.*

## From the command line {#from-the-command-line}

Run `hmz exec` to pass the full setup on one line and run the epic to completion in the current directory.

```sh
hmz exec -f @local/review_loop \
  -a actor=claude/claude-haiku-4-5:high \
  -a reviewer=claude/claude-opus-4-1 \
  -e 'repo=local/~/shop' \
  -p rounds=2 -p budget.output_tokens=20000 \
  'Add a discount code to checkout'
```

![hmz exec running the flow: each agent's turn and what it answered](/shots/user-epics-exec.svg)

| Option | What it sets | Written as |
| --- | --- | --- |
| `-f`, `--flow` | The flow | A name (`rlar`, `@local/review_loop`), a path starting with `.`, `/` or `~`, or `git+URL` |
| `-a`, `--agents` | An agent role | `ROLE=CLI[@ACCOUNT]/MODEL[:EFFORT]`, or `ROLE=NAME` for a virtual nous |
| `-e`, `--envs` | An environment role | `ROLE=DRIVER[@RUNTIME][/WORKDIR]`, for example `repo=ssh@gpu-box/srv/shop` |
| `-p`, `--params` | A param or budget limit | `KEY=VALUE`; `budget.cost=5`, `budget.duration=30m`, `budget.output_tokens=20000`, `budget.graceful=off` |
| `--backup` | A backup target | A target's name (repeatable), or `none` |
| `--profile-flow`, `--profile-environment` | Profiling | No value |

You can repeat `-a`, `-e` and `-p`, or pass comma-separated values to a single flag. If you omit effort, the harness uses its default. If you omit `--backup`, the epic uses the default targets from settings.

`hmz exec` refuses to start without a budget:

![hmz exec refusing a line that sets no budget](/shots/user-epics-refused.svg)

See the [CLI reference](/reference/cli) for full option syntax, and [The command line](/user/command-line) for output format, `--json`, and exit statuses.

## Good to know {#good-to-know}

- The app and terminal remember each flow's last setup per folder. The app saves when an epic starts; the terminal saves when you save the flow's page.
- `hmz exec` uses only its command-line arguments. It ignores saved setups and never installs a flow.
- In the terminal, `/flow <flow> <task>` starts immediately if the flow is already set up, or opens the setup page first if not.
- You cannot pick another flow in the terminal while one is running (`A flow cannot be chosen while one is running.`).
- On the command line, put `--` before any task that starts with a dash.
- To continue a finished epic, see [Resume a run](/user/resuming).
