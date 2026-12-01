# The Humanize Protocol: Environment

## Abstract

This document specifies the environment variables of hmz as the processes on the machines it runs
on observe them: every variable `hmz`, `coganchor` and the desktop application read, with its
grammar, its default and its effect, and every variable hmz sets on the programs it starts.

## Status of This Document

This document is one of the documents of the Humanize Protocol, which Section 2.2.4 of [CONCEPTS] lists.
It is normative. It is cited by the tag [ENVIRONMENT].

## Table of Contents

- [1. Introduction](#1-introduction)
- [2. Terminology](#2-terminology)
- [3. Variables hmz Reads](#3-variables-hmz-reads)
  - [3.1. Scope](#31-scope)
  - [3.2. Reading](#32-reading)
  - [3.3. The variables](#33-the-variables)
  - [3.4. hmz's own variables](#34-hmzs-own-variables)
  - [3.5. Directories](#35-directories)
  - [3.6. The terminal](#36-the-terminal)
  - [3.7. Programs and the login shell](#37-programs-and-the-login-shell)
  - [3.8. Machines, environments and proxies](#38-machines-environments-and-proxies)
  - [3.9. Harnesses](#39-harnesses)
  - [3.10. The desktop application](#310-the-desktop-application)
- [4. Variables hmz Sets on the Programs It Starts](#4-variables-hmz-sets-on-the-programs-it-starts)
  - [4.1. Scope](#41-scope)
  - [4.2. The variables](#42-the-variables)
  - [4.3. Values between hmz's own programs](#43-values-between-hmzs-own-programs)
- [5. Security Considerations](#5-security-considerations)
- [6. References](#6-references)
  - [6.1. Normative References](#61-normative-references)

## 1. Introduction

This document specifies the environment variables hmz reads and the environment variables hmz sets
on the programs it starts, as the operating system shows them to each process.

The following are out of scope of this document and are specified where cited:

- The programs hmz starts, their argument vectors and when it starts them ([PROCESSES]).
- The settings file, which configures what a variable does not ([SETTINGS]).
- The files and directories a variable locates ([FILES]).
- The connections a variable turns on, off or elsewhere ([NETWORK]).

The key words "MUST", "MUST NOT" and "MAY" in this document are to be interpreted as described in
BCP 14 [RFC2119] [RFC8174] when, and only when, they appear in all capitals, as shown here.

The conventions for numbering and citation, and every term of the shared glossary, are those of
Section 2 of [CONCEPTS].

## 2. Terminology

**2.1** A variable is **set** where it is in the environment of the process that reads it with a
value that is not the empty string, and **unset** otherwise, except where Section 3 says the empty
string has an effect of its own.

**2.2** A **switch value** is a value compared after removing surrounding white space and
lower-casing its letters.

**2.3** `hmz` is every process that runs the Python package of hmz: a command, the terminal
interface, the daemon, a host and `hmz web`. `coganchor` is every process that runs the `coganchor`
program. The **desktop application** is the program of [DESKTOP]. The **preload** is the code hmz
loads into a Node harness program through `NODE_OPTIONS` (Section 5.1.5 of [PROCESSES]).

**2.4** **This machine**, **harness machine** and **env machine** carry the meanings of Section 2 of
[CONCEPTS].

## 3. Variables hmz Reads

### 3.1. Scope

Section 3 specifies every environment variable hmz reads. A variable this section does not name
MUST NOT change what hmz does, but where it is a variable of a program hmz starts, which that program
reads on its own account.

### 3.2. Reading

**3.2.1** A variable set to the empty string MUST be treated as unset unless Section 3 says
otherwise.

**3.2.2** Where Section 3 lists `on`, `off`, `true`, `false`, `yes`, `no`, `none`, `0` or `1` as
values, hmz MUST compare them as switch values.

### 3.3. The variables

**3.3.1** hmz MUST read exactly the variables of the following table, each as the clause the last
column names states:

| Variable | Read by | Type and grammar | Default | Effect | Clause |
| --- | --- | --- | --- | --- | --- |
| `HUMANIZE_SENTRY` | `hmz` | `on`, `1`, `true`, `yes`; `off`, `0`, `false`, `no` | the answer kept | overrides whether error reports are sent | 3.4.1 |
| `HUMANIZE_RELEASES` | `hmz` | a URL holding `://`; a path; `off`, `0`, `no`, `none` or the empty string | `https://pypi.org/pypi/hmz/json` | where the newest release is learned | 3.4.2 |
| `HUMANIZE_PRICES` | `hmz` | a URL holding `://`; a path; `off`, `0`, `no`, `none` or the empty string | `https://openllmprices.com/data/prices.json` | where model prices are refreshed from | 3.4.3 |
| `HUMANIZE_SCAN` | `hmz` | `off`, `0`, `no`, `none` or the empty string | the scan runs | turns off the scan of installed harnesses | 3.4.4 |
| `HUMANIZE_SESSIONS` | `hmz` | `off`, `0`, `no` | sessions kept in the epic | keeps harness sessions in the harness's home | 3.4.5 |
| `HUMANIZE_WATCHDOG` | `hmz` | a decimal number of seconds | the harness's window | the watchdog's window | 3.4.6 |
| `HUMANIZE_NAME` | `hmz` | text | the login name | the user's name as other interfaces show it | 3.4.7 |
| `HUMANIZE_SHADOWS` | `coganchor` | a path | `shadows/` in the state directory | where the records of mirrors are kept | 3.4.8 |
| `HUMANIZE_SSH_REUSE` | `hmz`, `coganchor` | `off`, `0`, `no`, `false` or the empty string | sharing on | turns off ssh connection sharing | 3.4.9 |
| `HUMANIZE_RENDEZVOUS` | `hmz`, `coganchor` | a host name or an address | the address of this machine that faces the target | where the two machines of a session meet | 3.4.10 |
| `HUMANIZE_RENDEZVOUS_PORT` | `hmz` | a decimal port; `0` | `0`, any free port | the port of the meeting point hmz starts | 3.4.10 |
| `HUMANIZE_EASYTIER` | `hmz` | a path | the downloaded binary | the `easytier-core` hmz runs | 3.4.11 |
| `HUMANIZE_EASYTIER_NODES` | `hmz` | a URL | `https://easytier.gd.nkbpal.cn` | where the shared EasyTier nodes are read from | 3.4.12 |
| `HUMANIZE_COGANCHOR` | `hmz` | a path | the build the installation carries | the `coganchor` hmz runs on this machine | 3.4.13 |
| `HUMANIZE_HOME` | the script hmz runs on an `ssh` or Slurm target | a path; a relative one under `HOME` | `.hmz` | where a former release kept its `envs/` | 3.4.14 |
| `HUMANIZE_LOG` | `coganchor` | `debug`, `info`, `warning`, `error` | `info` for `coganchor broker`, `warning` for every other command | the log level | 3.4.15 |
| `HUMANIZE_TOKEN`, `HUMANIZE_TARGET`, `HUMANIZE_HARNESS`, `HUMANIZE_SHADOW` | `coganchor` | not specified by this protocol | not specified by this protocol | values between hmz's own programs | 3.4.16 |
| `HUMANIZE_AICHAN_LINK` | `hmz` | not specified by this protocol | unset | marks a host of an Ai-chan conversation | 3.4.17 |
| `COGANCHOR_BINARIES` | `hmz`, `coganchor` | a directory | the directory of Section 6.1.1 of [PROCESSES] | where `coganchor` builds for other machines are found | 3.4.18 |
| `HMZ_PRELOAD_AT`, `HMZ_PRELOAD_IN`, `HMZ_PI_TOOLS` | the preload; hmz's extension in `pi` | not specified by this protocol | unset | values between hmz's own programs | 3.4.19 |
| `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_STATE_HOME`, `XDG_CACHE_HOME` | `hmz`, `coganchor` | an absolute path | `~/.config`, `~/.local/share`, `~/.local/state`, `~/.cache` | where the home is | 3.5.1 |
| `XDG_RUNTIME_DIR` | `hmz`, `coganchor` | an absolute path | `<tmp>` | where ssh control sockets are | 3.5.2 |
| `TMPDIR`, `TEMP`, `TMP` | `hmz`, `coganchor` | a path | `/tmp`, `/var/tmp`, `/usr/tmp` | this machine's own directory | 3.5.3 |
| `HOME` | `hmz`, `coganchor`, the desktop application | a path | the user's home of the password database | the user's home | 3.5.4 |
| `NO_COLOR`, `FORCE_COLOR`, `TERM` | `hmz` | text | unset | whether escapes are written | 3.6.1 |
| `TEXTUAL_THEME`, `COLORFGBG` | `hmz` | a theme's name; `<fg>;<bg>` | unset | the terminal interface's theme | 3.6.2 |
| `TMUX`, `TERM_PROGRAM`, `LC_TERMINAL` | `hmz` | text | unset | the keyboard protocol of the terminal interface | 3.6.3 |
| `TMUX`, `STY`, `VTE_VERSION`, `TERM_PROGRAM`, `WT_SESSION`, `TERM` | `hmz` | text | unset | which sequence tells the system of a notice | 3.6.4 |
| `LC_ALL`, `LC_MESSAGES`, `LANG` | `hmz` | a locale name | `en` | the terminal interface's language | 3.6.5 |
| `PATH` | `hmz`, `coganchor`, the desktop application | a list of directories | `/bin:/usr/bin` | where programs are found | 3.7.1 |
| `SHELL` | `hmz`, the desktop application | a path | `/bin/sh`; `/bin/zsh` for the desktop application on macOS | the login shell | 3.7.2 |
| `UV_TOOL_BIN_DIR` | `hmz`, the desktop application | a directory | unset | added to `PATH` | 3.7.3 |
| `VISUAL`, `EDITOR` | `hmz` | a command | `vi` | the editor of the terminal interface | 3.7.4 |
| `DISPLAY`, `WAYLAND_DISPLAY` | `hmz` | text | unset | whether `hmz web` opens a browser | 3.7.5 |
| `CUDA_VISIBLE_DEVICES` | `hmz` | a list of GPU indexes | every GPU | the GPUs an env reports | 3.8.1 |
| `WSL_DISTRO_NAME` | `hmz` | a distribution's name | unset | this machine is a WSL distribution | 3.8.2 |
| `DOCKER_HOST` | `hmz`, `coganchor` | a docker endpoint | unset | the docker daemon of the `local` endpoint | 3.8.3 |
| `GIT_SSH_COMMAND`, `GIT_SSH` | `hmz` | a command | unset | how `git` reaches a backup target by ssh | 3.8.4 |
| `HTTPS_PROXY`, `HTTP_PROXY`, `ALL_PROXY`, `NO_PROXY` in any case, `REQUEST_METHOD` | `hmz`, `coganchor` | a URL; a list of hosts | unset | the proxy a confined harness reaches beyond | 3.8.5 |
| a harness's home variables | `hmz` | a path | `HOME` and the harness's own default | where the user's own harness home is | 3.9.1 |
| a harness's configuration variables | `hmz` | as the harness reads them | the harness's own | what hmz reads of the harness's files and endpoints | 3.9.2 |
| account variables | `hmz` | text | unset | the credentials of a `litellm` turn | 3.9.3 |
| `USER`, `LOGNAME`, `PROGRAMDATA` | `hmz` | text; a path | unset; `C:\ProgramData` | where a harness's managed settings are | 3.9.4 |
| `HUMANIZE_HMZ` | the desktop application | a path, of WSL on Windows | the `hmz` the application finds | the `hmz` the application runs | 3.10.1 |
| `COMPUTERNAME`, `ProgramData` | the desktop application on Windows | text; a path | unset | the device's name; where a notification's picture is kept | 3.10.2 |

### 3.4. hmz's own variables

**3.4.1** `HUMANIZE_SENTRY` MUST act as the override of Section 12.3.1 of [CONCEPTS].

**3.4.2** `HUMANIZE_RELEASES` MUST name the URL, where it holds `://`, or else the file from which
hmz learns the newest release; set to `off`, `0`, `no`, `none` or the empty string it MUST turn
asking off (Section 4.3.3 of [NETWORK]).

**3.4.3** `HUMANIZE_PRICES` MUST name the URL, where it holds `://`, or else the file from which hmz
refreshes model prices; set to `off`, `0`, `no`, `none` or the empty string it MUST turn refreshing
off (Section 4.5.3 of [NETWORK]).

**3.4.4** `HUMANIZE_SCAN` set to `off`, `0`, `no`, `none` or the empty string MUST turn off the scan
a daemon makes of its installed harnesses as it starts (Section 5.3.1 of [PROCESSES]).

**3.4.5** `HUMANIZE_SESSIONS` set to `off`, `0` or `no` MUST make every harness keep its sessions in
its own home rather than in the epic (Section 8.5.6 of [FILES]).

**3.4.6** `HUMANIZE_WATCHDOG` MUST act as Section 4.12.1.3 of [CONCEPTS] states.

**3.4.7** `HUMANIZE_NAME` MUST name the user, in place of the login name, in the name by which the
other interfaces of an epic show what an interface of this process did to it.

**3.4.8** `HUMANIZE_SHADOWS` MUST name the directory in which `coganchor` keeps the records of
mirrors, `shadows/` in the state directory where it is unset (Section 7.9.1 of [FILES]).

**3.4.9** `HUMANIZE_SSH_REUSE` set to `off`, `0`, `no`, `false` or the empty string MUST stop hmz
from sharing one ssh connection between the `ssh` commands it runs to one destination (Section 3.11
of [NETWORK] and Section 7.4 of [PROCESSES]).

**3.4.10** `HUMANIZE_RENDEZVOUS` MUST name the host or address at which the two machines of a session
whose harness and target differ meet, and `HUMANIZE_RENDEZVOUS_PORT` the port of the meeting point
`hmz` starts on this machine, `0` meaning any free port (Section 3.10 of [NETWORK]); a
`HUMANIZE_RENDEZVOUS_PORT` that is not a number MUST fail the session.

**3.4.11** `HUMANIZE_EASYTIER` MUST name an EasyTier binary for hmz to run in place of the one it
downloads (Section 4.7.1 of [NETWORK]); one that names no existing file MUST be ignored.

**3.4.12** `HUMANIZE_EASYTIER_NODES` MUST name the Uptime Kuma server whose status page `easytier`
hmz reads the shared EasyTier nodes from, in place of EasyTier's own (Section 4.7.2 of [NETWORK]).

**3.4.13** `HUMANIZE_COGANCHOR` MUST name a `coganchor` binary for hmz to run on this machine in
place of the build its installation carries (Section 6.1.1 of [PROCESSES]); one that names no
existing file MUST be ignored.

**3.4.14** `hmz` MUST NOT read `HUMANIZE_HOME` on this machine. The script hmz runs on an `ssh` or
Slurm target before it uses its state directory there MUST read `HUMANIZE_HOME` of that target,
taking a relative value under `HOME` and `.hmz` where it is unset, as the home in which a former
release kept `envs/`, and MUST move that `envs/` into the state directory there (Section 9.3 of
[FILES]).

**3.4.15** `HUMANIZE_LOG` MUST be the log level of a `coganchor` process given no `--log-level`;
a value other than `debug`, `info`, `warning` and `error`, compared as a switch value, MUST be
reported once on standard error and ignored.

**3.4.16** `coganchor` MUST read `HUMANIZE_TOKEN`, `HUMANIZE_TARGET`, `HUMANIZE_HARNESS`,
`HUMANIZE_RENDEZVOUS` and `HUMANIZE_SHADOW` where the option of the same meaning is not given on its
command line; their values are those of Section 4.3.

**3.4.17** `hmz` MUST read `HUMANIZE_AICHAN_LINK` in a host of an Ai-chan conversation (Section 2.6.6
of [CONCEPTS]) alone; its value is not specified by this protocol.

**3.4.18** `COGANCHOR_BINARIES` MUST name the directory in which `coganchor` and `hmz` look for the
`coganchor` builds they copy to other machines; where it is unset, `hmz` MUST set it in its own
environment to the directory of Section 6.1.1 of [PROCESSES].

**3.4.19** `HMZ_PRELOAD_AT` and `HMZ_PRELOAD_IN` MUST be read by the preload alone, and `HMZ_PI_TOOLS`
by the extension hmz gives `pi` alone; their values are not specified by this protocol, save that
the preload MUST do nothing in a process where `HMZ_PRELOAD_AT` is unset.

### 3.5. Directories

**3.5.1** `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_STATE_HOME` and `XDG_CACHE_HOME` MUST locate the
home as Section 4.2.1 of [FILES] states; a value that is not an absolute path MUST be treated as
unset.

**3.5.2** `XDG_RUNTIME_DIR` MUST locate the directory of ssh control sockets as Section 3.11 of
[NETWORK] states; `hmz` MUST NOT locate the machine directory by it (Section 7.3.4 of
[FILES]).

**3.5.3** The first of `TMPDIR`, `TEMP` and `TMP` that names a directory the user can write in, else
the first of `/tmp`, `/var/tmp` and `/usr/tmp` that is one, MUST be the temporary directory `<tmp>`
that this machine's own directory is in (Section 7.2.1 of [FILES]).

**3.5.4** `HOME` MUST name the user's home directory; where it is unset, hmz MUST take the home the
system's password database gives.

### 3.6. The terminal

**3.6.1** `NO_COLOR`, `TERM` and `FORCE_COLOR` MUST decide escapes as Section 3.6 of [HMZ] states.

**3.6.2** `TEXTUAL_THEME` MUST name the theme of the terminal interface, and `NO_COLOR` and
`COLORFGBG` MUST decide it where `TEXTUAL_THEME` names none, as Section 3.3 of [TUI] states; a name
the interface does not have MUST be ignored.

**3.6.3** `TMUX`, `TERM_PROGRAM` and `LC_TERMINAL` MUST be read as Section 3.10.5 of [HMZ] states.

**3.6.4** `TMUX`, `STY`, `VTE_VERSION`, `TERM_PROGRAM`, `WT_SESSION` and `TERM` MUST decide the
sequence that tells the system of a notice as Section 32.4.1 of [TUI] states, a terminal known to
show OSC 9 being one whose `TERM_PROGRAM` is `iTerm.app`, `ghostty`, `WezTerm`, `kitty` or
`WarpTerminal`, one with `WT_SESSION` set, or one whose `TERM` is `xterm-kitty` or `xterm-ghostty`.

**3.6.5** `LC_ALL`, `LC_MESSAGES` and `LANG` MUST decide the language System stands for as Section
32.3.2 of [TUI] states.

### 3.7. Programs and the login shell

**3.7.1** `PATH` MUST be searched for every program hmz starts by name (Section 5.1.1 of [PROCESSES]);
where it is unset, `coganchor` MUST search `/bin:/usr/bin`.

**3.7.2** `SHELL` MUST name the login shell (Section 2.4 of [PROCESSES]); the desktop application on
macOS MUST take `/bin/zsh` where it is unset (Section 14.2 of [PROCESSES]).

**3.7.3** `UV_TOOL_BIN_DIR` MUST be one of the directories added to `PATH` as Section 4.1.5 of
[PROCESSES] and Section 3.4.13 of [DESKTOP] state.

**3.7.4** `VISUAL`, else `EDITOR`, else `vi`, MUST be the editor of Section 7.20.6 of [TUI].

**3.7.5** `DISPLAY` and `WAYLAND_DISPLAY` MUST be read as Section 3.1.4 of [HMZ-WEB] states.

### 3.8. Machines, environments and proxies

**3.8.1** `CUDA_VISIBLE_DEVICES` MUST limit the GPUs a `local` or `ssh` env reports to those it lists
(Section 7.3.1.4 of [CONCEPTS]).

**3.8.2** Where `WSL_DISTRO_NAME` is set, the daemon MUST report this machine as that WSL
distribution, and MUST read a Windows path a user gives as WSL names it, translated by `wslpath -u`,
keeping it as given where it cannot be translated.

**3.8.3** `DOCKER_HOST` MUST decide the docker daemon of the `local` endpoint as Section 6.9.2.2 of
[CONCEPTS] states.

**3.8.4** `GIT_SSH_COMMAND` and `GIT_SSH` MUST be read as Section 4.12.1 of [NETWORK] states.

**3.8.5** `coganchor internal fence` MUST take the upstream proxy of its proxy (Section 3.9.4 of
[NETWORK]) from every variable whose name ends in `_proxy` in any case, the lower-case spelling
over the others and an empty one removing it, and MUST ignore `HTTP_PROXY` where `REQUEST_METHOD`
is set; `hmz` MUST read `NO_PROXY`, else `no_proxy`, to extend it as Section 5.1.3 of [PROCESSES]
states.

### 3.9. Harnesses

**3.9.1** hmz MUST read the variable that moves each harness's home, those of Section 5.1.3 of
[PROCESSES], to find the user's own home of that harness, taking `HOME` and the harness's own
default where it is unset.

**3.9.2** Where hmz reads a file, an endpoint or a credential that a harness locates by a variable
of its own, it MUST read that variable as the harness does: the variables of the accounts of that
harness kind (Section 5.6.1 of [CONCEPTS]), the base-URL variables of Section 5.2.2 of [PROCESSES],
`OPENCODE_CONFIG`, `OPENCODE_CONFIG_CONTENT` and the variables `{env:<name>}` of `opencode`'s
configuration names, `DSH_BUNDLED_SKILL_DIR`, `GROK_GATEWAY_API_BACKEND`, `GROK_XAI_API_BASE_URL`
and `NODE_COMPILE_CACHE`.

**3.9.3** A `litellm` turn MUST read the provider's credentials from the account's variables, else
from the variables of the process (Section 4.13.3 of [NETWORK]).

**3.9.4** hmz MUST read `USER`, else `LOGNAME`, to find the managed settings of `claude` on macOS
for that user, and on Windows `PROGRAMDATA`, `C:\ProgramData` where it is unset, to find the
administrator settings of `agy`.

### 3.10. The desktop application

**3.10.1** `HUMANIZE_HMZ` MUST name the `hmz` the desktop application runs, as Section 3.4.12 of
[DESKTOP] states; on Windows the application MUST carry it into the environment it gives WSL.

**3.10.2** On Windows, the desktop application MUST read `COMPUTERNAME` as the device's name, and
`ProgramData` as the directory under which it keeps the picture its notifications show.

## 4. Variables hmz Sets on the Programs It Starts

### 4.1. Scope

Section 4 specifies every environment variable hmz sets on, or removes from, a program it starts.
A program hmz starts MUST otherwise receive the environment of the process that starts it.

### 4.2. The variables

**4.2.1** hmz MUST set exactly the variables of the following table, each on the programs the
second column names and as the clause the last column names states:

| Variable | Set on | Value | Clause |
| --- | --- | --- | --- |
| `TMPDIR` | the daemon a client starts | the client's temporary directory | Section 4.1.1 of [PROCESSES] |
| `PATH` | the daemon `hmz daemon serve` runs, and every program it starts | the login shell's, with the directories of that clause appended | Section 4.1.5 of [PROCESSES] |
| `TEXTUAL_DISABLE_KITTY_KEY` | the terminal interface's own process | `1` | Section 3.10.5 of [HMZ] |
| `HUMANIZE_AICHAN_LINK` | a host of an Ai-chan conversation | not specified by this protocol | 4.3.1 |
| the account's variables; every other account variable of its kind removed | a harness | the account's | Section 5.6.1 of [CONCEPTS] |
| `CLAUDE_CONFIG_DIR`, `CLAUDE_SECURESTORAGE_CONFIG_DIR`, `CODEX_HOME`, `CURSOR_CONFIG_DIR`, `DSH_HOME`, `GROK_HOME`, `KIMI_CODE_HOME`, `PI_CODING_AGENT_DIR`, `QWEN_HOME`, `XDG_DATA_HOME` | a harness with a virtual config home | `/tmp/hmz-home-<random>` | Section 5.1.3 of [PROCESSES] |
| `HUMANIZE`, `HUMANIZE_TARGET`, `HUMANIZE_WORKSPACE` | a harness under env location standalone and harness location local or env | hmz's version, the target, the workspace | Section 6.5.5.1 of [CONCEPTS] |
| the harness's base-URL variable, the gateway's key, `NO_PROXY`, `no_proxy` | a harness under a routed account | the gateway's URL and key; `127.0.0.1,localhost` appended | Section 5.1.3 of [PROCESSES] |
| `COGANCHOR_BINARIES` | a harness; every `coganchor` process | the directory of Section 6.1.1 of [PROCESSES] | Section 5.1.3 of [PROCESSES] |
| `HTTPS_PROXY`, `HTTP_PROXY`, `ALL_PROXY`, `https_proxy`, `http_proxy`, `all_proxy`, `NO_PROXY`, `no_proxy`, `NODE_USE_ENV_PROXY` | a harness whose network is cut | the proxy's URL; the empty string; `1` | Section 5.1.4 of [PROCESSES] |
| `TMPDIR`, `TMP`, `TEMP`, `XDG_CACHE_HOME`, `UV_CACHE_DIR`, `npm_config_cache`, `PIP_CACHE_DIR`, `GOCACHE` | a confined harness | the agent's own temporary directory and directories under it | Section 5.1.4 of [PROCESSES] |
| `NODE_OPTIONS`, `HMZ_PRELOAD_AT` | a Node harness with a pre-tool-use hook | the preload appended; not specified by this protocol | Section 5.1.5 of [PROCESSES]; 4.3.4 |
| `HMZ_PRELOAD_IN` | every program a Node harness under the preload starts | not specified by this protocol | 4.3.4 |
| the variables of each harness kind, `HMZ_PI_TOOLS` among them | a harness of that kind | those of that clause | Section 5.2.2 of [PROCESSES]; 4.3.4 |
| `LITELLM_LOCAL_MODEL_COST_MAP`; `DATABASE_URL`, `LITELLM_MASTER_KEY`, `CONFIG_FILE_PATH` removed | the LiteLLM gateway | `True` | Section 5.5.1 of [PROCESSES] |
| `HUMANIZE_SHADOW` | `coganchor cog` where no mirror directory is given | not specified by this protocol | 4.3.2 |
| `HUMANIZE_TOKEN` | `coganchor anchor` hmz starts on this machine; the script of a Slurm job with way in `tcp` | not specified by this protocol; removed where there is no token | 4.3.3 |
| `ET_NETWORK_SECRET`; every other variable beginning with `ET_` removed | `easytier-core` | the derived secret | Section 11.2 of [PROCESSES] |
| `GIT_TERMINAL_PROMPT`, `GIT_SSH_COMMAND` | `git` of a backup | `0`; `ssh -o BatchMode=yes -o ConnectTimeout=20` where neither `GIT_SSH_COMMAND` nor `GIT_SSH` is set | Section 10.3 of [PROCESSES] |
| `GIT_OPTIONAL_LOCKS`, `GIT_PAGER`, `GIT_TERMINAL_PROMPT`, `GIT_EDITOR`, `GIT_AUTHOR_NAME`, `GIT_AUTHOR_EMAIL`, `GIT_COMMITTER_NAME`, `GIT_COMMITTER_EMAIL` | `git` on an env machine | those of that clause | Section 10.4 of [PROCESSES] |
| `DOCKER_HOST`, `DOCKER_CONTEXT`, `DOCKER_TLS`, `DOCKER_TLS_VERIFY`, `DOCKER_CERT_PATH` removed | `docker` for an endpoint other than the default | — | Section 9.1.1 of [PROCESSES] |
| `SSH_ASKPASS_REQUIRE` | the commands hmz runs to check that a runtime answers | `never` | 4.2.2 |
| `UV_NO_MODIFY_PATH` | the install of hmz on a `stdio:ssh` host | `1` | Section 12.2 of [PROCESSES] |
| `HUMANIZE_HMZ` | the environment the desktop application gives WSL on Windows | the value the application was started with | 3.10.1 |

**4.2.2** The commands hmz runs to check that a runtime answers MUST run with
`SSH_ASKPASS_REQUIRE=never`, in a session of their own, so that `ssh` asks no program and no
terminal for a password or a host key.

### 4.3. Values between hmz's own programs

**4.3.1** The daemon MUST set `HUMANIZE_AICHAN_LINK` on the host of an Ai-chan conversation alone
(Section 4.2.1 of [PROCESSES]); its value is not specified by this protocol.

**4.3.2** hmz MUST set `HUMANIZE_SHADOW` on the `coganchor cog` it starts where it names no mirror
directory on its command line; its value is not specified by this protocol.

**4.3.3** hmz MUST hand a `coganchor` process its token in `HUMANIZE_TOKEN` or in a file, never on
a command line (Section 6.2.4 and Section 6.3.3 of [PROCESSES]), and MUST remove `HUMANIZE_TOKEN`
from a `coganchor anchor` it starts with no token; its value is not specified by this protocol.

**4.3.4** The values of `HMZ_PRELOAD_AT`, `HMZ_PRELOAD_IN` and `HMZ_PI_TOOLS` are not specified by
this protocol; the preload MUST remove `HMZ_PRELOAD_AT` and `HMZ_PRELOAD_IN`, and itself from
`NODE_OPTIONS`, from the environment of a process that is not the harness program it was loaded
for.

## 5. Security Considerations

This section states no requirement of its own. It names the properties stated elsewhere in this
document on which the security of a user's machine and work depends.

- **Secrets in the environment.** A token, an account's credentials and the EasyTier secret travel
  in the environment of the program that needs them and on no command line (Section 4.3.3 and
  Section 4.2.1); any process of the same user that can read another's environment can read them.
- **Programs named by a variable.** `HUMANIZE_COGANCHOR`, `HUMANIZE_EASYTIER` and `HUMANIZE_HMZ`
  make hmz run the program they name in place of the one it carries or downloads and checks
  (Section 3.4.11, Section 3.4.13 and Section 3.10.1); whoever sets them chooses what runs.
- **Destinations named by a variable.** `HUMANIZE_RELEASES`, `HUMANIZE_PRICES` and
  `HUMANIZE_EASYTIER_NODES` move a connection elsewhere, and the first two turn it off (Section
  3.4.2, Section 3.4.3 and Section 3.4.12).
- **Proxies.** A harness whose network is cut reaches beyond this machine only through the proxy
  `coganchor internal fence` holds, which itself goes through the upstream proxy this machine's
  variables name (Section 3.8.5).

## 6. References

### 6.1. Normative References

- **[RFC2119]** Bradner, S., "Key words for use in RFCs to Indicate Requirement Levels", BCP 14, RFC
  2119, March 1997, <https://www.rfc-editor.org/info/rfc2119>.
- **[RFC8174]** Leiba, B., "Ambiguity of Uppercase vs Lowercase in RFC 2119 Key Words", BCP 14, RFC
  8174, May 2017, <https://www.rfc-editor.org/info/rfc8174>.
- **[CONCEPTS]** "The Humanize Protocol: Core Concepts and Functional Behaviour", [`concepts.md`](../concepts.md).
- **[HMZ]** "The Humanize Protocol: the program `hmz`", [`../cli/hmz.1.md`](../cli/hmz.1.md).
- **[HMZ-WEB]** "The Humanize Protocol: the command `hmz web`",
  [`../cli/hmz-web.1.md`](../cli/hmz-web.1.md).
- **[TUI]** "The Humanize Protocol: Terminal Interface", [`tui/tui.md`](../tui/tui.md).
- **[DESKTOP]** "The Humanize Protocol: Desktop Application", [`desktop/desktop.md`](../desktop/desktop.md).
- **[SETTINGS]** "The Humanize Protocol: Settings", [`settings.md`](settings.md).
- **[FILES]** "The Humanize Protocol: Files", [`files.md`](files.md).
- **[NETWORK]** "The Humanize Protocol: Network", [`network.md`](network.md).
- **[PROCESSES]** "The Humanize Protocol: Processes", [`processes.md`](processes.md).
