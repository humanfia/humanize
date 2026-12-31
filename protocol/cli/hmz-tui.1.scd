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
	version, the controller closing the connection first, or earlier settings
	still to be put in place by *hmz migrate*.

*2*
	Usage error.

*3*
	The target controller could not be reached or started, as where there is no
	*hmz-daemon* of this release and it could not be fetched.

*130*
	Interrupted.

# ENVIRONMENT

*NO_COLOR*, *FORCE_COLOR*, *TERM*
	Control terminal color capabilities.

*TMUX*, *TERM_PROGRAM*, *LC_TERMINAL*, *TEXTUAL_DISABLE_KITTY_KEY*
	Control the keyboard protocol used by the terminal interface.

# FILES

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
