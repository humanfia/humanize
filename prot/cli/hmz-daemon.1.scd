hmz-daemon(1)

# NAME

hmz-daemon - run, reach and install this machine's daemon

# SYNOPSIS

*hmz daemon serve* [*--listen* _SPEC_]...

*hmz daemon connect* *--stdio* [*--route* _ROUTE_]

*hmz daemon install*

*hmz daemon uninstall*

# DESCRIPTION

*hmz daemon* takes one of *serve*, *connect*, *install* and *uninstall*;
anything else is a usage error, but *secrets*, an old spelling of
*hmz secret* (see *hmz*(1)). _SPEC_ is a listener spec and _ROUTE_ a route,
as the concepts of hmz define them. The daemon itself listens only on sockets
of this machine. Its connectors carry clients from elsewhere to it:
*connect --stdio*, and the network connector that *serve* runs. A daemon another
command starts on demand runs no network connector: other machines reach this
one over *tcp* or *p2p* only while *serve* runs, by hand or as the service
*install* writes. The secrets that admit clients are kept by *hmz-secret*(1),
and the daemons of other machines by *hmz-remote*(1).

*serve*
	Runs this machine's daemon in the foreground until *SIGINT* or *SIGTERM*;
	*SIGHUP* is ignored. Beside it runs the network connector, a child process
	writing to the same standard output and error, which ends as *serve* ends,
	however that ends; where it ends by itself, *serve* stops the daemon and
	exits 1, for whoever runs *serve* to start both again. Refused where a
	daemon already runs or its socket cannot be bound. Earlier storage is left
	in place. A migration notice may be written to the daemon log.

	The network connector listens on each listener the setting *listen* names,
	opening and closing it as the setting changes, and on each *--listen*, each
	spec once, and only while the daemon's secrets file holds a secret: it
	opens them once one is made and closes them once none is left. As each
	opens it writes *hmz daemon: listening on* _ROUTE_ to standard output; why
	one is not open it writes to standard error: no secret yet, *p2p* without
	the *p2p* extra of hmz, or a failure to open it, tried again after 1
	second, the wait doubling up to 60. An entry of the setting that is not a
	listener spec is skipped, and said on standard error. Each client is
	carried to the daemon, which admits it only by the TLS of one of its
	secrets, completed by the daemon itself, as the device that secret is named,
	until either ends; rotating or revoking that secret ends it.

*connect --stdio*
	The stdio connector. Carries standard input to the daemon and what the
	daemon answers to standard output, after the line *{"hmz":"stdio/1"}*,
	until either side ends, starting this machine's daemon where none runs. It
	is what an *ssh* or *wsl* route runs. With *--route*, it carries the streams
	to the daemon that route reaches, speaking the route's TLS itself; for an
	untrusted route the first line of standard input is
	*{"secret": "*_SECRET_*"}* and is not carried, and a missing or refused
	secret exits 1. *SIGINT* exits 130 at once.

*install*, *uninstall*
	Write, enable and start, or stop, disable and remove, the login service of
	this machine's daemon (launchd on macOS, a systemd user unit on Linux), and
	write *hmz daemon: installed* _PATH_ or *hmz daemon: uninstalled* _PATH_ to
	standard output. The service runs *serve* with the installing caller's locations,
	including which variables were unset. Refused on other systems, when a
	location cannot be represented in the service definition, where the service
	manager fails, and by *uninstall* where no current service is installed.
	*install* is also refused, before anything is written and said on standard
	error, where the daemon of hmz is not installed in the Python environment
	*hmz* runs from, and where no executable *hmz* is found for the service to
	run: the *hmz* that runs *install*, or, run as *python -m hmz*, the *hmz* on
	*PATH*. The *hmz* package ships the daemon: install that package in full into
	the same environment, or run *install* again from an *hmz* that has it, such
	as the one *uv tool install --python '>=3.13' hmz* installs. The daemon is
	looked for only in the invoking environment, not in the environment of the
	*hmz* executable the service will run. *uninstall* needs no daemon of hmz, so
	a service can still be removed once the daemon of hmz is gone.
	An earlier systemd unit left at the default path while the manager looks elsewhere
	remains eligible for cleanup through *hmz migrate*.

# OPTIONS

*--listen* _SPEC_
	*serve*: a listener for its network connector to open beside the
	setting's; one that is not a listener spec is a usage error. Repeatable.

*--stdio*
	*connect*: carry standard input and output. Required.

*--route* _ROUTE_
	*connect*: the daemon to reach; this machine's by default.

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0*
	*serve* was stopped; *connect --stdio* ended with either side; *install*
	or *uninstall* did what was asked; or help was written.

*1*
	A refusal; *serve* or *install* where the daemon of hmz is not installed,
	which is said on standard error; or *serve* whose network connector ended by
	itself.

*2*
	Usage error.

*130*
	*connect --stdio* was interrupted.

# ENVIRONMENT

*SHELL*, *PATH*, *UV_TOOL_BIN_DIR*
	Without a terminal, *serve* reads the login shell's environment for the
	daemon and its children, including its PATH. Csh and tcsh run as login
	shells with their interactive startup sections. If the shell fails or takes
	longer than five seconds, *serve* reports the failure on standard error
	and uses the inherited environment. The daemon, however it is started, and
	each flow runner drop the empty and relative entries of their PATH as they
	start, and *serve* again once it has the login shell's; a PATH that is unset
	or left with none becomes the system's standard search path, as *confstr*(3)
	gives it. Their children inherit it.

*HUMANIZE_HOME*, *XDG_CONFIG_HOME*, *XDG_DATA_HOME*, *XDG_STATE_HOME*, *XDG_CACHE_HOME*, *XDG_RUNTIME_DIR*
	The daemon and its children keep the caller's values for these locations.
	A variable unset by the caller stays unset, even if a login profile sets it.
	*install* records these settings in the service definition.

*TMPDIR*, *TEMP*, *TMP*
	When *XDG_RUNTIME_DIR* does not name an absolute directory owned by the
	caller, *serve* keeps the caller's effective temporary directory as *TMPDIR*
	for itself and its children. *install* records that fallback for the service.

*XDG_CONFIG_HOME*
	The systemd user manager's value selects where *install* writes its unit.

# FILES

_MDIR_/daemon.sock, _MDIR_/daemon.json, _MDIR_/daemon.lock, _MDIR_/daemon.log
	The daemon's socket and state.

_MDIR_/ingress.sock
	The daemon's socket the network connector carries each client to; the
	daemon completes the client's TLS itself.

_DATA_/secrets.json
	The daemon's secrets, which the network connector reads, for whether one
	exists and for *p2p*, and never writes.

_CONFIG_/settings.toml
	The settings *listen* and *ice_servers*.

~/Library/LaunchAgents/ai.humanfia.hmz.daemon.plist
	The service on macOS.

_CONFIG_/systemd/user/hmz-daemon.service
	The service on Linux.

# EXAMPLES

Run the daemon in the foreground, reachable on port 7443 of every address:

```
hmz daemon serve --listen tcp://0.0.0.0:7443
```

Keep the daemon running from login on:

```
hmz daemon install
```

Open a plain session with the daemon of *box*:

```
printf '{"secret": "%s"}\n' "$SECRET" | hmz daemon connect --stdio --route tcp://box:7443
```
