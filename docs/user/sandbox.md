---
title: The sandbox
description: Know how Humanize holds an agent to its permission, see a refusal, and choose what enforces it on your machine.
---

# The sandbox

Agents never ask for approval. Instead, the sandbox enforces the agent's [permission](permissions.md) by putting an operating system fence around the agent and every command it runs.

![The fence surrounds the agent CLI and the commands it runs: it writes the workdir, reads other files, can neither read nor write denied paths, and reaches the network through one proxy that passes the model's host and refuses other hosts](/diagrams/user-sandbox-1.svg)

*The fence with the default permission and the network cut.*

## What the fence holds

Humanize normally fences restricted agents in both chats and flows. **Full access** with the network on and no restrictions runs without a fence. You can also opt into [Codex's own sandbox](#let-codex-use-its-own-sandbox).

- The fence holds the agent CLI and its entire process tree, including any scripts the agent writes and runs. The machine's cog, the one process that starts every agent turn on it, puts up each turn's own fence around that turn's CLI and stays outside them all, serving each fence's one proxy out where the network is cut. When the CLI runs as a named account on Linux, the cog also answers that turn's credential paths, and whatever the CLI left running when it exits, even in a session of its own, ends with the turn.
- For each path, the permission allows reading and writing, reading alone or neither. Landlock protects file contents and directory entries. Wherever your user account has permission, a process can still read metadata such as size and times, and change the mode, owner, times and extended attributes (`chmod`, `chown`, `utime`, `setxattr`), even on read-only or denied paths. Bubblewrap blocks these changes to the underlying files.
- Each machine excludes its own Humanize data, settings, cache and machine directories, old Humanize home, prompt history, saved LiteLLM conversations and mirror records from broader grants. This includes the daemon's `secrets.json`, the saved secrets in `settings.toml` and the web sign-in page `web-<port>.html`. The CLI gets access to the selected sign-in and the paths needed for this session. The default fence still lets the agent read other CLIs' homes and the rest of the filesystem your user can read.
- Each machine also excludes its crash stores from broader grants: the core dumps that `systemd-coredump`, apport and ABRT keep (`/var/lib/systemd/coredump`, `/var/lib/apport/coredump`, `/var/crash`, `/var/spool/abrt`), the system journal (`/var/log/journal`, `/run/log/journal`) and macOS's `/cores`, each where it exists and your user can enter it. A fence that holds anything never grants these directories, whatever its path rules say, and Humanize refuses a fence whose scratch directory would overlap one. Unlike Humanize's stores, a crash store refuses no rule and withdraws no write grant that contains it.
- Humanize judges each grant and carve-out where its symbolic links lead, because that is where the fence applies it. It refuses a grant of a private store itself, a grant that leads to one and a grant that leads into one from outside it. A deeper grant named inside a store can open a path inside it. A read-only rule on a symbolic link inside a writable grant applies to the link's target too, and grants no access by itself. A path the fence reads for the agent, such as a flow's skill or a CLI's configuration file, is read where it leads only through symbolic links no fenced program could have made. A link in a directory the agent's fence writes, a temporary directory or its scratch directory, or anywhere beneath one, is not followed, unless one of the fence's carve-outs or one of Humanize's private stores, as it is named or where it leads through its first link, lies deeper on the way to the link than every such directory (the deeper decides, and at the same depth the write), the link is the first on the way to one of Humanize's private stores as the store is named, such as a home's `.local` kept on another disk, the fence keeps that link read-only, or your user may not change the directory the link is in. Humanize grants no read of a path that leads through such a link: the agent reads it only where its permission reads what the link leads to. On a Mac, every path of a fence, whether a path rule, a grant, a carve-out, one of Humanize's stores or a kept link, is held by every name the volume gives it: in another letter case where the volume ignores case, in either Unicode normalization, and by way of `/System/Volumes/Data`. Of two rules of one path, said either way, the later decides. Humanize refuses, naming the path, a fence that keeps the agent from a path this Mac cannot resolve to a name, such as a number under `/.vol` that leads to nothing, or from a path that is not there yet and has a name with too many spellings to write out, whether that path is a carve-out, one of Humanize's stores or a path rule that gives no access. Humanize reaches the skills and sign-ins it carries to another machine for a CLI installed there the same way, as that agent's fence on this machine reads them, the writes its rules ask for there included: such a skill is not carried, and the turn runs without it, and such a sign-in fails the turn. A `dsh` agent's flow skill is copied for it only where its fence reads the skill, and of what is in it only what the fence lets the agent read, a link in it as a link. Check the workdir and any extra path rules you give a role, including links an agent could have left in a directory it could write.
- Humanize also reads and writes a few files for an agent outside its fence: the copies a CLI process's configuration home is built with, what a harness driver merges into it from the CLI's own state, and what is written back from it; the copies of a conversation that a flow keeps, that a fork of a kept conversation brings back, and that Claude Code needs to carry a conversation on in another directory; and the files an [agent added over ACP](gateways.md#add-a-cli-that-speaks-acp) asks it to read or write. It judges each path by the agent's fence where its symbolic links lead, and each grant of that fence where it leads through no link a fenced program could have made. Of those conversation copies, and of a session [continued in a chat](harness-sessions.md#continue-in-chat), Humanize copies only the regular files it reaches through no link where the CLI keeps them: a link among them is never copied. A copy a flow keeps is written only inside the directory made for it; a fork brings back only what lies inside where the conversation was kept, and refuses one kept at a symbolic link; and a session continued in a chat is read only from inside the CLI's home. MiniMax Code's state is taken into its home the same way: a migration record or the session a turn carries on that is a link is copied from where it leads only where the fence lets the agent read it, or the turn fails; its sessions directory, or a day, month or year of it, that is a link is left out, with the sessions under it; and its database directory, where it is missing, is made only where the fence lets the agent write. Under a permission that writes everything, as bubblewrap and Seatbelt hold it, these copies, and MiniMax Code turns whose state is kept with a run's sessions, are refused where Humanize's own data or state directory is reached through a symbolic link, such as a home or its `.local` kept on another disk. For a CLI installed on another machine, it does this there inside the CLI's own fence, and also reads back the sign-in files a turn carried there and packs what it brings back inside that fence. A file there that the fence keeps the CLI from writing is not written back, and Humanize logs it: one in a CLI home that the other machine's own environment moves outside the state the fence grants, among them. Building such a home fails the turn where it must make a missing directory there, and, under Landlock or Seatbelt, where it must copy a file through a link to where the fence keeps the CLI from reading. If a path reaches one of Humanize's stores under another name, such as in a different case on a Mac's volume, Humanize judges it as that store. This covers each store that exists when Humanize judges the path and that the judging Humanize process can locate. Through a hard link, it covers only the store files Humanize names one by one, such as `secrets.json` and `settings.toml`.
- Humanize reads a session's logs for its traces, transcripts and spending, and puts them in an [export](export.md), only as regular files it reaches through no link below the CLI's home or the run's directory of sessions, as that directory's own links lead: an agent's fence may write there, and a link it left is never followed. A session database is checked this way just before it is opened by its name. An epic from before Humanize kept sessions holds a link per log, which is followed only to a file inside the epic or, for an epic of this machine's, inside the CLI's home.
- The agent can always read files needed to start programs (system programs, libraries, certificates). It can write its own state, sessions, devices and private scratch directory (`TMPDIR`). A [named account](accounts.md#what-a-turn-can-change) grants access to its sign-in files for the turn.
- On Linux, the pseudo-terminals the agent can open are its fence's own, such as those `script`, `expect`, `tmux` or a CLI's terminal commands open: a `devpts` instance of the fence's own. On macOS, a Seatbelt fence denies `/dev/ttysNNN`, `/dev/ptmx`, and legacy BSD pty devices (`/dev/pty*`, `/dev/tty*`) so a fenced program cannot open your other terminals or allocate new sub-ptys; it keeps access only to its own inherited `/dev/ttysNNN` (if started on one), unless the fence grants `/dev` itself or writes `/`. The terminal the CLI was started on it holds already, and on Linux, where that is a pseudo-terminal on its standard input, output or error, it can open it again through `/dev/stdin`, `/dev/stdout`, `/dev/stderr` and `/proc/self/fd`. On Linux a fence that grants `/dev` itself, or writes `/` and keeps that write, keeps the machine's `/dev`: Landlock withdraws a write of `/` to protect a store beneath it, and then takes the machine's pseudo-terminals out as for any other fence. A `devpts` mounted after launch can reach any fence on Linux.
- The agent can read its CLI's own program and never write it: the program, the links that lead to it, the folder it was installed in and the versions its installer keeps, such as Claude Code's, Codex's or cursor-agent's, stay read-only even inside the CLI's state, unless a path rule grants them. The agent can neither write them nor replace them with a file renamed over them. So the CLI cannot update itself during the turn. A command left on your `PATH` by an install you removed, which still leads into the CLI's state, is not held: a fenced turn can put a program where it leads, and that command then runs it. Remove such a command with the install. Under Landlock, the directory holding them takes no new entries during the turn (see [How exclusions affect directories](#how-exclusions-affect-directories)). Bubblewrap cannot hold a link among them inside the CLI's state, such as the `cli/current` link Devin's installer updates itself through: a pinned `bwrap` refuses such a fence, and `auto` uses Landlock for it where Landlock can hold it.
- A writable workdir also grants writes to `/tmp`, `/var/tmp` and the original `TMPDIR`, subject to [Landlock's limits](#how-exclusions-affect-directories).
- Humanize never runs an agent with wider access than its permission. If the machine cannot put the fence up, Humanize refuses the session before its first turn. Where every place an epic or chat can work is a directory of this machine, Humanize can tell before anything starts that no backend here could fence the agent at all, and then refuses the epic or chat itself: before any other environment is reached, any worktree made or any epic written down. That is an epic whose environments and pools are all of the `local` driver, with no fallback runtimes, and a chat in the workspace, a worktree or a `local` environment. A role is refused only where nothing here could hold it to its permission nor to any narrower one, wherever it works, and only for a coding agent that one of Humanize's own drivers runs. It is refused whether or not the flow would open a session of it. What depends on where a session works, such as a path it carves out or a directory the backend cannot mount, is still found as the session opens. The epic is refused as it starts, naming each role and why: `hmz flow check` does not ask what this machine can fence. When it passes, its `--json` says, in `holders`, what it can tell of each role and each route its turns can fall back to (a check refused for a role's own route carries the same in the refusal's data, which the SDK and the daemon's API return, and the command line does not print): `none` for a permission that holds nothing wherever the role works, `native` where the agent taking the turn runs nothing a fence could hold (a built-in harness whose turns work nowhere), `refused` where the CLI refuses the permission wherever it runs, `placement` where the role may work on another machine (unless every runtime there says its machines cannot fence), and `start` where this machine decides. For those two, the start may refuse the role already, and what remains is found as the session is placed and opens, or as its route is first used. Elsewhere the session is refused as it is placed, as it opens, or as its route is first used, except an agent every runtime of whose environments elsewhere says its machines cannot fence, which is refused before the epic where this machine cannot hold it either.

## See a refusal

A refused command fails with standard errors like `permission denied` or a failed connection. The agent reads the error and carries on.

### In the app

Open the agent's session and click a command to see its output. Here, a role with no network writes a file in its folder, and then the fence refuses `curl`.

![A session in the app: the command wrote NOTES.md, then curl printed CONNECT tunnel failed, response 403, and the agent reports that example.com was refused](/shots/user-sandbox-thread.svg)

### From the command line

Run `hmz run` to see the same turn printed in the terminal. This project flow has one role with no network.

![hmz run running the flow; the agent runs the command and answers that NOTES.md is written and example.com was refused](/shots/user-sandbox-exec.svg)

## What enforces it

| System | Backend | Needs |
| --- | --- | --- |
| macOS | Seatbelt | Humanize must not itself run inside another sandbox |
| Linux | Landlock, with seccomp | kernel 6.2 or later with Landlock enabled; kernel 6.7 or later to cut the network; kernel 6.12 or later to scope signals and abstract Unix sockets; unprivileged user namespaces for the fence's own pseudo-terminals |
| Linux | bubblewrap | bubblewrap 0.5.0 or later (0.2.0 or later for some fences, see the limits below), installed where your user can neither write nor own it, nor any directory above it, as a system package is (if Humanize runs as root, at `/usr/bin/bwrap`, `/usr/local/bin/bwrap` or `/bin/bwrap`), with permission to create a private PID namespace and mount a fresh `/proc`, plus a private network namespace to cut the network |

On Linux, `auto` normally uses Landlock. Humanize requires Landlock ABI 3 (Linux 6.2 or later) because earlier versions cannot prevent a process from truncating a read-only file. If Landlock cannot enforce the permission, `auto` uses bubblewrap where available and otherwise refuses the session, naming what each backend it tried lacks and why (see [What the refusal says is missing](troubleshooting.md#what-the-refusal-says-is-missing)).

Landlock gives the fence pseudo-terminals of its own by mounting a `devpts` in a user and mount namespace of the fence's own, mapping your own user and group, so files owned by other users show the overflow owner (`nobody`) inside, and the agent holds no capability. Inside that namespace the terminal the CLI was started on has no name: `ttyname` fails with ENODEV, so `tty` and `GPG_TTY=$(tty)` cannot name it. Changing a file's group to another of your groups fails with EINVAL, as `chgrp`, `install -g` or `rsync -a` on a group-shared tree do. Where the machine restricts unprivileged user namespaces, as recent Ubuntu releases do by default, `auto` uses bubblewrap where bubblewrap can put the fence up. On such a machine, where bubblewrap cannot put the fence up or `landlock` is pinned, the fence holds no pseudo-terminals: commands inside cannot open one, and Humanize says so once per session. Allow unprivileged user namespaces, or install bubblewrap as a system package is and, where `sandbox.backend` pins `landlock`, set it to `auto` or `bwrap`. The row on an ignored `bwrap` under [Sandbox refusals](troubleshooting.md#sandbox-refusals) says which installations of `bwrap` Humanize runs, also if it runs as root. A fence put up inside another Landlock fence keeps that fence's pseudo-terminals, none where it has none, and Humanize does not say so then.

Each bubblewrap fence gets a private PID namespace and a fresh `/proc` that shows only its own processes. If the machine blocks either, `auto` can use only Landlock and a pinned `bwrap` refuses the session.

**When a write the fence grants contains a protected store**, `auto` chooses bubblewrap if it can hold the fence. This includes the workdir, a rule granting `~`, a grant of `/` under fenced **Full access**, and a temporary directory that holds one. A network cut or a narrower path rule can fence **Full access**. When only Landlock can hold the fence or you pin `landlock`, Humanize names the lost writes and the stores responsible once per session. Start in a project subdirectory, narrow the rules or use bubblewrap. A temporary directory is the exception: see [How exclusions affect directories](#how-exclusions-affect-directories).

**When Landlock would take apart a write the rules did not ask for**, such as the CLI's own state around its program, and that directory holds more than what is kept, `auto` also chooses bubblewrap if it can hold the fence: Landlock would leave the directory unable to take new entries during the turn.

Landlock must list every directory above a protected store to grant the accessible entries around it. If it cannot, `auto` checks whether bubblewrap can hold this fence. A refusal names the directory and tells you whether bubblewrap was unavailable or failed to set up the fence. If you pinned Landlock, try bubblewrap.

### How exclusions affect directories

Landlock grants access to the existing siblings along the path to each exclusion. The agent can pass through the parent directories by name, and cannot create entries directly in them. Where an exclusion keeps a path out of reach, it also cannot list those parents or reach entries added directly to them after launch; where every exclusion beneath a parent only keeps a path read-only, it can list that parent and read what is added to it. This includes entries mounted on demand after launch, such as home directories on autofs. A sibling directory granted as a whole still includes new files inside it.

With the default locations, this can affect `/`, the directories leading to your home, `~`, `~/.config`, `~/.cache`, `~/.local`, `~/.local/share` and `~/.local/state`. Custom XDG locations move the affected paths. A CLI's own program kept inside its state affects that state directory too: for example `~/.codex` with Codex's standalone install, `~/.grok`, `~/.omp`, `~/.kimi-code`, `~/.local/share/claude` and `~/.local/share/cursor-agent`. Codex keeps its databases directly in `~/.codex`, so under Landlock it cannot record a turn's thread there, and a later Codex process cannot resume that thread. Landlock is used for this whenever bubblewrap cannot hold the fence, when you pin `landlock`, and always for Humanize's own CLI on this machine while the work is on another; Humanize then says so once per session, naming each such directory that holds more than what it keeps. Where the CLI itself runs on another machine, Humanize does not say so. Use bubblewrap where you can; otherwise a Codex installed with npm is not affected once the standalone install is gone: remove `~/.codex/packages` and the `codex` command it left on your `PATH`. The machine directory also affects its parent, usually `$XDG_RUNTIME_DIR` or the system temporary directory. The same applies to a custom `TMPDIR`. The crash stores affect the directories leading to them, such as `/var`, `/var/lib`, `/var/log`, `/run` and `/run/log`.

Landlock also takes the machine's `/dev/pts` out of every grant, with every other place a `devpts` is mounted at launch that your user can reach, such as a chroot's `/dev/pts`, unless the fence grants `/dev` itself, or writes `/` and keeps that write. A mount point whose metadata your user cannot read at launch, such as one beneath a directory you may not enter, stays in the grants. The agent cannot list `/dev`, and device nodes added to it after launch are out of its reach.

The fence hides Humanize's cache at `$XDG_CACHE_HOME/hmz` (normally `~/.cache/hmz`), including unpacked flows and driver dependencies. On a target the fence also protects a separate cache for a shipped `coganchor` if the target user owns it, nobody else can write it and it is neither `/` nor that user's home. A turn can still read that executable and any skills selected from an unpacked flow.

The fence hides the whole state directory, including `$XDG_STATE_HOME/hmz/envs` (normally `~/.local/state/hmz/envs`). An agent can use a clone, worktree or scratch directory there as its own workdir. Knowing another environment's path gives it no access to that environment.

**Landlock withdraws a write grant that contains a protected path**, or leads through a link to a directory that does, or holds a link or a directory on the way to one of Humanize's stores, such as a disk that a linked `~/.local` leads to. This also stops edits to existing entries that relied on that grant, and the session names each write lost and the store behind it, once. A shared temporary directory is different: a workspace-write turn would lose its `/tmp` write grant whenever your user already owns a machine directory at `/tmp/hmz-<uid>`, even if this instance uses `$XDG_RUNTIME_DIR/hmz`, and the same holds for `/var/tmp` and `$TMPDIR`. On `auto`, Humanize then uses bubblewrap where it can hold the fence, which keeps the rest of the directory writable. Where only Landlock can hold the fence, as for an agent CLI that runs here for work on another machine, Humanize refuses the turn and says why, rather than letting writes to `/tmp` fail. Set `XDG_RUNTIME_DIR` to the same private directory outside `/tmp` for every Humanize process on this machine and start them again. Where the build Humanize installed on a machine it works on remotely holds the fence, which may have to keep its machine directory in `/tmp` (as in a container), Humanize does not refuse the turn: it runs, and the session names the read-only directory and the store behind it, as for any other withdrawn write. A `tcp://` target's anchor, a `coganchor` you started there yourself, refuses the turn as this machine does. A `/tmp/hmz-<uid>` that a process which has since ended left behind can then be removed once no Humanize process uses it; the message gives the command. Seatbelt keeps the containing directory writable.

Seatbelt denies paths by name, even before they exist. Before a Seatbelt fence goes up, Humanize makes each of its stores that is missing where the fenced program could make it, and each missing directory on the way to it, such as `~/.cache` or `~/.local/state`, so that no fenced program can make one under a name of its own, such as another letter case on a Mac's volume. The profile holds every link and directory on the way to each store and each carve-out at its name, so that no fenced program can rename, remove or replace one, and it denies making anything where one of them is missing: a tool that keeps its files in such a directory, such as a missing `~/.cache` under a fence that writes it but not your home, fails until you make it. Bubblewrap masks entire store directories so newly created files stay hidden. Humanize may create missing directories privately for these mounts. Under either backend, Humanize makes missing legacy stores (`~/.hmz`, `$HUMANIZE_HOME` and old caches) only under writable grants, and only if your user owns or can write the nearest existing parent directory. If permissions or a read-only filesystem prevent making a store, Humanize skips it only if the fenced program cannot create it either. Otherwise Humanize refuses the fence and names the path. Landlock and bubblewrap skip missing legacy stores under read-only grants, so a store created later by another process may become readable.

Bubblewrap pins writable directories above a mask so the program cannot rename or remove them, including directories it writes through a link and those above Humanize's [shared ssh connections](../reference/files.md#other-temporary-files). It cannot pin a symbolic link. Under a writable grant, Humanize refuses a link on the way to a store if you own its parent directory or can write there. It also refuses a fence that could change or make a link or directory on the way to a store where bubblewrap neither masks nor pins it, such as one on a disk that a linked `~/.local` leads to and that no grant reaches. Even if you remove write permission from your home, its owner can restore it and replace a linked `~/.config`. Use a narrower write rule or Landlock where available. A system link is allowed when you neither own nor can write its parent. A path you carve out of a grant with a read-only or deny rule must already exist under bubblewrap.

Humanize refuses every fence while one of its stores is named with `..`, as in `XDG_CONFIG_HOME=~/l/../cfg`: a link before the `..` would lead the store elsewhere than its name says. Name such a directory without `..`.

The fence covers the active machine directory and other existing directories owned by your user at login and temporary locations. It skips a machine directory that is itself a link, which Humanize never uses, and directories belonging to others. Where `XDG_RUNTIME_DIR` is a link to a directory you own, the fence covers the machine directory where that leads, and holds the link as it holds any on the way to a store.

If a fallback machine directory is missing when a turn starts, the fence does not protect it during that turn. A later `hmz` may use it if it was created during the turn. On each machine where Humanize or its anchor runs, use the same `XDG_RUNTIME_DIR` for every invocation. Set it to the absolute path of an existing private directory you own.

On macOS the fence covers the app's `ai.humanfia.hmz` directories in `~/Library/Application Support`, `~/Library/WebKit` and `~/Library/Caches`. On Windows, the app's web view stores saved daemons and their secrets in `%LOCALAPPDATA%\ai.humanfia.hmz\EBWebView`. The app's `%APPDATA%\ai.humanfia.hmz\config.json` names the `hmz` it runs and holds no secrets. A fence inside WSL cannot locate either store. Other browsers' profiles and any unofficial Linux web view storage may expose saved daemon secrets if accessible.

Each bubblewrap fence also drops every capability, so the agent and the commands it runs hold
none, even when Humanize runs as root, as it does in some containers. If Humanize runs as root
and the machine keeps bubblewrap from dropping them, for example with a seccomp profile that
refuses `capset`, bubblewrap is unavailable, and a command refused there says
`bubblewrap did not drop the fence's capabilities`. Allow `capset` in that profile. For any
other user, bubblewrap does not start on such a machine at all.

## Cut the network

Give a role no network in a flow to restrict its connections (`network=False`, see [Skills and permissions](../builder/skills.md)). You cannot set this for a chat. The agent can then reach only its model and sign-in hosts, plus what its account points it at: a gateway endpoint, or the cloud hosts of an account on Bedrock, Vertex or Foundry. The fence refuses all other connections, including package indexes, web pages, and hosts named in commands.

- A local proxy passes only the allowed hosts, and `HTTPS_PROXY` inside the fence points to it. If your machine uses an upstream proxy, Humanize reaches the model through it.
- Humanize switches off the agent's built-in web search when its CLI supports it.
- On Linux, programs the agent runs can listen on loopback only. On macOS, they can listen on any address, but can still connect only to the proxy.
- Humanize refuses `cursor-agent` and `mcode` for roles with no network because their web search runs on vendor servers. Give the role another CLI.
- Any custom CLI you add must declare its `hosts`, or Humanize refuses it for roles with no network.

## Choose the backend on Linux

Set `sandbox.backend` in `~/.config/hmz/settings.toml` to pin a backend on Linux. You must edit this file by hand; the change applies from the next turn, with no restart.

```toml
[sandbox]
backend = "bwrap"
```

| Value | Meaning |
| --- | --- |
| `auto` | Prefer Landlock, unless bubblewrap is needed to hold the fence, preserve a write Landlock would withdraw or keep open to new entries a write no rule asks for, such as the CLI's own state, that holds more than what it keeps read-only, or the fence writes `/dev/pts` and Landlock cannot give it pseudo-terminals of its own: then bubblewrap where it can put the fence up, and Landlock otherwise where it can hold the fence. The default |
| `landlock` | Landlock only |
| `bwrap` | bubblewrap only |

If a pinned backend cannot start, it refuses the role instead of falling back. Unrecognized values act as `auto`. macOS ignores this setting.

## Let Codex use its own sandbox

You can let Codex enforce the permission with its own sandbox instead of the fence:

```toml
[sandbox]
native = ["codex"]
```

::: warning
When `sandbox.native` replaces the Humanize fence, the exclusions for stored accounts, daemon secrets, run records and Humanize's cache do not apply, and Codex's own program is not kept read-only. Codex's sandbox limits what the commands it runs may write and whether they reach the network. It does not limit Codex itself, the MCP servers and hooks it starts, or what anything reads.
:::

Humanize honors only `codex` and fences any other name in the list as usual. Codex still runs in the Humanize fence when the permission takes a path back under a wider rule, when it does not let Codex read everything, when Codex's sandbox cannot start on this machine, when the work is on another machine, or when a flow checks each permission request. When Codex uses its own sandbox, its session shows a notice, once per agent, starting with `codex: held to its permission by Codex's own sandbox`.

If your organization's Codex requirements forbid approval `never`, Codex keeps its own sandbox and runs with approval `on-request`. Humanize refuses every request to run outside that sandbox. If the requirements forbid the sandbox the permission needs, the session fails before its first turn.

## Work on another machine

Work in a container or on an SSH host follows the same permission. Each machine fences its own workdir and home. Humanize checks the remote machine's capabilities at the session's first turn. Where that machine cannot fence the CLI installed there, the turn runs Humanize's own CLI on this machine instead, unless the flow asked for the installed one: then the turn fails with `HarnessSandboxed`.

![With the CLI installed on the other machine, the agent CLI and its commands are fenced there; with the harness on this machine, the agent CLI is fenced on this machine and its commands on the other](/diagrams/user-sandbox-2.svg)

Where the agent's CLI runs decides where the fences run. The flow chooses it for each session; see [Runtimes](runtimes.md#where-the-agent-s-cli-runs).

| The CLI | Fenced |
| --- | --- |
| installed on the other machine, running there | the agent CLI and its commands, on the other machine. That machine needs Seatbelt, Landlock or bubblewrap |
| Humanize's own, on this machine | the agent CLI here, by Landlock, whatever `sandbox.backend` says (this machine must be Linux, kernel 6.2 or later); its commands on the other machine |
| Humanize's own, carried to another machine | nothing can be fenced: only a role with **Full access** and the network may run so |

- The remote machine chooses its own backend and ignores your local `sandbox.backend` setting.
- Each machine applies the permission as its own user, so a rule that writes your home can grant different access on different machines. Unless the permission's rules grant everything on any machine, as **Full access** with the network does, the other machine needs Seatbelt, Landlock or bubblewrap, whoever the work runs as there, and Humanize refuses the turn where it has none.
- The remote machine keeps the CLI's own program read-only as this one does, as much of it as is there when the turn starts (see [What the fence holds](#what-the-fence-holds)).
- With the network cut and the CLI on this machine, the commands on the other machine reach no host at all. With the CLI installed on the other machine, they share the CLI's fence and its allowed hosts.
- With the CLI installed on the other machine, the sign-in files and the configuration home a turn carries there are kept in that machine's machine directory. That turn's fence may write them, and other fences on that machine are kept out of them as they are kept out of the rest of the machine directory.
- A container that blocks Landlock must allow bubblewrap to create the required namespaces and mount `/proc`.
- An environment driver can say that no machine of a runtime can fence (see [Say a runtime cannot fence](../builder/env-drivers.md#say-a-runtime-cannot-fence)). Humanize then refuses a restricted agent there: a chat before the machine is brought up (or as it is placed there, for a machine named in brackets or a workdir that may be `/`), a session as it is placed, before that machine is asked anything, and an epic as it starts where every other machine its role could work on says so and this machine cannot hold the agent either. A driver whose dependencies are not installed yet says nothing until they are: on the first run, whose start installs them, its sessions are refused only as they are placed.

### Project settings on a different machine

When the CLI runs on a different machine from the work, Humanize refuses sessions with project
settings that could act on the CLI's machine. Which settings count depends on the CLI: hooks,
plugins, key helpers and an MCP server's command or headers helper, for example, but not a
network MCP server's address alone. Programs the CLI starts normally run on the work's machine,
but some stay with the CLI (see [Runtimes](runtimes.md#what-the-cli-has-in-each-place)).
Code that a plugin loads into the CLI also runs on the CLI's machine, and by default the CLI
sends requests to HTTP hooks and network MCP servers from there. Permission to act on the
project's machine does not extend to the CLI's machine. For Claude Code, Humanize also refuses
a project's `env` when it sets anything, since it can change the CLI's own environment.

In `.claude/settings.json` and `.claude/settings.local.json`, any hook handler counts, including command, HTTP, MCP tool, prompt and agent handlers. An HTTP hook, for example, sends a request from the CLI's machine. For Grok and Devin, which also read hooks from these files, any hook handler counts too. Events with no handlers are allowed.

For OpenCode and MiMo Code, custom tools, a `shell`, and the package a provider names (`npm`, or `package` in OpenCode 2) count too, even a package that the CLI bundles, such as `@ai-sdk/openai-compatible`. So does turning on `formatter` or `lsp`: the CLI keeps its own formatters and language servers on its machine, and they load code from the project. An `.npmrc` in `.opencode/` or `.mimocode/` counts too, whatever it says.

Humanize lists the offending files and keys, such as `.codex/config.toml: hooks`. A file is listed as unreadable when it cannot be parsed or when the CLI could read it differently, for example because `{env:…}` or `{file:…}` stands anywhere but in a double-quoted JSON string value. Run the CLI on the machine with the work or remove those entries from the project.

## Good to know

- Until a later change isolates CLI homes, a [named account](accounts.md#what-a-turn-can-change) can expose settings to later turns. Replacing a refreshable credential can grant its whole parent directory. Claude subscription and Pi accounts grant writes to `home/`, including Claude's `home/.claude.json` and Pi's `home/auth.json`. Claude's `config/anthropic/` is writable in full where granted. Cursor's stored `cli-config.json` is readable.
- OpenCode and MiMo Code get read-only access to a stored `auth.json` containing only API keys.
  With OAuth, a turn can write the whole file to refresh tokens. OpenCode cannot persist
  DigitalOcean router cache updates in a read-only `auth.json`.
- A process can connect to a Unix socket reached by its path, such as a container daemon or
  session bus, and macOS processes can reach Mach services. An agent can ask those listening
  processes to act on its behalf.
- Humanize fences agents, not flows, on any machine. A flow is code you chose to run, and it runs
  with the rights of your user account. A flow that
  [runs on another machine](runtimes.md) may do there whatever the account it signs in with may.
  That includes reading Humanize's machine directory there and connecting to its sockets.
- Each session's record says what held it to its permission, as `coganchor` said the fence
  went up, and what that leaves within the agent's reach on each machine: `holder` in the
  session's `opened` event, and a `held` event where that changes later (see
  [Events and records](../reference/events.md#keys-of-holder)).
- Under Landlock, a fenced program can list your other processes, as `ps` does. On any
  kernel it can lower their scheduling and I/O priority, change their scheduling policy
  and CPU affinity, and through `/proc` change what their owner may change there, such as
  how likely the kernel is to end them when memory runs out. It cannot change their
  resource limits, nor the priority of a whole process group or of all your processes.
  Setting a limit by process ID is refused even where the ID is the caller's own, so
  `prlimit --pid $$ --nofile=1024` fails in a fenced shell, while `ulimit -n 1024` and
  `prlimit --nofile=1024 <command>` work. Before kernel 6.12 (Landlock ABI 6) a fenced
  program can also signal processes outside its fence and reach their abstract Unix
  sockets. From 6.12, Landlock confines the signals it sends and those connections to the
  fenced process tree. Bubblewrap gives each fence a PID namespace of its own, so a program
  under bubblewrap can neither see nor signal your other processes, nor change their
  priority. Set `sandbox.backend` to `bwrap` where fenced programs must be kept from your
  other processes; a turn that runs Humanize's own CLI on this machine for work on another
  machine stays on Landlock whatever it says.
- Under Landlock, programs built for a 32-bit architecture, such as i386 programs on
  x86-64, cannot run: every system call they make fails. Use bubblewrap to run them.
- As they start, the `hmz` command and its daemon, and `coganchor`, set their core size
  limit to one byte, soft and hard; where that fails, they log why and go on. What they
  start inherits the limit, agents and the commands they run included, and only a process
  that holds the capability to raise a hard limit can raise it. The kernel then writes no
  core file of them, and crash collectors that honour the limit, such as
  `systemd-coredump`, keep none. Where Humanize inherits a hard core limit of zero, the
  limit stays zero, and a collector the kernel starts through a pipe still runs and receives
  the crash: whether it keeps a core file is up to the collector. To debug a crash from a
  core file, run the program outside Humanize.
- When a bubblewrap fence keeps the network, it shares the machine's network namespace
  and can reach abstract Unix sockets there. Cutting the network isolates those sockets.
- When the fence starts, bubblewrap hides other procfs mounts that the program could
  reach through its granted paths. Mounts made there later can still propagate into
  the running fence.
- In a bubblewrap fence with a `/dev` of its own, a device directory the fence writes
  that is a symbolic link on the machine, such as `/dev/shm` leading to `/run/shm`, is
  mounted under its name too, unless the fence carves out, masks or separately grants
  anything inside the link's target. Then shared memory through that name is
  unavailable: `/dev/shm` stays bubblewrap's read-only directory, and a linked name
  bubblewrap does not make is absent. What the fence writes inside the target through
  the link's name, its temporary directory among them, is still mounted there; what it
  only reads there is reachable by the target's own path, such as `/run/shm`.
- When a program under bubblewrap exits, any processes it left running die with it.
  This includes background jobs started by a command on an anchor.
- A refused session fails with `HarnessSandboxed` and names what the machine lacks. Humanize never retries it on the same nous. A turn where the CLI itself is blocked from a required host fails as `fenced`.
- Bubblewrap refuses a carve-out inside its private `/proc`, including a path that resolves there through a link. A rule on `/proc` itself applies to the private mount.
- Bubblewrap before 0.5.0 opens whatever it mounts a file over, unless that is a regular file: a socket, a device where devices are off or that you may not write, and a terminal the program does not hold refuse, and a FIFO leaves it waiting. On such a machine Humanize refuses a fence that would mount over a socket, a FIFO, or a device where devices are off, naming the version it needs: one that writes `/` but keeps `/dev` to reading, which mounts the devices it grants over the machine's; or one that carves out a socket or a FIFO. A fence that mounts over none of those can still run there: one that reads the whole filesystem or only some paths, which has a `/dev` of its own, or one that writes `/`.
- Inside a container that forbids process tracing, or when Yama's `ptrace_scope` is 2 or 3, Landlock cannot cut the network. Bubblewrap can if it can create the required namespaces and mount its own `/proc`.
- [Ai-chan](ai-chan.md) requires bubblewrap on Linux, and Humanize puts her fence up with bubblewrap whatever `auto` would choose. If `sandbox.backend` pins `landlock`, it refuses her with a message to set it to `bwrap` or `auto`. On macOS it refuses her.
- Calling a model directly through `litellm` uses no CLI, so nothing is fenced.
- For unexplained refusals, see [Troubleshooting](troubleshooting.md).
