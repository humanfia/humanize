"""Where what an env driver depends on is installed, and installing it there.

What a driver's `dependencies` name is installed by `uv pip install --target` for the Python
Humanize runs on, into `envdrivers/<id>/<digest>/site/` of the cache directory: the digest is
of the requirements and the Python, so one set is installed once however many copies name it,
and a changed set is installed beside the old one. It is installed beside that place and
renamed into it, so that two installs at once never leave half of one. :func:`site` says
where it is, for the process a driver is imported into to put on its path; :func:`prepared`
installs it there where it is not yet.

The same for a harness driver (:mod:`hmz.runtime.harnessdriving`), under `harnessdrivers/<id>/`
instead. The manifest type determines the cache directory, so the two never share a site.

Apart from :mod:`.installing`, which copies packages into place, because what loads a
driver asks only this of it.
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import uuid
from typing import TYPE_CHECKING

from hmz.model.verses import signed_out
from hmz.places import cache
from hmz.runtime.flowing.manifest import shown

from .finding import DIRECTORIES, Driver

if TYPE_CHECKING:
    from pathlib import Path

    from hmz.runtime.flowing.manifest import EnvDriver, HarnessDriver

__all__ = ["prepared", "site"]

#: How long installing what a driver depends on is given: wheels of a few hundred
#: megabytes, over a slow link, and never forever.
_PATIENCE = 900.0

#: What `uv` takes for a repository, and starts git for, though its URL does not begin `git+`.
_CLONED = re.compile(r"\.git(?:[/\\?#]|$)", re.IGNORECASE)

#: The URLs of a repository at which a sign-in is not sent in the clear.
_SIGNED = re.compile(r"git\+(?:https|ssh)://", re.IGNORECASE)


def site(driver: Driver | EnvDriver | HarnessDriver) -> Path | None:
    """Where what a driver depends on is installed, whether or not it is yet.

    Args:
      driver: The env driver, or a harness driver's manifest.

    Returns:
      The `site` directory to put on the path of the process it is imported into, or None
      for a driver that depends on nothing.
    """
    said = driver.manifest if isinstance(driver, Driver) else driver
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
    return cache() / DIRECTORIES[said.type] / said.id / digest[:16] / "site"


def _names_no_variable(said: EnvDriver | HarnessDriver) -> None:
    """Refuses what depends on a URL that `uv` would fill in from the environment.

    The host of the URL would be told what the variable is set to. Asked where they are to be
    installed, and not as the manifest is read: one whose dependencies are there goes on.

    Raises:
      OSError: For a dependency whose URL holds `${`.
    """
    from packaging.requirements import Requirement

    for one in said.dependencies:
        if "${" in (Requirement(one).url or ""):
            raise OSError(
                f"{said.id} depends on what cannot be installed: {shown(one)!r} may name no "
                "variable of the environment"
            )


def _around(said: EnvDriver | HarnessDriver) -> tuple[dict[str, str], str]:
    """What `uv` is started in, and what to say where it fails, for what a driver depends on.

    A driver's author names that, not the user, so the git `uv` starts for a `git+` URL is told
    what any is of a repository somebody else named (:func:`hmz.runtime.flowing.signing.told`).
    One `uv` fetches them all, so a token of GitHub's is there only where GitHub has each
    repository, and none is asked for in the clear.
    Where none has a URL no git is started, and all come from an index the user's settings name:
    `uv` is started as this process was.
    """
    from packaging.requirements import Requirement

    from hmz.runtime.flowing.signing import is_github, narrowed, unsigned

    urls = [url for one in said.dependencies if (url := Requirement(one).url)]
    if not urls:
        return dict(os.environ), ""
    of_git = [url for url in urls if url.startswith("git+") or _CLONED.search(url)]
    github = bool(of_git) and all(
        _SIGNED.match(one) and is_github(one.removeprefix("git+")) for one in of_git
    )
    # In place of `-c core.askPass=`, which is nothing `uv` could be given for its git. One
    # before 2.31 takes no setting so, and asks nobody by an empty `GIT_ASKPASS`.
    asks_nobody = {
        "GIT_ASKPASS": "",
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "core.askPass",
        "GIT_CONFIG_VALUE_0": "",
    }
    return narrowed(github=github) | asks_nobody, (
        unsigned(github=github) if of_git else ""
    )


def prepared(driver: Driver | EnvDriver | HarnessDriver) -> Path | None:
    """What a driver depends on, installed where it is not yet.

    Args:
      driver: The env driver, or a harness driver's manifest.

    Returns:
      Its :func:`site`, there, or None for one that depends on nothing.

    Raises:
      OSError: If `uv` is not there, or cannot install them, or one may not be installed.
    """
    said = driver.manifest if isinstance(driver, Driver) else driver
    at = site(said)
    if at is None or at.is_dir():
        return at
    _names_no_variable(said)
    uv = shutil.which("uv")
    if uv is None:
        raise OSError(
            f"{said.id} depends on {', '.join(map(shown, said.dependencies))}, and installing them "
            "takes uv, which is not on PATH"
        )
    around, unsigned = _around(said)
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
                cwd=held.parent,  # Never read project configuration from the working directory.
                env=around,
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
            told = " ".join((done.stderr or done.stdout).strip().splitlines()[-3:])
            why = signed_out(told, *said.dependencies) or f"exit {done.returncode}"
            raise OSError(
                f"uv could not install what {said.id} depends on: {why}{unsigned}"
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
