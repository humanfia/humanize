# hmz-env(1)

The Humanize Protocol: the command `hmz env`. Normative; cited by the tag [HMZ-ENV]. The
conventions of every page of protocol/cli/ are those of Section 3.1 of [HMZ].

## 1. NAME

hmz-env - work in the environments of a chat or an epic: their files, git and terminals

## 2. SYNOPSIS

```text
hmz env [-h | --help]
hmz env list [<host>] [<common>]
hmz env ls [<path>] [<host>] [--env <env>] [<common>]
hmz env stat <path> [<host>] [--env <env>] [<common>]
hmz env cat <path> [--offset <n>] [--length <n>] [<host>] [--env <env>] [<common>]
hmz env find [<name>] [--limit <n>] [<host>] [--env <env>] [<common>]
hmz env search <query> [--regex] [--case] [--glob <glob>] [--limit <n>] [<host>] [--env <env>]
               [<common>]
hmz env write <path> [--from <file>] [--if-match <etag>] [<host>] [--env <env>] [<common>]
hmz env mkdir <path> [<host>] [--env <env>] [<common>]
hmz env mv <path> <to> [<host>] [--env <env>] [<common>]
hmz env rm <path> [-y] [<host>] [--env <env>] [<common>]
hmz env exec [--seconds <n>] [--env <role>] [<host>] [<common>] -- <argv>...
hmz env git [-h | --help]
hmz env git status [<host>] [--env <env>] [<common>]
hmz env git diff [<path>...] [--staged] [<host>] [--env <env>] [<common>]
hmz env git log [--limit <n>] [<host>] [--env <env>] [<common>]
hmz env git stage (<path>... | -A) [<host>] [--env <env>] [<common>]
hmz env git unstage (<path>... | -A) [<host>] [--env <env>] [<common>]
hmz env git discard (<path>... | -A) [-y] [<host>] [--env <env>] [<common>]
hmz env git commit -m <text> [--amend] [-a] [<host>] [--env <env>] [<common>]
hmz env git snapshots [<host>] [--env <env>] [<common>]
hmz env git rewind <ref> [-y] [<host>] [--env <env>] [<common>]
hmz env term [-h | --help]
hmz env term open [--term <id>] [--cols <n>] [--rows <n>] [<host>] [--env <env>] [<common>]
hmz env term list [<host>] [--env <env>] [<common>]
hmz env term close <term> [<host>] [--env <env>] [<common>]
```

**2.1** `<host>` MUST stand for `[-w <dir>] [--slot <slot>] [--chat <id>]`, and `<common>` for the
options every declared command takes, `--json`, `--daemon <name>` and `--no-color`, and for `-h` and
`--help` (Section 3.9.5 of [HMZ]).

**2.2** `<path>` and `<to>` MUST be paths in the environment, relative to its working directory or
absolute; of `hmz env git`, paths relative to the top of the repository as `hmz env git status`
writes them. `<n>` MUST be a decimal integer, `<ref>` a snapshot ref as `hmz env git snapshots`
writes it, and `<term>` a terminal's id as `hmz env term list` writes it.

## 3. DESCRIPTION

### 3.1. The group

**3.1.1** `hmz env` MUST be a group of declared commands (Section 3.9.2 of [HMZ]) with the summary
`work in the environments of a chat or an epic: their files, git and terminals`, holding `list`,
`ls`, `stat`, `cat`, `find`, `search`, `write`, `mkdir`, `mv`, `rm`, `exec`, `git` and `term` in
this order; `hmz env git`, holding `status`, `diff`, `log`, `stage`, `unstage`, `discard`, `commit`,
`snapshots` and `rewind`, and `hmz env term`, holding `open`, `list` and `close`, MUST be groups
under it.

**3.1.2** Every command of `hmz env` MUST take `-w`/`--workspace <dir>`, `--slot <slot>` and
`--chat <id>`, which name a host (Section 2.6.6 of [CORE]): the host of `--slot` in the workspace
`--workspace`, the working directory where `--workspace` is absent and the workspace's own host
where `--slot` is absent; or, with `--chat`, the host that chat is going on, whatever `--workspace`
and `--slot` say. `--workspace` MUST be read as Section 3.9.12 of [HMZ] states of `-w`.

**3.1.3** Every command of `hmz env` but `list` and `exec` MUST take `--env <env>`, and MUST work in
the environment of the host whose `id` is `<env>`, else whose `chain` is, else whose `role` is;
where `--env` is absent, in the first environment that is available and open, else the first. It
MUST fail as a refusal does (Section 3.9.8 of [HMZ]), with status 1, with
`There is no environment <env>.` where none is so named, and with `No environment is open here yet.`
where the host lists none.

### 3.2. Reaching an environment

**3.2.1** A command of `hmz env` other than `exec` MUST attach to its host as one more interface
following it (Section 2.6.2 of [CORE]), without the history kept, and MUST let go of it before it
exits.

**3.2.2** Such a command MUST NOT start a host: where the daemon holds no such host it MUST fail
with the daemon's refusal, and for a chat no host holds with `This chat has folded away.`

**3.2.3** A command that finds the host listing no environment once attached MUST wait up to 2
seconds for the host to list one, before it reads the list as empty.

### 3.3. Environments and files

**3.3.1** `hmz env list` MUST write one line per environment of the host, in its order: its `id`,
`chain`, `backend`, `workdir`, its `caps` joined by commas, and `closed` where it is available and
not open or `unavailable` where it is not available.

**3.3.2** `hmz env ls [<path>]` MUST list the directory `<path>`, `.` where absent, and write one
line per entry in the daemon's order: `d` for a directory, `-` for a file, `l` for a link and `?`
otherwise; its size in bytes; when it last changed, in local time as `<YYYY>-<MM>-<DD> <hh>:<mm>`;
and its name, followed by `/` for a directory and by ` -> <target>` for a link.

**3.3.3** `hmz env stat <path>` MUST write the entry `<path>` as `ls` writes one, with its absolute
path for its name.

**3.3.4** `hmz env cat <path>` MUST write the bytes of the file to standard output and nothing else.
With neither `--offset` nor `--length` it MUST write the whole file, read in the parts its length
takes, and MUST read it again from its start where its `etag` changed between two of them; with
either, it MUST read the one part they name.

**3.3.5** `hmz env find [<name>]` MUST list at most `--limit` paths of the environment's files, and
MUST write those that contain `<name>`, compared without regard to case, one a line; every path
where `<name>` is absent. The files listed MUST be, in a git repository, those git tracks or does
not ignore, and elsewhere every file outside `.git` and `node_modules`.

**3.3.6** `hmz env search <query>` MUST search the environment's files for `<query>`, as a regular
expression under `--regex`, with regard to case under `--case`, in the files `--glob` matches, and
for at most `--limit` matches, each where given, and MUST write one line per match,
`<path>:<line>:<column>:<text>`.

**3.3.7** `hmz env write <path>` MUST write to `<path>` every byte of the file `--from` names on the
machine it is run on, or of standard input where `--from` is absent, refused where `--if-match` is
given, the empty value included, and is not the file's `etag`.

**3.3.8** `hmz env mkdir <path>` MUST make the directory `<path>`, with the directories above it,
and `hmz env mv <path> <to>` MUST move `<path>` to `<to>`.

**3.3.9** `hmz env rm <path>` MUST ask (Section 3.7.1) with the question `Delete <path>?`, and where
the answer is yes MUST delete it and everything under it.

**3.3.10** Each of `find`, `search`, `git status`, `git diff`, `git log`, `git snapshots`, `git
stage`, `git unstage`, `git discard` and `term list` that has nothing to write, and `list` of a host
with no environment, MUST, without `--json`, write to standard error the text Section 8.1.2 gives
it; `find` and `search` MUST instead write there `There are more results than shown; raise `--limit`
to see them.` where `truncated` is `true`.

### 3.4. `hmz env exec`

**3.4.1** `hmz env exec -- <argv>...` MUST run `<argv>` in the environment of the host whose role
`--env` names, or where it is absent in that of the first role of the host, for at most `--seconds`
seconds, as its flow would run it. It MUST NOT attach to the host. Where the host lists no role it
MUST fail with `No environment is open here yet.`, and with `--chat` for a chat no host holds with
`This chat has folded away.`

**3.4.2** It MUST write what the command wrote to its standard output to standard output and what it
wrote to its standard error to standard error, the last 1048576 bytes of each, and nothing else.

**3.4.3** It MUST exit with status 0 where `code` is `0`, and with status 5 otherwise, `null`
included, with `--json` as without.

### 3.5. `hmz env git`

**3.5.1** Every command of `hmz env git` MUST work the git repository the environment's working
directory is in, and is refused in an environment that has no git.

**3.5.2** `hmz env git status` MUST read the git status of the environment's workdir and write: the
branch, or where there is none `<commit> (detached)` with the first seven characters of `head`, or
`No commits yet` where there is no `head`; then `<ahead> ahead of and <behind> behind <upstream>`,
or `No upstream branch` where there is no upstream; then one line per file, its `index` and
`worktree` characters and its path, `<orig> -> <path>` where it has `orig`.

**3.5.3** `hmz env git diff [<path>...]` MUST read, for each `<path>`, its text before and after its
change, the staged change where `--staged` is given; where no `<path>` is given, for each file of
the git status whose `worktree` is not `.`, or with `--staged` whose `index` is neither `.` nor `?`.
For each file it MUST write a unified diff of the two texts read as UTF-8, headed `--- a/<path>` and
`+++ b/<path>` with `/dev/null` for a side that does not exist, and for a binary file the line
`<path> is a binary file (<before>, <after>): there is no text to compare.` in its place, `<before>`
being `added` or `before <size>` and `<after>` being `deleted` or `after <size>`. A line of either
side MUST end at a line feed and nowhere else.

**3.5.4** A `<size>` MUST be written `<n> B` under 1000 bytes, and otherwise in `kB`, `MB` or `GB`
of 1000 of the unit below, with one decimal place, `GB` being the largest.

**3.5.5** `hmz env git log` MUST read at most `--limit` commits of the workdir, from the commit
checked out, newest first, and write one line per commit: the first seven characters of its `hash`,
its `date`, its `author` and its `subject`.

**3.5.6** `hmz env git stage`, `unstage` and `discard` MUST each take either paths or `-A`/`--all`,
and a line with both or with neither MUST be a usage error (Section 3.9.9 of [HMZ]), said
`name the paths to act on or pass `--all`, not both`. With `--all` the paths MUST be those of the
git status: for `stage` and `discard` each file whose `worktree` is not `.`, and for `unstage` each
whose `index` is neither `.` nor `?`. Each MUST stage, unstage or discard the changes to those
paths, and MUST do nothing with none; `unstage` MUST add to them the `orig` of each that has one, so
that a rename is unstaged whole. Each MUST write the paths, one a line.

**3.5.7** `hmz env git discard` MUST ask (Section 3.7.1), once it knows its paths and before it
discards anything, with `Discard the changes to <path>? This cannot be undone.` for one path, and
`Discard the changes to <count> files? This cannot be undone.` for more.

**3.5.8** `hmz env git commit -m <text>` MUST commit with the message `<text>`, amending the last
commit where `--amend` is given; with `-a`/`--all` it MUST first stage the paths `stage --all` would
stage, where there are any. It MUST write the new head.

**3.5.9** `hmz env git snapshots` MUST write the refs of the environment's snapshots, oldest first,
one a line.

**3.5.10** `hmz env git rewind <ref>` MUST ask (Section 3.7.1) with `Rewind this environment to
<ref>? Its working tree is reset to that snapshot: every change made since, committed or not, is
lost.`, and where the answer is yes MUST rewind the workdir to `<ref>`.

### 3.6. `hmz env term`

**3.6.1** `hmz env term open` MUST open a terminal in the environment, or come back to the terminal
`--term` names where given, `--cols` columns and `--rows` rows in size, each where absent the size
of the terminal it is run in, or 80 and 24 where it is run in none.

**3.6.2** Without `--json` it MUST then write what the terminal last showed and every byte the
terminal writes to standard output as they arrive, and MUST type what it reads from standard input
into the terminal, until the terminal exits. It MUST then write to standard error a carriage return,
a line feed and `[exited with status <status>]`, or `[exited]` where the terminal gave no status,
and exit with status 0. It MUST NOT close the terminal. Where typing into the terminal is refused it
MUST stop viewing it and fail with that refusal.

**3.6.3** Where standard input is a terminal it MUST be put in raw mode for as long, and put back as
it was after; the terminal MUST be resized whenever the terminal it is run in changes size; and `~`
followed by `.`, typed first after a carriage return or a line feed or first of all, MUST NOT be
typed into the terminal and MUST leave it running: the command MUST then stop viewing it, write to
standard error a carriage return, a line feed and `Terminal <term> is still running; `hmz env term
open --term <term>` comes back to it.`, and exit with status 0. A `~` so placed and followed by `~`
MUST be typed once, and one followed by anything else MUST be typed with what follows it.

**3.6.4** Where standard input is not a terminal, every byte of it MUST be typed as it is, and its
end MUST NOT end the command, which goes on writing until the terminal exits.

**3.6.5** Where `hmz env term open` is interrupted (`SIGINT`) while it views the terminal, it MUST
leave the terminal running and end as Section 3.6.3 states for `~.`, with status 0.

**3.6.6** With `--json` it MUST NOT view the terminal, and the terminal MUST be left running.

**3.6.7** `hmz env term list` MUST write one line per terminal of the environment: its id, its
title, its size as `<cols>x<rows>`, and `[exited]` where it is not alive.

**3.6.8** `hmz env term close <term>` MUST close the terminal `<term>`, which ends the shell running
in it.

### 3.7. Asking first

**3.7.1** `hmz env rm`, `hmz env git discard` and `hmz env git rewind` MUST ask first as Section
3.9.11 of [HMZ] states of every declared command that asks, and MUST exit with status 1, as Section
3.9.11 of [HMZ] states, where they are not answered yes.

## 4. OPTIONS

### 4.1. `hmz env`

#### 4.1.1. `-h`, `--help`

**4.1.1.1** `-h` and `--help`, and `hmz env` with nothing after it, MUST make the group write its
help to standard output and exit with status 0, as Section 3.4.1 of [HMZ] states.

### 4.2. `hmz env list`

#### 4.2.1. `-w`, `--workspace` `<dir>`

**4.2.1.1** `-w` and `--workspace` MUST be the same option, naming the workspace of the host as
Section 3.1.2 states.

#### 4.2.2. `--slot` `<slot>`

**4.2.2.1** `--slot` MUST name the `slot` of the host as Section 3.1.2 states.

#### 4.2.3. `--chat` `<id>`

**4.2.3.1** `--chat` MUST name the host as Section 3.1.2 states, whatever `--workspace` and `--slot`
say.


#### 4.2.4. `--json`

**4.2.4.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.2.5. `--daemon` `<name>`

**4.2.5.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.2.6. `--no-color`

**4.2.6.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.2.7. `-h`, `--help`

**4.2.7.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.3. `hmz env ls`

#### 4.3.1. `-w`, `--workspace` `<dir>`

**4.3.1.1** `-w` and `--workspace` MUST be the same option, naming the workspace of the host as
Section 3.1.2 states.

#### 4.3.2. `--slot` `<slot>`

**4.3.2.1** `--slot` MUST name the `slot` of the host as Section 3.1.2 states.

#### 4.3.3. `--chat` `<id>`

**4.3.3.1** `--chat` MUST name the host as Section 3.1.2 states, whatever `--workspace` and `--slot`
say.

#### 4.3.4. `--env` `<env>`

**4.3.4.1** `--env` MUST name the environment the command works in as Section 3.1.3 states.


#### 4.3.5. `--json`

**4.3.5.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.3.6. `--daemon` `<name>`

**4.3.6.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.3.7. `--no-color`

**4.3.7.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.3.8. `-h`, `--help`

**4.3.8.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.4. `hmz env stat`

#### 4.4.1. `-w`, `--workspace` `<dir>`

**4.4.1.1** `-w` and `--workspace` MUST be the same option, naming the workspace of the host as
Section 3.1.2 states.

#### 4.4.2. `--slot` `<slot>`

**4.4.2.1** `--slot` MUST name the `slot` of the host as Section 3.1.2 states.

#### 4.4.3. `--chat` `<id>`

**4.4.3.1** `--chat` MUST name the host as Section 3.1.2 states, whatever `--workspace` and `--slot`
say.

#### 4.4.4. `--env` `<env>`

**4.4.4.1** `--env` MUST name the environment the command works in as Section 3.1.3 states.


#### 4.4.5. `--json`

**4.4.5.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.4.6. `--daemon` `<name>`

**4.4.6.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.4.7. `--no-color`

**4.4.7.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.4.8. `-h`, `--help`

**4.4.8.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.5. `hmz env cat`

#### 4.5.1. `--offset` `<n>`

**4.5.1.1** `--offset` MUST be the byte reading starts at.

#### 4.5.2. `--length` `<n>`

**4.5.2.1** `--length` MUST be the most bytes read, at most 1048576.

#### 4.5.3. `-w`, `--workspace` `<dir>`

**4.5.3.1** `-w` and `--workspace` MUST be the same option, naming the workspace of the host as
Section 3.1.2 states.

#### 4.5.4. `--slot` `<slot>`

**4.5.4.1** `--slot` MUST name the `slot` of the host as Section 3.1.2 states.

#### 4.5.5. `--chat` `<id>`

**4.5.5.1** `--chat` MUST name the host as Section 3.1.2 states, whatever `--workspace` and `--slot`
say.

#### 4.5.6. `--env` `<env>`

**4.5.6.1** `--env` MUST name the environment the command works in as Section 3.1.3 states.


#### 4.5.7. `--json`

**4.5.7.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.5.8. `--daemon` `<name>`

**4.5.8.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.5.9. `--no-color`

**4.5.9.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.5.10. `-h`, `--help`

**4.5.10.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.6. `hmz env find`

#### 4.6.1. `--limit` `<n>`

**4.6.1.1** `--limit` MUST be the most files the environment lists, 20000 where it is absent.

#### 4.6.2. `-w`, `--workspace` `<dir>`

**4.6.2.1** `-w` and `--workspace` MUST be the same option, naming the workspace of the host as
Section 3.1.2 states.

#### 4.6.3. `--slot` `<slot>`

**4.6.3.1** `--slot` MUST name the `slot` of the host as Section 3.1.2 states.

#### 4.6.4. `--chat` `<id>`

**4.6.4.1** `--chat` MUST name the host as Section 3.1.2 states, whatever `--workspace` and `--slot`
say.

#### 4.6.5. `--env` `<env>`

**4.6.5.1** `--env` MUST name the environment the command works in as Section 3.1.3 states.


#### 4.6.6. `--json`

**4.6.6.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.6.7. `--daemon` `<name>`

**4.6.7.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.6.8. `--no-color`

**4.6.8.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.6.9. `-h`, `--help`

**4.6.9.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.7. `hmz env search`

#### 4.7.1. `--regex`

**4.7.1.1** `--regex` MUST make `<query>` a regular expression in place of literal text.

#### 4.7.2. `--case`

**4.7.2.1** `--case` MUST make the search match case; without it `a` also finds `A`.

#### 4.7.3. `--glob` `<glob>`

**4.7.3.1** `--glob` MUST restrict the search to the files whose path matches `<glob>`.

#### 4.7.4. `--limit` `<n>`

**4.7.4.1** `--limit` MUST be the most matches written, 2000 where it is absent.

#### 4.7.5. `-w`, `--workspace` `<dir>`

**4.7.5.1** `-w` and `--workspace` MUST be the same option, naming the workspace of the host as
Section 3.1.2 states.

#### 4.7.6. `--slot` `<slot>`

**4.7.6.1** `--slot` MUST name the `slot` of the host as Section 3.1.2 states.

#### 4.7.7. `--chat` `<id>`

**4.7.7.1** `--chat` MUST name the host as Section 3.1.2 states, whatever `--workspace` and `--slot`
say.

#### 4.7.8. `--env` `<env>`

**4.7.8.1** `--env` MUST name the environment the command works in as Section 3.1.3 states.


#### 4.7.9. `--json`

**4.7.9.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.7.10. `--daemon` `<name>`

**4.7.10.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.7.11. `--no-color`

**4.7.11.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.7.12. `-h`, `--help`

**4.7.12.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.8. `hmz env write`

#### 4.8.1. `--from` `<file>`

**4.8.1.1** `--from` MUST name a file of the machine the command is run on whose bytes are written;
where it is absent, standard input is read to its end.

#### 4.8.2. `--if-match` `<etag>`

**4.8.2.1** `--if-match` MUST make the write happen only where the file's `etag` is `<etag>`, as
`hmz env cat --json` wrote it; the empty value MUST make it happen only where there is no file yet.
A write refused so MUST leave the file as it was.

#### 4.8.3. `-w`, `--workspace` `<dir>`

**4.8.3.1** `-w` and `--workspace` MUST be the same option, naming the workspace of the host as
Section 3.1.2 states.

#### 4.8.4. `--slot` `<slot>`

**4.8.4.1** `--slot` MUST name the `slot` of the host as Section 3.1.2 states.

#### 4.8.5. `--chat` `<id>`

**4.8.5.1** `--chat` MUST name the host as Section 3.1.2 states, whatever `--workspace` and `--slot`
say.

#### 4.8.6. `--env` `<env>`

**4.8.6.1** `--env` MUST name the environment the command works in as Section 3.1.3 states.


#### 4.8.7. `--json`

**4.8.7.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.8.8. `--daemon` `<name>`

**4.8.8.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.8.9. `--no-color`

**4.8.9.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.8.10. `-h`, `--help`

**4.8.10.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.9. `hmz env mkdir`

#### 4.9.1. `-w`, `--workspace` `<dir>`

**4.9.1.1** `-w` and `--workspace` MUST be the same option, naming the workspace of the host as
Section 3.1.2 states.

#### 4.9.2. `--slot` `<slot>`

**4.9.2.1** `--slot` MUST name the `slot` of the host as Section 3.1.2 states.

#### 4.9.3. `--chat` `<id>`

**4.9.3.1** `--chat` MUST name the host as Section 3.1.2 states, whatever `--workspace` and `--slot`
say.

#### 4.9.4. `--env` `<env>`

**4.9.4.1** `--env` MUST name the environment the command works in as Section 3.1.3 states.


#### 4.9.5. `--json`

**4.9.5.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.9.6. `--daemon` `<name>`

**4.9.6.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.9.7. `--no-color`

**4.9.7.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.9.8. `-h`, `--help`

**4.9.8.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.10. `hmz env mv`

#### 4.10.1. `-w`, `--workspace` `<dir>`

**4.10.1.1** `-w` and `--workspace` MUST be the same option, naming the workspace of the host as
Section 3.1.2 states.

#### 4.10.2. `--slot` `<slot>`

**4.10.2.1** `--slot` MUST name the `slot` of the host as Section 3.1.2 states.

#### 4.10.3. `--chat` `<id>`

**4.10.3.1** `--chat` MUST name the host as Section 3.1.2 states, whatever `--workspace` and
`--slot` say.

#### 4.10.4. `--env` `<env>`

**4.10.4.1** `--env` MUST name the environment the command works in as Section 3.1.3 states.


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


### 4.11. `hmz env rm`

#### 4.11.1. `-y`, `--yes`

**4.11.1.1** `-y` and `--yes` MUST be the same option, and MUST act as Section 3.9.11 of [HMZ]
states of `-y`.

#### 4.11.2. `-w`, `--workspace` `<dir>`

**4.11.2.1** `-w` and `--workspace` MUST be the same option, naming the workspace of the host as
Section 3.1.2 states.

#### 4.11.3. `--slot` `<slot>`

**4.11.3.1** `--slot` MUST name the `slot` of the host as Section 3.1.2 states.

#### 4.11.4. `--chat` `<id>`

**4.11.4.1** `--chat` MUST name the host as Section 3.1.2 states, whatever `--workspace` and
`--slot` say.

#### 4.11.5. `--env` `<env>`

**4.11.5.1** `--env` MUST name the environment the command works in as Section 3.1.3 states.


#### 4.11.6. `--json`

**4.11.6.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.11.7. `--daemon` `<name>`

**4.11.7.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.11.8. `--no-color`

**4.11.8.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.11.9. `-h`, `--help`

**4.11.9.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.12. `hmz env exec`

#### 4.12.1. `--seconds` `<n>`

**4.12.1.1** `--seconds` MUST be the seconds the command runs at most before it is stopped, from 1
to 3600, 120 where it is absent.

#### 4.12.2. `--env` `<role>`

**4.12.2.1** `--env` MUST name the role of the environment the command runs in, as `hmz env list`
writes it.

#### 4.12.3. `-w`, `--workspace` `<dir>`

**4.12.3.1** `-w` and `--workspace` MUST be the same option, naming the workspace of the host as
Section 3.1.2 states.

#### 4.12.4. `--slot` `<slot>`

**4.12.4.1** `--slot` MUST name the `slot` of the host as Section 3.1.2 states.

#### 4.12.5. `--chat` `<id>`

**4.12.5.1** `--chat` MUST name the host as Section 3.1.2 states, whatever `--workspace` and
`--slot` say.


#### 4.12.6. `--json`

**4.12.6.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.12.7. `--daemon` `<name>`

**4.12.7.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.12.8. `--no-color`

**4.12.8.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.12.9. `-h`, `--help`

**4.12.9.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.13. `hmz env git`

#### 4.13.1. `-h`, `--help`

**4.13.1.1** `-h` and `--help`, and `hmz env git` with nothing after it, MUST make the group write
its help to standard output and exit with status 0, as Section 3.4.1 of [HMZ] states.

### 4.14. `hmz env git status`

#### 4.14.1. `-w`, `--workspace` `<dir>`

**4.14.1.1** `-w` and `--workspace` MUST be the same option, naming the workspace of the host as
Section 3.1.2 states.

#### 4.14.2. `--slot` `<slot>`

**4.14.2.1** `--slot` MUST name the `slot` of the host as Section 3.1.2 states.

#### 4.14.3. `--chat` `<id>`

**4.14.3.1** `--chat` MUST name the host as Section 3.1.2 states, whatever `--workspace` and
`--slot` say.

#### 4.14.4. `--env` `<env>`

**4.14.4.1** `--env` MUST name the environment the command works in as Section 3.1.3 states.


#### 4.14.5. `--json`

**4.14.5.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.14.6. `--daemon` `<name>`

**4.14.6.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.14.7. `--no-color`

**4.14.7.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.14.8. `-h`, `--help`

**4.14.8.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.15. `hmz env git diff`

#### 4.15.1. `--staged`

**4.15.1.1** `--staged` MUST make the command write what is staged, the index against the commit
checked out, in place of what is not, the working tree against the index.

#### 4.15.2. `-w`, `--workspace` `<dir>`

**4.15.2.1** `-w` and `--workspace` MUST be the same option, naming the workspace of the host as
Section 3.1.2 states.

#### 4.15.3. `--slot` `<slot>`

**4.15.3.1** `--slot` MUST name the `slot` of the host as Section 3.1.2 states.

#### 4.15.4. `--chat` `<id>`

**4.15.4.1** `--chat` MUST name the host as Section 3.1.2 states, whatever `--workspace` and
`--slot` say.

#### 4.15.5. `--env` `<env>`

**4.15.5.1** `--env` MUST name the environment the command works in as Section 3.1.3 states.


#### 4.15.6. `--json`

**4.15.6.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.15.7. `--daemon` `<name>`

**4.15.7.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.15.8. `--no-color`

**4.15.8.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.15.9. `-h`, `--help`

**4.15.9.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.16. `hmz env git log`

#### 4.16.1. `--limit` `<n>`

**4.16.1.1** `--limit` MUST be the most commits listed, 50 where it is absent.

#### 4.16.2. `-w`, `--workspace` `<dir>`

**4.16.2.1** `-w` and `--workspace` MUST be the same option, naming the workspace of the host as
Section 3.1.2 states.

#### 4.16.3. `--slot` `<slot>`

**4.16.3.1** `--slot` MUST name the `slot` of the host as Section 3.1.2 states.

#### 4.16.4. `--chat` `<id>`

**4.16.4.1** `--chat` MUST name the host as Section 3.1.2 states, whatever `--workspace` and
`--slot` say.

#### 4.16.5. `--env` `<env>`

**4.16.5.1** `--env` MUST name the environment the command works in as Section 3.1.3 states.


#### 4.16.6. `--json`

**4.16.6.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.16.7. `--daemon` `<name>`

**4.16.7.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.16.8. `--no-color`

**4.16.8.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.16.9. `-h`, `--help`

**4.16.9.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.17. `hmz env git stage`

#### 4.17.1. `-A`, `--all`

**4.17.1.1** `-A` and `--all` MUST be the same option, acting on every changed path as Section 3.5.6
states.

#### 4.17.2. `-w`, `--workspace` `<dir>`

**4.17.2.1** `-w` and `--workspace` MUST be the same option, naming the workspace of the host as
Section 3.1.2 states.

#### 4.17.3. `--slot` `<slot>`

**4.17.3.1** `--slot` MUST name the `slot` of the host as Section 3.1.2 states.

#### 4.17.4. `--chat` `<id>`

**4.17.4.1** `--chat` MUST name the host as Section 3.1.2 states, whatever `--workspace` and
`--slot` say.

#### 4.17.5. `--env` `<env>`

**4.17.5.1** `--env` MUST name the environment the command works in as Section 3.1.3 states.


#### 4.17.6. `--json`

**4.17.6.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.17.7. `--daemon` `<name>`

**4.17.7.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.17.8. `--no-color`

**4.17.8.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.17.9. `-h`, `--help`

**4.17.9.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.18. `hmz env git unstage`

#### 4.18.1. `-A`, `--all`

**4.18.1.1** `-A` and `--all` MUST be the same option, acting on every staged path as Section 3.5.6
states.

#### 4.18.2. `-w`, `--workspace` `<dir>`

**4.18.2.1** `-w` and `--workspace` MUST be the same option, naming the workspace of the host as
Section 3.1.2 states.

#### 4.18.3. `--slot` `<slot>`

**4.18.3.1** `--slot` MUST name the `slot` of the host as Section 3.1.2 states.

#### 4.18.4. `--chat` `<id>`

**4.18.4.1** `--chat` MUST name the host as Section 3.1.2 states, whatever `--workspace` and
`--slot` say.

#### 4.18.5. `--env` `<env>`

**4.18.5.1** `--env` MUST name the environment the command works in as Section 3.1.3 states.


#### 4.18.6. `--json`

**4.18.6.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.18.7. `--daemon` `<name>`

**4.18.7.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.18.8. `--no-color`

**4.18.8.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.18.9. `-h`, `--help`

**4.18.9.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.19. `hmz env git discard`

#### 4.19.1. `-A`, `--all`

**4.19.1.1** `-A` and `--all` MUST be the same option, acting on every changed path as Section 3.5.6
states.

#### 4.19.2. `-y`, `--yes`

**4.19.2.1** `-y` and `--yes` MUST be the same option, and MUST act as Section 3.9.11 of [HMZ]
states of `-y`.

#### 4.19.3. `-w`, `--workspace` `<dir>`

**4.19.3.1** `-w` and `--workspace` MUST be the same option, naming the workspace of the host as
Section 3.1.2 states.

#### 4.19.4. `--slot` `<slot>`

**4.19.4.1** `--slot` MUST name the `slot` of the host as Section 3.1.2 states.

#### 4.19.5. `--chat` `<id>`

**4.19.5.1** `--chat` MUST name the host as Section 3.1.2 states, whatever `--workspace` and
`--slot` say.

#### 4.19.6. `--env` `<env>`

**4.19.6.1** `--env` MUST name the environment the command works in as Section 3.1.3 states.


#### 4.19.7. `--json`

**4.19.7.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.19.8. `--daemon` `<name>`

**4.19.8.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.19.9. `--no-color`

**4.19.9.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.19.10. `-h`, `--help`

**4.19.10.1** `-h` and `--help` MUST make the command write its help to standard output and exit
with status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.20. `hmz env git commit`

#### 4.20.1. `-m`, `--message` `<text>`

**4.20.1.1** `-m` and `--message` MUST be the same option, the commit message; a line without it
MUST be a usage error.

#### 4.20.2. `--amend`

**4.20.2.1** `--amend` MUST amend the commit checked out in place of adding a new one.

#### 4.20.3. `-a`, `--all`

**4.20.3.1** `-a` and `--all` MUST be the same option, staging every change first, untracked files
included.

#### 4.20.4. `-w`, `--workspace` `<dir>`

**4.20.4.1** `-w` and `--workspace` MUST be the same option, naming the workspace of the host as
Section 3.1.2 states.

#### 4.20.5. `--slot` `<slot>`

**4.20.5.1** `--slot` MUST name the `slot` of the host as Section 3.1.2 states.

#### 4.20.6. `--chat` `<id>`

**4.20.6.1** `--chat` MUST name the host as Section 3.1.2 states, whatever `--workspace` and
`--slot` say.

#### 4.20.7. `--env` `<env>`

**4.20.7.1** `--env` MUST name the environment the command works in as Section 3.1.3 states.


#### 4.20.8. `--json`

**4.20.8.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.20.9. `--daemon` `<name>`

**4.20.9.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.20.10. `--no-color`

**4.20.10.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.20.11. `-h`, `--help`

**4.20.11.1** `-h` and `--help` MUST make the command write its help to standard output and exit
with status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.21. `hmz env git snapshots`

#### 4.21.1. `-w`, `--workspace` `<dir>`

**4.21.1.1** `-w` and `--workspace` MUST be the same option, naming the workspace of the host as
Section 3.1.2 states.

#### 4.21.2. `--slot` `<slot>`

**4.21.2.1** `--slot` MUST name the `slot` of the host as Section 3.1.2 states.

#### 4.21.3. `--chat` `<id>`

**4.21.3.1** `--chat` MUST name the host as Section 3.1.2 states, whatever `--workspace` and
`--slot` say.

#### 4.21.4. `--env` `<env>`

**4.21.4.1** `--env` MUST name the environment the command works in as Section 3.1.3 states.


#### 4.21.5. `--json`

**4.21.5.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.21.6. `--daemon` `<name>`

**4.21.6.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.21.7. `--no-color`

**4.21.7.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.21.8. `-h`, `--help`

**4.21.8.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.22. `hmz env git rewind`

#### 4.22.1. `-y`, `--yes`

**4.22.1.1** `-y` and `--yes` MUST be the same option, and MUST act as Section 3.9.11 of [HMZ]
states of `-y`.

#### 4.22.2. `-w`, `--workspace` `<dir>`

**4.22.2.1** `-w` and `--workspace` MUST be the same option, naming the workspace of the host as
Section 3.1.2 states.

#### 4.22.3. `--slot` `<slot>`

**4.22.3.1** `--slot` MUST name the `slot` of the host as Section 3.1.2 states.

#### 4.22.4. `--chat` `<id>`

**4.22.4.1** `--chat` MUST name the host as Section 3.1.2 states, whatever `--workspace` and
`--slot` say.

#### 4.22.5. `--env` `<env>`

**4.22.5.1** `--env` MUST name the environment the command works in as Section 3.1.3 states.


#### 4.22.6. `--json`

**4.22.6.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.22.7. `--daemon` `<name>`

**4.22.7.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.22.8. `--no-color`

**4.22.8.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.22.9. `-h`, `--help`

**4.22.9.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.23. `hmz env term`

#### 4.23.1. `-h`, `--help`

**4.23.1.1** `-h` and `--help`, and `hmz env term` with nothing after it, MUST make the group write
its help to standard output and exit with status 0, as Section 3.4.1 of [HMZ] states.

### 4.24. `hmz env term open`

#### 4.24.1. `--term` `<id>`

**4.24.1.1** `--term` MUST name a running terminal to come back to, by its id as `hmz env term list`
writes it; where it is absent a new terminal MUST be started.

#### 4.24.2. `--cols` `<n>`

**4.24.2.1** `--cols` MUST be the terminal's width in columns.

#### 4.24.3. `--rows` `<n>`

**4.24.3.1** `--rows` MUST be the terminal's height in rows.

#### 4.24.4. `-w`, `--workspace` `<dir>`

**4.24.4.1** `-w` and `--workspace` MUST be the same option, naming the workspace of the host as
Section 3.1.2 states.

#### 4.24.5. `--slot` `<slot>`

**4.24.5.1** `--slot` MUST name the `slot` of the host as Section 3.1.2 states.

#### 4.24.6. `--chat` `<id>`

**4.24.6.1** `--chat` MUST name the host as Section 3.1.2 states, whatever `--workspace` and
`--slot` say.

#### 4.24.7. `--env` `<env>`

**4.24.7.1** `--env` MUST name the environment the command works in as Section 3.1.3 states.


#### 4.24.8. `--json`

**4.24.8.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.24.9. `--daemon` `<name>`

**4.24.9.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.24.10. `--no-color`

**4.24.10.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.24.11. `-h`, `--help`

**4.24.11.1** `-h` and `--help` MUST make the command write its help to standard output and exit
with status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.25. `hmz env term list`

#### 4.25.1. `-w`, `--workspace` `<dir>`

**4.25.1.1** `-w` and `--workspace` MUST be the same option, naming the workspace of the host as
Section 3.1.2 states.

#### 4.25.2. `--slot` `<slot>`

**4.25.2.1** `--slot` MUST name the `slot` of the host as Section 3.1.2 states.

#### 4.25.3. `--chat` `<id>`

**4.25.3.1** `--chat` MUST name the host as Section 3.1.2 states, whatever `--workspace` and
`--slot` say.

#### 4.25.4. `--env` `<env>`

**4.25.4.1** `--env` MUST name the environment the command works in as Section 3.1.3 states.


#### 4.25.5. `--json`

**4.25.5.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.25.6. `--daemon` `<name>`

**4.25.6.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.25.7. `--no-color`

**4.25.7.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.25.8. `-h`, `--help`

**4.25.8.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


### 4.26. `hmz env term close`

#### 4.26.1. `-w`, `--workspace` `<dir>`

**4.26.1.1** `-w` and `--workspace` MUST be the same option, naming the workspace of the host as
Section 3.1.2 states.

#### 4.26.2. `--slot` `<slot>`

**4.26.2.1** `--slot` MUST name the `slot` of the host as Section 3.1.2 states.

#### 4.26.3. `--chat` `<id>`

**4.26.3.1** `--chat` MUST name the host as Section 3.1.2 states, whatever `--workspace` and
`--slot` say.

#### 4.26.4. `--env` `<env>`

**4.26.4.1** `--env` MUST name the environment the command works in as Section 3.1.3 states.


#### 4.26.5. `--json`

**4.26.5.1** `--json` MUST make the command write what Section 3.9.6 of [HMZ] states of `--json` for
every declared command.

#### 4.26.6. `--daemon` `<name>`

**4.26.6.1** `--daemon` MUST name the daemon the command asks, as Section 3.9.5 of [HMZ] states.

#### 4.26.7. `--no-color`

**4.26.7.1** `--no-color` MUST act as Section 3.9.5 of [HMZ] states for every declared command.

#### 4.26.8. `-h`, `--help`

**4.26.8.1** `-h` and `--help` MUST make the command write its help to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states, doing nothing else.


## 5. EXIT STATUS

| Status | Condition |
| --- | --- |
| 0 | the command did what was asked |
| 1 | the daemon refused; for `rm`, `git discard` and `git rewind`, or the answer was not yes |
| 2 | a usage error |
| 3 | the daemon cannot be reached, did not answer in time, or went away under a call |
| 5 | `hmz env exec` ran the command, which exited with a status other than 0 or was stopped at its time limit |
| 130 | the command was interrupted |

**5.1** Every command of `hmz env` MUST exit as Section 3.9.8 of [HMZ] states for every declared
command, with no other status but 5, which `hmz env exec` alone exits with (Section 3.4.3);
`hmz env term open` interrupted exits as Section 3.6.5 states.

## 6. ENVIRONMENT

| Variable | Effect |
| --- | --- |
| `NO_COLOR`, `FORCE_COLOR`, `TERM` | whether escapes are written (Section 3.6.1 of [ENVIRONMENT]) |

## 7. FILES

| Path | Read or written | Clause |
| --- | --- | --- |
| `<mdir>/daemon.sock` | connected to, to reach this machine's daemon | Section 7.6.1 of [FILES] |
| the file `--from` names, of `hmz env write` | read | none of [FILES]; Section 4 of this page |

## 8. STANDARD STREAMS

### 8.1. Text

**8.1.1** Without `--json`, `hmz env write` MUST write `Saved.`, `hmz env mkdir` `Created`, `hmz env
mv` `Renamed`, `hmz env rm` `Deleted`, `hmz env git rewind` `Rewound the environment to <ref>.` and
`hmz env term close` `Closed.`, each to standard output once it is done.

**8.1.2** The texts of Section 3.3.10 MUST be:

| Command | Text |
| --- | --- |
| `list` | `No environment is open here yet.` |
| `find` | `No matching files.` |
| `search` | `No results.` |
| `git status`, `git diff`, `git stage`, `git unstage`, `git discard` | `No changes.` |
| `git log` | `No commits yet.` |
| `git snapshots` | `No snapshots yet.` |
| `term list` | `No terminal is open here.` |

### 8.2. JSON

**8.2.1** Under `--json` each command MUST write one document, with the fields of the following
tables.

`hmz env list`:

| Field | Type | Holds |
| --- | --- | --- |
| `workspace` | string | the workspace of the host asked, as the daemon names it |
| `slot` | string | the `slot` of the host asked, `""` for the workspace's own host |
| `envs` | list | the environments, each root environment in the order of its roles and each derived one after the one it came from |
| `envs[].id` | string | the id the host knows the environment by, which `--env` takes |
| `envs[].role` | string | the environment role it fills in the flow |
| `envs[].chain` | string | its label: its role followed by each derivation that made it |
| `envs[].parent` | string \| null | the id of the environment it was derived from, or `null` for a root environment |
| `envs[].run` | integer | the number of the epic it belongs to |
| `envs[].backend` | string | its kind, `local`, `docker` or `ssh` among them |
| `envs[].provider` | string | the runtime it is on |
| `envs[].workdir` | string | its working directory, on its own machine |
| `envs[].available` | boolean | whether it can be reached at all |
| `envs[].open` | boolean | whether it is open; a closed one is listed and refuses every command |
| `envs[].caps` | list | what it serves, of `files`, `shell`, `bash`, `git`, `git_worktree`, `rewind`, `scratch` and `temp_clone` |
| `envs[].declared` | list | what its role declares in the flow, of the same names as `caps` |
| `envs[].facts` | object | `cpu`, `memory`, `gpu_count` and `gpu_memory` as found on its machine, each `null` where not found |

`hmz env ls`:

| Field | Type | Holds |
| --- | --- | --- |
| `path` | string | the path as given on the command line |
| `entries` | list | the entries of the directory, directories first and then by name |
| `entries[].name` | string | the entry's file name |
| `entries[].kind` | string | `file`, `dir`, `link` or `other` |
| `entries[].size` | integer | its size in bytes |
| `entries[].mtime` | number | when it last changed, in seconds since the Unix epoch |
| `entries[].target` | string \| null | where a link points, or `null` for what is not a link |

`hmz env stat`: `path`, the absolute path of the entry on the environment's machine, and `name`,
`kind`, `size`, `mtime` and `target` as an entry of `hmz env ls` holds them.

`hmz env cat`:

| Field | Type | Holds |
| --- | --- | --- |
| `path` | string | the path as given on the command line |
| `text` | string | what was read, as UTF-8, with U+FFFD for each byte that is not |
| `size` | integer | the size of the whole file in bytes |
| `mtime` | number | when the file last changed, in seconds since the Unix epoch |
| `etag` | string | the SHA-256 of the whole file, which `--if-match` takes |
| `eof` | boolean | whether what was read reaches the end of the file |

`hmz env find`:

| Field | Type | Holds |
| --- | --- | --- |
| `paths` | list | the paths found, relative to the working directory |
| `truncated` | boolean | whether the environment has more files than `--limit` let it list |

`hmz env search`:

| Field | Type | Holds |
| --- | --- | --- |
| `matches` | list | the matches found |
| `matches[].path` | string | the file, relative to the working directory |
| `matches[].line` | integer | the line number, counting from 1 |
| `matches[].column` | integer | the column the match starts at, counting from 1 |
| `matches[].text` | string | the line that matched |
| `truncated` | boolean | whether there were more matches than `--limit` |

`hmz env write`:

| Field | Type | Holds |
| --- | --- | --- |
| `path` | string | the path as given on the command line |
| `etag` | string | the file's new `etag` |
| `size` | integer | the number of bytes the file now holds |
| `mtime` | number | when it was written, in seconds since the Unix epoch |

`hmz env mkdir` and `hmz env rm`: `{"path": <path>}`, the path as given. `hmz env mv`: `{"path":
<path>, "to": <to>}`, each as given.

`hmz env exec`:

| Field | Type | Holds |
| --- | --- | --- |
| `code` | integer \| null | the command's exit status, or `null` where it was stopped at its time limit |
| `stdout` | string | the last 1048576 bytes the command wrote to standard output, as text |
| `stderr` | string | the last 1048576 bytes the command wrote to standard error, as text |

`hmz env git status`:

| Field | Type | Holds |
| --- | --- | --- |
| `root` | string | the top directory of the repository |
| `branch` | string \| null | the branch checked out, or `null` where none is |
| `head` | string \| null | the commit checked out, or `null` before the first commit |
| `upstream` | string \| null | the branch's upstream, or `null` where it has none |
| `ahead` | integer | the number of commits the branch is ahead of its upstream |
| `behind` | integer | the number of commits the branch is behind its upstream |
| `files` | list | the changed files |
| `files[].path` | string | the file, relative to the top of the repository |
| `files[].orig` | string | the path it was renamed or copied from; present only where it was |
| `files[].index` | string | one character for its change in the index: `M` modified, `A` added, `D` deleted, `R` renamed, `.` unchanged, `?` untracked |
| `files[].worktree` | string | one character for its change in the working tree, read as `index` is |
| `files[].state` | string | `conflict` for an unmerged file, `untracked` for an untracked one, `changed` otherwise |

`hmz env git diff`:

| Field | Type | Holds |
| --- | --- | --- |
| `staged` | boolean | whether `--staged` was given |
| `files` | list | the files compared |
| `files[].path` | string | the file |
| `files[].binary` | boolean | whether it is a binary file |
| `files[].diff` | string | its unified diff, `""` for a binary file |

`hmz env git log`:

| Field | Type | Holds |
| --- | --- | --- |
| `commits` | list | the commits, from the one checked out, newest first |
| `commits[].hash` | string | the commit's full hash |
| `commits[].parents` | list | the hashes of its parent commits |
| `commits[].author` | string | who wrote it |
| `commits[].date` | string | when it was written, ISO 8601 |
| `commits[].subject` | string | the first line of its message |

`hmz env git stage`, `unstage` and `discard`: `{"paths": [...]}`, the paths acted on. `hmz env git
commit`: `{"head": <head>}`, the hash of the new commit. `hmz env git snapshots`: `{"snapshots":
[...]}`, the snapshot refs. `hmz env git rewind`: `{"ref": <ref>}`.

`hmz env term open`:

| Field | Type | Holds |
| --- | --- | --- |
| `term` | string | the terminal's id |
| `shell` | list \| null | the command the terminal runs, as a list of words, or `null` for the environment's login shell |
| `replay` | string | what the terminal last showed, read as UTF-8; `""` for a new one |

`hmz env term list`:

| Field | Type | Holds |
| --- | --- | --- |
| `terms` | list | the terminals that are running, or that an interface still has open |
| `terms[].term` | string | the terminal's id |
| `terms[].env` | string | the id of the environment it runs in |
| `terms[].title` | string | its name, as the web page shows it |
| `terms[].cols` | integer | its width in columns |
| `terms[].rows` | integer | its height in rows |
| `terms[].alive` | boolean | whether it is still running |

`hmz env term close`: `{"term": <term>}`.

## 9. EXAMPLES

```text
hmz env list --chat 20261124-fix-login
hmz env ls src --env coder --json
hmz env cat README.md --json | jq -r .etag
hmz env write README.md --from README.md --if-match "$ETAG"
hmz env search 'def \w+_test' --regex --glob '*.py'
hmz env exec --env coder --seconds 600 --json -- make test
hmz env git discard --all --yes
hmz env git commit --all -m 'docs: update'
hmz env git rewind refs/hmz/snapshots/3
printf 'make test\nexit\n' | hmz env term open
```

## 10. SEE ALSO

[hmz(1)](hmz.1.md), [hmz-chat(1)](hmz-chat.1.md), [hmz-epic(1)](hmz-epic.1.md),
[hmz-hosts(1)](hmz-hosts.1.md)

## 11. REFERENCES

- **[HMZ]** "The Humanize Protocol: the program `hmz`", [`hmz.1.md`](hmz.1.md).
- **[CORE]** "The Humanize Protocol: Core Concepts and Functional Behaviour",
  [`../core.md`](../core.md).
- **[ENVIRONMENT]** "The Humanize Protocol: Environment",
  [`../runtime/environment.md`](../runtime/environment.md).
- **[FILES]** "The Humanize Protocol: Files", [`../runtime/files.md`](../runtime/files.md).
