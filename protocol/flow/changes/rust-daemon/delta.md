# Words of the flow protocol that contradict the code or what is approved

Nothing here is in force, and nothing of it has been asked before. Each proposal can be taken or
refused by itself; F6 and F7 are for the user to choose. The numbers go on from those of the proposals approved
at b7c5f4158. Code is named by its path under `packages`; "the Python daemon" is the one this
daemon replaces, at 3c92922b0.

## Compatibility

- **Level:** `non-breaking`
- **Migration:** None. No message changes its form, and F7 lets `load` answer where it raised.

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

### F7 `load` in a script that no worker runs

- **What:** A plain Python script could load a flow and start it: `Hmz().run(hmz.flows.load("goal"), ...)`. Since 1465e75b9 the head of `sdk/hmz/flows/__init__.pyi` says that every ref but `:KEY` can be loaded only in a flow worker, and that `load` raises `RuntimeError` elsewhere. With this proposal `load` answers there too: a `Flow` that holds its ref.
- **Where:** `hmz-flowrt/src/hmz/flows/_internal/loading.py`, `load`, which has the daemon find every such ref (a `git+` one once it is used), and `hmz-sdk-python/src/hmz/sdk/running.py:338-389`, `_located_flow`. The code raises `FlowRuntimeError`, which is no `RuntimeError`, for these and for a driver asked for in a script: it is brought to the contract, whatever is chosen here. `docs/reference/sdk.md` still says that `Hmz.run` takes what `load` returns, and a test of it that was ported fails (`test_a_flow_object_runs_as_its_path`).
- **Python daemon:** It worked. `load` found and imported the flow in the script's own process, and `Hmz.run` sent the path it was imported from. A `git+` ref could be loaded there, but `Hmz.run` refused it as no flow.
- **Was the user told:** No. The clause stood in the stub that lay beside the proposal for this unit approved before 1465e75b9. That proposal said of the stub "Docstrings only: where the engine lives, and which formats `load` takes", and neither it nor the message that asked for approval said that a script loses anything.
- **What works then:** `Hmz.run` and `Hmz.runner` take the `Flow` and send its ref, which the daemon finds as it finds one given as text. What the flow declares (`description`, `expected_agents`, `expected_envs`, `expected_params` and the rest) can be read where the flow's files are on this machine and can be imported by the script's Python; it is imported at the first of these. That holds for a directory, a project's flow, one of the user's own and an installed one.
- **What does not:** Calling the flow, which needs a run, raises `FlowRuntimeError` as it does today. What a `git+` ref or an archive declares cannot be read in a script, as the daemon fetches the one and unpacks the other: that raises `RuntimeError`. The Python daemon's `load` did both by itself.
- **What differs from before:** A ref that names nothing is refused by `Hmz.run`, or when what it declares is read, and no longer by `load` itself. A name is looked up in the workspace of the `Hmz` that runs it, not in the script's working directory.
- **A flow that lies with another daemon:** `Hmz.run` starts epics on this machine's daemon alone, as before. Of a flow that is only on another daemon's machine nothing can be read here, and `Hmz.run` is refused as it finds no such flow. Where this machine has a flow of the same name, it is that one which is read and run.
- **If refused:** Existing scripts that hand a loaded flow to `Hmz.run` stop with an error and must give the ref as text, `Hmz().run("goal", ...)`; those that read `expected_params` from it must ask `Hmz().flows.declared("goal")`, which answers a JSON Schema and no model to make params of.
- **Advice:** Take it: scripts that worked must go on working.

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

F7, the same file, the docstring of the module:

```diff
-ships. What that engine must ask hmz's daemon -- a harness that is not one of hmz's own, an env
-driver, and every ref of `load` but `:KEY` -- it can ask only in a flow worker, a process hmz
-started to run a flow; elsewhere they raise `RuntimeError` saying so. A harness the daemon knows
-no driver of is still a `KeyError`.
+ships. What that engine must ask hmz's daemon -- a harness that is not one of hmz's own, and an
+env driver -- it can ask only in a flow worker, a process hmz started to run a flow; elsewhere
+they raise `RuntimeError` saying so. `load` answers elsewhere too, as it says. A harness the
+daemon knows no driver of is still a `KeyError`.
```

F7, the same file, `load`:

```diff
-    function decorated with `flow`; the `ref` of a flow so loaded is `id:KEY`.
+    function decorated with `flow`; the `ref` of a flow so loaded is `id:KEY`.
+
+    Outside a flow worker, a ref other than `:KEY` is answered with a `Flow` that holds it,
+    a path made absolute, and nothing is looked for: `hmz.sdk.Hmz.run` takes it, and has
+    the daemon find the flow. Reading what it declares finds it on this machine, with the
+    working directory as the project, and imports it here, once. That raises what is
+    listed below but for `FlowRefError`, and `RuntimeError` for a `git+` ref and an
+    archive, which only the daemon fetches and unpacks. Awaiting it raises as any flow
+    does outside every epic.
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

F7, header comments:

```diff
+# What is marked `script` is done by no worker, but by a program of the user's that asks what a
+# flow it loaded declares; {workspace} is then its working directory, and {flowverse:url} the
+# directory a ref to a flowverse names by its path.
```

F7, `filesystem.read`:

```diff
+    - "{workspace}/.hmz/flows/**"  # script: the project's flows
+    - ${XDG_DATA_HOME}/hmz/flows/**  # script: the user's own flows, and refs to flowverses
+    - ${XDG_DATA_HOME}/hmz/flowverses/**  # script: installed flows
+    - "{flowverse:url}/**"  # script: a flowverse read in place
```

F7, `env.read`:

```diff
+    - XDG_DATA_HOME  # script: where those are
+    - HOME  # the same, and for a path that begins with `~`
```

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

## ADDED Requirements

F7:

### Requirement: REQ-FLOW-035 Loading a flow in a script

WHEN code that no flow worker runs calls `load` with a ref other than `:KEY`, the `hmz.flows` package SHALL answer a `Flow` that holds that ref, a path made absolute, without asking a daemon or looking for the flow.

#### Scenario: A loaded flow is run
- **GIVEN** a script in a workspace whose `.hmz/flows/goal` is a flow of one entry point
- **WHEN** it runs `Hmz().run(load("@local/goal"), "win", agents={"worker": spec}, budget={"cost": 1})`
- **THEN** the daemon starts the epic that `Hmz().run("@local/goal", ...)` starts

#### Scenario: A relative path
- **GIVEN** a script that loads `./flows/goal` and then changes its working directory
- **WHEN** it hands the flow to `Hmz.run`
- **THEN** the flow run is the one at `flows/goal` below the directory it was loaded in

#### Scenario: A ref that is none
- **GIVEN** a script
- **WHEN** it calls `load("@local/")`
- **THEN** `load` raises `FlowRefError`

#### Scenario: A flow called with no run
- **GIVEN** a script that loaded `@local/goal`
- **WHEN** it awaits the flow
- **THEN** `FlowRuntimeError` is raised and no agent is started

### Requirement: REQ-FLOW-036 What a flow loaded in a script declares

WHEN a script reads what a flow it loaded declares, the `hmz.flows` package SHALL import the flow from the files of this machine that the ref names and answer from it.

#### Scenario: Params of an installed flow
- **GIVEN** a script that loaded a flow installed on this machine
- **WHEN** it reads `expected_params`
- **THEN** it gets the `FlowParams` class the flow declares

#### Scenario: Nothing of that name
- **GIVEN** a script that loaded `@local/none`, which is not there
- **WHEN** it reads `expected_params`
- **THEN** `FlowNotFound` is raised

#### Scenario: A flow of a repository
- **GIVEN** a script that loaded `git+https://example.com/flows#check`
- **WHEN** it reads `expected_params`
- **THEN** `RuntimeError` is raised, saying that only the daemon fetches it, and nothing is fetched
