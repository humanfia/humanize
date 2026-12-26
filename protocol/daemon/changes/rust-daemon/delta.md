# What the Rust daemon does that the contract does not say

Nothing here is in force. Each proposal can be taken or refused by itself, and they are in the
order of their weight: what a user notices or what touches security comes first. D14 to D18 were
found later and stand last, D14 and D15 being for the user to choose. Code is named by
its path under `packages/hmz-daemon/src` unless another package is named; "the Python daemon" is
the one this daemon replaces, at 3c92922b0.

## Compatibility

- **Level:** `additive`
- **Migration:** None for a client. A flow or a driver named by `git+http://` or `git+git://` is to be named by `git+https://` or `git+ssh://` (D2): the contract never listed the first two, though both daemons took them.

## Proposals

### D1 A package runs its setup command as it is installed

- **What:** Installing or updating a format 1 flow or driver runs the command its author wrote in `[exec].setup`, as the user, for up to 900 seconds.
- **Where:** `catalog/installing.rs:246-274`, its environment at `:30-44`. The schemas of all three kinds of package have the field; `effects.yaml` lists `[exec].command` alone.
- **Python daemon:** No. Format 1 is new.
- **If refused:** A format 1 package that has to be built, or that needs a dependency of its own, cannot be installed.
- **Advice:** Take it. The command runs in the copy, before the rename of REQ-DAEMON-042, and is told no secret, no proxy and nothing of Humanize's own.
- **To choose:** A driver package may hold no symbolic link (REQ-DAEMON-042), and what setup leaves is held to that. A setup that makes a plain Python virtual environment is therefore refused for a driver, though not for a flow. The proposal keeps it so. The other way is to allow links that stay within the package, which weakens a rule made for safety.

### D2 Repositories reached over ssh, through an ssh agent or a proxy

- **What:** `git` is asked for flowverses, flows and drivers over ssh too, with the key a user's ssh agent holds, and through the proxy the user's environment names.
- **Where:** The schemes are at `catalog/source.rs:20` and `flow_names/refs.rs:165`, and `effects.yaml` lists only `git+https`. `catalog/git.rs:22-41` hides the agent and the proxies from git, so flowverses and installs that need one fail today; `flow_names/fetching.rs:150`, `flow/skills.rs:206` and `backup/git.rs:183` pass the whole environment on, undeclared.
- **Python daemon:** Yes, all of it.
- **If refused:** Whoever keeps private flows behind ssh, or works behind a proxy, can no longer install or update them, and the three places above have to be narrowed as well.
- **Advice:** Take it for `https` and `ssh`. Leave out `git+http://` and `git+git://`, which both daemons take: nothing protects them on the way, and what is fetched is code that is then run. The code is to refuse them (REQ-DAEMON-047).

### D3 The user's own git helpers, git hooks and Git LFS

- **What:** The user's git configuration has `git` start programs of its own: a credential helper, a filter such as `git-lfs`, and, for a backup, the user's hooks, by which Git LFS sends its files.
- **Where:** `backup/git.rs:128-141` runs the hooks for all but a commit; `:156-180` keeps git from any hook held inside the tree that is backed up.
- **Python daemon:** Yes, and also hooks out of the backed up tree, which this daemon no longer runs.
- **If refused:** A backup to a repository that uses Git LFS says it worked while the large files never left the machine; without credential helpers, private `https` repositories cannot be reached.
- **Advice:** Take it.

### D4 Behind a proxy or a company's own certificates

- **What:** The price list and the news of releases are read through the proxy the user's environment names, and every https connection trusts the certificates this system trusts, or `SSL_CERT_FILE` and `SSL_CERT_DIR` name.
- **Where:** Certificates: `Cargo.toml:39` (`rustls-tls-native-roots`), undeclared here though the cli, tui, web and connector declare theirs. Proxies: `catalogue/source.rs:57` uses none today and is to change.
- **Python daemon:** Yes, both.
- **If refused:** Without the certificates, no https at all unless the program carries a list of its own, which leaves out a company's. Without the proxy, a user behind one sees no new prices, so costs of new models are unknown, and hears of no release.
- **Advice:** Take both. Archives stay "through no proxy", as `effects.yaml` says.

### D5 Lists fetched as the daemon starts

- **What:** As it starts, the daemon fetches every flowverse, and asks every installed harness nobody asked yet for its models, in the background.
- **Where:** `catalog/verses.rs:352` (`fetch_every`) is written and not called; the scan of models is not started either.
- **Python daemon:** Yes (`daemon/routing.py`, `_fetches`), and the contract never said it.
- **If refused:** Flows that can be updated and new models are shown only after somebody asks for them by hand.
- **Advice:** Take it (REQ-DAEMON-045). It does use the network without being asked, once per start.

### D6 Programs that are killed

- **What:** The daemon kills more than the manifest lists: what still runs in a terminal that is closed, a program of its own that is out of time, a harness driver that no longer answers, and what a flow worker left behind.
- **Where:** `envs/here/pty.rs:315`; `reach/login.rs:215`; `catalog/program.rs:177,181`; `flow_names/fetching.rs:153`; `flow/skills.rs:211`; `epic/taking.rs:278`; `store/running.rs:87`; `plugins/python.rs:119`; `lifecycle/release.rs:24`; `envs/here/hardware.rs:81`; `store/migration/plan.rs:273`; `coganchor/starting.rs:101`; `flow/descent.rs:104`; `plugins/process.rs:91,101-133`.
- **Python daemon:** The same for terminals, git, the login shell, commands and probes. Drivers and flow workers had no process of their own.
- **If refused:** Such programs run on after everyone gave up on them, and a call may wait for ever.
- **Advice:** Take it. An env driver still there 20 seconds after its input ended is left out on purpose: REQ-ENVDRV-020 has it take down its machines however long that lasts, so the code is to stop killing it.

### D7 The table of processes is read

- **What:** On Linux the daemon reads `/proc` to find which processes belong to a closed terminal or to a dead flow worker, and, for a trace, how busy each process was.
- **Where:** `envs/here/pty.rs:351`; `flow/descent.rs:17,20`; `flow/descent.rs:60` reads the environment of processes, only those in the process group of this runner or of the worker, and only for the one text that marks what the worker started; `places/reaching.rs:57` names a socket whose path is too long for the system. The trace is on its way (pull request 1620, `trace/processes.rs`), and with it the time zone for times written without one (`trace/when.rs:54`).
- **Python daemon:** The same through its libraries, but for the environments, as it had no flow workers.
- **If refused:** Background jobs of a closed terminal and leftovers of a killed flow worker stay alive; a machine directory with a very long path cannot be used; traces show no processors, and may be hours off.
- **Advice:** Take it. On a Mac `flow/descent.rs:38` runs `ps` for this. That is not asked for: the code is to use the library `envs/here/pty.rs:357` uses already.

### D8 Prices and releases read from a file

- **What:** The settings `prices` and `releases` may name a file, as `settings.schema.json` says, and the daemon reads it.
- **Where:** `catalogue/source.rs:44-51`.
- **Python daemon:** Yes.
- **If refused:** A machine without a network cannot be given a price list by its owner, and the schema has to stop saying it can.
- **Advice:** Take it.

### D9 `epic.start` answers 400

- **What:** `openrpc.json` does not list the error `Refused` for `epic.start`, though REQ-DAEMON-010 demands it for a malformed `flow_env`.
- **Where:** `run/starting.rs:27-35`. Every other refusal of a start stays 409.
- **Python daemon:** Yes.
- **If refused:** The two documents go on contradicting each other, and the test of it has to go around the check of answers.
- **Advice:** Take it.

### D10 A dead runner's number is killed once

- **What:** The record of a runner gets a member `group_killed`, so that the next daemon does not kill the same process number again.
- **Where:** `hosts/starting.rs:413-427`; the schema forbids the member today.
- **Python daemon:** It had the same gap.
- **If refused:** If the daemon itself dies at that very moment, the next one may, rarely, kill a program of the user's that was given the same number since.
- **Advice:** Take it. It makes the gap smaller and does not close it.

### D11 Settings are written beside and renamed

- **What:** `settings.toml` is written whole to a hidden file beside it, which then takes its place, or is deleted where that fails.
- **Where:** `places.rs:299-314`. The manifest lists neither writing nor deleting that file.
- **Python daemon:** Yes.
- **If refused:** Settings are written in place, and a crash at that moment loses them.
- **Advice:** Take it.

### D12 Variables set or removed for programs it starts

- **What:** A terminal is told `TERM` and is not told `COLUMNS` and `LINES`; `git` for a backup is not told the variables that would point it at another repository.
- **Where:** `envs/here/pty.rs:97-99`, `envs/far/pty.rs:89`, `store/running.rs:20-29`.
- **Python daemon:** The first, yes.
- **If refused:** Full screen programs draw wrongly in a terminal; a daemon started from within a git hook backs up into the wrong repository.
- **Advice:** Take it. `PYTHONDONTWRITEBYTECODE` (`plugins/python.rs:110`) is not asked for: the code can pass `-B`.

### D13 Words that are not exact

- **What:** The header of `effects.yaml` says the temporary directory is `/tmp` where no variable names one, while `/var/tmp` and `/usr/tmp` follow where it cannot be written to; and hmz-daemon(1) says `HUMANIZE_HOME` selects the directories, while it only names an earlier home. The comment beside `"{python}"` in `effects.yaml` names what `-Pc`, now `-BPc`, is run for, but not that it reads a time in any wording dateparser reads, which `openrpc.json` promises for `runs.traced`.
- **Where:** `places.rs:256-265`; `hmz-daemon.1.scd:129-132`; `effects.yaml:212`, `openrpc.json:4918` and `trace/when.rs` (pull request 1620).
- **Python daemon:** The same, in the first two; it reads such a time with dateparser in its own process.
- **If refused:** Nothing breaks; the documents stay inexact.

### D14 An agent role nobody filled

- **What:** The contract contradicts itself. REQ-DAEMON-012 has the daemon fill an agent role that was given nothing, from the flow's defaults or an "opt-in nous"; everything else says such a start is refused.
- **Where it says to fill it:** `behavior.md:171`: "WHEN no explicit override is given for `flow_env`, an environment role, or an agent role, the daemon SHALL resolve the binding using flow soft defaults and auto-selection restricted exclusively to machines with `auto` set to `true` and default or opt-in nous." No setting marks a nous as opt-in, so that half has nothing to go by.
- **Where it says to refuse:** `protocol/flow/sdk/hmz/flows/__init__.pyi`, `AgentCollection`: "every other role must be given, except `Outworlder` roles, which hmz fills". `docs/builder/agents.md:64`: "`coder` is required; a run without an agent for it is refused before starting." `docs/builder/agents.md:261`: "Omitting a required role refuses the run: `@local/careful needs an agent for 'coder'`."
- **What the code does:** `run/roles.rs` (`Binding::agents`) refuses. It reads a role's `default_agent` nowhere, so what a flow's author wrote there has no effect at all.
- **Python daemon:** It refused too.
- **To choose:** Either the words change and such a start stays refused, or a role's `default_agent` fills it. The second lets a start spend money on a model, and on a signed in account, that the user never named: the author of the flow chose it, and a flow may come from anybody.
- **If refused:** The two go on contradicting each other, and a flow's `default_agent` promises what does not happen.
- **Advice:** Keep refusing and change the words. Who pays should name what is paid for; both daemons, the interface and the guide have it so. What is new is that the refusal names the flow's `default_agent`, so that the user can take it with one `-a`.

### D15 A hard limit around a tighter graceful one

- **What:** The contract contradicts itself on a turn that is under two limits of the same kind: say an epic of at most 5 dollars that is to stop at once, and in it a call of 1 dollar that lets its turn finish. By REQ-DAEMON-044 the turn is stopped when the epic reaches 5; by the interface only the tighter limit is watched, and the turn may spend 50.
- **Where it says to stop:** `behavior.md:893`: "count it in place of the attempt's last one on the turn, its flow call and every call around it, and cancel the turn at once where a limit that is not graceful is reached". `docs/user/budgets.md:162`: "The tighter limit always wins, so a flow can never spend more than the epic's budget."
- **Where it says otherwise:** `protocol/flow/sdk/hmz/flows/__init__.pyi`, `Budget`: "A turn is held to the least remaining of each limit, the not-graceful one winning a tie." `docs/builder/budgets.md:212`: "When budgets around a turn disagree, each limit follows the budget with the least remaining allowance. On a tie, the budget that is not graceful wins."
- **What the code does:** The second (`flow/budget.rs`, `Least::meets`).
- **Python daemon:** The second.
- **To choose:** Either every hard limit holds, or the tightest alone counts. With the first, some turns are cut off that both daemons let finish.
- **If refused:** A flow's own soft limit takes away the hard limit of the user, who is told that it holds.
- **Advice:** Every hard limit holds. It is what the user sets it for. The flow's interface says so then (F2 of the flow's proposals), and the code is to be written.

### D16 Which record cannot be read

- **What:** REQ-DAEMON-029 answers `503` for an epic "whose journal is damaged", where "journal" means its record, `epic.jsonl`. Elsewhere the journal is its saved progress, `resume.jsonl`, and `openrpc.json` has `epic.start`, `flows.check` and `runs.get` refuse one that is damaged as they refuse any epic that cannot be picked up, which is `409` for a start.
- **Where:** `behavior.md:592-595`; `epic/taking.rs:183-203`, where the code tells the two apart as `openrpc.json` does.
- **Python daemon:** The same as the code.
- **If refused:** Nothing breaks; whoever reads the requirement by itself takes it to ask for another answer than the methods give.
- **Advice:** Take it.

### D17 What a backup's git started is killed with it

- **What:** Where the `git` of a backup is out of time, or the epic's process has waited for it as long as it does, not only that `git` is killed but also what it started: a hook, Git LFS, `ssh`, a credential helper. To find those the daemon reads the table of processes.
- **Where:** `store/running.rs` and `flow/descent.rs` on the branch `unit/16c-ends`, held until this is decided. Killed are only descendants of that `git` that are in its process group or in that of the epic's process; no environment is read for it. D6 asks for the `git` itself and D7 for the table; this can be taken without them.
- **Python daemon:** It killed `git` alone.
- **If refused:** A hook or an upload that hangs runs on after the backup was given up, with nobody to end it, and each later backup may leave one more.
- **Advice:** Take it.

### D18 A runner told of a start while it is checked

- **What:** One more call on the link between the daemon and its own runner, `ready`: the daemon says which start is being checked, and the runner starts meanwhile what that start will need. It starts no epic, and a client sees nothing of it.
- **Where:** `hosts/hosted.rs` and `runner_link/mod.rs` on the branch `unit/04g-ready`, held until this is decided. `openrpc.json` lists every call of that link under `runners.hello`, and this one is not among them.
- **Python daemon:** No.
- **If refused:** An epic takes longer to start: its runner starts its flow worker and harness driver only once the daemon's own check is done. With this and the changes that came with it a start took 1.4 s instead of 3.2 s (median, debug builds, a busy machine; the Python daemon 1.4 s). How much of that this call alone gives is not measured yet.
- **Advice:** Take it.

## Inbound Contract Diff

D1, `openrpc.json`, at the end of the descriptions of `flowverses.install`, `envdrivers.install` and `harnessdrivers.install`:

```diff
+ The [exec].setup of a format 1 package is run in the copy before it is moved into place, for up to 900 s; 400 where it fails, takes longer, or leaves a file that names the directory it ran in.
```

D9, `openrpc.json`, `epic.start`:

```diff
   "errors": [
     ...
     {"$ref": "#/components/errors/TooLarge"},
+    {"$ref": "#/components/errors/Refused"},
```

D10, `schemas/runner-record.schema.json`:

```diff
+  "group_killed": {
+   "type": "boolean",
+   "description": "Written by a daemon settling a runner that died: true once what was left of its process group has been killed, so that no daemon sends that number anything again. Absent before."
+  }
```

D18, `openrpc.json`, the description of `runners.hello`:

```diff
-`status`; `detach_all` answering {let_go}; the notification `close`)
+`status`; `ready` {client, said} answering {}: an `ask` whose `said` is a start saying the same may follow. The runner may admit it meanwhile, which starts no epic, records nothing and reaches no env; it is given up, with all it started, once the call is cancelled, the link closes or the host is closed. A runner that has no such method changes nothing; `detach_all` answering {let_go}; the notification `close`)
```

D13, `hmz-daemon.1.scd`, under ENVIRONMENT:

```diff
-*HUMANIZE_HOME*, *XDG_CONFIG_HOME*, *XDG_DATA_HOME*, *XDG_STATE_HOME*, *XDG_CACHE_HOME*, *XDG_RUNTIME_DIR*
+*XDG_CONFIG_HOME*, *XDG_DATA_HOME*, *XDG_STATE_HOME*, *XDG_CACHE_HOME*, *XDG_RUNTIME_DIR*
+
+*HUMANIZE_HOME*
+	An earlier home, looked in only for what is still to be migrated.
```

## Outbound Effects Diff

An effect that several lines below name is one line in `effects.yaml`, which takes each once: what follows the `#` of those that are taken is joined there, by `; `.

Header comments:

```diff
 D13
-# ($HOME/.config, $HOME/.local/share, $HOME/.local/state, $HOME/.cache; /tmp) where unset.
+# ($HOME/.config, $HOME/.local/share, $HOME/.local/state, $HOME/.cache; the first of /tmp,
+# /var/tmp and /usr/tmp that can be written to) where unset.
 D3, D4
+# {git:helper} a program the user's own git configuration names; {git:lfs} the Git LFS server of a
+# backup target; {tls:ca} the certificates this system trusts, or SSL_CERT_FILE and SSL_CERT_DIR name.
```

`filesystem.read`:

```diff
 D4
+    - "{tls:ca}"
 D7
+    - /proc/  # Linux: the process table, listed for what is left of a closed terminal's session or of a dead flow worker, and for a trace
+    - /proc/*/stat  # the same: each process's parent, group and state; for a trace, its processor time
+    - /proc/*/environ  # the same: of the processes in the group of this runner or of a flow worker it kills, whether HMZ_FLOW_CALLBACK is that worker's
+    - /proc/self/fd/*  # Linux: a socket whose path is too long for the system, through its directory held open
+    - /proc/stat  # for a trace: when the machine started, and its processor time
+    - /proc/*/cmdline  # for a trace: what a process is
+    - /proc/*/task/*/stat  # for a trace: the processor time of its threads
+    - /etc/localtime  # for a trace: a time written without its zone
+    - /usr/share/zoneinfo/**  # the same
 D8
+    - "{settings:prices}"  # a price list the settings name by its path
+    - "{settings:releases}"  # the same, for the news of releases
 D17
+    - /proc/  # Linux: the process table, listed for what the git of a backup started, where that git is killed
+    - /proc/*/stat  # the same: each process's parent, group and state
```

`filesystem.write` and `filesystem.delete`:

```diff
 D11
+    - ${XDG_CONFIG_HOME}/hmz/.settings.toml.*.hmz-tmp  # what settings.toml is written as first, then renamed over it; deleted where that fails
```

`network.outbound`:

```diff
 D2
+    - "git+ssh://{flowverse:url}"
+    - "git+ssh://{ref:url}"
+    - "git+ssh://{flow:repository}"
+    - "git+ssh://{env-driver:source}"
+    - "git+ssh://{harness-driver:source}"
 D3
+    - "https://{git:lfs}"  # by git-lfs, for a backup
```

`env.read`:

```diff
 D1
+    - LANG  # handed to a package's [exec].setup
+    - LC_ALL
+    - LC_CTYPE
 D2, for git; D4, for prices and releases
+    - HTTP_PROXY
+    - HTTPS_PROXY
+    - ALL_PROXY
 D2
+    # http_proxy, https_proxy, all_proxy and no_proxy as well, which this file has no form for: git and what reads the prices take the names in small letters too
+    - SSH_AUTH_SOCK  # handed to git, for ssh
 D4
+    - SSL_CERT_FILE
+    - SSL_CERT_DIR
 D7
+    - TZ  # for a trace: a time written without its zone
```

`env.write`:

```diff
 D12
+    - TERM  # in a terminal
+    - COLUMNS  # removed there
+    - LINES  # removed there
+    - GIT_DIR  # this and the next five: removed from git for a backup and for a run's own files
+    - GIT_WORK_TREE
+    - GIT_INDEX_FILE
+    - GIT_OBJECT_DIRECTORY
+    - GIT_COMMON_DIR
+    - GIT_NAMESPACE
```

`subprocess.exec`:

```diff
 D1
+    - "{plugin:setup}"  # the [exec].setup of a format 1 package, as it is installed, in the copy that is installed
 D3
+    - "{git:helper}"  # by git: what the user's own configuration names: a credential helper, a filter such as git-lfs, and for a backup a hook, never one held in the tree that is backed up
 D13
-    - "{python}"  # `-Pm hmz.drivers`, the host of a format 0 or built-in driver; `-Pm hmz.flows.worker`, of a format 0 flow, for an epic or to ask what it declares; and `-Pc`, asking which release is installed now, and the version, implementation and platform `requires-python` and a driver's `site` go by
+    - "{python}"  # `-Pm hmz.drivers`, the host of a format 0 or built-in driver; `-Pm hmz.flows.worker`, of a format 0 flow, for an epic or to ask what it declares; and `-BPc`, asking which release is installed now, and the version, implementation and platform `requires-python` and a driver's `site` go by, and to read a time in any wording dateparser reads
```

`subprocess.ipc`, D2 and D6:

```diff
+    - unix://${SSH_AUTH_SOCK}  # by ssh, for git: the user's ssh agent
-    - signal://0  # to a runner's recorded pid: whether it still runs, nothing sent
+    - signal://0  # to a runner's recorded pid, and to a command given up in a `local` env: whether it still runs, nothing sent; a runner is asked by pidfd_open(2) as well
-    - signal://SIGTERM  # to a runner's process group, not gone 20 s after it was closed
+    - signal://SIGTERM  # to a runner's process group, not gone 20 s after it was closed; to the process group of a git or an [exec].setup given up or out of time
-    - signal://SIGKILL  # to the same, not gone 20 s after that; to what is left of the group of a runner that died; to a flow worker still there 20 s after it was told to stop; to a command given up in a `local` env
+    - signal://SIGKILL  # to the same, not gone 20 s after that; to what is left of the group of a runner that died; to a flow worker still there 20 s after it was told to stop, and to what it started in its own group and the runner's; to a command given up in a `local` env; to every process group of the session of a terminal closed or killed
+    - signal://SIGKILL  # to a program out of time or given up: the login shell, git, a Python asked what it has, a harness asked its version, wslpath, nvidia-smi, systemctl, and the coganchor controller that does not come up
+    - signal://SIGKILL  # to the process group of a driver process that answers no valid driver.hello; of a harness driver whose turn does not stop, or that is still there 20 s after its input ended
 D17
+    - signal://SIGKILL  # to the git of a backup out of time or given up, and to what it started that is in its process group or in that of the epic's process
```

## ADDED Requirements

### Requirement: REQ-DAEMON-045 Lists fetched as the daemon starts

WHEN the daemon has started to serve, the daemon SHALL fetch every flowverse nobody has edited and ask every installed harness not asked before for its models, once, while it answers calls as it does otherwise.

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

### Requirement: REQ-DAEMON-046 Setup command of a package

WHEN a format 1 package with an `[exec].setup` is installed or updated, the daemon SHALL run that command once in the copy to be installed, before the rename of REQ-DAEMON-042.

#### Scenario: A package that is built
- **GIVEN** a format 1 flow whose `[exec].setup` writes a program into its directory
- **WHEN** a client installs it
- **THEN** the installed flow holds that program

#### Scenario: Setup fails
- **GIVEN** an installed version of a package, and an update whose `[exec].setup` exits with status 1
- **WHEN** a client updates it
- **THEN** the daemon answers `400` with what the command wrote last, and the installed version is as it was

#### Scenario: What it leaves cannot be moved
- **GIVEN** an `[exec].setup` that writes a script whose first line names the directory it ran in
- **WHEN** a client installs the package
- **THEN** the daemon answers `400` naming that file, and installs nothing

#### Scenario: What it is told
- **GIVEN** a daemon whose environment holds `ANTHROPIC_API_KEY`
- **WHEN** an `[exec].setup` runs
- **THEN** its environment does not hold that variable

#### Scenario: A driver whose setup leaves a link
- **GIVEN** a driver package whose `[exec].setup` leaves a symbolic link in its directory
- **WHEN** a client installs it
- **THEN** the daemon answers `400` and installs nothing

### Requirement: REQ-DAEMON-047 Repositories over protected connections only

IF a flowverse, a flow or a driver is named by a `git+` URL whose scheme is not `https`, `ssh` or `file`, THEN the daemon SHALL refuse it, naming the scheme, and start no `git`.

#### Scenario: Plain http
- **WHEN** a client calls `envdrivers.install` with the source `git+http://example.com/driver`
- **THEN** the daemon answers `400` naming `http`, and installs nothing

#### Scenario: Over ssh with a key an agent holds
- **GIVEN** a repository that only a key held by the user's ssh agent can read
- **WHEN** a client calls `envdrivers.install` with its `git+ssh://` URL
- **THEN** the driver is installed

### Requirement: REQ-DAEMON-048 Hooks of a backed up tree

WHEN the daemon pushes a backup, the daemon SHALL run no git hook that is held inside the tree backed up, whatever the user's git configuration names.

#### Scenario: Hooks among the files of the repository
- **GIVEN** a user whose `core.hooksPath` is a relative path, and a backup repository holding a `pre-push` at that path
- **WHEN** a backup is pushed
- **THEN** that `pre-push` is not run

#### Scenario: A target that keeps large files by Git LFS
- **GIVEN** a target whose `.gitattributes` has files kept by Git LFS, and `git-lfs` installed for the user
- **WHEN** a backup with such a file is pushed and its `backed` record says `ok`
- **THEN** the bytes of that file are on the server

### Requirement: REQ-DAEMON-049 A dead runner's group killed once

IF the record of a runner that died says `group_killed`, THEN the daemon SHALL send no signal to the process group of its number.

#### Scenario: The daemon ended while it settled a runner
- **GIVEN** a runner that died, whose record says `group_killed` true, and another program that has its number since
- **WHEN** the next daemon starts
- **THEN** it settles that runner's epics, and the other program runs on

### Requirement: REQ-DAEMON-050 A backup given up leaves nothing at work

IF the `git` of a backup is out of time or given up, THEN the daemon SHALL kill it and each descendant of it that is in its process group or in that of the epic's process.

#### Scenario: A hook that never ends
- **GIVEN** a backup target whose push runs a hook that starts a program and never ends
- **WHEN** the time of that backup is over
- **THEN** the epic's record says that the backup failed, and neither the hook nor that program is running

## MODIFIED Requirements

### Requirement: REQ-DAEMON-012 Layer 2 flow defaults and opt-in auto-selection

WHEN no explicit override is given for `flow_env` or an environment role, the daemon SHALL resolve the binding using flow soft defaults and auto-selection restricted exclusively to machines with `auto` set to `true`. No default fills an agent role: a start that leaves a required one unfilled is refused, naming the role.

#### Scenario: Auto-selecting an opt-in machine when role binding is omitted
- **GIVEN** a saved machine `machines.ssh.gpu-box` with `auto: true` that satisfies the flow's Layer 1 hard requirements
- **WHEN** `epic.start` omits `flow_env` or an environment role binding
- **THEN** the daemon selects an eligible opt-in machine matching the flow's soft defaults and hard requirements

#### Scenario: Excluding non-opt-in machines from auto-selection
- **GIVEN** a saved machine `machines.ssh.prod-box` with `auto: false` or omitted `auto` and no other eligible machine
- **WHEN** `epic.start` omits `flow_env` or an environment role binding requiring that machine's resources
- **THEN** the daemon does not select `prod-box` and refuses placement with `ResourceUnmet`

#### Scenario: An agent role nobody filled
- **GIVEN** a flow whose required role `coder` declares `default_agent` `claude/opus:high`
- **WHEN** `epic.start` gives no agent for `coder`
- **THEN** the daemon answers `409` naming `coder` and the flow's `claude/opus:high`, and no agent is started

### Requirement: REQ-DAEMON-029 Resuming an epic once

WHEN clients call `epic.start` with `resume` naming one ended epic, the daemon SHALL let exactly one of them carry it on, whatever number ask and in whatever order.

#### Scenario: Two clients at once
- **GIVEN** an ended epic with saved progress
- **WHEN** two clients resume it at the same time
- **THEN** one epic goes on from it, and the other start is refused `409` or its epic ends with `how` `refused`

#### Scenario: Nothing was saved
- **GIVEN** an ended epic that saved no progress
- **WHEN** a client resumes it
- **THEN** the daemon answers `409` with `data.unsaved` true and the epic is left as it was

#### Scenario: Its record cannot be read
- **GIVEN** an ended epic whose record, `epic.jsonl`, cannot be read whole
- **WHEN** a client resumes it
- **THEN** the daemon answers `503` with `data.unreadable` true and the files are left as they were

#### Scenario: Its saved progress cannot be read
- **GIVEN** an ended epic whose record can be read and whose saved progress, `resume.jsonl`, is damaged
- **WHEN** a client resumes it
- **THEN** the daemon answers `409` saying that its saved progress cannot be read, with neither `data.unreadable` nor `data.unsaved`, and the files are left as they were

### Requirement: REQ-DAEMON-044 Spending counted and limited

WHEN a harness driver sends `turn.usage`, the daemon SHALL price it by the epic's price list, count it in place of the attempt's last one on the turn, its flow call and every call around it, and cancel the turn at once where a limit that is not graceful is reached, on the turn or on any call around it, whatever a tighter graceful limit has left.

#### Scenario: A limit reached in a turn
- **GIVEN** a flow call with a `cost` limit that is not graceful
- **WHEN** a `turn.usage` brings what it spent to that limit
- **THEN** the turn's `turn.start` is cancelled and `agent.run` is answered with `data.kind` `CostExceeded`

#### Scenario: A graceful limit
- **GIVEN** the same limit, graceful
- **WHEN** it is reached during a turn
- **THEN** that turn ends as it would have, and the next `agent.run` under the limit is answered with `CostExceeded` before anything is sent to a harness

#### Scenario: Strict cost caps
- **GIVEN** the setting `strict_cost_caps` on, and a turn under a finite `cost` limit
- **WHEN** a `turn.usage` holds spending that cannot be counted or priced as that setting takes it
- **THEN** the turn's `turn.start` is cancelled and `agent.run` is answered with `CostUnknown`, graceful or not

#### Scenario: A report after the turn
- **GIVEN** a turn already answered
- **WHEN** a `turn.usage` under its `turn_id` arrives
- **THEN** it counts on that turn and the calls it was taken under

#### Scenario: Spending nobody can tell
- **GIVEN** a turn whose driver process died
- **WHEN** the flow reads the usage of its session
- **THEN** `cost_complete` is false

#### Scenario: A hard limit around a tighter graceful one
- **GIVEN** an epic with a `cost` limit of 5 that is not graceful, and in it a flow call with a graceful `cost` limit of 1
- **WHEN** one turn in that call brings what the epic spent to 5
- **THEN** that turn's `turn.start` is cancelled and `agent.run` is answered with `CostExceeded`
