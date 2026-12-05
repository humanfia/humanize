# The Humanize Protocol: Daemon

## Abstract

This document specifies the observable behaviour of the hmz daemon: the one process per machine
and user that holds that machine's epics apart from every client. It states the daemon's lifetime
and the states it and the epics it holds pass through; what a client attached to it is told and can
do; how a daemon of one release meets a client of another; what a client of the daemon owes it when
it reaches the daemon of another machine; how an epic is started, limited, stopped, ended, recorded
and picked up; where the parts of a session run; the environments the daemon gives a flow; backups,
export and import of an epic; the error reports the daemon sends; and how the daemon learns of a
newer release of hmz.

## Status of This Document

This document is one of the documents of the Humanize Protocol, which the README lists. It is
normative. It is cited by the tag [DAEMON].

## Table of Contents

- [1. Introduction](#1-introduction)
- [2. Terminology](#2-terminology)
- [3. The Daemon](#3-the-daemon)
  - [3.1. One daemon per machine and user](#31-one-daemon-per-machine-and-user)
  - [3.2. Starting](#32-starting)
  - [3.3. Lifetime](#33-lifetime)
  - [3.4. Attached clients](#34-attached-clients)
  - [3.5. Versions](#35-versions)
  - [3.6. Listeners, pairing and services](#36-listeners-pairing-and-services)
  - [3.7. What the daemon fetches by itself](#37-what-the-daemon-fetches-by-itself)
- [4. Requirements on Clients](#4-requirements-on-clients)
  - [4.1. Reaching the daemon of this machine](#41-reaching-the-daemon-of-this-machine)
  - [4.2. Keeping remote daemons](#42-keeping-remote-daemons)
  - [4.3. States of a remote daemon](#43-states-of-a-remote-daemon)
  - [4.4. The hmz on a remote machine](#44-the-hmz-on-a-remote-machine)
  - [4.5. Using a remote daemon](#45-using-a-remote-daemon)
  - [4.6. EasyTier](#46-easytier)
- [5. Epics](#5-epics)
  - [5.1. States of an epic](#51-states-of-an-epic)
  - [5.2. Starting](#52-starting)
  - [5.3. The flow and its parameters](#53-the-flow-and-its-parameters)
  - [5.4. Budget](#54-budget)
  - [5.5. Stopping and forcing](#55-stopping-and-forcing)
  - [5.6. What an epic records](#56-what-an-epic-records)
  - [5.7. Picking up](#57-picking-up)
  - [5.8. Remembered setup](#58-remembered-setup)
  - [5.9. Identity and listing](#59-identity-and-listing)
  - [5.10. Concurrency](#510-concurrency)
- [6. Harness machines](#6-harness-machines)
  - [6.1. Platform requirements](#61-platform-requirements)
  - [6.2. Where a turn's harness runs](#62-where-a-turns-harness-runs)
  - [6.3. Refusals](#63-refusals)
  - [6.4. Containers](#64-containers)
  - [6.5. A session's harness across turns](#65-a-sessions-harness-across-turns)
  - [6.6. Recording](#66-recording)
  - [6.7. What each harness is given](#67-what-each-harness-is-given)
  - [6.8. Where a mirror is](#68-where-a-mirror-is)
  - [6.9. Workspace configuration across machines](#69-workspace-configuration-across-machines)
  - [6.10. Moving, forking, keeping and carrying on](#610-moving-forking-keeping-and-carrying-on)
  - [6.11. Targets](#611-targets)
- [7. Environments](#7-environments)
  - [7.1. Opening and probing](#71-opening-and-probing)
  - [7.2. Resources and capabilities](#72-resources-and-capabilities)
  - [7.3. Commands](#73-commands)
  - [7.4. Derived envs](#74-derived-envs)
  - [7.5. Runtimes](#75-runtimes)
  - [7.6. `local`](#76-local)
  - [7.7. `ssh`](#77-ssh)
  - [7.8. `docker`](#78-docker)
  - [7.9. `swarm`](#79-swarm)
  - [7.10. `apple-container`](#710-apple-container)
  - [7.11. `slurm`](#711-slurm)
  - [7.12. Falling back](#712-falling-back)
  - [7.13. Leftovers](#713-leftovers)
  - [7.14. Users in an env](#714-users-in-an-env)
- [8. Backups, Export and Import](#8-backups-export-and-import)
  - [8.1. Targets](#81-targets)
  - [8.2. Choosing targets](#82-choosing-targets)
  - [8.3. Policies](#83-policies)
  - [8.4. Backing up on request](#84-backing-up-on-request)
  - [8.5. Content and delivery](#85-content-and-delivery)
  - [8.6. Listing and downloading](#86-listing-and-downloading)
  - [8.7. Bundle content](#87-bundle-content)
  - [8.8. Manifest](#88-manifest)
  - [8.9. Credential scrubbing](#89-credential-scrubbing)
  - [8.10. Writing a bundle](#810-writing-a-bundle)
  - [8.11. Importing](#811-importing)
- [9. Error Reports](#9-error-reports)
  - [9.1. The answer](#91-the-answer)
  - [9.2. Where reporting runs](#92-where-reporting-runs)
  - [9.3. What is reported](#93-what-is-reported)
  - [9.4. What is sent](#94-what-is-sent)
  - [9.5. What is never sent](#95-what-is-never-sent)
  - [9.6. Scrubbing](#96-scrubbing)
  - [9.7. Stack frames](#97-stack-frames)
  - [9.8. Destination](#98-destination)
- [10. Updates](#10-updates)
  - [10.1. Fetching the newest release](#101-fetching-the-newest-release)
  - [10.2. What the daemon tells its clients](#102-what-the-daemon-tells-its-clients)
  - [10.3. A running daemon and a new release](#103-a-running-daemon-and-a-new-release)
- [11. Security Considerations](#11-security-considerations)
- [12. References](#12-references)
  - [12.1. Normative References](#121-normative-references)

## 1. Introduction

This document specifies the daemon as its clients and the machines it works on observe it. It
states the daemon's behaviour as state sets, transition tables, invariants and mappings from what
is asked to what results; it states no order of steps inside the daemon.

In scope:

- The daemon's lifetime, the clients attached to it and what they are told (Section 3).
- What a client of the daemon owes it, and what a client does to reach the daemon of another
  machine (Section 4).
- The lifecycle of an epic, its budget, its records and picking it up (Section 5).
- Where the harness, the mirror and the account of a session are (Section 6).
- The kinds of env and the runtimes the daemon puts them on (Section 7).
- Backups, export and import of an epic (Section 8).
- The error reports the daemon sends, and what every hmz report holds (Section 9).
- The daemon's knowledge of the newest release of hmz (Section 10).

Out of scope, and specified where cited:

- The definitions of the terms this document uses ([CONCEPTS]).
- The carriers, sessions, frames, errors and subscriptions over which a client reaches the daemon
  ([RPC]), and the parameters, results and refusals of each method ([METHODS], [OPENRPC]).
- Agents, accounts, chats, side questions, monitoring and Ai-chan ([DAEMON-AGENTS]).
- The settings file, its keys and its lock ([DAEMON-SETTINGS]).
- The environment variables the daemon reads and sets ([DAEMON-ENVIRONMENT]).
- The files the daemon keeps ([DAEMON-FILES]), the sockets it opens and the destinations it
  reaches ([DAEMON-NETWORK]), and the programs it starts ([DAEMON-PROCESSES]).
- The program `coganchor`, which serves a target and holds a fence ([COGANCHOR]).
- The relay through which a daemon is reached ([RELAY]).

The key words "MUST", "MUST NOT" and "MAY" in this document are to be interpreted as described in
BCP 14 [RFC2119] [RFC8174] when, and only when, they appear in all capitals, as shown here.

The conventions for numbering and citation are those of README.

## 2. Terminology

**2.1** Every term of [CONCEPTS] carries the meaning given there: among them **daemon**, **client**,
**epic**, **flow**, **workspace**, **session**, **turn**, **env**, **runtime**, **harness
machine**, **native harness**, **carried harness**, **harness choice**, **mirror**, **budget** and
**backup target**.

**2.2** A **host** is the part of the daemon that holds the epics of one workspace, the one chat of
a workspace, the one Ai-chan conversation, or the one epic of one `hmz exec`, for every client
attached to it, as the methods `hosts.list`, `hosts.open`, `hosts.status`, `hosts.detach` and
`hosts.stop` ([METHODS]) name it. The **workspace host** of a workspace is the host that runs its
flows; a **chat host**, an **Ai-chan host** and an **exec host** hold one chat, one Ai-chan
conversation and the one epic of one `hmz exec`, each beside the workspace host. Each host runs
apart from the daemon, under a `coganchor host` of its own (Section 6.4 of [DAEMON-PROCESSES]), and
outlives it.

**2.3** A client **attaches** to a host when it starts reading and steering the epics the host
holds, through the method `epic.attach` ([METHODS]), and **detaches** when it stops, through the
method `epic.detach`, by closing its session, or by losing it, without stopping those epics.

**2.4** A host is **idle** when no client is attached to it, no epic on it is going, starting or
stopping, and it keeps no ended epic for the next client under Section 3.3.9.

**2.5** A daemon is **older** than a client when it speaks a protocol of an earlier version than the
client, and **newer** when it speaks a protocol of a later one (Section 5.5 of [RPC]).

**2.6** A **remote daemon** is the daemon of another machine, reached from this machine over a
route. A remote daemon whose first route is `stdio:ssh` is an **SSH daemon**, one whose first route
is `easytier:` an **EasyTier daemon**, and any other a **paired daemon**. The kind of a remote
daemon, by its first route, is named `SSH`, `EasyTier`, `TCP`, `WebSocket`, `Relay` or `WebRTC`.

**2.7** **Local** is the daemon of this machine, as a client that switches between daemons names
it.

**2.8** **EasyTier** is the peer-to-peer virtual network of that name.

**2.9** A **listener** is a carrier end the daemon offers beside its socket (Section 3.6).

**2.10** A **write** is a method call that changes what the daemon holds, as [METHODS] marks it.

## 3. The Daemon

### 3.1. One daemon per machine and user

**3.1.1** There MUST be at most one daemon per machine and user (Section 4.1.4 of
[DAEMON-PROCESSES]).

**3.1.2** The daemon MUST hold the epics of every workspace of its machine and user, every chat and
every Ai-chan conversation of that user, and the one epic of every `hmz exec` running on that
machine.

**3.1.3** The daemon MUST hold one workspace host per workspace, one chat host per chat that is
not folded away, one Ai-chan host per Ai-chan conversation that is not folded away, and one exec
host per running `hmz exec`.

**3.1.4** A chat host, an Ai-chan host, an exec host and the workspace host of one workspace MUST
NOT wait on each other. The number of epics each runs at a time is that of Section 5.10, and of a
chat that of Section 17.7 of [DAEMON-AGENTS].

**3.1.5** Two spellings of one directory MUST name one workspace, and two directories MUST name two
workspaces.

**3.1.6** The daemon MUST belong to the machine it runs on, and MUST NOT be shared between machines
that mount one home.

**3.1.7** Two clients racing to start the daemon MUST end with one daemon, which both use; two
clients racing to open one host MUST end with one host, which both use.

**3.1.8** An epic started through a client -- the terminal interface, `hmz exec`, the web page, the
desktop application, or a program using the software development kit -- MUST run in the daemon of
its machine and MUST keep running after the process of that client exits. The one exception is an
epic of a program's tests on fakes, which MUST run in a private daemon of that program.

### 3.2. Starting

**3.2.1** The daemon of this machine MUST be started by the first client on this machine that needs
it and finds none, over `unix:` or `stdio:local`, or by `hmz daemon connect --stdio` run over `ssh`
or WSL (Section 4.1.7 of [DAEMON-PROCESSES] and Section 3.4.12 of [RPC]); the user MUST NOT
need to start it.

**3.2.2** `hmz daemon serve` and the service `hmz daemon install` writes (Section 3.6.7) MUST run
the daemon in the foreground of their own process, where none runs (Section 4.1.2 of
[DAEMON-PROCESSES]).

**3.2.3** A client MUST be told whether the daemon and the host it asked for came up, and MUST be
told a failure to start with its reason, without waiting out a timeout.

**3.2.4** The methods `hosts.list`, `hosts.running`, `hosts.status`, `hosts.detach` and
`hosts.stop` ([METHODS]) MUST NOT start a host; only `hosts.open`, `epic.attach` and the methods
that start a chat or an Ai-chan conversation MUST start one.

**3.2.5** The environment of the daemon MUST be the following mapping of how it was started:

| Started by | Environment |
| --- | --- |
| `hmz daemon serve` or its service, with no terminal | the environment its user's login shell gives, read once as it starts; its own where that shell does not answer within 5 seconds; and `PATH` with each of `~/.local/bin`, `$UV_TOOL_BIN_DIR`, `/opt/homebrew/bin`, `/usr/local/bin`, `/usr/bin` and `/bin` it lacks appended (Section 4.1.5 of [DAEMON-PROCESSES]) |
| anything else | the environment it was started with |

**3.2.6** Every host MUST take the daemon's environment. A change to the environment of the user's
shell MUST NOT reach a daemon that is running, and MUST reach its hosts once the daemon is started
again.

**3.2.7** Before the daemon serves its first call, an epic record that an earlier hmz wrote of a
chat MUST already read as that chat, as Section 17.9.1 of [DAEMON-AGENTS] states; one that cannot be
moved MUST stay among the epics and MUST NOT keep the daemon from coming up.

### 3.3. Lifetime

**3.3.1** The daemon MUST be in exactly one of the following states:

| State | Holds |
| --- | --- |
| `waiting` | It has started; no host was ever started and no session ever opened. |
| `serving` | It holds at least one host or at least one open session. |
| `lingering` | It held a host or a session, and holds none now. |
| `kept` | It has a listener, or was started by `hmz daemon serve` or its service. |
| `gone` | It has exited. |

**3.3.2** The daemon's state MUST change only as the following table states; a row whose condition
does not hold leaves the state as it is:

| From | Condition | To |
| --- | --- | --- |
| `waiting` | a host starts or a session opens | `serving` |
| `waiting` | 60 seconds have passed since it started | `gone` |
| `serving` | its last host has gone and its last session has closed | `lingering` |
| `lingering` | a host starts or a session opens | `serving` |
| `lingering` | 2 seconds have passed in `lingering` (Section 4.1.3 of [DAEMON-PROCESSES]) | `gone` |
| `serving` | a release of hmz later than its own is installed, it holds no Ai-chan host, and no session has been open for 2 seconds (Section 3.5.6) | `gone` |
| any but `gone` | it receives `SIGTERM` | `gone` |

**3.3.3** A daemon that has a listener, or that `hmz daemon serve` or its service started, MUST be
`kept` from the moment it starts, MUST NOT leave `kept` for want of hosts or sessions, and MUST
leave it on `SIGTERM` alone.

**3.3.4** The daemon and every host MUST outlive the terminal and the client that started them: a
hangup, a closed terminal and a client exiting MUST NOT end the daemon or a host.

**3.3.5** A client, or the failure of a client, MUST NOT end an epic other than by a request to stop
it (Section 5.5).

**3.3.6** A host MUST be in exactly one of the states `opening`, `busy`, `idle` and `gone`, where
`opening` is from when it starts until a client first attaches or a request first reaches it,
`busy` is every moment it is not idle (Section 2.4), and `idle` is as Section 2.4 defines.

**3.3.7** A host MUST become `gone` once it is idle and a client has attached to it at least once,
or 60 seconds have passed since it started; an exec host MUST become `gone` once its one epic has
ended and its backups have run as Section 3.3.12 bounds them.

**3.3.8** A host MUST become `gone` when the method `hosts.stop` ([METHODS]) names it and when a
client calls `epic.quit` on it. Every attached client MUST be told why it went, and every epic on it
MUST be closed as a stop closes it (Section 5.5).

**3.3.9** A host MUST keep an epic that ended while no client was attached, and that nobody
stopped, until a client attaches; it MUST NOT keep a chat or an Ai-chan conversation that folded
away, nor the epic of an exec host.

**3.3.10** A chat host MUST fold its chat away as Section 17.8 of [DAEMON-AGENTS] states, an Ai-chan
host its conversation as Section 20.2 of [DAEMON-AGENTS] states, and each MUST then become `gone`
once it is idle.

**3.3.11** A host that becomes `gone` MUST wait at most 15 seconds for the epics it held to release
what they made.

**3.3.12** A host that becomes `gone` MUST then wait at most 15 seconds for the backups of those
epics to finish (Section 8.5).

**3.3.13** What fails in the daemon or a host MUST be written down where the user can read it
afterwards: what belongs to an epic into that epic, and what belongs to none into the daemon's log
(Section 7.6 of [DAEMON-FILES]).

**3.3.14** The daemon becoming `gone`, whatever ends it, `SIGKILL` included, MUST NOT end a host,
nor any epic, chat or Ai-chan conversation on it; every client attached through that daemon MUST be
let go as though its session were lost (Section 2.3).

**3.3.15** A daemon MUST, before it serves its first call, take on every host of its machine, user
and temporary directory whose `coganchor host` runs and that speaks its protocol major version, and
MUST hold it from then on as though it had started it; a client attaching to it again MUST be told
only what it has not been told (Section 3.4.10).

**3.3.16** A host that speaks another protocol major version MUST be left to run until it is
`gone`, and MUST NOT be taken on; a call that would start a host in its place MUST be refused 409,
`the runs in <workspace> are held by another Humanize (pid <pid>)`, `<pid>` the process id of its
`coganchor host`.

**3.3.17** A host whose worker ends with a status other than 0 (Section 3.9.8 of [COGANCHOR]) MUST
become `gone`, and every epic and chat that was going on it MUST read as ended `failed` (Section
6.4.4 of [DAEMON-PROCESSES]); a host that does not go within 20 seconds of being closed MUST be
ended by force (Section 6.4.3 of [DAEMON-PROCESSES]).

### 3.4. Attached clients

**3.4.1** The daemon MUST let any number of clients attach to one host at the same time, over any
session of [RPC], each served whole and each apart from the others.

**3.4.2** A client that attaches MUST be told, in this order, everything kept of the epic going or
the last one from its start, then how everything stands, then everything as it happens (Section
5.8 of [RPC]).

**3.4.3** What one client does to an epic MUST be seen by every client attached to it, with the name
of the client that did it.

**3.4.4** Each attached client MUST be named by the name it gave in `session.hello` and its kind,
and Ai-chan as Section 20.6.1 of [DAEMON-AGENTS] names her; two clients of one name MUST be told
apart by a number.

**3.4.5** The daemon MUST let every attached client make each request of the following table,
through the method the table names ([METHODS]):

| Request | Method |
| --- | --- |
| start an epic, or pick one up | `epic.start` |
| say a line to the epic, to one agent, to one session or to one person | `epic.say` |
| answer a question | `epic.answer` |
| stop an epic | `epic.stop` |
| force a stopping epic | `epic.force` |
| set a role away or back | `epic.afk` |
| claim a role, take it over, release it | `epic.claim`, `epic.release` |
| change the board | `epic.board` |
| ask a side question | `btw.ask` |
| use the envs of the epic (Section 7.14) | `env.*` |

**3.4.6** A client that detaches, closes or is lost MUST leave the epics going, MUST release the
roles it claimed, and MUST leave every role it set away as it set it.

**3.4.7** A question MUST stay asked while no client is attached, and MUST be offered to every
client once the client that claimed its role detaches.

**3.4.8** A client that falls too far behind what it is told MUST be told so and detached (Section
5.10 of [RPC]), and MUST NOT hold up the epic or another client.

**3.4.9** A client that attaches again to the host of a workspace MUST be shown the epic from its
start.

**3.4.10** A client whose session drops and is up again MUST be told only what it has not been told,
where its host still keeps it (Section 5.8.4 of [RPC]).

### 3.5. Versions

**3.5.1** A host MUST run its epics, chats and Ai-chan conversations under the release of hmz it
started with until it is `gone`, whichever daemon holds it.

**3.5.2** Installing another release of hmz, by `hmz update` or otherwise, MUST NOT stop the daemon
or any epic it holds, and MUST NOT signal it.

**3.5.3** Once a daemon of an earlier release than the one installed is `gone`, the next client that
needs a daemon MUST start one of the release installed.

**3.5.4** The daemon MUST answer `session.hello` from a client by the following mapping of the
client's protocol version against its own (Section 5.5.5 of [RPC]):

| Client's protocol | Answer |
| --- | --- |
| the daemon's major version, minor version at most the daemon's | admitted |
| earlier than the daemon's, not admitted | refused 426, ``held for frontends by a newer Humanize; `hmz` of it reads it`` |
| later than the daemon's | refused 426, `the runs on this machine are held by an older Humanize (pid <pid>); stop it with that version`, `<pid>` the daemon's process id |

**3.5.5** A client MUST NOT use a daemon that refuses its protocol, and MUST NOT start a daemon
beside one.

**3.5.6** A daemon that is not `kept` MUST become `gone` once a release of hmz later than its own is
installed, it holds no Ai-chan host, and no session has been open for 2 seconds, leaving its hosts
to the next daemon (Section 3.3.14 and Section 3.3.15).

### 3.6. Listeners, pairing and services

**3.6.1** The daemon MUST always accept sessions on its socket (Section 3.3 of [DAEMON-NETWORK]), and
MUST also listen on each listener the setting `listen` names (Section 3.4 of [DAEMON-FILES]) and each
`--listen` of `hmz daemon serve`.

**3.6.2** A listener spec MUST map to a listener as the following table states, a port `0` meaning
any free port (Section 3.4 of [DAEMON-NETWORK]):

| Spec | Listener |
| --- | --- |
| `tcp://<address>:<port>` | a TCP listener carrying pinned mutual TLS |
| `ws://<address>:<port>` | a WebSocket listener carrying pinned mutual TLS in its binary messages, answering every other request 404 |
| `relay:<ws-url>` | a registration with that relay accepting native joins ([RELAY]) |
| `webrtc:<ws-url>` | a registration with that relay answering WebRTC joins ([RELAY]) |
| `easytier:<name>` | the listener of Section 4.6.3 |

**3.6.3** The route of a listener, as a pairing code carries it, MUST be the listener spec, with an
unspecified address (`0.0.0.0` or `::`) replaced by this machine's host name and a port `0` by the
port taken.

**3.6.4** A listener that cannot be opened, or a relay that cannot be reached, MUST be written to
`daemon.log` and tried again as Section 3.6.5 of [RPC] states, and MUST NOT keep the daemon
from serving its socket and its other listeners.

**3.6.5** A daemon MUST pair devices and revoke them through the methods `pair.create`,
`pair.claim`, `devices.list` and `devices.revoke` ([METHODS]), as Section 4.5 of [RPC] and
Section 4.6 of [RPC] state.

**3.6.6** Every session of any carrier MUST be as whole as a session over the daemon's socket, with
the one exception of Section 7.14.10.

**3.6.7** `hmz daemon install` MUST write, enable and start a service that runs `<hmz> daemon serve`
for the user at login and keeps it running, and `hmz daemon uninstall` MUST stop, disable and remove
it. Where the systemd configuration directory is not
`~/.config`, a `~/.config/systemd/user/hmz-daemon.service` an earlier hmz wrote MUST be removed once
`hmz daemon install` or `hmz daemon uninstall` succeeds, and `hmz daemon uninstall` MUST take that
unit, where it is the only one, as the service it removes.

**3.6.8** Removing a daemon's `easytier:` listener MUST stop its EasyTier, and MUST NOT stop any
epic it holds.

### 3.7. What the daemon fetches by itself

**3.7.1** The daemon MUST fetch the following, each apart from everything it serves, so that no
listener and no answer to a call waits on it, and MUST tell no client how a fetch went:

| What | When | Turned off by |
| --- | --- | --- |
| the newest release of hmz (Section 10.1) | as it starts and every 24 hours while it runs, where the kept release is out of date | the setting `releases` (Section 10.1.1) |
| the index of every flowverse | once, as it starts | nothing |
| what each installed harness runs, as each account it runs as (Section 4 of [CONCEPTS]) | once, as it starts, for each harness and account that was never asked or was last asked more than 7 days before | the setting `scan_harnesses` set to `false` (Section 5.18 of [DAEMON-SETTINGS]) |

**3.7.2** The scan of Section 3.7.1 MUST ask one harness at a time, and a harness that does not
answer MUST be left as it was.

## 4. Requirements on Clients

### 4.1. Reaching the daemon of this machine

**4.1.1** A client MUST NOT hold an epic in its own process: the terminal interface, `hmz exec`, the
web page, the desktop application and every program using the software development kit MUST each
run and hold every epic through a daemon, as Section 3.1.8 states.

**4.1.2** Where the daemon of this machine cannot be started or reached, the terminal interface,
`hmz exec` and `hmz web` MUST state `hmz: the daemon cannot be reached: <why>` on standard error and
exit with status 1.

**4.1.3** A client that the daemon refuses under Section 3.5.4 because the daemon is older MUST
refuse this machine's epics, stating the refusal's message; the terminal interface, `hmz exec` and
`hmz web` MUST state it on standard error and exit with status 1. A client that serves the daemons
of more than one machine MUST state it of the daemon that refused it, and MUST serve every other.

### 4.2. Keeping remote daemons

**4.2.1** Each client MUST keep the remote daemons for itself: the terminal interface, `hmz exec`
and the software development kit in the setting `daemons` of this machine (Section 3.4 of
[DAEMON-FILES]), and the web page and the desktop application in the page's own storage. The daemon
MUST NOT read the setting `daemons`.

**4.2.2** Each remote daemon MUST be kept as its name; the daemon id the client pins (Section 4.4.7 of [RPC]), `""` until it is first reached over a trusted carrier; and its routes, in the order
they are tried.

**4.2.3** Local MUST always be present, and MUST NOT be removed, renamed or written among the remote
daemons.

**4.2.4** The name of a remote daemon MUST start with a letter or a digit, MUST consist of letters,
digits, `.`, `_` and `-`, and MUST NOT be `local`.

**4.2.5** A remote daemon MUST be added from a pairing code (Section 4.5 of [RPC]), taking its
id and routes, or from routes alone where its first route is trusted.

**4.2.6** Removing a remote daemon MUST forget only how to reach it; the epics and the hmz on its
machine, and its pairing of this device, MUST stay as they are.

### 4.3. States of a remote daemon

**4.3.1** A remote daemon MUST be reached when a client first asks for it or the user asks to
connect to it, by racing its routes as Section 3.6 of [RPC] states.

**4.3.2** A remote daemon MUST be in exactly one of these states, each carrying what was said last,
the last line of an install included:

| State | Meaning |
| --- | --- |
| `idle` | Not reached yet |
| `connecting` | A route is being opened: ssh reaching the host, EasyTier joining, a relay joining |
| `asking` | The user is asked whether to install hmz on the host, where none is |
| `installing` | hmz is being installed on the host, or EasyTier on this machine |
| `up` | A session is up |
| `failed` | Not reached, with the reason |

**4.3.3** The state of a remote daemon MUST change only as the following table states:

| From | Condition | To |
| --- | --- | --- |
| `idle`, `failed` | a client asks for it, or the user asks to connect | `connecting` |
| `connecting` | a route finds no hmz on its host and a user can be asked (Section 4.4.7) | `asking` |
| `connecting`, `asking` | an install of hmz or a download of EasyTier begins | `installing` |
| `asking` | the user answers no | `failed`, `hmz is not installed on <name>.` |
| `connecting`, `installing` | a session is up over a route | `up` |
| `asking` | a session is up over another route | `up` |
| `connecting`, `installing` | every route has failed | `failed`, with the reason |
| `up` | the session drops or fails | `connecting`, retried as Section 3.6.5 of [RPC] states, save under Section 4.4.9 |
| `connecting`, `up` | the daemon answers with an id other than the one pinned | `failed`, `<name> is not the daemon it was paired with.` |

**4.3.4** A remote daemon first reached over a trusted carrier MUST have the id it answered pinned.

**4.3.5** A client that lets go of a remote daemon, or exits, MUST close its sessions to it and stop
the `ssh`, `wsl.exe` and EasyTier processes it started for it; the epics on that machine MUST keep
going, held by its daemon.

**4.3.6** Reaching a remote daemon MUST NOT ask the user for a password or to accept a host key; a
host that needs either MUST be `failed` with what ssh said.

### 4.4. The hmz on a remote machine

**4.4.1** Before a client runs `hmz daemon connect --stdio` over a `stdio:ssh` route, it MUST know
the hmz there as a login shell finds it, with `~/.local/bin` included, its version and whether it
has `hmz daemon connect`.

**4.4.2** What a client does with the hmz on the machine of a `stdio:ssh` route MUST be the
following mapping, where "release" is the client's release and "said yes" is Section 4.4.7:

| The hmz there | Its daemon | Client's release | Result |
| --- | --- | --- | --- |
| the client's release | any | any | used |
| another release | holds no running epic | a release | hmz of the client's release installed as a uv tool, uv first where none is; `installing` while it runs |
| another release | holds running epics | a release | used; the state says `hmz <there> there holds running epics; hmz <wanted> waits` |
| another release | cannot be told | a release | used; the state says `Whether hmz <there> there runs epics is unknown; not replaced` |
| none, said yes | none | a release | hmz of the client's release installed as above |
| any | any | `0.0.0` (a development build), with an hmz there | used, whatever its release |
| none, said yes | none | `0.0.0` | hmz installed at no version, the release uv picks, and used whatever its release |
| none, not said yes | none | any | `asking` (Section 4.4.7) |

**4.4.3** An install that fails MUST leave the remote daemon `failed` with the last line uv said, or
with `hmz <wanted> could not be installed.` (`hmz could not be installed.` for a development build);
an install after which another version answers MUST leave it `failed` with `hmz <wanted> was
installed, and hmz <there> answers.`; an install by a development build after which no hmz answers
MUST leave it `failed` with `hmz could not be installed.`

**4.4.4** A client MUST install nothing on the machine of a route other than `stdio:ssh`, and MUST
change no shell profile there.

**4.4.5** An hmz of another release than the client's MUST NOT be asked about.

**4.4.6** Where the hmz the client would use there has no `hmz daemon connect`, the remote daemon
MUST be `failed` with `hmz <there> on <name> is too old to be reached: it has no daemon command.`
Where it is one a development build has just installed, that build MUST remove it there again, and
the remote daemon MUST be `failed` with `The latest release of hmz is too old to be reached: it has
no daemon command.`

**4.4.7** Where no hmz is there, the client MUST install nothing until the user has said to: the
remote daemon MUST be `asking`, with `hmz is not installed on <name>.`, for as long as a route of it
waits for that answer, and the client MUST ask the user `hmz is not installed on <name>. Install
it?`, yes or no. `<name>` MUST be the name of the remote daemon, or the host of the route where the
client was told no name.

**4.4.8** A yes MUST hold, for as long as the client runs and that remote daemon's routes are those
it had when the user said yes: the client MUST NOT ask of that remote daemon again and MUST install
there unasked. A remote daemon whose routes have changed since MUST be asked of again. A no MUST
fail that route, and every other route of that remote daemon that finds no hmz while its routes are
tried that time, with `hmz is not installed on <name>.`; a no MUST NOT be remembered beyond that.

**4.4.9** A remote daemon that is `failed` after a route of it failed with `hmz is not installed on
<name>.` MUST NOT be retried by itself: it MUST leave `failed` only when the user next asks to
connect to it.

**4.4.10** A client with no user to ask, the software development kit among them, MUST NOT be
`asking`: it MUST take no for the answer, unless whoever started it said beforehand to install,
which it MUST take for a yes.

**4.4.11** The question MUST stand until it is answered, every route that waits for the answer has
failed by itself, the client lets go of the remote daemon, or a session to that daemon is up over
another route, which MUST go on being tried meanwhile. A client that lets go of a remote daemon MUST
close every carrier it was opening to it, the one that asked included. The time the question stands
MUST NOT count toward the time a route has to open (Section 3.4.9 of [RPC]).

### 4.5. Using a remote daemon

**4.5.1** A client that switches between daemons MUST show one daemon at a time, and MUST offer of a
remote daemon everything it offers of Local: its workspaces, its epics, attaching to, starting and
steering epics there, its flows, and its daemon settings.

**4.5.2** A client MUST state that a remote daemon that is not `up` is unavailable, with its state,
wherever it asks that daemon something.

### 4.6. EasyTier

**4.6.1** An EasyTier network MUST be kept, on each side, as an EasyTier entry of a name, a secret
of at least 16 bytes in UTF-8, and the shared EasyTier nodes it meets through (Section 4.13 of
[DAEMON-FILES]); the daemon MUST keep its entries through the methods `easytier.list`, `easytier.set`
and `easytier.remove` ([METHODS]), and MUST refuse a shorter secret with `A secret must be at least
16 bytes.`

**4.6.2** The name and the secret of the EasyTier network MUST be derived from the entry's secret
by SHA-256, each under a label of its own: the name the SHA-256 of the UTF-8 of
`hmz-easytier-name`, a NUL and the secret, and the network's secret that of `hmz-easytier-secret`, a
NUL and the secret, each in lowercase hexadecimal. The entry's secret MUST NOT leave the machine it
is set on, and MUST NOT be passed on any command line.

**4.6.3** A daemon whose `listen` names `easytier:<name>` MUST join the network of that entry and
make a TCP listener of its own, on its machine's loopback alone and at the port 41817, reachable
over that network at the virtual address `10.144.144.1`, which it MUST take, and at that port alone,
carrying pinned mutual TLS as a `tcp` listener does.

**4.6.4** A client opening `easytier:<name>` MUST join the network of its own entry of that name,
expose the daemon's port, `10.144.144.1:41817`, on a port of this machine's loopback, and open
pinned mutual TLS over it once it answers (Section 4.4 of [RPC]).

**4.6.5** EasyTier MUST run without root and without a virtual network device, on either side.

**4.6.6** hmz MUST use the official release of EasyTier of the version it pins, for this machine's
system and architecture, downloaded into its home, checked against the SHA-256 it pins, and reused
once there; an EasyTier daemon MUST be `installing` while it downloads, saying `Downloading EasyTier
<version>`, and `failed` with the reason where the download or the check fails. The binary the setting
`easytier_core` names, where it is an existing file, MUST be used in its place (Section 5.24 of
[DAEMON-SETTINGS]).

**4.6.7** An EasyTier entry MUST name at least one shared EasyTier node, as a URL
`<protocol>://<host>:<port>` with protocol `tcp`, `udp`, `ws`, `wss`, `quic` or `wg`; an entry that
names no node MUST be refused with `An EasyTier daemon needs at least one node.` The two sides MUST
meet only through the nodes they name; hmz MUST NOT name a node of its own, and a client MUST reach
a daemon only where both name a node in common.

**4.6.8** The method `easytier.nodes` ([METHODS]) MUST offer the shared nodes of EasyTier's
community, as the status page EasyTier's own apps read lists them, each with its URL, its name, its
version, whether it is up and its uptime over the last 24 hours, and after them the public nodes
EasyTier's documentation names that the page does not list, how each stands unknown; where the
page cannot be read, it MUST offer those public nodes alone. A node the user types MUST be taken
whether or not it is offered.

## 5. Epics

Section 5 states the epics of kind `flow` (Section 3.2.2 of [CONCEPTS]). A chat, an Ai-chan
conversation among them, is no epic, and is started, limited and ended as Section 17 of
[DAEMON-AGENTS] and Section 20 of [DAEMON-AGENTS] state.

### 5.1. States of an epic

**5.1.1** An epic MUST be in exactly one of the following states while the daemon holds it:

| State | Holds |
| --- | --- |
| `starting` | A start has been asked for, and the flow has not yet been called. |
| `going` | The flow has been called and has not returned, and no stop has been asked for. |
| `stopping` | A stop has been asked for, or a limit of its budget was reached, and the flow has not finished unwinding. |
| `ended` | It has recorded its end. |

**5.1.2** An epic's state MUST change only as the following table states:

| From | Event | To | Ending recorded |
| --- | --- | --- | --- |
| (none) | a start passes every check of Section 5.2.2 | `starting` | -- |
| `starting` | an env is refused (Section 5.2.4) | `ended` | none: the epic is refused, as Section 5.2.3 states |
| `starting` | every env is probed | `going` | -- |
| `going` | the flow returns | `ended` | `done` |
| `going` | the flow, or hmz on its behalf, raises an error other than a stop or a budget exhaustion | `ended` | `failed` |
| `going` | a stop is asked for (Section 5.5) | `stopping` | -- |
| `going` | a limit of the epic's own budget is reached (Section 5.4.11) | `stopping` | -- |
| `stopping` | a force is asked for | `stopping` | -- |
| `stopping` | the flow has unwound | `ended` | `stopped` |

**5.1.3** The daemon MUST read back every epic in exactly one of the endings `running`, `done`,
`failed`, `stopped` and `unfinished` (Section 5.1.3), by the following mapping:

| What holds of the epic | Ending read back |
| --- | --- |
| no end recorded; the daemon of this machine holds it | `running` |
| no end recorded; the daemon of this machine does not hold it | `unfinished` |
| end recorded: the flow returned | `done` |
| end recorded: an error other than a stop or a budget exhaustion | `failed` |
| end recorded: stopped, forced, or a limit of its own budget reached | `stopped` |

**5.1.4** The daemon MUST NOT reopen an epic that has recorded an end.

**5.1.5** The daemon MUST report, through the methods `hosts.running` and `hosts.status`
([METHODS]), whether an epic is held by it, whichever host holds it.

**5.1.6** The daemon MUST record how the last epic of a workspace ended so that a client can tell
apart, each with its reason, an epic refused before its flow was called, an epic ended by its
budget, an error the flow raised and an error inside hmz.

### 5.2. Starting

**5.2.1** The daemon MUST start an epic only when a client asks for one, through the method
`epic.start` on a workspace host or on an exec host ([METHODS]).

**5.2.2** The daemon MUST refuse a start, by the first row of the following table that holds, before
any agent starts and before any session opens, stating the reason, and MUST NOT create an epic
directory for the refused request:

| # | Condition | Clause |
| --- | --- | --- |
| R1 | the flow cannot be found or loaded | Section 5.3 |
| R2 | a role is given that the flow does not declare | -- |
| R3 | one role is given more than once | -- |
| R4 | a required role is left out that the daemon does not fill itself | -- |
| R5 | a role is given that the daemon fills itself: an outworlder role or a local-environment role | -- |
| R6 | an agent is given whose harness differs from the harness its role names, or does not serve the capabilities its role declares | -- |
| R7 | an agent or env spec is given that cannot be read, or that names a runtime that is not saved | -- |
| R8 | a parameter is given that the flow does not declare, or a value that cannot be read as the declared type | Section 5.3.5 |
| R9 | the epic is given no budget | Section 5.4.1 |
| R10 | a backup target is named that does not exist | Section 8.2.2 |
| R11 | it asks to pick up where Section 5.7.5 forbids it | Section 5.7.5 |

**5.2.3** A start that passes Section 5.2.2 MUST create exactly one epic, in `starting`.

**5.2.4** The daemon MUST probe every env of the epic before the flow is called; where an env cannot
be reached or cannot hold what its role declares, and no fallback runtime holds it (Section 7.12),
the daemon MUST refuse the epic with the reason before the flow is called.

**5.2.5** The daemon MUST record in the epic the flow's canonical reference, the task, the
workspace, each role's agent and env as given, the env actually used for each role where it differs
from the env given, the parameters, the budget, the profiling switches, the backup targets and,
where it picks up, its origin (Section 6 of [DAEMON-FILES]).

**5.2.6** The daemon MUST call the flow with the task, every given agent and env, the workspace for
every local-environment role left out, and the epic's outworlder for every outworlder role left out.

**5.2.7** An epic started on an exec host MUST have an outworlder that is away, so that every
question its flow asks a person is answered as Section 5.2.7 states.

**5.2.8** Starting an epic through `epic.start` with `remember` false MUST NOT change the remembered
setup of any workspace (Section 5.8).

**5.2.9** The method `flows.check` ([METHODS]) MUST refuse exactly what Section 5.2.2 refuses for
the same request, with the same reasons, and MUST start nothing.

### 5.3. The flow and its parameters

**5.3.1** The daemon MUST resolve the flow reference of an epic as Section 5.3.1
states, before the epic is created.

**5.3.2** Where a flow reference resolves to nothing, the daemon MUST state which of the following
holds: an index lists the flow but it is not installed; the reference uses a spelling no longer
accepted, together with the accepted spelling; a path lacks its leading `./`; the index of a
flowverse the reference names has not been fetched.

**5.3.3** Where a flow fails while it is imported, the daemon MUST refuse the epic and state the
failure's reason.

**5.3.4** The daemon MUST load a flow as its files are when the epic starts. A change to those files
after the epic started MUST NOT affect that epic, and MUST take effect for the next epic that loads
the flow while no other epic of the same host uses it.

**5.3.5** A flow named by a version-control reference MUST be fixed, for the whole epic, to the
commit the reference resolved to when the epic first fetched it.

**5.3.6** The daemon MUST hand the flow every parameter given, validated against the type the flow
declares for it, and the declared default for every parameter not given.

**5.3.7** The daemon MUST reserve the parameter name `budget` for the budget, and MUST refuse a flow
that declares a parameter of that name.

### 5.4. Budget

**5.4.1** Every epic MUST execute under a budget that sets at least one limit (Section 3.4.1 of
[CONCEPTS]), and a limit MUST NOT be negative.

**5.4.2** A chat, an Ai-chan conversation among them, MUST execute under no budget, with no limit on
its spending.

**5.4.3** The graceful flag of each limit of a budget MUST be true unless it is given as false, for
that limit or for every limit.

**5.4.4** The cost and output tokens of every turn taken anywhere in an epic MUST count against the
budget of the epic and against the budget of every flow call above that turn.

**5.4.5** A duration limit MUST be a deadline counted from the start of the epic or flow call whose
budget it is, and MUST NOT be a sum over concurrent turns.

**5.4.6** The budget in force for a flow call MUST be the tighter, limit by limit, of the call's own
budget and what remains of every budget above it.

**5.4.7** The cost of a turn taken by a model that the price list does not price MUST count as zero
against a cost limit.

**5.4.8** Where an epic has a finite cost limit and an agent of the epic runs a model that the price
list does not price, the daemon MUST state, before the first turn and without asking, that the cost
limit cannot stop what that model spends.

**5.4.9** What the daemon does with the price list before an epic's first turn MUST be the following
mapping, "out of date" meaning missing or older than 24 hours (Section 8.2.2 of [DAEMON-AGENTS]):

| Cost limit | Price list | Before the first turn |
| --- | --- | --- |
| finite | out of date | a refresh is attempted, and the first turn waits for it no longer than that fetch's own timeout, and not once the epic is stopped |
| not finite | out of date | a refresh is made without delaying the epic |
| any | not out of date | nothing |

**5.4.10** Where pricing fails (Section 8.2.3 of [DAEMON-AGENTS]) once the price list has been
asked for under Section 5.4.9, the daemon MUST refuse the epic before its first turn, whatever its
budget, as a start refused.

**5.4.11** Once a limit of a budget is reached, the daemon MUST refuse every later turn under that
budget and MUST end the flow call that owns that budget.

**5.4.12** A turn under way when a limit is reached MUST be treated by the following mapping of that
limit's graceful flag:

| Graceful | The turn under way |
| --- | --- |
| true | finishes before the owning flow call is ended |
| false | is interrupted at the moment the limit is reached |

**5.4.13** A turn whose pricing fails MUST count as an infinite cost; where what an epic or flow
call has spent is not a finite number, the daemon MUST refuse every later turn under it with
`CostExceeded`, whatever its budget.

**5.4.14** The daemon MUST record an epic ended because a limit of its own budget was reached as
`stopped`, and MUST NOT record it as `failed`.

**5.4.15** The daemon MUST record the spent figures of an epic (Section 3.2.8 of [CONCEPTS])
when the epic ends, and MUST read back no spent figures for an epic that is executing or that ended
without recording them.

### 5.5. Stopping and forcing

**5.5.1** The daemon MUST take a stop of an epic from every attached client, through the method
`epic.stop`, and a force of a stopping epic through the method `epic.force` ([METHODS]); an exec
host MUST take a stop from the `hmz exec` that holds it.

**5.5.2** A stop MUST interrupt every turn under way and MUST cancel the flow, which then unwinds.

**5.5.3** As a stopped flow unwinds, the daemon MUST close every session and env, and remove every
temporary directory, that the flow opened and has not handed to flow state.

**5.5.4** The daemon MUST leave a file that an agent was writing when its turn was interrupted as it
was at the moment of interruption.

**5.5.5** A force MUST close every session of the epic still in a turn, and MUST answer the number
of sessions it closed.

**5.5.6** The daemon MUST record an epic ended by a stop or a force as `stopped`.

### 5.6. What an epic records

**5.6.1** The daemon MUST record, for every flow call within an epic, the task it was called with,
when it began, when it ended and how it ended, so that the epic reads back as the tree of flow calls
it made, whatever their depth and whatever the number that executed concurrently.

**5.6.2** The daemon MUST read back a flow call that ended by a cancellation from outside it, or by
a budget, as `stopped`.

**5.6.3** The daemon MUST record, for every session an epic opened, which agent opened it, which
flow call opened it, the account and model its turns ran as, the identifier its harness gave it, the
session it was forked from where there is one, and where it is kept (Section 6 of [DAEMON-FILES]).

**5.6.4** The records of Section 5.6 MUST be read through the methods `runs.list`, `runs.get`,
`runs.trace`, `runs.timeline` and `runs.span` ([METHODS]).

### 5.7. Picking up

**5.7.1** Picking up MUST be available only for an epic of a resumable flow that recorded flow
state.

**5.7.2** The daemon MUST keep the flow state of an epic inside that epic as the flow writes it, so
that the flow state is available to a later epic even where the process of the earlier epic was
killed.

**5.7.3** An epic that picks up MUST be a new epic with its own epic name, MUST record its origin,
and MUST start from a copy of the origin's flow state.

**5.7.4** Picking up MUST NOT change the origin.

**5.7.5** The daemon MUST refuse to pick up, stating the reason, where the flow is not resumable as
it is now, where no epic of the flow in the workspace recorded flow state, or where the origin was
imported and Section 5.7.10 forbids it.

**5.7.6** `epic.start` with `resume` `true` MUST pick up the newest epic of the named flow in the
host's workspace that can be picked up, and with `resume` naming an epic directory MUST pick up that
epic; each MUST use the agents, envs, parameters and budget the call gives.

**5.7.7** On picking up, the top-level flow call MUST continue from the flow state; a nested flow
call MUST continue from the earlier call that had the same callee, task, agents, envs and
parameters, and MUST start afresh where there is none.

**5.7.8** A session written into flow state MUST be carried on, in the epic that picks up, from its
conversation as it was when it was written, subject to the conditions of Section 5.7.8; every other session MUST start fresh.

**5.7.9** What the origin spent MUST NOT count against the budget of the epic that picks up.

**5.7.10** The daemon MUST refuse to pick up an imported epic unless the workspace it executed in
exists on this machine at the same absolute path and, where that workspace is a git repository and
the epic recorded a commit, the repository holds that commit; the refusal MUST state which condition
failed.

### 5.8. Remembered setup

**5.8.1** A workspace MUST remember, per flow, the last setup saved for that flow (Section 5.8.1), and which flow was last set up in it; the daemon MUST save it through the method
`flows.setup`, and through `epic.start` with `remember` `true` once the host has taken the start
([METHODS]).

**5.8.2** The daemon MUST answer the remembered setup of a flow in the result of the method
`flows.get` ([METHODS]) for the workspace it names.

**5.8.3** Saving one part of a flow's setup MUST NOT erase the other parts of that flow's remembered
setup that the save does not give.

**5.8.4** A remembered empty list of backup targets MUST mean no targets, and no remembered backup
targets MUST mean the default targets.

**5.8.5** A remembered agent that is not a harness, an account, a model and an effort, and nothing
else, MUST be read as nothing remembered (Section 5.8.5).

**5.8.6** Remembered setup MUST NOT turn on either profiling switch for an epic started on an exec
host or through `epic.start` with no switch given.

**5.8.7** The daemon MUST write remembered setup into the settings file under its lock (Section 4.5 of [DAEMON-FILES]), so that two clients saving setup for one workspace, whether through the daemon or
under the lock directly, MUST NOT overwrite each other's writes to different entries.

**5.8.8** A start refused under Section 5.2.2 MUST leave the remembered setup as it was.

### 5.9. Identity and listing

**5.9.1** The daemon MUST give every epic an epic name of the grammar of Section 5.9.1, unique among the epics of this machine.

**5.9.2** The daemon MUST keep every epic under the workspace in which it executed (Section 6 of
[DAEMON-FILES]).

**5.9.3** The method `runs.list` ([METHODS]) MUST list the epics of a workspace in the order they
were created.

**5.9.4** The daemon MUST name an executing epic by its epic name, in every result and notice about
it, once the epic has one.

**5.9.5** The daemon MUST read a directory among a workspace's epics that holds no epic record as no
epic, and MUST NOT fail to list the other epics because of it.

### 5.10. Concurrency

**5.10.1** At most one epic not started on an exec host MUST be `starting`, `going` or `stopping`
at a time in a workspace.

**5.10.2** The daemon MUST refuse `epic.start` on a workspace host while an epic is starting,
going or stopping there ([METHODS]).

**5.10.3** An epic started on an exec host MUST execute beside every other epic of its workspace,
and MUST NOT be refused because another epic executes in the same workspace.

**5.10.4** Epics of different workspaces MUST execute independently of one another.

## 6. Harness machines

Section 6 states where the daemon runs the harness of each session (Section 6.1 of [CONCEPTS]), as
the harness choice of its turns asks, and what it gives each harness. What the serving half and the
fence do on a target is [COGANCHOR]'s.

### 6.1. Platform requirements

**6.1.1** A mirrored session (Section 6.1.9 of [CONCEPTS]) MUST be refused at the start of its
first turn, with an error that names the platforms on which it can run, where its harness machine is
not Linux on x86-64 or aarch64.

**6.1.2** An env machine other than this machine MUST provide a POSIX `/bin/sh` and MUST be Linux
or macOS on x86-64 or aarch64. The daemon MUST NOT require root, a compiler, a kernel module, a
Python or an installed package on that machine.

**6.1.3** A native harness (Section 6.1.5 of [CONCEPTS]) MUST require the harness program to be
installed on the env machine and found on the `PATH` of the login the daemon reaches it as, without
looking in any other directory.

**6.1.4** hmz MUST carry the program `coganchor` ([COGANCHOR]) within its own installation, built
for each platform Section 6.1.2 names, and the daemon MUST copy to an env machine or a harness
machine other than this machine the build for the platform that machine's `uname -sm` reports
(Section 6.3 of [DAEMON-PROCESSES]). A session whose env machine is a platform with no build MUST fail
at the start of its first turn with an error that names that platform.

### 6.2. Where a turn's harness runs

**6.2.1** The harness of a session MUST run where the following mapping of the harness choice
(Section 6.1.7 of [CONCEPTS]) of its first turn and of its env machine puts it:

| Harness choice | Env machine this machine | Env machine another machine |
| --- | --- | --- |
| an env | a carried harness on this machine, with no mirror | the native harness of the env machine |
| this machine | a carried harness on this machine, with no mirror | a carried harness on this machine, in a mirror on this machine |
| a machine other than this machine | refused under Section 6.3.2 | a carried harness on that machine, in a mirror on that machine |
| none | a carried harness on this machine, with no mirror | the native harness of the env machine where Section 6.2.2 holds; otherwise a carried harness on this machine, in a mirror on this machine |

**6.2.2** Under the harness choice none, the harness of a session whose env machine is not this
machine MUST be the native harness of that machine exactly when every one of the following holds:

| Condition | Asked as |
| --- | --- |
| the env machine has the harness program | Section 6.3.4; a machine that cannot be asked has not got it |
| the env machine can hold the session's fence | Section 6.3.5 |
| no gating hook (Section 4.4.4 of [CONCEPTS]) is hung on the session | -- |
| the turn is not one that Section 6.7.3 refuses | -- |
| the turn carries on no kept conversation | -- |

**6.2.3** The daemon MUST NOT refuse a turn whose harness choice is none because a harness program is
missing.

**6.2.4** A session of a harness that starts no program of its own MUST have this machine as its
env machine and a carried harness on this machine, and a turn of it whose harness choice is not none
MUST be refused with `UnsupportedOperation`.

**6.2.5** Where a harness runs MUST be the mapping of Section 6.2.1 alone: no setting of a runtime,
a workspace or the daemon MUST change it.

### 6.3. Refusals

**6.3.1** Where the harness that Section 6.2.1 gives cannot hold the turn, the daemon MUST refuse the
turn, and MUST NOT put the harness anywhere else.

**6.3.2** The daemon MUST refuse a turn by the following mapping of its harness choice:

| Harness choice | Condition | Refusal |
| --- | --- | --- |
| an env | the env was not handed to the flow in this epic | `TypeError` |
| an env | the env's machine is not the env machine | `UnsupportedOperation` |
| an env, the env machine not this machine | the env machine has not got the harness program | `HarnessNotInstalled` |
| an env, the env machine not this machine | the env machine cannot hold the session's fence | `HarnessSandboxed` |
| an env, the env machine not this machine | the env machine cannot be asked either of the two questions above | `HarnessUnrecoverable` |
| an env, the env machine not this machine | a gating hook is hung on the session | `UnsupportedOperation` |
| a machine other than this machine | the env machine is this machine | `UnsupportedOperation` |
| a machine other than this machine | the env whose machine it is has been closed, or that machine cannot be reached | `EnvUnavailable`, `EnvConnectionError` |
| a machine other than this machine | the role's permission fences anything at all | `HarnessSandboxed` |

**6.3.3** The message of a refusal under Section 6.3.2 other than `TypeError` MUST begin `<where>:
<cli>'s harness cannot run where harness_runtime (<choice>) says: `, where `<where>` spells the env
as `<backend>[@<provider>]` and `<choice>` is `env` for an env, `local` for this machine, and the
machine's `<backend>[@<provider>]` for another machine.

**6.3.4** The daemon MUST ask an env machine whether it has the harness program over the same
connection, `PATH` and login that a native harness there uses, and MUST treat a machine that does
not answer within 300 seconds as one that cannot be asked.

**6.3.5** The daemon MUST ask each machine each question of Section 6.2.2 and Section 6.3.2 at most
once per role, machine and epic, and MUST ask whether a fence can be held only for a session held to
a fence that is not open.

### 6.4. Containers

**6.4.1** The daemon MUST start every container and swarm task it brings up for an env -- of the
kinds `docker`, `swarm` and `apple-container` -- with the `SYS_PTRACE` capability added, so that any
of them can hold a carried harness.

### 6.5. A session's harness across turns

**6.5.1** The daemon MUST decide where the harness of a session runs at the session's first turn,
before its harness is started, and MUST keep it there for the life of the session.

**6.5.2** A later turn of a session whose harness choice, under Section 6.2.1, gives another harness
machine, or a native harness where the session's is carried or a carried harness where it is native,
MUST be refused with `UnsupportedOperation`, and the session MUST stay where it was.

**6.5.3** Every turn of a chat's assistant MUST have the harness choice none.

**6.5.4** The daemon MUST NOT decide where a harness runs before the flow is called, and MUST NOT
refuse an epic for where a harness would run.

### 6.6. Recording

**6.6.1** The daemon MUST record with each session where its harness went, by the following
mapping (Section 6 of [DAEMON-FILES]):

| Harness | Recorded |
| --- | --- |
| any, the env machine this machine | the empty string |
| a carried harness on this machine, the env machine not this machine | `local` |
| a native harness | `env` |
| a carried harness on another machine | that machine as `<backend>[@<provider>]` |

**6.6.2** A reader of a session's record MUST read the recorded value `self` as `env`, and MUST show
any other value that Section 6.6.1 does not give as the text it is.

### 6.7. What each harness is given

**6.7.1** The account of a session MUST be used by the following mapping of where its harness runs
(Section 16.7 of [DAEMON-AGENTS]):

| Harness | The account's variables | The account's credential files |
| --- | --- | --- |
| carried on this machine | used on this machine; not passed to the commands the agent runs on the env machine | used on this machine |
| native | given to the harness program as the turn's environment, never on a command line | put, for the turn alone, in a directory on the env machine that only the target's own user can enter |
| carried on another machine | not sent to the harness machine; the harness runs as that machine's own sign-in | not sent to the harness machine |

**6.7.2** For a session whose env machine is not this machine and whose harness is native or
carried on this machine, the daemon MUST set `HUMANIZE` to hmz's version, `HUMANIZE_TARGET` to the
target, and `HUMANIZE_WORKSPACE` to the absolute workspace path as the env machine names it, in the
harness's environment.

**6.7.3** A turn of a native harness MUST be refused where it is offered the flow's own tool
callbacks or command lines, unless its harness receives each callback over the channel the daemon
drives it through.

**6.7.4** The daemon MUST ask [COGANCHOR] for a fence by the following mapping of where the
session's harness runs:

| Harness | Fence |
| --- | --- |
| carried on this machine, env machine not this machine | around the agent on the harness machine, and around every command the agent runs on the env machine |
| native | around the harness program on the env machine |
| carried on another machine | none: a session held to any fence that is not open is refused with `HarnessSandboxed` |

### 6.8. Where a mirror is

**6.8.1** The mirror of a mirrored session MUST be where the following mapping says:

| Env kind | Harness | Mirror | Lifetime |
| --- | --- | --- | --- |
| `ssh` | carried on this machine | the path of the env's workdir on this machine | -- |
| `docker`, `swarm`, `apple-container`, `slurm` | carried on this machine | under the home, in a directory of that container, service or job (Section 4 of [DAEMON-FILES]) | removed when the env is closed |
| any | carried on a machine other than this machine | under the harness machine's own cache directory, under a name derived from the workspace and the target (Section 9 of [DAEMON-FILES]) | kept between turns |

**6.8.2** The agent of a mirrored session MUST start in the session directory, named as the env
machine names it, and MUST see in the mirror the same names, contents, sizes, modes and modification
times at the same paths as the env machine has in the workspace; what else a mirror guarantees is
Section 6.8.

**6.8.3** The daemon MUST refuse, with `FileExistsError`, to use as a mirror a directory that holds
files and was never a mirror, and one that was last a mirror of another target, unless the caller
forces it.

**6.8.4** The daemon MUST refuse, with an `OSError` whose message begins `cannot keep the local copy
of the work at <path>`, a mirror path that is not a directory or cannot be created.

### 6.9. Workspace configuration across machines

**6.9.1** A harness MUST read project-level configuration from the env's workspace, as found from
the session directory, and system-level and user-level configuration from the harness machine,
wherever the harness runs.

**6.9.2** What the daemon does with program-running configuration (Section 4.8.3 of
[CONCEPTS]) that the harness would read as project-level from the env's workspace MUST be the
following mapping:

| Session | When | Result where such configuration is found |
| --- | --- | --- |
| not mirrored, or mirrored with the harness machine the env machine | any | honoured by the harness |
| mirrored | opening a session, forking a session into a session directory, carrying on a kept conversation in a session directory | `UnsupportedOperation`, before the harness is started |
| mirrored | before every turn | the turn refused with `UnsupportedOperation` |

**6.9.3** The error of Section 6.9.2 MUST name each file that holds such configuration and each key
in it.

**6.9.4** Where the env machine cannot be reached for the check of Section 6.9.2, the daemon MUST
raise `HarnessDropped`.

**6.9.5** The files and keys that count as program-running configuration for each harness MUST be
those of Section 5.5 of [DAEMON-AGENTS].

### 6.10. Moving, forking, keeping and carrying on

**6.10.1** The daemon MUST treat a turn, fork, keep or carry-on of a session by the following
mapping, `<cli>` being the harness:

| Request | Condition | Result |
| --- | --- | --- |
| a turn | on another machine than the session's previous turn | `UnsupportedOperation`; the session stays where it was |
| a turn | in another workdir on the same machine, on a harness that cannot fork into another directory | `UnsupportedOperation` |
| a turn | in another workdir on the same machine, on a harness that forks into another directory | the conversation continues as a fork of itself, with its harness put for the new place under Section 6.2 |
| a fork | onto another machine | `UnsupportedOperation: <cli> cannot fork a session onto another machine` |
| keeping | a harness carried on this machine | kept, its conversation kept on this machine |
| keeping | a native harness, or a harness carried on another machine | `StateNotSerializable`, before anything is written |
| carrying on | the turn's harness native or carried on another machine | `UnsupportedOperation`, before the harness is started |
| carrying on | a fork-in-place harness carried on this machine, the env machine not this machine, in a mirror at a path other than the workdir's own | `UnsupportedOperation` |
| carrying on | a conversation kept by another harness | `UnsupportedOperation` |

**6.10.2** The conversation of a session whose harness is native or carried on another machine MUST
stay where that session's harness keeps it, on its harness machine; the daemon MUST copy what the
session logs into the epic as it goes and whole as it closes.

### 6.11. Targets

**6.11.1** The daemon MUST refuse, with `ValueError` naming every accepted spelling, a target that
is none of the spellings of Section 6.2 of [CONCEPTS], and a docker endpoint that is none of
the spellings of Section 6.11.1.

**6.11.2** The daemon MUST refuse with `ValueError` a `peer://` target given together with a harness
machine other than this machine.

**6.11.3** Every `docker` command for a container on an endpoint other than this machine's default
MUST name that endpoint on its own command line, and MUST run without the variables that would send
it elsewhere.

**6.11.4** A `docker://` target naming a `user` MUST keep hmz's files in that container in
directories named for that user, and the daemon MUST refuse one that is not a directory owned by
that user before anything is put in or run from it.

**6.11.5** Every command the daemon runs on the node of a `slurm://` target MUST be a step of that
job sharing its allocation on its one node, and MUST receive nothing of the daemon's environment but
`HOME` and `USER`; the option `python=PATH` MUST be accepted and MUST NOT be used.

## 7. Environments

Section 7 states the envs the daemon gives a flow's env roles and the runtimes it puts them on. The
kinds, providers, workdirs and the other terms of this section are defined in Section 7.1 of
[CONCEPTS] and Section 7.5.

### 7.1. Opening and probing

**7.1.1** An env MUST be in exactly one of the states `made`, `probed`, `closed`, where `made` is
from when the env object exists until its first probe, and the daemon MUST NOT connect to an env
machine, start a container or service, or submit a job while the env is `made`; it MUST do so when
it first probes the env.

**7.1.2** The daemon MUST probe every env of an epic before any agent starts. An env of a pool role
(Section 11.10 of [FLOW]) is not one of these: for a pool role the daemon MUST open no env before
the flow starts, and MUST open, probe and hold to the request one env per acquire, at the spec the
pool role was given, made for the pool's environment type with the request's amounts, falling back
as Section 7.12 specifies. Such an env MUST be closed when it is released.

**7.1.3** The daemon MUST bring up every env of an epic concurrently; the first refusal MUST stop
the rest, and where two or more are refused the daemon MUST raise the refusal of the role that comes
first in declaration order.

**7.1.4** A probe MUST learn the env machine's home, its CPU count, its memory, its GPUs (as
`CUDA_VISIBLE_DEVICES` narrows them) and the smallest GPU's memory, and whether `git` and `bash` are
on the `PATH`.

### 7.2. Resources and capabilities

**7.2.1** The daemon MUST check a role's declared resources by the following mapping of its env:

| Env | Check | Refusal |
| --- | --- | --- |
| not a brought-up env | the declared resources against what the probe found | `ResourceUnmet: <flow>: '<role>' needs <n> <unit>, and the environment given has <m>`, `<unit>` being `CPUs`, `bytes of memory`, `GPUs` or `bytes of memory per GPU` |
| a brought-up env | sized or asked for by the declared resources, as the section of its kind says | `ResourceUnmet` only where the runtime cannot hand them out |

**7.2.2** The env mixins an env serves MUST be the following mapping of its probe:

| Mixin | Served where |
| --- | --- |
| `GitEnvMixin`, `GitWorktreeEnvMixin` | the probe found `git` on the `PATH` |
| `BashEnvMixin` | the probe found `bash` on the `PATH` |
| every other env mixin | always |

**7.2.3** A role declaring a mixin its env does not serve MUST be refused with `CapabilityMissing`
before anything runs, naming the missing program where `git` is the cause.

**7.2.4** An image a role declares MUST be ignored by every kind but `docker`, `swarm` and
`apple-container`, and by a `docker` env working in a running container (Section 7.8.3).

### 7.3. Commands

**7.3.1** Every command an env runs MUST run in a process group of its own with standard input
closed, with the one exception of a terminal (Section 7.14).

**7.3.2** A command that passes its timeout MUST be killed with its whole process group and MUST
raise `EnvCommandTimeout: <command> ran past its timeout of <n>s in <workdir>, and was killed`.

**7.3.3** A command still running when its env is closed MUST be killed and MUST raise `EnvError:
<command> was killed: its environment was closed`.

### 7.4. Derived envs

**7.4.1** A derived env MUST be on the same machine as the env it was derived from, and MUST share
that env's connection.

**7.4.2** Where a derived env lives MUST be the following mapping of the kind of the env it was
derived from:

| Kind | Where the derived env lives |
| --- | --- |
| `local`, `ssh`, `slurm` | under hmz's home on the env machine (Section 4 of [DAEMON-FILES] and Section 9 of [DAEMON-FILES]) |
| `docker`, `swarm`, `apple-container` | inside that env's container, going with it |

### 7.5. Runtimes

**7.5.1** A runtime MUST NOT be visible to a flow: an env put on a runtime MUST offer the flow the
same env protocol whatever runtime it is on.

**7.5.2** A runtime MUST be saved in the settings file (Section 4 of [DAEMON-SETTINGS]) through the
methods `runtimes.set`, `runtimes.remove` and `runtimes.import` ([METHODS]); its kind and its name
MUST be taken from where it is saved, whatever its entry says, and its name MUST match
`[A-Za-z0-9][A-Za-z0-9._-]*`.

**7.5.3** The daemon MUST refuse a runtime with `ValueError` when it is saved, and MUST NOT leave
that refusal until the runtime is used, where any field fails its rule in this document or in
Section 4 of [DAEMON-SETTINGS].

**7.5.4** The daemon MUST refuse to save a runtime under a name its kind already has, unless the
save replaces it.

**7.5.5** The method `runtimes.list` ([METHODS]) MUST NOT list a runtime that cannot be read, and
the daemon MUST refuse an env naming one with `EnvUnavailable: the <kind label> '<name>' cannot be
read; fix or remove it: runtimes.<kind>.<name> in <settings file>`.

**7.5.6** A fallback entry naming a runtime nobody saved MUST be accepted when saved, and MUST be
refused, or count as unable to hold the env, when used.

**7.5.7** A runtime of every kind MUST accept a fallback list of `<backend>:<name>` entries, whose
meaning is Section 7.12; the daemon MUST refuse an entry of another shape, one given twice, and one
naming the runtime itself.

**7.5.8** The method `runtimes.check` ([METHODS]) MUST NOT raise: it MUST answer whether the runtime
was reached, why not, and what it has -- CPUs, memory, GPUs, the GPUs that answer, OCI runtimes and
version where the kind has them -- and every way in which the runtime cannot hand out what it is
saved to hand out.

**7.5.9** Checking an ssh runtime MUST fail rather than wait where the host asks for a password.

### 7.6. `local`

**7.6.1** A `local` env MUST be a directory on this machine, which MUST exist when the env is made;
otherwise the daemon MUST raise `EnvUnavailable: there is no directory <path> on this machine`.

**7.6.2** A `local` env MUST take no provider.

**7.6.3** A `LocalEnv` role MUST be filled with the workspace the epic was started in; a `LocalEnv`
role given an env on another machine MUST be refused with `CapabilityMissing`.

### 7.7. `ssh`

**7.7.1** An `ssh` env MUST be a directory on a host reached with the system `ssh`, named either by
a saved ssh runtime or by a host nobody saved.

**7.7.2** An `ssh` env's workdir MUST be absolute, or under `~`, which MUST be the login's home.

**7.7.3** Every field of a saved ssh runtime that is set MUST reach every `ssh` to its host ahead of
hmz's own options; the host and port MUST form the destination, and the user, identity file, jump
host, configuration file and every other option MUST be passed as `ssh` options.

**7.7.4** The daemon MUST NOT read or print what an identity file holds.

**7.7.5** An ssh runtime imported from an ssh configuration through `runtimes.import` MUST name the
configuration's `Host` alias and MUST NOT name what the alias resolved to; importing it again MUST
keep its workdir and fallback list, and MUST NOT overwrite a runtime that was typed rather than
imported.

**7.7.6** An ssh runtime with neither a host nor an alias, with an option that has a field of its
own, or with a value holding a newline or `"` MUST be refused when saved.

### 7.8. `docker`

#### 7.8.1. A container of its own

**7.8.1.1** A `docker` env whose runtime names no running container MUST be one container of its
own on the daemon its runtime names, started when the env is probed and removed when the env is
closed.

**7.8.1.2** The container's image MUST be the role's declared image, else the runtime's image, else
`python:3.12-slim`, and MUST need nothing but `/bin/sh` on a platform that Section 6.1.2 names.

**7.8.1.3** The workdir MUST be a directory of the docker daemon's host, mounted into the container
at its own path; the daemon MUST refuse with `EnvUnavailable` a workdir the docker daemon's host has
not got, and MUST refuse a workdir under `~` on a docker daemon not on this machine.

**7.8.1.4** The user the container runs as MUST be the following mapping of where its docker daemon
is:

| Docker daemon | User in the container |
| --- | --- |
| on this machine, not rootless | this user |
| on this machine, rootless | root |
| on another machine | the owner of the workdir on the docker daemon's host |

**7.8.1.5** The container MUST have `HOME=/tmp` set, and MUST see no GPU unless it was given GPUs.

**7.8.1.6** The container MUST be given exactly the CPUs, memory and GPUs its role declares as hard
limits, no limit on a resource the role does not declare, and no GPU where the role declares none.

**7.8.1.7** The container MUST be started with the runtime's OCI runtime and run arguments.

**7.8.1.8** The container MUST be named `<name_prefix>-<role>-<8 hex digits>` where the runtime sets
a name prefix, and `humanize-<provider>-<role>-<8 hex digits>` otherwise, `<provider>` being `local`
for a default provider; `-<role>` MUST be left out for an env of no role.

**7.8.1.9** The container MUST carry the labels `humanize=<uid>`, `humanize.cpus`,
`humanize.memory`, `humanize.gpus` (what it was given), `humanize.provider`, `humanize.role`,
`humanize.host` (this host's name) and `humanize.pid` (the owning process); the daemon MUST NOT take
any of these from a label the caller gives.

#### 7.8.2. Allocation

**7.8.2.1** Before any agent starts, the daemon MUST hold what the role asks against what the
runtime is saved to hand out -- its saved CPUs, memory and GPUs, each the docker daemon's own where
saved as zero or empty, its GPU memory and its container limit -- less what the runtime's running
containers hold, read off their labels.

**7.8.2.2** The daemon MUST hand out GPUs as the first GPUs that no running container holds among
those of the docker daemon's host that answer when asked, each by the CDI name it answered under,
else by its UUID; where nothing can be asked, the daemon MUST treat every GPU listed as answering.

**7.8.2.3** Two epics on this machine allocating from one runtime concurrently MUST NOT both be
given the same share.

**7.8.2.4** A shortage MUST raise `ResourceUnmet`, every shortage joined by `; `, each saying how
much of what is free and which container holds the rest.

> Informative: allocations made from different machines against one docker daemon are counted from
> the labels each finds, and can exceed the runtime's limits when made at the same moment.

#### 7.8.3. A running container

**7.8.3.1** A `docker` env whose runtime names a running container MUST work in that container,
which the daemon MUST NOT start, stop, remove, label or count against any limit.

**7.8.3.2** A runtime naming a running container MUST be refused when saved where it also sets an
image, an OCI runtime, run arguments, a name prefix, CPUs, memory, GPUs, GPU memory or a container
limit.

**7.8.3.3** A runtime naming a container that does not exist or is not running MUST raise
`EnvUnavailable: docker@<provider>: cannot work in the container <container>: <reason>`.

**7.8.3.4** The env's resources MUST be what the probe inside the container finds, and the role's
declared image MUST be ignored.

**7.8.3.5** The workdir MUST be a path inside the container, which the daemon MUST NOT mount.

**7.8.3.6** Two or more envs and epics MUST be able to work concurrently in one running container,
each with mirrors of its own; closing an env MUST remove its own mirrors and nothing else.

#### 7.8.4. Running as a user, with variables, under a wrapper

**7.8.4.1** Where a docker runtime sets an exec user `UID[:GID]`, exec variables `NAME=VALUE` or
exec wrapper words, every command the daemon runs in an env's container on that runtime -- the
serving half, a native harness CLI and every command an agent runs there -- MUST run as that user,
with those variables, under those words.

**7.8.4.2** An exec user that is not `UID[:GID]`, an exec variable that is not `NAME=VALUE`, and an
exec wrapper word that is empty or spans lines MUST be refused when saved.

#### 7.8.5. Runtime fields

**7.8.5.1** A docker runtime's endpoint MUST be one of `local`, `unix:///PATH`, `tcp://HOST:PORT`,
`ssh://[USER@]HOST[:PORT]`, `ssh:<name>` of a saved ssh runtime, and `context:<name>`; an
`ssh:<name>` endpoint MUST be dialled with every option of that ssh runtime.

**7.8.5.2** TLS certificates MUST be accepted only for a `tcp://` endpoint.

**7.8.5.3** A name prefix of a docker or swarm runtime MUST consist of letters, digits, `-` and `_`,
MUST start and end with a letter or a digit, and MUST be at most 54 characters; any other MUST be
refused when saved.

**7.8.5.4** Negative amounts of CPUs, memory, GPU memory or containers MUST be refused when saved.

#### 7.8.6. Errors

**7.8.6.1** The daemon MUST raise the following errors of a `docker` env:

| Condition | Error |
| --- | --- |
| no `docker` on this machine | `EnvUnavailable: <where>: docker was not found on this machine` |
| a docker daemon that does not answer | `EnvConnectionError: could not connect to <where>: <reason>` |
| a container that does not start | `EnvUnavailable: <where>: could not start a container of <image> on <endpoint>: <reason>` |

### 7.9. `swarm`

**7.9.1** A `swarm` env MUST be the one task of a service of its own, created on the swarm manager
its runtime names when the env is probed, and removed when the env is closed; the task MUST NOT be
restarted.

**7.9.2** The service MUST be created from the image a `docker` env's container would be (Section
7.8.1.2), with the workdir mounted at its own path on whichever node the task lands on; every node
the task can land on MUST have the workdir at that path.

**7.9.3** The task MUST run as this user where the manager is on this machine, and as the owner of
the workdir on the manager's host otherwise.

**7.9.4** The service MUST reserve exactly the CPUs and memory its role declares and be limited to
them, and MUST reserve one unit of the runtime's GPU generic resource for each GPU the role
declares; a role declaring GPUs of a runtime naming no GPU resource MUST be refused with
`ResourceUnmet`.

**7.9.5** The service MUST be placed under the runtime's constraints, created with its run
arguments, and named and labelled as Section 7.8.1.8 and Section 7.8.1.9 name and label a container.

**7.9.6** Before any agent starts, the daemon MUST hold what the role asks against the runtime's
task limit, and its CPUs and memory where saved, less what the runtime's services hold; a shortage
MUST raise `ResourceUnmet` as Section 7.8.2.4 says, and Section 7.8.2.3 MUST hold.

**7.9.7** A task no node takes for want of room MUST raise `ResourceUnmet` with the scheduler's
words, with its service removed: without waiting where no node able to take a task has the capacity
to hold it, and after 30 seconds otherwise.

**7.9.8** A task that fails, or does not run within 600 seconds of being placed, MUST raise
`EnvUnavailable`, and its service MUST be removed.

**7.9.9** A manager that manages no active swarm, or is only a worker of one, and a node without
the workdir MUST raise `EnvUnavailable`.

**7.9.10** The daemon MUST reach the task's container through the docker daemon the runtime names
for that node's host, else through the manager where the task landed on the manager, else over ssh
to the node's address.

**7.9.11** A swarm constraint MUST compare an attribute with `==` or `!=`; a GPU resource MUST be
one word; a node MUST be named by a saved ssh runtime or by `[user@]host[:port]`. Any other MUST be
refused when saved.

### 7.10. `apple-container`

**7.10.1** An `apple-container` env MUST be one container of Apple's `container` of its own on this
machine, started when the env is probed and deleted when it is closed.

**7.10.2** No `container` command on this machine MUST raise `EnvUnavailable`, and a container
system that does not answer or is not running MUST raise `EnvConnectionError`.

**7.10.3** The container MUST be started from the image a `docker` env's container would be
(Section 7.8.1.2), MUST run as this user, and MUST mount the workdir, a directory of this machine,
at its own path and at the other name macOS gives it under `/private` where it has one. A workdir
holding a comma MUST be refused.

**7.10.4** The container MUST be sized with the CPUs and memory its role declares, memory rounded up
to a whole MiB, and with `container`'s own size where the role declares none.

**7.10.5** A role declaring GPUs MUST be refused with `ResourceUnmet`.

**7.10.6** The container MUST be named as Section 7.8.1.8 says, with a name prefix never set, and
labelled as Section 7.8.1.9 says without `humanize.gpus`.

**7.10.7** Before any agent starts, the daemon MUST hold what the role asks against the runtime's
CPUs and memory (this machine's where saved as zero) and its container limit, less the size of every
running container of the runtime; a shortage MUST raise `ResourceUnmet`, and Section 7.8.2.3 MUST
hold.

> Informative: a mirrored session cannot run on macOS (Section 6.1.1), so a session in an Apple
> container needs a native harness, with an image holding the CLI, or a harness carried on the
> container's own machine.

### 7.11. `slurm`

**7.11.1** A `slurm` env MUST be one job of its own of one task on one node, submitted with `sbatch`
from this machine when the env is probed and cancelled when the env is closed.

**7.11.2** The job MUST be submitted under the runtime's partition, account, quality of service,
time, constraint and run arguments, each where set, and MUST ask for exactly the CPUs, memory
(rounded up to a whole MiB) and GPUs its role declares, nothing where the role declares none.

**7.11.3** The job MUST receive nothing of the daemon's environment but `HOME` and `USER`.

**7.11.4** The workdir MUST be the same path on this machine and on every node the job can land on;
the daemon MUST NOT mount or copy it, and the role's declared image MUST be ignored.

**7.11.5** The job MUST be named as Section 7.8.1.8 says, and MUST carry in its comment the labels
of Section 7.8.1.9 and `humanize.name`.

**7.11.6** The daemon MUST reach the job's node by the following mapping of the runtime's way in,
and MUST NOT use the runtime's Python:

| Way in | How the node is reached |
| --- | --- |
| `srun` | a step of the job per connection |
| `tcp` | a connection per session to a serving half that the job itself runs, presenting a secret the job was given on no command line |

**7.11.7** Before any agent starts, the daemon MUST hold what the role asks against the runtime's
job limit, and its CPUs and memory where saved, less what the runtime's jobs hold, waiting or
running; a shortage MUST raise `ResourceUnmet` as Section 7.8.2.4 says. Section 7.8.2.3 MUST hold
until the job is submitted and MUST NOT hold while the job waits for a node.

**7.11.8** A job still waiting once the runtime's maximum wait is over MUST be cancelled and MUST
raise `ResourceUnmet: <where>: job <id> was not given a node within <n>s: it is pending for
<reason>`; a maximum wait of 0 seconds MUST wait without limit.

**7.11.9** No `sbatch` on this machine, a job refused or ended before it ran, a `tcp` serving half
that does not say it is listening within 60 seconds, and a node without the workdir MUST raise
`EnvUnavailable`; a node that cannot be reached MUST raise `EnvConnectionError`.

**7.11.10** A partition, account or quality of service of more than one name, a time Slurm's
`--time` does not take, a constraint of more than one word, a Python neither absolute nor under
`~/`, and a way in other than `srun` and `tcp` MUST be refused when saved.

### 7.12. Falling back

**7.12.1** Where an env names a saved runtime that cannot hold it -- opening is refused, probing
fails with `EnvUnavailable` or `EnvConnectionError`, or the runtime or its machine cannot give what
the role declares (`ResourceUnmet`) -- the env MUST be held by the first runtime of that runtime's
fallback list, in order, that holds it.

**7.12.2** The daemon MUST close every env refused on the way.

**7.12.3** The daemon MUST NOT walk the fallback list of a runtime it fell back to.

**7.12.4** An env that names no saved runtime MUST have no fallback. A runtime of another backend
than the one the env's role is bound to ([FLOW] Section 11.3.3) MUST be passed over on the
fallback list.

**7.12.5** An env moved to a fallback runtime MUST use that runtime's saved workdir, else the
workdir the env named.

**7.12.6** The daemon MUST tell every client of the epic, as a notice, `<kind>:<from> cannot hold
'<role>': <reason>; using <kind>:<to>`.

**7.12.7** Where every runtime refuses, the daemon MUST raise an error of the kind of the last
refusal, naming every runtime tried and why.

**7.12.8** The daemon MUST record in the epic the env as named and, where they differ, the runtime
each role was put on (Section 6 of [DAEMON-FILES]); an epic picked up again MUST be given the env as
named.

### 7.13. Leftovers

**7.13.1** A leftover (Section 7.1.10 of [CONCEPTS]) of a `docker`, `swarm`, `apple-container`
or `slurm` runtime MUST NOT outlive the next allocation on this machine from that runtime: the
daemon MUST remove it, with its mirrors, before it allocates.

**7.13.2** The daemon MUST NOT remove a container, service or job whose labels name another user or
another host.

**7.13.3** The daemon MUST NOT remove a running container that a docker runtime names, nor the
mirrors of an epic that worked in it and was killed.

### 7.14. Users in an env

**7.14.1** The daemon MUST let a client reach every env of the epic going, or of the last one, of
the host it is attached to -- every root env of its roles, the workspace of a chat, and every
derived env, until its flow destroys it -- while that env is open, through the methods `env.*`
([METHODS]): browse, read and write its files, open terminals in it, and see and work its git
repository.

**7.14.2** The daemon MUST let a client reach the workspace of a chat whether or not the chat is
folded away when it is asked for, by carrying the chat on with nothing said (Section 17.8.2 of
[DAEMON-AGENTS]).

**7.14.3** What a client can do in an env MUST be the following mapping of the mixins the env serves
(Section 7.2.2), whatever its role declares:

| The env serves | The client can |
| --- | --- |
| `FilesEnvMixin` | browse, read and write its files |
| `ShellEnvMixin` | open terminals in it |
| `GitEnvMixin` or `GitWorktreeEnvMixin` | see and work its changes |
| `RewindableEnvMixin` | see its snapshots and rewind it |

**7.14.4** The daemon MUST answer, for every env, the mixins it serves and the mixins its role
declares, so that a client can show first the first of files, terminals, changes and snapshots whose
mixin the role declares, else files.

**7.14.5** A terminal (Section 7.4.1 of [CONCEPTS]) MUST run in the env's workdir, in a process
group of its own, with the pseudo-terminal as its standard input, output and error, and MUST run the
env machine's login shell: `$SHELL -l` where `SHELL` is set there, else `bash -l` where `bash` is on
the `PATH`, else `/bin/sh -l`.

**7.14.6** A terminal MUST NOT have a timeout. It MUST be killed, with its whole process group, when
a client closes it through `env.term.close`, when its env closes, and once no client has viewed it
for 10 minutes; a client detaching MUST NOT kill it otherwise.

**7.14.7** A terminal MUST keep the last 256 KiB of what it printed, which the daemon MUST hand to a
client that opens it again through `env.term.open`.

**7.14.8** What a client does in an env MUST NOT grant anything to a flow, a session or an agent,
and the means of Section 7.14 MUST NOT be offered to a flow.

**7.14.9** The daemon MUST record each change a client makes to an env, and each terminal opened, in
the epic's history, naming the client, what it did and the path it named where it named one; what is
typed into a terminal and what it prints MUST NOT be recorded.

**7.14.10** The daemon MUST refuse `env.term.open` and `env.term.input` on a session over an
untrusted carrier with `Terminals are off for paired devices; turn on envs.paired_terminals.`
unless the setting `envs.paired_terminals` of the daemon's machine is `true` (Section 5.12 of
[DAEMON-SETTINGS]), read at each call.

**7.14.11** Rewinding an env through `env.git.rewind` MUST be refused while a session working in
that env has a turn open.

## 8. Backups, Export and Import

Section 8 states how the daemon copies an epic off this machine and back. The backup target, the
default targets, the policies, the epic key, the bundle, the manifest and credential scrubbing are
defined in Section 10 of [CONCEPTS].

### 8.1. Targets

**8.1.1** The daemon MUST keep backup targets, and the default targets among them, as the setting
`backup` of the home and not of any workspace (Section 10 of [DAEMON-SETTINGS]), written through the
method `settings.set` and read through `settings.get` ([METHODS]).

**8.1.2** A backup target's name MUST be of the grammar of Section 8.1.2.

**8.1.3** A backup target MUST have a non-empty URL.

**8.1.4** A backup target's branch MUST be `main` unless another is given.

**8.1.5** A backup target's interval MUST be a whole number of minutes of at least 1, and MUST be 30
minutes unless another is given.

**8.1.6** A backup target with no policy MUST be backed up to on request only (Section 8.4).

**8.1.7** Writing backup targets MUST refuse, writing nothing, a target that violates Section 8.1.2
to Section 8.1.5, a policy other than `session`, `interval` and `end`, two targets of one name, and
a default target naming no target; writing them MUST leave every other setting unchanged.

**8.1.8** Reading backup targets MUST read an entry that is not a valid target as no target, and a
default naming no target as no default.

### 8.2. Choosing targets

**8.2.1** The targets an epic is backed up to MUST be the following mapping of the `backup` it was
started with ([METHODS]):

| `backup` given | Targets |
| --- | --- |
| absent or `null` | the default targets |
| an empty list | none |
| a list of names | exactly those targets |

**8.2.2** The daemon MUST refuse to start an epic naming a backup target that the setting `backup`
does not hold.

**8.2.3** An epic MUST record the backup targets it was started with.

### 8.3. Policies

**8.3.1** The daemon MUST back an epic up to each of its targets by the following mapping of that
target's policies, whichever way the epic was started:

| Policy | Backed up |
| --- | --- |
| `session` | each time one of the epic's sessions closes |
| `interval` | every interval of the target while the epic executes |
| `end` | once when the epic ends, whatever its ending |

### 8.4. Backing up on request

**8.4.1** A backup on request, through the method `runs.backup` ([METHODS]), MUST go to the targets
named, else to the targets the epic was started with, else to the default targets.

**8.4.2** A backup on request MUST be refused for a target the setting `backup` does not hold, and,
with `There is no backup target: add one in Settings.`, for an epic with no target to go to.

**8.4.3** `runs.backup` MUST answer once the backup is queued, without waiting for it to end; how
the backup went MUST then be read from the epic's record (Section 8.5.11).

**8.4.4** A chat MUST be backed up on request through the method `chat.backup` ([METHODS]) as an
epic is through `runs.backup`.

### 8.5. Content and delivery

**8.5.1** A backup MUST hold exactly the files a bundle of the epic holds (Section 8.7), scrubbed as
a bundle is (Section 8.9), under the epic key on the target's branch, laid out as files rather than
as an archive.

**8.5.2** A backup MUST be one commit whose message names the epic and the reason it was made:
`session`, `interval`, `end` or `manual`.

**8.5.3** A backup MUST start from what the remote branch holds, MUST create the branch where the
remote has none, and MUST be tried once more where the push is refused.

**8.5.4** The daemon MUST NOT make a commit where nothing but the manifest of the epic changed since
the last backup.

**8.5.5** A backup MUST NOT carry the epic's own record of how its earlier backups went.

**8.5.6** The daemon MUST reach a backup target only with this machine's own git and the credentials
git already uses, MUST NOT prompt anyone for anything, and MUST bound every git command by a timeout
(Section 10 of [DAEMON-PROCESSES]).

**8.5.7** Where git has no author identity configured, the daemon MUST commit as `hmz
<hmz@localhost>`.

**8.5.8** A backup MUST NOT delay the epic, any client or any other backup: each backup MUST be
queued and executed in the background, backups to one target MUST execute one at a time, and an epic
already queued for a target MUST NOT be queued for it a second time.

**8.5.9** Two processes on this machine MUST NOT back up to one target at the same time.

**8.5.10** A failed backup MUST be recorded in the epic and MUST NOT be raised to the epic or to a
client.

**8.5.11** The daemon MUST record in the epic, for each target, when its last backup was made,
whether it succeeded, why it failed with any credential removed, and why it was made, and MUST
answer this through the methods `runs.list` and `runs.get` ([METHODS]).

### 8.6. Listing and downloading

**8.6.1** The method `backups.epics` ([METHODS]) MUST list the epics a backup target holds by
fetching the target's branch afresh, under the same exclusion (Section 8.5.9), timeouts and absence
of prompts (Section 8.5.6) as a backup, and MUST read the list from the manifests there alone.

**8.6.2** A listed epic MUST state its epic key, its machine, the workspace it states it executed
in, its epic name, its flow, its task, when it began, when it ended, how it ended (empty where it
had not ended when backed up), the commit its manifest states (Section 8.8.3), and whether this
machine holds it.

**8.6.3** Downloading an epic through the method `backups.pull` ([METHODS]) MUST import it exactly
as importing a bundle does (Section 8.11), with the same refusals, an epic this machine backed up
and still holds counting as an epic already here.

**8.6.4** A downloaded epic MUST record that it was imported from its epic key on its target, naming
the target's URL with any credential removed.

**8.6.5** The daemon MUST refuse to download an epic key that is not three non-empty path segments,
none starting with `.` and none containing `\`.

**8.6.6** `backups.epics` and `backups.pull` MUST refuse a target the setting `backup` does not
hold, and a target that cannot be reached with the reason; a refusal MUST NOT carry a credential of
a URL.

### 8.7. Bundle content

**8.7.1** A bundle MUST hold, under one directory named after the epic, every record the epic wrote,
its flow state, its environment and flow profiles, and every trace gathered of it, each only where
the epic wrote one.

**8.7.2** A bundle MUST hold every log file of every session of the epic, under
`sessions/<session>/`, whether the epic keeps it or the CLI kept it elsewhere on this machine.

**8.7.3** A bundle MUST hold the screen transcript a client hands it, as `transcript.md`, and none
where none is handed.

**8.7.4** A bundle MUST hold a manifest.

**8.7.5** The daemon MUST refuse to export a directory that holds no epic.

**8.7.6** The method `runs.bundle` ([METHODS]) MUST write the bundle of an epic and hand it to the
client as `<epic>.hmzepic`.

### 8.8. Manifest

**8.8.1** The manifest MUST state the version of hmz, when the bundle was made, the version of
Python, the operating system and architecture, and the epic name.

**8.8.2** The manifest MUST state the epic's flow, task, beginning, end, ending (`left unfinished`
where none) and whether it is resumable.

**8.8.3** The manifest MUST state the workspace the epic executed in and, where that workspace is a
git repository, the commit it is on when the bundle or backup is made.

**8.8.4** The manifest MUST state each agent role's agent, model, effort and account, each env as
given and as used, and the tree of flow calls.

**8.8.5** The manifest MUST state, for each session, its agent, backend, account, identifier, flow
call and log files, and MUST state of a session whose CLI keeps no log files that there are none to
hold.

**8.8.6** The manifest MUST state, for each backend the epic used, its command, the executable
found, its version and the SHA-256 hash of that executable, each empty where it cannot be found.

**8.8.7** The manifest MUST list every file the bundle holds and the credential classes that were
scrubbed (Section 8.9).

### 8.9. Credential scrubbing

**8.9.1** In every byte the daemon writes into a bundle or a backup, it MUST replace by the literal
text `[redacted]` each value of the following table:

| Class | Values |
| --- | --- |
| account variables | every value of eight or more characters that an account on this machine sets as an environment variable, except a value equal to the flow, or to a CLI, model, effort, account or agent name, that the epic records it executed with |
| vendor keys | keys in the formats vendors issue them: those prefixed `sk-`, `pk-`, `ghp_`, `gho_`, `ghu_`, `ghs_`, `ghr_`, `github_pat_`, `glpat-`, `xai-`, `xoxb-`, `xoxp-`, `hf_` and `AIza`; JSON Web Tokens; and bearer tokens |
| URLs | a user and password written into a URL, and the value of a URL query parameter whose name denotes a token, key, secret, signature, password or credential |
| named fields | the value of a JSON field or `name=value` pair whose name denotes a token, secret, API key, password or credential |

**8.9.2** The daemon MUST NOT scrub token counts, costs or model names.

### 8.10. Writing a bundle

**8.10.1** The daemon MUST write a bundle only to the path given: a file, or a directory into which
it is written as `<epic>.hmzepic`.

**8.10.2** The daemon MUST write a bundle whole or not at all, and MUST leave nothing behind where
writing fails.

**8.10.3** A bundle MUST be readable and writable by the user who exported it alone.

**8.10.4** Exporting one epic again to the same path MUST replace the earlier bundle.

### 8.11. Importing

**8.11.1** The method `runs.import` ([METHODS]) MUST import only a file whose name ends in
`.hmzepic`, that is a gzip-compressed tar archive, and that holds exactly one top-level directory
containing the epic's record and a manifest.

**8.11.2** The daemon MUST refuse a bundle holding anything but plain files and directories, a
member that would land outside the epic, an epic whose name is empty or starts with `.`, and an epic
that states no absolute workspace.

**8.11.3** The daemon MUST refuse to import an epic already present on this machine.

**8.11.4** The daemon MUST place an imported epic among the epics of the workspace it states it
executed in, whether or not that workspace exists on this machine.

**8.11.5** The daemon MUST place each session's logs where the session states it is kept; a session
that was kept in another machine's CLI home MUST be placed in the epic, and its record MUST be
rewritten to state so.

**8.11.6** An imported epic MUST record that it was imported, from which file or epic key, and the
commit its manifest states.

**8.11.7** The daemon MUST import whole or not at all, and MUST leave nothing behind where importing
fails.

**8.11.8** Where the daemon runs in WSL, a `path` given to `runs.import` that is a Windows path
(`C:\…`, `\\wsl$\…`, `\\wsl.localhost\…`) MUST be read as `wslpath -u` translates it.

## 9. Error Reports

Section 9 states the error reports hmz sends about itself. The report, crash report, halt report,
reporting destination, answer, sent list, never-sent list and halt time are defined in
Section 11 of [CONCEPTS]. Section 9.1 and Section 9.3 to Section 9.8 hold for a report sent by
any hmz process; Section 9.2 states where the daemon reports.

### 9.1. The answer

**9.1.1** The answer MUST be kept as the setting `enable_sentry` of the home, shared by every
workspace (Section 5.1 of [DAEMON-SETTINGS]); an absent setting MUST be read as unanswered.

**9.1.2** The effective answer of a process MUST be the kept answer; no environment variable
changes it.

**9.1.3** Reading the answer MUST NOT write any setting.

**9.1.4** A report MUST NOT be sent while the effective answer is no or unanswered.

### 9.2. Where reporting runs

**9.2.1** The daemon MUST NOT ask the user whether hmz reports errors.

**9.2.2** The daemon MUST start reporting when it starts, where its effective answer is yes.

**9.2.3** A reporter that cannot start, information that cannot be gathered, and a report that
cannot be sent MUST each leave the daemon and every epic behaving as they would without reporting.

### 9.3. What is reported

**9.3.1** A crash report MUST be sent for an error that ends an epic or `hmz exec`, and for an error
that nothing in hmz catches.

**9.3.2** A crash report MUST NOT be sent for an error of the same type raised at the same line of
the same file as one already reported by that process.

**9.3.3** Where the reporting process is told the events of an epic's agents, a halt report MUST be
sent once that epic has gone the halt time (300 seconds) with no such event, not counting time spent
waiting on the outworlder; at most one halt report MUST be sent per epic.

**9.3.4** A report other than a crash report or a halt report MUST NOT be sent: no report of a
logged message, no timing data, and no profiles.

### 9.4. What is sent

**9.4.1** A report MUST hold nothing beyond what the following list states, which every component of
hmz that shows it MUST show in these words: "the error and where in Humanize it occurred"; "which
flow was running, and what each agent was configured to run"; "which coding agents are installed,
and account names"; "which skills and flowverses are active, by name"; "that a run went five minutes
without any sign of progress"; "the version of Humanize, of Python, and the operating system and
architecture".

**9.4.2** A report MUST hold, by its kind and its sender, exactly the fields of the following table
that apply:

| Report | Fields |
| --- | --- |
| every report | the release of hmz that sent it |
| a crash report | the error's type; its message after Section 9.6; its stack, each frame named as Section 9.7 states; what hmz was doing, `a flow` or `hmz exec` |
| a halt report | the number of seconds the epic went without an event; what hmz was doing, `a flow` |
| a report from a process in which an epic is executing | the flows executing with their depth, caller and seconds executed; for each agent role, the flow, role, CLI, model, effort, account name, permission and skill names |
| a report from the terminal interface | the Python version; the operating system; the installed CLIs by name; each account by CLI, name and sign-in method; the skill names each CLI would load; each flowverse by name with whether it has been fetched |

### 9.5. What is never sent

**9.5.1** A report MUST NOT hold anything the following list names, which every component of hmz
that shows it MUST show in these words: "nothing you typed: no task, prompt, or command"; "no agent
output, and nothing from any transcript or session log"; "no files, directory names, or paths
outside Humanize itself"; "no keys, tokens, or account credentials -- not even environment variable
names".

**9.5.2** A report MUST NOT hold the command line of the reporting process.

**9.5.3** A report MUST NOT hold the values of any variable of any stack frame, nor source lines
around a frame.

**9.5.4** A report MUST NOT hold the host name, the user's identity, the network address, logs,
breadcrumbs, the list of installed modules, or the working directory.

**9.5.5** A report MUST NOT hold the content of any account, nor the names of the environment
variables an account sets.

### 9.6. Scrubbing

**9.6.1** Every string a report holds MUST be rewritten by the following mapping, each row applied:

| What the string holds | Replaced by |
| --- | --- |
| a home-directory path prefix under `/home/`, `/homes/` or `/Users/` | `~` |
| a user or password written into a URL | `…` |
| a word that starts with `sk`, `pk`, `ghp`, `gho`, `github_pat`, `xai`, `sk-ant` or `sk-proj`, followed by `-` or `_` and at least eight further letters, digits, `_` or `-` | `…` |
| the command line a failed command states of itself | `A command ` |

**9.6.2** Every string a report holds MUST be cut to 500 characters, followed by `…` where cut.

### 9.7. Stack frames

**9.7.1** A frame in hmz's own package or in a library installed beside it MUST be named by its path
relative to that installation root, with its line number.

**9.7.2** A frame in any other file MUST be named `<not Humanize>` with its line number, and MUST
NOT state its file, module or function.

### 9.8. Destination

**9.8.1** Reports MUST be sent to the reporting destination (Section 11.5 of [CONCEPTS])
alone, over the connection of Section 4.6 of [DAEMON-NETWORK], and a setting MUST NOT change the
destination.

**9.8.2** A report, or any part of one, MUST NOT be sent to any other destination.

## 10. Updates

Section 10 states the daemon's knowledge of the newest release of hmz. The running version, newest
release, release source, kept release, out of date and newer release are defined in Section 12 of
[CONCEPTS].

### 10.1. Fetching the newest release

**10.1.1** The daemon MUST fetch the newest release from the release source, and MUST NOT fetch it
where the setting `releases` is `false` or empty (Section 5.16 of [DAEMON-SETTINGS]).

**10.1.2** A fetch MUST send no data about the user, the machine or any workspace beyond what an
HTTP request to the release source requires (Section 4.3 of [DAEMON-NETWORK]).

**10.1.3** A fetch MUST give up after 10 seconds, and MUST treat a source that does not answer, or
answers with no valid version, as having no newest release.

**10.1.4** The kept release (Section 7.4 of [DAEMON-FILES]) MUST change by the following mapping of a
fetch's outcome:

| Fetch | Kept release |
| --- | --- |
| succeeded | replaced by what it fetched |
| failed | unchanged; no error is raised to any client |

**10.1.5** The daemon MUST fetch where the kept release is out of date, as it starts and every 24
hours while it runs (Section 3.7.1), and MUST NOT fetch more than once in 24 hours while the
previous fetch succeeded.

### 10.2. What the daemon tells its clients

**10.2.1** The daemon MUST answer, in the result of `session.hello` ([METHODS]), the newer release
where there is one and the empty string where there is none, so that every client showing that
daemon is told whether there is a newer release.

**10.2.2** The daemon MUST NOT install a release itself.

### 10.3. A running daemon and a new release

**10.3.1** A daemon MUST go on running the release it started under until it is `gone`, as Section
3.5 states: a new release MUST take effect for the epics of this machine only in a daemon started
after it was installed.

## 11. Security Considerations

This section states no requirement of its own. It names the properties stated elsewhere in this
document on which the security of a user's machine, credentials and work depends.

- Who can reach the daemon is the business of its socket, its listeners and pinned mutual TLS
  (Section 3.3 of [DAEMON-NETWORK] and Section 3.4 of [DAEMON-NETWORK]); a daemon listens beyond its
  socket only where `listen` or `hmz daemon serve` asks it to (Section 3.6.1).
- Every paired session is whole (Section 3.6.6): it can start, steer, stop and force epics, take
  over a role another client claims, close a host, read and write the settings, accounts, runtimes
  and flows of the daemon's machine, import a bundle from any path, make pairing codes and revoke
  other devices. Pairing a device is therefore equivalent to giving it the daemon's user's account
  on that machine. The name a client gives in `session.hello` is taken as given and is not verified
  (Section 3.4.4).
- A paired session reads and writes the files of every env of every epic its daemon holds, and works
  their git repositories, as the daemon's user (Section 7.14). A terminal is a shell on the env
  machine; a session over an untrusted carrier opens one, or types into one, only where
  `envs.paired_terminals` is on (Section 7.14.10). Every change a client makes to an env is written
  in the epic's history with the client's name; what a terminal is told and prints never is (Section
  7.14.9).
- A client finding a daemon of another protocol starts no daemon beside it (Section 3.5.5), and
  installing another release stops no daemon and no epic (Section 3.5.2).
- A `stdio:ssh` route never asks for a password or the acceptance of a host key (Section 4.3.6).
  Reaching an SSH daemon can install hmz, and uv, on the remote machine, installs none where none is
  there before the user says to, and does not replace an hmz there whose daemon holds running epics
  (Section 4.4.2 and Section 4.4.7). A client pins a remote daemon's id and fails a daemon that
  answers with another (Section 4.3.3).
- An EasyTier network is derived from a secret of at least 16 bytes that does not leave the machine
  it is set on and is not passed on any command line; EasyTier runs without root and without a
  virtual network device, and the binary is checked against a pinned SHA-256 unless the setting
  `easytier_core` names another (Section 4.6). Whoever holds the secret reaches the daemon's
  port over the network, but is still held to mutual TLS and pairing there (Section 4.6.3).
- `hmz daemon install` makes the daemon run at login and keeps it running, with every listener
  `listen` names, until `hmz daemon uninstall` (Section 3.6.7).
- An account's credentials cross to another machine only for a native harness, where its
  variables travel as the turn's environment and its credential files sit in a directory only that
  machine's user can enter for the turn alone; for a harness carried on another machine nothing of
  the account is sent, and commands an agent runs on an env machine never receive the account's
  variables (Section 6.7.1).
- A session that cannot be fenced where its harness runs is refused with `HarnessSandboxed` rather
  than run without a fence (Section 6.3.2 and Section 6.7.4).
- What the daemon starts on other machines carries labels naming the user, host and owning process,
  and the daemon removes as leftovers only what names this user and this host; mirrors of a harness
  carried on another machine remain in that machine's cache between turns (Section 6.8.1, Section
  7.8.1.9 and Section 7.13).
- The daemon never reads or prints what an ssh identity file holds (Section 7.7.4).
- A backup and a bundle hold the epic's records, profiles, traces and every session log, with the
  credentials of Section 8.9 replaced by `[redacted]`, and a bundle is readable and writable by the
  exporting user alone (Section 8.5.1, Section 8.7 and Section 8.10.3).
- A backup target is reached only with this machine's own git and the credentials git already uses,
  without prompting, and a credential in a target's URL is removed from what is recorded and
  answered (Section 8.5.6, Section 8.5.11 and Section 8.6.6).
- An import refuses a bundle holding anything but plain files and directories or a member that would
  land outside the epic, and a download refuses a malformed epic key (Section 8.11.2 and Section
  8.6.5).
- No error report is sent unless the effective answer is yes, and reports go to the one reporting
  destination that no setting changes (Section 9.1.4 and Section 9.8).
- A report never holds what the user typed, agent output, transcripts, files or paths outside
  Humanize, credentials, environment variable names, the command line, frame variables, the host
  name or the user's identity, and its strings are scrubbed and cut (Section 9.5 and Section 9.6).
- Fetching the newest release sends no data about the user, is turned off by the setting
  `releases`, and the daemon installs no release (Section 10.1 and Section 10.2.2).

## 12. References

### 12.1. Normative References

- **[RFC2119]** Bradner, S., "Key words for use in RFCs to Indicate Requirement Levels", BCP 14, RFC
  2119, March 1997, <https://www.rfc-editor.org/info/rfc2119>.
- **[RFC8174]** Leiba, B., "Ambiguity of Uppercase vs Lowercase in RFC 2119 Key Words", BCP 14, RFC
  8174, May 2017, <https://www.rfc-editor.org/info/rfc8174>.
- **[CONCEPTS]** "The Humanize Protocol: Concepts", [`../concepts.md`](../concepts.md).
- **[RPC]** "The Humanize Protocol: Daemon RPC", [`rpc.md`](rpc.md).
- **[METHODS]** "The Humanize Protocol: Daemon Methods", [`methods.md`](methods.md).
- **[OPENRPC]** "The Humanize Protocol: OpenRPC Document", [`openrpc.json`](openrpc.json).
- **[DAEMON-AGENTS]** "The Humanize Protocol: Agents", [`agents.md`](agents.md).
- **[DAEMON-SETTINGS]** "The Humanize Protocol: Settings", [`settings.md`](settings.md).
- **[DAEMON-ENVIRONMENT]** "The Humanize Protocol: Daemon Environment",
  [`environment.md`](environment.md).
- **[DAEMON-FILES]** "The Humanize Protocol: Daemon Files", [`files.md`](files.md).
- **[DAEMON-NETWORK]** "The Humanize Protocol: Daemon Network", [`network.md`](network.md).
- **[DAEMON-PROCESSES]** "The Humanize Protocol: Daemon Processes", [`processes.md`](processes.md).
- **[COGANCHOR]** "The Humanize Protocol: coganchor",
  [`../coganchor/coganchor.md`](../coganchor/coganchor.md).
- **[RELAY]** "The Humanize Protocol: Relay", [`../relay/relay.md`](../relay/relay.md).
- **[FLOW]** "The Humanize Protocol: The Flow API", [`../flow/flows.md`](../flow/flows.md).
