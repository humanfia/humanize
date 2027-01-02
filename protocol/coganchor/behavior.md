# Behavior Specification: coganchor

## Purpose

Provide the `coganchor` program, which holds agent turns and flow workers to their fences on this and other machines, and which the daemon drives over a local Unix socket.

## Out of Scope

- `OOS-001`: Exposing the controller JSON-RPC socket on a network interface; the controller listens exclusively on a local Unix-domain socket.
- `OOS-002`: Executing unsandboxed agent turns when fencing is required by the turn request.
- `OOS-003`: Serving RPC methods or gRPC messages absent from `protocol/coganchor/openrpc.json`, `protocol/coganchor/control.openrpc.json`, and `protocol/coganchor/node.proto`.

## Requirements

### Requirement: REQ-COGANCHOR-004 Edges under a pre-shared key

The node SHALL serve no request from another node before a TLS 1.3 handshake under the pre-shared key the controller issued for that edge has succeeded.

#### Scenario: Rejecting an edge with mismatched PSK
- **GIVEN** an anchor listening for a node-to-node edge with pre-shared key `K1`
- **WHEN** a peer attempts a TLS handshake using key `K2`
- **THEN** the TLS handshake fails and zero `coganchor.v1` RPC calls are accepted

### Requirement: REQ-COGANCHOR-011 Sockets a fenced flow worker reaches

WHILE a flow worker is fenced, the node SHALL let it reach no Humanize or shared ssh socket but its own, or, where no mount can be made, log that it could, and SHALL answer there its user and token alone.

#### Scenario: Callback connection with invalid token or mismatched peer UID rejected
- **GIVEN** a running flow worker with callback socket `s` and ephemeral token `T1`
- **WHEN** a client connects to `s` presenting token `T2` or a non-matching peer UID
- **THEN** the node closes the connection without writing any response bytes or forwarding a `flow.callback` call

#### Scenario: The worker's environment does not draw its fence
- **GIVEN** a running `coganchor node --cap flow` and a `flow.start` whose `env` names neither the node's `XDG_RUNTIME_DIR` nor any `TMPDIR`
- **WHEN** the node launches the flow worker process inside its fence
- **THEN** the fence keeps the worker out of the node's own machine directory but for the worker's socket, none is made where `env` alone would have it (`/tmp/hmz-{uid}`), and the node's `XDG_RUNTIME_DIR` is not in the worker's environment

#### Scenario: A container that lets no mount be made
- **GIVEN** a machine where Landlock holds a worker's fence and no user namespace lets a mount be made, as in many containers
- **WHEN** a running `coganchor node --cap flow` launches two flow workers, one after the other
- **THEN** both run, each fence keeps its worker from listing the node's machine directory and from reading what is in it but for the worker's own directory, neither is kept from connecting to a socket there whose path it knows, `flow.sock` among them, and `flow.log` says so once

### Requirement: REQ-COGANCHOR-022 What a fence keeps out of a virtual home

The cog SHALL copy into a virtual home only what the turn's fence lets its program read, and write back to the user's home only where that fence lets it write.

#### Scenario: A link to a file the program may not read
- **GIVEN** a file of `rewrites` that is a symbolic link to a file the fence does not let the program read
- **WHEN** the home is built
- **THEN** the home holds no copy of it, and the turn runs

### Requirement: REQ-COGANCHOR-027 What is written back out of own directories and copies

WHEN a virtual home is taken away, the cog SHALL write back no file that `files` gave or `copies` brought, and SHALL replace no file of the user's that is newer.

#### Scenario: Changed meanwhile
- **GIVEN** a file that the program changed beneath an `own` that goes back
- **WHEN** the user's own is changed after that, and then the program ends
- **THEN** the user's own is as the user left it

#### Scenario: A copy the program changed
- **GIVEN** a home with `own` `[["s", "back"]]` and `copies` `["s/one"]`
- **WHEN** the program changes a file in `s/one` and ends
- **THEN** the user's own is unchanged

### Requirement: REQ-COGANCHOR-033 Flows of a session that closes

WHEN a session closes, however it ends, or a turn is given up, the controller SHALL kill every process of its turns and flows that `turns.signal` with `tree` and `flows.stop` reach.

#### Scenario: A client that is killed
- **GIVEN** a flow worker that runs
- **WHEN** the client that started it is killed with `SIGKILL`
- **THEN** no process that `flows.stop` would have reached runs on

### Requirement: REQ-COGANCHOR-038 A write-back once begun

WHEN `homes.close` is cancelled or its session ends while a virtual home is being written back, the cog SHALL finish writing it back and remove the home.

#### Scenario: A session that ends in mid write-back
- **GIVEN** a home at a directory `homes.open` answered, its `own` `[["s", "back"]]`, and files its program made in `s`
- **WHEN** the session ends while they are written back
- **THEN** the user's `s` has every one of them, and the directory is gone

## Invariants

### Invariant: INV-COGANCHOR-005 No connection of another machine to the daemon

- **Category:** `security`
- **Verification:** `contract`

The controller and its nodes SHALL NOT open or need any connection from another machine to the daemon: a flow there reaches it only over its node's control channel.
