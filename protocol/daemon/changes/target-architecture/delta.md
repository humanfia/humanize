# Delta: target-architecture (daemon)

<!--
Each clause and each item ends with the number of the unit of work that applies it: "(unit N)". The unit takes the
mark off as it applies the text to `protocol/daemon/`, and takes the text out of this file in the same pull request.
Items are in the order of the units. The text an item replaces is the one that is there once the units before it were
applied; units 14 and 15, and units 17, 18, 19 and 21, may be applied in any order among themselves.
A `diff` block holds whole lines; the ones that begin with a space are there already and stay.
-->

An item, clause or scenario with the comment `beyond the plan; approved with pull request 1827` under its heading is one that appendices A and B of the plan do not hold; where a second comment names "the part", only that part is. The comments go into no live file.

## Compatibility

- **Level:** `breaking`
- **Migration:** Give a flow what it imports beyond the standard library and `hmz-flowrt`, `hmz.sdk` among it, by the new field `dependencies` of its `hmz.toml`, or have `HMZ_PYTHON` name a Python that has it and `hmz-flowrt`. Run `hmz-daemon fetch` while there is a network where a first driver or flow is to be used without one. Set `HMZ_PYTHON`, a Python of 3.13 or later, in place of `HMZ_PYTHON_FOUND`, which is read no more. Call `hmz-daemon run`, `status`, `stop`, `serve` and `service` in place of `hmz ctl`, `hmz serve` and `hmz service`. No method, parameter, result or error code of the wire changes, and its version stays `4.16.0`.

## Inbound Contract Diff

### `protocol/daemon/hmz-daemon.1.scd`

- `FILES`, _MDIR_/coganchor.sock (unit 18)

````diff
-	The *coganchor controller* every other machine, every fence and every flow
-	worker is reached through; started where none runs.
+	The *coganchor controller* every other machine, every fence, every flow worker
+	and every coding agent is reached through; started where none runs.
````

- `ENVIRONMENT`, *HMZ_FLOW_CALLBACK*: coganchor sets it (REQ-COGANCHOR-011) (unit 21)

````diff
-*HMZ_FLOW_CALLBACK*
-	Never read. Set for a flow worker to its token and the socket it calls back
-	on, _TOKEN_:_SOCKET_.
-
````

- `FILES`, _MDIR_/flow-\*.sock (unit 21)

````diff
-_MDIR_/flow-\*.sock
-	Mode-0600 socket for one flow worker on this machine, removed with it: the
-	daemon's to ask what a flow declares, or of one started ahead.
-
````

- `DESCRIPTION`, *run* (unit 30)

````diff
-	keeping its own *XDG_\** locations, *HUMANIZE_HOME*, *HMZ_PYTHON* and
-	*HMZ_PYTHON_FOUND*; a shell
+	keeping its own *XDG_\** locations, *HUMANIZE_HOME* and *HMZ_PYTHON*; a shell
 	that has not answered within 5 seconds, or fails, leaves its own environment
````

- `ENVIRONMENT`, *HMZ_PYTHON_FOUND* (unit 30)

````diff
-*HMZ_PYTHON_FOUND*
-	The same, as filled in where the user named none: by the client that starts
-	the daemon, to its own Python, and by *hmz-daemon* for its runners. Handed
-	to nothing else.
-
````

### `protocol/daemon/openrpc.json`

Texts of descriptions alone.

## Outbound Effects Diff

### `protocol/daemon/effects.yaml`

- header, at its end (unit 14)

````diff
+# {harness:argv} is the command line a harness driver asks for by process.start or process.run, and
+# {harness:env} a variable it sets there.
 version: 1
````

- `env.read` (unit 14)

````diff
     # dynamic env var pattern: {account:variables} # the variables the ways in of each harness name, an account's `env`
+    # dynamic env var pattern: {self:variable} # this process's whole environment, which a CLI is given less what its account hushes
````

- `env.write` (unit 14)

````diff
     - HMZ_PYTHON  # the caller's, kept when importing the login environment
+    # dynamic env var pattern: {account:variables} # set in a CLI from its account; every other of its kind removed
+    # dynamic env var pattern: {harness:env} # set in a CLI as its driver asks
````

- `subprocess.exec`, the comment of `coganchor`: replace `# the controller, for every other machine` by `# the controller, for every program a harness driver asks for, every other machine` (unit 14)

- `subprocess.exec` (unit 14)

````diff
+    - "{harness:argv}"  # through the controller: the CLI of a turn, and what else a harness driver asks for
     - env  # serve reads NUL-delimited exports, and a csh/tcsh stdio carrier starts a clean shell
````

- header, at its end (unit 18)

````diff
+# {harness:state} is each directory a harness keeps its state in.
 version: 1
````

- `filesystem.create`, moved from `protocol/harnessdriver/effects.yaml` (unit 18)
  <!-- beyond the plan; approved with pull request 1827 -->

````diff
     - ${XDG_CONFIG_HOME}/hmz/.settings.toml.lock  # empty, mode 0600, made by the first that writes settings.toml and never removed
+    - "{harness:state}/"  # each directory a harness keeps its state in, made before a fenced turn so that the fence grants it
+    - "{harness:runtime}/"  # an empty store of the harness's program its CLI fills on its first run, made so that the fence keeps it to reading
````

- `subprocess.exec` (unit 18)

````diff
-    - "{harness:program}"  # `--version` alone, for a bundle's manifest; its driver's host starts it for a turn
+    - "{harness:program}"  # `--version`, for a bundle's manifest
````

- `subprocess.exec` (unit 19)

````diff
-    - dirname
+    - dirname  # the directory of a home a turn moved, on another machine
````

- `subprocess.exec`, the comment of `find`: replace `what git tells nothing of, for a rewind` at the end of the line by `what git tells nothing of, for a rewind; the files a CLI keeps its session in on another machine` (unit 19)

- `subprocess.exec`, the comment of `head`: replace `# no more of an answer than was asked for` at the end of the line by `# no more of an answer than was asked for; the same of a session's log on another machine` (unit 19)

- `subprocess.exec`, the comment of `tail`: replace `# a part of a file too large to hold` at the end of the line by `# a part of a file too large to hold; the same of a session's log on another machine` (unit 19)

- `subprocess.exec`, the comment of `stat`: replace `and what a rewind that was killed had written` at the end of the line by `and what a rewind that was killed had written; the same of a session's log on another machine` (unit 19)

- `filesystem.read`, the comment of `/proc/`: replace `or of a dead flow worker,` by `or of a runner that died,` (unit 21)

- `filesystem.read` (unit 21)
  <!-- beyond the plan; approved with pull request 1827 -->

````diff
-    - /proc/*/environ  # the same: of the processes in the group of this runner or of a flow worker it kills, whether HMZ_FLOW_CALLBACK is that worker's
+    - /proc/*/environ  # the same: which flow workers and CLIs a runner that died had started on this machine, until none is left (REQ-DAEMON-026)
````

- `network.listen` (unit 21)

````diff
-    - unix://${XDG_RUNTIME_DIR}/hmz/flow-*.sock  # 0600: the callback socket of a flow worker on this machine, this process's to ask what a flow declares, or of one started ahead
-    - unix://${TMPDIR}/hmz-{uid}/daemon.sock  # the same four, where the machine directory is there
+    - unix://${TMPDIR}/hmz-{uid}/daemon.sock  # the same three, where the machine directory is there
````

- `network.listen` (unit 21)

````diff
-    - unix://${TMPDIR}/hmz-{uid}/flow-*.sock
````

- `env.write` (unit 21)

````diff
-    - HMZ_FLOW_CALLBACK  # `<token>:<socket>`, handed to a flow worker
````

- `subprocess.exec` (unit 21)

````diff
-    - "{python:flows}"  # `-Pm hmz.flows.worker`: for an epic, through the coganchor controller, on the machine of the worker; here, to ask what a flow declares, or ahead of that (REQ-DAEMON-072); and, of HMZ_PYTHON, `-BPc`, whether it has hmz-flowrt
+    - "{python:flows}"  # through the coganchor controller, on the machine of the worker: `-Pm hmz.flows.worker`, for an epic, to ask what a flow declares, or ahead of either (REQ-DAEMON-072); and, of HMZ_PYTHON, `-BPc`, whether it has hmz-flowrt
````

- `subprocess.ipc`, the comment of `signal://SIGKILL`: delete `to a flow worker still there 20 s after it was told to stop, and to what it started in its own group and the runner's;` (unit 21)

- `subprocess.ipc`, the comment of `signal://SIGSTOP`: replace `and to a flow worker still there 20 s after it was told to stop, and to what either started that` by `, and to what it started that` (unit 21)

- `env.read` (unit 30)

````diff
-    - HMZ_PYTHON_FOUND  # the same, as the client that starts this daemon, or this daemon for a runner, fills it in
````

- `env.write` (unit 30)

````diff
-    - HMZ_PYTHON_FOUND  # the interpreter this daemon found, handed to its runners and unset for all else
````

## MODIFIED Requirements

### Requirement: REQ-DAEMON-014 Flow worker execution (unit 21)
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: the comment on the order of the units -->

<!-- The scenarios are live, and the sentence for the workers of epics. A worker that is only asked what a flow declares, or that is started ahead, moves with unit 21, as INV-DAEMON-006 does; until then it is started here as it was, on its own socket. -->

WHEN an epic starts, or a call needs what only a flow's code says, the daemon SHALL start a worker process for the flow through the coganchor controller alone, the `[exec].command` of a format 1 flow or the `hmz-flowrt` worker of a format 0 flow, on the resolved `flow_env` for an epic and on this machine otherwise, and exchange every message of `protocol/flow/openrpc.json` with it over the socket and token `HMZ_FLOW_CALLBACK` names.

#### Scenario: Running a format 0 flow on this machine
- **GIVEN** an installed flow whose `hmz.toml` says `format = "0"` and has no `[exec]`, and a local `flow_env`
- **WHEN** the epic starts
- **THEN** `hmz.flows.worker` is started by `flows.start` of the coganchor controller with the target `local`, on the Python of REQ-DAEMON-017 or REQ-DAEMON-093
- **AND** the epic runs to its end as one of a format 1 flow does

#### Scenario: Running a format 1 flow on this machine
- **GIVEN** an installed flow whose `hmz.toml` says `format = "1"`, and a local `flow_env`
- **WHEN** the epic starts
- **THEN** its `[exec].command` is started in the same way

#### Scenario: What a worker on this machine may reach
- **GIVEN** a flow on this machine that reads a variable of the daemon's environment and a file of the user's
- **WHEN** it runs
- **THEN** it reads both, being held to no fence

#### Scenario: Asking what a flow declares
- **GIVEN** an installed flow and no epic going
- **WHEN** a client calls `flows.get`
- **THEN** a worker on this machine answers `flow.describe` for the entry asked for, the call is answered from it, and that worker is ended

#### Scenario: Running a flow on another machine
- **GIVEN** a flow whose resolved `flow_env` is a reachable remote machine
- **WHEN** the epic starts
- **THEN** the flow's files are put on that machine, in the directory `flow.resolve` answers there
- **AND** the worker is started there by `flows.start`, and its calls reach the runner through `flows.callback` alone

#### Scenario: Worker startup fails
- **GIVEN** a flow whose worker cannot be started or exits before its first call
- **WHEN** the epic starts
- **THEN** the start is aborted with a structured error saying why, and no worker is left running

#### Scenario: Ending a worker
- **GIVEN** a worker waiting in `worker.take`
- **WHEN** its epic has ended or its runner closes
- **THEN** that `worker.take` is answered `stop` true once no call handed out is unanswered, and a worker still there 20 seconds after that answer is killed

#### Scenario: Closing during a flow
- **GIVEN** a flow under way
- **WHEN** its runner closes
- **THEN** `worker.take` hands out `rpc.cancel` for its `flow.run`, and `stop` once that is answered
- **AND** the time `hosts.stop` allows the runner (REQ-DAEMON-026) goes on meanwhile

## ADDED Requirements

### Requirement: REQ-DAEMON-098 Programs of a harness driver started by the daemon (unit 18)

WHEN a harness driver calls `process.start` or `process.run`, the daemon SHALL start that program through the coganchor controller, where the session it names is placed or, where it names none, on this machine.

#### Scenario: A turn on this machine
- **GIVEN** a session placed on this machine, and an epic started with `profile_environment` true
- **WHEN** its driver asks for the CLI and the CLI runs a program that lasts a second
- **THEN** the CLI runs in the session's working directory, and the epic's profile names that program

#### Scenario: Asking for models
- **GIVEN** no session
- **WHEN** a driver answers `models.list` by running its CLI
- **THEN** the CLI runs on this machine under the account the call named

#### Scenario: A program that is missing
- **WHEN** a driver asks for a program that is not there
- **THEN** its call is refused `HarnessNotInstalled` naming the program

#### Scenario: A driver that dials coganchor itself
- **GIVEN** a format 1 harness driver written for protocol 1.1.0
- **WHEN** a session is opened on it
- **THEN** its `placement.anchor` is given as before, and its turns run

### Requirement: REQ-DAEMON-099 Permission of a session held by the daemon (unit 18)

WHEN it starts a program a harness driver asked for in a session, the daemon SHALL hold it to the session's permission, widened by nothing but the state directories, programs and hosts the harness's profile names, the files of the session's account, the skills and tools the session was opened with, the directory of the run's sessions, the home of the call, and what `needs` of the call names within REQ-HRNDRV-052.

#### Scenario: A write outside the workspace
- **GIVEN** a session whose permission is `workspace-write`
- **WHEN** its CLI writes a file in the user's home outside its own state
- **THEN** the write fails

#### Scenario: A sign-in refreshed in a turn
- **GIVEN** a session under an account whose token the CLI refreshes
- **WHEN** the turn ends
- **THEN** the account holds the new token

#### Scenario: Nothing can hold it
- **GIVEN** a machine on which no fence can be put up
- **WHEN** a driver asks for the CLI of a session held to a permission there
- **THEN** its call is refused `HarnessSandboxed` saying why, and nothing was started

#### Scenario: Held by the CLI's own sandbox
- **GIVEN** a harness that the setting `sandbox.native` names, and a permission that its own sandbox holds
- **WHEN** its CLI is started
- **THEN** the epic's record names the holder `native`

### Requirement: REQ-DAEMON-100 Machine of a CLI recorded (unit 18)

WHERE a session's work is on another machine and no `harness_env` was given, the daemon SHALL decide by REQ-FLOW-004 and REQ-HRNDRV-049 on which machine its CLI runs before it starts the first program of that session, and write in the epic's record whether that is the machine of the work or this one.

#### Scenario: The CLI is installed on the machine of the work
- **GIVEN** a session placed so on a machine where its CLI is installed and can be fenced
- **WHEN** its first turn names the conversation
- **THEN** the session's `harness` in the record is `env`

#### Scenario: The CLI is only here
- **GIVEN** a session placed so on a machine without its CLI
- **WHEN** its first turn names the conversation
- **THEN** the session's `harness` in the record is `local`

### Requirement: REQ-DAEMON-101 Project settings that would act elsewhere (unit 19)

IF the CLI of a session is to run on another machine than its work, and a file of the project sets what the `launchers` of the harness's profile name, THEN the daemon SHALL start nothing and refuse the session, naming each such file and setting.

#### Scenario: A hook in the project's settings
- **GIVEN** a project on another machine whose settings give the CLI a hook, and that CLI installed on this machine alone
- **WHEN** a session is opened on it
- **THEN** it is refused `UnsupportedOperation` naming that file and `hooks`, and the hook ran nowhere

### Requirement: REQ-DAEMON-102 Account of a CLI set by the daemon (unit 18)

WHEN it starts a program under an account, the daemon SHALL give it the variables of that account, and out of its own environment none of the other variables that the ways in of that harness name.

#### Scenario: Another key in the daemon's environment
- **GIVEN** a daemon with `ANTHROPIC_API_KEY` set, and an account of `claude` that signs in by a token
- **WHEN** a turn runs under that account
- **THEN** the environment of its CLI has that token and no `ANTHROPIC_API_KEY`

#### Scenario: No account
- **GIVEN** the same daemon and an agent on no account
- **WHEN** a turn runs
- **THEN** the environment of its CLI has `ANTHROPIC_API_KEY` as the daemon has it

### Requirement: REQ-DAEMON-103 Home of an agent's CLI (unit 18)

WHEN a harness driver calls `home.open`, the daemon SHALL have a home made for that agent's CLI alone, laid over the harness's real home, and remove it once `home.close` is called or its session or the driver process has ended.

#### Scenario: A file written for the CLI
- **GIVEN** a home opened for a session, and a file written into it by `home.write`
- **WHEN** the CLI is started with that home
- **THEN** the CLI reads that file, and the harness's real home has no such file

#### Scenario: The driver dies
- **GIVEN** a driver process with an open home
- **WHEN** it is killed
- **THEN** that home is removed, and the real home is as it was

### Requirement: REQ-DAEMON-104 Callbacks of a CLI (unit 19)

WHEN a program that a CLI runs calls a tool, a command or a hook that its session was opened with, the daemon SHALL have that call answered for the session the CLI was started for, and for no other.

#### Scenario: Two sessions at once
- **GIVEN** two sessions of one driver, each with a tool `note` of its own flow role
- **WHEN** the CLI of the first calls `note`
- **THEN** the flow gets the call for the first session, and its answer reaches that CLI

#### Scenario: A CLI that has ended
- **GIVEN** a program left behind by a CLI whose session was closed
- **WHEN** it calls a tool
- **THEN** its connection is closed without an answer, and the flow gets no call

### Requirement: REQ-DAEMON-105 Sessions kept on another machine (unit 19)

WHILE the CLI of a session runs on another machine than this, the daemon SHALL copy the files that CLI keeps the session in to the run's sessions on this machine, through the coganchor controller alone.

#### Scenario: A log of lines
- **GIVEN** a CLI on another machine that appends lines to its session's log
- **WHEN** its turn goes on
- **THEN** the copy here grows by whole lines before the turn ends

#### Scenario: A database
- **GIVEN** a CLI that keeps its session in a database
- **WHEN** that CLI ends
- **THEN** the copy here is that database, copied whole

#### Scenario: A link in the way
- **GIVEN** a CLI that put a symbolic link in the place of its log or of a directory on the way to it from its home
- **WHEN** the daemon copies
- **THEN** nothing is read through that link

#### Scenario: The machine is gone
- **GIVEN** a machine that cannot be reached any more
- **WHEN** the daemon copies
- **THEN** the epic's `host.log` says so once, and no turn fails for it

## MODIFIED Invariants

### Invariant: INV-DAEMON-006 Control-plane isolation of flow workers (unit 21)
- **Category:** `security`
- **Verification:** `contract`

The daemon SHALL accept the calls of a flow worker, on whichever machine it runs, exclusively through `coganchor controller` and reject any direct connection from a flow worker.
