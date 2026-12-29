hmz-serve(1)

# NAME

hmz-serve - run the local controller and configured connectors in the foreground

# SYNOPSIS

*hmz serve* [*--listen* _SPEC_]... [*--no-color*] [*-q* | *-v*]

# DESCRIPTION

*hmz serve* is a lightweight foreground orchestrator that ensures this
machine's Unix-only controller (*hmz ctl*) is running and supervises any
configured independent network connector processes (*hmz connector tcp*,
*hmz connector p2p*). It runs until *SIGINT* or *SIGTERM*; *SIGHUP* is ignored.

*hmz serve* reads listener specifications from the *listen* setting in
_CONFIG_/settings.toml and from any *--listen* options (deduplicated). For
each listener kind:

- *tcp://...* listeners are served by launching the standalone
  *hmz-connector* binary (*hmz-connector tcp*), which terminates TLS 1.3
  PSK itself using read-only _DATA_/secrets.json and forwards authenticated
  sessions to _MDIR_/ingress.sock with an identity-downgrade preamble.
- *p2p* listeners are served by launching the standalone *hmz-connector*
  binary (*hmz-connector p2p*), which handles WebRTC/signaling and TLS 1.3
  PSK itself and forwards sessions to _MDIR_/ingress.sock.

If a requested listener requires the standalone *hmz-connector* binary and it is
not installed, *hmz serve* reports an actionable GitHub Release install hint on
standard error and exits 4 (for explicit *--listen*) or logs the hint and skips
that listener (when configured only in settings).

As each listener opens, *hmz serve* (or its supervised connector) writes
*hmz serve: listening on* _ROUTE_ to standard output. If a supervised
connector exits unexpectedly, *hmz serve* restarts it with exponential backoff
(1 second up to 60 seconds). If the controller itself exits unexpectedly while
*hmz serve* owns it, *hmz serve* stops its supervised connectors and exits 1.
Connectors survive controller restarts when restarted independently.

Without a terminal, the controller that *hmz serve* starts resolves the caller's
login shell environment (including *PATH*) for itself and its children, dropping
empty and relative *PATH* entries and preserving explicit XDG storage variables
(and unsets): see *hmz-daemon*(1). Connectors keep the environment of *hmz serve*.

# OPTIONS

*--listen* _SPEC_
	Additional listener specification (such as *tcp://0.0.0.0:7443* or *p2p*)
	to supervise alongside the *listen* setting. Repeatable. A malformed
	specification is a usage error.

*--no-color*
	Disable ANSI escapes.

*-q*, *--quiet*, *-v*, *--verbose*
	As every command takes them (see *hmz*(1)).

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0*
	Stopped cleanly by *SIGINT* or *SIGTERM*, or help was written.

*1*
	Refused (for example, controller failed to start or exited unexpectedly).

*2*
	Usage error.

*4*
	There is no *hmz-daemon* of this release and it could not be fetched, or a
	required connector is not installed.

*130*
	Interrupted.

# ENVIRONMENT

*SHELL*, *PATH*, *UV_TOOL_BIN_DIR*
	Used by the controller to resolve the login shell environment when started
	without a terminal.

*XDG_CONFIG_HOME*, *XDG_DATA_HOME*, *XDG_STATE_HOME*, *XDG_CACHE_HOME*, *XDG_RUNTIME_DIR*, *TMPDIR*, *TEMP*, *TMP*
	Storage and runtime locations inherited by the controller and connectors.

# FILES

_MDIR_/daemon.sock, _MDIR_/ingress.sock
	Unix sockets of this machine's controller.

_CONFIG_/settings.toml
	Provides *listen* and *ice_servers* settings.

_DATA_/secrets.json
	Read-only secrets read by supervised network connectors.

# EXAMPLES

Run the controller and a TCP TLS-PSK connector in the foreground:

```
hmz serve --listen tcp://0.0.0.0:7443
```

Run the controller with both TCP and P2P connectors:

```
hmz serve --listen tcp://0.0.0.0:7443 --listen p2p
```
