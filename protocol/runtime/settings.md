# The Humanize Protocol: Settings

## Abstract

This document specifies the settings file of hmz, `settings.toml`: where it is, how it is read
and written, every key it holds with its meaning, and which interface reads and writes each key.
The types, values and defaults of the keys are stated by the JSON Schema
[`settings.schema.json`](settings.schema.json), which is part of this document.

## Status of This Document

This document is one of the documents of the Humanize Protocol, which Section 2.2.4 of [CONCEPTS] lists.
It is normative. It is cited by the tag [SETTINGS].

## Table of Contents

- [1. Introduction](#1-introduction)
- [2. Terminology](#2-terminology)
- [3. The Schema](#3-the-schema)
- [4. The File](#4-the-file)
  - [4.1. Location and format](#41-location-and-format)
  - [4.2. Reading](#42-reading)
  - [4.3. Writing](#43-writing)
- [5. Machine Keys](#5-machine-keys)
  - [5.1. `enable_sentry`](#51-enable_sentry)
  - [5.2. `details`](#52-details)
  - [5.3. `ai_chan`](#53-ai_chan)
  - [5.4. `every_epic`](#54-every_epic)
  - [5.5. `notifications`](#55-notifications)
  - [5.6. `daemons`](#56-daemons)
  - [5.7. `spelling`](#57-spelling)
  - [5.8. `listen`](#58-listen)
  - [5.9. `ice_servers`](#59-ice_servers)
  - [5.10. `easytier`](#510-easytier)
  - [5.11. `sandbox`](#511-sandbox)
  - [5.12. `envs`](#512-envs)
  - [5.13. `chat`](#513-chat)
  - [5.14. `harness_sessions`](#514-harness_sessions)
  - [5.15. `tui`](#515-tui)
- [6. Workspaces](#6-workspaces)
  - [6.1. Workspace entries](#61-workspace-entries)
  - [6.2. Flow entries](#62-flow-entries)
  - [6.3. Writing a flow entry](#63-writing-a-flow-entry)
  - [6.4. Who reads it](#64-who-reads-it)
- [7. Nous](#7-nous)
  - [7.1. Entries](#71-entries)
  - [7.2. Reading and writing](#72-reading-and-writing)
- [8. Added Harnesses](#8-added-harnesses)
- [9. Runtimes](#9-runtimes)
  - [9.1. Layout](#91-layout)
  - [9.2. Fields of every backend](#92-fields-of-every-backend)
  - [9.3. Fields of each backend](#93-fields-of-each-backend)
- [10. Backups](#10-backups)
- [11. Account References](#11-account-references)
- [12. Writers](#12-writers)
- [13. Constraints Beyond the Schema](#13-constraints-beyond-the-schema)
- [14. Security Considerations](#14-security-considerations)
- [15. References](#15-references)
  - [15.1. Normative References](#151-normative-references)

## 1. Introduction

This document specifies the settings file of hmz. It is in two parts: the JSON Schema
[`settings.schema.json`](settings.schema.json), which states every key of the file with its type,
its allowed values, its default and whether keys it does not name are allowed beside it; and this
text, which states what a schema cannot: where the file is, how it is read and written, what
happens to a file or a value that is not valid, which interface reads and writes each key, and the
constraints that span more than one value.

The following are out of scope of this document and are specified where cited:

- The accounts, which are kept outside the settings file (Section 5 of [CONCEPTS], [FILES]).
- What a runtime does once an env is put on it, and how fallback between runtimes proceeds
  (Section 7 of [CONCEPTS]).
- Where a harness runs under a runtime's `harness` field (Section 6 of [CONCEPTS]).
- What a walk of a turn through its nous does at run time (Section 4 of [CONCEPTS]).
- Backups as a feature (Section 11 of [CONCEPTS]), notifications (Section 10 of [CONCEPTS]), side
  questions (Section 9 of [CONCEPTS]), error reports (Section 12 of [CONCEPTS]), and the daemons of other
  machines ([NETWORK]).
- The lock and the atomic replacement every write of the file goes through, and the conversion of
  the settings file of an earlier release (Section 4.5 of [FILES]).
- Every environment variable hmz reads or sets ([ENVIRONMENT]).

The key words "MUST", "MUST NOT" and "MAY" in this document are to be interpreted as described in
BCP 14 [RFC2119] [RFC8174] when, and only when, they appear in all capitals, as shown here.

The conventions for numbering and citation, and every term of the shared glossary, are those of
Section 2 of [CONCEPTS].

## 2. Terminology

**2.1** A **key path** names a value of the settings file by the keys that lead to it from the
top-level table. It is written either dotted, the keys joined by `.` (`runtimes.ssh.<x>.port`),
or as a JSON Pointer [RFC6901] into the schema (`/properties/runtimes`); `<x>` in a dotted key
path stands for any key of that table.

**2.2** A **machine key** is a key of the top-level table other than `workspaces`.

**2.3** A **workspace entry** is the value at `workspaces.<path>`.

**2.4** A **flow entry** is the value at `workspaces.<path>.flows.<flow>`.

**2.5** An **unreadable** settings file is one that exists but cannot be read or is not valid TOML.

**2.6** A **writer** is any hmz process that changes the settings file.

**2.7** A concrete nous MUST be written as Section 4.2.3 of [CONCEPTS] defines it.

**2.8** An agent spec MUST be written as Section 4.2.2 of [CONCEPTS] defines it, which is the text of an
`-a` item after `<role>=` (Section 3.4 of [HMZ-EXEC]).

**2.9** An **env spec** is the text of an `-e` item after `<role>=` (Section 3.5 of [HMZ-EXEC]).

**2.10** A **runtime reference** is the text `<backend>:<name>`, `<backend>` being one of `ssh`,
`docker`, `swarm`, `apple-container` and `slurm`, and `<name>` a runtime name of Section 9.1.

**2.11** The **schema** is the JSON Schema of the file
[`settings.schema.json`](settings.schema.json), of the dialect JSON Schema 2020-12 [JSON-SCHEMA],
whose `$id` is `urn:humanize:settings`.

**2.12** The **document** of a settings file is the value a TOML v1.0.0 [TOML] parser makes of the
file, read as a JSON value: a table as an object, an array as an array, a string as a string, an
integer and a float as a number, and a boolean as a boolean.

## 3. The Schema

**3.1** The schema is normative, and is part of this document.

**3.2** A settings file is **valid** where its document is valid under the schema and holds to
every clause of Section 13.

**3.3** A value that this text allows and the schema refuses, or that the schema allows and this
text refuses other than by a clause of Section 13, is a defect of the protocol.

**3.4** Every value hmz writes MUST be valid under the schema at the key path it is written at.

**3.5** Where the schema gives `additionalProperties` as `true` for a table, a key the schema does
not name in that table MUST be kept as Section 4.2.4 states; where it gives `false`, such a key
makes the table not valid, and the clause of this document for that table states how hmz reads it.

**3.6** A `default` of the schema is the value hmz MUST read for a key that is absent.

**3.7** A key the schema marks `deprecated` is written by an earlier release; hmz MUST read it as
this document states and MUST NOT write it.

## 4. The File

### 4.1. Location and format

**4.1.1** The settings file MUST be the file `settings.toml` in the home (Section 4.5
of [FILES]).

**4.1.2** The settings file MUST be one TOML v1.0.0 document, whose top-level table is the
object at `/` of the schema.

**4.1.3** hmz MUST NOT create the settings file, or the home, until it writes a setting.

**4.1.4** TOML having no null, hmz MUST write a value this document gives as null by leaving its
key out, and MUST read a key left out as that null.

### 4.2. Reading

**4.2.1** hmz MUST treat a settings file that does not exist, or that is unreadable, as an empty
table.

**4.2.2** An unreadable settings file MUST NOT prevent any hmz process from starting.

**4.2.3** A value that is not valid under the schema at its key path MUST be read as absent,
unless a clause of this document specifies otherwise.

**4.2.4** hmz MUST preserve every key the schema does not name, at the top level and in a
workspace entry, across every write.

### 4.3. Writing

**4.3.1** Every write other than that of Section 5.7.2 MUST change exactly one thing: one machine
key, one workspace's `flow` key together with one flow entry, one workspace entry removed, the
whole value of `nous`, of `clis`, of `backup`, of `daemons`, of `notifications`, of `listen`, of
`ice_servers` or of `easytier`, or one runtime; with these two exceptions:

1. A write of `daemons` MUST also carry over into `easytier` the EasyTier entries Section 5.6.8
   reads out of entries an earlier release wrote, in the same write.
2. One change of the settings that gives both `listen` and `ice_servers` MUST write both in one
   write.

**4.3.2** A writer MUST keep every other writer out, read the file, make its change and replace the
file atomically, by the lock and the replacement Section 4.5 of [FILES] states for `<config>/settings.toml`.

**4.3.3** A writer MUST apply its change to the content the file holds at the time of the write,
and MUST NOT write back any other value it read earlier.

**4.3.4** A settings file that a write creates MUST have mode `0600`; a settings file that exists
MUST keep its mode.

**4.3.5** A writer MUST NOT write over an unreadable settings file.

**4.3.6** Every write MUST set the key `spelling` to `2`.

**4.3.7** Where a write of `enable_sentry`, `details`, `ai_chan`, `every_epic`, `chat`,
`harness_sessions`, `tui`, `backup` or a workspace entry fails, or the file is unreadable, the
process MUST keep the change in effect for itself for as long as it runs and MUST NOT report an
error.

**4.3.8** Where a write of `nous`, `clis`, `daemons`, `notifications`, `listen`, `ice_servers`,
`easytier` or a runtime fails, or the file is unreadable, hmz MUST refuse the change with an error
that names the file.

## 5. Machine Keys

### 5.1. `enable_sentry`

**5.1.1** `enable_sentry` (`/properties/enable_sentry`) says whether hmz sends error reports
(Section 12 of [CONCEPTS]).

**5.1.2** An absent `enable_sentry` MUST mean that the user has not been asked.

**5.1.3** Reading `enable_sentry` MUST NOT write it.

**5.1.4** `HUMANIZE_SENTRY` (Section 3.4.1 of [ENVIRONMENT]) MUST override `enable_sentry` as
Section 12.3.1 of [CONCEPTS] states.

### 5.2. `details`

**5.2.1** `details` (`/properties/details`) says whether the terminal interface shows every tool
call and all reasoning of a turn rather than its responses alone.

**5.2.2** Any value of `details` other than `true` MUST be read as `false`.

### 5.3. `ai_chan`

**5.3.1** `ai_chan` (`/properties/ai_chan`) holds an agent spec,
`<harness>[@<account>]/<model>[:<effort>]`, the name of a nous (Section 7), or the empty string.

**5.3.2** `ai_chan` MUST name the nous the last Ai-chan conversation made on this machine was made
with, which a new one defaults to (Section 14.3.2 of [CONCEPTS]); hmz MUST write it as a conversation
is made, no settings page of an interface MAY set it, and a change of it MUST NOT change a
conversation already made.

**5.3.3** An absent, empty or non-string `ai_chan` MUST mean that no conversation was made yet,
and that no nous is the default.

**5.3.4** hmz MUST NOT read the key `btw`, which an earlier release wrote.

### 5.4. `every_epic`

**5.4.1** `every_epic` (`/properties/every_epic`) says whether the list of epics of the terminal
interface shows every epic of this machine rather than those of the current workspace.

**5.4.2** Any value of `every_epic` other than `true` MUST be read as `false`.

### 5.5. `notifications`

**5.5.1** `notifications` (`/properties/notifications`) is read by the terminal interface; the
page keeps its own (Section 3.15 of [WEB]).

**5.5.2** `notifications.kinds` says, for each of `done`, `failed`, `stopped`, `asked` and
`listening`, whether a notice of that kind is given (Section 10 of [CONCEPTS]).

**5.5.3** `notifications.system` says whether hmz also asks the operating system to show each
notice.

**5.5.4** Every kind and `system` MUST be read as `true` unless its value is `false`.

**5.5.5** A write of `notifications` MUST write every kind and `system`.

### 5.6. `daemons`

**5.6.1** `daemons` (`/properties/daemons`) names, in order, the daemons of other machines as the
terminal interface, `hmz exec` and the SDK of this machine keep them; the page and the desktop
application keep their own (Section 3.13 of [WEB]).

**5.6.2** Each entry MUST be valid under `/$defs/daemon`, which admits the keys `name`, `id` and
`routes` and no other.

**5.6.3** `name` MUST NOT be `local` in any case.

**5.6.4** `id` MUST be the daemon id this machine pins for that daemon ([NETWORK]), or `""` until
the daemon is first reached over a trusted route.

**5.6.5** `routes` lists routes ([NETWORK]) in the order they are tried; an entry whose `id` is
`""` MUST have a trusted route first, except an entry of `id` `""` and an `easytier:` route
first, as Section 5.6.8 reads an earlier release's and writes it again, which MUST be kept, which
hmz MUST NOT dial until it is paired or reached over a trusted route (Section 5.6.4), and which
MUST NOT be written otherwise.

**5.6.6** An entry that is not valid under `/$defs/daemon`, or with a `name` an earlier entry has,
MUST be ignored when read and MUST be removed at the next write of `daemons`.

**5.6.7** The daemon of this machine MUST NOT be written in `daemons`.

**5.6.8** An entry written by an earlier release, of the keys `name` and any of `via`, `host`,
`user`, `port`, `identity_file`, `proxy_jump`, `options`, `alias`, `config`, `secret` and `peers`,
MUST be read as the entry those keys reached: an `ssh` one as `id` `""` and one `stdio:ssh` route
of its fields; an `easytier` one as `id` `""`, one `easytier:<name>` route and the EasyTier entry
`<name>` of its `secret` and `peers` (Section 5.10). The next write of `daemons` MUST write it as
Section 5.6.2 states and, in the same write, MUST add that EasyTier entry to `easytier` where
`easytier` holds no entry `<name>`; an entry `<name>` that `easytier` holds MUST be kept as it is.

### 5.7. `spelling`

**5.7.1** `spelling` (`/properties/spelling`) says how env specs in the file are written.

**5.7.2** Where `spelling` is absent and the file holds an env spec in a spelling that Section
3.5.13 of [HMZ-EXEC] refuses, hmz MUST, on first reading the file, rewrite in one write every such
env spec of every flow entry as Section 5.7.3 specifies, setting `spelling` to `2`.

**5.7.3** The rewriting of Section 5.7.2 MUST turn `local@/<dir>` into `local/<dir>`;
`ssh@<name>/<dir>`, where no ssh runtime is written as `<name>`, into `ssh@[<name>]/<dir>`; and
`docker@local/<dir>`, `swarm@local/<dir>`, `apple-container@local/<dir>` and `slurm@local/<dir>`,
where no runtime of that backend is written as `local`, into `<backend>/<dir>`.

**5.7.4** Where `spelling` is `2`, hmz MUST read every env spec as written, whatever has become of
the runtimes it names.

### 5.8. `listen`

**5.8.1** `listen` (`/properties/listen`) lists listener specs ([NETWORK]), each a listener the
daemon of this machine opens beside its socket; absent or empty, the daemon MUST listen on its
socket alone.

**5.8.2** A writer given a spec that is not a listener spec MUST refuse it with `<spec> is not a
listener.`, and one naming `easytier:<name>` with no EasyTier entry `<name>` with `There is no
EasyTier entry <name>.`

### 5.9. `ice_servers`

**5.9.1** `ice_servers` (`/properties/ice_servers`) MUST name the STUN and TURN servers the daemon
of this machine uses to answer WebRTC ([NETWORK]), each as WebRTC names the fields `urls`,
`username` and `credential`.

### 5.10. `easytier`

**5.10.1** `easytier` (`/properties/easytier`) maps a name to an EasyTier entry ([NETWORK]), which
the daemon of this machine listens on and the clients of this machine dial with.

**5.10.2** `secret` MUST be a string of at least 16 bytes in UTF-8; a writer given a shorter one
MUST refuse it with `A secret must be at least 16 bytes.`

**5.10.3** `nodes` MUST name at least one shared EasyTier node ([NETWORK]); a writer given none
MUST refuse it with `An EasyTier daemon needs at least one node.`

### 5.11. `sandbox`

**5.11.1** `sandbox` (`/properties/sandbox`) says how this machine holds a grant (Section 4.6.4 of
[CONCEPTS]); hmz MUST NOT write it.

**5.11.2** `sandbox.backend` names the sandbox of Section 4.6.4.16 of [CONCEPTS]; an absent value or a
value the schema refuses MUST be read as `auto`.

**5.11.3** `sandbox.native` lists the harness kinds whose own sandbox holds the grant (Section
4.6.4.19 of [CONCEPTS]); an absent value MUST be read as an empty list, and an entry that is not a
kind name MUST be ignored.

### 5.12. `envs`

**5.12.1** `envs` (`/properties/envs`) says how the daemon of this machine lets clients reach
environments (Section 7.13 of [CONCEPTS]); hmz MUST NOT write it.

**5.12.2** `envs.paired_terminals` set to `true` lets a paired device, or a client reaching the
daemon over EasyTier, open a terminal in an environment and type into it; an absent value, or any
value but `true`, MUST be read as `false`.

### 5.13. `chat`

**5.13.1** `chat.prefer` (`/properties/chat/properties/prefer`) is the preference of every chat of
this machine whose own is not overridden (Section 8.9.10 of [CONCEPTS]); an absent value or a value
the schema refuses MUST be read as `native`.

### 5.14. `harness_sessions`

**5.14.1** `harness_sessions` (`/properties/harness_sessions`) says whether an interface lists,
with the chats of a workspace, the harness sessions of that workspace (Section 8.11 of [CONCEPTS]).

**5.14.2** Any value of `harness_sessions` other than `true` MUST be read as `false`.

### 5.15. `tui`

**5.15.1** `tui` (`/properties/tui`) holds what the terminal interface keeps of its own (Section
32.5 of [TUI]): how it is drawn and the language its texts are said in. It belongs to the user of
this machine and to no daemon: an interface that shows or changes the settings of the daemon of
another machine MUST NOT read or write that machine's `tui`.

**5.15.2** `tui.theme` MUST be the key of the theme preset the interface is drawn in (Section 32.2
of [TUI]); an absent value, or one that is the key of no preset, MUST be read as `humanize`.

**5.15.3** `tui.appearance` says which side of the preset is drawn, the terminal's own colours for
`terminal`; an absent value or a value the schema refuses MUST be read as `auto`.

**5.15.4** `tui.language` is the language the interface's texts are said in, or `""` for the
language of the system (Section 32.3.2 of [TUI]); an absent value or a value the schema refuses
MUST be read as `""`.

**5.15.5** A write of one of `theme`, `appearance` and `language` MUST leave the other keys of
`tui` as they are (Section 4.2.4), the keys the schema does not name included.

## 6. Workspaces

### 6.1. Workspace entries

**6.1.1** `workspaces` (`/properties/workspaces`) maps the path of a workspace (Section 6.1.2) to
its workspace entry.

**6.1.2** The key of a workspace entry MUST be the workspace's absolute path with every symbolic
link resolved.

**6.1.3** A workspace entry MAY be empty.

**6.1.4** The web interface MUST write an empty workspace entry for a workspace a user opens by its
path, and every workspace with an entry MUST be offered by the web interface (Section 3 of [WEB]).

**6.1.5** `workspaces.<path>.flow` MUST name, as Section 3.3 of [HMZ-EXEC] names a flow, the flow
last set up in that workspace.

**6.1.6** The terminal interface MUST open on a new chat whatever `flow` says (Section 3 of [TUI]);
an absent `flow` MUST mean that no flow has been set up in that workspace.

**6.1.7** `workspaces.<path>.flows` maps a flow's name, as the flowverse lists it, to its flow
entry.

**6.1.8** Removing a workspace's settings MUST remove its whole workspace entry.

**6.1.9** `workspaces.<path>.chat.agent` MUST be an agent spec naming the chat agent of that
workspace: the agent of the last chat started or changed there through an interface (Section 8.3.8
of [CONCEPTS]); a value that cannot be read as an agent spec MUST be read as absent.

**6.1.10** Starting a chat through an interface, and changing a chat's agent (Section 8.9.5 of
[CONCEPTS]), MUST write `chat.agent` alone, and MUST NOT change `flow` or any flow entry.

### 6.2. Flow entries

**6.2.1** `agents` maps each agent role of the flow to an agent spec.

**6.2.2** Where any value of `agents` cannot be read as an agent spec, the whole of `agents` MUST
be read as absent.

**6.2.3** `envs` maps each env role of the flow to an env spec.

**6.2.4** Where any value of `envs` is not a string, the whole of `envs` MUST be read as absent.

**6.2.5** `params` holds the flow's params, as JSON values.

**6.2.6** `params` MUST be validated through the flow's params model when read, and a value the
model refuses MUST make the flow read as not set up.

**6.2.7** `budget` (`/$defs/budget`) holds `duration`, `cost`, `output_tokens` and `graceful`; a
limit that is null is left out (Section 4.1.4).

**6.2.8** A `budget` that does not validate as a budget MUST be read as absent.

**6.2.9** `profile_flow` says whether an epic of the flow started from the terminal or the web
interface profiles the flow's own Python code.

**6.2.10** `profile_environment` says whether such an epic profiles the programs its agents start.

**6.2.11** `profile_flow` and `profile_environment` MUST be written only as `true`, and any other
value MUST be read as `false`.

**6.2.12** `backup` lists the backup target names (Section 10) that an epic of the flow is backed
up to; an empty list MUST mean no target.

**6.2.13** A `backup` that is absent or not a list MUST mean the default targets.

**6.2.14** A name in `backup` that names no backup target MUST be dropped by the process that
starts the epic.

### 6.3. Writing a flow entry

**6.3.1** Saving a flow's setup MUST set the workspace's `flow` and replace the whole flow entry.

**6.3.2** A save MUST always write `agents`.

**6.3.3** A save that gives no value for `envs`, `params`, `budget`, `profile_flow`,
`profile_environment` or `backup` MUST carry that key over from the file as it is at the write.

**6.3.4** A save that gives an empty `envs`, `params` or `budget`, or a `false` profiling switch,
MUST remove that key.

**6.3.5** A save that gives an empty `backup` MUST write an empty list.

### 6.4. Who reads it

**6.4.1** The terminal interface and the web interface MUST read the workspace entry to set up an
epic they start.

**6.4.2** `hmz exec` and the software development kit MUST NOT read `workspaces`; `hmz chat` MUST
read only `chat.agent` of it, and only where it is given no agent (Section 3.2.2 of [HMZ-CHAT]).

**6.4.3** The terminal interface MUST use a flow entry to start the flow without asking only where
its agent roles equal the flow's declared agent roles, every required env role has an env spec, its
params validate, and a budget is present.

## 7. Nous

### 7.1. Entries

**7.1.1** `nous` (`/properties/nous`) maps the name of a nous, a concrete nous or the name of a
virtual nous (Section 4.11.4 of [CONCEPTS]), to a table (`/$defs/nousEntry`) saying how a turn at it
is retried, what a virtual one is, and where a turn goes once its retries are spent.

**7.1.2** A virtual nous's name MUST NOT name a harness.

**7.1.3** `tries` is the number of times a failed turn is tried again at the nous before its
`then`.

**7.1.4** `policy` is the wait between those tries.

**7.1.5** `timeout` is the number of seconds for which trying again MAY go on, 0 meaning no limit.

**7.1.6** `graph` MUST be present for a virtual nous and absent for a concrete one.

**7.1.7** `then` is the graph a turn is walked through once the nous's tries are spent, absent for
none.

**7.1.8** A nous graph (`/$defs/graph`) is one nous, a list of nous each tried once the one before
it has failed, or a table of `start`, the id of the node a walk begins at, and `nodes`, from each
node's id to its node.

**7.1.9** A node (`/$defs/node`) is either a use node, holding `use`, a nous, or a balance node,
holding `balance`, a strategy (Section 4.11.4.7 of [CONCEPTS]), `among`, from each nous it picks out of
to its weight, and `spread`.

**7.1.10** A node's edges MUST be `on`, from a fault class (Section 4.2.12 of [CONCEPTS]) or `*` to the
id of a node, and `next`, which MUST mean the same as `on` with `*` alone.

**7.1.11** A writer MUST write a graph that is a list of use nodes each with only a `*` edge to the
next as that list, and as one nous where it holds one node.

### 7.2. Reading and writing

**7.2.1** An entry whose name does not name a nous of an existing harness or a virtual nous, whose
graph or `then` is not a nous graph Section 4.11.4.9 of [CONCEPTS] allows, that is concrete with a
`graph` or virtual without one, or that is concrete with `tries` of 0 and no `then`, MUST be
ignored when read.

**7.2.2** A `tries` or `timeout` that is not a finite number MUST be read as 0, and a negative one
as 0; a `policy` that names none MUST be read as `exponential-jitter`.

**7.2.3** A write of a nous MUST be refused where Section 7.2.1 would ignore the nous, where its graph or
`then` names a virtual nous no entry has, or where nous would name one another round.

**7.2.4** A virtual nous that another entry's graph or `then` names MUST NOT be removed, and
renaming a virtual nous MUST rename it in every graph and `then` that names it.

**7.2.5** Where the settings file holds the key `fallbacks` (`/properties/fallbacks`), hmz MUST read
each of its entries as the entry of `spec` with `then` the list `to`, where `nous` holds no entry
of that name, and the next write of `nous` MUST remove the key `fallbacks`.

## 8. Added Harnesses

**8.1** `clis` (`/properties/clis`) maps the name of a harness a user added to the command that
starts it, or to a table of `command`, `hosts` and `state` (`/$defs/cli`).

**8.2** `command` is the command that starts the harness, speaking the Agent Client Protocol.

**8.3** `hosts` lists the hosts the harness MAY reach while a flow's permission has `network`
false.

**8.4** `state` lists the paths the harness MAY write beyond what a flow's permission gives
(Section 4.14.1.8 of [CONCEPTS]).

**8.5** An entry that is not valid under `/$defs/cli` MUST be ignored when read.

**8.6** A write of an added harness MUST keep the `hosts` and `state` the entry already has.

## 9. Runtimes

### 9.1. Layout

**9.1.1** `runtimes` (`/properties/runtimes`) maps a backend, one of `ssh`, `docker`, `swarm`,
`apple-container` and `slurm`, to a table from a runtime's name to its fields.

**9.1.2** A runtime's backend and name MUST be the keys it is written under, whatever its fields
say.

**9.1.3** An entry that is not valid under the schema of its backend, or that breaks a clause of
Section 9.2 or Section 13, MUST be ignored when read.

**9.1.4** A write of a runtime MUST be refused for any reason for which Section 9.1.3 ignores one.

**9.1.5** A runtime written with the field `affinity`, a list, MUST be read as though its `harness`
were the first entry of that list, `self` read as `env`, and as though it had no `harness` where
that list is empty; the next write of it MUST NOT have `affinity`.

### 9.2. Fields of every backend

**9.2.1** `workdir` names the directory an env on the runtime works in when its env spec gives
none.

**9.2.2** `fallback` lists the runtimes tried in order when the runtime cannot hold an env; it MUST
NOT name the runtime itself.

**9.2.3** The references `docker:local`, `swarm:local` and `apple-container:local` in `fallback`
MUST mean docker's default daemon here, the swarm this machine manages and this Mac's Apple
containers, where no runtime of that backend is written as `local`.

**9.2.4** `harness` names where the harness of an agent whose env is on the runtime runs (Section 6
of [CONCEPTS]); it MUST NOT name the runtime itself as a runtime reference.

**9.2.5** `made` says whether the runtime was typed in or, for an ssh runtime alone, imported from
the ssh configuration.

**9.2.6** `memory` is a number of bytes; `cpus`, `memory` and every field whose name begins with
`max_` take 0 to mean no limit.

### 9.3. Fields of each backend

**9.3.1** An ssh runtime (`/properties/runtimes/properties/ssh`) reaches its machine by `alias`,
a `Host` of the ssh configuration, else by `host`; `port` 0 means the port of the ssh
configuration, `config` names an ssh configuration file read in place of the user's own, and
`options` holds ssh options by keyword.

**9.3.2** A docker runtime (`/properties/runtimes/properties/docker`) reaches the docker daemon its
`endpoint` names: `local`, a Unix socket, a TCP address, an ssh destination, `ssh:<name>` naming an
ssh runtime, or `context:<name>` naming a docker context; `tls_dir` names the directory holding
`ca.pem`, `cert.pem` and `key.pem`.

**9.3.3** Where a docker runtime's `container` is set, every env on it MUST be made in that running
container, and `exec_user`, `exec_env` and `exec_wrapper` say whom, with which variables and under
which program every command in it runs.

**9.3.4** A swarm runtime (`/properties/runtimes/properties/swarm`) reaches a manager of the swarm
through `endpoint`, as a docker runtime does; `nodes` maps a node's host name to the name of an
ssh runtime or an ssh destination `[<user>@]<host>[:<port>]` that reaches it.

**9.3.5** An Apple container runtime (`/properties/runtimes/properties/apple-container`) has the
fields the schema names for it and no other.

**9.3.6** A Slurm runtime's (`/properties/runtimes/properties/slurm`) `python` MUST be accepted and
MUST NOT be used; `via` says how a command reaches the job, and `max_wait` is a number of seconds.

## 10. Backups

**10.1** `backup.targets` (`/properties/backup/properties/targets`) lists the git repositories
epics are backed up to (Section 11 of [CONCEPTS]).

**10.2** A target's `url` MUST be a URL git can push to with this machine's own credentials.

**10.3** A target's `branch` defaults as Section 11.3.1.4 of [CONCEPTS] states.

**10.4** A target's `policies` say when an epic is backed up without being asked; the empty list
means backing up on request alone.

**10.5** A target's `every` is the interval of Section 11.3.1.5 of [CONCEPTS] as a number of minutes.

**10.6** `backup.defaults` lists the names of the targets an epic is backed up to when it is
started without naming any.

**10.7** A target that is not valid under `/$defs/target` MUST be ignored when read, and a later
target with the name of an earlier one MUST be ignored.

**10.8** A default that names no target MUST be ignored when read.

**10.9** A write of `backup` MUST be refused, writing nothing, where a target is not valid, two
targets share a name, or a default names no target.

**10.10** Every process that starts an epic MUST read `backup` as the epic starts.

## 11. Account References

**11.1** The settings file MUST NOT hold the credentials of any account.

**11.2** An account MUST be referred to in the settings file only by its name after an `@` in an
agent spec or a concrete nous, in `workspaces.<path>.flows.<flow>.agents`,
`workspaces.<path>.chat.agent`, `ai_chan` and `nous`.

**11.3** A reference to an account that does not exist MUST be refused when an epic is started with
it (Section 3.7.7 of [HMZ-EXEC]), and MUST NOT make the settings file unreadable.

## 12. Writers

**12.1** hmz MUST write each key of the following table only in the circumstances its row names;
a key the table does not name hmz MUST NOT write:

| Key path | Written when |
| --- | --- |
| `enable_sentry` | the user answers whether hmz sends error reports (Section 12 of [CONCEPTS]), on the settings of the terminal interface, of the page or of `hmz settings` ([HMZ-SETTINGS]) |
| `details` | the user sets it on the settings of the terminal interface, of the page or of `hmz settings` |
| `ai_chan` | an Ai-chan conversation is made (Section 5.3.2) |
| `every_epic` | the user switches the list of epics of the terminal interface between this workspace and this machine |
| `notifications` | the user sets it on the notifications page of the terminal interface |
| `daemons` | the user adds, renames, pairs or removes a daemon, and a daemon of `id` `""` is first reached over a trusted route |
| `spelling` | every write (Section 4.3.6) |
| `listen`, `ice_servers` | the user sets them on the settings of the page or of `hmz settings` |
| `easytier` | the user adds, changes or removes an EasyTier entry, and a write of `daemons` carries an earlier release's entry over (Section 5.6.8) |
| `chat.prefer`, `harness_sessions` | the user sets them on the settings of the terminal interface, of the page or of `hmz settings` |
| `tui` | the user sets the theme, the appearance or the language of the terminal interface |
| `workspaces.<path>` | the web interface opens a workspace by its path (Section 6.1.4), and the user removes the workspace's settings (Section 6.1.8) |
| `workspaces.<path>.flow`, `workspaces.<path>.flows.<flow>` | a flow's setup is saved (Section 6.3) |
| `workspaces.<path>.chat.agent` | a chat is started, or a chat's agent is changed, through an interface (Section 6.1.10) |
| `nous` | the user adds, changes, renames or removes a nous |
| `clis` | the user adds or removes a harness, and an entry is corrected on reading (Section 8) |
| `runtimes` | the user adds, changes, imports or removes a runtime |
| `backup` | the user sets the backup targets or the defaults |

**12.2** hmz MUST NOT write `sandbox` or `envs` (Section 5.11.1, Section 5.12.1).

## 13. Constraints Beyond the Schema

**13.1** The following constraints are part of what a valid settings file is, and the schema does
not state them:

1. `easytier.<x>.secret` holds at least 16 bytes in UTF-8 (the schema states a lower bound of 4
   characters).
2. Every key of `workspaces` is an absolute path with every symbolic link resolved.
3. No two entries of `daemons` have one `name`, and no two entries of `backup.targets` have one
   `name`.
4. Every name in `backup.defaults` is the `name` of an entry of `backup.targets`.
5. A runtime's `fallback` does not name the runtime itself, and its `harness` does not name the
   runtime itself.
6. Every virtual nous a `graph` or `then` names is a key of `nous`, no nous names itself through a
   chain of `graph` and `then`, and every `start`, `on` and `next` of a graph names a node of that
   graph.
7. A concrete nous has no `graph` and a virtual nous has one; a concrete nous with `tries` 0 has a
   `then`.
8. A key of `nous` without `/` names no harness, and a key with `/` is a concrete nous of an
   existing harness.
9. A `fallback` reference `ssh:<name>` and a docker `endpoint` `ssh:<name>` name an ssh runtime of
   this file.
10. A daemon's `routes` each match the grammar of routes of [NETWORK], and each entry of `listen`
    the grammar of listener specs of [NETWORK]; the schema checks the scheme alone.
11. The values of `params` validate through the flow's params model.
12. Outside `runtimes`, a value the schema types `integer` is a TOML integer; within `runtimes`, a
    TOML float with no fractional part is also accepted where the schema types `integer`, and a
    boolean is never accepted where the schema types a number.

## 14. Security Considerations

This section states no requirement of its own. It names the properties stated elsewhere in this
document on which the security of a user's machine and work depends.

- **Credentials.** The settings file holds no credential of an account (Section 11.1). It does hold
  the EasyTier secrets (Section 5.10), the credentials of TURN servers (Section 5.9), and any
  credential a user wrote into a backup target's `url` (Section 10.2); a file a write creates has
  mode `0600` (Section 4.3.4).
- **Exposure.** `listen` opens listeners beyond the daemon's socket, and `envs.paired_terminals`
  gives paired devices a terminal in an environment (Section 5.8, Section 5.12); hmz writes the
  second never, and the first only on the user's word (Section 12).
- **Confinement.** `sandbox` chooses how a grant is held and which harnesses hold it themselves;
  hmz never writes it (Section 5.11).
- **Pinning.** `daemons.<x>.id` is the daemon id a client pins; an entry without one is dialled only
  over a trusted route (Section 5.6.4, Section 5.6.5).

## 15. References

### 15.1. Normative References

- **[RFC2119]** Bradner, S., "Key words for use in RFCs to Indicate Requirement Levels", BCP 14, RFC
  2119, March 1997, <https://www.rfc-editor.org/info/rfc2119>.
- **[RFC8174]** Leiba, B., "Ambiguity of Uppercase vs Lowercase in RFC 2119 Key Words", BCP 14, RFC
  8174, May 2017, <https://www.rfc-editor.org/info/rfc8174>.
- **[RFC6901]** Bryan, P., Ed., Zyp, K., and M. Nottingham, Ed., "JavaScript Object Notation (JSON)
  Pointer", RFC 6901, April 2013, <https://www.rfc-editor.org/info/rfc6901>.
- **[TOML]** Preston-Werner, T., et al., "TOML v1.0.0", January 2021,
  <https://toml.io/en/v1.0.0>.
- **[JSON-SCHEMA]** Wright, A., Andrews, H., Hutton, B., and G. Dennis, "JSON Schema: A Media Type
  for Describing JSON Documents", draft-bhutton-json-schema-01, June 2022,
  <https://json-schema.org/draft/2020-12>.
- **[CONCEPTS]** "The Humanize Protocol: Core Concepts and Functional Behaviour", [`concepts.md`](../concepts.md).
- **[HMZ-CHAT]** "The Humanize Protocol: the command `hmz chat`",
  [`../cli/hmz-chat.1.md`](../cli/hmz-chat.1.md).
- **[HMZ-EXEC]** "The Humanize Protocol: the command `hmz exec`",
  [`../cli/hmz-exec.1.md`](../cli/hmz-exec.1.md).
- **[HMZ-SETTINGS]** "The Humanize Protocol: the command `hmz settings`",
  [`../cli/hmz-settings.1.md`](../cli/hmz-settings.1.md).
- **[TUI]** "The Humanize Protocol: Terminal Interface", [`tui/tui.md`](../tui/tui.md).
- **[WEB]** "The Humanize Protocol: Web Interface", [`web/web.md`](../web/web.md).
- **[FILES]** "The Humanize Protocol: Files", [`files.md`](files.md).
- **[ENVIRONMENT]** "The Humanize Protocol: Environment", [`environment.md`](environment.md).
- **[NETWORK]** "The Humanize Protocol: Network", [`network.md`](network.md).
