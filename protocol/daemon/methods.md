# The Humanize Protocol: Daemon Methods

## Abstract

This document specifies every RPC method the hmz daemon serves and every notification it sends, as
a client sees them over a session of [RPC]: the methods of each namespace, their parameters,
results and refusals, the messages of an epic subscription, and every obligation of the daemon and
its hosts that a client observes.

## Status of This Document

This document is one of the documents of the Humanize Protocol, which README lists. It is
normative. It is cited by the tag [METHODS].

## Table of Contents

- [1. Introduction](#1-introduction)
- [2. Terminology](#2-terminology)
- [3. Parameters common to methods](#3-parameters-common-to-methods)
- [4. Hosts](#4-hosts)
  - [4.1. General](#41-general)
  - [4.2. `hosts.list`, `hosts.running` and `hosts.open`](#42-hostslist-hostsrunning-and-hostsopen)
  - [4.3. `hosts.status`, `hosts.detach` and `hosts.stop`](#43-hostsstatus-hostsdetach-and-hostsstop)
  - [4.4. Status](#44-status)
- [5. Attaching to a host](#5-attaching-to-a-host)
  - [5.1. `epic.attach`](#51-epicattach)
  - [5.2. Replies](#52-replies)
  - [5.3. Order](#53-order)
  - [5.4. Leaving](#54-leaving)
- [6. Calls to an epic](#6-calls-to-an-epic)
  - [6.1. General](#61-general)
  - [6.2. `epic.start`](#62-epicstart)
  - [6.3. `epic.say`](#63-epicsay)
  - [6.4. `epic.answer`](#64-epicanswer)
  - [6.5. `epic.stop` and `epic.force`](#65-epicstop-and-epicforce)
  - [6.6. `epic.afk`, `epic.claim` and `epic.release`](#66-epicafk-epicclaim-and-epicrelease)
  - [6.7. `epic.board`](#67-epicboard)
  - [6.8. `epic.aside` and `epic.unaside`](#68-epicaside-and-epicunaside)
  - [6.9. `epic.status`, `epic.detach` and `epic.quit`](#69-epicstatus-epicdetach-and-epicquit)
  - [6.10. `epic.face`](#610-epicface)
- [7. Messages](#7-messages)
  - [7.1. Attaching](#71-attaching)
  - [7.2. History records](#72-history-records)
  - [7.3. Snapshots](#73-snapshots)
  - [7.4. `gone`](#74-gone)
  - [7.5. Messages to one client](#75-messages-to-one-client)
- [8. Semantics a client observes](#8-semantics-a-client-observes)
  - [8.1. Lines](#81-lines)
  - [8.2. Claims and questions](#82-claims-and-questions)
  - [8.3. Away](#83-away)
- [9. Limits](#9-limits)
- [10. Lifecycle](#10-lifecycle)
  - [10.1. The daemon](#101-the-daemon)
  - [10.2. Hosts](#102-hosts)
  - [10.3. Idle hosts](#103-idle-hosts)
  - [10.4. Closing a host](#104-closing-a-host)
  - [10.5. Failures](#105-failures)
  - [10.6. Folding a chat](#106-folding-a-chat)
- [11. Sessions, pairing and devices](#11-sessions-pairing-and-devices)
  - [11.1. `session.*` and `rpc.discover`](#111-session-and-rpcdiscover)
  - [11.2. `pair.*`](#112-pair)
  - [11.3. `devices.*`](#113-devices)
- [12. Side questions](#12-side-questions)
  - [12.1. General](#121-general)
  - [12.2. `btw.list`](#122-btwlist)
  - [12.3. `btw.ask`](#123-btwask)
  - [12.4. `btw.leave`](#124-btwleave)
- [13. Epics written down](#13-epics-written-down)
  - [13.1. `runs.list`](#131-runslist)
  - [13.2. Epic rows](#132-epic-rows)
  - [13.3. `runs.get`](#133-runsget)
  - [13.4. Traces, timelines and bundles](#134-traces-timelines-and-bundles)
  - [13.5. `runs.backup`](#135-runsbackup)
  - [13.6. `runs.import`](#136-runsimport)
  - [13.7. `files.*`](#137-files)
  - [13.8. `backups.*`](#138-backups)
  - [13.9. `runs.usage`](#139-runsusage)
- [14. Flows, workspaces and paths](#14-flows-workspaces-and-paths)
  - [14.1. `flows.list`](#141-flowslist)
  - [14.2. `flows.get`](#142-flowsget)
  - [14.3. `flows.backends`](#143-flowsbackends)
  - [14.4. `flows.setup` and `flows.fork`](#144-flowssetup-and-flowsfork)
  - [14.5. `workspaces.*`](#145-workspaces)
  - [14.6. `flowverses.*`](#146-flowverses)
  - [14.7. `paths.*`](#147-paths)
  - [14.8. `flows.check`](#148-flowscheck)
- [15. Settings](#15-settings)
  - [15.1. `settings.*`](#151-settings)
  - [15.2. `accounts.*`](#152-accounts)
  - [15.3. `nous.*`](#153-nous)
  - [15.4. `runtimes.*`](#154-runtimes)
  - [15.5. `easytier.*`](#155-easytier)
- [16. Notices](#16-notices)
  - [16.1. Notices](#161-notices)
  - [16.2. `notices.*`](#162-notices)
- [17. Reach](#17-reach)
  - [17.1. General](#171-general)
  - [17.2. Annotations](#172-annotations)
  - [17.3. Refusals](#173-refusals)
  - [17.4. Answers filtered](#174-answers-filtered)
  - [17.5. Ai-chan conversations](#175-ai-chan-conversations)
- [18. Ai-chan conversations](#18-ai-chan-conversations)
  - [18.1. General](#181-general)
  - [18.2. `aichan.create`](#182-aichancreate)
  - [18.3. `aichan.list`](#183-aichanlist)
  - [18.4. `aichan.forget`](#184-aichanforget)
  - [18.5. Ai-chan hosts](#185-ai-chan-hosts)
  - [18.6. Scoped links](#186-scoped-links)
  - [18.7. `aichan.rename`](#187-aichanrename)
- [19. Envs of an epic](#19-envs-of-an-epic)
  - [19.1. General](#191-general)
  - [19.2. `hosts.env.list`](#192-hostsenvlist)
  - [19.3. `hosts.env.read`](#193-hostsenvread)
  - [19.4. `hosts.env.write`](#194-hostsenvwrite)
  - [19.5. `hosts.env.exec`](#195-hostsenvexec)
  - [19.6. `hosts.env.grep`](#196-hostsenvgrep)
- [20. Environments](#20-environments)
  - [20.1. General](#201-general)
  - [20.2. The snapshot `envs`](#202-the-snapshot-envs)
  - [20.3. Files](#203-files)
  - [20.4. Terminals](#204-terminals)
  - [20.5. Git](#205-git)
- [21. Chats](#21-chats)
  - [21.1. `chat.start`](#211-chatstart)
  - [21.2. `chat.say`](#212-chatsay)
  - [21.3. `chat.commands`](#213-chatcommands)
  - [21.4. `chat.set`](#214-chatset)
  - [21.5. `chat.list` and `chat.get`](#215-chatlist-and-chatget)
  - [21.6. `chat.stop`](#216-chatstop)
  - [21.7. `chat.rename`, `chat.agent`, `chat.fork`, `chat.archive`, `chat.unarchive`, `chat.backup` and `chat.delete`](#217-chatrename-chatagent-chatfork-chatarchive-chatunarchive-chatbackup-and-chatdelete)
  - [21.8. `chat.harness.list`, `chat.harness.get` and `chat.harness.adopt`](#218-chatharnesslist-chatharnessget-and-chatharnessadopt)
  - [21.9. `chat.move`](#219-chatmove)
- [22. Security Considerations](#22-security-considerations)
- [23. References](#23-references)
  - [23.1. Normative References](#231-normative-references)

## 1. Introduction

Every interface of hmz is a client of a daemon, over the carriers, sessions and frames of [RPC].
This document states what each method of the daemon does; [OPENRPC] lists the same methods with the
JSON Schema of each parameter and result. The internal structure of the daemon and of its hosts is
not governed by this document.

The following are out of scope of this document and are specified where cited:

- Carriers, session security, frames, `session.hello`, error codes, idempotency, subscriptions and
  file chunks as such: [RPC].
- The files of the daemon directory as files on disk, and their cleanup: Section 7 of [DAEMON-FILES].
- The files an epic writes, `host.log` among them: Section 6 of [DAEMON-FILES].
- What a flow, a chat and a side question do beyond what is carried here: Section 3, Section 8 and
  Section 18 of [DAEMON-AGENTS].
- How each client shows what these methods answer: the documents of each client.

The key words "MUST", "MUST NOT" and "MAY" in this document are to be interpreted as described in
BCP 14 [RFC2119] [RFC8174] when, and only when, they appear in all capitals, as shown here.

The conventions for numbering and citation are those of README.

## 2. Terminology

**2.1** Every term of [CONCEPTS] and of [RPC] MUST carry the meaning given there.

**2.2** **Daemon directory**: the machine directory `<mdir>` of Section 7.2.2 of [DAEMON-FILES].

**2.3** **Socket**: the socket of Section 3.2.6 of [RPC].

**2.4** **Daemon record**: the daemon record of Section 3.2.6 of [RPC].

**2.5** **Workspace path**: a workspace directory as an absolute path with every symbolic link
followed. Two spellings of one directory are one workspace path.

**2.5.1** **Folderless**: a workspace path is folderless (Section 2.3.4 of [CONCEPTS]) where
it is a directory of `<state>/nofolder/`, or one Section 4.17.3 of [DAEMON-FILES] names as an
earlier release made it (Section 4.17 of [DAEMON-FILES]).

**2.6** **Host key**: the text, carried by the parameter `slot`, naming one host of a workspace:
`""` for the workspace's own host, `chat:` followed by 1 to 32 lowercase hexadecimal digits for the
host of one chat, `ai:` followed by 1 to 32 lowercase hexadecimal digits for the host of one Ai-chan
conversation, or `exec:` followed by 1 to 32 lowercase hexadecimal digits for the host of one `hmz
exec`.

**2.7** A **host** is what holds the epics of one workspace, of one chat of a workspace, of one
Ai-chan conversation, or of one epic `hmz exec` started, for every client attached to them
(Section 2.2 of [DAEMON]); each host key of a workspace names one host, which a client reaches
only through the daemon. A **workspace host**, a **chat host**, an **Ai-chan host** and an **exec
host** are the hosts of the host keys `""`, `chat:<hex>`, `ai:<hex>` and `exec:<hex>`.

**2.8** **Epic subscription**: the subscription `epic.attach` opens (Section 5.8 of [RPC]); one
epic subscription is one attached client.

**2.9** **Call to an epic**: a method of Section 6, which names an epic subscription in `sub`.

**2.10** **Reply**: what a host answers one call to an epic: its fields where it carries it out,
or `why`, one sentence, where it refuses it.

**2.11** **Message**: one JSON object an epic subscription carries, naming its kind in its field
`type`.

**2.12** **Client id**: the text `c<n>` a host gives one attached client, `n` counting from 1
per host and never reused.

**2.13** **History record**: a message that carries the field `seq` (Section 7.2).

**2.14** **Snapshot**: a message without `seq` that says how one thing stands now (Section 7.3).

**2.15** **Epic number**: the number a host gives each epic it starts, counting from 1 per host.

**2.16** An epic name (Section 3.2.3 of [CONCEPTS]) MUST be written as Section 6.2.2 of
[DAEMON-FILES] states.

**2.17** **Epic row**: the JSON object Section 13.2 defines.

**2.18** **Notice**: the JSON object Section 16.1 defines.

**2.19** **Reach**: the reach of an Ai-chan conversation (Section 13.5 of [CONCEPTS]) that a
session carries (Section 17).

**2.20** **Scoped link**: the socket on which the daemon admits the session of one Ai-chan
conversation, held to its reach (Section 3.8 of [RPC]).

**2.21** **Env spec**: the text naming the environment of one role, of the grammar of environment
specifications ([CONCEPTS]), without the `<role>=` that names the role before it; a directory of
this machine is written `local/<workdir>`.

**2.22** **Face**: one self-contained HTML document a flow makes known to its host to draw the
questions of one outworlder session, named by `hash`, the SHA-256 of its HTML as UTF-8 in lowercase
hexadecimal, and by `title`. An answer given through a face MUST be taken as every other answer is
(Section 6.4).


## 3. Parameters common to methods

**3.1** A method MUST take exactly the parameters its paragraph and [OPENRPC] list, with the
stated types and defaults; a parameter not sent MUST take its default, and one sent that the method
does not take MUST be refused as Section 5.6.3 of [RPC] states.

**3.2** `workspace` MUST name a **workspace** by an absolute path of the daemon's machine, `~`
expanded there; one that is not absolute after that MUST be refused 400, `Say the workspace as a
whole path, not <workspace>.`, and one naming no directory 404, `There is no directory <path>.`,
except where a method states the workspace need not exist or that it reads an epic of a workspace
since removed. A method that names a host by `workspace` and `slot` and MUST NOT start one -- those
of Section 4 but `hosts.open`, of Section 19, `btw.list`, `btw.leave`, `chat.say`,
`chat.commands`, `chat.set`, `chat.move` and `chat.stop` -- MUST NOT refuse a `workspace` for
naming no directory: it MUST answer as it does for the host that holds it, or for none. Nor MUST
`epic.attach` refuse one where a host of that `workspace` and `slot` is held already. A folderless
`workspace` naming no directory MUST NOT be refused 404: the daemon MUST make its directory again,
empty, with mode `0700`.

**3.3** `slot` absent or `""` MUST mean the workspace's own host; one that is not a host key, nor
`chat:` or `exec:` alone where Section 5.1.2 or Section 21.1.1 permits it, MUST be refused 400,
`<slot> is not a slot.`

**3.4** `idem` MUST be taken by every write as Section 5.7 of [RPC] states.

**3.5** `here` MUST be a directory a client calls its own -- the directory it was started in --
which a method that takes it orders first; it MUST NOT be read as a
workspace written down.

## 4. Hosts

### 4.1. General

**4.1.1** The methods of Section 4 but `hosts.open` MUST NOT start a host, and a call that names a
workspace and host key no host holds MUST be refused 404, `no runs are held in <workspace>`, with `
for <slot>` appended where `slot` is not `""`.

**4.1.2** A call of Section 4 MUST NOT count as a client attached to the host.

### 4.2. `hosts.list`, `hosts.running` and `hosts.open`

**4.2.1** `hosts.list` MUST be answered `{"held": [...]}`, one entry per host taken on, in the
order taken on, each with `pid`, `workspace`, `started` and `slot`.

**4.2.2** `hosts.running` MUST answer `running`, holding, for every host whose epic or chat is
going or stopping, `state`, `run`, `kind`, `flow`, `epic`, `chat`, `task` and, of a chat or an
Ai-chan conversation, `turn` from its status, each with `workspace`, `slot` and `asking` (the
questions it waits on, each `<run>:<question>`).

**4.2.3** `hosts.open` `{workspace, slot}` MUST start the host of that workspace and host key where
none is, as `epic.attach` does (Section 5.1.2 to Section 5.1.4), MUST NOT attach to it, and MUST
be answered with its host-process keys (Section 4.4.2) and `slot`.

### 4.3. `hosts.status`, `hosts.detach` and `hosts.stop`

**4.3.1** `hosts.status` `{workspace, slot}` MUST be answered with the host's own `pid`,
`workspace`, `slot`, `started`, `kind` (`"host"`) and `protocol`, and every key of Section 4.4.

**4.3.2** `hosts.detach` `{workspace, slot}` MUST let every attached client go with `gone` `let
go`, leave every epic running, and be answered `{"let_go": <n>}`, `n` the number let go.

**4.3.3** `hosts.stop` `{workspace, slot}` MUST be a write, MUST be answered `{}` before anything
else happens, and the host MUST then close as Section 10.4 states.

### 4.4. Status

**4.4.1** The status of a host MUST carry the keys of the following list, and a client MUST read
an absent `turn` as the host holding neither a chat nor an Ai-chan conversation.

- `attached`: Integer: the clients attached.
- `clients`: `[{client, name, kind}]`, one per client attached.
- `slot`: The host's host key.
- `state`: `running`, `stopping` or `idle`.
- `run`: The epic number of the epic going, else stopping, else the last; `0` for none. A chat
  on a host is numbered as an epic is.
- `epic_kind`: What that is: `flow` for an epic, `chat` for a chat (Section 17 of [DAEMON-AGENTS]), or `""`
  for none; `hosts.running` answers it as `kind`.
- `flow`: That epic's flow as named, or `""`, as it is for a chat.
- `epic`: That epic's directory name, `""` before it has one and for a chat.
- `chat`: That chat's name (Section 8.1.12 of [CONCEPTS]), `""` before it has one and for an epic.
- `task`: That epic's task or that chat's first message, or `""`.
- `pending`: `[{question, role, text, mode}]`: every question waiting on a person.
- `ended`: How the last epic or chat to end on this host ended, `{how, why, epic, chat, at, run,
  flow, task}`, `at` in Unix seconds; `null` before one has ended.
- `turn`: Of a chat or an Ai-chan conversation only: `running` while its agent answers, `done`
  between turns and once it is over.
- `env`: Of a chat or an Ai-chan conversation only: the env its assistant works in, as an env spec
  (Section 2.21), where it was started in one or moved to one; `""` otherwise.
- `budget`, `usage`: The epic going's budget and spending as JSON, an infinite limit as the text
  `"Infinity"`; `null` while stopping or idle.
- `flows`: The canonical refs of the flow calls in progress.
- `calls`: `[{ref, name, depth, seconds, id, parent}]`, oldest first; `seconds` rounded to 0.001;
  `parent` the index of the calling entry, or `null`.

**4.4.2** The host-process keys are `pid`, `workspace`, `started`, `kind` and `protocol`.

**4.4.3** Where a host does not answer for its status, the daemon MUST answer with the
host-process keys of its `hosts.list` entry, `attached` `0`, `flows` `[]` and `calls` `[]`.

## 5. Attaching to a host

### 5.1. `epic.attach`

**5.1.1** `epic.attach` MUST take `workspace`, `slot`, `replay` (default `true`), `since`
(`{epoch, seq}` or `null`), `figures` (default `false`) and `scratch` (default `false`), MUST attach
the session to that host as one client, and MUST be answered with `sub`, `client` (the client's
client id), `workspace` and `slot`.

**5.1.2** `epic.attach` MUST start the workspace's own host where none is; with `slot` `chat:` or
`exec:` alone it MUST make a new host key of that kind, start its host and attach to it.

**5.1.3** `epic.attach` with `scratch` `true` MUST, in place of `workspace`, make a new folderless
workspace, `<state>/nofolder/<random>/` (Section 4.17 of [DAEMON-FILES]), for one epic or one chat
alone, and attach to the host of `slot` there.

**5.1.4** `epic.attach` naming a chat or exec host key whose host has gone MUST be refused 409,
`This chat has folded away.` for a chat and `This epic has ended.` for an exec host key; one naming
an `ai:` host key MUST be as Section 18.5.2 states.

**5.1.5** A host MUST name a client by the `name` of `session.hello` where it is not `""`, else
`<user>@<kind>`, `<user>` being the setting `name` (Section 5.21 of [DAEMON-SETTINGS]) where it is
not empty, else the login name, else `somebody`; a name already attached MUST become `<name>#2`, `<name>#3` and on. The client's
kind MUST be the `kind` of `session.hello`.

**5.1.6** `epic.attach` MUST be refused 409 with `the frontend went while it was saying hello`
where the session closed meanwhile, and `this host has closed` once the host is closed.

**5.1.7** One session MAY hold any number of epic subscriptions, of one host or of any number of
hosts.

### 5.2. Replies

**5.2.1** Every call to an epic MUST be answered with exactly one reply, as a result where the
host carries it out and as the error 409 with its `why` where it refuses it, but where its paragraph
states another code.

**5.2.2** A call to an epic that fails for any other reason MUST be refused with the text of the
failure, or the name of its type where the text is empty.

**5.2.3** A host MUST give every client the same answer and the same refusal, in the same words,
to the same call in the same state.

**5.2.4** A call naming a subscription that has ended MUST be refused 410.

### 5.3. Order

**5.3.1** A host MUST carry out the calls of one client in the order sent, except `epic.aside`
and the calls to an environment (Section 20), which MUST be carried out apart from that order so
that no other call waits on them.

**5.3.2** A host MUST NOT let a call of one client delay the calls or messages of another.

### 5.4. Leaving

**5.4.1** A client leaves by `epic.detach` `{sub}`, or by its session closing; the host MUST
then send it `gone` `let go` where its session is open, MUST release every role it claimed, and MUST
close every aside it opened.

**5.4.2** A client leaving MUST NOT stop any epic.

## 6. Calls to an epic

### 6.1. General

**6.1.1** Each call to an epic MUST take `sub` and exactly the fields its subsection lists, with
the stated types and defaults; a field not sent MUST take its default.

**6.1.2** `epic.start`, `epic.say`, `epic.answer`, `epic.stop`, `epic.force`, `epic.afk`,
`epic.claim`, `epic.release`, `epic.board` and `epic.quit` MUST be writes. `epic.face` MUST be a
read.

### 6.2. `epic.start`

**6.2.1** `epic.start` MUST take `flow` (text, required: a flow reference, [CONCEPTS]), `task`
(text, `""`), `agents` (object of role to agent spec, `{}`), `envs` (object of role to environment
spec, `{}`), `params` (object, `null` for the flow's defaults), `budget` (a `Budget` as JSON,
`null`), `profile_flow` (boolean, `false`), `profile_environment` (boolean, `false`), `resume`
(`false`, `true`, or the text of an epic directory, `false`), `backup` (list of target names, `null`
for the defaults) and `remember` (boolean, `false`).

**6.2.2** `epic.start` MUST check the epic as `flows.check` does (Section 14.8), then start it
in the host's workspace, and MUST be answered with `run`, its epic number, `slot` and `workspace`;
a text value of `params` MUST be handed to the flow unchanged, to be read as the type the flow
declares for that parameter (Section 5.3 of [DAEMON]).

**6.2.3** `epic.start` with `remember` `true` MUST first check what the flow is started with as
`flows.setup` checks it (Section 14.4), before the host is asked, and MUST write it as the
workspace's set-up of that flow, as `flows.setup` does, only once the host has taken the start; a
refused start MUST leave the set-up as it was.

**6.2.4** `epic.start` MUST be refused with `a flow to start is named` for a missing `flow`;
`backup is a list of backup target names` for a `backup` that is not one; `this host has closed`; `a
flow is already running` while an epic is going; `a flow is already starting` while another start is
under way; `a chat is started with chat.start` on a chat host (Section 21.1); `an exec host runs
one epic` on an exec host that has started one; `an Ai-chan host runs its own conversation` on an
Ai-chan host; and with the refusal of Section 14.8.3 for everything `flows.check`
refuses.

**6.2.5** An epic that is stopping MUST NOT prevent `epic.start`.

### 6.3. `epic.say`

**6.3.1** `epic.say` MUST take `text` (text, required, not empty) and `to` (text, `""`), and MUST
route the line as Section 8.1 states.

**6.3.2** `epic.say` MUST be refused with `a line says something` for an empty `text`; `no flow is
running to say it to` while no epic is going, a stopping epic included; and `<role> is <name>'s`
where `to` is `outworlder:<role>` and another client claims `role`.

### 6.4. `epic.answer`

**6.4.1** `epic.answer` MUST take `question` (text, a question id) and exactly one of `text`
(text, not empty) and `value` (any JSON value); a `value` of `null` MUST be read as not sent.

**6.4.2** Where the question has options and `text`, stripped, is a decimal number `n` from 1 to
the number of its options and is not itself an option, the answer MUST be the `n`-th option;
otherwise it MUST be `text`.

**6.4.3** Where the question has a `schema`, the answer MUST be `value`, or `text` read as JSON, and
MUST be taken only where it fits the schema, as the flow's own validation of its schema decides,
which alone decides it; `answered.text` MUST then be the value taken, as JSON text, with the value
of every field its schema marks `"hmz:widget": "secret"` written `***`.

**6.4.4** Where the question has no `schema`, a `value` that is text MUST be read as `text`, and
any other `value` MUST NOT fit.

**6.4.5** An answer that does not fit -- a value the schema refuses, `text` that is not JSON, or a
`value` that is not text where text is asked -- MUST be refused 400 with `the answer does not fit:
<message>`, `<message>` being the `message` of its first error, and with `data` `{"errors":
[{"path": [...], "message": ...}]}`: one entry per error, `path` the keys and indexes from the
value's root to what is wrong, `[]` for the whole value. The question MUST stay waiting.

**6.4.6** `epic.answer` MUST be refused with the first of these that holds: `an answer says
something` where neither `text` nor `value` is sent, or `text` is empty; `an answer is text or a
value, not both`; `already answered by <name>` for a question answered; `no question <id> is
waiting`; `<role> is <name>'s` where another client claims the question's role; and an answer
that does not fit (Section 6.4.5).

### 6.5. `epic.stop` and `epic.force`

**6.5.1** `epic.stop` MUST take no field, MUST interrupt the turn under way and let the flow
unwind, and MUST be refused with `the flow is already stopping: it is closing out the turn it was
in` while one is stopping and `no flow is running, so there is nothing to stop` while none is going.

**6.5.2** `epic.force` MUST take no field, MUST stop the epic going where there is one, MUST close
every session of the stopping epic that has a turn open, and MUST be answered with `closed`, the
number of sessions closed; it MUST be refused with `no flow is running, so there is nothing to stop`
where no epic is going or stopping.

### 6.6. `epic.afk`, `epic.claim` and `epic.release`

**6.6.1** `epic.afk` MUST take `on` (boolean, required) and `role` (text, `""` for every role),
MUST set away as Section 8.3 states, and MUST be refused with `afk is on or off` for an `on` that
is not a boolean and `<role> is <name>'s` for a role another client claims.

**6.6.2** `epic.claim` MUST take `role` (text, required) and `take` (boolean, `false`), MUST claim
the role for this client as Section 8.2 states, and MUST be refused with `a role to claim is
named` and, without `take`, `<role> is <name>'s` for a role another client claims.

**6.6.3** `epic.release` MUST take `role` (text) and MUST be refused with `<role> is not yours to
release` for a role this client does not claim.

**6.6.4** `epic.afk`, `epic.claim` and `epic.release` MUST NOT require an epic to be going, and
`epic.claim` MUST NOT check the role against the flow.

### 6.7. `epic.board`

**6.7.1** `epic.board` MUST take `key` (text) and `value` (text, `""`), and MUST write the line
`key` of the last epic's board as the user, or remove it where `value` is `""`.

**6.7.2** `epic.board` MUST be refused with `this run has no board`, `<key> is not on the board`,
and the board's own refusal where the line is not the user's to change.

### 6.8. `epic.aside` and `epic.unaside`

**6.8.1** `epic.aside` without `side` MUST open a side conversation and be answered with `side`
(`s<n>`) and `forked` (boolean: whether it carries the history of a session).

**6.8.2** `epic.aside` with `key` (`<agent>/<n>`, a session of the last epic) and `fork` (boolean)
MUST open the side conversation on that session: a fork of it where `fork` is `true` and its harness
forks, otherwise a new session of a copy of its agent.

**6.8.3** `epic.aside` with `runs` (the agent spec of a session an earlier epic kept) MUST open a
new session of that agent in the workspace, as the session side copy of Section 18.3.2 of
[DAEMON-AGENTS]; with `runs` and `recall` (the harness's id of that session), `kept` (where that epic
kept it) and `cwd`, it MUST open a fork of that session where `fork` is `true` and its harness forks
it, otherwise a new session of that agent.

**6.8.4** `epic.aside` with a `key` that names no session MUST be refused with `<key> has no
conversation to ask`.

**6.8.5** `epic.aside` with a `runs` that names no agent this host makes MUST be refused with
`<runs> is not an agent that can be made here`.

**6.8.6** `epic.aside` that names neither `key` nor `runs` MUST be refused with `an aside is about
a conversation, or asks an agent`.

**6.8.7** `epic.aside` from a client that has gone MUST be refused with `this frontend has
gone`.

**6.8.8** `epic.aside` with `side` and `prompt` MUST take one turn of that side conversation and
be answered with `answer`, its text stripped.

**6.8.9** `epic.aside` with a `side` this client has not open MUST be refused with `no aside
<side> is open`.

**6.8.10** `epic.aside` with a `side` that is taking a turn MUST be refused with `the aside is
still answering the last question`.

**6.8.11** `epic.unaside` MUST take `side`, MUST close that side conversation, and MUST be refused
with `no aside <side> is open`.

**6.8.12** Every side conversation MUST run inside a confinement of its own that writes nothing
(Section 18.1.3 of [DAEMON-AGENTS]), MUST carry no skills (Section 18.1.4 of [DAEMON-AGENTS]), MUST NOT
be seen by the epic, MUST be answered only to the client that opened it, and MUST NOT write where
any epic keeps its sessions nor into the harness's own home.

**6.8.13** A side conversation MUST be closed by `epic.unaside`, when its client leaves, when an
epic starts on the host, and when the host closes; no message announces side conversations.

### 6.9. `epic.status`, `epic.detach` and `epic.quit`

**6.9.1** `epic.status` MUST be answered with every key of Section 4.4.1.

**6.9.2** `epic.detach` MUST let this client go as Section 5.4 states, and MUST be answered
`{}`.

**6.9.3** `epic.quit` MUST close the host as Section 10.4 states.

### 6.10. `epic.face`

**6.10.1** `epic.face` MUST take `hash` (text, required) and MUST be answered with `html` and
`title`, the face (Section 2.22) of the epic going or the last one whose hash is
`hash`.

**6.10.2** A host MUST keep every face the flow made known to it for as long as it keeps the
history records of that epic (Section 7.2.2).

**6.10.3** `epic.face` MUST be refused 404 with `no face <hash>` where the host keeps no face of
that hash.

## 7. Messages

### 7.1. Attaching

**7.1.1** On `epic.attach`, a host MUST send the new client, before any other message and with
no other message between them: `welcome`; every history record kept, oldest first, unless `replay`
is `false`, or those Section 5.8.4 of [RPC] states where `since` is given; every snapshot, in the
order `clients`, `claims`, `away`, `run`, `sessions`, `calls`, `waiting`, `pending`, `usage`,
`board`, `envs`; and `live`.

**7.1.2** After `live`, a host MUST send each history record and each changed snapshot as it
happens.

**7.1.3** `welcome` MUST carry `client`, `name`, `kind`, `workspace`, `slot`, `pid` (the host's
process), `protocol` and `epoch`, a text naming this life of the host, made afresh each time a host
starts.

**7.1.4** `live` MUST carry `seq`, the `seq` of the last history record, and `elided`, the number
of history records dropped from the front.

**7.1.5** An epic subscription opened with `figures` `true` MUST also be sent the message
`figures`, after `live` and then at most once a second while it changes, holding `run`, `elapsed`,
`lasting`, `ended`, `agents` and `sessions` (each `name`, `turns`, `working`, `since`, `lasting`,
`used`, `tokens`, `under`), `handovers` (`[{from, to, count}]`), `latest`, `spending` (each `model`,
`tokens`, `rate`, `dollars`, `money`, `kinds`), `reckoning` (each `kind`, `tokens`, `whole`) and
`tally`: what the epic has done and spent, worked out of its history records.

### 7.2. History records

**7.2.1** Every history record MUST carry `seq`, an integer that increases by one with each record
across the host's life.

**7.2.2** A host MUST keep the history records of the epic going or the last, starting afresh with
each `epic.start` and `chat.start`, up to 32 MiB of JSON, dropping the oldest whole records first
and counting them in `elided`.

**7.2.3** Every history record other than `printed` MUST carry `run`, its epic number.

**7.2.4** The history records MUST be those of the following list, with those fields.

- `started`: `kind` (`flow` or `chat`; of a chat, `flow` and `ref` are `""` and `params` and
  `budget` `null`), `flow`, `ref`, `task`, `by`, `client`, `roles` (agent roles not filled by the
  runtime), `names` (`{role: agent name}`), `outworlders`, `agents`, `envs` (`{role: spec}`),
  `params`, `budget`, `profile_flow`, `profile_environment`, `backup`, `resume` (`""`, or the text
  given; of a chat, the name of the chat carried on, or `null`), `began` (host monotonic seconds),
  `at` (Unix seconds).
- `opened`: `role`, `key` (`<agent>/<n>`), `agent`, `cli`, `model`, `counts` (token kinds the
  backend reports, sorted), `forks`, `person`, `kept` (directory of the session's logs, `""` for a
  person or the harness's own home), `env`, `harness`, `mono`, `wall`.
- `event`: `key`, `session`, `agent`, `cli`, `model`, `ident`, `kind`, `text`, `whose`, `tokens`,
  `spent`, `at`, `mono`: one thing a session did, as its harness reported it.
- `asked`: `question` (`q<n>`), `role`, `text`, `options` (`[]` for a question with a schema),
  `mode` (`ask` or `listen`), `key`, `schema` (the JSON Schema of the answer, or `null` for text),
  `context` (the blocks put beneath the question, each in the JSON form of Section 7.2.10,
  `[]` for none), `face` (`{hash, title}`, or `null` for none) and `session` (the
  outworlder session asking, `<role>/<n>`, `""` for none).
- `answered`: `question`, `role`, `by`, `client`, `text`.
- `withdrawn`: `question`, `why` (`away` or `over`).
- `shown`: `role`, `session`, `context`: blocks an outworlder session was shown with no question,
  as `asked` carries them.
- `said`: `text`, `key`, `by`, `client`.
- `refused`: `agent`, `text`, `because`.
- `unheld`: `agent`, `texts`.
- `dropped`: `given` (`[{agent, text, by, client}]`), `queued` (`[{text, by, client, to}]`),
  `because` (`stopped` or `ended`).
- `shell`: `key`, `command`, `out`, `err`, `status`: a `!` command a chat ran for its user
  (Section 17.10.7 of [DAEMON-AGENTS]).
- `printed`: `text`: one line printed by what the host runs.
- `notice`: `text`: a notice of **hmz** about the epic, as Section 5 of [DAEMON] defines notices.
- `stopping`: `by`, `client`.
- `ended`: `how` (`done`, `stopped`, `budget`, `refused`, `failed` or `crashed`), `why`, `mono`,
  `result`.
- `env_used`: `env` (an `id` of `envs`), `by` (the name of the client), `what` (`wrote`, `made`,
  `renamed`, `removed`, `opened a terminal`, `staged`, `unstaged`, `discarded`, `committed` or
  `rewound`) and, where the call named one, `path`: one change a client made to an environment
  (Section 20.1.8).

**7.2.5** A conversation MUST be keyed `<agent>/<n>`, `<agent>` the agent's own name and `n` the
count of sessions that agent opened in the epic, assigned once as the session opens.

**7.2.6** `opened.env` MUST be `null` where the session was opened in no env, and otherwise `{role,
kind, target, workdir, anchored}` as Section 6 of [DAEMON] defines them; `opened.harness` MUST
be `""` where the env machine is this machine, and otherwise `local`, `env` or the harness machine
spelled `<backend>[@<provider>]`, as Section 6.5.4 of [DAEMON-FILES] states; a client MUST read
`self` as `env` and MUST show any other value as written.

**7.2.7** `ended.why` MUST be `""` for `done` and `stopped`, the limit reached for `budget`, the
`Refused` message for `refused`, `<ExceptionType>: <message>` for `failed`, and a traceback for
`crashed`.

**7.2.8** `ended.how` MUST be read as the endings of Section 5.1 of [DAEMON]: `done` as
`done`, `stopped` and `budget` as `stopped`, `failed` and `crashed` as `failed`, and `refused` as an
epic refused before it was created, which has no ending.

**7.2.9** `ended.result` MUST be what the flow returned, as JSON, every value that is not
JSON-native as its text, for `done`, and `null` otherwise.

**7.2.10** Each block of a `context` MUST be one of the JSON forms of the following table, carrying
also `title` where its title is not `""`; a client that cannot draw a block MUST still be able to
show its `title`.

| `kind` | JSON form | What it holds |
| --- | --- | --- |
| `markdown` | `{"kind": "markdown", "text"}` | `text`, CommonMark |
| `code` | `{"kind": "code", "text", "language"}` | `text`, in `language` (`""` for unknown) |
| `diff` | `{"kind": "diff", "patch"}` | `patch`, a unified diff, which MAY span files |
| `table` | `{"kind": "table", "columns", "rows"}` | `columns`, and `rows` of cells |
| `image` | `{"kind": "image", "mime", "data", "alt"}` | `data`, the base64 [RFC4648] of an image of media type `mime`, at most 4 194 304 bytes, and `alt`, its words |
| `json` | `{"kind": "json", "value"}` | `value`, any JSON value |
| `chart` | `{"kind": "chart", "spec"}` | `spec`, a Vega-Lite 5 specification |

**7.2.11** The JSON forms of the `context` of one question, or of one `shown`, MUST hold at most
16 777 216 bytes in all.

### 7.3. Snapshots

**7.3.1** A host MUST keep the latest of each snapshot, MUST send every snapshot on attach, and
MUST send a snapshot to every client whenever it changes.

**7.3.2** The snapshots MUST be those of the following list, with those fields and initial values.

- `clients`: `clients`: `[{client, name, kind}]`; initially `[]`.
- `claims`: `claims`: `{role: client}`; initially `{}`.
- `away`: `all` (boolean), `of` (`{role: boolean}`); initially `false`, `{}`.
- `run`: `state`, the `started` fields of the epic going or the last (`run` `0` for none),
  `stopping` (epic number or `null`), `epic` and `chat` (as the status says them, Section 4.4.1),
  `slot`, and of a chat `turn`;
  initially `idle`.
- `sessions`: `run`, `open` (keys still open), `working` (keys with a turn open); initially `0`,
  `[]`, `[]`.
- `calls`: `calls`: `[{ref, name, depth, since, id, parent}]`; initially `[]`.
- `waiting`: `queued` (`[{text, by, client, to}]`), `given` (`[{agent, text, by, client}]`);
  initially `[]`, `[]`.
- `pending`: `pending`: `[{question, run, role, text, options, mode, key, schema, context, face,
  session, owner}]`, each as its `asked` record says it; initially `[]`.
- `usage`: `run`, `usage`, `budget`; sent at most once a second; initially `0`, `null`, `null`.
- `board`: `items`: `[{key, value, about, whose, by, at}]`, or `null` for an epic with no board;
  initially `null`.
- `envs`: `envs`: the environments of Section 20.2; initially `[]`.

### 7.4. `gone`

**7.4.1** `gone` MUST be the last message a host sends a client, carrying `why`, and its epic
subscription MUST end with it.

**7.4.2** `why` MUST be `let go` where the client left; `the host was closed` where the host
closed; `too far behind; attach again` where the client fell behind (Section 9.1); and `the
host went away` where the host ended without closing.

**7.4.3** A client MUST read the end of its session, without a preceding `gone`, as the end of
every epic subscription of it, and MUST attach again as Section 3.4.10 of [DAEMON] states.

### 7.5. Messages to one client

**7.5.1** `term` and `term_exit` (Section 20.4) MUST be sent only to the clients that section
names, MUST NOT carry `seq`, MUST NOT be kept, and MUST NOT be sent on attach.

## 8. Semantics a client observes

### 8.1. Lines

**8.1.1** A line said with `to` `""` MUST answer a waiting `listen` question this client is
permitted to answer, else go into the first session with a turn open, in the order the epic opened
them.

**8.1.2** A line said with `to` an agent's name MUST go into that agent's newest session with a
turn open; a line said with `to` `<agent>/<n>` MUST go into that session.

**8.1.3** On a chat host, `epic.say` and `epic.answer` MUST be refused with `say it to the chat
with chat.say`; every line of a chat, an answer to what its assistant asks included, is said by
`chat.say` (Section 21.2).

**8.1.4** A line said with `to` `outworlder:<role>` MUST only answer that role's waiting `listen`
question and MUST NOT go into any turn.

**8.1.5** A line MUST go into a session only while a turn is open there, one line per agent at a
time until the agent acknowledges it; a line that cannot go in MUST wait, and the next turn to start
for its target MUST take the oldest such line into its prompt.

**8.1.6** A line a session takes MUST be recorded with `said`; a line the backend refuses MUST be
recorded with `refused` and return to the head of the queue; lines a turn ended holding MUST be
recorded with `unheld`; lines still waiting when an epic stops or ends MUST be recorded with
`dropped`.

**8.1.7** Claims MUST NOT restrict a line said to an agent or session.

### 8.2. Claims and questions

**8.2.1** A claimed `Outworlder` role MUST be answered, spoken to as `outworlder:<role>`, and set
away only by the client claiming it; `take` MUST move a claim from another client.

**8.2.2** A claim MUST be released when its client leaves, and the `owner` of its questions
MUST become `null`.

**8.2.3** A question MUST be recorded only while its epic is going, the host is open, and its
role is not away; otherwise the flow MUST receive no answer, without waiting.

**8.2.4** A question MUST be answerable by its role's claimant, or by any client where the role
is unclaimed, the first answer winning; it MUST stay waiting with no client attached.

**8.2.5** A question MUST be `ask` where it has options or a schema or a turn is open, else
`listen`; a question asked while exactly one session has a turn open MUST carry that session's key.

**8.2.6** A question MUST be withdrawn with `away` when its role goes away, and with `over` when
its epic stops or ends, is forced, or the host closes.

**8.2.7** `shown` MUST be recorded only where a question of its role would be (Section
8.2.3), MUST NOT wait on any client, and MUST make no notice.

### 8.3. Away

**8.3.1** Away MUST be held per role by the host and MUST outlive the client that set it.

**8.3.2** `epic.afk` with a role MUST set that role; `epic.afk` without a role MUST, where no
role is claimed, set every role and clear every per-role value, and, where roles are claimed, leave
the value of every role another client claims unchanged.

## 9. Limits

**9.1** A host MUST NOT wait on a client that does not read: a session that falls behind MUST be let
go as Section 5.10.1 of [RPC] states.

**9.2** Every text longer than 262 144 characters in a history record or a snapshot MUST be cut
to that length followed by `… (<n> more characters)`, `n` the characters cut, but the texts of
`schema` and `context`, which MUST be sent whole.

## 10. Lifecycle

### 10.1. The daemon

**10.1.1** The daemon MUST hold the hosts of every workspace of its machine and user.

**10.1.2** The daemon MUST hold at most one host of one host key of one workspace at a time; where
two calls need the host of one host key of one workspace concurrently, exactly one host MUST be
taken on, and both MUST use it.

### 10.2. Hosts

**10.2.1** The hosts of a workspace MUST run its epics as Section 3.1 of [DAEMON] states.

**10.2.2** A host MUST send every line printed on standard output or standard error by what it runs
-- the flow and the code it calls -- to every client as a `printed` record, one line per record.

### 10.3. Idle hosts

**10.3.1** A host MUST close once it is idle and either a client has ever attached to it or 60
seconds have passed since it started.

**10.3.2** A host MUST read as idle where no client is attached, no epic is going, starting or
stopping, and no epic awaits a client.

**10.3.3** An epic that ended while no client was attached, and that no client stopped, MUST
await a client until one attaches, except a chat that folded and the epic of an exec host.

### 10.4. Closing a host

**10.4.1** A host MUST close when `hosts.stop` or `epic.quit` names it and when it is idle as Section 10.3.1 states; closing a host MUST withdraw every waiting question, drop
every waiting line, stop every epic, let every client go with `gone` `the host was closed`, and
close every side conversation.

**10.4.2** Closing a host MUST wait at most 15 seconds, from the first close, for its epics to
release what they made, and the host MUST then be gone from `hosts.list`.

**10.4.3** A client attaching to a closed host MUST be refused as Section 5.1.6 states.

### 10.5. Failures

**10.5.1** Whatever a client sends, other than `epic.stop`, `epic.force`, `epic.quit`,
`hosts.stop` and an empty `chat.say`, MUST NOT end an epic or a chat; `epic.stop` on a host that
holds a chat MUST NOT end the chat, and MUST do what `chat.stop` does (Section 21.6).

**10.5.2** A failure that belongs to an epic MUST be written to that epic's `host.log` (Section 6 of [DAEMON-FILES]), and one that belongs to none to `daemon.log` in the daemon directory (Section 7 of
[DAEMON-FILES]).

### 10.6. Folding a chat

**10.6.1** A chat's host MUST fold its chat once the chat has waited between turns with no
client attached for 60 seconds; folding MUST end the chat as an empty next message does (Section
17.5.2 of [DAEMON-AGENTS]), keeping its conversation to be carried on.

**10.6.2** A folded chat host MUST refuse `chat.say` (Section 21.2); a folded chat is carried on
by `chat.start` on a new host key with `resume` its name, which continues that same chat.

**10.6.3** An Ai-chan host MUST fold its conversation as Section 10.6.1 states for a chat; a
folded conversation is carried on as Section 18.5.2 states.

## 11. Sessions, pairing and devices

### 11.1. `session.*` and `rpc.discover`

**11.1.1** `session.hello` and `session.cancel` MUST be as Section 5.5 of [RPC] and Section 5.4.7
of [RPC] state.

**11.1.2** `rpc.discover` MUST answer as Section 5.11.4 of [RPC] states.

### 11.2. `pair.*`

**11.2.1** `pair.create` MUST take `routes` (a list of routes, default the routes of the
listeners) and `seconds` (60 to 86 400, default 600), MUST make a pairing code as Section 4.5 of
[RPC] states, and MUST be answered with `code` and `expires`; `seconds` out of bounds MUST be
refused 400, `A code lives 60 to 86400 seconds.`, and no route at all 409, `There is no route to
pair over: give one, or listen.`

**11.2.2** `pair.claim` MUST take `token` and `name` (the device's name, of the grammar of Section
4.2.4 of [DAEMON]), MUST pair the session's device as Section 4.5.8 of [RPC] states, and MUST
be answered with `daemon_id` and `device`, the name the device was paired under; a `name` not of
that grammar MUST be refused 400, `A device's name begins with a letter or a digit, holds letters,
digits, '.', '_' and '-', and is not local.`

**11.2.3** `pair.claim` on a paired session MUST add and rename no device: where the token is one
the daemon holds and has not expired, the daemon MUST forget it and MUST answer `daemon_id` and, as
`device`, the name the session is paired under; any other token MUST be refused as Section 4.5.9 of
[RPC] states.

**11.2.4** `pair.create` MUST be a write, and `pair.claim` MUST NOT be one.

### 11.3. `devices.*`

**11.3.1** `devices.list` MUST answer `devices`, each `name`, `fingerprint`, `added`, `seen` and
`live` (the number of sessions of it open), in the order paired.

**11.3.2** `devices.revoke` MUST take `name`, MUST revoke that device as Section 4.6.3 of [RPC]
states, and MUST be answered with `dropped`, the number of sessions closed; `local` MUST be refused
400, `local cannot be revoked.` (Section 4.6.4 of [RPC]), and an unknown name 404, `There is no
device <name>.`

**11.3.3** `devices.revoke` MUST be a write.

## 12. Side questions

### 12.1. General

**12.1.1** A side question of `btw.*` MUST be asked as Section 18 of [DAEMON-AGENTS] defines it,
through side conversations opened (Section 6.8) by the host whose host key holds the session asked:
the workspace's own host for its epic, the `chat:<hex>` host for a chat; and MUST NOT reach the epic
or the chat.

**12.1.2** The daemon MUST open those side conversations as a client of its own, of kind `btw`,
attached to that host only while a `btw.*` call asks something of it or it holds an open side
conversation there, and MUST let go of it once neither has happened for 60 seconds.

**12.1.3** Every side conversation of `btw.*` MUST be a session side copy (Section 18.3 of
[DAEMON-AGENTS]), and `btw.*` MUST NOT open a side conversation of any other agent.

**12.1.4** The side conversations of `btw.*` MUST be kept by the daemon per workspace and per
`aside` name, the same for every session.

### 12.2. `btw.list`

**12.2.1** `btw.list` MUST take `workspace` and `epic` (an epic name, `""` for the epic in view on
the workspace's own host), or, in place of `epic`, `chat` (a chat's name) for the side
conversations open about that chat.

**12.2.2** `btw.list` MUST answer `asides`, each side conversation open about `epic`, in the order
opened.

**12.2.3** Each of `asides` MUST say `aside` (its name, Section 12.3.1), `to` (the session it
asks, as Section 12.3.1), `question` (the question it is answering, `""` for none) and `said`
(each side question answered in it, oldest first, as Section 12.3 answers it, the latest 200).

**12.2.4** `btw.list` MUST NOT attach to any host; where the daemon holds no side conversation of
the workspace, `asides` MUST be `[]`.

### 12.3. `btw.ask`

**12.3.1** `btw.ask` MUST take `workspace`, `question` (text, required), `aside` (text, required:
the side conversation, named by the client), `to` (text, required: `<agent>/<n>`, the session
asked) and `epic` (the epic it is about, `""` for the epic in view on the workspace's own host),
or, in place of `epic`, `chat` (the name of the chat it is about).

**12.3.2** The first question to an `aside` MUST open a side conversation on `to`, about `epic`,
and every later question to it MUST go on in that side conversation, of that `to` and `epic`
whatever the question sends, until it is left.

**12.3.3** Where `epic` names an epic the host no longer holds, or `epic` and `to` a session it no
longer holds, the daemon MUST tell the side conversation that epic rather than the epic going, and
MUST carry each of its sessions asked on from where that epic kept it; a session that epic did not
open, or whose agent it did not write, MUST be refused 404.

**12.3.4** `btw.ask` MUST answer `aside`, `to`, `question` and `answer`.

**12.3.5** A `to` that is not of the form `<agent>/<n>` MUST be refused 400, `A side question is
asked of a session, as <agent>/<n>.`

**12.3.6** A question to a side conversation still answering MUST be refused 409, `btw is still
answering the last question asked of it.`; a question closed by a new epic starting 409, `A new epic
started, which closed what was asked.`; an empty answer 502, `The agent returned no answer.`

### 12.4. `btw.leave`

**12.4.1** `btw.leave` MUST take `workspace` and `aside` (a side conversation, or absent for every
one), MUST close the side conversations named, and MUST answer `{}`.

**12.4.2** A side conversation about the epic going on a host MUST be closed when another epic
starts on that host, and one about an epic the host no longer holds MUST NOT be closed by that.

## 13. Epics written down

### 13.1. `runs.list`

**13.1.1** `runs.list` MUST take `workspace` (only that workspace's epics, reading the epics of a
workspace since removed; every workspace's where absent), `status` (an ending of Section 5 of
[DAEMON], `running` or `unfinished`), `flow`, `q` (text found in the task, flow or epic name),
`offset` (default `0`) and `limit` (default `50`, at most `200`).

**13.1.2** `runs.list` MUST answer `runs` (epic rows, newest first), `total`, `offset`, `limit`,
`counts` (`{ending: n}` over every epic) and `flows` (every flow, sorted).

**13.1.3** `runs.list` MUST leave out, whatever session calls it, the epic recorded for an
Ai-chan conversation, kept or forgotten (Section 20.6.3 of [DAEMON-AGENTS], Section 4.16.6 of
[DAEMON-FILES]), and the epic the host of an `ai:` host key holds.

**13.1.4** No method of Section 13 but `runs.usage` and `backups.*` MUST answer anything of a chat
(Section 17 of [DAEMON-AGENTS]): a chat is no epic, and is read by `chat.*` (Section 21). An epic an
earlier hmz recorded for a chat (Section 6.5.19 of [DAEMON-FILES]) is a chat once the daemon has moved
it (Section 13.1.5); one not yet moved MUST be answered by no method of Section 13 and none of
Section 21: every list MUST leave it out, and a method that names it MUST be refused 404 as naming
none.

**13.1.5** The daemon MUST, each time it starts and before it accepts a session, move the epics an
earlier hmz recorded for chats among the chats, as Section 17.9.1 of [DAEMON-AGENTS] and Section
6.12.14 of [DAEMON-FILES] state, and MUST log the number it moved and each one it left, with why. A
failure to move them MUST NOT keep the daemon from starting. `runs.import` and `backups.pull` of
such an epic MUST place it among the chats, and answer its name; `backups.epics` MUST answer it with
`chat` true and `flow` `""`.

### 13.2. Epic rows

**13.2.1** An epic row MUST hold `name`, `workspace`, `folderless` (whether that workspace is
folderless, Section 2.5.1), `kind` (`flow`), `flow`, `task` (its first line,
cut at 240 characters with `…`), `began`, `ended`, `how` (its ending, `running` while going,
`unfinished` where its process went before it ended), `agents` (`[{name, role, runs}]`), `sessions`
(a count), `resumable`, `spent`, `held` (whether a host is going with it), `slot` (that host's),
`asking` (the questions that host waits on, each `<run>:<question>`, `[]`
where none waits or no host is going with it), `backup` (the targets it was started with) and
`backed` (`{target: {at, ok, error, why}}`).

### 13.3. `runs.get`

**13.3.1** `runs.get` `{name}` MUST answer the epic row of the epic, of whichever workspace, with
`at`, the whole `task`, `ref`, `agents` (each `name`, `role`, `runs`, `backend`, `model`, `effort`,
`provider`), `sessions` (each `agent`, `backend`, `provider`, `ident`, `name`, `at`, `flow`,
`parent`, `harness`), `envs`, `used`, `params`, `budget`, `picked_up`, `profile_flow`,
`profile_environment`, `picks_up`, `foreign` and `calls` (its tree of flow calls, each `flow`,
`task`, `began`, `ended`, `how`, `calls`).
`backed` MUST be among what it answers, as the epic row defines it (Section 13.2.1), and a
backup of the epic to a target MUST count as finished once `backed` holds that target with an `at`
no earlier than the epic's `ended`.

**13.3.2** A `name` that names no epic MUST be refused 404, `There is no epic <name>.`, by every
method of Section 13 that takes `name`.

### 13.4. Traces, timelines and bundles

**13.4.1** `runs.trace` `{name}` MUST answer `sessions`: each session of the epic that did
anything, in the order it first did, read from the logs the epic kept and writing nothing, each
`key` (`<cli>:<id>`), `agent` (the agent it was of) and `actions`, oldest first, each `category`,
`name`, `at`, `start` (seconds), `seconds` (how long it took) and `args` (what it carried).

**13.4.2** `runs.timeline` `{name}` MUST answer the epic's Exomyth timeline as Section 19 of
[DAEMON-AGENTS] defines it, laid out afresh on every call while the epic is going.

**13.4.3** `runs.span` `{name, id, layout}` MUST answer one span of the last timeline laid out of
the epic, whole; an id it lacks MUST be refused 404, `Epic <name> has no span <id>.`, and a `layout`
other than that timeline's 409, `Epic <name> has been laid out again; read it again.`

**13.4.4** `runs.bundle` `{name}` MUST write the epic's `.hmzepic` (Section 6.10 of [DAEMON-FILES])
and answer `handle` (a read handle of it, Section 5.9 of [RPC]), `filename` (`<name>.hmzepic`),
`size` and `type` (`application/vnd.hmz.epic+gzip`).

### 13.5. `runs.backup`

**13.5.1** `runs.backup` `{name, to}` MUST take `to` (a list of target names, or absent) and MUST
back the epic up as Section 8.5 of [DAEMON] states, to the targets `to` names, else to
those it was started with, else to the defaults, answering `queued`, the names it queued, without
waiting for any push, and MUST be a write.

**13.5.2** A `to` that names no target MUST be refused 400; where there is no target at all the
call MUST be refused 409, `There is no backup target: add one in Settings.`

### 13.6. `runs.import`

**13.6.1** `runs.import` MUST take either `handle`, a write handle of `files.create` (Section 5.9
of [RPC]) holding the archive's bytes, or `path`, the absolute path of a `.hmzepic` on the daemon's
machine, and MUST be a write.

**13.6.2** `runs.import` MUST import the archive as an epic of the workspace it ran in, wherever
that is, as Section 8.11 of [DAEMON] and Section 6.11 of [DAEMON-FILES] state, and answer
`name`, `workspace`, `resumable` and `why`.

**13.6.3** A handle given MUST be taken (Section 5.9.4 of [RPC]) once the call is answered.

**13.6.4** A handle whose file name, as `files.create` gave it, holds `/`, `\` or a NUL, or is
longer than 255 bytes, MUST be refused 400, `That is not a file name.`; a `path` that is not
absolute 400, `Say path as a whole path on this machine.`; a handle whose bytes are fewer than the
size declared 409, `The file is not whole yet.`; a file that is not a `.hmzepic`, or an archive
holding an unsafe member, 400 with the sentence that says why; and an epic already present 409 with
the sentence that says so and, in `data`, `name`, that epic's name.

**13.6.5** Where the daemon runs in WSL, a `path` that is a Windows path (`C:\…`, `\\wsl$\…`,
`\\wsl.localhost\…`) MUST be read as `wslpath -u` translates it, before the check of Section
13.6.4 that `path` is absolute.

### 13.7. `files.*`

**13.7.1** `files.create`, `files.write`, `files.read` and `files.close` MUST be as Section 5.9 of
[RPC] states.

### 13.8. `backups.*`

**13.8.1** `backups.epics` `{target}` MUST fetch the target afresh and answer `epics`, newest first,
each `key` (`<machine>/<workspace>/<epic>`), `machine`, `workspace`, `epic`, `flow`, `task`,
`began`, `ended`, `how`, `head`, `chat` (whether it is a chat the target holds, Section 17.1.6 of
[DAEMON-AGENTS], its `epic` being the chat's name and its `flow` `""`) and `here` (whether this
machine holds that epic, or that chat).

**13.8.2** `backups.pull` `{target, key}` MUST download that epic into this machine's epics as an
import does (Section 8.6 of [DAEMON]), a chat among this machine's chats, answer `name`,
and be a write.

**13.8.3** `backups.epics` and `backups.pull` MUST each refuse 400 for an unknown target or what
`Backups` raises `ValueError` for, and 502 where the repository cannot be reached; a refusal MUST
NOT carry credentials of a URL.

### 13.9. `runs.usage`

**13.9.1** `runs.usage` MUST take `days` (1 to 365, default 30) and `workspace` (only its epics,
reading the epics of a workspace since removed), and MUST answer `days_back`, `days` (per UTC day,
oldest first), `flows` (costliest first), `ended` (`{ending: n}`) and `whole`, each but `ended`
holding `runs`, `cost`, `output_tokens`, `seconds`, `money`, `tokens` and `worked`.

**13.9.2** `runs.usage` MUST count each chat (Section 17 of [DAEMON-AGENTS]) as it counts an epic,
under the flow `chat`.

## 14. Flows, workspaces and paths

### 14.1. `flows.list`

**14.1.1** `flows.list` MUST take `workspace`, which MAY be absent and need not exist, and answer
`flows` (`[{whose, name, about}]`), `flow` (the flow last set up in that workspace, or `""`) and
`running` (`[{ref, name, depth, since, task}]`). Absent, it MUST leave out the flows of a project
(`local`), and `flow` MUST be the one last set up in the user's home; one naming no directory MUST
be answered as a workspace with no flows of its own.

### 14.2. `flows.get`

**14.2.1** `flows.get` MUST take `name` and `workspace`, which MAY be absent and need not exist as
Section 14.1.1 states, and MUST answer what the flow declares: `name`, `ref`, `description`,
`resumable`, `resumes`, `agents` (each `name`, `required`, `auto`, `harness`, `permission`
(`{preset, network, granular: [{path, access}]}`), `skills`, and `clis`: the CLIs installed on the
daemon's machine that can fill it), `envs` (each `name`, `required`, `auto`, `cpu`, `memory`, `gpu`,
`image`, `backend` (the only backend that can fill it, as `-e` names it, or `""` for any) and
`pool`: one per environment role, with `pool` `false`, then one per pool role, with `pool`
`true`, `auto` `false`, `cpu`, `memory`, `gpu` and `image` its environment type's, `backend` the
one its pool type or environment type is bound to, and
`max_cpu`, `total_cpu`, `max_memory`, `total_memory`, `max_gpu`, `total_gpu` and `max_gpu_memory`
its caps, `null` for none), `params` (its JSON schema) and `remembered` (`agents`, `envs`,
`params`, `budget`, `profile_flow`, `profile_environment`, `backup`, as the workspace last set the
flow up).

**14.2.2** A name that is not one of `flows.list` MUST be refused 404, `<name> is not a flow on
offer here.`, and a flow that will not load 404.

**14.2.3** The daemon MUST NOT load a flow named by a path or a repository for `flows.get`.

### 14.3. `flows.backends`

**14.3.1** `flows.backends` MUST answer `clis` (`{cli: {accounts: [{name, models: [{name, efforts}],
asked}]}}` for each CLI installed, this machine's own sign-in first as `""`), `installable` (`{cli:
[{name, efforts}]}`) and `envs` (every env kind an environment can be put on, Section 7.1.1 of
[CONCEPTS], `local` first).

### 14.4. `flows.setup` and `flows.fork`

**14.4.1** `flows.setup` MUST take `workspace`, `flow`, and, as `epic.start` takes them, `agents`,
`envs`, `params`, `budget`, `profile_flow`, `profile_environment` and `backup`, MUST write what the
workspace runs the flow with, as [DAEMON-SETTINGS] defines it, and MUST answer as `flows.get`
does.

**14.4.2** `flows.setup` MUST be refused 404 for a flow not on offer or that will not load; 400
for an agent that is not an agent spec, a role left without an agent, a flow with no budget limit,
and a `backup` naming an unknown target.

**14.4.3** `flows.fork` MUST take `flow` and `workspace`, copy the flow, every file it imports from
its own directory and its skills into the workspace's own flows, `.hmz/flows/` (Section 4.9 of
[DAEMON-FILES]), without an installed flow's installation record, and answer `said` and `at`, the
directory written; a name that is no flow, a flow of that name already there and a copy that fails
MUST be refused 400.

**14.4.4** `flows.setup` and `flows.fork` MUST be writes.

### 14.5. `workspaces.*`

**14.5.1** `workspaces.list` MUST take `here`, and answer `here` and `workspaces`, each `path`,
`name`, `epics` and `chats` (a count of each), `last` (when the latest epic or chat began),
`running`, `here` and `there` (whether the directory exists): `here` first, then those going, then
those where epics ran or chats were had, newest first, then those only written in the settings.

**14.5.2** `workspaces.add` MUST take `workspace` and `here`, write the workspace in the settings,
and answer `kept` (its absolute path) beside what `workspaces.list` answers.

**14.5.3** `workspaces.forget` MUST take `workspace` and `here`, forget what it was set up with,
and answer as `workspaces.list` does.

**14.5.4** `workspaces.add` and `workspaces.forget` MUST be writes.

**14.5.5** `workspaces.list` MUST answer as though no Ai-chan conversation, kept or forgotten, had
an epic, and no `ai:` host key a host (Section 20.6.3 of [DAEMON-AGENTS]): neither counted in
`epics`, `last` or `running`, nor a reason to list a directory.

**14.5.6** `workspaces.list` MUST NOT list a folderless workspace (Section 2.5.1), whatever ran
or goes in it.

### 14.6. `flowverses.*`

**14.6.1** `flowverses.list` MUST answer `verses` (each `name`, `url` without credentials,
`fetched`, `fixed`, `edited`, `installed`), `installed` (each `flow`, `verse`, `listed`, `version`,
`repo`, `ref`) and `updates` (each `flow`, `from`, `to`).

**14.6.2** `flowverses.get` `{name}` MUST answer `name`, `url`, `fetched`, `fixed`, `edited`,
`flows` (each `listed`, `flow` as `flowverses.install` takes it, `installed`, and `releases` newest
first, each `version`, `description`, `prerelease`, `license`, `repo`, `dependencies`) and `skipped`
(each `at`, `why`); an unknown name MUST be refused 404, `There is no flowverse <name>.`

**14.6.3** `flowverses.add` (`url`, `name`), `flowverses.fetch` (`name`), `flowverses.remove`
(`name`), `flowverses.install` (`flow`, `version`) and `flowverses.uninstall` (`flow`) MUST do what
Section 14.6.5 states, MUST be writes, and MUST answer `said` (what was done, in words) beside what
`flowverses.list` answers; what those raise MUST be refused 400.

**14.6.4** Install, uninstall and remove MUST be refused 409, `An epic is running: flows change
once none is.`, while an epic is going on the daemon's machine.

**14.6.5** The writes of `flowverses.*` MUST do the following, the flowverses kept as Section 4.8 of
[DAEMON-FILES] states, a `flow` being the name the flow is offered under -- `<flow>` or
`<user>/<flow>` for one of `official`'s, `@<flowverse>/<flow>` or `@<flowverse>/<user>/<flow>` for
one of another flowverse's:

| Method | Effect | Refused 400 for |
| --- | --- | --- |
| `flowverses.add` | Clones the index at `url` (a URL, a path, or `owner/repo` on GitHub) under `name`, or under the repository's name where `name` is `""`; installs nothing | a name taken, reserved (`official`, `local`, `user`) or not a valid directory name; a clone that fails |
| `flowverses.fetch` | Fetches the index again, or for the first time, discarding local changes to the clone; changes no installed flow | an unknown name, `local`, `user`; git failing |
| `flowverses.remove` | Deletes the index and every flow installed from it | `official`, `local`, `user` |
| `flowverses.install` | Installs that release, `version` `""` meaning the newest that is not a prerelease, else the newest prerelease, and every flow it depends on, switching an installed flow of another version to it | an unknown flowverse, flow or release; an unfetched index; a dependency cycle; a version range no release satisfies; an install that breaks the range another installed flow requires; fetching or copying failing |
| `flowverses.uninstall` | Removes an installed flow | another installed flow depending on it; a flow that cannot be removed |

### 14.7. `paths.*`

**14.7.1** `paths.list` MUST take `at` (a directory, `~` expanded, the home directory where absent),
`files` (boolean, to list files) and `hidden` (boolean, to list names starting with `.`), and MUST
answer `at` (spelled from `~` where under the home directory), `whole`, `up` (the parent, `""` at
the root), `entries` (each `name`, `dir`, directories first, at most 500) and `more` (the number
left out); a directory that cannot be read MUST be refused 404.

**14.7.1.1** With `env` -- a runtime as an env spec writes one, with no directory: `ssh@<name>`,
`docker`, `apple-container@<name>` -- `paths.list` MUST list the directory `at` of that runtime's
machine, `~` being the home directory there, and MUST answer as it does for this machine, `at` and
`whole` both the absolute path. For an ssh runtime it MUST ask the host; for a runtime with no name,
whose directories are this machine's, it MUST answer as with no `env`; for any other it MUST be
refused 409, `The directories of <env> cannot be listed from here; write the path.` An `env` that
names no runtime MUST be refused 400 as an env spec that names no runtime is refused, and a host
that cannot be reached 409, saying why.

**14.7.2** `paths.complete` MUST take `typed` and answer `paths`: at most 50 directories the text
typed can become, sorted, spelled as typed, each ending in `/`, names starting with `.` only where
a `.` was typed.

### 14.8. `flows.check`

**14.8.1** `flows.check` MUST take `workspace`, `flow`, and, as `epic.start` takes them, `agents`,
`envs`, `params`, `budget`, `profile_flow`, `profile_environment`, `resume` and `backup`, and MUST
check everything Section 5.2 of [DAEMON] checks before an epic starts but whether an env
can be reached, without starting the epic, any agent CLI or any env, and without reaching another
machine.

**14.8.2** `flows.check` MUST answer `flow` (as named), `ref`, `declared` (as `flows.get`
answers), `names` (`{role: agent name}`), `budget`, `backup` (the targets it would go to) and
`unreadable` (every limit of the budget nothing the epic drives can enforce, in words, or `""`).

**14.8.3** `flows.check` MUST refuse 400, for the first thing it finds, with the one sentence
that says why, which is the same sentence every client is told of that epic and the sentence
Section 5.2 of [DAEMON] gives where it gives one.

## 15. Settings

### 15.1. `settings.*`

**15.1.1** `settings.get` MUST take `workspace`, for a workspace that need not exist, and answer
`workspace`, `flow`, `chat` (the chat agent remembered there, or `""`), `prefer` (`native` or
`flow`, Section 5.13 of [DAEMON-SETTINGS]), `ai_chan`, `details`, `harness_sessions`, `reports` (`null`
where never answered),
`flows` (the flows set up there), `backup` (`targets`, each `name`, `url` without credentials,
`branch`, `policies`, `every`; and `defaults`), `listen` and `ice_servers`.

**15.1.2** `settings.set` MUST take `workspace` and any of `chat` (an agent spec), `prefer`
(`native` or `flow`), `details` (boolean), `harness_sessions` (boolean),
`reports` (boolean), `backup` (`{targets, defaults}`, every target), `listen` (a list of listener
specs) and `ice_servers` (a list of `{urls, username, credential}`), MUST be a write, and MUST
answer as `settings.get` does.

**15.1.3** `settings.set` MUST write `chat` as `chat.agent` of the workspace, `prefer` as
`chat.prefer`, and `details`, `harness_sessions`, `backup`, `listen` and `ice_servers`
as [DAEMON-SETTINGS] defines them, and `reports` as the key `enable_sentry` of [DAEMON-SETTINGS];
a change of `listen` MUST open and close listeners without the daemon restarting.

**15.1.4** A target whose `url` equals the credential-free URL `settings.get` answered MUST keep
the URL written; a `url` still holding `***@` otherwise MUST be refused 400.

**15.1.5** A value of another type, or a listener spec that is not one, MUST be refused 400 and
nothing written.

**15.1.6** `settings.forget` MUST take `workspace`, for a workspace that need not exist, forget
what that workspace was set up with, be a write, and answer `forgot` (whether there was anything)
beside what `settings.get` answers.

**15.1.7** `settings.get` MUST answer an `ice_servers` entry with its `credential` replaced by
`true` where one is written, and `settings.set` given an entry whose `credential` is `true` MUST
keep the one written.

### 15.2. `accounts.*`

**15.2.1** `accounts.list` MUST answer `gateway` (`"LiteLLM"`), `accounts` (each `cli`, `name`,
`way`, `sets` (the names of the variables it sets), `made`, `models`, `asked`, `serves`) and
`backends` (each `cli`, `ways`, each `name`, `about`, `group`, `terminal`, `asks` (each `env`,
`about`, `secret`, `fixed`); and `wants`).

**15.2.2** An answer of the daemon MUST NOT carry the value of any variable an account sets.

**15.2.3** `accounts.create` MUST take `cli`, `name`, `way` and `answers` (`{variable: value}`),
and make the account; it MUST be refused 400 for an unknown way, a way whose `terminal` is true, a
variable left unanswered or an invalid name, and 409 for a name taken.

**15.2.4** `accounts.correct` MUST take `cli`, `name` and `answers`, write the account again
keeping every variable not answered, and be refused 400 for a variable the way does not ask and for
a way whose `terminal` is true.

**15.2.5** `accounts.remove` (`cli`, `name`), `accounts.models` (`cli`, `name`, `""` for the
daemon's machine's own) and `accounts.copy` (`cli`, `name`, `into`) MUST remove the account, ask the
CLI what it runs as that account, and copy the account to the CLI `into`; an unknown account MUST be
refused 404 and a CLI that will not answer 502.

**15.2.6** Every method of Section 15.2 but `accounts.list` MUST be a write and MUST answer as
`accounts.list` does.

### 15.3. `nous.*`

**15.3.1** `nous.list` MUST answer `nous` (each `name`, `virtual`, `tries`, `policy`, `timeout`,
`graph` and `then`, each graph `null` or `start` and `nodes`, each node `id`, `use`, `balance`,
`among` (each `nous` and `weight`), `spread` and `on`), `policies`, `default`, `strategies`,
`faults` (every fault class and `*`), `concrete` (every concrete nous the daemon's accounts and
installed harnesses run, without an effort) and `scanning` (whether a scan of Section 15.3.6 is
going on). `concrete` MUST be answered from what each harness last said it runs, which the daemon
keeps: `nous.list` MUST NOT ask a harness.

**15.3.2** `nous.set` MUST take `name`, `tries` (default `0`), `policy` (default
`exponential-jitter`), `timeout` (seconds, `0` for none), `graph` and `then`, each graph of the
shape `nous.list` answers (Section 11.3 of [DAEMON-AGENTS]), or `null`, write the nous whole as
Section 7 of [DAEMON-SETTINGS] states, and answer as `nous.list` does; a value that section refuses
MUST be refused 400.

**15.3.3** `nous.rename` MUST take `name` and `to`, rename the virtual nous, and answer as
`nous.list` does; a rename Section 7 of [DAEMON-SETTINGS] refuses MUST be refused 400.

**15.3.4** `nous.clear` MUST take `name`, remove its nous, and answer as `nous.list` does; a nous
with nothing written MUST be refused 404, and one another nous names 400.

**15.3.5** `nous.set`, `nous.rename`, `nous.clear` and `nous.scan` MUST be writes.

**15.3.6** `nous.scan` MUST ask every installed harness what it runs, as the daemon's machine's own
sign-in and as each account made for it, keep each answer as `accounts.models` keeps it, and answer
as `nous.list` does with `failed`: each `cli` and `account` that would not answer, and `why`. A
harness that does not answer MUST NOT fail the call. One scan MUST go on at a time: a `nous.scan`
called while one is going MUST wait for that one and answer what it found; while the one going is
the scan a daemon starts with (Section 3.7.1 of [DAEMON]), which asks only the harnesses never
asked or last asked more than 7 days ago, it MUST wait for that one and then ask every harness
itself.

### 15.4. `runtimes.*`

**15.4.1** `runtimes.list` MUST answer `runtimes` (each runtime's fields, as Section 9 of
[DAEMON-SETTINGS] writes them, with `backend` and `name`) and `blanks` (each backend's fields as a new
runtime holds them).

**15.4.1.1** `runtimes.list` MUST also answer `local`, the daemon's own machine, where work runs
that names no runtime: its `host` (the host name), `system` and `machine` (as `uname -s` and
`uname -m` say them), `cpus` and `memory` (bytes). It is no runtime: it MUST NOT be among
`runtimes`, and no method writes or removes it.

**15.4.2** `runtimes.set` MUST take `backend`, `name`, `fields` and `replace` (boolean), and write
the runtime; `backend` or `name` among `fields`, or an invalid runtime, MUST be refused 400.

**15.4.3** `runtimes.remove` (`backend`, `name`) MUST remove the runtime, and `runtimes.check`
(`backend`, `name`) MUST reach the runtime and answer what it has, Section 15.4.7 stating its
fields; an unknown runtime MUST be refused 404.

**15.4.4** `runtimes.hosts` MUST answer `hosts`, each `alias`, `host`, `user`, `port`,
`identity_files`, `proxy_jump` and `saved`, every `Host` of the ssh configuration of the daemon's
machine; an unreadable ssh config MUST be refused 503.

**15.4.5** `runtimes.import` MUST take `names` (a list) and `update` (boolean), save an ssh
runtime per name, and answer as `runtimes.list` does; an empty list or unknown host MUST be refused
400.

**15.4.6** `runtimes.set`, `runtimes.remove` and `runtimes.import` MUST be writes and MUST answer
as `runtimes.list` does.

**15.4.7** `runtimes.check` MUST ask an ssh host its home, CPUs, memory and GPUs by the route an
epic takes to it, with nobody to type a password; a docker daemon its `docker info`, held against
what the runtime is written as handing out; a docker runtime that names a running container only
whether that container is running; a swarm's manager its `docker info`, whether it manages an
active swarm, and which nodes accept a task; Apple's container system whether it runs, held against
the Mac; and a Slurm cluster its `sinfo`, the nodes of its partition that accept a job. It MUST
answer every one of `reached` (whether it answered at all), `said` (why it did not, `""` where it
did), `home`, `cpus`, `memory` (bytes), `gpus` (every GPU it lists, by device id), `usable` (those
of `gpus` that answer, or `null` where none can be asked), `gpu_memory` (the bytes of the
smallest of them, `0` where nothing said), `runtimes` (the OCI runtimes of a docker daemon, its
default first), `version`, `short` (what it is written as handing out and has not got) and `nodes`
(the nodes that accept a task or a job, by host name), and MUST NOT refuse a runtime that cannot
be reached: it MUST answer `reached` `false`.

### 15.5. `easytier.*`

**15.5.1** `easytier.list` MUST answer `networks`, each EasyTier entry of the daemon's machine
(Section 5.10 of [DAEMON-SETTINGS]) as `name`, `nodes` and `secret`, `true` where one is written.

**15.5.2** `easytier.set` MUST take `name`, `secret` and `nodes`, write the entry, keeping the
secret written where `secret` is absent, be a write, and answer as `easytier.list` does; a secret
shorter than 16 bytes and an entry without nodes MUST be refused 400 with the sentences of Section
4.6.1 of [DAEMON] and Section 4.6.7 of [DAEMON].

**15.5.3** `easytier.remove` MUST take `name`, remove the entry, be a write and answer as
`easytier.list` does; an unknown name MUST be refused 404 and one a listener names 409, `<name> is
listened on.`

**15.5.4** `easytier.nodes` MUST answer `nodes`, the shared EasyTier nodes to offer (Section 4.6.8 of [DAEMON]), each `url`, `name`, `version`, `up` (boolean, or `null` where unknown) and `uptime`
(from 0 to 1 over 24 hours, or `null` where unknown).

**15.5.5** An answer of the daemon MUST NOT hold an EasyTier secret.

## 16. Notices

### 16.1. Notices

**16.1.1** The daemon MUST make a notice of each of these, for every epic it holds:

| Kind | When |
| --- | --- |
| `done` | An epic of a flow ended done; or a chat finished a turn |
| `failed` | An epic or a chat failed, crashed, ran out of budget or was refused |
| `stopped` | An epic of a flow was stopped |
| `asked` | A flow asked a person a question |
| `listening` | A flow waits for what to say next |

**16.1.2** A notice MUST hold `id` (an integer greater than every earlier one, across restarts of
the daemon), `kind`, `workspace`, `slot`, `epic`, `chat`, `flow`, `task`, `role`, `text` and `at`
(Unix seconds), as Section 19 of [DAEMON-AGENTS] defines them; of a chat's notice `epic` MUST be `""`
and `chat` the chat's name, and of any other `chat` MUST be `""`.

**16.1.3** The daemon MUST work notices out of each host's status without attaching to any host,
and MUST NOT make a notice of anything that already stood when it started; watching for notices MUST
NOT keep any host from going.

**16.1.4** The daemon MUST NOT filter notices by kind: which a user is told of is the client's
choice.

### 16.2. `notices.*`

**16.2.1** `notices.list` MUST take `after` (an id, default `0`) and answer `notices` (those kept
after it, oldest first, the latest 200) and `last` (the newest id, `0` for none).

**16.2.2** `notices.subscribe` MUST take `after` (an id, or absent for from now), MUST open a
notices subscription as Section 5.8 of [RPC] states, and MUST be answered with `sub` and `last`.

**16.2.3** `notices.unsubscribe` MUST take `sub`, end that subscription and answer `{}`.

## 17. Reach

### 17.1. General

**17.1.1** A session admitted on a scoped link (Section 18.6) MUST carry the reach of that
link's Ai-chan conversation: its `scope`, `workspace`, `epic`, `preset` and `network` (Section 13 of [CONCEPTS]). Every other session MUST carry none, and Section 17 MUST NOT hold it.

**17.1.2** The daemon MUST hold every call of a session that carries a reach to that reach, by the
extensions of Section 17.2, before the call is carried out and before its `idem` is looked up.

**17.1.3** A reach MUST reach a workspace where its scope is `daemon`, or where its scope is
`workspace` and the workspace is its own; the scope `epic` MUST NOT reach a workspace.

**17.1.4** A reach MUST reach an epic where its scope is `daemon`; where its scope is `workspace`
and the epic was run in its workspace; and where its scope is `epic` and the epic is its epic. No
reach MUST reach the epic of an Ai-chan conversation. A reach MUST reach a chat (Section 17 of
[DAEMON-AGENTS]) as it reaches an epic, by the chat's name in place of the epic's, and the scope
`epic` MUST reach the chat its `epic` names where that names a chat.

**17.1.5** A reach MUST reach a host where its scope is `daemon`; where its scope is `workspace`
and the host stands in its workspace; and where its scope is `epic` and the epic going, stopping or
last on that host (`epic` of Section 4.4.1, or `chat` for a chat) is its epic. A host that holds
no epic yet, a host of a new host key (Section 5.1.2) among them, MUST NOT be reached by the scope
`epic`.

**17.1.6** A reach MUST NOT reach a host of an `ai:` host key, whatever its scope (Section 17.5).

### 17.2. Annotations

**17.2.1** Every method of [OPENRPC] MUST carry the extension `x-hmz-reach`, an object holding
`scope` and, for each of `workspace`, `slot`, `epic` and `sub` by which the method names what it
acts on, a key of that name whose value is the name of the parameter that carries it.

**17.2.2** Every method of [OPENRPC] MUST carry the extension `x-hmz-writes`, `true` for a method
that changes what the daemon, a host, an epic, a workspace or the settings hold, and `false` for
one that only reads; every write of Section 3.4 MUST carry `true`.

**17.2.3** The `scope` of `x-hmz-reach` MUST be one of the following, and a reach MUST reach the
method as its row states:

| `scope` | What the method acts on | Reached |
| --- | --- | --- |
| `any` | Nothing of one workspace; or what its answer lists, filtered as Section 17.4 states | always |
| `daemon` | The daemon, its machine, or every workspace | by the scope `daemon` alone |
| `workspace` | The workspace its parameters name | where the reach reaches that workspace |
| `epic` | The epic or host its parameters name | where the reach reaches that epic or host |
| `never` | Pairing, devices, credentials, the network's secrets, or Ai-chan conversations | never |

**17.2.4** The daemon MUST work out what a call acts on from the parameters `x-hmz-reach` names:
the workspace of a `workspace` parameter (Section 3.2); the host of a `workspace` and a `slot`, an
absent `slot` read as `""`; the epic an `epic` parameter names by its epic name, `""` read as the
epic in view on the workspace's own host where the method reads it so, the chat a `chat` parameter
of `btw.list` or `btw.ask` names being read in its place; and the host of the epic subscription a
`sub` parameter names, with that host's workspace.

**17.2.5** A call whose `workspace` parameter is absent where `x-hmz-reach` names one -- the call
then acting on every workspace, or on the machine alone -- MUST be held as a method whose `scope` is
`daemon`.

**17.2.6** `epic.attach` with `scratch` `true` MUST be held as a method whose `scope` is `daemon`,
and `epic.attach` with `slot` `chat:` or `exec:` alone, which makes a host, as one whose
`x-hmz-writes` is `true`.

**17.2.7** `epic.aside` with `runs`, `recall`, `kept` or `cwd` (Section 6.8.3) MUST be held as a
method whose `scope` is `never`: the session it opens is of an agent and in a directory the call
chooses, which no reach confines.

### 17.3. Refusals

**17.3.1** A call of a session carrying a reach MUST be refused 403, by the first of the following
that holds, and MUST then have no effect:

1. `x-hmz-reach` `scope` is `never`: `Ai-chan cannot call <method>.`;
2. the call names a host of an `ai:` host key, by `slot` or by `sub`: `Ai-chan cannot reach an Ai-chan
   conversation.`;
3. the reach does not reach what the call acts on: `<method> is out of Ai-chan's scope: <what>.`,
   `<what>` being `the daemon`, `the workspace <workspace>`, `the epic <epic>`, `the host <slot>
   of <workspace>`, or `the host of <workspace>` for the host key `""`;
4. `x-hmz-writes` is `true` and the reach's preset is `read-only`: `Ai-chan is read-only, and
   <method> changes things.`

**17.3.2** A call to an epic (`sub`) MUST be held against the host as it stands when the call
comes.

**17.3.3** An epic subscription of a session whose reach has the scope `epic` MUST be ended with
`gone` `out of Ai-chan's scope` once an epic other than the reach's epic starts on its host.

### 17.4. Answers filtered

**17.4.1** To a session carrying a reach, the daemon MUST leave out of each of the following answers
every entry that the reach does not reach, and every entry of an `ai:` host key, and MUST answer as
though the entries kept were all there are, counts and totals included:

- `hosts.list` (`held`) and `hosts.running` (`running`): each host;
- `workspaces.list`: each workspace;
- `runs.list` (`runs`, `total`, `counts`, `flows`): each epic;
- `chat.list` (`chats`, `total`): each chat;
- `notices.list`, `notices.subscribe` and `notices.event`: each notice, by the host it names.

### 17.5. Ai-chan conversations

**17.5.1** `aichan.create`, `aichan.list`, `aichan.rename` and `aichan.forget` MUST carry the
`scope` `never`, and no reach MUST reach a host of an `ai:` host key (Section 17.1.6): Ai-chan
neither makes, lists, renames, watches, talks to nor forgets an Ai-chan conversation, her own
included.

## 18. Ai-chan conversations

### 18.1. General

**18.1.1** The daemon MUST hold each Ai-chan conversation (Section 20 of [DAEMON-AGENTS]) from
`aichan.create` until `aichan.forget`, across its own restarts, recorded as Section 4.16 of
[DAEMON-FILES] states.

**18.1.2** Each conversation MUST have an `id`, an integer one greater than the greatest `id`
recorded, `1` for the first; and a host key `ai:<hex>` of its own, of the workspace of its host: the
workspace of its scope, or, for the scope `daemon`, `<data>/ai/<machine>` (Section 4.16.1 of
[DAEMON-FILES]).

**18.1.3** Every host MUST name the session of a conversation's scoped link `Ai-chan#<id>`,
whatever name its `session.hello` says (Section 5.1.5).

### 18.2. `aichan.create`

**18.2.1** `aichan.create` MUST take `scope` (text, required: `daemon`, `workspace` or `epic`),
`workspace` (required for the scopes `workspace` and `epic`, and absent for `daemon`), `epic` (an
epic name, required for the scope `epic`, and absent otherwise), `nous` (text, default `""` for the
nous the last conversation was made with, the `ai_chan` setting), `preset` (default `read-only`)
and `task` (text, required, not empty), and MUST be a write. The conversation's title MUST be the
first line of `task`, cut at 80 characters, until `aichan.rename` gives it another.

**18.2.2** `aichan.create` MUST record the conversation, make its scratch directory (Section 4.16.3 of [DAEMON-FILES]), start its host as Section 18.5.1 states, and, once that host has taken the start,
write its `nous` as the `ai_chan` setting (Section 5.3 of [DAEMON-SETTINGS]) and be answered with `id`,
`workspace` (the workspace of its host) and `slot`. A conversation refused MUST NOT change that
setting.

**18.2.3** `aichan.create` MUST be refused 400 with `An Ai-chan's scope is daemon, workspace or
epic.` for another `scope`; `A <scope> scope names its workspace.` for a `workspace` missing; `A
daemon scope names no workspace and no epic.` and `A workspace scope names no epic.` for a parameter
given that the scope does not take; `An epic scope names its epic.` for an `epic` missing; `An
Ai-chan's preset is read-only or danger-full-access.` for another `preset`; `Name Ai-chan's nous:
the ai_chan setting names none.` for a `nous` of `""` where that setting names none; `<nous> is not
a nous or an agent spec.` for a `nous` that names no agent (Section 4.1 of [DAEMON-AGENTS]); and
`Tell Ai-chan something to start with.` for an empty `task`. It MUST be refused as Section 3.2
states for a `workspace` that names no directory, 404 `There is no epic <epic> in <workspace>.` for
an `epic` not run in that workspace, and 409 with the host's `why` where its host refuses the start.

### 18.3. `aichan.list`

**18.3.1** `aichan.list` MUST take no parameter and MUST answer `conversations`, one per
conversation, newest first, each with `id`, `title`, `scope`, `workspace` (the workspace of its
host), `epic` (the epic name of an `epic` scope, else `""`), `nous`, `preset`, `slot`, `state`,
`created` (`YYYY-MM-DDTHH:MM:SSZ`, in UTC), `latest` and `updated`.

**18.3.1.1** `latest` MUST be what was last said in the conversation as its entry keeps it (Section
4.16.2 of [DAEMON-FILES]): the `task` it was made with until Ai-chan has answered, and from then on her
last answer, in either case with every run of whitespace made one space and cut at 120 characters;
and `updated` MUST be when that was said, as `created` is written.

**18.3.1.2** While a host holds a conversation, the daemon MUST write its `latest` and its `updated`
down each time Ai-chan ends a turn on another answer. For a conversation whose entry keeps no
`latest`, one an earlier hmz made, `aichan.list` MUST read the last thing its chat's assistant said
out of its record, else its task, else `""`, and MUST write that down as its `latest`, with its
`created` as its `updated`; where it names a record that cannot be read, one not yet moved among the
chats (Section 17.9.1 of [DAEMON-AGENTS]), `aichan.list` MUST answer `""` and its `created`, and MUST
write neither down.

**18.3.2** `state` MUST be `running` while a host holds the conversation and its turn is open,
`waiting` while a host holds it between turns, and `folded` while no host holds it.

**18.3.3** `aichan.list` MUST NOT start a host.

### 18.4. `aichan.forget`

**18.4.1** `aichan.forget` MUST take `id` (integer, required), MUST be a write, MUST close the
conversation's host where one holds it (Section 10.4), MUST forget it as Section 4.16.4 of
[DAEMON-FILES] states, and MUST answer `{}`.

**18.4.2** An `id` of no conversation MUST be refused 404, `There is no Ai-chan #<id>.`

### 18.5. Ai-chan hosts

**18.5.1** The host of an `ai:` host key MUST, as it starts, have its conversation's chat (Section
20.2 of [DAEMON-AGENTS]), with what Section 20.2 of [DAEMON-AGENTS] names from the conversation's
record, its assistant the conversation's `nous`, and `HUMANIZE_AICHAN_LINK` naming the socket of its
scoped link (Section 4.3.1 of [DAEMON-ENVIRONMENT]): anew, with the task of `aichan.create` as the
first message, the first time; and carrying on its recorded chat, waiting between turns, every later
time.

**18.5.2** `epic.attach` naming the `ai:` host key of a conversation whose host has gone, or is
going as it is attached to, MUST start that host as Section 18.5.1 states and attach to it;
`epic.attach` and `hosts.open` naming an `ai:` host key of no conversation MUST be refused 404,
`There is no Ai-chan conversation <slot>.`

**18.5.3** `epic.stop` and `chat.stop` on an Ai-chan host MUST interrupt Ai-chan's open turn and
leave the conversation between turns (Section 20.2.2 of [DAEMON-AGENTS]); while no turn is open each
MUST be refused with `Ai-chan is not answering, so there is nothing to stop`.

**18.5.4** An Ai-chan host MUST fold its conversation as Section 10.6.3 states, and MUST then go
once it is idle.

### 18.6. Scoped links

**18.6.1** The session of an Ai-chan conversation MUST come over its scoped link, admitted and
held to the conversation's reach (Section 17) as Section 3.8 of [RPC] states.

### 18.7. `aichan.rename`

**18.7.1** `aichan.rename` MUST take `id` (integer, required) and `title` (text, 1 to 240
characters), MUST be a write, MUST record `title` as the conversation's title with its white space
runs collapsed to single spaces, whether or not a host holds the conversation, and MUST answer
`{}`.

**18.7.2** A `title` of white space alone MUST be refused 400, `A conversation's title says
something.`, and an `id` of no conversation 404, `There is no Ai-chan #<id>.`

## 19. Envs of an epic

### 19.1. General

**19.1.1** Each method of Section 19 MUST take `workspace` and `slot`, naming a host; each but
`hosts.env.list` MUST also take `env` (text, required), the name of an env role of the epic going on
that host. Each MUST be carried out by that host, on that env, as the epic's flow would carry it out
through the env (Section 7 of [DAEMON]), without attaching to the host and without telling the
epic.

**19.1.2** A `path` MUST be read relative to the env's workdir; a `path` that leaves the workdir,
by `..`, as an absolute path outside it or through a symbolic link, MUST be refused 400, `<path> is
outside the env <env>.`

**19.1.3** A host with no epic going MUST refuse 409, `no flow is running, so no env is open`; an
`env` naming no env role of that epic MUST be refused 404, `The epic has no env <env>.`; and an env
that cannot do what is asked MUST be refused 409, `The env <env> cannot <what>.`, `<what>` being
`read files`, `write files`, `run commands` or `search files`.

**19.1.4** `hosts.env.write` and `hosts.env.exec` MUST be writes, and `hosts.env.list`,
`hosts.env.read` and `hosts.env.grep` MUST NOT.

### 19.2. `hosts.env.list`

**19.2.1** `hosts.env.list` MUST answer `envs`, one per env role of the epic going on the host, each
with `name` (the role), `kind` (the env's kind, Section 7 of [DAEMON]), `workdir` (its workdir
on its machine) and `can` (those of `read`, `write`, `exec` and `grep` the env offers).

### 19.3. `hosts.env.read`

**19.3.1** `hosts.env.read` MUST take `path` (text, required), `offset` (default `0`) and `length`
(default and at most `1048576`), and MUST answer `text` (the bytes of the file from `offset`, at
most `length` of them, read as UTF-8, each byte that is not of valid UTF-8 replaced by U+FFFD),
`size` (the file's length in bytes) and `eof` (whether they reach its end).

**19.3.2** A `path` that names no file MUST be refused 404, `There is no file <path> in <env>.`

### 19.4. `hosts.env.write`

**19.4.1** `hosts.env.write` MUST take `path` (text, required) and `text` (text, required), MUST
write `text` as UTF-8 as the whole of that file, making the directories it lies in, and MUST answer
`size`, the bytes written.

### 19.5. `hosts.env.exec`

**19.5.1** `hosts.env.exec` MUST take `argv` (a list of text, required, not empty) and `seconds`
(1 to 3600, default `120`), MUST run `argv` in the env's workdir, and MUST answer `code` (its exit
status, or `null` where it was killed once `seconds` had passed), `stdout` and `stderr` (each the
last 1048576 bytes it wrote there, read as `hosts.env.read` reads them).

**19.5.2** An empty `argv` MUST be refused 400, `hosts.env.exec runs a command: give argv.`

### 19.6. `hosts.env.grep`

**19.6.1** `hosts.env.grep` MUST take `pattern` (text, required, an extended regular expression of
POSIX), `path` (default `.`) and `limit` (1 to 2000, default `200`), MUST search every file under
`path`, and MUST answer `matches`, at most `limit` of them, each `path` (relative to the workdir),
`line` (from 1) and `text` (the line, cut at 400 characters), and `more` (whether there were more).

## 20. Environments

### 20.1. General

**20.1.1** A **call to an environment** is a method of Section 20. Each MUST take `sub`, an epic
subscription, as a call to an epic does (Section 6.1.1), and exactly the fields its paragraph
lists; every one but `env.term.input`, `env.term.resize`, `env.term.ack` and `env.term.close` MUST
take `env`, the `id` of one entry of the snapshot `envs` (Section 20.2).

**20.1.2** The host the subscription is attached to MUST carry out a call to an environment, and
the call MUST be answered as Section 5.2 states, with the refusals of this section as `why`.

**20.1.3** A call to an environment MUST be carried out apart from the order of Section 5.3.1,
so that no other call waits on it.

**20.1.4** `env.write`, `env.mkdir`, `env.rename`, `env.remove`, `env.git.stage`,
`env.git.unstage`, `env.git.discard`, `env.git.commit` and `env.git.rewind` MUST be writes.

**20.1.5** A `path` MUST name a path of the env machine: relative to the env's workdir, or an
absolute POSIX path. Bytes -- `data`, `replay`, `old` and `new` -- MUST be base64 [RFC4648].

**20.1.6** A call to an environment MUST reach only what the env serves, as Section 7.14 of
[DAEMON] states, whatever its role declares.

**20.1.7** A call to an environment MUST be refused with the first of these that holds:

| Where | `why` |
| --- | --- |
| `env` names no entry of `envs` | `There is no environment <id>.` |
| The env has closed, or its epic is over | `That environment has closed.` |
| The env does not serve what the call needs | `<role>: this environment has no <what>.` |
| `term` names no terminal of the host | `There is no terminal <term>.` |
| `path` names nothing | `No such file: <path>` |

`<what>` MUST be `files` for the calls of Section 20.3, `shell` for those of Section 20.4, and
`git` for those of Section 20.5.

**20.1.8** Each write of Section 20, and `env.term.open` opening a terminal, MUST be recorded
with `env_used` (Section 7.2.4) once it is carried out, `what` being, in the order of Section
20.1.4, `wrote`, `made`, `renamed`, `removed`, `staged`, `unstaged`, `discarded`, `committed` and
`rewound`, and `opened a terminal`; `path` MUST be the `path` the call named, where it named one.
What is typed into a terminal and what a terminal prints MUST NOT be recorded.

### 20.2. The snapshot `envs`

**20.2.1** `envs` MUST hold one entry per environment of the epic going, or of the last one, of
its host -- every root env of its roles, and of a chat its workspace, and every derived env -- each
root env in the order of its roles, and each derived env after the env it was derived from.

**20.2.2** Each entry MUST carry: `id`, text a client MUST NOT read anything into, the same for one
env for the life of its host; `role`, the env role; `chain`, the env's label, its role followed by
each derivation that made it (Section 7.4 of [DAEMON]); `parent`, the `id` of the env it was
derived from, or `null`; `run`, its epic number; `backend`, its kind (Section 7.1.1 of
[CONCEPTS]); `provider` (Section 7.1.2 of [CONCEPTS]); `workdir` (Section 7.1.4 of
[CONCEPTS]); `available`, whether the calls of Section 20 reach it at all; `open`, whether it is
open; `caps`; `declared`; and `facts`, `{cpu, memory, gpu_count, gpu_memory}` as its probe found
them (Section 7.1.4 of [DAEMON]), each `null` where not found.

**20.2.3** `caps` and `declared` MUST each be a list of the names `files`, `shell`, `bash`, `git`,
`git_worktree`, `rewind`, `scratch` and `temp_clone`, which stand for `FilesEnvMixin`,
`ShellEnvMixin`, `BashEnvMixin`, `GitEnvMixin`, `GitWorktreeEnvMixin`, `RewindableEnvMixin`,
`ScratchDirEnvMixin` and `TemporaryClonedDirEnvMixin`: `caps` those the env serves (Section 7.2.2 of [DAEMON] and Section 7.2.2 of [DAEMON]), `declared` those its role declares.

**20.2.4** A host MUST send `envs` again whenever an env is opened, derived, destroyed or closed,
and when an epic starts.

### 20.3. Files

**20.3.1** `env.list` MUST take `path`, and MUST answer `path`, that directory as an absolute
path, and `entries`, one per entry of it, directories first and then by name, each `name`, `kind`
(`file`, `dir`, `link` or `other`), `size` (bytes), `mtime` (Unix seconds, with a fraction) and, of
a link, `target`.

**20.3.2** `env.stat` MUST take `path`, and MUST answer that path as an entry of `env.list` is
answered, with `path` as an absolute path.

**20.3.3** `env.read` MUST take `path`, `offset` (integer, `0`) and `length` (integer, 1 048 576,
and at most that), and MUST answer `data`, at most `length` bytes of the file from `offset`; `size`
and `mtime`, of the whole file; `etag`, the SHA-256 of the whole file in lowercase hexadecimal; and
`eof`, whether `data` reaches the end of the file.

**20.3.4** `env.find` MUST take `limit` (integer, 20 000), and MUST answer `paths`, at most `limit`
files of the env's workdir relative to it, and `truncated`, whether there were more: in a git
repository the files `git ls-files -co --exclude-standard` lists, and elsewhere every file but those
under a directory named `.git` or `node_modules`.

**20.3.5** `env.search` MUST take `query` (text, required, not empty), `regex` (boolean, `false`:
whether `query` is a regular expression rather than literal text), `case` (boolean, `false`:
whether case counts), `glob` (text, `""`: where not empty, the glob a file's path MUST match) and
`limit` (integer, 2 000), and MUST answer `matches`, at most `limit`, each `path` (relative to the
workdir), `line` and `column` (each counting from 1) and `text` (the line), and `truncated`, whether
there were more. It MUST search the files `env.find` would list, with `rg` where it is on the env
machine's `PATH`, else with `grep`, skipping binary files.

**20.3.6** `env.write` MUST take `path`, `data` (required) and `if_match` (text or `null`, `null`),
MUST make the file hold exactly `data`, and MUST answer the file's new `etag`, `size` and `mtime`.
With `if_match` `null` it MUST write whatever the file holds; with `if_match` `""` it MUST write
only where there is no file at `path`; with any other `if_match` it MUST write only where the file's
`etag` is `if_match`. A write refused for `if_match` MUST be refused with `<path> changed since you
read it.` and MUST leave the file as it was.

**20.3.7** `env.mkdir` MUST take `path`, and MUST make that directory and every missing directory
above it; `env.rename` MUST take `path` and `to`, and MUST move `path` to `to`; `env.remove` MUST
take `path`, and MUST remove it and everything under it. Each MUST answer `{}`.

### 20.4. Terminals

**20.4.1** A **terminal** is a process a client runs in an env under a pseudo-terminal, as Section
7.14 of [DAEMON] states. A host MUST give each terminal an id, text that names no other
terminal of the host. A client **views** a terminal from when it opens it or attaches to it again
with `env.term.open` until the terminal ends, it closes it, or it leaves (Section 5.4).

**20.4.2** `env.term.open` MUST take `cols` and `rows` (integers, required, at least 1) and `term`
(text). Without `term` it MUST start a terminal of that size in the env's workdir, and MUST answer
`term`, its id; `shell`, the command it runs as a list of words, or `null` where it runs the login
shell of Section 7.14.5 of [DAEMON]; and `replay`, `""`. With `term`, a terminal of that env,
it MUST start no terminal, MUST resize that one to `cols` and `rows`, and MUST answer as without,
`replay` being what that terminal kept (Section 7.14.7 of [DAEMON]).

**20.4.3** What a terminal prints MUST be sent to every client that views it, and to no other,
as the message `term`, carrying `term` and `data`: at most 64 KiB each, of what the terminal printed
over about 16 milliseconds, in order. When a terminal ends, every client that views it MUST be
sent `term_exit`, carrying `term` and `status`, its exit status, `128 + n` where signal `n` ended
it. Neither is a history record nor a snapshot (Section 7.5).

**20.4.4** `env.term.input` MUST take `term` and `data` (required), and MUST type `data` into the
terminal; `env.term.resize` MUST take `term`, `cols` and `rows` (as `env.term.open` takes them), and
MUST resize the terminal; each MUST answer `{}`.

**20.4.5** `env.term.ack` MUST take `term` and `bytes` (integer, required), the bytes of `data` of
that terminal this client has drawn since its last `env.term.ack`, and MUST answer `{}`.

**20.4.6** A host MUST NOT send a client more of a terminal's output while more than 1 MiB of
what it sent that client of that terminal is not acknowledged, and MUST stop reading the terminal
while every client that views it is so far behind, so that what the terminal prints waits in the
terminal rather than in the host or the daemon (Section 5.10 of [RPC]).

**20.4.7** `env.term.close` MUST take `term`, MUST kill that terminal as Section 7.14.6 of
[DAEMON] states, and MUST answer `{}`.

**20.4.8** `env.term.list` MUST answer `terms`, every terminal of that env that is alive or that
a client still views, each `term`, `env`, `title` (a name for the user), `cols`, `rows` and
`alive`.

**20.4.9** A terminal MUST outlive every client that views it, as Section 7.14.6 of [DAEMON]
states; any number of clients MAY view it concurrently, and each MAY type into it.

**20.4.10** `env.term.open` and `env.term.input` on a session over an untrusted carrier (Section
3.5 of [RPC]) MUST be refused with `Terminals are off for paired devices; turn on
envs.paired_terminals.` unless the setting `envs.paired_terminals` of the daemon's machine is `true`
(Section 5.12 of [DAEMON-SETTINGS]), read at each call.

### 20.5. Git

**20.5.1** The calls of Section 20.5 MUST work the git repository the env's workdir is in, with
git's optional locks off (`--no-optional-locks` and `GIT_OPTIONAL_LOCKS=0`), no pager
(`GIT_PAGER=cat`) and paths unquoted (`core.quotepath=off`), and MUST be refused with `<role>: this
environment has no git.` where the env serves neither `GitEnvMixin` nor `GitWorktreeEnvMixin`, or
its workdir is in no repository.

**20.5.2** `env.git.status` MUST answer `root`, the repository's top directory; `branch`, the branch
checked out, or `null` where none is; `head`, the commit checked out, or `null` before the first;
`upstream`, the branch's upstream, or `null`; `ahead` and `behind`, the commits the branch is ahead
of and behind its upstream; and `files`, each `path` (relative to `root`), `orig` (where it was
renamed or copied from, only where it was), `index` and `worktree` (the `X` and `Y` characters of
`git status --porcelain=v2`, `.` for unchanged and `?` for untracked) and `state` (`conflict` for an
unmerged path, `untracked` for an untracked one, `changed` otherwise).

**20.5.3** `env.git.diff` MUST take `path` and `staged` (boolean, `false`), and MUST answer `old`
and `new`, the two sides of that file's change -- the index and the worktree, or with `staged` the
commit checked out and the index -- each `null` where that side has no such file, and `binary`,
whether git reads either side as binary.

**20.5.4** `env.git.log` MUST take `limit` (integer, 50), and MUST answer `commits`, at most
`limit` commits from the one checked out, newest first, each `hash`, `parents`, `author`, `date`
(ISO 8601) and `subject`.

**20.5.5** `env.git.stage`, `env.git.unstage` and `env.git.discard` MUST each take `paths`
(required, not empty): `env.git.stage` MUST add those paths to the index, removals included;
`env.git.unstage` MUST make the index of those paths that of the commit checked out; and
`env.git.discard` MUST make the worktree of those paths that of the index, and remove those that are
untracked. Each MUST answer `{}`.

**20.5.6** `env.git.commit` MUST take `message` (text, required, not empty) and `amend` (boolean,
`false`), MUST commit the index with that message, amending the commit checked out where `amend` is
`true`, and MUST answer `head`, the new commit.

**20.5.7** `env.git.snapshots` MUST answer `snapshots`, the refs `refs/hmz/snapshots/<name>` kept in
the env's repository, oldest first by the second they were taken in and by name within one second;
`env.git.rewind` MUST take `ref`, one of them, MUST restore the worktree to it -- its commit, its
index and its files, untracked files as untracked, removing every file neither in it nor ignored,
and leaving ignored files and a `.hmz/` directory at the top of the worktree as
they are -- and MUST answer `{}`.

**20.5.8** `env.git.rewind` MUST be refused with `<role> is working here; stop it first`, `<role>`
the role of the session, while a session working in that env has a turn open.

## 21. Chats

### 21.1. `chat.start`

**21.1.1** `chat.start` MUST take `workspace`, `slot` (a chat host key, or `chat:` alone for a new
one, `chat:`), `agent` (an agent spec, as `epic.start` takes one for a role), `task` (text,
required; not empty but with `resume`), `resume` (the name of a chat of the workspace, `null`),
`prefer` (`native`, `flow` or `null`), `permission` (`read-only`, `workspace-write`,
`danger-full-access` or `null`), `worktree` (boolean, `false`), `env` (an env spec, or `null`) and
`remember` (boolean, `false`), and MUST be a write.

**21.1.2** `chat.start` MUST start the host of that host key as `epic.attach` does (Section 5.1.2),
without attaching to it, MUST start a chat there (Section 17 of [DAEMON-AGENTS]) with `agent` as its
assistant and `task` as its first message, and MUST be answered with `slot` and `chat`, the chat's
name (Section 8.1.12 of [CONCEPTS]).

**21.1.3** With `resume`, `chat.start` MUST carry on the chat of that name (Section 17.8 of
[DAEMON-AGENTS]), `task` being its next turn, with `agent` where given and the chat's own agent
otherwise.

**21.1.4** With `prefer`, `chat.start` MUST record it as the chat's override (Section 17.10.8 of
[DAEMON-AGENTS]).

**21.1.5** With `remember` `true`, `chat.start` MUST write `agent` as the chat agent of the
workspace (Section 6.1.9 of [DAEMON-SETTINGS]) once the host has taken the start; a refused start MUST
leave it as it was.

**21.1.6** `chat.start` MUST be refused 400 with `a chat starts with something said` for an empty
`task` without `resume`, `<slot> is not a chat slot.` for a host key that is not one, `an agent for
the chat is named` for a missing `agent` without `resume`, `permission is read-only, workspace-write
or danger-full-access` for a `permission` that is none of them, and the reason of Section 17.1.4 of
[DAEMON-AGENTS] for an agent it refuses; 404 with `<resume> is not a chat of <workspace>.` for a
`resume` that names none, an epic an earlier hmz recorded for a chat that the daemon has not yet
moved among them (Section 17.9.1 of [DAEMON-AGENTS]); and 409 with `a chat is already going on
<slot>` for a host key whose host holds one.

**21.1.7** With `permission`, `chat.start` MUST start the chat with that permission (Section 17.2.1 of [DAEMON-AGENTS]); without it, with `workspace-write`, or, with `resume`, with the permission the
chat records (Section 17.2.1 of [DAEMON-AGENTS]).

**21.1.8** With `worktree` `true`, `chat.start` MUST start the chat in a new git worktree of the
workspace (Section 17.3.1 of [DAEMON-AGENTS]); it MUST be refused 400 with `a chat carried on works
where it worked` where `resume` is given too, and with what git said where no worktree can be added,
no chat being recorded.

**21.1.9** With `resume` and an empty `task`, `chat.start` MUST carry the chat on with nothing said
(Section 17.8.2 of [DAEMON-AGENTS]): its host MUST hold the chat's workspace open (Section 20.2.1) and
wait between turns, and what `chat.say` then says MUST be the turn that carries it on. Where a host
already holds that chat, `chat.start` MUST start nothing and MUST be answered with that host's
`slot` and the chat's name. With `resume` and a `task` that is not empty, where a host holds that
chat and nothing has been said to it since it was so carried on, `chat.start` MUST start nothing,
MUST set the `prefer` and the `permission` it gives, MUST say `task` to that host as `chat.say` says
it (Section 21.2), which carries the chat on, and MUST be answered with that host's `slot` and the
chat's name; where `agent` names another agent than that host's, the daemon MUST instead first end
the chat there as an empty `chat.say` does and start it as though no host had held it. Where a host
holds that chat and something has been said to it, `chat.start` with a `task` that is not empty MUST
be refused 400 with `<resume> is going on already`. Calls with one `resume` made concurrently MUST
be answered as though made one after another.

**21.1.10** With `env`, `chat.start` MUST start the chat in that env (Section 17.3.2 of
[DAEMON-AGENTS]), in a new worktree made there where `worktree` is `true` too; with `resume`, it MUST
carry the chat on in that env, which is a move (Section 17.3.4 of [DAEMON-AGENTS]) -- made on the
host that holds the chat, where one does and the chat is not in that env already, before `task` is
said there, and made there too where `task` is empty; a move refused there MUST refuse the call as
`chat.move` is refused. It MUST be refused 400, in the words an env spec that cannot be read is
refused with ([CONCEPTS]), for an `env` that is not one, and as Section 17.1.4 of [DAEMON-AGENTS]
states for one that cannot be reached or that the agent cannot be put in, no chat being recorded.

### 21.2. `chat.say`

**21.2.1** `chat.say` MUST take `workspace`, `slot` and `text` (text, required), MUST be a write,
and MUST be answered `{}`.

**21.2.2** `chat.say` MUST serve `text` as Section 17.10 of [DAEMON-AGENTS] states, and MUST otherwise
say it to the chat: as the next turn between turns, into the open turn where its harness accepts a
message mid-turn, and held for the next turn otherwise (Section 17.5 of [DAEMON-AGENTS]); an empty
`text` MUST end the chat (Section 17.5.2 of [DAEMON-AGENTS]).

**21.2.3** A line `chat.say` delivers, holds, has refused or drops MUST be recorded as Section
8.1.6 states for `epic.say`.

**21.2.4** `chat.say` MUST be refused 400, naming the line, for a `$` line that names a flow and for
a name Section 17.10.6 of [DAEMON-AGENTS] keeps, which the client serves; 404 as Section 4.1.1 states
where no host holds the host key; and 409 with `this chat has folded away; carry it on with
chat.start` on a chat host that has folded (Section 10.6).

### 21.3. `chat.commands`

**21.3.1** `chat.commands` MUST take `workspace` and `slot`, and MUST answer `entries`,
`prefer`, `prefer_from`, `permission` and `listed`.

**21.3.2** `entries` MUST hold the catalogue of the chat's conversation (Section 17.10.1 of
[DAEMON-AGENTS]), or, before it has opened, what the catalogue of its harness holds without one, each
`sigil`, `name`, `about`, `how` and `source` `native`; then each name Section 17.10.6 of
[DAEMON-AGENTS] keeps, with `source` `hmz` and `how` `""`; then each flow on offer in the workspace,
with sigil `$`, `source` `flow` and `how` `""`.

**21.3.3** `prefer` MUST be the chat's preference, `native` or `flow`, and `prefer_from` MUST be
`chat` where the chat overrides it and `settings` otherwise.

**21.3.4** `listed` MUST be whether the catalogue is all its harness lists, which it is once the
chat's conversation has taken a turn (Section 17.10.4 of [DAEMON-AGENTS]).

**21.3.5** `permission` MUST be the chat's permission as it was last set (Section 17.2.1 of
[DAEMON-AGENTS]), or `null` for an Ai-chan conversation.

### 21.4. `chat.set`

**21.4.1** `chat.set` MUST take `workspace`, `slot` and either or both of `prefer` (`native` or
`flow`) and `permission` (`read-only`, `workspace-write` or `danger-full-access`), MUST be a write,
and MUST be answered `{}`. It MUST record `prefer` as the chat's override (Section 17.10.8 of
[DAEMON-AGENTS]), and MUST set `permission` as the chat's permission, which holds from its next turn
(Section 17.2.3 of [DAEMON-AGENTS]).

**21.4.2** `chat.set` MUST be refused 400 for a `prefer` that is neither, with `permission is
read-only, workspace-write or danger-full-access` for a `permission` that is none of them, and with
`chat.set takes prefer or permission` where it is given neither; 409 with `an Ai-chan conversation
keeps its permission` for a `permission` on a host of hers; and as `chat.say` is for a host key no
host holds or a chat that has folded.

### 21.5. `chat.list` and `chat.get`

**21.5.1** `chat.list` MUST take `workspace` (only that workspace's chats, reading the chats of a
workspace since removed; every workspace's where absent), `archived` (boolean, `false`: `true` for
the archived chats alone, otherwise those not archived alone), `q` (text found in the title, the
first message or the name), `offset` (default `0`) and `limit` (default `50`, at most `200`), and
MUST answer `chats` (chat rows, newest begun first), `total`, `offset` and `limit`.

**21.5.2** A chat row MUST hold `id` (the chat's name), `title` (Section 17.11.1 of [DAEMON-AGENTS],
cut at 240 characters), `workspace`, `folderless` (whether that workspace is folderless, Section
2.5.1), `workdir` (where its assistant works: the workspace, or the worktree of Section 17.3.1 of
[DAEMON-AGENTS], or the directory of the env it was started in or moved to), `env` (the env its
assistant works in, as an env spec: `local/<workdir>` for a directory of this machine, Section
17.3.2 of [DAEMON-AGENTS]; of a chat a host holds, the env that host's status says where it says one,
Section 4.4.1, so that a chat moved with nothing said yet reads as where it now works), `agent` (its
assistant as an agent spec), `model`, `began`, `updated` (when its record was last written),
`state`, `slot` (the host key of the host holding it, `""` for none), `asking` (the questions its
assistant asked mid-turn and waits on, each `<run>:<question>`), `permission` (Section 17.2.1 of
[DAEMON-AGENTS]), `archived` (boolean) and `spent` (as an epic row's, Section 13.2.1).

**21.5.3** `state` MUST be the first of these that holds: `asking`, where a host holds the chat
and its assistant waits on an answer mid-turn; `turn`, where a host holds it and its turn is open;
`going`, where a host holds it between turns, or another process holds it; `failed`, where it ended
failed (Section 17.5.5 of [DAEMON-AGENTS]); and `resting` otherwise.

**21.5.4** `chat.get` `{chat, trace}` MUST answer the chat row of the chat of that name, of
whichever workspace, with `at` (its directory), `task` (its first message, whole), `prefer` (its
override, `""` for none), `forked` (the name of the chat it was forked from, `""` for none),
`adopted` (the harness session it was made from, `<harness>:<id>`, `""` for none),
`agents` and `sessions` (as `runs.get` answers them, Section 13.3.1), `earlier` (the number of its
sessions it opened before it was last carried on), `backup` and `backed` (as an epic row's); and,
with `trace` `true`, `trace`, what `runs.trace` answers as `sessions` for an epic (Section 13.4),
read of the chat's sessions.

**21.5.5** A `chat` that names no chat MUST be refused 404, `There is no chat <name>.`, by every
method of Section 21 that takes `chat`.

**21.5.6** `chat.list` MUST leave out every Ai-chan conversation, kept or forgotten, and the one the
host of an `ai:` host key holds (Section 20.6.3 of [DAEMON-AGENTS]); every method of Section 21.7
MUST refuse one as Section 21.5.5 states; and `chat.get` MUST answer one.

### 21.6. `chat.stop`

**21.6.1** `chat.stop` MUST take `workspace` and `slot`, MUST be a write, and MUST be answered
`{}`. It MUST interrupt the chat's open turn and leave the chat between turns, as Section 17.6.3 of
[DAEMON-AGENTS] states; it MUST NOT end the chat.

**21.6.2** `chat.stop` MUST be refused 409 with `no turn is open, so there is nothing to stop`
while no turn is open, and as `chat.say` is for a host key no host holds or a chat that has folded
(Section 21.2.4).

### 21.7. `chat.rename`, `chat.agent`, `chat.fork`, `chat.archive`, `chat.unarchive`, `chat.backup` and `chat.delete`

**21.7.1** Each method of this section MUST take `chat` (a chat's name, required) and MUST be a
write; each MUST act on the chat whether or not a host holds it, except as stated.

**21.7.2** `chat.rename` MUST take `title` (text, 1 to 240 characters), MUST record it as the chat's
title with its white space runs collapsed to single spaces (Section 17.11.1 of [DAEMON-AGENTS]), and
MUST be answered with the chat row; a `title` of white space alone MUST be refused 400.

**21.7.3** `chat.fork` MUST make the fork of Section 17.11.2 of [DAEMON-AGENTS] and MUST be answered
with `chat`, the new chat's name. It MUST be refused 409, saying why, while the chat's turn is open,
while a process that is no host holds the chat, and where the chat's conversation is not kept in the
chat's directory.

**21.7.4** `chat.archive` and `chat.unarchive` MUST record the chat as archived or as not
(Section 17.11.3 of [DAEMON-AGENTS]) and MUST be answered with the chat row.

**21.7.5** `chat.backup` MUST take `to` (target names; absent for the targets the chat was
started with), MUST back the chat up as `runs.backup` backs up an epic (Section 13.5), and MUST be
answered and refused as `runs.backup` is.

**21.7.6** `chat.delete` MUST remove the chat's directory (Section 17.11.4 of [DAEMON-AGENTS]), and
with it the directory of the chat's folderless workspace as Section 4.17.2 of [DAEMON-FILES] states, and
MUST be answered `{}`. Where a host holds the chat between turns, the daemon MUST first end the chat
there as an empty `chat.say` does (Section 21.2). It MUST be refused 409 with `Chat <name> has a
turn open; delete it once it is done.` while the chat's turn is open or a process that is no host
holds the chat.

**21.7.7** `chat.agent` MUST take `agent` (an agent spec, as `chat.start` takes one, required), MUST
give the chat that agent as Section 17.4.1 of [DAEMON-AGENTS] states, and MUST be answered with the
chat row. Where a host holds the chat, the daemon MUST have that host take the agent up as Section
17.4.2 of [DAEMON-AGENTS] states, a host that stands by with nothing said (Section 21.1.9) included,
which MUST then be the host a `chat.start` that carries the chat on is answered with; where none
does, the daemon MUST record the agent in the chat's record and MUST start no host. It MUST be
refused 400, in the words `chat.start` refuses it with, for an `agent` that is not one; 409, in the
words of Section 17.4.1 of [DAEMON-AGENTS], for one of another harness or account and for a harness
that takes no other model or effort; 409 with `Ai-chan's nous does not change while the conversation
lasts; to change it, make another conversation.` on a host of hers; and 409 with `Chat <name> has a
turn open; change its model once it is done.` while a process that is no host holds the chat. A call
made concurrently with a `chat.start` that carries the same chat on MUST be answered as though made
before or after it.

### 21.8. `chat.harness.list`, `chat.harness.get` and `chat.harness.adopt`

**21.8.1** `chat.harness.list` MUST take `workspace` (required), `offset` (default `0`) and `limit`
(default `50`, at most `200`), and MUST answer `sessions` (harness session rows, last written
first), `total`, `offset` and `limit`. It MUST answer whatever the setting `harness_sessions` holds:
that setting governs what a client lists (Section 17.12.2 of [DAEMON-AGENTS]), not what the daemon
answers.

**21.8.2** The harness sessions of a workspace (Section 17.12 of [DAEMON-AGENTS]) MUST be the
sessions that each of the harnesses `claude`, `codex`, `grok`, `pi`, `omp`, `qwen`, `kimi`, `mcode`,
`dsh`, `opencode`, `mimo` and `agy` installed on the daemon's machine keeps in its own home, that
worked in the directory of that workspace, that no other session started or was forked into, and
that no chat and no epic of the machine records as opened (`opened`, Section 6.5.4 of [DAEMON-FILES])
by that harness under that session id. A harness whose home is within `<data>`, or cannot be read,
MUST list none and MUST NOT fail the call.

**21.8.2.1** Where a session worked MUST be read, for `kimi`, from `workDir` of the `state.json`
of the session's directory; for `mcode`, from `workspaceDir` of the session's record in
`v2/sqlite/runtime-state.sqlite`; for `opencode` and `mimo`, from `directory` of the session's row
of the table `session` of `opencode.db` and `mimocode.db`; and for `agy`, from `workspace_uris` of
the conversation's row of the table `conversation_summaries` of `conversation_summaries.db`. A
`dsh` session whose log is compressed MUST NOT be listed.

**21.8.3** A harness session row MUST hold `id` (the id its harness gave the session), `harness`,
`title` (the first line the user said in it, cut at 240 characters, `""` where the head of its log
gives none; for `opencode`, `mimo` and `agy`, the first line of the title the harness keeps for it,
and for an `agy` conversation that has none, of its `preview`, cut alike), `workspace`, `model` (the
model it last ran on, `""` where its log gives none, and for `agy`), `began`, `updated` (when its
log was last written; for `opencode` and `mimo`, when its row says it was last updated) and
`continuable` (boolean: `true` for a session of `claude`, `codex`, `grok`, `pi`, `omp` or `qwen`,
`false` for any other).

**21.8.4** To list harness sessions the daemon MUST read no more of a session's log than its
first 128 KiB and its last 128 KiB, and of a database that holds every session of a harness no more
than the rows that say its sessions: no row of what was said in one.

**21.8.5** `chat.harness.get` MUST take `workspace`, `harness` and `session` (each required) and
`trace` (boolean), and MUST answer the harness session row of that session; with `trace` `true`,
with `trace` as `chat.get` answers it (Section 21.5.4), read of that session and of the sessions
it started. A session that is no harness session of the workspace MUST be refused 404, `There is no
<harness> session <session> of <workspace>.`, by `chat.harness.get` and by `chat.harness.adopt`.

**21.8.6** `chat.harness.adopt` MUST take `workspace`, `harness` and `session` (each required) and
`agent` (an agent spec of that harness), MUST be a write, MUST make the chat of Section 17.12.3 of
[DAEMON-AGENTS], recorded as Section 6.12.12 of [DAEMON-FILES] states, and MUST be answered with `chat`,
the new chat's name. It MUST be refused 409 with `A session of <harness> cannot be continued in a
chat.` for a harness whose sessions are not continuable (Section 21.8.3), and 409, saying why, for
an `agent` of another harness, for a session that gives no model where `agent` is absent, and where
the session's files cannot be copied.

### 21.9. `chat.move`

**21.9.1** `chat.move` MUST take `workspace`, `slot` and `env` (an env spec, required), MUST be a
write, MUST move the chat that host holds to that env as Section 17.3.4 of [DAEMON-AGENTS] states,
and MUST be answered with `env`, where the chat works from then on, written likewise.

**21.9.2** `chat.move` MUST be answered only once the env has been reached and the chat's assistant
settled for it. It MUST be refused 400, in the words an env spec that cannot be read is refused with
([CONCEPTS]), for an `env` that is not one; 409 with `a turn is open; move the chat once it is done`
while the chat is not between turns; 409 with `The chat stays where it was: <reason>` for an env
that cannot be reached or made, or where a harness choice of `None` cannot hold the assistant's
harness (Section 17.3.4 of [DAEMON-AGENTS]); 409 with `<env>
did not answer, so the chat stays where it was` where the env has not answered within 120 seconds;
409 with `an Ai-chan conversation works where it was made` on a host of hers; and as `chat.say` is
for a host key no host holds or a chat that has folded (Section 21.2.4). A move refused MUST leave
the chat as it was.

**21.9.3** Once a chat is moved, the host MUST list the chat's env anew (Section 20), and the
panes of the chat MUST be those of the env it works in.

## 22. Security Considerations

This section states no requirement of its own. It names the properties stated elsewhere in this
document on which the security of a user's machine and work depends.

- **What a client can do.** Every paired session but Ai-chan's is whole: it is able to start, steer,
  stop and force epics, to take over a role another client claims, to close a host, to read and
  write the settings, accounts, runtimes and flows of the daemon's machine, to list any directory
  the daemon's user can read, to import an archive from any path, to make pairing codes and to
  revoke other devices (Section 6, Section 11, Section 13.6, Section 14.7 and Section 15). Pairing a
  device is therefore equivalent to giving it the daemon's user's account on that machine. The name
  a client gives in `session.hello` is taken as given and is not verified (Section 5.1.5); the
  device name of a paired session is the one it claimed under (Section 11.2).
- **Environments.** A paired session reads and writes the files of every environment of every epic
  its daemon holds, and works their git repositories, as the daemon's user (Section 20.3 and
  Section 20.5). A terminal is a shell on the env machine; a session over an untrusted carrier opens
  one, or types into one, only where the setting `envs.paired_terminals` of the daemon's machine is
  on (Section 20.4.10). Every change a client makes to an environment, and every terminal it opens,
  is written in the epic's history with the client's name; what a terminal is told and prints never
  is (Section 20.1.8).
- **Answers and faces.** An answer to a question with a schema is taken only where the host finds
  it fits that schema, whichever client or face gave it (Section 6.4.3). A face is HTML the flow
  made; `epic.face` hands it over as text and the daemon runs none of it (Section 6.10).
- **Secrets.** The daemon answers no value of an account's variables, no EasyTier secret, no TURN
  credential and no credential of a URL (Section 15.1.1, Section 15.1.7, Section 15.2.2, Section
  15.5.5 and Section 13.8.3).
- **Limits.** A host does not wait on a client that does not read, and long texts are cut (Section
  9), so that one client cannot hold up an epic or another client.
- **Ai-chan.** The one session of an Ai-chan conversation is not whole: every call of it is held to
  the conversation's reach before it is carried out -- what lies outside its scope, every write
  under `read-only`, pairing, devices, the methods that carry credentials or EasyTier secrets, and
  every Ai-chan conversation are refused, and lists are cut to the scope (Section 17). What Ai-chan
  does to an epic is seen by every client under her name (Section 18.1.3). A conversation of the
  scope `daemon` under `danger-full-access` reaches what a paired device reaches. `hosts.env.exec`
  and `hosts.env.write` run commands and write files in an epic's envs as its flow would, and are
  writes (Section 19).

## 23. References

### 23.1. Normative References

- **[RFC2119]** Bradner, S., "Key words for use in RFCs to Indicate Requirement Levels", BCP 14, RFC
  2119, March 1997, <https://www.rfc-editor.org/info/rfc2119>.
- **[RFC8174]** Leiba, B., "Ambiguity of Uppercase vs Lowercase in RFC 2119 Key Words", BCP 14, RFC
  8174, May 2017, <https://www.rfc-editor.org/info/rfc8174>.
- **[RFC4648]** Josefsson, S., "The Base16, Base32, and Base64 Data Encodings", RFC 4648, October
  2006, <https://www.rfc-editor.org/info/rfc4648>.
- **[CONCEPTS]** "The Humanize Protocol: Concepts", [`concepts.md`](../concepts.md).
- **[RPC]** "The Humanize Protocol: Daemon RPC", [`rpc.md`](rpc.md).
- **[OPENRPC]** "The Humanize Protocol: OpenRPC Document", [`openrpc.json`](openrpc.json).
- **[DAEMON]** "The Humanize Protocol: Daemon", [`daemon.md`](daemon.md).
- **[DAEMON-FILES]** "The Humanize Protocol: Daemon Files", [`files.md`](files.md).
- **[DAEMON-SETTINGS]** "The Humanize Protocol: Daemon Settings", [`settings.md`](settings.md).
- **[DAEMON-AGENTS]** "The Humanize Protocol: Agents, Accounts, Chats and Ai-chan in the Daemon", [`agents.md`](agents.md).
- **[DAEMON-ENVIRONMENT]** "The Humanize Protocol: Daemon Environment", [`environment.md`](environment.md).
