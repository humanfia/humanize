hmz-web(1)

# NAME

hmz-web - serve the browser web interface on loopback

# SYNOPSIS

*hmz-web* [*--host* _ADDR_] [*--port* _PORT_] [*--origin* _ORIGIN_]
\[*--allow-host* _HOST_] [*--no-open*] [*--attached*] [*-w* _DIR_]
\[*-t* *local*] [*--no-color*] [*-q* | *-v*]

# DESCRIPTION

*hmz-web* serves the web interface of *hmz* from its own HTTP/WebSocket bridge
process until stopped, offering *-w*/*--workspace* (the current directory by
default) first for a new epic. It reaches this machine's controller, starting
it where none runs, before it listens, and holds no epic itself. Controllers of
other machines are added in the page.

A flow the page shows, by a path or an id, be it of the page's address, a link
or the catalogue, is shown from what its *hmz.toml* says: no code of it is
fetched or run until the person presses to load it or to start an epic of it.
Beside that button the page says the path, or the host, repository, directory
and version, the machine, and that the flow's code runs there as the user,
outside the sandbox. What an answer says was fetched is shown, that of the
check beside the button that starts the epic.

*hmz-web* is a program of its own, installed from the package of that name (such
as with *uv tool install hmz-web*), and needs no *hmz*. Where there is no
*hmz-daemon* of its release, it fetches the programs of that release as
*hmz update --programs* does.

Before anything else, it sets its core size limit as *hmz*(1) does.

By default (when *--host* is omitted), it listens on *127.0.0.1* and, where
this machine has IPv6, on *::1*, on the same port, and admits connections from
loopback addresses alone. When *--host* _ADDR_ is given, it binds that address
instead; if _ADDR_ is not a loopback address, non-loopback client connections
are admitted while the key cookie and origin/host admission checks remain
enforced. When *--allow-host* _HOST_ is given, incoming requests must carry a
*Host* header matching one of the allowed hosts, or they are refused with 403.

Whenever *--host* names a non-loopback address, or *--allow-host* or *--origin*
is given, *hmz-web* writes a prominent security warning to standard error
stating that exposing the server beyond loopback or behind a reverse proxy is
at the operator's own risk and that securing access is the operator's
responsibility.

Unless *--no-open* is given, it opens a browser on its address where this
machine is macOS or *DISPLAY* or *WAYLAND_DISPLAY* is set; otherwise it writes
the address to standard output. The address carries the key that admits the
browser.

It stops on *SIGINT*, *SIGTERM* or *SIGHUP*, and with *--attached* when
standard input ends or cannot be read. Stopping it stops no epic.

# OPTIONS

*--host* _ADDR_
	The IP address (or *localhost*) to listen on, such as *127.0.0.1*, *::1*,
	*0.0.0.0*, *::*, or a LAN/VPN interface address. Default: loopback
	(*127.0.0.1* and, where this machine has IPv6, *::1*). Binding a
	non-loopback address relaxes loopback-only client IP enforcement and
	writes a security warning to standard error.

*--port* _PORT_
	The port to listen on, 0 to 65535; 0 is any free port. Default: the port
	the last *hmz-web* listened on, or any free port where that one cannot
	be bound.

*--origin* _ORIGIN_
	The origin, *http*[*s*]*://*_HOST_[*:*_PORT_], a reverse proxy that
	rewrites *Host* serves the page at; requests from it are admitted too.
	Writes a security warning to standard error.

*--allow-host* _HOST_
	An allowed *Host* header value, as _HOST_ or _HOST_*:*_PORT_ (for IPv6,
	*[*_ADDR_*]* or *[*_ADDR_*]:*_PORT_). May be given more than once. When
	set, requests whose *Host* header does not match an allowed host are
	refused with 403, and allowed hosts are also admitted alongside
	*--origin* and *Sec-Fetch-Site*. Writes a security warning to standard
	error.

*--no-open*
	Print the address rather than open a browser on it.

*--attached*
	Also stop once standard input closes.

*-w*, *--workspace* _DIR_
	Initial workspace directory offered by the UI (current directory by
	default).

*-t*, *--target* *local*
	The controller to serve: *local*, this machine's, as without the option.
	Any other name is refused with 1, and nothing is served.

*--no-color*, *-q*, *--quiet*, *-v*, *--verbose*
	As the commands of *hmz* take them (see *hmz*(1)).

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0*
	Stopped cleanly by a signal or by the end of standard input, or help was
	written.

*1*
	Incompatible controller protocol version, no port can be bound, or
	*-t* names another controller than *local*.

*2*
	Usage error.

*3*
	This machine's controller could not be reached or started, as where there is
	no *hmz-daemon* of this release and it could not be fetched.

*130*
	Interrupted.

# ENVIRONMENT

*DISPLAY*, *WAYLAND_DISPLAY*
	Whether a browser is opened off macOS.

*NO_COLOR*, *FORCE_COLOR*, *TERM*
	Whether escapes are written.

# FILES

_STATE_/web-port
	The port the last *hmz-web* listened on.

_MDIR_/web-_PORT_.html
	The page a browser is opened on while serving.

_DATA_/programs/_VERSION_/
	The programs of its release.

# EXAMPLES

Serve on port 8080 behind a proxy at *https://hmz.example.com*, without opening
a browser:

```
hmz-web --port 8080 --origin https://hmz.example.com --no-open
```

Bind all interfaces on port 8080 behind a reverse proxy, admitting only the
proxy's *Host* header:

```
hmz-web --host 0.0.0.0 --port 8080 --allow-host hmz.example.com --no-open
```
