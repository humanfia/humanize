# The Humanize Protocol: coganchor

## Abstract

This document specifies the program `coganchor` as the programs that start it and the machines it
talks to observe it: its command lines, the wire its halves speak to each other, the wire of its
broker, the fences it holds around a program, the credentials it answers a program with, and the
behaviour of a mirrored session and of a serving half.

## Status of This Document

This document is one of the documents of the Humanize Protocol, which [README](../README.md)
lists. It is normative. It is cited by the tag [COGANCHOR].

## Table of Contents

- [1. Introduction](#1-introduction)
- [2. Terminology](#2-terminology)
- [3. The Command Line](#3-the-command-line)
  - [3.1. Synopsis](#31-synopsis)
  - [3.2. Rules common to every mode](#32-rules-common-to-every-mode)
  - [3.3. `coganchor cog`](#33-coganchor-cog)
  - [3.4. `coganchor anchor`](#34-coganchor-anchor)
  - [3.5. `coganchor broker`](#35-coganchor-broker)
  - [3.6. `coganchor internal fence`](#36-coganchor-internal-fence)
  - [3.7. `coganchor internal cred`](#37-coganchor-internal-cred)
  - [3.8. `coganchor internal able`](#38-coganchor-internal-able)
  - [3.9. `coganchor host`](#39-coganchor-host)
- [4. The Session Wire](#4-the-session-wire)
  - [4.1. Carriers](#41-carriers)
  - [4.2. Frames](#42-frames)
  - [4.3. Exchanges and streams](#43-exchanges-and-streams)
  - [4.4. Strings and paths](#44-strings-and-paths)
  - [4.5. The handshake](#45-the-handshake)
  - [4.6. Operations](#46-operations)
  - [4.7. `exec`](#47-exec)
  - [4.8. `connect`](#48-connect)
  - [4.9. Errors](#49-errors)
  - [4.10. TLS and proofs](#410-tls-and-proofs)
- [5. The Broker Wire](#5-the-broker-wire)
  - [5.1. Lines](#51-lines)
  - [5.2. A meeting](#52-a-meeting)
  - [5.3. The punched greeting](#53-the-punched-greeting)
  - [5.4. Limits](#54-limits)
- [6. Fences](#6-fences)
  - [6.1. The fence object](#61-the-fence-object)
  - [6.2. What a fence permits](#62-what-a-fence-permits)
  - [6.3. Backends](#63-backends)
  - [6.4. Carve-outs](#64-carve-outs)
  - [6.5. The network](#65-the-network)
  - [6.6. The environment of a fenced program](#66-the-environment-of-a-fenced-program)
  - [6.7. A fence drawn on the target](#67-a-fence-drawn-on-the-target)
- [7. Credentials](#7-credentials)
  - [7.1. Answering paths](#71-answering-paths)
  - [7.2. Staged copies](#72-staged-copies)
  - [7.3. Refreshing sign-ins](#73-refreshing-sign-ins)
  - [7.4. Credentials on the target](#74-credentials-on-the-target)
- [8. Mirrored Sessions](#8-mirrored-sessions)
  - [8.1. Platforms](#81-platforms)
  - [8.2. Programs, files and network](#82-programs-files-and-network)
  - [8.3. What the agent sees](#83-what-the-agent-sees)
  - [8.4. Propagation and consistency](#84-propagation-and-consistency)
  - [8.5. Limits](#85-limits)
  - [8.6. Guarding a mirror directory](#86-guarding-a-mirror-directory)
- [9. Serving a Target](#9-serving-a-target)
- [10. Security Considerations](#10-security-considerations)
- [11. References](#11-references)
  - [11.1. Normative References](#111-normative-references)

## 1. Introduction

`coganchor` is one program with three parts: the cog, which runs beside an agent on its harness
machine; the anchor, which runs on the machine the work lands on and serves the cog's requests; and
the broker, which introduces the two where neither can dial the other. It also holds a program
apart from the process that starts it, as a host whose life outlives that process. It carries internal
modes that hold a program to a fence, answer a program's credential paths from an account, and
report what a machine can fence. Any program that starts `coganchor`, or speaks to one of its
parts, depends on the interfaces this document states.

In scope: the command lines of every mode, their exit statuses and the texts they write; the
session wire, version 1, between a cog and an anchor; the broker's wire; the fence object and how a
fence is held; how credential paths are answered; the observable behaviour of a mirrored session
and of a serving half; and the socket, record and lifetime of a host.

Out of scope, and specified where cited:

- The variables `coganchor` reads and sets, the files it writes, the sockets it opens and the
  programs it starts ([COGANCHOR-RUNTIME]).
- Which grant, account and target a session is given, and where its harness runs, which a program
  that starts `coganchor` decides.

The key words "MUST", "MUST NOT" and "MAY" in this document are to be interpreted as described in
BCP 14 [RFC2119] [RFC8174] when, and only when, they appear in all capitals, as shown here.

The conventions for numbering and citation are those of [README](../README.md).

## 2. Terminology

**2.1** **Harness machine**, **env machine**, **target**, **serving half**, **mirror**,
**mirrored session**, **native harness** and **carried harness** carry the meanings of Section 6.1
of [CONCEPTS];
the **target spellings** are those of Section 6.2 of [CONCEPTS].

**2.2** The **cog** is a process of `coganchor cog`. The **anchor** is a process of `coganchor
anchor`, the serving half. The **broker** is a process of `coganchor broker`.

**2.3** A **session link** is one connection between a cog and an anchor, carrying the session
wire of Section 4. The cog is its **client**.

**2.4** An **export** maps a **virtual path**, the path a client names, onto a **real path**, a
directory on the anchor's machine. An export written `VIRTUAL` alone has the same real path.

**2.5** A **fence** is the set of paths and hosts a program and every process it starts can still
reach, written as the object of Section 6.1. A **carve-out** is a path to which a fence gives less
access than to the path above it.

**2.6** A **meeting** is `TICKET@HOST:PORT`: a ticket naming one introduction at the broker that
listens at `HOST:PORT`. A **ticket** is a secret text; a fresh one is 16 random bytes as 32
lowercase hexadecimal digits. The **meeting name** of a ticket is the lowercase hexadecimal SHA-256
of the bytes `hmz-anchor ticket`, a NUL byte, and the ticket.

**2.7** The **binding** of a session link carried inside TLS is the SHA-256 of the DER encoding of
the `SubjectPublicKeyInfo` of the anchor's certificate in that TLS session.

**2.8** **Loopback** is `127.0.0.1`, `::1` and the name `localhost`.

**2.9** A **switch value** is a value compared after removing surrounding white space and
lower-casing its letters.

**2.10** A **host** is a process of `coganchor host`. Its **worker** is the program it runs, and
its **starter** the process that ran `coganchor host`. The **host socket** is the socket
`--socket` names, and the **host record** the file `--record` names.

## 3. The Command Line

### 3.1. Synopsis

```text
coganchor cog [<options>] [--] <program> [<args>...]
coganchor cog [<options>] --check
coganchor anchor --export <virtual>[:<real>]... (--stdio | --listen [<host>:]<port>
                 | --peer <ticket>@<host>:<port>) [--token <secret> | --token-file <file>]
                 [--log-level <level>]
coganchor broker [--listen [<host>:]<port>] [--punching <seconds>] [--log-level <level>]
coganchor internal fence (--policy (<json> | @<path>) [--sandbox <backend>] | --relay <dir>)
                         [--] <program> [<args>...]
coganchor internal cred (--map <from>=<to> | --keep <from>=<to>)... [--] <program> [<args>...]
coganchor internal able [--policy (<json> | @<path>)] [--sandbox <backend>]
coganchor host --socket <path> --record <path> [--stop-wait <seconds>] [--log-level <level>]
               [--] <program> [<args>...]
coganchor --version
coganchor [<mode>] -h | --help
```

Every mode also takes `--no-ssh-reuse`, before or after the mode (Section 3.2.11).

### 3.2. Rules common to every mode

**3.2.1** `coganchor` MUST have exactly the modes `cog`, `anchor`, `broker`, `host` and `internal`, and
`internal` exactly the modes `fence`, `cred` and `able`. No mode, or a mode it does not have, MUST
be a usage error.

**3.2.2** A usage error MUST write its reason to standard error and exit with status 2.

**3.2.3** `coganchor --version` MUST write `coganchor <version>` and a line feed to standard
output and exit with status 0, `<version>` being the version of hmz it was built with.

**3.2.4** The help of `coganchor` MUST list `cog`, `anchor`, `broker` and `host`, and MUST NOT
list `internal`.

**3.2.5** A failure of `cog`, `anchor`, `broker` and `host` that ends the process with status 1 MUST write
`hmz: <reason>` and a line feed to standard error.

**3.2.6** The log level of `cog`, `anchor`, `broker` and `host` MUST be `--log-level` where given,
else `info` for `broker` and `warning` for `cog`, `anchor` and `host`.

**3.2.7** A log line MUST be written to standard error as `<YYYY-MM-DD HH:MM:SS,mmm> hmz <LEVEL>
<message>`, the time local, `<LEVEL>` one of `DEBUG`, `INFO`, `WARNING` and `ERROR`.

**3.2.8** `--log-level` MUST take exactly `debug`, `info`, `warning` and `error`; any other value
MUST be a usage error.

**3.2.9** The modes MUST exit with the statuses of the following table, and no other:

| Status | Condition |
| --- | --- |
| the program's own | `cog`, `internal fence` and `internal cred` ran their program; a program ended by a signal gives 128 plus the signal's number; the host of `host` once its worker ended (Section 3.9.11) |
| 0 | `--version` or a help was written; `cog --check` answered; `anchor` served until its connection ended or it was interrupted; `broker` was interrupted with `SIGINT`; `internal able` answered; `host` is listening apart from its starter (Section 3.9.2) |
| 1 | a connection, protocol, operating-system or value error (Section 3.2.5); `host` found its record held (Section 3.9.3) |
| 2 | a usage error |
| 126 | `internal fence` cannot put up the fence (Section 3.6.4) |
| 127 | `internal fence` cannot run its program; `cog --native` found no such program on the target |
| 130 | `cog` was interrupted from the keyboard |

**3.2.10** A secret MUST NOT be read from a command line where a file can carry it: a process that
starts `coganchor` with a token MUST pass it as `--token-file <file>`, a file only the user can
read or a descriptor `/dev/fd/<n>` it inherits, and never as `--token` nor in its environment
(Section 9.6).

**3.2.11** `--no-ssh-reuse`, given before or after the mode, MUST make every `ssh` command
`coganchor` runs open a connection of its own, sharing none ([COGANCHOR-RUNTIME]); without it,
`coganchor` shares them. An option of any mode MUST NOT be read from an environment variable.

### 3.3. `coganchor cog`

**3.3.1** `coganchor cog` MUST run `<program>` with its work landing on the target `--target`
names, as Section 8 states, and MUST take exactly the options of the following table:

| Option | Value | Repeatable | Default | Meaning |
| --- | --- | --- | --- | --- |
| `--target` | a target spelling | no | `local` | where the work lands |
| `--harness` | `local`, `same`, or a target spelling | no | `local` | where the harness runs; `same` is the target |
| `--broker` | a host name or address | no | empty | where the two machines of a session whose harness and target differ meet |
| `--workspace` | a path | no | the working directory | the workspace as the target names it |
| `--remote-path` | a path | no | none | the directory standing in for the target's copy of the workspace |
| `--shadow` | a path | no | the workspace | the mirror directory on the harness machine |
| `--local-path` | a path | yes | none | a path answered by the harness machine |
| `--local-exec` | a path | yes | none | a program run on the harness machine |
| `--redirect` | `FROM=TO`, two absolute paths | yes | none | answer `FROM` with `TO` |
| `--chdir` | a path | no | the workspace | where the agent starts |
| `--private` | a variable name | yes | none | a variable not passed to commands run on the target |
| `--net` | `local` or `remote` | no | `local` | where the agent's own TCP connections leave from |
| `--net-allow` | `HOST[:PORT]` | yes | none | a destination whose connections leave from the harness machine under `--net remote` |
| `--token` | a secret | no | none | the secret the serving half expects |
| `--token-file` | a file | no | none | a file holding that secret, read verbatim; it wins over `--token` |
| `--force` | none | no | off | use the mirror directory even where Section 8.6.1 refuses it |
| `--native` | none | no | off | run the program installed on the target instead of the harness machine's |
| `--hush` | a variable name | yes | none | under `--native`, a file of the program's home not carried to the target |
| `--project` | `NAME=DIR`, `DIR` absolute | yes | none | under `--native`, a project directory kept for the program |
| `--bring` | `NAME/PATH=DIR` | yes | none | under `--native`, a file brought back from the target, `NAME` a projected variable, `PATH` relative without `..`, `DIR` absolute |
| `--tell` | an absolute directory | no | empty | under `--native`, where the target's program is told its state is kept |
| `--home` | JSON | no | none | the program's virtual home (Section 3.3.6) |
| `--installs` | a shell line | no | empty | under `--native`, the line that installs what the program needs on the target |
| `--fence` | JSON | no | none | the fence the agent is held to (Section 6.1) |
| `--check` | none | no | off | ask the target what it is and run nothing |
| `--log-level` | a level | no | Section 3.2.6 | the log level |

**3.3.2** `coganchor cog` with neither a program nor `--check` MUST be a usage error.

**3.3.3** The following MUST be usage errors of `coganchor cog`: a `--target` or `--harness` that
is not a target spelling; `--native` with a harness machine other than `local`; a `peer://` target
with `--harness` other than `local`; a `tcp://` target with a harness machine other than `local`; a
`--net` other than `local` and `remote`; a `--redirect` whose sides are not both absolute; a
`--hush` that is empty or holds `=`; a `--project` whose name is empty or holds `=` or whose
directory is not absolute; a `--tell` that is not absolute; a `--bring` that breaks the grammar of
Section 3.3.1; a `--home` or `--fence` that is not the object Section 3.3.6 or Section 6.1 states;
and, for a `--fence` that is not open, one with no `drawn` rules, one with a harness machine other
than `local`, and one whose `online` is false under `--net remote`.

**3.3.4** `coganchor cog --check` MUST write to standard output, and nothing else, the lines:

```text
target      <target>
hostname    <hostname>
python      <python> (pid <pid>)
export      <virtual> -> <real>
workspace   <workspace> (<n> entries)
```

with one `export` line per export of the `hello` reply, in its order, `<hostname>`, `<python>`,
`<pid>`, `<virtual>` and `<real>` taken from that reply (Section 4.5.3) and written `None` where
absent, and `<n>` the number of entries a `listdir` of the workspace returns; then exit with
status 0.

**3.3.5** A token file that cannot be read MUST end `coganchor cog` with status 1.

**3.3.6** `--home` MUST be a JSON object with exactly these keys, the first seven required:
`variable`, `default`, `lodges`, `secures` (strings); `rewrites`, `private`, `made`, `kept` (lists
of strings); `outside` and `skills` (lists of two-string lists); `flag` and `keeps` (strings);
`merges` (a list of two-string lists); `records` (a list of three-string lists). Their meaning is
that of the virtual config home the caller describes, which this document does not state.

**3.3.7** A cog under `--native` MUST run the program found on the `PATH` of the login it reaches
the target as, and no other.

### 3.4. `coganchor anchor`

**3.4.1** `coganchor anchor` MUST serve the session wire of Section 4 on the exports `--export`
names, and MUST require at least one `--export` and exactly one of `--stdio`, `--listen` and
`--peer`.

**3.4.2** An `--export` MUST be `VIRTUAL[:REAL]`, split at its first `:`; one that cannot be read
MUST be a usage error.

**3.4.3** `--stdio` MUST serve one session link on standard input and standard output, and MUST
point descriptors 0 and 1 at `/dev/null` for itself and every program it starts.

**3.4.4** `--listen [<host>:]<port>` MUST serve one session link per accepted TCP connection,
inside TLS (Section 4.10), `<host>` defaulting to `127.0.0.1`, `0` meaning any free port; once
listening it MUST write `hmz internal anchor serve listening <host> <port>` and a line feed to
standard error, `<port>` the port bound.

**3.4.5** `--listen` on a host other than loopback without a token MUST write `hmz: cannot listen
on a non-loopback address without --token` and exit with status 2. A malformed address MUST be a
usage error; an address it cannot bind MUST end it with status 1.

**3.4.6** `--peer <ticket>@<host>:<port>` MUST meet one cog through the broker at `<host>:<port>`
as the half `serve` (Section 5), MUST then serve one session link inside TLS whose key is the
ticket, and MUST exit with status 0 when it ends.

**3.4.7** `--peer` given with `--token` or `--token-file` MUST write `hmz: --token cannot be given
with --peer, whose ticket is the secret` and exit with status 2.

**3.4.8** The token of `--stdio` and `--listen` MUST be `--token-file`'s content, else `--token`,
else none; an empty token MUST be read as none.

**3.4.9** Interrupted from the keyboard, `coganchor anchor` MUST stop every program and tunnel its
session links started and exit with status 0.

### 3.5. `coganchor broker`

**3.5.1** `coganchor broker` MUST hold meetings (Section 5) at the address `--listen` names,
`0.0.0.0:0` where none is given, `<host>` defaulting to `0.0.0.0` and `0` meaning any free port.

**3.5.2** Once listening it MUST write `hmz internal anchor rendezvous listening <bound> <landed>`
and a line feed to standard error, `<bound>` the address bound and `<landed>` the port bound.

**3.5.3** `--punching <seconds>` MUST be how long two halves try to reach each other directly
before the broker carries them, 4 seconds where none is given.

**3.5.4** A malformed address MUST write `hmz: malformed listen address '<value>'; expected
[HOST:]PORT` and exit with status 2; an address it cannot bind MUST end it with status 1.

**3.5.5** `coganchor broker` MUST run until it receives `SIGINT`, and MUST then exit with status 0.

### 3.6. `coganchor internal fence`

**3.6.1** `coganchor internal fence --policy <fence>` MUST run `<program>` inside the fence
`<fence>` names (Section 6), as JSON, or as `@<path>` the file holding it, and MUST exit with its
status.

**3.6.2** `--sandbox <backend>` MUST select the backend on Linux as Section 6.3.2 states, and MUST
be ignored elsewhere.

**3.6.3** `--relay <dir>` MUST be given in place of `--policy` only to the program bubblewrap
starts inside a fence that cuts the network (Section 6.5.5).

**3.6.4** Where the fence cannot be put up, it MUST write `hmz internal fence: <why>` to standard
error and exit with status 126, and MUST NOT run the program; where the program cannot be run, it
MUST exit with status 127.

**3.6.5** With no program, it MUST write ``hmz internal fence: error: no program given; try `hmz
internal fence --policy=... -- claude` `` to standard error and exit with status 2.

### 3.7. `coganchor internal cred`

**3.7.1** `coganchor internal cred` MUST run `<program>` with its paths answered as Section 7
states, and MUST exit with its status.

**3.7.2** Each `--map` and `--keep` MUST be `<from>=<to>`, split at the first `=`, both sides
absolute paths; `--keep` MAY hold `*` in `<from>`.

**3.7.3** The following MUST write a usage line and `hmz internal cred: error: <why>` to standard
error and exit with status 2: no program; a `--map` or `--keep` that is not two absolute paths;
neither `--map` nor `--keep`.

**3.7.4** On a machine other than Linux, a line that passes Section 3.7.3 MUST write `hmz internal
cred: nothing could supervise it: the tracer needs Linux` and exit with status 1, and MUST NOT run
the program.

**3.7.5** A failure to supervise the program MUST write `hmz internal cred: <why>` and exit with
status 1.

### 3.8. `coganchor internal able`

**3.8.1** `coganchor internal able` MUST write one JSON object and a line feed to standard output
and exit with status 0: `{"fs": <bool>, "net": <bool>}`, `fs` whether this machine can put up a
fence of paths and `net` whether it can put up one that also cuts the network, with the backend
`--sandbox` selects (Section 6.3.2).

**3.8.2** With `--policy`, the object MUST also hold `unheld`: why the backend that would put that
fence up cannot hold what it carves out of its grants, or `null` where it can; a policy that cannot
be read MUST put the reason it cannot in `unheld`.

### 3.9. `coganchor host`

**3.9.1** `coganchor host` MUST run `<program>` with `<args>` as its worker, apart from its starter,
and MUST hand the worker every connection made to the host socket, so that the worker outlives its
starter and any process of the user can reach it again.

**3.9.2** The host MUST run in a session of its own, with no controlling terminal, and MUST NOT be
a child of its starter. Once the host socket is bound and the worker started, `coganchor host` MUST
write `listening <pid>` and a line feed to standard output, `<pid>` the host's process id, and its
starter's process MUST exit with status 0; where it fails before, it MUST write `hmz: <reason>` and
a line feed to standard error and exit with status 1. From then on the host MUST hold `/dev/null` as
its descriptor 0, and as its descriptor 1 what its descriptor 2 refers to.

**3.9.3** The host MUST hold an exclusive `flock` on `<record>.lock` from before it binds the host
socket until it exits. Where another process holds one, `coganchor host` MUST write `hmz: <record>
is held by pid <pid>` and a line feed to standard error and exit with status 1, `<pid>` the `pid`
of the host record, and MUST NOT touch the host socket. A reader MUST take a host as running
exactly while a shared `flock` on `<record>.lock` cannot be granted.

**3.9.4** The host MUST remove whatever is at the path of the host socket and bind there a
Unix-domain stream socket of mode `0600`; it MUST fail as Section 3.9.2 states where the directory
holding it is not a directory owned by the user that no other user can write. It MUST close,
without handing it over, every connection whose peer's user id is not its own.

**3.9.5** The host MUST start the worker in a process group of its own, with `/dev/null` as its
descriptor 0, the host's descriptors 1 and 2 as its own, as its descriptor 3 one end of a
Unix-domain stream socket pair whose other end the host keeps, and no other descriptor of the host;
no variable names that descriptor to it.

**3.9.6** For each connection it accepts, the host MUST send one byte, `c`, on its end of the pair,
carrying the connection's descriptor as `SCM_RIGHTS`, and MUST then close its own copy; it MUST
NOT read or write the connection. The host MUST NOT close its end of the pair while the worker
runs.

**3.9.7** The host MUST ignore `SIGHUP` and `SIGINT`. On `SIGTERM` it MUST send `SIGTERM` to the
worker's process group, and `SIGKILL` to that group where the worker has not ended within
`--stop-wait` seconds, 20 where it is not given; a `--stop-wait` that is not a non-negative number
MUST be a usage error.

**3.9.8** The **status** of the worker MUST be its exit status, or 128 plus the number of the
signal that ended it.

**3.9.9** Once the worker ends, the host MUST close the host socket and remove its path, and MUST
send `SIGKILL` to what is left of the worker's process group. Where the worker's status is not 0,
the host MUST then run `<program>` with `<args>` once more, as the **settle run**: in a process
group of its own, with `--settle=<status>` after `<args>`, `<status>` the worker's status, without
descriptor 3, `SIGTERM` reaching it as Section 3.9.7 states; a settle run that has
not ended within 60 seconds MUST be killed with its process group.

**3.9.10** The host record MUST be a JSON object of mode `0600`, written by atomic replacement as
the worker starts and as `state` changes, holding exactly the keys `pid` (integer, the host's
process id), `worker` (integer, the process id of the worker or of the settle run; `null` while
neither runs), `started` (number, the Unix time the host started), `socket` (string, the absolute
path of the host socket), `state` (`running` while the worker runs, `settling` while the settle run
runs, `ended` once neither runs) and `status` (integer, the worker's status; `null` while it runs).

**3.9.11** Once the record reads `ended`, the host MUST exit with the worker's status. It MUST NOT
remove the host record or `<record>.lock`.

**3.9.12** While it runs, the host MUST update the modification time of the host socket, the host
record and `<record>.lock` at least once every 3600 seconds.

## 4. The Session Wire

### 4.1. Carriers

**4.1.1** A session link MUST carry the frames of Section 4.2 as they are over a pipe: the standard
streams of the anchor, started on the target directly or through `ssh`, `docker exec`, `container
exec` or `srun` ([COGANCHOR-RUNTIME]).

**4.1.2** A session link over TCP, to a `tcp://` target or met through a broker for a `peer://`
target, MUST carry the frames inside TLS as Section 4.10 states, and over a pipe the frames MUST
NOT be inside TLS.

**4.1.3** The protocol version MUST be 1.

### 4.2. Frames

**4.2.1** A frame MUST be a 16-byte header followed by `payload` bytes:

| Offset | Size | Encoding | Field |
| --- | --- | --- | --- |
| 0 | 4 bytes | unsigned, little-endian | `payload`: the number of bytes after the header |
| 4 | 4 bytes | unsigned, little-endian | `meta_len`: the number of bytes of metadata |
| 8 | 8 bytes | unsigned, little-endian | the message id |
| 16 | `meta_len` bytes | UTF-8 JSON | the metadata, a JSON object |
| 16 + `meta_len` | `payload` − `meta_len` bytes | opaque | the body |

**4.2.2** A header whose `meta_len` exceeds `payload`, or whose `payload` exceeds 1 073 741 824
bytes, MUST be refused as malformed, and so MUST metadata that is not a JSON object.

**4.2.3** The metadata MUST hold the key `k`, written last, naming the kind of the frame: `q` a
request, `r` a reply, `e` an error, `c` a chunk, `z` an end. A frame of another kind MUST be
refused as malformed.

**4.2.4** A stream that ends between frames MUST end the session link cleanly; one that ends
inside a frame MUST be a protocol error.

### 4.3. Exchanges and streams

**4.3.1** Every frame of one exchange MUST carry the message id of the request that opened it. A
request (`q`) MUST open an exchange, and exactly one reply (`r`) or error (`e`) MUST close it.

**4.3.2** Between them, either side MAY send chunks (`c`) on the exchange, and MUST mark a
direction finished with an end (`z`). A chunk and an end MUST name their stream as `s`: `0`
standard input, `1` standard output, `2` standard error, `3` data; one that names none MUST be
read as `3`.

**4.3.3** A side MUST split a large payload into chunks of at most 65 536 bytes of body.

**4.3.4** A chunk or end for an exchange that is not open MUST be dropped. A reply or error that the
anchor receives MUST be ignored.

### 4.4. Strings and paths

**4.4.1** A string in metadata MUST be a JSON string. A path that is not UTF-8 MUST cross the wire
with each byte `0xXX` that cannot be decoded written as the lone surrogate `\udcXX`, and MUST be
turned back into those bytes at the operating system.

**4.4.2** Both sides MUST compare paths after removing a leading `/private` where it names
`/private/etc`, `/private/tmp` or `/private/var` as whole segments, and after full Unicode case
folding where the target's platform is `darwin`.

**4.4.3** A virtual path MUST be absolute; `.` and empty segments MUST be dropped and `..` collapsed
before it is matched against an export, and a leading `//` of exactly two slashes kept.

**4.4.4** The platforms a target MUST say are `darwin` and `linux`, and the platform whose file
system ignores case MUST be `darwin` alone.

### 4.5. The handshake

**4.5.1** The first request of a client MUST be `hello`, with `version` 1 and, over a pipe, `token`
where it has one, or, inside TLS, `proof` (Section 4.10.4).

**4.5.2** The anchor MUST answer every request but `hello`, until a `hello` is accepted, with
`EACCES` `not authenticated`, unless no token or ticket is held, in which case it MUST accept
requests from the first frame.

**4.5.3** An accepted `hello` MUST be answered with a reply of these keys:

| Key | JSON type | Meaning |
| --- | --- | --- |
| `version` | integer | `1` |
| `hostname` | string | the anchor machine's host name |
| `platform` | string | `darwin` or `linux` |
| `python` | string | `coganchor <version>` |
| `pid` | integer | the anchor's process id |
| `exports` | array of objects | each export as `{"virtual": <path>, "real": <path>}`, longest virtual path first |
| `fence` | object | `{"fs": <bool>, "net": <bool>}`, as Section 3.8.1 with no `--sandbox` |
| `resize` | boolean | `true`: the anchor serves `resize` |
| `hold` | boolean | `true`: the anchor serves `hold` |
| `proof` | string or null | inside TLS alone: the anchor's proof (Section 4.10.5) |

**4.5.4** A `hello` whose token or proof is not the one held MUST be answered with `EACCES`
`invalid token`, and one whose `version` is not 1 with `EPROTO` `client speaks protocol <version>,
this Humanize speaks 1`; either MUST close the session link. A `hello` repeated after one was
accepted MUST be answered again.

**4.5.5** A client MUST end the session with `the target speaks protocol <version>, this Humanize
speaks 1` where the reply's `version` is not 1, and with `the serving half at <target> did not
prove the token` where, inside TLS, the reply's `proof` is not the anchor's proof.

**4.5.6** A client MUST NOT ask `resize` or `hold` of an anchor whose `hello` reply does not hold
that key `true`, and MUST read a reply with no `fence` object as an anchor that can fence nothing.

### 4.6. Operations

**4.6.1** The anchor MUST serve exactly the operations of the following table, named in the
request's `op`. Every path key MUST be a virtual path resolved through the exports (Section 9).

| `op` | Request keys | Frames on the exchange | Reply |
| --- | --- | --- | --- |
| `hello` | `version`, `token` or `proof` | none | Section 4.5.3 |
| `listdir` | `path` | none | `entries`: one object per entry, in the directory's order, as `stat` describes it plus `name`; `mode` and `mtime_ns` of the directory |
| `stat` | `path` | none | `kind` (`dir`, `link`, `file`, `other`), `mode`, `size`, `mtime_ns`, and `target` for a link; a final link is not followed |
| `read` | `path` | the anchor sends the content as chunks on stream 3 | `size`, `mode`, `mtime_ns` of the file as opened |
| `write` | `path`; `mode` optional | the request's body, then client chunks on stream 3, then the client's end | the written file as `stat` describes it |
| `mkdir` | `path`; `mode` (default `0o777`); `parents` | none | `{}` |
| `rmdir` | `path` | none | `{}` |
| `unlink` | `path` | none | `{}` |
| `rename` | `src`, `dst`; `replace` optional | none | `{}` |
| `symlink` | `path`, `target` | none | `{}` |
| `link` | `src`, `dst` | none | `{}` |
| `readlink` | `path` | none | `target` |
| `chmod` | `path`, `mode` | none | `{}` |
| `truncate` | `path`, `size` | none | `{}` |
| `utime` | `path`; `atime_ns`, `mtime_ns`, each integer or null | none | `{}` |
| `exec` | Section 4.7 | Section 4.7 | `exit_code` or `signal` |
| `signal` | `target`, `sig` | none | `{}` |
| `resize` | `target`, `rows`, `cols` | none | `{}` |
| `hold` | `target`, `held` | none | `{}` |
| `connect` | `host`, `port` | Section 4.8 | `{}` |

**4.6.2** `mkdir` with `parents` true MUST make every missing directory above the path and MUST
NOT fail where the path is already a directory.

**4.6.3** `rename` with `replace` present and false MUST fail with `EEXIST` where `dst` exists, and
otherwise MUST replace `dst`.

**4.6.4** `link` MUST link to what a symbolic link at `src` names. `chmod` MUST apply `mode` masked
to `0o7777`. `utime` with both times null MUST set both to now, and with one null MUST keep that
time.

**4.6.5** `read` of a directory MUST fail with `EISDIR`. The reply of `read` MUST describe the
file as it was when opened, whatever happens to it while it is sent.

**4.6.6** `write` MUST land the content on a sibling file `<real>.hmz-<pid>-<n>.tmp` and
rename it over the path on the client's end, so that the path holds the old content or the new and
no other; MUST follow a symbolic link at the path; MUST make the directories above it; MUST give
the file `mode` where given, else the mode the path already had; and MUST remove the sibling where
the write fails or the session link ends first.

**4.6.7** `signal`, `resize` and `hold` MUST be passed to the command of the exchange `target`
names where it still runs, and MUST be answered whether or not it does. `resize` MUST set the
window of the command's terminal to `rows` by `cols`, each from 0 to 65 535. `hold` with `held`
true MUST stop the reading of what the command writes until a `hold` with `held` false, so that the
command waits where it runs.

### 4.7. `exec`

**4.7.1** `exec` MUST take these keys: `argv`, a non-empty array of strings; `program`, a string
run in place of `argv[0]`, absent, null or empty for none; `cwd`, a virtual path; `env`, an object
of string values; `tty`, a boolean; `winsize`, `[rows, cols]` or empty; `fence`, an object or null
(Section 6.7). Another type MUST fail with `EINVAL`.

**4.7.2** The anchor MUST rewrite every virtual path prefix of an export in each word of `argv`, in
`program` and in each value of `env`, wherever it stands between the start or end of the text, `/`,
white space or one of `'"=:,;()[]<>|&`, into its real path.

**4.7.3** The command's working directory MUST be `cwd` resolved through the exports, or, where
`cwd` is outside every export, the anchor user's home directory.

**4.7.4** The command's environment MUST be the anchor's own, overlaid with `env` less `DISPLAY`,
`HOME`, `HOSTNAME`, `HOSTTYPE`, `LOGNAME`, `MACHTYPE`, `MAIL`, `OLDPWD`, `OSTYPE`, `PATH`, `PWD`,
`SECURITYSESSIONID`, `SHELL`, `SHLVL`, `TEMP`, `TMP`, `TMPDIR`, `USER`, `WAYLAND_DISPLAY`, `_` and
every name beginning `Apple`, `DYLD_`, `HUMANIZE_`, `LD_`, `SSH_`, `XDG_`, `XPC_` or `__CF`; with
`PWD` the working directory; and, under `tty`, `TERM` `xterm-256color` where the anchor's has none.

**4.7.5** The command MUST run in a session of its own, on pipes, or under `tty` on a terminal of
the window `winsize` gives. A program given by a path that does not exist on the anchor machine
MUST be looked up by its last component on the command's `PATH`; `argv[0]` MUST stay as the client
sent it.

**4.7.6** The anchor MUST send the command's standard output as chunks on stream 1 and its standard
error on stream 2, both on stream 1 under `tty`, and MUST send no end for them. Client chunks on
stream 0 MUST reach the command's standard input, and the client's end on stream 0 MUST close it.

**4.7.7** The anchor MUST close the exchange once every output descriptor of the command has
reached its end and the command has exited, with `{"exit_code": <n>}`, or `{"signal": <n>}` where
a signal ended it. A program that cannot be started MUST fail the request with its errno.

### 4.8. `connect`

**4.8.1** `connect` MUST open a TCP connection from the anchor machine to `host` at `port` (an
integer from 0 to 65 535, or its decimal text), trying every address the name resolves to, each for
30 seconds.

**4.8.2** Client chunks MUST be written to the connection in order, including those sent before it
is open; the connection's bytes MUST be sent to the client as chunks on stream 3; the client's end
MUST shut the connection's writing half; and the exchange MUST close with `{}` once the remote side
ends.

**4.8.3** A name that does not resolve MUST fail with the resolver's own code as `errno` and its
message; a name that resolves to no address with `EHOSTUNREACH`; a connection that times out with
`ETIMEDOUT`.

### 4.9. Errors

**4.9.1** An error frame MUST carry `errno` (integer), `strerror` (string) and `filename` (string
or null), the errno being the anchor machine's own, never translated between platforms.

**4.9.2** The anchor MUST answer: a missing or unknown `op` with `ENOSYS`; a request before the
handshake with `EACCES` (Section 4.5.2); a path outside every export with `EACCES` `path is outside
every export`; a relative path, a missing key or a value of the wrong type with `EINVAL`
`malformed <op> request: <why>`; an operating-system failure with its errno, `filename` the real
path concerned; and any other failure with `EIO`.

**4.9.3** A client MUST give the program it serves the errno of the error frame as that program's
own error.

### 4.10. TLS and proofs

**4.10.1** A session link over TCP MUST be TLS 1.3 [RFC8446] and no earlier version, with the
application protocol `hmz-anchor` [RFC7301] on both sides; a handshake that agrees on no
application protocol MUST be closed.

**4.10.2** The anchor MUST be the TLS server, presenting a self-signed ECDSA P-256 certificate it
makes when it starts and keeps nowhere, sending no session ticket; the cog MUST be the client,
presenting no certificate, sending no server name, resuming no session, and accepting any server
certificate whose handshake signature verifies.

**4.10.3** A TLS handshake MUST complete within 30 seconds, and a closed session link MUST have
1 second to send its last records.

**4.10.4** The **key** of a session link MUST be the token on a `tcp://` target and the ticket on a
`peer://` target. The cog's `proof` MUST be the lowercase hexadecimal HMAC-SHA256 under the key of
the bytes `hmz-anchor cog`, a NUL byte, and the binding.

**4.10.5** The anchor MUST compare the cog's proof in constant time and, where it holds, MUST
answer `proof`: the lowercase hexadecimal HMAC-SHA256 under the key of the bytes `hmz-anchor
anchor`, a NUL byte, the binding, and the cog's proof as raw bytes. With no key, `proof` MUST be
`null` and none MUST be asked.

**4.10.6** A proof made for one TLS session MUST NOT be accepted in another, which the binding
ensures.

## 5. The Broker Wire

### 5.1. Lines

**5.1.1** Every message between a half and the broker MUST be one compact JSON object followed by a
line feed, at most 65 536 bytes before it; a longer line, or an end of stream inside one, MUST end
the meeting for that half.

**5.1.2** A half MUST read the broker a byte at a time, so that nothing of the session link that
follows on the same connection is read as part of a line.

### 5.2. A meeting

**5.2.1** A meeting MUST pass through the states of the following table, each message on the
half's TCP connection to the broker:

| State | Sender | Message | Next |
| --- | --- | --- | --- |
| connected | half | `{"ticket": <meeting name>, "role": "anchor" \| "serve", "at": [[<ip>, <port>], …]}` | seen |
| connected | broker | `{"go": "no", "why": "say a ticket and a role"}` where `ticket` is empty or `role` is neither | closed |
| seen | broker | `{"seen": [<ip>, <port>]}`: the half's address as the broker sees it | waiting |
| waiting | broker | `{"go": "no", "why": "this rendezvous is already holding 65536 meetings"}` | closed |
| waiting | broker | `{"go": "no", "why": "the other half never arrived"}`, 120 seconds after `seen` with no other half | closed |
| waiting | broker | `{"peer": [[<ip>, <port>], …], "punch": <seconds>}`: the other half's addresses, its seen address last | punching |
| punching | half | `{"direct": true \| false}`: whether a punched connection was won (Section 5.3) | settled |
| settled | broker | `{"go": "direct"}` where both halves said `true`, else `{"go": "relay"}` | direct or relayed |

**5.2.2** The role `anchor` MUST be the cog's half and `serve` the anchor's half; one meeting MUST
hold one half of each.

**5.2.3** A half MUST name its meeting by its meeting name, and the ticket of a `peer://` target
MUST NOT leave the machine that holds it but inside the TLS of a session link, as the key of
Section 4.10.4 (Section 5.2.3); a half MUST NOT send it to the broker.

**5.2.4** The `at` addresses MUST be the half's own IPv4 addresses with the port it will punch
from; the broker MUST add the address it sees to them.

**5.2.5** `punch` MUST be `--punching`, or 0 where two machines between which the broker carried 3
or more meetings in a row since their last direct one meet again, except on every 16th such
failure; the broker MUST remember at most 1024 such pairs.

**5.2.6** On `direct`, the half MUST carry its session link on the punched connection it won and
the broker MUST close its connections; on `relay`, the broker MUST carry every byte of either
half's connection to the other, unread, in pieces of at most 65 536 bytes, until either closes.

**5.2.7** A half MUST wait at most 30 seconds for each answer of the broker, and at most
`punch` plus 30 seconds for `go`.

### 5.3. The punched greeting

**5.3.1** During `punch` seconds, each half MUST both connect to every address of the other and
listen, from and on the port it said in `at`.

**5.3.2** On every punched connection, each half MUST first send `HMZ1 <proof> <role>` and a line
feed, `<proof>` the lowercase hexadecimal SHA-256 of its meeting name and `<role>` its own, and
MUST drop a connection whose first line is not `HMZ1`, the same proof and the other role.

**5.3.3** The half `anchor` MUST then send `GO` and a line feed on each connection it keeps and the
half `serve` MUST answer `OK` and a line feed to exactly one `GO`; the connection so answered MUST
be the one won. Each line of the greeting MUST come within 3 seconds.

### 5.4. Limits

**5.4.1** A broker MUST hold at most 65 536 meetings at a time.

**5.4.2** The broker MUST admit any TCP client; it carries no secret, and the session link it
carries MUST be TLS (Section 4.10) between the halves.

## 6. Fences

### 6.1. The fence object

**6.1.1** A fence MUST be a JSON object with no keys but these, each optional:

| Key | JSON type | Default | Meaning |
| --- | --- | --- | --- |
| `read` | array of strings | `[]` | paths granted to read, list and run, and everything beneath |
| `write` | array of strings | `[]` | paths granted to change as well, and everything beneath |
| `keep` | array of strings | `[]` | carve-outs held to reading |
| `deny` | array of strings | `[]` | carve-outs kept out of reach |
| `online` | boolean | `true` | false cuts the network (Section 6.5) |
| `hosts` | array of strings | `[]` | the hosts reachable through the proxy where the network is cut |
| `tmp` | string | `""` | the fenced program's temporary directory |
| `drawn` | array of `[path, access]` | `[]` | the rules the fence was drawn from, `path` anchored at `/`, `~` or `.`, `access` one of `none`, `read`, `write` |
| `listen` | array of integers | `[]` | TCP ports from 1 to 65 535 the program MAY listen on where the network is cut |

**6.1.2** A fence MUST be refused with `not a fence's: <keys>` for an unknown key and with `a
fence's <key> is …` for a value of the wrong type. Paths MUST be made absolute and normal and
listed once; a path in `write` MUST be dropped from `read`, and one in `deny` from `keep`.

**6.1.3** A fence drawn from rules MUST give each path the access of the last rule that holds it,
`/` anchored at the root, `~` at the home of the user the program runs as, and `.` at the workdir
and the session's directory where it lies outside it; a path no rule holds MUST get no access.

**6.1.4** A fence is **open** where it grants writing `/` and does not cut the network; an open
fence MUST hold nothing.

### 6.2. What a fence permits

**6.2.1** A fenced program, and every process it starts, MUST reach each path at the access the
fence gives it and no other (Section 6.2.1).

**6.2.2** A fence drawn from rules MUST also permit reading what any program needs to start, and
writing the device files and the program's own temporary directory: on Linux reading `/usr`,
`/bin`, `/sbin`, `/lib`, `/lib32`, `/lib64`, `/libx32`, `/etc/ssl`, `/etc/ca-certificates`,
`/etc/pki`, `/etc/resolv.conf`, `/etc/hosts`, `/etc/host.conf`, `/etc/gai.conf`,
`/etc/nsswitch.conf`, `/etc/passwd`, `/etc/group`, `/etc/localtime`, `/etc/timezone`,
`/etc/os-release`, `/etc/ld.so.cache`, `/etc/ld.so.conf`, `/etc/ld.so.conf.d`, `/etc/alternatives`
and `/sys`, and writing `/dev/null`, `/dev/zero`, `/dev/full`, `/dev/random`, `/dev/urandom`,
`/dev/tty`, `/dev/pts`, `/dev/ptmx`, `/dev/shm`, `/proc` and the GPU device nodes; on macOS reading
`/usr`, `/bin`, `/sbin`, `/System`, `/private/var/select`, `/private/var/db/timezone`,
`/private/var/db/xcode_select_link`, `/Library/Developer/CommandLineTools`,
`/Library/Preferences/com.apple.dt.Xcode.plist`, `/Applications/Xcode.app`, the developer directory
`xcode-select` chose, `/etc/ssl`, `/etc/resolv.conf`, `/etc/hosts`, `/etc/services`,
`/etc/protocols`, `/etc/passwd`, `/etc/group`, `/etc/shells` and `/etc/localtime`, and writing
`/dev/null`, `/dev/zero`, `/dev/random`, `/dev/urandom`, `/dev/tty`, `/dev/ptmx`, `/dev/fd` and
`/dev/dtracehelper`; and reading the `coganchor` program itself (Section 6.2.2).

**6.2.3** A fence whose rules give the workdir `write` MUST also permit writing `/tmp`, `/var/tmp`
and the directory `TMPDIR` names (Section 6.2.3).

**6.2.4** A fence whose rules give `~` `write`, at `~` or above it, MUST permit writing whatever the
user's file permissions permit, and for the root user the home directory, the temporary
directories and `/run/user/0` (Section 6.2.4).

**6.2.5** Before the program is walled in, `coganchor` MUST make, with mode `0700`, each missing
directory of the user's home that the fence permits writing and whose name holds no `.`, and MUST
reach each path the fence permits writing one name at a time, through no symbolic link the fenced
program has made.

**6.2.6** A step of putting the fence up that fails MUST leave the program unrun; `coganchor` MUST
NOT run a program with less of the fence than was asked for.

### 6.3. Backends

**6.3.1** On Linux a fence MUST be held by Landlock, which MUST require kernel 5.13 or later with
Landlock enabled and, where the fence cuts the network, Landlock ABI 4 and seccomp user
notification; or by bubblewrap, which MUST require a `bwrap` program that starts on the machine and,
where the fence cuts the network, starts in a network namespace of its own. On macOS a fence MUST
be held by Seatbelt (Section 4.6.4.6 and Section 6.3.1).

**6.3.2** `--sandbox` MUST select the Linux backend: `landlock` Landlock alone, `bwrap` bubblewrap
alone, and any other value, or none, Landlock where Landlock can hold the fence and bubblewrap
otherwise (Section 6.3.2). A backend not selected MUST NOT hold a fence in
place of one that was.

**6.3.3** The fence a cog holds around the agent on its own machine MUST be held by Landlock,
whatever `--sandbox` names (Section 6.3.3).

**6.3.4** Where no backend selected can hold the fence, `coganchor internal fence` MUST refuse as
Section 3.6.4 states, naming the requirement.

**6.3.5** On macOS, a `sandbox-exec` that cannot apply a profile, where `coganchor` itself runs in
a sandbox that prevents it, MUST refuse as Section 3.6.4 states.

### 6.4. Carve-outs

**6.4.1** Where a path the fence grants and a deeper carve-out both hold a path, the deeper MUST
decide, and the one permitting more where they are as deep (Section 6.4.1).

**6.4.2** Under Landlock, a carve-out beneath a granted path MUST be held by granting, in that
path's stead, each of its entries the access the fence gives it, dividing in the same way each entry
beneath which the fence changes, down to the carve-out and every grant beneath it (Section 6.4.2).

> Informative: an entry made later directly in a directory so divided is reachable only where a
> grant covers it.

**6.4.3** Under Seatbelt, a carve-out MUST be held by rules denying what it withholds, placed after
the rules granting the paths above it (Section 6.4.3).

**6.4.4** Under bubblewrap, the program MUST be given an empty read-only root over which each path
the fence permits is mounted from the machine at its access, the shallower first and, at one
depth, a carve-out before a grant; a carve-out MUST be mounted read-only where the fence gives it
`read`, and as an empty read-only directory or an empty file where it gives it nothing; a path
written MUST be mounted from the descriptor it was reached by (Section 6.4.4).

**6.4.5** A carve-out the selected backend cannot hold, under bubblewrap one that does not exist,
MUST refuse the fence as Section 3.6.4 states; `coganchor` MUST NOT run the program with wider
access (Section 6.4.5).

### 6.5. The network

**6.5.1** A fence whose `online` is false MUST cut the network of the program and every process it
starts, but for TCP connections to one HTTP proxy on loopback, ports in `listen`, and Unix-domain
and netlink sockets (Section 6.5.1).

**6.5.2** The proxy MUST answer `CONNECT <host>:<port>` and absolute-form `http://` requests; MUST
resolve names itself; MUST pass only a destination a `hosts` entry names, an entry `host` on port
443 or 80, `host:port` on that port alone, `*.suffix` any longer name ending in `.suffix`, and an
IP literal only where that literal is listed; MUST answer any other with `403 Forbidden` and the
body `hmz: <host>:<port> is not a host this run may reach`; MUST answer a request it cannot read
with `400 Bad Request`, and a destination it cannot reach with `502 Bad Gateway` and the body
`hmz: could not reach <host>:<port>: <why>`; and MUST hold at most 256 connections at a time.

**6.5.3** The proxy MUST reach a permitted destination through the upstream proxy of its own
environment ([COGANCHOR-RUNTIME]) with a `CONNECT` tunnel, unless that environment's `NO_PROXY`
exempts the host, and MUST otherwise connect to it directly.

**6.5.4** Inside a fence that cuts the network, a `bind` or `listen` on an internet address other
than loopback MUST fail with `EACCES`; one on loopback MUST be permitted on the ports the fence
permits.

**6.5.5** Under bubblewrap with the network cut, the program MUST run in a network namespace of its
own beneath `coganchor internal fence --relay <dir>`; the proxy MUST be reachable at the same port
on the namespace's loopback, and each port in `listen` that the program listens on MUST be
reachable at the same port on the machine's loopback, both carried through Unix-domain sockets
`out-<port>.sock` and `in-<port>.sock` in `<dir>`, a directory of mode `0700` mounted on both sides.

**6.5.6** A program held to a fence that cuts the network that is refused a host MUST observe the
`403` answer of Section 6.5.2.

### 6.6. The environment of a fenced program

**6.6.1** A fenced program MUST be given `TMPDIR`, `TMP` and `TEMP` set to the fence's `tmp`.

**6.6.2** For each of `XDG_CACHE_HOME` (default `~/.cache`), `UV_CACHE_DIR` (`~/.cache/uv`),
`npm_config_cache` (`~/.npm`), `PIP_CACHE_DIR` (`~/.cache/pip`) and `GOCACHE`
(`~/.cache/go-build`) whose value, or default where it is unset or empty, the fence does not permit
writing, the program MUST be given that variable set to `<tmp>/cache/<lowercase name>`.

**6.6.3** Where the network is cut, the program MUST be given `HTTPS_PROXY`, `HTTP_PROXY`,
`ALL_PROXY`, `https_proxy`, `http_proxy` and `all_proxy` set to `http://127.0.0.1:<port>`, the
proxy's port; `NO_PROXY` and `no_proxy` set to the empty string; and `NODE_USE_ENV_PROXY` set to
`1`.

### 6.7. A fence drawn on the target

**6.7.1** The `fence` of an `exec` request MUST be an object of these keys: `rules`, an array of
`[path, access]`; `online`, a boolean, default true; `hosts`, an array of strings; `tmp`, an
absolute path other than `/` with no `..`, or empty; `write`, an array of paths each beginning `~/`
or absolute, with no `..`; `listen`, an array of ports from 1 to 65 535.

**6.7.2** The anchor MUST draw from `fence` a fence around its own paths: `.` the first export's real
path, each further export drawn as the workdir is, `~` the anchor user's home where it is a
directory other than `/` and else the first export, and the minimum of Section 6.2.2; and MUST run
the command beneath `coganchor internal fence` with it.

**6.7.3** An `exec` whose `fence` this machine cannot hold MUST fail with `EPERM`, and one whose
`fence` is malformed with `EIO`; the command MUST NOT run.

**6.7.4** Under a carried harness on this machine in a session whose env machine is not this
machine, a fence MUST be held both around the agent on the harness machine and around every command
it runs on the env machine; under a native harness, around the harness program on the env machine (Section 6.5.6.1 and
Section 6.7.4).

## 7. Credentials

### 7.1. Answering paths

**7.1.1** `coganchor internal cred` MUST run the program with every access to the absolute path
`<from>` of a `--map` or `--keep`, or to anything beneath it, answered from `<to>`; in `<from>` of a
`--keep`, `*` MUST stand for any run of characters within one name, and no other character MUST be
a wildcard.

**7.1.2** A path MUST be resolved as the kernel would resolve it before it is matched. A call that
names a path the table answers and that cannot be rewritten MUST fail with `EIO`; the program MUST
NOT read a credential of another account in its stead.

**7.1.3** A call that only asks about a `--map` path or opens it to read MAY be answered from a
staged copy (Section 7.2); a call that can change it MUST reach `<to>` itself. A `--keep` path
MUST NOT be answered from a copy.

**7.1.4** A rename or link of a regular file that answering a path puts across two filesystems
MUST NOT fail with `EXDEV`: it MUST have the outcome it has where both of its paths are on one
filesystem, save that a link is a copy of the file rather than the same file. A file moved or
linked onto `<from>` lands on `<to>`, wherever the file came from.

### 7.2. Staged copies

**7.2.1** A staged copy MUST be used only to answer a read, MUST be taken afresh once the file it
was made from changes, and MUST NOT be trusted for more than 1 second without comparing it with
that file.

**7.2.2** Every write of the program to a file of which a copy is staged MUST reach the account's
file directly, MUST NOT reach the copy, and MUST drop the copy; `coganchor` MUST NOT write a copy
back over the account's file.

**7.2.3** A lock file MUST NOT be staged, and neither MUST a file over 1 048 576 bytes.

### 7.3. Refreshing sign-ins

**7.3.1** A credential file holding a `refresh_token`, `refreshToken` or `refresh` key is a
**refreshing sign-in**; it MUST NOT be refreshed in two places independently (Section 5.7.2.1 and
Section 7.3.1).

**7.3.2** A cog MUST hold a refreshing sign-in by an advisory `flock` on the directory holding the
file: shared while turns on this machine use it in place, exclusive while a copy of it is lent to
another machine. It MUST NOT wait for the lock: a lock it cannot take MUST refuse the turn, without
waiting, with the fault class `contended` (Section 7.3.2).

### 7.4. Credentials on the target

**7.4.1** Under `--native`, the credential files a cog carries to the target MUST be put in a
directory of the turn's own that only the target's own user can enter, of mode `0700` from the
moment it exists, each file written through the command that writes it with its contents on that
command's standard input and on no command line, and that directory MUST be removed when the
program exits, whatever became of it.

## 8. Mirrored Sessions

### 8.1. Platforms

**8.1.1** A cog that would mirror a session on a harness machine other than Linux on x86-64 or
aarch64 MUST fail with `a mirrored session needs Linux on x86-64 or aarch64` before the agent runs
(Section 8.1.1).

**8.1.2** `coganchor` MUST be built for `linux-x86_64`, `linux-aarch64`, `darwin-x86_64` and
`darwin-aarch64`; the anchor MUST run on such a machine with a POSIX `/bin/sh`, and MUST NOT
require root, a compiler, a kernel module, a Python or an installed package there (Section 8.1.2).

**8.1.3** A cog reaching a target other than `local`, `tcp://` and `peer://` MUST start there the
build for the platform the target's `uname -sm` reports, and MUST fail with `no coganchor built for
<platform>: …` where there is none (Section 8.1.3).

### 8.2. Programs, files and network

**8.2.1** In a mirrored session, every program the agent starts MUST run on the env machine, in the
env machine's counterpart of the agent's working directory, except the harness program and the
programs beside it in its own package, the interpreter it is started by, each `--local-exec`, and
the program that carries the flow's callbacks and command lines (Section 6.5.1.1 and Section
8.2.1).

**8.2.2** Every path the agent names inside the workspace MUST be answered from the env machine
through the mirror, except the harness's state directories, hmz's own directories under the user's
home and each `--local-path`; every path outside it MUST be answered by the harness machine
(Section 8.2.2).

**8.2.3** A program the agent starts on the env machine MUST behave as a local child: it MUST
receive the agent's descriptors, its exit status MUST reach the agent, and its parent MUST be
released when it starts. A command the agent starts MUST NOT report a success it did not achieve,
and one started by an agent that is not a shell MUST receive an empty standard input (Section
6.5.1.4 and Section 8.2.3).

**8.2.4** `SIGINT`, `SIGTERM`, `SIGQUIT` and `SIGHUP` that the agent sends a command it runs on
the env machine MUST reach that command, each once; and a command there that a signal ended MUST
end, as the agent sees it, by that same signal (Section 8.2.4).

**8.2.5** A program the cog started MUST NOT outlive the session, except one whose parent, or one
of its parent's parents below the harness program, exited before the harness program did (Section
8.2.5).

**8.2.6** The harness's own network connections MUST leave from the harness machine, and those of
a command the agent runs from the machine the command runs on (Section 8.2.6).
Under `--net remote`, a TCP connection the agent process itself opens, to a destination other than
a loopback, link-local or unspecified address or one `--net-allow` names, MUST leave from the env
machine.

**8.2.7** Commands the agent runs on the env machine MUST NOT receive the variables `--private`
names.

### 8.3. What the agent sees

**8.3.1** The agent MUST start in `--chdir`, named as the env machine names it (Section 8.3.1).

**8.3.2** The agent MUST see in the mirror the same names, contents, sizes, modes and modification
times at the same paths as the env machine has in the workspace; a failed operation on a path in
the workspace MUST fail with the env machine's own error; and every spelling the env machine has for
a path MUST reach the same file (Section 6.6.2.2 to Section 8.3.2).

**8.3.3** A file's contents MUST be fetched to the mirror no later than the first time the agent
opens it for reading (Section 8.3.3).

### 8.4. Propagation and consistency

**8.4.1** Creating, removing, renaming and linking a file, and changing its mode, MUST take effect
on the env machine before the agent's call returns, the env machine's error being the agent's
error; where the agent's fence keeps it from changing the workspace, the call MUST fail with
`EACCES` and the env machine MUST NOT be asked (Section 8.4.1).

**8.4.2** A file that a turn modified MUST reach the env machine before any command runs there and
again when the turn ends (Section 8.4.2).

**8.4.3** The mirror MUST follow the env machine's contents: a file the env machine lacks MUST be
removed from the mirror, except a file written in the mirror and not yet sent, which MUST be sent
before anything the env machine says of that file is applied (Section 8.4.3).

**8.4.4** A change made in the workspace on the env machine by anything other than the agent's own
operations MUST become visible in the mirror no later than the completion of the next command the
turn runs on the env machine (Section 8.4.4).

**8.4.5** Two or more cogs working concurrently in one mirror MUST each see the files the others
have written, fetched, renamed and removed, through the mirror's journal ([COGANCHOR-RUNTIME]); a
file one wrote MUST be sent by whichever next sends, and MUST NOT be removed as one the env machine
lacks. A cog MUST NOT refuse a turn because another works in the same mirror (Section 6.6.3.5 and
Section 8.4.5).

**8.4.6** Where cogs cannot share what they know of one mirror, each MUST work alone and MUST log
`<mirror> cannot be shared with other turns working in it, which may then lose what this one
writes: <reason>` (Section 8.4.6).

**8.4.7** Losing the session link MUST NOT stop the agent: work that needs the env machine MUST
fail, files already in the mirror MUST stay readable, and the agent MUST exit with its own status.
An operation that receives no answer MUST fail on the harness machine (Section 6.6.3.8 and Section
8.4.7).

> Informative: an operation that failed so can still take effect on the env machine.

### 8.5. Limits

**8.5.1** A cog MUST carry file contents, file modes and file modification times between the mirror
and the env machine, and MAY leave ownership, device nodes, extended attributes and a directory's
own mode and times uncarried (Section 8.5.1).

**8.5.2** Where another writer changes on the env machine a file that a turn writes, a cog MAY leave
either change in place (Section 8.5.2).

**8.5.3** A 32-bit process started under the agent MAY run against the mirror with nothing it does
carried to the env machine (Section 8.5.3).

**8.5.4** Renaming or linking between a path in the workspace and a path kept on the harness
machine MUST fail (Section 8.5.4).

### 8.6. Guarding a mirror directory

**8.6.1** A cog MUST refuse, unless `--force` is given, to use as a mirror a directory that holds
files and was never recorded as a mirror, and one last recorded as the mirror of another target,
the target compared without its options (Section 8.6.1).

**8.6.2** A cog MUST refuse, with `hmz: cannot keep the local copy of the work at <path>: <why>`, a
mirror path that is not a directory or cannot be created or recorded (Section 8.6.2).

**8.6.3** A mirror MUST hold only the files of the workspace it mirrors, and MAY hold, while the
content of a file is being fetched, a file `<file>.hmz-fetch`.

## 9. Serving a Target

**9.1** An anchor MUST resolve every path a request names through its exports, longest virtual path
first, joining the rest onto the export's real path, and MUST refuse a path outside every export
(Section 9.1).

**9.2** An export MUST bound only which paths a request names: an anchor MAY run any command a
request asks for, and MAY follow a symbolic link that leads out of the exported tree (Section 9.2).

**9.3** An anchor MUST end every process and tunnel a session link started when that session link
ends (Section 9.3).

**9.4** An anchor listening on an address other than loopback without a token MUST refuse to
listen (Section 9.4).

**9.5** An anchor listening on a TCP port, or met through a broker, MUST accept only a session link
that speaks TLS 1.3 and proves the key (Section 4.10; Section 9.5).

**9.6** A token MUST NOT appear on any command line (Section 3.2.10; Section 9.6).

## 10. Security Considerations

This section states no requirement of its own. It names the properties stated elsewhere in this
document on which the security of a user's machine and work depends.

- **What a serving half admits.** An anchor answers only paths under its exports, but runs any
  command it is asked to (Section 9.2); anyone who completes its handshake acts as its user on its
  machine. Over a pipe the starter already trusts the stream; over TCP the anchor refuses a
  non-loopback address without a token, and admits only a client proving the token or ticket inside
  TLS 1.3 (Section 3.4.5 and Section 4.10).
- **Proofs.** A proof is an HMAC over the binding of one TLS session, so it cannot be replayed into
  another, and each side proves the key to the other; the anchor's certificate is made at start and
  kept nowhere (Section 4.10).
- **The broker.** The broker admits anyone and learns meeting names, never tickets; what it carries
  is TLS between the halves (Section 5.2.3 and Section 5.4.2). A punched connection is kept only
  after both halves greet each other with the hash of the meeting name (Section 5.3).
- **Fences.** A fence is held by the kernel's Landlock, by bubblewrap's namespaces or by Seatbelt,
  never by the fenced program's cooperation; a fence that cannot be held in full refuses the program
  (Section 6.2.6, Section 6.3.4 and Section 6.4.5). Where the network is cut, the only way out is a
  proxy on loopback that passes the named hosts alone (Section 6.5).
- **Credentials.** A program run under `internal cred` reads the account's credentials, never those
  of whoever is signed in on the machine, and a path that cannot be answered fails rather than
  falls through (Section 7.1.2); staged copies are read-only caches (Section 7.2).
- **Secrets on command lines.** Tokens travel by file or environment, never as an argument (Section
  3.2.10).
- **Hosts.** A host socket is of mode `0600` in a directory no other user can write, and a
  connection from another user is closed before the worker sees it (Section 3.9.4).

## 11. References

### 11.1. Normative References

- **[RFC2119]** Bradner, S., "Key words for use in RFCs to Indicate Requirement Levels", BCP 14, RFC
  2119, March 1997, <https://www.rfc-editor.org/info/rfc2119>.
- **[RFC8174]** Leiba, B., "Ambiguity of Uppercase vs Lowercase in RFC 2119 Key Words", BCP 14, RFC
  8174, May 2017, <https://www.rfc-editor.org/info/rfc8174>.
- **[RFC7301]** Friedl, S., et al., "Transport Layer Security (TLS) Application-Layer Protocol
  Negotiation Extension", RFC 7301, July 2014, <https://www.rfc-editor.org/info/rfc7301>.
- **[RFC8446]** Rescorla, E., "The Transport Layer Security (TLS) Protocol Version 1.3", RFC 8446,
  August 2018, <https://www.rfc-editor.org/info/rfc8446>.
- **[COGANCHOR-RUNTIME]** "The Humanize Protocol: coganchor Runtime", [`runtime.md`](runtime.md).
- **[CONCEPTS]** "The Humanize Protocol: Concepts", [`../concepts.md`](../concepts.md).
