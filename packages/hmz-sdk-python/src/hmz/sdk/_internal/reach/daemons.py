"""The daemons a frontend may switch between: this machine's, and each other one written down.

`Local` is always there and never written down. Every other daemon is kept in Humanize's one
settings file under `daemons`: its name, its routes, in the order they are tried, and the
secret of the daemon's that an untrusted one is opened with, where it has one. An entry 0.2
or 0.3 wrote is read as what it reached is now written -- an ssh host as its `ssh` route, a
`stdio:` route as the route it now is, without the daemon id it pinned and without the routes
there are no longer -- and written so at the next write.

A daemon is reached when it is first asked for, or is told to connect, by racing its routes
(`hmz.reach`, `hmz.p2p`), TLS keyed by its secret on an untrusted one (`hmz.trust`), and
`session.hello` (`hmz.rpc`); and reached again, waiting longer each time, whenever it is lost.
The first route whose daemon answers wins. Over `ssh` the host is
asked first what `hmz` it has, and an `hmz` missing there, or of another version than this
one, is installed at this version with `uv tool install`, uv itself fetched first where the
host has none -- but never in place of one the host's daemon may be running epics under, which
keep running the release they started with. A development build, `0.0.0`, installs nothing:
it uses whatever `hmz` is there.
"""

from __future__ import annotations

import contextlib
import queue
import re
import subprocess
import threading
import time
from typing import TYPE_CHECKING, Any, ClassVar, Literal, Self, cast

from hmz.sdk._internal.model import Refused

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Iterator, Mapping, Sequence
    from types import TracebackType

    from hmz.sdk._internal.reach import Route
    from hmz.sdk._internal.rpc import Call, Kind, Pipe
    from hmz.sdk.client import Remotes as Reaching

__all__ = [
    "ASKING",
    "CARRIED",
    "CONNECTING",
    "FAILED",
    "IDLE",
    "INSTALLING",
    "LOCAL",
    "UP",
    "Client",
    "Daemons",
    "Dialing",
    "Remotes",
    "Unreached",
    "carried",
    "said",
    "secret",
    "secured",
]

#: The daemon of this machine, which is always there and never written down.
LOCAL = "local"

#: The key of the settings file the daemons are kept under.
_KEY = "daemons"

#: What a daemon's name is spelled with: never starting with a dot, so never `.` or `..`.
_NAMED = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")

#: What an entry holds beside its name: its routes, and the secret it is reached with, if any.
_FIELDS = frozenset({"routes", "secret"})

#: What an entry 0.3 wrote holds beside its name: the daemon id it pinned, and its routes.
_PINNED = frozenset({"id", "routes"})

#: The route texts 0.3 wrote that are written otherwise now, by what each began with.
_RENAMED = (("stdio:ssh://", "ssh://"), ("stdio:wsl", "wsl"), ("stdio:local", "unix:"))

#: The kinds of route 0.3 wrote that there are no longer, by what each began with.
_GONE = ("ws:", "wss:", "easytier:", "relay:", "webrtc:")

#: What an entry 0.2 or 0.3 wrote holds beside its name.
_EARLIER = frozenset(
    {
        "host",
        "user",
        "port",
        "identity_file",
        "proxy_jump",
        "options",
        "alias",
        "config",
    }
)

#: The settings a batch apply carries from one daemon to others, by the page each is set on:
#: never the accounts, which only a secret sets.
CARRIED = ("general", "nous", "runtimes", "backup")


def carried(
    pages: Sequence[str],
    *,
    settings: Mapping[str, Any],
    nous: Mapping[str, Any],
    runtimes: Mapping[str, Any],
) -> list[tuple[str, dict[str, Any]]]:
    """The RPC calls that write one daemon's settings to another, of the pages asked for.

    Made of what the daemon carried from answers -- `settings.get`, `nous.list` and
    `runtimes.list` -- so that a frontend builds them as a client of it. A backup target's URL
    goes as `settings.get` shows it, with nothing signed into it, so that a target that signs
    in is refused there rather than its secret carried.

    Args:
      pages: Which of :data:`CARRIED`.
      settings: What `settings.get` answered there.
      nous: What `nous.list` answered there.
      runtimes: What `runtimes.list` answered there.

    Returns:
      Each method and its parameters, in the order they are called.
    """
    sent: list[tuple[str, dict[str, Any]]] = []
    if "general" in pages:
        general: dict[str, Any] = {"details": settings["details"]}
        if settings.get("reports") is not None:
            general["reports"] = settings["reports"]
        sent.append(("settings.set", general))
    if "nous" in pages:
        sent += [
            (
                "nous.set",
                {
                    "name": one["name"],
                    "tries": one["tries"],
                    "policy": one["policy"],
                    "timeout": one["timeout"],
                    "graph": one["graph"],
                    "then": one["then"],
                },
            )
            # Each nous after every virtual one its graphs name, so that each write names
            # only nous the daemon already has.
            for one in _named_first(nous["nous"])
        ]
    if "runtimes" in pages:
        sent.extend(
            (
                "runtimes.set",
                {
                    "driver": one["driver"],
                    "name": one["name"],
                    "config": dict(one.get("config") or {}),
                    "workdir": one.get("workdir") or "",
                    "fallback": list(one.get("fallback") or ()),
                    "replace": True,
                },
            )
            for one in (
                runtimes["machines"] if "machines" in runtimes else runtimes["runtimes"]
            )
            # One a daemon of an earlier release answered, its fields beside its name, is
            # none to write over another's: its config would be sent as nothing.
            if isinstance(one.get("config"), dict)
        )
    if "backup" in pages:
        backup = settings["backup"]
        sent.append(
            (
                "settings.set",
                {
                    "backup": {
                        "targets": [dict(one) for one in backup["targets"]],
                        "defaults": list(backup["defaults"]),
                    }
                },
            )
        )
    return sent


def _named_first(every: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """Every nous, each after the virtual nous its graph and its `then` name."""
    held = {one["name"]: one for one in every}
    done: list[Mapping[str, Any]] = []
    seen: set[str] = set()

    def names(graph: Mapping[str, Any] | None) -> list[str]:
        nodes = graph["nodes"] if graph is not None else ()
        return [
            name
            for node in nodes
            for name in (node["use"], *(one["nous"] for one in node["among"]))
        ]

    def visit(one: Mapping[str, Any]) -> None:
        if one["name"] in seen:
            return
        seen.add(one["name"])
        for name in [*names(one["graph"]), *names(one["then"])]:
            if name in held:
                visit(held[name])
        done.append(one)

    for one in every:
        visit(one)
    return done


class Unreached(RuntimeError):  # noqa: N818 -- what it is, as `Refused` is named
    """A daemon that is not up, or that refused what it was asked.

    Attributes:
      seen: How it stands, `{state, detail, version}`, where it is not up; else empty.
      status: The error code it refused with, its hello included, or 503 where it was not
        reached.
    """

    def __init__(
        self, sentence: str, seen: dict[str, str] | None = None, status: int = 503
    ) -> None:
        super().__init__(sentence)
        self.seen = seen or {}
        self.status = status


def _checked(name: str, fields: Mapping[str, Any]) -> dict[str, Any]:
    """One daemon as it is written down: its name, its routes, and its secret, if any.

    Args:
      name: What it is called.
      fields: `routes`, and `secret` where it has one.

    Returns:
      It, as it is written.

    Raises:
      ValueError: If it cannot be one.
    """
    from hmz.sdk._internal.reach import Route

    if not _NAMED.fullmatch(name) or name.lower() == LOCAL:
        raise ValueError(
            f"A daemon cannot be called {name!r}: say a letter or digit, then letters, "
            f"digits, dots, dashes and underscores, and not {LOCAL}."
        )
    if extra := sorted(set(fields) - _FIELDS):
        raise ValueError(f"A daemon takes no {', '.join(extra)}.")
    secret: object = fields.get("secret", "")
    if not isinstance(secret, str):
        # A ValueError, as every other field written wrong is.
        raise ValueError("Say secret as the secret the daemon gave.")  # noqa: TRY004
    if secret:
        from hmz.sdk._internal.trust.secrets import Secret

        Secret.read(secret)
    routes: object = fields.get("routes")
    if (
        not isinstance(routes, list)
        or not routes
        or not all(isinstance(one, str) for one in cast("list[object]", routes))
    ):
        raise ValueError("Say routes as a list of at least one route.")
    said = cast("list[str]", routes)
    for one in said:
        Route.parse(one)
    return {"name": name, "routes": list(said)} | ({"secret": secret} if secret else {})


def _migrated(name: str, fields: Mapping[str, Any]) -> dict[str, Any]:
    """An entry 0.2 or 0.3 wrote, as the entry its ssh host reached.

    Raises:
      ValueError: If it reached nothing.
    """
    from hmz.sdk._internal.reach import Route

    options: Any = fields.get("options") or []
    pairs = (
        cast("dict[Any, Any]", options).items()
        if isinstance(options, dict)
        else options
    )
    said = [
        (keyword, str(fields.get(field) or ""))
        for keyword, field in (
            ("IdentityFile", "identity_file"),
            ("ProxyJump", "proxy_jump"),
        )
    ]
    try:
        route = Route(
            "ssh",
            host=str(fields.get("alias") or fields.get("host") or ""),
            port=int(fields.get("port") or 0) or None,
            user="" if fields.get("alias") else str(fields.get("user") or ""),
            options=tuple(
                (str(keyword), str(value))
                for keyword, value in [*said, *pairs]
                if value
            ),
        )
    except (TypeError, ValueError) as why:
        raise ValueError(f"{name} names no ssh host.") from why
    return _checked(name, {"routes": [str(route)]})


def _renamed(route: object) -> object:
    """A route as 0.3 wrote it, as it is written now; None for one there is no longer."""
    if not isinstance(route, str):
        return route
    if route.startswith(_GONE):
        return None
    for was, now in _RENAMED:
        if route.startswith(was):
            return now + route.removeprefix(was)
    return route


def _read(held: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Every daemon a reading of the settings file holds, in order, each checked.

    One that cannot be one -- written wrong by hand, or under a name taken before it -- is
    left out, and so is gone the next time the daemons are written.

    Returns:
      The daemons.
    """
    there: object = held.get(_KEY)
    kept: list[dict[str, Any]] = []
    for one in cast("list[object]", there) if isinstance(there, list) else []:
        fields = dict(cast("dict[str, Any]", one)) if isinstance(one, dict) else {}
        name = fields.pop("name", None)
        if not isinstance(name, str) or any(name == each["name"] for each in kept):
            continue
        try:
            if set(fields) <= _EARLIER:
                entry = _migrated(name, fields)
            elif frozenset(fields) == _PINNED:
                routes: object = fields["routes"]
                if isinstance(routes, list):
                    renamed = (_renamed(one) for one in cast("list[object]", routes))
                    routes = [one for one in renamed if one is not None]
                entry = _checked(name, {"routes": routes})
            elif "routes" in fields and set(fields) <= _FIELDS:
                entry = _checked(name, fields)
            else:
                continue
        except ValueError:
            continue
        kept.append(entry)
    return kept


def _changes(change: Callable[[list[dict[str, Any]]], None]) -> None:
    """Makes one change to the daemons written down, and to nothing else in the file.

    An entry 0.2 or 0.3 wrote is written as it is read, and one that reaches nothing now is
    gone.

    Raises:
      OSError: If the file cannot be written.
    """
    from hmz.sdk._internal import settings

    def changing(held: dict[str, Any]) -> None:
        daemons = _read(held)
        change(daemons)
        held[_KEY] = daemons

    settings.changes(changing)


def _named(alias: str) -> str:
    """What a host of the ssh config is called as a daemon: anything no name holds a dash."""
    return re.sub(r"[^A-Za-z0-9._-]", "-", alias).lstrip("._-")


def _offers(alias: str) -> dict[str, Any]:
    """The daemon a host of the ssh config would be: reached by `ssh` resolving its `Host`.

    Raises:
      ValueError: If it cannot be one.
    """
    from hmz.sdk._internal.reach import Route

    return _checked(_named(alias), {"routes": [str(Route("ssh", host=alias))]})


class Daemons:
    """The daemons written down, and reaching them: what every frontend switches between."""

    #: What a batch apply carries to them, as :data:`CARRIED`.
    CARRIED: ClassVar = CARRIED

    def all(self) -> list[dict[str, Any]]:
        """Every daemon written down, `{name, routes, secret?}`, in order."""
        from hmz.sdk._internal import settings

        return _read(settings.read())

    def find(self, name: str) -> dict[str, Any] | None:
        """The daemon written down under a name, or None where there is none."""
        return next((one for one in self.all() if one["name"] == name), None)

    def write(
        self, name: str, fields: dict[str, Any], *, replace: bool = False
    ) -> dict[str, Any]:
        """Writes one daemon down, or over the one of its name where it is to `replace` it.

        Returns:
          It, as it is written.

        Raises:
          ValueError: If it cannot be one.
          FileExistsError: If one is called that already and it is not to be replaced.
          OSError: If the file cannot be written.
        """
        entry = _checked(name, fields)

        def change(daemons: list[dict[str, Any]]) -> None:
            at = next((i for i, one in enumerate(daemons) if one["name"] == name), -1)
            if at < 0:
                daemons.append(entry)
            elif replace:
                daemons[at] = entry
            else:
                raise FileExistsError(f"There is a daemon called {name} already.")

        _changes(change)
        return entry

    def remove(self, name: str) -> None:
        """Forgets how to reach one daemon; what is on its machine stays as it is.

        Raises:
          ValueError: For Local, which is always there.
          LookupError: If none is called that.
          OSError: If the file cannot be written.
        """
        if name.lower() == LOCAL:
            raise ValueError("Local is always there, and cannot be removed.")

        def change(daemons: list[dict[str, Any]]) -> None:
            kept = [one for one in daemons if one["name"] != name]
            if len(kept) == len(daemons):
                raise LookupError(f"There is no daemon called {name}.")
            daemons[:] = kept

        _changes(change)

    def offered(self) -> dict[str, dict[str, Any]]:
        """Each host of the ssh config not written down yet, as the daemon it would be.

        Of two that would be called the same, the first is offered.

        Raises:
          OSError: If the ssh config cannot be read.
        """
        from hmz.sdk._internal.reach import sshconfig

        daemons = self.all()
        names = {one["name"] for one in daemons}
        taken = {route for one in daemons for route in one["routes"]}
        offered: dict[str, dict[str, Any]] = {}
        for alias in sshconfig.aliases():
            try:
                one = _offers(alias)
            except ValueError:
                continue
            if one["name"] not in names and one["routes"][0] not in taken:
                names.add(one["name"])
                offered[alias] = one
        return offered

    def imported(self, wanted: Sequence[str]) -> list[str]:
        """Brings hosts of the ssh config in as daemons, by their Host, skipping any there.

        Returns:
          What each one brought in is called.

        Raises:
          ValueError: For none, or for a host that cannot be one.
          LookupError: For a host the ssh config does not name.
          OSError: If the ssh config cannot be read, or the file written.
        """
        from hmz.sdk._internal.reach import sshconfig

        if not wanted:
            raise ValueError("Say aliases as the hosts to bring in, by their Host.")
        there = sshconfig.aliases()
        if missing := [one for one in wanted if one not in there]:
            raise LookupError(f"Your ssh config has no host {', '.join(missing)}.")
        offers: list[dict[str, Any]] = []
        for alias in dict.fromkeys(wanted):
            try:
                offers.append(_offers(alias))
            except ValueError as why:
                raise ValueError(f"{alias} cannot be a daemon: {why}") from why
        added: list[str] = []

        def change(daemons: list[dict[str, Any]]) -> None:
            names = {one["name"] for one in daemons}
            taken = {route for one in daemons for route in one["routes"]}
            for one in offers:
                if one["name"] not in names and one["routes"][0] not in taken:
                    daemons.append(one)
                    names.add(one["name"])
                    added.append(one["name"])

        _changes(change)
        return added

    def remotes(
        self,
        *,
        install: bool | None = False,
        update: bool = True,
        kind: Literal["sdk", "cli", "tui", "web"] = "sdk",
    ) -> Reaching:
        """Every daemon written down, each reached as it is first asked for, until closed.

        Args:
          install: What is done where no `hmz` is found there: `False` installs nothing,
            `True` installs unasked, and `None` has the daemon `asking` until it is answered.
          update: Whether an `hmz` of another version there is replaced.
          kind: What whoever reaches them is, as each session's `session.hello` says it.
        """
        from hmz.sdk.client import Remotes as Reaching

        return Reaching(install=install, update=update, kind=kind)


#: The release of uv fetched onto a host that has none, through astral's installer for it:
#: the one Humanize Desktop pins.
UV = "0.13.17"

#: What a daemon's state may be.
IDLE, CONNECTING, ASKING, INSTALLING, UP, FAILED = (
    "idle",
    "connecting",
    "asking",
    "installing",
    "up",
    "failed",
)

#: What every command there runs with: where `uv tool` and astral's installer put what they
#: install, which a shell that is not a login one may not have on its `PATH`.
_PATH = 'export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"; '

#: What is asked of a host before anything is started there: the version of its `hmz`,
#: whether that has `hmz connector stdio`, and whether its daemon is running -- by the process
#: `daemon.json` names in `hmz` of `XDG_RUNTIME_DIR`, or in `hmz-<uid>` of any temporary
#: directory one may have been started with, or in `humanize-<uid>` there where 0.3 started it,
#: as Humanize Desktop tells -- `unknown` where that cannot be read.
_PROBE = (
    _PATH
    + r"""
echo "hmz: $(hmz --version 2>/dev/null | sed -n 's/^hmz //p' | tail -n 1)"
echo "connect: $(hmz connector stdio --help >/dev/null 2>&1 && echo yes || echo no)"
daemon=none
u=$(id -u)
set --
case ${XDG_RUNTIME_DIR:-} in /*) set -- "$XDG_RUNTIME_DIR/hmz" ;; esac
for under in "$TMPDIR" "$TEMP" "$TMP" "$(getconf DARWIN_USER_TEMP_DIR 2>/dev/null)" \
    /tmp /var/tmp; do
  [ -n "$under" ] && set -- "$@" "${under%/}/hmz-$u" "${under%/}/humanize-$u"
done
for dir in "$@"; do
  record="$dir/daemon.json"
  [ -e "$record" ] || continue
  if [ ! -r "$record" ]; then daemon=unknown; continue; fi
  pid=$(sed -n 's/.*"pid": *\([0-9][0-9]*\).*/\1/p' "$record" | head -n 1)
  if [ -z "$pid" ]; then daemon=unknown
  elif kill -0 "$pid" 2>/dev/null || ps -p "$pid" >/dev/null 2>&1; then
    daemon=running; break
  fi
done
echo "daemon: $daemon"
"""
)

#: Installs `hmz` as `{wanted}` names it, `hmz==<version>` or the bare `hmz` of the latest
#: release, fetching uv first where there is none; `{then}` is what follows the install.
_INSTALL = _PATH + (
    "export UV_NO_MODIFY_PATH=1; "
    "if ! command -v uv >/dev/null 2>&1; then "
    f"echo 'Getting uv {UV}'; "
    "if command -v curl >/dev/null 2>&1; "
    f"then curl -LsSf https://astral.sh/uv/{UV}/install.sh | sh; "
    f"else wget -qO- https://astral.sh/uv/{UV}/install.sh | sh; fi; "
    "command -v uv >/dev/null 2>&1 || exit 1; fi; "
    "uv tool install --force --python '>=3.13' '{wanted}'{then}"
)

#: What follows every install: the programs that release runs are fetched there, since opening a
#: route has not the time to. Failing to is no failure of the install: a release older than this
#: knows no `--programs`, and the first use of the daemon tries again.
_PROGRAMS = " && { hmz update --programs || :; }"

#: What follows that of a release this build did not pick: one with no `hmz connector stdio` is
#: removed again, and said to be too old.
_CHECKED = (
    " && { hmz connector stdio --help >/dev/null 2>&1 || "
    "{ uv tool uninstall hmz >/dev/null 2>&1; "
    "echo 'The latest release of hmz is too old to be reached: it has no connector command.'; "
    "exit 1; }; }"
)

#: How long, in seconds, `ssh` may take to connect for the probe and the install, which ask
#: nobody anything, since nobody is at a terminal to answer.
_CONNECTING = 20.0

#: How long, in seconds, asking a host what it has may take.
_PROBING = 60.0

#: How long installing `hmz` there may take.
_INSTALLING = 900.0

#: How long whoever asks for a daemon not yet reached waits for it.
_WAITING = 30.0

#: How long one question to a daemon reached may go unanswered.
_ASKING = 120.0

#: How long a process is given to stop before it is killed.
_STOPPING = 3.0

#: What a call on a session that has ended is refused with.
_WENT = "the daemon went away"


class _Failed(Exception):  # noqa: N818 -- the sentence a daemon's state says
    """Reaching a daemon went wrong, as its state says it."""


def _here_version() -> str:
    """This Humanize's version, as PyPI has it: the SDK's own, which may be all there is here."""
    from importlib.metadata import version

    return version("hmz-sdk")


def _entry(name: str) -> dict[str, Any] | None:
    """The daemon written down by that name, or None."""
    if name == LOCAL:  # This machine, whatever is written down.
        return None
    return Daemons().find(name)


def secret(text: str) -> str:
    """A daemon's secret as the user typed it, as it is written down beside the daemon.

    Args:
      text: It, with or without its spaces, `-` and capitals.

    Returns:
      It as it is shown and typed: `abcd-efgh-...`, eight groups of four.

    Raises:
      ValueError: If it is not a secret.
    """
    from hmz.sdk._internal.trust.secrets import Secret

    return Secret.read(text).text


def said(lines: Sequence[str]) -> dict[str, str]:
    """What a host answered the probe with, by what each line says it is."""
    found: dict[str, str] = {}
    for line in lines:
        key, colon, value = line.partition(":")
        if colon and key in ("hmz", "connect", "daemon"):
            found[key] = value.strip()
    return found


def _last(lines: Sequence[str], otherwise: str) -> str:
    """The last line said, or what is said otherwise."""
    return next((line for line in reversed(lines) if line.strip()), otherwise).strip()


#: Where a client's notifications wait for its listener: each `(method, params)`, then None.
type _Inbox = queue.SimpleQueue[tuple[str, dict[str, Any]] | None]


class _Session:
    """One session with a daemon, `session.hello` said, shared by every client of it.

    Attributes:
      peer: Its end of the session.
      said: What `session.hello` answered.
    """

    def __init__(
        self,
        pipe: Pipe,
        route: Route,
        name: str,
        *,
        client: str = "",
        kind: Kind = "sdk",
        until: float | None = None,
        newest: bool = False,
        seconds: float | None = None,
    ) -> None:
        """Opens the session over a carrier secured.

        Args:
          pipe: The carrier, secured where it is untrusted.
          route: The route it was reached by.
          name: What the daemon is called.
          client: What this client is called in `session.hello`; this machine's host name
            where it is `""`.
          kind: What this client is.
          until: When, on the monotonic clock, the 30 seconds its carrier was started with
            end; 30 seconds from now where it is `None`.
          newest: Whether hello asks the daemon to learn the newest release first.
          seconds: How long hello is given to be answered, in place of what `until` leaves it.

        Raises:
          _Failed: If the daemon refused hello or did not answer it by then, or the carrier
            ended first: with what the carrier said as it ended, where it said anything.
        """
        import socket

        from hmz.sdk._internal.reach import OPENING
        from hmz.sdk._internal.rpc import Closed, Peer, RpcError, hello

        self._lock = threading.Lock()
        self._inboxes: list[_Inbox] = []
        self.peer = Peer(pipe, self._serves, name=f"hmz-remote-{name}")
        self.peer.closing(self._ended)
        given = OPENING if seconds is None else seconds
        try:
            left = given if until is None else max(until - time.monotonic(), 0)
            here = client or socket.gethostname().split(".")[0]
            self.said = hello(self.peer, here, kind, timeout=left, newest=newest)
        except RpcError as why:
            self.peer.close()
            raise _Failed(why.message) from why
        except Closed as why:
            # What the carrier said as it ended, which an error of the system's is not.
            said = why.__cause__
            told = str(said) if isinstance(said, OSError) and not said.errno else ""
            raise _Failed(told or f"{route} closed before it said hello.") from why
        except TimeoutError as why:
            self.peer.close()
            raise _Failed(f"{route} did not open within {given:g} seconds.") from why

    def hears(self, inbox: _Inbox) -> None:
        """Puts every notification from here on in `inbox` too, then None once it ends."""
        with self._lock:
            if not self.peer.closed:
                self._inboxes.append(inbox)
                return
        inbox.put(None)

    def forgets(self, inbox: _Inbox) -> None:
        """Puts no more notifications in `inbox`."""
        with self._lock, contextlib.suppress(ValueError):
            self._inboxes.remove(inbox)

    def _serves(self, call: Call) -> None:
        from hmz.sdk._internal.rpc import Code, RpcError

        if call.id is not None:
            call.fail(
                RpcError(Code.METHOD_NOT_FOUND, f"There is no method {call.method}.")
            )
            return
        with self._lock:
            inboxes = list(self._inboxes)
        for inbox in inboxes:
            inbox.put((call.method, call.params))

    def _ended(self) -> None:
        with self._lock:
            inboxes, self._inboxes = self._inboxes, []
        for inbox in inboxes:
            inbox.put(None)

    def close(self) -> None:
        self.peer.close()


class Client:
    """One session of the wire protocol with one daemon.

    What :meth:`Remotes.client` hands out: the one session the `Remotes` holds to that daemon,
    which closing a client leaves open for the others, and closing the `Remotes` closes. One
    made :meth:`over` a pipe of its own holds its session alone, and closing it ends it.
    """

    def __init__(self, session: _Session, *, owned: bool = False) -> None:
        """Holds a session reached. Made by :meth:`Remotes.client` and :meth:`over`.

        Args:
          session: The session.
          owned: Whether closing this ends the session, which is this client's alone.
        """
        self._session = session
        self._owned = owned
        self._lock = threading.Lock()
        self._listening = False
        self._inbox: _Inbox = queue.SimpleQueue()
        self._closed = False

    @classmethod
    def over(
        cls,
        pipe: Pipe,
        *,
        name: str = "",
        kind: Kind = "sdk",
        newest: bool = False,
        seconds: float | None = None,
    ) -> Self:
        """A client of a session of its own, over a trusted pipe to a daemon: hello said.

        Args:
          pipe: The pipe: this machine's daemon's socket, or a socket pair to a private one.
          name: What this client is called, `""` for this machine's host name.
          kind: What it is: `sdk`, `cli`, `tui`.
          newest: Whether hello asks the daemon to learn the newest release first, where it
            never did: what `newer` is to be read for, waiting a few seconds at most.
          seconds: How long the daemon is given to answer hello; 30 where it is `None`.

        Raises:
          ConnectionResetError: If the daemon closed before it said hello: it went as it was
            reached.
          OSError: If the daemon refused hello or did not answer it -- `EADDRINUSE`, saying
            why, where it speaks another protocol.
        """
        import errno

        from hmz.sdk._internal.reach import Route
        from hmz.sdk._internal.rpc import Closed, Code, RpcError

        try:
            session = _Session(
                pipe,
                Route.parse("unix:"),
                "this daemon",
                client=name,
                kind=kind,
                newest=newest,
                seconds=seconds,
            )
        except _Failed as why:
            cause = why.__cause__
            if isinstance(cause, RpcError) and cause.code == Code.PROTOCOL_MISMATCH:
                raise OSError(errno.EADDRINUSE, str(why)) from why
            if isinstance(cause, Closed):
                raise ConnectionResetError(errno.ECONNRESET, str(why)) from why
            raise OSError(str(why)) from why
        return cls(session, owned=True)

    @property
    def version(self) -> str:
        """The daemon's hmz version."""
        return str(self._session.said.get("version", ""))

    @property
    def protocol(self) -> str:
        """The daemon's protocol version."""
        return str(self._session.said.get("protocol", ""))

    @property
    def newer(self) -> str:
        """A release of hmz newer than the daemon's, as the daemon last learned it, or ""."""
        return str(self._session.said.get("newer", ""))

    @property
    def device(self) -> str:
        """The name of the secret this session was let in by, `local` over a trusted carrier."""
        return str(self._session.said.get("device", ""))

    @property
    def daemon(self) -> str:
        """Which daemon this is (its machine, store and directory), as it says; "" for none."""
        return str(self._session.said.get("daemon", ""))

    def call(
        self,
        method: str,
        params: Mapping[str, Any] | None = None,
        *,
        idem: str | None = None,
        seconds: float | None = None,
    ) -> Any:
        """Makes one call, and returns its result.

        Raises:
          Refused: With the error's message, `code` and `data` where the daemon answers one,
            and `code` 503 where the session has ended. Data `{lost: true}` says its answer
            was lost rather than refused -- the session ended under it, or a host it was
            carried to went before it answered -- so that it may have been carried out.
          TimeoutError: If no answer came within `seconds`.
        """
        from hmz.sdk._internal.rpc import Closed, RpcError, Unsent

        if self._closed or self._session.peer.closed:
            # Never sent: nothing of it was carried out.
            raise Refused(_WENT, code=503)
        given = dict(params or {})
        if idem is not None:
            given["idem"] = idem
        try:
            return self._session.peer.call(method, given, timeout=seconds)
        except RpcError as why:
            raise Refused(why.message, code=why.code, data=why.data) from why
        except Unsent as why:
            raise Refused(_WENT, code=503) from why
        except Closed as why:
            raise Refused(_WENT, code=503, data={"lost": True}) from why
        except TimeoutError:
            raise TimeoutError(f"no answer to {method!r} in {seconds}s") from None

    def heard(self, listener: Callable[[str, dict[str, Any]], None]) -> None:
        """Calls `listener(method, params)` with every notification, in order, on a thread.

        Raises:
          RuntimeError: If this client already has one.
        """
        with self._lock:
            if self._listening:
                raise RuntimeError("this client already has a listener")
            self._listening = True
        self._session.hears(self._inbox)

        def pumps() -> None:
            while (one := self._inbox.get()) is not None:
                with contextlib.suppress(Exception):
                    listener(*one)

        threading.Thread(target=pumps, daemon=True, name="hmz-client").start()

    def wait(self, timeout: float | None = None) -> bool:
        """Waits for the session to end, and says whether it has."""
        return self._session.peer.wait(timeout)

    def close(self) -> None:
        """Lets go of the session; every epic goes on."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
        self._session.forgets(self._inbox)
        self._inbox.put(None)
        if self._owned:
            self._session.close()

    def __enter__(self) -> Self:
        """Holds the client for as long as the block runs."""
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        why: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Lets go of it, however the block ended."""
        self.close()


def _secured(
    route: Route,
    secret: str,
    name: str,
    opened: Callable[[Pipe], None],
    start: Callable[[], object] | None = None,
) -> tuple[Pipe, float]:
    """The carrier a route names, inside TLS keyed by the daemon's secret where it is untrusted.

    Args:
      route: It.
      secret: The secret of the daemon's it is opened with, `""` for none.
      name: What the daemon is called, for a refusal.
      opened: Told each carrier as it opens, for closing it however reaching it ends.
      start: What starts the daemon of this machine where `unix:` finds none running.

    Returns:
      It, and when, on the monotonic clock, the 30 seconds it was started with end: what
      `session.hello` over it has left.

    Raises:
      ValueError, OSError: If it cannot be opened or secured, saying why --
        `<route> needs the secret of the daemon it reaches.` for an untrusted one without it.
      TimeoutError: `<route> did not open within 30 seconds.`
    """
    from hmz.sdk._internal.reach import OPENING, dial

    until = time.monotonic() + OPENING
    if route.trusted:
        pipe = dial(route, start=start, timeout=OPENING)
        opened(pipe)
        return pipe, until
    if not secret:
        raise ValueError(f"{route} needs the secret of the daemon it reaches.")
    from hmz.sdk._internal.trust import psk
    from hmz.sdk._internal.trust.secrets import Secret

    key = Secret.read(secret)
    if route.kind == "p2p":
        import json

        from hmz.sdk._internal.reach import connector as connector_bin
        from hmz.sdk._internal.reach.pipes import ProcessPipe

        binary = connector_bin.found()
        if binary is None:
            msg = (
                f"`hmz-connector` binary is not installed; {connector_bin.RELEASE_HINT}"
            )
            raise ValueError(msg)
        proc = subprocess.Popen(
            [str(binary), "stdio", "--route", "p2p"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        assert proc.stdin is not None  # noqa: S101
        proc.stdin.write((json.dumps({"secret": key.text}) + "\n").encode("utf-8"))
        proc.stdin.flush()
        pipe = ProcessPipe(proc, trusted=False)
        opened(pipe)
        with _within(route, pipe, until):
            pipe.opens()
        return pipe, until
    pipe = dial(route, timeout=OPENING)
    opened(pipe)
    # Its 30 seconds include the handshake.
    with _within(route, pipe, until):
        return psk.dial(pipe, key, name), until


@contextlib.contextmanager
def _within(route: Route, pipe: Pipe, until: float) -> Generator[None]:
    """Closes a carrier still opening when its time is over, and says that this is why it failed."""
    late = threading.Event()

    def gives_up() -> None:
        late.set()
        pipe.close()

    timer = threading.Timer(max(until - time.monotonic(), 0), gives_up)
    timer.start()
    try:
        yield
    except Exception as why:
        if late.is_set():
            # Closed from this side: the far one refused nothing.
            from hmz.sdk._internal.reach import OPENING

            msg = f"{route} did not open within {OPENING:g} seconds."
            raise TimeoutError(msg) from why
        raise
    finally:
        timer.cancel()


def secured(route: Route | str, secret: str = "", name: str = "") -> Pipe:
    """The carrier a route names, inside TLS keyed by the daemon's secret where it is untrusted.

    What `hmz connector stdio --route` splices its standard streams to.

    Args:
      route: It.
      secret: The secret of the daemon's it is opened with, `""` for none.
      name: What the daemon is called, for a refusal; the route by default.

    Raises:
      ValueError, OSError: If it cannot be opened or secured, saying why.
      TimeoutError: `<route> did not open within 30 seconds.`
    """
    from hmz.sdk._internal.reach import Route

    if isinstance(route, str):
        route = Route.parse(route)
    pipe, _ = _secured(route, secret, name or str(route), lambda _: None)
    return pipe


class _Remote:
    """One daemon, reached and reached again on a thread of its own until it is closed."""

    def __init__(
        self,
        name: str,
        version: str,
        changed: threading.Condition,
        *,
        install: bool | None = False,
        replace: bool = True,
        kind: Kind = "sdk",
    ) -> None:
        self.name = name
        self._version = version
        self._kind: Kind = kind
        self._changed = changed
        #: Whether `hmz` is installed where none is found: None while nobody has said, which
        #: asks; a yes is kept for as long as this is and its routes are those the yes was
        #: said of, after which it is as was said beforehand.
        self._install = install
        self._beforehand = install
        #: Whether an `hmz` of another version there is replaced.
        self._replace = replace
        self._routes: list[str] = []
        #: Set by a no, or where nobody is asked: it is not reached again by itself.
        self._declined = False
        #: What `hmz is not installed on <name>.` calls the machine.
        self._where = name
        self.state = IDLE
        self.detail = ""
        self.status = 503
        self.there = ""
        self.entry: dict[str, Any] | None = None
        self.session: _Session | None = None
        #: What is said of it while it is up: why its hmz is not this one's, where it is not.
        self._note = ""
        self._children: set[subprocess.Popen[Any]] = set()
        self._pipes: list[Pipe] = []
        self._closed = threading.Event()
        self._again = threading.Event()
        #: Set while its routes race: what a route that lost says after is said to nobody.
        self._racing = threading.Event()
        self._thread: threading.Thread | None = None

    def seen(self) -> dict[str, str]:
        return {"state": self.state, "detail": self.detail, "version": self.there}

    def starts(self, said: dict[str, Any], *, now: bool) -> None:
        """Reaches it, as `said` is its entry.

        Again at once where that has changed, or where it failed and is wanted `now` rather
        than after its wait.
        """
        with self._changed:
            if self._thread is None or not self._thread.is_alive():
                self._closed.clear()
                # What it is about to be reached as: asked for again before its thread has
                # read that, it has not moved.
                self.entry = said
                self._says(CONNECTING)
                self._thread = threading.Thread(
                    target=self._keeps, daemon=True, name=f"hmz-remote-{self.name}"
                )
                self._thread.start()
            elif (now and self.state == FAILED) or _moved(said, self.entry):
                if self.state == FAILED:
                    # Whoever waits for it from here waits for this, not for how it failed.
                    self._says(CONNECTING)
                self._again.set()

    def close(self) -> None:
        self._closed.set()
        self._again.set()
        self._ends()
        if self._thread is not None:
            self._thread.join(timeout=_STOPPING * 3)

    def answer(self, install: bool) -> None:  # noqa: FBT001 -- the answer is one
        """Answers whether to install `hmz` there, where `asking` was said; else nothing.

        A no fails the route that asked with `hmz is not installed on <name>.`
        """
        with self._changed:
            if self.state != ASKING:
                return
            if install:
                self._install = True
            else:
                self._declined = True
            self._says(CONNECTING)

    def _says(self, state: str, detail: str = "") -> None:
        with self._changed:
            self.state, self.detail = state, detail
            self._changed.notify_all()

    def _tells(self, state: str, detail: str = "") -> None:
        """Says how it stands from a route racing, where the race is not over.

        Nothing while the user is asked, which is how it stands until the answer.
        """
        with self._changed:
            if self._racing.is_set() and self.state != ASKING:
                self._says(state, detail)

    def _keeps(self) -> None:
        """Reaches it, holds it while it lasts, and reaches it again after a wait."""
        from hmz.sdk._internal.reach import Backoff
        from hmz.sdk._internal.rpc import RpcError

        backoff = Backoff()
        while not self._closed.is_set():
            self._again.clear()
            self._declined = False
            self._says(CONNECTING)
            try:
                session = self._reaches()
            except Exception as why:  # noqa: BLE001 -- whatever it was is what it says
                self._ends()
                if self._closed.is_set():
                    break
                refused = why.__cause__
                self.status = refused.code if isinstance(refused, RpcError) else 503
                self._says(FAILED, str(why) or type(why).__name__)
                if self._declined:
                    # Not again by itself: when the user next asks to connect (3.8.3.9).
                    self._again.wait()
                    continue
            else:
                with self._changed:
                    self.session = session
                self._says(UP, self._note)
                backoff.reset()
                while not (session.peer.wait(0.25) or self._again.is_set()):
                    pass
                self._ends()
                if self._closed.is_set():
                    break
                if self._again.is_set():
                    continue
                self._says(CONNECTING, "Lost")
            self._again.wait(backoff.next())
        self._says(IDLE)

    def _reaches(self) -> _Session:
        """Races its routes, and holds the first whose daemon says hello.

        Raises:
          _Failed, ValueError, OSError: Saying what went wrong; of the last route to fail,
            where every one did.
        """
        from hmz.sdk._internal.reach import Route, race

        self.entry = _entry(self.name)
        if self.entry is None:
            raise _Failed(f"No daemon is called {self.name}.")
        if self.entry["routes"] != self._routes:
            # A yes was to the machine its routes reached then, not to the one these do.
            self._routes, self._install = self.entry["routes"], self._beforehand
        secret: str = self.entry.get("secret", "")
        routed: dict[int, tuple[Route, float]] = {}
        notes: dict[Route, str] = {}

        def opening(route: Route) -> Pipe:
            if route.kind == "ssh":
                notes[route] = self._installed(route)
            pipe, until = _secured(route, secret, self.name, self._opened)
            routed[id(pipe)] = route, until
            return pipe

        def handshake(pipe: Pipe) -> _Session:
            route, until = routed[id(pipe)]
            return _Session(pipe, route, self.name, kind=self._kind, until=until)

        self._racing.set()
        try:
            routes = [Route.parse(one) for one in self.entry["routes"]]
            won = race(routes, opening, handshake)
        finally:
            with self._changed:
                self._racing.clear()
                self._changed.notify_all()
                children = list(self._children)
                self._children.clear()
            # What a route that lost was probing or installing with.
            for child in children:
                _stops(child)
        self._note = notes.get(won.route, "")
        if self._closed.is_set():
            won.answer.close()
            raise _Failed("Closed.")
        self.there = str(won.answer.said.get("version", ""))
        return won.answer

    def _opened(self, pipe: Pipe) -> None:
        """Holds a carrier opened for it, closing it at once where it is closing."""
        with self._changed:
            closed = self._closed.is_set()
            if not closed:
                self._pipes.append(pipe)
        if closed:
            pipe.close()
            raise _Failed("Closed.")

    def _installed(self, route: Route) -> str:
        """Has the `hmz` there be this one's version, where it may be made so.

        A development build, version `0.0.0`, replaces none, and installs the latest release
        where none is. None is installed where none is before the user has said to. One of
        another version is used as it is where it is not to be replaced.

        Returns:
          Why the `hmz` there is not this one's, where it is not; else "".

        Raises:
          _Failed: If there is none it can use, saying why.
        """
        from hmz.sdk._internal.reach import ssh
        from hmz.sdk._internal.reach.dialing import ssh_prefix

        try:
            on = ssh_prefix(route, _CONNECTING)
        except ValueError as why:
            raise _Failed(str(why)) from why
        found = self._probed(on)
        there = found.get("hmz", "")
        pinned = self._version != "0.0.0"
        wanted = f"hmz {self._version}" if pinned else "hmz"
        named = f"hmz=={self._version}" if pinned else "hmz"
        if not there:
            self._asked()
        elif not (pinned and self._replace) or there == self._version:
            if found.get("connect") != "yes":
                raise _Failed(
                    f"hmz {there} on {self._where} is too old to be reached: "
                    "it has no daemon command."
                )
            if pinned and there != self._version:
                return f"hmz {there} is there, not replaced with {wanted}"
            return ""
        elif found.get("daemon") == "running":
            return f"hmz {there} there holds running epics; {wanted} waits"
        elif found.get("daemon") != "none":
            return f"Whether hmz {there} there runs epics is unknown; not replaced"
        self._tells(INSTALLING, wanted)
        lines: list[str] = []
        then = _PROGRAMS if pinned else _PROGRAMS + _CHECKED
        script = _INSTALL.format(wanted=named, then=then)
        installing = self._started([*on, ssh.remote(["sh", "-c", script])])
        for line in _lines(installing, _INSTALLING):
            lines.append(line)
            if line.strip():
                self._tells(INSTALLING, line.strip())
        if installing.wait() != 0:
            raise _Failed(_last(lines, f"{wanted} could not be installed."))
        there = self._probed(on).get("hmz", "")
        if not pinned and not there:
            raise _Failed("hmz could not be installed.")
        if pinned and there != self._version:
            raise _Failed(f"{wanted} was installed, and hmz {there} answers.")
        self._tells(CONNECTING)
        return ""

    def _asked(self) -> None:
        """Returns once `hmz` may be installed there, where none is.

        At once where that was said beforehand or answered before; else the daemon is
        `asking` until it is answered.

        Raises:
          _Failed: `hmz is not installed on <name>.` on a no, or where nobody is asked;
            `Closed.` where it was let go of, or another route won, before an answer.
        """
        missing = f"hmz is not installed on {self._where}."
        with self._changed:
            if self._install is None and not self._declined:
                if self._racing.is_set():
                    self._says(ASKING, missing)
                self._changed.wait_for(
                    lambda: (
                        self._install
                        or self._declined
                        or self._closed.is_set()
                        or not self._racing.is_set()
                    )
                )
                if self._closed.is_set() or not self._racing.is_set():
                    raise _Failed("Closed.")
            if not self._install:
                self._declined = True
                raise _Failed(missing)

    def _probed(self, on: tuple[str, ...]) -> dict[str, str]:
        """What the probe says of the host, run over `ssh` there behind the prefix `on`.

        Raises:
          _Failed: If it did not answer, saying why.
        """
        from hmz.sdk._internal.reach import ssh

        probing = self._started([*on, ssh.remote(["sh", "-c", _PROBE])])
        lines = list(_lines(probing, _PROBING))
        if probing.wait() != 0 or "daemon" not in said(lines):
            raise _Failed(_last(lines, f"{self.name} did not answer."))
        return said(lines)

    def _started(self, argv: list[str]) -> subprocess.Popen[str]:
        """A process, which is stopped as this daemon is closed or lost."""
        with self._changed:
            if self._closed.is_set() or not self._racing.is_set():
                raise _Failed("Closed.")
            try:
                child = subprocess.Popen(
                    argv,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    errors="replace",
                    start_new_session=True,
                )
            except OSError as why:
                raise _Failed(f"ssh could not be run: {why}") from why
            self._children.add(child)
        return child

    def _ends(self) -> None:
        """Closes its session and every carrier, and stops and reaps every process started."""
        with self._changed:
            session, self.session = self.session, None
            pipes, self._pipes = self._pipes, []
            children = list(self._children)
            self._children.clear()
            # Whoever waits for an answer sees that it is closed.
            self._changed.notify_all()
        if session is not None:
            session.close()
        for pipe in pipes:
            with contextlib.suppress(OSError):
                pipe.close()
        for child in children:
            _stops(child)


class Dialing(_Remote):
    """One route opened for a client of its own, `hmz-web`'s `/dial`.

    Opened as a remote daemon's route is -- hmz installed over `ssh`, TLS keyed by the secret
    given on an untrusted carrier -- with each state told as it goes; `unix:` starts this
    machine's daemon where none runs. Closing it closes the carrier and stops every process
    started for it.

    Args:
      route: The route.
      secret: The secret of the daemon's an untrusted route is opened with, `""` for none.
      told: Told each state, `connecting`, `asking`, `installing` or `failed`, and what was
        said last.
      version: The version of `hmz` installed where another is found; this one's by default.
    """

    def __init__(
        self,
        route: Route,
        secret: str,
        told: Callable[[str, str], None],
        version: str | None = None,
    ) -> None:
        super().__init__(
            str(route), version or _here_version(), threading.Condition(), install=None
        )
        self._where = route.host
        self._route = route
        self._secret = secret
        self._told = told

    def opens(self) -> tuple[Pipe, str]:
        """Opens the carrier, secured where it is untrusted.

        Returns:
          It, and why the `hmz` there is not this one's, where it is not; else "".

        Raises:
          Exception: Whatever went wrong, saying it; `Closed.` where it was closed first.
        """
        from hmz.sdk._internal.reach import OPENING, local

        def start() -> None:
            local.comes_up(OPENING)

        if self._closed.is_set():
            raise _Failed("Closed.")
        self._racing.set()
        try:
            self._says(CONNECTING)
            note = ""
            if self._route.kind == "ssh":
                note = self._installed(self._route)
            pipe, _ = _secured(
                self._route, self._secret, self.name, self._opened, start
            )
        except BaseException:
            self._ends()
            raise
        finally:
            with self._changed:
                self._racing.clear()
                self._changed.notify_all()
                children = list(self._children)
                self._children.clear()
            # What probed or installed: the carrier is what is kept.
            for child in children:
                _stops(child)
        return pipe, note

    def close(self) -> None:
        """Closes the carrier and stops every process started for it, opening or open."""
        self._closed.set()
        self._ends()

    def _says(self, state: str, detail: str = "") -> None:
        super()._says(state, detail)
        self._told(state, detail)


def _moved(said: dict[str, Any], entry: dict[str, Any] | None) -> bool:
    """Whether a daemon's entry says to reach it otherwise than as it was reached."""
    return entry is None or said != entry


def _lines(child: subprocess.Popen[str], patience: float) -> Iterator[str]:
    """Each line a process says, until it ends or has taken longer than `patience`."""
    assert child.stdout is not None  # noqa: S101 -- it was started with one
    timer = threading.Timer(patience, child.kill)
    timer.start()
    try:
        with child.stdout:
            yield from (line.rstrip("\n") for line in child.stdout)
    finally:
        timer.cancel()


def _stops(child: subprocess.Popen[Any]) -> None:
    """Stops a process and reaps it: its standard input closed, then terminated, then killed."""
    if child.stdin is not None:
        with contextlib.suppress(OSError):
            child.stdin.close()
        with contextlib.suppress(subprocess.TimeoutExpired):
            child.wait(timeout=1.0)
    if child.poll() is None:
        with contextlib.suppress(OSError):
            child.terminate()
        try:
            child.wait(timeout=_STOPPING)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()


class Remotes:
    """Every daemon on another machine, as each is reached.

    Args:
      version: The version of `hmz` installed where another is found; this one's by default.
      install: What is done where no `hmz` is found over `ssh`: `False` installs
        nothing, as nobody is there to ask; `True` installs unasked; `None` has the daemon
        `asking` until :meth:`answer` answers it.
      replace: Whether an `hmz` of another version found over `ssh`, with no epics running
        under it, is replaced. Where not, it is used as it is, and its `detail` says so.
      kind: What whoever reaches them is: `sdk`, `cli`, `tui`, as `session.hello` says it
        of every session these open.
    """

    def __init__(
        self,
        version: str | None = None,
        *,
        install: bool | None = False,
        replace: bool = True,
        kind: Kind = "sdk",
    ) -> None:
        self._version = version or _here_version()
        self._install = install
        self._replace = replace
        self._kind: Kind = kind
        self._changed = threading.Condition()
        self._held: dict[str, _Remote] = {}
        self._closed = False

    def state(self, name: str) -> dict[str, str]:
        """How a daemon stands: `{state, detail, version}`.

        Its state is `idle` where it has not been asked for, then `connecting`, `asking`,
        `installing`, `up` or `failed`; Local's is `up` at this version.
        """
        if name == LOCAL:
            return {"state": UP, "detail": "", "version": _here_version()}
        with self._changed:
            held = self._held.get(name)
            return held.seen() if held else {"state": IDLE, "detail": "", "version": ""}

    def connect(self, name: str) -> dict[str, str]:
        """Starts reaching a daemon, or reaches it again at once where it failed.

        Returns:
          How it stands.

        Raises:
          LookupError: If no daemon is written down by that name.
          Unreached: If these are closing.
        """
        self._starts(name, now=True)
        return self.state(name)

    def answer(
        self,
        name: str,
        install: bool,  # noqa: FBT001 -- as the SDK has it
    ) -> dict[str, str]:
        """Answers a daemon that is `asking` whether to install `hmz` on its machine.

        A yes is kept for as long as these are; a no fails it with `hmz is not installed on
        <name>.` until :meth:`connect` reaches it again. Nothing to one that is not asking.

        Returns:
          How it stands.
        """
        with self._changed:
            held = self._held.get(name)
        if held is not None:
            held.answer(install)
        return self.state(name)

    def client[Made: Client](
        self, name: str, made: type[Made] = Client, *, installing: bool = False
    ) -> Made:
        """The client of the session to a daemon, reached first where it was not.

        Never waited for where it is `asking`.

        Args:
          name: What the daemon is written down as.
          made: The class the client is made as, for a caller whose clients do more than
            this module's: the SDK's, which has the families.
          installing: Whether one whose machine is being installed on is waited for too.

        Raises:
          Unreached: If it cannot be reached, with its state.
          LookupError: If none is called that.
        """
        held = self._up(name, installing=installing)
        with self._changed:
            session = held.session
        if session is None or session.peer.closed:
            raise Unreached(f"{name} is not reached yet.", held.seen())
        return made(session)

    def close(self) -> None:
        """Stops reaching every daemon: every session closed, every process stopped and reaped."""
        with self._changed:
            self._closed = True
            held = list(self._held.values())
        stopping = [threading.Thread(target=one.close) for one in held]
        for one in stopping:
            one.start()
        for one in stopping:
            one.join()

    def _starts(self, name: str, *, now: bool) -> _Remote:
        """A daemon, being reached: again where what reaches it has changed.

        Raises:
          LookupError: If none is written down by that name -- one that was is let go of.
          Unreached: If these are closing.
        """
        said = _entry(name)
        with self._changed:
            if self._closed:
                raise Unreached("Reaching daemons is stopping.")
            if said is None:
                gone = self._held.pop(name, None)
                if gone is not None:
                    threading.Thread(target=gone.close, daemon=True).start()
                raise LookupError("There is no daemon by that name.")
            held = self._held.setdefault(
                name,
                _Remote(
                    name,
                    self._version,
                    self._changed,
                    install=self._install,
                    replace=self._replace,
                    kind=self._kind,
                ),
            )
        held.starts(said, now=now)
        return held

    def _up(self, name: str, *, installing: bool) -> _Remote:
        """A daemon once it is up, waiting a while for one being reached.

        Args:
          name: What it is written down as.
          installing: Whether one being installed on is waited for as one being reached is.

        Raises:
          Unreached: If it is not up, with its state.
          LookupError: If none is called that.
        """
        held = self._starts(name, now=False)
        settled = (UP, FAILED, ASKING, *(() if installing else (INSTALLING,)))
        with self._changed:
            # Not past a failure, which is reached again after its wait rather than at once.
            self._changed.wait_for(
                lambda: held.state in settled,
                timeout=_WAITING,
            )
            if held.state == UP:
                return held
            status = held.status if held.state == FAILED else 503
            raise Unreached(
                held.detail or f"{name} is not reached yet.", held.seen(), status
            )
