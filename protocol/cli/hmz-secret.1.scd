hmz-secret(1)

# NAME

hmz-secret - list, create, rotate and revoke the secrets that admit clients

# SYNOPSIS

*hmz secret list*

*hmz secret create* _NAME_

*hmz secret rotate* _NAME_

*hmz secret revoke* _NAME_

Every form also takes global options *-t*/*--target* _NAME_, *--json*,
*--no-color*, *-q*/*--quiet* and *-v*/*--verbose*.

# DESCRIPTION

A group of declared commands (see *hmz*(1)) on the secrets that authenticate
remote clients to the target controller's network connectors (*tcp* or *p2p*).
Whoever holds a secret acts on that controller as its user. A secret's _NAME_ is
a lower-case letter or digit followed by up to 31 lower-case letters, digits and
*-*, and must not be *local*. Over an untrusted route each command is refused
with code *403*; an invalid name is refused (*400*).

*list*
	Lists each secret with its creation time and last recorded session
	admission; never prints secret values.

*create*
	Creates a secret under _NAME_ and writes its value once to standard output
	with a note on standard error that it will not be shown again (under
	*--json*, fields *name* and *secret*). Refused if _NAME_ already exists
	(*409*).

*rotate*
	Replaces secret _NAME_ with a new value (printed as in *create*) and
	immediately closes all downgraded sessions authenticated as _NAME_. Refused
	if _NAME_ does not exist (*404*).

*revoke*
	Removes secret _NAME_ and immediately closes all downgraded sessions
	authenticated as _NAME_. Refused if _NAME_ does not exist (*404*).

# OPTIONS

*-t*, *--target* _NAME_, *--json*, *--no-color*, *-q*, *--quiet*, *-v*, *--verbose*
	Global options (see *hmz*(1)).

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0*
	Done.

*1*
	The controller refused.

*2*
	Usage error.

*3*
	Target controller cannot be reached, timed out, or disconnected.

*130*
	Interrupted.

# ENVIRONMENT

None.

# FILES

_MDIR_/daemon.sock
	The Unix socket of this machine's controller.

_CONFIG_/settings.toml
	The remote registry from which *-t*/*--target* _NAME_ is resolved (see
	*hmz-remote*(1)).

_DATA_/secrets.json, on the controller's machine
	The secrets file written exclusively by the controller and read by
	connectors.

# EXAMPLES

Create a secret to register on a laptop:

```
hmz secret create laptop
```

Create a secret on *gpu-box* and register it locally as *gpu*:

```
ssh gpu-box hmz secret create laptop | hmz remote add gpu p2p
```
