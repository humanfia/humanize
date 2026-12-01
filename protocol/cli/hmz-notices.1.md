# hmz-notices(1)

The Humanize Protocol: the command `hmz notices`. Normative; cited by the tag
[HMZ-NOTICES]. The conventions of every page of protocol/cli/ are those of Section 3.1 of [HMZ].

## 1. NAME

hmz-notices - list and follow what this daemon tells you about your epics and chats

## 2. SYNOPSIS

```text
hmz notices list [--after <id>] [--kind <kind>]...
hmz notices follow [--after <id>] [--kind <kind>]...
```

**2.1** Every form above also takes `--json`, `--daemon <name>`, `--no-color`, `-h` and `--help`
(Section 4).

## 3. DESCRIPTION

### 3.1. The group

**3.1.1** `hmz notices` MUST be a group of declared commands (Section 3.9.2 of [HMZ]) with the
summary `list and follow what this daemon tells you about your epics and chats`.

### 3.2. `hmz notices list`

**3.2.1** `hmz notices list` MUST read every notice the daemon keeps, after the notice `--after`
names where it is given, oldest first, and the `id` of the newest notice the daemon has made.

### 3.3. `hmz notices follow`

**3.3.1** `hmz notices follow` MUST follow the daemon's notices, after the notice `--after` names
where it is given, and otherwise from the newest notice the daemon had made when it began
following.

**3.3.2** Where it stops being told notices while the daemon is still reached, `hmz notices
follow` MUST follow them again after the last notice it was told, or, where it was told none,
after `--after`, or after the newest notice the daemon had made when it began following.

**3.3.3** `hmz notices follow` MUST run until it is interrupted, when it MUST stop following and
exit with status 130 (Section 3.9.13 of [HMZ]); where the connection to the daemon ends first it
MUST exit as a daemon that cannot be reached (Section 3.9.8 of [HMZ]).

**3.3.4** Where standard output is closed by its reader, `hmz notices follow` MUST stop writing and
exit with status 0.

## 4. OPTIONS

### 4.1. `hmz notices`

#### 4.1.1. `-h`, `--help`

**4.1.1.1** As Section 3.9.2 of [HMZ] states of every group of declared commands.

### 4.2. `hmz notices list`

#### 4.2.1. `--after` `<id>`

**4.2.1.1** `--after <id>` MUST be a whole number, and MUST leave out every notice whose `id`
is not greater than it.

#### 4.2.2. `--kind` `<kind>`

**4.2.2.1** `--kind <kind>` MAY be given more than once, and each MUST be one of `done`,
`failed`, `stopped`, `asked` and `listening`. It MUST leave out every notice whose `kind` is none
of those given. It MUST NOT change `last` (Section 8.1.2).

#### 4.2.3. `--json`

**4.2.3.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.2.4. `--daemon` `<name>`

**4.2.4.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.2.5. `--no-color`

**4.2.5.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.2.6. `-h`, `--help`

**4.2.6.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.3. `hmz notices follow`

#### 4.3.1. `--after` `<id>`

**4.3.1.1** `--after <id>` MUST be a whole number, and MUST make `hmz notices follow` first
write the notices kept whose `id` is greater than it; where it is absent only notices made from
then on are written.

#### 4.3.2. `--kind` `<kind>`

**4.3.2.1** `--kind <kind>` MAY be given more than once, and each MUST be one of `done`,
`failed`, `stopped`, `asked` and `listening`. It MUST leave out every notice whose `kind` is none
of those given.

#### 4.3.3. `--json`

**4.3.3.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.3.4. `--daemon` `<name>`

**4.3.4.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.3.5. `--no-color`

**4.3.5.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.3.6. `-h`, `--help`

**4.3.6.1** As Section 3.9.3 of [HMZ] states of every declared command.

## 5. EXIT STATUS

| Status | Condition |
| --- | --- |
| 0 | The command did what it was asked. |
| 1 | The daemon refused the request, or the command itself refused. |
| 2 | The command line cannot be read. |
| 3 | The daemon cannot be reached, did not answer in time, or went away under the command. |
| 130 | The command was interrupted. |

**5.1** Every command of `hmz notices` MUST exit as Section 3.9.8 of [HMZ] states of every declared
command, with no status but those of the table, and `hmz notices follow` as Section 3.3.3 and
Section 3.3.4 state.

## 6. ENVIRONMENT

None.

## 7. FILES

None.

## 8. STANDARD STREAMS

### 8.1. `hmz notices list`

**8.1.1** `hmz notices list` MUST write one line per notice it read, oldest first:
its `id`, when it was made in local time as `YYYY-MM-DD HH:MM:SS`, its kind as the web interface
names it (`Done`, `Failed`, `Stopped`, `Question`, `Waiting`), its `chat` or else its `epic`, and
the first line of its `text` that says anything, or else of its `task`, in columns.

**8.1.2** Its JSON document MUST be `{"notices": [...], "last": <id>}`, `last` being the `id` of
the newest notice the daemon has made, with these fields:

| Field | Type | Help |
| --- | --- | --- |
| `notices` | list | `the notices, oldest first, at most the latest 200` |
| `notices[].id` | integer | `its number, greater than that of every earlier notice` |
| `notices[].kind` | string | `` `done`, `failed`, `stopped`, `asked` or `listening` `` |
| `notices[].workspace` | string | `the workspace of the host it is about` |
| `notices[].slot` | string | `the slot of that host` |
| `notices[].epic` | string | `the name of the epic it is about, empty for a chat` |
| `notices[].chat` | string | `the name of the chat it is about, empty for an epic` |
| `notices[].flow` | string | `` the epic's flow, `chat` for a chat `` |
| `notices[].task` | string | `the epic's task, or the chat's first message` |
| `notices[].role` | string | `the role a question is asked of, else empty` |
| `notices[].text` | string | `what it says: the question, the reply, or why it failed` |
| `notices[].at` | number | `when it was made, seconds since the Unix epoch` |
| `last` | integer | `` the number of the newest notice the daemon has made, 0 when there is none; `hmz notices follow --after` takes it `` |

### 8.2. `hmz notices follow`

**8.2.1** `hmz notices follow` MUST write each notice it is told as a line holding
the columns of Section 8.1.1, separated by two spaces, as it is told.

**8.2.2** Under `--json` it MUST instead write each notice as one JSON document and a line feed, an
NDJSON stream (Section 3.2.6 of [HMZ]), which is the exception to what Section 3.9.6 of [HMZ] states
of `--json`.

**8.2.3** Each line MUST be flushed to standard output before the next notice is waited for.

**8.2.4** Each JSON document MUST hold these fields:

| Field | Type | Help |
| --- | --- | --- |
| `id` | integer | `its number, greater than that of every earlier notice` |
| `kind` | string | `` `done`, `failed`, `stopped`, `asked` or `listening` `` |
| `workspace` | string | `the workspace of the host it is about` |
| `slot` | string | `the slot of that host` |
| `epic` | string | `the name of the epic it is about, empty for a chat` |
| `chat` | string | `the name of the chat it is about, empty for an epic` |
| `flow` | string | `` the epic's flow, `chat` for a chat `` |
| `task` | string | `the epic's task, or the chat's first message` |
| `role` | string | `the role a question is asked of, else empty` |
| `text` | string | `what it says: the question, the reply, or why it failed` |
| `at` | number | `when it was made, seconds since the Unix epoch` |

## 9. EXAMPLES

> Informative:

```text
# lists the latest notices, oldest first
hmz notices list
# lists, as JSON, what failed or asked a question since notice 41
hmz notices list --after 41 --kind failed --kind asked --json
# prints each notice as it arrives
hmz notices follow
# prints each question an epic asks you, as it is asked
hmz notices follow --kind asked --json | jq -r .text
# follows on from the newest notice, missing none made in between
hmz notices follow --after "$(hmz notices list --json | jq .last)"
```

## 10. SEE ALSO

[hmz(1)](hmz.1.md), [hmz-ai(1)](hmz-ai.1.md), [hmz-epic(1)](hmz-epic.1.md)

## 11. REFERENCES

- **[HMZ]** "The Humanize Protocol: the program `hmz`", [`hmz.1.md`](hmz.1.md).
