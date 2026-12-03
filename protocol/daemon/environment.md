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
  - [4.3. Values the daemon hands to `coganchor` and to Ai-chan](#43-values-the-daemon-hands-to-coganchor-and-to-ai-chan)
- [5. Security Considerations](#5-security-considerations)
- [6. References](#6-references)
  - [6.1. Normative References](#61-normative-references)

## 1. Introduction

This document specifies the environment variables the daemon reads and the environment variables
the daemon sets on the programs it starts, as the operating system shows them to each process.

The following are out of scope of this document and are specified where cited:

- The programs the daemon starts, their argument vectors and when it starts them
  ([DAEMON-PROCESSES]).
- The settings file, which configures what a variable does not ([DAEMON-SETTINGS]).
- The files and directories a variable locates ([DAEMON-FILES]).
- The connections a variable turns on, off or elsewhere ([DAEMON-NETWORK]).
- The variables `coganchor` reads on its own account ([COGANCHOR]), and those a client of the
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

**3.1.2** Where Section 3 lists `on`, `off`, `true`, `false`, `yes`, `no`, `none`, `0` or `1` as
values, the daemon MUST compare them as switch values.

**3.1.3** A variable Section 3 does not name MUST NOT change what the daemon does, but where it is a
variable of a program the daemon starts, which that program reads on its own account.

### 3.2. The variables

**3.2.1** The daemon MUST read exactly the variables of the following table, each as the clause the
last column names states:

| Variable | Type and grammar | Default | Effect | Clause |
| --- | --- | --- | --- | --- |
| `HUMANIZE_SENTRY` | `on`, `1`, `true`, `yes`; `off`, `0`, `false`, `no` | the answer kept | overrides whether error reports are sent | 3.3.1 |
| `HUMANIZE_RELEASES` | a URL holding `://`; a path; `off`, `0`, `no`, `none` or the empty string | `https://pypi.org/pypi/hmz/json` | where the newest release is learned | 3.3.2 |
| `HUMANIZE_PRICES` | a URL holding `://`; a path; `off`, `0`, `no`, `none` or the empty string | `https://openllmprices.com/data/prices.json` | where model prices are refreshed from | 3.3.3 |
| `HUMANIZE_SCAN` | `off`, `0`, `no`, `none` or the empty string | the scan runs | turns off the scan of installed harnesses | 3.3.4 |
| `HUMANIZE_SESSIONS` | `off`, `0`, `no` | sessions kept in the epic | keeps harness sessions in the harness's home | 3.3.5 |
| `HUMANIZE_WATCHDOG` | a decimal number of seconds | the harness's window | the watchdog's window | 3.3.6 |
| `HUMANIZE_NAME` | text | the login name | the name of a client that gives none | 3.3.7 |
| `HUMANIZE_SSH_REUSE` | `off`, `0`, `no`, `false` or the empty string | sharing on | turns off ssh connection sharing | 3.3.8 |
| `HUMANIZE_RENDEZVOUS` | a host name or an address | the address of this machine that faces the target | where the two machines of a session meet | 3.3.9 |
| `HUMANIZE_RENDEZVOUS_PORT` | a decimal port; `0` | `0`, any free port | the port of the meeting point the daemon starts | 3.3.9 |
| `HUMANIZE_EASYTIER` | a path | the downloaded binary | the `easytier-core` the daemon runs | 3.3.10 |
| `HUMANIZE_EASYTIER_NODES` | a URL | `https://easytier.gd.nkbpal.cn` | where the shared EasyTier nodes are read from | 3.3.11 |
| `HUMANIZE_COGANCHOR` | a path | the build the installation carries | the `coganchor` the daemon runs on this machine | 3.3.12 |
| `HUMANIZE_HOME` | a path | `~/.hmz` alone | read alone as where a release up to 0.3.0 kept its home, on this machine and on an `ssh` or Slurm target | 3.3.13 |
| `HUMANIZE_TITLES` | `off`, `0`, `no`, `none` or the empty string | titles generated | turns off the titles generated for chats | 3.3.15 |
| `COGANCHOR_BINARIES` | a directory | the directory of Section 6.1.1 of [DAEMON-PROCESSES] | where `coganchor` builds for other machines are found | 3.3.14 |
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

**3.3.1** `HUMANIZE_SENTRY` MUST act as the override of Section 9.1 of [DAEMON] for the error
reports the daemon sends.

**3.3.2** `HUMANIZE_RELEASES` MUST name the URL, where it holds `://`, or else the file from which
the daemon learns the newest release; set to `off`, `0`, `no`, `none` or the empty string it MUST
turn asking off (Section 4.3.3 of [DAEMON-NETWORK]).

**3.3.3** `HUMANIZE_PRICES` MUST name the URL, where it holds `://`, or else the file from which the
daemon refreshes model prices; set to `off`, `0`, `no`, `none` or the empty string it MUST turn
refreshing off (Section 4.5.3 of [DAEMON-NETWORK]).

**3.3.4** `HUMANIZE_SCAN` set to `off`, `0`, `no`, `none` or the empty string MUST turn off the scan
the daemon makes of its installed harnesses as it starts (Section 5.3.1 of [DAEMON-PROCESSES]).

**3.3.5** `HUMANIZE_SESSIONS` set to `off`, `0` or `no` MUST make every harness keep its sessions in
its own home rather than in the epic (Section 8.5.6 of [DAEMON-FILES]).

**3.3.6** `HUMANIZE_WATCHDOG` MUST act as Section 12.1 of [DAEMON-AGENTS] states.

**3.3.7** The daemon MUST name a client that gives no name of its own by `HUMANIZE_NAME` of the
daemon's environment, in place of the login name of the user the daemon runs as, in the name by
which the other clients of an epic or a chat are shown what that client did to it; where neither is
known, the name MUST be `somebody`.

**3.3.8** `HUMANIZE_SSH_REUSE` set to `off`, `0`, `no`, `false` or the empty string MUST stop the
daemon from sharing one ssh connection between the `ssh` commands it runs to one destination
(Section 3.11 of [DAEMON-NETWORK] and Section 7.4 of [DAEMON-PROCESSES]).

**3.3.9** `HUMANIZE_RENDEZVOUS` MUST name the host or address at which the two machines of a session
whose harness and target differ meet, and `HUMANIZE_RENDEZVOUS_PORT` the port of the `coganchor
broker` the daemon starts on this machine, `0` meaning any free port (Section 3.10 of
[DAEMON-NETWORK]); a `HUMANIZE_RENDEZVOUS_PORT` that is not a number MUST fail the session.

**3.3.10** `HUMANIZE_EASYTIER` MUST name an EasyTier binary for the daemon to run in place of the
one it downloads (Section 4.7.1 of [DAEMON-NETWORK]); one that names no existing file MUST be
ignored.

**3.3.11** `HUMANIZE_EASYTIER_NODES` MUST name the Uptime Kuma server whose status page `easytier`
the daemon reads the shared EasyTier nodes from, in place of EasyTier's own (Section 4.7.2 of
[DAEMON-NETWORK]).

**3.3.12** `HUMANIZE_COGANCHOR` MUST name a `coganchor` binary for the daemon to run on this machine
in place of the build its installation carries (Section 6.1.1 of [DAEMON-PROCESSES]); one that
names no existing file MUST be ignored.

**3.3.13** `HUMANIZE_HOME` MUST be read only as the home in which a release up to 0.3.0 kept what
it kept. On this machine, where it is set and not empty, a relative value taken from the directory
hmz is run in, it MUST name a former home, which is emptied into the home before `$HOME/.hmz`
(Section 4.4 of [DAEMON-FILES]). On an `ssh` or Slurm target, `HUMANIZE_HOME` of that target, a
relative value taken under `HOME` and `.hmz` where it is unset, MUST be read as the home in which
such a release kept `envs/`, by the script that Section 9.3.2 of [DAEMON-FILES] states.

**3.3.14** `COGANCHOR_BINARIES` MUST name the directory in which the daemon looks for the
`coganchor` builds it copies to other machines; where it is unset in the daemon's environment, the
daemon MUST read it as the directory of Section 6.1.1 of [DAEMON-PROCESSES] and MUST set it so in
its own environment.

**3.3.15** `HUMANIZE_TITLES` set to `off`, `0`, `no`, `none` or the empty string MUST turn off the
titles generated for chats (Section 17.11.1.1 of [DAEMON-AGENTS]).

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
| `HUMANIZE`, `HUMANIZE_TARGET`, `HUMANIZE_WORKSPACE` | a harness under env location standalone and harness location local or env | hmz's version, the target, the workspace | Section 6.7.2 of [DAEMON] |
| the harness's base-URL variable, the gateway's key, `NO_PROXY`, `no_proxy` | a harness under a routed account | the gateway's URL and key; `127.0.0.1,localhost` appended | Section 5.1.3 of [DAEMON-PROCESSES] |
| `COGANCHOR_BINARIES` | a harness; every `coganchor` process | the directory of Section 6.1.1 of [DAEMON-PROCESSES] | Section 5.1.3 of [DAEMON-PROCESSES] |
| the variables of each harness kind | a harness of that kind | those of that clause | Section 5.2.2 of [DAEMON-PROCESSES] |
| `LITELLM_LOCAL_MODEL_COST_MAP`; `DATABASE_URL`, `LITELLM_MASTER_KEY`, `CONFIG_FILE_PATH` removed | the LiteLLM gateway | `True` | Section 5.5.1 of [DAEMON-PROCESSES] |
| `HUMANIZE_SHADOW` | `coganchor cog` where no mirror directory is given | as [COGANCHOR] reads it | 4.3.2 |
| `HUMANIZE_TOKEN` | `coganchor anchor` the daemon starts on this machine; the script of a Slurm job with way in `tcp` | the token, as [COGANCHOR] reads it; removed where there is no token | 4.3.3 |
| `ET_NETWORK_SECRET`; every other variable beginning with `ET_` removed | `easytier-core` | the derived secret | Section 11.2 of [DAEMON-PROCESSES] |
| `GIT_TERMINAL_PROMPT`, `GIT_SSH_COMMAND` | `git` of a backup | `0`; `ssh -o BatchMode=yes -o ConnectTimeout=20` where neither `GIT_SSH_COMMAND` nor `GIT_SSH` is set | Section 10.3 of [DAEMON-PROCESSES] |
| `GIT_OPTIONAL_LOCKS`, `GIT_PAGER`, `GIT_TERMINAL_PROMPT`, `GIT_EDITOR`, `GIT_AUTHOR_NAME`, `GIT_AUTHOR_EMAIL`, `GIT_COMMITTER_NAME`, `GIT_COMMITTER_EMAIL` | `git` on an env machine | those of that clause | Section 10.4 of [DAEMON-PROCESSES] |
| `DOCKER_HOST`, `DOCKER_CONTEXT`, `DOCKER_TLS`, `DOCKER_TLS_VERIFY`, `DOCKER_CERT_PATH` removed | `docker` for an endpoint other than the default | — | Section 9.1.1 of [DAEMON-PROCESSES] |
| `HOME`, `NVIDIA_VISIBLE_DEVICES` | a docker container of an env | `/tmp`; `void` where no GPU is handed to it | Section 9.7.4 of [DAEMON-FILES] |
| `SSH_ASKPASS_REQUIRE` | the commands the daemon runs to check that a runtime answers | `never` | 4.2.2 |
| `NODE_OPTIONS`, `HMZ_PRELOAD_AT` | a Node harness with a pre-tool-use hook | the daemon's preload appended to `NODE_OPTIONS`; `HMZ_PRELOAD_AT` not specified by this protocol | 4.2.3 |
| `HMZ_PRELOAD_IN` | every program a Node harness under the preload starts | not specified by this protocol | 4.2.3 |
| `HMZ_PI_TOOLS` | a `pi` harness | not specified by this protocol | 4.2.3 |

**4.2.2** The commands the daemon runs to check that a runtime answers MUST run with
`SSH_ASKPASS_REQUIRE=never`, in a session of their own, so that `ssh` asks no program and no
terminal for a password or a host key.

**4.2.3** The values of `HMZ_PRELOAD_AT`, `HMZ_PRELOAD_IN` and `HMZ_PI_TOOLS` are not specified
by this protocol. The preload MUST remove `HMZ_PRELOAD_AT` and `HMZ_PRELOAD_IN`, and itself from
`NODE_OPTIONS`, from the environment of a process that is not the harness program it was loaded
for, and MUST do nothing in a process where `HMZ_PRELOAD_AT` is unset.

### 4.3. Values the daemon hands to `coganchor` and to Ai-chan

**4.3.1** The daemon MUST set `HUMANIZE_AICHAN_LINK` to the absolute path of the scoped socket
`<mdir>/ai-<hex>.sock` of one Ai-chan conversation (Section 3.9.2 of [DAEMON-NETWORK]) on every
program it starts for that conversation, and on no other program.

**4.3.2** The daemon MUST set `HUMANIZE_SHADOW` on the `coganchor cog` it starts where it names no
mirror directory on its command line, with the value [COGANCHOR] reads there.

**4.3.3** The daemon MUST hand a `coganchor` process its token in `HUMANIZE_TOKEN` or in a file,
never on a command line (Section 6.2.4 and Section 6.3.3 of [DAEMON-PROCESSES]), and MUST remove
`HUMANIZE_TOKEN` from a `coganchor anchor` it starts with no token.

## 5. Security Considerations

This section states no requirement of its own. It names the properties stated elsewhere in this
document on which the security of a user's machine and work depends.

- **Secrets in the environment.** A token, an account's credentials and the EasyTier secret travel
  in the environment of the program that needs them and on no command line (Section 4.3.3 and
  Section 4.2.1); any process of the same user that can read another's environment can read them.
- **Programs named by a variable.** `HUMANIZE_COGANCHOR` and `HUMANIZE_EASYTIER` make the daemon
  run the program they name in place of the one it carries or downloads and checks (Section 3.3.10
  and Section 3.3.12); whoever sets them chooses what runs.
- **Destinations named by a variable.** `HUMANIZE_RELEASES`, `HUMANIZE_PRICES` and
  `HUMANIZE_EASYTIER_NODES` move a connection elsewhere, and the first two turn it off (Section
  3.3.2, Section 3.3.3 and Section 3.3.11).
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
- **[DAEMON]** "The Humanize Protocol: Daemon", [`daemon.md`](daemon.md).
- **[DAEMON-AGENTS]** "The Humanize Protocol: Agents, Accounts, Chats and Ai-chan in the Daemon", [`agents.md`](agents.md).
