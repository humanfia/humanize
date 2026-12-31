# Behavior Specification: connector

## Purpose

Provide `hmz-connector`, which carries a session to a daemon over `stdio` and serves a daemon over `tcp` and `p2p`.

## Out of Scope

- `OOS-001`: Accepting plaintext TCP connections, TLS versions earlier than TLS 1.3, or unauthenticated WebRTC data channel bytes on `ingress.sock`.
- `OOS-002`: Connecting `tcp` or `p2p` listeners directly to `daemon.sock`, bypassing the `ingress.sock` downgrade preamble, or writing `secrets.json`.
- `OOS-003`: Writing diagnostic logs or non-protocol bytes to `stdout` in `stdio` mode, or communicating with endpoints outside `protocol/connector/effects.yaml`.

## Requirements

### Requirement: REQ-CON-001 The secret line

`hmz-connector stdio` SHALL NOT forward the secret line it was given.

#### Scenario: Untrusted route secret line consumed before forwarding
- **GIVEN** a TCP connector is listening with a valid secret in `secrets.json`
- **WHEN** `hmz-connector stdio --route tcp://<host>:<port>` receives `{"secret":"<SECRET>"}\n` followed by an NDJSON line on `stdin`
- **THEN** the connector completes TLS 1.3 External PSK using `<SECRET>`, emits `{"hmz":"stdio/1"}\n`, and forwards only the subsequent NDJSON line without forwarding the secret line

### Requirement: REQ-CON-003 A peer over `tcp` or `p2p`

WHEN a peer comes over `tcp` or `p2p`, the connector SHALL open `ingress.sock` only after a TLS 1.3 PSK handshake under a secret `secrets.json` then holds, and SHALL write the preamble first.

#### Scenario: Authenticated TCP client session forwarded
- **GIVEN** `secrets.json` contains a valid named secret `device-a`
- **WHEN** a client completes a TLS 1.3 External PSK handshake with `device-a`
- **THEN** the connector connects to `ingress.sock`, writes `{"trusted":false,"device":"device-a"}\n` first, and relays NDJSON frames bidirectionally

#### Scenario: Invalid PSK rejected before touching ingress
- **GIVEN** `secrets.json` does not match the client's presented PSK
- **WHEN** the client attempts a TLS handshake
- **THEN** the connector aborts the handshake and opens zero connections to `ingress.sock`
