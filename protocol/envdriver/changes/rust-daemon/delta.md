# Lines the env driver's contract lacks

Nothing here is in force, and nothing of it has been asked before. Each proposal can be taken or
refused by itself. The numbers go on from those of the proposals approved
at b7c5f4158. Code is named by its path under `packages`; "the Python daemon" is the one this
daemon replaces, at 3c92922b0.

## Compatibility

- **Level:** `non-breaking`
- **Migration:** None. No message changes its form.

## Proposals

### E6 Lines the manifest lacks

- **What:** The manifest names the docker driver alone for what Humanize's own swarm, slurm and apple-container drivers do as well: ask the coganchor controller about the machine they brought up, and keep a directory of their own for it under the temporary directory.
- **Where:** `hmz-coganchor/src/hmz/coganchor/machines/swarm.py:445,526`, `slurm.py:329,398`, `apple_container.py:376,394,431`. The controller's record and log are read by `hmz-coganchor/src/hmz/coganchor/controller.py`; `DOCKER_HOST` by `transport.py:198`, to learn whether docker's own daemon is on this machine.
- **Python daemon:** The same code, undeclared.
- **If refused:** The manifest says less than is done, and whoever fences by it cannot use these three.
- **Advice:** Take it. Nothing changes in what is done.

### E7 Words that contradict what is approved

- **What:** `env.open` answers `Cancelled` "once the machine is down", while REQ-ENVDRV-012 has it answered on a platform that refuses to remove the machine as well; and that requirement lets any call answer its result after a cancel, while `env.open` says it answers no sandbox then.
- **Where:** `openrpc.json`, `env.open`.
- **Python daemon:** Not to be compared.
- **If refused:** Nothing breaks; the documents contradict each other or the code.
- **Advice:** Take it.

## Inbound Contract Diff

E7, `openrpc.json`, `env.open`:

```diff
-"description": "Idempotent by request.name within one process. Runs as long as the platform takes, a job queue included, and reports lines by env.progress until it answers. Once it has read a cancel it answers no sandbox, but Cancelled once the machine is down, one the driver brings up regardless being closed; the same request.name may be asked for again after that answer."
+"description": "Idempotent by request.name within one process. Runs as long as the platform takes, a job queue included, and reports lines by env.progress until it answers. Once it has read a cancel it answers no sandbox, but Cancelled once the machine is down or its platform has refused to remove it, one the driver brings up regardless being closed; the same request.name may be asked for again after that answer."
```

## Outbound Effects Diff

`filesystem`, E6. In each line below, the drivers named are added to the docker driver the line names today:

```diff
 read
-    - ${XDG_CONFIG_HOME}/hmz/settings.toml  # used by hmz's built-in ssh driver: ssh_reuse, whether check's ssh shares a connection; used by hmz's built-in swarm driver: the saved ssh runtimes a manager or a node is reached by; used by hmz's built-in docker driver: the ssh runtime an ssh:<name> endpoint names, and the setting coganchor
+    - ${XDG_CONFIG_HOME}/hmz/settings.toml  # used by hmz's built-in ssh driver: ssh_reuse, whether check's ssh shares a connection; used by hmz's built-in swarm driver: the saved ssh runtimes a manager or a node is reached by; used by hmz's built-in docker driver: the ssh runtime an ssh:<name> endpoint names; used by the docker, swarm, slurm and apple-container drivers: the setting coganchor
-    - bin/*/coganchor  # used by hmz's built-in docker driver: the build shipped into a container, beside the package hmz.coganchor
+    - bin/*/coganchor  # used by hmz's built-in docker, swarm, slurm and apple-container drivers: the build shipped to a machine, beside the package hmz.coganchor
+    - ${XDG_RUNTIME_DIR}/hmz/**  # used by the same four: the record and the log of the coganchor controller
+    - ${TMPDIR}/hmz-{uid}/**
 write and create
-    - ${TMPDIR}/hmz.*/**  # used by hmz's built-in docker driver: a container's private mirror and the --cidfile docker writes
-    - ${TMPDIR}/hmz.*/**  # used by hmz's built-in docker driver: a container's private mirror and the --cidfile docker writes; used by hmz's built-in slurm driver: the directory a job's anchor keeps its mirror in
+    - ${TMPDIR}/hmz.*/**  # used by hmz's built-in docker and apple-container drivers: a container's private mirror and the --cidfile docker or container writes; used by hmz's built-in swarm and slurm drivers: the mirror of a service or a job
-    - ${XDG_RUNTIME_DIR}/hmz/**  # used by hmz's built-in docker driver: the coganchor controller it asks a new container of, started where none runs
+    - ${XDG_RUNTIME_DIR}/hmz/**  # used by hmz's built-in docker, swarm, slurm and apple-container drivers: the coganchor controller each asks a new machine of, started where none runs
 delete
-    - ${TMPDIR}/hmz.*/**  # used by hmz's built-in docker driver: a container's private mirror, with the container; used by hmz's built-in slurm driver: that directory, as its job is cancelled
+    - ${TMPDIR}/hmz.*/**  # used by hmz's built-in docker, swarm, slurm and apple-container drivers: that directory, with its machine
 tmpdir
-  tmpdir: true  # used by hmz's built-in swarm driver: ${TMPDIR}/hmz.* per service, made and removed with it; used by hmz's built-in docker driver: a container's private mirror, hmz.* in it
+  tmpdir: true  # used by hmz's built-in docker, swarm, slurm and apple-container drivers: ${TMPDIR}/hmz.* for each machine, made and removed with it
```

`env.read`:

```diff
 E6
+    - DOCKER_HOST  # used by hmz's built-in docker and swarm drivers: whether docker's own daemon is on this machine
```

`subprocess.exec`:

```diff
 E6
-    - coganchor  # used by hmz's built-in docker driver: the controller, started where none runs, which checks a container it brought up
+    - coganchor  # used by hmz's built-in docker, swarm, slurm and apple-container drivers: the controller, started where none runs, which checks a machine it brought up
```

`subprocess.ipc`:

```diff
 E6
-    - unix://${XDG_RUNTIME_DIR}/hmz/coganchor.sock  # used by hmz's built-in docker driver: the coganchor controller, asked to reach a new container
+    - unix://${XDG_RUNTIME_DIR}/hmz/coganchor.sock  # used by hmz's built-in docker, swarm, slurm and apple-container drivers: the coganchor controller, asked to reach a new machine
+    - unix://${TMPDIR}/hmz-{uid}/coganchor.sock  # the same, where XDG_RUNTIME_DIR is not set
```

## MODIFIED Requirements

E7:

### Requirement: REQ-ENVDRV-012 Cancelled calls

WHEN `rpc.cancel` names a call not yet answered, the driver SHALL stop its work and answer that id once, with error -32800 or, where the work of any call but `env.open` was done already, with its result.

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
