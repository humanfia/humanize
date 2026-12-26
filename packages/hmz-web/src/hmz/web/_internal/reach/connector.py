"""Where `hmz-connector` is: the standalone Rust binary providing `stdio`, `tcp`, and `p2p`.

Discovery order matches :mod:`hmz.coganchor.binary`:
1. The ``connector`` setting in ``settings.toml``, when set and pointing to an existing file.
2. ``hmz-connector`` on ``PATH`` (``shutil.which("hmz-connector")``).
3. This checkout's Cargo ``target/{release,debug}/hmz-connector`` when running from source.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

__all__ = [
    "BINARY",
    "RELEASE_HINT",
    "VARIABLE",
    "chosen",
    "found",
    "here",
    "version",
]

#: The executable name of the standalone connector binary.
BINARY = "hmz-connector"

#: The setting naming a built `hmz-connector` to run instead of the one on PATH.
VARIABLE = "connector"

#: Actionable install guidance when `hmz-connector` is not found.
RELEASE_HINT = (
    "Download the standalone `hmz-connector` binary for your platform from "
    "https://github.com/Humanfia/humanize/releases and place it on PATH, "
    'or set `connector = "/path/to/hmz-connector"` in settings.toml.'
)


def chosen() -> Path | None:
    """The `hmz-connector` the setting `connector` names, where it names a file."""
    from hmz.web._internal import settings

    said = settings.text(VARIABLE)
    if not said:
        return None
    path = Path(os.path.expanduser(said))  # noqa: PTH111 -- a `~` of nobody stays as it is
    # Not `Path.is_file`, which raises on Python 3.13 where nobody may look.
    return path if os.path.isfile(path) else None  # noqa: PTH113


def _target() -> Path:
    """The checkout's Cargo workspace `target/`, which `cargo build` at its root fills."""
    resolved = Path(__file__).resolve()
    for parent in resolved.parents:
        if (parent / "Cargo.toml").is_file() and (parent / "target").is_dir():
            return parent / "target"
    return resolved.parents[min(7, len(resolved.parents) - 1)] / "target"


def found() -> Path | None:
    """The `hmz-connector` binary this machine runs, or None if not installed."""
    if (path := chosen()) is not None:
        return path
    if (on_path := shutil.which(BINARY)) is not None:
        return Path(on_path)
    target = _target()
    for profile in ("release", "debug"):
        if (path := target / profile / BINARY).is_file():
            return path
    return None


def here() -> Path:
    """The `hmz-connector` binary this machine runs.

    Raises:
      FileNotFoundError: Where no `hmz-connector` binary is found.
    """
    path = found()
    if path is None:
        raise FileNotFoundError(
            f"{BINARY} binary was not found on PATH. {RELEASE_HINT}"
        )
    return path


def version(path: Path | None = None) -> str | None:
    """Returns `hmz-connector --version` output, or None if unavailable."""
    binary = path or found()
    if binary is None:
        return None
    try:
        ran = subprocess.run(
            [str(binary), "--version"],
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if ran.returncode != 0:
        return None
    return (ran.stdout or ran.stderr).strip() or None
