hmz-runs(1)

# NAME

hmz-runs - list, read back, export and import epics, and total their spend

# SYNOPSIS

*hmz runs list* [*--workspace* _PATH_] [*--status* _STATUS_] [*--flow* _NAME_] [*-q* _TEXT_]
\[*--offset* _N_] [*--limit* _N_]

*hmz runs show* _NAME_

*hmz runs trace* _NAME_

*hmz runs timeline* _NAME_ [*--spans*]

*hmz runs span* _NAME_ _ID_ [*--layout* _LAYOUT_]

*hmz runs export* _NAME_ [*-o* _FILE_]

*hmz runs import* _FILE_ [*--there*]

*hmz runs usage* [*--days* _N_] [*--workspace* _PATH_]

Every form also takes *--json*, *--daemon* _NAME_ and *--no-color*.

# DESCRIPTION

A group of declared commands (see *hmz*(1)) on the epics the daemon keeps. _NAME_
is an epic's name, as *list* writes it.

*list*
	The epics that match, newest first: name, how it ended, flow, start and
	task.

*show*, *trace*, *timeline*, *span*
	The epic's fields; its trace by session; its timeline by process and track
	(with *--spans*, each span); one span of the timeline.

*export*
	Has the daemon export the epic as one archive, copies it to this machine,
	and writes its absolute path. The file is replaced atomically, and left as
	it was where the export fails.

*import*
	Copies _FILE_ to the daemon and has it import the epic; an epic already
	there is refused. Writes *Imported* _NAME_.

*usage*
	Totals what the epics and chats spent over the last *--days* days, today
	included, by flow (chats as the flow *chat*), by day and in all.

A file of this machine that cannot be read or written is refused with status 1.

# OPTIONS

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

*--there*
	*import*: import _FILE_ from the daemon's own machine, copying nothing.

*--days* _N_
	*usage*: days counted back, 1 to 365, 30 by default.

*--json*, *--daemon* _NAME_, *--no-color*
	As every declared command takes them (see *hmz*(1)).

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0* done; *1* the daemon refused, or a file of this machine cannot be read or
written; *2* usage error; *3* the daemon cannot be reached; *130* interrupted.

# ENVIRONMENT

*HOME*
	What a leading *~* of *--workspace* stands for.

*NO_COLOR*, *FORCE_COLOR*, *TERM*
	Whether escapes are written.

# FILES

_DESTINATION_/_EPIC_.hmzepic, or the file *-o* names
	Written by *export*.

_FILE_
	Read by *import* without *--there*.

# EXAMPLES

```
hmz runs list --status failed --limit 10
hmz runs export 20261117T100000.000Z-ab12cd -o ~/archives/
hmz runs usage --days 7
```
