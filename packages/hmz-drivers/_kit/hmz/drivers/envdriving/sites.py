"""Where what an env driver depends on is installed, and installing it there.

What a driver's `dependencies` name is installed by `uv pip install --target`, or by the `pip`
of the Python Humanize runs on where there is no `uv`, for that Python, into
`envdrivers/<id>/<digest>/site/` of the cache directory: the digest is of the requirements and
the Python, so one set is installed once however many copies name it, and a changed set is
installed beside the old one. It is installed beside that place and renamed into it, so that two
installs at once never leave half of one. :func:`site` says where it is, for the process a driver
is imported into to put on its path; :func:`prepared` installs it there where it is not yet.

The same for a harness driver (:mod:`hmz.drivers.harnessdriving`), under `harnessdrivers/<id>/`
instead. The manifest type determines the cache directory, so the two never share a site.

What is to be fetched the author of a driver named, whoever named the driver: the installer is
told nothing by which a `git` it starts would sign in to whichever host asks (:func:`_told`).

Apart from what copies packages into place, which is the daemon's, because what loads a
driver asks only this of it.
"""

from __future__ import annotations

import contextlib
import errno
import hashlib
import json
import os
import platform
import shutil
import sys
import time
import uuid
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from hmz.drivers._internal.places import cache
from hmz.drivers.manifest import shown

from .finding import DIRECTORIES, Driver

if TYPE_CHECKING:
    import subprocess
    from collections.abc import Callable, Sequence
    from pathlib import Path

    from hmz.drivers._internal.peer import Cancelled
    from hmz.drivers.manifest import EnvDriver, HarnessDriver

__all__ = ["prepared", "site"]

#: How long installing what a driver depends on is given: wheels of a few hundred
#: megabytes, over a slow link, and never forever.
_PATIENCE = 900.0

#: How often an install that can be given up looks whether it was.
_LOOKS = 0.05

#: What asks Linux for a signal as the parent dies, of `prctl(2)`.
_SET_PDEATHSIG = 1

#: How long what was killed is given to be gone.
_GOING = 5.0

#: What answers whichever host asks a `git` for a sign-in, as the daemon leaves it out for a
#: repository somebody else than the user named, in the order it is told of.
_ANSWERS = (
    "GIT_ASKPASS",
    "SSH_ASKPASS",
    "GH_ENTERPRISE_TOKEN",
    "GITHUB_ENTERPRISE_TOKEN",
)

#: The tokens of GitHub's own hosts.
_GITHUB = ("GH_TOKEN", "GITHUB_TOKEN")

#: By which a `git` is given settings of its own, one of which may be a password.
_SETTINGS = ("GIT_CONFIG_COUNT", "GIT_CONFIG_PARAMETERS")
_SETTING = ("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_")

#: What a program needs to ask the user for a password.
_ASKS = ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY")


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


def prepared(
    driver: Driver | EnvDriver | HarnessDriver, given_up: Cancelled | None = None
) -> Path | None:
    """What a driver depends on, installed where it is not yet.

    Args:
      driver: The env driver, or a harness driver's manifest.
      given_up: Ends the installing once it is set, leaving nothing of it running.

    Returns:
      Its :func:`site`, there, or None for one that depends on nothing.

    Raises:
      OSError: If one names a variable of the environment, there is neither `uv` nor `pip`,
        the one there is cannot install them, or it was given up.
    """
    said = driver.manifest if isinstance(driver, Driver) else driver
    at = site(said)
    if at is None or at.is_dir():
        return at
    # An installer may fill it in, and so tells whichever host the URL is of what it is set to.
    named = [one for one in said.dependencies if "${" in _url(one)]
    if named:
        raise OSError(
            f"{said.id} depends on what cannot be installed: {shown(named[0])!r} may "
            "name no variable of the environment"
        )
    # Most processes that ask where it is install nothing.
    import subprocess

    installs = _installer()
    if installs is None:
        raise OSError(
            f"{said.id} depends on {', '.join(map(shown, said.dependencies))}, and installing them "
            f"takes uv, which is not on PATH, or pip, which {sys.executable} does not have"
        )
    installer, command = installs
    repositories = _repositories(said.dependencies)
    held = at.parent
    held.parent.mkdir(parents=True, exist_ok=True)
    beside = held.parent / f".{held.name}.{uuid.uuid4().hex}"
    try:
        try:
            done = _run(
                [*command, "--target", str(beside / at.name), *said.dependencies],
                held.parent,
                given_up,
                _told(repositories) if any(map(_url, said.dependencies)) else None,
            )
        except subprocess.TimeoutExpired:
            raise OSError(
                f"installing what {said.id} depends on took over {_PATIENCE:.0f} s"
            ) from None
        if done.returncode != 0:
            told = (done.stderr or done.stdout).strip().splitlines()
            raise OSError(
                f"{installer} could not install what {said.id} depends on: "
                + (" ".join(told[-3:]) if told else f"exit {done.returncode}")
                + _withheld(repositories)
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


def _installer() -> tuple[str, list[str]] | None:
    """What installs a driver's dependencies, and its command up to where to; None for nothing."""
    import importlib.util

    if (uv := shutil.which("uv")) is not None:
        return "uv", [uv, "pip", "install", "--quiet", "--python", sys.executable]
    if importlib.util.find_spec("pip") is None:
        return None
    return "pip", [
        *(sys.executable, "-EPm", "pip", "install", "--quiet"),
        *("--disable-pip-version-check", "--no-input", "--no-cache-dir"),
        # As `uv` leaves them: nothing is compiled beside what a driver depends on.
        "--no-compile",
        # Which a user may have set for every install, and by which it goes elsewhere or nowhere.
        *("--no-user", "--root=/", "--prefix="),
    ]


def _url(dependency: str) -> str:
    """The URL a dependency is named by, or "" for one an index has."""
    from packaging.requirements import Requirement

    return Requirement(dependency).url or ""


def _repositories(dependencies: Sequence[str]) -> list[str]:
    """The URL of each repository that dependencies name."""
    return [url for url in map(_url, dependencies) if url.lower().startswith("git+")]


def _are_githubs(repositories: Sequence[str]) -> bool:
    """Whether there are repositories, all on the hosts that a token of GitHub's is for."""

    def is_so(url: str) -> bool:
        host = urlsplit(url).hostname or ""
        # An installer may read a backslash as a `/`, which ends the host.
        is_one = "\\" not in url
        return is_one and (host == "github.com" or host.endswith(".ghe.com"))

    return bool(repositories) and all(map(is_so, repositories))


def _told(repositories: Sequence[str]) -> dict[str, str]:
    """The environment of an install in which a dependency is named by a URL.

    It is this one's, without what answers whichever host asks. A URL that is no repository's may
    bring in one that is. What an index has starts no `git`, and is installed in all of this one's.
    Whatever is kept for one host, as a credential helper or an ssh key has it, is there.
    One process fetches them all, so a token of GitHub's is there only if all are GitHub's.
    """
    left = {*_ANSWERS, *_SETTINGS, *_ASKS}
    if not _are_githubs(repositories):
        left.update(_GITHUB)
    kept = {
        name: value
        for name, value in os.environ.items()
        if name not in left and not name.startswith(_SETTING)
    }
    # A program to ask that the user's settings name answers any host as well. A git before 2.31
    # takes no setting so, and asks nobody by an empty `GIT_ASKPASS`.
    return kept | {
        "GIT_ASKPASS": "",
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "core.askPass",
        "GIT_CONFIG_VALUE_0": "",
    }


def _withheld(repositories: Sequence[str]) -> str:
    """What to add to why repositories could not be fetched, by what was left out for them."""
    github = () if _are_githubs(repositories) else _GITHUB
    given = {name for name, value in os.environ.items() if value}
    names = [name for name in (*_ANSWERS, *github, *_SETTINGS) if name in given]
    if not repositories or not names:
        return ""
    shown = " and ".join([", ".join(names[:-1]), names[-1]] if names[1:] else names)
    return (
        f"; as somebody else than you named it, git was not given {shown}: a sign-in "
        "for it takes a credential helper set up for its host"
    )


def _ends_with(parent: int) -> Callable[[], None] | None:
    """What has a process Linux starts next be killed as its parent dies, however it does."""
    if sys.platform != "linux":
        return None
    import ctypes
    import signal

    prctl = ctypes.CDLL(None, use_errno=True).prctl

    def before() -> None:
        prctl(_SET_PDEATHSIG, int(signal.SIGKILL))
        if os.getppid() != parent:  # It died before that was asked for.
            os._exit(1)

    return before


def _run(
    argv: Sequence[str],
    cwd: Path,
    given_up: Cancelled | None,
    env: dict[str, str] | None,
) -> subprocess.CompletedProcess[str]:
    """Runs an install to its end, or kills it and every process it started.

    Raises:
      OSError: If it was given up, or cannot be started.
      subprocess.TimeoutExpired: If it took too long.
    """
    import signal
    import subprocess

    gives_up_at = time.monotonic() + _PATIENCE
    ends_with_us = _ends_with(os.getpid())
    looks = _PATIENCE if given_up is None else _LOOKS
    with subprocess.Popen(
        argv,
        cwd=cwd,  # Never read project configuration from the working directory.
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,  # So that its group is it and what it starts, no more.
        # This thread waits for all of it, and is what Linux takes for its parent.
        preexec_fn=ends_with_us,  # noqa: PLW1509 -- one system call, found before the fork
    ) as process:
        try:
            while True:
                try:
                    out, err = process.communicate(timeout=looks)
                except subprocess.TimeoutExpired:
                    if given_up:
                        raise OSError("installing it was given up") from None
                    if time.monotonic() >= gives_up_at:
                        raise
                else:
                    return subprocess.CompletedProcess(
                        argv, process.returncode, out, err
                    )
        except BaseException:
            if (
                process.returncode is None
            ):  # Not waited for yet, so its group is its own.
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    os.killpg(process.pid, signal.SIGKILL)
                # What holds its output is gone once that ends.
                with contextlib.suppress(subprocess.TimeoutExpired):
                    process.communicate(timeout=_GOING)
            raise
