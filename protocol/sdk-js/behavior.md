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

### Requirement: REQ-SDKJS-003 Machines client methods on Client

WHEN a caller invokes `list`, `drivers`, `set`, `remove`, `check`, or `discover` on `Client.machines`, the `@humanfia/hmz-sdk` client SHALL send the matching `machines.*` JSON-RPC method with the provided named parameters.

#### Scenario: Calling machines.set and machines.list through Client.machines
- **GIVEN** a connected `Client` instance
- **WHEN** the caller invokes `client.machines.set({ driver, name, config, auto: true })` followed by `client.machines.list()`
- **THEN** the client sends JSON-RPC requests for `machines.set` (with an attached `idem` key) and `machines.list` and resolves with the daemon results

#### Scenario: Calling machines.drivers, machines.check, machines.discover, and machines.remove
- **GIVEN** a connected `Client` instance
- **WHEN** the caller invokes `client.machines.drivers()`, `client.machines.check(params)`, `client.machines.discover(params)`, and `client.machines.remove(params)`
- **THEN** the client sends `machines.drivers`, `machines.check`, `machines.discover`, and `machines.remove` respectively with the exact named parameters passed by the caller

### Requirement: REQ-SDKJS-004 Backward-compatible runtimes alias on Client

The `Client` class SHALL expose `Client.runtimes` as a backward-compatible alias supporting `list`, `drivers`, `set`, `remove`, `check`, and `discover`.

#### Scenario: Invoking machine operations through Client.runtimes alias
- **GIVEN** a connected `Client` instance
- **WHEN** the caller invokes `client.runtimes.list()`, `client.runtimes.set(params)`, or `client.runtimes.remove(params)`
- **THEN** each call succeeds with the same parameter and result contract as `client.machines`

### Requirement: REQ-SDKJS-005 Write registry coverage for machines methods

The `@humanfia/hmz-sdk` `WRITES` registry SHALL include `"machines.set"` and `"machines.remove"` while retaining `"runtimes.set"` and `"runtimes.remove"`.

#### Scenario: Automatic idempotency key attachment on machines.set and machines.remove
- **GIVEN** a connected `Client` instance whose transport drops once during a write call
- **WHEN** the caller invokes `client.machines.set(params)` or `client.machines.remove(params)`
- **THEN** `Client.call` attaches a fresh `idem` key and retries once on `Dropped` using the same `idem` key

## Invariants

### Invariant: INV-SDKJS-001 Zero filesystem or env side effects
- **Category:** `security`
- **Verification:** `contract`

The `@humanfia/hmz-sdk` client SHALL perform zero filesystem reads/writes, zero environment variable reads/writes, and zero subprocess executions outside the Tauri IPC commands declared in `protocol/sdk-js/effects.yaml`.

### Invariant: INV-SDKJS-002 Write idempotency parity for machine mutations
- **Category:** `idempotency`
- **Verification:** `contract`

The `@humanfia/hmz-sdk` `WRITES` set MUST contain both `"machines.set"` and `"machines.remove"` alongside `"runtimes.set"` and `"runtimes.remove"` in exact parity with `idem`-accepting methods in `protocol/daemon/openrpc.json`.
