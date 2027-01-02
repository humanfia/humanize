# Behavior Specification: daemon

## Purpose

Serve the JSON-RPC 2.0 interface of `protocol/daemon/openrpc.json` over Unix sockets, for epics, chats, flows, accounts, environments and harnesses, and keep their records.

## Out of Scope

- `OOS-001`: Binding TCP, HTTP, or WebRTC listeners directly; remote network transport is delegated exclusively to connector units.
- `OOS-002`: Rendering terminal, web, or desktop user interfaces.
- `OOS-003`: Serving JSON-RPC methods absent from `protocol/daemon/openrpc.json`.
- `OOS-004`: Holding a session admitted by a secret to less than the user of the daemon may do, but for what REQ-DAEMON-075 names; a secret gives its holder that user's rights.

## Requirements

### Requirement: REQ-DAEMON-011 Hard requirements of a flow

IF a binding for a flow, environment or agent role fails a hard requirement of the flow, THEN the daemon SHALL refuse the start, or end the epic `refused` before its flow runs, naming role and lack.

#### Scenario: Refusing an agent missing a declared capability
- **GIVEN** a flow whose agent role `worker` declares a mixin that the harness given for it does not support
- **WHEN** a client calls `epic.start`
- **THEN** it is answered with error `409` whose message names `worker`, the mixin and the harness, and no epic is made

#### Scenario: Refusing a machine missing a declared capability
- **GIVEN** a flow whose environment role `box` declares a mixin that the machine given for it cannot serve
- **WHEN** the epic brings that environment up
- **THEN** the epic ends `refused` before its flow is called, with `error` `CapabilityMissing` and a message that names `box` and the mixin

### Requirement: REQ-DAEMON-012 What is chosen where nothing is named

WHERE a start names no binding for `flow_env` or an environment role, the daemon SHALL choose only a machine whose `auto` is true, or for `flow_env` also its own; it SHALL fill no agent role.

#### Scenario: Excluding non-opt-in machines from auto-selection
- **GIVEN** a saved machine `machines.ssh.prod-box` with `auto: false` or omitted `auto` and no other saved machine
- **WHEN** `epic.start` omits the binding of a required environment role
- **THEN** the daemon does not select `prod-box` and answers `409` with a message that names the role

#### Scenario: An agent role nobody filled
- **GIVEN** a flow whose required role `coder` declares `default_agent` `claude/opus:high`
- **WHEN** `epic.start` gives no agent for `coder`
- **THEN** the daemon answers `409` naming `coder` and the flow's `claude/opus:high`, and no agent is started

### Requirement: REQ-DAEMON-013 What a start names

WHERE a start names a binding, the daemon SHALL use that one, whatever its `auto` says, and SHALL NOT put another in its place where it will not do.

#### Scenario: A machine named whose `auto` is false
- **GIVEN** a saved machine `machines.ssh.prod-box` with `auto: false` that meets every hard requirement of the flow
- **WHEN** `epic.start` explicitly specifies `flow_env: "ssh@prod-box/srv/work"` or `envs: {"work": "ssh@prod-box/srv/work"}`
- **THEN** the daemon selects `prod-box` despite `auto: false`

#### Scenario: A machine named that will not do
- **GIVEN** an eligible `auto: true` machine exists and the caller explicitly passes a machine lacking required resources
- **WHEN** the epic brings that machine up
- **THEN** the epic ends `refused` with `error` `ResourceUnmet`, and no environment is brought up on the `auto: true` machine

### Requirement: REQ-DAEMON-023 Ingress admission by a held secret

WHEN a connection to `ingress.sock` opens, the daemon SHALL serve it, as an untrusted session, only while the `device` its preamble names is a held secret, and otherwise close it unanswered.

#### Scenario: A device unknown
- **GIVEN** a preamble naming no held secret, or naming `local`
- **WHEN** the connection opens
- **THEN** it is closed and nothing is written to it

#### Scenario: Revoking a secret in use
- **GIVEN** a session admitted by a secret
- **WHEN** `secrets.revoke` or `secrets.rotate` names that secret
- **THEN** that session is closed before the call is answered

### Requirement: REQ-DAEMON-025 Epics outlive the daemon

WHEN the daemon ends while epics or chats go on, the daemon SHALL leave them going for the next one to serve, so that a client attaching with `since` misses nothing.

#### Scenario: Restarting the daemon during an epic
- **GIVEN** an epic with a turn open
- **WHEN** the daemon ends and another starts
- **THEN** `hosts.list` shows the same host with the same pid, and the turn goes on
- **AND** a client attaching with `since` of the same epoch gets only what it missed

### Requirement: REQ-DAEMON-026 Dead runner settled

IF a runner dies, THEN the daemon SHALL stop what it had started on this machine and end each epic and chat it held as `failed`.

#### Scenario: A runner is killed
- **GIVEN** a runner with an epic running
- **WHEN** it is killed
- **THEN** the epic is listed as ended `failed` and its clients are told
- **AND** `epic.start` with `resume` can carry it on where it saved progress

#### Scenario: What a killed runner had started
- **GIVEN** a runner with a flow worker, a CLI in a turn, and a driver process holding a container
- **WHEN** the runner is killed
- **THEN** the flow worker and the CLI are gone before the epic is listed as ended
- **AND** the driver process, in a session of its own, is not killed: it takes the container down as its standard input ends

### Requirement: REQ-DAEMON-029 Resuming an epic once

WHEN clients resume one ended epic, the daemon SHALL let exactly one of them carry it on, and leave that epic as it was for every one it refuses.

#### Scenario: Two clients at once
- **GIVEN** an ended epic with saved progress
- **WHEN** two clients resume it at the same time
- **THEN** one epic goes on from it, and the other start is refused `409` or its epic ends with `how` `refused`

#### Scenario: Nothing was saved
- **GIVEN** an ended epic that saved no progress
- **WHEN** a client resumes it
- **THEN** the daemon answers `409` with `data.unsaved` true and the epic is left as it was

### Requirement: REQ-DAEMON-030 A line said to an agent

WHEN a client sends a line with `epic.say`, the daemon SHALL give it to at most one question or turn, and record once what became of it.

#### Scenario: Steering an open turn
- **GIVEN** a turn whose harness takes lines while it runs
- **WHEN** a client says a line to that agent
- **THEN** the turn gets it and `said` is recorded

#### Scenario: The turn ends as a line is handed over
- **GIVEN** a line taken from the queue for an open turn
- **WHEN** the turn ends before anything of the line was written
- **THEN** the line is first in the queue again, for the next turn
- **AND** one that was written, and that the turn had not taken as it ended, is recorded `unheld` and given to no other turn

### Requirement: REQ-DAEMON-031 A secret answered

WHEN a person answers a secret field of a question, the daemon SHALL give its value to the flow alone, and show and record `***` in its place.

#### Scenario: A secret field
- **GIVEN** a question whose form has a secret field
- **WHEN** a client answers it
- **THEN** the flow gets the value, and the `answered` message every client gets shows `***` in its place

### Requirement: REQ-DAEMON-034 No rewind under a turn

WHILE a session working in an environment has a turn open, the daemon SHALL refuse `env.git.rewind` there and change nothing.

#### Scenario: Rewinding under a working agent
- **GIVEN** an agent with a turn open in a workspace
- **WHEN** a client calls `env.git.rewind` there
- **THEN** the daemon answers `409` and nothing there has changed

### Requirement: REQ-DAEMON-036 Bundles without credentials

WHEN the daemon writes a bundle or a backup, the daemon SHALL put `[redacted]` for every text shaped as a credential and every account value of 8 or more characters that is no name of the flow, harness, model, effort or account that ran, but in artifacts asked for.

#### Scenario: A key in an agent's log
- **GIVEN** an epic whose session log holds the API key of its account, another value of which is the name of the epic's flow or harness
- **WHEN** a client calls `runs.bundle` for it
- **THEN** no file of the bundle holds that key, its manifest included
- **AND** that name is left as it is

#### Scenario: Asking for artifacts
- **GIVEN** an epic with published artifacts
- **WHEN** a client calls `runs.bundle` with `artifacts` true
- **THEN** the artifacts are carried byte for byte

### Requirement: REQ-DAEMON-040 Values of an account

The daemon SHALL answer the value of an account's variable to no call but `accounts.login`.

#### Scenario: Listing accounts
- **GIVEN** an account with an API key
- **WHEN** a client calls `accounts.list`
- **THEN** the answer names the key's variable and not its value, as every answer but that of `accounts.login` does

### Requirement: REQ-DAEMON-042 An install that fails

IF installing or updating a flow or a driver fails, THEN the daemon SHALL leave what was installed before in place and usable.

#### Scenario: Updating fails
- **GIVEN** an installed driver of one version
- **WHEN** an update to another fails to install its dependencies
- **THEN** the call fails saying why, and the first version is still installed and usable

### Requirement: REQ-DAEMON-045 A flowverse a person changed

WHEN the daemon fetches flowverses unasked as it starts, the daemon SHALL leave one whose files a person has changed as it is.

#### Scenario: A flowverse somebody edited
- **GIVEN** a fetched flowverse whose files a person has changed
- **WHEN** the daemon starts
- **THEN** its files are as that person left them

### Requirement: REQ-DAEMON-046 Setup command of a package

WHEN the daemon runs the `[exec].setup` of a package, the daemon SHALL hand it no credential of its own environment.

#### Scenario: What it is told
- **GIVEN** a daemon whose environment holds `ANTHROPIC_API_KEY`
- **WHEN** an `[exec].setup` runs
- **THEN** its environment does not hold that variable

### Requirement: REQ-DAEMON-047 Repositories over protected connections only

IF a flow, flowverse, driver, skill or backup target is named by a URL whose scheme is not `https`, `ssh` or `file`, THEN the daemon SHALL refuse it, naming the scheme, and start no `git` for it.

#### Scenario: Plain http
- **WHEN** a client calls `envdrivers.install` with the source `git+http://example.com/driver`
- **THEN** the daemon answers `400` naming `http`, and installs nothing

#### Scenario: A skill over plain http
- **GIVEN** a flow with a role that names the skill `http://example.com/skills#one`
- **WHEN** a client installs that flow, or starts an epic of it where it is not installed
- **THEN** it is refused naming `http`, and no `git` is started for it

### Requirement: REQ-DAEMON-052 A saved sign-in of the user's for git

WHEN it starts `git` for a repository the user named, the daemon SHALL hand it the user's sign-ins for git as it has them, and no other credential of its environment.

#### Scenario: A program that answers for the password
- **GIVEN** a private repository over `https` with a flow, and `GIT_ASKPASS` naming a program that answers with its password
- **WHEN** a client installs that flow
- **THEN** it is installed

#### Scenario: What is no part of a sign-in
- **GIVEN** a daemon with `AWS_SECRET_ACCESS_KEY` and `OPENAI_API_KEY` in its environment
- **WHEN** it starts `git` for a backup
- **THEN** that `git` has neither

### Requirement: REQ-DAEMON-053 Sign-ins kept from what somebody else names

IF somebody else than the user named a repository, THEN the daemon SHALL hand its `git` no askpass program, a configured one included, and no token but GitHub's, for GitHub's hosts alone.

#### Scenario: A server that asks for a password
- **GIVEN** `GIT_ASKPASS`, or `core.askPass` in the user's git configuration, naming a program that answers any question with a token, no credential helper, and a flow that names a skill at `https://elsewhere.example/skills`, whose server asks for a password
- **WHEN** a client installs that flow
- **THEN** it is refused, and that server got no token

#### Scenario: A private repository on GitHub
- **GIVEN** `GH_TOKEN` set, `gh` as the user's credential helper for `https://github.com`, and a flow that names a skill in a private repository there which that token may read
- **WHEN** a client installs that flow
- **THEN** it is installed with that skill

### Requirement: REQ-DAEMON-055 No credential in what a CLI wrote

IF what a CLI wrote holds a text shaped as a credential or an account value of 8 or more characters, THEN the daemon SHALL put `[redacted]` there before it tells or keeps it.

#### Scenario: A driver that struck out nothing
- **GIVEN** a driver that sends `turn.printed` with a value of the `env` of the session's account in `text`
- **WHEN** a client attached to the epic is told it
- **THEN** the `printed` record holds `[redacted]` in its place

### Requirement: REQ-DAEMON-075 Rights of a session admitted by a secret

The daemon SHALL refuse a session admitted by a secret, for that alone, only `secrets.*`, `runners.hello`, a `session.hello` of kind `runner` and, unless `envs.paired_terminals` is true, `env.term.open` and `env.term.input`.

#### Scenario: Acting as the user
- **GIVEN** a session admitted by a secret
- **WHEN** it calls a method that is not one of those
- **THEN** the daemon answers as it answers a session on `daemon.sock`

#### Scenario: A runner's hello
- **GIVEN** a session admitted by a secret
- **WHEN** it calls `runners.hello`, or `session.hello` of kind `runner`
- **THEN** the daemon answers `403`

### Requirement: REQ-DAEMON-086 Drivers that are not the release's

IF the files fetched for Humanize's own drivers do not have the SHA-256 that the daemon was built with, THEN the daemon SHALL put none of them in place and run none of them.

#### Scenario: A tag that was moved
- **GIVEN** a tag `v<version>` that names another tree than the one released
- **WHEN** a call needs a driver of Humanize's own
- **THEN** it is refused with a message that says the drivers fetched are not those of the release, and `drivers/<version>/` is not there

### Requirement: REQ-DAEMON-101 Project settings that would act elsewhere

IF a session's CLI is to run on another machine than its work and a file of the project names a program for it to start, THEN the daemon SHALL refuse the session, naming the file and setting.

#### Scenario: A hook in the project's settings
- **GIVEN** a project on another machine whose settings give the CLI a hook, and that CLI installed on this machine alone
- **WHEN** a session is opened on it
- **THEN** it is refused `UnsupportedOperation` naming that file and `hooks`, and the hook ran nowhere

### Requirement: REQ-DAEMON-102 Account of a CLI set by the daemon

WHEN it starts a program under an account, the daemon SHALL give it the variables of that account, and none of its own that the ways in of that harness name.

#### Scenario: Another key in the daemon's environment
- **GIVEN** a daemon with `ANTHROPIC_API_KEY` set, and an account of `claude` that signs in by a token
- **WHEN** a turn runs under that account
- **THEN** the environment of its CLI has that token and no `ANTHROPIC_API_KEY`

### Requirement: REQ-DAEMON-106 Packages that are not the lock file's

WHEN it makes the Python environment of drivers, the daemon SHALL install only archives whose SHA-256 the lock file states, and build none from source.

#### Scenario: An index with another archive
- **GIVEN** an index that serves another archive for a locked version
- **WHEN** the environment is made
- **THEN** making it fails naming that package, and no environment of that digest is there

### Requirement: REQ-DAEMON-123 A repository that cannot be asked

IF a host has to be asked for an id and `git` is missing, the host is out of reach or it asks for a sign-in, THEN the daemon SHALL refuse the flow, naming the machine, the repository and which of these it was, and use no earlier checkout and no other machine in its place.

#### Scenario: A branch, with the host out of reach
- **GIVEN** a checkout of the branch `main` of a repository on this machine, and its host out of reach
- **WHEN** `flows.check` names `<id>@main`
- **THEN** it is refused naming this machine, the repository and that it could not be reached

#### Scenario: A tag, with the host out of reach
- **GIVEN** a checkout of the tag `v1` of a repository on this machine, and its host out of reach
- **WHEN** `epic.start` names `<id>@v1`
- **THEN** the epic runs at the commit of that checkout, as no host has to be asked

### Requirement: REQ-DAEMON-125 What a version is

WHEN it looks for a version, the daemon SHALL take a whole commit id as that commit, else the tag of that name, else the branch of that name, and otherwise refuse it, listing the tags of that repository that end in it, but for those the grammar refuses.

#### Scenario: A tag and a branch of one name
- **GIVEN** a repository with a tag `v2` and a branch `v2` at another commit
- **WHEN** `flows.check` names `<id>@v2`
- **THEN** `fetched` names the commit of the tag

#### Scenario: A version that is none
- **GIVEN** a repository with the tags `v1`, `v2`, `goal-v2` and `-2`, and no branch `2`
- **WHEN** `flows.check` names `<id>@2`
- **THEN** it is refused naming `v2` and `goal-v2`, and not `v1` or `-2`, which the grammar refuses

### Requirement: REQ-DAEMON-135 Copies of a line

The daemon SHALL give an epic only those temporary copies and scratch directories that epics of its own line made, and remove no other line's.

#### Scenario: One id in two epics at once
- **GIVEN** an epic that holds the temporary copy `try` of a directory
- **WHEN** another epic, resumed from none, derives the temporary copy `try` of the same directory, and ends
- **THEN** it was given a copy of its own, and the first epic's copy is as it was

#### Scenario: An epic that is resumed
- **GIVEN** an epic of a resumable flow that ended with the temporary copy `try` and the scratch directory `notes`
- **AND** a later epic of the same directory, resumed from none, that made and removed both ids
- **WHEN** the first epic is resumed and derives both ids
- **THEN** it is given what the first epic left in them

### Requirement: REQ-DAEMON-140 A commit of the repository's own

IF a version is a commit id that no branch or tag of that repository reaches, THEN the daemon SHALL refuse it, saying so.

#### Scenario: A commit that only a fork has
- **GIVEN** a commit that only `refs/pull/1/head` of the repository reaches
- **WHEN** `flows.check` names an id at that commit
- **THEN** it is refused saying that no branch or tag reaches it, and no checkout of it is made

### Requirement: REQ-DAEMON-141 `git` for an id, on any machine

The daemon SHALL have a `git` that fetches what an id names run no hook and no file watcher, ask for a password by no prompt and no askpass program, leave credential helpers as they are, follow no server that sends it on, and send a token to no large-file store of another host.

#### Scenario: Settings that would run something
- **GIVEN** user settings of `git` that name a hooks directory, a file watcher and a filter, and a repository whose `.gitattributes` asks for that filter and that holds a submodule
- **WHEN** `flows.check` names an id of it
- **THEN** none of these ran, and the directory of the submodule is empty

#### Scenario: A server that sends git on
- **GIVEN** a host that answers for the repository of an id with a redirect to the same over plain `http`
- **WHEN** `flows.check` names that id
- **THEN** it is refused, and nothing is asked over `http`

### Requirement: REQ-DAEMON-142 A directory that leads out

IF the directory an id names, or its `hmz.toml`, leads out of its checkout, links followed, THEN the daemon SHALL refuse it.

#### Scenario: A link to the parent
- **GIVEN** a repository whose `out` is a link to `..`
- **WHEN** `flows.check` names `<host>/<repository>//out`
- **THEN** it is refused saying that `out` leads out of the checkout

### Requirement: REQ-DAEMON-168 Project settings of a folder not trusted

IF a session whose CLI runs on the machine of its work holds in its project, from its directory up to its repository's root, or on up to `/` where it is in none, the home's own files excepted, a setting its harness lists as a launcher, and the user has not trusted those files as they are now, THEN the daemon SHALL refuse the session `FolderUntrusted` naming each file and setting, and start no program of it.

#### Scenario: A hook in a repository not trusted
- **GIVEN** a repository whose `.claude/settings.json` gives `claude` a hook
- **WHEN** a session of `claude` is opened there
- **THEN** it is refused `FolderUntrusted` naming that file and `hooks.*.*.hooks.*`, and no `claude` is started

#### Scenario: Changed after it was trusted
- **GIVEN** that repository trusted by `folders.trust`, and the file changed afterwards
- **WHEN** a session is opened there
- **THEN** it is refused `FolderUntrusted` again

## Invariants

### Invariant: INV-DAEMON-007 No code of a flow or a driver in the daemon

- **Category:** `security`
- **Verification:** `contract`

The `hmz-daemon` executable SHALL never load or run the code of a flow or a driver in the process of the daemon or of a runner.
