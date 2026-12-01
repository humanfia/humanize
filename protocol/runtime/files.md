# The Humanize Protocol: Files

## Abstract

This document specifies every file and directory hmz creates, reads, writes or removes: in the
home, in a workspace, for an epic and a chat, in this machine's own directories, in or in place of
a harness's configuration directories, and on other machines. For each it states the path, the
process that creates it, the mode, the format, when it is written and when it is removed.

## Status of This Document

This document is one of the documents of the Humanize Protocol, which Section 2.2.4 of [CONCEPTS] lists.
It is normative. It is cited by the tag [FILES].

## Table of Contents

- [1. Introduction](#1-introduction)
- [2. Terminology](#2-terminology)
- [3. Rules Common to Every Path](#3-rules-common-to-every-path)
- [4. The Home](#4-the-home)
  - [4.1. Scope](#41-scope)
  - [4.2. Location](#42-location)
  - [4.3. Entries of the home](#43-entries-of-the-home)
  - [4.4. Moving a former home](#44-moving-a-former-home)
  - [4.5. Settings](#45-settings)
  - [4.6. Prompt history](#46-prompt-history)
  - [4.7. Accounts](#47-accounts)
  - [4.8. Flowverses](#48-flowverses)
  - [4.9. User flows](#49-user-flows)
  - [4.10. Environment state](#410-environment-state)
  - [4.11. Epics and chats](#411-epics-and-chats)
  - [4.12. The former server record](#412-the-former-server-record)
  - [4.13. EasyTier](#413-easytier)
  - [4.14. Device identity and paired devices](#414-device-identity-and-paired-devices)
  - [4.15. The web port](#415-the-web-port)
  - [4.16. Ai-chan](#416-ai-chan)
- [5. The Workspace](#5-the-workspace)
  - [5.1. Scope](#51-scope)
  - [5.2. Terminology](#52-terminology)
  - [5.3. The workspace directory](#53-the-workspace-directory)
  - [5.4. What hmz never places in a workspace](#54-what-hmz-never-places-in-a-workspace)
  - [5.5. Files written through an env](#55-files-written-through-an-env)
  - [5.6. The repository](#56-the-repository)
- [6. Epic Records](#6-epic-records)
  - [6.1. Scope](#61-scope)
  - [6.2. Terminology](#62-terminology)
  - [6.3. The epic directory](#63-the-epic-directory)
  - [6.4. Records](#64-records)
  - [6.5. Events of the epic record](#65-events-of-the-epic-record)
  - [6.6. Events of a call record](#66-events-of-a-call-record)
  - [6.7. Resume journal](#67-resume-journal)
  - [6.8. Profiles](#68-profiles)
  - [6.9. Other files](#69-other-files)
  - [6.10. The `.hmzepic` archive](#610-the-hmzepic-archive)
  - [6.11. Import](#611-import)
  - [6.12. Chat records](#612-chat-records)
- [7. This Machine](#7-this-machine)
  - [7.1. Scope](#71-scope)
  - [7.2. Terminology](#72-terminology)
  - [7.3. The machine directory](#73-the-machine-directory)
  - [7.4. Caches in the machine directory](#74-caches-in-the-machine-directory)
  - [7.5. The `coganchor` builds](#75-the-coganchor-builds)
  - [7.6. The daemon's files](#76-the-daemons-files)
  - [7.7. Scratch directories in the machine directory](#77-scratch-directories-in-the-machine-directory)
  - [7.8. Other process-private temporary directories](#78-other-process-private-temporary-directories)
  - [7.9. The state directory](#79-the-state-directory)
  - [7.10. Files hmz reads and never writes](#710-files-hmz-reads-and-never-writes)
- [8. Harness Homes](#8-harness-homes)
  - [8.1. Scope](#81-scope)
  - [8.2. Terminology](#82-terminology)
  - [8.3. Real harness homes](#83-real-harness-homes)
  - [8.4. Account directories](#84-account-directories)
  - [8.5. Sessions kept in an epic](#85-sessions-kept-in-an-epic)
  - [8.6. Virtual config homes](#86-virtual-config-homes)
  - [8.7. Process-private temporary directories of a harness process](#87-process-private-temporary-directories-of-a-harness-process)
- [9. Other Machines](#9-other-machines)
  - [9.1. Scope](#91-scope)
  - [9.2. Terminology](#92-terminology)
  - [9.3. The state directory](#93-the-state-directory)
  - [9.4. Directories derived from a working directory](#94-directories-derived-from-a-working-directory)
  - [9.5. The `coganchor` binary](#95-the-coganchor-binary)
  - [9.6. Mirrors](#96-mirrors)
  - [9.7. Containers, services and jobs](#97-containers-services-and-jobs)
  - [9.8. Per-turn directories](#98-per-turn-directories)
  - [9.9. Lifetimes after an epic](#99-lifetimes-after-an-epic)
- [10. Security Considerations](#10-security-considerations)
- [11. References](#11-references)
  - [11.1. Normative References](#111-normative-references)

## 1. Introduction

This document specifies the files hmz keeps, as the file system shows them: for each file and
directory its path, which process creates it, its mode, its format where a user or a tool reads
it, when it is written, and when it is removed or when the user can remove it.

The following are out of scope of this document and are specified where cited:

- The keys and values of the settings file ([SETTINGS]).
- The environment variables hmz reads and sets ([ENVIRONMENT]).
- The sockets kept in the files of Section 7 and Section 8.7, and what they carry ([NETWORK]).
- The programs that read and write these files, their arguments and environment ([PROCESSES]).
- The content of any file that only hmz's own processes read, where this document says it is not
  specified.

Each subsection of Section 4 to Section 9 opens with a table that summarises the entries it
specifies; the numbered clauses that follow the table state the requirements, and where a table
and a clause differ, the clause holds.

The key words "MUST", "MUST NOT" and "MAY" in this document are to be interpreted as described in
BCP 14 [RFC2119] [RFC8174] when, and only when, they appear in all capitals, as shown here.

The conventions for numbering and citation, and every term of the shared glossary, are those of
Section 2 of [CONCEPTS].

## 2. Terminology

**2.1** The **home** of hmz on this machine is the four directories `<config>`, `<data>`, `<state>`
and `<cache>` that Section 4.2 locates.

**2.2** **Former home**: `$HOME/.hmz`, in which every earlier release of hmz kept everything Section
4 places in the four directories of the home, and `$HOME/.humanize`, what it was called before that;
each, where it is a symbolic link, the directory the link leads to.

**2.3** **Workspace key** (`<ws>`): the absolute path of a workspace, with every symbolic link
resolved, in which every character outside `[A-Za-z0-9]` is replaced by one `-`.

> Informative: `/home/you/code` has the workspace key `-home-you-code`. The paths `/a/b.c` and
> `/a/b-c` have one workspace key, `-a-b-c`.

**2.4** **Atomic replacement**: writing a file `F` by creating a new file in the directory of `F`
named `.<name of F>.<16 lowercase hexadecimal digits>.new`, writing the whole content into it,
flushing it to stable storage, and renaming it over `F`.

**2.5** **UTC timestamp**: a string of the form `YYYY-MM-DDTHH:MM:SS.mmmZ` stating a moment in
Coordinated Universal Time with millisecond precision.

**2.6** **Umask mode**: the mode that the umask of the writing process leaves of `0666` for a
file, or of `0777` for a directory.

**2.7** **While hmz is not running**: while no `hmz` process and no daemon of the user runs on the
machine the entry is on.

**2.8** In this document, `~` names the home directory of the user on the machine the path is on,
and never the home of hmz.

**2.9** In this document, `<random>` names a string that hmz chooses so that the path does not
exist when it is created; the length and alphabet of that string are not specified.

**2.10** **Temporary directory** (`<tmp>`), **machine directory** (`<mdir>`), **cache directory**,
**state directory** and **process-private temporary directory** carry the meanings Section 7.2
gives them. **Target**, **binary cache** and **mirror root** carry the meanings Section 9.2 gives
them.

**2.11** The **process that runs an epic or a chat** is the process of Section 4.2 of [PROCESSES]
that holds it, or the `hmz` process that runs it where no daemon holds it.

## 3. Rules Common to Every Path

**3.1** Where this document states that hmz writes a file by atomic replacement, a reader of that
file MUST observe either the whole previous content or the whole new content.

**3.2** A file named `.<name>.<16 hex>.new` beside a file that hmz writes by atomic replacement is
the residue of a killed writer; hmz MAY leave it, and the user MAY delete it at any time.

**3.3** Where this document states no mode for a file or directory that hmz creates, the mode of
that file or directory MUST be the umask mode.

**3.4** Every timestamp that hmz writes into a file this document specifies MUST be a UTC
timestamp, except where the clause specifying the file states another format.

**3.5** A JSON Lines file this document specifies MUST hold one JSON value per line, each line
terminated by one line feed; a reader MUST skip a line that is not valid JSON.

**3.6** Every file and directory this document specifies is created by a process of the user that
hmz runs as. A directory this document requires to be owned by the user and not writable by
others -- the machine directory (Section 7.3.2), the directory of ssh connection sharing (Section
7.8.5), a virtual config home (Section 8.6.2) and a binary cache in a docker container (Section
9.5.2) -- MUST be refused or not used where it is not.

**3.7** hmz MUST NOT write the files Section 7.10 names, MUST NOT create, modify, replace or remove
a user configuration file (Section 8.3.2), and MUST NOT place in a workspace what Section 5.4 names.

## 4. The Home

### 4.1. Scope

Section 4 specifies the home of hmz on this machine: the location of each of its four directories,
every file and directory hmz creates in them, the format of each file a user or a tool reads, the
mode hmz sets, the lifetime of each entry, when the user can delete it, and how what an earlier
release kept in a former home is moved into them.

Out of scope:

- The epic and chat directories under `<data>/epics/` and `<data>/chats/`: Section 6.
- The keys and values of `settings.toml`: [SETTINGS].
- The content of the account directories under `<data>/providers/`: Section 8.4.
- Directories outside the home on this machine: Section 7.
- The state directory of hmz on a machine other than this machine: Section 9.
- The directory `<workspace>/.hmz/`: Section 5.
- The daemon's listeners and pairing: [NETWORK].

### 4.2. Location

**4.2.1** `<config>`, `<data>`, `<state>` and `<cache>` MUST be the absolute paths of the config
directory, the data directory, the state directory and the cache directory of the home: `humanize`
in the directory that `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_STATE_HOME` and `XDG_CACHE_HOME`
respectively name where it is an absolute path, and in `$HOME/.config`, `$HOME/.local/share`,
`$HOME/.local/state` and `$HOME/.cache` respectively otherwise. Section 9 also names directories of
other machines `<state>` and `<cache>` (Section 9.2).

### 4.3. Entries of the home

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| `<config>/`, `<data>/`, `<state>/`, `<cache>/` | the first `hmz` process to write a file under it | umask mode | directory | first file under it | never |

**4.3.1** `hmz` MUST NOT create any of `<config>`, `<data>`, `<state>` and `<cache>` before it first
writes a file under it; the first writer of a file under one MUST create every missing directory on
its path.

**4.3.2** `hmz` MUST NOT create in `<config>`, `<data>`, `<state>` or `<cache>` any entry other than
those specified in Section 4.4 to Section 4.16 and Section 7.9.

**4.3.3** `hmz` MUST NOT remove `<config>`, `<data>`, `<state>` or `<cache>`.

### 4.4. Moving a former home

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| `$HOME/.hmz/.moved`, `$HOME/.humanize/.moved` | the first `hmz` process to locate the home | umask mode | empty, then one line | every entry is moved or left | with the former home, where nothing else is left in it |
| `.<name>.<pid>.moving` beside a home directory | the process moving `<name>` | as the entry moved | the entry moved | during one move | renamed into place |

**4.4.1** The first time a process locates the home, where a former home exists and its file
`.moved` holds nothing, `hmz` MUST move the entries of `$HOME/.hmz` and then those of
`$HOME/.humanize` into the home, without printing any message, each whole and to the same name in
the directory this table gives it, and no other entry:

| Entry | Directory |
| --- | --- |
| `settings.yaml`, `.settings.yaml.lock`, `settings.yaml.migrated`, `settings.toml`, `.settings.toml.lock` | `<config>` |
| `providers/`, `epics/`, `chats/`, `flowverses/`, `flows/`, `identity/`, `ai/`, `publish/`, `trash/` | `<data>` |
| `history.jsonl`, `web-port`, `envs/` | `<state>` |
| `easytier/` | `<cache>` |

> Informative: `publish/` and `trash/` are what a release of the 2026.11 line kept; `local/` and
> `server.json` (Section 4.7.6, Section 4.12) are left where they are.

**4.4.2** `hmz` MUST NOT move an entry whose name already exists in its directory, and MUST NOT
merge two entries of one name: the entry already there is the one in use, and the one in the former
home MUST be left as it is.

**4.4.3** `hmz` MUST hold `.moved` in the former home, made empty where it is missing, locked
against every other process while it moves out of that former home, and MUST write a line into it
once every entry of Section 4.4.1 is moved or left by Section 4.4.2. Where a move fails, `hmz` MUST
leave that entry where it is, MUST continue without reporting an error, and MUST NOT write the
line, so that the next process moves it again.

**4.4.3.1** `hmz` MUST move an entry into `.<name>.<pid>.moving` beside its place and then rename it
into place; one left by a move that failed the user MAY delete while hmz is not running.

**4.4.3.2** After moving `envs/`, `hmz` MUST run `git worktree repair` in each
`<state>/envs/*/worktrees/*/`, ignoring its failure.

**4.4.4** Where a former home holds nothing but `.moved` once its entries are moved, `hmz` MUST
remove it, and where `$HOME/.hmz` or `$HOME/.humanize` is a symbolic link, the link as well. `hmz`
MUST NOT touch `$HOME/.hmz.moved-<stamp>/` or `$HOME/.hmz.moving`, which a release's
`hmz home move` left.

**4.4.5** Once its `.moved` holds a line, `hmz` MUST NOT move anything out of a former home,
whatever the home is; `$HOME/.hmz` is then the workspace directory (Section 5) of the workspace
`$HOME` alone. The user MAY delete `.moved` while hmz is not running, which has the next process
move again.

### 4.5. Settings

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| `<config>/settings.toml` | any `hmz` process writing a setting | `0600`, an existing file's mode kept | TOML [TOML], keys of [SETTINGS] | each change, by atomic replacement | never by hmz |
| `<config>/.settings.toml.lock` | any `hmz` process writing a setting | `0600` | empty | never written | never by hmz |
| `<config>/settings.yaml` | an earlier release | as found | YAML | never by hmz | renamed once converted |
| `<config>/settings.yaml.migrated` | the conversion of Section 4.5.12 | as found | YAML | once | never by hmz |

**4.5.1** `<config>/settings.toml` holds the settings of hmz, as a TOML document whose keys and
values [SETTINGS] specifies.

**4.5.2** `hmz` MUST create `<config>/settings.toml` when it first writes a setting, with mode
`0600`, and MUST keep the mode of an existing file.

**4.5.3** `hmz` MUST write `<config>/settings.toml` by atomic replacement.

**4.5.4** Each writer of `<config>/settings.toml` MUST, by `<config>/.settings.toml.lock`, keep
every other writer out while it reads the file, makes one change and writes the file.

**4.5.5** A writer that cannot keep the other writers out within 30 seconds, or cannot open
`<config>/.settings.toml.lock`, MUST proceed without keeping them out.

**4.5.6** `hmz` MUST create `<config>/.settings.toml.lock` empty, with mode `0600`, and MUST NOT
remove it.

**4.5.7** A reader of `<config>/settings.toml` MUST NOT wait for a writer, other than while it
converts the file of Section 4.5.12.

**4.5.8** `hmz` MUST treat a `<config>/settings.toml` that is missing, unreadable or not valid TOML
as holding no settings.

**4.5.9** `hmz` MUST NOT overwrite a `<config>/settings.toml` that is unreadable or not valid TOML.

**4.5.10** `hmz` MUST NOT remove `<config>/settings.toml`.

**4.5.11** The user MAY delete `<config>/settings.toml` and `<config>/.settings.toml.lock` while hmz
is not running; every setting then takes its default.

**4.5.12** Where `<config>/settings.toml` does not exist and `<config>/settings.yaml`, the settings
file of an earlier release, does, the first `hmz` process to read or write a setting MUST, keeping
the other writers out as Section 4.5.4 states, write `<config>/settings.toml` with mode `0600`,
holding the YAML mapping `<config>/settings.yaml` holds with every null value's key left out, every
key a string and a key YAML reads as true or false written `on` or `off`; and MUST then rename
`<config>/settings.yaml` to `<config>/settings.yaml.migrated`, without printing any message.

**4.5.13** `hmz` MUST NOT convert a `<config>/settings.yaml` that is unreadable, not valid YAML or
not a mapping, and MUST treat the settings file as unreadable (Section 2.5 of [SETTINGS]) until the
user corrects or removes it.

**4.5.14** Where the conversion of Section 4.5.12 cannot be written, `hmz` MUST read the settings as
it would have converted them, and MUST NOT report an error.

**4.5.15** Where `<config>/settings.toml` exists, `hmz` MUST NOT read, modify or remove
`<config>/settings.yaml` or `<config>/settings.yaml.migrated`.

### 4.6. Prompt history

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| `<state>/history.jsonl` | the terminal interface | umask mode | JSON Lines, Section 4.6.2 | each prompt line submitted | never by hmz |

**4.6.1** `<state>/history.jsonl` is a JSON Lines file holding the lines submitted at the prompt of
the terminal interface ([TUI]), in the order submitted.

**4.6.2** Each line of `<state>/history.jsonl` MUST be a JSON object with exactly the keys of the
following table:

| Key | JSON type | Required | Meaning |
| --- | --- | --- | --- |
| `at` | string | yes | the moment of submission, `YYYY-MM-DDTHH:MM:SS.ffffffZ` in UTC with microsecond precision |
| `workdir` | string | yes | the absolute path of the directory the terminal interface ran in, symbolic links resolved |
| `text` | string | yes | the submitted line |

**4.6.3** The terminal interface MUST append one line to `<state>/history.jsonl` for each submitted
prompt line, except a line that consists only of white space and a line equal to the newest line of
its history list.

**4.6.3.1** The history list of a terminal interface MUST be, as it opens, the `text` of every line of
`<state>/history.jsonl` whose `workdir` is the directory it runs in, oldest first, or of every line
of the file where no line has that `workdir`; leaving out each line that consists only of white
space and each line equal to the line before it in the list. Every line the interface then appends
MUST be added to the end of the list.

**4.6.4** `hmz` MUST NOT truncate, rewrite or remove `<state>/history.jsonl`.

**4.6.5** The user MAY delete `<state>/history.jsonl` at any time.

### 4.7. Accounts

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| `<data>/providers/`, `<data>/providers/<cli>/` | the first account made | `0700` | directory | once | never by hmz |
| `<data>/providers/<cli>/<name>/` | making the account | `0700` | Section 8.4 | Section 8.4 | the user removes the account |

**4.7.1** `<data>/providers/<cli>/<name>/` is the directory of one account, where `<cli>` is the
canonical name of a harness and `<name>` is the account name, matching
`[A-Za-z0-9][A-Za-z0-9._-]*`.

**4.7.2** `hmz` MUST create `<data>/providers/`, `<data>/providers/<cli>/` and each account
directory with mode `0700`.

**4.7.3** Section 8.4 specifies the content of an account directory.

**4.7.4** `hmz` MUST remove an account directory, with everything in it, when the user removes the
account, and MUST NOT remove it otherwise.

**4.7.5** The user MAY delete an account directory while hmz is not running; the account then no
longer exists.

**4.7.6** `hmz` MUST NOT read or write the directory `$HOME/.hmz/local/`, and the user MAY delete
that directory at any time.

> Informative: an earlier release of hmz wrote `$HOME/.hmz/local/`.

### 4.8. Flowverses

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| `<data>/flowverses/<verse>/` | adding the flowverse | umask mode | directory | once | the user removes the flowverse |
| `<data>/flowverses/<verse>/index/` | adding or updating the flowverse | umask mode | `git` clone of depth 1 | each update | with the flowverse |
| `<data>/flowverses/<verse>/.index.<random>/` | a clone in progress | umask mode | partial clone | during a clone | renamed into place; older than 60 seconds |
| `<data>/flowverses/<verse>/installed/[<owner>/]<flow>/` | installing the flow | umask mode | release files, `.installed.json` | each install or update | uninstall or update |
| `<parent>/.<flow>.<random>/` | an install in progress | umask mode | partial install | during an install | renamed into place; older than 600 seconds |

**4.8.1** `<data>/flowverses/<verse>/` holds one flowverse known to hmz, where `<verse>` is the
flowverse name; `hmz` MUST create it when the flowverse is added.

**4.8.2** `<data>/flowverses/<verse>/index/` MUST be a `git` clone of depth 1 of the index
repository of the flowverse.

**4.8.3** `hmz` MUST create `<data>/flowverses/<verse>/index/` by cloning into
`<data>/flowverses/<verse>/.index.<random>/` and renaming that directory into place.

**4.8.4** `hmz` MUST update `<data>/flowverses/<verse>/index/` by fetching the head of its remote at
depth 1 and resetting the clone to it.

**4.8.5** `hmz` MUST remove a directory `<data>/flowverses/<verse>/.index.<random>/` older than 60
seconds before it next clones the index of that flowverse.

**4.8.6** `<data>/flowverses/<verse>/installed/[<owner>/]<flow>/` holds one installed flow, where
`<owner>/` is present only for a flow the index lists under an owner.

**4.8.7** An installed flow directory MUST hold the files of the release at its commit, without
`.git` and `__pycache__` directories, every skill the flow names by URL under `skills/<skill>/`, and
the file `.installed.json`.

**4.8.8** `hmz` MUST write an installed flow into `<parent>/.<flow>.<random>/` and rename it into
place.

**4.8.9** `hmz` MUST remove a directory `<parent>/.<flow>.<random>/` older than 600 seconds before
it next installs a flow named `<flow>` into `<parent>`.

**4.8.10** `.installed.json` MUST be a JSON object with exactly the keys of the following table:

| Key | JSON type | Required | Meaning |
| --- | --- | --- | --- |
| `verse` | string | yes | the flowverse name |
| `owner` | string | yes | the owner, `""` for a flow listed without one |
| `name` | string | yes | the flow name |
| `version` | string | yes | the release installed |
| `commit` | string | yes | the commit the files were copied from |
| `repo`, `ref`, `subdir` | string | yes | as the manifest of the release states them |
| `dependencies` | object of strings | yes | maps a flow reference to a version range |
| `skills` | object of arrays of strings | yes | maps each skill URL the flow names to the list of skill names fetched for it |

**4.8.11** `hmz` MUST NOT treat as installed a directory whose `.installed.json` is missing,
unreadable, or names a `verse`, `owner` or `name` other than those of its path.

**4.8.12** `hmz` MUST remove an installed flow directory when the user uninstalls the flow or an
update replaces it.

**4.8.13** `hmz` MUST remove `<data>/flowverses/<verse>/installed/<owner>/` when the last flow in it
is removed.

**4.8.14** `hmz` MUST remove `<data>/flowverses/<verse>/` when the user removes the flowverse.

**4.8.15** `hmz` MUST NOT remove `<data>/flowverses/official/`.

**4.8.16** The user MAY delete `<data>/flowverses/` or any directory in it while hmz is not
running; the flowverses and flows it held are then neither known nor installed.

### 4.9. User flows

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| `<data>/flows/<flow>/` | the user; hmz when asked to copy a flow there | umask mode | a flow | the copy | never by hmz |
| `<data>/flows/.<flow>.<random>/` | a copy in progress | umask mode | partial copy | during the copy | renamed into place |

**4.9.1** `<data>/flows/` holds the flows of the flowverse `user`.

**4.9.2** `hmz` MUST NOT create, modify or remove an entry of `<data>/flows/`, except where the user
asks hmz to copy a flow into that directory by naming it.

**4.9.3** Where Section 4.9.2 permits a copy, `hmz` MUST write it into
`<data>/flows/.<flow>.<random>/` and rename it to `<data>/flows/<flow>/`.

### 4.10. Environment state

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| `<state>/envs/` | the first env on this machine | umask mode | Section 9.4 | Section 9.4 | Section 9.4 |
| `<state>/envs/mirrors/` | the first env in a container, service or job | umask mode | Section 9.6 | Section 9.6 | Section 9.6 |

**4.10.1** `<state>/envs/` holds the directories that hmz derives from the working directory of an
env whose env machine is this machine; Section 9.4 specifies its content.

**4.10.2** `<state>/envs/mirrors/` holds the local mirrors of envs whose env machine is a container,
a swarm service or a Slurm job; Section 9.6 specifies its content.

### 4.11. Epics and chats

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| `<data>/epics/<ws>/` | the first epic of the workspace | umask mode | Section 6 | Section 6 | never by hmz |
| `<data>/chats/<ws>/` | the first chat of the workspace | umask mode | Section 6.12 | Section 6.12 | never by hmz |

**4.11.1** `<data>/epics/<ws>/` holds the epic directories of the workspace whose workspace key is
`<ws>`; Section 6 specifies its content.

**4.11.2** `hmz` MUST NOT remove `<data>/epics/` or any directory in it, except the staging
directories specified in Section 6.11.4; it MUST move out of it the epic directories Section
6.12.14 names, whole, and no other.

**4.11.3** `<data>/chats/<ws>/` holds the chat directories of the workspace whose workspace key is
`<ws>`; Section 6.12 specifies its content. `hmz` MUST NOT remove `<data>/chats/` or any directory
in it, except as Section 6.12.10 states.

### 4.12. The former server record

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| `$HOME/.hmz/server.json` | an earlier release | as found | not specified | never by hmz | never by hmz |

**4.12.1** `hmz` MUST NOT write `$HOME/.hmz/server.json`, which an earlier release's `hmz server`
wrote; the user MAY delete it.

### 4.13. EasyTier

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| `<cache>/easytier/<version>/` | the first process to use EasyTier | umask mode | EasyTier's release binaries, executable by the user | once, after the check of [NETWORK] | never by hmz |

**4.13.1** `<cache>/easytier/<version>/` MUST hold the binaries of the release `<version>` of
EasyTier that hmz downloaded (Section 4.7 of [NETWORK]), each binary executable by the user.

**4.13.2** `hmz` MUST NOT leave in `<cache>/easytier/<version>/` a binary that has not passed the
SHA-256 check of Section 4.7 of [NETWORK], and MUST NOT download again a binary present there.

**4.13.3** The user MAY delete `<cache>/easytier/` or any directory in it while no process of hmz
uses EasyTier; `hmz` downloads it again when next needed.

### 4.14. Device identity and paired devices

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| `<data>/identity/<machine>/` | the first process to need the device identity | `0700` | directory | once | never by hmz |
| `<data>/identity/<machine>/key.pem` | as above | `0600` | PKCS #8 in PEM, unencrypted | once, by atomic replacement | never by hmz |
| `<data>/identity/<machine>/cert.pem` | as above | `0600` | X.509 certificate in PEM | with `key.pem` | never by hmz |
| `<data>/identity/<machine>/devices.yaml` | the daemon | `0600` | YAML, Section 4.14.4 | pairing, unpairing, a device seen | never by hmz |

**4.14.1** `<data>/identity/<machine>/` MUST hold the device identity of this machine (Section 2.6
of [NETWORK]), with mode `0700`, `<machine>` being the content of `/etc/machine-id` on Linux, the
`IOPlatformUUID` on macOS, and the host name up to its first `.` elsewhere and wherever that content
is missing, unreadable or empty, as in a container given no machine id, so that machines that mount
one home hold one identity each.

**4.14.2** `key.pem` in it MUST be the device's private key, PKCS #8 in PEM and unencrypted, with
mode `0600`, written by atomic replacement once, when it is first needed, and never rewritten.

**4.14.3** `cert.pem` in it MUST be the device certificate in PEM, with mode `0600`, written by
atomic replacement together with `key.pem`.

**4.14.4** `devices.yaml` in it MUST be a YAML list of mappings, one per device paired with the
daemon of this machine, with mode `0600`, written by atomic replacement by the daemon alone; each
mapping MUST have exactly the keys of the following table:

| Key | YAML type | Required | Meaning |
| --- | --- | --- | --- |
| `name` | string | yes | the name the device was paired under |
| `fingerprint` | string | yes | the device's fingerprint (Section 2.7 of [NETWORK]) |
| `added` | string | yes | UTC timestamp, when it was paired |
| `seen` | string or null | yes | UTC timestamp, when it last reached the daemon; `null` before it first did |

**4.14.5** The daemon MUST write `seen` when the device reaches it, and at most once every 60
seconds for one device.

**4.14.6** The user MAY delete `devices.yaml` while hmz is not running, which unpairs every device;
and MAY delete `<data>/identity/<machine>/` while hmz is not running, which gives this machine a
new device identity.

### 4.15. The web port

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| `<state>/web-port` | `hmz web` | umask mode | decimal digits, no line feed | the port listened on changes, by atomic replacement | never by hmz |

**4.15.1** `<state>/web-port` MUST hold the port the last `hmz web` of this home listened on, as
decimal digits without a line feed, written by atomic replacement only when that port changes.

**4.15.2** `hmz web` MUST read a `<state>/web-port` that does not hold a port from 1 to 65535 as no
port; the user MAY delete it at any time.

### 4.16. Ai-chan

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| `<data>/ai/<machine>/` | the daemon | `0700` | directory | the first conversation made | never by hmz |
| `<data>/ai/<machine>/conversations.yaml` | the daemon | `0600` | YAML, Section 4.16.2 | each change, by atomic replacement | never by hmz |
| `<data>/ai/<machine>/<id>/` | the daemon | `0700` | scratch directory | the conversation is made | the conversation is forgotten |
| `<data>/ai/<machine>/forgotten.yaml` | the daemon | `0600` | YAML list of strings | each conversation forgotten, by atomic replacement | never by hmz |

**4.16.1** `<data>/ai/<machine>/`, `<machine>` as Section 4.14.1 names it, MUST hold the Ai-chan
conversations (Section 14 of [CONCEPTS]) of the daemon of this machine, with mode `0700`, and MUST be
the workspace of every conversation of the scope `daemon`.

**4.16.2** `conversations.yaml` in it MUST be a YAML list of mappings, one per conversation not
forgotten, in the order made, with mode `0600`, written by atomic replacement by the daemon alone.
Each mapping MUST have exactly the keys of the following table, but that an entry an earlier hmz
wrote MAY lack `latest` and `updated` until the daemon next writes the file, and MAY hold a key
`network`, which a reader MUST ignore: the network is granted to every conversation (Section
14.5.3 of [CONCEPTS]).

| Key | YAML type | Required | Meaning |
| --- | --- | --- | --- |
| `id` | integer | yes | the conversation's number |
| `title` | string | yes | as Section 14 of [CONCEPTS] defines it |
| `scope` | string | yes | as Section 14 of [CONCEPTS] defines it |
| `workspace` | string | yes | as Section 14 of [CONCEPTS] defines it |
| `epic` | string | yes | as Section 14 of [CONCEPTS] defines it |
| `nous` | string | yes | as Section 14 of [CONCEPTS] defines it |
| `preset` | string | yes | as Section 14 of [CONCEPTS] defines it |
| `slot` | string | yes | a value this protocol does not specify |
| `record` | string | yes | the name of the conversation's own chat (Section 6.12.11), `""` before it has one |
| `created` | string | yes | UTC timestamp, when it was made |
| `latest` | string | yes | what was last said in it, cut short |
| `updated` | string | yes | UTC timestamp, when `latest` was said |

**4.16.3** `<data>/ai/<machine>/<id>/` MUST be the scratch directory (Section 14.2.7 of [CONCEPTS]) of
the conversation whose `id` is `<id>`, with mode `0700`, made when the conversation is made.

**4.16.4** Forgetting a conversation MUST remove its entry and its scratch directory, MUST first
add its `record`, where it has one, to `forgotten.yaml` (Section 4.16.6), and MUST NOT remove what
that names.

**4.16.5** The user MAY delete `<data>/ai/` while no daemon of this home runs, which forgets every
conversation, and after which the chat of each is a chat as any other.

**4.16.6** `forgotten.yaml` in it MUST be a YAML list of the `record` of each of the conversations
forgotten, in the order forgotten, with mode `0600`, written by atomic replacement by the daemon
alone; a reader MUST take each as naming an Ai-chan conversation (Section 14.7.4 of [CONCEPTS]).

## 5. The Workspace

### 5.1. Scope

Section 5 specifies every file, directory and `git` object that hmz creates or leaves in a
workspace and in the `git` repository holding it, and states what hmz never places there. It covers
the directory `<workspace>/.hmz/`, the files hmz writes when a flow asks it to modify an env, and
the `git` references and objects hmz adds.

Out of scope:

- The changes the agents of a flow make to a workspace as their work.
- The directories hmz derives from a workspace outside it, including worktrees and temporary
  copies: Section 9.4.
- The copy of a workspace on another machine: Section 9.

### 5.2. Terminology

**5.2.1** **`<workspace>`**: the absolute path of a workspace.

**5.2.2** **Workspace directory**: the directory `<workspace>/.hmz/`.

**5.2.3** **Repository**: the `git` repository whose working tree contains `<workspace>`, where
there is one.

### 5.3. The workspace directory

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| `<workspace>/.hmz/` | the user; hmz on the first copy of a flow | umask mode | directory | the first file under it | never by hmz |
| `<workspace>/.hmz/flows/<flow>/`, `<workspace>/.hmz/flows/<flow>.py` | the user; hmz when asked to copy a flow | umask mode | a flow | the copy | never by hmz |
| `<workspace>/.hmz/flows/.<flow>.<random>/` | a copy in progress | umask mode | partial copy | during the copy | renamed into place |

**5.3.1** `hmz` MUST NOT create the workspace directory before it first writes a file under it.

**5.3.2** Where `<workspace>/.hmz/` does not exist and `<workspace>/.humanize/` is a directory,
`hmz` MUST rename `<workspace>/.humanize/` to `<workspace>/.hmz/` the first time a process looks for
the workspace directory, unless `<workspace>/.humanize/` is `~/.humanize/`, a former home (Section
4.4).

**5.3.3** Where both `<workspace>/.hmz/` and `<workspace>/.humanize/` exist, `hmz` MUST use
`<workspace>/.hmz/`, and MUST NOT read, modify, merge or remove `<workspace>/.humanize/`.

**5.3.4** `<workspace>/.hmz/flows/` holds the flows of the flowverse `local`, each as
`<flow>/__init__.py` with the files beside it, or as `<flow>.py`.

**5.3.5** `hmz` MUST write into `<workspace>/.hmz/flows/` only where the user asks hmz to copy a
flow into the workspace, by writing the copy into `<workspace>/.hmz/flows/.<flow>.<random>/` and
renaming it to `<workspace>/.hmz/flows/<flow>/`.

**5.3.6** `hmz` MUST NOT remove the workspace directory or any entry in it.

**5.3.7** `hmz` MUST NOT create in the workspace directory any entry other than those of Section
5.3.4 and Section 5.3.5.

**5.3.8** `hmz` MUST NOT add the workspace directory to `.gitignore`, to `.git/info/exclude`, or to
any other file of the workspace or the repository.

**5.3.9** The user MAY delete the workspace directory at any time; the flows of the flowverse
`local` it held then no longer exist.

### 5.4. What hmz never places in a workspace

**5.4.1** `hmz` MUST NOT place in a workspace any skill, agent, command, hook, tool server
configuration, model declaration or instruction file for a harness, including any entry under
`.claude/`, `.agents/`, `.cursor/`, `.codex/`, `.gemini/`, `.qwen/` or `.grok/`, and any
`AGENTS.md`, `CLAUDE.md` or `.mcp.json`.

**5.4.2** `hmz` MUST NOT place in a workspace any record of an epic, any session, any trace and
any exported archive, unless the user names a path in the workspace as the destination.

**5.4.3** `hmz` MUST NOT write into a workspace any file other than those this document specifies,
except the files the agents of a flow write and the files a flow writes through its env.

### 5.5. Files written through an env

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| `.<12 hex>.hmz-tmp` beside the file written | a flow writing through a local env | umask mode | the file's new content | each write | renamed over the file |

**5.5.1** Where a flow writes a file through an env whose env machine is this machine, `hmz` MUST
write it into `.<12 hexadecimal digits>.hmz-tmp` in the directory of the file and rename that file
over it.

**5.5.2** Where a flow writes a file through an env whose env machine is not this machine, `hmz`
MUST write it as Section 9.3.4 states.

**5.5.3** A file of Section 5.5.1 left after a killed process is the residue of that process; the
user MAY delete it at any time.

### 5.6. The repository

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| `refs/hmz/snapshots/<name>` | a flow taking a snapshot | `git` | a `git` reference | the snapshot | never by hmz |
| `<index>.hmz-snapshot.<pid>` and its lock | a snapshot in progress | `git` | a `git` index | during the snapshot | the snapshot ends |

**5.6.1** Where a flow takes a snapshot of an env whose working directory is in a repository, `hmz`
MUST create the reference `refs/hmz/snapshots/<name>` in that repository, pointing at a commit
whose author and committer are `humanize <humanize@localhost>`.

**5.6.2** The default `<name>` of a snapshot MUST be the moment of the snapshot in UTC formatted
`YYYYMMDDTHHMMSS.ffffffZ`, followed by `-` and four random lowercase hexadecimal digits.

**5.6.3** A snapshot MUST NOT include `.hmz/` or `.humanize/` at the top of the working tree.

**5.6.4** While it takes a snapshot, `hmz` MUST use a temporary index file
`<index>.hmz-snapshot.<pid>` beside the index of the repository, and MUST remove it and its lock
file when the snapshot ends.

**5.6.5** `hmz` MUST NOT remove a reference of Section 5.6.1; the user MAY delete it at any time.

**5.6.6** Where a flow rewinds an env to a snapshot or commit, `hmz` MUST move what is checked out
in that worktree, the branch or a detached `HEAD`, to the commit recorded by the snapshot, with the
reflog message `hmz: rewind to <ref>`, and MUST discard any merge, cherry-pick or revert in
progress.

**5.6.7** Where a flow rewinds an env, `hmz` MUST NOT modify or remove `.hmz/` or `.humanize/` at
the top of the working tree.

**5.6.8** Where a flow adds a `git` worktree of a repository, `git` records the worktree in the
administrative directory of that repository; `hmz` MUST NOT remove that record.

**5.6.9** `hmz` MUST NOT create or modify any branch, tag, remote or configuration entry of a
repository, except as Section 5.6.1, Section 5.6.6 and Section 5.6.8 state.

## 6. Epic Records

### 6.1. Scope

Section 6 specifies the directory hmz writes for each epic: its path and name, every file in it,
the format of each record and the events it holds, the profiles, the lock file, the session and
trace directories, and the `.hmzepic` archive into which an epic is exported and from which it is
imported. Section 6.12 specifies the directory hmz writes for each chat, which is no epic.

Out of scope:

- Which paths of a harness are kept under `sessions/`: Section 8.5.
- The meaning of an epic and its states: Section 3 of [CONCEPTS].
- The format of a Chrome trace document: Section 10.5.1 of [CONCEPTS].
- Backups of an epic: Section 11 of [CONCEPTS].

### 6.2. Terminology

**6.2.1** **Epic directory** (`<epic>`): the directory hmz writes for one epic.

**6.2.2** The epic name (Section 3.2.1 of [CONCEPTS]) of an epic MUST be the last path component of its
epic directory.

**6.2.3** **Record**: a JSON Lines file in an epic directory whose lines are events.

**6.2.4** **Epic record**: the record `<epic>/epic.jsonl`, which describes the epic: the flow it
executes.

**6.2.5** **Call record**: a record `<epic>/epic.<flow>_<id>.jsonl`, which describes one call of a
flow by another flow within the epic.

**6.2.6** **Event**: one line of a record: a JSON object with the keys of the following table, and
the further keys Section 6.5, Section 6.6 and Section 6.12 specify for that event:

| Key | JSON type | Required | Meaning |
| --- | --- | --- | --- |
| `event` | string | yes | the name of the event |
| `at` | string | yes | the UTC timestamp at which hmz wrote it |

**6.2.7** **Legible form** of a string: the string with every maximal run of characters outside
`[A-Za-z0-9._@-]` replaced by one `-`, and every leading and trailing `-` removed.

**6.2.8** Every agent spec in a record MUST be spelled as Section 4.2.2 of [CONCEPTS] defines an agent
spec.

**6.2.9** **Role env spec**: an env spec as Section 2.9 of [SETTINGS] defines it, preceded by
`<role>=`.

**6.2.10** **Agent object**: a JSON object with exactly the keys of the following table:

| Key | JSON type | Required | Meaning |
| --- | --- | --- | --- |
| `agent` | string | yes | the role |
| `backend` | string | yes | the canonical name of the harness |
| `model` | string | yes | the model |
| `effort` | string | yes | the effort, `""` for the harness's default |
| `provider` | string | yes | the account, `""` for none |
| `name` | string | yes | the name of the agent filling the role, `""` in a record an earlier hmz wrote before an agent had a name |

### 6.3. The epic directory

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| `<data>/epics/<ws>/<stamp>-<hex6>/` | the process that runs the epic | umask mode | Section 6.4 to Section 6.10 | the epic begins | never by hmz |

**6.3.1** The path of an epic directory MUST be `<data>/epics/<ws>/<stamp>-<hex6>/`, where `<ws>` is
the workspace key of the workspace of the epic, `<stamp>` is the moment the epic began in UTC
formatted `YYYYMMDDTHHMMSS.mmmZ`, and `<hex6>` is six random lowercase hexadecimal digits.

**6.3.2** `hmz` MUST NOT give two epic directories created by one process the same `<stamp>`, and
MUST NOT give an epic directory a `<stamp>` earlier than that of an epic directory the same process
created before it.

**6.3.3** `hmz` MUST create the epic directory, and every missing parent, when the epic begins.

**6.3.4** `hmz` MUST treat as an epic directory only a directory under `<data>/epics/<ws>/` that
holds a regular file `epic.jsonl`; a reader listing epics MUST skip every other entry.

**6.3.5** `hmz` MUST list the epics of a workspace in ascending order of epic name.

**6.3.6** `hmz` MUST NOT remove an epic directory or any file in it.

**6.3.7** The user MAY delete an epic directory of an epic that is not running; the epic then no
longer exists.

> Informative: the epic directory holds the only copy of the sessions the epic kept (Section 6.9.6).

**6.3.8** An epic directory MUST contain no entries other than those specified in Section 6.4 to
Section 6.10.

### 6.4. Records

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| `<epic>/epic.jsonl` | the process that runs the epic | umask mode | JSON Lines of events, Section 6.5 | each event, appended | never by hmz |
| `<epic>/epic.<flow>_<id>.jsonl` | the process that runs the epic | umask mode | JSON Lines of events, Section 6.6 | each event of the call, appended | never by hmz |

**6.4.1** Every record MUST be a JSON Lines file of events.

**6.4.2** `hmz` MUST append each event to its record as one line when the event occurs, and MUST
NOT rewrite or truncate a record, except as Section 6.11.6 states.

**6.4.3** A record MUST be encoded in UTF-8, with every character outside ASCII escaped.

**6.4.4** A reader of a record MUST ignore a key it does not know, and MUST ignore an event whose
`event` it does not know.

**6.4.5** The name of a call record MUST be `epic.<flow>_<id>.jsonl`, where `<flow>` is the legible
form of the canonical reference of the called flow, or `flow` where that form is empty, and `<id>`
is six random lowercase hexadecimal digits chosen per call.

**6.4.6** `hmz` MUST write a call record for each call of a flow by a flow within the epic; one
flow called twice MUST have two call records.

**6.4.7** A call made within a called flow MUST be written in the call record of that called flow,
and not in the epic record.

### 6.5. Events of the epic record

**6.5.1** The first event of an epic record MUST be `began`, written when the epic begins, with the
keys of Section 6.2.6 and of the following table:

| Key | JSON type | Required | Meaning |
| --- | --- | --- | --- |
| `kind` | string | yes | `flow` |
| `flow` | string | yes | the flow as the user named it |
| `task` | string | yes | the task given to the flow |
| `workspace` | string | yes | the absolute path of the workspace, symbolic links resolved |
| `resumable` | boolean | yes | whether the flow declares that it can be resumed |
| `ref` | string | where known | the canonical reference of the flow |
| `picked_up` | string | for an epic that resumes another | the epic name of the epic this one resumes |
| `agents` | array of agent objects (Section 6.2.10) | yes | one per role |
| `envs` | array of strings | yes | role env specs, one per env the user gave |
| `used` | array of strings | where it differs from `envs` | role env specs stating where each env was placed |
| `params` | object | yes | the parameters given to the flow |
| `budget` | object, Section 6.5.1.1 | where a budget was given | the budget of the epic |
| `profile_flow` | `true` | where the Python of the flow is profiled | |
| `profile_environment` | `true` | where the processes of the epic are profiled | |
| `backup` | array of strings | where not empty | the names of the backup targets of the epic |
| `spelling` | integer | yes | `2`, stating that `envs` and `used` follow the spelling of Section 6.2.9 |

**6.5.1.1** The `budget` object MUST have the keys of the following table:

| Key | JSON type | Required | Meaning |
| --- | --- | --- | --- |
| `duration` | number or null | yes | seconds; `null` where none is set |
| `cost` | number, the string `"Infinity"`, or null | yes | US dollars; `"Infinity"` for an unlimited budget; `null` where none is set |
| `output_tokens` | integer or null | yes | `null` where none is set |
| `graceful` | boolean, or object of booleans with the keys `duration`, `cost` and `output_tokens` | yes | whether reaching each limit stops the epic gracefully |

**6.5.2** A reader MUST read the `envs` and `used` of a `began` event without `spelling` as an
earlier spelling, and MUST convert each to the spelling of Section 6.2.9.

**6.5.3** A reader MUST read the event `reopened`, with the key `task` (string), in an epic record
of kind `chat` (Section 6.5.19) as Section 6.12.7 specifies it for a chat record; `hmz` MUST NOT
write it into an epic record.

**6.5.4** `hmz` MUST write the event `opened` into the record of the flow that opened a session
when the harness of that session first states the identifier of the session, with the keys of the
following table:

| Key | JSON type | Required | Meaning |
| --- | --- | --- | --- |
| `agent` | string | yes | the name of the agent, never the role it fills |
| `backend` | string | yes | the canonical name of the harness |
| `provider` | string | yes | the account, `local` where the session runs under no account |
| `session` | string | yes | the identifier the harness gave the session |
| `name` | string | yes | `<agent>-<backend>@<provider>-<session>`, each of the four parts in legible form |
| `where` | string | yes | the directory holding the files of the session: `sessions/<cli>`, relative to the epic directory, where they are kept in it, and an absolute path otherwise |
| `parent` | string | for a forked session | the identifier of the session this one was forked from |
| `harness` | string | where the env machine is not this machine | `local`, `env` or the `<backend>:<name>` of a harness runtime: where the harness went, as Section 6.4.5.1 of [CONCEPTS] states |

**6.5.5** `hmz` MUST NOT write `opened` for a session whose harness never stated an identifier.

**6.5.6** `hmz` MUST write the event `called` into the record of the calling flow when a flow calls
a flow, with the keys of the following table:

| Key | JSON type | Required | Meaning |
| --- | --- | --- | --- |
| `flow` | string | yes | the canonical reference of the called flow |
| `task` | string | yes | the task the flow was called with |
| `epic` | string | yes | the file name of the call record |

**6.5.7** `hmz` MUST write the event `returned` into the record of the calling flow when a call
ends, however it ends, with the keys `flow` (string) and `epic` (string), equal to those of the
matching `called`.

**6.5.8** A reader MUST match `returned` to `called` by the value of `epic`.

**6.5.9** `hmz` MUST NOT write the event `btw` into an epic record.

> Informative: a side question is answered by a copy of the session asked, and no epic records it.

**6.5.10** A reader MUST skip a `btw` event in an epic record.

> Informative: an earlier release of `hmz` wrote `btw` events.

**6.5.11** `hmz` MUST write the event `usage` into the epic record immediately before each `ended`
of the epic record, stating what the budget of the epic counted since it began or was last
reopened, with the keys of the following table:

| Key | JSON type | Required | Meaning |
| --- | --- | --- | --- |
| `cost` | number | yes | US dollars |
| `output_tokens` | integer | yes | output tokens |
| `seconds` | number | yes | seconds |

**6.5.12** `hmz` MUST write the event `ended` as the last event of each record when the flow it
describes stops, with the key `how` (string, required): `stopped` where the flow was cancelled
from outside, ran out of budget or raised the cancellation of its flow; `failed` where it raised
any other exception; and `done` otherwise.

**6.5.13** A reader MUST take the end of an epic record as the last `ended` after the last
`reopened`, and MUST take an epic record with no such `ended` as an epic that is running or whose
process was killed, telling the two apart by the lock of Section 6.9.1.

**6.5.14** A reader MUST take the spending of an epic as the sum of all `usage` events of its epic
record.

**6.5.15** `hmz` MUST write the event `backed` into the epic record each time it backs the epic up,
with the keys of the following table:

| Key | JSON type | Required | Meaning |
| --- | --- | --- | --- |
| `to` | string | yes | the name of the backup target |
| `ok` | boolean | yes | whether the backup succeeded |
| `error` | string | yes | why it failed, `""` where `ok` is `true` |
| `why` | string | yes | one of `session`, `interval`, `end` and `manual` |

**6.5.16** `hmz` MUST write the event `imported` into the epic record as the last event when it
imports the epic, with the keys of the following table:

| Key | JSON type | Required | Meaning |
| --- | --- | --- | --- |
| `from` | string | yes | the file name of the archive, or a description of the backup it was pulled from |
| `head` | string | yes | the commit of the workspace that the archive manifest states, `""` for none |

**6.5.17** A reader MUST ignore the `backup` key of `began` and every `backed` event preceding the
last `imported` event.

**6.5.18** `hmz` MAY write `backed` and `imported` events after the last `ended` of an epic record.

**6.5.19** `hmz` MUST NOT begin an epic record whose `began` gives `kind` `chat`. An earlier `hmz`
began one for each chat, when a chat was an epic: its `began` gives `kind` `chat`, one entry of
`agents`, whose `agent` is `assistant`, its `workspace` and `task`, MAY give `prefer` and
`permission` as Section 6.12.5 specifies them, and gives no `flow`, `ref`, `picked_up`, `envs`,
`used`, `params`, `budget`, `profile_flow` or `profile_environment`. A reader MUST read it as the
record of a chat an earlier `hmz` recorded as an epic, of no flow; its epic directory MUST be moved
among the chat directories as Section 6.12.14 states, and MUST NOT be read as a chat directory
until it is (Section 8.7.10 of [CONCEPTS]).

**6.5.20** A reader MUST read a `began` that gives no `kind` as of kind `flow`, except one whose
`flow` is `chat`, which it MUST read as of kind `chat`.

**6.5.21** A reader MUST read the event `set` in an epic record of kind `chat` as Section 6.12.6
specifies it for a chat record; `hmz` MUST NOT write it into an epic record.

**6.5.22** An epic record MUST contain no events other than those of Section 6.5.

### 6.6. Events of a call record

**6.6.1** The first event of a call record MUST be `began`, with the keys of the following table:

| Key | JSON type | Required | Meaning |
| --- | --- | --- | --- |
| `flow` | string | yes | the canonical reference of the called flow |
| `task` | string | yes | the task the flow was called with |
| `workspace` | string | yes | the absolute path of the workspace, symbolic links resolved |
| `resumable` | boolean | yes | whether the called flow declares that it can be resumed |
| `under` | string | yes | the file name of the record of the calling flow |

**6.6.2** A call record MUST contain only the events `began`, `opened`, `called`, `returned` and
`ended`, each but `began` as Section 6.5 specifies it.

**6.6.3** The `ended` event of a call record MUST state how the call ended.

### 6.7. Resume journal

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| `<epic>/resume.jsonl` | the process that runs a resumable epic | umask mode | not specified | while the epic runs | never by hmz |

**6.7.1** `<epic>/resume.jsonl` is the journal of an epic whose top-level flow is resumable, with
the umask mode; `hmz` MUST NOT create it for any other epic. Its content is not specified by this
protocol.

### 6.8. Profiles

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| `<epic>/profile.jsonl` | the process that runs an epic whose processes are profiled | umask mode | JSON Lines, Section 6.8.1 | while the epic runs | never by hmz |
| `<epic>/flow-profile.jsonl` | the process that runs an epic whose flow is profiled | umask mode | JSON Lines, Section 6.8.3 | the epic ends | never by hmz |

**6.8.1** `<epic>/profile.jsonl` MUST exist only for an epic whose processes are profiled, and MUST
hold one JSON object per line with the keys of the following table:

| Key | JSON type | Required | Meaning |
| --- | --- | --- | --- |
| `event` | string | yes | `ran` where the process was first seen, `left` where it was last seen or the profile stopped |
| `pid`, `ppid` | integer | yes | the process and its parent |
| `name` | string | yes | the process name |
| `argv` | array of strings | yes | its argument vector |
| `began` | number | yes | the start of the process as the operating system states it, in seconds since the Unix epoch |
| `seen` | number | yes | the moment it was first sampled, in seconds since the Unix epoch |
| `ended` | number | yes | the moment it was last seen, in seconds since the Unix epoch |
| `threads` | array of arrays `[tid, began, ended, cpu]` | yes | one per thread; `cpu` is user and system seconds |

**6.8.2** A reader of `<epic>/profile.jsonl` MUST take, for each pair of `pid` and `began`, the last
line.

**6.8.3** `<epic>/flow-profile.jsonl` MUST exist only for an epic whose flow is profiled, and MUST
hold one JSON object per line with the keys of the following table:

| Key | JSON type | Required | Meaning |
| --- | --- | --- | --- |
| `t` | number | yes | start, in seconds since the Unix epoch |
| `dt` | number | yes | duration, in seconds |
| `stack` | array of strings | yes | each `<function> <file>:<line>`, outermost first |

**6.8.4** `hmz` MUST write `<epic>/flow-profile.jsonl` when the epic ends.

### 6.9. Other files

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| `<epic>/.held` | the process that runs the epic | `0600` | empty; an advisory lock | the epic begins or is reopened | never by hmz |
| `<epic>/host.log` | the process that runs an epic a daemon holds | `0600` | text, appended | while the epic runs | never by hmz |
| `<epic>/sessions/<cli>/` | the harness, through hmz | the harness's | the harness's own layout | each turn of a kept session | never by hmz |
| `<epic>/sessions/<cli>/.kept/<id>/` | a flow storing a session in its state | the harness's | the harness's own layout | the store | never by hmz |
| `<epic>/traces/<YYYYMMDDTHHMMSSZ>.trace.json` | a program asking for a trace | umask mode | Chrome trace | on request | never by hmz |
| `<epic>/traces/export.trace.json` | the terminal interface exporting the epic | umask mode | Chrome trace | each export, replacing the previous | never by hmz |
| `<epic>/manifest.json`, `<epic>/transcript.md` | an import | umask mode | Section 6.10 | the import | never by hmz |

**6.9.1** `<epic>/.held` MUST be an empty file of mode `0600`, on which the process executing the
epic holds an exclusive advisory lock (`flock`) from the moment the epic begins or is reopened until
`ended` is written.

**6.9.2** A reader MUST take an epic as running exactly while a shared advisory lock on
`<epic>/.held` cannot be granted.

**6.9.3** `hmz` MUST NOT remove `<epic>/.held`.

**6.9.4** `<epic>/host.log` MUST exist only for an epic a daemon holds, and MUST hold, appended in
the order written, the standard error of the process that runs the epic, including the output of
the harness processes it starts; its mode MUST be `0600`, and `hmz` MUST NOT rotate or truncate it.

**6.9.5** `<epic>/sessions/<cli>/` MUST hold the files of every session of the harness `<cli>` kept
in the epic, laid out as that harness lays them out under its own home directory; Section 8.5
specifies which paths are kept.

**6.9.6** `hmz` MUST NOT write a session into `<epic>/sessions/` and into the home directory of its
harness both.

**6.9.7** `<epic>/sessions/<cli>/.kept/<id>/`, where `<id>` is 32 lowercase hexadecimal digits, MUST
hold a copy of a session that a flow stored in its state, laid out as Section 6.9.5 states.

**6.9.8** An epic directory written by an earlier release of hmz MAY hold
`sessions/<session name>/` directories of symbolic links; a reader MUST read them as the files of
that session.

**6.9.9** `<epic>/traces/<YYYYMMDDTHHMMSSZ>.trace.json` MUST be a Chrome trace document of the epic,
written when a program asks for a trace of it without naming an output.

**6.9.10** `<epic>/traces/export.trace.json` MUST be a Chrome trace document of the epic, written
each time the terminal interface exports the epic, replacing the previous one.

**6.9.11** `<epic>/manifest.json` and `<epic>/transcript.md` MUST exist only in an epic directory
that hmz imported, as copies of the members of that name of Section 6.10.

### 6.10. The `.hmzepic` archive

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| `<destination>/<epic name>.hmzepic` | an export | `0600` | gzip-compressed POSIX tar | the export | never by hmz |
| `<destination>/.<file name>.<random>.new` | an export in progress | `0600` | partial archive | during the export | renamed over the destination |

**6.10.1** An exported epic MUST be one gzip-compressed POSIX tar archive with the file name
extension `.hmzepic` and the media type `application/vnd.hmz.epic+gzip`.

**6.10.2** The default file name of an archive MUST be `<epic name>.hmzepic`.

**6.10.3** `hmz` MUST write an archive to a temporary file `.<file name>.<random>.new` of mode
`0600` in the destination directory and rename it over the destination; the archive keeps mode
`0600`.

**6.10.4** Every member of an archive MUST be a regular file under the one directory `<epic name>/`,
with mode `0644`, owner and group `0` and empty owner and group names.

**6.10.5** An archive MUST hold exactly these members, in this order:

1. `epic.jsonl`, then every call record in ascending order of name;
2. `resume.jsonl`, `profile.jsonl` and `flow-profile.jsonl`, each where it exists;
3. `traces/<name>` for each regular file directly in `<epic>/traces/`;
4. `sessions/<session name>/<path>` for each file of each session, where `<session name>` is the
   `name` of its `opened` event and `<path>` is relative to its `where`;
5. `transcript.md`, only where the exporting program supplies a transcript;
6. `manifest.json`.

**6.10.6** `hmz` MUST replace in every member each secret it can identify by the string
`[redacted]`; Section 11.4.3 of [CONCEPTS] specifies which strings are secrets.

**6.10.7** `manifest.json` MUST be a JSON object with the keys of the following table:

| Key | JSON type | Required | Meaning |
| --- | --- | --- | --- |
| `humanize` | string | yes | the version of hmz that wrote it |
| `made` | string | yes | the UTC timestamp of the export |
| `python` | string | yes | the version of Python |
| `machine` | string | yes | a description of the platform |
| `epic` | string | yes | the epic name |
| `run` | object | yes | with the keys `flow`, `task`, `began`, `ended`, `how` (`left unfinished` where the epic has no end) and `resumable` |
| `workspace` | object | yes | with the keys `at` (string, the path) and `head` (string, the `head` of the last `imported` event where there is one, and the current commit of the workspace otherwise) |
| `agents` | array of objects | yes | with the keys `agent`, `name`, `backend`, `model`, `effort`, `provider` and `runs` (an agent spec) |
| `envs`, `used` | array of strings | yes | role env specs |
| `called` | array of objects | yes | one per call record, with the keys `flow`, `task`, `record`, `under`, `began`, `ended` and `how` |
| `sessions` | array of objects | yes | with the keys `name`, `agent`, `backend`, `provider`, `session`, `flow`, `record`, `at`, `logs` (array of the member paths held for it) and, only where `logs` is empty, `because` (string) |
| `backends` | object | yes | maps each harness to an object with the keys `command`, `executable`, `version`, `sha256` and, for a harness hmz knows, `logs` (boolean) |
| `held` | array of strings | yes | every member path, `manifest.json` last |
| `redacted` | array of strings | yes | what was redacted |

**6.10.8** A user MAY delete an archive at any time; hmz MUST NOT remove an archive it wrote to a
destination the user chose.

### 6.11. Import

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| `<data>/epics/<ws>/.<epic name>.<random>/` | an import in progress | `0700` | the extracted archive | during the import | renamed into place, or removed however the import ends |

**6.11.1** `hmz` MUST refuse to import a file whose name does not end in `.hmzepic`, that is not a
gzip-compressed tar archive, that holds other than exactly one top-level directory, whose top-level
directory name is empty, `.`, `..`, begins with `.` or contains `\`, that holds a member that is
neither a regular file nor a directory or whose path contains `..`, or that lacks
`<epic name>/epic.jsonl` or `<epic name>/manifest.json`.

**6.11.2** `hmz` MUST place an imported epic at `<data>/epics/<ws>/<epic name>/`, where `<ws>` is
the workspace key of the `workspace` of its `began` event, and MUST refuse an archive whose
`workspace` is not an absolute path.

**6.11.3** `hmz` MUST refuse to import an epic whose destination exists, and MUST NOT modify that
destination.

**6.11.4** `hmz` MUST extract an archive into a staging directory
`<data>/epics/<ws>/.<epic name>.<random>/` of mode `0700` and rename the result into place, and
MUST remove the staging directory however the import ends.

**6.11.5** `hmz` MUST move the files of each session from `sessions/<session name>/` to its `where`,
where that `where` is within the epic directory.

**6.11.6** `hmz` MUST rewrite each `opened` event whose `where` is an absolute path so that `where`
is `sessions/<backend>`, in every record of the imported epic.

**6.11.7** `hmz` MUST append `imported` to the epic record before the rename of Section 6.11.4.

### 6.12. Chat records

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| `<data>/chats/<ws>/<stamp>-<hex6>/` | the process that runs the chat | umask mode | Section 6.12.3 | the chat begins | the user deletes the chat |
| `<chat>/chat.jsonl` | as above | umask mode | JSON Lines of events, Section 6.12.4 | each event, appended | with the chat directory |
| `<chat>/.held` | as above | `0600` | Section 6.9.1 | while the chat is going | with the chat directory |
| `<chat>/sessions/` | the harness, through hmz | the harness's | Section 6.9.5 | each turn | with the chat directory |
| `<chat>/host.log` | as above | `0600` | Section 6.9.4 | while the chat is going | with the chat directory |

**6.12.1** **Chat directory** (`<chat>`): the directory hmz writes for one chat (Section 8 of
[CONCEPTS]). Its path MUST be `<data>/chats/<ws>/<stamp>-<hex6>/`, `<ws>`, `<stamp>` and `<hex6>` as
Section 6.3.1 states them for an epic directory, the chat in place of the epic, and Section 6.3.2
MUST hold for chat directories and epic directories together. The name of the chat (Section 8.2.12
of [CONCEPTS]) MUST be the last path component of its chat directory.

**6.12.2** `hmz` MUST create the chat directory, and every missing parent, when the chat begins,
and MUST treat as a chat directory only a directory under `<data>/chats/<ws>/` that holds
`chat.jsonl`. A chat directory is no epic directory: no rule of Section 6.1 to Section 6.11 holds
for it but those this section names.

**6.12.3** A chat directory MUST contain no entries other than `chat.jsonl`, the **chat record**;
`.held`, as Section 6.9 specifies the lock file of an epic directory, held while the chat is going;
`sessions/`, as Section 6.9.5 and Section 6.9.6 specify it for an epic directory; and `host.log`, as
Section 6.9 specifies it. A chat directory moved as Section 6.12.14 states MAY hold, besides,
whatever its epic directory held, which a reader MUST leave as it is.

**6.12.4** The chat record MUST be a JSON Lines file of events (Section 6.2.6), appended and never
rewritten, and MUST contain no events other than those of Section 6.12.5 to Section 6.12.8 and of
Section 6.12.13. The chat record of a chat directory moved as Section 6.12.14 states MAY hold,
besides, the events and the keys of `began` an epic record of kind `chat` held (Section 6.5.19,
Section 6.5.20), which a reader MUST read as Section 6.5 specifies them, and of no flow.

**6.12.5** The first event of a chat record MUST be `began`, with the keys of the following table:

| Key | JSON type | Required | Meaning |
| --- | --- | --- | --- |
| `task` | string | yes | the first message of the chat |
| `workspace` | string | yes | the absolute path of the workspace, symbolic links resolved |
| `agents` | array of one agent object (Section 6.2.10) | yes | its `agent` is `assistant` |
| `backup` | array of strings | where not empty | as Section 6.5.1 gives it |
| `prefer` | string | where overridden for the chat | `native` or `flow`, the preference of the chat (Section 8.9.10 of [CONCEPTS]) |
| `permission` | string | where not `workspace-write` | `read-only` or `danger-full-access`, the permission of the chat (Section 8.3.9 of [CONCEPTS]) |
| `workdir` | string | where its assistant works in a worktree | the absolute path of that worktree (Section 8.3.13 of [CONCEPTS]) |
| `env` | string | where the chat began in an env named for it, and then in place of `workdir` | the env its assistant works in, as `-e` writes one after `<role>=` (Section 8.3.15 of [CONCEPTS]) |
| `title` | string | for a fork and for a chat made from a harness session | the title of the chat as it began |
| `adopted` | string | for a chat made from a harness session | `<harness>:<id>`, the harness session it was made from (Section 8.11.4 of [CONCEPTS]) |
| `forked` | string | for a fork | the name of the chat this one is a fork of (Section 8.10.2 of [CONCEPTS]) |

**6.12.6** `hmz` MUST write the event `set` into the chat record each time the preference of the
chat is overridden, its agent is changed (Section 8.3.18 and Section 8.9.5 of [CONCEPTS]), its
permission is set (Section 8.3.10 of [CONCEPTS]), it is moved to another env (Section 8.3.16 of
[CONCEPTS]), its title is changed or it is archived or put back (Section 8.10 of [CONCEPTS]), with one or
more of the keys of the following table:

| Key | JSON type | Required | Meaning |
| --- | --- | --- | --- |
| `prefer` | string | no | `native` or `flow` |
| `agents` | array of one agent object | no | as `began` gives it |
| `permission` | string | no | `read-only`, `workspace-write` or `danger-full-access` |
| `env` | string | no | as `began` gives it |
| `title` | string | no | the title |
| `archived` | boolean | no | whether the chat is archived |

**6.12.6.1** A reader MUST read a chat as working in the env the last `env` gives, and, where no
event gives one, in the worktree `workdir` names or else in its workspace. A reader MUST take each
key of Section 6.12.6 from the last event that gives it, `began` included, MUST read a chat whose
record gives no permission as of permission `workspace-write`, one that gives no title as titled by
the first line of its `task`, and one that gives no `archived` as not archived.

**6.12.7** `hmz` MUST write `opened` into the chat record as Section 6.5.4 specifies it for an epic
record, `reopened` with the key `task` (string, required, the message that carried it on) each time
the chat is carried on, and MUST NOT write another `began` for it.

**6.12.8** `hmz` MUST write `usage` and `ended` into the chat record as Section 6.5 specifies them
for an epic record, each time the chat ends, `how` being `stopped` or `failed`, and `backed` as
Section 6.5 specifies it; a reader MUST read a chat as ended only where an `ended` follows its last
`reopened`, and as having spent the sum of its `usage` events.

**6.12.9** A fork (Section 8.10.2 of [CONCEPTS]) MUST be a new chat directory holding a copy of
`sessions/` of the chat forked, and a chat record of a `began` that gives what the chat forked
stands as, with `title` and `forked`; every `opened` event of the chat forked whose `where` is
within its chat directory, unchanged; and an `ended` whose `how` is `stopped`.

**6.12.10** `hmz` MUST NOT remove a chat directory or any file in it, except that deleting the chat
(Section 8.10.4 of [CONCEPTS]) MUST remove the chat directory whole; it MUST NOT remove the worktree a
`workdir` names. The user MAY delete a chat directory of a chat that is not going.

**6.12.11** An Ai-chan conversation (Section 14 of [CONCEPTS]) MUST be recorded as a chat is, in a chat
directory under the workspace key of the conversation's workspace. One an earlier `hmz` recorded as
an epic of kind `chat` MUST be moved as Section 6.12.14 states, and MUST go on being named by the
name it had (Section 4.16.2).

**6.12.12** A chat made from a harness session (Section 8.11.4 of [CONCEPTS]) MUST be a new chat
directory holding, under `sessions/<harness>/`, a copy of every file under the paths that harness
keeps a session in whose path under the harness's own home holds the session id, at that same path;
and a chat record of a `began` whose `task` and `title` are the title of the new chat (Section
8.11.4 of [CONCEPTS]), with `adopted`; an `opened` that gives that harness, that session id and the
`where` `sessions/<harness>`; and an `ended` whose `how` is `stopped`.

**6.12.13** `hmz` MUST place a chat downloaded from a backup target (Section 8.3.14 of [CONCEPTS]) at
`<data>/chats/<ws>/<chat name>/`, as Section 6.11.2 to Section 6.11.7 state for an imported epic,
`<data>/chats/` in place of `<data>/epics/` and the chat record in place of the epic record. It MUST
write `imported` into the chat record as Section 6.5.16 specifies it, a reader MUST read the chat
record as Section 6.5.17 states for an epic record, and the chat directory MUST then hold
`manifest.json` as Section 6.9.11 specifies it.

**6.12.14** The daemon (Section 4.1 of [PROCESSES]) MUST, each time it starts and before it
accepts a connection, move every epic directory `<data>/epics/<ws>/<name>/` whose epic
record is of kind `chat` (Section 6.5.19, Section 6.5.20) to `<data>/chats/<ws>/<name>/`, creating
every missing parent: it MUST first rename `epic.jsonl` in that directory to `chat.jsonl`, MUST
then rename the directory, and MUST change nothing else of it -- no byte of the record and no
other entry. It MUST treat a directory under `<data>/epics/<ws>/` that holds `chat.jsonl` and no
`epic.jsonl` as one whose move stopped after the first rename, and MUST finish it. It MUST hold the
lock file of the directory (Section 6.9.1) for the move, and MUST leave as it is, for a later
start, a directory whose lock another process holds, one whose destination exists, one that holds
both `epic.jsonl` and `chat.jsonl`, and one whose rename failed, whose `epic.jsonl` it MUST then
restore; it MUST write to its standard error each directory it left, and why. It MUST NOT move a
staging directory (Section 6.11.4) nor an epic directory of kind `flow`.

**6.12.14.1** `hmz` MUST place an imported epic (Section 6.11), and one downloaded from a backup
target, whose epic record is of kind `chat` at `<data>/chats/<ws>/<name>/` likewise, its
`epic.jsonl` renamed `chat.jsonl` before `imported` is appended (Section 6.11.7), and MUST refuse it
where that destination exists.

## 7. This Machine

### 7.1. Scope

Section 7 specifies every file and directory hmz creates on this machine outside the home and
outside any workspace: the machine directory in the temporary directory, the state directory, the
cache directory, the files of the daemon, the directories of ssh connection sharing, and the
temporary directories hmz creates for one process. For each it states the path, the creator, the
format, the mode, the lifetime and when the user can delete it.

Out of scope:

- The temporary directories hmz creates for a harness process, including virtual config homes:
  Section 8.
- Files on a machine other than this machine: Section 9.
- Files of the macOS app: Section 4 of [DESKTOP].
- The EasyTier binaries, the device identity and the paired devices, all in the home: Section 4.13
  and Section 4.14.

### 7.2. Terminology

**7.2.1** **Temporary directory** (`<tmp>`): the first of the directories named by the environment
variables `TMPDIR`, `TEMP` and `TMP` of the process of hmz that exists and is writable, and
otherwise the first of `/tmp`, `/var/tmp` and `/usr/tmp` that is.

**7.2.2** **Machine directory** (`<mdir>`): the directory `<tmp>/humanize-<uid>`, where `<uid>` is
the numeric user identifier of the process.

**7.2.3** **Cache directory**: the directory `humanize/` in the directory `XDG_CACHE_HOME` names
where it is set to an absolute path, and `~/.cache/humanize/` otherwise.

**7.2.4** **Process-private temporary directory**: a directory that hmz creates in `<tmp>` with a
name of the stated prefix followed by `<random>`, with mode `0700`.

**7.2.5** **State directory**: the directory `humanize/` in the directory `XDG_STATE_HOME` names
where it is set to an absolute path, and `~/.local/state/humanize/` otherwise.

### 7.3. The machine directory

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| `<mdir>` | the first `hmz` process to need an entry in it | `0700` | directory | once | never by hmz |

**7.3.1** `hmz` MUST create `<mdir>` with mode `0700` where it does not exist, the first time a
process needs an entry in it.

**7.3.2** `hmz` MUST refuse to use `<mdir>` where it is not a directory, is not owned by the user,
or is writable by its group or by others.

**7.3.3** `hmz` MUST report the refusal of Section 7.3.2 as `<mdir> is not a directory only this
user can write; remove it`.

**7.3.4** `hmz` MUST NOT locate `<mdir>` by `XDG_RUNTIME_DIR`.

**7.3.5** `hmz` MUST NOT remove `<mdir>`.

**7.3.6** `hmz` MUST create again, when it next needs it, every entry of `<mdir>` that is missing;
the user MAY delete any entry of `<mdir>` while hmz is not running.

> Informative: an operating system that cleans its temporary directory can empty `<mdir>`.

**7.3.7** `<mdir>` MUST contain no entries other than those specified in Section 7.4 to Section 7.8
and in Section 8.

### 7.4. Caches in the machine directory

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| `<mdir>/prices.json` | a process asking for prices | umask mode | JSON, Section 7.4.1 | older than 24 hours and asked for, by atomic replacement | never by hmz |
| `<mdir>/releases.json` | a process learning the newest release | umask mode | JSON, Section 7.4.4 | each fetch, by atomic replacement | never by hmz |
| `<mdir>/models/<cli>/<account>.json`, `<mdir>/models/<cli>/_local.json` | a process asking a harness for its models | umask mode | JSON, Section 7.4.5 | Section 5.8.1 of [CONCEPTS], by atomic replacement | the account is removed |
| `<mdir>/pinned/<url-digest>/<commit>/` | a process loading a pinned flow or a release | umask mode | `git` checkout | once | never by hmz |
| `<mdir>/skills/<owner>-<repo>-<digest>/` | a process starting an epic | umask mode | `git` clone | each epic that names it | never by hmz |
| `<mdir>/compiled/pi/`, `<mdir>/compiled/qwen/` | the harness | the harness's | the harness's | the harness | never by hmz |
| `<mdir>/docker-ssh/<digest>/ssh` | a process using a docker runtime over ssh | `0700`, directory `0700` | shell script | by atomic replacement | never by hmz |
| `<mdir>/tokens/<digest>` | a process naming a secret by file | `0600`, directory `0700` | the secret alone | once | its Slurm job is stopped |
| `<mdir>/harness/` | a process placing a harness in a container | umask mode | empty directory | never | never by hmz |
| `<mdir>/backup/<target>/`, `<mdir>/backup/<target>.lock` | a process backing up | umask mode | `git` clone; empty file | each backup | never by hmz |

**7.4.1** `<mdir>/prices.json` MUST be a JSON object with the keys of the following table:

| Key | JSON type | Required | Meaning |
| --- | --- | --- | --- |
| `source` | string | yes | the URL or path fetched |
| `etag` | string | yes | the entity tag of the response |
| `fetched` | number | yes | when it was fetched, in seconds since the Unix epoch |
| `date` | string | yes | the date of the price list |
| `models` | object | yes | maps a model identifier to an object with the keys `provider` (string), `name` (string) and `per_million`, the last an object with the number keys `input`, `output`, `cache_read` and `cache_write` |

**7.4.2** `hmz` MUST write `<mdir>/prices.json` by atomic replacement when it is older than 24 hours
and a process of hmz asks for prices, from the source `HUMANIZE_PRICES` names (Section 3.4.3 of
[ENVIRONMENT]), and MUST NOT write it from a source that gives any price that is not a finite
number.

**7.4.3** `hmz` MUST remove, before each fetch of prices, every file `<mdir>/.prices.json.*.new` and
`<mdir>/prices.json.*` older than 600 seconds.

**7.4.4** `<mdir>/releases.json` MUST be the JSON object `{"latest": <string>}`, the newest release
of `hmz` that the source `HUMANIZE_RELEASES` names (Section 3.4.2 of [ENVIRONMENT]); `hmz` MUST
write it by atomic replacement.

**7.4.5** `<mdir>/models/<cli>/<account>.json` and `<mdir>/models/<cli>/_local.json` MUST hold the
model catalogue of one account of the harness `<cli>`, and of the sign-in of that harness outside
any account, as a JSON object with the keys of the following table:

| Key | JSON type | Required | Meaning |
| --- | --- | --- | --- |
| `asked` | string | yes | when the harness was asked, a UTC timestamp to the second |
| `models` | array of objects | yes | each with the keys `name` (string), `efforts` (array of strings) and `swarms` (boolean) |

**7.4.6** `hmz` MUST write a model catalogue by atomic replacement.

**7.4.7** `hmz` MUST ask the harness again for a model catalogue as Section 5.8.1 of [CONCEPTS] states.

**7.4.8** `hmz` MUST remove the model catalogue of an account when it removes the account.

**7.4.9** `<mdir>/pinned/<url-digest>/<commit>/` MUST be a `git` checkout of the repository at the
URL whose digest is `<url-digest>` (16 lowercase hexadecimal digits), detached at `<commit>`, that
hmz clones for a flow reference pinned to a commit and for a release it installs.

**7.4.10** `hmz` MUST create a checkout of Section 7.4.9 by cloning into
`<mdir>/pinned/<url-digest>/.<random>` and renaming it into place, and MUST NOT remove a checkout.

**7.4.11** `<mdir>/skills/<owner>-<repo>-<digest>/`, where `<digest>` is 12 lowercase hexadecimal
digits of the SHA-256 of the URL, MUST be a `git` clone of a skill repository that a role of a flow
not installed names by URL; `hmz` MUST fetch it again on each epic that names it.

**7.4.12** `<mdir>/compiled/pi/` and `<mdir>/compiled/qwen/` MUST be cache directories of the
harnesses `pi` and `qwen`, which hmz names to them in `NODE_COMPILE_CACHE` where that variable is
not set, and whose content those harnesses write; the user MAY delete them while no process of
those harnesses runs.

**7.4.13** `<mdir>/docker-ssh/<digest>/ssh`, where `<digest>` is 16 lowercase hexadecimal digits,
MUST be an executable shell script of mode `0700`, in a directory of mode `0700`, that runs `ssh`
with the options of one docker runtime reached over ssh; `hmz` MUST write it by atomic replacement
and MUST NOT remove it.

**7.4.14** `<mdir>/tokens/<digest>`, where `<digest>` is 32 lowercase hexadecimal digits of the
SHA-256 of a secret, MUST hold that secret alone, with mode `0600`, in a directory of mode `0700`,
for a command line that names a secret by file.

**7.4.15** `hmz` MUST remove a file of Section 7.4.14 when the Slurm job whose secret it holds is
stopped, and MAY leave every other such file.

**7.4.16** `<mdir>/harness/` MUST be an empty directory that hmz mounts as the working directory of
a harness placed in a container on this machine without a working directory; `hmz` MUST NOT write
into it and MUST NOT remove it.

**7.4.17** `<mdir>/backup/<target>/` MUST be a `git` clone of the repository of the backup target
`<target>`, and `<mdir>/backup/<target>.lock` an empty file that guards that clone; `hmz` MUST NOT
remove either.

**7.4.18** `hmz` MUST NOT let more than one of its processes use a clone of Section 7.4.17 at a
time.

**7.4.19** `hmz` MUST NOT write into a backup clone any `git` configuration other than
`remote.origin.url`, `remote.origin.fetch` and, where `user.email` is not set in it, `user.name` and
`user.email`.

### 7.5. The `coganchor` builds

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| `bin/<os>-<arch>/coganchor` beside the package `hmz.coganchor` | the installer of hmz | as installed | executable | installation | uninstallation |

**7.5.1** The `coganchor` builds that hmz runs and copies to a machine other than this machine MUST
be those its installed package carries, at `bin/<os>-<arch>/coganchor` beside the package
`hmz.coganchor`, where `<os>-<arch>` is one of `linux-x86_64`, `linux-aarch64`, `darwin-x86_64` and
`darwin-aarch64`, except that `HUMANIZE_COGANCHOR` (Section 3.4.13 of [ENVIRONMENT]) MAY name
another to run on this machine.

**7.5.2** `hmz` MUST NOT build, and MUST NOT keep in `<mdir>` or the cache directory, a bundle or a
copy of `coganchor`.

**7.5.3** The user MAY delete every `<mdir>/humanize-*.pyz` and `<mdir>/*.digest` that an earlier
release of hmz left.

### 7.6. The daemon's files

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| `<mdir>/daemon.sock` | the daemon | `0600` | Unix-domain socket | the daemon starts | the daemon closes |
| `<mdir>/daemon.json` | the daemon | `0600` | not specified | the daemon starts, by atomic replacement | the daemon closes |
| `<mdir>/daemon.lock` | the daemon | `0600` | empty; a lock | never written | never by hmz |
| `<mdir>/daemon.log` | the daemon; a client starting it | `0600` | text, appended | while the daemon runs | never by hmz |
| `<mdir>/ai-<hex>.sock` | the daemon | `0600` | Unix-domain socket | an Ai-chan conversation's agent starts | that agent stops; the daemon closes |

**7.6.1** `<mdir>/daemon.sock` MUST be the Unix-domain socket on which the daemon of the user on
this machine listens (Section 3.3 of [NETWORK]), with mode `0600`.

**7.6.2** `<mdir>/daemon.json` MUST be a file of mode `0600` that the daemon writes by atomic
replacement as it starts; its content is not specified by this protocol.

**7.6.3** The daemon MUST remove a `<mdir>/daemon.sock` that no daemon listens on before it binds
the socket, and MUST remove `<mdir>/daemon.sock` and `<mdir>/daemon.json` when it closes.

**7.6.4** `<mdir>/daemon.lock` MUST be an empty file of mode `0600` that guards the daemon for its
whole life; `hmz` MUST NOT remove it.

**7.6.5** `<mdir>/daemon.log` MUST receive, appended, the standard output and standard error of the
daemon, and of each process of Section 4.2 of [PROCESSES] while that process holds no epic, with
mode `0600`; `hmz` MUST NOT rotate, truncate or remove it.

**7.6.6** The daemon MUST update the modification time of `<mdir>` and of each file of Section 7.6
at least once every 3600 seconds while it runs.

**7.6.7** The user MUST NOT delete `<mdir>/daemon.sock`, `<mdir>/daemon.json` or
`<mdir>/daemon.lock` while the daemon runs, and MAY delete `<mdir>/daemon.log` at any time.

**7.6.8** Two processes of hmz whose temporary directories differ MUST use different files of
Section 7.6, and so reach different daemons.

**7.6.9** `<mdir>/ai-<hex>.sock`, `<hex>` hexadecimal digits, MUST be a Unix-domain socket the
daemon makes for one Ai-chan conversation (Section 14 of [CONCEPTS]), with mode `0600`; the daemon MUST
make it before it starts the process of that conversation (Section 4.2 of [PROCESSES]), and MUST
remove it when that process exits and when the daemon closes.

### 7.7. Scratch directories in the machine directory

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| `<mdir>/web-<port>.html` | `hmz web` | `0600` | HTML redirect | `hmz web` starts serving | `hmz web` stops serving |
| `<mdir>/tmp<random>/` | an import, an export or a trace computation | `0700` | scratch | during the request | the request ends |
| `<mdir>/aside-<random>/` | a side question recalling an earlier epic | umask mode | sessions | while the side question is open | it closes |
| `<mdir>/.<runtime-kind>.<runtime>.lock` | a process using the runtime | umask mode | empty; a lock | never written | never by hmz |
| `<mdir>/nofolder/<random>/` | an epic or chat started in no directory | `0700` | a workspace | the epic or chat starts | Section 7.7.8 |

**7.7.1** `<mdir>/web-<port>.html`, where `<port>` is the port `hmz web` listens on, MUST be an HTML
page that redirects to the address of `hmz web`, including its access key, with mode `0600`; `hmz`
MUST remove it when `hmz web` stops serving.

**7.7.2** `hmz` MUST hold an uploaded `.hmzepic` archive in a directory `<mdir>/tmp<random>/` of
mode `0700` while it imports it, and MUST remove that directory when the request ends.

**7.7.3** `hmz` MUST hold an archive `hmz web` serves for download in a directory
`<mdir>/tmp<random>/` of mode `0700`, and MUST remove that directory when the download ends or
fails.

**7.7.4** `hmz` MUST hold a trace it computes for a transcript in a directory `<mdir>/tmp<random>/`
and MUST remove it when the computation ends.

**7.7.5** `<mdir>/aside-<random>/` MUST hold the sessions of one side question that recalls a
session of an earlier epic; `hmz` MUST remove it when the side question closes, when the interface
that asked it disconnects, or when the process that holds it exits.

**7.7.6** `<mdir>/.<runtime-kind>.<runtime>.lock`, where `<runtime-kind>` is `docker`, `swarm`,
`slurm` or `apple-container` and `<runtime>` is the name of a runtime, MUST be an empty file that
guards that runtime; `hmz` MUST NOT remove it.

**7.7.7** `hmz` MUST NOT let more than one of its processes size, create or submit containers,
services or jobs on one runtime at a time.

**7.7.8** `<mdir>/nofolder/<random>/` MUST be the directory of one folderless workspace (Section
2.3.6.1 of [CONCEPTS]), made with mode `0700`, with `<mdir>/nofolder/`, when an epic or a chat is
started in no directory. `hmz` MUST keep it while an epic or a chat of that workspace is recorded
or a process of Section 4.2 of [PROCESSES] runs in it, and MUST remove it when the last such
process exits with no epic and no chat of it recorded, and when its last chat is deleted with no
epic of it recorded and no such process running in it; `hmz` MUST do the same for a folderless
workspace an earlier hmz made in the system's temporary directory.

### 7.8. Other process-private temporary directories

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| `<tmp>/hmz-sessions-<random>/` | the process that runs an epic with no resume journal | `0700` | sessions | a flow first stores a session | the epic ends |
| `<tmp>/humanize-<random>/` | a process opening a container, service or job | `0700` | `container`, `shadow/` | the unit is made | the unit is removed |
| `<sdir>/humanize-ssh-<uid>/` | the first `ssh` sharing a connection | `0700` | control sockets | each connection | never by hmz |

**7.8.1** `hmz` MUST create a process-private temporary directory with the prefix `hmz-sessions-`
for an epic that has no resume journal when a flow of it first stores a session in its state, and
MUST remove it when the epic ends.

**7.8.2** `hmz` MUST create, for each container of a docker or Apple container env and for each
swarm service or Slurm job of an env, a process-private temporary directory with the prefix
`humanize-`, holding the file `container` (the container identifier, docker and Apple container
only) and the directory `shadow`, and MUST remove it when the container, service or job is removed.

**7.8.3** The directory of ssh connection sharing MUST be `<sdir>/humanize-ssh-<uid>/`, with mode
`0700`, holding the control sockets `ssh` creates, named `%C` or `%C-<8 hexadecimal digits>`, which
`ssh` removes 120 seconds after their last use.

**7.8.4** `<sdir>` MUST be `${XDG_RUNTIME_DIR:-<tmp>}` where the path
`<sdir>/humanize-ssh-<uid>/%C-<8 hexadecimal digits>.<16 hexadecimal digits>`, the longest name
`ssh` binds a control socket under, is at most 103 bytes long, and `/tmp` otherwise where `/tmp` is
writable.

**7.8.5** `hmz` MUST NOT create the directory of Section 7.8.3 where `HUMANIZE_SSH_REUSE` (Section
3.4.9 of [ENVIRONMENT]) turns sharing off, MUST NOT remove it, and MUST NOT share connections where
it is not a directory owned by the user that no other user is permitted to read, write or enter.

### 7.9. The state directory

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| `<shadows>/<sha16>.json` | a harness beginning to use a mirror | umask mode | JSON, Section 7.9.3 | each begin, by atomic replacement | never by hmz |
| `<shadows>/<sha16>.journal` | harness processes using the mirror | `0600` | not specified | while the mirror is used | never by hmz |
| `<shadows>/<sha16>.live` | harness processes using the mirror | `0600` | empty | while the mirror is used | never by hmz |
| `litellm/sessions/<id>.jsonl` in the state directory | the `litellm` harness | umask mode | JSON Lines, Section 7.9.9 | each turn | never by hmz |

**7.9.1** The location of the mirror records, `<shadows>`, MUST be the directory `HUMANIZE_SHADOWS`
names (Section 3.4.8 of [ENVIRONMENT]), `~` expanded, where it is set and not empty, and `shadows/`
in the state directory otherwise.

**7.9.2** For each mirror on this machine, the directory of Section 7.9.1 MUST hold `<sha16>.json`,
where `<sha16>` is the first 16 lowercase hexadecimal digits of the SHA-256 of the absolute path of
the mirror.

**7.9.3** `<sha16>.json` MUST be a JSON object with the keys of the following table, written by
atomic replacement each time a harness begins to use the mirror:

| Key | JSON type | Required | Meaning |
| --- | --- | --- | --- |
| `shadow` | string | yes | the absolute path of the mirror |
| `target` | string | yes | the machine it mirrors |

**7.9.4** `<sha16>.journal` MUST be a file of mode `0600` in which the harness processes using the
mirror record what they know of its files; its content is not specified by this protocol.

**7.9.5** `<sha16>.live` MUST be an empty file of mode `0600` that marks the mirror as used while
any harness process uses it.

**7.9.6** `hmz` MUST empty `<sha16>.journal` when a harness process begins to use the mirror while
no other harness process uses it.

**7.9.7** `hmz` MUST NOT remove the files of Section 7.9 when it removes the mirror they describe.

**7.9.8** The user MAY delete the files of Section 7.9 while hmz is not running.

**7.9.9** `litellm/sessions/<id>.jsonl` in the state directory MUST hold a session of the harness
`litellm` that is not kept in an epic, as JSON Lines whose first line and following lines are
objects with the keys of the following two tables:

| First line key | JSON type | Required | Meaning |
| --- | --- | --- | --- |
| `type` | string | yes | `session` |
| `id` | string | yes | the session identifier |
| `parent` | string | yes | the session it was forked from |
| `cwd` | string | yes | the working directory |
| `model` | string | yes | the model |
| `timestamp` | string | yes | when the session began |

| Following line key | JSON type | Required | Meaning |
| --- | --- | --- | --- |
| `type` | string | yes | `message` |
| `timestamp` | string | yes | when the message was written |
| `message` | object | yes | with the keys `role` and `content`, and further keys this protocol does not specify |

**7.9.10** `hmz` MUST NOT remove a file of Section 7.9.9, and the user MAY delete it at any time.

**7.9.11** Where a directory of the state directory listed below does not exist, `hmz` MUST move to
it the directory of the cache directory of an earlier release that it replaces, the first time a
process locates it: `shadows/` from `~/.cache/humanize/shadows/`, only where `HUMANIZE_SHADOWS` is
unset or empty; `litellm/` from `~/.cache/humanize/litellm/`; and `displaced/` from
`~/.cache/humanize/displaced/`.

**7.9.12** `hmz` MUST NOT move a directory of Section 7.9.11 into one that exists, nor merge the
two, and MUST leave it where it is where it cannot be moved.

### 7.10. Files hmz reads and never writes

**7.10.1** `hmz` MUST NOT write `~/.ssh/config`, any file it includes, or any other file under
`~/.ssh/`.

**7.10.2** `hmz` MUST NOT write `$DSH_HOME/settings.yaml`, `$DSH_HOME/.credentials.yaml` or
`$DSH_HOME/.env`.

## 8. Harness Homes

### 8.1. Scope

Section 8 specifies the files and directories hmz creates for a harness process on its harness
machine, and the files of the home directory of a harness that hmz reads, keeps elsewhere or never
writes: the virtual config homes, the account directories, the redirection of sessions into an
epic, and the process-private temporary directories of a harness process.

Out of scope:

- The layout of an epic directory: Section 6.
- How a harness is driven, and which harness supports which feature: Section 4 of [CONCEPTS].
- How an account is created and signed in: Section 5 of [CONCEPTS].
- Files on a machine on which only an env runs: Section 9.

### 8.2. Terminology

**8.2.1** **Harness home**: the directory in which a harness keeps its configuration, credentials
and sessions, located for each harness as Section 8.3.1 states.

**8.2.2** **Real harness home**: the harness home that the environment of the user locates, outside
any directory hmz creates.

**8.2.3** **User configuration file**: a file of the real harness home, or a file in the home
directory of the user that a harness reads as its configuration, that holds settings, model or
provider declarations, agents, commands, skills, hooks or tool servers.

**8.2.4** The term managed item MUST carry the meaning Section 4.2.8 of [CONCEPTS] gives it.

**8.2.5** **Virtual config home**: a process-private temporary directory on the harness machine
that hmz creates for one harness process and that the process uses as its harness home.

**8.2.6** **Kept path**: a path, relative to the harness home, at which a harness writes the files
of its sessions.

### 8.3. Real harness homes

**8.3.1** The real harness home of each harness MUST be located by the variable and default of the
following table, where a variable that is set names the directory, `<var>/<sub>` where a
sub-directory is stated, and the default applies under `$HOME` otherwise:

| Harness | Variable | Sub-directory | Default |
| --- | --- | --- | --- |
| `claude` | `CLAUDE_CONFIG_DIR` | | `~/.claude` |
| `codex` | `CODEX_HOME` | | `~/.codex` |
| `dsh` | `DSH_HOME` | | `~/.dsh` |
| `grok` | `GROK_HOME` | | `~/.grok` |
| `kimi` | `KIMI_CODE_HOME` | | `~/.kimi-code` |
| `pi` | `PI_CODING_AGENT_DIR` | | `~/.pi/agent` |
| `omp` | `PI_CODING_AGENT_DIR` | | `~/.omp/agent` |
| `qwen` | `QWEN_HOME` | | `~/.qwen` |
| `opencode` | `XDG_DATA_HOME` | `opencode` | `~/.local/share/opencode` |
| `mimo` | `XDG_DATA_HOME` | `mimocode` | `~/.local/share/mimocode` |
| `cursor-agent` | `CURSOR_CONFIG_DIR` | | `~/.cursor` |
| `mcode` | `MINIMAX_DATA_DIR` | | `~/.minimax` |
| `agy` | none | | `~/.gemini/antigravity-cli` |
| `litellm` | `XDG_STATE_HOME` | `humanize/litellm` | `~/.local/state/humanize/litellm` (Section 7.9.9) |

**8.3.2** `hmz` MUST NOT create, modify, replace or remove any user configuration file, on any
machine.

**8.3.3** The user configuration files of Section 8.3.2 MUST include `~/.claude.json`, every file
under `~/.claude/`, `~/.codex/config.toml`, `~/.grok/config.toml`, `~/.pi/agent/models.json`,
`~/.omp/agent/models.yml`, the `config.yaml` of MiniMax Code, every file under
`~/.gemini/antigravity-cli/agents/`, and the settings files of Qwen Code, opencode, MiMo Code, Kimi
Code and Cursor Agent.

**8.3.4** `hmz` MUST NOT write credentials into a real harness home, except where the user signs a
harness in outside any account and the harness itself writes them.

**8.3.5** Where a session is not kept in an epic (Section 8.5.6), `hmz` MUST leave the harness to
write that session at its kept paths in the real harness home, and `hmz` MAY copy into those paths
the files of a session that it forks or carries on.

### 8.4. Account directories

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| `<data>/providers/<cli>/<name>/provider.json` | making the account | `0600` | JSON, Section 8.4.2 | each change, by atomic replacement | the account is removed |
| `<data>/providers/<cli>/<name>/home/`, `user/`, `config/` | the harness under the account | `0700` | the harness's credential files | the harness writes them | the account is removed |
| `/dev/shm/hmz-<pid>-<16 hex>-<random>/` | a process staging credentials on Linux | `0700`, files `0600` | copies `<n>.<name>` | each read of a changed credential | the staging process ends |

**8.4.1** The account directory `<data>/providers/<cli>/<name>/` (Section 4.7) MUST hold
`provider.json`, and MAY hold the directories `home/`, `user/` and `config/`, each of mode `0700`.

**8.4.2** `provider.json` MUST be a JSON object with the keys of the following table, with mode
`0600`, written by atomic replacement:

| Key | JSON type | Required | Meaning |
| --- | --- | --- | --- |
| `cli` | string | yes | the canonical name of the harness |
| `name` | string | yes | the account name |
| `way` | string | yes | the sign-in way, default `env` |
| `env` | object of strings | yes | maps a variable name to its value |
| `args` | array of strings | yes | the arguments the account adds |
| `made` | string | yes | when the account was made, `YYYY-MM-DDTHH:MM:SSZ` |

**8.4.3** A reader of `provider.json` MUST take `cli` and `name` from the path where they differ
from the file, and MUST ignore the key `fallback`.

**8.4.4** `home/<path>` MUST hold a credential file the harness writes at `<path>` relative to its
harness home, `user/<path>` one it writes at `<path>` relative to `~`, and `config/<path>` one it
writes at `<path>` relative to `${XDG_CONFIG_HOME:-~/.config}`, each written by the harness itself
while it runs under the account.

**8.4.5** The credential files of each harness MUST be those of the following table, and no
others:

| Harness | Credential files |
| --- | --- |
| `claude` | `home/.credentials.json`, `home/.claude.json`, `user/.claude.json`, `config/anthropic` |
| `codex` | `home/auth.json` |
| `agy` | `home/antigravity-oauth-token` |
| `grok` | `home/auth.json`, `home/mcp_credentials.json` |
| `kimi` | `home/credentials`, `home/oauth` |
| `pi` | `home/auth.json`, `home/auth.json.lock` |
| `opencode`, `mimo` | `home/auth.json`, `home/mcp-auth.json` |
| `cursor-agent` | `home/cli-config.json`, `config/cursor/auth.json`, `user/.cursor/auth.json` |
| `mcode` | `home/config.yaml`, `home/auth` |
| `dsh`, `omp`, `qwen`, `litellm` | none |

**8.4.6** Where `hmz` stages copies of credential files for a harness process on Linux, it MUST
place them in `/dev/shm/hmz-<pid>-<16 hexadecimal digits>-<random>/` of mode `0700`, as files
`<n>.<name>` of mode `0600` no larger than 1 048 576 bytes each, where `<pid>` is the process that
staged them.

**8.4.7** `hmz` MUST use a staged copy of Section 8.4.6 only to answer a read of the harness
process, and MUST take it afresh from the credential file of the account once that file changes.

**8.4.8** Every write of a harness process to a credential file of which `hmz` staged a copy MUST
reach the credential file of the account directly, and MUST NOT reach the staged copy.

**8.4.9** `hmz` MUST NOT write a staged copy back to the credential file of the account.

**8.4.10** `hmz` MUST remove a staging directory of Section 8.4.6 when the process that staged it
ends, and MUST remove every such directory of the user whose `<pid>` no longer runs before it
creates another.

**8.4.11** Where a harness runs under an account under harness location env on a machine other than
this machine, `hmz` MUST place copies of the credential files on that machine as Section 9.8
states.

**8.4.12** Under harness location standalone, `hmz` MUST NOT place any credential file of an
account on the harness machine (Section 6.5.3.3 of [CONCEPTS]).

### 8.5. Sessions kept in an epic

**8.5.1** For a session kept in an epic, `hmz` MUST make the harness process read and write each
kept path at `<epic>/sessions/<cli>/<kept path>` instead of in its harness home.

**8.5.2** The kept paths of each harness MUST be those of the following table:

| Harness | Kept paths |
| --- | --- |
| `claude` | `projects`, `sessions`, `file-history`, `session-env`, `tasks`, `todos`, `plans` |
| `codex` | `sessions`, `archived_sessions`, `session_index.jsonl`, `state_*.sqlite*`, `thread_history_*.sqlite*`, `goals_*.sqlite*`, `queue_*.sqlite*`, `memories_*.sqlite*`, `thread-writer-locks`, `shell_snapshots` |
| `agy` | `conversations`, `brain`, `annotations`, `implicit`, `presence`, `conversation_summaries.db*`, `jetbox_summaries_proto.pb`, `cache/last_conversations.json` |
| `dsh` | the whole harness home, named to the harness in `DSH_HOME` |
| `grok` | `sessions`, `active_sessions.*` |
| `kimi` | `sessions`, `session_index.jsonl`, `workspaces.json`, `server/events`, `search-index`, `file-history` |
| `pi`, `omp` | `sessions` |
| `qwen` | `projects`, `tmp`, `file-history` |
| `opencode` | `opencode.db*`, `storage` |
| `mimo` | `mimocode.db*`, `storage` |
| `cursor-agent` | `chats`, `projects/*/agent-transcripts` |
| `mcode` | `v2/sqlite`, `v2/sessions`, `background-tasks` |
| `litellm` | `sessions`, written by hmz as Section 7.9.9 states |

**8.5.3** `hmz` MUST NOT change the paths of a harness process other than its kept paths, its
harness home (Section 8.6) and its credential files (Section 8.4).

**8.5.4** Where a fenced `mcode` process runs whose session is not kept, `hmz` MUST place the lock
file of MiniMax Code in `<mdir>/mcode/`.

**8.5.5** For a side question that recalls a session of an earlier epic, `hmz` MUST keep its
sessions in the directory of Section 7.7.5, and MUST NOT write them into the earlier epic.

**8.5.6** `hmz` MUST NOT keep a session in an epic, other than one of `dsh` or `litellm`, where the
harness machine can neither supervise the harness process nor link its kept paths as Section 8.5.7
states, where the harness machine is not this machine, where `HUMANIZE_SESSIONS` (Section 3.4.5 of
[ENVIRONMENT]) is `off`, `0` or `no`, or where the agent is driven outside any epic.

**8.5.7** Where this machine cannot supervise a harness process that runs in a virtual config home
(Section 8.6) and whose kept paths are each a name directly under its harness home, `hmz` MUST keep
its session in the epic through that virtual config home instead:

1. each kept path that is not a glob MUST be a symbolic link to `<epic>/sessions/<cli>/<kept
   path>`, that directory being created where the kept path is a directory, and no file being
   created where the kept path is a file;
2. each entry of the real harness home or of `<epic>/sessions/<cli>/` whose name matches a kept
   path that is a glob MUST be a symbolic link to `<epic>/sessions/<cli>/<name>`, whether or not
   that file exists there;
3. where the process creates a file in the virtual config home whose name matches a kept path that
   is a glob, `hmz` MUST move it into `<epic>/sessions/<cli>/` when it removes the virtual config
   home, unless a file of that name is there already.

### 8.6. Virtual config homes

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| a process-private temporary directory on the harness machine | the process starting the harness | `0700` | Section 8.6.3 | before the harness process starts | the harness process exits |

**8.6.1** For each process of the harnesses `claude`, `codex` and `qwen`, and for each process of
the harnesses `grok`, `pi`, `omp`, `mcode`, `agy`, `cursor-agent` and `kimi` to which hmz adds a
managed item, `hmz` MUST create a virtual config home on the harness machine before the process
starts, as Section 4.5.2 of [CONCEPTS] states.

**8.6.2** A virtual config home MUST be a directory under the temporary directory of the harness
machine, of mode `0700`, owned by the user the harness process runs as.

**8.6.3** A virtual config home MUST hold a copy of each configuration file of the real harness home
that the harness rewrites while running, merged with the managed items of the process, a
user-level skills directory holding the user's skills and the flow's, the symbolic links of Section
8.5.7 where that clause applies, and a symbolic link to each other entry of the real harness home.

**8.6.4** `hmz` MUST NOT copy a credential file into a virtual config home; the virtual config home
MUST reach each credential file of the account through a symbolic link or through the redirection
of Section 8.4.

**8.6.5** `hmz` MUST make the harness process use the virtual config home as its harness home,
through the variable of Section 8.3.1 or a command-line argument of the harness.

**8.6.6** `hmz` MUST remove a virtual config home when its harness process exits, and MUST NOT
reuse it for another process.

**8.6.7** A change a harness process makes to a copied user configuration file MUST remain in the
virtual config home and MUST NOT reach the real harness home.

**8.6.8** A write a harness process makes through a symbolic link of Section 8.6.3 MUST reach the
real harness home, or the epic where the link is one of Section 8.5.7.

**8.6.9** Where a harness process replaces a symbolic link of Section 8.6.3 with a file or a
directory, `hmz` MUST, when the process exits, write that file, or each new or changed file of that
directory, to the entry the link named, or to the account's file where Section 8.4 redirects it,
unless that entry is at least as new.

**8.6.10** `hmz` MUST deliver every managed item to a harness process only through its virtual
config home, its command-line arguments, its environment, or a process-private temporary directory
of Section 8.7.

### 8.7. Process-private temporary directories of a harness process

| Prefix | Holds | Mode | Removed when |
| --- | --- | --- | --- |
| `humanize-hook-` | `hook.sock` | `0700` | the agent or session ends |
| `humanize-tools-` | `tools.sock` | `0700` | the agent or session ends |
| `humanize-preload-` | `said.sock` | `0700` | the agent or session ends |
| `humanize-clis-` | `cli.sock`, `bin/` | `0700` | the agent or session ends |
| `hmz-dsh-` | `humanize.patch.yml` | `0700` | the agent or session ends |
| `hmz-gateway-` | `config.yaml` (`0600`) | `0700` | the agent or session ends |
| `hmz-fence-` | the fenced process's temporary files, `cache/<variable>/` | `0700` | the agent or session ends |
| `hmz-homes-` | one file per turn | `0700` | the agent or session ends; each file when its turn ends |

**8.7.1** `hmz` MUST create the directories of Section 8.7 on the harness machine with mode `0700`,
and MUST remove each when the agent or session it serves ends. A directory of Section 8.7.2 to
Section 8.7.5 MUST be created in `/tmp` rather than `<tmp>` where the path of its socket would
otherwise be longer than 103 bytes and `/tmp` is writable.

**8.7.2** A directory with the prefix `humanize-hook-` MUST hold the Unix-domain socket `hook.sock`
on which the hooks of a harness process report to hmz (Section 3.9.3 of [NETWORK]).

**8.7.3** A directory with the prefix `humanize-tools-` MUST hold the Unix-domain socket
`tools.sock` through which a harness process calls the tools a flow defines.

**8.7.4** A directory with the prefix `humanize-preload-` MUST hold the Unix-domain socket
`said.sock` on which a harness process reports what it does.

**8.7.5** A directory with the prefix `humanize-clis-` MUST hold the Unix-domain socket `cli.sock`
and the directory `bin/`, holding one executable shell script of mode `0700` for each command line a
flow defines; `hmz` MUST prepend `bin/` to the `PATH` of the harness process.

**8.7.6** A directory with the prefix `hmz-dsh-` MUST hold `humanize.patch.yml`, the configuration
patch of one `dsh` process.

**8.7.7** A directory with the prefix `hmz-gateway-` MUST hold `config.yaml`, of mode `0600`, the
configuration of one LiteLLM gateway process (Section 5.5 of [PROCESSES]), including the
credentials of its account.

**8.7.8** A directory with the prefix `hmz-fence-` MUST be the temporary directory of a fenced
process, named to it in `TMPDIR`, `TMP` and `TEMP`, and MAY hold `cache/<variable>/` for each cache
variable whose default location the fence does not let the process write.

**8.7.9** A directory with the prefix `hmz-homes-` MUST hold, for each turn of a harness that runs
under harness location env on another machine under an account, one file named by 32 lowercase
hexadecimal digits whose lines are `<VARIABLE>=<path>`, naming the directory on that machine in
which each harness home variable of the turn points; `hmz` MUST remove each such file when its turn
ends.

**8.7.10** The user MUST NOT delete a directory of Section 8.6 or Section 8.7 while its process
runs, and MAY delete it after that process ends.

## 9. Other Machines

### 9.1. Scope

Section 9 specifies everything hmz creates on a machine that an env or a harness is placed on,
including this machine where an env runs on it: the state directory, the directories derived from
the working directory of an env, the `coganchor` binary, the mirrors, the containers, swarm
services and Slurm jobs with their names and labels, and the per-turn directories; and it states
when each is removed.

Out of scope:

- How a placement chooses a machine and a runtime: Section 6 of [CONCEPTS].
- What an env offers a flow: Section 7 of [CONCEPTS] and [FLOWS].
- The process-private temporary directories of a harness process: Section 8.7.
- The workspace itself and its repository: Section 5.

### 9.2. Terminology

**9.2.1** **Target**: a machine on which hmz places an env or a harness: an ssh host, a docker or
Apple container, a swarm service, a Slurm job, a server reached over TCP, or this machine.

**9.2.2** **State directory** (`<state>`): on this machine, `<state>` of Section 4.2.1; on an ssh
host or a Slurm node, `<xdg-state>/humanize`, where `<xdg-state>` is `XDG_STATE_HOME` as the shell
hmz runs there has it where that is an absolute path, and `$HOME/.local/state` otherwise.

**9.2.3** **Binary cache** (`<cache>`): the directory on a target that holds the `coganchor`
binary: `${XDG_CACHE_HOME:-$HOME/.cache}/humanize` as the shell hmz runs there expands it on an ssh
host and on a Slurm node; `/tmp/humanize` in a container; `/tmp/humanize-<user>` in a docker
container whose runtime names the user `<user>` to execute as.

**9.2.4** **Mirror root** (`<mirrors>`): the directory on a harness machine other than this machine
that holds mirrors: `${XDG_CACHE_HOME:-$HOME/.cache}/humanize-mirrors` as the shell hmz runs there
expands it on an ssh host and on a Slurm node; `/tmp/humanize-mirrors` in a container;
`/tmp/humanize-mirrors-<user>` in a docker container whose runtime names the user `<user>`.

**9.2.5** **Workdir digest**: lowercase hexadecimal digits of a BLAKE2b digest of the absolute path
of a working directory.

### 9.3. The state directory

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| `<state>/envs/` on a target | the first env on it | umask mode | Section 9.4 | Section 9.4 | Section 9.4 |
| `<file>.humanize-<pid>-<n>.tmp` beside a file written | a write on a target | umask mode | the file's new content | each write | renamed over the file |

**9.3.1** `hmz` MUST create on a target only the entries Section 9 and Section 8 specify, besides
the files the agents and the flow write as their work.

**9.3.2** Where `<state>/envs` does not exist on an ssh host or a Slurm node, `hmz` MUST, when it
first probes that host and when the batch step of a Slurm job reached over TCP starts there, rename
to `<state>/envs` the first of these that is a directory: `<old>/envs`, where `<old>` is
`HUMANIZE_HOME` as the shell hmz runs there has it, a relative value taken under `$HOME`, and
`$HOME/.hmz` where it is unset or empty; then `$HOME/.humanize/envs`. It MUST rename it only where
`df -P` names one filesystem for it and `<state>`, MUST NOT merge it into a `<state>/envs` that
exists, and a rename that fails MUST leave it where it was and MUST NOT fail the probe or the job.
Once it is renamed, `hmz` MUST remove the directory it was in where that is empty, and MUST run
`git worktree repair` in each worktree of Section 9.4 under it.

**9.3.3** `hmz` MUST NOT create on a target other than this machine any entry of `<state>` other
than `envs/`.

**9.3.4** Where hmz writes a file on a target other than this machine, it MUST write it into
`<file>.humanize-<pid>-<n>.tmp` beside it, where `<pid>` is the writing process and `<n>` a
sequence number, and rename that file over it; a killed writer MAY leave such a file, and the user
MAY delete it at any time.

### 9.4. Directories derived from a working directory

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| `<state>/envs/<name>-<digest>/` | the first derived directory | umask mode | directory | once | never by hmz |
| `.../clones/<id>-<digest>/` | a flow asking for a temporary copy | umask mode | copy of the working directory | the copy | the copy is destroyed or its call ends, unless the epic is resumable and not ended |
| `<copy>.part.<pid>/` | a copy in progress | umask mode | partial copy | during the copy | renamed into place; its `<pid>` no longer runs |
| `<copy>.lock` on this machine | the process holding the copy | `0644` | lock | the copy is made | the copy is destroyed |
| `.../scratch/<id>-<digest>/` | a flow asking for a scratch directory | umask mode | scratch | on request | as a temporary copy |
| `.../worktrees/<ref>-<8 hex>/` | a flow adding a worktree | umask mode | `git` worktree | the worktree is added | never by hmz |

**9.4.1** `<state>/envs/<name>-<digest>/`, where `<name>` is the last component of the working
directory of an env, truncated to 32 characters, and `<digest>` its workdir digest, MUST hold
everything hmz derives from that working directory on that target.

**9.4.2** `<state>/envs/<name>-<digest>/clones/<id>-<digest>/` MUST be a temporary copy of the
working directory, where `<id>` is the identifier the flow gives the copy, truncated to 40
characters, and `<digest>` a digest of that identifier.

**9.4.3** `hmz` MUST make a temporary copy in `<copy>.part.<pid>/` and rename it into place, and
MUST remove a `<copy>.part.<pid>/` whose `<pid>` no longer runs before it makes another copy in the
same directory.

**9.4.4** `hmz` MUST remove a temporary copy when the flow destroys it or the call that made it
ends, and MUST keep it where the epic is resumable and has not ended.

**9.4.5** `hmz` MUST remove a directory of Section 9.4 by renaming it to
`<path>.part.gone.<random>.<pid>` and then removing that.

**9.4.6** On this machine, `<copy>.lock` MUST be a file of mode `0644` on which the process holding
the temporary copy holds an exclusive advisory lock; `hmz` MUST remove it when the copy is
destroyed.

**9.4.7** `<state>/envs/<name>-<digest>/scratch/<id>-<digest>/` MUST be a scratch directory a flow
asks for, with the lifetime of Section 9.4.4.

**9.4.8** `<state>/envs/<name>-<digest>/worktrees/<ref>-<8 hexadecimal digits>/` MUST be a `git`
worktree a flow adds without naming its directory, where `<ref>` is the reference checked out,
truncated to 32 characters, or `head`; `hmz` MUST NOT remove it.

**9.4.9** The user MAY delete `<state>/envs/` while no epic uses it.

### 9.5. The `coganchor` binary

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| `<cache>/coganchor-<digest16>` | the process placing a harness or env on the target | `0700` | the build of Section 7.5.1 | once per build | unused for more than 14 days, at a later copy |
| `<cache>/coganchor-<digest16>.<pid>` | a copy in progress | `0700` | partial binary | during the copy | renamed into place |

**9.5.1** `<cache>/coganchor-<digest16>`, where `<digest16>` is the first 16 lowercase hexadecimal
digits of the SHA-256 digest of its content, MUST be the build of Section 7.5.1 for the platform
that the target's `uname -sm` reports, copied to the target, with mode `0700`.

**9.5.2** `hmz` MUST create `<cache>` where it is missing; in a docker container whose runtime names
the user to execute as, `hmz` MUST give `<cache>` mode `0700` and refuse a `<cache>` that is a
symbolic link or not owned by that user.

**9.5.3** `hmz` MUST write the binary into `<path>.<pid>` and rename it into place, and MUST NOT
rewrite a binary whose name it already has.

**9.5.4** `hmz` MUST update the modification time of the binary each time it runs it.

**9.5.5** `hmz` MUST remove, each time it copies a binary to a `<cache>`, every other entry of that
`<cache>` whose name begins with `coganchor-` or begins with `humanize-` and contains `.pyz`, and
whose modification time is more than 14 days ago.

**9.5.6** The user MAY delete `<cache>` while hmz is not running on that target.

### 9.6. Mirrors

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| `<state>/envs/mirrors/<unit>/<workdir digest>/` on this machine | an env in a container, service or job | umask mode | mirror of the working directory | while the env is open | the unit is removed or found gone |
| `<mirrors>/<sha16>/` on a harness machine | a harness placed off this machine | umask mode | mirror of the workspace | while a harness uses it | never by hmz |
| `<file>.humanize-fetch` in a mirror | a fetch of `<file>` | umask mode | partial content | during the fetch | renamed into place |

**9.6.1** For an env in a container, a swarm service or a Slurm job, `hmz` MUST keep the mirror of
its working directory on this machine at `<state>/envs/mirrors/<unit>/<workdir digest>/`, where
`<unit>` is the name of the container, service or job.

**9.6.2** `hmz` MUST remove `<state>/envs/mirrors/<unit>/` when it removes the container, service or
job, and when it finds the container, service or job of a process of the user on the same host
that no longer runs.

**9.6.3** For a harness whose harness machine is not this machine, `hmz` MUST keep the mirror of the
workspace at `<mirrors>/<sha16>/` on the harness machine, where `<sha16>` is 16 lowercase
hexadecimal digits of a SHA-256 digest of the workspace, the path on the env machine and the env
machine.

**9.6.4** `hmz` MUST NOT remove a mirror of Section 9.6.3; the user MAY delete it while no harness
uses it.

**9.6.5** On every harness machine that holds a mirror, `hmz` MUST write the mirror records of
Section 7.9.

**9.6.6** A mirror MUST hold the files of the working directory it mirrors, and MAY hold, while the
content of a file is being fetched, a file `<file>.humanize-fetch`; `hmz` MUST NOT write any other
file of its own into a mirror.

**9.6.7** `hmz` MUST refuse to use as a mirror a directory that holds files and is not recorded as a
mirror, and a directory recorded as the mirror of another machine, unless the user forces it.

### 9.7. Containers, services and jobs

| Object | Created by | Name | Removed when |
| --- | --- | --- | --- |
| container, swarm service or Slurm job of an env | opening the env | Section 9.7.1 | the env closes; its process is found gone |
| GPU probe and working-directory owner probe containers | sizing a docker env | `humanize-gpus-<8 hex>`; not specified | on exit, automatically |
| `/tmp/humanize-slurm-<job id>.out` on the node | a Slurm job of an env reached over TCP | as stated | never by hmz |

**9.7.1** The name of a container, swarm service or Slurm job hmz creates for an env MUST be
`<name_prefix>-<role>-<8 hexadecimal digits>` where the docker or swarm runtime sets `name_prefix`,
and `humanize-<runtime>-<role>-<8 hexadecimal digits>` otherwise, where `<runtime>` is the name of
the runtime and `<role>` the role of the env.

**9.7.2** Each container, swarm service and Slurm job hmz creates MUST carry the labels
`humanize=<uid>`, `humanize.provider=<runtime>`, `humanize.role=<role>`,
`humanize.host=<host name of this machine>` and `humanize.pid=<process identifier>`, and
`humanize.cpus`, `humanize.memory` and `humanize.gpus` where the env sets them; an Apple container
MUST NOT carry `humanize.gpus`.

**9.7.3** A Slurm job MUST carry its labels, and `humanize.name=<job name>`, URL-encoded in its
comment.

**9.7.4** A docker container hmz creates for an env MUST mount only the working directory of the
env, at the same path, and MUST run with `HOME=/tmp`, and with `NVIDIA_VISIBLE_DEVICES=void` where
no GPU is handed to it.

**9.7.5** `hmz` MUST remove a container, swarm service or Slurm job it created when the env it
serves closes, and when it finds that the process named by its `humanize.pid` on the host named by
its `humanize.host` no longer runs.

**9.7.6** `hmz` MUST create a container named `humanize-gpus-<8 hexadecimal digits>` and a container
probing the owner of the working directory only with automatic removal on exit, each labelled
`humanize=<uid>`.

**9.7.7** A Slurm job submitted for an env reached over TCP MUST write its output to
`/tmp/humanize-slurm-<job id>.out` on its node; `hmz` MUST NOT remove that file.

**9.7.8** `hmz` MUST NOT write a batch script file for a Slurm job.

### 9.8. Per-turn directories

| Path | Created by | Mode | Format | Written when | Removed when |
| --- | --- | --- | --- | --- | --- |
| `mktemp -d` in the target's temporary directory | a turn under an account on another target | `0700`, files `0600` | `<variable>/<path>` credential copies | the turn starts | the turn ends |
| the path of Section 8.7.8 on a target | a fenced harness process | `0700` | the fenced process's temporary files | the process starts | never by hmz |
| missing directories of `~` the fence lets the process write | a fenced harness process | `0700` | directories | the process starts | never by hmz |

**9.8.1** For each turn of a harness that runs natively on a target other than this machine under
an account whose credential files are in its harness home, `hmz` MUST create on that target, with
umask `077`, a directory by `mktemp -d` in the temporary directory of the target, and MUST give it
mode `0700`.

**9.8.2** The directory of Section 9.8.1 MUST hold each credential file of the account at
`<variable>/<path>`, where `<variable>` is the lowercase name of the harness home variable and
`<path>` the path of the file under that home, each with mode `0600`; `hmz` MUST name the directory
to the harness in that variable and in `XDG_CONFIG_HOME`.

**9.8.3** `hmz` MUST remove the directory of Section 9.8.1 when the turn ends, and MAY leave it
where the connection to the target is lost.

**9.8.4** For a fenced harness process on a target other than this machine, `hmz` MUST create its
temporary directory at the path of Section 8.7.8 on the target, with mode `0700`, and MUST NOT
remove it.

**9.8.5** For a fenced harness process, `hmz` MUST create, with mode `0700`, each missing directory
of the home directory of the user that the fence lets the process write and whose name has no `.`,
and MUST NOT remove it.

### 9.9. Lifetimes after an epic

**9.9.1** `hmz` MUST NOT leave, after an epic ends, any container, swarm service or Slurm job it
created for that epic, any `<state>/envs/mirrors/<unit>/` of it, or any per-turn directory of
Section 9.8.1, except as Section 9.6.2 and Section 9.8.3 permit.

**9.9.2** After an epic ends, `hmz` MUST leave on a target only these entries of its own:

1. the temporary copies and scratch directories of a resumable epic (Section 9.4.2 and Section
   9.4.7);
2. the worktrees of Section 9.4.8;
3. `<cache>` and the binaries in it (Section 9.5);
4. the mirrors of Section 9.6.3 and their records;
5. the Slurm output files of Section 9.7.7;
6. the directories of Section 9.8.4 and Section 9.8.5;
7. the residue files of Section 9.3.4.

## 10. Security Considerations

This section states no requirement of its own. It names the properties stated elsewhere in this
document on which the security of a user's machine, credentials and work depends.

- **Settings.** A settings file that hmz creates, and its lock file `<config>/.settings.toml.lock`,
  have mode `0600` (Section 4.5.2 and Section 4.5.6); what the settings file holds is specified in
  [SETTINGS].
- **Accounts.** `<data>/providers/`, each `<data>/providers/<cli>/` and each account directory are
  created with mode `0700`, and `provider.json` with mode `0600` (Section 4.7.2, Section 8.4.1 and
  Section 8.4.2).
- **Device identity.** The device key is kept in a directory of mode `0700` in a file of mode
  `0600`, is written once and never rewritten, and the paired devices are kept in a file of mode
  `0600` written by the daemon alone (Section 4.14).
- **The workspace.** hmz places no skill, hook, tool server configuration or instruction file for a
  harness in a workspace, and no record of an epic or session there unless the user names such a
  destination (Section 5.4.1 and Section 5.4.2).
- **Downloads.** hmz keeps in `<cache>/easytier/<version>/` no downloaded binary that has not passed
  its check (Section 4.13.2).
- **Archives.** An exported archive is written with mode `0600`, and every secret hmz can identify
  is replaced in each of its members by `[redacted]` (Section 6.10.3 and Section 6.10.6). An
  archive is refused on import where it holds a member that is neither a regular file nor a
  directory, a member path containing `..`, or other than exactly one top-level directory, and an
  import never modifies an existing destination (Section 6.11.1 and Section 6.11.3).
- **The machine directory.** It has mode `0700` and is refused where it is not a directory, is not
  owned by the user, or is writable by its group or by others (Section 7.3.1 and Section 7.3.2).
  The socket, record, lock and log of the daemon, the secret files under `<mdir>/tokens/` and the
  redirect page holding the access key of `hmz web` each have mode `0600` (Section 7.4.14, Section
  7.6 and Section 7.7.1).
- **Files never written.** hmz never creates, modifies, replaces or removes a user configuration
  file on any machine, and never writes a file under `~/.ssh/` (Section 7.10.1 and Section 8.3.2).
- **Credentials.** Credential files of an account are held in directories of mode `0700`, staged
  copies of them have mode `0600` in a directory of mode `0700` that is removed when the staging
  process ends, and no credential file is copied into a virtual config home (Section 8.4.1, Section
  8.4.6, Section 8.4.10 and Section 8.6.4). Under harness location standalone no credential file of
  an account is placed on the harness machine, and credential files placed on another target for a
  turn are held with mode `0600` in a directory of mode `0700` that is removed when the turn ends,
  except where the connection to the target is lost (Section 8.4.12 and Section 9.8.1 to Section
  9.8.3). The configuration of a LiteLLM gateway, which holds its account's credentials, has mode
  `0600` (Section 8.7.7).
- **What is left behind.** After an epic ends, hmz leaves on a target only the entries Section
  9.9.2 lists, and no container, swarm service, Slurm job or per-turn credential directory except
  as Section 9.9.1 permits.

## 11. References

### 11.1. Normative References

- **[RFC2119]** Bradner, S., "Key words for use in RFCs to Indicate Requirement Levels", BCP 14, RFC
  2119, March 1997, <https://www.rfc-editor.org/info/rfc2119>.
- **[RFC8174]** Leiba, B., "Ambiguity of Uppercase vs Lowercase in RFC 2119 Key Words", BCP 14, RFC
  8174, May 2017, <https://www.rfc-editor.org/info/rfc8174>.
- **[TOML]** Preston-Werner, T., et al., "TOML: Tom's Obvious Minimal Language", version 1.0.0,
  January 2021, <https://toml.io/en/v1.0.0>.
- **[CONCEPTS]** "The Humanize Protocol: Core Concepts and Functional Behaviour", [`concepts.md`](../concepts.md).
- **[TUI]** "The Humanize Protocol: Terminal Interface", [`tui/tui.md`](../tui/tui.md).
- **[DESKTOP]** "The Humanize Protocol: Desktop Application", [`desktop/desktop.md`](../desktop/desktop.md).
- **[FLOWS]** "The Humanize Protocol: The Flow API", [`sdk/flows.md`](../sdk/flows.md).
- **[SETTINGS]** "The Humanize Protocol: Settings", [`settings.md`](settings.md).
- **[ENVIRONMENT]** "The Humanize Protocol: Environment", [`environment.md`](environment.md).
- **[NETWORK]** "The Humanize Protocol: Network", [`network.md`](network.md).
- **[PROCESSES]** "The Humanize Protocol: Processes", [`processes.md`](processes.md).
