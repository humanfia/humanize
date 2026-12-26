"""Where what an env driver depends on is installed, and installing it there.

What a driver's `dependencies` name is installed by `uv pip install --target` for the Python
Humanize runs on, into `envdrivers/<id>/<digest>/site/` of the cache directory: the digest is
of the requirements and the Python, so one set is installed once however many copies name it,
and a changed set is installed beside the old one. It is installed beside that place and
renamed into it, so that two installs at once never leave half of one. :func:`site` says
where it is, for the process a driver is imported into to put on its path; :func:`prepared`
installs it there where it is not yet.

The same for a harness driver (:mod:`hmz.drivers.harnessdriving`), under `harnessdrivers/<id>/`
instead. The manifest type determines the cache directory, so the two never share a site.

Apart from what copies packages into place, which is the daemon's, because what loads a
driver asks only this of it.
"""

from __future__ import annotations

import contextlib
import ctypes
import errno
import hashlib
import json
import os
import platform
import shutil
import signal
import subprocess
import sys
import time
import uuid
from typing import TYPE_CHECKING

from hmz.drivers._internal.places import cache

from .finding import DIRECTORIES, Driver

if TYPE_CHECKING:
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
      OSError: If `uv` is not there, or cannot install them, or it was given up.
    """
    said = driver.manifest if isinstance(driver, Driver) else driver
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
            done = _run(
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
                held.parent,
                given_up,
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


def _ends_with(parent: int) -> Callable[[], None] | None:
    """What has a process Linux starts next be killed as its parent dies, however it does."""
    if sys.platform != "linux":
        return None
    prctl = ctypes.CDLL(None, use_errno=True).prctl

    def before() -> None:
        prctl(_SET_PDEATHSIG, int(signal.SIGKILL))
        if os.getppid() != parent:  # It died before that was asked for.
            os._exit(1)

    return before


def _run(
    argv: Sequence[str], cwd: Path, given_up: Cancelled | None
) -> subprocess.CompletedProcess[str]:
    """Runs an install to its end, or kills it and every process it started.

    Raises:
      OSError: If it was given up, or cannot be started.
      subprocess.TimeoutExpired: If it took too long.
    """
    gives_up_at = time.monotonic() + _PATIENCE
    ends_with_us = _ends_with(os.getpid())
    looks = _PATIENCE if given_up is None else _LOOKS
    with subprocess.Popen(
        argv,
        cwd=cwd,  # Never read project configuration from the working directory.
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
