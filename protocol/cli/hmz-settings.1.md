# hmz-settings(1)

The Humanize Protocol: the command `hmz settings`. Normative; cited by the tag
[HMZ-SETTINGS]. The conventions of every page of protocol/cli/ are those of Section 3.1 of [HMZ].

## 1. NAME

hmz-settings - read and write the settings this daemon keeps

## 2. SYNOPSIS

```text
hmz settings get [<key>] [-w <path>]
hmz settings set details on|true|off|false
hmz settings set reports on|true|off|false
hmz settings set harness_sessions on|true|off|false
hmz settings set chat <agent> [-w <path>]
hmz settings set prefer native|flow
hmz settings set listen [<spec>]...
hmz settings set ice_servers [<server>]...
hmz settings set backup <value>
hmz settings set backup.target <name> [--url <url>] [--branch <branch>] [--policy <policy>]...
                               [--every <n>] [--default] [--no-default] [--remove]
hmz settings set backup.defaults [<name>]...
hmz settings forget -w <path>
```

**2.1** Every form above also takes `--json`, `--daemon <name>`, `--no-color`, `-h` and `--help`
(Section 4); the forms of `set` and `forget` take `--daemon <name>` more than once.

## 3. DESCRIPTION

### 3.1. The group

**3.1.1** `hmz settings` MUST be a group of declared commands (Section 3.9.2 of [HMZ]) with the
summary `read and write the settings this daemon keeps`.

**3.1.2** `hmz settings set` MUST be a group of declared commands under `hmz settings`, with one
command for each setting it writes.

**3.1.3** A command of this page that finds, after its line was parsed, that the line cannot be read
MUST end as the usage error that Section 3.9.9 of [HMZ] states, and MUST NOT have written anything
to the daemon.

**3.1.4** Every command of `hmz settings set`, and `hmz settings forget`, MUST be a command that
writes to more than one daemon (Section 3.9.14 of [HMZ]), `backup.target` and `backup.defaults`
reading each daemon's own `backup` setting (3.3.7). `hmz settings get` MUST take `--daemon` once.

### 3.2. `hmz settings get`

**3.2.1** `hmz settings get` MUST read the settings ([DAEMON-SETTINGS]), of the workspace where `-w` is
given.

**3.2.2** `hmz settings get <key>` MUST read the one setting `<key>`. A `<key>` that is none of the
names of Section 3.2.3 MUST be a usage error (3.1.3), and the settings MUST NOT be read.

**3.2.3** The settings `hmz settings get` reads are, in this order: `workspace`, `flow`, `flows`,
`chat`, `prefer`, `ai_chan`, `details`, `harness_sessions`, `reports`, `backup`, `listen` and
`ice_servers`.

### 3.3. `hmz settings set`

**3.3.1** Each command of `hmz settings set` MUST set the one setting this section names for it
([DAEMON-SETTINGS]).

**3.3.2** `details`, `reports` and `harness_sessions` MUST take `on` or `true` for `true` and `off`
or `false` for `false`, and MUST set it as the setting of the same name.

**3.3.3** `chat <agent>` MUST set `chat` to `<agent>`, for the workspace of `-w`. `prefer` MUST
take `native` or `flow` and set `prefer` to it.

**3.3.4** `listen` MUST set `listen` to a list of its arguments, each a listener spec,
`tcp://<addr>:<port>` or `p2p` (Section 16.3 of [CONCEPTS]); given one argument that begins with
`[`, it MUST set it to that argument read as a JSON list; given the one argument `-`, the JSON list
read from standard input; given none, an empty list. JSON read so that is not a list MUST be a usage
error (3.1.3), here and in 3.3.5.

**3.3.5** `ice_servers` MUST set `ice_servers`, the STUN and TURN servers a `p2p` listener uses
beside the daemon's own STUN servers, to a list of its arguments: one that begins with `{`
read as a JSON object, any other as `{"urls": <argument>}`; given none, an empty list. Given one
argument that begins with `[` it MUST set it to that argument read as a JSON list, and given the
one argument `-` to the JSON list read from standard input. A server that is neither text nor a
JSON object MUST be a usage error (3.1.3). A server whose `credential` is text MUST be taken from
standard input alone: given one on the command line, the command MUST refuse it as a usage error
(3.1.3).

**3.3.6** `backup <value>` MUST set `backup` to `<value>`, read as JSON; `-` MUST read the JSON
from standard input.

**3.3.7** `backup.target <name>` and `backup.defaults` MUST read the daemon's `backup` setting and
then set it to one that holds every target read, each as it was read, changed only as 3.3.8 and
3.3.9 state.

**3.3.8** `backup.target <name>` MUST change the target of that name where there is one, and
otherwise MUST add a target of that name with the branch `main`, no policy and `every` 30, changed
as Section 4.12 states of its options. `--remove` MUST remove the target, and its name from
`defaults`, instead, and where there is no target of that name MUST be a usage error (3.1.3).

**3.3.9** `backup.defaults` MUST set `defaults` to its arguments, in order, and to an empty list
given none.

**3.3.10** A value that is to be read as JSON and is not JSON MUST be a usage error (3.1.3).

**3.3.11** A command of protocol/cli/ MUST NOT add or remove a harness under `clis`, and
`hmz settings set` MUST NOT set `clis`. A command speaking the Agent Client Protocol that is added
there (Section 14 of [DAEMON-AGENTS]) MUST be named on the command line of every command that
takes a harness as a built-in harness is, by the name of the program it runs (Section 3.4 of
[HMZ-EXEC]).

### 3.4. `hmz settings forget`

**3.4.1** `hmz settings forget -w <path>` MUST forget the settings kept for that workspace (Section
6 of [DAEMON-SETTINGS]).

## 4. OPTIONS

### 4.1. `hmz settings`

#### 4.1.1. `-h`, `--help`

**4.1.1.1** As Section 3.9.2 of [HMZ] states of every group of declared commands.

### 4.2. `hmz settings get`

#### 4.2.1. `-w`, `--workspace` `<path>`

**4.2.1.1** `-w <path>` MUST name a workspace of the daemon's machine, sent as Section 3.9.12 of
[HMZ] states of `-w`. Where `-w` is absent the command MUST be about the daemon's settings, of no
workspace, and `workspace` MUST then be the home folder.

#### 4.2.2. `--json`

**4.2.2.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.2.3. `--daemon` `<name>`

**4.2.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.2.4. `--no-color`

**4.2.4.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.2.5. `-h`, `--help`

**4.2.5.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.3. `hmz settings set`

#### 4.3.1. `-h`, `--help`

**4.3.1.1** As Section 3.9.2 of [HMZ] states of every group of declared commands.

### 4.4. `hmz settings set details`

#### 4.4.1. `--json`

**4.4.1.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.4.2. `--daemon` `<name>`

**4.4.2.1** As Section 3.9.14 of [HMZ] states of a command that writes to more than one daemon.

#### 4.4.3. `--no-color`

**4.4.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.4.4. `-h`, `--help`

**4.4.4.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.5. `hmz settings set reports`

#### 4.5.1. `--json`

**4.5.1.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.5.2. `--daemon` `<name>`

**4.5.2.1** As Section 3.9.14 of [HMZ] states of a command that writes to more than one daemon.

#### 4.5.3. `--no-color`

**4.5.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.5.4. `-h`, `--help`

**4.5.4.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.6. `hmz settings set harness_sessions`

#### 4.6.1. `--json`

**4.6.1.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.6.2. `--daemon` `<name>`

**4.6.2.1** As Section 3.9.14 of [HMZ] states of a command that writes to more than one daemon.

#### 4.6.3. `--no-color`

**4.6.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.6.4. `-h`, `--help`

**4.6.4.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.7. `hmz settings set chat`

#### 4.7.1. `-w`, `--workspace` `<path>`

**4.7.1.1** `-w <path>` MUST name the workspace whose `chat` is set, as Section 4.2.1.1 states.

#### 4.7.2. `--json`

**4.7.2.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.7.3. `--daemon` `<name>`

**4.7.3.1** As Section 3.9.14 of [HMZ] states of a command that writes to more than one daemon.

#### 4.7.4. `--no-color`

**4.7.4.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.7.5. `-h`, `--help`

**4.7.5.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.8. `hmz settings set prefer`

#### 4.8.1. `--json`

**4.8.1.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.8.2. `--daemon` `<name>`

**4.8.2.1** As Section 3.9.14 of [HMZ] states of a command that writes to more than one daemon.

#### 4.8.3. `--no-color`

**4.8.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.8.4. `-h`, `--help`

**4.8.4.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.9. `hmz settings set listen`

#### 4.9.1. `--json`

**4.9.1.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.9.2. `--daemon` `<name>`

**4.9.2.1** As Section 3.9.14 of [HMZ] states of a command that writes to more than one daemon.

#### 4.9.3. `--no-color`

**4.9.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.9.4. `-h`, `--help`

**4.9.4.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.10. `hmz settings set ice_servers`

#### 4.10.1. `--json`

**4.10.1.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.10.2. `--daemon` `<name>`

**4.10.2.1** As Section 3.9.14 of [HMZ] states of a command that writes to more than one daemon.

#### 4.10.3. `--no-color`

**4.10.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.10.4. `-h`, `--help`

**4.10.4.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.11. `hmz settings set backup`

#### 4.11.1. `--json`

**4.11.1.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.11.2. `--daemon` `<name>`

**4.11.2.1** As Section 3.9.14 of [HMZ] states of a command that writes to more than one daemon.

#### 4.11.3. `--no-color`

**4.11.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.11.4. `-h`, `--help`

**4.11.4.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.12. `hmz settings set backup.target`

#### 4.12.1. `--url` `<url>`

**4.12.1.1** `--url <url>` MUST set the target's `url`.

#### 4.12.2. `--branch` `<branch>`

**4.12.2.1** `--branch <branch>` MUST set the target's `branch`.

#### 4.12.3. `--policy` `<policy>`

**4.12.3.1** `--policy <policy>` MUST be one of `session`, `interval`, `end` and `manual`, and
MAY be given more than once. Given at all, it MUST set `policies` to those of `session`,
`interval` and `end` that were given, in that order, `manual` standing for none.

#### 4.12.4. `--every` `<n>`

**4.12.4.1** `--every <n>` MUST set the target's `every` to the integer `<n>`; a `<n>` that is not
an integer MUST be a usage error.

#### 4.12.5. `--default`

**4.12.5.1** `--default` MUST add the name to `defaults` where it is not there.

#### 4.12.6. `--no-default`

**4.12.6.1** `--no-default` MUST remove the name from `defaults`, `--default` notwithstanding.
Without `--default` and `--no-default`, `defaults` MUST be kept as it was read.

#### 4.12.7. `--remove`

**4.12.7.1** `--remove` MUST remove the target as Section 3.3.8 states, every other option of the
line left unread.

#### 4.12.8. `--json`

**4.12.8.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.12.9. `--daemon` `<name>`

**4.12.9.1** As Section 3.9.14 of [HMZ] states of a command that writes to more than one daemon.

#### 4.12.10. `--no-color`

**4.12.10.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.12.11. `-h`, `--help`

**4.12.11.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.13. `hmz settings set backup.defaults`

#### 4.13.1. `--json`

**4.13.1.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.13.2. `--daemon` `<name>`

**4.13.2.1** As Section 3.9.14 of [HMZ] states of a command that writes to more than one daemon.

#### 4.13.3. `--no-color`

**4.13.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.13.4. `-h`, `--help`

**4.13.4.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.14. `hmz settings forget`

#### 4.14.1. `-w`, `--workspace` `<path>`

**4.14.1.1** `-w <path>` MUST be given, and MUST name the workspace whose settings are forgotten,
sent as Section 3.9.12 of [HMZ] states of `-w`.

#### 4.14.2. `--json`

**4.14.2.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.14.3. `--daemon` `<name>`

**4.14.3.1** As Section 3.9.14 of [HMZ] states of a command that writes to more than one daemon.

#### 4.14.4. `--no-color`

**4.14.4.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.14.5. `-h`, `--help`

**4.14.5.1** As Section 3.9.3 of [HMZ] states of every declared command.

## 5. EXIT STATUS

| Status | Condition |
| --- | --- |
| 0 | The command did what it was asked. |
| 1 | The daemon refused the request. |
| 2 | The command line cannot be read. |
| 3 | The daemon cannot be reached, did not answer in time, or went away under the command. |
| 130 | The command was interrupted. |

**5.1** Every command of `hmz settings` MUST exit as Section 3.9.8 of [HMZ] states of every declared
command, with no status but those of the table; one that writes to more than one daemon (3.1.4), given
`--daemon` more than once, MUST exit as Section 3.9.14 of [HMZ] states.

## 6. ENVIRONMENT

None.

## 7. FILES

None.

## 8. STANDARD STREAMS

### 8.1. `hmz settings get`

**8.1.1** Without `<key>`, `hmz settings get` MUST write one line for each setting of Section
3.2.3, in that order: its name and its value in columns, a value that is text as it is and any
other as JSON.

**8.1.2** With `<key>`, it MUST write the value of that one setting alone, in the same form.

**8.1.3** Without `<key>`, its JSON document MUST be every setting read; with `<key>`, it MUST be
`{<key>: <value>}`.

**8.1.4** The fields of every setting are these:

| Field | Type | Help |
| --- | --- | --- |
| `workspace` | string | `the workspace these settings are of, the home folder where none was named` |
| `flow` | string | `the flow the workspace was last set up to run, or empty` |
| `flows` | list | `names of the flows set up in the workspace` |
| `chat` | string | `` the chat agent remembered for the workspace, as `-a` spells one, or empty `` |
| `prefer` | string | `` what `$NAME` in a chat means where it names both a native skill and a flow: `native` or `flow` `` |
| `ai_chan` | string | `the nous the last Ai-chan conversation was made with, or empty` |
| `details` | boolean | `whether tool calls and thinking are shown` |
| `harness_sessions` | boolean | `whether harness sessions are listed in the sidebar` |
| `reports` | boolean \| null | `whether Humanize reports its own failures, or null if never answered` |
| `backup` | object | `the backup targets and the defaults` |
| `backup.targets` | list | `the git repositories epics are backed up to` |
| `backup.targets[].name` | string | `name of the backup target` |
| `backup.targets[].url` | string | `URL of the repository, with its credentials removed` |
| `backup.targets[].branch` | string | `the branch pushed to` |
| `backup.targets[].policies` | list | `` when it is backed up to unasked: any of `session`, `interval`, `end`; empty means by hand only `` |
| `backup.targets[].every` | integer | `` minutes between backups under the `interval` policy `` |
| `backup.defaults` | list | `names of the targets a new epic is backed up to` |
| `listen` | list | `the listener specs the daemon opens` |
| `ice_servers` | list | `the STUN and TURN servers` |
| `ice_servers[].urls` | string \| list | `URL or URLs of the server` |
| `ice_servers[].username` | string | `username of a TURN server, where it has one` |
| `ice_servers[].credential` | boolean | `` `true` where a credential is kept; its value is never printed `` |

### 8.2. `hmz settings set details`

**8.2.1** `hmz settings set details` MUST write `Saved.`.

**8.2.2** Its JSON document MUST be every setting as it then is, with the fields of Section 8.1.4.

### 8.3. `hmz settings set reports`

**8.3.1** `hmz settings set reports` MUST write `Saved.`.

**8.3.2** Its JSON document MUST be every setting as it then is, with the fields of Section 8.1.4.

### 8.4. `hmz settings set harness_sessions`

**8.4.1** `hmz settings set harness_sessions` MUST write `Saved.`.

**8.4.2** Its JSON document MUST be every setting as it then is, with the fields of Section 8.1.4.

### 8.5. `hmz settings set chat`

**8.5.1** `hmz settings set chat` MUST write `Saved.`.

**8.5.2** Its JSON document MUST be every setting as it then is, with the fields of Section 8.1.4.

### 8.6. `hmz settings set prefer`

**8.6.1** `hmz settings set prefer` MUST write `Saved.`.

**8.6.2** Its JSON document MUST be every setting as it then is, with the fields of Section 8.1.4.

### 8.7. `hmz settings set listen`

**8.7.1** `hmz settings set listen` MUST write `Saved.`.

**8.7.2** Its JSON document MUST be every setting as it then is, with the fields of Section 8.1.4.

### 8.8. `hmz settings set ice_servers`

**8.8.1** `hmz settings set ice_servers` MUST write `Saved.`.

**8.8.2** Its JSON document MUST be every setting as it then is, with the fields of Section 8.1.4.

### 8.9. `hmz settings set backup`

**8.9.1** `hmz settings set backup` MUST write `Saved.`.

**8.9.2** Its JSON document MUST be every setting as it then is, with the fields of Section 8.1.4.

### 8.10. `hmz settings set backup.target`

**8.10.1** `hmz settings set backup.target` MUST write `Saved.`.

**8.10.2** Its JSON document MUST be every setting as it then is, with the fields of Section 8.1.4.

### 8.11. `hmz settings set backup.defaults`

**8.11.1** `hmz settings set backup.defaults` MUST write `Saved.`.

**8.11.2** Its JSON document MUST be every setting as it then is, with the fields of Section 8.1.4.

### 8.12. `hmz settings forget`

**8.12.1** `hmz settings forget` MUST write `Forgotten.` where there were settings kept for the
workspace and `Nothing to forget.` otherwise.

**8.12.2** Its JSON document MUST hold `forgot`, true where there were any, beside the fields of
Section 8.1.4:

| Field | Type | Help |
| --- | --- | --- |
| `forgot` | boolean | `whether there was anything to forget` |

## 9. EXAMPLES

> Informative:

```text
# print every setting of this machine and of the home folder
hmz settings get
# print the chat agent remembered for the workspace `~/project`
hmz settings get chat -w ~/project
# print the names of the backup targets with jq
hmz settings get backup --json | jq -r '.backup.targets[].name'
# show tool calls and thinking
hmz settings set details on
# stop Humanize reporting its own failures
hmz settings set reports off
# list harness sessions after the chats of a folder
hmz settings set harness_sessions on
# make new chats in the home folder start with that agent
hmz settings set chat claude/claude-opus-4-1
# set the chat agent of the workspace `~/project`, with an account and an effort
hmz settings set chat codex@work/gpt-6-sol:high -w ~/project
# make `$NAME` in a chat run the flow where a skill has the same name
hmz settings set prefer flow
# listen on a TCP port and peer to peer
hmz settings set listen tcp://0.0.0.0:7000 p2p
# close every listener
hmz settings set listen
# use one more STUN server for p2p
hmz settings set ice_servers stun:stun.example.org:3478
# read the servers, credentials included, from a JSON file
hmz settings set ice_servers - < servers.json
# remove every backup target
hmz settings set backup '{"targets": [], "defaults": []}'
# write the backup targets from a JSON file
hmz settings set backup - < backup.json
# add the target `lab`, backed up to on session close and on epic end, as a default
hmz settings set backup.target lab --url git@github.com:you/epics.git --policy session --policy end --default
# back `lab` up every 30 minutes instead
hmz settings set backup.target lab --policy interval --every 30
# remove the target `lab`
hmz settings set backup.target lab --remove
# back new epics up to the target `lab`
hmz settings set backup.defaults lab
# back new epics up to no target by default
hmz settings set backup.defaults
# forget how the flows of `~/project` were set up
hmz settings forget -w ~/project
```

## 10. SEE ALSO

[hmz(1)](hmz.1.md), [hmz-workspaces(1)](hmz-workspaces.1.md), [hmz-flows(1)](hmz-flows.1.md)

## 11. REFERENCES

- **[HMZ]** "The Humanize Protocol: the program `hmz`", [`hmz.1.md`](hmz.1.md).
- **[HMZ-EXEC]** "The Humanize Protocol: the command `hmz exec`", [`hmz-exec.1.md`](hmz-exec.1.md).
- **[CONCEPTS]** "The Humanize Protocol: Concepts", [`../concepts.md`](../concepts.md).
- **[DAEMON-AGENTS]** "The Humanize Protocol: Agents, Accounts, Chats and Ai-chan in the Daemon", [`../daemon/agents.md`](../daemon/agents.md).
- **[DAEMON-SETTINGS]** "The Humanize Protocol: Daemon Settings", [`../daemon/settings.md`](../daemon/settings.md).
