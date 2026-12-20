hmz-connector-stdio(1)

# NAME

hmz-connector-stdio - bridge standard input and output to an hmz daemon

# SYNOPSIS

*hmz connector stdio* [*--route* _ROUTE_]

# DESCRIPTION

*hmz connector stdio* bridges standard input and standard output to an hmz
daemon's JSON-RPC 2.0 NDJSON session (see *protocol/daemon/asyncapi.yaml*).

With no *--route*, it connects to this machine's local daemon over
_MDIR_/daemon.sock (starting the daemon on demand where none runs, verifying
that the socket's peer user id matches its own), writes the sync line
*{"hmz":"stdio/1"}* followed by LF to standard output, and splices standard
input and standard output to the daemon session until either side closes.
This is the remote command invoked by *ssh://* and *wsl* routes, and the local
stdio bridge used by desktop and embedded clients.

With *--route* _ROUTE_, it connects to the daemon reached by _ROUTE_. For an
untrusted route (*tcp://* or *p2p*), it reads one first line
*{"secret": "*_SECRET_*"}* from standard input (never forwarded to the daemon),
completes TLS 1.3 External PSK with the remote connector, and writes the sync
line *{"hmz":"stdio/1"}* followed by LF once TLS-PSK is up; a missing,
malformed, or refused secret exits 1 without writing the sync line.

Half-close is not used: when either side ends or errors, both directions close.
Nothing other than the sync line and session NDJSON lines is ever written to
standard output; diagnostics go to standard error. *SIGINT* exits 130 at once.

# OPTIONS

*--route* _ROUTE_
	The daemon route to reach (*unix:*[_PATH_], *tcp://* _HOST_:*PORT*,
	*ssh://...*, *wsl*[:_DISTRO_], or *p2p*). Defaults to this machine's
	local *daemon.sock*.

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0*
	The session ended cleanly when either side closed, or help was written.

*1*
	Refusal or transport failure: the daemon could not be started or reached,
	the peer user id or protocol version was rejected, or the secret on an
	untrusted route was missing or refused.

*2*
	Usage error (invalid option or malformed route).

*130*
	Interrupted by *SIGINT*.

# ENVIRONMENT

*HUMANIZE_HOME*, *XDG_CONFIG_HOME*, *XDG_DATA_HOME*, *XDG_STATE_HOME*, *XDG_CACHE_HOME*, *XDG_RUNTIME_DIR*
	Select this machine's hmz directories and machine directory _MDIR_.

*TMPDIR*, *TEMP*, *TMP*
	Fallback directory for _MDIR_ when *XDG_RUNTIME_DIR* is unset or not an
	absolute directory owned by the caller.

*HOME*, *PATH*, *SHELL*, *WSL_DISTRO_NAME*
	Used to locate *ssh*, *wsl.exe*, and SSH configuration when *--route*
	names a remote carrier.

*SSLKEYLOGFILE*
	Where set, Python's *ssl* module appends TLS key material for an untrusted
	*--route*.

# FILES

_MDIR_/daemon.sock, _MDIR_/daemon.json, _MDIR_/daemon.lock
	The local daemon's Unix socket, presence record, and startup lock.

_CONFIG_/settings.toml
	Settings read when resolving routes.

~/.ssh/config
	Read by *ssh* when *--route* names an *ssh://* route.

# EXAMPLES

Bridge standard input and output to this machine's local daemon:

```
hmz connector stdio
```

Open a stdio session to a remote TCP connector using a secret passed on
standard input:

```
printf '{"secret": "%s"}\n' "$SECRET" | hmz connector stdio --route tcp://box:7443
```
