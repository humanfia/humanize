hmz-tui(1)

# NAME

hmz-tui - interactive terminal user interface for Humanize

# SYNOPSIS

*hmz tui* [*-t* _NAME_] [*-w* _DIR_] [*--no-color*] [*-q* | *-v*]

# DESCRIPTION

The *tui* unit provides the interactive terminal interface launched by *hmz tui*
(from the *hmz-tui* package). It connects to the daemon target named by *-t*
(*local* by default, starting the local daemon on demand) and opens the
workspace at *-w* (the current working directory by default). Visual layout,
screens, keybindings, menus, and prose copy are inside the black box and are
not part of the external protocol.

# OPTIONS

*-t*, *--target* _NAME_
	Controller target to connect to (*local* by default).

*-w*, *--workspace* _DIR_
	Workspace directory to open (current directory by default).

*--no-color*
	Disable ANSI color escapes where supported.

*-q*, *--quiet*, *-v*, *--verbose*
	Adjust diagnostic verbosity on standard error.

*-h*, *--help*
	Write usage help and exit 0.

# EXIT STATUS

*0*
	The terminal interface closed cleanly, or help was written.

*1*
	Runtime error, incompatible daemon protocol version, or unexpected
	connection closure.

*2*
	Usage error.

*3*
	The target daemon could not be reached or started.

*4*
	The *hmz-tui* package is not installed.

*130*
	Interrupted by signal.

# ENVIRONMENT

*XDG_CONFIG_HOME*, *XDG_DATA_HOME*, *XDG_STATE_HOME*, *XDG_CACHE_HOME*, *XDG_RUNTIME_DIR*, *TMPDIR*, *TEMP*, *TMP*, *HOME*
	Locate Humanize configuration, state, cache, and the machine directory.

*NO_COLOR*, *FORCE_COLOR*, *TERM*, *TMUX*, *TERM_PROGRAM*, *LC_TERMINAL*, *CI*
	Control terminal capability detection and color output.

# FILES

_$XDG_CONFIG_HOME/hmz/settings.toml_
	User settings and registered remote targets.

_$XDG_RUNTIME_DIR/hmz/daemon.json_, _$XDG_RUNTIME_DIR/hmz/daemon.sock_
	Local daemon discovery record and Unix-domain socket.

# EXAMPLES

Open the terminal interface for the current directory:

```
hmz tui
```

Open the terminal interface against a remote target and specific workspace:

```
hmz tui -t lab -w /srv/work/project
```
