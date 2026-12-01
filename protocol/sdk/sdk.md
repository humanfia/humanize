# The Humanize Protocol: Software Development Kit

## Abstract

This document specifies the software development kit `hmz.sdk`, the Python interface through which
a program that is not hmz drives hmz: the names the module offers, what each member does as its
caller observes it, and what each raises. The signature of every member is stated by the stubs under
`protocol/sdk/`.

## Status of This Document

This document is one of the documents of the Humanize Protocol, which Section 2.2.4 of [CONCEPTS] lists.
It is normative. It is cited by the tag [SDK].

## Table of Contents

- [1. Introduction](#1-introduction)
- [2. Terminology](#2-terminology)
- [3. The Module](#3-the-module)
- [4. `Hmz`](#4-hmz)
  - [4.1. Construction and properties](#41-construction-and-properties)
  - [4.2. Backends](#42-backends)
  - [4.3. Reporting](#43-reporting)
  - [4.4. Reading a command line](#44-reading-a-command-line)
  - [4.5. Making an epic](#45-making-an-epic)
  - [4.6. Executing a command line](#46-executing-a-command-line)
  - [4.7. Hosts](#47-hosts)
- [5. `Run`](#5-run)
  - [5.1. Properties](#51-properties)
  - [5.2. Driving](#52-driving)
  - [5.3. Observing](#53-observing)
  - [5.4. The outworlder](#54-the-outworlder)
- [6. `Refused`](#6-refused)
- [7. `Flows`](#7-flows)
- [8. `Flowverses`](#8-flowverses)
- [9. `Accounts`](#9-accounts)
- [10. `Runtimes`](#10-runtimes)
- [11. `NousBook`](#11-nousbook)
- [12. `Epics`](#12-epics)
- [13. `Backups`](#13-backups)
- [14. The Daemon Registry](#14-the-daemon-registry)
- [15. Hosts](#15-hosts)
- [16. `fakes`](#16-fakes)
- [17. Returned Types](#17-returned-types)
  - [17.1. Lines and specs](#171-lines-and-specs)
  - [17.2. Accounts and fallbacks](#172-accounts-and-fallbacks)
  - [17.3. Flows](#173-flows)
  - [17.4. Flowverse indexes](#174-flowverse-indexes)
  - [17.5. Epics](#175-epics)
  - [17.6. Runtimes](#176-runtimes)
  - [17.7. Sessions of a `Run`](#177-sessions-of-a-run)
- [18. Security Considerations](#18-security-considerations)
- [19. References](#19-references)
  - [19.1. Normative References](#191-normative-references)

## 1. Introduction

This document specifies the Python module `hmz.sdk`: every name it offers, what each member of each
does as observed by its caller, and what each raises. The module is the supported way for a program
that is not hmz to drive hmz: the settings of this machine (`Flows`, `Accounts`, `Runtimes`,
`NousBook`, `Epics` and `Backups`), and the epics a program makes, runs and steers in the daemon
(`Hmz.run`, `Run`, `Hmz.exec`), a flow's tests included (`fakes`). No member of it runs an epic in
the calling process but through a daemon.

The stub files under `protocol/sdk/hmz/sdk/` are normative for every signature of `hmz.sdk`: every
offered name, class, method, property, attribute and parameter, with its kind, its default and its
type, and `hmz.sdk.__all__`. A stub file is read as Python stub files are read [PEP484]. This
document cites a member by its dotted name, `hmz.sdk.Hmz.run`, or by its name inside the module,
`Hmz.run`, and states its behaviour.

The following are out of scope of this document and are specified where cited:

- The flow API a flow author writes against, and the in-memory drivers of `fakes` ([FLOWS]).
- The settings files and every other file on disk ([SETTINGS], Section 4, Section 6 and Section 7
  of [FILES]).
- The `-a`, `-e`, `-f` and `-p` spellings and the `hmz exec` command line ([HMZ-EXEC]).
- What an agent, account, runtime, placement and backup target are and how they behave (Section 4,
  Section 5, Section 6, Section 7 and Section 11 of [CONCEPTS]).

The key words "MUST", "MUST NOT" and "MAY" in this document are to be interpreted as described in
BCP 14 [RFC2119] [RFC8174] when, and only when, they appear in all capitals, as shown here.

The conventions for numbering and citation, and every term of the shared glossary, are those of
Section 2 of [CONCEPTS].

## 2. Terminology

**2.1** Every term of Section 2 of [CONCEPTS] MUST carry the meaning given there.

**2.2** **Offered name**: a name listed in `hmz.sdk.__all__`.

**2.3** **Returned type**: a type that is not an offered name and that a member of an offered name
returns, accepts, or exposes as an attribute. The stubs declare each returned type with
`@type_check_only`: it is not importable from `hmz.sdk`.

**2.4** An agent spec MUST be as Section 4.2.2 of [CONCEPTS] defines it: the text an `-a` option takes
after `<role>=`.

**2.5** **Environment spec**: the text an `-e` option takes after `<role>=`, as Section 3.5 of
[HMZ-EXEC] defines it.

**2.6** **Flow name**: the text an `-f` option takes, as Section 3.3 of [HMZ-EXEC] defines it: a
name a flow is offered under, a ref, or a path.

**2.7** A place MUST be as Section 4.2.3 of [CONCEPTS] defines it.

**2.8** The term host MUST carry the meaning Section 2.6.6 of [CONCEPTS] gives it.

**2.9** **Epic directory**: the directory one epic is written into, as Section 6 of [FILES] defines
it. An epic is named by its epic directory's base name.

## 3. The Module

**3.1** Importing `hmz.sdk` MUST NOT import any other module of the `hmz` package.

**3.2** Accessing an offered name MUST import only the modules that name requires.

**3.3** `hmz.sdk.fakes` MUST be a module object, and every access of `hmz.sdk.fakes` MUST return the
identical object (`is`).

**3.4** `from hmz.sdk import fakes` MUST succeed; `import hmz.sdk.fakes` MUST raise
`ModuleNotFoundError`.

**3.5** Accessing a name of `hmz.sdk` that is not an offered name MUST raise `AttributeError` with
the message `module 'hmz.sdk' has no attribute '<name>'`.

**3.6** An offered name MUST keep its meaning, its signature and the behaviour this document states
across releases until this document or its stubs are changed.

**3.7** The fields and members of a returned type that the stubs state MUST hold as Section 17
states; members of a returned type that the stubs do not state are not part of this API.

## 4. `Hmz`

### 4.1. Construction and properties

**4.1.1** `Hmz(workspace)` MUST read no file, start no process and import no flow.

**4.1.2** `Hmz.workspace` MUST be `Path(workspace)` as given, without expanding `~` and without
resolving links; where `workspace` is `None`, it MUST be the current directory at the moment the
property is read.

**4.1.3** `Hmz.settings` MUST read and write the settings of [SETTINGS] for this workspace and this
machine; members of its type are not part of this API.

**4.1.4** `Hmz.flows`, `Hmz.accounts`, `Hmz.runtimes`, `Hmz.nous`, `Hmz.epics`, `Hmz.backups` and
`Hmz.daemons` MUST each return the same object on every access of one `Hmz` instance.

**4.1.5** `Hmz.verses` MUST be the identical object `Hmz.flows.verses`.

**4.1.6** `Hmz.epics` MUST be the `Epics` of `Hmz.workspace`.

### 4.2. Backends

**4.2.1** `Hmz.backends()` MUST return one entry per coding-agent CLI hmz drives, installed or not.

**4.2.2** `Hmz.installed()` MUST map the name of every backend whose program, and whatever its
optional extra brings, is present on this machine to the models it last reported it runs; a backend
never asked MUST map to `()`.

**4.2.3** `Hmz.installable()` MUST map the name of every backend whose program is present and whose
Python extra is absent to the models it will offer once the extra is added.

**4.2.4** `Hmz.adding(backend)` MUST return the text naming what is missing for that backend and the
command that adds it.

**4.2.5** `Hmz.serves(backend, role)` MUST return `False` where the backend is not the harness
`role` names or cannot provide what `role` declares it requires, and `True` otherwise; `role` `None`
MUST be answered for an agent that fills no declared role.

**4.2.6** `Hmz.ready_to_open(backend)` MUST return whether the backend is permitted to be chosen as
a fallback agent without the user choosing it: never for `litellm`, and for `dsh` only once its
local account in this workspace is configured.

### 4.3. Reporting

**4.3.1** `Hmz.reports()` MUST start reporting hmz's own failures where, and only where, the user
has answered yes to reporting or `HUMANIZE_SENTRY` is `on`, and MUST return whether failures are
being reported.

**4.3.2** `Hmz.reports()` MUST NOT ask the user anything.

### 4.4. Reading a command line

**4.4.1** `Hmz.read(argv)` MUST parse `argv` as the arguments of `hmz exec` after `exec`, as
[HMZ-EXEC] defines them, and return a `Line` (Section 17.1).

**4.4.2** `Hmz.read(argv)` MUST NOT import any flow.

**4.4.3** Where `argv` is not a valid `hmz exec` line, `Hmz.read(argv)` MUST write the usage and the
error to standard error and raise `SystemExit(2)`.

**4.4.4** Where `argv` asks for help, `Hmz.read(argv)` MUST write the help to standard output and
raise `SystemExit(0)`.

### 4.5. Making an epic

**4.5.1** `Hmz.runner(flow, ...)` MUST have this machine's daemon check the epic those arguments
make, as `hmz exec` checks one before it starts it, starting the daemon where none runs, and return
a `Runner` holding the arguments and that check's answer, whose members are not part of this API.

**4.5.2** `Hmz.runner` MUST NOT start any agent CLI, MUST NOT reach any other machine, and MUST NOT
import, load or call the flow in the calling process.

**4.5.3** `Hmz.run(flow, task, ...)` MUST return a `Run` equal in effect to
`Run(self.runner(flow, ...), task, outworlder=outworlder)` with every other argument passed through
unchanged.

**4.5.4** `Hmz.run` MUST NOT start the epic.

**4.5.5** The parameter `flow` MUST be read as a flow name.

**4.5.6** The parameter `agents` MUST accept a mapping from role name to an agent spec or an
`AgentDriver`, or an iterable of `AgentSpec`.

**4.5.7** The parameter `envs` MUST accept a mapping from role name to an environment spec or an
`EnvDriver`, or an iterable of `EnvSpec`.

**4.5.8** The parameter `params` MUST accept a mapping, whose text values are read as `-p` reads
them, or an instance of the flow's `FlowParams`, sent as its JSON; `None` MUST mean the flow's
defaults.

**4.5.9** The parameter `budget` MUST accept a `Budget` or a mapping validated as `Budget` validates
one; `None` MUST be refused.

**4.5.10** `profile_flow` and `profile_environment` MUST mean what `--profile-flow` and
`--profile-environment` mean in Section 3.10 of [HMZ-EXEC].

**4.5.11** `resume=False` MUST start the flow from the beginning; `resume=True` MUST pick up the
newest epic of that flow in this workspace that can be picked up; a path MUST pick up the epic in
that epic directory.

**4.5.12** `outworlder` MUST answer every `Outworlder` role of the flow as Section 5.4 states;
`None` MUST set each role away for the whole epic.

**4.5.13** `backup` MUST name the backup targets the epic is backed up to; `None` MUST mean the
default targets of Section 10.6 of [SETTINGS].

**4.5.14** `Hmz.run` and `Hmz.runner` MUST raise `Refused` for everything `hmz exec` refuses before
an epic starts, with the same message `hmz exec` prints after `hmz exec: error: `, which is the
message the daemon refuses with.

**4.5.15** `Hmz.run` and `Hmz.runner` MUST raise `Refused` with the message `<flow>: duplicate agent
role '<role>'` for an agent role given twice, and `<flow>: duplicate environment role '<role>'` for
an environment role given twice.

**4.5.16** `Hmz.run` and `Hmz.runner` MUST raise `Refused` with a message starting
`the budget is invalid: ` for a budget mapping `Budget` does not validate.

**4.5.17** `Hmz.run` and `Hmz.runner` MUST raise `Refused` with the message `<epic> has no saved
progress to resume from` for a `resume` path whose epic holds no journal entry.

**4.5.18** A `Line` read by `Hmz.read` and passed field by field to `Hmz.run` MUST make an epic
identical in effect to the one `Hmz.exec` makes of the same `argv`.

**4.5.19** Where each agent's harness runs MUST NOT be a parameter of `Hmz.run`: it MUST follow from
the runtime the work is placed on, as Section 6 of [CONCEPTS] states.

**4.5.20** An epic `Hmz.run` makes MUST be run by a daemon, never in the calling process: by this
machine's daemon where every role is given as a spec, and by a private daemon of the calling
program, as Section 16 states, where any role is given as a driver object, which only that program
holds.

**4.5.21** This machine's daemon MUST refuse an agent spec or environment spec `fake:<key>` as
naming no harness or no backend.

### 4.6. Executing a command line

**4.6.1** `Hmz.exec(argv)` MUST do `Hmz.read(argv)`, then `Hmz.run(...)` with every field of the
`Line`, the outworlder `None`, then `Run.run()`, and return what `Run.run()` returns.

**4.6.2** `Hmz.exec(argv)` MUST draw nothing, MUST install no signal handler, and MUST raise rather
than exit what `Run.run()` raises (Section 5.2).

**4.6.3** `Hmz.exec(argv)` MUST raise `OSError` where the daemon cannot be reached or started.

### 4.7. Hosts

**4.7.1** `Hmz` MUST NOT offer a host, nor any other way to hold an epic in the calling process: the
host that runs an epic is internal to hmz (Section 15).

## 5. `Run`

One `Run` is one epic, run by a daemon on a host of its own (Section 2.6.6 of [CONCEPTS]) beside every
other epic of the workspace, as an epic `hmz exec` starts is.

### 5.1. Properties

**5.1.1** Constructing a `Run` MUST NOT start the epic.

**5.1.2** `Run.flow` MUST be the flow as it was named; `Run.ref` MUST be its canonical ref, as the
check of Section 4.5.1 answered it.

**5.1.3** `Run.declaration` MUST be a mapping of what the flow declares (Section 17.3), as the check
of Section 4.5.1 answered it.

**5.1.4** `Run.budget` MUST be the `Budget` the epic is held to; `Run.usage` MUST be what it has
spent so far.

**5.1.5** `Run.backup` MUST be the names of the backup targets the epic goes to.

**5.1.6** `Run.agents` MUST be an `Opened` (Section 17.7) for each session of the epic still open,
oldest first.

**5.1.7** `Run.names` MUST map each agent role to the name of the agent filling it, as the epic
started it, or as the check of Section 4.5.1 answered before it started.

**5.1.8** `Run.epic` MUST be the epic directory once the epic has one, and `None` before.

**5.1.9** `Run.running` MUST be `True` from `start()` until the epic has ended.

**5.1.10** Once the epic has ended, `Run.raised` and `Run.result` MUST be as Section 5.2.2 states,
and `None` until then.

### 5.2. Driving

**5.2.1** `Run.run()` MUST do `start()`, then wait for the epic to end, and return what `Run.result`
holds or raise what `Run.raised` holds; it MUST NOT need an event loop of the caller's and MUST NOT
block one the calling thread runs, waiting on a thread of its own there.

**5.2.2** Once the epic has ended, `Run.result` MUST be what the flow returned, as JSON, every value
that is not JSON-native as its text, and `Run.raised` `None`, for `done`; `Run.raised` MUST be
`asyncio.CancelledError` for `stopped`, `BudgetExceeded` with the limit reached for `budget`,
`Refused` with its `why` for `refused`, and `RuntimeError` with its `why` for `failed` and
`crashed`.

**5.2.3** `Run.start()` MUST set roles away as Section 4.5.12 states, start the epic with every
field of the `Runner` on a new host of the workspace, and return once the epic has started or been
refused; it MUST raise `Refused` where the epic is refused, and `RuntimeError` on a second call.

**5.2.4** `Run.wait(timeout)` MUST block until the epic has ended or `timeout` seconds pass, and
return whether it ended.

**5.2.5** `Run.stop()` MUST be callable from any thread, MUST stop the epic (Section 3.3.5 of
[CONCEPTS]), and MUST return without waiting for the flow to unwind.

**5.2.6** `Run.close()` MUST do what `stop()` does, then force the epic where it is stopping, and
MUST then let go of the epic without waiting.

**5.2.7** A `Run` that loses the daemon before the epic has ended MUST reach it again; where it
cannot, `Run.raised` MUST be `RuntimeError` with `the daemon went away`.

### 5.3. Observing

**5.3.1** `Run.watch(listener)` MUST call `listener(agent, key, event)` once for every event an
agent of the epic reports, in order, `agent` the agent's name, `key` its session's key or `None`,
and `event` the record; the call MAY come from any thread.

**5.3.2** `Run.opened(callback)` MUST call `callback(role, opened)` for every session the epic
opens, in order, before the `Run` delivers any event of that session.

**5.3.3** `Run.noticed(callback)` MUST call `callback(text)` with the text of every notice of the
epic, as Section 10.4.2 of [CONCEPTS] defines notices.

**5.3.4** `Run.unreadable()` MUST return what the check of Section 4.5.1 answered as unreadable: in
words, every limit of the budget that nothing the epic drives can enforce, or `""` where there is
none.

### 5.4. The outworlder

**5.4.1** `Ask` MUST be one question `hmz.flows.Outworlder.run` asks [FLOWS]: `prompt`; `schema`, the JSON
Schema of the ask, or `None` for text; `model`, which a `Run` MUST leave `None`; `context`, its
blocks in their JSON form [FLOWS]; `face`, the hash of its face, `""` for none; `session`, the
outworlder session it is of, `<role>/<n>`; and `errors`, the errors of the answer last refused,
each `{"path": [...], "message": ...}`, `()` for none.

**5.4.2** A `Run` given an outworlder MUST claim every `Outworlder` role of the flow, MUST set away
each role the outworlder's `away_for` says is away, and MUST answer every question of those roles by
calling the outworlder's `run` with an `Ask` of the question's `text`, `schema`, `context`, `face`
hash and `session`, and the role.

**5.4.3** A `Run` MUST answer with the text `run` returned where it returned text; with the mapping,
or the model as its JSON, where it returned a mapping or a model to a question with a schema; and,
to a question without one, with the JSON of that mapping or model as text.

**5.4.4** Where an answer does not fit the question's schema [FLOWS], the `Run` MUST call `run`
again with the same `Ask` carrying those `errors`, at most twice more for one question, three tries
in all; where the last answer is refused too, it MUST answer the question with nothing (Section
5.4.5). An answer refused otherwise MUST be left unanswered by the `Run`.

**5.4.5** A question the outworlder raises on, or answers with `""`, MUST be answered with nothing,
as an away role's is: the `Run` MUST set the role away, and set it back where the outworlder's
`away_for` then says the role is not away.

**5.4.6** A `Run` MUST call the outworlder's `show` with the `context`, `session` and `role` of
everything the flow shows those roles (`hmz.flows.Outworlder.show` [FLOWS]), where the outworlder
has a `show`, and MUST otherwise ignore it.

**5.4.7** `hmz.sdk.Ask` MUST be the class the `Run` builds its asks of.

**5.4.8** A `Run` MUST NOT call the outworlder's `mount`: an SDK outworlder is told of a face only
by `Ask.face`, and answers from the schema [FLOWS]. `mount(face)` MUST be called only by an engine
holding the driver in its own process, with the `Face`, once for each `spawn(face=...)` of an
outworlder it fills, before any ask names that face [FLOWS].

## 6. `Refused`

**6.1** `Refused` MUST be raised for an epic, or a request to a host, refused before anything of it
ran.

**6.2** `str()` of a `Refused` MUST be the one sentence that says why, identical to what `hmz exec`
prints after `hmz exec: error: `.

**6.3** Where an underlying exception caused the refusal, it MUST be the `__cause__` of the
`Refused`.

**6.4** `Refused.code` MUST be `400` for a value refused, `403` for a request out of reach, `404`
where what is named does not exist, `409` for a refusal in the state things are in, a host's refusal
included, `413` for more than a request carries at most, `502` where a program or service hmz asked
did not answer, `503` where what is needed cannot be reached now, and `0` for a refusal made in the
calling process; `Refused.data` MUST be the error's `data`, or `{}`.

## 7. `Flows`

**7.1** `Flows.all()` MUST return every flow on offer in the workspace, in offer order, as `Offer`
values (Section 17.3).

**7.2** `Flows.find(named)` MUST return the file a flow name resolves to, or `""` where nothing
resolves; a text starting with `.`, `/` or `~` MUST be read as a path, and any other text as a name,
never as a file of that name in the current directory.

**7.3** `Flows.about(named)` MUST return the flow's one-line description, or `""`.

**7.4** `Flows.declared(named)` MUST import the flow and return what it declares as it is now; a
`str` MUST be read as `-f` reads it, and an `os.PathLike` always as a path.

**7.5** `Flows.declared(named)` MUST raise the `hmz.flows.FlowException` [FLOWS] for a flow that
cannot be loaded.

**7.6** `Flows.resumes(named)` MUST import the flow and return whether an epic of it can be picked
up.

**7.7** `Flows.fork(named, into)` MUST copy the flow, every file it imports from its own directory
and its skills into `.hmz/flows/` of the workspace, or into `into`, MUST NOT copy an installed
flow's installation record, and MUST return the directory written.

**7.8** `Flows.fork` MUST raise `ValueError` where `named` is not a flow or is already a copy in
that place, and `OSError` where the copy fails.

**7.9** `Flows.running()` MUST return every flow call in progress in the calling process, oldest
first, as `LiveCall` values (Section 17.3).

## 8. `Flowverses`

**8.1** A `flow` argument of `install` and `uninstall` MUST be the name the flow is offered under:
`<flow>` or `<user>/<flow>` for one of `official`'s, `@<flowverse>/<flow>` or
`@<flowverse>/<user>/<flow>` for one of another flowverse's.

**8.2** `Flowverses.all()` MUST return every flowverse in offer order: `official`, then each added
one by name, then `local`, then `user`.

**8.3** `Flowverses.nearest()` MUST return every flowverse in the order a bare flow name is looked
up: `local`, `user`, `official`, then each added one.

**8.4** `Flowverses.find(name)` MUST return the flowverse of that name, or `None`.

**8.5** `Flowverses.add(url, name)` MUST clone the index at `url` (a URL, a path, or `owner/repo` on
GitHub) under `name`, or under the repository's name where `name` is `""`, and MUST install nothing.

**8.6** `Flowverses.add` MUST raise `ValueError` for a name taken, reserved (`official`, `local`,
`user`) or not a valid directory name, and `OSError` where the clone fails.

**8.7** `Flowverses.fetch(name)` MUST fetch the index again, or for the first time, discarding local
changes to the clone, and MUST NOT change any installed flow.

**8.8** `Flowverses.fetch` MUST raise `ValueError` for an unknown name or for `local` or `user`, and
`OSError` where git fails.

**8.9** `Flowverses.remove(name)` MUST delete the index and every flow installed from it, and MUST
return whether the flowverse existed; it MUST raise `ValueError` for `official`, `local` and `user`.

**8.10** `Flowverses.holds(one)` MUST return what the flowverse offers to run: the installed flows
for `official` and for an added flowverse, and the flows in the directory for `local` and `user`; it
MUST import every flow it returns and MUST NOT return a flow the index only lists.

**8.11** `Flowverses.index(name)` MUST return what the index lists as last fetched, reading only the
index files; it MUST return an empty `Index` for `local`, `user`, an unfetched flowverse and an
unknown name.

**8.12** `Flowverses.install(flow, version)` MUST install that release and every flow it depends
on, MUST switch an installed flow of another version to that one, and MUST return what is now
installed of every flow the install touched, the asked-for flow last.

**8.13** `version=""` MUST select the newest release that is not a prerelease, else the newest
prerelease.

**8.14** `Flowverses.install` MUST raise `ValueError` for an unknown flowverse, flow or release, an
unfetched index, a dependency cycle, a version range no release satisfies, and an install that
breaks the range another installed flow requires; and `OSError` where fetching or copying fails.

**8.15** `Flowverses.uninstall(flow)` MUST remove an installed flow and return whether it was
installed; it MUST raise `ValueError` where another installed flow depends on it and `OSError` where
it cannot be removed.

**8.16** `Flowverses.installed()` MUST return every installed flow, by flowverse and then by name.

**8.17** `Flowverses.updates()` MUST return every installed flow whose index, as last fetched, lists
a newer release.

**8.18** `Flowverses.edited(one)` MUST return whether the clone holds changes a fetch would discard,
and `False` for a flowverse that is not a clone.

**8.19** `Flowverses.standing(one)` MUST return the commit the clone stands at, or `""`.

**8.20** `Flowverses.where(name)` MUST return the index's directory whether or not it has been
fetched.

**8.21** `Flowverses.plain(url)` MUST return `url` with any credentials removed.

**8.22** `Flowverses.whence(one, nowhere)` MUST return the flowverse's credential-free URL; for
`local`, the text `your own flows in .hmz/flows`; for `user`, the text `your own flows in ` and the
directory of Section 4.9 of [FILES], a leading home directory written `~`; and `nowhere` for a
directory with no readable origin.

## 9. `Accounts`

**9.1** Every `cli` argument MUST accept any name or alias of a backend; an account `name` of `""`
MUST mean this machine's own sign-in of that CLI.

**9.2** `Accounts.GATEWAY` MUST be `"LiteLLM"`, the name the ways in through the local LiteLLM
gateway are grouped under.

**9.3** `Accounts.all(cli)` MUST return every account, or every account of one backend, by backend
and then by name.

**9.4** `Accounts.ways(cli)` MUST return every way the backend can be signed into, in offer order;
`Accounts.way(cli, name)` MUST return one of them, or `None`.

**9.5** `Accounts.wants(cli)` MUST return the command that installs the `litellm` extra where the
backend has ways in through the gateway that are not offered because the `litellm` extra is absent,
and `""` otherwise.

**9.6** `Accounts.find(cli, name)` MUST return the account, or `None`.

**9.7** `Accounts.where(cli, name)` MUST return the account's credentials directory, and MUST raise
`ValueError` for an unknown backend or an invalid name.

**9.8** `Accounts.write(...)` MUST write the account as given, replacing its `env` and `args` and
keeping its credentials; where `args` is empty and `way` names a way that adds arguments, those
arguments MUST be filled from `env`. It MUST raise `ValueError` for an invalid backend or name and
`OSError` where the write fails.

**9.9** `Accounts.make(cli, name, way, answers)` MUST write an account from a way's answers and make
its directory; it MUST raise `ValueError` for an invalid backend or name and `OSError` where the
write fails.

**9.10** `Accounts.sign_in(provider, way, answers)` MUST run the backend's own sign-in command under
the account's paths and return its exit status.

**9.11** `Accounts.asks(way, given)` MUST return the variables of the way still unanswered by
`given`.

**9.12** `Accounts.serves(one)` MUST return the other backends the account's credentials can run.

**9.13** `Accounts.copies(one, cli, name)` MUST write the same account for another backend, and MUST
raise `ValueError` where that backend cannot use it.

**9.14** `Accounts.remove(cli, name)` MUST delete the account and its credentials and return whether
it existed; it MUST raise `ValueError` for `name` `""`.

**9.15** `Accounts.env(said)` MUST parse `NAME=VALUE` lines into a mapping.

**9.16** `Accounts.environ(provider)` MUST return the environment a turn run as that account
receives, and `{}` for `None`.

**9.17** `Accounts.models(cli, provider)` MUST return what the backend last reported it runs as that
account, and `()` where it was never asked; `Accounts.asked` MUST return when that was, or `""`.

**9.18** `Accounts.stale(cli, provider)` MUST return `True` where the backend was never asked or was
last asked more than one week ago.

**9.19** `Accounts.ask(cli, provider, seconds)` MUST start the backend to list its models, keep the
answer, and return it, or `()` where the backend does not answer within `seconds`.

## 10. `Runtimes`

**10.1** A `backend` argument MUST be one of `ssh`, `docker`, `swarm`, `apple-container` and
`slurm`; the fields of a runtime of each backend are those Section 7 of [CONCEPTS] defines.

**10.2** `Runtimes.kinds()` MUST return every backend an environment can be put on, as `-e` spells
it, `local` first.

**10.3** `Runtimes.all(backend)` MUST return every saved runtime, or every saved runtime of one
backend, by backend and then by name.

**10.4** `Runtimes.find(backend, name)` MUST return the runtime, or `None`.

**10.5** `Runtimes.saved(backend, name)` MUST return whether a runtime is written under that name,
whether or not it reads, and MUST raise `ValueError` for an unknown backend or a name no runtime can
have.

**10.6** `Runtimes.new(backend, name, **fields)` MUST build and validate a runtime without saving
it, and MUST raise `ValueError` for an unknown field or an invalid value; `new(**r.held())` MUST
equal `r` for every runtime `r`.

**10.7** `Runtimes.add(runtime)` MUST save a new runtime and MUST raise `ValueError` where the name
is taken; `Runtimes.write(runtime)` MUST save it, replacing any of that name. Both MUST raise
`OSError` where the write fails.

**10.8** `Runtimes.remove(backend, name)` MUST delete the runtime and return whether it existed.

**10.9** `Runtimes.hosts(config)` MUST return every `Host` entry of an ssh config, `~/.ssh/config`
by default, as `ssh -G` resolves it, and MUST raise `OSError` where `ssh` is absent or the config
cannot be read.

**10.10** `Runtimes.import_ssh(config, names, update=...)` MUST save one `ssh` runtime per `Host`
entry of the config, or per name in `names`, named after it, keeping each existing one unless
`update`; it MUST raise `ValueError` for a name the config does not hold.

**10.11** `Runtimes.resolve(runtime)` MUST return what `ssh -G` makes of an ssh runtime without
reaching it.

**10.12** `Runtimes.check(runtime, seconds)` MUST reach the runtime and report what it has: an ssh
host its home, CPUs, memory and GPUs, by the route an epic takes to it; a docker daemon its
`docker info`, compared with what the runtime is written as handing out; a docker runtime that
names a running container only whether that container is running; a swarm's manager its
`docker info`, whether it manages an active swarm, and the nodes that accept a task; Apple's
container system whether it runs, compared with the Mac; and a Slurm cluster its `sinfo`, the nodes
of its partition that accept a job.

**10.13** `Runtimes.check` MUST NOT wait longer than `seconds`, MUST NOT prompt for a password, and
MUST NOT raise: a runtime that does not answer MUST be reported as unreached, with why.

## 11. `NousBook`

**11.1** `NousBook.default` MUST be `"exponential-jitter"`.

**11.2** `NousBook.policies()` MUST return the wait policies `none`, `constant`, `linear`,
`exponential`, `exponential-jitter` and `fibonacci`; `NousBook.named(policy)` MUST return one of
them, or `None`.

**11.3** `NousBook.strategies()` MUST return the strategies of Section 4.11.4.7 of [CONCEPTS], in that
order, and then those added; `NousBook.strategy(name, about, picks)` MUST add one for this process,
`picks` returning the name of the member to try next, and MUST raise `ValueError` for a built-in
name or one that does not match `[A-Za-z][A-Za-z0-9_.-]*`.

**11.4** `NousBook.all()` MUST return every nous written, in the order written.

**11.5** `NousBook.reads(said)` MUST return the canonical spelling of a concrete nous, a virtual
nous's name as it is, or `""` where `said` is neither; `NousBook.spec(backend, model, provider,
effort)` MUST return the concrete nous `<backend>[@<provider>]/<model>[:<effort>]`.

**11.6** `NousBook.rule(said)` MUST return the nous written under `said`, else that written under
`said` without its effort, else a `Nous` of that name that says nothing.

**11.7** `NousBook.graph(said)` MUST read a nous graph written as Section 7.1.8 of [SETTINGS]
states, or with `nodes` a list of nodes each holding its `id` and with `among` a list of nous or of
`{nous, weight}`, and MUST raise `TypeError` for any other shape; `NousBook.shown(graph)` MUST
return a graph as `{start, nodes}`, each node `id`, `use`, `balance`, `among` (each `nous` and
`weight`), `spread` and `on`, or `None` for `None`.

**11.8** `NousBook.put(nous)`, `NousBook.write(...)`, `NousBook.retrying(...)` and
`NousBook.then(said, to)` MUST write the nous and return it as written, and MUST raise `ValueError`
for a nous Section 7.2.3 of [SETTINGS] refuses or a graph Section 4.11.4.9 of [CONCEPTS] refuses.

**11.9** `NousBook.check(nous, among)` MUST return the nous as `put` would write it beside `among`,
or beside every nous written where `among` is `None`, and MUST raise as `put` would, writing
nothing; `NousBook.checked(name, graph)` MUST do the same for one graph of the nous `name`.

**11.10** `NousBook.renamed(said, name)` MUST rename a virtual nous as Section 7.2.4 of [SETTINGS]
states, and MUST raise `ValueError` for a name that is no virtual nous or one already taken.

**11.11** `NousBook.entry(said)` MUST return the concrete nous a walk of `said` starts at;
`NousBook.faults()` MUST return every fault class (Section 4.2.12 of [CONCEPTS]) and then `*`.

**11.12** `NousBook.clear(said)` MUST remove the nous and return whether there was one, and MUST
raise `ValueError` for a virtual nous another nous names.

## 12. `Epics`

**12.1** Every `epic` argument of `Epics` MUST be an epic directory.

**12.2** `Epics.under()` MUST return the directory this workspace's epics are written in, as
Section 6 of [FILES] locates it.

**12.3** `Epics.all()` MUST return every epic of the workspace, oldest first; `Epics.every()` MUST
return every epic of every workspace on this machine, oldest first.

**12.4** `Epics.read(epic)` MUST return the epic as a `Ran` (Section 17.5), or `None` for a
directory holding no epic.

**12.5** `Epics.tree(epic)` MUST return every flow call of the epic as a tree of `Called`.

**12.6** `Epics.sessions(epic)` MUST return every session of the epic, across every record of it;
`Epics.opened(epic)` MUST map each agent's name to the ids of the sessions it opened.

**12.7** `Epics.resumed(flow)` MUST return the epic that `--resume` of that flow would pick up, or
`None`.

**12.8** `Epics.picks_up(epic)` MUST return `True` where, and only where, the epic holds a journal
entry, is not going, and `Epics.foreign(epic)` is `""`.

**12.9** `Epics.foreign(epic)` MUST return why an imported epic cannot be picked up on this machine,
or `""`.

**12.10** `Epics.going(epic)` MUST return whether the epic is still going, in any process.

**12.11** `Epics.ending(ran)` MUST return how the epic ended, as Section 3 of [CONCEPTS] names endings,
and `running` while it is going.

**12.12** `Epics.state(epic, flow)` MUST return the `ctx.state` a resumable flow kept: the epic's
own flow's, or, where `flow` names a canonical ref, that flow's.

**12.13** `Epics.traced(epic, ...)` MUST gather the epic's own sessions into a trace as Section 10
of [CONCEPTS] defines it, written to `output`, or to the epic's `traces/` directory under a name of the
moment, and MUST return the path written and the trace's summary.

**12.14** `start` and `end` of `Epics.traced` and `Epics.trace` MUST accept any wording of a moment
that `dateparser` reads.

**12.15** `Epics.trace(...)` MUST gather a trace of any sessions: `sessions=None` every session of
the workspace, an empty iterable none; `kept=None` MUST read every place hmz keeps sessions.

**12.16** `Epics.transcripts(epic)` MUST return what each session of the epic said and did, read
from its logs, and MUST write nothing.

**12.17** `Epics.timeline(epic)` MUST return the epic as an Exomyth timeline, as Section 10 of
[CONCEPTS] defines it, and MUST write nothing.

**12.18** `Epics.bundled(epic, output=..., transcript=...)` MUST write one `.hmzepic` archive of
the whole epic, as Section 6 of [FILES] defines it, with credentials struck out, to `output` or into
the directory `output` names, and MUST return its path and its manifest.

**12.19** `Epics.imported(archive)` MUST read a `.hmzepic` back as an epic of the workspace it ran
in, wherever that is, and return its epic directory.

**12.20** `Epics.imported` MUST raise `ValueError` for a file that is not a `.hmzepic`, for an
archive holding an unsafe member, and for an epic already present.

## 13. `Backups`

**13.1** `Hmz.backups` MUST return a `Backups`, a returned type.

**13.2** `Backups.targets()` MUST return every backup target in the settings, in the order written;
`Backups.defaults()` MUST return the names of the default targets.

**13.3** `Backups.push(ran, names)` MUST back the epic up to the targets named, else to those it was
started with, else to the defaults, MUST return the names it queued without waiting for any push,
and MUST raise `ValueError` for a name no target has.

**13.4** `Backups.state(ran)` MUST map each target the epic was ever backed up to onto `at`, `ok`,
`error` and `why` of its last backup, read from the epic as it is now.

**13.5** `Backups.where(ran)` MUST return `<machine>/<workspace>/<epic>`, the place of the epic in a
target's repository.

**13.6** `Backups.wait(seconds)` MUST wait for every backup the calling process queued, at most
`seconds`, and return whether none is left.

**13.7** `Backups.listed(name)` MUST fetch the target afresh and return every epic it holds, of
every machine and workspace, oldest first; it MUST raise `ValueError` for an unknown target and
`OSError` where git fails or exceeds its timeout. A chat the target holds (Section 8.3.14 of [CONCEPTS])
MUST be returned among them, its `chat` true, which is false for an epic.

**13.8** `Backups.pulled(name, key)` MUST download the epic at `key` into this machine's epics as an
import does and return its epic directory; it MUST raise `ValueError` for an unknown target, a key
naming no epic, an epic not laid out as one, and an epic already present, and `OSError` where git
fails. A chat at `key` MUST be downloaded into this machine's chats the same way, its chat directory
returned.

## 14. The Daemon Registry

**14.1** `Hmz.daemons` MUST return the registry of the daemons of other machines, a `Daemons`; the
type `Daemons` is a returned type, not importable from `hmz.sdk`.

**14.2** The registry MUST read and write the `daemons` list of Section 5.6 of [SETTINGS]; `local`
MUST name this machine's own daemon, which is never written there.

**14.3** `Daemons.all()` MUST return every daemon written, `{name, id, routes}`, in order, leaving
out an entry that cannot be one; `Daemons.find(name)` MUST return one of them, or `None`.

**14.4** `Daemons.write(name, fields, replace=...)` MUST write the daemon of `fields` `id` and
`routes`, or overwrite the one of that name where `replace`, and return it as written; it MUST raise
`ValueError` where it cannot be one, `FileExistsError` where the name is taken and `replace` is
false, and `OSError` where the write fails.

**14.5** `Daemons.remove(name)` MUST remove the daemon; it MUST raise `ValueError` for `local`,
`LookupError` for an unknown name, and `OSError` where the write fails.

**14.6** `Daemons.offered()` MUST map each `Host` entry of the ssh config not yet written to the
daemon it would be, with the route `stdio:ssh://<Host>`; `Daemons.imported(wanted)` MUST write a
daemon for each `Host` entry named, skipping those already written, and return their names.
`Daemons.imported` MUST raise `ValueError` for an empty list or a host that cannot be one,
`LookupError` for a host the config does not name, and `OSError` where the config cannot be read or
the file written.

## 15. Hosts

**15.1** `hmz.sdk` MUST NOT offer the host of Section 2.6.6 of [CONCEPTS], nor anything else that runs
an epic in the calling process, save the private daemon of Section 16. A program reaches an epic
only through `Hmz.run`, `Run` and `Hmz.exec`.

## 16. `fakes`

**16.1** `hmz.sdk.fakes` MUST offer exactly the names `hmz.sdk.fakes.__all__` lists.

**16.2** A **private daemon** is a daemon that the SDK starts for one program, in the calling
process, holding the driver objects that program gave, and that no other program reaches.

**16.3** `run_fake(...)` and `Hmz.run` given any driver object (Section 4.5.20) MUST start a private
daemon, MUST run the epic through it, and MUST give the private daemon every driver object as the
role it fills; `run_fake` MUST fill every role nobody gave with a fake.

**16.4** A private daemon MUST run its hosts in the calling process, since its drivers are objects
of that process, and MUST NOT start a process of hmz of its own.

**16.5** A private daemon MUST use a temporary home and a temporary machine directory of its own,
made when it starts, holding a copy of the settings file of the home where there is one and a
symbolic link to the user's flows (Section 4.9 of [FILES]) where they are, except that private
daemons running at the same time in one process, which name one home and one machine directory, MAY
share them, removed once the last of them is torn down; it MUST NOT read, write, start, stop or
reach the daemon of this machine, its socket, its daemon directory or its home's epics, and MUST NOT
listen on any socket. It MUST NOT change the variables `XDG_CONFIG_HOME`, `XDG_DATA_HOME`,
`XDG_STATE_HOME` and `XDG_CACHE_HOME` of the process, which the harnesses it starts read as their
own.

**16.6** A private daemon MUST be torn down -- every host closed, its temporary home and machine
directory removed where no other private daemon shares them (Section 16.5) -- when `run_fake`
returns or raises, and when the `Run` of `Hmz.run` is closed or its epic has ended and its result
been read.

**16.7** `run_fake` MUST return the object the flow returned, and raise what the flow raised, which
the private daemon, being in the calling process, hands back as the object; `Hmz.run` with fakes
MUST answer `Run.result` and `Run.raised` likewise.

**16.8** An epic run on a private daemon MUST be written in its temporary home as any other epic is
in a home, and MUST go with it.

## 17. Returned Types

Each type in this section is a returned type, and its fields are those the stubs declare.

### 17.1. Lines and specs

**17.1.1** Each field of a `Line` MUST be read from the `hmz exec` option of [HMZ-EXEC] that sets
it.

**17.1.2** `str()` of an `AgentSpec` MUST be the text `-a` takes; its `provider` MUST be `""` for
this machine's own sign-in, and its `effort` `""` for automatic. Its `nous` MUST be the virtual nous
`-a` named it by, or `""` where `-a` named a concrete nous; for a virtual nous, its other fields
MUST be the concrete nous that virtual nous starts at.

**17.1.3** `str()` of an `EnvSpec` MUST be the text `-e` takes; its `provider` MUST be `""` for this
machine.

### 17.2. Accounts and fallbacks

**17.2.1** `Way.argv` MUST be the way's sign-in command, empty for none.

**17.2.2** `Model.efforts` MUST list the model's efforts hardest first.

### 17.3. Flows

**17.3.1** `Offer.whose` MUST be a flowverse, `local` or `user`; `Offer.name` MUST be the text `-f`
takes.

**17.3.2** `Declaration.params` MUST be the flow's `FlowParams` type; `Declaration.agent(name)` and
`Declaration.env(name)` MUST return the role of that name, or `None`.

**17.3.3** `LiveCall.depth` MUST be `1` for the epic's flow; `LiveCall.since` MUST be in monotonic
seconds; `LiveCall.id` MUST be `0` for none.

**17.3.4** `Flowverse.url` MUST be `""` for `local` and `user`.

### 17.4. Flowverse indexes

**17.4.1** `Index`, `Update` and `Skipped` MUST be named tuples.

**17.4.2** `Installed.skills` MUST map each skill URL the flow's roles name to the skills installing
the flow fetched from it into the flow's own `skills/` directory.

### 17.5. Epics

**17.5.1** `Ran` MUST be a named tuple with at least the fields the stubs declare, each as the epic
record of Section 6 of [FILES] wrote it; `Ran.ended` MUST be `""` while the epic is going or
abandoned.

**17.5.2** `Drove.agent` MUST be the role; `Drove.name` MUST be the agent's name, `""` in an epic
written before agents had names; `Drove.spec` MUST be its agent spec.

### 17.6. Runtimes

**17.6.1** Each runtime type MUST carry the fields Section 7 of [CONCEPTS] defines for its backend, the
property `at`, and the method `held()` returning its fields as a mapping.

### 17.7. Sessions of a `Run`

**17.7.1** `Opened.key` MUST be `<agent>/<n>`, and each field of an `Opened` MUST be as the epic
recorded the session's opening (Section 6.5 of [FILES]).

## 18. Security Considerations

This section states no requirement of its own. It names the properties stated elsewhere in this
document on which the security of a user's machine, credentials and work depends.

- `Hmz.run`, `Run` and `Hmz.exec` run every epic through a daemon; one given driver objects runs it
  through a private daemon in the calling process, which touches no daemon, socket or home of the
  user's and is torn down with the epic (Section 4.5.20, Section 16.5 and Section 16.6). The SDK
  offers no way to hold a host (Section 4.7 and Section 15).
- `Flowverses.plain` and `Flowverses.whence` return a flowverse's URL with its credentials removed
  (Section 8.21 and Section 8.22).
- `Accounts.environ` returns the environment a turn run as an account receives, and
  `Accounts.where` returns that account's credentials directory, so both hand account secrets or
  their location to the calling program (Section 9.7 and Section 9.16).
- `Runtimes.check` reaches a runtime without prompting for a password and reports a runtime that
  does not answer rather than raising (Section 10.13).
- `Epics.bundled` writes a `.hmzepic` archive with credentials struck out, and `Epics.imported`
  refuses an archive holding an unsafe member (Section 12.18 and Section 12.20).

## 19. References

### 19.1. Normative References

- **[RFC2119]** Bradner, S., "Key words for use in RFCs to Indicate Requirement Levels", BCP 14, RFC
  2119, March 1997, <https://www.rfc-editor.org/info/rfc2119>.
- **[RFC8174]** Leiba, B., "Ambiguity of Uppercase vs Lowercase in RFC 2119 Key Words", BCP 14, RFC
  8174, May 2017, <https://www.rfc-editor.org/info/rfc8174>.
- **[PEP484]** van Rossum, G., Lehtosalo, J., and Ł. Langa, "Type Hints", PEP 484, September 2014,
  <https://peps.python.org/pep-0484/>.
- **[CONCEPTS]** "The Humanize Protocol: Core Concepts and Functional Behaviour", [`concepts.md`](../concepts.md).
- **[HMZ-EXEC]** "The Humanize Protocol: the command `hmz exec`",
  [`../cli/hmz-exec.1.md`](../cli/hmz-exec.1.md).
- **[FLOWS]** "The Humanize Protocol: The Flow API", [`flows.md`](flows.md).
- **[SETTINGS]** "The Humanize Protocol: Settings", [`settings.md`](../runtime/settings.md).
- **[FILES]** "The Humanize Protocol: Files", [`files.md`](../runtime/files.md).
