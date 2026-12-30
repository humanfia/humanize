"""Installing an env driver, what it depends on, and removing one.

A driver given by a path, a `git+` URL or an archive's `https://` URL is copied into the
user's drivers, `envdrivers/<id>/` of Humanize's data directory; one a flowverse lists, named
`@<verse>/<id>`, into that flowverse's, `flowverses/<verse>/envdrivers/<id>/` -- beside the flows
installed out of it, and gone with it. Either copy carries a record of what it was installed
from, `.installed.json`, written into it before it is moved into place in one rename, so that
what is there and what it says it is arrive together. A ref given, `of = "env-driver"`, is
followed once, to the driver it names, which has to be one.

What a driver's `dependencies` name is installed by `uv pip install --target` for the Python
Humanize runs on, into `envdrivers/<id>/<digest>/site/` of the cache directory: the digest is
of the requirements and the Python, so one set is installed once however many copies name it,
and a changed set is installed beside the old one. It is installed beside that place and
renamed into it, so that two installs at once never leave half of one. :func:`site` says
where it is, for the process a driver runs in to put first on its path.

Nothing here imports a driver.
"""

from __future__ import annotations

import contextlib
import hashlib
import platform
import shutil
import tempfile
from pathlib import Path

from hmz.model.verses import plain
from hmz.places import cache
from hmz.runtime.flowing.manifest import (
    EnvDriver,
    HarnessDriver,
    ManifestError,
    Ref,
    Source,
    followed,
    opened,
    read,
    source,
)

from .finding import (
    DIRECTORIES,
    RECORD,
    Driver,
    Installed,
    check_copy,
    check_storage,
    drivers,
    installed,
    project,
    user,
    verses,
)
from .sites import prepared, site

__all__ = ["RECORD", "Installed", "got", "install", "prepared", "put", "remove", "site"]

#: How many times an install moves what is in its way aside before giving up on the place.
_TRIES = 3


def install(said: str, version: str = "") -> Driver:
    """Installs an env driver, and what it depends on, in place of one installed.

    Args:
      said: Where it is: `@<verse>/<id>` for one a flowverse lists, else a directory or an
        archive on this machine, `git+<url>[@<ref>][#<dir>]`, or an archive's `https://` URL.
      version: For one a flowverse lists, the version, "" for the default; for anything
        else, "".

    Returns:
      The driver installed, as it is found now.

    Raises:
      ValueError: For what is none of those, no driver there, a version given for what is
        no flowverse's, and one that does not run on this Python.
      OSError: If it, or what it depends on, cannot be fetched or installed.
    """
    if said.startswith("@"):
        verse, slash, id_ = said[1:].partition("/")
        if not slash or not verse or not id_:
            raise ValueError(f"{plain(said)!r} is not @<flowverse>/<driver>")
        from hmz.runtime.flowing.index import fetched

        got = fetched(verse, id_, version, driver=True)
        manifest = _driver(got.at, said)
        kept = Installed(
            id=id_,
            verse=verse,
            version=got.version,
            commit=got.commit,
            url=got.listed.url,
            path=got.path,
        )
        root = verses() / verse / DIRECTORIES["env-driver"]
        at = got.at
    else:
        if version:
            raise ValueError(
                "a version is named only for a driver a flowverse lists; "
                "put a ref in a git URL instead"
            )
        at, commit, manifest = _fetched(said)
        kept = Installed(id=manifest.id, commit=commit, url=said)
        root = user()
    put(root, manifest, kept, at)
    there = root / manifest.id
    return Driver(
        manifest.id,
        "flowverse" if kept.verse else "user",
        there,
        there,
        manifest,
        kept.verse,
        kept,
    )


def _fetched(said: str) -> tuple[Path, str, EnvDriver]:
    """The directory a driver given by a path or a URL is, its commit, and what it says.

    A ref there is followed once, and what it reaches has to be the env driver it says.

    Raises:
      ValueError: For what is no path or URL of one, or holds no driver.
      OSError: If it cannot be fetched.
    """
    try:
        where = source(said, local=True)
    except ValueError as why:
        raise ValueError(str(why)) from None
    at, commit = got(where, Path.cwd())
    shown = plain(said)
    held = _read(at, shown)
    if isinstance(held, Ref):
        ref = held.source
        # The user named where the ref is, and what is fetched from there names the rest.
        at, commit = got(ref, at, theirs=where.kind != "path")
        try:
            reached = followed(held.of, read(at), plain(ref.url))
        except ManifestError as why:
            raise ValueError(f"{shown}: {why}") from None
        if not isinstance(reached, EnvDriver):  # pragma: no cover -- _read says so
            raise ValueError(f"{shown} holds no env driver")  # noqa: TRY004
        held = reached
    _runs(held)
    return at, commit, held


def got(where: Source, base: Path, *, theirs: bool = False) -> tuple[Path, str]:
    """The directory holding the `hmz.toml` a source names, fetched, and its commit.

    Args:
      where: The source.
      base: What a path of it is relative to.
      theirs: Whether somebody else than the user named it, which says what git is told.

    Raises:
      ValueError: For what holds none.
      OSError: If it cannot be fetched.
    """
    commit = ""
    if where.kind == "git":
        # The flow API's error, as the flowing layer raises it: this layer names no flow API.
        from hmz.runtime.flowing.loading import FlowNotFound, pinned

        try:
            checkout = pinned(where.url, where.ref, theirs=theirs).resolve()
        except FlowNotFound as why:
            raise OSError(str(why)) from why
        held = (checkout / where.path).resolve() if where.path else checkout
        if not held.is_relative_to(checkout):
            raise ValueError(f"{where.path} climbs out of {plain(where.url)}")
        commit = checkout.name
    elif where.kind == "archive":
        from hmz.model.verses import downloaded
        from hmz.runtime.flowing import verses as fetching

        held = (
            cache()
            / "envdrivers"
            / ".downloads"
            / hashlib.blake2b(where.url.encode(), digest_size=8).hexdigest()
            / downloaded(where.url)
        )
        fetching.download(where.url, held)
    else:
        held = where.at(base.parent if base.is_file() else base)
    try:
        return opened(held), commit
    except ManifestError as why:
        raise ValueError(str(why)) from None


def _read(at: Path, shown: str) -> EnvDriver | Ref:
    """What the `hmz.toml` of a directory says: an env driver, or a ref to one; else refused."""
    try:
        held = read(at)
    except ManifestError as why:
        raise ValueError(f"{shown} holds no env driver: {why}") from None
    if isinstance(held, Ref) and held.of != "env-driver":
        raise ValueError(
            f"{shown} holds no env driver: its hmz.toml is a ref to a {held.of}"
        )
    if not isinstance(held, EnvDriver | Ref):
        raise ValueError(f"{shown} holds no env driver: its hmz.toml is a {held.type}")  # noqa: TRY004
    return held


def _driver(at: Path, shown: str) -> EnvDriver:
    """The driver a directory holds, once it is known to run here."""
    held = _read(at, shown)
    if not isinstance(held, EnvDriver):
        raise ValueError(f"{shown} holds no env driver: its hmz.toml is a {held.type}")  # noqa: TRY004
    _runs(held)
    return held


def _runs(said: EnvDriver) -> None:
    """Refuses a driver that does not run on the Python Humanize runs on."""
    python = platform.python_version()
    if not said.runs_on(python):
        raise ValueError(
            f"{said.id} runs on Python {said.requires_python}, and Humanize runs on "
            f"{python}"
        )


def put(
    root: Path, manifest: EnvDriver | HarnessDriver, kept: Installed, source: Path
) -> None:
    """Copies a driver into `<root>/<id>`, its record in it, moving aside what was there.

    Raises:
      ValueError: For links in the copy or a manifest changed while copying.
      OSError: If copying or preparing dependencies fails, or something stays in the way.
    """
    id_ = manifest.id
    check_storage(root)
    root.mkdir(parents=True, exist_ok=True)
    holding = Path(tempfile.mkdtemp(dir=root, prefix=f".{id_}."))
    try:
        held = holding / id_
        shutil.copytree(
            source,
            held,
            symlinks=True,
            ignore=shutil.ignore_patterns(".git", ".venv", "__pycache__", RECORD),
        )
        # Inspect the private copy, not a workspace that can change under the copier.
        check_copy(held)
        if read(held) != manifest:
            raise ValueError(f"{source}/hmz.toml changed during installation")
        prepared(manifest)
        (held / RECORD).write_text(kept.model_dump_json(indent=2), encoding="utf-8")
        at = root / id_
        for tries in range(_TRIES):
            try:
                held.rename(at)
            except OSError:
                if not at.exists():
                    raise
            else:
                return
            if tries == _TRIES - 1:
                # What is in the way stays where it is: moved aside now, it would go with
                # this install's leavings.
                break
            with contextlib.suppress(FileNotFoundError):
                at.rename(holding / f".was{tries}")
        raise OSError(f"{at} is in the way of the install, and will not move")
    finally:
        shutil.rmtree(holding, ignore_errors=True)


def remove(said: str) -> bool:
    """Takes an installed driver away: the user's copy, or a flowverse's.

    Args:
      said: The driver's id, for the nearest installed copy of it, or `@<verse>/<id>` for
        the one installed out of that flowverse.

    Returns:
      Whether there was one to take away.

    Raises:
      ValueError: For a project source or a driver without an install record.
      OSError: If it will not go.
    """
    verse, id_ = "", said
    if said.startswith("@"):
        verse, slash, id_ = said[1:].partition("/")
        if not slash or not verse or not id_:
            raise ValueError(f"{plain(said)!r} is not @<flowverse>/<driver>")
    copies = installed(id_, verse)
    if not copies:
        found = drivers().find(id_)
        if found is None and not verse and project("env-driver", id_):
            raise ValueError(
                f"{id_} has no installed copy to remove. Project sources stay in place."
            )
        if found is not None and found.installed is None and not verse:
            raise ValueError(
                f"{id_} is {_whose(found)}, not installed: it cannot be removed here"
            )
        return False
    at = copies[0]
    holding = Path(tempfile.mkdtemp(dir=at.parent, prefix=f".{at.name}."))
    try:
        # Out of its place in one move, so that what is found never holds half a driver.
        at.rename(holding / at.name)
    except FileNotFoundError:
        return False
    finally:
        shutil.rmtree(holding, ignore_errors=True)
    return True


def _whose(one: Driver) -> str:
    """Whose a driver no install put there is, in words."""
    if one.origin == "builtin":
        return "built into Humanize"
    return f"put in {one.at} by hand"
