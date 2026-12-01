# hmz-epic(1)

The Humanize Protocol: the command `hmz epic`. Normative; cited by the tag [HMZ-EPIC]. The
conventions of every page of protocol/cli/ are those of Section 3.1 of [HMZ].

## 1. NAME

hmz-epic - start, follow and steer an epic held by this daemon

## 2. SYNOPSIS

```text
hmz epic [-h | --help]
hmz epic start <flow> [<task>] [-a <agents>]... [-e <envs>]... [-p <params>]...
               [--resume | --resume-from <epic>] [--backup <target>]... [--no-backup]
               [--profile-flow] [--profile-environment] [--remember] [--scratch]
               [--away] [--follow] [-w <dir>] [--slot <slot>] [<common>]
hmz epic attach [--no-replay] [-w <dir>] [--slot <slot>] [<common>]
hmz epic say <text> [--to <who>] [-w <dir>] [--slot <slot>] [<common>]
hmz epic answer [<text>] [-q <id>] [--value <json>] [-w <dir>] [--slot <slot>] [<common>]
hmz epic face <question> [-w <dir>] [--slot <slot>] [<common>]
hmz epic stop [--force] [-w <dir>] [--slot <slot>] [<common>]
hmz epic quit [-w <dir>] [--slot <slot>] [<common>]
hmz epic board [<key> [<value>]] [--remove] [-w <dir>] [--slot <slot>] [<common>]
hmz epic claim [<role>]... [--take] [--no-replay] [-w <dir>] [--slot <slot>] [<common>]
hmz epic release <role> [-w <dir>] [--slot <slot>] [<common>]
hmz epic afk [<role>] [--back] [-w <dir>] [--slot <slot>] [<common>]
hmz epic status [-w <dir>] [--slot <slot>] [<common>]
```

**2.1** `<common>` MUST stand for the options every declared command takes, `--json`,
`--daemon <name>` and `--no-color`, and for `-h` and `--help` (Section 3.9.5 of [HMZ]).

**2.2** `<flow>` MUST be a flow as `hmz exec` names one (Section 3.3 of [HMZ-EXEC]): an installed
flow's name, a path or a ref. `<task>` MUST be the text the epic is to carry out, `""` where it is
absent.

**2.3** `<dir>` MUST be a directory of the daemon's machine, and `<slot>` the `slot` of a host as
`hmz hosts list` writes it (Section 3.2 of [HMZ-HOSTS]).

**2.4** `<question>` and `<id>` MUST be the id of a question as `hmz epic status` writes it,
`<role>` a role of the flow, and `<epic>` an epic's name as `hmz runs list` writes it (Section 3.2
of [HMZ-RUNS]).

## 3. DESCRIPTION

### 3.1. The group

**3.1.1** `hmz epic` MUST be a group of declared commands (Section 3.9.2 of [HMZ]) with the summary
`start, follow and steer an epic held by this daemon`, holding `start`, `attach`, `say`, `answer`,
`face`, `stop`, `quit`, `board`, `claim`, `release`, `afk` and `status` in this order.

**3.1.2** Every command of `hmz epic` MUST name a host (Section 2.8 of [SDK]) by `workspace`, the
directory `-w` gives as Section 3.9.12 of [HMZ] states of `-w`, and by `slot`, what `--slot` gives,
or `""` where it is absent.

**3.1.3** A command of `hmz epic` other than `status` MUST attach to that host as one more interface
following it (Section 2.2.4 of [CONCEPTS]), without the history kept but where its own section states
otherwise, and MUST let go of it before it exits, however it ends. `hmz epic status` MUST NOT attach
to a host.

**3.1.4** A command of `hmz epic` other than `start` and `status` MUST NOT attach where the daemon
holds no such host, and MUST then fail with the daemon's refusal: of `hmz epic`, only `hmz epic
start` starts a host.

**3.1.5** `hmz epic start`, `hmz epic attach` and `hmz epic claim` MUST exit with status 130 where
they are interrupted, as Section 3.9.13 of [HMZ] states, and MUST NOT stop the epic by it; their
help MUST state that the epic goes on.

**3.1.6** A refusal of the daemon or of the host MUST be written, and exited with, as Section 3.9.8
of [HMZ] states, in the words it was refused with.

### 3.2. Starting

**3.2.1** `hmz epic start` MUST start an epic of the flow `<flow>` on that host, with the task
`<task>` and what its options give, and MUST exit once the daemon has started it unless `--follow`
is given; the epic MUST go on without it. It MUST write one line naming the epic's number, its
workspace and, where it is not `""`, its `slot`.

**3.2.2** What no option of `hmz epic start` gives MUST be left to the daemon's defaults.

### 3.3. Following

**3.3.1** `hmz epic attach` MUST attach with the history kept, or without it where `--no-replay` is
given, and MUST write each message of the host as it comes: the history records kept first, and then
what happens.

**3.3.2** Under `--json`, in place of the one document Section 3.9.6 of [HMZ] states, it MUST write
every message as one JSON object and a line feed to standard output, unchanged and in the order the
host sent them, and nothing to standard error.

**3.3.3** Without `--json`, it MUST write each `event` as `hmz exec` writes it (Section 8.1 of
[HMZ-EXEC]), each `printed` line to standard output, and to standard error a line for each
`started`, `asked`, `answered`, `said`, `withdrawn`, `stopping`, `notice`, `ended` and `gone`, as
Section 8.1.3 states; the line of an `asked` MUST name its role and its question id and be followed
by each option, numbered from 1, and by its schema as JSON where it has one, and the line of an
`ended` MUST say how it ended, followed by its `why` where that is not empty.

**3.3.4** It MUST exit, once the history kept has been written, where no epic is going or stopping,
with status 0; otherwise once the epic going has ended, with status 1 where its `how` is `failed`,
`crashed` or `refused` and 0 otherwise; with status 1 where the host goes, and where the connection
to the daemon ends first; and with status 130 where it is interrupted. Its exiting MUST NOT stop the
epic.

### 3.4. Saying, answering and reading a face

**3.4.1** `hmz epic say <text>` MUST say `<text>` to the epic, to whom `--to` names where it is
given. Without `--to`, the line MUST answer a question that listens for any line, or else go to the
first agent with a turn open; a line that cannot go in yet MUST wait for the agent's next turn.

**3.4.2** `hmz epic answer` MUST answer the question whose id `-q` or `--question` gives, with
`<text>` where it is given and the JSON `--value` gives where it is given. Where no id is given it
MUST answer the one question waiting; it MUST refuse, with status 1 and code 409, where none waits
and where more than one does, naming their ids. An answer that does not fit its question is refused
by the host, and the question MUST stay waiting.

**3.4.3** `hmz epic face <question>` MUST read the questions waiting, refusing with status 1 where
the host lets go before it has, and find the question whose id is `<question>`. Where none is it
MUST refuse with code 404, saying `Question <question> is not waiting.`, and where that question has
no face, saying `Question <question> has no face.`; in neither case MUST it read a face. Otherwise
it MUST read the HTML of that face from the daemon and write it to standard output exactly, with no
line feed added. It MUST NOT run or render the HTML.

### 3.5. Stopping and closing

**3.5.1** `hmz epic stop` MUST stop the epic, or with `--force` force it (Section 5 of [DAEMON]).

**3.5.2** `hmz epic quit` MUST close the host: every waiting question withdrawn, every waiting line
dropped, every epic stopped, every attached interface let go and every side conversation closed, the
host exiting within 15 seconds ([METHODS]); the epic's record MUST be kept.

### 3.6. The board

**3.6.1** `hmz epic board <key> <value>` MUST set the line `<key>` of the epic's board to `<value>`,
and `hmz epic board <key> --remove` MUST remove it. Otherwise `hmz epic board` MUST read the board
as the host holds it, refusing with status 1 where the host lets go before it has, and write its
lines, those whose key is `<key>` where one is given: one line each with its key, its value, whose
it is and who wrote it, in columns.

### 3.7. Roles

**3.7.1** `hmz epic claim <role>...` MUST claim each role for this command, taking it from another
interface where `--take` is given, and MUST then write the host's messages as `hmz epic attach`
does, with `--no-replay` as there, until the epic going has ended, exiting as Section 3.3.4 states
except that it MUST NOT exit for no epic going. While it runs, each line read from standard input
that is not empty MUST answer the oldest question waiting whose role is one it claimed and which it
has not answered, the lines in the order read; an answer refused as one that does not fit MUST leave
its question to the next line, and one refused otherwise MUST leave it until the host next says
which questions wait. The claims end with the command.

**3.7.2** `hmz epic release <role>` MUST take the role and then release it, so that no interface
claims the role.

**3.7.3** `hmz epic afk [<role>]` MUST set `<role>`, or every role where none is given, away, or
back where `--back` is given. A role that is away MUST NOT be asked: its questions are answered with
nothing, without waiting on a person. Away MUST stay set after the command ends, until it is set
back.

### 3.8. Status

**3.8.1** `hmz epic status` MUST write one line with the host's `state`, `flow`, `epic` and `task`,
and then one line for each question waiting: its id, its role and its text.

## 4. OPTIONS

### 4.1. `hmz epic`

#### 4.1.1. `-h`, `--help`

**4.1.1.1** `-h` and `--help`, and `hmz epic` with nothing after it, MUST make the group write its
help to standard output and exit with status 0, as Section 3.4.1 of [HMZ] states.

### 4.2. `hmz epic start`

#### 4.2.1. `-a`, `--agents` `<agents>`

**4.2.1.1** `-a` and `--agents`, `-e` and `--envs`, and `-p` and `--params` MUST each be the same
option, each accepted more than once. Each `-a` and `-e` value MUST be one or more `<role>=<spec>`
items, separated by a comma that a role and `=` follow; an item that is not `<role>=<spec>`, and a
role given twice by one of the two options, MUST be a usage error; each `<spec>` MUST be given to
its `<role>` unchanged. An `-a` `<spec>` is what an agent role runs, as
`<harness>[@<account>]/<model>[:<effort>]` or a nous name.

**4.2.1.2** A usage error of Section 4.2.1.1 and Section 4.2.3.1 MUST end the command as a usage
error of a declared command ends (Section 3.9.9 of [HMZ]); under `--json` it MUST be written as the
document `{"error": {"code": 400, "message": <what is wrong>}}`.

#### 4.2.2. `-e`, `--envs` `<envs>`

**4.2.2.1** `-e` MUST be read as Section 4.2.1.1 states, each `<spec>` being where an environment
role is, as `<backend>[@<runtime>][/<directory>]`.

#### 4.2.3. `-p`, `--params` `<params>`

**4.2.3.1** Each `-p` value MUST be read as `hmz exec` reads one (Section 3.6 of [HMZ-EXEC]): the
params that are not `budget.` limits MUST be given as the flow's params, each value as text, and the
limits as its budget; a `-p` that `hmz exec` refuses as a usage error MUST be one here.

#### 4.2.4. `--resume`

**4.2.4.1** `--resume` MUST resume the flow's last epic in the workspace.

#### 4.2.5. `--resume-from` `<epic>`

**4.2.5.1** `--resume-from <epic>` MUST resume `<epic>`; where `--resume` is given too,
`--resume-from` MUST be what is resumed.

#### 4.2.6. `--backup` `<target>`

**4.2.6.1** `--backup`, accepted more than once, MUST back the epic up to the targets given in place
of the defaults.

#### 4.2.7. `--no-backup`

**4.2.7.1** `--no-backup` MUST back the epic up to no target, whatever `--backup` gives.

#### 4.2.8. `--profile-flow`

**4.2.8.1** `--profile-flow` MUST profile the flow's own Python as `hmz exec` does (Section 3.10 of
[HMZ-EXEC]).

#### 4.2.9. `--profile-environment`

**4.2.9.1** `--profile-environment` MUST profile the programs the agents start as `hmz exec` does
(Section 3.10 of [HMZ-EXEC]).

#### 4.2.10. `--remember`

**4.2.10.1** `--remember` MUST have the workspace remember the roles, params and budget as its setup
of the flow.

#### 4.2.11. `--scratch`

**4.2.11.1** `--scratch` MUST start the epic in a new folderless workspace made for it alone, in
place of the workspace `-w` names.

#### 4.2.12. `--away`

**4.2.12.1** `--away` MUST set every role away before the epic starts, where every role is not away
already; where the start is then refused, it MUST set back every role it set away.

#### 4.2.13. `--follow`

**4.2.13.1** With `--follow`, `hmz epic start` MUST, once the epic has started, write what Section
3.3.1 to Section 3.3.3 state of every message from then on until the epic has ended, and exit as
Section 3.3.4 states. Without `--json` the line of Section 3.2.1 MUST then be written to standard
error; under `--json` it MUST first write the JSON document of `hmz epic start` on a line of its
own.

#### 4.2.14. `-w`, `--workspace` `<dir>`

**4.2.14.1** `-w` and `--workspace` MUST be the same option, naming the host's workspace as Section
3.1.2 states.

#### 4.2.15. `--slot` `<slot>`

**4.2.15.1** `--slot` MUST name the host's `slot` as Section 3.1.2 states; `--slot exec:` MUST start
the epic on a new host of the workspace.

#### 4.2.16. `--json`

**4.2.16.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.2.17. `--daemon` `<name>`

**4.2.17.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.2.18. `--no-color`

**4.2.18.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.2.19. `-h`, `--help`

**4.2.19.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.3. `hmz epic attach`

#### 4.3.1. `--no-replay`

**4.3.1.1** `--no-replay` MUST make the command attach without the history kept, writing only what
happens from then on.

#### 4.3.2. `-w`, `--workspace` `<dir>`

**4.3.2.1** `-w` and `--workspace` MUST be the same option, naming the host's workspace as Section
3.1.2 states.

#### 4.3.3. `--slot` `<slot>`

**4.3.3.1** `--slot` MUST name the host's `slot` as Section 3.1.2 states.

#### 4.3.4. `--json`

**4.3.4.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.3.5. `--daemon` `<name>`

**4.3.5.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.3.6. `--no-color`

**4.3.6.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.3.7. `-h`, `--help`

**4.3.7.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.4. `hmz epic say`

#### 4.4.1. `--to` `<who>`

**4.4.1.1** `--to` MUST name who the line is for: an agent's name, a session as `<agent>/<n>`, or
`outworlder:<role>`.

#### 4.4.2. `-w`, `--workspace` `<dir>`

**4.4.2.1** `-w` and `--workspace` MUST be the same option, naming the host's workspace as Section
3.1.2 states.

#### 4.4.3. `--slot` `<slot>`

**4.4.3.1** `--slot` MUST name the host's `slot` as Section 3.1.2 states.

#### 4.4.4. `--json`

**4.4.4.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.4.5. `--daemon` `<name>`

**4.4.5.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.4.6. `--no-color`

**4.4.6.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.4.7. `-h`, `--help`

**4.4.7.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.5. `hmz epic answer`

#### 4.5.1. `-q`, `--question` `<id>`

**4.5.1.1** `-q` and `--question` MUST be the same option, naming the question answered as Section
3.4.2 states.

#### 4.5.2. `--value` `<json>`

**4.5.2.1** `--value` MUST be the answer as a JSON value of the question's schema; a `--value` that
is not JSON MUST be a usage error, said `` `--value` takes JSON. ``.

#### 4.5.3. `-w`, `--workspace` `<dir>`

**4.5.3.1** `-w` and `--workspace` MUST be the same option, naming the host's workspace as Section
3.1.2 states.

#### 4.5.4. `--slot` `<slot>`

**4.5.4.1** `--slot` MUST name the host's `slot` as Section 3.1.2 states.

#### 4.5.5. `--json`

**4.5.5.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.5.6. `--daemon` `<name>`

**4.5.6.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.5.7. `--no-color`

**4.5.7.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.5.8. `-h`, `--help`

**4.5.8.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.6. `hmz epic face`

#### 4.6.1. `-w`, `--workspace` `<dir>`

**4.6.1.1** `-w` and `--workspace` MUST be the same option, naming the host's workspace as Section
3.1.2 states.

#### 4.6.2. `--slot` `<slot>`

**4.6.2.1** `--slot` MUST name the host's `slot` as Section 3.1.2 states.

#### 4.6.3. `--json`

**4.6.3.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.6.4. `--daemon` `<name>`

**4.6.4.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.6.5. `--no-color`

**4.6.5.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.6.6. `-h`, `--help`

**4.6.6.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.7. `hmz epic stop`

#### 4.7.1. `--force`

**4.7.1.1** `--force` MUST force the epic to stop, closing every session that has a turn open
(Section 5 of [DAEMON]).

#### 4.7.2. `-w`, `--workspace` `<dir>`

**4.7.2.1** `-w` and `--workspace` MUST be the same option, naming the host's workspace as Section
3.1.2 states.

#### 4.7.3. `--slot` `<slot>`

**4.7.3.1** `--slot` MUST name the host's `slot` as Section 3.1.2 states.

#### 4.7.4. `--json`

**4.7.4.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.7.5. `--daemon` `<name>`

**4.7.5.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.7.6. `--no-color`

**4.7.6.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.7.7. `-h`, `--help`

**4.7.7.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.8. `hmz epic quit`

#### 4.8.1. `-w`, `--workspace` `<dir>`

**4.8.1.1** `-w` and `--workspace` MUST be the same option, naming the host's workspace as Section
3.1.2 states.

#### 4.8.2. `--slot` `<slot>`

**4.8.2.1** `--slot` MUST name the host's `slot` as Section 3.1.2 states.

#### 4.8.3. `--json`

**4.8.3.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.8.4. `--daemon` `<name>`

**4.8.4.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.8.5. `--no-color`

**4.8.5.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.8.6. `-h`, `--help`

**4.8.6.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.9. `hmz epic board`

#### 4.9.1. `--remove`

**4.9.1.1** `--remove` MUST remove the line `<key>` in place of writing it; `--remove` with no
`<key>` MUST be a usage error, said `` `--remove` takes the key of a line. ``.

#### 4.9.2. `-w`, `--workspace` `<dir>`

**4.9.2.1** `-w` and `--workspace` MUST be the same option, naming the host's workspace as Section
3.1.2 states.

#### 4.9.3. `--slot` `<slot>`

**4.9.3.1** `--slot` MUST name the host's `slot` as Section 3.1.2 states.

#### 4.9.4. `--json`

**4.9.4.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.9.5. `--daemon` `<name>`

**4.9.5.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.9.6. `--no-color`

**4.9.6.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.9.7. `-h`, `--help`

**4.9.7.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.10. `hmz epic claim`

#### 4.10.1. `--take`

**4.10.1.1** `--take` MUST take each role from the interface that claims it, where another does.

#### 4.10.2. `--no-replay`

**4.10.2.1** `--no-replay` MUST act as it does for `hmz epic attach`.

#### 4.10.3. `-w`, `--workspace` `<dir>`

**4.10.3.1** `-w` and `--workspace` MUST be the same option, naming the host's workspace as Section
3.1.2 states.

#### 4.10.4. `--slot` `<slot>`

**4.10.4.1** `--slot` MUST name the host's `slot` as Section 3.1.2 states.

#### 4.10.5. `--json`

**4.10.5.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.10.6. `--daemon` `<name>`

**4.10.6.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.10.7. `--no-color`

**4.10.7.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.10.8. `-h`, `--help`

**4.10.8.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.11. `hmz epic release`

#### 4.11.1. `-w`, `--workspace` `<dir>`

**4.11.1.1** `-w` and `--workspace` MUST be the same option, naming the host's workspace as Section
3.1.2 states.

#### 4.11.2. `--slot` `<slot>`

**4.11.2.1** `--slot` MUST name the host's `slot` as Section 3.1.2 states.

#### 4.11.3. `--json`

**4.11.3.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.11.4. `--daemon` `<name>`

**4.11.4.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.11.5. `--no-color`

**4.11.5.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.11.6. `-h`, `--help`

**4.11.6.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.12. `hmz epic afk`

#### 4.12.1. `--back`

**4.12.1.1** `--back` MUST set the role, or every role, back in place of away.

#### 4.12.2. `-w`, `--workspace` `<dir>`

**4.12.2.1** `-w` and `--workspace` MUST be the same option, naming the host's workspace as Section
3.1.2 states.

#### 4.12.3. `--slot` `<slot>`

**4.12.3.1** `--slot` MUST name the host's `slot` as Section 3.1.2 states.

#### 4.12.4. `--json`

**4.12.4.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.12.5. `--daemon` `<name>`

**4.12.5.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.12.6. `--no-color`

**4.12.6.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.12.7. `-h`, `--help`

**4.12.7.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.13. `hmz epic status`

#### 4.13.1. `-w`, `--workspace` `<dir>`

**4.13.1.1** `-w` and `--workspace` MUST be the same option, naming the host's workspace as Section
3.1.2 states.

#### 4.13.2. `--slot` `<slot>`

**4.13.2.1** `--slot` MUST name the host's `slot` as Section 3.1.2 states.

#### 4.13.3. `--json`

**4.13.3.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.13.4. `--daemon` `<name>`

**4.13.4.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.13.5. `--no-color`

**4.13.5.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.13.6. `-h`, `--help`

**4.13.6.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


## 5. EXIT STATUS

| Status | Condition |
| --- | --- |
| 0 | the command did what was asked; for a command that follows the epic, the epic ended neither `failed`, `crashed` nor `refused`, or no epic was going |
| 1 | the daemon or the host refused; for a command that follows the epic, the epic ended `failed`, `crashed` or `refused`, the host went, or the connection to the daemon ended |
| 2 | a usage error |
| 3 | the daemon cannot be reached, did not answer in time, or went away under a call |
| 130 | the command was interrupted; for a command that follows the epic, the epic goes on |

**5.1** Every command of `hmz epic` MUST exit as Section 3.9.8 of [HMZ] states for every declared
command, with no other status; `hmz epic start --follow`, `hmz epic attach` and `hmz epic claim`
MUST exit as Section 3.3.4 states.

## 6. ENVIRONMENT

| Variable | Effect |
| --- | --- |
| `NO_COLOR`, `FORCE_COLOR`, `TERM` | whether escapes are written (Section 3.5.1 of [CLI-RUNTIME]) |

## 7. FILES

| Path | Read or written | Clause |
| --- | --- | --- |
| `<mdir>/daemon.sock` | connected to, to reach this machine's daemon | Section 6.1.1 of [CLI-RUNTIME] |

## 8. STANDARD STREAMS

### 8.1. Text

**8.1.1** Without `--json`, each command MUST write to standard output the following line once it is
done:

| Command | Line |
| --- | --- |
| `hmz epic start` | `Epic <run> started in <workspace>, slot <slot>.`, or `Epic <run> started in <workspace>.` where the `slot` is `""` |
| `hmz epic say` | `Sent.` |
| `hmz epic answer` | `Answered` |
| `hmz epic stop` | `Stopping…`, or with `--force` `Force stopped (<n> sessions closed).` |
| `hmz epic quit` | `Host closed.` |
| `hmz epic board` with `<value>` | `Wrote <key> on the board.` |
| `hmz epic board` with `--remove` | `Removed <key> from the board.` |
| `hmz epic release` | `Released <role>.` |
| `hmz epic afk` | `Away`, or with `--back` `Back` |

**8.1.2** `hmz epic board` reading a board with no line MUST write `Nothing is on the board yet.` in
place of its lines.

**8.1.3** A command that follows the epic MUST write the following lines to standard error, the
values in angle brackets being the message's fields of those names, `<who>` its `by`:

| Message | Line |
| --- | --- |
| `started` | `<who> started <flow>: <task>` |
| `asked` | `<role> asks (<question>): <text>`, then `  <n>. <option>` for each option and `  <schema>` |
| `answered` | `<who> answered: <text>` |
| `said` | `<who> said: <text>` |
| `withdrawn` | `Question <question> was withdrawn (<why>).` |
| `stopping` | `<who> is stopping the epic.` |
| `ended` | `The epic ended: <how>.`, then `<why>` where it is not empty |
| `notice`, `gone` | its `text`, else its `why` |

**8.1.4** A command that follows the epic and finds no epic going or stopping once the history kept
has been written MUST write `No epic is going here.` to standard error. `hmz epic claim` MUST write
`Claimed.` to standard error once it has claimed its roles, and the reason a typed answer was
refused, a line apiece.

**8.1.5** The refusals this page names MUST be said in these words: `` `<item>` is not written as
`ROLE=SPEC`. ``, `` `<role>` is given twice. ``, `No question is waiting.`, `<n> questions are
waiting: name one with `--question` (<ids>).`, `ids` being joined by `, `, and `This host cannot be
reached.` where the host lets go before the board or the questions waiting were read.

### 8.2. JSON

**8.2.1** Under `--json` each command but `hmz epic attach`, `hmz epic claim` and `hmz epic start
--follow` MUST write one document, with the fields of the following tables.

`hmz epic start`:

| Field | Type | Holds |
| --- | --- | --- |
| `run` | integer | the epic's number on its host |
| `slot` | string | the `slot` of the host that holds it, to pass as `--slot` |
| `workspace` | string | the workspace it runs in, to pass as `--workspace` |

`hmz epic say`:

| Field | Type | Holds |
| --- | --- | --- |
| `text` | string | the line said |
| `to` | string | who it was said to, or `""` |

`hmz epic answer`:

| Field | Type | Holds |
| --- | --- | --- |
| `question` | string | the id of the question answered |

`hmz epic face`:

| Field | Type | Holds |
| --- | --- | --- |
| `question` | string | the id of the question the face belongs to |
| `title` | string | the title of the face |
| `html` | string | the HTML of the face, as the flow wrote it |

`hmz epic stop`:

| Field | Type | Holds |
| --- | --- | --- |
| `forced` | boolean | whether `--force` was given |
| `closed` | integer | the number of sessions forcing closed, 0 without `--force` |

`hmz epic quit`:

| Field | Type | Holds |
| --- | --- | --- |
| `workspace` | string | the workspace of the host closed |
| `slot` | string | the `slot` of the host closed |

`hmz epic board` writing or removing a line:

| Field | Type | Holds |
| --- | --- | --- |
| `key` | string | the key of the line |
| `value` | string | what was written, `""` where removed |

`hmz epic board` reading the board, `items` being `null` for an epic with no board:

| Field | Type | Holds |
| --- | --- | --- |
| `items` | list \| null | the board's lines, or `null` where the epic has no board |
| `items[].key` | string | the key of the line |
| `items[].value` | string | what the line says |
| `items[].about` | string | what the line is about |
| `items[].whose` | string | whose line it is: the person's or the flow's |
| `items[].by` | string | who last wrote it |
| `items[].at` | number | when it was last written, in seconds since the Unix epoch |

`hmz epic release`:

| Field | Type | Holds |
| --- | --- | --- |
| `role` | string | the role released |

`hmz epic afk`:

| Field | Type | Holds |
| --- | --- | --- |
| `away` | boolean | whether it was set away |
| `role` | string | the role, or `""` for every role |

`hmz epic status`, each field as the daemon says it of the host, or `null` where it says none:

| Field | Type | Holds |
| --- | --- | --- |
| `workspace` | string | the host's workspace |
| `slot` | string | the host's `slot` |
| `pid` | integer | the host's process id |
| `started` | string | when the host started, ISO 8601 |
| `state` | string | `running`, `stopping` or `idle` |
| `run` | integer | the number of the epic going, else of the last, or 0 |
| `epic_kind` | string | `flow` for an epic, `chat` for a chat, or `""` for none |
| `flow` | string | the epic's flow, as it was named |
| `epic` | string | the name the epic is recorded under |
| `chat` | string | the chat's name, on a chat's host |
| `task` | string | the epic's task |
| `pending` | list | the questions waiting on a person |
| `pending[].question` | string | the question's id |
| `pending[].role` | string | the role it is asked of |
| `pending[].text` | string | what is asked |
| `pending[].mode` | string | `ask` for a question, `listen` for one any line answers |
| `ended` | object \| null | how the last epic on this host ended, with `how` and `why`, or `null` |
| `attached` | integer | the number of interfaces attached |
| `clients` | list | the interfaces attached, each with `client`, `name` and `kind` |
| `budget` | object \| null | the budget of the epic going, or `null` |
| `usage` | object \| null | what the epic going has spent, or `null` |
| `flows` | list | the refs of the flow calls in progress |
| `calls` | list | the flow calls in progress, oldest first |

**8.2.2** Under `--json`, `hmz epic attach`, `hmz epic claim` and `hmz epic start --follow` MUST
write the messages of Section 3.3.2, each holding at least the following fields where they apply:

| Field | Type | Holds |
| --- | --- | --- |
| `type` | string | what the message is: `welcome`, `live` or `gone`; else the type of a history record of the host, or of a snapshot of the host's state |
| `seq` | integer | of a history record, its place in the host's history |
| `run` | integer | of a history record, the epic's number |
| `question` | string | of `asked`, the id to answer it by with `hmz epic answer` |
| `how` | string | of `ended`: `done`, `stopped`, `budget`, `refused`, `failed` or `crashed` |

## 9. EXAMPLES

```text
hmz epic start goal 'fix the failing test' -a worker=claude/claude-haiku-4-5:low -p budget.cost=2
hmz epic start goal 'fix it' -p budget.cost=2 --slot exec: --away --follow --json
hmz epic start goal --resume -p budget.duration=1h
hmz epic attach --slot exec:1f2e --no-replay --json | jq -c 'select(.type == "asked")'
hmz epic say --to NeiKos 'skip the migration'
hmz epic answer -q q3 --value '{"verdict": "approve"}'
hmz epic face q3 > face.html
hmz epic stop --force --slot exec:1f2e
hmz epic board deadline 'ship by Friday'
printf 'approve\n' | hmz epic claim reviewer --take --json
hmz epic afk reviewer --back
hmz epic status --json | jq -r '.pending[].question'
```

## 10. SEE ALSO

[hmz(1)](hmz.1.md), [hmz-exec(1)](hmz-exec.1.md), [hmz-hosts(1)](hmz-hosts.1.md),
[hmz-runs(1)](hmz-runs.1.md), [hmz-env(1)](hmz-env.1.md)

## 11. REFERENCES

- **[HMZ]** "The Humanize Protocol: the program `hmz`", [`hmz.1.md`](hmz.1.md).
- **[HMZ-EXEC]** "The Humanize Protocol: the command `hmz exec`", [`hmz-exec.1.md`](hmz-exec.1.md).
- **[HMZ-HOSTS]** "The Humanize Protocol: the command `hmz hosts`",
  [`hmz-hosts.1.md`](hmz-hosts.1.md).
- **[HMZ-RUNS]** "The Humanize Protocol: the command `hmz runs`", [`hmz-runs.1.md`](hmz-runs.1.md).
- **[CLI-RUNTIME]** "The Humanize Protocol: Command-Line Runtime", [`runtime.md`](runtime.md).
- **[CONCEPTS]** "The Humanize Protocol: Concepts", [`../concepts.md`](../concepts.md).
- **[DAEMON]** "The Humanize Protocol: Daemon", [`../daemon/daemon.md`](../daemon/daemon.md).
- **[METHODS]** "The Humanize Protocol: Daemon Methods", [`../daemon/methods.md`](../daemon/methods.md).
- **[SDK]** "The Humanize Protocol: Software Development Kit", [`../sdk/sdk.md`](../sdk/sdk.md).
