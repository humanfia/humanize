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

## Invariants

### Invariant: INV-COGANCHOR-001 Discovery record schema validity
- **Category:** `format`
- **Verification:** `contract`

The coganchor binary SHALL write every controller, cog, and anchor record strictly conforming to `protocol/coganchor/schemas/*-record.schema.json`.

### Invariant: INV-COGANCHOR-002 Protobuf wire compatibility
- **Category:** `integrity`
- **Verification:** `contract`

The coganchor crate SHALL compile against the exact `protocol/coganchor/node.proto` contract with byte-for-byte parity.
