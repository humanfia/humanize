# hmz-hosts(1)

The Humanize Protocol: the command `hmz hosts`. Normative; cited by the tag [HMZ-HOSTS]. The
conventions of every page of protocol/cli/ are those of Section 3.1 of [HMZ].

## 1. NAME

hmz-hosts - list and close the hosts this daemon holds epics and chats in

## 2. SYNOPSIS

```text
hmz hosts [-h | --help]
hmz hosts list [--running] [<common>]
hmz hosts open [-w <dir>] [--slot <slot>] [<common>]
hmz hosts detach [-w <dir>] [--slot <slot>] [<common>]
hmz hosts stop [-w <dir>] [--slot <slot>] [<common>]
```

**2.1** `<common>` MUST stand for the options every declared command takes, `--json`,
`--daemon <name>` and `--no-color`, and for `-h` and `--help` (Section 3.9.5 of [HMZ]).

**2.2** `<dir>` MUST be a directory of the daemon's machine, and `<slot>` the `slot` of a host as
`hmz hosts list` writes it: `""` for a workspace's own host, `exec:<id>` for an epic beside it and
`chat:<id>` for a chat.

## 3. DESCRIPTION

### 3.1. The group

**3.1.1** `hmz hosts` MUST be a group of declared commands (Section 3.9.2 of [HMZ]) with the summary
`list and close the hosts this daemon holds epics and chats in`, holding `list`, `open`, `detach`
and `stop` in this order.

**3.1.2** `open`, `detach` and `stop` MUST name a host by `workspace`, the directory `-w` gives as
Section 3.9.12 of [HMZ] states of `-w`, and by `slot`, what `--slot` gives, or `""` where it is
absent.

**3.1.3** An **attached interface** is a web page, a terminal interface or a command that follows a
host (Section 2.6.6 of [CONCEPTS]) as one of its interfaces. A command of `hmz hosts` MUST NOT attach to
a host.

**3.1.4** A refusal of the daemon MUST be written, and exited with, as Section 3.9.8 of [HMZ]
states, in the words it was refused with.

### 3.2. Listing

**3.2.1** `hmz hosts list` MUST write one line per host the daemon holds, in the daemon's order,
which is the order the hosts started: its workspace, its `slot`, its state, its flow and its task,
in columns.

**3.2.2** In `hmz hosts list`, `state`, `kind`, `flow`, `epic`, `chat`, `task` and `asking` MUST be
as the daemon says them of a host going with an epic or a chat, and `idle`, `""`, `""`, `""`, `""`,
`""` and `[]` for any other host.

### 3.3. Opening

**3.3.1** `hmz hosts open` MUST start the host of Section 3.1.2 where none is ([PROCESSES]),
attaching nothing to it, and MUST answer a host already held as it is; it MUST write one line: the
host's process id, its workspace and its `slot`, in columns.

### 3.4. Detaching

**3.4.1** `hmz hosts detach` MUST, on the host of Section 3.1.2, let every attached interface
(Section 3.1.3) go, release every role those interfaces claimed, and leave every epic or chat
running, and MUST write the number of interfaces it let go.

### 3.5. Stopping

**3.5.1** `hmz hosts stop` MUST close the host of Section 3.1.2 ([PROCESSES]), stopping first an
epic or a chat it is running.

## 4. OPTIONS

### 4.1. `hmz hosts`

#### 4.1.1. `-h`, `--help`

**4.1.1.1** `-h` and `--help`, and `hmz hosts` with nothing after it, MUST make the group write its
help to standard output and exit with status 0, as Section 3.4.1 of [HMZ] states.

### 4.2. `hmz hosts list`

#### 4.2.1. `--running`

**4.2.1.1** With `--running`, only the hosts going with an epic or a chat, its state `running` or
`stopping`, MUST be written.

#### 4.2.2. `--json`

**4.2.2.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.2.3. `--daemon` `<name>`

**4.2.3.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.2.4. `--no-color`

**4.2.4.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.2.5. `-h`, `--help`

**4.2.5.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.3. `hmz hosts open`

#### 4.3.1. `-w`, `--workspace` `<dir>`

**4.3.1.1** `-w` and `--workspace` MUST be the same option, naming the host's workspace as Section
3.1.2 states.

#### 4.3.2. `--slot` `<slot>`

**4.3.2.1** `--slot` MUST name the host's `slot` as Section 3.1.2 states; `exec:` or `chat:` alone
MUST make a new `slot` of that kind, which the command writes.

#### 4.3.3. `--json`

**4.3.3.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.3.4. `--daemon` `<name>`

**4.3.4.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.3.5. `--no-color`

**4.3.5.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.3.6. `-h`, `--help`

**4.3.6.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.4. `hmz hosts detach`

#### 4.4.1. `-w`, `--workspace` `<dir>`

**4.4.1.1** `-w` and `--workspace` MUST be the same option, naming the host's workspace as Section
3.1.2 states.

#### 4.4.2. `--slot` `<slot>`

**4.4.2.1** `--slot` MUST name the host's `slot` as Section 3.1.2 states.

#### 4.4.3. `--json`

**4.4.3.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.4.4. `--daemon` `<name>`

**4.4.4.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.4.5. `--no-color`

**4.4.5.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.4.6. `-h`, `--help`

**4.4.6.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.5. `hmz hosts stop`

#### 4.5.1. `-w`, `--workspace` `<dir>`

**4.5.1.1** `-w` and `--workspace` MUST be the same option, naming the host's workspace as Section
3.1.2 states.

#### 4.5.2. `--slot` `<slot>`

**4.5.2.1** `--slot` MUST name the host's `slot` as Section 3.1.2 states.

#### 4.5.3. `--json`

**4.5.3.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.5.4. `--daemon` `<name>`

**4.5.4.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.5.5. `--no-color`

**4.5.5.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.5.6. `-h`, `--help`

**4.5.6.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


## 5. EXIT STATUS

| Status | Condition |
| --- | --- |
| 0 | the command did what was asked |
| 1 | the daemon refused |
| 2 | a usage error |
| 3 | the daemon cannot be reached, did not answer in time, or went away under a call |
| 130 | the command was interrupted |

**5.1** Every command of `hmz hosts` MUST exit as Section 3.9.8 of [HMZ] states for every declared
command, with no other status.

## 6. ENVIRONMENT

| Variable | Effect |
| --- | --- |
| `NO_COLOR`, `FORCE_COLOR`, `TERM` | whether escapes are written (Section 3.6.1 of [ENVIRONMENT]) |

## 7. FILES

| Path | Read or written | Clause |
| --- | --- | --- |
| `<mdir>/daemon.sock` | connected to, to reach this machine's daemon | Section 7.6.1 of [FILES] |

## 8. STANDARD STREAMS

**8.1** Without `--json`, `hmz hosts detach` MUST write `<n> frontends let go.`, `<n>` being the
number of attached interfaces it let go, and `hmz hosts stop` MUST write `Host closed.`

**8.2** Under `--json` each command MUST write one document, with the fields of the following
tables.

`hmz hosts list`:

| Field | Type | Holds |
| --- | --- | --- |
| `hosts` | list | the hosts, in the order they started |
| `hosts[].workspace` | string | the host's workspace |
| `hosts[].slot` | string | the host's `slot`, `""` for the workspace's own host |
| `hosts[].pid` | integer | the host's process id |
| `hosts[].started` | string | when the host started, ISO 8601 |
| `hosts[].state` | string | `running`, `stopping` or `idle` |
| `hosts[].kind` | string | `flow` for an epic, `chat` for a chat, `""` when idle |
| `hosts[].flow` | string | the flow of the epic going |
| `hosts[].epic` | string | the name the epic going is recorded under |
| `hosts[].chat` | string | the name of the chat going |
| `hosts[].task` | string | the epic's task, or the chat's first message |
| `hosts[].asking` | list | the questions it waits on, each `<run>:<question>` |

`hmz hosts open`: the host's `pid`, `workspace`, `started`, `kind`, `protocol` and `slot`:

| Field | Type | Holds |
| --- | --- | --- |
| `pid` | integer | the host's process id |
| `workspace` | string | the host's workspace |
| `started` | string | when the host started, ISO 8601 |
| `kind` | string | what the process is, always `host` |
| `protocol` | string | the version of the protocol the host speaks |
| `slot` | string | the host's `slot`, the one made where `--slot` was `exec:` or `chat:` alone |

`hmz hosts detach`:

| Field | Type | Holds |
| --- | --- | --- |
| `workspace` | string | the workspace of the host, as it was sent |
| `slot` | string | the `slot` of the host, as it was sent |
| `let_go` | integer | the number of attached interfaces let go |

`hmz hosts stop`:

| Field | Type | Holds |
| --- | --- | --- |
| `workspace` | string | the workspace of the host closed, as it was sent |
| `slot` | string | the `slot` of the host closed, as it was sent |

## 9. EXAMPLES

```text
hmz hosts list
hmz hosts list --running --json | jq -r '.hosts[] | select(.asking != []) | .workspace'
hmz hosts open --slot exec: --json | jq -r .slot
hmz hosts detach
hmz hosts stop -w ~/work/app --slot exec:1f2e
```

## 10. SEE ALSO

[hmz(1)](hmz.1.md), [hmz-epic(1)](hmz-epic.1.md), [hmz-chat(1)](hmz-chat.1.md),
[hmz-env(1)](hmz-env.1.md)

## 11. REFERENCES

- **[HMZ]** "The Humanize Protocol: the program `hmz`", [`hmz.1.md`](hmz.1.md).
- **[CONCEPTS]** "The Humanize Protocol: Core Concepts and Functional Behaviour",
  [`../concepts.md`](../concepts.md).
- **[HMZ-EPIC]** "The Humanize Protocol: the command `hmz epic`", [`hmz-epic.1.md`](hmz-epic.1.md).
- **[PROCESSES]** "The Humanize Protocol: Processes",
  [`../runtime/processes.md`](../runtime/processes.md).
- **[ENVIRONMENT]** "The Humanize Protocol: Environment",
  [`../runtime/environment.md`](../runtime/environment.md).
- **[FILES]** "The Humanize Protocol: Files", [`../runtime/files.md`](../runtime/files.md).
