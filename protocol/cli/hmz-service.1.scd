hmz-service(1)

# NAME

hmz-service - install, uninstall, or inspect the OS login service

# SYNOPSIS

*hmz service install* [*--json*] [*--no-color*] [*-q* | *-v*]

*hmz service uninstall* [*--json*] [*--no-color*] [*-q* | *-v*]

*hmz service status* [*--json*] [*--no-color*] [*-q* | *-v*]

# DESCRIPTION

*hmz service* manages the user login service (*launchd* LaunchAgent on macOS,
*systemd* user unit on Linux) that runs *hmz serve* automatically at login.

*install*
	Writes, enables and starts the login service running *hmz serve* with the
	installing caller's storage locations (including which XDG variables were
	unset, and the effective *TMPDIR* fallback when *XDG_RUNTIME_DIR* is not
	usable). Writes *hmz service: installed* _PATH_ to standard output (or a
	JSON object under *--json*). Refused on unsupported operating systems, when
	a location cannot be represented in the service definition, when no
	executable *hmz* is found, or when the service manager fails. Fetches the
	*hmz-daemon* of its release where it is not there, and exits 4 if it cannot.

*uninstall*
	Stops, disables and removes the login service and writes
	*hmz service: uninstalled* _PATH_ to standard output. Refused where no
	service is currently installed or when the service manager fails. Does not
	require *hmz-daemon* to be installed.

*status*
	Reports whether the login service is installed, enabled, and currently
	active, along with its unit/plist path and PID if running.

# OPTIONS

*--json*
	Write the result as one JSON document.

*--no-color*
	Disable ANSI escapes.

*-q*, *--quiet*, *-v*, *--verbose*
	As every command takes them (see *hmz*(1)).

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0*
	Done, or help written.

*1*
	Refused, unsupported platform, service not installed (for *uninstall*), or
	service manager failed.

*2*
	Usage error.

*4*
	*install*: There is no *hmz-daemon* of this release, and it could not be
	fetched.

*130*
	Interrupted.

# ENVIRONMENT

*XDG_CONFIG_HOME*, *XDG_DATA_HOME*, *XDG_STATE_HOME*, *XDG_CACHE_HOME*, *XDG_RUNTIME_DIR*, *TMPDIR*, *TEMP*, *TMP*, *PATH*
	Recorded into the service definition by *install*; *XDG_CONFIG_HOME* of the
	systemd user manager selects the unit directory on Linux.

# FILES

~/Library/LaunchAgents/ai.humanfia.hmz.daemon.plist
	The *launchd* service definition on macOS.

_CONFIG_/systemd/user/hmz-daemon.service
	The *systemd* user unit on Linux.

# EXAMPLES

```
hmz service install
hmz service status
hmz service uninstall
```
