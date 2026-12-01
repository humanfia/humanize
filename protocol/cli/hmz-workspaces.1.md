# hmz-workspaces(1)

The Humanize Protocol: the command `hmz workspaces`. Normative; cited by the tag
[HMZ-WORKSPACES]. The conventions of every page of protocol/cli/ are those of Section 3.1 of [HMZ].

## 1. NAME

hmz-workspaces - list, add and forget workspaces, and browse the daemon's folders

## 2. SYNOPSIS

```text
hmz workspaces list
hmz workspaces add <path>
hmz workspaces forget <path>
hmz workspaces browse [<path>] [--files] [--hidden] [--env <env>]
hmz workspaces complete <typed>
```

**2.1** Every form above also takes `--json`, `--daemon <name>`, `--no-color`, `-h` and `--help`
(Section 4).

## 3. DESCRIPTION

### 3.1. The group

**3.1.1** `hmz workspaces` MUST be a group of declared commands (Section 3.9.2 of [HMZ]) with the
summary `list, add and forget workspaces, and browse the daemon's folders`.

**3.1.2** A `<path>` a command of this page takes as a workspace, or `hmz workspaces browse` takes
without `--env`, MUST be sent to the daemon whole: one that begins with `/` or `~` as it is
written, and any other taken from the current directory. So MUST the `<typed>` of `hmz workspaces
complete` be.

### 3.2. `hmz workspaces list`

**3.2.1** `hmz workspaces list` MUST read every workspace of the daemon, in the daemon's order, and
write it as Section 8.1 states.

### 3.3. `hmz workspaces add` and `hmz workspaces forget`

**3.3.1** `hmz workspaces add <path>` MUST have the daemon keep the workspace `<path>`.

**3.3.2** `hmz workspaces forget <path>` MUST have the daemon forget the workspace `<path>`.

### 3.4. `hmz workspaces browse`

**3.4.1** `hmz workspaces browse [<path>]` MUST list the directory `<path>`, `~` where none is
given, of the daemon's machine, or of the env `--env` names (Section 4.5.3).

### 3.5. `hmz workspaces complete`

**3.5.1** `hmz workspaces complete <typed>` MUST read every completion of `<typed>` (3.1.2) on the
daemon's machine.

## 4. OPTIONS

### 4.1. `hmz workspaces`

#### 4.1.1. `-h`, `--help`

**4.1.1.1** As Section 3.9.2 of [HMZ] states of every group of declared commands.

### 4.2. `hmz workspaces list`

#### 4.2.1. `--json`

**4.2.1.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.2.2. `--daemon` `<name>`

**4.2.2.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.2.3. `--no-color`

**4.2.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.2.4. `-h`, `--help`

**4.2.4.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.3. `hmz workspaces add`

#### 4.3.1. `--json`

**4.3.1.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.3.2. `--daemon` `<name>`

**4.3.2.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.3.3. `--no-color`

**4.3.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.3.4. `-h`, `--help`

**4.3.4.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.4. `hmz workspaces forget`

#### 4.4.1. `--json`

**4.4.1.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.4.2. `--daemon` `<name>`

**4.4.2.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.4.3. `--no-color`

**4.4.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.4.4. `-h`, `--help`

**4.4.4.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.5. `hmz workspaces browse`

#### 4.5.1. `--files`

**4.5.1.1** `--files` MUST list the directory's files as well as its directories.

#### 4.5.2. `--hidden`

**4.5.2.1** `--hidden` MUST list the directory's hidden entries as well.

#### 4.5.3. `--env` `<env>`

**4.5.3.1** `--env <env>` MUST name the env whose machine the directory is listed on, written as an
`-e` item of `hmz exec` writes one with no directory (Section 3.5 of [HMZ-EXEC]). With `--env`,
`<path>` MUST be sent as it is written.

#### 4.5.4. `--json`

**4.5.4.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.5.5. `--daemon` `<name>`

**4.5.5.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.5.6. `--no-color`

**4.5.6.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.5.7. `-h`, `--help`

**4.5.7.1** As Section 3.9.3 of [HMZ] states of every declared command.

### 4.6. `hmz workspaces complete`

#### 4.6.1. `--json`

**4.6.1.1** As Section 3.9.6 of [HMZ] states of every declared command.

#### 4.6.2. `--daemon` `<name>`

**4.6.2.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.6.3. `--no-color`

**4.6.3.1** As Section 3.9.5 of [HMZ] states of every declared command.

#### 4.6.4. `-h`, `--help`

**4.6.4.1** As Section 3.9.3 of [HMZ] states of every declared command.

## 5. EXIT STATUS

| Status | Condition |
| --- | --- |
| 0 | The command did what it was asked. |
| 1 | The daemon refused the request. |
| 2 | The command line cannot be read. |
| 3 | The daemon cannot be reached, did not answer in time, or went away under the command. |
| 130 | The command was interrupted. |

**5.1** Every command of `hmz workspaces` MUST exit as Section 3.9.8 of [HMZ] states of every
declared command, with no status but those of the table.

## 6. ENVIRONMENT

None.

## 7. FILES

None.

## 8. STANDARD STREAMS

### 8.1. `hmz workspaces list`

**8.1.1** `hmz workspaces list` MUST write one line per workspace, in the daemon's order: its path,
its count of epics, its count of chats, when the latest began or `-`, and whether it is running and
whether its directory is missing, in columns.

**8.1.2** Where there is no workspace and no `--json`, `hmz workspaces list` MUST write nothing to
standard output and `No folders` to standard error.

**8.1.3** Its JSON document MUST be the daemon's answer, with these fields:

| Field | Type | Help |
| --- | --- | --- |
| `here` | string | `the absolute path of the directory the command was run in` |
| `workspaces` | list | `the workspaces` |
| `workspaces[].path` | string | `the absolute path of the folder` |
| `workspaces[].name` | string | `the name of the folder` |
| `workspaces[].epics` | integer | `how many epics ran there` |
| `workspaces[].chats` | integer | `how many chats it has` |
| `workspaces[].last` | string | `when its latest epic or chat began, ISO 8601, or empty` |
| `workspaces[].running` | boolean | `whether an epic or chat is running there` |
| `workspaces[].here` | boolean | `whether it is the directory the command was run in` |
| `workspaces[].there` | boolean | `whether the folder still exists` |

### 8.2. `hmz workspaces add`

**8.2.1** `hmz workspaces add` MUST write the absolute path of the workspace kept, the field
`kept`.

**8.2.2** Its JSON document MUST be the daemon's answer: `kept`, the absolute path of the workspace
added, and every field of Section 8.1.3.

### 8.3. `hmz workspaces forget`

**8.3.1** `hmz workspaces forget` MUST write `Forgotten`.

**8.3.2** Its JSON document MUST be the daemon's answer, with the fields of Section 8.1.3.

### 8.4. `hmz workspaces browse`

**8.4.1** `hmz workspaces browse` MUST write one line per entry, in the daemon's order: the entry's
whole path, ending in `/` for a directory.

**8.4.2** Where entries were left out and `--json` is absent, it MUST write `<n> more` to standard
error, `<n>` being the count of entries left out.

**8.4.3** Its JSON document MUST be the daemon's answer, with these fields:

| Field | Type | Help |
| --- | --- | --- |
| `at` | string | `the folder listed, written from `~` where it is under the home directory` |
| `whole` | string | `its absolute path` |
| `up` | string | `its parent folder, or empty at the root` |
| `entries` | list | `what is in it, folders first, at most 500` |
| `entries[].name` | string | `the name of the entry` |
| `entries[].dir` | boolean | `whether the entry is a folder` |
| `more` | integer | `how many entries were left out` |

### 8.5. `hmz workspaces complete`

**8.5.1** `hmz workspaces complete` MUST write one path per line, each a completion of `<typed>`.

**8.5.2** Its JSON document MUST be `{"paths": [<path>]}`.

## 9. EXAMPLES

> Informative:

```text
# list the workspaces
hmz workspaces list
# print the paths of the workspaces with an epic running, with jq
hmz workspaces list --json | jq -r '.workspaces[] | select(.running) | .path'
# add the current directory as a workspace
hmz workspaces add .
# add the folder ~/code/app as a workspace and print its absolute path as JSON
hmz workspaces add ~/code/app --json | jq -r .kept
# forget the workspace ~/code/old
hmz workspaces forget ~/code/old
# forget the current directory's set-up and print the workspaces left as JSON
hmz workspaces forget . --json
# list the folders in the home directory of the daemon's machine
hmz workspaces browse
# list the folders and files in ~/code, hidden ones included
hmz workspaces browse ~/code --files --hidden
# list the folders in /srv on the machine of the ssh runtime `box`
hmz workspaces browse /srv --env ssh@box
# list the folders whose path starts with `~/co`
hmz workspaces complete '~/co'
# print the completions of `/srv/` as a JSON list
hmz workspaces complete /srv/ --json
```

## 10. SEE ALSO

[hmz(1)](hmz.1.md), [hmz-exec(1)](hmz-exec.1.md), [hmz-flows(1)](hmz-flows.1.md)

## 11. REFERENCES

- **[HMZ]** "The Humanize Protocol: the program `hmz`", [`hmz.1.md`](hmz.1.md).
- **[HMZ-EXEC]** "The Humanize Protocol: the command `hmz exec`", [`hmz-exec.1.md`](hmz-exec.1.md).
