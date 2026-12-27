hmz-migrate(1)

# NAME

hmz-migrate - copy data from earlier Humanize releases and report migration status

# SYNOPSIS

*hmz migrate*

*hmz migrate* *-h* | *--help*

# DESCRIPTION

Reports the local storage migration. With standard input and standard error
on terminals and *CI* unset or empty, it offers migration when a plan is
available. The plan identifies earlier paths, destinations for copies and
the action for each path. It lists the sizes of eligible paths in bytes and
files and totals sizes for runs grouped by their source and destination.
Empty earlier homes and empty *litellm* and *shadows* cache directories
reserved by a fence do not trigger a notice, copy or cleanup.

A yes answer authorizes copying. Each eligible copy is staged and verified
before publication. A conflict or failed verification sets the affected path
aside. Earlier paths remain readable during copying. Run *hmz migrate* to
resume an interrupted copy. Flow runs copied from an earlier home are
available as history. Copied chats can be continued when their working
directories are outside retained earlier storage. A chat kept among the current
runs is copied to the chats, and its original is one that cleanup may remove.

A separate yes answer authorizes cleanup. Originals are eligible where they
match the verified source and the destination still exists, or where the plan
marks them for cleanup alone. Earlier directories emptied by cleanup are
removed too, as is an earlier daemon service of systemd's, with the link that
starts it, where systemd now looks elsewhere. Changed sources and sources
whose copies disappeared stay in place. An original that cannot be deleted, as
nobody may write in its directory or in one it holds, stays too: the command
names that directory, and looks at the original again when it is next run. An
earlier daemon service that cannot be removed then is left for good. An
interrupted cleanup can continue with unchanged sources. Status identifies
removed originals and originals left partly removed.

An automatic check can offer migration at an interactive startup or report a
notice elsewhere when the plan includes a copy, conversion or cleanup.
Declining the offer suppresses future automatic prompts. Declining cleanup
leaves it available through *hmz migrate*.

With either stream off a terminal or *CI* set and nonempty, the command
reports status without reading consent or changing earlier paths. A negative
automatic check records which earlier homes it checked. Discovery checks again
when a newly named home exists. An explicit interactive invocation can also
check again for earlier paths. Remote probes use current storage and leave
earlier paths in place.

Prompts, status and notices are written to standard error. *y* and *yes*,
case-insensitive, give consent. Any other answer or end of input declines.

The terminal interface does not open while earlier settings that the user
agreed to copy are still to be put in place, nor while another migration that
would convert them is running.

# OPTIONS

Of the options every command takes (see *hmz*(1)), this one takes *--help* alone.

*-h*, *--help*
	Write help to standard output and exit 0.

# EXIT STATUS

*0*
	Status was reported, the user declined, or the authorized work finished.

*1*
	The migration could not proceed, including when another invocation holds the
	lock, or another program the one of the settings.

*2*
	Usage error.

*130*
	Interrupted. Run *hmz migrate* to continue.

# ENVIRONMENT

*HUMANIZE_HOME*
	An earlier home to look for in addition to *~/.hmz*. Relative paths are
	read from the working directory.

*XDG_CONFIG_HOME*, *XDG_DATA_HOME*, *XDG_STATE_HOME*, *XDG_CACHE_HOME*
	The current storage bases. An empty or relative value uses the default.

*HOME*, *TMPDIR*, *TEMP*, *TMP*
	Locate the earlier and current homes and this machine's temporary paths.

*CI*
	A nonempty value disables prompts.

# FILES

_STATE_/migration.json
	The migration status and verified entries for that state directory.
	See *protocol/cli/schemas/migration.schema.json*.

_STATE_/.migration.lock
	Coordinates migration commands and status writers sharing the state directory.

_CONFIG_/.hmz-migrate-\*, _DATA_/.hmz-migrate-\*, _STATE_/.hmz-migrate-\*
	Copies until they are verified and in place, and the same in the directory
	of a chat or a run. One that an interrupted migration left can hold what it
	copied, the keys of accounts included, until *hmz migrate* goes on with it.

# EXAMPLES

Review earlier files, resume copying, or choose to clean up their originals.

```
hmz migrate
```
