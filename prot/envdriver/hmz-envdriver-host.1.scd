hmz-envdriver-host(1)

# NAME

hmz-envdriver-host - serve an env driver over JSON-RPC on standard input and output

# SYNOPSIS

_PYTHON_ *-m hmz.envdrivers.host* [*--site* _DIR_] _PACKAGE_

# DESCRIPTION

The process an env driver runs in. hmz starts one per driver per hmz
process that opens environments of it (the daemon, a run, a worker), as that
process's child, on hmz's own interpreter _PYTHON_, in a session of its own,
and never imports a driver into its own processes.

_PACKAGE_ is the directory holding the driver's *hmz.toml*. _DIR_, then
whatever its *.pth* files add, and then _PACKAGE_ are put first on the module
path, and the object *[driver] object* names (_MODULE_*:*_ATTR_) is imported
and, where it is a class, made with no arguments.

It serves the methods of _host.openrpc.json_ beside this page: JSON-RPC 2.0,
one message a line, read from standard input and written to standard output.
What the driver writes to its standard output is written to standard error
instead. A driver that cannot be loaded is said on standard error once, and
every call is answered with why.

It serves until its standard input ends, which is when the process that
started it closes it or dies; it then cancels every call still being carried
out and exits.

# OPTIONS

*--site* _DIR_
	The directory the Python packages the driver's *dependencies* name are
	installed in.

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0* standard input ended; *2* usage error.

# ENVIRONMENT

None of its own: the driver's process has the environment of the process
that started it.

# FILES

_PACKAGE/hmz.toml_
	Read for *[driver] object*.

_PACKAGE/\*\*_, _DIR/\*\*_
	The driver's modules and what it depends on, imported.

# EXAMPLES

```
python -m hmz.envdrivers.host ~/proj/.hmz/envdrivers/sandbox
python -m hmz.envdrivers.host --site ~/.cache/hmz/envdrivers/e2b/0f1e2d3c4b5a6978/site \\
    ~/.local/share/hmz/envdrivers/e2b
```
