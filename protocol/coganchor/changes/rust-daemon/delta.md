# What coganchor's contract does not say

Nothing here is in force, and nothing of it has been asked before. Each proposal can be taken or
refused by itself; C3, C5 and C8 are for the user to choose. The numbers go on from those of the proposals approved
at b7c5f4158. Code is named by its path under `packages`; "the Python daemon" is the one this
daemon replaces, at 3c92922b0.

## Compatibility

- **Level:** `additive`
- **Migration:** None. No message changes its form: 3.7.0 of `control.openrpc.json` and 2.6.0 of `openrpc.json`, both approved, stand as they are.

## Proposals

### C2 A machine at `tcp://` is never merged with another

- **What:** Two anchors that listen for themselves on one machine, each reached by its own `tcp://` address, stay two, even where they run as the same user.
- **Where:** `hmz-coganchor/src/controller/nodes.rs:241-258,288-298`, where one channel is merged into another. REQ-COGANCHOR-007 has them merged; `coganchor.1.scd:307-312` says an anchor started with `--export` serves those exports alone. Both cannot hold. The code is still to be changed, and with it the test of the requirement, whose two addresses of one machine are `tcp://` ones.
- **Python daemon:** The same, as coganchor is the same program.
- **If refused:** Of two anchors started with `--export /a` and `--export /b` on one machine, the second is answered by the first: `/b` is refused, though its owner opened it.
- **Advice:** Take it. What the owner of a machine opened is what counts.

### C3 Commands, harnesses and flows each have a channel of their own

- **What:** On another machine, up to three coganchor processes with a channel each serve one user: one for the commands and files of envs, one for harness CLIs, one for flows. The contract promises a single one. Two kinds of target have more: each `tcp://` address a channel of its own (C2), and each anchor of a `slurm://` job one of its own, as each is a program started inside the job.
- **Where:** `hmz-coganchor/src/controller/nodes.rs:453-470` (anchors), `controller/turns.rs:342` (harnesses), `controller/flows.rs:89-93` (flows); REQ-COGANCHOR-010, INV-COGANCHOR-003 and INV-COGANCHOR-004.
- **Python daemon:** The same with two: it ran no flow on another machine.
- **To choose:** Either the contract says what is so, or the code is changed to use the one node. Nobody notices a difference in what works: the single node saves one or two processes and connections on each machine. The change touches how every turn, command and file of another machine travels.
- **If refused:** The change of the code is to be made as a piece of work of its own, and until then the contract is broken.
- **Advice:** Take it: have the contract say what is so. The single node can still be made later, when it is worth the risk.

### C8 What a flow on another machine does in an env goes through the daemon

- **What:** A flow that runs on another machine (`--flow-env`) sends every command and file of an env as a call to the daemon, which carries it out and sends the answer back the same way. That is so even where the env is on the flow's own machine. The contract promises the opposite: REQ-COGANCHOR-014 and INV-COGANCHOR-006 have all of it go over an edge between the two machines alone, and never over the control channel or the daemon.
- **Where:** `hmz-coganchor/src/controller/flows.rs:285-334` brings such an edge up and `src/node/flow.rs:370-411` notes the grant, but nothing reads that note and the worker is told nothing of it; the daemon never calls `flows.grant_scope` (`hmz-daemon/src/coganchor/flows.rs:114`, called by a test alone). What a file holds travels in pieces of at most 45056 bytes (`hmz-wire/src/flow.rs:24`).
- **Python daemon:** It took `--flow-env` and ran the flow on its own machine all the same, so nothing had to go round. That a flow really runs on another machine is new. It had code that would have asked for the grant, which its tests alone ran.
- **To choose:** Either the contract says what is so, or the direct way is built. Nothing works differently, and nobody gets at more than the contract allows. But what the files hold passes through the daemon's machine, large files take longer, and they share the channel with everything else on that machine.
- **If refused:** The direct way is to be made as a piece of work of its own, and until then the contract is broken. It is a large one: `protocol/flow` has no way for a worker to use an edge, so that contract changes too.
- **Advice:** Take it: have the contract say what is so. The direct way can still be made later, as a feature. `docs/maintainer/architecture.md`, which says that the control channel never carries what files hold, is corrected with it.

### C4 A node without what is asked of it is refused at once

- **What:** `coganchor attach node --cap flow` says which capability is missing and ends with 1, where the node that listens was started by hand without it.
- **Where:** `hmz-coganchor/src/node/attach.rs:131-134` looks at the build alone. REQ-COGANCHOR-008 asks for "the requested capability set", and nothing says what happens where it is not there. The code is still to be written.
- **Python daemon:** The same as the code.
- **If refused:** Such a flow fails at its first call, with a message that does not name the cause. Humanize itself always starts a node with all three, so only a node started by hand is met.
- **Advice:** Take it.

### C5 `SSLKEYLOGFILE`

- **What:** Where the variable names a file, coganchor appends to it the secrets of its encrypted connections between machines, for whoever has to look into them with a network analyzer.
- **Where:** `hmz-coganchor/src/net/psk.rs:152-164`. The connector does the same (`hmz-connector/src/net/psk.rs:152`) and its manifest says so; coganchor's names neither the variable nor the file.
- **Python daemon:** The same.
- **To choose:** Whoever has that file and can record the connection can read what went over it, sign-ins among it. Browsers and other programs go by the same variable, so it may be set for one of those and forgotten.
- **If refused:** It is taken out of coganchor, and its connections between machines can no longer be looked into. The connector keeps it, for the connection of a device of the user's to the daemon: that is in what is approved.
- **Advice:** Take it. Nothing is written unless the user sets the variable, and the connector does the same.

### C6 What a harness saved is put back into its real home

- **What:** A harness runs in a home laid out for it, made of links to the user's own. Where it wrote a file anew in place of a link, coganchor puts that file back where the link led as the turn ends, whole and never over a newer one. Where the user's own file is itself a link, into a directory of dotfiles say, the file it leads to is the one replaced. The paths kept in the harness's databases are corrected as the turn ends, and once more as the next home is made, for a turn that was killed. The directories its sessions are kept in are made as the home is. All this is done in the user's real home of that harness, or in the directory that keeps the session, on the machine the harness ran on, and within the agent's fence.
- **Where:** `hmz-coganchor/src/cog/homes.rs:500,606-683,764,771-795,822-868,886-925`; `cog/homes/records.rs:47`; `cog/homes/scripts.rs:64,98-160`. `effects.yaml` names only `{harness:home}/v2/sqlite/` of all this.
- **Python daemon:** The same.
- **If refused:** What a harness saves in a turn is lost with the turn: a refreshed sign-in, its settings, its history.
- **Advice:** Take it. It is the one place where files of the user's own are changed that the manifest does not name.

### C7 Lines the documents lack, and lines nothing stands behind

- **What:** Smaller files, programs and a signal, written down in `effects.yaml`; the mirrors taken out of it, which coganchor no longer makes on another machine; and `COGANCHOR_LOG` and `RUST_LOG` taken out of coganchor(1), as nothing reads them. `--log-level` says how much is logged.
- **Where:** `hmz-coganchor/src/transport/road.rs:237-243,448-470`; `cog/shadow/registry.rs:122-153`; `node/control.rs:1709,1716`; `fence/wrap.rs:506-512`; `controller/mod.rs:163-169`; `transport/ship.rs:150`; `cog/drive/scripts.rs`; `cog/homes/scripts.rs`; `cog/standin.rs:36`; `sys/procfs.rs:407-530`; `fence/policy.rs:1500`; `node/attach.rs:186-193`; `log.rs`; `coganchor.1.scd:385-391,791`.
- **Python daemon:** The same.
- **If refused:** The documents say less than is done in some places and more in others.
- **Advice:** Take it. Nothing changes in what is done.

## Inbound Contract Diff

C7, `coganchor.1.scd`:

```diff
-	mirrors in *mirrors*, both refused unless the far user's alone under
-	*owned=1*; with no *argv*, each command runs here as it is. Values are
+	refused unless the far user's alone under *owned=1*; *mirrors* (absolute) is
+	taken and has no effect; with no *argv*, each command runs here as it is. Values are
```

```diff
-*COGANCHOR_LOG*, *RUST_LOG*
-	Optional diagnostic log filter written to standard error or the node's
-	log file.
-
```

C7, `openrpc.json`, `info.description`:

```diff
-`cache` and `mirrors` are absolute directories there holding coganchor and the mirrors, by default `${XDG_CACHE_HOME:-$HOME/.cache}/hmz` and `.../hmz-mirrors` as the far side expands them; `owned=1` refuses directories that are not the far side's user's alone;
+`cache` is an absolute directory there holding coganchor, by default `${XDG_CACHE_HOME:-$HOME/.cache}/hmz` as the far side expands it; `mirrors`, an absolute directory, is taken and has no effect; `owned=1` refuses a `cache` that is not the far side's user's alone;
```

C3, `coganchor.1.scd`, *controller*:

```diff
-one control channel to each shared anchor and cog it reaches (one
-*attach anchor* or *attach cog* process each), carrying every turn and
+one control channel to each shared anchor, each shared cog and, for
+flows, each shared node it reaches (one *attach anchor*, *attach cog* or
+*attach node* process each), carrying every turn and
```

C3, `coganchor.1.scd`, *attach node*:

```diff
-*harness*, and optionally *flow* capabilities concurrently over one
-shared control channel per *(machine_id, uid)*. Under *--cap flow*, the
+*harness*, and optionally *flow* capabilities to any number of control
+channels at once. Under *--cap flow*, the
```

C3, `control.openrpc.json`, the description of `node.configure`:

```diff
-one control channel serves `work` (`scope.open`, `fs.*`, `exec.*`, `tunnel.*`), `harness` (`turn.*`, `state.*`), and `flow` (`flow.*`) concurrently.
+one control channel can serve `work` (`scope.open`, `fs.*`, `exec.*`, `tunnel.*`), `harness` (`turn.*`, `state.*`), and `flow` (`flow.*`) concurrently; the controller keeps one for each of the three.
```

C3, `openrpc.json`, the description of `flows.start`:

```diff
-Routes `flow.start` over the pooled unified `node` control channel for `(machine_id, uid)` of `target`
+Routes `flow.start` over the pooled `node` control channel for the flows of `(machine_id, uid)` of `target`
```

C4, `coganchor.1.scd`, *attach node*:

```diff
-where no node comes to listen within 30 seconds or one cannot be started.
+where no node comes to listen within 30 seconds, one cannot be started, or
+the one that listens lacks a capability *--cap* asks for, which it names.
```

C5, `coganchor.1.scd`, ENVIRONMENT:

```diff
+*SSLKEYLOGFILE*
+	The file the TLS secrets of each connection between machines are
+	appended to, where it is set.
+
```

C8, `openrpc.json`, the summary of `flows.grant_scope`:

```diff
-Grant a running flow worker scoped data-plane access to an open Env (anchor handle) on NodeWork.
+Note an open Env (anchor handle) on NodeWork as granted to a running flow worker, and hold an edge to it.
```

C8, `control.openrpc.json`, the summary of `flow.grant_scope`:

```diff
-Bind a controller-brokered NodeFlow-to-NodeWork data edge and scope to a running flow worker.
+Note a controller-brokered NodeFlow-to-NodeWork data edge and scope as granted to a running flow worker.
```

C8, `openrpc.json`, the description of `flows.grant_scope`:

```diff
-returning `{grant, edge, scope, authority}` so `env.exec`, `env.read`, `env.write`, and bulk transfers flow directly over `coganchor.v1` gRPC and S3.
+returning `{grant, edge, scope, authority}`. The edge is held until the flow is stopped. What the flow does in an env goes over `flows.callback` with a grant as without one.
```

C8, `control.openrpc.json`, the description of `flow.grant_scope`:

```diff
-Binds `edge`, `scope`, and `exports` to `flow` so subsequent `env.exec`, `env.read`, `env.write`, and bulk file/stream transfers route directly over the `coganchor.v1` gRPC + S3 TLS 1.3 PSK data edge to `NodeWork`.
+Notes `edge`, `scope`, and `exports` as granted to `flow`, until the flow is stopped. What the flow does in an env goes over `flow.callback` with a grant as without one.
```

## Outbound Effects Diff

Header comments, C6:

```diff
+# {harness:sessions} is the directory a harness's sessions are kept in where that is not its real
+# home; {harness:linked} the file a link in its real home, or in that directory, leads to, and
+# {harness:linked-dir} the directory that file is in.
```

`filesystem.read`:

```diff
 C6
+    - "{harness:home}/**"  # as a virtual home is made: what it is made of, and its databases, for paths of a home whose turn was killed; as its turn ends: whether each file its links led to is still older than what the harness wrote in its place
+    - "{harness:sessions}/**"  # the same
+    - "{harness:linked}"  # the same
 C7
+    - /proc/*/{cwd,exe,status}  # Linux, of a supervised turn's processes: where one works, which program it runs, its group of threads and the signals that wait for it
+    - /proc/*/{fd,fdinfo}/*  # the same: what a descriptor of one names, and that descriptor opened anew where the system does not hand it over
+    - /dev/  # Linux: listed for the GPUs a fence lets its program use
-    - ${XDG_STATE_HOME}/hmz/machine-id.*.tmp
-    - ${XDG_RUNTIME_DIR}/hmz/machine-id.*.tmp
-    - ${TMPDIR}/hmz-{uid}/machine-id.*.tmp
```

`filesystem.write` and `filesystem.create`:

```diff
 C6
+    - "{harness:home}/**"  # within the agent's fence. As a virtual home is made: the directories its sessions are kept in, where missing, and its databases, the paths of a home whose turn was killed corrected in them. As its turn ends: a file the harness wrote in place of a link, put back where that link led, renamed over what is there unless that is newer; and its databases, the paths of this virtual home corrected in them
+    - "{harness:sessions}/**"  # the same
+    - "{harness:linked}"  # the same: such a file and such a database, where the one in the harness's home or in that directory is itself a link
+    - "{harness:home}/**/.*.new"  # what such a file is written as first
+    - "{harness:sessions}/**/.*.new"
+    - "{harness:linked-dir}/.*.new"
+    - "{harness:home}/**/.hmz-back.*"  # the same, on another machine
+    - "{harness:sessions}/**/.hmz-back.*"
+    - "{harness:linked-dir}/.hmz-back.*"
 C7
+    - ${XDG_RUNTIME_DIR}/hmz/docker-ssh/*/  # mode 0700
+    - ${XDG_RUNTIME_DIR}/hmz/docker-ssh/*/.ssh.*.new  # that directory's `ssh` written aside, then renamed over it
+    - ${TMPDIR}/hmz-{uid}/docker-ssh/*/
+    - ${TMPDIR}/hmz-{uid}/docker-ssh/*/.ssh.*.new
+    - ${XDG_STATE_HOME}/hmz/shadows/.*.new  # a file of a shadow's written aside, then renamed over it
+    - "{arg:socket-ancestor}/"  # each missing directory above the controller's `--socket`, mode 0700
```

`filesystem.write` and `filesystem.delete`:

```diff
 C7
-    - ${XDG_CACHE_HOME}/hmz-mirrors/**
-    - /tmp/hmz-mirrors/**
-    - /tmp/hmz-mirrors-*/**
-    - "{target:mirrors}/**"
```

`filesystem.write`, `filesystem.create`, C5:

```diff
+    - ${SSLKEYLOGFILE}  # where it is set: the TLS secrets of each connection between machines, appended
```

`filesystem.delete`:

```diff
 C6
+    - "{harness:home}/**/.*.new"  # where it could not be renamed into place
+    - "{harness:sessions}/**/.*.new"
+    - "{harness:linked-dir}/.*.new"
+    - "{harness:home}/**/.hmz-back.*"
+    - "{harness:sessions}/**/.hmz-back.*"
+    - "{harness:linked-dir}/.hmz-back.*"
 C7
+    - ${XDG_RUNTIME_DIR}/hmz/docker-ssh/*/.ssh.*.new  # the same
+    - ${TMPDIR}/hmz-{uid}/docker-ssh/*/.ssh.*.new
+    - ${XDG_STATE_HOME}/hmz/shadows/.*.new
+    - ${XDG_STATE_HOME}/hmz/machine-id.*.tmp
+    - ${XDG_RUNTIME_DIR}/hmz/machine-id.*.tmp
+    - ${TMPDIR}/hmz-{uid}/machine-id.*.tmp
+    - "{fence:tmp}/"  # the scratch a fence made itself, as its program ends
```

`env.read`, C5:

```diff
+    - SSLKEYLOGFILE
```

`subprocess.exec`:

```diff
 C6, on the machine a harness ran on, by /bin/sh
+    - ln  # a virtual home's links
+    - cp  # a file put back, with the mode of the one there
+    - readlink  # where a link leads
+    - dirname
+    - cmp  # whether two files of the same second differ
+    - sed  # a path quoted for sqlite3
+    - sqlite3  # where it is there: the paths kept in a harness's databases
 C7
+    - uname  # on a target, by /bin/sh: which build of coganchor it takes
+    - getent  # on a native turn's target, by /bin/sh: the user's home
+    - id  # the same: who the user is
+    - cut  # the same
+    - tar  # the same: files carried there and back
+    - /bin/true  # Linux, else /usr/bin/true: what stands in for a program of a supervised turn, stopped before it runs anything
+    - /usr/bin/true
```

`subprocess.ipc`:

```diff
 C7
-    - signal://SIGUSR1  # `attach anchor` and `attach cog`, to the pid of anchor.json or cog.json: a node of another build, told to drain
+    - signal://SIGUSR1  # `attach anchor`, `attach cog` and `attach node`, to the pid of anchor.json, cog.json or node.json: a node of another build, told to drain
```

## MODIFIED Requirements

### Requirement: REQ-COGANCHOR-007 Runtime control-channel deduplication by machine identity

WHEN two distinct target routes, neither of them `tcp://`, reach a node reporting the same `(machine_id, uid)` pair, `coganchor controller` SHALL merge both routes onto one pooled control channel and return the same canonical `machine_id`.

#### Scenario: Distinct target routes to the same host and user share one pooled channel
- **GIVEN** two distinct target route strings `T1` and `T2` that resolve to the same host and OS user
- **WHEN** a client opens an anchor via `T1` and subsequently opens an anchor via `T2`
- **THEN** `coganchor controller` reuses the single pooled control channel indexed by `(machine_id, uid)` for both scopes
- **AND** both `anchors.open` responses report the identical `machine_id` and `uid`

#### Scenario: Distinct OS users on the same host keep separate pooled channels
- **GIVEN** two target routes reaching the same host under different OS user IDs `U1` and `U2`
- **WHEN** a client opens anchors on both routes
- **THEN** `coganchor controller` maintains two separate pooled control channels keyed by `(machine_id, U1)` and `(machine_id, U2)`

#### Scenario: Two anchors that listen on one machine
- **GIVEN** `coganchor anchor --control tcp:...` started twice by one user on one machine, with `--export /a` and with `--export /b`
- **WHEN** a client opens an anchor on each of the two `tcp://` targets
- **THEN** each is served by the anchor of its own address, the first with `/a` and the second with `/b`

### Requirement: REQ-COGANCHOR-008 Unified node and attach CLI modes with compatibility shims

WHEN `coganchor` is invoked in `node` or `attach node` mode with `--cap`, the binary SHALL start or attach to the shared node process with the requested capability set while preserving `cog`, `anchor`, `attach cog`, and `attach anchor` as compatibility shims mapping to `--cap harness` and `--cap work`.

#### Scenario: Starting a unified node with combined work and harness capabilities
- **GIVEN** a writable machine directory with no existing `node.json.lock` held
- **WHEN** `coganchor node --cap work,harness --listen unix:<machine>/node.sock --record <machine>/node.json` starts
- **THEN** the binary acquires an exclusive flock on `<machine>/node.json.lock`, writes a discovery record including `capabilities: ["work", "harness"]`, binds `<machine>/node.sock` with mode `0600`, and writes `listening <pid>` to `stdout`

#### Scenario: Legacy attach cog and attach anchor shims remain operational
- **GIVEN** a machine with `coganchor` installed
- **WHEN** a caller invokes `coganchor attach cog` or `coganchor attach anchor`
- **THEN** `attach cog` attaches with capability `harness` and `attach anchor` attaches with capability `work` without returning a usage error

#### Scenario: Invalid capability name rejected with usage error
- **GIVEN** a caller invoking `coganchor node`
- **WHEN** `--cap unknown` is passed on the command line
- **THEN** the binary writes a diagnostic to `stderr` and exits with status `2`

#### Scenario: A node without a capability asked for
- **GIVEN** a node of the same build listening on `<machine>/node.sock`, whose record has `capabilities: ["work"]`
- **WHEN** a caller invokes `coganchor attach node --cap flow`
- **THEN** the binary writes a diagnostic that names `flow` to `stderr` and exits with status `1`, and the node goes on

### Requirement: REQ-COGANCHOR-010 Shared channels for controller RPCs

WHEN a client invokes `anchors.*`, `fs.*`, `exec.*`, or `tunnel.*` for the same `(machine_id, uid)` by targets other than `tcp://` and `slurm://`, `coganchor controller` SHALL route them over one pooled channel for that pair, all `turns.*` to it over a second, and all `flows.*` to it over a third.

#### Scenario: Work, turns and flows on one machine
- **GIVEN** a target machine whose nodes report `(M1, U1)`
- **WHEN** a client calls `anchors.open` followed by `fs.stat`, `exec.start`, `tunnel.open`, two `turns.start` and two `flows.start` targeting `(M1, U1)`
- **THEN** `coganchor controller` holds three channels to `(M1, U1)`: one for the work RPCs, one for both turns and one for both flows

#### Scenario: Closing an anchor handle leaves concurrent turns active
- **GIVEN** an active anchor scope and an active turn on `(M1, U1)`
- **WHEN** the client calls `anchors.close` for the anchor handle
- **THEN** only that anchor scope closes while the active turn continues running and emitting `turns.output` unaffected

#### Scenario: Two anchors in one job of a cluster
- **GIVEN** a `slurm://` target, whose job runs as `(M1, U1)`
- **WHEN** a client calls `anchors.open` twice for it
- **THEN** each anchor is a program of its own in the job, with a channel of its own, and ending one leaves the other as it is

### Requirement: REQ-COGANCHOR-014 Scope grants of a running flow

WHEN `flows.grant_scope` names a running flow and an open anchor, `coganchor controller` SHALL bring up a TLS 1.3 PSK data edge between the flow's node and the anchor's node, note the grant on the flow's node, and give both up once the flow is stopped.

#### Scenario: Granting a scope
- **GIVEN** a running flow on `NodeFlow` and an open anchor on `NodeWork`
- **WHEN** a client calls `flows.grant_scope` with the two handles
- **THEN** `coganchor controller` brings up an edge between the two nodes, over direct TCP, WebRTC or a relay, calls `flow.grant_scope` on `NodeFlow`, and answers `{grant, edge, scope, authority}`

#### Scenario: A handle nobody has
- **GIVEN** a session without the flow or the anchor that is named
- **WHEN** a client calls `flows.grant_scope`
- **THEN** it is answered with error `404` naming that handle, and no edge is brought up

#### Scenario: A flow that is stopped
- **GIVEN** a flow with a grant
- **WHEN** `flows.stop` is called for it
- **THEN** its node forgets the grant and the controller lets go of the edge

#### Scenario: A flow that reads a file
- **GIVEN** a flow on another machine, and an env of it on that machine
- **WHEN** the flow reads a file of that env
- **THEN** the daemon session gets the call as `flows.callback`, and what the file holds reaches the flow in answers to such calls, each line of at most 65536 bytes

## MODIFIED Invariants

REQ-COGANCHOR-010 and both of these hold what C2 and C3 say together. Where only C2 is taken, the three kinds of channel are left out of them: all work, turns and flows of a pair go over one. Where only C3 is taken, `tcp://` is left out of what they except.

### Invariant: INV-COGANCHOR-003 Canonical channel pooling per machine and user
- **Category:** `idempotency`
- **Verification:** `pbt`

The `coganchor controller` SHALL, over targets other than `tcp://` and `slurm://`, maintain at most one active pooled control channel per `(machine_id, uid)` pair for each of work, turns and flows, and return an identical `machine_id` for all scopes across routes resolving to that pair. A `tcp://` target has one for each address and secret, and a `slurm://` target one for each anchor.

### Invariant: INV-COGANCHOR-004 One node per machine, user and kind of work
- **Category:** `idempotency`
- **Verification:** `pbt`

The `coganchor controller` and `coganchor attach` SHALL converge all requests of one kind, `work`, `harness` or `flow`, for a given `(machine_id, uid)` onto at most one shared listener and at most one active pooled control channel, except the anchors of `tcp://` targets, each a listener of its owner's, and of `slurm://` targets, each a program of its own.

## REMOVED Invariants

### Invariant: INV-COGANCHOR-006 Data-plane isolation across NodeFlow-to-NodeWork edges
- **Reason:** C8. It does not hold: what a flow does in an env goes over the control channel and the daemon.
- **Migration:** None. No client went by it, as nothing ever sent a flow's commands or files over an edge.
