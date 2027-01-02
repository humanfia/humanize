"""A Python of a test's own with Humanize installed in it, of which nothing is compiled yet."""

from __future__ import annotations

import importlib.metadata
import os
import re
import shutil
import sys
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import TYPE_CHECKING

import hmz

if TYPE_CHECKING:
    from collections.abc import Generator

#: What Humanize is installed as, and the drivers, which a release has the daemon fetch.
PACKAGES = (
    "hmz",
    "hmz-drivers",
    "hmz-flowrt",
    "hmz-sdk",
    "hmz-web",
)


class Installation:
    """Where the standard library, what Humanize stands on, and Humanize itself are."""

    def __init__(self, home: Path) -> None:
        self.home = home
        self.library = home / sys.platlibdir / Path(os.__file__).parent.name
        self.site = self.library / "site-packages"
        #: The interpreter this one is an environment of, and what has it be of this one.
        self.python = os.path.realpath(
            getattr(sys, "_base_executable", "") or sys.executable
        )
        self.env = {"PYTHONHOME": str(home), "PYTHONNOUSERSITE": "1"}
        beside = shutil.ignore_patterns(
            "__pycache__",
            "site-packages",
            "dist-packages",
            "test",
            "idlelib",
            "tkinter",
        )
        _laid(Path(os.__file__).parent, self.library, beside)
        for one in _stood_on():
            for file in one.files or ():
                at = Path(str(one.locate_file(file)))
                if ".." in file.parts or file.suffix in {".pyc", ".pth"}:
                    continue
                if at.is_file():
                    to = self.site / file
                    to.parent.mkdir(parents=True, exist_ok=True)
                    _links(str(at), str(to))
        for one in hmz.__path__:
            beside = shutil.ignore_patterns("__pycache__")
            _laid(Path(one), self.site / "hmz", beside)
        #: The same as an environment, for who heeds no variable: what drivers are hosted on. It
        #: finds its library by where it is itself, and is no link for that.
        self.hosts = home / "bin" / "python3"
        self.hosts.parent.mkdir()
        _links(self.python, str(self.hosts))
        for one in (Path(self.python).parents[1] / "lib").glob("libpython*"):
            if one.is_file():
                (home / "lib").mkdir(exist_ok=True)
                _links(str(one), str(home / "lib" / one.name))
        (home / "pyvenv.cfg").write_text(f"home = {self.hosts.parent}\n")

    def compiled(self) -> set[str]:
        """The modules something compiled is kept of, by their paths in the library."""
        return compiled(self.library)

    @contextmanager
    def kept_from_writing(self) -> Generator[None]:
        """Has nobody write there, as where another user installed it."""
        closed: list[Path] = []
        left = [self.home]
        try:
            while left:
                closed.append(left.pop())
                # Before it is looked into: none can be put there after, and be missed.
                closed[-1].chmod(0o555)
                with os.scandir(closed[-1]) as every:
                    left += [
                        Path(one) for one in every if one.is_dir(follow_symlinks=False)
                    ]
            yield
        finally:
            for one in closed:
                one.chmod(0o755)


def compiled(under: Path) -> set[str]:
    """The modules something compiled is kept of, by their paths under a directory."""
    return {
        str(one.parent.parent.relative_to(under) / one.name.split(".")[0])
        for one in under.rglob("__pycache__/*.pyc")
    }


def _stood_on() -> list[importlib.metadata.Distribution]:
    """Humanize's own distributions and all they require, of what is installed here."""
    left: list[str] = [*PACKAGES]
    found: dict[str, importlib.metadata.Distribution] = {}
    while left:
        name = re.sub(r"[-_.]+", "-", left.pop()).lower()
        if name in found:
            continue
        with suppress(importlib.metadata.PackageNotFoundError):
            found[name] = importlib.metadata.distribution(name)
            for said in found[name].requires or ():
                named = re.match(r"[\w.-]+", said)
                if named is not None and "extra ==" not in said:
                    left.append(named[0])
    return list(found.values())


def _laid(source: Path, to: Path, beside: object) -> None:
    shutil.copytree(
        source,
        to,
        ignore=beside,  # pyright: ignore[reportArgumentType]
        dirs_exist_ok=True,
        copy_function=_links,
    )


def _links(source: str, to: str) -> None:
    """The same file, where one can be of two directories, or a copy of it."""
    try:
        os.link(os.path.realpath(source), to)
    except OSError:
        shutil.copy2(source, to)
