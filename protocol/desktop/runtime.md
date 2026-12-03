# The Humanize Protocol: Desktop Application Runtime

## Abstract

This document specifies the desktop application as the computer it runs on observes it: the
environment variables it reads and sets, the files it touches, the socket it holds, the
connections it opens and the programs it starts, on macOS and on Windows.

## Status of This Document

This document is one of the documents of the Humanize Protocol, which [README](../README.md)
lists. It is normative. It is cited by the tag [DESKTOP-RUNTIME].

## Table of Contents

- [1. Introduction](#1-introduction)
- [2. Terminology](#2-terminology)
- [3. Environment Variables the App Reads](#3-environment-variables-the-app-reads)
  - [3.1. Scope](#31-scope)
  - [3.2. Reading](#32-reading)
  - [3.3. The variables](#33-the-variables)
  - [3.4. Variables of the app's own tests](#34-variables-of-the-apps-own-tests)
- [4. Environments the App Gives the Programs It Starts](#4-environments-the-app-gives-the-programs-it-starts)
- [5. Files](#5-files)
- [6. Listeners](#6-listeners)
- [7. Outbound Connections](#7-outbound-connections)
  - [7.1. The destinations](#71-the-destinations)
  - [7.2. Releases of the app](#72-releases-of-the-app)
  - [7.3. uv in WSL](#73-uv-in-wsl)
  - [7.4. EasyTier](#74-easytier)
  - [7.5. Daemons](#75-daemons)
- [8. Programs](#8-programs)
  - [8.1. The programs](#81-the-programs)
  - [8.2. Rules common to every program](#82-rules-common-to-every-program)
  - [8.3. The login shell](#83-the-login-shell)
  - [8.4. Local](#84-local)
  - [8.5. `wsl.exe`](#85-wslexe)
  - [8.6. `ssh`](#86-ssh)
  - [8.7. `easytier-core`](#87-easytier-core)
  - [8.8. Installing hmz in WSL](#88-installing-hmz-in-wsl)
- [9. Security Considerations](#9-security-considerations)
- [10. References](#10-references)
  - [10.1. Normative References](#101-normative-references)

## 1. Introduction

This document states every effect of the app ([DESKTOP]) on the computer it runs on and, on
Windows, in WSL, beside those [DESKTOP] states: the environment variables it reads and those it
gives the programs it starts, the files it touches, the listener it holds, the outbound connections
it opens and the programs it starts.

Out of scope:

- What the app shows and does for the user: Section 3 of [DESKTOP].
- The files of the app, item by item: Section 4 of [DESKTOP]; Section 5 lists them and adds what
  Section 4 of [DESKTOP] does not state.
- The bytes the page and a daemon exchange over a pipe: [RPC]. The app carries them unchanged.
- What the page keeps and reaches with its own powers, WebRTC among them: [WEB] and
  [WEB-RUNTIME].
- What `hmz daemon connect --stdio` and the daemon do once started: [RPC] and [DAEMON].

The key words "MUST", "MUST NOT" and "MAY" in this document are to be interpreted as described in
BCP 14 [RFC2119] [RFC8174] when, and only when, they appear in all capitals, as shown here.

The conventions for numbering and citation are those of [README](../README.md).

## 2. Terminology

**2.1** The terms of Section 3.2 and Section 4.2 of [DESKTOP] carry their meanings here: the
**app**, the **app's version**, the **app's hmz**, the **page**, **WSL**, a **pipe**, a
**development build**, the **data directory** and the **log directory**.

**2.2** The **app's own environment** is the environment the operating system started the app
with.

**2.3** The **login environment** is the environment the login shell answers (Section 8.3), or,
where it does not answer within 5 seconds, the app's own environment on macOS and the
environment WSL gives a process on Windows; on Windows it is WSL's, not that of Windows.

**2.4** The **login shell** is, on macOS, `$SHELL` of the app's own environment, `/bin/zsh` where
`SHELL` is unset; on Windows, `$SHELL` of WSL, `/bin/sh` where it is unset.

**2.5** A variable is **set** where it is in the environment read with a value that is not the
empty string, and **unset** otherwise.

**2.6** A **route**, a **trusted** route and a **carrier** carry the meanings of Section 3.2 of
[RPC].

## 3. Environment Variables the App Reads

### 3.1. Scope

**3.1.1** Section 3 lists every environment variable the app reads. A variable Section 3 does not
name MUST NOT change what the app does; the variables the operating system's web view, and the
programs the app starts, read on their own account are theirs.

### 3.2. Reading

**3.2.1** A variable set to the empty string MUST be read as unset.

**3.2.2** Each variable MUST be read from the environment the table of Section 3.3 names, and from
no other.

### 3.3. The variables

**3.3.1** The app MUST read exactly the variables of the following table, each as the clause the
last column names states:

| Variable | Read from | Type | Where unset | Effect | Clause |
| --- | --- | --- | --- | --- | --- |
| `SHELL` | the app's own environment on macOS; the login environment | a path | `/bin/zsh` for the login shell on macOS; `/bin/sh` for Local and in WSL | the login shell | 3.3.2 |
| `HOME` | the login environment | a path | the user's home of the password database on macOS; `/` | the user's home; in WSL, the user's home there | 3.3.3 |
| `PATH` | the login environment | a list of directories | the directories of Section 3.5.3 of [DESKTOP] alone | where `hmz`, `uv` and `ssh` are found | 3.3.4 |
| `UV_TOOL_BIN_DIR` | the login environment | a directory | not added | one of the directories added to `PATH` | 3.3.4 |
| `HUMANIZE_HMZ` | the app's own environment on Windows; the login environment | a path, of WSL on Windows | the `hmz` the app finds or installs | the `hmz` the app runs | 3.3.5 |
| `COMPUTERNAME` | the app's own environment, on Windows | text | the empty string | this computer's host name | 3.3.6 |
| `ProgramData` | the app's own environment, on Windows | a path | no picture | where the picture a notification shows is kept | 3.3.7 |

**3.3.2** The login shell MUST be the program of Section 2.4. Local on macOS MUST be reached with
`$SHELL` of the login environment, `/bin/sh` where it is unset (Section 8.4).

**3.3.3** `HOME` MUST be the directory Local's process starts in on macOS, the directory under
which `~/.local/bin` and `~/.cargo/bin` of Section 3.4.6 and Section 3.5.3 of [DESKTOP] are read,
and, on Windows, WSL's home.

**3.3.4** `PATH` MUST be searched for `hmz` as Section 3.4.13 and Section 3.5.5 of [DESKTOP] state,
and for `uv` as Section 3.4.6 of [DESKTOP] states, only its absolute directories counting; the
app MUST append to it each directory of Section 3.5.3 of [DESKTOP], `$UV_TOOL_BIN_DIR` among them
where that is set, that it lacks.

**3.3.5** `HUMANIZE_HMZ` MUST name the `hmz` the app runs, as Section 3.4.12 of [DESKTOP] states;
on Windows the app MUST carry its own value into the login environment it gives WSL (Section 4.2).

**3.3.6** On Windows, `COMPUTERNAME` MUST be this computer's host name in the common name of the
app's device certificate (Section 4.3 of [RPC]); on macOS that name MUST be the host name the
system gives.

**3.3.7** On Windows, `ProgramData` MUST name the directory under which the app keeps the picture
its notifications show (Section 5.1.1); where it is unset, a notification MUST show no picture.

### 3.4. Variables of the app's own tests

**3.4.1** `HUMANIZE_QUIT_TEST` is read only by the test programs built from the app's source, so
that a test of quitting (Section 3.10 of [DESKTOP]) runs in a process of its own, which the test
program starts with `HUMANIZE_QUIT_TEST=1`. The app as released MUST NOT read it, and it MUST NOT
change what the app does.

## 4. Environments the App Gives the Programs It Starts

**4.1** A program the app starts MUST receive the app's own environment, except as the following
table states:

| Program | Environment | Clause |
| --- | --- | --- |
| Local's process on macOS (Section 8.4) | the login environment alone, every other variable removed | 8.4.1 |
| every program the app runs in WSL with an environment: `hmz`, `uv`, `/bin/sh` asking WSL something | the login environment alone, given whole through `/usr/bin/env -i` | 8.5.2 |
| Local's process on Windows (`stdio:wsl` without a distribution) | WSL's own, with `HUMANIZE_HMZ` set to the app's hmz, a path of WSL | 8.5.3 |
| `wsl.exe` run to learn whether WSL is there | the app's own, with `WSL_UTF8=1` | 8.5.4 |
| `easytier-core` | the app's own, every variable whose name begins with `ET_` removed, and `ET_NETWORK_SECRET` set to the derived secret | 8.7.2 |
| the script that installs hmz on the host of a `stdio:ssh` route | that host's, with `UV_NO_MODIFY_PATH=1` and `$HOME/.local/bin` and `$HOME/.cargo/bin` put in front of `PATH` | 8.6.4 |

**4.2** On Windows, the login environment MUST carry `HUMANIZE_HMZ` of the app's own environment
where it is set, so that every `hmz` the app runs in WSL is the one it names.

**4.3** The login environment MUST NOT keep `PWD`, `OLDPWD`, `SHLVL` or `_` of the login shell.

## 5. Files

**5.1** The app MUST create, write, read or remove exactly the files of the following table, each as
the clause the last column names states:

| Path | Created by | Mode | Written when | Removed when | Clause |
| --- | --- | --- | --- | --- | --- |
| the data directory | the app | the user's umask | the first file in it | by the user | Section 4.3.1 of [DESKTOP] |
| `.window-state.json` in the data directory | the app | the user's umask | the window moved or resized | by the user | Section 4.3.2 of [DESKTOP] |
| `identity/key.pem`, `identity/cert.pem` in the data directory | the first pipe on an untrusted route | `0700` directory, `0600` files; the user alone on Windows | once | by the user | Section 4.3.3 of [DESKTOP] |
| `easytier/<version>/` in the data directory | the first `easytier` route | executable by the user | once, after its check | by the user | Section 4.3.4 of [DESKTOP]; 7.4 |
| `easytier.json` in the data directory | the page setting an EasyTier entry | `0600`; the user alone on Windows | each entry set or removed, by atomic replacement | by the user | Section 4.3.6 of [DESKTOP] |
| `Humanize Desktop.log` in the log directory | the app | the user's umask | appended | over 40,000 bytes, replaced by an empty file | Section 4.4 of [DESKTOP] |
| `/tmp/ai_humanfia_humanize_si.sock`, macOS | the app | a socket | while the app runs | as the app quits | Section 4.5.1 of [DESKTOP]; 6 |
| a file the page downloads, in the Downloads folder | the app | the user's umask | the download | never by the app | Section 4.5.2 of [DESKTOP] |
| `tauri_current_app*`, `tauri_updated_app*`, macOS | the app | the user's umask | an update installed | as the installation ends | Section 4.5.3 of [DESKTOP] |
| the web view's data stores | the web view | the system's | as the page stores | by the user | Section 4.5.5 and Section 4.5.9 of [DESKTOP] |
| `%LOCALAPPDATA%\Humanize Desktop\`, Windows | the installer | the user alone | an install | an uninstall | Section 4.5.7 of [DESKTOP] |
| an update's installer under the temporary directory of Windows | the app | the user alone | an update installed | not specified by this protocol | Section 4.5.8 of [DESKTOP] |
| `%ProgramData%\ai.humanfia.humanize\logo.png`, Windows | the app | the system's | a notification, where it is missing or differs | never by the app | 5.1.1 |
| `~/.local/bin/uv` in WSL | the app | `0755` | an install where WSL has no `uv` | never by the app | Section 4.6.6 of [DESKTOP] |
| `uv-receipt.toml` of the installed `hmz` in WSL | read only | — | — | — | Section 4.6.1 of [DESKTOP] |
| `daemon.json` in `$XDG_RUNTIME_DIR/hmz`, or in `hmz-<uid>` or `humanize-<uid>` under `${TMPDIR:-/tmp}`, in WSL | read only | — | — | — | Section 4.7.1 of [DESKTOP] |
| `daemon.json` in `$XDG_RUNTIME_DIR/hmz`, and in `hmz-<uid>` and `humanize-<uid>` under each temporary directory, of the host of a `stdio:ssh` route | read only | — | — | — | 8.6.3 |
| a `.hmzepic` file opened with the app | read only | — | — | — | Section 4.7 of [DESKTOP] |

**5.1.1** On Windows, `logo.png` in `ai.humanfia.humanize` under the directory `ProgramData`
names MUST be the Humanize mark, 256 by 256 pixels in PNG, which every user of the computer can
read; the app MUST write it where it is missing or holds other bytes, and a toast MUST show it
(Section 3.9.1 of [DESKTOP]). It is kept there, not in the data directory, because Windows shows
no toast picture a user's own directory keeps from other users.

**5.2** The app MUST NOT read or write the settings file, the home, the machine directory or the
cache directory of hmz ([DAEMON-FILES]) but through the `hmz` processes it starts, except for the
`daemon.json` files of the table of Section 5.1, which it reads alone.

**5.3** The app MUST NOT write into the data directory of another application, nor a file outside
those of Section 5.1.

## 6. Listeners

**6.1** On macOS, the app MUST hold, while it runs, the Unix-domain stream socket
`/tmp/ai_humanfia_humanize_si.sock`, admitting by file mode the processes of the user, through
which a second copy of the app hands over to the first (Section 3.7.13 and Section 4.5.1 of
[DESKTOP]); on Windows it MUST use objects of the Windows session and no socket (Section 4.5.6 of
[DESKTOP]).

**6.2** The app MUST open no other listener: it MUST serve the page to its own web view without a
socket, and MUST NOT start `hmz web` or any other server (Section 3.5.4 of [DESKTOP]).

**6.3** The `easytier-core` the app starts for an `easytier` route MUST listen as Section 8.7
states.

## 7. Outbound Connections

### 7.1. The destinations

**7.1.1** The app MUST connect to exactly the destinations of the following table, each under the
conditions of the clause the last column names; the web view's own connections for the page
([WEB-RUNTIME]) are not the app's:

| # | Destination | Port | Protocol | Trigger | Data sent | Turned off by | Clause |
| --- | --- | --- | --- | --- | --- | --- | --- |
| D1 | `https://api.github.com/repos/humanfia/humanize/releases?per_page=30`, the `latest.json` of the newest release Section 3.11.2 of [DESKTOP] lets it take and the update that file names | 443 | HTTPS GET | 5 seconds after start, every 6 hours, `Check for Updates…` | the request alone | a development build | 7.2 |
| D2 | `https://github.com/astral-sh/uv/releases/download/0.12.24/uv-{arch}-unknown-linux-gnu.tar.gz` | 443 | HTTPS GET | installing hmz in a WSL with no `uv`, on Windows | the request alone | `HUMANIZE_HMZ`; a development build | 7.3 |
| D3 | the index PyPI serves to `uv`, and the Python `uv` fetches, from WSL | 443 | HTTPS | installing hmz in WSL, on Windows | what `uv` sends | `HUMANIZE_HMZ`; a development build | 7.3 |
| D4 | `https://github.com/EasyTier/EasyTier/releases/download/v2.6.4/easytier-{asset}-v2.6.4.zip` | 443 | HTTPS GET | the first `easytier` route where the binary is not kept | the request alone | not opening an `easytier` route | 7.4 |
| D5 | each node of the EasyTier entry of an `easytier` route, and the other end of its network | the node's; any | EasyTier's | an `easytier` route opened | EasyTier's protocol, the derived network name, pinned mutual TLS inside | closing the pipe | 7.4 |
| D6 | `tcp://{host}:{port}` of a route | the route's | TCP | a `tcp` route opened | pinned mutual TLS | closing the pipe | 7.5 |
| D7 | `ws://…` and `wss://…` of a route | the URL's | WebSocket [RFC6455] | a `ws` or `wss` route opened | pinned mutual TLS in binary messages | closing the pipe | 7.5 |
| D8 | the `{ws-url}` of a `relay:` route | the URL's | WebSocket | a `relay` route opened | the join, then pinned mutual TLS | closing the pipe | 7.5 |
| D9 | the host of a `stdio:ssh` route | 22, or the port given | ssh | a `stdio:ssh` route opened | ssh's | closing the pipe | 8.6 |
| D10 | `https://astral.sh/uv/0.12.24/install.sh`, and what it and `uv` download, from the host of a `stdio:ssh` route | 443 | HTTPS | installing hmz on that host after the user said yes | the requests alone | answering no | 8.6.4 |

**7.1.2** The app MUST send no error report, no usage data and nothing to a server of hmz's own:
hmz runs none.

### 7.2. Releases of the app

**7.2.1** Except in a development build, the app MUST read
`https://api.github.com/repos/humanfia/humanize/releases?per_page=30` 5 seconds after it starts,
every 6 hours after by the wall clock and when `Check for Updates…` is chosen, MUST then read the
`latest.json` of the newest release Section 3.11.2 of [DESKTOP] lets it take, and MUST download the
update that file names only where it is newer than its own version and can be installed (Section
3.11.5 and Section 3.11.11 of [DESKTOP]).

### 7.3. uv in WSL

**7.3.1** On Windows, where WSL has no `uv`, the app MUST download
`https://github.com/astral-sh/uv/releases/download/0.12.24/uv-{arch}-unknown-linux-gnu.tar.gz`,
`{arch}` WSL's architecture, `x86_64` or `aarch64`, at most 67 108 864 bytes, given up where it
does not connect within 30 seconds or does not end within 1800 seconds, and MUST refuse it unless
its SHA-256 is the one it pins for that architecture (Section 4.6.6 of [DESKTOP]).

**7.3.2** The `uv tool install` of Section 8.8 MUST fetch hmz from PyPI, and a Python of 3.12 or
later where WSL has none.

### 7.4. EasyTier

**7.4.1** The app MUST download EasyTier 2.6.4 from
`https://github.com/EasyTier/EasyTier/releases/download/v2.6.4/easytier-{asset}-v2.6.4.zip`,
`{asset}` one of `macos-aarch64`, `macos-x86_64` and `windows-x86_64` as the computer is, at most
134 217 728 bytes, given up where it does not connect within 30 seconds or does not end within
1800 seconds; it MUST refuse it unless its SHA-256 is the one it pins for that asset, which is the
one hmz pins, and MUST keep only `easytier-core` and, on Windows, the libraries beside it in the
zip, in `easytier/2.6.4/` of the data directory (Section 4.3.4 of [DESKTOP]).

**7.4.2** The app MUST NOT download a binary it keeps, and MUST refuse an `easytier` route, with
`EasyTier has no release for <os> <arch>`, on a computer of no asset of Section 7.4.1.

**7.4.3** The `easytier-core` of an `easytier` route MUST connect to each node the EasyTier entry
names, and to the other end of the network directly where it can; the app names no node of its
own.

### 7.5. Daemons

**7.5.1** The app MUST open a pipe only when the page asks for it (Section 3.12 of [DESKTOP]), over
the carrier its route names as Section 3.4 of [RPC] states, and MUST give up on it unless it opens
within 30 seconds, the time the user takes to answer whether to install hmz, the time hmz takes
to install and the time EasyTier takes to download not counted.

**7.5.2** Over an untrusted route, the app MUST carry the page's bytes only inside pinned mutual
TLS as its own device, offering the ALPN protocol `hmz`, as Section 4.4 of [RPC] states, pinning
the daemon id the page gives.

**7.5.3** Over a `relay:` route, the app MUST join the daemon it pins as a native client of the
relay, as Section 5.2 of [RELAY] states, and MUST carry the pinned mutual TLS of Section 7.5.2 on
the splice; over `ws`, `wss` and `relay` routes it MUST send at most 16 384 bytes in one binary
message.

**7.5.4** Over `wss://`, the app MUST check the server's certificate against the system's
certificate authorities; that TLS MUST NOT be taken for the daemon's.

**7.5.5** The app MUST NOT open a `webrtc:` route: the web view opens it with its own WebRTC
(Section 3.5.7 of [DESKTOP]).

**7.5.6** The app MUST NOT race the routes of one daemon, nor reconnect a pipe that drops: the page
asks for each pipe it opens.

## 8. Programs

### 8.1. The programs

**8.1.1** The app MUST start exactly the programs of the following table, each under the conditions
of the clause the last column names:

| # | Program | Machine | Trigger | Clause |
| --- | --- | --- | --- | --- |
| A1 | the login shell, `-ilc` | this Mac; WSL | once per launch | 8.3 |
| A2 | the login shell of the login environment, `-lc`, running `hmz daemon connect --stdio` | this Mac | a `stdio:local` pipe | 8.4 |
| A3 | `wsl.exe` | Windows | everything the app runs in WSL | 8.5 |
| A4 | `hmz --version`, and `/bin/sh` reading a receipt or `daemon.json`, in WSL | WSL | finding and installing the app's hmz | 8.8 |
| A5 | `uv tool install`, in WSL | WSL | installing the app's hmz | 8.8 |
| A6 | `ssh` | this Mac; WSL on Windows | a `stdio:ssh` pipe | 8.6 |
| A7 | `easytier-core` | this computer | an `easytier` pipe | 8.7 |
| A8 | the installer of an update | Windows | installing an update | Section 3.11.12 of [DESKTOP] |
| A9 | `/usr/bin/open` | macOS | opening an address in the default browser | Section 3.7.2 of [DESKTOP] |

### 8.2. Rules common to every program

**8.2.1** The app MUST start every program with an argument vector, without a shell between, except
where this section names a shell as the program.

**8.2.2** The app MUST start every program with the signals interrupt, terminate and hangup at
their defaults (Section 3.5.8 of [DESKTOP]).

**8.2.3** On Windows, the app MUST start every program with no console window.

**8.2.4** Every program the app started for a pipe MUST be stopped when that pipe closes (Section
3.12.8 of [DESKTOP]), and every program it started MUST be stopped as the app quits (Section 3.10
of [DESKTOP]); the epics on the daemon a pipe reached MUST keep going.

**8.2.5** A secret MUST NOT appear in any argument vector the app builds: the EasyTier secret
reaches `easytier-core` in its environment alone (Section 8.7.2).

### 8.3. The login shell

**8.3.1** On macOS, the app MUST read the login environment once per launch by running the login
shell as `<shell> -ilc <script>`, `<script>` printing the environment between two marks so that what
the profile prints is not read as part of it; on Windows it MUST run, through `wsl.exe`, `/bin/sh -c
'exec "${SHELL:-/bin/sh}" -ilc "$0"' <script>`.

**8.3.2** The app MUST read the environment once both marks are read, without waiting for the shell to end, and MUST take the
fallback of Section 2.3 where the shell does not answer within 5 seconds.

### 8.4. Local

**8.4.1** On macOS, the app MUST reach Local by running `$SHELL -lc 'exec /bin/sh -c <q>'`, `$SHELL`
of the login environment, `/bin/sh` where it is unset, from `HOME`, with the login environment
alone, `<q>` adding `$HOME/.local/bin` behind `PATH` where `PATH` lacks it and running `exec
"${HUMANIZE_HMZ:-hmz}" daemon connect --stdio`; the carrier MUST be its standard input and output
as Section 3.4.11 of [RPC] states, and what it writes on standard error MUST go to the app's log.

**8.4.2** The app MUST NOT run Local's process where it finds no `hmz` (Section 3.5.5 of
[DESKTOP]).

### 8.5. `wsl.exe`

**8.5.1** On Windows, the app MUST run every program in WSL as `wsl.exe [-d <distro>] --cd ~ --exec
[/usr/bin/env -i <NAME>=<value>…] <program> <args>…`, `-d <distro>` only for a `stdio:wsl:<distro>`
route.

**8.5.2** Where the app gives the program an environment, it MUST give it whole through
`/usr/bin/env -i`: `hmz`, `uv`, and `/bin/sh` asking WSL something, each MUST run in the login
environment alone.

**8.5.3** For `stdio:wsl[:<distro>]`, the app MUST run, through `wsl.exe` as Section 8.5.1 states,
`/usr/bin/env [HUMANIZE_HMZ=<hmz>] /bin/sh -c <s>`, `<hmz>` the app's hmz for the default
distribution alone, `<s>` printing its process id on standard error and then running, through WSL's
login shell, `"${HUMANIZE_HMZ:-hmz}" daemon connect --stdio` with `$HOME/.local/bin` put in front of
`PATH`.

**8.5.4** The app MUST learn whether WSL is there by running `true` through `wsl.exe`, with
`WSL_UTF8=1`, given up after 60 seconds; a failure MUST be read as Section 3.6.5 of [DESKTOP]
states.

### 8.6. `ssh`

**8.6.1** For a `stdio:ssh` route, the app MUST run the system's `ssh`, WSL's through `wsl.exe` on
Windows, as `ssh -T -o BatchMode=yes [-p <port>] [-i <identity>] [-J <jump>] [-o <option>]… -o
ConnectTimeout=20 -- [<user>@]<host> 'sh -c <script>'`, the options the route names in its order;
`ssh` keeping the first value of each option, batch mode holds.

**8.6.2** Every `<script>` MUST begin by putting `$HOME/.local/bin` and `$HOME/.cargo/bin` in front
of `PATH`.

**8.6.3** Before it connects, the app MUST probe the host with a script that prints the version
`hmz --version` says, whether `hmz daemon connect --help` succeeds, and whether the process
`daemon.json` names runs, `running`, `none` or `unknown`, `daemon.json` looked for in `hmz` under
`$XDG_RUNTIME_DIR` where that is an absolute path, then in `hmz-<uid>` and in `humanize-<uid>` under
each of `$TMPDIR`, `$TEMP`, `$TMP`, the Darwin user temporary directory, `/tmp` and `/var/tmp`; it MUST give up after 30
seconds with `<route> did not open within 30 seconds.`

**8.6.4** The app MUST install hmz on the host, with a script given up after 900 seconds, as the
following table maps what the probe found, `<wanted>` being the app's version as PyPI spells it:

| hmz there | Its daemon | Development build | Result |
| --- | --- | --- | --- |
| none | any | any | the page asks `hmz is not installed on <host>.`; on yes, install; on no, refuse with that text |
| `<wanted>` | any | no | use it |
| another release | `none` | no | install `<wanted>` |
| another release | `running` | no | use it; the page is told `hmz <there> there holds running epics; hmz <wanted> waits` |
| another release | `unknown` | no | use it; the page is told `Whether hmz <there> there runs epics is unknown; not replaced` |
| any release | any | yes | use it |

The install script MUST set `UV_NO_MODIFY_PATH=1`, MUST fetch
`https://astral.sh/uv/0.12.24/install.sh` with `curl`, else `wget`, only where the host has no
`uv`, and MUST run `uv tool install --force --python '>=3.12' '<requirement>'`, `<requirement>`
being `hmz==<wanted>`, or `hmz` for a development build, which then runs `uv tool uninstall hmz`
again where that `hmz` has no `hmz daemon connect`.

**8.6.5** After an install, the app MUST probe again, and MUST refuse the route with `hmz <wanted>
was installed, and hmz <there> answers.` where the version differs.

**8.6.6** An `hmz` there that has no `hmz daemon connect` MUST be refused with `hmz <there> on
<host> is too old to be reached: it has no daemon command.`

**8.6.7** The carrier MUST be the standard input and output of `ssh` running `exec hmz daemon
connect --stdio` there, as Section 3.4.11 of [RPC] states.

**8.6.8** The app MUST change no shell profile on the host, MUST NOT read or print an identity
file, and MUST answer no prompt of `ssh`.

### 8.7. `easytier-core`

**8.7.1** For an `easytier:<name>` route, the app MUST run the `easytier-core` it keeps (Section
7.4) as:

```text
easytier-core --network-name <name> --no-tun true --private-mode true --listeners tcp://0.0.0.0:0 udp://0.0.0.0:0 --dhcp true --tcp-whitelist 0 --udp-whitelist 0 --port-forward tcp://127.0.0.1:<local>/10.144.144.1:41817 --peers <node>…
```

`<name>` being the lowercase hexadecimal SHA-256 of `hmz-easytier-name`, a NUL and the entry's
secret, `<local>` a free TCP port of `127.0.0.1`, and `<node>` each node of the entry; its pipe
MUST be a TCP connection to `127.0.0.1:<local>` inside the TLS of Section 7.5.2, tried every 500
milliseconds until that TLS opens, `easytier-core` exits or the 30 seconds of Section 7.5.1 pass.

**8.7.2** Its environment MUST be the app's own with every variable whose name begins with `ET_`
removed and `ET_NETWORK_SECRET` set to the lowercase hexadecimal SHA-256 of `hmz-easytier-secret`, a
NUL and the entry's secret; the entry's secret MUST NOT reach it, and neither secret MUST be on its
command line.

**8.7.3** Its standard input, output and error MUST be the null device; it MUST run without
administrator or root rights and without a TUN device.

### 8.8. Installing hmz in WSL

**8.8.1** On Windows, the app MUST learn the version of the `hmz` in `~/.local/bin` of WSL by running
it as `hmz --version` in WSL, and the extras it was installed with by reading the
`uv-receipt.toml` of its uv tool, each given up after 20 seconds.

**8.8.2** The app MUST learn whether WSL's daemon runs by reading the first readable of
`$XDG_RUNTIME_DIR/hmz/daemon.json`, `${TMPDIR:-/tmp}/hmz-<uid>/daemon.json` and
`${TMPDIR:-/tmp}/humanize-<uid>/daemon.json` in WSL and running `kill -0` on the process it names (Section 3.4.9 of
[DESKTOP]).

**8.8.3** The app MUST install by running in WSL, from `$HOME`, `uv tool install --force --python
'>=3.12' --refresh-package hmz <requirement>` as Section 4.6.1 of [DESKTOP] states, through a
`/bin/sh` that runs `uv` as a job of its own and, on a hangup, interrupts it and kills it where it
has not stopped within 3 seconds, so that killing `wsl.exe` stops it as an interrupt would.

**8.8.4** The app MUST start no installer on macOS, for a development build, or where
`HUMANIZE_HMZ` is set (Section 4.6.2 of [DESKTOP]).

## 9. Security Considerations

This section states no requirement of its own.

- **Programs named by the environment.** Whoever sets `HUMANIZE_HMZ`, `SHELL`, `PATH` or
  `UV_TOOL_BIN_DIR` in the app's environment or the login shell's profile chooses the `hmz` and
  `uv` the app runs (Section 3.3).
- **Downloads.** `uv` and EasyTier are checked against SHA-256 digests the app pins (Section 7.3 and
  Section 7.4); the `uv` installer run on an ssh host and what `uv` fetches are fetched over HTTPS
  at a pinned version and not checked further (Section 7.3.2 and Section 8.6.4). An update of the
  app is taken only signed with the updater's key (Section 3.11.4 of [DESKTOP]).
- **Secrets.** The device key stays in the data directory (Section 5.1). The EasyTier secret stays in
  `easytier.json`; `easytier-core` gets only the derived secret, in its environment (Section 8.7.2).
- **Listeners.** The single-instance socket is the app's only listener; the `easytier-core` of an
  `easytier` route opens a TCP and a UDP port on every interface and lets no connection through
  from the network (Section 6 and Section 8.7).
- **Fixed paths.** `/tmp/ai_humanfia_humanize_si.sock` on macOS, and `daemon.json` under WSL's
  runtime or temporary directory on Windows, are fixed, predictable paths the app relies on (Section 5.1).

## 10. References

### 10.1. Normative References

- **[RFC2119]** Bradner, S., "Key words for use in RFCs to Indicate Requirement Levels", BCP 14, RFC
  2119, March 1997, <https://www.rfc-editor.org/info/rfc2119>.
- **[RFC6455]** Fette, I. and A. Melnikov, "The WebSocket Protocol", RFC 6455, December 2011,
  <https://www.rfc-editor.org/info/rfc6455>.
- **[RFC8174]** Leiba, B., "Ambiguity of Uppercase vs Lowercase in RFC 2119 Key Words", BCP 14, RFC
  8174, May 2017, <https://www.rfc-editor.org/info/rfc8174>.
- **[DESKTOP]** "The Humanize Protocol: Desktop Application", [`desktop.md`](desktop.md).
- **[WEB]** "The Humanize Protocol: Web Interface", [`web/web.md`](../web/web.md).
- **[WEB-RUNTIME]** "The Humanize Protocol: Web Interface Runtime", [`web/runtime.md`](../web/runtime.md).
- **[RPC]** "The Humanize Protocol: Daemon RPC", [`daemon/rpc.md`](../daemon/rpc.md).
- **[DAEMON]** "The Humanize Protocol: Daemon", [`daemon/daemon.md`](../daemon/daemon.md).
- **[DAEMON-FILES]** "The Humanize Protocol: Daemon Files", [`daemon/files.md`](../daemon/files.md).
- **[RELAY]** "The Humanize Protocol: Relay", [`relay/relay.md`](../relay/relay.md).
