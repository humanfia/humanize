---
title: "Machines: servers, containers and clusters"
description: Save a server, a Docker daemon, a swarm, Apple containers or a Slurm cluster as a Machine, check it, and run environments or flows on it.
---

# Machines: servers, containers and clusters

A **Machine** is a saved compute target: an SSH host, container daemon, or cluster. Name a saved machine to run a chat, a flow's environment role (`Env`), or the flow itself (`--flow-env`) on it. Your own machine is always available without saving one.

![The Runtimes page of Settings in Humanize Desktop: this machine, two SSH hosts and a Docker daemon, each checked](/shots/user-runtimes-list.svg)

## Machine types

| Kind | Driver | What an environment on it gets |
| --- | --- | --- |
| SSH host | `ssh` | A directory on a host that `ssh` reaches. Files and commands run there. Humanize copies its helper program to the host automatically. |
| Docker container | `docker` | A dedicated container on a Docker daemon, started for the run and removed after. The work directory on the daemon's host is mounted at the same path so files persist. |
| Docker container, already running | `docker` | Work runs inside a container you started. Humanize does not start, change, or stop it. |
| Docker swarm | `swarm` | A one-task service placed on a node with room and removed after the run. |
| Apple container | `apple-container` | A small Linux VM managed by Apple's `container` tool on this Mac, deleted after the run. |
| Slurm cluster | `slurm` | A one-task, one-node job submitted with `sbatch` and cancelled with `scancel` after the run. |

Humanize stores saved machines in `~/.config/hmz/settings.toml`, each under `[machines.<driver>.<name>]`. Each saved machine defaults to `auto = false`; set `auto = true` (or pass `auto=true` to `hmz machine add`) to opt a machine into automatic selection when a flow role or `flow_env` does not pin a specific machine. Changes take effect immediately.

## In the app

Open **Settings** and select **Runtimes**. **This machine** is first, marked **Built in**, and cannot be edited or removed. Saved runtimes appear below it with their driver, name, the settings they set apart from their driver's defaults, and work directory.

### Add a runtime

1. Under **New runtime**, pick a **Driver** and type a **Name**. Start the name with a letter or digit, followed by letters, digits, `.`, `_`, or `-`.
2. Fill in the driver fields.
3. Click **Add**.

![The New runtime form with the driver Docker container, the name shared-box and the container shop-dev](/shots/user-runtimes-docker.svg)

*A Docker runtime that uses a running container.*

The form is drawn from the driver itself: each field its [env driver](../builder/env-drivers.md) declares, in its order and under its label, so a driver you installed gets a form the same way the built-in ones do. A yes-or-no field is a checkbox, a field of fixed choices a list, a list of values a row each, a name-to-value table a pair a row, a path a field with a folder button, and a secret a masked field that is never shown again: leave it empty when you edit the runtime to keep it. A memory field takes GiB, or a size with its unit, such as `512 MiB`. If the driver refuses a value, it says why under that field.

| Driver | Fields |
| --- | --- |
| **SSH host** | **Host**, **User**, **Port**, **Identity file**, **Jump host**, **Options**, **Alias** (a host in your SSH config), **SSH config** (an alternate config file) |
| **Docker container** | **Endpoint**, **TLS directory**, **Image**, **OCI runtime**, **Run arguments**, **Name prefix**, **CPUs**, **Memory**, **GPUs**, **GPU memory**, **Max containers**. For a running container: **Running container**, **Exec user**, **Exec variables**, **Exec wrapper** |
| **Docker swarm** | **Manager**, **TLS directory**, **Image**, **Run arguments**, **Name prefix**, **CPUs**, **Memory**, **GPU resource**, **Constraints**, **Tasks**, **Nodes** |
| **Apple container** | **Image**, **Run arguments**, **CPUs**, **Memory**, **Max containers** |
| **Slurm cluster** | **Partition**, **Account**, **Quality of service**, **Time limit**, **Constraint**, **CPUs**, **Memory**, **Max jobs**, **Max wait (s)**, **sbatch arguments** |

Every driver also includes **Workdir** and **Falls back to**, under **Where it works**. Every field is optional, except an SSH host requires either a **Host** or an **Alias**. See [Environments and runtimes](../reference/environments.md) for all field meanings and defaults.

Key fields control how the runtime behaves:

- **Workdir** sets the default directory when you name the runtime without a path.
- **Endpoint** on a Docker runtime accepts `local`, `unix:///PATH`, `tcp://HOST:PORT`, `ssh://[USER@]HOST[:PORT]`, `ssh:` followed by a saved SSH runtime name, or `context:` followed by a Docker context name.
- **Image** sets the container base image, defaulting to `python:3.12-slim`.
- **CPUs**, **Memory**, and **GPUs** cap the total resources the runtime hands out across all environments. **Max containers**, **Tasks**, and **Max jobs** cap concurrent runs.
- **Running container** targets a running container. When set, leave **Image**, **OCI runtime**, **Run arguments**, **Name prefix**, the resource fields, and **Max containers** empty. **Workdir** then refers to a path inside that container.
- **Via** on a Slurm runtime is `srun` or `tcp`; it is accepted and no longer used, since the coganchor controller picks how it reaches the job node. **Max wait (s)** sets how many seconds a job waits in the queue before cancellation.

### Find runtimes a driver already knows

Some drivers find the runtimes already set up on the daemon's machine; SSH finds the hosts of your SSH config. Under **Find runtimes**, pick the **Driver**, optionally type **Where it looks** (for SSH, another config file on the daemon's machine), and click **Find**. Tick the ones to add and click **Add picked**, or click **Edit first** to open one on the form. An SSH host becomes a runtime named after its `Host` entry and keeps its alias so `ssh` still uses your config. Saved ones are greyed out and marked `saved`. Wildcard patterns such as `Host *` are skipped.

![Find lists the three hosts of the SSH config, gpu-box already saved; build-1 is ticked, added, and appears in the list of runtimes](/shots/user-runtimes-import.svg)

### Check, edit and remove

Click **Check** to query a runtime without running work on it. The **Resources** column displays what its driver found, the same for every driver: its CPUs, memory, GPUs (and how many of them answer), the memory of each GPU, nodes, container runtimes, version and home directory, or `not asked` before you check. If the runtime has fewer resources than configured, `short of:` lists what is missing. If it is unreachable, the column shows the error.

![Check is clicked on each runtime in turn, and each row shows what the runtime has](/shots/user-runtimes-check.svg)

Click **Edit** to open the runtime in the form. You cannot change **Driver** or **Name**. Click **Save** to keep your changes, or **Add a new one** to go back to an empty form. Click **Remove** and confirm to delete the runtime.

![The end of the form of the SSH host gpu-box: Workdir ~/shop, Falls back to ssh:build-1](/shots/user-runtimes-form.svg)

Click **Batch apply** to copy the runtimes on this page to other daemons. See [Settings](settings.md).

### Env drivers

The **Env drivers** page of Settings lists every env driver the daemon has: its name and id, where it was found (**Built in**, **Installed** or from a **Flowverse**), what an environment of it may ask for (**Mixins**), the **Pool** it draws from, and **Ready** or why it cannot be used. Under **Install an env driver**, type a **Source** -- a directory or an archive on the daemon's machine, `git+<url>[@<ref>][#<dir>]`, an `https://` archive, or `@<verse>/<id>` out of a flowverse, with an optional **Version** -- and click **Install**. Click **Remove** on an installed one to remove it; built-ins have no remove button. `hmz driver env` does the same from the command line; see [Env drivers](../builder/env-drivers.md) to write one.

### Browse server directories

In a new chat's environment chip, pick a runtime saved without a **Workdir**, or pick **Choose directory…**, to get a directory prompt. Type a path, or click the folder button to browse the server, then click **Choose** and **Use this directory**. Directory browsing works only on SSH runtimes; type the path for other drivers. See [Environments](environments.md) for details on setting a chat's working location.

![The environment chip of a new chat asks for a directory on gpu-box, and the browser above it lists the server's folders](/shots/user-runtimes-browse.svg)

## In the terminal

Run `/settings runtimes` (or `/settings environments`) to list saved runtimes grouped by driver.

- Press <kbd>enter</kbd> on a runtime to `Edit`, `Check`, or **Remove** it.
- Select **Add runtime…** to pick a driver and fill out its form. Humanize checks the runtime as soon as you save it.
- Select **Import** to save what a driver finds set up already, such as the hosts of your SSH config. Leave **Source** blank for where the driver looks by default, or name another file, such as another SSH config.
- Select **Env drivers** to list the drivers a runtime can be saved for, install one from a folder, an archive, `git+<url>` or `@<flowverse>/<id>`, or remove one you installed.

Every driver's form is drawn from the fields its `Config` declares, so an env driver you install gets one too. The driver checks what you type when you save it; if it refuses, the form says why and stays open.

The page lists, saves, checks and imports the runtimes of the daemon that `/settings` manages, which is this machine's unless you choose another. **Import** looks on that daemon's machine, and a file you name in **Source** is a file on that machine.

![The terminal's Runtimes page lists a docker daemon and two ssh hosts; enter on gpu-box offers Edit, Check and Remove](/shots/user-runtimes-tui.svg)

On the form of a driver whose runtimes have CPUs, memory or GPUs to limit, such as Docker, a Docker swarm, an Apple container or Slurm, press <kbd>tab</kbd> and choose **Detect** to ask the runtime, as typed so far, what it has. Humanize fills in `CPUs`, `Memory` and `GPUs` where the form has them, and you can type over them before **Done**.

![On the form of the docker runtime sandbox, tab reaches Detect; enter fills CPUs with 8 and the form says detected 8 CPUs, 16G; filled in](/shots/user-runtimes-detect.svg)

In the form, enter a comma-separated list in `Falls back to`, such as `ssh:build-1, docker:sandbox`.

## From the command line

Pass the machine name after `@` using the unified spec grammar `DRIVER[@MACHINE][/WORKDIR]` or `DRIVER@[ADDRESS]/WORKDIR`. Use `-e ROLE=SPEC` for environment roles, `--flow-env SPEC` to place the flow's own execution environment, which its `LocalEnv` roles are unless `-e` names them, and `-e SPEC` with `hmz chat`.

```sh
hmz run -f @local/on_box -a builder=claude/claude-haiku-4-5 -e box=ssh@gpu-box --flow-env ssh@gpu-box/srv/work -p budget.output_tokens=20000 "Add a discount code to checkout"
hmz chat start -e ssh@gpu-box/~/shop "Add a discount code to checkout"
```

| Spelling | Where the work goes |
| --- | --- |
| `ssh@gpu-box` | The saved SSH machine `gpu-box`, in its saved **Workdir** |
| `ssh@gpu-box/~/shop` | The same machine, in `~/shop` under the login's home |
| `ssh@[alex@10.0.0.12:2222]/srv/shop` | An unsaved ad-hoc host address, in brackets |
| `docker@sandbox/srv/shop` | The saved Docker machine `sandbox` |
| `docker/srv/shop` | This machine's default Docker daemon, unsaved |
| `swarm/srv/shop`, `apple-container/Users/alex/shop`, `slurm/lustre/shop` | This machine's swarm, this Mac's Apple containers, or this machine's Slurm cluster |

You can omit the directory only when the machine has a saved **Workdir**. In the app and terminal, you assign a flow's environment roles when you [start an epic](epics.md). See [Environments and runtimes](../reference/environments.md) for the full syntax.

### Manage machines

`hmz machine` manages saved machines. Every command takes `--json` and `-t`/`--target NAME`; run any of them with `--help` for its fields and examples.

```sh
hmz machine drivers
hmz machine discover ssh
hmz machine import ssh gpu-box
hmz machine add ssh gpu-box host=gpu-box auto=true
hmz machine add docker sandbox endpoint=ssh:gpu-box image=ubuntu:24.04
hmz machine show docker sandbox
hmz machine check ssh gpu-box
hmz machine add ssh gpu-box --replace workdir=~/shop
hmz machine rm docker sandbox
```

| Command | What it does |
| --- | --- |
| `hmz machine list` | Lists this machine and every saved machine. |
| `hmz machine drivers` | Lists the env drivers a machine can be saved for, built in or installed, with the schema of each one's fields. |
| `hmz machine show DRIVER [NAME]` | Prints a machine's fields as `field=value`, or, without `NAME`, every field the driver takes with its default. |
| `hmz machine add DRIVER NAME [FIELD=VALUE...]` | Adds a machine of any driver. Pass `auto=true` or `auto=false` to opt in or out of auto-selection. With `--replace`, changes a saved one and keeps the fields you do not set. |
| `hmz machine check DRIVER NAME` | Has the machine's driver check it and prints what it has. Exits with status 1 if it did not answer. |
| `hmz machine discover DRIVER [--source PATH]` | Lists the machines a driver finds set up already, such as the hosts of your SSH config. |
| `hmz machine import DRIVER [NAME...]` | Saves what `discover` lists, each one or those named. With `--update`, refreshes ones imported before. Says which it leaves out, and why. |
| `hmz machine rm DRIVER NAME` | Removes a machine. |

Each value is read by the type the driver's schema gives its field. Repeat a field for each item of a list (`gpus=0 gpus=1`), and write `FIELD=KEY=VALUE` for a mapping (`options=Compression=yes`). `workdir` and `fallback` are every runtime's own. See the [CLI reference](../reference/cli.md#hmz-machine).

### Env drivers

Each driver, such as `docker` or `ssh`, is an env driver package: a folder whose `hmz.toml`
says `type = "env-driver"`. Humanize ships its own (`hmz driver env list` shows `ssh` as
`builtin`; it also reads the hosts `hmz machine discover ssh` lists from your SSH config, and checks
an SSH host), and you can add others, such as one for a cloud sandbox service:

```sh
hmz driver env list
hmz driver env install ./e2b-driver
hmz driver env install @team/e2b
hmz driver env rm e2b
```

`hmz driver env list` shows Humanize's own as `builtin`; `docker` is one of them. For the
same id, a user driver takes precedence over a flowverse driver, then a built-in. Project
sources are listed as skipped. Run `hmz driver env install ./.hmz/envdrivers/ID` before
asking for a schema or adding a runtime. Reinstall after editing the source. `hmz driver env install` also installs the
Python packages the driver depends on, with `uv`, or with `pip` without it. See
[env-driver](../reference/hmz-toml.md#env-driver) and the
[CLI reference](../reference/cli.md#hmz-driver-env).

## Fall back to another runtime

List backup runtimes in **Falls back to** using `DRIVER:NAME` entries such as `ssh:build-1`. Humanize tries the list in order if the primary runtime is unreachable, lacks the work directory, hits its container, task, or job limit, lacks requested role resources, or exceeds **Max wait** in Slurm.

The run output shows which runtime took the work:

![hmz run names gpu-box, which does not answer; the run says it is using ssh:build-1 and the agent finishes the task there](/shots/user-runtimes-exec.svg)

- Humanize uses the fallback runtime's saved **Workdir**, or the path you gave if none is saved.
- Fallbacks do not chain; a fallback runtime ignores its own **Falls back to** list.
- If all runtimes fail, the error lists each runtime and why it refused.
- Only saved runtimes fall back. Unsaved bracketed hosts and unnamed `docker/…` targets do not.

## Where the agent's CLI runs

The project stays on the target `Env`'s machine, and the agent's commands normally run there too. Where the
agent's CLI process, its harness, runs is the flow's choice for each session via `harness_env: Env | None`
(`None` for Auto, the turn's target `Env` to force running on the target, or another `Env` to force running
there), not a setting of the machine. See [Where the harness runs](../builder/turns.md#where-the-harness-runs).

Unless the flow chooses, and in every chat:

| The CLI runs | When | Needs |
| --- | --- | --- |
| On the runtime's machine | The CLI is installed there, and the turn can be held there: the machine can fence the role's permission, and the turn has no hook that gates tools, does not carry on a kept session, is not one of DeepSeek Harness, Kimi Code, MiniMax Code or Qwen Code, which Humanize runs only on this machine, and is not a flow's turn of Oh My Pi, Grok Build or MiMo Code, whose memory Humanize keeps out only on this machine. | The CLI signed in there, or a named account sent when the CLI starts. |
| On this machine | Otherwise. Humanize runs its own CLI with your local sign-in, while the runtime handles its file reads and commands. | Linux on this machine. |

So a CLI missing on the runtime does not fail the turn: the CLI runs on this machine instead, except on a Mac (see [Good to know](#good-to-know)). A flow can also ask for the CLI installed on the runtime, or for Humanize's CLI on another machine; such a turn fails rather than moving elsewhere. DeepSeek Harness, Kimi Code, MiniMax Code and Qwen Code can be asked for on neither.

When the CLI runs on this machine for work on a runtime, Humanize keeps a local copy of the project at the same path on this machine. That local path must be empty, missing, or an earlier copy from the same host.

The path may also hold the project itself: your home directory is on a network file system both machines mount, or the runtime is this machine. Humanize then never makes the copy there. It keeps it under `${XDG_STATE_HOME:-~/.local/state}/hmz/envs/mirrors/` and removes it when the run closes its environment. It looks at both directories before a turn to tell, without writing to either, and also keeps the copy there when it cannot tell, such as when the path is on SSHFS, SMB or another FUSE file system. The CLI then works in a directory named for that run, so a CLI that can only continue a conversation in the directory it began in cannot continue one from an earlier run. A working directory that holds Humanize's own state, such as that home directory itself, is refused instead: install the CLI on the runtime to work in it.

Humanize reads and updates the local copy beneath its root. If a mirror lookup would leave the copy through a link, the call fails with `EXDEV` and Humanize sends no filesystem request through that link. The link itself can still be inspected, renamed, or removed. No-follow time and mode changes on a symbolic link run locally. Creating a hard link to the symbolic link itself returns `EOPNOTSUPP`.

The kernel resolves the CLI's own file calls with the CLI's permissions and any configured fence. Do not change the local copy from outside the session while a turn runs.

On the runtime, Humanize carries out the agent's file requests beneath the project directory, which it holds open while the session runs. A request whose path a link would lead outside the project fails with `EXDEV`, and nothing is done outside it; a link with an absolute target counts as inside only when it names the project by the path the runtime was given for it. A mode change, a time change, or a hard link whose path ends at a symbolic link on the runtime fails with `EOPNOTSUPP`.

### What the CLI has in each place

| | The CLI installed on the runtime | Humanize's CLI on this machine |
| --- | --- | --- |
| Your skills and the CLI's settings, MCP servers included | Normally those of the user who runs the CLI on the runtime | Normally those of the user who runs the CLI on this machine |
| The flow's skills | Copied into a temporary home, except for `agy`, `devin`, `dsh`, `opencode`, `mimo` and added ACP CLIs, which run without them | Usually linked beside yours; `opencode` and `mimo` get their paths in configuration, `dsh` a copy of its own, and `devin` and added ACP CLIs none |
| Programs the CLI starts: the agent's commands, stdio MCP servers, command hooks, skill scripts | On the runtime | Usually on the runtime, with the exceptions below |

On this machine, an `agy` account that names its own app data directory runs without the flow's
skills, and `devin` normally gets a configuration of Humanize's that turns off its imports from
other tools, so skills under `~/.codex/skills/` and MCP servers in `~/.claude.json` can be left
out.

Humanize does not copy your personal skill folders or the CLI's settings files to the runtime;
only a named account's files can go there, as described below. To give a CLI installed on the
runtime your skills and MCP configuration, set them up for the user who runs it there or
include them in the container image, and keep those copies up to date yourself. Settings passed
in environment variables, such as `OPENCODE_CONFIG_CONTENT`, can still cross to the runtime.

For Humanize's CLI on this machine, the CLI and its launcher stay here, and so do Humanize's
own helpers for the flow's tools and hooks. Any other program the CLI starts runs on the
runtime, unless Humanize recognizes its path: an interpreter or program of the CLI's install,
or a program under some of the CLI's folders, such as `~/.claude/` for Claude Code. So
`node server.js` runs here when the CLI starts it directly with a Node that Humanize
recognizes, such as the one an npm-installed CLI runs on, and on the runtime when a shell there
runs it. Make sure a program and what it needs are available where it runs. A network MCP
server runs wherever it is hosted, and the CLI normally connects to it from its own machine,
which must be able to reach it.

In both places, a [named account](accounts.md) can supply the CLI's sign-in; a profile or
file that one of its variables names must be available where the CLI runs. On this machine,
Humanize redirects each of the CLI's usual credential paths to the account's copy of that file,
and the CLI finds no file there when the account has no copy. For a CLI installed on the
runtime, Humanize sends only those of the account's folders that the CLI can be pointed at
there, and refuses the turn when the account keeps credential files, has no such folder and
sets no variables. For an account that keeps a file under `~/.config`, such as a Cursor account
made by its own sign-in on Linux, the CLI there and the commands it starts run with
`XDG_CONFIG_HOME` set to a folder holding only the account's files, so programs that follow
that variable miss the runtime user's own settings under `~/.config`.

Claude Code normally keeps the MCP servers you add for yourself in `.claude.json`, one of the
credential files an [account keeps copies of](../reference/files.md#account-directory). On this
machine, the CLI then normally reads the account's copy, so the servers in your own file are
missing unless the account's copy has them too. Humanize never sends the account's copy of
`~/.claude.json` to the runtime. When it sends the account's Claude Code folder, Claude Code
there reads only the `.claude.json` in that folder, or none if the folder has none, and never
the runtime user's. When it sends no such folder, as for an account that only sets an API key,
Claude Code uses the runtime user's own file.

Humanize's CLI on another machine, which only a flow can ask for, runs with the settings and
skills of the user who runs it there, and the programs it starts follow the rules above with
that machine in place of this one. See
[Where the harness runs](../builder/turns.md#where-the-harness-runs).

## What crosses to the runtime

- **Environment variables.** Commands on the runtime inherit your local environment variables on top of the runtime's own, excluding machine-specific variables (`HOME`, `PATH`, `USER`, `SHELL`, `PWD`, `TMPDIR`, `DISPLAY`, and similar) and variables starting with `HUMANIZE_`, `SSH_`, `LD_`, `DYLD_`, or `XDG_`.
- **Credentials.** When the CLI installed on the runtime runs under a named account, Humanize
  passes it the account's variables, with the exclusions above, and copies to the runtime only
  the account's credential folders that the CLI can be pointed at there. The copies stay there
  while the CLI runs, which with some CLIs, such as Codex, can span several turns, and Humanize
  tries to remove them when the CLI exits. It normally sends a self-refreshing login to only
  one running CLI at a time.
- **Credentials that are not carried.** Some credential files cannot be carried to the runtime: Humanize does not carry Cursor's `~/.cursor/auth.json`, where Cursor keeps its sign-in on macOS, but carries the one Cursor keeps on Linux under the configuration directory, which is `~/.config` unless `XDG_CONFIG_HOME` moves it. For an account that sets no variables, Humanize refuses a turn of the CLI installed on the runtime, without starting the CLI, when the account keeps a credential file Humanize cannot carry to the runtime, or when it has files and none of them can be carried. Where the CLI on the runtime reads its key from the environment, use an account made with the `key` sign-in method, or another sign-in method that takes a key, instead.
- **`cursor-agent` login accounts.** On macOS runtimes, and on runtimes whose `cursor-agent` is Grok Build's, the copied files of an account made with the `login` sign-in method may not provide that account's sign-in. For the `cursor-agent` installed there, use an account made with the `key` sign-in method instead, if that `cursor-agent` reads `CURSOR_API_KEY`.
- **Permissions.** The runtime enforces the same agent permissions as your local machine. See [The sandbox](sandbox.md).
- **Project settings.** When the CLI runs on a different machine from the work, Humanize refuses the session if [project settings](sandbox.md#project-settings-on-a-different-machine) such as Claude Code hooks of any type would act on the CLI's machine.

## Clean up after a killed run

When a run closes its environment, Humanize removes the container, swarm service, Apple container, or Slurm job it started. If a run is killed outright, those resources and any local mirror kept under `hmz/envs/mirrors/` stay behind. Start another run on this machine on the same `docker`, `swarm`, `apple-container`, or `slurm` runtime to remove the container, service, or job automatically. On a `slurm` runtime that also removes the local mirror. On the others the mirror stays if it holds any file: delete its directory under `${XDG_STATE_HOME:-~/.local/state}/hmz/envs/mirrors/` once no epic or chat is active.

Humanize checks its labels (`humanize=<uid>`, `humanize.host`, `humanize.pid`) and removes only resources that you started on this host from a process that is no longer running. It never removes resources for another user or host, or a running container named in **Container** on a Docker runtime.

To clear leftovers by hand when you plan no further runs, stop your active epics and chats first so you do not remove live resources, then run:

```sh
docker rm -f $(docker ps -aq --filter label=humanize=$(id -u))
docker service rm $(docker service ls -q --filter label=humanize=$(id -u))
container delete --force ID
scancel JOB
```

Find Apple container IDs with `container list --all` and your `humanize-…` Slurm jobs with `squeue --me`.

## Good to know

- SSH runtimes require passwordless login (`ssh -o BatchMode=yes HOST true` must succeed) and a Linux or macOS host.
- Containers that Humanize starts are named `humanize-` followed by the runtime, the role, and eight characters.
- Swarm work directories must exist at the same path on every node. Slurm work directories must sit on a shared filesystem at the same path locally and on every node.
- Apple containers do not support GPUs and refuse roles that request one.
- On a Mac, the CLI cannot run on this machine for work on a runtime, because its local copy of the project needs Linux: install the CLI on the runtime. For an Apple container, use an image with the CLI installed. DeepSeek Harness, Kimi Code, MiniMax Code and Qwen Code run only on this machine, so on a Mac they cannot work on a runtime at all: use another CLI there.
- Every container, swarm task and Apple container Humanize starts gets the `SYS_PTRACE` capability, so that a fence can cut the network inside it. See [The sandbox](sandbox.md).
- In the app, **Falls back to** edits the list a row at a time: **Add** offers every other saved runtime of any driver as `DRIVER:NAME`, and each row has **Move down** and **Remove**. To name a runtime that is not saved yet, use the terminal's `Falls back to` row or `settings.toml`.
- Runtimes with invalid `settings.toml` entries are hidden from lists and rejected by `-e`.
- For a full walkthrough, see [Run the work on a server or in a container](../tutorials/work-on-a-server.md).
- For preset Dockerfiles (Blender, ComfyUI, and FFmpeg), GPU/CPU fallback configs, and host resource checks, see [Heavy workload containers](containers.md).
