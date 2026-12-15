hmz-secret(1)

# NAME

hmz-secret - list, create, rotate and revoke the secrets that admit clients

# SYNOPSIS

*hmz secret list*

*hmz secret create* _NAME_

*hmz secret rotate* _NAME_

*hmz secret revoke* _NAME_

Every form also takes *--json*, *--daemon* _NAME_ and *--no-color*.

# DESCRIPTION

A group of declared commands (see *hmz*(1)) on the secrets that admit clients
to the daemon *--daemon* names over an untrusted route, *tcp* or *p2p*. A
secret's _NAME_ is a lower-case letter or digit, then up to 31 lower-case
letters, digits and *-*, and not *local*. Over an untrusted route each command
is refused with code *403*; one that takes _NAME_ refuses any other name
(*400*).

*list*
	Each secret, with when it was made and its last recorded admission of a
	session; never its value.

*create*
	Makes a secret under _NAME_ and writes it once, alone, to standard output,
	with a line on standard error saying it is not shown again; under *--json*,
	the fields *name* and *secret*. It is never shown again. A name already
	kept is refused (*409*).

*rotate*
	Replaces the secret _NAME_ with a new one, written as *create* writes it,
	and closes the sessions the old one admitted. A name not kept is refused
	(*404*).

*revoke*
	Removes the secret _NAME_ and closes the sessions it admitted. A name not
	kept is refused (*404*).

# OPTIONS

*--json*, *--daemon* _NAME_, *--no-color*
	As every declared command takes them (see *hmz*(1)).

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0* done; *1* the daemon refused; *2* usage error; *3* the daemon cannot be
reached, did not answer in time, or went away; *130* interrupted.

# ENVIRONMENT

None.

# FILES

_MDIR_/daemon.sock
	The socket of this machine's daemon.

_CONFIG_/settings.toml
	The registry *--daemon* _NAME_ is read from (see *hmz-remote*(1)).

_DATA_/secrets.json, on the daemon's machine
	The secrets, which the daemon alone writes.

# EXAMPLES

Make a secret to type into *hmz remote add* on a laptop:

```
hmz secret create laptop
```

Make a secret on *gpu-box* and keep its daemon as *gpu* here:

```
ssh gpu-box hmz secret create laptop | hmz remote add gpu p2p
```
