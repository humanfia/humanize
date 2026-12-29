hmz-driver(1)

# NAME

hmz-driver - list, install and remove env drivers and harness drivers

# SYNOPSIS

*hmz driver env list*

*hmz driver env show* _ID_

*hmz driver env install* _SOURCE_ [*--version* _VERSION_]

*hmz driver env rm* _ID_ [*-y*]

*hmz driver harness list*

*hmz driver harness show* _ID_

*hmz driver harness install* _SOURCE_

*hmz driver harness rm* _ID_ [*-y*]

Every form also takes global options *-t*/*--target* _NAME_, *--json*,
*--no-color*, *-q*/*--quiet* and *-v*/*--verbose*.

# DESCRIPTION

Two groups of declared commands (see *hmz*(1)): *env* on env drivers (the _ID_
of *-e* _ROLE_*=*_ID_*@*_RUNTIME_*/*_PATH_) and *harness* on harness drivers
(the _ID_ of *-a* _ROLE_*=*_ID_*/*_MODEL_). A driver package is a directory or
archive (.zip, .tar, .tar.gz, .tgz, .tar.xz) whose root *hmz.toml* declares
*type = "env-driver"* or *type = "harness-driver"*.

Active drivers of each kind are resolved nearest first across *user*,
*flowverse*, and *builtin*. Shadowed and skipped entries are reported with
reasons. Only install trusted code: *env install* and *harness install* refuse
packages containing symbolic links or local dependency references. A driver's
set-up command, and the build of a Python package it depends on, run as the
controller's user, outside any sandbox, as the driver is installed.

*env list*, *env show*, *env install*, *env rm*
	List active, shadowed, and skipped env drivers; inspect one env driver;
	install an env driver from a local path, archive, Git URL, HTTPS archive,
	or *@*_SOURCE_*/*_ID_ (installing declared Python dependencies via
	*uv pip install --target*); or remove an installed env driver (confirming
	unless *-y*). Install and remove are refused while an epic is running.

*harness list*, *harness show*, *harness install*, *harness rm*
	List active, shadowed, and skipped harness drivers; inspect one harness
	driver; install a harness driver from a local path, archive, Git URL, or
	HTTPS archive; or remove a user-installed harness driver (confirming
	unless *-y*). Install and remove are refused while an epic is running.

# OPTIONS

*--version* _VERSION_
	*env install* of *@*_SOURCE_*/*_ID_: tag, ref, or *current*.

*-t*, *--target* _NAME_, *--json*, *-y*, *--yes*, *--no-color*, *-q*, *--quiet*, *-v*, *--verbose*
	Global options (see *hmz*(1)).

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0*
	Done.

*1*
	Refused, or confirmation not answered yes.

*2*
	Usage error.

*3*
	Target controller cannot be reached.

*130*
	Interrupted.

# ENVIRONMENT

None.

# FILES

On the controller's machine:

_WORKSPACE/.hmz/envdrivers/_, _WORKSPACE/.hmz/harnessdrivers/_
	Project driver sources.

_${XDG_DATA_HOME}/hmz/envdrivers/ID/_, _${XDG_DATA_HOME}/hmz/harnessdrivers/ID/_
	User-installed drivers and their *.installed.json* metadata.

_${XDG_CACHE_HOME}/hmz/envdrivers/ID/DIGEST/site/_, _${XDG_CACHE_HOME}/hmz/harnessdrivers/ID/DIGEST/site/_
	Cached Python dependencies installed for drivers.

# EXAMPLES

```
hmz driver env install ./e2b-driver
hmz driver env install @team/e2b --version v1.0.0
hmz driver env rm e2b -y
hmz driver harness list
hmz driver harness install ./my-driver
hmz driver harness rm my-driver -y
```
