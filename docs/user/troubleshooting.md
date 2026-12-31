---
title: Troubleshooting
description: Find the cause of a failed install, a missing or signed-out agent, an unreachable daemon, a stalled run, a sandbox refusal or a remote runtime that will not answer, and fix it.
---

# Troubleshooting

Match the error you see to its cause and fix it.

![The terminal interface after a failed turn: a red line says HarnessRefused, what the CLI printed, and in brackets that the account needs signing in again](/shots/user-troubleshooting-signed-out.svg)

*A failed turn prints the reason in red and ends with the failure kind in brackets.*

## Read why a turn failed

When a turn fails, Humanize prints the coding agent CLI output followed by the failure kind and fix in brackets.

### In the app

The app marks the chat or epic **Failed** in the sidebar, and a chat shows `The chat failed` above its input box. The transcript shows a line starting with `hmz:` only when the coding agent CLI reported the failure itself. If there is none, send the same message from the terminal or command line to see the reason.

![A chat in Humanize Desktop marked Failed in the sidebar, with The chat failed over the input box](/shots/user-troubleshooting-chat-failed.svg)

### In the terminal

Run `hmz tui` and send the message. Read the red line that starts with `hmz:`.

### From the command line

Run `hmz chat` or `hmz run`. Read the error line on standard error.

A failure Humanize could not classify ends with no brackets: read what the CLI printed.

### Failure kinds

| The line ends with | Cause | Fix |
| --- | --- | --- |
| `(refused: …)` | The account's sign-in expired or its key is wrong. | Sign the account in again: see [Accounts](accounts.md). |
| `(throttled: …)` | The service is rate-limiting the account. | Wait. Humanize retries once after a pause. |
| `(spent: …)` | The account has used up its quota. | Wait, or use another account. |
| `(unlisted: …)` | The account may not use that model. | Pick a model the account lists: see [Coding agents](agents.md). |
| `(retired: …)` | The model is gone. | Pick another model or nous. |
| `(missing: …)` | The CLI is not installed. | Run the install command the line names. |
| `(sandboxed: …)` | The CLI could not start its own sandbox, or the Linux supervisor could not verify its `/proc` mount. | See [Sandbox refusals](#sandbox-refusals). |
| `(fenced: …)` | The flow gave the role no network, and the agent tried another host. | Nothing to sign in to. The flow must give the role network access. |
| `(unmirrored: …)` | A remote workdir's path cannot be created on this machine, or is that workdir itself. | Use a workdir whose path you can create here, or install the CLI on the runtime so it runs there: see [Runtimes](runtimes.md#where-the-agent-s-cli-runs). |
| `(contended: …)` | Two turns of one CLI share one database. | Humanize retries. |
| `(killed: …)` | The CLI was killed, often because the machine ran out of memory. | Free memory. Humanize retries once. |
| `(dropped)` | The connection was lost. | Humanize retries once. |

On `claude`, a retry of a conversation's first turn after `(dropped)`, `(killed)`, `(throttled)` or `(spent)` goes on in the conversation the failed try opened, where Claude runs on this machine and the model had answered there: Claude is told to carry on rather than given the prompt again. Any other failure, a try the model never answered, and a watchdog stop, which is not retried, start over as before.

To switch accounts or models automatically on failure, set up a fallback: see [Nous: models, retries and fallback](nous.md).

## Fix a missing agent

| What you see | Cause | Fix |
| --- | --- | --- |
| `hmz: No coding agent is installed.` in the terminal | Humanize found no coding agent CLI on this machine. | Install one and sign in to it: see [Coding agents](agents.md). |
| `HarnessNotInstalled: codex is not installed here: npm i -g @openai/codex` | The line names a CLI that is not installed. | Run the install command the message ends with, or name a CLI you have. |
| A turn fails with `HarnessNotInstalled`, `HarnessSandboxed` or `HarnessUnrecoverable` on another machine | The flow passed the turn's environment as `harness_env`, so the turn needs the CLI installed, signed in, and able to be fenced there. | Install and sign in to the CLI on that machine, or have the flow pass no `harness_env`, or `envs["workspace"]` to run Humanize's own harness on this machine: see [Where the harness runs](../builder/turns.md#where-the-harness-runs). |
| The agent works in your terminal, but the app or the login service cannot find it | The daemon did not get your shell's `PATH`. | Put the CLI's directory on `PATH` in your login shell's profile, then restart the daemon: see [The daemon](daemon.md). |

![The terminal interface answering a message that no coding agent is installed](/shots/user-troubleshooting-no-agent.svg)

![hmz run stops at HarnessNotInstalled: codex is not installed here, followed by its install command](/shots/user-troubleshooting-refused.svg)

`hmz run` checks the whole command before starting any agent. A refused command runs nothing, so fix it and run it again. See [The command line](command-line.md).

## Fix install and startup errors

| What you see | Cause | Fix |
| --- | --- | --- |
| macOS will not open the app the first time | The app is not signed by Apple yet. | Allow it once: see [Install and update](install.md). |
| Local cannot be reached and says that hmz could not be fetched, on macOS | The app could not download [the daemon's programs](install.md#programs). | Check the connection and click **Connect**. Where the machine cannot reach GitHub, [bring them from another](install.md#offline). |
| `WSL missing` in the launch window, on Windows | There is no WSL, or no Linux distribution in it. | Run `wsl --install` in PowerShell, then click **Retry**. |
| `Install failed` | The daemon's programs could not be put in WSL. The window says why. | Check the connection and click **Retry**. Where **Continue** is offered, it uses the release of Humanize that is in WSL already. |
| A command, or a Python program, says that there is no `hmz-daemon`, or that it could not be fetched | The [daemon's programs](install.md#programs) are not on this machine. `hmz` fetches them from GitHub; the Python SDK does so only where a program [asks it to](../builder/sdk.md#fetch-the-programs). | Run `hmz update --programs`. Where the machine cannot reach GitHub, [bring them from another](install.md#offline). |
| `hmz` says that no daemon is built for this machine | There are programs for Linux on x86-64 and ARM64, and for macOS on Apple silicon and Intel. | Run Humanize on one of those. |
| `CERTIFICATE_VERIFY_FAILED` as `hmz` fetches `hmz-daemon` | A proxy on your network re-signs TLS. The download does not use the certificates added to your system. | Set `SSL_CERT_FILE` to a PEM file that holds the proxy's certificate authority, then run `hmz update --programs`. |

Every error in the launch window has a **Documentation** button. See [Humanize Desktop](desktop.md#troubleshooting).

## Reach the daemon

| What you see | Cause | Fix |
| --- | --- | --- |
| `… the daemon cannot be reached: <why>`, or `… the controller cannot be reached: <why>` | The daemon did not start, or stopped answering. | Read `daemon.log` for the reason. |
| `hmz: the runs on this machine are held by an older Humanize (pid <pid>); stop it with that version` | You updated `hmz` while a daemon of the old version was still running. | Let its runs finish or stop them, run `kill <pid>`, then run `hmz` again. |
| `hmz: files of … are missing here, as an upgrade can leave it` | `pip`, or `pipx` using `pip`, updated `hmz` from 0.4.5 or earlier. It installed the new files before it removed the old package, and took some of them away with it. | Run the command that the message ends with. For a Python that your system manages, it has `--break-system-packages`, without which `pip` and `uv` refuse. |
| `… held for frontends by a newer Humanize …` | The daemon is newer than the `hmz` you ran. | Run the newer `hmz`, or update this one: see [Install and update](install.md). |
| `<name> did not accept this secret.` | The secret you typed for that daemon was rotated or revoked there, mistyped, or the address now reaches another machine. | Run `hmz secret list` on that machine. Make or rotate a secret there with `hmz secret create <name>` or `hmz secret rotate <name>`, then edit the daemon here and type the new secret. |
| `<route> needs the secret of the daemon it reaches.` | A `tcp` or `p2p` route was saved with no secret, as one an earlier release kept is. | Edit the daemon and type a secret of it, made on that machine with `hmz secret create <name>`. |
| `hmz is not installed on <name>.` on a remote daemon | The SSH machine has nothing of Humanize, and you clicked **Not now**, pressed <kbd>esc</kbd>, or closed the dialog that offered to install it. Humanize does not retry this machine by itself. | Click **Connect**, then **Install** in the dialog. Or put [the daemon's programs](install.md#offline) on that machine by hand, then click **Connect**. |
| `hmz <version> on <name> has no hmz-connector, which a connection needs.` | The SSH machine has an `hmz` without the daemon's programs, and none were put there: you clicked **Not now** in Humanize Desktop, or this is a development build, which has none to put there. | Click **Connect**, then **Install** in the dialog. Or put [the daemon's programs](install.md#offline) on that machine by hand, then click **Connect**. |
| `hmz <version> is there: hmz <version> could not be put there: <why>` | The programs of this version could not be put on that machine, and the daemon was reached through the version it had. | Fix what `<why>` names, such as a full disk, then click **Connect**. |
| `… is not the archive this hmz-sdk was released with …`, or `… is not the archive this app was released with …` | The archive that came is not the one of the release: a proxy or a mirror changed it, or it was cut short. Nothing of it was unpacked. | Try again, from another network if it stays. Do not use the archive. |
| `There is no Python with hmz-flowrt and hmz-drivers …` as a chat or an epic starts | The daemon's machine has the programs alone. Flows and the drivers of coding agents are written in Python. | [Install the CLI](install.md#install-the-cli) on that machine, in WSL on Windows, then stop the daemon there and connect again. |
| A remote daemon shows as failed | The route to that machine is down. | Open **Settings → Daemons**, read the reason in the **State** column, and click **Connect** to try again: see [Connect to other machines](daemons.md). |

After `hmz update`, a running daemon keeps its runs on the old version until it stops.

### SSH connection failures {#ssh-connection-failures}

SSH connections never prompt for a password and never accept an unknown host key.

1. Test the host directly from a terminal with `ssh -o BatchMode=yes <host> true`.
2. If it prompts for a password or fails authentication, add your public key to the remote machine or load it into `ssh-agent`.
3. If it rejects an unknown host key, connect once interactively (`ssh <host>`) to verify and record the host key, then click **Connect** in **Settings → Daemons**.
4. If the remote machine has nothing of Humanize, click **Connect** and choose **Install** in the dialog, or [put the programs there by hand](install.md#offline).
5. If the remote machine has an `hmz` but no `hmz-connector`, click **Connect** to have the daemon's programs put there, or [put them there by hand](install.md#offline).

### TCP and Tailscale failures {#tcp-and-tailscale-failures}

A `tcp://host:port` route connects directly to a daemon listener using TLS 1.3 keyed by a secret. Tailscale connections use this same `tcp://` route with the machine's MagicDNS name or `100.x.y.z` Tailscale IP.

1. On the remote machine, confirm `hmz-daemon serve` is running with a matching `--listen tcp://<address>:<port>` flag or `listen` setting in `settings.toml`.
2. Confirm at least one secret exists on the remote machine (`hmz secret list`); create one with `hmz secret create <name>` if the list is empty.
3. Verify the port is reachable from this machine (for example, `nc -vz <host> <port>`).
4. For Tailscale:
   - Confirm Tailscale is connected on both machines (`tailscale status`).
   - Confirm the remote daemon listens on its Tailscale address (`tailscale ip -4`) rather than only `127.0.0.1`.
   - Confirm tailnet ACLs and the host firewall allow the TCP port.
   - Note that on Windows, `hmz` runs inside WSL 2, which uses its own network address by default rather than the Windows host's Tailscale address.
5. If the daemon reports it did not accept the secret, run `hmz secret list` on the remote machine, create or rotate a secret, then edit the daemon entry here and paste the new secret.

See [Over Tailscale](daemons.md#over-tailscale) for setup steps.

### P2P connection failures {#p2p-connection-failures}

A `p2p` route locates the remote daemon through public signalling services and connects over a WebRTC data channel encrypted with the shared secret.

1. On the remote machine, confirm `hmz-daemon serve` is running with `p2p` enabled (via `--listen p2p` or `listen = ["p2p"]` in `settings.toml`).
2. Confirm at least one secret exists (`hmz secret list`) and that the saved secret in **Settings → Daemons** matches it.
3. Verify both machines have outbound access to public signalling services and allow WebRTC traffic (restrictive corporate firewalls or symmetric NATs can block direct connections).
4. If the connection times out after 30 seconds, click **Connect** to retry or add a fallback `ssh://` or `tcp://` route under **Edit → Routes**.

### WSL and local daemon failures {#wsl-and-local-daemon-failures}

1. On Windows, confirm WSL is installed and has a working distribution (`wsl --list --verbose`).
2. Confirm that the programs are in the WSL distribution (`wsl ls .local/share/hmz/programs`).
3. For the local daemon, check `daemon.log` (see [Find the logs](#find-the-logs)) for startup errors or a running daemon held by an older or newer version of Humanize.
4. Click **Connect** in **Settings → Daemons** to retry after fixing the issue.

### Copy diagnostics from Settings {#copy-diagnostics}

When a daemon shows as `failed` in **Settings → Daemons**, the **State** cell displays:

- A short cause and next step for the failure kind.
- A **Troubleshooting** link pointing to the matching section on this page.
- A **Copy diagnostics** button that copies redacted diagnostic details (time, protocol version, daemon name, route kinds, routes, state, raw error detail, cause, next step, and help URL).

Saved secrets are never included in copied diagnostics. Paste this text when asking for help or filing an issue.

## Recover from a stalled run

Humanize watches every turn without configuration. If a CLI says nothing for 900 seconds (360 for `dsh`), Humanize checks its process. Active processes get more time, up to four more such waits. Idle processes are asked to stop, disconnected, and killed, logging each step. The turn fails with a line like this:

```text
the watchdog stopped this turn: claude is idle and has said nothing for 903s
```

If the CLI supports resuming, the next retry picks up the conversation. On `codex` and `kimi`, one server holds all of an agent's conversations, so stopping it ends that agent's other turns too.

A run waiting for your input is not stalled: see [Answer a flow's questions](questions.md). To stop a run yourself, see [Stop a run](stopping.md).

When you enable [Claude background tasks](../reference/agents.md#claude-background-tasks), Humanize checks `claude --version` where the harness runs, using the same account as the turn. If the command cannot run there, the turn fails with its error, as the launch itself would. If it reports a version older than 2.1.339 or one Humanize cannot read, update Claude Code there, or set `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1` to turn waiting off.

Silence while a harness waits for its own background work is expected (see [Background-work waiting](../reference/agents.md#background-work-waiting)). Humanize waits up to 2 hours and 10 minutes from the first reply it holds for that work. Activity, new tasks and a Stop hook that sends the agent on cannot reset the limit, and it still applies with the watchdog off. At the limit, Humanize requests cancellation (such as `stop_task` on Claude, `turn/interrupt` on Codex, or `SIGTERM` on CLI child processes) and allows 15 seconds for confirmation and teardown. The turn fails if work is still unfinished. A hard budget, cancellation, interruption or closing the session can end the wait earlier.

## Continue a Codex conversation after a crash

Each `codex` process runs in a temporary home of its own, and Codex records each conversation's file under that home. When the process ends normally, Humanize rewrites the records to point at the conversation's lasting place. If the process was killed instead, or the machine restarted, the records still point into the old home. Earlier releases then failed the next message with `invalid paginated history lineage for <id>: missing source rollout`. Humanize now repairs these records before it starts the next `codex` process, so the next message in that chat works.

## Sandbox refusals {#sandbox-refusals}

| What you see | Cause | Fix |
| --- | --- | --- |
| `… cannot be held to its permission on this machine: …` or `… cannot fence the agent to its permission: it needs Landlock…`, before the first turn | The machine cannot enforce the agent's permission. Humanize refuses rather than run the agent with wider access. | On Linux, use Landlock (kernel 6.2 or later, 6.7 or later to cut the network, with seccomp allowed) or install `bwrap` (0.5.0 or later) and allow it to create a private PID namespace and mount a fresh `/proc`. Cutting the network with `bwrap` also requires a private network namespace. As root, the machine must also allow `capset`. For a refusal about this machine on Linux, Humanize names what each backend it tried lacks and why: see [What the refusal says is missing](#what-the-refusal-says-is-missing). See [The sandbox](sandbox.md). |
| A turn fails with `… is bubblewrap 0.4, which cannot mount over …: this fence needs bubblewrap 0.5 or later` | The machine fences with bubblewrap older than 0.5.0, which cannot mount over a socket, a FIFO, or a device where devices are off, as a permission that writes `/` but keeps `/dev` to reading needs for the devices it grants, and one that carves out a socket or a FIFO needs for that. | Install bubblewrap 0.5.0 or later on the machine that runs the agent, ahead of the older one on its `PATH`, where your user can neither write nor own it, nor any directory above it (if Humanize runs as root, at `/usr/bin/bwrap`, `/usr/local/bin/bwrap` or `/bin/bwrap`), or use Landlock (kernel 6.2 or later, 6.7 or later to cut the network, with seccomp allowed). See [The sandbox](sandbox.md). |
| A turn fails with a line ending `(sandboxed: …)` | The CLI could not start its own sandbox (for example, in a container without user namespaces), the Linux supervisor could not verify that `/proc` belongs to its PID namespace, or Humanize could not put the agent's fence up, as the `coganchor cog:` or `hmz internal fence:` line before it says. | For a CLI sandbox failure, run the agent where its sandbox can start. For `cannot start the supervisor in this PID namespace`, see the [Linux procfs guidance](accounts.md#good-to-know). For a fence, act on the reason that line gives; for `this fence needs bubblewrap 0.5 or later`, see the row above, and for `… is ignored: …`, the row below. |
| A refusal says the machine needs bubblewrap, or `… <path> is ignored: it does not pass the ownership and write-access checks`, although you installed `bwrap` | Unless it runs as root, Humanize runs a `bwrap` only where your user can neither write nor own it, nor any directory above it or above where its links lead. It ignores one in your home directory, such as `~/.local/bin/bwrap`. It looks on `PATH`, skipping empty and relative entries, then at `/usr/bin/bwrap`, `/usr/local/bin/bwrap` and `/bin/bwrap`. Run as root, it takes `bwrap` at one of those three places without that check. | Install bubblewrap with the system's package manager, or have an administrator install it in a directory on `PATH` that your user can neither write nor own, nor any directory above it. If Humanize runs as root, put `bwrap` at one of those three places. |
| A command inside a run fails with `permission denied` or a refused connection | The sandbox is enforcing its rules. | Give the chat or the role a wider permission: see [Permissions](permissions.md). |
| A flow's session fails saying a CLI's own memory cannot be kept out | A setting outranks Humanize, the flow asked for the CLI on another machine, or MiMo Code has no sessions kept with the run. Humanize refuses rather than run the agent with that memory. | Do what the message ends with: see [Memory across sessions](security.md#memory-across-sessions). |

### What the refusal says is missing {#what-the-refusal-says-is-missing}

A refusal that says what fencing the agent needs on this machine also names, in parentheses
after each backend it tried, what that backend needs and why this machine lacks it. Where the
agent's CLI runs on this machine and its work on another, Landlock alone fences the CLI here,
whatever `sandbox.backend` says: the refusal names Landlock only, and only a fix that makes
Landlock available helps, not bubblewrap. Humanize asks the kernel once in each of its
processes, so one that has asked sees a setting changed with `sysctl` only once it restarts: the
`coganchor controller` stops ten minutes after its last session ends, or when you stop it as
[The daemon](daemon.md#update-while-a-daemon-is-running) shows.

| The refusal says | Cause | Fix |
| --- | --- | --- |
| `this kernel has no Landlock` | Landlock is not available here, or could not be detected: the kernel was not booted with Landlock enabled (its `lsm=` list does not hold it), predates Linux 5.13, or a container's seccomp profile refuses the Landlock calls. | Boot the kernel with Landlock in `lsm=` (most distributions do), allow the Landlock calls in the container's seccomp profile, or use bubblewrap. See [The sandbox](sandbox.md). |
| `this kernel has Landlock ABI 1, and paths need 3` (ABI 2 likewise) | The kernel is older than Linux 6.2, whose Landlock ABI 3 can keep a read-only file from being truncated. | Use Linux 6.2 or later, or use bubblewrap. See [The sandbox](sandbox.md). |
| `this kernel has Landlock ABI 3, and cutting the network needs 4` | The kernel is older than Linux 6.7, whose Landlock ABI 4 governs TCP ports. | Use Linux 6.7 or later, or install `bwrap` where it can create a private network namespace. See [The sandbox](sandbox.md). |
| `a seccomp filter cannot be installed here` | The kernel or a container's seccomp profile does not let a process install the seccomp filter every Landlock fence needs. | Allow `seccomp` in the container's profile, run the agent where the filter can be installed, or use bubblewrap. |
| `seccomp user notification is not available` | The kernel predates seccomp user notification or does not offer the notification sizes this build needs, or a seccomp profile blocks the call. | Use Linux 5.0 or later, allow `seccomp` in the container's profile, or use bubblewrap. |
| `pidfd_getfd is not available` | The kernel predates Linux 5.6, or a seccomp profile refuses `pidfd_open` or `pidfd_getfd`, which Landlock needs to answer a fenced program's listens. | Use Linux 5.6 or later and allow both calls in the container's seccomp profile, or use bubblewrap. |
| `ptrace_scope is 2, and a supervisor needs it below 2` (3 likewise) | Yama's `/proc/sys/kernel/yama/ptrace_scope` confines process tracing, and a Landlock fence that cuts the network needs a supervisor that can take a descriptor of the fenced tree. | Use bubblewrap, or follow the machine administrator's policy. Lowering `kernel.yama.ptrace_scope` with `sysctl` loosens process tracing for the whole machine, and 3 cannot be lowered until the machine restarts. See [The sandbox](sandbox.md). |
| `bwrap is not installed` | No `bwrap` that your user may run was found on `PATH` or at `/usr/bin/bwrap`, `/usr/local/bin/bwrap`, `/bin/bwrap`. | Install bubblewrap 0.5.0 or later as a system package. See the row above on where Humanize runs `bwrap`. |
| `bwrap's startup probe failed` | `bwrap` is installed, but its probe, which creates a private PID namespace and mounts a fresh `/proc`, failed: the machine or a container may refuse unprivileged user namespaces or block the calls in its seccomp profile. | Allow unprivileged user namespaces and `bwrap` in the container's seccomp profile, or use Landlock. See [The sandbox](sandbox.md). |
| `bwrap's startup probe with a private network namespace failed` | The same probe with `--unshare-net` failed as a whole: the machine may not let an unprivileged process create a network namespace, or the probe may fail without one too, for a cause in the row above. | Allow user and network namespaces, or use Landlock (kernel 6.7 or later to cut the network). See [The sandbox](sandbox.md). |

## Fix an unresponsive remote runtime

Check a saved runtime before running work on it.

- In the app, open **Settings → Runtimes** and click **Check** on its row.
- In the terminal, run `/settings runtimes`, press <kbd>enter</kbd> on the runtime and choose `Check`.

| What you see | Cause | Fix |
| --- | --- | --- |
| `it did not answer`, or the error ssh printed | The machine was not reached. The check never asks for a password. | Make `ssh <host>` work from a terminal without a password prompt, with a key or an ssh agent. |
| `short of: …` | The machine has less than the runtime is saved to hand out. | Edit the runtime, or free the resource. |
| `could not reach <host> over ssh: …` when a run starts | The machine was not reached at the start of a run. | Check the runtime, or give it a fallback. |
| `… needs GitEnvMixin … needs git on the machine's PATH, and it has none` | The flow needs git where the work lands. | Install git on that machine. |

See [Runtimes: servers, containers and clusters](runtimes.md).

## Find the logs

![The app writes Humanize Desktop.log, the daemon writes daemon.log, and each run writes host.log in its epic's folder](/diagrams/user-troubleshooting-1.svg)

| Log | Where | What it holds |
| --- | --- | --- |
| `Humanize Desktop.log` | `~/Library/Logs/ai.humanfia.hmz/` on macOS, `%LOCALAPPDATA%\ai.humanfia.hmz\logs\` on Windows | The app's startup, installs of `hmz`, connections and update checks. |
| `daemon.log` | `hmz/` in `$XDG_RUNTIME_DIR`, else `hmz-<uid>/` in the system's temporary directory | Failures of the daemon before any run. |
| `host.log` | The epic's directory, `~/.local/share/hmz/epics/<workspace>/<epic>/`: see [Files on disk](../reference/files.md#epic-directory) | Failures that belong to one run. |

## Good to know

- `Humanize Desktop.log` is emptied when it passes 40,000 bytes, and the app writes no secrets to it.
- `daemon.log` is never rotated.
- If you are still stuck, see [Report a problem](reporting.md).
