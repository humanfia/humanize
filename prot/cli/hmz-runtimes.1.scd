hmz-runtimes(1)

# NAME

hmz-runtimes - list, write, check and remove the runtimes environments are put on

# SYNOPSIS

*hmz runtimes list*

*hmz runtimes show* _BACKEND_ [_NAME_]

*hmz runtimes set* _BACKEND_ _NAME_ [*--set* _FIELD_=_VALUE_]... [*--replace*]

*hmz runtimes remove* _BACKEND_ _NAME_

*hmz runtimes check* _BACKEND_ _NAME_

*hmz runtimes hosts*

*hmz runtimes import* [_HOST_...] [*--update*]

Every form also takes *--json*, *--daemon* _NAME_ and *--no-color*; *set*
takes *--daemon* more than once.

# DESCRIPTION

A group of declared commands (see *hmz*(1)) on runtimes, the machines
environments are put on, each named by its _BACKEND_ and _NAME_ in the daemon's
settings. An unknown backend is refused (*400*), and a runtime not written
(*404*).

*list*
	The daemon's own machine, every runtime written, and for each backend the
	fields a runtime takes with their blank values.

*show*
	One runtime, its blank fields filled from the backend's blanks; without
	_NAME_, the blanks.

*set*
	Writes the runtime with the fields *--set* gives, read by the type of the
	field's blank: a number as an integer or decimal; a list item, or a whole
	JSON array; an object member _KEY_=_MEMBER_, or a whole JSON object; an
	empty list or object value as none; otherwise text. It writes to more than
	one daemon (see *hmz*(1)).

*remove*
	Removes the runtime.

*check*
	Has the daemon check the runtime; exits 4 where it was not reached.

*hosts*, *import*
	The hosts of the ssh config of the daemon's machine; write a runtime for
	each _HOST_ named, named by its *Host*.

# OPTIONS

*--set* _FIELD_=_VALUE_
	*set*: one field. Repeatable. A value with no _FIELD_= is a usage error.

*--replace*
	*set*: start from the fields already written, each *--set* replacing its
	field; without it, the line's fields alone.

*--update*
	*import*: update a runtime already written for a host.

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
hmz runtimes set ssh gpu-box --set host=gpu-box --set workdir=/srv/repo
hmz runtimes check ssh gpu-box
hmz runtimes import gpu-box --update
```
