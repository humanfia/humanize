"""A fence's rules hold a path by any name of it, as a Mac judges a program by one of them.

What a Mac says of a tree is put in its place by a stand-in on any system (:class:`Disk`): a
directory of this machine whose names are found as a volume of each kind finds them, and by
the volume of a Mac's users too. Rules said by any names of their paths come to what they
come to as the disk has those, in :meth:`Fence.level` and in what Humanize reads and writes
for an agent outside its fence (:meth:`Fence.outside`). On a Mac the same is asked of its own
volume.

The twin of `packages/hmz-coganchor/src/fence/alike.rs` and `told.rs`, which ask the same of
the controller and of the profile it draws.
"""

from __future__ import annotations

import os
import random
import sys
import unicodedata
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

import pytest

from hmz.coganchor import fence as fencing
from hmz.coganchor.fence import Fence
from hmz.coganchor.fence import judged as judging
from hmz.coganchor.fence.judged import Judged, Kind, Volume, compared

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


def _beneath(path: str, root: str) -> bool:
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
        if not _beneath(here, self.root):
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
        if not _beneath(at, self.root) or not name:
            return None
        return self._has(within, name)

    def volume(self, at: str) -> Volume:
        if _beneath(at, self.root):
            return Volume(folds=self.folds, kind=self.finds.kind)
        return Volume(folds=True, kind=Kind.APFS)


#: Names of which no two are one on any volume, though some are near.
NAMES = (
    "Code",
    "src",
    "Caf\u00e9",
    "Cafe",
    "Stra\u00dfe",
    "ix",
    "\u0131x",
    "\u00c5ngstrom",
)

#: A volume: what it says of folding, what it finds names by, and names near to others.
VOLUMES: tuple[tuple[bool | None, Finds, tuple[str, ...]], ...] = (
    (True, Finds.FOLDED, ()),
    (False, Finds.CASED, ("code", "CAF\u00c9", "Strasse", "IX")),
    (None, Finds.CASED, ("code", "CAF\u00c9", "Strasse", "IX")),
    (True, Finds.SIMPLY, ("Strasse", "\u01f7x", "\u01bfx", "\u212bngstrom")),
    (True, Finds.LETTERS, ("Strasse", "Cafe\u0301", "\u00e5ngstrom")),
    (False, Finds.EXACT, ("code", "Cafe\u0301")),
)


@dataclass
class Said:
    """What is drawn, by the names one saying of it has."""

    rules: list[tuple[str, str]]
    work: str
    home: str
    second: str
    #: What a CLI writes whatever the rules.
    state: str

    def lies(self, rule: str) -> str:
        head, _, rest = rule.partition("/")
        rest = f"/{rest}" if rest else ""
        if head == ".":
            return self.work + rest
        if head == "~":
            return self.home + rest
        return rule

    def by_the_ways_of(self, other: Said) -> Said:
        """The same by the volume, each path of it that `other` has so."""

        def by(plain: str, said: str) -> str:
            is_by = said.startswith(VOLUME) and not plain.startswith(VOLUME)
            return f"{VOLUME if is_by else ''}{plain}"

        return Said(
            rules=[
                (by(plain, said), access)
                for (plain, access), (said, _) in zip(
                    self.rules, other.rules, strict=True
                )
            ],
            work=by(self.work, other.work),
            home=by(self.home, other.home),
            second=by(self.second, other.second),
            state=by(self.state, other.state),
        )


_RANK = {"none": 0, "read": 1, "write": 2}


class Plainly:
    """What rules come to by the names on disk alone, which nothing that judges has a part in."""

    def __init__(self, plain: Said, said: Said) -> None:
        self.plain = plain

        def laid(of: bool) -> list[tuple[str, str, int]]:
            held: list[tuple[str, str, int]] = []
            for (path, access), (by, _) in zip(plain.rules, said.rules, strict=True):
                if of or not path.startswith("."):
                    path_of = plain.lies(path)
                    held = [one for one in held if not _beneath(one[0], path_of)]
                    held.append((path_of, said.lies(by), _RANK[access]))
            return held

        self.laid, homed = laid(True), laid(False)
        self.written: list[str] = []
        if _over(self.laid, plain.work)[1] == 2:
            self.written.append(plain.work)
        if _over(self.laid, plain.home)[1] == 2 and _over(homed, plain.home)[1] == 2:
            self.written.append("/")
        self.is_work_by_volume = said.work.startswith(VOLUME)

    def level(self, at: str) -> int | None:
        """What a path may be had as: None where a CLI's state, or a second directory, says so."""
        path, level = _over(self.laid, at)
        state = self.plain.state
        kept = level == 0 and path != state and _beneath(path, state)
        if _beneath(at, self.plain.second) or (_beneath(at, state) and not kept):
            return None
        written = any(
            _beneath(at, one) and len(one) >= len(path) for one in self.written
        )
        return 2 if written else level

    def by_volume(self, at: str) -> int | None:
        """And where it is asked for by its volume: no more than the rules on the way give."""
        now = _over(self.laid, "/")[1]
        if "/" in self.written:
            now = 2
        most = 2
        for way in ("/System", "/System/Volumes", VOLUME):
            found = next((one for one in self.laid if one[0] == way), None)
            if found is None:
                continue
            level = found[2]
            if level < now:
                most = min(level, most)
            elif level > now:
                most = max(level, most)
            now = level
        for path, said, level in self.laid:
            if (
                len(said) > len(VOLUME)
                and said.startswith(VOLUME)
                and _beneath(at, path)
            ):
                most = max(most, level)
        if (
            self.is_work_by_volume
            and self.plain.work in self.written
            and _beneath(at, self.plain.work)
        ):
            most = 2
        level = self.level(at)
        return None if level is None else min(level, most)


def _over(laid: list[tuple[str, str, int]], at: str) -> tuple[str, int]:
    over = [one for one in laid if _beneath(at, one[0])]
    if not over:
        return "", 0
    deepest = max(over, key=lambda one: len(one[0]))
    return deepest[0], deepest[2]


class World:
    """A tree, some of whose paths are there, and where a session is placed in it."""

    def __init__(
        self, root: Path, pick: random.Random, *, volume: int | None = None
    ) -> None:
        self.root = str(root)
        chosen = 0 if IS_MAC or pick.randrange(2) == 0 else pick.randrange(len(VOLUMES))
        self.volume = VOLUMES[chosen if volume is None else volume]
        folds, finds, near = self.volume
        names = (*NAMES, *near)
        self.paths: dict[str, bool] = {}
        for _ in range(10):
            at, is_there = "", True
            for _ in range(pick.randrange(4) + 1):
                at = f"{at}/{pick.choice(names)}"
                is_new = at not in self.paths
                if is_new:
                    self.paths[at] = is_there and pick.randrange(3) != 0
                is_there = self.paths[at]
                if is_there and is_new:
                    Path(self.root + at).mkdir()
        every = sorted(self.paths)
        self.work, self.home, self.second = (pick.choice(every) for _ in range(3))
        # Some of it is files.
        for one in every:
            last = not any(other != one and _beneath(other, one) for other in every)
            if (
                self.paths[one]
                and last
                and one not in (self.work, self.home, self.second)
                and pick.randrange(2) == 0
            ):
                Path(self.root + one).rmdir()
                Path(self.root + one).write_text("held")
        self.disk = Disk(self.root, folds, finds)

    def folds(self) -> bool:
        return self.volume[1] not in (Finds.CASED, Finds.EXACT)

    def is_known(self) -> bool:
        """Whether all that it takes for one is told apart from what it does not."""
        return (self.volume[0], self.volume[1]) in (
            (True, Finds.FOLDED),
            (False, Finds.CASED),
        )

    def at(self, path: str) -> str:
        return self.root + path

    def again(self, pick: random.Random, above: str, names: str) -> str:
        """Names beneath `above` by any others its volume takes for them, and is known to."""
        at, said = above, ""
        for name in names.split("/")[1:]:
            at = f"{at}/{name}"
            sharp = self.paths.get(at) is True and self.volume[1] is Finds.FOLDED
            said += "/" + self.respelled(pick, name, sharp=sharp)
        return said

    def respelled(self, pick: random.Random, name: str, *, sharp: bool) -> str:
        said = ""
        for one in name:
            case = pick.randrange(4) if self.folds() else 0
            if case == 1 and one == "\u00df" and sharp:
                said += pick.choice(("ss", "SS", "\u1e9e"))
            elif case == 1 and one in "\u0131\u00df":
                said += one
            elif case == 1:
                said += one.upper()
            elif case == 2:
                said += one.lower()
            else:
                said += one
        if self.volume[1] is not Finds.EXACT:
            said = _nfd(said) if pick.randrange(2) == 0 else _nfc(said)
        finds = self.volume[1]
        return said if finds.by(said) == finds.by(name) else name

    def other(self, pick: random.Random, path: str, *, way: bool) -> str:
        return f"{VOLUME if way else ''}{self.root}{self.again(pick, '', path)}"

    def draws(self, pick: random.Random) -> tuple[Said, Said]:
        """A random set of rules, each on a path as on disk, and the same said anyhow."""
        rules: tuple[list[tuple[str, str]], list[tuple[str, str]]] = ([], [])

        def add(access: str, plain: str, other: str) -> None:
            rules[0].append((plain, access))
            rules[1].append((other, access))

        preset = pick.choice(
            (
                (("/", "read"),),
                (("/", "read"), (".", "write")),
                (("/", "write"),),
                (("/", "none"), (".", "write")),
            )
        )
        for path, access in preset:
            add(access, path, path)
        every = sorted(self.paths)
        for _ in range(pick.randrange(5) + 1):
            access = pick.choice(("none", "read", "write"))
            path = pick.choice(every)
            at = pick.randrange(12)
            if at == 0:
                way = pick.choice(("/System", "/System/Volumes", VOLUME))
                add(access, way, way)
            elif at == 1:
                add(access, "~", "~")
            elif at <= 4:
                anchor, of = ("~", self.home) if at == 2 else (".", self.work)
                rest = path[len(of) :] if _beneath(path, of) and path != of else "/src"
                add(access, f"{anchor}{rest}", f"{anchor}{self.again(pick, of, rest)}")
            else:
                way = pick.randrange(5) == 0
                add(access, self.at(path), self.other(pick, path, way=way))
        state = pick.choice(every)

        def anyhow(path: str) -> str:
            return self.other(pick, path, way=pick.randrange(5) == 0)

        plain = Said(
            rules[0],
            self.at(self.work),
            self.at(self.home),
            self.at(self.second),
            self.at(state),
        )
        other = Said(
            rules[1],
            anyhow(self.work),
            anyhow(self.home),
            anyhow(self.second),
            anyhow(state),
        )
        return plain, other

    def asked(self) -> list[str]:
        """What is asked of a fence: each path of the tree, and one beneath it, as on disk."""
        beneath = [f"{one}/src" for one in (self.work, self.home, self.second)]
        return sorted(
            {one for path in (*self.paths, *beneath) for one in (path, f"{path}/new")}
        )


class Drawn:
    """A fence, judged once for all that is asked of it, as a caller that asks much keeps it."""

    def __init__(self, fence: Fence) -> None:
        self.fence = fence
        self._levels = fence.levels()
        self._read = fence.outside(write=False)
        self._write = fence.outside(write=True)

    def levels(self, at: str) -> tuple[int, int]:
        """What :meth:`Fence.level` and what Humanize acting for the agent give of a path."""
        level = self._levels.asked(Judged.of(os.path.normpath(at)))
        return level, self._read(at) + self._write(at)


def drawn(said: Said) -> Drawn | str:
    try:
        fence = Fence.of(
            rules=said.rules,
            online=True,
            workdir=said.work,
            home=said.home,
            write=(said.state,),
        ).beside(said.second, home=said.home)
    except ValueError as why:
        return str(why)
    return Drawn(fence)


@pytest.fixture
def held(monkeypatch: pytest.MonkeyPatch) -> None:
    """Nothing every fence grants beside the rules is in the tree: no device, no scratch."""
    monkeypatch.setattr(fencing, "_written", lambda: ())
    monkeypatch.setattr(fencing, "_temporary", lambda: ())


def _put(monkeypatch: pytest.MonkeyPatch, disk: Disk) -> None:
    if not IS_MAC:
        monkeypatch.setattr(judging, "_SYSTEM", disk)


def counted(
    root: Path, monkeypatch: pytest.MonkeyPatch, sets: int, seed: int
) -> tuple[int, list[str]]:
    """How much was asked, and what of that was answered otherwise than as on disk."""
    pick = random.Random(seed)  # noqa: S311 -- the same each time
    asked, wrong = 0, list[str]()
    for world_at in range(sets // 20):
        top = root / f"w{seed}-{world_at}"
        top.mkdir()
        world = World(top.resolve(), pick)
        _put(monkeypatch, world.disk)
        for _ in range(20):
            plain, other = world.draws(pick)
            is_, again = drawn(plain), drawn(other)
            if isinstance(is_, str) or isinstance(again, str):
                if isinstance(is_, str) != isinstance(again, str):
                    wrong.append(f"{other}: {again!r}, and {is_!r} as on disk")
                continue
            ways = plain.by_the_ways_of(other)
            by_ways = drawn(ways) if ways != plain else is_
            assert not isinstance(by_ways, str), by_ways
            rules = (Plainly(plain, plain), Plainly(plain, other))
            for path in world.asked():
                at = world.at(path)
                for way in (False, True):
                    volume = VOLUME if way else ""
                    by = world.other(pick, path, way=way)
                    found = (is_.levels(f"{volume}{at}"), again.levels(by))
                    asked += 1
                    for (level, within), plainly in zip(found, rules, strict=True):
                        if way and IS_MAC:
                            continue
                        most = plainly.by_volume(at) if way else plainly.level(at)
                        for name, one in (("level", level), ("within", within)):
                            if most is not None and (
                                one > most or (world.is_known() and one < most)
                            ):
                                wrong.append(
                                    f"{name} of {at}: {one} for {most} by {other}"
                                )
                    want = by_ways.levels(f"{volume}{at}") if way else found[0]
                    if want != found[1]:
                        wrong.append(f"of {by}: {found[1]} for {want} by {other}")
    return asked, wrong


#: How many sets of rules are drawn.
SETS = 240


def test_rules_come_to_what_they_do_as_on_disk_whatever_they_are_said_as(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, held: None
) -> None:
    all_asked, all_wrong = 0, list[str]()
    for seed in range(4):
        asked, wrong = counted(tmp_path, monkeypatch, SETS // 4, seed << 32 | 0x5EED)
        all_asked += asked
        all_wrong += wrong
    first = "\n".join(all_wrong[:5]).replace(str(tmp_path), "")
    assert not all_wrong, f"{len(all_wrong)} of {all_asked}:\n{first}"
    assert all_asked > 5_000


#: What the rules give of each path, whatever each is said as: the work is in `u/code/proj`,
#: and the second directory is `u/ref`. `@` is the tree, and `%` the same by its volume.
GIVEN: tuple[
    tuple[str, tuple[tuple[str, str], ...], tuple[tuple[str, str], ...]], ...
] = (
    (
        "the work is beneath a rule said in another case",
        (("/", "read"), ("@/u", "write"), ("@/u/CODE", "none")),
        (("@/u/code/proj/x", "none"), ("@/u/x", "write")),
    ),
    (
        "the work is beneath a rule said by the volume",
        (("/", "write"), ("%/u/code", "read")),
        (("@/u/code/proj/x", "read"), ("@/u/x", "write")),
    ),
    (
        "the home is kept in another case beneath what is written",
        (("/", "read"), ("@/u", "write"), ("@/U/ME", "none")),
        (("@/elsewhere/x", "read"), ("@/u/me/x", "none")),
    ),
    (
        "a later rule is above the volume, and not above what is on it",
        (("/", "write"), ("%/u/secret", "none"), ("/System", "read")),
        (("@/u/secret/x", "none"),),
    ),
    (
        "an earlier rule is above the volume",
        (("/", "read"), ("/System/Volumes", "none"), ("%/u/secret", "none")),
        (("@/u/secret/x", "none"), ("@/u/x", "read")),
    ),
    (
        "what is asked for by the volume is held by a rule on that",
        (("/", "read"), ("/System/Volumes/Data", "none")),
        (("%/u/x", "none"), ("@/u/x", "read")),
    ),
    (
        "the later of two rules of one path decides",
        (("/", "read"), ("@/u/secret", "none"), ("@/U/SECRET", "write")),
        (("@/u/secret/x", "write"),),
    ),
    (
        "and where that gives less",
        (("/", "read"), ("@/U/SECRET", "write"), ("@/u/secret", "none")),
        (("@/u/secret/x", "none"),),
    ),
    (
        "a file in another case, beside one that is near to it",
        (("/", "read"), ("@/u", "write"), ("@/u/PRIVATE.ini", "none")),
        (
            ("@/u/private.ini", "none"),
            ("@/u/Private.INI", "none"),
            ("@/u/pr\u0131vate.ini", "write"),
        ),
    ),
    (
        "what is given by a name with a sharp s is given by no other, before it is there",
        (("/", "read"), ("@/u/stra\u00dfen", "write")),
        (("@/u/stra\u00dfen/x", "write"), ("@/u/strassen/x", "read")),
    ),
    (
        "nor takes it anything from a rule that keeps the other",
        (
            ("/", "read"),
            ("@/u", "write"),
            ("@/u/stra\u00dfen", "none"),
            ("@/u/strassen", "write"),
        ),
        (("@/u/stra\u00dfen/x", "none"), ("@/u/strassen/x", "write")),
    ),
    (
        "a name that folds to two letters, and is not there yet",
        (("/", "read"), (".", "write"), ("./Stra\u00dfe", "none")),
        (("@/u/code/proj/STRA\u1e9eE/key", "none"), ("@/u/code/proj/strasse", "none")),
    ),
    (
        "a name with many a sharp s, each written in a way of its own",
        (("/", "read"), ("@/u", "write"), ("@/u/ssassbssc\u00dfd", "none")),
        (
            ("@/u/\u00dfassb\u1e9ecSSd/x", "none"),
            ("@/u/SSa\u1e9eb\u00dfc\u00dfd/x", "none"),
            ("@/u/ssasbsscssd/x", "write"),
        ),
    ),
    (
        "accents in either form, of a name that is not there yet",
        (("/", "read"), ("@/u", "write"), ("@/u/caf\u00e9", "none")),
        (
            ("@/u/cafe\u0301/x", "none"),
            ("@/u/CAF\u00c9/x", "none"),
            ("@/u/cafe/x", "write"),
        ),
    ),
    (
        "what every program needs opens nothing that is kept beneath it",
        (("/", "none"), (".", "write"), ("/usr/lib/kept", "none")),
        (("/usr/lib/kept/x", "none"), ("/usr/lib/x", "read"), ("@/u/x", "none")),
    ),
    (
        "the state of a CLI opens nothing that is kept in it",
        (
            ("/", "none"),
            (".", "write"),
            ("@/STATE/kept", "none"),
            ("%/state/kept/given", "read"),
        ),
        (
            ("@/state/x", "write"),
            ("@/state/kept/x", "none"),
            ("@/state/kept/given/x", "read"),
            ("@/u/x", "none"),
        ),
    ),
    (
        "a name near to another is not that one",
        (("/", "read"), ("@/u", "write"), ("@/u/PRIVATE", "none")),
        (("@/u/private/key", "none"), ("@/u/pr\u0131vate/key", "write")),
    ),
)

#: The tree that :data:`GIVEN` is of.
TREE = (
    "u/code/proj",
    "u/me",
    "u/secret",
    "u/ref/kept",
    "u/private",
    "u/pr\u0131vate",
    "u/private.ini",
    "u/pr\u0131vate.ini",
    "elsewhere",
    "state/kept/given",
)


def _tree(root: Path) -> str:
    for one in TREE:
        at = root / one
        if at.suffix:
            at.parent.mkdir(parents=True, exist_ok=True)
            at.write_text("held")
        else:
            at.mkdir(parents=True, exist_ok=True)
    return str(root.resolve())


def _placed(root: str, path: str) -> str:
    return path.replace("%", f"{VOLUME}{root}").replace("@", root)


@pytest.mark.parametrize(
    ("case", "rules", "given"), GIVEN, ids=[one[0] for one in GIVEN]
)
def test_each_rule_is_held_by_any_name_of_its_path(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    held: None,
    case: str,
    rules: tuple[tuple[str, str], ...],
    given: tuple[tuple[str, str], ...],
) -> None:
    root = _tree(tmp_path)
    _put(monkeypatch, Disk(root, folds=True, finds=Finds.FOLDED))
    said = Said(
        rules=[(_placed(root, path), access) for path, access in rules],
        work=f"{root}/u/code/proj",
        home=f"{root}/u/me",
        second=f"{root}/elsewhere/second",
        state=f"{root}/state",
    )
    fence = drawn(said)
    assert not isinstance(fence, str), fence
    for path, level in given:
        at = _placed(root, path)
        assert fence.fence.level(at) == level, f"{case}: {path}"
        assert fence.fence.outside(write=False)(at) == (level != "none"), (
            f"{case}: {path}"
        )
        assert fence.fence.outside(write=True)(at) == (level == "write"), (
            f"{case}: {path}"
        )


@pytest.mark.skipif(IS_MAC, reason="a Mac says where its own numbers are")
def test_what_the_system_does_not_tell_of_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, held: None
) -> None:
    root = _tree(tmp_path)
    _put(monkeypatch, Disk(root, folds=True, finds=Finds.FOLDED))
    with pytest.raises(ValueError, match="does not say where that is"):
        Fence.of(
            rules=[("/", "read"), ("/.vol/1/2", "none")],
            online=True,
            workdir=f"{root}/u/code/proj",
            home=f"{root}/u",
        )
    # Nor is anything reached for an agent outside a fence with such a carve-out.
    fence = Fence(read=("/",), deny=("/.vol/1/2",))
    assert not fence.outside(write=False)(f"{root}/u/x")
    assert fence.level(f"{root}/u/x") == "none"


@pytest.mark.parametrize(
    ("folds", "finds", "names", "is_given"),
    [
        (False, Finds.EXACT, ("caf\u00e9", "cafe\u0301"), False),
        (None, Finds.EXACT, ("caf\u00e9", "cafe\u0301"), False),
        (True, Finds.LETTERS, ("caf\u00e9", "cafe\u0301"), False),
        (True, Finds.LETTERS, ("\u00e9", "\u00c9"), False),
        (True, Finds.LETTERS, ("Caf\u00e9", "cAF\u00e9"), True),
        (True, Finds.SIMPLY, ("\u01f7", "\u01bf"), False),
        (True, Finds.SIMPLY, ("\u212b", "\u00c5"), False),
        (True, Finds.SIMPLY, ("caf\u00e9", "cafe\u0301"), True),
        (True, Finds.SIMPLY, ("Caf\u00e9", "CAF\u00c9"), True),
        (True, Finds.FOLDED, ("cafe\u0301", "caf\u00e9"), True),
        (True, Finds.FOLDED, ("Caf\u00e9", "CAF\u00c9"), True),
        (False, Finds.CASED, ("caf\u00e9", "cafe\u0301"), True),
        (False, Finds.CASED, ("Cafe", "cafe"), False),
    ],
)
def test_what_is_not_there_yet_is_given_by_no_name_that_may_be_another(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    held: None,
    folds: bool | None,
    finds: Finds,
    names: tuple[str, str],
    is_given: bool,
) -> None:
    if IS_MAC:
        pytest.skip("a stand-in's volume, which a Mac has not")
    root = str(tmp_path.resolve())
    _put(monkeypatch, Disk(root, folds=folds, finds=finds))
    given, other = names
    want = "none" if compared(given, folds) == compared(other, folds) else "write"
    fence = Fence.of(
        rules=[("/", "read"), (f"{root}/{given}", "write")],
        online=True,
        workdir=f"{root}/work",
        home=f"{root}/home",
    )
    assert fence.level(f"{root}/{given}/x") == "write"
    assert fence.level(f"{root}/{other}/x") == ("write" if is_given else "read")
    # And one that keeps it keeps the other by any name that may be one with it.
    kept = Fence.of(
        rules=[("/", "write"), (f"{root}/{given}", "none")],
        online=True,
        workdir=f"{root}/work",
        home=f"{root}/home",
    )
    assert kept.level(f"{root}/{given}/x") == "none"
    assert kept.level(f"{root}/{other}/x") == want


def test_a_home_said_otherwise_or_by_a_link_is_held_as_the_one_on_disk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, held: None
) -> None:
    root = _tree(tmp_path)
    _put(monkeypatch, Disk(root, folds=True, finds=Finds.FOLDED))
    (tmp_path / "link").symlink_to(tmp_path / "u")
    rules = [("/", "read"), ("~", "write"), ("~/Secret", "none")]
    kept = (f"{root}/u/secret/key", f"{root}/u/SECRET/key", f"{VOLUME}{root}/u/secret")
    for home in (f"{root}/U", f"{VOLUME}{root}/u", f"{root}/link"):
        fence = Fence.of(
            rules=rules, online=True, workdir=f"{root}/elsewhere", home=home
        )
        for at in kept:
            # What Humanize reads or writes for the agent is judged where its links lead.
            assert not fence.outside(write=False)(at), f"{home}: {at}"
            if not home.endswith("/link"):
                # A rule is of the path it names, which a link leads elsewhere from.
                assert fence.level(at) == "none", f"{home}: {at}"
        assert fence.level(f"{root}/u/me/x") == "write"


def test_judging_changes_nothing_where_a_path_is_one_path() -> None:
    """On Linux a path is judged as it is said, and its level is read as it always was."""
    if IS_MAC:
        pytest.skip("a Mac judges its own paths")
    for said in ("/", "/a/B", "/System/Volumes/Data/a", "/.vol/1/2", "/caf\u00e9"):
        is_ = Judged.of(said)
        assert (is_.at, is_.key, is_.is_told) == (said, said, True)
        assert not is_.way()
    fence = Fence(read=("/home/u",), deny=("/home/u/Secret",))
    assert fence.level("/home/u/secret/x") == "read"
    assert fence.level("/home/u/Secret/x") == "none"


@pytest.mark.skipif(not IS_MAC, reason="what a Mac says of its own volume")
def test_a_macs_own_volume_is_judged_by_the_name_it_has(tmp_path: Path) -> None:
    root = tmp_path.resolve() / "Secret"
    root.mkdir()
    (root / "caf\u00e9").mkdir()
    upper = str(root.parent / "SECRET")
    is_ = Judged.of(upper)
    if os.pathconf(str(root), 11) == 0:  # a volume that folds case
        assert is_.at == str(root)
        assert Judged.of(f"{upper}/CAFE\u0301") == Judged.of(f"{root}/caf\u00e9")
        assert Judged.of(f"{VOLUME}{root}").at == str(root)
