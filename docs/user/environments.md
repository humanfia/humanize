---
title: Environments
description: Choose the folder and the machine a chat or an epic works in, start a chat in a new git worktree, and move a chat somewhere else between turns.
---

# Environments

An environment is the machine and directory where an agent runs commands and keeps files. Every chat has one, and every flow has one per declared environment role. By default, it is the starting folder on your computer.

![An environment is a machine and a directory: this computer and the folder itself, a new git worktree of the folder for a chat, or a directory on a saved runtime](/diagrams/user-environments-1.svg)

An environment is not a daemon. The daemon is the hmz instance your window connects to, while the environment is where a single chat or role works. To change the daemon, see [Connect to other machines](daemons.md). To save a server, container, or cluster to pick here, see [Runtimes](runtimes.md). For preset Docker images for GPU-heavy tools and host resource checks, see [Heavy workload containers](containers.md).

## In the app

Humanize Desktop and the web page work the same way.

### Pick the folder

Click the folder chip under the message box on the **New chat** page, or on the **New epic** page, to assign a chat or epic to a folder.

![The folder chip is clicked, Open folder… is chosen, and the browse panel lists the directories of the home directory](/shots/user-environments-folder.svg)

| Choice | What it does |
| --- | --- |
| A folder in the list | Uses a folder this daemon knows. |
| **No folder** | Gives the chat or epic a directory of its own when it starts. Humanize keeps it until you delete the last chat or epic that used it. |
| **Open folder…** | Opens a form to type or browse to a directory. Click **Open** to add it as a folder. |

If a folder's directory is missing, it shows as `shop (missing)` and nothing can start in it.

### Type or browse a path

Type a path in any directory field, which completes as you type for paths on the daemon's machine, or click the folder button next to the field to open the browse panel.

1. Click a directory to enter it, or use **Up** and **Home** to navigate.
2. Tick **Hidden** to show dot-files and dot-directories.
3. Click **Choose** to select the directory.

Long listings end with a count of remaining items. You can browse directories on your computer and on saved SSH hosts. For other runtimes, type the path.

### Pick where a new chat works

Click the environment chip under the message box. It defaults to **This computer**.

![The environment menu of a new chat: This computer, New worktree, the runtimes gpu-box and sandbox, and Add runtime…](/shots/user-environments-menu.svg)

| Choice | Where the chat works |
| --- | --- |
| **This computer** | In the folder itself, or in a directory of its own if you chose **No folder**. |
| **New worktree** | In a new git worktree of the folder. |
| A runtime under **Runtimes** | In the runtime's saved directory. If none is saved, enter a path and click **Use this directory**. |
| **Choose directory…** | Changes the directory on the selected runtime. In a chat already begun, it also picks another directory on this computer. |
| **Add runtime…** | Opens **Settings**, **Runtimes**. |

If Humanize cannot reach the environment or run the agent's CLI for it, the chat refuses to start and shows the reason.

### Start a chat in a new worktree

Pick **New worktree** to keep the agent's changes out of your checkout. Humanize creates a detached git worktree at the current commit inside its own home directory. The agent works there while your folder stays untouched.

![New worktree is picked under a new chat, a message is sent, and the chat's chip then names the worktree's directory](/shots/user-environments-worktree.svg)

**New worktree** is available only when starting a new chat. It is disabled when you have no folder selected (`A worktree needs a folder`) or when the folder is not a git repository (`This folder is not a git repository`). When you resume the chat later, it continues in the same worktree.

::: warning
Humanize never deletes a worktree, even when you delete the chat. Remove it yourself with `git worktree remove`.
:::

### Move a chat between turns

Click the environment chip under the message box of an existing chat and pick **This computer**, a runtime, or **Choose directory…** to move the chat.

![In a chat, Choose directory… is picked, ~/shop-staging is typed, and the next message is answered from that directory](/shots/user-environments-move.svg)

Humanize connects to the new environment and verifies the agent's CLI before moving. If the check fails, the chat stays put. After a move, the conversation continues if the CLI supports it; otherwise, the chat explains why and starts a new conversation. Moving a chat leaves all files in the previous environment untouched.

### Choose environments for an epic

On the **New epic** page, the **Folder** chip under the message box picks the starting folder. The **Environment** group of the **Flow setup** panel holds one row for each environment role declared by the flow, and is hidden when the flow declares none. The role for the epic's starting folder has no row.

![The Environment group of a new epic: the Folder row, and a row for the role box with Driver SSH host, Runtime gpu-box and Directory ~/shop](/shots/user-environments-epic.svg)

| Field | What to pick |
| --- | --- |
| **Driver** | The machine type: **This machine**, **SSH host**, **Docker container**, **Docker swarm**, **Apple container**, or **Slurm cluster**. |
| **Runtime** | A saved runtime of that type. For SSH, pick **Other host…** to type a `user@host`. For the other types, **This machine** uses the one on this machine with no saved runtime. **Add runtime…** opens settings. The **This machine** driver has no runtime. |
| **Directory** | Where the role works. With the **This machine** driver, you can browse, and leaving it blank uses the folder. With any other driver, type the path, or leave it blank to use the runtime's saved directory. |

Each row displays the role's requirements, such as CPUs, memory, GPUs, or a container image. Humanize remembers your choices for that folder and flow. Before the flow starts, Humanize connects to every environment and verifies the requirements; if any check fails, the epic does not run. See [Start an epic](epics.md) for the rest of the form.

## In the terminal

In the terminal interface, a chat works in the directory where you ran `hmz tui`. To start one elsewhere, press <kbd>ctrl+n</kbd> for the New chat page and pick a new worktree or a runtime under **Environment**. To move the chat that is open, press <kbd>ctrl+g</kbd> for **Details** and press <kbd>enter</kbd> on **Environment**.

Type `/env` to list the environments for the current chat or epic, with derived environments nested under their parent.

![The terminal interface after /env: the Environments list with one environment, workspace, on the local machine](/shots/user-environments-terminal.svg)

Press <kbd>enter</kbd> to open an environment, or type `/env` followed by a role name to open it directly. See [Files, changes and terminal](environment-panels.md) and [Snapshots and rewind](snapshots.md) for what you can do inside an environment.

To set environments for an epic:

1. Type `/flow` and pick a flow.
2. Press <kbd>enter</kbd> on an environment role.
3. Fill in the driver, machine, and working directory.

The bottom row shows the equivalent `-e` flag syntax. You can also type a full spec in the bottom row to fill the fields above it.

![The terminal form Runtime for box: Driver ssh, Runtime gpu-box, Workdir ~/shop, and the last row reading ssh@gpu-box](/shots/user-environments-terminal-role.svg)

Press <kbd>enter</kbd> on the runtime row to list that driver's saved runtimes. The drivers are this machine and every one a runtime can be saved for, an installed one among them. Choose **Add runtime** to save a new runtime to `/settings` and select it. For `ssh`, choose **Other host…** to enter an unsaved `[user@]host[:port]` or ssh config alias for this role only.

![The terminal list Choose SSH: the saved host gpu-box, and the buttons Add runtime, Other host… and Search](/shots/user-environments-terminal-host.svg)

## From the command line

`hmz chat start` runs in the current directory by default.

| Command | What it does |
| --- | --- |
| `hmz chat start --worktree` | Starts the chat in a new git worktree of the current directory. Refused outside a git repository. |
| `hmz chat start -e ENV` | Starts the chat in the specified environment, formatted as `DRIVER[@RUNTIME][/DIRECTORY]`. |
| `hmz chat move CHAT ENV` | Moves the chat to the specified environment, between turns. |

```sh
hmz chat start --worktree -a claude/claude-haiku-4-5 "Try the discount as a percentage"
```

![hmz chat start --worktree run in a terminal: the chat's id, the agent working, then its answer](/shots/user-environments-cli.svg)

Git lists the worktree alongside your main checkout:

![git worktree list shows the folder on main and a second worktree under Humanize's state directory with a detached HEAD](/shots/user-environments-cli-worktrees.svg)

Pass the chat ID and the new environment to move a chat:

```sh
hmz chat move 20261117T100000.000Z-ab12cd ssh@gpu-box/srv/repo
```

For flows, pass `-e ROLE=SPEC` to `hmz run` for each environment role, either as separate flags or comma-separated, using the unified `DRIVER[@MACHINE][/WORKDIR]` or `DRIVER@[ADDRESS]/WORKDIR` grammar. Pass `--flow-env SPEC` with the same grammar to run the flow process itself somewhere else. A `LocalEnv` role of a flow is the folder the flow runs in: your current folder, or where `--flow-env` puts it. Name it with `-e` to put it somewhere else.

```sh
hmz run -f @local/on_box -a builder=claude/claude-haiku-4-5 -e box=ssh@gpu-box/~/shop --flow-env ssh@gpu-box/~/shop -p budget.duration=30m "Add a discount code to checkout"
```

| Spec | Where the role or flow works |
| --- | --- |
| `local/srv/project` | `/srv/project` on this machine. |
| `local/~/project` | A directory under your home directory. |
| `ssh@gpu-box/~/shop` | A directory on the saved SSH machine `gpu-box`. |
| `ssh@gpu-box` | The default directory saved with `gpu-box`. |
| `ssh@[me@far.host:2222]/srv/x` | An unsaved ad-hoc SSH host, enclosed in brackets. |
| `docker/srv/x` | A container on this machine's Docker daemon. |

The driver is named by its id: Humanize's own `local`, `ssh`, `docker`, `swarm`,
`apple-container` and `slurm`, or any other one installed. `hmz driver env list` lists them. See
[Environments and runtimes](../reference/environments.md) for the complete grammar.

### Use a driver somebody else wrote

A driver for another kind of machine -- a cloud sandbox, a cluster's own scheduler -- is a
folder or archive you install, the way you install a flow:

```sh
hmz driver env install git+https://github.com/alex/sandbox-driver
hmz driver env install @team/sandbox
```

The first installs one from its repository, the second one your team's flowverse lists. It
installs the Python packages the driver needs with `uv`, or with `pip` without it. Then save a runtime for it, if it
needs one, as `[machines.<id>.<name>]` in your [settings file](settings.md) with the keys
its documentation names, and name it on `-e` like any other:
`-e box=sandbox@small/~/work`. An installed driver takes precedence over a built-in of the
same id. For a project source, run `hmz driver env install ./.hmz/envdrivers/ID` first.
Reinstall to pick up changes. `hmz driver env rm ID`
takes one away. A driver runs code on your machine with your rights, and may run code as it is
installed: install only one you trust. To write one, see
[Env drivers](../builder/env-drivers.md).

`hmz env list` lists the environments of the chat or epic going in the current directory, and the other `hmz env` commands work in one: files, git and a terminal. See [Files, changes and terminal](environment-panels.md#from-the-command-line).

## Good to know

- A chat belongs to its starting folder regardless of where its environment moves.
- You cannot move a chat during an active turn (`A turn is open. Move the chat once it is done.`).
- Most agent CLIs cannot transfer conversation state across machines. With those, moving a chat to another machine starts a new conversation and says why.
- Ai-chan conversations are fixed to their starting environment and cannot move.
- The `local` driver takes no machine name. The `ssh` driver always requires one (or a bracketed `[ADDRESS]`).
- `-e` moves the one `LocalEnv` role it names. `--flow-env SPEC` (for example `--flow-env ssh@gpu-box/srv/work`) moves the flow and every `LocalEnv` role `-e` does not name with it.
