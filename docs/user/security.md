---
title: Security
description: Know what an agent may touch, where your credentials are kept, which machines reach your daemon, and what Humanize reports about itself.
---

# Security

Agents in Humanize act without asking for approval. Permissions limit what an agent can touch, the sandbox enforces those limits, and named secrets control which other machines reach your daemon.

![A permission sets a fence around the coding agent; by default it writes the work folder, reads the rest of the machine and reaches the network](/diagrams/user-security-1.svg)

## What an agent may do

One of three permission presets limits each agent, in chats and in flows.

| In the app | Name in a flow | The agent may |
| --- | --- | --- |
| **Read only** | `read-only` | read files and run commands, and change no file |
| **Edit this folder** | `workspace-write` | change files in its work folder only, and read the rest. The default |
| **Full access** | `danger-full-access` | change files anywhere on the machine |

Chats always have network access. A flow sets the permission for each of its roles, and can turn the network off or add rules for single paths. You do not pick permissions when starting an epic, so check the flow first. See [Permissions](permissions.md).

### In the app

Click the permission chip under the message box and pick a preset. The new preset applies on the next turn.

![The permission chip under the message box opens a menu of three presets, and Read only is picked](/shots/user-security-permission.svg)

A chat started in the terminal or with `hmz chat` begins with **Edit this folder** too; [Permissions](permissions.md) says how to change it there.

## The sandbox

The operating system enforces the permission outside the agent across its entire process and every command it runs, using Seatbelt on macOS and Landlock or bubblewrap on Linux. If the machine cannot enforce a permission, Humanize refuses to start the session rather than run the agent with wider access. Under Landlock, the permission holds what files contain, not their metadata, such as their mode or times: see [What the fence holds](sandbox.md#what-the-fence-holds).

When a flow turns the network off, the agent can reach only the hosts for its model and sign-in.

Work on a server or in a container is fenced the same way on the machine where the commands run. See [The sandbox](sandbox.md) for details and settings.

## Memory across sessions

In both chats and flows, Humanize keeps the memory each coding agent keeps across sessions off by default, so a fresh session shares nothing with the last but the work: Claude Code's auto memory, Codex's memories, Grok Build's memory, Qwen Code's auto-memory and its global `QWEN.md`, Antigravity's memory, Oh My Pi's memory backends, MiniMax Code's memory and MiMo Code's memory. A turn neither reads that memory nor writes it, and turns of one run leave none of it to each other.

A flow role can opt into cross-session memory by declaring `MemoryAgentMixin` (supported by `claude`, `codex`, `grok`, and `qwen`). Opt-in memory is strictly scoped to the run and role so it never reads or writes your global home (`~/.claude`, `~/.codex/memories/`, `~/.grok/memory-v2/`, `~/.qwen/`).

Where Humanize cannot keep cross-session memory off, the session fails rather than run with it, and the error says what to change:

- **A setting that outranks Humanize**: a session in a chat or flow fails while an administrator's requirements file or managed config pins a CLI's memory on, until that setting is removed or set to the value the error names.
- **The CLI on another machine**: a session of Qwen Code, MiniMax Code, Oh My Pi, Grok Build or MiMo Code (or any role using `MemoryAgentMixin`) fails if the flow asks for the runtime's own CLI or for Humanize's CLI on another machine, since memory isolation runs on this machine; leave `harness_env` unset or pass an environment on this machine.
- **MiMo Code without sessions kept in the run**: a MiMo Code turn fails where Humanize keeps no sessions with the run, because its memory is kept beside them: on a Mac, in a Linux container that forbids tracing, or with `sessions_in_epic = false`; it runs on a Linux machine where Humanize can supervise the CLI, with `sessions_in_epic` on.
- **MiMo Code with `MIMOCODE_HOME`**: a MiMo Code turn fails while `MIMOCODE_HOME` moves its directories away from where Humanize keeps its sessions, until it is unset for the run.

Humanize turns off no memory that a vendor keeps on its servers, nor any of a CLI added over ACP: turn those off in the vendor's account or the CLI's own settings.

## Credentials

- **Accounts.** An account is a named set of credentials for one coding agent, stored under `~/.local/share/hmz/providers/`. Humanize never displays saved values; the app and terminal list only the variable names an account sets. A turn running under an account ignores any other credentials for that agent in your environment. See [Accounts](accounts.md).
- **Your agent's own settings.** An agent that rewrites its settings while it runs, or that Humanize adds settings to, starts in a settings directory of its own. The settings files there are copies, and Humanize drops the agent's changes to them when the process stops. The agent still uses your own sign-in and sessions.
- **Remote machines.** When an agent runs on another machine under an account, Humanize places the account's credentials there for the turn and removes them afterward.
- **Archives and backups.** Humanize scrubs every exported `.hmzepic` archive and every backup. It replaces every secret it finds with `[redacted]`, including account values, vendor keys, web and bearer tokens, URL credentials, and any field named as a token, key, secret, or password. It keeps your prompts and the agents' output. See [Export and import a run](export.md) and [Back up to git](backups.md).

## Other machines

The app, terminal, and command line on your local machine reach the daemon directly and are trusted, as are connections over SSH and WSL. `hmz-web` listens only on the local machine and admits only a browser that opens the printed address.

Every other machine reaches the daemon over `tcp` or `p2p`, and needs a secret of that daemon. You make a secret on the daemon's machine, give it a name, and type it into the other machine once. The secret is 20 random bytes, shown as eight groups of four letters and digits, such as `abcd-efgh-ijkl-mnop-qrst-uvwx-yz23-4567`. Humanize shows it only when it makes it. The connection is TLS 1.3 with a key derived from the secret, so a machine without the secret can neither read the traffic nor reach the daemon, and there are no certificates to manage.

The daemon listens on `tcp` and `p2p` only while it has at least one secret. A connection that holds no secret it knows ends with `<name> did not accept this secret.`

Make one secret for each machine or browser, so you can cut one off without the others:

- **Rotate** a secret that may have leaked: the old one stops working, its sessions close, and you type the new one into the machine.
- **Revoke** a secret to cut its machine off: its sessions close, and it cannot reconnect.

Either cuts the connection. Neither undoes what was done with the secret. If somebody else may have used it, rotate every secret, change the credentials of your accounts, and look for what may have been left behind, such as in `~/.ssh/authorized_keys`.

A secret gives whoever holds it your access to this machine. They can start agents and flows, run commands, read and change every file you can, use your accounts and install packages, all as the daemon's user. Give one only to a machine and a person you would let log in as you.

Two things are kept back: a machine with a secret cannot list, make, rotate or revoke secrets, and cannot open a terminal in an environment unless you set `envs.paired_terminals` to `true` in `settings.toml`. They guard against a slip, not against somebody who means harm, who can reach the same ends by an agent, a flow or a file.

Secrets are made, rotated and revoked only from a trusted connection: the app, terminal or command line on the daemon's machine, or over SSH or WSL. See [Connect to other machines](daemons.md) to add a machine.

### In the app

1. Open **Settings**, then **Daemons**.
2. Find **Secrets** under Local.
3. Click **Generate**, name the secret, and copy it before you close the window. Click **Rotate** or **Revoke** next to a secret to change it.

### In the terminal

1. Type `/settings`, open **Daemons**, and press <kbd>enter</kbd> on Local.
2. Choose `Secrets` to list them, and generate, rotate or revoke one.

### From the command line

```sh
hmz secret create laptop
hmz secret list
hmz secret rotate laptop
hmz secret revoke laptop
```

## Error reports

Humanize sends failure reports to its developers only if you opt in.

A report includes the error and its location in Humanize, the flow and what each agent was set to run, installed coding agents, account names, active skill names, that a run went five minutes without progress, and versions. It never includes your input, agent output, files, paths outside Humanize, keys, tokens, or credentials. See [Report a problem](reporting.md).

### In the app

Open **Settings**, then **General**, and set **Error reports** to **On** or **Off**, and click **Save**.

![The General page of Settings, with Error reports not set](/shots/user-security-reports.svg)

### In the terminal

`hmz` prompts you once on first start. To change your choice later, type `/settings general`, switch **Error reports**, and save when you leave. Select **What is sent** to view both lists.

![The General settings page in the terminal, with What is sent opened and both lists shown below](/shots/user-security-terminal.svg)

### From the command line

`hmz run`, the daemon, and `hmz-web` never prompt you. Set `enable_sentry` to `true` or `false` in [settings.toml](../reference/settings.md) to configure reporting without the prompt.

## Settings

Configure these keys in `settings.toml`. See [settings.toml](../reference/settings.md).

| Key | What it does |
| --- | --- |
| `sandbox.backend` | On Linux, which sandbox to use: `auto`, `landlock` or `bwrap` |
| `sandbox.native` | Lets Codex's own sandbox hold its permission instead |
| `envs.paired_terminals` | Lets machines that reach the daemon with a secret open terminals. Off by default |
| `listen` | Where the daemon listens for other machines: `tcp://addr:port` and `p2p`. Nothing by default |
| `enable_sentry` | Your answer about error reports |

## Good to know

- Humanize runs git outside the sandbox to fetch the flows you name by an id, the catalogue and the env drivers you name, and to back up and download epics. A local repository that a sandboxed agent could write can make that git run commands: cloning it with a git that lacks the fix for CVE-2024-32004 (2.45.1, and the maintenance releases back to 2.39.4) can run commands the repository names, and pushing a backup to it runs its hooks. Keep git up to date, and never name a repository that a sandboxed agent can write as the source of an env driver, as a backup target or a target you download from, or as the place an `insteadOf` of yours sends a flow's id to. An up-to-date git does not make such a repository safe to use.
- A flow named by an id, such as `github.com/humanfia/basic-flows/goal`, is fetched by git over `https` on the machine its epic runs on, into `~/.cache/hmz/flows/` there (`$XDG_CACHE_HOME/hmz/flows/`), one directory for each commit. That git runs no hook and no filter, fetches no submodule, reads no setting of the repository's own and asks for no password. It signs in as your own git on that machine does for that host, and to no other host: a GitHub token goes to GitHub alone. No sign-in, token or git setting of the daemon's machine is sent to another. Nothing a run does may write a checkout there, and one whose files were changed is fetched again before anything of it runs.
- An id is the author's code, whatever catalogue lists it. The first time a repository is used on a machine, Humanize says so, and that its code runs there as you, outside the sandbox; every time, it says which commit it used. Pin a version, `@v1.2.0` or a whole commit, to run the same code each time. Being listed in a catalogue is no review.
- Looking at a flow reads its `hmz.toml` alone: listing the catalogue, and showing a flow you picked or typed in the app or the terminal, fetch nothing and run nothing. Loading a flow to see its roles and params, checking an epic of it (`hmz flow show`, `hmz flow check`, or the button that loads it) and starting one run its code, and for an id fetch it first. A flow named by an id may name a set-up command, which runs once for each commit on the machine that fetched it, before its code first runs there; a flow named by a path runs none.
- Humanize's daemon, its flow runners and `coganchor` drop the empty and relative entries of their `PATH` as they start. Unless it runs as root, `coganchor` runs `bwrap` only where your user can neither write nor own it, nor any directory above it; the other programs Humanize runs outside the sandbox, such as `git`, come from the directories its `PATH` lists, and an agent's CLI also from `~/.local/bin` where `PATH` does not name it. Keep directories a sandboxed agent can write off the `PATH` Humanize runs with, and do not let one write `~/.local/bin`.
- Flows, env drivers and harness drivers are programs that run as your user, outside the sandbox. Each runs in a process of its own, so that one that crashes does not take the daemon with it. That is no limit on what it may do: it can read and change every file you can, and reach the network. The sandbox holds coding agents, not packages.
- Installing or updating a package can run code before you ever use it: a package may name a set-up command, and the Python packages a driver depends on may be built as they are installed. Install only packages you trust.
- A flow named by a path is read from that path each time it is loaded. A checkout, or an agent with write access to the folder it is in, can change it. Review the code before loading, checking or running a flow by a path, and keep the flows you run out of the folders your agents write. An epic that is resumed says which flow named by a path has changed files since its last call.
- **Full access** imposes no file limits. Use it only when you accept the risk of losing files on the machine.
- The sandbox does not block access to Unix sockets such as Docker's, or to Mach services on macOS.
- When the CLI and its workspace are on different machines, Humanize refuses the session if [project settings](sandbox.md#project-settings-on-a-different-machine) such as HTTP hooks would act on the CLI's machine.
- [Ai-chan](ai-chan.md) stays within the scope you assign her and cannot reach the daemon outside it.
- The daemon keeps its secrets in `secrets.json` in its data directory, readable by you alone. Anyone who can read that file can reach the daemon.
- A machine with a secret runs all actions as the daemon's operating system user.
