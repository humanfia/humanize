# The Humanize Protocol: Command-Line Runtime

## Abstract

This document specifies the program `hmz` of [HMZ] as the operating system and the network observe
it while it runs a command: the environment variables it reads and sets, the keys of the settings
file it reads and writes, the files and directories it touches, how it reaches a daemon, the
destinations it connects to and the programs it starts.

## Status of This Document

This document is one of the documents of the Humanize Protocol, which the README of the protocol
lists. It is normative. It is cited by the tag [CLI-RUNTIME].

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
  - [3.7. Variables set on the programs it starts](#37-variables-set-on-the-programs-it-starts)
- [4. The Settings File](#4-the-settings-file)
- [5. Files](#5-files)
  - [5.1. The table](#51-the-table)
  - [5.2. The home](#52-the-home)
  - [5.3. The machine directory](#53-the-machine-directory)
  - [5.4. The device identity](#54-the-device-identity)
  - [5.5. EasyTier](#55-easytier)
  - [5.6. The kept release](#56-the-kept-release)
  - [5.7. Exported epics](#57-exported-epics)
- [6. Reaching a Daemon](#6-reaching-a-daemon)
  - [6.1. This machine's daemon](#61-this-machines-daemon)
  - [6.2. Daemons of other machines](#62-daemons-of-other-machines)
  - [6.3. `hmz daemon connect --stdio`](#63-hmz-daemon-connect---stdio)
- [7. Outbound Connections](#7-outbound-connections)
  - [7.1. The destinations](#71-the-destinations)
  - [7.2. Releases of hmz](#72-releases-of-hmz)
  - [7.3. Error reports](#73-error-reports)
  - [7.4. EasyTier](#74-easytier)
  - [7.5. Relays](#75-relays)
  - [7.6. ssh](#76-ssh)
- [8. Processes](#8-processes)
  - [8.1. The programs](#81-the-programs)
  - [8.2. Rules common to every program](#82-rules-common-to-every-program)
  - [8.3. The command a `stdio:` route runs](#83-the-command-a-stdio-route-runs)
  - [8.4. The service](#84-the-service)
  - [8.5. `easytier-core`](#85-easytier-core)
  - [8.6. Installers](#86-installers)
  - [8.7. Programs it never starts](#87-programs-it-never-starts)
- [9. Security Considerations](#9-security-considerations)
- [10. References](#10-references)
  - [10.1. Normative References](#101-normative-references)

## 1. Introduction

This document specifies what the program `hmz` reads, writes, connects to and starts while it runs a
command of [HMZ], as the processes on the machines it runs on observe it.

The following are out of scope of this document and are specified where cited:

- The command lines `hmz` takes, what each command writes to its standard streams and its exit
  statuses ([HMZ] and the page of each command).
- What a daemon does with what a command asks of it, the carriers and frames over which it is
  asked, and the files, connections and programs of the daemon itself ([RPC], [METHODS],
  [DAEMON-FILES], [DAEMON-NETWORK], [DAEMON-PROCESSES]).
- The keys and values of the settings file ([DAEMON-SETTINGS]).
- The terminal interface `hmz` opens with an empty command line once it has started, the server
  `hmz web` runs and the relay `hmz relay serve` runs, which the documents of those components
  state; this document states of `hmz` with an empty command line only what it does before the
  terminal interface starts.

The key words "MUST", "MUST NOT" and "MAY" in this document are to be interpreted as described in
BCP 14 [RFC2119] [RFC8174] when, and only when, they appear in all capitals, as shown here.

The conventions for numbering and citation are those of the README of the protocol, and every term
of the shared glossary is that of [CONCEPTS].

## 2. Terminology

**2.1** The **command line** is every process that runs the program `hmz` of [HMZ], from the moment
it reads its arguments, except the daemon `hmz daemon serve` runs in its own process, the server
`hmz web` runs, the relay `hmz relay serve` runs, the terminal interface once it has started, and
`hmz internal`.

**2.2** A variable is **set** and **unset**, and a value is a **switch value**, as Section 2.1 and
Section 15.2 of [CONCEPTS] define them.

**2.3** The **home** (`<config>`, `<data>`, `<state>`, `<cache>`), the **temporary directory**
(`<tmp>`), the **machine directory** (`<mdir>`) and **atomic replacement** carry the meanings of
Section 2 and Section 14 of [CONCEPTS].

**2.4** A **route**, a **trusted** route, the **device certificate**, the **daemon id** and **pinned
mutual TLS** carry the meanings of Section 16.1 of [CONCEPTS].

**2.5** **`<python>`** is the Python interpreter that runs hmz, as `sys.executable` names it. The
**login shell** of a user is `$SHELL`, `/bin/sh` where `SHELL` is unset. An **argv pattern** writes
fixed words verbatim and a variable word as `<name>`; `[ … ]` encloses words present only under the
condition the clause states.

**2.6** The **effective answer** whether error reports are sent, the **sent list** and the
**never-sent list** carry the meanings of Section 9 of [DAEMON].

## 3. Environment Variables

### 3.1. Reading

**3.1.1** A variable set to the empty string MUST be treated as unset unless Section 3 says
otherwise.

**3.1.2** Where Section 3 lists `on`, `off`, `true`, `false`, `yes`, `no`, `none`, `0` or `1` as
values, the command line MUST compare them as switch values.

**3.1.3** A variable Section 3 does not name MUST NOT change what the command line does, except
the variable `--env` of `hmz accounts` ([HMZ-ACCOUNTS]) or `--secret-env` of `hmz easytier`
([HMZ-EASYTIER]) names on its command line, and except a variable of a program the command line
starts, which that program reads on its own account.

### 3.2. The variables

**3.2.1** The command line MUST read exactly the variables of the following table, each as the
clause the last column names states:

| Variable | Read by | Type and grammar | Default | Effect | Clause |
| --- | --- | --- | --- | --- | --- |
| `HUMANIZE_SENTRY` | `hmz exec` | `on`, `1`, `true`, `yes`; `off`, `0`, `false`, `no` | the answer kept | overrides whether error reports are sent | 3.3.1 |
| `HUMANIZE_RELEASES` | `hmz update` | a URL holding `://`; a path; `off`, `0`, `no`, `none` or the empty string | `https://pypi.org/pypi/hmz/json` | where the newest release is learned | 3.3.2 |
| `HUMANIZE_NAME` | every command that reaches a daemon | text | the login name | the user's name as other interfaces show it | 3.3.3 |
| `HUMANIZE_SSH_REUSE` | a command opening a `stdio:ssh` route | `off`, `0`, `no`, `false` or the empty string | sharing on | turns off ssh connection sharing | 3.3.4 |
| `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_STATE_HOME`, `XDG_CACHE_HOME` | every command | an absolute path | `~/.config`, `~/.local/share`, `~/.local/state`, `~/.cache` | where the home is | 3.4.1 |
| `XDG_RUNTIME_DIR` | a command opening a `stdio:ssh` route | an absolute path | `<tmp>` | where ssh control sockets are | 3.4.2 |
| `TMPDIR`, `TEMP`, `TMP` | every command | a path | `/tmp`, `/var/tmp`, `/usr/tmp` | this machine's own directory | 3.4.3 |
| `HOME` | every command | a path | the user's home of the password database | the user's home | 3.4.4 |
| a harness's home variables | `hmz skills` | a path | `HOME` and the harness's own default | where the user's own harness home is | 3.4.5 |
| `NO_COLOR`, `FORCE_COLOR`, `TERM` | every command | text | unset | whether escapes are written | 3.5.1 |
| `TMUX`, `TERM_PROGRAM`, `LC_TERMINAL` | `hmz` with an empty command line | text | unset | the keyboard protocol of the terminal interface | 3.5.2 |
| `PATH` | every command | a list of directories | unset | where programs are found | 3.6.1 |

### 3.3. hmz's own variables

**3.3.1** `HUMANIZE_SENTRY` MUST decide the effective answer of `hmz exec` for that process alone:
`on`, `1`, `true` or `yes` MUST make it yes, `off`, `0`, `false` or `no` MUST make it no, and any
other value, or none, MUST leave it the answer `enable_sentry` keeps (Section 4.2); it MUST NOT
write any setting.

**3.3.2** `HUMANIZE_RELEASES` MUST name the URL, where it holds `://`, or else the file from which
`hmz update` learns the newest release; set to `off`, `0`, `no`, `none` or the empty string it MUST
make the release source one that cannot be asked (Section 7.2.3).

**3.3.3** `HUMANIZE_NAME` MUST name the user, in place of the login name, in the name by which the
other interfaces of an epic show what a command of this process did to it.

**3.3.4** `HUMANIZE_SSH_REUSE` set to `off`, `0`, `no`, `false` or the empty string MUST stop the
command line from sharing one ssh connection between the `ssh` commands it runs to one destination
(Section 8.3.4).

### 3.4. Directories

**3.4.1** `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_STATE_HOME` and `XDG_CACHE_HOME` MUST locate the
home as Section 5.2.1 states; a value that is not an absolute path MUST be treated as unset.

**3.4.2** `XDG_RUNTIME_DIR` MUST locate the directory of ssh control sockets (Section 8.3.4); the
command line MUST NOT locate the machine directory by it.

**3.4.3** The first of `TMPDIR`, `TEMP` and `TMP` that names a directory the user can write in, else
the first of `/tmp`, `/var/tmp` and `/usr/tmp` that is one, MUST be the temporary directory `<tmp>`
that the machine directory is in (Section 5.3).

**3.4.4** `HOME` MUST name the user's home directory; where it is unset, the command line MUST take
the home the system's password database gives.

**3.4.5** `hmz skills` MUST read the variable that moves each harness's home, those of Section
5.1.3 of [DAEMON-PROCESSES], to find the user's own home of that harness, taking `HOME` and the
harness's own default where it is unset (Section 6 of [HMZ-SKILLS]).

### 3.5. The terminal

**3.5.1** `NO_COLOR`, `TERM` and `FORCE_COLOR` MUST decide escapes as Section 3.6 of [HMZ] states.

**3.5.2** `TMUX`, `TERM_PROGRAM` and `LC_TERMINAL` MUST be read as Section 3.10.5 of [HMZ] states.

### 3.6. Programs

**3.6.1** `PATH` MUST be searched for every program the command line starts by name (Section 8.1).

### 3.7. Variables set on the programs it starts

**3.7.1** A program the command line starts MUST receive the environment of the command line,
except as the following table states:

| Variable | Set on | Value | Clause |
| --- | --- | --- | --- |
| `TMPDIR` | the daemon the command line starts | the command line's temporary directory | 6.1.4 |
| `TEXTUAL_DISABLE_KITTY_KEY` | the command line's own process, `hmz` with an empty command line | `1` | Section 3.10.5 of [HMZ] |
| `ET_NETWORK_SECRET`; every other variable beginning with `ET_` removed | `easytier-core` | the derived secret | 8.5.2 |

## 4. The Settings File

**4.1** The command line MUST read of the settings file ([DAEMON-SETTINGS]) the keys
`enable_sentry`, `daemons` and `easytier` alone, and MUST write `daemons` and `easytier` alone; it
MUST read and change every other setting through a daemon ([METHODS]), never in the file.

**4.2** `hmz exec` MUST read `enable_sentry` as the answer kept (Section 4.2), an
absent `enable_sentry` being unanswered, and MUST NOT write it.

**4.3** The command line MUST read `daemons` (Section 4.3) as the registry of the
daemons of other machines: every declared command whose `--daemon` names one (Section 3.7 of
[HMZ-DAEMONS]), and every command of `hmz daemons`. It MUST write `daemons` where `hmz daemons add`,
`hmz daemons remove`, `hmz daemons pair` or `hmz daemons show --connect` changes it, and where a
daemon kept with the `id` `""` is first reached over a trusted route, which writes the daemon id it
answered with.

**4.4** The command line MUST read `easytier` (Section 4.4) to open an
`easytier:` route, and MUST write it only where a write of `daemons` carries an entry an earlier
release wrote over into it (Section 5.6.8 of [DAEMON-SETTINGS]).

**4.5** The command line MUST write the settings file under its lock and by atomic replacement, one
change a write, as Section 4.5 states; a write of `daemons` or `easytier` that
fails, or that finds the file unreadable, MUST be refused with an error that names the file.

**4.6** The command line MUST read a settings file that does not exist or is unreadable as an empty
table, and such a file MUST NOT stop any command from starting.

## 5. Files

### 5.1. The table

**5.1.1** The command line MUST create, write or remove exactly the files and directories of the
following table, besides those a command line names for a command to read or write (the pages of
the commands state those), each as the clause the last column names states:

| Path | Touched by | Mode | Clause |
| --- | --- | --- | --- |
| `<config>/settings.toml`, `<config>/.settings.toml.lock` | a command writing `daemons` or `easytier` | `0600` | 4.5 |
| `<mdir>` | every command reaching this machine's daemon | `0700` | 5.3 |
| `<mdir>/daemon.log` | a command starting this machine's daemon, opened for appending | `0600` | 6.1.4 |
| `<mdir>/releases.json` | `hmz update` | umask mode | 5.6 |
| `<data>/identity/<machine>/`, `key.pem` and `cert.pem` in it | a command opening an untrusted route or claiming a pairing code | `0700`; `0600` | 5.4 |
| `<cache>/easytier/<version>/` | a command opening an `easytier:` route | umask mode | 5.5 |
| `<dir>/humanize-ssh-<uid>/` and the control sockets in it | `ssh` a command starts for a `stdio:ssh` route | `0700` | 8.3.4 |
| the archive `hmz runs export` writes, and `.<file name>.<random>.new` beside it | `hmz runs export` | `0600` | 5.7 |
| `~/Library/LaunchAgents/ai.humanfia.hmz.daemon.plist` | `hmz daemon install`, `hmz daemon uninstall`, on macOS | umask mode | 8.4.1 |
| `<config>/systemd/user/hmz-daemon.service` | `hmz daemon install`, `hmz daemon uninstall`, on Linux | umask mode | 8.4.2 |

**5.1.2** The command line MUST read, besides the files of Section 5.1.1, `<mdir>/daemon.json` and
the socket `<mdir>/daemon.sock` of this machine's daemon (Section 6.1), and MUST NOT write either.

### 5.2. The home

**5.2.1** `<config>`, `<data>`, `<state>` and `<cache>` MUST be `humanize` in the directory that
`XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_STATE_HOME` and `XDG_CACHE_HOME` respectively name where it
is an absolute path, and in `$HOME/.config`, `$HOME/.local/share`, `$HOME/.local/state` and
`$HOME/.cache` respectively otherwise.

**5.2.2** The command line MUST NOT create any of `<config>`, `<data>`, `<state>` and `<cache>`
before it first writes a file under it, MUST then create every missing directory on that file's
path, and MUST NOT remove any of them.

### 5.3. The machine directory

**5.3.1** `<mdir>` MUST be `<tmp>/humanize-<uid>`, `<uid>` the numeric user identifier of the
process; the command line MUST create it with mode `0700` where it does not exist, the first time
it needs an entry in it, and MUST NOT remove it.

**5.3.2** The command line MUST refuse to use an `<mdir>` that is not a directory, is not owned by
the user, or is writable by its group or by others, and MUST report the refusal as `<mdir> is not a
directory only this user can write; remove it`.

**5.3.3** The command line MUST create again, when it next needs it, every entry of `<mdir>` of
Section 5.1 that is missing.

### 5.4. The device identity

**5.4.1** A command that opens an untrusted route, or claims a pairing code, MUST present the device
certificate of this machine, kept in `<data>/identity/<machine>/`, and MUST create it where it is
not there, as Section 4.14.1 to Section 5.4.1 state: the directory with mode
`0700`, `key.pem` the private key in unencrypted PKCS #8 PEM and `cert.pem` the certificate in PEM,
each with mode `0600`, written together by atomic replacement once and never rewritten.

**5.4.2** The command line MUST NOT write `devices.yaml` in that directory.

### 5.5. EasyTier

**5.5.1** `<cache>/easytier/<version>/` MUST hold the binaries of the release `<version>` of
EasyTier that the command line or another process of hmz downloaded (Section 7.4.5), each
executable by the user; the command line MUST NOT leave in it a binary that has not passed the
SHA-256 check of Section 7.4.5, and MUST NOT download again a binary present there.

### 5.6. The kept release

**5.6.1** Each time `hmz update` learns the newest release, it MUST write `<mdir>/releases.json`, the
JSON object `{"latest": <string>}` holding that release, by atomic replacement (Section 5.6.1).

### 5.7. Exported epics

**5.7.1** `hmz runs export` MUST write the archive the daemon answers (Section 5.7)
to a file `.<file name>.<random>.new` of mode `0600` in the destination directory and rename it
over the destination, so that the archive keeps mode `0600` and an export that fails leaves the
destination as it was.

**5.7.2** The command line MUST NOT remove an archive it wrote to a destination the user chose.

## 6. Reaching a Daemon

### 6.1. This machine's daemon

**6.1.1** Every declared command whose `--daemon` is absent, empty or `local`, `hmz exec`,
`hmz daemon connect --stdio`, and `hmz` with an empty command line before the terminal interface
starts MUST reach this machine's daemon over its socket `<mdir>/daemon.sock` (the route `unix:`).

**6.1.2** The command line MUST read a daemon as present only where `<mdir>/daemon.json` names a
running process and `<mdir>/daemon.sock` accepts a connection within 1 second, and MUST NOT read one
as present on the strength of the socket file alone.

**6.1.3** Where the full path of `<mdir>/daemon.sock` exceeds 103 bytes, the command line MUST still
connect to it, through a link in a directory of its own under `/tmp`.

**6.1.4** Where no daemon is present, each command of Section 6.1.1 MUST start one, and the started
daemon MUST be `<python>` running hmz in a new session with no controlling terminal, its standard
input `/dev/null`, its standard output and standard error appended to `<mdir>/daemon.log` (mode
`0600`), and its environment the command line's with `TMPDIR` set to the command line's temporary
directory. A daemon that has not come up 10 seconds after it was started is one that cannot be
started.

**6.1.5** Two processes of the command line whose temporary directories differ MUST reach different
daemons.

**6.1.6** `hmz update` MUST read whether a daemon is present as Section 6.1.2 states and MUST NOT
start one; it MUST NOT stop, restart or signal any running process of hmz, a daemon among them.

### 6.2. Daemons of other machines

**6.2.1** A declared command whose `--daemon` names a daemon of the registry (Section 4.3), and
`hmz daemons pair`, MUST open the routes of that daemon as Section 4.10.1 to Section 7.5.3 state: in their order, each started 250 milliseconds after the one before it,
keeping the first that opens to the daemon id it pins, giving up on a route that has not opened
within 30 seconds, and opening no untrusted route of a daemon whose id it does not pin.

**6.2.2** The command line MUST open the routes `unix:`, `stdio:local`, `stdio:ssh`, `tcp:`, `ws:`,
`wss:`, `easytier:` and `relay:`, and `stdio:wsl` on Windows alone; it MUST NOT open a `webrtc:`
route, and MUST refuse one, and `stdio:wsl` off Windows, with `<route> cannot be reached from
here.`

**6.2.3** Over an untrusted route, the command line MUST speak pinned mutual TLS, presenting the
device certificate of this machine (Section 5.4).

**6.2.4** A session to a daemon that drops MUST end the command as Section 3.9.8 of [HMZ] states;
the command line MUST NOT open it again.

### 6.3. `hmz daemon connect --stdio`

**6.3.1** `hmz daemon connect --stdio` MUST be the far end of a `stdio:` route (Section 8.3): the
bytes on its standard input MUST be the bytes the client sends the daemon of its machine over the
carrier of Section 7.6.3, the bytes on its standard output MUST be those the
daemon sends back and nothing else, and it MUST reach and start that daemon as Section 6.1 states
(Section 3.2 of [HMZ-DAEMON]).

## 7. Outbound Connections

### 7.1. The destinations

**7.1.1** The command line MUST connect to exactly the destinations of the following table, each
under the conditions of the clause the last column names:

| # | Destination | Port | Protocol | Trigger | Data sent | Turned off by | Clause |
| --- | --- | --- | --- | --- | --- | --- | --- |
| C1 | `https://pypi.org/pypi/hmz/json`, or the URL `HUMANIZE_RELEASES` names | 443 | HTTPS GET | `hmz update` | the request alone, `User-Agent: humanize` | `HUMANIZE_RELEASES=off` | 7.2 |
| C2 | the index PyPI serves to `uv`, `pipx` or `pip` | 443 | HTTPS | `hmz update` running an installer | what that installer sends | not running `hmz update` | 7.2.4 |
| C3 | `https://o4511914126344192.ingest.us.sentry.io` | 443 | HTTPS POST | a crash report or a halt report | Section 9.4 of [DAEMON] | an effective answer other than yes | 7.3 |
| C4 | `https://github.com/EasyTier/EasyTier/releases/download/v2.6.4/easytier-{asset}-v2.6.4.zip` | 443 | HTTPS GET | the first `easytier:` route where the binary is not kept | the request alone | a kept binary | 7.4.5 |
| C5 | each node URL of the EasyTier entry, and the other end of the network | the node's; any | `tcp`, `udp`, `ws`, `wss`, `quic` or `wg` of EasyTier | an `easytier:` route opened | EasyTier's protocol, the derived network name, pinned mutual TLS inside | closing the route | 7.4 |
| C6 | the `{ws-url}` of a `relay:` route | the URL's | WebSocket, `ws` or `wss` | a `relay:` route opened | joins, the carrier's bytes | closing the route | 7.5 |
| C7 | `tcp://{host}:{port}`, `ws://…`, `wss://…` of a route | the route's | TCP; WebSocket | a route opened | pinned mutual TLS | closing the route | 7.5.3 |
| C8 | the host of a `stdio:ssh` route | 22, or the port given | ssh | a `stdio:ssh` route opened | ssh's | not naming the host | 7.6 |

### 7.2. Releases of hmz

**7.2.1** `hmz update` MUST ask the release source for the newest release by an HTTP GET with
`Accept: application/json` and `User-Agent: humanize`, given up after 10 seconds, sending nothing
about the user, the machine or any workspace beyond what that request requires, and excluding
pre-releases.

**7.2.2** `hmz update` MUST ask whatever release `<mdir>/releases.json` keeps, however old.

**7.2.3** `HUMANIZE_RELEASES` set to a URL MUST replace the destination; set to a path it MUST make
`hmz update` read that file and connect to nothing; set to `off`, `0`, `no`, `none` or the empty
string it MUST make `hmz update` connect to nothing and read the release source as one that cannot
be asked (Section 3.2.2 of [HMZ-UPDATE]).

**7.2.4** The installer `hmz update` runs (Section 8.6) connects to its package index as that
installer does.

### 7.3. Error reports

**7.3.1** The command line MUST send error reports to `o4511914126344192.ingest.us.sentry.io` alone,
over HTTPS, and only where the effective answer is yes; no setting MUST change the destination, and
`enable_sentry` and `HUMANIZE_SENTRY` MUST only switch reporting on and off.

**7.3.2** `hmz exec` MUST start reporting as it starts, where the effective answer is yes (Section
3.14 of [HMZ-EXEC]). Every other command MUST start reporting no earlier than the first report it
makes, and only where the effective answer is yes.

**7.3.3** A report MUST hold what Section 9.4 of [DAEMON] lists and nothing that section
forbids, and the command line MUST NOT attach to it the address it is sent from.

**7.3.4** A reporter that cannot start, information that cannot be gathered, and a report that
cannot be sent MUST each leave the command and every epic behaving as they would without reporting.

### 7.4. EasyTier

**7.4.1** The `easytier-core` the command line starts for an `easytier:` route MUST listen on
`tcp://0.0.0.0:0` and `udp://0.0.0.0:0`, a free TCP port and a free UDP port on every interface,
and MUST run without a TUN device and without root, creating no network interface.

**7.4.2** It MUST take a virtual address by DHCP, MUST let through no TCP and no UDP from the
network, and MUST forward a free TCP port of `127.0.0.1` to `10.144.144.1:41817`; the route MUST be
a TCP connection to that port.

**7.4.3** It MUST join the network whose name is the lowercase hexadecimal SHA-256 of
`hmz-easytier-name`, a NUL and the secret of the EasyTier entry the route names, and whose network
secret is that of `hmz-easytier-secret`, a NUL and that secret; the entry's secret MUST NOT leave
the machine, and the derived secret MUST reach `easytier-core` in its environment alone (Section
8.5.2).

**7.4.4** It MUST connect to each node the EasyTier entry names, and to the other end of the network
directly where it can, and MUST NOT connect to a node of hmz's own: hmz names none. Closing the
route MUST stop it.

**7.4.5** The command line MUST download EasyTier 2.6.4 from
`https://github.com/EasyTier/EasyTier/releases/download/v2.6.4/easytier-{asset}-v2.6.4.zip`,
`{asset}` one of `macos-aarch64`, `macos-x86_64`, `linux-x86_64`, `linux-aarch64` and
`windows-x86_64`, MUST check the zip against the SHA-256 it pins for that asset, and MUST keep it
as Section 5.5 states; it MUST NOT download a binary it keeps.

### 7.5. Relays

**7.5.1** A command opening a `relay:` route MUST open one WebSocket to the relay at its URL.

**7.5.2** Over the relay, the bytes of the route MUST be pinned mutual TLS end to end between the
command line and the daemon.

**7.5.3** `tcp://{host}:{port}` MUST be a TCP connection to that host and port, and `ws://…` and
`wss://…` a WebSocket [RFC6455] on that URL, its binary messages each at most 1 048 576 bytes.

### 7.6. ssh

**7.6.1** The command line MUST reach another machine by ssh only with the system `ssh` program, the
user's own keys and the user's ssh configuration.

**7.6.2** The `ssh` of a `stdio:ssh` route MUST run in batch mode, asking for no password and
accepting no unknown host key; one that would need either MUST fail with what `ssh` said.

**7.6.3** Over a `stdio:ssh` route, the connection to the daemon MUST be the standard streams of
`hmz daemon connect --stdio` run there (Section 6.3); the daemon there MUST NOT be reached over any
other socket.

## 8. Processes

### 8.1. The programs

**8.1.1** The command line MUST start exactly the programs of the following table, each under the
conditions of the clause the last column names:

| # | Program | Started by | Machine | Trigger | Clause |
| --- | --- | --- | --- | --- | --- |
| P1 | `<python>` running the daemon | a command of Section 6.1.1 | this machine | no daemon is present | 6.1.4 |
| P2 | `/bin/sh` → login shell → `hmz daemon connect --stdio` | a command opening a `stdio:` route | this machine, an ssh host, WSL | a `stdio:` route opened | 8.3 |
| P3 | `ssh` | a command opening a `stdio:ssh` route | this machine | a `stdio:ssh` route opened | 8.3.3 |
| P4 | `wsl.exe` | a command opening a `stdio:wsl` route | Windows | a `stdio:wsl` route opened | 8.3.5 |
| P5 | `easytier-core` | a command opening an `easytier:` route | this machine | an `easytier:` route opened | 8.5 |
| P6 | `launchctl`, `systemctl --user` | `hmz daemon install`, `hmz daemon uninstall` | this machine | the command | 8.4 |
| P7 | `uv`, `pipx`, `<python> -m pip` | `hmz update` | this machine | the command | 8.6 |

### 8.2. Rules common to every program

**8.2.1** The command line MUST start every program with an argument vector, without a shell
between, except where this document names `/bin/sh` or a login shell as the program.

**8.2.2** A secret MUST NOT appear in any argument vector the command line builds.

**8.2.3** A program the command line started to reach a daemon -- `/bin/sh`, `ssh`, `wsl.exe`,
`easytier-core` -- MUST be stopped once the command lets go of that daemon; the epics the daemon
holds MUST keep going.

### 8.3. The command a `stdio:` route runs

**8.3.1** For `stdio:local`, the command line MUST run:

```text
/bin/sh -c 'exec "${SHELL:-/bin/sh}" -lc <q>'
```

where `<q>` runs `/bin/sh -c`, which adds `$HOME/.local/bin` behind `PATH` where `PATH` lacks it
and then runs `exec hmz daemon connect --stdio`, the carrier handed to it as descriptors 3 and 4
and what the login shell's profile prints sent to standard error.

**8.3.2** For `stdio:ssh` and `stdio:wsl`, the command run there MUST be the same, but that it puts
`$HOME/.local/bin` in front of `PATH`.

**8.3.3** For `stdio:ssh`, the command line MUST run the system's `ssh` as:

```text
ssh <route options>… -T -o BatchMode=no -o ServerAliveInterval=30 [<sharing>] [-p <port>] [<user>@]<host> 'exec …'
```

where `<route options>` are, first, `-o BatchMode=yes -o ConnectTimeout=30`, then the route's
identity file, proxy jump and options as `-o IdentityFile=…`, `-o ProxyJump=…` and `-o
<Keyword>=<value>` in the order given; `ssh` keeping the first value it is given for each option,
batch mode holds. The one remote command MUST be that of Section 8.3.2.

**8.3.4** `<sharing>` MUST be `-o ControlMaster=auto -o ControlPersist=120 -o
ControlPath=<dir>/humanize-ssh-<uid>/%C[-<8 hex digits>]`, the suffix a digest of the route's own
options, `<dir>` the directory `XDG_RUNTIME_DIR` names, else `<tmp>`, and `humanize-ssh-<uid>` a
directory of mode `0700` owned by the user, unless `HUMANIZE_SSH_REUSE` turns it off (Section
3.3.4).

**8.3.5** For `stdio:wsl[:<distro>]`, the command line on Windows MUST run `wsl.exe [-d <distro>]
--exec /bin/sh -c 'exec "${SHELL:-/bin/sh}" -lc …'`, the command of Section 8.3.2.

**8.3.6** A destination starting with `-`, or holding a space, a tab, a line feed, a carriage return
or a NUL, MUST NOT be passed to `ssh`; the route MUST be refused with `<route> cannot be reached
from here.`

**8.3.7** The command line MUST NOT read or print an identity file, and MUST answer no prompt of
`ssh`.

### 8.4. The service

**8.4.1** On macOS, `hmz daemon install` MUST write
`~/Library/LaunchAgents/ai.humanfia.hmz.daemon.plist`, a launchd agent of label
`ai.humanfia.hmz.daemon` whose `ProgramArguments` are `<hmz>`, `daemon` and `serve`, with
`RunAtLoad` and `KeepAlive` true, `<hmz>` the absolute path of the hmz that ran the command, and
MUST run `launchctl bootstrap gui/<uid> <plist>`; `hmz daemon uninstall` MUST run `launchctl bootout
gui/<uid>/ai.humanfia.hmz.daemon` and remove the file.

**8.4.2** On Linux, `hmz daemon install` MUST write `<config>/systemd/user/hmz-daemon.service`,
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

**8.4.3** On any other system both commands MUST start nothing and fail (Section 3.3.2 of
[HMZ-DAEMON]).

### 8.5. `easytier-core`

**8.5.1** For an `easytier:` route the command line MUST run the `easytier-core` of the release it
keeps (Section 5.5) as:

```text
easytier-core --network-name <name> --no-tun true --private-mode true --listeners tcp://0.0.0.0:0 udp://0.0.0.0:0 --dhcp true --tcp-whitelist 0 --udp-whitelist 0 --port-forward tcp://127.0.0.1:<local>/10.144.144.1:41817 --peers <node>…
```

**8.5.2** Its environment MUST be the command line's with every variable whose name begins with
`ET_` removed and `ET_NETWORK_SECRET` set to the derived secret of Section 7.4.3; the entry's secret
MUST NOT reach it, and neither secret MUST be on its command line.

**8.5.3** Its standard input MUST be `/dev/null`; it MUST run without root.

### 8.6. Installers

**8.6.1** `hmz update` MUST run, letting it write to its own standard streams, exactly one of
`uv tool upgrade hmz`, `pipx upgrade hmz`, `<python> -m pip install --upgrade hmz[<extras>]` and
`uv pip install --python <python> --upgrade hmz[<extras>]`, as Section 3.1 of [HMZ-UPDATE] chooses.

### 8.7. Programs it never starts

**8.7.1** The command line MUST NOT run a harness's sign-in command: a way in that runs one on the
user's terminal (Section 3.4.5 of [HMZ-ACCOUNTS]) is not made by `hmz accounts` (Section 3.4.5 of
[HMZ-ACCOUNTS]).

**8.7.2** The command line MUST NOT probe a machine for hmz or install hmz there: a `stdio:` route
to a machine with no `hmz daemon connect` fails as the route fails (Section 3.7.2 of
[HMZ-DAEMONS]).

## 9. Security Considerations

This section states no requirement of its own. It names the properties stated elsewhere in this
document on which the security of a user's machine and work depends.

- **Secrets.** No secret is on a command line the command line builds; the EasyTier secret reaches
  `easytier-core` in its environment, and in a derived form alone (Section 8.2.2, Section 8.5.2).
  The device's private key is kept unencrypted with mode `0600` (Section 5.4).
- **Destinations named by a variable.** `HUMANIZE_RELEASES` moves the connection `hmz update` makes
  elsewhere, or turns it off (Section 7.2.3).
- **Remote daemons.** An untrusted route is opened only to a daemon whose id is pinned, over pinned
  mutual TLS (Section 6.2); `ssh` runs in batch mode and answers no prompt (Section 7.6, Section
  8.3.7); hmz is installed on no other machine (Section 8.7.2).
- **Error reports.** Reports go to one destination, only while the effective answer is yes
  (Section 7.3).
- **Services.** `hmz daemon install` makes the daemon start at every login until `hmz daemon
  uninstall` (Section 8.4).

## 10. References

### 10.1. Normative References

- **[RFC2119]** Bradner, S., "Key words for use in RFCs to Indicate Requirement Levels", BCP 14, RFC
  2119, March 1997, <https://www.rfc-editor.org/info/rfc2119>.
- **[RFC8174]** Leiba, B., "Ambiguity of Uppercase vs Lowercase in RFC 2119 Key Words", BCP 14, RFC
  8174, May 2017, <https://www.rfc-editor.org/info/rfc8174>.
- **[RFC6455]** Fette, I. and A. Melnikov, "The WebSocket Protocol", RFC 6455, December 2011,
  <https://www.rfc-editor.org/info/rfc6455>.
- **[CONCEPTS]** "The Humanize Protocol: Concepts", [`../concepts.md`](../concepts.md).
- **[HMZ]** "The Humanize Protocol: the program `hmz`", [`hmz.1.md`](hmz.1.md).
- **[HMZ-ACCOUNTS]** "The Humanize Protocol: the command `hmz accounts`",
  [`hmz-accounts.1.md`](hmz-accounts.1.md).
- **[HMZ-DAEMON]** "The Humanize Protocol: the command `hmz daemon`",
  [`hmz-daemon.1.md`](hmz-daemon.1.md).
- **[HMZ-DAEMONS]** "The Humanize Protocol: the command `hmz daemons`",
  [`hmz-daemons.1.md`](hmz-daemons.1.md).
- **[HMZ-EASYTIER]** "The Humanize Protocol: the command `hmz easytier`",
  [`hmz-easytier.1.md`](hmz-easytier.1.md).
- **[HMZ-EXEC]** "The Humanize Protocol: the command `hmz exec`", [`hmz-exec.1.md`](hmz-exec.1.md).
- **[HMZ-SKILLS]** "The Humanize Protocol: the command `hmz skills`",
  [`hmz-skills.1.md`](hmz-skills.1.md).
- **[HMZ-UPDATE]** "The Humanize Protocol: the command `hmz update`",
  [`hmz-update.1.md`](hmz-update.1.md).
- **[RPC]** "The Humanize Protocol: Daemon RPC", [`../daemon/rpc.md`](../daemon/rpc.md).
- **[METHODS]** "The Humanize Protocol: Daemon Methods", [`../daemon/methods.md`](../daemon/methods.md).
- **[DAEMON-SETTINGS]** "The Humanize Protocol: Daemon Settings",
  [`../daemon/settings.md`](../daemon/settings.md).
- **[DAEMON-FILES]** "The Humanize Protocol: Daemon Files", [`../daemon/files.md`](../daemon/files.md).
- **[DAEMON-NETWORK]** "The Humanize Protocol: Daemon Network",
  [`../daemon/network.md`](../daemon/network.md).
- **[DAEMON-PROCESSES]** "The Humanize Protocol: Daemon Processes",
  [`../daemon/processes.md`](../daemon/processes.md).
- **[DAEMON]** "The Humanize Protocol: Daemon", [`../daemon/daemon.md`](../daemon/daemon.md).
