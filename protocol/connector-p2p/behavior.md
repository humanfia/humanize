# Behavior Specification: connector-p2p

## Purpose

Establish peer-to-peer WebRTC data channels using the signaling media declared in `protocol/connector-p2p/asyncapi.yaml`, authenticate peers with TLS 1.3 external PSK against `secrets.json`, and relay NDJSON JSON-RPC streams to `ingress.sock` with the identity-downgrade preamble.

## Out of Scope

- `OOS-001`: Forwarding unauthenticated WebRTC data channel bytes to `ingress.sock`.
- `OOS-002`: Connecting directly to `daemon.sock` or bypassing the `ingress.sock` identity-downgrade preamble.
- `OOS-003`: Communicating with signaling servers or STUN/TURN endpoints outside `protocol/connector-p2p/effects.yaml`.

## Requirements

### Requirement: REQ-CONP2P-001 Authenticated WebRTC data channel bridge

WHEN a remote peer establishes a WebRTC data channel and completes TLS 1.3 PSK authentication against `secrets.json`, the connector SHALL send the identity-downgrade preamble to `ingress.sock` and relay NDJSON frames bidirectionally.

#### Scenario: Valid P2P peer session
- **GIVEN** `secrets.json` contains a valid named secret `peer-1`
- **WHEN** `peer-1` connects over WebRTC and succeeds in TLS 1.3 PSK authentication
- **THEN** the connector sends the downgrade preamble for `peer-1` to `ingress.sock` and relays frames until either side closes

#### Scenario: Unauthenticated P2P peer rejected
- **GIVEN** a peer opens a WebRTC data channel with an unknown or invalid PSK
- **WHEN** TLS 1.3 PSK authentication fails
- **THEN** the connector closes the data channel and writes zero bytes to `ingress.sock`

### Requirement: REQ-CONP2P-002 Clean shutdown on termination signals

WHEN `connector-p2p` receives `SIGINT` or `SIGTERM`, the connector SHALL stop accepting new peers, close active channels, and exit with status `0`.

#### Scenario: Graceful termination on SIGTERM
- **GIVEN** `connector-p2p` is running and listening for P2P rendezvous offers
- **WHEN** `SIGTERM` is sent to the process
- **THEN** the connector closes its sockets and exits with status `0`

## Invariants

### Invariant: INV-CONP2P-001 Preamble before payload
- **Category:** `security`
- **Verification:** `contract`

The P2P connector SHALL emit the `protocol/connector-p2p/asyncapi.yaml` downgrade preamble on `ingress.sock` before forwarding any bytes from a remote WebRTC peer.
