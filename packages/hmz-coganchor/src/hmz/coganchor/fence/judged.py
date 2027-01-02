"""A path as the system judges it, and what such paths are compared by.

A Mac finds one thing by many paths: by any case of a name and either form of its accents, by
the volume it is on, and by its number. It judges a program by one of them. So a path is turned
into that one where it comes in, and :class:`Judged` is what each comparison takes. On every
other system a path is judged as it is said.

The twin of `packages/hmz-coganchor/src/fence/judged.rs`, which the controller judges by: the
two answer alike, and are mended together.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import functools
import os
import sys
import unicodedata
from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING, Final, Protocol

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

__all__ = [
    "EXACT",
    "Judged",
    "Kind",
    "Levels",
    "System",
    "Volume",
    "asks",
    "compared",
    "folded",
    "taken",
]

#: Where a Mac has each thing by its number.
NUMBERS: Final = "/.vol/"


class Kind(Enum):
    """What a volume is of, as far as that says what it takes for one."""

    #: Each form of an accent is one.
    APFS = "apfs"
    #: The same, by a table of its own, which knows no letter that is newer.
    HFS = "hfs"
    #: Nobody knows whether two forms of an accent are one.
    OTHER = "other"

    @classmethod
    def named(cls, name: bytes) -> Kind:
        """By the name that a Mac has for what a volume is of, which ends in NUL."""
        name = name.split(b"\0", 1)[0]
        return {b"apfs": cls.APFS, b"hfs": cls.HFS}.get(name, cls.OTHER)


@dataclass(frozen=True, slots=True)
class Volume:
    """What is known of how a volume compares names.

    Where that is not enough to tell, a rule that keeps is of every name that may be one with
    its own, and a grant of none but its own.
    """

    #: Whether it finds a name in any case, where it says.
    folds: bool | None
    kind: Kind


#: One that takes no two names for one.
EXACT: Final = Volume(folds=False, kind=Kind.OTHER)


class System(Protocol):
    """What this machine says of its paths; a test puts a stand-in in its place."""

    def asks(self) -> bool:
        """Whether it has a thing by more paths than one, and judges it by one of them."""
        ...

    def found(self, at: str) -> str | None:
        """The path it judges the directory `at` by; None where that is not known."""
        ...

    def named(self, at: str) -> str | None:
        """The name that the directory of `at`, with no link on the way, has for it."""
        ...

    def volume(self, at: str) -> Volume:
        """What is known of the volume that the directory `at` is on."""
        ...


@dataclass(eq=False, slots=True)
class Judged:
    """An absolute path as the system judges it, no link of it followed.

    Two are equal where they are of one thing, or would be of one that is not there yet.
    """

    said: str
    at: str = ""
    #: `at`, each name as its volume compares it with another.
    key: str = ""
    #: How much of `at` is there, by the names it has there.
    there: int = 0
    #: The volume of what is not there yet.
    volume: Volume = EXACT
    #: Whether the system said by what path it judges it.
    is_told: bool = True
    #: Whether it is of this machine, and this one asks.
    is_asked: bool = False
    _depth: int = field(default=-1, repr=False)

    @classmethod
    def of(cls, said: str) -> Judged:
        """An absolute path of this machine, with no `..` in it.

        Of the directories of it that are there the system is asked; what is beneath them
        stays as it is said.
        """
        if not asks():
            return cls.elsewhere(said)
        return _asked(said)

    @classmethod
    def elsewhere(cls, said: str) -> Judged:
        """One of another machine, which alone knows by what other paths it finds anything."""
        return cls(said=said, at=said, key=said, there=len(said))

    def push(self, name: str, folds: bool | None) -> None:  # noqa: FBT001 -- as the Rust has it
        """Puts a name beneath it, of a volume that `folds` names, or does not say."""
        self.at += "/" + name
        self.key += "/" + compared(name, folds)

    def join(self, rest: str) -> Judged:
        """`rest` beneath it, of which nothing is asked."""
        volume = _SYSTEM.volume(self.at) if self.is_asked else EXACT

        def named(at: str) -> str:
            return f"{at.rstrip('/')}/{rest}"

        key = compared(rest, volume.folds) if self.is_asked else rest
        return Judged(
            said=named(self.said),
            at=named(self.at),
            key=f"{self.key.rstrip('/')}/{key}",
            there=self.there,
            volume=volume,
            is_told=self.is_told,
            is_asked=self.is_asked,
        )

    def is_under(self, root: Judged) -> bool:
        """Whether it is `root`, or beneath it."""
        return _holds(root.key, self.key)

    def is_granted_by(self, root: Judged) -> bool:
        """Whether it is surely `root`, or beneath it, as a grant of that has to be one of it.

        Two names that are both there are one only where they are the same. Of the others it
        is sure where the volume of what is not there is known to take them for one; where
        that does not fold names, one that is there and one that is not are two.
        """
        if not self.is_under(root):
            return False

        def folding(volume: Volume) -> Volume | None:
            return volume if volume.folds is True else None

        for (one, is_there), (other, is_other_there) in zip(
            root.names(), self.names(), strict=False
        ):
            if one == other:
                continue
            if is_there and is_other_there:
                return False
            if not is_there and not is_other_there:
                volume = root.volume if self.volume == root.volume else None
            elif not is_there:
                volume = folding(root.volume)
            else:
                volume = folding(self.volume)
            if volume is None or plainly(one, volume) != plainly(other, volume):
                return False
        return True

    def is_surely(self, other: Judged) -> bool:
        """Whether it is surely `other` itself."""
        return self.depth() == other.depth() and self.is_granted_by(other)

    def names(self) -> Iterator[tuple[str, bool]]:
        """Each name of it, and whether that is there."""
        end = 0
        for name in self.at.split("/"):
            end += len(name) + 1
            if name:
                yield name, end <= self.there + 1

    def depth(self) -> int:
        """How many names deep it is."""
        if self._depth < 0:
            self._depth = sum(1 for one in self.key.split("/") if one)
        return self._depth

    def way(self) -> list[Judged]:
        """Where it came in by way of a volume the system does not judge it on.

        As a Mac's users are found at `/System/Volumes/Data/Users` and judged at `/Users`:
        that volume and each directory above it but `/`. What is carved out there holds what
        is asked for by way of it.
        """
        names = [one for one in self.said.split("/") if one]

        def is_(at: int, name: str) -> bool:
            return at < len(names) and compared(names[at], folds=True) == name

        if not (
            self.is_asked and len(names) > 3 and is_(0, "system") and is_(1, "volumes")  # noqa: PLR2004
        ):
            return []
        way = [Judged.of("/" + "/".join(names[:to])) for to in range(1, 4)]
        return [] if self.is_under(way[-1]) else way

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Judged) and self.key == other.key

    def __hash__(self) -> int:
        return hash(self.key)


def _asked(said: str) -> Judged:
    parts = [one for one in said.split("/") if one]
    found: str | None = None
    rest: list[str] = parts
    for cut in range(len(parts), -1, -1):
        at = "/" + "/".join(parts[:cut])
        if (found := _SYSTEM.found(at)) is not None:
            rest = parts[cut:]
            break
    if found is None:
        found, rest = "/", parts
    asked = "/" + "/".join(parts[: len(parts) - len(rest)])
    is_ = Judged(
        said=said, at="", key="", is_told=_is_one(found, said, asked), is_asked=True
    )
    at = "/"
    for name in [one for one in found.split("/") if one]:
        is_.push(name, _SYSTEM.volume(at).folds)
        at = os.path.join(at, name)  # noqa: PTH118
    is_.there = len(is_.at)
    # What is not there yet will be of the volume it is made on.
    if rest:
        is_.volume = _SYSTEM.volume(at)
    folds = is_.volume.folds
    for index, name in enumerate(rest):
        own = _SYSTEM.named(os.path.join(at, name)) if index == 0 else None  # noqa: PTH118
        if own is not None and compared(own, folds) != compared(name, folds):
            own = None
        is_.push(own if own is not None else name, folds)
        if own is not None:
            is_.there = len(is_.at)
    if not is_.at:
        is_.at, is_.key = "/", "/"
    is_.is_told = is_.is_told and not is_.at.startswith(NUMBERS)
    return is_


@dataclass(slots=True)
class Levels:
    """What the levels of a fence are read off: its paths, each judged once.

    Each path, whether it grants, and the level it gives or holds to: nothing, reading or
    writing. The shallowest first, and at one depth a carve-out before a grant.
    """

    over: list[tuple[Judged, bool, int]]

    @classmethod
    def of(
        cls,
        deny: Iterable[Judged],
        keep: Iterable[Judged],
        read: Iterable[Judged],
        write: Iterable[Judged],
    ) -> Levels:
        """Of what is kept out of reach and kept to reading, and granted to read and write."""
        over = [
            (root, grants, level)
            for roots, grants, level in (
                (deny, False, 0),
                (keep, False, 1),
                (read, True, 1),
                (write, True, 2),
            )
            for root in roots
        ]
        over.sort(key=lambda one: (one[0].depth(), one[1]))
        return cls(over)

    def _add(self, one: tuple[Judged, bool, int]) -> None:
        place = (one[0].depth(), one[1])
        at = len(self.over)
        for index, (is_, grants, _) in enumerate(self.over):
            if (is_.depth(), grants) > place:
                at = index
                break
        self.over.insert(at, one)

    def grant(self, root: Judged, level: int) -> None:
        """Grants `root` to `level`."""
        self._add((root, True, level))

    def carve(self, root: Judged, level: int) -> None:
        """Carves `root` out, held to `level`."""
        self._add((root, False, level))

    def writes(self, path: Judged) -> bool:
        """Whether `path` is surely itself granted to write."""
        return any(
            grants and level == 2 and path.is_surely(is_)  # noqa: PLR2004
            for is_, grants, level in self.over
        )

    def rank(self, path: Judged) -> int:
        """The level of `path`: 0 for nothing, 1 for reading and 2 for writing.

        By the paths it is at or beneath, the shallowest first, each grant raising it and each
        carve-out holding it down. Nothing, once anything is carved out, where the system does
        not say by what it judges that or `path`.
        """
        if any(
            not (path.is_told and cut.is_told)
            for cut, grants, _ in self.over
            if not grants
        ):
            return 0
        return _read(
            (
                one
                for one in self.over
                if (path.is_granted_by(one[0]) if one[1] else path.is_under(one[0]))
            ),
            0,
        )

    def most(self, path: Judged) -> int:
        """The most that `path` may be had at, where what it is asked of knows no other name.

        No carve-out holds it down but one that is surely of it. What is to have less than
        this is carved out itself.
        """
        return _read((one for one in self.over if path.is_granted_by(one[0])), 0)

    def asked(self, path: Judged) -> int:
        """The level of `path` for who asks for it by that path.

        What came by way of a volume is held to what is carved out on that way too
        (:meth:`Judged.way`), but beneath a grant that is said by that way itself.
        """
        is_, way = self.rank(path), path.way()
        if not way:
            return is_
        by = compared(path.said, folds=True)
        over = [
            (root, grants, level)
            for root, grants, level in self.over
            if root in way
            or (
                grants
                and path.is_granted_by(root)
                and _holds(compared(root.said, folds=True), by)
            )
        ]

        def depth(one: str) -> int:
            return sum(1 for name in one.split("/") if name)

        over.sort(key=lambda one: (depth(one[0].said), one[1]))
        return min(is_, _read(iter(over), 2))

    def allows(self, path: Judged, *, write: bool) -> bool:
        """Whether :meth:`rank` is at least reading, or writing where `write`."""
        return self.rank(path) >= (2 if write else 1)


def _read(over: Iterable[tuple[Judged, bool, int]], level: int) -> int:
    """The level that is left of `level` once each of `over` is read, in order."""
    for _, grants, given in over:
        level = max(level, given) if grants else min(level, given)
    return level


def folded(path: str) -> str:
    """A path as a Mac may take it for another, where that is all there is to tell by.

    With the names of it in one case and one form, and not by way of the volume of its users.
    """
    return taken(path, folds=True)


def taken(path: str, *, folds: bool) -> str:
    """The same, its names in one case only where the volume `folds` them."""
    users = "/system/volumes/data"
    path = compared(path, folds)
    if _ascii_lower(path[: len(users)]) != users:
        return path
    rest = path[len(users) :]
    if not rest:
        return "/"
    return rest if rest.startswith("/") else path


def _ascii_lower(name: str) -> str:
    return "".join(one.lower() if one.isascii() else one for one in name)


def _nfd(name: str) -> str:
    return unicodedata.normalize("NFD", name)


def plainly(name: str, volume: Volume) -> str:
    """A name as a volume surely has it: two that come to one are one there.

    An APFS that folds names has in one case what has had one other case since before there
    was any; of others that is known of the letters of ASCII alone.
    """
    is_folded = volume.folds is True
    if name.isascii():
        return name.lower() if is_folded else name
    if volume.kind is Kind.APFS:
        name = _nfd(name)
    elif volume.kind is Kind.HFS:
        name = _parted(name)
    if not is_folded:
        return name
    if volume.kind is not Kind.APFS:
        return _ascii_lower(name)

    def lower(one: str) -> str:
        low = one.lower()
        if len(low) == 1 and ord(one) < 0x530 and one.casefold() == low:  # noqa: PLR2004
            return low
        return one

    return "".join(lower(one) for one in name)


def _parted(name: str) -> str:
    """A name with its accents apart, of the letters that HFS+ has had apart in each table."""
    cyrillic = (
        "\u0401\u0403\u0407\u040c\u040e\u0419\u0439\u0451\u0453\u0457\u045c\u045e"
    )
    return "".join(
        _nfd(one)
        if "\u00c0" <= one <= "\u017f"
        or one in cyrillic
        or "\u304c" <= one <= "\u30fe"
        or "\uac00" <= one <= "\ud7a3"
        else one
        for one in name
    )


def compared(name: str, folds: bool | None) -> str:  # noqa: FBT001 -- as the Rust has it
    """A name as a volume compares it with another.

    With its accents in one form, and, but where the volume says that it does not fold names,
    in one case.
    """
    if name.isascii():
        return name if folds is False else name.lower()
    name = _nfd(name)
    return name if folds is False else _nfd(name.casefold())


def _holds(root: str, path: str) -> bool:
    """Whether `path` is `root`, or beneath it, both by names that are compared as they are."""
    root = root.rstrip("/")
    return path.startswith(root) and (len(path) == len(root) or path[len(root)] == "/")


def _is_one(found: str, said: str, asked: str) -> bool:
    """Whether what the system said of `asked`, the part of `said` it found, may be of it."""
    return found.startswith("/") and (
        _is_numbered(said) or folded(asked) == folded(found)
    )


def _is_numbered(path: str) -> bool:
    """Whether `path` is by way of the directory a Mac has each thing at by its number."""
    return path == NUMBERS.rstrip("/") or path.startswith(NUMBERS)


def asks() -> bool:
    """Whether this system has a thing by more paths than one, and judges it by one of them."""
    return _SYSTEM.asks()


class _Other:
    """A system that judges a path as it is said."""

    def asks(self) -> bool:
        return False

    def found(self, at: str) -> str | None:  # noqa: ARG002
        return None

    def named(self, at: str) -> str | None:  # noqa: ARG002
        return None

    def volume(self, at: str) -> Volume:  # noqa: ARG002
        return EXACT


class _Mac(_Other):
    """What a Mac says of its paths."""

    #: `fcntl`'s `F_GETPATH`, `pathconf`'s `_PC_CASE_SENSITIVE`, and the flags of `open`.
    F_GETPATH: Final = 50
    PC_CASE_SENSITIVE: Final = 11
    O_NOFOLLOW_ANY: Final = getattr(os, "O_NOFOLLOW_ANY", 0x20000000)
    O_SEARCH: Final = getattr(os, "O_SEARCH", 0x40100000)
    MAXPATHLEN: Final = 1024

    def asks(self) -> bool:
        return True

    def found(self, at: str) -> str | None:
        def opened(how: int) -> int | None:
            try:
                return os.open(at, how | self.O_NOFOLLOW_ANY | os.O_CLOEXEC)
            except (OSError, ValueError):
                return None

        fd = opened(self.O_SEARCH | os.O_DIRECTORY)
        # A file by its number alone: to open a pipe or a device is to do something to it.
        if fd is None and _is_numbered(at):
            try:
                import stat

                if stat.S_ISREG(os.lstat(at).st_mode):
                    fd = opened(os.O_RDONLY)
            except (OSError, ValueError):
                fd = None
        if fd is None:
            return None
        try:
            import fcntl

            got = fcntl.fcntl(
                fd, getattr(fcntl, "F_GETPATH", self.F_GETPATH), bytes(self.MAXPATHLEN)
            )
        except OSError:
            return None
        finally:
            os.close(fd)
        return os.fsdecode(got.split(b"\0", 1)[0]) or None

    def named(self, at: str) -> str | None:
        libc = _libc()
        if libc is None:
            return None

        class AttrList(ctypes.Structure):
            _fields_ = (
                ("bitmapcount", ctypes.c_ushort),
                ("reserved", ctypes.c_uint16),
                ("commonattr", ctypes.c_uint32),
                ("volattr", ctypes.c_uint32),
                ("dirattr", ctypes.c_uint32),
                ("fileattr", ctypes.c_uint32),
                ("forkattr", ctypes.c_uint32),
            )

        asked = AttrList(bitmapcount=5, commonattr=0x1)  # ATTR_CMN_NAME
        held = ctypes.create_string_buffer(4 + 8 + 1024)
        getattrlist = libc.getattrlist
        getattrlist.argtypes = (
            ctypes.c_char_p,
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_size_t,
            ctypes.c_uint,
        )
        getattrlist.restype = ctypes.c_int
        try:
            at_ = os.fsencode(at)
        except UnicodeError:
            return None
        if b"\0" in at_:
            return None
        # FSOPT_NOFOLLOW: of the name of a link itself.
        got = getattrlist(at_, ctypes.byref(asked), held, ctypes.sizeof(held), 0x1)
        if got != 0:
            return None
        offset = int.from_bytes(held.raw[4:8], sys.byteorder, signed=True)
        name = held.raw[4 + offset :].split(b"\0", 1)[0]
        try:
            said = name.decode()
        except UnicodeDecodeError:
            return None
        return said if said and "/" not in said else None

    def volume(self, at: str) -> Volume:
        try:
            case = os.pathconf(at, self.PC_CASE_SENSITIVE)
        except (OSError, ValueError):
            case = -1
        folds = {0: True, 1: False}.get(case)
        kind = Kind.OTHER
        libc = _libc()
        if libc is not None:
            # `struct statfs` as a Mac has it with 64-bit inodes: `f_fstypename` is at 72.
            seen = ctypes.create_string_buffer(4096)
            statfs = getattr(libc, "statfs$INODE64" if _is_intel() else "statfs", None)
            if statfs is not None:
                statfs.argtypes = (ctypes.c_char_p, ctypes.c_void_p)
                statfs.restype = ctypes.c_int
            at_ = os.fsencode(at)
            if statfs is not None and b"\0" not in at_ and statfs(at_, seen) == 0:
                kind = Kind.named(seen.raw[72:88])
        return Volume(folds=folds, kind=kind)


def _is_intel() -> bool:
    import platform

    return platform.machine() == "x86_64"


@functools.cache
def _libc() -> ctypes.CDLL | None:
    name = ctypes.util.find_library("c")
    return ctypes.CDLL(name, use_errno=True) if name else None


#: What is asked, which a test may put a stand-in in place of.
_SYSTEM: System = _Mac() if sys.platform == "darwin" else _Other()
