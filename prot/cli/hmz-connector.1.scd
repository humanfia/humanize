hmz-connector(1)

# NAME

hmz-connector - run standalone transport connectors for the hmz control plane

# SYNOPSIS

*hmz connector list* [*--json*] [*--no-color*] [*-q* | *-v*]

*hmz connector stdio* [*--route* _ROUTE_] [*--no-color*] [*-q* | *-v*]

*hmz connector tcp* [*--listen* _SPEC_]... [*--no-color*] [*-q* | *-v*]

*hmz connector p2p* [*--no-color*] [*-q* | *-v*]

# DESCRIPTION

*hmz connector* launches standalone transport connectors discovered through the
*hmz.connectors* entry-point group. Each connector runs in its own independent
process and bridges external clients to this machine's Unix-only controller
(*hmz ctl*), surviving controller restarts.

Where the package for a requested connector is not installed, *hmz connector*
writes an actionable install hint (such as
*uv tool install 'hmz[connector-tcp]'* or *uv tool install 'hmz[connector-p2p]'*)
to standard error and exits 4.

*list*
	Lists every connector registered on this machine, its package, and whether
	it is available.

*stdio*
	Provided by *hmz-connector-stdio*. Carries standard input to this machine's
	controller (_MDIR_/daemon.sock, starting it where none runs) and controller
	responses to standard output after the handshake line
	*{"hmz":"stdio/1"}*, until either side closes. This is what *ssh* and *wsl*
	routes and the desktop application invoke. With *--route* _ROUTE_, bridges
	standard input and output to the remote controller that route reaches,
	terminating route TLS itself; for an untrusted route the first line of
	standard input is *{"secret": "*_SECRET_*"}* and is not forwarded.

*tcp*
	Provided by *hmz-connector-tcp*. Runs a standalone TCP + TLS 1.3 PSK
	listener on each *--listen* _SPEC_ (or the *tcp://* entries of *listen* in
	_CONFIG_/settings.toml). Verifies peers against read-only
	_DATA_/secrets.json and forwards each authenticated stream to
	_MDIR_/ingress.sock preceded by the local identity-downgrade preamble
	*{"trusted": false, "device": "*_SECRET_NAME_*"}*. Only listens while at
	least one secret exists in _DATA_/secrets.json.

*p2p*
	Provided by *hmz-connector-p2p*. Runs a standalone WebRTC + multi-media
	signaling + TLS 1.3 PSK listener watching _DATA_/secrets.json for room
	refreshes and forwarding authenticated peers to _MDIR_/ingress.sock with
	the local identity-downgrade preamble.

# OPTIONS

*--route* _ROUTE_
	*stdio*: remote controller route to dial instead of this machine's
	controller.

*--listen* _SPEC_
	*tcp*: TCP listener specification (for example *tcp://0.0.0.0:7443*).
	Repeatable.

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
	Refused, invalid or rejected secret, or listener bind failure.

*2*
	Usage error.

*3*
	Target controller could not be reached.

*4*
	The requested connector package is not installed.

*130*
	Interrupted (*SIGINT*).

# ENVIRONMENT

*XDG_CONFIG_HOME*, *XDG_DATA_HOME*, *XDG_RUNTIME_DIR*, *TMPDIR*
	Locate settings, secrets, and controller Unix sockets.

# FILES

_MDIR_/daemon.sock
	Trusted local controller socket used by *stdio*.

_MDIR_/ingress.sock
	Downgraded ingress socket used by *tcp* and *p2p*.

_DATA_/secrets.json
	Read-only peer secrets verified by *tcp* and *p2p*.

_CONFIG_/settings.toml
	Provides *listen* and *ice_servers* settings.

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
hmz connector tcp --listen tcp://0.0.0.0:7443
```
