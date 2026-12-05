# The Humanize Protocol: Daemon Processes

## Abstract

This document specifies the daemon of hmz as a process, and the processes the daemon starts, as the
operating system observes them: every program the daemon runs, on which machine, on what trigger,
with which arguments and which environment variables set or removed, and how long each lives.

## Status of This Document

This document is one of the documents of the Humanize Protocol, which the README of the protocol
lists. It is normative. It is cited by the tag [DAEMON-PROCESSES].

## Table of Contents

- [1. Introduction](#1-introduction)
- [2. Terminology](#2-terminology)
- [3. The Programs](#3-the-programs)
  - [3.2. The table](#32-the-table)
  - [3.3. Rules common to every program](#33-rules-common-to-every-program)
- [4. The Daemon Process](#4-the-daemon-process)
  - [4.1. The daemon](#41-the-daemon)
- [5. Harness Programs](#5-harness-programs)
  - [5.1. Common to every harness](#51-common-to-every-harness)
  - [5.2. Command lines](#52-command-lines)
  - [5.3. Listing what a harness runs](#53-listing-what-a-harness-runs)
  - [5.5. The LiteLLM gateway](#55-the-litellm-gateway)
- [6. `coganchor`](#6-coganchor)
  - [6.1. Where it is](#61-where-it-is)
  - [6.2. On this machine](#62-on-this-machine)
  - [6.3. On another machine](#63-on-another-machine)
  - [6.4. Hosts](#64-hosts)
- [7. `ssh`](#7-ssh)
- [9. Environment Back-ends](#9-environment-back-ends)
  - [9.1. `docker`](#91-docker)
  - [9.2. `swarm`](#92-swarm)
  - [9.3. Apple's `container`](#93-apples-container)
  - [9.4. Slurm](#94-slurm)
- [10. `git`](#10-git)
- [11. `easytier-core`](#11-easytier-core)
- [15. Security Considerations](#15-security-considerations)
- [16. References](#16-references)
  - [16.1. Normative References](#161-normative-references)

## 1. Introduction

This document specifies the daemon's own process and the child processes the daemon starts: for
each, the program, the machine it runs on, the trigger, the argument vector, the environment
variables the daemon sets or removes, and the process's lifetime. A program is named `P<n>`, one
name across the documents of the protocol; a program, a section or a clause number this document
skips is one of another component, so that one number names one thing.

The following are out of scope of this document and are specified where cited:

- What the programs say to the daemon over their standard streams or sockets, which this protocol
  does not specify, but for `coganchor` ([COGANCHOR]).
- The sockets these processes listen on and the hosts they connect to ([DAEMON-NETWORK]).
- The files and directories they read and write (Section 4 to Section 9 of [DAEMON-FILES]).
- What each harness does with a turn, its effort ladder and its accounts ([DAEMON-AGENTS]).
- How a client starts the daemon where none runs, and the programs a client starts, which each
  client's own documents state.

The key words "MUST", "MUST NOT" and "MAY" in this document are to be interpreted as described in
BCP 14 [RFC2119] [RFC8174] when, and only when, they appear in all capitals, as shown here.

The conventions for numbering and citation are those of the README of the protocol, and every term
of the shared glossary is that of [CONCEPTS].

## 2. Terminology

**2.1** **Machine directory** (`<mdir>`), **temporary directory** (`<tmp>`), **cache directory**
and **state directory** carry the meanings of Section 7.2 of [DAEMON-FILES]. The **daemon** and a
**client** carry the meanings of Section 2.2 of [DAEMON-ENVIRONMENT].

**2.2** **`<python>`** is the Python interpreter that runs the daemon, as `sys.executable` names it.

**2.3** An **argv pattern** writes fixed words verbatim and a variable word as `<name>`; `[ … ]`
encloses words present only under the condition the clause states, and `…` stands for the words
the clause lists.

**2.4** The **login shell** of a user is `$SHELL`, `/bin/sh` where `SHELL` is unset or empty.

**2.5** The **harness machine**, the **env machine**, **mirrored session**, **target**, **native
harness** and **carried harness** carry the meanings of Section 6.1 of [CONCEPTS].

## 3. The Programs

### 3.2. The table

**3.2.1** The daemon MUST start exactly the programs of the following table, each under the
conditions of the clause the last column names; a program this document does not name MUST NOT be
started by the daemon, except a program a harness, a flow, an agent or a user's command starts in
turn:

| # | Program | Machine | Trigger | Clause |
| --- | --- | --- | --- | --- |
| P2 | `$SHELL -ilc` | this machine | the daemon of `hmz daemon serve` starting | 4.1.5 |
| P8 | a harness program | the harness machine | a turn or a session | 5 |
| P9 | a harness's listing command | this machine | the scan of Section 5.3 | 5.3 |
| P11 | `<python> -m litellm.proxy.proxy_cli` | this machine | a turn under a routed account | 5.5 |
| P12 | `coganchor` | this machine, a target | a confined or anchored turn; a carried harness on a machine that is neither this machine nor the env machine | 6 |
| P14 | `ssh` | this machine | an `ssh` env or target; a docker `ssh` endpoint | 7 |
| P16 | `docker`, `container`, `sbatch`, `srun`, `squeue`, `scancel` | this machine | an env of those kinds | 9 |
| P17 | `git` | this machine; the env machine | flowverses, flows, backups, envs | 10 |
| P18 | `easytier-core` | this machine | an `easytier:` listener | 11 |

### 3.3. Rules common to every program

**3.3.1** The daemon MUST start every program with an argument vector, without a shell between,
except where this document names `/bin/sh`, a login shell or `$SHELL` as the program.

**3.3.2** A secret MUST NOT appear in any argument vector the daemon builds: a token MUST be passed
as the name of a file only the user can read or in the environment, an account's variables in the
environment, and a secret a program reads on standard input (Section 5.5.1.4 and Section 9.6 of
[COGANCHOR]).

**3.3.3** Every program the daemon starts for a session MUST end with that session, except one whose
parent below the harness program exited before the harness did (Section 8.2.5 of
[COGANCHOR]).

## 4. The Daemon Process

### 4.1. The daemon

**4.1.2** The daemon MUST run as `<python>` running hmz: in the process of `hmz daemon serve` and of
its service, in the foreground, and otherwise in a process a client starts, in a session of its own
with no controlling terminal.

**4.1.3** The daemon MUST ignore `SIGHUP` and MUST exit on `SIGTERM`. A daemon that has no listener
and was not started by `hmz daemon serve` MUST exit once, for 2 seconds, no client session has been
open and no epic, chat or Ai-chan conversation has been going, starting, stopping or waiting for a
client, and not before 60 seconds after it started where no client session was ever opened and no
epic or chat was ever started; any other daemon MUST run until it receives `SIGTERM`. A daemon that
has no listener and was not started by `hmz daemon serve` MUST also exit once a release of hmz later
than its own is installed, it holds no Ai-chan host, and for 2 seconds no client session has been
open, leaving its hosts running (Section 3.5.6 of [DAEMON]).

**4.1.4** There MUST be at most one daemon per machine, user and temporary directory: of two daemons
started at one moment with one temporary directory, one MUST run and the other MUST exit, holding
nothing, by the lock of Section 7.6.4 of [DAEMON-FILES].

**4.1.5** A daemon `hmz daemon serve` starts MUST take, as its environment, the one the login shell
gives to `<shell> -ilc <script>`, read once as it starts, and its own where the shell does not
answer within 5 seconds; in either, `PATH` MUST hold each of `~/.local/bin`, `$UV_TOOL_BIN_DIR`,
`/opt/homebrew/bin`, `/usr/local/bin`, `/usr/bin` and `/bin`, appended where it lacked one. Any
other daemon MUST keep the environment it was started with.

**4.1.6** Installing another release of hmz MUST NOT stop a running daemon.

**4.1.7** The standard output and standard error of the daemon, and those of every program it starts
while that program holds no epic and no chat, MUST be appended to `<mdir>/daemon.log` (Section
7.6.5 of [DAEMON-FILES]); those of the programs that hold an epic or a chat MUST be appended to its
`host.log` (Section 6.9.4 of [DAEMON-FILES]).

## 5. Harness Programs

### 5.1. Common to every harness

**5.1.1** The daemon MUST find a harness's program on the `PATH` of the harness machine, else in
`~/.local/bin`, `/usr/local/bin`, `/opt/homebrew/bin`, `/usr/bin` and `/bin`, in that order (Section
3.2 of [DAEMON-AGENTS]); for a native harness, on the `PATH` of the login the daemon reaches that
machine as.

**5.1.2** The argument vector of a harness MUST be that of Section 5.2, followed by the account's
arguments (Section 16.4.1 of [DAEMON-AGENTS]) and, under a routed account, the gateway's, and
wrapped, outermost first, in each of the following that applies, each a command line of
[COGANCHOR]:

1. `coganchor internal fence --policy=<json> --sandbox=<backend> --`, where the agent is confined
   on this machine outside `coganchor anchor` (Section 6.2.2);
2. `coganchor internal cred --map=<from>=<to>… --keep=<from>=<to>… --`, where a credential or
   session path is answered from another (Section 6.2.3);
3. `coganchor cog …`, where the session is mirrored or its native harness runs on a machine other
   than this machine (Section 6.2.4).

**5.1.3** A harness MUST run with the daemon's environment, from which the daemon MUST remove every
account variable of its harness kind that the account does not set (Section 16.4.1 of
[DAEMON-AGENTS]), and to which the daemon MUST add:

- the account's variables (Section 16.4.1 of [DAEMON-AGENTS]);
- where it runs with a virtual config home, its home variable pointing at a directory
  `<tmp>/hmz.<random>`: `CLAUDE_CONFIG_DIR` and `CLAUDE_SECURESTORAGE_CONFIG_DIR` for `claude`,
  `CODEX_HOME` for `codex`, `CURSOR_CONFIG_DIR` for `cursor-agent`, `DSH_HOME` for `dsh`,
  `GROK_HOME` for `grok`, `KIMI_CODE_HOME` for `kimi`, `PI_CODING_AGENT_DIR` for `pi`,
  `QWEN_HOME` for `qwen` and `XDG_DATA_HOME` for the others;
- where the env machine is not this machine and the harness is native or carried on this machine,
  `HUMANIZE`, `HUMANIZE_TARGET` and `HUMANIZE_WORKSPACE` (Section 6 of [DAEMON]);
- under a routed account, the harness's own base-URL variable naming the gateway, the gateway's
  key, and `127.0.0.1,localhost` appended to `NO_PROXY` and `no_proxy`.

**5.1.6** A harness MUST NOT be started with a model, an effort, a mode or a tool list other than
Section 4.4 and Section 6.2 of [DAEMON-AGENTS] give for the agent.

### 5.2. Command lines

**5.2.1** Each harness kind MUST be started as the following table states; a long-lived process
serves every turn of a session over its standard streams, and a process per turn serves one turn:

| Kind | Program | Lifetime | Argv pattern |
| --- | --- | --- | --- |
| `claude` | `claude` | long-lived; per turn under `coganchor anchor` | `claude --print --input-format stream-json --output-format stream-json --verbose [--include-partial-messages] (--session-id <uuid> \| --resume <id> [--fork-session]) [--permission-mode <mode>] [--tools default] [--permission-prompt-tool stdio] --settings <json> --model <model> [--effort <effort>] [--json-schema <json>] [--disallowedTools <list>] [--allowedTools <list>] [--mcp-config <json>]` |
| `codex` | `codex` | long-lived | `codex app-server [--strict-config] [--disable goals] [--enable <feature> \| --disable <feature>]… [--disable apps --disable respect_system_proxy] [--enable use_legacy_landlock] [--disable shell_snapshot] [-c web_search="live" \| -c web_search="disabled"] --stdio [-c <key>=<value>]…` |
| `cursor-agent` | `cursor-agent` | per turn | `cursor-agent --print --output-format stream-json --model <model> --workspace <dir> [--force --sandbox disabled] --trust [--stream-partial-output] [--approve-mcps] [--add-dir <dir>]… [--resume=<id>] -- <prompt>` |
| `kimi` | `kimi` | long-lived | `kimi web [--no-open] --port <port> --log-level <level> [--web-title <title>]` |
| `opencode` | `opencode` | per turn, prompt on standard input | `opencode run --format json --dir <dir> --model <model> [--variant <effort>] [--agent <name>] [--thinking] [--pure] [--session <id> [--fork]] [--auto]` |
| `mimo` | `mimo` | per turn, prompt on standard input | as `opencode`, with `mimo` the program |
| `omp` | `omp` | long-lived | `omp --mode rpc --model <model> [--thinking <effort>] [--resume <id> \| --fork <parent>] [--approval-mode yolo]` |
| `pi` | `pi` | long-lived; per turn under `coganchor anchor` | `pi --mode rpc --model <model> [--thinking <effort>] --session-id <id> [--provider <name>] [--fork <parent>] [--exclude-tools <list>] [--append-system-prompt <text>] [--skill <path>]… [--no-context-files] [--no-extensions] [--extension <path>] [--offline]` |
| `mcode` | `mcode` | per turn, prompt on standard input | `mcode exec --output-format stream-json --input - --cwd <dir> [--permission full] [--model <model>] [--effort <effort>] [--output-schema <json>] [--session <id>]` |
| `grok` | `grok` | long-lived; per turn for a schema, a fork or an option only the per-turn line carries | `grok agent --model <model> [--effort <effort>] [--always-approve [--tools <list>]] [--leader \| --no-leader] stdio`; per turn `grok --output-format streaming-json --model <model> --effort <effort> [--always-approve [--tools <list>]] [--disable-web-search] [--sandbox <profile>] [--max-turns <n>] [--no-subagents] [--rules <rules>] [--json-schema <json>] [--resume <id> [--fork-session]] --single=<prompt>` |
| `agy` | `agy` | long-lived; per turn for a schema or a slash command | `agy --output-format stream-json --model <model> --print-timeout <n>s [--dangerously-skip-permissions] [--effort <effort>] [--agent <agent>] [--add-dir <dir>]… [--sandbox] [--disable-slash-commands] [--json-schema <json>] [--conversation <id>] (--input-format stream-json \| --print <prompt>)` |
| `qwen` | `qwen` | long-lived; per turn with the prompt on standard input | `qwen --output-format stream-json --model <model> [--approval-mode yolo \| --approval-mode default --allowed-tools <list>] [--include-partial-messages] [--exclude-tools <list>] [--json-schema <json>] (--session-id <uuid> \| --resume <id> [--fork-session]) [--input-format stream-json]` |
| `dsh` | the runtime the DeepSeek Harness SDK bundles | long-lived | the SDK's own launch words, then `--profile sdk --patch <tmp>/humanize.patch.yml`, prefixed by `env -u <name>…` where variables are removed |
| `litellm` | none | — | no program: the daemon calls the model itself (Section 4.13.3 of [DAEMON-NETWORK]) |
| an ACP harness | the command the user added | long-lived | that command, verbatim |

**5.2.2** The variables the daemon MUST set besides those of Section 5.1 are:

| Kind | Variables |
| --- | --- |
| `claude` | `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1`, `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1`, `CLAUDE_CODE_NO_MODEL_FALLBACK=1`; under a gateway `ANTHROPIC_BASE_URL`, and `ANTHROPIC_DEFAULT_HAIKU_MODEL`, `ANTHROPIC_DEFAULT_SONNET_MODEL`, `ANTHROPIC_DEFAULT_OPUS_MODEL` and `ANTHROPIC_SMALL_FAST_MODEL` set to the model |
| `codex` | under a gateway `CODEX_PROVIDER_URL` |
| `opencode` | `OPENCODE_PERMISSION=<json>`; `OPENCODE_CONFIG_CONTENT=<json>` where tools or skills are given; under a gateway `OPENCODE_GATEWAY_URL` and `OPENCODE_GATEWAY_MODEL` |
| `mimo` | `MIMOCODE_PERMISSION`, `MIMOCODE_CONFIG_CONTENT`; `MIMOCODE_DISABLE_CLAUDE_CODE=1` where confinement withholds `~/.claude.json`; under a gateway `MIMO_GATEWAY_MODEL` |
| `pi` | `NODE_COMPILE_CACHE` where unset; under a gateway `PI_GATEWAY_MODEL` |
| `qwen` | `NODE_COMPILE_CACHE` where unset |
| `agy` | under a gateway `AGY_LLM_GATEWAY_MODELS` |
| `mcode` | for `mcode provider add` alone, `MCODE_PROVIDER_API_KEY` |
| `dsh` | `DSH_PERMISSION_MODE=danger-full-access`, `DSH_HOME`, `DEEPSEEK_API_KEY` and `DEEPSEEK_BASE_URL` where the account gives them, `DSH_GATEWAY_API` under a gateway, `PKG_NATIVE_CACHE_PATH` under confinement |
| `cursor-agent`, `kimi`, `omp`, `grok`, an ACP harness | none |

**5.2.3** Under a gateway account, every `mcode` process MUST have been preceded by one `mcode
provider add --name <name> --base-url <url> --api-format <format> --model <model> --api-key-env
MCODE_PROVIDER_API_KEY`, the key in that variable alone.

**5.2.4** An ACP harness MUST be the command the user added under `clis` (Section 8 of
[DAEMON-SETTINGS]), and the commands it asks the daemon to run in a terminal MUST be started by the
daemon with the environment of Section 5.1.3 and the variables that request names.

**5.2.5** A turn with a native harness MUST run the same argument vector on the env machine,
carried there as Section 6.3 states, the account's variables in its environment.

### 5.3. Listing what a harness runs

**5.3.1** The daemon MUST hold, for each installed harness and each account it runs as, an answer to
what it runs that is at most 7 days old, asked by the scan that starts as the daemon starts, one
harness at a time, beside serving; the setting `scan_harnesses` set to `false` (Section 5.18 of
[DAEMON-SETTINGS]) MUST stop the scan.

**5.3.2** The listing command of each harness MUST be: `claude` an initializing `claude -p
--input-format stream-json --output-format stream-json --verbose …`; `codex debug models`; `kimi
provider list --json`; `pi --list-models`; `omp models --json`; `agy models`; `grok models`;
`cursor-agent --list-models`; `mcode provider list --json`; `opencode models` and `mimo models`.
`dsh`, `qwen`, `litellm` and an ACP harness MUST be asked by no command.

### 5.5. The LiteLLM gateway

**5.5.1** For an agent under a routed account, the daemon MUST run, on this machine, one gateway per
agent as:

```text
<python> -m litellm.proxy.proxy_cli --config <tmp>/hmz.<random>/config.yaml --host 127.0.0.1 --port 0
```

the configuration file of mode `0600` holding its key and the account's credentials, its
environment the daemon's with `LITELLM_LOCAL_MODEL_COST_MAP=True` added and `DATABASE_URL`,
`LITELLM_MASTER_KEY` and `CONFIG_FILE_PATH` removed.

**5.5.2** The gateway, and every process it starts, MUST run exactly while its agent runs, and its
directory MUST exist exactly as long (Section 13.2 of [DAEMON-AGENTS]).

## 6. `coganchor`

### 6.1. Where it is

**6.1.1** The `coganchor` the daemon runs on this machine MUST be the build its installed package
carries at `bin/<os>-<arch>/coganchor` beside the package `hmz.coganchor`, `<os>-<arch>` one of
`linux-x86_64`, `linux-aarch64`, `darwin-x86_64` and `darwin-aarch64`, or the existing file the
setting `coganchor` names (Section 5.26 of [DAEMON-SETTINGS] and Section 7.5 of [DAEMON-FILES]).

### 6.2. On this machine

**6.2.1** The daemon MUST start `coganchor` on this machine in exactly the following forms, each a
command line of [COGANCHOR]:

| Form | When |
| --- | --- |
| `coganchor internal fence --policy=<json> --sandbox=<backend> -- <program> <args>…` | a confined harness (Section 6.2.2) |
| `coganchor internal cred --map=<from>=<to>… --keep=<from>=<to>… -- <program> <args>…` | credential or session paths answered elsewhere (Section 6.2.3) |
| `coganchor [--no-ssh-reuse] cog <options>… <program> <args>…` | a mirrored session, or a native harness on a machine other than this machine (Section 6.2.4) |
| `coganchor anchor --stdio --export <path>… [--token-file /dev/fd/<n>]` | a target on this machine (Section 6.2.5) |
| `coganchor broker --listen 0.0.0.0:<port>` | a carried harness on a machine that is neither this machine nor the env machine (Section 3.10.2 of [DAEMON-NETWORK]) |
| `coganchor host --socket <mdir>/hosts/<key>.sock --record <mdir>/hosts/<key>.json -- <python> -Pm hmz.daemon.detached worker <workspace> <slot>` | a host (Section 6.4) |

**6.2.2** `--policy` MUST hold the grant's paths and hosts, and `--sandbox` the `sandbox.backend` of
this machine (Section 5.11 of [DAEMON-SETTINGS]).

**6.2.3** `coganchor internal cred` MUST be given, as `--map` and `--keep`, each credential or
session path of the harness and the path the daemon answers it from (Section 8.4 and Section 8.5 of
[DAEMON-FILES]).

**6.2.4** `coganchor cog` MUST be given its token, where it has one, as `--token-file <file>`, a
file only the user can read, and never as `--token`; it MUST be given `--no-ssh-reuse` exactly where
the setting `ssh_reuse` is `false` (Section 5.22 of [DAEMON-SETTINGS]).

**6.2.5** A `coganchor anchor` the daemon starts on this machine with a token MUST be handed the
token on a pipe it inherits as descriptor `<n>`, named to it as `--token-file /dev/fd/<n>`; the
token MUST NOT be on its command line or in its environment.

### 6.3. On another machine

**6.3.1** The `coganchor` the daemon runs on a target other than this machine MUST be the build of
Section 6.1.1 for the platform `uname -sm` reports there, at
`${XDG_CACHE_HOME:-$HOME/.cache}/hmz/coganchor-<digest16>` with mode `0700`, or, in a
container, at `/tmp/hmz/coganchor-<digest16>` (`/tmp/hmz-<user>/` where the target names a
user), as Section 9.5 of [DAEMON-FILES] states, written there through the standard input of a
`/bin/sh` script; a target for whose platform no build exists MUST fail the session.

**6.3.2** The daemon MUST run it there as:

```text
/bin/sh -c '<checks>; touch -c -h "<program>"; exec "<program>" "$@"' coganchor anchor (--stdio | --peer <ticket>@<host>:<port>) --export <path>…
```

`<checks>` making each directory the session needs, refusing one that is a link or owned by
another user, and setting its mode to `0700`; over `ssh`
this argument vector MUST be quoted into one remote command beginning `exec`, and over `docker
exec`, `container exec` and `srun` passed word for word (Section 7 and Section 9).

**6.3.3** A Slurm job reached over `tcp` MUST run `<program> anchor --listen 0.0.0.0:0 --export
<workspace> --export <derived> --token-file /dev/fd/3`, its token held by the job's script alone
and on no command line, as:

```text
t=$(mktemp "${TMPDIR:-/tmp}/hmz.XXXXXXXX") || exit 1; printf %s '<token>' > "$t"; exec 3< "$t"; rm -f "$t"; … exec "$p" anchor --listen 0.0.0.0:0 --export <workspace> --export <derived> --token-file /dev/fd/3
```

the file `mktemp` makes being of mode `0600` and removed before `coganchor` starts.

**6.3.4** A `coganchor cog` the daemon runs on a harness machine other than this machine, for a
session mirrored there, MUST be given its mirror directory as `--shadow`, the directory named as
that machine's shell expands it and made there first:

```text
/bin/sh -c '<checks>; v0="<dir>"; mkdir -p "$v0" || exit 1; touch -c -h "<program>"; m="$1"; shift; exec "<program>" "$m" --shadow "$v0" "$@"' coganchor cog <options>… <program> <args>…
```

and MUST NOT be handed the mirror directory in a variable.

### 6.4. Hosts

**6.4.1** The daemon MUST run every host it starts (Section 2.2 of [DAEMON]) under a `coganchor
host` of its own, in the form of Section 6.2.1: `<key>` the first 16 lowercase hexadecimal digits of
the SHA-256 of the workspace, a NUL byte and the host key, `<slot>` the host key, its standard
output a pipe from which the daemon reads `listening <pid>`, its standard error appended to
`<mdir>/daemon.log`, and its environment the daemon's. The worker MUST find its end of the pair
`coganchor host` hands it as descriptor 3 (Section 3.9 of [COGANCHOR]), named by no variable.

**6.4.2** A host, its worker and every program they start MUST NOT end because the daemon that
started them ended, whatever ended it, `SIGKILL` included; the daemon MUST NOT signal a host as it
closes.

**6.4.3** The daemon MUST send `SIGTERM` to the `pid` of a host's record where that host has not
gone within 20 seconds of being closed (Section 10.4 of [METHODS]), and MUST NOT signal a host
otherwise.

**6.4.4** A worker whose status is not 0 MUST be followed by its settle run (Section 3.9.9 of
[COGANCHOR]), `<python> -Pm hmz.daemon.detached worker <workspace> <slot> --settle=<status>`, the
worker's line with how the worker ended after it, which MUST write every epic and chat that was going on that host as ended `failed`
(Section 6.5.12 of [DAEMON-FILES]) and how the host ended into its `host.log`; what they made is a
leftover (Section 7.1.10 of [CONCEPTS]).

## 7. `ssh`

**7.3** For an `ssh` env or target, the daemon MUST run:

```text
ssh <target options>… -T -o BatchMode=no -o ServerAliveInterval=30 [<sharing>] [-p <port>] <destination> '<command>'
```

`<target options>` being the runtime's fields and the target's `KEYWORD=VALUE` options as `-o
KEYWORD=VALUE`, and `F` as `-F VALUE`, in the order written, ahead of the daemon's own.

**7.4** `<sharing>` MUST be `-o ControlMaster=auto -o ControlPersist=120 -o
ControlPath=<dir>/hmz-ssh-<uid>/%C[-<8 hex digits>]`, the suffix a digest of the target's own
options, unless the setting `ssh_reuse` turns it off (Section 3.11 of [DAEMON-NETWORK]).

**7.5** A destination starting with `-`, or holding a space, a tab, a line feed, a carriage return
or a NUL, MUST NOT be passed to `ssh`.

**7.6** The daemon MUST NOT read or print an identity file, and MUST answer no prompt of `ssh`.

## 9. Environment Back-ends

### 9.1. `docker`

**9.1.1** Every `docker` command for an endpoint other than this machine's default MUST be run as
`env -u DOCKER_HOST -u DOCKER_CONTEXT -u DOCKER_TLS -u DOCKER_TLS_VERIFY -u DOCKER_CERT_PATH docker
(--context <name> | --host <host> [--tlsverify --tlscacert <dir>/ca.pem --tlscert <dir>/cert.pem
--tlskey <dir>/key.pem]) <args>…`, and for the default as `docker <args>…`.

**9.1.2** A `docker` env of its own container MUST start it with `docker run --detach --cidfile
<file> --name <name> --label <key>=<value>… --user <uid>[:<gid>] --workdir <workdir> --env
<NAME>=<value>… --mount type=bind,source=<workdir>,target=<workdir> <run args>… [--cpus <n>]
[--memory <bytes>] [--gpus <spec>] <image> /bin/sh -c 'exec sleep 2147483647'`, and MUST remove it
with `docker rm --force <name>` when the env closes (Section 7.8 of [DAEMON]).

**9.1.3** Every command in a container MUST be run as `docker exec -i [-u <uid>[:<gid>]] [-e
<NAME>=<value>]… <container> [<wrapper words>…] <argv>…`.

### 9.2. `swarm`

**9.2.1** A `swarm` env MUST create its service with `docker service create --detach --quiet
--replicas 1 --restart-condition none --name <name> --label <key>=<value>… --user <user> --workdir
<workdir> --env <NAME>=<value>… --mount type=bind,source=<workdir>,target=<workdir> [--cap-add
SYS_PTRACE] <run args>… <resources>… <image> /bin/sh -c 'exec sleep 2147483647'`, and MUST remove
it with `docker service rm <name>` (Section 7.9 of [DAEMON]).

### 9.3. Apple's `container`

**9.3.1** An `apple-container` env MUST start its container with `container run --detach --progress
none --cidfile <file> --name <name> --label <key>=<value>… --user <uid>:<gid> --workdir <workdir>
<mounts>… <run args>… [--cpus <n>] [--memory <size>] <image> /bin/sh -c 'exec sleep 2147483647'`,
MUST run each command as `container exec -i <container> <argv>…`, and MUST delete the container
when the env closes (Section 7.10 of [DAEMON]).

### 9.4. Slurm

**9.4.1** A `slurm` env MUST submit its job with `sbatch --parsable --job-name <name> <output>…
--export HOME,USER --chdir <workdir> --comment <labels> <sbatch args>… --nodes 1 --ntasks 1 <asks>…`,
followed by `--wrap <script>` for way in `srun`, or with the script on standard input for way in
`tcp`, so that the token is on no command line.

**9.4.2** It MUST read the job's state with `squeue --me --noheader --format <fields>` and `squeue
--noheader --jobs <job> --format <fields>`, and MUST cancel the job with `scancel <job>` when the env
closes.

**9.4.3** For way in `srun`, every command on the node MUST be run as `srun --jobid=<job> --overlap
--nodes=1 --ntasks=1 --unbuffered --quiet --export=HOME,USER --chdir=/ <argv>…`.

## 10. `git`

**10.1** A flowverse's index MUST be fetched as `git clone --depth 1 <url> <dir>` or `git -C <dir>
fetch --depth 1 origin HEAD`, each given up after 60 seconds, with the user's own `git`
configuration and credentials (Section 4.4 of [DAEMON-NETWORK]).

**10.2** Installing a flow MUST run `git clone --quiet --no-checkout <url> <dir>` and the `git`
commands that check out the revision the index names.

**10.3** A backup MUST run `git init -q`, `git config remote.origin.url <url>`, `git fetch -q
--prune origin`, `git checkout -q -f -B <branch> origin/<branch>`, `git add -A -- <path>`, `git
commit -q -m 'Back up epic <name> (<why>)'` and `git push -q origin HEAD:refs/heads/<branch>`, in
a directory of its own, each with `GIT_TERMINAL_PROMPT=0`, and with `GIT_SSH_COMMAND=ssh -o
BatchMode=yes -o ConnectTimeout=20` where neither `GIT_SSH_COMMAND` nor `GIT_SSH` is set, each given
up after 120 seconds; where `git` has no author identity the daemon MUST set `user.name` `hmz` and
`user.email` `hmz@localhost` in that directory alone.

**10.4** On an env machine, the daemon MUST run `git` through `/bin/sh -c` scripts with
`GIT_OPTIONAL_LOCKS=0`, `GIT_PAGER=cat`, `GIT_TERMINAL_PROMPT=0` and `GIT_EDITOR=:`, and, for
commits it makes of an env, `GIT_AUTHOR_NAME=humanize`, `GIT_AUTHOR_EMAIL=humanize@localhost`,
`GIT_COMMITTER_NAME=humanize` and `GIT_COMMITTER_EMAIL=humanize@localhost`.

## 11. `easytier-core`

**11.1** The daemon MUST run the `easytier-core` of the release it downloads (Section 4.7.1 of
[DAEMON-NETWORK]), or the existing binary the setting `easytier_core` names (Section 5.24 of
[DAEMON-SETTINGS]), as:

```text
easytier-core --network-name <name> --no-tun true --private-mode true --listeners tcp://0.0.0.0:0 udp://0.0.0.0:0 --ipv4 10.144.144.1 --tcp-whitelist 41817 --udp-whitelist 0 --peers <node>…
```

**11.2** Its environment MUST be the daemon's with every variable whose name begins with `ET_`
removed and `ET_NETWORK_SECRET` set to the derived secret of Section 3.5.5 of [DAEMON-NETWORK]; the
user's secret MUST NOT reach it, and its command line MUST NOT hold either secret.

**11.3** Its standard input MUST be `/dev/null`; it MUST run without root.

## 15. Security Considerations

This section states no requirement of its own. It names the properties stated elsewhere in this
document on which the security of a user's machine and work depends.

- **Command lines.** Any user of a machine can read the command lines of its processes; no secret
  is placed on one: tokens go by file or environment, account variables by environment, the
  EasyTier secret by environment in a derived form, a Slurm token by the job's standard input
  (Section 3.3.2, Section 6.2.4, Section 9.4.1 and Section 11.2). A confinement policy and a
  harness's settings are on command lines, and hold no secret.
- **Who runs what.** Every program runs as the user who runs the daemon; the daemon needs no root on
  this machine, on an ssh host or for EasyTier (Section 11.3).
- **Unattended remote programs.** `ssh` runs in batch mode and answers no prompt (Section 7).
- **Confinement.** A confined harness and every program it starts run inside `coganchor internal
  fence` (Section 5.1.2 and Section 6.2); a harness's own sandbox is not relied on but where Section
  6.6.1 of [DAEMON-AGENTS] says so.
- **Lifetimes.** The daemon outlives the client that started it, and the service of `hmz daemon
  install` starts the daemon at every login (Section 4.1). A host outlives the daemon, and only
  the user reaches it again (Section 6.4 and Section 3.9.4 of [COGANCHOR]). Programs started for a
  session end with it (Section 3.3.3).
- **Environment.** A harness inherits the daemon's environment, less the account variables of its
  harness kind that its account does not set (Section 5.1.3); a daemon started by its service takes
  the login shell's environment once as it starts (Section 4.1.5).

## 16. References

### 16.1. Normative References

- **[RFC2119]** Bradner, S., "Key words for use in RFCs to Indicate Requirement Levels", BCP 14, RFC
  2119, March 1997, <https://www.rfc-editor.org/info/rfc2119>.
- **[RFC8174]** Leiba, B., "Ambiguity of Uppercase vs Lowercase in RFC 2119 Key Words", BCP 14, RFC
  8174, May 2017, <https://www.rfc-editor.org/info/rfc8174>.
- **[CONCEPTS]** "The Humanize Protocol: Concepts", [`../concepts.md`](../concepts.md).
- **[DAEMON-AGENTS]** "The Humanize Protocol: Daemon Agents", [`agents.md`](agents.md).
- **[DAEMON-SETTINGS]** "The Humanize Protocol: Daemon Settings", [`settings.md`](settings.md).
- **[DAEMON-ENVIRONMENT]** "The Humanize Protocol: Daemon Environment", [`environment.md`](environment.md).
- **[DAEMON-FILES]** "The Humanize Protocol: Daemon Files", [`files.md`](files.md).
- **[DAEMON-NETWORK]** "The Humanize Protocol: Daemon Network", [`network.md`](network.md).
- **[COGANCHOR]** "The Humanize Protocol: `coganchor`", [`../coganchor/coganchor.md`](../coganchor/coganchor.md).
- **[DAEMON]** "The Humanize Protocol: Daemon", [`daemon.md`](daemon.md).
- **[METHODS]** "The Humanize Protocol: Daemon Methods", [`methods.md`](methods.md).
