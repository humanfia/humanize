hmz-daemon(1)

# NAME

hmz-daemon - standalone Unix-socket JSON-RPC 2.0 control plane and per-host runner for Humanize

# SYNOPSIS

*hmz-daemon* *run*

*hmz-daemon* *status* [*--json*]

*hmz-daemon* *stop* [*--json*]

*hmz-daemon* *serve* [*--listen* _SPEC_]... [*-q*]

*hmz-daemon* *service* (*install* | *uninstall* | *status*) [*--json*]

*hmz-daemon* *fetch*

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
  *hmz-flowrt*, started through the coganchor controller on this machine as on
  any other;
- an env driver or a harness driver of *format = "0"*, each of Humanize's own
  among them: Humanize's Python driver host.

A flow on this machine is held to no fence: it has the user's rights and the
daemon's whole environment.

It listens on local mode-0600 Unix-domain sockets inside the machine directory
_MDIR_ alone and never binds a network listener; *serve* starts *hmz-connector*
for that.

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
	keeping its own *XDG_\** locations, *HUMANIZE_HOME* and *HMZ_PYTHON*; a shell
	that has not answered within 5 seconds, or fails, leaves its own environment
	in use.

*status*
	Says whether a daemon of this machine runs, its pid, version and sockets,
	and how many runners it has. Starts none. With *--json*, one object:
	*running*, *pid*, *socket*, *ingress*, *version*, *runners* and *active*, the
	runners with something going; *pid* and the last three are null where none
	runs, and the last three also where one of another protocol does not say.

*stop*
	Sends *SIGTERM* to the daemon of this machine and waits at most 5 seconds
	until it takes no more connections. Its runners go on. Writes *stopped
	hmz-daemon (pid* _PID_*)*, or with *--json* an object with *stopped* true and
	*pid*.

*serve*
	Keeps a daemon of this machine running in the foreground, and one
	*hmz-connector* for each listener of *--listen* and of the setting *listen*,
	each once, until *SIGINT* or *SIGTERM*, when what it started ends and the
	runners go on; *SIGHUP* is ignored. A daemon that
	runs already is left as it is, and one is started once it has ended. It
	starts *hmz-daemon run* for that, with all *run* says of the login shell;
	connectors keep the environment of *serve*. Writes *hmz-daemon serve:
	listening on* _ROUTE_ to standard output as each listener opens. A connector
	that exits is started again after 1 second, doubling up to 60; where the
	daemon it started exits unasked, it ends the connectors and exits 1. On
	Linux the connectors end with it, whatever ends it. The *hmz-connector* it
	starts is the one the setting *connector* names, else the one beside
	*hmz-daemon*, else the one of its own version in _DATA_/programs/_VERSION_/,
	else the first of its own version on *PATH*. Without one it exits 4 where
	*--listen* names a listener, and skips those of the settings, saying so.

*service*
	Manages the user's login service, a *launchd* agent on macOS and a *systemd*
	user unit on Linux, that runs *serve* of this very program. Refused on any
	other system.

	*install* writes, enables and starts it, with the storage locations and the
	*PATH* of its caller, the variables that are unset among them, and the
	temporary directory where _MDIR_ is in it. One that runs otherwise is started
	anew; its runners go on. Writes *hmz-daemon service: installed* _PATH_.

	*uninstall* stops, disables and removes it; its runners go on. Writes
	*hmz-daemon service: uninstalled* _PATH_.

	*status* says whether it is installed, enabled and active, its file and its
	pid.

	With *--json*, *install* and *uninstall* write an object with *action* and
	*path*, and *status* one with *manager*, *installed*, *enabled*, *active*,
	*pid* and *path*.

*fetch*
	Brings Humanize's own drivers of this release, the Python environment they
	run in and that of a flow without _dependencies_, where they are not there,
	and writes the directory of the drivers to standard output. The daemon
	fetches the drivers in the background as it starts, and brings each of the
	three where a call needs it. A build of a checkout fetches no drivers and
	names its own _packages/hmz-drivers_.

*daemon*
	Detaches into a new session (double-fork), acquires _MDIR_/daemon.lock,
	binds _MDIR_/daemon.sock and _MDIR_/ingress.sock, writes _MDIR_/daemon.json,
	and writes a single *listening* line followed by LF to *--ready-fd* (when
	supplied) once the sockets accept connections. With no session and no runner
	left, it exits 2 seconds after the last one went, or 60 seconds after it
	started where none ever came. With runners but no session for 2 seconds, it
	also exits once _DATA_/programs/ holds a later release than the one it is,
	unless a runner of an *ai:* slot is among them; the next daemon takes the
	runners over.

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

A daemon that ends, whether by a signal, *hmz-daemon stop* or being idle, removes
its sockets and _MDIR_/daemon.json and leaves its runners running.

# DRIVERS

Humanize's own drivers are the packages in _packages/hmz-drivers/_ of
https://github.com/humanfia/humanize at the tag *v*_VERSION_. *hmz-daemon* fetches
them with *git*, or as an archive where *git* cannot, into
_DATA_/drivers/_VERSION_/, and takes them only where their content has the
SHA-256 it was built with. A fetch is given up after 900 seconds. The drivers of
the release before, and of any that still runs, are kept. Without them the
daemon serves all the same: only what needs one is refused, saying why.

# PYTHON

A driver of *format = "0"* runs in a Python environment *hmz-daemon* makes under
_DATA_/python/, from the lock file among its drivers, with *uv* or, where there
is none, with *python3 -m venv* and *pip*, and from archives alone whose SHA-256
that file states. It stands on a Python of 3.13 or
later: the one *HMZ_PYTHON* names; else one *uv* has or fetches; else the first
_python3_ on *PATH*.

A flow of *format = "0"* runs in an environment of its own under
_~/.cache/hmz/flow-workers/_, on the machine of its _flow_env_, with *hmz-flowrt*
of this release and what the flow's _dependencies_ name. On this machine, an
*HMZ_PYTHON* that has *hmz-flowrt* is used for it as it is.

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

*--listen* _SPEC_
	*serve*: a listener beside those of the setting *listen*, *tcp://*_ADDR_*:*_PORT_
	or *p2p*. Repeatable.

*--json*
	*status*, *stop*, *service*: write the result as one JSON document on standard
	output; a refusal as *{"error": {"code":* _N_*, "message":* _TEXT_*}}*.

*-q*, *--quiet*
	*serve*: do not say on standard error that a connector is started again, that a
	listener of the settings is skipped, or that a daemon is started in place of
	one that ended.

*-V*, *--version*
	Print the *hmz-daemon* version and protocol version and exit 0.

*-h*, *--help*
	Write the help text and exit 0.

# EXIT STATUS

*0*
	Clean shutdown on *SIGINT*/*SIGTERM*, successful parent handoff after
	*daemon* detach, done, or help/version written. *status*: a daemon runs.

*1*
	Fatal startup, lock, socket bind, or runtime error. *stop*: no daemon runs.
	*serve*: the daemon did not start, or exited unasked. *service*: refused, no
	service to uninstall, another system, or the service manager failed. *fetch*:
	it could not be fetched, or is not the release's.

*2*
	Usage error (unknown flag, missing required option, invalid slot, invalid
	listener, or invalid descriptor).

*3*
	*status*: no daemon runs, or it did not answer within 10 seconds. *stop*: it
	did not stop within 5 seconds. Both: _MDIR_ is not a directory of this user's
	that nobody else can write.

*4*
	*serve*: *--listen* names a listener and there is no *hmz-connector*.

*130*
	Interrupted by *SIGINT* during startup.

# ENVIRONMENT

*XDG_CONFIG_HOME*, *XDG_DATA_HOME*, *XDG_STATE_HOME*, *XDG_CACHE_HOME*, *XDG_RUNTIME_DIR*
	Select this machine's configuration directory _CONFIG_, data directory
	_DATA_, state directory _STATE_, cache directory _CACHE_, and machine
	directory _MDIR_.

*HUMANIZE_HOME*
	The home of a release before 0.4: kept from agents as *~/.hmz* is, and read
	for nothing.

*TMPDIR*, *TEMP*, *TMP*
	Fallback directory for _MDIR_ (_TMPDIR_/hmz-_UID_) when *XDG_RUNTIME_DIR*
	is unset or not an absolute directory owned by the caller.

*HOME*, *PATH*, *SHELL*, *USER*, *LOGNAME*
	Base directory for default XDG paths, the login shell *run* asks, and
	locating *coganchor*, *hmz-connector*, *git*, *uv*, *python3* and
	*format = "1"* plugin executables.
	Where *HOME*, *SHELL*, or both *USER* and *LOGNAME* are unset or empty,
	the user's entry in _/etc/passwd_ counts, and where that has none, on
	Linux, what *getent*(1) answers within 5 seconds. The home of a _~NAME_ in
	a path is looked up the same way. Without a home, and
	without XDG variables that name every directory, *run* does not start.
	Empty and relative entries of *PATH* are dropped at startup, here and for
	every process started.

*HMZ_PYTHON*
	The absolute path of a Python of 3.13 or later: what the environment of the
	drivers is made on and, where it has *hmz-flowrt*, what flows on this machine
	run on. Only the user sets it, and what runs under the daemon has it as the
	daemon does. See *PYTHON*.

*HTTP_PROXY*, *HTTPS_PROXY*, *ALL_PROXY*, *NO_PROXY*
	The proxies *git*, the price list, the news of releases and the archive of
	Humanize's own drivers are reached through, by these names in small letters
	too. The archive of a flow, a flowverse or any other driver is downloaded
	through none.

*UV_TOOL_BIN_DIR*
	Added by *run* at the end of a login shell's *PATH*, with _~/.local/bin_ and
	the system's own directories, where it lacks them.

# FILES

_MDIR_/daemon.sock, _MDIR_/ingress.sock, _MDIR_/ai-\*.sock
	Mode-0600 Unix-domain stream sockets served by *hmz-daemon*.

_MDIR_/coganchor.sock
	The *coganchor controller* every other machine, every fence, every flow worker
	and every coding agent is reached through; started where none runs.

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

_DATA_/drivers/_VERSION_/
	Humanize's own drivers of a release.

_DATA_/python/_DIGEST_/
	The Python environment drivers run in.

_DATA_/programs/
	The programs of each release, put there by clients. Read only.

~/Library/LaunchAgents/ai.humanfia.hmz.daemon.plist
	The login service on macOS.

$XDG_CONFIG_HOME/systemd/user/hmz-daemon.service
	The login service on Linux.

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
	On the machine of a _flow_env_, this one or another: the Python environment
	of its flow workers, kept for the next one with the same digest, and beside
	it, on another machine, the files of the flows they run.

_CACHE_/flows/_HOST_/_REPOSITORY_/-/_COMMIT_/
	On the machine of a _flow_env_, this one or another: the checkout of a flow
	named by an id at one commit, and beside it a copy of it that an
	*[exec].setup* ran in. Nobody writes one once it is there; one whose files are
	not those put there is fetched again.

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

Have drivers stand on a Python of your own choosing:

```
HMZ_PYTHON=/opt/hmz/bin/python3 hmz-daemon run
```

Run the daemon and a TCP connector in the foreground, and at every login:

```
hmz-daemon serve --listen tcp://0.0.0.0:7443
hmz-daemon service install
```

Ask after it, and stop it:

```
hmz-daemon status --json
hmz-daemon stop
```
