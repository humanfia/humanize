# What the flow protocol lacks or says wrong for the Rust daemon

Nothing here is in force. Each proposal can be taken or refused by itself. Code is named by its path
under `packages`; "the Python daemon" is the one this daemon replaces, at 3c92922b0.

## Compatibility

- **Level:** `additive`
- **Migration:** None for a flow, but F2 has a turn cut off at a hard limit that let it finish before. F1 and F3: a daemon reads a message without the new field as it does today, so a worker that does not send it goes on working. `info.version` of `openrpc.json` becomes 1.1.0. A daemon of 1.0.0 refuses a field it does not know, as `ErrorData` and the params of `call.end` are closed; no release has one, and hmz's worker and daemon come together.

## Proposals

### F1 An epic ended by a flow's own refusal

- **What:** A worker says of the exception that ended a flow whether it is a refusal (`hmz.sdk.Refused`, or a class derived from it), and which class of `hmz.flows` it was raised from.
- **Why:** `Ending` of `protocol/daemon/openrpc.json` asks for both, and `ErrorData` has no word for either. A class that is both `Refused` and `CostExceeded` is to end its epic as `refused`, and ends it as `budget`. `raise Refused("try again later") from HarnessThrottled(...)` is to name `HarnessThrottled`, and names nothing.
- **Where:** `hmz-flowrt/src/hmz/flows/_internal/faults.py` (`fault_of`), `hmz-wire/src/flow.rs` (`ErrorData`) and `hmz-daemon/src/run/ending.rs`. The code is still to be written.
- **Python daemon:** Yes, both. It ran the flow itself and looked at the exception.
- **If refused:** These two rare endings are told differently from the Python daemon: the first as out of budget, the second without the cause. The epic ends either way, and its message is the same. `Ending` then promises more than is done.
- **Advice:** Take it.

### F2 A hard limit around a tighter graceful one

- **What:** The words for a flow's author, that a turn is held to the least remaining of each limit, become what REQ-DAEMON-044 of the daemon says: every limit that is not graceful holds. It is one choice with D15 of the daemon's proposals, where both places are quoted.
- **Where:** `protocol/flow/sdk/hmz/flows/__init__.pyi`, `Budget`; `docs/builder/budgets.md:212` with it.
- **Python daemon:** It went by the least remaining.
- **If refused:** D15 is to be settled the other way, by taking the sentence out of REQ-DAEMON-044.
- **Advice:** Take it with D15.

### F3 What a called flow ended by

- **What:** A worker that says a called flow did not return says as well why: its budget was spent, its caller cancelled it, or it raised something else.
- **Where:** `hmz-flowrt/src/hmz/flows/_internal/calling.py` (`_runs`), `hmz-wire/src/flow.rs` and `hmz-daemon/src/flow/calls.rs` (`closes_out`), which guesses today. The code is still to be written.
- **Python daemon:** Yes. It ran the flow itself and looked at the exception.
- **If refused:** Two endings of a called flow are shown wrong in `runs.get`, in a trace and in every client: one its caller cancelled reads `failed` and not `stopped`, and one that failed right after its budget ran out reads `stopped` and not `failed`. The epic itself ends as it should.
- **Advice:** Take it.

### F4 Helpers of `hmz` that are gone

- **What:** `effects.yaml` stops listing what `hmz.machine()`, `hmz.scratch()`, `hmz.config()` and the other path helpers do. They were removed in #1539, and `hmz/__init__.pyi`, which the file refers to, is empty.
- **Where:** `protocol/flow/effects.yaml`; no package has the functions, and a worker does none of this. The section "Find Humanize directories" of `docs/builder/context.md` goes with it.
- **Python daemon:** It did not have them any more either.
- **If refused:** The manifest allows a flow worker more than it does, and refers to functions that are not there.
- **Advice:** Take it, with S3 of the SDK's proposals.

## Inbound Contract Diff

`openrpc.json`, `ErrorData`:

```diff
+ "refused": {
+  "type": "string",
+  "description": "Of flow.run failing by an exception that is an hmz.sdk.Refused, whatever its kind: the class of hmz.flows outside BudgetExceeded it was raised from (its __cause__), named as ErrorKind names one, or `` where it was raised from none. Absent of any other exception."
+ }
  "returncode": {
   "type": "integer",
-  "description": "Of EnvCommandFailed."
+  "description": "Of EnvCommandFailed. Where refused is EnvCommandFailed, that of the exception refused names."
  }
```

F2, `sdk/hmz/flows/__init__.pyi`, `Budget`:

```diff
-    is cancelled and raises `DurationExceeded`. A turn is held to the least remaining
-    of each limit, the not-graceful one winning a tie. `cost=math.inf` is unlimited and
+    is cancelled and raises `DurationExceeded`. Every limit around a turn holds by its own
+    grace: one that is not graceful stops the harness as it is reached, however much less a
+    graceful one had left. `cost=math.inf` is unlimited and
```

F3, `openrpc.json`, `call.end`:

```diff
   "name": "ok",
   ...
+ },
+ {
+  "name": "cause",
+  "required": false,
+  "schema": {
+   "enum": ["spent", "cancelled", "raised"],
+   "description": "Only beside ok false, what the function ended by: spent for a BudgetExceeded, cancelled for a CancelledError or GeneratorExit, which its caller's giving the call up raises there, raised for anything else. A call that ended spent or cancelled is recorded as stopped, one that raised as failed. Absent, the daemon goes by what it knows of the call."
+  }
  }
```

D14 of the daemon's proposals, `openrpc.json`, `AgentRole`:

```diff
  "default_agent": {
-  "type": "string"
+  "type": "string",
+  "description": "The agent the flow's author proposes for the role, as `-a` takes one. Shown to whoever starts the flow; no role is filled with it unasked."
  }
```

`info.version`: `1.0.0` becomes `1.1.0`. `protocol` of `worker.take` stays `"1"`.

## Outbound Effects Diff

Header comments:

```diff
 F4
-# ${NAME} is an environment variable; ${TMPDIR} stands for the temporary directory as Python's
-# tempfile finds it (TMPDIR, TEMP or TMP, else /tmp, /var/tmp or /usr/tmp).
-# {env:HMZ_FLOW_CALLBACK} the socket that variable names, {arg:at} the directory a flow passes
-# `hmz.scratch`, {arg:at:ancestor} each directory above it. These are the effects of a flow
+# {env:HMZ_FLOW_CALLBACK} the socket that variable names. These are the effects of a flow
-# worker, placing the files and installing what the worker needs. What the package `hmz` hands
-# through (hmz/__init__.pyi) does when a flow calls it is the flow's, and is here; under a private
-# daemon of the SDK the directories it answers are that daemon's, which protocol/sdk/effects.yaml
-# declares.
+# worker, placing the files and installing what the worker needs.
```

`filesystem`, `env.read` and `system`:

```diff
 F4, `filesystem.read`
-    - ${XDG_RUNTIME_DIR}/  # `hmz.machine()` and `hmz.location_environment()`: whether it is a directory of this user's
-    - ${XDG_RUNTIME_DIR}/hmz/  # `hmz.machine()`: whether the machine directory is a directory of this user's that nobody else can write
-    - ${TMPDIR}/hmz-{uid}/  # the same, where XDG_RUNTIME_DIR names no directory of this user's
-    - "{arg:at}/"  # `hmz.scratch(at)`: whether it is there already
 F4, `filesystem`
-  create:
-    - ${XDG_RUNTIME_DIR}/hmz/  # `hmz.machine()`, of mode 0700, where it is not there
-    - ${TMPDIR}/hmz-{uid}/  # the same, where XDG_RUNTIME_DIR names no directory of this user's
-    - ${TMPDIR}/hmz.*/  # `hmz.scratch()`, of mode 0700, which its caller removes
-    - "{arg:at}/"  # `hmz.scratch(at)`: `at`, of mode 0700, where it is not there
-    - "{arg:at:ancestor}/"  # each directory missing above it, of the default mode, as mkdir -p makes them
-    - "{arg:at}/hmz.*/"  # `hmz.scratch(at)`, of mode 0700, in `at`
+  create: []
-  tmpdir: true  # `hmz.scratch()`, and `hmz.machine()` where XDG_RUNTIME_DIR names no directory of this user's
+  tmpdir: false
 F4, `env.read`
-    - HOME  # the base of `hmz.config()`, `hmz.data()`, `hmz.state()` and `hmz.cache()` where their variables name no absolute path, and of `hmz.former_homes()`
-    - XDG_CONFIG_HOME  # `hmz.config()`; and `hmz.location_environment()`, as the rest of these
-    - XDG_DATA_HOME  # `hmz.data()`
-    - XDG_STATE_HOME  # `hmz.state()`
-    - XDG_CACHE_HOME  # `hmz.cache()`
-    - XDG_RUNTIME_DIR  # `hmz.machine()`
-    - HUMANIZE_HOME  # `hmz.former_homes()`
-    - TMPDIR  # the temporary directory, as Python's tempfile finds it: `hmz.scratch()`, `hmz.machine()`
-    - TEMP
-    - TMP
 F4, `system`
-  random: true  # the name of a directory `hmz.scratch()` makes
+  random: false
```

## ADDED Requirements

### Requirement: REQ-FLOW-034 Refusal a flow ends by

IF a flow ends by an exception that is an `hmz.sdk.Refused`, THEN the flow worker SHALL answer `flow.run` with an error whose `data.refused` names the class of `hmz.flows` outside `BudgetExceeded` it was raised from, or is empty where there is none.

#### Scenario: A refusal that is a spent budget too
- **GIVEN** a flow raising its own `class Stop(Refused, CostExceeded)`
- **WHEN** `flow.run` is answered
- **THEN** `data.kind` is `CostExceeded` and `data.refused` is empty
- **AND** the epic ends `refused` with an empty `error`

#### Scenario: A refusal raised from a throttled harness
- **GIVEN** a flow that runs `raise Refused("try again later") from HarnessThrottled("busy")`
- **WHEN** `flow.run` is answered
- **THEN** `data.kind` is `Raised` and `data.refused` is `HarnessThrottled`
- **AND** the epic ends `refused` with the `error` `HarnessThrottled`

#### Scenario: A refusal raised from a spent budget
- **GIVEN** a flow that runs `raise Refused("declined") from CostExceeded("over")`
- **WHEN** `flow.run` is answered
- **THEN** `data.refused` is empty

#### Scenario: A worker that does not say it
- **GIVEN** a flow worker that answers `flow.run` with `data` `{"kind": "CostExceeded", "own": false}`
- **WHEN** the epic ends
- **THEN** it ends `budget` with the `error` `CostExceeded`, as it did before

## MODIFIED Requirements

### Requirement: REQ-FLOW-030 End of a flow call

WHEN a flow call and every call under it have ended, the daemon SHALL close the call's sessions, release what it acquired and remove its temporary copies and scratch directories, save those a resumable epic keeps, and only then, or once 30 seconds have passed, answer the last `call.end` of them.

#### Scenario: Hook at the end
- **GIVEN** an agent with a `SESSION_END` hook and one session
- **WHEN** the call ends
- **THEN** `hook.fire` for `session_end` is answered before `call.end` is

#### Scenario: Subflow that goes on after its caller
- **GIVEN** a flow that returns while a subflow it started as a task still works in a temporary copy of the flow's
- **WHEN** the flow's `call.end` is received
- **THEN** it is answered with the copy still there, and the copy is removed as the subflow's `call.end` is received

#### Scenario: Slow release
- **GIVEN** a container that takes 50 seconds to go
- **WHEN** the call that acquired it ends
- **THEN** `call.end` is answered after 30 seconds, and the container goes 20 seconds later

#### Scenario: Handle used after the end
- **GIVEN** an environment handed to a call that has ended
- **WHEN** `env.exec` names it
- **THEN** it is answered with `data.kind` `FlowCancelled`

#### Scenario: Subflow its caller cancelled
- **GIVEN** a flow that cancels the task in which it called another
- **WHEN** the called flow ends by that and `call.end` is received with `ok` false and `cause` `cancelled`
- **THEN** its record says it ended `stopped`

#### Scenario: Subflow that fails after its budget ran out
- **GIVEN** a subflow that catches `CostExceeded` and then raises an error of its own
- **WHEN** `call.end` is received with `ok` false and `cause` `raised`
- **THEN** its record says it ended `failed`
