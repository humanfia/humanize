---
title: Accounts
description: Give a coding agent a named set of credentials, keep several per CLI, and add, edit, copy or remove them in the app and the terminal.
---

# Accounts

An account is a named set of credentials for one coding agent CLI. Humanize supplies the selected account's variables and redirects the CLI's credential files. Two agents using the same CLI can sign in to different accounts at the same time.

![Three agents of one CLI: two run as the named accounts work and personal, kept under ~/.local/share/hmz/providers, and one runs as Local, the CLI's own sign-in](/diagrams/user-accounts-1.svg)

An agent without an account name runs as **Local**, using the CLI's existing sign-in on your machine. Humanize stores no credentials for Local, so you cannot edit or remove it.

With **Read only** or **Edit this folder**, the [Humanize fence](sandbox.md) blocks access to Humanize's cache directory and to other accounts in its store. The CLI and its commands can use the selected credentials. They can also read other CLIs' homes and the rest of the files your user can read outside the [fence's exclusions](permissions.md#permission-presets). Unrestricted **Full access** and sessions where `sandbox.native` replaces the fence with the CLI's own sandbox are outside this protection. Cutting the network or restricting paths also fences **Full access**. The same store exclusions and [Landlock write limits](permissions.md#permission-presets) then apply.

## What a turn can change

The fence gives the CLI access to the selected account's credential files or token directories.
**This release does not isolate successive turns of the same account.** Changes can affect
even turns that run without a fence. Until Humanize isolates CLI homes, the following grants
apply.

Static credential files are normally read-only. When a CLI needs write access to a directory
to replace or lock a credential, it can change any file there, including static credentials.

- Claude Code, Codex, Grok, Devin, Antigravity and Cursor can write to the **parent directory** of a file with a refresh token so the CLI can rename a replacement into place. For a Claude subscription, `home/.claude.json` is writable. The separate `user/.claude.json` copy stays read-only. Changes to Devin's `credentials.toml` can affect what later turns of that account use.
- Grok's provider-command sign-in can renew an access token without a refresh token. It can update `home/auth.json` in place. A refreshable `mcp_credentials.json` beside it also gets an individual file grant. The account's settings directory stays protected, so replacing either file by rename is unavailable.
- When Claude's `config/anthropic/` is mapped as a credential directory, the entire directory is writable.
- Every named Pi account gets a writable `home/`. Pi creates `auth.json` if missing and takes `auth.json.lock` even to read or reload a static key.
- OpenCode and MiMo Code get read-only access to the stored `home/auth.json` when it holds only API keys. If any provider in that file uses OAuth, token refresh needs write access to the file. That grant covers every entry in it. The separate `mcp-auth.json` keeps its own write grant.
- In OpenCode, a DigitalOcean API entry with bearer metadata cannot save router cache updates to a read-only `auth.json`. GitLab cannot save its instance URL backfill there either. Both updates are optional.
- Cursor can read the stored `home/cli-config.json` account display. The copy stays read-only unless another credential grants its parent. The CLI's own home remains writable.

A change left in a writable settings or credential file can run commands in a later turn. Choose which tasks can share a sign-in accordingly.

## Use an account

Add `@` and the account name to the agent spec: `claude@work/MODEL`. Without `@`, the agent runs as Local. You can also pick the account in the app and terminal pickers; see [Coding agents](agents.md) and [Nous](nous.md).

Humanize refuses unknown account names before anything runs:

![hmz chat start with -a claude@staging is refused: the chat names no claude account called staging](/shots/user-accounts-cli.svg)

Account changes take effect on the agent's next session. Running sessions keep the account they started with.

## In the app

Open **Settings**, then **Accounts**. The table lists each account by CLI, showing its name, sign-in method, the variable names it sets under **Sets**, and the model count and last check time under **Models**. Secret values are never shown. **Local** is listed under each CLI that has at least one named account. With no account at all, the page says **No account yet.** and **Add account** jumps to the form.

![Settings, Accounts in Humanize Desktop: Claude Code has the accounts personal and work, and Local, the sign-in made outside Humanize](/shots/user-accounts-list.svg)

Accounts belong to the daemon the app shows, which is named at the top of the page. **Batch apply** is disabled on this page and displays **Secrets stay put** because accounts cannot be copied across daemons. To use an account on another daemon, [switch to that daemon](daemons.md#switch-machines) and create the account there.

### Add an account

1. Under **New account**, select the **CLI** and a **Sign-in method**.
2. Type a **Name**, such as `work`.
3. Fill in the fields for that method. Empty fields with defaults show the default value they will use.
4. Click **Create**. The page displays `Made claude@work.` and adds the account to the table.

![The New account form: the sign-in method key is picked, the account is named work, the key is pasted, and Create adds it to the table](/shots/user-accounts-new.svg)

Methods marked `(at a terminal)` run the CLI's own sign-in. You cannot create them in the app, and **Create** is disabled. Create them in the terminal instead.

### Edit, refresh, copy, remove

Click **Edit** on a row to update its fields. Leave a field empty (**Unchanged**) to keep its current value, then click **Save**. To update an account created with the CLI's own sign-in, sign in again in the terminal.

![The edit form of the account work: one field, ANTHROPIC_API_KEY, showing Unchanged, with Save and Cancel](/shots/user-accounts-edit.svg)

Click **More options** on a row, or right-click it, for more actions:

| Item | What it does |
| --- | --- |
| **Refresh models** | Asks the CLI which models it can run with this account. |
| **Copy to** a CLI | Creates an account with the same name and credentials for another compatible CLI, replacing any existing account of that name. |
| **Remove** | Prompts for confirmation, then deletes the account and its credentials. |

![The More options menu of the account work: Refresh models, Copy to for each other CLI the key can run, and Remove](/shots/user-accounts-menu.svg)

**Copy to** appears only for CLIs that accept the same credentials; for example, an Anthropic API key also works with Pi or OpenCode. A copy of an account with an address keeps that address, so choose a model that the address serves. Not every copy that is offered can run: OpenCode and MiMo Code cannot use the key of a Qwen `coding-plan` or `token-plan` account under these variables. Subscription sign-ins live in a single CLI's store and cannot be copied. The **Local** row offers only **Refresh models**.

## In the terminal

Type `/settings accounts`. Accounts appear under a heading for each CLI, with `Local` listed last in each group. Press <kbd>/</kbd> to search the list.

The page lists and changes the accounts of the daemon that `/settings` manages, which is this machine's unless you choose another, through that daemon's methods: the page is handed the names of the variables an account sets, never their values, on this machine as on any other. Steps that need this machine's terminal or files run only on this machine's daemon: adding an account through the CLI's own sign-in, `Sign in again`, editing an account made by the CLI's own sign-in, and **Add CLI**. On another daemon's accounts the page says so instead.

![The Accounts page of the terminal interface: under claude, the accounts personal and work with their method and variable, then Local](/shots/user-accounts-terminal.svg)

### Add an account

1. Press <kbd>tab</kbd> and choose **Add account**.
2. Set `CLI` and `Sign-in method`, and type a `Name`.
3. Fill in the rows the method adds. Secrets appear as dots.
4. Toggle each `Also for <cli>` row to copy the account to other compatible CLIs. Installed CLIs start on, and a row warns `overwrites <cli>/<name>` when the copy would replace an account.
5. Choose **Done**. The line above **Done** previews the changes.

![The New account form in the terminal: the list of ways is opened, key is picked, the name and the key are answered, and the line over Done says it adds claude/work](/shots/user-accounts-terminal-add.svg)

The account is created immediately. If the method uses the CLI's own sign-in, that flow takes over the terminal until it finishes. Humanize then queries the CLI for the models available to the new account.

### Edit, sign in again, remove

Press <kbd>enter</kbd> on an account to open its menu.

| Item | What it does |
| --- | --- |
| `Edit` | Prompts for the setup fields again. Leave a field blank to keep its current value. For an account of variables of your own (`env`), the lines typed replace what it sets. For an account made by the CLI's own sign-in, editing signs it in again. The `Also for <cli>` rows update the copies for other CLIs. |
| `Sign in again` | For an account made by the CLI's own sign-in: runs that sign-in immediately, taking over the terminal until it finishes. Other accounts have no command to run; edit their settings instead. |
| **Remove** | Marks the account and its credentials for deletion. Choose **Keep account** to undo. |

![An account's menu in the terminal: Edit and Sign in again, then Remove, which marks the row as will be removed](/shots/user-accounts-terminal-menu.svg)

Edits and removals take effect when you choose **Save**. Until then, the row displays `edited` or `will be removed`.

Choose **Add CLI** on the same page to register your own ACP-compatible CLI; see [Gateways, LiteLLM and custom CLIs](gateways.md).

### Pick an account for an agent

1. Open the agent sheet from `/settings workspace` and **Default agent**, or from a role in `/flow`.
2. Set `CLI` first, then press <kbd>enter</kbd> on the `Account` row.

The **Pick an account** list opens. It starts with `Local`, followed by each account for that CLI, its sign-in method, and the variables it sets. If the CLI has no accounts, the list shows `No account yet.`.

![The list Pick an account in the terminal: Local is ticked, then personal and work, with the buttons Add account and Search](/shots/user-accounts-terminal-pick.svg)

To create an account from here, press <kbd>tab</kbd> and choose **Add account**. The form is for that CLI, so it has no `CLI` row, and it selects the new account for the agent as soon as you choose **Done**.

## From the command line

`hmz account` manages accounts through the daemon, for scripts and agents.

```sh
hmz account ways claude              # sign-in methods, and the answers each asks for
hmz account add claude work --way key --env ANTHROPIC_API_KEY
hmz account list
hmz account models claude work       # ask the CLI which models the account runs
hmz account copy claude work pi
hmz account rm claude work
```

Give a credential with `--env NAME`, which reads the environment variable `NAME` (or `--env NAME=VAR` for another variable), or with `--stdin NAME`, which reads standard input. `--set NAME=VALUE` is for answers that are not credentials, such as a URL or a region, and refuses a credential, because a command line is saved in shell history and visible to other processes. No command prints a credential.

`hmz account correct CLI NAME` changes the answers you give and keeps the rest. Sign-in methods that `ways` marks `(at a terminal)` run the CLI's own sign-in and can only be used from `/settings accounts`. See the [CLI reference](../reference/cli.md#hmz-account).

## Sign-in methods

Each CLI offers its own list of sign-in methods. The main kinds:

| Kind | Examples | What the account holds |
| --- | --- | --- |
| The CLI's own sign-in | `login`, `console`, `device` | The files the CLI writes when you sign in. Terminal only. |
| API key or token | `key`, `token`, `openai-key` | One secret, usually kept as an environment variable. Codex and MiniMax Code hand it to their own sign-in, so theirs are terminal only. |
| Gateway | `anthropic-gateway`, `openai-gateway`, `gemini-gateway` | The address and key of an endpoint that speaks a vendor's API. |
| Cloud | `bedrock`, `vertex`, `azure`, `foundry` | The profile, project, region or key of your cloud account. |
| Variables of your own | `env` | Any variables, typed as `NAME=VALUE` lines in the terminal form. The app's form asks nothing for this kind, so an account made there sets no variables. |

See [Agents and harnesses](../reference/agents.md) for the methods each CLI supports, and [Gateways, LiteLLM and custom CLIs](gateways.md) for gateway setup.

## Good to know

- Account names must start with a letter or digit and contain only letters, digits, `.`, `-`, and `_`. Names must be unique within each CLI.
- Accounts are stored in `$XDG_DATA_HOME/hmz/providers/<cli>/<name>/`, normally `~/.local/share/hmz/providers/<cli>/<name>/`.
- Running under an account swaps only the credentials. The CLI keeps its sessions, settings, and skills.
- During a turn under an account, Humanize unsets other credential variables from your shell, such as a stray `ANTHROPIC_API_KEY`, and the addresses that would lead the account's key elsewhere, such as `OPENAI_BASE_URL`. An address the account itself sets is kept.
- You can add a key account before installing its CLI. The account works once you install the CLI.
- On macOS, a turn or a sign-in under a named account fails for a CLI that stores credential files, which is every built-in CLI except `dsh`, `omp`, `qwen` and `litellm`. The error is `coganchor cog: nothing could supervise it: answering a program's paths needs Linux on x86-64 or aarch64`. Use Local on macOS, or run on Linux.
- On Linux, turns that mirror a workspace and named-account turns or sign-ins that redirect credential files can fail with `cannot start the supervisor in this PID namespace`. If `/proc/self/status` has no `NSpid` field, use Linux 4.1 or later with `CONFIG_PID_NS` enabled. If `/proc` is unreadable or belongs to another PID namespace, mount procfs at `/proc` for the cog's PID namespace or run Humanize outside the container or sandbox that created that namespace.
- On Linux, the programs the supervisor runs on this machine for those turns and sign-ins must use the native 64-bit system call interface, so 32-bit programs are not supported there. `clone3` and `io_uring_setup` fail with `ENOSYS`, as on a kernel without them, and a `clone` with `CLONE_UNTRACED` fails with `EPERM`.
- Qwen Code's own subscription sign-in (`qwen-subscription`, chosen in `qwen` with `/auth`) works only as the Local account; a named `qwen` account uses a key or a gateway. Qwen OAuth's free tier has been discontinued and is not offered.
- To manage accounts from Python, see [The Python SDK](../builder/sdk.md).
