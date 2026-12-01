# hmz-accounts(1)

The Humanize Protocol: the command `hmz accounts`. Normative; cited by the tag
[HMZ-ACCOUNTS]. The conventions of every page of protocol/cli/ are those of Section 3.1 of [HMZ].

## 1. NAME

hmz-accounts - list, add and remove the accounts agents run as

## 2. SYNOPSIS

```text
hmz accounts list
hmz accounts ways [<cli>]
hmz accounts add <cli> <name> --way <way> [--set <name=value>]... [--env <name[=var]>]...
                 [--stdin <name>]
hmz accounts correct <cli> <name> [--set <name=value>]... [--env <name[=var]>]...
                     [--stdin <name>]
hmz accounts remove <cli> <name>
hmz accounts models <cli> [<name>]
hmz accounts copy <cli> <name> <into>
```

**2.1** Every form above also takes `--json`, `--daemon <name>`, `--no-color`, `-h` and `--help`
(Section 4).

## 3. DESCRIPTION

### 3.1. The group

**3.1.1** `hmz accounts` MUST be a group of declared commands (Section 3.9.2 of [HMZ]) with the
summary `list, add and remove the accounts agents run as`. An account is that of Section 16 of
[DAEMON-AGENTS].

**3.1.2** A command of this page that finds, after its line was parsed, that the line cannot be read
MUST end as the usage error that Section 3.9.9 of [HMZ] states, and MUST NOT have written anything
to the daemon.

**3.1.3** A command of `hmz accounts` MUST NOT write the value of any answer it was given, to any
stream, in any case (Section 3.7.1 of [HMZ]).

### 3.2. `hmz accounts list` and `hmz accounts ways`

**3.2.1** `hmz accounts list` MUST read every account of the daemon, in the daemon's order.

**3.2.2** `hmz accounts ways` MUST read every way of signing in of each harness. `<cli>` MUST
restrict both the lines and the document to that harness.

### 3.3. Answers

**3.3.1** `hmz accounts add` and `hmz accounts correct` MUST take answers in the three ways of
Section 4.4 and Section 4.5, and in no other.

**3.3.2** Before it makes or corrects an account, the command MUST read the ways of signing in and
MUST refuse as a usage error (3.1.2) a `--set` naming a variable whose `secret` is true in the way
the account is made by (`--way` for `add`, the account's own `way` for `correct`). Where `correct`
finds the account but not its way, every variable the account sets MUST be taken for secret.

**3.3.3** A `--set` that is not `<name>=<value>` with a `<name>` that is not empty, an `--env`
naming an environment variable that is not set, and an answer of `--env` or `--stdin` that is
empty MUST be usage errors (3.1.2), and what is written of the first MUST NOT repeat the argument.

### 3.4. Making, correcting, removing and copying

**3.4.1** `hmz accounts add <cli> <name> --way <way>` MUST make the account with the answers.

**3.4.2** `hmz accounts correct <cli> <name>` MUST correct the account with the answers.

**3.4.3** `hmz accounts remove <cli> <name>` MUST remove the account.

**3.4.4** `hmz accounts copy <cli> <name> <into>` MUST copy the account into the harness `<into>`.

**3.4.5** A command of `hmz accounts` MUST NOT run any program: a way whose `terminal` is true (Section
8.2) is one that runs the harness's own login command on the user's terminal, with the account's
credential files in place of the harness's own (Section 3.4.5 of [HMZ-ACCOUNTS]), and no command
of `hmz accounts` runs that command.

### 3.5. `hmz accounts models`

**3.5.1** `hmz accounts models <cli> [<name>]` MUST ask the account, `<name>` absent being `""`,
which models it runs. Where no name was given and no such account is found, the models MUST be
those of the concrete nous ([HMZ-NOUS]) that begin `<cli>/`, less that prefix.

## 4. OPTIONS

### 4.1. `hmz accounts`

#### 4.1.1. `-h`, `--help`

**4.1.1.1** As Section 3.9.2 of [HMZ] states of every group of declared commands.

### 4.2. `hmz accounts list`

#### 4.2.1. `--json`

**4.2.1.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.2.2. `--daemon` `<name>`

**4.2.2.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.2.3. `--no-color`

**4.2.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.2.4. `-h`, `--help`

**4.2.4.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.3. `hmz accounts ways`

#### 4.3.1. `--json`

**4.3.1.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.3.2. `--daemon` `<name>`

**4.3.2.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.3.3. `--no-color`

**4.3.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.3.4. `-h`, `--help`

**4.3.4.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.4. `hmz accounts add`

#### 4.4.1. `--way` `<way>`

**4.4.1.1** `--way <way>` MUST be given, and MUST name the way of signing in the account is made
by, as `hmz accounts ways` names it.

#### 4.4.2. `--set` `<name=value>`

**4.4.2.1** `--set <name>=<value>` MUST give the answer `<value>` for the variable `<name>`, on
the command line, and MAY be given more than once.

#### 4.4.3. `--env` `<name[=var]>`

**4.4.3.1** `--env <name>` MUST give, as the answer for `<name>`, the value of the environment
variable `<name>` of the command's own process, or of `<var>` where written `<name>=<var>`, and MAY
be given more than once.

#### 4.4.4. `--stdin` `<name>`

**4.4.4.1** `--stdin <name>` MUST give, as the answer for `<name>`, everything read from
standard input less the line feeds and carriage returns it ends with.

#### 4.4.5. `--json`

**4.4.5.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.4.6. `--daemon` `<name>`

**4.4.6.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.4.7. `--no-color`

**4.4.7.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.4.8. `-h`, `--help`

**4.4.8.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.5. `hmz accounts correct`

#### 4.5.1. `--set` `<name=value>`

**4.5.1.1** As Section 4.4.2.1 states.

#### 4.5.2. `--env` `<name[=var]>`

**4.5.2.1** As Section 4.4.3.1 states.

#### 4.5.3. `--stdin` `<name>`

**4.5.3.1** As Section 4.4.4.1 states.

#### 4.5.4. `--json`

**4.5.4.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.5.5. `--daemon` `<name>`

**4.5.5.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.5.6. `--no-color`

**4.5.6.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.5.7. `-h`, `--help`

**4.5.7.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.6. `hmz accounts remove`

#### 4.6.1. `--json`

**4.6.1.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.6.2. `--daemon` `<name>`

**4.6.2.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.6.3. `--no-color`

**4.6.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.6.4. `-h`, `--help`

**4.6.4.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.7. `hmz accounts models`

#### 4.7.1. `--json`

**4.7.1.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.7.2. `--daemon` `<name>`

**4.7.2.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.7.3. `--no-color`

**4.7.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.7.4. `-h`, `--help`

**4.7.4.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.8. `hmz accounts copy`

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
| 1 | The daemon refused the request. |
| 2 | The command line cannot be read. |
| 3 | The daemon cannot be reached, did not answer in time, or went away under the command. |
| 130 | The command was interrupted. |

**5.1** Every command of `hmz accounts` MUST exit as Section 3.9.8 of [HMZ] states of every declared
command, with no status but those of the table.

## 6. ENVIRONMENT

| Variable | Effect |
| --- | --- |
| the variable `--env` names | its value is the answer of `hmz accounts add` or `hmz accounts correct` (Section 4.4.3) |

## 7. FILES

None.

## 8. STANDARD STREAMS

### 8.1. `hmz accounts list`

**8.1.1** `hmz accounts list` MUST write one line per account, in the daemon's order: its
harness, its name, the way it was made by, the names of the variables it sets separated by commas,
and `<n> models`, `<n>` being the count of models it runs, in columns. An account whose name is
empty MUST be written with the name `Local`.

**8.1.2** Its JSON document MUST be `{"gateway", "accounts": [{"cli", "name", "way", "sets",
"made", "models", "asked", "serves"}]}`.

**8.1.3** Its fields are these:

| Field | Type | Help |
| --- | --- | --- |
| `gateway` | string | `name of the local gateway some ways of signing in go through` |
| `accounts` | list | `every account, the machine's own sign-in listed with an empty name` |
| `accounts[].cli` | string | `the harness the account is for` |
| `accounts[].name` | string | `name of the account, empty for the machine's own sign-in` |
| `accounts[].way` | string | `the sign-in method it was made by` |
| `accounts[].sets` | list | `names of the environment variables it sets, never their values` |
| `accounts[].made` | string | `when it was made, ISO 8601, or empty for the machine's own sign-in` |
| `accounts[].models` | list | `the models its harness last said it runs as this account` |
| `accounts[].asked` | string | `when the harness was last asked for its models, ISO 8601, or empty if never` |
| `accounts[].serves` | list | `the other harnesses the account can be copied to` |

### 8.2. `hmz accounts ways`

**8.2.1** `hmz accounts ways` MUST write, for each way of signing in of each harness, one line
of the harness, the way and what the way says of itself, a way whose `terminal` is true written
`<way> (at a terminal)`; and under it, indented, one line for each answer the way asks: the
variable and what it is, followed by ` Left empty, it is <fixed>.` where it has a `fixed`.

**8.2.2** Its JSON document MUST be `{"gateway", "backends": [{"cli", "wants", "ways": [{"name",
"about", "group", "terminal", "asks": [{"env", "about", "secret", "fixed"}]}]}]}`, with these
fields:

| Field | Type | Help |
| --- | --- | --- |
| `gateway` | string | `name of the local gateway some ways of signing in go through` |
| `backends` | list | `every harness of the daemon` |
| `backends[].cli` | string | `name of the harness` |
| `backends[].wants` | string | `the command that installs what its gateway sign-in methods need, or empty` |
| `backends[].ways` | list | `its sign-in methods` |
| `backends[].ways[].name` | string | `` name of the sign-in method, as `--way` takes it `` |
| `backends[].ways[].about` | string | `what the sign-in method is` |
| `backends[].ways[].group` | string | `the gateway it goes through, or empty` |
| `backends[].ways[].terminal` | boolean | `` whether it needs a terminal and so cannot be used by `hmz accounts add` `` |
| `backends[].ways[].asks` | list | `the answers it asks for` |
| `backends[].ways[].asks[].env` | string | `the variable the answer is given as` |
| `backends[].ways[].asks[].about` | string | `what the answer is` |
| `backends[].ways[].asks[].secret` | boolean | `` whether the answer is a credential, taken by `--env` or `--stdin` only `` |
| `backends[].ways[].asks[].fixed` | string | `its value where left unanswered, or empty where it must be answered` |

### 8.3. `hmz accounts add`

**8.3.1** `hmz accounts add` MUST write `Made <cli>@<name>.`.

**8.3.2** Its JSON document MUST be that of Section 8.1.2, of the accounts
as they then stand.

### 8.4. `hmz accounts correct`

**8.4.1** `hmz accounts correct` MUST write `Saved.`.

**8.4.2** Its JSON document MUST be that of Section 8.1.2, of the accounts
as they then stand.

### 8.5. `hmz accounts remove`

**8.5.1** `hmz accounts remove` MUST write `Removed`.

**8.5.2** Its JSON document MUST be that of Section 8.1.2, of the accounts
as they then stand.

### 8.6. `hmz accounts models`

**8.6.1** `hmz accounts models` MUST write the models, one a line, or `No models listed`
where there are none.

**8.6.2** Its JSON document MUST be `{"cli", "name", "models", "asked"}`, with these fields:

| Field | Type | Help |
| --- | --- | --- |
| `cli` | string | `the harness that was asked` |
| `name` | string | `name of the account, empty for the machine's own sign-in` |
| `models` | list | `the models the harness runs as the account` |
| `asked` | string | `when the harness was asked, ISO 8601, or empty where the daemon does not say` |

### 8.7. `hmz accounts copy`

**8.7.1** `hmz accounts copy` MUST write `Copied to <into>`.

**8.7.2** Its JSON document MUST be that of Section 8.1.2, of the accounts
as they then stand.

## 9. EXAMPLES

> Informative:

```text
# list the accounts
hmz accounts list
# print each account as `HARNESS@ACCOUNT` with jq
hmz accounts list --json | jq -r '.accounts[] | "\(.cli)@\(.name)"'
# list the sign-in methods of `claude` and the variables each asks for
hmz accounts ways claude
# print the sign-in methods `hmz accounts add` can use with jq
hmz accounts ways --json | jq '.backends[].ways[] | select(.terminal | not) | .name'
# make `claude@work` from the API key in the environment variable `ANTHROPIC_API_KEY`
hmz accounts add claude work --way key --env ANTHROPIC_API_KEY
# read the API key from standard input instead
pass show anthropic | hmz accounts add claude work --way key --stdin ANTHROPIC_API_KEY
# give a URL on the command line and a credential from the environment variable `PROXY_TOKEN`
hmz accounts add claude proxy --way anthropic-gateway --set ANTHROPIC_BASE_URL=https://llm.example.org --env ANTHROPIC_AUTH_TOKEN=PROXY_TOKEN
# replace the API key of `claude@work` with the one in the environment
hmz accounts correct claude work --env ANTHROPIC_API_KEY
# change the URL of `claude@proxy` and keep its credential
hmz accounts correct claude proxy --set ANTHROPIC_BASE_URL=https://llm2.example.org
# remove the account `claude@work`
hmz accounts remove claude work
# ask `claude` which models it runs as the account `work`
hmz accounts models claude work
# ask `codex` which models it runs as the machine's own sign-in
hmz accounts models codex
# copy the account `claude@work` to the harness `pi`
hmz accounts copy claude work pi
```

## 10. SEE ALSO

[hmz(1)](hmz.1.md), [hmz-nous(1)](hmz-nous.1.md)

## 11. REFERENCES

- **[HMZ]** "The Humanize Protocol: the program `hmz`", [`hmz.1.md`](hmz.1.md).
- **[HMZ-NOUS]** "The Humanize Protocol: the command `hmz nous`", [`hmz-nous.1.md`](hmz-nous.1.md).
- **[DAEMON-AGENTS]** "The Humanize Protocol: Agents, Accounts, Chats and Ai-chan in the Daemon", [`../daemon/agents.md`](../daemon/agents.md).
