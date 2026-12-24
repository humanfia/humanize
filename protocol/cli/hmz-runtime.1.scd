hmz-runtime(1)

# NAME

hmz-runtime - deprecated compatibility alias for *hmz-machine*(1)

# SYNOPSIS

*hmz runtime list*

*hmz runtime drivers*

*hmz runtime show* _DRIVER_ [_NAME_]

*hmz runtime add* _DRIVER_ _NAME_ [_FIELD_=_VALUE_]... [*--replace*]

*hmz runtime rm* _DRIVER_ _NAME_

*hmz runtime check* _DRIVER_ _NAME_

*hmz runtime discover* _DRIVER_ [*--source* _PATH_]

*hmz runtime import* _DRIVER_ [_NAME_...] [*--source* _PATH_] [*--update*]

Every form also takes global options *-t*/*--target* _NAME_, *--json*,
*--no-color*, *-q*/*--quiet* and *-v*/*--verbose*; *add* and *import* accept
*-t*/*--target* more than once for multi-target writes.

# DESCRIPTION

*hmz runtime* is a deprecated compatibility alias for *hmz machine* (see
*hmz-machine*(1)). Every *hmz runtime* subcommand forwards to the corresponding
*hmz machine* subcommand and writes a deprecation warning referencing
*hmz machine* to standard error (never to standard output).

*list*, *drivers*, *show*
	List the controller's own machine and all configured runtimes; list
	available env drivers and their config JSON Schemas; inspect one runtime
	(or driver defaults when _NAME_ is omitted).

*add*, *rm*
	Write a runtime with typed _FIELD_=_VALUE_ arguments (supports multi-target
	writes via repeated *-t*/*--target*), or remove a runtime.

*check*
	Verify reachability and readiness of runtime _DRIVER_ _NAME_ through its
	driver; exits 1 if the runtime cannot be reached or fails its check.

*discover*, *import*
	Discover runtimes configured on the controller's machine (such as hosts in
	SSH config), and import discovered runtimes (supporting multi-target writes
	via repeated *-t*/*--target*).

# OPTIONS

_FIELD_=_VALUE_
	*add*: typed config field (repeatable).

*--replace*
	*add*: update an existing runtime's fields rather than refusing on conflict.

*--source* _PATH_
	*discover*, *import*: path on the controller's machine (for *ssh*, an
	alternate SSH config file).

*--update*
	*import*: refresh previously imported runtimes while preserving *workdir*
	and *fallback*.

*-t*, *--target* _NAME_, *--json*, *--no-color*, *-q*, *--quiet*, *-v*, *--verbose*
	Global options (see *hmz*(1)). *-t*/*--target* is repeatable on *add* and
	*import*.

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0*
	Done, or *check* succeeded.

*1*
	Refused, or *check* failed / runtime did not answer.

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
hmz runtime add ssh gpu-box host=gpu-box workdir=/srv/repo
hmz runtime check ssh gpu-box
hmz runtime discover ssh --source ~/lab/ssh_config
hmz runtime import ssh gpu-box --update
```
