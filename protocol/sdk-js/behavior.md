# Behavior Specification: sdk-js

## Purpose

Provide the JavaScript/TypeScript `@humanfia/hmz-sdk` JSON-RPC 2.0 client declared in `protocol/sdk-js/sdk/index.d.ts`, shared by `@humanfia/hmz-web-ui` and Humanize Desktop over WebSocket and Tauri pipe transports.

## Out of Scope

- `OOS-001`: Exporting public symbols or TypeScript types absent from `protocol/sdk-js/sdk/index.d.ts`.
- `OOS-002`: Accessing local filesystems, environment variables, or child processes directly from JavaScript.
- `OOS-003`: Rendering DOM elements or UI state.

## Requirements

### Requirement: REQ-SDKJS-001 TypeScript declaration parity

The `@humanfia/hmz-sdk` package SHALL export every public function, class, constant, and type signature declared in `protocol/sdk-js/sdk/index.d.ts`.

#### Scenario: Importing public exports from @humanfia/hmz-sdk
- **GIVEN** the `@humanfia/hmz-sdk` package and `protocol/sdk-js/sdk/index.d.ts`
- **WHEN** the JavaScript test suite runs `node --test 'packages/hmz-sdk-javascript/tests/*.test.mjs'`
- **THEN** every declared export behaves according to its contract and all tests pass

### Requirement: REQ-SDKJS-002 Write method idempotency parity with OpenRPC

The `@humanfia/hmz-sdk` write method registry SHALL match the exact set of methods accepting an `idem` parameter in `protocol/daemon/openrpc.json`.

#### Scenario: Checking write method set against OpenRPC
- **GIVEN** `protocol/daemon/openrpc.json` and `@humanfia/hmz-sdk` write method metadata
- **WHEN** the registry test compares write methods against OpenRPC methods declaring `idem`
- **THEN** both sets are identical with zero missing or extra entries

## Invariants

### Invariant: INV-SDKJS-001 Zero filesystem or env side effects
- **Category:** `security`
- **Verification:** `contract`

The `@humanfia/hmz-sdk` client SHALL perform zero filesystem reads/writes, zero environment variable reads/writes, and zero subprocess executions outside the Tauri IPC commands declared in `protocol/sdk-js/effects.yaml`.
