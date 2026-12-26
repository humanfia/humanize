# What the Rust daemon does that the contract still does not say

Nothing here is in force, and nothing of it has been asked before. Each proposal can be taken or
refused by itself; D23 is for the user to choose. The numbers go on from those of the proposals approved
at b7c5f4158. Code is named by its path under `packages`; "the Python daemon" is the one this
daemon replaces, at 3c92922b0.

## Compatibility

- **Level:** `additive`
- **Migration:** None for a client but D19's: a skill a flow names by `http://` or `git://` is to be named by `https://` or `ssh://` before that flow is installed again or, where it is not installed but lies in a project's `.hmz/flows/` or among the user's own, before it is started. `info.version` stays 4.16.0: the last release has 4.14.0, so 4.16.0 is still to be released and takes these in.

## Proposals

### D17 What a backup's git started is killed with it

- **What:** Where the `git` of a backup is out of time, or the epic's process has waited for it as long as it does, not only that `git` is killed but also what it started: a hook, Git LFS, `ssh`, a credential helper. To find those the daemon reads the table of processes.
- **Where:** `store/running.rs` and `flow/descent.rs` on the branch `unit/16c-ends`, held until this is decided. Killed are only descendants of that `git` that are in its process group or in that of the epic's process; no environment is read for it. The contract allows killing the `git` itself and reading the table already.
- **Python daemon:** It killed `git` alone.
- **If refused:** A hook or an upload that hangs runs on after the backup was given up, with nobody to end it, and each later backup may leave one more.
- **Advice:** Take it.

### D18 A runner told of a start while it is checked

- **What:** One more call on the link between the daemon and its own runner, `ready`: the daemon says which start is being checked, and the runner starts meanwhile what that start will need. It starts no epic, and a client sees nothing of it.
- **Where:** `hosts/hosted.rs` and `runner_link/mod.rs` on the branch `unit/04g-ready`, held until this is decided. `openrpc.json` lists every call of that link under `runners.hello`, and this one is not among them.
- **Python daemon:** No.
- **If refused:** An epic takes longer to start, and nothing else is lost. Measured by itself (median time of `epic.start`, debug builds, a busy machine): one start takes 2.8 s without it and 1.6 s with it (the Python daemon 1.3 s); of four at once each takes 3.9 s and 2.4 s (1.5 s); right after a `flows.check`, 2.3 s and 2.0 s (1.3 s).
- **Advice:** Take it.

### D19 Skills of a repository a flow names

- **What:** A role may name a skill, or all skills, of a repository. The daemon fetches it from any host, as the flow is installed, or, for a flow that is not installed, as an epic of it starts. It is held to what REQ-DAEMON-047 has for flows and drivers: `https`, `ssh` or `file`. `git@host:path` is `ssh`, and a path is `file`, a repository on this machine. Any other scheme is refused, `http` and `git` among them. A flow installed already keeps its skills and starts as before: they were put into it when it was installed, and nothing is fetched.
- **Where:** `hmz-daemon/src/catalog/skills/mod.rs:138-148` (installing) and `hmz-daemon/src/flow/skills.rs:174-206` (starting) hand what is written to `git clone`, whatever its scheme; `flow/skills.rs:110-117` takes the skills of an installed flow from the flow. `effects.yaml` lists `https://github.com:443/{owner}/{repo}` for skills and nothing else; `docs/builder/skills.md` promises any git URL, as the stubs of `hmz.flows` do, whose change is in `protocol/flow`'s delta. The refusal is still to be written.
- **Python daemon:** It took every scheme `git` takes, and put them into an installed flow as well.
- **If refused:** The code is to be held to what the contract allows today, skills of github.com over `https`: those on a company's own server, in a private repository reached over `ssh`, or in a repository on this machine cannot be used any more.
- **Advice:** Take it. A skill tells an agent what to do and may hold programs the agent runs, so it is to come as protected as a flow. A flow that names a skill by `http://` or `git://` can then not be installed, or brought to a new version, until its author changes the URL; and one that is not installed, but lies in a project's `.hmz/flows/` or among the user's own flows, no longer starts until then.

### D20 Proxy variables in small letters

- **What:** The daemon goes by `http_proxy`, `https_proxy`, `all_proxy` and `no_proxy` as it does by the same names in capitals: for `git`, for the price list and for the news of releases. It belongs to N3 of the connector's proposals.
- **Where:** `hmz-daemon/src/catalog/git.rs:25-35` hands `git` only the variables it lists, and the small names are not among them: they are still to be added. `hmz-daemon/src/catalogue/source.rs:55-60`, which reads prices and releases, takes them already.
- **Python daemon:** Yes, in either spelling, for `git`, prices and releases.
- **If refused:** Where only the small names are set, as many systems do, flows and drivers cannot be fetched and backups cannot be sent behind a proxy. What reads prices and releases is changed to take the names in capitals alone, and new ones are not seen.
- **Advice:** Take it, together with N3.

### D21 A certificate only `git` is told of

- **What:** `git` is handed `GIT_SSL_CAINFO`, the file of certificates it is to trust.
- **Where:** `hmz-daemon/src/catalog/git.rs:25-35` leaves it out. The line is still to be written.
- **Python daemon:** Yes: it handed `git` its whole environment.
- **If refused:** Whoever named the certificate of a company by this variable alone can fetch no flow or driver over `https`. Whoever set `http.sslCAInfo` in git's own configuration is not touched.
- **Advice:** Take it.

### D22 Words that contradict what is approved

- **What:** REQ-DAEMON-045 has every harness asked for its models as the daemon starts, while the setting `scan_harnesses` turns that off; the description of `epic.start` tells of `409` alone, while `400` was added; that of a runner's record says the runner alone writes it, while the daemon adds `group_killed`; and the comment beside `"{python}"` names `-Pc` alone, while one of the three is run with `-BPc`.
- **Where:** `behavior.md`; `openrpc.json`; `schemas/runner-record.schema.json`; `effects.yaml`; `hmz-daemon/src/nous/scan.rs:131`, `hmz-daemon/src/plugins/python.rs:109`.
- **Python daemon:** It had the setting too.
- **If refused:** Nothing breaks; the documents contradict each other or the code.
- **Advice:** Take it.

### D23 How a start whose machine or agent will not do is refused

- **What:** REQ-DAEMON-011, REQ-DAEMON-012 and REQ-DAEMON-013 have the daemon refuse such a start with `ResourceUnmet` or `CapabilityMissing`. Where the start itself is refused, its answer has a number and a sentence, which names the role and what is lacking, and neither of these names. Where the lack shows only once the environment is up, the start is answered, the epic ends `refused` without its flow having been called, and the `error` of that end is one of these names. Three things of the text are therefore not so:
  - The name: a start refused at once does not say it.
  - The time: a machine short of CPUs, memory or GPUs, or of what a mixin needs, is not found out as `epic.start` validates the placement. It is brought up first, a container started or a job of a cluster waited for, and then looked at. What is told at once is a wrong driver, a harness without a mixin, and a role nobody filled.
  - The place of the flow itself: with `flow_env` left out and no opted-in machine that will do, the start is not refused. The flow runs on the daemon's own machine, which is held to what it declares as any other is, once the epic brings it up.
- **Where:** `hmz-daemon/src/run/roles.rs:20,99-103,152,235-257,323-333` and `src/seam/failure.rs:115-125`, which keeps the name out of the answer; `src/flow/running.rs:177-201`; `src/flow/opening.rs:42-57,136-145`, the time; `src/run/roles.rs:125-138` and `src/flow/opening.rs:81-87`, the place. `openrpc.json` has no field for the name in the answer of `epic.start`.
- **Python daemon:** The same: a number and a sentence, a machine looked at once it was up, and a flow on the daemon's own machine, the only place it ran flows.
- **To choose:** Only whether the name is added. For a person the sentence says it all, such as `goal: 'worker' needs GoalCommandAgentMixin, which codex does not support`. A program that wants to tell the two apart in a refused start cannot, but by reading the sentence.
- **If refused:** The answer gets a field with the name, in the code and in `openrpc.json`: a small change that breaks no client. The time and the place are to be corrected in the three requirements all the same.
- **Advice:** Take it: correct the three requirements. The field can be added the day a program needs it.

### D24 The sign-in `git` already has

- **What:** `git` is handed the variables by which it, and the helpers its user set up for it, find a sign-in that was saved: where the desktop's keyring answers, where `gh`, `gpg` and `pass` keep theirs, a program to ask, a token of GitHub's, and settings of git's own given by variables. That holds for every repository the user named: backups, flows, drivers and flowverses. A backup's commits also bear the name the user gave by `GIT_AUTHOR_*` and `GIT_COMMITTER_*`.
- **For a skill a flow names:** Less, as the flow's author chose that repository and not the user. It gets what leads a helper to a sign-in kept for that host, and GitHub's tokens only where the repository is GitHub's. It does not get what answers whatever host asks: a program to ask (`GIT_ASKPASS`, `SSH_ASKPASS`), a token for any server other than github.com (`GH_ENTERPRISE_TOKEN`), settings given by `GIT_CONFIG_COUNT`, which may hold a header with a password. A program to ask that git's configuration names (`core.askPass`) is put out of use for it as well, by `-c core.askPass=`. What else that configuration says still counts: a credential helper, and one set up for every host answers for every host; and a header set for every host (`http.extraHeader`).
- **Where:** `hmz-daemon/src/catalog/git.rs:25-35`, the closed list, has none of them. Flows, drivers and flowverses are fetched by it already. `hmz-daemon/src/store/running.rs` still hands a backup's `git` everything, against what is approved; the branch `unit/16e-git` mends that, and waits for this proposal. The code of the proposal is still to be written.
- **Python daemon:** It handed `git` its whole environment, for skills too.
- **What is not in it:** `GIT_CONFIG_KEY_<n>` and `GIT_CONFIG_VALUE_<n>` are as many as `GIT_CONFIG_COUNT` says, which `effects.yaml` can only have as a pattern. `GH_HOST` does nothing here: `gh` goes by the host git asks about. Left out, though the old daemon handed them over, are `GCM_*` (Git Credential Manager), `GIT_LFS_*` and `AWS_*` (CodeCommit's helper): nothing in it named them; the first two are settings that git's configuration takes as well, and the last are keys to more than a repository, for which that helper takes a profile instead.
- **If refused:** A private repository over `https` whose sign-in is in the desktop's keyring, or in a variable alone, can be reached no more: backups to it fail, and flows and drivers in it cannot be fetched, as they cannot today. Over `ssh`, or with a sign-in in a file under the home, nothing changes.
- **Advice:** Take it.

## Inbound Contract Diff

D18, `openrpc.json`, the description of `runners.hello`:

```diff
-`status`; `detach_all` answering {let_go}; the notification `close`)
+`status`; `ready` {client, said} answering {}: an `ask` whose `said` is a start saying the same may follow. The runner may admit it meanwhile, which starts no epic, records nothing and reaches no env; it is given up, with all it started, once the call is cancelled, the link closes or the host is closed. A runner that has no such method changes nothing; `detach_all` answering {let_go}; the notification `close`)
```

D22, `openrpc.json`, a sentence before one of `epic.start`:

```diff
-Refused 409 while an epic is going or starting
+Refused 400 for a `flow_env` that is no env spec. Refused 409 while an epic is going or starting
```

D22, `schemas/runner-record.schema.json`, the description:

```diff
-atomic replacement as it starts and as it ends, guarded by
+atomic replacement as it starts and as it ends, and with `group_killed` by a daemon that settles a runner that died, guarded by
```

## Outbound Effects Diff

Header comments:

```diff
 D24
+# {git:helper-socket} where a helper of git's asks: the desktop's keyring, at DBUS_SESSION_BUS_ADDRESS
+# or under ${XDG_RUNTIME_DIR}, git-credential-cache, under ${XDG_CACHE_HOME}, or gpg's agent.
 D19
+# {role:skill} the repository of a skill that a role of a flow names, by a URL or a path.
 D21
-# backup target; {tls:ca} the certificates this system trusts, or SSL_CERT_FILE and SSL_CERT_DIR name.
+# backup target; {tls:ca} the certificates this system trusts, or SSL_CERT_FILE, SSL_CERT_DIR and, for git, GIT_SSL_CAINFO name.
```

`filesystem.read`:

```diff
 D19
+    - "{role:skill}/**"  # by git: a repository on this machine a role names a skill of, cloned
 D17
-    - /proc/  # Linux: the process table, listed for what is left of a closed terminal's session or of a dead flow worker, and for a trace
+    - /proc/  # Linux: the process table, listed for what is left of a closed terminal's session or of a dead flow worker, for what the git of a backup started, where that git is killed, and for a trace
```

`network.outbound`:

```diff
 D19
-    - https://github.com:443/{owner}/{repo}  # a flow's repository, or a skill a flow names
+    - https://github.com:443/{owner}/{repo}  # a flow's repository
+    - "https://{role:skill}"  # by git: a skill a role names, cloned shallow, fetched
+    - "ssh://{role:skill}"
```

`env.read`:

```diff
 D20
+    # http_proxy, https_proxy, all_proxy and no_proxy as well, which this file has no form for: git and what reads the prices and the news of releases take the names in small letters too
 D21
+    - GIT_SSL_CAINFO  # handed to git
 D24, each handed to git for a repository the user named, as XDG_RUNTIME_DIR and XDG_CACHE_HOME are
+    - DBUS_SESSION_BUS_ADDRESS  # where the desktop's keyring answers; for a skill a flow names too, as those two and the next seven are
+    - GNUPGHOME  # by gpg and pass, under a credential helper
+    - PASSWORD_STORE_DIR
+    - GH_CONFIG_DIR  # by gh, as a credential helper
+    - GH_TOKEN  # the same; for a skill only where its repository is on github.com or below ghe.com
+    - GITHUB_TOKEN  # as GH_TOKEN
+    - GIT_CONFIG_GLOBAL  # which files git's settings are in
+    - GIT_CONFIG_SYSTEM
+    - GH_ENTERPRISE_TOKEN  # by gh, for any other host; this and the rest never for a skill
+    - GITHUB_ENTERPRISE_TOKEN
+    - GIT_ASKPASS  # a program that answers for a password
+    - SSH_ASKPASS  # the same, where GIT_ASKPASS is not set
+    - DISPLAY  # without which such a program does not start, though the desktop's wallet has the answer
+    - WAYLAND_DISPLAY
+    - XAUTHORITY
+    - GIT_CONFIG_COUNT  # how many of the next two there are
+    # dynamic env var pattern: GIT_CONFIG_KEY_{n} # a setting of git's
+    # dynamic env var pattern: GIT_CONFIG_VALUE_{n} # what it is set to
+    - GIT_AUTHOR_NAME  # whose a backup's commits are, this and the next three: for a backup alone
+    - GIT_AUTHOR_EMAIL
+    - GIT_COMMITTER_NAME
+    - GIT_COMMITTER_EMAIL
```

`subprocess.exec`:

```diff
 D22
-    - "{python}"  # `-Pm hmz.drivers`, the host of a format 0 or built-in driver; `-Pm hmz.flows.worker`, of a format 0 flow, for an epic or to ask what it declares; and `-Pc`, asking which release is installed now, and the version, implementation and platform `requires-python` and a driver's `site` go by, and to read a time in any wording dateparser reads
+    - "{python}"  # `-Pm hmz.drivers`, the host of a format 0 or built-in driver; `-Pm hmz.flows.worker`, of a format 0 flow, for an epic or to ask what it declares; and `-Pc` or `-BPc`, asking which release is installed now, and the version, implementation and platform `requires-python` and a driver's `site` go by, and to read a time in any wording dateparser reads
```

`subprocess.ipc`:

```diff
 D24
+    - "unix://{git:helper-socket}"  # by a credential helper, for git
 D17
-    - signal://SIGKILL  # to the same, not gone 20 s after that; to what is left of the group of a runner that died; to a flow worker still there 20 s after it was told to stop, and to what it started in its own group and the runner's; to a command given up in a `local` env; to every process group of the session of a terminal closed or killed; to a program out of time or given up: the login shell, git, a Python asked what it has, a harness asked its version, wslpath, nvidia-smi, systemctl, and the coganchor controller that does not come up; to the process group of a driver process that answers no valid driver.hello; of a harness driver whose turn does not stop, or that is still there 20 s after its input ended
+    - signal://SIGKILL  # to the same, not gone 20 s after that; to what is left of the group of a runner that died; to a flow worker still there 20 s after it was told to stop, and to what it started in its own group and the runner's; to a command given up in a `local` env; to every process group of the session of a terminal closed or killed; to a program out of time or given up: the login shell, git, a Python asked what it has, a harness asked its version, wslpath, nvidia-smi, systemctl, and the coganchor controller that does not come up; to the process group of a driver process that answers no valid driver.hello; of a harness driver whose turn does not stop, or that is still there 20 s after its input ended; to what the git of a backup out of time or given up started that is in its process group or in that of the epic's process
```

## ADDED Requirements

### Requirement: REQ-DAEMON-050 A backup given up leaves nothing at work

IF the `git` of a backup is out of time or given up, THEN the daemon SHALL kill it and each descendant of it that is in its process group or in that of the epic's process.

#### Scenario: A hook that never ends
- **GIVEN** a backup target whose push runs a hook that starts a program and never ends
- **WHEN** the time of that backup is over
- **THEN** the epic's record says that the backup failed, and neither the hook nor that program is running

### Requirement: REQ-DAEMON-051 Proxies named in small letters

WHERE a proxy variable is set in small letters and not in capitals, the daemon SHALL take it as it takes the one in capitals for every `git` it starts, for the price list and for the news of releases.

#### Scenario: Only the small name is set
- **GIVEN** `https_proxy` naming a proxy, and none of the names in capitals set
- **WHEN** a client calls `flowverses.fetch` for a `git+https://` flowverse
- **THEN** the connection is asked of that proxy

### Requirement: REQ-DAEMON-052 A saved sign-in of the user's for git

WHEN the daemon starts `git` for a repository the user named, be it a backup target, a flow, a driver or a flowverse, the daemon SHALL hand it every variable that `effects.yaml` lists for a sign-in of git's, as it has it itself.

#### Scenario: A sign-in in the desktop's keyring
- **GIVEN** a backup target over `https` that asks for a sign-in, and a credential helper of the user's that answers only where `DBUS_SESSION_BUS_ADDRESS` is set as the daemon has it
- **WHEN** an epic is backed up
- **THEN** its `backed` record says `ok`

#### Scenario: A program that answers for the password
- **GIVEN** a private repository over `https` with a flow, and `GIT_ASKPASS` naming a program that answers with its password
- **WHEN** a client installs that flow
- **THEN** it is installed

#### Scenario: What is no part of a sign-in
- **GIVEN** a daemon with `AWS_SECRET_ACCESS_KEY` and `OPENAI_API_KEY` in its environment
- **WHEN** it starts `git` for a backup
- **THEN** that `git` has neither

### Requirement: REQ-DAEMON-053 No sign-in for a host only a flow names

IF a role of a flow names a skill of a repository, THEN the daemon SHALL start `git` for it without `GIT_ASKPASS`, `SSH_ASKPASS`, `GH_ENTERPRISE_TOKEN`, `GITHUB_ENTERPRISE_TOKEN` and `GIT_CONFIG_COUNT`, with `core.askPass` empty, and with `GH_TOKEN` and `GITHUB_TOKEN` only where the host is `github.com` or below `ghe.com`.

#### Scenario: A server that asks for a password
- **GIVEN** `GIT_ASKPASS`, or `core.askPass` in the user's git configuration, naming a program that answers any question with a token, no credential helper, and a flow that names a skill at `https://elsewhere.example/skills`, whose server asks for a password
- **WHEN** a client installs that flow
- **THEN** it is refused, and that server got no token

#### Scenario: A private repository on GitHub
- **GIVEN** `GH_TOKEN` set, `gh` as the user's credential helper for `https://github.com`, and a flow that names a skill in a private repository there which that token may read
- **WHEN** a client installs that flow
- **THEN** it is installed with that skill

## MODIFIED Requirements

D23:

### Requirement: REQ-DAEMON-011 Layer 1 hard-requirement validation for placement

IF the binding given or selected for `flow_env`, an environment role, or an agent role fails a flow's declared driver, mixin, or resource hard requirements, THEN the daemon SHALL refuse the start with a message naming the role and what is lacking, or, where bringing the environment up is what tells it, end the epic `refused`, with the `error` `ResourceUnmet` or `CapabilityMissing`, before its flow is called.

#### Scenario: Refusing a machine that fails resource requirements
- **GIVEN** a flow whose environment role `train` declares `GPUEnvMixin` with `gpu_count = 2`, and a machine with `0` GPUs given for it
- **WHEN** the epic brings that environment up
- **THEN** the epic ends `refused` before its flow is called, with `error` `ResourceUnmet` and a message that names `train`, the `2` GPUs it needs and the `0` there are

#### Scenario: Refusing an agent missing a declared capability
- **GIVEN** a flow whose agent role `worker` declares a mixin that the harness given for it does not support
- **WHEN** a client calls `epic.start`
- **THEN** it is answered with error `409` whose message names `worker`, the mixin and the harness, and no epic is made

#### Scenario: Refusing an environment on another driver
- **GIVEN** a flow whose environment role `box` is typed as the `docker` driver's own
- **WHEN** a client calls `epic.start` with `envs: {"box": "ssh@lab/srv"}`
- **THEN** it is answered with error `409` whose message names `box`, `docker` and `ssh`, and no epic is made

#### Scenario: Refusing a machine missing a declared capability
- **GIVEN** a flow whose environment role `box` declares a mixin that the machine given for it cannot serve
- **WHEN** the epic brings that environment up
- **THEN** the epic ends `refused` before its flow is called, with `error` `CapabilityMissing` and a message that names `box` and the mixin

### Requirement: REQ-DAEMON-012 Layer 2 flow defaults and opt-in auto-selection

WHEN no explicit override is given for `flow_env` or an environment role, the daemon SHALL resolve the binding using flow soft defaults and auto-selection restricted exclusively to machines with `auto` set to `true`, and to the daemon's own machine for a `flow_env` that none of them will do for. No default fills an agent role: a start that leaves a required one unfilled is refused, naming the role.

#### Scenario: Auto-selecting an opt-in machine when role binding is omitted
- **GIVEN** a saved machine `machines.ssh.gpu-box` with `auto: true` that satisfies the flow's Layer 1 hard requirements
- **WHEN** `epic.start` omits `flow_env` or an environment role binding
- **THEN** the daemon selects an eligible opt-in machine matching the flow's soft defaults and hard requirements

#### Scenario: Excluding non-opt-in machines from auto-selection
- **GIVEN** a saved machine `machines.ssh.prod-box` with `auto: false` or omitted `auto` and no other saved machine
- **WHEN** `epic.start` omits the binding of a required environment role
- **THEN** the daemon does not select `prod-box` and answers `409` with a message that names the role

#### Scenario: No opted-in machine for the flow itself
- **GIVEN** a flow that declares what its `flow_env` needs, which the daemon's own machine has, and no saved machine with `auto: true` that will do
- **WHEN** `epic.start` omits `flow_env`
- **THEN** the flow runs on the daemon's own machine

#### Scenario: Nor the daemon's own machine
- **GIVEN** a flow whose `flow_env` declares `gpu_count = 1`, no saved machine with `auto: true`, and a daemon's own machine with `0` GPUs
- **WHEN** `epic.start` omits `flow_env`
- **THEN** the epic ends `refused` before its flow is called, with `error` `ResourceUnmet`

#### Scenario: An agent role nobody filled
- **GIVEN** a flow whose required role `coder` declares `default_agent` `claude/opus:high`
- **WHEN** `epic.start` gives no agent for `coder`
- **THEN** the daemon answers `409` naming `coder` and the flow's `claude/opus:high`, and no agent is started

### Requirement: REQ-DAEMON-013 Layer 3 explicit override precedence with Layer 1 enforcement

WHEN a caller supplies an explicit `flow_env`, `-e`, or `-a` override, the daemon SHALL give that override precedence over flow defaults and auto-selection while enforcing all Layer 1 hard requirements against the chosen binding.

#### Scenario: Explicit override selects a non-opt-in machine that satisfies Layer 1
- **GIVEN** a saved machine `machines.ssh.prod-box` with `auto: false` that satisfies all Layer 1 hard requirements
- **WHEN** `epic.start` explicitly specifies `flow_env: "ssh@prod-box/srv/work"` or `envs: {"work": "ssh@prod-box/srv/work"}`
- **THEN** the daemon selects `prod-box` despite `auto: false`

#### Scenario: Explicit override failing Layer 1 is refused without fallback
- **GIVEN** an eligible `auto: true` machine exists and the caller explicitly passes a machine lacking required resources
- **WHEN** the epic brings that machine up
- **THEN** the epic ends as REQ-DAEMON-011 says, with `error` `ResourceUnmet`, and no environment is brought up on the `auto: true` machine

D22:

### Requirement: REQ-DAEMON-045 Lists fetched as the daemon starts

WHEN the daemon has started to serve, the daemon SHALL fetch every flowverse nobody has edited and, unless `scan_harnesses` is `false`, ask every installed harness not asked before for its models, once, while it answers calls as it does otherwise.

#### Scenario: A flow has a newer version
- **GIVEN** an installed flow of a flowverse that has offered a newer version since it was last fetched
- **WHEN** the daemon starts and the flowverse can be reached
- **THEN** `flowverses.list` tells of the newer version, with no client having called `flowverses.fetch`

#### Scenario: No network
- **GIVEN** a flowverse that cannot be reached
- **WHEN** the daemon starts
- **THEN** it answers calls without waiting for the fetch
- **AND** `flowverses.list` answers what was fetched last

#### Scenario: A flowverse somebody edited
- **GIVEN** a fetched flowverse whose files a person has changed
- **WHEN** the daemon starts
- **THEN** its files are as that person left them

#### Scenario: The scan is turned off
- **GIVEN** `scan_harnesses = false` in `settings.toml`, and an installed harness nobody has asked for its models
- **WHEN** the daemon starts
- **THEN** that harness is not asked

D19:

### Requirement: REQ-DAEMON-047 Repositories over protected connections only

IF a flowverse, a flow or a driver is named by a `git+` URL, or a skill to be fetched by a URL, whose scheme is not `https`, `ssh` or `file`, THEN the daemon SHALL refuse it, naming the scheme, and start no `git`. A skill named as `<user>@<host>:<path>` is of the scheme `ssh`, and one named by a path of the scheme `file`.

#### Scenario: Plain http
- **WHEN** a client calls `envdrivers.install` with the source `git+http://example.com/driver`
- **THEN** the daemon answers `400` naming `http`, and installs nothing

#### Scenario: Over ssh with a key an agent holds
- **GIVEN** a repository that only a key held by the user's ssh agent can read
- **WHEN** a client calls `envdrivers.install` with its `git+ssh://` URL
- **THEN** the driver is installed

#### Scenario: A skill over plain http
- **GIVEN** a flow with a role that names the skill `http://example.com/skills#one`
- **WHEN** a client installs that flow, or starts an epic of it where it is not installed
- **THEN** it is refused naming `http`, and no `git` is started for it

#### Scenario: A flow installed before with such a skill
- **GIVEN** an installed flow that names the skill `http://example.com/skills#one` and holds it since it was installed
- **WHEN** a client starts an epic of it
- **THEN** the agent of that role has the skill, and no `git` is started for it

#### Scenario: A skill of a repository on this machine
- **GIVEN** a role that names the skill `/srv/skills#one`, `/srv/skills` being a repository that holds `skills/one`
- **WHEN** an epic of that flow starts
- **THEN** the agent of that role has the skill

#### Scenario: A skill of a private repository
- **GIVEN** a role that names a skill by an `ssh://` URL or as `git@<host>:<path>#<skill>`, of a repository that only a key held by the user's ssh agent can read
- **WHEN** an epic of that flow starts
- **THEN** the agent of that role has the skill
