hmz-ctl(1)

# NAME

hmz-ctl - run or inspect the local Unix-socket controller and runners

# SYNOPSIS

*hmz ctl run* [*--no-color*] [*-q* | *-v*]

*hmz ctl status* [*--json*] [*--no-color*] [*-q* | *-v*]

*hmz ctl stop* [*--json*] [*--no-color*] [*-q* | *-v*]

*hmz ctl runners* [*--running*] [*-t* _NAME_] [*--json*] [*--no-color*] [*-q* | *-v*]

# DESCRIPTION

*hmz ctl* manages this machine's local control plane (*hmz-daemon*). The
control plane listens strictly on local Unix domain sockets (_MDIR_/daemon.sock
for trusted local clients, _MDIR_/ingress.sock for downgraded sessions from
standalone network connectors, and _MDIR_/ai-\*.sock for Ai-chan) and opens zero
public network listeners. To expose the control plane over TCP or P2P, run
*hmz serve* or standalone connectors via *hmz connector*.

*hmz ctl* runs the *hmz-daemon* of its own release, which *run* fetches where it
is not there (see *hmz-update*(1)). Where there is none, *hmz ctl* writes an
actionable install hint to standard error and exits 4.

*run*
	Runs the Unix-only control plane in the foreground until *SIGINT* or
	*SIGTERM*; *SIGHUP* is ignored. Refused where a controller is already
	running or its sockets cannot be bound.

*status*
	Reports whether the local controller is running, its PID, version, socket
	paths, and active host/runner count.

*stop*
	Asks the running local controller to shut down cleanly. Running detached
	flow runners survive a normal controller restart unless explicitly stopped.

*runners*
	Lists the detached flow runners of the controller *-t*/*--target*.

# OPTIONS

*--running*
	*runners*: list only currently running detached flow runners.

*-t*, *--target* _NAME_
	*runners*: target controller to query (`local` by default).

*--json*
	*status*, *stop*: write the result as one JSON document.

*--no-color*, *-q*, *--quiet*, *-v*, *--verbose*
	As every command takes them (see *hmz*(1)).

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0*
	Done, stopped cleanly, or help written.

*1*
	Refused (for example, controller already running for *run*, or not running
	for *stop*).

*2*
	Usage error.

*3*
	*status*: no controller is running, or the one there did not respond in time;
	*stop*: controller socket exists but did not respond in time. Both: _MDIR_ is
	not a directory of this user's that nobody else can write.

*4*
	There is no *hmz-daemon* of this release, and it could not be fetched.

*130*
	Interrupted.

# ENVIRONMENT

*XDG_CONFIG_HOME*, *XDG_DATA_HOME*, *XDG_STATE_HOME*, *XDG_CACHE_HOME*, *XDG_RUNTIME_DIR*, *TMPDIR*, *TEMP*, *TMP*, *PATH*
	Storage, runtime, and executable locations of the controller.

# FILES

_MDIR_/daemon.sock, _MDIR_/ingress.sock, _MDIR_/daemon.json, _MDIR_/daemon.lock, _MDIR_/daemon.log
	The controller's Unix sockets and runtime state.

# EXAMPLES

```
hmz ctl run
hmz ctl status --json
hmz ctl stop
```
