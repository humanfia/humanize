"""Installing a harness driver, what it depends on, and removing one.

A harness driver given by a path, a `git+` URL or an archive's `https://` URL is copied into
the user's, `harness-drivers/<id>/` of Humanize's data directory, carrying a record of what it
was installed from, `.installed.json` -- as an env backend is (:mod:`hmz.runtime.backending`),
by the same copy-and-rename, so what is there and what it says it is arrive together. A `ref`
of `of = "harness-driver"` given is followed, once, to the driver it names, which has to be
one. Flowverses do not list harness drivers yet, so `@<verse>/<id>` is refused.

What a driver's `dependencies` name is installed by `uv pip install --target` into
`harness-drivers/<id>/<digest>/site/` of the cache directory
(:func:`hmz.runtime.backending.prepared`), where :mod:`.loaded` puts it last on the module
path.

Nothing here imports a harness driver.
"""

from __future__ import annotations

import platform
import shutil
import tempfile
from pathlib import Path

from hmz.runtime.backending.finding import RECORD, Installed
from hmz.runtime.backending.installing import got, put
from hmz.runtime.backending.sites import prepared
from hmz.runtime.flowing.manifest import (
    HarnessDriverManifest,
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
            f"{said}: flowverses do not list harnesses; install one by its path or URL"
        )
    try:
        where = source(said, local=True)
    except ValueError as why:
        raise ValueError(str(why)) from None
    at, commit = got(where, Path.cwd())
    found = _read(at, said)
    if isinstance(found, Ref):
        ref = found.source
        at, commit = got(ref, at)
        try:
            reached = followed(found.of, read(at), ref.url)
        except ManifestError as why:
            raise ValueError(f"{said}: {why}") from None
        if not isinstance(
            reached, HarnessDriverManifest
        ):  # pragma: no cover -- _read says
            raise ValueError(f"{said} holds no harness driver")  # noqa: TRY004
        found = reached
    held = found
    python = platform.python_version()
    if not held.runs_on(python):
        raise ValueError(
            f"{held.id} runs on Python {held.requires_python}, and Humanize runs on "
            f"{python}"
        )
    prepared(held, "harness-drivers")
    kept = Installed(id=held.id, commit=commit, url=said)
    put(user(), held.id, kept, at)
    unfound()
    there = user() / held.id
    return Package(held.id, "user", there, there, held, "", kept)


def _read(at: Path, shown: str) -> HarnessDriverManifest | Ref:
    """What the `hmz.toml` of a directory says: a harness driver, or a ref to one; else refused."""
    try:
        held = read(at)
    except ManifestError as why:
        raise ValueError(f"{shown} holds no harness: {why}") from None
    if isinstance(held, Ref) and held.of != "harness-driver":
        raise ValueError(
            f"{shown} holds no harness: its hmz.toml is a ref to a {held.of}"
        )
    if not isinstance(held, HarnessDriverManifest | Ref):
        raise ValueError(f"{shown} holds no harness: its hmz.toml is a {held.type}")  # noqa: TRY004
    return held


def remove(said: str) -> bool:
    """Takes an installed harness away: the user's copy.

    Args:
      said: The harness's id.

    Returns:
      Whether there was one to take away.

    Raises:
      ValueError: For one that is this project's or built in, which is not installed.
      OSError: If it will not go.
    """
    copies = installed(said)
    if not copies:
        found = harnesses().find(said)
        if found is not None and found.installed is None:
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
    if one.origin == "local":
        return f"this project's, in {one.at}"
    if one.origin == "builtin":
        return "built into Humanize"
    return f"put in {one.at} by hand"
