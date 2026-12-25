hmz-daemon(1)

# NAME

hmz-daemon - standalone Unix-socket JSON-RPC 2.0 control plane and per-host runner for Humanize

# SYNOPSIS

*hmz-daemon* *run*

*hmz-daemon* *daemon* [*--ready-fd* _FD_]

*hmz-daemon* *runner* *--workspace* _PATH_ *--slot* _SLOT_ [*--ready-fd* _FD_]

*hmz-daemon* (*-V* | *--version*)

# DESCRIPTION

*hmz-daemon* is a standalone single-executable Rust daemon that serves
Humanize's local Unix-socket JSON-RPC 2.0 control plane (*protocol/daemon/openrpc.json*
and *protocol/daemon/asyncapi.yaml*) and supervises per-workspace host runner
processes and *format = "1"* pure-protocol plugin processes (*env-driver*,
*harness-driver*, and *flow*).

It listens exclusively on local mode-0600 Unix-domain sockets inside the
machine directory (_MDIR_/daemon.sock, _MDIR_/ingress.sock, and
_MDIR_/ai-\*.sock) and never binds public network listeners directly.

*run*
	Starts the daemon control plane in the foreground until *SIGINT* or
	*SIGTERM*. Acquires _MDIR_/daemon.lock, binds _MDIR_/daemon.sock and
	_MDIR_/ingress.sock, writes _MDIR_/daemon.json, and serves JSON-RPC 2.0
	sessions. *SIGHUP* is ignored.

*daemon*
	Detaches into a new session (double-fork), acquires _MDIR_/daemon.lock,
	binds _MDIR_/daemon.sock and _MDIR_/ingress.sock, writes _MDIR_/daemon.json,
	and writes a single *listening* line followed by LF to *--ready-fd* (when
	supplied) once the sockets accept connections.

*runner*
	Runs a detached per-workspace host process for *--workspace* _PATH_ and
	*--slot* _SLOT_. Acquires and locks _MDIR_/hosts/_KEY_.json, connects to
	_MDIR_/daemon.sock using *runners.hello*, supervises active epics, chats,
	environments, and *format = "1"* plugin processes for that host, and writes
	a single *listening* line to *--ready-fd* (when supplied) once ready.

# OPTIONS

*--ready-fd* _FD_
	File descriptor number of an inherited pipe write end on which *daemon* or
	*runner* writes *listening* (or an error line) before closing the descriptor.

*--workspace* _PATH_
	*runner*: absolute path to the workspace directory served by this host.

*--slot* _SLOT_
	*runner*: host slot identifier (such as *main*, *chat:<id>*, or *ai:<id>*).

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
	Usage error (unknown flag, missing required option, or invalid descriptor).

*130*
	Interrupted by *SIGINT* during startup.

# ENVIRONMENT

*HUMANIZE_HOME*, *XDG_CONFIG_HOME*, *XDG_DATA_HOME*, *XDG_STATE_HOME*, *XDG_CACHE_HOME*, *XDG_RUNTIME_DIR*
	Select this machine's configuration directory _CONFIG_, data directory
	_DATA_, state directory _STATE_, cache directory _CACHE_, and machine
	directory _MDIR_.

*TMPDIR*, *TEMP*, *TMP*
	Fallback directory for _MDIR_ (_TMPDIR_/hmz-_UID_) when *XDG_RUNTIME_DIR*
	is unset or not an absolute directory owned by the caller.

*HOME*, *PATH*, *SHELL*, *USER*, *LOGNAME*
	Base directory for default XDG paths and locating *coganchor*, *git*,
	*ssh*, and *format = "1"* plugin executables.

# FILES

_MDIR_/daemon.sock, _MDIR_/ingress.sock, _MDIR_/ai-\*.sock
	Mode-0600 Unix-domain stream sockets served by *hmz-daemon*.

_MDIR_/daemon.json, _MDIR_/daemon.lock
	Presence record (pid, protocol) and startup exclusion lock.

_MDIR_/hosts/_KEY_.json
	Per-host runner record and flock file.

_CONFIG_/settings.toml
	Shared Humanize configuration written atomically under flock.

_DATA_/secrets.json
	Named device secrets used to validate *ingress.sock* downgrade preambles.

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
hmz-daemon runner --workspace /srv/project --slot main --ready-fd 5
```
