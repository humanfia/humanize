# The Humanize Protocol: the coganchor controller

## Abstract

This document specifies the controller of `coganchor` as the programs that speak to it observe it:
how it starts, where its socket and record are, when it stops, and every method it answers on its
socket and every notification it sends there.

## Status of This Document

This document is one of the documents of the Humanize Protocol, which [README](../README.md)
lists. It is normative. It is cited by the tag [COGANCHOR-CONTROLLER], which also names the OpenRPC
document [`controller.json`](controller.json) beside it.

## Table of Contents

- [1. Introduction](#1-introduction)
- [2. Terminology](#2-terminology)
- [3. Lifecycle](#3-lifecycle)
  - [3.1. Starting](#31-starting)
  - [3.2. Running and stopping](#32-running-and-stopping)
  - [3.3. The record](#33-the-record)
  - [3.4. The socket](#34-the-socket)
- [4. Sessions](#4-sessions)
- [5. Methods](#5-methods)
  - [5.1. The methods](#51-the-methods)
  - [5.2. This machine and targets](#52-this-machine-and-targets)
  - [5.3. Turns](#53-turns)
  - [5.4. Anchors and files](#54-anchors-and-files)
  - [5.5. Commands and tunnels](#55-commands-and-tunnels)
  - [5.6. Errors](#56-errors)
  - [5.7. `sessions.migrate`](#57-sessionsmigrate)
  - [5.8. The OpenRPC document](#58-the-openrpc-document)
- [6. Security Considerations](#6-security-considerations)
- [7. References](#7-references)
  - [7.1. Normative References](#71-normative-references)

## 1. Introduction

The controller is the one process of `coganchor` that every other program of the user speaks to.
It answers on a Unix-domain socket of this machine alone, and from there starts cogs beside agents
and anchors on targets, speaks to each over its control channel, plans the edges between them, and
carries their files, commands, tunnels and turns back to its clients ([COGANCHOR]).

The key words "MUST", "MUST NOT" and "MAY" in this document are to be interpreted as described in
BCP 14 [RFC2119] [RFC8174] when, and only when, they appear in all capitals, as shown here.

The conventions for numbering and citation are those of [README](../README.md).

## 2. Terminology

**2.1** The terms of Section 2 of [COGANCHOR] carry their meanings here.

**2.2** A **client** is a process connected to the controller's socket; a **session** is one such
connection. A **call**, a **notification** and a **line** are those of Section 5.2 of [COGANCHOR].

**2.3** A **subscription** is a stream of notifications the controller sends one session under a
`sub`, a text unique within that session, named by the call that opened it.

**2.4** A **turn** is one run of a program that `turns.start` started; an **anchor handle** is the
text `anchors.open` answers, naming one anchor for the session that opened it; an **exec** and a
**tunnel** are the texts `exec.start` and `tunnel.open` answer.

**2.5** The **controller protocol** this document defines is `1.0.0`, a version of [SEMVER].

## 3. Lifecycle

### 3.1. Starting

**3.1.1** `coganchor controller --socket <path> --record <path>` (Section 3.5 of [COGANCHOR]) MUST
run in a session of its own, with no controlling terminal, and MUST NOT be a child of its starter.

**3.1.2** The controller MUST NOT bind its socket before it has read the first line of its standard
input, as Section 3.5.3 of [COGANCHOR] states. Once it has written `listening <pid>` it MUST hold
`/dev/null` as its descriptor 0 and, as its descriptor 1, what its descriptor 2 refers to.

**3.1.3** Once its socket is bound, `coganchor controller` MUST write `listening <pid>` and a line
feed to standard output, `<pid>` the controller's process id, and its starter's process MUST exit
with status 0; where it fails before, it MUST write `hmz: <reason>` and a line feed to standard
error and exit with status 1.

**3.1.4** A process of the user that needs the controller and finds none running (Section 3.3.3)
MAY start one; of two started together, the one that does not hold the record ends as Section 3.3.2
states, and the other serves both.

### 3.2. Running and stopping

**3.2.1** The controller MUST be **idle** while it holds no session and no node, and MUST exit with
status 0 once it has been idle for `--idle` seconds, 600 where it is not given.

**3.2.2** On `SIGTERM` or `SIGINT` the controller MUST close every session, end every node it
started, and exit with status 0. It MUST ignore `SIGHUP`.

**3.2.3** A line on its standard input that is not the object of Section 3.5.3 of [COGANCHOR] MUST
write `hmz: the first line of standard input is not {"ice_servers": [...]}` and end the controller
with status 1, as every failure before `listening <pid>` does (Section 3.1.3).

**3.2.4** On exit the controller MUST remove its socket, and MUST NOT remove its record or
`<record>.lock`.

**3.2.5** While it runs, the controller MUST update the modification time of its socket, its record
and `<record>.lock` at least once every 3600 seconds.

### 3.3. The record

**3.3.1** The controller MUST hold an exclusive `flock` on `<record>.lock` from before it binds its
socket until it exits.

**3.3.2** Where another process holds that lock, `coganchor controller` MUST write `hmz: <record> is
held by pid <pid>` and a line feed to standard error and exit with status 1, `<pid>` the `pid` of
the record, and MUST NOT touch the socket.

**3.3.3** A reader MUST take a controller as running exactly while a shared `flock` on
`<record>.lock` cannot be granted.

**3.3.4** The record MUST be a JSON object of mode `0600`, written by atomic replacement once the
lock of Section 3.3.1 is held and before the socket is bound, holding exactly the keys `pid` (integer, the controller's process id), `started`
(number, the Unix time it started), `socket` (string, the absolute path of its socket), `version`
(string, `coganchor <version>`) and `protocol` (string, the controller protocol).

### 3.4. The socket

**3.4.1** The controller MUST remove whatever is at the path of its socket and bind there a
Unix-domain stream socket of mode `0600`, and MUST fail as Section 3.1.3 states where the directory
holding it is not a directory owned by the user that no other user can write.

**3.4.2** The controller MUST close every connection whose peer's user id is not its own, and MUST
listen on no other socket: a client reaches the controller on this machine alone.

**3.4.3** Every session MUST be trusted: the operating system has already admitted its client as
the user, and the session carries lines directly (Section 5.2 of [COGANCHOR]).

## 4. Sessions

**4.1** A client MUST send calls and the notification `session.cancel`; the controller MUST send
responses and notifications, and MUST NOT send a call; a call the controller does not serve MUST be
answered with -32601.

**4.2** The first call of a session MUST be `session.hello`; any other first call MUST be refused
with -32600, `A client says session.hello first.`, and `session.hello` called again with -32600,
`This session has already said hello.`

**4.3** `session.hello` MUST take `protocol`, the client's controller protocol, and `client`,
`{name, kind}`, `kind` one of `daemon`, `worker` and `cli`, and MUST be answered with `version`
(`coganchor <version>`), `protocol` (the controller protocol) and `pid` (the controller's process
id).

**4.4** The controller MUST accept a client whose protocol has its own major version and a minor
version no greater than its own, and MUST refuse every other with 426, `The controller speaks
protocol <protocol>.`, its `data` holding the controller's `protocol`.

**4.5** `session.cancel` `{id}` MUST ask the controller to give up a call of that session; the
controller MAY carry it on, and MUST answer a call it gives up with -32800.

**4.6** A call of one session MUST NOT delay the calls or notifications of another, and a call to
one anchor, exec, tunnel or turn MUST NOT delay a call to another.

**4.7** Every turn, anchor handle, exec, tunnel, subscription and pending write a session opened
MUST end once that session closes, and every node the controller started for them alone MUST then
end.

**4.8** The controller MUST NOT wait on a session that does not read: where more than 67 108 864
bytes of lines wait to be sent to a session, the controller MUST close that session.

## 5. Methods

### 5.1. The methods

**5.1.1** The controller MUST serve exactly the methods of [`controller.json`](controller.json),
and send exactly its notifications, each as the following sections state:

| Method | What it does | Section |
| --- | --- | --- |
| `session.hello`, `session.cancel` | open a session; give up a call | 4 |
| `targets.check`, `fence.able`, `procs.run` | ask a target what it is; ask this machine what it can fence; run a program on this machine | 5.2 |
| `turns.start`, `turns.stdin`, `turns.signal`, `turns.resize`; `turns.output`, `turns.exited` | run a program, beside a cog where one is asked for | 5.3 |
| `anchors.open`, `anchors.close`, `fs.stat`, `fs.listdir`, `fs.read`, `fs.write`, `fs.mkdir`, `fs.rmdir`, `fs.unlink`, `fs.rename`, `fs.symlink`, `fs.link`, `fs.readlink`, `fs.chmod`, `fs.truncate`, `fs.utime` | serve a target's files | 5.4 |
| `exec.start`, `exec.stdin`, `exec.signal`, `exec.resize`, `exec.hold`; `exec.output`, `exec.exited`; `tunnel.open`, `tunnel.send`; `tunnel.data` | run a command on a target; open a TCP connection from it | 5.5 |
| `sessions.migrate` | move a turn's state to another harness machine | 5.7 |

**5.1.2** Every `data` of a method or notification MUST be the base64 [RFC4648] of the bytes it
carries, and every path a text.

### 5.2. This machine and targets

**5.2.1** `targets.check` `{target, exports?, token?}` MUST start, for the length of the call, an
anchor on the target the spelling `target` names, serving `exports` (an array of `{virtual, real}`,
`[]` where absent), and MUST answer `{hostname, platform, pid, exports, fence}` as its `node.hello`
answers them (Section 5.3 of [COGANCHOR]). `token` MUST be the text of the secret of a `tcp://`
target, and MUST be given for one.

**5.2.2** `fence.able` `{policy?, sandbox?}` MUST answer the object `coganchor internal able`
writes on this machine with that `--policy` and `--sandbox` (Section 3.8 of [COGANCHOR]).

**5.2.3** `procs.run` `{argv, cred?, fence?, cwd?, env?, input?, timeout?}` MUST run `argv` on this
machine, beneath `coganchor internal cred` where `cred` `{map, keep}` is given (each an array of
`[from, to]`) and beneath `coganchor internal fence` where `fence` `{policy, sandbox?}` is given, in
`cwd`, with `env` as its whole environment where given and the controller's otherwise, `input` as
its standard input, and MUST answer `{exit_code, stdout, stderr}`, or `{signal, stdout, stderr}`
where a signal ended it. A program still running `timeout` seconds after it started MUST be sent
`SIGKILL` with its process group, and answered with `signal` 9. More than 8 388 608 bytes on either
output MUST be answered with 413 and the program sent `SIGKILL`.

### 5.3. Turns

**5.3.1** `turns.start` `{cog?, argv, cwd?, env?, cred?, fence?, tty?, winsize?}` MUST run `argv`,
and MUST answer `{turn, sub, pid?}` once it runs, `pid` the process id of the program, or of its
cog, where that runs on this machine:

- with `cog`, an object whose keys are the options of `coganchor cog` (Section 3.3.1 of
  [COGANCHOR]) but `--control` and `--log-level`, without their leading `--`, a value being the
  option's text, `true` for an option that takes none, and an array for a repeatable one, as the
  program of a cog started on the harness machine `cog.harness` names, its target edge up before the
  program runs (Section 5.5 of [COGANCHOR]); `cog.token` MUST be the text of the secret of a `tcp://`
  `cog.target`, which the controller reaches the anchor with and gives the cog no part of;
- without `cog`, or with `cog` an empty object, as a program of this machine.

**5.3.2** The program, or the cog, MUST run in `cwd`, with `env` as its whole environment where
given and the controller's otherwise, beneath `coganchor internal cred` and `coganchor internal
fence` as Section 5.2.3 states for `cred` and `fence`. With `tty` true the program MUST run on a
terminal of the window `winsize` `[rows, cols]` gives, a cog being asked so by `turn.start` `{tty,
winsize}` (Section 5.5.1 of [COGANCHOR]) and itself staying on its pipes.

**5.3.3** The controller MUST send what the program writes as `turns.output` `{sub, stream, data}`,
`stream` 1 or 2, in the order written, and, last, `turns.exited` `{sub, exit_code}` or `{sub,
signal}`.

**5.3.4** `turns.stdin` `{turn, data, eof?}`, `turns.signal` `{turn, sig}` and `turns.resize` `{turn,
rows, cols}` MUST have the effects of `turn.stdin`, `turn.signal` and `turn.resize` (Section 5.5.3
of [COGANCHOR]) on the turn, and MUST be answered `{}` whether or not it still runs. A `turn` that
is not open on the session MUST be refused with 404, `There is no turn <turn>.`

**5.3.5** A turn whose cog cannot be started, or whose target edge fails (Section 5.7 of
[COGANCHOR]), MUST fail `turns.start` with 503, and a program that cannot be started with 409 and
its `errno` (Section 5.6.3).

### 5.4. Anchors and files

**5.4.1** `anchors.open` `{target, exports, token?}` MUST start an anchor on the target the
spelling `target` names, serving `exports`, an array of `{virtual, real}`, and MUST answer
`{anchor}`, a handle unique within the session. For a `tcp://` target it MUST reach the anchor
listening there with the secret whose text `token` holds, and `exports` MUST be `[]`, the anchor
serving its own.

**5.4.2** `anchors.close` `{anchor}` MUST end the handle, every exec and tunnel opened on it, and the
anchor where no other handle names it.

**5.4.3** Each method `fs.<op>` MUST take `anchor` and the params of the following table, and MUST
have the effect of `fs.<op>` on that anchor's control channel (Section 5.4 of [COGANCHOR]):

| Method | Params | Result |
| --- | --- | --- |
| `fs.stat` | `path` | `{kind, mode, size, mtime_ns}`, and `target` for a link; `kind` one of `file`, `dir`, `link` and `other` |
| `fs.listdir` | `path` | `{entries, mode, mtime_ns}`, each entry as `fs.stat` answers it plus `name` |
| `fs.read` | `path`; `offset` (0); `length` (1 048 576) | `{data, eof, size, mode, mtime_ns}` |
| `fs.write` | `path`, `data`; `offset` (0); `mode`; `mtime_ns`; `eof` (true) | `{size}` |
| `fs.mkdir` | `path`; `mode`; `parents` (false) | `{}` |
| `fs.rmdir`, `fs.unlink` | `path` | `{}` |
| `fs.rename` | `src`, `dst`; `replace` | `{}` |
| `fs.symlink` | `path`, `target` | `{}` |
| `fs.link` | `src`, `dst` | `{}` |
| `fs.readlink` | `path` | `{target}` |
| `fs.chmod` | `path`, `mode` | `{}` |
| `fs.truncate` | `path`, `size` | `{}` |
| `fs.utime` | `path`; `atime_ns`; `mtime_ns` | `{}` |

**5.4.4** `fs.read` MUST answer at most `length` and at most 1 048 576 bytes of the file from
`offset`, `eof` whether they reach its end, and `size`, `mode` and `mtime_ns` of the file as opened
for that call.

**5.4.5** `fs.write` with `offset` 0 MUST begin a pending write of `path` for the session, in place
of any pending one; with another `offset` it MUST append to the pending write of `path` where
`offset` is the length written so far, and be refused with 409, `Write at <size>.`, otherwise. With
`eof` true the pending write MUST land as `PutObject` does (Section 4.4.6 of [COGANCHOR]), with
`mode` and `mtime_ns` where given. `data` MUST hold at most 1 048 576 bytes, and more MUST be
refused with 413. A pending write unused for 600 seconds MUST be dropped.

**5.4.6** An `anchor` that is not open on the session MUST be refused with 404, `There is no anchor
<anchor>.`

### 5.5. Commands and tunnels

**5.5.1** `exec.start` `{anchor, argv, program?, cwd, env, tty, winsize?, fence?, sandbox?}` MUST
run the command on the anchor as `Exec.Run` does (Section 4.6 of [COGANCHOR]), `fence` the object of
Section 6.7.1 of [COGANCHOR] and `sandbox` the backend the anchor holds it with (Section 6.3 of
[COGANCHOR]), and MUST answer `{exec, sub}` once it runs; the controller MUST send its
output as `exec.output` `{sub, stream, data}` and, last, `exec.exited` `{sub, exit_code}` or `{sub,
signal}`.

**5.5.2** `exec.stdin` `{exec, data, eof?}`, `exec.signal` `{exec, sig}`, `exec.resize` `{exec,
rows, cols}` and `exec.hold` `{exec, held}` MUST have the effects of the messages of the same names
of `Exec.Run` (Section 4.6 of [COGANCHOR]), and MUST be answered `{}` whether or not the command
still runs. An `exec` that is not open on the session MUST be refused with 404, `There is no exec
<exec>.`

**5.5.3** `tunnel.open` `{anchor, host, port}` MUST open a TCP connection from the anchor's machine
as `Tunnel.Open` does (Section 4.7 of [COGANCHOR]), and MUST answer `{tunnel, sub}` once it is open;
the controller MUST send its bytes as `tunnel.data` `{sub, data}` and its end as `tunnel.data`
`{sub, data: "", eof: true}`.

**5.5.4** `tunnel.send` `{tunnel, data, eof?}` MUST write `data` to the connection and, with `eof`
true, then shut its writing half. A `tunnel` that is not open on the session MUST be refused with
404, `There is no tunnel <tunnel>.`

### 5.6. Errors

**5.6.1** An error MUST carry `code`, `message`, one sentence saying why, and, where this section
states further fields, `data`.

**5.6.2** The codes MUST be those of the following table, on the controller's socket and on every
control channel alike:

| Code | Meaning |
| --- | --- |
| -32700 | The line does not hold JSON: `Send JSON.` |
| -32600 | Not a JSON-RPC 2.0 request, or a call before `session.hello` or `node.hello` |
| -32601 | No such method: `There is no method <method>.` |
| -32602 | Parameters not as [`controller.json`](controller.json) states: `<method> takes no <names>.`, `<method> takes <name> as <type>.` or `<method> needs <name>.` |
| -32603 | A failure the method does not anticipate: `Something went wrong here: <why>` |
| -32800 | The call was given up: `The call was cancelled.` |
| 400 | A value the method refuses |
| 403 | Refused to this caller |
| 404 | What the call names does not exist |
| 409 | Refused in the state things are in, an operating-system failure on an anchor included |
| 413 | More than a call or an answer here can carry |
| 426 | Another protocol version |
| 501 | A method this controller does not carry out |
| 502 | A node did not answer |
| 503 | What the call needs cannot be reached now |

**5.6.3** An operating-system failure on an anchor, or of a program the controller cannot start,
MUST be answered with 409, the message its `strerror`, and `data` `{errno, strerror, filename}`,
`errno` the failing machine's own, never translated between platforms, and `filename` the real path
concerned or `null`; a client MUST raise it as that errno.

**5.6.4** A node whose control channel ends while a call to it is carried out MUST fail that call
with 502, `The node on <target> ended.`

### 5.7. `sessions.migrate`

**5.7.1** `sessions.migrate` `{turn, to_harness}` MUST copy the state a turn that has exited keeps
on its harness machine (Section 5.5.6 of [COGANCHOR]) to the harness machine the target spelling
`to_harness` names, and MUST answer `{files}`, the number of files copied. It MUST start two cogs
with the turn's own options and program, one on the turn's harness machine and one on
`to_harness`, call `turn.start` on neither, bring up an edge whose server side is the first and
client side the second (Section 5.7 of [COGANCHOR]), call `state.pull` on the second (Section 5.5.7
of [COGANCHOR]), answer as it answers, and then end both. A turn that ran without a cog MUST be
answered `{files: 0}`.

**5.7.2** A turn that still runs MUST be refused with 409, `The turn <turn> still runs.`

**5.7.3** A controller MAY refuse `sessions.migrate` with 501, `This controller does not migrate
sessions.`

### 5.8. The OpenRPC document

**5.8.1** [`controller.json`](controller.json) MUST be an OpenRPC 1.3 document [OPENRPC-SPEC]
listing every method the controller serves, each with `paramStructure` `by-name`, the JSON Schema
of each parameter and of its result, and the errors it answers; a method it does not list MUST NOT
be served. It is normative, and its `info.version` is the controller protocol.

**5.8.2** OpenRPC has no object for a notification the server sends; the document MUST list each
under the extension `x-notifications` of its root, an array of objects holding `name`, `summary` and
`params` as a method object holds them, and no `result`. A notification the client sends,
`session.cancel`, MUST be listed among the methods with the extension `x-notification` `true`, and
no `result` and no `errors`.

**5.8.3** Where the document and this document disagree on a method's parameters or result, this
document MUST state the intended behaviour.

## 6. Security Considerations

This section states no requirement of its own. It names the properties stated elsewhere in this
document on which the security of a user's machine and work depends.

- **This machine alone.** The controller listens on one Unix-domain socket of mode `0600` in a
  directory no other user can write, closes a connection from another user, and listens on nothing
  else (Section 3.4).
- **What a session reaches.** A session acts as the user on every target the user can reach, and
  runs any program on this machine (Section 5.2.3 and Section 5.3).
- **Secrets.** The secret of a `tcp://` target reaches the controller as a parameter of a call on
  its socket, never on a command line, and reaches the anchor inside TLS-PSK (Section 5.4.1).

## 7. References

### 7.1. Normative References

- **[RFC2119]** Bradner, S., "Key words for use in RFCs to Indicate Requirement Levels", BCP 14, RFC
  2119, March 1997, <https://www.rfc-editor.org/info/rfc2119>.
- **[RFC4648]** Josefsson, S., "The Base16, Base32, and Base64 Data Encodings", RFC 4648, October
  2006, <https://www.rfc-editor.org/info/rfc4648>.
- **[RFC8174]** Leiba, B., "Ambiguity of Uppercase vs Lowercase in RFC 2119 Key Words", BCP 14, RFC
  8174, May 2017, <https://www.rfc-editor.org/info/rfc8174>.
- **[SEMVER]** Preston-Werner, T., "Semantic Versioning 2.0.0", <https://semver.org/spec/v2.0.0.html>.
- **[OPENRPC-SPEC]** OpenRPC, "OpenRPC Specification", version 1.3.2,
  <https://spec.open-rpc.org/>.
- **[COGANCHOR]** "The Humanize Protocol: coganchor", [`coganchor.md`](coganchor.md).
