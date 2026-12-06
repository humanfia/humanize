hmz-workspaces(1)

# NAME

hmz-workspaces - list, add and forget workspaces, and browse the daemon's folders

# SYNOPSIS

*hmz workspaces list*

*hmz workspaces add* _PATH_

*hmz workspaces forget* _PATH_

*hmz workspaces browse* [_PATH_] [*--files*] [*--hidden*] [*--env* _ENV_]

*hmz workspaces complete* _TYPED_

Every form also takes *--json*, *--daemon* _NAME_ and *--no-color*.

# DESCRIPTION

A group of declared commands (see *hmz*(1)) on the daemon's workspaces. A _PATH_
or _TYPED_ beginning */* or *~* is sent as written; any other is read against
the current directory. With *--env*, the _PATH_ of *browse* is sent as written.

*list*
	Every workspace, in the daemon's order.

*add*, *forget*
	Have the daemon keep, or forget, the workspace.

*browse*
	The directories of _PATH_ (*~* by default) on the daemon's machine, or on
	the machine of *--env*.

*complete*
	Every completion of _TYPED_ on the daemon's machine.

# OPTIONS

*--files*
	*browse*: list files as well.

*--hidden*
	*browse*: list hidden entries as well.

*--env* _ENV_
	*browse*: the env whose machine is browsed, _BACKEND_[*@*_PROVIDER_] as
	*-e* of *hmz exec*(1) writes it.

*--json*, *--daemon* _NAME_, *--no-color*
	As every declared command takes them (see *hmz*(1)).

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0* done; *1* the daemon refused; *2* usage error; *3* the daemon cannot be
reached; *130* interrupted.

# ENVIRONMENT

None.

# FILES

None.

# EXAMPLES

```
hmz workspaces add ~/project
hmz workspaces browse /srv --env ssh@gpu-box
```
