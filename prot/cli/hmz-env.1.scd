hmz-env(1)

# NAME

hmz-env - work in the environments of a chat or an epic: their files, git and terminals

# SYNOPSIS

*hmz env list*

*hmz env* *ls* [_PATH_] | *stat* _PATH_ | *mkdir* _PATH_ | *mv* _PATH_ _TO_

*hmz env read* _PATH_ [*--offset* _N_] [*--length* _N_]

*hmz env find* [_NAME_] [*--limit* _N_]

*hmz env search* _QUERY_ [*--regex*] [*--case*] [*--glob* _GLOB_] [*--limit* _N_]

*hmz env write* _PATH_ [*--from* _FILE_] [*--if-match* _ETAG_]

*hmz env rm* _PATH_ [*-y*]

*hmz env exec* [*--seconds* _N_] [*--env* _ROLE_] *--* _ARGV_...

*hmz env git* *status* | *log* [*--limit* _N_] | *snapshots*

*hmz env git diff* [*--staged*] [_PATH_...]

*hmz env git* *stage* | *unstage* | *discard* [*-y*] _PATH_... | *-A*

*hmz env git commit* *-m* _TEXT_ [*--amend*] [*-a*]

*hmz env git rewind* _REF_ [*-y*]

*hmz env term open* [*--term* _ID_] [*--cols* _N_] [*--rows* _N_]

*hmz env term* *list* | *close* _TERM_

Every form also takes *-w* _DIR_, *--slot* _SLOT_, *--chat* _ID_, *--json*,
*--daemon* _NAME_ and *--no-color*; every form but *list* and *exec* takes
*--env* _ENV_.

# DESCRIPTION

A group of declared commands (see *hmz*(1)) on the environments of a host. The
host is that of *--slot* in the workspace *-w* (the current directory by
default; the workspace's own host without *--slot*), or with *--chat* the host
that chat goes on in. No command starts a host: a host the daemon does not hold
is refused, and a chat no host holds with *This chat has folded away.* The
environment is the one whose *id*, else *chain*, else *role* is *--env*, else
the first available and open, else the first; none so named, or none listed,
is refused with status 1.

*list*
	The environments of the host.

*ls*, *stat*, *read*, *find*, *search*
	List a directory (*.* by default); one entry; the bytes of a file, alone,
	to standard output; at most *--limit* paths containing _NAME_ (case
	ignored), of the files git tracks or does not ignore, else all outside
	*.git* and *node_modules*; matches of _QUERY_ as _PATH_:_LINE_:_COLUMN_:_TEXT_.

*write*, *mkdir*, *mv*, *rm*
	Write standard input or *--from* to _PATH_; make a directory and its
	parents; move; delete a path and everything under it, asking first.

*exec*
	Runs _ARGV_ in the environment of the role *--env* (the host's first by
	default), for at most *--seconds*, as its flow would, writing the last
	1048576 bytes of its standard output and standard error to the same streams.

*git*
	Works the git repository of the environment's working directory; refused
	without git. *status*, *diff* (unified, *--staged* for the index), *log*
	(newest first), *snapshots* (oldest first). *stage*, *unstage* and *discard*
	take paths or *-A*, not both nor neither, and write the paths acted on;
	*discard* asks first. *commit* writes the new head. *rewind* resets the
	working tree to a snapshot, asking first.

*term*
	*open* opens a terminal, or comes back to *--term*, and without *--json*
	carries it on the standard streams until it exits, writing
	*[exited with status* _N_*]* to standard error; standard input that is a
	terminal is put in raw mode, and *~.* after a line break, or *SIGINT*,
	leaves the terminal running and exits 0. With *--json* it only opens it.
	*list* lists the terminals; *close* closes one.

# OPTIONS

*-w*, *--workspace* _DIR_
	The workspace of the host.

*--slot* _SLOT_
	The host in the workspace.

*--chat* _ID_
	The host the chat goes on in, whatever *-w* and *--slot* say.

*--env* _ENV_
	The environment, by id, chain or role. *exec*: the role.

*--offset* _N_
	*read*: the byte reading starts at.

*--length* _N_
	*read*: the most bytes read, at most 1048576.

*--limit* _N_
	*find*: the most files listed, 20000 by default. *search*: the most matches,
	2000 by default. *git log*: the most commits, 50 by default.

*--regex*
	*search*: read _QUERY_ as a regular expression.

*--case*
	*search*: match case.

*--glob* _GLOB_
	*search*: only the files whose path matches.

*--from* _FILE_
	*write*: the local file to write from; standard input by default.

*--if-match* _ETAG_
	*write*: write only where the file's etag is _ETAG_, or, empty, where there
	is no file; otherwise refused, the file unchanged.

*--seconds* _N_
	*exec*: the most seconds the command runs, 1 to 3600, 120 by default.

*--staged*
	*git diff*: the staged changes.

*-A*, *--all*
	*git stage*, *unstage*, *discard*: every changed path.

*-a*, *--all*
	*git commit*: stage every changed path first.

*-m*, *--message* _TEXT_
	*git commit*: the message. Required.

*--amend*
	*git commit*: amend the last commit.

*--term* _ID_
	*term open*: the terminal to come back to.

*--cols* _N_, *--rows* _N_
	*term open*: the size; the calling terminal's, else 80 by 24.

*-y*, *--yes*
	*rm*, *git discard*, *git rewind*: do not ask.

*--json*, *--daemon* _NAME_, *--no-color*
	As every declared command takes them (see *hmz*(1)).

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0* done; *1* the daemon refused, or *rm*, *git discard* or *git rewind* was not
answered yes; *2* usage error; *3* the daemon cannot be reached; *5* *exec*
only: the command exited non-zero or was stopped at its time limit; *130*
interrupted.

# ENVIRONMENT

*NO_COLOR*, *FORCE_COLOR*, *TERM*
	Whether escapes are written.

# FILES

The file *--from* names
	Read by *write*.

# EXAMPLES

```
hmz env ls src --chat 3f2a
hmz env exec --chat 3f2a -- pytest -q
hmz env git diff --staged
printf 'hello\n' | hmz env write notes.txt --if-match ''
```
