# What the host of an env driver does that the contract does not say

Nothing here is in force. Each proposal can be taken or refused by itself, and they are in the
order of their weight. Code is named by its path under `packages`.

## Compatibility

- **Level:** `non-breaking`
- **Migration:** None. No message changes its form.

## Proposals

### E1 A sandbox that will not go when its opening is given up

- **What:** Where a platform refuses to take a half opened sandbox down, the driver answers that the opening was given up, names the sandbox in its log, and goes on trying to remove it.
- **Where:** `hmz-coganchor/src/hmz/coganchor/machines/asking.py:150-187` and `hmz-drivers/src/hmz/drivers/envdriving/keeping.py:86`. REQ-ENVDRV-012 promises today that no such sandbox runs once the call is answered, which nobody can keep where Docker or Slurm does not answer.
- **Python daemon:** It gave up on such a sandbox, and the next run swept it.
- **If refused:** Either the user's cancel hangs for as long as the platform does, or the driver breaks its contract without a word.
- **Advice:** Take it.

### E2 Programs that ask a platform something are killed when nobody waits

- **What:** A `docker`, `squeue`, `sinfo` or `container` command that is out of time or no longer wanted is killed, with what it started.
- **Where:** `hmz-coganchor/src/hmz/coganchor/machines/asking.py:125-147`, and `:97-109,176-187` for the commands that make or remove a machine, killed only when out of time.
- **Python daemon:** Those out of time, yes, undeclared.
- **If refused:** Asking a Docker that hangs leaves one more process each time, and a call given up waits for it.
- **Advice:** Take it.

### E3 `uv` is killed when an install is given up

- **What:** Installing what a driver depends on is ended when it is cancelled, takes over 900 seconds, or its driver process ends.
- **Where:** `hmz-drivers/src/hmz/drivers/envdriving/sites.py:155-162,203-211`.
- **Python daemon:** Those out of time, yes, undeclared.
- **If refused:** An install that was cancelled goes on downloading with nobody to use it.
- **Advice:** Take it.

### E4 What the schema says of setup

- **What:** `[exec].setup` runs in the copy that is installed, before it is moved into place, and what it leaves has to be movable. It belongs to D1 of the daemon's proposals.
- **Where:** `hmz-daemon/src/catalog/installing.rs:246-274`; `schemas/env-driver.schema.json`.
- **Python daemon:** No. Format 1 is new.
- **If refused:** Authors learn it only from the refusal of an install.
- **Advice:** Take it with D1.

### E5 Python keeps what it compiled of Humanize's own code

- **What:** The host of an env driver may leave `__pycache__` beside Humanize's own Python packages, as Python does unless it is told not to. It writes none beside a driver installed from elsewhere, and none at all where the directory is not its user's to write.
- **Where:** `hmz-drivers/src/hmz/drivers/__main__.py:126`, which tells Python to write none, and would do so only once Humanize's own are imported.
- **Python daemon:** Yes, undeclared. It was a Python program and left Python's default alone.
- **If refused:** Every process of a built-in driver compiles the same modules again, so the first machine of a run is opened that much later wherever the installer compiled nothing, as `uv` does not by default. Nothing else changes.
- **Advice:** Take it.

## Inbound Contract Diff

E4, `schemas/env-driver.schema.json`, `exec.setup`:

```diff
-"description": "Optional one-time install/build command executed during `hmz driver env install`."
+"description": "Optional one-time install/build command executed during `hmz driver env install`, in the copy to be installed, which is moved into place after it: nothing it leaves may name the directory it ran in or be a symbolic link."
```

## Outbound Effects Diff

`filesystem`, where `{python:hmz}` is each directory Humanize's own Python packages are imported from:

```diff
 E5, write and create
+    - "{python:hmz}/**/__pycache__/**"  # what Python compiled of a module of Humanize's own, for the next process; never of a driver's from elsewhere
```

`subprocess.ipc`:

```diff
 E3
+    - signal://SIGKILL  # to the process group of the uv that driver.prepare started: given up, over 900 s, or, on Linux, by the kernel as the driver process ends
 E2
+    - signal://SIGKILL  # to the process group of a docker, squeue, sinfo or container command that asks a platform something: given up, or out of its time
+    - signal://SIGKILL  # to a docker, sbatch, scancel or container command that makes or removes a machine: out of its time
```

## MODIFIED Requirements

### Requirement: REQ-ENVDRV-012 Cancelled calls

WHEN `rpc.cancel` names a call not yet answered, the driver SHALL stop its work and answer that id once, with error -32800 or, where the work was done already, with its result.

#### Scenario: Cancelling an open
- **GIVEN** an `env.open` still bringing a sandbox up, on a platform that takes one down when asked
- **WHEN** `rpc.cancel` names its id
- **THEN** it is answered once, with error -32800
- **AND** no sandbox of that request name is running once it is answered

#### Scenario: Cancelling an open on a platform that does not remove
- **GIVEN** an `env.open` still bringing a sandbox up, on a platform that refuses to remove it
- **WHEN** `rpc.cancel` names its id
- **THEN** it is answered once, with error -32800, and the driver's standard error names the sandbox that may still run
- **AND** the driver asks for its removal again until it is down or the driver process ends

#### Scenario: Driver that does not stop
- **GIVEN** a format 0 driver whose `open` ignores its cancellation and answers a managed sandbox
- **WHEN** `rpc.cancel` names that `env.open`
- **THEN** the driver host closes the sandbox and then answers error -32800, never the sandbox

#### Scenario: Cancelling what is already answered
- **GIVEN** a call that was answered
- **WHEN** `rpc.cancel` names its id
- **THEN** the driver sends nothing and serves the next call
