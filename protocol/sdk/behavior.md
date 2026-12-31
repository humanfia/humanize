# Behavior Specification: sdk

## Purpose

Provide the thin Python RPC client SDK (`hmz.sdk`) declared in `protocol/sdk/sdk/hmz/sdk/__init__.pyi`, connecting to local or remote daemons over Unix sockets, SSH, WSL, or TLS 1.3 PSK TCP routes and exposing every daemon RPC family without embedding an in-process daemon.

## Out of Scope

- `OOS-001`: Embedding an in-process private daemon or test fakes inside the public `hmz.sdk` API.
- `OOS-002`: Exposing public symbols or method signatures absent from `protocol/sdk/sdk/hmz/sdk/__init__.pyi` and `protocol/sdk/sdk/hmz/sdk/frontend.pyi`.
- `OOS-003`: Importing optional daemon, coganchor, or flow runtime (`hmz-flowrt`) packages as hard runtime dependencies of `hmz-sdk`.
- `OOS-004`: Being imported or required by `hmz-daemon`, `hmz-connector`, `coganchor`, `hmz-flowrt` or a driver package.
- `OOS-005`: Keeping `hmz.sdk.frontend` compatible from one release to the next.
- `OOS-006`: Installing the login service of a daemon.

## Requirements

### Requirement: REQ-SDK-001 Public stub parity for hmz.sdk

The `hmz.sdk` package SHALL match every public symbol, class, method, and parameter signature declared in `protocol/sdk/sdk/hmz/sdk/__init__.pyi` and `protocol/sdk/sdk/hmz/sdk/frontend.pyi`.

#### Scenario: Verifying hmz.sdk runtime against stubs
- **GIVEN** the installed `hmz.sdk` package and the two stubs
- **WHEN** `mypy.stubtest hmz.sdk` runs against `protocol/sdk/sdk`
- **THEN** `stubtest` exits with status `0` with zero unexpected differences

### Requirement: REQ-SDK-002 Daemon protocol method coverage

The `hmz.sdk` client families SHALL map every non-internal JSON-RPC method declared in `protocol/daemon/openrpc.json` to its corresponding typed SDK method.

#### Scenario: Calling a daemon RPC through the SDK
- **GIVEN** an authenticated SDK client connected to a daemon session
- **WHEN** the caller invokes a family method declared in `protocol/sdk/sdk/hmz/sdk/__init__.pyi`
- **THEN** the SDK sends the exact JSON-RPC method name and named parameters declared in `protocol/daemon/openrpc.json`

### Requirement: REQ-SDK-003 Isolated installation without daemon packages

The `hmz-sdk` distribution SHALL import and connect to remote daemons when installed in an environment without any other package of Humanize.

#### Scenario: Importing hmz.sdk in an isolated environment
- **GIVEN** a Python environment with only `hmz-sdk` and its declared third-party dependencies installed
- **WHEN** a program executes `import hmz.sdk` and validates `hmz.sdk` against `protocol/sdk/sdk`
- **THEN** the import and stub check succeed with zero `ImportError` exceptions and zero dependency on another package of Humanize

#### Scenario: An ssh route from that environment
- **GIVEN** that environment, and a daemon registered with an `ssh` route
- **WHEN** a program calls `Client.named` with its name
- **THEN** the client answers calls

### Requirement: REQ-SDK-004 Machines client family exposure

The `hmz.sdk` package SHALL export `Machines` in `__all__` and expose `Hmz.machines` returning a cached `Machines` instance for the workspace.

#### Scenario: Accessing Machines via Hmz and module export
- **GIVEN** an initialized `Hmz` instance
- **WHEN** a caller imports `Machines` from `hmz.sdk` and reads `hmz_client.machines` twice
- **THEN** `Machines` is present in `hmz.sdk.__all__` and both accesses return the exact same `Machines` object

#### Scenario: Verifying Machines stub parity with mypy.stubtest
- **GIVEN** the updated `hmz.sdk` package and `protocol/sdk/sdk/hmz/sdk/__init__.pyi`
- **WHEN** `mypy.stubtest hmz.sdk` runs against `protocol/sdk/sdk`
- **THEN** `stubtest` exits with status `0` with zero missing or mismatched `Machines` signatures

### Requirement: REQ-SDK-005 Machines RPC method coverage

WHEN a caller invokes `list`, `drivers`, `set`, `remove`, `check`, or `discover` on `Machines`, the `hmz.sdk` client SHALL invoke the corresponding `machines.*` JSON-RPC method declared in `protocol/daemon/openrpc.json`.

#### Scenario: Saving and listing a machine with auto flag
- **GIVEN** an authenticated `hmz.sdk` client connected to a daemon
- **WHEN** the caller saves a machine record with `auto=True` via `machines.set(...)` and calls `machines.list()`
- **THEN** the SDK sends `machines.set` with `auto: true` and `machines.list` returns the saved `MachineRecord` with `auto is True`

#### Scenario: Checking and removing a machine
- **GIVEN** a saved machine record on the daemon
- **WHEN** the caller calls `machines.check(machine)` and then `machines.remove(driver, name)`
- **THEN** the SDK invokes `machines.check` returning a `Checked` result and `machines.remove` returning `True`

#### Scenario: Discovering machines and listing drivers
- **GIVEN** an authenticated `hmz.sdk` client connected to a daemon
- **WHEN** the caller invokes `machines.drivers()` and `machines.discover(driver)`
- **THEN** the SDK sends `machines.drivers` and `machines.discover` with the exact named parameters declared in `protocol/daemon/openrpc.json`

### Requirement: REQ-SDK-006 Backward-compatible runtimes alias

The `hmz.sdk` package SHALL preserve `Runtimes` and `Hmz.runtimes` as backward-compatible aliases that interoperate with saved machines managed through `Machines`.

#### Scenario: Reading a machine saved via Machines through Runtimes
- **GIVEN** a machine saved through `hmz_client.machines.set(...)`
- **WHEN** a caller queries `hmz_client.runtimes.all()` or `hmz_client.runtimes.find(driver, name)`
- **THEN** the `runtimes` alias returns the same saved record without raising an error

#### Scenario: Removing a record through the runtimes alias
- **GIVEN** a machine saved through `hmz_client.machines.set(...)`
- **WHEN** a caller invokes `hmz_client.runtimes.remove(driver, name)`
- **THEN** the machine is deleted and `hmz_client.machines.find(driver, name)` returns `None`

### Requirement: REQ-SDK-007 Python of a daemon it starts

WHEN the SDK starts this machine's daemon, the Python that the SDK runs on has the packages `hmz-flowrt` and `hmz-drivers`, and `HMZ_PYTHON` is not set, the SDK SHALL start it with `HMZ_PYTHON_FOUND` naming that Python, and with `HMZ_PYTHON` left unset.

#### Scenario: Installed for one user
- **GIVEN** the packages of Humanize installed by `pip install --user`, `HMZ_PYTHON` not set, and no daemon running
- **WHEN** a program connects to the local daemon through the SDK
- **THEN** a flow of format 0 can be run through that daemon

#### Scenario: Named by nobody
- **GIVEN** those packages installed with the Python that the SDK runs on, `HMZ_PYTHON` not set, and no daemon running
- **WHEN** a program connects to the local daemon through the SDK
- **THEN** that daemon has `HMZ_PYTHON_FOUND` naming that Python, and no `HMZ_PYTHON`

#### Scenario: Named by the user
- **GIVEN** `HMZ_PYTHON` set to a Python of the user's choice, and no daemon running
- **WHEN** a program connects to the local daemon through the SDK
- **THEN** that daemon has `HMZ_PYTHON` as the user set it

### Requirement: REQ-SDK-008 Routes of kind p2p through the connector

WHEN a route of kind `p2p` is dialled, the SDK SHALL leave finding the daemon and the connection to it to `hmz-connector`, and open no connection of its own for it.

#### Scenario: What the program itself connects to
- **GIVEN** a daemon that is reached by `p2p` alone
- **WHEN** a program opens a client on it
- **THEN** the daemon answers, and every connection that leads off this machine is one of `hmz-connector`'s

### Requirement: REQ-SDK-009 One writer of the settings at a time

WHEN it writes `settings.toml`, the SDK SHALL hold an exclusive lock on `.settings.toml.lock` beside it, for which it waits at most 30 seconds, from reading the file to replacing it as a whole.

#### Scenario: Two programs write at once
- **GIVEN** another program that holds the lock and is about to write a key of its own
- **WHEN** a program calls `hmz.daemons.write` with a name and its routes
- **THEN** `settings.toml` holds both changes once both are done

#### Scenario: A home nothing was written in yet
- **GIVEN** no `settings.toml` and no `.settings.toml.lock`
- **WHEN** a program calls `hmz.daemons.write` with a name and its routes
- **THEN** `settings.toml` and an empty `.settings.toml.lock` are there, each of mode 0600, and nothing else is left beside them

### Requirement: REQ-SDK-010 The daemon it starts

WHEN the SDK starts this machine's daemon, the SDK SHALL start the first `hmz-daemon` of its own version there is of: the one in `${XDG_DATA_HOME}/hmz/programs/<version>/`, the one its checkout built, and the one on `PATH`.

#### Scenario: One of another version on PATH
- **GIVEN** an `hmz-daemon` of another version on `PATH` and one of the SDK's version in its programs directory
- **WHEN** the SDK starts the daemon
- **THEN** the one in the programs directory runs

#### Scenario: None but one of another version
- **GIVEN** only an `hmz-daemon` of another version on `PATH`
- **WHEN** the SDK starts the daemon
- **THEN** that one is not started

## Invariants

### Invariant: INV-SDK-001 Default-deny outbound effects
- **Category:** `security`
- **Verification:** `contract`

The `hmz.sdk` client SHALL restrict all filesystem, network, environment, subprocess, and observability interactions to resources declared in `protocol/sdk/effects.yaml`, the programs that its own shell scripts start included, on whichever machine a script runs.

### Invariant: INV-SDK-002 Machines and runtimes alias parity
- **Category:** `idempotency`
- **Verification:** `contract`

The `hmz.sdk` client SHALL ensure `Hmz.machines` and `Hmz.runtimes` observe and mutate the same underlying daemon machine registry for every valid driver and machine configuration.

### Invariant: INV-SDK-003 An installation nobody may write to
- **Category:** `security`
- **Verification:** `contract`

IF the user may not write where a module is installed, THEN the Python SDK SHALL run as it does elsewhere, leave no compiled module and say nothing of it.
