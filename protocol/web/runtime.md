# The Humanize Protocol: Web Runtime

## Abstract

This document specifies what the web interface of hmz observes and leaves on the machine it runs
on: the environment variables the server `hmz web` reads and sets, the keys of the daemon's
settings file it reads, the files it reads and writes, the socket it listens on, the connections
the server and the page open, and the programs the server starts.

## Status of This Document

This document is one of the documents of the Humanize Protocol, which README lists. It is
normative. It is cited by the tag [WEB-RUNTIME].

## Table of Contents

- [1. Introduction](#1-introduction)
- [2. Terminology](#2-terminology)
- [3. Environment Variables](#3-environment-variables)
  - [3.1. Reading](#31-reading)
  - [3.2. The variables the server reads](#32-the-variables-the-server-reads)
  - [3.3. What each variable does](#33-what-each-variable-does)
  - [3.4. The variables the server sets](#34-the-variables-the-server-sets)
- [4. Settings](#4-settings)
- [5. Files](#5-files)
  - [5.1. Location](#51-location)
  - [5.2. The entries](#52-the-entries)
  - [5.3. The web port](#53-the-web-port)
  - [5.4. The forwarding page](#54-the-forwarding-page)
  - [5.5. The machine directory](#55-the-machine-directory)
  - [5.6. Secrets](#56-secrets)
  - [5.7. Files of an earlier release](#57-files-of-an-earlier-release)
  - [5.8. ssh connection sharing](#58-ssh-connection-sharing)
- [6. Network](#6-network)
  - [6.1. The listener](#61-the-listener)
  - [6.2. The destinations](#62-the-destinations)
  - [6.3. The daemon of this machine](#63-the-daemon-of-this-machine)
  - [6.4. Remote daemons](#64-remote-daemons)
  - [6.5. STUN and TURN](#65-stun-and-turn)
  - [6.6. TCP](#66-tcp)
  - [6.7. Peer to peer](#67-peer-to-peer)
  - [6.8. ssh](#68-ssh)
  - [6.9. What the wire shows](#69-what-the-wire-shows)
- [7. Processes](#7-processes)
  - [7.1. The programs](#71-the-programs)
  - [7.2. Rules common to every program](#72-rules-common-to-every-program)
  - [7.3. The daemon](#73-the-daemon)
  - [7.4. The browser](#74-the-browser)
  - [7.5. `ssh` and `wsl` routes](#75-ssh-and-wsl-routes)
  - [7.6. Programs of other routes](#76-programs-of-other-routes)
  - [7.7. hmz on the machine of an `ssh` route](#77-hmz-on-the-machine-of-an-ssh-route)
- [8. Security Considerations](#8-security-considerations)
- [9. References](#9-references)
  - [9.1. Normative References](#91-normative-references)

## 1. Introduction

This document specifies the runtime behaviour of the web interface: of the server `hmz web`, one
process on this machine, and of the page it serves, as far as the page opens connections of its
own.

Out of scope:

- The page, what it draws and what the user does on it, and the paths the server serves: [WEB].
- The texts the page shows: [WEB-TEXTS].
- The daemon's carrier, its lines and its methods, which `/rpc` and `/dial` carry: [RPC] and
  [METHODS].
- The daemon's settings file, its format and its lock: [DAEMON-SETTINGS].
- What a daemon does on its machine, the one the server starts among them: [DAEMON].

The key words "MUST", "MUST NOT" and "MAY" in this document are to be interpreted as described in
BCP 14 [RFC2119] [RFC8174] when, and only when, they appear in all capitals, as shown here.

The conventions for numbering and citation are those of README.

## 2. Terminology

**2.1** Every term [CONCEPTS] defines carries the meaning given there.

**2.2** The **server** is one process of `hmz web` on this machine. The **page** is the page the
server serves ([WEB]), running in a browser of this machine.

**2.3** `<config>`, `<data>`, `<state>` and `<cache>` are the four directories of the home of hmz
on this machine, located as Section 5.1 states.

**2.4** The **temporary directory** (`<tmp>`) is the first of the directories `TMPDIR`, `TEMP` and
`TMP` name that exists and that the server can write in, else the first of `/tmp`, `/var/tmp` and
`/usr/tmp` that is one. The **machine directory** (`<mdir>`) is `hmz` in the directory
`XDG_RUNTIME_DIR` names where that is an absolute path naming a directory owned by the user, and
`<tmp>/hmz-<uid>` otherwise, `<uid>` being the numeric user identifier of the server.

**2.5** A variable is **set** where it is in the server's environment with a value that is not the
empty string, and **unset** otherwise. A **switch value** is a value compared after its surrounding
white space is removed and its letters are lower-cased.

**2.6** `<random>` names a string the server chooses so that the path does not exist when it is
created; its length and alphabet are not specified.

## 3. Environment Variables

### 3.1. Reading

**3.1.1** The server MUST treat a variable set to the empty string as unset, unless Section 3.3
says otherwise.

### 3.2. The variables the server reads

**3.2.1** The server MUST read exactly the variables of the following table, each as the clause the
last column names states:

| Variable | Type and grammar | Default | Effect | Clause |
| --- | --- | --- | --- | --- |
| `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_STATE_HOME`, `XDG_CACHE_HOME` | an absolute path | `~/.config`, `~/.local/share`, `~/.local/state`, `~/.cache` | where the home is | 3.3.1 |
| `TMPDIR`, `TEMP`, `TMP` | a path | `/tmp`, `/var/tmp`, `/usr/tmp` | where the machine directory is | 3.3.2 |
| `HOME` | a path | the user's home of the password database | the user's home | 3.3.3 |
| `PATH` | a list of directories | `/bin:/usr/bin` | where programs are found | 3.3.4 |
| `DISPLAY`, `WAYLAND_DISPLAY` | text | unset | whether the server opens a browser | 3.3.5 |
| `XDG_RUNTIME_DIR` | an absolute path | `<tmp>` | where the machine directory and ssh control sockets are | 3.3.7 |

### 3.3. What each variable does

**3.3.1** `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_STATE_HOME` and `XDG_CACHE_HOME` MUST locate the
home as Section 5.1.1 states; a value that is not an absolute path MUST be treated as unset.

**3.3.2** The first of `TMPDIR`, `TEMP` and `TMP` that names a directory the user can write in,
else the first of `/tmp`, `/var/tmp` and `/usr/tmp` that is one, MUST be `<tmp>` (Section 2.4).

**3.3.3** `HOME` MUST name the user's home directory; where it is unset, the server MUST take the
home the system's password database gives.

**3.3.4** `PATH` MUST be searched for every program the server starts by name (Section 7.1).

**3.3.5** The server MUST open a browser (Section 7.4) only on a Mac, or where `DISPLAY` or
`WAYLAND_DISPLAY` is set.

**3.3.6** The server MUST NOT read a variable of hmz's own: what the user sets for it is a key of
the settings file (Section 4).

**3.3.7** `XDG_RUNTIME_DIR` MUST locate the machine directory as Section 2.4 states, and the
directory of ssh control sockets as Section 5.8.2 states.

### 3.4. The variables the server sets

**3.4.1** The server MUST set exactly the variables of the following table, each on the programs
the second column names, and MUST pass every program it starts the server's own environment
otherwise:

| Variable | Set on | Value | Clause |
| --- | --- | --- | --- |
| `TMPDIR` | the daemon the server starts | the server's `<tmp>` | 7.3.1 |
| `UV_NO_MODIFY_PATH` | the install of hmz on the machine of an `ssh` route | `1` | 7.7.2 |

## 4. Settings

**4.1** The server MUST read, of the daemon's settings file of this machine (Section 4.5 of
[DAEMON-FILES]), the keys `ssh_reuse` and `ice_servers` (Section 4.4 and Section 6.5), and no other
key; it MUST NOT read `name`, since the page names itself to a daemon with an empty name and the
daemon names it ([DAEMON]).

**4.2** The server MUST read the settings file afresh for each `/dial`, and MUST NOT write the
settings file.

**4.3** The page MUST read and write the settings of a daemon only through that daemon's methods
([METHODS]), and MUST keep its own settings and the remote daemons, their secrets among them, in
the browser alone (Section 3.11.3.5 and Section 3.13.1 of [WEB]).

**4.4** `ssh_reuse` (Section 5.22 of [DAEMON-SETTINGS]) set to `false` MUST stop the server from
sharing one ssh connection between the `ssh` commands it runs to one destination (Section 5.8).

## 5. Files

### 5.1. Location

**5.1.1** `<config>`, `<data>`, `<state>` and `<cache>` MUST be `hmz` in the directory that
`XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_STATE_HOME` and `XDG_CACHE_HOME` respectively name where it
is an absolute path, and in `$HOME/.config`, `$HOME/.local/share`, `$HOME/.local/state` and
`$HOME/.cache` respectively otherwise.

**5.1.2** The server MUST NOT create any of `<config>`, `<data>`, `<state>` and `<cache>` before it
first writes a file under it, MUST create every missing directory on the path of a file it writes
there, and MUST NOT remove any of the four.

### 5.2. The entries

**5.2.1** The server MUST create, write or read exactly the entries of the following table, and no
other file outside the browser:

| Path | Created by | Mode | Format | Written | Removed | Clause |
| --- | --- | --- | --- | --- | --- | --- |
| `<state>/web-port` | the server | umask mode | decimal digits, no line feed | where the port listened on changes, by atomic replacement | never by hmz | 5.3 |
| `<mdir>` | the first process of hmz to need an entry in it | `0700` | directory | once | never by hmz | 5.5 |
| `<mdir>/web-<port>.html` | the server | `0600` | HTML redirect | the server starts serving | the server stops serving | 5.4 |
| `<mdir>/daemon.sock` | the daemon | `0600` | Unix-domain stream socket, connected to | never by the server | never by the server | 6.3 |
| `<mdir>/daemon.json` | the daemon | -- | read, its content not specified by this protocol | never by the server | never by the server | 6.3 |
| `<mdir>/daemon.log` | the server where it starts the daemon | umask mode | the daemon's standard output and standard error, appended | while that daemon runs | never by hmz | 7.3 |
| `<sdir>/hmz-ssh-<uid>/` | the first `ssh` sharing a connection | `0700` | control sockets | each connection | never by hmz | 5.8 |

**5.2.2** Atomic replacement, umask mode and the residue of a killed writer carry the meanings of
[CONCEPTS]; a reader of a file the server writes by atomic replacement MUST observe either the
whole previous content or the whole new content.

### 5.3. The web port

**5.3.1** `<state>/web-port` MUST hold the port the last server of this home listened on, as
decimal digits without a line feed, written by atomic replacement only where that port changes.

**5.3.2** The server MUST read a `<state>/web-port` that does not hold a port from 1 to 65535 as no
port; the user MAY delete it at any time.

### 5.4. The forwarding page

**5.4.1** `<mdir>/web-<port>.html`, `<port>` being the port the server listens on, MUST be an HTML
page that redirects to the address of the server (Section 4.2.4 of [WEB]), its key included, made
with mode `0600` and refused where it exists already; the server MUST remove it when it stops
serving, and MUST write it only where it opens a browser (Section 7.4).

### 5.5. The machine directory

**5.5.1** The server MUST create `<mdir>` with mode `0700` where it does not exist, the first time
it needs an entry in it.

**5.5.2** The server MUST refuse to use `<mdir>` where it is not a directory, is not owned by the
user, or is writable by its group or by others, and MUST report that refusal as `<mdir> is not a
directory only this user can write; remove it`.

**5.5.3** The server MUST NOT remove `<mdir>`, and MUST create again an entry of it that is missing
where it next needs it.

### 5.6. Secrets

**5.6.1** The server MUST hold the secret the page sends for a `/dial` (Section 4.8.3 of [WEB]) in
its memory alone, for as long as that `/dial` is open, and MUST NOT write it to a file, a log, a
standard stream or an argument vector.

### 5.7. Files of an earlier release

**5.7.1** The server MUST NOT read or write `<data>/identity/`, `devices.yaml` or
`<cache>/easytier/`, and MUST leave every such file an earlier release wrote as it is.

### 5.8. ssh connection sharing

**5.8.1** Unless the setting `ssh_reuse` turns sharing off (Section 4.4), every `ssh` the server runs
for one destination and one set of options MUST share one master connection, kept for 120 seconds
after its last use, whose control socket is in `<sdir>/hmz-ssh-<uid>/`, with mode `0700`,
named `%C` or `%C-<8 hexadecimal digits>`.

**5.8.2** `<sdir>` MUST be `${XDG_RUNTIME_DIR:-<tmp>}` where the path
`<sdir>/hmz-ssh-<uid>/%C-<8 hexadecimal digits>.<16 hexadecimal digits>` is at most 103 bytes
long, and `/tmp` otherwise where `/tmp` is writable.

**5.8.3** The server MUST NOT create that directory where sharing is off, MUST NOT remove it, and
MUST run `ssh` without sharing where it is not a directory owned by the user that no other user is
permitted to read, write or enter.

## 6. Network

### 6.1. The listener

**6.1.1** The server MUST listen on exactly one listener: TCP on `127.0.0.1` and, where this
machine has IPv6, on `::1`, on one port, speaking HTTP/1.1 and WebSocket [RFC6455] without TLS, for
as long as it runs, as Section 4.3 and Section 4.4 of [WEB] state.

**6.1.2** The port MUST be the port the server is asked to listen on; where none is asked, the port
`<state>/web-port` keeps (Section 5.3), and where none is kept, or the one kept cannot be listened
on, any port free on both addresses.

**6.1.3** The server MUST serve exactly the paths Section 4.5 to Section 4.8 of [WEB] list.

### 6.2. The destinations

**6.2.1** The server and the page MUST connect to exactly the destinations of the following table,
each under the conditions of the clause the last column names:

| # | Destination | Opened by | Protocol | Trigger | Data sent | Clause |
| --- | --- | --- | --- | --- | --- | --- |
| W1 | `<mdir>/daemon.sock` | the server | Unix-domain stream | each `/rpc` | lines of NDJSON ([RPC]) | 6.3 |
| W2 | `tcp://{host}:{port}` of a route | the server | TCP | a `/dial` of that route | TLS 1.3 with the daemon's secret as external PSK | 6.6 |
| W9 | the host of an `ssh` route | `ssh` the server starts | ssh | a `/dial` of that route | ssh's | 6.8 |
| W10 | `https://astral.sh/uv/0.12.24/install.sh`, and what it and `uv` download, from the machine of an `ssh` route | that machine | HTTPS | installing hmz there, once the user said yes | the requests alone | 7.7 |
| W11 | every signalling provider of every medium of [RPC]: MQTT brokers, BitTorrent Mainline DHT nodes, IPFS delegated routing, WebTorrent trackers and Nostr relays | the server | MQTT over TLS, KRPC over UDP, HTTPS, WebSocket over TLS | a `/dial` of a `p2p` route | the room of the hour and the sealed offer | 6.7 |
| W12 | the STUN servers of [RPC] and of the setting `ice_servers` | the server | STUN, TURN [RFC8445] | a `/dial` of a `p2p` route | ICE's requests | 6.5 |
| W13 | the daemon's ICE candidates | the server | WebRTC data channel [RFC8831] | a `/dial` of a `p2p` route | TLS 1.3 with the daemon's secret as external PSK, inside the data channel | 6.7 |

**6.2.2** The page MUST open no connection but to the server's own origin. The server MUST open no
connection but those of W1, W2 and W11 to W13, and those the programs of Section 7.1 open.

### 6.3. The daemon of this machine

**6.3.1** The server MUST reach the daemon of this machine over `<mdir>/daemon.sock`, starting it
where none runs (Section 7.3), before it listens, and for each `/rpc`.

**6.3.2** Where the full path of the socket exceeds 103 bytes, the server MUST still connect to it,
through a link in a directory of its own under `/tmp`.

**6.3.3** The server MUST read a daemon as present only where `<mdir>/daemon.json` names a running
process and the socket accepts a connection within 1 second, and MUST NOT read one as present on
the strength of the socket file alone.

### 6.4. Remote daemons

**6.4.1** The page MUST open a route to a remote daemon where the page first asks that daemon
anything or the user asks to connect to it, trying every route it keeps for that daemon in their
order, starting each 250 milliseconds after the one before it, and keeping the first whose session
answers `session.hello` ([RPC]).

**6.4.2** The page MUST give up on a route that has not answered within 30 seconds, the time the
user takes to answer whether to install hmz, and the time hmz takes to install, not counted.

**6.4.3** The page MUST NOT ask `/dial` for an untrusted route of a daemon it keeps no secret for,
and MUST send that secret as the first message of the `/dial` of every untrusted route (Section
4.8.3 of [WEB]).

**6.4.4** `tcp://{host}:{port}` MUST be a TCP connection to that host and port (Section 6.6), and
`p2p` the data channel of Section 6.7; `wsl` MUST be refused off Windows, and `p2p` where the
`p2p` extra of hmz is not installed, saying that the route cannot be reached from here.

**6.4.5** A connection to a remote daemon that drops MUST be tried again after 1 second, the wait
doubling after each further failure up to 60 seconds, and starting again at 1 second once a
connection is up.

**6.4.6** Which route opens through which carrier MUST be as Section 3.13.19 of [WEB] states: the
server opens, through `/dial`, every route but `unix:`; Local is reached through `/rpc`.

### 6.5. STUN and TURN

**6.5.1** The server MUST use, for a `p2p` route, the built-in STUN servers of [RPC] and the
servers of the setting `ice_servers` of this machine (Section 5.9 of [DAEMON-SETTINGS]), and no
other.

**6.5.2** The page MUST connect to no STUN or TURN server and MUST open no WebRTC connection.

### 6.6. TCP

**6.6.1** The bytes of a `tcp` route between the server and the daemon MUST be TLS 1.3 with the
daemon's secret as external PSK ([RPC]).

### 6.7. Peer to peer

**6.7.1** The server, opening a `p2p` route, MUST ask every signalling medium of [RPC] in parallel
for the rooms the daemon's secret gives for the current hour, with its offer sealed by that
secret's signalling key, and MUST keep the first answer whose data channel opens, cancelling every
other.

**6.7.2** The route MUST be the WebRTC data channel `hmz` so opened, ordered and reliable, its
messages each at most 16 384 bytes, and the bytes over it MUST be TLS 1.3 with the daemon's secret
as external PSK ([RPC]).

**6.7.3** Closing a `p2p` route MUST close its WebRTC connection, as Section 4.8.6 of [WEB] states.

### 6.8. ssh

**6.8.1** The server MUST reach another machine by ssh only with the system `ssh` program, the
user's own keys and the user's ssh configuration (Section 7.5).

**6.8.2** An `ssh` opening an `ssh` route, probing a host or installing hmz there MUST run in
batch mode, asking for no password and accepting no unknown host key; one that would need either
MUST fail with what `ssh` said.

**6.8.3** Over an `ssh` route, the connection to the daemon MUST be the standard streams of
`hmz daemon connect --stdio` run there; the daemon there MUST NOT be reached over any other socket.

**6.8.4** Nothing MUST be installed on the machine of any route but an `ssh` route the user said
yes to (Section 7.7).

### 6.9. What the wire shows

**6.9.1** The server MUST speak plain HTTP/1.1 on loopback; its key travels in the query of the
address it prints and in the cookie `hmz-<port>` (Section 4.4 of [WEB]).

**6.9.2** Over `/rpc` and `/dial`, the binary messages MUST carry the lines of NDJSON of a session
([RPC]) and nothing else, and the first message of the `/dial` of an untrusted route the text of
Section 4.8.3 of [WEB].

**6.9.3** Over `tcp://` and `p2p` routes, the bytes between the server and a daemon MUST be TLS 1.3
with the daemon's secret as external PSK, `psk_dhe_ke`, which authenticates both ends; over `p2p`
that TLS MUST be inside one WebRTC data channel [RFC8831] over DTLS, and the signalling providers
see the room and the sealed offer and answer alone.

**6.9.5** Over `wsl` the bytes MUST NOT leave the machine; over `ssh` they are inside ssh's own
encryption.

## 7. Processes

### 7.1. The programs

**7.1.1** The server MUST start exactly the programs of the following table, each under the
conditions of the clause the last column names:

| # | Program | Machine | Trigger | Clause |
| --- | --- | --- | --- | --- |
| WP1 | `<python>` running the daemon | this machine | the server needs the daemon of this machine and none runs | 7.3 |
| WP2 | the browser Python's `webbrowser` module chooses | this machine | the server starting, unless told not to open a browser, on a Mac or with a display | 7.4 |
| WP3 | `ssh` | this machine | a `/dial` of an `ssh` route | 7.5 |
| WP4 | `/bin/sh` → login shell → `hmz daemon connect --stdio` | the machine of an `ssh` or a `wsl` route | a `/dial` of that route | 7.5 |
| WP5 | `wsl.exe` | Windows | a `/dial` of a `wsl` route | 7.5 |
| WP7 | `/bin/sh` scripts, `curl` or `wget`, `uv` | the machine of an `ssh` route | probing that machine and installing hmz there | 7.7 |

### 7.2. Rules common to every program

**7.2.1** The server MUST start every program with an argument vector, without a shell between,
except where this document names `/bin/sh` or a login shell as the program.

**7.2.2** A secret MUST NOT appear in any argument vector the server builds: the key MUST NOT be
on the browser's command line (Section 7.4), and the secret of a daemon MUST NOT be on any
(Section 5.6).

**7.2.3** A program the server started for a `/dial` -- `ssh`, `wsl.exe` -- MUST be
stopped once that WebSocket has closed and no other `/dial` of the same route is open, as Section
4.8.6 of [WEB] states; the epics on that machine MUST keep going.

### 7.3. The daemon

**7.3.1** The server, needing the daemon of this machine and finding none (Section 6.3.3), MUST
start one as `<python>` running hmz, in a new session with no controlling terminal, its standard
input `/dev/null`, its standard output and standard error appended to `<mdir>/daemon.log`, and its
environment the server's with `TMPDIR` set to the server's `<tmp>`; the server MUST wait at most
10 seconds for it to come up.

**7.3.2** Two processes starting the daemon of this machine concurrently MUST end with one daemon: there
is at most one daemon per machine, user and temporary directory ([DAEMON]).

**7.3.3** Where the daemon that runs is of an older release, which refuses the server, the server
MUST NOT start another beside it, and MUST NOT listen.

**7.3.4** The server MUST hold no epic in its own process, and stopping the server MUST NOT stop
the daemon it started.

### 7.4. The browser

**7.4.1** Unless told not to open a browser, and only on a Mac or where `DISPLAY` or
`WAYLAND_DISPLAY` is set, the server MUST open the browser Python's `webbrowser` module chooses on
the file `<mdir>/web-<port>.html` (Section 5.4), which forwards the browser to the address; the key
MUST NOT be on the browser's command line.

**7.4.2** The browser MUST be opened only once the server listens, and opening it MUST NOT hold the
server from answering.

### 7.5. `ssh` and `wsl` routes

**7.5.1** For an `ssh` route, the server MUST run `ssh`, the system's, as:

```text
ssh <route options>… -T -o BatchMode=no -o ServerAliveInterval=30 [<sharing>] [-p <port>] [<user>@]<host> 'exec …'
```

where `<route options>` are, first, `-o BatchMode=yes -o ConnectTimeout=30`, then the route's
identity file, proxy jump and options as `-o IdentityFile=…`, `-o ProxyJump=…` and `-o
<Keyword>=<value>` in the order given; `ssh` keeping the first value it is given for each option,
batch mode holds. `<sharing>` MUST be `-o ControlMaster=auto -o ControlPersist=120 -o
ControlPath=<sdir>/hmz-ssh-<uid>/%C[-<8 hex digits>]`, the suffix a digest of the route's own
options, unless sharing is off (Section 5.8).

**7.5.2** For probing the machine of an `ssh` route and installing hmz there (Section 7.7),
`ssh` MUST be run as Section 7.5.1 states, but with `-o ConnectTimeout=20` in place of `-o
ConnectTimeout=30`.

**7.5.3** For a `wsl[:<distro>]` route, the server on Windows MUST run `wsl.exe [-d <distro>]
--exec`, followed by the command of Section 7.5.4.

**7.5.4** The command run on the machine of the route -- the one remote command of the `ssh` of
Section 7.5.1, and the words after `--exec` of Section 7.5.3 -- MUST be:

```text
/bin/sh -c 'exec "${SHELL:-/bin/sh}" -lc <q>'
```

where `<q>` runs `/bin/sh -c`, which puts `$HOME/.local/bin` in front of `PATH` and then runs `exec
hmz daemon connect --stdio`, what the login shell's profile prints sent to standard error; the
server MUST read the carrier from after the line `{"hmz":"stdio/1"}` it writes ([RPC]).

**7.5.5** A destination starting with `-`, or holding a space, a tab, a line feed, a carriage
return or a NUL, MUST NOT be passed to `ssh`, and the `/dial` of its route MUST be refused, saying
that the route cannot be reached from here.

**7.5.6** The server MUST NOT read or print an identity file, and MUST answer no prompt of `ssh`.

### 7.6. Programs of other routes

**7.6.1** The server MUST start no program to open a `tcp` or a `p2p` route.

### 7.7. hmz on the machine of an `ssh` route

**7.7.1** Before an `ssh` route is opened, the server MUST probe its machine: a `/bin/sh`
script run over the `ssh` of Section 7.5.2, with `$HOME/.local/bin` and `$HOME/.cargo/bin` in front
of `PATH`, that prints the version `hmz --version` says, whether `hmz daemon connect --help`
succeeds, and whether the process `daemon.json` names runs, `daemon.json` looked for in `hmz` under
`$XDG_RUNTIME_DIR` where that is an absolute path, then in `hmz-<uid>` and in `humanize-<uid>` under
each of `$TMPDIR`, `$TEMP`, `$TMP`, the Darwin user temporary directory, `/tmp` and `/var/tmp`; a probe that has not ended
within 60 seconds MUST be read as failed.

**7.7.2** What the server runs there MUST follow from the probe by the following table, `<wanted>`
being `hmz==<version>` of the server's release, or `hmz` for a development build:

| The probe finds | The server's release | The daemon there | The user's answer to `hmz is not installed on <name>. Install it?` | The server runs |
| --- | --- | --- | --- | --- |
| `hmz` of the server's release | any | any | not asked | nothing more |
| `hmz` of another release | a development build | any | not asked | nothing more |
| `hmz` of another release | a release | running, or the probe cannot tell | not asked | nothing more |
| `hmz` of another release | a release | not running | not asked | the install script |
| no `hmz` | any | -- | yes | the install script |
| no `hmz` | any | -- | no | nothing; the route fails |

The install script MUST be the following, run with an end after 900 seconds:

```sh
export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"; export UV_NO_MODIFY_PATH=1;
if ! command -v uv >/dev/null 2>&1; then
  if command -v curl >/dev/null 2>&1; then curl -LsSf https://astral.sh/uv/0.12.24/install.sh | sh
  else wget -qO- https://astral.sh/uv/0.12.24/install.sh | sh; fi
fi
uv tool install --force --python '>=3.13' '<wanted>'
```

and, where `hmz daemon connect` is then not there, `uv tool uninstall hmz`.

**7.7.3** The question of Section 7.7.2 is the page's (Section 3.13.22 of [WEB]); the server MUST
hold the `/dial` unanswered until the page answers, and MUST remember no answer (Section 4.8.8 of
[WEB]).

**7.7.4** The server MUST change no shell profile on that machine, and MUST install nothing on the
machine of any other route.

## 8. Security Considerations

This section states no requirement of its own.

- **The key.** The key is in the forwarding page, readable only by the user, never on a command
  line (Section 5.4 and Section 7.4), and travels in plain HTTP on loopback alone (Section 6.9.1).
- **Secrets.** The page keeps the secrets of the remote daemons in the browser's storage for the
  server's origin (Section 4.3); whoever can read that storage can reach those daemons. The server
  holds a secret only in memory, for the `/dial` it came with (Section 5.6), and a secret never
  travels in a URL (Section 6.9.2).
- **Peer to peer.** A `p2p` route hands its sealed offers to public signalling providers, which see
  the room of the hour and when it is opened, and nothing of the TLS it carries (Section 6.9.3).
- **Programs named by a variable.** `PATH` chooses what the server runs (Section 3.3.4); whoever
  sets it chooses what runs.
- **Installing hmz.** hmz is installed only on the machine of an `ssh` route the user said yes
  to, from PyPI through `uv` (Section 7.7); `ssh` never asks for a password or a host key (Section
  6.8.2).

## 9. References

### 9.1. Normative References

- **[RFC2119]** Bradner, S., "Key words for use in RFCs to Indicate Requirement Levels", BCP 14, RFC
  2119, March 1997, <https://www.rfc-editor.org/info/rfc2119>.
- **[RFC8174]** Leiba, B., "Ambiguity of Uppercase vs Lowercase in RFC 2119 Key Words", BCP 14, RFC
  8174, May 2017, <https://www.rfc-editor.org/info/rfc8174>.
- **[RFC6455]** Fette, I. and A. Melnikov, "The WebSocket Protocol", RFC 6455, December 2011,
  <https://www.rfc-editor.org/info/rfc6455>.
- **[RFC8445]** Keranen, A., Holmberg, C. and J. Rosenberg, "Interactive Connectivity Establishment
  (ICE): A Protocol for Network Address Translator (NAT) Traversal", RFC 8445, July 2018,
  <https://www.rfc-editor.org/info/rfc8445>.
- **[RFC8831]** Jesup, R., Loreto, S. and M. Tüxen, "WebRTC Data Channels", RFC 8831, January 2021,
  <https://www.rfc-editor.org/info/rfc8831>.
- **[CONCEPTS]** "The Humanize Protocol: Concepts", [`concepts.md`](../concepts.md).
- **[WEB]** "The Humanize Protocol: Web Interface", [`web.md`](web.md).
- **[WEB-TEXTS]** "The Humanize Protocol: Web Texts", [`texts.md`](texts.md).
- **[DAEMON]** "The Humanize Protocol: Daemon", [`daemon/daemon.md`](../daemon/daemon.md).
- **[RPC]** "The Humanize Protocol: RPC", [`daemon/rpc.md`](../daemon/rpc.md).
- **[METHODS]** "The Humanize Protocol: Methods", [`daemon/methods.md`](../daemon/methods.md).
- **[DAEMON-SETTINGS]** "The Humanize Protocol: Daemon Settings",
  [`daemon/settings.md`](../daemon/settings.md).
- **[DAEMON-FILES]** "The Humanize Protocol: Daemon Files", [`../daemon/files.md`](../daemon/files.md).
