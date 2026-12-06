hmz-update(1)

# NAME

hmz-update - update hmz to its newest release

# SYNOPSIS

*hmz update*

# DESCRIPTION

*hmz update* asks PyPI, or the source the setting *releases* names, for the
newest release of hmz, pre-releases excluded, and updates hmz to it with what
installed it: *uv tool upgrade hmz*, *pipx upgrade hmz*, or otherwise pip in the
running interpreter (*uv pip* where pip is not importable), keeping the extras
whose distributions are installed.

Where hmz already is the newest release it changes nothing. It refuses where
hmz runs from its source, was installed from a URL or a local directory, or
was installed by *uv* or *pipx* not found on *PATH*.

It stops, restarts and signals no process of hmz and starts no daemon; a
running daemon and its epics keep the release they started under until the
daemon restarts.

# OPTIONS

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0*
	hmz is the newest release, after updating or already; or help was written.

*1*
	No installer can update hmz, PyPI did not answer, or the installer failed or
	left another version.

*2*
	Usage error.

# ENVIRONMENT

*PATH*
	Where *uv* and *pipx* are found.

*NO_COLOR*, *FORCE_COLOR*, *TERM*
	Whether escapes are written.

# FILES

_MDIR_/releases.json
	The newest release learned.

# EXAMPLES

```
hmz update
```
