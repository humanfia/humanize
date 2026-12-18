hmz-update(1)

# NAME

hmz-update - update hmz to its newest release

# SYNOPSIS

*hmz update*

# DESCRIPTION

*hmz update* asks this machine's daemon, starting it where none runs, for the
newest release of hmz it has learned (*newer* of *session.hello*: what PyPI, or
the source the setting *releases* names, said within the last day, and asked
first where the daemon never learned it; pre-releases excluded), and updates
hmz to it with what installed it: *uv tool upgrade hmz*, *pipx upgrade hmz*, or otherwise pip in the
running interpreter (*uv pip* where pip is not importable), keeping the extras
whose distributions are installed.

Where hmz already is that release or newer, or the daemon knows of none newer
than its own, it changes nothing. It refuses where
hmz runs from its source, was installed from a URL or a local directory, or
was installed by *uv* or *pipx* not found on *PATH*.

It stops, restarts and signals no process of hmz and starts no daemon but the
one it asks; a running daemon keeps its release until it restarts. Running epics,
chats and their runners keep their release until they end, including across a
normal daemon restart that the host processes holding them survive.

# OPTIONS

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0*
	hmz is the newest release, after updating or already; or help was written.

*1*
	No installer can update hmz, the daemon could not be reached or started, or
	the installer failed or left another version.

*2*
	Usage error.

# ENVIRONMENT

*PATH*
	Where *uv* and *pipx* are found.

*NO_COLOR*, *FORCE_COLOR*, *TERM*
	Whether escapes are written.

# FILES

_MDIR_/daemon.sock
	The socket of this machine's daemon.

# EXAMPLES

```
hmz update
```
