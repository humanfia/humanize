hmz-update(1)

# NAME

hmz-update - update hmz and its installed extras to the newest release

# SYNOPSIS

*hmz update* [*--json*] [*--no-color*] [*-q* | *-v*]

# DESCRIPTION

*hmz update* asks this machine's controller (starting it where none runs) for
the newest release of *hmz* it has learned (*newer* of *session.hello*: what
PyPI, or the source configured in *releases*, reported within the last day,
fetched first if unknown; pre-releases excluded), and updates *hmz* with the
installer that installed it: *uv tool upgrade hmz*, *pipx upgrade hmz*, or pip
in the running interpreter (*uv pip* where pip is not importable), preserving
all currently installed optional extras (such as *tui*, *web*, *sdk*,
*connector-tcp*, *connector-p2p*).

Where *hmz* already is that release or newer, or no newer release is known, it
changes nothing. It refuses where *hmz* runs from a source checkout, was
installed from a URL or local directory, or was installed by *uv* or *pipx* not
found on *PATH*.

It stops, restarts and signals no *hmz* process and starts no controller other
than the local one it queries. A running controller, running connectors, and
running epics or chats keep their release until restarted.

Under *--json*, it writes one JSON object with *previous*, *current*,
*updated* (boolean), and *installer*.

# OPTIONS

*--json*
	Write the update result as one JSON document.

*--no-color*
	Disable ANSI escapes.

*-q*, *--quiet*, *-v*, *--verbose*
	As every command takes them (see *hmz*(1)).

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0*
	*hmz* is at the newest release (updated or already current), or help was
	written.

*1*
	No installer can update *hmz*, or the installer failed or left another
	version.

*2*
	Usage error.

*3*
	The local controller could not be reached or started.

*130*
	Interrupted.

# ENVIRONMENT

*PATH*
	Where *uv* and *pipx* are found.

*NO_COLOR*, *FORCE_COLOR*, *TERM*
	Whether escapes are written.

# FILES

_MDIR_/daemon.sock
	The socket of this machine's controller.

# EXAMPLES

```
hmz update
hmz update --json
```
