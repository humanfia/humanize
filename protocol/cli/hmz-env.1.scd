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

*hmz env trust* [*--env* _ENV_] _PATH_

*hmz env distrust* [*--env* _ENV_] _PATH_

Every form also takes *-t*/*--target* _NAME_, *--json*, *--no-color*,
*-q*/*--quiet* and *-v*/*--verbose*; every form but *trust* and *distrust* takes
*-w*/*--workspace* _DIR_, *--slot* _SLOT_ and *--chat* _ID_; every form but *list*
and *exec* takes *--env* _ENV_.

# DESCRIPTION

A group of declared commands (see *hmz*(1)) on the environments of a host. The
host is that of *--slot* in workspace *-w* (current directory by default; the
workspace's own host without *--slot*), or with *--chat* the host that chat
runs in. No command starts a host: an absent host is refused. The environment
is selected by *id*, else *chain*, else *role* matching *--env*, else the first
available and open environment.

*list*
	Lists the environments of the host.

*ls*, *stat*, *read*, *find*, *search*
	List a directory (*.* by default); stat one entry; write raw file bytes to
	standard output; find paths containing _NAME_; search content matches as
	_PATH_:_LINE_:_COLUMN_:_TEXT_.

*write*, *mkdir*, *mv*, *rm*
	Write standard input or *--from* to _PATH_; create directories; move; or
	delete recursively (asking first unless *-y*).

*exec*
	Runs _ARGV_ in the environment of *--env* for at most *--seconds*, writing
	the last 1048576 bytes of its standard output and standard error to the
	same streams.

*git*
	Operates on the environment's git repository: *status*, *diff* (*--staged*),
	*log*, *snapshots*, *stage*, *unstage*, *discard* (asks unless *-y*),
	*commit*, and *rewind* (asks unless *-y*).

*term*
	*open* opens or reattaches (*--term*) an interactive PTY (or returns handle
	under *--json*); *~.* after a newline or *SIGINT* detaches leaving the
	terminal running. *list* lists terminals; *close* closes one.

*trust*, *distrust*
	Trust the project settings of the repository _PATH_ is in as they are now,
	or forget that. A session whose project holds settings its harness would
	act on is refused until they are trusted, and again after they change.
	_PATH_ is of the machine of *--env* (this one by default); one not beginning
	*/* or *~* is resolved against the current directory on this machine.

# OPTIONS

*-w*, *--workspace* _DIR_, *--slot* _SLOT_, *--chat* _ID_
	Select the target host.

*--env* _ENV_
	Environment by id, chain or role (*exec*: role; *trust*, *distrust*: the
	machine, _DRIVER_[*@*_PROVIDER_] as *-e* of *hmz-run*(1) writes it).

*--offset* _N_, *--length* _N_
	*read*: byte offset and maximum length (up to 1048576).

*--limit* _N_
	*find* (default 20000), *search* (default 2000), *git log* (default 50).

*--regex*, *--case*, *--glob* _GLOB_
	*search*: regex mode, case sensitivity, and path glob filter.

*--from* _FILE_, *--if-match* _ETAG_
	*write*: local source file and optimistic concurrency etag.

*--seconds* _N_
	*exec*: timeout in seconds (1–3600, default 120).

*--staged*, *-A*/*--all*, *-a*/*--all*, *-m*/*--message* _TEXT_, *--amend*
	*git*: diff, staging, and commit options.

*--term* _ID_, *--cols* _N_, *--rows* _N_
	*term open*: terminal ID and initial dimensions.

*-t*, *--target* _NAME_, *--json*, *-y*, *--yes*, *--no-color*, *-q*, *--quiet*, *-v*, *--verbose*
	Global options (see *hmz*(1)).

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0*
	Done.

*1*
	Refused, or confirmation not answered yes.

*2*
	Usage error.

*3*
	Target controller cannot be reached.

*5*
	*exec* only: the executed command exited non-zero or timed out.

*130*
	Interrupted.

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
hmz env trust ~/project
```
