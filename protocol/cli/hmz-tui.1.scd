hmz-tui(1)

# NAME

hmz-tui - open the interactive terminal interface

# SYNOPSIS

*hmz tui* [*-t* _NAME_] [*-w* _DIR_] [*--no-color*] [*-q* | *-v*]

# DESCRIPTION

*hmz tui* opens the interactive terminal interface of *hmz* in the calling
process, attached to the workspace *-w*/*--workspace* (the current directory by
default) on the controller *-t*/*--target* (*local* by default, starting the
local controller where none runs). It starts no epic on its own.

A flow picked or typed in it, by a path or an id, is shown from what its
*hmz.toml* says: no code of it is fetched or run until the person presses to
load it or to start an epic of it. Beside that key the interface says the path,
or the host, repository, directory and version, the machine, and that the
flow's code runs there as the user, outside the sandbox. What an answer says
was fetched is shown, that of the check before the start.

# OPTIONS

*-t*, *--target* _NAME_
	Controller target to connect to (*local* by default).

*-w*, *--workspace* _DIR_
	Workspace directory to open (current directory by default).

*--no-color*
	Disable ANSI color escapes where supported.

*-q*, *--quiet*, *-v*, *--verbose*
	As every command takes them (see *hmz*(1)).

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0*
	The terminal interface closed cleanly, or help was written.

*1*
	Refused or runtime error, including an incompatible controller protocol
	version, or the controller closing the connection first.

*2*
	Usage error.

*3*
	The target controller could not be reached or started, as where there is no
	*hmz-daemon* of this release and it could not be fetched.

*130*
	Interrupted.

# ENVIRONMENT

*XDG_CONFIG_HOME*, *XDG_DATA_HOME*, *XDG_STATE_HOME*, *XDG_CACHE_HOME*, *XDG_RUNTIME_DIR*, *TMPDIR*, *TEMP*, *TMP*, *HOME*
	Locate the settings, state and cache of Humanize, and the machine
	directory.

*NO_COLOR*, *FORCE_COLOR*, *TERM*
	Control terminal color capabilities.

*TEXTUAL_THEME*
	The theme the interface is shown in, over the one the settings name.

*TMUX*, *TERM_PROGRAM*, *LC_TERMINAL*, *TEXTUAL_DISABLE_KITTY_KEY*
	Control the keyboard protocol used by the terminal interface.

# FILES

_$XDG_CONFIG_HOME/hmz/settings.toml_
	The settings, and the remote controllers *-t* names.

_MDIR_/daemon.sock
	The Unix socket of this machine's controller.

# EXAMPLES

Open the terminal interface on the current directory:

```
hmz tui
```

Open the terminal interface against a remote controller and workspace:

```
hmz tui -t gpu-box -w ~/project
```
