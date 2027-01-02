"""A stand-in for what a Mac says of the paths of a tree, on any system.

A directory of this machine whose names are found as a volume of each kind finds them, and by
the volume of a Mac's users too (:class:`Disk`), put in place of what
:mod:`hmz.coganchor.fence.judged` asks the system (:func:`put`). The twin of
`packages/hmz-coganchor/src/fence/told.rs`.
"""

from __future__ import annotations

import os
import sys
import unicodedata
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING

from hmz.coganchor.fence import judged as judging
from hmz.coganchor.fence.judged import Kind, Volume, compared

if TYPE_CHECKING:
    import pytest


#: Where a tree is found by its volume too.
VOLUME = "/System/Volumes/Data"

#: Whether this is a Mac, which is asked itself and judges by its own volume.
IS_MAC = sys.platform == "darwin"


def _nfd(name: str) -> str:
    return unicodedata.normalize("NFD", name)


def _nfc(name: str) -> str:
    return unicodedata.normalize("NFC", name)


class Finds(Enum):
    """What a volume takes for one name."""

    #: Every case of it, a sharp s by any of its ways, and each form of an accent, as APFS.
    FOLDED = "folded"
    #: Every case that is one letter for one, and each form of an accent by a table, as HFS+.
    SIMPLY = "simply"
    #: Every case of the letters of ASCII, as what is mounted from elsewhere.
    LETTERS = "letters"
    #: Each form of an accent, as an APFS that tells cases apart.
    CASED = "cased"
    #: That name alone, as what is mounted from elsewhere.
    EXACT = "exact"

    def by(self, name: str) -> str:
        if self is Finds.FOLDED:
            return compared(name, True)
        if self is Finds.SIMPLY:
            parted = "".join(
                _nfd(one) if "\u00c0" <= one <= "\u017f" else one for one in name
            )
            return "".join(self.lower(one) for one in parted)
        if self is Finds.LETTERS:
            return "".join(one.lower() if one.isascii() else one for one in name)
        if self is Finds.CASED:
            return compared(name, False)
        return name

    def lower(self, one: str) -> str:
        """A letter in the one case that it finds both by, where that is one letter too."""
        if self is Finds.FOLDED:
            folded = one != "\u1e9e"
        elif self is Finds.SIMPLY:
            folded = (
                "A" <= one <= "Z"
                or "\u00c0" <= one <= "\u017f"
                or "\u0391" <= one <= "\u03a9"
                or "\u0401" <= one <= "\u042f"
            )
        elif self is Finds.LETTERS:
            folded = one.isascii()
        else:
            folded = False
        low = one.lower()
        return low if folded and len(low) == 1 else one

    @property
    def kind(self) -> Kind:
        if self in (Finds.FOLDED, Finds.CASED):
            return Kind.APFS
        if self is Finds.SIMPLY:
            return Kind.HFS
        return Kind.OTHER


def beneath(path: str, root: str) -> bool:
    """Whether `path` is `root`, or beneath it, by the very names of both."""
    root = root.rstrip("/")
    return path.startswith(root) and (len(path) == len(root) or path[len(root)] == "/")


@dataclass
class Disk:
    """A directory of this machine, named as `realpath` names it, as a Mac would have it."""

    root: str
    folds: bool | None
    finds: Finds
    names: dict[str, dict[str, str]] = field(default_factory=dict[str, dict[str, str]])
    known: dict[str, str | None] = field(default_factory=dict[str, str | None])

    def asks(self) -> bool:
        return True

    def _has(self, at: str, name: str) -> str | None:
        """The name that the directory `at` has for what it finds by `name`."""
        if at not in self.names:
            try:
                entries = [one.name for one in Path(at).iterdir()]
            except OSError:
                entries = []
            self.names[at] = {self.finds.by(one): one for one in entries}
        return self.names[at].get(self.finds.by(name))

    def found(self, at: str) -> str | None:
        if at not in self.known:
            self.known[at] = self._found(at)
        return self.known[at]

    def _found(self, at: str) -> str | None:
        names = [one for one in at.split("/") if one]
        way = [one for one in VOLUME.split("/") if one]

        def same(one: str, other: str) -> bool:
            return Finds.FOLDED.by(one) == Finds.FOLDED.by(other)

        if names and same(names[0], way[0]):
            of = min(len(names), len(way))
            if not all(
                same(one, other) for one, other in zip(names, way, strict=False)
            ):
                return None
            if len(names) <= len(way):
                return "/" + "/".join(way[:of])
            names = names[of:]
        here = "/" + "/".join(names)
        if not beneath(here, self.root):
            real = os.path.realpath(here)
            return here if real == here and Path(here).is_dir() else None
        is_ = self.root
        for name in here[len(self.root) :].split("/"):
            if not name:
                continue
            own = self._has(is_, name)
            if own is None:
                return None
            is_ = f"{is_}/{own}"
            if Path(is_).is_symlink() or not Path(is_).is_dir():
                return None
        return is_

    def named(self, at: str) -> str | None:
        within, name = os.path.split(at)
        if not beneath(at, self.root) or not name:
            return None
        return self._has(within, name)

    def volume(self, at: str) -> Volume:
        if beneath(at, self.root):
            return Volume(folds=self.folds, kind=self.finds.kind)
        return Volume(folds=True, kind=Kind.APFS)


def put(monkeypatch: pytest.MonkeyPatch, disk: Disk) -> None:
    """Has `disk` say what the system says of paths, but on a Mac, which is asked itself."""
    if not IS_MAC:
        monkeypatch.setattr(judging, "_SYSTEM", disk)
