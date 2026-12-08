hmz-envbackend-bridge(1)

# NAME

hmz-envbackend-bridge - run a command on an env backend's machine through the backend

# SYNOPSIS

_PYTHON_ *-m hmz.envbackends.bridge* [*--site* _DIR_] _PACKAGE_ _RUNTIME_ _HANDLE_ *--* _ARGV_...

# DESCRIPTION

The prefix of the *exec://* target of a machine of an env backend that runs
commands itself (a *CanExec*): what coganchor puts in front of every command
it runs there. hmz spells that target, with _PYTHON_ the absolute path of its
own interpreter, when the backend's *open* answers a sandbox whose target is
*exec*.

_DIR_, then whatever its *.pth* files add, and then _PACKAGE_ are put first on
the module path, and the backend *[backend] object* of _PACKAGE/hmz.toml_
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
	The directory the Python packages the backend's *dependencies* name are
	installed in.

# EXIT STATUS

The command's status, 128 plus the signal's number for one a signal ended;
*143* told to terminate; *141* its output could no longer be written; *125*
usage error, or the command could not be run: the backend cannot be loaded,
runs no commands itself, or says the machine is gone or cannot be reached.

# ENVIRONMENT

None of its own: the backend has the environment of whatever runs the bridge.

# FILES

_PACKAGE/hmz.toml_
	Read for *[backend] object*.

_PACKAGE/\*\*_, _DIR/\*\*_
	The backend's modules and what it depends on, imported.

# EXAMPLES

```
/usr/local/bin/python3 -m hmz.envbackends.bridge ~/proj/.hmz/backends/sandbox \\
    gpu box-1 -- /bin/sh -c 'uname -a'
```
