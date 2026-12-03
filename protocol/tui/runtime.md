# The Humanize Protocol: Terminal Interface Runtime

## Abstract

This document specifies what the terminal interface of hmz takes from and gives to the machine it
runs on: the environment variables it reads and sets, the keys of the settings file it reads and
writes, the files it keeps, how it reaches daemons, the connections it opens and the programs it
starts.

## Status of This Document

This document is one of the documents of the Humanize Protocol, which README lists. It is
normative. It is cited by the tag [TUI-RUNTIME].

## Table of Contents

- [1. Introduction](#1-introduction)
- [2. Terminology](#2-terminology)
- [3. Environment Variables](#3-environment-variables)
  - [3.1. Reading](#31-reading)
  - [3.2. The variables](#32-the-variables)
  - [3.3. hmz's own variables](#33-hmzs-own-variables)
  - [3.4. Directories](#34-directories)
  - [3.5. The terminal](#35-the-terminal)
  - [3.6. Programs](#36-programs)
  - [3.7. Variables the interface sets](#37-variables-the-interface-sets)
- [4. Files](#4-files)
  - [4.1. Entries](#41-entries)
  - [4.2. The home and the machine directory](#42-the-home-and-the-machine-directory)
  - [4.3. The settings file](#43-the-settings-file)
  - [4.4. Prompt history](#44-prompt-history)
  - [4.5. The navigator's own file](#45-the-navigators-own-file)
  - [4.6. Caches](#46-caches)
  - [4.7. Flowverses and flows](#47-flowverses-and-flows)
  - [4.8. Exports and imports](#48-exports-and-imports)
  - [4.9. Files of reaching other daemons](#49-files-of-reaching-other-daemons)
- [5. Reaching a Daemon](#5-reaching-a-daemon)
  - [5.1. This machine's daemon](#51-this-machines-daemon)
  - [5.2. Daemons of other machines](#52-daemons-of-other-machines)
- [6. Outbound Connections](#6-outbound-connections)
  - [6.1. The destinations](#61-the-destinations)
  - [6.2. Releases of hmz](#62-releases-of-hmz)
  - [6.3. Flowverses and flows](#63-flowverses-and-flows)
  - [6.4. The price list](#64-the-price-list)
  - [6.5. Error reports](#65-error-reports)
  - [6.6. EasyTier](#66-easytier)
- [7. Programs the Interface Starts](#7-programs-the-interface-starts)
  - [7.1. The programs](#71-the-programs)
  - [7.2. Rules common to every program](#72-rules-common-to-every-program)
  - [7.3. The daemon](#73-the-daemon)
  - [7.4. Signing in](#74-signing-in)
  - [7.5. `ssh` and `wsl.exe`](#75-ssh-and-wslexe)
  - [7.6. hmz on another machine](#76-hmz-on-another-machine)
  - [7.7. `git`](#77-git)
  - [7.8. `easytier-core`](#78-easytier-core)
  - [7.9. The editor](#79-the-editor)
- [8. Security Considerations](#8-security-considerations)
- [9. References](#9-references)
  - [9.1. Normative References](#91-normative-references)

## 1. Introduction

This document specifies the runtime interface of the terminal interface [TUI]: every environment
variable its process reads and every one it sets, every key of the settings file it reads or
writes, every file it reads or writes outside an epic, the sockets it connects to, the outbound
connections it opens and the programs it starts.

The following are out of scope of this document and are specified where cited:

- What the interface draws and every command and key it takes: [TUI].
- The texts it shows: [TUI-TEXTS].
- The settings file as a whole, its schema, its lock and every key of it: [DAEMON-SETTINGS].
- The carrier, the handshake and the methods over which the interface talks to a daemon: [RPC] and
  [METHODS].
- The files, listeners and programs of the daemon itself: [DAEMON-FILES], [DAEMON-NETWORK] and
  [DAEMON-PROCESSES].

The key words "MUST", "MUST NOT" and "MAY" in this document are to be interpreted as described in
BCP 14 [RFC2119] [RFC8174] when, and only when, they appear in all capitals, as shown here.

The conventions for numbering and citation are those of README.

## 2. Terminology

**2.1** The **interface** is the terminal interface of [TUI]; **its process** is the process that
runs it, the `hmz` process run with no command.

**2.2** A variable is **set** where it is in the environment of the process that reads it with a
value that is not the empty string, and **unset** otherwise, except where Section 3 gives the empty
string an effect of its own.

**2.3** A **switch value** is a value compared after removing surrounding white space and
lower-casing its letters.

**2.4** `<config>`, `<data>`, `<state>` and `<cache>` are the four directories of the home of
[CONCEPTS], located as Section 3.4.1 states. `<tmp>` is the temporary directory of Section 3.4.2,
and the **machine directory** `<mdir>` is `hmz` in the directory `XDG_RUNTIME_DIR` names where that
is an absolute path naming a directory owned by the user, and `<tmp>/hmz-<uid>` otherwise, `<uid>`
being the numeric user identifier of the process.

**2.5** **Atomic replacement**, **UTC timestamp** and **umask mode** carry the meanings [CONCEPTS]
gives them.

**2.6** A **route**, a **trusted route** and a **daemon id** carry the meanings [CONCEPTS] gives
them.

## 3. Environment Variables

### 3.1. Reading

**3.1.1** The interface's process MUST read exactly the variables of Section 3.2. A variable this
section does not name MUST NOT change what the interface does, but where it is a variable of a
program the interface starts, which that program reads on its own account.

**3.1.2** A variable set to the empty string MUST be treated as unset unless this section says
otherwise.

**3.1.3** Where this section lists `on`, `off`, `true`, `false`, `yes`, `no`, `none`, `0` or `1` as
values, the interface MUST compare them as switch values.

### 3.2. The variables

**3.2.1** The interface's process MUST read the following variables, each as the clause the last
column names states:

| Variable | Type and grammar | Default | Effect | Clause |
| --- | --- | --- | --- | --- |
| `HUMANIZE_SENTRY` | `on`, `1`, `true`, `yes`; `off`, `0`, `false`, `no` | the answer kept | overrides whether error reports are sent | 3.3.1 |
| `HUMANIZE_RELEASES` | a URL holding `://`; a path; `off`, `0`, `no`, `none` or the empty string | `https://pypi.org/pypi/hmz/json` | where the newest release is learned | 3.3.2 |
| `HUMANIZE_PRICES` | a URL holding `://`; a path; `off`, `0`, `no`, `none` or the empty string | `https://openllmprices.com/data/prices.json` | where model prices are refreshed from | 3.3.3 |
| `HUMANIZE_NAME` | text | the login name | the user's name in the interface name | 3.3.4 |
| `HUMANIZE_EASYTIER` | a path | the downloaded binary | the `easytier-core` the interface runs | 3.3.5 |
| `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_STATE_HOME`, `XDG_CACHE_HOME` | an absolute path | `~/.config`, `~/.local/share`, `~/.local/state`, `~/.cache` | where the home is | 3.4.1 |
| `XDG_RUNTIME_DIR` | an absolute path | `<tmp>` | where the machine directory is | 3.4.2 |
| `TMPDIR`, `TEMP`, `TMP` | a path | `/tmp`, `/var/tmp`, `/usr/tmp` | the temporary directory | 3.4.2 |
| `HOME` | a path | the user's home of the password database | the user's home | 3.4.3 |
| `NO_COLOR`, `FORCE_COLOR`, `TERM` | text | unset | whether escapes are written; the theme | 3.5.1 |
| `TEXTUAL_THEME`, `COLORFGBG` | a theme's name; `<fg>;<bg>` | unset | the theme | 3.5.2 |
| `TMUX`, `TERM_PROGRAM`, `LC_TERMINAL` | text | unset | the keyboard protocol | 3.5.3 |
| `TMUX`, `STY`, `VTE_VERSION`, `TERM_PROGRAM`, `WT_SESSION`, `TERM` | text | unset | which sequence tells the system of a notice | 3.5.4 |
| `LC_ALL`, `LC_MESSAGES`, `LANG` | a locale name | `en` | the language System stands for | 3.5.5 |
| `PATH` | a list of directories | the system's | where programs are found | 3.6.1 |
| `SHELL` | a path | `/bin/sh` | the login shell a `stdio:` route runs | 3.6.2 |
| `VISUAL`, `EDITOR` | a command | `vi` | the editor of Section 7.20.6 of [TUI] | 3.6.3 |

### 3.3. hmz's own variables

**3.3.1** `HUMANIZE_SENTRY` set to `on`, `1`, `true` or `yes` MUST make the answer in effect yes,
and set to `off`, `0`, `false` or `no` MUST make it no, for the interface's process alone and
whatever `enable_sentry` holds; it MUST NOT write any setting. Unset or holding any other value, it
MUST leave the answer in effect to `enable_sentry` (Section 4.3).

**3.3.2** `HUMANIZE_RELEASES` MUST name the URL, where it holds `://`, or else the file, from which
the interface learns the newest release (Section 6.2); set to `off`, `0`, `no`, `none` or the empty
string it MUST turn asking off.

**3.3.3** `HUMANIZE_PRICES` MUST name the URL, where it holds `://`, or else the file, from which
the interface refreshes the price list (Section 6.4); set to `off`, `0`, `no`, `none` or the empty
string it MUST turn refreshing off.

**3.3.4** `HUMANIZE_NAME` MUST name the user, in place of the login name, in the interface name
(Section 2.23 of [TUI]).

**3.3.5** `HUMANIZE_EASYTIER` MUST name an EasyTier binary for the interface to run in place of the
one it downloads (Section 6.6); one that names no existing file MUST be ignored.

### 3.4. Directories

**3.4.1** `<config>`, `<data>`, `<state>` and `<cache>` MUST be `hmz` in the directory that
`XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_STATE_HOME` and `XDG_CACHE_HOME` respectively name where it
is an absolute path, and in `$HOME/.config`, `$HOME/.local/share`, `$HOME/.local/state` and
`$HOME/.cache` respectively otherwise; a value that is not an absolute path MUST be treated as
unset.

**3.4.2** `<tmp>` MUST be the first of the directories `TMPDIR`, `TEMP` and `TMP` name that exists
and the user can write in, else the first of `/tmp`, `/var/tmp` and `/usr/tmp` that is one.
`XDG_RUNTIME_DIR` MUST locate `<mdir>` as Section 2.4 states.

**3.4.3** `HOME` MUST name the user's home directory; where it is unset, the interface MUST take
the home the system's password database gives.

### 3.5. The terminal

**3.5.1** The interface's process MUST write escapes to a stream other than the screen it draws
only where the first of the following that holds says so: `NO_COLOR` set, which says no; `TERM`
`dumb`, which says no; `FORCE_COLOR` set and not `0`, which says yes; the stream a terminal, which
says yes; otherwise no. `FORCE_COLOR` MUST NOT make a stream that is not a terminal be treated as
one for any other purpose. `NO_COLOR` set MUST also decide the theme as Section 3.3 of [TUI] states.

**3.5.2** `TEXTUAL_THEME` MUST name the theme of the interface, as Section 3.3 of [TUI] states; a
name the interface does not have MUST be ignored. `COLORFGBG` MUST say the terminal's background is
light exactly where what follows its last `;` is `7` or `15`, and dark otherwise, the interface
asking the terminal nothing (Section 3.3 and Section 32.2.3 of [TUI]).

**3.5.3** Where `TMUX` is unset and either `TERM_PROGRAM` is `iTerm.app` or `LC_TERMINAL` is
`iTerm2`, the interface's process MUST hold `TEXTUAL_DISABLE_KITTY_KEY=1` in its environment before
the interface starts, unless that variable is already set.

**3.5.4** `TMUX`, `STY`, `VTE_VERSION`, `TERM_PROGRAM`, `WT_SESSION` and `TERM` MUST decide the
sequence that tells the system of a notice as Section 32.4.1 of [TUI] states, a terminal known to
show OSC 9 being one whose `TERM_PROGRAM` is `iTerm.app`, `ghostty`, `WezTerm`, `kitty` or
`WarpTerminal`, one with `WT_SESSION` set, or one whose `TERM` is `xterm-kitty` or `xterm-ghostty`.

**3.5.5** `LC_ALL`, `LC_MESSAGES` and `LANG` MUST decide the language System stands for as Section
32.3.2 of [TUI] states.

### 3.6. Programs

**3.6.1** `PATH` MUST be searched for every program the interface starts by name (Section 7).

**3.6.2** `SHELL` MUST be the login shell a `stdio:local` route runs (Section 7.5.3), `/bin/sh`
where it is unset.

**3.6.3** `VISUAL`, else `EDITOR`, else `vi`, MUST be the editor of Section 7.9.

### 3.7. Variables the interface sets

**3.7.1** A program the interface starts MUST receive the environment of the interface's process,
`TEXTUAL_DISABLE_KITTY_KEY` of Section 3.5.3 included where it holds it, but for the variables of
the following table:

| Variable | Set on | Value | Clause |
| --- | --- | --- | --- |
| `TMPDIR` | the daemon the interface starts | the interface's `<tmp>` | 7.3.1 |
| `UV_NO_MODIFY_PATH` | the install of hmz on a `stdio:ssh` host | `1` | 7.6.2 |
| `ET_NETWORK_SECRET`; every other variable beginning with `ET_` removed | `easytier-core` | the derived secret | 7.8.2 |

## 4. Files

### 4.1. Entries

**4.1.1** The interface MUST read and write, outside an epic directory and a workspace, exactly the
entries of the following table, each as the clause the last column names states:

| Path | Read or written | Format | Clause |
| --- | --- | --- | --- |
| `<config>/settings.toml`, `<config>/.settings.toml.lock` | read; written under the lock | TOML; empty | 4.3 |
| `<state>/history.jsonl` | read; appended | JSON Lines | 4.4 |
| `<state>/navigator.json` | read; written | JSON | 4.5 |
| `<mdir>/prices.json` | read; written by atomic replacement | JSON | 4.6.1 |
| `<mdir>/releases.json` | read; written by atomic replacement | JSON | 4.6.2 |
| `<state>/web-port` | read | decimal digits | 4.6.3 |
| `<data>/flowverses/` and everything under it | read; written | as [DAEMON-FILES] lays it out | 4.7 |
| `<data>/flows/<flow>/` | read; written on **Copy here** | a flow | 4.7.3 |
| an archive where the user says, a `.hmzepic` the user names | written; read | `.hmzepic` | 4.8.2 |
| `<data>/identity/<machine>/key.pem`, `cert.pem` | read; written once | PEM | 4.9.1 |
| `<cache>/easytier/<version>/` | read; written once | EasyTier's binaries | 4.9.2 |
| `<mdir>/daemon.sock`, `<mdir>/daemon.json`, `<mdir>/daemon.log` | connected to; read; appended by the daemon it starts | socket; JSON; text | 5.1 |
| `<tmp>/hmz.<random>/` | written; removed | a copy of one file of an env | 7.9.1 |

### 4.2. The home and the machine directory

**4.2.1** The interface MUST NOT create any of `<config>`, `<data>`, `<state>` and `<cache>` before
it first writes a file under it, MUST then create every missing directory on that file's path, and
MUST NOT remove any of them.

**4.2.2** The interface MUST create `<mdir>` with mode `0700` where it does not exist, the first
time it needs an entry in it, and MUST refuse to use it where it is not a directory, is not owned by
the user, or is writable by its group or by others, saying `<mdir> is not a directory only this user
can write; remove it`. It MUST NOT remove `<mdir>`, and MUST create again, when it next needs it,
every entry of it that is missing.

**4.2.3** Every file the interface creates with no mode stated here MUST have the umask mode, and
every timestamp it writes MUST be a UTC timestamp unless the clause of that file states another
format.

### 4.3. The settings file

**4.3.1** The interface MUST read and write the settings file `<config>/settings.toml` as
[DAEMON-SETTINGS] specifies its format, its schema and its lock, and MUST read and write only the
keys of the following table, each written only when its row says:

| Key | Read for | Written when |
| --- | --- | --- |
| `enable_sentry` | whether error reports are sent (Section 6.5) | the user answers the box of Section 19.13 of [TUI] or sets **Error reports** |
| `details` | Section 19.3 of [TUI] | the user sets **Details** |
| `every_epic` | Section 17.1.2 of [TUI] | the user turns the list of `/epics` |
| `notifications` | Section 19.4 of [TUI] | the user saves the Notifications page |
| `chat.prefer` | Section 7.22 of [TUI] | the user sets **Chat prefers for `$`** |
| `harness_sessions` | Section 7.12.5.4 and Section 27.1.3 of [TUI] | the user sets **Harness sessions** |
| `ai_chan` | the default nous of Section 7.19.3 of [TUI] | an Ai-chan conversation is made |
| `tui` | Section 32.5 of [TUI] | the user chooses a theme, an appearance or a language |
| `daemons` | the daemons of other machines (Section 5.2) | the user adds, edits, pairs or removes a daemon, and a daemon of `id` `""` is first reached over a trusted route |
| `easytier` | the EasyTier entry an `easytier:` route names (Section 7.8) | never |
| `workspaces.<path>.flow`, `workspaces.<path>.flows.<flow>` | the setup of `/flow` and the New epic page | a flow's setup is saved or an epic is started from the New epic page |
| `workspaces.<path>.chat.agent` | the chat agent of Section 3.1 of [TUI] | a chat is started, or a chat's agent changed, from the interface |
| `workspaces.<path>` | Section 19.11 of [TUI] | **Forget** is saved, which removes it whole |

**4.3.2** Each write MUST change exactly one key of the table, keep every other writer out by
`<config>/.settings.toml.lock` while it reads the file, makes that change and replaces the file by
atomic replacement, apply the change to the content the file holds at that moment, set `spelling`
to `2`, and leave every other key, those the schema does not name included, as it is; a write that
cannot keep the other writers out within 30 seconds MUST proceed without keeping them out.

**4.3.3** The interface MUST NOT wait for a writer to read the file, MUST read a file that is
missing, unreadable or not valid TOML as holding no settings, MUST read a value the schema refuses
as absent, and MUST NOT write over a file that is unreadable or not valid TOML.

**4.3.4** Where a write of `enable_sentry`, `details`, `every_epic`, `chat.prefer`,
`harness_sessions`, `ai_chan`, `tui` or a workspace entry fails, or the file is unreadable, the
interface MUST keep the change in effect for itself for as long as it runs and MUST NOT report an
error. Where a write of `daemons` or `notifications` fails, or the file is unreadable, the interface
MUST refuse the change with an error that names the file.

**4.3.5** The interface MUST NOT read or write `tui` of the settings of another machine's daemon.

### 4.4. Prompt history

**4.4.1** `<state>/history.jsonl` MUST be a JSON Lines file of the lines sent at the interface's
editor, in the order sent, each line a JSON object with exactly the keys `at`, the moment it was
sent as `YYYY-MM-DDTHH:MM:SS.ffffffZ` in UTC with microsecond precision; `workdir`, the absolute
path, symbolic links resolved, of the directory the interface ran in; and `text`, the line sent. A
line of the file that is not valid JSON MUST be skipped.

**4.4.2** The interface MUST append one line to `<state>/history.jsonl` for each line sent, except a
line of white space alone and a line equal to the newest line of its history list, and MUST NOT
truncate, rewrite or remove the file; the user MAY delete it at any time.

**4.4.3** The history list (Section 22.6 of [TUI]) MUST be, as the interface opens, the `text` of
every line of the file whose `workdir` is the directory it runs in, oldest first, or of every line
of the file where no line has that `workdir`, leaving out each line of white space alone and each
line equal to the one before it in the list; every line then appended MUST be added to its end.

### 4.5. The navigator's own file

**4.5.1** `<state>/navigator.json` MUST hold what Section 27.2.8 and Section 33.4.3 of [TUI] keep,
MUST be read and written by the interface alone, and MUST NOT be sent to a daemon; its members are
not specified by this protocol. A file that is missing or cannot be read MUST be read as keeping
nothing; the user MAY delete it at any time.

### 4.6. Caches

**4.6.1** `<mdir>/prices.json` MUST be written as Section 7.4.1 and Section 4.6.1
state, from the source of Section 3.3.3, where it is older than 24 hours and the interface asks for
prices.

**4.6.2** `<mdir>/releases.json` MUST be the JSON object `{"latest": <string>}`, the newest release
of hmz the source of Section 3.3.2 names, written by atomic replacement on each successful ask
(Section 6.2), which replaces the release kept.

**4.6.3** The interface MUST read `<state>/web-port`, which `hmz web` writes, as the port of the
page's address (Section 10.15 of [TUI]) where it holds a port from 1 to 65535 as decimal digits,
and as no port otherwise; it MUST NOT write it.

### 4.7. Flowverses and flows

**4.7.1** The interface MUST keep the flowverses it adds, fetches and removes, and the flows it
installs, updates and uninstalls, under `<data>/flowverses/` as Section 4.7.1 lays them
out, and MUST NOT remove `<data>/flowverses/official/`.

**4.7.2** The interface MUST treat as installed exactly the directories whose `.installed.json`
names the flowverse, the owner and the flow of their path.

**4.7.3** The interface MUST NOT create, modify or remove an entry of `<data>/flows/`, but for
**Copy here** (Section 16.2.5 of [TUI]), which writes the copy to `<data>/flows/.<flow>.<random>/`
and renames it to `<data>/flows/<flow>/`.

### 4.8. Exports and imports

**4.8.1** The interface MUST NOT write `<epic>/traces/export.trace.json`, nor anything else in an
epic directory, for an export: the daemon packs the archive (Section 17.2.10 of [TUI]).

**4.8.2** An export MUST write a `.hmzepic` archive, as Section 4.8.2 specifies one,
at the file or into the directory the user gives (Section 17.2.6 of [TUI]), and an import MUST read
one from the path the user gives (Section 17.1.5 of [TUI]); the interface MUST NOT write an archive
anywhere else.

### 4.9. Files of reaching other daemons

**4.9.1** The interface MUST present this machine's device identity, `<data>/identity/<machine>/`
as Section 4.14.1 to Section 4.14.3 of [DAEMON-FILES] state, on a pinned mutual TLS route to a daemon
of another machine, creating it where it is missing as that section states, and MUST NOT read or
write `devices.yaml` there.

**4.9.2** The interface MUST keep the EasyTier binaries it downloads (Section 6.6) in
`<cache>/easytier/<version>/`, each executable by the user, MUST NOT leave there a binary that has
not passed the check of Section 6.6.1, and MUST NOT download again a binary present there.

## 5. Reaching a Daemon

### 5.1. This machine's daemon

**5.1.1** The interface MUST reach this machine's daemon over the Unix-domain socket
`<mdir>/daemon.sock`, as the carrier of [RPC], and MUST read a daemon as present only where
`<mdir>/daemon.json` names a running process and the socket accepts a connection within 1 second,
never on the strength of the socket file alone.

**5.1.2** Where the full path of the socket exceeds 103 bytes, the interface MUST connect to it
through a link in a directory of its own under `/tmp`.

**5.1.3** Where no daemon is present, the interface MUST start one (Section 7.3).

### 5.2. Daemons of other machines

**5.2.1** The interface MUST reach a daemon of another machine by the routes `daemons` holds for it
(Section 4.3), in their order, as [RPC] specifies a route's carrier, opening a route when the
interface first needs that daemon or the user asks to connect to it.

**5.2.2** Each route MUST be started 250 milliseconds after the one before it, the first that opens
to the daemon id the interface pins for that daemon MUST be kept, and the others MUST be closed. A
route that has not opened within 30 seconds MUST be given up, the time the user takes to answer
whether to install hmz (Section 7.6) and the time the install takes not counted.

**5.2.3** The interface MUST NOT open an untrusted route of a daemon whose id it does not pin, and
MUST NOT dial an entry of `id` `""` whose first route is `easytier:` until it is paired or reached
over a trusted route.

**5.2.4** `tcp://{host}:{port}` MUST be a TCP connection to that host and port; `ws://…` and
`wss://…` a WebSocket [RFC6455] on that URL, its binary messages each at most 1 048 576 bytes;
`easytier:<name>` a TCP connection to the port of `127.0.0.1` the `easytier-core` of Section 7.8
forwards; `relay:` a WebSocket to the relay at its URL; `stdio:ssh` and `stdio:wsl` the standard
streams of the program of Section 7.5.

**5.2.5** A session to a daemon of another machine that drops MUST be tried again after 1 second,
the wait doubling after each further failure up to 60 seconds, and starting again at 1 second once
a session is up.

**5.2.6** A program the interface started to reach a daemon of another machine -- `ssh`,
`wsl.exe`, `easytier-core` -- MUST be stopped once the interface lets go of that daemon; the epics
on that machine MUST keep going.

## 6. Outbound Connections

### 6.1. The destinations

**6.1.1** Beside the daemons of Section 5, the interface MUST connect to exactly the destinations
of the following table, each under the conditions of the clause the last column names:

| Destination | Port | Protocol | Trigger | Data sent | Turned off by | Clause |
| --- | --- | --- | --- | --- | --- | --- |
| `https://pypi.org/pypi/hmz/json`, or the URL `HUMANIZE_RELEASES` names | 443 | HTTPS GET | the interface starting, where the release kept is older than 24 hours | the request alone, `User-Agent: humanize` | `HUMANIZE_RELEASES=off` | 6.2 |
| `https://github.com/humanfia/flowverse` and the URL of each added flowverse | 443, or 22 for an ssh URL | git over HTTPS or ssh | the interface starting; a fetch the user asks for | git's requests for the head at depth 1 | cannot be turned off | 6.3 |
| the repository of a flow, `https://github.com/{owner}/{repo}` or the URL its index names | 443, or 22 | git over HTTPS or ssh | installing or updating a flow | git's requests | not installing flows | 6.3.3 |
| `https://openllmprices.com/data/prices.json`, or the URL `HUMANIZE_PRICES` names | 443 | HTTPS GET | the interface starting, where the list kept is older than 24 hours | the request alone, `User-Agent: humanize` | `HUMANIZE_PRICES=off` | 6.4 |
| `https://o4511914126344192.ingest.us.sentry.io` | 443 | HTTPS POST | a crash report or a halt report | Section 6.5.3 | `enable_sentry` not true, or `HUMANIZE_SENTRY=off` | 6.5 |
| `https://github.com/EasyTier/EasyTier/releases/download/v2.6.4/easytier-{asset}-v2.6.4.zip` | 443 | HTTPS GET | the first `easytier:` route where the binary is not kept | the request alone | `HUMANIZE_EASYTIER` naming a binary | 6.6.1 |
| each node URL of the EasyTier entry, and the other end of the network | the node's; any | EasyTier's | an `easytier:` route | EasyTier's protocol, the derived network name, pinned mutual TLS inside | removing the route | 6.6.2 |
| the host of a `stdio:ssh` route | 22, or the port given | ssh | a route opened; a probe; an install | ssh's | not naming the host | 7.5 |
| `https://astral.sh/uv/0.12.24/install.sh`, and what it and `uv` download, from the remote machine | 443 | HTTPS | installing hmz on a `stdio:ssh` host the user said yes to | the requests alone | answering **Not now** | 7.6 |

### 6.2. Releases of hmz

**6.2.1** The interface MUST ask the release source for the newest release with an HTTP GET with
`Accept: application/json` and `User-Agent: humanize`, given up after 10 seconds, sending nothing
about the user, the machine or any workspace beyond what that request requires, and only where the
release kept is absent or older than 24 hours.

**6.2.2** A source that does not answer, or answers with no valid version, MUST be read as having no
newest release, and MUST leave the release kept unchanged.

**6.2.3** `HUMANIZE_RELEASES` set to a URL MUST replace the destination, and set to a path MUST make
the interface read that file and connect to nothing.

### 6.3. Flowverses and flows

**6.3.1** As it starts, the interface MUST fetch the index of every flowverse that has a URL, one at
a time, except a clone the user has changed, `official` included where it was never fetched; it
MUST install nothing by that fetch.

**6.3.2** The index of `official` MUST be `https://github.com/humanfia/flowverse`; every other index
MUST be the URL the user added, `{owner}/{repo}` standing for `https://github.com/{owner}/{repo}`.

**6.3.3** Installing or updating a flow MUST clone the repository the index names for it.

### 6.4. The price list

**6.4.1** The interface MUST fetch the price list with `Accept: application/json` and `User-Agent:
humanize`, given up after 20 seconds, only where the list kept is absent or older than 24 hours,
and at most once an hour.

**6.4.2** `HUMANIZE_PRICES` set to a path MUST make the interface read that file and connect to
nothing.

### 6.5. Error reports

**6.5.1** The interface MUST send error reports to `o4511914126344192.ingest.us.sentry.io` alone,
over HTTPS, and only while the answer in effect is yes (Section 3.3.1); no setting MUST change the
destination.

**6.5.2** The interface MUST send only the crash reports and the halt reports Section 9.3 of
[DAEMON] states, for its own process: no report of a logged message, no timing data and no
profile.

**6.5.3** A report MUST hold what Section 9.4 of [DAEMON] lists and nothing Section 9.5 of [DAEMON] forbids, and, as a report of the interface, the Python version, the operating
system, the installed harnesses by name, each account by harness, name and way of signing in, the
skill names each harness would load, and each flowverse by name with whether it has been fetched.
The interface MUST NOT attach to it the address it is sent from.

### 6.6. EasyTier

**6.6.1** The interface MUST download EasyTier 2.6.4 from
`https://github.com/EasyTier/EasyTier/releases/download/v2.6.4/easytier-{asset}-v2.6.4.zip`,
`{asset}` one of `macos-aarch64`, `macos-x86_64`, `linux-x86_64`, `linux-aarch64` and
`windows-x86_64`, MUST check the zip against the SHA-256 it pins for that asset, and MUST download
none where `HUMANIZE_EASYTIER` names an existing binary.

**6.6.2** The `easytier-core` the interface starts MUST connect to each node the EasyTier entry
names, and to the other end of the network directly where it can, and MUST listen on
`tcp://0.0.0.0:0` and `udp://0.0.0.0:0`, without a TUN device, without root and creating no network
interface.

## 7. Programs the Interface Starts

### 7.1. The programs

**7.1.1** The interface MUST start exactly the programs of the following table, each under the
conditions of the clause the last column names:

| Program | Machine | Trigger | Clause |
| --- | --- | --- | --- |
| `<python>` running the daemon | this machine | no daemon is present | 7.3 |
| a harness's sign-in command | this machine | making an account by a way that runs a command | 7.4 |
| `/bin/sh` → login shell → `hmz daemon connect --stdio` | this machine, an ssh host, WSL | a `stdio:` route opened | 7.5 |
| `ssh` | this machine | a `stdio:ssh` route; probing or installing hmz there | 7.5 |
| `wsl.exe` | Windows | a `stdio:wsl` route | 7.5 |
| `/bin/sh` scripts, `curl` or `wget`, `uv` | an ssh host | probing and installing hmz there | 7.6 |
| `git` | this machine | fetching a flowverse's index; installing a flow | 7.7 |
| `easytier-core` | this machine | an `easytier:` route | 7.8 |
| the editor of Section 3.6.3 | this machine | `e` on a file of `/env` | 7.9 |

`<python>` is the Python interpreter that runs the interface.

### 7.2. Rules common to every program

**7.2.1** The interface MUST start every program with an argument vector, without a shell between,
except where this section names `/bin/sh`, a login shell or the editor's command line as the
program.

**7.2.2** A secret MUST NOT appear in any argument vector the interface builds: an account's
variables MUST be passed in the environment, and a secret a program reads on standard input MUST
be written to its standard input.

### 7.3. The daemon

**7.3.1** The interface MUST start the daemon as `<python>` running hmz, in a new session with no
controlling terminal, its standard input `/dev/null`, its standard output and standard error
appended to `<mdir>/daemon.log`, and its environment the interface's with `TMPDIR` set to the
interface's `<tmp>`; it MUST wait at most 10 seconds for it to come up.

**7.3.2** Two clients racing to start a daemon MUST end with one daemon, which both reach.

### 7.4. Signing in

**7.4.1** A way in that runs a command MUST run, on the terminal the interface is drawn on, with
the account's credential files in place of the harness's own, exactly one of: `claude auth login
[--console]`; `agy`; `codex login [--device-auth]`, a key or token given on standard input;
`cursor-agent login`; `grok login [--device-auth]`; `kimi login`; `mcode login`, `mcode provider
set-minimax-key`, `mcode provider add`; `mimo auth login`; `opencode auth login`; `pi`.

### 7.5. `ssh` and `wsl.exe`

**7.5.1** For a `stdio:ssh` route, the interface MUST run the system's `ssh` as:

```text
ssh <route options>… -T -o BatchMode=no -o ServerAliveInterval=30 [-p <port>] [<user>@]<host> 'exec …'
```

where `<route options>` are, first, `-o BatchMode=yes -o ConnectTimeout=30`, then the route's
identity file, proxy jump and options as `-o IdentityFile=…`, `-o ProxyJump=…` and `-o
<Keyword>=<value>` in the order given, so that batch mode holds; the remote command MUST be that of
Section 7.5.3, with `$HOME/.local/bin` put in front of `PATH`. For a probe and an install (Section
7.6), `-o ConnectTimeout=20` MUST stand in place of `-o ConnectTimeout=30`.

**7.5.2** For a `stdio:wsl[:<distro>]` route, the interface on Windows MUST run `wsl.exe [-d
<distro>] --exec /bin/sh -c 'exec "${SHELL:-/bin/sh}" -lc …'`, the command of Section 7.5.3 with
`$HOME/.local/bin` put in front of `PATH`.

**7.5.3** For `stdio:local`, the interface MUST run `/bin/sh -c 'exec "${SHELL:-/bin/sh}" -lc
<q>'`, where `<q>` runs `/bin/sh -c`, which adds `$HOME/.local/bin` behind `PATH` where `PATH` lacks
it and then runs `exec hmz daemon connect --stdio`, the carrier handed to it as descriptors 3 and 4
and what the login shell's profile prints sent to standard error.

**7.5.4** The interface MUST reach another machine by ssh only with the system `ssh`, the user's own
keys and the user's ssh configuration; an `ssh` that would need a password or an unknown host key
MUST fail with what `ssh` said. The interface MUST NOT read or print an identity file, and MUST pass
no destination that starts with `-` or holds a space, a tab, a line feed, a carriage return or a
NUL.

### 7.6. hmz on another machine

**7.6.1** Before opening a `stdio:ssh` route, the interface MUST run over the `ssh` of Section 7.5.1
a `/bin/sh` script, with `$HOME/.local/bin` and `$HOME/.cargo/bin` in front of `PATH`, that prints
the version `hmz --version` says, whether `hmz daemon connect --help` succeeds, and whether the
process `daemon.json` names runs, `daemon.json` looked for in `hmz` under `$XDG_RUNTIME_DIR` where
that is an absolute path, then in `hmz-<uid>` and in `humanize-<uid>` under each of `$TMPDIR`,
`$TEMP`, `$TMP`, the Darwin user temporary directory, `/tmp` and `/var/tmp`; it MUST be given up after 60 seconds.

**7.6.2** Where the probe finds no hmz there, or one of another release, and the user has answered
**Install** (Section 19.5.4 of [TUI]) where none was there, the interface MUST run there, given up
after 900 seconds:

```sh
export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"; export UV_NO_MODIFY_PATH=1;
if ! command -v uv >/dev/null 2>&1; then
  if command -v curl >/dev/null 2>&1; then curl -LsSf https://astral.sh/uv/0.12.24/install.sh | sh
  else wget -qO- https://astral.sh/uv/0.12.24/install.sh | sh; fi
fi
uv tool install --force --python '>=3.12' '<wanted>'
```

`<wanted>` being `hmz==<version>` of the interface's release, or `hmz` for a development build,
which is then removed again with `uv tool uninstall hmz` where it has no `hmz daemon connect`.

**7.6.3** The interface MUST NOT run that install while the probe says the daemon there runs or
cannot tell, MUST change no shell profile there, and MUST install nothing on the machine of any
other route.

### 7.7. `git`

**7.7.1** A flowverse's index MUST be fetched as `git clone --depth 1 <url> <dir>` where none is
kept or `git -C <dir> fetch --depth 1 origin HEAD` otherwise, each given up after 60 seconds, with
the user's own `git` configuration and credentials.

**7.7.2** Installing a flow MUST run `git clone --quiet --no-checkout <url> <dir>` and the `git`
commands that check out the revision the index names.

### 7.8. `easytier-core`

**7.8.1** The interface MUST run the `easytier-core` of Section 6.6.1, or the existing binary
`HUMANIZE_EASYTIER` names, as:

```text
easytier-core --network-name <name> --no-tun true --private-mode true --listeners tcp://0.0.0.0:0 udp://0.0.0.0:0 --dhcp true --tcp-whitelist 0 --udp-whitelist 0 --port-forward tcp://127.0.0.1:<local>/10.144.144.1:41817 --peers <node>…
```

`<local>` being a free TCP port of `127.0.0.1`, `<node>` each node of the EasyTier entry the route
names, and `<name>` the lowercase hexadecimal SHA-256 of `hmz-easytier-name`, a NUL and the entry's
secret.

**7.8.2** Its environment MUST be the interface's with every variable whose name begins with `ET_`
removed and `ET_NETWORK_SECRET` set to the lowercase hexadecimal SHA-256 of `hmz-easytier-secret`, a
NUL and the entry's secret; the entry's secret MUST NOT reach it or leave the machine, and neither
secret MUST be on its command line. Its standard input MUST be `/dev/null`, and it MUST run without
root.

**7.8.3** Closing an `easytier:` route MUST stop the `easytier-core` started for it.

### 7.9. The editor

**7.9.1** `e` on a file of `/env` (Section 7.20.6 of [TUI]) MUST run the editor's command line,
split as a POSIX shell splits words, with the path of a copy of the file as its last argument,
handing it the terminal until it exits. The copy MUST be written into a directory
`<tmp>/hmz.<random>/` of mode `0700`, `<random>` chosen so that the path does not exist, which
MUST be removed once the editor has exited and the copy has been read back.

## 8. Security Considerations

This section states no requirement of its own. It names the properties stated elsewhere in this
document on which the security of a user's machine and work depends.

- **Programs named by a variable.** `HUMANIZE_EASYTIER`, `VISUAL` and `EDITOR` make the interface
  run the program they name (Section 3.3.5 and Section 3.6.3); whoever sets them chooses what runs.
- **Destinations named by a variable.** `HUMANIZE_RELEASES` and `HUMANIZE_PRICES` move a connection
  elsewhere or turn it off (Section 3.3.2 and Section 3.3.3).
- **Secrets.** No secret is on a command line the interface builds (Section 7.2.2); a login
  command's secret goes on its standard input, and the EasyTier secret reaches `easytier-core` only
  derived and in its environment (Section 7.8.2).
- **Other machines.** The interface reaches them only with the user's own ssh, keys and
  configuration, in batch mode (Section 7.5.4), opens no untrusted route of a daemon it does not
  pin (Section 5.2.3), and installs hmz on a host only where the user said yes (Section 7.6.2).
- **Error reports.** They go to one fixed destination and only while the answer in effect is yes
  (Section 6.5.1).

## 9. References

### 9.1. Normative References

- **[RFC2119]** Bradner, S., "Key words for use in RFCs to Indicate Requirement Levels", BCP 14, RFC
  2119, March 1997, <https://www.rfc-editor.org/info/rfc2119>.
- **[RFC8174]** Leiba, B., "Ambiguity of Uppercase vs Lowercase in RFC 2119 Key Words", BCP 14, RFC
  8174, May 2017, <https://www.rfc-editor.org/info/rfc8174>.
- **[RFC6455]** Fette, I. and A. Melnikov, "The WebSocket Protocol", RFC 6455, December 2011,
  <https://www.rfc-editor.org/info/rfc6455>.
- **[CONCEPTS]** "The Humanize Protocol: Concepts", [`concepts.md`](../concepts.md).
- **[TUI]** "The Humanize Protocol: Terminal Interface", [`tui.md`](tui.md).
- **[TUI-TEXTS]** "The Humanize Protocol: Terminal Interface Texts", [`texts.md`](texts.md).
- **[RPC]** "The Humanize Protocol: RPC", [`daemon/rpc.md`](../daemon/rpc.md).
- **[METHODS]** "The Humanize Protocol: Methods", [`daemon/methods.md`](../daemon/methods.md).
- **[DAEMON-SETTINGS]** "The Humanize Protocol: Settings", [`daemon/settings.md`](../daemon/settings.md).
- **[DAEMON-FILES]** "The Humanize Protocol: Daemon Files", [`daemon/files.md`](../daemon/files.md).
- **[DAEMON-NETWORK]** "The Humanize Protocol: Daemon Network", [`daemon/network.md`](../daemon/network.md).
- **[DAEMON-PROCESSES]** "The Humanize Protocol: Daemon Processes", [`daemon/processes.md`](../daemon/processes.md).
- **[DAEMON]** "The Humanize Protocol: Daemon", [`../daemon/daemon.md`](../daemon/daemon.md).
