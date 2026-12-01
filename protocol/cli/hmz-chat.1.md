# hmz-chat(1)

The Humanize Protocol: the command `hmz chat`. Normative; cited by the tag [HMZ-CHAT]. The
conventions of every page of protocol/cli/ are those of Section 3.1 of [HMZ].

## 1. NAME

hmz-chat - start chats with an agent, send messages, and manage them

## 2. SYNOPSIS

```text
hmz chat [-h | --help]
hmz chat start [-a <agent>] [-e <env>] [-w <dir> | --no-folder] [--worktree]
               [--permission <permission>] [--prefer native|flow] [--remember]
               [--detach] [--events] [<common>] [--] <message>
hmz chat say <chat> [--detach] [--events] [<common>] [--] <message>
hmz chat list [-w <dir> | --all] [--archived] [-q <text>] [--limit <n>] [--offset <n>] [<common>]
hmz chat show <chat> [--trace] [<common>]
hmz chat rename <chat> <title> [<common>]
hmz chat fork <chat> [<common>]
hmz chat archive <chat> [<common>]
hmz chat unarchive <chat> [<common>]
hmz chat delete <chat> [-y] [<common>]
hmz chat stop <chat> [<common>]
hmz chat set <chat> [--permission <permission>] [--prefer native|flow] [<common>]
hmz chat move <chat> <env> [<common>]
hmz chat agent <chat> <agent> [<common>]
hmz chat commands <chat> [<common>]
hmz chat backup <chat> [--to <target>]... [<common>]
hmz chat harness [-h | --help]
hmz chat harness list [-w <dir>] [--limit <n>] [--offset <n>] [<common>]
hmz chat harness show <harness> <session> [-w <dir>] [--trace] [<common>]
hmz chat harness adopt <harness> <session> [-w <dir>] [-a <agent>] [<common>]
```

**2.1** `<common>` MUST stand for the options every declared command takes, `--json`,
`--daemon <name>` and `--no-color`, and for `-h` and `--help` (Section 3.9.5 of [HMZ]).

**2.2** `<chat>` MUST be a chat's id, which is the name of its directory (Section 8.1.12 of [CONCEPTS])
and what `hmz chat list` writes as its id; `hmz chat` MUST NOT name a chat an epic.

**2.3** `<agent>` MUST be one agent written as the text of an `-a` item of `hmz exec` after
`<role>=` (Section 3.4 of [HMZ-EXEC]), `HARNESS[@ACCOUNT]/MODEL[:EFFORT]`; `<env>` one env written
as the text of an `-e` item of `hmz exec` after `<role>=`, `BACKEND[@RUNTIME][/DIRECTORY]`; and
`<permission>` one of `read-only`, `workspace-write` and `danger-full-access`.

**2.4** `<message>` MUST be exactly one positional argument; a message that begins with `-` MUST be
given after `--`.

**2.5** `<title>` MUST be at most 240 characters, `<n>` a decimal integer, `<harness>` a harness as
`hmz chat harness list` writes it, and `<session>` the id of a harness session as `hmz chat harness
list` writes it.

## 3. DESCRIPTION

### 3.1. The group

**3.1.1** `hmz chat` MUST be a group of declared commands (Section 3.9.2 of [HMZ]) with the summary
`start chats with an agent, send messages, and manage them`, holding `start`, `say`, `list`, `show`,
`rename`, `fork`, `archive`, `unarchive`, `delete`, `stop`, `set`, `move`, `agent`, `commands`,
`backup` and `harness` in this order, `harness` being a group of `list`, `show` and `adopt` under
it. `hmz chat` MUST NOT read or write a chat's files: each command MUST have the daemon do what it
does.

**3.1.2** Where `say`, `stop`, `set` or `commands` takes a chat no host holds, it MUST first carry
the chat on with nothing said.

### 3.2. A turn: `start` and `say`

**3.2.1** `hmz chat start` MUST start a new chat (Section 17 of [DAEMON-AGENTS]) in the workspace, `<message>`
being its first message, with the agent `-a` names, the env `-e` names, the permission
`--permission` names and the preference `--prefer` names, in a new worktree under `--worktree`, and
remembering its setup for the workspace under `--remember`, each where it is given.

**3.2.2** Without `-a`, `hmz chat start` MUST use the chat agent the workspace remembers (Section
6.1.9 of [DAEMON-SETTINGS]), and MUST refuse where none is remembered, and with `--no-folder`, saying `No
agent is remembered for this folder; name one with `-a`.` Without `--remember` it MUST NOT change
the remembered setup of any workspace.

**3.2.3** `hmz chat say` MUST say `<message>` to the chat as its next line (Section 3.1.2). A
`<message>` of white space alone MUST be refused before anything is asked of the daemon, saying `The
message is empty; a turn starts with something said.`

**3.2.4** Unless `--detach` is given, `start` and `say` MUST then follow the chat as one more
interface following its host (Section 2.2.4 of [CONCEPTS]) until the turn is done, the chat has ended or
its host has gone. The turn is done once the line has been taken -- a turn opened or answered after
it, or the chat asked for its next line -- and the chat is between turns. `say` MUST NOT take for
the turn anything the chat said before the line was taken.

**3.2.5** Once the turn is done, a command that started the chat's host -- `start`, and `say` to a
chat no host held -- MUST end the chat there with an empty next message (Section 17.5.4 of [DAEMON-AGENTS])
and MUST wait, for at most 10 seconds, until no host holds the chat. `say` to a chat a host held
already MUST leave that host as it is.

**3.2.6** Without `--json` and `--events`, `start` and `say` MUST draw the turn on standard error
and write its answer to standard output as `hmz exec` does (Section 8.1 of [HMZ-EXEC]); what a `!`
command the chat ran printed MUST be written to standard output, and what the chat says beside an
answer -- why it refused a line, that its conversation is a new one -- to standard error. `start`
MUST first write `Chat <id>` to standard error once the daemon has started the chat.

**3.2.7** A `!` command the chat ran MUST be drawn as the line `! <command>` on standard error, then
what it wrote to its standard output on standard output, what it wrote to its standard error on
standard error, and, where it exited with a status other than 0, `exit <status>` on standard error.

### 3.3. Exit of `start` and `say`

**3.3.1** `start` and `say` MUST exit with status 0 once the turn is done, or the chat ended without
failing.

**3.3.2** Where the turn failed -- a `failed` event, an ending of `failed` or `crashed`, or a host
that went -- they MUST exit with status 1 and MUST write what the harness said, else why the chat
ended, else `The turn failed.`: as Section 3.9.7 of [HMZ] states of a refusal without `--json`, and
with it as the document `{"error": {"code": 0, "message"}, "chat", "workspace", "slot"}` (Section
17.5.5 of [DAEMON-AGENTS]).

**3.3.3** What the daemon refuses MUST be written and exit as Section 3.9.8 of [HMZ] states; where
the session with the daemon ends while the turn is followed, or while they wait on the daemon, they
MUST exit with status 3 as Section 3.9.8 of [HMZ] states for a daemon that cannot be reached.

**3.3.4** `start` and `say` MUST NOT stop a turn: `hmz chat stop` does.

**3.3.5** On `SIGINT`, `SIGTERM` or `SIGHUP`, `start` and `say` MUST leave the chat to its host
(Section 11.13 of [TUI]), ending no host, and exit with status 128 plus the number of the signal:
129 for `SIGHUP`, 130 for `SIGINT` and 143 for `SIGTERM`; a signal ignored when the command started
MUST stay ignored.

### 3.4. The chats written down

**3.4.1** `hmz chat list` MUST list the chats of the workspace -- of every workspace under `--all`
--, the archived ones alone under `--archived`, those `-q` matches where it is given, at most
`--limit` of them after skipping `--offset`, and MUST write one line per chat, in the daemon's
order, newest first: its id, its `state` and its title with white space runs collapsed and cut to 60
characters, the 60th being `…` where it is cut, in columns.

**3.4.2** `hmz chat show <chat>` MUST read the chat, with its trace under `--trace`, and MUST write
one line per field that says something -- neither `null`, `""`, `[]` nor `{}` -- its name and its
value, white space runs collapsed and a boolean, list or object as JSON, in columns: `id`, `title`,
`state`, `agent`, `model`, `permission`, `env`, `workdir`, `workspace`, `began`, `updated`,
`archived`, `slot`, `prefer`, `forked`, `adopted` and `task`; then, under `--trace`, for each
session of the trace an empty line, a line of its agent and its key, and the name of each of its
actions on a line of its own, indented by two spaces.

**3.4.3** `rename` MUST give the chat `<title>`, `archive` and `unarchive` MUST archive and
unarchive it, and `agent` MUST carry it on with `<agent>`, of the chat's own harness and account;
each MUST write the chat's line as Section 3.4.1 states it, as the chat then stands.

**3.4.4** `hmz chat fork <chat>` MUST fork the chat, making a new chat that goes on from its turns,
and write the id of the new chat.

**3.4.5** `hmz chat delete <chat>` MUST delete the chat and its harness sessions, and write nothing
to standard output without `--json`. It MUST first ask as Section 3.9.11 of [HMZ] states, with the
question `Delete <line>? It cannot be brought back.`, `<line>` being the chat's line of Section
3.4.1, its cells joined by two spaces; where nobody can be asked it MUST NOT read the chat.

**3.4.6** `hmz chat backup <chat>` MUST queue a backup of the chat, to each `--to` where any is
given and otherwise to the targets the chat was started with, MUST NOT wait for the backup, and MUST
write each target the backup was queued for, a line apiece.

### 3.5. A chat where it is held

**3.5.1** `hmz chat stop <chat>` MUST stop the chat's open turn, leaving it between turns, and write
`Stopped`.

**3.5.2** `hmz chat set <chat>` MUST set the chat's permission to `--permission`, from its next
turn, and its preference to `--prefer`, each where it is given, and MUST write the chat's
`permission`, `prefer` and `prefer_from` as they then are, a line apiece of its name and its value,
leaving out one that is `null`.

**3.5.3** `hmz chat move <chat> <env>` MUST move the chat to `<env>` where a host holds it, and
where no host holds it MUST carry the chat on in that env with nothing said; it MUST then write the
env the chat works in.

**3.5.4** `hmz chat commands <chat>` MUST write one line per entry of the chat's catalogue (Section
17.10 of [DAEMON-AGENTS]): its sigil and name, its `source` and its `about` with white space runs collapsed, in
columns.

### 3.6. Harness sessions

**3.6.1** `hmz chat harness list` MUST list the harness sessions of the workspace (Section 17.12 of
[DAEMON-AGENTS]), last written first, at most `--limit` of them after skipping `--offset`, and MUST write one
line per session: its harness, its id, when it was last written and its title, collapsed and cut as
a chat's is, in columns.

**3.6.2** `hmz chat harness show <harness> <session>` MUST read the session, with its trace under
`--trace`, and MUST write its `id`, `harness`, `title`, `workspace`, `model`, `began`, `updated` and
`continuable` as Section 3.4.2 writes the fields of a chat, then its trace as Section 3.4.2 states.

**3.6.3** `hmz chat harness adopt <harness> <session>` MUST adopt the session as a new chat of the
workspace, with the agent `-a` names where it is given, leaving the session as it is, and write the
id of the new chat.

## 4. OPTIONS

### 4.1. `hmz chat`

#### 4.1.1. `-h`, `--help`

**4.1.1.1** `-h` and `--help`, and `hmz chat` with nothing after it, MUST make the group write its
help to standard output and exit with status 0, as Section 3.4.1 of [HMZ] states.

### 4.2. `hmz chat start`

#### 4.2.1. `-a`, `--agent` `<agent>`

**4.2.1.1** `-a` and `--agent` MUST be the same option, naming the agent to talk to.

#### 4.2.2. `-e`, `--env` `<env>`

**4.2.2.1** `-e` and `--env` MUST be the same option, naming the env the agent works in; where it is
absent, the folder itself.

#### 4.2.3. `-w`, `--workspace` `<dir>`

**4.2.3.1** `-w` and `--workspace` MUST be the same option and MUST name the workspace the command
is about, as Section 3.9.12 of [HMZ] states of `-w`.

#### 4.2.4. `--no-folder`

**4.2.4.1** With `--no-folder`, `hmz chat start` MUST start the chat in a folderless workspace made
for it alone. `--no-folder` with `--worktree` MUST be refused before anything is asked of the
daemon, saying `A worktree needs a folder`.

#### 4.2.5. `--worktree`

**4.2.5.1** `--worktree` MUST start the chat in a new git worktree of the folder.

#### 4.2.6. `--permission` `<permission>`

**4.2.6.1** `--permission` MUST be the permission the agent works with; where it is absent,
`workspace-write`.

#### 4.2.7. `--prefer` `<prefer>`

**4.2.7.1** `--prefer` MUST be `native` or `flow`: which one a `$name` line runs where both a skill
of the harness (`native`) and a flow (`flow`) have that name.

#### 4.2.8. `--remember`

**4.2.8.1** `--remember` MUST have the workspace remember the agent, so that the next chat started
there without `-a` uses it.

#### 4.2.9. `--detach`

**4.2.9.1** With `--detach`, `start` and `say` MUST return once the line is said, following no host
and ending none; without `--json` they MUST write the chat's id to standard output.

#### 4.2.10. `--events`

**4.2.10.1** With `--events`, `start` and `say` MUST write each history record of the turn to
standard output as it arrives, one JSON object a line, then the document of Section 8.1.1 as the
last line, and MUST otherwise behave as with `--json`; this is the one exception to what Section
3.9.6 of [HMZ] states of `--json`.

#### 4.2.11. `--json`

**4.2.11.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.2.12. `--daemon` `<name>`

**4.2.12.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.2.13. `--no-color`

**4.2.13.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.2.14. `-h`, `--help`

**4.2.14.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.3. `hmz chat say`

#### 4.3.1. `--detach`

**4.3.1.1** `--detach` MUST act as Section 4.2.9.1 states.

#### 4.3.2. `--events`

**4.3.2.1** `--events` MUST act as Section 4.2.10.1 states.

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


### 4.4. `hmz chat list`

#### 4.4.1. `-w`, `--workspace` `<dir>`

**4.4.1.1** `-w` and `--workspace` MUST name the workspace whose chats are listed, as Section
4.2.3.1 states.

#### 4.4.2. `--all`

**4.4.2.1** `--all` MUST list the chats of every workspace.

#### 4.4.3. `--archived`

**4.4.3.1** `--archived` MUST list the archived chats in place of the others.

#### 4.4.4. `-q`, `--search` `<text>`

**4.4.4.1** `-q` and `--search` MUST be the same option, listing only the chats whose title, first
message or id contains `<text>`.

#### 4.4.5. `--limit` `<n>`

**4.4.5.1** `--limit` MUST be the most chats listed, up to 200.

#### 4.4.6. `--offset` `<n>`

**4.4.6.1** `--offset` MUST be the number of the newest chats skipped.

#### 4.4.7. `--json`

**4.4.7.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.4.8. `--daemon` `<name>`

**4.4.8.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.4.9. `--no-color`

**4.4.9.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.4.10. `-h`, `--help`

**4.4.10.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.5. `hmz chat show`

#### 4.5.1. `--trace`

**4.5.1.1** `--trace` MUST also read and write what was said and done in the chat, read from its
logs.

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


### 4.6. `hmz chat rename`

#### 4.6.1. `--json`

**4.6.1.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.6.2. `--daemon` `<name>`

**4.6.2.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.6.3. `--no-color`

**4.6.3.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.6.4. `-h`, `--help`

**4.6.4.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.7. `hmz chat fork`

#### 4.7.1. `--json`

**4.7.1.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.7.2. `--daemon` `<name>`

**4.7.2.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.7.3. `--no-color`

**4.7.3.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.7.4. `-h`, `--help`

**4.7.4.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.8. `hmz chat archive`

#### 4.8.1. `--json`

**4.8.1.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.8.2. `--daemon` `<name>`

**4.8.2.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.8.3. `--no-color`

**4.8.3.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.8.4. `-h`, `--help`

**4.8.4.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.9. `hmz chat unarchive`

#### 4.9.1. `--json`

**4.9.1.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.9.2. `--daemon` `<name>`

**4.9.2.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.9.3. `--no-color`

**4.9.3.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.9.4. `-h`, `--help`

**4.9.4.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.10. `hmz chat delete`

#### 4.10.1. `-y`, `--yes`

**4.10.1.1** `-y` and `--yes` MUST be the same option, and MUST act as Section 3.9.11 of [HMZ]
states of `-y`.

#### 4.10.2. `--json`

**4.10.2.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.10.3. `--daemon` `<name>`

**4.10.3.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.10.4. `--no-color`

**4.10.4.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.10.5. `-h`, `--help`

**4.10.5.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.11. `hmz chat stop`

#### 4.11.1. `--json`

**4.11.1.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.11.2. `--daemon` `<name>`

**4.11.2.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.11.3. `--no-color`

**4.11.3.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.11.4. `-h`, `--help`

**4.11.4.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.12. `hmz chat set`

#### 4.12.1. `--permission` `<permission>`

**4.12.1.1** `--permission` MUST be the permission the agent works with from the chat's next turn.

#### 4.12.2. `--prefer` `<prefer>`

**4.12.2.1** `--prefer` MUST be read as Section 4.2.7.1 states.

#### 4.12.3. `--json`

**4.12.3.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.12.4. `--daemon` `<name>`

**4.12.4.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.12.5. `--no-color`

**4.12.5.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.12.6. `-h`, `--help`

**4.12.6.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.13. `hmz chat move`

#### 4.13.1. `--json`

**4.13.1.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.13.2. `--daemon` `<name>`

**4.13.2.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.13.3. `--no-color`

**4.13.3.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.13.4. `-h`, `--help`

**4.13.4.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.14. `hmz chat agent`

#### 4.14.1. `--json`

**4.14.1.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.14.2. `--daemon` `<name>`

**4.14.2.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.14.3. `--no-color`

**4.14.3.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.14.4. `-h`, `--help`

**4.14.4.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.15. `hmz chat commands`

#### 4.15.1. `--json`

**4.15.1.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.15.2. `--daemon` `<name>`

**4.15.2.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.15.3. `--no-color`

**4.15.3.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.15.4. `-h`, `--help`

**4.15.4.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.16. `hmz chat backup`

#### 4.16.1. `--to` `<target>`

**4.16.1.1** `--to`, accepted more than once, MUST name a backup target to back up to.

#### 4.16.2. `--json`

**4.16.2.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.16.3. `--daemon` `<name>`

**4.16.3.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.16.4. `--no-color`

**4.16.4.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.16.5. `-h`, `--help`

**4.16.5.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.17. `hmz chat harness`

#### 4.17.1. `-h`, `--help`

**4.17.1.1** `-h` and `--help`, and `hmz chat harness` with nothing after it, MUST make the group
write its help to standard output and exit with status 0, as Section 3.4.1 of [HMZ] states.

### 4.18. `hmz chat harness list`

#### 4.18.1. `-w`, `--workspace` `<dir>`

**4.18.1.1** `-w` and `--workspace` MUST name the folder the harness sessions worked in, as Section
4.2.3.1 states.

#### 4.18.2. `--limit` `<n>`

**4.18.2.1** `--limit` MUST be the most sessions listed, up to 200.

#### 4.18.3. `--offset` `<n>`

**4.18.3.1** `--offset` MUST be the number of the last written sessions skipped.

#### 4.18.4. `--json`

**4.18.4.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.18.5. `--daemon` `<name>`

**4.18.5.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.18.6. `--no-color`

**4.18.6.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.18.7. `-h`, `--help`

**4.18.7.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.19. `hmz chat harness show`

#### 4.19.1. `-w`, `--workspace` `<dir>`

**4.19.1.1** `-w` and `--workspace` MUST name the folder the harness session worked in, as Section
4.2.3.1 states.

#### 4.19.2. `--trace`

**4.19.2.1** `--trace` MUST also read and write what was said and done in the harness session, read
from its logs.

#### 4.19.3. `--json`

**4.19.3.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.19.4. `--daemon` `<name>`

**4.19.4.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.19.5. `--no-color`

**4.19.5.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.19.6. `-h`, `--help`

**4.19.6.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.20. `hmz chat harness adopt`

#### 4.20.1. `-w`, `--workspace` `<dir>`

**4.20.1.1** `-w` and `--workspace` MUST name the folder the harness session worked in, and of which
the new chat is, as Section 4.2.3.1 states.

#### 4.20.2. `-a`, `--agent` `<agent>`

**4.20.2.1** `-a` and `--agent` MUST be the same option, naming an agent of the session's harness to
go on with; where it is absent, the session's own model.

#### 4.20.3. `--json`

**4.20.3.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.20.4. `--daemon` `<name>`

**4.20.4.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.20.5. `--no-color`

**4.20.5.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.20.6. `-h`, `--help`

**4.20.6.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


## 5. EXIT STATUS

| Status | Condition |
| --- | --- |
| 0 | the command did what was asked; of `start` and `say`, the turn is done or the chat ended without failing |
| 1 | the daemon refused, the command refused, or the answer to `delete` was not yes; of `start` and `say`, the turn failed |
| 2 | a usage error |
| 3 | the daemon cannot be reached, did not answer in time, or went away under a call |
| 129 | `start` or `say` was ended by `SIGHUP`; the chat goes on |
| 130 | the command was interrupted; of `start` and `say`, by `SIGINT`, the chat going on |
| 143 | `start` or `say` was ended by `SIGTERM`; the chat goes on |

**5.1** Every command of `hmz chat` MUST exit as Section 3.9.8 of [HMZ] states for every declared
command, with no other status; `start` and `say` MUST exit as Section 3.3.1 to Section 3.3.5 state,
and they alone MUST exit with status 129 or 143.

## 6. ENVIRONMENT

| Variable | Effect |
| --- | --- |
| `NO_COLOR`, `FORCE_COLOR`, `TERM` | whether escapes are written (Section 3.5.1 of [CLI-RUNTIME]) |

## 7. FILES

| Path | Read or written | Clause |
| --- | --- | --- |
| `<mdir>/daemon.sock` | connected to, to reach this machine's daemon | Section 6.1.1 of [CLI-RUNTIME] |

## 8. STANDARD STREAMS

### 8.1. The document of a turn

**8.1.1** With `--json`, `start` and `say` MUST write the one document of the following table,
`slot` being the name of the host that held the chat and `answer` what the last `result` of the turn
said, `""` for none.

| Field | Type | Holds |
| --- | --- | --- |
| `chat` | string | the chat's id; also present beside `error` where the turn failed |
| `workspace` | string | the folder the chat is of, as an absolute path |
| `slot` | string | the `slot` of the host that held the chat |
| `answer` | string | what the agent answered; `""` with `--detach` |
| `notes` | list | what the chat said beside the answer, why it refused the message among them |
| `detached` | boolean | whether `--detach` was given |

### 8.2. The other documents

**8.2.1** Under `--json` each other command MUST write one document, with the fields of the
following tables.

A chat, the document of `rename`, `archive`, `unarchive` and `agent` as the chat then stands, and
each of `chats[]` of `list`:

| Field | Type | Holds |
| --- | --- | --- |
| `id` | string | the chat's id |
| `title` | string | the chat's title |
| `state` | string | `turn` while the agent works, `asking` while it waits for an answer, `going` while a host holds the chat between turns, `failed`, or `resting` |
| `agent` | string | the chat's agent, written `HARNESS[@ACCOUNT]/MODEL[:EFFORT]` |
| `model` | string | the model the agent runs |
| `permission` | string | `read-only`, `workspace-write` or `danger-full-access` |
| `env` | string | the env the agent works in, written `BACKEND[@RUNTIME][/DIRECTORY]` |
| `workdir` | string | the directory the agent works in |
| `workspace` | string | the folder the chat is of, as an absolute path |
| `folderless` | boolean | whether the chat is of no folder |
| `slot` | string | the `slot` of the host that holds the chat, `""` where none does |
| `asking` | list | the questions the agent asked and waits on |
| `began` | string | when the chat started, ISO 8601 |
| `updated` | string | when the chat was last written, ISO 8601 |
| `archived` | boolean | whether the chat is archived |
| `spent` | object | what the chat has used: tokens, and cost where priced |

`list`, besides `chats`, the chats listed, newest first:

| Field | Type | Holds |
| --- | --- | --- |
| `total` | integer | the number of chats in all, beyond this page too |
| `offset` | integer | the number skipped |
| `limit` | integer | the most listed |

`show`, the fields of a chat and besides:

| Field | Type | Holds |
| --- | --- | --- |
| `at` | string | the directory the chat is written down in |
| `task` | string | the chat's first message, whole |
| `prefer` | string | `native` or `flow` where the chat sets it, `""` where it follows the settings |
| `forked` | string | the id of the chat this one was forked from, `""` for none |
| `adopted` | string | the harness session this chat continues, as `HARNESS:ID`, `""` for none |
| `agents` | list | the agents of the chat |
| `sessions` | list | the harness sessions the chat opened |
| `earlier` | integer | the number of its harness sessions opened before the chat was last carried on |
| `backup` | list | the backup targets the chat was started with |
| `backed` | object | how each backup of the chat went, by target |
| `trace` | list | with `--trace`, what each harness session said and did |

`fork` and `harness adopt`: `{"chat": <id>}`, the new chat's id. `delete`: `{"deleted": <id>}`.
`stop`: `{"stopped": <id>}`. `backup`: `{"queued": [<target>]}`. `move`: `{"chat", "env"}`, the
env being the one the chat works in from then on.

`set`, and `commands` besides `entries` and `listed`:

| Field | Type | Holds |
| --- | --- | --- |
| `chat` | string | the chat's id; of `set` alone |
| `permission` | string \| null | the permission the agent works with, or `null` for an Ai-chan chat |
| `prefer` | string | what a `$name` both a skill and a flow answer to runs: `native` or `flow` |
| `prefer_from` | string | `chat` where the chat sets it itself, `settings` where it follows the settings |

`commands`:

| Field | Type | Holds |
| --- | --- | --- |
| `entries` | list | what a line can start with |
| `entries[].sigil` | string | `/`, `$`, `!` or `@` |
| `entries[].name` | string | the name after the sigil |
| `entries[].about` | string | what it does |
| `entries[].how` | string | how hmz serves an entry of the harness: `pass`, `call`, `emulate` or `refuse`; `""` for the others |
| `entries[].source` | string | `native` for the harness's own, `hmz` for a command of hmz, `flow` for a flow |
| `listed` | boolean | whether the list is everything the harness lists, which it is once the chat has taken a turn |

A harness session, of `harness show` and of each of `sessions[]` of `harness list`; `harness list`
holds `total`, `offset` and `limit` besides, as `list` does:

| Field | Type | Holds |
| --- | --- | --- |
| `id` | string | the id the harness gave the session |
| `harness` | string | the harness that ran it |
| `title` | string | the first line the person said in it |
| `workspace` | string | the folder it worked in |
| `model` | string | the model it last ran on, `""` where its log gives none |
| `began` | string | when it started, ISO 8601 |
| `updated` | string | when its log was last written, ISO 8601 |
| `continuable` | boolean | whether `hmz chat harness adopt` can continue it in a chat |
| `trace` | list | of `harness show` with `--trace`, what was said and done in the session |

## 9. EXAMPLES

```text
hmz chat start -a claude/claude-haiku-4-5 "What does charge() do?"
id=$(hmz chat start --json -a codex/gpt-5.2:high "Fix the failing test" | jq -r .chat)
hmz chat say --events "$id" "Now run the linter"
hmz chat list --all --json | jq -r '.chats[] | select(.state == "turn") | .id'
hmz chat show "$id" --trace
hmz chat delete --yes "$id"
hmz chat set "$id" --permission read-only
hmz chat move "$id" ssh@gpu-box/srv/repo
hmz chat harness adopt claude 7c1d0f5e
```

## 10. SEE ALSO

[hmz(1)](hmz.1.md), [hmz-exec(1)](hmz-exec.1.md), [hmz-env(1)](hmz-env.1.md),
[hmz-hosts(1)](hmz-hosts.1.md), [hmz-backup(1)](hmz-backup.1.md)

## 11. REFERENCES

- **[HMZ]** "The Humanize Protocol: the program `hmz`", [`hmz.1.md`](hmz.1.md).
- **[HMZ-EXEC]** "The Humanize Protocol: the command `hmz exec`", [`hmz-exec.1.md`](hmz-exec.1.md).
- **[CLI-RUNTIME]** "The Humanize Protocol: Command-Line Runtime", [`runtime.md`](runtime.md).
- **[CONCEPTS]** "The Humanize Protocol: Concepts", [`../concepts.md`](../concepts.md).
- **[DAEMON-AGENTS]** "The Humanize Protocol: Agents, Accounts, Chats and Ai-chan in the Daemon", [`../daemon/agents.md`](../daemon/agents.md).
- **[DAEMON-SETTINGS]** "The Humanize Protocol: Daemon Settings", [`../daemon/settings.md`](../daemon/settings.md).
- **[TUI]** "The Humanize Protocol: Terminal Interface", [`../tui/tui.md`](../tui/tui.md).
