hmz-runtimes(1)

# NAME

hmz-runtimes - list, write, check and remove the runtimes environments are put on

# SYNOPSIS

*hmz runtimes list*

*hmz runtimes drivers*

*hmz runtimes show* _DRIVER_ [_NAME_]

*hmz runtimes add* _DRIVER_ _NAME_ [_FIELD_=_VALUE_]... [*--replace*]

*hmz runtimes remove* _DRIVER_ _NAME_

*hmz runtimes check* _DRIVER_ _NAME_

*hmz runtimes discover* _DRIVER_ [*--source* _PATH_]

*hmz runtimes import* _DRIVER_ [_NAME_...] [*--source* _PATH_] [*--update*]

Every form also takes *--json*, *--daemon* _NAME_ and *--no-color*; *add* and
*import* take *--daemon* more than once.

# DESCRIPTION

A group of declared commands (see *hmz*(1)) on runtimes, the machines
environments are put on, each named by its _DRIVER_ and _NAME_ in the daemon's
settings. _DRIVER_ is the id of any env driver the daemon finds but *local*:
Humanize's own (*ssh*, *docker*, *swarm*, *apple-container*, *slurm*) and those
installed as packages. Install a project driver with *hmz env-drivers install*
_PATH_ before asking for its schema or using it. Every runtime is the same
record whatever its driver: its config, which the driver's own *Config*
validates, and Humanize's own *workdir* and *fallback*. An unknown driver or an
invalid runtime is refused (*400*), with the *Config*'s own message; a runtime
not written is *404*; a name taken without *--replace* is *409*.

*list*
	The daemon's own machine and every runtime written.

*drivers*
	Every env driver a runtime may be written for, with where it was found and
	the JSON Schema of its *Config* (*runtimes.drivers*).

*show*
	One runtime's fields, the ones it does not set at the defaults its
	driver's schema gives; without _NAME_, those defaults.

*add*
	Writes the runtime with the fields given, each read by the type its
	driver's schema gives the field: a number as an integer or decimal; a
	boolean as *true* or *false*; a list item, or a whole JSON array; an object
	member _KEY_=_MEMBER_, or a whole JSON object; an empty list or object value
	as none; otherwise text. *workdir* and *fallback* are Humanize's own and
	written beside the config. It writes to more than one daemon (see *hmz*(1)).

*remove*
	Removes the runtime.

*check*
	Has the daemon check the runtime through its driver; exits 4 where it was
	not reached.

*discover*
	The runtimes the driver finds set up on the daemon's machine (for *ssh*,
	the hosts of the ssh config), each as it would be written, and whether one
	of its name is.

*import*
	Writes each runtime *discover* finds, or each _NAME_ given (for *ssh*, a
	*Host* too); one already written is left alone unless *--update*, and one
	typed in is never written over.

# OPTIONS

_FIELD_=_VALUE_
	*add*: one field. Repeatable. A value with no _FIELD_= is a usage error.

*--replace*
	*add*: start from the fields already written, each _FIELD_ given replacing
	its field; without it, the line's fields alone.

*--source* _PATH_
	*discover*, *import*: where the driver looks, a path on the daemon's
	machine; for *ssh*, an ssh config file in place of _~/.ssh/config_.

*--update*
	*import*: write a runtime imported before again, keeping its workdir and
	fallback.

*--json*, *--daemon* _NAME_, *--no-color*
	As every declared command takes them (see *hmz*(1)).

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0* done; *1* refused; *2* usage error; *3* the daemon cannot be reached; *4*
*check* only: the runtime did not answer; *130* interrupted.

# ENVIRONMENT

None.

# FILES

None.

# EXAMPLES

```
hmz runtimes add ssh gpu-box host=gpu-box workdir=/srv/repo
hmz runtimes check ssh gpu-box
hmz runtimes discover ssh --source ~/lab/ssh_config
hmz runtimes import ssh gpu-box --update
```
