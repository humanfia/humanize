# The Humanize Protocol: Daemon Environment

## Abstract

This document specifies the environment variables of the daemon of hmz as the processes on the
machines it runs on observe them: every variable the daemon reads, with its grammar, its default
and its effect, and every variable the daemon sets on, or removes from, the programs it starts.

## Status of This Document

This document is one of the documents of the Humanize Protocol, which the README of the protocol
lists. It is normative. It is cited by the tag [DAEMON-ENVIRONMENT].

## Table of Contents

- [1. Introduction](#1-introduction)
- [2. Terminology](#2-terminology)
- [3. Variables the Daemon Reads](#3-variables-the-daemon-reads)
  - [3.1. Reading](#31-reading)
  - [3.2. The variables](#32-the-variables)
  - [3.3. hmz's own variables](#33-hmzs-own-variables)
  - [3.4. Directories](#34-directories)
  - [3.5. Programs and the login shell](#35-programs-and-the-login-shell)
  - [3.6. Machines, environments and proxies](#36-machines-environments-and-proxies)
  - [3.7. Harnesses](#37-harnesses)
- [4. Variables the Daemon Sets on the Programs It Starts](#4-variables-the-daemon-sets-on-the-programs-it-starts)
  - [4.1. Inheritance](#41-inheritance)
  - [4.2. The variables](#42-the-variables)
  - [4.3. Values the daemon hands to the programs it starts](#43-values-the-daemon-hands-to-the-programs-it-starts)
- [5. Security Considerations](#5-security-considerations)
- [6. References](#6-references)
  - [6.1. Normative References](#61-normative-references)

## 1. Introduction

This document specifies the environment variables the daemon reads and the environment variables
the daemon sets on the programs it starts, as the operating system shows them to each process.

The following are out of scope of this document and are specified where cited:

- The programs the daemon starts, their argument vectors and when it starts them
  ([DAEMON-PROCESSES]).
- The settings file, which holds what a user configures ([DAEMON-SETTINGS]).
- The files and directories a variable locates ([DAEMON-FILES]).
- The connections a variable turns on, off or elsewhere ([DAEMON-NETWORK]).
- The variables `coganchor` and its controller read on their own account ([COGANCHOR] and
  [COGANCHOR-CONTROLLER]), and those a client of the
  daemon reads, which each client's own documents state.

The key words "MUST", "MUST NOT" and "MAY" in this document are to be interpreted as described in
BCP 14 [RFC2119] [RFC8174] when, and only when, they appear in all capitals, as shown here.

The conventions for numbering and citation are those of the README of the protocol, and every term
of the shared glossary is that of [CONCEPTS].

## 2. Terminology

**2.1** A variable is **set** and **unset**, and a value is a **switch value**, as Section 2.1 and
Section 15.2 of [CONCEPTS] define them.

**2.2** The **daemon** is the daemon of hmz on a machine (Section 2.2 of [CONCEPTS]), together with
every process of hmz it starts to hold workspaces, epics, chats and Ai-chan conversations; this
protocol does not tell those processes apart. A **client** is any process that reaches the daemon
over one of the carriers of [RPC].

**2.3** **This machine**, **harness machine** and **env machine** carry the meanings of Section 3 of the README.

## 3. Variables the Daemon Reads

### 3.1. Reading

**3.1.1** A variable set to the empty string MUST be treated as unset unless Section 3 says
otherwise.

**3.1.2** A variable Section 3 does not name MUST NOT change what the daemon does, but where it is a
variable of a program the daemon starts, which that program reads on its own account.

### 3.2. The variables

**3.2.1** The daemon MUST read exactly the variables of the following table, each as the clause the
last column names states:

| Variable | Type and grammar | Default | Effect | Clause |
| --- | --- | --- | --- | --- |
| `HUMANIZE_HOME` | a path | `~/.hmz` alone | read alone as where a release up to 0.3.0 kept its home, on this machine and on an `ssh` or Slurm target | 3.3.2 |
| `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_STATE_HOME`, `XDG_CACHE_HOME` | an absolute path | `~/.config`, `~/.local/share`, `~/.local/state`, `~/.cache` | where the home is | 3.4.1 |
| `XDG_RUNTIME_DIR` | an absolute path | `<tmp>` | where the machine directory and ssh control sockets are | 3.4.2 |
| `TMPDIR`, `TEMP`, `TMP` | a path | `/tmp`, `/var/tmp`, `/usr/tmp` | the temporary directory, and the machine directory where `XDG_RUNTIME_DIR` does not place it | 3.4.3 |
| `HOME` | a path | the user's home of the password database | the user's home | 3.4.4 |
| `PATH` | a list of directories | `/bin:/usr/bin` | where programs are found | 3.5.1 |
| `SHELL` | a path | `/bin/sh` | the login shell | 3.5.2 |
| `UV_TOOL_BIN_DIR` | a directory | unset | added to `PATH` | 3.5.3 |
| `CUDA_VISIBLE_DEVICES` | a list of GPU indexes | every GPU | the GPUs an env reports | 3.6.1 |
| `WSL_DISTRO_NAME` | a distribution's name | unset | this machine is a WSL distribution | 3.6.2 |
| `DOCKER_HOST` | a docker endpoint | unset | the docker daemon of the `local` endpoint | 3.6.3 |
| `GIT_SSH_COMMAND`, `GIT_SSH` | a command | unset | how `git` reaches a backup target by ssh | 3.6.4 |
| `NO_PROXY`, `no_proxy` | a list of hosts | unset | extended for a harness under a routed account | 3.6.5 |
| a harness's home variables | a path | `HOME` and the harness's own default | where the user's own harness home is | 3.7.1 |
| a harness's configuration variables | as the harness reads them | the harness's own | what the daemon reads of the harness's files and endpoints | 3.7.2 |
| account variables | text | unset | the credentials of a `litellm` turn | 3.7.3 |
| `USER`, `LOGNAME`, `PROGRAMDATA` | text; a path | unset; `C:\ProgramData` | where a harness's managed settings are | 3.7.4 |

### 3.3. hmz's own variables

**3.3.1** The daemon MUST NOT read a variable of its own but `HUMANIZE_HOME`: what a user sets for
the daemon is a key of the settings file (Section 5 of [DAEMON-SETTINGS]), and what the daemon
hands a program it starts is on that program's command line or on a descriptor it inherits (Section
4.3), save the variables of Section 4.2.

**3.3.2** `HUMANIZE_HOME` MUST be read only as the home in which a release up to 0.3.0 kept what
it kept. On this machine, where it is set and not empty, a relative value taken from the directory
hmz is run in, it MUST name a former home, which is emptied into the home before `$HOME/.hmz`
(Section 4.4 of [DAEMON-FILES]). On an `ssh` or Slurm target, `HUMANIZE_HOME` of that target, a
relative value taken under `HOME` and `.hmz` where it is unset, MUST be read as the home in which
such a release kept `envs/`, by the script that Section 9.3.2 of [DAEMON-FILES] states.

### 3.4. Directories

**3.4.1** `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_STATE_HOME` and `XDG_CACHE_HOME` MUST locate the
home as Section 4.2.1 of [DAEMON-FILES] states; a value that is not an absolute path MUST be
treated as unset.

**3.4.2** `XDG_RUNTIME_DIR` MUST locate the machine directory as Section 7.2.2 of [DAEMON-FILES]
states, and the directory of ssh control sockets as Section 3.11 of [DAEMON-NETWORK] states.

**3.4.3** The first of `TMPDIR`, `TEMP` and `TMP` that names a directory the user can write in, else
the first of `/tmp`, `/var/tmp` and `/usr/tmp` that is one, MUST be the temporary directory `<tmp>`
(Section 7.2.1 of [DAEMON-FILES]), which holds the process-private temporary directories and, where
`XDG_RUNTIME_DIR` does not place it, the machine directory.

**3.4.4** `HOME` MUST name the user's home directory; where it is unset, the daemon MUST take the
home the system's password database gives.

### 3.5. Programs and the login shell

**3.5.1** `PATH` MUST be searched for every program the daemon starts by name (Section 5.1.1 of
[DAEMON-PROCESSES]).

**3.5.2** `SHELL` MUST name the login shell (Section 2.4 of [DAEMON-PROCESSES]), `/bin/sh` where it
is unset.

**3.5.3** `UV_TOOL_BIN_DIR` MUST be one of the directories added to `PATH` as Section 4.1.5 of
[DAEMON-PROCESSES] states.

### 3.6. Machines, environments and proxies

**3.6.1** `CUDA_VISIBLE_DEVICES` MUST limit the GPUs a `local` or `ssh` env reports to those it lists
(Section 7.1.4 of [DAEMON]).

**3.6.2** Where `WSL_DISTRO_NAME` is set, the daemon MUST report this machine as that WSL
distribution, and MUST read a Windows path a client gives as WSL names it, translated by `wslpath
-u`, keeping it as given where it cannot be translated.

**3.6.3** `DOCKER_HOST` MUST decide the docker daemon of the `local` endpoint as Section 6.3.2 of
[CONCEPTS] states.

**3.6.4** `GIT_SSH_COMMAND` and `GIT_SSH` MUST be read as Section 4.12.1 of [DAEMON-NETWORK] states.

**3.6.5** The daemon MUST read `NO_PROXY`, else `no_proxy`, to extend it as Section 5.1.3 of
[DAEMON-PROCESSES] states.

### 3.7. Harnesses

**3.7.1** The daemon MUST read the variable that moves each harness's home, those of Section 8.3.1
of [DAEMON-FILES], to find the user's own home of that harness, taking `HOME` and the harness's own
default where it is unset.

**3.7.2** Where the daemon reads a file, an endpoint or a credential that a harness locates by a
variable of its own, it MUST read that variable as the harness does: the variables of the accounts
of that harness kind (Section 16.4 of [DAEMON-AGENTS]), the base-URL variables of Section 5.2.2 of
[DAEMON-PROCESSES], `OPENCODE_CONFIG`, `OPENCODE_CONFIG_CONTENT` and the variables `{env:<name>}` of
`opencode`'s configuration names, `DSH_BUNDLED_SKILL_DIR`, `GROK_GATEWAY_API_BACKEND`,
`GROK_XAI_API_BASE_URL` and `NODE_COMPILE_CACHE`.

**3.7.3** A `litellm` turn MUST read the provider's credentials from the account's variables, else
from the variables of the daemon (Section 4.13.3 of [DAEMON-NETWORK]).

**3.7.4** The daemon MUST read `USER`, else `LOGNAME`, to find the managed settings of `claude` on
macOS for that user, and on Windows `PROGRAMDATA`, `C:\ProgramData` where it is unset, to find the
administrator settings of `agy`.

## 4. Variables the Daemon Sets on the Programs It Starts

### 4.1. Inheritance

**4.1.1** A program the daemon starts MUST receive the environment of the daemon, but for the
variables Section 4.2 sets or removes on it.

### 4.2. The variables

**4.2.1** The daemon MUST set or remove exactly the variables of the following table, each on the
programs the second column names and as the clause the last column names states:

| Variable | Set on | Value | Clause |
| --- | --- | --- | --- |
| `PATH` | the daemon of `hmz daemon serve` and its service, and every program it starts | the login shell's, with the directories of that clause appended | Section 4.1.5 of [DAEMON-PROCESSES] |
| `HUMANIZE_AICHAN_LINK` | every program the daemon starts for an Ai-chan conversation | the path of that conversation's scoped socket | 4.3.1 |
| the account's variables; every other account variable of its kind removed | a harness | the account's | Section 16.4 of [DAEMON-AGENTS] |
| `CLAUDE_CONFIG_DIR`, `CLAUDE_SECURESTORAGE_CONFIG_DIR`, `CODEX_HOME`, `CURSOR_CONFIG_DIR`, `DSH_HOME`, `GROK_HOME`, `KIMI_CODE_HOME`, `PI_CODING_AGENT_DIR`, `QWEN_HOME`, `XDG_DATA_HOME` | a harness with a virtual config home | `<tmp>/hmz.<random>` | Section 5.1.3 of [DAEMON-PROCESSES] |
| `HUMANIZE`, `HUMANIZE_TARGET`, `HUMANIZE_WORKSPACE` | a harness native or carried on this machine whose env machine is not this machine | hmz's version, the target, the workspace | Section 6 of [DAEMON] |
| the harness's base-URL variable, the gateway's key, `NO_PROXY`, `no_proxy` | a harness under a routed account | the gateway's URL and key; `127.0.0.1,localhost` appended | Section 5.1.3 of [DAEMON-PROCESSES] |
| the variables of each harness kind | a harness of that kind | those of that clause | Section 5.2.2 of [DAEMON-PROCESSES] |
| `LITELLM_LOCAL_MODEL_COST_MAP`; `DATABASE_URL`, `LITELLM_MASTER_KEY`, `CONFIG_FILE_PATH` removed | the LiteLLM gateway | `True` | Section 5.5.1 of [DAEMON-PROCESSES] |
| `GIT_TERMINAL_PROMPT`, `GIT_SSH_COMMAND` | `git` of a backup | `0`; `ssh -o BatchMode=yes -o ConnectTimeout=20` where neither `GIT_SSH_COMMAND` nor `GIT_SSH` is set | Section 10.3 of [DAEMON-PROCESSES] |
| `GIT_OPTIONAL_LOCKS`, `GIT_PAGER`, `GIT_TERMINAL_PROMPT`, `GIT_EDITOR`, `GIT_AUTHOR_NAME`, `GIT_AUTHOR_EMAIL`, `GIT_COMMITTER_NAME`, `GIT_COMMITTER_EMAIL` | `git` on an env machine | those of that clause | Section 10.4 of [DAEMON-PROCESSES] |
| `DOCKER_HOST`, `DOCKER_CONTEXT`, `DOCKER_TLS`, `DOCKER_TLS_VERIFY`, `DOCKER_CERT_PATH` removed | `docker` for an endpoint other than the default | — | Section 9.1.1 of [DAEMON-PROCESSES] |
| `HOME`, `NVIDIA_VISIBLE_DEVICES` | a docker container of an env | `/tmp`; `void` where no GPU is handed to it | Section 9.7.4 of [DAEMON-FILES] |
| `SSH_ASKPASS_REQUIRE` | the commands the daemon runs to check that a runtime answers | `never` | 4.2.2 |
| `NODE_OPTIONS`, `HMZ_PRELOAD_AT` | a Node harness with a pre-tool-use hook | the daemon's preload appended to `NODE_OPTIONS`; `HMZ_PRELOAD_AT` not specified by this protocol | 4.2.3 |
| `HMZ_PRELOAD_IN` | every program a Node harness under the preload starts | not specified by this protocol | 4.2.3 |

**4.2.2** The commands the daemon runs to check that a runtime answers MUST run with
`SSH_ASKPASS_REQUIRE=never`, in a session of their own, so that `ssh` asks no program and no
terminal for a password or a host key.

**4.2.3** The values of `HMZ_PRELOAD_AT` and `HMZ_PRELOAD_IN` are not specified by this protocol.
The preload MUST remove `HMZ_PRELOAD_AT` and `HMZ_PRELOAD_IN`, and itself from
`NODE_OPTIONS`, from the environment of a process that is not the harness program it was loaded
for, and MUST do nothing in a process where `HMZ_PRELOAD_AT` is unset.

### 4.3. Values the daemon hands to the programs it starts

**4.3.1** The daemon MUST set `HUMANIZE_AICHAN_LINK` to the absolute path of the scoped socket
`<mdir>/ai-<hex>.sock` of one Ai-chan conversation (Section 3.9.2 of [DAEMON-NETWORK]) on every
program it starts for that conversation, and on no other program.

**4.3.2** The daemon MUST name the mirror directory of a mirrored session to the controller as the
`shadow` of the `cog` of `turns.start` (Section 6.2.8 of [DAEMON-PROCESSES]), and in no variable.

**4.3.3** The daemon MUST hand the controller a target's token over its socket, as the `token` of the
method that opens the target, never on a command line and never in a variable (Section 6.2.9 of
[DAEMON-PROCESSES]); the controller MUST be started with the environment of the daemon or the worker
that starts it, and with no variable added (Section 6.2.2 of [DAEMON-PROCESSES]).

**4.3.4** The daemon MUST hand a `pi` harness the flow's tool callbacks in an extension file it
writes in a directory `<tmp>/hmz.<random>` of the session's own, named by `--extension` (Section
5.2.1 of [DAEMON-PROCESSES]), and in no variable.

**4.3.5** A host's worker MUST find its end of the pair as descriptor 3, and its settle run the
worker's status as `--settle=<status>` on its command line (Section 6.4 of [DAEMON-PROCESSES]); the
daemon MUST NOT name either in a variable.

## 5. Security Considerations

This section states no requirement of its own. It names the properties stated elsewhere in this
document on which the security of a user's machine and work depends.

- **Secrets in the environment.** An account's credentials travel in the environment of the program
  that needs them and on no command line (Section 4.2.1); any process of
  the same user that can read another's environment can read them. A token travels in neither, but
  in a file or on a descriptor (Section 4.3.3).
- **No configuration in the environment.** No variable of hmz's own chooses a program the daemon
  runs or a destination it reaches; the settings file does (Section 3.3.1).
- **Ai-chan.** The scoped socket of an Ai-chan conversation is named to the programs of that
  conversation alone (Section 4.3.1).

## 6. References

### 6.1. Normative References

- **[RFC2119]** Bradner, S., "Key words for use in RFCs to Indicate Requirement Levels", BCP 14, RFC
  2119, March 1997, <https://www.rfc-editor.org/info/rfc2119>.
- **[RFC8174]** Leiba, B., "Ambiguity of Uppercase vs Lowercase in RFC 2119 Key Words", BCP 14, RFC
  8174, May 2017, <https://www.rfc-editor.org/info/rfc8174>.
- **[CONCEPTS]** "The Humanize Protocol: Concepts", [`../concepts.md`](../concepts.md).
- **[RPC]** "The Humanize Protocol: Daemon RPC", [`rpc.md`](rpc.md).
- **[DAEMON-SETTINGS]** "The Humanize Protocol: Daemon Settings", [`settings.md`](settings.md).
- **[DAEMON-FILES]** "The Humanize Protocol: Daemon Files", [`files.md`](files.md).
- **[DAEMON-NETWORK]** "The Humanize Protocol: Daemon Network", [`network.md`](network.md).
- **[DAEMON-PROCESSES]** "The Humanize Protocol: Daemon Processes", [`processes.md`](processes.md).
- **[COGANCHOR]** "The Humanize Protocol: `coganchor`", [`../coganchor/coganchor.md`](../coganchor/coganchor.md).
- **[COGANCHOR-CONTROLLER]** "The Humanize Protocol: the `coganchor` controller",
  [`../coganchor/controller.md`](../coganchor/controller.md).
- **[DAEMON]** "The Humanize Protocol: Daemon", [`daemon.md`](daemon.md).
- **[DAEMON-AGENTS]** "The Humanize Protocol: Agents, Accounts, Chats and Ai-chan in the Daemon", [`agents.md`](agents.md).
