# Behavior Specification: coganchor

## Purpose

Execute the standalone `coganchor` binary (`controller`, `cog`, `anchor`, and `attach` modes) to isolate agent turns inside OS sandboxes, broker end-to-end TLS 1.3 PSK gRPC/S3 edges between nodes, and expose local Unix-socket JSON-RPC control to the daemon.

## Out of Scope

- `OOS-001`: Exposing the controller JSON-RPC socket on a network interface; the controller listens exclusively on a local Unix-domain socket.
- `OOS-002`: Executing unsandboxed agent turns when fencing is required by the turn request.
- `OOS-003`: Serving RPC methods or gRPC messages absent from `protocol/coganchor/openrpc.json`, `protocol/coganchor/control.openrpc.json`, and `protocol/coganchor/node.proto`.

## Requirements

### Requirement: REQ-COGANCHOR-001 Local-only controller socket and lock lifecycle

WHEN `coganchor controller` starts with `--socket` and `--record`, the binary SHALL bind the Unix-domain socket, acquire an exclusive lock on `<record>.lock`, and write a record conforming to `protocol/coganchor/schemas/controller-record.schema.json`.

#### Scenario: Controller startup writes discovery record
- **GIVEN** a writable machine directory and valid controller configuration on `stdin`
- **WHEN** `coganchor controller --socket <sock> --record <rec>` starts
- **THEN** the controller holds an exclusive flock on `<rec>.lock`, writes valid JSON matching `controller-record.schema.json`, and serves JSON-RPC methods from `protocol/coganchor/openrpc.json`

#### Scenario: Controller socket removed on clean shutdown
- **GIVEN** a running controller process
- **WHEN** the controller terminates cleanly after idle timeout or shutdown signal
- **THEN** the controller unlinks its Unix-domain socket and releases `<rec>.lock`

### Requirement: REQ-COGANCHOR-002 Node build digest isolation on attach

WHEN `coganchor attach cog` or `coganchor attach anchor` finds a running node whose build digest differs from its own, the binary SHALL instruct the older node to drain and start a new node of the current build.

#### Scenario: Upgrading an attached node build
- **GIVEN** an existing shared node is running with digest `A`
- **WHEN** a `coganchor` binary with digest `B` runs `attach anchor`
- **THEN** node `A` drains active scopes without interrupting them and node `B` takes over `anchor.sock`

### Requirement: REQ-COGANCHOR-003 Scoped isolation across concurrent turns

WHILE multiple turns or anchor scopes share one control channel, the node SHALL isolate each scope's exports, processes, and termination signals so closing one scope leaves all other active scopes unaffected.

#### Scenario: Closing one anchor scope during concurrent sessions
- **GIVEN** two scopes `S1` and `S2` are open on the same anchor control channel
- **WHEN** the controller invokes `scope.close` for `S1`
- **THEN** `S1` resources are released while `S2` continues serving filesystem and command requests without error

### Requirement: REQ-COGANCHOR-004 End-to-end TLS 1.3 PSK edge transport

The coganchor node SHALL authenticate every direct TCP, WebRTC, or relayed node-to-node edge using TLS 1.3 with the controller-issued pre-shared key before exchanging `coganchor.v1` gRPC frames.

#### Scenario: Rejecting an edge with mismatched PSK
- **GIVEN** an anchor listening for a node-to-node edge with pre-shared key `K1`
- **WHEN** a peer attempts a TLS handshake using key `K2`
- **THEN** the TLS handshake fails and zero `coganchor.v1` RPC calls are accepted

### Requirement: REQ-COGANCHOR-005 Node identity reporting in node.hello

WHEN `coganchor controller` calls `node.hello` on a node control channel, the node SHALL return its canonical `machine_id` string and numeric OS `uid` alongside existing `Hello` fields.

#### Scenario: Node returns machine_id and uid on hello
- **GIVEN** a running cog or anchor node accepting a control channel connection
- **WHEN** the controller sends `node.hello` with a compatible protocol version
- **THEN** the response includes a non-empty `machine_id` string and a non-negative integer `uid` matching the node process's effective OS user ID

#### Scenario: Repeated hello calls on the same machine and user return identical identity
- **GIVEN** a node running on a host for a given OS user
- **WHEN** two separate control channels invoke `node.hello` against that host and OS user
- **THEN** both responses return the exact same `machine_id` and `uid`

### Requirement: REQ-COGANCHOR-006 Machine identity propagation in controller RPCs

WHEN `coganchor controller` answers `targets.check` or `anchors.open`, the controller SHALL include the target node's canonical `machine_id` and numeric `uid` in the JSON-RPC result.

#### Scenario: targets.check includes canonical machine identity
- **GIVEN** a reachable target configured for `coganchor controller`
- **WHEN** a client calls `targets.check` for that target
- **THEN** the JSON-RPC result contains `machine_id` and `uid` equal to the values returned by the target node's `node.hello`

#### Scenario: anchors.open includes canonical machine identity
- **GIVEN** a reachable target and valid `exports` list
- **WHEN** a client calls `anchors.open` for that target
- **THEN** the JSON-RPC result contains the session `anchor` handle together with `machine_id` and `uid` of the node serving that scope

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

### Requirement: REQ-COGANCHOR-009 Capability-based node.configure and unified node.sock

WHEN `coganchor controller` calls `node.configure` on a unified node control channel over `<machine>/node.sock`, the node SHALL accept `capabilities` from `["work", "harness", "flow"]` or a legacy `role` parameter and enable the corresponding handlers on that channel.

#### Scenario: Configuring a node channel with both work and harness capabilities
- **GIVEN** an open control channel to `<machine>/node.sock` after a valid `node.hello`
- **WHEN** the controller calls `node.configure` with `{"capabilities": ["work", "harness"]}`
- **THEN** the node responds `{}` and serves both `scope.open`/`fs.*`/`exec.*`/`tunnel.*` and `turn.start`/`state.*` calls concurrently on that channel

#### Scenario: Legacy role parameter accepted for backward compatibility
- **GIVEN** an open control channel after a valid `node.hello`
- **WHEN** a caller invokes `node.configure` with `{"role": "anchor"}` without `capabilities`
- **THEN** the node responds `{}` and enables the `work` capability for that channel

#### Scenario: Conflicting capability reconfiguration rejected
- **GIVEN** a channel already configured with `capabilities: ["work"]`
- **WHEN** the controller calls `node.configure` again with an incompatible capability or mismatched `role`
- **THEN** the node rejects the call with error code `409`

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

### Requirement: REQ-COGANCHOR-011 Fenced flow worker supervision with isolated callback socket

WHEN `coganchor node` with `--cap flow` handles `flow.start`, the node SHALL launch the flow worker inside its configured fence with a per-flow Unix-domain socket and ephemeral 128-bit token exported via `HMZ_FLOW_CALLBACK=<token>:<socket>` strictly isolated inside the flow's fence directory.

#### Scenario: Flow worker starts inside fence with unique callback socket and token
- **GIVEN** a running `coganchor node --cap flow` receiving `flow.start` with a valid fence and `argv`
- **WHEN** the node launches the flow worker process
- **THEN** the node creates a mode `0700` per-flow directory holding socket `s`, injects `HMZ_FLOW_CALLBACK=<token>:<socket>` into the worker environment, and permits the fenced worker to connect only to its own socket `s` of all in the node's machine directory and to none in the directories of this user's shared ssh connections (`hmz-ssh-{uid}`), but where REQ-COGANCHOR-016 has it

#### Scenario: Callback connection with invalid token or mismatched peer UID rejected
- **GIVEN** a running flow worker with callback socket `s` and ephemeral token `T1`
- **WHEN** a client connects to `s` presenting token `T2` or a non-matching peer UID
- **THEN** the node closes the connection without writing any response bytes or forwarding a `flow.callback` call

#### Scenario: The worker's environment does not draw its fence
- **GIVEN** a running `coganchor node --cap flow` and a `flow.start` whose `env` names neither the node's `XDG_RUNTIME_DIR` nor any `TMPDIR`
- **WHEN** the node launches the flow worker process inside its fence
- **THEN** the fence keeps the worker out of the node's own machine directory but for the worker's socket, none is made where `env` alone would have it (`/tmp/hmz-{uid}`), and the node's `XDG_RUNTIME_DIR` is not in the worker's environment

### Requirement: REQ-COGANCHOR-016 A flow worker's fence where no mount can be made

WHERE Landlock holds the fence of a flow worker and no user namespace lets a mount be made, `coganchor node` SHALL start the worker nonetheless and say once in `node.log` that its fence does not keep it from connecting to a socket whose path it knows.

#### Scenario: A container that lets no mount be made
- **GIVEN** a machine where Landlock holds a worker's fence and no user namespace lets a mount be made, as in many containers
- **WHEN** a running `coganchor node --cap flow` launches two flow workers, one after the other
- **THEN** both run, each fence keeps its worker from listing the node's machine directory and from reading what is in it but for the worker's own directory, neither is kept from connecting to a socket there whose path it knows, `node.sock` among them, and `node.log` says so once

### Requirement: REQ-COGANCHOR-012 Controller flow lifecycle and scope grant RPCs

WHEN a daemon session invokes `flows.start`, `flows.stop`, or `flows.grant_scope` on `coganchor controller`, the controller SHALL orchestrate the flow worker lifecycle and scope grants over the existing `coganchor node` control channel without exposing any network endpoint on `hmz daemon`.

#### Scenario: Starting and stopping a remote flow worker through controller RPCs
- **GIVEN** a daemon session with an open `callbacks` handle and a reachable target node supporting `--cap flow`
- **WHEN** the daemon calls `flows.start` and subsequently calls `flows.stop` with the returned `flow` handle
- **THEN** `coganchor controller` relays `flow.start` and `flow.stop` over the pooled node control channel, terminates the flow worker process group on stop, and emits `flows.exited`

#### Scenario: Stopping an unknown flow handle returns 404
- **GIVEN** an active controller session
- **WHEN** the client calls `flows.stop` with a handle not owned by the session
- **THEN** `coganchor controller` returns JSON-RPC error `404`

### Requirement: REQ-COGANCHOR-013 Bounded flow.callback relay over control channel

WHEN a supervised flow worker sends a control callback message over `HMZ_FLOW_CALLBACK`, the node and controller SHALL relay it as `flow.callback` / `flows.callback` over the existing control channel while rejecting any message exceeding the strict `65536`-byte payload limit with error `413`.

#### Scenario: Bounded control callback relayed to daemon session
- **GIVEN** a running flow worker authenticated with its ephemeral callback token on socket `s`
- **WHEN** the worker sends a JSON control request of `4096` bytes over `s`
- **THEN** the node invokes `flow.callback` on its control channel, `coganchor controller` relays it to the owning daemon session as `flows.callback`, and the daemon's response line is written back to the worker

#### Scenario: Oversized flow.callback payload rejected at the node boundary
- **GIVEN** a running flow worker connected to its callback socket `s`
- **WHEN** the worker writes a callback line exceeding `65536` bytes
- **THEN** the node rejects the message with error `413`, closes the callback connection, and forwards zero bytes of the oversized payload onto the control channel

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

## Invariants

### Invariant: INV-COGANCHOR-001 Discovery record schema validity
- **Category:** `format`
- **Verification:** `contract`

The coganchor binary SHALL write every controller, cog, anchor, and node record strictly conforming to `protocol/coganchor/schemas/*-record.schema.json`.

### Invariant: INV-COGANCHOR-002 Protobuf wire compatibility
- **Category:** `integrity`
- **Verification:** `contract`

The coganchor crate SHALL compile against the exact `protocol/coganchor/node.proto` contract with byte-for-byte parity.

### Invariant: INV-COGANCHOR-003 Canonical channel pooling per machine and user
- **Category:** `idempotency`
- **Verification:** `pbt`

The `coganchor controller` SHALL, over targets other than `tcp://` and `slurm://`, maintain at most one active pooled control channel per `(machine_id, uid)` pair for each of work, turns and flows, and return an identical `machine_id` for all scopes across routes resolving to that pair. A `tcp://` target has one for each address and secret, and a `slurm://` target one for each anchor.

### Invariant: INV-COGANCHOR-004 One node per machine, user and kind of work
- **Category:** `idempotency`
- **Verification:** `pbt`

The `coganchor controller` and `coganchor attach` SHALL converge all requests of one kind, `work`, `harness` or `flow`, for a given `(machine_id, uid)` onto at most one shared listener and at most one active pooled control channel, except the anchors of `tcp://` targets, each a listener of its owner's, and of `slurm://` targets, each a program of its own.

### Invariant: INV-COGANCHOR-005 Control channel bounded payload and zero direct daemon path
- **Category:** `security`
- **Verification:** `contract`

The `coganchor controller` and `coganchor node` SHALL carry only bounded control messages (at most `65536` bytes per `flow.callback`) over the control channel and SHALL NEVER require or establish a direct network or RPC connection from any execution machine to `hmz daemon`.
