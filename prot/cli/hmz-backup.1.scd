hmz-backup(1)

# NAME

hmz-backup - back epics up to git repositories, and download them again

# SYNOPSIS

*hmz backup run* _EPIC_ [*--to* _TARGET_]... [*--no-wait*] [*--timeout* _SECONDS_]

*hmz backup list* [*--target* _TARGET_]

*hmz backup pull* _KEY_ *--target* _TARGET_

Every form also takes *--json*, *--daemon* _NAME_ and *--no-color*.

# DESCRIPTION

A group of declared commands (see *hmz*(1)) on backup targets, the git
repositories of the settings that epics are backed up to. _EPIC_ is an epic's
name as *hmz runs list* prints it; _TARGET_ a backup target's name; _KEY_
_MACHINE_/_WORKSPACE_/_EPIC_ as *list --target* prints it, or an epic's or chat's
name alone.

*run*
	Has the daemon back _EPIC_ up to the targets *--to* names, else those the
	epic was started with, else the default targets, and waits until each has
	taken it or refused, writing a line per target that took it. A target that
	refused makes the command a refusal. A wait that outlasts *--timeout* ends
	as a daemon that did not answer in time; the backup carries on, and
	interrupting it does not stop it either. An unknown target, or an epic with
	no target, is refused and nothing is backed up.

*list*
	Lists the backup targets, or with *--target* the epics and chats that target
	holds, with their keys.

*pull*
	Has the daemon download the epic or chat _KEY_ names from the target, and
	writes its name. A name alone that matches no entry, or entries from more
	than one machine, is refused and nothing is downloaded.

# OPTIONS

*--to* _TARGET_
	*run*: a target to back up to. Repeatable.

*--no-wait*
	*run*: queue the backup and end without waiting.

*--timeout* _SECONDS_
	*run*: an integer bound on the wait; 600 by default; 0 or less is as
	*--no-wait*.

*--target* _TARGET_
	*list*: the target whose entries to list. *pull*: the target to download
	from; required.

*--json*, *--daemon* _NAME_, *--no-color*
	As every declared command takes them (see *hmz*(1)).

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0* done; *1* the daemon refused, a target did not take the epic, or the key
names no entry or more than one; *2* usage error; *3* the daemon cannot be
reached or did not answer in time, the wait of *run* among them; *130*
interrupted.

# ENVIRONMENT

*NO_COLOR*, *FORCE_COLOR*, *TERM*
	Whether escapes are written.

# FILES

None.

# EXAMPLES

Back an epic up to the target *lab* and wait for it:

```
hmz backup run 20261117T100000.000Z-ab12cd --to lab
```

Download an epic of another machine from *lab*:

```
hmz backup pull box/~/project/20261117T100000.000Z-ab12cd --target lab
```
