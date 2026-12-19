hmz-epic(1)

# NAME

hmz-epic - start, follow and steer epics, and list, read back, export and import them

# SYNOPSIS

*hmz epic start* _FLOW_ [_TASK_] [*-a* _ROLE_=_SPEC_]... [*-e* _ROLE_=_SPEC_]...
\[*-p* _KEY_=_VALUE_]... [*--resume*] [*--resume-from* _EPIC_] [*--backup* _NAME_]...
\[*--no-backup*] [*--profile-flow*] [*--profile-environment*] [*--remember*]
\[*--scratch*] [*--away*] [*--follow*]

*hmz epic attach* [*--no-replay*]

*hmz epic say* _TEXT_ [*--to* _WHO_]

*hmz epic answer* [_TEXT_] [*-q* _ID_] [*--value* _JSON_]

*hmz epic face* _QUESTION_

*hmz epic stop* [*--force*]

*hmz epic quit*

*hmz epic board* [_KEY_ [_VALUE_]] [*--remove*]

*hmz epic claim* [_ROLE_...] [*--take*] [*--no-replay*]

*hmz epic release* _ROLE_

*hmz epic afk* [_ROLE_] [*--back*]

*hmz epic status*

*hmz epic list* [*--workspace* _PATH_] [*--status* _STATUS_] [*--flow* _NAME_]
\[*-q* _TEXT_] [*--offset* _N_] [*--limit* _N_]

*hmz epic show* _NAME_

*hmz epic trace* _NAME_

*hmz epic timeline* _NAME_ [*--spans*]

*hmz epic span* _NAME_ _ID_ [*--layout* _LAYOUT_]

*hmz epic export* _NAME_ [*-o* _FILE_] [*--artifacts*]

*hmz epic import* _FILE_ [*--there*]

*hmz epic usage* [*--days* _N_] [*--workspace* _PATH_]

Every form also takes *--json*, *--daemon* _NAME_ and *--no-color*; every form
from *start* to *status* also takes *-w* _DIR_ and *--slot* _SLOT_.

# DESCRIPTION

A group of declared commands (see *hmz*(1)) on epics. The commands from *start*
to *status* act on one host, the one *-w* and *--slot* name, whether an epic is
going on it or not; the commands from *list* to *usage* act on the epics the
daemon keeps, each named by _NAME_, an epic's name as *list* writes it.

## On a host

Each command below but *status* attaches to the host as one more interface and
lets go of it before it exits; only *start* starts a host, and each of the
others is refused where the daemon holds none. Refusals of the daemon or host are written
in the words they were refused with.

*start*
	Starts an epic of _FLOW_ with _TASK_, what no option gives left to the
	daemon's defaults, writes a line naming the epic, its workspace and slot,
	and exits; with *--follow* it then follows as *attach*. *-a*, *-e* and *-p*
	are read as *hmz-run*(1) reads them.

*attach*
	Writes each message of the host as it comes, the history kept first. Under
	*--json* each message is one JSON line on standard output, unchanged and in
	order. Exits 0 where no epic is going once the history is written; else
	once the epic ends, 1 where it ended *failed*, *crashed* or *refused*, or the
	host or the connection went first. Exiting never stops the epic.

*say*
	Says _TEXT_ to the epic: to *--to*, else as the answer of a question that
	listens for any line, else to the first agent with a turn open.

*answer*
	Answers the question *-q* names, or the one waiting (refused, code *409*,
	where none or several wait), with _TEXT_ and/or *--value*. An answer that
	does not fit is refused and the question stays waiting.

*face*
	Writes the HTML face of a waiting question to standard output exactly, with
	no line feed added; refused (*404*) where the question is not waiting or has
	no face.

*stop*, *quit*
	Stop, or force, the epic; close the host, keeping the epic's record.

*board*
	Set (_KEY_ _VALUE_), remove (*--remove*) or read the lines of the epic's
	board.

*claim*, *release*
	Claim roles for this command and follow as *attach*; each non-empty line of
	standard input answers the oldest waiting question of a claimed role. The
	claims end with the command. *release* leaves the role claimed by no one.

*afk*
	Set a role, or every role, away until set back; an away role's questions
	are answered with nothing.

*status*
	The host's state, flow, epic and task, then each waiting question.

## Kept by the daemon

*list*
	The epics that match, newest first: name, how it ended, flow, start and
	task.

*show*, *trace*, *timeline*, *span*
	The epic's fields; its trace by session; its timeline by process and track
	(with *--spans*, each span); one span of the timeline.

*export*
	Has the daemon export the epic as one archive, copies it to this machine,
	and writes its absolute path. The file is replaced atomically, and left as
	it was where the export fails. What the run's flow registered is always in
	it as records; with *--artifacts*, the bytes of those files are carried too.
	An archive carries only what its manifest's *artifacts.carried* says it does.

*import*
	Copies _FILE_ to the daemon and has it import the epic; an epic already
	there is refused. The bytes of the files the run registered are checked
	against the archive's manifest and records, and kept with the epic. An
	archive whose bytes are not what it says it carries is refused; a backup
	never carries them. Writes *Imported* _NAME_.

*usage*
	Totals what the epics and chats spent over the last *--days* days, today
	included, by flow (chats as the flow *chat*), by day and in all. A cost is
	summed over those whose cost is known; a total that leaves one out says so,
	and is not exact: not the whole of what they spent, nor a bound on it either
	way.

A file of this machine that cannot be read or written is refused with status 1.

# OPTIONS

## On a host

*-a*, *--agents* _ROLE_=_SPEC_
	*start*: what an agent role runs. Repeatable.

*-e*, *--envs* _ROLE_=_SPEC_
	*start*: where an environment role is. Repeatable.

*-p*, *--params* _KEY_=_VALUE_
	*start*: a flow param or *budget.* limit. Repeatable.

*--resume*
	*start*: resume the epic *hmz run*(1) *--resume* picks up: the newest of the
	flow in the workspace that no epic picked up, passing over one that is going
	and one that saved no progress; refused where anything else stands in its
	way, never an older epic in its place.

*--resume-from* _EPIC_
	*start*: resume _EPIC_, refused where it cannot be picked up now; wins over
	*--resume*. Under a finite *budget.cost*, with either, what the epics it goes
	on from spent counts against that cost.

*--backup* _NAME_
	*start*: a backup target in place of the defaults. Repeatable.

*--no-backup*
	*start*: back up to no target.

*--profile-flow*, *--profile-environment*
	*start*: profile as *hmz-run*(1) does.

*--remember*
	*start*: have the workspace remember the roles, params and budget.

*--scratch*
	*start*: start in a new folderless workspace.

*--away*
	*start*: set every role away first.

*--follow*
	*start*: follow the epic once started.

*--no-replay*
	*attach*, *claim*: without the history kept.

*--to* _WHO_
	*say*: an agent, a session _AGENT_/_N_, or *outworlder:*_ROLE_.

*-q*, *--question* _ID_
	*answer*: the question.

*--value* _JSON_
	*answer*: the answer as a JSON value of the question's schema.

*--force*
	*stop*: force the epic.

*--remove*
	*board*: remove the line _KEY_.

*--take*
	*claim*: take the roles from another interface.

*--back*
	*afk*: set back rather than away.

*-w*, *--workspace* _DIR_
	The host's workspace.

*--slot* _SLOT_
	The host's slot; *""* by default; *exec:* starts a new host.

*--json*, *--daemon* _NAME_, *--no-color*
	As every declared command takes them (see *hmz*(1)).

*-h*, *--help*
	Write the help and exit 0.

## Kept by the daemon

*--workspace* _PATH_
	*list*, *usage*: only this workspace, sent as an absolute path made on this
	machine: *~* expanded, made absolute, normalised by its text. Every
	workspace by default.

*--status* _STATUS_
	*list*: *running*, *done*, *failed*, *stopped* or *unfinished*.

*--flow* _NAME_
	*list*: only epics of this flow.

*-q*, *--query* _TEXT_
	*list*: only epics whose task, flow or name contains _TEXT_.

*--offset* _N_
	*list*: the number of newest matching epics skipped.

*--limit* _N_
	*list*: the most listed, 1 to 200, 50 by default.

*--spans*
	*timeline*: also each span.

*--layout* _LAYOUT_
	*span*: the layout the id was read from; refused where the epic was laid out
	again since.

*-o*, *--output* _FILE_
	*export*: the file, or a directory (made where missing) where it exists or
	ends in a separator, read as written with no *~* expansion. The working
	directory and the daemon's file name by default.

*--artifacts*
	*export*: carry the bytes of the files the run registered, not only the
	records of them; those bytes are not scrubbed.

*--there*
	*import*: import _FILE_ from the daemon's own machine, copying nothing.

*--days* _N_
	*usage*: days counted back, 1 to 365, 30 by default.

*--json*, *--daemon* _NAME_, *--no-color*
	As every declared command takes them (see *hmz*(1)).

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0* done; of a command that follows, the epic ended neither *failed*, *crashed*
nor *refused*, or none was going; *1* the daemon or host refused, the followed
epic failed or its host or connection went, or a file of this machine cannot
be read or written; *2* usage error; *3* the daemon cannot be reached; *130*
interrupted; an epic going on a host goes on.

# ENVIRONMENT

*HOME*
	What a leading *~* of *--workspace* _PATH_ stands for.

*NO_COLOR*, *FORCE_COLOR*, *TERM*
	Whether escapes are written.

# FILES

_MDIR_/daemon.sock
	The socket of this machine's daemon.

_DESTINATION_/_EPIC_.hmzepic, or the file *-o* names
	Written by *export*.

_FILE_
	Read by *import* without *--there*.

# EXAMPLES

```
hmz epic start ralph_loop "fix the flaky test" -a coder=claude/claude-opus-5:high -p budget.cost=5 --follow
hmz epic answer -q 2 yes
hmz epic stop --force
hmz epic list --status failed --limit 10
hmz epic export 20261117T100000.000Z-ab12cd -o ~/archives/
hmz epic usage --days 7
```
