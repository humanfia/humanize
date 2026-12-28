hmz-daemon(1)

# NAME

hmz-daemon - standalone Unix-socket JSON-RPC 2.0 control plane and per-host runner for Humanize

# SYNOPSIS

*hmz-daemon* *run*

*hmz-daemon* *daemon* [*--ready-fd* _FD_]

*hmz-daemon* *runner* *--workspace* _PATH_ [*--slot* _SLOT_] [*--ready-fd* _FD_]

*hmz-daemon* (*-V* | *--version*)

# DESCRIPTION

*hmz-daemon* is the standalone Rust executable that serves Humanize's local
Unix-socket JSON-RPC 2.0 control plane (*protocol/daemon/openrpc.json* and
*protocol/daemon/asyncapi.yaml*) and runs one _runner_ process for each host: a
workspace, or one chat or command of it.

It loads no flow, no env driver and no harness driver. Each runs in a process of
its own, which speaks the wire of its unit:

- a package of *format = "1"*: its _[exec].command_;
- a flow of *format = "0"*: the Python worker *hmz.flows.worker* of
  *hmz-flowrt*;
- an env driver or a harness driver of *format = "0"*, and each of Humanize's
  own: the Python host *hmz.drivers* of *hmz-drivers*.

It listens on local mode-0600 Unix-domain sockets inside the machine directory
_MDIR_ alone and never binds a network listener.

*run*
	Starts the daemon control plane in the foreground until *SIGINT* or
	*SIGTERM*, however long it is idle; a second *SIGINT* ends it at once, and
	*SIGHUP* is ignored. Acquires _MDIR_/daemon.lock, binds _MDIR_/daemon.sock
	and _MDIR_/ingress.sock, writes _MDIR_/daemon.json, and serves JSON-RPC 2.0
	sessions. Where a daemon of this machine already runs, it writes that one's
	pid to standard error and exits 1. One that holds the lock and takes no
	connection, as while it stops, is first waited for, at most 30 seconds, or 8
	elsewhere than on Linux, and its place is taken once it has gone; *daemon*
	does the same. With no terminal, as under a service
	manager, it first takes the environment the user's login shell exports,
	keeping its own *XDG_\** locations, *HUMANIZE_HOME*, *HMZ_PYTHON* and
	*HMZ_PYTHON_FOUND*; a shell
	that has not answered within 5 seconds, or fails, leaves its own environment
	in use.

*daemon*
	Detaches into a new session (double-fork), acquires _MDIR_/daemon.lock,
	binds _MDIR_/daemon.sock and _MDIR_/ingress.sock, writes _MDIR_/daemon.json,
	and writes a single *listening* line followed by LF to *--ready-fd* (when
	supplied) once the sockets accept connections. With no session and no runner
	left, it exits 2 seconds after the last one went, or 60 seconds after it
	started where none ever came. With runners but no session for 2 seconds, it
	also exits once a later release is installed than the one it is, unless a
	runner of an *ai:* slot is among them; the next daemon takes the runners
	over.

*runner*
	Runs a detached host process for *--workspace* _PATH_ and *--slot* _SLOT_.
	The daemon starts it; nobody else needs to. Holds a lock on
	_MDIR_/hosts/_KEY_.json.lock, writes _MDIR_/hosts/_KEY_.json, connects to
	_MDIR_/daemon.sock using *runners.hello*, holds the epics, chats,
	environments, flow workers and driver processes of that host, and writes a
	single *listening* line to *--ready-fd* (when supplied) once ready. It
	outlives the daemon: where the connection goes, it dials again at least once
	a second until a daemon answers. It exits once it holds nothing and nobody is
	attached to it, and, where nobody ever was, not before 60 seconds after it
	started. *SIGINT* is ignored; *SIGTERM* closes what it holds and ends
	it.

A daemon that ends, whether by a signal, *daemon.stop* or being idle, removes
its sockets and _MDIR_/daemon.json and leaves its runners running.

# FINDING PYTHON

Flows of *format = "0"*, and the drivers the Python host runs, need a Python
interpreter with both *hmz-flowrt* and *hmz-drivers* installed. *hmz-daemon*
uses the first one that has them out of:

. the absolute path *HMZ_PYTHON* names, tried alone where it is set;
. the absolute path *HMZ_PYTHON_FOUND* names, tried alone where it is set;
. _python3_ in the directory *hmz-daemon* itself is in;
. _python3_ in the directory the *hmz* found on *PATH* is in, once every
  symbolic link to it is followed, as *uv tool install* leaves one.

It hands the one it found to its runners in *HMZ_PYTHON_FOUND*, and to nothing
else. Where there is none,
the daemon starts and serves all the same: only what needs a Python flow or
driver is refused, saying which interpreters were tried.

# OPTIONS

*--ready-fd* _FD_
	File descriptor number of an inherited pipe write end on which *daemon* or
	*runner* writes *listening* (or an error line) before closing the descriptor.

*--workspace* _PATH_
	*runner*: absolute path to the workspace directory served by this host.

*--slot* _SLOT_
	*runner*: which host of the workspace it is. Empty, the default, for the
	workspace's own host, which holds its epics; or *chat:*_HEX_, *ai:*_HEX_ or
	*exec:*_HEX_, _HEX_ being 1 to 32 lowercase hexadecimal digits, for the host
	of one chat, one AI-chan chat or one command.

*-V*, *--version*
	Print the *hmz-daemon* version and protocol version and exit 0.

*-h*, *--help*
	Write the help text and exit 0.

# EXIT STATUS

*0*
	Clean shutdown on *SIGINT*/*SIGTERM*, successful parent handoff after
	*daemon* detach, or help/version written.

*1*
	Fatal startup, lock, socket bind, or runtime error.

*2*
	Usage error (unknown flag, missing required option, invalid slot, or invalid
	descriptor).

*130*
	Interrupted by *SIGINT* during startup.

# ENVIRONMENT

*XDG_CONFIG_HOME*, *XDG_DATA_HOME*, *XDG_STATE_HOME*, *XDG_CACHE_HOME*, *XDG_RUNTIME_DIR*
	Select this machine's configuration directory _CONFIG_, data directory
	_DATA_, state directory _STATE_, cache directory _CACHE_, and machine
	directory _MDIR_.

*HUMANIZE_HOME*
	An earlier home, looked in only for what is still to be migrated.

*TMPDIR*, *TEMP*, *TMP*
	Fallback directory for _MDIR_ (_TMPDIR_/hmz-_UID_) when *XDG_RUNTIME_DIR*
	is unset or not an absolute directory owned by the caller.

*HOME*, *PATH*, *SHELL*, *USER*, *LOGNAME*
	Base directory for default XDG paths, the login shell *run* asks, and
	locating *coganchor*, *git*, *hmz* and *format = "1"* plugin executables.
	Where *HOME*, *SHELL*, or both *USER* and *LOGNAME* are unset or empty,
	the user's entry in _/etc/passwd_ counts, and where that has none, on
	Linux, what *getent*(1) answers within 5 seconds. Without a home, and
	without XDG variables that name every directory, *run* does not start.
	Empty and relative entries of *PATH* are dropped at startup, here and for
	every process started.

*HMZ_PYTHON*
	The absolute path of the Python interpreter that flows and drivers run on.
	Only the user sets it, and what runs under the daemon has it as the daemon
	does. Unset, it is searched for: see *FINDING PYTHON*.

*HMZ_PYTHON_FOUND*
	The same, as filled in where the user named none: by the client that starts
	the daemon, to its own Python, and by *hmz-daemon* for its runners. Handed
	to nothing else.

*UV_TOOL_BIN_DIR*
	Added by *run* at the end of a login shell's *PATH*, with _~/.local/bin_ and
	the system's own directories, where it lacks them.

*HMZ_FLOW_CALLBACK*
	Never read. Set for a flow worker to its token and the socket it calls back
	on, _TOKEN_:_SOCKET_.

# FILES

_MDIR_/daemon.sock, _MDIR_/ingress.sock, _MDIR_/ai-\*.sock
	Mode-0600 Unix-domain stream sockets served by *hmz-daemon*.

_MDIR_/flow-\*.sock
	Mode-0600 socket for one flow worker on this machine, removed with it: a
	runner's for an epic, the daemon's to ask what a flow declares, or of one
	started ahead.

_MDIR_/coganchor.sock
	The *coganchor controller* every other machine and every fence is reached
	through; started where none runs.

_MDIR_/daemon.json, _MDIR_/daemon.lock
	Presence record (pid, protocol) and startup exclusion lock.

_MDIR_/daemon.log
	What a detached daemon writes on standard output and standard error.

_MDIR_/hosts/_KEY_.json, _MDIR_/hosts/_KEY_.json.lock
	One host's record, and the file its runner holds a lock on while it runs.

_CONFIG_/settings.toml, _CONFIG_/.settings.toml.lock
	Shared Humanize configuration, written atomically under a lock on the second
	file. One that cannot be read is never written over.

_DATA_/secrets.json
	Named device secrets used to validate *ingress.sock* downgrade preambles. One
	that cannot be read is never written over.

_DATA_/providers/_CLI_/_NAME_/
	One account, mode 0700.

_DATA_/flows/, _DATA_/flowverses/, _DATA_/envdrivers/, _DATA_/harnessdrivers/
	What is installed on this machine, a directory for each.

_DATA_/epics/, _DATA_/chats/, _DATA_/ai/
	The epics, the chats and AI-chan's chats, a directory for each: its record,
	its journal, and _host.log_, what its runner wrote.

_WORKSPACE_/.hmz/
	The flows of a workspace, and the manifests of its env drivers and harness
	drivers.

_MDIR_/pinned/, _MDIR_/backup/, _MDIR_/models/, _MDIR_/prices.json, _MDIR_/releases.json
	What was fetched and can be fetched again: repositories flows and drivers
	come from, the copy of each backup target that is pushed from, the models
	harnesses offer, prices, and the latest release.

_CACHE_/archives/, _CACHE_/files/
	Archives unpacked, and files on their way to or from a client.

_STATE_/
	What a later run cleans up after or goes on from, the copies of files that
	environments on other machines work on among it.

_CACHE_/envdrivers/, _CACHE_/harnessdrivers/
	The Python packages drivers depend on, installed there by their hosts.

~/.cache/hmz/flow-workers/_DIGEST_/
	On the machine of a remote _flow_env_: the Python environment of its flow
	workers, kept for the next one with the same digest, and beside it the files
	of the flows they run.

# EXAMPLES

Run the daemon in the foreground:

```
hmz-daemon run
```

Start a detached daemon reporting readiness on file descriptor 4:

```
hmz-daemon daemon --ready-fd 4
```

Start a host runner for a workspace:

```
hmz-daemon runner --workspace /srv/project --ready-fd 5
```

Run flows and drivers on a Python of your own choosing:

```
HMZ_PYTHON=/opt/hmz/bin/python3 hmz-daemon run
```
