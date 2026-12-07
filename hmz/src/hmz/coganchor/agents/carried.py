"""The flow's own sockets, listened for on the machine an agent's CLI runs on.

A flow's tools and command lines are served on sockets in the flow's process
(:mod:`hmz.coganchor.agents.tools`, :mod:`hmz.coganchor.agents.clis`), and what reaches them is
a program the CLI starts. Where the CLI runs here that program is Humanize, and the socket is a
path it can open. Where it runs on another machine -- natively on a target, or under a harness
put there -- neither is: that machine may not have Humanize at all, and a path of this machine's
names nothing there.

So the socket is carried there instead. An anchor of the controller's, opened on that machine,
listens on a socket of its own in a directory only its user may enter (`tunnel.listen`); every
connection a program makes to it is carried back by the controller and spliced to the flow's
socket here. The program that makes it is the `coganchor` serving that anchor, which is on that
machine already, as `coganchor internal tools` or `coganchor internal cli` -- the same two
protocols as Humanize's own. And the command lines are scripts in that directory
(`tunnel.programs`), put first on the CLI's PATH there.
"""

from __future__ import annotations

import contextlib
import threading
from typing import TYPE_CHECKING

from hmz.rpc.errors import Closed, RpcError

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from hmz.coganchor.anchor import AnchorConfig
    from hmz.coganchor.controller import Controller

__all__ = ["Carried", "Uncarried", "elsewhere"]


def elsewhere(anchor: AnchorConfig | None) -> tuple[str, str | None] | None:
    """The machine a CLI whose turns land through `anchor` runs on, where that is not this one.

    The target for a CLI driven natively there; the harness's machine for one supervised under
    a harness put on another machine. Every other CLI runs here, a `local` target's included.

    Args:
      anchor: Where the turns land, or None for here.

    Returns:
      That machine as a target spelling and the secret it is reached with, or None for here.
    """
    from hmz.coganchor.anchor import SAME
    from hmz.coganchor.transport import Target

    if anchor is None:
        return None
    if anchor.native or anchor.harness == SAME:
        where, token = anchor.target, anchor.token
    else:
        where, token = anchor.harness, None
    if Target.parse(where).scheme == "local":
        return None
    return where, token


#: What a call naming an anchor that has gone is answered with: no such anchor, or its node
#: has ended.
_GONE = frozenset({404, 502})


class Uncarried(ConnectionError):  # noqa: N818 -- what it is, as `Unfenced` is
    """The flow's sockets cannot be carried to the machine a CLI runs on."""


class Carried:
    """The flow's sockets, carried to one machine, for as long as this is open.

    One anchor on that machine, opened as it is first needed and opened again where it has
    gone -- the controller's session ending takes it with it -- and each socket listened for
    there once. Thread-safe: the turns of one agent may be spawned from several threads.

    Args:
      target: The machine, as a target spelling.
      token: The secret a `tcp://` target expects, or None.
      controller: What reaches the controller, defaulting to this process's own session.
    """

    def __init__(
        self,
        target: str,
        token: str | None = None,
        controller: Callable[[], Controller] | None = None,
    ) -> None:
        """Initializes what has opened nothing yet."""
        self.target = target
        self._token = token
        self._controller = controller
        self._lock = threading.RLock()
        self._anchor: str | None = None
        #: Each socket listened for there, by name: the socket here, the one there and the
        #: `coganchor` there.
        self._listened: dict[str, tuple[str, str, str]] = {}
        self._programs: dict[str, list[str]] = {}
        self._dir = ""

    def socket(self, name: str, local: str) -> tuple[str, str]:
        """A socket there carried to `local` here, listened for if it is not yet.

        Args:
          name: What to call it there, one file name.
          local: The socket here.

        Returns:
          The `coganchor` there, and the socket's path there.

        Raises:
          Uncarried: If the machine cannot be reached, or will not listen.
        """
        with self._lock:
            self._live()
            held = self._listened.get(name)
            if held is not None and held[0] != local:
                # The same name for another socket here: a toolbox served again after it was
                # closed. The anchor's sockets are not taken back one by one, so all of them go.
                self._drop()
                self._live()
                held = None
            if held is None:
                said = self._calling(
                    lambda controller, anchor: controller.tunnel_listen(
                        anchor, name, local
                    )
                )
                if not said.get("exe"):
                    raise self._refused(
                        OSError("the coganchor there cannot say where it is")
                    )
                held = (local, str(said["path"]), str(said["exe"]))
                self._listened[name] = held
                self._dir = str(said["dir"])
            return held[2], held[1]

    def stock(self, programs: Mapping[str, Sequence[str]]) -> str:
        """Puts these programs there, and takes away every other put there before.

        Args:
          programs: Each one's argv, by name; the words it is run with go after it.

        Returns:
          The directory they are in, there.

        Raises:
          Uncarried: If the machine cannot be reached.
        """
        with self._lock:
            wanted = {name: list(argv) for name, argv in programs.items()}
            if wanted != self._programs or self._anchor is None or not self._dir:
                self._live()
                said = self._calling(
                    lambda controller, anchor: controller.tunnel_programs(
                        anchor, wanted
                    )
                )
                # Noted once they are there: a call that failed is one to make again.
                self._programs = wanted
                self._dir = str(said["dir"])
            return self._dir

    def close(self) -> None:
        """Closes the anchor, which takes everything it put there away. Twice is once."""
        with self._lock:
            self._drop()

    def _live(self) -> None:
        """Opens the anchor, or opens it again where the one held has gone."""
        if self._anchor is not None:
            try:
                # The one call that is cheap, safe to make again, and needs the anchor alive.
                self._reached().tunnel_programs(self._anchor, self._programs)
            except Closed:
                # The session it was opened in has ended, and the anchor with it.
                self._anchor = None
                self._forget()
            except RpcError as why:
                if why.code not in _GONE:
                    raise self._refused(why) from why
                self._drop()
            except OSError as why:
                raise self._refused(why) from why
        if self._anchor is None:
            try:
                self._anchor = self._reached().anchors_open(
                    self.target, [], token=self._token
                )
            except (RpcError, Closed, OSError) as why:
                raise self._refused(why) from why

    def _calling[T](self, call: Callable[[Controller, str], T]) -> T:
        """`call`, against the anchor, its failure said as what it is."""
        assert self._anchor is not None  # noqa: S101 -- `_live` has opened it
        try:
            return call(self._reached(), self._anchor)
        except (RpcError, Closed, OSError) as why:
            raise self._refused(why) from why

    def _refused(self, why: BaseException) -> Uncarried:
        return Uncarried(
            f"the flow's tools and command lines cannot be carried to {self.target}: {why}"
        )

    def _drop(self) -> None:
        """Lets the anchor go, and forgets what it was listening for."""
        anchor, self._anchor = self._anchor, None
        self._forget()
        if anchor is not None:
            # Gone already, maybe, which is what closing it was for.
            with contextlib.suppress(RpcError, Closed, OSError):
                self._reached().anchors_close(anchor)

    def _forget(self) -> None:
        """Forgets what an anchor that has gone was holding, which went with it."""
        self._listened.clear()
        self._programs = {}
        self._dir = ""

    def _reached(self) -> Controller:
        if self._controller is not None:
            return self._controller()
        from hmz.coganchor.controller import shared

        return shared()
