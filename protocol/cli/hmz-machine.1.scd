hmz-machine(1)

# NAME

hmz-machine - list, write, check and remove the saved execution machines environments are put on

# SYNOPSIS

*hmz machine list*

*hmz machine drivers*

*hmz machine show* _DRIVER_ [_NAME_]

*hmz machine add* _DRIVER_ _NAME_ [_FIELD_=_VALUE_]... [*--replace*]

*hmz machine rm* _DRIVER_ _NAME_

*hmz machine check* _DRIVER_ _NAME_

*hmz machine discover* _DRIVER_ [*--source* _PATH_]

*hmz machine import* _DRIVER_ [_NAME_...] [*--source* _PATH_] [*--update*]

Every form also takes global options *-t*/*--target* _NAME_, *--json*,
*--no-color*, *-q*/*--quiet* and *-v*/*--verbose*; *add* and *import* accept
*-t*/*--target* more than once for multi-target writes.

# DESCRIPTION

A group of declared commands (see *hmz*(1)) on saved execution machines, the
machines or clusters environments execute on, identified by _DRIVER_ and _NAME_
in the controller's settings. _DRIVER_ is any env driver other than *local*
(*ssh*, *docker*, *swarm*, *apple-container*, *slurm*, or an installed driver
package). Each machine record holds driver-validated config fields plus
*workdir*, *fallback*, and *auto* (*true* or *false*).

*list*, *drivers*, *show*
	List the controller's own machine and all configured machines; list
	available env drivers and their config JSON Schemas; inspect one machine
	(or driver defaults when _NAME_ is omitted).

*add*, *rm*
	Write a machine with typed _FIELD_=_VALUE_ arguments, including
	*workdir=...*, *fallback=...*, and *auto=true|false* (supports multi-target
	writes via repeated *-t*/*--target*), or remove a machine.

*check*
	Verify reachability and readiness of machine _DRIVER_ _NAME_ through its
	driver; exits 1 if the machine cannot be reached or fails its check.

*discover*, *import*
	Discover machines configured on the controller's machine (such as hosts in
	SSH config), and import discovered machines (supporting multi-target writes
	via repeated *-t*/*--target*).

# OPTIONS

_FIELD_=_VALUE_
	*add*: typed config field (repeatable), plus *workdir=...*, *fallback=...*,
	and *auto=true|false*.

*--replace*
	*add*: update an existing machine's fields rather than refusing on conflict.

*--source* _PATH_
	*discover*, *import*: path on the controller's machine (for *ssh*, an
	alternate SSH config file).

*--update*
	*import*: refresh previously imported machines while preserving *workdir*,
	*fallback*, and *auto*.

*-t*, *--target* _NAME_, *--json*, *--no-color*, *-q*, *--quiet*, *-v*, *--verbose*
	Global options (see *hmz*(1)). *-t*/*--target* is repeatable on *add* and
	*import*.

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0*
	Done, or *check* succeeded.

*1*
	Refused, or *check* failed / machine did not answer.

*2*
	Usage error.

*3*
	Target controller cannot be reached.

*130*
	Interrupted.

# ENVIRONMENT

None.

# FILES

None.

# EXAMPLES

```
hmz machine add ssh gpu-box host=gpu-box workdir=/srv/repo auto=true
hmz machine check ssh gpu-box
hmz machine discover ssh --source ~/lab/ssh_config
hmz machine import ssh gpu-box --update
```
