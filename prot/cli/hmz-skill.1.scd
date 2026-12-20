hmz-skill(1)

# NAME

hmz-skill - install, list and remove the hmz skill for using the CLI

# SYNOPSIS

*hmz skill add* [*--for* _HARNESS_]... [*--dir* _PATH_]

*hmz skill list* [*--for* _HARNESS_]... [*--dir* _PATH_]

*hmz skill rm* [*--for* _HARNESS_]... [*--dir* _PATH_] [*-y*]

*hmz skill show*

Every form also takes global options *--json*, *--no-color*, *-q*/*--quiet* and
*-v*/*--verbose*.

# DESCRIPTION

A group of declared commands (see *hmz*(1)) that operate locally on the calling
user's filesystem: they take no *-t*/*--target* and never exit 3 unless the
local controller is needed to query harness skill directories
(*harnesses.skills*) and cannot be reached. When *--dir* is given without
*--for*, no controller is contacted.

The *hmz* skill is a directory *hmz* holding *SKILL.md* (and *reference.md*
when *SKILL.md* would exceed 500 lines). *SKILL.md* starts with YAML front
matter containing *name* (*hmz*), *description*, and *metadata* with
*written-by* (*hmz skills add*) and *hmz-version*. Any skill whose *written-by*
differs is treated as foreign and is never overwritten or removed.

*add*
	Writes the skill into each target directory (those named by *--for* and
	*--dir*, or all installed harnesses when omitted), creating missing parent
	directories and replacing any existing *hmz*-owned skill. A foreign skill
	in any target directory refuses the entire command before writing.

*list*
	Reports each target harness/directory, installation status, path, and
	skill state (*absent*, *foreign*, *current*, or *older*).

*rm*
	Removes *hmz*-owned skills from each target directory, prompting unless
	*-y*/*--yes* is given. Refuses if a foreign skill is explicitly targeted.

*show*
	Outputs the files *add* would write without modifying disk.

# OPTIONS

*--for* _HARNESS_
	*add*, *list*, *rm*: harness name (repeatable).

*--dir* _PATH_
	*add*, *list*, *rm*: explicit skills directory (*~* expanded).

*--json*, *-y*, *--yes*, *--no-color*, *-q*, *--quiet*, *-v*, *--verbose*
	Global options (see *hmz*(1)).

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0*
	Done; for *rm*, also when nothing needed removal or nothing was confirmed.

*1*
	Refused.

*2*
	Usage error.

*3*
	Local controller unreachable when querying harness skill directories.

*130*
	Interrupted.

# ENVIRONMENT

*HOME*
	Expands leading *~* in *--dir*.

# FILES

_SKILLS_/hmz/SKILL.md, _SKILLS_/hmz/reference.md
	Written by *add*, inspected by *list*, removed by *rm*.

_MDIR_/daemon.sock
	The Unix socket of this machine's controller.

# EXAMPLES

```
hmz skill add --for claude
hmz skill list
hmz skill rm --dir ~/.agents/skills -y
```
