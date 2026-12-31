# Behavior Specification: sdk

## Purpose

Provide the thin Python RPC client SDK (`hmz.sdk`) declared in `protocol/sdk/sdk/hmz/sdk/__init__.pyi`, connecting to local or remote daemons over Unix sockets, SSH, WSL, or TLS 1.3 PSK TCP routes, exposing every daemon RPC family without embedding an in-process daemon, and putting `hmz-daemon` and `hmz-connector` on this machine or on one reached over a channel that the caller controls.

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

### Requirement: REQ-SDK-011 The connector it runs

WHEN the SDK runs `hmz-connector` on this machine, the SDK SHALL run the file that the setting `connector` names or, where it names none, the first `hmz-connector` of its own version there is of: the one in `${XDG_DATA_HOME}/hmz/programs/<version>/`, the one its checkout built, and the one on `PATH`.

#### Scenario: One of another version on PATH
- **GIVEN** an `hmz-connector` of another version on `PATH`, one of the SDK's version in its programs directory, and no setting `connector`
- **WHEN** a program dials a `p2p` route
- **THEN** the one in the programs directory runs

#### Scenario: Named by the user
- **GIVEN** the setting `connector` naming a file
- **WHEN** a program dials a `p2p` route
- **THEN** that file runs

### Requirement: REQ-SDK-012 What a route runs on the machine there

WHEN it opens an `ssh` or `wsl` route, the SDK SHALL run on the machine there the `hmz-connector` of its own version in `${XDG_DATA_HOME}/hmz/programs/<version>/` or, where there is none, the first of its own version on `PATH`, both variables as the user's login shell there has them.

#### Scenario: Programs that are not on PATH
- **GIVEN** a machine with the programs of the SDK's version, and neither `hmz` nor `hmz-connector` on its `PATH`
- **WHEN** a program opens a client on its `ssh` route
- **THEN** the daemon there answers

#### Scenario: A data directory set in the login profile
- **GIVEN** a login profile there that sets `XDG_DATA_HOME`
- **WHEN** a caller provisions that machine and then opens its `ssh` route
- **THEN** the programs are in the directory that the profile names, and the connector there runs

### Requirement: REQ-SDK-013 A machine left at another version

WHERE a machine that an `ssh` or `wsl` route leads to has no `hmz-connector` of the SDK's version and none was put there, the SDK SHALL run the first there is of: the `hmz-connector` of the newest release in its programs directory, and the `hmz-connector` on its `PATH`.

#### Scenario: Only an hmz
- **GIVEN** a machine with an `hmz` and no program beside it, and a caller that passes `update=False`
- **WHEN** a client is opened on its `ssh` route
- **THEN** the route fails, saying which version of `hmz` is there and that it has no `hmz-connector`
- **AND** nothing is put there

#### Scenario: An update that fails
- **GIVEN** a machine with the programs of an earlier release, and an update of it that fails
- **WHEN** a client is opened on its `ssh` route
- **THEN** the earlier `hmz-connector` carries it
- **AND** `standing` says why the update failed

### Requirement: REQ-SDK-014 A machine that has none

IF a machine that an `ssh` or `wsl` route leads to has neither an `hmz-connector` nor an `hmz`, and the caller has not said to install, THEN the SDK SHALL put nothing there and fail the route with `hmz is not installed on <name>.`

#### Scenario: Nobody said to install
- **GIVEN** a machine with no program of Humanize
- **WHEN** a program calls `Client.named` with `install` left out
- **THEN** it raises `OSError` with that sentence
- **AND** the machine has no `programs` directory

#### Scenario: Asked and told to
- **GIVEN** `Remotes` made with `install=None`, and a daemon on such a machine in the state `asking`
- **WHEN** the caller answers `True`
- **THEN** the machine is provisioned, and the daemon's state becomes `up`

### Requirement: REQ-SDK-015 A machine of another release

WHERE the SDK is of a release and a machine that an `ssh` or `wsl` route leads to has none of the SDK's programs, but those of another release or an `hmz` of any, the SDK SHALL provision it without asking, unless the caller passed `update=False`.

#### Scenario: An earlier release there
- **GIVEN** a released `hmz-sdk`, and a machine with the programs of an earlier release
- **WHEN** a program calls `Client.named` with its name
- **THEN** the programs of the SDK's version are there beside the earlier ones

#### Scenario: Its own release's hmz alone
- **GIVEN** a released `hmz-sdk`, and a machine with an `hmz` of the same release and no programs
- **WHEN** a program calls `Client.named` with its name
- **THEN** the programs of the SDK's version are put there, and nobody is asked

#### Scenario: Told not to
- **GIVEN** a machine with the programs of an earlier release
- **WHEN** a program calls `Client.named` with `update=False`
- **THEN** nothing is put there

#### Scenario: From a checkout
- **GIVEN** `hmz-sdk` of version `0.0.0` and a machine with the programs of an earlier release
- **WHEN** a program calls `Client.named` with its name
- **THEN** nothing is put there, and the `hmz-connector` there carries it

### Requirement: REQ-SDK-016 What provisioning puts on a machine

WHEN a caller provisions a machine, the SDK SHALL put the `hmz-daemon`, the `hmz-connector` and the four `coganchor` builds of its own release in `${XDG_DATA_HOME}/hmz/programs/<version>/` of that machine.

#### Scenario: Nothing there yet
- **GIVEN** a released `hmz-sdk` and a machine without programs
- **WHEN** a caller calls `Programs.provision`
- **THEN** `hmz-daemon`, `hmz-connector` and four builds of `coganchor` are in that directory, each executable
- **AND** the answer's `how` is `fetched` or `pushed`

#### Scenario: There already
- **GIVEN** those programs on the machine
- **WHEN** a caller calls `Programs.provision` again
- **THEN** nothing is downloaded, and the answer's `how` is `there`

### Requirement: REQ-SDK-017 Nothing of Python on a machine it provisions

The SDK SHALL put no Python, no Python package and no `uv` on a machine that it provisions.

#### Scenario: This machine
- **GIVEN** a released `hmz-sdk`, and this machine without programs
- **WHEN** a caller calls `Programs.provision`
- **THEN** the programs are there, and no Python, no Python package and no `uv` is on it that was not there before

#### Scenario: A machine without Python
- **GIVEN** a machine with neither Python nor `uv`
- **WHEN** a caller provisions it
- **THEN** the programs are there, and it still has neither Python nor `uv`

### Requirement: REQ-SDK-018 An archive that is not the release's

IF the SHA-256 of an archive is not the one that the installed `hmz-sdk` states for it, THEN the SDK SHALL unpack nothing of it, leave the programs directory as it was, and raise `Untrusted`.

#### Scenario: One byte changed
- **GIVEN** an archive with one byte changed
- **WHEN** a caller provisions a machine with it
- **THEN** `Untrusted` is raised
- **AND** the machine has no directory of that version

### Requirement: REQ-SDK-019 Programs whole or not there

WHILE it puts programs on a machine, the SDK SHALL leave `${XDG_DATA_HOME}/hmz/programs/<version>/` absent until every one of them is written, and then make it by one rename.

#### Scenario: Two callers at once
- **GIVEN** a machine without programs
- **WHEN** two callers provision it at the same time
- **THEN** both succeed, and one whole set of the programs is there

#### Scenario: Cut off halfway
- **GIVEN** a caller provisioning a machine
- **WHEN** the connection to it ends before the archive is unpacked
- **THEN** the directory of that version does not exist
- **AND** provisioning it again succeeds

### Requirement: REQ-SDK-020 A daemon that runs is left alone

WHILE a daemon runs on a machine, the SDK SHALL neither stop it nor change or remove the programs that it was started from.

#### Scenario: A daemon of an earlier release
- **GIVEN** a daemon started from the programs of an earlier release
- **WHEN** a caller provisions that machine, and then calls `Programs.remove` with `keep=1`
- **THEN** the daemon still runs, and its programs are still there

### Requirement: REQ-SDK-021 Programs of earlier releases

WHEN it has put the programs of its release on a machine, the SDK SHALL remove those of every other release there but the one put there last before it and those that a running daemon, a running flow runner or the user's login service was started from or names, and, on a machine other than this one, the release that `~/.local/bin/hmz-daemon` or `~/.local/bin/hmz-connector` there leads to.

#### Scenario: The third release
- **GIVEN** the programs of releases A and B, put there in that order, no daemon and no flow runner running, and no login service
- **WHEN** a caller puts those of C there
- **THEN** those of B and C are there, and those of A are not

#### Scenario: A runner that outlived its daemon
- **GIVEN** a flow runner that was started from the programs of release A and still runs, and no daemon running
- **WHEN** a caller puts the programs of releases B and C on that machine
- **THEN** those of A are still there

#### Scenario: An installed service
- **GIVEN** a login service that names the `hmz-daemon` of release A
- **WHEN** a caller puts the programs of releases B and C on that machine
- **THEN** those of A are still there

### Requirement: REQ-SDK-022 No download unasked

The SDK SHALL download programs only as a caller provisions a machine or as it reaches one under `REQ-SDK-014` or `REQ-SDK-015`.

#### Scenario: No daemon to start
- **GIVEN** a released `hmz-sdk`, no `hmz-daemon` of its version on this machine, and no daemon running
- **WHEN** a program calls `Client.local`
- **THEN** it raises `OSError`, whose message names the archive and the directory it belongs in
- **AND** nothing is downloaded

### Requirement: REQ-SDK-023 A machine no build is for

IF its release has no build for the system and architecture of a machine, THEN the SDK SHALL raise `Unsupported`, naming both, and change nothing on that machine.

#### Scenario: Another architecture
- **GIVEN** a Linux machine of architecture `riscv64`
- **WHEN** a caller provisions it
- **THEN** `Unsupported` is raised, and its message holds `linux` and `riscv64`

### Requirement: REQ-SDK-024 An SDK of no release

IF the SDK runs from a checkout, THEN `Programs.provision` SHALL raise `Unfetched` and change nothing.

#### Scenario: Provisioning from a checkout
- **GIVEN** `hmz-sdk` of version `0.0.0`
- **WHEN** a caller calls `Programs.provision`
- **THEN** `Unfetched` is raised, and nothing is downloaded

### Requirement: REQ-SDK-025 A machine that cannot download

IF a machine other than this one cannot download the archive or cannot compute its SHA-256, and `source` is `auto`, THEN the SDK SHALL download and check the archive on this machine and send it over the channel.

#### Scenario: No way out
- **GIVEN** a machine reached by `ssh` that has no route to GitHub
- **WHEN** a caller provisions it
- **THEN** the programs are there, and the answer's `how` is `pushed`

#### Scenario: Told to fetch alone
- **GIVEN** the same machine
- **WHEN** a caller provisions it with `source="fetch"`
- **THEN** `Unfetched` is raised, and nothing is sent

### Requirement: REQ-SDK-026 A channel of the caller's

WHERE a caller gives `Programs` a `Channel`, the SDK SHALL do everything that it does on that machine through `Channel.run`.

#### Scenario: A container
- **GIVEN** a `Channel` that runs each command by `docker exec` in a container
- **WHEN** a caller calls `provision` on it
- **THEN** the programs are in the container
- **AND** the SDK itself starts neither `ssh` nor `docker`

### Requirement: REQ-SDK-028 Programs of another platform

IF the `hmz-daemon` of its version is on a machine and does not run there, THEN the SDK SHALL leave it as it is and raise `Unsupported`, saying that the directory holds the programs of another platform.

#### Scenario: A home on two architectures
- **GIVEN** a home directory shared by an `x86_64` and an `aarch64` machine, provisioned from the first
- **WHEN** a caller provisions the second
- **THEN** `Unsupported` is raised, and the first machine's programs are unchanged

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

### Invariant: INV-SDK-004 Nothing downloaded runs unchecked
- **Category:** `security`
- **Verification:** `contract`

The SDK SHALL download programs over `https` alone, redirects included, and have nothing of what was downloaded run, on whichever machine, before its SHA-256 was found to be the one that the installed `hmz-sdk` states.
