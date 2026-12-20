hmz-backup(1)

# NAME

hmz-backup - back epics up to git repositories, and download them again

# SYNOPSIS

*hmz backup run* _EPIC_ [*--to* _DEST_]... [*--no-wait*] [*--timeout* _SECONDS_]

*hmz backup list* [*--from* _DEST_]

*hmz backup pull* _KEY_ *--from* _DEST_

Every form also takes global options *-t*/*--target* _NAME_, *--json*,
*--no-color*, *-q*/*--quiet* and *-v*/*--verbose*.

# DESCRIPTION

A group of declared commands (see *hmz*(1)) on backup destinations, the git
repositories configured in settings that epics and chats are backed up to.
_EPIC_ is an epic name as *hmz run list* prints it; _DEST_ is a configured
backup destination name; _KEY_ is _MACHINE_/_WORKSPACE_/_EPIC_ as
*list --from* prints it, or an epic/chat name alone.

Note that global *-t*/*--target* selects the controller target (*local* by
default), whereas *--to* and *--from* select backup destinations.

*run*
	Backs up _EPIC_ to each *--to* destination (or the epic's configured
	destinations, or default destinations), waiting until each succeeds or
	refuses unless *--no-wait* is given. A timeout exits 3 while the backup
	continues on the controller.

*list*
	Lists configured backup destinations, or with *--from* lists the epics and
	chats stored in _DEST_ with their keys.

*pull*
	Downloads the epic or chat identified by _KEY_ from _DEST_ onto the target
	controller and writes its name. Refused if an unqualified name matches zero
	or multiple entries.

# OPTIONS

*--to* _DEST_
	*run*: backup destination to push to. Repeatable.

*--from* _DEST_
	*list*: backup destination whose entries to list. *pull*: backup
	destination to download from (required).

*--no-wait*
	*run*: queue the backup and return without waiting.

*--timeout* _SECONDS_
	*run*: maximum seconds to wait (default 600; 0 or less behaves as
	*--no-wait*).

*-t*, *--target* _NAME_, *--json*, *--no-color*, *-q*, *--quiet*, *-v*, *--verbose*
	Global options (see *hmz*(1)).

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0*
	Done.

*1*
	Refused, backup destination rejected the epic, or ambiguous/missing key.

*2*
	Usage error.

*3*
	Target controller unreachable or wait timed out.

*130*
	Interrupted.

# ENVIRONMENT

*NO_COLOR*, *FORCE_COLOR*, *TERM*
	Whether escapes are written.

# FILES

None.

# EXAMPLES

Back an epic up to destination *lab* and wait for completion:

```
hmz backup run 20261117T100000.000Z-ab12cd --to lab
```

Download an epic from *lab*:

```
hmz backup pull box/~/project/20261117T100000.000Z-ab12cd --from lab
```
