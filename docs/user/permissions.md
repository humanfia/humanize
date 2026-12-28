---
title: Permissions
description: Choose what a chat's agent may change, read what a flow lets its agents touch, and know how that limit is held.
---

# Permissions

A permission controls which files an agent may change and whether it may go online. You set it for each chat. For a flow, the author sets it on each role.

![A chat's chip or a flow's role gives a permission, and a fence holds the coding agent and every command it runs to it](/diagrams/user-permissions-1.svg)

::: warning Agents never ask first
Agents do not wait for your approval before editing a file or running a command. Set the permission before you send the task.
:::

## Permission presets

| In the app | In a flow | Reads | Changes |
| --- | --- | --- | --- |
| **Read only** | `read-only` | user-readable files except the stores below | no project files |
| **Edit this folder** | `workspace-write` | user-readable files except the stores below | the working folder and temporary directories, subject to the Landlock limits below |
| **Full access** | `danger-full-access` | everything your user can read unless fenced | anything your user can change unless fenced |

**Full access** runs unfenced when the network is on and no path is restricted. A network cut or a narrower path rule puts the fence back. Its exclusions apply, and Landlock can withdraw the write to `/`, leaving only independent grants such as the workdir and scratch.

**Edit this folder** is the default for every chat and role. At **Read only**, the agent can still run commands. A build that needs to write project files fails. Both restricted presets let the CLI use its sign-in, refresh tokens and write its own state, session files and scratch directory. Neither lets it change the CLI's own program: the program it runs, the links that lead to it, the folder it was installed in and the versions its installer keeps stay read-only, even inside the CLI's state, unless a path rule grants them.

**Landlock protects file contents and directory entries.** Even for a read-only or denied path, the agent can still read metadata and change the mode, owner, times and extended attributes wherever your user account can. An agent under Landlock can loosen permissions even on files it cannot write. This can expose Humanize's files to other users on a shared machine or cause Humanize to refuse its machine directory until you fix the permissions. See [What the fence holds](sandbox.md#what-the-fence-holds).

On each machine, the [Humanize fence](sandbox.md) blocks access to the contents of stored accounts, daemon secrets, the web sign-in page, saved daemon connections and other runs' records. It also hides Humanize's cache directory and the entire state directory, including environment clones, worktrees and scratch under `$XDG_STATE_HOME/hmz/envs`. An agent can still use its own workdir there. It keeps access to its selected credentials and session files. The agent can still read the rest of the filesystem your user can read, including other CLIs' home directories, unless a flow restricts it further.

Changes to an account's writable files can carry over to later turns using that account, including turns that run without a fence. [Account limits in this release](accounts.md#what-a-turn-can-change) include writable parent directories for refreshable file credentials, writable Claude subscription and Pi account `home/` directories, Claude's writable `home/.claude.json`, the whole `config/anthropic/` directory where granted, and read access to Cursor's stored `cli-config.json`. A later change will isolate CLI homes.

OpenCode and MiMo Code get read-only access to a stored `auth.json` containing only API keys.
An OAuth entry makes the whole file writable for token refresh. OpenCode cannot save
DigitalOcean router cache updates in a read-only file.

**Any requested write above a protected store**, including one whose symbolic link leads above it, can be affected. Examples include starting in your home, granting `~` or granting `/`. On Linux, `auto` prefers bubblewrap when it can keep those paths writable. If only Landlock can hold the fence or you pin `landlock`, Humanize names the lost writes and the stores responsible once per session. Start in a project subfolder, narrow the write rules or use bubblewrap. Landlock must list every directory above each exclusion. If it cannot, `auto` checks bubblewrap before refusing the fence. A refusal names the directory and explains why the fallback failed. If you pinned Landlock, try bubblewrap.

**On Linux with Landlock**, the agent can walk through the directories above an exclusion to reach existing files, but it cannot add entries there. Where an exclusion keeps a path out of reach, the agent also cannot list those directories or reach entries added there after the agent starts, including entries mounted on demand; where every exclusion beneath a directory only keeps a path read-only, it can list that directory and read what is added to it. With the default locations this can affect `/`, your home (`~`), `~/.config`, `~/.cache`, `~/.local`, `~/.local/share`, `~/.local/state`, the parent of the machine directory and a CLI's state directory that holds its program. Landlock also withdraws the write grant on **each directory containing a protected path**, so existing siblings lose writes inherited from that grant. Separate grants, including a working folder below it, still apply.

A shared temporary directory is the exception: an existing `/tmp/hmz-<uid>` owned by your user would cost the agent the `/tmp` write grant on Landlock, even if this instance uses `$XDG_RUNTIME_DIR/hmz`, and the same holds for `/var/tmp` and a custom `TMPDIR`. On `auto` Humanize then uses bubblewrap where it can hold the fence, which keeps the rest of the directory writable; where only Landlock can, Humanize refuses the turn and says why, unless the build Humanize installed on a machine it works on remotely holds the fence, which names the read-only directory instead. See [How exclusions affect directories](sandbox.md#how-exclusions-affect-directories) for the fix. Seatbelt keeps the containing directory writable.

On macOS the fence also protects the desktop configuration and web view storage. Browser profiles and Windows desktop stores accessible from WSL are [outside this protection](sandbox.md#how-exclusions-affect-directories).

## Set a chat's permission

### In the app

Find the permission chip under the message box, at the right, both on the **New chat** page and inside an active chat.

1. Click the chip. It displays the current permission.
2. Select **Read only**, **Edit this folder** or **Full access**.

![The Permissions menu open over the chip: Read only, Edit this folder (checked) and Full access, each with one line saying what it allows](/shots/user-permissions-menu.svg)

In a new chat, your selection applies from the first message. In an active chat, it applies on the next turn while any running turn finishes under the old permission. Resumed chats keep their permission.

![A chat is set to Read only from its chip, then asked to save a file: the agent answers that it could not](/shots/user-permissions-pick.svg)

*Under Read only, the agent cannot save a file.*

If the daemon refuses the change, the chip reverts and a message says why. Chats always have network access. [Ai-chan](ai-chan.md) uses her own presets.

A chat started with no folder works in a directory of its own. For that chat, **Edit this folder** means that directory.

### In the terminal

Chats start with **Edit this folder**. To start with another preset, press <kbd>ctrl+n</kbd> for the New chat page and pick one under **Permissions**. To change the preset of the chat that is open, press <kbd>ctrl+g</kbd> for **Details**, press <kbd>enter</kbd> on **Permissions** and pick one.

![A chat in the terminal interface asked to write one file in its folder and one outside: the first is written, the second refused](/shots/user-permissions-terminal.svg)

### From the command line

New chats start at `workspace-write`. Pass `--permission read-only`, `workspace-write` or `danger-full-access` to `hmz chat start` to start with another. Run `hmz chat set CHAT --permission PERMISSION` to change a chat's permission from its next turn. `hmz chat say CHAT` continues a chat with its existing permission.

## Read a flow's permissions

You choose which agent fills a role, but the flow defines what that role may touch. You cannot change role permissions from the **New epic** page or with `hmz run` flags. A role's permission has three parts:

| Part | Values | Default |
| --- | --- | --- |
| `preset` | `read-only`, `workspace-write`, `danger-full-access` | `workspace-write` |
| `network` | `True` or `False` | `True` |
| `granular` | path rules laid over the preset | none |

Check a flow's page in the [catalogue](https://humanfia.ai/flows/) or read its source code to see what it grants:

```python
class Reviewer(Agent):
    permission = Permission("read-only", network=False, granular=(deny("~/.ssh"),))
```

- **Path rules.** `allow(path)` grants read and write access to a path and everything under it. `read_only(path)` grants read access. `deny(path)` blocks all access, except that under Landlock on Linux its metadata can still be read and changed: see [What the fence holds](sandbox.md#what-the-fence-holds). Paths must start with `.` (the working folder), `~` (your home directory) or `/`. The last matching rule wins.
- **`network=False`.** The agent can reach only its model and sign-in hosts. Its built-in web search is also disabled when the CLI supports it.

In the app, point at a role's name on the **New epic** page to see what the flow grants it, for example `read-only · goes online`. The flow's page under **Flows** shows the same line under each role.

To change a role's permission, edit a local copy of the flow. See [Find and install flows](flows.md) and [Skills and permissions](../builder/skills.md).

![hmz run running a flow whose role is read-only: the agent's command to write AUDIT.md is refused and it says so](/shots/user-permissions-exec.svg)

*A `read-only` role tries to write a file and is refused.*

## How permissions are enforced

Humanize normally enforces a restricted permission with an OS fence around the CLI and every command it spawns. When `sandbox.native` replaces the fence with [Codex's own sandbox](sandbox.md#let-codex-use-its-own-sandbox), these protections for Humanize's files do not apply. Humanize also configures each CLI's own flags:

| What | How it is held |
| --- | --- |
| Approvals | Every CLI runs without prompts: `bypassPermissions` on Claude Code and approval `never` on Codex. If a managed policy forbids those modes, Claude Code uses `acceptEdits` and Humanize approves every request. Codex reports its enterprise requirements (`requirements.toml`, MDM or cloud) before any turn. Humanize then picks the allowed sandbox and approval policy nearest what the permission needs, such as approval `on-request`, and approves every request. When Codex's own sandbox is the only limit, Humanize refuses requests that would leave it. If no allowed combination fits the permission, the session fails before its first turn with an error that names the allowed values. Kimi Code runs at `auto`, or `yolo` while a hook listens. If Kimi Code refuses the mode, for example because its managed policy (`/Library/Application Support/Kimi/Code` or `/etc/kimi/code`) does not allow it, the turn fails before the prompt is sent and names the mode. If a `requirements.toml` locks Grok Build's always-approve off, Grok Build runs every turn asking, with its write tools kept, and Humanize approves every request; a role with `network=False`, web search off or a Grok Build setting only `grok -p` takes fails to open, and its chats cannot be forked. Qwen Code runs at `yolo`. If its folder trust is on and the working folder is not trusted, it runs at `default` with the shell, `monitor`, `edit` and `write_file` allowed unless the role withholds them, and Humanize approves every other request. |
| Antigravity admin settings | Before it starts a fenced `agy` agent, Humanize reads the organization's `admin_settings.json` without changing it. If the file holds every command for review, or confines commands to agy's own sandbox on a Linux machine that withholds user namespaces, the session fails to open and names the setting. If it confines commands to that sandbox elsewhere, or keeps file tools inside the workspace, the agent runs and says so once. If it turns off plugins or MCP servers, offering the agent flow tools fails. Actions agy still refuses are reported in the chat. |
| Read-only roles | File-writing tools are disabled when the CLI supports it. The shell stays enabled, and the fence blocks writes to the project. |
| `network=False` | The fence cuts the network, and Humanize disables the CLI's web search where supported. `cursor-agent` and `mcode` run searches on vendor servers, so they are refused for offline roles. Any CLI added over ACP must declare its hosts. |
| Hooks | A flow can attach a hook to approve or reject each tool call. Claude Code, Codex and Kimi Code are then configured to ask, and the hook answers. See [Hooks](../builder/hooks.md). |

## Good to know

- If Humanize cannot enforce a permission, the session fails to open with `HarnessSandboxed`. Where every environment of the epic or chat is on this machine and no backend here could fence the agent at all, the epic or chat is refused before it starts instead (see [The sandbox](sandbox.md#what-the-fence-holds)). An agent never runs with wider access than its permission allows.
- Humanize reads Claude Code's managed settings before starting it. If they forbid `bypassPermissions`, the agent starts at `acceptEdits`. If they allow only managed hooks, Humanize registers its tool-call hook over the CLI's stream instead; how that hook behaves under a hook policy from Claude Code's server-managed settings has not been established. If they would drop a flow's callbacks (`disableSideloadFlags`, `managed-mcp.json`) or an unconfined agent's `allowed_tools` (`allowManagedPermissionRulesOnly`), the turn fails before the CLI starts, naming the setting and its file.
- A Cursor team admin can turn off **Run Everything** or headless use in the Cursor dashboard. `cursor-agent` then cannot run without prompts, so its first turn fails, before any model call, with an error that names the setting. Ask the admin to turn it back on, or pick another CLI for that agent. A managed opencode or mimocode config cannot forbid the settings Humanize sends.
- No managed policy can forbid Oh My Pi's `yolo`, MiniMax Code's `full` or DeepSeek Harness's `danger-full-access`, so these CLIs need no fallback. A default permission preset in your own DeepSeek Harness `settings.yaml` still applies to an agent without a fence; a fenced one runs at `danger-full-access` whatever it says, and the file is left as it is.
- If Qwen Code's system settings, or a trusted folder's own, set `disableAllHooks` and a flow hangs a pre-tool-use hook on the agent, the session fails to open and names the settings file.
- When a flow hangs a pre-tool-use hook on a `claude` agent and Humanize serves it through Claude Code's hook table, as it normally does, Humanize keeps Claude Code's hooks on for every tool call of that turn. If your own Claude Code settings (`settings.json` in `~/.claude`, or in the directory `CLAUDE_CONFIG_DIR` names) set `disableAllHooks`, such a turn fails before Claude Code starts and names that file. Humanize does not switch your hooks back on: review that setting before retrying, or use a flow that does not need the hook. When managed settings make Humanize register the hook over the CLI's stream instead (above), your own setting is left alone.
- When an agent reports a refused write, the permission is working. Start the chat in the folder you want changed, or select a wider preset.
- Under **Edit this folder**, the agent can also write to `/tmp`, `/var/tmp` and `$TMPDIR`.
- Under any preset, every agent can write to its own settings, sign-in and session files.
- Path rules do not accept globs like `*.env` or `..` segments.
- **Full access** with network enabled imposes no limits. Use it only when the task requires it.
- Third-party flows use the permissions set by their authors. Read [Security](security.md) before running them.
