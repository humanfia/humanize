# hmz-runs(1)

The Humanize Protocol: the command `hmz runs`. Normative; cited by the tag [HMZ-RUNS]. The
conventions of every page of protocol/cli/ are those of Section 3.1 of [HMZ].

## 1. NAME

hmz-runs - list, read back, export and import epics, and total their spend

## 2. SYNOPSIS

```text
hmz runs [-h | --help]
hmz runs list [--workspace <path>] [--status <status>] [--flow <name>] [-q <text>]
              [--offset <n>] [--limit <n>] [<common>]
hmz runs show <name> [<common>]
hmz runs trace <name> [<common>]
hmz runs timeline <name> [--spans] [<common>]
hmz runs span <name> <id> [--layout <layout>] [<common>]
hmz runs export <name> [-o <file>] [<common>]
hmz runs import <file> [--there] [<common>]
hmz runs usage [--days <n>] [--workspace <path>] [<common>]
```

**2.1** `<common>` MUST stand for the options every declared command takes, `--json`,
`--daemon <name>` and `--no-color`, and for `-h` and `--help` (Section 3.9.5 of [HMZ]).

**2.2** `<name>` MUST be an epic's name as `hmz runs list` writes it, `<id>` a span's identifier as
`hmz runs timeline --spans` writes it, a decimal integer, and `<n>` a decimal integer.

## 3. DESCRIPTION

### 3.1. The group

**3.1.1** `hmz runs` MUST be a group of declared commands (Section 3.9.2 of [HMZ]) with the summary
`list, read back, export and import epics, and total their spend`, holding `list`, `show`, `trace`,
`timeline`, `span`, `export`, `import` and `usage` in this order.

**3.1.2** Where a command of this page writes a document a field a line, it MUST write the field's
name and its value in columns, in the answer's order. A value that is true MUST be written `yes`,
false `no`, `null` as nothing, a text with its white space runs collapsed, and a list or an object
as JSON on one line.

### 3.2. Listing and reading

**3.2.1** `hmz runs list` MUST list the epics of the daemon, of the workspace `--workspace` names,
that ended as `--status` says, of the flow `--flow` names and matching `-q`, at most `--limit` after
skipping `--offset`, each where it is given, and write one line per epic listed, in the daemon's
order, newest first: its `name`, `how`, `flow`, `began` and `task`, in columns.

**3.2.2** Where `offset` plus the number of epics listed is less than `total` and at least one epic
is listed, `hmz runs list` without `--json` MUST write `<shown> of <total> epics listed; pass
`--offset <next>` for the next ones.` and a line feed to standard error, `<shown>` being the number
listed and `<next>` the `offset` of the first epic not listed.

**3.2.3** `hmz runs show <name>` MUST read the epic and write one line per field the daemon keeps of
it but `task`, as Section 3.1.2 states, and then `task` on a line of its own followed by each line
of the task indented by two spaces.

### 3.3. Traces and timelines

**3.3.1** `hmz runs trace <name>` MUST read the epic's trace and write, for each of its sessions, a
line of its `key` and its `agent`, then one line per action indented by two spaces: its `at`, its
`seconds` to three decimal places, its `category` and its `name`, in columns.

**3.3.2** `hmz runs timeline <name>` MUST read the epic's timeline and write, for each process, a
line of its `id`, `kind`, name, label, and its `start` and `end` in seconds to three decimal places,
leaving out a name or a label that is empty; then, for each of its tracks, a line indented by two
spaces of the track's name and `<count> span` or `<count> spans`, `span` where `<count>` is 1.

**3.3.3** `hmz runs span <name> <id>` MUST read the span `<id>` of the epic's timeline in the layout
`--layout` names, or, without `--layout`, in the layout of that timeline. It MUST write the span as
Section 3.1.2 states, `args` in place of `task`, written after the others on a line `args` of its
own and then as JSON indented by two spaces, each line of it indented by two spaces more.

### 3.4. Export and import

**3.4.1** `hmz runs export <name>` MUST have the daemon export the epic as one archive (Section 5 of
[DAEMON], Section 5.7 of [CLI-RUNTIME]) and copy that archive to this machine.

**3.4.2** `hmz runs export` MUST write the absolute path of the file and a line feed to standard
output.

**3.4.3** `hmz runs import <file>` MUST copy the file to the daemon under its own name, and MUST
then have the daemon import it (Section 6.11 of [DAEMON-FILES]); an epic already there is refused.

**3.4.4** `hmz runs import` MUST write `Imported <name>` and a line feed to standard output, and,
where the answer's `resumable` is false and its `why` is not empty, `Imported · not resumable here:
<why>` and a line feed after it.

**3.4.5** Where the file of this machine cannot be read or written, `hmz runs export` and `hmz runs
import` MUST end as a declared command the daemon refused, with what the operating system said as
the message.

**3.4.6** `hmz runs export` MUST write the archive to this machine as Section 5.7 of [CLI-RUNTIME]
states: by a temporary file of mode `0600` renamed over the destination, never removing an archive
it wrote.

### 3.5. Usage

**3.5.1** `hmz runs usage` MUST total what the epics and chats of the daemon spent over the last
`--days` days, today included, of the workspace `--workspace` names where it is given; chats MUST
count as the flow `chat`.

**3.5.2** Without `--json`, `hmz runs usage` MUST write one table, in columns: the line `Flow`,
`Epics`, `Cost`, `Output tokens`, `Time working`; one line per flow of `flows`, its `flow`, `runs`,
`money`, `tokens` and `worked`; the line `Day`, `Epics`, `Cost`, `Output tokens`, `Time working`;
one such line per day of `days` whose `runs` is not 0, its `day` first; and the line `Total` with
those figures of `whole`.

## 4. OPTIONS

### 4.1. `hmz runs`

#### 4.1.1. `-h`, `--help`

**4.1.1.1** `-h` and `--help`, and `hmz runs` with nothing after it, MUST make the group write its
help to standard output and exit with status 0, as Section 3.4.1 of [HMZ] states.

### 4.2. `hmz runs list`

#### 4.2.1. `--workspace` `<path>`

**4.2.1.1** Notwithstanding Section 3.9.12 of [HMZ], a `--workspace <path>` MUST be told to the
daemon as an absolute path made on the machine the command runs on: a leading `~` or `~<user>`
expanded to that user's home directory; then, where the path is relative, taken from the working
directory; then normalised by its text alone, every `.` segment and repeated separator taken out
and every `..` segment taken out with the segment before it, with no link followed. Without it,
every workspace MUST be counted.

#### 4.2.2. `--status` `<status>`

**4.2.2.1** `--status` MUST be one of `running`, `done`, `failed`, `stopped` and `unfinished`, and
any other MUST be a usage error.

#### 4.2.3. `--flow` `<name>`

**4.2.3.1** `--flow` MUST list only the epics of the flow it names.

#### 4.2.4. `-q`, `--query` `<text>`

**4.2.4.1** `-q` and `--query` MUST be the same option, listing only the epics whose task, flow or
name contains `<text>`.

#### 4.2.5. `--offset` `<n>`

**4.2.5.1** `--offset` MUST be the number of the newest matching epics skipped.

#### 4.2.6. `--limit` `<n>`

**4.2.6.1** `--limit` MUST be the most epics listed, from 1 to 200, and MUST default to 50.

#### 4.2.7. `--json`

**4.2.7.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.2.8. `--daemon` `<name>`

**4.2.8.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.2.9. `--no-color`

**4.2.9.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.2.10. `-h`, `--help`

**4.2.10.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.3. `hmz runs show`

#### 4.3.1. `--json`

**4.3.1.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.3.2. `--daemon` `<name>`

**4.3.2.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.3.3. `--no-color`

**4.3.3.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.3.4. `-h`, `--help`

**4.3.4.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.4. `hmz runs trace`

#### 4.4.1. `--json`

**4.4.1.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.4.2. `--daemon` `<name>`

**4.4.2.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.4.3. `--no-color`

**4.4.3.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.4.4. `-h`, `--help`

**4.4.4.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.5. `hmz runs timeline`

#### 4.5.1. `--spans`

**4.5.1.1** With `--spans`, `hmz runs timeline` MUST write after each track one line per span of it,
indented by four spaces: its identifier (Section 19.6.10 of [DAEMON-AGENTS]), its start and its duration in
seconds to three decimal places, its category and its name, in columns.

#### 4.5.2. `--json`

**4.5.2.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.5.3. `--daemon` `<name>`

**4.5.3.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.5.4. `--no-color`

**4.5.4.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.5.5. `-h`, `--help`

**4.5.5.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.6. `hmz runs span`

#### 4.6.1. `--layout` `<layout>`

**4.6.1.1** `--layout` MUST be the `layout` of the timeline the id was read from; where the epic has
been laid out again since, the daemon refuses the span.

#### 4.6.2. `--json`

**4.6.2.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.6.3. `--daemon` `<name>`

**4.6.3.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.6.4. `--no-color`

**4.6.4.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.6.5. `-h`, `--help`

**4.6.5.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.7. `hmz runs export`

#### 4.7.1. `-o`, `--output` `<file>`

**4.7.1.1** `-o` and `--output` MUST be the same option. The file MUST be written in the directory
`-o` names, under the `filename` the daemon answered, where `-o` is a directory or ends in a path
separator, that directory being made where it is not there; at `-o` otherwise; and in the working
directory under that `filename` without `-o`. `-o` MUST be read as it is written, a relative one
from the working directory, and a leading `~` in it MUST NOT be expanded: `~/out/` names the
directory `out` in a directory `~` of the working directory. A file already there MUST be replaced, and MUST be left as it was where the export fails.

#### 4.7.2. `--json`

**4.7.2.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.7.3. `--daemon` `<name>`

**4.7.3.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.7.4. `--no-color`

**4.7.4.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.7.5. `-h`, `--help`

**4.7.5.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.8. `hmz runs import`

#### 4.8.1. `--there`

**4.8.1.1** `hmz runs import <file> --there` MUST copy nothing, and MUST have the daemon import the
file at `<file>` on its own machine, as it was written.

#### 4.8.2. `--json`

**4.8.2.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.8.3. `--daemon` `<name>`

**4.8.3.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.8.4. `--no-color`

**4.8.4.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.8.5. `-h`, `--help`

**4.8.5.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.9. `hmz runs usage`

#### 4.9.1. `--days` `<n>`

**4.9.1.1** `--days` MUST be the number of days counted back, today included, from 1 to 365, and
MUST default to 30.

#### 4.9.2. `--workspace` `<path>`

**4.9.2.1** `--workspace` MUST be read as Section 4.2.1.1 states, counting only the chats and epics
of that workspace.

#### 4.9.3. `--json`

**4.9.3.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.9.4. `--daemon` `<name>`

**4.9.4.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.9.5. `--no-color`

**4.9.5.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.9.6. `-h`, `--help`

**4.9.6.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


## 5. EXIT STATUS

| Status | Condition |
| --- | --- |
| 0 | the command did what was asked |
| 1 | the daemon refused, or a file of this machine cannot be read or written |
| 2 | a usage error |
| 3 | the daemon cannot be reached, did not answer in time, or went away under a call |
| 130 | the command was interrupted |

**5.1** Every command of `hmz runs` MUST exit as Section 3.9.8 of [HMZ] states for every declared
command, with no other status.

## 6. ENVIRONMENT

| Variable | Effect |
| --- | --- |
| `HOME` | the directory a leading `~` of `--workspace` stands for (Section 3.4.4 of [CLI-RUNTIME]) |
| `NO_COLOR`, `FORCE_COLOR`, `TERM` | whether escapes are written (Section 3.5.1 of [CLI-RUNTIME]) |

## 7. FILES

| Path | Read or written | Clause |
| --- | --- | --- |
| `<mdir>/daemon.sock` | connected to, to reach this machine's daemon | Section 6.1.1 of [CLI-RUNTIME] |
| `<destination>/<epic name>.hmzepic`, or the file `-o` names | written by `hmz runs export` | Section 5.7 of [CLI-RUNTIME] |
| `<file>` of `hmz runs import` without `--there` | read | Section 6.11 of [DAEMON-FILES] |

## 8. STANDARD STREAMS

**8.1** Under `--json` each command MUST write one document, with the fields of the following
tables.

`hmz runs list`, each epic of `runs` holding the fields of an epic row:

| Field | Type | Holds |
| --- | --- | --- |
| `runs` | list | the epics listed, newest first |
| `total` | integer | the number of epics that match the filters |
| `offset` | integer | the number of matching epics skipped |
| `limit` | integer | the most epics this answer lists |
| `counts` | object | the number of epics of each status, over every epic, by status |
| `flows` | list | the name of every flow an epic ran, sorted |

An epic row, of `runs[]` of `hmz runs list` and of `hmz runs show`:

| Field | Type | Holds |
| --- | --- | --- |
| `name` | string | the epic's name |
| `workspace` | string | path of the workspace folder the epic ran in |
| `folderless` | boolean | whether that workspace has no folder of its own |
| `kind` | string | always `flow` |
| `flow` | string | the flow the epic ran |
| `task` | string | the first line of the epic's task, cut at 240 characters; of `hmz runs show`, the whole task |
| `began` | string | when the epic began, ISO 8601 |
| `ended` | string | when the epic ended, ISO 8601, or `""` while it has not |
| `how` | string | its status: `running`, `done`, `failed`, `stopped` or `unfinished` |
| `agents` | list | the epic's agents, each with `name`, `role` and `runs`; of `hmz runs show`, also `backend`, `model`, `effort` and `provider` |
| `sessions` | integer, or list of `hmz runs show` | the number of sessions the epic opened; of `hmz runs show`, the sessions, each with `agent`, `backend`, `provider`, `ident`, `name`, `at`, `flow`, `parent` and `harness` |
| `resumable` | boolean | whether the epic's flow can be resumed |
| `spent` | object \| null | what the epic spent (cost, tokens, seconds, and each as text), or `null` where nothing was counted |
| `held` | boolean | whether a host of this daemon is running the epic now |
| `slot` | string | the `slot` of the host running the epic, or `""` |
| `asking` | list | the questions the running epic waits on, each as `<run>:<question>` |
| `backup` | list | names of the backup targets the epic was started with |
| `backed` | object | the last backup to each target, by target name, each with `at`, `ok`, `error` and `why` |

`hmz runs show` holds besides:

| Field | Type | Holds |
| --- | --- | --- |
| `at` | string | path of the directory the epic is written down in, on the daemon's machine |
| `ref` | string | the ref the epic's flow was started by |
| `envs` | list | the environments the epic was started with |
| `used` | list | the environments the epic used |
| `params` | object | the params the epic was started with |
| `budget` | object \| null | the budget the epic was started with, or `null` for none |
| `picked_up` | string | name of the epic this one resumed from, or `""` |
| `profile_flow` | boolean | whether the flow's own Python was profiled |
| `profile_environment` | boolean | whether the programs its agents ran were profiled |
| `picks_up` | boolean | whether a new epic can resume from this one |
| `foreign` | string | why an imported epic cannot be resumed on this machine, or `""` |
| `calls` | list | the tree of flows the epic called, each with `flow`, `task`, `began`, `ended`, `how` and `calls` |

`hmz runs trace`:

| Field | Type | Holds |
| --- | --- | --- |
| `sessions` | list | the sessions that did anything, in the order they started |
| `sessions[].key` | string | the session, as `<harness>:<session id>` |
| `sessions[].agent` | string | the agent the session belongs to |
| `sessions[].actions` | list | what the session did, in order |
| `sessions[].actions[].category` | string | the kind of action, `turn`, `llm` or `tool` among them |
| `sessions[].actions[].name` | string | what the action was: the tool called, the model asked |
| `sessions[].actions[].at` | string | when the action started, ISO 8601 |
| `sessions[].actions[].start` | number | when the action started, in seconds on the trace's clock |
| `sessions[].actions[].seconds` | number | how long the action took, in seconds |
| `sessions[].actions[].args` | object | everything else the action carried |

`hmz runs timeline`, the timeline (Section 19.6.8 of [DAEMON-AGENTS]):

| Field | Type | Holds |
| --- | --- | --- |
| `version` | integer | the version of the timeline document, 1 |
| `layout` | string | what identifies this laying out; span ids hold only with it |
| `epic` | string | the epic's name |
| `origin` | number | the earliest moment in the timeline, in seconds since the Unix epoch |
| `live` | boolean | whether the epic has not ended yet |
| `strings` | list | every text of the document once; other text fields are indexes into this list |
| `processes` | list | the processes, each with `id`, `kind`, `name`, `label`, `start`, `end`, `parent` and `tracks`; times are microseconds from `origin` |
| `tracks` | list | the tracks, each with `process`, `name`, `first`, `count`, `depths` and `spans`, the columns of its spans; a span's id is `first` plus its index |
| `spawns` | object | which span started which process, as two columns `span` and `process` |
| `summary` | object | start and end, process, track and span counts, and count, time and tokens by category |

`hmz runs span`, every field of the span (Section 19.6.8 of [DAEMON-AGENTS]):

| Field | Type | Holds |
| --- | --- | --- |
| `id` | integer | the span's id |
| `process` | integer | id of the process the span belongs to |
| `track` | integer | index of the track the span is on |
| `start` | integer | when the span started, in microseconds from the timeline's origin |
| `dur` | integer | how long the span lasted, in microseconds |
| `depth` | integer | how deeply the span is nested on its track |
| `cat` | string | the span's category |
| `name` | string | the span's name |
| `at` | string | when the span started, ISO 8601 UTC |
| `args` | object | everything the span carried |

`hmz runs export`:

| Field | Type | Holds |
| --- | --- | --- |
| `path` | string | absolute path of the file written |
| `filename` | string | the name the daemon gave the archive, `<name>.hmzepic` |
| `size` | integer | the archive's size in bytes |

`hmz runs import`:

| Field | Type | Holds |
| --- | --- | --- |
| `name` | string | name of the imported epic |
| `workspace` | string | path of the workspace folder the epic is kept under |
| `resumable` | boolean | whether the imported epic can be resumed on this daemon |
| `why` | string | why it cannot be resumed here, or `""` |

`hmz runs usage`:

| Field | Type | Holds |
| --- | --- | --- |
| `days_back` | integer | the number of days counted |
| `days` | list | one entry per UTC day, oldest first, each with `day` and the figures of `whole` |
| `flows` | list | one entry per flow, costliest first, each with `flow` and the figures of `whole` |
| `ended` | object | the number of chats and epics that ended each way, by status |
| `whole` | object | the totals over everything counted |
| `whole.runs` | integer | the number of chats and epics counted |
| `whole.cost` | number | what they cost, in US dollars |
| `whole.output_tokens` | integer | the number of output tokens they wrote |
| `whole.seconds` | number | the seconds their agents worked |
| `whole.money` | string | the cost as text, `$1.25` for one |
| `whole.tokens` | string | the output tokens as text, `12.5k` for one |
| `whole.worked` | string | the time working as text, `3m 20s` for one |

## 9. EXAMPLES

```text
hmz runs list --status failed --flow ralph_loop -q parser
hmz runs list --json | jq -r '.runs[].name'
hmz runs show 20261012T091500.123Z-1a2b3c
hmz runs timeline NAME --spans
hmz runs span NAME 42 --layout a1ed23f784909965 --json
hmz runs export NAME -o ~/epics/
hmz runs import /srv/epics/NAME.hmzepic --there --daemon lab
hmz runs usage --days 7 --workspace . --json | jq .whole.cost
```

## 10. SEE ALSO

[hmz(1)](hmz.1.md), [hmz-epic(1)](hmz-epic.1.md), [hmz-backup(1)](hmz-backup.1.md),
[hmz-exec(1)](hmz-exec.1.md)

## 11. REFERENCES

- **[CLI-RUNTIME]** "The Humanize Protocol: Command-Line Runtime", [`runtime.md`](runtime.md).
- **[HMZ]** "The Humanize Protocol: the program `hmz`", [`hmz.1.md`](hmz.1.md).
- **[DAEMON]** "The Humanize Protocol: Daemon", [`../daemon/daemon.md`](../daemon/daemon.md).
- **[DAEMON-AGENTS]** "The Humanize Protocol: Agents, Accounts, Chats and Ai-chan in the Daemon", [`../daemon/agents.md`](../daemon/agents.md).
- **[DAEMON-FILES]** "The Humanize Protocol: Daemon Files", [`../daemon/files.md`](../daemon/files.md).
