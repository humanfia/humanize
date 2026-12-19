hmz-workspace(1)

# NAME

hmz-workspace - list, add and forget workspaces, and browse the controller's folders

# SYNOPSIS

*hmz workspace list*

*hmz workspace add* _PATH_

*hmz workspace forget* _PATH_

*hmz workspace browse* [_PATH_] [*--files*] [*--hidden*] [*--env* _ENV_]

*hmz workspace complete* _TYPED_

Every form also takes global options *-t*/*--target* _NAME_, *--json*,
*--no-color*, *-q*/*--quiet* and *-v*/*--verbose*.

# DESCRIPTION

A group of declared commands (see *hmz*(1)) on the controller's workspaces. A
_PATH_ or _TYPED_ beginning */* or *~* is sent as written; any other is resolved
against the current directory. With *--env*, the _PATH_ of *browse* is sent as
written.

*list*
	Every workspace, in the controller's order.

*add*, *forget*
	Have the controller keep, or forget, the workspace.

*browse*
	The directories of _PATH_ (*~* by default) on the controller's machine, or
	on the machine of *--env*.

*complete*
	Every completion of _TYPED_ on the controller's machine.

# OPTIONS

*--files*
	*browse*: list files as well.

*--hidden*
	*browse*: list hidden entries as well.

*--env* _ENV_
	*browse*: the env whose machine is browsed, _DRIVER_[*@*_PROVIDER_] as
	*-e* of *hmz-run*(1) writes it.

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
	The target controller cannot be reached.

*130*
	Interrupted.

# ENVIRONMENT

None.

# FILES

None.

# EXAMPLES

```
hmz workspace add ~/project
hmz workspace browse /srv --env ssh@gpu-box
```
