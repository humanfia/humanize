# hmz-exec(1)

The Humanize Protocol: the command `hmz exec`. Normative; cited by the tag [HMZ-EXEC]. The
conventions of every page of protocol/cli/ are those of Section 3.1 of [HMZ].

## 1. NAME

hmz-exec - run an agent flow in this directory

## 2. SYNOPSIS

```text
hmz exec -f <ref> [-a <agents>]... [-e <envs>]... [-p <params>]...
         [--profile-flow] [--profile-environment] [--resume] [--json]
         [--backup <target>]... [--] <task>
hmz exec -h
```

**2.1** `<task>` MUST be exactly one positional argument, the task of the epic (Section 3.2.8 of
[HMZ]); a task that begins with `-` MUST be given after `--`.

**2.2** Options MUST be accepted in any order, before or after `<task>`.

**2.3** `<ref>` MUST follow the grammar of Section 3.3, each item of `<agents>` that of Section
3.4, each item of `<envs>` that of Section 3.5, and each item of `<params>` that of Section 3.6.

## 3. DESCRIPTION

### 3.1. Running

**3.1.1** `hmz exec` MUST run the flow `<ref>` names, in the current directory as its workspace, to
its return, as one new epic, with no interface: it MUST start the epic in the daemon of this
machine, starting that daemon where none runs ([CLI-RUNTIME]), with every role away, and follow the
epic until it has ended.

**3.1.2** Where the daemon cannot be reached or started, `hmz exec` MUST write `hmz: the daemon
cannot be reached: <why>` to standard error and exit with status 1, and where it is of another
protocol version, a diagnostic beginning `hmz: ` saying so, and exit with status 1.

**3.1.3** `hmz exec` ending in any way but those of Section 3.13 MUST NOT stop its epic, which the
daemon holds to its end.

### 3.2. Items

**3.2.1** Each occurrence of `-a`, `-e` or `-p` MUST be split into items (Section 3.2.9 of [HMZ]) at
every `,` that is outside `[` `]` and is followed, after optional white space, by a `<key>` of
Section 3.6, optionally preceded by `budget.`, and then `=`; every other `,` MUST belong to the item
that contains it.

**3.2.2** The items of every occurrence of one option MUST form one list, in the order written.

**3.2.3** An item that is empty or consists only of white space MUST be a usage error.

**3.2.4** White space around an `-a` item and around an `-e` item MUST be ignored.

> Informative: `-a x=claude/m,y=codex/n` and `-a x=claude/m -a y=codex/n` are the same line;
> `-p tags=a,b,c` is one item, and no value can contain `,<key>=`.

### 3.3. Naming a flow

```abnf
ref        = name [ ":" inner ] / path / vcs
name       = [ "@" flowverse "/" ] [ owner "/" ] flow
flowverse  = word
owner      = part
flow       = part
inner      = identifier
path       = ( "." / "/" / "~" ) *VCHAR
vcs        = "git+" url [ "@" rev ] [ "#" subdir ] [ ":" inner ]
subdir     = part *( "/" part )
word       = ( ALPHA / DIGIT ) *( ALPHA / DIGIT / "." / "_" / "-" )
part       = <one or more characters, neither "/" nor ":", not beginning with ".">
identifier = <a Python identifier>
url        = <a URL with scheme https, http, ssh, file or git, naming a repository>
rev        = <a git revision>
```

**3.3.1** A `<ref>` MUST be read as a `vcs` where it begins with `git+` or contains `#`, as a `path`
where it begins with `.`, `/` or `~`, and as a `name` otherwise.

**3.3.2** A `name` with no `@<flowverse>/` MUST name a flow of the flowverse `official`.

**3.3.3** A `name` with a `<flowverse>` of `local` or `user` MUST NOT have an `<owner>`.

**3.3.4** `@local/<flow>` MUST name the flow `<flow>` in the directory `.hmz/flows` of the
workspace, and `@user/<flow>` the flow `<flow>` in `<data>/flows` (Section 4.9 of [DAEMON-FILES]).

**3.3.5** A bare `<flow>` MUST resolve to the first flow of that name found by looking, in order, in
`local`, `user`, `official` and then every other flowverse ([FLOWS]).

**3.3.6** `:<inner>` MUST name another flow defined in the same module as the flow before it.

**3.3.7** A `vcs` ref MUST name the flow in the directory `<subdir>` of the repository at `<url>`
checked out at `<rev>`, the repository's root where `#<subdir>` is absent and its default branch
where `@<rev>` is absent.

**3.3.8** `hmz exec` MUST NOT install a flow; a flow a flowverse lists but that is not installed
MUST be refused, naming the flowverse it is to be installed from.

**3.3.9** A name written as `local/<flow>`, `user/<flow>`, `official/<flow>` or `<flowverse>/<flow>`
for an existing flowverse MUST be refused with a message that gives the name as it is written now.

**3.3.10** A relative path written without its leading `./` MUST be refused with a message that
gives it with its `./`.

**3.3.11** The name `chat` MUST name a flow as any other name does; a chat is not a flow, and is
started by `hmz chat` ([HMZ-CHAT]).

### 3.4. Writing an agent

```abnf
agent   = role "=" ( harness [ "@" account ] "/" model [ ":" effort ] / nous )
role    = identifier
nous    = ALPHA *( ALPHA / DIGIT / "_" / "." / "-" )
harness = <a harness name or alias, or the name of a harness added under clis>
account = 1*<character other than "/">
model   = 1*<character>
effort  = [ letters *( ( "-" / "_" / SP ) letters ) ]
letters = 1*ALPHA
```

**3.4.1** `hmz exec` MUST read an `-a` item by splitting it at its first `=` into `<role>` and the
rest; an item with no `=` or with an empty `<role>` MUST be a usage error.

**3.4.2** `<role>` MUST be a Python identifier.

**3.4.3** The rest of an `-a` item MUST NOT contain `,` outside `[` `]`.

**3.4.4** `hmz exec` MUST take `<harness>`, and the `@<account>` that follows it, from the text
before the first `/` of the rest, splitting that text at its first `@`.

**3.4.5** An `@` followed by nothing before the `/` MUST be a usage error.

**3.4.6** Where the text after the first `/` contains `:` and the text after its last `:` is empty
or matches `<effort>`, `hmz exec` MUST take that text as `<effort>` and the text before that `:` as
`<model>`; otherwise the whole text after the first `/` MUST be `<model>` and the effort MUST be
none.

**3.4.7** `<model>` MUST NOT be empty, and MUST be passed to the harness unchecked.

**3.4.8** An effort that is empty, absent or `auto` MUST mean the harness's own default.

**3.4.9** Any other effort MUST be on the harness's ladder (Section 4 of [CONCEPTS]); an effort off the
ladder MUST be refused under Section 3.7.

**3.4.10** An `-a` item without `@<account>` MUST run the harness as the harness machine's own
login.

**3.4.11** A `<harness>` that names no harness MUST be a usage error.

**3.4.12** A `<role>` given twice across every `-a` MUST be a usage error.

**3.4.13** The rest of an `-a` item that contains no `/` MUST be read as `<nous>`, the name of a
virtual nous (Section 11.3 of [DAEMON-AGENTS]); a `<nous>` that names a harness, or no virtual nous written
in the settings file (Section 7 of [DAEMON-SETTINGS]), MUST be a usage error.

> Informative: `coder=claude/claude-opus-5:high`, `rev=codex@work/gpt-5:medium`, `fast=smart` (the
> virtual nous `smart`), `m=opencode/openrouter/qwen3:8b` (the model is `openrouter/qwen3:8b`, no
> effort), and `m=opencode/ollama/qwen3:latest:auto` (the model is `ollama/qwen3:latest`).

### 3.5. Writing an env

```abnf
env       = role "=" backend [ "@" provider ] [ workdir ]
backend   = "local" / "ssh" / "docker" / "swarm" / "apple-container" / "slurm"
provider  = runtime / "[" host "]"
runtime   = word
host      = [ login "@" ] hostname [ ":" 1*5DIGIT ]
login     = ( ALPHA / DIGIT / "_" ) *( ALPHA / DIGIT / "." / "_" / "%" / "+" / "-" )
hostname  = ( ALPHA / DIGIT / "_" ) *( ALPHA / DIGIT / "." / "_" / "-" )
workdir   = "/" *VCHAR
```

**3.5.1** `hmz exec` MUST read an `-e` item as `<role>`, `=`, `<backend>` up to the first `@` or
`/`, `@<provider>` where an `@` follows, and `<workdir>` from the first `/` after the provider; an
item that cannot be read so MUST be a usage error.

**3.5.2** `<role>` MUST be a Python identifier.

**3.5.3** `<backend>` MUST be one of the six values of the grammar.

**3.5.4** `local` MUST NOT take a provider.

**3.5.5** `ssh` MUST take a provider.

**3.5.6** A `<runtime>` MUST name a runtime written in the settings file for that backend (Section
9 of [DAEMON-SETTINGS]); a name no runtime of that backend is written under MUST be refused.

**3.5.7** A bracketed `<host>` MUST be accepted for `ssh` alone, MUST be handed to `ssh` as written,
and MUST NOT name a written runtime.

**3.5.8** For `docker`, `swarm`, `apple-container` and `slurm`, the absence of a provider MUST mean
this machine: docker's default daemon here, the swarm this machine manages, this Mac's Apple
containers, and the Slurm cluster this machine submits to, respectively.

**3.5.9** An `@` followed by no provider MUST be a usage error.

**3.5.10** `<workdir>` MAY be omitted only where the provider names a runtime written with a
workdir, in which case that workdir MUST be used.

**3.5.11** A `<workdir>` of `/~` or beginning `/~/` MUST name a directory relative to the home
directory of the login on the env machine.

**3.5.12** A `<role>` given twice across every `-e` MUST be a usage error.

**3.5.13** `local@<anything>`, `docker@local`, `swarm@local`, `apple-container@local` and
`slurm@local` where no runtime of that backend is written as `local`, and an unbracketed ssh
destination that names no written runtime, MUST each be a usage error whose message gives the item
as it is written now.

> Informative: `repo=local/home/me/repo`, `repo=ssh@gpu-box/~/repo`, `repo=ssh@gpu-box` (the
> workdir `gpu-box` was written with), `repo=ssh@[me@far.host:2222]/srv/repo`,
> `box=docker/srv/repo`, `box=docker@gpubox/srv/repo`.

### 3.6. Writing params and a budget

```abnf
param    = key "=" value / limit
key      = ( ALPHA / "_" ) *( wordchar / "-" )
wordchar = <a character Python's regular expressions match as \w>
value    = *<character>
limit    = "budget." ( name / "graceful" [ "." name ] ) "=" value
name     = "duration" / "cost" / "output_tokens"
```

**3.6.1** A `-p` item that is not `<key>=<value>` or `budget.<name>=<value>` MUST be a usage error.

**3.6.2** A key MUST be given at most once across every `-p`.

**3.6.3** `<value>` MUST be everything after the first `=`, unchanged.

**3.6.4** `hmz exec` MUST hand every param that is not a `budget.` limit to the flow's params model
([FLOWS]); a param the model refuses MUST be refused under Section 3.7.

**3.6.5** `budget` with no limit MUST be a usage error.

**3.6.6** `budget.<name>` with a `<name>` other than `duration`, `cost`, `output_tokens`,
`graceful`, `graceful.duration`, `graceful.cost` and `graceful.output_tokens` MUST be a usage error.

**3.6.7** `budget.duration` MUST accept a non-negative finite number of seconds; a concatenation of
numbers each followed by one of the units `w`, `d`, `h`, `m` and `s`, each unit at most once; an ISO
8601 duration; or `HH:MM:SS`.

**3.6.8** `budget.cost` MUST accept a non-negative number of US dollars, optionally preceded by `$`,
or `inf` for no limit.

**3.6.9** `budget.output_tokens` MUST accept a whole number, optionally written with `_`, or a
decimal number followed by `k` (thousands) or `m` (millions) that comes to a whole number.

**3.6.10** `budget.graceful` and `budget.graceful.<name>` MUST accept `1`, `true`, `yes` and `on` as
true and `0`, `false`, `no` and `off` as false, in any case. `budget.graceful` MUST set whether
every limit is graceful, and `budget.graceful.<name>` whether the limit `<name>` is, overriding
`budget.graceful` for that limit.

**3.6.11** A limit value that Section 3.6.7 to Section 3.6.10 do not accept MUST be a usage error.

**3.6.12** A budget that sets none of `duration`, `cost` and `output_tokens` MUST be a usage error.

**3.6.13** A line with no `budget.` limit MUST be refused under Section 3.7.

### 3.7. Refusals before the epic starts

**3.7.1** Every refusal of a well-formed line MUST be written to standard error as `hmz exec: error:
<reason>`, MUST exit with status 2, and MUST happen before any agent has started; the daemon's
refusal to start the epic MUST be written so, its message as `<reason>`.

**3.7.2** `hmz exec` MUST refuse a flow that cannot be found or loaded.

**3.7.3** `hmz exec` MUST refuse an agent or env role the flow does not declare, naming the roles it
declares.

**3.7.4** `hmz exec` MUST refuse a role the flow fills itself.

**3.7.5** `hmz exec` MUST refuse a line that leaves a required role unfilled, naming the role.

**3.7.6** `hmz exec` MUST refuse an agent whose harness is not the harness its role requires, or
lacks a capability its role requires.

**3.7.7** `hmz exec` MUST refuse an `@<account>` that names no account of that harness.

**3.7.8** `hmz exec` MUST refuse params the flow's params model refuses, with the model's reason.

**3.7.9** `hmz exec` MUST refuse a `--resume` that Section 3.9 cannot satisfy.

**3.7.10** `hmz exec` MUST refuse a `--backup` naming no backup target in the settings file.

**3.7.11** `hmz exec` MUST refuse an env that cannot be reached, or whose machine has fewer
resources than its role declares, naming the role, once every runtime fallback (Section 7 of [DAEMON])
has been tried.

**3.7.12** `hmz exec` MUST refuse a line where an agent's harness cannot run where the harness
setting of its env's runtime says (Section 6 of [DAEMON]).

**3.7.13** `hmz exec` MUST refuse a skill a role names that cannot be found or fetched.

> Informative: `hmz exec: error: aot needs an agent for 'coder'; specify each with -a
> ROLE=CLI/MODEL:EFFORT`; `hmz exec: error: aot requires a budget: specify with -p
> budget.cost=...,budget.duration=...,budget.output_tokens=...`.

### 3.8. Where a harness runs

**3.8.1** An option of `hmz exec` MUST NOT say where a harness runs.

**3.8.2** Where each harness runs MUST be decided as Section 6 of [DAEMON] specifies.

**3.8.3** Where an env moves to a fallback runtime, `hmz exec` MUST write `hmz exec: <runtime>
cannot hold '<role>': <reason>; using <runtime>` to standard error, each `<runtime>` written as
`<backend>:<name>`.

### 3.9. Resuming

**3.9.1** With `--resume`, `hmz exec` MUST pick up the newest epic of the same flow in this
workspace that saved progress and is not still running (Section 5 of [DAEMON]).

**3.9.2** With `--resume`, `hmz exec` MUST refuse a flow that cannot be resumed, and a flow with no
epic in this workspace that can be picked up.

**3.9.3** Without `--resume`, every epic MUST start from the beginning.

**3.9.4** An epic `--resume` picks up MUST run with the agents, envs, params and budget its own
command line gives, and with none of the epic it picks up from.

### 3.10. Profiling

**3.10.1** `--profile-flow` MUST profile the flow's own Python code for the epic (Section 19 of
[DAEMON-AGENTS]).

**3.10.2** `--profile-environment` MUST profile the programs the epic's agents start.

**3.10.3** Without the corresponding flag, `hmz exec` MUST NOT profile either, whatever the settings
file holds.

### 3.11. Backups

**3.11.1** `--backup <target>` MUST name a backup target the epic is backed up to; with more than
one, the epic MUST go to each.

**3.11.2** `--backup none` MUST mean no backup target; `none` together with any other target MUST be
a usage error, whose reason is `--backup none backs up nowhere, so it names no target beside`.

**3.11.3** Without `--backup`, the epic MUST go to the default targets of the settings file (Section
10 of [DAEMON-SETTINGS]).

**3.11.4** Once the epic has ended and its backups have not all finished, `hmz exec` MUST write
`hmz exec: backing the epic up` to standard error and wait for them for at most 60 seconds.

**3.11.5** Where a backup has not finished after that wait, `hmz exec` MUST write ``hmz exec: a
backup took longer than 60s and was left; `hmz backup run EPIC` sends it again`` to standard error,
and MUST exit as the epic had it.

### 3.12. Nobody at the prompt

**3.12.1** An epic `hmz exec` starts MUST have its outworlder away for its whole length ([FLOWS]):
a question the flow asks MUST be answered without waiting, as the flow API specifies for an away
outworlder.

**3.12.2** An `asks` event MUST still be written (Section 8).

### 3.13. Signals

**3.13.1** On `SIGINT`, `SIGTERM` or `SIGHUP`, `hmz exec` MUST stop its epic, MUST wait until the
epic has ended, and MUST then exit with status 128 plus the number of the first signal received.

**3.13.2** A signal whose disposition was set to ignore when `hmz exec` started MUST remain ignored.

**3.13.3** A second `SIGTERM` or `SIGHUP` while the epic stops MUST be ignored.

**3.13.4** A second `SIGINT` while the epic stops MUST force it, and MUST end the process by
`SIGINT` once the epic's sessions are closed or 5 seconds have passed, whichever comes first.

**3.13.5** An interrupt that arrives before the epic has started or after it has ended MUST exit
with status 130 without writing a traceback.

### 3.14. Error reports

**3.14.1** `hmz exec` MUST start reporting errors as it starts, where the effective answer whether
error reports are sent is yes (Section 3.3.1 and Section 7.3 of [CLI-RUNTIME]), and MUST NOT
report otherwise.

**3.14.2** `hmz exec` MUST NOT ask whether error reports are sent, and MUST NOT write the answer.

## 4. OPTIONS

### 4.1. `-h`, `--help`

**4.1.1** `-h` and `--help` MUST write the help of `hmz exec` to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states for every command.

### 4.2. `-f`, `--flow` `<ref>`

**4.2.1** `-f` and `--flow` MUST be the same option, which names the flow to run (Section 3.3).

**4.2.2** The option MUST be given; where it is given more than once, the last occurrence MUST be
the one used.

### 4.3. `-a`, `--agents` `<agents>`

**4.3.1** `-a` and `--agents` MUST be the same option, accepted any number of times, each
occurrence a list of items (Section 3.2) that each give an agent role what it runs (Section 3.4).

### 4.4. `-e`, `--envs` `<envs>`

**4.4.1** `-e` and `--envs` MUST be the same option, accepted any number of times, each occurrence a
list of items (Section 3.2) that each give an env role where it works (Section 3.5).

### 4.5. `-p`, `--params` `<params>`

**4.5.1** `-p` and `--params` MUST be the same option, accepted any number of times, each
occurrence a list of items (Section 3.2) that each give a param or a limit of the budget (Section
3.6).

### 4.6. `--profile-flow`

**4.6.1** `--profile-flow` MUST be a flag that takes no value, and MUST have the effect of Section
3.10.1.

### 4.7. `--profile-environment`

**4.7.1** `--profile-environment` MUST be a flag that takes no value, and MUST have the effect of
Section 3.10.2.

### 4.8. `--resume`

**4.8.1** `--resume` MUST be a flag that takes no value, and MUST have the effect of Section 3.9.

### 4.9. `--json`

**4.9.1** `--json` MUST be a flag that takes no value, and MUST make `hmz exec` write as Section 8.2
states instead of Section 8.1.

### 4.10. `--backup` `<target>`

**4.10.1** `--backup` MUST be accepted any number of times, each occurrence naming one backup target
or `none` (Section 3.11).

## 5. EXIT STATUS

| Status | Condition |
| --- | --- |
| 0 | The flow returned; the epic's budget stopped it (Section 8.1.8); or `-h` or `--help` was given |
| 1 | The epic ended `failed` or `crashed` (Section 8.1.9); or the daemon cannot be reached or is of another protocol version (Section 3.1.2) |
| 2 | A usage error, or a refusal before the epic started (Section 3.7) |
| 129 | `SIGHUP` stopped the epic (Section 3.13.1) |
| 130 | `SIGINT` stopped the epic (Section 3.13.1), or an interrupt arrived before the epic started or after it ended (Section 3.13.5) |
| 143 | `SIGTERM` stopped the epic (Section 3.13.1) |

**5.1** `hmz exec` MUST exit with status 128 plus the signal number where a signal stopped its epic,
and with status 130 where it is interrupted before its epic has started or after it has ended; these
statuses are those Section 3.8.3 of [HMZ] assigns `hmz exec` beside the statuses common to every
command.

**5.2** `hmz exec` MUST NOT exit with a status the table does not list.

## 6. ENVIRONMENT

| Variable | Effect |
| --- | --- |
| `NO_COLOR`, `FORCE_COLOR`, `TERM` | Whether escapes, the clock of Section 8.1.6 among them, are written (Section 3.5.1 of [CLI-RUNTIME]) |
| `HUMANIZE_SENTRY` | Whether error reports are sent (Section 3.14, Section 3.3.1 of [CLI-RUNTIME]) |

**6.1** An option of `hmz exec` MUST NOT have an equivalent environment variable.

## 7. FILES

| Path | Read or written | Clause |
| --- | --- | --- |
| `<workspace>/.hmz/flows/` | read, for a flow of the flowverse `local` | Section 5.3.2 of [DAEMON-FILES] |
| `<data>/flows/` | read, for a flow of the flowverse `user` | Section 4.9.1 of [DAEMON-FILES] |
| the epic directory and its records | read, for what Section 8 writes | Section 6 of [DAEMON-FILES] |
| `<config>/settings.toml` | read, for `enable_sentry` alone | Section 4.2 of [CLI-RUNTIME] |
| `<mdir>/daemon.sock` | connected to, to reach this machine's daemon | Section 6.1 of [CLI-RUNTIME] |

## 8. STANDARD STREAMS

### 8.1. Without `--json`

**8.1.1** Without `--json`, `hmz exec` MUST draw the epic from the `event` records of its epic
(Section 6 of [DAEMON-FILES]) on standard error, one line or block per event, and MUST write each `printed`
record to standard output and each `notice` record to standard error as `hmz exec: <text>`.

**8.1.2** Each event line MUST say which agent it is about, and, where that agent holds two or more
sessions, which session.

**8.1.3** A turn's `result` MUST be followed on standard error by a line of what the turn cost in
tokens by kind and, where the model has a known price, in US dollars.

**8.1.4** A turn's answer MUST be written to standard output followed by a line feed, unless both
standard output and standard error are terminals.

**8.1.5** A turn whose answer is empty MUST write nothing to standard output.

**8.1.6** Where standard error is a terminal and escapes are allowed (Section 3.6 of [HMZ]),
`hmz exec` MUST draw a clock at the foot of the output that says which agent is working, or the
number of turns working, and for the number of seconds, and that says the epic is starting, and for
the number of seconds, before its first turn opens.

**8.1.7** Where a cost limit applies to a model with no known price, `hmz exec` MUST write `hmz
exec: nobody lists a price for <model>[, <model>...], so cost=<limit> cannot stop what it spends` to
standard error before the flow is called, and MUST run the epic.

**8.1.8** Where the epic's budget stopped it, `hmz exec` MUST write `hmz exec: stopped --
<reason>` to standard error and MUST exit with status 0.

**8.1.9** Where the epic ends `failed` or `crashed`, `hmz exec` MUST write the `why` of its `ended`
record -- the exception, or the traceback -- to standard error and exit with status 1.

**8.1.10** The diagnostics of Section 3.1.2, Section 3.7.1, Section 3.8.3, Section 3.11.4 and
Section 3.11.5 MUST be written to standard error with or without `--json`.

**8.1.11** The `<reason>` of Section 8.1.8 MUST name the limit of the budget that stopped the epic,
and the line of Section 8.1.8 MUST be written to standard error with or without `--json`.

### 8.2. With `--json`

**8.2.1** With `--json`, `hmz exec` MUST write an NDJSON stream (Section 3.2.6 of [HMZ]) to standard
output, one object per `event` record of its epic, each flushed as it is written.

**8.2.2** With `--json`, `hmz exec` MUST write nothing else to standard output, and MUST write each
`printed` record, all the flow or code it calls writes, to standard error.

**8.2.3** Every object MUST carry exactly the keys of the following table, every time:

| Key | Type | Value |
| --- | --- | --- |
| `at` | number | Unix time the event was recorded |
| `agent` | string | the agent's own name, never the role it fills |
| `cli` | string | the harness |
| `model` | string | the model the agent was configured with |
| `session` | string | the harness's own id for the session; `""` before it has one, and for an event not about one session |
| `kind` | string | `begins`, `ends`, `text`, `reasoning`, `tool`, `subagent`, `subagent-ends`, `asks`, `took`, `notice`, `failed` or `result` |
| `text` | string | the event's words |
| `whose` | string | for `subagent` and `subagent-ends`, the harness's id for the subagent; else `""` |
| `tokens` | object | on `result`, tokens by model where the harness reports them; else `{}` |
| `spent` | object | on `result`, tokens by kind where the harness reports them; else `{}` |

**8.2.4** The meaning of each `kind` MUST be as Section 4 of [CONCEPTS] defines it.

## 9. EXAMPLES

```text
hmz exec -f ralph_loop -a coder=claude/claude-opus-5:high -p budget.cost=5 "$(cat TASK.md)"
```

> Informative: runs the flow `ralph_loop` of the flowverse `official` in this directory, its role
> `coder` filled by Claude Code at effort `high`, until it returns or has spent 5 US dollars.

```text
hmz exec -f @local/review -a rev=codex@work/gpt-5:medium -e repo=ssh@gpu-box/~/repo \
  -p budget.duration=2h,budget.graceful=yes --backup lab --json -- "-fix the build"
```

> Informative: runs the flow `review` of the workspace's `.hmz/flows`, with the account `work` of
> codex, on the runtime `gpu-box`, for at most 2 hours, backs the epic up to `lab`, and writes its
> events as NDJSON; the task begins with `-` and so follows `--`.

## 10. SEE ALSO

[hmz(1)](hmz.1.md), [hmz-chat(1)](hmz-chat.1.md), [hmz-backup(1)](hmz-backup.1.md),
[hmz-runs(1)](hmz-runs.1.md), [hmz-web(1)](hmz-web.1.md)

## 11. REFERENCES

- **[HMZ]** "The Humanize Protocol: the program `hmz`", [`hmz.1.md`](hmz.1.md).
- **[HMZ-CHAT]** "The Humanize Protocol: the command `hmz chat`", [`hmz-chat.1.md`](hmz-chat.1.md).
- **[CLI-RUNTIME]** "The Humanize Protocol: Command-Line Runtime", [`runtime.md`](runtime.md).
- **[FLOWS]** "The Humanize Protocol: The Flow API", [`../flow/flows.md`](../flow/flows.md).
- **[CONCEPTS]** "The Humanize Protocol: Concepts", [`../concepts.md`](../concepts.md).
- **[DAEMON]** "The Humanize Protocol: Daemon", [`../daemon/daemon.md`](../daemon/daemon.md).
- **[DAEMON-AGENTS]** "The Humanize Protocol: Agents, Accounts, Chats and Ai-chan in the Daemon", [`../daemon/agents.md`](../daemon/agents.md).
- **[DAEMON-FILES]** "The Humanize Protocol: Daemon Files", [`../daemon/files.md`](../daemon/files.md).
- **[DAEMON-SETTINGS]** "The Humanize Protocol: Daemon Settings", [`../daemon/settings.md`](../daemon/settings.md).
