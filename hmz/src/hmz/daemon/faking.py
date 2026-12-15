"""The private daemon a program runs an epic of driver objects through.

Driver objects are the program's own -- a scripted agent, a dictionary filesystem -- and no
daemon of this machine can be handed one. So the program starts a daemon of its own, in its
own process, and reaches it over a socket pair as any client reaches a daemon: each driver is
named to it as `fake:<key>`, and its hosts, held in this process, take each such name back as
the object it stands for (:mod:`hmz.runtime.doing.faked`). It keeps a temporary home and
machine directory, made as it starts with a copy of the settings file, and removed with
everything written there -- the epic included -- as it is torn down; private daemons going at
once in one process share them, since a process has one environment to say where they are.

What the SDK hands driver objects to, by name, the first time one is given: it never imports
the SDK back, and gives it a pipe to make its session over.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import tempfile
import threading
from pathlib import Path
from typing import TYPE_CHECKING

from hmz.runtime.doing.faked import Faked, Objects

if TYPE_CHECKING:
    from hmz.daemon.private import Private
    from hmz.rpc import Pipe

__all__ = ["Fakes"]

#: The kinds of directory the private daemon's home is, each in the place made for it, and its
#: machine directory beside them.
_HOMES = ("config", "data", "state", "cache", "machine")


class Fakes(Objects):
    """The driver objects of one epic, and the private daemon they are handed to."""

    def __init__(self) -> None:
        super().__init__()
        self._lock = threading.Lock()
        self._daemon: Private | None = None
        self._made = False

    def paired(self) -> Pipe:
        """One end of a session with the private daemon, which starts the first time it is asked.

        Raises:
          OSError: If it could not be started.
        """
        with self._lock:
            if self._daemon is None:
                self._daemon = self._starts()
            daemon = self._daemon
        return daemon.paired()

    def _starts(self) -> Private:
        """Makes the private daemon, in the home and machine directory private daemons share."""
        import socket

        from hmz import where
        from hmz.daemon.private import Private

        _PLACE.takes()
        self._made = True
        # Never bound: it takes sessions only as they are handed to it over a socket pair.
        return Private(
            where.at(),
            socket.socket(socket.AF_UNIX, socket.SOCK_STREAM),
            lambda workspace: Faked(workspace, self),
        )

    def close(self) -> None:
        """Tears the private daemon down: its hosts, its sessions, its home, its epics."""
        with self._lock:
            daemon, self._daemon = self._daemon, None
            made, self._made = self._made, False
        if daemon is not None:
            daemon.close()
        if made:
            _PLACE.leaves()


class _Place:
    """The temporary home and machine directory of this process's private daemons.

    Where Humanize keeps its home and its machine's directory is the process's -- told to
    `hmz` alone (:data:`hmz.places._INSTEAD`), since the bases they are in are every program's, and
    the temporary directory its `TMPDIR` -- which every thread shares: the private daemons
    going at once share one place, made as the first comes up -- with a copy of the settings
    file -- and removed, epics and all, as the last goes, the process's own place put back.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._holding = 0
        self._made: Path | None = None
        self._was: str | None = None
        self._tempdir: str | None = None

    def takes(self) -> None:
        """Holds the place for one more private daemon, making it for the first.

        The home made holds a copy of the settings file, and the user's own flows where they
        are: a link, which a flow named `@user/...` is found through as it is outside. A home
        that could not be made whole and put in the process's places is removed, the process's
        own put back, and held by nobody: the next private daemon makes it again rather than
        going on in the process's own place, where tearing it down would remove this machine's
        daemon's socket.

        Raises:
          OSError: If it could not be made.
        """
        from hmz import places

        with self._lock:
            if self._holding:
                self._holding += 1
                return
            was, tempdir = os.environ.get("TMPDIR"), tempfile.tempdir
            made = Path(tempfile.mkdtemp(prefix="hmz."))
            try:
                flows = places.data() / "flows"
                for kind in _HOMES:
                    (made / kind).mkdir(mode=0o700)
                (made / "tmp").mkdir()
                settings = places.config() / "settings.toml"
                if settings.is_file():
                    shutil.copyfile(settings, made / "config" / settings.name)
                if flows.is_dir():
                    (made / "data" / "flows").symlink_to(flows)
                places._INSTEAD |= {kind: made / kind for kind in _HOMES}  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
                # The original temporary directory still holds the user's
                # machine store when another process runs without a login.
                places._INSTEAD["host_tmp"] = made.parent  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
                os.environ["TMPDIR"] = str(made / "tmp")
                tempfile.tempdir = str(made / "tmp")
            except BaseException:
                _put_back(was, tempdir)
                shutil.rmtree(made, ignore_errors=True)
                raise
            self._made, self._was, self._tempdir = made, was, tempdir
            self._holding = 1

    def leaves(self) -> None:
        """Lets go of the place for one private daemon, removing it after the last."""
        with self._lock:
            self._holding -= 1
            if self._holding or self._made is None:
                return
            made, self._made = self._made, None
            _put_back(self._was, self._tempdir)
        with contextlib.suppress(OSError):
            shutil.rmtree(made, ignore_errors=True)


def _put_back(was: str | None, tempdir: str | None) -> None:
    """Puts the process's own places back, where a private daemon's home had stood for them.

    Args:
      was: The process's `TMPDIR`, or None for none.
      tempdir: What :data:`tempfile.tempdir` was.
    """
    from hmz import places

    places._INSTEAD.clear()  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
    tempfile.tempdir = tempdir
    if os.environ.get("TMPDIR") == was:
        return
    if was is None:
        os.environ.pop("TMPDIR", None)
    else:
        os.environ["TMPDIR"] = was


_PLACE = _Place()
