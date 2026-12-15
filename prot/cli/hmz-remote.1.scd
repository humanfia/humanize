hmz-remote(1)

# NAME

hmz-remote - list, add and remove the daemons of other machines

# SYNOPSIS

*hmz remote list*

*hmz remote add* _NAME_ _ROUTE_... [*--replace*]

*hmz remote rm* _NAME_

*hmz remote show* _NAME_ [*--connect*]

Every form also takes *--json*, *--daemon* _NAME_ and *--no-color*.

# DESCRIPTION

A group of declared commands (see *hmz*(1)) on the registry: the daemons of
other machines, the remotes, kept in the settings file of this machine and read
and written in the calling process. *--daemon* changes nothing any of them
does: *list*, *add*, *rm* and *show* reach no daemon, and *show --connect*
reaches the one _NAME_ names. This machine's daemon is named *local*, with the
one route *unix:* and no secret, and is never written to the registry.

*list*
	This machine's daemon, then each daemon of the registry in order.

*add*
	Keep the daemon with its routes in the order given and, where any route is
	untrusted, its secret. The secret is read from the terminal without echo, or
	else as the first line of standard input; it is never taken from the
	arguments nor written to any stream. Refused: a name already kept without
	*--replace* (*409*); no route, a malformed name or route, *local*, an
	untrusted route with no secret, or a text that is not a secret (*400*); a
	registry that cannot be written (*500*). With *--replace* and an empty
	secret, the secret already kept is kept.

*rm*
	Forget the daemon. Refused for a name not kept (*404*) and for *local*
	(*400*).

*show*
	The daemon kept under _NAME_, *local* among them; a name not kept is refused
	(*404*).

The *--daemon* _NAME_ of every other declared command that takes it names,
absent, empty or *local*, this machine's daemon, and otherwise the daemon the registry keeps
under _NAME_, reached over its routes with its secret; a name not kept is
refused (*404*).

# OPTIONS

*--replace*
	*add*: write over the daemon already kept under _NAME_.

*--connect*
	*show*: reach the daemon, and report it *up* with the version of hmz it
	runs.

*--json*, *--daemon* _NAME_, *--no-color*
	As every declared command takes them (see *hmz*(1)).

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0* done; *1* refused; *2* usage error; *3* *show --connect* only: the daemon
cannot be reached; *130* interrupted.

# ENVIRONMENT

None.

# FILES

_CONFIG_/settings.toml
	The registry, its key *daemons*: read by *list*, *add*, *rm*, *show* of a
	_NAME_ other than *local*, and the *--daemon* _NAME_ of every other declared
	command that takes it, where _NAME_ is neither empty nor *local*; written by
	*add* and *rm*.

# EXAMPLES

Keep the daemon of *box*, typing its secret at the prompt, then ask it for its
epics:

```
hmz remote add box tcp://box:7443
hmz epic list --daemon box
```
