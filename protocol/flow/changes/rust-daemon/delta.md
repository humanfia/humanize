# Words of the flow protocol that contradict the code or what is approved

Nothing here is in force, and nothing of it has been asked before. Each proposal can be taken or
refused by itself; F6 is for the user to choose. The numbers go on from those of the proposals approved
at b7c5f4158. Code is named by its path under `packages`; "the Python daemon" is the one this
daemon replaces, at 3c92922b0.

## Compatibility

- **Level:** `non-breaking`
- **Migration:** None. No message changes its form.

## Proposals

### F5 Words that contradict what is approved

- **What:** `ErrorData` says that every field after `kind` belongs to that kind, while `refused` stands beside any kind, and `returncode` may be that of the exception `refused` names; and `[exec].setup` of a flow does not say, as that of a driver does, that it runs in a copy that is moved afterwards.
- **Where:** `openrpc.json`, `ErrorData`; `schemas/flow.schema.json`, `exec.setup`.
- **Python daemon:** Not to be compared.
- **If refused:** Nothing breaks; the documents contradict each other or the code.
- **Advice:** Take it.

### F6 A fenced session where the machine cannot fence

- **What:** With `harness_env=None`, a session held to a permission is refused with `HarnessSandboxed` where the runtime of its env says that its machines cannot fence. REQ-FLOW-004 and `Agent.run` in the stubs of `hmz.flows` have its harness run on this machine instead.
- **Where:** `hmz-drivers/src/hmz/drivers/harnessdriving/landing.py:78-80`. Everything else REQ-FLOW-004 names still goes to this machine: a CLI that is not installed there, a hook that needs it here, and a fence that is found not to hold there though the runtime does not say so. `protocol/daemon/openrpc.json`, `epic.start`, already says that such a session is refused, so two documents contradict each other.
- **Python daemon:** The same: it refused, with the same words.
- **To choose:** With the harness on this machine, the commands of the agent still run on the other one, and nothing there holds them to the permission. So either such a session is refused, or it runs with less protection than the flow asked for.
- **How often:** The permission nobody changed, writing in the working directory alone, is a limit too, so on such a machine an agent with full access alone runs. No driver that comes with Humanize says of its machines that they cannot fence; only one from elsewhere may.
- **If refused:** The code is changed to run it: an agent limited to, say, reading can then write whatever its user can on such a machine, and nobody is told.
- **Advice:** Take it: correct the sentence. Refusing is the safe way. Whoever wants the session to run there declares a role without limits.

## Inbound Contract Diff

`openrpc.json`, `ErrorData`:

```diff
-"description": "data of every error. The fields after kind are the class's own: one is there where the kind has it and the exception holds a value of the type stated."
+"description": "data of every error. The fields after kind are the class's own, but for refused, which stands beside any kind, and for the returncode of the exception it names: one is there where the kind has it and the exception holds a value of the type stated."
```

`schemas/flow.schema.json`, `exec.setup`:

```diff
-"description": "A command run once in the flow's directory when it is installed."
+"description": "A command run once in the flow's directory when it is installed, in the copy to be installed, which is moved into place after it: nothing it leaves may name the directory it ran in."
```

F6, `sdk/hmz/flows/__init__.pyi`, `Agent.run`:

```diff
-        when the harness CLI is installed and fenceable and hook-compatible there, else
-        falls back to the default local harness env); `harness_env=work_env` forces
+        when the harness CLI is installed and fenceable and hook-compatible there, else
+        falls back to the default local harness env; a session held to a permission is
+        refused with `HarnessSandboxed` where the runtime of `work_env` says that its
+        machines cannot fence); `harness_env=work_env` forces
```

D19 of the daemon's proposals, to be taken with it, the same file, `Agent`:

```diff
-    or a git URL (holding `#` or `://`): `<url>#<skill>` selects one skill of the
-    repository's `skills/`, `<url>` all of them; the flow's own skill wins a name
-    clash. Skills are resolved before the role's first turn, missing ones raising
+    or a git URL (holding `#` or `://`): `<url>#<skill>` selects one skill of the
+    repository's `skills/`, `<url>` all of them; the flow's own skill wins a name
+    clash. The repository is one reached over `https` or `ssh`, `<user>@<host>:<path>`
+    included, or a path or `file` URL on the daemon's machine; a flow that names one by
+    any other scheme is refused as it is installed or started. Skills are resolved
+    before the role's first turn, missing ones raising
```

## Outbound Effects Diff

None.

## MODIFIED Requirements

F6:

### Requirement: REQ-FLOW-004 Automatic harness placement when harness_env is None

WHEN `Agent.run` is called with `harness_env=None`, the flow engine SHALL run the harness in the target `work_env` if the harness CLI is installed and fenceable and hook-compatible there, or fall back to the default local harness env otherwise, refusing with `HarnessSandboxed` a session held to a permission in a `work_env` whose runtime says its machines cannot fence.

#### Scenario: Auto selects target work_env when eligible
- **GIVEN** a target `work_env` where the agent's harness CLI is installed and satisfies the session's fencing and hook requirements
- **WHEN** the flow calls `agent.run(prompt, session=session, env=work_env, harness_env=None)`
- **THEN** the harness executes in `work_env`

#### Scenario: Auto falls back to default local harness env when target is ineligible
- **GIVEN** a target `work_env` whose runtime does not say that its machines cannot fence, and where the harness CLI is missing, unfenceable for the session permission, or incompatible with a hung hook
- **WHEN** the flow calls `agent.run(prompt, session=session, env=work_env, harness_env=None)`
- **THEN** the harness executes in the default local harness env instead of `work_env`

#### Scenario: A runtime that says its machines cannot fence
- **GIVEN** a target `work_env` for whose runtime `env.unfenced` answers `true`, and a session of the default permission
- **WHEN** the flow calls `agent.run(prompt, session=session, env=work_env, harness_env=None)`
- **THEN** the turn raises `HarnessSandboxed` with a message that names the runtime and the agent, and no harness is started

F5:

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

#### Scenario: A refusal raised from a command that failed
- **GIVEN** a flow that runs `raise Refused("no tests") from failed`, `failed` being the `EnvCommandFailed` of a command that exited with 3
- **WHEN** `flow.run` is answered
- **THEN** `data.refused` is `EnvCommandFailed` and `data.returncode` is `3`
