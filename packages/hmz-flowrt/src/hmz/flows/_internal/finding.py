"""Where a flow a script names is on this machine, found with no daemon to ask.

As the daemon finds one, but for what it alone fetches or unpacks. Nothing found is imported.
"""

from __future__ import annotations

import lzma
import os
import re
import tarfile
import tomllib
import zipfile
import zlib
from pathlib import Path
from typing import TYPE_CHECKING

from hmz.flows.errors import FlowDefinitionError, FlowNotFound

from .link import NoDaemonError
from .manifests import FILE, Manifest, loads, read
from .refs import PATH, VERSE

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

    from .refs import Ref

__all__ = ["found"]

#: The files a flow may come as, by the end of their names.
_ARCHIVES = (".zip", ".tar", ".tar.gz", ".tgz", ".tar.xz")
#: The most bytes read of the `hmz.toml` in one.
_MOST = 1 << 20
#: Humanize's own flowverse, and the two that hold a user's own flows.
_OFFICIAL = "official"
_LOCAL = "local"
_USER = "user"
#: What a flowverse may be called.
_VERSES = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\Z")


def found(said: Ref, ref: str, asking: str | None) -> tuple[Path, str]:
    """The directory of the flow a ref names, and the key of the entry point meant.

    Args:
      said: The ref, read; no relative one, and a path in it whole.
      ref: The same as it was written, for a refusal.
      asking: The directory of the flow asking, or None where none is.

    Raises:
      FlowNotFound: It names no flow, or several entry points of one.
      FlowDefinitionError: What it names cannot be read as a flow.
      NoDaemonError: It is of a repository, or in an archive.
    """
    if said.url is not None:
        raise NoDaemonError(
            "only the daemon fetches a flow of a repository, so a script cannot read what "
            "one declares"
        )
    at = (
        _at(said.where, ref)
        if said.where.startswith(PATH)
        else _kept(said.where, ref, asking)
    )
    if not at.is_dir():
        raise NoDaemonError(
            f"{ref}: {at} is an archive, which only the daemon unpacks, so a script cannot "
            "read what it declares"
        )
    manifest = read(at)
    keys = list(manifest.entries)
    if said.sub or len(keys) == 1:
        return at, said.sub or keys[0]
    raise FlowNotFound(
        f"{ref}: {manifest.id} has {len(keys)} entry points, {', '.join(keys)}; name one as "
        f"{manifest.id}:<key>"
    )


def _at(where: str, ref: str) -> Path:
    at = Path(where)
    if at.is_dir() or (at.is_file() and _archived(at)):
        return at
    raise FlowNotFound(f"{ref}: there is no flow at {where}")


def _kept(name: str, ref: str, asking: str | None) -> Path:
    """The flow of a name, in the places flows are kept in, the nearest first."""
    verse, _, flow = name.removeprefix(VERSE).rpartition("/")
    if name.startswith(VERSE):
        at = _within(_holds(verse), flow)
    else:
        at = None if asking is None else _beside(Path(asking), flow)
        for one in _nearest():
            at = at or _within(_holds(one), flow)
    if at is not None:
        return at
    own = not verse and _within(_holds(_LOCAL), flow) is not None
    hint = f"; the workspace's own is {VERSE}{_LOCAL}/{flow}" if own else ""
    raise FlowNotFound(f"{ref}: no flow is called {name!r}{hint}")


def _beside(asking: Path, flow: str) -> Path | None:
    """The flow of an id where the flow asking is kept, or beside one that is kept nowhere."""
    at = next((one for one in (asking, *asking.parents) if _id(one) is not None), None)
    if at is None:
        return None
    for one in (_LOCAL, *_nearest()):
        holds = _holds(one)
        if at.is_relative_to(os.path.realpath(holds)):
            return _within(holds, flow)
    each = (one for one in _children(at.parent) if (one / FILE).is_file())
    return next((one for one in each if _id(one) == flow), None)


def _nearest() -> list[str]:
    """The flowverses a bare name is looked for in: those that are named by a ref first."""
    named = {
        re.sub(_ENDS, "", at.name)
        for mine in (_USER, _LOCAL)
        for at in _entries(_holds(mine))
        if _refers(at)
    }
    there = {one.name for one in _children(_data() / "flowverses") if one.is_dir()}
    own = {_OFFICIAL, _LOCAL, _USER}
    every = [sorted(named - own), sorted(there - named - own)]
    return [
        _USER,
        _OFFICIAL,
        *(one for some in every for one in some if _VERSES.match(one)),
    ]


_ENDS = re.compile(rf"({'|'.join(map(re.escape, _ARCHIVES))})\Z", re.IGNORECASE)


def _data() -> Path:
    said = Path(os.environ.get("XDG_DATA_HOME", ""))
    return (said if said.is_absolute() else Path.home() / ".local/share") / "hmz"


def _holds(verse: str) -> Path:
    """The directory that keeps the flows of a flowverse there are to run."""
    if verse == _LOCAL:
        return Path.cwd() / ".hmz/flows"
    if verse == _USER:
        return _data() / "flows"
    return _data() / "flowverses" / verse / "installed"


def _within(root: Path, flow: str) -> Path | None:
    return next((at for at in _entries(root) if _id(at) == flow), None)


def _children(at: Path) -> list[Path]:
    try:
        return sorted(
            one for one in at.iterdir() if not one.name.startswith((".", "_"))
        )
    except OSError:
        return []


def _archived(at: Path) -> bool:
    return at.name.lower().endswith(_ARCHIVES)


def _entries(root: Path) -> Iterator[Path]:
    """Every directory holding an `hmz.toml` at any depth of one, and every archive.

    Nothing below one is looked at, what several links lead to is found once, and a link out of
    `root` is followed only to such a directory.
    """
    real = os.path.realpath(root)
    seen = {real}

    def walk(at: Path) -> Iterator[Path]:
        for one in _children(at):
            leads = os.path.realpath(one)
            if leads in seen:
                continue
            holds = (one / FILE).is_file()
            if holds or (one.is_file() and _archived(one)):
                seen.add(leads)
                yield one
            elif one.is_dir() and Path(leads).is_relative_to(real):
                seen.add(leads)
                yield from walk(one)

    return walk(root)


def _id(at: Path) -> str | None:
    """The id of the flow at a place, or None where there is none that can be read."""
    try:
        said = read(at) if at.is_dir() else _peeked(at)
    except FlowDefinitionError:
        return None
    return None if said is None else said.id


def _refers(at: Path) -> bool:
    """Whether an entry is a ref to a flowverse."""
    try:
        text = (at / FILE).read_text("utf-8") if at.is_dir() else _told(at)
        said = tomllib.loads(text or "")
    except (OSError, ValueError):
        return False
    match said:
        case {"type": "ref", "ref": {"of": "flowverse"}}:
            return True
        case _:
            return False


def _peeked(at: Path) -> Manifest | None:
    text = _told(at)
    return None if text is None else loads(text, at)


def _told(at: Path) -> str | None:
    """The text of the `hmz.toml` of an archive, or None where none can be read of it."""
    try:
        if at.name.lower().endswith(".zip"):
            with zipfile.ZipFile(at) as held:
                name = _own(held.namelist())
                return None if name is None else held.open(name).read(_MOST).decode()
        with tarfile.open(at) as held:
            name = _own(held.getnames())
            member = None if name is None else held.extractfile(name)
            return None if member is None else member.read(_MOST).decode()
    except (
        *(OSError, EOFError, ValueError, KeyError, RuntimeError),
        *(tarfile.TarError, zipfile.BadZipFile, zlib.error, lzma.LZMAError),
    ):
        return None


def _own(names: Iterable[str]) -> str | None:
    """Which member is the archive's own `hmz.toml`: at its root, or in its one directory."""
    parts = {
        tuple(p for p in one.split("/") if p not in ("", ".")): one for one in names
    }
    if (FILE,) in parts:
        return parts[FILE,]
    tops = {
        one[0] for one in parts if one and one[0] != "__MACOSX" and one[0][0] != "."
    }
    return parts.get((tops.pop(), FILE)) if len(tops) == 1 else None
