# hmz-skills(1)

The Humanize Protocol: the command `hmz skills`. Normative; cited by the tag
[HMZ-SKILLS]. The conventions of every page of protocol/cli/ are those of Section 3.1 of [HMZ].

## 1. NAME

hmz-skills - install, list and remove the hmz skill for using the CLI

## 2. SYNOPSIS

```text
hmz skills add [--for <harness>]... [--dir <path>]
hmz skills list [--for <harness>]... [--dir <path>]
hmz skills remove [--for <harness>]... [--dir <path>] [-y]
hmz skills show
```

**2.1** Every form above also takes `--json`, `--no-color`, `-h` and `--help` (Section 4), and no
form takes `--daemon`.

## 3. DESCRIPTION

### 3.1. The group

**3.1.1** `hmz skills` MUST be a group of declared commands (Section 3.9.2 of [HMZ]) with the
summary `install, list and remove the hmz skill for using the CLI`.

**3.1.2** The commands of `hmz skills` are _local_: they MUST NOT reach a daemon, and what they read
and write is the files of the user running them, on the machine they run on. Notwithstanding what
Section 3.9 of [HMZ] states of every declared command, a local command MUST NOT take `--daemon`,
MUST NOT exit with status 3, and MUST exit with status 1 where it refuses what it was asked; its
help MUST state `--json` and `--no-color` alone as common options and the statuses 0, 1, 2 and 130
alone as common statuses. A file it cannot read or write MUST be a refusal. Under `--json` the
`code` of its error document (Section 3.9.6 of [HMZ]) MUST be `0`.

**3.1.3** The _hmz skill_ is a directory named `hmz` holding a file `SKILL.md`, and a file
`reference.md` where Section 3.2.5 has one. A _skills directory_ is a directory a harness loads its
user's skills from, one directory per skill. The skills directory _of a harness_ MUST be the first
directory, of those that harness loads its user's skills from, that is under the harness's own
home; else the first under the directory programs keep their configuration in; else the first it
shares with other harnesses under the user's home. A harness that loads its user's skills from no
directory has none.

**3.1.4** The _places_ of a line are the skills directory of each harness `--for` names and the
directory `--dir` gives; where a line names neither, they are those Section 3.3 states for its
command. A directory reached by more than one of them is one place.

### 3.2. The skill

**3.2.1** `SKILL.md` MUST begin with YAML front matter between two lines of `---`, holding `name`,
being `hmz`; `description`, one text saying what the skill is for and when to load it; and
`metadata`, a mapping holding `written-by`, being `hmz skills add`, and `hmz-version`, being the
version of the hmz that wrote the file.

**3.2.2** A skill is _hmz's own_ where the `metadata` of its `SKILL.md` holds `written-by` with the
value `hmz skills add`. Anything else in the place of the hmz skill, but a directory holding
nothing, is _foreign_.

**3.2.3** After its front matter, `SKILL.md` MUST state, in this order: what `hmz` is; how to read
about its commands, being `hmz --help`, `hmz COMMAND --help`, and `hmz help --json` where that
command exists ([HMZ-HELP]); what every declared command shares, being `--json` and the error
document of Section 3.9.6 of [HMZ], `--daemon`, each exit status Section 3.9.8 of [HMZ] states of
every declared command with what it means, and which commands are local (Section 3.1.2); and every
declared command, groups and the commands under them, each as one line holding its usage line and
its summary.

**3.2.4** `SKILL.md` MUST then state each of these sequences for which every step's declared
command exists, and MUST NOT state the others: starting a chat and reading the answer (`hmz chat
start`, then `hmz chat show`); starting an epic and following it (`hmz epic start`, then `hmz epic
attach` or `hmz epic status`); answering a question an epic asks (`hmz epic status` or `hmz epic
attach`, then `hmz epic answer`); listing the runs and exporting one (`hmz runs list`, then `hmz
runs export`). A step MUST be written as the first example line of its command with what that line
does, or as its usage line and summary where it declares no example.

**3.2.5** Where a `SKILL.md` stating every declared command would be longer than 500 lines, it MUST
instead state only the commands `hmz` is followed by, each as one line, and link `reference.md`;
and `reference.md` MUST state every declared command as Section 3.2.3 has them.

**3.2.6** Everything the skill states of a command MUST be read from that command's declaration
(Section 3.9.1 of [HMZ]) when the skill is written, and what Section 3.9.10 of [HMZ] states of the
texts of a declared command MUST hold of every other text in it.

### 3.3. Behaviour

**3.3.1** `hmz skills add` MUST write the hmz skill into each of its places, making the directories
that are missing; where the line names no place, its places are the skills directories of the
harnesses installed on this machine, and a line with none MUST be refused, saying `` No harness is
installed here. Name a harness with `--for` or a folder with `--dir`. ``

**3.3.2** Where any of its places holds a foreign skill, `hmz skills add` MUST be refused, saying
`<path> holds a skill named hmz that hmz did not write, so it was left as it is.` of the first
such place's `hmz` directory, having written nothing anywhere. It MUST replace hmz's own skill
where one is there, and MUST remove a `reference.md` there that the skill it writes has none of.

**3.3.3** `hmz skills list` MUST read, for each place, the harness, whether it is installed on this
machine, its skills directory and the state of the hmz skill there. Where the line names no place,
its places are the skills directories of every harness that has one, in the order of the
harnesses, and then each other directory a harness loads its user's skills from that holds anything
in the place of the hmz skill, as a place of no harness.

**3.3.4** The state MUST be `absent` where nothing is there, `foreign` for a foreign skill, and for
hmz's own `current` where its `hmz-version` is this hmz's version and `older` otherwise.

**3.3.5** `hmz skills remove` MUST remove hmz's own skill from each of its places that holds one:
the `SKILL.md` and the `reference.md`, and then the directory `hmz` where nothing else is in it. It
MUST NOT remove or change a foreign skill: one in a place the line names MUST be refused as Section
3.3.2 states, having removed nothing, and one in any other place MUST be passed over. Where the
line names no place, its places are those of Section 3.3.3.

**3.3.6** Without `--yes`, `hmz skills remove` MUST ask `Remove <path>?` and ` [y/N] ` on standard
error before removing each skill, `<path>` being its `hmz` directory, read the answer from standard
input, and leave in place each one not answered `y` or `yes`, going on to the next; where standard
input is not a terminal, or `--json` is given, it MUST instead be refused as Section 3.9.11 of [HMZ]
states of a command that cannot ask, having removed nothing.

**3.3.7** `hmz skills show` MUST read the files of the hmz skill `hmz skills add` would write now,
and MUST write no file.

**3.3.8** hmz MUST NOT write, change or remove any skill in a user's skills directories but as this
page states.

## 4. OPTIONS

### 4.1. `hmz skills`

#### 4.1.1. `-h`, `--help`

**4.1.1.1** As Section 3.9.2 of [HMZ] states of every group of declared commands.

### 4.2. `hmz skills add`

#### 4.2.1. `--for` `<harness>`

**4.2.1.1** `--for <harness>` MAY be given more than once, and MUST name a harness by any name `-a`
takes for it (Section 3.4 of [HMZ-EXEC]), whether or not it is installed. A name no harness answers
to MUST be refused, saying `` There is no harness named <harness>. `hmz skills list` prints the
names. ``, and a harness that has no skills directory MUST be refused, saying `` The harness
<harness> loads no skills from a folder of its own. Give a folder with `--dir`. ``

#### 4.2.2. `--dir` `<path>`

**4.2.2.1** `--dir <path>` MUST name a skills directory by its path, `~` expanded and a relative
path read against the current directory; the hmz skill is the directory `hmz` inside it. An empty
`<path>` MUST be a usage error (Section 3.9.9 of [HMZ]).

#### 4.2.3. `--json`

**4.2.3.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.2.4. `--no-color`

**4.2.4.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.2.5. `-h`, `--help`

**4.2.5.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.3. `hmz skills list`

#### 4.3.1. `--for` `<harness>`

**4.3.1.1** `--for <harness>` MAY be given more than once, and MUST name a harness by any name `-a`
takes for it (Section 3.4 of [HMZ-EXEC]), whether or not it is installed. A name no harness answers
to MUST be refused, saying `` There is no harness named <harness>. `hmz skills list` prints the
names. ``, and a harness that has no skills directory MUST be refused, saying `` The harness
<harness> loads no skills from a folder of its own. Give a folder with `--dir`. ``

#### 4.3.2. `--dir` `<path>`

**4.3.2.1** `--dir <path>` MUST name a skills directory by its path, `~` expanded and a relative
path read against the current directory; the hmz skill is the directory `hmz` inside it. An empty
`<path>` MUST be a usage error (Section 3.9.9 of [HMZ]).

#### 4.3.3. `--json`

**4.3.3.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.3.4. `--no-color`

**4.3.4.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.3.5. `-h`, `--help`

**4.3.5.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.4. `hmz skills remove`

#### 4.4.1. `--for` `<harness>`

**4.4.1.1** `--for <harness>` MAY be given more than once, and MUST name a harness by any name `-a`
takes for it (Section 3.4 of [HMZ-EXEC]), whether or not it is installed. A name no harness answers
to MUST be refused, saying `` There is no harness named <harness>. `hmz skills list` prints the
names. ``, and a harness that has no skills directory MUST be refused, saying `` The harness
<harness> loads no skills from a folder of its own. Give a folder with `--dir`. ``

#### 4.4.2. `--dir` `<path>`

**4.4.2.1** `--dir <path>` MUST name a skills directory by its path, `~` expanded and a relative
path read against the current directory; the hmz skill is the directory `hmz` inside it. An empty
`<path>` MUST be a usage error (Section 3.9.9 of [HMZ]).

#### 4.4.3. `-y`, `--yes`

**4.4.3.1** `-y`, `--yes` MUST make `hmz skills remove` remove without asking (Section
3.3.6).

#### 4.4.4. `--json`

**4.4.4.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.4.5. `--no-color`

**4.4.5.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.4.6. `-h`, `--help`

**4.4.6.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.5. `hmz skills show`

#### 4.5.1. `--json`

**4.5.1.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.5.2. `--no-color`

**4.5.2.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.5.3. `-h`, `--help`

**4.5.3.1** As Section 3.9.3 of [HMZ] states of every declared command.

## 5. EXIT STATUS

| Status | Condition |
| --- | --- |
| 0 | The command did what it was asked. |
| 1 | The command refused what it was asked. |
| 2 | The command line cannot be read. |
| 130 | The command was interrupted. |

**5.1** Every command of `hmz skills` MUST exit as Section 3.1.2 states, with no status but those of
the table.

**5.2** `hmz skills remove` MUST exit with status 0 where there was nothing to remove, and where
every skill asked of was answered other than yes.

## 6. ENVIRONMENT

| Variable | Effect |
| --- | --- |
| `HOME` | The user's home, under which the skills directories of the harnesses are found (Section 3.4.4 of [CLI-RUNTIME]). |
| `XDG_CONFIG_HOME` | The directory programs keep their configuration in (Section 3.4.1 of [CLI-RUNTIME]). |
| The variable that moves each harness's home | The harness's own home, under which its skills directory is found (Section 3.4.5 of [CLI-RUNTIME]). |

**6.1** The commands of `hmz skills` MUST locate the skills directories of Section 3.1.3 by the
variables of the table.

## 7. FILES

| Path | Read or written | Clause |
| --- | --- | --- |
| `<skills directory>/hmz/SKILL.md` | read by `list` and `remove`; written by `add`; removed by `remove` | Section 3.3 |
| `<skills directory>/hmz/reference.md` | written by `add` where Section 3.2.5 has one; removed by `add` and `remove` | Section 3.2.5, Section 3.3 |
| `<skills directory>/hmz/` | made by `add`; removed by `remove` where empty | Section 3.3 |

**7.1** The skills directories are the user's harnesses' own and are not among the files of
[DAEMON-FILES]; the commands of `hmz skills` MUST touch no other file.

## 8. STANDARD STREAMS

### 8.1. `hmz skills add`

**8.1.1** `hmz skills add` MUST write one line per place: `Installed for <harness>:
<path>`, or `Installed: <path>` for a place of no harness, `<path>` being its `SKILL.md`.

**8.1.2** Its JSON document MUST be `{"version": <version>, "written": [{"harness", "path",
"changed"}]}`, `harness` being `null` for a place of no harness and `changed` being whether any
file there was written, removed or replaced with different text, with these fields:

| Field | Type | Help |
| --- | --- | --- |
| `version` | string | `the version of hmz the skill is written by` |
| `written` | list | `the skills written, one per folder` |
| `written[].harness` | string \| null | `` the harness whose own skills folder it is, or null for any other folder (one given with `--dir`, or one several harnesses share) `` |
| `written[].path` | string | `` the path of the `SKILL.md` written `` |
| `written[].changed` | boolean | `whether the file was written, false where it already held the same text` |

### 8.2. `hmz skills list`

**8.2.1** `hmz skills list` MUST write one line per place, in columns: the harness,
`-` for a place of no harness, written `<harness> (not installed)` where it is not installed on
this machine; its skills directory; and the state of Section 3.3.4 as `Current`, `Older`, `Not
installed` or `Not written by hmz`.

**8.2.2** Its JSON document MUST be `{"version": <version>, "harnesses": [{"harness",
"installed", "directory", "path", "state", "version"}]}`, `path` being where the `SKILL.md` is or
would be written, `state` being that of Section 3.3.4, and `version` being the `hmz-version` of
hmz's own skill and `null` otherwise, with these fields:

| Field | Type | Help |
| --- | --- | --- |
| `version` | string | `the version of hmz the skill is written by` |
| `harnesses` | list | `every harness that has a user-level skills folder` |
| `harnesses[].harness` | string \| null | `` the harness's name, as `--for` takes it, or null for a folder that is not one harness's own (one given with `--dir`, or one several harnesses share) `` |
| `harnesses[].installed` | boolean | `whether the harness itself is installed on this machine` |
| `harnesses[].directory` | string | `the harness's user-level skills folder` |
| `harnesses[].path` | string | `` where the hmz skill's `SKILL.md` is, or would be written `` |
| `harnesses[].state` | string | `` one of `current` (written by this version of hmz), `older` (written by another version), `absent` (not installed), or `foreign` (a skill named hmz that hmz did not write) `` |
| `harnesses[].version` | string \| null | `the version of hmz that wrote the installed skill, or null where there is none` |

### 8.3. `hmz skills remove`

**8.3.1** `hmz skills remove` MUST write `Removed: <path>` for each skill removed,
`<path>` being its `SKILL.md`; where there is nothing to remove it MUST write `No hmz skill is
installed.`

**8.3.2** Its JSON document MUST be `{"removed": [{"harness", "path"}]}`, `path` being the path of
the `SKILL.md` removed, with these fields:

| Field | Type | Help |
| --- | --- | --- |
| `removed` | list | `the skills removed` |
| `removed[].harness` | string \| null | `` the harness whose own skills folder it is, or null for any other folder (one given with `--dir`, or one several harnesses share) `` |
| `removed[].path` | string | `` the path of the `SKILL.md` removed `` |

### 8.4. `hmz skills show`

**8.4.1** `hmz skills show` MUST write the `SKILL.md` `hmz skills add` would write
now.

**8.4.2** Its JSON document MUST be `{"name": "hmz", "version": <version>, "files": [{"name",
"text"}]}`, holding every file of the skill, `SKILL.md` first, with these fields:

| Field | Type | Help |
| --- | --- | --- |
| `name` | string | `` the skill's name, which is `hmz` `` |
| `version` | string | `the version of hmz the skill is written by` |
| `files` | list | `` the files the skill is made of, `SKILL.md` first `` |
| `files[].name` | string | `the file's name inside the skill's folder` |
| `files[].text` | string | `the file's whole text` |

## 9. EXAMPLES

> Informative:

```text
# install the skill for every harness installed on this machine
hmz skills add
# install the skill for Claude Code and Codex only
hmz skills add --for claude --for codex
# install the skill into the skills folder several harnesses share
hmz skills add --dir ~/.agents/skills
# show where each harness keeps its skills and whether the hmz skill is there
hmz skills list
# print the harnesses whose hmz skill was written by another version of hmz
hmz skills list --json | jq -r '.harnesses[] | select(.state == "older") | .harness'
# remove the hmz skill from every harness, asking first
hmz skills remove
# remove the hmz skill from Codex without asking
hmz skills remove --for codex --yes
# print the skill without installing it
hmz skills show
# print the names of the files the skill is made of
hmz skills show --json | jq -r '.files[].name'
```

## 10. SEE ALSO

[hmz(1)](hmz.1.md), [hmz-help(1)](hmz-help.1.md)

## 11. REFERENCES

- **[HMZ]** "The Humanize Protocol: the program `hmz`", [`hmz.1.md`](hmz.1.md).
- **[HMZ-EXEC]** "The Humanize Protocol: the command `hmz exec`", [`hmz-exec.1.md`](hmz-exec.1.md).
- **[HMZ-HELP]** "The Humanize Protocol: the command `hmz help`", [`hmz-help.1.md`](hmz-help.1.md).
- **[CLI-RUNTIME]** "The Humanize Protocol: Command-Line Runtime", [`runtime.md`](runtime.md).
- **[DAEMON-FILES]** "The Humanize Protocol: Daemon Files", [`../daemon/files.md`](../daemon/files.md).
