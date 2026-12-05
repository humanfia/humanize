hmz-notices(1)

# NAME

hmz-notices - list and follow what this daemon tells you about your epics and chats

# SYNOPSIS

*hmz notices list* [*--after* _ID_] [*--kind* _KIND_]...

*hmz notices follow* [*--after* _ID_] [*--kind* _KIND_]...

Every form also takes *--json*, *--daemon* _NAME_ and *--no-color*.

# DESCRIPTION

A group of declared commands (see *hmz*(1)) on the notices the daemon makes
about epics and chats: one is *done*, *failed*, *stopped*, *asked* or
*listening*. Notice ids grow.

*list*
	The notices kept, oldest first, at most the latest 200; under *--json*
	*{"notices": [...], "last":* _ID_*}*, *last* being the id of the newest
	notice made (0 for none), whatever *--kind* says.

*follow*
	Writes each notice as it is told, a line each, flushed; under *--json* an
	NDJSON stream of notices. It starts after *--after*, else from the newest
	notice made when it began, and follows again after the last notice told
	where the daemon stops telling it. It runs until interrupted (status 130),
	the daemon goes (status 3), or standard output is closed (status 0).

# OPTIONS

*--after* _ID_
	Only notices whose id is greater than the whole number _ID_.

*--kind* _KIND_
	Only notices of this kind: *done*, *failed*, *stopped*, *asked* or
	*listening*. Repeatable.

*--json*, *--daemon* _NAME_, *--no-color*
	As every declared command takes them (see *hmz*(1)).

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0* done, or *follow*'s output closed; *1* refused; *2* usage error; *3* the
daemon cannot be reached or went away; *130* interrupted.

# ENVIRONMENT

None.

# FILES

None.

# EXAMPLES

```
hmz notices list --after 41 --kind failed --kind asked --json
hmz notices follow --after "$(hmz notices list --json | jq .last)"
```
