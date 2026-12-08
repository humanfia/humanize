hmz-server(1)

# NAME

hmz-server - install and manage this machine's web server service

# SYNOPSIS

*hmz server install*

*hmz server uninstall*

*hmz server status*

# DESCRIPTION

*hmz server* takes one of *install*, *uninstall* and *status*; anything else is
a usage error. It writes no option and takes no argument beside that command,
and it reaches no daemon.

*install*
	Write, enable and start the login service that runs *hmz web --no-open*
	(launchd on macOS, a systemd user unit on Linux), keeping it running, and
	write *hmz server: installed* _PATH_ to standard output. The log file is
	made first, mode *0600*, and the folders above the service file where they
	are not there. Refused on other systems, where the log file or the service
	file cannot be written, and where the service manager fails.

*uninstall*
	Stop, disable and remove the service, and write
	*hmz server: uninstalled* _PATH_ to standard output. A unit an earlier hmz
	wrote under *~/.config* while *XDG_CONFIG_HOME* names elsewhere is removed
	too. Refused on other systems, where no service is installed, and where the
	service manager fails. The log file is left.

*status*
	Write *hmz server: not installed (*_PATH_*)* and exit 0 where no service
	file is there; otherwise *hmz server: installed,* _STATE_ *(*_PATH_*); log:*
	_LOG_, where _STATE_ is *loaded* or *not loaded* on macOS and what
	*systemctl --user is-active* and *is-enabled* answer on Linux. Refused on
	other systems, and where the service manager cannot report the state.

# OPTIONS

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0*
	*install* or *uninstall* did what was asked; *status* reported the service;
	or help was written.

*1*
	A refusal.

*2*
	Usage error.

# ENVIRONMENT

*XDG_CONFIG_HOME*
	Where *install* writes the systemd unit, as the user's systemd manager has
	it rather than as this shell has it.

# FILES

~/Library/LaunchAgents/ai.humanfia.hmz.web.plist
	The service on macOS.

_CONFIG_/systemd/user/hmz-web.service
	The service on Linux.

~/Library/Logs/hmz-web.log
	The log on macOS, mode *0600*.

_STATE_/humanize/hmz-web.log
	The log on Linux, mode *0600*.

# EXAMPLES

Keep the web interface running from login on:

```
hmz server install
```

See whether it is installed and running:

```
hmz server status
```

Stop it and remove the service:

```
hmz server uninstall
```
