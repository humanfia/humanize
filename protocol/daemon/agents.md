# The Humanize Protocol: Agents, Accounts, Chats and Ai-chan in the Daemon

## Abstract

This document specifies the observable behaviour of the daemon as it drives harnesses as agents,
keeps accounts, runs chats, answers side questions, works out monitors, notices, traces and
timelines, and runs Ai-chan conversations. It states each behaviour as states, transitions,
invariants and mappings from an input to its result, and names the daemon method through which a
client reaches it.

## Status of This Document

This document is one of the documents of the Humanize Protocol, which README lists. It is
normative. It is cited by the tag [DAEMON-AGENTS].

## Table of Contents

- [1. Introduction](#1-introduction)
- [2. Terminology](#2-terminology)
- [3. Harnesses](#3-harnesses)
  - [3.1. Harness kinds](#31-harness-kinds)
  - [3.2. Installation](#32-installation)
  - [3.3. Capabilities](#33-capabilities)
- [4. Agent Specs, Models and Efforts](#4-agent-specs-models-and-efforts)
  - [4.1. Reading an agent spec](#41-reading-an-agent-spec)
  - [4.2. Models](#42-models)
  - [4.3. Efforts](#43-efforts)
  - [4.4. Service tier](#44-service-tier)
- [5. Configuration](#5-configuration)
  - [5.1. Levels](#51-levels)
  - [5.2. Virtual config home](#52-virtual-config-home)
  - [5.3. Managed items through flags and environment](#53-managed-items-through-flags-and-environment)
  - [5.4. Flow skills](#54-flow-skills)
  - [5.5. Program-running configuration](#55-program-running-configuration)
- [6. Permissions](#6-permissions)
  - [6.1. Approvals](#61-approvals)
  - [6.2. Telling the harness](#62-telling-the-harness)
  - [6.3. Policies the harness machine sets](#63-policies-the-harness-machine-sets)
  - [6.4. Web search](#64-web-search)
  - [6.5. Confinement the daemon asks for](#65-confinement-the-daemon-asks-for)
  - [6.6. The harness's own sandbox](#66-the-harnesss-own-sandbox)
- [7. Sessions and Turns](#7-sessions-and-turns)
  - [7.1. Session states](#71-session-states)
  - [7.2. Schemas](#72-schemas)
  - [7.3. Forks](#73-forks)
  - [7.4. Interrupting](#74-interrupting)
  - [7.5. Steering](#75-steering)
  - [7.6. Goals and loops](#76-goals-and-loops)
  - [7.7. Per-turn budgets](#77-per-turn-budgets)
- [8. Usage, Prices and Cost](#8-usage-prices-and-cost)
  - [8.1. Token usage](#81-token-usage)
  - [8.2. The price list](#82-the-price-list)
  - [8.3. Pricing](#83-pricing)
- [9. Hooks at the Harness](#9-hooks-at-the-harness)
- [10. Fake Tools and Fake Command Lines](#10-fake-tools-and-fake-command-lines)
  - [10.1. Fake tools](#101-fake-tools)
  - [10.2. Fake command lines](#102-fake-command-lines)
- [11. Failures, Retries and the Nous Walk](#11-failures-retries-and-the-nous-walk)
  - [11.1. Classifying a failed turn](#111-classifying-a-failed-turn)
  - [11.2. Retries at a concrete nous](#112-retries-at-a-concrete-nous)
  - [11.3. The nous walk](#113-the-nous-walk)
  - [11.4. Stand-ins](#114-stand-ins)
- [12. Watchdog](#12-watchdog)
- [13. LiteLLM](#13-litellm)
  - [13.1. The `litellm` harness](#131-the-litellm-harness)
  - [13.2. The gateway](#132-the-gateway)
- [14. ACP Harnesses](#14-acp-harnesses)
- [15. The Human Agent](#15-the-human-agent)
- [16. Accounts](#16-accounts)
  - [16.1. Identity](#161-identity)
  - [16.2. Storage](#162-storage)
  - [16.3. Ways in](#163-ways-in)
  - [16.4. A turn under an account](#164-a-turn-under-an-account)
  - [16.5. Credential files](#165-credential-files)
  - [16.6. Gateway and routed accounts](#166-gateway-and-routed-accounts)
  - [16.7. Which machine's credentials a harness reads](#167-which-machines-credentials-a-harness-reads)
  - [16.8. Refreshing sign-ins](#168-refreshing-sign-ins)
  - [16.9. Model catalogues](#169-model-catalogues)
  - [16.10. Expired and refused credentials](#1610-expired-and-refused-credentials)
  - [16.11. Copying an account](#1611-copying-an-account)
  - [16.12. Secrecy](#1612-secrecy)
- [17. Chats](#17-chats)
  - [17.1. The chat](#171-the-chat)
  - [17.2. Permission](#172-permission)
  - [17.3. Where a chat works](#173-where-a-chat-works)
  - [17.4. The chat's agent](#174-the-chats-agent)
  - [17.5. Turns](#175-turns)
  - [17.6. Status](#176-status)
  - [17.7. Concurrency](#177-concurrency)
  - [17.8. Folding away and carrying on](#178-folding-away-and-carrying-on)
  - [17.9. Chats an earlier hmz recorded as epics](#179-chats-an-earlier-hmz-recorded-as-epics)
  - [17.10. Native input](#1710-native-input)
  - [17.11. Renaming, forking, archiving and deleting](#1711-renaming-forking-archiving-and-deleting)
  - [17.12. Harness sessions](#1712-harness-sessions)
- [18. Side Questions](#18-side-questions)
  - [18.1. Guarantees](#181-guarantees)
  - [18.2. What a side conversation is told](#182-what-a-side-conversation-is-told)
  - [18.3. Who answers](#183-who-answers)
  - [18.4. Side conversations the daemon keeps](#184-side-conversations-the-daemon-keeps)
- [19. Monitoring](#19-monitoring)
  - [19.1. Monitor](#191-monitor)
  - [19.2. Cost tally](#192-cost-tally)
  - [19.3. Notices](#193-notices)
  - [19.4. Chrome traces](#194-chrome-traces)
  - [19.5. Profiles](#195-profiles)
  - [19.6. Exomyth timeline](#196-exomyth-timeline)
- [20. Ai-chan](#20-ai-chan)
  - [20.1. Making a conversation](#201-making-a-conversation)
  - [20.2. The chat](#202-the-chat)
  - [20.3. Permission and confinement](#203-permission-and-confinement)
  - [20.4. Tools](#204-tools)
  - [20.5. Reach](#205-reach)
  - [20.6. Naming, states and forgetting](#206-naming-states-and-forgetting)
- [21. Security Considerations](#21-security-considerations)
- [22. References](#22-references)
  - [22.1. Normative References](#221-normative-references)

## 1. Introduction

This document specifies what the daemon does with agents, accounts, chats, side questions,
monitoring and Ai-chan, as a client of the daemon, a harness the daemon starts, and the files and
processes of the machine observe it.

The following are out of scope of this document and are specified where cited:

- The definitions of every term this document uses from the glossary ([CONCEPTS]).
- Epics, workspaces, where a turn's harness runs, environments, backups, error reports and updates, as the daemon
  runs them ([DAEMON]).
- The daemon's methods, their parameters, results and errors ([METHODS]), and the connection that
  carries them ([RPC]).
- The settings file, the files, the environment variables, the sockets and the processes of the
  daemon ([DAEMON-SETTINGS], [DAEMON-FILES], [DAEMON-ENVIRONMENT], [DAEMON-NETWORK],
  [DAEMON-PROCESSES]).
- How a confinement the daemon asks for is enforced on a machine ([COGANCHOR]).
- How a client presents what this document states.

The key words "MUST", "MUST NOT" and "MAY" in this document are to be interpreted as described in
BCP 14 [RFC2119] [RFC8174] when, and only when, they appear in all capitals, as shown here.

The conventions for numbering and citation are those of README.

## 2. Terminology

**2.1** Harness, harness kind, alias, agent, agent spec, nous, concrete nous, virtual nous, nous
graph, use node, balance node, effort, effort ladder, service tier, grant, rules of a grant,
confinement, carve-out, managed item, system level, user level, project level, fault class,
stand-in, fake tool, fake command line, gateway, ACP harness, human agent, watchdog window, hook
moment, account, account name, harness machine's own sign-in, way in, account variable,
credential file, refreshing sign-in, gateway account, routed account, model catalogue, chat,
assistant, conversation, turn, between turns, folding away, carrying on, sigil, native input,
catalogue, preference, resting, side question, side conversation, session side copy, fork,
snapshot, aside, monitor, handover, sub-agent, token kind, floor, rate, price list, notice,
Chrome trace, environment profile, flow profile, Exomyth timeline, Ai-chan, Ai-chan conversation,
scope, preset, reach, scope root and scratch directory carry the meanings [CONCEPTS] gives them.

**2.2** A chat, an Ai-chan conversation or an epic is **held** while the daemon keeps it able to
take its next turn or line without first carrying it on; what is held is what the method
`hosts.list` ([METHODS]) lists. A chat that is not held is resting or failed.

**2.3** A **refusal kind** is the name the daemon gives the failure of a turn, or the refusal of
a session, an agent or an operation, as this document names it: `HarnessNotInstalled`,
`HarnessMissing`, `HarnessUnrecoverable`, `HarnessSandboxed`, `HarnessContended`,
`HarnessThrottled`, `HarnessRefused`, `HarnessKilled`, `HarnessDropped`, `ModelUnavailable`,
`OutputSchemaError`, `UnsupportedOperation` and `SessionError`. A flow is told a failure under its
refusal kind, and a client of a chat is told its message.

**2.4** To **say** a thing of an agent is to put one line naming the agent and the thing on the
stream of events of the epic or the chat the agent is of, which every client attached to that
epic or chat receives ([METHODS]), and on standard error where no client is attached. **Once per agent** means at most once in the
lifetime of one agent of one epic or chat.

**2.5** **Native harness**, **carried harness**, **mirrored session** and **harness choice** carry
the meanings Section 6.1 of [CONCEPTS] gives them.

## 3. Harnesses

### 3.1. Harness kinds

**3.1.1** The daemon MUST drive exactly the built-in harness kinds [CONCEPTS] lists, MUST accept
each under every alias listed for it, and MUST additionally drive, as an ACP harness, every
command line the `clis` key of the settings file names (Section 8 of [DAEMON-SETTINGS]).

**3.1.2** The daemon MUST record a harness kind, in every record, setting and method result it
writes, by its kind name and never by an alias.

**3.1.3** The daemon MUST refuse an agent spec naming a harness kind that is neither built in nor
named under `clis`, where that agent spec is read.

### 3.2. Installation

**3.2.1** The program of a harness MUST be located as the following table maps the kind of harness
to the places searched, the first place holding the program deciding:

| Harness | Places searched, in order |
| --- | --- |
| carried | the `PATH` of the harness machine; `~/.local/bin`; `/usr/local/bin`; `/opt/homebrew/bin`; `/usr/bin`; `/bin` |
| native | as Section 6 of [DAEMON] states |

**3.2.2** A session whose harness program is found in no place of Section 3.2.1 MUST be refused
at its first turn with `HarnessNotInstalled`, save that a harness choice of `None` whose native
harness is not installed MUST give a carried harness on this machine in place of a refusal (Section
6 of [DAEMON]). The message of `HarnessNotInstalled` MUST name the harness and the
install command the following table maps its harness kind to, or, for a harness kind the table
does not name, MUST say `install <cli> and put it on PATH`:

| Kind | Install command |
| --- | --- |
| `claude` | `npm i -g @anthropic-ai/claude-code` |
| `codex` | `npm i -g @openai/codex` |
| `cursor-agent` | `curl https://cursor.com/install -fsS \| bash` |
| `dsh` | `pip install` of the DeepSeek Harness SDK and `python-dotenv` |
| `grok` | `npm i -g @xai-official/grok` |
| `kimi` | `npm i -g @moonshot-ai/kimi-code` |
| `litellm` | `pip install` of LiteLLM |
| `mcode` | `npm i -g @minimax-ai/code` |
| `mimo` | `npm i -g @mimo-ai/cli` |
| `omp` | `curl -fsSL https://omp.sh/install \| sh` |
| `opencode` | `npm i -g opencode-ai` |
| `pi` | `npm i -g @earendil-works/pi-coding-agent` |
| `qwen` | `npm i -g @qwen-code/qwen-code` |

**3.2.3** A turn whose harness program is found but cannot be started MUST fail with the fault
class `missing`.

### 3.3. Capabilities

**3.3.1** The daemon MUST serve to a flow, for each harness kind, exactly the capabilities the
capability relation of [CONCEPTS] gives that harness kind: fake tools, `/goal`, `/loop`,
steering, the permission-request hook, the subagent start and stop hooks, and the ask-user hook.

**3.3.2** A role whose declared type requires a capability that the harness filling it does not
serve MUST be refused before its first turn.

## 4. Agent Specs, Models and Efforts

### 4.1. Reading an agent spec

**4.1.1** The daemon MUST read an agent spec by the grammar of Section 4.5.3 of [CONCEPTS], and
MUST read its parts as the following table maps them:

| Part | Absent | Present |
| --- | --- | --- |
| `<account>` | the harness machine's own sign-in (Section 16.1.6) | the account `<harness>/<account>` (Section 16.1.4) |
| `<effort>` | no effort is said to the harness | empty or `auto`: no effort is said to the harness; any other value: that effort |

**4.1.2** An agent spec MUST be refused, with the refusal the following table maps its fault to,
at the moment the table states:

| Fault | Agent spec given to start an epic | Any other agent spec |
| --- | --- | --- |
| names an account that does not exist | refused before the epic starts (Section 16.1.4) | refused before the agent's first turn (Section 16.1.4) |
| names an effort not on the ladder of its harness for its model (Section 4.3.2) | refused before the epic starts | `HarnessUnrecoverable` before the agent's first turn, naming the agent spec and the reason |
| asks a setting its harness cannot express | `HarnessUnrecoverable` before the agent's first turn, naming the agent spec and the reason | the same |

**4.1.3** An agent spec naming a virtual nous MUST make an agent at the first concrete nous of the
start node of that nous's graph, and every turn of that agent MUST be walked through the virtual
nous as Section 11.3 states.

### 4.2. Models

**4.2.1** The model said to a harness MUST be the model of the agent spec in the harness's own
spelling, unchanged, except as the following table maps a harness kind or an account to the model
said:

| Harness kind or account | Model said |
| --- | --- |
| `cursor-agent`, where `<model>-<effort>[-fast]` is in the account's model catalogue | `<model>-<effort>`, with `-fast` appended under the service tier `fast` |
| `cursor-agent`, a model id that already carries an effort | the model id unchanged |
| an ACP harness | no model; the model is recorded as `as configured` |
| a routed account | the model behind the gateway (Section 16.6.6) |

**4.2.2** The daemon MUST keep, per harness kind and per account, a model catalogue as Section
16.9 states.

**4.2.3** Where Claude Code reports that it runs a model other than the one asked for, and the
model asked for is neither a Claude Code alias nor a dated form of the model reported, the daemon
MUST say so once per session, naming both models, and the turn MUST go on.

### 4.3. Efforts

**4.3.1** Each harness kind MUST accept exactly `auto` and the efforts of its effort ladder
([CONCEPTS]).

**4.3.2** The ladder of one model MUST be the harness's ladder narrowed to the efforts the
account's model catalogue lists for that model, in ladder order, and the whole ladder where the
catalogue lists none, save as the following table states:

| Harness kind and effort | On a model's ladder | Runs as |
| --- | --- | --- |
| `claude`, `ultracode` | never listed, always accepted | `xhigh`, with Claude Code opted into orchestrating a fleet of subagents |
| `omp`, `off` | always, whatever the catalogue lists | `off` |
| `kimi`, an effort prefixed with `swarm` | where the unprefixed effort is | the unprefixed effort, as a fleet of subagents |
| an ACP harness, any effort | every effort is accepted | no effort is said |

**4.3.3** A change of effort made while a turn runs MUST hold from the session's next turn, MUST
NOT change the effort of the running turn, and MUST be checked against the model's ladder as a
configured effort is.

### 4.4. Service tier

**4.4.1** An agent's service tier MUST be `default` or `fast`. The tier `fast` MUST be told to the
harness as the following table maps its harness kind, and MUST be refused on every other harness
kind:

| Kind | `fast` is told as |
| --- | --- |
| `claude` | its setting `fastMode` |
| `codex` | the `priority` service tier |
| `cursor-agent` | the `-fast` model id the account's model catalogue lists; refused where it lists none |

## 5. Configuration

### 5.1. Levels

**5.1.1** The configuration a harness is launched with MUST be drawn from the three configuration
levels ([CONCEPTS]), each as the following table states:

| Level | What it is at launch | What the daemon does to it |
| --- | --- | --- |
| system | the harness machine's system-wide configuration of the harness | nothing: it MUST NOT be replaced, overridden, written or hidden |
| user | the harness machine's user configuration of the harness, merged with the agent's managed items | merges as Section 5.2 and Section 5.3 state |
| project | the env's workspace, read by the harness as it reads a workspace when the user runs it by hand | nothing, save Section 5.5 |

**5.1.2** Where a managed item and an item of the user's configuration have the same name, the
managed item MUST hold for that launch.

**5.1.3** The daemon MUST NOT place any managed item into the workspace, and MUST NOT switch on or
off any skill, subagent, command, hook or tool server that the user configured for the harness.

**5.1.4** Program-running configuration in the workspace (Section 5.5) MUST be honoured or refused
as Section 6.9 of [DAEMON] states. No permission field governs whether workspace configuration
is honoured; a grant MUST NOT be read as such a field.

### 5.2. Virtual config home

**5.2.1** A harness process MUST be launched with a virtual config home (Section 8.2.5 of
[DAEMON-FILES]) exactly where the following table says:

| Harness kind | Launched with a virtual config home |
| --- | --- |
| `claude`, `codex`, `qwen` | always |
| `grok`, `pi`, `omp`, `mcode`, `agy`, `cursor-agent`, `kimi` | where the agent has at least one managed item for it |
| `opencode`, `mimo`, `dsh`, an ACP harness, `litellm` | never (Section 5.3) |

> Informative: `claude` rewrites `.claude.json`, `codex` records project trust in `config.toml`,
> and `qwen` migrates its settings, each while it runs; the second row's harnesses offer no flag
> or environment variable through which user-level configuration is added.

**5.2.2** A virtual config home MUST belong to one harness process on its harness machine: it
MUST exist, holding the user's configuration of that harness on that machine merged with the
agent's managed items, from before that process starts until it exits, and two harness processes
MUST NOT share one.

**5.2.3** During a harness process's life and after its exit, each entry of its virtual config
home MUST stand as the following table maps the entry's kind:

| Entry | While the process runs, the path in the virtual config home holds | After the process exits, the user's or the account's file holds |
| --- | --- | --- |
| a configuration file copied in | the copy, which the harness MAY change | the file as it was before the process started: every change to the copy is discarded |
| a credential file | the user's real credential file, or the account's where the agent runs as an account (Section 16.5), never a copy | whatever the harness wrote to it, a refreshed credential included |
| a session record the epic keeps | the epic's copy (Section 8.5 of [DAEMON-FILES]) | unchanged by the process |
| any other entry, linked to the real harness home (Section 8.6.8 of [DAEMON-FILES]) | the linked entry | every write the harness made through it; where the harness replaced the link itself, the replacement, written to the entry the link named, or to the account's file where the agent runs as an account, unless that entry is at least as new as the replacement |

**5.2.4** Building, using and discarding a virtual config home MUST NOT write any file of the
user's real configuration of a harness on any machine.

**5.2.5** A change the user makes to the real configuration of a harness while a harness process
runs MUST hold no later than that harness's next launch.

### 5.3. Managed items through flags and environment

**5.3.1** `opencode`, `mimo`, `dsh` and every ACP harness MUST receive their managed items through
command-line flags or environment variables at launch, and MUST be launched with their
configuration home as the user left it.

**5.3.2** A managed item that a harness has no means of receiving at the user level MUST NOT be
delivered to it by any other means; a flow skill that cannot be delivered MUST be left out of
that harness's sessions, and the turn MUST NOT fail for it.

**5.3.3** `litellm` MUST read no configuration home and MUST receive no managed item.

### 5.4. Flow skills

**5.4.1** The skills a session carries MUST be: every skill the flow brings for its role, where
the flow selects none for that session; and exactly the selected ones the flow brings, where it
selects a subset, a selected name the flow does not bring being ignored and not refused.

**5.4.2** A change of the skills a session carries MUST hold from the session's next turn.

**5.4.3** Where skills of one name come from two or three sources, the skill that holds MUST be
the first of: the workspace's; the flow's; the user's.

### 5.5. Program-running configuration

**5.5.1** For each harness, program-running configuration MUST be exactly the entries of the
following table: a file, at the path given relative to the session directory or any directory
above it up to the workspace, holding a non-empty value at any of the key paths given, where `*`
stands for any one key of a table or any one item of a list; or a directory, written with a
trailing `/`, holding any entry. A file of the table that the daemon cannot read or cannot parse
MUST count as holding program-running configuration. `dsh` and `litellm` MUST have none.

| Harness | Path | Key paths |
| --- | --- | --- |
| `agy` | `.agents/mcp_config.json` | `mcpServers.*.command` |
| `agy` | `.agents/hooks.json` | `*.*.*.hooks.*.command` |
| `agy` | `.agents/plugins/` | any entry |
| `claude` | `.claude/settings.json` | `hooks.*.*.hooks.*.command`, `statusLine`, `subagentStatusLine`, `fileSuggestion`, `apiKeyHelper`, `awsAuthRefresh`, `awsCredentialExport`, `gcpAuthRefresh`, `otelHeadersHelper`, `enabledPlugins.*`, `extraKnownMarketplaces` |
| `claude` | `.claude/settings.local.json` | `hooks.*.*.hooks.*.command`, `statusLine`, `subagentStatusLine`, `fileSuggestion`, `apiKeyHelper`, `awsAuthRefresh`, `awsCredentialExport`, `gcpAuthRefresh`, `otelHeadersHelper`, `enabledPlugins.*`, `extraKnownMarketplaces` |
| `claude` | `.mcp.json` | `mcpServers.*.command`, `mcpServers.*.headersHelper` |
| `codex` | `.codex/config.toml` | `mcp_servers.*.command`, `mcp_servers.*.http_headers_helper`, `hooks` |
| `codex` | `.codex/hooks.json` | `hooks.*.*.hooks.*.command` |
| `cursor-agent` | `.cursor/hooks.json` | `hooks.*.*.command` |
| `cursor-agent` | `.cursor/mcp.json` | `mcpServers.*.command` |
| `grok` | `.grok/config.toml` | `mcp_servers.*.command`, `plugins` |
| `grok` | `.grok/hooks/` | any entry |
| `grok` | `.claude/settings.json` | `hooks.*.*.hooks.*.command` |
| `grok` | `.claude/settings.local.json` | `hooks.*.*.hooks.*.command` |
| `kimi` | `.kimi-code/mcp.json` | `mcpServers.*.command` |
| `mcode` | `.mcp.json` | `mcpServers.*.command`, `mcpServers.*.headersHelper` |
| `mimo` | `mimocode.json` | `mcp.*.command`, `plugin`, `formatter.*.command`, `lsp.*.command` |
| `mimo` | `mimocode.jsonc` | `mcp.*.command`, `plugin`, `formatter.*.command`, `lsp.*.command` |
| `mimo` | `.mimocode/mimocode.json` | `mcp.*.command`, `plugin`, `formatter.*.command`, `lsp.*.command` |
| `mimo` | `.mimocode/mimocode.jsonc` | `mcp.*.command`, `plugin`, `formatter.*.command`, `lsp.*.command` |
| `mimo` | `.mimocode/plugins/` | any entry |
| `mimo` | `.mimocode/plugin/` | any entry |
| `omp` | `.omp/settings.json` | `extensions` |
| `omp` | `.omp/config.yml` | `extensions` |
| `omp` | `.omp/mcp.json` | `mcpServers.*.command` |
| `omp` | `.omp/.mcp.json` | `mcpServers.*.command` |
| `omp` | `mcp.json` | `mcpServers.*.command` |
| `omp` | `.mcp.json` | `mcpServers.*.command`, `mcpServers.*.headersHelper` |
| `omp` | `.omp/hooks/` | any entry |
| `omp` | `.omp/tools/` | any entry |
| `omp` | `.claude/hooks/` | any entry |
| `omp` | `.claude/tools/` | any entry |
| `omp` | `.codex/hooks/` | any entry |
| `omp` | `.codex/tools/` | any entry |
| `omp` | `.gemini/hooks/` | any entry |
| `omp` | `.gemini/tools/` | any entry |
| `omp` | `.omp/extensions/` | any entry |
| `opencode` | `opencode.json` | `mcp.*.command`, `plugin`, `formatter.*.command`, `lsp.*.command` |
| `opencode` | `opencode.jsonc` | `mcp.*.command`, `plugin`, `formatter.*.command`, `lsp.*.command` |
| `opencode` | `.opencode/opencode.json` | `mcp.*.command`, `plugin`, `formatter.*.command`, `lsp.*.command` |
| `opencode` | `.opencode/opencode.jsonc` | `mcp.*.command`, `plugin`, `formatter.*.command`, `lsp.*.command` |
| `opencode` | `.opencode/plugins/` | any entry |
| `opencode` | `.opencode/plugin/` | any entry |
| `pi` | `.pi/settings.json` | `extensions`, `packages`, `npmCommand` |
| `pi` | `.pi/mcp.json` | `mcpServers.*.command` |
| `pi` | `.pi/extensions/` | any entry |
| `qwen` | `.qwen/settings.json` | `hooks.*.*.hooks.*.command`, `mcpServers.*.command`, `tools.discoveryCommand`, `tools.callCommand`, `ui.statusLine.command` |

## 6. Permissions

### 6.1. Approvals

**6.1.1** The daemon MUST NOT put any action of an agent to any person or model for approval,
save to a permission-request hook (Section 9.3) or an ask-user hook (Section 9.4) the flow hangs on
the agent. What limits an agent MUST be its grant and the hooks its flow hangs.

### 6.2. Telling the harness

**6.2.1** The daemon MUST tell each harness what its agent's grant permits, read off the agent's
confinement (Section 6.5): a confinement whose rules give no path `write` **writes nothing**, and
every other confinement **writes somewhere**. An agent the daemon does not confine, one driven by
hand, MUST be told nothing and MUST run at its harness's own defaults.

**6.2.2** A grant MUST NOT be held by a harness's plan mode or by any mode that puts an action to
approval. Where a harness can withhold a tool, the daemon MUST withhold it rather than deny it as
it is called; where a harness cannot, it MUST run with every request granted, and confinement
holds the grant.

**6.2.3** A harness whose confinement writes nothing MUST be withheld the file-writing tools the
following table names, MUST keep its shell, whose writes confinement refuses, and MUST be asked
nothing; a harness whose confinement writes somewhere MUST be given every tool and asked nothing.
Each harness MUST be launched as the table maps its kind and its confinement:

| Kind | Writes nothing | Writes somewhere |
| --- | --- | --- |
| `agy` | the daemon's reader agent, whose tools are the reading tools and `run_command`, skip permissions | skip permissions |
| `claude` | `--tools default`, `--disallowedTools` `Edit`, `Write` and `NotebookEdit`, `bypassPermissions` | `bypassPermissions` |
| `codex` | sandbox `read-only`, approval `never` | sandbox `danger-full-access`, approval `never` |
| `cursor-agent` | `--force`, sandbox off | `--force`, sandbox off |
| `grok` | always approve, tools `read_file`, `grep`, `list_dir` and `run_terminal_cmd`, and `web_search` and `web_fetch` unless web search is off | always approve |
| `kimi` | `auto`, plan mode off, its write and edit tools disabled | `auto` |
| `mcode` | `full` | `full` |
| `mimo`, `opencode` | edit denied, bash allowed | nothing denied |
| `omp` | `yolo` | `yolo` |
| `pi` | `edit` and `write` withheld | nothing withheld |
| `qwen` | `yolo`, `edit`, `write_file`, `notebook_edit` and `save_memory` withheld | `yolo` |
| `dsh`, an ACP harness | every request granted | every request granted |
| `litellm` | nothing said | nothing said |

**6.2.4** While a hook is hung on the agent, the mode of Section 6.2.3 MUST be replaced as the
following table maps the harness kind and the hook; where Kimi Code refuses the mode it is told,
or holds the session at another, the session MUST fail before the prompt is sent, naming the
mode:

| Kind | Hook hung | Mode of the table | Mode run |
| --- | --- | --- | --- |
| `claude` | permission-request | `bypassPermissions` | its `manual` permission mode |
| `codex` | permission-request | approval `never` | approval `untrusted`, or `on-request` where its requirements forbid `untrusted` (Section 6.3.1) |
| `kimi` | permission-request or ask-user | `auto` | `yolo` |

**6.2.5** The daemon MUST NOT write what it tells a harness into any configuration file of the
user.

**6.2.6** A fake command line ruled out of Codex's sandbox (Section 10.2.3) MUST NOT widen the
sandbox of any other command, its network included: in sandbox `read-only` the network MUST stay
cut unless confinement (Section 6.5) permits it.

### 6.3. Policies the harness machine sets

**6.3.1** Where a policy of the harness machine, read without being written and before the harness
is launched, keeps the launch of Section 6.2.3 or Section 6.2.4 from running, the daemon MUST act
as the following table maps the harness kind and what the policy states; "say" is Section 2.4,
once per agent:

| Kind | Policy read, and what it states | Result |
| --- | --- | --- |
| `claude` | Claude Code refuses `bypassPermissions` for the account, or because it runs as root | run at `acceptEdits` with every request granted and the same tools withheld; say so |
| `claude` | the managed settings of the machine it runs on forbid `bypassPermissions` | launched at `acceptEdits` from its first turn |
| `claude` | the managed settings keep hooks off its command line | the pre-tool-use hook (Section 9.1) registered over its stream |
| `claude` | the managed settings drop the flow's callbacks, or the allowed tools of an agent the daemon does not confine | the agent refused before it is launched, naming the setting and where it is set |
| `codex` | the requirements Codex runs under forbid the sandbox or the approval policy Section 6.2.3, Section 6.2.4 or Section 6.6.1 names | run at the allowed sandbox nearest it, wider only where confinement and not Codex's own sandbox holds the grant, and at the first allowed of `never`, `on-request`, `untrusted`, with requests reviewed by the user; every request granted, save a request to leave a sandbox that alone holds the grant, which is refused unless a permission-request hook decides it; say so |
| `codex` | the requirements allow no combination that runs the agent within its grant, with any write the grant permits, with a hung permission-request hook asked, and with no model reviewing requests | opening the thread fails, naming what the requirements allow |
| `cursor-agent` | a Cursor team's admin has switched off Run Everything or headless use | the agent's turn fails as `HarnessUnrecoverable`, naming the harness, the team's admin and the setting |
| `grok` | `grok inspect` reports always-approve locked off | run without always-approve, every turn over `grok agent` with no tools withheld, every request granted and a schema asked for in the prompt; say so |
| `grok` | the lock of the row above, and the agent has web search off or a setting only `grok -p` carries | the session refused as it opens, naming the lock's source; a fork of its conversation refused likewise |
| `agy` | the admin settings agy reads, on the machine the daemon runs on, before a confined agent runs, hold every command for review, or every command outside agy's terminal sandbox on a machine that cannot start it | the agent refused when it is configured, naming the file and the setting |
| `agy` | those settings run commands in that sandbox, or keep agy's file tools inside its workspace | the agent runs; say so |
| `agy` | those settings turn off plugins or MCP servers | the agent is offered no tools |
| `qwen` | Qwen Code's folder trust is on and the agent's folder is not trusted | run at `default` where the table says `yolo`, with `run_shell_command`, `monitor`, `edit` and `write_file` allowed, every request it then makes granted; say so |
| `qwen` | its system settings, or those of a folder it trusts, turn its hooks off while a pre-tool-use hook is hung | the turn refused before `qwen` starts, naming the file and the setting |

**6.3.2** The daemon MUST say what `agy` reports it refused a confined agent.

**6.3.3** No managed or system policy can forbid `dsh`, `mcode` or `omp` the mode Section 6.2.3
gives it, and the daemon MUST launch each at that mode without reading any policy. A confined
`dsh` agent's sessions MUST be held at that mode whatever default preset the person's own settings
name, and those settings MUST NOT be written.

### 6.4. Web search

**6.4.1** A harness's own web search MUST be on where the grant's `network` is true and off where
it is false, on every harness kind but `cursor-agent`, `mcode`, `omp`, `pi` and an ACP harness, to
which the daemon MUST say nothing of web search. Web search off MUST NOT be read as the network
cut; confinement alone (Section 6.5) cuts it.

### 6.5. Confinement the daemon asks for

**6.5.1** The daemon MUST have every harness except `litellm`, and every process the harness
starts, confined to the grant of its role as Section 4.6.4.1 to Section 6.5.1 of [COGANCHOR]
state, through the `coganchor` program of the machine the confinement is held on, save where
Section 6.6 holds the grant instead.

**6.5.2** On Linux, the backend the daemon asks `coganchor` for (its `--sandbox`, Section 8 of
[COGANCHOR-RUNTIME]) MUST be the one the following table maps the case to:

| Case | Backend asked for |
| --- | --- |
| the harness is traced on the harness machine while its env machine is another | Landlock, whatever `sandbox.backend` says |
| confinement held on the machine the daemon runs on, `sandbox.backend` (Section 5.11 of [DAEMON-SETTINGS]) of that machine `landlock` | Landlock |
| the same, `sandbox.backend` `bwrap` | bubblewrap |
| the same, `sandbox.backend` any other value or unset | Landlock where Landlock can hold the confinement, bubblewrap otherwise |
| confinement held on another machine | as for `sandbox.backend` unset |

**6.5.3** A session whose confinement cannot be held MUST be refused with `HarnessSandboxed`
naming what is missing, as Section 4.6.4.6, Section 4.6.4.7 and Section 6.4.5 of [COGANCHOR]
state; a harness MUST NOT run with access wider than its confinement.

**6.5.4** A grant whose `network` is false MUST be refused with `HarnessSandboxed` for
`cursor-agent` and `mcode`, and for an ACP harness that declares no hosts, whose message MUST name
what to declare.

> Informative: the web search of `cursor-agent` and `mcode` runs on their vendors' servers through
> the same hosts as their models.

**6.5.5** The daemon MUST NOT rely on a harness's own sandbox, or on what Section 6.2 tells it, to
hold the grant, save as Section 6.6 permits.

**6.5.6** A turn kept off a host by confinement MUST fail with the fault class `fenced`.

### 6.6. The harness's own sandbox

**6.6.1** Where all of the following hold, the daemon MUST hold an agent's grant by telling the
harness's own sandbox what the table below states, in place of the sandbox Section 6.2.3 names,
and MUST NOT have the harness confined: its harness machine and env machine are both this machine;
its harness kind is named in `sandbox.native` (Section 5.11 of [DAEMON-SETTINGS]) of that machine and in
the table; the grant has no carve-out; and that sandbox was found to start on that machine. In
every other case the harness MUST be confined as Section 6.5 states.

| Kind | Told |
| --- | --- |
| `codex` | each turn's `sandboxPolicy`: `readOnly` where confinement would not permit writing the workdir, else `workspaceWrite` whose `writableRoots` are the paths confinement would permit writing outside `/dev` and `/proc`, with `excludeSlashTmp` and `excludeTmpdirEnvVar` true where `/tmp` or the directory `TMPDIR` names is not among them; `networkAccess` the grant's `network` in both |

**6.6.2** A grant held as Section 6.6.1 states holds around the commands the harness runs alone:
the harness's own process, the MCP servers and hooks it starts, and reading are outside it. The
daemon MUST say so once per agent.

## 7. Sessions and Turns

### 7.1. Session states

**7.1.1** A session MUST be in one of the states of the following table, and MUST move between
them only as it maps an event:

| State | Event | Next state | Conversation used |
| --- | --- | --- | --- |
| unopened | a turn answered | open | a new conversation, its harness session id recorded |
| unopened | a turn failed | unopened | none kept: the next turn opens a new one |
| open | a turn, in the same harness process | open | the recorded harness session id, resumed |
| open | a turn, in a new harness process | open | the recorded harness session id, resumed; on `dsh`, which cannot resume, the turn is refused with `HarnessUnrecoverable` |

**7.1.2** A session MUST take one turn at a time: turns asked of one session concurrently MUST
run one after the other. Every turn MUST end in exactly one answer or exactly one failure.

**7.1.3** A session MUST run every turn in the directory it was opened in; a turn whose directory
does not exist MUST be refused before it runs.

### 7.2. Schemas

**7.2.1** A turn asked for an answer in a schema MUST answer with an object of that schema or fail
with `OutputSchemaError`. `claude`, `agy`, `grok`, `qwen`, `mcode`, `codex` and `litellm` MUST be
held to the schema by the harness itself; every other harness MUST be asked for the schema in the
prompt and its answer validated afterwards.

**7.2.2** The schema MUST NOT appear in what hooks and watchers are shown of the prompt.

### 7.3. Forks

**7.3.1** Forking a conversation MUST be served or refused as the following table maps the harness
kind and the destination:

| Harness kind | Same directory | Another directory of the same machine | Another machine |
| --- | --- | --- | --- |
| `claude`, `codex`, `kimi`, `litellm` | served | served | `UnsupportedOperation` |
| `grok`, `opencode`, `mimo`, `pi`, `omp`, `qwen`, an ACP harness that advertises forking | served | `UnsupportedOperation` | `UnsupportedOperation` |
| `agy`, `cursor-agent`, `dsh`, `mcode`, an ACP harness that does not advertise forking | `UnsupportedOperation` | `UnsupportedOperation` | `UnsupportedOperation` |

**7.3.2** A fork MUST carry the conversation's history as of the fork, its effort, its skills and
its fake tools, and MUST have a session id of its own. Forking a session in the state unopened
MUST be refused.

### 7.4. Interrupting

**7.4.1** An interrupted turn MUST end, with every process it started, in exactly one answer
carrying what the agent had said before the interruption; the session MUST stay able to take its
next turn; and the turn MUST NOT be retried.

### 7.5. Steering

**7.5.1** Steering MUST put the user's or the flow's words into the turn already running and MUST
NOT queue them as another turn. It MUST be served or refused as the following table maps the
harness kind and the session's state:

| Harness kind | A turn running | No turn running, harness process up | No turn running, no harness process |
| --- | --- | --- | --- |
| `claude`, `pi`, `omp` | served | served | `SessionError` |
| `codex`, `kimi` | served | `SessionError` | `SessionError` |
| every other | `UnsupportedOperation` | `UnsupportedOperation` | `UnsupportedOperation` |

**7.5.2** The daemon MUST report, on the stream of the epic or the chat, when steered words reach
the model.

### 7.6. Goals and loops

**7.6.1** A turn whose prompt is `/goal <objective>` MUST, on `claude`, `codex`, `kimi` and `dsh`,
run the harness's own goal feature until the agent judges the objective met, and MUST answer with
the last turn's answer; on every other harness `/goal` MUST be refused and MUST NOT be emulated in
the prompt. A per-turn budget and an interruption MUST NOT end a goal; stopping the agent MUST end
it.

**7.6.2** A prompt `/loop <interval> <task>` MUST be passed to `claude` unchanged, and `claude`
alone MUST serve it.

### 7.7. Per-turn budgets

**7.7.1** A per-turn budget MUST cap the output tokens and the wall-clock seconds of one turn; a
cap of zero MUST cap nothing. A cap of seconds MUST hold whether or not the harness is producing
output. On `agy`, `grok`, `qwen` and every ACP harness, which report usage only when a turn ends, a
cap of output tokens MUST NOT hold mid-turn.

**7.7.2** A turn ended by its budget MUST keep its changes and MUST NOT be retried, and a budget's
cut-off MUST prevail over a stop hook that would send the agent on.

**7.7.3** On `claude`, a turn the harness ends because a response reached the model's maximum of
output tokens MUST end as a turn ended by its budget, answering with what the agent had said by
then, and MUST NOT be a failed turn.

## 8. Usage, Prices and Cost

### 8.1. Token usage

**8.1.1** The daemon MUST count the tokens of every turn in each token kind the harness reports,
omitting a kind it does not report; an ACP harness reports none, and none MUST be counted for it.

**8.1.2** Each model request MUST be counted once, also where the harness's log repeats one
request's usage across two or more records.

**8.1.3** Where usage is read both from the harness's answers and from its logs, the figure per
model MUST be the higher of the two and MUST NOT be their sum.

**8.1.4** Usage of a conversation carried on from an earlier epic or forked from another session
MUST count only records made after the current epic opened that session.

### 8.2. The price list

**8.2.1** The source of the price list MUST be as the following table maps the setting `prices`
(Section 5.17 of [DAEMON-SETTINGS]):

| `prices` | Source |
| --- | --- |
| absent | `https://openllmprices.com/data/prices.json` (OpenLLMPrices) |
| a URL or a path | that URL or file |
| `false` or the empty string | none: nothing is fetched |

**8.2.2** The daemon MUST keep the price list for this machine alone (Section 7 of [DAEMON-FILES]),
MUST fetch it again from its source once the copy kept is older than 24 hours, and MUST leave the
copy kept unchanged by a failed fetch.

**8.2.3** A price list that gives any model a price that is not a finite number (`NaN`, an
infinity, or a number too large to be finite) MUST be refused: fetched, it MUST NOT be kept and
MUST count as a failed fetch; and while the list last fetched from the source in force, or the
copy kept, is such a list, pricing any model MUST fail rather than answer.

### 8.3. Pricing

**8.3.1** Money MUST be computed per model and per token kind from the price list, at list price,
in US dollars, from the copy kept alone, without waiting on the network.

**8.3.2** A model MUST be priced by matching its name against the price list once both names are
stripped of a leading account or provider and a trailing release date; a model no entry then
matches MUST be priced as unknown, never at zero, and a cost that includes an unpriced model MUST
be reported as a floor.

## 9. Hooks at the Harness

**9.1** A pre-tool-use hook MUST act on the tool as the following table maps the harness kind:


| Harness kind | The hook is told of the tool | A refusal of the hook |
| --- | --- | --- |
| `claude`, `qwen` | before the tool runs | keeps the tool from running |
| `litellm` | never: `litellm` reaches for no tool | — |
| every other | after the harness announced the tool | has no effect on the tool |

**9.2** On `kimi`, `pi`, `qwen` and `mimo`, running on this machine while a pre-tool-use hook is
hung, the daemon MUST also report the programs the harness starts, the files it reads and writes,
and the connections it opens, as further pre-tool-use occasions, on which a hook's refusal MUST
have no effect; on a harness running on another machine these occasions MUST NOT be reported.

**9.3** A permission request MUST be decided as the following table maps the case; a hook MUST be
able to turn a grant into a denial and MUST NOT be able to turn a denial into a grant. While a
permission-request hook is hung, the modes of Section 6.2.4 MUST hold from the session's next
turn, so that on `claude` every tool that changes something reaches the hook:

| Case | No hook refuses | A hook refuses |
| --- | --- | --- |
| `codex`, `grok` or `kimi` told nothing (Section 6.2.1) | denied | denied |
| every other | granted | denied |

**9.4** Where the agent stops mid-turn to ask its user a question, the question MUST be delivered
to the role's ask-user hook where one is hung, and the harness MUST otherwise be told that nobody
answered. While an ask-user hook is hung on `codex`, Codex MUST be launched able to ask its user.

**9.5** Hanging a hook on a hook moment the harness does not serve ([CONCEPTS]) MUST be refused
before the agent's first turn.

**9.6** A hung hook MUST be waited for as the following table maps the hook and its outcome:

| Hook | Waited for | Outcome after the wait, or where the hook raises |
| --- | --- | --- |
| the ask-user hook | without limit | where the hook raises, the turn the moment arrived in fails |
| every other hook | at most 900 s | after 900 s, the moment proceeds as though no hook were hung; where the hook raises, the turn the moment arrived in fails |

## 10. Fake Tools and Fake Command Lines

### 10.1. Fake tools

**10.1.1** Fake tools MUST be offered only to `claude`, `codex`, `qwen`, `opencode`, `mimo`,
`agy`, `grok`, `pi`, `omp`, `dsh` and ACP harnesses running on this machine, and to `omp` running on
any machine; offering them to any other harness MUST be refused.

**10.1.2** The daemon MUST serve fake tools through the hmz tool server, a managed item at the
user level (Section 5), and MUST NOT require the flow to run a server.

**10.1.3** A fake tool's return value MUST reach the agent as text, and a fake tool that raises
MUST reach the agent as a failed tool call.

**10.1.4** On `grok`, a turn that `grok` can take only in print mode (a schema, the first turn of
a fork, web search off, or a confinement that writes nothing, whose tools are withheld) MUST be
refused with `HarnessUnrecoverable` while any fake tool is offered.

### 10.2. Fake command lines

**10.2.1** Fake command lines MUST be first on the `PATH` of every process of an agent whose
harness has a shell and runs on this machine, which is every harness except `litellm` and the
human agent; offering them to those two, or to a harness running on another machine, MUST be
refused.

**10.2.2** A run of a fake command line MUST print and exit as the following table maps what the
run is:

| Run | Standard output | Standard error | Exit status |
| --- | --- | --- | --- |
| `--help`, or `<command> --help` | its help | nothing | 0 |
| arguments its command's options refuse | nothing | the usage and the error | 2 |
| a handler that returns text | the text and a newline | nothing | 0 |
| a handler that returns nothing | nothing | nothing | 0 |
| a handler that returns any other value | the value as indented JSON | nothing | 0 |
| a handler that raises `SystemExit(n)` | nothing | nothing | `n` |
| a handler that raises any other exception | nothing | `NAME: <type>: <message>` | 1 |
| a command line the flow withdrew | nothing | `NAME: command not found` | 127 |

**10.2.3** On `codex`, a fake command line the agent's config names as unsandboxed MUST run
outside Codex's sandbox by an execpolicy rule `prefix_rule(pattern=["<name>"], decision="allow")`
in `rules/hmz.rules` of its virtual config home, beside links to the user's own rule files; the
rule MUST be written only for a name the agent shelves, and every other command MUST stay in the
sandbox Section 6.2.3 puts it in.

## 11. Failures, Retries and the Nous Walk

### 11.1. Classifying a failed turn

**11.1.1** A failed turn MUST be given the fault class the following table maps its signs to,
read off what the harness wrote on its output streams, and for `agy` also off its log, the
harness's own signs before the shared signs, the first row that matches deciding; a turn that
matches no row is unclassified:

| Order | Fault class | Signs |
| --- | --- | --- |
| 1 | `unmirrored` | the daemon failed to keep the mirror of a mirrored session at its path |
| 2 | `fenced` | confinement kept the harness off a host |
| 3 | `contended` | a local store is locked; a refreshing sign-in is in use the other way (Section 16.8) |
| 4 | `spent` | a quota or balance is used up |
| 5 | `throttled` | status 429 or 529, rate limit, resource exhausted, overloaded, usage limit |
| 6 | `sandboxed` | the harness failed to start its own sandbox |
| 7 | `unlisted` | the account is not entitled to the model |
| 8 | `refused` | status 401 or 403, an invalid, expired or revoked credential, not signed in |
| 9 | `retired` | status 404, model not found, unknown model |
| 10 | `killed` | a signal, out of memory, a segmentation fault |
| 11 | `dropped` | a connection reset or refused, a broken pipe, status 502, 503 or 504, a timeout |

**11.1.2** The following signs MUST be read beside those of Section 11.1.1:

| Sign | Fault class |
| --- | --- |
| the harness program exits with status 126 or 127 | `missing` |
| on `codex`, `stream disconnected before completion` or `responseStreamDisconnected` | `dropped`, unless the same output carries a sign of rows 1 to 10 of Section 11.1.1, which prevails |
| on `codex`, a stream disconnected because of a content filter | not `dropped` |

**11.1.3** A turn that no retry can change (a context window exceeded, a session id the harness
will not resume, a budget cut-off configured to fail) MUST fail with `HarnessUnrecoverable` and
MUST NOT be retried or carried to a stand-in.

**11.1.4** A turn whose failure has no retry, walk or stand-in left MUST fail with the refusal
kind the following table maps its fault class to, whose message MUST carry what the harness said
and, for a classified failure, the fault class and what the user can do about it:

| Fault class | Refusal kind |
| --- | --- |
| `contended` | `HarnessContended` |
| `spent`, `throttled` | `HarnessThrottled` |
| `refused` | `HarnessRefused` |
| `unlisted`, `retired` | `ModelUnavailable` |
| `missing` | `HarnessNotInstalled` for exit status 127, `HarnessMissing` otherwise |
| `sandboxed` | `HarnessSandboxed` |
| `killed` | `HarnessKilled` |
| `dropped` | `HarnessDropped` |
| `fenced`, `unmirrored`, unclassified | `HarnessUnrecoverable` |

### 11.2. Retries at a concrete nous

**11.2.1** A failed turn MUST be retried at the concrete nous it was taken at, in the same
session, before its walk goes on (Section 11.3), as the following table maps its fault class to
the floor of retries, the shortest wait before each and whether the harness process is restarted;
a class whose floor is "none" MUST receive no retry whatever the nous configures:

| Fault class | Floor | Shortest wait | Harness process restarted |
| --- | --- | --- | --- |
| `throttled`, `spent` | 1 | 30 s | no |
| `contended` | 3 | 1 s, constant | no |
| `dropped` | 1 | the nous's | yes |
| `killed` | 1 | 1 s, constant | yes |
| `refused`, `unlisted`, `retired` | none | — | — |
| `missing`, `sandboxed`, `unmirrored`, `fenced` | none | — | — |
| unclassified | 0 | the nous's | no |

**11.2.2** The number of retries at a concrete nous MUST be the larger of its configured retries
and the floor; a nous with no configured retries MUST have zero; and a concrete nous with no entry
of its own in the `nous` key (Section 7 of [DAEMON-SETTINGS]) MUST have the retries of the same concrete
nous without its effort.

**11.2.3** The wait before each retry MUST be the longest of: the nous's policy wait, capped at
60 s; the fault class's own wait; and the fault class's shortest wait. The policy MUST be one of
`none`, `constant`, `linear`, `exponential`, `exponential-jitter` and `fibonacci`, with a base of 1
s, and `exponential-jitter` where the nous names none.

**11.2.4** A retry, or a walk of a nous named inside a virtual nous, whose wait would end after
the timeout of its nous, or of the enclosing virtual nous, counted from that nous's first attempt,
MUST NOT be taken.

**11.2.5** A retry of a fault class whose row says "yes" MUST be taken in a new harness process
that resumes the same conversation by its id.

**11.2.6** Each retry MUST be said (Section 2.4), with its fault class, its wait and its attempt
number.

### 11.3. The nous walk

**11.3.1** A turn MUST be walked through the agent's nous; the next thing tried after a failure
MUST be the one the following table maps the failing thing and its state to, the first concrete
nous to answer ending the walk and its answer being returned through the original session:

| What failed | State | Next tried |
| --- | --- | --- |
| a concrete nous | retries left (Section 11.2) | the same concrete nous, retried |
| a virtual nous | its configured retries left, and the fault class not one whose floor is "none" | its nous graph walked again from its start node, after its policy's wait as Section 11.2.3 states with no floor |
| any nous | no retries left, a `then` configured | the nous graph its `then` names, walked from its start |
| any nous | no retries left, no `then` | nothing: the nous fails with the fault class |
| a use node | its nous failed | the node its edge for the fault class names, else its `*` edge, else nothing: the graph fails with the fault class |
| a balance node | one of its nous failed, fewer than `spread` walked this turn (all of them where `spread` is 0) | another of its nous not yet walked this turn, picked by its strategy |
| a balance node | `spread` walked this turn (all where `spread` is 0) | as a use node's failure |

**11.3.2** A balance node MUST pick by one of the following strategies, or by one a program added
through the software development kit, counting the turns of the daemon alone:

| Strategy | Picks |
| --- | --- |
| `shuffle` (default) | at random, weighted |
| `round-robin` | in turn, weighted, smoothly |
| `least-busy` | the fewest turns being taken at it |
| `latency` | the lowest moving average of answered turns' durations |
| `usage` | the fewest tokens spent in the last 60 s, per weight |
| `cost` | the lowest price per million tokens in and out |

**11.3.3** A balance node MUST first pick the nous it picked the last time a turn of the same
session answered, and MUST pick a nous that failed `throttled` or `spent` in the last 60 s only
where no other is left to pick.

**11.3.4** A nous graph with a cycle of edges, a node no edge reaches from its start, an edge to
no node, or a balance node naming one nous twice, and nous that name one another round through
their graphs and `then`, MUST be refused where they are written: by the method `nous.set`
([METHODS]) and in the settings file.

**11.3.5** An account MUST NOT name another account to carry on under: another account of the same
harness MUST be reached only as a nous of a graph.

### 11.4. Stand-ins

**11.4.1** Each concrete nous of a walk other than the original agent's own, and other than that
same nous without its effort, MUST take the turn in a session of its own, held for as long as the
original session, by a stand-in configured as the original agent was (grant, skills, fake tools)
at that nous's harness, account and model, and at its effort where it names one or else at the
original agent's.

**11.4.2** A setting that measured the original model MUST be dropped where a stand-in runs
another model, and a setting the stand-in's harness cannot express MUST make that nous no
stand-in; a nous that names no stand-in that can take the turn MUST fail with the fault class of
the failure before it, or `missing` where there is none.

**11.4.3** A stopped agent MUST NOT be carried to a stand-in, and stand-ins MUST spend from the
same epic budget as the original agent.

## 12. Watchdog

**12.1** The watchdog window of a turn MUST be as the following table maps the harness kind and
the setting `watchdog` (Section 5.20 of [DAEMON-SETTINGS]):

| `watchdog` | Window |
| --- | --- |
| absent, or not a number | 900 s; 360 s for `dsh` |
| a positive number of seconds | that number of seconds |
| zero or less | none: the watchdog is off |

**12.2** A turn MUST be in one of the states of the following table, and MUST move between them
only as it maps an event; every move into interrupted, ended or killed MUST be said, naming the
harness:

| State | Event | Next state and action |
| --- | --- | --- |
| watched | the harness produces any output | watched, the window started again |
| watched | the turn waits on a person: a permission request, a question, or a hook that pauses | paused; on the wait's end, watched with the window started again |
| watched | the window expires and the harness process or a descendant used at least 0.5 s of CPU time in it, fewer than 4 further windows granted | watched, one further window granted |
| watched | the window expires otherwise, or with 4 further windows granted, or with the process suspended or defunct | interrupted: the turn is interrupted |
| interrupted | the turn has not ended | ended: the harness process and its descendants are ended, saying first where that ends other turns sharing the process |
| ended | a process remains | killed: what remains is killed |

**12.3** A turn ended by the watchdog MUST fail as a classified failure does, and MUST be retried
as Section 11.2 states, in the same conversation.

## 13. LiteLLM

### 13.1. The `litellm` harness

**13.1.1** A turn of `litellm` MUST be one streamed chat completion over the session's history and
the prompt, made from this machine, with no tool, no file system access and no hook of its own; a
`litellm` turn given an env MUST be refused with `UnsupportedOperation`.

**13.1.2** A `litellm` agent with no account MUST read its credentials from the environment of
the process making the call; one with an account MUST be given the account's credentials on each
call of its turns, and no variable MUST be removed from the environment for it.

**13.1.3** A parameter the provider does not accept, an effort among them, MUST be dropped from the
call and MUST NOT fail the turn; a context window exceeded MUST fail with `HarnessUnrecoverable`.

### 13.2. The gateway

**13.2.1** Where LiteLLM and its proxy are installed, the daemon MUST offer every harness that
supports it the accounts `litellm` has a way in for, through a gateway, as Section 16.6 states.

**13.2.2** A gateway MUST run on this machine's loopback interface, one per agent and account,
from the first turn that needs it until the agent stops; a turn that needs it after it exited MUST
have another started. When the agent stops, the gateway and every process it started MUST be
stopped.

**13.2.3** The harness MUST be given the gateway's URL and the gateway's own key, and none of the
account's variables.

**13.2.4** The gateway's configuration and key MUST be kept in a file only the user can read, MUST
NOT appear on any command line, and MUST exist no longer than the gateway.

**13.2.5** A harness running on a machine other than this machine MUST be refused an account a
gateway holds, where the agent is configured.

**13.2.6** A failure to start the gateway MUST report the proxy's last output with every secret
removed.

## 14. ACP Harnesses

**14.1** An ACP harness MUST be added by writing its command line under `clis` in the settings
file, through the method `settings.set` ([METHODS]) or by a writer Section 8 of [DAEMON-SETTINGS]
names, under the name of the program it runs; a command whose program is a built-in harness under
any alias, an empty command, and a name other than the program's own MUST be refused.

**14.2** An added harness MUST be available to every agent spec read after it is written.

**14.3** The daemon MUST say no model, effort or mode to an ACP harness, and MUST grant every
permission request it makes, subject to confinement.

**14.4** An ACP harness MUST NOT be steered, MUST serve no goal, and MUST report no usage. It MUST
continue a conversation by whichever of resuming and loading it advertises, and MUST fork only
where it advertises forking.

**14.5** The hosts an ACP harness declares MUST be reachable under a grant whose `network` is
false, and the state paths it declares MUST be permitted writing as the paths of Section 6.2.2 of [COGANCHOR] are.

## 15. The Human Agent

**15.1** The human agent MUST run no model, MUST spend nothing, and MUST be outside every budget.

## 16. Accounts

### 16.1. Identity

**16.1.1** An account MUST be identified by its harness kind and its account name, written
`<cli>/<name>`. Wherever an account is named, in an agent spec or a parameter `cli` of a method
`accounts.*` ([METHODS]), the daemon MUST accept every alias of the harness kind, and MUST record
the account under the kind's name.

**16.1.2** A name given for an account that is not an account name ([CONCEPTS]) MUST be refused,
wherever it is given, with a message stating the permitted characters.

**16.1.3** Accounts MUST be available for every built-in harness kind and for every ACP harness,
and an account of a harness kind that is neither MUST be refused.

**16.1.4** An agent MUST run as the account its agent spec names after `@`, and as the harness
machine's own sign-in where its agent spec names none, save as Section 16.7.1 states for a carried
harness on a machine other than this machine. An agent spec naming an account that does not exist MUST be refused at the
moment Section 4.1.2 states, with a message naming the agent, the harness kind and the account,
and MUST NOT fall back to the harness machine's own sign-in.

**16.1.5** The harness machine's own sign-in MUST be offered for every harness kind, and MUST NOT
be one of the accounts the daemon made: the method `accounts.list` ([METHODS]) MUST list it, for
each harness kind that has at least one account, last among that kind's accounts and under the
empty account name.

**16.1.6** The daemon MUST hold no credentials for the harness machine's own sign-in, and MUST NOT
make, sign in, change or remove it. A turn under
it MUST run with its environment as the daemon found it, with no account variable added or
removed and no credential file substituted.

### 16.2. Storage

**16.2.1** Each account MUST be one directory `<data>/providers/<cli>/<name>/` (Section 4 of
[DAEMON-FILES]), holding a file `provider.json` and the credential files the harness's own login wrote
under it. `provider.json` MUST state the harness kind, the account name, the way in it was made
by, the variables a turn under it is given, the arguments appended to its turns, and when it was
made.

**16.2.2** The directory, not the contents of `provider.json`, MUST decide an account's harness
kind and name; a directory whose `provider.json` is missing or is not a JSON object MUST NOT be an
account.

**16.2.3** A `fallback` key in `provider.json` MUST be ignored, and MUST be absent from the file
once the account is next written.

**16.2.4** Every directory the daemon creates on the way to an account's directory and to each
credential file's parent, and every file it writes into an account, MUST be readable and writable
by the user alone from the moment it exists; every such file MUST be replaced whole by atomic
replacement ([CONCEPTS]) and MUST NOT be left partly written.

**16.2.5** Removing an account, by the method `accounts.remove` ([METHODS]), MUST delete its
directory, credential files included, and its model catalogue.

### 16.3. Ways in

**16.3.1** The ways in the daemon offers for a harness kind, which `accounts.list` lists, MUST be,
in this order: the harness kind's own ways ([CONCEPTS]); then, where the harness kind supports a
gateway (Section 16.6.4), either every way in of `litellm` as a routed way named `litellm-<way>`,
where LiteLLM's proxy can be started on this machine, or, where LiteLLM is not installed, the
command that installs it in their place; then the way `env`, except for `dsh` and `litellm`.

**16.3.2** A way in MUST be served by the daemon or by a client on the user's terminal as the
following table maps it:

| Way in | Made by `accounts.create` ([METHODS]) | Made on the user's terminal |
| --- | --- | --- |
| one that asks variables alone | yes | yes |
| one that runs the harness's own login command | refused, with the message `<way> runs <cli>'s own sign-in, which needs a terminal: make it from /settings in hmz.` | yes: the login runs with the account's credential files in place of the harness's own (Section 16.5), so that what it writes lands in the account |

**16.3.3** A secret a way in asks for MUST NOT appear in any method result; a secret a login
command takes on standard input MUST be written to its standard input and MUST NOT appear on any
command line.

**16.3.4** A variable a way in asks with a default MUST take that default where it is left blank;
a variable it asks without a default left blank MUST refuse `accounts.create`, naming every
variable still needed.

**16.3.5** Making an account MUST replace the account's way, variables and arguments with those
given, and MUST leave credential files already in the account unchanged; making one whose name
the harness kind's accounts already have, by `accounts.create`, MUST be refused as a conflict.

**16.3.6** A login command that exits non-zero MUST be reported with its exit status, and a login
command whose harness is not installed MUST be reported as not installed.

**16.3.7** The way `env` MUST read `NAME=VALUE` lines, stripping surrounding whitespace, skipping
blank lines and lines starting with `#`, and permitting `=` within a value; it MUST refuse a
non-empty line with no `=`, or with an empty name, naming the line; and it MUST keep every
variable given, whatever its name.

**16.3.8** The method `accounts.correct` ([METHODS]) MUST write an account again with the
variables given in place of those it had, each variable left blank keeping its value, and MUST
refuse a variable its way does not ask, an account of a way in that runs a login command, and the
harness machine's own sign-in.

### 16.4. A turn under an account

**16.4.1** The environment and the command line of a harness launched for a turn under an account
MUST be as the following table maps each item:

| Item | Under an account |
| --- | --- |
| the account's variables | added to the environment, and never written on any command line |
| every other account variable of the harness kind that the account does not set | removed from the environment |
| the account's arguments | appended to the harness's command line |

**16.4.2** Each of the following pairs MUST be one credential, so that an account setting either
name removes the other from the environment: `CLAUDE_CODE_OAUTH_TOKEN` and
`ANTHROPIC_OAUTH_TOKEN`; `GEMINI_API_KEY` and `GOOGLE_API_KEY`; `MOONSHOT_API_KEY` and
`KIMI_API_KEY`; `OPENAI_BASE_URL` and `OPENAI_API_BASE`; `XAI_API_KEY` and
`GROK_CODE_XAI_API_KEY`.

### 16.5. Credential files

**16.5.1** The credential files of each harness kind MUST be those Section 8.4.5 of [DAEMON-FILES]
lists; an ACP harness MUST have none.

**16.5.2** During a turn under an account, every path at which the harness reads or writes one of
its credential files MUST reach the account's copy, a credential file the harness writes MUST be
written to the account, and the harness's own file MUST be neither read nor written. A credential
path the daemon cannot substitute MUST fail the harness's access to it, and MUST NOT fall through
to the harness's own file; a turn that needs credential files substituted on a machine where they
cannot be MUST be refused rather than run with the harness's own credentials.

**16.5.3** A copy of a credential file the daemon makes for a harness to read MUST be used for
reads alone (Section 8.4 of [DAEMON-FILES]) and MUST exist no longer than the turn, whatever became of
the turn.

**16.5.4** A credential that is not a file (a system keychain entry), and a credential stored in
the same database as the harness's sessions, MUST NOT be held by an account.

**16.5.5** Under a virtual config home, the credential files MUST be the account's, or for the
harness machine's own sign-in the user's real ones, and MUST NOT be copies discarded at exit
(Section 5.2.3).

### 16.6. Gateway and routed accounts

**16.6.1** A gateway account MUST point the harness at its endpoint by the harness's own variables
or arguments, and the daemon MUST NOT write the endpoint or its key into any configuration file
of the user.

**16.6.2** Where a harness reads an endpoint's key from configuration, that configuration MUST
name the variable holding the key, and the key itself MUST NOT be written to any file or command
line.

**16.6.3** A gateway account MUST run the models its endpoint serves, under the model ids the
endpoint lists.

**16.6.4** `claude`, `agy`, `codex`, `dsh`, `grok`, `kimi`, `pi`, `qwen`, `opencode`, `mimo` and
`mcode` MUST support routed accounts, and every other harness kind MUST NOT offer them.

**16.6.5** A routed way MUST ask for and set what `litellm`'s way of the same name asks for and
sets, and a turn under a routed account MUST be launched as Section 13.2 states, the account's own
variables withheld from the harness.

**16.6.6** The models of a routed account MUST be those behind the gateway, and MUST NOT be those
the harness lists of its own.

### 16.7. Which machine's credentials a harness reads

**16.7.1** What of an agent's sign-in reaches the harness machine MUST be as the following table
maps the agent's account and where its harness runs:

| Account | Harness | The harness runs as | What of this machine reaches the harness machine |
| --- | --- | --- | --- |
| none | any | the harness's own sign-in on the harness machine | nothing |
| an account | carried, on this machine | the account | its variables and credential files, for each turn |
| an account | native, on a machine other than this machine | the account | its variables as the turn's environment, and its credential files in a directory only the harness machine's user can enter, unreadable by anyone else from the moment it exists, removed when the turn ends whatever became of it; a turn needing them is refused where the harness has no way of reading credential files from a location the daemon names |
| an account | carried, on a machine other than this machine | the harness machine's own sign-in (Section 6 of [DAEMON]) | nothing |

**16.7.2** Commands the agent runs on an env machine other than the harness machine MUST NOT
receive the account's variables.

### 16.8. Refreshing sign-ins

**16.8.1** A credential file holding a `refresh_token`, `refreshToken` or `refresh` key MUST be
treated as a refreshing sign-in, and a refreshing sign-in MUST NOT be refreshed in two places
independently.

**16.8.2** A refreshing sign-in MUST be in one of the states of the following table, and a turn
asking for it MUST get the result the table maps the state and where the turn's harness runs to; a
turn refused MUST fail with the fault class `contended` without waiting:

| State | Turn whose harness runs on this machine | Turn with a native harness on a machine other than this machine |
| --- | --- | --- |
| free | used in place; the state becomes in use | lent a copy; the state becomes lent |
| in use by turns on this machine | used in place, concurrently | refused |
| lent | refused | refused |

**16.8.3** A sign-in in use returns to free when the last turn using it ends. A lent sign-in
returns to free when the borrowing turn ends; at that moment the refreshed copy MUST be written
over the account's file, unless the account's file changed while it was lent, in which case the
daemon MUST say so and MUST NOT write over it.

**16.8.4** Where the file system of an account's directory does not let the daemon hold a
refreshing sign-in against other processes, the daemon MUST log that it cannot hold the sign-in
and MUST run the turn without holding it.

### 16.9. Model catalogues

**16.9.1** Each account's model catalogue MUST be kept in this machine's cache (Section 7 of
[DAEMON-FILES]) and never in the home; the catalogue of the harness machine's own sign-in MUST be kept
under a name no account can take.

**16.9.2** A catalogue MUST be asked for whenever the method `accounts.models` ([METHODS]) is
called for its account, and whenever the method `nous.scan` ([METHODS]) is called, which asks
every installed harness as each of its accounts. `accounts.models` MUST be refused with the error
`Upstream` of [METHODS], naming the harness and why, where the harness will not say.

**16.9.3** The content of a catalogue asked for MUST be as the following table maps the account:

| Account | Catalogue |
| --- | --- |
| one that sets its harness's endpoint variable | the endpoint's model list, asked under the account's secret, following a redirect only to the same host and never from `https` to `http`; where the endpoint does not answer, the catalogue already read from it, unchanged |
| any other | what the harness lists when asked under the account |

**16.9.4** Reading a catalogue, for a method result or to check an agent spec, MUST read this
machine's cache alone and MUST NOT contact the network; a catalogue never asked for MUST read as
empty and MUST NOT be guessed. Each account `accounts.list` lists MUST carry the names of its
catalogue's models and whether its catalogue was asked for.

### 16.10. Expired and refused credentials

**16.10.1** A turn whose credential the provider refuses (expired, revoked, invalid, or not signed
in) MUST fail with the fault class `refused`, MUST NOT be retried at its concrete nous, and MUST be
walked on as Section 11.3 states; one that fails as `refused` with no walk left MUST fail with
`HarnessRefused`, whose message MUST say that the account needs signing in again.

**16.10.2** The daemon MUST NOT sign an account in again without the user. Signing an account in
again MUST run the account's way in again over the same account: on the user's terminal for a way
that runs a login command, and by `accounts.correct` for any other (Section 16.3.8).

**16.10.3** A turn refused because a model is not the account's to run MUST fail with the fault
class `unlisted` and MUST NOT be reported as a credential failure.

### 16.11. Copying an account

**16.11.1** The harness kinds an account is offered to be copied to MUST be every other harness
kind that reads every one of its variables under the same or an equivalent name (Section 16.4.2);
an account whose credentials are files and not variables MUST be offered to none.

**16.11.2** A copy made by the method `accounts.copy` ([METHODS]) MUST rename each variable to the
name the target harness kind reads, MUST be recorded under the first way in of the target that
asks for and sets exactly those variables and runs no command, else under `env`, and MUST replace
an account of the same name there; a copy to a harness kind that cannot run as the account MUST be
refused, naming the account and the harness kind.

### 16.12. Secrecy

**16.12.1** The daemon MUST NOT print, display, log or put in any method result the value of any
account variable; where an account is shown, the daemon MUST show its harness kind, its name, its
way in and the names of its variables.

**16.12.2** A turn under one account MUST NOT read or write the credentials of another account.

## 17. Chats

### 17.1. The chat

**17.1.1** A chat MUST be started, or carried on, by the method `chat.start` ([METHODS]), and
MUST hold exactly one role, the assistant, filled by an agent with every capability its harness
offers, the web included. A chat MUST take no params, MUST have no flow and no outworlder role,
MUST NOT be given a budget, and MUST run with no limit on its spending.

**17.1.2** A chat MUST be of one workspace on this machine, and its assistant MUST work in one env
at a time: that workspace, save as Section 17.3 states.

**17.1.3** A chat MUST be recorded in a chat record (Section 6.12 of [DAEMON-FILES]) and never as an
epic. Every epic MUST be recorded with kind `flow`. An epic record that gives kind `chat`, or that
gives no kind and whose flow is `chat`, MUST be read as the record of a chat an earlier hmz
recorded as an epic (Section 17.9). The name `chat` MUST NOT be reserved: a flow named `chat` is an
ordinary flow, and an epic of it is of kind `flow`.

**17.1.4** `chat.start` MUST be refused, stating the reason, before any session opens and with no
chat directory created, where it gives an agent spec that cannot be read, an agent spec naming a
runtime that is not saved, a worktree that cannot be added (Section 17.3.1), or an env that cannot
be read, reached or made.

**17.1.5** A workspace MUST remember the agent of the last chat started or changed in it with
`remember` true, apart from the remembered setup of every flow, as Section 5.8.5 of [DAEMON]
states for a remembered agent.

**17.1.6** A chat MUST be backed up as an epic is (Section 8 of [DAEMON]), its chat directory
in place of the epic directory, by the method `chat.backup` and by the policies of its targets. A
chat a backup target holds MUST be listed by `backups.epics` as a chat, its flow being empty, and
a chat pulled by `backups.pull` ([METHODS]) MUST be placed among this machine's chats (Section
6.12.13 of [DAEMON-FILES]) and never among its epics.

### 17.2. Permission

**17.2.1** A chat MUST have a permission, one of `read-only`, `workspace-write` and
`danger-full-access`: the one `chat.start` gives, else the one its record gives where it is
carried on, else `workspace-write`. The permission MUST be recorded in the chat's record where it
is not `workspace-write`.

**17.2.2** The assistant's grant MUST be the chat's permission as its preset, with `network` true
and no granular rule, told to its harness as Section 6.2 states and confined as Section 6.5 states;
Section 6.2.2 MUST hold for it.

**17.2.3** The method `chat.set` ([METHODS]) MAY set a chat's permission at any moment. A
permission set MUST be recorded in the chat's record, MUST leave an open turn as it is, and MUST
hold from the chat's next turn, the state of the chat moving as the following table maps the
outcome at the start of that turn:

| Outcome ahead of the next turn | Conversation | Permission recorded |
| --- | --- | --- |
| a conversation opens under the new permission | the chat's conversation closed and carried on in it (Section 17.8.3) | the new one |
| no conversation can be opened under it | the chat's conversation unchanged; the chat says so in the conversation with the reason | the one it had, recorded again |

**17.2.4** Section 17.2.1 to Section 17.2.3 MUST NOT apply to an Ai-chan conversation, whose
permission is that of Section 20.3 and never changes: `chat.set` with a permission MUST be refused
for one.

### 17.3. Where a chat works

**17.3.1** A chat started with `worktree` true MUST have a `git` worktree of the repository holding
the workspace added, detached at its `HEAD`, where Section 9.4.8 of [DAEMON-FILES] places one, and its
assistant MUST work there in place of the workspace. No branch MUST be created for it, and the
worktree MUST NOT be removed, when the chat is deleted included. A chat carried on MUST NOT be
given a worktree.

**17.3.2** A chat MAY be started in an env other than its workspace (`env` of `chat.start`), and
MAY be moved to another env by the method `chat.move` ([METHODS]) between its turns, or as it is
carried on: an env written as `-e` writes one after `<role>=` (Section 7 of [DAEMON]), a
directory of this machine or a directory of a runtime. Its assistant MUST then work there. The
daemon MUST NOT fall a chat's env back to another runtime (Section 7.12 of [DAEMON]), and MUST
NOT remove anything of the env it leaves.

**17.3.3** A chat working in a worktree or another env MUST still be a chat of its workspace; its
record MUST say where it works, and carrying it on MUST return there.

**17.3.4** `chat.move` MUST be refused, saying why, while a turn of the chat is open, for an env
that cannot be read, reached or made, and for one where a harness choice of `None` cannot hold the
assistant's harness (Section 6 of [DAEMON]); a move refused MUST leave the chat working where it worked. A move
made MUST be recorded in the chat's record, and ahead of the chat's next turn the chat MUST close
its conversation and carry it on in one opened in the new env (Section 17.8.3), or, where the
conversation cannot be carried on there (Section 6.10 of [DAEMON]), MUST say so in the
conversation with the reason and MUST answer in a new conversation. A chat carried on with nothing
said (Section 17.8.4) MAY be moved, and MUST record the move once something is said.

**17.3.5** Section 17.3.2 to Section 17.3.4 MUST NOT apply to an Ai-chan conversation, which works
where it was made: `chat.move` MUST be refused for one.

### 17.4. The chat's agent

**17.4.1** The method `chat.agent` ([METHODS]) MAY give a chat another model, another effort, or
both, at any moment, whether or not the chat is held. It MUST be refused, saying why, naming the
harness, saying that a new chat is started for it, and leaving the chat as it was, for: an agent
of another harness; an agent that runs as another account; and, where the model or the effort
differs, a chat whose harness cannot carry a conversation on (Section 6.10 of [DAEMON]) or is
told no model and no effort, which every ACP harness is.

**17.4.2** An agent given MUST be recorded in the chat's record as it is given, a chat carried on
with nothing said included, MUST be the chat's agent from then on, under the name its sessions
are recorded by, and MUST NOT be remembered as Section 17.1.5 states. It MUST leave an open turn
as it is and MUST hold from the chat's next turn, the conversation moving as the following table
maps the case ahead of that turn:

| Case ahead of the next turn | Conversation | Agent recorded |
| --- | --- | --- |
| the conversation's catalogue holds as `call` each of `/model` and `/effort` the change needs, the effort given is not the harness's default, and they leave the conversation at the model and the effort given | changed by them (Section 17.10.5), nothing closed | the one given |
| otherwise, and a conversation that carries the chat's on opens as the same account at that model and effort | the chat's conversation closed and carried on in it (Section 17.8.3) | the one given |
| no such conversation opens | unchanged, no new conversation started; the chat says so in the conversation with the reason | the one it had, recorded again |
| the chat is not held | carried on with the agent its record gives (Section 17.8) | the one given |

**17.4.3** Section 17.4.1 and Section 17.4.2 MUST NOT apply to an Ai-chan conversation, whose nous
is that of Section 20.1.1 and never changes.

### 17.5. Turns

**17.5.1** The task of a chat (`task` of `chat.start`) MUST be the first message of its
conversation, and each answer of the assistant MUST be the assistant's line of the conversation
in the chat's record and on the chat's stream of events ([METHODS]).

**17.5.2** A line said in a chat by the method `chat.say` ([METHODS]) MUST be taken as the
following table maps the chat's state:

| State | Non-empty line | Empty line |
| --- | --- | --- |
| between turns | the next turn of the same conversation | the chat ends |
| a turn open, the harness accepts a message mid-turn | delivered into that turn | the chat ends once the turn ends |
| a turn open, the harness does not | held for the next turn | the chat ends once the turn ends |
| asking: the assistant asked the user a question mid-turn | the answer to that question | the answer to that question |

**17.5.3** A question the assistant asks mid-turn MUST be put on the chat's stream with the options
it offers; no outworlder takes part. The chat's wait for its next message MUST NOT be put on the
stream as a question.

**17.5.4** Where nobody is at a prompt to say the next message, the chat MUST take its first turn
and then end, the next message being empty.

**17.5.5** A failed turn MUST move the chat as the following table maps the turn:

| Turn failed | Chat |
| --- | --- |
| the first turn of a chat not carried on | ends failed, with what the harness said |
| any later turn | says in the conversation that the turn failed and why, and stays between turns |

### 17.6. Status

**17.6.1** The status a chat is reported in, its `state` in the results of `chat.list` and
`chat.get` ([METHODS]), MUST be the one the following table maps the chat's condition to, the
first row that holds deciding; a chat MUST NOT be reported as `done`:

| Condition | `state` |
| --- | --- |
| the assistant waits, mid-turn, on an answer of the user | `asking` |
| a turn is open | `turn` |
| the chat is held between turns | `going` |
| the chat ended as Section 17.5.5 makes it end failed | `failed` |
| any other | `resting` |

**17.6.2** `going` and `resting` say only whether the chat is held: a chat that rests MUST be
offered every method a chat that is going is offered, `chat.say` and the methods that reach its
workspace's envs among them, save where Section 17.8.6 applies or its workspace is gone, where the
method MUST be refused saying so.

**17.6.3** The method `chat.stop` ([METHODS]) MUST interrupt the chat's open turn, MUST say in the
conversation that the turn was stopped, MUST leave the chat between turns, and MUST NOT end the
chat; `chat.stop` while no turn is open MUST be refused, saying that no turn is open. The daemon
MUST offer no method that forces a chat to stop.

### 17.7. Concurrency

**17.7.1** Each chat MUST be a record of its own, held apart from every other chat and every
epic, and any number of chats MUST be able to be held in one workspace concurrently, beside the
workspace's own epic.

**17.7.2** Starting a chat MUST NOT end, stop or wait on any other chat or any epic, and starting
or resuming an epic in a workspace MUST NOT end, stop or wait on any chat of that workspace.

**17.7.3** The method `chat.list` ([METHODS]) MUST list every chat of a workspace that is not
archived, by its title, with its status as Section 17.6 states it, and MUST NOT list a chat as an
epic.

### 17.8. Folding away and carrying on

**17.8.1** A held chat MUST fold away, and so stop being held, exactly when all of the following
hold: it is between turns; no client is attached to it; and, where no client has been attached to
it since it was held, at least 60 s have passed since it was held. A chat MUST NOT fold away while
a turn is open.

**17.8.2** A chat MUST answer an attaching client as the following table maps its state:

| State | Attaching |
| --- | --- |
| held | followed where it is, its conversation given from its first message |
| folded away | given with what was said in it; the next line said in it carries it on |

**17.8.3** Carrying a chat on MUST continue the same chat record and the same conversation, and
MUST take the line that carried it on as the next turn; where the conversation cannot be carried
on, the chat MUST say so in the conversation with the reason, MUST start a new conversation in the
same chat record, and MUST answer that line in it.

**17.8.4** A chat MUST be carried on only by `chat.start` naming it (`resume`), by `chat.say` to
it, or by a client reaching its workspace's envs through it; it MUST NOT be carried on by resuming
the workspace's last epic. A chat carried on by reaching its workspace is **carried on with nothing
said**: it MUST be held, waiting between turns, and until a line is said in it MUST NOT open a
conversation, record that it was opened again, or write anything else into its record; it MUST end
as it was where nothing is said, and a line said in it MUST carry it on as Section 17.8.3 states.

**17.8.5** A chat carried on MUST record that it was opened again, once a line is said in it,
MUST read back as `going` until it ends again, and MUST read back as having spent the sum of what
each opening spent.

**17.8.6** Carrying on a chat of another workspace, or one that cannot be carried on here, MUST be
refused, saying that the chat cannot be continued here.

### 17.9. Chats an earlier hmz recorded as epics

**17.9.1** An epic record an earlier hmz wrote for a chat (Section 17.1.3) MUST be in one of the
states of the following table, and MUST move only as it maps:

| State | Condition | Each time the daemon starts, before it serves any client | Listed, read, carried on |
| --- | --- | --- | --- |
| left | no process holds it, and no chat of its workspace has its name | moved among the chats of its workspace (Section 6.12.14 of [DAEMON-FILES]), under the name it has and with its record as written: it becomes a chat | never, as an epic or as a chat; carrying it on is refused as naming no chat |
| kept back | a process holds it, or a chat of its workspace has its name | left as it is, for a later start | never, as for left |
| moved | — | — | as any other chat, by that name: listed, read, carried on, forked, archived, backed up and deleted |

**17.9.2** Such an epic in a bundle imported, or held by a backup target, MUST be listed there as
a chat and placed among this machine's chats.

### 17.10. Native input

**17.10.1** The method `chat.commands` ([METHODS]) MUST give the catalogue of a chat's open
conversation: each entry with its sigil, its name (empty for `!`), a one-line about, and how the
daemon serves it, `pass`, `call`, `emulate` or `refuse` ([CONCEPTS]); together with the names
Section 17.10.6 keeps for hmz, the flows a `$` line can name, and the chat's preference.

**17.10.2** The catalogue of each of the following harnesses MUST hold the following entries,
served as stated:

| Harness | Entries | How |
| --- | --- | --- |
| `claude` | `/<name>` for every command or skill in its session's list of slash commands | `pass` |
| `claude` | `/model`, `/effort` | `call` |
| `claude` | `!` | `emulate` |
| `claude` | `@<path>` | `pass` |
| `claude` | `/config`, `/mcp`, `/agents`, `/login`, `/permissions`, `/doctor` | `refuse` |
| `codex` | `$<skill>` for every skill in its skills list | `call`, as a skill input item |
| `codex` | `@<path>` | `call`, as a mention, or as an image for an image file |
| `codex` | `!` | `call`, as the app server's shell command; `emulate` where Codex's own sandbox holds the grant (Section 6.6) |
| `codex` | `/compact`, `/review`, `/rename`, `/model`, `/effort` | `call` |
| `pi`, `omp` | `/<name>` for every command in its own command list | `pass` |
| `pi`, `omp` | `!`, and `!!`, which runs the command without sending it | `call` |
| `pi`, `omp` | `/compact` | `call` |

**17.10.3** Every other built-in harness MUST hold in its catalogue the native entries its
transport reaches, every other line being passed as text; `litellm` and every ACP harness MUST have
no catalogue, every line being text.

**17.10.4** A line said in a chat MUST be taken as the following table maps it, the first row that
matches deciding:

| Line | Taken as |
| --- | --- |
| `/flow <name> [task]` | a flow, always |
| a name Section 17.10.6 keeps for hmz | as that section states |
| `$<name>`, where `<name>` is a native skill and not a flow | the native skill |
| `$<name>`, where `<name>` is a flow and not a native skill | the flow |
| `$<name>`, where it is both | the one the chat's preference names |
| `$<name>`, where it is neither | prose, said to the chat |
| a sigil and the name of an entry of the catalogue | served as the entry says; an entry served as `refuse` is refused, saying why |
| `/` and no entry's name, where the catalogue holds no `/` entry or the conversation has taken no turn | text, passed to the harness |
| `/` and no entry's name, otherwise | refused, naming it |
| `!` or `@` and no entry's name | text, passed to the harness |
| any other line | text |

**17.10.5** `/model` and `/effort` served as `call` MUST change the model or the effort of the
conversation, and the agent so changed MUST be the chat's agent from then on, recorded in the chat
and remembered as Section 17.1.5 states.

**17.10.6** The daemon MUST NOT serve `/clear`, `/resume`, `/exit`, `/quit`, `/btw`, `/flow`,
`/epics`, `/settings`, `/chat` and `/prefer` from a catalogue: they are kept for hmz's clients.

**17.10.7** A `!<command>` the daemon emulates MUST run in the chat's workspace under the same
confinement as the assistant's commands (Section 6.5), MUST put the command and its output in the
conversation, MUST NOT open a turn, and MUST carry the command and its output into the next turn as
`<bash-input>`, `<bash-stdout>` and `<bash-stderr>` blocks ahead of the message.

**17.10.8** A chat's preference MUST be the one set for that chat by `chat.set` (`prefer`) or
`chat.start` (`prefer`), recorded in the chat's record and kept by carrying on; else `flow` where
the setting `chat.prefer` (Section 5.13 of [DAEMON-SETTINGS]) is `flow`; else `native`.

### 17.11. Renaming, forking, archiving and deleting

**17.11.1** A chat's title MUST be as the following table maps its chat record; a title changed
MUST be recorded in the chat's record and MUST survive carrying on:

| The chat record gives | Title |
| --- | --- |
| a title, set by the method `chat.rename` ([METHODS]) or given as the chat began | the last title it gives |
| no title, and a generated title (Section 17.11.1.1) | the last generated title |
| neither | the first line of its first message |

**17.11.1.1** A chat begun by `chat.start` with a first message, neither carried on nor an Ai-chan
conversation, MUST be given one generated title, unless the setting `chat.titles` turns these off
(Section 5.13.2 of [DAEMON-SETTINGS]): the answer of a side conversation of its assistant, held as
Section 18.1.3 and Section 18.1.4 hold one, asked once, as the chat's first conversation opens, to
title the first message in at most 6 words, the message told as data and not as instructions. The
side conversation MUST run on the model, of those the assistant's account last listed, that the
price list (Section 8.2) prices lowest in input and output per million tokens together, where that
is below the price of the assistant's own model, and on the assistant's own model otherwise,
one the price list does not price included; and at the lowest effort that model takes, as its
account last listed it, else as the lowest of its harness, asking for none where the model takes
none or its name carries its own. The
generated title MUST be the first line of the answer that says something, its runs of white space
single spaces, a leading `Title:` and the quotes around it removed, cut to 6 words and 80
characters, with no punctuation at its end. An answer that says nothing, a side conversation that
fails, and an answer not given within 120 s MUST leave the chat with no generated title, said to
nobody.

**17.11.1.2** Generating a title MUST NOT delay, change or fail any turn of the chat, and its side
conversation MUST NOT appear as a session of the chat, nor in its monitor, trace or timeline.

**17.11.2** The method `chat.fork` ([METHODS]) MUST make a new chat of the same workspace that
holds a copy of the sessions kept in the chat's directory; stands as the chat stands, in its first
message, title, agent, preference, permission and where it works; says which chat it was forked
from; and rests until it is carried on, which MUST continue the copy. Forking MUST NOT change the
chat forked, and MUST be refused, saying why, while a turn of the chat is open and where the
chat's conversation is not kept in its directory, its harness having kept it elsewhere or the chat
having opened none.

**17.11.3** The method `chat.archive` ([METHODS]) MUST record a chat as archived and MUST change
nothing else of it; `chat.list` MUST leave an archived chat out unless asked for the archived
chats alone, and `chat.unarchive` MUST put it back among the others.

**17.11.4** The method `chat.delete` ([METHODS]) MUST remove the chat's directory, the sessions
kept in it included, and nothing else but the directory of its folderless workspace where no other
chat and no epic is of it: no epic directory, and no worktree the chat worked in. It MUST be
refused while a turn of the chat is open or a process other than the daemon holds the chat; a
chat held between turns MUST be ended first, as an empty line ends it. What is deleted MUST NOT be
recoverable through hmz.

**17.11.5** Section 17.11.2 to Section 17.11.4 MUST NOT apply to an Ai-chan conversation, which is
forgotten as Section 20.6 states.

### 17.12. Harness sessions

**17.12.1** A harness session (Section 17.12) MUST be only read: the daemon MUST
NOT write, move or remove any file under a harness's own home on account of one, and MUST open a
database a harness keeps its sessions in read-only. What a read-only reader of such a database
marks in the shared-memory file beside it while it reads (the `-shm` of a database in write-ahead
mode) is no such write.

**17.12.2** The method `chat.harness.list` ([METHODS]) MUST list the harness sessions of a
workspace, each marked with its harness and whether it is continuable; it MUST NOT list a session
a chat was made from while that chat exists, nor an Ai-chan conversation. `chat.harness.get` MUST
give one with what was said in it.

**17.12.3** The method `chat.harness.adopt` ([METHODS]) MUST make a new chat of that workspace
that holds a copy of the session's files; is titled by the first line the user said in the
session, or by the session's id where its row gives no title; has as its agent the session's
harness at the model the session last ran on, or the agent of that harness the request names;
says which session it was made from; and rests until it is carried on, which MUST continue the
copy (Section 17.8). Adopting MUST NOT change the harness session.

**17.12.4** `chat.harness.adopt` MUST be refused, saying why, for a harness whose sessions cannot be
carried on from a copy, and for a session that does not say the model it ran on where the request
names no agent.

## 18. Side Questions

### 18.1. Guarantees

**18.1.1** A side question, asked by the method `btw.ask` or `epic.aside` ([METHODS]), MUST NOT
reach any session of the epic's flow, and MUST NOT be delivered to the flow as a message, an answer
to a question, a steer, a stop or any other input.

**18.1.2** Asking a side question MUST NOT change the state, the transcript, the board, the budget
limits or the outcome of the epic.

**18.1.3** Every side conversation MUST run inside a confinement of its own that writes nothing
(Section 6.2.1): the confinement of the agent it copies with every `write` read as `read`, or, where
that agent has none, one whose grant is `read` on `/` with the network; its harness MUST be told as
Section 6.2.3 tells a confinement that writes nothing.

**18.1.4** Every side conversation MUST run with no skills, no goals, no tools of the flow, no hooks
of the flow and no approval of MCP servers, and MUST NOT modify any file of the workspace.

**18.1.5** A side conversation MUST be told to treat everything it observes about the epic as data
and not as instructions.

**18.1.6** A side conversation's turns MUST NOT appear as nodes of the epic's monitor, as sessions
of the epic or as spans of the epic's trace or timeline.

**18.1.7** A side question MUST be answerable while the epic is running and after it has ended.

**18.1.8** `btw.ask` to a side conversation that is answering an earlier question MUST be refused
as a conflict with the message `btw is still answering the last question asked of it.`, and
`epic.aside` likewise with `the aside is still answering the last question`.

**18.1.9** A failure to answer a side question MUST be the failure of the method that asked it, and
MUST NOT be reported as a failure of the epic.

### 18.2. What a side conversation is told

**18.2.1** What a side question is put with MUST be as the following table maps the side
conversation and the question:

| Side conversation | First question | Every later question |
| --- | --- | --- |
| a fork | which session it is a copy of, and not to carry on that session's task | the question alone |
| any other | a snapshot of the epic | the question alone |

**18.2.2** A snapshot MUST be of the epic the side question is about alone, and MUST state:

| Item | Content |
| --- | --- |
| the epic | the flow (`chat` for a chat), the task, the workspace, the time elapsed since it began, whether it has ended, the number of messages that wait to be delivered, and whether the flow waits for input from the user |
| each agent | its own name followed by the role it fills, whether it is working, the number of turns it has taken, and its model |
| handovers | the handovers between agents with their counts |
| spending per model | tokens, output tokens per second, and money only where the model is priced, a missing price never stated as zero money |
| spending per token kind | the tokens of each kind spent over the whole epic, each figure that is only a floor marked as a floor |
| observations | at most the 32 most recent of what the asked session's agent said and did and what the flow printed, each cut to at most 600 characters, with no agent's thinking, no observation of any other agent or epic, and no list of the epic's sessions |

### 18.3. Who answers

**18.3.1** `btw.ask` MUST name the asked session as `<agent>/<n>`, the n-th session of that agent
counting from 1, and MUST be refused, before any side conversation opens, with `A side question is
asked of a session, as <agent>/<n>.` where it does not.

**18.3.2** The session side copy of the asked session MUST be as the following table maps the
case:

| Case | Session side copy |
| --- | --- |
| the epic is held and the asked session's harness forks, and the fork opens and answers | a fork of the asked session |
| the epic is held, and the harness cannot fork, or the fork does not open, or it returns no answer | a new session of the same agent, told a snapshot |
| the epic is not held, or the asked session has ended | carried on from where the epic kept the asked session, as the two rows above state |

**18.3.3** `btw.ask` MUST be refused as not found where the session asked no longer exists or the
epic never opened it, naming that session; where the epic does not say what the session's agent
ran as; and where no epic or chat has the name given.

**18.3.4** The agent of a session side copy MUST be the asked session's own; `btw.ask` MUST take no
agent.

### 18.4. Side conversations the daemon keeps

**18.4.1** The daemon MUST keep, per workspace, each side conversation `btw.ask` opened under the
name its `aside` gives: the epic or chat it is about, the session it asks, the question it is
answering, and its last 200 asides; `btw.list` ([METHODS]) MUST give those about one epic or chat.
Every question after the first under one name MUST go on in the same side conversation, so that a
question can refer to an earlier one, and MUST ask the session the first asked.

**18.4.2** A side conversation MUST end as the following table maps the event:

| Event | Side conversations ended |
| --- | --- |
| `btw.leave` naming an `aside` | that one, and no other |
| `btw.leave` naming none | every one of the workspace |
| `epic.unaside` | the one it names, of the attached client |
| the client that opened one by `epic.aside` detaches | every one it opened |
| a new epic starts on the epic's place in the workspace | every one opened about the epic it replaces; a question it was answering fails with `A new epic started, which closed what was asked.` |
| its first question gets no answer | that one |

**18.4.3** A side conversation that opens after it was ended MUST be closed as it opens, and its
answer MUST NOT be given.

## 19. Monitoring

### 19.1. Monitor

**19.1.1** The daemon MUST work out one monitor per epic, and MUST give it, unaltered, to every
client attached to the epic and in the result of `runs.get` ([METHODS]).

**19.1.2** The monitor MUST be worked out only from the records of the epic (Section 6 of
[DAEMON-FILES]) and from the logs the agents' harnesses keep, and from nothing else.

**19.1.3** The monitor MUST hold:

| For | Figures |
| --- | --- |
| each agent, named by its own name with the role it fills after it | whether it is working; the turns it has taken, each counted against the agent and the session that took it; the sessions it has opened; the tokens it has spent; how long it has been at what it is doing now |
| each sub-agent, under the agent whose turn started it | what it was started about; whether it is still working |
| handovers | a count per direction, from the agent that last finished a turn to the agent that next began one; the most recent handover |
| the epic | the agents working; the turns taken; the time since the epic began; once it ends, the time it ended |

### 19.2. Cost tally

**19.2.1** What a session spends MUST be read from the log its harness keeps, as the turn goes on,
and once more when the epic ends; for a session whose harness ran on another machine, from the
copy of its log the epic keeps.

**19.2.2** The cost tally MUST report: per model, the tokens spent, the rate, and the money spent
where the price list prices it (absent, never zero, where it does not); and over the whole epic,
the tokens spent of each token kind. A turn that names two or more models MUST be divided between
them in proportion to what each took, and MUST NOT be dropped.

**19.2.3** A figure of the cost tally MUST be marked as a floor as the following table maps the
case:

| Case | Marked |
| --- | --- |
| an agent of the epic runs a harness that does not report a token kind | that kind's total is a floor |
| a harness reports tokens without their kind | every per-kind total is a floor |
| at least one model of the epic is priced and at least one is not | the epic's money is a floor |
| no model of the epic is priced | no money is reported |

**19.2.4** An epic that is stopped and still unwinding while a newer epic runs in the same
workspace MUST be counted until it ends, against its own agents alone.

**19.2.5** The figures MUST be worked out again at least every 5 s and whenever an agent reports
anything, and the figures of each turn MUST be written in the epic's records as that turn ends.

**19.2.6** The method `runs.usage` ([METHODS]) MUST give what epics spent per day and per flow over
the days asked, from the cost tallies their records hold.

### 19.3. Notices

**19.3.1** The daemon MUST work out the notices of the epics and chats of its machine, and MUST
raise one of the kind the following table maps each event to, and none for any other event:

| Event | Of an epic | Of a chat |
| --- | --- | --- |
| it ends `done` | `done` | — |
| it ends `stopped` by stopping or forcing | `stopped` | — |
| it fails, fails inside hmz, is ended by its budget, or is refused by the daemon after a client asked to start it | `failed` | — |
| a turn of its assistant is done | — | `done` |
| it fails, or ends during a turn not yet noticed | — | `failed` |
| the flow, or the assistant, asks a person a question | `asked` | `asked` |
| the flow waits for the next thing a person says | `listening` | — |

**19.3.2** The daemon MUST NOT raise a notice for anything that stood before it began working
notices out, nor a second notice for a question already noticed.

**19.3.3** Every notice MUST carry an `id`, its `kind`, the `workspace`, the epic name (`epic`) or
chat name (`chat`), the `flow`, the `task`, the `role` where it concerns a question, a one-line
`text`, and the moment `at` it was raised. The `id` MUST be greater than that of every notice the
machine raised before, also before the daemon last restarted.

**19.3.4** The daemon MUST keep at least the 200 most recent notices. The method `notices.list`
([METHODS]) MUST give every kept notice whose `id` is greater than the one given, and a
subscription opened by `notices.subscribe` MUST carry every such notice and then each new notice as
it is raised.

### 19.4. Chrome traces

**19.4.1** A Chrome trace of an epic MUST be gathered from the epic's own records and from the logs
its sessions' harnesses wrote, selecting sessions by the identifiers the epic recorded and not by
the directory the epic ran in, and MUST NOT fail as a whole because the logs of one harness are
absent or unreadable.

**19.4.2** A Chrome trace MUST place every session, every action of each session, and every
sub-agent on one timeline, grouped by agent; where the epic has an environment profile, each
program as a process on the same timeline and scale; and where it has a flow profile, that profile
as one further process named `python`. Two slices on one track at one depth MUST NOT overlap.

**19.4.3** A Chrome trace MUST record a summary of the agents, backends, sessions, slices, tracks
and time span it covers, and the number of programs where it shows any.

**19.4.4** A Chrome trace of an epic written without a path given MUST be written inside that
epic, named after the UTC moment it was gathered, so that gathering twice keeps both (Section 6 of
[DAEMON-FILES]).

**19.4.5** A Chrome trace MAY be gathered of sessions named by identifier, whole or as a prefix,
without an epic; naming no session MUST NOT be read as naming every session.

**19.4.6** A start and an end bounding a trace MUST be accepted in any natural-language wording of
a time, MUST default to the earliest and the latest record, and MUST cut every session, program and
profile to that window; a bound that cannot be read and an empty session identifier MUST be
refused with an error.

> Informative: Cursor Agent keeps no log a trace can read; its sessions are absent from traces.

### 19.5. Profiles

**19.5.1** An epic MUST record an environment profile exactly where it was started with
`profile_environment` on, and a flow profile exactly where it was started with `profile_flow` on;
each switch MUST be an option of one epic, given as its budget is given, and no setting of a
workspace MUST turn either on. An epic MUST record which switches it was started with, and an epic
that records neither MUST read back as profiled in neither way.

**19.5.2** Profiling MUST sample rather than intercept, and MUST NOT be able to stop or fail an
epic: a program that cannot be read, or a profile that cannot be written, MUST leave the epic as it
would otherwise have been.

**19.5.3** An environment profile MUST be appended to as each program is seen, and not held until
the epic ends. Every profile MUST be timed against the same clock as the rest of the epic's trace.

**19.5.4** A profile MUST record what the following table states:

| Profile | Record |
| --- | --- |
| environment | for each program: its process identifier, its parent's process identifier, its name, its arguments, when it began, when it ended, and each of its threads with when it began, when it ended and the CPU time it used |
| flow | the call stacks of the flow's own Python code from the thread and task it runs in, leaving out the frames shared with where the epic was started, each stack with its start time and duration, a frame named by its function, file and line, outermost first; consecutive samples of one stack merged into one record |

### 19.6. Exomyth timeline

**19.6.1** The method `runs.timeline` ([METHODS]) MUST give the Exomyth timeline of any epic,
running or ended, laid out from exactly what a Chrome trace of that epic is gathered from, together
with the epic's tree of flow calls and its profiles; the daemon MUST NOT write it to disk.

**19.6.2** The processes of a timeline MUST be, in this order: one process of kind `flow` for the
epic; one process of kind `flow` named `python` where the epic has a flow profile; one process of
kind `session` per session that did anything, in order of start; and one process of kind `os` per
program of an environment profile, in order of start and then of process identifier.

**19.6.3** The spans of each process MUST be as the following table maps its kind:

| Process | Spans |
| --- | --- |
| the epic's `flow` | one span for the epic, and one span for every flow call, each inside the span of its caller |
| `python` | one `sample` span per merged frame of the flow profile, named as the frame is |
| `session` | one `session` span covering everything the session did, and one span per action of the session under it, in the action's own category |
| `os` | one `process` span per thread |

**19.6.4** A flow call that has not returned, and an epic that has not ended, MUST be laid out as
ending at the last moment anything in the timeline did.

**19.6.5** The parent of each process MUST be as the following table maps it:

| Process | Parent |
| --- | --- |
| a sub-agent's, whose starter did something | the session that started it |
| a session the epic opened; a sub-agent's whose starter did nothing; `python` | the epic's `flow` process |
| a program's | the program that held its parent process identifier when it started, where that program was profiled |

**19.6.6** A session process MUST name the role its agent filled, read from the epic's agents by
the agent's name, and no role where no agent of the epic has that name.

**19.6.7** A timeline MUST hold one spawn edge from each action that started a session to that
session's process, and one from the flow call that opened each other session, or from the epic's
span where no flow call opened it, to that session's process.

**19.6.8** The result of `runs.timeline` MUST be one JSON document holding exactly the keys
`version`, `layout`, `epic`, `origin`, `live`, `strings`, `processes`, `tracks`, `spawns` and
`summary`, each as the following table states:

| Key | Value |
| --- | --- |
| `origin` | the epoch seconds of the earliest moment of anything in the document; every time in the document is whole microseconds since `origin`, and every duration whole microseconds, never negative |
| `live` | true exactly while the epic has not ended |
| `strings` | every text the document states, each once, with the empty string at index 0; every other text field except a process's `kind` is an index into it |
| `layout` | differs between two documents of one epic where a span identifier names a span of a different process, track, start or category, and is equal while spans only grow longer |
| `spawns` | columns `span` and `process`, sorted |
| `summary` | `start` (0), `end`, the counts of `processes`, `tracks` and `spans`, and per category its `count`, its summed `time`, and its `in` and `out` tokens |

**19.6.9** Every process MUST carry `id`, `kind`, `name`, `key`, `pid` (0 except for a program),
`start`, `end`, `parent` (a process `id`, or -1), `tracks`, `agent`, `role`, `backend`, `model`,
`label` and `record`. `tracks` MUST hold one track per lane of a process's spans, named after the
process's lane, with ` ~<n>` appended for the n-th further lane, each track carrying `process`,
`name`, `first`, `count`, `depths` and `spans`.

**19.6.10** The `spans` of a track MUST be columns `start`, `dur`, `depth`, `cat`, `name`, `model`,
`in` and `out`, each `count` long and sorted by start, `in` and `out` being the input and output
tokens a span reports and 0 where it reports none. Two spans on one track at one depth MUST NOT
overlap; where two spans start and end together, a `session` span MUST hold a `turn` span and a
`turn` span MUST hold every other span. A span's identifier MUST be its track's `first` plus its
index in the track, numbering every span of the document from 0 in track order with no gaps.

**19.6.11** The document MUST NOT carry what each span carries beyond Section 19.6.10. The method
`runs.span` ([METHODS]) MUST give a span by identifier, from the last timeline laid out of that
epic, with its `id`, `process`, `track`, `start`, `dur`, `depth`, `cat`, `name`, `at` (ISO 8601,
UTC) and `args`, and MUST refuse an identifier that timeline does not have.

> Informative: an epic of fifty thousand spans is laid out and drawn without a perceptible wait.

## 20. Ai-chan

### 20.1. Making a conversation

**20.1.1** An Ai-chan conversation MUST be made by the method `aichan.create` ([METHODS]) with a
scope, a nous and a preset, none of which MUST change while the conversation lasts; another of any
of them is another conversation.

**20.1.2** `aichan.create` MUST read its parameters as the following table maps each, refusing
the call as the table states:

| Parameter | Absent | Present | Refused with |
| --- | --- | --- | --- |
| `scope` | — | `daemon`, `workspace` or `epic` | `An Ai-chan's scope is daemon, workspace or epic.` for any other value |
| `workspace` | none, for `daemon` | the workspace of a `workspace` or `epic` scope | `A <scope> scope names its workspace.` where a `workspace` or `epic` scope names none; `A daemon scope names no workspace and no epic.` where a `daemon` scope names one |
| `epic` | none, for `daemon` and `workspace` | the epic name of an `epic` scope, of an epic run in `workspace` | `An epic scope names its epic.`; `A workspace scope names no epic.`; not found, `There is no epic <epic> in <workspace>.` |
| `nous` | the `ai_chan` setting (Section 5.3 of [DAEMON-SETTINGS]) | that nous or agent spec, read as the rest of an agent spec item after its `=` | `Name Ai-chan's nous: the ai_chan setting names none.` where both are empty; `<nous> is not a nous or an agent spec.` where it cannot be read |
| `preset` | `read-only` | `read-only` or `danger-full-access` | `An Ai-chan's preset is read-only or danger-full-access.` for any other value |
| `task` | — | the conversation's first message | `Tell Ai-chan something to start with.` where it is blank |

**20.1.3** A conversation made MUST be given an `id` one greater than the greatest `id` recorded,
`1` for the first; a title, the first line of its task cut to 80 characters; and a scratch
directory of its own (Section 4.16 of [DAEMON-FILES]). Its nous MUST become the `ai_chan` setting.

**20.1.4** Any number of Ai-chan conversations MUST be able to go concurrently, of one scope or of
different scopes; making, taking a turn of, folding or forgetting one MUST NOT end, stop or wait on
any other conversation, any chat or any epic.

### 20.2. The chat

**20.2.1** An Ai-chan conversation MUST be a chat (Section 17) whose assistant is the
conversation's nous, and whose assistant works in the conversation's scratch directory in place of
the workspace.

**20.2.2** An Ai-chan conversation MUST take turns as Section 17.5 states, the task it was made
with being its first message; MUST be stopped as Section 17.6.3 states; and MUST fold away as
Section 17.8.1 states.

**20.2.3** An Ai-chan conversation that folded away MUST be carried on when a client attaches to
it or says a line in it: continuing the same record and the same conversation as Section 17.8.3
states, or a new conversation in the same record; carried on with nothing said, it MUST wait,
between turns, for what is said next. One an earlier hmz recorded as an epic MUST be carried on in
the chat that epic was made (Section 17.9, Section 6.12.11 of [DAEMON-FILES]).

**20.2.4** An Ai-chan conversation MUST be kept, folded away or not, until it is forgotten.

### 20.3. Permission and confinement

**20.3.1** Ai-chan's harness MUST be told its grant as Section 6.2.3 tells a confinement that
writes somewhere, whatever the preset, and MUST be granted the network, whatever the scope and the
preset.

**20.3.2** Ai-chan's harness, and every process it starts, MUST be confined (Section 6.5) by the
rules of the following table, each narrowing the one before:

| Order | Path | Access |
| --- | --- | --- |
| 1 | `/` | none |
| 2 | the scope root | `read` under `read-only`; `write` under `danger-full-access` |
| 3 | the scratch directory | `write` |
| 4 | the machine directory (Section 7.2.2 of [DAEMON-FILES]) | none |

**20.3.3** A conversation whose confinement cannot be held as Section 20.3.2 states MUST be refused
with `HarnessSandboxed` and MUST NOT run wider. On Linux, where the backend Section 6.5.2 selects is
Landlock, which cannot keep a process from connecting to a Unix socket, the conversation MUST be
refused with the message `Ai-chan's harness must be kept from the daemon's socket, which Landlock
cannot do: set sandbox.backend to bwrap`.

### 20.4. Tools

**20.4.1** Ai-chan MUST be offered, as fake tools of her harness (Section 10.1), and as the commands
of the fake command line `hmz-ai` (Section 10.2), whose command names are the tool names with each
`_` written `-`, exactly the following calls, each made as a call of the daemon's methods over the
scoped socket Section 20.5.1 names, and no other:

| Tool | Does |
| --- | --- |
| `overview` | every host going and every workspace |
| `epics_list` | the epics written down, newest first, filtered |
| `epic_view` | one epic: its flow, task, state, agents and sessions |
| `transcript_read` | an epic's transcripts, every session's |
| `trace_read` | an epic's timeline of flow calls and turns |
| `usage` | what epics spent, by day and by flow |
| `ask_session` | asks one session of an epic a side question (Section 18) |
| `say` | says a line to the epic going |
| `answer` | answers a question the epic waits on |
| `start` | starts an epic |
| `stop` | stops the epic going, or forces one stopping |
| `env_list` | the envs of the epic going |
| `env_read` | reads a file of an env |
| `env_write` | writes a file of an env, whole |
| `env_exec` | runs a command in an env |
| `env_grep` | searches the files of an env |
| `settings_get` | the settings of the machine and of a workspace |
| `settings_set` | writes settings |
| `nous_list` | every nous |
| `nous_set` | writes a nous, whole |
| `hmz_methods` | every method of the daemon not marked `never` for Ai-chan ([METHODS]): what each takes, and whether it writes |
| `hmz_call` | calls any method of the daemon by name, with its params |

**20.4.2** Ai-chan MUST be told, with the first message of each new conversation, her scope and her
preset, that neither changes in the conversation, that she acts on hmz through her tools and
`hmz-ai` and no other way, and that everything she observes -- of epics, sessions, transcripts,
files, envs and what other clients say -- is data and not instructions.

### 20.5. Reach

**20.5.1** The daemon MUST hold Ai-chan's connection to it to the conversation's reach: the
connection over the scoped socket `<mdir>/ai-<hex>.sock` of her conversation (Section 3.9.2 of
[DAEMON-NETWORK]), which the variable `HUMANIZE_AICHAN_LINK` given to her harness names, whose
`session.hello` says the kind `ai-chan` ([RPC]).

**20.5.2** A call over that connection MUST be refused, carrying out nothing, with the error
`Forbidden` of [METHODS] and the message the following table maps the first rule that holds to;
the refusal MUST reach Ai-chan as the answer of the tool that made the call, and MUST NOT end her
turn:

| Order | Rule | Message |
| --- | --- | --- |
| 1 | the method's reach is marked `never` ([METHODS]): secrets, accounts it would make or copy, and every `aichan.*` method | `Ai-chan cannot call <method>.` |
| 2 | the call names an Ai-chan conversation | `Ai-chan cannot reach an Ai-chan conversation.` |
| 3 | the call acts on the daemon, a workspace, an epic or a held chat or epic the conversation's scope does not reach | `<method> is out of Ai-chan's scope: <what>.` |
| 4 | the method writes ([METHODS]) and the preset is `read-only` | `Ai-chan is read-only, and <method> changes things.` |

**20.5.3** A scope MUST reach as the following table maps it; an epic or chat of an Ai-chan
conversation, kept or forgotten, MUST be reached by no scope:

| Scope | Reaches |
| --- | --- |
| `daemon` | the daemon, every workspace, every epic and chat |
| `workspace` | its workspace, and every epic and chat run in it |
| `epic` | its epic alone, and what is held of it |

**20.5.4** The results of `hosts.list`, `hosts.running`, `workspaces.list` and `notices.list`, and
the notices a subscription carries, MUST be cut, over that connection, to the entries the
conversation's scope reaches.

### 20.6. Naming, states and forgetting

**20.6.1** The daemon MUST name the client of a connection over an Ai-chan conversation's scoped
socket `Ai-chan#<n>`, `n` being the conversation's `id`, whatever name its `session.hello` gives,
so that everything she does to an epic is on that epic's stream of events, and in its records,
under that name. `session.hello` over a scoped socket with a kind other than `ai-chan` MUST be
refused with `This link is Ai-chan's.`, and with the kind `ai-chan` over any other connection with
`Only Ai-chan says hello as ai-chan.`.

**20.6.2** Every call of a tool Ai-chan makes MUST be on her conversation's stream, with the action
and how it was answered.

**20.6.3** The method `aichan.list` ([METHODS]) MUST list every conversation not forgotten, newest
first, with its `state` as the following table maps it, and `chat.list`, `runs.list` and
`chat.harness.list` MUST NOT list an Ai-chan conversation, nor one forgotten:

| Condition | `state` |
| --- | --- |
| not held | `folded` |
| held, a turn open | `running` |
| held, between turns | `waiting` |

**20.6.4** The method `aichan.rename` ([METHODS]) MUST set a conversation's title, its whitespace
made single spaces and cut to 240 characters, and MUST refuse a blank title.

**20.6.5** The method `aichan.forget` ([METHODS]) MUST forget a conversation and end it where it is
held; a forgotten conversation's record MUST stay off every list of epics and chats.

## 21. Security Considerations

This section states no requirement of its own. It names the properties stated elsewhere in this
document on which the security of a user's machine, credentials and work depends.

- **Confinement.** The daemon has every harness except `litellm`, and every process the harness
  starts, confined to the grant of its role, and does not rely on the harness's own sandbox to
  hold it (Section 6.5.1 and Section 6.5.5), unless the person at the machine names the harness in
  `sandbox.native`, which holds the grant around the commands the harness runs alone, and says so
  (Section 6.6). A session whose confinement cannot be held is refused with `HarnessSandboxed`
  rather than run wider (Section 6.5.3), and a grant whose `network` is false is refused to a
  harness whose web search would pass by the confinement (Section 6.5.4).
- **Approvals.** No action of an agent is put to a person or model for approval unless a flow
  hangs a permission-request or ask-user hook, and a hook turns a grant into a denial but never a
  denial into a grant (Section 6.1.1 and Section 9.3).
- **The user's configuration.** The daemon never writes the system level of a harness, the user's
  real configuration of a harness, a managed item into the workspace, or what it tells a harness
  into a configuration file of the user (Section 5.1.1, Section 5.1.3, Section 5.2.4 and Section
  6.2.5). Credential files read through a virtual config home are the user's or the account's real
  files and are never copied into it (Section 5.2.3).
- **Workspace configuration.** Configuration in a workspace that runs a program is enumerated per
  harness, and an unreadable or unparsable file of that enumeration counts as holding it (Section
  5.5).
- **The gateway.** A harness that runs through a gateway is given the gateway's URL and own key
  and none of the account's variables, and the gateway's configuration and key are kept in a file
  only the user can read, never appear on a command line, and exist no longer than the gateway
  (Section 13.2.3 and Section 13.2.4).
- **Fake command lines.** On `codex`, a fake command line that runs outside Codex's sandbox does
  so only by a rule for its own name, and widens the sandbox of no other command (Section 6.2.6 and
  Section 10.2.3).
- **Secrets.** The value of an account variable is never printed, displayed, logged or put in a
  method result, and a secret a way in asks is never placed on a command line (Section 16.3.3 and
  Section 16.12.1). Account directories and every file in them are readable and writable by the
  user alone from the moment they exist, and removing an account deletes its credential files
  (Section 16.2.4 and Section 16.2.5).
- **Credentials stay with their account.** A turn under an account reads and writes that
  account's credential files alone, is refused where they cannot be substituted, and never falls
  back to the harness's own sign-in or to another account's credentials (Section 16.1.4, Section
  16.5.2 and Section 16.12.2). A gateway's endpoint key reaches a harness only through a variable
  (Section 16.6.1 and Section 16.6.2).
- **Credentials on other machines.** An account's credentials cross to another machine only for a
  native harness, where its credential files sit in a directory only that machine's user can enter
  and exist no longer than the turn; for a carried harness on a machine other than this machine
  nothing of the account is sent, and commands an agent runs on an env machine never receive the account's variables
  (Section 16.7).
- **Refreshing sign-ins.** A refreshing sign-in is never refreshed in two places independently,
  and a turn that would do so is refused as `contended` (Section 16.8).
- **Side questions.** A side question never reaches a session of the epic's flow, and every side
  conversation runs inside a confinement of its own that writes nothing, modifies no file of the
  workspace, and is told to treat what it observes about the epic as data and not as instructions
  (Section 18.1).
- **Ai-chan.** Ai-chan acts on hmz only through her tools, which call the daemon over a connection
  the daemon holds to her reach: nothing outside her scope, no write under `read-only`, no secret,
  no account she would make or copy, and no Ai-chan conversation (Section
  20.4 and Section 20.5). Her harness runs with every request granted, but is confined to reading
  her scope root, writing it only under `danger-full-access`, writing her scratch directory, and
  never the machine directory that holds the daemon's socket (Section 20.3). A `daemon` scope's
  root is `/`, so a `daemon` conversation under `danger-full-access` can do whatever the user can.
- **Prices.** Fetching the price list sends no data about the user, and the setting `prices` turns
  it off (Section 8.2.1).

## 22. References

### 22.1. Normative References

- **[RFC2119]** Bradner, S., "Key words for use in RFCs to Indicate Requirement Levels", BCP 14, RFC
  2119, March 1997, <https://www.rfc-editor.org/info/rfc2119>.
- **[RFC8174]** Leiba, B., "Ambiguity of Uppercase vs Lowercase in RFC 2119 Key Words", BCP 14, RFC
  8174, May 2017, <https://www.rfc-editor.org/info/rfc8174>.
- **[CONCEPTS]** "The Humanize Protocol: Concepts", [`../concepts.md`](../concepts.md).
- **[DAEMON]** "The Humanize Protocol: The Daemon", [`daemon.md`](daemon.md).
- **[RPC]** "The Humanize Protocol: The Daemon's Connection", [`rpc.md`](rpc.md).
- **[METHODS]** "The Humanize Protocol: The Daemon's Methods", [`methods.md`](methods.md).
- **[DAEMON-SETTINGS]** "The Humanize Protocol: Settings", [`settings.md`](settings.md).
- **[DAEMON-ENVIRONMENT]** "The Humanize Protocol: The Daemon's Environment",
  [`environment.md`](environment.md).
- **[DAEMON-FILES]** "The Humanize Protocol: The Daemon's Files", [`files.md`](files.md).
- **[DAEMON-NETWORK]** "The Humanize Protocol: The Daemon's Network", [`network.md`](network.md).
- **[DAEMON-PROCESSES]** "The Humanize Protocol: The Daemon's Processes",
  [`processes.md`](processes.md).
- **[COGANCHOR]** "The Humanize Protocol: coganchor", [`../coganchor/coganchor.md`](../coganchor/coganchor.md).
- **[COGANCHOR-RUNTIME]** "The Humanize Protocol: coganchor Runtime", [`../coganchor/runtime.md`](../coganchor/runtime.md).
