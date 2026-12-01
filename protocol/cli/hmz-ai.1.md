# hmz-ai(1)

The Humanize Protocol: the command `hmz ai`. Normative; cited by the tag
[HMZ-AI]. The conventions of every page of protocol/cli/ are those of Section 3.1 of [HMZ].

## 1. NAME

hmz-ai - talk to Ai-chan, who operates hmz for you

## 2. SYNOPSIS

```text
hmz ai new <task> [--scope <scope>] [-w <path>] [--epic <name>] [--nous <nous>] [--preset <preset>] [--wait] [--timeout <seconds>]
hmz ai list
hmz ai rename <id> <title>
hmz ai forget <id> [-y]
hmz ai say <id> <text> [--no-wait] [--timeout <seconds>]
hmz ai wait <id> [--timeout <seconds>]
hmz ai stop <id>
```

**2.1** Every form above also takes `--json`, `--daemon <name>`, `--no-color`, `-h` and `--help`
(Section 4).

**2.2** `<id>` MUST be a whole number, the conversation's number as `hmz ai list` writes it; any
other `<id>` is a usage error (Section 3.9.9 of [HMZ]).

## 3. DESCRIPTION

### 3.1. The group

**3.1.1** `hmz ai` MUST be a group of declared commands (Section 3.9.2 of [HMZ]) with the summary
`talk to Ai-chan, who operates hmz for you`.

**3.1.2** An `<id>` of no conversation MUST be refused with status 1, `There is no Ai-chan
#<id>.`, by every command of this page that takes one.

### 3.2. `hmz ai new`

**3.2.1** `hmz ai new <task>` MUST make an Ai-chan conversation (Section 20 of [DAEMON-AGENTS]) with the
first line `<task>`, the nous `--nous` names and the preset `--preset` names, each left to the
daemon where absent, and the scope `--scope` where given, else `epic` where `--epic` is given,
else `workspace` where `--workspace` is given, else `daemon`.

**3.2.2** The conversation's epic MUST be `--epic` where given, and its workspace what
`--workspace` names where given, else the current directory for the scopes `workspace` and `epic`,
else none.

**3.2.3** With `--wait`, `hmz ai new` MUST then wait as `hmz ai wait` does (Section 3.6).

### 3.3. `hmz ai list`

**3.3.1** `hmz ai list` MUST read every Ai-chan conversation of the daemon, in the daemon's order.

### 3.4. `hmz ai rename` and `hmz ai forget`

**3.4.1** `hmz ai rename <id> <title>` MUST give the conversation the title `<title>`.

**3.4.2** `hmz ai forget <id>` MUST delete the conversation. Without `--yes` it MUST first read the
conversation, so that one that is not there is refused as Section 3.1.2 states, and MUST then ask as
Section 3.9.11 of [HMZ] states of a command that removes what cannot be brought back, with the
question ``Delete conversation <id> (<title>) with Ai-chan? It cannot be brought back.``

### 3.5. `hmz ai say`

**3.5.1** `hmz ai say <id> <text>` MUST take up the conversation, carrying a conversation that was
folded away on, and MUST then answer with `<text>` the first question Ai-chan waits on a person
with, or, where she waits on none and her turn is open, say `<text>` into her turn. It MUST wait
while she waits on no question and her turn is not open, and MUST let go of the conversation
however it ends.

**3.5.2** Unless `--no-wait` is given, `hmz ai say` MUST then wait until Ai-chan waits on a
question she did not wait on when `<text>` was sent.

### 3.6. `hmz ai wait`

**3.6.1** `hmz ai wait <id>` MUST take up the conversation as Section 3.5.1 states, wait until
Ai-chan waits on a person with a question, and let go of the conversation.

### 3.7. Ends of a wait

**3.7.1** Where Ai-chan waits on no question, her turn is not open and the conversation has ended
otherwise than `stopped`, `hmz ai say`, `hmz ai wait` and `hmz ai new --wait` MUST be refused with
status 1 and why it ended, or `This conversation failed. Start a new one.` where nothing says why.

**3.7.2** Where `--timeout` seconds pass before what is waited for comes, each MUST end as a daemon
that did not answer in time (Section 3.9.8 of [HMZ]), with the message
`Ai-chan did not answer in time`.

### 3.8. `hmz ai stop`

**3.8.1** `hmz ai stop <id>` MUST stop Ai-chan's open turn, the conversation taken up and let go
of as Section 3.5.1 states.

**3.8.2** `hmz ai stop` MUST NOT take up a conversation whose `state` is `folded`, which it MUST
refuse with status 1, `Ai-chan is not answering, so there is nothing to stop`.

## 4. OPTIONS

### 4.1. `hmz ai`

#### 4.1.1. `-h`, `--help`

**4.1.1.1** As Section 3.9.2 of [HMZ] states of every group of declared commands.

### 4.2. `hmz ai new`

#### 4.2.1. `--scope` `<scope>`

**4.2.1.1** `--scope <scope>` MUST be one of `daemon`, `workspace` and `epic`, and MUST set
what Ai-chan reaches: every workspace and epic of the daemon, one workspace, or one epic. Where it
is absent the scope is chosen as Section 3.2.1 states.

#### 4.2.2. `-w`, `--workspace` `<path>`

**4.2.2.1** `-w`, `--workspace` `<path>` MUST name the workspace of a `workspace` or `epic` scope,
sent as Section 3.9.12 of [HMZ] states of `--workspace`; where it is absent the workspace is chosen
as Section 3.2.2 states.

#### 4.2.3. `--epic` `<name>`

**4.2.3.1** `--epic <name>` MUST name the epic of an `epic` scope, by its name.

#### 4.2.4. `--nous` `<nous>`

**4.2.4.1** `--nous <nous>` MUST name the nous Ai-chan thinks with; where it is absent the
daemon gives the one the last conversation was started with.

#### 4.2.5. `--preset` `<preset>`

**4.2.5.1** `--preset <preset>` MUST be one of `read-only` and `danger-full-access`:
`read-only` reads and changes nothing, `danger-full-access` changes what her scope reaches. Where
it is absent the preset is `read-only`.

#### 4.2.6. `--wait`

**4.2.6.1** `--wait` MUST make `hmz ai new` wait for Ai-chan's answer and write it (Section
3.2.3).

#### 4.2.7. `--timeout` `<seconds>`

**4.2.7.1** `--timeout <seconds>` MUST be the seconds to wait for Ai-chan's answer before the
command ends as Section 3.7.2 states, a decimal number, 600 where it is absent.

#### 4.2.8. `--json`

**4.2.8.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.2.9. `--daemon` `<name>`

**4.2.9.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.2.10. `--no-color`

**4.2.10.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.2.11. `-h`, `--help`

**4.2.11.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.3. `hmz ai list`

#### 4.3.1. `--json`

**4.3.1.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.3.2. `--daemon` `<name>`

**4.3.2.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.3.3. `--no-color`

**4.3.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.3.4. `-h`, `--help`

**4.3.4.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.4. `hmz ai rename`

#### 4.4.1. `--json`

**4.4.1.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.4.2. `--daemon` `<name>`

**4.4.2.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.4.3. `--no-color`

**4.4.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.4.4. `-h`, `--help`

**4.4.4.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.5. `hmz ai forget`

#### 4.5.1. `-y`, `--yes`

**4.5.1.1** `-y`, `--yes` MUST make `hmz ai forget` delete without reading the conversation first
and without asking, as Section 3.9.11 of [HMZ] states.

#### 4.5.2. `--json`

**4.5.2.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.5.3. `--daemon` `<name>`

**4.5.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.5.4. `--no-color`

**4.5.4.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.5.5. `-h`, `--help`

**4.5.5.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.6. `hmz ai say`

#### 4.6.1. `--no-wait`

**4.6.1.1** `--no-wait` MUST make `hmz ai say` end once the line is taken, without waiting
for Ai-chan's answer (Section 3.5.2).

#### 4.6.2. `--timeout` `<seconds>`

**4.6.2.1** `--timeout <seconds>` MUST be the seconds to wait for Ai-chan's answer before the
command ends as Section 3.7.2 states, a decimal number, 600 where it is absent.

#### 4.6.3. `--json`

**4.6.3.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.6.4. `--daemon` `<name>`

**4.6.4.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.6.5. `--no-color`

**4.6.5.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.6.6. `-h`, `--help`

**4.6.6.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.7. `hmz ai wait`

#### 4.7.1. `--timeout` `<seconds>`

**4.7.1.1** `--timeout <seconds>` MUST be the seconds to wait for Ai-chan's answer before the
command ends as Section 3.7.2 states, a decimal number, 600 where it is absent.

#### 4.7.2. `--json`

**4.7.2.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.7.3. `--daemon` `<name>`

**4.7.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.7.4. `--no-color`

**4.7.4.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.7.5. `-h`, `--help`

**4.7.5.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.8. `hmz ai stop`

#### 4.8.1. `--json`

**4.8.1.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.8.2. `--daemon` `<name>`

**4.8.2.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.8.3. `--no-color`

**4.8.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.8.4. `-h`, `--help`

**4.8.4.1** As Section 3.9.3 of [HMZ] states of every declared command.

## 5. EXIT STATUS

| Status | Condition |
| --- | --- |
| 0 | The command did what it was asked. |
| 1 | The daemon refused the request, or the command itself refused. |
| 2 | The command line cannot be read. |
| 3 | The daemon cannot be reached, did not answer in time, or went away under the command. |
| 130 | The command was interrupted. |

**5.1** Every command of `hmz ai` MUST exit as Section 3.9.8 of [HMZ] states of every declared
command, with no status but those of the table. The refusals of Section 3 MUST each exit with status
1, and the end of Section 3.7.2 with status 3.

**5.2** `hmz ai forget` MUST exit with status 1 where the answer to its question is not yes, or
where nobody can be asked, as Section 3.9.8 of [HMZ] states.

## 6. ENVIRONMENT

None.

## 7. FILES

None.

## 8. STANDARD STREAMS

### 8.1. `hmz ai new`

**8.1.1** Without `--json`, `hmz ai new` MUST write the conversation's `id` and a line
feed to standard output before it waits for anything, and with `--wait` then what Ai-chan said, the
`text` of the question she waits on, and a line feed.

**8.1.2** Its JSON document MUST be `{"id", "workspace", "slot", "answer", "mode"}`, `answer` and
`mode` being `null` without `--wait`, with these fields:

| Field | Type | Help |
| --- | --- | --- |
| `id` | integer | `the conversation's number` |
| `workspace` | string | `the workspace of the conversation's host` |
| `slot` | string | `the slot of the conversation's host` |
| `answer` | string \| null | `` what Ai-chan said, with `--wait`; null without it `` |
| `mode` | string \| null | `` with `--wait`, `listen` when her turn is over, anything else when she asks a question mid-turn; null without `--wait` `` |

### 8.2. `hmz ai list`

**8.2.1** `hmz ai list` MUST write one line per Ai-chan conversation, in the daemon's
order: its `id`, `state`, `scope`, `preset`, `nous` and `title`, in columns.

**8.2.2** Its JSON document MUST be `{"conversations": [...]}`, each holding at least those six,
with these fields:

| Field | Type | Help |
| --- | --- | --- |
| `conversations` | list | `the conversations, newest first` |
| `conversations[].id` | integer | `the conversation's number` |
| `conversations[].title` | string | `its title` |
| `conversations[].scope` | string | `` what Ai-chan reaches in it: `daemon`, `workspace` or `epic` `` |
| `conversations[].workspace` | string | `the workspace of its host` |
| `conversations[].epic` | string | `the epic of an epic scope, else empty` |
| `conversations[].nous` | string | `the nous Ai-chan thinks with in it` |
| `conversations[].preset` | string | `` what she may do: `read-only` or `danger-full-access` `` |
| `conversations[].slot` | string | `the slot of the conversation's host` |
| `conversations[].state` | string | `` `running` while Ai-chan answers, `waiting` between turns, `folded` when no host holds it `` |
| `conversations[].created` | string | `when it was started, ISO 8601 in UTC` |
| `conversations[].latest` | string | `the start of what was last said in it` |
| `conversations[].updated` | string | `when that was said, ISO 8601 in UTC` |

### 8.3. `hmz ai rename`

**8.3.1** `hmz ai rename` MUST write `Renamed`.

**8.3.2** Its JSON document MUST be `{"id", "title"}`, `title` as it was given, with these fields:

| Field | Type | Help |
| --- | --- | --- |
| `id` | integer | `the conversation's number` |
| `title` | string | `the title given` |

### 8.4. `hmz ai forget`

**8.4.1** `hmz ai forget` MUST write `Deleted`. Its question goes to standard error (Section 3.9.11
of [HMZ]).

**8.4.2** Its JSON document MUST be `{"id"}`, with this field:

| Field | Type | Help |
| --- | --- | --- |
| `id` | integer | `the conversation's number` |

### 8.5. `hmz ai say`

**8.5.1** Unless `--no-wait` is given, `hmz ai say` MUST write the `text` of the
question Ai-chan then waits on and a line feed to standard output; with `--no-wait` it MUST write
nothing.

**8.5.2** Its JSON document MUST be `{"id", "answer", "mode"}`, `answer` that `text` and `mode`
that question's `mode`, both `null` with `--no-wait`, with these fields:

| Field | Type | Help |
| --- | --- | --- |
| `id` | integer | `the conversation's number` |
| `answer` | string \| null | `` what Ai-chan said, or null with `--no-wait` `` |
| `mode` | string \| null | `` `listen` when her turn is over, anything else when she asks a question mid-turn, or null with `--no-wait` `` |

### 8.6. `hmz ai wait`

**8.6.1** `hmz ai wait` MUST write the first question's `text` and a line feed to
standard output.

**8.6.2** Its JSON document MUST be `{"id", "answer", "mode"}`, with these fields:

| Field | Type | Help |
| --- | --- | --- |
| `id` | integer | `the conversation's number` |
| `answer` | string | `what Ai-chan said` |
| `mode` | string | `` `listen` when her turn is over, anything else when she asks a question mid-turn `` |

### 8.7. `hmz ai stop`

**8.7.1** `hmz ai stop` MUST write `Stopped`.

**8.7.2** Its JSON document MUST be `{"id"}`, with this field:

| Field | Type | Help |
| --- | --- | --- |
| `id` | integer | `the conversation's number` |

## 9. EXAMPLES

> Informative:

```text
# starts a conversation scoped to this daemon and prints Ai-chan's answer
hmz ai new "Which epics failed today?" --wait
# starts a conversation scoped to one epic of this folder, with the nous named
hmz ai new "Summarise this epic" --epic 20261117T100000.000Z-ab12cd --nous claude/claude-sonnet-4-5
# starts a conversation that may change the workspace ~/project and keeps its number in a shell variable
id=$(hmz ai new "Tidy the worktrees" -w ~/project --preset danger-full-access --json | jq .id)
# lists the conversations with Ai-chan
hmz ai list
# prints the numbers of the conversations Ai-chan is answering in
hmz ai list --json | jq '.conversations[] | select(.state == "running") | .id'
# gives conversation 3 a new title
hmz ai rename 3 "Failed epics, Tuesday"
# asks, then deletes conversation 3
hmz ai forget 3
# deletes conversation 3 without asking
hmz ai forget 3 --yes
# says the next line in conversation 3 and prints Ai-chan's answer
hmz ai say 3 "And yesterday?"
# says a line without waiting, then waits for the answer as JSON
hmz ai say 3 "Stop the oldest one" --no-wait && hmz ai wait 3 --json
# waits for Ai-chan's answer in conversation 3 and prints it
hmz ai wait 3
# waits at most a minute, and prints the answer as JSON
hmz ai wait 3 --timeout 60 --json
# stops what Ai-chan is doing in conversation 3
hmz ai stop 3
```

## 10. SEE ALSO

[hmz(1)](hmz.1.md), [hmz-nous(1)](hmz-nous.1.md), [hmz-notices(1)](hmz-notices.1.md)

## 11. REFERENCES

- **[HMZ]** "The Humanize Protocol: the program `hmz`", [`hmz.1.md`](hmz.1.md).
- **[DAEMON-AGENTS]** "The Humanize Protocol: Agents, Accounts, Chats and Ai-chan in the Daemon", [`../daemon/agents.md`](../daemon/agents.md).
