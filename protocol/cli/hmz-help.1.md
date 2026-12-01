# hmz-help(1)

The Humanize Protocol: the command `hmz help`. Normative; cited by the tag [HMZ-HELP]. The
conventions of every page of protocol/cli/ are those of Section 3.1 of [HMZ].

## 1. NAME

hmz-help - show the help of hmz or of one command

## 2. SYNOPSIS

```text
hmz help [--all] [<command>...]
hmz help --json [<command>...]
hmz help completions bash|zsh|fish
```

**2.1** `<command>...` is the words of a declared command after `hmz`, or the name alone of a
command that is not a declared command (Section 3.9.1 of [HMZ]).

**2.2** `completions` followed by exactly one of `bash`, `zsh` and `fish` asks for a completion
script (Section 3.4).

## 3. DESCRIPTION

### 3.1. The command

**3.1.1** `hmz help` MUST be a declared command (Section 3.9 of [HMZ]) with the summary
`show the help of hmz or of one command`.

**3.1.2** `hmz help` MUST NOT ask a daemon anything, and MUST NOT start one. Section 3.9.5 of [HMZ]
notwithstanding, it MUST NOT take `--daemon`, and its help MUST NOT state it; Section 3.9.8 of [HMZ]
notwithstanding, it MUST NOT exit with status 3.

### 3.2. The help of `hmz`

**3.2.1** The help of `hmz`, which `hmz --help`, `hmz -h` and `hmz help` write, MUST consist of
these parts, in this order: the lines `hmz` takes, `hmz [COMMAND] [ARGS...]` and `hmz --version`;
what `hmz` is, and that `hmz` with no command opens the terminal interface; every command with its
summary, under the groups of Section 3.2.2; what commands share, being `--json`, `--daemon <name>`,
`--no-color` and `-h, --help` with what each does, the exit statuses of Section 3.9.8 of [HMZ] with
what each means, and that under `--json` a command writes one JSON document, whose `error` holds a
`code` and a `message` where it failed; and what to run next, being `hmz COMMAND --help`,
`hmz help --json`, `hmz help --all` and `hmz help completions SHELL`.

**3.2.2** The groups MUST be these, in this order, each holding these commands in this order:

| Group | Commands |
| --- | --- |
| `Chats and epics` | `chat`, `exec`, `epic`, `hosts` |
| `Past work and backups` | `runs`, `backup` |
| `Environments` | `env` |
| `Setting things up` | `flows`, `flowverses`, `workspaces`, `settings`, `accounts`, `nous`, `runtimes`, `easytier` |
| `Daemons and devices` | `daemon`, `daemons`, `devices`, `relay`, `web` |
| `Notices and questions` | `notices`, `ai`, `btw` |
| `This program` | `skills`, `help`, `update`, `internal` |

**3.2.3** The help of `hmz` MUST list every command there is when it is written, declared or not,
exactly once, and MUST list no other. A group none of whose commands there is MUST be left out. A
command no group names MUST be listed under a last group, `Other commands`, those that are not
declared commands first.

### 3.3. The help of a command

**3.3.1** `hmz help <command>...` MUST write to standard output what `hmz <command>... --help`
writes, and MUST exit with the status that exits with.

**3.3.2** Where `<command>...` names no command, `hmz help` MUST answer with a usage error (Section
3.9.9 of [HMZ]) that names the first word that named nothing. A word after the name of a command
that is not a declared command names nothing, and `hmz help` MUST NOT hand that command any word but
`--help`.

**3.3.3** `hmz help --all` MUST write the help of `hmz` and then the help of every command, in the
order the help of `hmz` lists them, a group of declared commands before the commands under it, in
the order it declares them. `hmz help --all <command>...` MUST write the help of that command and
then of every command under it. Each help after the first MUST be preceded by an empty line, a line
of hyphens and an empty line.

### 3.4. Completion scripts

**3.4.1** `hmz help completions <shell>`, `<shell>` being `bash`, `zsh` or `fish`, MUST write to
standard output a script that, read by that shell, completes the command line of `hmz`. Where
`<shell>` is absent, is any other word, or is followed by another word, `hmz help` MUST answer with
a usage error.

**3.4.2** The script MUST be written from the commands there are when it is asked for, and MUST
offer: after `hmz`, the name of every command; after a group of declared commands, the commands
under it; where the word being written begins with `-`, the options the declared command being
written takes, and `-h`, `--help` and `--version` after `hmz` alone; after an option that takes only
a closed set of values, those values; and for an argument that takes only a closed set of values,
those values. After `hmz help` it MUST offer what it offers after `hmz`, one word further in, and
`completions` followed by the three shells.

**3.4.3** The word after an option that takes a value MUST NOT be read as the name of a command.

**3.4.4** The script MUST NOT run `hmz` while a line is being completed.

### 3.5. How a help is set

**3.5.1** The help of `hmz` and the help of a declared command MUST be written no wider than the
terminal where standard output is a terminal, no wider than 100 columns and no narrower than 40;
and 80 columns wide where it is not. A text longer MUST be continued on the next line, under where
it began. A usage line and the line of an example MUST NOT be broken.

**3.5.2** Such a help MAY write its headings in bold, and MUST write no other escape. It MUST write
none where Section 3.6.1 of [HMZ] says no for standard output, and none where `--no-color` is given.

## 4. OPTIONS

### 4.1. `--all`

**4.1.1** `--all` MUST write the help of every command, one after another, as Section 3.3.3 states.

### 4.2. `--json`

**4.2.1** `--json` MUST write the document of Section 8.2 in place of the help, as Section 3.9.6 of
[HMZ] states.

### 4.3. `--no-color`

**4.3.1** `--no-color` MUST write the help without escapes (Section 3.5.2).

### 4.4. `-h`, `--help`

**4.4.1** `-h` and `--help` MUST write the help of `hmz help` and exit with status 0 (Section 3.4.1
of [HMZ]).

## 5. EXIT STATUS

| Status | Condition |
| --- | --- |
| 0 | it did what was asked |
| 1 | the request was refused and the reason was printed |
| 2 | the command line is a usage error: it cannot be read, names no command, or names no shell |
| 130 | it was interrupted |

**5.1** `hmz help <command>...` naming a command that is not a declared command MUST exit with the
status `hmz <command> --help` exits with (Section 3.3.1).

## 6. ENVIRONMENT

| Variable | Effect |
| --- | --- |
| `NO_COLOR`, `FORCE_COLOR`, `TERM` | whether headings are written in bold (Section 3.6.1 of [ENVIRONMENT]) |

## 7. FILES

None.

## 8. STANDARD STREAMS

### 8.1. Without `--json`

**8.1.1** Standard output holds the help asked for (Section 3.2, Section 3.3) or the completion
script (Section 3.4).

**8.1.2** Standard error holds a usage error: `hmz help: no command named <word>` or
``hmz help: `completions` needs the name of a shell, one of bash, zsh, fish``, each followed by
``Run `hmz help --help` for help.``

### 8.2. `--json`

**8.2.1** The JSON document of `hmz help` MUST hold: `version`, the installed version of hmz;
`usage`, the line `hmz` takes; `description`, what `hmz` is; `conventions`, an object holding
`options`, the options of Section 3.9.5 of [HMZ] each as an entry of `arguments` (Section 8.2.2),
`exit_status`, the statuses of Section 3.9.8 of [HMZ] each with what it means, keyed by the status
written in decimal, and `json`, what a command writes under `--json`; `groups`, a list of
`{"title", "commands"}` being the groups the help of `hmz` writes and the names of the commands
under each, in its order; and `commands`, every command in that order.

**8.2.2** A declared command in `commands` MUST be an object holding `command`, its words beginning
with `hmz`; `summary`; `description`; and `usage`. A group MUST hold besides `commands`, the
commands under it, each such an object. Any other declared command MUST hold besides: `arguments`,
a list of `{"name", "flags", "description", "positional", "required", "repeatable", "takes_value",
"choices", "default"}`, its own before those of Section 3.9.5 of [HMZ]; `examples`, a list of
`{"line", "does"}`; `prints`; `json`, a list of `{"field", "type", "description"}`; `exit_status`,
as in Section 8.2.1; and `see_also`. Everything in it MUST be what the help of that command states.

**8.2.3** A command that is not a declared command MUST be in `commands` as
`{"command", "summary", "help"}`, `help` being the line that writes its help.

**8.2.4** `hmz help --json <command>...` MUST write the same document with `commands` holding that
command alone.

**8.2.5** The JSON document of `hmz help completions <shell>` MUST be
`{"shell": <shell>, "script": <the script>}`.

| Field | Type | Content |
| --- | --- | --- |
| `version` | string | the installed version of hmz |
| `usage` | string | the line `hmz` takes |
| `description` | string | what `hmz` is |
| `conventions` | object | what commands share |
| `conventions.options` | list | the options of Section 3.9.5 of [HMZ] |
| `conventions.exit_status` | object | the statuses of Section 3.9.8 of [HMZ] by status |
| `conventions.json` | string | what a command writes under `--json` |
| `groups` | list | the groups of Section 3.2.2 |
| `groups[].title` | string | the heading of the group |
| `groups[].commands` | list | the names of the commands in the group |
| `commands` | list | every command, or the one named |
| `commands[].command` | string | the command, beginning with `hmz` |
| `commands[].summary` | string | its summary |
| `commands[].description` | string | what it does |
| `commands[].usage` | string | the line it takes |
| `commands[].help` | string | the line that writes its help, for a command that is not a declared command |
| `commands[].commands` | list | the commands under a group |
| `commands[].arguments` | list | what it takes (Section 8.2.2) |
| `commands[].examples` | list | `{"line", "does"}` |
| `commands[].prints` | string | what it prints without `--json` |
| `commands[].json` | list | `{"field", "type", "description"}` |
| `commands[].exit_status` | object | its statuses by status |
| `commands[].see_also` | list | the commands to read beside it |
| `shell` | string | with `completions`, the shell |
| `script` | string | with `completions`, the script |

## 9. EXAMPLES

```text
hmz help
hmz help devices revoke
hmz help --all
hmz help --json
hmz help --json devices
hmz help completions bash > ~/.local/share/bash-completion/completions/hmz
hmz help completions zsh > ~/.zfunc/_hmz
hmz help completions fish > ~/.config/fish/completions/hmz.fish
```

## 10. SEE ALSO

[hmz(1)](hmz.1.md), [hmz-skills(1)](hmz-skills.1.md)

## 11. REFERENCES

- **[HMZ]** "The Humanize Protocol: the program `hmz`", [`hmz.1.md`](hmz.1.md).
- **[ENVIRONMENT]** "The Humanize Protocol: Environment",
  [`../runtime/environment.md`](../runtime/environment.md).
