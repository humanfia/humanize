hmz-doctor(1)

# NAME

hmz-doctor - diagnose local installation, sockets, connectors, and controller

# SYNOPSIS

*hmz doctor* [*-t* _NAME_] [*--json*] [*--no-color*] [*-q* | *-v*]

# DESCRIPTION

*hmz doctor* runs read-only diagnostic checks on the *hmz* installation and
writes a structured report to standard output. It modifies no files and starts
no controller unless needed to probe reachability of the requested target.

Checks cover:

- Installed *hmz-* packages and optional extras (*tui*, *web*, *sdk*,
  *connector-stdio*, *connector-tcp*, *connector-p2p*) and their version lockstep.
- Availability of the *hmz-daemon*, *hmz-connector* and *coganchor* programs of
  this release for the current platform.
- Storage and runtime directories (*XDG_CONFIG_HOME*, *XDG_DATA_HOME*,
  *XDG_STATE_HOME*, *XDG_CACHE_HOME*, machine runtime directory) and
  permissions.
- Controller reachability and protocol compatibility on *-t*/*--target*
  (*local* by default).
- Login service status (*launchd* on macOS, *systemd --user* on Linux), when
  checking *local*.
- Available coding agent harnesses and env drivers reported by the controller.

Under *--json*, it writes one JSON object with *ok* (boolean) and *checks*
(array of objects each having *name*, *status* in *ok*/*warn*/*fail*, *summary*,
and optional *hint*).

# OPTIONS

*-t*, *--target* _NAME_
	Controller target to include in reachability checks (*local* by default).

*--json*
	Write the diagnostic report as one JSON document.

*--no-color*
	Disable ANSI escapes.

*-q*, *--quiet*
	Show only failing or warning checks.

*-v*, *--verbose*
	Include full paths, versions, and detailed probe output.

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0*
	All required checks passed (warnings allowed).

*1*
	One or more required checks failed.

*2*
	Usage error.

*3*
	The explicitly requested remote target could not be reached.

*130*
	Interrupted.

# ENVIRONMENT

*XDG_CONFIG_HOME*, *XDG_DATA_HOME*, *XDG_STATE_HOME*, *XDG_CACHE_HOME*, *XDG_RUNTIME_DIR*, *TMPDIR*, *PATH*
	Locations and executables inspected by the checks.

*NO_COLOR*, *FORCE_COLOR*, *TERM*
	Whether escapes are written.

# FILES

_MDIR_/daemon.sock, _MDIR_/daemon.json
	Inspected for local controller state.

_CONFIG_/settings.toml
	Inspected for configuration and remote registry validity.

# EXAMPLES

```
hmz doctor
hmz doctor --json
hmz doctor -t gpu-box --verbose
```
