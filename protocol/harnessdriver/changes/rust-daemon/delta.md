# What the harness driver protocol lacks for the Rust daemon

Nothing here is in force. Each proposal can be taken or refused by itself, and they are in the
order of their weight. Code is named by its path under `packages`; "the Python daemon" is the one
this daemon replaces, at 3c92922b0.

## Compatibility

- **Level:** `additive`
- **Migration:** None for the user. H1 and H2 raise `info.version` to 1.1.0 while `protocol` in `driver.hello` stays `1`. The daemon and `hmz-drivers`, which hosts every driver there is today, are released together, and no format 1 driver has been released for.

## Proposals

### H1 A conversation goes on after its driver process is lost

- **What:** Where the driver process of a harness is lost, the next turn takes up the same conversation in its place, instead of asking for a copy of it. agy, devin, cursor-agent, dsh and mcode can make no copy.
- **Where:** `hmz-daemon/src/harness/seat.rs:171-172` always sends `carry_on`, and `openrpc.json` says that is always a copy. `hmz-drivers/src/hmz/drivers/harnessdriving/session.py:128-139` refuses it for those five harnesses, and `landing.py:245-257` for every CLI that runs on another machine. The code of the new marker is still to be written.
- **Python daemon:** Yes. It resumed the conversation in its place.
- **If refused:** One crash of a driver, or one turn that has to be killed, ends every conversation that harness has open: each later turn is refused `cannot fork a session`, though the CLI could go on.
- **Advice:** Take it.

### H2 Which tokens a CLI counts

- **What:** The driver says which kinds of token its CLI reports, so that a client can show that a figure is a lower bound.
- **Where:** `hmz-daemon/src/harness/driver.rs:179-180` leaves the list empty; `hosts/figures/mod.rs:50-55` uses it.
- **Python daemon:** Yes, from the harness's own class.
- **If refused:** Tokens and costs of a CLI that reports only some kinds are shown as though they were all.
- **Advice:** Take it.

### H3 `uv` is killed when an install is given up

- **What:** Installing what a driver depends on is ended when it is cancelled, takes over 900 seconds, or its driver process ends.
- **Where:** `hmz-drivers/src/hmz/drivers/envdriving/sites.py:155-162,203-211`, which env drivers and harness drivers share.
- **Python daemon:** Those out of time, yes, undeclared.
- **If refused:** An install that was cancelled goes on downloading with nobody to use it.
- **Advice:** Take it, as E3 of the env driver's proposals.

### H4 Whether Linux allows agy its sandbox

- **What:** The agy driver reads three settings of the kernel to learn whether agy's own sandbox can start here.
- **Where:** `hmz-drivers/src/hmz/harnessdrivers/builtin/agy/agy_agent.py:203-216`.
- **Python daemon:** The same code, undeclared.
- **If refused:** agy is started in a sandbox that cannot run on such a system, and its turns fail with a message of its own.
- **Advice:** Take it.

### H5 What the schema says of setup

- **What:** `[exec].setup` runs in the copy that is installed, before it is moved into place, and what it leaves has to be movable. It belongs to D1 of the daemon's proposals.
- **Where:** `hmz-daemon/src/catalog/installing.rs:246-274`; `schemas/harness-driver.schema.json`.
- **Python daemon:** No. Format 1 is new.
- **If refused:** Authors learn it only from the refusal of an install.
- **Advice:** Take it with D1.

### H6 Python keeps what it compiled of Humanize's own code

- **What:** The host of a harness driver may leave `__pycache__` beside Humanize's own Python packages, as Python does unless it is told not to. It writes none beside a driver installed from elsewhere, and none at all where the directory is not its user's to write.
- **Where:** `hmz-drivers/src/hmz/drivers/__main__.py:126`, which tells Python to write none, and would do so only once Humanize's own are imported.
- **Python daemon:** Yes, undeclared. It was a Python program and left Python's default alone.
- **If refused:** Every process of a built-in driver compiles the same modules again, about a third of the processor time it takes to start. The first list of a daemon starts all 17, so it is that much later on every machine whose installer compiled nothing, as `uv` does not by default. Nothing else changes.
- **Advice:** Take it.

## Inbound Contract Diff

H1, `openrpc.json`, `session.open`:

```diff
   "name": "carry_on",
-  "description": "... or one session.record named and no process has open any more -- an ended chat's, or that of a driver process that is gone. It is carried on in a copy its first turn makes; the kept one stays as it is. ..."
+  "description": "... or one session.record named and no process has open any more -- an ended chat's, or that of a driver process that is gone. Without `regain` it is carried on in a copy its first turn makes; the kept one stays as it is. ..."
+ },
+ {
+  "name": "regain",
+  "required": false,
+  "schema": {"type": "boolean", "default": false},
+  "description": "Only with carry_on, else InvalidParams: that conversation is this session's own, whose driver process is gone, and `placement` is the one it had. It is gone on with in its place, on whichever machine its CLI runs; no copy is made. SessionError where it is not at its place, or where the CLI of the lost process still has it open."
  }
```

H2, `openrpc.json`, `DriverInfo`:

```diff
   "properties": {
+   "counts": {
+    "type": "array",
+    "items": {"type": "string"},
+    "uniqueItems": true,
+    "description": "The kinds of token the CLI reports, sorted: what is not among them is in no figure of its usage. Empty or absent where that is not known."
+   },
```

H5, `schemas/harness-driver.schema.json`, `exec.setup`:

```diff
-"description": "Optional one-time install/build command executed during `hmz driver harness install`."
+"description": "Optional one-time install/build command executed during `hmz driver harness install`, in the copy to be installed, which is moved into place after it: nothing it leaves may name the directory it ran in or be a symbolic link."
```

## Outbound Effects Diff

`filesystem.read`:

```diff
 H4
+    - /proc/sys/kernel/apparmor_restrict_unprivileged_userns  # used by hmz's built-in agy driver, Linux: whether agy's own sandbox can start
+    - /proc/sys/kernel/unprivileged_userns_clone  # the same
+    - /proc/sys/user/max_user_namespaces  # the same
```

`filesystem`, where `{python:hmz}` is each directory Humanize's own Python packages are imported from:

```diff
 H6, write and create
+    - "{python:hmz}/**/__pycache__/**"  # what Python compiled of a module of Humanize's own, for the next process; never of a driver's from elsewhere
```

`subprocess.ipc`:

```diff
 H3
+    - signal://SIGKILL  # to the process group of the uv that driver.prepare started: given up, over 900 s, or, on Linux, by the kernel as the driver process ends
```

## ADDED Requirements

### Requirement: REQ-HRNDRV-028 Own conversation regained

WHEN `session.open` has `regain` true, the harness driver SHALL go on with the conversation `carry_on` names in its place, making no copy of it.

#### Scenario: A harness that makes no copies
- **GIVEN** a driver whose `agent-mixins` name neither `fork` nor `fork-in-place`, and a conversation whose driver process was killed
- **WHEN** a session is opened with it as `carry_on` and `regain` true, and a turn is started
- **THEN** the turn knows what was said before, and `session.record` names the same conversation

#### Scenario: A CLI on another machine
- **GIVEN** a conversation whose CLI runs on another machine, and whose driver process was killed
- **WHEN** a session is opened with it as `carry_on`, `regain` true and the placement it had
- **THEN** it is opened, and its next turn runs on that machine and knows what was said before

#### Scenario: Without a conversation
- **WHEN** `session.open` has `regain` true and no `carry_on`
- **THEN** it is refused `InvalidParams`

### Requirement: REQ-HRNDRV-029 Kinds of token told

The harness driver SHALL list in `counts` of `driver.info` every kind of token its CLI's reports name, sorted, and no other.

#### Scenario: A CLI that reports no reasoning tokens
- **GIVEN** a CLI whose reports name `input` and `output` alone
- **WHEN** `driver.info` is sent
- **THEN** `counts` is `["input", "output"]`

#### Scenario: A CLI added by hand
- **GIVEN** a CLI that promises nothing of what it reports
- **WHEN** `driver.info` is sent
- **THEN** `counts` is empty

## MODIFIED Requirements

### Requirement: REQ-HRNDRV-017 Forked and carried conversations

WHEN `session.open` names `fork_of`, or `carry_on` without `regain`, the harness driver SHALL continue from a copy of that conversation, leaving the original as it was.

#### Scenario: A fork in another directory
- **GIVEN** a driver whose `agent-mixins` name `fork`, and an open session
- **WHEN** a session is opened with `fork_of` it and a placement in another directory
- **THEN** its first turn knows what the original said and works in that directory
- **AND** a later turn of the original knows nothing the fork said

#### Scenario: A fork elsewhere on a harness that forks only in place
- **GIVEN** a driver whose `agent-mixins` name `fork-in-place` and not `fork`
- **WHEN** the placement is another directory
- **THEN** `session.open` is refused `UnsupportedOperation`

#### Scenario: A fork onto another machine
- **WHEN** the placement of a fork is on another machine than its original's
- **THEN** `session.open` is refused `UnsupportedOperation`

#### Scenario: The original went on first
- **GIVEN** a session opened with `fork_of` another, which has taken a turn since
- **WHEN** the first `turn.start` of the fork is sent
- **THEN** it is refused `SessionError`, and no prompt is sent

#### Scenario: Nothing to fork
- **WHEN** `fork_of` names a session that has landed no turn
- **THEN** `session.open` is refused `SessionError`

#### Scenario: A kept conversation in a later run
- **GIVEN** what `session.keep` answered in an earlier run
- **WHEN** a session is opened with it as `carry_on`
- **THEN** its first turn knows what was said before

### Requirement: REQ-HRNDRV-027 Driver process lost

IF a harness-driver process exits with calls unanswered, THEN its owner SHALL fail each of them with kind `HarnessDropped`, count what its open turns spent as unknown, and start a new process for its next call.

#### Scenario: Crash during a turn
- **GIVEN** a turn in flight whose conversation `session.record` has named
- **WHEN** the driver process crashes
- **THEN** the turn fails as `HarnessDropped`
- **AND** the owner takes the next attempt in a new process, in a session opened with `carry_on` that conversation and `regain` true

#### Scenario: Program that is missing
- **GIVEN** a format 1 package whose `[exec].command` names no program
- **WHEN** a session is opened on it
- **THEN** it fails as `HarnessUnrecoverable` with a message naming the driver
