# Behavior Specification: connector-tcp

## Purpose

Terminate inbound TCP TLS 1.3 pre-shared-key connections authenticated against `secrets.json` and forward authenticated NDJSON JSON-RPC streams to the local daemon `ingress.sock` with the mandatory identity-downgrade preamble.

## Out of Scope

- `OOS-001`: Accepting plaintext TCP connections or TLS versions earlier than TLS 1.3.
- `OOS-002`: Connecting directly to `daemon.sock` without the `ingress.sock` identity-downgrade preamble.
- `OOS-003`: Admitting sessions whose PSK identity is `local`, malformed, or shared by duplicate entries in `secrets.json`.

## Requirements

### Requirement: REQ-CONTCP-001 TLS 1.3 PSK authentication

WHEN a remote client connects to the TCP listener, the connector SHALL authenticate the connection using TLS 1.3 external PSK verified against `secrets.json` before forwarding any bytes to `ingress.sock`.

#### Scenario: Authenticated client session forwarded
- **GIVEN** `secrets.json` contains a valid named secret `device-a`
- **WHEN** a client completes a TLS 1.3 PSK handshake with identity `device-a` and matching key
- **THEN** the connector opens `ingress.sock`, writes the downgrade preamble for `device-a`, and relays NDJSON frames bidirectionally

#### Scenario: Invalid PSK rejected
- **GIVEN** `secrets.json` does not match the client's presented PSK
- **WHEN** the client attempts a TLS handshake
- **THEN** the connector aborts the TLS handshake and opens zero connections to `ingress.sock`

### Requirement: REQ-CONTCP-002 Reloading secrets on SIGHUP

WHEN `connector-tcp` receives `SIGHUP`, the connector SHALL reload `secrets.json` for subsequent handshakes without dropping already-established sessions.

#### Scenario: Adding a new device secret live
- **GIVEN** `connector-tcp` is serving an active client session and a new secret is written to `secrets.json`
- **WHEN** `SIGHUP` is delivered to `connector-tcp`
- **THEN** new connections using the added secret succeed while the existing session remains connected

## Invariants

### Invariant: INV-CONTCP-001 Preamble before payload
- **Category:** `security`
- **Verification:** `contract`

The TCP connector SHALL emit the `protocol/connector-tcp/asyncapi.yaml` downgrade preamble as the first frame on `ingress.sock` before relaying any client bytes.
