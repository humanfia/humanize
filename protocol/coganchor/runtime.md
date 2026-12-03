# The Humanize Protocol: coganchor Runtime

## Abstract

This document specifies the program `coganchor` as the machines it runs on observe it: the
environment variables it reads and sets, the files and directories it creates, the sockets it
listens on, the destinations it connects to, and the programs it starts.

## Status of This Document

This document is one of the documents of the Humanize Protocol, which [README](../README.md)
lists. It is normative. It is cited by the tag [COGANCHOR-RUNTIME].

## Table of Contents

- [1. Introduction](#1-introduction)
- [2. Terminology](#2-terminology)
- [3. Variables coganchor Reads](#3-variables-coganchor-reads)
  - [3.1. Reading](#31-reading)
  - [3.2. The variables](#32-the-variables)
- [4. Variables coganchor Sets](#4-variables-coganchor-sets)
- [5. Files](#5-files)
  - [5.1. Mirror records](#51-mirror-records)
  - [5.2. Staged credentials](#52-staged-credentials)
  - [5.3. ssh connection sharing](#53-ssh-connection-sharing)
  - [5.4. The docker ssh shim](#54-the-docker-ssh-shim)
  - [5.5. The binary on a target](#55-the-binary-on-a-target)
  - [5.6. Mirrors and files written on a target](#56-mirrors-and-files-written-on-a-target)
  - [5.7. Directories a fence makes](#57-directories-a-fence-makes)
  - [5.8. A host's files](#58-a-hosts-files)
- [6. Listening Sockets](#6-listening-sockets)
- [7. Outbound Connections](#7-outbound-connections)
- [8. Programs coganchor Starts](#8-programs-coganchor-starts)
- [9. Security Considerations](#9-security-considerations)
- [10. References](#10-references)
  - [10.1. Normative References](#101-normative-references)

## 1. Introduction

This document states every effect of `coganchor` ([COGANCHOR]) on the machines it runs on beyond
its command lines and wires: what it reads from its environment, what it writes on disk, which
sockets it opens and to whom it connects, and what it runs.

The key words "MUST", "MUST NOT" and "MAY" in this document are to be interpreted as described in
BCP 14 [RFC2119] [RFC8174] when, and only when, they appear in all capitals, as shown here.

The conventions for numbering and citation are those of [README](../README.md).

## 2. Terminology

**2.1** The terms of Section 2 of [COGANCHOR] carry their meanings here.

**2.2** **Temporary directory** (`<tmp>`): the first of the directories `TMPDIR`, `TEMP` and `TMP`
name that is a directory the user can write in and enter, and otherwise the first of `/tmp`,
`/var/tmp` and `/usr/tmp` that is one.

**2.3** **Machine directory** (`<mdir>`): `hmz` in the directory `XDG_RUNTIME_DIR` names where
that is an absolute path naming a directory owned by the user, and `<tmp>/hmz-<uid>` otherwise,
`<uid>` the numeric user identifier of the process.

**2.4** **State directory** (`<state>`): `hmz/` in the directory `XDG_STATE_HOME` names where it
is an absolute path, and `~/.local/state/hmz/` otherwise.

**2.5** **Binary cache** (`<cache>`) of a target: `${XDG_CACHE_HOME:-$HOME/.cache}/hmz` as the
shell `coganchor` runs there expands it, on an `ssh` or `slurm` target; `/tmp/hmz` in a container;
`/tmp/hmz-<user>` in a docker container whose target names the user `<user>`.

**2.6** **Mirror root** (`<mirrors>`) of a harness machine other than the machine that placed the
harness there: `${XDG_CACHE_HOME:-$HOME/.cache}/hmz-mirrors` as the shell there expands it, on an
`ssh` or `slurm` target; `/tmp/hmz-mirrors` in a container; `/tmp/hmz-mirrors-<user>` in a docker
container whose target names the user `<user>`.

**2.7** A variable is **set** where it is in the environment with a value that is not the empty
string, and **unset** otherwise, except where this document gives the empty string an effect.

## 3. Variables coganchor Reads

### 3.1. Reading

**3.1.1** `coganchor` MUST read exactly the variables of Section 3.2; a variable it does not name
MUST NOT change what `coganchor` does, but where it is read by a program `coganchor` starts on that
program's own account.

**3.1.2** A value compared against `on`, `off`, `0`, `no`, `false`, `debug`, `info`, `warning` or
`error` MUST be compared as a switch value.

### 3.2. The variables

**3.2.1** `coganchor` MUST read the variables of the following table as the clause the last column
names states:

| Variable | Read by | Value | Unset | Effect | Clause |
| --- | --- | --- | --- | --- | --- |
| `HUMANIZE_TARGET`, `HUMANIZE_HARNESS`, `HUMANIZE_RENDEZVOUS`, `HUMANIZE_SHADOW` | `cog` | as the option | the option's default | the default of `--target`, `--harness`, `--broker`, `--shadow` | 3.2.2 |
| `HUMANIZE_TOKEN` | `cog`, `anchor` | a secret | no token | the default of `--token` | 3.2.3 |
| `HUMANIZE_LOG` | `cog`, `anchor`, `broker`, `host` | `debug`, `info`, `warning`, `error` | the mode's default | the log level | 3.2.4 |
| `HUMANIZE_SHADOWS` | `cog` | a path | `<state>/shadows` | where mirror records are kept | 3.2.5 |
| `HUMANIZE_SSH_REUSE` | `cog` | `off`, `0`, `no`, `false`, or the empty string | sharing on | turns off ssh connection sharing | 3.2.6 |
| `COGANCHOR_BINARIES` | `cog` | a directory | none | where builds for other machines are found | 3.2.7 |
| `XDG_STATE_HOME` | `cog` | an absolute path | `~/.local/state` | where `<state>` is | 2.4 |
| `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_STATE_HOME`, `XDG_CACHE_HOME` | `cog` | an absolute path | `~/.config`, `~/.local/share`, `~/.local/state`, `~/.cache` | where hmz's own directories, kept on the harness machine, are | 3.2.8 |
| `XDG_RUNTIME_DIR` | `cog` | an absolute path | `<tmp>` | where `<mdir>` and ssh control sockets are | 2.3, 5.3 |
| `TMPDIR`, `TEMP`, `TMP` | every mode | a path | `/tmp`, `/var/tmp`, `/usr/tmp` | `<tmp>`; the directory a fence permits writing with the workdir; where credentials are staged | 2.2, 5.2 |
| `HOME` | every mode | a path | the password database's home | the user's home | 3.2.9 |
| `PATH` | every mode | a list of directories | `/bin:/usr/bin` | where programs are found | 3.2.10 |
| `DOCKER_HOST` | `cog` | a docker endpoint | none | whether the `local` docker endpoint is this machine | 3.2.11 |
| every name ending `_proxy` in any case, `NO_PROXY`, `no_proxy`, `REQUEST_METHOD` | `internal fence` | a URL; a list of hosts | none | the upstream proxy of the fence's proxy | 3.2.12 |

**3.2.2** `HUMANIZE_TARGET`, `HUMANIZE_HARNESS`, `HUMANIZE_RENDEZVOUS` and `HUMANIZE_SHADOW` MUST be
read by `coganchor cog` alone, as the value of the option of the same meaning where that option is
not given (Section 3.3.1 of [COGANCHOR]).

**3.2.3** `HUMANIZE_TOKEN` MUST be read where neither `--token` nor `--token-file` is given, by
`coganchor cog` and by `coganchor anchor` other than under `--peer` (Section 3.4.7 of
[COGANCHOR]); an empty value MUST be read as no token.

**3.2.4** `HUMANIZE_LOG` MUST be read as Section 3.2.6 of [COGANCHOR] states.

**3.2.5** `HUMANIZE_SHADOWS`, `~` expanded, MUST name the directory of mirror records where it is
set (Section 5.1).

**3.2.6** `HUMANIZE_SSH_REUSE` set to `off`, `0`, `no` or `false`, or set and empty, MUST stop
`coganchor` sharing one ssh connection between the `ssh` commands it runs to one destination
(Section 5.3).

**3.2.7** `COGANCHOR_BINARIES` MUST name the directory holding `<os>-<arch>/coganchor` for each
platform `coganchor` copies to a target, `<os>-<arch>` one of `linux-x86_64`, `linux-aarch64`,
`darwin-x86_64` and `darwin-aarch64`. Where it is unset or holds no such file, a target of this
machine's own platform MUST be given this `coganchor` program, and any other MUST fail with `no
coganchor built for <platform>: COGANCHOR_BINARIES is not set`, or `…: <path> is not a file`.

**3.2.8** A `cog` MUST keep on the harness machine, never answering them through the mirror,
`~/.hmz`, `~/.cache/humanize`, `~/.cache/hmz`, `~/.config/hmz`, `~/.local/share/hmz`,
`~/.local/state/hmz`, and `hmz` in the directory each of `XDG_CONFIG_HOME`, `XDG_DATA_HOME`,
`XDG_STATE_HOME` and `XDG_CACHE_HOME` names where it is an absolute path.

**3.2.9** `HOME` MUST name the user's home where it is set; where it is unset, `coganchor` MUST
take the home of the system's password database, and `/` where it has none.

**3.2.10** `PATH` MUST be searched for every program `coganchor` starts by name; where it is unset,
`coganchor` MUST search `/bin:/usr/bin`.

**3.2.11** The `local` docker endpoint MUST be read as this machine where `DOCKER_HOST` names no
host other than a `unix://` one (Section 6.3.2 of [CONCEPTS]).

**3.2.12** The fence's proxy (Section 6.5.3 of [COGANCHOR]) MUST take its upstream proxy from every
variable whose name ends in `_proxy` in any case, the lower-case spelling over the others and an
empty value removing it, and MUST ignore `HTTP_PROXY` where `REQUEST_METHOD` is set; `NO_PROXY`,
else `no_proxy`, MUST name the hosts reached without it.

## 4. Variables coganchor Sets

**4.1** A program `coganchor` starts MUST receive the environment of the `coganchor` process that
starts it, but for the variables of the following table:

| Variable | Set on | Value | Clause |
| --- | --- | --- | --- |
| `TMPDIR`, `TMP`, `TEMP` | a fenced program | the fence's `tmp` | Section 6.6.1 of [COGANCHOR] |
| `XDG_CACHE_HOME`, `UV_CACHE_DIR`, `npm_config_cache`, `PIP_CACHE_DIR`, `GOCACHE` | a fenced program whose cache the fence does not let it write | `<tmp>/cache/<lowercase name>` | Section 6.6.2 of [COGANCHOR] |
| `HTTPS_PROXY`, `HTTP_PROXY`, `ALL_PROXY`, `https_proxy`, `http_proxy`, `all_proxy`; `NO_PROXY`, `no_proxy`; `NODE_USE_ENV_PROXY` | a fenced program whose network is cut | `http://127.0.0.1:<port>`; the empty string; `1` | Section 6.6.3 of [COGANCHOR] |
| the client's `env`, less the names of Section 4.7.4 of [COGANCHOR]; `PWD`; `TERM` | a command an anchor runs for `exec` | as that clause states | Section 4.7.4 of [COGANCHOR] |
| `HUMANIZE`, `HUMANIZE_TARGET`, `HUMANIZE_WORKSPACE`, `PWD` | the agent a cog runs | the version of `coganchor`; the target as `--target` names it; the workspace; the directory the agent starts in | 4.3 |
| `HUMANIZE_TOKEN` | an anchor a cog starts on its own machine | the token | 4.2 |
| the variable `--home`'s `variable` names | the agent a cog runs with a virtual home | the virtual home | Section 3.3.6 of [COGANCHOR] |
| `DOCKER_HOST`, `DOCKER_CONTEXT`, `DOCKER_TLS`, `DOCKER_TLS_VERIFY`, `DOCKER_CERT_PATH` removed | `docker` for an endpoint other than `local` | — | Section 8.1 |
| `COGANCHOR_HOST_FD` | a host's worker | `3` | Section 3.9.5 of [COGANCHOR] |
| `COGANCHOR_SETTLE` | a host's settle run | the worker's status | Section 3.9.9 of [COGANCHOR] |

**4.2** A cog MUST hand a token to an anchor it starts on its own machine in `HUMANIZE_TOKEN` and
on no command line; to an anchor reached over `ssh`, `docker exec`, `container exec` or `srun` it
MUST NOT hand the token, that carrier admitting the user itself.

**4.3** A cog MUST set `HUMANIZE`, `HUMANIZE_TARGET`, `HUMANIZE_WORKSPACE` and `PWD` on the agent
it runs, over any value the environment it was started with holds.

## 5. Files

### 5.1. Mirror records

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| `<shadows>/<sha16>.json` | a cog beginning to use a mirror | umask mode | JSON, Section 5.1.3 | each begin, by atomic replacement | never by `coganchor` |
| `<shadows>/<sha16>.journal` | cogs using the mirror | `0600` | not specified | while the mirror is used | never by `coganchor` |
| `<shadows>/<sha16>.live` | cogs using the mirror | `0600` | empty | while the mirror is used | never by `coganchor` |

**5.1.1** `<shadows>` MUST be the directory `HUMANIZE_SHADOWS` names where it is set, and
`<state>/shadows` otherwise.

**5.1.2** For each mirror on the harness machine, `<shadows>` MUST hold `<sha16>.json`, `<sha16>`
the first 16 lowercase hexadecimal digits of the SHA-256 of the mirror's absolute path.

**5.1.3** `<sha16>.json` MUST be a JSON object of exactly the keys `shadow` (string, the absolute
path of the mirror) and `target` (string, the target it mirrors, without its options), written by
atomic replacement each time a cog begins to use the mirror.

**5.1.4** `<sha16>.journal` MUST be the file in which every cog using the mirror appends what it
changes in what it knows of the mirror's files, under an exclusive `flock` held while it changes
the mirror; its content is not specified by this protocol, save that every process using the
mirror reads and writes it alike.

**5.1.5** `<sha16>.live` MUST be an empty file on which each cog using the mirror holds a shared
`flock` for the life of its turn; a cog that begins while no other holds it MUST empty the journal.

**5.1.6** `coganchor` MUST NOT remove the files of Section 5.1 when it removes the mirror they
describe; the user MAY delete them while no cog runs.

**5.1.7** Where `HUMANIZE_SHADOWS` is unset and `<state>/shadows` does not exist, a directory
`~/.cache/humanize/shadows` MUST be read as `<state>/shadows`, moved there by a rename, or across
file systems by a copy renamed into place and the original removed; `coganchor` MUST NOT merge it
into a `<state>/shadows` that exists, and MUST leave it where it is where it cannot be moved.

### 5.2. Staged credentials

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| `<tmp>/hmz.<pid>-<16 hex>-<8 hex>/` | `coganchor internal cred` on Linux | `0700`, files `0600` | copies `<n>.<name>` | each read of a changed credential | the staging process ends |

**5.2.1** `coganchor internal cred` MUST stage the copies of Section 7.2 of [COGANCHOR] in
`<tmp>/hmz.<pid>-<16 hexadecimal digits>-<8 hexadecimal digits>/`, made with mode `0700` and
never opened where it exists, as files `<n>.<name>` of mode `0600` no larger than 1 048 576 bytes
each, `<pid>` the staging process.

**5.2.2** It MUST remove that directory when the staging process ends, and MUST remove every such
directory of the user whose `<pid>` no longer runs before it makes another.

### 5.3. ssh connection sharing

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| `<sdir>/hmz-ssh-<uid>/` | the first `ssh` sharing a connection | `0700` | control sockets | each connection | never by `coganchor` |

**5.3.1** Unless `HUMANIZE_SSH_REUSE` turns it off, every `ssh` a cog runs to one destination with
one set of options MUST share one master connection, kept for 120 seconds after its last use, whose
control socket is `<sdir>/hmz-ssh-<uid>/%C`, or `%C-<8 hexadecimal digits>` where the target
has options, the suffix the first 8 hexadecimal digits of a SHA-256 of those options.

**5.3.2** `<sdir>` MUST be `XDG_RUNTIME_DIR` where set, else `<tmp>`, where the longest control
socket path under it is at most 103 bytes, and `/tmp` otherwise where `/tmp` is writable.

**5.3.3** `coganchor` MUST NOT share connections where that directory is not a directory owned by
the user that no other user is permitted to read, write or enter, and MUST NOT remove it.

### 5.4. The docker ssh shim

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| `<mdir>/docker-ssh/<digest>/ssh` | a cog using a docker endpoint over ssh with options | `0700`, directory `0700` | shell script | by atomic replacement where its content differs | never by `coganchor` |

**5.4.1** For a docker `ssh://` endpoint with options, a cog MUST write `<mdir>/docker-ssh/<digest>/ssh`,
`<digest>` the first 16 lowercase hexadecimal digits of the SHA-256 of the quoted options, a
`/bin/sh` script that removes its own directory from `PATH` and runs `ssh` with those options and
its own arguments, and MUST put that directory first on the `PATH` of that `docker`.

**5.4.2** `<mdir>` MUST be made with mode `0700` and refused where it is not a directory, is not
owned by the user, or is writable by its group or by others.

### 5.5. The binary on a target

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| `<cache>/coganchor-<digest16>` | a cog reaching the target | `0700` | the build for the target's platform | once per build | untouched for more than 14 days, at a later copy |
| `<cache>/coganchor-<digest16>.hmz-<pid>-<n>.tmp` | a copy in progress | `0700` | partial binary | during the copy | renamed into place |

**5.5.1** `<cache>/coganchor-<digest16>`, `<digest16>` the first 16 lowercase hexadecimal digits
of the SHA-256 of its content, MUST be the build of Section 3.2.7 for the platform the target's
`uname -sm` reports, copied there through the standard input of a `/bin/sh` script, with umask
`077`.

**5.5.2** `coganchor` MUST make `<cache>` where it is missing; in a docker container whose target
names a user, it MUST give `<cache>` mode `0700` and refuse a `<cache>` that is a symbolic link or
not owned by that user.

**5.5.3** A binary of that name that is a regular file owned by the user, of the build's size and,
where the target has `sha256sum` or `shasum`, of its digest, MUST be kept and only have its
modification time set; any other MUST be written to
`<cache>/coganchor-<digest16>.hmz-<pid>-<n>.tmp`, checked as above and renamed into place,
and one that fails the check MUST be removed and fail the session with `coganchor: what arrived at
<path> is not coganchor-<digest16>`.

**5.5.4** Each time it copies a binary to a `<cache>`, `coganchor` MUST remove every file of that
`<cache>` named `coganchor-*` whose modification time is more than 14 days ago.

**5.5.5** The user MAY delete `<cache>` while `coganchor` is not running on that target.

### 5.6. Mirrors and files written on a target

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| `<mirrors>/<sha16>/` on a harness machine | a harness placed there | umask mode | mirror of the workspace | while a harness uses it | never by `coganchor` |
| `<file>.hmz-fetch` in a mirror | a fetch of `<file>` | umask mode | partial content | during the fetch | renamed into place |
| `<file>.hmz-<pid>-<n>.tmp` beside a file | an anchor's `write` | umask mode | the file's new content | each write | renamed over the file; removed where the write fails |

**5.6.1** A mirror on a harness machine that is not the machine placing the harness MUST be at
`<mirrors>/<sha16>/`, `<sha16>` 16 lowercase hexadecimal digits of a SHA-256 of the workspace, the
path on the env machine and the env machine; `coganchor` MUST NOT remove it, and the user MAY
delete it while no harness uses it.

**5.6.2** On every harness machine holding a mirror, the cog MUST write the records of Section 5.1.

**5.6.3** A killed anchor MAY leave a `<file>.hmz-<pid>-<n>.tmp`; the user MAY delete it at
any time.

### 5.7. Directories a fence makes

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| the fence's `tmp`, where missing | a fenced program | `0700` | the program's temporary files | the program starts | never by `coganchor` |
| missing directories of `~` the fence permits writing | a fenced program | `0700` | directories | the program starts | never by `coganchor` |

**5.7.1** `coganchor` MUST make each missing directory of Section 5.7 with mode `0700` as Section
6.2.5 of [COGANCHOR] states, and MUST NOT remove it.

### 5.8. A host's files

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| `--socket` | `coganchor host` | `0600` | Unix-domain socket | the host starts | the worker ends |
| `--record` | `coganchor host` | `0600` | JSON, Section 3.9.10 of [COGANCHOR] | the worker starts and each change of state, by atomic replacement | never by `coganchor` |
| `<record>.lock` | `coganchor host` | `0600` | empty; a lock | never written | never by `coganchor` |

**5.8.1** `coganchor host` MUST write the files of Section 5.8 as Section 3.9 of [COGANCHOR] states,
and MUST NOT make the directories that hold them.

## 6. Listening Sockets

**6.1** `coganchor` MUST open exactly the listeners of the following table:

| Opened by | Address | Port or path | Transport | Security | Admitted | While |
| --- | --- | --- | --- | --- | --- | --- |
| `coganchor internal fence` | `127.0.0.1` | any free port | TCP, HTTP proxy | none | the fenced program | a fence with `online` false holds |
| `coganchor internal fence` under bubblewrap | the network namespace's loopback; Unix domain | the proxy's port and each `listen` port; `<dir>/out-<port>.sock`, `<dir>/in-<port>.sock` | TCP; stream | none | the fenced program; the user | a fence that cuts the network holds under bubblewrap |
| `coganchor cog` | loopback | one free port per destination | TCP | none | the agent | a session under `--net remote` |
| `coganchor anchor --listen` | `--listen`'s host, `127.0.0.1` by default | `--listen`'s port, `0` any free port | TCP | TLS 1.3, server certificate only, key proof | holders of the token | it runs |
| `coganchor broker` | `--listen`'s host, `0.0.0.0` by default | `--listen`'s port, `0` any free port | TCP | none | any TCP client | it runs |
| `coganchor anchor --peer`, `coganchor cog` with a `peer://` target | every interface | the port said in `at` | TCP | none until the greeting; then TLS 1.3 | the other half | `punch` seconds of a meeting |
| `ssh` a cog runs | Unix domain | `<sdir>/hmz-ssh-<uid>/%C[-<8 hex>]` | stream | none | the user (file mode) | sharing is on |
| `coganchor host` | Unix domain | `--socket` | stream | none | the user (file mode and peer's user id) | its worker runs |

**6.2** Under `--net remote`, a cog MUST, for each destination the agent process itself connects
to other than a loopback, link-local or unspecified address or one `--net-allow` names, listen on a
free loopback port and carry each connection accepted there to that destination from the env
machine (Section 4.8 of [COGANCHOR]).

**6.3** `coganchor anchor --listen` on an address other than loopback without a token MUST NOT
listen (Section 3.4.5 of [COGANCHOR]).

## 7. Outbound Connections

**7.1** `coganchor` MUST connect to exactly the destinations of the following table:

| Destination | Port | Protocol | Opened by | Trigger |
| --- | --- | --- | --- | --- |
| `<host>:<port>` of a `tcp://` target | the target's | TCP, then TLS 1.3 | `cog` | a session on that target |
| `<host>:<port>` of a meeting | the meeting's | TCP, lines of Section 5 of [COGANCHOR] | `cog` with a `peer://` target; `anchor --peer` | a meeting |
| every address of the other half | the other half's `at` and seen ports | TCP | both halves of a meeting | `punch` seconds |
| `host`:`port` of a `connect` request | the request's | TCP | `anchor` | a `connect` (Section 4.8 of [COGANCHOR]) |
| a destination the fence's `hosts` permits, or the upstream proxy | the request's; the proxy's | TCP | `internal fence` | a fenced program's proxy request |
| the host of an `ssh` target or docker `ssh` endpoint | 22, or the port given | ssh | `cog`, through `ssh` | a session on that target |
| a docker endpoint | the endpoint's | docker's | `cog`, through `docker` | a session on a `docker://` target |

**7.2** A cog MUST try each address a `tcp://` target's host resolves to, each for 30 seconds, and a
meeting's half MUST wait at most 120 seconds at the broker for the other.

**7.3** A session on a `peer://` target MUST open a TCP connection to the broker named, then, where
the two halves can, a direct TCP connection between them opened from both sides during the same
`punch` seconds, the broker carrying the bytes where they cannot (Section 5 of [COGANCHOR]).

## 8. Programs coganchor Starts

**8.1** `coganchor` MUST start exactly the programs of the following table, each with an argument
vector and no shell between, but where the table names `/bin/sh`:

| Program | Started by | Machine | Trigger |
| --- | --- | --- | --- |
| `<program>` | `cog`, `internal fence`, `internal cred` | this machine; under `cog`, its commands on the target | the mode runs it |
| `<program> <args>…` | `host` | this machine | the host starts, as its worker; the worker ends with a status other than 0, as its settle run |
| `/usr/bin/sandbox-exec -D<NAME>=<path>… -p <profile> -- <program> <args>…` | `internal fence` | macOS | a fence |
| `<bwrap> --ro-bind / / --die-with-parent [--unshare-net] -- <bwrap> --version` | `internal fence`, `internal able` | Linux | asked once per process, whether `bwrap` starts |
| `<bwrap> --die-with-parent --info-fd <fd> <mounts>… [--unshare-net] -- <program> <args>…` | `internal fence` | Linux | a fence under bubblewrap |
| `coganchor internal fence --relay <dir> -- <program> <args>…` | `internal fence` inside `bwrap` | Linux | a fence under bubblewrap that cuts the network |
| `coganchor internal fence --policy … -- <command>` | `anchor` | the target | an `exec` with a `fence` |
| `coganchor anchor --stdio --export <export>…` | `cog` | this machine for `local`; the target through the carrier | a session on a target other than `tcp://` and `peer://` |
| `ssh <target options>… -T -o BatchMode=no -o ServerAliveInterval=30 [<sharing>] [-p <port>] <login> 'exec <words>…'` | `cog` | this machine | an `ssh://` target |
| `[env -u DOCKER_HOST -u DOCKER_CONTEXT -u DOCKER_TLS -u DOCKER_TLS_VERIFY -u DOCKER_CERT_PATH] docker (--host <host> \| --context <name>) [--tlsverify --tlscacert … --tlscert … --tlskey …] exec -i [-u <user>] [-e <NAME=VALUE>]… <container> [<exec words>…] <argv>…` | `cog` | this machine | a `docker://` target |
| `container exec -i <container> <argv>…` | `cog` | this machine | an `apple-container://` target |
| `srun --jobid=<job> --overlap --nodes=1 --ntasks=1 --unbuffered --quiet --export=HOME,USER --chdir=/ <argv>…` | `cog` | this machine | a `slurm://` target |
| `/bin/sh -c 'exec uname -sm'` | `cog` | the target, through the carrier | once per target per process |
| `/bin/sh -c '<install script>' coganchor` | `cog` | the target, through the carrier | a binary to copy (Section 5.5) |

**8.2** `<bwrap>` MUST be `bwrap` on `PATH`, else the first of `/usr/bin/bwrap`,
`/usr/local/bin/bwrap` and `/bin/bwrap` that exists; `<mounts>` MUST be those of Section 6.4.4 of
[COGANCHOR].

**8.3** Over `ssh`, the argument vector MUST be quoted into one remote command beginning `exec`,
each word quoted so the login shell there reads it back into the same word; over `docker exec`,
`container exec` and `srun` it MUST be passed word for word. `<target options>` MUST be the
target's options as `-o KEYWORD=VALUE`, and `F` as `-F VALUE`, in the order written, ahead of
`coganchor`'s own.

**8.4** `<sharing>` MUST be `-o ControlMaster=auto -o ControlPersist=120 -o ControlPath=<dir>/%C[-<8
hex>]` as Section 5.3 states, and nothing where sharing is off.

**8.5** A started anchor that does not end within 5 seconds of being told to MUST be killed.

**8.6** Every program a cog started for a session MUST end with that session, but as Section
8.2.5 of [COGANCHOR] permits.

## 9. Security Considerations

This section states no requirement of its own. It names the properties stated elsewhere in this
document on which the security of a user's machine and work depends.

- **Secrets in the environment.** A token reaches a local anchor in `HUMANIZE_TOKEN` and never on a
  command line; any process of the same user that can read another's environment can read it
  (Section 4.2).
- **What is exposed.** `coganchor broker` listens on every interface by default and admits anyone,
  carrying only TLS it cannot read; `coganchor anchor --listen` beyond loopback requires a token
  (Section 6).
- **Files.** Staged credentials live in memory, in a directory of mode `0700` with files of mode
  `0600`, removed with their process and swept after a killed one (Section 5.2). The ssh control
  directory and the machine directory are refused where another user can write them (Section
  5.3.3 and Section 5.4.2).
- **The binary on a target.** A binary is named by its digest and checked against it where the
  target can, so a cut stream or a file left by somebody else is never what runs (Section 5.5.3).
- **Proxies.** A fenced program reaches beyond the machine only through the fence's proxy, which
  itself goes through the upstream proxy the environment names (Section 3.2.12).

## 10. References

### 10.1. Normative References

- **[RFC2119]** Bradner, S., "Key words for use in RFCs to Indicate Requirement Levels", BCP 14, RFC
  2119, March 1997, <https://www.rfc-editor.org/info/rfc2119>.
- **[RFC8174]** Leiba, B., "Ambiguity of Uppercase vs Lowercase in RFC 2119 Key Words", BCP 14, RFC
  8174, May 2017, <https://www.rfc-editor.org/info/rfc8174>.
- **[COGANCHOR]** "The Humanize Protocol: coganchor", [`coganchor.md`](coganchor.md).
- **[CONCEPTS]** "The Humanize Protocol: Concepts", [`../concepts.md`](../concepts.md).
