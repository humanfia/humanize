"""An owner whose programs are the scripted ones a test has in place of `subprocess.Popen`.

What a driver's owner starts is asked of :class:`~tests.support.coganchor.doubles_u4.Spawner`, so
a test of a driver whose class says `starts = "owner"` reads the command, the environment and the
directory of each as it does of one the driver starts itself.
"""

from __future__ import annotations

import base64
import errno
import shutil
import subprocess
from typing import TYPE_CHECKING, Any, cast

from hmz.coganchor.owned import Owned, Owner, Permit, Refused, Runs
from hmz.drivers.harnessdriving.faults import told

if TYPE_CHECKING:
    import os
    from collections.abc import Callable, Mapping, Sequence
    from pathlib import Path

    from hmz.coganchor.owned import Start

#: Whether a home, a program or a file was asked for of a session that is no longer open.
_NOTHING: dict[str, Any] = {}


def _text(file: Path) -> str:
    """What a file says, as an owner answers it: one that it cannot read as text is refused."""
    try:
        return file.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        said = f"{file} is no text in UTF-8: correct it."
        raise Refused(errno.EIO, said) from told("HarnessUnrecoverable", said)


class Scripted:
    """One, of this machine.

    Attributes:
      asked: What each program was asked for with, as `process.start` and `process.run` have it.
      files: What `work.read` answers, by the path it is asked: the bytes, or why it is refused,
        in words or as what is raised.
      homes: Each home open, by what the owner calls it.
      opened: What each home was asked for with, as `home.open` has it.
      written: The text of each file written into a home, by its path in there, the last one's.
      user: The user's own home of the CLI, whose files a home is given a copy of as the first
        program is started in it: it is empty till then, and refused where it is not.
    """

    def __init__(self, at: Path, user: Path | None = None) -> None:
        self.at, self.user = at, user
        self.asked: list[dict[str, Any]] = []
        self.files: dict[str, bytes | str | Refused] = {}
        self.homes: dict[str, Path] = {}
        self.opened: list[Mapping[str, Any]] = []
        self.written: dict[str, str] = {}
        self._made = 0
        self._laid: set[str] = set()
        self._permit: Permit | None = None

    def session(
        self,
        cwd: str | os.PathLike[str],
        rules: Sequence[tuple[str, str]] | None = None,
        *,
        online: bool = True,
        afar: bool = False,
        whole: bool = False,
        **over: Any,
    ) -> Owned:
        """A session of this owner's.

        Args:
          cwd: Where its CLI works.
          rules: What it is held to, or None for nothing.
          online: Whether it may reach the network.
          afar: Whether its work is on another machine.
          whole: Whether it writes whatever its user may, as one that writes their home does.
          **over: What `runs` says besides, `where` first of all.
        """
        fenced = rules is not None or not online
        said: dict[str, Any] = {
            "where": "here",
            "cwd": str(cwd),
            "home": None if self.user is None else str(self.user),
            "kept": None if self.user is None else str(self.user),
            "given": None,
            "unpacked": None,
            "skills": None,
            "answers": False,
            "fenced": fenced,
            "native": False,
            "tools": ("tools", "--stdio"),
            "hook": ("hook", "--stdio"),
            **over,
        }
        permit = Permit(
            rules=tuple(rules or ()),
            cwd=str(cwd),
            online=online,
            fenced=fenced,
            whole=whole,
        )
        self._permit = permit
        return Owned(
            owner=cast("Owner", self),
            session="s1",
            runs=Runs(**said),
            permit=permit,
            afar=afar,
        )

    def asks(
        self, method: str, given_up: Any = None, /, **params: Any
    ) -> dict[str, Any]:
        """Answers what the engine asks besides programs."""
        del given_up
        if method == "home.open":
            return self._opens(params)
        if method == "home.write":
            files = params.get("files", ())
            self.written = {one["path"]: one["text"] for one in files}
        if method == "work.read":
            said = self.files.get(params["path"])
            if isinstance(said, Refused):
                raise said
            if isinstance(said, str):
                raise Refused(errno.EACCES, said)
            data = None if said is None else base64.b64encode(said).decode()
            return {"data": data}
        return _NOTHING

    def _opens(self, asked: Mapping[str, Any]) -> dict[str, Any]:
        self.opened.append(asked)
        self._made += 1
        id_ = f"h{self._made}"
        at = self.homes[id_] = self.at / "homes" / id_
        at.mkdir(parents=True)
        reads = asked.get("reads", ())
        texts = {
            one.name: _text(one)
            for one in self._held()
            if one.name in reads and self._reads(one)
        }
        files = {name: texts.get(name) for name in reads}
        return {"home": id_, "at": str(at), "files": files}

    def _reads(self, file: Path) -> bool:
        """Whether the permission of its session lets a file be read."""
        permit = self._permit
        return permit is None or not permit.fenced or permit.reads(str(file))

    def _held(self) -> list[Path]:
        """The files of the user's own home."""
        if self.user is None or not self.user.is_dir():
            return []
        return [one for one in self.user.iterdir() if one.is_file()]

    def _lays(self, home: str) -> None:
        """Lays a home out as the first program is started in it."""
        if not home or home in self._laid:
            return
        at = self.homes[home]
        if any(at.iterdir()):
            raise Refused(errno.ENOTEMPTY, f"{at} is not empty")
        for one in self._held():
            shutil.copy(one, at)
        self._laid.add(home)

    # ------------------------------------------------------------------- programs

    def starts(
        self,
        start: Start,
        argv: Sequence[str],
        *,
        env: Mapping[str, str] | None = None,
        cwd: str | os.PathLike[str] | None = None,
        lines: bool = False,
        **streams: Any,
    ) -> Any:
        """Has one started, held open."""
        del lines
        self._lays(start.home)
        self.asked.append(start.said(argv, env, cwd))
        return subprocess.Popen(list(argv), env=env, cwd=cwd or start.cwd, **streams)

    def runs(
        self,
        start: Start,
        argv: Sequence[str],
        *,
        input: bytes | None = None,  # noqa: A002 -- as `Owner.runs` names it
        env: Mapping[str, str] | None = None,
        cwd: str | os.PathLike[str] | None = None,
        timeout: float | None = None,
        given_up: Any = None,
    ) -> subprocess.CompletedProcess[bytes]:
        """Has one run to its end."""
        del input, given_up
        made = self.starts(
            start,
            argv,
            env=env,
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        out, err = made.communicate(timeout=timeout)
        return subprocess.CompletedProcess(
            list(argv), made.returncode, out.encode(), err.encode()
        )

    def running(self, session: str) -> list[Any]:
        """None that the engine is to look for: a test's have no processes of their own."""
        del session
        return []

    def closes(self, home: str) -> None:
        """Forgets a home and removes it."""
        shutil.rmtree(self.homes.pop(home))

    def later(self, what: Any) -> None:
        """Nothing: a test keeps no home past its own directory."""

    def leaves(self, session: str) -> None:
        """Nothing: a session of a test ends with it."""

    def with_session(self, session: str, closes: Callable[[], None]) -> None:
        """Nothing is told that a session ended."""
