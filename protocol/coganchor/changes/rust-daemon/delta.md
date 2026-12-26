# What coganchor cannot tell the Rust daemon, and what its contract does not say

Nothing here is in force. Each proposal can be taken or refused by itself; C3 and C5 are for the
user to choose. Code is named by its path under `packages`.

## Compatibility

- **Level:** `additive`
- **Migration:** None. Only C1 changes the protocol. A side that does not know the notification ignores it, as both documents say of any, and then nothing changes from today. `info.version` of `control.openrpc.json` becomes 3.7.0, and of `openrpc.json` 2.6.0.

## Proposals

### C1 A flow on another machine that has hung up is told of at once

- **What:** When a flow worker on another machine closes the connection a call of its waits on, the node tells the controller, and the controller the daemon, that nobody waits for that call.
- **Where:** `hmz-coganchor/src/node/flow.rs:515-560` does not look at the connection while a call is out, and `controller/flows.rs:85-133` has no way to pass it on. The daemon is ready for it (`hmz-daemon/src/flow/remote.rs:300-309`, `hmz-wire/src/peer.rs:45`). The code in coganchor is still to be written.
- **Python daemon:** No. It ran no flow worker on another machine.
- **If refused:** An agent's turn whose flow no longer listens runs to its end, and goes on spending, where the worker drops the connection without exiting. A worker that exits is noticed as it is.
- **Advice:** Take it.

### C2 A machine at `tcp://` is never merged with another

- **What:** Two anchors that listen for themselves on one machine, each reached by its own `tcp://` address, stay two, even where they run as the same user.
- **Where:** `hmz-coganchor/src/controller/nodes.rs:241-258,288-298`. REQ-COGANCHOR-007 has them merged; `coganchor.1.scd:307-312` says an anchor started with `--export` serves those exports alone. Both cannot hold. The code is still to be changed, and with it the test of the requirement, whose two addresses of one machine are `tcp://` ones.
- **Python daemon:** The same, as coganchor is the same program.
- **If refused:** Of two anchors started with `--export /a` and `--export /b` on one machine, the second is answered by the first: `/b` is refused, though its owner opened it.
- **Advice:** Take it. What the owner of a machine opened is what counts.

### C3 Commands, harnesses and flows each have a channel of their own

- **What:** On another machine, up to three coganchor processes with a channel each serve one user: one for the commands and files of envs, one for harness CLIs, one for flows. The contract promises a single one.
- **Where:** `hmz-coganchor/src/controller/nodes.rs:456` (anchors), `controller/turns.rs:340` (harnesses), `controller/flows.rs:81` (flows); REQ-COGANCHOR-010, INV-COGANCHOR-003 and INV-COGANCHOR-004.
- **Python daemon:** The same, but that it ran no flow on another machine.
- **To choose:** Either the contract says what is so, or the code is changed to use the one node. Nobody notices a difference in what works: the single node saves one or two processes and connections on each machine. The change touches how every turn, command and file of another machine travels.
- **If refused:** The change of the code is to be made as a piece of work of its own, and until then the contract is broken.
- **Advice:** Take it: have the contract say what is so. The single node can still be made later, when it is worth the risk.

### C4 A node without what is asked of it is refused at once

- **What:** `coganchor attach node --cap flow` says which capability is missing and ends with 1, where the node that listens was started by hand without it.
- **Where:** `hmz-coganchor/src/node/attach.rs:131-134` looks at the build alone. REQ-COGANCHOR-008 asks for "the requested capability set", and nothing says what happens where it is not there. The code is still to be written.
- **Python daemon:** The same as the code.
- **If refused:** Such a flow fails at its first call, with a message that does not name the cause. Humanize itself always starts a node with all three, so only a node started by hand is met.
- **Advice:** Take it.

### C5 `SSLKEYLOGFILE`

- **What:** Where the variable names a file, coganchor appends to it the secrets of its encrypted connections between machines, for whoever has to look into them with a network analyzer.
- **Where:** `hmz-coganchor/src/net/psk.rs:152-164`. The manifests of the cli, the sdk and the connector name the variable and the file; coganchor's names neither.
- **Python daemon:** The same.
- **To choose:** Whoever has that file and can record the connection can read what went over it, sign-ins among it. Browsers and other programs go by the same variable, so it may be set for one of those and forgotten.
- **If refused:** It is taken out of coganchor, and such a connection can no longer be looked into.
- **Advice:** Take it. Nothing is written unless the user sets the variable, and the other programs of Humanize do the same.

### C6 What a harness saved is put back into its real home

- **What:** A harness runs in a home laid out for it, made of links to the user's own. Where it wrote a file anew in place of a link, coganchor puts that file back where the link led, whole and never over a newer one, and corrects the paths kept in its databases. It does so in the user's own home of that harness or in the directory that keeps the session, here or on the machine it ran on, within the agent's fence.
- **Where:** `hmz-coganchor/src/cog/homes.rs:656-676,822-868,886-925`; `cog/homes/records.rs:47`; `cog/homes/scripts.rs:64,98-160`. `effects.yaml` names only `{harness:home}/v2/sqlite/` of all this.
- **Python daemon:** The same.
- **If refused:** What a harness saves in a turn is lost with the turn: a refreshed sign-in, its settings, its history.
- **Advice:** Take it. It is the one place where files of the user's own are changed that the manifest does not name.

### C7 Lines the documents lack, and lines nothing stands behind

- **What:** Smaller files, programs and a signal, written down in `effects.yaml`; the mirrors taken out of it, which coganchor no longer makes on another machine; and `COGANCHOR_LOG` and `RUST_LOG` taken out of coganchor(1), as nothing reads them. `--log-level` says how much is logged.
- **Where:** `hmz-coganchor/src/transport/road.rs:237-243,448-470`; `cog/shadow/registry.rs:122-153`; `node/control.rs:1709,1716`; `fence/wrap.rs:506-512`; `controller/mod.rs:163-169`; `transport/ship.rs:150`; `cog/drive/scripts.rs`; `cog/homes/scripts.rs`; `cog/standin.rs:36`; `sys/procfs.rs:407-530`; `fence/policy.rs:1500`; `node/attach.rs:186-193`; `log.rs`; `coganchor.1.scd:385-391,791`.
- **Python daemon:** The same.
- **If refused:** The documents say less than is done in some places and more in others.
- **Advice:** Take it. Nothing changes in what is done.

Not a matter of the contract: the controller sends no `flows.exited` after `flows.stop`, though REQ-COGANCHOR-012 says it does. That is a fault of the code.

## Inbound Contract Diff

`control.openrpc.json`, `x-notifications`:

```diff
+ {
+  "name": "session.cancel",
+  "summary": "Of a node with `--cap flow`: nobody waits for the answer of a `flow.callback` any more.",
+  "description": "Sent once where the worker closes the connection whose line is called for before that call is answered. The call is answered all the same, and its answer is dropped.",
+  "params": [{"name": "id", "required": true, "schema": {"type": ["string", "integer"]}, "description": "The `id` of that call of the node's."}]
+ }
```

`openrpc.json`, `x-notifications`, the counterpart of the `session.cancel` a client sends:

```diff
+ {
+  "name": "session.cancel",
+  "summary": "Nobody waits for the answer of a `flows.callback` any more.",
+  "description": "Relayed from the node's, to the session that was called. The call is answered all the same: with -32800, or with what it came to.",
+  "params": [{"name": "id", "required": true, "schema": {"type": ["string", "integer"]}, "description": "The `id` of that call of the controller's."}]
+ }
```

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

## Outbound Effects Diff

`filesystem.read`:

```diff
 C6
+    - "{harness:home}/**"  # as a turn of a virtual home ends: whether each file its links led to is still older than what the harness wrote in its place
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
+    - "{harness:home}/**"  # as a turn of a virtual home ends, within its fence: a file the harness wrote in place of a link, put back where that link led, renamed over what is there unless that is newer; its databases, the paths of the virtual home in them corrected; the directories its sessions are kept in, made where missing
+    - "{harness:home}/**/.*.new"  # what such a file is written as first
+    - "{harness:home}/**/.hmz-back.*"  # the same, on another machine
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
+    - "{harness:home}/**/.hmz-back.*"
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

## ADDED Requirements

### Requirement: REQ-COGANCHOR-015 Callback given up by its worker

WHEN a flow worker closes a callback connection whose line has not been answered, the node and the controller SHALL tell the daemon session that was called, by `session.cancel` with the id of that call.

#### Scenario: A worker hangs up while a turn runs
- **GIVEN** a flow worker on another machine that called for a turn, not answered yet
- **WHEN** the worker closes that connection and goes on running
- **THEN** the daemon session gets `session.cancel` with the id of that `flows.callback`

#### Scenario: Another connection of the same worker
- **GIVEN** two callback connections of one worker, each with a call that waits
- **WHEN** the worker closes one of them
- **THEN** only the call of that one is given up, and the other is answered

#### Scenario: Answered already
- **GIVEN** a callback connection whose every line was answered
- **WHEN** the worker closes it
- **THEN** no `session.cancel` is sent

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

WHEN a client invokes `anchors.*`, `fs.*`, `exec.*`, or `tunnel.*` targeting the same `(machine_id, uid)`, `coganchor controller` SHALL route them over one pooled channel for that pair, all `turns.*` to it over a second, and all `flows.*` to it over a third.

#### Scenario: Work, turns and flows on one machine
- **GIVEN** a target machine whose nodes report `(M1, U1)`
- **WHEN** a client calls `anchors.open` followed by `fs.stat`, `exec.start`, `tunnel.open`, two `turns.start` and two `flows.start` targeting `(M1, U1)`
- **THEN** `coganchor controller` holds three channels to `(M1, U1)`: one for the work RPCs, one for both turns and one for both flows

#### Scenario: Closing an anchor handle leaves concurrent turns active
- **GIVEN** an active anchor scope and an active turn on `(M1, U1)`
- **WHEN** the client calls `anchors.close` for the anchor handle
- **THEN** only that anchor scope closes while the active turn continues running and emitting `turns.output` unaffected

## MODIFIED Invariants

C2 and C3 both change the first of these. Where only C2 is taken, "for each of work, turns and flows" is left out of it, and the second stays as it is; where only C3 is taken, "but `tcp://` ones" is left out.

### Invariant: INV-COGANCHOR-003 Canonical channel pooling per machine and user
- **Category:** `idempotency`
- **Verification:** `pbt`

The `coganchor controller` SHALL maintain at most one active pooled control channel per `(machine_id, uid)` pair for each of work, turns and flows, and return an identical `machine_id` for all scopes across routes but `tcp://` ones resolving to that pair.

### Invariant: INV-COGANCHOR-004 One node per machine, user and kind of work
- **Category:** `idempotency`
- **Verification:** `pbt`

The `coganchor controller` and `coganchor attach` SHALL converge all requests of one kind, `work`, `harness` or `flow`, for a given `(machine_id, uid)` onto at most one shared listener and at most one active pooled control channel.
