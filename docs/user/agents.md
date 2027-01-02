---
title: Coding agents
description: See which coding agents Humanize drives, install one, and name an agent as CLI, account, model and effort on any interface.
---

# Coding agents

Humanize drives the coding agent CLIs installed on your machine, which it calls harnesses. It does not contain a model of its own.

![The nous chip of a new chat is opened, the harness is changed to Codex and a model is picked](/shots/user-agents-chip.svg)

## Install a coding agent

Humanize names an agent by its installed command and offers it when that command is on your `PATH`.

| Command | Name in the app | Also accepted on a command line | Install |
| --- | --- | --- | --- |
| `claude` | Claude Code | `claude-code` | `npm i -g @anthropic-ai/claude-code` |
| `codex` | Codex | | `npm i -g @openai/codex` |
| `agy` | Antigravity | `antigravity` | from its vendor |
| `cursor-agent` | Cursor CLI | `cursor-cli` | `curl https://cursor.com/install -fsS \| bash` |
| `devin` | Devin CLI | `devin-cli` | `curl -fsSL https://cli.devin.ai/install.sh \| bash` |
| `dsh` | DeepSeek Harness | `deepseek-harness` | none: Humanize installs it |
| `grok` | Grok Build | `grok-build`, `grokbuild` | `npm i -g @xai-official/grok` |
| `kimi` | Kimi Code | `kimi-code` | `npm i -g @moonshot-ai/kimi-code` |
| `mcode` | MiniMax Code | `minimax`, `minimax-code` | `npm i -g @minimax-ai/code` |
| `mimo` | MiMo Code | `mimocode`, `mimo-code` | `npm i -g @mimo-ai/cli && mimo --version` |
| `omp` | Oh My Pi | `oh-my-pi` | `curl -fsSL https://omp.sh/install \| sh` |
| `opencode` | OpenCode | | `npm i -g opencode-ai` |
| `pi` | Pi | | `npm i -g @earendil-works/pi-coding-agent` |
| `qwen` | Qwen Code | `qwen-code` | `npm i -g @qwen-code/qwen-code` |
| `litellm` | LiteLLM | | none: Humanize installs it |

Cursor became Grok Build in late 2026. `cursor-agent` runs either Cursor's own CLI or the `cursor-agent` command Grok Build installs (its installer from 2.0.9 on, or `cursor-agent update --channel grok`); Humanize tells them apart by where the command resolves to. With Grok Build's, the sign-in and sessions live in `~/.grok` and efforts are sent with `--effort`.

`dsh` and `litellm` are Python packages, not standalone programs. Humanize installs the packages `dsh`, `kimi` and `litellm` need with `uv` or `pip` the first time one of them runs a turn. There is no ready-made package of what `dsh` needs for Alpine, nor of what `dsh` or `litellm` needs for glibc older than 2.28. A turn whose packages cannot be installed fails with `HarnessNotInstalled`, as one of a CLI that is not installed does.

`kimi` needs Kimi Code 2.7.0 or later (tested with 2.9.1). With an older version, the first turn fails with a message that gives the command to upgrade.

Humanize detects OpenCode 1.x and 2.x on the machine running the agent. With OpenCode 2, each turn uses a private server in the session's workspace, under the same permissions as the CLI. OpenCode 2 supports file attachments but not `run --command` or `--pure`. MiMo Code uses its own CLI options independently of the installed OpenCode version.

`litellm` is a bare model with no shell or files, not a coding agent. See [Gateways, LiteLLM and custom CLIs](gateways.md) to use it or to add any other CLI that speaks the Agent Client Protocol.

After installing an agent, sign in once in its own CLI or add an account in Humanize. See [Accounts](accounts.md).

A fenced agent's CLI cannot update itself during a turn. Update it outside Humanize, by running it yourself or with its own update command. If a CLI downloads or unpacks part of itself the first time it runs after an install or an upgrade, as Grok Build's npm launcher does, run it once outside Humanize before its next fenced turn, or that turn fails when it cannot write there. Under Landlock, do the same for a CLI whose home holds nothing but its program before its first run, such as Kimi Code installed by its script. Oh My Pi instead unpacks its native addons into a folder of each fenced agent's own, once per agent. Where another machine runs the CLI itself, run it once there outside Humanize as well, Oh My Pi included: what it unpacks there is kept read-only only once it is there. Under Landlock, a CLI whose program lies inside its state cannot create entries directly in that state directory during a turn: see [How exclusions affect directories](/user/sandbox#how-exclusions-affect-directories).

## Check what each agent supports

Every agent can chat and fill a standard flow role. When a flow requires extra capabilities for a role, Humanize offers only the agents that support them.

| Agent | Steer a running turn | Its own goal command | Tools from the flow | Fork a session |
| --- | --- | --- | --- | --- |
| `claude`, `codex`, `kimi` | yes | yes | yes | yes |
| `pi`, `omp` | yes | no | yes | yes |
| `dsh` | no | yes | yes | no |
| `grok`, `opencode`, `mimo`, `qwen` | no | no | yes | yes |
| `agy`, `cursor-agent`, `devin`, `mcode` | no | no | yes | no |
| `litellm` | no | no | yes | yes |

See [Agents and harnesses](../reference/agents.md) for the full matrix, including hooks and web search.

## Name an agent

Write an agent as a single string called the agent spec. Every interface reads and stores this format.

![The parts of an agent spec: role, coding agent, account, model and effort](/diagrams/user-agents-1.svg)

| Part | Meaning | When left out |
| --- | --- | --- |
| `ROLE=` | The role of the flow this agent fills. | Required by `hmz run`. Not used by `hmz chat`. |
| `CLI` | The coding agent, by its command. | Required. |
| `@ACCOUNT` | The account its turns run as. See [Accounts](accounts.md). | The CLI runs as it is signed in on this machine. |
| `/MODEL` | The model, as the CLI spells it. | Required. |
| `:EFFORT` | How hard the model thinks. See [Effort and swarm mode](efforts.md). | The CLI uses its default. `:auto` means the same. |

A model name may contain `/` and `:`. Humanize reads the text after the last `:` as the effort when it is a plain word. For a model whose own name ends that way, write the effort explicitly, as in `qwen3:latest:auto`.

Instead of `CLI[@ACCOUNT]/MODEL[:EFFORT]`, you can write the name of a virtual nous such as `careful`. See [Nous: models, retries and fallback](nous.md).

## In the app

Pick an agent from the nous chip under the message box of a new chat or on each role of a new epic.

1. Click the chip to open its levels: **Harness**, **Account**, **Model** and **Effort**.
2. Click **Harness** and pick a coding agent. The menu advances to **Model**.
3. Pick a model, then set **Effort** if you want one.

The menu hides any level that has only one choice. **Harness** appears when at least two agents are installed, and **Account** appears when you add an account beyond the machine's own sign-in.

The app displays product names: `claude` reads as Claude Code, `claude-haiku-4-5` reads as Haiku 4.5, `xhigh` reads as Extra high, and an unset effort reads as Default. Unknown names appear as written. Point at the chip to see the raw spec string.

![The Model level of the chip lists Haiku 4.5 and Opus 4.1, with Other model and Refresh models under them](/shots/user-agents-models.svg)

The **Model** level shows the models the harness last reported. Click **Refresh models** to query the harness again, or click **Other model** to type a model name not on the list. When the list has more than ten models, use **Find a model** at the top to filter it.

If a harness lists no models, the menu shows **Not asked yet**, **Asking…** or **No models listed**. A model removed from the harness is marked as not listed, and a removed CLI is marked as not installed.

To refresh all harnesses at once, open **Settings**, pick **Nous**, and click **Scan**. To refresh a single account, open **Settings**, pick **Accounts**, and choose **Refresh models** under **More options**.

## In the terminal

In `hmz`, configure an agent on a sheet with four rows: `CLI`, `Account`, `Model` and `Effort`. Open this sheet in one of two ways:

1. Type `/settings workspace` and press <kbd>enter</kbd> on **Default agent** to set the default agent for new chats in the current directory.
2. Type `/flow`, pick a flow, and press <kbd>enter</kbd> on a role.

![In the terminal, the chat agent's sheet is opened, a coding agent is picked from the list, then a model](/shots/user-agents-terminal.svg)

Press <kbd>enter</kbd> on `CLI` to list your installed coding agents and the number of models each reported.

![The terminal lists the coding agents installed, each with its number of models](/shots/user-agents-terminal-clis.svg)

Press <kbd>enter</kbd> on `Model` to list the models and their supported efforts. Press <kbd>/</kbd> to search the list, or press <kbd>tab</kbd> and select **Refresh models** to re-query the CLI.

![The terminal lists the models of claude with their efforts, and a Refresh models button](/shots/user-agents-terminal-models.svg)

The terminal displays raw IDs rather than product names.

## From the command line

Pass `-a` to `hmz run` once per role, or join multiple roles with commas. Pass `-a` to `hmz chat start` with no role.

```sh
hmz run -f github.com/humanfia/basic-flows/goal -a worker=claude/claude-haiku-4-5:low -p budget.output_tokens=20000 "Add a discount code to checkout"
hmz run -f github.com/humanfia/basic-flows/rlar -a actor=claude/claude-opus-4-1:high,reviewer=codex@work/gpt-5 -p budget.cost=5 "Add a discount code to checkout"
hmz chat start -a claude/claude-haiku-4-5 "Where is checkout handled?"
```

![hmz run running the goal flow with its worker role on claude/claude-haiku-4-5:low](/shots/user-agents-exec.svg)

If you omit `-a`, `hmz chat start` uses the agent saved for the current directory.

An invalid spec stops the command before anything runs and prints the part to fix: an unknown CLI, a missing model, an `@` with no account name, a duplicate role, a role the flow does not declare or fills by itself, a required role left out, or an agent that lacks a capability the role requires.

![hmz run refuses a spec whose CLI is misspelled, and names the unknown CLI](/shots/user-agents-refused.svg)

## How Humanize caches model lists

Humanize queries each harness once per account and caches its model list locally so opening a picker never starts a CLI. For gateway accounts, Humanize queries the gateway instead; if the gateway does not respond, the cached list stays unchanged.

Three harnesses do not report all their models, so Humanize supplies built-in lists:

| Harness | Built-in models | When shown |
| --- | --- | --- |
| `dsh` | `deepseek-v4-flash`, `deepseek-v4-pro` | Before any query, and for accounts without a custom endpoint |
| `qwen` | `qwen3-coder-plus`, `qwen3-coder-flash` | Before any query, and for accounts without a custom endpoint |
| `mcode` | `minimax/MiniMax-M4`, `minimax/MiniMax-M3`, `minimax/MiniMax-M3.1-Flash` | Appended after the providers you added |

On startup, the daemon queries in the background every account it has never queried or last queried more than 7 days ago. Set `scan_harnesses = false` in [settings.toml](../reference/settings.md) to disable background scans. CLI queries time out after 180 seconds, and gateway queries time out after 20 seconds.

## Good to know

- If no coding agent is installed, the terminal says `hmz: No coding agent is installed.`.
- If no installed agent supports a flow role, the app shows **No harness installed here can fill it.**
- MiniMax Code needs version 0.8.1 or later. It runs with `--no-ptc`, so its tools show as themselves rather than inside one `run_code` script. If it answers with a different model than the one asked for, the chat shows a notice naming both. Its sessions stay in `~/.minimax/v2` by default.
- On macOS, a managed MiniMax Code installation can write its process records in `~/.minimax-code/.mcode-active/` under `workspace-write`. With an existing `auth/` directory, local turns use the account's own data directory and refresh lock, with a separate copy of `config.yaml` per turn. Keep `auth/` and `.mcode-active/` as real directories, not symlinks. MiniMax Code 0.9.2 cannot load flow-specific tools or skills from that config copy. Humanize refuses those turns before sending the prompt; use a separate data directory without `auth/` for an API-key account that needs them.
- If a CLI has reported no models yet, the terminal says so under its empty model list; select **Refresh models** to query it.
- When nothing is saved for a chat or a role, the terminal never selects `litellm` by itself, and selects `dsh` only when its key is set.
- In the terminal, changing `CLI` clears both `Account` and `Model`, and picking a model sets its highest effort unless the effort already set still applies.
