hmz-web(1)

# NAME

hmz-web - open this machine's epics in a browser on it

# SYNOPSIS

*hmz web* [*--port* _PORT_] [*--origin* _ORIGIN_] [*--no-open*] [*--attached*]

# DESCRIPTION

*hmz web* serves the web interface of hmz from its own process until stopped,
offering the current directory first for a new epic. It reaches this machine's
daemon, starting it where none runs, before it listens, and holds no epic
itself.

It listens on *127.0.0.1* and, where this machine has IPv6, on *::1*, on the
same port, and on no other address. Unless *--no-open* is given, it opens a
browser on its address where this machine is a Mac or *DISPLAY* or
*WAYLAND_DISPLAY* is set; otherwise it writes the address to standard output.
The address carries the key that admits the browser.

It stops on *SIGINT*, *SIGTERM* or *SIGHUP*, and with *--attached* when standard
input ends or cannot be read. Stopping it stops no epic.

An interactive invocation without *--attached* or *--no-open* can offer a
storage migration before serving. See *hmz-migrate*(1).

# OPTIONS

*--port* _PORT_
	The loopback port to listen on, 0 to 65535; 0 is any free port. Default: the
	port the last *hmz web* listened on, or any free port where that one cannot
	be listened on.

*--origin* _ORIGIN_
	The origin, *http*[*s*]*://*_HOST_[*:*_PORT_], a reverse proxy that rewrites
	*Host* serves the page at; requests from it are admitted too.

*--no-open*
	Print the address rather than open a browser on it.

*--attached*
	Also stop once standard input closes.

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0*
	Stopped by a signal or by the end of standard input, or help was written.

*1*
	The web interface of hmz is not installed, which is said on standard error
	before anything else is asked; this machine's epics are held by a daemon of
	an older, incompatible hmz; the daemon cannot be reached; or no port can be
	listened on.

*2*
	Usage error.

# ENVIRONMENT

*DISPLAY*, *WAYLAND_DISPLAY*
	Whether a browser is opened off a Mac.

# FILES

_STATE_/web-port
	The port the last *hmz web* listened on.

_MDIR_/web-_PORT_.html
	The page a browser is opened on, while serving.

# EXAMPLES

Serve on port 8080 behind a proxy at *https://hmz.example.com*, without opening
a browser:

```
hmz web --port 8080 --origin https://hmz.example.com --no-open
```
