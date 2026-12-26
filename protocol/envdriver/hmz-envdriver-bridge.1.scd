hmz-envdriver-bridge(1)

# NAME

hmz-envdriver-bridge - run a command on an env driver's machine through the driver

# SYNOPSIS

_PYTHON_ *-Pm hmz.envdrivers.bridge* [*--site* _DIR_] _PACKAGE_ _RUNTIME_ _HANDLE_ *--* _ARGV_...

# DESCRIPTION

The prefix of the *exec://* target of a machine of an env driver that runs
commands itself (a *CanExec*): what coganchor puts in front of every command
it runs there. hmz's Python driver host spells that target, with _PYTHON_ the
absolute path of the interpreter the host runs on, when the driver's *open*
answers a sandbox whose target is *exec*.

_DIR_, then whatever its *.pth* files add, and then _PACKAGE_ are put last on
the module path, after hmz's own, as in every process an env driver is
imported into; the top-level module *[driver] object* of _PACKAGE/hmz.toml_
names is found in _PACKAGE_ whatever else the path holds, and the driver it
names is loaded into this process. Its *exec* is called with _HANDLE_, the
machine as the sandbox said it, and _ARGV_, run by no shell: what this process
reads on standard input is the command's input, its end the end of the
command's, and what the command writes is written to this process's standard
output and standard error as it comes. _RUNTIME_ is the runtime the machine was
opened from, or *-* for none, and is not otherwise read.

Told to terminate (*SIGTERM*, *SIGHUP*), or once what the command writes can
no longer be written, it cancels *exec*, which kills the command on the
machine, and exits.

# OPTIONS

*--site* _DIR_
	The directory the Python packages the driver's *dependencies* name are
	installed in.

# EXIT STATUS

The command's status, 128 plus the signal's number for one a signal ended;
*143* told to terminate; *141* its output could no longer be written; *125*
usage error, or the command could not be run: the driver cannot be loaded,
runs no commands itself, or says the machine is gone or cannot be reached.

# ENVIRONMENT

None of its own: the driver has the environment of whatever runs the bridge.

# FILES

_PACKAGE/hmz.toml_
	Read for *[driver] object*.

_PACKAGE/\*\*_, _DIR/\*\*_
	The driver's modules and what it depends on, imported.

# EXAMPLES

```
/usr/local/bin/python3 -Pm hmz.envdrivers.bridge ~/.local/share/hmz/envdrivers/sandbox \\
    gpu box-1 -- /bin/sh -c 'uname -a'
```
