# Behavior Specification: sdk

## Purpose

Provide the thin Python RPC client SDK (`hmz.sdk`) declared in `protocol/sdk/sdk/hmz/sdk/__init__.pyi`, connecting to local or remote daemons over Unix sockets, SSH, WSL, or TLS 1.3 PSK TCP routes and exposing every daemon RPC family without embedding an in-process daemon.

## Out of Scope

- `OOS-001`: Embedding an in-process private daemon or test fakes inside the public `hmz.sdk` API.
- `OOS-002`: Exposing public symbols or method signatures absent from `protocol/sdk/sdk/hmz/sdk/__init__.pyi`.
- `OOS-003`: Importing optional daemon or coganchor packages as hard runtime dependencies of `hmz-sdk`.

## Requirements

### Requirement: REQ-SDK-001 Public stub parity for hmz.sdk

The `hmz.sdk` package SHALL match every public symbol, class, method, and parameter signature declared in `protocol/sdk/sdk/hmz/sdk/__init__.pyi`.

#### Scenario: Verifying hmz.sdk runtime against stubs
- **GIVEN** the installed `hmz.sdk` package and `protocol/sdk/sdk/hmz/sdk/__init__.pyi`
- **WHEN** `mypy.stubtest hmz.sdk` runs against `protocol/sdk/sdk`
- **THEN** `stubtest` exits with status `0` with zero unexpected differences

### Requirement: REQ-SDK-002 Daemon protocol method coverage

The `hmz.sdk` client families SHALL map every non-internal JSON-RPC method declared in `protocol/daemon/openrpc.json` to its corresponding typed SDK method.

#### Scenario: Calling a daemon RPC through the SDK
- **GIVEN** an authenticated SDK client connected to a daemon session
- **WHEN** the caller invokes a family method declared in `protocol/sdk/sdk/hmz/sdk/__init__.pyi`
- **THEN** the SDK sends the exact JSON-RPC method name and named parameters declared in `protocol/daemon/openrpc.json`

### Requirement: REQ-SDK-003 Isolated installation without daemon packages

The `hmz-sdk` distribution SHALL import and connect to remote daemons when installed in an environment without `hmz-daemon` or `hmz-coganchor`.

#### Scenario: Importing hmz.sdk in an isolated environment
- **GIVEN** a Python environment with only `hmz-sdk` and its declared dependencies installed
- **WHEN** a program executes `import hmz.sdk`
- **THEN** the import succeeds with zero `ImportError` exceptions

## Invariants

### Invariant: INV-SDK-001 Default-deny outbound effects
- **Category:** `security`
- **Verification:** `contract`

The `hmz.sdk` client SHALL restrict all filesystem, network, environment, subprocess, and observability interactions to resources declared in `protocol/sdk/effects.yaml`.
