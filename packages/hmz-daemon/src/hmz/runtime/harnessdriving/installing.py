"""Installing a harness driver, what it depends on, and removing one.

A harness driver given by a path, a `git+` URL or an archive's `https://` URL is copied into
the user's, `harnessdrivers/<id>/` of Humanize's data directory, carrying a record of what it
was installed from, `.installed.json` -- as an env driver is (:mod:`hmz.runtime.envdriving`),
by the same copy-and-rename, so what is there and what it says it is arrive together. A `ref`
of `of = "harness-driver"` given is followed, once, to the driver it names, which has to be
one. Flowverses do not list harness drivers yet, so `@<verse>/<id>` is refused.

What a driver's `dependencies` name is installed by `uv pip install --target` into
`harnessdrivers/<id>/<digest>/site/` of the cache directory
(:func:`hmz.runtime.envdriving.prepared`), where :mod:`.loaded` puts it last on the module
path.

Nothing here imports a harness driver.
"""

from __future__ import annotations

import platform
import shutil
import tempfile
from pathlib import Path

from hmz.model.verses import plain
from hmz.runtime.envdriving.finding import RECORD, Installed, project
from hmz.runtime.envdriving.installing import got, put
from hmz.runtime.flowing.manifest import (
    HarnessDriver,
    ManifestError,
    Ref,
    followed,
    read,
    source,
)

from .finding import Package, harnesses, installed, user
from .known import forget as unfound

__all__ = ["RECORD", "Installed", "install", "remove"]


def install(said: str) -> Package:
    """Installs a harness driver, and what it depends on, in place of one installed.

    Args:
      said: Where it is: a directory or an archive on this machine,
        `git+<url>[@<ref>][#<dir>]`, or an archive's `https://` URL.

    Returns:
      The harness installed, as it is found now.

    Raises:
      ValueError: For what is none of those, no harness there, `@<verse>/<id>`, and one that
        does not run on this Python.
      OSError: If it, or what it depends on, cannot be fetched or installed.
    """
    if said.startswith("@"):
        raise ValueError(
            f"{plain(said)}: flowverses do not list harnesses; install one by its path or URL"
        )
    try:
        where = source(said, local=True)
    except ValueError as why:
        raise ValueError(str(why)) from None
    at, commit = got(where, Path.cwd())
    shown = plain(said)
    found = _read(at, shown)
    if isinstance(found, Ref):
        ref = found.source
        # The user named where the ref is, and what is fetched from there names the rest.
        at, commit = got(ref, at, theirs=where.kind != "path")
        try:
            reached = followed(found.of, read(at), plain(ref.url))
        except ManifestError as why:
            raise ValueError(f"{shown}: {why}") from None
        if not isinstance(reached, HarnessDriver):  # pragma: no cover -- _read says
            raise ValueError(f"{shown} holds no harness driver")  # noqa: TRY004
        found = reached
    held = found
    python = platform.python_version()
    if not held.runs_on(python):
        raise ValueError(
            f"{held.id} runs on Python {held.requires_python}, and Humanize runs on "
            f"{python}"
        )
    kept = Installed(id=held.id, commit=commit, url=said)
    put(user(), held, kept, at)
    unfound()
    there = user() / held.id
    return Package(held.id, "user", there, there, held, "", kept)


def _read(at: Path, shown: str) -> HarnessDriver | Ref:
    """What the `hmz.toml` of a directory says: a harness driver, or a ref to one; else refused."""
    try:
        held = read(at)
    except ManifestError as why:
        raise ValueError(f"{shown} holds no harness: {why}") from None
    if isinstance(held, Ref) and held.of != "harness-driver":
        raise ValueError(
            f"{shown} holds no harness: its hmz.toml is a ref to a {held.of}"
        )
    if not isinstance(held, HarnessDriver | Ref):
        raise ValueError(f"{shown} holds no harness: its hmz.toml is a {held.type}")  # noqa: TRY004
    return held


def remove(said: str) -> bool:
    """Takes an installed harness away: the user's copy.

    Args:
      said: The harness's id.

    Returns:
      Whether there was one to take away.

    Raises:
      ValueError: For a project source or a driver without an install record.
      OSError: If it will not go.
    """
    copies = [at for at in installed(said) if at.parent == user()]
    if not copies:
        found = harnesses().find(said)
        if found is None and project("harness-driver", said):
            raise ValueError(
                f"{said} has no installed copy to remove. Project sources stay in place."
            )
        if (
            found is not None
            and found.installed is None
            and found.origin != "flowverse"
        ):
            raise ValueError(
                f"{said} is {_whose(found)}, not installed: it cannot be removed here"
            )
        return False
    at = copies[0]
    holding = Path(tempfile.mkdtemp(dir=at.parent, prefix=f".{at.name}."))
    try:
        # Out of its place in one move, so that what is found never holds half a harness.
        at.rename(holding / at.name)
    except FileNotFoundError:
        return False
    finally:
        shutil.rmtree(holding, ignore_errors=True)
    unfound()
    return True


def _whose(one: Package) -> str:
    """Whose a harness no install put there is, in words."""
    if one.origin == "builtin":
        return "built into Humanize"
    return f"put in {one.at} by hand"
