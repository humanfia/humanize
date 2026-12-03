# The Humanize Protocol: SDK Runtime

## Abstract

This document specifies what a program using `hmz.sdk` and `hmz.flows` observes and leaves on the
machine it runs on: the environment variables the SDK reads and sets, the keys of the daemon's
settings file it reads and writes, the files it reads and writes, how it reaches a daemon, the
connections it opens, and the programs it starts.

## Status of This Document

This document is one of the documents of the Humanize Protocol, which README lists. It is
normative. It is cited by the tag [SDK-RUNTIME].

## Table of Contents

- [1. Introduction](#1-introduction)
- [2. Terminology](#2-terminology)
- [3. Environment Variables](#3-environment-variables)
  - [3.1. Reading](#31-reading)
  - [3.2. The variables the SDK reads](#32-the-variables-the-sdk-reads)
  - [3.3. What each variable does](#33-what-each-variable-does)
  - [3.4. The variables the SDK sets](#34-the-variables-the-sdk-sets)
- [4. Settings](#4-settings)
- [5. Files](#5-files)
  - [5.1. Location](#51-location)
  - [5.2. The entries](#52-the-entries)
  - [5.3. The machine directory](#53-the-machine-directory)
- [6. Reaching a Daemon](#6-reaching-a-daemon)
  - [6.1. This machine's daemon](#61-this-machines-daemon)
  - [6.2. Starting this machine's daemon](#62-starting-this-machines-daemon)
  - [6.3. The scoped socket of an Ai-chan conversation](#63-the-scoped-socket-of-an-ai-chan-conversation)
  - [6.4. Private daemons](#64-private-daemons)
  - [6.5. Daemons of other machines](#65-daemons-of-other-machines)
- [7. Network](#7-network)
  - [7.1. The destinations](#71-the-destinations)
  - [7.2. Error reports](#72-error-reports)
  - [7.3. ssh](#73-ssh)
- [8. Processes](#8-processes)
  - [8.1. The programs](#81-the-programs)
  - [8.2. Rules common to every program](#82-rules-common-to-every-program)
- [9. Security Considerations](#9-security-considerations)
- [10. References](#10-references)
  - [10.1. Normative References](#101-normative-references)

## 1. Introduction

This document specifies the runtime behaviour of the SDK component: the modules `hmz.sdk` and
`hmz.flows` as they run in a program that is not hmz, together with a private daemon that program
holds (Section 16 of [SDK]).

Out of scope:

- The names the modules offer and their behaviour: [SDK], [SDK-STUBS] and, for `hmz.flows`, [FLOWS].
- The daemon's carrier, its frames and its methods: [RPC] and [METHODS].
- The daemon's settings file, its format and its lock: [DAEMON-SETTINGS].
- What a daemon does on its machine, the daemon the SDK starts among them: [DAEMON].

The key words "MUST", "MUST NOT" and "MAY" in this document are to be interpreted as described in
BCP 14 [RFC2119] [RFC8174] when, and only when, they appear in all capitals, as shown here.

The conventions for numbering and citation are those of README.

## 2. Terminology

**2.1** Every term [CONCEPTS] defines carries the meaning given there.

**2.2** **The calling process**: the process of the program that imported `hmz.sdk` or
`hmz.flows`.

**2.3** **Private daemon**: a daemon the SDK runs in the calling process, as Section 16.2 of [SDK]
defines it.

**2.4** **Temporary directory** (`<tmp>`) and **machine directory** (`<mdir>`): the directories
Section 14 of [CONCEPTS] names, as the calling process locates them.

## 3. Environment Variables

### 3.1. Reading

**3.1.1** A variable set to the empty string MUST be read as unset, except where Section 3.3 says
otherwise.

**3.1.2** Where Section 3.3 lists `on`, `off`, `true`, `false`, `yes`, `no`, `0` or `1` as values,
they MUST be compared ignoring case and surrounding white space.

### 3.2. The variables the SDK reads

**3.2.1** The SDK MUST read exactly the variables of the following table in the calling process,
beside those a private daemon reads (Section 3.3.7):

| Variable | Type and grammar | Default | Effect | Clause |
| --- | --- | --- | --- | --- |
| `HUMANIZE_SENTRY` | `on`, `1`, `true`, `yes`; `off`, `0`, `false`, `no` | the answer kept | overrides whether error reports are sent | 3.3.1 |
| `HUMANIZE_NAME` | text | the login name | the user's name in the names of the clients of a private daemon | 3.3.2 |
| `HUMANIZE_AICHAN_LINK` | the path of a Unix-domain socket | unset | the only socket a client of kind `ai-chan` dials | 3.3.3 |
| `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_STATE_HOME`, `XDG_CACHE_HOME` | an absolute path | `~/.config`, `~/.local/share`, `~/.local/state`, `~/.cache` | where the home is | 3.3.4 |
| `XDG_RUNTIME_DIR` | an absolute path | `<tmp>` | where the machine directory is | 3.3.5 |
| `TMPDIR`, `TEMP`, `TMP` | a path | `/tmp`, `/var/tmp`, `/usr/tmp` | where the machine directory is, where `XDG_RUNTIME_DIR` does not locate it | 3.3.5 |
| `HOME` | a path | the user's home of the password database | the user's home | 3.3.4 |
| `PATH` | a list of directories | the system's | where programs are found | 3.3.6 |
| `GIT_SSH_COMMAND`, `GIT_SSH` | a command | unset | how `git` reaches a backup target by ssh | 3.4.1 |

### 3.3. What each variable does

**3.3.1** `HUMANIZE_SENTRY` MUST decide the effective answer of Section 4.3.5 of [SDK] for the
calling process alone, and MUST NOT be written to any file.

**3.3.2** `HUMANIZE_NAME` MUST name the user, in place of the login name, where a private daemon
names a client that gave no name of its own.

**3.3.3** `HUMANIZE_AICHAN_LINK` MUST be read as Section 6.3 states.

**3.3.4** `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_STATE_HOME`, `XDG_CACHE_HOME` and `HOME` MUST
locate the home as Section 5.1.1 states; an `XDG_*_HOME` that is not an absolute
path MUST be read as unset, and an unset `HOME` MUST be read as the home the system's password
database gives.

**3.3.5** The first of `TMPDIR`, `TEMP` and `TMP` that names a directory the user can write in,
else the first of `/tmp`, `/var/tmp` and `/usr/tmp` that is one, MUST be `<tmp>`; `XDG_RUNTIME_DIR`
and `<tmp>` MUST locate `<mdir>` as Section 14 of [CONCEPTS] states.

**3.3.6** `PATH` MUST be searched for every program the SDK starts by name (Section 8.1).

**3.3.7** A private daemon MUST read the variables [DAEMON-ENVIRONMENT] states a daemon reads, from
the environment of the calling process, except that it MUST NOT change `XDG_CONFIG_HOME`,
`XDG_DATA_HOME`, `XDG_STATE_HOME` and `XDG_CACHE_HOME` of the calling process (Section 16.5 of
[SDK]).

### 3.4. The variables the SDK sets

**3.4.1** The SDK MUST set exactly the variables of the following table on the programs it starts,
each program otherwise receiving the environment of the calling process:

| Variable | Set on | Value |
| --- | --- | --- |
| `TMPDIR` | this machine's daemon, where the SDK starts it (Section 6.2) | `<tmp>` of the calling process |
| `SSH_ASKPASS_REQUIRE` | every command `Runtimes.check` runs | `never` |
| `GIT_TERMINAL_PROMPT` | every `git` command of a backup, a listing or a download of `Backups` | `0` |
| `GIT_SSH_COMMAND` | every `git` command of `Backups`, where neither `GIT_SSH_COMMAND` nor `GIT_SSH` is set | `ssh -o BatchMode=yes -o ConnectTimeout=20` |

**3.4.2** A private daemon MUST set on the programs it starts the variables [DAEMON-ENVIRONMENT]
states a daemon sets on them.

## 4. Settings

**4.1** The SDK MUST read and write the settings file of this machine only as [DAEMON-SETTINGS]
states for a client of this machine: every write under the file's lock, by atomic replacement,
changing no key but those the write is of.

**4.2** The SDK MUST read and write exactly the keys of the following table:

| Key | Read by | Written by |
| --- | --- | --- |
| `enable_sentry` | `Hmz.reports` (Section 4.3.5 of [SDK]) | nothing |
| `daemons` | `Hmz.daemons` (Section 14 of [SDK]) | `Daemons.write`, `Daemons.remove`, `Daemons.imported` |
| `easytier` | `Hmz.daemons` | nothing |
| `nous` | `NousBook` (Section 11 of [SDK]) | `NousBook.put`, `write`, `retrying`, `then`, `renamed`, `clear` |
| `clis` | `Hmz.backends`, `Accounts` | nothing |
| `runtimes` | `Runtimes` (Section 10 of [SDK]); the reading of an `-e` item (Section 18.5 of [SDK]) | `Runtimes.add`, `write`, `remove`, `import_ssh` |
| `backup` | `Backups` (Section 13 of [SDK]) | nothing |
| `workspaces.<path>` | `Hmz.settings` | `Hmz.settings` |
| `spelling` | every read | every write ([DAEMON-SETTINGS]) |

**4.3** A private daemon MUST read the settings file of its temporary home, a copy of this
machine's (Section 16.5 of [SDK]), and MUST NOT write the settings file of this machine.

## 5. Files

### 5.1. Location

**5.1.1** `<config>`, `<data>`, `<state>` and `<cache>` MUST be the directories of the home Section
5.1.1 names, located by Section 3.3.4.

### 5.2. The entries

**5.2.1** The SDK MUST read and write exactly the files of the following table outside `<mdir>`,
each as the clause the last column names states:

| Path | Read or written by | Clause |
| --- | --- | --- |
| the settings file | Section 4 | Section 4.5 of [DAEMON-FILES] |
| the accounts and their credentials directories | `Accounts` | Section 4.7 of [DAEMON-FILES] |
| the flowverse clones and the installed flows | `Flowverses`, `Flows` | Section 4.8 of [DAEMON-FILES] |
| `<data>/flows/` | `Flows`, `Flowverses` | Section 4.9 of [DAEMON-FILES] |
| the epic directories and chat directories | `Epics`, `Backups`, `Run.epic`, read; `Epics.traced`, `Epics.bundled`, `Epics.imported`, `Backups.pulled`, written | Section 4.11 and Section 6 of [DAEMON-FILES] |
| `<workspace>/.hmz/flows/` | `Flows.fork`, written; `Flows`, read | Section 5.3 of [DAEMON-FILES] |
| `~/.ssh/config` | `Runtimes.hosts`, `Runtimes.import_ssh`, `Daemons.offered`, `Daemons.imported`, read | Section 7.10 of [DAEMON-FILES] |
| the harness homes the sessions of an epic were kept in | `Epics.trace`, `Epics.transcripts`, read | Section 8.3 and Section 8.5 of [DAEMON-FILES] |

**5.2.2** A private daemon MUST make, in `<tmp>`, a temporary home and a temporary machine
directory of its own, each of mode `0700`, and MUST remove them as Section 16.5 and Section 16.6 of
[SDK] state; every file it writes MUST be under them.

### 5.3. The machine directory

**5.3.1** The SDK MUST create `<mdir>` with mode `0700` where it does not exist and the SDK needs an
entry of it, and MUST refuse to use a `<mdir>` that is not a directory, is not owned by the user, or
is writable by its group or by others, as Section 7.3 of [DAEMON-FILES] states.

**5.3.2** In `<mdir>`, the SDK MUST read `daemon.json` (Section 6.1), connect to `daemon.sock`
(Section 6.1), and append to `daemon.log` the standard output and standard error of a daemon it
starts (Section 6.2), creating `daemon.log` with mode `0600`; it MUST NOT write any other entry of
`<mdir>` and MUST NOT remove any.

## 6. Reaching a Daemon

### 6.1. This machine's daemon

**6.1.1** Every member of [SDK] that is stated to go through this machine's daemon MUST reach it
over the Unix-domain socket `<mdir>/daemon.sock`, and MUST NOT reach it by any other socket.

**6.1.2** Where the full path of the socket exceeds 103 bytes, the SDK MUST connect through a link
to it in a directory of its own under `/tmp`.

**6.1.3** The SDK MUST read a daemon as present only where `<mdir>/daemon.json` names a running
process and the socket accepts a connection within 1 second, and MUST NOT read one as present on the
strength of the socket file alone.

**6.1.4** A session over the socket MUST be a trusted carrier of [RPC], on which the SDK MUST say
`session.hello` with the client kind `sdk` and the name this machine's host name, up to its first
`.`, has.

**6.1.5** A daemon that answers `session.hello` with another protocol version MUST be refused with
`OSError` whose `errno` is `EADDRINUSE`, saying so; one that does not answer `session.hello` within
30 seconds MUST be refused with `OSError`.

### 6.2. Starting this machine's daemon

**6.2.1** Where a member of [SDK] needs this machine's daemon and none is present (Section 6.1.3),
the SDK MUST start one as Section 4.1 of [DAEMON-PROCESSES] states for a client: the Python running the
calling process running hmz's daemon, in a new session with no controlling terminal, its standard
input `/dev/null`, its standard output and standard error appended to `<mdir>/daemon.log`, and its
environment that of the calling process with `TMPDIR` set to `<tmp>`.

**6.2.2** The SDK MUST wait at most 10 seconds for a daemon it started to listen, and MUST then
raise `OSError` where none is present.

**6.2.3** Two programs each starting a daemon while none is present MUST end with one daemon,
which both reach.

**6.2.4** The SDK MUST NOT stop this machine's daemon, and an epic a `Run` started MUST go on after
the calling process exits (Section 4.5.20 of [SDK]).

### 6.3. The scoped socket of an Ai-chan conversation

**6.3.1** A session the SDK opens as the client kind `ai-chan` MUST dial the Unix-domain socket
`HUMANIZE_AICHAN_LINK` names, and no other socket; it MUST NOT start a daemon.

**6.3.2** Where `HUMANIZE_AICHAN_LINK` is unset, or nothing accepts a connection on the socket it
names within 10 seconds, the session MUST fail with `OSError`.

**6.3.3** On that socket the SDK MUST say `session.hello` with the client kind `ai-chan`; what the
daemon lets that session do is stated in [METHODS].

### 6.4. Private daemons

**6.4.1** A private daemon MUST be reached over a socket pair of the calling process, as a trusted
carrier of [RPC], and MUST NOT listen on any socket (Section 16.5 of [SDK]).

**6.4.2** A private daemon MUST run its hosts in the calling process and MUST NOT start a process of
hmz (Section 16.4 of [SDK]); the programs its hosts start are those [DAEMON-PROCESSES] states a
host's are.

### 6.5. Daemons of other machines

**6.5.1** No member of [SDK] MUST open a route to a daemon of another machine. `Hmz.daemons` MUST
read and write the registry of Section 14 of [SDK] alone, and MUST NOT dial any route it holds.

## 7. Network

### 7.1. The destinations

**7.1.1** The SDK, in the calling process, MUST connect to exactly the destinations of the
following table, each as the clause the last column names states:

| Destination | Trigger | Clause |
| --- | --- | --- |
| `<mdir>/daemon.sock` | a member that goes through this machine's daemon | Section 6.1 |
| the socket `HUMANIZE_AICHAN_LINK` names | a session of kind `ai-chan` | Section 6.3 |
| `https://o4511914126344192.ingest.us.sentry.io` | a report, once `Hmz.reports()` started reporting | Section 7.2 |
| `https://github.com/humanfia/flowverse` and the URL of each added flowverse, by `git` | `Flowverses.add`, `Flowverses.fetch` | Section 4.4.2 and Section 4.4.3 of [DAEMON-NETWORK] |
| the repository of a flow, by `git` | `Flowverses.install`; a skill URL a flow names, at install | Section 4.4.4 of [DAEMON-NETWORK] |
| the URL of each backup target, by `git` | `Backups.push`, `Backups.listed`, `Backups.pulled` | Section 4.12 of [DAEMON-NETWORK] |
| a runtime: an ssh host, a docker endpoint, a swarm manager, a Slurm cluster | `Runtimes.check` | Section 7.3 |
| what the harness's listing command connects to | `Accounts.ask` | Section 4.13 of [DAEMON-NETWORK] |
| what the harness's sign-in command connects to | `Accounts.sign_in` | Section 4.13 of [DAEMON-NETWORK] |

**7.1.2** A private daemon MUST connect to the destinations [DAEMON-NETWORK] states a daemon's
hosts connect to for the epics it runs, and to no destination [DAEMON-NETWORK] states for a
daemon's listeners, relays or remote daemons.

**7.1.3** The SDK MUST NOT listen on any socket.

### 7.2. Error reports

**7.2.1** The SDK MUST send a report to `o4511914126344192.ingest.us.sentry.io` alone, over HTTPS,
and only where Section 4.3.3 of [SDK] lets it; no setting and no variable MUST change the
destination.

**7.2.2** A report MUST hold what Section 9.4 of [DAEMON] lists and nothing that section
forbids; the SDK MUST NOT attach the address it is sent from.

### 7.3. ssh

**7.3.1** The SDK MUST reach another machine by ssh only with the system `ssh` program, the user's
own keys and the user's ssh configuration.

**7.3.2** An `ssh` that `Runtimes.check` runs MUST run in batch mode, in a session of its own, with
`SSH_ASKPASS_REQUIRE=never`, asking no program and no terminal for a password or a host key, and
MUST be given up once the `seconds` of `Runtimes.check` pass (Section 10.13 of [SDK]).

## 8. Processes

### 8.1. The programs

**8.1.1** The SDK, in the calling process, MUST start exactly the programs of the following table:

| Program | Started by | Clause |
| --- | --- | --- |
| the Python of the calling process running hmz's daemon | a member that needs this machine's daemon where none is present | Section 6.2 |
| `ssh -G` | `Runtimes.hosts`, `Runtimes.import_ssh`, `Runtimes.resolve` | Section 10.9 to Section 10.11 of [SDK] |
| `ssh`, `docker`, `container`, `sinfo` | `Runtimes.check` | Section 7.3 |
| `git` | `Flowverses`, `Backups` | Section 10.1 to Section 10.3 of [DAEMON-PROCESSES] |
| a harness's listing command | `Accounts.ask` | Section 5.3 of [DAEMON-PROCESSES] |
| a harness's sign-in command | `Accounts.sign_in` | Section 16 of [DAEMON-AGENTS] |

**8.1.2** A private daemon MUST start the programs [DAEMON-PROCESSES] states a host starts for the
epics it runs, and no program of hmz (Section 6.4.2).

### 8.2. Rules common to every program

**8.2.1** The SDK MUST start every program with an argument vector, without a shell between.

**8.2.2** A secret MUST NOT appear in any argument vector the SDK builds: an account's variables
MUST be passed in the environment, and a secret a program reads MUST be given on its standard
input.

**8.2.3** `Accounts.sign_in` MUST run the sign-in command on the standard streams of the calling
process, with the account's credential files in place of the harness's own, and MUST return its
exit status (Section 9.10 of [SDK]).

## 9. Security Considerations

This section states no requirement of its own. It names the properties stated elsewhere in this
document on which the security of a user's machine, credentials and work depends.

- The SDK reaches this machine's daemon only over `<mdir>/daemon.sock`, in a directory only the
  user can write, and refuses a machine directory anyone else can write (Section 5.3.1 and Section
  6.1.1).
- A session of kind `ai-chan` dials only the scoped socket `HUMANIZE_AICHAN_LINK` names and starts
  no daemon (Section 6.3.1).
- A private daemon listens on no socket and keeps its files in a temporary home of its own
  (Section 5.2.2 and Section 6.4.1).
- The SDK opens no route to another machine's daemon and listens on no socket (Section 6.5.1 and
  Section 7.1.3).
- An error report goes to one fixed destination, only once the program has asked for reporting and
  the effective answer is yes (Section 7.2).
- No secret appears in an argument vector, and the commands of `Runtimes.check` ask for no password
  (Section 7.3.2 and Section 8.2.2).

## 10. References

### 10.1. Normative References

- **[RFC2119]** Bradner, S., "Key words for use in RFCs to Indicate Requirement Levels", BCP 14, RFC
  2119, March 1997, <https://www.rfc-editor.org/info/rfc2119>.
- **[RFC8174]** Leiba, B., "Ambiguity of Uppercase vs Lowercase in RFC 2119 Key Words", BCP 14, RFC
  8174, May 2017, <https://www.rfc-editor.org/info/rfc8174>.
- **[CONCEPTS]** "The Humanize Protocol: Concepts", [`concepts.md`](../concepts.md).
- **[SDK]** "The Humanize Protocol: Software Development Kit", [`sdk.md`](sdk.md).
- **[FLOWS]** "The Humanize Protocol: The Flow API", [`../flow/flows.md`](../flow/flows.md).
- **[SDK-STUBS]** The stub files of `hmz.sdk`, [`hmz/`](hmz/).
- **[DAEMON]** "The Humanize Protocol: The Daemon", [`daemon.md`](../daemon/daemon.md).
- **[RPC]** "The Humanize Protocol: The Daemon's RPC", [`rpc.md`](../daemon/rpc.md).
- **[METHODS]** "The Humanize Protocol: The Daemon's Methods", [`methods.md`](../daemon/methods.md).
- **[DAEMON-SETTINGS]** "The Humanize Protocol: The Daemon's Settings",
  [`settings.md`](../daemon/settings.md).
- **[DAEMON-ENVIRONMENT]** "The Humanize Protocol: The Daemon's Environment",
  [`environment.md`](../daemon/environment.md).
- **[DAEMON-NETWORK]** "The Humanize Protocol: The Daemon's Network",
  [`network.md`](../daemon/network.md).
- **[DAEMON-PROCESSES]** "The Humanize Protocol: The Daemon's Processes",
  [`processes.md`](../daemon/processes.md).
- **[DAEMON-AGENTS]** "The Humanize Protocol: Agents, Accounts, Chats and Ai-chan in the Daemon", [`../daemon/agents.md`](../daemon/agents.md).
- **[DAEMON-FILES]** "The Humanize Protocol: Daemon Files", [`../daemon/files.md`](../daemon/files.md).
