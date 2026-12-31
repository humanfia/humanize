# Behavior Specification: cli

## Purpose

Provide the `hmz` command-line interface documented in `protocol/cli/hmz*.1.scd`, dispatching user commands to local or remote daemons and emitting structured JSON or human-readable output to standard output with deterministic exit codes and diagnostics on standard error.

## Out of Scope

- `OOS-001`: Accepting undocumented CLI flags, subcommands, or implicit fallback arguments absent from `protocol/cli/hmz*.1.scd`.
- `OOS-002`: Writing diagnostic logs to standard output when standard output carries command data or JSON payloads.
- `OOS-003`: Embedding daemon orchestration logic that bypasses the daemon JSON-RPC contract.

## Requirements

### Requirement: REQ-CLI-001 Help output and exit status

WHEN invoked with `-h` or `--help` on `hmz` or any documented subcommand, the CLI SHALL write usage help to standard output and exit with status `0`.

#### Scenario: Subcommand help invocation
- **GIVEN** any working directory
- **WHEN** `hmz run --help` is executed
- **THEN** the CLI writes usage help to `stdout`, writes nothing to `stderr`, and exits with status `0`

### Requirement: REQ-CLI-002 Usage error exit status

IF an unknown subcommand, unknown flag, or invalid argument value is passed, THEN the CLI SHALL write a diagnostic message to standard error and exit with status `2`.

#### Scenario: Unknown option supplied
- **GIVEN** any working directory
- **WHEN** `hmz --unknown-flag` is executed
- **THEN** the CLI writes an error diagnostic to `stderr` and exits with status `2`

### Requirement: REQ-CLI-003 JSON schema conformance for machine output

WHERE a command is invoked with `--json`, the CLI SHALL emit valid JSON conforming to the corresponding schema in `protocol/cli/schemas/*.schema.json` on standard output.

#### Scenario: Machine-readable error payload
- **GIVEN** a command invoked with `--json` encounters a refusal or runtime error
- **WHEN** the command fails
- **THEN** the emitted error payload conforms to `protocol/cli/schemas/error.schema.json` and the CLI exits with the documented non-zero exit code

### Requirement: REQ-CLI-004 Color suppression under NO_COLOR

WHERE the `NO_COLOR` environment variable is set to a non-empty value or `--no-color` is supplied, the CLI SHALL omit ANSI color escape sequences from its output.

#### Scenario: Color disabled via environment
- **GIVEN** `NO_COLOR=1` is set in the environment
- **WHEN** a command produces text output on `stdout` or `stderr`
- **THEN** the output contains zero ANSI escape sequences

### Requirement: REQ-CLI-005 Machine management command group

WHEN invoked with `hmz machine` and subcommand `list`, `drivers`, `show`, `add`, `rm`, `check`, `discover`, or `import`, the CLI SHALL invoke the corresponding daemon `machines.*` RPC method and conform to `protocol/cli/hmz-machine.1.scd`.

#### Scenario: Listing configured machines as JSON
- **GIVEN** a reachable daemon with configured machines
- **WHEN** `hmz machine list --json` is executed
- **THEN** the CLI writes one JSON document containing `local` and `machines` to `stdout`, writes nothing to `stderr`, and exits with status `0`

#### Scenario: Checking an unreachable machine
- **GIVEN** a reachable daemon with saved machine `ssh` `offline-box` whose check returns `reached: false`
- **WHEN** `hmz machine check ssh offline-box` is executed
- **THEN** the CLI exits with status `1`

#### Scenario: Unknown machine subcommand
- **GIVEN** any working directory
- **WHEN** `hmz machine bogus` is executed
- **THEN** the CLI writes a usage diagnostic to `stderr` and exits with status `2`

### Requirement: REQ-CLI-006 Machine add opt-in auto option

WHEN `hmz machine add DRIVER NAME` receives `auto=true` or `auto=false`, the CLI SHALL forward the boolean `auto` value to `machines.set` and reject non-boolean `auto` values with exit status `2`.

#### Scenario: Enabling auto-selection on machine add
- **GIVEN** a reachable daemon and valid `ssh` fields
- **WHEN** `hmz machine add ssh gpu-box host=gpu-box auto=true` is executed
- **THEN** the CLI sends `auto: true` to `machines.set` and exits with status `0`

#### Scenario: Invalid auto value rejected before mutation
- **GIVEN** any working directory
- **WHEN** `hmz machine add ssh gpu-box host=gpu-box auto=maybe` is executed
- **THEN** the CLI writes a usage diagnostic to `stderr`, sends no write RPC to the daemon, and exits with status `2`

### Requirement: REQ-CLI-007 Deprecated runtime alias forwarding

WHEN invoked with `hmz runtime` and any documented subcommand, the CLI SHALL emit a deprecation warning to `stderr` and execute the equivalent `hmz machine` behavior with the same exit status.

#### Scenario: Forwarding runtime list with deprecation warning
- **GIVEN** a reachable daemon with saved machines
- **WHEN** `hmz runtime list` is executed
- **THEN** the CLI writes a deprecation warning referencing `hmz machine` to `stderr`, writes the machine listing to `stdout`, and exits with status `0`

#### Scenario: Preserving JSON stdout purity under runtime alias
- **GIVEN** a reachable daemon with saved machines
- **WHEN** `hmz runtime list --json` is executed
- **THEN** the CLI writes valid JSON exclusively to `stdout`, writes the deprecation warning exclusively to `stderr`, and exits with status `0`

### Requirement: REQ-CLI-008 Preserved env commands and unified env spec grammar

The CLI SHALL keep `hmz env` subcommands unchanged without conflict and accept both `-e ROLE=DRIVER[@MACHINE][/WORKDIR]` and ad-hoc `DRIVER@[ADDRESS]/WORKDIR` in `hmz run`.

#### Scenario: Host environment list and rm remain unaffected
- **GIVEN** an active host with open environments
- **WHEN** `hmz env list` is executed
- **THEN** the CLI lists the host's environments without conflicting with `hmz machine list`

#### Scenario: Unified env spec forms accepted by hmz run
- **GIVEN** a reachable daemon and a flow declaring env role `work`
- **WHEN** `hmz run` is invoked with `-e work=ssh@gpu-box/srv/repo` or `-e work=ssh@[user@host:2222]/srv/repo`
- **THEN** the CLI parses the env spec under the unified grammar without raising a usage error

### Requirement: REQ-CLI-009 Flow execution environment option on hmz run

WHEN `hmz run` is invoked with `--flow-env SPEC`, the CLI SHALL validate `SPEC` against the unified `DRIVER[@MACHINE][/WORKDIR]` or `DRIVER@[ADDRESS]/WORKDIR` grammar and forward it as `flow_env` to the daemon.

#### Scenario: Running a flow with a saved machine flow_env
- **GIVEN** a reachable daemon and a saved `ssh` machine `gpu-box`
- **WHEN** `hmz run -f demo --flow-env ssh@gpu-box/srv/work "run task"` is executed
- **THEN** the CLI parses `ssh@gpu-box/srv/work` and sends `flow_env: "ssh@gpu-box/srv/work"` to the daemon

#### Scenario: Running a flow with an ad-hoc address flow_env
- **GIVEN** a reachable daemon
- **WHEN** `hmz run -f demo --flow-env ssh@[user@host:2222]/srv/work "run task"` is executed
- **THEN** the CLI parses `ssh@[user@host:2222]/srv/work` and sends it as `flow_env` to the daemon

#### Scenario: Rejecting a malformed --flow-env specification
- **GIVEN** any working directory
- **WHEN** `hmz run -f demo --flow-env "://bad-spec" "run task"` is executed
- **THEN** the CLI writes a usage diagnostic to `stderr`, sends no start RPC to the daemon, and exits with status `2`

### Requirement: REQ-CLI-010 Overriding a flow LocalEnv role via -e

WHEN `hmz run` is invoked with `-e ROLE=SPEC` targeting a flow's `LocalEnv` role, the CLI SHALL accept the unified env spec and forward the binding in `envs` to the daemon without rejecting it as a usage error.

#### Scenario: Overriding a LocalEnv role with a remote machine
- **GIVEN** a reachable daemon and a flow declaring a `LocalEnv` role named `local`
- **WHEN** `hmz run -f demo -e local=ssh@gpu-box/srv/work "run task"` is executed
- **THEN** the CLI forwards `envs: {"local": "ssh@gpu-box/srv/work"}` to the daemon without raising a usage error

#### Scenario: Rejecting duplicate -e bindings for the same LocalEnv role
- **GIVEN** any working directory
- **WHEN** `hmz run -f demo -e local=ssh@box1/a -e local=ssh@box2/b "run task"` is executed
- **THEN** the CLI writes a usage diagnostic to `stderr` and exits with status `2`

### Requirement: REQ-CLI-011 Python of a daemon it starts

WHEN a command starts this machine's daemon, the Python that the command runs on has the packages `hmz-flowrt` and `hmz-drivers`, and `HMZ_PYTHON` is not set, the CLI SHALL start it with `HMZ_PYTHON_FOUND` naming that Python, and with `HMZ_PYTHON` left unset.

#### Scenario: Installed for one user
- **GIVEN** the packages of Humanize installed by `pip install --user`, `HMZ_PYTHON` not set, and no daemon running
- **WHEN** `hmz run` is given a flow of format 0
- **THEN** the flow runs

#### Scenario: Named by nobody
- **GIVEN** those packages installed with the Python that the command runs on, `HMZ_PYTHON` not set, and no daemon running
- **WHEN** a command starts the daemon
- **THEN** that daemon has `HMZ_PYTHON_FOUND` naming that Python, and no `HMZ_PYTHON`

#### Scenario: Named by the user
- **GIVEN** `HMZ_PYTHON` set to a Python of the user's choice, and no daemon running
- **WHEN** a command starts the daemon
- **THEN** that daemon has `HMZ_PYTHON` as the user set it

### Requirement: REQ-CLI-013 Routes of kind p2p through the connector

WHEN a route of kind `p2p` is dialled, the CLI SHALL leave finding the daemon and the connection to it to `hmz-connector`, and open no connection of its own for it.

#### Scenario: What the program itself connects to
- **GIVEN** a daemon that is reached by `p2p` alone
- **WHEN** a command is run on it
- **THEN** the daemon answers, and every connection that leads off this machine is one of `hmz-connector`'s

### Requirement: REQ-CLI-014 The commands a page names

The commands that `hmz` takes, and the options of each, SHALL be those that the synopses of the pages under `protocol/cli` name, and the two forwards of REQ-CLI-021.

#### Scenario: A command and an option of a synopsis
- **GIVEN** the synopses of the pages under `protocol/cli`
- **WHEN** each command is given each option its synopsis names
- **THEN** none is refused as an unknown command or as an unrecognized argument

#### Scenario: A command in no synopsis
- **GIVEN** the commands that `hmz help --json` lists
- **WHEN** each is looked for in the synopses of the pages
- **THEN** each is found, and neither `connector` nor `serve` is among them

#### Scenario: A target given to a command on the registry
- **GIVEN** a registry without a target named `nosuch`
- **WHEN** the user runs `hmz remote list -t nosuch`
- **THEN** it writes what `hmz remote list` writes, and exits with 0

#### Scenario: An epic started without a task
- **GIVEN** a flow `demo` that is installed
- **WHEN** the user runs `hmz run start demo`
- **THEN** an epic of `demo` starts, and its task is empty

### Requirement: REQ-CLI-015 One writer of the settings at a time

WHEN it writes `settings.toml`, the CLI SHALL hold an exclusive lock on `.settings.toml.lock` beside it, for which it waits at most 30 seconds, from reading the file to replacing it as a whole.

#### Scenario: Two programs write at once
- **GIVEN** another program that holds the lock and is about to write a key of its own
- **WHEN** the user runs `hmz remote add box ssh://box`
- **THEN** `settings.toml` holds both changes once both are done

#### Scenario: A home nothing was written in yet
- **GIVEN** no `settings.toml` and no `.settings.toml.lock`
- **WHEN** the user runs `hmz remote add box ssh://box`
- **THEN** `settings.toml` and an empty `.settings.toml.lock` are there, each of mode 0600, and nothing else is left beside them

### Requirement: REQ-CLI-016 The daemon it starts

WHEN a command starts this machine's daemon, the CLI SHALL start the first `hmz-daemon` of its own version there is of: the one in `${XDG_DATA_HOME}/hmz/programs/<version>/`, the one its checkout built, and the one on `PATH`.

#### Scenario: One of another version on PATH
- **GIVEN** an `hmz-daemon` of another version on `PATH` and one of the command's version in its programs directory
- **WHEN** a command starts the daemon
- **THEN** the one in the programs directory runs

#### Scenario: None but one of another version
- **GIVEN** only an `hmz-daemon` of another version on `PATH`
- **WHEN** a command starts the daemon
- **THEN** that one is not started

### Requirement: REQ-CLI-017 Programs of its release

WHEN a released `hmz` is to update, or to start this machine's daemon or `hmz-connector`, and finds no such program of its version, the CLI SHALL fetch the archive for this machine from that version's GitHub release into `${XDG_DATA_HOME}/hmz/programs/<version>/`.

#### Scenario: Nothing there yet
- **GIVEN** a released `hmz` and no programs
- **WHEN** `hmz update --programs` is executed
- **THEN** `hmz-daemon`, `hmz-connector` and four builds of `coganchor` are in that directory
- **AND** the command exits with status `0`

#### Scenario: There already
- **GIVEN** the programs are there
- **WHEN** it is executed again
- **THEN** nothing is fetched
- **AND** the command exits with status `0`

#### Scenario: A checkout
- **GIVEN** `hmz` run from a checkout
- **WHEN** a command needs the daemon
- **THEN** nothing is fetched

### Requirement: REQ-CLI-018 An archive that is not the release's

IF the SHA-256 of a fetched archive is not the one the installed `hmz-sdk` states for it, THEN the CLI SHALL unpack nothing of it, leave the programs directory as it was, and exit with a non-zero status.

#### Scenario: One byte changed
- **GIVEN** an archive with one byte changed
- **WHEN** `hmz update --programs` fetches it
- **THEN** no directory of that version exists
- **AND** the command exits with status `1`

### Requirement: REQ-CLI-019 Programs of earlier releases

WHEN the CLI has fetched the programs of a release, the CLI SHALL remove those of every other release but the one fetched last before it and those that REQ-SDK-021 keeps.

#### Scenario: The third release
- **GIVEN** the programs of releases A and B, fetched in that order, and no daemon, flow runner or login service that uses those of A
- **WHEN** those of C are fetched
- **THEN** those of B and C are there and those of A are not

#### Scenario: A daemon of the first release still runs
- **GIVEN** the programs of releases A and B, fetched in that order, and a running daemon that was started from those of A
- **WHEN** those of C are fetched
- **THEN** those of A, B and C are there

### Requirement: REQ-CLI-020 Daemons through the SDK alone

The CLI SHALL dial, start, provision and register daemons through the public members of `hmz.sdk` alone.

#### Scenario: Installed with the SDK alone
- **GIVEN** a Python environment with `hmz`, `hmz-sdk` and what those need from elsewhere, no other package of Humanize, and a running daemon
- **WHEN** `hmz run list` is executed
- **THEN** it lists the epics of the workspace and exits with status `0`

#### Scenario: An SDK that reaches nothing
- **GIVEN** an `hmz.sdk` whose `Client.local` raises `OSError`, and a running daemon
- **WHEN** `hmz run list` is executed
- **THEN** it opens no connection to that daemon and exits with status `3`

### Requirement: REQ-CLI-021 Two commands that older callers use

WHEN invoked as `hmz connector stdio` or `hmz serve`, the CLI SHALL become `hmz-connector stdio` or `hmz-daemon serve` of its version, as the same process and with the same arguments, but for `--no-color`, `-q`, `--quiet`, `-v` and `--verbose` of the first, which it drops.

#### Scenario: A client of an earlier release over ssh
- **GIVEN** this release's `hmz` on the host of an `ssh` route
- **WHEN** a client of an earlier release runs `hmz connector stdio` there
- **THEN** the first line on `stdout` is `{"hmz":"stdio/1"}`, and the session goes on after it

#### Scenario: Options that hmz-connector does not take
- **GIVEN** the programs of this release, and a running daemon
- **WHEN** `hmz connector stdio --no-color -q --route unix:` is executed
- **THEN** `hmz-connector stdio --route unix:` runs, and the first line on `stdout` is `{"hmz":"stdio/1"}`

#### Scenario: A login service of an earlier release
- **GIVEN** a systemd user unit that runs `hmz serve`
- **WHEN** systemd starts it
- **THEN** `hmz-daemon serve` runs under the main process ID of that unit

#### Scenario: No such program
- **GIVEN** a released `hmz`, no programs, and no way to GitHub
- **WHEN** `hmz serve` is executed
- **THEN** it says why on `stderr` and exits with status `4`

### Requirement: REQ-CLI-022 A forward says so

WHEN invoked as `hmz connector stdio` or `hmz serve`, the CLI SHALL write to `stderr`, before that program runs, one line that names the program to run in its place and says that the next minor release has this command no more.

#### Scenario: The line of a forward
- **GIVEN** the programs of this release
- **WHEN** `hmz connector stdio` is executed
- **THEN** the first line on `stderr` names `hmz-connector stdio`, and no byte of it is on `stdout`

### Requirement: REQ-CLI-023 Commands that moved

WHEN invoked with `web`, `ctl`, `service`, or `connector` followed by anything but `stdio`, the CLI SHALL write to `stderr` the command line that does the same now, start nothing, and exit with status `2`.

#### Scenario: The web interface
- **GIVEN** no `hmz-web` on `PATH`
- **WHEN** `hmz web --port 8080` is executed
- **THEN** `stderr` names `hmz-web` and `uv tool install hmz-web`, and the CLI exits with status `2`

#### Scenario: The runners of a controller
- **WHEN** `hmz ctl runners -t box` is executed
- **THEN** `stderr` names `hmz remote runners`, and the CLI exits with status `2`

#### Scenario: A program that is not on PATH
- **GIVEN** the programs of this release, and no `hmz-daemon` on `PATH`
- **WHEN** `hmz ctl stop` is executed
- **THEN** `stderr` names `stop` after the absolute path of that `hmz-daemon`, and no daemon is stopped

### Requirement: REQ-CLI-024 Runners of a controller

WHEN `hmz remote runners` is executed, the CLI SHALL write each detached runner that the controller `-t` names holds, and with `--running` only those with an epic, a chat or a command going on.

#### Scenario: One runner of two is at work
- **GIVEN** a controller `box` with two runners, one of which runs an epic
- **WHEN** `hmz remote runners -t box --running --json` is executed
- **THEN** `stdout` holds one JSON document whose `runners` has that one runner alone

#### Scenario: An unreachable controller
- **GIVEN** a registered target `box` that cannot be reached
- **WHEN** `hmz remote runners -t box` is executed
- **THEN** the CLI exits with status `3`

### Requirement: REQ-CLI-025 Programs by their names

WHEN the CLI has put the programs of its release on this machine, the CLI SHALL make `hmz-daemon` and `hmz-connector` in `${HOME}/.local/bin/` links to them, but leave whatever is there by that name and is no link into `${XDG_DATA_HOME}/hmz/programs/`.

#### Scenario: A later release
- **GIVEN** those links to the programs of release A
- **WHEN** the programs of release B are fetched
- **THEN** both links lead to those of B

#### Scenario: A program of the user's own
- **GIVEN** a file `${HOME}/.local/bin/hmz-daemon` that is no such link
- **WHEN** the programs are fetched
- **THEN** that file is as it was

## Invariants

### Invariant: INV-CLI-001 Stdout data purity
- **Category:** `format`
- **Verification:** `contract`

The CLI SHALL never write debug logs or diagnostic warnings to `stdout` for commands whose `stdout` is a structured data interface.

### Invariant: INV-CLI-002 Exit code contract fidelity
- **Category:** `boundary`
- **Verification:** `pbt`

The CLI SHALL exit exclusively with exit status codes documented in the invoked command's man page under `protocol/cli/hmz*.1.scd` or, for a command that moved, in `protocol/cli/hmz.1.scd`.

### Invariant: INV-CLI-003 Deprecation warning stream isolation
- **Category:** `format`
- **Verification:** `contract`

The CLI SHALL write what it says of `hmz runtime`, of a forward and of a command that moved exclusively to `stderr` and never to `stdout`, save the error document of `--json`.

### Invariant: INV-CLI-004 Unified env spec grammar consistency
- **Category:** `format`
- **Verification:** `pbt`

The CLI SHALL accept the exact same set of `SPEC` strings after `--flow-env` as after `ROLE=` in `-e ROLE=SPEC` under the unified driver grammar.

### Invariant: INV-CLI-005 Programs its scripts start
- **Category:** `security`
- **Verification:** `contract`

The CLI SHALL start through its own shell scripts, on whichever machine a script runs, only programs declared in `protocol/cli/effects.yaml`.

### Invariant: INV-CLI-006 An installation nobody may write to
- **Category:** `security`
- **Verification:** `contract`

IF the user may not write where a module is installed, THEN the CLI SHALL run as it does elsewhere, leave no compiled module and say nothing of it.
