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

import os
import shutil
import tempfile
import threading
from pathlib import Path
from typing import TYPE_CHECKING

from hmz.runtime.doing.faked import Faked, Objects

if TYPE_CHECKING:
    from hmz.daemon._internal.rpc import Pipe
    from hmz.daemon.private import Private

__all__ = ["Fakes"]

#: The kinds of directory the private daemon's home is, each in the place made for it.
_HOMES = ("config", "data", "state", "cache")

#: Where in the user's cache directory the homes of private daemons are made, and in the user's
#: machine directory their machine directories.
_UNDER = "sdk"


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

        from hmz.daemon._internal import where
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
    """The temporary home, machine and temporary directory of this process's private daemons.

    Where Humanize keeps its home and its machine's directory is the process's -- told to
    `hmz` alone (:data:`hmz.places._INSTEAD`), since the bases they are in are every program's, and
    the temporary directory its `TMPDIR` -- which every thread shares: the private daemons
    going at once share one place, made as the first comes up -- the home, with a copy of the
    settings file, in `sdk/` of the user's cache directory, the machine directory in `sdk/` of
    the user's machine directory, and the temporary directory in the process's own -- and
    removed, epics and all, as the last goes, the process's own place put back.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._holding = 0
        #: The home, the machine directory and the temporary directory, while held.
        self._made: tuple[Path, ...] = ()
        self._was: str | None = None
        self._tempdir: str | None = None

    def takes(self) -> None:
        """Holds the place for one more private daemon, making it for the first.

        The home made holds a copy of the settings file, and the user's own flows where they
        are: a link, which a flow named `@user/...` is found through as it is outside. The
        place is held only once the whole of it is made and the process told where it is: of
        one that could not be, what was made is taken away again and the process's own
        places are put back, and the next private daemon makes it anew.

        Raises:
          OSError: If it could not be made.
        """
        from hmz.daemon._internal import places

        with self._lock:
            if self._holding:
                self._holding += 1
                return
            temporary = tempfile.gettempdir()
            was, tempdir = os.environ.get("TMPDIR"), tempfile.tempdir
            made: list[Path] = []
            try:
                made.append(home := places.scratch(places.cache() / _UNDER))
                made.append(machine := places.scratch(places.machine() / _UNDER))
                made.append(tmp := places.scratch(temporary))
                for kind in _HOMES:
                    (home / kind).mkdir(mode=0o700)
                settings = places.config() / "settings.toml"
                if settings.is_file():
                    shutil.copyfile(settings, home / "config" / settings.name)
                flows = places.data() / "flows"
                if flows.is_dir():
                    (home / "data" / "flows").symlink_to(flows)
                places._INSTEAD |= {kind: home / kind for kind in _HOMES}  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
                places._INSTEAD["machine"] = machine  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
                # The original temporary directory still holds the user's
                # machine store when another process runs without a login.
                places._INSTEAD["host_tmp"] = Path(temporary)  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
                os.environ["TMPDIR"] = str(tmp)
                tempfile.tempdir = str(tmp)
            except BaseException:
                try:
                    _put_back(was, tempdir)
                finally:
                    for one in made:
                        shutil.rmtree(one, ignore_errors=True)
                raise
            self._made, self._was, self._tempdir = tuple(made), was, tempdir
            self._holding = 1

    def leaves(self) -> None:
        """Lets go of the place for one private daemon, removing it after the last."""
        made: tuple[Path, ...] = ()
        try:
            with self._lock:
                self._holding -= 1
                if self._holding:
                    return
                made, self._made = self._made, ()
                _put_back(self._was, self._tempdir)
        finally:
            for one in made:
                shutil.rmtree(one, ignore_errors=True)


def _put_back(was: str | None, tempdir: str | None) -> None:
    """Gives the process its own places back: the user's directories, and its `TMPDIR`.

    Args:
      was: What `TMPDIR` said before, or None where it said nothing.
      tempdir: What :data:`tempfile.tempdir` was before.
    """
    from hmz.daemon._internal import places

    places._INSTEAD.clear()  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
    tempfile.tempdir = tempdir
    if os.environ.get("TMPDIR") == was:
        return
    if was is None:
        os.environ.pop("TMPDIR", None)
    else:
        os.environ["TMPDIR"] = was


_PLACE = _Place()
