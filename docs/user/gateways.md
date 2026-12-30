---
title: Gateways, LiteLLM and custom CLIs
description: Point a coding CLI at your own endpoint, use a bare model through LiteLLM as an agent, and add a CLI that speaks ACP.
---

# Gateways, LiteLLM and custom CLIs

Go beyond a CLI's built-in sign-in in three ways: point it at your own endpoint, run a bare model with no CLI, or add a custom CLI. The first is an [account](accounts.md) type, and the last two are harnesses.

![A gateway account sends the CLI to your endpoint with your URL and key, and the endpoint serves its models](/diagrams/user-gateways-1.svg)

## Point a CLI at your own endpoint

Create a gateway account to send a CLI's requests to your own URL and key instead of its vendor. The endpoint can be a proxy, router or another vendor that speaks the API named by the sign-in method.

| CLI | Gateway sign-in methods |
| --- | --- |
| `claude` | `anthropic-gateway`, `bedrock-gateway`, `vertex-gateway` |
| `codex` | `openai-gateway`; `ollama` and `lmstudio` for a model server on this machine |
| `agy` | `gemini-gateway`, `openai-gateway` |
| `dsh`, `kimi`, `pi`, `qwen`, `opencode`, `mimo` | `openai-gateway`, `anthropic-gateway`, `gemini-gateway` |
| `grok`, `mcode` | `openai-gateway`, `anthropic-gateway` |
| `cursor-agent` | `cursor-gateway` |
| `litellm` | `openai-gateway`, `anthropic-gateway` |
| `omp` | none |

Every method asks for a URL and key, except `ollama` and `lmstudio`, which ask for a URL only. Some CLIs also ask for a model name or API variant, and `vertex-gateway` asks for a project and region.

### In the app

1. Open **Settings**, then **Accounts**.
2. Under **New account**, pick the **CLI** and a gateway **Sign-in method**, then type a **Name**.
3. Fill in the fields that appear and click **Create**.

![Humanize Desktop, Settings, Accounts: anthropic-gateway is picked for Claude Code, the URL and key are filled in, Create is clicked and the account router is listed](/shots/user-gateways-app.svg)

The account list shows the variable names it sets, and never shows their values again.

### In the terminal

1. Type `/settings accounts` and press <kbd>enter</kbd> on **Add account**.
2. Set `CLI` and `Sign-in method`, fill in the added rows, and choose **Done**.

![The terminal's New account form with the sign-in method anthropic-gateway, which adds the rows ANTHROPIC_BASE_URL and ANTHROPIC_AUTH_TOKEN](/shots/user-gateways-terminal-form.svg)

You must create `mcode` gateway accounts in the terminal, because they run an `mcode` command.

### Use the account

Pick the account in the agent chip, or pass it after `@` on the command line with a model served by the endpoint:

```sh
hmz chat start -a claude@router/claude-haiku-4-5 "Where is the cart total computed?"
```

For most CLIs, Humanize reads the model list from the endpoint itself.

## Use a bare model as an agent

Pick **LiteLLM** as the harness in the agent chip, or pass `litellm` on the command line with a LiteLLM model name:

```sh
hmz chat start -a litellm/anthropic/claude-haiku-4-5:low "Summarise this plan in one line."
```

The `litellm` harness runs a bare model without a coding CLI. Each turn sends the conversation history as a chat completion. The model reads no files and runs no commands, which fits roles like a reviewer; its only tools are a flow's `mcp`-mode reflective tools, each answered by a request of its own. It needs the `litellm` extra of the `hmz` package.

Supported efforts are `high`, `medium`, `low`, `minimal` and `none`. Without an account, it reads the vendor's standard environment variables, such as `ANTHROPIC_API_KEY`, and sends the key to the address a variable such as `ANTHROPIC_BASE_URL` names, where one is exported. It reads no `.env` file: export the variables, or save the key as an account. With an account, write `litellm@NAME/MODEL`: the key goes to that account's own provider or gateway, whatever address the environment names, and goes alone: an exported `OPENAI_ORGANIZATION`, `OPENAI_PROJECT_ID` or `OPENAI_CUSTOM_HEADERS` is not used. To bill an organization or a project, save a key created in it. An account made by the method `bedrock` or `vertex` has no field for an address: to reach either at one of your own, such as a private endpoint, export `AWS_BEDROCK_RUNTIME_ENDPOINT` or `VERTEXAI_API_BASE` and use no account. Nor does such an account run while `USE_LITELLM_PROXY` is `true`: unset it, or use no account (see [Environment variables](../reference/environment.md)). In chat, every line is sent as plain text, so `/`, `!` and `@` have no special meaning. Humanize never picks `litellm` as the default agent.

See [Agent roles](../builder/agents.md) to declare a bare-model role in a flow.

## Add a CLI that speaks ACP

Add any coding agent that speaks the [Agent Client Protocol](https://github.com/agentclientprotocol/agent-client-protocol) over stdin and stdout by providing its start command. The app has no form for this: use the terminal or the settings file.

### In the terminal

1. Type `/settings accounts`.
2. Select **Add CLI** and press <kbd>enter</kbd>.
3. Type the start command in the `Command` row, such as `my-agent --acp`, and choose **Done**.

![The terminal interface: Add CLI is chosen on the Accounts page, the command my-agent --acp is typed, and the page says my-agent added as a backend](/shots/user-gateways-custom-cli.svg)

Humanize saves the CLI immediately for all folders and names it after the executable (`my-agent` here).

### In settings.toml

Add an entry under `clis` in `~/.config/hmz/settings.toml` to also declare what the CLI needs when a flow restricts it:

```toml
[clis.my-agent]
command = ["my-agent", "--acp"]
hosts = ["api.my-agent.example"]
state = ["~/.my-agent"]
```

| Key | Meaning |
| --- | --- |
| `command` | The command that starts it, word by word. |
| `hosts` | Hosts it may reach when a flow cuts the network, each a host name, an IP address or a URL. With none declared, such a flow refuses to run it. |
| `state` | Paths it writes its own state to, which stay writable under any permission. Its own program stays read-only there, as every CLI's does (see [What the fence holds](/user/sandbox#what-the-fence-holds)). |

An entry with only a command can be written as a list, `my-agent: [my-agent, --acp]`, which is what the terminal form saves. To remove a custom CLI, delete its entry under `clis`. A mistyped key such as `host`, and a `hosts` or `state` written as one string, are read fixed, and fixed in the file by its next write. Other mistakes are not fixed: choosing that CLI fails with an error naming the entry and what is wrong (see [`clis`](../reference/settings.md#clis)).

### Use it

Pick the added CLI in the **Harness** list of the agent chip, in the terminal's agent pickers, or with `-a`:

![The Harness list of the agent chip in the app, with Claude Code, DeepSeek Harness, LiteLLM and the added my-agent](/shots/user-gateways-harness.svg)

```sh
hmz chat start -a my-agent/default "Where is the cart total computed?"
```

![The command hmz chat start -a my-agent/default run in a terminal, and the added CLI's answer](/shots/user-gateways-chat.svg)

ACP does not set a model or effort, so the CLI uses its own configuration. The app shows the model as **As configured**. On the command line, pass any word after `/` to satisfy the model argument; Humanize does not send it.

## Good to know

- When a flow cuts the network, Humanize still allows the CLI to reach its gateway account's endpoint host.
- A coding CLI cannot run on a `litellm` account: to reach another vendor, point the CLI at an endpoint that speaks its API with a gateway account. An account made by a `litellm-` sign-in method in Humanize 0.3.0 or earlier is refused when an agent is set up with it; make it again by one of the CLI's own methods.
- A custom CLI cannot use the name of a built-in CLI, so `claude --acp` is refused.
- A custom CLI started through a launcher is named after the launcher: `npx my-agent` is added as `npx`.
- Humanize approves all permission requests from a custom CLI while keeping the outer sandbox active. Custom CLIs cannot be steered mid-turn, report no usage, and in chat receive every line as plain text.
- See [Coding agents](agents.md) for supported CLIs and [Nous](nous.md) for models, retries and fallback.
