"""Where `hmz-daemon` is: the standalone Rust binary providing the local Unix-socket daemon.

Discovery order matches :mod:`hmz.cli._internal.reach.connector`:
1. The ``daemon`` setting in ``settings.toml``, when set and pointing to an existing file.
2. ``hmz-daemon`` on ``PATH`` (``shutil.which("hmz-daemon")``).
3. This checkout's Cargo ``target/{release,debug}/hmz-daemon`` when running from source.
"""

from __future__ import annotations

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

BINARY = "hmz-daemon"
VARIABLE = "daemon"

RELEASE_HINT = (
    "Download the standalone `hmz-daemon` binary for your platform from "
    "https://github.com/Humanfia/humanize/releases and place it on PATH, "
    'or set `daemon = "/path/to/hmz-daemon"` in settings.toml.'
)


def chosen() -> Path | None:
    """The `hmz-daemon` the setting `daemon` names, where it names a file."""
    from hmz.cli._internal import settings

    said = settings.text(VARIABLE)
    if not said:
        return None
    path = Path(said).expanduser()
    return path if path.is_file() else None


def _target() -> Path:
    resolved = Path(__file__).resolve()
    for parent in resolved.parents:
        if (parent / "Cargo.toml").is_file() and (parent / "target").is_dir():
            return parent / "target"
    return resolved.parents[min(7, len(resolved.parents) - 1)] / "target"


def found() -> Path | None:
    """The `hmz-daemon` binary this machine runs, or None if not installed."""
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
    """The `hmz-daemon` binary this machine runs, raising FileNotFoundError if absent."""
    path = found()
    if path is None:
        raise FileNotFoundError(
            f"{BINARY} binary was not found on PATH. {RELEASE_HINT}"
        )
    return path


def version(path: Path | None = None) -> str | None:
    """Returns `hmz-daemon --version` output, or None if unavailable."""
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
