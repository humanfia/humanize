"""The owner of a driver that has it start its CLIs, as the driver's engine calls it.

What the engine asks of an owner is :mod:`hmz.coganchor.owned`. This is that over the wire this
process is spoken to on: its calls made, and `process.output` and `process.exited` taken.
"""

from __future__ import annotations

import base64
import binascii
import errno
import os
from typing import TYPE_CHECKING, Any, Final

from hmz.coganchor.owned import Missing, Owned, Owner, Permit, Refused, Runs
from hmz.drivers._internal.peer import LostError
from hmz.drivers._internal.wire import Fault

from . import fencing
from .faults import unknown, unsupported
from .reading import unread

if TYPE_CHECKING:
    from hmz.coganchor.fence import Fence
    from hmz.coganchor.owned import Asks
    from hmz.coganchor.profile import Profile
    from hmz.drivers._internal.peer import Cancelled, Peer

    from . import params
    from .placing import Placement

__all__ = ["fence", "held", "owner", "takes_exited", "takes_output"]

#: The most of a program's output that one call brings.
_PIECE: Final = 262_144


def owner(peer: Peer) -> Owner:
    """The owner at the other end, asked to start programs."""
    return Owner(_asking(peer))


def _asking(peer: Peer) -> Asks:
    def asks(
        method: str, given_up: Cancelled | None = None, /, **params: Any
    ) -> dict[str, Any]:
        try:
            return peer.call(method, given_up, **params)
        except LostError as why:
            raise Refused(errno.EPIPE, "the owner of this driver is gone") from why
        except Fault as why:
            if why.kind == "Cancelled":
                raise
            missing = why.kind == "HarnessNotInstalled"
            made = (
                Missing(errno.ENOENT, str(why))
                if missing
                else Refused(errno.EACCES, str(why))
            )
            made.kind = why.kind
            raise made from why

    return asks


def takes_output(of: Owner, call: Any) -> None:
    """Takes `process.output`, on the thread that reads."""
    id_, stream = _said(call, "process"), _said(call, "stream")
    if stream not in ("stdout", "stderr"):
        raise unread("stream")
    try:
        data = base64.b64decode(_said(call, "data"), validate=True)
    except (binascii.Error, ValueError):
        raise unread("data") from None
    if not 0 < len(data) <= _PIECE:
        raise unread("data")
    of.output(
        id_,
        stream,
        data,
        lambda: call.answers({}),
        lambda: call.fails(unknown("program", id_)),
    )


def takes_exited(of: Owner, call: Any) -> None:
    """Takes `process.exited`, on the thread that reads."""
    id_ = _said(call, "process")
    of.exited(
        id_,
        _ended(call, "code"),
        _ended(call, "signal"),
        lambda: call.answers({}),
        lambda: call.fails(unknown("program", id_)),
    )


def _ended(call: Any, name: str) -> int | None:
    said = call.params.get(name, "")
    if said is not None and type(said) is not int:
        raise unread(name)
    return said


def _said(call: Any, name: str) -> str:
    said = call.params.get(name)
    if not isinstance(said, str) or not said:
        raise unread(name)
    return said


def held(
    of: Owner,
    session: str,
    said: params.Runs | None,
    permission: params.Permission,
    placement: Placement,
    profile: Profile | None,
) -> Owned:
    """A session of the owner's, as its agent holds it.

    Args:
      of: The owner.
      session: What it calls the session.
      said: Where and how it runs the CLI.
      permission: What the session may touch.
      placement: Where the session works.
      profile: What is known of the CLI.

    Raises:
      Fault: UnsupportedOperation, for an owner that says nothing of where it runs the CLI, which
        is one that starts none.
    """
    if said is None:
        raise unsupported(
            "this harness driver has its owner start its CLIs, which this one, of a release "
            "before protocol/harnessdriver 1.2.0, does not"
        )
    runs = Runs(
        where=said.where,
        cwd=said.cwd,
        home=said.home,
        kept=said.kept,
        given=said.given,
        unpacked=said.unpacked,
        skills=said.skills,
        answers=said.answers,
        fenced=said.fenced,
        native=said.native,
        tools=tuple(said.tools),
        hook=tuple(said.hook),
    )
    home = _home(runs, profile)
    # As a fence of it is drawn, whoever holds the CLI to it.
    drawn = fencing.fenced(
        permission, workdir=runs.cwd, home=home or "", profile=None, environ={}
    )
    permit = Permit(
        rules=_rules(permission, runs, home),
        cwd=runs.cwd,
        online=permission.network,
        # What the permission holds it to, by whomever: the CLI's own sandbox is made from this,
        # and is told of nothing where a fence would hold nothing.
        fenced=runs.fenced or (runs.native and not drawn.open),
        whole=os.sep in drawn.write,
    )
    return Owned(
        owner=of,
        session=session,
        runs=runs,
        permit=permit,
        afar=placement.machine is not None,
    )


def fence(owned: Owned) -> Fence | None:
    """What a session of the owner's is held to, as `unoffered` of a driver is given it, or None."""
    from hmz.coganchor.fence import Fence

    permit = owned.permit
    if not permit.fenced:
        return None
    return Fence.of(
        rules=permit.rules, online=permit.online, workdir=owned.runs.cwd, home=""
    )


def _home(runs: Runs, profile: Profile | None) -> str | None:
    """The home of the user the CLI runs as, or None for one of another machine nobody has said."""
    if runs.where == "here":
        return os.path.expanduser("~")  # noqa: PTH111
    inside = f"/{profile.home_dir}" if profile is not None else ""
    known = runs.home is not None and inside and runs.home.endswith(inside)
    return runs.home[: -len(inside)] if known and runs.home is not None else None


def _rules(
    permission: params.Permission, runs: Runs, home: str | None
) -> tuple[tuple[str, str], ...]:
    """The rules of a permission, each path as the machine the CLI runs on names it.

    One under a home of that machine nobody has said is left as it is written, and holds no path.
    """
    anchors = {"~": "~" if home is None else home, ".": runs.cwd}
    rules: list[tuple[str, str]] = []
    for path, access in fencing.rules(permission):
        head, slash, rest = path.partition("/")
        at = anchors.get(head, head)
        rules.append((f"{at.rstrip('/')}{slash}{rest}".rstrip("/") or "/", access))
    return tuple(rules)
