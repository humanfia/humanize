hmz(1)

# NAME

hmz - run AI coding agents on your own machines, as chats and as epics that run flows

# SYNOPSIS

*hmz*

*hmz* *-V* | *--version*

*hmz* *-h* | *--help*

*hmz* [_GLOBAL_OPTIONS_] _COMMAND_ [_ARGS_...]

*python -m hmz* [same as *hmz*]

# DESCRIPTION

With an empty command line, *hmz* writes its concise help and an overview of
installed plugins and extras to standard output and exits 0. It does not start
the terminal interface (use *hmz tui* for that) and starts no controller.

*hmz --version* and *hmz -V* write *hmz* _VERSION_ and a line feed to standard
output.

*hmz* dispatches _COMMAND_ to the package that registers it through the
*hmz.commands* entry-point group (and delegates *connector* subcommands to the
standalone *hmz-connector* binary).
Any unknown command is a usage error (exit 2); no legacy command aliases are
accepted. Where a known optional command's package or extra is not installed
(for example *tui*, *web*, or a network connector), *hmz* writes an actionable
install hint to standard error (or an error document under *--json*) and exits
4.

_COMMAND_ is one of:

- *Meta and launcher* (*packages/hmz*): *help*, *version*, *doctor*, *update*,
  *serve*, *service*
- *Interactive frontends*: *tui*, *web*
- *Control plane and connectors*: *ctl*, *connector*
- *Domain resources* (*packages/hmz-cli*): *run*, *chat*, *workspace*, *env*,
  *notice*, *ai*, *flow*, *driver*, *skill*, *backup*, *config*, *machine*,
  *runtime* (deprecated compatibility alias for *machine*), *account*, *agent*,
  *secret*, *remote*

Each command has its own page *hmz-*_COMMAND_(1).

*python -m hmz* behaves identically to *hmz* with the same command line.

Before anything else, *hmz* sets its core size limit (*RLIMIT_CORE*), soft and
hard, to one byte, or to zero where its hard limit is zero; every program it
starts inherits it. Where the limit cannot be set, *hmz* logs why at the
warning level and goes on.

## Conventions of every command

- A long option is taken only when written in full; a proper prefix of one is a
  usage error.
- *-h* and *--help* write the command's help to standard output and exit 0.
- Standard output holds only what a program reading it is to parse: help,
  version, answers, NDJSON streams, JSON documents and the listings a page
  names. Every diagnostic goes to standard error.
- Escapes are written to a stream only where the first that holds of these says
  so: *--no-color* given (no); *NO_COLOR* set and non-empty (no); *TERM* is
  *dumb* (no); *FORCE_COLOR* set, non-empty and not *0* (yes); the stream is a
  terminal (yes); otherwise no.
- No command writes the value of a credential. A URL is written with its user
  information and credentials removed.
- A command group named with no subcommand writes its help and exits 0.
- Every declared command's help states its usage, arguments, options, examples,
  output, JSON document fields and exit statuses; *hmz help --json* writes the
  same as data.
- Under *--json*, a non-streaming command writes exactly one JSON document and
  a line feed to standard output, and nothing to standard error unless its page
  says otherwise. On failure (refusal, target unreachable/timeout, missing
  plugin, or post-parse usage error), that document conforms to
  *protocol/cli/schemas/error.schema.json*: _code_ is the controller's error code
  where it answered one, *503* where the target cannot be reached, *504* where
  it did not answer in time, *501* where a required plugin/extra is not
  installed, *400* for a usage error, and *0* where the command itself refused.
  For a multi-target write given *-t*/*--target* more than once, the document
  conforms to *protocol/cli/schemas/targets.schema.json*.
- Without *--json*, a failure is written to standard error as
  *hmz* _COMMAND_*:* _MESSAGE_. A line the parser refuses is a usage error
  ending with status 2.
- A usage error found after parsing ends with status 2 before the controller is
  asked to change anything. Given several targets, it ends the call for the
  target it was found for, and earlier targets stay done.
- A command that removes what cannot be brought back takes *-y*/*--yes*.
  Without it, it asks *[y/N]* on standard error where standard input is a
  terminal and *--json* is absent, and otherwise refuses; an answer other than
  *y* or *yes* changes nothing and exits 1.
- *-w*/*--workspace* _DIR_ names a workspace on the target's machine. A _DIR_
  beginning *~* is sent as written; any other is resolved as an absolute path
  against the current directory without following links. Absent, the current
  directory is sent unless the command's page says otherwise.
- Interrupted by *SIGINT*, a command exits 130 and writes nothing more; what
  the controller holds goes on unless the command's page states otherwise.
- A command whose page says it writes to more than one target takes
  *-t*/*--target* any number of times. Given two or more, each target is sent
  the same call in the order named, standard input read once; under *--json*
  the document is *protocol/cli/schemas/targets.schema.json*; the exit status is
  the highest status any target's outcome has.

# OPTIONS

Global options accepted by *hmz* and its commands (unless a command's page
notes a flag does not apply):

*-t*, *--target* _NAME_
	The controller target to reach, as *hmz remote* names it. Defaults to
	*local* (this machine's controller). Repeatable on commands that support
	multi-target writes.

*-w*, *--workspace* _DIR_
	The workspace directory on the target's machine.

*--json*
	Write structured JSON (or NDJSON for streaming commands) to standard output.

*-y*, *--yes*
	Confirm destructive actions without prompting.

*--no-color*
	Disable ANSI color and style escapes.

*-q*, *--quiet*
	Suppress non-essential diagnostic messages on standard error.

*-v*, *--verbose*
	Write additional diagnostic messages to standard error.

*-V*, *--version*
	Write the version and exit 0.

*-h*, *--help*
	Write help and exit 0.

# EXIT STATUS

Predictable exit codes shared across *hmz* and every command (unless a page
explicitly assigns an additional code):

*0*
	Success, or help/version written.

*1*
	Refused or runtime error; confirmation not answered yes.

*2*
	Usage error.

*3*
	Target unreachable, timed out, or disconnected during a call.

*4*
	Required plugin or optional extra is not installed; standard error carries
	an actionable install hint.

*130*
	Interrupted (*SIGINT*).

# ENVIRONMENT

*NO_COLOR*, *FORCE_COLOR*, *TERM*
	Control whether ANSI escapes are written.

*XDG_CONFIG_HOME*, *XDG_DATA_HOME*, *XDG_STATE_HOME*, *XDG_CACHE_HOME*, *XDG_RUNTIME_DIR*
	Storage and runtime locations of *hmz*.

# FILES

_MDIR_/daemon.sock
	The Unix socket of this machine's controller (*hmz ctl*).

_CONFIG_/settings.toml
	User settings and remote target registry.

# EXAMPLES

Show concise help and installed plugins:

```
hmz
```

Print version and check environment health:

```
hmz version
hmz doctor
```

Open the terminal interface or web interface explicitly:

```
hmz tui
hmz web
```
