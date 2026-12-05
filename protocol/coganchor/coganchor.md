# The Humanize Protocol: coganchor

## Abstract

This document specifies the program `coganchor` as the programs that start it and the machines it
talks to observe it: its command lines, the control channel between its controller and its nodes,
the wire its nodes speak to each other and the edges that carry it, the fences it holds around a
program, the credentials it answers a program with, and the behaviour of a mirrored session and of a
serving half.

## Status of This Document

This document is one of the documents of the Humanize Protocol, which [README](../README.md)
lists. It is normative. It is cited by the tag [COGANCHOR], which also names the file
[`node.proto`](node.proto) beside it.

## Table of Contents

- [1. Introduction](#1-introduction)
- [2. Terminology](#2-terminology)
- [3. The Command Line](#3-the-command-line)
  - [3.1. Synopsis](#31-synopsis)
  - [3.2. Rules common to every mode](#32-rules-common-to-every-mode)
  - [3.3. `coganchor cog`](#33-coganchor-cog)
  - [3.4. `coganchor anchor`](#34-coganchor-anchor)
  - [3.5. `coganchor controller`](#35-coganchor-controller)
  - [3.6. `coganchor internal fence`](#36-coganchor-internal-fence)
  - [3.7. `coganchor internal cred`](#37-coganchor-internal-cred)
  - [3.8. `coganchor internal able`](#38-coganchor-internal-able)
  - [3.9. `coganchor host`](#39-coganchor-host)
- [4. The Node Wire](#4-the-node-wire)
  - [4.1. The connection of an edge](#41-the-connection-of-an-edge)
  - [4.2. `Node.Hello` and versions](#42-nodehello-and-versions)
  - [4.3. `Fs`](#43-fs)
  - [4.4. S3](#44-s3)
  - [4.5. Errors](#45-errors)
  - [4.6. `Exec.Run`](#46-execrun)
  - [4.7. `Tunnel.Open`](#47-tunnelopen)
  - [4.8. Paths](#48-paths)
- [5. The Control Channel and Edges](#5-the-control-channel-and-edges)
  - [5.1. Control carriers](#51-control-carriers)
  - [5.2. Lines and JSON-RPC](#52-lines-and-json-rpc)
  - [5.3. Control methods](#53-control-methods)
  - [5.4. Operations on the control channel](#54-operations-on-the-control-channel)
  - [5.5. The turn of a cog](#55-the-turn-of-a-cog)
  - [5.6. Edge carriers and TLS-PSK](#56-edge-carriers-and-tls-psk)
  - [5.7. Edge states](#57-edge-states)
  - [5.8. The p2p carrier](#58-the-p2p-carrier)
  - [5.9. Relays](#59-relays)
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

`coganchor` is one program with three parts: the controller, the one process through which every
other program of the user reaches the rest of `coganchor`, over a Unix-domain socket; the cog, a
node that runs beside an agent on its harness machine; and the anchor, a node that runs on the
machine the work lands on and serves the cog's requests. The controller starts every node, speaks
to each over its control channel, and plans the edges over which nodes speak to each other. It also
holds a program apart from the process that starts it, as a host whose life outlives that process,
and carries internal modes that hold a program to a fence, answer a program's credential paths from
an account, and report what a machine can fence. Any program that starts `coganchor`, or speaks to
one of its parts, depends on the interfaces this document and [COGANCHOR-CONTROLLER] state.

In scope: the command lines of every mode, their exit statuses and the texts they write; the
control channel between the controller and a node; the node wire, gRPC and S3 over HTTP/2, between
two nodes, and the edges that carry it; the fence object and how a fence is held; how credential
paths are answered; the observable behaviour of a mirrored session and of a serving half; and the
socket, record and lifetime of a host.

Out of scope, and specified where cited:

- The controller's socket, record, lifetime and methods ([COGANCHOR-CONTROLLER]).
- The variables `coganchor` reads and sets, the files it writes, the sockets it opens and the
  programs it starts ([COGANCHOR-RUNTIME]).
- Which grant, account and target a session is given, and where its harness runs, which a program
  that speaks to the controller decides.

The key words "MUST", "MUST NOT" and "MAY" in this document are to be interpreted as described in
BCP 14 [RFC2119] [RFC8174] when, and only when, they appear in all capitals, as shown here.

The conventions for numbering and citation are those of [README](../README.md).

## 2. Terminology

**2.1** **Harness machine**, **env machine**, **target**, **serving half**, **mirror**,
**mirrored session**, **native harness** and **carried harness** carry the meanings of Section 6.1
of [CONCEPTS]; the **target spellings** are those of Section 6.2 of [CONCEPTS]. **Secret**, the
**text** of a secret, its **identity** and its **PSK**, and **TLS-PSK**, carry the meanings of
Section 16.4 and Section 16.5 of [CONCEPTS].

**2.2** The **controller** is a process of `coganchor controller`. A **node** is a process of
`coganchor cog` or `coganchor anchor` that the controller speaks to. The **cog** is a node of
`coganchor cog`; the **anchor** is a node of `coganchor anchor` serving exports, the serving half;
a **relay** is a node of `coganchor anchor` that splices edges (Section 5.9). The **role** of a node
is `cog`, `anchor` or `relay`.

**2.3** The **control channel** of a node is the one connection between the controller and that
node, carrying the lines of Section 5.2. The controller is its client.

**2.4** An **export** maps a **virtual path**, the path a client names, onto a **real path**, a
directory on the anchor's machine. An export written `VIRTUAL` alone has the same real path.

**2.5** A **fence** is the set of paths and hosts a program and every process it starts can still
reach, written as the object of Section 6.1. A **carve-out** is a path to which a fence gives less
access than to the path above it.

**2.6** An **edge** is one byte stream between two nodes, named by an **edge name** the controller
chooses, matching `[a-z0-9][a-z0-9-]{0,63}`, and keyed by an **edge secret**, a secret the
controller makes for that edge alone. An edge has a **client side** and a **server side**. An edge
is **direct** where it joins the two nodes it serves, and a **hop** where it joins a node to a relay
that splices it to another hop (Section 5.9).

**2.7** The **target edge** of a cog is the edge whose client side is the cog and whose server side
is the anchor of its target.

**2.8** **Loopback** is `127.0.0.1`, `::1` and the name `localhost`.

**2.9** A **switch value** is a value compared after removing surrounding white space and
lower-casing its letters.

**2.10** A **host** is a process of `coganchor host`. Its **worker** is the program it runs, and
its **starter** the process that ran `coganchor host`. The **host socket** is the socket
`--socket` names, and the **host record** the file `--record` names.

**2.11** A **version** is a version of Semantic Versioning 2.0.0 [SEMVER]. The **node protocol**
this document defines is `1.1.0`.

## 3. The Command Line

### 3.1. Synopsis

```text
coganchor cog --control stdio [<options>] [--] <program> [<args>...]
coganchor anchor --control (stdio | tcp:[<host>:]<port>) [--export <virtual>[:<real>]]...
                 [--log-level <level>]
coganchor controller --socket <path> --record <path> [--idle <seconds>] [--log-level <level>]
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

**3.2.1** `coganchor` MUST have exactly the modes `cog`, `anchor`, `controller`, `host` and
`internal`, and `internal` exactly the modes `fence`, `cred` and `able`. No mode, or a mode it does
not have, MUST be a usage error.

**3.2.2** A usage error MUST write its reason to standard error and exit with status 2.

**3.2.3** `coganchor --version` MUST write `coganchor <version>` and a line feed to standard
output and exit with status 0, `<version>` being the version of hmz it was built with.

**3.2.4** The help of `coganchor` MUST list `cog`, `anchor`, `controller` and `host`, and MUST NOT
list `internal`.

**3.2.5** A failure of `cog`, `anchor`, `controller` and `host` that ends the process with status 1
MUST write `hmz: <reason>` and a line feed to standard error.

**3.2.6** The log level of `cog`, `anchor`, `controller` and `host` MUST be `--log-level` where
given, else `info` for `controller` and `warning` for `cog`, `anchor` and `host`.

**3.2.7** A log line MUST be written to standard error as `<YYYY-MM-DD HH:MM:SS,mmm> hmz <LEVEL>
<message>`, the time local, `<LEVEL>` one of `DEBUG`, `INFO`, `WARNING` and `ERROR`.

**3.2.8** `--log-level` MUST take exactly `debug`, `info`, `warning` and `error`; any other value
MUST be a usage error.

**3.2.9** The modes MUST exit with the statuses of the following table, and no other:

| Status | Condition |
| --- | --- |
| the program's own | `internal fence` and `internal cred` ran their program; a program ended by a signal gives 128 plus the signal's number; the host of `host` once its worker ended (Section 3.9.11) |
| 0 | `--version` or a help was written; `cog` or `anchor` served until its control channel ended or it was interrupted; `controller` is listening apart from its starter, or stopped (Section 3.2 of [COGANCHOR-CONTROLLER]); `internal able` answered; `host` is listening apart from its starter (Section 3.9.2) |
| 1 | a connection, protocol, operating-system or value error (Section 3.2.5); `controller` or `host` found its record held (Section 3.9.3; Section 3.3 of [COGANCHOR-CONTROLLER]) |
| 2 | a usage error |
| 126 | `internal fence` cannot put up the fence (Section 3.6.4) |
| 127 | `internal fence` cannot run its program |
| 130 | `cog` was interrupted from the keyboard |

**3.2.10** A secret MUST NOT be read from a command line nor from an environment variable: a
process that gives a node a secret MUST give it as the first line of the node's standard input
(Section 3.4.4) or over its control channel (Section 5.3).

**3.2.11** `--no-ssh-reuse`, given before or after the mode, MUST make every `ssh` command
`coganchor` runs open a connection of its own, sharing none ([COGANCHOR-RUNTIME]); without it,
`coganchor` shares them. An option of any mode MUST NOT be read from an environment variable.

### 3.3. `coganchor cog`

**3.3.1** `coganchor cog` MUST be a node of role `cog` whose control channel is its standard input
and standard output, MUST run `<program>` with its work landing on the target `--target` names, as
Section 8 states, once its control channel asks it to (Section 5.5), and MUST take exactly the
options of the following table:

| Option | Value | Repeatable | Default | Meaning |
| --- | --- | --- | --- | --- |
| `--control` | `stdio` | no | none; required | the control channel |
| `--target` | a target spelling | no | `local` | where the work lands |
| `--harness` | `local`, `same`, or a target spelling | no | `local` | where the harness runs; `same` is the target |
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
| `--force` | none | no | off | use the mirror directory even where Section 8.6.1 refuses it |
| `--native` | none | no | off | run the program installed on the target instead of the harness machine's |
| `--hush` | a variable name | yes | none | under `--native`, a file of the program's home not carried to the target |
| `--project` | `NAME=DIR`, `DIR` absolute | yes | none | under `--native`, a project directory kept for the program |
| `--bring` | `NAME/PATH=DIR` | yes | none | under `--native`, a file brought back from the target, `NAME` a projected variable, `PATH` relative without `..`, `DIR` absolute |
| `--tell` | an absolute directory | no | empty | under `--native`, where the target's program is told its state is kept |
| `--home` | JSON | no | none | the program's virtual home (Section 3.3.6) |
| `--installs` | a shell line | no | empty | under `--native`, the line that installs what the program needs on the target |
| `--fence` | JSON | no | none | the fence the agent is held to (Section 6.1) |
| `--log-level` | a level | no | Section 3.2.6 | the log level |

**3.3.2** `coganchor cog` without `--control stdio`, or with no program, MUST be a usage error.

**3.3.3** The following MUST be usage errors of `coganchor cog`: a `--target` or `--harness` that
is not a target spelling; `--native` with a harness machine other than `local`; a `--net` other than
`local` and `remote`; a `--redirect` whose sides are not both absolute; a `--hush` that is empty or
holds `=`; a `--project` whose name is empty or holds `=` or whose directory is not absolute; a
`--tell` that is not absolute; a `--bring` that breaks the grammar of Section 3.3.1; a `--home` or
`--fence` that is not the object Section 3.3.6 or Section 6.1 states; and, for a `--fence` that is
not open, one with no `drawn` rules, one with a harness machine other than `local`, and one whose
`online` is false under `--net remote`.

**3.3.4** A cog MUST reach its target through its target edge alone, and MUST NOT start a process
on the target itself.

**3.3.5** A cog MUST exit with status 0 once its control channel ends, ending its program and every
process it started as Section 8.2.5 states.

**3.3.6** `--home` MUST be a JSON object with exactly these keys, the first seven required:
`variable`, `default`, `lodges`, `secures` (strings); `rewrites`, `private`, `made`, `kept` (lists
of strings); `outside` and `skills` (lists of two-string lists); `flag` and `keeps` (strings);
`merges` (a list of two-string lists); `records` (a list of three-string lists). Their meaning is
that of the virtual config home the caller describes, which this document does not state.

**3.3.7** A cog under `--native` MUST run the program found on the `PATH` of the login it reaches
the target as, and no other.

### 3.4. `coganchor anchor`

**3.4.1** `coganchor anchor` MUST be a node of role `anchor`, or of role `relay` where its control
channel configures it so (Section 5.3), and MUST require `--control`.

**3.4.2** An `--export` MUST be `VIRTUAL[:REAL]`, split at its first `:`; one that cannot be read
MUST be a usage error. An anchor started with `--export` MUST serve those exports alone; one started
without MUST serve the exports its control channel configures (Section 5.3).

**3.4.3** `--control stdio` MUST serve one control channel on standard input and standard output,
MUST point descriptors 0 and 1 at `/dev/null` for every program it starts, and MUST exit with
status 0 once that control channel ends.

**3.4.4** `--control tcp:[<host>:]<port>` MUST first read from standard input one line holding the
JSON object `{"secret": <text>}`, `<text>` the text of a secret, then close its standard input, and
MUST serve one control channel per accepted TCP connection, inside TLS-PSK under that secret as its
server, `<host>` defaulting to `127.0.0.1`, `0` meaning any free port; once listening it MUST write
`hmz internal anchor serve listening <host> <port>` and a line feed to standard error, `<port>` the
port bound. A first line that is not such an object MUST write `hmz: the first line of standard
input is not {"secret": <text>}` and exit with status 1.

**3.4.5** A malformed `--control` MUST be a usage error; an address it cannot bind MUST end it with
status 1.

**3.4.6** An anchor under `--control tcp:…` MUST serve its control channels concurrently, each
with its own edges, programs and tunnels, and MUST run until it is interrupted.

**3.4.7** Interrupted from the keyboard, `coganchor anchor` MUST stop every program and tunnel its
control channels and edges started and exit with status 0.

### 3.5. `coganchor controller`

**3.5.1** `coganchor controller` MUST serve the methods of [COGANCHOR-CONTROLLER] on the Unix-domain
socket `--socket` names, apart from its starter, and MUST hold its record at `--record`, as Section
3 of [COGANCHOR-CONTROLLER] states.

**3.5.2** `--idle <seconds>` MUST be how long the controller runs with no client session and no
node, 600 where it is not given; one that is not a positive number MUST be a usage error.

**3.5.3** The controller MUST read from its standard input, before it writes `listening <pid>`, one
line holding the JSON object `{"ice_servers": [<server>, …]}`, each `<server>` a STUN or TURN server
URL [RFC7064] [RFC7065] or an object `{urls, username?, credential?}` naming one, as the setting
`ice_servers` of hmz holds them, which it gives every node for its p2p carriers (Section 5.8.5),
and MUST then close its standard input; a line that is not such an object MUST end it with status
1, as Section 3.2.3 of [COGANCHOR-CONTROLLER] states.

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

## 4. The Node Wire

### 4.1. The connection of an edge

**4.1.1** Every direct edge MUST carry exactly one HTTP/2 connection [RFC9113], begun with prior
knowledge and with no upgrade, whose HTTP/2 client is the edge's client side and whose server is
its server side, whichever node opened the carrier beneath it.

**4.1.2** On that connection a request whose `content-type` is `application/grpc` or begins with
`application/grpc+` MUST be a gRPC call [GRPC-HTTP2] of a service of [`node.proto`](node.proto),
package `coganchor.v1`, encoded as protocol buffers; every other request MUST be an S3 request of
Section 4.4.

**4.1.3** A node MUST serve the services of [`node.proto`](node.proto) of the following table on
every edge whose server side it is, and no other:

| Role | Services |
| --- | --- |
| `anchor` | `Node`, `Fs`, `Exec`, `Tunnel`, and S3 on its exports |
| `cog` | `Node`, and S3 on the state directories of its turn (Section 5.5.6) |
| `relay` | none: a relay serves no direct edge |

A call of a service the node does not serve MUST be answered with the gRPC status `UNIMPLEMENTED`.

**4.1.4** Every path of a request MUST be a virtual path resolved through the server's exports
(Section 9), and of a cog through the directories of Section 5.5.6.

**4.1.5** A node MUST end every program and tunnel an edge's calls started once that edge's
connection ends.

### 4.2. `Node.Hello` and versions

**4.2.1** `Node.Hello` MUST be answered whenever it is called, and MUST answer `version`
(`coganchor <version>`), `protocol` (the node protocol, Section 2.11), `hostname`, `platform`
(`darwin` or `linux`), `pid`, `role`, `exports` (each with its `bucket`, longest virtual path first)
and `fence`, `{fs, net}` as Section 3.8.1 with no `--sandbox`.

**4.2.2** A node MUST accept a client whose `protocol` has the node's own major version and a minor
version no greater than its own, and MUST answer every other with the gRPC status
`FAILED_PRECONDITION` and the message `the target speaks protocol <protocol>, this Humanize speaks
<client protocol>`; a client MUST call nothing else of a node that refused its `Hello`.

**4.2.3** A client MUST NOT ask `Exec` for `hold` or `resize`, nor any operation, of a node whose
`role` does not serve it (Section 4.1.3), and MUST read a `fence` with both members false as a node
that can fence nothing.

### 4.3. `Fs`

**4.3.1** The methods of `Fs` MUST have the effects of the following table, every path resolved as
Section 4.1.4 states:

| Method | Effect | Reply |
| --- | --- | --- |
| `Stat` | none | `kind`, `mode`, `size`, `mtime_ns`, and `target` for a link; a final link is not followed |
| `ListDir` | none | one entry per name, in the directory's order, as `Stat` describes it; `mode` and `mtime_ns` of the directory |
| `Mkdir` | makes the directory with `mode`, `0o777` where absent | empty |
| `Rmdir` | removes the empty directory | empty |
| `Unlink` | removes the name | empty |
| `Rename` | renames `src` to `dst` | empty |
| `Symlink` | makes at `path` a symbolic link naming `target` | empty |
| `Link` | makes `dst` a hard link to what a symbolic link at `src` names, or to `src` | empty |
| `Readlink` | none | `target` |
| `Chmod` | applies `mode` masked to `0o7777` | empty |
| `Truncate` | sets the file's size to `size` | empty |
| `Utime` | sets `atime_ns` and `mtime_ns`; an absent one is kept, and both absent set both to now | empty |

**4.3.2** `Mkdir` with `parents` true MUST make every missing directory above the path and MUST
NOT fail where the path is already a directory.

**4.3.3** `Rename` with `replace` present and false MUST fail with `EEXIST` where `dst` exists, and
otherwise MUST replace `dst`.

### 4.4. S3

**4.4.1** A request that is not gRPC MUST be an Amazon S3 REST request [S3-API] in path style,
`/<bucket>/<key>`, of exactly the operations `GetObject`, `HeadObject`, `PutObject`,
`CreateMultipartUpload`, `UploadPart`, `CompleteMultipartUpload`, `AbortMultipartUpload` and
`ListObjectsV2`; any other MUST be answered with the S3 error `NotImplemented`.

**4.4.2** The bucket `e<index>` MUST name the export at `<index>` in the order the exports were
given, from 0, and a key MUST name the path, below that export's virtual path, whose bytes are the
key's percent-decoded bytes, whether or not they are UTF-8: a client MUST percent-encode every
byte of a key that is not an unreserved character of [RFC3986]; any other bucket MUST be answered with `NoSuchBucket`, and a key
naming a path outside the export (Section 4.8.3) with `AccessDenied`.

**4.4.3** A node MUST NOT check a signature and MUST ignore the headers `authorization`,
`x-amz-date`, `x-amz-content-sha256` and `x-amz-security-token`: the edge has already admitted its
client (Section 5.6). A client MUST NOT be asked for credentials.

**4.4.4** The operations MUST map onto the anchor's files as the following table states:

| Operation | Effect | Answer |
| --- | --- | --- |
| `GetObject` | none | the content of the regular file, of the byte range `Range` names where given, as the file was when opened |
| `HeadObject` | none | the file's size as `content-length` |
| `PutObject` | the file holds the request body, written as Section 4.4.6 states | `ETag` |
| `CreateMultipartUpload` | an upload of the key begins | `UploadId` |
| `UploadPart` | the part is kept with the upload | `ETag` of the part |
| `CompleteMultipartUpload` | the file holds the listed parts joined in their listed order, written as Section 4.4.6 states | `ETag` |
| `AbortMultipartUpload` | the upload and its parts are removed | none |
| `ListObjectsV2` | none | the regular files below `prefix`, keys in byte order, under `delimiter`, `max-keys` (1000 where absent) and `continuation-token` as [S3-API] states |

**4.4.5** Every answer that describes one file MUST carry `x-amz-meta-mode`, the decimal `st_mode`
of the file, type bits included, `x-amz-meta-mtime-ns`, its decimal modification time in
nanoseconds, `last-modified`, and `ETag`, the quoted text `<mtime_ns>-<size>`.

**4.4.6** A `PutObject` and a `CompleteMultipartUpload` MUST land the content on a sibling file
`<real>.hmz-<pid>-<n>.tmp` and rename it over the path, so that the path holds the old content or
the new and no other; MUST follow a symbolic link at the path; MUST make the directories above it;
MUST give the file the mode in the request's `x-amz-meta-mode` masked to `0o7777` where given, else
the mode the path already had; MUST set its modification time to the request's
`x-amz-meta-mtime-ns` where given; and MUST remove the sibling, and every part of an upload, where
the write fails, the upload is aborted, or the edge ends first.

**4.4.7** `GetObject` and `HeadObject` of a directory, and of a path that does not exist, MUST be
answered with `NoSuchKey`, and an operating-system failure with the S3 error `InternalError`; every
S3 error MUST carry the header `x-errno`, the decimal errno of the anchor machine: `EISDIR` for a
directory, `ENOENT` for a path that does not exist, and the failure's own otherwise.

### 4.5. Errors

**4.5.1** A failure of a gRPC call MUST be a gRPC status whose message is the `strerror` of the
failure, carrying the trailer `x-errno`, the decimal errno of the anchor machine, never translated
between platforms, and, where a path is concerned, the trailer `x-filename-bin` holding that real
path's bytes.

**4.5.2** The gRPC status code MUST be `NOT_FOUND` for `ENOENT`, `ALREADY_EXISTS` for `EEXIST`,
`PERMISSION_DENIED` for `EACCES` and `EPERM`, `INVALID_ARGUMENT` for `EINVAL`, `UNIMPLEMENTED` for
`ENOSYS`, and `FAILED_PRECONDITION` for every other errno.

**4.5.3** A node MUST answer: a path outside every export with `EACCES` and the message `path is
outside every export`; a relative path, a missing field or a value out of range with `EINVAL` and
the message `malformed <method> request: <why>`; an operating-system failure with its errno; and
any other failure with `EIO`.

**4.5.4** A client MUST give the program it serves the errno of `x-errno` as that program's own
error.

### 4.6. `Exec.Run`

**4.6.1** The first message of `Exec.Run` MUST be `start`, with a non-empty `argv`; a call whose
first message is not, or whose `start` is malformed, MUST fail with `EINVAL`. A later `start` MUST
fail the call with `EINVAL`.

**4.6.2** The anchor MUST rewrite every virtual path prefix of an export in each word of `argv`, in
`program` and in each value of `env`, wherever it stands between the start or end of the text, `/`,
white space or one of `'"=:,;()[]<>|&`, into its real path.

**4.6.3** The command's working directory MUST be `cwd` resolved through the exports, or, where
`cwd` is outside every export, the anchor user's home directory.

**4.6.4** The command's environment MUST be the anchor's own, overlaid with `env` less `DISPLAY`,
`HOME`, `HOSTNAME`, `HOSTTYPE`, `LOGNAME`, `MACHTYPE`, `MAIL`, `OLDPWD`, `OSTYPE`, `PATH`, `PWD`,
`SECURITYSESSIONID`, `SHELL`, `SHLVL`, `TEMP`, `TMP`, `TMPDIR`, `USER`, `WAYLAND_DISPLAY`, `_` and
every name beginning `Apple`, `DYLD_`, `HUMANIZE_`, `LD_`, `SSH_`, `XDG_`, `XPC_` or `__CF`; with
`PWD` the working directory; and, under `tty`, `TERM` `xterm-256color` where the anchor's has none.

**4.6.5** The command MUST run in a session of its own, on pipes, or under `tty` on a terminal of
the window `winsize` gives. A program given by a path that does not exist on the anchor machine
MUST be looked up by its last component on the command's `PATH`; `argv[0]` MUST stay as the client
sent it.

**4.6.6** The anchor MUST send the command's standard output as `output` messages of `stream` 1 and
its standard error of `stream` 2, both of `stream` 1 under `tty`. `stdin` messages MUST reach the
command's standard input in order, and one with `eof` true MUST close it after its `data`.

**4.6.7** `signal`, `resize` and `hold` MUST be passed to the command where it still runs, and
MUST be ignored where it does not. `resize` MUST set the window of the command's terminal to `rows`
by `cols`, each from 0 to 65 535. `hold` with `held` true MUST stop the reading of what the command
writes until a `hold` with `held` false, so that the command waits where it runs.

**4.6.8** The anchor MUST send `exited` last, once every output descriptor of the command has
reached its end and the command has exited, with `exit_code`, or `signal` where a signal ended it,
and MUST then end the call with the status `OK`. A program that cannot be started MUST fail the
call with its errno. A client that ends the call before `exited` MUST have the command's process
group sent `SIGKILL`.

### 4.7. `Tunnel.Open`

**4.7.1** The first message of `Tunnel.Open` MUST be `open`, and MUST open a TCP connection from
the anchor machine to `host` at `port` (from 0 to 65 535), trying every address the name resolves
to, each for 30 seconds.

**4.7.2** Every later `data` message of the client MUST be written to the connection in order,
those sent before it is open included; the connection's bytes MUST be sent to the client as `data`
messages; the client's end of its stream MUST shut the connection's writing half; and the call
MUST end with the status `OK` once the remote side ends.

**4.7.3** A name that does not resolve MUST fail with the resolver's own code as `x-errno` and its
message; a name that resolves to no address with `EHOSTUNREACH`; a connection that times out with
`ETIMEDOUT`.

### 4.8. Paths

**4.8.1** A path MUST cross the node wire as its bytes, and a control channel and the controller's
socket as a JSON text in which each byte `0xXX` of the path that cannot be decoded as UTF-8 is
written as the lone surrogate `\udcXX`, turned back into that byte at the operating system. Both sides MUST compare paths after
removing a leading `/private` where it names `/private/etc`, `/private/tmp` or `/private/var` as
whole segments, and after full Unicode case folding where the target's platform is `darwin`.

**4.8.2** The platforms a node MUST say are `darwin` and `linux`, and the platform whose file
system ignores case MUST be `darwin` alone.

**4.8.3** A virtual path MUST be absolute; `.` and empty segments MUST be dropped and `..` collapsed
before it is matched against an export, and a leading `//` of exactly two slashes kept.

## 5. The Control Channel and Edges

### 5.1. Control carriers

**5.1.1** A control channel MUST be one of the carriers of the following table:

| Carrier | Node | Trust |
| --- | --- | --- |
| the standard input and output of `coganchor cog --control stdio` or `coganchor anchor --control stdio`, started on the target directly or through `ssh`, `docker exec`, `container exec` or `srun` ([COGANCHOR-RUNTIME]) | started by the controller | trusted: the operating system or the carrier has already admitted the controller as the user |
| a TCP connection to `coganchor anchor --control tcp:…`, inside TLS-PSK under the anchor's secret, the controller as TLS client | started by the user, a `tcp://` target | untrusted |

**5.1.2** Lines MUST be carried directly on a trusted carrier, and on an untrusted carrier only
inside its TLS-PSK.

**5.1.3** A control channel MUST NOT be half-closed: a side that stops reading or writing it MUST
close it both ways.

### 5.2. Lines and JSON-RPC

**5.2.1** Every byte of a control channel, and of a session of the controller's socket
([COGANCHOR-CONTROLLER]), MUST belong to a line: one JSON object [RFC8259] in UTF-8 followed by a
line feed (0x0A), the object holding no line feed of its own, encoded with no white space between
its tokens.

**5.2.2** A reader MUST accept a line of up to 33 554 432 bytes before its line feed, and MUST close
the connection on a longer one; a writer MUST NOT send one.

**5.2.3** Every line MUST carry one JSON-RPC 2.0 request, notification or response [JSONRPC], with
`params` an object; a batch, and a line that is not JSON, MUST close the connection.

**5.2.4** A **call** is a request that carries `id`, a text or an integer not in use by another
call of that side still unanswered; a **notification** is one without. Each side MUST answer every
call it is sent exactly once, and MAY answer calls in another order than they were made.

**5.2.5** An error MUST carry `code`, `message`, one sentence saying why, and, where Section 5.3 or
[COGANCHOR-CONTROLLER] states further fields, `data`, an object holding them. The codes and the
meanings of the table of Section 5.6 of [COGANCHOR-CONTROLLER] MUST be those of every control
channel.

**5.2.6** A side MUST ignore a notification whose method it does not know, and a member of a result
or of a notification it does not know.

### 5.3. Control methods

**5.3.1** On a control channel the controller MUST send exactly the calls and notifications, and
the node exactly the notifications, of the following table; a call a node does not serve MUST be
answered with -32601 `There is no method <method>.`:

| Method | Sender | Kind | Params | Result |
| --- | --- | --- | --- | --- |
| `node.hello` | controller | call | `protocol` | as `Node.Hello` answers (Section 4.2.1), as JSON, paths as texts |
| `node.configure` | controller | call | `role`; `exports`; `edge_secrets`; `target_edge`; `ice_servers` | `{}` |
| `link.listen` | controller | call | `edge`, `side`; `tcp`; `p2p`; `unix`; `hop` | `{tcp, unix}` |
| `link.dial` | controller | call | `edge`, `side`; one of `tcp`, `p2p`, `unix` and `via`; `hop` | `{}` |
| `link.signal` | both | notification | `edge`, `signal` | none |
| `link.splice` | controller | call | `edge_a`, `edge_b` | `{}` |
| `link.close` | controller | call | `edge` | `{}` |
| `node.status` | node | notification | `edge`, `state`; `carrier`; `why` | none |
| `fs.<op>`, `exec.<op>`, `tunnel.<op>` | controller | call | Section 5.4 | Section 5.4 |
| `exec.output`, `exec.exited`, `tunnel.data` | node | notification | Section 5.4 | none |
| `turn.start`, `turn.stdin`, `turn.signal`, `turn.resize` | controller | call | Section 5.5 | Section 5.5 |
| `state.pull` | controller | call | `edge` | `{files}` |
| `turn.output`, `turn.exited` | node | notification | Section 5.5 | none |

**5.3.2** The first call on a control channel MUST be `node.hello`, and the second `node.configure`;
every other call before them MUST be answered with -32600 `The controller says node.hello and
node.configure first.` A `node.hello` whose `protocol` the node refuses (Section 4.2.2) MUST be
answered with 426, its `data` holding the node's `protocol`.

**5.3.3** `node.configure` MUST take: `role`, `cog`, `anchor` or `relay`, the role of a cog being
`cog` alone; `exports`, an array of `{virtual, real}`, given only to an anchor started without
`--export`, which MUST refuse it otherwise with 403 `This anchor serves the exports it was started
with.`; `edge_secrets`, an object mapping each edge name to the text of its edge secret, or to
`null` to forget it; `target_edge`, for a cog alone, the edge name of its target edge; and
`ice_servers`, an array of STUN and TURN servers as Section 3.5.3 states them. A node MUST accept `node.configure` again at
any time: `role` MUST then be the role first given, or 409 `A node keeps its role.`, `exports`
MUST replace the exports, and `edge_secrets` MUST be merged into those held.

**5.3.4** `link.listen` MUST make the node ready to carry the edge named, as its `side`, `client` or
`server`: with `tcp` true, the default, by listening on every address of the machine at a free
port, answering in `tcp` every `<address>:<port>` it listens at; with `p2p` true by answering an
offer of that edge (Section 5.8); with `unix` true by listening on a Unix-domain socket of its own
(Section 5.10 of [COGANCHOR-RUNTIME]), answering its path in `unix`, `null` otherwise, and refused
with 409 `The edge socket path is longer than 103 bytes.` where that path is longer. A node MUST
close every listener of an edge once a carrier of that edge is up or the edge is closed, and MUST
admit on each only the edge it was opened for (Section 5.6).

**5.3.5** `link.dial` MUST take exactly one of `tcp`, `p2p`, `unix` and `via`, and MUST open the
edge named, as its `side`: with `tcp`, an array of `<address>:<port>`, by connecting to each in
order, each for 10 seconds; with `p2p` true by offering it (Section 5.8); with `unix`, a path, by
connecting to it; with `via`, the name of a hop that is up, by carrying the edge inside that hop
(Section 5.9). It MUST be answered once the edge is up (Section 5.6.4), and with 503 `The edge
<edge> cannot be opened: <why>` once the carrier it was given has failed.

**5.3.6** An edge named in `link.listen` or `link.dial` whose edge secret the node does not hold
MUST be refused with 404 `There is no edge <edge>.`

**5.3.7** `link.close` MUST close the edge and every listener of it, ending what its connection
carried (Section 4.1.5), and MUST be answered whether or not the edge was up.

**5.3.8** A node MUST send `node.status` `{edge, state: "up", carrier}` once an edge is up,
`carrier` one of `tcp`, `p2p`, `unix` and `via`, and `{edge, state: "closed", why}` once an edge
that was up closes, `why` the reason as one sentence.

**5.3.9** A node MUST end every edge, program and tunnel of its control channel once that channel
ends.

**5.3.10** `hop` true on `link.listen` or `link.dial` MUST make the edge a hop (Section 5.9) on the
node it is called on: once up, the node MUST hold its carrier for a `link.dial` `{via}` and serve no
HTTP/2 on it. A relay MUST hold every edge as a hop, `hop` given or not.

### 5.4. Operations on the control channel

**5.4.1** An anchor MUST serve on its control channel the methods `fs.stat`, `fs.listdir`,
`fs.read`, `fs.write`, `fs.mkdir`, `fs.rmdir`, `fs.unlink`, `fs.rename`, `fs.symlink`, `fs.link`,
`fs.readlink`, `fs.chmod`, `fs.truncate`, `fs.utime`, `exec.start`, `exec.stdin`, `exec.signal`,
`exec.resize`, `exec.hold`, `tunnel.open` and `tunnel.send`, each with the params and the result
the method of the same name of [COGANCHOR-CONTROLLER] takes and answers, but without `anchor`, and
with `exec` and `tunnel` naming the node's own command and tunnel.

**5.4.2** The effect of each MUST be that of the operation of Section 4 it names: `fs.read` and
`fs.write` those of `GetObject` and `PutObject` (Section 4.4), the others those of `Fs` (Section
4.3), `Exec.Run` (Section 4.6) and `Tunnel.Open` (Section 4.7), paths given as texts (Section
4.8.1). Every failure MUST be answered with the errno the operation of Section 4 carries, as
Section 5.4.4 states: `fs.read` of a directory with `EISDIR`, of a path that does not exist with
`ENOENT`.

**5.4.3** An anchor MUST send the output of a command `exec.start` started as `exec.output`
`{exec, stream, data}`, `data` the base64 [RFC4648] of the bytes, and its end as `exec.exited`
`{exec, exit_code}` or `{exec, signal}`, last; and the bytes of a tunnel `tunnel.open` opened as
`tunnel.data` `{tunnel, data}`, and its end as `tunnel.data` `{tunnel, data: "", eof: true}`.

**5.4.4** An operating-system failure MUST be answered with 409, the message its `strerror`, and
`data` `{errno, strerror, filename}`, `errno` the anchor machine's own and `filename` the real path
concerned or `null`.

### 5.5. The turn of a cog

**5.5.1** A cog MUST run its program exactly once, when `turn.start` `{tty?, winsize?}` is called,
answering it once the program has started, on a terminal of the window `winsize` `[rows, cols]`
gives where `tty` is true and on pipes otherwise; a second `turn.start` MUST be answered with 409 `This cog has
already started its turn.`, and one before the target edge is up with 503 `The target edge is not
up.`

**5.5.2** The cog MUST give its program standard input, output and error of its own, never its
control channel, the cog itself staying on its pipes, and MUST send what the program writes as `turn.output` `{stream, data}`, `stream`
1 or 2 and `data` the base64 of the bytes, in the order written.

**5.5.3** `turn.stdin` `{data, eof?}` MUST write the base64-decoded `data` to the program's standard
input, and with `eof` true MUST then close it; `turn.signal` `{sig}` MUST send the signal `sig` to
the program; `turn.resize` `{rows, cols}` MUST set the window of the program's terminal where it
has one. Each MUST be answered `{}` whether or not the program still runs.

**5.5.4** Once the program has exited and every output of it has been sent, the cog MUST send
`turn.exited` `{exit_code}`, or `{signal}` where a signal ended it, last.

**5.5.5** A cog MUST NOT write anything but lines to its standard output, and MUST write its log to
its standard error.

**5.5.6** A cog MUST serve, on an edge whose server side it is, S3 on the directories its program
keeps its state in under `--native`, each a bucket `e<index>`: each `--project` directory in the
order given, then `--tell`.

**5.5.7** `state.pull` `{edge}` MUST be called on a cog the client side of `edge`, whose server
side is a cog, and MUST copy every key `ListObjectsV2` lists in each bucket `e<index>` the server
serves, by `GetObject`, to the path the key names below the directory of the same index of Section
5.5.6 on this cog's machine, landing each as `PutObject` does (Section 4.4.6) with the mode and
modification time the server gave it; it MUST be answered `{files}`, the number of files copied. An
`edge` that is not up MUST be refused with 503 `The edge <edge> is not up.`, a bucket of an index
this cog has no directory of, and a key with an empty or `..` segment, with 409 and the errno of
Section 5.4.4.

### 5.6. Edge carriers and TLS-PSK

**5.6.1** An edge MUST be carried by exactly one of: a TCP connection; the data channel of a WebRTC
connection (Section 5.8); a Unix-domain stream connection between two nodes of one user on one
machine; or a hop through a relay (Section 5.9).

**5.6.2** Every edge MUST carry its HTTP/2 connection inside TLS-PSK under its edge secret, whose
TLS client is the edge's client side, and the TLS server its server side, whichever opened the
carrier.

**5.6.3** A hop MUST carry, inside its own TLS-PSK under the hop's edge secret, the bytes of the
edge spliced through it, unread, and nothing else.

**5.6.4** A hop MUST be **up** once its TLS-PSK handshake has completed, and a direct edge once its
HTTP/2 connection is also established.

**5.6.5** A TLS-PSK handshake that does not complete within 30 seconds of the carrier opening, and
a connection that holds a PSK identity other than that of the edge's secret, MUST be closed.

### 5.7. Edge states

**5.7.1** For each direct edge it needs, the controller MUST pass through the states of the
following table, entering first the first state whose condition holds, and MUST NOT move back:

| State | Applies where | Controller's calls | Next on success | Next on failure |
| --- | --- | --- | --- | --- |
| `unix` | both nodes run on the controller's machine | `link.listen` `{unix: true, tcp: false}` on the server side; `link.dial` `{unix}` on the client side | up | `tcp` |
| `tcp` | always | `link.listen` on the server side; `link.dial` `{tcp}` on the client side | up | `tcp-back` |
| `tcp-back` | always | `link.listen` on the client side; `link.dial` `{tcp}` on the server side | up | `p2p` |
| `p2p` | always | `link.listen` `{p2p: true, tcp: false}` on the server side; `link.dial` `{p2p: true}` on the client side | up | `relay` |
| `relay` | a relay holds up both hops, each joining it to one node of the edge, each hop opened through the states `tcp`, `tcp-back` and `p2p` | `link.splice` on the relay; `link.dial` `{via}` on both nodes, each naming its own hop | up | failed |
| up | — | none | — | the state after the one it was up in, on `node.status` `closed` |
| failed | — | none | — | — |

**5.7.2** A failed edge MUST fail every method of [COGANCHOR-CONTROLLER] that needs it with 503
`<target> cannot be reached from here.`

**5.7.3** The controller MUST make a fresh edge secret for each state an edge or a hop enters, and
give it to both nodes of that edge or hop by `node.configure` before it calls them for that state;
it MUST forget the secret of a state, and have both nodes forget it, once the edge leaves that
state.

### 5.8. The p2p carrier

**5.8.1** A p2p carrier MUST be one WebRTC connection [RFC8831] whose offerer is the node `link.dial`
named and whose answerer is the node `link.listen` named, signalled by the signals of Section 5.8.3
alone, which the controller carries between the two control channels.

**5.8.2** The offer MUST open exactly one data channel, labelled `hmz`, ordered and reliable, whose
binary messages carry consecutive bytes of the carrier, each at most 16 384 bytes; a text message on
it MUST close it.

**5.8.3** A **signal** MUST be the JSON object `{"v": 1, "type": <type>, "sdp": <sdp>}`, `<type>`
`offer` or `answer` and `<sdp>` the session description as text, with exactly those keys, carrying
every ICE [RFC8445] candidate its side gathered, gathering being complete before it is sent. A node
MUST send its signal as `link.signal` `{edge, signal}` on its control channel; the controller MUST
send each to the other node of the edge as the same notification, and MUST drop a signal of an edge
whose other node it does not hold.

**5.8.4** A node MUST close a WebRTC connection whose data channel has not opened within 30 seconds
of its answer.

**5.8.5** The STUN and TURN servers of each node MUST be those of the following table and those of
`ice_servers` (Section 5.3.3); `coganchor` MUST NOT serve STUN or TURN of its own:

| Built-in STUN server |
| --- |
| `stun:stun.l.google.com:19302` |
| `stun:stun1.l.google.com:19302` |
| `stun:stun.cloudflare.com:3478` |
| `stun:global.stun.twilio.com:3478` |

### 5.9. Relays

**5.9.1** A relay MUST be a node of role `relay` the controller starts on its own machine, as
`coganchor anchor --control stdio` with no export, and MUST serve no direct edge.

**5.9.2** `link.splice` `{edge_a, edge_b}` MUST be called on a relay, both hops being up on it, and
MUST carry every byte read from either hop to the other, unread, until either ends, then close both;
it MUST be refused with 409 `The edge <edge> is not up here.` where either is not up.

**5.9.3** `link.dial` with `via` MUST run the edge's TLS-PSK, and its HTTP/2 connection, inside the
hop `via` names, as the edge's `side`; the two nodes of the edge MUST each be given `via` the hop
that joins it to the relay.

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

**6.7.1** The `fence` of an `ExecStart` (Section 4.6), and of `exec.start` (Section 5.4), MUST be an object of these keys: `rules`, an array of
`[path, access]`; `online`, a boolean, default true; `hosts`, an array of strings; `tmp`, an
absolute path other than `/` with no `..`, or empty; `write`, an array of paths each beginning `~/`
or absolute, with no `..`; `listen`, an array of ports from 1 to 65 535.

**6.7.2** The anchor MUST draw from `fence` a fence around its own paths: `.` the first export's real
path, each further export drawn as the workdir is, `~` the anchor user's home where it is a
directory other than `/` and else the first export, and the minimum of Section 6.2.2; and MUST run
the command beneath `coganchor internal fence` with it.

**6.7.3** A command whose `fence` this machine cannot hold MUST fail with `EPERM`, and one whose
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

**8.1.3** The controller starting a node on a machine other than its own, but for a `tcp://`
target, MUST start there the build for the platform the machine's `uname -sm` reports, and MUST
fail with `no coganchor built for <platform>: …` where there is none (Section 8.1.3).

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

**8.4.7** Losing the target edge MUST NOT stop the agent: work that needs the env machine MUST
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

**9.3** An anchor MUST end every process and tunnel an edge or a control channel started when that
edge or control channel ends (Section 9.3).

**9.4** An anchor MUST admit a control channel over TCP only inside TLS-PSK under the secret it was
given (Section 3.4.4), and an edge, whatever its carrier, only inside TLS-PSK under that edge's
secret (Section 5.6; Section 9.4).

**9.5** An anchor MUST serve an edge only where its control channel gave it that edge's secret, and
MUST forget the secret once the edge closes (Section 5.3.3; Section 9.5).

**9.6** A secret MUST NOT appear on any command line nor in any environment (Section 3.2.10;
Section 9.6).

## 10. Security Considerations

This section states no requirement of its own. It names the properties stated elsewhere in this
document on which the security of a user's machine and work depends.

- **What a serving half admits.** An anchor answers only paths under its exports, but runs any
  command it is asked to (Section 9.2); anyone who opens its control channel or one of its edges
  acts as its user on its machine. Over a pipe the starter already trusts the stream; over TCP,
  WebRTC, a relay or an edge socket the anchor admits only a peer holding the secret, inside TLS 1.3
  under a PSK with an (EC)DHE exchange (Section 5.6 and Section 9.4).
- **Edges.** Each edge has a secret of its own, made by the controller, given to its two nodes over
  their control channels and forgotten once it closes, so that an edge's secret opens no other edge
  (Section 5.7.3). A relay carries the TLS of the edge it splices, which it cannot read (Section
  5.6.3).
- **S3 without signatures.** The S3 requests of an edge carry no signature: the TLS-PSK beneath
  them has already admitted the client (Section 4.4.3).
- **Signals.** The controller carries WebRTC signals between nodes over their control channels;
  they cross no medium of anybody else, and the data channel they set up carries TLS-PSK (Section
  5.8).
- **Fences.** A fence is held by the kernel's Landlock, by bubblewrap's namespaces or by Seatbelt,
  never by the fenced program's cooperation; a fence that cannot be held in full refuses the program
  (Section 6.2.6, Section 6.3.4 and Section 6.4.5). Where the network is cut, the only way out is a
  proxy on loopback that passes the named hosts alone (Section 6.5).
- **Credentials.** A program run under `internal cred` reads the account's credentials, never those
  of whoever is signed in on the machine, and a path that cannot be answered fails rather than
  falls through (Section 7.1.2); staged copies are read-only caches (Section 7.2).
- **Secrets on command lines.** Secrets travel on a standard input or a control channel, never as an
  argument or in an environment (Section 3.2.10).
- **Hosts.** A host socket is of mode `0600` in a directory no other user can write, and a
  connection from another user is closed before the worker sees it (Section 3.9.4).

## 11. References

### 11.1. Normative References

- **[RFC2119]** Bradner, S., "Key words for use in RFCs to Indicate Requirement Levels", BCP 14, RFC
  2119, March 1997, <https://www.rfc-editor.org/info/rfc2119>.
- **[RFC3986]** Berners-Lee, T., Fielding, R., and L. Masinter, "Uniform Resource Identifier (URI):
  Generic Syntax", STD 66, RFC 3986, January 2005, <https://www.rfc-editor.org/info/rfc3986>.
- **[RFC4648]** Josefsson, S., "The Base16, Base32, and Base64 Data Encodings", RFC 4648, October
  2006, <https://www.rfc-editor.org/info/rfc4648>.
- **[RFC7064]** Nandakumar, S., Salgueiro, G., Jones, P., and M. Petit-Huguenin, "URI Scheme for the
  Session Traversal Utilities for NAT (STUN) Protocol", RFC 7064, November 2013,
  <https://www.rfc-editor.org/info/rfc7064>.
- **[RFC7065]** Petit-Huguenin, M., Nandakumar, S., Salgueiro, G., and P. Jones, "Traversal Using
  Relays around NAT (TURN) Uniform Resource Identifiers", RFC 7065, November 2013,
  <https://www.rfc-editor.org/info/rfc7065>.
- **[RFC8174]** Leiba, B., "Ambiguity of Uppercase vs Lowercase in RFC 2119 Key Words", BCP 14, RFC
  8174, May 2017, <https://www.rfc-editor.org/info/rfc8174>.
- **[RFC8259]** Bray, T., Ed., "The JavaScript Object Notation (JSON) Data Interchange Format", STD
  90, RFC 8259, December 2017, <https://www.rfc-editor.org/info/rfc8259>.
- **[RFC8445]** Keranen, A., Holmberg, C., and J. Rosenberg, "Interactive Connectivity Establishment
  (ICE): A Protocol for Network Address Translator (NAT) Traversal", RFC 8445, July 2018,
  <https://www.rfc-editor.org/info/rfc8445>.
- **[RFC8831]** Jesup, R., Loreto, S., and M. Tüxen, "WebRTC Data Channels", RFC 8831, January
  2021, <https://www.rfc-editor.org/info/rfc8831>.
- **[RFC9113]** Thomson, M., Ed., and C. Benfield, Ed., "HTTP/2", RFC 9113, June 2022,
  <https://www.rfc-editor.org/info/rfc9113>.
- **[JSONRPC]** JSON-RPC Working Group, "JSON-RPC 2.0 Specification", 4 January 2013,
  <https://www.jsonrpc.org/specification>.
- **[GRPC-HTTP2]** gRPC Authors, "gRPC over HTTP2", as of gRPC 1.76.0,
  <https://github.com/grpc/grpc/blob/v1.76.0/doc/PROTOCOL-HTTP2.md>.
- **[S3-API]** Amazon Web Services, "Amazon Simple Storage Service API Reference", API version
  2006-03-01, <https://docs.aws.amazon.com/AmazonS3/latest/API/>.
- **[SEMVER]** Preston-Werner, T., "Semantic Versioning 2.0.0", <https://semver.org/spec/v2.0.0.html>.
- **[COGANCHOR-CONTROLLER]** "The Humanize Protocol: the coganchor controller",
  [`controller.md`](controller.md).
- **[COGANCHOR-RUNTIME]** "The Humanize Protocol: coganchor Runtime", [`runtime.md`](runtime.md).
- **[CONCEPTS]** "The Humanize Protocol: Concepts", [`../concepts.md`](../concepts.md).
