hmz-connector(1)

# NAME

hmz-connector - run or list transport connectors (stdio, tcp, p2p)

# SYNOPSIS

*hmz connector list* [*--json*] [*--no-color*] [*-q* | *-v*]

*hmz connector stdio* [*--route* _ROUTE_] [*--no-color*] [*-q* | *-v*]

*hmz connector tcp* _ADDR:PORT_ [*--no-color*] [*-q* | *-v*]

*hmz connector p2p* [*--no-color*] [*-q* | *-v*]

# DESCRIPTION

*hmz connector* delegates to the standalone Rust *hmz-connector* binary
(discovered via the *connector* setting in _CONFIG_/settings.toml, *PATH*, or
a development checkout's Cargo *target/* directory). Each connector runs in its
own independent process and bridges external clients to this machine's
Unix-only controller (*hmz ctl*), surviving controller restarts.

Where there is no *hmz-connector* of its version, a released *hmz* first fetches
the programs of its release, as *hmz update --programs* does; where that fails,
*hmz connector* writes an install hint to standard error and exits 4.

*list*
	Lists the built-in connector kinds (*stdio*, *tcp*, *p2p*) and whether the
	*hmz-connector* binary is available on this machine.

*stdio*
	Delegates to *hmz-connector stdio*. Carries standard input to this
	machine's controller (_MDIR_/daemon.sock, starting it where none runs) and
	controller responses to standard output after the handshake line
	*{"hmz":"stdio/1"}*, until either side closes. This is what *ssh* and *wsl*
	routes and the desktop application invoke. With *--route* _ROUTE_, bridges
	standard input and output to the remote controller that route reaches,
	terminating route TLS itself; for an untrusted route the first line of
	standard input is *{"secret": "*_SECRET_*"}* and is not forwarded.

*tcp*
	Delegates to *hmz-connector tcp* _ADDR:PORT_. Runs a standalone TCP +
	TLS 1.3 PSK listener verifying peers against read-only _DATA_/secrets.json
	and forwarding each authenticated stream to _MDIR_/ingress.sock preceded by
	the local identity-downgrade preamble
	*{"trusted":false,"device":"*_SECRET_NAME_*"}*. Only listens while at least
	one secret exists in _DATA_/secrets.json.

*p2p*
	Delegates to *hmz-connector p2p*. Runs a standalone WebRTC + multi-media
	signaling + TLS 1.3 PSK listener watching _DATA_/secrets.json for room
	refreshes and forwarding authenticated peers to _MDIR_/ingress.sock with
	the local identity-downgrade preamble.

# OPTIONS

*--route* _ROUTE_
	*stdio*: remote controller route to dial instead of this machine's
	controller.

*--json*
	*list*: write connector availability as one JSON document.

*--no-color*, *-q*, *--quiet*, *-v*, *--verbose*
	As every command takes them (see *hmz*(1)).

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0*
	Connector exited cleanly, *list* completed, or help was written.

*1*
	Refused, target controller could not be reached, invalid or rejected
	secret, or listener bind failure.

*2*
	Usage error.

*4*
	The *hmz-connector* binary is not installed.

*130*
	Interrupted (*SIGINT*).

# ENVIRONMENT

*XDG_CONFIG_HOME*, *XDG_DATA_HOME*, *XDG_RUNTIME_DIR*, *TMPDIR*, *PATH*
	Locate settings, secrets, controller Unix sockets, and the *hmz-connector*
	binary.

# FILES

_MDIR_/daemon.sock
	Trusted local controller socket used by *stdio*.

_MDIR_/ingress.sock
	Downgraded ingress socket used by *tcp* and *p2p*.

_DATA_/secrets.json
	Read-only peer secrets verified by *tcp* and *p2p*.

_CONFIG_/settings.toml
	Provides *connector* binary override, *listen*, and *ice_servers* settings.

# EXAMPLES

Run the stdio bridge (as used over SSH or by the desktop app):

```
hmz connector stdio
```

Open a stdio session to a remote TCP controller:

```
printf '{"secret": "%s"}\n' "$SECRET" | hmz connector stdio --route tcp://box:7443
```

Run the standalone TCP TLS-PSK connector:

```
hmz connector tcp 0.0.0.0:7443
```
