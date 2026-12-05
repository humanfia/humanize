# The Humanize Protocol: Concepts

## Abstract

This document defines the concepts every document of the Humanize Protocol shares: the parties,
machines and components of hmz, the home and the workspace, flows and epics, agents and harnesses,
accounts, placements and targets, environments and runtimes, chats and side questions, notices and
records, backups, error reports, updates, Ai-chan, and the grammars a user types or a file holds. It
states definitions alone: no behaviour of any component.

## Status of This Document

This document is one of the documents of the Humanize Protocol, which the protocol's README lists.
It is normative. It is cited by the tag [CONCEPTS].

## Table of Contents

- [1. Introduction](#1-introduction)
- [2. Parties, Places and Components](#2-parties-places-and-components)
  - [2.1. Parties and machines](#21-parties-and-machines)
  - [2.2. Components](#22-components)
  - [2.3. The home and workspaces](#23-the-home-and-workspaces)
- [3. Flows and Epics](#3-flows-and-epics)
  - [3.1. Flows](#31-flows)
  - [3.2. Epics](#32-epics)
  - [3.3. Endings](#33-endings)
  - [3.4. Budgets](#34-budgets)
  - [3.5. Remembered setup](#35-remembered-setup)
  - [3.6. Profiling switches](#36-profiling-switches)
- [4. Agents and Harnesses](#4-agents-and-harnesses)
  - [4.1. Agents, sessions and turns](#41-agents-sessions-and-turns)
  - [4.2. Harness kinds](#42-harness-kinds)
  - [4.3. Capabilities](#43-capabilities)
  - [4.4. Hook moments](#44-hook-moments)
  - [4.5. Agent specs and nous](#45-agent-specs-and-nous)
  - [4.6. Efforts and service tiers](#46-efforts-and-service-tiers)
  - [4.7. Grants and confinement](#47-grants-and-confinement)
  - [4.8. Configuration levels and harness homes](#48-configuration-levels-and-harness-homes)
  - [4.9. Usage and prices](#49-usage-and-prices)
  - [4.10. Fault classes](#410-fault-classes)
- [5. Accounts](#5-accounts)
  - [5.1. Accounts and their parts](#51-accounts-and-their-parts)
  - [5.2. Ways in by harness kind](#52-ways-in-by-harness-kind)
  - [5.3. The `env` way](#53-the-env-way)
- [6. Placements and Targets](#6-placements-and-targets)
  - [6.1. Placements](#61-placements)
  - [6.2. Target spellings](#62-target-spellings)
  - [6.3. Docker endpoints](#63-docker-endpoints)
  - [6.4. Paths on a target machine](#64-paths-on-a-target-machine)
- [7. Environments and Runtimes](#7-environments-and-runtimes)
  - [7.1. Environments](#71-environments)
  - [7.2. Runtimes](#72-runtimes)
  - [7.3. Env specs](#73-env-specs)
  - [7.4. Terminals](#74-terminals)
- [8. Chats and Side Questions](#8-chats-and-side-questions)
  - [8.1. Chats](#81-chats)
  - [8.2. Chat status](#82-chat-status)
  - [8.3. Side questions](#83-side-questions)
- [9. Monitoring and Records](#9-monitoring-and-records)
  - [9.1. Live figures, notices and traces](#91-live-figures-notices-and-traces)
  - [9.2. Epic records](#92-epic-records)
- [10. Backups](#10-backups)
- [11. Error Reports](#11-error-reports)
- [12. Updates](#12-updates)
- [13. Ai-chan](#13-ai-chan)
- [14. Files and Paths](#14-files-and-paths)
- [15. Environment Variables and Processes](#15-environment-variables-and-processes)
- [16. Network](#16-network)
  - [16.1. Terms](#161-terms)
  - [16.2. Routes](#162-routes)
  - [16.3. Listener specs](#163-listener-specs)
  - [16.4. Named secrets](#164-named-secrets)
  - [16.5. TLS-PSK](#165-tls-psk)
- [17. Security Considerations](#17-security-considerations)
- [18. References](#18-references)
  - [18.1. Normative References](#181-normative-references)

## 1. Introduction

This document defines every term, every enumerated set of values and every grammar that more than
one document of the protocol uses, and the relations between those concepts. A document of the
protocol uses a term of this document in the meaning given here.

Out of scope: every behaviour of every component of hmz. What a component does with a concept --
when it starts, refuses, writes, shows or sends something -- is stated in the documents of that
component. Where a paragraph of this document says MUST, it states what a value has to be to be an
instance of the concept it defines, and nothing a component does.

This document cites no other document of the protocol; it cites only the external standards of
Section 18.

The key words "MUST", "MUST NOT" and "MAY" in this document are to be interpreted as described in
BCP 14 [RFC2119] [RFC8174] when, and only when, they appear in all capitals, as shown here.

The conventions for numbering and citation are those of the protocol's README.

## 2. Parties, Places and Components

### 2.1. Parties and machines

**2.1.1** **hmz** is the software the Humanize Protocol describes, and the program of the same name
that it installs.

**2.1.2** A **user** is the person who operates hmz through an interface or the software development
kit.

**2.1.3** A **machine** is one running operating-system instance, on which processes run and which
has its own file systems and its own temporary directory.

**2.1.4** **This machine** is the machine on which the process of hmz being described runs.

**2.1.5** A distribution of the Windows Subsystem for Linux (WSL) is a machine apart from the
Windows that runs it.

**2.1.6** For the desktop application on Windows, which runs hmz in WSL, this machine is the WSL
distribution in which it runs hmz, and not the Windows that runs the application.

### 2.2. Components

**2.2.1** A **component** of hmz is one of the following seven parts, each of which works
independently of the others and offers interfaces of its own:

| Component | What it is |
| --- | --- |
| daemon | the process `hmz daemon`, Section 2.2.2 |
| coganchor | the program `coganchor` and every process that runs it |
| cli | the command line: the program `hmz` and its commands |
| tui | the terminal interface |
| web | the web page and the server `hmz web` that serves it |
| desktop | the desktop application for macOS and for Windows |
| sdk | the software development kit `hmz.sdk` and the flow API `hmz.flows` |

**2.2.2** The **daemon** is the process `hmz daemon` of one user on one machine, which runs that
machine's epics and chats apart from the process of every interface.

**2.2.3** A **client** of a daemon is a process that connects to the daemon and calls its methods:
the command line, the terminal interface, the server `hmz web` and the page it serves, the desktop
application, and a program using the software development kit.

**2.2.4** An **interface** is a way for a user to start, watch and steer epics: the command line,
the terminal interface (TUI), the web page, or the desktop application for macOS or for Windows.

**2.2.5** An **hmz process** is a process that runs the Python package of hmz: a command of the
command line, the terminal interface, the daemon, the server `hmz web` and a program
using the software development kit.

**2.2.6** The **process that runs an epic or a chat** is the daemon that holds it, or the hmz process
that runs it where no daemon holds it.

**2.2.7** The **settings file** is the file `settings.toml` in the config directory of the home
(Section 2.3.1).

**2.2.8** **Ai-chan** is the agent through which the user operates hmz by talking to it, run by the
daemon and limited to a scope and a permission (Section 13).

### 2.3. The home and workspaces

**2.3.1** The **home** is the four directories in which hmz keeps what it keeps for the user of a
machine: the **config directory** (`<config>`), the **data directory** (`<data>`), the **state
directory** (`<state>`) and the **cache directory** (`<cache>`), each the directory `hmz` in the
base directory that the environment variable `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_STATE_HOME` or
`XDG_CACHE_HOME` respectively names where it is set to an absolute path, and in `~/.config`,
`~/.local/share`, `~/.local/state` or `~/.cache` respectively otherwise.

**2.3.2** The **former home** is the directory in which every release of hmz up to 0.3.0 kept
everything the home now holds: the directory the environment variable `HUMANIZE_HOME` names where it
is set and not empty, a relative value taken from the directory hmz is run in, and `$HOME/.hmz`.

**2.3.3** A **workspace** is a directory of a machine in which epics are run, identified by its
absolute path with every symbolic link resolved. `<workspace>` names that absolute path.

**2.3.4** A **folderless workspace** is a workspace hmz made for one epic or one chat that was
started in no directory of the user's, at `<state>/nofolder/<random>/`. It is a workspace as any
other is.

**2.3.5** The **workspace key** (`<ws>`) of a workspace is its absolute path, with every symbolic
link resolved, in which every character outside `[A-Za-z0-9]` is replaced by one `-`.

> Informative: `/home/you/code` has the workspace key `-home-you-code`. The paths `/a/b.c` and
> `/a/b-c` have one workspace key, `-a-b-c`.

**2.3.6** The **workspace directory** is the directory `<workspace>/.hmz/`.

**2.3.7** The **repository** of a workspace is the `git` repository whose working tree contains
`<workspace>`, where there is one.

## 3. Flows and Epics

### 3.1. Flows

**3.1.1** A **flow** is a Python function, declared through the flow API `hmz.flows`, that directs
agents and envs to carry out a task.

**3.1.2** A **flow author** is a person who writes a flow.

**3.1.3** A **flowverse** is a named collection of flows from which hmz resolves a flow's name.

**3.1.4** A **role** is a named place that a flow declares and that an agent or an env fills for one
epic: an **agent role** or an **env role**.

**3.1.5** A **resumable flow** is a flow whose declaration states that an epic of it can be picked
up.

**3.1.6** **Flow state** is the values a resumable flow writes for itself while an epic of it
executes.

**3.1.7** A **flow call** is one call of a flow within an epic: the top-level call that the epic
makes, or a call of a flow by another flow.

### 3.2. Epics

**3.2.1** An **epic** is one execution of one flow, from its start to its end, together with the
record hmz keeps of it. The protocol never calls an epic a run; the word run appears as a name only
inside a quoted identifier, string or message.

**3.2.2** The **kind** of an epic is `flow`. An earlier hmz recorded each chat as an epic of kind
`chat`; a record of kind `chat`, or of no kind whose flow is `chat`, is the record of a chat
(Section 8.1), not of an epic.

**3.2.3** The **epic name** is the identifier by which hmz names one epic, and the last path
component of its epic directory. It MUST match `epic-name` of the following grammar [RFC5234], in
which `stamp` is the UTC moment the epic began, to the millisecond:

```abnf
epic-name = stamp "-" 6hexlc
stamp     = 8DIGIT "T" 6DIGIT "." 3DIGIT "Z"   ; YYYYMMDDTHHMMSS.mmmZ
hexlc     = DIGIT / %x61-66
```

**3.2.4** Epic names sort, as strings, in the order their epics began.

**3.2.5** **Picking up** is starting a new epic of a resumable flow from the flow state an earlier
epic of that flow left; the earlier epic is the **origin** of the new one.

**3.2.6** **Stopping** is a request, made by a user through an interface or by a signal, that an
executing epic end before its flow returns.

**3.2.7** **Forcing** is a request, made while an epic is stopping, that every session of the epic
still in a turn be closed without waiting for the flow to unwind.

**3.2.8** **Spent** is the cost, output tokens and seconds that the budget of an epic counted when
the epic ended.

### 3.3. Endings

**3.3.1** The **ending** of an epic is the state in which it is read back, exactly one of the
following:

| Ending | The epic |
| --- | --- |
| `running` | has recorded no end, and a process on this machine holds it |
| `done` | ended because its flow returned |
| `failed` | ended because its flow, or hmz on its behalf, raised an error other than a stop or a budget exhaustion |
| `stopped` | ended by stopping, by forcing, or because a limit of its own budget was reached |
| `unfinished` | has recorded no end, and no process on this machine holds it |

**3.3.2** A flow call ends in one of `done`, `failed` and `stopped`, with the meanings of Section
3.3.1; a flow call ended by a cancellation from outside it, or by a budget, ends `stopped`.

### 3.4. Budgets

**3.4.1** A **budget** is the set of limits under which an epic or a flow call executes, consisting
of one or more of a **cost limit** (US dollars), an **output-token limit** (tokens written by
agents) and a **duration limit** (seconds of wall-clock time), together with a **graceful** flag for
each limit.

**3.4.2** A budget MUST set at least one limit, and a limit MUST NOT be negative.

**3.4.3** The graceful flag of a limit is true unless it is given as false, for that limit or for
every limit.

**3.4.4** A duration limit is a deadline counted from the start of the epic or flow call whose
budget it is, and not a sum over concurrent turns.

**3.4.5** The **budget in force** for a flow call is the tighter, limit by limit, of the call's own
budget and what remains of every budget above it.

**3.4.6** The parameter name `budget` is **reserved**: it names the budget of an epic, and no
parameter of a flow.

### 3.5. Remembered setup

**3.5.1** **Remembered setup** is what a workspace keeps, per flow, of how that flow was last set up
through an interface: each agent role's agent, each env role's env, the parameters, the budget, the
two profiling switches (Section 3.6) and the backup targets; and which flow was last set up in the
workspace.

**3.5.2** A **remembered agent** consists of a harness, an account, a model and an effort, and
nothing else; an entry that is not one is nothing remembered.

**3.5.3** A remembered empty list of backup targets means no targets, and no remembered backup
targets means the default targets (Section 10.2).

### 3.6. Profiling switches

**3.6.1** The **profiling switches** of an epic are two options, each on or off: `profile_environment`
and `profile_flow`.

**3.6.2** An **environment profile** is the record, made while an epic executes, of every program its
agents started and of the threads of each; it is made only for an epic whose `profile_environment`
is on.

**3.6.3** A **flow profile** is the record, made by sampling while an epic executes, of the call
stacks of the flow's own Python code; it is made only for an epic whose `profile_flow` is on.

## 4. Agents and Harnesses

### 4.1. Agents, sessions and turns

**4.1.1** A **harness** is a coding-agent command-line program, or a library that stands for one,
that hmz drives to take an agent's turns.

**4.1.2** An **agent** is one harness, run as one account or as the harness machine's own sign-in, on
one model at one effort, that fills one agent role of an epic.

**4.1.3** A **session** is one conversation between an agent and its harness, which keeps its history
from one turn to the next.

**4.1.4** A **turn** is one message given to a session together with everything the harness does
until it has answered that message.

**4.1.5** A **sub-agent** is an agent that a session's own harness starts during a turn, without the
flow asking for it.

**4.1.6** A **handover** is the event in which an agent begins a turn after a different agent was the
last to finish one in the same epic.

**4.1.7** A **stand-in** is an agent at a concrete nous other than its original agent's that takes a
turn its original agent failed to take.

**4.1.8** A **fake tool** is a tool a flow declares whose calls run in the flow's process.

**4.1.9** A **fake command line** is a program a flow declares that appears on the agent's `PATH` and
whose runs are answered in the flow's process.

**4.1.10** A **gateway** is a LiteLLM proxy that hmz runs on this machine's loopback interface to
carry an account the harness has no way in for of its own.

**4.1.11** An **ACP harness** is a harness the user adds by command line under a name, driven over
the Agent Client Protocol.

**4.1.12** The **human agent** is the agent whose turns are answered by the user at the prompt; it
runs no model and spends nothing.

**4.1.13** The **watchdog window** is the time a turn is permitted to pass without any output from its
harness before the watchdog acts.

### 4.2. Harness kinds

**4.2.1** A **harness kind** is the name by which hmz identifies one harness. The built-in harness
kinds are exactly the following, and each is also named by every alias listed for it:

| Kind | Aliases | Product |
| --- | --- | --- |
| `agy` | `antigravity` | Antigravity CLI |
| `claude` | `claude-code` | Claude Code |
| `codex` | — | Codex |
| `cursor-agent` | `cursor-cli` | Cursor Agent |
| `dsh` | `deepseek-harness` | DeepSeek Harness (Python SDK, no CLI) |
| `grok` | `grok-build`, `grokbuild` | Grok Build |
| `kimi` | `kimi-code` | Kimi Code |
| `litellm` | — | a model called directly through LiteLLM (no CLI) |
| `mcode` | `minimax`, `minimax-code` | MiniMax Code |
| `mimo` | `mimocode`, `mimo-code` | mimocode |
| `omp` | `oh-my-pi` | Oh My Pi |
| `opencode` | — | opencode |
| `pi` | — | pi |
| `qwen` | `qwen-code` | Qwen Code |

**4.2.2** The name of every ACP harness the user has added is a harness kind as well.

**4.2.3** The **canonical name** of a harness kind is its kind name of Section 4.2.1, never an
alias; a recorded harness kind is its canonical name.

### 4.3. Capabilities

**4.3.1** A **capability** is a means a harness kind serves to a flow: **Tools** (fake tools),
**Goal** (`/goal`), **Loop** (`/loop`), **Steer** (steering a turn under way), **Perm** (the
permission-request hook), **Sub** (the subagent start and stop hooks) and **Ask** (the ask-user
hook).

**4.3.2** Each harness kind serves exactly the capabilities the following table marks:

| Kind | Tools | Goal | Loop | Steer | Perm | Sub | Ask |
| --- | :-: | :-: | :-: | :-: | :-: | :-: | :-: |
| `claude` | yes | yes | yes | yes | yes | yes | yes |
| `codex` | yes | yes | — | yes | yes | yes | yes |
| `kimi` | — | yes | — | yes | yes | — | yes |
| `pi`, `omp` | yes | — | — | yes | — | — | yes |
| `dsh` | yes | yes | — | — | — | — | — |
| `cursor-agent`, `mcode` | — | — | — | — | — | yes | — |
| `agy`, `grok`, `mimo`, `opencode`, `qwen` | yes | — | — | — | — | — | — |
| `litellm`, an ACP harness | — | — | — | — | — | — | — |

### 4.4. Hook moments

**4.4.1** A **hook moment** is a point in a session at which a flow's hook runs. The hook moments
are session start, prompt submit, pre-tool-use (`PreToolUse`), notification, stop, session end,
permission request (`PermissionRequest`), subagent start, subagent stop and ask-user (`AskUser`).

**4.4.2** The harness kinds serve the hook moments as follows:

| Hook moments | Served by |
| --- | --- |
| session start, prompt submit, pre-tool-use, notification, stop, session end | every harness except the human agent; on `litellm`, which reaches for no tool, pre-tool-use never fires |
| permission request | `claude`, `codex`, `kimi` |
| subagent start, subagent stop | `claude`, `codex`, `cursor-agent`, `mcode` |
| ask-user | `claude`, `codex`, `kimi`, `pi`, `omp` |

**4.4.3** The human agent serves no hook moment.

**4.4.4** A **gating hook** is a hook hung on an agent at the pre-tool-use or the permission-request
moment. A hook at the ask-user moment is not a gating hook.

### 4.5. Agent specs and nous

**4.5.1** A **concrete nous** is the text `<harness>[@<account>]/<model>[:<effort>]`, identifying a
harness kind, an account, a model and an effort.

**4.5.2** A **virtual nous** is a name that stands for a nous graph and names an agent as a concrete
nous does. A **nous** is a concrete nous or a virtual nous.

**4.5.3** An **agent spec** is the text that names an agent: a concrete nous or the name of a virtual
nous. It MUST match `agent-spec` of the following grammar:

```abnf
agent-spec = concrete / nous-name
concrete   = harness [ "@" account ] "/" model [ ":" effort ]
nous-name  = ALPHA *( ALPHA / DIGIT / "_" / "." / "-" )
harness    = <a harness kind or one of its aliases>
account    = 1*<character other than "/">
model      = 1*<character>
effort     = [ letters *( ( "-" / "_" / SP ) letters ) ]
letters    = 1*ALPHA
```

**4.5.4** An agent spec is read as follows: an agent spec containing no `/` is a `nous-name`;
otherwise `harness` and the `@` `account` that follows it are the text before the first `/`, split at
its first `@`; where the text after the first `/` contains `:` and the text after its last `:` is
empty or matches `effort`, that text is the effort and the text before that `:` is the model, and
otherwise the whole text after the first `/` is the model and there is no effort. An `@` followed by
nothing before the `/` is no agent spec, and a `nous-name` that names a harness kind is no agent
spec.

> Informative: `claude/claude-opus-5:high`, `codex@work/gpt-5:medium`, `smart` (the virtual nous
> `smart`), `opencode/openrouter/qwen3:8b` (the model is `openrouter/qwen3:8b`, no effort), and
> `opencode/ollama/qwen3:latest:auto` (the model is `ollama/qwen3:latest`).

**4.5.5** An absent `<account>` means the harness machine's own sign-in of that harness (Section
5.1.3).

**4.5.6** An absent effort, an empty effort and the effort `auto` each mean that no effort is said to
the harness, which runs at its own default.

**4.5.7** A **nous graph** is a directed acyclic graph of nodes with one **start node**. A **use node**
names one nous. A **balance node** names two or more nous, a strategy (Section 4.5.9), a weight per
nous and a **spread**, the number of its nous a turn walks at most, 0 meaning all of them. Each node
has edges, each labelled with a fault class (Section 4.10) or with `*`, leading to the node that
follows it when it fails with that class, or with any class not otherwise labelled.

**4.5.8** A nous MAY name a nous graph as its **`then`**: the graph a turn is walked through once that
nous has failed and has no retries left.

**4.5.9** The **strategy** of a balance node is one of the following, or one a program added through
the software development kit:

| Strategy | Picks |
| --- | --- |
| `shuffle` (default) | at random, weighted |
| `round-robin` | in turn, weighted, smoothly |
| `least-busy` | the fewest turns being taken at it |
| `latency` | the lowest moving average of answered turns' durations |
| `usage` | the fewest tokens spent in the last 60 seconds, per weight |
| `cost` | the lowest price per million tokens in and out |

**4.5.10** A nous graph MUST NOT have a cycle of edges, a node no edge reaches from its start node,
an edge to no node, or a balance node naming one nous twice; nous MUST NOT name one another round
through their graphs and `then`.

### 4.6. Efforts and service tiers

**4.6.1** An **effort** is how hard the model is asked to think, in the words of the harness kind's
effort ladder.

**4.6.2** An **effort ladder** is the ordered list of efforts a harness kind accepts. The effort
ladders are exactly the following, hardest first; every harness kind also accepts `auto` (Section
4.5.6):

| Kind | Effort ladder |
| --- | --- |
| `agy` | `high`, `medium`, `low` |
| `claude` | `ultracode`, `max`, `xhigh`, `high`, `medium`, `low` |
| `codex` | `ultra`, `max`, `xhigh`, `high`, `medium`, `low` |
| `cursor-agent` | `max`, `xhigh`, `extra-high`, `high`, `medium`, `low`, `minimal`, `none` |
| `dsh` | `max`, `high`, `low`, `off` |
| `grok` | `xhigh`, `high`, `medium`, `low` |
| `kimi` | `max`, `high`, `medium`, `low`, and each prefixed with `swarm` |
| `litellm` | `high`, `medium`, `low`, `minimal`, `none` |
| `mcode` | `max`, `xhigh`, `high`, `medium`, `low` |
| `mimo`, `opencode` | `xhigh`, `high`, `medium`, `low`, `minimal` |
| `omp`, `pi` | `max`, `xhigh`, `high`, `medium`, `low`, `minimal`, `off` |
| `qwen` | `max`, `xhigh`, `high`, `medium`, `low`, `none` |
| an ACP harness | `as configured`: every effort, none of which is said to the harness |

**4.6.3** A **model's ladder** is the harness kind's ladder narrowed to the efforts the account's model
catalogue (Section 5.1.10) lists for that model, in ladder order, and the whole ladder where the
catalogue lists none; except that the `claude` effort `ultracode` is on no model's ladder, and the
`omp` effort `off` is on every `omp` model's ladder whatever the catalogue lists.

**4.6.4** The `claude` effort `ultracode` stands for `xhigh` with Claude Code opted into orchestrating
a fleet of subagents. A `kimi` effort prefixed with `swarm` stands for the unprefixed effort run as a
fleet of subagents.

**4.6.5** A **service tier** is one of `default` and `fast`. The tier `fast` is served by `claude`
(its setting `fastMode`), by `codex` (the `priority` tier) and by `cursor-agent` (the `-fast` model
id the account lists), and by no other harness kind; on `cursor-agent` it is served only where the
account lists a `-fast` id.

### 4.7. Grants and confinement

**4.7.1** A **grant** is the permission a flow declares for a role: a **preset** (`read-only`,
`workspace-write` or `danger-full-access`), a **network** flag, and **granular** rules, each a path
and an access `none`, `read` or `write`. The **rules** of a grant are the preset's rules followed by
the granular ones; a rule matches its own path and everything beneath it, and the last rule matching
a path decides that path's access. In a rule, `~` is the home directory of the user the harness runs
as and `.` the env's workdir.

**4.7.2** **Confinement** is the restriction hmz places around a harness process and every process it
starts, so that the agent touches no more than its grant allows.

**4.7.3** A confinement whose rules give no path `write` **writes nothing**; every other confinement
**writes somewhere**.

### 4.8. Configuration levels and harness homes

**4.8.1** A harness is launched with its configuration drawn from three **configuration levels**:

| Level | What it is |
| --- | --- |
| system level | the harness machine's system-wide configuration of the harness |
| user level | the harness machine's per-user configuration of the harness, merged with the agent's managed items |
| project level | the configuration of the harness found in the env's workspace, read as the harness reads a workspace when the user runs it by hand |

**4.8.2** A **managed item** is an item hmz supplies to a harness at launch that the user did not
configure: a flow skill, a flow-declared subagent, a flow-declared command, the hmz tool server, a
hook hmz hangs, a model declaration hmz adds for a flow or for an account, or an execpolicy rule hmz
adds for a fake command line on `codex`.

**4.8.3** **Program-running configuration** is the files and keys of a harness, found from the
session directory or a directory above it up to the workspace, whose content makes the harness run a
program the workspace names.

**4.8.4** A **harness home** is the directory in which a harness keeps its configuration, credentials
and sessions.

**4.8.5** The **real harness home** is the harness home that the environment of the user locates,
outside any directory hmz creates.

**4.8.6** A **user configuration file** is a file of the real harness home, or a file in the home
directory of the user that a harness reads as its configuration, that holds settings, model or
provider declarations, agents, commands, skills, hooks or tool servers.

**4.8.7** A **virtual config home** is a process-private temporary directory on the harness machine
that hmz creates for one harness process and that the process uses as its harness home.

**4.8.8** A **kept path** is a path, relative to the harness home, at which a harness writes the
files of its sessions.

### 4.9. Usage and prices

**4.9.1** A **token kind** is one of `input`, `output`, `cache_read`, `cache_write` and
`reasoning`.

**4.9.2** The **price list** is the list of per-token model prices, per model and per token kind,
kept on this machine.

**4.9.3** A **floor** is a figure known to be lower than the true figure because at least one agent
of the epic does not report what the figure counts.

**4.9.4** The **rate** of an epic is the output tokens written in it per second over the last 300
seconds of wall-clock time.

### 4.10. Fault classes

**4.10.1** A **fault class** is the classification of a failed turn: one of `contended`, `spent`,
`throttled`, `refused`, `unlisted`, `retired`, `missing`, `sandboxed`, `unmirrored`, `fenced`,
`killed` and `dropped`, or **unclassified**.

**4.10.2** A failed turn is of the first fault class in the following order whose signs what the
harness wrote on its output streams carries, the harness's own signs read before the shared signs:

| Order | Fault class | Signs |
| --- | --- | --- |
| 1 | `unmirrored` | hmz failed to keep this machine's copy of the work at its path |
| 2 | `fenced` | confinement kept the harness off a host |
| 3 | `contended` | a local store is locked; a refreshing sign-in is in use the other way |
| 4 | `spent` | a quota or balance is used up |
| 5 | `throttled` | status 429 or 529, rate limit, resource exhausted, overloaded, usage limit |
| 6 | `sandboxed` | the harness failed to start its own sandbox |
| 7 | `unlisted` | the account is not entitled to the model |
| 8 | `refused` | status 401 or 403, an invalid, expired or revoked credential, not signed in |
| 9 | `retired` | status 404, model not found, unknown model |
| 10 | `killed` | a signal, out of memory, a segmentation fault |
| 11 | `dropped` | a connection reset or refused, a broken pipe, status 502, 503 or 504, a timeout |

**4.10.3** A turn whose harness program cannot be started, or exits with status 126 or 127, is of
the fault class `missing`.

## 5. Accounts

### 5.1. Accounts and their parts

**5.1.1** An **account**, also called a **provider**, is a named set of credentials and settings for
one harness kind, kept by hmz apart from the harness's own sign-in, under which that harness's turns
run.

**5.1.2** An **account name** is a name of one or more letters, digits, dots, dashes and underscores,
starting with a letter or a digit. An account is identified by its harness kind's canonical name and
its account name, written `<cli>/<name>`.

**5.1.3** The **harness machine's own sign-in** of a harness kind is the harness as the user has
signed it in on the harness machine, under no account and with the empty account name.

**5.1.4** A **way in** is one kind of account a harness kind offers, defined by the command it runs,
the variables it asks for, the variables it sets, and the arguments it appends to every turn.

**5.1.5** An **account variable** is a variable a harness reads an account, a credential or a model
endpoint from: every variable any way in of that harness kind asks for or sets, every other name by
which the harness reads the same credential, and every other variable that harness reads its sign-in
or endpoint from.

**5.1.6** A **credential file** is a file the harness's own login writes its credentials to.

**5.1.7** A **refreshing sign-in** is a credential file holding a refresh token that the vendor
replaces on each refresh and treats as stolen if presented again after replacement.

**5.1.8** A **gateway account** is an account that points a harness at an endpoint, other than the
vendor's own, that speaks that harness's protocol.

**5.1.9** A **routed account** is an account of a harness kind whose turns pass through a gateway
(Section 4.1.10). A **routed way** is a way in of `litellm` offered to another harness kind under the
name `litellm-<way>`.

**5.1.10** A **model catalogue** is the list of models an account runs and the efforts each takes.

### 5.2. Ways in by harness kind

**5.2.1** The ways in of a harness kind are, in order: its own ways, which Section 5.2.2 lists; then,
for a harness kind that supports a gateway, every way in of `litellm` as a routed way; then the way
`env` (Section 5.3), which every harness kind but `dsh` and `litellm` has.

**5.2.2** The own ways of each built-in harness kind are exactly the following, in order:

| Kind | Own ways |
| --- | --- |
| `claude` | `login` (runs `claude auth login`); `console` (runs `claude auth login --console`); `token` (asks `CLAUDE_CODE_OAUTH_TOKEN`); `key` (asks `ANTHROPIC_API_KEY`); `wif` (workload identity federation); `anthropic-gateway`, `bedrock-gateway` and `vertex-gateway` (a base URL and `ANTHROPIC_AUTH_TOKEN`); `bedrock`, `bedrock-key`, `mantle`, `vertex`, `foundry`, `aws` and `google-cloud` (the cloud's own credentials and region) |
| `agy` | `login` (runs `agy`); `key` (asks `GEMINI_API_KEY`); `gemini-gateway` and `openai-gateway` (its enterprise LLM gateway's URL and key); `adc` (asks `GOOGLE_APPLICATION_CREDENTIALS`) |
| `codex` | `login` (runs `codex login`); `device` (runs `codex login --device-auth`); `key` and `token` (run `codex login` with the key or token on standard input); `workload` (workload identity federation); `openai-gateway` (asks `CODEX_PROVIDER_URL` and `CODEX_PROVIDER_KEY`); `azure`; `bedrock`; `bedrock-key`; `ollama`; `lmstudio` |
| `cursor-agent` | `login` (runs `cursor-agent login`); `key` (asks `CURSOR_API_KEY`); `cursor-gateway` (asks `CURSOR_API_ENDPOINT` and `CURSOR_API_KEY`) |
| `dsh` | `key` (asks `DEEPSEEK_API_KEY`); `openai-gateway`, `anthropic-gateway` and `gemini-gateway` (ask `DEEPSEEK_BASE_URL` and `DEEPSEEK_API_KEY`) |
| `litellm` | `openai-key`, `anthropic-key`, `gemini-key`, `xai-key`, `openrouter-key`, `deepseek-key`, `groq-key` and `mistral-key` (each the vendor's own key variable); `openai-gateway` and `anthropic-gateway` (ask `LITELLM_GATEWAY_URL` and `LITELLM_GATEWAY_KEY`); `bedrock`; `vertex`; `azure` |
| `grok` | `login` (runs `grok login`); `device` (runs `grok login --device-auth`); `oidc`; `provider-command`; `key` (asks `XAI_API_KEY`); `openai-gateway` and `anthropic-gateway` (ask `GROK_XAI_API_BASE_URL` and `XAI_API_KEY`) |
| `kimi` | `login` (runs `kimi login` for the region asked); `kimi-key`; `openai-gateway`, `anthropic-gateway` and `gemini-gateway` (ask `KIMI_MODEL_BASE_URL`, `KIMI_MODEL_API_KEY` and `KIMI_MODEL_NAME`) |
| `mcode` | `login` (runs `mcode login` for the region asked); `key` (runs `mcode provider set-minimax-key`); `openai-gateway` and `anthropic-gateway` (run `mcode provider add` for the gateway asked) |
| `mimo` | `login` (runs `mimo auth login`); `key` (asks `XIAOMI_API_KEY`); `anthropic-key`, `openai-key`, `gemini-key`, `xai-key`, `openrouter-key` and `deepseek-key`; `openai-gateway`, `anthropic-gateway` and `gemini-gateway` (ask `MIMO_GATEWAY_URL`, `MIMO_GATEWAY_KEY` and `MIMO_GATEWAY_MODEL`); `vertex`; `bedrock`; `azure` |
| `omp` | `anthropic-key`, `anthropic-token`, `openai-key`, `gemini-key`, `xai-key`, `openrouter-key`, `deepseek-key`, `groq-key` and `mistral-key`; `bedrock`; `vertex`. No `login` |
| `opencode` | `login` (runs `opencode auth login`); `wellknown`; `zen` (asks `OPENCODE_API_KEY`); `anthropic-key`, `openai-key`, `gemini-key`, `xai-key`, `openrouter-key`, `deepseek-key` and `mistral-key`; `openai-gateway`, `anthropic-gateway` and `gemini-gateway` (ask `OPENCODE_GATEWAY_URL`, `OPENCODE_GATEWAY_KEY` and `OPENCODE_GATEWAY_MODEL`); `bedrock`; `vertex`; `azure` |
| `pi` | `login` (runs `pi` for its `/login`); `anthropic-key`, `anthropic-token`, `openai-key`, `gemini-key`, `xai-key`, `openrouter-key`, `deepseek-key`, `groq-key` and `mistral-key`; `openai-gateway`, `anthropic-gateway` and `gemini-gateway` (ask `PI_GATEWAY_URL`, `PI_GATEWAY_KEY` and `PI_GATEWAY_MODEL`); `bedrock`; `vertex`; `azure` |
| `qwen` | `coding-plan` and `token-plan` (ask `OPENAI_BASE_URL` and `OPENAI_API_KEY`); `gemini-key`; `openai-gateway`; `anthropic-gateway`; `gemini-gateway`; `vertex`; `vertex-key`. No `login` |

**5.2.3** An ACP harness has no own way: its only way in is `env`.

> Informative: this document names, for each way, only the variables and commands given above. The
> full list of the variables each way asks for, their defaults and the arguments each appends is
> published in the provider reference of hmz's user documentation.

### 5.3. The `env` way

**5.3.1** The text the `env` way reads is a sequence of lines. Each line, with surrounding white
space stripped, is blank, a comment (a line starting with `#`), or a variable `NAME=VALUE`, split at
its first `=`, so that a value MAY hold `=`.

**5.3.2** A non-empty line that is not a comment and holds no `=`, or holds an empty name, is
**malformed**.

**5.3.3** The variables of an `env` way are every variable its text gives, whatever its name.

## 6. Placements and Targets

### 6.1. Placements

**6.1.1** The **harness machine** of a session is the machine on which its harness process runs.

**6.1.2** An **env** is the place where an agent's commands act and its files are read and written:
one directory of one machine, filling one env role of an epic.

**6.1.3** The **env machine** of a session is the machine of the env in which its commands act.

**6.1.4** The **session directory** is the directory on the env machine in which a session is opened:
the env's workdir, or a directory under it that the session names.

**6.1.5** The **placement** of a session is its env location and its harness location. A session has
exactly one env location and exactly one harness location at any time.

**6.1.6** The **env location** of a session is `local` where its env machine is this machine, and
`standalone` otherwise.

**6.1.7** The **harness location** of a session is one of the following:

| Harness location | Where the harness runs |
| --- | --- |
| `local` | the harness program runs on this machine; where the env location is `standalone`, it works in a mirror on this machine |
| `env` | the harness is the program installed on the env machine, that machine is not this machine, no harness runtime holds the harness, and it works with no mirror |
| `standalone` | the harness machine is the machine of a harness runtime and is not this machine, whether or not it is the env machine; the harness works in a mirror on the harness machine |

**6.1.8** A session with env location `local` has harness location `local` and no mirror. A session
of a harness that starts no program of its own has env location `local`.

> Informative: the placements.
>
> | Harness location / env location | local / local | local / standalone | env / standalone | standalone / either |
> | --- | --- | --- | --- | --- |
> | Harness program runs on | this machine | this machine | env machine | harness runtime |
> | Mirror | none | this machine | none | harness machine |
> | Commands the agent runs | this machine | env machine | env machine | env machine |
> | Harness's connections | this machine | this machine | env machine | harness machine |
> | Account used on | this machine | this machine | env machine | harness machine |

**6.1.9** A **mirror** is a directory on a harness machine that reproduces an env's workspace, filled
on demand, in which a harness works whose location is `standalone`, or `local` with the env location
`standalone`.

**6.1.10** A **mirrored session** is a session whose harness location is `standalone`, or whose
harness location is `local` and env location `standalone`.

**6.1.11** A **harness setting** is the one value saved with a runtime that says where the harness
of a session whose env is on that runtime runs: `local`, `env`, or a runtime reference
`<backend>:<name>` (Section 7.2.3).

**6.1.12** A **harness runtime** is a runtime that a harness setting `<backend>:<name>` names, opened
to hold harnesses rather than to be worked in.

**6.1.13** A **serving half** is a process `coganchor anchor` that runs on a target machine, or
listens there, and that carries out on that machine the file operations, commands and outbound
connections of a harness running on another machine.

**6.1.14** **Keep** is writing a session into a flow's state, which copies the session's
conversation; **carry on** is opening a session whose first turn continues a kept conversation.

**6.1.15** A **fork-in-place harness** is a harness that can fork a conversation only in the directory
in which that conversation was held.

### 6.2. Target spellings

**6.2.1** A **target machine** is a machine on which hmz places an env or a harness: an ssh host, a
docker or Apple container, a swarm service, a Slurm job, a server reached over TCP, or this machine.

**6.2.2** A **target** is a string that names a target machine and the way hmz reaches it. A target
is exactly one of the following spellings:

| Spelling | Names |
| --- | --- |
| `local` | this machine |
| `local:DIR` | this machine, with the directory `DIR` standing in for the env machine's copy of the workspace |
| `ssh://[USER@]HOST[:PORT][?KEYWORD=VALUE&...]` | a host reached with the system `ssh` |
| `docker://CONTAINER[?OPTIONS][@ENDPOINT]` | a running container on the docker daemon `ENDPOINT` names (Section 6.3), docker's default where it names none or `local` |
| `apple-container://CONTAINER` | a running container of Apple's `container` on this machine |
| `slurm://JOBID[?python=PATH]` | the one node of a running Slurm job of this user's |
| `tcp://HOST:PORT` | a serving half listening at that address |
| `peer://TICKET@HOST:PORT` | a serving half reached through the process `coganchor broker` listening at `HOST:PORT`, to which `TICKET` names it |

**6.2.3** In an `ssh://` target, each `KEYWORD=VALUE` is one ssh option, `F` naming the ssh
configuration file; `KEYWORD` MUST match `[A-Za-z][A-Za-z0-9]*`, and `VALUE` MUST be non-empty and
MUST NOT hold a newline, carriage return, NUL or `"`. Two `ssh://` targets at one host with
different options are different targets.

**6.2.4** The `OPTIONS` of a `docker://` target are `&`-separated and URL-quoted, each exactly one of:
`user=UID[:GID]` (numeric, at most once), the user every command in the container runs as;
`env=NAME=VALUE` (`NAME` matching `[A-Za-z_][A-Za-z0-9_]*`), a variable every command in the
container is given; and `exec=WORD` (non-empty), a word of a wrapper program that runs the command
following it with the same streams and exits with its status, the words in the order written.

**6.2.5** The option `python=PATH` of a `slurm://` target is accepted and has no meaning. A command on
a `slurm://` target is a step of that job sharing its allocation on its one node.

**6.2.6** `TICKET` in a `peer://` target is a secret; a `peer://` target names a serving half for a
harness on this machine only.

### 6.3. Docker endpoints

**6.3.1** A **docker endpoint** names a docker daemon. It is exactly one of `local`,
`unix:///PATH`, `tcp://HOST:PORT[?tls=DIR]`, `ssh://[USER@]HOST[:PORT][?KEYWORD=VALUE&...]` and
`context:NAME`.

**6.3.2** A docker daemon reached by `local` where `DOCKER_HOST` names no host other than a
`unix://` one, or reached by `unix:///PATH`, is on this machine; a docker daemon reached by any other
endpoint is on another machine.

### 6.4. Paths on a target machine

**6.4.1** The **state directory** (`<state>`) of a target machine is, on this machine, the state
directory of the home; on an ssh host or a Slurm node, `<xdg-state>/hmz`, where `<xdg-state>` is
`XDG_STATE_HOME` as the shell hmz runs there has it where that is an absolute path, and
`$HOME/.local/state` otherwise.

**6.4.2** The **binary cache** (`<cache>`) of a target machine is the directory there that holds the
`coganchor` program: `${XDG_CACHE_HOME:-$HOME/.cache}/hmz` as the shell hmz runs there expands it on
an ssh host and on a Slurm node; `/tmp/hmz` in a container; `/tmp/hmz-<user>` in a docker
container whose runtime names the user `<user>` to execute as.

**6.4.3** The **mirror root** (`<mirrors>`) is the directory on a harness machine other than this
machine that holds mirrors: `${XDG_CACHE_HOME:-$HOME/.cache}/hmz-mirrors` as the shell hmz runs
there expands it on an ssh host and on a Slurm node; `/tmp/hmz-mirrors` in a container;
`/tmp/hmz-mirrors-<user>` in a docker container whose runtime names the user `<user>`.

**6.4.4** A **workdir digest** is lowercase hexadecimal digits of a BLAKE2b digest of the absolute
path of a working directory.

## 7. Environments and Runtimes

### 7.1. Environments

**7.1.1** The **kind** of an env is the backend it is of: one of `local`, `ssh`, `docker`, `swarm`,
`apple-container` and `slurm`.

**7.1.2** The **provider** of an env is the name of the saved runtime the env is put on, or the empty
string for an env put on no saved runtime.

**7.1.3** The **default provider** of a kind is the machine an env of that kind with no provider is
put on, named `local`: this machine for `local`; docker's default daemon on this machine for
`docker`; the swarm this machine manages for `swarm`; this machine's Apple containers for
`apple-container`; the Slurm cluster this machine submits to, with its defaults, for `slurm`.

**7.1.4** The **workdir** of an env is the directory, as the env machine names it, that the env works
in.

**7.1.5** The **declared resources** of an env role are the CPU count, memory, GPU count, GPU memory
and image that the role declares through its mixins.

**7.1.6** A **brought-up env** is an env of kind `docker`, `swarm`, `apple-container` or `slurm`, for
which hmz starts a container, a service or a job of its own.

**7.1.7** An **allocation** is the share of a runtime's resources that a brought-up env holds.

**7.1.8** A **derived env** is an env made from another one by a flow: a subdirectory, a temporary
copy, a scratch directory or a worktree.

**7.1.9** The **owning process** of a container, service or job is the hmz process that brought it
up.

**7.1.10** A **leftover** is a container, service or job whose labels name this user and this host
and whose owning process no longer exists.

### 7.2. Runtimes

**7.2.1** A **runtime** is a machine saved under a name in the settings file -- an ssh host, a docker
daemon, a docker swarm, this machine's Apple containers, or the Slurm cluster this machine submits to
-- on which hmz puts an env when the env names it. Its kind and its name are where it is saved, not
what its entry says.

**7.2.2** A **runtime name** MUST match `[A-Za-z0-9][A-Za-z0-9._-]*`.

**7.2.3** A **runtime reference** is the text `<backend>:<name>`, `<backend>` being one of `ssh`,
`docker`, `swarm`, `apple-container` and `slurm`, and `<name>` a runtime name.

**7.2.4** A **fallback list** of a runtime is a list of runtime references, each naming another
runtime on which an env of that runtime is put where that runtime cannot hold it.

### 7.3. Env specs

**7.3.1** An **env spec** is the text that names the env of one env role. It MUST match `env-spec` of
the following grammar:

```abnf
env-spec  = backend [ "@" provider ] [ workdir ]
backend   = "local" / "ssh" / "docker" / "swarm" / "apple-container" / "slurm"
provider  = runtime / "[" host "]"
runtime   = <a runtime name>
host      = [ login "@" ] hostname [ ":" 1*5DIGIT ]
login     = ( ALPHA / DIGIT / "_" ) *( ALPHA / DIGIT / "." / "_" / "%" / "+" / "-" )
hostname  = ( ALPHA / DIGIT / "_" ) *( ALPHA / DIGIT / "." / "_" / "-" )
workdir   = "/" *VCHAR
```

**7.3.2** An env spec is read as `<backend>` up to the first `@` or `/`, `@<provider>` where an `@`
follows, and `<workdir>` from the first `/` after the provider. `local` takes no provider; `ssh`
takes one; a bracketed `<host>` is an ssh destination written by hand, for `ssh` alone; no provider
for `docker`, `swarm`, `apple-container` or `slurm` means the default provider (Section 7.1.3). A
`<workdir>` of `/~` or beginning `/~/` names a directory relative to the home directory of the login
on the env machine; an absent `<workdir>` means the workdir the runtime was saved with.

> Informative: `local/home/me/repo`, `ssh@gpu-box/~/repo`, `ssh@gpu-box`,
> `ssh@[me@far.host:2222]/srv/repo`, `docker/srv/repo`, `docker@gpubox/srv/repo`.

**7.3.3** A **role env spec** is an env spec preceded by `<role>=`, and a **role agent spec** an agent
spec preceded by `<role>=`, where `<role>` is a Python identifier.

### 7.4. Terminals

**7.4.1** A **terminal** is a process the user runs in an env from an interface, under a
pseudo-terminal.

## 8. Chats and Side Questions

### 8.1. Chats

**8.1.1** A **chat** is one conversation of the user with one agent, in one workspace, recorded in a
chat record of its own. A chat is no epic.

**8.1.2** The **assistant** is the one agent of a chat, and the **conversation** the one session of
the assistant in a chat.

**8.1.3** A **turn** of a chat is the assistant's answer to one message from the user, from the moment
the message is delivered to the moment the answer is complete.

**8.1.4** A chat is **between turns** when its assistant has completed a turn and waits for the
user's next message.

**8.1.5** A chat is **held** while the daemon keeps its conversation open.

**8.1.6** **Folding away** is a chat between turns ceasing to be held while it stays recorded, so
that it can be carried on.

**8.1.7** **Carrying on** a chat is resuming it in its own record with its own conversation.

**8.1.8** A **sigil** is one of `/`, `$`, `!` and `@` at the start of a line said in a chat.

**8.1.9** **Native input** is a line said in a chat that the assistant's harness's own interactive
interface reads by its sigil rather than as a message.

**8.1.10** A **catalogue** is the list of native entries a harness offers for an open conversation.

**8.1.11** A **preference** is what a chat takes a `$` name to be where the name is both a native
skill and a flow: `native` or `flow`.

**8.1.12** The **name** of a chat is the last path component of its chat directory, by which every
interface names the chat.

### 8.2. Chat status

**8.2.1** The **status** of a chat is exactly one of the following:

| Status | The chat |
| --- | --- |
| in a turn | has a turn open |
| asking | has a turn open in which its assistant waits on an answer of the user |
| going | is held between turns |
| resting | is not held, and did not end failed |
| failed | ended failed |

**8.2.2** A chat is never `done`.

### 8.3. Side questions

**8.3.1** A **side question**, also called **btw**, is a question about one session of an epic that
the user asks a copy of that session, outside every session of the epic.

**8.3.2** A **side conversation** is a session that hmz opens beside an epic to answer side
questions, and that is not a session of the epic's flow.

**8.3.3** A **session side copy** is the side conversation that answers side questions about one
session of an epic.

**8.3.4** A **fork** is a session side copy that its harness opens as a copy of the asked session's
own history.

**8.3.5** A **snapshot** is the bounded description of an epic, frozen when a side question is asked,
that a side conversation is told.

**8.3.6** **Btw mode** is the state of an interface in which every line the user types, other than a
`/` command, is a side question.

**8.3.7** A **btw panel** is the part of an interface's epic view in which the user asks side
questions.

**8.3.8** An **aside** is one side question together with the answer to it.

## 9. Monitoring and Records

### 9.1. Live figures, notices and traces

**9.1.1** A **monitor** is the live model of one epic: per agent, whether it is working, its turns,
its sessions, its tokens and how long it has been at what it is doing now; its sub-agents; its
handovers; and, for the epic, the agents working, the turns taken, the time since it began and the
time it ended.

**9.1.2** A **notice** is one record that something happened to an epic or a chat of a machine that
a user would want to be told. Its parts are an identifier, a kind, the workspace, the epic name, the
flow, the task, the role where it concerns a question, a one-line text, and the moment it was
raised.

**9.1.3** The **notice kind** is exactly one of the following:

| Kind | What happened |
| --- | --- |
| `done` | an epic ended `done`, or a turn of a chat's assistant is done |
| `stopped` | an epic ended `stopped` by stopping or forcing |
| `failed` | an epic failed, failed inside hmz, was ended by its budget, or was refused after an interface asked to start it; a chat failed |
| `asked` | a flow asked a person a question |
| `listening` | a flow waits for the next thing a person says |

**9.1.4** A **Chrome trace** is a JSON document in the Chrome Trace Event format,
readable by Perfetto and `chrome://tracing`, describing the sessions of an epic on one timeline.

**9.1.5** An **Exomyth timeline** is the document that lays one epic out as processes, tracks and
spans for an interface to draw.

### 9.2. Epic records

**9.2.1** The **epic directory** (`<epic>`) is the directory hmz writes for one epic; its last path
component is the epic name.

**9.2.2** A **record** is a JSON Lines file (Section 14.6) in an epic directory whose lines are
events.

**9.2.3** The **epic record** is the record `<epic>/epic.jsonl`, which describes the epic: the flow
it executes.

**9.2.4** A **call record** is a record `<epic>/epic.<flow>_<id>.jsonl`, which describes one call of a
flow by another flow within the epic.

**9.2.5** An **event** is one line of a record: a JSON object with at least the following keys:

| Key | JSON type | Required | Meaning |
| --- | --- | --- | --- |
| `event` | string | yes | the name of the event |
| `at` | string | yes | the UTC timestamp at which hmz wrote it |

**9.2.6** The **legible form** of a string is the string with every maximal run of characters outside
`[A-Za-z0-9._@-]` replaced by one `-`, and every leading and trailing `-` removed.

**9.2.7** An **agent object** is a JSON object with exactly the following keys:

| Key | JSON type | Required | Meaning |
| --- | --- | --- | --- |
| `agent` | string | yes | the role |
| `backend` | string | yes | the canonical name of the harness kind |
| `model` | string | yes | the model |
| `effort` | string | yes | the effort, `""` for the harness's default |
| `provider` | string | yes | the account, `""` for none |
| `name` | string | yes | the name of the agent filling the role, `""` in a record an earlier hmz wrote before an agent had a name |

**9.2.8** An agent spec in a record is spelled as Section 4.5.3 defines.

## 10. Backups

**10.1** A **backup target** is a git repository, named in this machine's settings, to which epics
are backed up. Its parts are:

| Part | Value |
| --- | --- |
| name | 1 to 32 characters of `A-Z`, `a-z`, `0-9`, `_` and `-`, starting with a letter or digit |
| URL | a non-empty string |
| branch | a branch name; `main` where none is given |
| policies | zero or more policies (Section 10.3); a target with none is backed up to by hand only |
| interval | a whole number of minutes, at least 1; 30 where none is given |

**10.2** The **default targets** are the backup targets the settings name as those an epic is backed
up to where it names none.

**10.3** A **policy** is one of the following conditions under which an epic is backed up without
anyone asking:

| Policy | An epic is backed up |
| --- | --- |
| `session` | each time one of its sessions closes |
| `interval` | every interval of the target while the epic executes |
| `end` | once when it ends, whatever its ending |

**10.4** A **backup** is one commit, pushed to a backup target's branch, holding one epic as files.

**10.5** The **epic key** is the path `<machine>/<workspace>/<epic>` at which a backup target holds one
epic, where `<machine>` is this machine's host name up to its first dot, every character outside
`A-Z`, `a-z`, `0-9`, `.`, `_` and `-` replaced by `-`, `<workspace>` is the name of the directory
under which hmz keeps the epics of the workspace, and `<epic>` is the epic name.

**10.6** A **bundle** is a gzip-compressed tar archive that holds exactly one epic as files, named
`<epic>.hmzepic` unless the user names the file otherwise.

**10.7** A **manifest** is the file `manifest.json` that a bundle and a backup hold beside the epic's
records, stating what the epic was.

**10.8** **Credential scrubbing** is the replacement, by the literal text `[redacted]`, of every
credential in every byte hmz writes into a bundle or a backup.

**10.9** **Import** is placing an epic read from a bundle or from a backup target among the epics of
this machine.

## 11. Error Reports

**11.1** A **report** is one message hmz sends to the reporting destination.

**11.2** A **crash report** is a report of an error raised inside hmz.

**11.3** A **halt report** is a report that an epic executing in the reporting process went the halt
time without any event from any of its agents.

**11.4** The **halt time** is 300 seconds.

**11.5** The **reporting destination** is the Sentry project of the hmz maintainers, reached at
`o4511914126344192.ingest.us.sentry.io`.

**11.6** The **answer** is the user's reply to the question whether hmz reports errors: **yes**,
**no**, or **unanswered**.

**11.7** The **sent list** is the following six statements, in these words: "the error and where in
Humanize it occurred"; "which flow was running, and what each agent was configured to run"; "which
coding agents are installed, and account names"; "which skills and flowverses are active, by name";
"that a run went five minutes without any sign of progress"; "the version of Humanize, of Python,
and the operating system and architecture".

**11.8** The **never-sent list** is the following four statements, in these words: "nothing you
typed: no task, prompt, or command"; "no agent output, and nothing from any transcript or session
log"; "no files, directory names, or paths outside Humanize itself"; "no keys, tokens, or account
credentials -- not even environment variable names".

## 12. Updates

**12.1** The **running version** is the version of hmz executing in the current process.

**12.2** The **newest release** is the newest release of the `hmz` package on PyPI that is not a
pre-release, as the `info.version` field of `https://pypi.org/pypi/hmz/json` states.

**12.3** The **release source** is where hmz asks for the newest release: the URL of Section 12.2, or
the URL or file named by the setting `releases` of the settings file.

**12.4** The **kept release** is the newest release as hmz last fetched it, kept for this machine.

**12.5** The kept release is **out of date** when it is absent or was written more than 24 hours
ago.

**12.6** A **newer release** is the kept release where it is greater than the running version by
version ordering; a running version of `0.0.0` or `unknown` has no newer release.

**12.7** The **installer** is the program that installed hmz: `uv tool`, `pipx`, `pip`, or uv's
`pip`.

## 13. Ai-chan

**13.1** **Ai-chan** is the assistant of an Ai-chan conversation, which operates hmz through tools the
daemon gives her.

**13.2** An **Ai-chan conversation** is one chat (Section 8.1).

**13.3** The **scope** of an Ai-chan conversation is what it can reach: `daemon`, every workspace and
epic of this machine; `workspace`, one workspace and its epics; or `epic`, one epic of one
workspace.

**13.4** The **permission** of an Ai-chan conversation is what it can change: its **preset**,
`read-only` or `danger-full-access`.

**13.5** The **reach** of an Ai-chan conversation is its scope and its permission together.

**13.6** The **scope root** is the directory of this machine that a scope covers: `/` for `daemon`,
and the workspace for `workspace` and `epic`.

**13.7** The **scratch directory** of an Ai-chan conversation is the directory of its own in which
her harness works.

## 14. Files and Paths

**14.1** In a path, `~` names the home directory of the user on the machine the path is on, and never
the home of hmz; `<random>` names a string chosen so that the path does not exist when it is
created, of an alphabet and length the protocol does not state.

**14.2** The **temporary directory** (`<tmp>`) of an hmz process is the first of the directories
named by its environment variables `TMPDIR`, `TEMP` and `TMP` that exists and is writable, and
otherwise the first of `/tmp`, `/var/tmp` and `/usr/tmp` that is.

**14.3** The **machine directory** (`<mdir>`) is the directory `hmz` in the directory the
environment variable `XDG_RUNTIME_DIR` of the process names where that is an absolute path of a
directory owned by the user, and the directory `<tmp>/hmz-<uid>` otherwise, where `<uid>` is the
numeric user identifier of the process.

**14.4** A **process-private temporary directory** is a directory hmz creates in `<tmp>` named
`hmz.<random>`, with mode `0700`.

**14.5** **Atomic replacement** is writing a file `F` by creating a new file in the directory of `F`
named `.<name of F>.<16 lowercase hexadecimal digits>.new`, writing the whole content into it,
flushing it to stable storage, and renaming it over `F`; a reader of `F` observes either the whole
previous content or the whole new content. A file of that name beside `F` is the **residue** of a
killed writer, which the user MAY delete at any time.

**14.6** A **JSON Lines** file holds one JSON value per line, each line terminated by one line feed;
a line that is not valid JSON is no value of the file.

**14.7** A **UTC timestamp** is a string of the form `YYYY-MM-DDTHH:MM:SS.mmmZ` stating a moment in
Coordinated Universal Time with millisecond precision. A timestamp in a file of the protocol is a UTC
timestamp unless the clause stating the file gives another format.

**14.8** The **umask mode** is the mode that the umask of the writing process leaves of `0666` for a
file, or of `0777` for a directory. A file or directory whose clause states no mode has the umask
mode.

**14.9** A **private directory** is a directory owned by the user and not writable by any other user.

**14.10** **While hmz is not running** is while no hmz process and no daemon of the user runs on the
machine the entry is on.

## 15. Environment Variables and Processes

**15.1** A variable is **set** where it is in the environment of the process that reads it with a
value that is not the empty string, and **unset** otherwise, except where the clause stating the
variable gives the empty string an effect of its own.

**15.2** A **switch value** is a value compared after removing surrounding white space and
lower-casing its letters.

**15.3** **`<python>`** is the Python interpreter that runs hmz, as `sys.executable` names it.

**15.4** An **argv pattern** writes fixed words verbatim and a variable word as `<name>`; `[ … ]`
encloses words present only under the condition the clause states, and `…` stands for the words the
clause lists.

**15.5** The **login shell** of a user is `$SHELL`, and `/bin/sh` where `SHELL` is unset or empty.

## 16. Network

### 16.1. Terms

**16.1.1** A **listener** is a socket an hmz process, or a program hmz starts, binds and accepts
connections on.

**16.1.2** A **destination** is a host, URL or socket an hmz process, or a program hmz starts,
connects to.

**16.1.3** A **route** is the text, of the grammar of Section 16.2, that names one way to reach the
daemon of a machine. A **listener spec** is the text, of the grammar of Section 16.3, that names one
listener of a daemon.

**16.1.4** A route is **trusted** where reaching its end already admits the client as the daemon's
user: `unix:`, `ssh://` and `wsl`. Every other route, `tcp://` and `p2p`, is **untrusted**.

**16.1.5** A **named secret** is a secret of Section 16.4 together with its name; a daemon holds
any number of them, each under a name of its own.

**16.1.6** **TLS-PSK** is TLS 1.3 under an external pre-shared key derived from a named secret, as
Section 16.5 defines it.

**16.1.7** **Loopback** is `127.0.0.1` and, where named, `::1`.

### 16.2. Routes

**16.2.1** A route MUST match `route` of the following grammar [RFC5234], in which `host`, `port`,
`userinfo`, `unreserved` and `pct-encoded` are those of [RFC3986]:

```abnf
route          = unix-route / tcp-route / ssh-route / wsl-route / p2p-route
unix-route     = "unix:" [ abs-path ]
tcp-route      = "tcp://" host ":" port
ssh-route      = "ssh://" [ userinfo "@" ] host [ ":" port ] [ "?" ssh-param
                 *( "&" ssh-param ) ]
ssh-param      = ( "identity=" / "jump=" / "option=" ) 1*( unreserved / pct-encoded / "=" )
wsl-route      = "wsl" [ ":" distro ]
distro         = 1*( unreserved / pct-encoded )
p2p-route      = "p2p"
abs-path       = "/" *( unreserved / pct-encoded / "/" )
```

**16.2.2** In every route that holds them, `port` MUST be a decimal number from 1 to 65535 and
`host` MUST NOT be empty.

**16.2.3** The parameters of an `ssh://` route are read after percent-decoding: `identity` the
identity file, `jump` the proxy jump, and each `option` one ssh option `<Keyword>=<value>`, in the
order given.

**16.2.4** An `ssh://` route whose destination, after percent-decoding, starts with `-` or holds a
space, a tab, a carriage return, a line feed or a NUL is **unreachable**; the text refusing it is
`<route> cannot be reached from here.`

**16.2.5** A `p2p` route names no daemon of its own: the named secret that goes with it names the
daemon it reaches (Section 16.4.5).

**16.2.6** The text refusing a text that does not match `route` is `<route> is not a route.`

### 16.3. Listener specs

**16.3.1** A listener spec MUST match `listener` of the following grammar, the rules not defined here
being those of Section 16.2, except that `port` MAY be `0`, meaning any free port:

```abnf
listener       = tcp-listener / p2p-route
tcp-listener   = "tcp://" host ":" port
```

**16.3.2** The text refusing a text that does not match `listener` is `<spec> is not a listener.`

### 16.4. Named secrets

**16.4.1** A **secret** is 20 bytes drawn from a cryptographically secure random source.

**16.4.2** The **text** of a secret is its 20 bytes in the base32 of Section 6 of [RFC4648] in
lowercase letters, which is 32 characters and needs no padding, written as 8 groups of 4 characters
joined by `-`:

```abnf
secret-text    = 7( group "-" ) group
group          = 4b32
b32            = %x61-7A / %x32-37   ; a to z, 2 to 7
```

**16.4.3** A text is read as a secret after removing every space and every `-` and lower-casing its
letters; what remains MUST be 32 characters of `b32`.

**16.4.4** The **name** of a secret MUST match `secret-name`, and MUST NOT be `local`, which names
the sessions of a trusted route:

```abnf
secret-name    = ( %x61-7A / DIGIT ) 0*31( %x61-7A / DIGIT / "-" )
```

**16.4.5** The values derived from a secret `s` are those of the following table, HKDF being that of
[RFC5869] over SHA-256 with `s` as its input keying material and no salt, HMAC being HMAC-SHA256
[RFC2104] keyed with `s`, every text being UTF-8, and `<hour>` the decimal Unix second divided by
3600 and rounded down, with no leading zero, and `<purpose>` one of `dht`, `nostr`, and `ipns`
followed by a space and 32 or 40 lowercase hexadecimal characters:

| Value | Derivation | Length |
| --- | --- | --- |
| the PSK | HKDF, info `hmz psk` | 32 bytes |
| the seed of `<purpose>` | HKDF, info `hmz <purpose>` | 32 bytes |
| the signal key | HKDF, info `hmz signal` | 32 bytes |
| the identity | the first 16 bytes of HMAC over `hmz id`, in lowercase hexadecimal | 32 characters |
| the room of `<hour>` | the first 20 bytes of HMAC over `hmz room <hour>` | 20 bytes |

**16.4.6** Two secrets are the same where their 20 bytes are the same; a secret is known by its
identity on the wire and by its name to its user, and its text is the secret itself.

### 16.5. TLS-PSK

**16.5.1** **TLS-PSK** is TLS 1.3 [RFC8446], and no other version, under the following parameters:

| Parameter | Value |
| --- | --- |
| pre-shared key | the PSK of a named secret (Section 16.4.5), an external PSK of Section 4.2.11 of [RFC8446] whose hash is SHA-256 |
| PSK identity | the identity of that secret, as its 32 ASCII bytes |
| key exchange mode | `psk_dhe_ke` alone |
| cipher suites | `TLS_AES_128_GCM_SHA256` and `TLS_CHACHA20_POLY1305_SHA256` alone |
| certificates | none, on either side |
| ALPN [RFC7301] | `hmz` alone |

**16.5.2** A TLS-PSK handshake completes only where both sides hold the same secret; each side then
knows the other holds it, and the session keys are fresh for each handshake by its (EC)DHE
exchange.

## 17. Security Considerations

**17.1** A secret named by a definition of this document -- an account's credentials, a credential
file, a refreshing sign-in, the `TICKET` of a `peer://` target, a named secret and its text, every
value Section 16.4.5 derives from it -- is a secret wherever a document of the protocol uses the
concept.

**17.2** A trusted route (Section 16.1.4) admits its client as the daemon's user without further
proof; every other route depends on TLS-PSK (Section 16.5) for each side to know that the other
holds the same named secret.

**17.3** Whoever holds the text of a named secret reaches the daemon that made it as its user over
every untrusted route, until that secret is rotated or revoked; the identity and the rooms derived
from it disclose nothing of the secret.

## 18. References

### 18.1. Normative References

- **[RFC2104]** Krawczyk, H., Bellare, M., and R. Canetti, "HMAC: Keyed-Hashing for Message
  Authentication", RFC 2104, February 1997, <https://www.rfc-editor.org/info/rfc2104>.
- **[RFC2119]** Bradner, S., "Key words for use in RFCs to Indicate Requirement Levels", BCP 14, RFC
  2119, March 1997, <https://www.rfc-editor.org/info/rfc2119>.
- **[RFC3986]** Berners-Lee, T., Fielding, R., and L. Masinter, "Uniform Resource Identifier (URI):
  Generic Syntax", STD 66, RFC 3986, January 2005, <https://www.rfc-editor.org/info/rfc3986>.
- **[RFC4648]** Josefsson, S., "The Base16, Base32, and Base64 Data Encodings", RFC 4648, October
  2006, <https://www.rfc-editor.org/info/rfc4648>.
- **[RFC5234]** Crocker, D., Ed., and P. Overell, "Augmented BNF for Syntax Specifications: ABNF",
  STD 68, RFC 5234, January 2008, <https://www.rfc-editor.org/info/rfc5234>.
- **[RFC5869]** Krawczyk, H. and P. Eronen, "HMAC-based Extract-and-Expand Key Derivation Function
  (HKDF)", RFC 5869, May 2010, <https://www.rfc-editor.org/info/rfc5869>.
- **[RFC7301]** Friedl, S., et al., "Transport Layer Security (TLS) Application-Layer Protocol
  Negotiation Extension", RFC 7301, July 2014, <https://www.rfc-editor.org/info/rfc7301>.
- **[RFC7405]** Kyzivat, P., "Case-Sensitive String Support in ABNF", RFC 7405, December 2014,
  <https://www.rfc-editor.org/info/rfc7405>.
- **[RFC8174]** Leiba, B., "Ambiguity of Uppercase vs Lowercase in RFC 2119 Key Words", BCP 14, RFC
  8174, May 2017, <https://www.rfc-editor.org/info/rfc8174>.
- **[RFC8446]** Rescorla, E., "The Transport Layer Security (TLS) Protocol Version 1.3", RFC 8446,
  August 2018, <https://www.rfc-editor.org/info/rfc8446>.
