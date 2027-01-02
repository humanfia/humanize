"""The `coganchor` of this checkout, asked as the program it is what this machine can do."""

from __future__ import annotations

import functools
import json
import os
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

__all__ = [
    "VARIABLE",
    "able",
    "found",
    "here",
    "named",
    "protocol",
    "supervises",
]

ROOT = Path(__file__).resolve().parents[2]

#: The setting that names a build to run instead of the checkout's.
VARIABLE = "coganchor"


def found() -> Path | None:
    """The build that Humanize runs here: the one the setting names, or the checkout's own."""
    settings = Path(os.environ.get("XDG_CONFIG_HOME", "/nonexistent"))
    settings = settings / "hmz" / "settings.toml"
    said = (
        tomllib.loads(settings.read_text()).get(VARIABLE) if settings.is_file() else ""
    )
    named = [Path(said).expanduser()] if said and isinstance(said, str) else []
    built = [ROOT / "target" / profile / VARIABLE for profile in ("release", "debug")]
    return next((one for one in (*named, *built) if one.is_file()), None)


def here() -> Path:
    """As :func:`found`, where there has to be one.

    Raises:
      FileNotFoundError: Where none is built.
    """
    path = found()
    if path is None:
        raise FileNotFoundError(
            f"no {VARIABLE} is built: run `cargo build -p {VARIABLE}`"
        )
    return path


def named(system: str, machine: str) -> str | None:
    """The directory a build for a machine is kept in beside the daemon's, `<os>-<arch>`.

    Args:
      system: `uname -s`, or `platform.system()`.
      machine: `uname -m`, or `platform.machine()`.

    Returns:
      It, or None for a machine nothing is built for.
    """
    archs = {"amd64": "x86_64", "arm64": "aarch64"}
    where, arch = system.lower(), archs.get(machine.lower(), machine.lower())
    if where not in ("linux", "darwin") or arch not in ("x86_64", "aarch64"):
        return None
    return f"{where}-{arch}"


@functools.cache
def protocol() -> str:
    """The version of the controller's contract, which its client says as it greets one."""
    document = ROOT / "protocol" / "coganchor" / "openrpc.json"
    return str(json.loads(document.read_text())["info"]["version"])


def able(sandbox: str) -> dict[str, Any]:
    """What this machine can fence, put up with `sandbox` (`coganchor internal able`).

    Returns:
      Its answer, `fs` and `net` among it.

    Raises:
      FileNotFoundError: Where no `coganchor` is built.
      subprocess.CalledProcessError: Where it fails.
    """
    asked = [str(here()), "internal", "able", f"--sandbox={sandbox}"]
    said = subprocess.run(asked, capture_output=True, timeout=60, check=True)
    return json.loads(said.stdout)


def supervises() -> bool:
    """Whether a program can be supervised here, tried on one that does nothing."""
    program = found()
    if sys.platform != "linux" or program is None:
        return False
    probe = "--redirect=/nonexistent/hmz-probe=/nonexistent/hmz-probed"
    tried = subprocess.run(
        [str(program), "internal", "plain", probe, "--", "true"],
        capture_output=True,
        timeout=60,
        check=False,
        cwd="/",
    )
    return tried.returncode == 0
