# Behavior Specification: web

## Purpose

Serve the local HTTP and WebSocket interface that `protocol/web/openapi.yaml` specifies.

## Out of Scope

- `OOS-001`: Accepting unauthenticated HTTP or WebSocket requests when a session key is required by `protocol/web/openapi.yaml`.
- `OOS-002`: Serving routes or methods absent from `protocol/web/openapi.yaml`.
- `OOS-003`: Modifying daemon state directly without routing through the daemon JSON-RPC session.

## Requirements

### Requirement: REQ-WEB-003 The key made at each start

The web server SHALL give a request nothing of this machine or its daemon unless it carries the key made at this start and comes from the server's own page.

#### Scenario: Missing key on protected endpoint
- **GIVEN** a running `hmz-web` server
- **WHEN** a client requests a protected route or WebSocket without a valid key or session cookie
- **THEN** the server denies access with the unauthorized status declared in `protocol/web/openapi.yaml`
