"""The web interface: every daemon the page reaches, drawn in a browser.

    hmz-web

One more client of the daemons, as the terminal interface is: the page `hmz-web` serves is a
client of this machine's daemon and of every other the user adds, over JSON-RPC,
and this process holds no epic itself. What it serves is the page's own files, the
directory it started in (`/here`), the WebSocket `/rpc` carried to this machine's daemon's
socket, and the WebSocket `/dial` carried to another machine's daemon over a carrier a browser
cannot open.
"""

from __future__ import annotations

import contextlib
import html
import os
import secrets
import stat
import sys
import threading
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Sequence
    from pathlib import Path

    from .site import Site

__all__ = [
    "is_allowed_host",
    "is_host",
    "is_loopback_host",
    "is_origin",
    "kept_port",
    "listening",
    "run",
    "serve",
]


def run(
    argv: Sequence[str],
    *,
    prog: str = "hmz-web",
    brings: Callable[[bool], object] | None = None,
) -> int:
    """Runs the command line of `hmz-web`, as :func:`hmz.web.command.run` says.

    Args:
      argv: What followed the name of the program.
      prog: What it was run as.
      brings: What has the program of this machine's controller there before one is started.

    Returns:
      What it ends with.
    """
    from .command import run as runs

    return runs(argv, prog=prog, brings=brings)


#: The page a browser is opened on, which goes on to the address: the key is in a file only
#: this account can read rather than on the command line of the browser, which every account
#: on the machine can.
_FORWARD = (
    '<!doctype html><meta charset="utf-8"><meta name="referrer" content="no-referrer">'
    '<meta http-equiv="refresh" content="0;url={0}"><title>Humanize</title>'
    '<a href="{0}">Open Humanize</a>'
)

#: The ports there are, but 0.
_PORTS = range(1, 65536)


def _port_file() -> Path:
    """`<state>/web-port`, the port the last `hmz-web` of this home listened on."""
    from hmz.sdk.frontend import directories

    return directories().state / "web-port"


def kept_port() -> int:
    """The port the last `hmz-web` of this home listened on, or 0 where none is kept.

    A file that does not hold a port from 1 to 65535 is read as none.
    """
    try:
        said = _port_file().read_text(encoding="ascii")
    except (OSError, UnicodeDecodeError):
        return 0
    if not said.isdigit() or int(said) not in _PORTS:
        return 0
    return int(said)


def is_origin(said: str) -> bool:
    """Whether a text is an origin a page can be served at, as `--origin` takes one.

    Args:
      said: The text.

    Returns:
      True for `<scheme>://<host>[:<port>]` over `http` or `https` with nothing after it.
    """
    from .site import _origin  # pyright: ignore[reportPrivateUsage]

    return _origin(said) is not None


def is_host(said: str) -> bool:
    """Whether a text is a valid `--host` listen address.

    Args:
      said: The text.

    Returns:
      True for an IPv4 literal, an IPv6 literal, or `localhost`.
    """
    from .site import _parse_host  # pyright: ignore[reportPrivateUsage]

    return _parse_host(said) is not None


def is_loopback_host(said: str) -> bool:
    """Whether a listen address is loopback (including empty default and `localhost`).

    Args:
      said: The text.

    Returns:
      True for `""`, `localhost`, or a loopback IP address; False otherwise.
    """
    if not said:
        return True
    from .site import _parse_host  # pyright: ignore[reportPrivateUsage]

    parsed = _parse_host(said)
    return parsed is not None and parsed[2]


def is_allowed_host(said: str) -> bool:
    """Whether a text is a valid `--allow-host` entry.

    Args:
      said: The text.

    Returns:
      True for `<host>[:<port>]` or `[<ipv6>][:<port>]`.
    """
    from .site import _allow_host  # pyright: ignore[reportPrivateUsage]

    return _allow_host(said) is not None


def _exposure_warning(
    *, host: str, origin: str, allow_hosts: Sequence[str]
) -> str | None:
    """A security warning for non-default exposure, or None for default loopback-only serving."""
    reasons: list[str] = []
    if host and not is_loopback_host(host):
        reasons.append(f"--host {host}")
    if allow_hosts:
        reasons.append("--allow-host")
    if origin:
        reasons.append("--origin")
    if not reasons:
        return None
    return (
        f"WARNING: hmz-web is running with non-default exposure ({', '.join(reasons)}).\n"
        "Anyone who can reach this server and obtains the key can act as you on this machine.\n"
        "Securing access (TLS, authentication, firewall, and reverse-proxy rules) is your "
        "responsibility; proceed at your own risk."
    )


def _keeps(port: int) -> None:
    """Writes the port listened on, by atomic replacement, where it has changed."""
    if kept_port() == port:
        return
    at = _port_file()
    beside = at.with_name(f".{at.name}.{secrets.token_hex(8)}.new")
    with contextlib.suppress(OSError):
        at.parent.mkdir(parents=True, exist_ok=True)
        # Made as opening a file makes it, with what the umask leaves of 0666; one already there
        # keeps its permissions.
        try:
            with beside.open("x", encoding="ascii") as written:
                with contextlib.suppress(FileNotFoundError):
                    os.fchmod(written.fileno(), stat.S_IMODE(at.stat().st_mode))
                written.write(str(port))
                written.flush()
                os.fsync(written.fileno())
            beside.replace(at)
        finally:
            beside.unlink(missing_ok=True)


@contextlib.contextmanager
def listening(
    *,
    port: int = 0,
    origin: str = "",
    host: str = "",
    allow_hosts: Sequence[str] = (),
) -> Generator[Site]:
    """The web interface, listening for as long as the block runs.

    This machine's daemon is reached first, started where none runs. Listening is not
    answering: what answers is :meth:`Site.serve_forever`, on whichever thread calls it, until
    :meth:`Site.shutdown`.

    Args:
      port: The port to listen on, or 0 for any free one.
      origin: The origin a proxy that rewrites `Host` serves the page at, or "" for none.
      host: The listen address, or "" for dual-stack loopback.
      allow_hosts: Allowed `Host` header values, or empty for unrestricted.

    Yields:
      The server.

    Raises:
      ConnectionError: If this machine's daemon cannot be reached -- `EADDRINUSE` where it is one
        of an older Humanize.
      OSError: If the port cannot be listened on.
      ValueError: If `origin`, `host`, or any entry in `allow_hosts` is invalid.
    """
    from .site import Site

    _reaches()
    site = Site(port, origin, host=host, allow_hosts=allow_hosts)
    try:
        yield site
    finally:
        site.server_close()


def _reaches() -> None:
    """Reaches this machine's daemon, starting it where none runs.

    Raises:
      ConnectionError: If it cannot be reached, which no port that cannot be listened on is
        said with -- `EADDRINUSE` where it is one of an older Humanize.
    """
    from hmz.sdk import Client

    try:
        Client.local(name="hmz-web", kind="web").close()
    except OSError as why:
        failed = ConnectionError(why.strerror if why.args[1:] else str(why))
        failed.errno = why.errno
        raise failed from why


def serve(
    *,
    stopping: threading.Event,
    port: int | None = None,
    origin: str = "",
    host: str = "",
    allow_hosts: Sequence[str] = (),
    shown: Callable[[str], object] = print,
    opened: Callable[[str], object] | None = None,
) -> None:
    """Serves the web interface until it is told to stop.

    Args:
      stopping: The word to stop: a thread of its own waits on it, takes the page that forwards
        a browser away and shuts the server down, and the server lets go of everything once
        it has. It may be set from any thread, and from a signal's handler that never sets it
        while the thread it interrupted is already setting it: its lock is not reentrant.
        Set before it starts, nothing is started; set before the address is said, the address
        is neither said nor opened.
      port: The port to listen on, 0 for any free one, or None for the one the last `hmz-web`
        of this home listened on -- any free one where that cannot be listened on.
      origin: The origin a proxy that rewrites `Host` serves the page at, as
        `<scheme>://<host>[:<port>]`, or "" for none.
      host: The IP address (or `localhost`) to listen on, or "" for dual-stack loopback.
      allow_hosts: Allowed `Host` header values, or empty for unrestricted.
      shown: What the address is said through, once the server is listening. The address
        carries the key a browser is let in with.
      opened: What opens that address in a browser, or None to leave that to whoever reads it.

    Raises:
      ConnectionError: If this machine's daemon cannot be reached -- `EADDRINUSE` where it is one
        of an older Humanize.
      OSError: If the port cannot be listened on.
      ValueError: If `origin`, `host`, or any entry in `allow_hosts` is invalid.
    """
    from .site import Site

    if stopping.is_set():
        return
    _reaches()
    if port is None:
        try:
            site = Site(kept_port(), origin, host=host, allow_hosts=allow_hosts)
        except OSError:
            # The port kept is taken now: any free one.
            site = Site(0, origin, host=host, allow_hosts=allow_hosts)
    else:
        site = Site(port, origin, host=host, allow_hosts=allow_hosts)
    with contextlib.ExitStack() as made:
        made.callback(site.server_close)
        _keeps(site.port)
        if stopping.is_set():
            # Told to stop while the daemon was reached: nothing to say or open.
            return
        warning = _exposure_warning(host=host, origin=origin, allow_hosts=allow_hosts)
        if warning is not None:
            sys.stderr.write(f"{warning}\n")
            sys.stderr.flush()
        shown(site.address)
        page: Path | None = None
        if opened is not None:
            from hmz.sdk.frontend import machine

            page = machine() / f"web-{site.port}.html"
            # Before it is written: one stopped while writing it leaves none behind either.
            made.callback(page.unlink, missing_ok=True)
            _forwarding(site, page)
            # Off the thread that serves: a browser slow to start is no page slow to load.
            threading.Thread(
                target=opened, args=(page.as_uri(),), daemon=True, name="hmz-web-open"
            ).start()

        def stops() -> None:
            stopping.wait()
            if page is not None:
                # First, as it forwards a browser to nothing now: a stop cut short once this has
                # run leaves no page behind either. Never in the way of the shutdown: the way
                # out removes it again, and says why it could not.
                with contextlib.suppress(OSError):
                    page.unlink(missing_ok=True)
            site.shutdown()

        # Started before serving begins: a shutdown asked before then ends serving as it
        # begins.
        threading.Thread(target=stops, daemon=True, name="hmz-web-stop").start()
        site.serve_forever(poll_interval=0.5)


def _forwarding(site: Site, page: Path) -> None:
    """Writes the page that sends a browser on to the address, where only this account reads.

    Args:
      site: The server, listening.
      page: Where, in this machine's own directory, which is this account's alone.
    """
    page.unlink(missing_ok=True)
    held = os.open(page, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(held, "w", encoding="utf-8") as written:
        written.write(_FORWARD.format(html.escape(site.address)))
