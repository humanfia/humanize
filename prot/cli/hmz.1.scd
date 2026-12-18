hmz(1)

# NAME

hmz - Runs AI coding agents on your own machines, as chats, and as epics that run flows.

# SYNOPSIS

*hmz*

*hmz* *--version*

*hmz* *-h* | *--help*

*hmz* _COMMAND_ [_ARGS_...]

*python -m hmz* [same as *hmz*]

# DESCRIPTION

With an empty command line, *hmz* opens the terminal interface in the calling
process, on the current directory as its workspace, on this machine's daemon,
starting the daemon where none runs. It starts no epic. An interactive
terminal can offer to migrate earlier paths before opening the interface.
See *hmz-migrate*(1).

*hmz --version* writes *hmz* _VERSION_ and a line feed to standard output.
*--version* is taken only as the whole command line.

Where the first argument is a command, every later argument, *-h* and *--help*
included, is handed to that command unchanged. Any other first argument is a
usage error, but an old spelling (see *Old spellings*). _COMMAND_ is one of:
*account*, *ai*, *aside*, *backup*, *chat*, *daemon*, *driver*, *env*, *epic*,
*flow*, *flowverse*, *help*, *host*, *migrate*, *notice*, *nous*, *remote*,
*run*, *runtime*, *secret*, *settings*, *skill*, *update*, *web*, *workspace*.
Each has its page *hmz-*_COMMAND_(1).

*python -m hmz* behaves exactly as *hmz* with the same command line.

Before anything else, *hmz* sets its core size limit (*RLIMIT_CORE*), soft
and hard, to one byte, or to zero where its hard limit is zero; every program
it starts inherits it. Where the limit cannot be set, *hmz* logs why at the
warning level and goes on.

## Conventions of every command

- A long option is taken only when written in full; a proper prefix of one is a
  usage error.
- *-h* and *--help* write the command's help to standard output and exit 0.
- Standard output holds only what a program reading it is to parse: help,
  version, answers, NDJSON streams, JSON documents and the listings a page
  names. Every diagnostic goes to standard error.
- Escapes are written to a stream only where the first that holds of these says
  so: *NO_COLOR* set and non-empty (no); *TERM* is *dumb* (no); *FORCE_COLOR*
  set, non-empty and not *0* (yes); the stream is a terminal (yes); otherwise
  no.
- No command writes the value of a credential. A URL is written with its user
  information and credentials removed.

## Declared commands

*account*, *ai*, *aside*, *backup*, *chat*, *driver*, *env*, *epic*, *flow*,
*flowverse*, *help*, *host*, *notice*, *nous*, *remote*, *runtime*, *secret*,
*settings*, *skill* and *workspace*, with every command under them, are
declared commands. For each:

- A group named with no command under it writes its help and exits 0.
- Its help states its usage, arguments, options, examples, output, the fields
  of its JSON document and its exit statuses; *hmz help --json* writes the same
  as data. It takes no argument, prints no field and exits with no status its
  help does not state.
- It takes *--json* (write one JSON document), *--daemon* _NAME_ (the daemon to
  ask, as *hmz remote* names it; this machine's by default; given at most once
  unless its page says it writes to more than one daemon) and *--no-color*, but
  where its page says otherwise.
- Under *--json* it writes exactly one JSON document and a line feed to
  standard output, and nothing to standard error, but where its page says
  otherwise. Where the daemon or the command refused, where the daemon cannot be
  reached or did not answer in time, and for a usage error found after the line
  was parsed, that document is *prot/cli/schemas/error.schema.json*: _code_ is
  the daemon's error code where the daemon answered one, *503* where the daemon
  cannot be reached, *504* where it did not answer in time, *400* for the usage
  error, and *0* where the command itself refused; but for a command that
  writes to more than one daemon, given *--daemon* more than once, it is the
  document of several daemons (below).
- Without *--json*, a failure is written to standard error as
  *hmz* _COMMAND_*:* _MESSAGE_. A line the parser refuses is a usage error
  written so and ending with status 2, under *--json* too.
- A usage error found after the line was parsed ends with status 2 before the
  daemon is asked to change anything, though it may have been asked what the
  command needed to read to find the error. Given several daemons, it ends the
  call of the daemon it was found for, and what the daemons before it did
  stays done.
- A command that removes what cannot be brought back takes *-y*/*--yes*.
  Without it, it asks *[y/N]* on standard error where standard input is a
  terminal and *--json* is absent, and otherwise refuses; an answer that is not
  *y* or *yes* changes nothing and exits 1.
- *-w*/*--workspace* _DIR_ names a workspace of the daemon's machine. A _DIR_
  beginning *~* is sent as written; any other is sent as an absolute path read
  against the current directory, links not followed. Absent, the current
  directory is sent unless its page says otherwise.
- Interrupted by *SIGINT*, it exits 130 and writes nothing more; what the
  daemon holds goes on.
- A command whose page says it writes to more than one daemon takes *--daemon*
  any number of times. Given two or more, each daemon is sent the same call in
  the order named, standard input read once; under *--json* the document is
  *prot/cli/schemas/daemons.schema.json*; the exit status is the highest any
  daemon's outcome has.

*run*, *web*, *update*, *migrate* and *daemon* read their own line, as their
pages say.

## Old spellings

This release accepts the spellings of the release before it that changed,
listed below; the next release accepts none of them.

- An old spelling takes the line it took and does what its new spelling does,
  ending with the same exit status.
- Unless *--json* or *--events* is given as an option, it first writes to
  standard error one line naming the old spelling and the new one.
- *hmz help* followed by an old spelling, and an old spelling followed by *-h*
  or *--help*, write the help of the new spelling, after that line where it is
  written.
- An old group named with no command under it is the new group its entry
  names first. Under an old group, only the commands listed with it are taken.
- No help, no document of *hmz help --json*, no completion script and no skill
  that *hmz skill add* writes offers an old spelling as a command to run; the
  skill's *written-by* mark (see *hmz-skill*(1)) is a mark, not a command.

*hmz exec*
	*hmz run*.

*hmz runs* with *list*, *show*, *trace*, *timeline*, *span*, *export*, *import*, *usage*
	*hmz epic* with the same.

*hmz hosts* with *list*, *open*, *detach*, *stop*
	*hmz host* with the same.

*hmz btw* with *ask*, *sessions*, *list*, *show*, *leave*
	*hmz aside* with the same.

*hmz notices* with *list*, *follow*
	*hmz notice* with the same.

*hmz workspaces* with *list*, *add*, *forget*, *browse*, *complete*
	*hmz workspace* with the same.

*hmz flows* with *list*, *show*, *backends*, *check*, *setup*, *fork*
	*hmz flow* with the same.

*hmz flowverses* with *list*, *show*, *add*, *fetch*, *remove*, *install*, *uninstall*
	*hmz flowverse* with *list*, *show*, *add*, *fetch*, *rm*; *install* and
	*uninstall* are *hmz flow install* and *hmz flow rm*.

*hmz env-drivers* with *list*, *show*, *install*, *remove*
	*hmz driver env* with *list*, *show*, *install*, *rm*.

*hmz harness-drivers* with *list*, *show*, *install*, *remove*
	*hmz driver harness* with *list*, *show*, *install*, *rm*.

*hmz runtimes* with *list*, *drivers*, *show*, *add*, *remove*, *check*, *discover*, *import*
	*hmz runtime* with the same, *remove* being *rm*.

*hmz accounts* with *list*, *ways*, *add*, *correct*, *remove*, *models*, *copy*
	*hmz account* with the same, *remove* being *rm*.

*hmz skills* with *add*, *list*, *remove*, *show*
	*hmz skill* with the same, *remove* being *rm*.

*hmz daemons* with *list*, *add*, *remove*, *show*
	*hmz remote* with the same, *remove* being *rm*.

*hmz daemon secrets* with *list*, *generate*, *rotate*, *revoke*
	*hmz secret* with the same, *generate* being *create*.

*hmz chat delete*
	*hmz chat rm*.

*hmz ai new*, *hmz ai forget*
	*hmz ai start*, *hmz ai rm*.

*hmz env cat*
	*hmz env read*.

*hmz nous clear*
	*hmz nous rm*.

# OPTIONS

*--version*
	Write the version and exit 0. Taken only as the whole command line.

*-h*, *--help*
	Write the help of *hmz*, listing every command with its summary, and exit 0.

# EXIT STATUS

Of *hmz* with no command:

*0*
	The interface closed, or the version or help was written.

*1*
	The terminal interface of hmz is not installed, which is said on standard
	error before anything else is asked; or the daemon cannot be reached or
	started, is of an older, incompatible hmz, or let go of the interface first.

*2*
	Usage error.

Of every command, unless its page states otherwise:

*0*
	Did what was asked.

*1*
	The daemon or the command refused; a question was not answered yes.

*2*
	Usage error.

*3*
	Declared commands only: the daemon cannot be reached, did not answer in
	time, or went away under a call.

*130*
	Interrupted.

No command exits with another status but one its own page assigns.

# ENVIRONMENT

*NO_COLOR*, *FORCE_COLOR*, *TERM*
	Whether escapes are written.

*TMUX*, *TERM_PROGRAM*, *LC_TERMINAL*, *TEXTUAL_DISABLE_KITTY_KEY*
	The keyboard protocol of the terminal interface.

# FILES

_MDIR_/daemon.sock
	The socket of this machine's daemon.

# EXAMPLES

Open the terminal interface on the current directory, print the version, and
list the commands:

```
hmz
hmz --version
hmz --help
```
