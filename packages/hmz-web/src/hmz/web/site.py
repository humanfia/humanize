"""The web interface's server: the page's files, `/here`, and the bridges `/rpc` and `/dial`.

It listens on this machine's loopback alone -- IPv4's and, where there is one, IPv6's, on one
port -- and admits only a browser that came in through the address `hmz web` printed: that
address carries a key, which the browser is handed back as a cookie, and `/here`, `/rpc` and
`/dial` are refused without it. A loopback port is open to every account on a machine, where the
daemon's socket is not; the key is what keeps the daemon this account's. The `Host` a request
names is not checked, so a port forwarded or proxied on to it from this machine, under any name,
is answered: what is asked is that the connection came from this machine, and the key. A page
from anywhere else cannot open a bridge either: the browser says where a request came from, and
only this server's own page is admitted -- `Sec-Fetch-Site: same-origin`, or, of a browser that
sends none, an `Origin` over `http` or `https` whose host and port are the `Host` asked, a
port left out being its scheme's own. So a reverse proxy on this
machine that serves the page over `https` and hands on the `Host` it was asked is answered as
the page itself is. One that rewrites `Host` is not, there being nothing in such a request
that says the page was this server's -- a header a proxy adds is one anything on this machine
can add -- unless `hmz web` was told the one origin its page is served at (`--origin`), which
an `Origin` is then admitted for being.

The page's own files are served to anybody on this machine; everything else the page does, it
does over JSON-RPC to a daemon (`hmz.web.bridge`).
"""

from __future__ import annotations

import base64
import contextlib
import errno
import functools
import hashlib
import ipaddress
import json
import secrets
import socket
import socketserver
import string
import sys
import threading
import traceback
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, cast

from .bridge import Dials

if TYPE_CHECKING:
    from collections.abc import Sequence

    from ._internal.rpc import Peer

__all__ = ["Site", "static"]


def static() -> Path:
    """The directory the page's files are in: `index.html`, its modules, `i18n/`, `vendor/`, ..."""
    return Path(__file__).resolve().parent / "static"


#: How many ports any would do for are tried before one free on both loopbacks is given up on.
_PORTS = 8

#: What binding IPv6's loopback fails with on a machine that has none.
_NO_IPV6 = frozenset({errno.EADDRNOTAVAIL, errno.EAFNOSUPPORT})

#: What each kind of file the page is made of is served as.
_KINDS = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".webp": "image/webp",
    ".json": "application/json",
}

#: What a page of the interface may load and run: its own files and nothing else, but that the
#: editor and the terminal in static/vendor may style what they draw from their own scripts, and
#: that it may frame its own `faces/frame.html`.
_POLICY = (
    "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
    "script-src 'self'; connect-src 'self'; frame-src 'self'; "
    "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)

#: The document a question's face runs in, inside a sandboxed frame of the page.
_FACE = "faces/frame.html"

#: What a face may load and run: its own inline code and styles, the page's files, and pictures
#: and fonts it carries itself; nothing it can reach anything with. Only the page may frame it.
_FACE_POLICY = (
    "default-src 'none'; script-src 'unsafe-inline' 'self'; "
    "style-src 'unsafe-inline' 'self'; img-src data: blob:; font-src data:; "
    "connect-src 'none'; frame-ancestors 'self'"
)

#: The files a face may import as modules from its opaque origin, which asks for them across
#: origins as `Origin: null`: libraries anybody on this machine is served anyway. No other
#: origin is let read them. `hmz-sdk/`, which speaks to daemons, is none.
_SHARED = ("vendor/",)

#: What each part of the name of a file the page is made of is spelled with: words, never a dot,
#: so that no part is `..` and nothing hidden is named.
_SPELLED = frozenset(string.ascii_letters + string.digits + "_-")

#: What a file's kind is spelled with, after its one dot.
_KIND = frozenset(string.ascii_lowercase + string.digits)

#: The longest name a file the page is made of is asked for under.
_LONGEST = 200

#: What only an admitted browser is answered: everything but the page's own files.
_ADMITTED = frozenset({"/here", "/rpc", "/dial"})

#: Path prefix for authenticated artifact download/preview streaming.
_ARTIFACTS_PREFIX = "/artifacts/"

#: Lowercase hex characters allowed in an artifact SHA-256 digest.
_HEX = frozenset("0123456789abcdef")

#: Length of a hex SHA-256 digest.
_DIGEST_LEN = 64

#: Largest artifact streamed over HTTP (matches daemon MAX_BYTES, 64 MiB).
_MAX_ARTIFACT_BYTES = 64 * 1024 * 1024

#: Chunk size for bounded streaming from the daemon via `files.read` (256 KiB).
_ARTIFACT_CHUNK = 1 << 18

#: Strict allowlist of media types safe to render inline with `nosniff` + sandbox CSP.
_INLINE_SAFE = frozenset(
    {
        "image/png",
        "image/jpeg",
        "image/webp",
        "image/gif",
        "text/plain; charset=utf-8",
    }
)

#: Restrictive CSP on artifact responses so active content can never execute.
_ARTIFACT_POLICY = "default-src 'none'; sandbox"


#: Printable ASCII boundaries for safe `Content-Disposition` filename sanitization.
_ASCII_MIN = 0x20
_ASCII_MAX = 0x7E
_ASCII_DEL = 0x7F


def _content_disposition(name: str, *, inline: bool) -> str:
    """Builds a safe RFC 6266 / RFC 5987 Content-Disposition header value."""
    tail = name.rsplit("/", 1)[-1]
    cleaned = "".join(
        ch for ch in tail if ord(ch) >= _ASCII_MIN and ord(ch) != _ASCII_DEL
    ).strip()
    if not cleaned or cleaned in {".", ".."}:
        cleaned = "artifact"
    ascii_safe = "".join(
        ch
        if (_ASCII_MIN <= ord(ch) <= _ASCII_MAX and ch not in {'"', "\\", ";"})
        else "_"
        for ch in cleaned
    )
    encoded = urllib.parse.quote(cleaned, safe="")
    kind = "inline" if inline else "attachment"
    return f"{kind}; filename=\"{ascii_safe}\"; filename*=UTF-8''{encoded}"


#: The port each scheme a page is served over goes to where an address names none.
_DEFAULTS = {"http": 80, "https": 443}

#: Characters allowed in an RFC 1123 hostname label.
_HOST_CHARS = frozenset(string.ascii_lowercase + string.digits + "-")

#: Bounds for ports and RFC 1123 hostnames in `Host` / `--allow-host`.
_MAX_PORT = 65535
_MAX_HOST_LEN = 253
_MAX_LABEL_LEN = 63


def _is_loopback_ip(said: str) -> bool:
    """Whether an IP literal is a loopback address, including IPv4-mapped IPv6 loopback."""
    addr = ipaddress.ip_address(said)
    if addr.is_loopback:
        return True
    return (
        isinstance(addr, ipaddress.IPv6Address)
        and addr.ipv4_mapped is not None
        and addr.ipv4_mapped.is_loopback
    )


def _parse_host(said: str) -> tuple[str, int, bool] | None:
    """A `--host` listen address as `(canonical, address_family, is_loopback)`, or None.

    Accepts IPv4 literals, IPv6 literals, or `localhost`.
    """
    if not said or any(ch.isspace() for ch in said):
        return None
    if said.lower() == "localhost":
        return "localhost", socket.AF_INET, True
    try:
        addr = ipaddress.ip_address(said)
    except ValueError:
        return None
    family = (
        socket.AF_INET6 if isinstance(addr, ipaddress.IPv6Address) else socket.AF_INET
    )
    loopback = addr.is_loopback or (
        isinstance(addr, ipaddress.IPv6Address)
        and addr.ipv4_mapped is not None
        and addr.ipv4_mapped.is_loopback
    )
    return str(addr), family, loopback


def _allow_host(said: str) -> tuple[str, int | None] | None:
    """A `Host` header or `--allow-host` entry as `(host, port)`, or None if malformed.

    Accepts `<host>`, `<host>:<port>`, `[<ipv6>]`, or `[<ipv6>]:<port>`.
    """
    if (
        not said
        or any(ch.isspace() for ch in said)
        or "://" in said
        or "/" in said
        or "?" in said
        or "#" in said
        or "@" in said
        or said.endswith(":")
    ):
        return None
    try:
        split = urllib.parse.urlsplit(f"http://{said}")
        port = split.port
    except ValueError:
        return None
    if (
        not split.hostname
        or split.username is not None
        or split.password is not None
        or split.path
        or split.query
        or split.fragment
        or (port is not None and not (1 <= port <= _MAX_PORT))
    ):
        return None
    if said.startswith("["):
        try:
            addr = ipaddress.IPv6Address(split.hostname)
        except ValueError:
            return None
        return str(addr), port
    if ":" in split.hostname:
        return None
    try:
        return str(ipaddress.IPv4Address(split.hostname)), port
    except ValueError:
        pass
    host = split.hostname.lower()
    if len(host) > _MAX_HOST_LEN or host.startswith(".") or host.endswith("."):
        return None
    labels = host.split(".")
    if any(
        not (1 <= len(label) <= _MAX_LABEL_LEN)
        or label.startswith("-")
        or label.endswith("-")
        or not set(label) <= _HOST_CHARS
        for label in labels
    ):
        return None
    return host, port


def _origin(said: str) -> tuple[str, str, int] | None:
    """An origin as its scheme, host and port, or None for what is not one over HTTP.

    Args:
      said: `<scheme>://<host>[:<port>]`, as a browser writes `Origin`.

    Returns:
      The three, the scheme and host in lower case and a port left out as the scheme's own;
      None for any other scheme, for no host, and for anything written after the port.
    """
    try:
        split = urllib.parse.urlsplit(said)
        port = split.port
    except ValueError:
        return None
    if (
        split.scheme not in _DEFAULTS
        or not split.hostname
        or split.username is not None
        or split.path
        or split.query
        or split.fragment
    ):
        return None
    hostname = split.hostname
    if ":" in hostname:
        with contextlib.suppress(ValueError):
            hostname = str(ipaddress.IPv6Address(hostname))
    return split.scheme, hostname, port or _DEFAULTS[split.scheme]


class _Refusal(Exception):  # noqa: N818 -- what the browser is told, not what went wrong here
    """A request refused, with its status and the sentence it is refused with."""

    def __init__(self, sentence: str, status: int) -> None:
        super().__init__(sentence)
        self.status = status


class _Bound(ThreadingHTTPServer):
    """A server bound without asking the network what its loopback is called.

    `HTTPServer.server_bind` looks the address up by reverse DNS, for a name this interface
    never uses -- a lookup that can hang for half a minute where the resolver is slow.
    """

    def server_bind(self) -> None:
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name = str(host)
        self.server_port = int(port)


class Site(_Bound):
    """The server.

    By default listens on IPv4's loopback itself and on IPv6's beside it, on the same port,
    so that a browser reaching `localhost` by either is answered; a machine with no IPv6 is
    answered on IPv4's alone. When `host` is given, binds that address instead; a non-loopback
    `host` relaxes loopback-only client IP enforcement.

    Args:
      port: The port to listen on, or 0 for any free one.
      origin: The origin the page is served at by a proxy that rewrites `Host`, as
        `<scheme>://<host>[:<port>]` over `http` or `https`, or "" for none.
      host: The IP address (or `localhost`) to listen on, or "" for dual-stack loopback.
      allow_hosts: Allowed `Host` header values, each `<host>[:<port>]` or `[<ipv6>][:<port>]`.

    Raises:
      OSError: If the port cannot be listened on.
      ValueError: If `origin`, `host`, or any entry in `allow_hosts` is invalid.
    """

    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        port: int,
        origin: str = "",
        *,
        host: str = "",
        allow_hosts: Sequence[str] = (),
    ) -> None:
        #: The one origin beside its own a request is admitted from.
        self.origin = _origin(origin) if origin else None
        if origin and self.origin is None:
            raise ValueError(f"{origin!r} is not an origin: https://<host>[:<port>]")
        parsed_hosts: list[tuple[str, int | None]] = []
        for entry in allow_hosts:
            parsed = _allow_host(entry)
            if parsed is None:
                raise ValueError(
                    f"{entry!r} is not a host: <host>[:<port>] or [<ipv6>][:<port>]"
                )
            parsed_hosts.append(parsed)
        #: Allowed `Host` header entries; empty means `Host` is not restricted.
        self.allow_hosts: tuple[tuple[str, int | None], ...] = tuple(parsed_hosts)
        self._beside: _Beside | None = None
        #: Every `/dial` open, closed as the server closes.
        self.dials = Dials()
        if not host or host.lower() == "localhost":
            self.bind_host = ""
            self.loopback_only = True
            for left in reversed(range(_PORTS)):
                super().__init__(("127.0.0.1", port), _Handler)
                try:
                    self._beside = _beside(self)
                    break
                except OSError:
                    self.server_close()
                    # A port any would do for, free on one loopback and taken on the other: the
                    # next one picked may be free on both.
                    if port or not left:
                        raise
        else:
            parsed_bind = _parse_host(host)
            if parsed_bind is None:
                raise ValueError(
                    f"{host!r} is not a listen address: an IP address or localhost"
                )
            bind_addr, family, is_loopback = parsed_bind
            self.address_family = family
            self.bind_host = bind_addr
            self.loopback_only = is_loopback
            super().__init__((bind_addr, port), _Handler)
        #: The directory the server started in, which `/here` answers.
        self.here = Path.cwd()
        self._key = secrets.token_urlsafe(32)

    @property
    def site(self) -> Site:
        """Itself: what a connection to either loopback is answered from."""
        return self

    @property
    def port(self) -> int:
        """The port it listens on."""
        return int(self.server_address[1])

    @property
    def address(self) -> str:
        """Where a browser reaches it, with the key that lets the browser in."""
        host = self.bind_host or "127.0.0.1"
        shown = f"[{host}]" if ":" in host else host
        return f"http://{shown}:{self.port}/?key={self._key}"

    @property
    def cookie(self) -> str:
        """The cookie a browser that came in through `address` carries: one per port."""
        return f"hmz-{self.port}"

    def lets_in(self, key: str) -> bool:
        """Whether a key is the one `address` carries."""
        return secrets.compare_digest(key.encode(), self._key.encode())

    def allows_host(self, header: str) -> bool:
        """Whether an incoming `Host` header is admitted by `allow_hosts`."""
        if not self.allow_hosts:
            return True
        parsed = _allow_host(header)
        if parsed is None:
            return False
        req_host, req_port = parsed
        return any(
            allowed_host == req_host
            and (allowed_port is None or allowed_port == req_port)
            for allowed_host, allowed_port in self.allow_hosts
        )

    def allows_origin_host(self, host: str, port: int) -> bool:
        """Whether an `Origin`'s host and port match an entry of `allow_hosts`."""
        if not self.allow_hosts:
            return False
        norm_host = host.lower()
        return any(
            allowed_host == norm_host and (allowed_port is None or allowed_port == port)
            for allowed_host, allowed_port in self.allow_hosts
        )

    def serve_forever(self, poll_interval: float = 0.5) -> None:
        """Answers both loopbacks until `shutdown`: IPv6's on a thread of its own.

        However IPv4's ends -- `shutdown`, or an interrupt raised through it -- IPv6's is ended
        with it, before anything closes the socket that thread waits on.
        """
        if self._beside is None:
            super().serve_forever(poll_interval)
            return
        threading.Thread(
            target=self._beside.serve_forever,
            args=(poll_interval,),
            daemon=True,
            name="hmz-web-ipv6",
        ).start()
        try:
            super().serve_forever(poll_interval)
        finally:
            self._beside.shutdown()

    def shutdown(self) -> None:
        """Stops answering both loopbacks, and waits until IPv4's has stopped.

        IPv6's is told on a thread of its own as IPv4's is, rather than once IPv4's has ended:
        each notices only as its poll comes round, and one after the other would take two.
        With no thread to be had, it is told once IPv4's has ended, by `serve_forever`.
        """
        if self._beside is not None:
            with contextlib.suppress(RuntimeError):
                threading.Thread(
                    target=self._beside.shutdown, daemon=True, name="hmz-web-ipv6-stop"
                ).start()
        super().shutdown()

    def server_close(self) -> None:
        """Stops listening on both loopbacks, and closes every `/dial` open."""
        super().server_close()
        self.dials.close()
        if self._beside is not None:
            self._beside.server_close()


class _Beside(_Bound):
    """IPv6's loopback, answered as the site it stands beside answers IPv4's.

    Args:
      site: The site, listening on IPv4's loopback on the port this one takes too.
    """

    address_family = socket.AF_INET6
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, site: Site) -> None:
        super().__init__(("::1", site.port), _Handler)
        self.site = site


def _beside(site: Site) -> _Beside | None:
    """IPv6's loopback on the port the site took on IPv4's, or None on a machine without one.

    Raises:
      OSError: If the port is taken there.
    """
    if not socket.has_ipv6:
        return None
    try:
        return _Beside(site)
    except OSError as why:
        if why.errno in _NO_IPV6:
            return None
        raise


class _Handler(BaseHTTPRequestHandler):
    """One connection from a browser."""

    protocol_version = "HTTP/1.1"
    #: How long a connection may say nothing before it is let go; a
    #: WebSocket is let be quiet for as long as it likes once it is open.
    timeout = 60
    #: What every answer says about itself, whatever it is.
    HEADERS: ClassVar[dict[str, str]] = {
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
        "X-Frame-Options": "DENY",
    }

    @property
    def site(self) -> Site:
        """The site this connection came to, on either loopback."""
        return cast("Site | _Beside", self.server).site

    def __getattr__(self, name: str) -> Any:
        """What answers a method, whichever a request names: all are checked alike."""
        if name.startswith("do_"):
            return functools.partial(self._answers, name.removeprefix("do_"))
        raise AttributeError(name)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        """Says nothing of a request that went as it should: failures say themselves."""

    def _answers(self, method: str) -> None:
        url = urllib.parse.urlsplit(self.path)
        try:
            query = urllib.parse.parse_qsl(url.query, keep_blank_values=True)
            self._routes(method, url.path, dict(query))
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except _Refusal as why:
            self._refuses(str(why), why.status)
        except Exception as why:  # noqa: BLE001 -- said in one sentence, its traceback logged
            traceback.print_exc(file=sys.stderr)
            self._refuses(f"Something went wrong here: {why}", 500)

    def _refuses(self, sentence: str, status: int) -> None:
        """A refusal.

        What the request sent is not read as the next.
        """
        self.close_connection = True
        self._json({"error": sentence}, status)

    def _routes(self, method: str, path: str, query: dict[str, str]) -> None:
        """Answers one request, checking it in order."""
        if self.site.loopback_only and not _is_loopback_ip(str(self.client_address[0])):
            raise _Refusal(
                "Open the address hmz web printed, on the machine it runs on.", 403
            )
        if not self.site.allows_host(self.headers.get("Host", "")):
            raise _Refusal("This Host header is not allowed by hmz web.", 403)
        if method == "GET" and path == "/" and "key" in query:
            self._signs_in(query["key"])
            return
        is_artifact = path.startswith(_ARTIFACTS_PREFIX)
        if path in _ADMITTED or is_artifact:
            self._admits()
        if method != "GET":
            raise _Refusal("Only the page's own files are here.", 405)
        if is_artifact:
            self._artifact(path, query)
        elif path not in _ADMITTED:
            self._file(path)
        elif path == "/here":
            self._sends(
                json.dumps({"here": str(self.site.here)}).encode(),
                "application/json; charset=utf-8",
                cache="no-store",
            )
        else:
            self._bridges(path, query)

    def _admits(self) -> None:
        """Refuses a browser not let in, or a request not made by this server's own page."""
        if not self._signed_in():
            raise _Refusal(
                "Open the address hmz web printed to let this browser in.", 401
            )
        if not self._from_its_page():
            raise _Refusal("Use this server's own page to make this request.", 403)

    def _signed_in(self) -> bool:
        """Whether the browser carries the key the address handed it.

        Read off the header by name rather than through `http.cookies`, which refuses a whole
        header for one cookie of another site's it cannot parse: cookies are shared by every
        port of a host.
        """
        for one in self.headers.get("Cookie", "").split(";"):
            name, _, value = one.strip().partition("=")
            if name == self.site.cookie and self.site.lets_in(value):
                return True
        return False

    def _from_its_page(self) -> bool:
        """Whether the browser says this server's own page made a request.

        A browser that says where a request came from is taken at its word; one that does not
        is asked only that an `Origin` it names is the `Host` it asked, over `http` or
        `https`, or is the origin this server was told its page is served at.
        """
        fetched = self.headers.get("Sec-Fetch-Site")
        if fetched is not None:
            return fetched == "same-origin"
        origin = self.headers.get("Origin")
        if origin is None:
            return True
        said = _origin(origin)
        if said is None:
            return False
        # The `Host` read as the `Origin`'s scheme would have it, so that a port either
        # leaves out is the one that scheme goes to.
        return said in (
            self.site.origin,
            _origin(f"{said[0]}://{self.headers.get('Host', '')}"),
        ) or self.site.allows_origin_host(said[1], said[2])

    def _signs_in(self, key: str) -> None:
        """Hands a browser that came in with the key a cookie carrying it, and the page."""
        if not self.site.lets_in(key):
            raise _Refusal(
                "That key is not this server's: open the address hmz web printed.", 403
            )
        self.send_response(HTTPStatus.SEE_OTHER)
        self.send_header("Location", "/")
        self.send_header(
            "Set-Cookie",
            f"{self.site.cookie}={key}; HttpOnly; SameSite=Strict; Path=/",
        )
        self._ends(0)

    def _bridges(self, path: str, query: dict[str, str]) -> None:
        """`/rpc` or `/dial`, as a WebSocket."""
        if self.headers.get("Upgrade", "").lower() != "websocket":
            raise _Refusal("Open this as a WebSocket.", 400)
        from .bridge import WebSocket, dials, rpc

        opened = WebSocket.accepted(self)
        if opened is None:
            raise _Refusal("Open this as a WebSocket.", 400)
        self.close_connection = True
        if path == "/rpc":
            rpc(opened)
        else:
            dials(opened, query.get("route", ""), self.site.dials)

    def _artifact(self, path: str, query: dict[str, str]) -> None:
        """`/artifacts/<epic>/<digest>`: authenticated, verified, bounded artifact streaming."""
        rest = path.removeprefix(_ARTIFACTS_PREFIX)
        epic_raw, sep, digest = rest.partition("/")
        if not sep or "/" in digest or not epic_raw:
            raise _Refusal("That is not an artifact address.", 400)
        epic = urllib.parse.unquote(epic_raw)
        if not epic or "/" in epic or "\\" in epic or epic in {".", ".."}:
            raise _Refusal("That is not an artifact address.", 400)
        if len(digest) != _DIGEST_LEN or any(ch not in _HEX for ch in digest):
            raise _Refusal("That is not an artifact digest.", 400)

        from hmz.web._internal.reach import dial, local
        from hmz.web._internal.rpc import Code, Peer, RpcError, hello

        try:
            pipe = dial("unix:", start=local.start)
        except (OSError, ValueError) as why:
            raise _Refusal(f"The daemon cannot be reached: {why}", 503) from why

        peer = Peer(pipe)
        handle: str | None = None
        try:
            hello(peer, "hmz-web", "web", timeout=10)
            try:
                meta = peer.call(
                    "runs.artifact", {"name": epic, "digest": digest}, timeout=30
                )
            except RpcError as why:
                status_map = {
                    int(Code.REFUSED): 400,
                    int(Code.NOT_FOUND): 404,
                    int(Code.CONFLICT): 409,
                }
                raise _Refusal(why.message, status_map.get(why.code, 502)) from why
            handle = str(meta["handle"])
            size = int(meta["size"])
            if not 0 <= size <= _MAX_ARTIFACT_BYTES:
                raise _Refusal("That artifact is larger than this server streams.", 413)
            names = [str(one) for one in meta.get("names") or ()]
            requested_name = query.get("filename", "")
            shown = (
                requested_name
                if requested_name and requested_name in names
                else str(meta.get("name") or digest)
            )
            media_type = str(meta.get("type") or "application/octet-stream")
            if media_type not in _INLINE_SAFE:
                media_type = "application/octet-stream"
            force_download = query.get("download", "").lower() in {"1", "true", "yes"}
            inline = (not force_download) and (media_type in _INLINE_SAFE)

            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", media_type)
            self.send_header(
                "Content-Disposition", _content_disposition(shown, inline=inline)
            )
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", _ARTIFACT_POLICY)
            self._ends(size)
            try:
                self._streams(peer, handle, size)
            except (BrokenPipeError, ConnectionResetError):
                raise
            except Exception:  # noqa: BLE001 -- its traceback logged, for want of an answer
                # The 200 is on its way: a refusal now would be read as the artifact's bytes.
                # Ended short of its length, the browser sees that the download failed.
                traceback.print_exc(file=sys.stderr)
                self.close_connection = True
        finally:
            if handle is not None:
                with contextlib.suppress(Exception):
                    peer.call("files.close", {"handle": handle}, timeout=5)
            with contextlib.suppress(Exception):
                peer.close()

    def _streams(self, peer: Peer, handle: str, size: int) -> None:
        """Sends the bytes of what was opened as `handle`, whose headers are sent already."""
        offset = 0
        while offset < size:
            length = min(_ARTIFACT_CHUNK, size - offset)
            part = peer.call(
                "files.read",
                {"handle": handle, "offset": offset, "length": length},
                timeout=30,
            )
            chunk = base64.b64decode(str(part.get("data", "")), validate=True)
            if not chunk or offset + len(chunk) > size:
                break
            self.wfile.write(chunk)
            offset += len(chunk)
            if part.get("eof"):
                break
        if offset != size:
            self.close_connection = True

    def _file(self, path: str) -> None:
        """One of the files the page is made of."""
        name = "index.html" if path == "/" else path.lstrip("/")
        if not _is_file(name):
            raise _Refusal("There is nothing here by that name.", 404)
        held = static().joinpath(*name.split("/"))
        kind = _KINDS.get(f".{name.rpartition('.')[2]}")
        if kind is None or not held.is_file():
            raise _Refusal("There is nothing here by that name.", 404)
        policy = None
        if name == _FACE:
            policy = _FACE_POLICY
        elif name.endswith(".html"):
            policy = _POLICY
        self._sends(
            held.read_bytes(),
            kind,
            policy=policy,
            framed=name == _FACE,
            shared=name.startswith(_SHARED),
        )

    def _json(self, answer: Any, status: int) -> None:
        body = json.dumps(answer, ensure_ascii=False, separators=(",", ":"))
        self._sends(body.encode(), "application/json; charset=utf-8", status)

    def _sends(
        self,
        body: bytes,
        kind: str,
        status: int = 200,
        *,
        policy: str | None = None,
        framed: bool = False,
        shared: bool = False,
        cache: str = "no-cache",
    ) -> None:
        """An answer, which a browser that has it already is told it has.

        Args:
          body: What is answered.
          kind: Its media type.
          status: Its status.
          policy: The Content-Security-Policy it is served with, if any.
          framed: Whether the page may frame it (`faces/frame.html`), which no other may be.
          shared: Whether an opaque origin may read it: a face importing one of the page's
            libraries.
          cache: Its Cache-Control.
        """
        tag = f'W/"{hashlib.sha256(body).hexdigest()[:16]}"'
        null = shared and self.headers.get("Origin") == "null"
        if status == HTTPStatus.OK and self.headers.get("If-None-Match") == tag:
            self.send_response(HTTPStatus.NOT_MODIFIED)
            self.send_header("ETag", tag)
            if null:
                self.send_header("Access-Control-Allow-Origin", "null")
            self._ends(0, framed=framed)
            return
        self.send_response(status)
        self.send_header("Content-Type", kind)
        if status == HTTPStatus.OK:
            self.send_header("Cache-Control", cache)
            self.send_header("ETag", tag)
        if policy is not None:
            self.send_header("Content-Security-Policy", policy)
        if null:
            self.send_header("Access-Control-Allow-Origin", "null")
        self._ends(len(body), framed=framed)
        self.wfile.write(body)

    def _ends(self, length: int, *, framed: bool = False) -> None:
        """Ends the headers of an answer `length` bytes long, which only `framed` may be framed."""
        for name, value in self.HEADERS.items():
            if framed and name == "X-Frame-Options":
                value = "SAMEORIGIN"  # noqa: PLW2901 -- the one file the page frames
            self.send_header(name, value)
        self.send_header("Content-Length", str(length))
        self.end_headers()


def _is_file(name: str) -> bool:
    """Whether a name could be one of the page's own files: parts of words, then a kind.

    Read a character at a time rather than matched, so that how long a hostile name takes to
    refuse is how long it is.
    """
    *folders, last = name.split("/")
    stem, dot, kind = last.rpartition(".")
    return (
        len(name) <= _LONGEST
        and bool(dot)
        and bool(kind)
        and set(kind) <= _KIND
        and all(part and set(part) <= _SPELLED for part in (*folders, stem))
    )
