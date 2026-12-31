"""The daemons the sheets call, and what this machine's daemon is asked of a workspace.

One call of a daemon (:func:`_rpc`): this machine's over its socket, another machine's over the
session it is reached by, each reached once for the whole interface and let go of as it closes.
And the questions put to this machine's daemon about the workspace the interface was opened in:
the coding agents installed, the flows on offer, and what is written down for it.
"""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import threading
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, cast

from hmz.sdk import Client, Hmz, Refused, Remotes
from hmz.sdk.frontend import Model
from hmz.tui.words import t

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Mapping
    from typing import Any

__all__ = [
    "LOCAL_DAEMON",
    "_ASKING",
    "_INSTALLS",
    "_OPENS",
    "_READING",
    "_READY",
    "_UNINSTALLED",
    "_UNREACHED",
    "_idem",
    "_machine_wide",
    "_registered",
    "_rpc",
    "_session",
    "agents_here",
    "apart",
    "flows_here",
    "keeps_here",
    "kept_here",
    "remotes",
    "sets_up_here",
    "to_the_end",
]


#: What this machine's daemon last said of each CLI as `flows.backends` answered it: whether
#: it may be fallen back on in this workspace, what is missing for each and the line that
#: adds it, and which are still to install. Written wherever that is asked
#: (:func:`agents_here`), and read beside what was answered with it.
_READY: dict[str, bool] = {}
_INSTALLS: dict[str, str] = {}
_UNINSTALLED: set[str] = set()


#: What a daemon that was not reached, or that refused what it was asked, raises: a
#: :class:`hmz.sdk.Refused`, which is a `ValueError`, where it refused.
_UNREACHED = (LookupError, OSError, RuntimeError, ValueError)

#: The code of a :class:`hmz.sdk.Refused` where what was asked cannot be reached now, the
#: session having ended among them.
_UNAVAILABLE = 503


def _rpc(
    daemon: str,
    method: str,
    params: Mapping[str, Any] | None = None,
    *,
    writes: bool = False,
    seconds: float | None = None,
) -> Any:
    """One call of a daemon, answered: this machine's over its socket, another's over its session.

    Args:
      daemon: The daemon, by name.
      method: The method.
      params: What it takes.
      writes: Whether it is a write, which carries an `idem` of its own.
      seconds: How long it is given to answer, or None for :data:`_ASKING`, and for as good as
        no limit where it opens an agent or an environment.

    Raises:
      LookupError, OSError, RuntimeError, ValueError: If it was not reached or refused it,
        saying why.
    """
    if seconds is None:
        seconds = _READING if method in _OPENS else _ASKING
    with _session(daemon) as session:
        return session.call(method, params, idem=_idem(writes=writes), seconds=seconds)


async def apart[**P, T](does: Callable[P, T], *said: P.args, **given: P.kwargs) -> T:
    """Does something off the screen's thread that may be answered long after the program ends.

    What opens a chat is (:data:`_OPENS`), and what a daemon says is installed before it has
    brought the packages of its drivers. The threads of `asyncio.to_thread` are waited for a
    moment as the program quits; this one's is not at all.

    Args:
      does: What to do.
      said: What it takes.
      given: And what it takes by name.

    Returns:
      What it answered; what it raised is raised here.
    """
    return await _threaded(partial(does, *said, **given), left=True)


async def to_the_end[**P, T](
    does: Callable[P, T], *said: P.args, **given: P.kwargs
) -> T:
    """Does something off the screen's thread that the program does not end before.

    What writes a file of somebody's, or sends one: half of it is of no use, however long the
    whole takes.

    Args:
      does: What to do.
      said: What it takes.
      given: And what it takes by name.

    Returns:
      What it answered; what it raised is raised here.
    """
    return await _threaded(partial(does, *said, **given), left=False)


async def _threaded[T](does: Callable[[], T], *, left: bool) -> T:
    """Does something on a thread of its own, which the program leaves as it ends or does not."""
    loop = asyncio.get_running_loop()
    done: asyncio.Future[T] = loop.create_future()
    context = contextvars.copy_context()

    def ends(answer: T | None, why: BaseException | None) -> None:
        if done.done():
            return  # nobody waits for it any more
        if why is not None:
            done.set_exception(why)
        else:
            done.set_result(cast("T", answer))

    def runs() -> None:
        answer, refused = None, None
        try:
            answer = context.run(does)
        except Exception as why:  # noqa: BLE001 -- raised where it is waited for
            refused = why
        with contextlib.suppress(RuntimeError):  # quit meanwhile, and its loop closed
            loop.call_soon_threadsafe(ends, answer, refused)

    threading.Thread(target=runs, daemon=left, name="humanize-apart").start()
    return await done


def _idem(*, writes: bool) -> str | None:
    """The `idem` one call carries: one of its own for a write, none for a read."""
    import secrets

    return secrets.token_urlsafe(12) if writes else None


@contextlib.contextmanager
def _session(daemon: str) -> Generator[Client]:
    """One session with a daemon, for calls that go together: a handle is its session's.

    This machine's over its socket, started where it is not up; another's over the session
    it is reached by.

    Args:
      daemon: The daemon, by name.

    Raises:
      LookupError, OSError, RuntimeError, ValueError: If it was not reached, saying why; an
        `OSError` where this machine's went away while it was asked.
    """
    if daemon != LOCAL_DAEMON:
        with remotes().client(daemon) as client:
            yield client
        return
    with Client.local(kind="tui") as client:
        try:
            yield client
        except Refused as why:
            if why.code == _UNAVAILABLE and client.wait(0):
                raise OSError(
                    t("This machine's daemon went away while it was asked.")
                ) from why
            raise


def _machine_wide(daemon: str) -> dict[str, str]:
    """The `workspace` a `settings.set` of a machine's own settings names on one daemon.

    The settings are the machine's whichever workspace is named, but the one named has to be
    a directory there: this one, on this machine, which is there wherever Humanize's home is
    not yet; on another machine, none, which is that daemon's user's home.

    Args:
      daemon: The daemon, by name.
    """
    return {"workspace": str(Path.cwd())} if daemon == LOCAL_DAEMON else {}


def agents_here(
    seconds: float | None = None,
) -> tuple[dict[str, tuple[Model, ...]], dict[str, tuple[Model, ...]]]:
    """The coding agent CLIs this machine's daemon has, as `flows.backends` answers them.

    Each as the models its CLI last said it runs as this machine's own sign-in, the account
    nobody chose; nothing at all for a daemon that was not reached, as for one with nothing
    installed.

    Which of them may be fallen back on in this workspace, and the line that installs each
    of the rest, are kept as it answered them, for :func:`hmz.tui.pick.agents.opens_on`
    and :func:`hmz.tui.pick.agents.adding`.

    Args:
      seconds: How long the daemon is given to answer, or None for :data:`_ASKING`.

    Returns:
      The CLIs installed, and apart from them the ones whose extra is missing, each as the
      models it will offer once added.
    """
    try:
        said = cast(
            "dict[str, Any]",
            _rpc(
                LOCAL_DAEMON,
                "flows.backends",
                _machine_wide(LOCAL_DAEMON),
                seconds=seconds,
            )
            or {},
        )
    except (LookupError, OSError, RuntimeError, ValueError):
        return {}, {}

    swarms = frozenset(str(one) for one in cast("list[Any]", said.get("swarms") or ()))

    def models(cli: str, listed: object) -> tuple[Model, ...]:
        wide = cli in swarms
        return tuple(
            Model(
                str(one.get("name") or ""),
                tuple(str(effort) for effort in one.get("efforts") or ()),
                wide,
            )
            for one in cast("list[dict[str, Any]]", listed or [])
        )

    def own(held: object) -> object:
        accounts = cast(
            "list[dict[str, Any]]",
            cast("dict[str, Any]", held or {}).get("accounts") or [],
        )
        return next(
            (one.get("models") for one in accounts if one.get("name") == ""), None
        )

    clis = cast("dict[str, Any]", said.get("clis") or {})
    installable = cast("dict[str, Any]", said.get("installable") or {})
    _READY.clear()
    _READY.update(
        {
            cli: bool(cast("dict[str, Any]", held or {}).get("ready"))
            for cli, held in clis.items()
        }
    )
    _UNINSTALLED.clear()
    _UNINSTALLED.update(str(cli) for cli in installable)
    _INSTALLS.clear()
    _INSTALLS.update(
        {
            str(cli): str(line)
            for cli, line in cast("dict[str, Any]", said.get("adding") or {}).items()
        }
    )
    return (
        {cli: models(cli, own(held)) for cli, held in clis.items()},
        {cli: models(cli, listed) for cli, listed in installable.items()},
    )


def flows_here(workspace: str) -> tuple[str, ...] | None:
    """The flows on offer in a workspace, by name, as this machine's daemon lists them.

    Args:
      workspace: The workspace, which need not exist: its own flows are among them.

    Returns:
      Their names, in the order `flows.list` answers them, or None for a daemon that was not
      reached.
    """
    try:
        said = cast(
            "dict[str, Any]",
            _rpc(LOCAL_DAEMON, "flows.list", {"workspace": workspace}) or {},
        )
    except _UNREACHED:
        return None
    listed = cast("list[dict[str, Any]]", said.get("flows") or [])
    return tuple(str(one.get("name") or "") for one in listed)


def kept_here(workspace: str, flow: str | None = None) -> dict[str, Any]:
    """What this machine's daemon has written down for a workspace, as `settings.get` answers.

    Args:
      workspace: The workspace, which need not exist.
      flow: A flow, by the key the workspace keeps it under, whose setup is answered too; or
        None.

    Returns:
      The answer, or nothing for a daemon that was not reached.
    """
    params: dict[str, Any] = {"workspace": workspace}
    if flow is not None:
        params["flow"] = flow
    try:
        return dict(_rpc(LOCAL_DAEMON, "settings.get", params) or {})
    except (LookupError, OSError, RuntimeError, ValueError):
        return {}


def keeps_here(workspace: str, **said: Any) -> dict[str, Any]:
    """Writes settings on this machine's daemon, as `settings.set` takes them.

    Args:
      workspace: The workspace, which must be a directory.
      **said: What to write, by its name in `settings.set`.

    Returns:
      What `settings.get` answers afterwards.

    Raises:
      LookupError, OSError, RuntimeError, ValueError: If the daemon was not reached or
        refused it, saying why.
    """
    return dict(
        _rpc(
            LOCAL_DAEMON, "settings.set", {"workspace": workspace, **said}, writes=True
        )
        or {}
    )


def sets_up_here(workspace: str, flow: str, **said: Any) -> None:
    """Writes down what a workspace runs a flow with, as `flows.setup` takes it.

    Args:
      workspace: The workspace.
      flow: The flow, by the name it is offered under.
      **said: Its `agents` as `-a` spells them, and the rest as `flows.setup` takes them.

    Raises:
      LookupError, OSError, RuntimeError, ValueError: If the daemon was not reached or
        refused it, saying why: a flow not on offer there, or a role it needs left out.
    """
    _rpc(
        LOCAL_DAEMON,
        "flows.setup",
        {"workspace": workspace, "flow": flow, **said},
        writes=True,
    )


#: This machine's daemon, which `/epics` lists the epics of until another is picked.
LOCAL_DAEMON = "local"


class _Reach(Remotes):
    """The daemons of other machines, none of them waited for while hmz is installed there."""

    def client(self, name: str) -> Client:
        """A client of the session to one, as :meth:`hmz.sdk.Remotes.client` answers it.

        Raises:
          LookupError: If no daemon is written down by that name.
          RuntimeError: If it is not reached, saying how it stands: at once while hmz is being
            installed there, which takes minutes that a list or a line typed is not kept for.
        """
        from hmz.sdk.frontend import reached

        return reached(self, name)


#: The daemons of other machines, reached as each is first asked for: one reach for the
#: whole interface, let go of as it closes (:func:`let_go`).
_REACH: list[_Reach] = []
_REACHING = threading.Lock()

#: The calls that open an environment or an agent, answered once that is open: an image is
#: fetched for minutes, and the chat is there whether or not anybody waited for the answer.
_OPENS = frozenset({"chat.start", "chat.move"})

#: How long a daemon is given to answer one call, in seconds.
_ASKING = 120.0

#: And one that reads or packs every log an epic kept, or reads a whole archive in, which an
#: epic of gigabytes of logs takes minutes over, or that opens (:data:`_OPENS`): a day, as good
#: as no limit.
_READING = 86400.0


def remotes() -> Remotes:
    """Every daemon of another machine, as this interface reaches each."""
    # Asked from the screen's thread and from workers alike: one reach, however many ask.
    with _REACHING:
        if not _REACH:
            # Asked of whoever is at this interface where a machine has no hmz.
            _REACH.append(_Reach(install=None, kind="tui"))
        return _REACH[0]


def asking() -> list[str]:
    """The daemons of other machines that ask whether to install hmz there, by name."""
    with _REACHING:
        if not _REACH:
            return []
        reach = _REACH[0]
    return [
        name for name in daemon_names()[1:] if reach.state(name)["state"] == "asking"
    ]


def reached() -> list[str]:
    """The daemons of other machines this interface has reached and that are up, by name."""
    with _REACHING:
        if not _REACH:
            return []
        reach = _REACH[0]
    return [name for name in daemon_names()[1:] if reach.state(name)["state"] == "up"]


def let_go() -> None:
    """Stops reaching every daemon of another machine, where any was reached."""
    while _REACH:
        _REACH.pop().close()


def _registered() -> Any:
    """The daemons of other machines written down here: this interface's, not a daemon's."""
    return Hmz().daemons


def daemon_names() -> list[str]:
    """Every daemon there is to switch to, by name: Local first, then each written down."""
    return [LOCAL_DAEMON, *(one["name"] for one in _registered().all())]
