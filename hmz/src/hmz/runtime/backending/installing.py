"""Installing an env backend, what it depends on, and removing one.

A backend given by a path, a `git+` URL or an archive's `https://` URL is copied into the
user's backends, `backends/<id>/` of Humanize's data directory; one a flowverse lists, named
`@<verse>/<id>`, into that flowverse's, `flowverses/<verse>/backends/<id>/` -- beside the flows
installed out of it, and gone with it. Either copy carries a record of what it was installed
from, `.installed.json`, written into it before it is moved into place in one rename, so that
what is there and what it says it is arrive together. An `env-backend-ref` given is followed,
once, to the backend it names.

What a backend's `dependencies` name is installed by `uv pip install --target` for the Python
Humanize runs on, into `backends/<id>/<digest>/site/` of the cache directory: the digest is
of the requirements and the Python, so one set is installed once however many copies name it,
and a changed set is installed beside the old one. It is installed beside that place and
renamed into it, so that two installs at once never leave half of one. :func:`site` says
where it is, for the process a backend runs in to put first on its path.

Nothing here imports a backend.
"""

from __future__ import annotations

import contextlib
import errno
import hashlib
import json
import platform
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

from hmz import cache
from hmz.runtime.flowing.manifest import (
    EnvBackend,
    EnvBackendRef,
    ManifestError,
    Source,
    opened,
    read,
    source,
)

from .finding import (
    RECORD,
    Backend,
    Installed,
    backends,
    installed,
    user,
    verses,
)

__all__ = ["RECORD", "Installed", "install", "prepared", "remove", "site"]

#: How long installing what a backend depends on is given: wheels of a few hundred
#: megabytes, over a slow link, and never forever.
_PATIENCE = 900.0

#: How many times an install moves what is in its way aside before giving up on the place.
_TRIES = 3


def site(backend: Backend | EnvBackend) -> Path | None:
    """Where what a backend depends on is installed, whether or not it is yet.

    Returns:
      The `site` directory to put first on the path of the process it runs in, or None for a
      backend that depends on nothing.
    """
    said = backend.manifest if isinstance(backend, Backend) else backend
    if not said.dependencies:
        return None
    wanted = {
        # A patch release of Python takes what was installed for the one before it.
        "python": "{}.{}".format(*sys.version_info[:2]),
        "implementation": sys.implementation.name,
        "platform": f"{sys.platform}-{platform.machine()}",
        "dependencies": list(said.dependencies),
    }
    digest = hashlib.sha256(json.dumps(wanted, sort_keys=True).encode()).hexdigest()
    return cache() / "backends" / said.id / digest[:16] / "site"


def prepared(backend: Backend | EnvBackend) -> Path | None:
    """What a backend depends on, installed where it is not yet.

    Returns:
      Its :func:`site`, there, or None for one that depends on nothing.

    Raises:
      OSError: If `uv` is not there, or cannot install them.
    """
    said = backend.manifest if isinstance(backend, Backend) else backend
    at = site(said)
    if at is None or at.is_dir():
        return at
    uv = shutil.which("uv")
    if uv is None:
        raise OSError(
            f"{said.id} depends on {', '.join(said.dependencies)}, and installing them "
            "takes uv, which is not on PATH"
        )
    held = at.parent
    held.parent.mkdir(parents=True, exist_ok=True)
    beside = held.parent / f".{held.name}.{uuid.uuid4().hex}"
    try:
        try:
            done = subprocess.run(
                [
                    uv,
                    "pip",
                    "install",
                    "--quiet",
                    "--python",
                    sys.executable,
                    "--target",
                    str(beside / at.name),
                    *said.dependencies,
                ],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                check=False,
                timeout=_PATIENCE,
            )
        except subprocess.TimeoutExpired:
            raise OSError(
                f"installing what {said.id} depends on took over {_PATIENCE:.0f} s"
            ) from None
        if done.returncode != 0:
            told = (done.stderr or done.stdout).strip().splitlines()
            raise OSError(
                f"uv could not install what {said.id} depends on: "
                + (" ".join(told[-3:]) if told else f"exit {done.returncode}")
            )
        try:
            beside.rename(held)
        except OSError as late:
            # Another install renamed its copy into place since the look above, which is
            # this one's to use.
            if late.errno not in (errno.ENOTEMPTY, errno.EEXIST) or not at.is_dir():
                raise
    finally:
        shutil.rmtree(beside, ignore_errors=True)
    return at


def install(said: str, version: str = "") -> Backend:
    """Installs an env backend, and what it depends on, in place of one installed.

    Args:
      said: Where it is: `@<verse>/<id>` for one a flowverse lists, else a directory or an
        archive on this machine, `git+<url>[@<ref>][#<dir>]`, or an archive's `https://` URL.
      version: For one a flowverse lists, the version, "" for the default; for anything
        else, "".

    Returns:
      The backend installed, as it is found now.

    Raises:
      ValueError: For what is none of those, no backend there, a version given for what is
        no flowverse's, and one that does not run on this Python.
      OSError: If it, or what it depends on, cannot be fetched or installed.
    """
    if said.startswith("@"):
        verse, slash, id_ = said[1:].partition("/")
        if not slash or not verse or not id_:
            raise ValueError(f"{said!r} is not @<flowverse>/<backend>")
        from hmz.runtime.flowing.index import fetched

        got = fetched(verse, id_, version, backend=True)
        manifest = _backend(got.at, said)
        kept = Installed(
            id=id_,
            verse=verse,
            version=got.version,
            commit=got.commit,
            url=got.listed.url,
            path=got.path,
        )
        root = verses() / verse / "backends"
        at = got.at
    else:
        if version:
            raise ValueError(
                "a version is named only for a backend a flowverse lists; "
                "put a ref in a git URL instead"
            )
        at, commit, manifest = _fetched(said)
        kept = Installed(id=manifest.id, commit=commit, url=said)
        root = user()
    prepared(manifest)
    _put(root, manifest.id, kept, at)
    there = root / manifest.id
    return Backend(
        manifest.id,
        "flowverse" if kept.verse else "user",
        there,
        there,
        manifest,
        kept.verse,
        kept,
    )


def _fetched(said: str) -> tuple[Path, str, EnvBackend]:
    """The directory a backend given by a path or a URL is, its commit, and what it says.

    An `env-backend-ref` there is followed once.

    Raises:
      ValueError: For what is no path or URL of one, or holds no backend.
      OSError: If it cannot be fetched.
    """
    try:
        where = source(said, local=True)
    except ValueError as why:
        raise ValueError(str(why)) from None
    at, commit = _got(where, Path.cwd())
    held = _read(at, said)
    if isinstance(held, EnvBackendRef):
        ref = held.source
        at, commit = _got(ref, at)
        held = _read(at, ref.url)
        if isinstance(held, EnvBackendRef):
            raise ValueError(  # noqa: TRY004 -- what a file says, not a type
                f"{said} is an env-backend-ref to another; it is followed once"
            )
    _runs(held)
    return at, commit, held


def _got(where: Source, base: Path) -> tuple[Path, str]:
    """The directory holding the `hmz.toml` a source names, fetched, and its commit.

    Raises:
      ValueError: For what holds none.
      OSError: If it cannot be fetched.
    """
    commit = ""
    if where.kind == "git":
        # The flow API's error, as the flowing layer raises it: this layer names no flow API.
        from hmz.runtime.flowing.loading import FlowNotFound, pinned

        try:
            checkout = pinned(where.url, where.ref).resolve()
        except FlowNotFound as why:
            raise OSError(str(why)) from why
        held = (checkout / where.path).resolve() if where.path else checkout
        if not held.is_relative_to(checkout):
            raise ValueError(f"{where.path} climbs out of {where.url}")
        commit = checkout.name
    elif where.kind == "archive":
        from hmz.runtime.flowing import verses as fetching

        held = (
            cache()
            / "backends"
            / ".downloads"
            / hashlib.blake2b(where.url.encode(), digest_size=8).hexdigest()
            / fetching.downloaded(where.url)
        )
        fetching.download(where.url, held)
    else:
        held = where.at(base.parent if base.is_file() else base)
    try:
        return opened(held), commit
    except ManifestError as why:
        raise ValueError(str(why)) from None


def _read(at: Path, shown: str) -> EnvBackend | EnvBackendRef:
    """What the `hmz.toml` of a directory says, refused for anything but a backend or a ref."""
    try:
        held = read(at)
    except ManifestError as why:
        raise ValueError(f"{shown} holds no env backend: {why}") from None
    if not isinstance(held, EnvBackend | EnvBackendRef):
        raise ValueError(f"{shown} holds no env backend: its hmz.toml is a {held.type}")  # noqa: TRY004
    return held


def _backend(at: Path, shown: str) -> EnvBackend:
    """The backend a directory holds, once it is known to run here."""
    held = _read(at, shown)
    if not isinstance(held, EnvBackend):
        raise ValueError(f"{shown} holds no env backend: its hmz.toml is a {held.type}")  # noqa: TRY004
    _runs(held)
    return held


def _runs(said: EnvBackend) -> None:
    """Refuses a backend that does not run on the Python Humanize runs on."""
    python = platform.python_version()
    if not said.runs_on(python):
        raise ValueError(
            f"{said.id} runs on Python {said.requires_python}, and Humanize runs on "
            f"{python}"
        )


def _put(root: Path, id_: str, kept: Installed, source: Path) -> None:
    """Copies a backend into `<root>/<id>`, its record in it, moving aside what was there.

    Raises:
      OSError: If it cannot be copied, or something stays in the way.
    """
    root.mkdir(parents=True, exist_ok=True)
    holding = Path(tempfile.mkdtemp(dir=root, prefix=f".{id_}."))
    try:
        held = holding / id_
        shutil.copytree(
            source,
            held,
            symlinks=True,
            ignore=shutil.ignore_patterns(".git", "__pycache__", RECORD),
        )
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
    """Takes an installed backend away: the user's copy, or a flowverse's.

    Args:
      said: The backend's id, for the nearest installed copy of it, or `@<verse>/<id>` for
        the one installed out of that flowverse.

    Returns:
      Whether there was one to take away.

    Raises:
      ValueError: For one that is this project's or built in, which is not installed.
      OSError: If it will not go.
    """
    verse, id_ = "", said
    if said.startswith("@"):
        verse, slash, id_ = said[1:].partition("/")
        if not slash or not verse or not id_:
            raise ValueError(f"{said!r} is not @<flowverse>/<backend>")
    copies = installed(id_, verse)
    if not copies:
        found = backends().find(id_)
        if found is not None and found.installed is None and not verse:
            raise ValueError(
                f"{id_} is {_whose(found)}, not installed: it cannot be removed here"
            )
        return False
    at = copies[0]
    holding = Path(tempfile.mkdtemp(dir=at.parent, prefix=f".{at.name}."))
    try:
        # Out of its place in one move, so that what is found never holds half a backend.
        at.rename(holding / at.name)
    except FileNotFoundError:
        return False
    finally:
        shutil.rmtree(holding, ignore_errors=True)
    return True


def _whose(one: Backend) -> str:
    """Whose a backend no install put there is, in words."""
    if one.origin == "local":
        return f"this project's, in {one.at}"
    if one.origin == "builtin":
        return "built into Humanize"
    return f"put in {one.at} by hand"
