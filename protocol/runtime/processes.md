# The Humanize Protocol: Processes

## Abstract

This document specifies the processes hmz starts as the operating system observes them: every
program hmz runs, on which machine, on what trigger, with which arguments and which environment
variables set or removed, and how long each lives.

## Status of This Document

This document is one of the documents of the Humanize Protocol, which Section 2.2.4 of [CONCEPTS] lists.
It is normative. It is cited by the tag [PROCESSES].

## Table of Contents

- [1. Introduction](#1-introduction)
- [2. Terminology](#2-terminology)
- [3. The Programs](#3-the-programs)
  - [3.1. Scope](#31-scope)
  - [3.2. The table](#32-the-table)
  - [3.3. Rules common to every program](#33-rules-common-to-every-program)
- [4. hmz's Own Processes](#4-hmzs-own-processes)
  - [4.1. The daemon](#41-the-daemon)
  - [4.2. Hosts](#42-hosts)
  - [4.3. `hmz daemon connect --stdio`](#43-hmz-daemon-connect---stdio)
  - [4.4. The service](#44-the-service)
  - [4.5. The browser](#45-the-browser)
  - [4.6. Relays a harness starts](#46-relays-a-harness-starts)
- [5. Harness Programs](#5-harness-programs)
  - [5.1. Common to every harness](#51-common-to-every-harness)
  - [5.2. Command lines](#52-command-lines)
  - [5.3. Listing what a harness runs](#53-listing-what-a-harness-runs)
  - [5.4. Signing in](#54-signing-in)
  - [5.5. The LiteLLM gateway](#55-the-litellm-gateway)
- [6. `coganchor`](#6-coganchor)
  - [6.1. Where it is](#61-where-it-is)
  - [6.2. On this machine](#62-on-this-machine)
  - [6.3. On another machine](#63-on-another-machine)
  - [6.4. Confinement programs](#64-confinement-programs)
- [7. `ssh`](#7-ssh)
- [8. `wsl.exe`](#8-wslexe)
- [9. Environment Back-ends](#9-environment-back-ends)
  - [9.1. `docker`](#91-docker)
  - [9.2. `swarm`](#92-swarm)
  - [9.3. Apple's `container`](#93-apples-container)
  - [9.4. Slurm](#94-slurm)
- [10. `git`](#10-git)
- [11. `easytier-core`](#11-easytier-core)
- [12. hmz on Another Machine](#12-hmz-on-another-machine)
- [13. Installers](#13-installers)
- [14. The Desktop Application](#14-the-desktop-application)
- [15. Security Considerations](#15-security-considerations)
- [16. References](#16-references)
  - [16.1. Normative References](#161-normative-references)

## 1. Introduction

This document specifies the child processes hmz starts: for each, the program, the machine it runs
on, the trigger, the argument vector, the environment variables hmz sets or removes, and the
process's lifetime.

The following are out of scope of this document and are specified where cited:

- What the programs say to hmz over their standard streams or sockets, which this protocol does
  not specify.
- The sockets these processes listen on and the hosts they connect to ([NETWORK]).
- The files and directories they read and write (Section 4 to Section 9 of [FILES]).
- What each harness does with a turn, its effort ladder and its accounts (Section 4 and Section 5
  of [CONCEPTS]).
- The command lines a user types ([HMZ] and the page of each command).

The key words "MUST", "MUST NOT" and "MAY" in this document are to be interpreted as described in
BCP 14 [RFC2119] [RFC8174] when, and only when, they appear in all capitals, as shown here.

The conventions for numbering and citation, and every term of the shared glossary, are those of
Section 2 of [CONCEPTS].

## 2. Terminology

**2.1** **Machine directory** (`<mdir>`), **temporary directory** (`<tmp>`), **cache directory**
and **state directory** carry the meanings of Section 7.2 of [FILES].

**2.2** **`<python>`** is the Python interpreter that runs hmz, as `sys.executable` names it.

**2.3** An **argv pattern** writes fixed words verbatim and a variable word as `<name>`; `[ … ]`
encloses words present only under the condition the clause states, and `…` stands for the words
the clause lists.

**2.4** The **login shell** of a user is `$SHELL`, `/bin/sh` where `SHELL` is unset or empty.

**2.5** The **harness machine**, the **env machine**, **mirrored session**, **target** and
**harness runtime** carry the meanings of Section 6.2 of [CONCEPTS].

## 3. The Programs

### 3.1. Scope

Section 3 lists every program hmz starts. A program this document does not name MUST NOT be started
by an hmz process, except a program a harness, a flow, an agent or a user's command starts in turn.

### 3.2. The table

**3.2.1** hmz MUST start exactly the programs of the following table, each under the conditions of
the clause the last column names:

| # | Program | Started by | Machine | Trigger | Clause |
| --- | --- | --- | --- | --- | --- |
| P1 | `<python>` running the daemon | the first client that needs a daemon | this machine | no daemon runs | 4.1 |
| P2 | `$SHELL -ilc` | the daemon of `hmz daemon serve`; the desktop application | this machine; WSL | once, as it starts | 4.1.5, 14.2 |
| P3 | `<python>` running a host | the daemon | this machine | a workspace, chat, Ai-chan conversation or `hmz exec` needs one | 4.2 |
| P4 | `/bin/sh` → login shell → `hmz daemon connect --stdio` | a client opening a `stdio:` route | this machine, an ssh host, WSL | a `stdio:` route opened | 4.3 |
| P5 | `launchctl`, `systemctl --user` | `hmz daemon install`, `hmz daemon uninstall` | this machine | the command | 4.4 |
| P6 | the browser Python's `webbrowser` opens | `hmz web` | this machine | `hmz web` without `--no-open`, on a Mac or with a display | 4.5 |
| P7 | `<python>` relaying a hook, a tool call or a command line | a harness | the harness machine | the harness calling a hook, a fake tool or a fake command line | 4.6 |
| P8 | a harness program | a host | the harness machine | a turn or a session | 5 |
| P9 | a harness's listing command | the daemon | this machine | the scan of Section 5.3 | 5.3 |
| P10 | a harness's sign-in command | the terminal interface, `hmz accounts` | this machine | making an account by a way that runs a command | 5.4 |
| P11 | `<python> -m litellm.proxy.proxy_cli` | a host | this machine | a turn under a routed account | 5.5 |
| P12 | `coganchor` | a host | this machine, a target | a confined or anchored turn; a harness runtime | 6 |
| P13 | `/usr/bin/sandbox-exec`, `bwrap` | `coganchor internal fence` | the machine holding confinement | a confined harness | 6.4 |
| P14 | `ssh` | a client; a host; `git` | this machine | a `stdio:ssh` route; an `ssh` env or target; a docker `ssh` endpoint | 7 |
| P15 | `wsl.exe` | a client; the desktop application | Windows | a `stdio:wsl` route | 8 |
| P16 | `docker`, `container`, `sbatch`, `srun`, `squeue`, `scancel` | a host | this machine | an env of those kinds | 9 |
| P17 | `git` | the daemon; the terminal interface; a host | this machine; the env machine | flowverses, flows, backups, envs | 10 |
| P18 | `easytier-core` | the daemon; a client | this machine | an `easytier:` listener or route | 11 |
| P19 | `/bin/sh` scripts, `curl` or `wget`, `uv` | a client over `ssh` | an ssh host | reaching and installing hmz there | 12 |
| P20 | `uv`, `pipx`, `<python> -m pip` | `hmz update` | this machine | the command | 13 |

### 3.3. Rules common to every program

**3.3.1** hmz MUST start every program with an argument vector, without a shell between, except
where this document names `/bin/sh`, a login shell or `$SHELL` as the program.

**3.3.2** A secret MUST NOT appear in any argument vector hmz builds: a token MUST be passed as the
name of a file only the user can read or in the environment, an account's variables in the
environment, and a secret a program reads on standard input (Section 5.5.1.4 and
Section 6.10.6 of [CONCEPTS]).

**3.3.3** Every program a host starts for a session MUST end with that session, except one whose
parent below the harness program exited before the harness did (Section 6.5.1.7 of [CONCEPTS]).

**3.3.4** A program the client started to reach a remote daemon -- `ssh`, `wsl.exe`,
`easytier-core` -- MUST be stopped once the client lets go of that daemon; the epics on that machine
MUST keep going.

## 4. hmz's Own Processes

### 4.1. The daemon

**4.1.1** A client on this machine that needs the daemon and finds none MUST start one as `<python>`
running hmz, in a new session with no controlling terminal, its standard input `/dev/null`, its
standard output and standard error appended to `<mdir>/daemon.log`, and its environment the
client's with `TMPDIR` set to the client's temporary directory; the client MUST wait at most
10 seconds for it to come up.

**4.1.2** `hmz daemon serve` and the service of Section 4.4 MUST run the daemon in their own
process, in the foreground.

**4.1.3** The daemon MUST ignore `SIGHUP`, MUST exit on `SIGTERM`, and MUST exit once it has held
no host and no session for 2 seconds, or 60 seconds after it started where no host was ever started
and no session opened, except where it has a listener or was started by `hmz daemon serve`.

**4.1.4** There MUST be at most one daemon per machine, user and temporary directory; two clients
racing to start one MUST end with one.

**4.1.5** A daemon `hmz daemon serve` starts MUST, once as it starts, run the login shell as
`<shell> -ilc <script>` to read the environment that shell gives, MUST keep its own where the shell
does not answer within 5 seconds, and MUST append to `PATH` each of `~/.local/bin`,
`$UV_TOOL_BIN_DIR`, `/opt/homebrew/bin`, `/usr/local/bin`, `/usr/bin` and `/bin` that it lacks; any
other daemon MUST keep the environment it was started with.

**4.1.6** Installing another release of hmz MUST NOT stop a running daemon.

### 4.2. Hosts

**4.2.1** The daemon MUST start each host as `<python>` running hmz, one process per host, whose
current directory is its workspace and whose environment is the daemon's, with
`HUMANIZE_AICHAN_LINK` added for an Ai-chan host alone.

**4.2.2** A host MUST ignore `SIGINT`; `SIGTERM` to a host MUST close that host alone.

**4.2.3** A host MUST exit once no interface is connected to it and no epic is going, starting,
stopping or waiting for an interface on it, provided an interface has connected to it at least
once or 60 seconds have passed since it started; it MUST exit at most 15 seconds after it is
closed, and when the daemon exits.

### 4.3. `hmz daemon connect --stdio`

**4.3.1** For `stdio:local`, a client MUST run:

```text
/bin/sh -c 'exec "${SHELL:-/bin/sh}" -lc <q>'
```

where `<q>` runs `/bin/sh -c`, which adds `$HOME/.local/bin` behind `PATH` where `PATH` lacks it and
then runs `exec hmz daemon connect --stdio`, the carrier handed to it as descriptors 3 and 4 and
what the login shell's profile prints sent to standard error.

**4.3.2** For `stdio:ssh` and `stdio:wsl`, the command run there MUST be the same, but that it puts
`$HOME/.local/bin` in front of `PATH`; over `stdio:ssh` it MUST be the one remote command of the
`ssh` of Section 7.1, and over `stdio:wsl` the words after `wsl.exe [-d <distro>] --exec` (Section
8.1).

**4.3.3** `hmz daemon connect --stdio` MUST start the daemon of its machine where none runs, as
Section 4.1.1 states.

### 4.4. The service

**4.4.1** On macOS, `hmz daemon install` MUST write `~/Library/LaunchAgents/ai.humanfia.hmz.daemon.plist`,
a launchd agent of label `ai.humanfia.hmz.daemon` whose `ProgramArguments` are `<hmz>`, `daemon`
and `serve`, with `RunAtLoad` and `KeepAlive` true, `<hmz>` the absolute path of the hmz that ran
the command, and MUST run `launchctl bootstrap gui/<uid> <plist>`; `hmz daemon uninstall` MUST run
`launchctl bootout gui/<uid>/ai.humanfia.hmz.daemon` and remove the file.

**4.4.2** On Linux, `hmz daemon install` MUST write `<config>/systemd/user/hmz-daemon.service`,
holding:

```ini
[Unit]
Description=hmz daemon

[Service]
ExecStart="<hmz>" daemon serve
Restart=always

[Install]
WantedBy=default.target
```

and MUST run `systemctl --user daemon-reload` and `systemctl --user enable --now
hmz-daemon.service`; `hmz daemon uninstall` MUST run `systemctl --user disable --now
hmz-daemon.service`, remove the file and run `systemctl --user daemon-reload`. `<config>` MUST be
the `XDG_CONFIG_HOME` that `systemctl --user show-environment` prints where it is an absolute path,
and `~/.config` otherwise or where that command fails.

**4.4.3** On any other system both commands MUST start nothing and fail (Section 3.3.2 of
[HMZ-DAEMON]).

### 4.5. The browser

**4.5.1** Unless `--no-open` is given, and only on a Mac or where `DISPLAY` or `WAYLAND_DISPLAY` is
set, `hmz web` MUST open the browser Python's `webbrowser` module chooses, on the file
`<mdir>/web-<port>.html`, readable only by the user, which forwards the browser to the address; the
key MUST NOT be on the browser's command line.

### 4.6. Relays a harness starts

**4.6.1** A harness that calls a hook, a fake tool or a fake command line MUST be given, as the
command to run, `<python>` running hmz with the Unix-domain socket of Section 3.9.3 of [NETWORK] to
reach; that process MUST read only its standard input and that socket, and MUST exit once the call
is answered or either end closes.

## 5. Harness Programs

### 5.1. Common to every harness

**5.1.1** A host MUST find a harness's program on the `PATH` of the harness machine, else in
`~/.local/bin`, `/usr/local/bin`, `/opt/homebrew/bin`, `/usr/bin` and `/bin`, in that order (Section
4.3.2 of [CONCEPTS]); under harness location env, on the `PATH` of the login hmz reaches that machine as.

**5.1.2** A host MUST build the argument vector of a harness as Section 5.2 states, MUST append the
account's arguments (Section 5.6.1.3 of [CONCEPTS]) and, under a routed account, the gateway's, and
MUST then wrap it, outermost first:

1. in `coganchor internal fence --policy=<json> --sandbox=<backend> --`, where the agent is
   confined on this machine outside `coganchor anchor` (Section 6.2.2);
2. in `coganchor internal cred --map=<from>=<to>… --keep=<from>=<to>… --`, where a credential or
   session path is answered from another (Section 6.2.3);
3. in `coganchor cog …`, where the session is mirrored or the harness location is not local
   (Section 6.2.4).

**5.1.3** A harness MUST run with the host's environment, from which hmz MUST remove every account
variable of its harness kind that the account does not set (Section 5.6.1.2 of [CONCEPTS]), and to which
hmz MUST add:

- the account's variables (Section 5.6.1.1 of [CONCEPTS]);
- where it runs with a virtual config home, its home variable pointing at a directory
  `/tmp/hmz-home-<random>`: `CLAUDE_CONFIG_DIR` and `CLAUDE_SECURESTORAGE_CONFIG_DIR` for `claude`,
  `CODEX_HOME` for `codex`, `CURSOR_CONFIG_DIR` for `cursor-agent`, `DSH_HOME` for `dsh`,
  `GROK_HOME` for `grok`, `KIMI_CODE_HOME` for `kimi`, `PI_CODING_AGENT_DIR` for `pi`,
  `QWEN_HOME` for `qwen` and `XDG_DATA_HOME` for the others;
- under env location standalone and harness location local or env, `HUMANIZE`, `HUMANIZE_TARGET`
  and `HUMANIZE_WORKSPACE` (Section 6.5.5.1 of [CONCEPTS]);
- under a routed account, the harness's own base-URL variable naming the gateway, the gateway's
  key, and `127.0.0.1,localhost` appended to `NO_PROXY` and `no_proxy`;
- `COGANCHOR_BINARIES`, naming the directory of Section 6.1.1.

**5.1.4** Where `coganchor internal fence` cuts the network, it MUST set on the harness
`HTTPS_PROXY`, `HTTP_PROXY`, `ALL_PROXY`, `https_proxy`, `http_proxy` and `all_proxy` to
`http://127.0.0.1:<port>`, the proxy of Section 3.9.4 of [NETWORK], `NO_PROXY` and `no_proxy` to the
empty string, and `NODE_USE_ENV_PROXY` to `1`; under every confinement it MUST set `TMPDIR`, `TMP`
and `TEMP` to the agent's own temporary directory, and, where the grant does not let the agent write
them, `XDG_CACHE_HOME`, `UV_CACHE_DIR`, `npm_config_cache`, `PIP_CACHE_DIR` and `GOCACHE` under it.

**5.1.5** Where a Node harness (`mimo`, `pi`, `qwen`) runs on this machine with a pre-tool-use
hook outside `coganchor anchor`, hmz MUST append its preload to `NODE_OPTIONS` and set `HMZ_PRELOAD_AT` to the
socket of Section 3.9.3 of [NETWORK].

**5.1.6** A harness MUST NOT be started with a model, an effort, a mode or a tool list other than
Section 4.4 and Section 4.6.2 of [CONCEPTS] give for the agent.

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
| `litellm` | none | — | no program: hmz calls the model itself ([NETWORK]) |
| an ACP harness | the command the user added | long-lived | that command, verbatim |

**5.2.2** The variables hmz MUST set besides those of Section 5.1 are:

| Kind | Variables |
| --- | --- |
| `claude` | `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1`, `CLAUDE_CODE_NO_MODEL_FALLBACK=1`; under a gateway `ANTHROPIC_BASE_URL`, and `ANTHROPIC_DEFAULT_HAIKU_MODEL`, `ANTHROPIC_DEFAULT_SONNET_MODEL`, `ANTHROPIC_DEFAULT_OPUS_MODEL` and `ANTHROPIC_SMALL_FAST_MODEL` set to the model |
| `codex` | under a gateway `CODEX_PROVIDER_URL` |
| `opencode` | `OPENCODE_PERMISSION=<json>`; `OPENCODE_CONFIG_CONTENT=<json>` where tools or skills are given; under a gateway `OPENCODE_GATEWAY_URL` and `OPENCODE_GATEWAY_MODEL` |
| `mimo` | `MIMOCODE_PERMISSION`, `MIMOCODE_CONFIG_CONTENT`; `MIMOCODE_DISABLE_CLAUDE_CODE=1` where confinement withholds `~/.claude.json`; under a gateway `MIMO_GATEWAY_MODEL` |
| `pi` | `NODE_COMPILE_CACHE` where unset, `HMZ_PI_TOOLS=<json>` where tools are given; under a gateway `PI_GATEWAY_MODEL` |
| `qwen` | `NODE_COMPILE_CACHE` where unset |
| `agy` | under a gateway `AGY_LLM_GATEWAY_MODELS` |
| `mcode` | for `mcode provider add` alone, `MCODE_PROVIDER_API_KEY` |
| `dsh` | `DSH_PERMISSION_MODE=danger-full-access`, `DSH_HOME`, `DEEPSEEK_API_KEY` and `DEEPSEEK_BASE_URL` where the account gives them, `DSH_GATEWAY_API` under a gateway, `PKG_NATIVE_CACHE_PATH` under confinement |
| `cursor-agent`, `kimi`, `omp`, `grok`, an ACP harness | none |

**5.2.3** Under a gateway account, `mcode` MUST be preceded by `mcode provider add --name <name>
--base-url <url> --api-format <format> --model <model> --api-key-env MCODE_PROVIDER_API_KEY`, the
key in that variable alone.

**5.2.4** An ACP harness MUST be the command the user added under `clis` (Section 8 of [SETTINGS]),
and the commands it asks hmz to run in a terminal MUST be started by the host with the host's
environment and the variables that request names.

**5.2.5** A turn under harness location env MUST run the same argument vector on the env machine,
carried there as Section 6.3 states, the account's variables in its environment.

### 5.3. Listing what a harness runs

**5.3.1** The daemon MUST, as it starts, ask each installed harness what it runs where it was never
asked or was asked more than 7 days ago, one harness at a time, as each account it runs as, apart
from serving; `HUMANIZE_SCAN` set to `off`, `0`, `no`, `none` or the empty string MUST stop it.

**5.3.2** The listing command of each harness MUST be: `claude` an initializing `claude -p
--input-format stream-json --output-format stream-json --verbose …`; `codex debug models`; `kimi
provider list --json`; `pi --list-models`; `omp models --json`; `agy models`; `grok models`;
`cursor-agent --list-models`; `mcode provider list --json`; `opencode models` and `mimo models`.
`dsh`, `qwen`, `litellm` and an ACP harness MUST be asked by no command.

### 5.4. Signing in

**5.4.1** A way in that runs a command MUST run, on the user's terminal, with the account's
credential files in place of the harness's own, exactly the command Section 5.5.2 of [CONCEPTS] names
for it: `claude auth login [--console]`; `agy`; `codex login [--device-auth]`, a key or token given
on standard input; `cursor-agent login`; `grok login [--device-auth]`; `kimi login`; `mcode login`,
`mcode provider set-minimax-key`, `mcode provider add`; `mimo auth login`; `opencode auth login`;
`pi`.

### 5.5. The LiteLLM gateway

**5.5.1** For an agent under a routed account, a host MUST start, on this machine, one gateway per
agent as:

```text
<python> -m litellm.proxy.proxy_cli --config <tmp>/hmz-gateway-<random>/config.yaml --host 127.0.0.1 --port 0
```

the configuration file of mode `0600` holding its key and the account's credentials, its
environment the host's with `LITELLM_LOCAL_MODEL_COST_MAP=True` added and `DATABASE_URL`,
`LITELLM_MASTER_KEY` and `CONFIG_FILE_PATH` removed.

**5.5.2** The gateway, and every process it starts, MUST be stopped when the agent stops, and its
directory removed (Section 4.13.2 of [CONCEPTS]).

## 6. `coganchor`

### 6.1. Where it is

**6.1.1** The `coganchor` hmz runs on this machine MUST be the build its installed package carries
at `bin/<os>-<arch>/coganchor` beside the package `hmz.coganchor`, `<os>-<arch>` one of
`linux-x86_64`, `linux-aarch64`, `darwin-x86_64` and `darwin-aarch64`, or the existing file
`HUMANIZE_COGANCHOR` names (Section 7.5 of [FILES]).

**6.1.2** `coganchor --version` MUST write `coganchor <version>` and exit 0, `<version>` the version
of hmz it was built with.

### 6.2. On this machine

**6.2.1** hmz MUST start `coganchor` on this machine in exactly the following forms:

| Form | When |
| --- | --- |
| `coganchor internal fence --policy=<json> --sandbox=<backend> -- <program> <args>…` | a confined harness (Section 6.2.2) |
| `coganchor internal cred --map=<from>=<to>… --keep=<from>=<to>… -- <program> <args>…` | credential or session paths answered elsewhere (Section 6.2.3) |
| `coganchor cog <options>… <program> <args>…` | a mirrored session, or a harness location not local (Section 6.2.4) |
| `coganchor anchor --stdio --export <path>…` | a target on this machine |
| `coganchor broker --listen 0.0.0.0:<port>` | a harness runtime (Section 3.10.2 of [NETWORK]) |

**6.2.2** `--policy` MUST hold the grant's paths and hosts, and `--sandbox` the `sandbox.backend` of
this machine (Section 5.11 of [SETTINGS]); it MUST then run the program confined as Section 4.6.4 of
[CONCEPTS] states, applying Landlock to itself on Linux, or starting a program of Section 6.4.

**6.2.3** `coganchor internal cred` MUST run the program with every access to `<from>` answered
from `<to>`, by tracing it.

**6.2.4** `coganchor cog` MUST be given its token, where it has one, as `--token-file <file>`, a
file only the user can read, and never as `--token`.

### 6.3. On another machine

**6.3.1** Before running `coganchor` on a target other than this machine, hmz MUST run `uname -sm`
there and copy the build for what it answers, through standard input of a `/bin/sh` script there, to
`${XDG_CACHE_HOME:-$HOME/.cache}/humanize/coganchor-<digest16>` with mode `0700`, or, in a
container, to `/tmp/humanize/coganchor-<digest16>` (`/tmp/humanize-<user>/` where the target names a
user), as Section 9.5 of [FILES] states; a target with no build MUST fail the session.

**6.3.2** hmz MUST then run there:

```text
/bin/sh -c '<checks>; touch -c -h "<program>"; exec "<program>" "$@"' coganchor anchor (--stdio | --peer <ticket>@<host>:<port>) --export <path>…
```

`<checks>` making each directory the session needs, refusing one that is a link or owned by
another user, setting its mode to `0700`, and exporting the variables the session names; over `ssh` this argument vector MUST be quoted into one remote command beginning
`exec`, and over `docker exec`, `container exec` and `srun` passed word for word (Section 7 and
Section 9).

**6.3.3** A Slurm job reached over `tcp` MUST run `<program> anchor --listen 0.0.0.0:0 --export
<workspace> --export <derived>`, its token in `HUMANIZE_TOKEN` of the job's script and on no
command line.

### 6.4. Confinement programs

**6.4.1** On macOS, `coganchor internal fence` MUST run the program as `/usr/bin/sandbox-exec
-D<NAME>=<path>… -p <profile> -- <program> <args>…`, and MUST refuse the session where
`sandbox-exec` cannot apply a profile.

**6.4.2** On Linux under bubblewrap, it MUST find `bwrap` on `PATH`, else at `/usr/bin/bwrap`,
`/usr/local/bin/bwrap` or `/bin/bwrap`, MUST ask once whether it starts by running `bwrap --ro-bind
/ / --die-with-parent [--unshare-net] -- <bwrap> --version`, and MUST run the program as `bwrap
--die-with-parent --info-fd <fd> <mounts>… [--unshare-net] -- <program> <args>…`, the mounts those of
Section 4.6.4.18 of [CONCEPTS]; with `--unshare-net`, the program it starts inside MUST be `coganchor
internal fence --relay <dir> -- <program> <args>…`.

**6.4.3** On Linux under Landlock, it MUST start no further program.

## 7. `ssh`

**7.1** For a `stdio:ssh` route, a client MUST run `ssh`, the system's, as:

```text
ssh <route options>… -T -o BatchMode=no -o ServerAliveInterval=30 [<sharing>] [-p <port>] [<user>@]<host> 'exec …'
```

where `<route options>` are, first, `-o BatchMode=yes -o ConnectTimeout=30`, then the route's
identity file, proxy jump and options as `-o IdentityFile=…`, `-o ProxyJump=…` and `-o
<Keyword>=<value>` in the order given; `ssh` keeping the first value it is given for each option,
batch mode holds. The remote command MUST be the one of Section 4.3.2.

**7.2** For probing a host and installing hmz there (Section 12), `ssh` MUST be run as Section 7.1
states, but with `-o ConnectTimeout=20` in place of `-o ConnectTimeout=30`.

**7.3** For an `ssh` env, target or harness runtime, a host MUST run:

```text
ssh <target options>… -T -o BatchMode=no -o ServerAliveInterval=30 [<sharing>] [-p <port>] <destination> '<command>'
```

`<target options>` being the runtime's fields and the target's `KEYWORD=VALUE` options as `-o
KEYWORD=VALUE`, and `F` as `-F VALUE`, in the order written, ahead of hmz's own.

**7.4** `<sharing>` MUST be `-o ControlMaster=auto -o ControlPersist=120 -o
ControlPath=<dir>/humanize-ssh-<uid>/%C[-<8 hex digits>]`, the suffix a digest of the target's own
options, unless `HUMANIZE_SSH_REUSE` turns it off (Section 3.11 of [NETWORK]).

**7.5** A destination starting with `-`, or holding a space, a tab, a line feed, a carriage return
or a NUL, MUST NOT be passed to `ssh`.

**7.6** hmz MUST NOT read or print an identity file, and MUST answer no prompt of `ssh`.

## 8. `wsl.exe`

**8.1** For a `stdio:wsl[:<distro>]` route, a client on Windows MUST run `wsl.exe [-d <distro>]
--exec /bin/sh -c 'exec "${SHELL:-/bin/sh}" -lc …'`, the command of Section 4.3.2.

**8.2** The desktop application on Windows MUST run every program in WSL as `wsl.exe [-d <distro>]
--cd ~ --exec [/usr/bin/env -i <NAME>=<value>…] <program> <args>…`, with no window, the environment
given whole where one is given (Section 14).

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
with `docker rm --force <name>` when the env closes (Section 7.7 of [CONCEPTS]).

**9.1.3** Every command in a container MUST be run as `docker exec -i [-u <uid>[:<gid>]] [-e
<NAME>=<value>]… <container> [<wrapper words>…] <argv>…`.

### 9.2. `swarm`

**9.2.1** A `swarm` env MUST create its service with `docker service create --detach --quiet
--replicas 1 --restart-condition none --name <name> --label <key>=<value>… --user <user> --workdir
<workdir> --env <NAME>=<value>… --mount type=bind,source=<workdir>,target=<workdir> [--cap-add
SYS_PTRACE] <run args>… <resources>… <image> /bin/sh -c 'exec sleep 2147483647'`, and MUST remove
it with `docker service rm <name>` (Section 7.8 of [CONCEPTS]).

### 9.3. Apple's `container`

**9.3.1** An `apple-container` env MUST start its container with `container run --detach --progress
none --cidfile <file> --name <name> --label <key>=<value>… --user <uid>:<gid> --workdir <workdir>
<mounts>… <run args>… [--cpus <n>] [--memory <size>] <image> /bin/sh -c 'exec sleep 2147483647'`,
MUST run each command as `container exec -i <container> <argv>…`, and MUST delete the container
when the env closes (Section 7.9 of [CONCEPTS]).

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
configuration and credentials (Section 4.4 of [NETWORK]).

**10.2** Installing a flow MUST run `git clone --quiet --no-checkout <url> <dir>` and the `git`
commands that check out the revision the index names.

**10.3** A backup MUST run `git init -q`, `git config remote.origin.url <url>`, `git fetch -q
--prune origin`, `git checkout -q -f -B <branch> origin/<branch>`, `git add -A -- <path>`, `git
commit -q -m 'Back up epic <name> (<why>)'` and `git push -q origin HEAD:refs/heads/<branch>`, in
a directory of its own, each with `GIT_TERMINAL_PROMPT=0`, and with `GIT_SSH_COMMAND=ssh -o
BatchMode=yes -o ConnectTimeout=20` where neither `GIT_SSH_COMMAND` nor `GIT_SSH` is set, each given
up after 120 seconds; where `git` has no author identity it MUST set `user.name` `hmz` and
`user.email` `hmz@localhost` in that directory alone.

**10.4** On an env machine, hmz MUST run `git` through `/bin/sh -c` scripts with
`GIT_OPTIONAL_LOCKS=0`, `GIT_PAGER=cat`, `GIT_TERMINAL_PROMPT=0` and `GIT_EDITOR=:`, and, for
commits it makes of an env, `GIT_AUTHOR_NAME=humanize`, `GIT_AUTHOR_EMAIL=humanize@localhost`,
`GIT_COMMITTER_NAME=humanize` and `GIT_COMMITTER_EMAIL=humanize@localhost`.

## 11. `easytier-core`

**11.1** hmz MUST run the `easytier-core` of the release it downloads (Section 4.7.1 of [NETWORK]),
or the existing binary `HUMANIZE_EASYTIER` names, as:

```text
easytier-core --network-name <name> --no-tun true --private-mode true --listeners tcp://0.0.0.0:0 udp://0.0.0.0:0 <side>… --peers <node>…
```

`<side>` being `--ipv4 10.144.144.1 --tcp-whitelist 41817 --udp-whitelist 0` beside a daemon, and
`--dhcp true --tcp-whitelist 0 --udp-whitelist 0 --port-forward
tcp://127.0.0.1:<local>/10.144.144.1:41817` beside a client.

**11.2** Its environment MUST be hmz's with every variable whose name begins with `ET_` removed and
`ET_NETWORK_SECRET` set to the derived secret of Section 3.5.5 of [NETWORK]; the user's secret MUST
NOT reach it, and neither secret MUST be on its command line.

**11.3** Its standard input MUST be `/dev/null`; it MUST run without root.

## 12. hmz on Another Machine

**12.1** Before opening a `stdio:ssh` route, a client MUST run over the `ssh` of Section 7.2 a
`/bin/sh` script, with `$HOME/.local/bin` and `$HOME/.cargo/bin` in front of `PATH`, that prints
the version `hmz --version` says, whether `hmz daemon connect --help` succeeds, and whether the
process `daemon.json` names in `humanize-<uid>` under `$TMPDIR`, `$TEMP`, `$TMP`, the Darwin user
temporary directory, `/tmp` or `/var/tmp` runs; it MUST be given up after 60 seconds.

**12.2** Where the probe finds no hmz there, or one of another release, and the user has said yes
to `hmz is not installed on <name>. Install it?` where none was there, the client MUST run there,
given up after 900 seconds:

```sh
export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"; export UV_NO_MODIFY_PATH=1;
if ! command -v uv >/dev/null 2>&1; then
  if command -v curl >/dev/null 2>&1; then curl -LsSf https://astral.sh/uv/0.12.24/install.sh | sh
  else wget -qO- https://astral.sh/uv/0.12.24/install.sh | sh; fi
fi
uv tool install --force --python '>=3.12' '<wanted>'
```

`<wanted>` being `hmz==<version>` of the client's release, or `hmz` for a development build, which
then removes it again with `uv tool uninstall hmz` where it has no `hmz daemon connect`.

**12.3** The client MUST NOT run that install while the probe says the daemon there runs or cannot
tell, MUST change no shell profile there, and MUST install nothing on the machine of any other
route.

## 13. Installers

**13.1** `hmz update` MUST run, letting it write to its own standard streams, exactly one of
`uv tool upgrade hmz`, `pipx upgrade hmz`, `<python> -m pip install --upgrade hmz[<extras>]` and
`uv pip install --python <python> --upgrade hmz[<extras>]`, as Section 3.1 of [HMZ-UPDATE] chooses.

## 14. The Desktop Application

**14.1** The desktop application MUST start every process with the signals interrupt, terminate and
hangup at their defaults (Section 3.5.8 of [DESKTOP]).

**14.2** It MUST read the login shell's environment once per launch with `$SHELL -ilc <script>`
(`/bin/zsh` where `SHELL` is unset), on Windows through `wsl.exe` running `/bin/sh -c 'exec
"${SHELL:-/bin/sh}" -ilc "$0"'`, keeping its own where the shell does not answer within 5 seconds.

**14.3** On macOS, it MUST reach Local by running the login shell as `<shell> -lc 'exec /bin/sh -c
<q>'`, from the user's home and with the environment of Section 14.2 alone, `<q>` adding
`$HOME/.local/bin` behind `PATH` and running `exec "${HUMANIZE_HMZ:-hmz}" daemon connect --stdio`.

**14.4** On Windows, it MUST reach Local through `wsl.exe` as Section 8 states, running `"${HUMANIZE_HMZ:-hmz}"
daemon connect --stdio` through WSL's login shell with `$HOME/.local/bin` in front of `PATH`.

**14.5** On Windows, it MUST install hmz in WSL by running there `uv tool install --force --python
'>=3.12' --refresh-package hmz hmz[<extras>]==<version>`, in `$HOME`, `uv` being WSL's or the one it
downloads and checks (Section 4.15.2 of [NETWORK]) into `~/.local/bin/uv` with mode `0755`
(Section 4.6 of [DESKTOP]); it MUST start no installer on macOS, for a development build, or where
`HUMANIZE_HMZ` is set.

**14.6** For a `stdio:ssh` route it MUST run `ssh -T -o BatchMode=yes [-p <port>] [-i <identity>]
[-J <jump>] [-o <option>]… -o ConnectTimeout=20 -- [<user>@]<host> <script>`, through `wsl.exe` on
Windows, and for an `easytier:` route the `easytier-core` of Section 11.

**14.7** On Windows, it MUST install an update of itself by running the installer it downloaded,
asking the user nothing (Section 3.11.12 of [DESKTOP]).

## 15. Security Considerations

This section states no requirement of its own. It names the properties stated elsewhere in this
document on which the security of a user's machine and work depends.

- **Command lines.** Any user of a machine can read the command lines of its processes; no secret
  is placed on one: tokens go by file or environment, account variables by environment, the
  EasyTier secret by environment in a derived form, a Slurm token by the job's standard input
  (Section 3.3.2, Section 6.2.4, Section 9.4.1 and Section 11.2). A confinement policy and a
  harness's settings are on command lines, and hold no secret.
- **Who runs what.** Every program runs as the user who runs hmz; hmz needs no root on this
  machine, on an ssh host, for EasyTier or for confinement (Section 6.4 and Section 11.3).
- **Unattended remote programs.** `ssh` runs in batch mode and answers no prompt (Section 7); hmz is
  installed on an ssh host only after the user says yes, with a `uv` installer fetched at a pinned
  version (Section 12.2).
- **Confinement.** A confined harness and every program it starts run inside `coganchor internal
  fence`, under Landlock, bubblewrap or Seatbelt (Section 6.2 and Section 6.4); a harness's own
  sandbox is not relied on but where Section 4.6.4.19 of [CONCEPTS] says so.
- **Lifetimes.** The daemon and its hosts outlive the terminal that started them, and the service
  of `hmz daemon install` starts the daemon at every login until `hmz daemon uninstall` (Section 4.1
  and Section 4.4). Programs started for a session end with it (Section 3.3.3).
- **Environment.** A harness inherits the host's environment, and so the daemon's, less the account
  variables of its harness kind that its account does not set (Section 5.1.3); a daemon started by its service takes the login
  shell's environment once as it starts (Section 4.1.5).

## 16. References

### 16.1. Normative References

- **[RFC2119]** Bradner, S., "Key words for use in RFCs to Indicate Requirement Levels", BCP 14, RFC
  2119, March 1997, <https://www.rfc-editor.org/info/rfc2119>.
- **[RFC8174]** Leiba, B., "Ambiguity of Uppercase vs Lowercase in RFC 2119 Key Words", BCP 14, RFC
  8174, May 2017, <https://www.rfc-editor.org/info/rfc8174>.
- **[CONCEPTS]** "The Humanize Protocol: Core Concepts and Functional Behaviour", [`concepts.md`](../concepts.md).
- **[HMZ]** "The Humanize Protocol: the program `hmz`", [`../cli/hmz.1.md`](../cli/hmz.1.md).
- **[HMZ-DAEMON]** "The Humanize Protocol: the command `hmz daemon`",
  [`../cli/hmz-daemon.1.md`](../cli/hmz-daemon.1.md).
- **[HMZ-UPDATE]** "The Humanize Protocol: the command `hmz update`",
  [`../cli/hmz-update.1.md`](../cli/hmz-update.1.md).
- **[DESKTOP]** "The Humanize Protocol: Desktop Application", [`desktop/desktop.md`](../desktop/desktop.md).
- **[SETTINGS]** "The Humanize Protocol: Settings", [`settings.md`](settings.md).
- **[FILES]** "The Humanize Protocol: Files", [`files.md`](files.md).
- **[NETWORK]** "The Humanize Protocol: Network", [`network.md`](network.md).
