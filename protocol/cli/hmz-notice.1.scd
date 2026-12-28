hmz-notice(1)

# NAME

hmz-notice - list and follow what this daemon tells you about your epics and chats

# SYNOPSIS

*hmz notice list* [*--after* _ID_] [*--kind* _KIND_]...

*hmz notice follow* [*--after* _ID_] [*--kind* _KIND_]...

Every form also takes global options *-t*/*--target* _NAME_, *--json*,
*--no-color*, *-q*/*--quiet* and *-v*/*--verbose*.

# DESCRIPTION

A group of declared commands (see *hmz*(1)) on the notices the controller emits
about epics and chats: one is *done*, *failed*, *stopped*, *asked* or
*listening*. Notice IDs increase monotonically.

*list*
	Lists the notices kept, oldest first, at most the latest 200. Under
	*--json*, writes *{"notices": [...], "last":* _ID_*}*, where *last* is the
	ID of the newest notice emitted (0 if none), regardless of *--kind*.

*follow*
	Streams each notice as it arrives, one line per notice, flushed; under
	*--json*, writes an NDJSON stream of notice objects. Starts after
	*--after*, or from the newest notice existing when *follow* began, and
	resumes after the last emitted notice if the subscription restarts. Runs
	until interrupted (exit 130), the target disconnects (exit 3), or standard
	output closes (exit 0).

# OPTIONS

*--after* _ID_
	Only notices whose ID is greater than the integer _ID_.

*--kind* _KIND_
	Only notices of this kind: *done*, *failed*, *stopped*, *asked* or
	*listening*. Repeatable.

*-t*, *--target* _NAME_, *--json*, *--no-color*, *-q*, *--quiet*, *-v*, *--verbose*
	Global options (see *hmz*(1)).

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0*
	Done, or *follow* standard output closed.

*1*
	Refused.

*2*
	Usage error.

*3*
	Target controller unreachable or disconnected.

*130*
	Interrupted.

# ENVIRONMENT

None.

# FILES

None.

# EXAMPLES

```
hmz notice list --after 41 --kind failed --kind asked --json
hmz notice follow --after "$(hmz notice list --json | jq .last)"
```
