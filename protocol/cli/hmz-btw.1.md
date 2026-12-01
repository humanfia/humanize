# hmz-btw(1)

The Humanize Protocol: the command `hmz btw`. Normative; cited by the tag
[HMZ-BTW]. The conventions of every page of protocol/cli/ are those of Section 3.1 of [HMZ].

## 1. NAME

hmz-btw - ask side questions of a session of an epic or chat

## 2. SYNOPSIS

```text
hmz btw ask <question> [--to <session>] [--aside <name>] [-w <dir>] [--epic <name>] [--chat <name>]
hmz btw sessions [--epic <name>] [--chat <name>]
hmz btw list [-w <dir>] [--epic <name>] [--chat <name>]
hmz btw show <aside> [-w <dir>] [--epic <name>] [--chat <name>]
hmz btw leave [<aside>] [--all] [-w <dir>]
```

**2.1** Every form above also takes `--json`, `--daemon <name>`, `--no-color`, `-h` and `--help`
(Section 4).

**2.2** `hmz btw sessions` MUST be given exactly one of `--epic` and `--chat` (Section 3.3.1), and
`hmz btw leave` exactly one of `<aside>` and `--all` (Section 3.6.1).

## 3. DESCRIPTION

### 3.1. The group

**3.1.1** `hmz btw` MUST be a group of declared commands (Section 3.9.2 of [HMZ]) with the summary
`ask side questions of a session of an epic or chat`.

**3.1.2** `--epic` and `--chat` MUST name the epic or the chat `ask`, `list` and `show` are about;
a line giving both MUST be refused with status 1, `` Give `--epic` or `--chat`, not both. ``, and MUST
ask nothing of the daemon.

### 3.2. `hmz btw ask`

**3.2.1** `hmz btw ask <question>` MUST ask `<question>` as a side question (Section 18 of [DAEMON-AGENTS])
in the workspace of Section 4.2.3, of the session `--to` names, in the side conversation `--aside`
names. Where `--aside` is absent it MUST open a new side conversation, whose name the daemon gives.

**3.2.2** Where `--to` is absent and `--aside` names a side conversation `hmz btw list` lists, `hmz
btw ask` MUST ask the session that side conversation asks.

**3.2.3** Otherwise, where `--to` is absent, `hmz btw ask` with `--chat` MUST ask the last session
the chat opened, as `hmz btw sessions` names it, and MUST be refused with status 1, `This chat has
said nothing to ask about yet.`, where the chat opened none; without `--chat` it MUST be refused
with status 1, `Pick the conversation to ask first.`

### 3.3. `hmz btw sessions`

**3.3.1** `hmz btw sessions` MUST take exactly one of `--epic` and `--chat`: a line giving neither
MUST be refused with status 1, `` Name an epic with `--epic` or a chat with `--chat`. ``, and a line
giving both as Section 3.1.2 states; neither refusal asks anything of the daemon.

**3.3.2** `hmz btw sessions` MUST read the sessions of the epic or the chat named.

### 3.4. `hmz btw list`

**3.4.1** `hmz btw list` MUST read every side conversation open about the epic or the chat, in the
workspace of Section 4.4.1, in the daemon's order.

### 3.5. `hmz btw show`

**3.5.1** `hmz btw show <aside>` MUST read the side conversation named `<aside>` among those `hmz
btw list` lists. A name of no side conversation listed MUST be refused with status 1, `There is no
side conversation <aside>.`

### 3.6. `hmz btw leave`

**3.6.1** `hmz btw leave <aside>` MUST close that side conversation, and `hmz btw leave --all`
every side conversation of the workspace of Section 4.6.2; a line giving both or neither MUST be
refused with status 1, `` Name one side conversation or give `--all`. ``, and MUST ask nothing of the
daemon.

## 4. OPTIONS

### 4.1. `hmz btw`

#### 4.1.1. `-h`, `--help`

**4.1.1.1** As Section 3.9.2 of [HMZ] states of every group of declared commands.

### 4.2. `hmz btw ask`

#### 4.2.1. `--to` `<session>`

**4.2.1.1** `--to <session>` MUST name the session asked, written `<agent>/<n>` as `hmz btw
sessions` writes it (Section 8.2.1); where it is absent the session is chosen as Section 3.2.2 and
Section 3.2.3 state.

#### 4.2.2. `--aside` `<name>`

**4.2.2.1** `--aside <name>` MUST name the side conversation the question is asked in; where
it is absent a new one is opened (Section 3.2.1).

#### 4.2.3. `-w`, `--workspace` `<dir>`

**4.2.3.1** `-w`, `--workspace` `<dir>` MUST name a workspace of the daemon's machine, sent as
Section 3.9.12 of [HMZ] states of `--workspace`, the current directory where the option is absent.

#### 4.2.4. `--epic` `<name>`

**4.2.4.1** `--epic <name>` MUST name the epic the side questions are about, by its name; where neither
`--epic` nor `--chat` is given, the daemon takes the epic in view in the workspace.

#### 4.2.5. `--chat` `<name>`

**4.2.5.1** `--chat <name>` MUST name the chat the side questions are about, by its name, in place of
`--epic` (Section 3.1.2).

#### 4.2.6. `--json`

**4.2.6.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.2.7. `--daemon` `<name>`

**4.2.7.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.2.8. `--no-color`

**4.2.8.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.2.9. `-h`, `--help`

**4.2.9.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.3. `hmz btw sessions`

#### 4.3.1. `--epic` `<name>`

**4.3.1.1** `--epic <name>` MUST name the epic whose sessions are read, by its name.

#### 4.3.2. `--chat` `<name>`

**4.3.2.1** `--chat <name>` MUST name the chat whose sessions are read, by its name.

#### 4.3.3. `--json`

**4.3.3.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.3.4. `--daemon` `<name>`

**4.3.4.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.3.5. `--no-color`

**4.3.5.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.3.6. `-h`, `--help`

**4.3.6.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.4. `hmz btw list`

#### 4.4.1. `-w`, `--workspace` `<dir>`

**4.4.1.1** `-w`, `--workspace` `<dir>` MUST name a workspace of the daemon's machine, sent as
Section 3.9.12 of [HMZ] states of `--workspace`, the current directory where the option is absent.

#### 4.4.2. `--epic` `<name>`

**4.4.2.1** `--epic <name>` MUST name the epic the side questions are about, by its name; where neither
`--epic` nor `--chat` is given, the daemon takes the epic in view in the workspace.

#### 4.4.3. `--chat` `<name>`

**4.4.3.1** `--chat <name>` MUST name the chat the side questions are about, by its name, in place of
`--epic` (Section 3.1.2).

#### 4.4.4. `--json`

**4.4.4.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.4.5. `--daemon` `<name>`

**4.4.5.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.4.6. `--no-color`

**4.4.6.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.4.7. `-h`, `--help`

**4.4.7.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.5. `hmz btw show`

#### 4.5.1. `-w`, `--workspace` `<dir>`

**4.5.1.1** `-w`, `--workspace` `<dir>` MUST name a workspace of the daemon's machine, sent as
Section 3.9.12 of [HMZ] states of `--workspace`, the current directory where the option is absent.

#### 4.5.2. `--epic` `<name>`

**4.5.2.1** `--epic <name>` MUST name the epic the side questions are about, by its name; where neither
`--epic` nor `--chat` is given, the daemon takes the epic in view in the workspace.

#### 4.5.3. `--chat` `<name>`

**4.5.3.1** `--chat <name>` MUST name the chat the side questions are about, by its name, in place of
`--epic` (Section 3.1.2).

#### 4.5.4. `--json`

**4.5.4.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.5.5. `--daemon` `<name>`

**4.5.5.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.5.6. `--no-color`

**4.5.6.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.5.7. `-h`, `--help`

**4.5.7.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.6. `hmz btw leave`

#### 4.6.1. `--all`

**4.6.1.1** `--all` MUST close every side conversation of the workspace, and MUST NOT be given
with `<aside>` (Section 3.6.1).

#### 4.6.2. `-w`, `--workspace` `<dir>`

**4.6.2.1** `-w`, `--workspace` `<dir>` MUST name a workspace of the daemon's machine, sent as
Section 3.9.12 of [HMZ] states of `--workspace`, the current directory where the option is absent.

#### 4.6.3. `--json`

**4.6.3.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.6.4. `--daemon` `<name>`

**4.6.4.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.6.5. `--no-color`

**4.6.5.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.6.6. `-h`, `--help`

**4.6.6.1** As Section 3.9.3 of [HMZ] states of every declared command.

## 5. EXIT STATUS

| Status | Condition |
| --- | --- |
| 0 | The command did what it was asked. |
| 1 | The daemon refused the request, or the command itself refused. |
| 2 | The command line cannot be read. |
| 3 | The daemon cannot be reached, did not answer in time, or went away under the command. |
| 130 | The command was interrupted. |

**5.1** Every command of `hmz btw` MUST exit as Section 3.9.8 of [HMZ] states of every declared
command, with no status but those of the table. The refusals of Section 3 MUST each exit with status
1.

## 6. ENVIRONMENT

None.

## 7. FILES

None.

## 8. STANDARD STREAMS

### 8.1. `hmz btw ask`

**8.1.1** `hmz btw ask` MUST write the answer and a line feed to standard output.

**8.1.2** Where `--aside` is absent and `--json` is absent, `hmz btw ask` MUST then write `` Side
conversation <name>: pass `--aside <name>` to ask the next question in it. `` to standard error,
`<name>` being the name of the side conversation it opened.

**8.1.3** Its JSON document MUST be `{"aside", "to", "question", "answer"}`, with these fields:

| Field | Type | Help |
| --- | --- | --- |
| `aside` | string | `the name of the side conversation it was asked in` |
| `to` | string | `` the session that was asked, as `<agent>/<n>` `` |
| `question` | string | `the question that was asked` |
| `answer` | string | `the answer the session's copy gave` |

### 8.2. `hmz btw sessions`

**8.2.1** `hmz btw sessions` MUST write one line per session, oldest first:
`<agent>/<n>`, `<agent>` the name of the session's agent and `<n>` counting that agent's sessions
from 1 in the order the daemon answers them, and its harness, in columns.

**8.2.2** Its JSON document MUST be `{"sessions": [{"session", "agent", "harness"}]}`, with these
fields:

| Field | Type | Help |
| --- | --- | --- |
| `sessions` | list | `the sessions, oldest first` |
| `sessions[].session` | string | `` the session as `--to` takes it, `<agent>/<n>` `` |
| `sessions[].agent` | string | `the name of the agent whose session it is` |
| `sessions[].harness` | string | `the harness that ran the session` |

### 8.3. `hmz btw list`

**8.3.1** `hmz btw list` MUST write one line per side conversation, in the daemon's
order: its name, the session it asks, the count of questions it has answered and the question it is
answering, in columns.

**8.3.2** Its JSON document MUST be `{"asides": [{"aside", "to", "question", "said": [{"question",
"answer"}]}]}`, with these fields:

| Field | Type | Help |
| --- | --- | --- |
| `asides` | list | `the side conversations open, in the order opened` |
| `asides[].aside` | string | `the name of the side conversation` |
| `asides[].to` | string | `the session it asks` |
| `asides[].question` | string | `the question it is answering now, empty when it is answering none` |
| `asides[].said` | list | `` the questions it has answered, oldest first, each with `question` and `answer` `` |

### 8.4. `hmz btw show`

**8.4.1** `hmz btw show` MUST write, for each question the side conversation
answered, oldest first, `> ` and the question on one line and its answer after it, an empty line
between two.

**8.4.2** Its JSON document MUST be that side conversation's entry of Section 8.3.2, with these
fields:

| Field | Type | Help |
| --- | --- | --- |
| `aside` | string | `the name of the side conversation` |
| `to` | string | `the session it asks` |
| `question` | string | `the question it is answering now, empty when it is answering none` |
| `said` | list | `the questions answered in it, oldest first` |
| `said[].question` | string | `one question that was asked` |
| `said[].answer` | string | `the answer to that question` |

### 8.5. `hmz btw leave`

**8.5.1** `hmz btw leave` MUST write `Closed.`

**8.5.2** Its JSON document MUST be `{"aside": <name>}`, `null` for `--all`, with this field:

| Field | Type | Help |
| --- | --- | --- |
| `aside` | string \| null | `the name of the side conversation closed, or null when every one was closed` |

## 9. EXAMPLES

> Informative:

```text
# asks session Ada/1 of the epic in view in this folder a side question
hmz btw ask "What are you changing right now?" --to Ada/1
# asks the newest session of that chat a side question
hmz btw ask "Why did the tests fail?" --chat 20261117T100000-ab12cd
# asks the next question in the side conversation named 3f9c2a1b
hmz btw ask "And after that?" --to Ada/1 --aside 3f9c2a1b
# lists the sessions of that epic, oldest first
hmz btw sessions --epic 20261117T100000.000Z-ab12cd
# prints the newest session of that chat
hmz btw sessions --chat 20261117T100000-ab12cd --json | jq -r '.sessions[-1].session'
# lists the side conversations open about the epic in view in this folder
hmz btw list
# lists the side conversations open about that chat, as JSON
hmz btw list --chat 20261117T100000-ab12cd --json
# prints every side question asked in side conversation 3f9c2a1b and its answer
hmz btw show 3f9c2a1b
# prints the latest answer of side conversation 3f9c2a1b
hmz btw show 3f9c2a1b --json | jq -r '.said[-1].answer'
# closes the side conversation named 3f9c2a1b
hmz btw leave 3f9c2a1b
# closes every side conversation of the workspace ~/project
hmz btw leave --all -w ~/project
```

## 10. SEE ALSO

[hmz(1)](hmz.1.md), [hmz-chat(1)](hmz-chat.1.md), [hmz-epic(1)](hmz-epic.1.md)

## 11. REFERENCES

- **[HMZ]** "The Humanize Protocol: the program `hmz`", [`hmz.1.md`](hmz.1.md).
- **[DAEMON-AGENTS]** "The Humanize Protocol: Agents, Accounts, Chats and Ai-chan in the Daemon", [`../daemon/agents.md`](../daemon/agents.md).
