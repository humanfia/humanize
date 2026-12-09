"""Where what an env backend depends on is installed, and installing it there.

What a backend's `dependencies` name is installed by `uv pip install --target` for the Python
Humanize runs on, into `backends/<id>/<digest>/site/` of the cache directory: the digest is
of the requirements and the Python, so one set is installed once however many copies name it,
and a changed set is installed beside the old one. It is installed beside that place and
renamed into it, so that two installs at once never leave half of one. :func:`site` says
where it is, for the process a backend runs in to put first on its path; :func:`prepared`
installs it there where it is not yet.

The same for a harness driver (:mod:`hmz.runtime.harnessdriving`), under `harness-drivers/<id>/`
instead: `under` says which, so that an env backend and a harness of one id never share one.

Apart from :mod:`.installing`, which copies packages into place, because what starts a
backend's process asks only this of it.
"""

from __future__ import annotations

import errno
import hashlib
import json
import platform
import shutil
import subprocess
import sys
import uuid
from typing import TYPE_CHECKING

from hmz import cache

from .finding import Backend

if TYPE_CHECKING:
    from pathlib import Path

    from hmz.runtime.flowing.manifest import EnvBackend, HarnessDriverManifest

__all__ = ["prepared", "site"]

#: How long installing what a backend depends on is given: wheels of a few hundred
#: megabytes, over a slow link, and never forever.
_PATIENCE = 900.0


def site(
    backend: Backend | EnvBackend | HarnessDriverManifest, under: str = "backends"
) -> Path | None:
    """Where what a backend depends on is installed, whether or not it is yet.

    Args:
      backend: The backend, or a harness driver's manifest.
      under: The directory of the cache it is kept under: `backends`, or `harnesses`.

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
    return cache() / under / said.id / digest[:16] / "site"


def prepared(
    backend: Backend | EnvBackend | HarnessDriverManifest, under: str = "backends"
) -> Path | None:
    """What a backend depends on, installed where it is not yet.

    Args:
      backend: The backend, or a harness driver's manifest.
      under: The directory of the cache it is kept under, as :func:`site` takes it.

    Returns:
      Its :func:`site`, there, or None for one that depends on nothing.

    Raises:
      OSError: If `uv` is not there, or cannot install them.
    """
    said = backend.manifest if isinstance(backend, Backend) else backend
    at = site(said, under)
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
