---
title: Environment variables
description: Look up every environment variable Humanize reads, what values it takes, and what Humanize sets for the programs it starts.
---

# Environment variables

This page lists every environment variable Humanize reads, and the ones it sets for the programs it starts. Variables read only by a harness for itself are omitted.

## Whose environment counts

Set run-related variables in the daemon's environment. The daemon starts flows and agents, not your window or terminal. Changes take effect the next time the daemon starts.

| Process | Environment it has |
| --- | --- |
| `hmz tui`, `hmz run`, `hmz chat`, `hmz-web` | The shell you ran it from. |
| The daemon | The environment of the first `hmz` that started it. With no terminal, `hmz-daemon serve` reads your login shell's environment, keeping the caller's `HUMANIZE_HOME` and XDG home and runtime directories, including unset variables. The installed service records those locations, and its `PATH`, at installation. |
| A run and its harnesses | The daemon's, with the changes listed under [Set by Humanize](#set-by-humanize). |
| Humanize Desktop | Your login shell's (`$SHELL -ilc`), not the one the app was opened with. |
| A harness on another machine | That machine's, with yours laid over it. See [What crosses to another machine](#what-crosses-to-another-machine). |

See [The daemon](../user/daemon.md).

## Humanize's own

An empty value counts as unset.

| Variable | Values | Default | Effect |
| --- | --- | --- | --- |
| `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_STATE_HOME`, `XDG_CACHE_HOME` | an absolute path | `~/.config`, `~/.local/share`, `~/.local/state`, `~/.cache` | Where Humanize keeps its settings, data, state and cache, each in a `hmz` folder. A relative path counts as unset. See [Files on disk](files.md). |
| `HUMANIZE_HOME` | a path | unset | Names the home of a release up to 0.3, which agents are kept out of as they are out of `~/.hmz`, and nothing else reads. Relative paths use the current directory. See [Files on disk](files.md#moving-from-hmz). |
| `HMZ_PYTHON` | an absolute path | unset | A Python of 3.13 or later: the one the daemon makes the environment of drivers on and, where it has `hmz-flowrt`, runs Python flows on, on its own machine. Coding agents, terminals and `!` commands have it as you set it. See [Flows and drivers](daemon.md#flows-and-drivers). |
| `HMZ_PYTHON_FOUND` | an absolute path | unset | Set by Humanize, not by you: where `HMZ_PYTHON` is unset, the Python that runs a flow whose command is `hmz-flowrt-worker`, and on which the environment of a Python flow is made where there is no `uv`. Nothing that runs under the daemon but its own hosts has it. |

Humanize reads no other variable of its own. What earlier releases read from a `HUMANIZE_*` variable is now a key of `settings.toml`, and Humanize hands its own programs what they need on their command line:

| Earlier variable | Setting now |
| --- | --- |
| `HUMANIZE_SENTRY` | `enable_sentry` |
| `HUMANIZE_RELEASES` | `releases` |
| `HUMANIZE_PRICES` | `prices` |
| `HUMANIZE_SCAN` | `scan_harnesses` |
| `HUMANIZE_SESSIONS` | `sessions_in_epic` |
| `HUMANIZE_WATCHDOG` | `watchdog` |
| `HUMANIZE_NAME` | `name` |
| `HUMANIZE_SSH_REUSE` | `ssh_reuse` |
| `HUMANIZE_COGANCHOR` | `coganchor` |

`HUMANIZE_SHADOWS`, `HUMANIZE_LOG`, `HUMANIZE_EASYTIER`, `HUMANIZE_EASYTIER_NODES` and the variables that gave `hmz internal anchor` its defaults are gone too: mirror records are always in `$XDG_STATE_HOME/hmz/shadows`, else `~/.local/state/hmz/shadows`, and the options of `coganchor cog` take their defaults from nothing but its command line. Humanize no longer runs EasyTier. `HUMANIZE_RENDEZVOUS` and `HUMANIZE_RENDEZVOUS_PORT`, and the settings `rendezvous.host` and `rendezvous.port` after them, are gone with the meeting point they named: two parts of `coganchor` that cannot dial each other are joined by the controller, over WebRTC or through a third part. See [Settings](settings.md).

## Desktop

| Variable | Effect |
| --- | --- |
| `SHELL` | The login shell the app queries for its environment. Default `/bin/zsh`; on Windows, the shell of your WSL account. If the shell does not answer within 5 seconds, the app uses its own environment. |
| `PATH`, `XDG_DATA_HOME` | Where the app finds and puts [the daemon's programs](../user/install.md#programs), as your login shell sets them: `hmz/programs/` in `XDG_DATA_HOME`, then `PATH`, to which the app adds `~/.local/bin`, `/opt/homebrew/bin` on macOS, `/usr/local/bin`, `/usr/bin`, and `/bin`. On Windows, those of WSL. |

The app reads no `HUMANIZE_HMZ`: the program it runs in place of the one it finds or installs is the key `hmz` of `config.json` in its data directory. See [Desktop app](desktop.md#the-hmz-connector-to-run).

## Terminal and display

| Variable | Values | Effect |
| --- | --- | --- |
| `NO_COLOR` | any non-empty value | Disables colour in command-line output, whatever the other variables say, and has the terminal interface use your terminal's own colours. |
| `TERM` | `dumb` | Disables colour, as with `NO_COLOR`. |
| `FORCE_COLOR` | non-empty and not `0` | Enables colour even when output is not a terminal. |
| `TEXTUAL_THEME` | a Textual theme name | The theme of the terminal interface, over `NO_COLOR` and the [theme you picked](../user/themes.md). `terminal` is your terminal's own colours. Ignores unknown names. |
| `COLORFGBG` | set by some terminals | Where the appearance is `auto`, the terminal interface shows the light side of its theme when this says the background is white, and else the dark side. |
| `LC_ALL`, `LC_MESSAGES`, `LANG` | a locale | The language of the terminal interface where [its settings](settings.md) name none: the first of the three that is set. |
| `TMUX`, `TERM_PROGRAM`, `LC_TERMINAL` | | In iTerm2 outside tmux (`TERM_PROGRAM` is `iTerm.app` or `LC_TERMINAL` is `iTerm2`, and `TMUX` is empty), `hmz` sets `TEXTUAL_DISABLE_KITTY_KEY=1` unless you set it, so input method text reaches the prompt. |
| `VISUAL`, `EDITOR` | a command | The editor the terminal interface uses to edit a file of an environment. `VISUAL` takes precedence. Default `vi`. |
| `DISPLAY`, `WAYLAND_DISPLAY` | | On Linux, `hmz-web` opens a browser only when one of these is set. Otherwise it prints the address. |

## System

| Variable | Effect |
| --- | --- |
| `HOME` | Your home directory, used for every `~` on this page. Where it is unset or empty, the daemon takes the home `/etc/passwd` has for you. On Linux, it asks `getent` for a user who is not in that file, as with LDAP or another directory service, and waits up to 5 seconds. Everything the daemon starts gets the home it found. Without a home, the daemon starts only if the XDG variables name all its directories. `hmz-connector` takes the home in `/etc/passwd` only where `HOME` is unset, and `/` where there is none. |
| `PATH` | Where Humanize finds harnesses. The daemon, its flow runners and `coganchor` drop the empty and relative entries of their `PATH`, which name the working directory or a directory relative to it, as they start, so no program that inherits their `PATH` gets them. A `PATH` that is unset, or left with no entry, becomes the system's standard search path. |
| `SHELL` | The login shell a daemon started with no terminal queries for its environment. Default: your account's shell, found as for `HOME`, else `/bin/sh`. |
| `LOGNAME`, `USER` | The name others see you by where [the setting `name`](settings.md) is empty. `LOGNAME` takes precedence. Default: your account's name, found as for `HOME`. |
| `UV_TOOL_BIN_DIR` | Added to the `PATH` of a daemon started with no terminal, along with `~/.local/bin`, `/opt/homebrew/bin`, `/usr/local/bin`, `/usr/bin`, and `/bin`. |
| `TMPDIR` | Where `XDG_RUNTIME_DIR` is unusable, the daemon socket and lock live in the caller's effective temporary directory. A headless daemon and its children keep that directory as `TMPDIR`. The installed service records the same fallback at installation. |
| `XDG_CONFIG_HOME` | Default `~/.config`. Where Humanize looks for harness configuration and credentials. |
| `XDG_RUNTIME_DIR` | Where it is an absolute path to a directory you own, holds the machine directory, `hmz`, with the daemon's socket and lock, so two `hmz` processes with different `XDG_RUNTIME_DIR` values reach different daemons. Also the parent directory for shared `ssh` connection sockets. Falls back to the temporary directory if unset. |
| `DOCKER_HOST` | The Docker daemon for a container target with no endpoint of its own. For a target with an endpoint, `docker` runs without `DOCKER_HOST`, `DOCKER_CONTEXT`, `DOCKER_TLS`, `DOCKER_TLS_VERIFY`, and `DOCKER_CERT_PATH`. |
| `GIT_SSH_COMMAND`, `GIT_SSH` | When neither is set, the `git` that backs up epics runs `ssh` with `BatchMode=yes` and `ConnectTimeout=20`. |
| `SSH_AUTH_SOCK`, `HTTPS_PROXY`, `HTTP_PROXY`, `ALL_PROXY`, `NO_PROXY`, `SSL_CERT_FILE`, `SSL_CERT_DIR`, `GIT_SSL_CAINFO` | Handed to the `git` that fetches flowverses, flows, drivers and skills and that backs up: the SSH agent that holds your key, your proxies, in capitals or in small letters, and the certificates you trust. |
| `HTTPS_PROXY`, `NO_PROXY`, `SSL_CERT_FILE`, `REQUESTS_CA_BUNDLE` | Also used by `hmz` itself as it fetches [the daemon's programs](../user/install.md#programs): the proxy, the hosts reached without it, and the file of the certificate authorities to trust, `SSL_CERT_FILE` before `REQUESTS_CA_BUNDLE`. With neither set, it trusts the public ones that come with `hmz`, not those of your system. |
| `GIT_CONFIG_GLOBAL`, `GIT_CONFIG_SYSTEM`, `XDG_RUNTIME_DIR`, `XDG_CACHE_HOME`, `DBUS_SESSION_BUS_ADDRESS`, `GNUPGHOME`, `PASSWORD_STORE_DIR`, `GH_CONFIG_DIR` | Handed to the same `git`: where its settings are, and where your credential helpers find a sign-in you saved. An `insteadOf` in those settings may send a flowverse, a flow, a driver or a skill to a mirror over any scheme those settings allow, plain `http` included; a server that redirects `git` to plain `http` is refused. |
| `GH_TOKEN`, `GITHUB_TOKEN` | Handed to the same `git`; for a repository [somebody else names](#repositories-somebody-else-names), only where it is at an `https` URL on `github.com` or below `ghe.com`. |
| `GIT_ASKPASS`, `SSH_ASKPASS`, `DISPLAY`, `WAYLAND_DISPLAY`, `XAUTHORITY`, `GH_ENTERPRISE_TOKEN`, `GITHUB_ENTERPRISE_TOKEN`, `GIT_CONFIG_COUNT`, `GIT_CONFIG_KEY_<n>`, `GIT_CONFIG_VALUE_<n>` | Handed to the same `git`, but never for a repository [somebody else names](#repositories-somebody-else-names). |
| `GIT_AUTHOR_NAME`, `GIT_AUTHOR_EMAIL`, `GIT_COMMITTER_NAME`, `GIT_COMMITTER_EMAIL` | Whose the commits of a backup are. |
| `CUDA_VISIBLE_DEVICES` | Narrows the GPUs a local or `ssh` environment reports, read on the machine the environment is on: a comma-separated list of indices or `GPU-` UUID prefixes. Set but empty means no GPU. Unset means every GPU `nvidia-smi` lists. |
| `WSL_DISTRO_NAME` | Set by WSL. When present, the daemon reports itself as running in that distribution, and translates a Windows path given for a `.hmzepic` file to [import](../user/export.md) with `wslpath -u`. No other path is translated. |

### Repositories somebody else names

A repository you name is fetched with whatever sign-in the daemon's environment gives, whichever of the variables above holds it. These are named by somebody else:

- a skill that a role of a flow names;
- what a ref of a fetched flowverse names, or of any flowverse your project's `.hmz/flows` names;
- a flowverse that your project's `.hmz/flows` names by a `git+` URL;
- a flow that a running flow loads by a `git+` ref;
- what a ref in a driver's repository names, where you installed the driver by a URL;
- what a driver's `dependencies` name by a `git+` URL, wherever the driver is;
- what a flow's `dependencies` name by a `git+` URL, whoever named the flow.

The refs of a directory or an archive on this machine that you added as a flowverse are yours, and so is a `git+` flow you start or install.

For a repository somebody else names, `git` runs with `core.askPass` empty and without `GIT_ASKPASS` and the others of its row above, and with `GH_TOKEN` and `GITHUB_TOKEN` only for an `https` URL on GitHub's own hosts, where files kept in Git LFS are then fetched from GitHub too, whatever server an `.lfsconfig` names. Where a driver's `dependencies` name a URL, the `uv` or `pip` that installs them is not given them either, and those two only where GitHub has every repository they name by a `git+` URL; they are then there for the submodules of those too. The `uv` or `pip` that installs a flow's `dependencies` is given none of them either, URL or not, on whichever machine it runs, and those two by the same rule. Where such a fetch fails, the message names the variables that were set and not given. These work for every repository:

- a credential helper or a proxy set in a git configuration file, and the proxy variables;
- `ssh`, with a key that has no passphrase or is in your agent.

To fetch a private repository somebody else names, set up a sign-in kept for its host:

- **GitHub**: run `gh auth setup-git`.
- **GitHub Enterprise**: with `GH_ENTERPRISE_TOKEN` and `GITHUB_ENTERPRISE_TOKEN` unset, run `gh auth login --hostname <host>`, then `gh auth setup-git --hostname <host>`.
- **Any other host**: set up a [git credential helper](https://git-scm.com/docs/gitcredentials) in a git configuration file.
- Or have its author name it by an `ssh` URL, with a key the host knows.
- Or name it yourself: start or install the flow by its own `git+` URL, or add the flowverse as your own, under another name, with `hmz flow source add`.

Then run `hmz flow source sync <name>` for a flowverse whose refs need it: what it found of them is kept until then. A skill fetched before stays as it is, with a warning in the log, until it can be fetched again.

## Harness homes

Humanize reads each harness's home variable to find its sessions, state, and credentials. When set, the home is the variable's value plus any listed subdirectory. When unset, Humanize uses the default. Each is its harness driver's profile (`home_var`, `home_in`, `home_dir`), in the driver's package under `packages/hmz-drivers/<harness>/`; a [harness driver](../builder/harness-drivers.md) of your own names its own.

| Harness | Variable | Subdirectory | Default |
| --- | --- | --- | --- |
| `claude` | `CLAUDE_CONFIG_DIR` | | `~/.claude` |
| `codex` | `CODEX_HOME` | | `~/.codex` |
| `agy` | none | | `~/.gemini/antigravity-cli` |
| `dsh` | `DSH_HOME` | | `~/.dsh` |
| `grok` | `GROK_HOME` | | `~/.grok` |
| `kimi` | `KIMI_CODE_HOME` | | `~/.kimi-code` |
| `pi` | `PI_CODING_AGENT_DIR` | | `~/.pi/agent` |
| `omp` | `PI_CODING_AGENT_DIR` | | `~/.omp/agent` |
| `qwen` | `QWEN_HOME` | | `~/.qwen` |
| `opencode` | `XDG_DATA_HOME` | `opencode` | `~/.local/share/opencode` |
| `mimo` | `XDG_DATA_HOME` | `mimocode` | `~/.local/share/mimocode` |
| `cursor-agent` | `CURSOR_CONFIG_DIR` | | `~/.cursor` |
| `mcode` | `MINIMAX_DATA_DIR` | | `~/.minimax` |
| `devin` | `XDG_DATA_HOME` | `devin` | `~/.local/share/devin` |

For `qwen`, Humanize also watches the settings files `QWEN_CODE_SYSTEM_SETTINGS_PATH` and `QWEN_CODE_SYSTEM_DEFAULTS_PATH` name, so a change to them reaches the next turn.

See [Agents and harnesses](agents.md) for harness names.

## Account variables

Harnesses read their keys and endpoints from the environment. Humanize uses these same variables in three ways.

### Endpoint

When set by an account (or by your shell when running without an account), Humanize reads the model list from this endpoint.

| Harness | Endpoint variable |
| --- | --- |
| `claude` | `ANTHROPIC_BASE_URL` |
| `codex` | `CODEX_PROVIDER_URL` |
| `agy` | `GOOGLE_GEMINI_BASE_URL` |
| `dsh` | `DEEPSEEK_BASE_URL` |
| `grok` | `GROK_XAI_API_BASE_URL` |
| `kimi` | `KIMI_MODEL_BASE_URL` |
| `pi` | `PI_GATEWAY_URL` |
| `qwen` | `OPENAI_BASE_URL` |
| `opencode` | `OPENCODE_GATEWAY_URL` |
| `mimo` | `MIMO_GATEWAY_URL` |
| `omp`, `cursor-agent`, `mcode`, `devin` | none |
| `litellm` | `LITELLM_GATEWAY_URL` |

### Hosts a sandboxed turn may reach

When the network is closed, a turn can still reach its harness's model and sign-in hosts. Humanize allows the host from the endpoint variable, plus the host from any variable in the list below ending in `_URL`, `_BASE`, `_HOST`, `_ENDPOINT`, `_ORIGIN`, or `_ISSUER`. There are exceptions: `ANTHROPIC_BEDROCK_BASE_URL` counts only with its switch, and `OPENAI_API_BASE` for `codex`, `opencode` and `mimo`, `AZURE_API_BASE` for `litellm`, and the search addresses of `omp` (`KIMI_SEARCH_BASE_URL`, `MOONSHOT_SEARCH_BASE_URL`, `STENCIL_SEARCH_URL` and `STENCIL_SPOTLIGHT_URL`) do not count. A host written without a port is reachable on ports 80 and 443 alone, so write the port into the `OLLAMA_HOST` of `omp`, such as `gpu-box:11434`. For `claude`, setting a cloud switch also allows that cloud's hosts:

| Switch | Region or resource | Override |
| --- | --- | --- |
| `CLAUDE_CODE_USE_BEDROCK` | `AWS_REGION`, default `us-east-1` | `ANTHROPIC_BEDROCK_BASE_URL` |
| `CLAUDE_CODE_USE_MANTLE` | `AWS_REGION`, default `us-east-1` | `ANTHROPIC_BEDROCK_MANTLE_BASE_URL` |
| `CLAUDE_CODE_USE_ANTHROPIC_AWS` | `AWS_REGION`, default `us-east-1` | `ANTHROPIC_AWS_BASE_URL` |
| `CLAUDE_CODE_USE_VERTEX` | `CLOUD_ML_REGION`, default `us-east5` | `ANTHROPIC_VERTEX_BASE_URL` |
| `CLAUDE_CODE_USE_ANTHROPIC_GOOGLE_CLOUD` | none | `ANTHROPIC_GOOGLE_CLOUD_BASE_URL` |
| `CLAUDE_CODE_USE_FOUNDRY` | `ANTHROPIC_FOUNDRY_RESOURCE` | `ANTHROPIC_FOUNDRY_BASE_URL` |

For `claude`, a switch is on as Claude Code reads it: `1`, `true`, `yes` or `on`. `CLAUDE_CODE_USE_FOUNDRY` also applies to `omp`. A region or resource must be a single DNS label.

For `agy`, `claude`, `codex`, `cursor-agent`, `devin`, `dsh`, `grok`, `kimi`, `mimo`, `omp`, `opencode`, `pi`, `qwen` and the ACP CLIs you add, only a variable of the turn's account, or of this machine where the turn has no account, opens a host. One that a flow sets on the turn's `harness_env` does not. Nor does one open a directory to write for `devin` under a permission: where a flow sets `XDG_CONFIG_HOME` or `DEVIN_SESSIONS_DIR` there, the directory it names needs a rule of the permission that lets it be written.

For `opencode` and `mimo`, Humanize also allows the `baseURL` of the model's provider in the CLI's own configuration: the files under `XDG_CONFIG_HOME`, the file `OPENCODE_CONFIG` or `MIMOCODE_CONFIG` names, and the text in `OPENCODE_CONFIG_CONTENT` or `MIMOCODE_CONFIG_CONTENT`. These variables too count only from the account or this machine. A file in the directory the turn works in opens no host, unless your home is in that directory, and neither does one named by a relative path.

For `pi` and `omp`, Humanize also allows the `baseUrl` of the model's provider in `models.json` (`models.yml` or `models.yaml` for `omp`) in the CLI's home. Such a file in the directory the turn works in opens no host, unless your home is in that directory.

For these four, such a host stays closed while something else, such as a variable a flow sets or a file of the project, has the CLI call another.

See [The sandbox](../user/sandbox.md).

### Removed under an account

When a turn runs under an [account](../user/accounts.md), Humanize strips the variables below before applying the account's own variables. A key exported in your shell profile never overrides the account, and an address of the list exported there, such as `OPENAI_BASE_URL`, never leads the account's key elsewhere. To send an account's turns to a proxy, put the address into the account: with a [gateway method](../user/gateways.md), or with the method `env` as another `NAME=VALUE` line. A turn without an account keeps your shell's variables.

```text
claude
  ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN ANTHROPIC_AWS_API_KEY ANTHROPIC_AWS_BASE_URL
  ANTHROPIC_AWS_WORKSPACE_ID ANTHROPIC_BASE_URL ANTHROPIC_BEDROCK_BASE_URL
  ANTHROPIC_BEDROCK_MANTLE_BASE_URL ANTHROPIC_CONFIG_DIR ANTHROPIC_CUSTOM_HEADERS
  ANTHROPIC_DEFAULT_FABLE_MODEL ANTHROPIC_DEFAULT_HAIKU_MODEL ANTHROPIC_DEFAULT_MODEL
  ANTHROPIC_DEFAULT_OPUS_MODEL ANTHROPIC_DEFAULT_SONNET_MODEL ANTHROPIC_FEDERATION_RULE_ID
  ANTHROPIC_FOUNDRY_API_KEY ANTHROPIC_FOUNDRY_AUTH_TOKEN ANTHROPIC_FOUNDRY_BASE_URL
  ANTHROPIC_FOUNDRY_RESOURCE ANTHROPIC_GOOGLE_CLOUD_BASE_URL ANTHROPIC_GOOGLE_CLOUD_LOCATION
  ANTHROPIC_GOOGLE_CLOUD_PROJECT ANTHROPIC_GOOGLE_CLOUD_WORKSPACE_ID
  ANTHROPIC_IDENTITY_TOKEN ANTHROPIC_IDENTITY_TOKEN_FILE ANTHROPIC_MODEL
  ANTHROPIC_OAUTH_TOKEN ANTHROPIC_ORGANIZATION_ID ANTHROPIC_PROFILE ANTHROPIC_SCOPE
  ANTHROPIC_SERVICE_ACCOUNT_ID ANTHROPIC_SMALL_FAST_MODEL ANTHROPIC_VERTEX_BASE_URL
  ANTHROPIC_VERTEX_PROJECT_ID ANTHROPIC_WORKSPACE_ID AWS_BEARER_TOKEN_BEDROCK AWS_PROFILE
  AWS_REGION CLAUDE_CODE_API_KEY_FILE_DESCRIPTOR CLAUDE_CODE_OAUTH_REFRESH_TOKEN
  CLAUDE_CODE_OAUTH_TOKEN CLAUDE_CODE_OAUTH_TOKEN_FILE_DESCRIPTOR
  CLAUDE_CODE_SKIP_ANTHROPIC_AWS_AUTH CLAUDE_CODE_SKIP_ANTHROPIC_GOOGLE_CLOUD_AUTH
  CLAUDE_CODE_SKIP_BEDROCK_AUTH CLAUDE_CODE_SKIP_FOUNDRY_AUTH CLAUDE_CODE_SKIP_MANTLE_AUTH
  CLAUDE_CODE_SKIP_VERTEX_AUTH CLAUDE_CODE_SUBAGENT_MODEL CLAUDE_CODE_SUBAGENT_MODEL_FORCE
  CLAUDE_CODE_USE_ANTHROPIC_AWS CLAUDE_CODE_USE_ANTHROPIC_GOOGLE_CLOUD
  CLAUDE_CODE_USE_BEDROCK CLAUDE_CODE_USE_FOUNDRY CLAUDE_CODE_USE_GATEWAY
  CLAUDE_CODE_USE_MANTLE CLAUDE_CODE_USE_VERTEX CLAUDE_CODE_WORKFLOW_SUBAGENT_MODEL
  CLOUD_ML_REGION

agy
  AGY_ADC_AUTH AGY_LLM_GATEWAY_API_KEY AGY_LLM_GATEWAY_CA_CERT AGY_LLM_GATEWAY_HEADERS
  AGY_LLM_GATEWAY_MODELS AGY_LLM_GATEWAY_PROXY_URL AGY_LLM_GATEWAY_URL
  AGY_LLM_GATEWAY_WIRE_PROTOCOL CLOUD_CODE_URL GEMINI_API_KEY GOOGLE_API_KEY
  GOOGLE_APPLICATION_CREDENTIALS GOOGLE_GEMINI_BASE_URL

codex
  AWS_BEARER_TOKEN_BEDROCK AWS_PROFILE AWS_REGION AZURE_OPENAI_API_KEY
  AZURE_OPENAI_API_VERSION AZURE_OPENAI_BASE_URL CODEX_ACCESS_TOKEN CODEX_API_KEY
  CODEX_AUTHAPI_BASE_URL CODEX_OSS_BASE_URL CODEX_PROVIDER_KEY CODEX_PROVIDER_URL
  OPENAI_API_BASE OPENAI_API_KEY OPENAI_BASE_URL OPENAI_FEDERATION_RULE_ID
  OPENAI_IDENTITY_TOKEN_FILE

dsh
  DEEPSEEK_API_KEY DEEPSEEK_BASE_URL DEEPSEEK_SEARCH_BASE_URL DSH_GATEWAY_API

grok
  GROK_AUTH GROK_AUTH_PATH GROK_AUTH_PROVIDER_COMMAND GROK_AUTH_PROVIDER_LABEL
  GROK_AUTH_TOKEN_TTL GROK_CLI_CHAT_PROXY_BASE_URL GROK_CODE_XAI_API_KEY GROK_CONFIG
  GROK_CONFIG_PATH GROK_DEFAULT_MODEL GROK_GATEWAY_API_BACKEND GROK_MODELS_BASE_URL
  GROK_MODELS_LIST_URL GROK_OAUTH2_CLIENT_ID GROK_OAUTH2_ISSUER GROK_OIDC_AUDIENCE
  GROK_OIDC_CLIENT_ID GROK_OIDC_ISSUER GROK_OIDC_SCOPES GROK_XAI_API_BASE_URL XAI_API_KEY

kimi
  KIMI_API_KEY KIMI_BASE_URL KIMI_CODE_BASE_URL KIMI_CODE_CUSTOM_HEADERS
  KIMI_CODE_OAUTH_HOST KIMI_MODEL_ADAPTIVE_THINKING KIMI_MODEL_API_KEY KIMI_MODEL_BASE_URL
  KIMI_MODEL_CAPABILITIES KIMI_MODEL_DISPLAY_NAME KIMI_MODEL_MAX_COMPLETION_TOKENS
  KIMI_MODEL_MAX_CONTEXT_SIZE KIMI_MODEL_MAX_OUTPUT_SIZE KIMI_MODEL_MAX_TOKENS
  KIMI_MODEL_NAME KIMI_MODEL_PROVIDER_TYPE KIMI_MODEL_REASONING_KEY KIMI_MODEL_TEMPERATURE
  KIMI_MODEL_THINKING_EFFORT KIMI_MODEL_THINKING_KEEP KIMI_MODEL_TOP_P KIMI_OAUTH_HOST
  KIMI_REGION KIMI_REGISTRY_API_KEY MOONSHOT_API_KEY

pi
  AI_GATEWAY_API_KEY ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN ANTHROPIC_OAUTH_TOKEN
  ANT_LING_API_KEY AWS_ACCESS_KEY_ID AWS_BEARER_TOKEN_BEDROCK AWS_PROFILE AWS_REGION
  AWS_SECRET_ACCESS_KEY AZURE_OPENAI_API_KEY AZURE_OPENAI_API_VERSION AZURE_OPENAI_BASE_URL
  AZURE_OPENAI_DEPLOYMENT_NAME_MAP AZURE_OPENAI_RESOURCE_NAME BASETEN_API_KEY
  CEREBRAS_API_KEY CLAUDE_CODE_OAUTH_TOKEN CLOUDFLARE_ACCOUNT_ID CLOUDFLARE_API_KEY
  CLOUDFLARE_GATEWAY_ID COPILOT_GITHUB_TOKEN DEEPSEEK_API_KEY FIREWORKS_API_KEY
  GCLOUD_PROJECT GEMINI_API_KEY GOOGLE_API_KEY GOOGLE_CLOUD_API_KEY GOOGLE_CLOUD_LOCATION
  GOOGLE_CLOUD_PROJECT GROK_CODE_XAI_API_KEY GROQ_API_KEY HF_TOKEN KIMI_API_KEY META_API_KEY
  MINIMAX_API_KEY MINIMAX_CN_API_KEY MISTRAL_API_KEY MOONSHOT_API_KEY NVIDIA_API_KEY
  OPENAI_API_KEY OPENCODE_API_KEY OPENROUTER_API_KEY PI_GATEWAY_API PI_GATEWAY_KEY
  PI_GATEWAY_MODEL PI_GATEWAY_URL QWEN_TOKEN_PLAN_API_KEY QWEN_TOKEN_PLAN_CN_API_KEY
  RADIUS_API_KEY TOGETHER_API_KEY TYPESAFE_API_KEY XAI_API_KEY XIAOMI_API_KEY
  XIAOMI_TOKEN_PLAN_AMS_API_KEY XIAOMI_TOKEN_PLAN_CN_API_KEY XIAOMI_TOKEN_PLAN_SGP_API_KEY
  ZAI_API_KEY ZAI_CODING_CN_API_KEY

omp
  ABLITERATION_API_KEY AIAND_API_KEY AIAND_BASE_URL AIMLAPI_API_KEY AI_GATEWAY_API_KEY
  ALIBABA_CODING_PLAN_API_KEY ALIBABA_TOKEN_PLAN_API_KEY ANTHROPIC_API_KEY
  ANTHROPIC_BASE_URL ANTHROPIC_CUSTOM_HEADERS ANTHROPIC_FOUNDRY_API_KEY
  ANTHROPIC_OAUTH_TOKEN AWS_ACCESS_KEY_ID AWS_BEARER_TOKEN_BEDROCK AWS_PROFILE AWS_REGION
  AWS_SECRET_ACCESS_KEY AZURE_OPENAI_API_KEY AZURE_OPENAI_BASE_URL
  AZURE_OPENAI_RESOURCE_NAME BAILIAN_TOKEN_PLAN_API_KEY BASETEN_API_KEY BIFROST_API_KEY
  BIFROST_BASE_URL BIGMODEL_API_KEY CEREBRAS_API_KEY CHARM_HYPER_API_KEY
  CLAUDE_CODE_OAUTH_TOKEN CLAUDE_CODE_USE_FOUNDRY CLINE_API_KEY
  CLOUDFLARE_AI_GATEWAY_API_KEY CLOUDSDK_AUTH_ACCESS_TOKEN COMMAND_CODE_API_KEY
  COPILOT_GITHUB_TOKEN COREWEAVE_API_KEY COREWEAVE_PROJECT CURSOR_ACCESS_TOKEN
  DEEPINFRA_API_KEY DEEPSEEK_API_KEY DEVIN_API_KEY FIREPASS_API_KEY FIREWORKS_API_KEY
  FOUNDRY_BASE_URL FUGU_API_KEY FUGU_BASE_URL GEMINI_API_KEY GITLAB_TOKEN GMI_API_KEY
  GOOGLE_API_KEY GOOGLE_APPLICATION_CREDENTIALS GOOGLE_CLOUD_ACCESS_TOKEN
  GOOGLE_CLOUD_API_KEY GOOGLE_CLOUD_LOCATION GOOGLE_CLOUD_PROJECT GOOGLE_VERTEX_LOCATION
  GROK_CODE_XAI_API_KEY GROQ_API_KEY HF_TOKEN HUGGINGFACE_HUB_TOKEN HYPER_API_KEY
  KILO_API_KEY KIMI_API_KEY KIMI_CODE_BASE_URL KIMI_CODE_GLOBAL_API_KEY KIMI_SEARCH_API_KEY
  KIMI_SEARCH_BASE_URL LITELLM_API_KEY LITELLM_BASE_URL LLAMA_CPP_API_KEY LLAMA_CPP_BASE_URL
  LM_STUDIO_API_KEY LM_STUDIO_BASE_URL META_API_KEY MINIMAX_API_KEY MINIMAX_CODE_API_KEY
  MINIMAX_CODE_CN_API_KEY MISTRAL_API_KEY MODAL_BASE_URL MODAL_PROXY_TOKEN MODEL_API_KEY
  MOONSHOT_API_KEY MOONSHOT_BASE_URL MOONSHOT_SEARCH_API_KEY MOONSHOT_SEARCH_BASE_URL
  NANO_GPT_API_KEY NOVITA_API_KEY NVIDIA_API_KEY OLLAMA_API_KEY OLLAMA_BASE_URL
  OLLAMA_CLOUD_API_KEY OLLAMA_HOST OMP_AUTH_BROKER_TOKEN OMP_AUTH_BROKER_URL OPENAI_API_KEY
  OPENAI_CODEX_OAUTH_TOKEN OPENCODE_API_KEY OPENROUTER_API_KEY OTARI_API_KEY OTARI_BASE_URL
  QIANFAN_API_KEY QWEN_OAUTH_TOKEN QWEN_PORTAL_API_KEY SAKANA_API_KEY SAKANA_BASE_URL
  SILICONFLOW_API_KEY SILICONFLOW_CN_API_KEY STENCIL_API_KEY STENCIL_CLOUD_URL
  STENCIL_SEARCH_URL STENCIL_SPOTLIGHT_URL SYNTHETIC_API_KEY TOGETHER_API_KEY
  TYPESAFE_API_KEY TYPESAFE_BASE_URL UMANS_AI_CODING_PLAN_API_KEY VENICE_API_KEY
  VERCEL_AI_GATEWAY_API_KEY VLLM_API_KEY WAFER_SERVERLESS_API_KEY WANDB_API_KEY XAI_API_KEY
  XAI_BASE_URL XAI_OAUTH_TOKEN XIAOMI_API_KEY XIAOMI_TOKEN_PLAN_AMS_API_KEY
  XIAOMI_TOKEN_PLAN_CN_API_KEY XIAOMI_TOKEN_PLAN_SGP_API_KEY YOLO_AUTO_API_KEY ZAI_API_KEY
  ZENMUX_API_KEY ZHIPU_API_KEY

qwen
  ANTHROPIC_API_KEY ANTHROPIC_BASE_URL ANTHROPIC_MODEL BAILIAN_CODING_PLAN_API_KEY
  BAILIAN_TOKEN_PLAN_API_KEY GEMINI_API_KEY GEMINI_MODEL GOOGLE_API_KEY
  GOOGLE_CLOUD_LOCATION GOOGLE_CLOUD_PROJECT GOOGLE_GEMINI_BASE_URL
  GOOGLE_GENAI_USE_VERTEXAI GOOGLE_MODEL GOOGLE_VERTEX_BASE_URL OPENAI_API_BASE
  OPENAI_API_KEY OPENAI_BASE_URL OPENAI_MODEL QWEN_API_KEY QWEN_BASE_URL QWEN_CODE_MODEL
  QWEN_DEFAULT_AUTH_TYPE QWEN_MODEL QWEN_OAUTH_MODELS

opencode
  ANTHROPIC_API_KEY ANTHROPIC_BASE_URL AWS_BEARER_TOKEN_BEDROCK AWS_PROFILE AWS_REGION
  AZURE_API_KEY AZURE_RESOURCE_NAME DEEPSEEK_API_KEY GEMINI_API_KEY GITHUB_TOKEN
  GOOGLE_API_KEY GOOGLE_CLOUD_LOCATION GOOGLE_CLOUD_PROJECT GOOGLE_GENERATIVE_AI_API_KEY
  GOOGLE_VERTEX_LOCATION GOOGLE_VERTEX_PROJECT GROK_CODE_XAI_API_KEY MISTRAL_API_KEY
  OPENAI_API_BASE OPENAI_API_KEY OPENAI_BASE_URL OPENCODE_API_KEY OPENCODE_AUTH_CONTENT
  OPENCODE_CONFIG_CONTENT OPENCODE_GATEWAY_KEY OPENCODE_GATEWAY_MODEL OPENCODE_GATEWAY_NPM
  OPENCODE_GATEWAY_URL OPENCODE_WELLKNOWN OPENROUTER_API_KEY XAI_API_KEY

mimo
  ANTHROPIC_API_KEY ANTHROPIC_BASE_URL AWS_BEARER_TOKEN_BEDROCK AWS_PROFILE AWS_REGION
  AZURE_API_KEY AZURE_RESOURCE_NAME DEEPSEEK_API_KEY GOOGLE_CLOUD_PROJECT
  GOOGLE_GENERATIVE_AI_API_KEY GOOGLE_VERTEX_LOCATION GROK_CODE_XAI_API_KEY
  MIMOCODE_AUTH_CONTENT MIMOCODE_CONFIG_CONTENT MIMO_API_KEY MIMO_GATEWAY_API
  MIMO_GATEWAY_KEY MIMO_GATEWAY_MODEL MIMO_GATEWAY_URL OPENAI_API_BASE OPENAI_API_KEY
  OPENAI_BASE_URL OPENROUTER_API_KEY XAI_API_KEY XIAOMI_API_KEY

cursor-agent
  CURSOR_API_BASE_URL CURSOR_API_ENDPOINT CURSOR_API_KEY CURSOR_API_URL CURSOR_AUTH_TOKEN
  CURSOR_LOCAL_AGENT_API_KEY GROK_AUTH GROK_AUTH_PATH GROK_AUTH_PROVIDER_COMMAND
  GROK_AUTH_PROVIDER_LABEL GROK_AUTH_TOKEN_TTL GROK_CLI_CHAT_PROXY_BASE_URL
  GROK_CODE_XAI_API_KEY GROK_CONFIG GROK_CONFIG_PATH GROK_DEFAULT_MODEL
  GROK_GATEWAY_API_BACKEND GROK_MODELS_BASE_URL GROK_MODELS_LIST_URL GROK_OAUTH2_CLIENT_ID
  GROK_OAUTH2_ISSUER GROK_OIDC_AUDIENCE GROK_OIDC_CLIENT_ID GROK_OIDC_ISSUER
  GROK_OIDC_SCOPES GROK_XAI_API_BASE_URL XAI_API_KEY

mcode
  MAVIS_REGION MCODE_API_BASE_URL MCODE_AUTH_BASE_URL MCODE_AUTH_PROVIDER MCODE_CLIENT_ID
  MCODE_GATEWAY_FORMAT MCODE_GATEWAY_MODEL MCODE_GATEWAY_URL MCODE_PROVIDER_API_KEY
  MCODE_REGION MINIMAX_API_KEY MINIMAX_CN_API_KEY MINIMAX_PROFILE

devin
  DEVIN_API_URL DEVIN_MODEL DEVIN_PERMISSION_MODE DEVIN_WEBAPP_URL WINDSURF_API_KEY
  WINDSURF_API_SERVER_URL

litellm
  ANTHROPIC_API_KEY AWS_PROFILE AWS_REGION_NAME AZURE_API_BASE AZURE_API_KEY
  AZURE_API_VERSION DEEPSEEK_API_KEY GEMINI_API_KEY GOOGLE_API_KEY GROK_CODE_XAI_API_KEY
  GROQ_API_KEY LITELLM_GATEWAY_API LITELLM_GATEWAY_KEY LITELLM_GATEWAY_URL MISTRAL_API_KEY
  OPENAI_API_KEY OPENROUTER_API_KEY VERTEXAI_LOCATION VERTEXAI_PROJECT XAI_API_KEY
```

`litellm` is a model called from its driver's own process, not a CLI: nothing is stripped, and the account's key, address and other answers are passed with each call instead. An account's key is sent alone: `OPENAI_ORGANIZATION`, `OPENAI_ORG_ID`, `OPENAI_PROJECT_ID`, `OPENAI_CUSTOM_HEADERS`, `AZURE_OPENAI_AD_TOKEN` and an Azure sign-in (`AZURE_CLIENT_ID`, `AZURE_USERNAME`, `AZURE_PASSWORD`) are not used under one, and a `bedrock` account signs in as its AWS profile, not with `AWS_BEARER_TOKEN_BEDROCK`. A few variables LiteLLM puts before any account, so a turn under an account fails, and names the variable, before anything is sent while one of these is set (`AWS_ROLE_NAME`, `AWS_CREDENTIAL_FILE` and the two of a container even if they are empty):

| Variable | Accounts it stops |
| --- | --- |
| `USE_LITELLM_PROXY`, at `true` | all: it would send every call to a proxy |
| `AWS_ROLE_NAME` | `bedrock` |
| `ANTHROPIC_AWS_API_KEY`, `AWS_BEARER_TOKEN_BEDROCK` | `bedrock`, for a model spelled `bedrock/claude_platform/...` |
| `AWS_BEARER_TOKEN_BEDROCK` | `bedrock`, for a model LiteLLM calls through OpenAI's Responses API: an OpenAI model spelled `bedrock/responses/...`, and most of them spelled `bedrock/bedrock_mantle/...` |
| `AWS_CREDENTIAL_FILE` | `bedrock`, for an AWS profile that has no sign-in of its own |
| `BOTO_CONFIG` | the same, where the file it names holds AWS keys |
| `AWS_CONTAINER_CREDENTIALS_FULL_URI`, `AWS_CONTAINER_CREDENTIALS_RELATIVE_URI` | `bedrock`, for an AWS profile that has no sign-in of its own; one with a `role_arn` and `credential_source = EcsContainer` goes on |
| `AWS_EC2_METADATA_SERVICE_ENDPOINT`, unless `AWS_EC2_METADATA_DISABLED` is `true` | the same; one with a `role_arn` and `credential_source = Ec2InstanceMetadata` goes on |
| `VERTEXAI_CREDENTIALS` | `vertex`: name the file in `GOOGLE_APPLICATION_CREDENTIALS` instead |

Unset the variable, or use no account to run as it says.

Nor does an exported address lead such a turn: `AWS_BEDROCK_RUNTIME_ENDPOINT` and `VERTEXAI_API_BASE` apply to a turn without an account alone, as an account made by the methods `bedrock` and `vertex` has no field for an address.

A `litellm` turn calls an endpoint on this machine, such as `http://127.0.0.1:8000/v1`, directly, past the proxy `HTTP_PROXY`, `HTTPS_PROXY` or `ALL_PROXY` names. While one of them names a SOCKS proxy, LiteLLM itself does not load unless the `socksio` package is installed.

## Set by Humanize

Humanize sets these variables for the programs it starts. A token, a mirror directory and the tools a flow gives `pi` never travel in a variable: a token goes on a pipe or in a file only you can read, a mirror directory and the tools on the program's command line.

| Variable | Set for | Value |
| --- | --- | --- |
| `HUMANIZE` | a harness started through `coganchor cog` | Humanize's version |
| `HUMANIZE_TARGET` | the same | the target |
| `HUMANIZE_WORKSPACE` | the same | the workspace as the target names it |
| `HUMANIZE_AICHAN_LINK` | [Ai-chan](../user/ai-chan.md)'s conversation, which refuses to start without it | the path of her scoped link to the daemon |
| `HMZ_FLOW_CALLBACK` | a flow | the token and the socket it talks to its host with |
| the account's variables | every turn, sign-in, and model listing under an account | as the account holds them |
| `CLAUDE_CODE_DISABLE_AUTO_MEMORY`, `CLAUDE_CODE_NO_MODEL_FALLBACK` | every `claude` turn | `1` |
| `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS` | every `claude` turn | `1` unless the account or, if unset there, the daemon sets `0`, `false`, `no` or `off` (case-insensitive). These enable [background tasks](agents.md#claude-background-tasks). |
| `ANTHROPIC_DEFAULT_OPUS_MODEL`, `ANTHROPIC_DEFAULT_SONNET_MODEL`, `ANTHROPIC_DEFAULT_HAIKU_MODEL`, `ANTHROPIC_SMALL_FAST_MODEL`, `CLAUDE_CODE_SUBAGENT_MODEL` | every `claude` turn sent to an `ANTHROPIC_BASE_URL` (not a cloud) on a model that is not Anthropic's (`opusplan` is left alone), when `claude` starts on this machine (not under a native placement or a harness on another machine, which start in an environment of that machine's own); given in the turn's `--settings`, which outranks the user's own settings | what the turn's environment sets for each, and otherwise the agent's model (`ANTHROPIC_SMALL_FAST_MODEL`: the Haiku family's), so subagents and Claude Code's own small requests run on it; a family whose alias the environment names as `CLAUDE_CODE_SUBAGENT_MODEL`, such as `sonnet`, is left as Claude Code makes it |
| `CLAUDE_CODE_SUBAGENT_MODEL_FORCE` | the same turns, unless the turn's environment sets `CLAUDE_CODE_SUBAGENT_MODEL` itself | `1`, so a subagent definition or an `Agent` call that names another model runs on the agent's |
| `GROK_FOLDER_TRUST` | every `grok` turn | `0` |
| `GROK_MEMORY` | `grok` turns of a flow | `0`, which turns off Grok Build's memory, or `1` for an agent whose memory the flow keeps |
| `DSH_PERMISSION_MODE`, `DSH_HOME` | every `dsh` turn | `danger-full-access`; the home Humanize keeps for the agent |
| `PKG_NATIVE_CACHE_PATH` | `dsh` turns inside the sandbox | the sandbox's scratch directory |
| `OPENCODE_PERMISSION`, `MIMOCODE_PERMISSION` | `opencode` and `mimo` turns with a sandbox or a web search setting | the tool permissions that follow from them, as JSON |
| `MIMOCODE_CONFIG_CONTENT` | `mimo` turns of a flow, and `mimo` turns offered a flow's tools or skills | its configuration, as JSON: what you exported, with the flow's tools and skills added and, in a flow, `memory.disable_write` on |
| `MIMOCODE_DISABLE_CLAUDE_CODE` | `mimo` turns whose sandbox cannot read `~/.claude.json` | `1` |
| `MIMOCODE_ENABLE_EXA` | `mimo` turns of an agent allowed to search the web | `1`, which turns on its `websearch` and `codesearch` tools |
| `OPENCODE_DB`, `MIMOCODE_DB` | every `opencode` and `mimo` turn | `opencode.db` and `mimocode.db`, the database under the data directory that Humanize reads sessions from, whatever the build's channel or an exported value says |
| `NODE_COMPILE_CACHE` | `pi` and `qwen` turns on this machine, unless already set | a cache directory of Humanize's |
| `NODE_OPTIONS` | `kimi`, `pi`, and `qwen` turns a flow hooks into | a `--require` of the preload the turn's cog writes, added to it. The preload sets `HMZ_PRELOAD_IN` for the processes that turn starts. |
| `HMZ_CALLBACK` | turns of an agent a flow gives tools, command lines or hooks | `<token>:<socket>`: the turn's callback token and the socket in the turn's own directory that its cog serves its callbacks on (on the target, its relay's), which `coganchor internal tools`, `hook` and `cli` and the preload reach the flow through |
| `PATH` | the same turns | the turn's own directory, put first: `coganchor` and a program per command line |
| `TMPDIR`, `TMP`, `TEMP` | everything inside the sandbox | the sandbox's scratch directory |
| `XDG_CACHE_HOME`, `UV_CACHE_DIR`, `npm_config_cache`, `PIP_CACHE_DIR`, `GOCACHE` | inside the sandbox, where the usual location is not writable | a directory under the scratch directory |
| `HTTPS_PROXY`, `HTTP_PROXY`, `ALL_PROXY`, `https_proxy`, `http_proxy`, `all_proxy` | inside the sandbox with the network closed | the sandbox's proxy on `127.0.0.1`. Empties `NO_PROXY` and `no_proxy` and sets `NODE_USE_ENV_PROXY` to `1`. |
| `NVIDIA_VISIBLE_DEVICES` | containers of Docker environments | `void`, except when Docker's `--gpus` hands out the GPUs |
| `HOME` | containers of Docker and Apple container environments | `/tmp`, unless the environment's own variables set it |
| `TERM` | a terminal opened in an environment | `xterm-256color` |
| `LITELLM_LOCAL_MODEL_COST_MAP`, `LITELLM_LOCAL_ANTHROPIC_BETA_HEADERS` | the process a `litellm` turn is called from, unless already set | `True` |
| `GIT_TERMINAL_PROMPT` | the `git` that fetches flowverses, flows, drivers and skills, that backs up epics, and that works in an environment for its panels | `0` |
| `SSH_ASKPASS_REQUIRE` | the `ssh` that checks a runtime | `never`: fails rather than prompts |

## What crosses to another machine

Commands run on another machine receive your environment laid over that machine's, except for:

- `DISPLAY`, `HOME`, `HOSTNAME`, `HOSTTYPE`, `LOGNAME`, `MACHTYPE`, `MAIL`, `OLDPWD`, `OSTYPE`, `PATH`, `PWD`, `SECURITYSESSIONID`, `SHELL`, `SHLVL`, `TEMP`, `TMP`, `TMPDIR`, `USER`, `WAYLAND_DISPLAY`, `_`
- variables starting with `Apple`, `DYLD_`, `HUMANIZE_`, `LD_`, `SSH_`, `XDG_`, `XPC_`, or `__CF`
- variables named with `--private`

See [Runtimes: servers, containers and clusters](../user/runtimes.md).
