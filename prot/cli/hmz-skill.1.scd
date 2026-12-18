hmz-skill(1)

# NAME

hmz-skill - install, list and remove the hmz skill for using the CLI

# SYNOPSIS

*hmz skill add* [*--for* _HARNESS_]... [*--dir* _PATH_]

*hmz skill list* [*--for* _HARNESS_]... [*--dir* _PATH_]

*hmz skill rm* [*--for* _HARNESS_]... [*--dir* _PATH_] [*-y*]

*hmz skill show*

Every form also takes *--json* and *--no-color*.

# DESCRIPTION

A group of declared commands (see *hmz*(1)) that are local: they ask no daemon
to do anything, take no *--daemon*, never exit 3, and read and write only the
files of the user running them. *add*, *list* and *rm* ask this machine's
daemon, starting it where none runs, where each harness loads skills from
(*harnesses.skills*), unless the line gives *--dir* and no *--for*. A file that
cannot be read or written is a refusal, and so is a daemon not reached; under
*--json* a refusal's code is *0*, and *503* for a daemon not reached.

The hmz skill is a directory *hmz* holding *SKILL.md*, and *reference.md* where
*SKILL.md* would be longer than 500 lines. *SKILL.md* begins with YAML front
matter holding *name* (*hmz*), *description*, and *metadata* with *written-by*
(*hmz skills add*, the mark every release writes, so that a skill an earlier
release wrote stays hmz's own) and *hmz-version*. A skill whose *written-by*
is not *hmz skills add* is foreign, and no command changes it.

The places of a line are the skills directory of each harness *--for* names and
the directory *--dir* gives.

*add*
	Writes the skill into each place, making missing directories, replacing
	hmz's own skill. Without a place, the skills directories of the harnesses
	installed here; none is a refusal. A foreign skill in any place refuses the
	whole line, writing nothing.

*list*
	For each place: the harness, whether it is installed, its skills directory,
	and the skill's state there: *absent*, *foreign*, *current* or *older*.
	Without a place, every harness's skills directory, then every other
	directory a harness loads skills from that holds a skill *hmz*.

*rm*
	Removes hmz's own skill from each place, asking for each without *--yes*;
	where nobody can be asked, refused and nothing removed. A foreign skill in a
	place the line names is refused; elsewhere passed over.

*show*
	The files *add* would write now; writes no file.

# OPTIONS

*--for* _HARNESS_
	*add*, *list*, *rm*: a harness, by any name *-a* of *hmz-run*(1) takes.
	Repeatable. An unknown harness, or one with no skills directory, is
	refused.

*--dir* _PATH_
	*add*, *list*, *rm*: a skills directory, *~* expanded, relative to the
	current directory; empty is a usage error.

*-y*, *--yes*
	*rm*: do not ask.

*--json*, *--no-color*
	As every declared command takes them (see *hmz*(1)).

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0* done; *rm* also where there was nothing to remove or nothing was
answered yes; *1* refused; *2* usage error; *130* interrupted.

# ENVIRONMENT

*HOME*
	Where *~* in *--dir* is. The skills directories of the harnesses are where
	this machine's daemon finds them, under its own *HOME*, *XDG_CONFIG_HOME*
	and the variable that moves each harness's home.

# FILES

_SKILLS_/hmz/SKILL.md, _SKILLS_/hmz/reference.md
	Written by *add*, read by *list*, removed by *rm*.

_MDIR_/daemon.sock
	The socket of this machine's daemon.

# EXAMPLES

```
hmz skill add --for claude
hmz skill list
hmz skill rm --dir ~/.agents/skills -y
```
