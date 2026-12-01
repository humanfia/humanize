# hmz-backup(1)

The Humanize Protocol: the command `hmz backup`. Normative; cited by the tag [HMZ-BACKUP]. The
conventions of every page of protocol/cli/ are those of Section 3.1 of [HMZ].

## 1. NAME

hmz-backup - back epics up to git repositories, and download them again

## 2. SYNOPSIS

```text
hmz backup [-h]
hmz backup run <epic> [--to <target>]... [--no-wait] [--timeout <seconds>]
               [--json] [--daemon <name>] [--no-color]
hmz backup list [--target <target>] [--json] [--daemon <name>] [--no-color]
hmz backup pull <key> --target <target> [--json] [--daemon <name>] [--no-color]
```

**2.1** `hmz backup` MUST be a group of declared commands with the summary
`back epics up to git repositories, and download them again`, and what Section 3.9.2 of [HMZ] states
of declared commands MUST hold of each of `run`, `list` and `pull`.

**2.2** `<epic>` MUST be an epic's name, as `hmz runs list` prints it (Section 3.2 of [HMZ-RUNS]).

**2.3** `<key>` MUST be `<machine>/<workspace>/<epic>`, as `hmz backup list --target` prints it, or
the name of an epic or a chat alone.

**2.4** `<target>` MUST be the name of a backup target of the settings file (Section 10 of
[DAEMON-SETTINGS]), as `hmz backup list` prints it.

## 3. DESCRIPTION

### 3.1. Backing an epic up

**3.1.1** `hmz backup run <epic>` MUST have the daemon back `<epic>` up to each `--to`, where any
is given, the daemon choosing the targets as Section 3.1.8 of [HMZ-BACKUP] states.

**3.1.2** Without `--no-wait`, `hmz backup run` MUST then wait until the epic holds, for every
target it was queued for, a record of this backup, for at most `--timeout` seconds. A `--timeout`
of 0 or less MUST be as `--no-wait`.

**3.1.3** For each target whose record has `ok` true, `hmz backup run` MUST write `<target>:
uploaded <at>` and a line feed to standard output, `<at>` being the record's `at`.

**3.1.4** Where any target's record has `ok` false, `hmz backup run` MUST end as a declared command
the daemon refused (Section 3.9.8 of [HMZ]), its message being `<target>: failed, <error> <at>` for
each such target, joined by ` · `; without `--json` it MUST first write the lines of Section 3.1.3
for the targets that took the epic.

**3.1.5** With `--no-wait`, `hmz backup run` MUST NOT wait; it MUST write `Uploading to
<targets>` and a line feed to standard output, `<targets>` being `queued` joined by `, `.

**3.1.6** Where the wait of Section 3.1.2 ends before every target has a record, `hmz backup run`
MUST end as a declared command whose daemon did not answer in time (Section 3.9.8 of [HMZ]), with
the message
`The backup of <epic> did not finish within <seconds> seconds, and carries on in the daemon.`, and
MUST NOT stop the backup.

**3.1.7** Interrupting `hmz backup run` MUST NOT stop the backup.

**3.1.8** The targets of `hmz backup run <epic>` MUST be the targets `--to` names, else, where no
`--to` is given, the targets the epic was started with, else the default targets (`backup.defaults`,
Section 10 of [DAEMON-SETTINGS]).

**3.1.9** A `--to` naming a target the settings do not hold, and an epic with no target to go to
under Section 3.1.8, MUST be refused by the daemon, and `hmz backup run` MUST then end as a declared
command the daemon refused (Section 3.9.8 of [HMZ]), with nothing backed up.

**3.1.10** While a command of `hmz backup` waits on a target -- backing up to it, listing it or
downloading from it -- it MUST write nothing; what it states it MUST write once the daemon has
answered, as a declared command does (Section 3.9 of [HMZ]).

### 3.2. Listing

**3.2.1** `hmz backup list` without `--target` MUST write one line per backup target of the
settings (Section 10 of [DAEMON-SETTINGS]), in their order: its name, its URL, its branch, its policies
joined by `,`, and `default` where `backup.defaults` names it, in columns.

**3.2.2** Where there is no target, `hmz backup list` without `--target` and without `--json` MUST
write `No backup target.` and a line feed to standard error, and MUST exit with status 0.

**3.2.3** `hmz backup list --target <target>` MUST write one line per epic or chat the target holds,
in the daemon's order: its key, how it ended or `unfinished`, its flow or `chat` for a chat, `here`
where this machine holds it, and its task with white space runs collapsed and cut to 60 characters,
in columns.

### 3.3. Downloading

**3.3.1** Where `<key>` holds a `/`, `hmz backup pull <key> --target <target>` MUST have the daemon
download the epic or chat of that key from the target.

**3.3.2** Where `<key>` holds no `/` it is an epic's name or a chat's: `hmz backup pull` MUST have
the daemon download the one entry of the target whose epic or chat is `<key>`. Where no entry is, it
MUST end as a declared command the daemon refused (Section 3.9.8 of [HMZ]) with the message
`<target> holds no epic or chat <key>.`; where more than one is, with
`<target> holds <key> from more than one machine, name one of: <keys>.`, `<keys>` being their keys
joined by `, `; in neither case MUST it download anything.

**3.3.3** Once the daemon has downloaded it, `hmz backup pull` MUST write the name of the epic or
chat downloaded and a line feed to standard output.

## 4. OPTIONS

### 4.1. `hmz backup`

#### 4.1.1. `-h`, `--help`

**4.1.1.1** `-h` and `--help`, and `hmz backup` with no command after it, MUST write the help of the
group to standard output and exit with status 0 (Section 3.4.1 of [HMZ]).

### 4.2. `hmz backup run`

#### 4.2.1. `-h`, `--help`

**4.2.1.1** `-h` and `--help` MUST write the help of `hmz backup run` to standard output and exit
with status 0 (Section 3.4.1 of [HMZ]).

#### 4.2.2. `--to` `<target>`

**4.2.2.1** `--to` MUST be accepted any number of times, each occurrence naming a backup target to
upload to (Section 3.1.1).

#### 4.2.3. `--no-wait`

**4.2.3.1** `--no-wait` MUST be a flag that takes no value, with the effect of Section 3.1.5.

#### 4.2.4. `--timeout` `<seconds>`

**4.2.4.1** `--timeout` MUST take a decimal integer of seconds, MUST default to 600, and MUST bound
the wait of Section 3.1.2; a value that is not an integer MUST be a usage error.

#### 4.2.5. `--json`

**4.2.5.1** `--json` MUST make `hmz backup run` write one JSON document (Section 3.9.6 of [HMZ])
with the fields of Section 8.2.

#### 4.2.6. `--daemon` `<name>`

**4.2.6.1** `--daemon` MUST name the daemon to ask, as Section 3.9.5 of [HMZ] states for every
declared command.

#### 4.2.7. `--no-color`

**4.2.7.1** `--no-color` MUST make `hmz backup run` write no escapes (Section 3.9.5 of [HMZ]).

### 4.3. `hmz backup list`

#### 4.3.1. `-h`, `--help`

**4.3.1.1** `-h` and `--help` MUST write the help of `hmz backup list` to standard output and exit
with status 0 (Section 3.4.1 of [HMZ]).

#### 4.3.2. `--target` `<target>`

**4.3.2.1** `--target` MUST name the backup target whose epics and chats are listed (Section
3.2.3); without it, the backup targets themselves MUST be listed (Section 3.2.1).

#### 4.3.3. `--json`

**4.3.3.1** `--json` MUST make `hmz backup list` write one JSON document (Section 3.9.6 of [HMZ])
with the fields of Section 8.3.

#### 4.3.4. `--daemon` `<name>`

**4.3.4.1** `--daemon` MUST name the daemon to ask, as Section 3.9.5 of [HMZ] states for every
declared command.

#### 4.3.5. `--no-color`

**4.3.5.1** `--no-color` MUST make `hmz backup list` write no escapes (Section 3.9.5 of [HMZ]).

### 4.4. `hmz backup pull`

#### 4.4.1. `-h`, `--help`

**4.4.1.1** `-h` and `--help` MUST write the help of `hmz backup pull` to standard output and exit
with status 0 (Section 3.4.1 of [HMZ]).

#### 4.4.2. `--target` `<target>`

**4.4.2.1** `--target` MUST be given, and MUST name the backup target to download from (Section
3.3); its absence MUST be a usage error.

#### 4.4.3. `--json`

**4.4.3.1** `--json` MUST make `hmz backup pull` write one JSON document (Section 3.9.6 of [HMZ])
with the fields of Section 8.4.

#### 4.4.4. `--daemon` `<name>`

**4.4.4.1** `--daemon` MUST name the daemon to ask, as Section 3.9.5 of [HMZ] states for every
declared command.

#### 4.4.5. `--no-color`

**4.4.5.1** `--no-color` MUST make `hmz backup pull` write no escapes (Section 3.9.5 of [HMZ]).

## 5. EXIT STATUS

| Status | Condition |
| --- | --- |
| 0 | The command did what it was asked, or its help was written |
| 1 | The daemon refused, a target did not take the epic (Section 3.1.4), or the key names no entry or more than one (Section 3.3.2) |
| 2 | A usage error |
| 3 | The daemon cannot be reached or did not answer in time, the wait of Section 3.1.6 among them |
| 130 | The command was interrupted |

**5.1** Each command of `hmz backup` MUST exit as Section 3.9.8 of [HMZ] states for declared
commands, and with no status the table does not list.

## 6. ENVIRONMENT

| Variable | Effect |
| --- | --- |
| `NO_COLOR`, `FORCE_COLOR`, `TERM` | Whether escapes are written (Section 3.5.1 of [CLI-RUNTIME]) |

## 7. FILES

None.

## 8. STANDARD STREAMS

### 8.1. Common to every command of the group

**8.1.1** Without `--json`, each command MUST write to standard output the lines of Section 3, and
every refusal to standard error as Section 3.9.7 of [HMZ] states for declared commands. With
`--json`, each command MUST write one JSON document whose fields are those of Section 8.2 to Section
8.4, or the error document of Section 3.9.6 of [HMZ].

### 8.2. `hmz backup run`

| Field | Type | Value |
| --- | --- | --- |
| `queued` | list | names of the targets the upload was queued for |
| `backed` | object | how each upload went, by target name, each with `at`, `ok`, `error` and `why`; `{}` with `--no-wait` |

**8.2.1** Where every target took the epic, the document MUST be `{"queued": [<target>...],
"backed": {<target>: {"at", "ok", "error", "why"}}}`; with `--no-wait`, `{"queued":
[<target>...], "backed": {}}`.

### 8.3. `hmz backup list`

| Field | Type | Value |
| --- | --- | --- |
| `targets` | list | without `--target`: the backup targets, each with `name`, `url`, `branch`, `policies` and `every` |
| `defaults` | list | without `--target`: names of the targets an epic is backed up to when it names none |
| `epics` | list | with `--target`: the epics and chats the target holds, newest first |
| `epics[].key` | string | what `hmz backup pull` takes: `<machine>/<workspace>/<epic>` |
| `epics[].machine` | string | the machine the epic ran on |
| `epics[].workspace` | string | the workspace the epic ran in |
| `epics[].epic` | string | the epic's name, or the chat's |
| `epics[].flow` | string | the flow the epic ran, or an empty string for a chat |
| `epics[].task` | string | the epic's task, or the chat's first message |
| `epics[].began` | string | when it began, ISO 8601 |
| `epics[].ended` | string | when it ended, ISO 8601, or an empty string |
| `epics[].how` | string | how it ended, or an empty string where it had not when backed up |
| `epics[].head` | string | the commit of the target that holds it |
| `epics[].chat` | boolean | whether it is a chat rather than an epic |
| `epics[].here` | boolean | whether this machine already holds it |

**8.3.1** Without `--target` the document MUST be `{"targets": [{"name", "url", "branch",
"policies", "every"}], "defaults": [<target>...]}`; with it, `{"epics": [...]}`.

### 8.4. `hmz backup pull`

| Field | Type | Value |
| --- | --- | --- |
| `name` | string | name of the epic or chat downloaded |

## 9. EXAMPLES

```text
hmz backup run 20261012T091500.123Z-1a2b3c
hmz backup run NAME --to lab --to home
hmz backup run NAME --no-wait --json
hmz backup list
hmz backup list --target lab
hmz backup list --target lab --json | jq -r '.epics[] | select(.here | not) | .key'
hmz backup pull laptop/project/20261012T091500.123Z-1a2b3c --target lab
hmz backup pull 20261012T091500.123Z-1a2b3c --target lab --json
```

> Informative: in order, these upload an epic to its own targets, or the default ones, and wait for
> the result; upload it to `lab` and `home`; queue the uploads and print the targets queued, as
> JSON; list the backup targets; list the epics and chats `lab` holds; print the key of every epic
> `lab` holds that this machine does not; download one epic of the machine `laptop` from `lab`;
> and download the one epic of that name `lab` holds and print its name as JSON.

## 10. SEE ALSO

[hmz(1)](hmz.1.md), [hmz-exec(1)](hmz-exec.1.md), [hmz-runs(1)](hmz-runs.1.md),
[hmz-settings(1)](hmz-settings.1.md)

## 11. REFERENCES

- **[HMZ]** "The Humanize Protocol: the program `hmz`", [`hmz.1.md`](hmz.1.md).
- **[HMZ-RUNS]** "The Humanize Protocol: the command `hmz runs`", [`hmz-runs.1.md`](hmz-runs.1.md).
- **[CLI-RUNTIME]** "The Humanize Protocol: Command-Line Runtime", [`runtime.md`](runtime.md).
- **[DAEMON-SETTINGS]** "The Humanize Protocol: Daemon Settings", [`../daemon/settings.md`](../daemon/settings.md).
