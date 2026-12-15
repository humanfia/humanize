---
title: The sandbox
description: Know how Humanize holds an agent to its permission, see a refusal, and choose what enforces it on your machine.
---

# The sandbox

Agents never ask for approval. Instead, the sandbox enforces the agent's [permission](/user/permissions) by putting an operating system fence around the agent and every command it runs.

![The fence surrounds the agent CLI and the commands it runs: it writes the workdir, reads other files, can neither read nor write denied paths, and reaches the network through one proxy that passes the model's host and refuses other hosts](/diagrams/user-sandbox-1.svg)

*The fence with the default permission and the network cut.*

## What the fence holds

Every agent with a restricted permission runs inside a fence in both chats and flows. Only **Full access** with the network on, and no path rule that takes anything back, runs without a fence.

- The fence holds the agent CLI and its entire process tree, including any scripts the agent writes and runs. The machine's cog, the one process that starts every agent turn on it, puts up each turn's own fence around that turn's CLI and stays outside them all, serving each fence's one proxy out where the network is cut. When the CLI runs as a named account on Linux, the cog also answers that turn's credential paths, and whatever the CLI left running when it exits, even in a session of its own, ends with the turn.
- Each path is held to what the permission allows: write, read, or nothing.
- Under Landlock, the fence holds what files contain and which files a folder holds, not their metadata. A process can still change the mode, owner, times and extended attributes (`chmod`, `chown`, `utime`, `setxattr`) of a path it may only read or not reach, wherever your user account may, and can still read a denied path's metadata, such as its size and times. Bubblewrap refuses those changes.
- The agent can always read files needed to start programs (system programs, libraries, certificates). It can always write its own settings and sign-in, its sessions, devices, and its own scratch directory (`TMPDIR`).
- When the permission lets the agent write its workdir, it can also write `/tmp` and `/var/tmp`.
- Humanize never runs an agent with wider access than its permission. If the machine cannot put the fence up, Humanize refuses the session before its first turn.

## See a refusal

A refused command fails with standard errors like `permission denied` or a failed connection. The agent reads the error and carries on.

### In the app

Open the agent's session and click a command to see its output. Here, a role with no network writes a file in its folder, and then the fence refuses `curl`.

![A session in the app: the command wrote NOTES.md, then curl printed CONNECT tunnel failed, response 403, and the agent reports that example.com was refused](/shots/user-sandbox-thread.svg)

### From the command line

Run `hmz exec` to see the same turn printed in the terminal. This project flow has one role with no network.

![hmz exec runs the flow; the agent runs the command and answers that NOTES.md is written and example.com was refused](/shots/user-sandbox-exec.svg)

## What enforces it

| System | Backend | Needs |
| --- | --- | --- |
| macOS | Seatbelt | Humanize must not itself run inside another sandbox |
| Linux | Landlock, with seccomp | kernel 6.2 or later with Landlock enabled; kernel 6.7 or later to cut the network; kernel 6.12 or later to scope signals and abstract Unix sockets |
| Linux | bubblewrap | bubblewrap 0.2.0 or later with permission to create a private PID namespace and mount a fresh `/proc`, plus a private network namespace to cut the network |

On Linux, Humanize uses Landlock when it can enforce the permission, and bubblewrap otherwise. Before kernel 6.2, Landlock cannot stop a process from emptying a file it may only read, so on those kernels Humanize fences with bubblewrap, or refuses the session if bubblewrap is unavailable there.
Each bubblewrap fence sees only its own processes in `/proc`. If the machine blocks the new mount,
bubblewrap is unavailable. With `auto`, the session can run only if Landlock can enforce the
permission. With `bwrap` pinned, Humanize refuses the session.

Each bubblewrap fence also drops every capability, so the agent and the commands it runs hold
none, even when Humanize runs as root, as it does in some containers. If Humanize runs as root
and the machine keeps bubblewrap from dropping them, for example with a seccomp profile that
refuses `capset`, bubblewrap is unavailable, and a command refused there says
`bubblewrap did not drop the fence's capabilities`. Allow `capset` in that profile. For any
other user, bubblewrap does not start on such a machine at all.

## Cut the network

Give a role no network in a flow to restrict its connections (`network=False`, see [Skills and permissions](/builder/skills)). You cannot set this for a chat. The agent can then reach only its model and sign-in hosts, plus what its account points it at: a gateway endpoint, or the cloud hosts of an account on Bedrock, Vertex or Foundry. The fence refuses all other connections, including package indexes, web pages, and hosts named in commands.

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
| `auto` | Landlock where it can hold the permission, bubblewrap otherwise. The default |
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
This is a trade, not a default. Codex's sandbox limits what the commands it runs may write and whether they reach the network. It does not limit Codex itself, the MCP servers and hooks it starts, or what anything reads.
:::

Humanize honors only `codex` and fences any other name in the list as usual. Codex still runs in the Humanize fence when the permission takes a path back under a wider rule, when Codex's sandbox cannot start on this machine, when the work is on another machine, or when a flow checks each permission request. When Codex uses its own sandbox, its session shows a notice, once per agent, starting with `codex: held to its permission by Codex's own sandbox`.

If your organization's Codex requirements forbid approval `never`, Codex keeps its own sandbox and runs with approval `on-request`. Humanize refuses every request to run outside that sandbox. If the requirements forbid the sandbox the permission needs, the session fails before its first turn.

## Work on another machine

Work in a container or on an SSH host follows the same permission. Each machine fences its own workdir and home. Humanize checks the remote machine's capabilities at the session's first turn. Where that machine cannot fence the CLI installed there, the turn runs Humanize's own CLI on this machine instead, unless the flow asked for the installed one: then the turn fails with `HarnessSandboxed`.

![With the CLI installed on the other machine, the agent CLI and its commands are fenced there; with the harness on this machine, the agent CLI is fenced on this machine and its commands on the other](/diagrams/user-sandbox-2.svg)

Where the agent's CLI runs decides where the fences run. The flow chooses it for each session; see [Runtimes](/user/runtimes#where-the-agent-s-cli-runs).

| The CLI | Fenced |
| --- | --- |
| installed on the other machine, running there | the agent CLI and its commands, on the other machine. That machine needs Seatbelt, Landlock or bubblewrap |
| Humanize's own, on this machine | the agent CLI here, by Landlock, whatever `sandbox.backend` says (this machine must be Linux, kernel 6.2 or later); its commands on the other machine |
| Humanize's own, carried to another machine | nothing can be fenced: only a role with **Full access** and the network may run so |

- The remote machine chooses its own backend and ignores your local `sandbox.backend` setting.
- With the network cut and the CLI on this machine, the commands on the other machine reach no host at all. With the CLI installed on the other machine, they share the CLI's fence and its allowed hosts.
- A container that blocks Landlock must allow bubblewrap to create the required namespaces and mount `/proc`.

### Project settings on a different machine

When the CLI runs on a different machine from the work, Humanize refuses sessions with project settings that could act on the CLI's machine, such as hooks, MCP servers the CLI starts, plugins and key helpers. Permission to act on the project's machine does not extend to the CLI's machine. For Claude Code, Humanize also refuses a project's `env`, which changes the CLI's own environment.

In `.claude/settings.json` and `.claude/settings.local.json`, any hook handler counts, including command, HTTP, MCP tool, prompt and agent handlers. An HTTP hook, for example, sends a request from the CLI's machine. For Grok and Devin, which also read hooks from these files, any hook handler counts too. Events with no handlers are allowed.

Humanize lists the offending files and keys, such as `.codex/config.toml: hooks`. Run the CLI on the machine with the work or remove those entries from the project.

## Good to know

- A process can connect to a Unix socket reached by its path, such as a container daemon or
  session bus, and macOS processes can reach Mach services. An agent can ask those listening
  processes to act on its behalf.
- With Landlock on Linux before kernel 6.12 (Landlock ABI 6), a program can also signal
  processes outside its fence and reach their abstract Unix sockets. From 6.12, Landlock
  confines both to the fenced process tree.
- When a bubblewrap fence keeps the network, it shares the machine's network namespace
  and can reach abstract Unix sockets there. Cutting the network isolates those sockets.
- When the fence starts, bubblewrap hides other procfs mounts that the program could
  reach through its granted paths. Mounts made there later can still propagate into
  the running fence.
- When a program under bubblewrap exits, any processes it left running die with it.
  This includes background jobs started by a command on an anchor.
- A refused session fails with `HarnessSandboxed` and names what the machine lacks. Humanize never retries it on the same nous. A turn where the CLI itself is blocked from a required host fails as `fenced`.
- On Linux, bubblewrap refuses the session when a denied path under a wider rule does not exist yet or lies inside its private `/proc`.
- Inside a container that forbids process tracing, or when Yama's `ptrace_scope` is 2 or 3, Landlock cannot cut the network. Bubblewrap can, where it can mount its own `/proc`.
- On Linux, [Ai-chan](/user/ai-chan) requires bubblewrap. If Humanize selects Landlock, it refuses her with a message to set `sandbox.backend` to `bwrap`.
- Calling a model directly through `litellm` uses no CLI, so nothing is fenced.
- For unexplained refusals, see [Troubleshooting](/user/troubleshooting).
