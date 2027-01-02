---
title: Concepts
description: Know what each word in Humanize means, and where you meet it in the app, the terminal and on the command line.
---

# Concepts

Humanize is infrastructure for running flows, not a flow itself: a flow is a program, and Humanize schedules the nous it asks for, in the environments it names, under a budget. It uses a small vocabulary for this. This page defines each word and shows where you find it.

![Four frontends attach to one daemon. The daemon holds an epic, one run of a flow. Each role of the flow is filled by a nous or by you, and turns work in an environment on a runtime.](/diagrams/user-concepts-1.svg)

*How the words fit together.*

## The work

| Word | Meaning |
| --- | --- |
| Flow | A Python program that decides what to ask each agent, in what order, and when to stop. Humanize ships no flows; you name a published one by its id or write your own. See [Find and name flows](flows.md). |
| Catalogue | A repository that lists flows by id, to look at. The public one, `github.com/humanfia/flowverse`, lists Ralph Loop (`github.com/humanfia/basic-flows/ralph_loop`), Goal (`github.com/humanfia/basic-flows/goal`), RLAR (`github.com/humanfia/basic-flows/rlar`), Flame-Chase (`github.com/humanfia/flame-chase`) and others, at [humanfia.ai/flows](https://humanfia.ai/flows/). A flow in your own project is named by its path, such as `./flows/<flow>`. |
| Epic | One recorded run of a flow on one task. Every epic has a budget. You cannot reopen an ended epic; running the flow again creates a new one, which a resumable flow can start from where the last one stopped. See [Start an epic](epics.md), [Budgets](budgets.md) and [Resume a run](resuming.md). |
| Chat | A direct conversation with one agent, with no flow and no budget. A chat is not an epic and works with no flow installed. See [Chat with an agent](chat.md). |

## Who does it

| Word | Meaning |
| --- | --- |
| Agent role | A named slot that a flow declares, such as `actor` or `reviewer`. You fill each agent role with a nous. |
| Harness | A coding agent CLI that Humanize drives, such as `claude` or `codex`. See [Coding agents](agents.md). |
| Account | Named credentials for one harness. With no account, the harness uses your local sign-in on this machine, which the app calls `Local`. See [Accounts](accounts.md). |
| Effort | How hard the model thinks, in the harness's own terms, such as `high` or `max`. Leave it blank to use the harness default. See [Effort and swarm mode](efforts.md). |
| Nous | What an agent thinks with: a harness, an account, a model and an effort, written `HARNESS[@ACCOUNT]/MODEL[:EFFORT]`. A virtual nous is a name, such as `careful`, that groups other nous with retries and fallback. See [Nous: models, retries and fallback](nous.md). |
| Outworlder | You, acting as a role in a flow. The flow asks a question, and you answer in any frontend. You never assign this role yourself. See [Answer a flow's questions](questions.md). |

## Where it runs

| Word | Meaning |
| --- | --- |
| Environment (`Env`) | The directory on a machine where a turn's or flow's work happens. By default, this is the folder you started in; pick **No folder** in the app and the epic or chat gets a temporary directory of its own. A flow can declare environment roles, which you bind with `-e ROLE=SPEC`. You can place the flow process itself, and with it the `LocalEnv` roles you did not bind, with `--flow-env SPEC`. See [Environments](environments.md). |
| Machine | A saved compute target: an SSH host, a Docker daemon, a Docker swarm, Apple containers on this Mac, or a Slurm cluster (managed with `hmz machine`). An `Env` is a directory on a `Machine`. `This machine` is always available, and saved machines can opt into automatic selection with `auto = true`. See [Machines: servers, containers and clusters](runtimes.md). |
| Daemon | One background process per machine and user. It starts automatically and holds every epic and chat so they keep running when you close the window. See [The daemon](daemon.md). |
| Frontend | The interface you use to reach the daemon: Humanize Desktop, the browser page, the terminal interface or the command line. Several frontends can follow the same epic at once. |

## In the app

Click **New epic** in Humanize Desktop or the browser page (`hmz-web`) to see these terms on one form.

![The New epic form in Humanize Desktop for the flow rlar, with the nous menu of the actor role open on Harness, Account, Model and Effort](/shots/user-concepts-app.svg)

*A flow, its two agent roles, and the four parts of a nous.*

**Flow** at the top names the flow. **Daemon** and **Folder** select the machine that holds the epic and its working directory. **Agents** lists one row per agent role; click a row to pick its **Harness**, **Account**, **Model** and **Effort**. **Budget** sets what the epic may spend.

See [Humanize Desktop](desktop.md) and [The browser page](web.md).

## In the terminal

Run `hmz tui`, type `/flow`, and open a flow. You see one row for each agent role, with its nous written as a single string.

![The terminal interface on the set-up sheet of the flow rlar: rows for actor, reviewer and budget](/shots/user-concepts-terminal.svg)

*The same flow in the terminal interface.*

See [The terminal interface](terminal.md).

## From the command line

Run `hmz run` to start an epic with one command:

```sh
hmz run -f github.com/humanfia/basic-flows/rlar -a actor=claude/claude-haiku-4-5:high -a reviewer=claude/claude-haiku-4-5 -p budget.output_tokens=20000 "Add a discount code to checkout"
```

| Part | Word |
| --- | --- |
| `-f github.com/humanfia/basic-flows/rlar` | The flow |
| `-a actor=…` | An agent role and its nous |
| `-e work=…` | An environment role binding (`DRIVER[@MACHINE][/WORKDIR]` or `DRIVER@[ADDRESS]/WORKDIR`) |
| `--flow-env …` | The flow's own execution environment (`flow_env`), using the same unified spec grammar |
| `-p budget.output_tokens=20000` | The budget of the epic |
| The quoted text | The task |

![The command hmz run running the flow rlar: the actor answers, then the reviewer](/shots/user-concepts-cli.svg)

*One epic, run from the command line.*

See [The command line](command-line.md).

## Good to know

- The terminal and `hmz run --help` call a harness a `CLI`. `hmz run --help` also calls an account a `PROVIDER`.
- In the app, an omitted effort appears as `Default`, and the working directory for an epic or chat is called **Folder**.
- You never pass an outworlder role with `-a`; under `hmz run`, the flow treats you as away and does not wait for your answers.
